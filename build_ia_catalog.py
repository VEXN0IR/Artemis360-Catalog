#!/usr/bin/env python3
"""build_ia_catalog.py 1.0 - Artemis 360's Internet Archive catalog (two tiers).   Created by V£XNØIR.

Reads up to 8 Internet Archive items (your own uploads, or community uploads that may be shared)
and writes, into one output folder:

    catalog.json          Tier 1, "artemis.ia_catalog/1": one line per app (a top-level folder of an
                          item). The console loads it at start next to the store catalog.
    manifests/<id>.json   Tier 2, "artemis.ia_manifest/1": that app's files (rel_path, size, sha1).
                          The console fetches it only when the app is queued.
    .ia_meta_cache/       the raw https://archive.org/metadata/<identifier> answers (git-ignored);
                          --refresh asks again.

Nothing about a source is built into the console: the identifiers come from you, here, and end up
only in catalog.json's "sources". No login ever goes into any file this writes.

Usage (run in your catalog folder, so ia/ sits next to catalog.json):
    python tools/build_ia_catalog.py -o ia --list ia_uploads.txt --version-file version.txt
    python tools/build_ia_catalog.py -o ia my-homebrew-1:app my-emulators:app my-disc-backups:game

    ia_uploads.txt: one identifier per line, optionally followed by its kind; # starts a comment.
        my-homebrew-1        app
        my-og-backups        og

Kinds (where a loose app installs on the console, and which store tab lists it):
    app   Apps & homebrew folder (apps_path), Xbox 360 tab, category "Tools & apps"   (default)
    game  Games folder (games_path), Xbox 360 tab
    og    Games folder (games_path), Original Xbox tab

Private / sign-in items: --cookies cookies.txt (Netscape format, e.g. exported from your browser).
The cookies are sent to archive.org hosts only and never written or printed.

What becomes an app: every top-level folder of an item. Left out: files at the item's root,
the Internet Archive's own files (*_meta.xml, *_files.xml, *_meta.sqlite, *_reviews.xml,
*_archive.torrent, __ia_thumb.jpg, source "metadata"), derivatives the Archive made
(source "derivative"; --include-derivatives keeps them), history/files/, __MACOSX and
Thumbs.db / .DS_Store / desktop.ini.

package_mode "archive": the folder holds one .zip / .7z / .rar (readme / .nfo / pictures may sit
beside it); the console streams or unpacks that archive. Everything else is "folder": the console
downloads the files one by one into a folder. A multi-part archive (.part2.rar, .r00, .z01, .001)
stays "folder" (its parts are downloaded as they are) and is reported.
"""
import argparse, hashlib, http.cookiejar, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

VERSION = "1.0"
FORMAT_CAT = "artemis.ia_catalog/1"
FORMAT_MAN = "artemis.ia_manifest/1"
MAX_SOURCES = 8
ID_MAX = 40                     # the console's temp\<id> folder must stay inside FATX's 42
CONSOLE_CAT_MAX = 8 << 20       # what the console's parser takes (art_ia_cat.h)
CONSOLE_APPS_MAX = 12000
CONSOLE_MAN_MAX = 4 << 20
CONSOLE_FILES_MAX = 20000
KINDS = ("app", "game", "og")
IA_META_SUFFIXES = ("_meta.xml", "_files.xml", "_meta.sqlite", "_reviews.xml", "_archive.torrent")
JUNK_FILES = {"thumbs.db", ".ds_store", "desktop.ini"}
EXTRA_EXT = {".txt", ".nfo", ".url", ".md", ".jpg", ".jpeg", ".png", ".sfv", ".diz", ".htm", ".html"}
ARCHIVE_EXT = {".zip", ".7z", ".rar"}
MULTIPART_RE = re.compile(r"(\.part0*[2-9]\d*\.rar|\.part0*1\d+\.rar|\.r\d\d|\.z\d\d|\.\d{3})$", re.I)
FIRSTPART_RE = re.compile(r"(\.part0*1\.rar|\.7z\.001|\.zip\.001)$", re.I)
IDENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
FATX_OK = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 !#$%&'()-.@[]^_`{}~")


def die(msg, code=2):
    print("build_ia_catalog: " + msg, file=sys.stderr)
    sys.exit(code)


# ------------------------------------------------------------------ inputs
def parse_sources(args):
    """[(identifier, kind)] from positional args (id or id:kind) and --list."""
    out = []
    def add(ident, kind, where):
        ident = ident.strip()
        kind = (kind or args.kind).strip().lower()
        if not IDENT_RE.match(ident):
            die("%s: %r isn't an Internet Archive identifier (letters, digits, . _ -)" % (where, ident))
        if kind not in KINDS:
            die("%s: kind %r for %s - use app, game or og" % (where, kind, ident))
        if any(i == ident for i, _ in out):
            die("%s: %s is listed twice" % (where, ident))
        out.append((ident, kind))
    if args.list:
        try:
            with open(args.list, encoding="utf-8-sig") as f:
                for n, line in enumerate(f, 1):
                    line = line.split("#", 1)[0].strip()
                    if not line:
                        continue
                    parts = line.replace(":", " ").split()
                    if len(parts) > 2:
                        die("%s line %d: expected 'identifier [kind]'" % (args.list, n))
                    add(parts[0], parts[1] if len(parts) > 1 else None, "%s line %d" % (args.list, n))
        except OSError as e:
            die("can't read %s: %s" % (args.list, e))
    for a in args.identifiers:
        ident, _, kind = a.partition(":")
        add(ident, kind or None, "argument")
    if not out:
        die("no identifiers: give them as arguments or with --list")
    if len(out) > MAX_SOURCES:
        die("%d identifiers - the catalog takes %d at most (s0..s7)" % (len(out), MAX_SOURCES))
    return out


def load_cookies(path):
    if not path:
        return None
    jar = http.cookiejar.MozillaCookieJar()
    try:
        jar.load(path, ignore_discard=True, ignore_expires=True)
    except (OSError, http.cookiejar.LoadError) as e:
        die("can't read the cookies file (%s)" % type(e).__name__)
    return jar


def cookie_header(jar, url):
    """Cookie header for url, only for archive.org hosts (or the test host given with --metadata-url)."""
    if jar is None:
        return None
    host = urllib.parse.urlsplit(url).hostname or ""
    pairs = []
    for c in jar:
        d = c.domain.lstrip(".").lower()
        if host == d or host.endswith("." + d):
            pairs.append("%s=%s" % (c.name, c.value))
    return "; ".join(pairs) or None


# ------------------------------------------------------------------ metadata
def fetch_metadata(meta_base, ident, jar, tries=4):
    url = "%s/%s" % (meta_base.rstrip("/"), urllib.parse.quote(ident))
    delay = 1.0
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": "Artemis360-build_ia_catalog/" + VERSION,
                                                   "Accept": "application/json"})
        ck = cookie_header(jar, url)
        allowed = urllib.parse.urlsplit(url).hostname or ""
        if ck and (allowed == "archive.org" or allowed.endswith(".archive.org") or allowed in ("127.0.0.1", "localhost")):
            req.add_header("Cookie", ck)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = "HTTP %d" % e.code
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < tries:
                ra = e.headers.get("Retry-After")
                wait = float(ra) if ra and ra.isdigit() else delay
                time.sleep(min(wait, 30.0))
                delay *= 2
                continue
            raise RuntimeError("metadata for %s: %s" % (ident, last))
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            last = type(e).__name__
            if attempt + 1 < tries:
                time.sleep(delay)
                delay *= 2
                continue
    raise RuntimeError("metadata for %s: %s" % (ident, last))


def get_metadata(ident, cache_dir, meta_base, jar, refresh):
    path = os.path.join(cache_dir, ident + ".json")
    raw = None
    from_cache = False
    if not refresh and os.path.isfile(path):
        with open(path, "rb") as f:
            raw = f.read()
        from_cache = True
    if raw is None:
        raw = fetch_metadata(meta_base, ident, jar)
    try:
        meta = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError("metadata for %s isn't JSON%s" % (ident, " (cached copy: try --refresh)" if from_cache else ""))
    if not isinstance(meta, dict) or not meta:
        raise RuntimeError("%s: the Archive has no such item, or it's private (sign in with --cookies)" % ident)
    if meta.get("is_dark"):
        raise RuntimeError("%s: the item is dark (taken down or hidden) on the Archive" % ident)
    if not isinstance(meta.get("files"), list):
        raise RuntimeError("%s: the metadata lists no files%s" % (ident, " - private items need --cookies" if not jar else ""))
    if not from_cache:
        os.makedirs(cache_dir, exist_ok=True)
        with open(path + ".part", "wb") as f:
            f.write(raw)
        os.replace(path + ".part", path)
    return meta, from_cache


# ------------------------------------------------------------------ grouping
def keep_file(f, include_derivatives):
    """(keep, reason) for one metadata files[] entry."""
    name = f.get("name")
    if not isinstance(name, str) or not name:
        return False, "no name"
    src = (f.get("source") or "").lower()
    if src == "metadata":
        return False, "archive file"
    if src == "derivative" and not include_derivatives:
        return False, "derivative"
    low = name.lower()
    if "/" not in name:
        return False, "root file"
    if low.endswith(IA_META_SUFFIXES) or low.endswith("__ia_thumb.jpg"):
        return False, "archive file"
    if low.startswith("history/files/"):
        return False, "old version"
    top = name.split("/", 1)[0]
    if top.lower() == "__macosx":
        return False, "junk"
    if low.rsplit("/", 1)[-1] in JUNK_FILES:
        return False, "junk"
    rel = name.split("/", 1)[1]
    if not rel or rel.endswith("/") or "//" in name or any(seg in (".", "..") for seg in name.split("/")):
        return False, "odd path"
    return True, None


def size_of(f):
    try:
        v = int(str(f.get("size", "")).strip())
        return v if v >= 0 else None
    except ValueError:
        return None


def sha1_of(f):
    s = str(f.get("sha1") or "").strip().lower()
    return s if re.fullmatch(r"[0-9a-f]{40}", s) else ""


def ext_of(name):
    base = name.rsplit("/", 1)[-1]
    i = base.rfind(".")
    return base[i:].lower() if i > 0 else ""


def package_mode(files):
    """("archive", rel_path) or ("folder", None), plus a note for multi-part sets."""
    archives = [f for f in files if ext_of(f["rel_path"]) in ARCHIVE_EXT and not MULTIPART_RE.search(f["rel_path"])]
    multipart = [f for f in files if MULTIPART_RE.search(f["rel_path"]) or FIRSTPART_RE.search(f["rel_path"])]
    if multipart:
        return "folder", None, "multi-part archive"
    if len(archives) == 1 and all(f is archives[0] or ext_of(f["rel_path"]) in EXTRA_EXT for f in files):
        return "archive", archives[0]["rel_path"], None
    return "folder", None, None


def slug(folder):
    folded = "".join(c for c in unicodedata.normalize("NFKD", folder) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    return s


def short_hash(*parts, n=6):
    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()[:n]


def make_ids(apps, prefix):
    """Give every app a unique id: [a-z0-9-], <= 40 characters, the same build after build."""
    budget = ID_MAX - len(prefix)
    for a in apps:
        s = slug(a["folder"])
        if not s:
            s = "app-" + short_hash(a["ident"], a["folder"], n=8)
        if len(s) > budget:
            s = s[:budget - 7].rstrip("-") + "-" + short_hash(a["ident"], a["folder"])
        a["_base"] = prefix + s
    groups = {}
    for a in apps:
        groups.setdefault(a["_base"], []).append(a)
    for base, members in groups.items():
        members.sort(key=lambda a: (a["ident"], a["folder"]))
        members[0]["id"] = base
        for a in members[1:]:
            h = short_hash(a["ident"], a["folder"])
            b = base if len(base) + 7 <= ID_MAX else base[:ID_MAX - 7].rstrip("-")
            a["id"] = b + "-" + h
    seen = set()
    for a in apps:                            # hash suffixes colliding with a plain id: lengthen
        n = 6
        while a["id"] in seen:
            n += 2
            b = a["_base"][:ID_MAX - n - 1].rstrip("-")
            a["id"] = b + "-" + short_hash(a["ident"], a["folder"], n=n)
        seen.add(a["id"])
        del a["_base"]


def nice_name(folder):
    n = re.sub(r"\s+", " ", folder.replace("_", " ")).strip()
    return n or folder


def fatx_unsafe(seg):
    return len(seg) > 42 or any(ch not in FATX_OK for ch in seg) or seg.endswith((" ", "."))


# ------------------------------------------------------------------ output
def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def write_if_changed(path, text):
    data = text.encode("utf-8")
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    return True


def catalog_text(sources, apps, generated_at):
    head = ['{"format":"%s",' % FORMAT_CAT,
            '"generator":"build_ia_catalog.py %s",' % VERSION,
            '"generated_at":"%s",' % generated_at,
            '"app_count":%d,' % len(apps),
            '"sources":%s,' % dumps(sources),
            '"apps":[']
    lines = [dumps(a) for a in apps]
    return "\n".join(head) + "\n" + ",\n".join(lines) + "\n]}\n"


def manifest_text(m):
    head = '{"format":"%s","id":%s,"src":"%s","folder":%s,"package_mode":"%s",%s"total_size":%d,"file_count":%d,"files":[' % (
        FORMAT_MAN, dumps(m["id"]), m["src"], dumps(m["folder"]), m["package_mode"],
        ('"archive":%s,' % dumps(m["archive"])) if m.get("archive") else "", m["total_size"], len(m["files"]))
    return head + "\n" + ",\n".join(dumps(f) for f in m["files"]) + "\n]}\n"


def update_version_file(vpath, sha, napps, nbytes):
    with open(vpath, encoding="utf-8") as f:
        lines = f.read().splitlines()
    keep = [l for l in lines if not re.match(r"^ia_(sha256|apps|bytes)=", l)]
    keep += ["ia_sha256=%s" % sha, "ia_apps=%d" % napps, "ia_bytes=%d" % nbytes]
    with open(vpath + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(keep) + "\n")
    os.replace(vpath + ".part", vpath)


def human(n):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1000.0


# ------------------------------------------------------------------ main
def build(args):
    sources_in = parse_sources(args)
    out = args.out
    cache = args.cache or os.path.join(out, ".ia_meta_cache")
    jar = load_cookies(args.cookies)
    os.makedirs(out, exist_ok=True)
    gi = os.path.join(out, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w", encoding="utf-8", newline="\n") as f:
            f.write(".ia_meta_cache/\n")

    sources, apps, notes = {}, [], []
    skipped = {}
    for si, (ident, kind) in enumerate(sources_in):
        key = "s%d" % si
        sources[key] = "%s/%s" % (args.download_url.rstrip("/"), urllib.parse.quote(ident, safe=""))
        try:
            meta, cached = get_metadata(ident, cache, args.metadata_url, jar, args.refresh)
        except RuntimeError as e:
            if args.keep_going:
                notes.append(str(e) + " - left out")
                print("  %s: %s - left out" % (key, e))
                continue
            die(str(e) + " (nothing written)", 1)
        groups = {}
        for f in meta["files"]:
            ok, why = keep_file(f, args.include_derivatives)
            if not ok:
                skipped[why] = skipped.get(why, 0) + 1
                continue
            size = size_of(f)
            if size is None:
                skipped["no size"] = skipped.get("no size", 0) + 1
                notes.append("%s: %s has no size - left out" % (ident, f["name"]))
                continue
            top, rel = f["name"].split("/", 1)
            groups.setdefault(top, []).append({"rel_path": rel, "size": size, "sha1": sha1_of(f)})
        napps = nfiles = nbytes = 0
        for folder in sorted(groups):
            files = sorted(groups[folder], key=lambda x: x["rel_path"])
            seen = set()
            dedup = []
            for x in files:                   # the metadata can list a name twice; keep the first
                if x["rel_path"] in seen:
                    continue
                seen.add(x["rel_path"])
                dedup.append(x)
            mode, archive, why = package_mode(dedup)
            a = {"ident": ident, "src": key, "kind": kind, "folder": folder, "files": dedup,
                 "mode": mode, "archive": archive, "total": sum(x["size"] for x in dedup)}
            if why:
                notes.append("%s/%s: %s - downloaded as files" % (ident, folder, why))
            nosha = sum(1 for x in dedup if not x["sha1"])
            if nosha:
                notes.append("%s/%s: %d file%s without a SHA-1 (checked by size only)" % (ident, folder, nosha, "" if nosha == 1 else "s"))
            long_ = [s for x in dedup for s in x["rel_path"].split("/") if fatx_unsafe(s)]
            if fatx_unsafe(folder) or long_:
                a["fatx_renames"] = len(long_) + (1 if fatx_unsafe(folder) else 0)
            if len(dedup) > CONSOLE_FILES_MAX:
                notes.append("%s/%s: %d files - the console takes %d per app; left out" % (ident, folder, len(dedup), CONSOLE_FILES_MAX))
                continue
            apps.append(a)
            napps += 1; nfiles += len(dedup); nbytes += a["total"]
        print("  %s %-40s %-4s %5d app%s, %6d files, %s%s" % (key, ident, kind, napps, " " if napps == 1 else "s",
              nfiles, human(nbytes), "  (cached metadata)" if cached else ""))

    if not apps:
        die("no apps found (every item's files sit at its root, or nothing could be read) - nothing written", 1)
    if len(apps) > CONSOLE_APPS_MAX:
        die("%d apps - the console takes %d - nothing written" % (len(apps), CONSOLE_APPS_MAX), 1)
    make_ids(apps, args.id_prefix)
    apps.sort(key=lambda a: (nice_name(a["folder"]).lower(), a["id"]))

    tier1, manifests = [], {}
    for a in apps:
        e = {"id": a["id"], "name": nice_name(a["folder"]), "src": a["src"], "folder": a["folder"], "kind": a["kind"],
             "total_size": a["total"], "file_count": len(a["files"]), "package_mode": a["mode"]}
        if a["archive"]:
            e["archive"] = a["archive"]
        e["manifest"] = "manifests/%s.json" % a["id"]
        tier1.append(e)
        m = {"id": a["id"], "src": a["src"], "folder": a["folder"], "package_mode": a["mode"], "archive": a["archive"],
             "total_size": a["total"], "files": a["files"]}
        manifests[a["id"]] = manifest_text(m)

    cpath = os.path.join(out, "catalog.json")
    gen = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:                                      # keep generated_at when nothing else changed
        with open(cpath, encoding="utf-8") as f:
            old = f.read()
        m_ = re.search(r'"generated_at":"([^"]*)"', old)
        if m_ and catalog_text(sources, tier1, m_.group(1)) == old:
            gen = m_.group(1)
    except OSError:
        pass
    ctext = catalog_text(sources, tier1, gen)
    if len(ctext.encode("utf-8")) > CONSOLE_CAT_MAX:
        die("catalog.json would be %s - the console reads %s at most - nothing written" % (human(len(ctext.encode())), human(CONSOLE_CAT_MAX)), 1)
    big = [i for i, t in manifests.items() if len(t.encode("utf-8")) > CONSOLE_MAN_MAX]
    if big:
        die("%d manifest(s) over 4 MB (first: %s) - nothing written" % (len(big), big[0]), 1)

    mdir = os.path.join(out, "manifests")
    os.makedirs(mdir, exist_ok=True)
    changed = sum(1 for i, t in manifests.items() if write_if_changed(os.path.join(mdir, i + ".json"), t))
    stale = 0
    for fn in os.listdir(mdir):
        if fn.endswith(".json") and fn[:-5] not in manifests:
            os.remove(os.path.join(mdir, fn)); stale += 1
    cat_changed = write_if_changed(cpath, ctext)
    sha = hashlib.sha256(ctext.encode("utf-8")).hexdigest()
    total_bytes = sum(a["total"] for a in apps)

    vnote = ""
    vpath = args.version_file
    if vpath:
        if os.path.isfile(vpath):
            update_version_file(vpath, sha, len(apps), total_bytes)
            vnote = ", version.txt updated (ia_sha256 %s...)" % sha[:12]
        else:
            vnote = ", no version.txt at %s (the console then fetches catalog.json at every start)" % vpath

    narch = sum(1 for a in apps if a["mode"] == "archive")
    nfx = sum(1 for a in apps if a.get("fatx_renames"))
    print("Wrote %s (%d app%s: %d archive, %d folder; %s, %s)%s; manifests: %d written, %d unchanged, %d removed%s." % (
        cpath, len(apps), "" if len(apps) == 1 else "s", narch, len(apps) - narch, human(total_bytes),
        human(len(ctext.encode("utf-8"))), "" if cat_changed else " - unchanged", changed, len(manifests) - changed, stale, vnote))
    if skipped:
        print("Left out: " + ", ".join("%d %s" % (n, w) for w, n in sorted(skipped.items(), key=lambda x: -x[1])) + ".")
    if nfx:
        print("%d app%s have names longer than 42 characters or characters FATX doesn't take: the console shortens them as it saves." % (nfx, "" if nfx == 1 else "s"))
    for n in notes[:20]:
        print("  note: " + n)
    if len(notes) > 20:
        print("  ... and %d more notes" % (len(notes) - 20))
    print("Next: commit and push %s (catalog.json, manifests/%s). Consoles pick it up at their next start." % (
        out, ", version.txt" if vnote.startswith(", version.txt updated") else ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="build_ia_catalog.py",
                                 description="Artemis 360: a two-tier catalog of Internet Archive items (catalog.json + manifests/). Created by V\u00a3XN\u00d8IR.")
    ap.add_argument("identifiers", nargs="*", help="identifier or identifier:kind (kind: app, game, og)")
    ap.add_argument("-o", "--out", default="ia", help="output folder (default: ia)")
    ap.add_argument("--list", help="text file: one 'identifier [kind]' per line")
    ap.add_argument("--kind", default="app", help="kind for identifiers that don't name one (default: app)")
    ap.add_argument("--refresh", action="store_true", help="ask the Archive again instead of using .ia_meta_cache")
    ap.add_argument("--cache", help="metadata cache folder (default: <out>/.ia_meta_cache)")
    ap.add_argument("--cookies", help="cookies.txt (Netscape) for private items; sent to archive.org only, never written")
    ap.add_argument("--version-file", help="version.txt to update with ia_sha256 / ia_apps / ia_bytes")
    ap.add_argument("--id-prefix", default="", help="put this in front of every app id (e.g. ia-)")
    ap.add_argument("--include-derivatives", action="store_true", help="keep files the Archive derived")
    ap.add_argument("--keep-going", action="store_true", help="leave out an item that can't be read instead of stopping")
    ap.add_argument("--metadata-url", default="https://archive.org/metadata", help=argparse.SUPPRESS)
    ap.add_argument("--download-url", default="https://archive.org/download", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.id_prefix and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,9}", args.id_prefix):
        die("--id-prefix: up to 10 of a-z 0-9 . _ -")
    if args.kind not in KINDS:
        die("--kind: app, game or og")
    return build(args)


if __name__ == "__main__":
    sys.exit(main())
