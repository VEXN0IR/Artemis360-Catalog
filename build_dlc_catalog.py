#!/usr/bin/env python3
"""
build_dlc_catalog.py - make dlc.json (schema "artemis.dlc/1"), the Artemis 360
store's add-on catalog, from your own add-on packages. Python 3 standard
library only. Created by V\u00a3XN\u00d8IR.

    py build_dlc_catalog.py --base-catalog catalog.json --source dlc_staging --output dlc.json

dlc.json is SPARSE: a game is in it only when it has at least one add-on, so
catalog.json never carries empty DLC lists and the store shows the
"DLC / Add-ons" row only on games that have some.

--base-catalog  your catalog.json (artemis.catalog/1). Every 8-hex title ID in it
                (title_id, needs_title_id, requires[]) is a game add-ons may
                belong to; the game's name comes from a "game" entry, a title
                update's title ("Halo: Reach · Title Update 1" -> "Halo: Reach")
                or an explicit "game_title" field.
--source        (repeatable) one of:
                - a folder: every .zip / .7z / .rar / raw STFS file in it (any
                  depth) is one add-on item;
                - a JSON index of files you host (a local path or an http(s) URL):
                    {"base_url": "https://my.server/dlc/",
                     "items": [ "https://my.server/dlc/Pack 1.zip",
                                {"url": "Pack 2.7z", "path": "D:/staging/Pack 2.7z"},
                                {"url": "https://my.server/dlc/x.bin", "title_id": "41560855",
                                 "name": "My Add-on", "size_bytes": 1234, "sha256": "..."} ]}
                  An item with a local "path" is read from disk; one with only a
                  URL is looked at over HTTP Range requests (the zip's file list
                  and the first 5.9 KB of each package, not the whole file);
                  --no-remote-peek trusts the fields you wrote instead.
--entries       (1.1, repeatable) a folder of add-on entries, one JSON file each - entries_dlc\\<title ID>\\<id>.json
                as import_dlc.py --to-entries-dlc writes them: archive_url, title_id (or the folder's name),
                name, id, content_type, size_bytes, sha256, files, game_title. Each is looked at over HTTP
                Range like an index item (--no-remote-peek, or "requires_auth": true, trusts the fields
                instead); "game_title" names a game the base catalog has no name for.
--output        dlc.json to write.

1.2 - remote archives quickly (hundreds of .zip bundles on archive.org and the like):
  - dlc_inspect_cache.json (next to --output; --cache FILE, --no-cache): what each remote archive held, keyed
    by (archive_url, size_bytes, sha1). The next run reuses it with no request at all; --refresh-cache looks at
    everything again. It's saved every 25 archives and when the run ends or is stopped (Ctrl+C), so nothing
    looked at is lost, and .gitignore gets a line for it.
  - one kept-alive connection per server (a new one only when the server closed it), redirects followed once,
    256 KiB blocks, and neighbouring blocks asked for in one request; --jobs N archives at once (default 4).
    Links behind a proxy (HTTPS_PROXY ...) go through urllib as before.
  - --max-inspect-members N (default 8): in a remote archive with more packages than that, the headers of N
    are read; once they're one game's add-ons, the others (named like packages) are listed with their
    sibling's header instead of a request each - every package in the zip's file list is still counted and
    listed in "files". SVOD headers and files with other names are always read. --inspect-all-members reads
    every header (a cache entry made with the cap isn't used then).
  - a progress line every 25 remote archives: [100/882] inspected - cached: 75, probed: 25.
  - --no-inspect: no request at all - every entry / index item is built from its own fields (title_id, name or
    title, archive_url, size_bytes, sha256, requires_auth), like --no-remote-peek; local files are still read.
  - title ID remap for add-ons whose title ID comes from their entry or path, not a header: 0001F821 ->
    FFFE07DF (both name "Optional Media Update"), more with --remap OLD=NEW. A header's title ID is never
    changed: the console refuses an add-on whose header names another game than the one it's listed under.

What makes a package an add-on: an Xbox 360 STFS package ("LIVE" or "PIRS"
at offset 0; "CON " too with --allow-con) whose content type is 00000002
(Marketplace content). With --include-tu a title update (000B0000) kept in
Content is listed too (tagged "kind": "title_update"); --allow-type adds
themes (00030000), gamer pictures (00020000) or avatar items (00009000).
Inside a .zip / .7z the packages are found by their header bytes; a .rar is
read with 7-Zip if it's installed (7z / 7za / 7zz), otherwise - like a 7z
the reader can't open - its title ID comes from the folder or file name
(".../41560855/My Pack.rar", "41560855 My Pack.rar").

Only items whose title ID is in the base catalog are written (the others are
listed as warnings; --keep-unmatched keeps them, named from the package).
An archive must hold one game's packages; readme / .nfo / pictures next to
them are fine, anything else stops that archive (the console would refuse
it the same way).

Links: a folder item's archive_url is --base-url + its path in the folder
(--flat: the file name only, for GitHub Releases), or the path alone, which
the console resolves next to dlc.json. Sizes and SHA-256 are read from local
files; for URL-only items they come from the index, or --compute-sha256
downloads them once.

If version.txt sits next to the output (or --version-file names one), its
dlc_sha256 / dlc_titles / dlc_items lines are updated and every other line
is kept: the store then downloads dlc.json only when it changed. build.bat
rewrites version.txt, so run this after it (build_dlc.bat does).
"""

import argparse
import bz2
import collections
import concurrent.futures
import datetime
import hashlib
import http.client
import io
import json
import lzma
import os
import re
import shutil
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

VERSION = "1.2"
SCHEMA = "artemis.dlc/1"
CONTENT_ROOT = "Hdd1:\\Content\\0000000000000000"
USER_AGENT = "Artemis360-DLC-Builder/%s" % VERSION

STFS_HEAD = 0x1712            # through the title name (0x1691 + 0x80) and the transfer flags
STFS_MIN = 0x364              # through the title ID
MAGICS = (b"LIVE", b"PIRS", b"CON ")

CT_DLC = 0x00000002
CT_TU = 0x000B0000
ADDON_KINDS = {0x00000002: "dlc", 0x000B0000: "title_update", 0x00030000: "theme",
               0x00020000: "gamer_picture", 0x00009000: "avatar_item"}
CT_NAMES = {
    0x00000001: "saved game", 0x00000002: "Marketplace content (DLC)", 0x00000003: "publisher",
    0x00001000: "Xbox 360 title", 0x00002000: "IPTV pause buffer", 0x00004000: "installed game",
    0x00005000: "original Xbox game", 0x00007000: "Games on Demand", 0x00009000: "avatar item",
    0x00010000: "profile", 0x00020000: "gamer picture", 0x00030000: "theme", 0x00040000: "cache file",
    0x00050000: "storage download", 0x00060000: "Xbox saved game", 0x00070000: "Xbox download",
    0x00080000: "game demo", 0x00090000: "video", 0x000A0000: "game title", 0x000B0000: "title update",
    0x000C0000: "game trailer", 0x000D0000: "Arcade title", 0x000E0000: "XNA", 0x000F0000: "license store",
    0x00100000: "movie", 0x00200000: "TV", 0x00300000: "music video", 0x00400000: "game video",
    0x00500000: "podcast video", 0x00600000: "viral video", 0x02000000: "community game",
}

SIG_ZIP = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
SIG_7Z = b"7z\xbc\xaf\x27\x1c"
SIG_RAR = b"Rar!\x1a\x07"
JUNK_EXT = (".txt", ".nfo", ".url", ".md", ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".sfv", ".diz",
            ".htm", ".html", ".pdf", ".rtf", ".sha256", ".md5", ".sha1")
JUNK_NAMES = ("thumbs.db", "desktop.ini", ".ds_store")
SIDE_EXT = (".sha256", ".json")       # <file>.sha256 / <file>.json next to a folder item
FATX_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !#$%&'()-.@[]^_`{}~")
HEX8 = re.compile(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{8})(?![0-9A-Fa-f])")
DATA_PART = re.compile(r"^Data\d{4}$", re.I)
DEFAULT_MAX_MEMBERS = 8      # 1.2: package headers read per remote archive (the rest take a sibling's)
PROGRESS_EVERY = 25          # 1.2: a progress line every this many remote archives
SYSTEM_TID_REMAP = {         # 1.2: title IDs from an entry or a path (never from a header) moved to another
    "0001F821": "FFFE07DF",  # Optional Media Update: listed under both; FFFE07DF is the one in games_index.json
}
REMOTE_7Z_BUDGET = 64 << 20   # unpacked bytes a remote solid 7z may be decoded for its headers


class BuildError(Exception):
    pass


class Log(object):
    def __init__(self, verbose=False):
        self.verbose = verbose
        self.warnings = []

    def warn(self, msg):
        self.warnings.append(msg)
        print("warning: " + msg, file=sys.stderr)

    def info(self, msg):
        if self.verbose:
            print("  " + msg)


LOG = Log()


# --------------------------------------------------------------------------- STFS
def _be32(b, off):
    return struct.unpack_from(">I", b, off)[0]


def _utf16be(b, off, size):
    raw = bytes(b[off:off + size])
    out = []
    for i in range(0, len(raw) - 1, 2):
        c = (raw[i] << 8) | raw[i + 1]
        if c == 0:
            break
        out.append(chr(c) if c >= 32 else " ")
    return "".join(out).strip()


class Stfs(object):
    """The fields of an Xbox 360 package header (big-endian) that matter here."""

    def __init__(self, head):
        self.magic = head[:4].decode("ascii").strip()
        self.content_id = bytes(head[0x32C:0x340]).hex().upper()
        self.content_type = _be32(head, 0x344)
        self.media_id = _be32(head, 0x354)
        self.version = _be32(head, 0x358)
        self.base_version = _be32(head, 0x35C)
        self.title_id = _be32(head, 0x360)
        self.data_files = _be32(head, 0x39D) if len(head) >= 0x3A1 else 0
        self.descriptor = _be32(head, 0x3A9) if len(head) >= 0x3AD else 0      # 0 STFS, 1 SVOD
        self.display_name = _utf16be(head, 0x411, 0x80) if len(head) >= 0x491 else ""
        self.title_name = _utf16be(head, 0x1691, 0x80) if len(head) >= 0x1711 else ""

    @classmethod
    def from_fields(cls, fields):
        """1.2: from the inspection cache"""
        s = cls.__new__(cls)
        for f in ("magic", "content_id", "display_name", "title_name"):
            setattr(s, f, str(fields[f]))
        for f in ("content_type", "media_id", "version", "base_version", "title_id", "data_files", "descriptor"):
            setattr(s, f, int(fields[f]))
        return s

    @property
    def tid(self):
        return "%08X" % self.title_id

    @property
    def svod(self):
        return self.descriptor == 1


def parse_stfs(head):
    if not head or len(head) < STFS_MIN or bytes(head[:4]) not in MAGICS:
        return None
    s = Stfs(head)
    if s.title_id in (0, 0xFFFFFFFF):
        return None
    return s


def ct_text(ct):
    return "%08X (%s)" % (ct, CT_NAMES.get(ct, "unknown type"))


# --------------------------------------------------------------------------- names
def is_junk(path):
    parts = path.replace("\\", "/").split("/")
    if any(p.lower() == "__macosx" for p in parts):
        return True
    last = parts[-1].lower()
    return last in JUNK_NAMES or last.endswith(JUNK_EXT)


def data_part_of(path):
    """'.../X.data/Data0003' -> 'X'; else None"""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) >= 2 and DATA_PART.match(parts[-1]) and parts[-2].lower().endswith(".data") and len(parts[-2]) > 5:
        return parts[-2][:-5]
    return None


def fatx_ok(name):
    return 0 < len(name) <= 42 and name not in (".", "..") and not name.endswith((" ", ".")) and all(c in FATX_OK for c in name)


def slugify(text, limit=40):
    t = text.lower()
    t = t.replace("\u00e9", "e").replace("\u00e8", "e").replace("\u00e0", "a").replace("\u00f6", "o").replace("\u00fc", "u")
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return (t[:limit].rstrip("-")) or "addon"


def name_from_file(fname):
    stem = os.path.splitext(os.path.basename(fname))[0]
    stem = HEX8.sub("", stem, count=1) if HEX8.match(stem) else stem
    stem = re.sub(r"[_]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" -.")
    return stem or os.path.basename(fname)


def tid_from_path(relpath):
    """the first 8-hex token of a path: folders first, then the file name"""
    parts = relpath.replace("\\", "/").split("/")
    for p in parts[:-1] + [os.path.splitext(parts[-1])[0]]:
        m = HEX8.search(p)
        if m and m.group(1).upper() not in ("00000000", "FFFFFFFF") and not re.fullmatch(r"0{16}", p):
            return m.group(1).upper()
    return None


# --------------------------------------------------------------------------- base catalog
_TU_SUFFIX = re.compile(r"\s*(?:\u00b7|-|\u2013|:)?\s*(?:Title Update|TU)\s*#?\s*\d+\s*$", re.I)


def load_base_catalog(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            cat = json.load(f)
    except (OSError, ValueError) as e:
        raise BuildError("can't read the base catalog %s: %s" % (path, e))
    schema = str(cat.get("schema") or cat.get("format") or "")
    if not schema.startswith("artemis.catalog/"):
        raise BuildError("%s isn't an artemis.catalog/1 catalog (schema %r)" % (path, schema))
    names, rank = {}, {}

    def put(tid, name, r):
        if not isinstance(tid, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", tid.strip()):
            return
        tid = tid.strip().upper()
        if tid in ("00000000", "FFFFFFFF"):
            return
        if tid not in names:
            names[tid], rank[tid] = None, 99
        if name and r < rank[tid]:
            names[tid], rank[tid] = name.strip(), r

    for it in cat.get("items") or []:
        if not isinstance(it, dict):
            continue
        kind = it.get("kind")
        title = it.get("title") if isinstance(it.get("title"), str) else ""
        gt = it.get("game_title") if isinstance(it.get("game_title"), str) else ""
        tid = it.get("title_id")
        if gt:
            put(tid, gt, 0)
        elif kind == "game":
            put(tid, title, 1)
        elif kind == "title_update" and _TU_SUFFIX.search(title or ""):
            put(tid, _TU_SUFFIX.sub("", title), 2)
        else:
            put(tid, None, 99)
        put(it.get("needs_title_id"), None, 99)
        for rq in it.get("requires") or []:
            if isinstance(rq, dict):
                put(rq.get("title_id"), None, 99)
    if not names:
        raise BuildError("the base catalog %s has no title IDs" % path)
    return names


# --------------------------------------------------------------------------- HTTP
# 1.2: one kept-alive connection per host and thread (a new one only when the server closed the old one), so a
# remote archive costs a few requests on one connection instead of a new TLS handshake for every block.
class _Pool(threading.local):
    def __init__(self):
        self.conns = {}


_POOL = _Pool()
NET = {"requests": 0, "connections": 0}
_NET_LOCK = threading.Lock()
_NET_ERRORS = (http.client.HTTPException, OSError)       # OSError covers resets, timeouts and TLS errors


def _count(key, n=1):
    with _NET_LOCK:
        NET[key] += n


def _proxied(url):
    """a proxy is set for this link (HTTPS_PROXY ...): such links go through urllib, which knows proxies"""
    try:
        s = urllib.parse.urlsplit(url)
        return bool(urllib.request.getproxies().get(s.scheme.lower())) and not urllib.request.proxy_bypass(s.hostname or "")
    except Exception:
        return False


def _conn_key(url):
    s = urllib.parse.urlsplit(url)
    scheme = s.scheme.lower()
    if scheme not in ("http", "https") or not s.hostname:
        raise BuildError("%s: not an http(s) link" % url)
    return scheme, s.hostname, s.port or (443 if scheme == "https" else 80)


def _conn(key, timeout):
    c = _POOL.conns.get(key)
    if c is None:
        scheme, host, port = key
        if scheme == "https":
            c = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
        else:
            c = http.client.HTTPConnection(host, port, timeout=timeout)
        _POOL.conns[key] = c
        _count("connections")
    return c


def _drop(key):
    c = _POOL.conns.pop(key, None)
    if c is not None:
        try:
            c.close()
        except Exception:
            pass


class _Reply(object):
    """an answer on a kept-alive connection: read its body (or discard it) before the next request"""

    def __init__(self, key, resp, url):
        self.key, self.resp, self.url, self.status = key, resp, url, resp.status

    def header(self, name):
        return self.resp.getheader(name) or ""

    def body(self, limit=None):
        try:
            if limit is None:
                return self.resp.read()
            data = self.resp.read(limit)
            if not self.resp.isclosed():
                _drop(self.key)                  # body left unread: that connection can't carry another request
            return data
        except _NET_ERRORS as e:
            _drop(self.key)
            raise BuildError("%s: %s" % (self.url, e))

    def close(self):
        _drop(self.key)                          # a body we won't read: the connection goes with it

    def discard(self):
        n = self.resp.getheader("Content-Length") or ""
        if n.isdigit() and int(n) <= (64 << 10):
            try:
                self.resp.read()                 # a small error page: read it, the connection stays usable
                return
            except _NET_ERRORS:
                pass
        _drop(self.key)


class _UrllibReply(object):
    """the same answer through urllib (links behind a proxy): no connection reuse"""

    def __init__(self, url, rng, timeout):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        if rng:
            req.add_header("Range", "bytes=%d-%d" % rng)
        self.r, self.url = None, url
        try:
            self.r = urllib.request.urlopen(req, timeout=timeout)
            self.status, self.url = self.r.status, self.r.geturl()
        except urllib.error.HTTPError as e:
            self.status = e.code
            e.close()
        except (urllib.error.URLError, OSError) as e:
            raise BuildError("%s: %s" % (url, getattr(e, "reason", e)))
        _count("requests")
        _count("connections")

    def header(self, name):
        return (self.r.headers.get(name) if self.r else "") or ""

    def body(self, limit=None):
        if self.r is None:
            return b""
        try:
            return self.r.read() if limit is None else self.r.read(limit)
        except OSError as e:
            raise BuildError("%s: %s" % (self.url, e))
        finally:
            self.r.close()

    def discard(self):
        if self.r is not None:
            self.r.close()

    close = discard


def http_open(url, rng=None, timeout=30):
    """GET (with a Range) on the thread's kept-alive connection to that host; redirects are followed; a connection
    the server closed in between is opened again and the request sent once more"""
    if _proxied(url):
        return _UrllibReply(url, rng, timeout)
    for _ in range(10):
        key = _conn_key(url)
        s = urllib.parse.urlsplit(url)
        path = (s.path or "/") + ("?" + s.query if s.query else "")
        hdr = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
        if rng:
            hdr["Range"] = "bytes=%d-%d" % rng
        while True:
            reused = key in _POOL.conns
            c = _conn(key, timeout)
            try:
                c.request("GET", path, headers=hdr)
                resp = c.getresponse()
                break
            except _NET_ERRORS as e:
                _drop(key)
                if not reused:                   # a new connection that fails (refused, timeout, TLS): a real failure
                    raise BuildError("%s: %s" % (url, e))
                # a kept-alive connection the server closed in between (RemoteDisconnected, reset): once more, new
        _count("requests")
        loc = resp.getheader("Location")
        if resp.status in (301, 302, 303, 307, 308) and loc:
            _Reply(key, resp, url).discard()
            url = urllib.parse.urljoin(url, loc)
            continue
        return _Reply(key, resp, url)
    raise BuildError("%s: too many redirects" % url)


class HttpRangeFile(io.RawIOBase):
    """A read-only, seekable view of an http(s) file through Range requests, so zipfile and the 7z reader read
    only the parts they need. 1.2: requests share a kept-alive connection (http_open), blocks are 256 KiB, the
    first block comes with the size probe, and a read that needs several missing blocks asks for all of them in
    one request (zipfile's central directory, neighbouring members)."""

    BLOCK = 256 << 10
    SPAN = 8 << 20               # most bytes in one request
    KEEP = 96                    # blocks kept in memory (24 MiB)

    def __init__(self, url, timeout=30):
        super().__init__()
        self.url = self.final = url
        self.timeout, self.pos, self.fetched, self.requests = timeout, 0, 0, 0
        self.cache = collections.OrderedDict()
        self.whole = None
        self.size = self._probe()

    def _get(self, url, rng):
        self.requests += 1
        return http_open(url, rng, self.timeout)

    def _probe(self):
        r = self._get(self.url, (0, self.BLOCK - 1))
        self.final = r.url                       # after redirects (a storage node): the next requests go there
        if r.status == 206:
            m = re.match(r"bytes\s+(\d+)-(\d+)/(\d+)", r.header("Content-Range"))
            if not m or int(m.group(1)) != 0:
                r.discard()
                raise BuildError("%s: a Range answer without a usable Content-Range" % self.url)
            total = int(m.group(3))
            data = r.body()
            self.fetched += len(data)
            if len(data) == min(self.BLOCK, total):
                self._put(0, data)
            return total
        if r.status == 200:
            n = int(r.header("Content-Length") or 0)
            if n and n <= (64 << 20):            # no Range support: a small file is read whole
                self.whole = r.body()
                self.fetched += len(self.whole)
                return len(self.whole)
            r.close()                            # don't download a big file whole
            raise BuildError("%s: the server doesn't answer Range requests (the console needs them too)" % self.url)
        r.discard()
        raise BuildError("%s: HTTP %d" % (self.url, r.status))

    def _put(self, i, data):
        self.cache[i] = data
        self.cache.move_to_end(i)
        while len(self.cache) > self.KEEP:
            self.cache.popitem(last=False)

    def _blen(self, i):
        return max(0, min(self.BLOCK, self.size - i * self.BLOCK))

    def _fetch(self, i, j):
        """blocks i..j in one request"""
        start, end = i * self.BLOCK, min(self.size, (j + 1) * self.BLOCK) - 1
        url = self.final
        for attempt in (0, 1):
            r = self._get(url, (start, end))
            if r.status == 206:
                data = r.body()
                break
            if r.status == 200:                  # Range ignored this time: take the bytes, drop the rest
                data = r.body(end + 1)[start:end + 1]
                break
            r.discard()
            if attempt == 0 and url != self.url:
                url = self.url                   # the redirect target stopped answering: start from the link again
                continue
            raise BuildError("%s: HTTP %d" % (self.url, r.status))
        self.final = r.url
        self.fetched += len(data)
        for k in range(i, j + 1):
            o = (k - i) * self.BLOCK
            piece = data[o:o + self.BLOCK]
            if piece and len(piece) == self._blen(k):    # a short answer: only whole blocks are kept
                self._put(k, piece)

    def _block(self, i):
        if self.whole is not None:
            return self.whole[i * self.BLOCK:(i + 1) * self.BLOCK]
        if i not in self.cache:
            self._fetch(i, i)
            if i not in self.cache:
                raise BuildError("%s: the server sent less than asked for" % self.url)
        self.cache.move_to_end(i)
        return self.cache[i]

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def readinto(self, b):
        want = min(len(b), max(0, self.size - self.pos))
        if want and self.whole is None:          # missing neighbouring blocks: one request for the run
            first, last = self.pos // self.BLOCK, (self.pos + want - 1) // self.BLOCK
            k, per = first, max(1, self.SPAN // self.BLOCK)
            while k <= last:
                if k in self.cache:
                    k += 1
                    continue
                j = k
                while j < last and (j + 1) not in self.cache and j + 1 - k < per:
                    j += 1
                self._fetch(k, j)
                k = j + 1
        got = 0
        while got < want:
            i, o = divmod(self.pos, self.BLOCK)
            blk = self._block(i)
            n = min(want - got, len(blk) - o)
            if n <= 0:
                break
            b[got:got + n] = blk[o:o + n]
            got += n
            self.pos += n
        return got


def http_sha256(url, timeout=60):
    h, n = hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                h.update(b)
                n += len(b)
    except (urllib.error.URLError, OSError) as e:
        raise BuildError("%s: %s" % (url, getattr(e, "reason", e)))
    return h.hexdigest(), n


def read_text_source(src):
    if re.match(r"https?://", src, re.I):
        req = urllib.request.Request(src, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8-sig")
        except (urllib.error.URLError, OSError) as e:
            raise BuildError("can't fetch the index %s: %s" % (src, getattr(e, "reason", e)))
    with open(src, encoding="utf-8-sig") as f:
        return f.read()


# --------------------------------------------------------------------------- 7z (headers + the first bytes of each file)
class SevenZipPeek(object):
    """Enough of 7-Zip's format (7zFormat.txt) to list an archive and read the
    first bytes of its files: Copy, LZMA, LZMA2, Deflate, BZip2 with BCJ / PPC /
    Delta - the same coders the console unpacks. Works on any seekable file."""

    def __init__(self, f):
        self.f = f
        f.seek(0)
        sh = f.read(32)
        if len(sh) < 32 or sh[:6] != SIG_7Z:
            raise BuildError("not a 7z archive")
        if zlib.crc32(sh[12:32]) != struct.unpack_from("<I", sh, 8)[0]:
            raise BuildError("the 7z start header is damaged")
        off, size, crc = struct.unpack_from("<QQI", sh, 12)
        self.entries, self.folders, self.method, self.st = [], [], "", None
        if size == 0:
            return
        f.seek(32 + off)
        hdr = f.read(size)
        if len(hdr) != size or zlib.crc32(hdr) != crc:
            raise BuildError("the 7z file list is missing or damaged (was it fully uploaded?)")
        for _ in range(4):
            if hdr[:1] != b"\x17":
                break
            pos = [1]
            st = self._streams(hdr, pos)
            hdr = b"".join(self._folder_data(st, 0))
        self._header(hdr)

    @staticmethod
    def _num(b, pos):
        first = b[pos[0]]
        pos[0] += 1
        mask, v = 0x80, 0
        for i in range(8):
            if not first & mask:
                return v | ((first & (mask - 1)) << (8 * i))
            v |= b[pos[0]] << (8 * i)
            pos[0] += 1
            mask >>= 1
        return v

    @staticmethod
    def _bits(b, pos, n):
        out, byte, mask = [], 0, 0
        for _ in range(n):
            if not mask:
                byte, mask = b[pos[0]], 0x80
                pos[0] += 1
            out.append(bool(byte & mask))
            mask >>= 1
        return out

    def _defined(self, b, pos, n):
        allv = b[pos[0]]
        pos[0] += 1
        return [True] * n if allv else self._bits(b, pos, n)

    def _digests(self, b, pos, n):
        out = []
        for x in self._defined(b, pos, n):
            if x:
                out.append(struct.unpack_from("<I", b, pos[0])[0])
                pos[0] += 4
            else:
                out.append(None)
        return out

    def _streams(self, b, pos):
        st = {"pack_pos": 0, "pack_sizes": [], "folders": [], "subs": None}
        while True:
            t = self._num(b, pos)
            if t == 0:
                break
            if t == 0x06:
                st["pack_pos"] = self._num(b, pos)
                n = self._num(b, pos)
                while True:
                    k = self._num(b, pos)
                    if k == 0:
                        break
                    if k == 0x09:
                        st["pack_sizes"] = [self._num(b, pos) for _ in range(n)]
                    elif k == 0x0A:
                        self._digests(b, pos, n)
                    else:
                        pos[0] += self._num(b, pos)
            elif t == 0x07:
                if self._num(b, pos) != 0x0B:
                    raise BuildError("the 7z file list is damaged")
                nf = self._num(b, pos)
                if b[pos[0]] != 0:
                    raise BuildError("the 7z file list is damaged")
                pos[0] += 1
                for _ in range(nf):
                    st["folders"].append(self._folder(b, pos))
                if self._num(b, pos) != 0x0C:
                    raise BuildError("the 7z file list is damaged")
                for fo in st["folders"]:
                    fo["sizes"] = [self._num(b, pos) for _ in range(fo["nout"])]
                while True:
                    k = self._num(b, pos)
                    if k == 0:
                        break
                    if k == 0x0A:
                        for fo, c in zip(st["folders"], self._digests(b, pos, nf)):
                            fo["crc"] = c
                    else:
                        pos[0] += self._num(b, pos)
            elif t == 0x08:
                st["subs"] = self._substreams(b, pos, st["folders"])
            else:
                raise BuildError("the 7z file list is damaged")
        if st["subs"] is None:
            st["subs"] = [[(fo["sizes"][fo["main"]], fo.get("crc"))] for fo in st["folders"]]
        return st

    def _folder(self, b, pos):
        coders = []
        for _ in range(self._num(b, pos)):
            flag = b[pos[0]]
            pos[0] += 1
            idn = flag & 0x0F
            cid = int.from_bytes(b[pos[0]:pos[0] + idn], "big")
            pos[0] += idn
            nin = nout = 1
            if flag & 0x10:
                nin, nout = self._num(b, pos), self._num(b, pos)
            props = b""
            if flag & 0x20:
                n = self._num(b, pos)
                props = bytes(b[pos[0]:pos[0] + n])
                pos[0] += n
            coders.append({"id": cid, "nin": nin, "nout": nout, "props": props})
        nin = sum(c["nin"] for c in coders)
        nout = sum(c["nout"] for c in coders)
        binds = [(self._num(b, pos), self._num(b, pos)) for _ in range(nout - 1)]
        npacked = nin - len(binds)
        if npacked > 1:
            packed = [self._num(b, pos) for _ in range(npacked)]
        else:
            packed = [i for i in range(nin) if i not in [x[0] for x in binds]]
        main = [i for i in range(nout) if i not in [x[1] for x in binds]][0]
        return {"coders": coders, "binds": binds, "packed": packed, "main": main, "nin": nin, "nout": nout, "crc": None}

    def _substreams(self, b, pos, folders):
        counts = [1] * len(folders)
        t = self._num(b, pos)
        if t == 0x0D:
            counts = [self._num(b, pos) for _ in folders]
            t = self._num(b, pos)
        sizes = []
        for fo, n in zip(folders, counts):
            if not n:
                sizes.append([])
                continue
            total, got = fo["sizes"][fo["main"]], []
            if t == 0x09:
                got = [self._num(b, pos) for _ in range(n - 1)]
            got.append(total - sum(got))
            sizes.append(got)
        if t == 0x09:
            t = self._num(b, pos)
        need = sum(n for fo, n in zip(folders, counts) if not (n == 1 and fo.get("crc") is not None))
        crcs = []
        while t != 0:
            if t == 0x0A:
                crcs = self._digests(b, pos, need)
            else:
                pos[0] += self._num(b, pos)
            t = self._num(b, pos)
        out, k = [], 0
        for fo, n, sz in zip(folders, counts, sizes):
            if n == 1 and fo.get("crc") is not None:
                out.append([(sz[0], fo["crc"])])
            else:
                out.append([(sz[i], crcs[k + i] if crcs else None) for i in range(n)])
                k += n
        return out

    def _header(self, b):
        if b[:1] != b"\x01":
            raise BuildError("the 7z file list is damaged")
        pos = [1]
        st = {"pack_pos": 0, "pack_sizes": [], "folders": [], "subs": []}
        names, empty, efile, nfiles = [], [], [], 0
        while True:
            t = self._num(b, pos)
            if t == 0:
                break
            if t == 0x02:
                while self._num(b, pos):
                    pos[0] += self._num(b, pos)
            elif t == 0x03:
                self._streams(b, pos)
            elif t == 0x04:
                st = self._streams(b, pos)
            elif t == 0x05:
                nfiles = self._num(b, pos)
                empty = [False] * nfiles
                while True:
                    k = self._num(b, pos)
                    if k == 0:
                        break
                    size = self._num(b, pos)
                    end = pos[0] + size
                    if k == 0x0E:
                        empty = self._bits(b, pos, nfiles)
                    elif k == 0x0F:
                        efile = self._bits(b, pos, sum(empty))
                    elif k == 0x11:
                        names = bytes(b[pos[0] + 1:end]).decode("utf-16-le").split("\x00")[:nfiles]
                    pos[0] = end
            else:
                raise BuildError("the 7z file list is damaged")
        self.st, self.folders = st, st["folders"]
        subs = [(fi, x) for fi, lst in enumerate(st["subs"]) for x in lst]
        k = e = 0
        for i in range(nfiles):
            name = (names[i] if i < len(names) else "_").replace("\\", "/").strip("/") or "_"
            if empty[i]:
                is_dir = not (efile[e] if e < len(efile) else False)
                e += 1
                self.entries.append({"name": name, "size": 0, "dir": is_dir, "folder": None})
                continue
            fi, (size, _crc) = subs[k]
            k += 1
            self.entries.append({"name": name, "size": size, "dir": False, "folder": fi})
        if self.folders:
            self.method = " ".join(self._coder_name(c["id"]) for c in self.folders[0]["coders"])

    @staticmethod
    def _coder_name(cid):
        return {0x00: "Copy", 0x21: "LZMA2", 0x030101: "LZMA", 0x03030103: "BCJ", 0x04: "BCJ", 0x03030205: "PPC",
                0x05: "PPC", 0x03: "Delta", 0x040108: "Deflate", 0x040109: "Deflate64", 0x040202: "BZip2",
                0x0303011B: "BCJ2", 0x06F10701: "AES", 0x030401: "PPMd"}.get(cid, "%X" % cid)

    def _decoder(self, fo):
        cs = fo["coders"]
        if any(c["nin"] != 1 or c["nout"] != 1 for c in cs):
            raise BuildError("this 7z uses %s, which the console can't unpack; re-pack it with LZMA2" % self.method)
        order, cur = [], fo["packed"][0]
        for _ in cs:
            order.append(cur)
            nxt = [bi for bi, bo in fo["binds"] if bo == cur]
            if not nxt:
                break
            cur = nxt[0]
        chain = [cs[i] for i in order]
        ids = [c["id"] for c in chain]
        if all(i in (0x21, 0x030101, 0x03030103, 0x04, 0x03030205, 0x05, 0x03, 0x00) for i in ids):
            filters = []
            for c in reversed(chain):
                i, p = c["id"], c["props"]
                if i == 0x21:
                    filters.append({"id": lzma.FILTER_LZMA2, "dict_size": min((2 | (p[0] & 1)) << (p[0] // 2 + 11), 1 << 30)})
                elif i == 0x030101:
                    d = p[0]
                    filters.append({"id": lzma.FILTER_LZMA1, "lc": d % 9, "lp": (d // 9) % 5, "pb": d // 45,
                                    "dict_size": struct.unpack_from("<I", p, 1)[0]})
                elif i in (0x03030103, 0x04):
                    filters.append({"id": lzma.FILTER_X86})
                elif i in (0x03030205, 0x05):
                    filters.append({"id": lzma.FILTER_POWERPC})
                elif i == 0x03:
                    filters.append({"id": lzma.FILTER_DELTA, "dist": p[0] + 1})
            if not filters:
                return lambda data, final: data
            if filters[-1]["id"] not in (lzma.FILTER_LZMA1, lzma.FILTER_LZMA2):
                raise BuildError("unsupported 7z coder chain (%s)" % self.method)
            d = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
            return lambda data, final: d.decompress(data)
        if ids == [0x040108]:
            z = zlib.decompressobj(-15)
            return lambda data, final: z.decompress(data) + (z.flush() if final else b"")
        if ids == [0x040202]:
            bzd = bz2.BZ2Decompressor()
            return lambda data, final: bzd.decompress(data) if data else b""
        raise BuildError("this 7z uses %s, which the console can't unpack; re-pack it with LZMA2" % self.method)

    def _folder_data(self, st, fi):
        fo = st["folders"][fi]
        pack_index = sum(f2["nin"] - len(f2["binds"]) for f2 in st["folders"][:fi])
        off = 32 + st["pack_pos"] + sum(st["pack_sizes"][:pack_index])
        left = st["pack_sizes"][pack_index]
        want = fo["sizes"][fo["main"]]
        dec = self._decoder(fo)
        out = 0
        while out < want:
            self.f.seek(off)
            chunk = self.f.read(min(left, 1 << 20)) if left else b""
            off += len(chunk)
            left -= len(chunk)
            data = dec(chunk, left == 0)
            if not chunk and not data:
                raise BuildError("the 7z data is cut short or damaged")
            if out + len(data) > want:
                data = data[:want - out]
            out += len(data)
            if data:
                yield data

    def heads(self, wanted, nbytes, budget=None):
        """{entry name: its first nbytes} for the names in wanted; a solid block
        is decoded only as far as its last wanted file starts (budget: most
        unpacked bytes to decode in all, None = no limit)"""
        out, used = {}, 0
        for fi in range(len(self.folders)):
            members = [e for e in self.entries if e["folder"] == fi]
            want_here = [e for e in members if e["name"] in wanted]
            if not want_here:
                continue
            last = members.index(want_here[-1])
            gen = self._folder_data(self.st, fi)
            buf = b""
            for e in members[:last + 1]:
                take_head = e["name"] in wanted
                left, head = e["size"], b""
                while left:
                    if not buf:
                        if budget is not None and used >= budget:
                            return out
                        buf = next(gen, b"")
                        used += len(buf)
                        if not buf:
                            raise BuildError("the 7z data is cut short or damaged")
                    piece = buf[:left]
                    buf = buf[len(piece):]
                    left -= len(piece)
                    if take_head and len(head) < nbytes:
                        head += piece[:nbytes - len(head)]
                    if take_head and len(head) >= nbytes and e is want_here[-1]:
                        left = 0          # nothing after this one is needed
                if take_head:
                    out[e["name"]] = head
            gen.close()
        return out


# --------------------------------------------------------------------------- 7-Zip on the PC (for .rar)
def seven_zip_exe():
    for n in ("7z", "7za", "7zz", r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        p = shutil.which(n) or (n if os.path.isfile(n) else None)
        if p:
            return p
    return None


def rar_listing(path, exe):
    """[(name, size)] of the files in an archive, via 7-Zip"""
    try:
        out = subprocess.run([exe, "l", "-slt", "-ba", path], capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return None
    files, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur.get("Path") and cur.get("Folder", "-") != "+" and "D" not in cur.get("Attributes", ""):
                files.append((cur["Path"].replace("\\", "/"), int(cur.get("Size") or 0)))
            cur = {}
        elif " = " in line:
            k, v = line.split(" = ", 1)
            cur[k.strip()] = v.strip()
    return files


def rar_head(path, exe, member, nbytes):
    try:
        p = subprocess.Popen([exe, "e", "-so", "-bd", path, member], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        data = p.stdout.read(nbytes)
        p.kill()
        p.wait()
        return data
    except (OSError, subprocess.SubprocessError):
        return None


# --------------------------------------------------------------------------- inspecting one archive / file
class Package(object):
    def __init__(self, path, size, stfs, assumed=False):
        self.path, self.size, self.stfs = path, size, stfs
        self.assumed = assumed        # 1.2: header not read (--max-inspect-members): stfs is a sibling's

    @property
    def file(self):
        return self.path.replace("\\", "/").split("/")[-1]


class Inspection(object):
    def __init__(self, kind):
        self.kind = kind              # raw / zip / 7z / rar
        self.packages = []            # Package with a header
        self.parts = {}               # SVOD data parts: package file name -> count
        self.extras = 0
        self.unknown = []             # files that are neither packages nor readme litter
        self.inspected = True         # False: the headers couldn't be read (name-based item)
        self.reason = ""
        self.members = 0              # 1.2: files that could be packages (not readme litter, not SVOD data parts)
        self.probed = 0               # 1.2: headers read
        self.assumed = 0              # 1.2: packages listed with a sibling's header


def sniff(head):
    if head[:4] in MAGICS:
        return "raw"
    if head[:4] in SIG_ZIP:
        return "zip"
    if head[:6] == SIG_7Z:
        return "7z"
    if head[:6] == SIG_RAR:
        return "rar"
    return None


def _pkg_like(name):
    """named like a package: no extension (content IDs, TU_..., titles) or .pirs / .live / .con / .stfs"""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return "." not in base or base.lower().endswith((".pirs", ".live", ".con", ".stfs"))


def inspect_members(ins, members, read_head, cap=None):
    """members: [(name, size)]; read_head(names) -> {name: first bytes}. 1.2: with cap, an archive with more
    package-like files than cap has only cap of them read (plus every SVOD header and every file named some
    other way); when those are one game's packages, the rest are listed with the first non-SVOD one's header."""
    want = []
    for name, size in members:
        if is_junk(name):
            ins.extras += 1
            continue
        base = data_part_of(name)
        if base is not None:
            ins.parts[base] = ins.parts.get(base, 0) + 1
            continue
        want.append((name, size))
    ins.members = len(want)

    def read(batch):
        heads = read_head([n for n, _ in batch]) if batch else {}
        for name, size in batch:
            h = heads.get(name)
            if h is None:
                ins.inspected = False
                ins.reason = ins.reason or "not every file's header could be read"
                continue
            s = parse_stfs(h)
            if s:
                ins.packages.append(Package(name, size, s))
            else:
                ins.unknown.append(name)
        ins.probed += len(batch)

    first, rest = want, []
    if cap and len(want) > cap:
        svod_heads = set(ins.parts)

        def must(n):
            return not _pkg_like(n) or n.replace("\\", "/").rsplit("/", 1)[-1] in svod_heads
        musts = [m for m in want if must(m[0])]
        maybes = [m for m in want if not must(m[0])]
        if len(maybes) > cap:
            first, rest = musts + maybes[:cap], maybes[cap:]
    read(first)
    if not rest:
        return
    if not ins.inspected or ins.unknown or len({p.stfs.title_id for p in ins.packages}) > 1:
        return                                       # the archive is skipped or name-based anyway
    tpl = next((p for p in ins.packages if not p.stfs.svod), None)
    if tpl is None:
        read(rest)                                   # nothing safe to copy from: every header is read
        return
    for name, size in rest:
        ins.packages.append(Package(name, size, tpl.stfs, assumed=True))
    ins.assumed = len(rest)


def inspect_file(f, size, label, remote=False, exe=None, local_path=None, cap=None):
    """f: a seekable binary file. Returns an Inspection or raises BuildError. cap (1.2): see inspect_members -
    remote archives only, a local file is read whole."""
    cap = cap if remote else None
    f.seek(0)
    head = f.read(STFS_HEAD)
    kind = sniff(head)
    if kind is None:
        raise BuildError("not an Xbox package or an archive")
    ins = Inspection(kind)
    if kind == "raw":
        s = parse_stfs(head)
        if not s:
            raise BuildError("an STFS magic but not a usable package header")
        name = urllib.parse.unquote(label.replace("\\", "/").split("?")[0].rsplit("/", 1)[-1]) if remote else \
            os.path.basename(label.replace("\\", "/").split("?")[0])
        if not fatx_ok(name):          # 1.1: the store names a raw package by its content ID then (core install_raw)
            name = s.content_id
        ins.packages.append(Package(name, size, s))
        return ins
    if kind == "zip":
        try:
            zf = zipfile.ZipFile(f)
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise BuildError("damaged zip (%s)" % e)
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if any(i.flag_bits & 1 for i in infos):
            raise BuildError("the zip is password-protected (the console can't open it)")

        def zread(names):
            out = {}
            names = set(names)
            for i in sorted(infos, key=lambda z: z.header_offset):    # 1.2: in file order - neighbours share blocks
                if i.filename in names:
                    try:
                        with zf.open(i) as m:
                            out[i.filename] = m.read(STFS_HEAD)
                    except (zipfile.BadZipFile, NotImplementedError, zlib.error, OSError, EOFError) as e:
                        raise BuildError("%s in the zip can't be read (%s)" % (i.filename, e))
            return out
        inspect_members(ins, [(i.filename, i.file_size) for i in infos], zread, cap)
        return ins
    if kind == "7z":
        try:
            sz = SevenZipPeek(f)
        except (BuildError, lzma.LZMAError, zlib.error, EOFError, IndexError, struct.error, UnicodeDecodeError) as e:
            ins.inspected = False
            ins.reason = "the 7z can't be read here (%s)" % e
            return ins
        files = [e for e in sz.entries if not e["dir"]]

        def sread(names):
            try:
                return sz.heads(set(names), STFS_HEAD, REMOTE_7Z_BUDGET if remote else None)
            except (BuildError, lzma.LZMAError, zlib.error, EOFError, OSError) as e:
                raise BuildError("7z: %s" % e)
        inspect_members(ins, [(e["name"], e["size"]) for e in files], sread, cap)
        return ins
    # rar: 7-Zip on this PC, if there is one, for local files
    if exe and local_path:
        lst = rar_listing(local_path, exe)
        if lst is not None:
            inspect_members(ins, lst, lambda names: {n: rar_head(local_path, exe, n, STFS_HEAD) for n in names})
            return ins
    ins.inspected = False
    ins.reason = "a .rar needs 7-Zip on this PC to look inside" if not remote else "a remote .rar can't be looked inside"
    return ins


# --------------------------------------------------------------------------- 1.2: inspection cache
CACHE_NAME = "dlc_inspect_cache.json"
CACHE_SCHEMA = "artemis.dlc_inspect_cache/1"
CACHE_SAVE_EVERY = 25
STFS_FIELDS = ("magic", "content_id", "content_type", "media_id", "version", "base_version", "title_id",
               "data_files", "descriptor", "display_name", "title_name")


def ins_to_cache(ins, size):
    """an Inspection -> JSON (headers as their fields; a package that took a sibling's header points at it)"""
    pk, index_of = [], {}
    for p in ins.packages:
        if p.assumed:
            pk.append({"path": p.path, "size": p.size, "like": index_of[id(p.stfs)]})
        else:
            index_of.setdefault(id(p.stfs), len(pk))
            pk.append({"path": p.path, "size": p.size, "h": {f: getattr(p.stfs, f) for f in STFS_FIELDS}})
    return {"size": size, "kind": ins.kind, "inspected": ins.inspected, "reason": ins.reason, "extras": ins.extras,
            "parts": ins.parts, "unknown": ins.unknown, "packages": pk, "members": ins.members, "probed": ins.probed,
            "complete": not ins.assumed, "builder": VERSION, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def ins_from_cache(e):
    """JSON -> (Inspection, size); ValueError when the entry doesn't fit"""
    try:
        ins = Inspection(str(e["kind"]))
        ins.inspected, ins.reason, ins.extras = bool(e["inspected"]), str(e.get("reason") or ""), int(e.get("extras") or 0)
        ins.parts = {str(k): int(v) for k, v in (e.get("parts") or {}).items()}
        ins.unknown = [str(u) for u in e.get("unknown") or []]
        ins.members, ins.probed = int(e.get("members") or 0), int(e.get("probed") or 0)
        for p in e.get("packages") or []:
            if "like" in p:
                tpl = ins.packages[int(p["like"])]
                ins.packages.append(Package(str(p["path"]), int(p["size"]), tpl.stfs, assumed=True))
                ins.assumed += 1
            else:
                ins.packages.append(Package(str(p["path"]), int(p["size"]), Stfs.from_fields(p["h"])))
        return ins, int(e["size"])
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as x:
        raise ValueError("cache entry doesn't fit (%s)" % x)


def ensure_gitignore(folder, line):
    """line in <folder>/.gitignore (made if missing), keeping its BOM and line ends"""
    path = os.path.join(folder, ".gitignore")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    text = raw[len(bom):].decode("utf-8", "replace")
    if line in {ln.strip().lstrip("/") for ln in text.splitlines()}:
        return False
    nl = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith("\n"):
        text += nl
    text += (nl if text else "") + "# build_dlc_catalog.py's inspection cache (made again when missing)" + nl + line + nl
    try:
        with open(path + ".part", "wb") as f:
            f.write(bom + text.encode("utf-8"))
        os.replace(path + ".part", path)
    except OSError as e:
        LOG.warn("couldn't add %s to %s (%s)" % (line, path, e))
        return False
    return True


class InspectCache(object):
    """dlc_inspect_cache.json: what a remote archive held, keyed by (archive_url, size_bytes, sha1), so the next
    run needs no request for it. Saved every CACHE_SAVE_EVERY new entries and at the end (Ctrl+C included)."""

    def __init__(self, path, refresh=False):
        self.path, self.refresh = os.path.abspath(path), refresh
        self.entries, self.new, self.hits, self.misses, self.saved_once = {}, 0, 0, 0, False
        try:
            with open(self.path, encoding="utf-8-sig") as f:
                doc = json.load(f)
            if isinstance(doc, dict) and doc.get("schema") == CACHE_SCHEMA and isinstance(doc.get("entries"), dict):
                self.entries = doc["entries"]
            else:
                LOG.warn("%s isn't an inspection cache - it will be made again" % self.path)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            LOG.warn("%s can't be read (%s) - it will be made again" % (self.path, e))

    @staticmethod
    def key(url, size, sha1):
        try:
            size = int(size) if size else ""
        except (TypeError, ValueError):
            size = ""
        return "%s|%s|%s" % (url, size, (sha1 or "").strip().lower() if isinstance(sha1, str) else "")

    def get(self, key, need_complete=False):
        """-> (Inspection, size) or None"""
        if self.refresh:
            return None
        e = self.entries.get(key)
        if not isinstance(e, dict) or (need_complete and not e.get("complete")):
            return None
        try:
            got = ins_from_cache(e)
        except ValueError:
            return None
        self.hits += 1
        return got

    def put(self, key, ins, size):
        self.entries[key] = ins_to_cache(ins, size)
        self.new += 1
        self.misses += 1
        if self.new >= CACHE_SAVE_EVERY:
            self.save()

    def save(self):
        if not self.new:
            return
        doc = {"schema": CACHE_SCHEMA,
               "about": "What build_dlc_catalog.py found inside remote add-on archives, so build_dlc.bat doesn't ask "
                        "the servers again. Safe to delete; --refresh-cache looks at everything again.",
               "entries": self.entries}
        try:
            with open(self.path + ".part", "w", encoding="utf-8", newline="\n") as f:
                json.dump(doc, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            os.replace(self.path + ".part", self.path)
        except OSError as e:
            LOG.warn("the inspection cache %s couldn't be saved (%s)" % (self.path, e))
            return
        self.new = 0
        if not self.saved_once:
            self.saved_once = True
            ensure_gitignore(os.path.dirname(self.path), os.path.basename(self.path))


def remote_inspect(url, cap, timeout=30):
    """one remote archive over Range requests -> (Inspection, size, bytes fetched, requests); BuildError if it can't"""
    hf = HttpRangeFile(url, timeout)
    ins = inspect_file(io.BufferedReader(hf, buffer_size=STFS_HEAD), hf.size, url, remote=True, cap=cap)
    return ins, hf.size, hf.fetched, hf.requests


# --------------------------------------------------------------------------- items
def _elapsed(sec):
    sec = int(sec)
    return "%dm%02ds" % (sec // 60, sec % 60) if sec >= 60 else "%ds" % sec


class Builder(object):
    def __init__(self, args, names, cache=None):
        self.a, self.names, self.cache = args, names, cache
        self.remap = dict(SYSTEM_TID_REMAP)
        for r in getattr(args, "remap", None) or []:
            m = re.fullmatch(r"\s*([0-9A-Fa-f]{8})\s*[=:>-]+\s*([0-9A-Fa-f]{8})\s*", r)
            if not m:
                raise BuildError("--remap %s: give OLD=NEW, two 8-hex title IDs (e.g. 0001F821=FFFE07DF)" % r)
            self.remap[m.group(1).upper()] = m.group(2).upper()
        self.remapped = []
        self.allowed = {CT_DLC}
        if args.include_tu:
            self.allowed.add(CT_TU)
        for t in args.allow_type or []:
            v = int(t, 16)
            if v not in ADDON_KINDS:
                raise BuildError("--allow-type %s: only %s" % (t, ", ".join("%08X" % k for k in sorted(ADDON_KINDS))))
            self.allowed.add(v)
        self.titles = {}            # tid -> [item]
        self.ids = set()
        self.unmatched = {}
        self.skipped = 0
        self.exe = seven_zip_exe()

    # one archive / raw file -> one item (or a warning)
    def add(self, label, url, size, sha, ins, over):
        """over: fields from an index entry or a <file>.json sidecar"""
        over = over or {}
        pkgs = ins.packages
        if ins.unknown:
            LOG.warn("%s: skipped - %s isn't an Xbox package (the console would refuse the archive)" % (label, ins.unknown[0]))
            self.skipped += 1
            return
        for p in pkgs:
            if p.stfs.magic == "CON" and not self.a.allow_con:
                LOG.warn("%s: skipped - %s is a CON package (console-signed); --allow-con lists those" % (label, p.file))
                self.skipped += 1
                return
        if ins.inspected and not pkgs:
            LOG.warn("%s: skipped - no Xbox package inside" % label)
            self.skipped += 1
            return
        if ins.inspected:
            probed = [p for p in pkgs if not p.assumed] or pkgs      # 1.2: the headers really read
            tids = sorted(set(p.stfs.tid for p in pkgs))
            if len(tids) > 1:
                LOG.warn("%s: skipped - packages for %d games (%s); keep one game's add-ons per archive" % (label, len(tids), ", ".join(tids)))
                self.skipped += 1
                return
            bad = [p for p in pkgs if p.stfs.content_type not in self.allowed]
            if bad:
                p = bad[0]
                hint = " (--include-tu lists title updates)" if p.stfs.content_type == CT_TU else ""
                LOG.warn("%s: skipped - %s is %s, not an add-on%s" % (label, p.file, ct_text(p.stfs.content_type), hint))
                self.skipped += 1
                return
            for p in pkgs:
                if p.stfs.svod and not fatx_ok(p.file + ".data"):
                    LOG.warn("%s: skipped - %s.data, the SVOD data folder, is longer than the console's drive allows (42 characters)" % (label, p.file))
                    self.skipped += 1
                    return
                if p.stfs.svod:
                    have = ins.parts.get(p.file, 0)
                    if ins.kind == "raw" or have != p.stfs.data_files:
                        LOG.warn("%s: skipped - %s is an SVOD package that needs %d data part(s) in %s.data\\, the archive has %d" % (
                            label, p.file, p.stfs.data_files, p.file, have))
                        self.skipped += 1
                        return
                if not fatx_ok(p.file):
                    LOG.warn("%s: skipped - the file name %r doesn't fit the console's drive (42 characters, plain letters)" % (label, p.file))
                    self.skipped += 1
                    return
            tid = tids[0]
            if over.get("title_id") and str(over["title_id"]).upper() != tid:
                LOG.warn("%s: the index says title ID %s, the package header says %s - the header wins" % (label, over["title_id"].upper(), tid))
            cts = [p.stfs.content_type for p in pkgs]
            ct = CT_DLC if CT_DLC in cts else cts[0]
            first = sorted(probed, key=lambda p: (p.stfs.content_type != ct, -p.size, p.path.lower()))[0]   # the biggest is the main pack
            pname = first.stfs.display_name
            files = sorted(set(p.file for p in pkgs if p.stfs.content_type == ct), key=str.lower)   # where "installed" looks
            magic = sorted(set(p.stfs.magic for p in probed))
            title_hint = first.stfs.title_name
        else:
            tid = (over.get("title_id") or tid_from_path(label) or "").upper()
            if not re.fullmatch(r"[0-9A-F]{8}", tid):
                LOG.warn("%s: skipped - %s, and no title ID in the index or the path" % (label, ins.reason or "not inspected"))
                self.skipped += 1
                return
            ct = int(over["content_type"], 16) if over.get("content_type") else (CT_TU if "/000B0000/" in "/" + label.upper().replace("\\", "/") else CT_DLC)
            if ct not in self.allowed:
                LOG.warn("%s: skipped - content type %s isn't listed (see --include-tu / --allow-type)" % (label, ct_text(ct)))
                self.skipped += 1
                return
            if tid in self.remap:                  # 1.2: never for a header's title ID
                LOG.info("%s: title ID %s -> %s (remap)" % (label, tid, self.remap[tid]))
                self.remapped.append((label, tid, self.remap[tid]))
                tid = self.remap[tid]
            LOG.info("%s: %s - title ID %s from %s" % (label, ins.reason, tid, "the index" if over.get("title_id") else "the path"))
            pname, files, magic, title_hint = "", [f for f in (over.get("files") or []) if isinstance(f, str)], [], ""
        hint = over.get("game_title") if isinstance(over.get("game_title"), str) and over["game_title"].strip() else ""
        if tid not in self.names:
            self.unmatched.setdefault(tid, []).append(label)
            if not self.a.keep_unmatched:
                self.skipped += 1
                return
            self.names[tid] = title_hint or hint.strip() or None
        elif not self.names[tid] and hint:
            self.names[tid] = hint.strip()            # 1.1: an entry's game_title names a game the catalog has no name for
        name = (over.get("name") or pname or name_from_file(label)).strip()
        item = {
            "id": self.make_id(over.get("id"), tid, name),
            "name": name,
            "content_type": "%08X" % ct,
            "install_path": "%s\\%s\\%08X\\" % (CONTENT_ROOT, tid, ct),
            "archive_url": url,
            "size_bytes": int(size or 0),
            "sha256": (sha or "").lower(),
            "package_type": ins.kind,
        }
        if ADDON_KINDS.get(ct, "dlc") != "dlc":
            item["kind"] = ADDON_KINDS[ct]
        if files:
            item["files"] = files
        if magic:
            item["magic"] = magic[0] if len(magic) == 1 else magic
        if not ins.inspected:
            item["inspected"] = False
        if over.get("requires_auth") is True:
            item["requires_auth"] = True              # 1.1: the lock badge, as in catalog.json
        self.titles.setdefault(tid, []).append(item)
        LOG.info("%s -> %s %r (%s, %d package%s%s)" % (label, tid, name, ins.kind, len(files), "" if len(files) == 1 else "s",
                                                     ", %d header%s read" % (ins.probed, "" if ins.probed == 1 else "s") if ins.assumed else ""))

    def make_id(self, want, tid, name):
        if want and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", want) and want not in self.ids:
            self.ids.add(want)
            return want
        if want:
            LOG.warn("id %r isn't usable (lower-case letters, digits, . _ -; unique) - made one" % want)
        base = ("%s-%s" % (tid.lower(), slugify(name)))[:56].rstrip("-")
        cand, n = base, 2
        while cand in self.ids:
            cand = "%s-%d" % (base[:52], n)
            n += 1
        self.ids.add(cand)
        return cand

    # ---------------------------------------------------------------- 1.2: remote archives, many at once
    def _probe_one(self, row, cap):
        try:
            got = remote_inspect(row["remote"], cap, self.a.timeout)
            if row.get("want_sha"):
                row["sha"], _ = http_sha256(row["remote"])
            return got
        except BuildError:
            raise
        except Exception as e:                       # a reader error nobody expected: that archive only
            raise BuildError("can't be read (%s: %s)" % (type(e).__name__, e))

    def run_remote(self, rows):
        """every row with row["remote"] (a link): from the inspection cache when it's there, else over HTTP with
        --jobs connections at once; a progress line every PROGRESS_EVERY. Fills row["ins"] + row["server_size"],
        or row["error"]."""
        todo = [r for r in rows if r.get("remote") and not r.get("error")]
        if not todo:
            return
        cap = None if self.a.inspect_all_members or self.a.max_inspect_members <= 0 else self.a.max_inspect_members
        st = {"done": 0, "cached": 0, "probed": 0, "failed": 0}
        total, t0 = len(todo), time.time()

        def progress(last=False):
            if st["done"] and (st["done"] % PROGRESS_EVERY == 0 or last):
                print("  [%d/%d] inspected - cached: %d, probed: %d%s  (%s)" % (
                    st["done"], total, st["cached"], st["probed"], ", failed: %d" % st["failed"] if st["failed"] else "",
                    _elapsed(time.time() - t0)), flush=True)
        pending = []
        for r in todo:
            got = self.cache.get(r["key"], need_complete=cap is None) if self.cache else None
            if got:
                r["ins"], r["server_size"] = got
                st["cached"] += 1
                st["done"] += 1
                progress()
            else:
                pending.append(r)
        jobs = max(1, min(16, self.a.jobs))
        print("Remote add-ons: %d - %d from %s, %d to look at over HTTP (%d at a time)." % (
            total, st["cached"], os.path.basename(self.cache.path) if self.cache else "no cache", len(pending), jobs), flush=True)
        if pending:
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=jobs)
            try:
                futs = {ex.submit(self._probe_one, r, cap): r for r in pending}
                left = set(futs)
                while left:
                    # short waits: Ctrl+C gets through on Windows too (a lock wait there can't be interrupted)
                    done, left = concurrent.futures.wait(left, timeout=0.5, return_when=concurrent.futures.FIRST_COMPLETED)
                    for fut in sorted(done, key=lambda f: futs[f]["label"]):
                        r = futs[fut]
                        try:
                            ins, size, fetched, reqs = fut.result()
                        except BuildError as e:
                            r["error"] = str(e)
                            st["failed"] += 1
                        else:
                            r["ins"], r["server_size"] = ins, size
                            LOG.info("%s: looked at %d of %d bytes in %d request%s" % (r["remote"], fetched, size, reqs, "" if reqs == 1 else "s"))
                            if self.cache:
                                self.cache.put(r["key"], ins, size)          # saved every CACHE_SAVE_EVERY
                            st["probed"] += 1
                        st["done"] += 1
                        progress()
            except KeyboardInterrupt:
                try:
                    ex.shutdown(wait=False, cancel_futures=True)
                except TypeError:                                         # Python < 3.9
                    ex.shutdown(wait=False)
                raise
            ex.shutdown(wait=True)
        if st["done"] % PROGRESS_EVERY:
            progress(last=True)

    def finish(self, row):
        """one collected row -> add() (or its warning), in the order the rows came"""
        if row.get("error"):
            LOG.warn("%s: skipped - %s" % (row["label"], row["error"]))
            self.skipped += 1
            return
        size, sha = row["size"], row["sha"]
        if row.get("remote"):
            if size and int(size) != row["server_size"]:
                LOG.warn("%s: %s says %s bytes, the server %d - the server wins" % (row["says_label"], row["says"], size, row["server_size"]))
            size = row["server_size"]
        if isinstance(sha, str) and row.get("zeros_ok") and re.fullmatch(r"0+", sha):
            sha = ""                                  # zeros = "not filled in yet"
        if sha and not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
            LOG.warn("%s: %s - left out" % (row["label"], row["bad_sha"]))
            sha = ""
        self.add(row["label"], row["url"], size, sha, row["ins"], row["over"])

    # ---------------------------------------------------------------- sources
    def folder(self, root):
        root = os.path.abspath(root)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d.lower() != "__macosx")
            for fn in sorted(filenames, key=str.lower):
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                low = fn.lower()
                if fn.startswith(".") or low.endswith(SIDE_EXT) or is_junk(rel) or low.endswith(".part"):
                    continue
                if re.search(r"\.(part0*[2-9]\d*|r\d\d)(\.rar)?$", low) and not re.search(r"\.part0*1\.rar$", low):
                    continue                                    # later volumes of a RAR set
                try:
                    size = os.path.getsize(path)
                    with open(path, "rb") as f:
                        ins = inspect_file(f, size, rel, exe=self.exe, local_path=path)
                except BuildError as e:
                    if str(e) == "not an Xbox package or an archive":
                        LOG.info("%s: not a package or an archive - left out" % rel)
                    else:
                        LOG.warn("%s: skipped - %s" % (rel, e))
                        self.skipped += 1
                    continue
                except OSError as e:
                    LOG.warn("%s: skipped - %s" % (rel, e))
                    self.skipped += 1
                    continue
                over = self.sidecar(path)
                sha = over.get("sha256") or (None if self.a.no_sha256 else sha256_file(path))
                self.add(rel, over.get("url") or self.url_for(rel), size, sha, ins, over)

    def sidecar(self, path):
        over = {}
        try:
            with open(path + ".json", encoding="utf-8-sig") as f:
                d = json.load(f)
            if isinstance(d, dict):
                over.update({k: d[k] for k in ("name", "title_id", "id", "url", "content_type", "sha256") if isinstance(d.get(k), str)})
        except (OSError, ValueError):
            pass
        try:
            with open(path + ".sha256", encoding="utf-8-sig") as f:
                m = re.search(r"\b([0-9a-fA-F]{64})\b", f.read())
            if m:
                over["sha256"] = m.group(1)
        except OSError:
            pass
        return over

    def url_for(self, rel):
        p = os.path.basename(rel) if self.a.flat else rel
        if self.a.flat and re.search(r"[^A-Za-z0-9._+-]", p):
            LOG.warn("%s: GitHub Releases renames spaces and other characters in asset names (\"%s\" becomes \"%s\") - rename the file to that before uploading" % (
                rel, p, re.sub(r"[^A-Za-z0-9._+-]+", ".", p)))
        q = urllib.parse.quote(p, safe="/")
        if self.a.base_url:
            return self.a.base_url.rstrip("/") + "/" + q
        return q

    def index(self, src):
        try:
            d = json.loads(read_text_source(src))
        except ValueError as e:
            raise BuildError("the index %s isn't valid JSON: %s" % (src, e))
        except OSError as e:
            raise BuildError("can't read the index %s: %s" % (src, e))
        base = self.a.base_url or ""
        items = d
        if isinstance(d, dict):
            base = d.get("base_url") or base
            items = d.get("items")
        if not isinstance(items, list):
            raise BuildError("the index %s has no \"items\" list" % src)
        here = os.path.dirname(os.path.abspath(src)) if not re.match(r"https?://", src, re.I) else None
        rows = []
        for n, e in enumerate(items, 1):
            if isinstance(e, str):
                e = {"url": e}
            if not isinstance(e, dict):
                LOG.warn("%s item %d: not a link or an object - left out" % (src, n))
                continue
            url = e.get("url") or e.get("archive_url") or ""
            path = e.get("path") or e.get("file") or ""
            if path and here and not os.path.isabs(path):
                path = os.path.join(here, path)
            if not url and path and base:
                url = urllib.parse.quote(os.path.basename(path))
            if not url:
                LOG.warn("%s item %d: no url - left out" % (src, n))
                continue
            full = urllib.parse.urljoin(base, url) if base and not re.match(r"https?://", url, re.I) else url
            label = full if re.match(r"https?://", full, re.I) else (path or url)
            over = {k: e[k] for k in ("name", "title_id", "id", "content_type", "files") if e.get(k)}
            row = {"label": label, "url": full if (base and not re.match(r"https?://", url, re.I)) else url,
                   "size": e.get("size_bytes") or e.get("size") or 0, "sha": e.get("sha256") or "", "over": over,
                   "says": "the index", "says_label": full, "bad_sha": "the sha256 in the index isn't 64 hex digits"}
            try:
                if path:
                    if not os.path.isfile(path):
                        raise BuildError("the local copy %s isn't there" % path)
                    row["size"] = os.path.getsize(path)
                    with open(path, "rb") as f:
                        row["ins"] = inspect_file(f, row["size"], full, exe=self.exe, local_path=path)
                    if not row["sha"] and not self.a.no_sha256:
                        row["sha"] = sha256_file(path)
                elif re.match(r"https?://", full, re.I) and not self.a.no_remote_peek:
                    row["remote"] = full
                    row["key"] = InspectCache.key(full, e.get("size_bytes") or e.get("size"), e.get("sha1"))
                    row["want_sha"] = not row["sha"] and self.a.compute_sha256
                else:
                    ins = Inspection(os.path.splitext(urllib.parse.urlparse(full).path)[1].lstrip(".").lower() or "raw")
                    if ins.kind not in ("zip", "7z", "rar", "raw"):
                        ins.kind = "raw"
                    ins.inspected = False
                    ins.reason = ("not looked at (--no-inspect)" if self.a.no_inspect else "not looked at (--no-remote-peek)") \
                        if self.a.no_remote_peek else "a relative link with no local copy"
                    if not row["sha"] and self.a.compute_sha256 and re.match(r"https?://", full, re.I):
                        row["sha"], row["size"] = http_sha256(full)
                    row["ins"] = ins
            except BuildError as ex:
                row["error"] = str(ex)
            rows.append(row)
        self.run_remote(rows)
        for row in rows:
            self.finish(row)

    def entries(self, root):
        """1.1: entries_dlc\\<title ID>\\<id>.json (import_dlc.py --to-entries-dlc, split_dlc_to_entries.py): one add-on
        per file. 1.2: the remote ones are looked at together (cache, --jobs), then added in file order."""
        root = os.path.abspath(root)
        if not os.path.isdir(root):
            raise BuildError("--entries %s isn't a folder" % root)
        rows = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for fn in sorted(filenames, key=str.lower):
                if fn.startswith(".") or not fn.lower().endswith(".json"):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                try:
                    with open(path, encoding="utf-8-sig") as f:
                        e = json.load(f)
                except (OSError, ValueError) as ex:
                    LOG.warn("%s: skipped - %s" % (rel, ex))
                    self.skipped += 1
                    continue
                if not isinstance(e, dict):
                    LOG.warn("%s: skipped - not a JSON object" % rel)
                    self.skipped += 1
                    continue
                url = e.get("archive_url") or e.get("url") or ""
                if not isinstance(url, str) or not re.match(r"https?://", url, re.I):
                    LOG.warn("%s: skipped - no http(s) archive_url" % rel)
                    self.skipped += 1
                    continue
                over = {k: e[k] for k in ("name", "title_id", "id", "content_type", "files", "game_title") if e.get(k)}
                if not over.get("name") and isinstance(e.get("title"), str) and e["title"].strip():
                    over["name"] = e["title"].strip()             # 1.2: split_dlc_to_entries.py writes both
                if e.get("requires_auth") is True:
                    over["requires_auth"] = True
                folder = os.path.basename(dirpath)
                if not over.get("title_id") and re.fullmatch(r"[0-9A-Fa-f]{8}", folder):
                    over["title_id"] = folder.upper()
                row = {"label": rel, "url": url, "size": e.get("size_bytes") or 0, "sha": e.get("sha256") or "", "over": over,
                       "says": "the entry", "says_label": rel, "bad_sha": "the sha256 isn't 64 hex digits", "zeros_ok": True}
                try:
                    if e.get("requires_auth") is True or self.a.no_remote_peek:
                        kind = e.get("package_type") if e.get("package_type") in ("raw", "zip", "7z", "rar") else \
                            (os.path.splitext(urllib.parse.urlparse(url).path)[1].lstrip(".").lower() or "raw")
                        ins = Inspection(kind if kind in ("raw", "zip", "7z", "rar") else "raw")
                        ins.inspected = False
                        ins.reason = "needs a login, not looked at" if e.get("requires_auth") is True else \
                            "not looked at (--no-inspect)" if self.a.no_inspect else "not looked at (--no-remote-peek)"
                        sha = row["sha"]
                        if (not sha or re.fullmatch(r"0+", str(sha))) and self.a.compute_sha256 and e.get("requires_auth") is not True:
                            row["sha"], row["size"] = http_sha256(url)
                        row["ins"] = ins
                    else:
                        row["remote"] = url
                        row["key"] = InspectCache.key(url, e.get("size_bytes"), e.get("sha1"))
                        sha = row["sha"]
                        row["want_sha"] = (not sha or bool(re.fullmatch(r"0+", str(sha)))) and self.a.compute_sha256
                except BuildError as ex:
                    row["error"] = str(ex)
                rows.append(row)
        self.run_remote(rows)
        for row in rows:
            self.finish(row)

    # ---------------------------------------------------------------- output
    def document(self):
        titles = {}
        for tid in sorted(self.titles):
            items = sorted(self.titles[tid], key=lambda i: (i["name"].casefold(), i["id"]))
            if not items:
                continue                                   # the sparse rule: no empty games
            titles[tid] = {"game_title": self.names.get(tid) or "Title %s" % tid, "dlc_count": len(items), "items": items}
        return titles


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def write_output(path, titles, stamp=None):
    """writes dlc.json; returns (changed, sha256 of the file)"""
    old = None
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        pass
    if old and isinstance(old, dict) and old.get("titles") == titles and old.get("schema") == SCHEMA and not stamp:
        return False, sha256_file(path)
    doc = {"schema": SCHEMA,
           "generated_at": stamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "generator": "build_dlc_catalog.py %s (created by V\u00a3XN\u00d8IR)" % VERSION,
           "titles": titles}
    body = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.replace(tmp, path)
    return True, hashlib.sha256(body.encode("utf-8")).hexdigest()


def update_version_file(vpath, sha, ntitles, nitems):
    with open(vpath, encoding="utf-8") as f:
        lines = f.read().splitlines()
    keep = [l for l in lines if not re.match(r"^dlc_(sha256|titles|items)=", l)]
    keep += ["dlc_sha256=%s" % sha, "dlc_titles=%d" % ntitles, "dlc_items=%d" % nitems]
    with open(vpath + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(keep) + "\n")
    os.replace(vpath + ".part", vpath)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="build_dlc_catalog.py",
                                 description="Make dlc.json (artemis.dlc/1), the Artemis 360 store's sparse add-on catalog. Created by V\u00a3XN\u00d8IR.")
    ap.add_argument("--base-catalog", required=True, help="your catalog.json (artemis.catalog/1)")
    ap.add_argument("--source", action="append", default=[], help="a folder of packages, or a JSON index (path or URL); repeatable")
    ap.add_argument("--entries", action="append", default=[], metavar="DIR",
                    help="a folder of add-on entries, one JSON file each (entries_dlc, from import_dlc.py --to-entries-dlc); repeatable")
    ap.add_argument("--output", required=True, help="the dlc.json to write")
    ap.add_argument("--base-url", default="", help="links for folder items: this + the file's path in the folder")
    ap.add_argument("--flat", action="store_true", help="folder items: --base-url + the file name only (GitHub Releases)")
    ap.add_argument("--keep-unmatched", action="store_true", help="keep add-ons whose title ID isn't in the base catalog")
    ap.add_argument("--include-tu", action="store_true", help="also list title updates (000B0000) packed for Content")
    ap.add_argument("--allow-type", action="append", metavar="HEX", help="also list 00030000 themes, 00020000 gamer pictures or 00009000 avatar items")
    ap.add_argument("--allow-con", action="store_true", help="accept CON (console-signed) packages")
    ap.add_argument("--no-sha256", action="store_true", help="don't hash local files")
    ap.add_argument("--compute-sha256", action="store_true", help="download URL-only items once to hash them")
    ap.add_argument("--no-remote-peek", action="store_true", help="don't look inside URL-only items; trust the index")
    ap.add_argument("--no-inspect", action="store_true",
                    help="1.2: no request at all - build every entry / index item from its own fields (title_id, name or title, "
                         "archive_url, size_bytes, sha256, requires_auth); local files are still read")
    ap.add_argument("--cache", default=None, metavar="FILE", help="1.2: the inspection cache (default: %s next to --output)" % CACHE_NAME)
    ap.add_argument("--no-cache", action="store_true", help="1.2: neither read nor write the inspection cache")
    ap.add_argument("--refresh-cache", action="store_true", help="1.2: look at every remote archive again (the cache is rewritten)")
    ap.add_argument("--max-inspect-members", type=int, default=DEFAULT_MAX_MEMBERS, metavar="N",
                    help="1.2: package headers read per remote archive (default %(default)s; 0 = all); the others take a sibling's")
    ap.add_argument("--inspect-all-members", action="store_true", help="1.2: read every package header of every remote archive")
    ap.add_argument("--jobs", type=int, default=4, metavar="N", help="1.2: remote archives looked at at once (default %(default)s, 16 at most)")
    ap.add_argument("--remap", action="append", metavar="OLD=NEW",
                    help="1.2: list add-ons whose title ID comes from their entry or path under another title ID (0001F821=FFFE07DF is built in)")
    ap.add_argument("--timeout", type=float, default=30, help="1.2: seconds to wait for a server (default %(default)s)")
    ap.add_argument("--version-file", default=None, help="version.txt to update (default: next to --output, if it exists)")
    ap.add_argument("--generated-at", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--dry-run", action="store_true", help="show what would be written")
    ap.add_argument("--strict", action="store_true", help="exit 2 when there were warnings")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    if not a.source and not a.entries:
        ap.error("give at least one --source or --entries")
    if a.no_inspect:
        a.no_remote_peek = True
    LOG.verbose = a.verbose
    LOG.warnings = []
    cache = None
    if not (a.no_cache or a.no_remote_peek):
        cache = InspectCache(a.cache or os.path.join(os.path.dirname(os.path.abspath(a.output)), CACHE_NAME), a.refresh_cache)
    try:
        names = load_base_catalog(a.base_catalog)
        b = Builder(a, names, cache)
        for src in a.source:
            if re.match(r"https?://", src, re.I) or os.path.isfile(src):
                b.index(src)
            elif os.path.isdir(src):
                b.folder(src)
            else:
                raise BuildError("--source %s is neither a folder nor an index file" % src)
        for ed in a.entries:
            b.entries(ed)
    except BuildError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        if cache:
            cache.save()
        print("\nStopped - dlc.json wasn't written. %s" % (
            "The inspection cache was saved (%d archive%s in it): run build_dlc.bat again and it carries on where it stopped."
            % (len(cache.entries), "" if len(cache.entries) == 1 else "s") if cache else ""), flush=True)
        return 130
    finally:
        if cache:
            cache.save()                              # what was looked at is kept, whatever happens next
    for tid in sorted(b.unmatched):
        LOG.warn("title ID %s isn't in the base catalog - %s %s (%s)" % (
            tid, "kept" if a.keep_unmatched else "left out:", ", ".join(b.unmatched[tid][:3]) + (" ..." if len(b.unmatched[tid]) > 3 else ""),
            "--keep-unmatched" if a.keep_unmatched else "add the game to catalog.json or use --keep-unmatched"))
    titles = b.document()
    nitems = sum(t["dlc_count"] for t in titles.values())
    if a.dry_run:
        print(json.dumps({"schema": SCHEMA, "titles": titles}, indent=2, ensure_ascii=False))
        print("dry run: %d game%s, %d add-on%s, %d skipped - nothing written" % (
            len(titles), "" if len(titles) == 1 else "s", nitems, "" if nitems == 1 else "s", b.skipped))
        return 2 if a.strict and LOG.warnings else 0
    changed, sha = write_output(a.output, titles, a.generated_at)
    vpath = a.version_file or os.path.join(os.path.dirname(os.path.abspath(a.output)), "version.txt")
    vnote = ""
    if os.path.isfile(vpath):
        update_version_file(vpath, sha, len(titles), nitems)
        vnote = ", version.txt updated (dlc_sha256 %s...)" % sha[:12]
    elif a.version_file:
        LOG.warn("--version-file %s isn't there - not made" % a.version_file)
    print("%s %s: %d game%s with add-ons, %d add-on%s, %d skipped%s." % (
        "Wrote" if changed else "Unchanged:", a.output, len(titles), "" if len(titles) == 1 else "s", nitems,
        "" if nitems == 1 else "s", b.skipped, vnote))
    if b.remapped:
        pairs = sorted(set("%s -> %s" % (o, n) for _, o, n in b.remapped))
        print("%d add-on%s listed under another title ID (remap: %s)." % (len(b.remapped), "" if len(b.remapped) == 1 else "s", ", ".join(pairs)))
    if NET["requests"] or (cache and cache.hits):
        print("Remote: %d request%s on %d connection%s%s." % (
            NET["requests"], "" if NET["requests"] == 1 else "s", NET["connections"], "" if NET["connections"] == 1 else "s",
            "; inspection cache %s: %d used, %d new" % (os.path.basename(cache.path), cache.hits, cache.misses) if cache else ""))
    if LOG.warnings:
        print("%d warning%s (above)." % (len(LOG.warnings), "" if len(LOG.warnings) == 1 else "s"))
    return 2 if a.strict and LOG.warnings else 0


if __name__ == "__main__":
    sys.exit(main())
