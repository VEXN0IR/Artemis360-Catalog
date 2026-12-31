#!/usr/bin/env python3
"""
import_dlc.py - turn up to 12 HTTP(S) links to Xbox 360 add-on packages (DLC, content type 00000002) into Artemis
360 add-on entries for dlc.json (schema "artemis.dlc/1"). Python 3 standard library only. Created by V\u00a3XN\u00d8IR.

    py import_dlc.py                    (asks for the links, then a few questions)
    import_dlc.bat                      (the same, from the catalog folder)
    py import_dlc.py --to-entries-dlc   (one file per add-on in entries_dlc\\<title ID>\\, for build_dlc.bat)

It works like import_sources.py and reads links with it, so keep the two side by side (import_sources.py 1.4 or
later). Paste 1 to 12 links, one per line, and finish with a blank line. Each link can be:

  a) a direct file: a .zip, .7z or .rar holding one game's add-ons, or one raw add-on package (LIVE/PIRS, no
     extension or .pirs / .live / .con / .stfs);
  b) a folder page from an HTTP server (Apache, nginx, lighttpd, IIS "index of" pages, or nginx's JSON listing):
     the archives and packages in it (subfolders one level down, asked);
  c) an item metadata link that answers JSON with a "files" list: https://host/metadata/<id> (a
     https://host/details/<id> link is read from /metadata/<id>); each file is https://host/download/<id>/<name>.

Index and system files (_meta.xml, _files.xml, *.sqlite, thumbnails, .torrent, SHA256SUMS, README, LICENSE ...),
the parent-folder, sort and other-site links of a folder page, and anything that isn't an archive or a package are
left out. A link with many files lets you keep some: by words in the name (word, -word leaves out), by type, or by
number (1-5,8).

Title IDs and names
  - An archive named "<Game title>_<title ID>.zip" gives both: "Alan Wake_4D530805.zip" -> "Alan Wake", 4D530805;
    "\u30b5\u30a4\u30b3\u30d6\u30ec\u30a4\u30af_425307F7.zip" works the same way (any language). Otherwise the title ID can come from a folder in
    the link (".../4D530805/Pack 1.zip", ".../Alan Wake (4D530805)/Pack 1.zip") or the item's own title. You're asked
    only for the files that have none (one title ID for all of them, or one each; Enter leaves them out).
  - A raw package is read by its header (one Range request): title ID, name and game name come from it. Only add-ons
    are taken - content type 00000002 (--allow-type adds themes 00030000, gamer pictures 00020000, avatar items
    00009000). Title updates (000B0000), games (00007000 Games on Demand, Arcade, demos ...) go through
    import_sources.bat instead; CON packages (signed by a console) are refused.
  - Left out with the reason: a RAR split in volumes (x.part1.rar, x.rar + x.r00 ...) - the store's add-on
    downloads take one file, so repack it as one .zip / .7z / .rar; an SVOD add-on kept as one file (its .data
    folder is missing); a file that's already in your list or in the published dlc.json.

Logins: as import_sources.py - nothing here signs in, and no login, cookie or token is ever written. A link that
answers 401/403, sends you to a sign-in page, gives a sign-in page instead of the file, or is marked restricted /
private in its metadata gets "requires_auth": true; tokens in a link (?token=, signatures, keys ...) are taken out
of it and user:password@ links are refused.

Links: UTF-8 percent-encoded the same way as import_sources.py 1.4 (spaces, \u2122, \u00ae, accents, Japanese, Korean ...
become %XX; a %XX already in the link stays as it is, never %25XX; an international host name gets its xn-- form).
sha1 and sizes come from item metadata or the server (HEAD / Range); a SHA256SUMS listing or <file>.sha256 next
to a file gives the sha256.

Where they go
  - Default: user_dlc_sources.json ("artemis.user_dlc_sources/1", one item per add-on, written through .part with a
    .bak of the old file), and .gitignore gets a user_dlc_sources.json line: it stays on your PC.
    build_local.bat (build_catalog.py local) merges it with the folder's dlc.json into
    local_catalog\\Artemis360\\dlc.json for your USB drive; the folder's own dlc.json and entries_dlc\\ are never
    changed by that.
  - --to-entries-dlc: entries_dlc\\<title ID>\\<id>.json instead, one file per add-on; build_dlc.bat puts them in the
    folder's dlc.json - the public one, pushed with the repo.

Adding to it: run it again and paste only what you forgot - what's already in your list stays as it is and isn't
checked again. It lists the links you used before; paste one again (or type  again  to go through all of them) and
you only see its files that aren't in your list yet. --recheck checks those again too (sizes, logins) and updates
their entries (ids, names and your own edits kept).
"""
import argparse, codecs, concurrent.futures, hashlib, importlib.util, json, os, re, sys, time, urllib.error, urllib.parse

VERSION = "1.0"
SCHEMA = "artemis.user_dlc_sources/1"
DLC_SCHEMA = "artemis.dlc/1"
DEFAULT_OUT = "user_dlc_sources.json"
ENTRIES_DIR = "entries_dlc"
CONTENT_ROOT = "Hdd1:\\Content\\0000000000000000"
DLC_HEAD = 0x1712                # through the game's name (0x1691 + 0x80): one Range request per raw package
CT_DLC = 0x00000002
CT_TU = 0x000B0000
EXTRA_TYPES = {0x00030000: "theme", 0x00020000: "gamer_picture", 0x00009000: "avatar_item"}   # --allow-type
ID_MAX = 64                      # the store's ART_DLC_ID_MAX
NAME_MAX = 200                   # the store's ART_DLC_NAME_MAX (bytes)
FILES_MAX = 16                   # the store's ART_DLC_MAX_FILES
GITIGNORE_LINES = ("user_dlc_sources.json", "user_dlc_sources.json.bak")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
HEX8 = re.compile(r"^[0-9A-Fa-f]{8}$")
HEX8_TOKEN = re.compile(r"(?<![0-9A-Za-z])([0-9A-Fa-f]{8})(?![0-9A-Za-z])")
# "Alan Wake_4D530805", "Alan Wake (4D530805)", "Alan Wake - 4D530805", "[4D530805]"
NAME_TID_END = re.compile(r"^(?P<name>.*?)[\s_.\-]*[\[(]?(?<![0-9A-Za-z])(?P<tid>[0-9A-Fa-f]{8})[\])]?$")
DATE_LIKE = re.compile(r"^(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")
SUMS_NAMES = ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt")


def _load_import_sources():
    """import_sources.py from this script's folder: the link reading, URL encoding and login rules are its own"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "import_sources.py")
    if not os.path.isfile(path):
        return None, "import_sources.py isn't next to import_dlc.py (%s) - keep the two together" % os.path.dirname(path)
    try:
        spec = importlib.util.spec_from_file_location("artemis_import_sources", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as x:                       # a broken copy: say so instead of a traceback
        return None, "import_sources.py next to import_dlc.py can't be loaded (%s)" % x
    try:
        ver = tuple(int(p) for p in str(getattr(mod, "VERSION", "0")).split("."))
    except ValueError:
        ver = (0,)
    if ver < (1, 4) or not hasattr(mod, "url_encode"):
        return None, "import_sources.py next to import_dlc.py is %s - import_dlc.py needs 1.4 or later" % getattr(mod, "VERSION", "?")
    return mod, ""


I, I_ERROR = _load_import_sources()


def say(s=""):
    if I:
        I.say(s)
    else:
        print(s, flush=True)


# ------------------------------------------------------------------ names and title IDs
def tid_ok(t):
    """an 8-hex token that can be a title ID: not 00000000 / FFFFFFFF, has a digit (every publisher code does), not a date"""
    return bool(t) and HEX8.match(t) is not None and re.search(r"\d", t) is not None and \
        t.upper() not in ("00000000", "FFFFFFFF") and not DATE_LIKE.match(t)


def tidy(text):
    t = text.replace("_", " ")
    t = re.sub(r"[\[(]\s*[\])]", " ", t)                 # brackets left empty
    t = re.sub(r"\s+", " ", t).strip(" -_.,;:[](){}")
    return t


def stem_of(name):
    base = urllib.parse.unquote(name).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
    return re.sub(r"\.(zip|7z|rar|pirs|live|con|stfs)$", "", base, flags=re.I)


def parse_name(text):
    """'Alan Wake_4D530805.zip' -> ('Alan Wake', '4D530805', True); a title ID elsewhere in the name -> (name without
    it, ID, False); none -> (clean name, '', False). The third value: the ID ended the name (the name is the game's)."""
    stem = stem_of(text)
    m = NAME_TID_END.match(stem)
    if m and tid_ok(m.group("tid")):
        return tidy(m.group("name")), m.group("tid").upper(), True
    toks = [mm for mm in HEX8_TOKEN.finditer(stem) if tid_ok(mm.group(1))]
    if toks:
        mm = toks[-1]
        return tidy(stem[:mm.start()] + " " + stem[mm.end():]), mm.group(1).upper(), False
    return tidy(stem), "", False


def game_hint(name):
    """a folder's or item's name as the game's name - not when it reads like a slug (xbox360-dlc)"""
    return name if name and (" " in name or not re.fullmatch(r"[A-Za-z0-9._-]+", name)) else ""


def tid_from_link(url, src_label=""):
    """a title ID from the link's folders (nearest first) or the item's own title -> (ID, game name hint)"""
    segs = [s for s in urllib.parse.unquote(urllib.parse.urlsplit(url).path).split("/") if s][:-1]
    for seg in reversed(segs):
        if seg.lower() in ("download", "metadata", "details", "files"):
            continue
        name, tid, _ = parse_name(seg)
        if tid:
            return tid, game_hint(name)
    if src_label:
        name, tid, _ = parse_name(src_label)
        if tid:
            return tid, game_hint(name)
    return "", ""


def cut(text, limit=NAME_MAX):
    return I.utf8_cut(text, limit) if text else text


def known_games(repo):
    """title ID -> game name from the folder's catalog.json (game entries, game_title, title updates' titles) and
    games_index.json (pull_titles.bat) - only to show names; nothing depends on them"""
    names = {}
    tu = re.compile(r"\s*(?:\u00b7|-|\u2013|:)?\s*(?:Title Update|TU)\s*#?\s*\d+\s*$", re.I)
    try:
        with open(os.path.join(repo, "catalog.json"), encoding="utf-8-sig") as f:
            cat = json.load(f)
        for it in cat.get("items") or []:
            if not isinstance(it, dict) or not isinstance(it.get("title_id"), str) or not HEX8.match(it["title_id"]):
                continue
            t = it["title_id"].upper()
            if isinstance(it.get("game_title"), str) and it["game_title"].strip():
                names[t] = it["game_title"].strip()
            elif it.get("kind", "game") == "game" and isinstance(it.get("title"), str) and t not in names:
                names[t] = it["title"].strip()
            elif it.get("kind") == "title_update" and isinstance(it.get("title"), str) and tu.search(it["title"]):
                names.setdefault(t, tu.sub("", it["title"]).strip())
    except (OSError, ValueError, AttributeError):
        pass
    try:
        with open(os.path.join(repo, "games_index.json"), encoding="utf-8-sig") as f:
            idx = json.load(f)
        for t in idx.get("titles") or []:
            if isinstance(t, dict) and isinstance(t.get("title_id"), str) and HEX8.match(t["title_id"]) and t.get("title"):
                names.setdefault(t["title_id"].upper(), str(t["title"]).strip())
    except (OSError, ValueError, AttributeError):
        pass
    return names


# ------------------------------------------------------------------ raw packages
def utf16be(b, off, size):
    if len(b) < off + 2:
        return ""
    return b[off:off + size].decode("utf-16-be", "replace").split("\x00", 1)[0].strip()


def probe(fi, allowed):
    """sizes, logins and a raw package's header; fi.drop = why it's left out"""
    if fi.ftype != "stfs?":
        I.probe(fi)                              # HEAD / Range: size, login, a web page instead of the file
        return
    r = I.http(fi.url, rng="bytes=0-%d" % (DLC_HEAD - 1), cap=DLC_HEAD)
    why = I.auth_reason(r)
    if why:
        fi.drop = "it %s, so its header can't be read to see what it is" % why
        return
    if r.status not in (200, 206):
        fi.drop = r.note or "HTTP %s" % r.status
        return
    h = I.stfs_header(r.body)
    if not h:
        fi.drop = "not an Xbox package (no LIVE/PIRS header)"
        return
    ct = h["content_type"]
    kind = I.STFS_TYPES.get(ct, "content of type %08X" % ct)
    if h["magic"] == "CON":
        fi.drop = "a CON package (signed by a console) - add-ons have to be official LIVE or PIRS packages"
        return
    if ct == CT_TU:
        fi.drop = "a title update (000B0000): those go in the main catalog - import_sources.bat"
        return
    if ct in I.GOD_TYPES or ct in (0x000D0000, 0x00080000, 0x00001000, 0x000E0000, 0x02000000):
        fi.drop = "a game (%s, %08X): games go in the main catalog - import_sources.bat" % (kind, ct)
        return
    if ct in I.PROFILE_TYPES:
        fi.drop = "a %s: it belongs in a profile's folder, not with add-ons" % kind
        return
    if ct != CT_DLC and ct not in allowed:
        if ct in EXTRA_TYPES:
            fi.drop = "a %s (%08X), not DLC - --allow-type %08X takes those" % (kind, ct, ct)
        else:
            fi.drop = "%s (%08X), not an add-on" % (kind, ct)
        return
    why = I.stfs_problem(h, r.size)
    if why:
        fi.drop = "an add-on package, but %s" % why
        return
    h["content_id"] = r.body[0x32C:0x340].hex().upper()
    h["title_name"] = utf16be(r.body, 0x1691, 0x80)
    fi.stfs = h
    fi.size = r.size or fi.size
    fi.range_ok = r.status == 206


def raw_file_name(fi):
    """the name the store gives a raw package: the link's file name if it fits FATX, else the header's content ID"""
    base = urllib.parse.unquote(fi.name).replace("\\", "/").rsplit("/", 1)[-1]
    if I.FATX_NAME.match(base) and not base.endswith((" ", ".")):
        return base
    return fi.stfs["content_id"]


# ------------------------------------------------------------------ title IDs for files that have none
def ask_title_ids(asker, a, missing):
    """missing: [(FileItem, info)]; fills info["tid"] (or leaves "" = left out)"""
    if not missing:
        return
    if a.title_id:
        v = a.title_id.strip()
        if HEX8.match(v) and v.upper() not in ("00000000", "FFFFFFFF"):
            for _, info in missing:
                info["tid"] = v.upper()
            say("  %s without a title ID in the name or link: --title-id %s used" % (I.plural(len(missing), "file"), v.upper()))
            return
        say("  --title-id %r isn't 8 hex digits - files without a title ID are left out" % v)
        return
    say("  %s with no title ID in the name, the link's folders or the item's title:" % I.plural(len(missing), "file"))
    for fi, _ in missing[:10]:
        say("      %s" % I.title_from(fi.name)[:70])
    if len(missing) > 10:
        say("      ... and %d more" % (len(missing) - 10))
    if asker.yes:
        say("  --yes: left out (give --title-id to keep them)")
        return
    while True:
        v = asker.ask("  Title ID for %s (8 hex digits), \"each\" to give one per file, or Enter to leave %s out: " % (
            "it" if len(missing) == 1 else "all of them", "it" if len(missing) == 1 else "them"), "").strip()
        if not v:
            return
        if HEX8.match(v) and v.upper() not in ("00000000", "FFFFFFFF"):
            for _, info in missing:
                info["tid"] = v.upper()
            return
        if v.lower() == "each":
            for fi, info in missing:
                while True:
                    w = asker.ask("    %s - title ID (Enter = leave it out): " % I.title_from(fi.name)[:50], "").strip()
                    if not w or (HEX8.match(w) and w.upper() not in ("00000000", "FFFFFFFF")):
                        info["tid"] = w.upper()
                        break
                    say("    %r isn't 8 hex digits (e.g. 4D530805)." % w)
            return
        say("  %r isn't 8 hex digits (e.g. 4D530805)." % v)


# ------------------------------------------------------------------ entries
def make_id(tid, name, url, taken, prefix):
    sl = (I.slug(name)[:40].strip("-._") or "addon")
    base = ("%s%s-%s" % (prefix, tid.lower(), sl))[:ID_MAX].rstrip("-._")
    if base not in taken:
        return base
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    cand, n = base[:ID_MAX - 7].rstrip("-._") + "-" + h[:6], 6
    while cand in taken and n < 40:
        n += 2
        cand = base[:ID_MAX - 1 - n].rstrip("-._") + "-" + h[:n]
    return cand


def make_entry(fi, info, today, link):
    tid, ct = info["tid"], info["ct"]
    e = {"title_id": tid}
    if info.get("game"):
        e["game_title"] = cut(info["game"])
    e["name"] = cut(info["name"]) or "Add-on %s" % tid
    if ct != CT_DLC:
        e["kind"] = EXTRA_TYPES.get(ct, "dlc")
    e["content_type"] = "%08X" % ct
    e["install_path"] = "%s\\%s\\%08X\\" % (CONTENT_ROOT, tid, ct)
    e["package_type"] = "raw" if fi.stfs else fi.ftype
    e["archive_url"] = I.url_encode(fi.url)                    # UTF-8 percent-encoded, %XX never doubled
    if fi.size is not None:
        e["size_bytes"] = fi.size
    if fi.sha256:
        e["sha256"] = fi.sha256.lower()
    if fi.sha1:
        e["sha1"] = fi.sha1.upper()
    if fi.stfs:
        e["files"] = [raw_file_name(fi)]                       # where the store's "installed" check looks
        e["magic"] = fi.stfs["magic"]
    else:
        e["inspected"] = False                                 # an archive: its packages weren't looked at here
    if fi.auth:
        e["requires_auth"] = True
    e["added_date"] = today
    e["_source"] = link                                        # "_" fields: left out of dlc.json
    e["_found_by"] = fi.found_by
    return e


ORDER = ("id", "title_id", "game_title", "name", "kind", "content_type", "install_path", "package_type", "archive_url",
         "size_bytes", "sha256", "sha1", "files", "magic", "inspected", "requires_auth", "added_date")


def ordered(e):
    out = {k: e[k] for k in ORDER if k in e}
    out.update((k, v) for k, v in e.items() if k not in out and not k.startswith("_"))
    out.update((k, v) for k, v in e.items() if k not in out)
    return out


def check_entry(e):
    """the store's own rules for a dlc.json item (core dlc.c parse_item) -> [problems]"""
    bad = []
    if not isinstance(e.get("id"), str) or not ID_RE.match(e["id"]):
        bad.append("id: missing or not a-z 0-9 . _ - (64 at most)")
    if not isinstance(e.get("title_id"), str) or not HEX8.match(e["title_id"]) or e["title_id"].upper() in ("00000000", "FFFFFFFF"):
        bad.append("title_id: not 8 hex digits")
    try:
        ct = int(str(e.get("content_type", "00000002")), 16)
    except ValueError:
        ct = -1
    if ct not in (CT_DLC,) + tuple(EXTRA_TYPES):
        bad.append("content_type: not an add-on type")
    elif isinstance(e.get("title_id"), str) and e.get("install_path") and \
            e["install_path"].replace("/", "\\").rstrip("\\").lower() != ("%s\\%s\\%08X" % (CONTENT_ROOT, e["title_id"], ct)).lower():
        bad.append("install_path: isn't Hdd1:\\Content\\0000000000000000\\<title ID>\\<content type>\\")
    u = e.get("archive_url")
    if not isinstance(u, str) or not re.match(r"https?://", u, re.I):
        bad.append("archive_url: not an http(s) link")
    elif I.url_secret(u):
        bad.append("archive_url: %s" % I.url_secret(u))
    if e.get("package_type") not in ("raw", "zip", "7z", "rar"):
        bad.append("package_type: not raw, zip, 7z or rar")
    if e.get("sha256") and not re.match(r"^[0-9a-fA-F]{64}$", str(e["sha256"])):
        bad.append("sha256: not 64 hex digits")
    if "files" in e and (not isinstance(e["files"], list) or len(e["files"]) > FILES_MAX or
                         not all(isinstance(x, str) and I.FATX_NAME.match(x) for x in e["files"])):
        bad.append("files: a name that doesn't fit FATX")
    if isinstance(e.get("name"), str) and len(e["name"].encode("utf-8")) > NAME_MAX:
        bad.append("name: longer than %d bytes" % NAME_MAX)
    return bad


def merge(existing, new):
    """new entries into the list: a link already there is updated (its id, name and added_date kept)"""
    items = [I.encode_entry_urls(it) for it in existing if isinstance(it, dict)]
    by_url = {it.get("archive_url"): it for it in items}
    added = updated = 0
    for e in new:
        I.encode_entry_urls(e)
        old = by_url.get(e["archive_url"])
        if old is None:
            items.append(e)
            by_url[e["archive_url"]] = e
            added += 1
            continue
        for k in ("size_bytes", "sha1", "requires_auth", "files", "magic", "inspected", "_found_by", "_source"):
            if k in e:
                old[k] = e[k]
            elif k in ("requires_auth", "inspected"):
                old.pop(k, None)
        for k in ("sha256", "title_id", "game_title", "install_path", "content_type"):
            if k in e and not old.get(k):
                old[k] = e[k]
        updated += 1
    return [ordered(it) for it in items], added, updated


# ------------------------------------------------------------------ files on disk
def load_user_file(path):
    if not os.path.exists(path):
        return {"schema": SCHEMA, "items": []}
    with open(path, encoding="utf-8-sig") as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        raise ValueError("it isn't an %s file (no \"items\" list)" % SCHEMA)
    if doc.get("schema") not in (None, SCHEMA):
        raise ValueError("its schema is %r, not %s" % (doc.get("schema"), SCHEMA))
    return doc


def load_entries_dir(edir):
    """entries_dlc\\**\\*.json -> [(path, entry)]"""
    out = []
    if not os.path.isdir(edir):
        return out
    for dirpath, dirnames, filenames in os.walk(edir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames, key=str.lower):
            if fn.lower().endswith(".json") and not fn.startswith("."):
                p = os.path.join(dirpath, fn)
                try:
                    with open(p, encoding="utf-8-sig") as f:
                        e = json.load(f)
                except (OSError, ValueError) as x:
                    say("  note: %s can't be read (%s) - left as it is" % (os.path.relpath(p, edir), x))
                    continue
                if isinstance(e, dict):
                    out.append((p, e))
    return out


def published_dlc(repo):
    """the folder's own dlc.json -> (its links, encoded; its item ids)"""
    urls, ids = set(), set()
    try:
        with open(os.path.join(repo, "dlc.json"), encoding="utf-8-sig") as f:
            doc = json.load(f)
        base = doc.get("base_url") if isinstance(doc.get("base_url"), str) else ""
        for t in (doc.get("titles") or {}).values():
            for it in (t.get("items") or []) if isinstance(t, dict) else []:
                if not isinstance(it, dict):
                    continue
                u = it.get("archive_url")
                if isinstance(u, str) and u:
                    if base and not urllib.parse.urlsplit(u).scheme:
                        u = urllib.parse.urljoin(base, u)
                    urls.add(I.url_encode(u))
                if isinstance(it.get("id"), str):
                    ids.add(it["id"])
    except (OSError, ValueError, AttributeError):
        pass
    return urls, ids


def write_bytes(path, data):
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)


def ensure_gitignore(repo, dry):
    """user_dlc_sources.json (+ .bak) in .gitignore, keeping its BOM and line ends -> (lines added, git tracks it already)"""
    path = os.path.join(repo, ".gitignore")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
    text = raw[len(bom):].decode("utf-8", "replace")
    nl = "\r\n" if "\r\n" in text else "\n"
    have = {ln.strip().lstrip("/") for ln in text.splitlines()}
    add = [ln for ln in GITIGNORE_LINES if ln not in have]
    tracked = False
    try:
        with open(os.path.join(repo, ".git", "index"), "rb") as f:
            tracked = GITIGNORE_LINES[0].encode() + b"\x00" in f.read()
    except OSError:
        pass
    if add and not dry:
        body = text
        if body and not body.endswith("\n"):
            body += nl
        if body:
            body += nl
        body += "# your own add-on links (import_dlc.py): they stay on your PC" + nl + nl.join(add) + nl
        write_bytes(path, bom + body.encode("utf-8"))
    return add, tracked


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description="Turn up to 12 HTTP(S) links to Xbox 360 add-on packages (DLC) into Artemis 360 "
                                             "add-on entries (user_dlc_sources.json, or entries_dlc\\ with --to-entries-dlc).",
                                 epilog="Created by V\u00a3XN\u00d8IR.")
    ap.add_argument("-o", "--output", default=DEFAULT_OUT, help="the file to write (default %(default)s here)")
    ap.add_argument("--to-entries-dlc", action="store_true",
                    help="write entries_dlc\\<title ID>\\<id>.json files for build_dlc.bat (the public dlc.json) instead")
    ap.add_argument("--entries-dir", default=ENTRIES_DIR, help="the folder --to-entries-dlc writes (default %(default)s)")
    ap.add_argument("--links", help="read the links from this text file instead of asking (one per line, # = comment)")
    ap.add_argument("--title-id", help="the title ID for files that have none in their name or link (asked if left out)")
    ap.add_argument("--allow-type", action="append", metavar="HEX",
                    help="also take raw packages of this add-on type: 00030000 themes, 00020000 gamer pictures, 00009000 avatar items")
    ap.add_argument("--keyword", help="for folders and items with many files: keep names with these words (-word leaves out)")
    ap.add_argument("--ext", help="for folders and items with many files: keep these types (zip 7z rar package)")
    ap.add_argument("--subfolders", action="store_true", help="also read a folder page's subfolders (one level) without asking")
    ap.add_argument("--quick", action="store_true", help="trust item metadata sizes (no request per archive)")
    ap.add_argument("--yes", action="store_true", help="take every default without asking")
    ap.add_argument("--dry-run", action="store_true", help="show what would be written, write nothing")
    ap.add_argument("--recheck", action="store_true", help="also check again the files already in your list and update their entries")
    ap.add_argument("--timeout", type=float, default=20)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    if I is None:
        print("import_dlc %s: %s. Nothing was written." % (VERSION, I_ERROR))
        return 1
    allowed = set()
    for t in a.allow_type or []:
        try:
            v = int(t, 16)
        except ValueError:
            v = -1
        if v not in EXTRA_TYPES:
            say("--allow-type %s: only %s" % (t, ", ".join("%08X (%s)" % kv for kv in sorted(EXTRA_TYPES.items()))))
            return 1
        allowed.add(v)
    I.TIMEOUT[0] = a.timeout
    asker = I.Asker(a.yes)
    say("import_dlc %s - add-on (DLC) links -> Artemis 360 add-on entries - created by V\u00a3XN\u00d8IR" % VERSION)
    entries_mode = a.to_entries_dlc
    if entries_mode:
        edir = os.path.abspath(a.entries_dir)
        repo = os.path.dirname(edir)
        olds_paths = load_entries_dir(edir)
        olds = [e for _, e in olds_paths]
        try:
            where = os.path.relpath(edir) if not os.path.relpath(edir).startswith("..") else edir
        except ValueError:                           # another drive (Windows)
            where = edir
        doc = None
    else:
        out = os.path.abspath(a.output)
        repo = os.path.dirname(out)
        try:
            doc = load_user_file(out)
        except (OSError, ValueError) as x:
            say("%s can't be read (%s). Fix or move it first - nothing was changed." % (out, x))
            return 1
        olds = [it for it in doc["items"] if isinstance(it, dict)]
        where = os.path.basename(out)
    known = set()                                    # every link already in the list: never checked again (unless --recheck)
    for it in olds:
        if isinstance(it.get("archive_url"), str):
            known.add(I.url_encode(it["archive_url"]))
    pub_urls, pub_ids = published_dlc(repo)
    games = known_games(repo)
    by_source = {}
    for it in olds:
        by_source.setdefault(it.get("_source") or "", []).append(it)
    before = [u for u in sorted(by_source, key=lambda u: -len(by_source[u])) if u.startswith(("http://", "https://"))]
    if entries_mode:
        say("--to-entries-dlc: one file per add-on in %s\\<title ID>\\ - build_dlc.bat puts them in the folder's (public) dlc.json." % where)
    if olds:
        say("%s has %s already, from %s:" % (where, I.plural(len(olds), "add-on"), I.plural(len(before), "link")))
        for u in before[:15]:
            say("  %6s  %s" % (format(len(by_source[u]), ","), I.short(u, 80)))
        if len(before) > 15:
            say("          ... and %d more" % (len(before) - 15))
        say("They stay as they are. Paste what you forgot%s." % (
            " - files already in the list aren't checked again" if not a.recheck else " (--recheck: links already in the list are checked again)"))
    say("")
    links = I.read_links(asker, a.links, before)
    if not links:
        say("No links - nothing written.")
        return 1
    today = time.strftime("%Y-%m-%d")
    taken = {str(it.get("id")) for it in olds if it.get("id")} | pub_ids
    existing_by_url = {I.url_encode(it["archive_url"]): it for it in olds if isinstance(it.get("archive_url"), str)}
    new, skipped, kept_known, in_public = [], [], [0], [0]
    sub_answer = [a.subfolders or None]
    prefix = "" if entries_mode else I.ID_PREFIX

    def ask_sub(n, has_files):
        if sub_answer[0] is None:
            sub_answer[0] = asker.yesno("  The folder has %s. Look inside %s too (one level down)?" % (
                I.plural(n, "subfolder"), "it" if n == 1 else "them"), not has_files)
        return sub_answer[0]

    for no, (link, notes) in enumerate(links, 1):
        say("[%d/%d] %s" % (no, len(links), I.short(link)))
        for n in notes:
            say("  note: %s" % n)
        sub_answer[0] = a.subfolders or None
        src = I.expand(link, ask_sub)
        for n in src.notes:
            say("  note: %s" % n)
        multi = []
        if src.files:
            src.files, dropped = I.group_volumes(src.files)
            if dropped:
                say("  note: %s left out (RAR volumes without their first volume)" % I.plural(dropped, "volume"))
            multi = [f for f in src.files if f.parts]
            src.files = [f for f in src.files if not f.parts]
            for f in multi:
                say("  left out %s: a RAR in %d volumes - the store's add-on downloads take one file; repack it as one "
                    ".zip / .7z / .rar" % (I.title_from(f.name)[:50], 1 + len(f.parts)))
            if not src.files and not src.why:
                src.why = "only RAR sets split in volumes" if multi else "only later volumes of a RAR set"
        if src.files:
            pub = [f for f in src.files if I.url_encode(f.url) in pub_urls]
            if pub:
                src.files = [f for f in src.files if I.url_encode(f.url) not in pub_urls]
                in_public[0] += len(pub)
                say("  %s already in the folder's dlc.json - left out" % I.plural(len(pub), "file"))
        if src.files and not a.recheck:
            had = [f for f in src.files if I.url_encode(f.url) in known]
            if had:
                src.files = [f for f in src.files if I.url_encode(f.url) not in known]
                kept_known[0] += len(had)
                say("  %s already in your list - left as %s, not checked again%s" % (
                    I.plural(len(had), "file"), "it is" if len(had) == 1 else "they are", "" if src.files else " (nothing new in this link)"))
                if not src.files:
                    say("")
                    continue
        if not src.files:
            say("  skipped: %s" % (src.why or "nothing usable in it"))
            skipped.append((link, src.why))
            say("")
            continue
        files = I.choose_files(asker, src, a)
        if not files:
            say("  skipped: no files picked")
            say("")
            continue
        if len(files) + len(new) > I.MAX_FILES:
            say("  only %d more entries fit in one run - the rest of this link is left out" % (I.MAX_FILES - len(new)))
            files = files[:I.MAX_FILES - len(new)]
        if len(files) == 1 and files[0].found_by == "direct link" and files[0].ftype == "rar":
            I.find_more_volumes(files[0])
            if files[0].parts:
                say("  left out %s: a RAR in %d volumes - the store's add-on downloads take one file; repack it as one "
                    ".zip / .7z / .rar" % (I.title_from(files[0].name)[:50], 1 + len(files[0].parts)))
                skipped.append((link, "a RAR split in volumes"))
                say("")
                continue
        need = [f for f in files if not (a.quick and f.size is not None and f.found_by == "item metadata" and f.ftype != "stfs?")]
        if need:
            say("  checking %s (size, login, package header) ..." % I.plural(len(need), "file"))
            with concurrent.futures.ThreadPoolExecutor(max_workers=I.WORKERS) as pool:
                list(pool.map(lambda f: probe(f, allowed), need))
        for f in files:
            if f.drop:
                say("  left out %s: %s" % (I.title_from(f.name)[:50], f.drop))
        files = [f for f in files if not f.drop]
        # title ID, name and game name for each file
        infos, missing = [], []
        for f in files:
            if f.stfs:
                h = f.stfs
                fname, ftid, _ = parse_name(f.name)
                nm = h["name"] or fname
                if re.match(r"^[0-9A-Fa-f]{16,42}$", stem_of(f.name)) and h["name"]:
                    nm = h["name"]                               # named by its content ID: the header's name reads better
                if ftid and ftid != h["title_id"]:
                    f.note = "the name says title ID %s, the header %s - the header's is used" % (ftid, h["title_id"])
                info = {"tid": h["title_id"], "ct": h["content_type"], "name": nm or "Add-on",
                        "game": games.get(h["title_id"]) or h.get("title_name") or ""}
            else:
                name, tid, whole = parse_name(f.name)
                game = name if whole else ""
                if not tid:
                    tid, game = tid_from_link(f.url, src.label if isinstance(src.label, str) else "")
                info = {"tid": tid, "ct": CT_DLC, "name": name or I.title_from(f.name), "game": game}
                if tid:
                    info["game"] = games.get(tid) or info["game"]
                else:
                    missing.append((f, info))
            infos.append((f, info))
        ask_title_ids(asker, a, missing)
        for f, info in missing:
            if info["tid"]:
                info["game"] = games.get(info["tid"]) or info["game"]
        lost = [f for f, info in infos if not info["tid"]]
        if lost:
            say("  left out %s with no title ID" % I.plural(len(lost), "file"))
        infos = [(f, info) for f, info in infos if info["tid"]]
        if not infos:
            skipped.append((link, "nothing usable in it"))
            say("  skipped: nothing usable in it")
            say("")
            continue
        locked = [f for f, _ in infos if f.auth]
        total = sum(f.size for f, _ in infos if f.size is not None)
        tids = sorted({info["tid"] for _, info in infos})
        say("  %s for %s, %s%s" % (I.plural(len(infos), "add-on"), I.plural(len(tids), "game"),
                                   I.fmt_size(total) if total else "size unknown",
                                   ", %d need%s a login (lock badge)" % (len(locked), "s" if len(locked) == 1 else "") if locked else ""))
        for t in tids[:6]:
            names = [info["name"] for _, info in infos if info["tid"] == t]
            g = next((info["game"] for _, info in infos if info["tid"] == t and info["game"]), "")
            say("    %s  %s: %s" % (t, (g or "(game not named)")[:40], ", ".join(n[:30] for n in names[:3]) + (" ..." if len(names) > 3 else "")))
        if len(tids) > 6:
            say("    ... and %d more games" % (len(tids) - 6))
        for f in locked[:3]:
            say("    login: %s - %s" % (I.title_from(f.name)[:50], f.auth))
        for f, _ in infos:
            if f.note:
                say("    note: %s - %s" % (I.title_from(f.name)[:50], f.note))
            if f.range_ok is False and not f.auth:
                say("    note: %s - the server doesn't do Range: no resume or extra connections on the console" % I.title_from(f.name)[:50])
            if not f.sha256 and (f.listed_sums or f.found_by in ("direct link", "folder page")):
                I.find_sha256(f, blind=f.found_by == "direct link")
        for f, info in infos:
            e = make_entry(f, info, today, link)
            old = existing_by_url.get(I.url_encode(f.url))
            if old and old.get("id"):
                e["id"] = old["id"]
                e["added_date"] = old.get("added_date") or today
                e["name"] = old.get("name") or e["name"]            # your own name kept
            else:
                e["id"] = make_id(info["tid"], e["name"], f.url, taken, prefix)
                taken.add(e["id"])
            new.append(ordered(e))
        say("")
    if not new:
        bits = []
        if kept_known[0]:
            bits.append("%s already in your list" % I.plural(kept_known[0], "file"))
        if in_public[0]:
            bits.append("%s already in dlc.json" % I.plural(in_public[0], "file"))
        say("Nothing new to add%s - nothing written." % (" (%s)" % ", ".join(bits) if bits else ""))
        return 1
    items, added, updated = merge(olds, new)
    bad = I.safety_check(items)
    if bad:
        say("Stopped before writing: something that looks like a login is in an entry (%s). Nothing was written." % "; ".join(bad[:3]))
        return 1
    new_urls = {e["archive_url"] for e in new}
    problems = []
    for it in items:
        if it.get("archive_url") in new_urls:
            for p in check_entry(it):
                problems.append((it, p))
    if problems:
        for it, p in problems[:10]:
            say("  %s: %s" % (it.get("id"), p))
        drop = {id(it) for it, _ in problems}
        items = [it for it in items if id(it) not in drop]
        say("  %s left out (the store would refuse %s)." % (I.plural(len(drop), "add-on"), "it" if len(drop) == 1 else "them"))
    say("Add-ons: %d new, %d updated, %d kept as they were (%s in %s)%s." % (
        added, updated, len(items) - added - updated, I.plural(len(items), "add-on"), where,
        "; %s found already in the list weren't checked again" % I.plural(kept_known[0], "file") if kept_known[0] else ""))
    nauth = sum(1 for e in new if e.get("requires_auth"))
    nosize = sum(1 for e in new if "size_bytes" not in e)
    nogame = sorted({e["title_id"] for e in new if e["title_id"] not in games})
    if nauth:
        say("  %d need%s a login: on the console %s a lock and %s the login in Hdd1:\\Artemis360\\auth.cfg." % (
            nauth, "s" if nauth == 1 else "", "it shows" if nauth == 1 else "they show", "uses" if nauth == 1 else "use"))
    if nosize:
        say("  %d without a size: the console's free-space check is skipped for them." % nosize)
    if nogame and games:
        say("  %s not in catalog.json or games_index.json (%s%s): the store shows add-ons on a game's page." % (
            I.plural(len(nogame), "title ID"), ", ".join(nogame[:6]), " ..." if len(nogame) > 6 else ""))
    if skipped:
        say("  %s skipped (above)." % I.plural(len(skipped), "link"))
    if a.dry_run:
        say("Dry run: nothing written.")
        return 0
    target = where if not entries_mode else "%s\\ (%s)" % (where, I.plural(added + updated, "file"))
    if not a.yes and not asker.yesno("Write %s?" % target, True):
        say("Nothing written.")
        return 1
    if entries_mode:
        path_of = {I.url_encode(e["archive_url"]): p for p, e in olds_paths if isinstance(e.get("archive_url"), str)}
        wrote = 0
        for it in items:
            if it.get("archive_url") not in new_urls:
                continue
            p = path_of.get(it["archive_url"]) or os.path.join(edir, it["title_id"].upper(), it["id"] + ".json")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            write_bytes(p, (json.dumps(it, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
            wrote += 1
        say("Wrote %s in %s." % (I.plural(wrote, "file"), edir))
        say("Next: build.bat if your catalog changed, then build_dlc.bat - it reads entries_dlc\\ and writes the folder's dlc.json"
            " (public: it goes to GitHub with the repo).")
        return 0
    doc_out = {"schema": SCHEMA,
               "about": "Your own add-on (DLC) links for Artemis 360, made by import_dlc.py %s (created by V\u00a3XN\u00d8IR). "
                        "build_catalog.py local (build_local.bat) merges them with dlc.json into local_catalog\\Artemis360\\dlc.json "
                        "for your USB drive; the folder's own dlc.json isn't changed. Never put a login, cookie or token in here." % VERSION,
               "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "items": items}
    I.write_json(out, doc_out)
    say("Wrote %s (%s)." % (out, I.plural(len(items), "add-on")))
    add, tracked = ensure_gitignore(repo, False)
    if add:
        say("  .gitignore: added %s, so it stays on your PC." % " and ".join(add))
    if tracked:
        say("  note: git already tracks %s - .gitignore doesn't change that; run  git rm --cached %s  once." % (
            GITIGNORE_LINES[0], GITIGNORE_LINES[0]))
    say("Next: build_local.bat (py build_catalog.py local .) merges them into local_catalog\\Artemis360\\dlc.json for your USB drive.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped - nothing was written.")
        sys.exit(130)
