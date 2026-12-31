#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
split_dlc_to_entries.py 1.0 - Artemis 360 catalog tools
Created by V£XNØIR.

Reads your local add-on list and writes every add-on in it as its own entries_dlc/<TITLE ID>/<id>.json, the form
build_dlc.bat (build_dlc_catalog.py 1.1 --entries) reads into the folder's dlc.json.

Input (default user_dlc_sources.json, else local_catalog/Artemis360/dlc.json; --input overrides), either form:
  sparse artemis.dlc/1   {"titles": {"<TITLE ID>": {"game_title": ..., "items": [ ... ]}}}
  flat                   {"items": [ ... ]}   (user_dlc_sources.json from import_dlc.py, title_id in each item)

What it does to each add-on
  title ID  the group's key, else the item's title_id, else one at the end of its title or in its id;
            written as 8 upper-case hex digits; the folder entries_dlc/<TITLE ID>/ is made as needed.
  id        "my-" is removed, then it's made to fit the store's id rule (a-z 0-9 . _ -, 64 at most), which
            also makes it a safe Windows file name. The file is <id>.json.
  title     "title" (or "name") with a trailing _<TITLE ID> / <TITLE ID> taken off. Written as "title" and as
            "name" (build_dlc_catalog.py reads "name"). game_title comes from the title group.
  kept      package_type, archive_url (exactly as it is), size_bytes, sha1, sha256, added_date, requires_auth,
            kind, content_type, files.
  filled    kind "dlc", requires_auth false, sha256 all zeros (= not checked), added_date today - only when
            missing. "_..." fields, install_path, inspected and magic are left out (build_dlc.bat works them out).

Safety
  - An existing entries_dlc file is never overwritten without --force (identical files count as "unchanged").
  - A link that's already in another entries_dlc file, or in the folder's own (public) dlc.json, is left out -
    build_dlc.bat would list it twice otherwise (--include-published writes those anyway).
  - An id another add-on already uses gets a short suffix from its link instead of overwriting it.

Usage (from the catalog folder, or double-click split_dlc_entries.bat):
  python tools/split_dlc_to_entries.py
  python tools/split_dlc_to_entries.py --dry-run
  python tools/split_dlc_to_entries.py --only-my
  python tools/split_dlc_to_entries.py --force
  python tools/split_dlc_to_entries.py --input local_catalog/Artemis360/dlc.json

Python 3.6+ standard library only.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path

TOOL_NAME = "split_dlc_to_entries"
TOOL_VERSION = "1.0"
CREATOR = "V\u00a3XN\u00d8IR"

USER_PREFIX = "my-"
ZERO_SHA256 = "0" * 64
DEFAULT_INPUTS = ("user_dlc_sources.json", "local_catalog/Artemis360/dlc.json")
DEFAULT_OUTPUT = "entries_dlc"
PUBLIC_DLC = "dlc.json"
PUBLISHED_BASE = "https://raw.githubusercontent.com/VEXN0IR/Artemis360-Catalog/main/"   # build_local's base for relative links
ID_MAX = 64                                   # the store's ART_DLC_ID_MAX

ORDER = ("id", "title", "name", "title_id", "game_title", "kind", "package_type", "archive_url", "size_bytes",
         "sha1", "sha256", "added_date", "requires_auth", "content_type", "files")

HEX8 = re.compile(r"[0-9A-Fa-f]{8}")
TOKEN = re.compile(r"(?<![0-9A-Za-z])([0-9A-Fa-f]{8})(?![0-9A-Za-z])")
TITLE_TID_END = re.compile(r"^(?P<name>.*?)[\s_.\-]*[\[(]?(?<![0-9A-Za-z])(?P<tid>[0-9A-Fa-f]{8})[\])]?\s*$")
DATE_LIKE = re.compile(r"^(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")
WINDOWS_RESERVED = ({"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(10)} | {"LPT%d" % i for i in range(10)})


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def say(text=""):
    print(text, flush=True)


def plural(n, one, many=None):
    return "%s %s" % (format(n, ","), one if n == 1 else (many or one + "s"))


def find_repo_root():
    """The catalog folder: the first of cwd / the script's parent / the script's own folder that has
    entries_dlc\\, entries\\, build_dlc.bat or build.bat in it."""
    here = Path(__file__).resolve().parent
    for cand in (Path.cwd(), here.parent, here):
        if any((cand / n).exists() for n in ("entries_dlc", "entries", "build_dlc.bat", "build.bat")):
            return cand
    return Path.cwd()


def show_path(path, root):
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def norm_tid(value):
    """'415608c3' / '0x415608C3' -> '415608C3'; anything else -> ''"""
    if not isinstance(value, str):
        return ""
    s = value.strip()
    if s.lower().startswith("0x"):
        s = s[2:]
    s = s.upper()
    return s if HEX8.fullmatch(s) and s not in ("00000000", "FFFFFFFF") else ""


def looks_like_tid(token):
    """an 8-hex token that reads like a title ID: has a digit (every publisher code does), isn't a date"""
    return bool(norm_tid(token)) and re.search(r"\d", token) is not None and not DATE_LIKE.match(token)


def clean_title(title, tid):
    """'Black Ops II DLC_415608C3' -> ('Black Ops II DLC', '415608C3'); no title ID at the end -> (title, '')"""
    t = (title or "").strip()
    m = TITLE_TID_END.match(t)
    if m:
        token = m.group("tid").upper()
        if token == tid or (looks_like_tid(token) and not tid) or (looks_like_tid(token) and tid and token != tid):
            rest = re.sub(r"[\[(]\s*[\])]\s*$", "", m.group("name")).strip(" _-.")
            return (rest or t), token
    return t, ""


def slug(text):
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"[^a-z0-9._-]+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-._")


def clean_id(raw):
    """my-Call of Duty: BO2? -> call-of-duty-bo2: "my-" off, then the store's id rule (a-z 0-9 . _ -, 64 at most,
    starting with a letter or digit) - every character left is fine in a Windows file name too"""
    s = (raw or "").strip()
    if s.lower().startswith(USER_PREFIX):
        s = s[len(USER_PREFIX):]
    s = slug(s)[:ID_MAX].rstrip("-._")
    head = s.split(".")[0].upper()
    if head in WINDOWS_RESERVED:                       # con, nul.x ... can't be file names on Windows
        s = (s.split(".")[0] + "-dlc" + s[len(head):])[:ID_MAX]
    return s


def with_suffix(cid, url, taken):
    """another add-on has this id: add a short hash of the link"""
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    n = 6
    cand = cid[:ID_MAX - 1 - n].rstrip("-._") + "-" + h[:n]
    while cand.casefold() in taken and n < 40:
        n += 2
        cand = cid[:ID_MAX - 1 - n].rstrip("-._") + "-" + h[:n]
    return cand


def canon_url(url, base=""):
    """a link in one comparable form (for finding the same add-on twice only - links are never changed)"""
    u = url.strip()
    if base and not urllib.parse.urlsplit(u).scheme:
        u = urllib.parse.urljoin(base, u.replace("\\", "/"))
    s = urllib.parse.urlsplit(u)
    return urllib.parse.urlunsplit((s.scheme.lower(), s.netloc.lower(), urllib.parse.unquote(s.path),
                                    urllib.parse.unquote(s.query), ""))


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

def read_items(doc):
    """-> [(group title ID, group game_title, item, where)] from the sparse or the flat form; None if neither"""
    out = []
    if isinstance(doc, dict) and isinstance(doc.get("titles"), dict):
        for key, group in doc["titles"].items():
            if not isinstance(group, dict):
                out.append((key, "", None, "title %s" % key))
                continue
            game = group.get("game_title") if isinstance(group.get("game_title"), str) else ""
            for n, it in enumerate(group.get("items") or [], 1):
                out.append((key, game, it, "%s item %d" % (key, n)))
        return out
    if isinstance(doc, dict) and isinstance(doc.get("titles"), list):          # [{"title_id": ..., "items": [...]}]
        for g in doc["titles"]:
            if isinstance(g, dict):
                key = g.get("title_id") if isinstance(g.get("title_id"), str) else ""
                game = g.get("game_title") if isinstance(g.get("game_title"), str) else ""
                for n, it in enumerate(g.get("items") or [], 1):
                    out.append((key, game, it, "%s item %d" % (key or "?", n)))
        return out
    items = doc.get("items") if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        return None
    return [("", "", it, "item %d" % n) for n, it in enumerate(items, 1)]


def published_links(root):
    """the folder's own dlc.json -> its links (comparable form)"""
    links = set()
    try:
        with open(str(root / PUBLIC_DLC), "r", encoding="utf-8-sig") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return links
    base = doc.get("base_url") if isinstance(doc, dict) and isinstance(doc.get("base_url"), str) and doc["base_url"] else PUBLISHED_BASE
    for _, _, it, _ in read_items(doc) or []:
        if isinstance(it, dict) and isinstance(it.get("archive_url"), str) and it["archive_url"].strip():
            links.add(canon_url(it["archive_url"], base))
    return links


def index_existing(out_dir):
    """entries_dlc/**/*.json -> ({casefolded id: file}, {link: file})"""
    ids, links = {}, {}
    if not out_dir.is_dir():
        return ids, links
    for path in sorted(out_dir.rglob("*.json")):
        ids.setdefault(path.stem.casefold(), path)
        try:
            with open(str(path), "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            if isinstance(data.get("id"), str) and data["id"].strip():
                ids.setdefault(data["id"].strip().casefold(), path)
            u = data.get("archive_url") or data.get("url")
            if isinstance(u, str) and u.strip():
                links.setdefault(canon_url(u), path)
    return ids, links


def entry_bytes(entry):
    return (json.dumps(entry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_atomic(path, data):
    tmp = path.with_name(path.name + ".part")
    with open(str(tmp), "wb") as f:
        f.write(data)
    os.replace(str(tmp), str(path))


# --------------------------------------------------------------------------
# One add-on
# --------------------------------------------------------------------------

def build_entry(group_tid, group_game, it, today):
    """-> (entry, info) or (None, why it can't be used)"""
    url = it.get("archive_url") if isinstance(it.get("archive_url"), str) else it.get("url")
    if not isinstance(url, str) or not re.match(r"https?://", url.strip(), re.I):
        return None, "no http(s) archive_url"
    raw_id = it.get("id").strip() if isinstance(it.get("id"), str) else ""
    raw_title = next((it[k] for k in ("title", "name") if isinstance(it.get(k), str) and it[k].strip()), "")
    tid = norm_tid(group_tid) or norm_tid(it.get("title_id"))
    title, title_tid = clean_title(raw_title, tid)
    how = "group" if norm_tid(group_tid) else "title_id" if tid else ""
    if not tid and title_tid:
        tid, how = title_tid, "title"
    if not tid:
        toks = [t for t in TOKEN.findall(raw_id) if looks_like_tid(t)]
        if toks:
            tid, how = toks[-1].upper(), "id"
    if not tid:
        return None, "no title ID (not in its group, its title_id, its title or its id)"
    game = (group_game or (it.get("game_title") if isinstance(it.get("game_title"), str) else "") or "").strip()
    cid = clean_id(raw_id) or ("%s-%s" % (tid.lower(), slug(title) or "dlc"))[:ID_MAX].rstrip("-._")
    if not title:
        title = game or cid
    e = {"id": cid, "title": title, "name": title, "title_id": tid}
    if game:
        e["game_title"] = game
    e["kind"] = it["kind"] if isinstance(it.get("kind"), str) and it["kind"].strip() else "dlc"
    guessed = False
    if isinstance(it.get("package_type"), str) and it["package_type"].strip():
        e["package_type"] = it["package_type"]
    else:
        ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lstrip(".").lower()
        e["package_type"] = ext if ext in ("zip", "7z", "rar") else "raw"
        guessed = True
    e["archive_url"] = url                                       # verbatim - links are never touched
    if "size_bytes" in it and it["size_bytes"] is not None:
        e["size_bytes"] = it["size_bytes"]
    if isinstance(it.get("sha1"), str) and it["sha1"].strip():
        e["sha1"] = it["sha1"]
    e["sha256"] = it["sha256"] if isinstance(it.get("sha256"), str) and it["sha256"].strip() else ZERO_SHA256
    filled_date = not (isinstance(it.get("added_date"), str) and it["added_date"].strip())
    e["added_date"] = today if filled_date else it["added_date"]
    e["requires_auth"] = it["requires_auth"] if isinstance(it.get("requires_auth"), bool) else False
    if isinstance(it.get("content_type"), str) and it["content_type"].strip():
        e["content_type"] = it["content_type"]
    if isinstance(it.get("files"), list) and it["files"]:
        e["files"] = it["files"]
    entry = {k: e[k] for k in ORDER if k in e}
    info = {"raw_id": raw_id, "how": how, "title_tid": title_tid, "filled_date": filled_date, "guessed": guessed,
            "nosize": "size_bytes" not in e, "my": raw_id.startswith(USER_PREFIX)}
    return entry, info


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def parse_args(argv):
    p = argparse.ArgumentParser(
        prog=TOOL_NAME + ".py",
        description="Split a local add-on list (user_dlc_sources.json or local_catalog/Artemis360/dlc.json) into "
                    "entries_dlc/<TITLE ID>/<id>.json files for build_dlc.bat.",
        epilog="Created by %s." % CREATOR)
    p.add_argument("--input", metavar="FILE",
                   help="the add-on list to read (default: user_dlc_sources.json, else local_catalog/Artemis360/dlc.json)")
    p.add_argument("--output-dir", metavar="DIR", help="where the entry files go (default: entries_dlc)")
    p.add_argument("--only-my", action="store_true", help="only add-ons whose id starts with \"my-\"")
    p.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
    p.add_argument("--force", action="store_true", help="overwrite entries_dlc files that already exist")
    p.add_argument("--include-published", action="store_true",
                   help="also write add-ons whose link is already in the folder's own dlc.json")
    p.add_argument("--quiet", action="store_true", help="print only the summary")
    p.add_argument("--version", action="version", version="%s %s (by %s)" % (TOOL_NAME, TOOL_VERSION, CREATOR))
    return p.parse_args(argv)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parse_args(argv)
    root = find_repo_root()
    today = datetime.date.today().isoformat()

    say("Artemis 360 - split add-ons (DLC) into entries_dlc %s (by %s)" % (TOOL_VERSION, CREATOR))
    say()

    # ---- input -----------------------------------------------------------
    if args.input:
        in_path = Path(args.input)
        if not in_path.is_file():
            say("ERROR: can't find %s" % in_path)
            return 2
    else:
        tried, in_path = [], None
        bases = [root] + ([Path.cwd()] if Path.cwd().resolve() != root.resolve() else [])
        for base in bases:
            for rel in DEFAULT_INPUTS:
                cand = base / rel
                tried.append(cand)
                if cand.is_file():
                    in_path = cand
                    break
            if in_path:
                break
        if in_path is None:
            say("ERROR: no add-on list found. Looked for:")
            for cand in tried:
                say("  " + str(cand))
            say("Run import_dlc.bat (user_dlc_sources.json) or build_local.bat first, or pass --input <file>.")
            return 2
    out_dir = Path(args.output_dir) if args.output_dir else root / DEFAULT_OUTPUT
    try:
        with open(str(in_path), "r", encoding="utf-8-sig") as f:
            doc = json.load(f)
    except ValueError as exc:
        say("ERROR: %s isn't valid JSON (%s)" % (in_path, exc))
        return 2
    except OSError as exc:
        say("ERROR: can't read %s (%s)" % (in_path, exc))
        return 2
    rows = read_items(doc)
    if rows is None:
        say("ERROR: %s has neither a \"titles\" object (artemis.dlc/1) nor an \"items\" list" % in_path)
        return 2
    form = "sparse artemis.dlc/1" if isinstance(doc, dict) and "titles" in doc else "flat item list"
    say("Input:  %s (%s, %s)" % (show_path(in_path, root), form, plural(len(rows), "add-on")))
    say("Output: %s%s" % (show_path(out_dir, root), os.sep))
    flags = [f for f, on in (("--only-my", args.only_my), ("--force", args.force), ("--dry-run", args.dry_run),
                             ("--include-published", args.include_published)) if on]
    if flags:
        say("Options: " + " ".join(flags))
    say()

    # ---- build -----------------------------------------------------------
    pub = set() if args.include_published else published_links(root)
    ex_ids, ex_links = index_existing(out_dir)
    taken = set(ex_ids)                       # casefolded ids already used (files on disk + this run)
    seen_links = {}
    per_tid = {}                              # tid -> {"game": ..., "counts": {...}}
    created, overwritten, unchanged, renamed = [], [], [], []
    skip_exists, skip_samelink, skip_pub, skip_dup, skip_notmy, bad, failed = [], [], [], [], [], [], []
    notes = {"filled_date": 0, "guessed": 0, "nosize": 0, "mismatch": []}

    def count(tid, game, what):
        t = per_tid.setdefault(tid, {"game": game, "counts": {}})
        if game and not t["game"]:
            t["game"] = game
        t["counts"][what] = t["counts"].get(what, 0) + 1

    for gtid, ggame, it, where in rows:
        if not isinstance(it, dict):
            bad.append((where, "not a JSON object"))
            continue
        raw_id = it.get("id").strip() if isinstance(it.get("id"), str) else ""
        if args.only_my and not raw_id.startswith(USER_PREFIX):
            skip_notmy.append(raw_id or where)
            continue
        entry, info = build_entry(gtid, ggame, it, today)
        if entry is None:
            bad.append(("%s (%s)" % (raw_id, where) if raw_id else where, info))
            continue
        tid, game = entry["title_id"], entry.get("game_title", "")
        link = canon_url(entry["archive_url"])
        if info["title_tid"] and info["title_tid"] != tid:
            notes["mismatch"].append("%s: its title ends in %s, its group is %s - the group's is used" % (entry["id"], info["title_tid"], tid))
        if link in pub:
            skip_pub.append(entry)
            count(tid, game, "in dlc.json")
            continue
        if link in seen_links:
            skip_dup.append((entry, seen_links[link]))
            count(tid, game, "duplicate")
            continue
        seen_links[link] = entry
        target = out_dir / tid / (entry["id"] + ".json")

        def is_target(p):
            return p.parent.resolve() == target.parent.resolve() and p.name.casefold() == target.name.casefold()
        old = None                                # the file this add-on would replace: it already has this link
        old_link_file = ex_links.get(link)
        if old_link_file is not None:
            if not is_target(old_link_file):
                skip_samelink.append((entry, old_link_file))
                count(tid, game, "same link elsewhere")
                continue
            old = old_link_file
        key = entry["id"].casefold()
        if old is None and (key in taken or target.exists()):
            # the id is another add-on's (a different link, or one written earlier in this run): keep both
            new_id = with_suffix(entry["id"], entry["archive_url"], taken)
            renamed.append((entry["id"], new_id))
            entry["id"] = new_id
            key = new_id.casefold()
            target = out_dir / tid / (new_id + ".json")
        taken.add(key)
        same_slot = old is not None
        data = entry_bytes(entry)
        if same_slot:
            target = old
            if not args.force:
                skip_exists.append((entry, old))
                count(tid, game, "exists")
                continue
            try:
                with open(str(old), "rb") as f:
                    if f.read() == data:
                        unchanged.append((entry, old))
                        count(tid, game, "unchanged")
                        continue
            except OSError:
                pass
        if not args.dry_run:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                write_atomic(target, data)
            except OSError as exc:
                failed.append((entry, str(exc)))
                count(tid, game, "failed")
                continue
        (overwritten if same_slot else created).append((entry, target, info))
        count(tid, game, "overwritten" if same_slot else "created")
        notes["filled_date"] += info["filled_date"]
        notes["guessed"] += info["guessed"]
        notes["nosize"] += info["nosize"]

    # ---- per-item lines --------------------------------------------------
    if not args.quiet:
        would = "would " if args.dry_run else ""

        def line(tag, text):
            say("  %-15s %s" % (tag, text))
        for entry, target, info in created:
            line(would + "create", "%s   %s" % (show_path(target, out_dir), entry["title"]))
        for entry, target, info in overwritten:
            line(would + "overwrite", show_path(target, out_dir))
        for entry, old in unchanged:
            line("unchanged", show_path(old, out_dir))
        for entry, old in skip_exists:
            line("exists", show_path(old, out_dir))
        for entry, old in skip_samelink:
            line("same link", "%s (already in %s)" % (entry["id"], show_path(old, root)))
        for entry in skip_pub:
            line("in dlc.json", "%s (the published dlc.json has this link)" % entry["id"])
        for entry, first in skip_dup:
            line("duplicate", "%s (same link as %s)" % (entry["id"], first["id"]))
        for old_id, new_id in renamed:
            line("renamed", "%s -> %s (another add-on has that id)" % (old_id, new_id))
        for where, why in bad:
            line("bad", "%s: %s" % (where, why))
        for entry, why in failed:
            line("FAILED", "%s: %s" % (entry["id"], why))
        say()

    # ---- summary ---------------------------------------------------------
    say("=" * 64)
    say("Summary%s" % (" (DRY RUN - nothing was written)" if args.dry_run else ""))
    say("=" * 64)
    say("  Title IDs:     %s" % format(len(per_tid), ","))
    for tid in sorted(per_tid)[:40]:
        t = per_tid[tid]
        c = ", ".join("%d %s" % (n, w) for w, n in sorted(t["counts"].items(), key=lambda kv: (kv[0] != "created", kv[0])))
        say("    %s  %-36s %s" % (tid, (t["game"] or "-")[:36], c))
    if len(per_tid) > 40:
        say("    ... and %d more" % (len(per_tid) - 40))
    say("  Created:       %s" % format(len(created), ","))
    if args.force or overwritten or unchanged:
        say("  Overwritten:   %s" % format(len(overwritten), ","))
        say("  Unchanged:     %s" % format(len(unchanged), ","))
    skipped = len(skip_exists) + len(skip_samelink) + len(skip_pub) + len(skip_dup) + len(skip_notmy) + len(bad)
    say("  Skipped:       %s" % format(skipped, ","))
    for n, text in ((len(skip_exists), "already in %s (--force overwrites)" % show_path(out_dir, root)),
                    (len(skip_samelink), "whose link another entries_dlc file already has"),
                    (len(skip_pub), "already in the folder's dlc.json (--include-published writes them)"),
                    (len(skip_dup), "listed twice in the input"),
                    (len(skip_notmy), "not \"my-\" (--only-my)"),
                    (len(bad), "bad (no http(s) link or no title ID)")):
        if n:
            say("                   %s %s" % (format(n, ","), text))
    if renamed:
        say("  Renamed:       %s (another add-on had the id: a short suffix was added)" % format(len(renamed), ","))
    if failed:
        say("  FAILED:        %s (see the lines above)" % format(len(failed), ","))
    extra = []
    if notes["filled_date"]:
        extra.append("%d had no added_date (set to %s)" % (notes["filled_date"], today))
    if notes["guessed"]:
        extra.append("%d had no package_type (taken from the link)" % notes["guessed"])
    if notes["nosize"]:
        extra.append("%d without size_bytes" % notes["nosize"])
    extra += notes["mismatch"][:5]
    if extra:
        say("  Notes:")
        for text in extra:
            say("    - " + text)
    say()
    if args.dry_run:
        say("Dry run: run again without --dry-run to write the files.")
    elif created or overwritten:
        say("Next: build.bat if your catalog changed, then build_dlc.bat - it reads entries_dlc\\ into the folder's dlc.json.")
    else:
        say("Nothing new was written.")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(130)
    except BrokenPipeError:
        sys.exit(1)
