#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
split_catalog_to_entries.py 1.0 - Artemis 360 catalog tools
Created by V£XNØIR.

Reads a built catalog.json, takes the items whose id starts with "my-",
tidies each one into the entries/*.json form and writes it as its own
entries/<id>.json file, so build.bat can compile them into the main catalog.

What it does to each item
  id      "my-" is removed; characters Windows can't use in a file name
          are replaced with "-". The file is entries/<id>.json.
  title   the 8-character Title ID (415607D1) and the version (v0.0.0.10)
          are taken out of the title into "title_id" and "version".
  kept    section, kind, added_date, package_type, archive_url (exactly as
          it is), size_bytes, sha1, archive_parts, requires_auth.
  filled  category "Games", weekly_downloads 0, likes 0, requires_auth false,
          a description and a placeholder (all-zero) sha256 - only when the
          item doesn't already have them.
  dropped internal "_..." hints and any field the entries don't use (the
          summary lists them; --keep-extra keeps them).

Default input: local_catalog/Artemis360/catalog.json, else catalog.json.
Default output: entries/  (existing files are never overwritten without --force)

Usage (from the catalog folder, or double-click split_entries.bat):
  python tools/split_catalog_to_entries.py
  python tools/split_catalog_to_entries.py --dry-run
  python tools/split_catalog_to_entries.py --latest-only
  python tools/split_catalog_to_entries.py --force
  python tools/split_catalog_to_entries.py --all
  python tools/split_catalog_to_entries.py --input "D:/backup/catalog.json"

Python 3.6+ standard library only.
"""

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

TOOL_NAME = "split_catalog_to_entries"
TOOL_VERSION = "1.0"
CREATOR = "V\u00a3XN\u00d8IR"

USER_PREFIX = "my-"
ZERO_SHA256 = "0" * 64
DEFAULT_CATEGORY = "Games"
DEFAULT_INPUTS = ("local_catalog/Artemis360/catalog.json", "catalog.json")
DEFAULT_OUTPUT = "entries"

# Fields written in this order (when the entry has them).
ORDER = (
    "id", "title", "section", "kind", "category", "weekly_downloads", "likes",
    "added_date", "version", "description", "title_id", "package_type",
    "archive_url", "size_bytes", "sha256", "sha1", "requires_auth",
)
# Download-related fields that some entries carry; kept as they are.
KEEP_AS_IS = (
    "archive_parts", "archive_format", "uncompressed_size",
    "tu_file", "media_id", "base_version",
)

# 8 uppercase hex characters standing on their own (415607D1, 41560817).
TITLE_ID_RE = re.compile(r"(?<![0-9A-Za-z])[0-9A-F]{8}(?![0-9A-Za-z])")
HEX8_RE = re.compile(r"[0-9A-Fa-f]{8}")
# v0.0.0.10, v1.0.254.2, V2.1 (at least one dot).
VERSION_RE = re.compile(r"(?<![0-9A-Za-z])[vV](\d+(?:\.\d+)+)(?!\.?[0-9A-Za-z])")
VERSION_FIELD_RE = re.compile(r"[vV]?(\d+(?:\.\d+)*)")
# Disc 2, Disk2, DVD 2, CD-2 - keeps multi-disc games apart in --latest-only.
DISC_RE = re.compile(r"\b(?:disc|disk|dvd|cd)\s*[-_#]?\s*(\d+)\b", re.IGNORECASE)

BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED = (
    {"CON", "PRN", "AUX", "NUL"}
    | {"COM%d" % i for i in range(10)}
    | {"LPT%d" % i for i in range(10)}
)
TITLE_EDGE_CHARS = " -_,;:|/\u2013\u2014"


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def say(text=""):
    print(text, flush=True)


def plural(n, one, many=None):
    return "%s %s" % (format(n, ","), one if n == 1 else (many or one + "s"))


def find_repo_root():
    """The catalog folder: the first of cwd / the script's parent / the
    script's own folder that has entries\\ or build.bat in it."""
    here = Path(__file__).resolve().parent
    for cand in (Path.cwd(), here.parent, here):
        if (cand / "entries").is_dir() or (cand / "build.bat").is_file():
            return cand
    return Path.cwd()


def show_path(path, root):
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def clean_id(raw):
    """my-call-of-duty-2-415607d1-v0.0.0.10 -> call-of-duty-2-415607d1-v0.0.0.10,
    made safe as a Windows file name."""
    s = raw.strip()
    if s.startswith(USER_PREFIX):
        s = s[len(USER_PREFIX):]
    s = BAD_FILENAME_CHARS.sub("-", s)
    s = re.sub(r"-{2,}", "-", s)
    s = s.strip(" .-")  # Windows drops trailing dots/spaces
    if s and s.split(".")[0].upper() in WINDOWS_RESERVED:
        head, dot, tail = s.partition(".")
        s = head + "-" + dot + tail  # con -> con-, nul.x -> nul-.x
    return s


def tidy_title(s):
    prev = None
    while prev != s:
        prev = s
        # brackets left empty (or holding only separators) once the Title ID
        # and version are gone: "()", "[ ]", "(, )"
        s = re.sub(r"[(\[{][\s,;:\-_/|.]*[)\]}]", " ", s)
        # separators left side by side: "Name -  - Disc 1" -> "Name - Disc 1"
        s = re.sub(r"(?:\s*[-|\u2013\u2014]\s*){2,}", " - ", s)
        s = re.sub(r"\s{2,}", " ", s)
        s = s.strip(TITLE_EDGE_CHARS)
    return s


def parse_title(raw_title, field_title_id, field_version):
    """Returns (title_id, version, clean_title). Either of the first two can
    be None. clean_title can be "" (the caller falls back)."""
    title = raw_title

    title_id = None
    if isinstance(field_title_id, str) and HEX8_RE.fullmatch(field_title_id.strip()):
        title_id = field_title_id.strip().upper()
    if title_id is None:
        found = TITLE_ID_RE.findall(title)
        if found:
            title_id = found[-1]  # the one nearest the end
    if title_id:
        title = re.sub(r"(?<![0-9A-Za-z])%s(?![0-9A-Za-z])" % title_id, " ",
                       title, flags=re.IGNORECASE)

    version = None
    found = VERSION_RE.findall(title)
    if found:
        digits = found[-1]
        version = "v" + digits
        title = re.sub(r"(?<![0-9A-Za-z])[vV]%s(?!\.?[0-9A-Za-z])" % re.escape(digits),
                       " ", title)
    elif isinstance(field_version, str):
        m = VERSION_FIELD_RE.fullmatch(field_version.strip())
        if m:
            version = "v" + m.group(1)

    return title_id, version, tidy_title(title)


def version_key(version):
    """v0.0.0.19 -> (0, 0, 0, 19). Trailing zeros are dropped so v1.0 and
    v1.0.0 compare equal. No version -> () which loses to any version."""
    if not version:
        return ()
    parts = [int(p) for p in version.lstrip("vV").split(".") if p.isdigit()]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


# --------------------------------------------------------------------------
# Building one entry
# --------------------------------------------------------------------------

def build_entry(item, new_id, keep_extra, today):
    """Returns (entry_dict, info) - info holds what the summary needs."""
    raw_title = item.get("title")
    raw_title = raw_title.strip() if isinstance(raw_title, str) else ""
    title_id, version, title = parse_title(raw_title, item.get("title_id"),
                                           item.get("version"))
    if not title:
        title = raw_title or new_id

    e = {}
    e["id"] = new_id
    e["title"] = title
    for key in ("section", "kind"):
        if key in item:
            e[key] = item[key]
    e["category"] = DEFAULT_CATEGORY if is_blank(item.get("category")) else item["category"]
    for key in ("weekly_downloads", "likes"):
        e[key] = item[key] if isinstance(item.get(key), int) and not isinstance(item.get(key), bool) else 0

    filled_date = is_blank(item.get("added_date"))
    e["added_date"] = today if filled_date else item["added_date"]
    if version:
        e["version"] = version

    if is_blank(item.get("description")):
        bits = []
        if title_id:
            bits.append("Title ID: " + title_id)
        if version:
            bits.append(version)
        e["description"] = "%s (%s)." % (title, ", ".join(bits)) if bits else title + "."
    else:
        e["description"] = item["description"]

    if title_id:
        e["title_id"] = title_id
    for key in ("package_type", "archive_url", "size_bytes"):
        if key in item:
            e[key] = item[key]  # verbatim - URLs are never touched
    e["sha256"] = ZERO_SHA256 if is_blank(item.get("sha256")) else item["sha256"]
    if not is_blank(item.get("sha1")):
        e["sha1"] = item["sha1"]
    e["requires_auth"] = item["requires_auth"] if isinstance(item.get("requires_auth"), bool) else False

    for key in KEEP_AS_IS:
        if key in item and key not in e:
            e[key] = item[key]

    used = set(ORDER) | set(KEEP_AS_IS)
    dropped = []
    for key in item:
        if key in e or key in used or key.startswith("_"):
            continue
        if keep_extra:
            e[key] = item[key]
        else:
            dropped.append(key)

    ordered = {k: e[k] for k in ORDER if k in e}
    ordered.update((k, v) for k, v in e.items() if k not in ordered)

    disc = DISC_RE.search(raw_title)
    info = {
        "title_id": title_id,
        "version": version,
        "vkey": version_key(version),
        "disc": int(disc.group(1)) if disc else None,
        "dropped": dropped,
        "filled_date": filled_date,
    }
    return ordered, info


def entry_bytes(entry):
    return (json.dumps(entry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


# --------------------------------------------------------------------------
# --latest-only
# --------------------------------------------------------------------------

def keep_latest(records):
    """Groups by (section, kind, title_id, disc) and keeps the highest
    version. Ties: newer added_date, then the first one in the catalog.
    Items without a Title ID are always kept.
    Returns (kept_records_in_catalog_order, [(dropped, winner), ...])."""
    best = {}
    for rec in records:
        if not rec["title_id"]:
            continue
        key = (rec["entry"].get("section"), rec["entry"].get("kind"),
               rec["title_id"], rec["disc"])
        rank = (rec["vkey"], str(rec["entry"].get("added_date") or ""), -rec["index"])
        if key not in best or rank > best[key][0]:
            best[key] = (rank, rec)

    winners = {id(r) for _, r in best.values()}
    kept, dropped = [], []
    for rec in records:
        if not rec["title_id"] or id(rec) in winners:
            kept.append(rec)
        else:
            key = (rec["entry"].get("section"), rec["entry"].get("kind"),
                   rec["title_id"], rec["disc"])
            dropped.append((rec, best[key][1]))
    return kept, dropped


# --------------------------------------------------------------------------
# Existing entries
# --------------------------------------------------------------------------

def index_existing(out_dir):
    """casefolded id -> file, from file names and the "id" inside each file
    (sub-folders such as entries/title_updates included)."""
    found = {}
    if not out_dir.is_dir():
        return found
    for path in sorted(out_dir.rglob("*.json")):
        found.setdefault(path.stem.casefold(), path)
        try:
            with open(str(path), "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            found.setdefault(data["id"].strip().casefold(), path)
    return found


def write_atomic(path, data):
    tmp = path.with_name(path.name + ".part")
    with open(str(tmp), "wb") as f:
        f.write(data)
    os.replace(str(tmp), str(path))


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def parse_args(argv):
    p = argparse.ArgumentParser(
        prog=TOOL_NAME + ".py",
        description="Split the \"my-\" items of an Artemis 360 catalog.json into "
                    "entries/<id>.json files for build.bat.",
        epilog="Created by %s." % CREATOR)
    p.add_argument("--input", metavar="FILE",
                   help="catalog.json to read (default: local_catalog/Artemis360/"
                        "catalog.json, else catalog.json)")
    p.add_argument("--output-dir", metavar="DIR",
                   help="where the entry files go (default: entries)")
    p.add_argument("--latest-only", action="store_true",
                   help="per Title ID keep only the highest version")
    p.add_argument("--dry-run", action="store_true",
                   help="show what would happen, write nothing")
    p.add_argument("--force", action="store_true",
                   help="overwrite entries/<id>.json files that already exist")
    p.add_argument("--all", action="store_true",
                   help="take every item, not only ids starting with \"my-\"")
    p.add_argument("--keep-extra", action="store_true",
                   help="keep fields the entries don't normally use")
    p.add_argument("--quiet", action="store_true",
                   help="print only the summary")
    p.add_argument("--version", action="version",
                   version="%s %s (by %s)" % (TOOL_NAME, TOOL_VERSION, CREATOR))
    return p.parse_args(argv)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    args = parse_args(argv)
    root = find_repo_root()
    today = datetime.date.today().isoformat()

    say("Artemis 360 - split catalog into entries %s (by %s)" % (TOOL_VERSION, CREATOR))
    say()

    # ---- input -----------------------------------------------------------
    if args.input:
        in_path = Path(args.input)
        if not in_path.is_file():
            say("ERROR: can't find %s" % in_path)
            return 2
    else:
        tried = []
        bases = [root] + ([Path.cwd()] if Path.cwd().resolve() != root.resolve() else [])
        in_path = None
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
            say("ERROR: no catalog.json found. Looked for:")
            for cand in tried:
                say("  " + str(cand))
            say("Run build_local.bat first, or pass --input <file>.")
            return 2

    out_dir = Path(args.output_dir) if args.output_dir else root / DEFAULT_OUTPUT

    try:
        with open(str(in_path), "r", encoding="utf-8-sig") as f:
            catalog = json.load(f)
    except ValueError as exc:
        say("ERROR: %s isn't valid JSON (%s)" % (in_path, exc))
        return 2
    except OSError as exc:
        say("ERROR: can't read %s (%s)" % (in_path, exc))
        return 2

    items = catalog.get("items") if isinstance(catalog, dict) else catalog
    if not isinstance(items, list):
        say("ERROR: %s has no \"items\" list" % in_path)
        return 2

    say("Input:  %s (%s)" % (show_path(in_path, root), plural(len(items), "item")))
    say("Output: %s%s" % (show_path(out_dir, root), os.sep))
    flags = [f for f, on in (("--all", args.all), ("--latest-only", args.latest_only),
                             ("--force", args.force), ("--dry-run", args.dry_run),
                             ("--keep-extra", args.keep_extra)) if on]
    if flags:
        say("Options: " + " ".join(flags))
    say()

    # ---- pick + build ------------------------------------------------------
    # The first item with an id wins (same as a catalog build); later items
    # that clean to the same id - Windows ignores case - are skipped.
    records, bad, skip_dup = [], [], []
    seen = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            if args.all:
                bad.append((index, "not an object"))
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            if args.all:
                bad.append((index, "no id"))
            continue
        raw_id = raw_id.strip()
        if not args.all and not raw_id.startswith(USER_PREFIX):
            continue
        new_id = clean_id(raw_id)
        if not new_id:
            bad.append((index, "id \"%s\" is empty once cleaned" % raw_id))
            continue
        entry, info = build_entry(item, new_id, args.keep_extra, today)
        rec = {"index": index, "raw_id": raw_id, "entry": entry}
        rec.update(info)
        key = new_id.casefold()
        if key in seen:
            skip_dup.append((rec, seen[key]))
            continue
        seen[key] = rec
        records.append(rec)

    picked = len(records) + len(skip_dup) + len(bad)
    deduped = []
    if args.latest_only:
        records, deduped = keep_latest(records)

    # ---- write -------------------------------------------------------------
    existing = index_existing(out_dir)
    out_resolved = out_dir.resolve()
    created, overwritten, unchanged = [], [], []
    skip_exists, skip_elsewhere, failed = [], [], []

    if not args.dry_run and records and not out_dir.is_dir():
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            say("ERROR: can't create %s (%s)" % (out_dir, exc))
            return 2

    for rec in records:
        new_id = rec["entry"]["id"]
        key = new_id.casefold()
        target = out_dir / (new_id + ".json")
        old = existing.get(key)
        if old is not None:
            same_slot = (old.parent.resolve() == out_resolved
                         and old.name.casefold() == target.name.casefold())
            if not same_slot:
                skip_elsewhere.append((rec, old))
                continue
            target = old  # keep the file's own name casing
            if not args.force:
                skip_exists.append((rec, old))
                continue

        data = entry_bytes(rec["entry"])
        if old is not None:
            try:
                with open(str(target), "rb") as f:
                    if f.read() == data:
                        unchanged.append(rec)
                        continue
            except OSError:
                pass

        if not args.dry_run:
            try:
                write_atomic(target, data)
            except OSError as exc:
                failed.append((rec, str(exc)))
                continue
        (overwritten if old is not None else created).append((rec, target))

    # ---- per-item lines ----------------------------------------------------
    if not args.quiet:
        would = "would " if args.dry_run else ""
        def line(tag, text):
            say("  %-14s %s" % (tag, text))
        for rec, target in created:
            e = rec["entry"]
            line(would + "create", "%s   %s | %s | %s" % (
                target.name, e["title"], e.get("title_id", "-"), e.get("version", "-")))
        for rec, target in overwritten:
            line(would + "overwrite", target.name)
        for rec in unchanged:
            line("unchanged", rec["entry"]["id"] + ".json")
        for rec, old in skip_exists:
            line("exists", show_path(old, root))
        for rec, old in skip_elsewhere:
            line("id in use", "%s (already used by %s)" % (rec["entry"]["id"], show_path(old, root)))
        for rec, first in skip_dup:
            line("duplicate", "%s (item #%d, same id as item #%d %s)" % (
                rec["raw_id"], rec["index"], first["index"], first["raw_id"]))
        for rec, winner in deduped:
            line("older", "%s (kept %s)" % (rec["entry"]["id"], winner["entry"].get("version") or winner["entry"]["id"]))
        for index, why in bad:
            line("bad item", "#%d: %s" % (index, why))
        for rec, why in failed:
            line("FAILED", "%s: %s" % (rec["entry"]["id"], why))
        say()

    # ---- summary -----------------------------------------------------------
    say("=" * 60)
    say("Summary%s" % (" (DRY RUN - nothing was written)" if args.dry_run else ""))
    say("=" * 60)
    say("  Picked:        %s%s" % (plural(picked, "item"),
                                   "" if args.all else " (id starts with \"my-\")"))
    say("  Created:       %s" % format(len(created), ","))
    if args.force or overwritten or unchanged:
        say("  Overwritten:   %s" % format(len(overwritten), ","))
        say("  Unchanged:     %s" % format(len(unchanged), ","))
    skipped = len(skip_exists) + len(skip_elsewhere) + len(skip_dup) + len(bad)
    say("  Skipped:       %s" % format(skipped, ","))
    if skip_exists:
        say("                   %s already in %s (--force overwrites)" % (
            format(len(skip_exists), ","), show_path(out_dir, root)))
    if skip_elsewhere:
        say("                   %s whose id another entries file already uses" %
            format(len(skip_elsewhere), ","))
    if skip_dup:
        say("                   %s giving the same id as an earlier item" %
            format(len(skip_dup), ","))
    if bad:
        say("                   %s bad" % format(len(bad), ","))
    if args.latest_only:
        say("  Deduplicated:  %s older version%s left out (--latest-only)" % (
            format(len(deduped), ","), "" if len(deduped) == 1 else "s"))
    if failed:
        say("  FAILED:        %s (see the lines above)" % format(len(failed), ","))

    # notes on what was actually written (or would be)
    done = [rec for rec, _ in created + overwritten]
    notes = []
    n = sum(1 for r in done if not r["title_id"])
    if n:
        notes.append("%s without a Title ID" % format(n, ","))
    n = sum(1 for r in done if not r["version"])
    if n:
        notes.append("%s without a version" % format(n, ","))
    n = sum(1 for r in done if r["filled_date"])
    if n:
        notes.append("%s had no added_date (set to %s)" % (format(n, ","), today))
    kinds = {}
    for r in done:
        k = r["entry"].get("kind")
        if k != "game" and r["entry"].get("category") == DEFAULT_CATEGORY:
            kinds[str(k)] = kinds.get(str(k), 0) + 1
    if kinds:
        notes.append("category \"Games\" given to non-game kinds: " +
                     ", ".join("%s %d" % kv for kv in sorted(kinds.items())))
    dropped = {}
    for r in done:
        for k in r["dropped"]:
            dropped[k] = dropped.get(k, 0) + 1
    if dropped:
        notes.append("fields left out: " +
                     ", ".join("%s (%d)" % kv for kv in sorted(dropped.items())) +
                     " - add --keep-extra to keep them")
    if notes:
        say("  Notes:")
        for text in notes:
            say("    - " + text)

    say()
    if args.dry_run:
        say("Dry run: run again without --dry-run to write the files.")
    elif created or overwritten:
        say("Next: run build.bat to compile the new entries into catalog.json.")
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
