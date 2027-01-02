#!/usr/bin/env python3
"""
build_catalog.py - make an Artemis 360 catalog.json from a list of your own
direct download links. Python 3 standard library only. Created by V£XNØIR.

    py build_catalog.py links.txt -o catalog.json

links.txt: one direct HTTP(S) link per line; '#' starts a comment. Optional
fields after the link, separated by '|':

    https://my.server/backups/My Game.7z | My Game | 4D5307E6
    https://my.server/homebrew/tool.zip  | My Tool |          | homebrew
    https://my.server/backups/Other.iso
    https://archive.org/download/my-item/My Disc.rar | My Disc | | | auth

The 5th field "auth" marks an item that needs a login ("requires_auth": true:
a lock badge on the console). Items are also marked automatically when the
server answers 401/403 without a login and works with yours (see --auth-cfg).

Multi-volume RAR: list the volumes in order (x.part1.rar, x.part2.rar, ...);
they become one item with "archive_parts".

Logins on the PC: --auth-cfg auth.cfg (the console's own file format) and/or
--cookies cookies.txt (a browser export). They're used only to ask YOUR
servers for sizes/hashes, sent only to the hosts they're for (also after
redirects), and NEVER written into catalog.json.

For each link it:
  - asks the server for the size (HEAD; if HEAD isn't allowed, a 1-byte
    Range GET), following redirects, and notes whether Range works (Artemis
    needs it to resume and to use several connections);
  - looks for a SHA-256 next to the file: <file>.sha256, then a SHA256SUMS or
    sha256sums.txt in the same folder, then <file>.json with any of
    "title", "title_id", "sha256", "kind";
  - with --compute-sha256, downloads files that have no SHA-256 and hashes
    them (slow for big files);
  - writes items in the short artemis.catalog/1 form. The link itself is kept
    (not the redirect target), so signed links can be resolved again.

Put the catalog in Hdd1:\\Artemis360\\catalog.json (or on a USB drive), or host
it and point an "https_catalog" source in sources.json at it.

LIVE CATALOG (2.0) - the VEXN0IR/Artemis360-Catalog repo:

    py build_catalog.py live Artemis360-Catalog

reads   entries/*.json   one item per file (your words, numbers and links)
        raw_art/         your pictures, any size: <id>_cover.png, <id>_banner.png,
                         <id>_shot1.png ... <id>_shot8.png (png, jpg, webp or bmp)
writes  catalog.json     every entry, checked, with the picture links filled in
        art/             covers 240x340 and banners 960x540 (baseline JPEG: the
                         console's decoder doesn't do progressive JPEG)
        shots/           screenshots 1920x1080 (baseline JPEG), fetched on demand
        art_pack.zip     art/ in one file: the console downloads it once per change
        version.txt      the version (made from the hashes of catalog.json and
                         art_pack.zip); the console reads only this at start and
                         downloads the rest only when it changed. Store 0.6.3 doesn't
                         check catalog_sha256 any more: any catalog.json is used
The pictures need Pillow (py -m pip install pillow). Nothing is uploaded: commit
and push the folder yourself.

LOCAL CATALOG (your own links):

    py build_catalog.py local Artemis360-Catalog        (build_local.bat)

reads   catalog.json        what build.bat made (picture links are pointed at the published repo)
        user_sources.json   your entries from import_sources.py (import_sources.bat), checked like entries/*.json
        user_dlc_sources.json  2.12: your add-ons from import_dlc.py (import_dlc.bat), merged with dlc.json
writes  local_catalog/Artemis360/catalog.json (+ dlc.json, ia/): copy the Artemis360 folder to a USB drive's root and pick the
        USB copy in Settings > Store catalog. catalog.json, version.txt and art_pack.zip in the repo aren't touched.
        2.9: --out . (the catalog folder itself) writes your entries straight into its own catalog.json instead, with
        version.txt updated, so consoles pick it up at their next start (your covers go in art/local/). Running it
        again replaces the entries it added last time (.local_merge.json lists them); build.bat goes back to entries/ only.
        2.9: sha256 / sha1 are optional for every kind, ports and patches included: missing, "" or all zeros = not checked.

Covers (2.1): an entry with a title_id and no <id>_cover.* in raw_art gets one from
XboxUnity, fetched once and kept as raw_art/<id>_cover.jpg (CoverInfo.php?titleid=
picks the cover - official first, then the best rated - and Cover.php?size=large&cid=
downloads it). Titles XboxUnity has no cover for are remembered in .unity_cache.json
for 30 days. Any entry still without a cover gets a Night Hunt placeholder made at
build time (not saved in raw_art, so a real cover dropped there later wins).
--unity-covers retail fetches only for games, title updates, DLC and anything in
the xbox360 / og_xbox sections (ports and homebrew are left to placeholders); off
fetches nothing; --no-placeholders.
2.6: covers come straight from XboxUnity's picture server (assets.xboxunity.net/web/Covers/
<TID>/<CoverID>/Cover.jpg), with Cover.php as the second way; redirects are followed the way
browsers read them (XboxUnity moved to https and Cover.php's redirect target was one Python
refused: "no host given"), and such an address problem isn't counted as XboxUnity being down.
2.5: only a proper "no cover" answer from XboxUnity is remembered (an error or a
timeout never is, and "no cover" notes from 2.4 and older are asked again once);
each cover request may take 25 s in all; after 3 failed lookups in a row the build
stops asking XboxUnity (the pull: after 8). The pull saves its progress every minute.
2.4: Original Xbox entries work the same way: XboxUnity keeps Original Xbox covers
under the XBE's title ID (5454000E GTA III, 54540073 Vice City, 545400A3 San
Andreas Rev 1). "section" also takes "original_xbox" / "xbox_360" (written as
og_xbox / xbox360). A cover pull_all_tus.bat already saved in raw_art/titles is
used without asking XboxUnity again. Entry fields are listed in entries/README.txt
(and in LIVE_FIELDS below).
2.7: community_art/ - covers, banners and screenshots other people make (XboxUnity takes no new uploads), in
community_art/<id>/ (one entry) or community_art/<TITLEID>/ (every entry with that title ID): cover.png,
banner.png, shot1.png ... shot8.png (png, jpg, webp or bmp) and an optional credit.txt (the artist's name, shown
on the console as "art by ..."). CONTRIBUTING_ART.md says how. Each picture comes from the first of:
raw_art (your own) -> community_art -> XboxUnity -> a placeholder. XboxUnity covers now go to
raw_art/xboxunity/<TITLEID>.jpg (pushed with the repo, like raw_art) instead of raw_art/<id>_cover.jpg, where
2.6 and older put them and where they beat community art: such a copy that is the same as the one in
raw_art/xboxunity or raw_art/titles is still treated as XboxUnity's; for any other, the build says so.
Every real cover is also written full size to art/hd/<id>_cover.jpg (a whole case wrap at 900x600, a front cover
600 pixels tall) as "cover_hd_url": the console's Download Artwork uses it for Aurora. Not in art_pack.zip.
Placeholder covers are marked "cover_placeholder": true, so the console never puts one over Aurora's own.
2.8: 2.7 merged with the newer "local", pull-titles and games_index work (store 0.6.1 kits). Title update covers,
games_index.json and the local catalog also take a title's cover from raw_art/xboxunity (after raw_art/titles), so a
fresh copy of the repo doesn't ask XboxUnity again; the cover summary counts covers shared by title ID on their own.
2.9 (store 0.6.3): per-item sha256 is optional for every kind (ports and patches too); missing, "" or all zeros
("0000...") is left out of catalog.json and the console doesn't check that download; a non-zero value must still be
64 hex digits (sha1: 40). "local --out <the catalog folder>" is allowed: it writes the folder's own catalog.json and
version.txt. Nothing adds user_sources.json or local_catalog/ to .gitignore any more.
2.10 (store 0.6.4): title-id reads one-file packages (PIRS / LIVE / CON with no .data folder) in any content folder of a
Content title folder (000D0000 Arcade, 00080000 demo ...), not just 00007000 / 00005000 / 000B0000, and names their type.
A "raw" entry whose file is a one-file package installs into Content\\0000000000000000\\<title ID>\\<type> by its header.
2.11 (store 0.6.5): every link written to catalog.json (archive_url, archive_parts, tu_url, boxart_url, banner_url,
cover_hd_url, screenshots; the legacy builder's archive_url too) is UTF-8 percent-encoded: spaces, accents and other
non-ASCII letters become %XX (Viva Pi\u00f1ata -> Viva%20Pi%C3%B1ata), a %XX already there stays as it is (never
%25XX), the ://, /, :, ?, & and = delimiters stay, an international host name gets its xn-- form. A "raw" entry may be
a Games on Demand game kept as one file (SVOD header + its parts): the store splits it on the console.
2.12: "local" also reads user_dlc_sources.json (import_dlc.py's add-ons): its items are checked the way the store
checks dlc.json items (id, title ID, add-on content type, install path, http(s) link with no token, package type,
sha256, FATX file names) and merged with the folder's dlc.json, keyed by title ID, into local_catalog/Artemis360/
dlc.json (artemis.dlc/1, sparse: no game without add-ons; a link already in dlc.json is left out; each game's name
from dlc.json, catalog.json, games_index.json, then the entry's game_title). The folder's own dlc.json and
entries_dlc/ are never written; with --out . your add-ons aren't merged at all (that dlc.json is the public one).
The store's limits are checked (4 MiB, 4,096 games, 16,384 add-ons, 512 per game). user_sources.json may be
missing when user_dlc_sources.json is there (only your add-ons are added then). --no-dlc leaves your add-ons out.
2.13: art_pack.zip stops at 95 MiB (--pack-max-mb). GitHub refuses a pushed file over 100 MiB, and with thousands of
covers the pack had grown past it (128 MiB at 7,283 items), so the push failed. The pack now holds the pictures seen
most - banners, then the covers of games, ports, patches and homebrew, then the covers of title updates and add-ons,
then (with --pack-title-covers) art/titles - as long as it fits; the rest stay in art/ as before, and the store
fetches each of those the first time it's shown (it has done that for any picture the pack doesn't hold since 0.5.0),
so no store update is needed. Every picture in art/ is kept and pushed as before. --pack-max-mb 0 makes no pack at all
(version.txt then names none and every picture loads one by one).
2.14 (store 0.7.0 drop 2): "live" fills in, in catalog.json only (entries/ are never written, an entry's own value
wins): "category" - one of the store's 9 (Action, Adventure, Horror, Platformer, Racing, RPG, Shooter, Sports,
Tools & apps) from genres.txt, the homebrew section, the franchise rules, the Genre(s) column of Wikipedia's two
"List of Xbox 360 games" pages (XboxUnity has no genre; asked for every 30 days, kept in .genre_cache.json), words in
the title, else Action; the import tools' old labels (Indie, Arcade, Games, Demos) move to "collection".
"copy_group" - the newest copy's id on every download of one game (same title ID and name, trials apart).
"media_id" / "base_version" - read from each copy's package header with two byte-range requests (zip64 too), cached.
"region" (16 bytes at most: USA · NTSC-U, Europe · PAL, Japan · NTSC-J, Asia · NTSC-J, Korea · NTSC-J, Region Free,
else Build v0.0.0.x / Disc <media ID> / Copy N) and "languages" - from regions.txt, Redump's Xbox 360 DAT (when it
knows one release region for the game), Japanese / Korean letters in the title. "bestseller_rank" (1-10) and
"bestseller_list" (Xbox 360 / Original Xbox) from two curated top-10 lists by title ID. art_pack.zip holds every
picture: when they don't fit under --pack-max-mb as they are, the pack's copies are saved again at the highest JPEG
quality that fits (85 ... 60; art/ keeps full quality; --no-pack-recompress for the 2.13 way), and version.txt notes
art_pack_pictures / art_pack_quality. A .gitignore line naming art_pack.zip (it kept the pack off GitHub, so consoles
got HTTP 404) is taken out (--leave-gitignore to keep it), and .genre_cache.json is added there.
2.15 (store 0.7.3): "shelf" - the store's curated Xbox 360 A-Z Top-10 shelves. The list (SHELF_TOP10 below, or
shelves.txt in the repo: "[A]" then one title a line, "Title = catalog title" to point a title at another name) is
matched to each game's head copy by name (no accents / punctuation, roman numerals as digits, edition words and
"Tom Clancy's"-style prefixes dropped; full games first, trials never) and written as letter + place ("E1 T1": the
game is first on the E row and on the T row). Places count the titles found, so a row has no gaps; the store fills
a row past them with its best-first order. Titles not in the catalog are listed in shelves_missing.txt. "region" is
only written when it is known (entry, regions.txt, Redump, the title's script): no more "Build v0.0.0.x" / "Disc" /
"Copy N" stand-ins - the store names copies itself, and shows a build number only when two copies share a region.
2.16 (store 0.7.4): a real "region" for each copy of a game with several, automatically. In order: the entry's own
value, regions.txt, a region marker in the download's file name ("(USA)", "[PAL]", "_NTSC-J_" ... - never words of
the title: "World at War" isn't a region), the region the game itself was made for - the game region mask in the
security info of the copy's default.xex, read from the GOD package inside the zip with a few byte-range requests
(0x000000FF NTSC-U, 0x0000FF00 NTSC-J, 0x00FF0000 PAL, 0xFFFFFFFF region free; the XEX's title ID must match the
package's) and kept in .genre_cache.json for good - then another copy with the same disc media ID, Redump's DAT and
the title's script. A copy with none of these stays without a region (the store shows "Copy N"). --read-xex off
skips the XEX reads; a zip packed with Deflate is read from its start, up to --xex-budget-mib (48) a copy.
"""
import argparse, hashlib, json, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request

VERSION = "2.16"
UA = "Artemis360-build_catalog/" + VERSION
HEX64 = re.compile(r"\b([0-9a-fA-F]{64})\b")
TID = re.compile(r"^[0-9A-Fa-f]{8}$")
KINDS = ("game", "port", "patch", "homebrew", "title_update", "dlc")

# 2.11: UTF-8 percent-encoding for every link catalog.json gets (the same as import_sources.py 1.4's)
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
    """a link as the console wants it: spaces and non-ASCII characters in the path, query and fragment UTF-8
    percent-encoded, %XX kept as it is, the ://, /, :, ?, & and = delimiters kept, an international host name in its
    IDNA (xn--) form; a relative link (art/x.jpg) gets the same path rule. Running it again changes nothing."""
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

URL_FIELDS = ("archive_url", "tu_url", "boxart_url", "banner_url", "cover_hd_url", "cover_url")
URL_LISTS = ("archive_parts", "screenshots")


def encode_entry_urls(e):
    """every link field of an entry through url_encode (in place); -> e"""
    for k in URL_FIELDS:
        if isinstance(e.get(k), str) and e[k]:
            e[k] = url_encode(e[k])
    for k in URL_LISTS:
        if isinstance(e.get(k), list):
            e[k] = [url_encode(x) if isinstance(x, str) else x for x in e[k]]
    return e


# ------------------------------------------------------------------ logins
# The same rules as the console's art_auth: a login goes only to the hosts its
# [site] lists ("x.org" exact, "*.x.org" = the domain and its sub-domains,
# optional ":port"), only over https unless "https_only = no", worked out again
# for every redirect hop.
class Auth:
    def __init__(self):
        self.sites = []   # dicts: hosts, cookies [(name, value, path, secure)], basic, low, bearer, header, https_only, path

    @staticmethod
    def _match(pat, host, port):
        base, _, p = pat.partition(":")
        if p and int(p) != port:
            return 0
        wild = base.startswith("*.")
        if wild:
            base = base[2:]
        host = host.lower()
        if host == base:
            return (500 if wild else 1000) + len(base) + (1 if p else 0)
        if wild and host.endswith("." + base):
            return len(base) + 1 + (1 if p else 0)
        return 0

    def load_cfg(self, path):
        cur = None
        for no, line in enumerate(open(path, encoding="utf-8-sig"), 1):
            line = line.strip()
            if not line or line[0] in "#;":
                continue
            if line.lower().startswith("[site]"):
                cur = {"hosts": [], "cookies": [], "https_only": True, "path": "/"}
                self.sites.append(cur)
                continue
            if cur is None or "=" not in line:
                continue
            k, v = [x.strip() for x in line.split("=", 1)]
            k = k.lower()
            if k in ("host", "hosts"):
                cur["hosts"] += [h.strip().lower() for h in v.split(",") if h.strip()]
            elif k == "cookie":
                bits = [b.strip() for b in v.split(";")]
                n, _, val = bits[0].partition("=")
                path = next((b[5:] for b in bits[1:] if b.lower().startswith("path=")), "/")
                self.add_cookie(cur, n, val, path, any(b.lower() == "secure" for b in bits[1:]))
            elif k in ("basic", "low", "bearer", "header", "name"):
                cur[k] = v
            elif k == "https_only":
                cur["https_only"] = not v[:1].lower() in ("n", "0", "f")
            elif k == "path":
                cur["path"] = v
        self.sites = [s for s in self.sites if s["hosts"]]

    @staticmethod
    def add_cookie(site, n, v, path, secure):
        if "\r" in v or "\n" in v or ";" in v or not n:
            return
        site["cookies"] = [c for c in site["cookies"] if c[0] != n] + [(n, v, path, secure)]

    def load_cookies_txt(self, path, allow_hosts):
        kept = other = 0
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.rstrip("\r\n")
            if line.startswith("#HttpOnly_"):
                line = line[10:]
            elif line.startswith("#") or not line.strip():
                continue
            f = line.split("\t")
            if len(f) != 7:
                continue
            dom, sub, path, secure, exp, name, value = f
            sub = sub.upper() == "TRUE" or dom.startswith(".")
            dom = dom.lstrip(".").lower()
            if exp.isdigit() and int(exp) and int(exp) < time.time():
                continue
            if not any(self._match(h, dom, 0) or self._match("*." + h, dom, 0) for h in allow_hosts):
                other += 1
                continue
            pat = ("*." if sub else "") + dom
            site = next((s for s in self.sites if pat in s["hosts"]), None)
            if site is None:
                site = {"hosts": [pat] + ([dom] if sub else []), "cookies": [], "https_only": True, "path": "/"}
                self.sites.append(site)
            self.add_cookie(site, name, value, path or "/", secure.upper() == "TRUE")
            kept += 1
        return kept, other

    def headers(self, url):
        u = urllib.parse.urlsplit(url)
        https = u.scheme == "https"
        port = u.port or (443 if https else 80)
        path = u.path or "/"
        best, bs = None, 0
        for s in self.sites:
            if not path.startswith(s.get("path", "/")):
                continue
            for h in s["hosts"]:
                sc = self._match(h, u.hostname or "", port)
                if sc > bs:
                    best, bs = s, sc
        if not best or (best["https_only"] and not https):
            return {}
        out = {}
        ck = ["%s=%s" % (n, v) for (n, v, p, sec) in best["cookies"] if (https or not sec) and path.startswith(p)]
        if ck:
            out["Cookie"] = "; ".join(ck)
        if best.get("low"):
            out["Authorization"] = "LOW " + best["low"]
        elif best.get("basic"):
            import base64
            out["Authorization"] = "Basic " + base64.b64encode(best["basic"].encode("utf-8")).decode()
        elif best.get("bearer"):
            out["Authorization"] = "Bearer " + best["bearer"]
        if best.get("header") and ":" in best["header"]:
            k, v = best["header"].split(":", 1)
            out[k.strip()] = v.strip()
        return out


AUTH = Auth()
USE_AUTH = [False]          # switched on per request by request(..., auth=True)


class ScopedRedirect(urllib.request.HTTPRedirectHandler):
    """Keep Range etc. on redirects, but work the login out again for the new host."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        for k in ("Cookie", "Authorization"):
            new.headers.pop(k, None)
            new.unredirected_hdrs.pop(k, None)
        for h in list(new.headers):
            if h.lower() not in ("range", "user-agent", "accept"):
                new.headers.pop(h, None)
        if getattr(req, "_art_auth", False):
            for k, v in AUTH.headers(newurl).items():
                new.add_unredirected_header(k, v)
            new._art_auth = True
        return new


def opener():
    ctx = ssl.create_default_context()
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), ScopedRedirect())


OPEN = opener()


def request(url, method="GET", headers=None, timeout=20, auth=None):
    h = {"User-Agent": UA}
    h.update(headers or {})
    r = urllib.request.Request(url, method=method, headers=h)
    if USE_AUTH[0] if auth is None else auth:
        for k, v in AUTH.headers(url).items():
            r.add_unredirected_header(k, v)      # this host only; ScopedRedirect redoes it per hop
        r._art_auth = True
    return OPEN.open(r, timeout=timeout)


def probe(url, timeout):
    """-> (size or None, range_ok, final_url, note)"""
    note = ""
    try:
        with request(url, "HEAD", timeout=timeout) as r:
            size = r.headers.get("Content-Length")
            ranges = (r.headers.get("Accept-Ranges") or "").lower() == "bytes"
            final = r.geturl()
            if size is not None and size.isdigit():
                if not ranges:   # some servers don't say it on HEAD: ask once
                    ranges = range_works(final, timeout)
                return int(size), ranges, final, note
    except urllib.error.HTTPError as e:
        if e.code not in (400, 403, 405, 501):
            return None, False, url, "HTTP %d" % e.code
        note = "HEAD refused (HTTP %d), used a Range GET" % e.code
    except (urllib.error.URLError, OSError) as e:
        return None, False, url, "can't connect: %s" % getattr(e, "reason", e)
    try:
        with request(url, headers={"Range": "bytes=0-0"}, timeout=timeout) as r:
            final = r.geturl()
            cr = r.headers.get("Content-Range") or ""
            m = re.match(r"bytes\s+\d+-\d+/(\d+)", cr)
            if r.status == 206 and m:
                return int(m.group(1)), True, final, note
            size = r.headers.get("Content-Length")
            return (int(size) if size and size.isdigit() else None), False, final, note or "no Range support"
    except urllib.error.HTTPError as e:
        return None, False, url, "HTTP %d" % e.code
    except (urllib.error.URLError, OSError) as e:
        return None, False, url, "can't connect: %s" % getattr(e, "reason", e)


def range_works(url, timeout):
    try:
        with request(url, headers={"Range": "bytes=0-0"}, timeout=timeout) as r:
            return r.status == 206
    except (urllib.error.URLError, OSError):
        return False


def fetch_small(url, timeout, limit=1 << 20):
    try:
        with request(url, timeout=timeout) as r:
            if r.status != 200:
                return None
            data = r.read(limit + 1)
            return None if len(data) > limit else data
    except (urllib.error.URLError, OSError, ValueError):
        return None


def sidecars(url, timeout):
    """-> (sha256 or None, metadata dict, where the sha came from)"""
    meta = {}
    name = urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(url).path))
    folder = url.rsplit("/", 1)[0] + "/"
    d = fetch_small(url + ".json", timeout)
    if d:
        try:
            j = json.loads(d.decode("utf-8-sig"))
            if isinstance(j, dict):
                meta = j
        except (ValueError, UnicodeDecodeError):
            pass
    sha = meta.get("sha256") if isinstance(meta.get("sha256"), str) and HEX64.fullmatch(meta.get("sha256", "")) else None
    if sha:
        return sha.lower(), meta, "metadata .json"
    d = fetch_small(url + ".sha256", timeout)
    if d:
        m = HEX64.search(d.decode("utf-8", "replace"))
        if m:
            return m.group(1).lower(), meta, ".sha256 file"
    for listing in ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt"):
        d = fetch_small(folder + listing, timeout, 8 << 20)
        if not d:
            continue
        for line in d.decode("utf-8", "replace").splitlines():
            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
            if m and os.path.basename(m.group(2)) == name:
                return m.group(1).lower(), meta, listing
    return None, meta, ""


def compute_sha256(url, size, timeout):
    h = hashlib.sha256()
    got, t0, last = 0, time.time(), 0
    with request(url, timeout=timeout) as r:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            got += len(b)
            if time.time() - last > 2:
                last = time.time()
                pct = " (%d%%)" % (got * 100 // size) if size else ""
                print("      hashing %d MiB%s, %.1f MiB/s" % (got >> 20, pct, got / 1048576 / max(0.1, time.time() - t0)), flush=True)
    if size and got != size:
        raise IOError("got %d bytes, expected %d" % (got, size))
    return h.hexdigest()


def fmt_of(name):
    n = name.lower()
    for ext, f in ((".7z", "7z"), (".zip", "zip"), (".rar", "rar"), (".iso", "iso")):
        if n.endswith(ext):
            return f
    return "raw"


PART = re.compile(r"^(.*)\.part(\d+)\.rar$", re.I)


def title_of(name):
    base = re.sub(r"\.part\d+\.rar$", "", name, flags=re.I)
    base = re.sub(r"\.(7z|zip|rar|iso|bin|xex)$", "", base, flags=re.I)
    return re.sub(r"[_]+", " ", base).strip() or "Untitled"


def parse_line(line):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = [p.strip() for p in line.split("|")]
    while len(parts) < 5:
        parts.append("")
    return parts[:5]


def main():
    ap = argparse.ArgumentParser(description="Make an Artemis 360 catalog.json from your own direct links.")
    ap.add_argument("links", help="text file: one direct HTTP(S) link per line, optional | title | title_id | kind")
    ap.add_argument("-o", "--output", default="catalog.json")
    ap.add_argument("--kind", default="game", choices=KINDS, help="kind for lines that don't say (default game)")
    ap.add_argument("--compute-sha256", action="store_true", help="download and hash files with no SHA-256 next to them")
    ap.add_argument("--catalog-id", default="", help="optional catalog id (a-z 0-9 . _ -)")
    ap.add_argument("--name", default="", help="optional catalog name shown on the console")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--auth-cfg", help="auth.cfg with your logins (same format as on the console); never copied into the catalog")
    ap.add_argument("--cookies", help="cookies.txt export; only cookies for hosts in links.txt are used")
    ap.add_argument("--requires-auth", action="store_true", help="mark every item as needing a login")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    with open(a.links, encoding="utf-8-sig") as f:
        lines = f.readlines()
    items, problems = [], 0
    print("build_catalog %s - created by V\u00a3XN\u00d8IR" % VERSION)
    if a.auth_cfg:
        AUTH.load_cfg(a.auth_cfg)
        print("  logins: %d site(s) from %s (used only for your own links, never written to the catalog)" % (len(AUTH.sites), a.auth_cfg))
    if a.cookies:
        hosts = sorted({(urllib.parse.urlsplit(p[0]).hostname or "").lower() for p in map(parse_line, lines) if p})
        kept, other = AUTH.load_cookies_txt(a.cookies, [h for h in hosts if h])
        print("  cookies.txt: kept %d cookie(s) for the hosts in %s, ignored %d for other sites" % (kept, a.links, other))
    for no, raw in enumerate(lines, 1):
        p = parse_line(raw)
        if not p:
            continue
        url, title, tid, kind, flags = p
        needs_auth = a.requires_auth or "auth" in flags.lower().split()
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.netloc:
            print("  line %d: not an http(s) link, skipped: %s" % (no, url))
            problems += 1
            continue
        name = urllib.parse.unquote(os.path.basename(u.path)) or u.netloc
        print("  %s" % url)
        USE_AUTH[0] = False
        size, range_ok, final, note = probe(url, a.timeout)
        if size is None and note in ("HTTP 401", "HTTP 403") and AUTH.headers(url):
            USE_AUTH[0] = True                    # it wants a login: try yours
            size, range_ok, final, note2 = probe(url, a.timeout)
            if size is not None:
                needs_auth = True
                note = "needs a login (works with yours)"
            else:
                note = note2 + " (also with your login)"
        elif size is None and note in ("HTTP 401", "HTTP 403"):
            note += ": needs a login - give --auth-cfg or --cookies"
        m = PART.match(name)
        if m and int(m.group(2)) > 1 and items and items[-1].get("_part_base") == m.group(1).lower():
            if size is None:
                print("    volume skipped: %s" % note)
                problems += 1
                continue
            items[-1].setdefault("archive_parts", []).append(url_encode(url))
            items[-1]["_parts_total"] += size
            print("    volume %s of %s: %s bytes" % (m.group(2), items[-1]["title"], format(size, ",")))
            continue
        if size is None:
            print("    skipped: %s" % (note or "the server didn't give a size"))
            problems += 1
            continue
        sha, meta, where = sidecars(final if final else url, a.timeout)
        if not sha and final != url:
            sha, meta2, where = sidecars(url, a.timeout)
            meta = meta or meta2
        if not sha and a.compute_sha256:
            try:
                sha = compute_sha256(url, size, a.timeout)
                where = "computed"
            except (urllib.error.URLError, OSError) as e:
                print("    couldn't hash it: %s" % e)
        title = title or (meta.get("title") if isinstance(meta.get("title"), str) else "") or title_of(name)
        tid = tid or (meta.get("title_id") if isinstance(meta.get("title_id"), str) else "")
        kind = kind or (meta.get("kind") if meta.get("kind") in KINDS else "") or a.kind
        if tid and not TID.match(tid):
            print("    title_id %r isn't 8 hex digits: left out" % tid)
            tid = ""
            problems += 1
        if kind not in KINDS:
            print("    kind %r unknown: using %s" % (kind, a.kind))
            kind = a.kind
        it = {"title": title[:128]}
        if tid:
            it["title_id"] = tid.upper()
        if kind != "game":
            it["kind"] = kind
        it["archive_url"] = url_encode(url)          # 2.11
        it["archive_format"] = fmt_of(name)
        it["size"] = size
        it["sha256"] = sha or ""
        it["boxart_url"] = ""
        if needs_auth:
            it["requires_auth"] = True
        if m and int(m.group(2)) == 1:
            it["_part_base"] = m.group(1).lower()
            it["_parts_total"] = size
        items.append(it)
        bits = ["%s bytes" % format(size, ","), "Range ok" if range_ok else "NO Range (no resume, one connection)",
                "sha256 from %s" % where if sha else "no sha256"]
        if note:
            bits.append(note)
        if final != url:
            bits.append("redirects to %s" % urllib.parse.urlsplit(final).netloc)
        print("    " + ", ".join(bits))
        if not tid and kind == "game":
            print("    (no title_id: Artemis reads it from default.xex after the download)")
    cat = {"format": "artemis.catalog/1"}
    if a.catalog_id:
        cat["catalog_id"] = a.catalog_id
    if a.name:
        cat["name"] = a.name
    cat["generated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for it in items:
        if it.pop("_part_base", None) is not None:
            total = it.pop("_parts_total")
            if it.get("archive_parts"):
                print("  %s: %d volumes, %s bytes in all" % (it["title"], 1 + len(it["archive_parts"]), format(total, ",")))
        it.pop("_parts_total", None)
    cat["items"] = items
    with open(a.output, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cat, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("Wrote %s: %d item%s%s." % (a.output, len(items), "" if len(items) == 1 else "s",
                                     ", %d line%s skipped or with problems" % (problems, "" if problems == 1 else "s") if problems else ""))
    return 0 if items else 1


# ------------------------------------------------------------------ 2.0: the Live Catalog
LIVE_FIELDS = {   # field: (type, required) - the order catalog.json gets them in
    "id": ("id", True), "title": ("str128", True), "section": ("section", True), "kind": ("kind", False),
    "category": ("str48", False), "collection": ("str32", False), "region": ("str16", False),            # 2.14
    "languages": ("str96", False), "copy_group": ("id", False), "bestseller_rank": ("rank", False),        # 2.14
    "bestseller_list": ("str16", False),                                                                   # 2.14
    "shelf": ("shelf", False),                                                                             # 2.15
    "featured_rank": ("rank", False), "weekly_downloads": ("count", False),
    "likes": ("count", False), "added_date": ("date", False), "version": ("str32", False),
    "description": ("str4096", False), "changelog": ("lines", False), "title_id": ("hex8", False),
    "media_id": ("hex8", False), "works_with": ("list", False), "needs_title_id": ("hex8", False),
    "needs_tu": ("count", False), "package_type": ("format", True), "archive_url": ("url", True),
    "archive_parts": ("urls", False), "size_bytes": ("count", False), "uncompressed_size": ("count", False),
    "sha256": ("sha", False), "sha1": ("sha1", False), "base_version": ("hex8", False), "tu_file": ("fatx", False),
    "requires_auth": ("bool", False), "install_path": ("str128", False),
    "platform": ("platform", False), "screenshots": ("urls", False), "boxart_url": ("str1024", False),
    "banner_url": ("str1024", False),
    "cover_hd_url": ("str1024", False), "cover_placeholder": ("bool", False), "art_by": ("str64", False),   # 2.7
}
SECTIONS = ("ports", "og_xbox", "xbox360", "homebrew")
SECTION_ALIAS = {"xbox_360": "xbox360", "360": "xbox360", "x360": "xbox360", "xbox360": "xbox360",   # 2.4: other spellings
                 "original_xbox": "og_xbox", "og_xbox": "og_xbox", "ogxbox": "og_xbox", "og": "og_xbox", "xbox1": "og_xbox",
                 "xbox_1": "og_xbox", "xbox": "og_xbox", "classic": "og_xbox", "xbox_classic": "og_xbox",
                 "port": "ports", "ports": "ports", "homebrew": "homebrew"}
COVER_SECTIONS = ("xbox360", "og_xbox")   # 2.4: sections whose title IDs are the games' own (XboxUnity has their covers)
FORMATS = ("god", "zip", "7z", "rar", "iso", "raw", "raw_tu", "port")
FATX_NAME = re.compile(r"^[A-Za-z0-9 !#$%&'()\-.@\[\]^_`{}~]{1,42}$")
ID_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
HASH_ZEROS = re.compile(r"^\s*0+\s*$")     # 2.9: a sha256 / sha1 placeholder ("0000..."): not checked
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
COMMUNITY = "community_art"              # 2.7
HD_COVER_H = 600                         # 2.7: art/hd front covers (whole case wraps: 900x600, Aurora's size)
COVER = (240, 340)
BANNER = (960, 540)
SHOT = (1920, 1080)
MAX_SHOTS = 8


def live_check(e, fname):
    """-> (clean entry, [problems], [warnings])"""
    out, bad, warn = {}, [], []
    for k in e:
        if k.startswith("_"):
            continue
        if k not in LIVE_FIELDS:
            if k in ("auth", "cookie", "cookies", "password", "token", "authorization", "credentials"):
                bad.append("%s: logins never go in the catalog (they live in Hdd1:\\Artemis360\\auth.cfg on the console)" % k)
            elif k in ("archive_format", "size"):
                bad.append("%s: use %s in a Live Catalog entry" % (k, "package_type" if k == "archive_format" else "size_bytes"))
            else:
                warn.append("%s: not a catalog field, left out" % k)
    for k, (t, req) in LIVE_FIELDS.items():
        if k not in e or e[k] is None or e[k] == "" or e[k] == []:
            if req:
                bad.append("%s: missing" % k)
            continue
        v = e[k]
        ok = True
        if t == "id":
            ok = isinstance(v, str) and bool(ID_RE.match(v))
        elif t.startswith("str"):
            if k in URL_FIELDS and isinstance(v, str):   # 2.11: boxart_url / banner_url / cover_hd_url: links too
                v = url_encode(v)
            ok = isinstance(v, str) and len(v.encode("utf-8")) <= int(t[3:])
        elif t == "section":
            if isinstance(v, str):                    # 2.4: "original_xbox", "xbox_360", "Original Xbox" ... -> og_xbox / xbox360
                v = SECTION_ALIAS.get(re.sub(r"[\s-]+", "_", v.strip().lower()), v)
            ok = v in SECTIONS
        elif t == "kind":
            ok = v in KINDS
        elif t == "platform":
            ok = v in ("xbox360", "xbox")
        elif t == "format":
            if v == "title_update":                   # 2.2: the same as raw_tu
                v = "raw_tu"
            ok = v in FORMATS
        elif t == "sha1":
            if isinstance(v, str) and HASH_ZEROS.match(v):    # 2.9: "0000..." = not filled in: left out, not checked
                continue
            ok = isinstance(v, str) and bool(re.match(r"^[0-9a-fA-F]{40}$", v))
            if ok:
                v = v.upper()
        elif t == "fatx":
            ok = isinstance(v, str) and bool(FATX_NAME.match(v)) and v not in (".", "..") and not v.endswith((" ", "."))
        elif t == "rank":
            ok = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10
        elif t == "shelf":                           # 2.15: "E1 T1" - letter (# or A-Z) + place 1-10
            ok = isinstance(v, str) and bool(re.match(r"^(?:[#A-Z](?:10|[1-9]))(?: [#A-Z](?:10|[1-9]))*$", v))
        elif t == "count":
            ok = isinstance(v, int) and not isinstance(v, bool) and v >= 0
        elif t == "bool":
            ok = isinstance(v, bool)
        elif t == "date":
            m = DATE_RE.match(v) if isinstance(v, str) else None
            ok = bool(m) and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31
        elif t == "hex8":
            ok = isinstance(v, str) and bool(TID.match(v))
            if ok:
                v = v.upper()
        elif t == "sha":
            if isinstance(v, str) and HASH_ZEROS.match(v):    # 2.9: "0000..." = not filled in: left out, not checked
                continue
            ok = isinstance(v, str) and bool(re.match(r"^[0-9a-fA-F]{64}$", v))
            if ok:
                v = v.lower()
        elif t == "lines":
            ok = isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))
            if ok and isinstance(v, str):
                v = [x for x in v.splitlines()]
            if ok:
                v = [x.strip() for x in v if x.strip()]
                ok = len("\n".join(v).encode("utf-8")) <= 4096
        elif t == "list":
            ok = isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))
            if ok and isinstance(v, str):
                v = [v]
            ok = ok and len(", ".join(v).encode("utf-8")) <= 160
        elif t == "url":
            u = urllib.parse.urlsplit(v) if isinstance(v, str) else None
            ok = bool(u and u.scheme in ("http", "https") and u.netloc)
            if ok:
                v = url_encode(v)                     # 2.11: UTF-8 percent-encoded, %XX never doubled
        elif t == "urls":
            ok = isinstance(v, list) and all(isinstance(x, str) and x for x in v)
            if ok:
                v = [url_encode(x) for x in v]
        if not ok:
            bad.append("%s: %r isn't valid (%s)" % (k, v, {"id": "a-z 0-9 . _ -, up to 64", "rank": "a whole number 0-10",
                       "count": "a whole number", "date": "YYYY-MM-DD", "hex8": "8 hex digits", "sha": "64 hex digits",
                       "url": "an absolute http(s) link", "format": "/".join(FORMATS), "section": "/".join(SECTIONS),
                       "sha1": "40 hex digits", "fatx": "a file name the console can use (42 characters at most)"}.get(t, t)))
            continue
        out[k] = v
    if out.get("id") and os.path.splitext(fname)[0] != out["id"]:
        warn.append("the file is %s but the id is %s (fine, but easy to mix up)" % (fname, out["id"]))
    kind = out.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(out.get("section"), "game")
    if out.get("package_type") == "raw" and kind == "title_update":
        out["package_type"] = "raw_tu"
    if out.get("package_type") == "raw_tu":           # 2.2: one title update file, installed by the store itself
        if out.get("kind") not in (None, "title_update"):
            bad.append("package_type raw_tu: only for kind title_update")
        kind = out["kind"] = "title_update"
        if "tu_file" not in out:
            warn.append("no tu_file: the console names it tu<version>_00000000 (fine for most; cache updates named TU_... need their name)")
        if out.pop("install_path", None):
            warn.append("install_path: a raw_tu goes to its game's 000B0000 folder (or Hdd1:\\Cache), left out")
    elif "tu_file" in out:
        warn.append("tu_file: only used by package_type raw_tu, left out")
        out.pop("tu_file")
    if kind not in ("game", "homebrew") and "title_id" not in out:
        bad.append("title_id: required for a %s" % kind)
    if "sha256" not in out and "sha1" not in out:      # 2.9: optional for every kind (ports and patches too)
        warn.append("no sha256 or sha1: the download can't be checked")
    if "size_bytes" not in out:
        warn.append("no size_bytes: the free-space check before a download is skipped for it")
    if "needs_tu" in out and "needs_title_id" not in out:
        bad.append("needs_tu: needs needs_title_id too")
    if "added_date" not in out:
        warn.append("no added_date: it sorts last under Newest added")
    return out, bad, warn


def live_art_index(raw):
    """2.3: every id's pictures in raw_art, from one listing -> {id: live_art_files(...)}"""
    idx = {}
    if os.path.isdir(raw):
        for n in os.listdir(raw):
            m = re.match(r"^(.+?)[_-](cover|boxart|box|banner|hero|shot|screenshot)(\d*)$", os.path.splitext(n)[0], re.I)
            if m and os.path.splitext(n)[1].lower() in IMG_EXT:
                idx.setdefault(m.group(1).lower(), None)
    return {i: live_art_files(raw, i) for i in idx}


def live_art_files(raw, iid):
    """-> {"cover": path, "banner": path, "shots": [paths in order]}"""
    found = {"cover": None, "banner": None, "shots": []}
    if not os.path.isdir(raw):
        return found
    shots = []
    for n in sorted(os.listdir(raw)):
        b, x = os.path.splitext(n)
        if x.lower() not in IMG_EXT:
            continue
        m = re.match(r"^(.+?)[_-](cover|boxart|box|banner|hero|shot|screenshot)(\d*)$", b, re.I)
        if not m or m.group(1).lower() != iid:
            continue
        what = m.group(2).lower()
        p = os.path.join(raw, n)
        if what in ("cover", "boxart", "box"):
            found["cover"] = found["cover"] or p
        elif what in ("banner", "hero"):
            found["banner"] = found["banner"] or p
        else:
            shots.append((int(m.group(3) or 0), n, p))
    found["shots"] = [p for _, _, p in sorted(shots)][:MAX_SHOTS]
    return found


def community_files(folder):
    """2.7: one community_art folder -> {"cover", "banner", "shots", "credit"}"""
    found = {"cover": None, "banner": None, "shots": [], "credit": None}
    shots = []
    for nm in sorted(os.listdir(folder)):
        p = os.path.join(folder, nm)
        if not os.path.isfile(p):
            continue
        b, ext = os.path.splitext(nm)
        if ext.lower() in IMG_EXT:
            m = re.match(r"^(cover|boxart|box|front|banner|hero|shot|screenshot)[_-]?(\d*)$", b, re.I)
            if not m:
                continue
            what = m.group(1).lower()
            if what in ("cover", "boxart", "box", "front"):
                found["cover"] = found["cover"] or p
            elif what in ("banner", "hero"):
                found["banner"] = found["banner"] or p
            else:
                shots.append((int(m.group(2) or 0), nm, p))
        elif nm.lower() in ("credit.txt", "credits.txt", "artist.txt"):
            try:
                with open(p, encoding="utf-8-sig", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            found["credit"] = line.encode("utf-8")[:64].decode("utf-8", "ignore").strip()
                            break
            except OSError:
                pass
    found["shots"] = [p for _, _, p in sorted(shots)][:MAX_SHOTS]
    return found


def community_index(repo):
    """2.7: every folder in community_art -> {name (lower case): community_files(...)}"""
    root = os.path.join(repo, COMMUNITY)
    idx = {}
    if not os.path.isdir(root):
        return idx
    for nm in sorted(os.listdir(root)):
        p = os.path.join(root, nm)
        if os.path.isdir(p) and not nm.startswith("."):
            f = community_files(p)
            if f["cover"] or f["banner"] or f["shots"]:
                idx[nm.lower()] = f
    return idx


def same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def live_hd(src, dst):
    """2.7: the cover at full size for the console's Download Artwork: a whole case wrap (wider than 1.2:1) at
    900x600 (Aurora's cover size), a front cover HD_COVER_H pixels tall (never enlarged); baseline JPEG"""
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (10, 15, 30, 255))
            bg.alpha_composite(im)
            im = bg
        im = im.convert("RGB")
        w, h = im.size
        if w > h * 1.2:
            im = im.resize((900, 600), Image.LANCZOS)
        elif h > HD_COVER_H:
            im = im.resize((max(1, round(w * HD_COVER_H / h)), HD_COVER_H), Image.LANCZOS)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        im.save(dst, "JPEG", quality=90, progressive=False, optimize=True, subsampling="4:2:0")
    return os.path.getsize(dst)


def live_picture(src, dst, size):
    """center-crop to the shape, resize, save as a baseline (not progressive) JPEG; -> bytes written"""
    from PIL import Image
    with Image.open(src) as im:
        return live_save(im, dst, size)


def live_save(im, dst, size):
    from PIL import Image, ImageOps
    if True:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (10, 15, 30, 255))
            bg.alpha_composite(im)
            im = bg
        im = im.convert("RGB")
        w, h = im.size
        tw_, th_ = size
        if size == COVER and w > h * 1.2:      # a full case wrap (back | spine | front): the front is the right 129 of 273 mm
            fw = min(w, int(round(h * 129.0 / 183.0)))
            im = im.crop((w - fw, 0, w, h))
            w, h = im.size
        if w * th_ > tw_ * h:               # too wide: crop the sides
            nw = h * tw_ // th_
            im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        else:                                # too tall: crop top and bottom
            nh = w * th_ // tw_
            im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
        im = im.resize(size, Image.LANCZOS)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        im.save(dst, "JPEG", quality=90 if size != SHOT else 88, progressive=False, optimize=True, subsampling="4:2:0")
    return os.path.getsize(dst)


UNITY = "http://xboxunity.net/Resources/Lib/"
UNITY_ASSETS = "http://assets.xboxunity.net/web/Covers/"   # 2.6: where Cover.php's pictures live: <TID>/<CoverID>/Cover.jpg


def fix_location(loc, base):
    """2.6: a redirect target read the way browsers read it (the WHATWG URL rules for http/https). XboxUnity's site
    moved to https, and Cover.php then answers with a target like "http:\\assets.xboxunity.net\\web\\..." or
    "http:/assets..." - fine in a browser, "no host given" in Python. Backslashes count as slashes; with a scheme other
    than the page's, any number of slashes may come before the host."""
    loc = "".join(ch for ch in loc.strip() if ch not in "\t\r\n")
    m = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*):(.*)$", loc)
    bscheme = urllib.parse.urlsplit(base).scheme.lower()
    if not m:
        return loc.replace("\\", "/") if bscheme in ("http", "https") else loc
    scheme, rest = m.group(1).lower(), m.group(2)
    if scheme not in ("http", "https"):
        return loc
    rest = rest.replace("\\", "/")
    if scheme == bscheme and not rest.startswith("//"):
        return rest                                   # same scheme, no "//": a path on the same site
    return scheme + "://" + rest.lstrip("/")


class FixRedirect(urllib.request.HTTPRedirectHandler):
    """2.6: follow XboxUnity's redirects as a browser would (see fix_location)"""

    def http_error_302(self, req, fp, code, msg, headers):
        for k in ("location", "uri"):
            if k in headers:
                fixed = fix_location(headers[k], req.full_url)
                if fixed != headers[k]:
                    del headers[k]
                    headers[k] = fixed
                break
        return urllib.request.HTTPRedirectHandler.http_error_302(self, req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_302

    def http_error_308(self, req, fp, code, msg, headers):
        return self.http_error_302(req, fp, code, msg, headers)


UNITY_OPENER = urllib.request.build_opener(FixRedirect)


def unity_assets_for(a):
    """the picture server: XboxUnity's own, or - for a stand-in given with --unity-base - the same host"""
    if getattr(a, "unity_assets", None):
        return a.unity_assets
    if getattr(a, "unity_base", UNITY) == UNITY:
        return UNITY_ASSETS
    return urllib.parse.urljoin(a.unity_base, "/web/Covers/")


def is_conn_error(x):
    """2.6: a dropped or refused connection or a timeout (worth retrying, and counted towards "XboxUnity is down"),
    not an address problem like "no host given" (which retrying never fixes)"""
    if isinstance(x, urllib.error.HTTPError):
        return False
    if isinstance(x, urllib.error.URLError):
        return isinstance(x.reason, OSError)
    return isinstance(x, OSError)

UNITY_RETRY_DAYS = 30
COVER_DEADLINE = float(os.environ.get("ARTEMIS_COVER_DEADLINE", "25"))   # 2.5: seconds one cover request may take in all
COVER_STOP_BUILD = 3       # 2.5: failed cover lookups in a row before build.bat stops asking XboxUnity
COVER_STOP_PULL = 8        # 2.5: ... before pull_tus / pull_all_tus stop asking for covers
NONE_V = 2                 # 2.5: "no cover" records written by 2.4 and older can't be trusted (an error could be saved
                           #      as one), so they are asked again once


def none_fresh(c, refresh):
    """2.5: a "no cover on XboxUnity" record that still holds: made by 2.5 or later, under 30 days old"""
    import datetime
    if refresh or not c or c.get("result") != "none" or c.get("v", 1) < NONE_V:
        return False
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(c.get("when", "1970-01-01"))).days < UNITY_RETRY_DAYS
    except ValueError:
        return False


def none_record():
    import datetime
    return {"result": "none", "when": datetime.date.today().isoformat(), "v": NONE_V}


def read_capped(r, limit, deadline):
    """2.5: a response body, at most `limit` bytes, giving up once `deadline` (time.monotonic) has passed"""
    out = bytearray()
    while len(out) < limit:
        if deadline and time.monotonic() > deadline:
            raise TimeoutError("took longer than %d s" % COVER_DEADLINE)
        n = min(64 << 10, limit - len(out))
        b = r.read1(n) if hasattr(r, "read1") else r.read(n)    # read1: whatever has arrived, so a trickle can't hold us
        if not b:
            break
        out += b
    return bytes(out)


def unity_get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Referer": "http://xboxunity.net/"})
    with UNITY_OPENER.open(req, timeout=timeout) as r:                                   # 2.6: browser-style redirects
        return r.status, read_capped(r, 4 << 20, time.monotonic() + COVER_DEADLINE)      # 2.5: a whole-request limit too


def unity_cover(tid, base, timeout, assets=UNITY_ASSETS):
    """-> (image bytes or None, why). CoverInfo.php lists the covers; Cover.php serves one by its id.
    The title-ID form of Cover.php is tried last.
    2.5: why is "ok", "none" (XboxUnity answered properly and has no cover), "unreachable: ..." (no connection) or
    "error: ..." (an HTTP error, a timeout, a cover it lists that won't download) - only "none" is ever remembered."""
    from PIL import Image
    import io
    urls = []
    try:
        st, body = unity_get(base + "CoverInfo.php?titleid=" + tid, timeout)
        covers = (json.loads(body.decode("utf-8", "replace") or "{}") or {}).get("Covers") or []
    except urllib.error.HTTPError as x:
        return None, "error: CoverInfo.php answered %d" % x.code
    except (urllib.error.URLError, OSError) as x:
        return None, "unreachable: " + str(getattr(x, "reason", x))
    except ValueError:
        return None, "error: CoverInfo.php didn't answer with a cover list"
    covers = sorted(covers, key=lambda c: str(c.get("UploadedDate") or ""), reverse=True)
    covers = sorted(covers, key=lambda c: (str(c.get("Official")) != "1", -int(c.get("Rating") or 0) if str(c.get("Rating") or "0").isdigit() else 0))
    for c in covers[:3]:
        cid = str(c.get("CoverID") or "")
        if cid.isdigit():                         # 2.6: straight from the picture server, then Cover.php (which redirects there)
            urls += [assets + "%s/%s/Cover.jpg" % (tid.upper(), cid), base + "Cover.php?size=large&cid=" + cid]
    urls += [base + "Cover.php?tid=%s&size=large" % tid, base + "Cover.php?tid=" + tid]
    trouble = None
    for u in urls:
        try:
            st, body = unity_get(u, timeout)
        except urllib.error.HTTPError as x:
            trouble = trouble or "Cover.php answered %d" % x.code
            continue
        except (urllib.error.URLError, OSError) as x:            # timeouts included
            trouble = trouble or "%s: %s" % ("the picture server" if u.startswith(assets) else "Cover.php", getattr(x, "reason", x))
            if not is_conn_error(x) or (len(urls) > 2 and u == urls[0]):
                continue                                           # an address problem: the next way may work
            break                                                  # one slow download is enough: don't wait on the rest
        try:
            with Image.open(io.BytesIO(body)) as im:
                im.load()
                if im.size[0] >= 64 and im.size[1] >= 64:
                    return body, "ok"
        except Exception:                                          # noqa: BLE001 - not a picture (XboxUnity's "none" is empty)
            continue
    if covers:
        return None, "error: the cover%s CoverInfo.php lists didn't download (%s)" % ("" if len(covers) == 1 else "s", trouble or "not a picture")
    if trouble:
        return None, "error: " + trouble
    return None, "none"


def unity_fetch_cover(raw, iid, tid, cache, a, stats, dst=None):
    """one cover from XboxUnity into raw_art/<id>_cover.jpg; each title ID is asked once per build,
    and a title with no cover there is remembered (asked again after 30 days, or with --refresh-unity).
    2.5: only a proper "no cover" answer is remembered; after COVER_STOP_BUILD failed lookups in a row the build stops
    asking XboxUnity (nothing is remembered as missing, so the next build asks again)."""
    import io
    from PIL import Image
    mem = stats["mem"]
    if tid in mem:
        body = mem[tid]
    else:
        if none_fresh(cache.get(tid), a.refresh_unity):
            stats["none_tids"].add(tid)
            mem[tid] = None
            return False
        body, why = unity_cover(tid, a.unity_base, min(a.timeout, 15), unity_assets_for(a))
        time.sleep(0.2)                           # gently: one title at a time
        if body is None and why != "none":
            mem[tid] = None                       # not again this build - but not remembered either
            stats["err_row"] = stats.get("err_row", 0) + 1
            if why.startswith("unreachable"):
                stats["unreachable"] += 1
                stats["why"] = why
            elif stats["err_row"] >= COVER_STOP_BUILD:
                stats["unreachable"] = max(stats["unreachable"], 2)
                stats["why"] = why
                stats["errors"] = True
            stats["failed"] = stats.get("failed", 0) + 1
            return False
        stats["err_row"] = 0
        mem[tid] = body
        if body is None:
            cache[tid] = none_record()
            stats["none_tids"].add(tid)
    if body is None:
        return False
    os.makedirs(raw, exist_ok=True)
    dst = dst or os.path.join(raw, iid + "_cover.jpg")
    if body[:3] == b"\xff\xd8\xff":
        with open(dst, "wb") as f:
            f.write(body)
    else:
        with Image.open(io.BytesIO(body)) as im:
            im.convert("RGB").save(dst, "JPEG", quality=95, progressive=False)
    cache.pop(tid, None)
    stats["fetched"] += 1
    return True


SECTION_LABEL = {"ports": "PORT", "og_xbox": "ORIGINAL XBOX", "xbox360": "XBOX 360", "homebrew": "HOMEBREW"}
KIND_LABEL = {"port": "PORT", "patch": "PATCH", "homebrew": "HOMEBREW", "title_update": "TITLE UPDATE", "dlc": "DLC"}


def night_font(repo, bold, size):
    from PIL import ImageFont
    name = "Outfit-Bold.ttf" if bold else "Outfit-Regular.ttf"
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(repo, "fonts"), os.path.join(here, "fonts"), os.path.join(here, "..", "app", "fonts")):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def night_hunt_cover(repo, it):
    """a placeholder box art in the store's Night Hunt look: night sky, moon, mountains, the title"""
    import random
    from PIL import Image, ImageDraw
    W, H = 480, 680
    im = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(im)
    for y in range(H):                            # sky: #16224A at the top to #0A0F1E at the bottom
        t = y / (H - 1)
        px.line([(0, y), (W, y)], fill=(int(22 + (10 - 22) * t), int(34 + (15 - 34) * t), int(74 + (30 - 74) * t)))
    rnd = random.Random(hashlib.sha256(it["id"].encode()).digest())
    for _ in range(26):                           # stars, the same for the same id
        x, y, r = rnd.randrange(12, W - 12), rnd.randrange(12, 330), rnd.choice((1, 1, 1, 2))
        px.ellipse([x - r, y - r, x + r, y + r], fill=(200, 208, 232))
    moon = Image.new("L", (W, H), 0)              # crescent: a disc minus an offset disc
    md = ImageDraw.Draw(moon)
    mx, my, mr = 352, 150, 62
    md.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=255)
    md.ellipse([mx - mr + 34, my - mr - 22, mx + mr + 34, my + mr - 22], fill=0)
    im.paste((94, 100, 128), (0, 0), moon)
    px.polygon([(0, 430), (70, 350), (130, 400), (210, 300), (300, 410), (370, 340), (480, 420), (480, 520), (0, 520)], fill=(24, 34, 66))
    px.polygon([(0, 470), (90, 390), (160, 450), (250, 370), (330, 455), (420, 395), (480, 440), (480, 680), (0, 680)], fill=(11, 18, 38))
    kind = it.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(it.get("section"), "game")
    label = KIND_LABEL.get(kind) or SECTION_LABEL.get(it.get("section"), "XBOX 360")
    f = night_font(repo, True, 19)
    x = 34
    widths = [px.textlength(ch, font=f) for ch in label]
    cw = int(sum(widths) + 3 * (len(label) - 1)) + 28
    px.rounded_rectangle([28, 30, 28 + cw, 66], radius=7, outline=(94, 234, 212), width=2, fill=(10, 15, 30))
    for ch, w in zip(label, widths):              # letter-spaced, like the store's chips
        px.text((x + 8, 37), ch, font=f, fill=(94, 234, 212))
        x += w + 3
    title = str(it.get("title") or it["id"])
    for size in (46, 42, 38, 34, 30, 27, 24):     # the biggest size that fits in 3 lines
        ft = night_font(repo, True, size)
        words, lines, cur = title.split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if px.textlength(t, font=ft) <= W - 64:
                cur = t
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) <= 3 and all(px.textlength(l, font=ft) <= W - 64 for l in lines):
            break
    lines = lines[:3]
    y = 600 - len(lines) * int(size * 1.12)
    for l in lines:
        px.text((32, y), l, font=ft, fill=(255, 255, 255))
        y += int(size * 1.12)
    px.text((32, 628), "ARTEMIS 360", font=night_font(repo, True, 16), fill=(90, 100, 128))
    return im


GITHUB_FILE_MAX = 100 << 20       # GitHub refuses a pushed file over 100 MiB
PACK_MAX_MB = 95.0                 # 2.13: art_pack.zip stops here, some room under GitHub's limit


def pack_pick(art, items, cap):
    """2.13: the pictures art_pack.zip holds, most seen first, while the stored zip stays at or under cap bytes
    (None: no cap). Returns (picked, left_out); left-out pictures stay in art/ and load one by one on the console."""
    kind = {it.get("id"): it.get("kind") for it in items}

    def rank(e):
        rel = e[0]
        if rel.startswith("art/titles/"):
            return 3                                  # the games' covers title updates use (--pack-title-covers)
        base = rel[4:]
        if base.endswith("_banner.jpg"):
            return 0                                  # Discover's banners
        iid = base[:-len("_cover.jpg")] if base.endswith("_cover.jpg") else base
        return 2 if kind.get(iid) in ("title_update", "dlc") else 1
    picked, left, total = [], [], 22                  # 22: the end-of-directory record
    for i in sorted(range(len(art)), key=lambda k: (rank(art[k]), k)):
        rel, src = art[i]
        n = len(rel.encode("utf-8"))
        cost = 30 + n + os.path.getsize(src) + 46 + n  # stored entry: local header + data + central directory record
        if cap is None or total + cost <= cap:
            picked.append(art[i])
            total += cost
        else:
            left.append(art[i])
    return picked, left


def live_zip(path, files):
    """a zip that's byte-identical when the pictures are: sorted names, fixed dates, stored (JPEG is packed already)"""
    import zipfile
    tmp = path + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for arc, src in sorted(files):
            zi = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zi.external_attr = 0o644 << 16
            with open(src, "rb") as f:
                z.writestr(zi, f.read())
    os.replace(tmp, path)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ 2.14: categories, region labels, best sellers
CATEGORIES = ("Action", "Adventure", "Horror", "Platformer", "Racing", "RPG", "Shooter", "Sports", "Tools & apps")
CATEGORY_ALIAS = {"rpg": "RPG", "rpgs": "RPG", "role playing": "RPG", "roleplaying": "RPG", "tools": "Tools & apps",
                  "apps": "Tools & apps", "tools and apps": "Tools & apps", "app": "Tools & apps", "tool": "Tools & apps",
                  "shooters": "Shooter", "platformers": "Platformer", "platform": "Platformer", "sport": "Sports"}
# the store-style labels the import tools wrote before 2.14 - not a choice anyone made, so 2.14 replaces them
# (the old label moves to "collection"); any other category in an entry is kept as it is
LEGACY_CATEGORIES = {"indie", "indie games", "arcade", "xbla", "xblig", "games", "game", "demos", "demo", "trials",
                     "trial", "games on demand", "god", "retail", "other", "misc", "uncategorized", "uncategorised", "none"}
GENRE_CACHE = ".genre_cache.json"
GENRES_TXT = "genres.txt"
REGIONS_TXT = "regions.txt"
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_PAGES = ("List of Xbox 360 games (A\u2013L)", "List of Xbox 360 games (M\u2013Z)")
WIKI_DAYS = 30                 # the Wikipedia lists are asked for again after this many days (or --refresh-genres)
HEADER_RETRY_DAYS = 14         # a disc header that couldn't be read is tried again after this many days
REGION_MAX = 16                # the store drops an item whose "region" is longer (bytes)
LANG_MAX = 96

# the user's own franchise picks: before the Wikipedia genres (genres.txt and an entry's own category still win)
FRANCHISES = (
    ("Shooter", ("call of duty", "halo", "battlefield", "gears of war", "gears", "bioshock")),
    ("Racing", ("forza", "dirt", "burnout", "need for speed")),
    ("Horror", ("resident evil", "dead space", "silent hill", "alan wake")),
    ("Sports", ("fifa", "madden", "nba", "wwe", "skate")),
    ("RPG", ("skyrim", "fallout", "mass effect", "dark souls", "final fantasy")),
    ("Platformer", ("sonic", "rayman", "banjo", "lego")),
    ("Adventure", ("assassins creed", "tomb raider", "grand theft auto", "gta", "red dead")),
)
# a Wikipedia genre -> category. Order = priority when a game has several genres ("First-person shooter, survival
# horror" is Horror; "Action-adventure, platformer" is Platformer). A trailing * matches the start of a word.
GENRE_RULES = (
    ("Tools & apps", ("application", "utility", "media player", "non game", "app")),
    ("Horror", ("horror",)),
    ("Shooter", ("shooter", "shoot em up", "shmup", "bullet hell", "light gun", "combat flight", "flight combat",
                 "tank", "mecha", "gun")),
    ("Racing", ("racing", "racer", "driving", "kart", "vehicular combat")),
    ("Sports", ("sport*", "hunting", "fishing", "baseball", "basketball", "football", "soccer", "golf", "tennis",
                "bowling", "rugby", "boxing", "wrestling", "skateboard*", "snowboard*", "skiing", "hockey", "cricket",
                "olympic*", "fitness", "exercise", "billiards", "darts", "volleyball", "surfing", "cycling", "mma")),
    ("RPG", ("role playing", "roleplaying", "rpg", "jrpg", "dungeon crawl*", "roguelike", "mmo*")),
    ("Platformer", ("platform*", "metroidvania")),
    ("Adventure", ("adventure", "open world", "stealth", "visual novel", "point and click", "interactive movie",
                   "interactive fiction", "dating sim")),
)
# words in a title, for games no list knows (mostly indie games) - after the Wikipedia genres
TITLE_WORDS = (
    ("Tools & apps", ("massage", "massager", "vibrat*", "viewer", "visualizer", "visualiser", "calculator", "clock",
                      "timer", "stopwatch", "countdown", "screensaver", "metronome", "tuner", "browser", "slideshow",
                      "media player", "music player", "video player", "soundboard", "flashlight")),
    ("Horror", ("horror", "scary", "haunted", "haunt", "nightmare", "creepy", "terror", "zombie", "zombies",
                "slender", "asylum")),
    ("Shooter", ("shooter", "shoot", "shooting", "shootout", "sniper", "gun", "guns", "gunner", "blaster", "invaders",
                 "shmup", "bullet", "bullets", "fps", "gunship", "tank", "tanks")),
    ("Racing", ("racing", "racer", "racers", "race", "rally", "kart", "karts", "drift", "derby", "motocross",
                "speedway", "grand prix", "rc")),
    ("Sports", ("soccer", "football", "futbol", "golf", "minigolf", "mini golf", "basketball", "baseball", "tennis",
                "bowling", "volleyball", "hockey", "boxing", "fishing", "hunting", "skate", "skateboard*",
                "snowboard*", "ski", "skiing", "pool", "billiards", "darts", "cricket", "rugby", "wrestling",
                "ping pong", "table tennis", "sports", "sport", "fitness", "workout", "yoga", "dodgeball",
                "beer pong", "nfl", "nhl", "mlb", "ufc")),
    ("RPG", ("rpg", "jrpg", "dungeon", "dungeons", "quest", "rogue", "roguelike")),
    ("Platformer", ("platformer", "platform", "jump", "jumper", "jumping")),
    ("Adventure", ("adventure", "adventures", "explorer", "escape", "mystery", "detective", "journey", "treasure")),
)
# curated best sellers, matched by title ID (both lists checked against Wikipedia's best-selling lists, Jan 2027).
# Original Xbox games also count under their Xbox 360 "Xbox Originals" title ID (Splinter Cell 555308DA, Fable 4D530854).
BESTSELLERS = (
    ("Xbox 360", (
        (1, "Kinect Adventures!", ("4D5308ED",)),
        (2, "Grand Theft Auto V", ("545408A7",)),
        (3, "Minecraft: Xbox 360 Edition", ("584111F7", "58411437")),
        (4, "Call of Duty: Black Ops", ("41560855",)),
        (5, "Call of Duty: Modern Warfare 3", ("415608CB",)),
        (6, "Call of Duty: Black Ops II", ("415608C3",)),
        (7, "Halo 3", ("4D5307E6",)),
        (8, "The Elder Scrolls V: Skyrim", ("425307E6",)),
        (9, "Gears of War", ("4D5307D5",)),
        (10, "Halo: Reach", ("4D53085B",)))),
    ("Original Xbox", (
        (1, "Halo 2", ("4D530064",)),
        (2, "Halo: Combat Evolved", ("4D530004",)),
        (3, "Tom Clancy's Splinter Cell", ("5553000C", "555308DA")),
        (4, "Grand Theft Auto: San Andreas", ("54540082",)),
        (5, "Grand Theft Auto: Vice City", ("5454000F",)),
        (6, "Fable", ("4D53000D", "4D530854")),
        (7, "Project Gotham Racing", ("4D530003",)),
        (8, "Star Wars: Knights of the Old Republic", ("4C410003",)),
        (9, "Grand Theft Auto III", ("5454000E",)),
        (10, "Need for Speed: Underground 2", ("4541005A",)))),
)
REGION_WORDS = {   # regions.txt / Redump region names -> a short code
    "usa": "usa", "us": "usa", "america": "usa", "north america": "usa", "canada": "usa", "ntsc u": "usa",
    "ntsc": "usa", "latin america": "usa", "mexico": "usa", "brazil": "usa",
    "europe": "eu", "pal": "eu", "uk": "eu", "united kingdom": "eu", "germany": "eu", "france": "eu", "spain": "eu",
    "italy": "eu", "netherlands": "eu", "sweden": "eu", "scandinavia": "eu", "australia": "eu", "poland": "eu",
    "russia": "eu", "portugal": "eu", "greece": "eu", "austria": "eu", "switzerland": "eu", "belgium": "eu",
    "denmark": "eu", "finland": "eu", "norway": "eu", "ireland": "eu", "new zealand": "eu",
    "japan": "jp", "ntsc j": "jp", "asia": "asia", "taiwan": "asia", "china": "asia", "hong kong": "asia",
    "singapore": "asia", "korea": "kr", "south korea": "kr",
    "world": "world", "region free": "world", "regionfree": "world", "all": "world",
}
REGION_LABEL = {"usa": "USA \u00b7 NTSC-U", "eu": "Europe \u00b7 PAL", "jp": "Japan \u00b7 NTSC-J",
                "asia": "Asia \u00b7 NTSC-J", "kr": "Korea \u00b7 NTSC-J", "world": "Region Free"}
REGION_SHORT = {"usa": "USA", "eu": "Europe", "jp": "Japan", "asia": "Asia", "kr": "Korea"}
LANG_CODES = {"en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "ja": "Japanese",
              "ko": "Korean", "zh": "Chinese", "pt": "Portuguese", "pl": "Polish", "ru": "Russian", "nl": "Dutch",
              "sv": "Swedish", "no": "Norwegian", "da": "Danish", "fi": "Finnish", "cs": "Czech", "hu": "Hungarian",
              "tr": "Turkish", "ar": "Arabic", "el": "Greek", "he": "Hebrew"}
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
EDITION_TAIL = re.compile(r"\s+(?:(?:game of the year|goty|complete|ultimate|special|limited|collectors|deluxe|gold|"
                          r"definitive|anniversary|platinum|premium|standard|enhanced|legendary)(?:\s+edition)?|"
                          r"edition|classics|platinum hits)$")
KEY_PREFIX = re.compile(r"^(?:tom clancys|sid meiers|disneys|disney pixars|disney pixar|disney|marvels|marvel|peter jacksons|"
                        r"james camerons|clive barkers|shaun whites|tony hawks) ")
JP_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]")
KR_SCRIPT = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")


def gkey(s):
    """2.14: a title as a lookup key - no accents, marks or punctuation, & -> and, no leading "the"
    ("The Elder Scrolls V: Skyrim" and "Elder Scrolls V Skyrim" give the same key)"""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[\u2122\u00ae\u00a9]|\((?:tm|r|c)\)", " ", s)
    s = s.replace("&", " and ").replace("'", "").replace("\u2019", "").replace("`", "")
    s = re.sub(r"[^0-9a-z\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+", " ", s).strip()
    return s[4:] if s.startswith("the ") else s


def gkeys(s):
    """2.14: the key, then looser ones: roman numerals as digits, no edition words at the end, no "Tom Clancy's"-style
    prefix - most exact first"""
    if "~" in str(s or ""):                          # "Crackdown ~ Riot Act": each name on its own too
        out = []
        for part in [s] + str(s).split("~"):
            out += [x for x in gkeys(part.replace("~", " ")) if x not in out]
        return out
    k = gkey(s)
    out = [k] if k else []
    t = k.split()
    r = " ".join(t[:1] + [ROMAN.get(w, w) for w in t[1:]])
    for x in (r, EDITION_TAIL.sub("", r), KEY_PREFIX.sub("", r), KEY_PREFIX.sub("", EDITION_TAIL.sub("", r))):
        x = x.strip()
        while True:
            y = EDITION_TAIL.sub("", x).strip()
            if y == x:
                break
            x = y
        if x and x not in out:
            out.append(x)
    return out


def _words_re(words):
    bits = []
    for w in words:
        w = gkey(w) if not w.endswith("*") else gkey(w[:-1]) + "*"
        if w.endswith("*"):
            bits.append(r"\b" + re.escape(w[:-1]).replace(r"\ ", r"\s+") + r"\w*")
        else:
            bits.append(r"\b" + re.escape(w).replace(r"\ ", r"\s+") + r"(?:s|es)?\b")
    return re.compile("|".join(bits))


_FRANCHISE_RE = [(c, re.compile("|".join(r"\b" + re.escape(gkey(w)).replace(r"\ ", r"\s+") + r"\b" for w in ws)))
                 for c, ws in FRANCHISES]
_GENRE_RE = [(c, _words_re(ws)) for c, ws in GENRE_RULES]
_TITLE_RE = [(c, _words_re(ws)) for c, ws in TITLE_WORDS]


def genre_category(genres):
    """2.14: Wikipedia's genre names for a game -> one of the 9 categories (Action when nothing closer fits)"""
    found = set()
    for g in genres:
        g = gkey(g.replace("-", " ").replace("/", " "))
        for c, rx in _GENRE_RE:
            if rx.search(g):
                found.add(c)
    for c, _ in _GENRE_RE:
        if c in found:
            return c
    return "Action"


def franchise_category(title):
    k = gkey(title)
    for c, rx in _FRANCHISE_RE:
        if rx.search(k):
            return c
    return None


def title_word_category(title):
    k = gkey(title)
    for c, rx in _TITLE_RE:
        if rx.search(k):
            return c
    return None


def category_name(s):
    """"rpg", "Tools and apps", "SHOOTER" -> the store's spelling, or None"""
    k = re.sub(r"\s+", " ", str(s or "").strip().lower().replace("&", "and"))
    for c in CATEGORIES:
        if k == c.lower().replace("&", "and"):
            return c
    return CATEGORY_ALIAS.get(k)


# ---- Wikipedia: the Xbox 360 game lists carry a Genre(s) column (XboxUnity has no genre field)
def _wiki_plain(s, br=", "):
    s = re.sub(r"<ref[^>]*/>", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<br\s*/?>", br, s, flags=re.I)
    s = re.sub(r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\[\]|]*)\]\]", r"\1", s)

    def tpl(m):
        parts = m.group(1).split("|")
        name = parts[0].strip().lower()
        args = [p for p in parts[1:] if "=" not in p.split("|")[0]]
        if name in ("hlist", "flatlist", "ubl", "unbulleted list", "plainlist", "plain list"):
            return ", ".join(a.strip() for a in args if a.strip())
        if name in ("sort", "sortname", "nowrap", "nobr", "vgy", "lang", "nihongo", "nihongo2") and args:
            return args[-1] if name in ("sort", "sortname") else args[0] if name != "lang" else args[-1]
        if name == "abbr" and args:
            return args[0]
        return ""
    for _ in range(6):
        t = re.sub(r"\{\{([^{}]*)\}\}", tpl, s)
        if t == s:
            break
        s = t
    s = re.sub(r"<[^>]+>", "", s).replace("&nbsp;", " ").replace("&amp;", "&")
    s = s.replace("'''", "").replace("''", "")
    return re.sub(r"\s+", " ", s).strip(" ,")


def _wiki_cells(line):
    """a table line ("| a || b" / "!x | y") -> its cells' texts (attributes before a lone | dropped)"""
    body = line[1:]
    cells, cur, depth, i = [], "", 0, 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("[[", "{{"):
            depth += 1
            cur += two
            i += 2
            continue
        if two in ("]]", "}}"):
            depth = max(0, depth - 1)
            cur += two
            i += 2
            continue
        if depth == 0 and two in ("||", "!!"):
            cells.append(cur)
            cur = ""
            i += 2
            continue
        cur += body[i]
        i += 1
    cells.append(cur)
    out = []
    for c in cells:
        depth, cut = 0, -1
        for k in range(len(c)):
            if c[k:k + 2] in ("[[", "{{"):
                depth += 1
            elif c[k:k + 2] in ("]]", "}}"):
                depth = max(0, depth - 1)
            elif depth == 0 and c[k] == "|" and c[k:k + 2] != "||" and (k == 0 or c[k - 1] != "|"):
                cut = k
                break
        if cut >= 0 and "=" in c[:cut] and "[[" not in c[:cut] and "''" not in c[:cut]:
            c = c[cut + 1:]
        out.append(c)
    return out


def wiki_genres(text):
    """2.14: a Wikipedia list page's wikitext -> {title: [genre, ...]} from every table with a Title and a Genre column"""
    out = {}
    for tbl in re.findall(r"\{\|.*?\n\|\}", text, flags=re.S):
        rows = re.split(r"\n\|-[^\n]*", tbl)
        ti = gi = None
        for row in rows:
            cells = []
            for line in row.split("\n"):
                if line.startswith(("{|", "|}", "|+")):
                    continue
                if line.startswith(("|", "!")):
                    hdr = line.startswith("!")
                    cells.extend((hdr, c) for c in _wiki_cells(line))
                elif cells and line.strip():
                    cells[-1] = (cells[-1][0], cells[-1][1] + "\n" + line)
            if not cells:
                continue
            if gi is None:
                if all(h for h, _ in cells):
                    names = [_wiki_plain(c).lower() for _, c in cells]
                    t = [k for k, n in enumerate(names) if n.startswith("title")]
                    g = [k for k, n in enumerate(names) if n.startswith("genre")]
                    if t and g:
                        ti, gi = t[0], g[0]
                continue
            if all(h for h, _ in cells) or len(cells) <= max(ti, gi):
                continue
            title = _wiki_plain(cells[ti][1], " ")
            genre = _wiki_plain(cells[gi][1])
            if title and genre:
                gl = [x.strip() for x in re.split(r"\s*[,;/\n]\s*", genre) if x.strip()]
                out.setdefault(title, gl)
    return out


def wiki_fetch(page, timeout):
    import gzip
    q = urllib.parse.urlencode({"action": "parse", "page": page, "prop": "wikitext", "format": "json",
                                "formatversion": "2", "redirects": "1"})
    req = urllib.request.Request(WIKI_API + "?" + q, headers={
        "User-Agent": UA + " (https://github.com/VEXN0IR/Artemis360-Catalog; catalog genre lookup)",
        "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            body = gzip.decompress(body)
    j = json.loads(body.decode("utf-8"))
    if "parse" not in j:
        raise ValueError((j.get("error") or {}).get("info") or "no page")
    return j["parse"]["wikitext"]


# ---- disc headers: each copy's media ID, read with two small byte-range requests from its zip
GOD_MEMBER = re.compile(r"(?:^|/)([0-9A-Fa-f]{8})/([0-9A-Fa-f]{8})/([^/]+)$")


class _Stopper:
    def __init__(self):
        import threading
        self.stop = threading.Event()


def http_range(url, start, end, timeout):
    """bytes start..end of url (start < 0: the last -start bytes) -> (data, the file's size or None). Only a 206
    answer is read: a server that ignores Range would send the whole file."""
    rng = "bytes=%d" % start if start < 0 else "bytes=%d-%d" % (start, end)
    want = -start if start < 0 else end - start + 1
    with request(url, headers={"Range": rng}, timeout=timeout) as r:
        st = r.getcode()
        if st != 206:
            raise ValueError("the server doesn't answer byte ranges (HTTP %d)" % st)
        cr = r.headers.get("Content-Range") or ""
        data = r.read(want + 16)
    total = cr.rsplit("/", 1)[1].strip() if "/" in cr else ""
    return data, (int(total) if total.isdigit() else None)


def zip_members(url, timeout):
    """the central directory of a remote zip (zip64 too) -> [(name, method, csize, usize, offset, flags)]"""
    import struct
    for back in (24576, 131072):                    # a GOD zip's directory is a few KiB; a long zip comment needs more
        tail, total = http_range(url, -back, None, timeout)
        if total is None:
            raise ValueError("the server didn't say how big the file is")
        i = tail.rfind(b"PK\x05\x06")
        if (i >= 0 and i + 22 <= len(tail)) or len(tail) >= total:
            break
    base = total - len(tail)
    if i < 0 or i + 22 > len(tail):
        raise ValueError("not a zip (no end record in its last 128 KiB)")
    n_total, cd_size, cd_off = struct.unpack("<HII", tail[i + 10:i + 20])
    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or n_total == 0xFFFF:
        j = tail.rfind(b"PK\x06\x07", 0, i)
        if j < 0:
            raise ValueError("a zip64 zip without its locator")
        z64 = struct.unpack("<Q", tail[j + 8:j + 16])[0]
        rec = tail[z64 - base:z64 - base + 56] if z64 >= base else http_range(url, z64, z64 + 55, timeout)[0]
        if rec[:4] != b"PK\x06\x06":
            raise ValueError("a zip64 zip without its end record")
        n_total, cd_size, cd_off = struct.unpack("<QQQ", rec[32:56])
    if cd_size > (8 << 20):
        raise ValueError("the zip's directory is %d bytes" % cd_size)
    cd = tail[cd_off - base:cd_off - base + cd_size] if cd_off >= base else http_range(url, cd_off, cd_off + cd_size - 1, timeout)[0]
    out, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        (flags, method, csize, usize, nlen, elen, clen, loff) = (
            struct.unpack("<H", cd[p + 8:p + 10])[0], struct.unpack("<H", cd[p + 10:p + 12])[0],
            struct.unpack("<I", cd[p + 20:p + 24])[0], struct.unpack("<I", cd[p + 24:p + 28])[0],
            struct.unpack("<H", cd[p + 28:p + 30])[0], struct.unpack("<H", cd[p + 30:p + 32])[0],
            struct.unpack("<H", cd[p + 32:p + 34])[0], struct.unpack("<I", cd[p + 42:p + 46])[0])
        name = cd[p + 46:p + 46 + nlen]
        extra = cd[p + 46 + nlen:p + 46 + nlen + elen]
        if 0xFFFFFFFF in (csize, usize, loff):
            q = 0
            while q + 4 <= len(extra):
                hid, hlen = struct.unpack("<HH", extra[q:q + 4])
                if hid == 1:
                    body, k = extra[q + 4:q + 4 + hlen], 0
                    if usize == 0xFFFFFFFF:
                        usize, k = struct.unpack("<Q", body[k:k + 8])[0], k + 8
                    if csize == 0xFFFFFFFF:
                        csize, k = struct.unpack("<Q", body[k:k + 8])[0], k + 8
                    if loff == 0xFFFFFFFF:
                        loff, k = struct.unpack("<Q", body[k:k + 8])[0], k + 8
                    break
                q += 4 + hlen
        out.append((name.decode("utf-8" if flags & 0x800 else "cp437", "replace"), method, csize, usize, loff, flags))
        p += 46 + nlen + elen + clen
    return out


def read_disc_header(url, timeout):
    """2.14: a GOD / Xbox Originals / arcade zip's package header -> {media_id, version, base_version, disc, discs,
    type, title_id, name}. Raises ValueError with a plain reason when it can't."""
    import struct, zlib
    mem = zip_members(url, timeout)
    cand = []
    for name, method, csize, usize, loff, flags in mem:
        m = GOD_MEMBER.search(name.replace("\\", "/"))
        if m and ".data/" not in name.lower().replace("\\", "/") and 0x400 <= usize <= 0x100000:
            pref = {"00007000": 0, "00005000": 1, "000D0000": 2}.get(m.group(2).upper(), 3)
            cand.append((pref, name, method, csize, usize, loff, flags))
    if not cand:
        raise ValueError("no package header in the zip (not a Games on Demand / arcade layout)")
    cand.sort()
    _, name, method, csize, usize, loff, flags = cand[0]
    if flags & 1:
        raise ValueError("the zip is password-protected")
    if method not in (0, 8):
        raise ValueError("the header is packed with zip method %d (only stored and deflate are read)" % method)
    want = min(csize, 0x1000 if method == 0 else 0x2000)   # only the start is needed (the fields end at 0x491)
    b = http_range(url, loff, loff + 30 + 1024 + want - 1, timeout)[0]
    if b[:4] != b"PK\x03\x04":
        raise ValueError("the zip's local header isn't where its directory says")
    nlen, elen = struct.unpack("<HH", b[26:30])
    data = b[30 + nlen + elen:30 + nlen + elen + want]
    if len(data) < want:
        data = http_range(url, loff + 30 + nlen + elen, loff + 30 + nlen + elen + want - 1, timeout)[0][:want]
    raw = data if method == 0 else zlib.decompressobj(-15).decompress(data, 0x2000)
    if len(raw) < TU_HDR and want < csize:          # packed so tightly the first 8 KiB wasn't enough
        data = http_range(url, loff + 30 + nlen + elen, loff + 30 + nlen + elen + csize - 1, timeout)[0][:csize]
        raw = data if method == 0 else zlib.decompressobj(-15).decompress(data, 0x2000)
    h = tu_header(raw[:TU_HDR] if len(raw) >= TU_HDR else raw)
    if not h:
        raise ValueError("the header isn't an Xbox package (no LIVE/PIRS/CON)")
    return {"media_id": h["media_id"], "version": h["version"], "base_version": h["base_version"],
            "title_id": h["title_id"], "type": "%08X" % h["content_type"], "disc": raw[0x366], "discs": raw[0x367],
            "name": h["name"][:80]}


# ---- 2.16: the region a copy's game was made for - the game region mask in its default.xex, read from the GOD
# package inside the zip by byte ranges (the GOD layout is Artemis Convert's, the one the console installs)
GDF_MAGIC = b"MICROSOFT*XBOX*MEDIA"
GOD_BLOCKS_PER_PART, GOD_BLOCKS_PER_SUB, GOD_SUB_SIZE = 0xA1C4, 0xCC, 0xCD000
XEX_EXEC_INFO = 0x00040006


class ZipEntryReader:
    """one member of a remote zip: stored members by byte ranges (64 KiB blocks, cached), deflate-packed ones
    inflated from their start - up to `budget` bytes fetched in all (raises ValueError past it)"""
    def __init__(self, url, member, timeout, budget):
        name, self.method, self.csize, self.usize, self.loff, flags = member
        if flags & 1:
            raise ValueError("the zip is password-protected")
        if self.method not in (0, 8):
            raise ValueError("%s is packed with zip method %d (only stored and deflate are read)" % (name.rsplit("/", 1)[-1], self.method))
        self.url, self.timeout, self.budget, self.name = url, timeout, budget, name
        self.data_off, self.cache, self.fetched = None, {}, 0
        self.z = None

    def _get(self, lo, hi):
        self.fetched += hi - lo + 1
        if self.fetched > self.budget:
            raise ValueError("default.xex is further into %s than the %d MiB read for it (%s)" % (
                self.name.rsplit("/", 1)[-1], self.budget >> 20, "Deflate-packed" if self.method == 8 else "stored"))
        return http_range(self.url, lo, hi, self.timeout)[0]

    def _begin(self):
        import struct
        if self.data_off is None:
            b = self._get(self.loff, self.loff + 30 + 1023)
            if b[:4] != b"PK\x03\x04":
                raise ValueError("the zip's local header isn't where its directory says")
            nlen, elen = struct.unpack("<HH", b[26:30])
            self.data_off = self.loff + 30 + nlen + elen

    def _inflate_reset(self):
        import zlib
        self.z, self.zin, self.upos, self.win, self.win_start = zlib.decompressobj(-15), 0, 0, b"", 0

    def read(self, off, n):
        if off < 0 or n < 0 or off + n > self.usize:
            raise ValueError("a read past the end of %s (%d bytes)" % (self.name.rsplit("/", 1)[-1], self.usize))
        self._begin()
        out = bytearray()
        if self.method == 0:
            while n:
                blk = off >> 16
                if blk not in self.cache:
                    lo = self.data_off + (blk << 16)
                    self.cache[blk] = self._get(lo, min(self.data_off + self.csize, lo + 0x10000) - 1)
                d, at = self.cache[blk], off & 0xFFFF
                take = min(n, len(d) - at)
                if take <= 0:
                    raise ValueError("the server sent less than asked")
                out += d[at:at + take]
                off += take
                n -= take
            return bytes(out)
        if self.z is None or off < self.win_start:            # inflate again from the start
            self._inflate_reset()
        while self.upos < off + n:
            if self.zin >= self.csize:
                raise ValueError("%s ends early" % self.name.rsplit("/", 1)[-1])
            k = min(1 << 20, self.csize - self.zin)
            data = self.z.decompress(self._get(self.data_off + self.zin, self.data_off + self.zin + k - 1))
            self.zin += k
            self.win += data
            self.upos += len(data)
            if len(self.win) > (8 << 20):                     # keep the last 8 MiB
                cut = len(self.win) - (4 << 20)
                self.win, self.win_start = self.win[cut:], self.win_start + cut
        return self.win[off - self.win_start:off - self.win_start + n]


class GodImage:
    """a GOD package's disc image (the game partition) read through its DataNNNN parts"""
    def __init__(self, parts):
        self.parts, self.shift = parts, 0

    def read(self, off, n):
        out = bytearray()
        if off < self.shift:                                   # before an enhanced layout's first block: zeros
            z = min(n, self.shift - off)
            out += b"\0" * z
            off, n = off + z, n - z
        off -= self.shift
        while n:
            block, within = off >> 12, off & 0xFFF
            part, bi = divmod(block, GOD_BLOCKS_PER_PART)
            sub, b = divmod(bi, GOD_BLOCKS_PER_SUB)
            if part >= len(self.parts):
                raise ValueError("the disc image is shorter than its folder tables say")
            take = min(n, (GOD_BLOCKS_PER_SUB - b) * 0x1000 - within)
            out += self.parts[part].read(0x1000 + sub * GOD_SUB_SIZE + 0x1000 + b * 0x1000 + within, take)
            off += take
            n -= take
        return bytes(out)


def gdf_find(img, want=b"default.xex"):
    """-> (sector, size) of a file in the image's root folder, or None"""
    import struct
    vd = img.read(0x10000, 0x20)
    root, rsize = struct.unpack("<II", vd[0x14:0x1C])
    if not root or not rsize or rsize > (4 << 20):
        raise ValueError("the disc's root folder table is odd (sector %d, %d bytes)" % (root, rsize))
    t = img.read(root * 0x800, rsize)
    stack, seen = [0], set()
    while stack:
        o = stack.pop()
        if o in seen or o + 14 > len(t):
            continue
        seen.add(o)
        left, right, sec, size = struct.unpack("<HHII", t[o:o + 12])
        nlen = t[o + 13]
        if left == 0xFFFF and right == 0xFFFF and sec == 0xFFFFFFFF:
            continue
        if t[o + 14:o + 14 + nlen].lower() == want:
            return sec, size
        for c in (left, right):
            if c and c != 0xFFFF:
                stack.append(c * 4)
    return None


def xex_region_codes(mask):
    """the XEX game region mask -> region codes ('world' for all)"""
    if mask == 0xFFFFFFFF or (mask & 0x00FFFFFF) == 0x00FFFFFF:
        return ["world"]
    out = []
    if mask & 0x000000FF:
        out.append("usa")
    if mask & 0x00FF0000:
        out.append("eu")
    if mask & 0x0000FF00:
        out.append("jp" if mask & 0x00000100 else "asia")
    return out


def read_xex_region(url, timeout, budget):
    """2.16: a GOD zip -> {xex_region (8 hex digits), xex_title_id, xex_media_id}. Raises ValueError with a plain
    reason when it can't (not a GOD zip, a method it can't read, default.xex too far in a Deflate zip ...)."""
    import struct
    mem = zip_members(url, timeout)
    heads = []
    for m in mem:
        g = GOD_MEMBER.search(m[0].replace("\\", "/"))
        if g and ".data/" not in m[0].lower().replace("\\", "/") and 0x400 <= m[3] <= 0x100000 and g.group(2).upper() == "00007000":
            heads.append(m)
    if not heads:
        raise ValueError("no Games on Demand package in the zip")
    head = sorted(heads, key=lambda m: m[0])[0]
    hr = ZipEntryReader(url, head, timeout, 1 << 20)
    raw = hr.read(0, min(head[3], 0x1000))
    if raw[:4] not in (b"LIVE", b"PIRS", b"CON "):
        raise ValueError("the package header isn't an Xbox package")
    god_tid = "%08X" % struct.unpack(">I", raw[0x360:0x364])[0]
    features, nparts = raw[0x391], struct.unpack(">I", raw[0x39D:0x3A1])[0]
    base = head[0].replace("\\", "/") + ".data/"
    parts = {}
    for m in mem:
        nm = m[0].replace("\\", "/")
        if nm.lower().startswith(base.lower()):
            leaf = nm[len(base):]
            if re.match(r"^Data\d{4}$", leaf, re.I):
                parts[int(leaf[4:])] = m
    if not parts or 0 not in parts:
        raise ValueError("the GOD package's data parts aren't in the zip")
    n = max(parts) + 1
    if nparts and nparts != n:
        n = min(n, nparts)
    readers = []
    for i in range(n):
        if i not in parts:
            raise ValueError("GOD part Data%04d is missing from the zip" % i)
        readers.append(ZipEntryReader(url, parts[i], timeout, budget))
    img = GodImage(readers)
    for shift in ((0x10000, 0) if features & 0x40 else (0, 0x10000)):   # 0x40: the enhanced layout starts at the GDF header
        img.shift = shift
        if img.read(0x10000, 20) == GDF_MAGIC:
            break
    else:
        raise ValueError("no disc file system in the GOD package (GDF header not found)")
    hit = gdf_find(img)
    if not hit:
        raise ValueError("no default.xex in the disc's root folder")
    sec, size = hit
    xo = sec * 0x800
    h = img.read(xo, 0x18)
    if h[:4] != b"XEX2":
        raise ValueError("default.xex isn't an XEX2 file")
    sec_off, nopt = struct.unpack(">II", h[0x10:0x18])
    if not (0x18 <= sec_off < min(size, 0x100000) - 0x180) or nopt > 64:
        raise ValueError("default.xex's header is odd")
    opts = img.read(xo + 0x18, nopt * 8)
    x_tid = x_media = None
    for k in range(nopt):
        key, val = struct.unpack(">II", opts[k * 8:k * 8 + 8])
        if key == XEX_EXEC_INFO and val + 0x18 <= size:
            ex = img.read(xo + val, 0x18)
            x_media, x_tid = "%08X" % struct.unpack(">I", ex[0:4])[0], "%08X" % struct.unpack(">I", ex[12:16])[0]
    if x_tid and god_tid not in ("00000000", x_tid):
        raise ValueError("default.xex is title %s but the package says %s" % (x_tid, god_tid))
    mask = struct.unpack(">I", img.read(xo + sec_off + 0x178, 4))[0]
    return {"xex_region": "%08X" % mask, "xex_title_id": x_tid or god_tid, "xex_media_id": x_media,
            "xex_read": sum(r.fetched for r in readers) + hr.fetched}


# 2.16: region markers in a download's file name - only in brackets, or standing alone between separators in
# upper case (never a title's own words: "Call of Duty World at War" has no region)
NAME_REGION_BRACKET = re.compile(r"[\(\[]([^\)\]]{1,40})[\)\]]")
NAME_REGION_ALONE = re.compile(r"(?:^|[_\-. ])(USA|NTSC-U|NTSCU|NTSC_U|PAL|EUR|EU|JPN|JAP|NTSC-J|NTSCJ|NTSC_J|KOR|RF|REGION-?FREE)(?=$|[_\-. ])")
NAME_SHORT = {"u": "usa", "us": "usa", "usa": "usa", "ntscu": "usa", "ntsc-u": "usa", "ntsc u": "usa", "e": "eu", "eu": "eu", "eur": "eu",
              "pal": "eu", "europe": "eu", "j": "jp", "jp": "jp", "jpn": "jp", "jap": "jp", "japan": "jp", "ntscj": "jp",
              "ntsc-j": "jp", "ntsc j": "jp", "k": "kr", "kor": "kr", "korea": "kr", "asia": "asia", "world": "world",
              "rf": "world", "region free": "world", "region-free": "world", "regionfree": "world", "w": "world"}


def name_region(url):
    """2.16: a download's file name -> region codes from its markers, or []"""
    leaf = urllib.parse.unquote((url or "").split("?", 1)[0].rsplit("/", 1)[-1])
    leaf = re.sub(r"\.(zip|7z|rar|iso|god)$", "", leaf, flags=re.I)
    codes = []
    for grp in NAME_REGION_BRACKET.findall(leaf):
        parts = [p.strip().lower() for p in re.split(r"[,/+&]", grp)]
        got = [NAME_SHORT.get(p) or REGION_WORDS.get(p) for p in parts]
        if parts and all(got):                          # "(USA, Europe)" yes; "(Avatar Edition)" no
            codes += [c for c in got if c not in codes]
    for tok in NAME_REGION_ALONE.findall(leaf):
        c = NAME_SHORT.get(tok.lower().replace("_", "-"))
        if c and c not in codes:
            codes.append(c)
    return codes


# ---- local files: genres.txt, regions.txt, a Redump DAT
def read_pairs(path):
    """'key = value' lines ('#' starts a comment) -> [(line number, key, value)]"""
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8-sig") as f:
        for no, line in enumerate(f, 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            if "=" not in line:
                out.append((no, line, None))
                continue
            k, v = line.split("=", 1)
            out.append((no, k.strip(), v.strip()))
    return out


def region_code(s):
    """'USA', 'Europe · PAL', 'NTSC-J', 'Region Free' -> a code, or None"""
    k = re.sub(r"\s+", " ", re.sub(r"[^a-z ]+", " ", str(s or "").lower().replace("\u00b7", " "))).strip()
    if k in REGION_WORDS:
        return REGION_WORDS[k]
    for part in (k.split(" ")[0], " ".join(k.split(" ")[:2])):
        if part in REGION_WORDS:
            return REGION_WORDS[part]
    return None


def region_label(codes):
    codes = sorted(set(codes), key=lambda c: ("usa", "eu", "jp", "asia", "kr", "world").index(c))
    if not codes:
        return None
    if "world" in codes:
        return REGION_LABEL["world"]
    if len(codes) == 1:
        return REGION_LABEL[codes[0]]
    lab = " \u00b7 ".join(REGION_SHORT[c] for c in codes)
    return lab if len(codes) == 2 and len(lab.encode("utf-8")) <= REGION_MAX else "Multi-region"


def languages_text(langs):
    """['En', 'fr', 'German'] -> 'English, French, German' (96 bytes at most)"""
    names = []
    for x in langs:
        x = str(x).strip()
        if not x:
            continue
        n = LANG_CODES.get(x.lower().split("-")[0], x if len(x) > 2 else None)
        if n and n not in names:
            names.append(n[:1].upper() + n[1:])
    out = ""
    for k, n in enumerate(names):
        nxt = (out + ", " if out else "") + n
        more = len(names) - k - 1
        if len((nxt + (", +%d more" % more if more else "")).encode("utf-8")) > LANG_MAX:
            return out + ", +%d more" % (len(names) - k)
        out = nxt
    return out or None


def redump_find(repo, given):
    """the Redump Xbox 360 DAT (name has 'Xbox 360', .dat or a .zip holding one) in the folder or redump/"""
    if given:
        return [given] if os.path.exists(given) else []
    found = []
    for d in (repo, os.path.join(repo, "redump")):
        if os.path.isdir(d):
            for n in sorted(os.listdir(d)):
                low = n.lower()
                if low.endswith((".dat", ".zip", ".xml")) and "xbox 360" in low.replace("_", " ").replace("-", " "):
                    found.append(os.path.join(d, n))
    return found


def redump_load(paths):
    """2.14: Redump DAT game names ("Title (USA, Europe) (En,Fr,De) (Rev 1)") -> {title key: [(codes, langs)]}"""
    import zipfile
    out = {}
    skip = re.compile(r"\((?:Beta|Proto|Prototype|Demo|Kiosk|Debug|Sample|Preview|Promo|Alt|Unl)\b[^)]*\)", re.I)
    for p in paths:
        texts = []
        try:
            if p.lower().endswith(".zip"):
                with zipfile.ZipFile(p) as z:
                    for n in z.namelist():
                        if n.lower().endswith((".dat", ".xml")):
                            texts.append(z.read(n).decode("utf-8", "replace"))
            else:
                with open(p, encoding="utf-8", errors="replace") as f:
                    texts.append(f.read())
        except (OSError, zipfile.BadZipFile) as x:
            print("  Redump DAT %s couldn't be read (%s) - left out" % (os.path.basename(p), x))
            continue
        for t in texts:
            for m in re.finditer(r"<game\s+name=\"([^\"]+)\"", t):
                name = m.group(1).replace("&amp;", "&").replace("&apos;", "'").replace("&quot;", '"')
                if skip.search(name):
                    continue
                mm = re.match(r"^(.+?) \(([^()]*)\)(.*)$", name)
                if not mm:
                    continue
                codes = [region_code(x) for x in mm.group(2).split(",")]
                if not codes or None in codes:
                    continue
                lm = re.search(r"\(((?:[A-Z][a-z](?:-[A-Za-z]+)?)(?:,[A-Z][a-z](?:-[A-Za-z]+)?)*)\)", mm.group(3))
                langs = lm.group(1).split(",") if lm else []
                out.setdefault(gkey(re.sub(r"\s+-\s+", " ", mm.group(1))), []).append((tuple(sorted(set(codes))), langs))
    return out


def is_demo(it):
    low = (it.get("collection") or it.get("category") or "").lower()
    path = urllib.parse.unquote(urllib.parse.urlsplit(it.get("archive_url") or "").path).lower()
    return low in ("demos", "demo", "trials", "trial") or "_trials/" in path or "_demos/" in path or "/demos/" in path


def is_indie(it):
    low = (it.get("collection") or it.get("category") or "").lower()
    path = urllib.parse.unquote(urllib.parse.urlsplit(it.get("archive_url") or "").path).lower()
    return low in ("indie", "indie games", "xblig") or "indie_games" in path


def is_og(it):
    path = urllib.parse.unquote(urllib.parse.urlsplit(it.get("archive_url") or "").path).lower()
    return it.get("section") == "og_xbox" or it.get("platform") == "xbox" or "xbox_original" in path


def item_kind(it):
    """the kind the store gives an entry (ports and homebrew have none written)"""
    return it.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(it.get("section"), "game")


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)


def labels_apply(repo, items, a, today):
    """2.14: fill in category (9 store categories), region / languages / media_id for game copies, copy_group for a
    game with several copies, and bestseller_rank / bestseller_list. Entries' own values always win; nothing is
    written back to entries/. Caches in .genre_cache.json."""
    cpath = os.path.join(repo, GENRE_CACHE)
    try:
        with open(cpath, encoding="utf-8") as f:
            cache = json.load(f)
        if not isinstance(cache, dict):
            cache = {}
    except (OSError, ValueError):
        cache = {}
    cache["schema"] = 1
    wc = cache.setdefault("wikipedia", {})
    hc = cache.setdefault("headers", {})
    games = [it for it in items if item_kind(it) not in ("title_update", "dlc")]

    # -- 1. Wikipedia's genres (cached; asked again after WIKI_DAYS days)
    wiki = {}
    fresh = False
    if not a.no_wikipedia:
        old = wc.get("fetched") or ""
        try:
            age = (time.mktime(time.strptime(today, "%Y-%m-%d")) - time.mktime(time.strptime(old, "%Y-%m-%d"))) / 86400
        except ValueError:
            age = 9999
        if a.refresh_genres or age >= WIKI_DAYS or not wc.get("titles"):
            got, why = {}, ""
            for page in WIKI_PAGES:
                try:
                    got.update(wiki_genres(wiki_fetch(page, a.timeout)))
                except (OSError, ValueError, KeyError, urllib.error.URLError) as x:
                    why = "%s: %s" % (page, x)
                    break
            if not why and len(got) > 500:
                wc.update(fetched=today, titles=got, source="en.wikipedia.org: " + " + ".join(WIKI_PAGES))
                fresh = True
            else:
                print("  genres: Wikipedia's Xbox 360 lists didn't come (%s) - %s" % (
                    why or "only %d games" % len(got), "using the copy from %s" % old if wc.get("titles") else "using the title rules only"))
        titles = wc.get("titles") or {}
        for t, gl in titles.items():
            for k in gkeys(t):
                wiki.setdefault(k, gl)
    wiki_sorted = sorted((k for k in wiki if len(k) >= 6 and " " in k), key=len, reverse=True)
    prefix_memo = {}

    def wiki_lookup(title):
        ks = gkeys(title)
        for k in ks:
            if k in wiki:
                return wiki[k]
        k = ks[-1] if ks else ""
        if k in prefix_memo:
            return prefix_memo[k]
        hit = None
        for w in wiki_sorted:                         # "fable 2 gioco dellanno" -> "fable 2"
            if k.startswith(w + " "):
                hit = wiki[w]
                break
        prefix_memo[k] = hit
        return hit

    # -- 2. genres.txt: KEY = Category (entry id, title ID, or a title)
    gover, bad_lines = {}, []
    for no, k, v in read_pairs(os.path.join(repo, GENRES_TXT)):
        c = category_name(v) if v is not None else None
        if not c:
            bad_lines.append("%s line %d: \"%s\" - use KEY = one of %s" % (GENRES_TXT, no, v if v is not None else k, ", ".join(CATEGORIES)))
            continue
        gover[k.upper() if TID.match(k) else k.lower() if ID_RE.match(k.lower()) and "-" in k else gkey(k)] = c

    st = {"entry": 0, "custom": [], "genres.txt": 0, "your rules": 0, "Wikipedia": 0, "section": 0, "title words": 0,
          "default": 0}
    for it in games:
        cur = (it.get("category") or "").strip()
        if cur and cur.lower() not in LEGACY_CATEGORIES:
            c = category_name(cur)
            if c:
                it["category"] = c
                st["entry"] += 1
            else:
                st["custom"].append("%s (%s)" % (it["id"], cur))
            continue
        if cur and not it.get("collection"):
            it["collection"] = cur[:32]
        title = it.get("title") or ""
        c = gover.get(it["id"]) or gover.get(it.get("title_id") or "-") or gover.get(gkey(title))
        src = "genres.txt"
        if not c and (it.get("section") == "homebrew" or it.get("kind") == "homebrew"):
            c, src = "Tools & apps", "section"
        if not c:
            c, src = franchise_category(title), "your rules"
        if not c:
            gl = wiki_lookup(title)
            if gl:
                c, src = genre_category(gl), "Wikipedia"
        if not c:
            c, src = title_word_category(title), "title words"
        if not c:
            c, src = "Action", "default"
        it["category"] = c
        st[src] += 1

    # -- 3. copies: one game with several downloads (same title ID and name; trials kept apart)
    groups = {}
    for it in games:
        if item_kind(it) != "game":
            continue
        if it.get("copy_group"):                      # an entry's own copy_group joins copies the names don't
            groups.setdefault(("=", it["copy_group"]), []).append(it)
        elif it.get("title_id"):
            groups.setdefault((it["title_id"], gkey(it.get("title")), is_demo(it)), []).append(it)
    multi = []
    for key, g in groups.items():
        if len(g) < 2:
            continue
        g.sort(key=lambda x: (version_tuple(x.get("version")), x["id"]), reverse=True)
        for x in g:
            x["copy_group"] = key[1] if key[0] == "=" else g[0]["id"]
        multi.append(g)

    # -- 4. disc headers -> media_id (and base_version) for copies
    hstats = {"read": 0, "cached": 0, "failed": 0, "why": {}}
    if a.read_headers != "off":
        want = [it for g in (multi if a.read_headers == "copies" else [[x] for x in games if item_kind(x) == "game"])
                for it in g if not it.get("requires_auth") and (it.get("archive_url") or "").lower().endswith(".zip")
                and (it.get("package_type") in ("zip", "god", None))]
        todo = []
        for it in want:
            c = hc.get(it["archive_url"])
            if c and c.get("size") == it.get("size_bytes") and not a.refresh_headers:
                if c.get("media_id") or (c.get("why") and c.get("when", "") > time.strftime("%Y-%m-%d", time.gmtime(time.time() - HEADER_RETRY_DAYS * 86400))):
                    hstats["cached"] += 1
                    continue
            todo.append(it)
        if todo:
            print("  disc headers: reading %s cop%s' media IDs (two small requests each; kept in %s for next time)" % (
                format(len(todo), ","), "y" if len(todo) == 1 else "ies", GENRE_CACHE), flush=True)

            def one(it):
                return read_disc_header(it["archive_url"], a.timeout)
            res = run_pool(todo, one, a.header_workers, _Stopper(), Progress("disc headers", len(todo), len(todo) > 30))
            for it, r in zip(todo, res):
                if isinstance(r, KeyboardInterrupt):
                    raise r
                if isinstance(r, dict):
                    r.update(size=it.get("size_bytes"), when=today)
                    hc[it["archive_url"]] = r
                    hstats["read"] += 1
                else:
                    why = str(r) if isinstance(r, ValueError) else ("HTTP %d" % r.code if isinstance(r, urllib.error.HTTPError) else
                                                                  "%s: %s" % (type(r).__name__, r))
                    hc[it["archive_url"]] = {"size": it.get("size_bytes"), "why": why[:160], "when": today}
                    hstats["failed"] += 1
                    hstats["why"][why[:80]] = hstats["why"].get(why[:80], 0) + 1
    # -- 4b. 2.16: each copy's default.xex region mask (copies of games with several; kept for good once read)
    xstats = {"read": 0, "cached": 0, "failed": 0, "why": {}, "mib": 0}
    if getattr(a, "read_xex", "copies") != "off" and a.read_headers != "off":
        todo = []
        for g in multi:
            for it in g:
                u = it.get("archive_url") or ""
                if it.get("requires_auth") or not u.lower().endswith(".zip") or it.get("package_type") not in ("zip", "god", None):
                    continue
                c = hc.get(u) or {}
                if c.get("xex_region") and not a.refresh_headers:
                    xstats["cached"] += 1
                    continue
                if c.get("xex_why") and c.get("xex_when", "") > time.strftime("%Y-%m-%d", time.gmtime(time.time() - HEADER_RETRY_DAYS * 86400)) and not a.refresh_headers:
                    xstats["cached"] += 1
                    continue
                todo.append(it)
        if todo:
            print("  game regions: reading %s cop%s' default.xex region (a few small requests each; kept in %s for good)" % (
                format(len(todo), ","), "y" if len(todo) == 1 else "ies", GENRE_CACHE), flush=True)

            def xone(it):
                return read_xex_region(it["archive_url"], a.timeout, getattr(a, "xex_budget_mib", 48) << 20)
            res = run_pool(todo, xone, a.header_workers, _Stopper(), Progress("game regions", len(todo), len(todo) > 30))
            for it, r in zip(todo, res):
                if isinstance(r, KeyboardInterrupt):
                    raise r
                c = hc.setdefault(it["archive_url"], {"size": it.get("size_bytes")})
                if isinstance(r, dict):
                    c.update(xex_region=r["xex_region"], xex_title_id=r.get("xex_title_id"), xex_when=today)
                    if r.get("xex_media_id"):
                        c["xex_media_id"] = r["xex_media_id"]
                    c.pop("xex_why", None)
                    xstats["read"] += 1
                    xstats["mib"] += (r.get("xex_read") or 0) >> 20
                else:
                    why = str(r) if isinstance(r, ValueError) else ("HTTP %d" % r.code if isinstance(r, urllib.error.HTTPError) else
                                                                  "%s: %s" % (type(r).__name__, r))
                    c.update(xex_why=why[:160], xex_when=today)
                    xstats["failed"] += 1
                    xstats["why"][why[:80]] = xstats["why"].get(why[:80], 0) + 1
    media_set = 0
    for it in games:
        c = hc.get(it.get("archive_url") or "")
        if c and not c.get("media_id") and c.get("xex_media_id") and (not it.get("title_id") or c.get("xex_title_id") in (None, it["title_id"])):
            if not it.get("media_id"):                # 2.16: the XEX says which disc it is too
                it["media_id"] = c["xex_media_id"]
                media_set += 1
        if c and c.get("media_id") and c.get("size") == it.get("size_bytes") and (not it.get("title_id") or c.get("title_id") in (None, it["title_id"])):
            if not it.get("media_id"):
                it["media_id"] = c["media_id"]
                media_set += 1
            if not it.get("base_version") and c.get("base_version") and c["base_version"] != "00000000":
                it["base_version"] = c["base_version"]

    # -- 5. region + languages
    rover, rbad = {}, []
    for no, k, v in read_pairs(os.path.join(repo, REGIONS_TXT)):
        reg, _, lang = (v or "").partition("|")
        code = region_code(reg) if reg.strip() else None
        if v is None or (reg.strip() and not code and reg.strip().lower() != "none"):
            rbad.append("%s line %d: \"%s\" - use KEY = USA / Europe / Japan / Asia / Korea / Region Free [| En,Fr,...]" % (REGIONS_TXT, no, v if v is not None else k))
            continue
        lab = REGION_LABEL.get(code) if code else None
        langs = languages_text(re.split(r"[,\s]+", lang.strip())) if lang.strip() else None
        kk = k.split()
        if len(kk) == 2 and kk[0].lower() == "media" and TID.match(kk[1]):
            key = "media:" + kk[1].upper()
        elif len(kk) == 2 and TID.match(kk[0]):
            key = "tv:%s:%s" % (kk[0].upper(), kk[1].lower().lstrip("v"))
        elif len(kk) == 1 and TID.match(kk[0]):
            key = "tid:" + kk[0].upper()
        else:
            key = "id:" + k.lower()
        rover[key] = (lab, langs)
    redump = {}
    rpaths = redump_find(repo, a.redump)
    if rpaths:
        redump = redump_load(rpaths)
    rst = {"entry": 0, "regions.txt": 0, "file name": 0, "default.xex": 0, "same disc": 0, "Redump": 0, "title script": 0, "languages": 0}
    for it in games:
        if item_kind(it) != "game":
            continue
        if it.get("region") and not re.match(r"^(?:Build|Disc|Copy) ", it["region"]):
            rst["entry"] += 1
            continue
        it.pop("region", None)                        # 2.15: an old stand-in label carried in an entry
        lab = langs = None
        src = None
        for key in ("id:" + it["id"], "tv:%s:%s" % (it.get("title_id"), (it.get("version") or "").lower().lstrip("v")),
                    "media:%s" % it.get("media_id"), "tid:%s" % it.get("title_id")):
            if key in rover:
                lab, langs = rover[key]
                src = "regions.txt"
                break
        if not lab:                                   # 2.16: a marker in the file name, then the game's own XEX
            nc = name_region(it.get("archive_url"))
            if nc:
                lab, src = region_label(nc), "file name"
        if not lab:
            c = hc.get(it.get("archive_url") or "") or {}
            if c.get("xex_region") and (not it.get("title_id") or c.get("xex_title_id") in (None, it["title_id"])):
                lab, src = region_label(xex_region_codes(int(c["xex_region"], 16))), "default.xex"
        if not lab and not langs and redump:
            rel = None
            for k in gkeys(it.get("title")):
                if k in redump:
                    rel = redump[k]
                    break
            if rel:
                labs = {region_label(c) for c, _ in rel}
                if len(labs) == 1:
                    lab = labs.pop()
                    ll = []
                    for _, l in rel:
                        ll += [x for x in l if x not in ll]
                    langs = languages_text(ll) if ll else None
                    src = "Redump"
        title = it.get("title") or ""
        if not lab and not langs:
            if KR_SCRIPT.search(title):
                lab, langs, src = (None if is_indie(it) else REGION_LABEL["kr"]), "Korean", "title script"
            elif JP_SCRIPT.search(title):
                lab, langs, src = (None if is_indie(it) else REGION_LABEL["jp"]), "Japanese", "title script"
        if lab:
            it["region"] = lab
        if langs and not it.get("languages"):
            it["languages"] = langs
            rst["languages"] += 1
        if src and (lab or langs):
            rst[src] += 1
    # 2.16: a copy still without a region takes the one another download of the same disc (media ID) has
    by_media = {}
    for it in games:
        if it.get("region") and it.get("media_id") and item_kind(it) == "game":
            by_media.setdefault(it["media_id"], set()).add(it["region"])
    for it in games:
        if item_kind(it) == "game" and not it.get("region") and it.get("media_id") and len(by_media.get(it["media_id"], ())) == 1:
            it["region"] = next(iter(by_media[it["media_id"]]))
            rst["same disc"] += 1
    # 2.15: a copy without a known region gets none (2.14 wrote "Build v0.0.0.x" / "Disc <media ID>" / "Copy N"):
    # the store names such copies itself and adds the build number only where two copies share a label

    # -- 6. best sellers, by title ID (Original Xbox ones also by name among original Xbox games)
    bst = []
    for lst, ranks in BESTSELLERS:
        hit, miss, byname = 0, [], []
        for rank, name, tids in ranks:
            got = [it for it in games if item_kind(it) == "game" and it.get("title_id") in tids and not is_demo(it)]
            how = ""
            if not got and lst == "Original Xbox":
                ks = set(gkeys(name))
                got = [it for it in games if item_kind(it) == "game" and is_og(it) and not is_demo(it)
                       and set(gkeys(it.get("title"))) & ks]
                how = " (by name)" if got else ""
            for it in got:
                if "bestseller_rank" not in it:
                    it["bestseller_rank"] = rank
                    it["bestseller_list"] = lst
            if got:
                hit += 1
                if how:
                    byname.append(name)
            else:
                miss.append(name)
        bst.append((lst, hit, len(ranks), miss, byname))

    # -- 7. 2.15: the store's curated Xbox 360 A-Z shelves
    shelf_rows, shelf_missing = shelves_apply(repo, games)

    try:
        with open(cpath + ".part", "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        os.replace(cpath + ".part", cpath)
    except OSError:
        pass

    # -- report
    counts = {}
    for it in games:
        counts[it.get("category")] = counts.get(it.get("category"), 0) + 1
    print("  categories: " + ", ".join("%s %s" % (c, format(counts.get(c, 0), ",")) for c in CATEGORIES) +
          ("" if not st["custom"] else ", other %d" % len(st["custom"])))
    print("      from: " + ", ".join("%s %s" % (k, format(st[k], ",")) for k in
                                     ("entry", "genres.txt", "your rules", "Wikipedia", "section", "title words", "default") if st[k]) +
          ("  (Wikipedia list: %s games, %s)" % (format(len(wc.get("titles") or {}), ","), "just fetched" if fresh else "from %s" % wc.get("fetched"))
           if wc.get("titles") and not a.no_wikipedia else ""))
    for s in st["custom"][:5]:
        print("      note: %s - not one of the store's 9 categories; kept (the Category filter won't list it)" % s)
    for s in bad_lines[:5] + rbad[:5]:
        print("      note: " + s)
    if multi:
        print("  copies: %s games have more than one copy (%s downloads) - each gets copy_group" % (
            format(len(multi), ","), format(sum(len(g) for g in multi), ",")))
    if a.read_headers != "off":
        print("  disc headers: %s media ID%s on copies (%s read now, %s from %s%s)" % (
            format(media_set, ","), "" if media_set == 1 else "s", format(hstats["read"], ","), format(hstats["cached"], ","), GENRE_CACHE,
            ", %s couldn't be read" % format(hstats["failed"], ",") if hstats["failed"] else ""))
        for why, n in sorted(hstats["why"].items(), key=lambda kv: -kv[1])[:3]:
            print("      %d: %s" % (n, why))
    if getattr(a, "read_xex", "copies") != "off" and a.read_headers != "off" and (xstats["read"] or xstats["cached"] or xstats["failed"]):
        print("  game regions: %s copies' default.xex region known (%s read now%s, %s from %s%s)" % (
            format(sum(1 for c in hc.values() if isinstance(c, dict) and c.get("xex_region")), ","),
            format(xstats["read"], ","), " - %d MiB" % xstats["mib"] if xstats["mib"] else "", format(xstats["cached"], ","), GENRE_CACHE,
            ", %s couldn't be read" % format(xstats["failed"], ",") if xstats["failed"] else ""))
        for why, n in sorted(xstats["why"].items(), key=lambda kv: -kv[1])[:4]:
            print("      %d: %s" % (n, why))
    if multi:
        mc = [it for g in multi for it in g]
        named = [it for it in mc if it.get("region")]
        full = sum(1 for g in multi if all(x.get("region") for x in g))
        print("  copies with a region: %s of %s (in %s games with more than one copy; %s games have a region on every copy). "
              "The rest show as Copy 1, Copy 2 ... in the store" % (format(len(named), ","), format(len(mc), ","), format(len(multi), ","), format(full, ",")))
    lab_counts = {}
    for it in games:
        if it.get("region"):
            k = it["region"] if not re.match(r"^(?:Build|Disc|Copy) ", it["region"]) else it["region"].split(" ")[0] + " ..."
            lab_counts[k] = lab_counts.get(k, 0) + 1
    print("  regions: " + (", ".join("%s %s" % (k, format(v, ",")) for k, v in sorted(lab_counts.items(), key=lambda kv: -kv[1])) or "none") +
          "; languages on %s" % format(sum(1 for it in games if it.get("languages")), ","))
    print("      from: " + ", ".join("%s %s" % (k, format(v, ",")) for k, v in rst.items() if v and k != "languages") +
          ("  (Redump DAT: %s)" % ", ".join(os.path.basename(p) for p in rpaths) if rpaths else ""))
    for lst, hit, n, miss, byname in bst:
        print("  best sellers, %s: %d of %d ranked%s%s" % (lst, hit, n, " (not in the catalog: %s)" % ", ".join(miss) if miss else "",
                                                           "; found by name: %s" % ", ".join(byname) if byname else ""))
    found = sum(len(v) for v in shelf_rows.values())
    print("  A-Z shelves (Xbox 360): %d of %d curated titles found on %d rows%s" % (
        found, found + len(shelf_missing), len(shelf_rows),
        "; not in the catalog (%s): %s" % (SHELF_MISSING, ", ".join(shelf_missing[:8]) + (" ..." if len(shelf_missing) > 8 else "")) if shelf_missing else ""))
    try:
        with open(os.path.join(repo, SHELF_MISSING), "w", encoding="utf-8", newline="\n") as f:
            f.write("# build_catalog %s: curated A-Z shelf titles with no game in this catalog (created by V\u00a3XN\u00d8IR)\n" % VERSION)
            for t in shelf_missing:
                f.write(t + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ 2.15: the store's curated A-Z shelves
SHELVES_TXT = "shelves.txt"
SHELF_MISSING = "shelves_missing.txt"
SHELF_TOP10 = (   # store 0.7.3: the Xbox 360 A-Z Top-10, best first (a title may sit on two rows: Skyrim on E and T)
    ("#", ("007: Quantum of Solace", "50 Cent: Blood on the Sand", "007: Blood Stone", "007 Legends", "1 vs. 100",
           "1942: Joint Strike", "0 Day Attack on Earth", "0D Beat Drop", "10000000", "3D Ultra Pinball: Thrillride")),
    ("A", ("Assassin's Creed III", "Assassin's Creed II", "Assassin's Creed", "Assassin's Creed: Brotherhood",
           "Assassin's Creed: Revelations", "Assassin's Creed IV: Black Flag", "Alan Wake", "Army of Two",
           "Aliens vs. Predator", "Army of Two: The 40th Day")),
    ("B", ("Batman: Arkham City", "Battlefield 3", "Batman: Arkham Asylum", "Borderlands 2", "BioShock",
           "Battlefield: Bad Company 2", "Borderlands", "BioShock Infinite", "Battlefield: Bad Company", "Burnout Paradise")),
    ("C", ("Call of Duty: Modern Warfare 3", "Call of Duty: Black Ops", "Call of Duty: Black Ops II",
           "Call of Duty: Modern Warfare 2", "Call of Duty: Ghosts", "Call of Duty 4: Modern Warfare",
           "Call of Duty: World at War", "Crackdown", "Call of Duty 2", "Call of Duty 3")),
    ("D", ("Dance Central", "Destiny", "Dragon Age: Origins", "Dead Island", "Dead Space 2", "Dead Rising 2", "Dishonored",
           "Dead Space", "Devil May Cry 4", "Dark Souls")),
    ("E", ("The Elder Scrolls V: Skyrim", "The Elder Scrolls IV: Oblivion", "The Evil Within", "Enslaved: Odyssey to the West",
           "Epic Mickey 2: The Power of Two", "Earth Defense Force: Insect Armageddon", "Enchanted Arms",
           "Eat Lead: The Return of Matt Hazard", "Earthworm Jim HD", "Eternal Sonata")),
    ("F", ("Fable II", "Forza Motorsport 3", "Forza Motorsport 2", "Forza Motorsport 4", "Fable III", "Fallout 3", "FIFA 12",
           "FIFA 11", "FIFA 13", "Forza Horizon")),
    ("G", ("Grand Theft Auto V", "Grand Theft Auto IV", "Gears of War", "Gears of War 2", "Gears of War 3", "Guitar Hero II",
           "Guitar Hero III: Legends of Rock", "Tom Clancy's Ghost Recon Advanced Warfighter", "Guitar Hero World Tour",
           "Gears of War: Judgment")),
    ("H", ("Halo 3", "Halo: Reach", "Halo 4", "Halo 3: ODST", "Halo Wars", "Halo: Combat Evolved Anniversary", "Homefront",
           "Hitman: Absolution", "Hitman: Blood Money", "Harry Potter and the Order of the Phoenix")),
    ("I", ("Injustice: Gods Among Us", "Iron Brigade", "I Am Alive", "Infinite Undiscovery", "ilomilo", "Iron Man", "Ikaruga",
           "Insanely Twisted Shadow Planet", "Iron Man 2", "IL-2 Sturmovik: Birds of Prey")),
    ("J", ("Just Cause 2", "Just Dance 3", "Just Dance 4", "Just Dance 2014", "Joy Ride Turbo", "John Woo Presents Stranglehold",
           "Jetpac Refuelled", "Just Cause", "James Cameron's Avatar: The Game", "James Bond 007: Blood Stone")),
    ("K", ("Kingdoms of Amalur: Reckoning", "Kung Fu Panda", "Kane & Lynch: Dead Men", "Kane & Lynch 2: Dog Days",
           "Kameo: Elements of Power", "King Kong: The Official Game of the Movie", "Kingdom Under Fire: Circle of Doom",
           "Kung Fu Panda 2", "Killer Is Dead", "Kinect Star Wars")),
    ("L", ("LEGO Indiana Jones: The Original Adventures", "LEGO Batman: The Videogame", "Left 4 Dead 2",
           "LEGO Star Wars: The Complete Saga", "L.A. Noire", "Lost Planet: Extreme Condition", "LEGO Star Wars III: The Clone Wars",
           "Left 4 Dead", "LEGO Pirates of the Caribbean: The Video Game", "LEGO Batman 2: DC Super Heroes")),
    ("M", ("Minecraft: Xbox 360 Edition", "Madden NFL 09", "Madden NFL 07", "Mass Effect 2", "Mass Effect", "Madden NFL 10",
           "Mass Effect 3", "Madden NFL 08", "Madden NFL 13", "Madden NFL 11")),
    ("N", ("Ninja Gaiden II", "Naruto: Rise of a Ninja", "Naruto Shippuden: Ultimate Ninja Storm 3", "Naughty Bear",
           "Naruto Shippuden: Ultimate Ninja Storm 2", "Naruto: The Broken Bond", "Ninja Gaiden 3",
           "Naruto Shippuden: Ultimate Ninja Storm Generations", "Nier", "Ninety-Nine Nights")),
    ("O", ("The Orange Box", "Operation Flashpoint: Dragon Rising", "Overlord", "Overlord II", "Operation Flashpoint: Red River",
           "Outland", "Open Season", "Over G Fighters", "Outpost Kaloki X", "Orcs Must Die!")),
    ("P", ("Portal 2", "Project Gotham Racing 3", "Perfect Dark Zero", "Project Gotham Racing 4", "Plants vs. Zombies", "Peggle",
           "PAYDAY 2", "Prototype", "Pro Evolution Soccer 2008", "Prince of Persia")),
    ("Q", ("Quantum of Solace", "Quake 4", "Quantum Conundrum", "Quake Arena Arcade", "Quantum Theory", "Quarrel", "Qix++",
           "Qubed")),
    ("R", ("Red Dead Redemption", "Rock Band", "Resident Evil 5", "Rock Band 2", "Resident Evil 6",
           "Red Dead Redemption: Undead Nightmare", "RAGE", "Rocksmith", "Red Faction: Guerrilla", "Rayman Origins")),
    ("S", ("Star Wars: The Force Unleashed", "Saints Row: The Third", "Skate 3", "Saints Row 2", "Saints Row", "Street Fighter IV",
           "SoulCalibur IV", "Saints Row IV", "Skate 2", "Sleeping Dogs")),
    ("T", ("The Elder Scrolls V: Skyrim", "The Elder Scrolls IV: Oblivion", "Tom Clancy's Splinter Cell: Conviction",
           "Tom Clancy's Ghost Recon Advanced Warfighter", "Tom Clancy's Rainbow Six: Vegas", "Tom Clancy's Rainbow Six: Vegas 2",
           "Tomb Raider", "Tom Clancy's Ghost Recon Advanced Warfighter 2", "Tom Clancy's Ghost Recon: Future Soldier",
           "The Sims 3")),
    ("U", ("UNO", "UFC 2009 Undisputed", "Unreal Tournament 3", "Undertow", "UFC Undisputed 2010", "Ultimate Marvel vs. Capcom 3",
           "UFC Undisputed 3", "Ultimate Mortal Kombat 3", "Ultra Street Fighter IV", "uDraw Studio: Instant Artist")),
    ("V", ("Viva Pi\u00f1ata", "Vanquish", "Virtua Fighter 5 Final Showdown", "Viva Pi\u00f1ata: Trouble in Paradise",
           "Viva Pi\u00f1ata: Party Animals", "Viking: Battle for Asgard", "Virtua Tennis 3", "Virtua Fighter 5", "Voice Studio",
           "Velvet Assassin")),
    ("W", ("Watch Dogs", "WWE SmackDown vs. Raw 2011", "WWE '12", "WWE '13", "WWE 2K14", "Warhammer 40,000: Space Marine",
           "Wolfenstein: The New Order", "Wolfenstein", "WWE SmackDown vs. Raw 2008", "WWE SmackDown vs. Raw 2009")),
    ("X", ("XCOM: Enemy Unknown", "X-Men Origins: Wolverine", "X-Men Arcade", "X-Men: Destiny", "X-Men: The Official Game",
           "XCOM: Enemy Within", "X-Blades", "Xevious", "Xbox Live Arcade Unplugged Volume 1", "Xotic")),
    ("Y", ("Your Shape: Fitness Evolved", "Yaris", "Yu-Gi-Oh! 5D's Decade Duels Plus", "You're in the Movies",
           "You Don't Know Jack", "Your Shape: Fitness Evolved 2012", "Yu-Gi-Oh! Millennium Duels", "Yoostar 2: In The Movies",
           "YAIBA: NINJA GAIDEN Z", "Young Justice: Legacy")),
    ("Z", ("Zuma", "Zuma's Revenge!", "Zombie Apocalypse", "Zone of the Enders HD Collection", "Zumba Fitness", "Zoo Tycoon",
           "Zombie Apocalypse: Never Die Alone", "Zombie Driver HD", "Zumba Fitness: Rush", "Zeno Clash: Ultimate Edition")),
)
SHELF_ALIASES = {   # a curated title -> other names the same game goes by in the Internet Archive sets
    "Burnout Paradise": ("Burnout Paradise The Ultimate Box",),
    "Kung Fu Panda": ("DreamWorks Kung Fu Panda",),
    "Kung Fu Panda 2": ("DreamWorks Kung Fu Panda 2",),
    "Zeno Clash: Ultimate Edition": ("Zeno Clash UE",),
    "Naruto Shippuden: Ultimate Ninja Storm 3": ("Naruto Shippuuden Narutimate Storm 3", "Naruto Shippuden Ultimate Ninja Storm 3 Full Burst"),
    "Naruto Shippuden: Ultimate Ninja Storm 2": ("Naruto Shippuuden Narutimate Storm 2",),
    "Naruto Shippuden: Ultimate Ninja Storm Generations": ("Naruto Shippuuden Narutimate Storm Generations",),
    "Fable II": ("Fable II Game of the Year", "Fable II Gioco dell'Anno"),
    "Lost Planet: Extreme Condition": ("Lost Planet Extreme Condition Colonies Edition",),
    "I Am Alive": ("I Am Alive\u2122",),
    "Minecraft: Xbox 360 Edition": ("Minecraft",),
    "The Orange Box": ("Orange Box",),
    "Grand Theft Auto IV": ("Grand Theft Auto IV Complete Edition",),
    "Halo: Combat Evolved Anniversary": ("Halo Combat Evolved Anniversary", "Halo CE Anniversary"),
    "WWE SmackDown vs. Raw 2011": ("WWE Smackdown vs. Raw 2011",),
    "Resident Evil 5": ("Resident Evil 5 Gold Edition",),
    "Ninety-Nine Nights": ("N3 Ninety-Nine Nights",),
}


def shelf_list(repo):
    """2.15: (letter, (title, [other names])) rows - shelves.txt in the repo when there is one, else SHELF_TOP10"""
    path = os.path.join(repo, SHELVES_TXT)
    rows = []
    if os.path.exists(path):
        cur = None
        for line in open(path, encoding="utf-8-sig"):
            t = line.strip()
            if not t or t.startswith(";"):
                continue
            m = re.match(r"^\[\s*([#A-Za-z])\s*\]$", t)
            if m:
                cur = (m.group(1).upper(), [])
                rows.append(cur)
                continue
            if cur is None:
                continue
            t = re.sub(r"^\d+\.\s+", "", t)                              # "1. Title" (a pasted, numbered list)
            t = re.sub(r"\s*\(\s*[\d.,]+\s*million\s*\)\s*$", "", t, flags=re.I)   # "Skate 3 (2.71 million)"
            name, _, other = t.partition(" = ")
            name = name.strip()
            cur[1].append((name, ([other.strip()] if other.strip() else []) + list(SHELF_ALIASES.get(name, ()))))   # plus the built-in aliases
        return [(l, tuple(v)) for l, v in rows]
    return [(l, tuple((t, list(SHELF_ALIASES.get(t, ()))) for t in ts)) for l, ts in SHELF_TOP10]


def shelves_apply(repo, games):
    """2.15: "shelf" on each matched game's head copy. Returns ({letter: [ids]}, [titles not found])"""
    rank = {"Games": 0, "Arcade": 1, None: 2, "Indie": 3, "Demos": 9}
    index = {}
    for it in games:
        if item_kind(it) != "game" or it.get("section") != "xbox360" or is_demo(it):
            continue
        head = it.get("copy_group") or it["id"]
        for k in gkeys(it.get("title")):
            index.setdefault(k, []).append((rank.get(it.get("collection"), 2), head))
    by_id = {it["id"]: it for it in games}
    for it in games:
        it.pop("shelf", None)
    rows, missing, tags = {}, [], {}
    for letter, titles in shelf_list(repo):
        got = rows.setdefault(letter, [])
        for title, other in titles:
            hit = None
            for name in [title] + list(other):
                for k in gkeys(name):
                    if k in index:
                        hit = sorted(index[k])[0][1]
                        break
                if hit:
                    break
            if not hit or hit not in by_id:
                missing.append("%s: %s" % (letter, title))
                continue
            if hit in got or len(got) >= 10:
                continue
            got.append(hit)
            tags.setdefault(hit, []).append("%s%d" % (letter, len(got)))
    for hid, t in tags.items():
        by_id[hid]["shelf"] = " ".join(t)
    return {l: v for l, v in rows.items() if v}, missing


# ------------------------------------------------------------------ 2.14: every cover in art_pack.zip
PACK_QUALITIES = (85, 82, 80, 78, 75, 72, 70, 65, 60)


def pack_fit(art, items, cap, have_pil):
    """2.14: art_pack.zip with every picture when it can be done: when the pictures don't fit under cap as they are,
    the pack's copies are saved again at a lower JPEG quality (the highest of PACK_QUALITIES that fits; art/ keeps the
    full-quality files the store fetches one by one). -> ([(name in the zip, bytes)], left_out, quality or None)"""
    def cost(n, size):
        return 30 + n + size + 46 + n

    names = [(rel, src, len(rel.encode("utf-8"))) for rel, src in art]
    full = 22 + sum(cost(n, os.path.getsize(src)) for rel, src, n in names)
    if cap is None or full <= cap:
        return [(rel, None) for rel, src, n in names], [], None
    if not have_pil:
        picked, left = pack_pick(art, items, cap)
        return [(rel, None) for rel, src in picked], left, None
    import io
    from PIL import Image

    def enc(src, q):
        with open(src, "rb") as f:
            orig = f.read()
        try:
            im = Image.open(io.BytesIO(orig))
            im.load()
            b = io.BytesIO()
            im.convert("RGB").save(b, "JPEG", quality=q, optimize=True, progressive=False, subsampling="4:2:0")
            d = b.getvalue()
        except (OSError, ValueError):
            return orig
        return d if len(d) < len(orig) else orig
    step = max(1, len(names) // 300)
    sample = names[::step]
    samp_full = sum(os.path.getsize(src) for rel, src, n in sample) or 1
    last = None
    for q in PACK_QUALITIES:
        est = full * sum(len(enc(src, q)) for rel, src, n in sample) / samp_full
        if est > cap * 1.02 and q != PACK_QUALITIES[-1]:
            continue
        data = [(rel, enc(src, q)) for rel, src, n in names]
        total = 22 + sum(cost(len(rel.encode("utf-8")), len(d)) for rel, d in data)
        last = (q, data, total)
        if total <= cap:
            return data, [], q
    q, data, total = last
    byrel = dict(data)                                 # even the lowest quality is too big: the 2.13 order, smaller pictures
    picked, left, tot = [], [], 22
    rankd = {rel: k for k, (rel, _) in enumerate(pack_pick(art, items, None)[0])}
    for rel, src in sorted(art, key=lambda e: rankd.get(e[0], 0)):
        c = cost(len(rel.encode("utf-8")), len(byrel[rel]))
        if tot + c <= cap:
            picked.append((rel, byrel[rel]))
            tot += c
        else:
            left.append((rel, src))
    return picked, left, q


def pack_zip(path, entries, srcs):
    """live_zip for (name, bytes or None) entries - None = the file in srcs[name] as it is. Byte-identical when the
    pictures are: sorted names, fixed dates, stored."""
    import zipfile
    tmp = path + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for arc, d in sorted(entries, key=lambda e: e[0]):
            zi = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zi.external_attr = 0o644 << 16
            if d is None:
                with open(srcs[arc], "rb") as f:
                    d = f.read()
            z.writestr(zi, d)
    os.replace(tmp, path)


def gitignore_fix(repo, leave):
    """2.14: a .gitignore that lists art_pack.zip keeps it off GitHub (the consoles then get HTTP 404 and load every
    cover one by one): that line is taken out, and the genre cache is added to the local caches"""
    p = os.path.join(repo, ".gitignore")
    if not os.path.exists(p):
        return
    with open(p, "rb") as f:
        raw = f.read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    lines = raw.decode("utf-8", "replace").splitlines()
    hit = [ln for ln in lines if ln.strip().lstrip("/") in ("art_pack.zip", "art_pack*.zip", "*.zip")]
    if leave:
        if hit:
            print("  note: .gitignore lists %s - art_pack.zip won't be pushed and the consoles load every cover one by one "
                  "(without --leave-gitignore build.bat takes that line out)" % hit[0].strip())
        return
    new = [ln for ln in lines if ln not in hit]
    if GENRE_CACHE not in [ln.strip() for ln in new]:
        new += ["", "# build.bat's genre list and disc-header cache (made again when missing; 2.14)", GENRE_CACHE]
    if new != lines:
        with open(p + ".part", "wb") as f:
            f.write(nl.join(x.encode("utf-8") for x in new) + nl)
        os.replace(p + ".part", p)
        if hit:
            print("  .gitignore: took out \"%s\" - art_pack.zip fits under GitHub's limit now and has to be pushed "
                  "(the consoles got HTTP 404 for it)" % hit[0].strip())


def main_live(argv):
    ap = argparse.ArgumentParser(prog="build_catalog.py live", description="Build the Artemis 360 Live Catalog (catalog.json, art_pack.zip, version.txt) from entries/ and raw_art/.")
    ap.add_argument("repo", help="the Artemis360-Catalog folder (has entries/ and raw_art/)")
    ap.add_argument("--catalog-id", default="artemis360-catalog")
    ap.add_argument("--name", default="Artemis 360 Catalog")
    ap.add_argument("--check-links", action="store_true", help="ask each archive_url's server for its size (fills a missing size_bytes, reports broken links)")
    ap.add_argument("--compute-sha256", action="store_true", help="with --check-links: download and hash files that have no sha256")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--keep-going", action="store_true", help="leave out entries with problems instead of stopping")
    ap.add_argument("--unity-covers", choices=("all", "retail", "off"), default="all",
                    help="fetch missing covers from XboxUnity by title_id: all entries (default), retail only (games, title updates, DLC "
                         "and everything in the xbox360 / og_xbox sections), or off")
    ap.add_argument("--refresh-unity", action="store_true", help="ask XboxUnity again for titles it had no cover for")
    ap.add_argument("--no-placeholders", action="store_true", help="no Night Hunt placeholder for entries without a cover")
    ap.add_argument("--pack-title-covers", action="store_true",
                    help="put the games' covers that title updates use (art/titles) in art_pack.zip too; by default the store "
                         "fetches each one when it's first shown")
    ap.add_argument("--pack-max-mb", type=float, default=PACK_MAX_MB, metavar="MB",
                    help="2.13: the most art_pack.zip may hold, in MiB (default %g: GitHub refuses files over 100); the pictures "
                         "that don't fit stay in art/ and the store fetches each when it's first shown. 0 = no pack" % PACK_MAX_MB)
    ap.add_argument("--no-pack-recompress", action="store_true",
                    help="2.14: don't save the pack's covers again at a lower JPEG quality to fit every picture under "
                         "--pack-max-mb (the 2.13 way: the pictures that don't fit load one by one)")
    ap.add_argument("--leave-gitignore", action="store_true",
                    help="2.14: don't take an art_pack.zip line out of .gitignore (only say so)")
    ap.add_argument("--no-wikipedia", action="store_true",
                    help="2.14: don't ask Wikipedia for the Xbox 360 games' genres (title rules and genres.txt only)")
    ap.add_argument("--refresh-genres", action="store_true", help="2.14: ask Wikipedia for the genre lists again now "
                    "(otherwise once every %d days)" % WIKI_DAYS)
    ap.add_argument("--read-headers", choices=("copies", "all", "off"), default="copies",
                    help="2.14: read the disc media ID from each download's package header (two small requests per zip, "
                         "kept in %s): games with more than one copy (default), all games, or off" % GENRE_CACHE)
    ap.add_argument("--refresh-headers", action="store_true", help="2.14: read every disc header again (2.16: and every default.xex region)")
    ap.add_argument("--read-xex", choices=("copies", "off"), default="copies",
                    help="2.16: read the region mask from default.xex inside each copy's GOD package (games with more than one "
                         "copy; a few small requests per zip, kept in %s for good)" % GENRE_CACHE)
    ap.add_argument("--xex-budget-mib", type=int, default=48, help=argparse.SUPPRESS)
    ap.add_argument("--header-workers", type=int, default=8, help=argparse.SUPPRESS)
    ap.add_argument("--redump", metavar="DAT", help="2.14: Redump's Xbox 360 DAT (.dat or .zip) for region and language "
                    "labels; by default one named '...Xbox 360...' in the folder or in redump\\ is used when it's there")
    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    print("build_catalog %s (Live Catalog) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
    repo = a.repo
    ed, raw = os.path.join(repo, "entries"), os.path.join(repo, "raw_art")
    if not os.path.isdir(ed):
        print("No entries folder in %s - make %s with one .json file per item." % (repo, ed))
        return 1
    try:
        import PIL  # noqa: F401
        have_pil = True
    except ImportError:
        have_pil = False
    items, ids, problems, art, shots_made = [], set(), 0, [], 0
    ucache_path = os.path.join(repo, ".unity_cache.json")
    try:
        with open(ucache_path, encoding="utf-8") as f:
            ucache = json.load(f)
    except (OSError, ValueError):
        ucache = {}
    ustats = {"fetched": 0, "none_tids": set(), "mem": {}, "unreachable": 0, "placeholders": 0, "why": ""}
    names = sorted(n for n in os.listdir(ed) if n.lower().endswith(".json"))
    tdir = os.path.join(ed, TU_DIR)
    if os.path.isdir(tdir):                    # 2.3: what pull_tus.bat / pull_all_tus.bat made
        names += sorted(TU_DIR + "/" + n for n in os.listdir(tdir) if n.lower().endswith(".json"))
    acache_path = os.path.join(repo, ".art_cache.json")
    try:
        with open(acache_path, encoding="utf-8") as f:
            acache = json.load(f)
    except (OSError, ValueError):
        acache = {}
    acache_new = {}

    def picture(src, dst, size):
        """live_picture, skipped when the source is the one made last time (2.3: thousands of covers)"""
        k = os.path.relpath(dst, repo).replace("\\", "/")
        st = os.stat(src)
        sig = [os.path.relpath(src, repo).replace("\\", "/"), st.st_size, st.st_mtime_ns, list(size), VERSION]
        if acache.get(k) == sig and os.path.exists(dst):
            acache_new[k] = sig
            return
        live_picture(src, dst, size)
        acache_new[k] = sig

    def hd_picture(src, dst):
        """2.7: live_hd, skipped when the source is the one made last time"""
        k = os.path.relpath(dst, repo).replace("\\", "/")
        st = os.stat(src)
        sig = [os.path.relpath(src, repo).replace("\\", "/"), st.st_size, st.st_mtime_ns, "hd", VERSION]
        if acache.get(k) == sig and os.path.exists(dst):
            acache_new[k] = sig
            return
        live_hd(src, dst)
        acache_new[k] = sig

    def placeholder(it, dst):
        k = os.path.relpath(dst, repo).replace("\\", "/")
        sig = ["placeholder", it["id"], it.get("title"), it.get("kind"), it.get("section"), VERSION]
        if acache.get(k) == sig and os.path.exists(dst):
            acache_new[k] = sig
            return
        live_save(night_hunt_cover(repo, it), dst, COVER)
        acache_new[k] = sig
    art_index = live_art_index(raw)
    comm_index = community_index(repo)               # 2.7
    cstats = {"cover": 0, "banner": 0, "shots": 0, "entries": 0, "beaten": [], "unused": set(comm_index)}
    hd_keep = set()
    raw_titles = os.path.join(repo, *RAW_TITLES)
    unity_dir = os.path.join(raw, "xboxunity")       # 2.7: XboxUnity's covers, by title ID (pushed)

    def unity_known(tid):
        """2.7: XboxUnity's cover for a title ID that is already here: raw_art/xboxunity, then raw_art/titles"""
        return [os.path.join(d, tid + x) for d in (unity_dir, raw_titles) for x in (".jpg", ".png", ".jpeg") if os.path.exists(os.path.join(d, tid + x))]
    title_art, art_titles, tstats = {}, [], {"cover": 0, "placeholder": 0, "game": 0, "missing": set(), "budget": 40, "entries": 0, "tids": set()}
    loaded = []
    for n in names:
        try:
            with open(os.path.join(ed, n), encoding="utf-8-sig") as f:
                e = json.load(f)
        except (OSError, ValueError) as x:
            print("  %s: not valid JSON - %s" % (n, x))
            problems += 1
            continue
        if not isinstance(e, dict):
            print("  %s: must be one JSON object {...}" % n)
            problems += 1
            continue
        loaded.append((n, e))
    # 2.2: title updates last, so they can share their game's cover (one picture per title ID, not one each)
    loaded.sort(key=lambda ne: (ne[1].get("kind") == "title_update" or ne[1].get("package_type") in ("raw_tu", "title_update"), ne[0]))
    tid_cover = {}

    def title_cover(tid, game):
        """2.3: one cover per game for its title updates: its game entry's, raw_art/titles/<TID>, XboxUnity (a few
        per build - pull_all_tus.bat fetches the rest), else a placeholder with the game's name -> (url, what)"""
        if tid in tid_cover:
            tstats["game"] += 1
            return tid_cover[tid], "its game's cover"
        src = tid_raw_cover(repo, tid)
        if not src and have_pil and a.unity_covers != "off" and ustats["unreachable"] < 2:
            if tstats["budget"] > 0:
                tstats["budget"] -= 1
                if unity_fetch_cover(raw_titles, tid, tid, ucache, a, ustats, dst=os.path.join(raw_titles, tid + ".jpg")):
                    src = os.path.join(raw_titles, tid + ".jpg")
            elif tid not in ustats["none_tids"]:
                tstats["missing"].add(tid)
        dst = os.path.join(repo, "art", "titles", tid + ".jpg")
        url = "art/titles/%s.jpg" % tid
        if src and have_pil:
            picture(src, dst, COVER)
            art_titles.append((url, dst))
            tstats["cover"] += 1
            return url, "cover"
        if have_pil and not a.no_placeholders:
            placeholder({"id": "title-" + tid.lower(), "title": game, "kind": "title_update", "section": "xbox360"}, dst)
            art_titles.append((url, dst))
            tstats["placeholder"] += 1
            return url, "placeholder cover"
        return None, None
    tu_notes = []
    for n, e in loaded:
        e.setdefault("id", os.path.splitext(os.path.basename(n))[0].lower())
        it, bad, warn = live_check(e, os.path.basename(n))
        if it.get("id") in ids:
            bad.append("id: %s is used by another entry" % it["id"])
        if bad:
            problems += 1
            print("  %s: %s" % (n, "; ".join(bad)))
            continue
        ids.add(it["id"])
        iid = it["id"]
        pics = art_index.get(iid) or {"cover": None, "banner": None, "shots": []}
        made = []
        quiet = n.startswith(TU_DIR + "/")         # 2.3: pulled title updates are summed up, not listed one by one
        if any([pics["cover"], pics["banner"], pics["shots"]]) and not have_pil:
            print("  %s: pictures in raw_art need Pillow - run: py -m pip install pillow" % n)
            return 1
        kind = it.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(it.get("section"), "game")
        if kind == "title_update" and not pics["cover"] and not it.get("boxart_url") and it.get("title_id"):
            tid = it["title_id"]
            if tid not in title_art:
                title_art[tid] = title_cover(tid, re.sub(r"\s*\u00b7\s*Title Update \d+$", "", it["title"]))
            elif title_art[tid][1] == "its game's cover":
                tstats["game"] += 1
            if title_art[tid][0]:
                it["boxart_url"] = title_art[tid][0]
                made.append(title_art[tid][1])
        # 2.7: raw_art (yours) -> community_art/<id>, then community_art/<TITLEID> -> XboxUnity -> placeholder, per picture
        tid = it.get("title_id")
        com = [c for c in (comm_index.get(iid.lower()), comm_index.get(tid.lower()) if tid else None) if c]
        for key in (iid.lower(), (tid or "").lower()):
            cstats["unused"].discard(key)
        unity_raw = None
        if pics["cover"] and tid:                     # 2.6 and older copied XboxUnity's cover into raw_art
            for t in unity_known(tid):
                if same_file(t, pics["cover"]):
                    unity_raw = pics["cover"]
                    break
        credit = None
        com_cover = next((c for c in com if c["cover"]), None)
        if kind != "title_update" and com_cover and pics["cover"] and not unity_raw:
            cstats["beaten"].append(iid)
        if kind != "title_update" and com_cover and (not pics["cover"] or unity_raw):
            pics = dict(pics, cover=com_cover["cover"])
            credit = credit or com_cover["credit"]
            made.append("cover from community_art")
            cstats["cover"] += 1
            unity_raw = None
        if not pics["banner"]:
            com_banner = next((c for c in com if c["banner"]), None)
            if com_banner:
                pics = dict(pics, banner=com_banner["banner"])
                credit = credit or com_banner["credit"]
                made.append("banner from community_art")
                cstats["banner"] += 1
        if not pics["shots"]:
            com_shots = next((c for c in com if c["shots"]), None)
            if com_shots:
                pics = dict(pics, shots=com_shots["shots"])
                credit = credit or com_shots["credit"]
                cstats["shots"] += len(com_shots["shots"])
        if credit:
            cstats["entries"] += 1
            if not it.get("art_by"):
                it["art_by"] = credit
        if unity_raw:
            made.append("cover from XboxUnity")
        if (kind != "title_update" and not pics["cover"] and not it.get("boxart_url") and it.get("title_id") and have_pil and a.unity_covers != "off" and
                (a.unity_covers == "all" or kind in ("game", "title_update", "dlc") or it.get("section") in COVER_SECTIONS)):
            # 2.4: the same XboxUnity cover for Xbox 360 and Original Xbox entries (an XBE's title ID works the same as a
            # XEX's: 5454000E GTA III, 54540073 Vice City, 545400A3 / 54540086 San Andreas); one pull_all_tus.bat already
            # fetched (raw_art/titles/<TID>) is used without asking again. 2.7: kept in raw_art/titles only (a copy in
            # raw_art would beat community art later); raw_art/xboxunity is pushed with the repo, raw_art/titles is not
            known = unity_known(tid)
            have = known[0] if known else None
            from_titles = bool(have) and not have.startswith(unity_dir + os.sep)
            if from_titles:
                import shutil                             # pulled into the local cache: keep a copy that is pushed
                os.makedirs(unity_dir, exist_ok=True)
                keep = os.path.join(unity_dir, tid + os.path.splitext(have)[1].lower().replace(".jpeg", ".jpg"))
                shutil.copyfile(have, keep)
                have = keep
            if have:
                pics = dict(pics, cover=have)
                made.append("cover from XboxUnity")
                # raw_art/titles = pulled by pull_tus / pull_all_tus; raw_art/xboxunity = fetched earlier (this build or
                # a past one) for this title ID, so entries that share a game's ID ask XboxUnity once
                k = "reused" if from_titles else "shared"
                ustats[k] = ustats.get(k, 0) + 1
            elif ustats["unreachable"] < 2 and unity_fetch_cover(unity_dir, iid, tid, ucache, a, ustats, dst=os.path.join(unity_dir, tid + ".jpg")):
                pics = dict(pics, cover=os.path.join(unity_dir, tid + ".jpg"))
                made.append("cover from XboxUnity")
        if pics["cover"]:
            picture(pics["cover"], os.path.join(repo, "art", iid + "_cover.jpg"), COVER)
            it["boxart_url"] = "art/%s_cover.jpg" % iid
            art.append(("art/%s_cover.jpg" % iid, os.path.join(repo, "art", iid + "_cover.jpg")))
            if not any(m.startswith("cover from") for m in made):
                made.append("cover")
            if it.get("title_id") and kind in ("game", "title_update"):
                tid_cover.setdefault(it["title_id"], it["boxart_url"])
            if kind not in ("title_update", "dlc"):           # 2.7: full size, for Download Artwork (Aurora)
                hd_picture(pics["cover"], os.path.join(repo, "art", "hd", iid + "_cover.jpg"))
                it["cover_hd_url"] = "art/hd/%s_cover.jpg" % iid
                hd_keep.add(iid + "_cover.jpg")
        elif not it.get("boxart_url") and have_pil and not a.no_placeholders:
            placeholder(it, os.path.join(repo, "art", iid + "_cover.jpg"))
            it["boxart_url"] = "art/%s_cover.jpg" % iid
            it["cover_placeholder"] = True                    # 2.7: never put over a dashboard's own cover
            art.append(("art/%s_cover.jpg" % iid, os.path.join(repo, "art", iid + "_cover.jpg")))
            made.append("placeholder cover")
            ustats["placeholders"] += 1
        if pics["banner"]:
            picture(pics["banner"], os.path.join(repo, "art", iid + "_banner.jpg"), BANNER)
            it["banner_url"] = "art/%s_banner.jpg" % iid
            art.append(("art/%s_banner.jpg" % iid, os.path.join(repo, "art", iid + "_banner.jpg")))
            made.append("banner")
        if pics["shots"]:
            it["screenshots"] = []
            for k, sp in enumerate(pics["shots"], 1):
                picture(sp, os.path.join(repo, "shots", "%s_%d.jpg" % (iid, k)), SHOT)
                it["screenshots"].append("shots/%s_%d.jpg" % (iid, k))
                shots_made += 1
            made.append("%d screenshot%s" % (len(pics["shots"]), "" if len(pics["shots"]) == 1 else "s"))
        if a.check_links:
            size, range_ok, final, note = probe(it["archive_url"], a.timeout)
            if size is None:
                warn.append("archive_url: %s" % (note or "no answer"))
            else:
                if "size_bytes" in it and it["size_bytes"] != size:
                    warn.append("size_bytes says %s, the server says %s - using the server's" % (format(it["size_bytes"], ","), format(size, ",")))
                it["size_bytes"] = size
                if not range_ok:
                    warn.append("the server doesn't do Range: no resume, one connection")
                if a.compute_sha256 and "sha256" not in it:
                    try:
                        it["sha256"] = compute_sha256(it["archive_url"], size, a.timeout)
                    except (urllib.error.URLError, OSError) as x:
                        warn.append("couldn't hash it: %s" % x)
        items.append(it)
        if quiet:
            tstats["entries"] += 1
            tstats["tids"].add(it.get("title_id"))
            if any(w.startswith("no sha256 or sha1") for w in warn):    # 2.5: summed up below instead of one note each
                tstats["nohash"] = tstats.get("nohash", 0) + 1
                warn = [w for w in warn if not w.startswith("no sha256 or sha1")]
            tu_notes += ["%s: %s" % (iid, w) for w in warn]
            continue
        print("  %-22s %-9s %s%s" % (iid, it["section"], it["title"], " (+ %s)" % ", ".join(made) if made else ""))
        for w in warn:
            print("      note: %s" % w)
    if tstats["entries"]:
        bits = ["%s for %s game%s" % (format(tstats["entries"], ","), format(len(tstats["tids"]), ","), "" if len(tstats["tids"]) == 1 else "s")]
        cov = []
        if tstats["cover"]:
            cov.append("%s cover%s" % (format(tstats["cover"], ","), "" if tstats["cover"] == 1 else "s"))
        if tstats["placeholder"]:
            cov.append("%s placeholder%s" % (format(tstats["placeholder"], ","), "" if tstats["placeholder"] == 1 else "s"))
        if cov:
            bits.append("game covers: " + ", ".join(cov) + (" (in art_pack.zip)" if a.pack_title_covers else " (the store fetches each one when it's shown)"))
        if tstats.get("nohash"):
            bits.append("%s without a hash (XboxUnity's hashes aren't the files' SHA-1s; the store checks each file's header "
                        "before installing it)" % format(tstats["nohash"], ","))
        print("  title updates (entries\\%s): %s" % (TU_DIR, "; ".join(bits)))
        for w in tu_notes[:5]:
            print("      note: %s" % w)
        if len(tu_notes) > 5:
            print("      ... %d more notes on title update entries" % (len(tu_notes) - 5))
        if tstats["missing"]:
            print("      %s game%s have no cover yet - pull_all_tus.bat (or pull_tus.bat) fetches them" % (
                format(len(tstats["missing"]), ","), "" if len(tstats["missing"]) == 1 else "s"))
    ustats["placeholders"] += tstats["placeholder"]       # 2.3: + the one-per-game placeholders title updates share
    if ustats["fetched"] or ustats["none_tids"] or ustats["unreachable"] or ustats["placeholders"] or ustats.get("reused") or ustats.get("shared"):
        bits = []
        if ustats["fetched"]:
            bits.append("%d cover%s fetched (kept in raw_art)" % (ustats["fetched"], "" if ustats["fetched"] == 1 else "s"))
        if ustats.get("reused"):
            bits.append("%d taken from raw_art\\titles (pulled before, not asked again)" % ustats["reused"])
        if ustats.get("shared"):
            bits.append("%d already in raw_art\\xboxunity (not asked again)" % ustats["shared"])
        if ustats["none_tids"]:
            bits.append("%d title%s without a cover there" % (len(ustats["none_tids"]), "" if len(ustats["none_tids"]) == 1 else "s"))
        if ustats.get("errors"):
            bits.append("XboxUnity isn't answering cover requests properly (%s) - stopped asking for this build; nothing was "
                        "marked as missing, so the next build asks again" % ustats["why"].replace("error: ", ""))
        elif ustats["unreachable"]:
            bits.append("XboxUnity not reachable (%s) - tried again next build" % ustats["why"].replace("unreachable: ", ""))
        if ustats["placeholders"]:
            bits.append("%d placeholder cover%s made" % (ustats["placeholders"], "" if ustats["placeholders"] == 1 else "s"))
        print("  covers: " + "; ".join(bits))
    if comm_index:                                # 2.7
        bits = []
        if cstats["cover"]:
            bits.append("%d cover%s" % (cstats["cover"], "" if cstats["cover"] == 1 else "s"))
        if cstats["banner"]:
            bits.append("%d banner%s" % (cstats["banner"], "" if cstats["banner"] == 1 else "s"))
        if cstats["shots"]:
            bits.append("%d screenshot%s" % (cstats["shots"], "" if cstats["shots"] == 1 else "s"))
        print("  community_art: %s%s" % (", ".join(bits) or "nothing used", " (%d credited)" % cstats["entries"] if cstats["entries"] else ""))
        for iid in cstats["beaten"][:5]:
            print("      note: %s - raw_art's cover comes first; if raw_art\\%s_cover.* came from XboxUnity (build_catalog 2.6 "
                  "and older copied it there), delete it so community_art\\%s is used" % (iid, iid, iid))
        unused = sorted(k for k in cstats["unused"] if not TID.match(k))
        for k in unused[:5]:
            print("      note: community_art\\%s matches no entry id (folder names are entry ids or 8-hex title IDs)" % k)
    try:
        with open(ucache_path + ".part", "w", encoding="utf-8") as f:
            json.dump(ucache, f, indent=1, sort_keys=True)
        os.replace(ucache_path + ".part", ucache_path)
    except OSError:
        pass
    if problems and not a.keep_going:
        print("Stopped: %d entr%s with problems (fix them, or --keep-going to leave them out). Nothing was written." % (problems, "y" if problems == 1 else "ies"))
        return 1
    labels_apply(repo, items, a, time.strftime("%Y-%m-%d"))   # 2.14: categories, regions, copies, best sellers
    ranks = {}
    for it in items:
        r = it.get("featured_rank", 0)
        if r:
            ranks.setdefault(r, []).append(it["id"])
    for r, who in sorted(ranks.items()):
        if len(who) > 1:
            print("  note: featured_rank %d is used by %s - they show in file order" % (r, ", ".join(who)))
    # the XboxUnity game directory (pull_titles.bat): each game's cover the way the store shows it, in art/titles
    try:
        idoc, ititles = index_load(repo)
    except ValueError as x:
        print("Stopped: %s. Nothing was written." % x)
        return 1
    isha = icount = icov = 0
    if idoc is not None:
        have_rel = {u for u, _ in art_titles}
        for t in ititles:
            tid = t["title_id"]
            rel = "art/titles/%s.jpg" % tid
            dst = os.path.join(repo, "art", "titles", tid + ".jpg")
            t.pop("cover_url", None)
            src = tid_raw_cover(repo, tid)
            if src and have_pil:
                if rel not in acache_new:
                    picture(src, dst, COVER)
                t["cover_url"] = rel
            elif isinstance(acache_new.get(rel), list) and acache_new[rel][0] != "placeholder":
                t["cover_url"] = rel
            elif os.path.exists(dst) and isinstance(acache.get(rel), list) and acache[rel][0] != "placeholder":
                acache_new[rel] = acache[rel]                # a cover made before; its source isn't on this PC
                t["cover_url"] = rel
            if t.get("cover_url"):
                icov += 1
                if rel not in have_rel:
                    art_titles.append((rel, dst))
                    have_rel.add(rel)
        isha, icount = index_write(repo, ititles, idoc.get("source") or "XboxUnity title list (metadata only - no download links)")
        print("  game directory (%s): %s games, %s with a cover" % (INDEX_FILE, format(icount, ","), format(icov, ",")))
    # 2.3: compact, one item per line - about a third smaller than indented, and still easy to diff
    head = json.dumps({"schema": "artemis.catalog/1", "catalog_id": a.catalog_id, "name": a.name}, ensure_ascii=False, separators=(",", ":"))
    body = head[:-1] + ',"items":[\n' + ",\n".join(json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items) + "\n]}\n"
    cpath = os.path.join(repo, "catalog.json")
    with open(cpath + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.replace(cpath + ".part", cpath)
    ppath = os.path.join(repo, "art_pack.zip")
    title_keep = {os.path.basename(p) for _, p in art_titles}
    if a.pack_title_covers:
        art = art + art_titles
    # 2.13: the pack stops at --pack-max-mb (GitHub refuses a file over 100 MiB); art/ keeps every picture either way
    cap = None if a.pack_max_mb < 0 else int(a.pack_max_mb * (1 << 20))
    pq = None
    if art and cap != 0:                     # 2.14: every picture, saved again at a lower JPEG quality when needed
        pack, left_out, pq = pack_fit(art, items, cap, have_pil and not a.no_pack_recompress)
    else:
        pack, left_out = [], list(art)
    if pack:
        pack_zip(ppath, pack, dict(art))
        if os.path.getsize(ppath) > (cap if cap is not None else GITHUB_FILE_MAX):
            print("  note: art_pack.zip is %s bytes - over %s" % (format(os.path.getsize(ppath), ","),
                  "the --pack-max-mb limit" if cap is not None else "GitHub's 100 MiB limit: the push will be refused"))
    elif os.path.exists(ppath):
        os.remove(ppath)                     # no pictures in the pack: no pack, and version.txt names none
    # pictures no entry uses any more
    for sub, keep in (("art", {os.path.basename(p) for _, p in art}), (os.path.join("art", "titles"), title_keep), (os.path.join("art", "hd"), hd_keep),
                      ("shots", {os.path.basename(s) for it in items for s in it.get("screenshots", []) if s.startswith("shots/")})):
        d = os.path.join(repo, sub)
        if os.path.isdir(d):
            for n in os.listdir(d):
                if n.lower().endswith(".jpg") and n not in keep:
                    os.remove(os.path.join(d, n))
    try:
        with open(acache_path + ".part", "w", encoding="utf-8") as f:
            json.dump(acache_new, f, separators=(",", ":"), sort_keys=True)
        os.replace(acache_path + ".part", acache_path)
    except OSError:
        pass
    csha = sha256_file(cpath)
    psha, psize = (sha256_file(ppath), os.path.getsize(ppath)) if pack else ("", 0)
    vpath = os.path.join(repo, "version.txt")
    built = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    own = ("version", "catalog_sha256", "art_pack_sha256", "art_pack_size", "items", "built", "index_sha256", "index_titles",
           "art_pack_pictures", "art_pack_quality")
    foreign = []                                     # other tools' lines (build_dlc: dlc_*, build_ia: ia_*): kept as they are
    try:
        with open(vpath, encoding="utf-8") as f:
            old = f.read()
        if ("catalog_sha256=" + csha) in old and ("art_pack_sha256=" + psha) in old and (not isha or ("index_sha256=" + isha) in old):
            m = re.search(r"^built=(\S+)", old, re.M)
            built = m.group(1) if m else built
        foreign = [ln for ln in old.splitlines() if "=" in ln and not ln.lstrip().startswith("#") and ln.split("=", 1)[0].strip() not in own]
    except OSError:
        pass
    ver = hashlib.sha256((csha + psha + (isha or "")).encode()).hexdigest()[:12]
    with open(vpath, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Artemis360-Catalog - read by the store at every start; made by build_catalog.py %s (created by V\u00a3XN\u00d8IR)\n" % VERSION)
        f.write("version=%s\ncatalog_sha256=%s\nart_pack_sha256=%s\nart_pack_size=%d\nitems=%d\nbuilt=%s\n" % (ver, csha, psha, psize, len(items), built))
        if isha:
            f.write("index_sha256=%s\nindex_titles=%d\n" % (isha, icount))
        if pack:                                     # 2.14: for people reading the file; the store doesn't need them
            f.write("art_pack_pictures=%d\n" % len(pack))
            if pq:
                f.write("art_pack_quality=%d\n" % pq)
        f.write("".join(ln + "\n" for ln in foreign))
    print("Wrote catalog.json (%d item%s, %s bytes), %s, %d screenshot%s, version.txt (version %s)." % (
        len(items), "" if len(items) == 1 else "s", format(len(body.encode("utf-8")), ","),
        ("art_pack.zip (%d picture%s, %s bytes)" % (len(pack), "" if len(pack) == 1 else "s", format(psize, ",")) if pack else
         "no art_pack.zip (--pack-max-mb 0)" if art else "no art_pack.zip (no pictures in raw_art yet)"),
        shots_made, "" if shots_made == 1 else "s", ver))
    if pq and not left_out:                          # 2.14
        print("  art_pack.zip holds all %s pictures, saved again at JPEG quality %d so it stays under %s MiB (GitHub "
              "refuses files over 100 MiB); art/ keeps them at full quality." % (format(len(pack), ","), pq, "%g" % a.pack_max_mb))
    if pack:
        gitignore_fix(repo, a.leave_gitignore)       # 2.14: an art_pack.zip line there kept the pack off GitHub
    if left_out and pack:                            # 2.13
        print("  art_pack.zip holds %s of %s pictures (it stops at %s MiB: GitHub refuses files over 100 MiB); the other %s "
              "stay in art/ and the store fetches each the first time it's shown." % (
                  format(len(pack), ","), format(len(art), ","), "%g" % a.pack_max_mb, format(len(left_out), ",")))
    print("Next: commit and push the folder (catalog.json, version.txt%s%s). Consoles pick it up at their next start." % (
        ", art_pack.zip, art/ (with art/hd), shots/" if art else "", ", %s, art/titles/" % INDEX_FILE if isha else ""))
    return 0


# ------------------------------------------------------------------ 2.2: title updates from XboxUnity
TU_LIST = "tu_titles.txt"
TU_TEMPLATE = """# tu_titles.txt - the games pull_tus.bat gets official title updates for (from XboxUnity).
# One title ID per line. Add disc media IDs after it to get only the updates for those discs;
# with none, every disc version XboxUnity knows gets its newest update.
# '#' starts a comment.
#
# Remove the # at the start of a line below to use it:
#
#415608C3              # Call of Duty: Black Ops II, every disc version
#415608C3 05C7492A     # Black Ops II, just the disc with media ID 05C7492A
#
# Your game's media ID: Artemis shows it next to each title update on the game's page
# ("disc ..."), and Aurora shows it under the game's details.
"""
TU_HDR = 0x491          # enough of the STFS header for the fields read below


def tu_titles(path):
    """-> ([(title ID, set of media IDs or None, line number)], [(line number, text that isn't a title ID)])"""
    out, other = [], []
    with open(path, encoding="utf-8-sig") as f:
        for no, line in enumerate(f, 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            bits = line.replace(",", " ").split()
            if TID.match(bits[0]) and all(TID.match(b) for b in bits[1:]):
                media = {b.upper() for b in bits[1:]} or None
                for k, (t, m, _) in enumerate(out):
                    if t == bits[0].upper():          # the same game twice: the media lists add up
                        out[k] = (t, None if m is None or media is None else m | media, out[k][2])
                        break
                else:
                    out.append((bits[0].upper(), media, no))
            else:
                other.append((no, line))
    return out, other


def tu_header(b):
    """the fields of a title update's STFS header, or None when it isn't one"""
    if len(b) < TU_HDR or b[:4] not in (b"LIVE", b"PIRS", b"CON "):
        return None
    be = lambda o: int.from_bytes(b[o:o + 4], "big")
    name = b[0x411:0x491].decode("utf-16-be", "replace").split("\x00", 1)[0].strip()
    return {"magic": b[:4].decode("ascii").strip(), "content_type": be(0x344), "media_id": "%08X" % be(0x354),
            "version": be(0x358), "base_version": "%08X" % be(0x35C), "title_id": "%08X" % be(0x360), "name": name}


def tu_disposition(cd):
    if not cd:
        return None
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd) or re.search(r'filename\s*=\s*"([^"]+)"', cd) or \
        re.search(r"filename\s*=\s*([^;]+)", cd)
    if not m:
        return None
    return os.path.basename(urllib.parse.unquote(m.group(1).strip().strip('"')).replace("\\", "/"))


TU_DIR = "title_updates"                 # 2.3: entries\title_updates\ - what pull_tus.bat / pull_all_tus.bat write
RAW_TITLES = ("raw_art", "titles")       # 2.3: one cover per title ID as XboxUnity sent it (a cache: not pushed)
RAW_UNITY = ("raw_art", "xboxunity")     # 2.7: XboxUnity covers by title ID that build.bat fetched (pushed with the repo)


def tid_raw_cover(repo, tid):
    """2.8: a title ID's XboxUnity cover already on this PC: raw_art/titles (pull_tus / pull_all_tus; not pushed), then
    raw_art/xboxunity (build.bat 2.7 and newer; pushed, so it's there on any PC with the repo) -> path or None"""
    for d in (os.path.join(repo, *RAW_TITLES), os.path.join(repo, *RAW_UNITY)):
        for x in (".jpg", ".png", ".jpeg"):
            p = os.path.join(d, tid + x)
            if os.path.exists(p):
                return p
    return None
PULL_GIVE_UP = 10                        # connection failures in a row before a full pull stops asking


class UnityDown(Exception):
    pass


class Unity:
    """Requests to XboxUnity from any number of threads: one shared pace (rate per second), retries with
    backoff on 429 / 5xx / dropped connections (Retry-After honoured, and the pace halves each time), and
    a stop once `give_up` connections in a row have failed. XboxUnity is a community site: be gentle."""

    def __init__(self, base, rate, timeout, give_up):
        import threading
        self.base, self.timeout, self.give_up = base, timeout, give_up
        local = urllib.parse.urlsplit(base).hostname in ("127.0.0.1", "localhost")    # the tests' stand-in only
        self.gap = 1.0 / max(0.5, min(float(rate), 1000.0 if local else 10.0))
        self.next_t = 0.0
        self.lock = threading.Lock()
        self.fails = 0
        self.down = None
        self.stop = threading.Event()
        self.requests = self.retries = self.slowdowns = 0

    def _turn(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next_t)
            self.next_t = t + self.gap
        if t > now:
            time.sleep(t - now)

    def _slow(self, wait):
        with self.lock:
            self.gap = min(self.gap * 2, 2.0)
            self.slowdowns += 1
            self.next_t = max(self.next_t, time.monotonic() + min(wait, 120))

    def fetch(self, url, headers=None, limit=4 << 20, sink=None, deadline=0, attempts=4):
        """-> (status, body (at most `limit` bytes; b"" with sink), response headers, final url).
        2.5: deadline = seconds the whole request may take (0: no limit); attempts = tries in all."""
        h = {"User-Agent": UA, "Accept": "*/*", "Referer": "http://xboxunity.net/"}
        h.update(headers or {})
        last = None
        for attempt in range(attempts):
            if self.stop.is_set():
                raise KeyboardInterrupt
            if self.down:
                raise UnityDown(self.down)
            self._turn()
            with self.lock:
                self.requests += 1
            try:
                with UNITY_OPENER.open(urllib.request.Request(url, headers=h), timeout=self.timeout) as r:    # 2.6
                    if sink:
                        while True:
                            b = r.read(1 << 20)
                            if not b:
                                break
                            sink(b)
                        body = b""
                    else:
                        body = read_capped(r, limit, time.monotonic() + deadline) if deadline else r.read(limit)
                    with self.lock:
                        self.fails = 0
                    return r.status, body, r.headers, r.geturl()
            except urllib.error.HTTPError as x:
                if x.code in (429, 502, 503, 504) and attempt < attempts - 1:
                    ra = (x.headers.get("Retry-After") or "").strip() if x.headers else ""
                    self._slow(float(ra) if ra.isdigit() else 2 ** attempt)
                    with self.lock:
                        self.retries += 1
                    last = x
                    continue
                raise
            except (urllib.error.URLError, OSError) as x:
                if not is_conn_error(x):          # 2.6: "no host given" and the like: not XboxUnity being down, no retry
                    raise
                last = x
                with self.lock:
                    self.fails += 1
                    if self.fails >= self.give_up and not self.down:
                        self.down = str(getattr(x, "reason", x))
                    self.retries += 1
                if self.down:
                    raise UnityDown(self.down)
                if attempt < attempts - 1:
                    time.sleep(min(2 ** attempt, 8))
        if isinstance(last, urllib.error.HTTPError):
            raise last
        raise UnityDown(str(getattr(last, "reason", last)))

    def json(self, page):
        st, body, hd, fin = self.fetch(self.base + page)
        return json.loads(body.decode("utf-8", "replace") or "{}") or {}


class Progress:
    """a progress line every 5 seconds (and at the end) for long phases"""

    def __init__(self, label, total, show):
        self.label, self.total, self.done, self.show = label, total, 0, show
        self.t0 = self.last = time.monotonic()

    def step(self):
        self.done += 1
        now = time.monotonic()
        if self.show and (now - self.last >= 5 or self.done == self.total):
            self.last = now
            el = now - self.t0
            left = el / self.done * (self.total - self.done)
            print("    %s: %s of %s%s" % (self.label, format(self.done, ","), format(self.total, ","),
                                       " (about %s left)" % secs_text(left) if self.done < self.total and el > 4 else ""), flush=True)


def secs_text(s):
    s = int(s + 0.5)
    return "%d s" % s if s < 90 else "%d min" % ((s + 30) // 60)


def run_pool(items, fn, workers, un, prog, tick=None):
    """fn(item) on up to `workers` threads -> [result or the exception it raised], in the items' order.
    Ctrl+C stops it (the threads finish the request they're in, nothing new starts)."""
    import concurrent.futures as cf
    out = [None] * len(items)
    if not items:
        return out
    ex = cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))))
    futs = {ex.submit(fn, it): k for k, it in enumerate(items)}
    pending = set(futs)
    try:
        while pending:
            done, pending = cf.wait(pending, timeout=0.5, return_when=cf.FIRST_COMPLETED)   # short waits: Ctrl+C gets through
            if tick:
                tick()
            for f in done:
                try:
                    out[futs[f]] = f.result()
                except Exception as x:              # noqa: BLE001 - reported per item
                    out[futs[f]] = x
                prog.step()
    except KeyboardInterrupt:
        un.stop.set()
        for f in pending:
            f.cancel()
        ex.shutdown(wait=True)
        raise
    ex.shutdown(wait=True)
    return out


def tu_probe(un, url):
    """-> (info dict or None, why). One small Range request: the exact size, the file name the server
    gives it, and the STFS header (title ID, disc media ID, base version, version, name)."""
    try:
        st, head, hd, fin = un.fetch(url, {"Range": "bytes=0-%d" % (TU_HDR - 1)}, limit=TU_HDR)
    except urllib.error.HTTPError as x:
        return None, "the download answered %d" % x.code
    except UnityDown as x:
        return None, "unreachable: %s" % x
    cr, cl = hd.get("Content-Range") or "", hd.get("Content-Length")
    if st == 206 and "/" in cr and cr.rsplit("/", 1)[1].strip().isdigit():
        size = int(cr.rsplit("/", 1)[1])
    elif st == 200 and cl and cl.isdigit():
        size = int(cl)
    else:
        size = None
    name = tu_disposition(hd.get("Content-Disposition"))
    if not name:
        last = os.path.basename(urllib.parse.urlsplit(fin).path)
        if last and not last.lower().endswith((".php", ".asp", ".aspx", ".html")):
            name = urllib.parse.unquote(last)
    h = tu_header(head)
    if not h:
        return None, "the download isn't an Xbox package (no LIVE/PIRS header)"
    if h["magic"] == "CON":
        return None, "the download is a CON package, not an official (LIVE/PIRS) title update"
    if h["content_type"] != 0x000B0000:
        return None, "the download isn't a title update (content type %08X)" % h["content_type"]
    if not size:
        return None, "the server didn't say how big the file is"
    h.update({"size": size, "file": name if name and FATX_NAME.match(name) and not name.endswith((" ", ".")) else None,
              "server_name": name})
    return h, "ok"


def tu_hash(un, url):
    """-> (sha1 upper, sha256 lower, size) of the whole file"""
    h1, h2, n = hashlib.sha1(), hashlib.sha256(), [0]

    def sink(b):
        h1.update(b)
        h2.update(b)
        n[0] += len(b)
    un.fetch(url, sink=sink)
    return h1.hexdigest().upper(), h2.hexdigest(), n[0]


def tu_title_cover(un, repo, tid, cache, refresh):
    """one cover for a title ID into raw_art\\titles\\<TID>.jpg (the same choice as build.bat makes:
    official first, then the best rated). -> "got" / "have" / "none" / "error: why".
    2.5: "none" (remembered for 30 days) only when XboxUnity answered properly that it has no cover; an HTTP error,
    a timeout or a listed cover that won't download is an "error" and is asked again next time."""
    import io
    dst = os.path.join(repo, *RAW_TITLES, tid + ".jpg")
    if os.path.exists(dst):
        return "have"
    if none_fresh(cache.get(tid), refresh):
        return "none"
    try:
        from PIL import Image
    except ImportError:
        return "error: Pillow isn't installed"
    try:
        st, body, hd, fin = un.fetch(un.base + "CoverInfo.php?titleid=" + tid, deadline=COVER_DEADLINE, attempts=2)
        covers = (json.loads(body.decode("utf-8", "replace") or "{}") or {}).get("Covers") or []
    except urllib.error.HTTPError as x:
        return "error: CoverInfo.php answered %d" % x.code
    except urllib.error.URLError as x:
        return "error: CoverInfo.php: %s" % x.reason
    except ValueError:
        return "error: CoverInfo.php didn't answer with a cover list"
    covers = sorted(covers, key=lambda c: str(c.get("UploadedDate") or ""), reverse=True)
    covers = sorted(covers, key=lambda c: (str(c.get("Official")) != "1", -int(c.get("Rating") or 0) if str(c.get("Rating") or "0").isdigit() else 0))
    urls = []
    assets = getattr(un, "assets", UNITY_ASSETS)
    for c in covers[:2]:
        cid = str(c.get("CoverID") or "")
        if cid.isdigit():                         # 2.6: straight from the picture server, then Cover.php (which redirects there)
            urls += [assets + "%s/%s/Cover.jpg" % (tid.upper(), cid), un.base + "Cover.php?size=large&cid=" + cid]
    urls += [un.base + "Cover.php?tid=%s&size=large" % tid]
    trouble = None
    for u in urls:
        where = "the picture server" if u.startswith(assets) else "Cover.php"
        try:
            st, body, hd, fin = un.fetch(u, deadline=COVER_DEADLINE, attempts=2)
        except urllib.error.HTTPError as x:
            trouble = trouble or "%s answered %d" % (where, x.code)
            continue
        except urllib.error.URLError as x:        # 2.6: an address it can't follow - try the next way
            trouble = trouble or "%s: %s" % (where, x.reason)
            continue
        except TimeoutError as x:
            trouble = trouble or "%s: %s" % (where, x)
            break
        try:
            with Image.open(io.BytesIO(body)) as im:
                im.load()
                if im.size[0] < 64 or im.size[1] < 64:
                    continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if body[:3] == b"\xff\xd8\xff":
                    with open(dst + ".part", "wb") as f:
                        f.write(body)
                else:
                    im.convert("RGB").save(dst + ".part", "JPEG", quality=95, progressive=False)
                os.replace(dst + ".part", dst)
                cache.pop(tid, None)
                return "got"
        except Exception:                           # noqa: BLE001 - not a picture Pillow reads
            continue
    if covers:
        return "error: the cover%s CoverInfo.php lists didn't download (%s)" % ("" if len(covers) == 1 else "s", trouble or "not a picture")
    if trouble:
        return "error: " + trouble
    cache[tid] = none_record()
    return "none"


def tu_game_titles(ed):
    """title ID -> the title of your own game entry for it (nicer than XboxUnity's short names)"""
    t = {}
    for n in sorted(os.listdir(ed)):
        if not n.lower().endswith(".json"):
            continue
        try:
            with open(os.path.join(ed, n), encoding="utf-8-sig") as f:
                e = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(e, dict) and e.get("kind", "game") == "game" and isinstance(e.get("title_id"), str) and \
                isinstance(e.get("title"), str) and "_unity" not in e:
            t.setdefault(e["title_id"].upper(), e["title"])
    return t


def tu_write(path, e):
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        json.dump(e, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(path + ".part", path)


def tu_entry_files(ed):
    """-> {id: (path, entry)} of every pulled entry (with "_unity"), wherever it is, and the set of ids of
    your own entries (which a pull never overwrites or duplicates)"""
    pulled, own = {}, set()
    for d in (ed, os.path.join(ed, TU_DIR)):
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            if not n.lower().endswith(".json"):
                continue
            p = os.path.join(d, n)
            try:
                with open(p, encoding="utf-8-sig") as f:
                    e = json.load(f)
            except (OSError, ValueError):
                continue
            if not isinstance(e, dict):
                continue
            iid = str(e.get("id") or n[:-5]).lower()
            if "_unity" in e:
                pulled[iid] = (p, e)
            else:
                own.add(iid)
    return pulled, own


def save_cache(path, cache):
    """2.5: safe while worker threads add to it - a snapshot first (list() / dict() copies are atomic in CPython;
    the values inside are replaced, never changed in place)"""
    for _ in range(5):
        try:
            snap = {k: (dict(v) if isinstance(v, dict) else v) for k, v in list(cache.items())}
            break
        except RuntimeError:
            continue
    else:
        return
    try:
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump(snap, f, separators=(",", ":"), sort_keys=True)
        os.replace(path + ".part", path)
    except OSError:
        pass


def main_pull_tus(argv):
    ap = argparse.ArgumentParser(prog="build_catalog.py pull-tus",
                                 description="Make entries\\title_updates\\tu_*.json for the official title updates of the games in "
                                             "tu_titles.txt (or of every Xbox 360 game on XboxUnity with --all), with their covers.")
    ap.add_argument("repo", nargs="?", default=".", help="the catalog repo folder (default: here)")
    ap.add_argument("--titles", help="the list of title IDs (default: <repo>\\tu_titles.txt)")
    ap.add_argument("--all", "--all-unity-tus", dest="all", action="store_true",
                    help="every Xbox 360 game on XboxUnity that has title updates (pull_all_tus.bat)")
    ap.add_argument("--include-xbla", action="store_true", help="with --all: Xbox Live Arcade games too")
    ap.add_argument("--all-versions", action="store_true", help="every title update, not only the newest for each disc version")
    ap.add_argument("--verify-tus", choices=("first", "all", "off"), default="first",
                    help="first (default): download one title update once to check that XboxUnity's hash is the file's SHA-1; "
                         "all: download every one and record its SHA-1 and SHA-256; off: take XboxUnity's hash as it is")
    ap.add_argument("--no-covers", action="store_true", help="don't fetch the games' covers")
    ap.add_argument("--refresh-unity", action="store_true", help="ask again about games that had no cover, and every game's update list")
    ap.add_argument("--workers", type=int, default=6, help="requests in flight at once, 1-8 (default 6)")
    ap.add_argument("--rate", type=float, default=6, help="requests per second at most, 0.5-10 (default 6)")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    print("build_catalog %s (title updates from XboxUnity) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
    repo = a.repo
    ed = os.path.join(repo, "entries")
    if not os.path.isdir(ed):
        print("No entries folder in %s." % repo)
        return 1
    workers = max(1, min(a.workers, 8))
    un = Unity(a.unity_base, a.rate, a.timeout, PULL_GIVE_UP if a.all else 2)
    un.assets = unity_assets_for(a)
    ucache_path = os.path.join(repo, ".unity_cache.json")
    try:
        with open(ucache_path, encoding="utf-8") as f:
            ucache = json.load(f)
    except (OSError, ValueError):
        ucache = {}
    try:
        return pull_tus_run(a, repo, ed, un, workers, ucache)
    except KeyboardInterrupt:
        print("\nStopped. Everything checked so far is kept: run it again to carry on from here.", flush=True)
        return 130
    finally:
        save_cache(ucache_path, ucache)


def pull_tus_run(a, repo, ed, un, workers, ucache):
    import datetime, shutil
    today = datetime.date.today().isoformat()
    every = float(os.environ.get("ARTEMIS_CACHE_SAVE_SECS", "60"))
    saved = [time.monotonic()]

    def tick():                                  # 2.5: from the main thread, between results
        if time.monotonic() - saved[0] >= every:
            save_cache(os.path.join(repo, ".unity_cache.json"), ucache)
            saved[0] = time.monotonic()
    tcache = ucache.setdefault("title_updates", {})       # TitleUpdateID -> the file's size, name and header
    lcache = ucache.setdefault("titles", {})              # title ID -> XboxUnity's update list, and its Updates / NewestContent
    t0 = time.monotonic()

    # 1. the games: tu_titles.txt, or XboxUnity's whole list
    names, unity_meta = {}, {}
    if a.all:
        print("  asking XboxUnity for its list of games...", flush=True)
        try:
            first = un.json("TitleList.php?page=0&count=100&search=&sort=3&direction=1&category=0&filter=0")
        except (UnityDown, urllib.error.HTTPError, ValueError) as x:
            print("  XboxUnity not reachable (%s) - nothing changed." % x)
            return 1
        pages = int(first.get("Pages") or 1)
        lists = [first] + run_pool(list(range(1, pages)), lambda n: un.json(
            "TitleList.php?page=%d&count=100&search=&sort=3&direction=1&category=0&filter=0" % n), workers, un,
            Progress("game list pages", max(pages - 1, 0), pages > 10))
        types = ("360", "XBLA") if a.include_xbla else ("360",)
        missing_pages = sum(1 for x in lists if not isinstance(x, dict))
        for lst in lists:
            if not isinstance(lst, dict):
                continue
            for it in lst.get("Items") or []:
                tid = str(it.get("TitleID") or "").upper()
                if not TID.match(tid) or str(it.get("TitleType")) not in types or not str(it.get("Updates") or "0").isdigit() or int(it.get("Updates")) < 1:
                    continue
                names[tid] = str(it.get("Name") or "").strip()
                unity_meta[tid] = {"updates": int(it["Updates"]), "newest": str(it.get("NewestContent") or ""),
                                   "covers": int(it.get("Covers") or 0) if str(it.get("Covers") or "0").isdigit() else 0}
        titles = [(t, None, 0) for t in sorted(names)]
        print("  XboxUnity: %s games with title updates (%s)%s" % (format(len(titles), ","), " + ".join(types),
              " - %d page%s of the list didn't come, those games are left as they were" % (missing_pages, "" if missing_pages == 1 else "s") if missing_pages else ""), flush=True)
    else:
        lst = a.titles or os.path.join(repo, TU_LIST)
        if not os.path.exists(lst):
            with open(lst, "w", encoding="utf-8", newline="\r\n") as f:
                f.write(TU_TEMPLATE)
            print("Made %s - add your games' title IDs to it (one per line), then run this again." % lst)
            return 1
        titles, other = tu_titles(lst)
        for no, text in other:
            hint = ""
            try:
                found = un.json("TitleList.php?page=0&count=5&search=%s&sort=3&direction=1&category=0&filter=0" % urllib.parse.quote(text)).get("Items") or []
                hint = "; ".join("%s %s" % (x.get("TitleID"), x.get("Name")) for x in found[:5] if x.get("TitleID"))
            except (UnityDown, urllib.error.HTTPError, ValueError):
                pass
            print("  line %d: \"%s\" isn't a title ID%s" % (no, text, " - XboxUnity has: " + hint if hint else ""))
        if not titles:
            print("No title IDs in %s yet." % lst)
            return 1
    few = len(titles) <= 20

    # 2. each game's update list (a full pull asks again only for games whose Updates / NewestContent changed)
    def ask(t):
        tid = t[0]
        m = unity_meta.get(tid)
        c = lcache.get(tid)
        if m and c and not a.refresh_unity and c.get("updates") == m["updates"] and c.get("newest") == m["newest"] and "medias" in c:
            return c["medias"], True
        info = un.json("TitleUpdateInfo.php?titleid=" + tid)
        medias = []
        for md in info.get("MediaIDS") or []:
            mid = str(md.get("MediaID") or "").upper()
            if not TID.match(mid):
                continue
            ups = [[str(u.get("TitleUpdateID")), int(u.get("Version")), str(u.get("BaseVersion") or ""), str(u.get("hash") or "").upper(),
                    str(u.get("UploadDate") or "")[:10], str(u.get("Name") or "").strip()]
                   for u in md.get("Updates") or [] if str(u.get("TitleUpdateID") or "").isdigit() and str(u.get("Version") or "").isdigit()]
            medias.append([mid, ups])
        entry = {"medias": medias, "when": today}
        if m:
            entry.update(updates=m["updates"], newest=m["newest"])
        lcache[tid] = entry
        return medias, False
    todo = [t for t in titles]
    asked = sum(1 for t in todo if not (unity_meta.get(t[0]) and lcache.get(t[0]) and not a.refresh_unity and
                                        lcache[t[0]].get("updates") == unity_meta[t[0]]["updates"] and
                                        lcache[t[0]].get("newest") == unity_meta[t[0]]["newest"] and "medias" in lcache[t[0]]))
    if a.all:
        print("  %s game%s to ask about (the other %s haven't changed since the last pull)" % (
            format(asked, ","), "" if asked == 1 else "s", format(len(todo) - asked, ",")), flush=True)
    res = run_pool(todo, ask, workers, un, Progress("update lists", len(todo), asked > 20), tick)
    plan, failed_tids, down_said = [], set(), False
    for (tid, media_want, no), r in zip(todo, res):
        if isinstance(r, KeyboardInterrupt):
            raise r
        if isinstance(r, Exception):
            failed_tids.add(tid)
            if isinstance(r, UnityDown):
                if not down_said:
                    print("  XboxUnity not reachable (%s) - stopped asking" % r)
                    down_said = True
            elif isinstance(r, urllib.error.HTTPError):
                print("  %s: XboxUnity answered %d" % (tid, r.code))
            else:
                print("  %s: XboxUnity's answer wasn't readable" % tid)
            continue
        medias, cached = r
        picked, seen = [], set()
        for mid, ups in medias:
            seen.add(mid)
            if media_want and mid not in media_want:
                continue
            groups = {}
            for u in ups:
                groups.setdefault(u[2], []).append(u)
            for bv, us in sorted(groups.items()):
                us.sort(key=lambda u: (u[1], u[4]), reverse=True)
                for u in (us if a.all_versions else us[:1]):
                    picked.append((mid, u))
        if media_want:
            for mid in sorted(media_want - seen):
                print("  %s: XboxUnity has no updates for disc %s (it lists %s)" % (tid, mid, ", ".join(sorted(seen)) or "none"))
        if few:
            if not picked:
                print("  %s: no title updates on XboxUnity%s" % (tid, " for those discs" if media_want else ""))
            else:
                print("  %s: %d disc version%s on XboxUnity - %d update%s" % (
                    tid, len(seen), "" if len(seen) == 1 else "s", len(picked), "" if len(picked) == 1 else "s"), flush=True)
        for mid, u in picked:
            plan.append({"tid": tid, "media": mid, "u": u, "url": un.base + "TitleUpdate.php?tuid=" + u[0]})

    # 3. each update's real file: size, name, header - once per TitleUpdateID (kept in the cache, and in the entries)
    pulled, own = tu_entry_files(ed)
    for iid, (p, e) in pulled.items():                   # a fresh copy of the repo: what the entries say counts as checked
        tuid = str((e.get("_unity") or {}).get("tuid") or "")
        if tuid and tuid not in tcache and e.get("size_bytes") and e.get("tu_file") and e.get("media_id") and e.get("base_version"):
            tcache[tuid] = {"size": e["size_bytes"], "file": e["tu_file"], "media_id": e["media_id"], "base_version": e["base_version"],
                            "title_id": str(e.get("title_id") or "").upper(), "magic": "LIVE", "content_type": 0x000B0000, "name": "",
                            "server_name": e["tu_file"], "when": today}
            if e.get("sha256") and e.get("sha1"):
                tcache[tuid].update(sha1=e["sha1"], sha256=e["sha256"])
    probe = [p for p in plan if not (tcache.get(p["u"][0]) or {}).get("size")]
    if a.all or len(probe) > 20:
        print("  %s update%s to check (one small request each), %s already checked" % (
            format(len(probe), ","), "" if len(probe) == 1 else "s", format(len(plan) - len(probe), ",")), flush=True)
    seq = {id(p): k for k, p in enumerate(probe, 1)}

    def check(p):
        h, why = tu_probe(un, p["url"])
        if few and len(probe) <= 20:
            print("    checked %d of %d: %s TU%s, disc %s - %s" % (seq[id(p)], len(probe), p["tid"], p["u"][1], p["media"],
                  "ok, %s bytes" % format(h["size"], ",") if h else why), flush=True)
        return h, why
    res = run_pool(probe, check, workers, un, Progress("updates checked", len(probe), len(probe) > 20), tick)
    for p, r in zip(probe, res):
        if isinstance(r, KeyboardInterrupt):
            raise r
        h, why = (None, str(r)) if isinstance(r, Exception) else r
        p["hdr"], p["why"] = h, why
        if h:
            h["when"] = today
            tcache[p["u"][0]] = h
    for p in plan:
        if "hdr" not in p:
            p["hdr"], p["why"] = tcache[p["u"][0]], "ok"

    # 4. is XboxUnity's hash the whole file's SHA-1? (checked once, on the smallest one)
    check_r = ucache.get("tu_hash_check") or {}
    usable = [p for p in plan if p["hdr"]]
    if a.verify_tus == "first" and usable and check_r.get("result") not in ("file_sha1", "not_file_sha1"):
        p = min(usable, key=lambda q: q["hdr"]["size"])
        print("  checking XboxUnity's hashes once: downloading %s TU%s (%s bytes)..." % (p["tid"], p["u"][1], format(p["hdr"]["size"], ",")), flush=True)
        try:
            s1, s2, n = tu_hash(un, p["url"])
            if n != p["hdr"]["size"]:
                print("    the download was %s bytes, not %s - not decided, tried again next time" % (format(n, ","), format(p["hdr"]["size"], ",")))
            else:
                ok = s1 == p["u"][3]
                check_r = {"result": "file_sha1" if ok else "not_file_sha1", "tuid": p["u"][0], "when": today}
                ucache["tu_hash_check"] = check_r
                p["hdr"].update({"sha1": s1, "sha256": s2})
                print("    %s" % ("it is: XboxUnity's hashes are used as the files' SHA-1" if ok else
                                   "it isn't: entries get a SHA-1 only when the file was downloaded here (--verify-tus all)"))
        except (UnityDown, urllib.error.HTTPError, OSError) as x:
            print("    couldn't download it (%s) - tried again next time" % x)
    trust = a.verify_tus == "off" or check_r.get("result") == "file_sha1"
    if a.verify_tus == "all":
        need = [p for p in usable if not (p["hdr"].get("sha1") and p["hdr"].get("sha256"))]
        if need:
            print("  downloading %d update%s for their hashes (%s bytes in all)..." % (
                len(need), "" if len(need) == 1 else "s", format(sum(p["hdr"]["size"] for p in need), ",")), flush=True)

        def full(p):
            return tu_hash(un, p["url"])
        res = run_pool(need, full, min(workers, 3), un, Progress("downloaded", len(need), len(need) > 3))
        for p, r in zip(need, res):
            if isinstance(r, KeyboardInterrupt):
                raise r
            if isinstance(r, Exception):
                print("    %s TU%s: couldn't download it (%s)" % (p["tid"], p["u"][1], r))
            elif r[2] == p["hdr"]["size"]:
                p["hdr"].update({"sha1": r[0], "sha256": r[1]})
            else:
                print("    %s TU%s: the download was %s bytes, not %s - left without hashes" % (p["tid"], p["u"][1], format(r[2], ","), format(p["hdr"]["size"], ",")))

    # 5. covers: one per game, into raw_art\titles (build.bat turns them into the store's 240x340 covers)
    cover_stats = {}
    if not a.no_covers:
        try:
            import PIL  # noqa: F401
            have_pil = True
        except ImportError:
            have_pil = False
            print("  covers skipped: Pillow isn't installed (py -m pip install pillow)")
        want = sorted({p["tid"] for p in usable})
        want = [t for t in want if not os.path.exists(os.path.join(repo, *RAW_TITLES, t + ".jpg")) and
                not (unity_meta.get(t, {}).get("covers", 1) == 0)]
        if have_pil and want and not un.down:
            print("  %s cover%s to fetch" % (format(len(want), ","), "" if len(want) == 1 else "s"), flush=True)
            import threading
            row = {"n": 0, "stopped": None, "why": None}
            rlock = threading.Lock()

            def one_cover(t):
                with rlock:
                    if row["stopped"]:
                        return "skipped"
                try:
                    r = tu_title_cover(un, repo, t, ucache, a.refresh_unity)
                except (UnityDown, TimeoutError, OSError) as x:
                    r = "error: %s" % x
                with rlock:
                    if r.startswith("error"):
                        row["n"] += 1
                        row["why"] = r[7:]
                        if row["n"] >= COVER_STOP_PULL and not row["stopped"]:
                            row["stopped"] = row["why"]
                    else:
                        row["n"] = 0
                return r
            res = run_pool(want, one_cover, workers, un, Progress("covers", len(want), len(want) > 20), tick)
            for t, r in zip(want, res):
                if isinstance(r, KeyboardInterrupt):
                    raise r
                k = r if isinstance(r, str) and r in ("got", "have", "none", "skipped") else "failed"
                cover_stats[k] = cover_stats.get(k, 0) + 1
            if row["stopped"]:
                print("  covers: stopped after %d failed in a row - XboxUnity isn't serving covers right now (%s). Nothing was "
                      "marked as missing: run it again later (pull_all_tus.bat) and it fetches just the covers." % (COVER_STOP_PULL, row["stopped"]),
                      flush=True)

    # 6. the entries, in entries\title_updates\
    td = os.path.join(ed, TU_DIR)
    os.makedirs(td, exist_ok=True)
    moved = 0
    for iid, (p, e) in list(pulled.items()):             # 2.2's pulls sat in entries\: move them in with the rest
        if os.path.dirname(os.path.abspath(p)) != os.path.abspath(td):
            dst = os.path.join(td, os.path.basename(p))
            if not os.path.exists(dst):
                shutil.move(p, dst)
                pulled[iid] = (dst, e)
                moved += 1
    if moved:
        print("  moved %d earlier pulled entr%s into entries\\%s\\" % (moved, "y" if moved == 1 else "ies", TU_DIR))
    game_title = tu_game_titles(ed)
    loud = len(plan) <= 50
    written, updated, same, kept_own, skipped, produced, skipped_tids, own_wins = 0, 0, 0, 0, 0, set(), set(), []
    for p in plan:
        h, u = p["hdr"], p["u"]
        why = None
        if not h:
            why = "left out - %s" % p["why"]
        elif h["title_id"] != p["tid"]:
            why = "left out - the file is for title ID %s" % h["title_id"]
        elif not h.get("file"):
            why = "left out - the server gave no usable file name (%s)" % (h.get("server_name") or "none")
        if why:
            if loud or skipped < 20:
                print("  %s TU%s (disc %s): %s" % (p["tid"], u[1], p["media"], why))
            skipped += 1
            skipped_tids.add(p["tid"])
            continue
        if h["media_id"] != p["media"] and loud:
            print("  note: %s TU%s is listed under disc %s, but the file says %s - using the file's" % (p["tid"], u[1], p["media"], h["media_id"]))
        num = u[1]
        # the id names the game, the disc, the base version and the update, so it stays the same pull after pull
        iid = "tu_%s_%s_%s_%d" % (p["tid"].lower(), h["media_id"].lower(), h["base_version"].lower(), num)
        if iid in produced:
            continue
        produced.add(iid)
        if iid in own:
            if loud or kept_own < 20:
                print("  %s: your own entry has this id - kept as it is" % iid)
            kept_own += 1
            if iid in pulled:                           # an earlier pull of it: yours replaces it
                own_wins.append(pulled[iid][0])
            continue
        game = game_title.get(p["tid"]) or names.get(p["tid"]) or u[5] or h.get("name") or p["tid"]
        sha1 = h.get("sha1") or (u[3] if trust and re.match(r"^[0-9A-F]{40}$", u[3]) else None)
        gen = {
            "title": "%s \u00b7 Title Update %d" % (game[:100], num),
            "section": "xbox360", "kind": "title_update", "category": "Title Update", "version": "TU%d" % num,
            "title_id": p["tid"], "media_id": h["media_id"], "base_version": h["base_version"],
            "package_type": "raw_tu", "tu_file": h["file"], "archive_url": p["url"], "size_bytes": h["size"],
        }
        if sha1:
            gen["sha1"] = sha1
        if h.get("sha256"):
            gen["sha256"] = h["sha256"]
        meta = {"tuid": u[0], "xboxunity_media": p["media"], "xboxunity_base": u[2], "xboxunity_hash": u[3], "pulled": today,
                "note": "made by pull_tus.bat - edit freely; a new pull updates the download fields only"}
        path = os.path.join(td, iid + ".json")
        old = pulled.get(iid, (None, None))[1]
        if old is not None:
            path = pulled[iid][0]
        if old is None:
            e = {"id": iid}
            e.update(gen)
            if DATE_RE.match(u[4]):
                e["added_date"] = u[4]
            e["description"] = "Official title update %d for the disc with media ID %s (base version %s), from XboxUnity." % (num, h["media_id"], h["base_version"])
            e["_unity"] = meta
            tu_write(path, e)
            written += 1
            if loud:
                print("  + %-34s %s, %s bytes%s" % (iid, h["file"], format(h["size"], ","), "" if sha1 else " (no hash)"))
        else:
            e = dict(old)                              # title, category, description, dates: yours to edit
            for k, v in gen.items():
                if k in ("title", "category"):
                    e.setdefault(k, v)
                else:
                    e[k] = v
            if not sha1:
                e.pop("sha1", None)
            if not h.get("sha256"):
                e.pop("sha256", None)
            m2 = dict(old.get("_unity") or {})
            pulled_before = m2.get("pulled")
            m2.update(meta)
            e["_unity"] = m2
            if {k: v for k, v in e.items() if k != "_unity"} == {k: v for k, v in old.items() if k != "_unity"}:
                m2["pulled"] = pulled_before or today
                same += 1
                continue
            tu_write(path, e)
            updated += 1
            if loud:
                print("  ~ %-34s updated (%s)" % (iid, ", ".join(k for k in gen if old.get(k) != e.get(k)) or "details"))
    if skipped > 20 and not loud:
        print("  ... %d left out in all" % skipped)

    # 7. older pulls of these games that this pull didn't make again (a newer update replaced them): backed up,
    #    then removed - not for a game where something went wrong this time (XboxUnity may just have had a bad moment)
    done_tids = {t for t, _, _ in titles} - failed_tids - skipped_tids
    listed = {t for t, _, _ in titles}
    stale, gone_list = [], 0
    for iid, (p, e) in sorted(tu_entry_files(ed)[0].items()):
        if iid in produced:
            continue
        tid = str(e.get("title_id") or "").upper()
        if tid in done_tids:
            stale.append(p)
        elif tid not in listed:
            gone_list += 1
    if stale or own_wins:
        bk = os.path.join(repo, ".sync_backup", datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-pull_tus")
        os.makedirs(bk, exist_ok=True)
        for p in own_wins:
            shutil.move(p, os.path.join(bk, os.path.basename(p)))
        for p in stale:
            shutil.move(p, os.path.join(bk, os.path.basename(p)))
            if loud or len(stale) <= 20:
                print("  - %-34s replaced by a newer update (backed up in .sync_backup)" % os.path.basename(p)[:-5])
    el = time.monotonic() - t0
    print("Title updates: %d new, %d updated, %d unchanged%s%s%s%s." % (
        written, updated, same, ", %d removed (replaced)" % len(stale) if stale else "",
        ", %d left out" % skipped if skipped else "", ", %d of your own entries kept" % kept_own if kept_own else "",
        "; %d game%s couldn't be asked" % (len(failed_tids), "" if len(failed_tids) == 1 else "s") if failed_tids else ""))
    if cover_stats:
        print("Covers: %s." % ", ".join("%d %s" % (v, {"got": "fetched", "have": "already here", "none": "with no cover on XboxUnity",
                                                       "failed": "not fetched (tried again next time)",
                                                       "skipped": "not asked (XboxUnity stopped answering; asked next time)"}[k])
                                       for k, v in sorted(cover_stats.items())))
    if a.all or el > 30:
        print("  (%s, %s requests to XboxUnity%s)" % (secs_text(el), format(un.requests, ","),
              ", it asked us to slow down %d time%s" % (un.slowdowns, "" if un.slowdowns == 1 else "s") if un.slowdowns else ""))
    if gone_list and not a.all:
        print("  (%d title update entr%s for games no longer in %s are still in entries\\%s - delete them if you don't want them)"
              % (gone_list, "y" if gone_list == 1 else "ies", TU_LIST, TU_DIR))
    if usable and not trust and a.verify_tus != "all":
        print("  note: XboxUnity's hashes aren't checked yet, so these entries have no SHA-1 - Artemis still checks each file's header.")
    if failed_tids and not (written or updated or same):
        return 1
    return 0


# ---------------------------------------------------------------------------- 2.4: title-id
def game_id(path):
    """the title ID of a game file or folder, read the way the store reads it (core art_gameid):
    default.xex (XEX2 execution info), default.xbe (Original Xbox certificate), or a GOD / STFS header
    (00007000 Xbox 360, 00005000 Original Xbox, 000B0000 title update) -> dict or None"""
    if os.path.isdir(path):
        for n in ("default.xex", "default.xbe"):
            hit = next((os.path.join(path, f) for f in os.listdir(path) if f.lower() == n), None)
            if hit:
                r = game_id(hit)
                if r:
                    return r
        subs = [x for x in ("00007000", "00005000", "000B0000") if os.path.isdir(os.path.join(path, x))]
        subs += sorted(x for x in os.listdir(path) if re.fullmatch(r"[0-9A-Fa-f]{8}", x) and x.upper() not in subs and
                       os.path.isdir(os.path.join(path, x)))           # 2.10: one-file packages in any content folder
        for sub in subs:                                          # a Content title folder (Content\0000000000000000\<TID>)
            d = os.path.join(path, sub)
            if os.path.isdir(d):
                for f in sorted(os.listdir(d)):
                    if os.path.isfile(os.path.join(d, f)):
                        r = game_id(os.path.join(d, f))
                        if r:
                            return r
        return None
    try:
        with open(path, "rb") as f:
            b = f.read(0x200)
            if b[:4] == b"XEX2" and len(b) >= 0x18:
                b += f.read(max(0, min(int.from_bytes(b[8:12], "big"), 256 * 1024) - len(b)))
            elif b[:4] == b"XBEH" and len(b) >= 0x10C:
                b += f.read(max(0, min(int.from_bytes(b[0x108:0x10C], "little"), 64 * 1024) - len(b)))
            elif b[:4] in (b"LIVE", b"PIRS", b"CON "):
                b += f.read(TU_HDR - len(b))
    except OSError:
        return None
    be = lambda o: int.from_bytes(b[o:o + 4], "big")
    le = lambda o: int.from_bytes(b[o:o + 4], "little")
    if b[:4] == b"XEX2":
        for i in range(min(be(0x14), 0x400)):
            o = 0x18 + i * 8
            if o + 8 > len(b):
                break
            if be(o) == 0x00040006:
                x = be(o + 4)
                if x + 16 <= len(b) and be(x + 12) not in (0, 0xFFFFFFFF):
                    return {"file": path, "kind": "Xbox 360 (default.xex)", "title_id": "%08X" % be(x + 12),
                            "media_id": "%08X" % be(x), "base_version": "%08X" % be(x + 8), "name": ""}
        return None
    if b[:4] == b"XBEH":
        base, cert = le(0x104), le(0x118)
        c = cert - base
        if cert < base or c + 12 > len(b) or le(c + 8) in (0, 0xFFFFFFFF):
            return None
        name = b[c + 0x0C:c + 0x0C + 80].decode("utf-16-le", "replace").split("\x00", 1)[0].strip() if c + 0x5C <= len(b) else ""
        return {"file": path, "kind": "Original Xbox (default.xbe)", "title_id": "%08X" % le(c + 8), "name": name}
    h = tu_header(b)
    if h and h["title_id"] not in ("00000000", "FFFFFFFF"):
        kinds = {0x00007000: "Xbox 360 GOD (00007000)", 0x00005000: "Original Xbox GOD (00005000)", 0x000B0000: "title update (000B0000)",
                 0x000D0000: "Xbox Live Arcade (000D0000)", 0x00080000: "game demo (00080000)", 0x00000002: "add-on (00000002)",
                 0x00004000: "installed game (00004000)", 0x000E0000: "XNA game (000E0000)", 0x02000000: "community game (02000000)"}
        return {"file": path, "kind": kinds.get(h["content_type"], "package %08X" % h["content_type"]), "title_id": h["title_id"],
                "media_id": h["media_id"], "base_version": h["base_version"], "name": h["name"]}
    return None


def main_title_id(argv):
    """py build_catalog.py title-id <game folder or file> ... - the 8-hex title_id for an entry (and its XboxUnity cover)"""
    if not argv:
        print("Drag a game folder (with default.xex or default.xbe), a GOD package or a title update onto title_id.bat,")
        print("or: py build_catalog.py title-id <folder or file> ...")
        return 2
    bad = 0
    for p in argv:
        r = game_id(p.strip('"'))
        if not r:
            print("%s: no default.xex, default.xbe or package header with a title ID found" % p)
            bad += 1
            continue
        extra = ""
        if r.get("media_id") and r["media_id"] != "00000000":
            extra = ", media ID %s, base version %s" % (r["media_id"], r["base_version"])
        print("%s" % r["file"])
        print("    %s: title_id %s%s%s" % (r["kind"], r["title_id"], extra, (' - "%s"' % r["name"]) if r.get("name") else ""))
        print('    in an entry:  "title_id": "%s",  "needs_title_id": "%s"' % (r["title_id"], r["title_id"]))
    return 1 if bad else 0


# ------------------------------------------------------------------ pull-titles: the XboxUnity game directory (games_index.json)
# Metadata only: title ID, name, section and a cover picture per game - no download links, ever. The store shows these
# games (covers, title updates, Download artwork) even before you link a source for them; build_local.bat binds your
# own links (user_sources.json) to them, on your PC only.
INDEX_FILE = "games_index.json"
INDEX_SCHEMA = "artemis.index/1"
INDEX_TYPES = {"360": "xbox360", "XBLA": "xbox360"}
INDEX_KEYS = ("title_id", "title", "section", "arcade", "cover_url", "updates")
INDEX_MAX = 12000                                 # the console's limit (art_index)


def index_load(repo):
    """-> (doc, [titles]) or (None, []) when there's no games_index.json; links of any kind are refused"""
    path = os.path.join(repo, INDEX_FILE)
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except OSError:
        return None, []
    if not isinstance(doc, dict) or not isinstance(doc.get("titles"), list):
        raise ValueError("%s has no \"titles\" list" % INDEX_FILE)
    out = []
    for t in doc["titles"]:
        if not isinstance(t, dict) or not TID.match(str(t.get("title_id", ""))) or not isinstance(t.get("title"), str):
            continue
        bad = [k for k in t if k not in INDEX_KEYS]
        if any(k.endswith("_url") and k != "cover_url" or k in ("archive_url", "archive_parts", "mirrors", "size_bytes") for k in bad):
            raise ValueError("%s: %s has %s - the game directory never holds download links" % (INDEX_FILE, t.get("title_id"), ", ".join(bad)))
        out.append({k: t[k] for k in INDEX_KEYS if k in t})
    return doc, out


def index_write(repo, titles, source_note):
    """games_index.json: one game per line, A-Z, compact; -> (sha256, count)"""
    titles = sorted(titles, key=lambda t: (t["title"].casefold(), t["title_id"]))[:INDEX_MAX]
    for t in titles:
        if any(k not in INDEX_KEYS for k in t):
            raise ValueError("index entry %s has a field the directory doesn't allow" % t.get("title_id"))
        cu = t.get("cover_url")
        if cu and (urllib.parse.urlsplit(cu).scheme or ".." in cu):
            raise ValueError("index entry %s: cover_url must be a relative path in this repo" % t["title_id"])
    head = json.dumps({"schema": INDEX_SCHEMA, "source": source_note, "count": len(titles)}, ensure_ascii=False, separators=(",", ":"))
    body = head[:-1] + ',"titles":[\n' + ",\n".join(json.dumps({k: t[k] for k in INDEX_KEYS if k in t}, ensure_ascii=False,
                                                                 separators=(",", ":")) for t in titles) + "\n]}\n"
    path = os.path.join(repo, INDEX_FILE)
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.replace(path + ".part", path)
    return hashlib.sha256(body.encode("utf-8")).hexdigest(), len(titles)


def main_pull_titles(argv):
    ap = argparse.ArgumentParser(prog="build_catalog.py pull-titles",
                                 description="XboxUnity's list of Xbox 360 / XBLA games -> games_index.json (metadata only: no download links) "
                                             "and their covers in raw_art\\titles. Then run build.bat.")
    ap.add_argument("repo", help="the Artemis360-Catalog folder")
    ap.add_argument("--no-xbla", action="store_true", help="Xbox 360 games only, no Xbox Live Arcade")
    ap.add_argument("--covers", choices=("missing", "off"), default="missing",
                    help="missing (default): fetch the covers raw_art\\titles doesn't have yet (kept, so a rerun is quick); off: none")
    ap.add_argument("--refresh-unity", action="store_true", help="ask again about games that had no cover")
    ap.add_argument("--workers", type=int, default=6, help="requests in flight at once, 1-8 (default 6)")
    ap.add_argument("--rate", type=float, default=6, help="requests per second at most, 0.5-10 (default 6)")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    print("build_catalog %s (the XboxUnity game directory) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
    repo = a.repo
    if not os.path.isdir(repo):
        print("No folder %s." % repo)
        return 1
    workers = max(1, min(a.workers, 8))
    un = Unity(a.unity_base, a.rate, a.timeout, PULL_GIVE_UP)
    un.assets = unity_assets_for(a)
    ucache_path = os.path.join(repo, ".unity_cache.json")
    try:
        with open(ucache_path, encoding="utf-8") as f:
            ucache = json.load(f)
    except (OSError, ValueError):
        ucache = {}
    t0 = time.monotonic()
    try:
        print("  asking XboxUnity for its list of games...", flush=True)
        try:
            first = un.json("TitleList.php?page=0&count=100&search=&sort=3&direction=1&category=0&filter=0")
        except (UnityDown, urllib.error.HTTPError, urllib.error.URLError, ValueError) as x:
            print("  XboxUnity not reachable (%s) - nothing changed." % x)
            return 1
        pages = int(first.get("Pages") or 1)
        lists = [first] + run_pool(list(range(1, pages)), lambda n: un.json(
            "TitleList.php?page=%d&count=100&search=&sort=3&direction=1&category=0&filter=0" % n), workers, un,
            Progress("game list pages", max(pages - 1, 0), pages > 10))
        missing_pages = sum(1 for x in lists if not isinstance(x, dict))
        if missing_pages:
            print("  %d page%s of the list didn't come - nothing changed; run pull_titles.bat again." % (missing_pages, "" if missing_pages == 1 else "s"))
            return 1
        types = {"360": "xbox360"} if a.no_xbla else INDEX_TYPES
        found, other = {}, 0
        for lst in lists:
            for it in lst.get("Items") or []:
                tid = str(it.get("TitleID") or "").upper()
                typ = str(it.get("TitleType") or "")
                name = re.sub(r"\s+", " ", str(it.get("Name") or "")).strip()
                if not TID.match(tid) or tid in ("00000000", "FFFFFFFF") or not name:
                    continue
                if typ not in types:
                    other += 1
                    continue
                t = {"title_id": tid, "title": name.encode("utf-8")[:128].decode("utf-8", "ignore").strip(), "section": types[typ]}
                if typ == "XBLA":
                    t["arcade"] = True
                ups = str(it.get("Updates") or "0")
                if ups.isdigit() and int(ups):
                    t["updates"] = int(ups)
                found.setdefault(tid, t)
        print("  XboxUnity: %s games (%s)%s" % (format(len(found), ","), " + ".join(sorted(t for t in types)),
              ", %s other titles left out" % format(other, ",") if other else ""), flush=True)
        # covers into raw_art\titles (build.bat makes the 240x340 ones the store shows)
        got = {"got": 0, "have": 0, "none": 0, "error": 0}
        if a.covers != "off":
            need = [t for t in sorted(found) if not any(os.path.exists(os.path.join(repo, *RAW_TITLES, t + x)) for x in (".jpg", ".png", ".jpeg"))]
            got["have"] = len(found) - len(need)
            if need:
                print("  covers: %s to fetch (%s kept from before)%s" % (format(len(need), ","), format(got["have"], ","),
                      " - this takes a while the first time; Ctrl+C stops, run it again to carry on" if len(need) > 200 else ""), flush=True)
            every = float(os.environ.get("ARTEMIS_CACHE_SAVE_SECS", "60"))
            saved = [time.monotonic()]

            def tick():
                if time.monotonic() - saved[0] >= every:
                    save_cache(ucache_path, ucache)
                    saved[0] = time.monotonic()
            res = run_pool(need, lambda t: tu_title_cover(un, repo, t, ucache, a.refresh_unity), workers, un,
                           Progress("covers", len(need), len(need) > 20), tick)
            for r in res:
                k = r if r in ("got", "none", "have") else "error"
                got[k] += 1
        doc, old = index_load(repo)
        keep_cover = {t["title_id"]: t["cover_url"] for t in old if t.get("cover_url")}
        titles = []
        for tid in sorted(found):
            t = dict(found[tid])
            if tid in keep_cover:
                t["cover_url"] = keep_cover[tid]            # build.bat refreshes these
            titles.append(t)
        sha, n = index_write(repo, titles, "XboxUnity title list (metadata only - no download links)")
        bits = []
        if a.covers != "off":
            bits.append("covers: %d fetched, %d kept from before, %d without one%s" % (got["got"], got["have"], got["none"],
                        ", %d to ask again next time" % got["error"] if got["error"] else ""))
        print("Wrote %s: %s games (%s). %s" % (INDEX_FILE, format(n, ","), secs_text(time.monotonic() - t0), "; ".join(bits)), flush=True)
        print("Next: build.bat (it makes the covers the store shows and adds index_sha256 to version.txt), then push.")
        return 0
    except KeyboardInterrupt:
        print("\nStopped. The covers fetched so far are kept: run it again to carry on.", flush=True)
        return 130
    finally:
        save_cache(ucache_path, ucache)


# ------------------------------------------------------------------ local: your catalog + user_sources.json (stays on your PC)
# import_sources.py writes user_sources.json ("artemis.user_sources/1": items in the same form as entries/*.json).
# By default "local" writes local_catalog/Artemis360/catalog.json (+ dlc.json) for the USB copy and leaves this folder's
# catalog.json, version.txt and art_pack.zip alone. 2.9: --out <this folder> merges your entries into its own catalog.json
# (and version.txt) instead; .local_merge.json remembers which ids that added, so the next run replaces them.
USER_SOURCES_SCHEMA = "artemis.user_sources/1"
LOCAL_MERGE = ".local_merge.json"        # 2.9: the ids "local --out ." put into the folder's own catalog.json last time
LOCAL_BASE_URL = "https://raw.githubusercontent.com/VEXN0IR/Artemis360-Catalog/main/"   # the store's default catalog_url
LOCAL_SECRET = re.compile(r"^(?:token|access_?token|auth|auth_?token|authorization|api_?key|apikey|key|sig|signature|secret|session|"
                          r"session_?id|sessid|sid|cookie|password|passwd|pass|pwd|expires|policy|key-pair-id|x-amz-.*|x-goog-.*|"
                          r"googleaccessid|se|sp|sv|sr|st|skoid|sktid|skt|ske|sks|skv)$", re.I)


def local_url_secret(u):
    s = urllib.parse.urlsplit(u)
    if "@" in s.netloc:
        return "user:password@ in the link"
    bad = [k for k, _ in urllib.parse.parse_qsl(s.query, keep_blank_values=True) if LOCAL_SECRET.match(k)]
    return ("token-like parameter %s in the link" % ", ".join(bad)) if bad else ""


def local_absolute(v, base):
    if isinstance(v, str) and v and not urllib.parse.urlsplit(v).scheme:
        return urllib.parse.urljoin(base, v.replace("\\", "/"))
    return v


def local_rebase(obj, base):
    """relative picture and file links -> links on the published repo (the USB catalog sits somewhere else)"""
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if k.endswith("_url") and isinstance(v, str):
                obj[k] = local_absolute(v, base)
            elif k in ("screenshots", "archive_parts") and isinstance(v, list):
                obj[k] = [local_absolute(x, base) for x in v]
            elif isinstance(v, (dict, list)):
                local_rebase(v, base)
    elif isinstance(obj, list):
        for x in obj:
            local_rebase(x, base)
    return obj


def local_version(repo, csha, count):
    """2.9: version.txt after "local --out ." rewrote catalog.json: catalog_sha256 / items / built / version updated (the
    version made the way build.bat makes it, so consoles download the new catalog.json); every other line is kept"""
    vpath = os.path.join(repo, "version.txt")
    try:
        with open(vpath, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = ["# Artemis360-Catalog - read by the store at every start; made by build_catalog.py %s (created by V\u00a3XN\u00d8IR)" % VERSION]
    kv = {ln.split("=", 1)[0].strip(): ln.split("=", 1)[1].strip() for ln in lines if "=" in ln and not ln.lstrip().startswith("#")}
    ver = hashlib.sha256((csha + kv.get("art_pack_sha256", "") + kv.get("index_sha256", "")).encode()).hexdigest()[:12]
    new = {"version": ver, "catalog_sha256": csha, "items": str(count), "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    out, seen = [], set()
    for ln in lines:
        k = ln.split("=", 1)[0].strip() if "=" in ln and not ln.lstrip().startswith("#") else None
        if k in new:
            out.append("%s=%s" % (k, new[k]))
            seen.add(k)
        else:
            out.append(ln)
    for k in ("version", "catalog_sha256", "items", "built"):
        if k not in seen:
            out.append("%s=%s" % (k, new[k]))
    with open(vpath + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    os.replace(vpath + ".part", vpath)
    return ver


LOCAL_NAME_ID = re.compile(r"^(?P<name>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?(?:[\s_]+v?(?P<ver>\d+(?:\.\d+){1,3}))?\s*$")


def local_title_id(title):
    """'Call of Duty Black Ops 41560855 v0.0.0.19' -> ('Call of Duty Black Ops', '41560855', '0.0.0.19'); no ID -> (title, '', '')"""
    m = LOCAL_NAME_ID.match(title or "")
    if not m:
        return title, "", ""
    tid = m.group("tid").upper()
    name = m.group("name").strip(" -_[(")
    if tid in ("00000000", "FFFFFFFF") or not name:
        return title, "", ""
    return name, tid, m.group("ver") or ""


def local_names(items):
    """your entries' names that carry the game's title ID (and version): the ID goes in title_id (covers, title updates,
    installed badges), the name is shown without it; same-named entries keep their version to tell them apart"""
    found, seen = 0, {}
    for e in items:
        if not isinstance(e, dict) or not isinstance(e.get("title"), str):
            continue
        name, tid, ver = local_title_id(e["title"])
        if not tid:
            continue
        if e.get("title_id") and str(e["title_id"]).upper() != tid:
            continue                              # you set another ID by hand: yours wins, the name stays as it is
        e["title_id"] = tid
        e["title"] = name
        if ver and not e.get("version"):
            e["version"] = ver
        e["_name_ver"] = ver
        e["_named"] = True
        found += 1
        seen.setdefault(name.casefold(), []).append(e)
    for group in seen.values():
        if len(group) > 1:
            for e in group:
                e["title"] = "%s (%s)" % (e["title"], "v" + e["_name_ver"] if e["_name_ver"] else e["title_id"])
    for e in items:
        if isinstance(e, dict):
            e.pop("_name_ver", None)
    return found


def local_covers(repo, out, mine, tid_src, a, sub="art"):
    """a cover for each of your entries with a title ID: your catalog's own (title updates carry their game's), your
    pulled covers in raw_art/titles, else XboxUnity (kept in raw_art/titles, so it's asked once). They go on the USB
    copy as art/<TITLEID>.jpg (240x340 baseline JPEG, like the published ones); the console reads them from the drive."""
    import shutil
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("  covers: skipped - they need Pillow (py -m pip install pillow)")
        return
    raw_titles = os.path.join(repo, *RAW_TITLES)
    ucache_path = os.path.join(repo, ".unity_cache.json")
    try:
        with open(ucache_path, encoding="utf-8") as f:
            ucache = json.load(f)
    except (OSError, ValueError):
        ucache = {}
    ustats = {"fetched": 0, "none_tids": set(), "mem": {}, "unreachable": 0, "why": "", "placeholders": 0}
    tids = sorted({it["title_id"] for it in mine if it.get("title_id") and not it.get("boxart_url")})
    made, got = {}, {"catalog": 0, "raw_art": 0, "xboxunity": 0, "none": 0}
    adir = os.path.join(out, *sub.split("/"))       # 2.9: art/local in the catalog folder itself (art/ is build.bat's)
    os.makedirs(adir, exist_ok=True)
    t0, last = time.time(), time.time()
    for k, tid in enumerate(tids, 1):
        dst = os.path.join(adir, tid + ".jpg")
        src, how = tid_src.get(tid), "catalog"
        if not src:
            src = tid_raw_cover(repo, tid)
            how = "raw_art"
        if not src and ustats["unreachable"] < 2 and not a.no_unity:
            if unity_fetch_cover(raw_titles, tid, tid, ucache, a, ustats, dst=os.path.join(raw_titles, tid + ".jpg")):
                src, how = os.path.join(raw_titles, tid + ".jpg"), "xboxunity"
        try:
            if src and how == "catalog":
                shutil.copyfile(src, dst)
            elif src:
                live_picture(src, dst, COVER)
        except (OSError, ValueError) as x:
            print("  cover %s: %s" % (tid, x))
            src = None
        made[tid] = "%s/%s.jpg" % (sub, tid) if src else None
        got[how if src else "none"] += 1
        if time.time() - last > 10:
            last = time.time()
            print("  covers: %d of %d games (%d fetched from XboxUnity so far)" % (k, len(tids), got["xboxunity"]), flush=True)
    for it in mine:
        if it.get("title_id") and not it.get("boxart_url") and made.get(it["title_id"]):
            it["boxart_url"] = made[it["title_id"]]
    keep = {t + ".jpg" for t, v in made.items() if v}
    for fn in os.listdir(adir):
        if fn.lower().endswith(".jpg") and fn not in keep:
            os.remove(os.path.join(adir, fn))
    try:
        with open(ucache_path + ".part", "w", encoding="utf-8") as f:
            json.dump(ucache, f, indent=1, sort_keys=True)
        os.replace(ucache_path + ".part", ucache_path)
    except OSError:
        pass
    bits = ["%d from your catalog" % got["catalog"]] if got["catalog"] else []
    if got["raw_art"]:
        bits.append("%d from raw_art\\titles" % got["raw_art"])
    if got["xboxunity"]:
        bits.append("%d fetched from XboxUnity (kept in raw_art\\titles)" % got["xboxunity"])
    if got["none"]:
        bits.append("%d without one%s" % (got["none"], " (XboxUnity not asked: --no-unity)" if a.no_unity else
                                          " (XboxUnity has none)" if not ustats["unreachable"] else
                                          " (XboxUnity didn't answer: %s - run build_local.bat again later)" % ustats["why"]))
    print("  covers for %d game%s: %s (%.0f s)" % (len(tids), "" if len(tids) == 1 else "s", ", ".join(bits) or "none needed",
                                                  time.time() - t0), flush=True)


# 2.12: your add-ons (import_dlc.py -> user_dlc_sources.json) merged with dlc.json for the USB copy only
USER_DLC_SCHEMA = "artemis.user_dlc_sources/1"
USER_DLC = "user_dlc_sources.json"
DLC_SCHEMA = "artemis.dlc/1"
DLC_ROOT = "Hdd1:\\Content\\0000000000000000"
DLC_TYPES = {0x00000002: None, 0x000B0000: "title_update", 0x00030000: "theme", 0x00020000: "gamer_picture", 0x00009000: "avatar_item"}
DLC_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DLC_MAX_BYTES, DLC_MAX_TITLES, DLC_MAX_ITEMS, DLC_MAX_PER_TITLE, DLC_MAX_FILES, DLC_NAME_MAX = 4 << 20, 4096, 16384, 512, 16, 200
_DLC_TU = re.compile(r"\s*(?:\u00b7|-|\u2013|:)?\s*(?:Title Update|TU)\s*#?\s*\d+\s*$", re.I)


def local_dlc_item(e):
    """one user_dlc_sources.json item -> (dlc.json item, title ID, game name hint, [problems]) - the store's own rules
    for a dlc.json item (core dlc.c parse_item)"""
    bad = []
    tid = str(e.get("title_id") or "").strip().upper()
    if not re.fullmatch(r"[0-9A-F]{8}", tid) or tid in ("00000000", "FFFFFFFF"):
        bad.append("title_id: missing or not 8 hex digits")
    iid = e.get("id")
    if not isinstance(iid, str) or not DLC_ID.match(iid):
        bad.append("id: missing or not a-z 0-9 . _ - (64 at most)")
    try:
        ct = int(str(e.get("content_type") or "00000002"), 16)
    except ValueError:
        ct = -1
    if ct not in DLC_TYPES:
        bad.append("content_type: %s isn't an add-on type" % e.get("content_type"))
    want = "%s\\%s\\%08X\\" % (DLC_ROOT, tid, max(ct, 0))
    ip = e.get("install_path")
    if isinstance(ip, str) and ip and ip.replace("/", "\\").rstrip("\\").lower() != want.rstrip("\\").lower():
        bad.append("install_path: isn't %s" % want)
    url = e.get("archive_url")
    if not isinstance(url, str) or not re.match(r"https?://", url, re.I):
        bad.append("archive_url: not an http(s) link")
        url = ""
    else:
        url = url_encode(url)
        if local_url_secret(url):
            bad.append("archive_url: %s - links can't carry logins (they live in Hdd1:\\Artemis360\\auth.cfg)" % local_url_secret(url))
    pt = e.get("package_type") or os.path.splitext(urllib.parse.urlsplit(url).path)[1].lstrip(".").lower()
    if pt not in ("raw", "zip", "7z", "rar"):
        bad.append("package_type: not raw, zip, 7z or rar")
    size = e.get("size_bytes", 0)
    if size is None:
        size = 0
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        bad.append("size_bytes: not a whole number")
    sha = e.get("sha256") or ""
    if not isinstance(sha, str) or (sha and not re.fullmatch(r"[0-9a-fA-F]{64}", sha)):
        bad.append("sha256: not 64 hex digits")
    files = e.get("files")
    if files is not None and (not isinstance(files, list) or len(files) > DLC_MAX_FILES or not all(
            isinstance(x, str) and FATX_NAME.match(x) and not x.endswith((" ", ".")) for x in files)):
        bad.append("files: a name that doesn't fit FATX (42 plain characters, 16 names at most)")
    name = e.get("name") if isinstance(e.get("name"), str) and e["name"].strip() else iid
    if isinstance(name, str):
        name = name.strip().encode("utf-8")[:DLC_NAME_MAX].decode("utf-8", "ignore").rstrip()
    if bad:
        return None, tid, "", bad
    it = {"id": iid, "name": name, "content_type": "%08X" % ct, "install_path": want, "archive_url": url,
          "size_bytes": size, "sha256": sha.lower(), "package_type": pt}
    if DLC_TYPES[ct]:
        it["kind"] = DLC_TYPES[ct]
    if files:
        it["files"] = files
    if isinstance(e.get("magic"), (str, list)) and e["magic"]:
        it["magic"] = e["magic"]
    if e.get("inspected") is False:
        it["inspected"] = False
    if e.get("requires_auth") is True:
        it["requires_auth"] = True
    hint = e.get("game_title") if isinstance(e.get("game_title"), str) else ""
    return it, tid, hint.strip(), []


def local_dlc_names(items, ititles):
    """title ID -> game name: catalog entries (game_title, games, title updates' titles), then games_index.json"""
    names, rank = {}, {}
    for it in items:
        t = it.get("title_id")
        if not isinstance(t, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", t):
            continue
        t = t.upper()
        title = it.get("title") if isinstance(it.get("title"), str) else ""
        for r, nm in ((0, it.get("game_title") if isinstance(it.get("game_title"), str) else ""),
                      (1, title if it.get("kind", "game") == "game" else ""),
                      (2, _DLC_TU.sub("", title) if it.get("kind") == "title_update" and _DLC_TU.search(title) else "")):
            nm = re.sub(r" \((?:v[\d.]+|[0-9A-F]{8})\)$", "", (nm or "").strip())
            if nm and r < rank.get(t, 99):
                names[t], rank[t] = nm, r
    for t in ititles or []:
        if isinstance(t, dict) and isinstance(t.get("title_id"), str) and t.get("title"):
            names.setdefault(t["title_id"].upper(), str(t["title"]).strip())
    return names


def local_dlc_write(out, doc):
    with open(os.path.join(out, "dlc.json.part"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    os.replace(os.path.join(out, "dlc.json.part"), os.path.join(out, "dlc.json"))


def local_dlc(repo, out, dsrc, a, base, catalog_items, ititles):
    """the folder's dlc.json (links rebased) + user_dlc_sources.json -> <out>/dlc.json; never the folder's own.
    -> (note for the summary, False when the result was too big for the store)"""
    public, pub_path = None, os.path.join(repo, "dlc.json")
    if not a.only_mine and os.path.exists(pub_path):
        try:
            with open(pub_path, encoding="utf-8-sig") as f:
                public = json.load(f)
            if not isinstance(public, dict) or not isinstance(public.get("titles"), dict):
                raise ValueError("no \"titles\" object")
        except (OSError, ValueError) as x:
            print("  note: dlc.json not copied (%s)" % x)
            public = None
    user = None
    if dsrc and not a.no_dlc and os.path.exists(dsrc):
        try:
            with open(dsrc, encoding="utf-8-sig") as f:
                user = json.load(f)
            if not isinstance(user, dict) or not isinstance(user.get("items"), list):
                raise ValueError("no \"items\" list (it should be an %s file from import_dlc.py)" % USER_DLC_SCHEMA)
            if user.get("schema") not in (None, USER_DLC_SCHEMA):
                print("  note: %s: schema is %r, expected %s - reading it anyway" % (os.path.basename(dsrc), user.get("schema"), USER_DLC_SCHEMA))
        except (OSError, ValueError) as x:
            print("  %s can't be read (%s) - your add-ons are left out of dlc.json." % (os.path.basename(dsrc), x))
            user = None
    if public is None and user is None:
        return "", True
    if public is not None:
        local_rebase(public, base)
    if user is None:                                   # only the published one: copied as before
        local_dlc_write(out, public)
        return " and dlc.json", True
    titles = {k: v for k, v in (public or {}).get("titles", {}).items() if isinstance(v, dict)}
    urls, ids = set(), set()
    for t in titles.values():
        for it in t.get("items") or []:
            if isinstance(it, dict):
                if isinstance(it.get("archive_url"), str):
                    urls.add(url_encode(it["archive_url"]))
                if isinstance(it.get("id"), str):
                    ids.add(it["id"])
    names = local_dlc_names(catalog_items, ititles)
    added, same, problems, touched, hints = 0, 0, 0, set(), {}
    for n, e in enumerate(user["items"], 1):
        if not isinstance(e, dict):
            print("  add-on %d: not a JSON object" % n)
            problems += 1
            continue
        it, tid, hint, bad = local_dlc_item(e)
        if bad:
            problems += 1
            print("  add-on %s: %s" % (e.get("id") or n, "; ".join(bad)))
            continue
        if it["archive_url"] in urls:
            same += 1
            continue
        first, k = it["id"], 2
        while it["id"] in ids:
            it["id"] = "%s-%d" % (first[:60].rstrip("-._"), k)
            k += 1
        ids.add(it["id"])
        urls.add(it["archive_url"])
        t = titles.get(tid)
        if t is None:
            t = titles[tid] = {"game_title": None, "dlc_count": 0, "items": []}
        if not isinstance(t.get("items"), list):
            t["items"] = []
        t["items"].append(it)
        if hint:
            hints.setdefault(tid, hint)
        touched.add(tid)
        added += 1
    for tid in touched:
        t = titles[tid]
        if not t.get("game_title"):
            t["game_title"] = names.get(tid) or hints.get(tid) or "Title %s" % tid
        t["items"].sort(key=lambda i: (str(i.get("name") or "").casefold(), str(i.get("id"))))
        t["dlc_count"] = len(t["items"])
    titles = {k: titles[k] for k in sorted(titles) if titles[k].get("items")}           # sparse: no game without add-ons
    nitems = sum(len(t["items"]) for t in titles.values())
    if same:
        print("  your add-ons: %d already in dlc.json (the same link) - left out" % same)
    if problems:
        print("  your add-ons: %d with problems left out (fix them in %s)" % (problems, os.path.basename(dsrc)))
    over = [k for k, t in titles.items() if len(t["items"]) > DLC_MAX_PER_TITLE]
    if over:
        print("  note: %d game%s more than %d add-ons (%s) - the store shows the first %d" % (
            len(over), " has" if len(over) == 1 else "s have", DLC_MAX_PER_TITLE, ", ".join(over[:4]), DLC_MAX_PER_TITLE))
    missing = sorted(t for t in touched if t not in names)
    if missing:
        print("  your add-ons: %d game%s not in your catalog or game directory (%s%s) - the store shows add-ons on a game's page"
              % (len(missing), " is" if len(missing) == 1 else "s are", ", ".join(missing[:6]), " ..." if len(missing) > 6 else ""))
    doc = {"schema": DLC_SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "generator": "build_catalog.py %s local (created by V\u00a3XN\u00d8IR)" % VERSION, "titles": titles}
    size = len(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if len(titles) > DLC_MAX_TITLES or nitems > DLC_MAX_ITEMS or size > DLC_MAX_BYTES:
        print("WARNING: the local dlc.json would hold %s games, %s add-ons, %.1f MB - the store reads up to %s games, %s add-ons "
              "and 4 MB and would ignore all of it, so dlc.json was NOT written. Take some add-ons out of %s." % (
                  format(len(titles), ","), format(nitems, ","), size / 1048576.0, format(DLC_MAX_TITLES, ","),
                  format(DLC_MAX_ITEMS, ","), os.path.basename(dsrc)))
        return "", False
    local_dlc_write(out, doc)
    print("  dlc.json: %d add-on%s of yours for %d game%s%s - %s add-ons for %s games in all" % (
        added, "" if added == 1 else "s", len(touched), "" if len(touched) == 1 else "s",
        " + the published dlc.json" if public is not None else "", format(nitems, ","), format(len(titles), ",")))
    return " and dlc.json", True


def main_local(argv):
    ap = argparse.ArgumentParser(prog="build_catalog.py local",
                                 description="Your published catalog.json + user_sources.json -> local_catalog/Artemis360/catalog.json "
                                             "for the USB copy, or with --out . straight into the folder's own catalog.json.")
    ap.add_argument("repo", help="the Artemis360-Catalog folder (run build.bat there first)")
    ap.add_argument("sources", nargs="?", help="user_sources.json (default: the one in the repo folder)")
    ap.add_argument("--out", help="output folder (default: <repo>/local_catalog); Artemis360\\ is made inside it. "
                                  "The catalog folder itself (--out .) writes its own catalog.json and version.txt")
    ap.add_argument("--base-url", default=LOCAL_BASE_URL,
                    help="where the published catalog lives, for its relative picture links (default: %(default)s)")
    ap.add_argument("--only-mine", action="store_true", help="just your entries, without the published catalog")
    ap.add_argument("--keep-going", action="store_true", help="leave out entries with problems instead of stopping")
    ap.add_argument("--catalog-id", default="artemis360-local")
    ap.add_argument("--name", default="Artemis 360 + my links")
    ap.add_argument("--no-covers", action="store_true", help="no cover pictures for your entries")
    ap.add_argument("--no-unity", action="store_true", help="covers only from your catalog and raw_art\\titles, don't ask XboxUnity")
    ap.add_argument("--tu-titles", action="store_true",
                    help="add your games' title IDs to tu_titles.txt, so pull_tus.bat gets their official title updates")
    ap.add_argument("--refresh-unity", action="store_true", help="ask XboxUnity again for titles it had no cover for")
    ap.add_argument("--dlc-sources", help="2.12: your add-ons from import_dlc.py (default: user_dlc_sources.json in the repo folder)")
    ap.add_argument("--no-dlc", action="store_true", help="2.12: leave your add-ons (user_dlc_sources.json) out of dlc.json")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    print("build_catalog %s (local catalog: yours + user_sources.json + user_dlc_sources.json) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
    repo = os.path.abspath(a.repo)
    src = os.path.abspath(a.sources or os.path.join(repo, "user_sources.json"))
    dsrc = os.path.abspath(a.dlc_sources or os.path.join(repo, USER_DLC))
    has_dlc = os.path.exists(dsrc) and not a.no_dlc
    out_root = os.path.abspath(a.out or os.path.join(repo, "local_catalog"))
    root = os.path.normcase(out_root) == os.path.normcase(repo)      # 2.9: straight into the folder's own catalog.json
    out = repo if root else os.path.join(out_root, "Artemis360")
    for d in (os.path.join(repo, "entries"), os.path.join(repo, "raw_art")):    # build.bat reads these two: nothing goes in them
        if os.path.normcase(out).startswith(os.path.normcase(d) + os.sep) or os.path.normcase(out_root) == os.path.normcase(d):
            print("--out %s is inside %s, which build.bat reads - pick another folder (or --out . for the catalog folder itself)." % (
                a.out, os.path.basename(d)))
            return 1
    if root and a.only_mine:
        print("--only-mine with --out . would leave only your entries in the folder's catalog.json - drop one of them.")
        return 1
    try:
        with open(src, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except OSError:
        if not has_dlc:
            print("No %s - run import_sources.bat first (it writes your links there; import_dlc.bat writes %s)." % (src, USER_DLC))
            return 1
        print("  no %s - only your add-ons (%s) are added" % (os.path.basename(src), USER_DLC))
        doc = {"schema": USER_SOURCES_SCHEMA, "items": []}
    except ValueError as x:
        print("%s isn't valid JSON: %s" % (src, x))
        return 1
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        print("%s has no \"items\" list (it should be an %s file from import_sources.py)." % (src, USER_SOURCES_SCHEMA))
        return 1
    if doc.get("schema") not in (None, USER_SOURCES_SCHEMA):
        print("  note: schema is %r, expected %s - reading it anyway" % (doc.get("schema"), USER_SOURCES_SCHEMA))
    base_items, tid_src, idoc, ititles, bound = [], {}, None, [], 0
    named = local_names(doc["items"])
    cat, dropped = {}, 0
    # 2.9: your entries replace any copy of them already in catalog.json (a local catalog dropped into the folder, or the
    # last "--out ." run); with --out . the ids that run added (.local_merge.json) go too, so removed entries don't stay
    replace = {e.get("id") for e in doc["items"] if isinstance(e, dict) and e.get("id")}
    if root:
        try:
            with open(os.path.join(repo, LOCAL_MERGE), encoding="utf-8") as f:
                replace |= set(json.load(f).get("ids") or [])
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    if not a.only_mine:
        cpath = os.path.join(repo, "catalog.json")
        try:
            with open(cpath, encoding="utf-8-sig") as f:
                cat = json.load(f)
            base_items = [it for it in cat.get("items", []) if isinstance(it, dict)]
        except (OSError, ValueError, AttributeError) as x:
            print("Can't read %s (%s) - run build.bat first, or use --only-mine for just your entries." % (cpath, x))
            return 1
        n0 = len(base_items)
        base_items = [it for it in base_items if it.get("id") not in replace]
        dropped = n0 - len(base_items)
        if dropped and not root:
            print("  %d of your entries were in catalog.json already (a local catalog copied into the folder?) - yours are used" % dropped)
        base = a.base_url if a.base_url.endswith("/") else a.base_url + "/"
        try:                                          # which of build.bat's pictures are real covers (not placeholders)
            with open(os.path.join(repo, ".art_cache.json"), encoding="utf-8") as f:
                acache = json.load(f)
        except (OSError, ValueError):
            acache = {}
        for it in base_items:
            rel = it.get("boxart_url")
            sig = acache.get(rel) if isinstance(rel, str) else None
            if it.get("title_id") and it.get("kind", "game") in ("game", "title_update") and isinstance(sig, list) and sig and \
                    sig[0] != "placeholder" and not urllib.parse.urlsplit(rel).scheme and os.path.exists(os.path.join(repo, rel.replace("/", os.sep))):
                if it.get("kind", "game") == "game" or it["title_id"] not in tid_src:
                    tid_src[it["title_id"]] = os.path.join(repo, rel.replace("/", os.sep))
            if not root:                              # next to catalog.json its relative links already work
                local_rebase(it, base)
        try:                                          # the XboxUnity game directory (pull_titles.bat)
            idoc, ititles = index_load(repo)
        except ValueError as x:
            print("Stopped: %s. Nothing was written." % x)
            return 1
        if idoc is not None:
            tidx = {t["title_id"]: t for t in ititles}
            for t in ititles:
                rel = t.get("cover_url")
                sig = acache.get(rel) if rel else None
                if rel and isinstance(sig, list) and sig and sig[0] != "placeholder" and os.path.exists(os.path.join(repo, rel.replace("/", os.sep))):
                    tid_src.setdefault(t["title_id"], os.path.join(repo, rel.replace("/", os.sep)))
            for e in doc["items"]:                    # your links bound to their games: the directory's name and section
                if isinstance(e, dict) and e.get("_named") and e.get("title_id") in tidx:
                    t = tidx[e["title_id"]]
                    m = re.search(r" \((v[\d.]+|[0-9A-F]{8})\)$", e.get("title", ""))
                    e["title"] = (t["title"] + (m.group(0) if m else ""))[:128]
                    e["section"] = t.get("section", e.get("section"))
                    bound += 1
    for e in doc["items"]:
        if isinstance(e, dict):
            e.pop("_named", None)
    ids = {it.get("id") for it in base_items}
    urls = {it.get("archive_url") for it in base_items}
    mine, problems, same, nohash, nosize = [], 0, 0, 0, 0
    for n, e in enumerate(doc["items"], 1):
        if not isinstance(e, dict):
            print("  item %d: not a JSON object" % n)
            problems += 1
            continue
        name = "%s.json" % (e.get("id") or "item %d" % n)
        it, bad, warn = live_check(dict(e), name)
        for u in [it.get("archive_url")] + list(it.get("archive_parts") or []):
            if isinstance(u, str) and local_url_secret(u):
                bad.append("archive_url: %s - links can't carry logins (they live in Hdd1:\\Artemis360\\auth.cfg)" % local_url_secret(u))
        if it.get("id") in ids:
            bad.append("id: %s is also in your catalog - give this entry another id in %s" % (it["id"], os.path.basename(src)))
        if it.get("archive_url") in urls and it.get("id") not in ids:
            same += 1
            print("  %s: the same link is already in your catalog - left out" % it.get("id"))
            continue
        if bad:
            problems += 1
            print("  %s: %s" % (e.get("id") or "item %d" % n, "; ".join(bad)))
            continue
        nohash += any(w.startswith("no sha256 or sha1") for w in warn)
        nosize += any(w.startswith("no size_bytes") for w in warn)
        warn = [w for w in warn if not w.startswith(("the file is ", "no sha256 or sha1", "no size_bytes"))]
        ids.add(it["id"])
        urls.add(it["archive_url"])
        mine.append(it)
        if len(doc["items"]) <= 40:
            print("  %-30s %-9s %s%s" % (it["id"], it["section"], it["title"], " (login)" if it.get("requires_auth") else ""))
            for w in warn:
                print("      note: %s" % w)
    if nohash or nosize:
        print("  %s" % "; ".join(x for x in (
            "%d without a sha256 or sha1 (the console can't check those downloads)" % nohash if nohash else "",
            "%d without a size (no free-space check before they download)" % nosize if nosize else "") if x))
    if problems and not a.keep_going:
        print("Stopped: %d entr%s with problems (fix them in %s, or --keep-going to leave them out). Nothing was written." % (
            problems, "y" if problems == 1 else "ies", os.path.basename(src)))
        return 1
    if not mine and not base_items and not (has_dlc and not root):
        print("Nothing to write.")
        return 1
    os.makedirs(out, exist_ok=True)
    if named:
        print("  title IDs: %d of your entries have one in their name (shown without it; covers and title updates go by it)" % named)
    if idoc is not None:
        itids = {t["title_id"] for t in ititles}
        bound = sum(1 for it in mine if it.get("title_id") in itids)
        bgames = len({it.get("title_id") for it in mine if it.get("title_id") in itids})
        print("  game directory: %d of your entries bound to %d of its %s games (they show its names; the rest show "
              "\"No source linked\")" % (bound, bgames, format(len(ititles), ",")))
    if mine and not a.no_covers:
        local_covers(repo, out, mine, tid_src, a, "art/local" if root else "art")
    tu_tids = {it.get("title_id") for it in base_items if it.get("kind") == "title_update"}
    my_tids = {it.get("title_id") for it in mine if it.get("title_id")}
    if my_tids:
        print("  title updates: your catalog has some for %d of your %d games%s" % (
            len(my_tids & tu_tids), len(my_tids), "" if my_tids <= tu_tids or a.tu_titles else
            " (build_local.bat --tu-titles, then pull_tus.bat, gets the official ones for the rest)"))
    if a.tu_titles and my_tids:
        tpath = os.path.join(repo, TU_LIST)
        try:
            with open(tpath, encoding="utf-8-sig") as f:
                ttext = f.read()
        except OSError:
            ttext = TU_TEMPLATE
        have = {m.group(1).upper() for m in re.finditer(r"^\s*([0-9A-Fa-f]{8})\b", ttext, re.M)}
        names = {}
        for it in mine:
            if it.get("title_id"):
                names.setdefault(it["title_id"], re.sub(r" \(v[\d.]+\)$", "", it["title"]))
        add = sorted(t for t in my_tids if t not in have)
        if add:
            if os.path.exists(tpath):
                import shutil
                shutil.copyfile(tpath, tpath + ".bak")
            with open(tpath, "w", encoding="utf-8", newline="\n") as f:
                f.write(ttext.rstrip("\n") + "\n\n# your games (build_local.bat --tu-titles)\n")
                f.write("".join("%s   # %s\n" % (t, names.get(t, "")[:80]) for t in add))
        print("  tu_titles.txt: %d of your games added (%d were in it already). Next: pull_tus.bat, build.bat, build_local.bat." % (
            len(add), len(my_tids) - len(add)))
    mine.sort(key=lambda it: it["title"].casefold())      # A-Z: the store's grids open A-Z and load covers in this order
    items = base_items + mine
    if root and has_dlc:                              # 2.12: the folder's dlc.json is the public one - never yours
        print("  %s: not merged with --out . (the folder's dlc.json stays as build_dlc.bat made it); build_local.bat without"
              " --out puts your add-ons in local_catalog\\Artemis360\\dlc.json" % USER_DLC)
    hd = {"schema": "artemis.catalog/1", "catalog_id": a.catalog_id, "name": a.name}
    if root:                                          # 2.9: the folder's own catalog keeps its name
        hd.update({k: cat[k] for k in ("schema", "catalog_id", "name") if isinstance(cat.get(k), str) and cat[k]})
    head = json.dumps(hd, ensure_ascii=False, separators=(",", ":"))
    body = head[:-1] + ',"items":[\n' + ",\n".join(json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items) + "\n]}\n"
    cpath = os.path.join(out, "catalog.json")
    with open(cpath + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.replace(cpath + ".part", cpath)
    if root:                                          # 2.9: version.txt names the new catalog.json; dlc.json, ia\ and
        ver = local_version(repo, sha256_file(cpath), len(items))   # games_index.json are already in this folder
        with open(os.path.join(repo, LOCAL_MERGE + ".part"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"about": "ids build_catalog.py local --out . added to catalog.json (replaced on its next run)",
                       "ids": sorted(it["id"] for it in mine)}, f, indent=1)
        os.replace(os.path.join(repo, LOCAL_MERGE + ".part"), os.path.join(repo, LOCAL_MERGE))
        print("Wrote %s: %d entr%s of yours + %d from your published catalog%s%s; version.txt (version %s)." % (
            cpath, len(mine), "y" if len(mine) == 1 else "ies", len(base_items),
            " (%d earlier cop%s of yours replaced)" % (dropped, "y" if dropped == 1 else "ies") if dropped else "",
            ", %d left out" % (problems + same) if problems or same else "", ver))
        print("Next: push the folder; consoles pick the new catalog.json up at their next start. build.bat rebuilds catalog.json from"
              " entries\\ alone, so run this again after it.")
        return 0
    if idoc is not None:                              # the directory, its covers pointed at the published repo
        local_rebase(ititles, base)
        ihead = json.dumps({"schema": INDEX_SCHEMA, "source": idoc.get("source") or "", "count": len(ititles)}, ensure_ascii=False, separators=(",", ":"))
        ibody = ihead[:-1] + ',"titles":[\n' + ",\n".join(json.dumps(t, ensure_ascii=False, separators=(",", ":")) for t in ititles) + "\n]}\n"
        with open(os.path.join(out, INDEX_FILE + ".part"), "w", encoding="utf-8", newline="\n") as f:
            f.write(ibody)
        os.replace(os.path.join(out, INDEX_FILE + ".part"), os.path.join(out, INDEX_FILE))
    dlc_note, _ = local_dlc(repo, out, dsrc, a, a.base_url if a.base_url.endswith("/") else a.base_url + "/",
                            items, ititles)       # 2.12: dlc.json + your add-ons (user_dlc_sources.json)
    ia_note = ""
    isrc = os.path.join(repo, "ia", "catalog.json")
    if not a.only_mine and os.path.exists(isrc):      # store 0.6.0: the Internet Archive catalog (manifests are relative to it)
        import shutil
        try:
            iout = os.path.join(out, "ia")
            if os.path.isdir(os.path.join(iout, "manifests")):
                shutil.rmtree(os.path.join(iout, "manifests"))
            os.makedirs(os.path.join(iout, "manifests"), exist_ok=True)
            shutil.copyfile(isrc, os.path.join(iout, "catalog.json"))
            mdir = os.path.join(repo, "ia", "manifests")
            nman = 0
            if os.path.isdir(mdir):
                for fn in os.listdir(mdir):
                    if fn.lower().endswith(".json"):
                        shutil.copyfile(os.path.join(mdir, fn), os.path.join(iout, "manifests", fn))
                        nman += 1
            ia_note = ", ia\\catalog.json (+ %d manifest%s)" % (nman, "" if nman == 1 else "s")
        except OSError as x:
            print("  note: ia\\ not copied (%s)" % x)
    nauth = sum(1 for it in mine if it.get("requires_auth"))
    print("Wrote %s%s%s: %d entr%s of yours%s%s." % (
        cpath, dlc_note, ia_note, len(mine), "y" if len(mine) == 1 else "ies",
        " + %d from your published catalog" % len(base_items) if base_items else "",
        ", %d left out" % (problems + same) if problems or same else ""))
    print("Next: copy the Artemis360 folder from %s to the root of a USB drive (Usb0:\\Artemis360\\catalog.json) and pick the"
          " USB copy in Artemis's Settings > Store catalog." % out_root)
    if nauth:
        print("      %d of your entr%s a login: put an auth.cfg (or cookies.txt) for those sites on the same USB drive, or enter it"
              " on Settings > Network > Server logins from your phone/PC." % (nauth, "y needs" if nauth == 1 else "ies need"))
    ncov = sum(1 for it in mine if it.get("boxart_url"))
    print("      %s" % ("%d of your entries have a cover (in %s)." % (ncov, os.path.join(out, "art")) if ncov else
                       "Your entries have no cover pictures."))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "live":
        sys.exit(main_live(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] in ("pull-tus", "--pull-unity"):
        sys.exit(main_pull_tus(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] in ("title-id", "--title-id"):   # 2.4
        sys.exit(main_title_id(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "pull-titles":                 # the XboxUnity game directory (no links)
        sys.exit(main_pull_titles(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "local":                       # your links -> local_catalog (never the repo)
        sys.exit(main_local(sys.argv[2:]))
    sys.exit(main())
