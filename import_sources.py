#!/usr/bin/env python3
"""
import_sources.py - turn up to 12 of your own HTTP(S) storage links into Artemis 360
catalog entries. Python 3 standard library only. Created by V£XNØIR.

    py import_sources.py                 (asks for the links, then a few questions)
    import_sources.bat                   (the same, from the catalog folder)

Paste 1 to 12 links, one per line, and finish with a blank line. Each link can be:

  a) a direct file: .zip, .7z, .rar (x.part1.rar finds its other volumes), or a raw
     Xbox package - one LIVE/PIRS file with no .data folder (no extension, or .pirs /
     .live / .con / .stfs): a title update, or (1.3) an Arcade game, a demo or any
     other content that goes to Content\\0000000000000000\\<title ID>\\<type>;
  b) a folder page from an HTTP server (Apache, nginx, lighttpd, IIS "index of"
     pages, or nginx's JSON listing): the .zip/.7z/.rar/package files in it;
  c) an item metadata link that answers JSON with a "files" list:
     https://host/metadata/<id> (a https://host/details/<id> link is read from
     https://host/metadata/<id>); each file becomes https://host/download/<id>/<name>.

Files that aren't .zip/.7z/.rar or Xbox packages are left out, and so are index and
system files (_meta.xml, _files.xml, *.sqlite, thumbnails, .torrent ...). A link that
holds several files lets you keep only some (by words in the name or by type), then
you pick the section (360, original_xbox, homebrew, ports, patches) and kind.

Logins: nothing here signs in, and no login, cookie or token is ever written. A link
that answers 401/403, sends you to a sign-in page, gives a sign-in page instead of the
file, or is marked restricted in its metadata gets "requires_auth": true (the lock
badge); the console uses the login in Hdd1:\\Artemis360\\auth.cfg. Tokens in a link
(?token=, signatures, keys ...) are taken out of it, and user:password@ is refused.

Writes user_sources.json (your entries). 1.2: .gitignore isn't changed any more, so the
file (and local_catalog/) can sit in the catalog folder and be tracked like the rest.

One-file packages (1.3): the header gives the title ID, content type and name. Title updates
(000B0000) become raw_tu entries as before; add-ons (DLC, themes, gamer pictures, avatar
items) still go in dlc.json (build_dlc.bat); an SVOD (GOD-style) header without its .data
folder, a saved game or profile, a damaged header and CON packages are left out with the
reason; every other one becomes a "raw" entry the store installs into Content by its header.

Games on Demand games kept as one file (1.4): an SVOD header of type 00007000 (or 00005000)
with all of its data parts right behind it - the file's size is the header's 0xB000 bytes plus
the parts' total size in the header - becomes a "raw" entry too (section xbox360 / og_xbox):
the store splits it into <name> + <name>.data\\Data0000, Data0001 ... as it downloads, also past
4 GB. Left out with the reason: an STFS package of a GOD type (a GOD game is SVOD, it can't be
split), and any other one-file package over 4 GB (FATX can't hold one file that big).

Links (1.4): every archive_url / archive_parts link written to user_sources.json is UTF-8
percent-encoded - spaces, accents and other non-ASCII letters (Viva Pi\u00f1ata, Japanese
titles ...) become %XX, a %XX already in the link stays as it is (never %25XX), the ://, /,
:, ?, & and = delimiters stay, and an international host name gets its xn-- form.

SHA-256 (1.2): optional for every section, ports and patches included. A SHA256SUMS /
sha256sums.txt listing or a <file>.sha256 next to a file is still read; otherwise the
entry has no sha256 and the console doesn't check that download. --hash downloads and
hashes ports and patches that have none (never asked).

Adding to it (1.1): run it again and paste only what you forgot - everything already in
user_sources.json stays as it is and isn't checked again. It lists the links you added
before; paste one of them again (or type  again  to go through all of them) and you only
see the files from it that aren't in your list yet. --recheck checks those again too
(sizes, logins) and updates their entries (ids and your own edits kept).

Then:

    py build_catalog.py local .          (build_local.bat)

builds local_catalog\\Artemis360\\catalog.json = your published catalog + these
entries, for the USB copy (Usb0:\\Artemis360\\catalog.json). build_local.bat --out .
puts them straight into the catalog folder's own catalog.json (and version.txt).
"""
import argparse, concurrent.futures, hashlib, html.parser, importlib.util, json, os, re, shutil, ssl, sys, \
    threading, time, unicodedata, urllib.error, urllib.parse, urllib.request

VERSION = "1.4"
UA = "Artemis360-import_sources/" + VERSION
SCHEMA = "artemis.user_sources/1"
MAX_LINKS = 12
MAX_FILES = 2000                 # entries one run may add
MAX_PAGES = 64                   # folder pages read for one link (with subfolders)
PAGE_CAP = 8 << 20               # biggest folder page read
META_CAP = 32 << 20              # biggest metadata answer read
SUMS_CAP = 8 << 20
STFS_HDR = 0x491                 # enough of an STFS header for title ID, media ID, base version and name
ID_PREFIX = "my-"                # your entries never clash with the published catalog's ids
WORKERS = 4

# (answer, label, section written, kind) - sections as build_catalog.py's LIVE_FIELDS knows them
SECTIONS = [
    ("360", "Xbox 360", "xbox360", "game"),
    ("original_xbox", "Original Xbox", "og_xbox", "game"),
    ("homebrew", "Homebrew", "homebrew", "homebrew"),
    ("ports", "Ports", "ports", "port"),
    ("patches", "Patches", None, "patch"),          # a patch is kind patch in the 360 or Original Xbox section
]
SECTION_ALIAS = {"1": "360", "360": "360", "xbox360": "360", "xbox_360": "360", "x360": "360",
                 "2": "original_xbox", "original_xbox": "original_xbox", "og_xbox": "original_xbox", "og": "original_xbox",
                 "xbox1": "original_xbox", "xbox": "original_xbox", "classic": "original_xbox",
                 "3": "homebrew", "homebrew": "homebrew", "apps": "homebrew",
                 "4": "ports", "ports": "ports", "port": "ports",
                 "5": "patches", "patches": "patches", "patch": "patches"}
KINDS = ("game", "port", "patch", "homebrew", "title_update", "dlc")

IGNORE_NAME = re.compile(r"(?:_meta\.xml|_files\.xml|_meta\.sqlite|_reviews\.xml|\.sqlite3?|_thumb\.[a-z0-9]+|__ia_thumb\.[a-z0-9]+|"
                         r"_itemimage\.[a-z0-9]+|\.torrent|thumbs\.db|desktop\.ini|\.ds_store|\.htaccess|\.htpasswd|"
                         r"^(?:sha256sums|sha1sums|md5sums|sha512sums|readme|license|licence|changelog|copying|authors|index))$", re.I)
PART_RAR = re.compile(r"^(.*)\.part0*(\d+)\.rar$", re.I)
OLD_VOL = re.compile(r"^(.*)\.r(\d\d)$", re.I)
HAS_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
LOGIN_SEG = re.compile(r"^(?:login|signin|sign-in|sign_in|logon|log-in|log_in)(?:\.(?:php|html?|aspx|jsp))?$", re.I)
SECRET_PARAM = re.compile(r"^(?:token|access_?token|auth|auth_?token|authorization|api_?key|apikey|key|sig|signature|secret|session|"
                          r"session_?id|sessid|sid|cookie|password|passwd|pass|pwd|expires|policy|key-pair-id|x-amz-.*|x-goog-.*|"
                          r"googleaccessid|se|sp|sv|sr|st|skoid|sktid|skt|ske|sks|skv)$", re.I)
BANNED_KEYS = ("auth", "cookie", "cookies", "password", "token", "authorization", "credentials")
FATX_NAME = re.compile(r"^[A-Za-z0-9 !#$%&'()\-.@\[\]^_`{}~]{1,42}$")
TID_RE = re.compile(r"^[0-9A-Fa-f]{8}$")
# 1.0.1: "Halo 3 4D5307E6 v0.0.0.5" - the game's title ID in a file name (build_local.bat binds the entry to that game)
NAME_TID = re.compile(r"^(?P<name>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?(?:[\s_]+v?(?P<ver>\d+(?:\.\d+){1,3}))?\s*$")
STFS_TYPES = {0x00000001: "saved game", 0x00000002: "add-on (DLC)", 0x00000003: "publisher content", 0x00001000: "Xbox 360 title",
              0x00002000: "IPTV pause buffer", 0x00004000: "installed game", 0x00005000: "Original Xbox game",
              0x00007000: "Games on Demand", 0x00009000: "avatar item", 0x00010000: "profile", 0x00020000: "gamer picture",
              0x00030000: "theme", 0x00040000: "cache file", 0x00050000: "storage download", 0x00060000: "Original Xbox saved game",
              0x00070000: "Original Xbox download", 0x00080000: "game demo", 0x00090000: "video", 0x000A0000: "game title",
              0x000B0000: "title update", 0x000C0000: "game trailer", 0x000D0000: "Xbox Live Arcade game", 0x000E0000: "XNA game",
              0x000F0000: "license store", 0x00100000: "movie", 0x00200000: "TV show", 0x00300000: "music video",
              0x00400000: "game video", 0x00500000: "podcast video", 0x00600000: "viral video", 0x02000000: "community game"}
ADDON_TYPES = (0x00000002, 0x00030000, 0x00020000, 0x00009000)     # build_dlc_catalog.py's: they go in dlc.json
PROFILE_TYPES = (0x00000001, 0x00010000, 0x00060000)               # live in a profile's folder, not 0000000000000000
PKG_EXT = (".pirs", ".live", ".con", ".stfs")                      # 1.3: names a one-file package can have
GOD_TYPES = (0x00007000, 0x00005000)                                # 1.4: Games on Demand (Xbox 360 / Original Xbox): always SVOD
FATX_MAX = 0xFFFFFFFF                                               # 1.4: the biggest file FATX holds

# 1.4: UTF-8 percent-encoding for the links written to user_sources.json (the same as build_catalog.py 2.11's)
PCT_ESC = re.compile(r"%[0-9A-Fa-f]{2}")
URL_PATH_SAFE = "/:@!$&'()*+,;=~-._"
URL_QUERY_SAFE = "/?:@!$&'()*+,;=~-._"
URL_FIELDS = ("archive_url", "tu_url", "boxart_url", "banner_url", "cover_hd_url", "cover_url")
URL_LISTS = ("archive_parts", "screenshots")


def _pct(s, safe):
    out, pos = [], 0
    for m in PCT_ESC.finditer(s):                 # a %XX already there stays (upper-case hex): never encoded twice
        out.append(urllib.parse.quote(s[pos:m.start()], safe=safe))
        out.append(m.group(0).upper())
        pos = m.end()
    out.append(urllib.parse.quote(s[pos:], safe=safe))
    return "".join(out)


def url_encode(url):
    """a link as the console wants it: spaces and non-ASCII characters in the path, query and fragment UTF-8
    percent-encoded (Viva Pi\u00f1ata -> Viva%20Pi%C3%B1ata), %XX kept as it is, the ://, /, :, ?, & and = delimiters
    kept, an international host name in its IDNA (xn--) form. A relative link (art/x.jpg) gets the same path rule.
    Running it again changes nothing."""
    if not isinstance(url, str) or not url.strip():
        return url
    u = urllib.parse.urlsplit(url.strip())
    netloc = u.netloc
    if netloc and "@" not in netloc and not netloc.startswith("["):
        host, port = (netloc.rsplit(":", 1) + [""])[:2] if netloc.count(":") == 1 else (netloc, "")
        if not host.isascii():
            try:
                host = ".".join(lab.encode("idna").decode("ascii") if not lab.isascii() else lab for lab in host.split("."))
            except UnicodeError:
                pass
        netloc = host + (":" + port if port else "")
    return urllib.parse.urlunsplit((u.scheme, netloc, _pct(u.path, URL_PATH_SAFE), _pct(u.query, URL_QUERY_SAFE),
                                    _pct(u.fragment, URL_QUERY_SAFE)))


def encode_entry_urls(e):
    """every link field of an entry through url_encode (in place); -> e"""
    for k in URL_FIELDS:
        if isinstance(e.get(k), str) and e[k]:
            e[k] = url_encode(e[k])
    for k in URL_LISTS:
        if isinstance(e.get(k), list):
            e[k] = [url_encode(x) if isinstance(x, str) else x for x in e[k]]
    return e

TIMEOUT = [20.0]
QUIET = [False]


# ------------------------------------------------------------------ small helpers
def say(s=""):
    if not QUIET[0]:
        print(s, flush=True)


def fmt_size(n):
    if n is None:
        return "size unknown"
    for unit, shift in (("GB", 30), ("MB", 20), ("KB", 10)):
        if n >= 1 << shift:
            return "%.1f %s" % (n / float(1 << shift), unit)
    return "%d bytes" % n


def short(url, width=90):
    return url if len(url) <= width else url[:width // 2 - 2] + " ... " + url[-(width // 2 - 3):]


def plural(n, word, many=None):
    return "%s %s" % (format(n, ","), word if n == 1 else (many or word + "s"))


def utf8_cut(s, limit):
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return b[:limit].decode("utf-8", "ignore").rstrip()


def last_name(url):
    return urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])


def is_login_url(url):
    return any(LOGIN_SEG.match(seg) for seg in urllib.parse.urlsplit(url).path.split("/") if seg)


def clean_link(raw):
    """-> (clean URL, [notes], refusal or ""). Takes tokens out, refuses user:password@, encodes spaces."""
    s = raw.strip().strip("<>\"'").strip()
    notes = []
    u = urllib.parse.urlsplit(s)
    if u.scheme.lower() not in ("http", "https") or not u.netloc:
        return None, notes, "not an http(s) link"
    if "@" in u.netloc:
        return None, notes, "it has a user name and password in it (user:pass@host). Links can't carry logins: paste the " \
                            "plain link, and the login goes in auth.cfg on the console"
    path = _pct(u.path or "/", URL_PATH_SAFE)           # 1.4: %XX kept, a lone % becomes %25, UTF-8 for the rest
    kept, gone = [], []
    for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True):
        (gone if SECRET_PARAM.match(k) else kept).append((k, v))
    if gone:
        notes.append("took %s out of the link (a token or signature can't be kept in a catalog)" %
                     ", ".join(sorted({k for k, _ in gone})))
    q = urllib.parse.urlencode(kept, quote_via=urllib.parse.quote, safe="/:@!$'()*+,;~-._")
    return url_encode(urllib.parse.urlunsplit((u.scheme.lower(), u.netloc.lower(), path, q, ""))), notes, ""


def url_secret(url):
    """the reason a URL can't go in the file, or "" (last check before writing)"""
    u = urllib.parse.urlsplit(url)
    if "@" in u.netloc:
        return "user:password@ in the link"
    bad = [k for k, _ in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if SECRET_PARAM.match(k)]
    return ("token-like parameter %s in the link" % ", ".join(bad)) if bad else ""


def file_type(name):
    """-> zip | 7z | rar | rvol | stfs? | None (left out)"""
    base = name.rstrip("/").rsplit("/", 1)[-1]
    if not base or base.startswith(".") or IGNORE_NAME.search(base):
        return None
    low = base.lower()
    if low.endswith(".zip"):
        return "zip"
    if low.endswith(".7z"):
        return "7z"
    if low.endswith(".rar"):
        return "rar"
    if OLD_VOL.match(base):
        return "rvol"
    if low.endswith(PKG_EXT):        # 1.3: "Game.pirs" - checked by its header like an extension-less one
        return "stfs?"
    if not HAS_EXT.search(base):
        return "stfs?"               # no extension: an Xbox package maybe (checked by its header)
    return None


def title_from(name):
    base = urllib.parse.unquote(name).rstrip("/").rsplit("/", 1)[-1]
    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
    base = re.sub(r"\.(zip|7z|rar|pirs|live|con|stfs)$", "", base, flags=re.I)
    base = base.replace("_", " ")
    base = re.sub(r"\s+", " ", base).strip(" .-")
    return utf8_cut(base or "Untitled", 128)


def slug(text):
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"[^a-z0-9._-]+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-._")


def make_id(title, url, taken):
    sl = slug(title) or "item"
    base = (sl if sl.startswith(ID_PREFIX) else ID_PREFIX + sl)[:64].rstrip("-._")
    if base not in taken:
        return base
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    cand = base[:57].rstrip("-._") + "-" + h[:6]
    n = 6
    while cand in taken and n < 40:
        n += 2
        cand = base[:63 - n].rstrip("-._") + "-" + h[:n]
    return cand


def stfs_header(b):
    if len(b) < STFS_HDR or b[:4] not in (b"LIVE", b"PIRS", b"CON "):
        return None
    be = lambda o: int.from_bytes(b[o:o + 4], "big")
    name = b[0x411:0x491].decode("utf-16-be", "replace").split("\x00", 1)[0].strip()
    return {"magic": b[:4].decode("ascii").strip(), "content_type": be(0x344), "media_id": "%08X" % be(0x354),
            "version": be(0x358), "base_version": "%08X" % be(0x35C), "title_id": "%08X" % be(0x360), "name": name,
            "header_size": be(0x340), "data_parts": be(0x39D), "descriptor": be(0x3A9),        # 1.3
            "parts_size": int.from_bytes(b[0x3A1:0x3A9], "big")}                                  # 1.4


def stfs_problem(h, size=None):
    """1.3: the store's own header check (core art_pkg_parse) on a package header -> why it's unusable, or "" """
    if not (0x3AD <= h["header_size"] <= 0x20000):
        return "its header size field (%08X) doesn't make sense" % h["header_size"]
    if h["title_id"] in ("00000000", "FFFFFFFF"):
        return "its header has no title ID"
    if h["content_type"] not in STFS_TYPES:
        return "its content type (%08X) isn't one the console knows" % h["content_type"]
    if h["descriptor"] > 1:
        return "its volume type is neither STFS nor SVOD"
    hb = (h["header_size"] + 0xFFF) & ~0xFFF
    if h["descriptor"] == 1:
        if h["content_type"] in GOD_TYPES and h.get("data_parts") and h.get("parts_size") and size is not None and size > hb:
            if size == hb + h["parts_size"] and 1 <= h["data_parts"] <= 9999:
                return ""                     # 1.4: a GOD game kept as one file - the store splits it into its parts
            return "it's a Games on Demand header with %s bytes of parts, but the file is %s bytes (cut short or something added)" % (
                format(h["parts_size"], ","), format(size, ","))
        if h["content_type"] in GOD_TYPES and size is None and h.get("parts_size"):
            return "it's a Games on Demand header, but the server doesn't say the file's size, so it can't be told from a header alone"
        return "it's an SVOD (GOD-style) header: its data is in a .data folder next to it - add the archive that has both"
    if h["content_type"] in GOD_TYPES:
        return "it's an STFS package of a Games on Demand type - a GOD game is SVOD, so the store can't split it into a GOD game"
    if size is not None and size <= hb:
        return "the file stops where its data should start (incomplete upload?)"
    if size is not None and size > FATX_MAX:
        return "it's one file over 4 GB - FATX can't hold that, and only a Games on Demand game can be split into parts"
    return ""


def is_onefile_god(h):
    """1.4: a GOD game kept as one file (stfs_problem already said it fits)"""
    return bool(h) and h.get("descriptor") == 1 and h.get("content_type") in GOD_TYPES


def looks_like_login(body):
    t = body[:262144].decode("utf-8", "replace")
    if re.search(r"<input[^>]+type\s*=\s*[\"']?password", t, re.I):
        return True
    return bool(re.search(r"<form", t, re.I) and re.search(r"\b(sign[ -]?in|log[ -]?in)\b", t, re.I))


# ------------------------------------------------------------------ HTTP (no cookies, no logins - ever)
class LoginRedirect(Exception):
    def __init__(self, url):
        Exception.__init__(self, url)
        self.url = url


class Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 10

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if is_login_url(urllib.parse.urljoin(req.full_url, newurl)):
            raise LoginRedirect(urllib.parse.urljoin(req.full_url, newurl))      # the core's rule: never follow it
        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), Redirects())


class Resp(object):
    def __init__(self, status, url, headers=None, body=b"", note=""):
        self.status, self.url, self.body, self.note = status, url, body, note
        self.headers = headers if headers is not None else {}

    def h(self, k):
        try:
            return self.headers.get(k) or ""
        except AttributeError:
            return ""

    @property
    def ctype(self):
        return self.h("Content-Type").split(";", 1)[0].strip().lower()

    @property
    def size(self):
        cr = self.h("Content-Range")
        m = re.match(r"bytes\s+\d+-\d+/(\d+)", cr)
        if self.status == 206 and m:
            return int(m.group(1))
        cl = self.h("Content-Length")
        if self.status == 200 and cl.isdigit():
            return int(cl)
        return None

    @property
    def disposition_name(self):
        cd = self.h("Content-Disposition")
        m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd) or re.search(r'filename\s*=\s*"([^"]+)"', cd) or \
            re.search(r"filename\s*=\s*([^;]+)", cd)
        return os.path.basename(urllib.parse.unquote(m.group(1).strip().strip('"')).replace("\\", "/")) if m else ""


def http(url, method="GET", rng=None, cap=0, more=None):
    """One request. cap = bytes of body to read; more(resp) -> a bigger cap once the headers are in (pages)."""
    hd = {"User-Agent": UA, "Accept-Encoding": "identity"}
    if rng:
        hd["Range"] = rng
    req = urllib.request.Request(url, method=method, headers=hd)
    try:
        with OPENER.open(req, timeout=TIMEOUT[0]) as r:
            resp = Resp(r.status, r.geturl(), r.headers)
            if method != "HEAD":
                limit = cap
                if more:
                    limit = max(limit, more(resp))
                chunks, got = [], 0
                while got < limit:
                    b = r.read(min(65536, limit - got))
                    if not b:
                        break
                    chunks.append(b)
                    got += len(b)
                resp.body = b"".join(chunks)
            return resp
    except LoginRedirect as x:
        return Resp("login", x.url, note="sends you to a sign-in page")
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read(65536)
        except Exception:
            pass
        return Resp(e.code, e.geturl() or url, e.headers, body)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return Resp(None, url, note="can't connect: %s" % getattr(e, "reason", e))


def auth_reason(r):
    if r.status == "login":
        return "sends you to a sign-in page (%s)" % urllib.parse.urlsplit(r.url).netloc
    if r.status in (401, 403):
        return "answers HTTP %d (needs a login)" % r.status
    return ""


# ------------------------------------------------------------------ what a link holds
class FileItem(object):
    def __init__(self, url, name, ftype, size=None, sha1="", auth="", found_by=""):
        self.url, self.name, self.ftype, self.size, self.sha1 = url, name, ftype, size, sha1
        self.auth, self.found_by = auth, found_by        # auth: why it needs a login ("" = it doesn't)
        self.sha256, self.parts, self.stfs, self.drop, self.note = "", [], None, "", ""
        self.range_ok = None
        self.listed_sums = None        # URL of a SHA256SUMS listed next to it


class Source(object):
    def __init__(self, link):
        self.link, self.files, self.why, self.notes, self.label, self.sub = link, [], "", [], "", []


class LinkParser(html.parser.HTMLParser):
    def __init__(self):
        html.parser.HTMLParser.__init__(self, convert_charrefs=True)
        self.links, self.base = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "base" and a.get("href") and self.base is None:
            self.base = a["href"]


def page_links(body, page_url):
    """-> (file URLs, subfolder URLs) under the page's own folder (no parent, no sort links, no other sites)"""
    p = LinkParser()
    try:
        p.feed(body.decode("utf-8", "replace"))
    except Exception:
        pass
    base = urllib.parse.urljoin(page_url, p.base) if p.base else page_url
    bu = urllib.parse.urlsplit(base)
    folder = bu.path if bu.path.endswith("/") else bu.path.rsplit("/", 1)[0] + "/"
    files, subs, seen = [], [], set()
    for href in p.links:
        href = href.strip()
        if not href or href.startswith(("?", "#", "mailto:", "javascript:")):
            continue
        u = urllib.parse.urlsplit(urllib.parse.urljoin(base, href))
        if u.scheme != bu.scheme or u.netloc != bu.netloc or u.query or not u.path.startswith(folder):
            continue
        absu = url_encode(urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "", "")))   # 1.4: "a b.zip" / "%20" alike
        if absu in seen or u.path == folder:
            continue
        seen.add(absu)
        (subs if u.path.endswith("/") else files).append(absu)
    return files, subs


def json_or_none(body):
    try:
        return json.loads(body.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None


def meta_url_of(link):
    """https://host/details/<id>[/file] or /metadata/<id> -> (metadata URL, id, file name or "") or None"""
    u = urllib.parse.urlsplit(link)
    m = re.match(r"^/(?:details|metadata)/([^/]+)/?(.*)$", u.path)
    if not m:
        return None
    ident = urllib.parse.unquote(m.group(1))
    rest = urllib.parse.unquote(m.group(2)).strip("/")
    return "%s://%s/metadata/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe="")), ident, rest


def from_metadata(src, meta_url, ident, only, data):
    """an item's JSON metadata -> files at /download/<id>/<name>"""
    if not isinstance(data, dict) or not data:
        src.why = "no item called %s there (the metadata answer is empty)" % ident
        return
    if data.get("error"):
        src.why = "the metadata answer says: %s" % str(data["error"])[:160]
        return
    if data.get("is_dark"):
        src.why = "the item %s isn't available (it's dark)" % ident
        return
    md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    ident = md.get("identifier") or ident
    if str(md.get("mediatype", "")).lower() == "collection":
        src.why = "%s is a collection, not an item: open it and paste the links of the items you want (up to 12)" % ident
        return
    files = data.get("files")
    if not isinstance(files, list):
        src.why = "the metadata answer has no \"files\" list"
        return
    restricted = str(md.get("access-restricted-item", "")).lower() == "true" or str(md.get("access-restricted", "")).lower() == "true"
    if restricted:
        src.notes.append("the item is marked restricted: every file gets the lock badge (requires_auth)")
    u = urllib.parse.urlsplit(meta_url)
    names = {f.get("name") for f in files if isinstance(f, dict)}
    sums = next((n for n in ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt") if n in names), "")
    src.label = md.get("title") if isinstance(md.get("title"), str) else ident
    left = 0
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
            continue
        name = f["name"]
        if only and name != only:
            continue
        ft = file_type(name)
        if not ft:
            left += 1
            continue
        url = "%s://%s/download/%s/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""), urllib.parse.quote(name, safe="/"))
        size = int(f["size"]) if str(f.get("size", "")).isdigit() else None
        sha1 = f["sha1"] if isinstance(f.get("sha1"), str) and re.match(r"^[0-9a-fA-F]{40}$", f["sha1"]) else ""
        auth = ""
        if restricted:
            auth = "the item is marked restricted"
        elif str(f.get("private", "")).lower() == "true":
            auth = "the file is marked private"
        fi = FileItem(url, name, ft, size, sha1, auth, "item metadata")
        if sums:
            fi.listed_sums = "%s://%s/download/%s/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""), sums)
        src.files.append(fi)
    if only and not src.files:
        src.why = "%s has no file called %s that Artemis can use" % (ident, only)
    elif not src.files:
        src.why = "%s has no .zip/.7z/.rar or Xbox package files (%s left out)" % (ident, plural(left, "other file"))
    elif left:
        src.notes.append("%s left out (not .zip/.7z/.rar/package, or index and system files)" % plural(left, "file"))


def from_nginx_json(src, page_url, data):
    folder = page_url if page_url.endswith("/") else page_url.rsplit("/", 1)[0] + "/"
    left = 0
    for e in data:
        if not isinstance(e, dict) or not isinstance(e.get("name"), str):
            continue
        if e.get("type") == "directory":
            src.sub.append(urllib.parse.urljoin(folder, urllib.parse.quote(e["name"]) + "/"))
            continue
        ft = file_type(e["name"])
        if not ft:
            left += 1
            continue
        size = e.get("size") if isinstance(e.get("size"), int) and not isinstance(e.get("size"), bool) else None
        src.files.append(FileItem(urllib.parse.urljoin(folder, urllib.parse.quote(e["name"])), e["name"], ft, size,
                                  found_by="folder listing"))
    return left


def read_page(url):
    """GET a page (folder index or JSON) whole, up to PAGE_CAP"""
    return http(url, more=lambda r: PAGE_CAP if (r.ctype in ("text/html", "application/xhtml+xml", "application/json", "text/plain")
                                                 or r.ctype.endswith("+json")) else STFS_HDR)


def add_page_files(src, body, page_url):
    files, subs = page_links(body, page_url)
    left = 0
    names = {last_name(f): f for f in files}
    sums = next((names[n] for n in ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt") if n in names), None)
    for f in files:
        ft = file_type(last_name(f))
        if not ft:
            left += 1
            continue
        fi = FileItem(f, last_name(f), ft, found_by="folder page")
        fi.listed_sums = sums
        src.files.append(fi)
    src.sub += subs
    return left


def expand(link, ask_sub):
    """-> Source with the files a link holds (sizes and logins not checked yet)"""
    src = Source(link)
    mu = meta_url_of(link)
    if mu:
        meta_url, ident, only = mu
        if meta_url != link.split("?", 1)[0].rstrip("/"):
            say("  reading the item's metadata: %s" % short(meta_url))
        r = http(meta_url, cap=META_CAP)
        why = auth_reason(r)
        if why:
            src.why = "the metadata link %s - its file list can't be read without a login; paste the file links instead" % why
            return src
        if r.status != 200:
            src.why = "the metadata link answers %s" % (r.note or "HTTP %s" % r.status)
            return src
        data = json_or_none(r.body)
        if data is None:
            src.why = "the metadata link doesn't answer JSON (is it really a /metadata/ endpoint?)"
            return src
        from_metadata(src, meta_url, ident, only, data)
        return src
    name = last_name(link)
    ft = file_type(name) if not link.endswith("/") else None
    if ft in ("zip", "7z", "rar"):
        src.files.append(FileItem(link, name, ft, found_by="direct link"))
        return src
    if ft == "rvol":
        src.why = "that's a later volume of a RAR set - paste the link of its .rar (first volume)"
        return src
    # anything else: look at what it answers (a folder page, a JSON listing, or a file without a known extension)
    r = read_page(link)
    why = auth_reason(r)
    if why:
        if ft == "stfs?" and r.status in (401, 403):
            src.why = "it %s, so its header can't be read to see what it is" % why
        else:
            src.why = "it %s - a folder needs to be readable; paste the file links instead (they'll get the lock badge)" % why
        return src
    if r.status in (404, 410):
        src.why = "not found (HTTP %d)" % r.status
        return src
    if r.status not in (200, 206):
        src.why = r.note or "the server answers HTTP %s" % r.status
        return src
    body = r.body
    final = r.url
    looks_json = r.ctype.endswith("json") or body[:1] in (b"{", b"[")
    if looks_json:
        data = json_or_none(body)
        if isinstance(data, dict) and isinstance(data.get("files"), list):
            fu = urllib.parse.urlsplit(final)
            m = re.match(r"^/(?:metadata|details)/([^/]+)", fu.path)
            ident = urllib.parse.unquote(m.group(1)) if m else name
            from_metadata(src, final, ident, "", data)
            return src
        if isinstance(data, list) and data and all(isinstance(e, dict) and "name" in e for e in data):
            left = from_nginx_json(src, final, data)
            src.label = urllib.parse.urlsplit(final).path
            if left:
                src.notes.append("%s left out (not .zip/.7z/.rar/package)" % plural(left, "file"))
            return folder_more(src, ask_sub) if src.sub else src
        if data is not None:
            src.why = "it answers JSON, but not a file list Artemis knows (an item's \"files\" or an nginx listing)"
            return src
    if r.ctype in ("text/html", "application/xhtml+xml") or body[:256].lstrip().lower().startswith((b"<!doctype html", b"<html")):
        left = add_page_files(src, body, final)
        src.label = urllib.parse.unquote(urllib.parse.urlsplit(final).path)
        if not src.files and not src.sub:
            if looks_like_login(body):
                src.why = "it gives a sign-in page - paste the direct file links instead (they'll get the lock badge)"
            else:
                src.why = "the page has no links to .zip/.7z/.rar or Xbox package files"
            return src
        if left:
            src.notes.append("%s left out (not .zip/.7z/.rar/package, or index and system files)" % plural(left, "link"))
        return folder_more(src, ask_sub) if src.sub else src
    # a file: an Xbox package, or an archive behind a link without its name
    h = stfs_header(body)
    if h:
        fi = FileItem(link, r.disposition_name or name, "stfs?", r.size, found_by="direct link")
        src.files.append(fi)
        return src
    dn = r.disposition_name or last_name(final)
    dft = file_type(dn)
    if dft in ("zip", "7z", "rar"):
        src.files.append(FileItem(link, dn, dft, r.size, found_by="direct link"))
        return src
    src.why = "it isn't a .zip/.7z/.rar, an Xbox package or a folder page (%s)" % (r.ctype or "no content type")
    return src


def folder_more(src, ask_sub):
    """subfolders: one level down when the user says so"""
    subs = list(dict.fromkeys(src.sub))
    src.sub = []
    if not subs:
        return src
    if not ask_sub(len(subs), bool(src.files)):
        if not src.files:
            src.why = "the folder only has subfolders (%d) and you didn't look inside them" % len(subs)
        return src
    for n, s in enumerate(subs[:MAX_PAGES], 1):
        say("    folder %d of %d: %s" % (n, min(len(subs), MAX_PAGES), short(urllib.parse.unquote(urllib.parse.urlsplit(s).path), 70)))
        r = read_page(s)
        if r.status != 200:
            src.notes.append("subfolder %s: %s" % (last_name(s), auth_reason(r) or r.note or "HTTP %s" % r.status))
            continue
        data = json_or_none(r.body) if (r.ctype.endswith("json") or r.body[:1] == b"[") else None
        if isinstance(data, list):
            from_nginx_json(src, r.url, data)
        else:
            add_page_files(src, r.body, r.url)
        src.sub = []          # one level only
    if len(subs) > MAX_PAGES:
        src.notes.append("only the first %d subfolders were read" % MAX_PAGES)
    if not src.files:
        src.why = "no .zip/.7z/.rar or Xbox package files in the folder or its subfolders"
    return src


def group_volumes(files):
    """x.part1.rar + x.part2.rar ... and x.rar + x.r00 ... -> one item each (archive_parts)"""
    sets, out, rvols = {}, [], {}
    for fi in files:
        base = fi.name.rsplit("/", 1)[-1]
        m = PART_RAR.match(base)
        if fi.ftype == "rar" and m:
            sets.setdefault((fi.url.rsplit("/", 1)[0], m.group(1).lower()), []).append((int(m.group(2)), fi))
        elif fi.ftype == "rvol":
            m2 = OLD_VOL.match(base)
            rvols.setdefault((fi.url.rsplit("/", 1)[0], m2.group(1).lower()), []).append((int(m2.group(2)), fi))
        else:
            out.append(fi)
    dropped = 0
    for key, vols in sets.items():
        vols.sort(key=lambda v: v[0])
        if vols[0][0] != 1:
            dropped += len(vols)
            continue
        first = vols[0][1]
        first.parts = [v[1] for v in vols[1:]]
        out.append(first)
    for fi in list(out):
        if fi.ftype == "rar" and not PART_RAR.match(fi.name.rsplit("/", 1)[-1]):
            key = (fi.url.rsplit("/", 1)[0], fi.name.rsplit("/", 1)[-1][:-4].lower())
            if key in rvols:
                fi.parts = [v[1] for v in sorted(rvols.pop(key), key=lambda v: v[0])]
    dropped += sum(len(v) for v in rvols.values())
    order = {f.url: i for i, f in enumerate(files)}
    out.sort(key=lambda f: order.get(f.url, 0))
    return out, dropped


def find_more_volumes(fi):
    """a pasted x.part1.rar / x.rar: look for its next volumes (stops at the first that isn't there)"""
    base = fi.name.rsplit("/", 1)[-1]
    folder = fi.url.rsplit("/", 1)[0] + "/"
    m = re.match(r"^(.*)\.part(0*1)\.rar$", base, re.I)
    if m:
        stem, width = m.group(1), len(m.group(2))
        name_of = lambda n: "%s.part%0*d.rar" % (stem, width, n)
        nums = range(2, 1000)
    elif base.lower().endswith(".rar") and not PART_RAR.match(base):
        stem = base[:-4]
        name_of = lambda n: "%s.r%02d" % (stem, n)
        nums = range(0, 100)
    else:
        return
    for n in nums:
        nm = name_of(n)
        url = folder + urllib.parse.quote(nm)
        r = http(url, "HEAD")
        if r.status in (400, 403, 405, 501):
            r = http(url, rng="bytes=0-0", cap=1)
        if r.status not in (200, 206, 401, 403, "login"):
            break
        p = FileItem(url, nm, "rvol", r.size, found_by="next volume")
        p.auth = auth_reason(r)
        fi.parts.append(p)


# ------------------------------------------------------------------ checking each file (size, login, package header)
def probe(fi):
    """fills size / range_ok / auth / stfs, or drop (why it's left out)"""
    if fi.ftype == "stfs?":
        r = http(fi.url, rng="bytes=0-%d" % (STFS_HDR - 1), cap=STFS_HDR)
        why = auth_reason(r)
        if why:
            fi.drop = "it %s, so its header can't be read to see what it is" % why
            return
        if r.status not in (200, 206):
            fi.drop = r.note or "HTTP %s" % r.status
            return
        h = stfs_header(r.body)
        if not h:
            fi.drop = "not an Xbox package (no LIVE/PIRS header)"
            return
        if h["magic"] == "CON":
            fi.drop = "a CON package (signed by a console), not an official LIVE/PIRS one"
            return
        if h["content_type"] == 0x000B0000 and h["title_id"] in ("00000000", "FFFFFFFF"):
            fi.drop = "a title update without a title ID in its header"
            return
        if h["content_type"] in ADDON_TYPES:
            fi.drop = "it's an Xbox package of the %s kind: add-ons go in dlc.json (build_dlc.bat), not in the main catalog" % STFS_TYPES[h["content_type"]]
            return
        if h["content_type"] in PROFILE_TYPES:
            fi.drop = "it's a %s: it belongs in a profile's folder, not in Content\\0000000000000000" % STFS_TYPES[h["content_type"]]
            return
        why = "" if h["content_type"] == 0x000B0000 else stfs_problem(h, r.size)   # 1.3: any other sound one-file package is kept
        if why:
            fi.drop = "an Xbox package, but %s" % why
            return
        fi.stfs = h
        fi.size = r.size or fi.size
        fi.range_ok = r.status == 206
        return
    r = http(fi.url, "HEAD")
    if r.status in (400, 403, 405, 501) or (r.status == 200 and r.size is None):
        r2 = http(fi.url, rng="bytes=0-0", cap=1)
        if r2.status in (200, 206) or r.status in (400, 405, 501) or r.status == 200:
            r = r2
    why = auth_reason(r)
    if why:
        fi.auth = fi.auth or why
        for p in fi.parts:
            p.auth = p.auth or why
        return
    if r.status in (404, 410):
        fi.drop = "not found (HTTP %d)" % r.status
        return
    if r.status not in (200, 206):
        fi.note = "couldn't check it (%s) - kept without a size" % (r.note or "HTTP %s" % r.status)
        return
    if r.ctype in ("text/html", "application/xhtml+xml") and (r.size is None or r.size < (4 << 20)) and \
            not fi.name.lower().endswith((".htm", ".html")) and (fi.size is None or r.size != fi.size):
        page = http(fi.url, cap=262144)
        if looks_like_login(page.body):
            fi.auth = "gives a sign-in page instead of the file"
        else:
            fi.drop = "the link gives a web page, not the file"
        return
    if r.size is not None:
        if fi.size is not None and fi.size != r.size:
            fi.note = "the listing said %s bytes, the server says %s - using the server's" % (format(fi.size, ","), format(r.size, ","))
        fi.size = r.size
    fi.range_ok = r.status == 206 or (r.h("Accept-Ranges").lower() == "bytes")
    if r.status == 200 and not fi.range_ok and r.size is not None:
        r3 = http(r.url, rng="bytes=0-0", cap=1)
        fi.range_ok = r3.status == 206


SUMS_CACHE, SUMS_LOCK = {}, threading.Lock()


def sums_for(url):
    """a SHA256SUMS listing -> {name: sha256}, read once"""
    with SUMS_LOCK:
        if url in SUMS_CACHE:
            return SUMS_CACHE[url]
    out = {}
    r = http(url, cap=SUMS_CAP)
    if r.status == 200 and r.ctype not in ("text/html",):
        for line in r.body.decode("utf-8", "replace").splitlines():
            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
            if m:
                out[os.path.basename(m.group(2).replace("\\", "/"))] = m.group(1).lower()
    with SUMS_LOCK:
        SUMS_CACHE[url] = out
    return out


def find_sha256(fi, blind):
    base = fi.name.rsplit("/", 1)[-1]
    if fi.listed_sums:
        fi.sha256 = sums_for(fi.listed_sums).get(base, "")
    elif blind:
        folder = fi.url.rsplit("/", 1)[0] + "/"
        for n in ("SHA256SUMS", "sha256sums.txt"):
            fi.sha256 = sums_for(folder + n).get(base, "")
            if fi.sha256:
                break
    if not fi.sha256 and blind and not fi.auth:
        r = http(fi.url + ".sha256", cap=4096)
        if r.status == 200 and r.ctype != "text/html":
            m = re.search(r"\b([0-9a-fA-F]{64})\b", r.body.decode("utf-8", "replace"))
            fi.sha256 = m.group(1).lower() if m else ""


def hash_file(fi):
    h, got, t0 = hashlib.sha256(), 0, time.time()
    last = t0
    req = urllib.request.Request(fi.url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with OPENER.open(req, timeout=TIMEOUT[0]) as r:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            got += len(b)
            if time.time() - last > 2:
                last = time.time()
                pct = " (%d%%)" % (got * 100 // fi.size) if fi.size else ""
                say("      hashing %s: %d MB%s, %.1f MB/s" % (title_from(fi.name)[:40], got >> 20, pct,
                                                           got / 1048576.0 / max(0.1, time.time() - t0)))
    if fi.size and got != fi.size:
        raise IOError("got %d bytes, expected %d" % (got, fi.size))
    fi.sha256 = h.hexdigest()


# ------------------------------------------------------------------ questions
class Asker(object):
    def __init__(self, yes):
        self.yes = yes

    def ask(self, prompt, default=""):
        if self.yes:
            say("%s%s" % (prompt, default))
            return default
        try:
            v = input(prompt)
        except EOFError:
            say("")
            return default
        v = v.strip()
        return v if v else default

    def yesno(self, prompt, default):
        v = self.ask("%s [%s] " % (prompt, "Y/n" if default else "y/N"), "y" if default else "n").lower()
        return v.startswith("y") if v else default


def read_links(asker, path, before=()):
    """-> [(url, notes)]; "again" (typed, or in the --links file) = every link you added before"""
    raw = []
    if path:
        with open(path, encoding="utf-8-sig") as f:
            raw = [ln for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
    else:
        say("Paste 1 to %d links, one per line. Finish with an empty line." % MAX_LINKS)
        if before:
            say("Or type  again  to look through the %s you added before for files you left out." % plural(len(before), "link"))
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
            if len(raw) >= MAX_LINKS:
                say("  that's %d links - the most one run takes." % MAX_LINKS)
                break
    if any(ln.strip().lower() == "again" for ln in raw):
        if not before:
            say("  again: there are no links from before in your list.")
        raw = [ln for ln in raw if ln.strip().lower() != "again"] + list(before)
    links, seen = [], set()
    for ln in raw:
        url, notes, refused = clean_link(ln)
        if refused:
            say("  left out %s: %s" % ("a link" if "@" in ln else short(ln.strip(), 70), refused))
            continue
        if url in seen:
            continue
        seen.add(url)
        links.append((url, notes))
    fresh = [x for x in links if x[0] not in before]
    if len(fresh) > MAX_LINKS:                        # links from before don't count: they're only looked through again
        say("  %d new links given - only the first %d are read." % (len(fresh), MAX_LINKS))
        keep = {x[0] for x in fresh[:MAX_LINKS]}
        links = [x for x in links if x[0] in before or x[0] in keep]
    return links


def list_files(files, limit=25):
    w = min(60, max(len(title_from(f.name)) for f in files)) if files else 10
    for i, f in enumerate(files[:limit], 1):
        bits = [fmt_size(f.size) if f.size is not None else ""]
        if f.parts:
            bits.append("%d volumes" % (1 + len(f.parts)))
        if f.auth:
            bits.append("login")
        say("    %3d. %-*s %s" % (i, w, title_from(f.name)[:w], "  ".join(b for b in bits if b)))
    if len(files) > limit:
        say("         ... and %d more" % (len(files) - limit))


def pick_numbers(text, n):
    keep = set()
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        m = re.match(r"^(\d+)(?:-(\d+))?$", part)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b > n or a > b:
            return None
        keep.update(range(a, b + 1))
    return sorted(keep)


def apply_filters(files, words, exts):
    out = files
    if exts:
        want = {e.lower().lstrip(".") for e in re.split(r"[,\s]+", exts) if e}
        want = {"package" if e in ("stfs", "package", "pkg", "tu", "none") else e for e in want}
        out = [f for f in out if (("package" if f.ftype == "stfs?" else f.ftype) in want)]
    for w in [w for w in re.split(r"\s+", words.strip()) if w]:
        neg = w.startswith("-") and len(w) > 1
        w = w[1:].lower() if neg else w.lower()
        out = [f for f in out if (w in urllib.parse.unquote(f.name).lower()) != neg]
    return out


def choose_files(asker, src, a):
    files = src.files
    if len(files) <= 1:
        return files
    say("  Found %s%s:" % (plural(len(files), "file"), (", %s in all" % fmt_size(sum(f.size for f in files)))
                           if all(f.size is not None for f in files) else ""))
    list_files(files)
    while True:
        types = sorted({("package" if f.ftype == "stfs?" else f.ftype) for f in files})
        words = asker.ask("  Keep only names with these words (Enter = all; -word leaves out, e.g. usa -demo): ", a.keyword or "")
        exts = ""
        if len(types) > 1:
            exts = asker.ask("  Keep only these types (Enter = all of %s): " % " ".join(types), a.ext or "")
        kept = apply_filters(files, words, exts)
        if not kept:
            say("  Nothing matches that - try again.")
            if asker.yes:
                return []
            continue
        if len(kept) != len(files):
            say("  %s kept:" % plural(len(kept), "file"))
            list_files(kept)
        v = asker.ask("  Add these %d? Enter = yes, n = filter again, or numbers like 1-5,8: " % len(kept), "y")
        if v.lower().startswith("y"):
            return kept
        if v.lower().startswith("n"):
            continue
        nums = pick_numbers(v, len(kept))
        if nums:
            return [kept[i - 1] for i in nums]
        say("  Didn't understand %r." % v)


def section_key(it):
    """an entry's section/kind -> the answer that gives it (360, original_xbox, homebrew, ports, patches)"""
    if it.get("kind") == "patch":
        return "patches"
    return {"xbox360": "360", "og_xbox": "original_xbox", "homebrew": "homebrew", "ports": "ports"}.get(it.get("section"))


def choose_section(asker, a, last, used=None):
    default = a.section or used or last or "360"
    say("  Section: 1 = 360   2 = original_xbox   3 = homebrew   4 = ports   5 = patches")
    while True:
        v = asker.ask("  Section [%s]: " % default, default).strip().lower()
        key = SECTION_ALIAS.get(v.replace(" ", "_"))
        if key:
            break
        say("  Pick 1-5 or a name: 360, original_xbox, homebrew, ports, patches")
        if asker.yes:
            key = "360"
            break
    sec = next(s for s in SECTIONS if s[0] == key)
    section, kind = sec[2], sec[3]
    if key == "patches":
        v = asker.ask("  Patches for which console? 1 = Xbox 360, 2 = Original Xbox [1]: ", "1").strip().lower()
        section = "og_xbox" if v in ("2", "og", "og_xbox", "original_xbox", "xbox", "original") else "xbox360"
    k = (a.kind or "").strip().lower() or asker.ask("  Kind [%s] (game, port, patch, homebrew): " % kind, kind).strip().lower()
    if k in KINDS and k not in ("title_update", "dlc"):
        kind = k
    elif k != kind:
        say("  %r isn't a kind for these - keeping %s" % (k, kind))
    return key, section, kind


def ask_title_id(asker, a, kind):
    while True:
        v = (a.title_id or asker.ask("  Title ID of the game these %s are for (8 hex digits; Enter = fill it in later): " %
                                     {"port": "ports", "patch": "patches"}.get(kind, kind), "")).strip()
        if not v or TID_RE.match(v):
            return v.upper()
        say("  %r isn't 8 hex digits (e.g. 545400A3)." % v)
        if a.title_id or asker.yes:
            return ""


# ------------------------------------------------------------------ the file
def load_existing(path):
    if not os.path.exists(path):
        return {"schema": SCHEMA, "items": []}
    with open(path, encoding="utf-8-sig") as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        raise ValueError("it isn't an %s file (no \"items\" list)" % SCHEMA)
    return doc


def taken_ids(out_dir, items):
    ids = {str(it.get("id")) for it in items if isinstance(it, dict) and it.get("id")}
    ed = os.path.join(out_dir, "entries")
    for d in (ed, os.path.join(ed, "title_updates")):
        if os.path.isdir(d):
            ids.update(os.path.splitext(n)[0].lower() for n in os.listdir(d) if n.lower().endswith(".json"))
    return ids


def make_entry(fi, section, kind, title_id, today, link):
    e = {}
    if fi.stfs and fi.stfs["content_type"] != 0x000B0000:     # 1.3: a one-file package: Content\0000000000000000\<TID>\<type>
        h = fi.stfs
        base = urllib.parse.unquote(fi.name).rsplit("/", 1)[-1]
        title = title_from(fi.name)
        if h["name"] and re.match(r"^[0-9a-f]{16,42}(\.(pirs|live|con|stfs))?$", base, re.I):
            title = h["name"]                                 # named by its content ID: the header's name reads better
        god = is_onefile_god(h)
        e.update({"title": utf8_cut(title, 128), "section": "og_xbox" if h["content_type"] == 0x00005000 else "xbox360",
                  "kind": "game", "title_id": h["title_id"], "media_id": h["media_id"], "package_type": "raw",
                  "_content_type": "%08X (%s)" % (h["content_type"], STFS_TYPES.get(h["content_type"], "content")) +
                  (" - one file, %d SVOD part%s: the store splits it on the console" % (h["data_parts"], "" if h["data_parts"] == 1 else "s") if god else "")})
    elif fi.stfs:
        h = fi.stfs
        base = urllib.parse.unquote(fi.name).rsplit("/", 1)[-1]
        tu = re.search(r"(?:\bTU|Title[ _]?Update)[ _]?(\d{1,3})\b", base, re.I)
        title = title_from(fi.name)
        if h["name"] and re.match(r"^(tu[0-9a-f]{8}_[0-9a-f]{8}|[0-9a-f]{16,42})$", base, re.I):
            title = "%s \u00b7 Title Update%s" % (h["name"], " %d" % int(tu.group(1)) if tu else "")
        e.update({"title": utf8_cut(title, 128), "section": "xbox360", "kind": "title_update", "title_id": h["title_id"],
                  "media_id": h["media_id"], "package_type": "raw_tu"})
    else:
        e.update({"title": title_from(fi.name), "section": section, "kind": kind})
        m = NAME_TID.match(e["title"]) if kind == "game" and not title_id else None
        if m and m.group("tid").upper() not in ("00000000", "FFFFFFFF"):
            title_id = m.group("tid").upper()          # the name stays as it is; build_local.bat shows the game's name
        if title_id:
            e["title_id"] = title_id
        e["package_type"] = fi.ftype
    e["archive_url"] = url_encode(fi.url)                          # 1.4: UTF-8 percent-encoded, %XX never doubled
    if fi.parts:
        e["archive_parts"] = [url_encode(p.url) for p in fi.parts]
    if fi.size is not None:
        e["size_bytes"] = fi.size        # x.part1.rar: the first volume's size, like build_catalog.py --check-links
    if fi.sha256:
        e["sha256"] = fi.sha256
    if fi.sha1:
        e["sha1"] = fi.sha1.upper()
    if fi.stfs and fi.stfs["content_type"] == 0x000B0000:
        e["base_version"] = fi.stfs["base_version"]
        base = fi.name.rsplit("/", 1)[-1]
        if FATX_NAME.match(base) and not base.endswith((" ", ".")):
            e["tu_file"] = base
    if fi.auth or any(p.auth for p in fi.parts):
        e["requires_auth"] = True
    e["added_date"] = today
    e["_source"] = link                  # "_" fields: build_catalog.py leaves them out of catalog.json
    e["_found_by"] = fi.found_by
    return e


ORDER = ("id", "title", "section", "kind", "title_id", "media_id", "package_type", "archive_url", "archive_parts", "size_bytes",
         "sha256", "sha1", "base_version", "tu_file", "requires_auth", "added_date")


def ordered(e):
    out = {k: e[k] for k in ORDER if k in e}
    out.update((k, v) for k, v in e.items() if k not in out and not k.startswith("_"))
    out.update((k, v) for k, v in e.items() if k not in out)
    return out


def merge(existing, new):
    """new entries into the file: a link already there is updated (its id and your words kept)"""
    items = [encode_entry_urls(it) for it in existing if isinstance(it, dict)]   # 1.4: older entries' links encoded too
    by_url = {it.get("archive_url"): it for it in items}
    added = updated = 0
    for e in new:
        encode_entry_urls(e)
        old = by_url.get(e["archive_url"])
        if old is None:
            items.append(e)
            by_url[e["archive_url"]] = e
            added += 1
            continue
        for k in ("size_bytes", "archive_parts", "sha1", "requires_auth", "_found_by", "_source"):
            if k in e:
                old[k] = e[k]
            elif k == "requires_auth":
                old.pop(k, None)
        for k in ("sha256", "media_id", "base_version", "tu_file", "title_id"):
            if k in e and not old.get(k):
                old[k] = e[k]
        updated += 1
    return [ordered(it) for it in items], added, updated


def safety_check(items):
    bad = []
    for it in items:
        for k in it:
            if k.lower() in BANNED_KEYS:
                bad.append("%s: field %s" % (it.get("id"), k))
        for u in [it.get("archive_url"), it.get("_source")] + list(it.get("archive_parts") or []):
            if isinstance(u, str) and url_secret(u):
                bad.append("%s: %s" % (it.get("id"), url_secret(u)))
    return bad


def write_json(path, doc):
    if os.path.exists(path):
        shutil.copyfile(path, path + ".bak")
    body = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.replace(path + ".part", path)


def load_build_catalog(path, out_dir):
    cands = [path] if path else [os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_catalog.py"),
                                 os.path.join(out_dir, "build_catalog.py")]
    for c in cands:
        if c and os.path.isfile(c):
            try:
                spec = importlib.util.spec_from_file_location("artemis_build_catalog", c)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if hasattr(mod, "live_check"):
                    return mod, c
            except Exception as x:          # an old or broken copy: checking is a bonus, not a must
                say("  (couldn't load %s to check the entries: %s)" % (c, x))
    return None, None


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description="Turn up to 12 of your own HTTP(S) storage links into Artemis 360 catalog entries "
                                             "(user_sources.json).")
    ap.add_argument("-o", "--output", default="user_sources.json", help="the file to write (default user_sources.json here)")
    ap.add_argument("--links", help="read the links from this text file instead of asking (one per line, # = comment)")
    ap.add_argument("--section", help="360, original_xbox, homebrew, ports or patches (asked if left out)")
    ap.add_argument("--kind", help="game, port, patch or homebrew (default: the section's)")
    ap.add_argument("--title-id", help="the base game's title ID for ports and patches")
    ap.add_argument("--keyword", help="for folders and items with many files: keep names with these words (-word leaves out)")
    ap.add_argument("--ext", help="for folders and items with many files: keep these types (zip 7z rar package)")
    ap.add_argument("--subfolders", action="store_true", help="also read a folder page's subfolders (one level) without asking")
    ap.add_argument("--hash", action="store_true", help="download and SHA-256 ports and patches that have no hash (optional: "
                                                        "without it they're written with no sha256)")
    ap.add_argument("--quick", action="store_true", help="trust item metadata sizes (no request per file)")
    ap.add_argument("--yes", action="store_true", help="take every default without asking")
    ap.add_argument("--dry-run", action="store_true", help="show what would be written, write nothing")
    ap.add_argument("--recheck", action="store_true",
                    help="also check again the files already in user_sources.json (sizes, logins) and update their entries")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--build-catalog", help="build_catalog.py to check the entries with (default: the one next to this script)")
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    TIMEOUT[0] = a.timeout
    asker = Asker(a.yes)
    say("import_sources %s - your own links -> Artemis 360 catalog entries - created by V\u00a3XN\u00d8IR" % VERSION)
    out = os.path.abspath(a.output)
    out_dir = os.path.dirname(out)
    try:
        doc = load_existing(out)
    except (OSError, ValueError) as x:
        say("%s can't be read (%s). Fix or move it first - nothing was changed." % (out, x))
        return 1
    olds = [it for it in doc["items"] if isinstance(it, dict)]
    known = set()                                    # every link already in the list: never checked again (unless --recheck)
    for it in olds:
        if isinstance(it.get("archive_url"), str):
            known.add(url_encode(it["archive_url"]))             # 1.4: compared encoded
        known.update(url_encode(u) for u in it.get("archive_parts") or [] if isinstance(u, str))
    by_source = {}
    for it in olds:
        by_source.setdefault(it.get("_source") or "", []).append(it)
    before = [u for u in sorted(by_source, key=lambda u: -len(by_source[u])) if u.startswith(("http://", "https://"))]
    if olds:
        say("%s has %s already, from %s:" % (os.path.basename(out), plural(len(olds), "entry", "entries"), plural(len(before), "link")))
        for u in before[:15]:
            say("  %6s  %s" % (format(len(by_source[u]), ","), short(u, 80)))
        if len(before) > 15:
            say("          ... and %d more" % (len(before) - 15))
        say("They stay as they are. Paste what you forgot%s." % (
            " - files already in the list aren't checked again" if not a.recheck else " (--recheck: links already in the list are checked again)"))
    say("")
    links = read_links(asker, a.links, before)
    if not links:
        say("No links - nothing written.")
        return 1
    today = time.strftime("%Y-%m-%d")
    taken = taken_ids(out_dir, doc["items"])
    existing_by_url = {it.get("archive_url"): it for it in doc["items"] if isinstance(it, dict)}
    new, last_section, skipped, kept_known = [], None, [], [0]
    sub_answer = [a.subfolders or None]

    def ask_sub(n, has_files):
        if sub_answer[0] is None:
            sub_answer[0] = asker.yesno("  The folder has %s. Look inside %s too (one level down)?" % (
                plural(n, "subfolder"), "it" if n == 1 else "them"),
                                        not has_files)
        return sub_answer[0]

    for no, (link, notes) in enumerate(links, 1):
        say("[%d/%d] %s" % (no, len(links), short(link)))
        for n in notes:
            say("  note: %s" % n)
        sub_answer[0] = a.subfolders or None
        src = expand(link, ask_sub)
        for n in src.notes:
            say("  note: %s" % n)
        if src.files:
            src.files, dropped = group_volumes(src.files)
            if dropped:
                say("  note: %s left out (RAR volumes without their first volume)" % plural(dropped, "volume"))
                if not src.files:
                    src.why = "only later volumes of a RAR set - paste the link of its first volume (.part1.rar or .rar)"
        if src.files and not a.recheck:
            had = [f for f in src.files if url_encode(f.url) in known]
            if had:
                src.files = [f for f in src.files if url_encode(f.url) not in known]
                kept_known[0] += len(had)
                say("  %s already in your list - left as %s, not checked again%s" % (
                    plural(len(had), "file"), "it is" if len(had) == 1 else "they are", "" if src.files else " (nothing new in this link)"))
                if not src.files:
                    say("")
                    continue
        if not src.files:
            say("  skipped: %s" % src.why)
            skipped.append((link, src.why))
            say("")
            continue
        files = choose_files(asker, src, a)
        if not files:
            say("  skipped: no files picked")
            say("")
            continue
        if len(files) + len(new) > MAX_FILES:
            say("  only %d more entries fit in one run - the rest of this link is left out" % (MAX_FILES - len(new)))
            files = files[:MAX_FILES - len(new)]
        if len(files) == 1 and files[0].found_by == "direct link" and files[0].ftype == "rar" and not files[0].parts:
            find_more_volumes(files[0])
            if files[0].parts:
                say("  found %d more volume%s of this RAR set" % (len(files[0].parts), "" if len(files[0].parts) == 1 else "s"))
        need = [f for f in files if not (a.quick and f.size is not None and f.found_by == "item metadata" and f.ftype != "stfs?")]
        if need:
            say("  checking %s (size, login, package header) ..." % plural(len(need), "file"))
            with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
                list(pool.map(probe, need))
        for f in files:
            if f.drop:
                say("  left out %s: %s" % (title_from(f.name)[:50], f.drop))
        files = [f for f in files if not f.drop]
        if not files:
            skipped.append((link, "nothing usable in it"))
            say("  skipped: nothing usable in it")
            say("")
            continue
        locked = [f for f in files if f.auth]
        tus = [f for f in files if f.stfs]
        rest = [f for f in files if not f.stfs]
        total = sum(f.size for f in files if f.size is not None)
        say("  %s, %s%s%s" % (plural(len(files), "file"), fmt_size(total) if total else "size unknown",
                              " (%d without a size)" % sum(1 for f in files if f.size is None) if total and any(f.size is None for f in files) else "",
                              ", %d need%s a login (lock badge)" % (len(locked), "s" if len(locked) == 1 else "") if locked else ""))
        for f in locked[:3]:
            say("    login: %s - %s" % (title_from(f.name)[:50], f.auth))
        for f in files:
            if f.note:
                say("    note: %s - %s" % (title_from(f.name)[:50], f.note))
            if f.range_ok is False and not f.auth:
                say("    note: %s - the server doesn't do Range: no resume or extra connections on the console" % title_from(f.name)[:50])
        if tus:
            ntu = sum(1 for f in tus if f.stfs["content_type"] == 0x000B0000)
            if ntu:
                say("  %s found by their headers (section 360, kind title_update)" % plural(ntu, "title update"))
            if len(tus) > ntu:                    # 1.3
                kinds = sorted({STFS_TYPES.get(f.stfs["content_type"], "content") for f in tus if f.stfs["content_type"] != 0x000B0000})
                say("  %s found by their headers (%s): they install into Content by their title ID and type" % (
                    plural(len(tus) - ntu, "one-file Xbox package"), ", ".join(kinds)))
        section = kind = title_id = None
        if rest:
            used = [section_key(it) for it in by_source.get(link, [])]
            last_section, section, kind = choose_section(asker, a, last_section, max(set(used) - {None}, key=used.count) if any(used) else None)
            if kind in ("port", "patch"):
                title_id = ask_title_id(asker, a, kind)
                for f in rest:                    # 1.2: a SHA256SUMS / .sha256 next to it, if there is one; never asked
                    if not f.sha256:
                        find_sha256(f, blind=True)
                can = [f for f in rest if not f.sha256 and not f.auth] if a.hash else []
                for f in can:                     # --hash only
                    try:
                        hash_file(f)
                    except LoginRedirect:
                        say("    couldn't hash %s: it sends you to a sign-in page" % title_from(f.name)[:50])
                    except (urllib.error.URLError, OSError, ValueError) as x:
                        say("    couldn't hash %s: %s" % (title_from(f.name)[:50], x))
            else:
                for f in rest:
                    if not f.sha256 and (f.listed_sums or f.found_by in ("direct link", "folder page")):
                        find_sha256(f, blind=f.found_by == "direct link")
        for f in files:
            old = existing_by_url.get(f.url)
            e = make_entry(f, section, kind, title_id, today, link)
            if old and old.get("id"):
                e["id"] = old["id"]
                e["added_date"] = old.get("added_date") or today
            else:
                e["id"] = make_id(e["title"], f.url, taken)
                taken.add(e["id"])
            new.append(ordered(e))
        say("")
    if not new:
        say("Nothing new to add%s - nothing written." % (" (%s already in your list)" % plural(kept_known[0], "file") if kept_known[0] else ""))
        return 1
    items, added, updated = merge(doc["items"], new)
    bad = safety_check(items)
    if bad:
        say("Stopped before writing: something that looks like a login is in an entry (%s). Nothing was written." % "; ".join(bad[:3]))
        return 1
    bc, bc_path = load_build_catalog(a.build_catalog, out_dir)
    problems = 0
    if bc:
        new_ids = {e["id"] for e in new}
        for it in items:
            if it.get("id") not in new_ids:
                continue
            _, errs, warns = bc.live_check(dict(it), it["id"] + ".json")
            warns = [w for w in warns if not w.startswith(("no sha256 or sha1", "no size_bytes"))]
            if errs:
                problems += 1
                say("  %s: %s" % (it["id"], "; ".join(errs)))
            for w in warns:
                say("  %s: note: %s" % (it["id"], w))
    say("Entries: %d new, %d updated, %d kept as they were (%s in %s)%s." % (
        added, updated, len(items) - added - updated, plural(len(items), "entry", "entries"), os.path.basename(out),
        "; %s found already in the list weren't checked again" % plural(kept_known[0], "file") if kept_known[0] else ""))
    nauth = sum(1 for e in new if e.get("requires_auth"))
    nosize = sum(1 for e in new if "size_bytes" not in e)
    if nauth:
        say("  %d need%s a login: on the console %s a lock and %s the login in Hdd1:\\Artemis360\\auth.cfg "
            "(Settings > Network > Server logins on your phone/PC)." % (nauth, "s" if nauth == 1 else "", "it shows" if nauth == 1 else
                                                                         "they show", "uses" if nauth == 1 else "use"))
    if nosize:
        say("  %d without a size: the console's free-space check is skipped for them." % nosize)
    if problems:
        say("  %s that build_catalog.py would stop on - fix them in %s (or paste their links again)." % (
            plural(problems, "entry", "entries"), os.path.basename(out)))
    if skipped:
        say("  %s skipped (above)." % plural(len(skipped), "link"))
    if a.dry_run:
        say("Dry run: nothing written.")
        return 0
    if not a.yes and not asker.yesno("Write %s?" % os.path.basename(out), True):
        say("Nothing written.")
        return 1
    doc_out = {"schema": SCHEMA,
               "about": "Your own links for Artemis 360, made by import_sources.py %s (created by V\u00a3XN\u00d8IR). "
                        "build_catalog.py local adds them to local_catalog\\Artemis360\\catalog.json (or with --out . to the "
                        "folder's own catalog.json). Never put a login, cookie or token in here." % VERSION,
               "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "items": items}
    write_json(out, doc_out)
    say("Wrote %s (%s)." % (out, plural(len(items), "entry", "entries")))
    say("Next: build_local.bat (py build_catalog.py local .) makes local_catalog\\Artemis360\\catalog.json for your USB drive.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped - nothing was written.")
        sys.exit(130)
