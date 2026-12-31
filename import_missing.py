#!/usr/bin/env python3
"""
import_missing.py 1.0 - hunt your own storage links for the games your Artemis 360 catalog still has no download for,
and add only those to user_sources.json. Python 3 standard library only. Created by V\u00a3XN\u00d8IR.

    import_missing.bat                                (asks for the links)
    py import_missing.py --links links.txt            (one link per line, # = comment)
    py import_missing.py --missing still_missing.txt  (carry on from the list an earlier run saved)

1. The targets. It reads a "missing downloads" report: missing_downloads.csv in this folder (--missing picks another;
   with no missing_downloads.csv here, a .csv whose name has "missing" and "download" in it is used). The CSV needs a
   Title ID column; Title, Type and Status are used when they're there. Rows whose Status is "No download" are hunted;
   "Under shared indie ID 584E07D2" and "Under another title ID" rows only with --include-aliases. A .txt list (one
   title ID per line, "TID<tab>Title<tab>Type" - what --still-missing writes) is hunted whole. Title IDs that already
   have a game download in user_sources.json, local_catalog\\Artemis360\\catalog.json, local_catalog\\Artemis360\\
   imported_catalog.json, catalog.json or entries\\*.json are left out (a title update alone doesn't count).

2. The links (1 to 20, a blank line finishes; --links FILE; "again" = the links your user_sources.json and
   imported_catalog.json came from, which don't count toward the 20). Each can be a folder page (Apache, nginx,
   lighttpd, IIS), an nginx JSON listing, an item link (/details/<id>, /metadata/<id>; an archive.org /download/<id>/
   folder is read from its metadata too) or a direct file. Only the page's own files are taken: no parent, sort, menu
   or other-site links, no archive.org "(View Contents)" pages (they list the inside of one archive), and subfolders
   only with --subfolders (one level). There is no cap on files: every file of every link is looked at.

3. The matching costs nothing per file: the 8-hex title ID comes from the file name ("Alan Wake_4D530805_v0.0.0.0.zip",
   "Alan Wake 4D530805.zip", "(4D530805)", "[4D530805]"), else from its folder's name. A file whose title ID isn't a
   target is skipped there and then - no request is made for games you already have. Requests go only to:
     - matched files whose size isn't in the listing (folder pages): one HEAD, for the size and a login check;
     - matched raw packages (.pirs / .live / no extension): their header, which must agree it's that game;
     - with --probe-unknown, files whose name has no title ID: a .zip's own file list (2-3 Range requests; GOD zips
       hold <title ID>\\<type>\\...) and a raw package's header. A .7z or .rar can't be read that way.
   --verify also checks matched files whose size an item's metadata already gives. A title found in one link isn't
   taken again from a later one; all of its files in that link are kept (discs, versions; --latest-only keeps the
   newest version of each). Names or folders saying DLC, TU<n>, Title Update, add-on, theme ... are left out unless
   the report's title says so too, and so are links already in your user_dlc_sources.json / dlc.json.

4. user_sources.json gets the new entries the way import_sources.py writes them, plus what it knows: id my-<title>-
   <title id>-v<version>, the title from the file name (the report's title when the ID came from a folder or a zip's
   file list, the header's name for a package named by its content ID), section xbox360, kind game, category Arcade (report Type Arcade, or a 5841xxxx title ID),
   Indie or Games, title_id, version, package_type, archive_url (UTF-8 percent-encoded, as import_sources.py 1.4),
   size_bytes, sha1, requires_auth (a 401/403, a sign-in page, or an item / file marked restricted or private).
   Nothing in the file changes but the new entries; .part + .bak as import_sources.py. .gitignore gets a
   user_sources.json line, so the file stays on your PC (if git already tracks it, it says what to do).
   The kind is "game" for Arcade titles too: build_catalog.py and the console know game, port, patch, homebrew,
   title_update and dlc only - the console drops an item with any other kind.

Logins: as import_sources.py - nothing signs in, no login, cookie or token is ever sent or written.

Then build_local.bat (py build_catalog.py local .) puts them in local_catalog\\Artemis360\\catalog.json.
Needs import_sources.py 1.4 or later next to it (the link reading, encoding and login rules are its own).
"""
import argparse, codecs, concurrent.futures, csv, hashlib, importlib.util, io, json, os, re, sys, threading, time, \
    unicodedata, urllib.parse

VERSION = "1.0"
MAX_LINKS = 20
DEFAULT_MISSING = "missing_downloads.csv"
DEFAULT_OUT = "user_sources.json"
STILL_MISSING = "still_missing.txt"
SCHEMA = "artemis.user_sources/1"
WORKERS = 8
CLEAN_ID_MAX = 61                       # "my-" + 61 = 64, the catalog's id limit (import_and_split.py's rule)
HAVE_FILES = (os.path.join("local_catalog", "Artemis360", "catalog.json"),
              os.path.join("local_catalog", "Artemis360", "imported_catalog.json"), "catalog.json")
ADDON_FILES = ("user_dlc_sources.json", "dlc.json", os.path.join("local_catalog", "Artemis360", "dlc.json"))
BEFORE_FILES = (os.path.join("local_catalog", "Artemis360", "imported_catalog.json"),)
GITIGNORE_LINES = ("user_sources.json", "user_sources.json.bak")
ZIP_TAIL = 65536 + 22                   # a zip's end record and its comment
ZIP_CD_CAP = 4 << 20                    # the most of a zip's file list read (the title ID folder comes first)
ZIP_NAMES = 4000
GAME_TYPES = ("00007000", "00005000", "000D0000", "00004000", "00080000")   # content folders a game lives in

# "<Game Title>_<TITLEID>_v<VERSION>[_<SHA-1>]" (spaces work as well as "_"; "(TITLEID)" / "[TITLEID]" too) -
# the same patterns as import_and_split.py 1.0 and build_catalog.py's local_title_id
NAME_FULL = re.compile(r"^(?P<title>.*?)[\s_]+[\[(]?(?P<tid>[0-9A-Fa-f]{8})[\])]?[\s_]+[vV](?P<ver>\d+(?:\.\d+){0,5})"
                       r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?(?P<tags>(?:[\s_]*[\[(][^\])]*[\])])*)[\s_]*$")
NAME_TID = re.compile(r"^(?P<title>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?"
                      r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?$")
NAME_SHA1 = re.compile(r"^(?P<title>.*?\S)[\s_]+(?P<sha1>[0-9A-Fa-f]{40})$")
HEX8 = re.compile(r"(?<![0-9A-Za-z])([0-9A-Fa-f]{8})(?![0-9A-Za-z])")       # a title-ID-shaped word anywhere
HEX_NAME = re.compile(r"^[0-9A-Fa-f]{16,42}$")
DISC_RE = re.compile(r"\b(?:disc|disk|dvd|cd)\s*[-_#]?\s*(\d+)\b", re.I)
ZIP_TID_DIR = re.compile(r"(?:^|/)([0-9A-Fa-f]{8})/([0-9A-Fa-f]{8})/")       # <title ID>/<content type>/...
VIEW_CONTENTS = re.compile(r"\.(?:zip|7z|rar|iso|pirs|live|con|stfs|tar|gz|tgz|xex|xbe)$", re.I)
ADDON_RE = re.compile(r"\b(dlc|tu ?\d{1,3}|title ?updates?|add ?ons?|avatar items?|gamer ?pic(?:ture)?s?|themes?)\b")
WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(10)} | {"lpt%d" % i for i in range(10)}
ORDER = ("id", "title", "section", "kind", "category", "title_id", "version", "media_id", "package_type", "archive_url",
         "archive_parts", "size_bytes", "sha256", "sha1", "base_version", "tu_file", "requires_auth", "added_date")


def _load_import_sources():
    """import_sources.py from this script's folder: the link reading, URL encoding and login rules are its own"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "import_sources.py")
    if not os.path.isfile(path):
        return None, "import_sources.py isn't next to import_missing.py (%s) - keep the two together" % os.path.dirname(path)
    try:
        spec = importlib.util.spec_from_file_location("artemis_import_sources", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as x:                       # a broken copy: say so instead of a traceback
        return None, "import_sources.py next to import_missing.py can't be loaded (%s)" % x
    try:
        ver = tuple(int(p) for p in str(getattr(mod, "VERSION", "0")).split("."))
    except ValueError:
        ver = (0,)
    if ver < (1, 4) or not hasattr(mod, "url_encode"):
        return None, "import_sources.py next to import_missing.py is %s - import_missing.py needs 1.4 or later" % (
            getattr(mod, "VERSION", "?"))
    return mod, ""


IS, IS_ERROR = _load_import_sources()
REQUESTS, REQ_LOCK = [0], threading.Lock()

if IS:
    _plain_http = IS.http

    def _counted_http(*args, **kw):              # every request import_sources.py makes for us goes through here
        with REQ_LOCK:
            REQUESTS[0] += 1
        return _plain_http(*args, **kw)

    IS.http = _counted_http


def say(s=""):
    print(s, flush=True)


def plural(n, word, many=None):
    return "%s %s" % (format(n, ","), word if n == 1 else (many or word + "s"))


def short(url, width=90):
    return url if len(url) <= width else url[:width // 2 - 2] + " ... " + url[-(width // 2 - 3):]


def utf8_cut(s, limit):
    b = s.encode("utf-8")
    return s if len(b) <= limit else b[:limit].decode("utf-8", "ignore").rstrip()


# ------------------------------------------------------------------ names (import_and_split.py 1.0's rules)
def tid_ok(tid, strict):
    t = tid.upper()
    if t in ("00000000", "FFFFFFFF"):
        return False
    if strict:
        return True
    if not re.search(r"\d", t):
        return False                                  # ACCEDED, FACADE00 ... : a word, not a title ID
    if t.isdigit() and re.match(r"^(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$", t):
        return False                                  # 20061122: a date
    return True


def stem_of(name):
    base = urllib.parse.unquote(name).rstrip("/").rsplit("/", 1)[-1]
    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
    return re.sub(r"\.(zip|7z|rar|pirs|live|con|stfs)$", "", base, flags=re.I)


def tidy_title(s):
    s = s.replace("_", " ")
    s = re.sub(r"[(\[]\s*[)\]]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" -._,;:|\u2013\u2014")


def parse_name(name):
    """-> (title, title_id, version without v, sha1) from a file name"""
    stem = stem_of(name)
    m = NAME_FULL.match(stem)
    if m and tid_ok(m.group("tid"), True):
        title = tidy_title(m.group("title") + " " + (m.group("tags") or ""))
        return title or tidy_title(stem), m.group("tid").upper(), m.group("ver"), (m.group("sha1") or "").upper()
    m = NAME_TID.match(stem)
    if m and tid_ok(m.group("tid"), False):
        return tidy_title(m.group("title")) or tidy_title(stem), m.group("tid").upper(), "", (m.group("sha1") or "").upper()
    m = NAME_SHA1.match(stem)
    if m:
        return tidy_title(m.group("title")) or tidy_title(stem), "", "", m.group("sha1").upper()
    return tidy_title(stem), "", "", ""


def words_tids(text):
    """title-ID-shaped words in a text, in order"""
    return [t.upper() for t in HEX8.findall(text or "") if tid_ok(t, False)]


def version_key(version):
    parts = [int(p) for p in (version or "").lstrip("vV").split(".") if p.isdigit()]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def slug(text):
    t = re.sub(r"[\u2122\u2120\u00a9\u00ae]", "", text)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"[^a-z0-9._-]+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-._")


def make_clean_id(title, tid, version, suffix=""):
    """'Alan Wake', 4D530805, 0.0.0.1 -> alan-wake-4d530805-v0.0.0.1 (at most 61: the title part is shortened, never
    the title ID or version)"""
    tail = "-".join(x for x in (tid.lower(), slug("v" + version) if version else "", suffix) if x)
    head = slug(title)
    room = CLEAN_ID_MAX - len(tail) - 1
    head = head[:max(room, 0)].rstrip("-._")
    cid = ((head + "-" + tail) if head else tail)[:CLEAN_ID_MAX].rstrip("-._")
    if cid.split(".")[0] in WINDOWS_RESERVED:
        cid += "-item"
    return cid


def norm_words(s):
    s = urllib.parse.unquote(s or "").lower()
    return re.sub(r"[\s_\-./+:=?&#%()\[\]]+", " ", s)


def addon_words(text):
    out = set()
    for m in ADDON_RE.finditer(norm_words(text)):
        w = m.group(1).replace(" ", "")
        w = re.sub(r"^tu\d+$", "tu", w)
        w = {"titleupdates": "titleupdate", "addons": "addon", "avataritem": "avataritems", "themes": "theme"}.get(w, w)
        w = re.sub(r"^gamerpic.*$", "gamerpic", w)
        out.add(w)
    return out


# ------------------------------------------------------------------ the report
class Target(object):
    __slots__ = ("tid", "title", "type", "status")

    def __init__(self, tid, title, typ, status):
        self.tid, self.title, self.type, self.status = tid, title, typ, status


def status_kind(status):
    s = (status or "").strip().casefold()
    if not s or s == "no download":
        return "target"
    if s.startswith("under shared indie id") or s.startswith("under another title id"):
        return "alias"
    return "other"


def find_report(path, folders):
    """--missing as given, else missing_downloads.csv, else one .csv with "missing" and "download" in its name"""
    if path and path != DEFAULT_MISSING:
        return path if os.path.isfile(path) else None, ""
    for d in folders:
        p = os.path.join(d, DEFAULT_MISSING)
        if os.path.isfile(p):
            return p, ""
    for d in folders:
        try:
            names = sorted(n for n in os.listdir(d) if n.lower().endswith(".csv") and "missing" in n.lower()
                           and "download" in n.lower())
        except OSError:
            continue
        if len(names) == 1:
            return os.path.join(d, names[0]), "no %s here - using %s" % (DEFAULT_MISSING, names[0])
        if len(names) > 1:
            return None, "no %s here, and %d CSVs look like one (%s): name one with --missing" % (
                DEFAULT_MISSING, len(names), ", ".join(names[:3]))
    return None, ""


def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def load_report(path, include_aliases):
    """-> (targets {tid: Target}, aliases {tid: Target} not hunted, stats)"""
    text = read_text(path)
    st = {"rows": 0, "bad": 0, "dupes": 0, "target": 0, "alias": 0, "other": 0, "other_names": {}, "status_col": False}
    targets, aliases, rows = {}, {}, []
    first = next((ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
    is_csv = path.lower().endswith((".csv", ".tsv")) or bool(re.match(r"^\ufeff?\"?title\s*_?id\"?\s*[,;]|^[^\t]*[,;]\s*\"?title\s*_?id\b",
                                                                  first, re.I))
    if is_csv:
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rd = csv.reader(io.StringIO(text), dialect)
        head = next(rd, [])
        col = {}
        for i, h in enumerate(head):
            k = re.sub(r"[\s_\-]+", "", h.strip().lower())
            if k in ("titleid", "tid", "id") and "tid" not in col:
                col["tid"] = i
            elif k in ("title", "name", "game", "gametitle") and "title" not in col:
                col["title"] = i
            elif k in ("type", "kind") and "type" not in col:
                col["type"] = i
            elif k == "status" and "status" not in col:
                col["status"] = i
        st["status_col"] = "status" in col
        if "tid" not in col:
            raise ValueError("it has no Title ID column (its first row is: %s)" % ", ".join(head)[:120])
        cell = lambda r, k: r[col[k]].strip() if k in col and col[k] < len(r) else ""
        for r in rd:
            if not any(c.strip() for c in r):
                continue
            rows.append((cell(r, "tid"), cell(r, "title"), cell(r, "type"), cell(r, "status")))
    else:
        for ln in text.splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            cols = [c.strip() for c in ln.split("\t")]
            m = HEX8.search(cols[0]) or HEX8.search(s)
            tid = m.group(1) if m else cols[0]
            title = cols[1] if len(cols) > 1 else s.replace(tid, "").strip(" \t-:|")
            rows.append((tid, title, cols[2] if len(cols) > 2 else "", ""))
    for tid, title, typ, status in rows:
        st["rows"] += 1
        if not re.match(r"^[0-9A-Fa-f]{8}$", tid) or not tid_ok(tid, True):
            st["bad"] += 1
            continue
        tid = tid.upper()
        if tid in targets or tid in aliases:
            st["dupes"] += 1
            continue
        k = status_kind(status)
        t = Target(tid, title or tid, typ, status)
        if k == "target" or (k == "alias" and include_aliases):
            targets[tid] = t
            st["target" if k == "target" else "alias"] += 1
        elif k == "alias":
            aliases[tid] = t
            st["alias"] += 1
        else:
            st["other"] += 1
            st["other_names"][status] = st["other_names"].get(status, 0) + 1
    return targets, aliases, st


# ------------------------------------------------------------------ what you have already
def json_items(path):
    """-> the "items" of a catalog-shaped JSON file (None if it isn't one)"""
    with open(path, encoding="utf-8-sig") as f:
        doc = json.load(f)
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        return [it for it in doc["items"] if isinstance(it, dict)]
    return None


def item_tid(it):
    """an entry's title ID: its title_id, else the one in its title (import_sources.py 1.0 entries have none), else in
    its link's file name"""
    t = it.get("title_id")
    if isinstance(t, str) and re.match(r"^[0-9A-Fa-f]{8}$", t):
        return t.upper()
    for s in (it.get("title"), IS.last_name(it["archive_url"]) if isinstance(it.get("archive_url"), str) else ""):
        if isinstance(s, str) and s:
            tid = parse_name(s)[1]
            if tid:
                return tid
    return ""


def is_game_download(it):
    kind = it.get("kind") or "game"
    return kind not in ("title_update", "dlc") and it.get("package_type") not in ("raw_tu", "title_update") and \
        not it.get("dir_only") and bool(it.get("archive_url") or it.get("archive_parts"))


def item_links(it):
    out = []
    if isinstance(it.get("archive_url"), str):
        out.append(IS.url_encode(it["archive_url"]))
    out += [IS.url_encode(u) for u in it.get("archive_parts") or [] if isinstance(u, str)]
    return out


def load_have(root, out_items, out_name):
    """-> ({source: set of title IDs with a game download}, links already in a catalog, [notes])"""
    by_src, links, notes = {}, set(), []

    def take(name, items):
        s = by_src.setdefault(name, set())
        for it in items:
            if is_game_download(it):
                tid = item_tid(it)
                if tid:
                    s.add(tid)
            links.update(item_links(it))

    take(out_name, out_items)
    for rel in HAVE_FILES:
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            continue
        try:
            items = json_items(p)
        except (OSError, ValueError) as x:
            notes.append("%s can't be read (%s) - its games aren't counted as yours" % (rel, x))
            continue
        if items is not None:
            take(rel.replace(os.sep, "\\"), items)
    ed = os.path.join(root, "entries")
    if os.path.isdir(ed):
        items = []
        for n in sorted(os.listdir(ed)):
            if n.lower().endswith(".json"):
                try:
                    with open(os.path.join(ed, n), encoding="utf-8-sig") as f:
                        e = json.load(f)
                    if isinstance(e, dict):
                        items.append(e)
                except (OSError, ValueError):
                    pass
        take("entries\\", items)
    return by_src, links, notes


def collect_urls(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("archive_url",) and isinstance(v, str):
                out.add(IS.url_encode(v))
            elif k == "archive_parts" and isinstance(v, list):
                out.update(IS.url_encode(u) for u in v if isinstance(u, str))
            else:
                collect_urls(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_urls(v, out)


def load_addon_links(root):
    out = set()
    for rel in ADDON_FILES:
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8-sig") as f:
                    collect_urls(json.load(f), out)
            except (OSError, ValueError):
                pass
    return out


def links_before(out_items, root):
    """the links your entries came from (their _source), most entries first"""
    count = {}
    for it in out_items:
        s = it.get("_source")
        if isinstance(s, str) and s.startswith(("http://", "https://")):
            count[s] = count.get(s, 0) + 1
    for rel in BEFORE_FILES:
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            try:
                for it in json_items(p) or []:
                    s = it.get("_source")
                    if isinstance(s, str) and s.startswith(("http://", "https://")):
                        count[s] = count.get(s, 0) + 1
            except (OSError, ValueError):
                pass
    return sorted(count, key=lambda u: (-count[u], u)), count


# ------------------------------------------------------------------ reading a link (no request per file)
def ia_folder(link):
    """an archive.org /download/<id>[/sub/] folder link -> (id, sub) - read from the item's metadata, not its page"""
    u = urllib.parse.urlsplit(link)
    host = u.netloc.lower().split(":")[0]
    if not (host == "archive.org" or host.endswith(".archive.org")):
        return None
    m = re.match(r"^/download/([^/]+)/?(.*)$", u.path)
    if not m:
        return None
    rest = urllib.parse.unquote(m.group(2))
    last = rest.rstrip("/").rsplit("/", 1)[-1]
    if rest and not rest.endswith("/") and IS.file_type(last) in ("zip", "7z", "rar", "rvol"):
        return None                                   # a file: read as a direct link
    return urllib.parse.unquote(m.group(1)), rest.strip("/")


def read_metadata(src, meta_url, ident, only=""):
    r = IS.http(meta_url, cap=IS.META_CAP)
    why = IS.auth_reason(r)
    if why:
        src.why = "the metadata link %s - its file list can't be read without a login" % why
        return False
    if r.status != 200:
        src.why = "the metadata link answers %s" % (r.note or "HTTP %s" % r.status)
        return False
    data = IS.json_or_none(r.body)
    if data is None:
        src.why = "the metadata link doesn't answer JSON"
        return False
    IS.from_metadata(src, meta_url, ident, only, data)
    return True


def scan_link(link, a):
    """-> import_sources Source with the files a link holds (no request per file); .kind, .vc, .subs_left"""
    src = IS.Source(link)
    src.kind, src.vc, src.subs_left = "page", 0, 0
    ia = ia_folder(link)
    if ia:
        ident, sub = ia
        u = urllib.parse.urlsplit(link)
        meta_url = "%s://%s/metadata/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""))
        say("  reading the item's file list: %s" % short(meta_url))
        if read_metadata(src, meta_url, ident):
            src.kind = "metadata"
            if sub:
                src.files = [f for f in src.files if f.name.startswith(sub + "/")]
                if not src.files:
                    src.why = "%s has no .zip/.7z/.rar or Xbox package files in %s/" % (ident, sub)
            return src
        say("  (%s - reading the page instead)" % src.why)
        src = IS.Source(link)
        src.kind, src.vc, src.subs_left = "page", 0, 0
    if IS.meta_url_of(link):
        mu = IS.meta_url_of(link)
        if mu[0] != link.split("?", 1)[0].rstrip("/"):
            say("  reading the item's file list: %s" % short(mu[0]))
        read_metadata(src, mu[0], mu[1], mu[2])
        src.kind = "metadata"
        return src
    return scan_page(src, link, a)


def scan_page(src, link, a):
    name = IS.last_name(link)
    ft = IS.file_type(name) if not link.endswith("/") else None
    if ft in ("zip", "7z", "rar") or (ft == "stfs?" and name.lower().endswith(IS.PKG_EXT)):
        src.files.append(IS.FileItem(link, name, ft, found_by="direct link"))
        src.kind = "direct"
        return src
    if ft == "rvol":
        src.why = "that's a later volume of a RAR set - paste the link of its .rar (first volume)"
        return src
    r = IS.read_page(link)
    why = IS.auth_reason(r)
    if why:
        src.why = "it %s - a folder needs to be readable without a login" % why
        return src
    if r.status in (404, 410):
        src.why = "not found (HTTP %d)" % r.status
        return src
    if r.status not in (200, 206):
        src.why = r.note or "the server answers HTTP %s" % r.status
        return src
    body, final = r.body, r.url
    if r.ctype.endswith("json") or body[:1] in (b"{", b"["):
        data = IS.json_or_none(body)
        if isinstance(data, dict) and isinstance(data.get("files"), list):
            m = re.match(r"^/(?:metadata|details)/([^/]+)", urllib.parse.urlsplit(final).path)
            IS.from_metadata(src, final, urllib.parse.unquote(m.group(1)) if m else name, "", data)
            src.kind = "metadata"
            return src
        if isinstance(data, list) and data and all(isinstance(e, dict) and "name" in e for e in data):
            IS.from_nginx_json(src, final, data)
            src.label = urllib.parse.urlsplit(final).path
            return more_folders(src, a)
        if data is not None:
            src.why = "it answers JSON, but not a file list Artemis knows (an item's \"files\" or an nginx listing)"
            return src
    if r.ctype in ("text/html", "application/xhtml+xml") or body[:256].lstrip().lower().startswith((b"<!doctype html", b"<html")):
        IS.add_page_files(src, body, final)
        src.label = urllib.parse.unquote(urllib.parse.urlsplit(final).path)
        if not src.files and not src.sub and IS.looks_like_login(body):
            src.why = "it gives a sign-in page - a folder needs to be readable without a login"
            return src
        return more_folders(src, a)
    h = IS.stfs_header(body)
    if h:
        src.files.append(IS.FileItem(link, r.disposition_name or name, "stfs?", r.size, found_by="direct link"))
        src.kind = "direct"
        return src
    dn = r.disposition_name or IS.last_name(final)
    if IS.file_type(dn) in ("zip", "7z", "rar"):
        src.files.append(IS.FileItem(link, dn, IS.file_type(dn), r.size, found_by="direct link"))
        src.kind = "direct"
        return src
    src.why = "it isn't a .zip/.7z/.rar, an Xbox package or a folder page (%s)" % (r.ctype or "no content type")
    return src


def more_folders(src, a):
    """real subfolders one level down with --subfolders; "(View Contents)" links (x.zip/) never"""
    subs = []
    for s in dict.fromkeys(src.sub):
        if VIEW_CONTENTS.search(urllib.parse.unquote(s.rstrip("/").rsplit("/", 1)[-1])):
            src.vc += 1
        else:
            subs.append(s)
    src.sub = []
    if subs and not a.subfolders:
        src.subs_left = len(subs)
    elif subs:
        for n, s in enumerate(subs[:IS.MAX_PAGES], 1):
            say("    folder %d of %d: %s" % (n, min(len(subs), IS.MAX_PAGES), short(urllib.parse.unquote(urllib.parse.urlsplit(s).path), 70)))
            r = IS.read_page(s)
            if r.status != 200:
                src.notes.append("subfolder %s: %s" % (IS.last_name(s), IS.auth_reason(r) or r.note or "HTTP %s" % r.status))
                continue
            data = IS.json_or_none(r.body) if (r.ctype.endswith("json") or r.body[:1] == b"[") else None
            if isinstance(data, list):
                IS.from_nginx_json(src, r.url, data)
            else:
                IS.add_page_files(src, r.body, r.url)
            src.sub = []
        if len(subs) > IS.MAX_PAGES:
            src.notes.append("only the first %d subfolders were read" % IS.MAX_PAGES)
    if not src.files and not src.why:
        src.why = "no .zip/.7z/.rar or Xbox package files%s" % (
            " (%s not read: --subfolders reads them)" % plural(src.subs_left, "subfolder") if src.subs_left else "")
    return src


# ------------------------------------------------------------------ title IDs
def folder_parts(fi, link):
    """the folders a file sits in under the link (and the link's own last folder)"""
    parts = [p for p in urllib.parse.unquote(fi.name).split("/")[:-1] if p]         # item metadata: sub/dir/file.zip
    if fi.found_by in ("folder page", "folder listing"):
        lp = urllib.parse.unquote(urllib.parse.urlsplit(link).path)
        fp = urllib.parse.unquote(urllib.parse.urlsplit(fi.url).path)
        own = lp.rstrip("/").rsplit("/", 1)[-1]
        rest = fp[len(lp):] if fp.startswith(lp) else ""
        parts = ([own] if own else []) + [p for p in rest.split("/")[:-1] if p]
    return parts


def identify(fi, link, targets):
    """-> (title ID, how) from the name, else the folders; "" if neither has one. Fills fi.ptitle / fi.ver."""
    base = urllib.parse.unquote(fi.name).rsplit("/", 1)[-1]
    title, tid, ver, _ = parse_name(base)
    fi.ptitle, fi.ver = title, ver
    if tid:
        if tid not in targets:                        # "Game 1234ABCD 4D530805.zip": a target named later wins
            tid = next((t for t in words_tids(stem_of(base)) if t in targets), tid)
        return tid, "name"
    toks = words_tids(stem_of(base))
    if toks:
        tid = next((t for t in toks if t in targets), toks[0])
        fi.ptitle = tidy_title(re.sub(r"[\[(]?(?<![0-9A-Za-z])%s(?![0-9A-Za-z])[\])]?" % tid, " ", stem_of(base), flags=re.I))
        return tid, "name"
    for part in reversed(folder_parts(fi, link)):
        toks = words_tids(part)
        if toks:
            return next((t for t in toks if t in targets), toks[0]), "folder"
    return "", ""


def zip_names(fi):
    """--probe-unknown: the names inside a .zip, from its central directory (Range requests only) -> [names] or None"""
    size = fi.size
    if size is None:
        r = IS.http(fi.url, rng="bytes=0-0", cap=1)
        if IS.auth_reason(r):
            fi.auth = fi.auth or IS.auth_reason(r)
            fi.note = "it %s, so its file list can't be read" % IS.auth_reason(r)
            return None
        if r.status != 206 or r.size is None:
            fi.note = "the server doesn't do Range, so its file list can't be read"
            return None
        size = fi.size = r.size

    def get(off, n):
        r = IS.http(fi.url, rng="bytes=%d-%d" % (off, off + n - 1), cap=n)
        return r.body if r.status == 206 or (r.status == 200 and off == 0) else b""

    n = min(size, ZIP_TAIL)
    buf = get(size - n, n)
    base = size - len(buf)
    i = buf.rfind(b"PK\x05\x06")
    if len(buf) != n or i < 0 or i + 22 > len(buf):
        fi.note = "no zip file list at its end"
        return None
    u16 = lambda b, o: int.from_bytes(b[o:o + 2], "little")
    u32 = lambda b, o: int.from_bytes(b[o:o + 4], "little")
    u64 = lambda b, o: int.from_bytes(b[o:o + 8], "little")
    cd_size, cd_off = u32(buf, i + 12), u32(buf, i + 16)
    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or u16(buf, i + 10) == 0xFFFF:     # ZIP64
        j = buf.rfind(b"PK\x06\x07", 0, i)
        if j >= 0:
            e64 = u64(buf, j + 8)
            rec = buf[e64 - base:e64 - base + 56] if e64 >= base else get(e64, 56)
            if rec[:4] == b"PK\x06\x06" and len(rec) >= 56:
                cd_size, cd_off = u64(rec, 40), u64(rec, 48)
    want = min(cd_size, ZIP_CD_CAP)
    cd = buf[cd_off - base:cd_off - base + want] if cd_off >= base else get(cd_off, want)
    names, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02" and len(names) < ZIP_NAMES:
        flags, nlen, xlen, clen = u16(cd, p + 8), u16(cd, p + 28), u16(cd, p + 30), u16(cd, p + 32)
        raw = cd[p + 46:p + 46 + nlen]
        names.append(raw.decode("utf-8", "replace") if flags & 0x800 else raw.decode("cp437", "replace"))
        p += 46 + nlen + xlen + clen
    if not names:
        fi.note = "its zip file list couldn't be read"
        return None
    return names


def tid_from_zip(names, targets):
    """GOD zips hold <title ID>/<content type>/<package> (also under Content/0000000000000000/) -> (tid, type) or ("", "")"""
    found = []
    for nm in names:
        for m in ZIP_TID_DIR.finditer(nm.replace("\\", "/")):
            if tid_ok(m.group(1), True):
                found.append((m.group(1).upper(), m.group(2).upper()))
    for tid, typ in found:
        if tid in targets:
            return tid, typ
    if found:
        return found[0]
    for nm in names:
        for t in words_tids(nm):
            if t in targets:
                return t, ""
    return "", ""


def probe_unknown(fi, targets):
    """--probe-unknown: a title ID for a file whose name has none -> fi.tid / fi.how (or a note)"""
    fi.tid = fi.how = ""
    if fi.ftype == "zip":
        names = zip_names(fi)
        if names:
            tid, typ = tid_from_zip(names, targets)
            if tid and typ and typ not in GAME_TYPES:
                fi.drop = "its zip holds %s\\%s\\ - an add-on or title update, not the game" % (tid, typ)
            elif tid:
                fi.tid, fi.how = tid, "its zip's file list (%s\\%s)" % (tid, typ) if typ else "its zip's file list"
    elif fi.ftype == "stfs?":
        IS.probe(fi)
        if fi.stfs:
            fi.tid, fi.how = fi.stfs["title_id"], "its package header"


def check_match(fi):
    """a matched file: its size / login (when the listing didn't give them, or --verify) and a raw package's header"""
    if fi.ftype == "stfs?" and not fi.stfs:
        IS.probe(fi)
    elif fi.need_probe:
        IS.probe(fi)
    if fi.drop or not fi.stfs:
        return
    if fi.stfs["content_type"] == 0x000B0000:
        fi.drop = "it's a title update (000B0000), not the game - import_sources.bat adds title updates"
    elif fi.stfs["title_id"] != fi.tid:
        fi.drop = "its header is for title ID %s, not %s" % (fi.stfs["title_id"], fi.tid)


def run_pool(fn, items, workers, label):
    if not items:
        return
    say("  %s %s ..." % (label, plural(len(items), "file")))
    done = [0]
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(fn, items):
            done[0] += 1
            if len(items) > 50 and (done[0] % 50 == 0) and time.time() - t0 > 2:
                say("    %d of %d" % (done[0], len(items)))


# ------------------------------------------------------------------ entries
def category_of(target, tid):
    t = (target.type or "").lower()
    if "arcade" in t or "xbla" in t or tid.startswith("5841"):
        return "Arcade"
    if "indie" in t or tid.startswith("5855"):
        return "Indie"
    return "Games"


def make_entry(fi, target, link, today, taken):
    tid = fi.tid
    title = fi.ptitle if fi.how == "name" else ""
    if fi.stfs and fi.stfs.get("name") and (not title or HEX_NAME.match(title)):
        title = fi.stfs["name"]
    if not title or HEX_NAME.match(title) or title.casefold() == tid.casefold():
        title = target.title
    title = utf8_cut(title, 128)
    e = {"title": title, "section": "xbox360", "kind": "game", "category": category_of(target, tid), "title_id": tid}
    if fi.ver:
        e["version"] = fi.ver
    if fi.stfs:
        e["media_id"] = fi.stfs["media_id"]
        e["package_type"] = "raw"
    else:
        e["package_type"] = fi.ftype
    e["archive_url"] = IS.url_encode(fi.url)
    if fi.parts:
        e["archive_parts"] = [IS.url_encode(p.url) for p in fi.parts]
    if fi.size is not None:
        e["size_bytes"] = fi.size
    if fi.sha256:
        e["sha256"] = fi.sha256
    if fi.sha1:
        e["sha1"] = fi.sha1.upper()
    if fi.auth or any(p.auth for p in fi.parts):
        e["requires_auth"] = True
    e["added_date"] = today
    e["_source"] = link
    how = {"name": "title ID in the name", "folder": "title ID in its folder's name"}.get(fi.how, fi.how)
    e["_found_by"] = "%s, %s (import_missing %s: %s, %s)" % (fi.found_by, how, VERSION, target.title, target.type or "?")
    cid = "my-" + make_clean_id(title, tid, fi.ver)
    if cid in taken:
        h = hashlib.sha1(e["archive_url"].encode("utf-8")).hexdigest()
        cid = "my-" + make_clean_id(title, tid, fi.ver, h[:6])
        n = 6
        while cid in taken and n < 40:
            n += 2
            cid = "my-" + make_clean_id(title, tid, fi.ver, h[:n])
    taken.add(cid)
    e["id"] = cid
    return e


def ordered(e):
    out = {k: e[k] for k in ORDER if k in e}
    out.update((k, v) for k, v in e.items() if k not in out and not k.startswith("_"))
    out.update((k, v) for k, v in e.items() if k not in out)
    return out


def tell_apart(entries):
    """two new entries with one title (versions of a game): '(v...)' after each, as build_catalog.py local does"""
    seen = {}
    for e in entries:
        seen.setdefault((e["title"].casefold(), e["title_id"]), []).append(e)
    for group in seen.values():
        if len(group) > 1 and len({e.get("version") for e in group}) == len(group):
            for e in group:
                if e.get("version"):
                    e["title"] = utf8_cut("%s (v%s)" % (e["title"], e["version"]), 128)


def ensure_gitignore(root, dry):
    """user_sources.json (+ .bak) in .gitignore, its BOM and line ends kept -> (lines added, git tracks it already)"""
    path = os.path.join(root, ".gitignore")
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
    tracked = git_tracks(root, GITIGNORE_LINES[0])
    if add and not dry:
        body = text
        if body and not body.endswith("\n"):
            body += nl
        if body:
            body += nl
        body += "# your own links (import_sources.py, import_missing.py): they stay on your PC" + nl + nl.join(add) + nl
        with open(path + ".part", "wb") as f:
            f.write(bom + body.encode("utf-8"))
        os.replace(path + ".part", path)
    return add, tracked


def git_tracks(root, name):
    """is <name> (in the folder's top level) in git's index? Read from .git\\index (versions 2 and 3: the name length
    is in the two bytes before the path); version 4 shortens paths, so any match of the bare name counts there"""
    try:
        with open(os.path.join(root, ".git", "index"), "rb") as f:
            raw = f.read()
    except OSError:
        return False
    if raw[:4] != b"DIRC":
        return False
    ver = int.from_bytes(raw[4:8], "big")
    pat = name.encode("utf-8") + b"\x00"
    i = raw.find(pat)
    while i >= 0:
        if ver >= 4:
            return True
        if i >= 2 and (int.from_bytes(raw[i - 2:i], "big") & 0x0FFF) == len(name):
            return True
        i = raw.find(pat, i + 1)
    return False


def write_lines(path, lines):
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(path + ".part", path)


# ------------------------------------------------------------------ the links
def read_links(path, before):
    """-> [(url, notes)] (links from before after the new ones); "again" = every link from before"""
    raw = []
    if path:
        with open(path, encoding="utf-8-sig") as f:
            raw = [ln for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
    else:
        say("Paste 1 to %d links, one per line. Finish with an empty line." % MAX_LINKS)
        if before:
            say("Or type  again  to hunt through the %s your entries came from." % plural(len(before), "link"))
        while True:
            try:
                ln = input("  link %d: " % (len(raw) + 1))
            except EOFError:
                break
            if not ln.strip():
                break
            if ln.strip().lower() == "again":
                raw.append("again")
                break
            parts = re.findall(r"https?://\S+", ln, re.I)
            raw += parts if len(parts) > 1 else [ln]
            if sum(1 for x in raw if x != "again") >= MAX_LINKS:
                say("  that's %d links - the most one run takes." % MAX_LINKS)
                break
    again = any(ln.strip().lower() == "again" for ln in raw)
    raw = [ln for ln in raw if ln.strip().lower() != "again"]
    links, seen = [], set()
    for ln in raw:
        url, notes, refused = IS.clean_link(ln)
        if refused:
            say("  left out %s: %s" % ("a link" if "@" in ln else short(ln.strip(), 70), refused))
            continue
        if url not in seen:
            seen.add(url)
            links.append((url, notes))
    if len(links) > MAX_LINKS:
        say("  %d links given - only the first %d are read." % (len(links), MAX_LINKS))
        links = links[:MAX_LINKS]
    if again:
        if not before:
            say("  again: none of your entries says which link it came from.")
        for u in before:
            url, notes, refused = IS.clean_link(u)
            if url and not refused and url not in seen:
                seen.add(url)
                links.append((url, notes))
    return links


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description="Hunt your own storage links for the titles a missing-downloads report lists and "
                                             "add only those to user_sources.json.", epilog="Created by V\u00a3XN\u00d8IR.")
    ap.add_argument("--missing", default=DEFAULT_MISSING, help="the report: a CSV (Title ID, Title, Type, Status columns) or a "
                                                               "TXT list of title IDs (default %(default)s here)")
    ap.add_argument("--include-aliases", action="store_true", help="also hunt rows marked \"Under shared indie ID 584E07D2\" "
                                                                   "or \"Under another title ID\"")
    ap.add_argument("--links", help="read the links from this text file instead of asking (one per line, # = comment, "
                                    "again = the links your entries came from)")
    ap.add_argument("-o", "--output", default=DEFAULT_OUT, help="the file to add to (default %(default)s here)")
    ap.add_argument("--probe-unknown", action="store_true", help="for files with no title ID in their name: read a .zip's own "
                                                                 "file list / a package's header (a few Range requests each)")
    ap.add_argument("--verify", action="store_true", help="also check size and login of matched files whose size the listing "
                                                          "already gives (one request each)")
    ap.add_argument("--subfolders", action="store_true", help="also read a folder page's real subfolders (one level)")
    ap.add_argument("--latest-only", action="store_true", help="of a title's files in one link keep only the newest version "
                                                               "(per disc)")
    ap.add_argument("--still-missing", nargs="?", const=STILL_MISSING, metavar="FILE",
                    help="save the title IDs still missing after this run (default file %s)" % STILL_MISSING)
    ap.add_argument("--workers", type=int, default=WORKERS, help="requests at a time (default %(default)s)")
    ap.add_argument("--yes", action="store_true", help="write without asking")
    ap.add_argument("--dry-run", action="store_true", help="show what would be added, write nothing")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--build-catalog", help="build_catalog.py to check the entries with (default: the one next to this script)")
    ap.add_argument("--version", action="version", version="import_missing.py " + VERSION)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    say("import_missing %s - hunt your links for the titles your catalog has no download for - created by V\u00a3XN\u00d8IR" % VERSION)
    if not IS:
        say(IS_ERROR)
        return 2
    IS.TIMEOUT[0] = a.timeout
    workers = max(1, min(a.workers, 32))
    t0 = time.time()
    out = os.path.abspath(a.output)
    root = os.path.dirname(out)
    out_name = os.path.basename(out)

    # 1. the targets
    rpath, rnote = find_report(a.missing, list(dict.fromkeys([os.getcwd(), root])))
    if rnote:
        say(rnote)
    if not rpath:
        say("Can't find the report %s. Put missing_downloads.csv here, or name it: --missing <file.csv or .txt>." % a.missing)
        return 2
    try:
        targets, aliases, st = load_report(rpath, a.include_aliases)
    except (OSError, ValueError) as x:
        say("%s can't be read: %s" % (rpath, x))
        return 2
    try:
        doc = {"schema": SCHEMA, "items": []}
        if os.path.exists(out):
            with open(out, encoding="utf-8-sig") as f:
                doc = json.load(f)
            if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
                raise ValueError("it isn't an %s file (no \"items\" list)" % SCHEMA)
    except (OSError, ValueError) as x:
        say("%s can't be read (%s). Fix or move it first - nothing was changed." % (out, x))
        return 1
    olds = [it for it in doc["items"] if isinstance(it, dict)]
    have_by, known_links, notes = load_have(root, olds, out_name)
    for n in notes:
        say("  note: %s" % n)
    have_all = set().union(*have_by.values()) if have_by else set()
    addon_links = load_addon_links(root)
    listed = len(targets)
    covered = {}
    for tid in list(targets):
        src = next((s for s, tids in have_by.items() if tid in tids), None)
        if src:
            covered[src] = covered.get(src, 0) + 1
            del targets[tid]
    rname = os.path.basename(rpath)
    say("Loaded %s to hunt from %s" % (plural(len(targets), "target Title ID"), rname))
    bits = []
    if st["target"]:
        bits.append("%s marked No download" % plural(st["target"], "row") if st["status_col"] else
                    "%s in the list" % plural(st["target"], "title ID"))
    if a.include_aliases and st["alias"]:
        bits.append("%s marked Under shared indie ID / another title ID (--include-aliases)" % plural(st["alias"], "row"))
    say("  " + ("; ".join(bits) or "%s in the list" % plural(listed, "title ID")))
    if st["alias"] and not a.include_aliases:
        say("  %s marked Under shared indie ID 584E07D2 / Under another title ID left out (--include-aliases hunts them too)" %
            plural(st["alias"], "row"))
    for s, n in sorted(covered.items(), key=lambda x: -x[1]):
        say("  %s left out: already %s a game download in %s" % (plural(n, "title ID"), "has" if n == 1 else "have", s))
    if st["other"]:
        say("  %s with another status left out (%s)" % (plural(st["other"], "row"),
                                                       ", ".join("%s: %d" % kv for kv in list(st["other_names"].items())[:4])))
    if st["bad"] or st["dupes"]:
        say("  %s without a valid title ID, %s listed twice - left out" % (plural(st["bad"], "row"), plural(st["dupes"], "row")))
    if not targets:
        say("Nothing to hunt - every title ID in the report already has a download (or none is marked No download).")
        if a.still_missing and not a.dry_run:
            write_still(a.still_missing, root, {}, rname)
        return 1
    before, before_n = links_before(olds, root)

    # 2. the links
    say("")
    links = read_links(a.links, before)
    if not links:
        say("No links - nothing written.")
        return 1
    today = time.strftime("%Y-%m-%d")
    taken = IS.taken_ids(root, olds)
    remaining = dict(targets)
    found_tids, new, per_link, refused = {}, [], [], []
    tot = {"files": 0, "known": 0, "addon_link": 0, "have": 0, "alias": 0, "not_listed": 0, "unknown": 0, "earlier": 0,
           "addon_name": 0, "dropped": 0, "unreadable": 0}
    for no, (link, lnotes) in enumerate(links, 1):
        say("[%d/%d] %s%s" % (no, len(links), short(link), "  (from before)" if link in before_n else ""))
        for n in lnotes:
            say("  note: %s" % n)
        src = scan_link(link, a)
        for n in src.notes:
            say("  note: %s" % n)
        if src.files:
            src.files, dropped = IS.group_volumes(src.files)
            if dropped:
                say("  note: %s left out (RAR volumes without their first volume)" % plural(dropped, "volume"))
        if not src.files:
            say("  skipped: %s" % (src.why or "nothing in it"))
            per_link.append((link, 0, []))
            say("")
            continue
        c = dict.fromkeys(tot, 0)
        c["files"] = len(src.files)
        matched, unknown = [], []
        for fi in src.files:
            fi.tid = fi.how = ""
            fi.need_probe = False
            if IS.url_encode(fi.url) in known_links:
                c["known"] += 1
                continue
            if IS.url_encode(fi.url) in addon_links:
                c["addon_link"] += 1
                continue
            tid, how = identify(fi, link, remaining)
            if not tid:
                unknown.append(fi)
                continue
            fi.tid, fi.how = tid, how
            if tid in remaining:
                matched.append(fi)
            elif tid in found_tids:
                c["earlier"] += 1
            elif tid in have_all:
                c["have"] += 1
            elif tid in aliases:
                c["alias"] += 1
            else:
                c["not_listed"] += 1
        if unknown and a.probe_unknown:
            can = [f for f in unknown if f.ftype in ("zip", "stfs?")]
            run_pool(lambda f: probe_unknown(f, remaining), can, workers, "reading the file list / header of")
            for f in can:
                if f.drop:
                    c["dropped"] += 1
                    say("  left out %s: %s" % (stem_of(f.name)[:50], f.drop))
                elif f.tid and f.tid in remaining:
                    matched.append(f)
                elif f.tid in found_tids:
                    c["earlier"] += 1
                elif f.tid in have_all:
                    c["have"] += 1
                elif f.tid:
                    c["not_listed"] += 1
                else:
                    c["unknown"] += 1
            c["unreadable"] += len(unknown) - len(can)
        else:
            c["unknown"] += len(unknown)
        keep = []
        for f in matched:                             # "Alan Wake DLC_4D530805.zip": not the game, unless the title says so
            extra = addon_words(" ".join([stem_of(f.name)] + folder_parts(f, link) + [urllib.parse.urlsplit(link).path])) - \
                addon_words(remaining[f.tid].title)
            if extra:
                c["addon_name"] += 1
                say("  left out %s: it looks like an add-on or title update (%s), not the game" % (stem_of(f.name)[:50],
                                                                                                ", ".join(sorted(extra))))
            else:
                keep.append(f)
        matched = keep
        if a.latest_only and matched:
            best = {}
            for f in matched:
                k = (f.tid, (DISC_RE.search(f.name) or [None, ""])[1])
                if k not in best or version_key(f.ver) > version_key(best[k].ver):
                    best[k] = f
            c["dropped"] += len(matched) - len(best)
            matched = [f for f in matched if best.get((f.tid, (DISC_RE.search(f.name) or [None, ""])[1])) is f]
        for f in matched:
            f.need_probe = a.verify or f.size is None or (f.found_by == "direct link")
        needs = [f for f in matched if f.need_probe or (f.ftype == "stfs?" and not f.stfs)]
        run_pool(check_match, needs, workers, "checking (size, login, package header) of")
        for f in matched:
            if f not in needs:
                check_match(f)                        # no request: a header read already, or the listing's size
        for f in matched:
            if len(matched) == 1 and f.found_by == "direct link" and f.ftype == "rar" and not f.parts:
                IS.find_more_volumes(f)
            if f.drop:
                c["dropped"] += 1
                say("  left out %s: %s" % (stem_of(f.name)[:50], f.drop))
        matched = [f for f in matched if not f.drop]
        got = {}
        link_new = []
        for f in matched:
            e = make_entry(f, remaining[f.tid], link, today, taken)
            link_new.append(e)
            got.setdefault(f.tid, []).append(e)
        tell_apart(link_new)
        new += link_new
        for tid in got:
            found_tids[tid] = link
            del remaining[tid]
        for k in tot:
            tot[k] += c[k]
        bits = ["%s listed" % plural(c["files"], "file")]
        if c["known"]:
            bits.append("%d already in your files" % c["known"])
        if c["have"]:
            bits.append("%d for games you have" % c["have"])
        if c["not_listed"]:
            bits.append("%d not in the report" % c["not_listed"])
        if c["alias"]:
            bits.append("%d alias rows" % c["alias"])
        if c["earlier"]:
            bits.append("%d for titles found earlier in this run" % c["earlier"])
        if c["addon_link"]:
            bits.append("%d in your add-on lists" % c["addon_link"])
        if c["unknown"]:
            bits.append("%d with no title ID in the name%s" % (c["unknown"], "" if a.probe_unknown else " (--probe-unknown)"))
        if c["unreadable"]:
            bits.append("%d .7z/.rar with no title ID (can't be read without downloading)" % c["unreadable"])
        say("  " + ", ".join(bits))
        if src.vc:
            say("  %s left alone (they list the inside of one archive)" % plural(src.vc, "(View Contents) link"))
        if src.subs_left:
            say("  %s not read (--subfolders reads them, one level down)" % plural(src.subs_left, "subfolder"))
        if got:
            names = ["%s (%s)" % (remaining_title(targets, t), t) for t in got]
            say("  found %s: %s%s" % (plural(len(got), "missing title"), ", ".join(names[:8]),
                                      " ... and %d more" % (len(names) - 8) if len(names) > 8 else ""))
            locked = sum(1 for e in link_new if e.get("requires_auth"))
            if locked:
                say("  %d of them need%s a login (lock badge: the console uses Hdd1:\\Artemis360\\auth.cfg)" % (locked, "s" if locked == 1 else ""))
        else:
            say("  no missing titles in it")
        per_link.append((link, len(got), list(got)))
        say("")

    # 3. merge, check, write
    bc, _ = IS.load_build_catalog(a.build_catalog, root)
    if bc and new:
        ok_new = []
        for e in new:
            _, errs, warns = bc.live_check(dict(e), e["id"] + ".json")
            if errs:
                refused.append((e, errs))
                remaining[e["title_id"]] = targets[e["title_id"]]
                found_tids.pop(e["title_id"], None)
            else:
                ok_new.append(e)
        new = ok_new
        for e, errs in refused:
            say("  left out %s: build_catalog.py would stop on it (%s)" % (e["id"], "; ".join(errs)))
        for tid in {e["title_id"] for e in new}:     # a title with one entry refused and another kept is still found
            remaining.pop(tid, None)
    secs = time.time() - t0
    nfound = len({e["title_id"] for e in new})
    say("Scanned %s: %s listed; %s skipped without a request; %s in %.1f s." % (
        plural(len(links), "link"), plural(tot["files"], "file"),
        format(tot["known"] + tot["have"] + tot["not_listed"] + tot["alias"] + tot["earlier"] + tot["addon_link"] +
               (0 if a.probe_unknown else tot["unknown"]) + tot["unreadable"], ","),
        plural(REQUESTS[0], "request"), secs))
    say("Found %s of the %s hunted (%s)." % (plural(nfound, "missing title"), format(len(targets), ","),
                                             plural(len(new), "new entry", "new entries")))
    yields = [(l, n, t) for l, n, t in per_link if n]
    if yields:
        say("Links that found titles:")
        for l, n, t in yields:
            say("  %5s  %s" % (format(n, ","), short(l, 84)))
    say("Still missing: %s." % plural(len(remaining), "target Title ID"))
    if tot["unknown"] and not a.probe_unknown:
        say("  %s had no title ID in the name: --probe-unknown reads a .zip's file list / a package's header to tell." %
            plural(tot["unknown"], "file"))
    if not new:
        say("Nothing new to add - nothing written.")
        if a.still_missing and not a.dry_run:
            write_still(a.still_missing, root, remaining, rname)
        return 1
    if a.dry_run:
        for e in new[:20]:
            say("  would add %s  %s" % (e["title_id"], e["title"]))
        if len(new) > 20:
            say("  ... and %d more" % (len(new) - 20))
        say("Dry run: nothing written.")
        return 0
    if not a.yes:
        try:
            v = input("Add %s to %s? [Y/n] " % (plural(len(new), "entry", "entries"), out_name)).strip().lower()
        except EOFError:
            v = ""
        if v and not v.startswith("y"):
            say("Nothing written.")
            return 1
    items = [IS.ordered(IS.encode_entry_urls(it)) for it in olds] + [ordered(e) for e in new]
    bad = IS.safety_check(items)
    if bad:
        say("Stopped before writing: something that looks like a login is in an entry (%s). Nothing was written." % "; ".join(bad[:3]))
        return 1
    doc_out = dict(doc)
    doc_out["schema"] = doc.get("schema") or SCHEMA
    if not doc.get("about"):
        doc_out["about"] = ("Your own links for Artemis 360 (import_sources.py / import_missing.py, created by V\u00a3XN\u00d8IR). "
                            "build_catalog.py local adds them to local_catalog\\Artemis360\\catalog.json. Never put a login, "
                            "cookie or token in here.")
    doc_out["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    doc_out["items"] = items
    head = [k for k in ("schema", "about", "updated", "items") if k in doc_out]
    doc_out = dict([(k, doc_out[k]) for k in head] + [(k, v) for k, v in doc_out.items() if k not in head])
    try:
        IS.write_json(out, doc_out)
    except OSError as x:
        say("Couldn't write %s: %s" % (out, x))
        return 1
    say("Wrote %s: %s added (%s in all)." % (out_name, plural(len(new), "entry", "entries"), plural(len(items), "entry", "entries")))
    add, tracked = ensure_gitignore(root, False)
    if add:
        say("  .gitignore: added %s, so it stays on your PC." % " and ".join(add))
    if tracked:
        say("  note: git already tracks %s, and .gitignore doesn't change that. Not published yet: Undo the commit in GitHub "
            "Desktop and commit again. Published already: run  git rm --cached %s  once, then commit." % (out_name, out_name))
    if a.still_missing:
        write_still(a.still_missing, root, remaining, rname)
    say("Next: build_local.bat (py build_catalog.py local .) puts them in local_catalog\\Artemis360\\catalog.json.")
    return 0


def remaining_title(targets, tid):
    t = targets.get(tid)
    return t.title if t else tid


def write_still(path, root, remaining, rname):
    p = path if os.path.isabs(path) else os.path.join(root, path)
    lines = ["# %s - import_missing.py %s (created by V\u00a3XN\u00d8IR), %s: %s still missing from %s." % (
        os.path.basename(p), VERSION, time.strftime("%Y-%m-%d %H:%M"), plural(len(remaining), "title ID"), rname),
             "# Title ID<tab>Title<tab>Type. Carry on with:  import_missing.bat --missing %s" % os.path.basename(p)]
    for t in sorted(remaining.values(), key=lambda t: (t.title.casefold(), t.tid)):
        lines.append("%s\t%s\t%s" % (t.tid, t.title.replace("\t", " "), t.type.replace("\t", " ")))
    try:
        write_lines(p, lines)
        say("Saved %s (%s)." % (os.path.basename(p), plural(len(remaining), "title ID")))
    except OSError as x:
        say("Couldn't write %s: %s" % (p, x))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped - nothing was written.")
        sys.exit(130)
