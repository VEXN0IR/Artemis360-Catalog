#!/usr/bin/env python3
"""
sync_releases.py - fill in the Artemis360-Catalog entries from your release files.
Python 3 standard library only. Created by V£XNØIR.

    py sync_releases.py                 releases\\ -> size_bytes + sha256 in entries\\*.json
    py sync_releases.py --github        ... and VEXN0IR's latest GitHub releases -> archive_url,
                                        size_bytes (+ sha256 when GitHub gives the asset's digest)
    py sync_releases.py --checklist     the readiness table (sync_releases.bat runs it after build.bat)

Run it in the Artemis360-Catalog folder (sync_releases.bat / sync_github.bat do), or give the
folder:  py sync_releases.py <folder>.

releases\\ is a drop folder: put the exact files people will download there (.zip, .7z, .rar;
.json for a port's manifest). Each file is matched to one entry, in this order:
  1. the entry says so:            "_release": "PaPLoader_2.0.1.zip"  (or a pattern that keeps
                                    working across versions: "Kaos-Byte*-Peer-Pressure.zip")
  2. the entry's archive_url ends in that file name
  3. the file name is the entry's id   (paploader, PaPLoader_2.0.1.zip, PAPLOADER-v2.zip ...;
                                        case, - _ . and a trailing version don't matter)
  4. the file name is the entry's title
  5. the file name starts with the entry's id (when only one entry fits)
Only size_bytes and sha256 change (and package_type when it was another archive type); every
other field - description, featured_rank, changelog... - and the file's layout stay as they
are. A changed file is backed up to .sync_backup\\<time>\\ first. Hashes are kept in
.sync_cache.json, so a big file is hashed once until it changes.

--github lists the public repositories of the owner (VEXN0IR unless you give another), reads
each one's latest release and matches its assets the same way ("_repo": "PaPLoader" in an entry
limits it to that repository; an archive_url already pointing at a release of a repository wins).
A "_repo" whose latest release has a single archive matches it whatever its name. Several files
that fit one entry equally and aren't versions of one another (a Peer Pressure and a Dashlaunch
build, a full package and an update) are never guessed: the entry needs a "_release".
It sets archive_url to the asset's download link and size_bytes to its size, and sha256 from the
asset's digest when GitHub has one (assets uploaded before mid-2025 may not: then drop the same
file in releases\\). Without a token GitHub allows 60 requests an hour; set GITHUB_TOKEN (or use
--token-file) for more. The token is only sent to the API, and never written anywhere.

"_release" and "_repo" start with "_", so build_catalog.py leaves them out of catalog.json.
releases\\, .sync_backup\\ and .sync_cache.json are in .gitignore: the files themselves go in
GitHub Releases, not in the repository.
"""
import argparse, fnmatch, hashlib, json, os, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request

VERSION = "1.2"
UA = "Artemis360-sync_releases/" + VERSION
ARCHIVES = (".zip", ".7z", ".rar")
ZERO = "0" * 64
VALUE = r'(?:"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null)'
PART = re.compile(r"^(.*)\.part0*(\d+)\.rar$", re.I)
VERSUFFIX = re.compile(r"[\s._-]*v?(\d+(?:[._]\d+)+)[a-z]?$|[\s._-]+v(\d+)$", re.I)
VERANY = re.compile(r"v?(\d+(?:[._]\d+)+)v?", re.I)      # a version anywhere: Kaos-Byte4.1.0v-Peer-Pressure
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def out(s=""):
    print(s)
    sys.stdout.flush()


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def split_name(name):
    """file name -> (normalised stem, version tuple or None, RAR volume number or 0)"""
    n = os.path.basename(name)
    vol = 0
    m = PART.match(n)
    if m:
        n, vol = m.group(1), int(m.group(2))
    else:
        n = os.path.splitext(n)[0]
    ver = None
    m = VERSUFFIX.search(n)
    if m and m.start() > 0:
        digits = m.group(1) or m.group(2)
        ver = tuple(int(x) for x in re.split(r"[._]", digits))
        n = n[:m.start()]
    else:
        m = VERANY.search(n)
        if m and m.start() > 0:
            ver = tuple(int(x) for x in re.split(r"[._]", m.group(1)))
    return norm(n), ver, vol


def base_key(name):
    """the name without its version and extension: two files with the same key are versions of one file"""
    n = os.path.basename(name)
    m = PART.match(n)
    n = m.group(1) if m else os.path.splitext(n)[0]
    return norm(VERANY.sub("", n))


def url_file(u):
    try:
        return urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(u).path))
    except ValueError:
        return ""


def gh_repo_of(u, owner):
    """'https://github.com/OWNER/REPO/releases/download/TAG/NAME' -> REPO (lower) or None"""
    try:
        p = urllib.parse.urlsplit(u)
    except ValueError:
        return None
    parts = [x for x in p.path.split("/") if x]
    if p.netloc.lower() == "github.com" and len(parts) >= 6 and parts[2:4] == ["releases", "download"] and parts[0].lower() == owner.lower():
        return parts[1].lower()
    return None


# ------------------------------------------------------------------ entries
class Entry:
    def __init__(self, path):
        self.path = path
        self.fname = os.path.basename(path)
        with open(path, "rb") as f:
            raw = f.read()
        self.bom = raw.startswith(b"\xef\xbb\xbf")
        self.text = raw.decode("utf-8-sig")
        self.obj = json.loads(self.text)
        if not isinstance(self.obj, dict):
            raise ValueError("not one JSON object {...}")
        self.id = str(self.obj.get("id") or os.path.splitext(self.fname)[0]).lower()
        self.updates = {}
        self.notes = []

    def get(self, k, d=None):
        return self.updates.get(k, self.obj.get(k, d))

    def set(self, k, v):
        if self.obj.get(k) != v or k not in self.obj:
            self.updates[k] = v
        elif k in self.updates:
            del self.updates[k]


ANCHOR = {"package_type": ("section", "kind"), "archive_url": ("package_type",), "size_bytes": ("archive_parts", "archive_url"),
          "sha256": ("size_bytes", "archive_url")}


def edit_text(e):
    """the entry's text with e.updates applied: values replaced where they are (the rest untouched);
    a key that isn't there yet means writing the object again, keys in their order"""
    want = dict(e.obj)
    want.update(e.updates)
    new, ok = e.text, True
    for k, v in e.updates.items():
        if k not in e.obj:
            ok = False
            break
        pat = re.compile(r'("%s"\s*:\s*)%s' % (re.escape(k), VALUE))
        ms = list(pat.finditer(new))
        if len(ms) != 1:
            ok = False
            break
        new = new[:ms[0].start()] + ms[0].group(1) + json.dumps(v, ensure_ascii=False) + new[ms[0].end():]
    if ok:
        try:
            ok = json.loads(new) == want
        except ValueError:
            ok = False
    if ok:
        return new
    res = {}
    missing = [k for k in e.updates if k not in e.obj]
    present = set(e.obj) | set(missing)
    after = {}                                    # a new key goes right after its first anchor that's there
    for m in missing:
        a = next((x for x in ANCHOR.get(m, ()) if x in present and x != m), None)
        after.setdefault(a, []).append(m)

    def emit(k):
        res[k] = e.updates.get(k, e.obj.get(k))
        for m in after.get(k, []):
            emit(m)
    for k in e.obj:
        emit(k)
    for m in after.get(None, []):
        emit(m)
    nl = "\r\n" if "\r\n" in e.text else "\n"
    return json.dumps(res, indent=2, ensure_ascii=False).replace("\n", nl) + nl


def load_entries(repo):
    ed = os.path.join(repo, "entries")
    es, bad = [], 0
    names = sorted(os.listdir(ed))
    td = os.path.join(ed, "title_updates")            # 1.2: what pull_tus.bat / pull_all_tus.bat write
    if os.path.isdir(td):
        names += sorted(os.path.join("title_updates", n) for n in os.listdir(td))
    for n in names:
        if not n.lower().endswith(".json"):
            continue
        try:
            es.append(Entry(os.path.join(ed, n)))
        except (OSError, ValueError) as x:
            out("  entries\\%s: can't be read - %s (left alone; build.bat will say more)" % (n, x))
            bad += 1
    return es, bad


# ------------------------------------------------------------------ matching
def match_levels(it, e, owner="VEXN0IR"):
    """how well a file / asset fits an entry: 1 best .. 5, or None"""
    name, repo = it["name"], it.get("repo")
    rhint = e.get("_repo")
    rhint = rhint.strip().lower() if isinstance(rhint, str) and rhint.strip() else None
    if repo and rhint and rhint != repo.lower():
        return None
    hint = e.get("_release")
    if isinstance(hint, str) and hint.strip():          # exact, or a pattern: "Kaos-Byte*-Peer-Pressure.zip"
        h = hint.strip().lower()
        return (1, "_release") if (fnmatch.fnmatchcase(name.lower(), h) if any(c in h for c in "*?[") else h == name.lower()) else None
    ext = os.path.splitext(name)[1].lower()
    if ext == ".json" and e.get("package_type") != "port":
        return None
    if bool(it.get("tu")) != is_raw_tu(e):        # 0.5.1: title update files only for raw_tu entries, and the other way round
        return None
    au = e.get("archive_url") or ""
    if url_file(au).lower() == name.lower() and (not repo or gh_repo_of(au, owner) in (None, repo.lower())):
        return (2, "archive_url")
    stem, _, _ = split_name(name)
    if repo and gh_repo_of(au, owner) == repo.lower() and stem and stem == split_name(url_file(au))[0]:
        return (2, "archive_url")                 # the same file, a newer version, in the same repository
    tu = it.get("tu")
    if tu:                                        # the file's header names the game and, mostly, the update
        num = None
        m = re.search(r"(\d{1,4})", str(e.get("version") or ""))
        if m:
            num = int(m.group(1))
        tid, media = str(e.get("title_id") or "").upper(), str(e.get("media_id") or "").upper()
        if tid == tu["tid"] and num and tu["num"] == num and (not media or media == tu["media"]):
            return (3, "title ID + TU number")
        return None
    if not stem:
        return None
    if stem == norm(e.id):
        return (3, "id")
    if repo and rhint and it.get("repo_assets") == 1:
        return (3, "_repo")                       # "_repo" names it, and its release has this one file
    if stem == norm(e.get("title")):
        return (4, "title")
    if len(norm(e.id)) >= 4 and stem.startswith(norm(e.id)):
        return (5, "id prefix")
    return None


def assign(items, entries, describe):
    """items: dicts with 'name' (and 'repo', 'version', 'mtime'); -> {entry: item}, report lines"""
    best = {}                                     # entry -> [(level, item)]
    lines = []
    for it in items:
        lv = [(match_levels(it, e), e) for e in entries]
        lv = [(l, e) for l, e in lv if l]
        hows = {id(e): l[1] for l, e in lv}
        lv = [(l[0], e) for l, e in lv]
        if not lv:
            lines.append(("none", it, None, "no entry fits - name it after the entry's id, or put \"_release\": \"%s\" in its entry" % it["name"]))
            continue
        top = min(l for l, _ in lv)
        hits = [e for l, e in lv if l == top]
        if len(hits) > 1:
            if it.get("repo"):                    # an asset: the entry named like the repository wins
                hr = [e for e in hits if norm(e.id) == norm(it["repo"]) or norm(e.get("title")) == norm(it["repo"])]
                if len(hr) == 1:
                    hits = hr
            if len(hits) > 1:
                lines.append(("ambiguous", it, None, "fits %s equally - add \"_release\": \"%s\" to the right one" % (", ".join(e.id for e in hits), it["name"])))
                continue
        it = dict(it, how=hows[id(hits[0])])
        best.setdefault(hits[0], []).append((top, it))
    chosen = {}
    for e, cands in best.items():
        cands.sort(key=lambda c: (c[0], tuple(-x for x in (c[1].get("version") or ())), -c[1].get("mtime", 0)))
        top = [c for c in cands if c[0] == cands[0][0]]
        if len({base_key(c[1]["name"]) for c in top}) > 1:   # different files, not versions of one file: ask
            names = ", ".join(c[1]["name"] for c in top)
            lines.append(("ambiguous", top[0][1], e, "%d files fit %s equally (%s) - put \"_release\": \"<the one the store should offer>\" in entries\\%s "
                          "(a * pattern like \"Name*-Peer-Pressure.zip\" keeps working when the version changes)" % (len(top), e.id, names, e.fname)))
            continue
        chosen[e] = cands[0]
        for lvl, it in cands[1:]:
            lines.append(("skipped", it, e, "%s also fits %s - using %s (newer); move the old one out" % (describe(it), e.id, describe(cands[0][1]))))
    return chosen, lines


# ------------------------------------------------------------------ local files
def sha256_cached(path, cache):
    st = os.stat(path)
    key = "%s|%d|%d" % (os.path.basename(path), st.st_size, int(st.st_mtime))
    h = cache.get("hashes", {}).get(key)
    if h:
        return h, True
    d = hashlib.sha256()
    done, last = 0, time.time()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(4 << 20), b""):
            d.update(b)
            done += len(b)
            if st.st_size > (256 << 20) and time.time() - last > 2:
                out("      hashing %s: %d%%" % (os.path.basename(path), done * 100 // st.st_size))
                last = time.time()
    h = d.hexdigest()
    cache.setdefault("hashes", {})[key] = h
    return h, False


def tu_file_header(path):
    """0.5.1: a bare title update (STFS LIVE/PIRS, content type 000B0000) -> {tid, media, num} or None"""
    try:
        with open(path, "rb") as f:
            b = f.read(0x491)
    except OSError:
        return None
    if len(b) < 0x491 or b[:4] not in (b"LIVE", b"PIRS") or int.from_bytes(b[0x344:0x348], "big") != 0x000B0000:
        return None
    name = b[0x411:0x491].decode("utf-16-be", "replace").split("\x00", 1)[0]
    m = re.search(r"(?i)(?:title update|\btu)\s*#?\s*(\d{1,4})\b", name)
    return {"tid": "%08X" % int.from_bytes(b[0x360:0x364], "big"), "media": "%08X" % int.from_bytes(b[0x354:0x358], "big"),
            "num": int(m.group(1)) if m else None}


def is_raw_tu(e):
    pt = e.get("package_type")
    return pt in ("raw_tu", "title_update") or (pt == "raw" and e.get("kind") == "title_update")


def scan_releases(repo):
    rd = os.path.join(repo, "releases")
    items, extra = [], []
    if not os.path.isdir(rd):
        return items, extra, False
    for root, dirs, files in os.walk(rd):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in sorted(files):
            x = os.path.splitext(n)[1].lower()
            p = os.path.join(root, n)
            if x not in ARCHIVES and x != ".json":
                tu = tu_file_header(p)            # 0.5.1: bare title update files (tu18.bin, tu00000012_00000000, TU_...)
                if tu:
                    items.append({"name": n, "path": p, "size": os.path.getsize(p), "version": None, "mtime": os.path.getmtime(p), "vol": 0, "tu": tu})
                continue
            stem, ver, vol = split_name(n)
            if vol > 1:
                extra.append(n)
                continue
            items.append({"name": n, "path": p, "size": os.path.getsize(p), "version": ver, "mtime": os.path.getmtime(p), "vol": vol})
    return items, extra, True


def sync_local(repo, entries, cache, report):
    prev = cache.get("last_sync", {})
    items, extra, have = scan_releases(repo)
    if not have:
        os.makedirs(os.path.join(repo, "releases"), exist_ok=True)
        out("releases\\ didn't exist - made it. Drop your release files (.zip, .7z, .rar, or a bare title update) in it.")
        return
    out("releases\\: %d file%s" % (len(items), "" if len(items) == 1 else "s"))
    chosen, lines = assign(items, entries, lambda it: it["name"])
    for kind, it, e, msg in lines:
        out("  %-30s %s" % ((e.id if kind == "ambiguous" and e is not None else it["name"]), msg))
    for n in extra:
        out("  %-30s an extra RAR volume - the store downloads one file per item; upload the set as one archive" % n)
    for e, (lvl, it) in sorted(chosen.items(), key=lambda c: c[0].id):
        link = url_file(e.get("archive_url") or "")
        if prev.get(e.id, {}).get("url_from") == "github" and link and link.lower() != it["name"].lower():
            out("  %-30s -> %-16s skipped: its link (from GitHub) is %s, a different file - upload this one, or move it out" % (it["name"], e.id, link))
            continue
        sha, cached = sha256_cached(it["path"], cache)
        e.set("size_bytes", it["size"])
        e.set("sha256", sha)
        x = os.path.splitext(it["name"])[1].lower()
        pt = e.get("package_type")
        if x in ARCHIVES and pt in ("zip", "7z", "rar") and pt != x[1:]:
            e.set("package_type", x[1:])
            e.notes.append("package_type %s -> %s (the file is %s)" % (pt, x[1:], x))
        elif x in ARCHIVES and pt in ("god", "iso", "raw", "port"):
            e.notes.append("package_type is %s but the file is %s - check it" % (pt, x))
        if it["vol"] == 1:
            e.notes.append("%s is volume 1 of a RAR set: the store downloads archive_url only" % it["name"])
        if it.get("tu") and str(e.get("title_id") or "").upper() != it["tu"]["tid"]:
            e.notes.append("the file is a title update for %s, the entry says %s" % (it["tu"]["tid"], e.get("title_id")))
        if it.get("version") and e.get("version") and ".".join(map(str, it["version"])) != str(e.get("version")).lstrip("vV"):
            e.notes.append("the file says version %s, the entry says %s" % (".".join(map(str, it["version"])), e.get("version")))
        how = it["how"]
        report.setdefault(e.id, {})["sha_from"] = "file"
        report[e.id]["size_from"] = "file"
        report[e.id]["file"] = it["name"]
        out("  %-30s -> %-16s (by %s) %s bytes, sha256 %s...%s" % (it["name"], e.id, how, format(it["size"], ","), sha[:12], " (cached)" if cached else ""))


# ------------------------------------------------------------------ GitHub
class GitHub:
    def __init__(self, base, token, timeout):
        self.base = base.rstrip("/")
        self.host = urllib.parse.urlsplit(self.base).netloc.lower()
        self.token = token
        self.timeout = timeout
        self.calls = 0

    def get(self, path):
        url = path if path.startswith("http") else self.base + path
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": UA}
        if self.token and urllib.parse.urlsplit(url).netloc.lower() == self.host:   # the token goes to the API only
            h["Authorization"] = "Bearer " + self.token
        self.calls += 1
        req = urllib.request.Request(url, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "null"), r.headers
        except urllib.error.HTTPError as x:
            try:
                body = json.loads(x.read().decode("utf-8") or "null")
            except ValueError:
                body = None
            return x.code, body, x.headers


def gh_assets(args, report):
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if args.token_file:
        with open(args.token_file, encoding="utf-8") as f:
            token = f.read().strip()
    gh = GitHub(args.api_base, token, args.timeout)
    owner = args.github
    repos = []
    if args.repos:
        repos = [r.strip() for r in args.repos.split(",") if r.strip()]
    else:
        page = 1
        while True:
            st, body, hd = gh.get("/users/%s/repos?per_page=100&type=owner&sort=pushed&page=%d" % (urllib.parse.quote(owner), page))
            if st != 200:
                gh_fail(st, body, hd, "listing %s's repositories" % owner)
                return [], gh
            for r in body or []:
                if r.get("fork") and not args.include_forks:
                    continue
                repos.append(r["name"])
            if len(body or []) < 100:
                break
            page += 1
    assets, with_rel = [], 0
    for r in repos:
        st, body, hd = gh.get("/repos/%s/%s/releases/latest" % (urllib.parse.quote(owner), urllib.parse.quote(r)))
        if st == 404:
            continue
        if st != 200:
            gh_fail(st, body, hd, "reading %s/%s's latest release" % (owner, r))
            if st in (401, 403, 429):
                break
            continue
        with_rel += 1
        mine = []
        for a in body.get("assets") or []:
            stem, ver, vol = split_name(a.get("name", ""))
            x = os.path.splitext(a.get("name", ""))[1].lower()
            if (x not in ARCHIVES and x != ".json") or vol > 1:
                continue
            d = a.get("digest") or ""
            mine.append({"name": a["name"], "repo": r, "tag": body.get("tag_name", ""), "url": a.get("browser_download_url", ""),
                         "size": a.get("size", 0), "sha": d[7:].lower() if d.lower().startswith("sha256:") and len(d) == 71 else None,
                         "version": ver, "mtime": 0, "vol": vol})
        for m in mine:
            m["repo_assets"] = len(mine)
        assets += mine
    out("GitHub %s: %d repositor%s, %d with a release, %d asset%s to match (%d API request%s%s)" % (
        owner, len(repos), "y" if len(repos) == 1 else "ies", with_rel, len(assets), "" if len(assets) == 1 else "s",
        gh.calls, "" if gh.calls == 1 else "s", ", with your token" if token else ""))
    return assets, gh


def gh_fail(st, body, hd, what):
    msg = (body or {}).get("message", "") if isinstance(body, dict) else ""
    if st in (403, 429) and hd is not None and hd.get("X-RateLimit-Remaining") == "0":
        reset = hd.get("X-RateLimit-Reset")
        when = time.strftime("%H:%M", time.localtime(int(reset))) if reset and reset.isdigit() else "later"
        out("  GitHub: the hourly limit is used up (60 requests without a token) - try again after %s, or set GITHUB_TOKEN" % when)
    elif st == 404:
        out("  GitHub: %s - not found (is the name right, and the repository public?)" % what)
    elif st == 401:
        out("  GitHub: the token was refused (401) - check GITHUB_TOKEN / --token-file")
    else:
        out("  GitHub: %s failed - HTTP %s %s" % (what, st, msg))


def sync_github(args, entries, report):
    try:
        assets, gh = gh_assets(args, report)
    except (urllib.error.URLError, OSError) as x:
        out("GitHub: can't reach %s (%s) - the entries keep their links" % (args.api_base, getattr(x, "reason", x)))
        return
    chosen, lines = assign(assets, entries, lambda it: "%s/%s" % (it["repo"], it["name"]))
    for kind, it, e, msg in lines:
        if kind == "ambiguous" and e is not None:
            out("  %-16s %s" % (e.id, msg))
        elif kind != "none" or args.verbose:
            out("  %-30s %s" % ("%s/%s" % (it["repo"], it["name"]), msg))
    for e, (lvl, a) in sorted(chosen.items(), key=lambda c: c[0].id):
        old_size, old_sha = e.get("size_bytes"), e.get("sha256")
        local = report.get(e.id, {}).get("sha_from") == "file"
        e.set("archive_url", a["url"])
        changed = ["archive_url"] if "archive_url" in e.updates else []
        if a["size"]:
            if local and old_size != a["size"]:
                e.notes.append("releases\\ has a %s-byte file, the GitHub asset is %s bytes - they aren't the same file" % (format(old_size, ","), format(a["size"], ",")))
            e.set("size_bytes", a["size"])
        if a["sha"]:
            if local and old_sha and old_sha != a["sha"]:
                e.notes.append("the GitHub asset's sha256 differs from the file in releases\\ - using GitHub's (that's what consoles download)")
            e.set("sha256", a["sha"])
            report.setdefault(e.id, {})["sha_from"] = "github"
        elif old_size != a["size"] and not (local and old_size == a["size"]):
            if old_sha and old_sha != ZERO:
                report.setdefault(e.id, {})["sha_stale"] = True
                e.notes.append("the asset's size changed and GitHub gives no digest for it - drop the file in releases\\ so its sha256 is right")
        report.setdefault(e.id, {})["url_from"] = "github"
        report[e.id]["release"] = "%s %s" % (a["repo"], a["tag"])
        for k in ("size_bytes", "sha256"):
            if k in e.updates:
                changed.append(k)
        if a.get("version") and e.get("version") and ".".join(map(str, a["version"])) != str(e.get("version")).lstrip("vV"):
            e.notes.append("the release is %s, the entry's version is %s" % (a["tag"] or ".".join(map(str, a["version"])), e.get("version")))
        how = a["how"]
        out("  %-16s <- %s %s  %s (by %s)%s" % (e.id, a["repo"], a["tag"], a["name"], how,
            ("  " + ", ".join(sorted(set(changed))) + (" (GitHub digest)" if a["sha"] and "sha256" in changed else "")) if changed else "  already up to date"))


# ------------------------------------------------------------------ writing
def write_changes(repo, entries, dry):
    changed = [e for e in entries if e.updates]
    if not changed:
        out("Entries: nothing to change.")
        return 0
    if dry:
        for e in changed:
            out("  would change entries\\%s: %s" % (e.fname, ", ".join("%s=%s" % (k, json.dumps(v)[:60]) for k, v in e.updates.items())))
        out("Dry run: %d entr%s would change; nothing written." % (len(changed), "y" if len(changed) == 1 else "ies"))
        return len(changed)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(repo, ".sync_backup", stamp)
    os.makedirs(bdir, exist_ok=True)
    for e in changed:
        new = edit_text(e)
        json.loads(new)                          # never write something that doesn't parse
        shutil.copy2(e.path, os.path.join(bdir, e.fname))
        tmp = e.path + ".part"
        with open(tmp, "wb") as f:
            f.write((b"\xef\xbb\xbf" if e.bom else b"") + new.encode("utf-8"))
        os.replace(tmp, e.path)
    runs = sorted(d for d in os.listdir(os.path.join(repo, ".sync_backup")) if re.match(r"^\d{8}-\d{6}$", d))
    for d in runs[:-10]:                         # the last 10 runs are enough
        shutil.rmtree(os.path.join(repo, ".sync_backup", d), ignore_errors=True)
    out("Entries: %d updated (%s) - the old files are in .sync_backup\\%s" % (len(changed), ", ".join(e.id for e in changed), stamp))
    return len(changed)


GITIGNORE = ("# Artemis360-Catalog: the release files go in GitHub Releases, not in the repository\nreleases/\n.sync_backup/\n.sync_cache.json\n"
             ".unity_cache.json\n.art_cache.json\nraw_art/titles/\n*.part\n")


def ensure_gitignore(repo):
    p = os.path.join(repo, ".gitignore")
    try:
        with open(p, encoding="utf-8") as f:
            have = f.read()
    except OSError:
        have = ""
    need = [l for l in ("releases/", ".sync_backup/", ".sync_cache.json", ".unity_cache.json", ".art_cache.json", "raw_art/titles/")
            if l not in have.split()]
    if need:
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(("" if not have or have.endswith("\n") else "\n") + (GITIGNORE if not have else "\n".join(need) + "\n"))


# ------------------------------------------------------------------ the checklist
def checklist(repo, report, build_result):
    es, bad = load_entries(repo)
    raw = os.path.join(repo, "raw_art")
    rawn = [n.lower() for n in os.listdir(raw)] if os.path.isdir(raw) else []
    def pic(iid, words):
        return any(re.match(r"^%s[_-](%s)\d*\.(png|jpe?g|webp|bmp)$" % (re.escape(iid), words), n) for n in rawn)
    rows, ready = [], 0
    tu = {"all": 0, "ready": 0, "missing": []}
    try:                                          # what build.bat just made: covers a title update shares with its game
        with open(os.path.join(repo, "catalog.json"), encoding="utf-8") as f:
            built = {str(i.get("id")): i for i in (json.load(f).get("items") or []) if isinstance(i, dict)}
    except (OSError, ValueError, AttributeError):
        built = {}
    for e in es:
        r = report.get(e.id, {})
        au, sha, size = e.get("archive_url"), e.get("sha256"), e.get("size_bytes")
        u_ok = isinstance(au, str) and au.lower().startswith(("http://", "https://"))
        url = ("github" if r.get("url_from") == "github" else "ok") if u_ok else "MISSING"
        if u_ok and r.get("file") and r.get("sha_from") != "github" and url_file(au).lower() != r["file"].lower():
            url = "CHECK"                         # the hash is for a file the link doesn't point to
        sha1 = e.get("sha1")
        if (not isinstance(sha, str) or not re.match(r"^[0-9a-fA-F]{64}$", sha)) and isinstance(sha1, str) and \
                re.match(r"^[0-9a-fA-F]{40}$", sha1) and sha1.strip("0"):
            sh = "sha1"                           # 0.5.1: title updates from XboxUnity come with a SHA-1
        elif not isinstance(sha, str) or not re.match(r"^[0-9a-fA-F]{64}$", sha):
            sh = "MISSING"
        elif sha == ZERO:
            sh = "zeros"
        elif r.get("sha_stale"):
            sh = "STALE"
        else:
            sh = "ok"
        shared = str((built.get(e.id) or {}).get("boxart_url") or "")
        if pic(e.id, "cover|boxart|box") or e.get("boxart_url"):
            cov = "ok"                            # yours, or fetched from XboxUnity into raw_art
        elif shared.startswith("art/") and shared != "art/%s_cover.jpg" % e.id and os.path.exists(os.path.join(repo, shared)):
            cov = "ok"                            # 0.5.1: a title update showing its game's cover
        elif os.path.exists(os.path.join(repo, "art", e.id + "_cover.jpg")):
            cov = "placeholder"                   # build_catalog.py made a Night Hunt one
        else:
            cov = "MISSING"
        extras = []
        if pic(e.id, "banner|hero"):
            extras.append("banner")
        shots = sum(1 for n in rawn if re.match(r"^%s[_-](shot|screenshot)\d*\." % re.escape(e.id), n))
        if shots:
            extras.append("%d shot%s" % (shots, "" if shots == 1 else "s"))
        if not size:
            extras.append("no size")
        ok = url in ("ok", "github") and sh in ("ok", "sha1") and cov in ("ok", "placeholder")
        need = []
        if url == "MISSING":
            need.append("archive_url (upload it, then sync_github.bat)")
        elif url == "CHECK":
            need.append("archive_url points to %s, but the hashed file is %s - upload it, then sync_github.bat" % (url_file(au), r["file"]))
        if sh == "MISSING" and e.get("_unity") is not None:
            need.append("a hash - run pull_tus.bat --verify-tus all")
        elif sh not in ("ok", "sha1"):
            need.append({"zeros": "a real sha256 (placeholder zeros)", "STALE": "a new sha256 (the file changed)"}.get(sh, "sha256") + " - drop the file in releases\\")
        if cov == "MISSING":
            need.append("raw_art\\%s_cover.png (or run build.bat for a placeholder)" % e.id)
        if e.get("_unity") is not None:           # 1.2: pulled title updates are summed up in one line, not listed
            tu["all"] += 1
            tu["ready"] += ok
            if not ok:
                tu["missing"].append((e.id, "; ".join(need)))
            continue
        ready += ok
        rows.append((ok, e.id, str(e.get("title") or "")[:26], url, sh, cov, ", ".join(extras), "; ".join(need)))
    iw = max([15] + [min(34, len(r[1])) for r in rows] + [min(34, len(m[0])) for m in tu["missing"][:10]])
    out("")
    out("READINESS CHECKLIST  (ready = download link + SHA-256 (or a title update's SHA-1) + cover art; a placeholder cover counts)")
    out("  %-*s %-26s %-8s %-8s %-11s %s" % (iw, "ENTRY", "TITLE", "URL", "SHA-256", "COVER", "EXTRAS"))
    out("  " + "-" * (77 + iw))
    for ok, iid, title, url, sh, cov, extras, need in sorted(rows, key=lambda r: (not r[0], r[1])):
        out("  %-*s %-26s %-8s %-8s %-11s %s" % (iw, iid[:iw], title, url, sh, cov, extras))
    out("  " + "-" * (77 + iw))
    ph = sum(1 for r in rows if r[0] and r[5] == "placeholder")
    out("  Ready: %d of %d%s" % (ready, len(rows), " (%d with a placeholder cover - put a real one in raw_art\\ any time)" % ph if ph else ""))
    if tu["all"]:
        out("  Title updates from XboxUnity (entries\\title_updates): %s of %s ready" % (format(tu["ready"], ","), format(tu["all"], ",")))
    missing = [r for r in rows if not r[0]]
    if missing or tu["missing"]:
        out("")
        out("STILL MISSING")
        for ok, iid, title, url, sh, cov, extras, need in sorted(missing, key=lambda r: r[1]):
            out("  %-*s %s" % (iw, iid[:iw], need))
        for iid, need in sorted(tu["missing"])[:10]:
            out("  %-*s %s" % (iw, iid[:iw], need))
        if len(tu["missing"]) > 10:
            out("  ... and %d more title updates" % (len(tu["missing"]) - 10))
    if bad:
        out("  (%d entr%s couldn't be read - see above)" % (bad, "y" if bad == 1 else "ies"))
    if build_result is not None:
        out("")
        out("build.bat: " + ("catalog.json, art_pack.zip and version.txt are up to date - commit and push the folder."
                             if build_result == 0 else "stopped - catalog.json wasn't updated. Fix the entries it named and run this again."))
    return ready + tu["ready"], len(rows) + tu["all"]


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Fill in Artemis360-Catalog entries from releases\\ (and GitHub releases), then check what's ready.")
    ap.add_argument("repo", nargs="?", help="the Artemis360-Catalog folder (default: this script's folder if it has entries\\, else the current folder)")
    ap.add_argument("--github", nargs="?", const="VEXN0IR", metavar="OWNER", help="also read OWNER's latest GitHub releases (default VEXN0IR)")
    ap.add_argument("--repos", help="with --github: only these repositories (comma-separated)")
    ap.add_argument("--include-forks", action="store_true", help="with --github: forks too")
    ap.add_argument("--token-file", help="with --github: a file holding a GitHub token (or set GITHUB_TOKEN); never written anywhere")
    ap.add_argument("--api-base", default="https://api.github.com", help=argparse.SUPPRESS)
    ap.add_argument("--no-local", action="store_true", help="skip releases\\ (GitHub only)")
    ap.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    ap.add_argument("--checklist", action="store_true", help="only print the readiness checklist")
    ap.add_argument("--build-result", type=int, help=argparse.SUPPRESS)
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    repo = a.repo or (here if os.path.isdir(os.path.join(here, "entries")) else os.getcwd())
    if not os.path.isdir(os.path.join(repo, "entries")):
        out("No entries folder in %s - run this in the Artemis360-Catalog folder." % repo)
        return 1
    cpath = os.path.join(repo, ".sync_cache.json")
    try:
        with open(cpath, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    if a.checklist:
        checklist(repo, cache.get("last_sync", {}), a.build_result)
        return 0
    out("sync_releases %s - created by V\u00a3XN\u00d8IR" % VERSION)
    entries, bad = load_entries(repo)
    out("entries\\: %d" % len(entries))
    report = {}
    # store 0.5.1: title updates pulled from XboxUnity (pull_tus.bat) aren't your releases - never matched here
    mine = [e for e in entries if e.get("_unity") is None]
    if len(mine) != len(entries):
        out("  (%d title update entr%s from XboxUnity left as they are)" % (len(entries) - len(mine), "y" if len(entries) - len(mine) == 1 else "ies"))
    if not a.no_local:
        sync_local(repo, mine, cache, report)
    if a.github:
        sync_github(a, mine, report)
    for e in entries:                           # after both passes: does the link point at the hashed file?
        f = report.get(e.id, {}).get("file")
        if f and report[e.id].get("sha_from") == "file" and url_file(e.get("archive_url") or "").lower() != f.lower():
            e.notes.append("archive_url ends in %s, not %s - upload it under that name, or run sync_github.bat after uploading" % (url_file(e.get("archive_url") or "") or "nothing", f))
        for n in e.notes:
            out("      note (%s): %s" % (e.id, n))
    write_changes(repo, entries, a.dry_run)
    if not a.dry_run:
        prev = cache.get("last_sync", {})
        for iid, r in report.items():          # what this run learnt; GitHub's say stays until it's run again
            keep = {k: v for k, v in prev.get(iid, {}).items() if k in ("url_from", "release", "file", "sha_from")}
            if a.github and "url_from" not in r:
                keep.pop("url_from", None)
            keep.update(r)
            prev[iid] = keep
        for e in entries:                       # a hash from a file or a digest isn't stale any more
            if report.get(e.id, {}).get("sha_from") and prev.get(e.id, {}).get("sha_stale") and not report[e.id].get("sha_stale"):
                prev[e.id].pop("sha_stale", None)
        cache["last_sync"] = prev
        tmp = cpath + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=1)
        os.replace(tmp, cpath)
        ensure_gitignore(repo)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
