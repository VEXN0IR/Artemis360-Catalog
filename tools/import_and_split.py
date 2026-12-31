#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
import_and_split.py 1.0 - Artemis 360 catalog tools
Created by V\u00a3XN\u00d8IR. Python 3, standard library only (nothing to install).

Two jobs in one run:

  A  IMPORT  Reads 1 to 12 storage links and puts every .zip / .7z / .rar in them
             into ONE combined catalog (schema artemis.catalog/1, ids "my-..."):
                 local_catalog\\Artemis360\\imported_catalog.json     (--catalog-out)
  B  SPLIT   Writes each of those items as its own entries\\<id>.json ("my-" taken
             off), the form build.bat compiles into catalog.json.    (--output-dir)

Links it reads
  - item links   https://archive.org/details/<id>   or   .../metadata/<id>
                 (the item's JSON file list; if that fails, <id>_files.xml; then
                 the /download/<id>/ folder page)
  - folder pages https://archive.org/download/<id>/ (read through the item's
                 metadata), Apache / nginx / IIS "Index of" pages, nginx JSON
  - direct links to one .zip / .7z / .rar (x.part1.rar finds its other volumes)

File names it understands
  <Game Title>_<TITLEID>_v<VERSION>.zip
  <Game Title>_<TITLEID>_v<VERSION>_<40-hex SHA-1>.zip
    -> title, title_id (8 hex, upper case), version ("v0.0.1.2"), sha1

Sections (guessed from the link, the item's title and folder names, or picked by you)
  1  Games          xbox360 / game / Games
  2  Arcade (XBLA)  xbox360 / game / Arcade
  3  Indie (XNA)    xbox360 / game / Indie
  4  Demos          xbox360 / demo / Demos  (kind "game" while build_catalog.py has
                                             no "demo" kind - build.bat would stop)
  5  Original Xbox  og_xbox / game / Original Xbox

Use
  import_and_split.bat                       paste links, answer the questions
  import_and_split.bat --url LINK --url LINK2 --latest-only
  import_and_split.bat --links links.txt --dedupe-sha1 --dry-run
  links.txt: one link per line, '#' starts a comment; "| arcade" after a link
  (games / arcade / indie / demos / og) picks that link's section.

Safety
  - nothing in entries\\ is overwritten without --force; --force refreshes the
    files that hold the same links and keeps their id, added_date, likes,
    weekly_downloads and any field you added by hand
  - a link that is already in entries\\ (under any file name) is never added twice
  - logins: none are ever sent or written; token / signature parameters are taken
    out of links, user:password@ links are refused; HTTP 401/403, sign-in pages,
    restricted items and private files get "requires_auth": true
  - every entry is checked with build_catalog.py's own live_check (when it's in
    the catalog folder), so build.bat won't stop on it

Exit codes: 0 OK, 1 a file couldn't be written, 2 nothing usable / bad options.
"""

import argparse
import concurrent.futures
import datetime
import hashlib
import html.parser
import http.client
import importlib.util
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

TOOL_NAME = "import_and_split"
TOOL_VERSION = "1.0"
CREATOR = "V\u00a3XN\u00d8IR"
UA = "Artemis360-%s/%s" % (TOOL_NAME, TOOL_VERSION)

MAX_LINKS = 12
USER_PREFIX = "my-"
ID_MAX = 64                       # build_catalog's ID_RE: a-z 0-9 . _ -, up to 64
CLEAN_ID_MAX = ID_MAX - len(USER_PREFIX)   # so "my-" + id still fits
TITLE_MAX = 128                   # LIVE_FIELDS title: str128 (bytes)
CATEGORY_MAX = 48
ZERO_SHA256 = "0" * 64
DEFAULT_CATALOG = os.path.join("local_catalog", "Artemis360", "imported_catalog.json")
DEFAULT_OUTPUT = "entries"
CATALOG_SCHEMA = "artemis.catalog/1"
CATALOG_ID = "artemis360-imported"
CATALOG_NAME = "Artemis 360 imported links"
MAX_BODY = 64 << 20               # a metadata answer for a 3,500-file item is a few MB

# entries\<id>.json fields, in this order
ORDER = ("id", "title", "section", "kind", "category", "weekly_downloads", "likes", "added_date", "version",
         "description", "title_id", "package_type", "archive_url", "archive_parts", "size_bytes", "sha1", "sha256",
         "requires_auth")
TOOL_FIELDS = set(ORDER)
KEEP_ON_FORCE = ("id", "added_date", "weekly_downloads", "likes")

# (key, label, section, kind, category)
GROUPS = (
    ("games", "Games", "xbox360", "game", "Games"),
    ("arcade", "Arcade (XBLA)", "xbox360", "game", "Arcade"),
    ("indie", "Indie (XNA)", "xbox360", "game", "Indie"),
    ("demos", "Demos", "xbox360", "demo", "Demos"),
    ("og", "Original Xbox", "og_xbox", "game", "Original Xbox"),
)
GROUP = {g[0]: g for g in GROUPS}
GROUP_ALIAS = {
    "1": "games", "games": "games", "game": "games", "full": "games", "360": "games", "xbox360": "games", "god": "games",
    "2": "arcade", "arcade": "arcade", "xbla": "arcade",
    "3": "indie", "indie": "indie", "indies": "indie", "xna": "indie", "xblig": "indie",
    "4": "demos", "demos": "demos", "demo": "demos", "trial": "demos", "trials": "demos",
    "5": "og", "og": "og", "og_xbox": "og", "ogxbox": "og", "original": "og", "original_xbox": "og", "xbox1": "og",
    "bc": "og", "classic": "og",
}
# checked in this order on the link + item title (+ collections), then on each file's folders
GROUP_RULES = (
    ("demos", re.compile(r"\b(?:demos?|trials?)\b")),
    ("indie", re.compile(r"\b(?:indies?|xna|xblig|community games?)\b")),
    ("og", re.compile(r"\b(?:original xbox|og xbox|ogxbox|xbox ?1|xbox classic|classic xbox|"
                      r"backwards? compatib\w*|bc)\b")),
    ("arcade", re.compile(r"\b(?:xbla|arcade)\b")),
)

SECTIONS = ("xbox360", "og_xbox", "ports", "homebrew")
SECTION_ALIAS = {"xbox_360": "xbox360", "360": "xbox360", "x360": "xbox360", "xbox360": "xbox360",
                 "original_xbox": "og_xbox", "og_xbox": "og_xbox", "ogxbox": "og_xbox", "og": "og_xbox",
                 "xbox1": "og_xbox", "xbox_1": "og_xbox", "classic": "og_xbox", "xbox_classic": "og_xbox",
                 "port": "ports", "ports": "ports", "homebrew": "homebrew"}
KINDS = ("game", "port", "patch", "homebrew", "title_update", "dlc", "demo")

IGNORE_NAME = re.compile(r"(?:_meta\.xml|_files\.xml|_meta\.sqlite|_reviews\.xml|\.sqlite3?|_thumb\.[a-z0-9]+|"
                         r"__ia_thumb\.[a-z0-9]+|_itemimage\.[a-z0-9]+|\.torrent|thumbs\.db|desktop\.ini|\.ds_store|"
                         r"\.htaccess|\.htpasswd|^(?:sha256sums|sha1sums|md5sums|sha512sums|readme|license|licence|"
                         r"changelog|copying|authors|index)(?:\.(?:txt|md|html?))?)$", re.I)
ARCHIVE_EXT = {".zip": "zip", ".7z": "7z", ".rar": "rar"}
PART_RAR = re.compile(r"^(?P<base>.*)\.part(?P<n>\d+)\.rar$", re.I)
OLD_VOL = re.compile(r"^(?P<base>.*)\.r(?P<n>\d\d)$", re.I)
LOGIN_SEG = re.compile(r"^(?:login|signin|sign-in|sign_in|logon|log-in|log_in)(?:\.(?:php|html?|aspx|jsp))?$", re.I)
SECRET_PARAM = re.compile(r"^(?:token|access_?token|auth|auth_?token|authorization|api_?key|apikey|key|sig|signature|"
                          r"secret|session|session_?id|sessid|sid|cookie|password|passwd|pass|pwd|expires|policy|"
                          r"key-pair-id|x-amz-.*|x-goog-.*|googleaccessid|se|sp|sv|sr|st|skoid|sktid|skt|ske|sks|skv)$",
                          re.I)

# "<Game Title>_<TITLEID>_v<VERSION>[_<SHA-1>]" (spaces work as well as "_"; "(TITLEID)" / "[TITLEID]" too)
NAME_FULL = re.compile(r"^(?P<title>.*?)[\s_]+[\[(]?(?P<tid>[0-9A-Fa-f]{8})[\])]?[\s_]+[vV](?P<ver>\d+(?:\.\d+){0,5})"
                       r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?(?P<tags>(?:[\s_]*[\[(][^\])]*[\])])*)[\s_]*$")
NAME_TID = re.compile(r"^(?P<title>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?"
                      r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?$")
NAME_SHA1 = re.compile(r"^(?P<title>.*?\S)[\s_]+(?P<sha1>[0-9A-Fa-f]{40})$")
HEX40 = re.compile(r"^[0-9A-Fa-f]{40}$")
DISC_RE = re.compile(r"\b(?:disc|disk|dvd|cd)\s*[-_#]?\s*(\d+)\b", re.I)
TAG_RE = re.compile(r"[(\[]([^)\]]+)[)\]]")
REGION_WORDS = {
    "usa", "us", "ntsc", "ntsc-u", "ntsc-uc", "ntsc-j", "ntsc-k", "europe", "eu", "eur", "pal", "japan", "jp", "jpn",
    "asia", "korea", "kor", "kr", "australia", "aus", "au", "uk", "germany", "ger", "de", "france", "fra", "fr",
    "spain", "spa", "es", "italy", "ita", "it", "world", "russia", "rus", "ru", "china", "chn", "cn", "brazil", "br",
    "taiwan", "tw", "hong kong", "hk", "nordic", "scandinavia", "netherlands", "nl", "poland", "pl", "canada", "ca",
    "latin america", "mexico", "mx", "region free", "en", "ja", "ko", "zh", "pt", "sv", "multi", "multi3", "multi5",
    "multi6", "rev 1", "rev 2", "rev 3", "rev a", "rev b", "v1", "v2", "beta", "proto", "prototype",
}
WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(10)} | {"lpt%d" % i for i in range(10)}

TIMEOUT = [30.0]
QUIET = [False]


# ====================================================================== small helpers
def say(s=""):
    if not QUIET[0]:
        print(s, flush=True)


def plural(n, word, many=None):
    return "%s %s" % (format(n, ","), word if n == 1 else (many or word + "s"))


def fmt_size(n):
    if n is None:
        return "size unknown"
    for unit, shift in (("GB", 30), ("MB", 20), ("KB", 10)):
        if n >= 1 << shift:
            return "%.1f %s" % (n / float(1 << shift), unit)
    return "%d bytes" % n


def short(url, width=96):
    return url if len(url) <= width else url[:width // 2 - 2] + " ... " + url[-(width // 2 - 3):]


def utf8_cut(s, limit):
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return b[:limit].decode("utf-8", "ignore").rstrip()


def find_repo_root():
    """the catalog folder: the first of cwd / the script's parent / the script's own folder that has entries\\ or
    build.bat in it"""
    here = Path(__file__).resolve().parent
    for cand in (Path.cwd(), here.parent, here):
        if (cand / "entries").is_dir() or (cand / "build.bat").is_file() or (cand / "build_catalog.py").is_file():
            return cand
    return Path.cwd()


def show_path(path, root):
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(path)


def write_atomic(path, data, backup=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(str(tmp), "wb") as f:
        f.write(data)
    if backup and path.exists():
        bak = path.with_name(path.name + ".bak")
        try:
            if bak.exists():
                bak.unlink()
            os.replace(str(path), str(bak))
        except OSError:
            pass
    os.replace(str(tmp), str(path))


def today_str():
    return datetime.date.today().isoformat()


# ====================================================================== links
PCT_ESC = re.compile(r"%[0-9A-Fa-f]{2}")
URL_PATH_SAFE = "/:@!$&'()*+,;=~-._"
URL_QUERY_SAFE = "/?:@!$&'()*+,;=~-._"


def _pct(s, safe):
    out, pos = [], 0
    for m in PCT_ESC.finditer(s):                 # a %XX already there stays (upper-case hex): never encoded twice
        out.append(urllib.parse.quote(s[pos:m.start()], safe=safe))
        out.append(m.group(0).upper())
        pos = m.end()
    out.append(urllib.parse.quote(s[pos:], safe=safe))
    return "".join(out)


def url_encode(url):
    """the same rule as build_catalog.py 2.11+ / import_sources.py 1.4+: spaces and non-ASCII characters in the path,
    query and fragment UTF-8 percent-encoded (\u2122 -> %E2%84%A2), %XX kept as it is (never doubled), the delimiters
    kept, an international host name in its IDNA form. Running it again changes nothing."""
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


def url_key(url):
    """a link compared by what it points at: http/https, www., %26 / & and %20 / space count as the same"""
    if not isinstance(url, str):
        return ""
    u = urllib.parse.urlsplit(url.strip())
    host = u.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    q = urllib.parse.unquote(u.query)
    return host + urllib.parse.unquote(u.path) + ("?" + q if q else "")


def is_login_url(url):
    return any(LOGIN_SEG.match(seg) for seg in urllib.parse.urlsplit(url).path.split("/") if seg)


def clean_link(raw):
    """-> (clean link, [notes], refusal or ""). Takes tokens out, refuses user:password@, encodes the rest."""
    s = raw.strip().strip("<>\"'").strip()
    notes = []
    u = urllib.parse.urlsplit(s)
    if u.scheme.lower() not in ("http", "https") or not u.netloc:
        return None, notes, "not an http(s) link"
    if "@" in u.netloc:
        return None, notes, ("it has a user name and password in it (user:pass@host). Links can't carry logins: "
                             "paste the plain link (the login goes in auth.cfg on the console)")
    kept, gone = [], []
    for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True):
        (gone if SECRET_PARAM.match(k) else kept).append((k, v))
    if gone:
        notes.append("took %s out of the link (a token or signature can't be kept in a catalog)" %
                     ", ".join(sorted({k for k, _ in gone})))
    host = u.netloc.lower()
    if host == "www.archive.org":
        host = "archive.org"
    q = urllib.parse.urlencode(kept, quote_via=urllib.parse.quote, safe="/:@!$'()*+,;~-._")
    return url_encode(urllib.parse.urlunsplit((u.scheme.lower(), host, _pct(u.path or "/", URL_PATH_SAFE), q, ""))), notes, ""


def url_secret(url):
    """the reason a link can't be written, or "" (the last check before anything is written)"""
    u = urllib.parse.urlsplit(url)
    if "@" in u.netloc:
        return "user:password@ in the link"
    bad = [k for k, _ in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if SECRET_PARAM.match(k)]
    return ("token-like parameter %s in the link" % ", ".join(bad)) if bad else ""


def last_name(url):
    return urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])


def file_type(name):
    """-> zip | 7z | rar | rvol | None (left out)"""
    base = name.rstrip("/").rsplit("/", 1)[-1]
    if not base or base.startswith(".") or IGNORE_NAME.search(base):
        return None
    low = base.lower()
    for ext, t in ARCHIVE_EXT.items():
        if low.endswith(ext):
            return t
    if OLD_VOL.match(base):
        return "rvol"
    return None


# ====================================================================== HTTP (no logins, ever)
class LoginRedirect(Exception):
    def __init__(self, url):
        Exception.__init__(self, url)
        self.url = url


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme.lower() not in ("http", "https"):
            raise urllib.error.HTTPError(newurl, code, "redirect to a non-web link", headers, fp)
        if is_login_url(newurl):
            raise LoginRedirect(newurl)
        new = urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)
        if new is not None and req.get_method() == "HEAD":
            new.method = "HEAD"           # urllib turns a redirected HEAD into a GET (= the whole file)
        return new


OPENER = urllib.request.build_opener(Redirects)


class Resp(object):
    def __init__(self, status, url, headers=None, body=b"", note=""):
        self.status, self.url, self.headers, self.body, self.note = status, url, headers, body, note

    def header(self, name):
        return (self.headers.get(name) if self.headers is not None else None) or ""


def fetch(url, method="GET", headers=None, limit=MAX_BODY, timeout=None):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h, method=method)
    try:
        with OPENER.open(req, timeout=timeout or TIMEOUT[0]) as r:
            body = b""
            if method != "HEAD" and limit:
                chunks, got = [], 0
                while got < limit:
                    b = r.read(min(1 << 16, limit - got))
                    if not b:
                        break
                    chunks.append(b)
                    got += len(b)
                body = b"".join(chunks)
            return Resp(r.status, r.geturl(), r.headers, body)
    except LoginRedirect as x:
        return Resp("login", x.url, note="sends you to a sign-in page")
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read(1 << 16)
        except Exception:
            pass
        return Resp(e.code, e.geturl() or url, e.headers, body)
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        return Resp(None, url, note="can't connect: %s" % getattr(e, "reason", e))


def fetch_retry(url, tries=3, **kw):
    r = None
    for i in range(tries):
        r = fetch(url, **kw)
        if r.status is None or r.status in (429, 500, 502, 503, 504):
            if i + 1 < tries:
                time.sleep((2, 5, 10)[i])
                continue
        return r
    return r


def auth_reason(r):
    if r.status == "login":
        return "sends you to a sign-in page (%s)" % urllib.parse.urlsplit(r.url).netloc
    if r.status in (401, 403):
        return "answers HTTP %d (needs a login)" % r.status
    return ""


def disposition_name(cd):
    if not cd:
        return ""
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd)
    if m:
        return urllib.parse.unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"([^"]+)"', cd) or re.search(r"filename\s*=\s*([^;]+)", cd)
    return m.group(1).strip() if m else ""


def json_or_none(body):
    try:
        return json.loads(body.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None


# ====================================================================== what a link holds
class FileRec(object):
    def __init__(self, url, name, ftype, size=None, sha1="", auth="", found_by=""):
        self.url, self.name, self.ftype, self.size = url, name, ftype, size
        self.sha1 = sha1.upper() if sha1 and HEX40.match(sha1) else ""
        self.auth, self.found_by = auth, found_by   # auth: why it needs a login ("" = it doesn't)
        self.parts = []                             # RAR volumes after the first
        self.probe = size is None or found_by == "direct link"
        self.missing = ""
        self.source = None


class Source(object):
    def __init__(self, link, explicit=None):
        self.link, self.explicit = link, explicit   # explicit: a group key picked for this link (or None)
        self.files, self.notes, self.why = [], [], ""
        self.label, self.ident, self.found_by = "", "", ""
        self.text = link                            # what the section guess looks at
        self.auto = "games"
        self.left = 0                               # files left out (sidecars, other types)
        self.chosen = None                          # group picked at the prompt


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
    """-> file links in the page's own folder only (no parent, sub-folders, sort links, other sites or site menus)"""
    p = LinkParser()
    try:
        p.feed(body.decode("utf-8", "replace"))
    except Exception:
        pass
    base = urllib.parse.urljoin(page_url, p.base) if p.base else page_url
    bu = urllib.parse.urlsplit(base)
    folder = bu.path if bu.path.endswith("/") else bu.path.rsplit("/", 1)[0] + "/"
    out, seen = [], set()
    for href in p.links:
        href = href.strip()
        if not href or href.startswith(("?", "#", "mailto:", "javascript:")):
            continue
        u = urllib.parse.urlsplit(urllib.parse.urljoin(base, href))
        if u.scheme != bu.scheme or u.netloc.lower() != bu.netloc.lower() or u.query or not u.path.startswith(folder):
            continue
        rest = u.path[len(folder):]
        if not rest or "/" in rest.rstrip("/") or rest.endswith("/"):
            continue                                # the folder itself, deeper paths, sub-folders
        absu = url_encode(urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "", "")))
        k = url_key(absu)
        if k in seen:
            continue
        seen.add(k)
        out.append(absu)
    return out


def ia_parts(link):
    """/details/<id>[/x], /metadata/<id>[/x], /download/<id>[/x] -> (kind, id, rest) or None"""
    u = urllib.parse.urlsplit(link)
    m = re.match(r"^/(details|metadata|download)/([^/]+)/?(.*)$", u.path)
    if not m:
        return None
    return m.group(1), urllib.parse.unquote(m.group(2)), urllib.parse.unquote(m.group(3)).strip("/")


def is_ia_host(link):
    host = urllib.parse.urlsplit(link).netloc.lower().split(":")[0]
    return host == "archive.org" or host.endswith(".archive.org")


def ia_download_url(link, ident, name):
    u = urllib.parse.urlsplit(link)
    return url_encode("%s://%s/download/%s/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""),
                                                  urllib.parse.quote(name, safe="/")))


def add_file(src, url, name, size=None, sha1="", auth="", found_by=""):
    ft = file_type(name)
    if not ft:
        src.left += 1
        return None
    f = FileRec(url, name, ft, size, sha1, auth, found_by)
    f.source = src
    src.files.append(f)
    return f


def from_metadata(src, link, ident, only, prefix, data):
    """an item's JSON metadata -> files at /download/<id>/<name>. -> True if it was a usable answer"""
    if not isinstance(data, dict):
        return False
    if not data:
        src.why = "no item called %s there (the metadata answer is empty)" % ident
        return True
    if data.get("error"):
        src.why = "the metadata answer says: %s" % str(data["error"])[:160]
        return True
    if data.get("is_dark"):
        src.why = "the item %s isn't available (it's dark)" % ident
        return True
    md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    ident = md.get("identifier") or ident
    src.ident = ident
    title = md.get("title")
    if isinstance(title, list):
        title = " ".join(str(t) for t in title)
    src.label = title if isinstance(title, str) and title.strip() else ident
    coll = md.get("collection")
    coll = " ".join(coll) if isinstance(coll, list) else (coll if isinstance(coll, str) else "")
    src.text = " ".join((src.link, ident, src.label, coll))
    if str(md.get("mediatype", "")).lower() == "collection":
        src.why = ("%s is a collection, not an item: open it and paste the links of the items you want (up to %d)" %
                   (ident, MAX_LINKS))
        return True
    files = data.get("files")
    if not isinstance(files, list):
        return False
    restricted = str(md.get("access-restricted-item", "")).lower() == "true" or \
        str(md.get("access-restricted", "")).lower() == "true"
    if restricted:
        src.notes.append("the item is marked restricted: every file gets \"requires_auth\": true (a lock badge)")
    src.found_by = "item metadata"
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
            continue
        name = f["name"]
        if only and name != only:
            continue
        if prefix and not name.startswith(prefix + "/"):
            continue
        size = int(f["size"]) if str(f.get("size", "")).strip().isdigit() else None
        sha1 = f.get("sha1") if isinstance(f.get("sha1"), str) else ""
        auth = "the item is marked restricted" if restricted else \
            ("the file is marked private" if str(f.get("private", "")).lower() == "true" else "")
        add_file(src, ia_download_url(link, ident, name), name, size, sha1, auth, "item metadata")
    return True


def from_files_xml(src, link, ident, only, prefix, body):
    """<id>_files.xml (the item's file list as XML) -> True if it could be read"""
    text = body.decode("utf-8", "replace")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return False                                # never expand entities from a server
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return False
    if root.tag != "files":
        return False
    src.ident = src.ident or ident
    src.label = src.label or ident
    src.found_by = "item file list (_files.xml)"
    for f in root.findall("file"):
        name = f.get("name")
        if not name or (only and name != only) or (prefix and not name.startswith(prefix + "/")):
            continue
        size_t = (f.findtext("size") or "").strip()
        priv = (f.findtext("private") or "").strip().lower() == "true"
        add_file(src, ia_download_url(link, ident, name), name, int(size_t) if size_t.isdigit() else None,
                 (f.findtext("sha1") or "").strip(), "the file is marked private" if priv else "",
                 "item file list (_files.xml)")
    return True


def from_listing(src, page_url, r):
    """an HTML folder page or an nginx JSON listing (already fetched) -> files"""
    ctype = r.header("Content-Type").lower()
    body = r.body or b""
    head = body[:64].lstrip()
    if "json" in ctype or head.startswith(b"["):
        data = json_or_none(body)
        if isinstance(data, list):
            folder = page_url if page_url.endswith("/") else page_url.rsplit("/", 1)[0] + "/"
            src.found_by = "folder listing (JSON)"
            for e in data:
                if not isinstance(e, dict) or not isinstance(e.get("name"), str) or e.get("type") == "directory":
                    continue
                size = e.get("size") if isinstance(e.get("size"), int) and not isinstance(e.get("size"), bool) else None
                add_file(src, url_encode(urllib.parse.urljoin(folder, urllib.parse.quote(e["name"]))), e["name"],
                         size, found_by="folder listing (JSON)")
            return True
    if "html" in ctype or head[:1] == b"<":
        src.found_by = "folder page"
        m = re.search(rb"<title[^>]*>(.*?)</title>", body[:65536], re.I | re.S)
        if m and not src.label:
            src.label = re.sub(r"\s+", " ", html.unescape(m.group(1).decode("utf-8", "replace"))).strip()
        for u in page_links(body, r.url or page_url):
            add_file(src, u, last_name(u), found_by="folder page")
        return True
    return False


def scan_ia_item(src, link, ident, only="", prefix=""):
    host = urllib.parse.urlsplit(link)
    meta = "%s://%s/metadata/%s" % (host.scheme, host.netloc, urllib.parse.quote(ident, safe=""))
    src.ident = ident
    r = fetch_retry(meta, timeout=max(TIMEOUT[0], 60))
    if r.status == 200 and from_metadata(src, link, ident, only, prefix, json_or_none(r.body)):
        return
    if auth_reason(r):
        src.why = "the item's file list %s - it can't be read without one" % auth_reason(r)
        return
    note = "item metadata: %s" % (r.note or ("HTTP %s" % r.status) if r.status != 200 else "not a usable answer")
    xml_url = "%s://%s/download/%s/%s_files.xml" % (host.scheme, host.netloc, urllib.parse.quote(ident, safe=""),
                                                     urllib.parse.quote(ident, safe=""))
    r2 = fetch_retry(xml_url, timeout=max(TIMEOUT[0], 60))
    if r2.status == 200 and from_files_xml(src, link, ident, only, prefix, r2.body):
        src.notes.append(note + " - read %s_files.xml instead" % ident)
        return
    page = "%s://%s/download/%s/%s" % (host.scheme, host.netloc, urllib.parse.quote(ident, safe=""),
                                        (urllib.parse.quote(prefix) + "/") if prefix else "")
    r3 = fetch_retry(page)
    if auth_reason(r3):
        src.why = "the item's folder page %s" % auth_reason(r3)
        return
    if r3.status == 200 and from_listing(src, page, r3):
        src.notes.append(note + " - read the item's folder page instead (sizes are asked one by one)")
        if only:
            src.files = [f for f in src.files if f.name == only.rsplit("/", 1)[-1]]
        return
    src.why = "couldn't read the item %s (%s; folder page: %s)" % (ident, note, r3.note or "HTTP %s" % r3.status)


def find_more_volumes(f):
    """x.part1.rar given alone: ask for x.part2.rar, x.part3.rar ... until one isn't there"""
    m = PART_RAR.match(last_name(f.url))
    if not m or int(m.group("n")) != 1:
        return
    width = len(m.group("n"))
    stem = f.url[:f.url.lower().rfind(".part")]
    for n in range(2, 200):
        u = "%s.part%0*d.rar" % (stem, width, n)
        r = fetch(u, "HEAD")
        if r.status not in (200, 206):
            break
        f.parts.append(u)


def scan_link(src):
    link = src.link
    ia = ia_parts(link)
    if ia and (ia[0] in ("details", "metadata") or is_ia_host(link)):
        kind, ident, rest = ia
        if kind == "download" and rest and file_type(rest):
            # one file of an item: its size / SHA-1 / private flag from the item's metadata
            src.found_by = "direct link"
            name = rest
            f = add_file(src, link, last_name(link), found_by="direct link")
            if f is None:
                src.why = "%s isn't a .zip/.7z/.rar" % last_name(link)
                return
            r = fetch_retry(link.split("/download/")[0] + "/metadata/" + urllib.parse.quote(ident, safe=""),
                            timeout=max(TIMEOUT[0], 60))
            data = json_or_none(r.body) if r.status == 200 else None
            if isinstance(data, dict):
                md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
                src.label = md.get("title") if isinstance(md.get("title"), str) else ident
                coll = md.get("collection")
                coll = " ".join(coll) if isinstance(coll, list) else (coll if isinstance(coll, str) else "")
                src.text = " ".join((link, ident, src.label, coll))
                restricted = str(md.get("access-restricted-item", "")).lower() == "true"
                for fi in data.get("files") or []:
                    if isinstance(fi, dict) and fi.get("name") == name:
                        if str(fi.get("size", "")).isdigit():
                            f.size = int(fi["size"])
                        if isinstance(fi.get("sha1"), str) and HEX40.match(fi["sha1"]):
                            f.sha1 = fi["sha1"].upper()
                        if restricted or str(fi.get("private", "")).lower() == "true":
                            f.auth = "the item is marked restricted" if restricted else "the file is marked private"
            if f.ftype == "rar":
                find_more_volumes(f)
            return
        prefix = rest if kind == "download" else ""
        only = rest if kind in ("details", "metadata") and rest else ""
        scan_ia_item(src, link, ident, only, prefix)
        return
    name = last_name(link)
    if file_type(name) in ("zip", "7z", "rar"):
        src.found_by = "direct link"
        f = add_file(src, link, name, found_by="direct link")
        if f.ftype == "rar":
            find_more_volumes(f)
        return
    # anything else: a folder page, a JSON listing, or a file behind a link without a file name
    r = fetch(link, "HEAD")
    if r.status in (405, 501) or r.status is None:
        r = None
    if r is not None:
        if auth_reason(r):
            src.why = "the link %s" % auth_reason(r)
            return
        if r.status not in (200, 206):
            src.why = "the link answers HTTP %s" % r.status
            return
        cd_name = disposition_name(r.header("Content-Disposition"))
        ctype = r.header("Content-Type").lower()
        if cd_name and file_type(cd_name) in ("zip", "7z", "rar"):
            src.found_by = "direct link"
            size = r.header("Content-Length")
            f = add_file(src, link, cd_name, int(size) if size.isdigit() else None, found_by="direct link")
            f.probe = False
            return
        if not ("html" in ctype or "json" in ctype or not ctype):
            src.why = "the link is a %s file, not a folder page or a .zip/.7z/.rar" % (ctype.split(";")[0] or "?")
            return
    r = fetch(link, limit=16 << 20)
    if auth_reason(r):
        src.why = "the link %s" % auth_reason(r)
        return
    if r.status != 200:
        src.why = "the link answers %s" % (r.note or "HTTP %s" % r.status)
        return
    if not from_listing(src, link, r):
        src.why = "not a folder page, a JSON listing or a direct .zip/.7z/.rar link"
        return
    if not src.files and src.left == 0:
        src.why = "the page has no links to files in its own folder"


def group_volumes(src):
    """x.part1.rar + x.part2.rar ... (or x.rar + x.r00 ...) -> one file with parts"""
    sets, old = {}, {}
    for f in src.files:
        m = PART_RAR.match(f.name)
        if m:
            sets.setdefault(m.group("base").lower(), []).append((int(m.group("n")), f))
        m2 = OLD_VOL.match(f.name)
        if m2 and f.ftype == "rvol":
            old.setdefault(m2.group("base").lower(), []).append((int(m2.group("n")), f))
    drop = set()
    for base, vols in sets.items():
        vols.sort(key=lambda x: x[0])
        nums = [n for n, _ in vols]
        if nums != list(range(1, len(nums) + 1)):
            src.notes.append("%s: RAR volumes %s - one is missing, the set was left out" %
                             (vols[0][1].name, ",".join(str(n) for n in nums)))
            drop.update(id(f) for _, f in vols)
            continue
        if len(vols) > 1:                       # a lone x.part1.rar keeps the volumes find_more_volumes found
            vols[0][1].parts = [f.url for _, f in vols[1:]]
            drop.update(id(f) for _, f in vols[1:])
    by_name = {f.name.lower(): f for f in src.files}
    for base, vols in old.items():
        vols.sort(key=lambda x: x[0])
        head = by_name.get(base + ".rar")
        nums = [n for n, _ in vols]
        if head is None or nums != list(range(0, len(nums))):
            drop.update(id(f) for _, f in vols)
            if head is not None:
                drop.add(id(head))
            src.notes.append("%s.rar: old-style RAR volumes incomplete - left out" % base)
            continue
        head.parts = [f.url for _, f in vols]
        drop.update(id(f) for _, f in vols)
    for f in src.files:
        if f.ftype == "rvol" and id(f) not in drop:
            drop.add(id(f))
    if drop:
        src.files = [f for f in src.files if id(f) not in drop]


# ====================================================================== sizes and logins (HEAD)
def probe_one(f):
    r = fetch(f.url, "HEAD")
    if r.status in (405, 501) or (r.status == 200 and not r.header("Content-Length")):
        r = fetch(f.url, headers={"Range": "bytes=0-0"}, limit=1)
    a = auth_reason(r)
    if a:
        f.auth = a
        return
    if r.status in (404, 410):
        f.missing = "HTTP %d" % r.status
        return
    if r.status not in (200, 206):
        return                                       # can't tell: kept without a size
    if "text/html" in r.header("Content-Type").lower():
        f.auth = "answers a web page instead of the file (a sign-in page?)"
        return
    size = None
    cr = r.header("Content-Range")
    m = re.search(r"/(\d+)\s*$", cr)
    if r.status == 206 and m:
        size = int(m.group(1))
    elif r.status == 200 and r.header("Content-Length").isdigit():
        size = int(r.header("Content-Length"))
    if size is not None and f.size is None:
        f.size = size


def probe_all(files, workers):
    todo = [f for f in files if f.probe]
    if not todo:
        return
    say("Checking %s (size and login) with %d at a time ..." % (plural(len(todo), "file"), workers))
    done, last = 0, time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        for _ in ex.map(probe_one, todo):
            done += 1
            if time.time() - last > 5 or done == len(todo):
                say("  %s of %s checked" % (format(done, ","), format(len(todo), ",")))
                last = time.time()


# ====================================================================== names -> title, title ID, version
def tid_ok(tid, strict):
    t = tid.upper()
    if t in ("00000000", "FFFFFFFF"):
        return False
    if strict:
        return True
    if not re.search(r"\d", t):
        return False
    if t.isdigit() and re.match(r"^(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$", t):
        return False                                 # 20061122: a date, not a title ID
    return True


def stem_of(name):
    base = urllib.parse.unquote(name).rstrip("/").rsplit("/", 1)[-1]
    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
    return re.sub(r"\.(zip|7z|rar)$", "", base, flags=re.I)


def tidy_title(s):
    s = s.replace("_", " ")
    s = re.sub(r"[(\[]\s*[)\]]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" -._,;:|\u2013\u2014")


def parse_name(name):
    """-> (title, title_id, version, sha1) from a file name"""
    stem = stem_of(name)
    m = NAME_FULL.match(stem)
    if m and tid_ok(m.group("tid"), True):
        title = tidy_title(m.group("title") + " " + (m.group("tags") or ""))   # "..._v1.0 (Alt)": tags join the title
        return (title or tidy_title(stem), m.group("tid").upper(), "v" + m.group("ver"),
                (m.group("sha1") or "").upper())
    m = NAME_TID.match(stem)
    if m and tid_ok(m.group("tid"), False):
        title = tidy_title(m.group("title"))
        return title or tidy_title(stem), m.group("tid").upper(), "", (m.group("sha1") or "").upper()
    m = NAME_SHA1.match(stem)
    if m:
        return tidy_title(m.group("title")) or tidy_title(stem), "", "", m.group("sha1").upper()
    return tidy_title(stem) or "Untitled", "", "", ""


def version_key(version):
    """v0.0.0.19 -> (0, 0, 0, 19); trailing zeros dropped so v1.0 == v1.0.0; no version -> ()"""
    if not version:
        return ()
    parts = [int(p) for p in version.lstrip("vV").split(".") if p.isdigit()]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def variant_key(title):
    """disc number + region / build tags in brackets: (USA), [PAL], (Europe, Japan), (Disc 2) ..."""
    disc = DISC_RE.search(title)
    tags = []
    for m in TAG_RE.finditer(title):
        words = [w.strip().lower() for w in re.split(r"[,+/&]", m.group(1)) if w.strip()]
        if words and all(w in REGION_WORDS for w in words):
            tags.append(",".join(sorted(words)))
    return (disc.group(1) if disc else "", tuple(sorted(tags)))


def slug(text):
    t = re.sub(r"[\u2122\u2120\u00a9\u00ae]", "", text)           # \u2122 \u2120 \u00a9 \u00ae: not "tm" in an id
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"[^a-z0-9._-]+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-._")


def windows_safe(cid):
    cid = cid.strip(" .-_")
    if cid.split(".")[0] in WINDOWS_RESERVED:
        cid = cid + "-item"
    return cid


def make_clean_id(title, tid, version, suffix=""):
    """'0 day Attack on Earth', 584109B7, v0.0.1.2 -> 0-day-attack-on-earth-584109b7-v0.0.1.2 (at most 61, so the
    combined catalog's "my-" id fits in 64). The title part is shortened first, never the title ID or version."""
    tail = "-".join(x for x in (tid.lower(), slug(version), suffix) if x)
    head = slug(title)
    if tail:
        room = CLEAN_ID_MAX - len(tail) - 1
        head = head[:max(room, 0)].rstrip("-._")
        cid = (head + "-" + tail) if head else tail
    else:
        cid = head[:CLEAN_ID_MAX].rstrip("-._") or "item"
    return windows_safe(cid[:CLEAN_ID_MAX].rstrip("-._"))


# ====================================================================== sections
def norm_text(s):
    s = urllib.parse.unquote(s or "").lower()
    return re.sub(r"[\s_\-./+:=?&#%]+", " ", s)


def detect_group(text, default="games"):
    t = norm_text(text)
    for key, rx in GROUP_RULES:
        if rx.search(t):
            return key
    return default


def folder_of(name):
    return name.rsplit("/", 1)[0] if "/" in name else ""


def pick_group_prompt(src, auto, counts):
    labels = "  ".join("%d %s" % (i + 1, g[1]) for i, g in enumerate(GROUPS))
    while True:
        try:
            a = input("      Enter = keep, or pick %s: " % labels).strip().lower()
        except EOFError:
            return None
        if not a:
            return None
        k = GROUP_ALIAS.get(a)
        if k:
            return k
        say("      Type a number from 1 to %d (or just press Enter)." % len(GROUPS))


# ====================================================================== existing entries
class Existing(object):
    def __init__(self):
        self.ids = {}       # casefolded id / file stem -> path
        self.urls = {}      # url_key -> (path, id)
        self.sha1 = {}      # SHA-1 -> path
        self.count = 0
        self.broken = []


def index_entries(out_dir):
    ex = Existing()
    if not out_dir.is_dir():
        return ex
    for path in sorted(out_dir.rglob("*.json")):
        ex.ids.setdefault(path.stem.casefold(), path)
        try:
            with open(str(path), "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            ex.broken.append(path)
            continue
        if not isinstance(data, dict):
            continue
        ex.count += 1
        iid = data.get("id") if isinstance(data.get("id"), str) else path.stem
        ex.ids.setdefault(iid.strip().casefold(), path)
        if isinstance(data.get("archive_url"), str) and data["archive_url"]:
            ex.urls.setdefault(url_key(data["archive_url"]), (path, iid))
        s = data.get("sha1")
        if isinstance(s, str) and HEX40.match(s) and not re.match(r"^0+$", s):
            ex.sha1.setdefault(s.upper(), path)
    return ex


def entry_bytes(e):
    return (json.dumps(e, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def ordered(e, extra=None):
    out = {k: e[k] for k in ORDER if k in e}
    for k, v in (extra or {}).items():
        if k not in out:
            out[k] = v
    return out


# ====================================================================== build_catalog.py's own check
def load_build_catalog(path, roots):
    cands = [Path(path)] if path else [Path(r) / "build_catalog.py" for r in roots]
    for c in cands:
        if c.is_file():
            try:
                sys.dont_write_bytecode = True
                spec = importlib.util.spec_from_file_location("artemis_build_catalog", str(c))
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if hasattr(mod, "live_check"):
                    return mod, c
            except Exception as x:                  # an old or broken copy: checking is a bonus, not a must
                say("  (couldn't load %s to check the entries: %s)" % (c, x))
    return None, None


# ====================================================================== links in
def parse_link_line(line):
    """'https://... | arcade' -> (link, group key or None, problem)"""
    s = line.strip()
    if not s or s.startswith("#"):
        return None, None, ""
    grp = None
    if "|" in s:
        s, _, g = s.partition("|")
        g = g.strip().lower()
        if g:
            grp = GROUP_ALIAS.get(g)
            if not grp:
                return s.strip(), None, "\"%s\" isn't a section (games / arcade / indie / demos / og)" % g
    return s.strip(), grp, ""


def read_links(a, interactive):
    """-> [(link, group or None)] or None (with a message) on a problem"""
    raw = []
    for u in a.urls or []:
        raw.append(u)
    for u in a.url or []:
        raw.append(u)
    if a.links:
        try:
            with open(a.links, "r", encoding="utf-8-sig") as f:
                raw.extend(f.read().splitlines())
        except OSError as x:
            say("Can't read %s: %s" % (a.links, x))
            return None
    if not raw and not interactive:
        raw = sys.stdin.read().splitlines()
    out, seen = [], set()
    if raw:
        for line in raw:
            link, grp, prob = parse_link_line(line)
            if link is None:
                continue
            if prob:
                say("  %s: %s" % (short(link), prob))
                return None
            k = url_key(link)
            if k in seen:
                continue
            seen.add(k)
            out.append((link, grp))
        if len(out) > MAX_LINKS:
            say("%d links given - at most %d in one run. Split them over two runs." % (len(out), MAX_LINKS))
            return None
        return out
    say("Paste 1 to %d links, one per line: item links (/details/... or /metadata/...), folder pages," % MAX_LINKS)
    say("or direct .zip/.7z/.rar links. Add \"| arcade\" (games/arcade/indie/demos/og) to pick a section.")
    say("An empty line starts.")
    while len(out) < MAX_LINKS:
        try:
            line = input("  link %d: " % (len(out) + 1))
        except EOFError:
            break
        if not line.strip():
            break
        link, grp, prob = parse_link_line(line)
        if link is None:
            continue
        if prob:
            say("    %s - type the link again" % prob)
            continue
        k = url_key(link)
        if k in seen:
            say("    (already in the list)")
            continue
        seen.add(k)
        out.append((link, grp))
    if len(out) == MAX_LINKS:
        say("  %d links - starting." % MAX_LINKS)
    return out


# ====================================================================== main
def parse_args(argv):
    ap = argparse.ArgumentParser(
        prog="import_and_split.py",
        description="Artemis 360 (created by %s): read 1-%d storage links, write one combined catalog "
                    "(artemis.catalog/1) and one entries\\<id>.json per item." % (CREATOR, MAX_LINKS),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="With no links on the command line it asks for them (that's what double-clicking the .bat does).")
    ap.add_argument("urls", nargs="*", help="links (or use --url / --links)")
    ap.add_argument("--url", action="append", metavar="URL", help="a link (repeat for more, up to %d)" % MAX_LINKS)
    ap.add_argument("--links", metavar="FILE", help="a text file with one link per line ('#' comments, \"| arcade\")")
    ap.add_argument("--group", metavar="NAME", help="section for every link: games, arcade, indie, demos or og")
    ap.add_argument("--section", help="section for every item (xbox360, og_xbox, ports, homebrew)")
    ap.add_argument("--kind", help="kind for every item (game, demo, homebrew, port, patch ...)")
    ap.add_argument("--category", help="category for every item (Games, Arcade, Indie, Demos ...)")
    ap.add_argument("--output-dir", metavar="DIR", help="where the entry files go (default: entries)")
    ap.add_argument("--catalog-out", metavar="FILE", help="the combined catalog (default: %s)" % DEFAULT_CATALOG)
    ap.add_argument("--latest-only", action="store_true",
                    help="keep only the highest version per title ID (per disc and region tag)")
    ap.add_argument("--dedupe-sha1", action="store_true",
                    help="leave out files whose SHA-1 is already in this run or in entries")
    ap.add_argument("--force", action="store_true",
                    help="refresh entry files that hold the same links (id, added_date, likes, downloads and "
                         "hand-added fields kept)")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
    ap.add_argument("--yes", "-y", action="store_true", help="no questions (sections guessed, no confirmation)")
    ap.add_argument("--no-probe", action="store_true",
                    help="don't ask servers for the sizes of files a listing gave no size for")
    ap.add_argument("--workers", type=int, default=8, help="size checks at a time (default 8)")
    ap.add_argument("--timeout", type=float, default=30.0, help="seconds per request (default 30)")
    ap.add_argument("--build-catalog", metavar="FILE", help="build_catalog.py to check entries with "
                                                            "(default: the one in the catalog folder)")
    ap.add_argument("--no-check", action="store_true", help="don't check entries with build_catalog.py's live_check")
    ap.add_argument("--quiet", action="store_true", help="only the summary")
    ap.add_argument("--version", action="version",
                    version="%s %s - Artemis 360 catalog tools - created by %s" % (TOOL_NAME, TOOL_VERSION, CREATOR))
    return ap.parse_args(argv)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    a = parse_args(sys.argv[1:] if argv is None else argv)
    TIMEOUT[0] = max(5.0, a.timeout)
    workers = max(1, min(32, a.workers))
    root = find_repo_root()
    out_dir = Path(a.output_dir) if a.output_dir else root / DEFAULT_OUTPUT
    cat_path = Path(a.catalog_out) if a.catalog_out else root / DEFAULT_CATALOG

    say("%s %s - Artemis 360 catalog tools - created by %s" % (TOOL_NAME, TOOL_VERSION, CREATOR))
    say("Catalog folder: %s" % root)

    # ---- options
    group_all = None
    if a.group:
        group_all = GROUP_ALIAS.get(a.group.strip().lower())
        if not group_all:
            say("--group %s: use games, arcade, indie, demos or og." % a.group)
            return 2
    sec_o = kind_o = cat_o = None
    if a.section:
        sec_o = SECTION_ALIAS.get(re.sub(r"[\s-]+", "_", a.section.strip().lower()))
        if sec_o not in SECTIONS:
            say("--section %s: use %s." % (a.section, " / ".join(SECTIONS)))
            return 2
    if a.kind:
        kind_o = a.kind.strip().lower()
        if kind_o not in KINDS:
            say("--kind %s: use %s." % (a.kind, " / ".join(KINDS)))
            return 2
    if a.category is not None:
        cat_o = a.category.strip()
        if not cat_o or len(cat_o.encode("utf-8")) > CATEGORY_MAX:
            say("--category: 1 to %d characters." % CATEGORY_MAX)
            return 2
    interactive = not (a.urls or a.url or a.links) and sys.stdin.isatty()
    ask = interactive and not a.yes
    QUIET[0] = a.quiet

    # ---- build_catalog.py (the same check build.bat makes)
    bc = bc_path = None
    if not a.no_check:
        bc, bc_path = load_build_catalog(a.build_catalog, (root, Path(__file__).resolve().parent))
        if bc:
            say("Entries are checked with %s %s." % (show_path(bc_path, root), getattr(bc, "VERSION", "")))
        else:
            say("(build_catalog.py not found - entries aren't checked; build.bat will check them)")
    bc_kinds = tuple(getattr(bc, "KINDS", ())) if bc else ()
    say("")

    # ---- links
    links = read_links(a, interactive)
    if links is None:
        return 2
    if not links:
        say("No links - nothing to do.")
        return 2

    # ---- read every link
    sources, refused = [], 0
    for i, (raw, grp) in enumerate(links, 1):
        link, notes, refusal = clean_link(raw)
        if refusal:
            say("[%d/%d] refused: %s" % (i, len(links), refusal))    # never echoed: it may hold a password
            refused += 1
            continue
        src = Source(link, grp or group_all)
        src.notes.extend(notes)
        say("[%d/%d] %s" % (i, len(links), short(link)))
        scan_link(src)
        group_volumes(src)
        sources.append(src)
        if src.why:
            say("      left out: %s" % src.why)
            continue
        src.auto = detect_group(src.text)
        folders = {}
        for f in src.files:
            g = detect_group(folder_of(f.name), default="")
            if g:
                folders[g] = folders.get(g, 0) + 1
        nauth = sum(1 for f in src.files if f.auth)
        say("      %s%s: %s%s%s" % (src.found_by or "read", (' "%s"' % src.label) if src.label and
                                    src.label != src.ident else "", plural(len(src.files), "archive"),
                                    " (%s left out)" % plural(src.left, "other file") if src.left else "",
                                    ", %d need a login" % nauth if nauth else ""))
        for n in src.notes:
            say("      note: %s" % n)
        if not src.files:
            continue
        if src.explicit or sec_o or kind_o or cat_o:
            g = GROUP[src.explicit] if src.explicit else None
            say("      section: %s" % (g[1] if g else "from your options"))
            continue
        g = GROUP[src.auto]
        extra = ""
        if folders:
            extra = " (folders: %s)" % ", ".join("%s %d" % (GROUP[k][1], n) for k, n in folders.items())
        say("      looks like: %s -> %s / %s / %s%s" % (g[1], g[2], g[3], g[4], extra))
        if ask:
            src.chosen = pick_group_prompt(src, src.auto, folders)
            if src.chosen:
                say("      -> %s" % GROUP[src.chosen][1])
    say("")

    files = [f for s in sources if not s.why for f in s.files]
    if not files:
        say("Nothing to import: no .zip/.7z/.rar files found in %s." % plural(len(links), "link"))
        return 2

    # ---- sizes / logins for files a listing gave no size for
    if a.no_probe:
        for f in files:
            if f.found_by != "direct link":
                f.probe = False
    probe_all(files, workers)
    missing = [f for f in files if f.missing]
    if missing:
        say("  %s not there any more (left out): %s" % (plural(len(missing), "file"),
                                                       ", ".join(f.name for f in missing[:5]) +
                                                       (" ..." if len(missing) > 5 else "")))
        files = [f for f in files if not f.missing]

    # ---- items
    today = today_str()
    items, adapted = [], 0
    for f in files:
        src = f.source
        title, tid, ver, sha1_name = parse_name(f.name)
        title = utf8_cut(title, TITLE_MAX)
        if src.explicit or src.chosen:
            gk = src.explicit or src.chosen
        else:
            gk = detect_group(folder_of(f.name), default="") or src.auto
        _, _, section, kind, category = GROUP[gk]
        section, category = sec_o or section, cat_o or category
        if kind_o:
            kind = kind_o
        elif kind == "demo" and bc and "demo" not in bc_kinds:
            kind = "game"                            # build.bat would stop on kind "demo"
            adapted += 1
        if tid and ver:
            desc = "%s (Title ID: %s, %s)." % (title, tid, ver)
        elif tid:
            desc = "%s (Title ID: %s)." % (title, tid)
        else:
            desc = "%s." % title
        e = {"title": title, "section": section, "kind": kind, "category": category, "weekly_downloads": 0,
             "likes": 0, "added_date": today}
        if ver:
            e["version"] = ver
        e["description"] = desc
        if tid:
            e["title_id"] = tid
        e["package_type"] = "rar" if f.parts else f.ftype
        e["archive_url"] = f.url
        if f.parts:
            e["archive_parts"] = [f.url] + f.parts
        if f.size is not None:
            e["size_bytes"] = f.size
        sha1 = f.sha1 or sha1_name
        if sha1:
            e["sha1"] = sha1
        e["sha256"] = ZERO_SHA256
        e["requires_auth"] = bool(f.auth)
        items.append({"e": e, "f": f, "base": make_clean_id(title, tid, ver), "key": url_key(f.url),
                      "tid": tid, "ver": ver, "title": title})
    found = len(items)

    # ---- filters
    seen, dup_links = set(), 0
    kept = []
    for it in items:
        if it["key"] in seen:
            dup_links += 1
            continue
        seen.add(it["key"])
        kept.append(it)
    items = kept
    dropped_sha1 = 0
    if a.dedupe_sha1:
        seen_sha, kept = set(), []
        for it in items:
            s = it["e"].get("sha1")
            if s and s in seen_sha:
                dropped_sha1 += 1
                continue
            if s:
                seen_sha.add(s)
            kept.append(it)
        items = kept
    dropped_old = variants = 0
    if a.latest_only:
        groups = {}
        for n, it in enumerate(items):
            if not it["tid"]:
                continue
            k = (it["e"]["section"], it["e"]["kind"], it["tid"], variant_key(it["title"]))
            groups.setdefault(k, []).append(n)
        drop = set()
        for k, idx in groups.items():
            best = max(version_key(items[n]["ver"]) for n in idx)
            top, same = [], set()
            for n in idx:
                if version_key(items[n]["ver"]) != best:
                    drop.add(n)
                    continue
                e = items[n]["e"]
                ident = ("sha1", e["sha1"]) if e.get("sha1") else \
                    (("size", e["size_bytes"], items[n]["title"].casefold()) if "size_bytes" in e else ("any",))
                if ident in same:
                    drop.add(n)
                    continue
                same.add(ident)
                top.append(n)
            if len(top) > 1:
                variants += len(top) - 1
        dropped_old = len(drop)
        items = [it for n, it in enumerate(items) if n not in drop]

    # ---- ids (made unique against entries\ and this run)
    ex = index_entries(out_dir)
    taken = set(ex.ids)
    run_ids = {}
    renamed = 0
    for it in items:
        k = it["key"]
        if k in ex.urls:
            it["existing"], it["id"] = ex.urls[k]
            continue
        it["existing"] = None
        cid = it["base"]
        if cid.casefold() in taken and run_ids.get(cid.casefold()) != k:
            h = hashlib.sha1(k.encode("utf-8")).hexdigest()
            n = 6
            cid = make_clean_id(it["title"], it["tid"], it["ver"], h[:n])
            while cid.casefold() in taken and n < 40:
                n += 2
                cid = make_clean_id(it["title"], it["tid"], it["ver"], h[:n])
            renamed += 1
        taken.add(cid.casefold())
        run_ids[cid.casefold()] = k
        it["id"] = cid

    # ---- the check build.bat makes, plus the last safety scan
    bad, warn_kinds = [], {}
    final = []
    for it in items:
        e = ordered(dict(it["e"], id=it["id"]))
        it["e"] = e
        why = url_secret(e["archive_url"]) or next((url_secret(p) for p in e.get("archive_parts", []) if url_secret(p)), "")
        if why:
            bad.append((it["id"], why))
            continue
        if bc:
            try:
                _, errs, warns = bc.live_check(dict(e), e["id"] + ".json")
            except Exception as x:
                errs, warns = ["live_check failed: %s" % x], []
            if errs:
                bad.append((it["id"], "; ".join(errs)))
                continue
            for w in warns:
                if "easy to mix up" in w:
                    continue
                wk = w.split(":")[0]
                warn_kinds[wk] = warn_kinds.get(wk, 0) + 1
        final.append(it)
    items = final

    # ---- the combined catalog (merged with earlier runs by link)
    cat_items = []
    for it in items:
        cid = USER_PREFIX + it["id"]
        if len(cid) > ID_MAX:
            h = hashlib.sha1(it["key"].encode("utf-8")).hexdigest()[:6]
            cid = USER_PREFIX + it["id"][:ID_MAX - len(USER_PREFIX) - 7].rstrip("-._") + "-" + h
        c = dict(it["e"], id=cid)
        c = ordered(c)
        c["_source"] = it["f"].source.link
        cat_items.append(c)
    old_items, old_problem = [], ""
    if cat_path.is_file():
        try:
            with open(str(cat_path), "r", encoding="utf-8-sig") as fh:
                old = json.load(fh)
            if isinstance(old, dict) and isinstance(old.get("items"), list):
                old_items = [x for x in old["items"] if isinstance(x, dict)]
            else:
                old_problem = "it has no \"items\" list"
        except (OSError, ValueError) as x:
            old_problem = str(x)
    new_by_key = {url_key(c["archive_url"]): c for c in cat_items}
    new_ids = {c["id"] for c in cat_items}
    merged, placed, n_updated, n_kept_old, n_dropped_old = [], set(), 0, 0, 0
    for o in old_items:
        k = url_key(o.get("archive_url", ""))
        if k in new_by_key:
            if k not in placed:
                merged.append(new_by_key[k])
                placed.add(k)
                n_updated += 1
            continue
        if o.get("id") in new_ids:
            n_dropped_old += 1
            continue
        merged.append(o)
        n_kept_old += 1
    n_new_cat = 0
    for c in cat_items:
        k = url_key(c["archive_url"])
        if k not in placed:
            merged.append(c)
            placed.add(k)
            n_new_cat += 1

    # ---- entries\ plan
    plan = []      # (action, path, bytes, item)  action: create / overwrite / unchanged / skip-exists / skip-sha1
    for it in items:
        e = it["e"]
        if it["existing"] is not None:
            path = it["existing"]
            if not a.force:
                plan.append(("skip-exists", path, None, it))
                continue
            try:
                with open(str(path), "r", encoding="utf-8-sig") as fh:
                    old = json.load(fh)
                old_raw = path.read_bytes()
            except (OSError, ValueError):
                old, old_raw = {}, b""
            if not isinstance(old, dict):
                old = {}
            new = dict(e)
            for k2 in KEEP_ON_FORCE:
                if k2 in old:
                    new[k2] = old[k2]
            extra = {k2: v for k2, v in old.items() if k2 not in TOOL_FIELDS}
            data = entry_bytes(ordered(new, extra))
            plan.append(("unchanged" if data == old_raw else "overwrite", path, data, it))
            continue
        if a.dedupe_sha1 and e.get("sha1") and e["sha1"] in ex.sha1:
            plan.append(("skip-sha1", ex.sha1[e["sha1"]], None, it))
            continue
        plan.append(("create", out_dir / (it["id"] + ".json"), entry_bytes(e), it))

    counts = {}
    for p in plan:
        counts[p[0]] = counts.get(p[0], 0) + 1
    n_create, n_over = counts.get("create", 0), counts.get("overwrite", 0)

    # ---- show and confirm
    if bad:
        say("%s left out - build_catalog.py would stop on %s:" % (plural(len(bad), "item"),
                                                                  "it" if len(bad) == 1 else "them"))
        for iid, why in bad[:10]:
            say("  %s: %s" % (iid, why))
        if len(bad) > 10:
            say("  ... and %d more" % (len(bad) - 10))
        if any("kind" in w for _, w in bad) and kind_o == "demo":
            say("  (build_catalog.py %s has no \"demo\" kind: leave out --kind demo and demos are written as kind "
                "game, category Demos)" % getattr(bc, "VERSION", ""))
    if not items:
        say("Nothing left to write.")
        return 2
    if ask and not a.dry_run and (n_create or n_over or n_new_cat or n_updated):
        say("Ready: %s in %s, %s%s in %s." % (
            plural(len(merged), "item"), show_path(cat_path, root), plural(n_create, "new file"),
            " + %d refreshed" % n_over if n_over else "", show_path(out_dir, root)))
        try:
            ans = input("Write them? [Y/n] ").strip().lower()
        except EOFError:
            ans = "n"
        if ans not in ("", "y", "yes"):
            say("Nothing was written.")
            return 0

    # ---- write
    failed = 0
    if not a.dry_run:
        if old_problem:
            say("note: %s couldn't be read (%s) - it's replaced (the old file is kept as .bak)" %
                (show_path(cat_path, root), old_problem))
        head = {"schema": CATALOG_SCHEMA, "catalog_id": CATALOG_ID, "name": CATALOG_NAME,
                "about": "Made by %s.py %s (created by %s): your imported links, ids \"my-...\". "
                         "Each item is also in entries\\<id>.json (without \"my-\")." % (TOOL_NAME, TOOL_VERSION, CREATOR),
                "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        hj = json.dumps(head, ensure_ascii=False, separators=(",", ":"))
        body = hj[:-1] + ',"items":[\n' + ",\n".join(json.dumps(c, ensure_ascii=False, separators=(",", ":"))
                                                     for c in merged) + "\n]}\n"
        try:
            write_atomic(cat_path, body.encode("utf-8"), backup=True)
        except OSError as x:
            say("Couldn't write %s: %s" % (cat_path, x))
            failed += 1
        for action, path, data, it in plan:
            if action not in ("create", "overwrite"):
                continue
            try:
                write_atomic(path, data)
            except OSError as x:
                say("Couldn't write %s: %s" % (path, x))
                failed += 1
                counts[action] -= 1

    # ---- summary
    w = "would be " if a.dry_run else ""
    say("")
    say("Summary%s" % (" (dry run - nothing was written)" if a.dry_run else ""))
    ok_src = [s for s in sources if not s.why]
    say("  Links scanned:      %d of %d%s" % (len(ok_src), len(links),
                                              " (%d left out, %d refused)" % (len(sources) - len(ok_src), refused)
                                              if len(ok_src) < len(links) else ""))
    nleft = sum(s.left for s in sources)
    say("  Archives found:     %s%s" % (format(found + len(missing), ","),
                                         " (%s sidecar/other files left out)" % format(nleft, ",") if nleft else ""))
    gone = []
    if missing:
        gone.append("%s not there" % format(len(missing), ","))
    if dup_links:
        gone.append("%s duplicate links" % format(dup_links, ","))
    if dropped_sha1:
        gone.append("%s same SHA-1 (--dedupe-sha1)" % format(dropped_sha1, ","))
    if dropped_old:
        gone.append("%s older versions (--latest-only)" % format(dropped_old, ","))
    if bad:
        gone.append("%s refused by the check" % format(len(bad), ","))
    say("  Items kept:         %s%s" % (format(len(items), ","), (" - left out: " + ", ".join(gone)) if gone else ""))
    if variants:
        say("                      (%d kept as variants: same title ID and version, different file)" % variants)
    say("  Combined catalog:   %s - %s %swritten (%d new, %d updated, %d kept from earlier runs%s)" % (
        show_path(cat_path, root), plural(len(merged), "item"), w, n_new_cat, n_updated, n_kept_old,
        ", %d old with the same id dropped" % n_dropped_old if n_dropped_old else ""))
    parts = ["%s %screated" % (format(counts.get("create", 0), ","), w)]
    if counts.get("overwrite"):
        parts.append("%s %soverwritten (--force)" % (format(counts["overwrite"], ","), w))
    if counts.get("unchanged"):
        parts.append("%s unchanged" % format(counts["unchanged"], ","))
    if counts.get("skip-exists"):
        parts.append("%s skipped (link already in %s%s)" % (format(counts["skip-exists"], ","),
                                                            show_path(out_dir, root),
                                                            "" if a.force else "; --force refreshes them"))
    if counts.get("skip-sha1"):
        parts.append("%s skipped (same SHA-1 already in %s)" % (format(counts["skip-sha1"], ","),
                                                                 show_path(out_dir, root)))
    say("  Entry files:        %s" % ", ".join(parts))
    if renamed:
        say("                      %d got a short hash suffix (another file already had the same id)" % renamed)
    nauth = sum(1 for it in items if it["e"].get("requires_auth"))
    if nauth:
        say("  Need a login:       %d (\"requires_auth\": true - the console shows a lock)" % nauth)
    if adapted:
        say("  Demos:              %d written as kind \"game\", category \"Demos\" (build_catalog.py %s has no "
            "\"demo\" kind)" % (adapted, getattr(bc, "VERSION", "")))
    if warn_kinds:
        say("  Notes from the check: %s" % ", ".join("%s x%d" % (k, n) for k, n in sorted(warn_kinds.items())))
    if ex.broken:
        say("  (%d file%s in %s aren't valid JSON and were ignored when looking for duplicates)" %
            (len(ex.broken), "" if len(ex.broken) == 1 else "s", show_path(out_dir, root)))
    if failed:
        say("%d file%s couldn't be written (see above)." % (failed, "" if failed == 1 else "s"))
        return 1
    if not a.dry_run and (counts.get("create") or counts.get("overwrite")):
        say("Next: run build.bat to compile %s into catalog.json." % show_path(out_dir, root))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped - nothing more was written.")
        sys.exit(130)
