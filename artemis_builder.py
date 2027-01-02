#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Artemis 360 Builder 1.2.1 - every Artemis360-Catalog tool in one file, BadBuilder style.
Created by V£XNØIR.

This one file IS the toolset: build_catalog, build_dlc_catalog, build_ia_catalog, sync_releases,
import_sources, import_dlc, import_missing, import_and_split, split_catalog_to_entries and
split_dlc_to_entries are built in (their complete sources are at the end of this file, one "#|"
in front of each line). The catalog folder needs no other .py or .bat file - updating the tools
means replacing this file. The builder writes its tools to a private cache folder
(%LOCALAPPDATA%\Artemis360\Builder) and runs them from there with the catalog folder as the
working folder, so they behave exactly as the separate files did.

Double-click "Artemis360 Builder.bat" or this file. Arrow keys and Enter pick, Esc goes back.
The options the old .bat files took on a command line are switches on each item's own screen;
the menu remembers them in .builder_prefs.json (never the GitHub token).

Keys on a tool's screen: O opens its folder, P pastes links from the clipboard (tools that
read links). After a run: L opens the full log in Notepad, O opens the folder.
Quick workflows (top of the menu) runs the usual jobs in one go.

Command line (no menu, no saved options - it works exactly like the .bat files did):
  py artemis_builder.py --list                  every task name
  py artemis_builder.py <task> [options]        run one task; the options go to its tool
  py artemis_builder.py build --unity-covers retail
  py artemis_builder.py build_local --out .     (the old .bat names work too)
  py artemis_builder.py build_catalog.py live . an old "py <tool>.py ..." command, unchanged
  py artemis_builder.py "D:\Games\Halo 3"       a dragged folder or file: title ID lookup
  py artemis_builder.py --tools                 the built-in tools and their versions
  py artemis_builder.py --extract-tools DIR     write the built-in tools out as .py files

Needs Python 3.8 or newer. Pillow (py -m pip install pillow) for the catalog pictures.
"""

import os
import re
import sys
import json
import time
import shlex
import codecs
import signal
import shutil
import getpass
import hashlib
import tempfile
import textwrap
import threading
import subprocess
import importlib.util

VERSION = "1.2.1"
CREATOR = "V£XNØIR"
REPO = "github.com/VEXN0IR/Artemis360-Catalog"
IS_WIN = os.name == "nt"
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable or ("python" if IS_WIN else "python3")
PREFS_FILE = ".builder_prefs.json"
REFRESH_SECS = 2.0            # menus re-count their badges and checks this often while they wait


def _find_root():
    """The catalog folder: this file's folder, else the current one - whichever looks like a catalog."""
    for d in (HERE, os.getcwd()):
        if any(os.path.exists(os.path.join(d, n)) for n in ("entries", "version.txt", "catalog.json", "build_catalog.py")):
            return d
    return HERE


ROOT = _find_root()


def rp(*parts):
    """A path inside the catalog folder."""
    return os.path.join(ROOT, *parts)


# --------------------------------------------------------------------------------------------
#  Terminal: colours, keys, drawing
# --------------------------------------------------------------------------------------------

class T:
    vt = False      # VT sequences work here (colours, cursor moves)
    tty = False     # a real keyboard and screen


PAL = {
    "moon":  (94, 100, 128),     # Night Hunt moon purple #5E6480
    "lilac": (164, 170, 210),
    "white": (238, 240, 246),
    "dim":   (128, 132, 152),
    "ok":    (112, 204, 142),
    "bad":   (236, 108, 108),
    "warn":  (234, 192, 98),
}

STD_INPUT, STD_OUTPUT = 0xFFFFFFF6, 0xFFFFFFF5
_K32 = []


def kernel32():
    """kernel32 with proper 64-bit handle types (Windows only)."""
    if not _K32:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetStdHandle.argtypes = [wintypes.DWORD]
        k.GetStdHandle.restype = wintypes.HANDLE
        k.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k.GetConsoleMode.restype = wintypes.BOOL
        k.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.SetConsoleMode.restype = wintypes.BOOL
        k.FlushConsoleInputBuffer.argtypes = [wintypes.HANDLE]
        k.FlushConsoleInputBuffer.restype = wintypes.BOOL
        k.SetConsoleTitleW.argtypes = [wintypes.LPCWSTR]
        k.SetConsoleTitleW.restype = wintypes.BOOL
        _K32.append(k)
    return _K32[0]


def _enable_vt():
    if not sys.stdout.isatty():
        return False
    if not IS_WIN:
        return os.environ.get("TERM", "") != "dumb"
    try:
        import ctypes
        from ctypes import wintypes
        k32 = kernel32()
        h = k32.GetStdHandle(STD_OUTPUT)
        mode = wintypes.DWORD()
        if not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return False
        if mode.value & 0x0004:
            return True
        return bool(k32.SetConsoleMode(h, mode.value | 0x0004))
    except Exception:
        return False


def term_init():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except Exception:
            pass
    T.tty = sys.stdin.isatty() and sys.stdout.isatty()
    T.vt = T.tty and not os.environ.get("ARTEMIS_PLAIN") and _enable_vt()
    if IS_WIN and T.tty:
        try:
            kernel32().SetConsoleTitleW("Artemis 360 Builder")
        except Exception:
            pass


OUT_LOCK = threading.RLock()


def out(s):
    with OUT_LOCK:
        sys.stdout.write(s)
        sys.stdout.flush()


def sgr(name, bold=False, back=None):
    if not T.vt:
        return ""
    r, g, b = PAL[name]
    s = "\x1b[38;2;%d;%d;%dm" % (r, g, b)
    if back:
        r, g, b = PAL[back]
        s += "\x1b[48;2;%d;%d;%dm" % (r, g, b)
    s += "\x1b[1m" if bold else "\x1b[22m"
    return s


def paint(text, name, bold=False):
    if not T.vt or not text:
        return text
    return sgr(name, bold) + text + "\x1b[0m"


def render(segs, width, fill_back=None):
    """segs: [(text, colour, bold)] -> one line cut to width (visible characters)."""
    parts, used = [], 0
    for seg in segs:
        text, name = seg[0], seg[1]
        bold = seg[2] if len(seg) > 2 else False
        if used >= width:
            break
        room = width - used
        if len(text) > room:
            text = text[:max(0, room - 1)] + "…"
        used += len(text)
        if T.vt and name:
            parts.append(sgr(name, bold, fill_back) + text + ("" if fill_back else "\x1b[0m"))
        else:
            parts.append(text)
    if fill_back and T.vt:
        parts.append(" " * max(0, width - used) + "\x1b[0m")
    return "".join(parts)


def term_size():
    s = shutil.get_terminal_size((110, 30))
    return max(40, s.columns), max(16, s.lines)


def cursor(show):
    if T.vt:
        out("\x1b[?25h" if show else "\x1b[?25l")


def clear_screen():
    if T.vt:
        out("\x1b[2J\x1b[H")
    else:
        out("\n")


def drain_keys():
    """Throw away keys waiting in the console - including both halves of an arrow or function key
    (\\x00 / \\xe0 + code) - so a stray press never lands in a menu, a text prompt or a script."""
    if not T.tty:
        return
    try:
        if IS_WIN:
            import msvcrt
            while msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0") and msvcrt.kbhit():
                    msvcrt.getwch()
            try:
                k32 = kernel32()
                k32.FlushConsoleInputBuffer(k32.GetStdHandle(STD_INPUT))
            except Exception:
                pass
        else:
            import termios
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:
        pass


_WIN_EXT = {"H": "up", "P": "down", "K": "left", "M": "right", "G": "home", "O": "end",
            "I": "pgup", "Q": "pgdn", "S": "del"}
_ESC_SEQ = {"[A": "up", "[B": "down", "[C": "right", "[D": "left", "OA": "up", "OB": "down",
            "OC": "right", "OD": "left", "[H": "home", "[F": "end", "OH": "home", "OF": "end",
            "[1~": "home", "[4~": "end", "[5~": "pgup", "[6~": "pgdn", "[3~": "del", "[Z": "up"}


def _name_key(ch):
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x1b":
        return "esc"
    if ch in ("\x08", "\x7f"):
        return "back"
    if ch == "\x03":
        return "ctrl-c"
    if ch == "\t":
        return "down"
    if ch == " ":
        return "space"
    return ch.lower()


def read_key(timeout=None):
    """One key as a name ('up', 'enter', 'esc', 'o' ...), or None if timeout seconds pass first."""
    if IS_WIN:
        import msvcrt
        if timeout is not None:
            end = time.time() + timeout
            while not msvcrt.kbhit():
                if time.time() >= end:
                    return None
                time.sleep(0.02)
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return _WIN_EXT.get(msvcrt.getwch(), "")
        return _name_key(ch)
    import termios
    import tty
    import select
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        if timeout is not None and not select.select([fd], [], [], timeout)[0]:
            return None
        b = os.read(fd, 1)
        if b == b"\x1b":
            seq = b""
            while len(seq) < 6 and select.select([fd], [], [], 0.04)[0]:
                seq += os.read(fd, 1)
                if seq[-1:].isalpha() or seq[-1:] == b"~":
                    break
            return _ESC_SEQ.get(seq.decode("ascii", "replace"), "esc" if not seq else "")
        if b and b[0] >= 0xC0:
            need = 1 if b[0] < 0xE0 else 2 if b[0] < 0xF0 else 3
            b += os.read(fd, need)
        return _name_key(b.decode("utf-8", "replace"))
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


# --------------------------------------------------------------------------------------------
#  Banner and header
# --------------------------------------------------------------------------------------------

BIG = [
    " █████╗ ██████╗ ████████╗███████╗███╗   ███╗██╗███████╗    ██████╗  ██████╗  ██████╗ ",
    "██╔══██╗██╔══██╗╚══██╔══╝██╔════╝████╗ ████║██║██╔════╝    ╚════██╗██╔════╝ ██╔═████╗",
    "███████║██████╔╝   ██║   █████╗  ██╔████╔██║██║███████╗     █████╔╝███████╗ ██║██╔██║",
    "██╔══██║██╔══██╗   ██║   ██╔══╝  ██║╚██╔╝██║██║╚════██║     ╚═══██╗██╔═══██╗████╔╝██║",
    "██║  ██║██║  ██║   ██║   ███████╗██║ ╚═╝ ██║██║███████║    ██████╔╝╚██████╔╝╚██████╔╝",
    "╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝   ╚══════╝╚═╝     ╚═╝╚═╝╚══════╝    ╚═════╝  ╚═════╝  ╚═════╝ ",
]
BIG_360 = 59          # where "360" starts in BIG

SMALL = [
    "   _   ___ _____ ___ __  __ ___ ___   ____  __  __  ",
    "  /_\\ | _ \\_   _| __|  \\/  |_ _/ __| |__ / / / /  \\ ",
    " / _ \\|   / | | | _|| |\\/| || |\\__ \\  |_ \\/ _ \\ () |",
    "/_/ \\_\\_|_\\ |_| |___|_|  |_|___|___/ |___/\\___/\\__/ ",
]

# The crescent moon (purple) with the arrow (white) through it
MOON = [
    ("    ▄▄███▀▀  ", ""),
    ("  ▄██▀▀      ", ""),
    (" ██▌", "────────►"),
    (" ██▌         ", ""),
    ("  ▀██▄▄      ", ""),
    ("    ▀▀███▄▄  ", ""),
]
MOON_W = 14


def _big_row(row):
    if not T.vt:
        return row
    parts, last = [], None
    for i, ch in enumerate(row):
        if ch == "█":
            name = "lilac" if i >= BIG_360 else "white"
        elif ch == " ":
            name = None
        else:
            name = "moon"
        if name != last:
            parts.append("\x1b[0m" if name is None else sgr(name, name != "moon"))
            last = name
        parts.append(ch)
    parts.append("\x1b[0m")
    return "".join(parts)


def banner_lines(width):
    tag = "B U I L D E R   %s" % VERSION
    by = "by " + CREATOR
    if width >= len(BIG[0]) + MOON_W + 1:
        lines = []
        for (moon, arrow), row in zip(MOON, BIG):
            m = paint(moon, "moon", True) + paint(arrow, "white", True)
            pad = " " * (MOON_W - len(moon) - len(arrow))
            lines.append(m + pad + _big_row(row))
        gap = len(BIG[0]) - len(tag) - len(by) - 1
        lines.append(" " * MOON_W + paint(tag, "lilac", True) + " " * gap + paint(by, "dim"))
        return lines
    if width >= len(BIG[0]) + 1:
        lines = [_big_row(r) for r in BIG]
        gap = len(BIG[0]) - len(tag) - len(by) - 1
        lines.append(paint(tag, "lilac", True) + " " * gap + paint(by, "dim"))
        return lines
    if width >= len(SMALL[0]) + 1:
        lines = [paint(r, "white", True) for r in SMALL]
        lines.append(paint(tag, "lilac", True) + "  " + paint(by, "dim"))
        return lines
    return [compact_header(width)]


def compact_header(width):
    return render([("ARTEMIS 360 ", "white", True), ("BUILDER %s" % VERSION, "lilac", True),
                   ("  ·  by %s" % CREATOR, "dim")], width)


def read_kv(path):
    vals = {}
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip()
    except OSError:
        pass
    return vals


def _num(v):
    try:
        return "{:,}".format(int(v))
    except (TypeError, ValueError):
        return v or "?"


def active_lines(path):
    """Lines of a list file that aren't blank or # comments."""
    n = 0
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                if line.split("#", 1)[0].strip():
                    n += 1
    except OSError:
        return None
    return n


def files_under(folder, exts=None, skip=("readme.txt",)):
    found = []
    base = rp(folder)
    if not os.path.isdir(base):
        return found
    for d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for f in files:
            low = f.lower()
            if f.startswith(".") or low in skip or low.endswith((".part", ".tmp")):
                continue
            if exts and not low.endswith(exts):
                continue
            found.append(os.path.join(d, f))
    return found


def release_files():
    return files_under("releases", (".zip", ".7z", ".rar", ".json"))


def dlc_sources():
    staged = files_under("dlc_staging")
    entries = [f for f in files_under("entries_dlc") if f.lower().endswith(".json")]
    return len(staged), len(entries)


def local_ready():
    return os.path.isfile(rp("local_catalog", "Artemis360", "catalog.json"))


def badge(key):
    """A live count shown next to a tool in the menus: (text, colour), or None."""
    if key in ("build-dlc", "flow-dlc"):
        staged, entries = dlc_sources()
        if staged:
            return "(%s staged)" % _num(staged), "warn"
        if entries:
            return "(%s entries)" % _num(entries), "lilac"
        return "(empty)", "dim"
    if key == "sync":
        n = len(release_files())
        return ("(%s waiting)" % _num(n), "warn") if n else ("(empty)", "dim")
    if key == "build-ia":
        n = active_lines(rp("ia_uploads.txt"))
        return ("(%s active)" % _num(n), "lilac") if n else ("(empty)", "dim")
    if key == "usb":
        return ("(local ready)", "ok") if local_ready() else ("(not built)", "dim")
    return None


def status_segments():
    v = read_kv(rp("version.txt"))
    segs = []
    if v.get("items"):
        built = v.get("built", "")
        m = re.match(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d)", built)
        when = ("%s %s UTC" % m.groups()) if m else built
        segs += [("Catalog ", "dim"), (_num(v["items"]) + (" item" if v["items"] == "1" else " items"), "white", True)]
        if when:
            segs += [("  built " + when, "dim")]
        if v.get("dlc_titles"):
            segs += [("   DLC ", "dim"), (_num(v["dlc_titles"]) + " games", "white")]
        if v.get("index_titles"):
            segs += [("   Directory ", "dim"), (_num(v["index_titles"]) + " games", "white")]
        if v.get("ia_apps"):
            segs += [("   Archive ", "dim"), (_num(v["ia_apps"]) + " apps", "white")]
    else:
        segs += [("No catalog built here yet (version.txt has no items line).", "dim")]
    rel = release_files()
    if rel:
        segs += [("   releases\\ ", "dim"), ("%d file%s" % (len(rel), "" if len(rel) == 1 else "s"), "warn")]
    return segs


def warning_lines():
    w = list(tool_problems())
    for name, disk, inside in newer_on_disk():
        w.append("%s in this folder is %s, newer than the built-in %s (the built-in one runs) - update the builder."
                 % (old_path(name), disk, inside))
    if not has_pillow():
        w.append("Pillow isn't installed - Build catalog needs it for the pictures. Setup check installs it.")
    return w


def header_lines(width):
    lines = banner_lines(width)
    lines.append("")
    lines.append(render(status_segments(), width))
    for w in warning_lines():
        lines.append(render([("! " + w, "warn")], width))
    return lines


# --------------------------------------------------------------------------------------------
#  Menus
# --------------------------------------------------------------------------------------------

class Item:
    """kind: item (can be picked), head (a small title), gap (blank), text (a line of words).
    badge: (text, colour) shown right after the label - a live count."""

    def __init__(self, label, value=None, hint="", help="", kind="item", colour="white",
                 right="", cycle=False, badge=None):
        self.label, self.value, self.hint, self.help = label, value, hint, help
        self.kind, self.colour, self.right, self.cycle = kind, colour, right, cycle
        self.badge = badge


def Head(label):
    return Item(label, kind="head")


def Gap():
    return Item("", kind="gap")


KEYS = "↑↓ move   Enter select   ←→ change a setting   1-9 jump   Esc back"


def _label_width(it):
    n = len(it.label)
    if it.badge:
        n += 2 + len(it.badge[0])
    if it.right:
        n += 2 + len(it.right)
    return n


def _item_line(it, selected, number, width, col=34):
    if it.kind == "gap":
        return ""
    if it.kind == "head":
        return render([("  " + it.label.upper(), "moon", True)], width)
    if it.kind == "text":
        return render([("  " + it.label, it.colour)], width)
    num = str(number) if number and number <= 9 else " "
    segs = [(" ► " if selected else "   ", "white", True), (num + "  ", "lilac" if selected else "dim"),
            (it.label, it.colour if not selected else "white", selected)]
    if it.badge:
        text, colour = it.badge
        segs.append(("  " + text, "lilac" if (selected and colour == "dim") else colour))
    if it.right:
        segs.append(("  " + it.right, "white" if selected else "lilac"))
    if it.hint:
        segs.append((" " * max(2, col - _label_width(it)) + it.hint, "lilac" if selected else "dim"))
    if selected:
        return render(segs, width, fill_back="moon")
    return render(segs, width)


def _wrap(text, width, limit=None):
    lines = []
    for para in (text or "").split("\n"):
        lines += textwrap.wrap(para, max(20, width)) or [""]
    return lines[:limit] if limit else lines


_INLINE = [0]          # lines the last inline menu drew (so the next one can draw over it)
_CUR = [None]          # where the highlight was when the last menu returned


def menu(items, intro=(), index=None, header=True, footer=KEYS, inline=False, refresh=None,
         hotkeys=None, replace=0):
    """Returns (action, value): action is 'enter', 'hotkey', 'left', 'right' or None (Esc).
    refresh: called every REFRESH_SECS while waiting -> new (items, intro) or None (live badges, checks).
    hotkeys: {'o': value, ...} - one key picks that value. replace: draw over the last inline menu."""
    hotkeys = hotkeys or {}

    def picks(its):
        return [i for i, it in enumerate(its) if it.kind == "item"]

    pick = picks(items)
    if not pick:
        return None, None
    cur = index if index in pick else pick[0]
    if not T.vt:
        return _plain_menu(items, intro, pick, hotkeys)
    prev = replace if inline else 0
    last = None
    top = 0
    heads = {}
    tick = time.time() + REFRESH_SECS
    cursor(False)
    if not inline:
        clear_screen()
    try:
        while True:
            width, rows = term_size()
            w = width - 1
            _CUR[0] = cur
            numbers = {i: n + 1 for n, i in enumerate(pick)}
            col = min(max(20, w - 31), max([20] + [_label_width(items[i]) + 3 for i in pick if items[i].hint]))
            if header and not inline and w not in heads:
                heads[w] = header_lines(w) + [""]
            head = heads[w] if (header and not inline) else []
            intro_l = [render(l, w) if isinstance(l, list) else l for l in intro]
            help_l = [render([("   " + h, "dim")], w) for h in _wrap(items[cur].help, w - 4, 2)]
            help_l += [""] * (2 - len(help_l))
            foot = ["", render([(" " + footer, "dim")], w)] if footer else []
            body = [_item_line(it, i == cur, numbers.get(i), w, col) for i, it in enumerate(items)]
            fixed = len(intro_l) + 1 + len(help_l) + len(foot)
            room = rows - 1
            if not inline and len(head) + fixed + len(body) > room:
                head = ([compact_header(w)] + [render([("! " + x, "warn")], w) for x in warning_lines()] + [""]) \
                    if header else []
            avail = room - len(head) - fixed
            if len(body) > avail and avail >= 3:
                span = avail - 2
                if cur < top + 1:
                    top = max(0, cur - 1)
                elif cur > top + span - 2:
                    top = min(len(body) - span, cur - span + 2)
                top = max(0, min(top, len(body) - span))
                shown = [render([("   ▲ more", "dim")], w) if top > 0 else ""]
                shown += body[top:top + span]
                shown += [render([("   ▼ more", "dim")], w) if top + span < len(body) else ""]
                body = shown
            lines = head + intro_l + body + [""] + help_l + foot
            if lines != last:
                if inline:
                    if prev:
                        out("\x1b[%dF" % prev)
                    out("".join(l + "\x1b[K\n" for l in lines) + "\x1b[J")
                    prev = len(lines)
                    _INLINE[0] = prev
                else:
                    out("\x1b[H" + "\x1b[K\n".join(lines) + "\x1b[K\x1b[J")
                last = lines
            k = read_key(timeout=max(0.05, tick - time.time()))
            if k is None:                                   # nothing pressed: re-count, redraw if it changed
                tick = time.time() + REFRESH_SECS
                heads.clear()
                if refresh:
                    new = refresh()
                    if new:
                        value = items[cur].value
                        items, intro = new
                        pick = picks(items)
                        if not pick:
                            return None, None
                        cur = next((i for i in pick if items[i].value == value), pick[0])
                        _CUR[0] = cur
                continue
            pos = pick.index(cur)
            if k in hotkeys:
                return "hotkey", hotkeys[k]
            if k in ("up", "w", "k"):
                cur = pick[(pos - 1) % len(pick)]
            elif k in ("down", "s", "j"):
                cur = pick[(pos + 1) % len(pick)]
            elif k in ("home", "pgup"):
                cur = pick[0]
            elif k in ("end", "pgdn"):
                cur = pick[-1]
            elif k in ("enter", "space"):
                return "enter", items[cur].value
            elif k in ("left", "a", "right", "d"):
                if items[cur].cycle:
                    return ("left" if k in ("left", "a") else "right"), items[cur].value
            elif k in ("esc", "back", "q", "ctrl-c"):
                return None, None
            elif k.isdigit() and k != "0" and int(k) <= len(pick):
                cur = pick[int(k) - 1]
                _CUR[0] = cur
                return "enter", items[cur].value
    finally:
        cursor(True)


def _plain_menu(items, intro, pick, hotkeys=None):
    """For windows without VT support: a numbered list and a typed answer."""
    hotkeys = hotkeys or {}
    print()
    for l in intro:
        print(render(l, 200) if isinstance(l, list) else l)
    n = 0
    for it in items:
        if it.kind == "item":
            n += 1
            print("  %2d) %s%s%s%s" % (n, it.label, ("  " + it.badge[0]) if it.badge else "",
                                       ("  " + it.right) if it.right else "", ("   - " + it.hint) if it.hint else ""))
        elif it.kind == "head":
            print("  " + it.label.upper())
        elif it.kind == "text":
            print("  " + it.label)
        else:
            print()
    letters = (", " + "/".join(k.upper() for k in hotkeys)) if hotkeys else ""
    while True:
        drain_keys()
        try:
            a = input("Pick a number (Enter = 1, 0 = back%s): " % letters).strip()
        except EOFError:
            return None, None
        if a == "":
            a = "1"
        if a == "0":
            return None, None
        if a.lower() in hotkeys:
            return "hotkey", hotkeys[a.lower()]
        if a.isdigit() and 1 <= int(a) <= len(pick):
            return "enter", items[pick[int(a) - 1]].value


def ask_yes_no(question, default=False):
    items = [Item("Yes", True), Item("No", False)]
    act, val = menu(items, intro=["", [("  " + question, "warn", True)]], inline=True,
                    index=0 if default else 1, footer="↑↓ move   Enter select   Esc = No")
    return bool(val) if act == "enter" else False


def press_any_key(text="Press any key to go back."):
    if not T.tty:
        return
    drain_keys()
    out(paint("\n  " + text, "dim"))
    cursor(False)
    try:
        read_key()
    finally:
        cursor(True)
        out("\n")


# --------------------------------------------------------------------------------------------
#  Clipboard, text prompts, opening things
# --------------------------------------------------------------------------------------------

def read_clipboard():
    """The clipboard's text, or None. tkinter first (fast, no window shown), then PowerShell."""
    try:
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        try:
            text = root.clipboard_get()
        finally:
            root.destroy()
        if text and text.strip():
            return text
    except Exception:
        pass
    if IS_WIN:
        try:
            cp = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-Clipboard -Raw"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=10, creationflags=0x08000000)
            text = cp.stdout.decode("utf-8", "replace").lstrip("\ufeff")
            if cp.returncode == 0 and text.strip():
                return text
        except Exception:
            pass
    return None


def links_path(key):
    return os.path.join(tempfile.gettempdir(), "Artemis360_links_%s.txt" % key)


def is_pasted_links(v):
    return bool(v) and os.path.basename(v).startswith("Artemis360_links_") and \
        os.path.normcase(os.path.dirname(os.path.abspath(v))) == os.path.normcase(tempfile.gettempdir())


def write_links_file(key, text):
    """Pasted links -> a links file in %TEMP% (one per line). Returns (path, how many) or (None, 0)."""
    lines = [l.strip() for l in text.replace("\r", "\n").split("\n")]
    lines = [l for l in lines if l]
    n = len([l for l in lines if not l.startswith("#")])
    if not n:
        return None, 0
    path = links_path(key)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return path, n


def count_links(path):
    return active_lines(path) or 0


PASTE_NOTE = "Enter keeps it · a single - clears it · P then Enter pastes from the clipboard"


def ask_text(title, help_text, current, path=False, links_key=None):
    """Typed value. Enter keeps the current one, - clears it, P pastes the clipboard."""
    clear_screen()
    print(render([("  " + title, "white", True)], 200))
    for l in _wrap(help_text, min(90, term_size()[0] - 5)):
        print(paint("  " + l, "dim"))
    if path:
        print(paint("  You can drag a file or folder onto this window instead of typing it.", "dim"))
    print()
    shown = ("%d pasted links" % count_links(current)) if is_pasted_links(current) else current
    print(paint("  Now: ", "dim") + (shown if shown else paint("(nothing)", "dim")))
    print(paint("  " + PASTE_NOTE, "dim"))
    drain_keys()
    try:
        v = input(paint("  > ", "lilac", True)).strip()
    except EOFError:
        return current
    if v == "":
        return current
    if v == "-":
        return ""
    if v.lower() == "p":
        clip = read_clipboard()
        if not clip:
            print(paint("  The clipboard is empty or holds no text - nothing changed.", "warn"))
            press_any_key("Press any key.")
            return current
        if links_key:
            p, n = write_links_file(links_key, clip)
            return p or current
        if path:
            first = next((l.strip() for l in clip.splitlines() if l.strip()), "")
            return first.strip('"').strip("'")
        return " ".join(clip.split())
    if path:
        v = v.strip('"').strip("'")
    return v


def ask_secret(title, help_text, current):
    clear_screen()
    print(render([("  " + title, "white", True)], 200))
    for l in _wrap(help_text, min(90, term_size()[0] - 5)):
        print(paint("  " + l, "dim"))
    print()
    print(paint("  " + PASTE_NOTE, "dim"))
    print(paint("  What you type isn't shown.", "dim"))
    drain_keys()
    try:
        v = getpass.getpass("  > ").strip()
    except (EOFError, KeyboardInterrupt):
        return current
    if v == "":
        return current
    if v == "-":
        return ""
    if v.lower() == "p":
        clip = read_clipboard()
        if not clip or not clip.strip():
            print(paint("  The clipboard is empty or holds no text - nothing changed.", "warn"))
            press_any_key("Press any key.")
            return current
        return clip.strip()
    return v


def open_file(path):
    """Opens a file or folder the way a double-click would (Explorer, Notepad ...)."""
    try:
        if IS_WIN:
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


DROP_FOLDERS = ("releases", "dlc_staging", "entries", "entries_dlc")


def folder_label(rel):
    if not rel:
        return "the catalog folder"
    if os.path.isabs(rel):
        return rel
    return rel.replace("/", "\\").rstrip("\\") + "\\"


def open_folder(rel):
    """Opens one of the tool's folders in Explorer. A drop folder that isn't there yet is made; for an
    output folder that isn't built yet, the nearest folder that exists opens. -> (opened, path)"""
    path = rp(rel) if rel else ROOT
    if not os.path.isdir(path):
        first = rel.replace("\\", "/").split("/")[0] if rel and not os.path.isabs(rel) else ""
        if first in DROP_FOLDERS:
            try:
                os.makedirs(path, exist_ok=True)
            except OSError:
                pass
        while not os.path.isdir(path) and os.path.dirname(path) != path:
            path = os.path.dirname(path)
    return open_file(path), path


def open_path(rel):
    path = rp(rel)
    if not os.path.exists(path):
        return False
    return open_file(path)


# --------------------------------------------------------------------------------------------
#  Running the scripts: live output through a pipe, kept for the log, old .bat names translated
# --------------------------------------------------------------------------------------------

# ---- the built-in tools: sources at the end of this file, written to a cache folder and run from there ----

TOOL_FILES = ["build_catalog.py", "build_dlc_catalog.py", "build_ia_catalog.py", "sync_releases.py",
              "import_sources.py", "import_dlc.py", "import_missing.py", "import_and_split.py",
              "split_catalog_to_entries.py", "split_dlc_to_entries.py"]
OLD_TOOL_PATHS = {"import_and_split.py": os.path.join("tools", "import_and_split.py"),
                  "split_catalog_to_entries.py": os.path.join("tools", "split_catalog_to_entries.py"),
                  "split_dlc_to_entries.py": os.path.join("tools", "split_dlc_to_entries.py")}
_BUNDLE = []
_TOOLS_DIR = []
_TOOLS_READY = []
_VER_CACHE = {}


def old_path(name):
    """Where a tool's separate .py file used to live in the catalog folder."""
    return OLD_TOOL_PATHS.get(name, name)


def bundle():
    """The built-in tools, read once from the "#@tool" blocks at the end of this file:
    {file name: {"version", "sha256", "source", "ok"}} - ok is False if a block no longer matches its hash."""
    if not _BUNDLE:
        tools = {}
        try:
            with open(os.path.abspath(__file__), encoding="utf-8-sig") as f:
                text = f.read()
        except OSError:
            text = ""
        name, meta, lines = None, {}, []
        for line in text.split("\n"):
            if name is None:
                if line.startswith("#@tool "):
                    parts = line[7:].split()
                    name, lines = parts[0], []
                    meta = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
            elif line.startswith("#|"):
                lines.append(line[2:].rstrip("\r"))
            elif line.startswith("#@end"):
                src = "\n".join(lines) + "\n"
                meta["source"] = src
                meta["ok"] = hashlib.sha256(src.encode("utf-8")).hexdigest() == meta.get("sha256")
                tools[name] = meta
                name = None
            else:
                name = None                              # a damaged block: leave it out
        _BUNDLE.append(tools)
    return _BUNDLE[0]


def tool_problems():
    b = bundle()
    gone = [n for n in TOOL_FILES if n not in b]
    probs = []
    if gone:
        probs.append("This builder file lacks %d built-in tool%s (%s) - get a fresh artemis_builder.py."
                     % (len(gone), "" if len(gone) == 1 else "s", ", ".join(gone)))
    changed = [n for n in TOOL_FILES if n in b and not b[n]["ok"]]
    if changed:
        probs.append("Built-in %s changed since this builder was made (it still runs)." % ", ".join(changed))
    return probs


def _ver_tuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def file_version(path):
    """A tool file's VERSION / TOOL_VERSION, or None (cached by modification time)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime, st.st_size)
    if key not in _VER_CACHE:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                head = f.read(65536)
            m = re.search(r'^(?:TOOL_)?VERSION\s*=\s*"([0-9.]+)"', head, re.M)
            _VER_CACHE[key] = m.group(1) if m else None
        except OSError:
            _VER_CACHE[key] = None
    return _VER_CACHE[key]


def newer_on_disk():
    """Separate tool files left in the catalog folder that are newer than the built-in ones (those aren't used)."""
    b = bundle()
    found = []
    for n in TOOL_FILES:
        v = file_version(rp(old_path(n)))
        inside = b.get(n, {}).get("version")
        if v and inside and _ver_tuple(v) > _ver_tuple(inside):
            found.append((n, v, inside))
    return found


def tools_dir():
    """The private folder the built-in tools run from: one per version of the tools."""
    if not _TOOLS_DIR:
        b = bundle()
        key = hashlib.sha256("".join("%s=%s;" % (n, b[n].get("sha256", "")) for n in TOOL_FILES if n in b)
                             .encode("utf-8")).hexdigest()[:12]
        if IS_WIN:
            base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        else:
            base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        d = os.path.join(base, "Artemis360", "Builder", "tools-" + key)
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            d = os.path.join(tempfile.gettempdir(), "Artemis360_Builder", "tools-" + key)
        _TOOLS_DIR.append(d)
    return _TOOLS_DIR[0]


def ensure_tools():
    """Writes the built-in tools into tools_dir() unless they're already there, byte for byte. -> folder"""
    d = tools_dir()
    if _TOOLS_READY:
        return d
    b = bundle()
    os.makedirs(d, exist_ok=True)
    for n in TOOL_FILES:
        if n not in b:
            continue
        data = b[n]["source"].encode("utf-8")
        path = os.path.join(d, n)
        try:
            with open(path, "rb") as f:
                same = f.read() == data
        except OSError:
            same = False
        if not same:
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
    parent = os.path.dirname(d)
    try:                                              # earlier versions of the tools aren't needed any more
        for old in os.listdir(parent):
            if re.match(r"^tools-[0-9a-f]{12}$", old) and os.path.join(parent, old) != d:
                shutil.rmtree(os.path.join(parent, old), ignore_errors=True)
    except OSError:
        pass
    _TOOLS_READY.append(True)
    return d


def tool(name, *args):
    """The command line that runs a built-in tool (written out just before it runs)."""
    return [PY, os.path.join(tools_dir(), name)] + list(args)


def extract_tools(folder):
    """Writes the built-in tools as ordinary .py files, in the catalog folder's old layout (tools/ for three)."""
    b = bundle()
    written = []
    for n in TOOL_FILES:
        if n not in b:
            continue
        path = os.path.join(folder, old_path(n))
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "wb") as f:
            f.write(b[n]["source"].encode("utf-8"))
        written.append(path)
    return written

OLD_BATS = ["build.bat", "build_dlc.bat", "build_ia.bat", "build_local.bat", "import_and_split.bat",
            "import_dlc.bat", "import_missing.bat", "import_sources.bat", "pull_all_tus.bat", "pull_titles.bat",
            "pull_tus.bat", "split_dlc_entries.bat", "split_entries.bat", "sync_github.bat", "sync_releases.bat",
            "title_id.bat"]
OLD_DIR = "old_tools"
BAT_RE = re.compile(r"\b(%s)\.bat\b" % "|".join(re.escape(b[:-4]) for b in sorted(OLD_BATS, key=len, reverse=True)),
                    re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")

CTRL_C_CODES = (130, -2, 3221225786, -1073741510)
_ctrl_c_seen = [0]


def has_pillow():
    try:
        return importlib.util.find_spec("PIL") is not None
    except Exception:
        return False


def show_cmd(argv):
    shown = []
    for i, a in enumerate(argv):
        if a == PY and i == 0:
            continue
        if i == 1 and os.path.dirname(a) == tools_dir() and os.path.basename(a) in TOOL_FILES:
            a = os.path.basename(a)[:-3]             # a built-in tool: shown by its name
        elif a == PY:
            a = "py"
        if " " in a or not a:
            a = '"%s"' % a
        shown.append(a)
    return " ".join(shown)


def rule(title, width=None):
    width = width or term_size()[0] - 1
    t = "── %s " % title
    return paint(t, "lilac", True) + paint("─" * max(0, width - len(t)), "moon")


class Capture:
    """What a run printed, kept in memory for the log (the oldest part goes past about 16 MB)."""
    LIMIT = 16 * 1024 * 1024

    def __init__(self):
        self.parts, self.size, self.dropped = [], 0, 0

    def add(self, s):
        self.parts.append(s)
        self.size += len(s)
        while self.size > self.LIMIT and len(self.parts) > 1:
            d = self.parts.pop(0)
            self.size -= len(d)
            self.dropped += len(d)

    def text(self):
        return "".join(self.parts)


def _pump(stream, on_text):
    """Copies a script's output to this window as it comes (prompts and all) and hands it on."""
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    fd = stream.fileno()
    held = ""
    while True:
        try:
            b = os.read(fd, 65536)
        except OSError:
            b = b""
        s = held + (dec.decode(b) if b else dec.decode(b"", True))
        held = ""
        if b and s.endswith("\r"):                       # maybe half of a \r\n
            held, s = "\r", s[:-1]
        if s:
            s = s.replace("\r\n", "\n")
            out(s)
            if on_text:
                on_text(s)
        if not b:
            break
    try:
        stream.close()
    except Exception:
        pass


def spawn(argv, env=None, on_text=None):
    """Runs a script in this window. Its output streams through a pipe (so it can be kept for the log);
    its questions still read your keyboard directly."""
    e = dict(os.environ)
    e["ARTEMIS_NO_PAUSE"] = "1"
    e["PYTHONUNBUFFERED"] = "1"             # live output through the pipe
    e["PYTHONIOENCODING"] = "utf-8"         # Japanese titles and the like survive the pipe
    if T.tty:
        cols, rows = term_size()
        e["COLUMNS"], e["LINES"] = str(cols), str(rows)
    e.update(env or {})
    cursor(True)
    drain_keys()
    if len(argv) > 1 and os.path.dirname(argv[1]) == tools_dir():
        try:
            ensure_tools()
        except OSError as ex:
            msg = "  Couldn't write the built-in tools to %s: %s\n" % (tools_dir(), ex)
            out(paint(msg, "bad"))
            if on_text:
                on_text(msg)
            return 126

    def on_ctrl_c(signum, frame):
        _ctrl_c_seen[0] += 1
        if _ctrl_c_seen[0] == 1:
            out(paint("\n  Ctrl+C - letting the step stop and save what it has...\n", "warn"))

    try:
        p = subprocess.Popen(argv, cwd=ROOT, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    except OSError as ex:
        msg = "  Couldn't start %s: %s\n" % (argv[1] if len(argv) > 1 else argv[0], ex)
        out(paint(msg, "bad"))
        if on_text:
            on_text(msg)
        return 127
    reader = threading.Thread(target=_pump, args=(p.stdout, on_text), daemon=True)
    reader.start()
    old = signal.signal(signal.SIGINT, on_ctrl_c)
    try:
        while True:
            try:
                rc = p.wait(timeout=0.25)     # short waits, so Ctrl+C is noticed at once on Windows too
                break
            except subprocess.TimeoutExpired:
                continue
            except KeyboardInterrupt:
                on_ctrl_c(None, None)
        reader.join(10)
    finally:
        signal.signal(signal.SIGINT, old)
        if T.vt:
            _enable_vt()      # in case the script changed the console mode
    return rc


class Run:
    """One press of Run: the steps it takes, everything they printed, and what they suggested next."""

    def __init__(self, task, vals, extra, interactive):
        self.task, self.vals, self.extra, self.interactive = task, vals, list(extra or []), interactive
        self.steps = 0
        self.stopped = False
        self.log = Capture()
        self.mentions = []               # (old .bat name, said on a "Next" line), in order
        self.executed = set([task.key])
        self.started = time.time()

    def args(self, key=None):
        """The options chosen on a task's screen (this task, or another one for recipes)."""
        t = TASKS[key] if key else self.task
        vals = SESSION.get(t.key) or t.defaults()
        a = t.opt_args(vals)
        if key is None:
            a += self.extra
        return a

    def env(self, key=None):
        t = TASKS[key] if key else self.task
        return t.opt_env(SESSION.get(t.key) or t.defaults())

    def emit(self, line=""):
        print(line)
        self.log.add(line + "\n")

    def note(self, text, colour="dim"):
        self.emit(paint("  " + text, colour))

    def step(self, title, argv, env=None, key=None):
        self.steps += 1
        self.executed.add(key or self.task.key)
        self.emit()
        self.emit(rule(title))
        self.emit(paint("  " + show_cmd(argv), "dim"))
        self.emit()
        got = []

        def on_text(s):
            got.append(s)
            self.log.add(s)

        before = _ctrl_c_seen[0]
        rc = spawn(argv, env, on_text)
        if _ctrl_c_seen[0] > before or rc in CTRL_C_CODES:
            self.stopped = True
        text = "".join(got)
        if text and not text.endswith("\n"):
            self.emit()
        self.hints(text)
        if rc == 0 and not self.stopped:
            self.emit(paint("\n  √ %s finished" % title, "ok"))
        elif self.stopped:
            self.emit(paint("\n  × %s stopped with Ctrl+C" % title, "warn"))
        else:
            self.emit(paint("\n  × %s stopped (exit code %s)" % (title, rc), "bad"))
        return rc

    def hints(self, text):
        """Old .bat names in a script's output -> where that tool is in this menu."""
        seen = []
        for line in text.splitlines():
            nxt = "next" in line.lower()
            for m in BAT_RE.finditer(line):
                bat = m.group(0).lower()
                self.mentions.append((bat, nxt))
                if bat not in seen:
                    seen.append(bat)
        shown = [(b, find_task(b)) for b in seen]
        shown = [(b, t) for b, t in shown if t]
        if shown:
            self.emit()
        for bat, t in shown:
            self.emit(paint("  Hint: ", "lilac", True) + paint('"%s"' % bat, "white") +
                      paint(" → " + menu_path(t), "lilac"))

    def suggestion(self):
        """The tool the output suggested last ("Next:" lines first) that didn't already run -> (key, bat)."""
        for pool in ([b for b, n in self.mentions if n], [b for b, n in self.mentions]):
            for bat in reversed(pool):
                t = find_task(bat)
                if t and t.key not in self.executed:
                    return t.key, bat
        return None, None


def fmt_time(s):
    s = int(round(s))
    if s < 60:
        return "%ds" % s
    if s < 3600:
        return "%dm %02ds" % (s // 60, s % 60)
    return "%dh %02dm" % (s // 3600, (s % 3600) // 60)


def log_text(run, task, rc, secs):
    body = ANSI_RE.sub("", run.log.text()).replace("\r\n", "\n")
    lines = []
    for line in body.split("\n"):
        if "\r" in line:                                  # progress that overwrote itself: keep the last state
            parts = [p for p in line.split("\r") if p.strip()]
            line = parts[-1] if parts else ""
        lines.append(line)
    if rc == 0 and not run.stopped:
        result = "Done"
    elif run.stopped:
        result = "Stopped with Ctrl+C"
    else:
        result = "Stopped (exit code %s)" % rc
    head = ["Artemis 360 Builder %s (created by %s) - %s" % (VERSION, CREATOR, task.title),
            "Started %s · took %s · %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(run.started)),
                                          fmt_time(secs), result),
            "Folder: " + ROOT, "=" * 78]
    if run.log.dropped:
        head.append("[... %d MB of earlier output left out ...]" % (run.log.dropped // (1024 * 1024)))
    return "\n".join(head + lines).rstrip() + "\n"


def save_log(run, task, rc, secs):
    name = "Artemis360_Builder_%s_%s.txt" % (task.key, time.strftime("%Y%m%d-%H%M%S", time.localtime(run.started)))
    path = os.path.join(tempfile.gettempdir(), name)
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(log_text(run, task, rc, secs))
    return path


# --------------------------------------------------------------------------------------------
#  Options on a task's screen
# --------------------------------------------------------------------------------------------

class Opt:
    def __init__(self, kind, flag, label, help="", choices=None, default=None, path=False,
                 repeat=False, tokens=None):
        self.kind, self.flag, self.label, self.help = kind, flag, label, help
        self.choices, self.default, self.path, self.repeat = choices, default, path, repeat
        self.tokens = tokens or ([flag] if flag else [])
        self.key = kind + ":" + (flag or label) + ("=" + " ".join(tokens) if tokens else "")
        self.pref = " ".join(self.tokens) if (kind == "flag" and self.tokens) else (flag or label)

    def initial(self):
        if self.kind == "flag":
            return False
        if self.kind == "choice":
            return self.default
        return ""

    def args(self, v):
        if self.kind == "flag":
            return list(self.tokens) if v else []
        if self.kind == "choice":
            return [self.flag, v] if v is not None and v != self.default else []
        if self.kind == "text" and v:
            if self.repeat:
                a = []
                for part in re.split(r"[\s,]+", v.strip()):
                    if part:
                        a += [self.flag, part]
                return a
            return [self.flag, v]
        return []

    def shown(self, v):
        if self.kind == "flag":
            return "[x]" if v else "[ ]"
        if self.kind == "choice":
            for val, lab in self.choices:
                if val == v:
                    return "◄ %s ►" % lab
            return str(v)
        if self.kind == "env":
            if v:
                return "set for this session"
            return "from %s" % self.flag if os.environ.get(self.flag) else "not set"
        if is_pasted_links(v):
            return "%d pasted links" % count_links(v)
        return v if v else "(none)"


def F(flag, label, help="", tokens=None):
    return Opt("flag", flag, label, help, tokens=tokens)


def C(flag, label, choices, default, help=""):
    return Opt("choice", flag, label, help, choices=choices, default=default)


def X(flag, label, help="", path=False, repeat=False):
    return Opt("text", flag, label, help, path=path, repeat=repeat)


def E(var, label, help=""):
    return Opt("env", var, label, help)


DRY = F("--dry-run", "Dry run", "show what would happen and write nothing")
VERBOSE = F("-v", "Verbose", "print more about each file")
LINKS = X("--links", "Links from a text file", "read the links from this text file instead of pasting them "
          "(one per line, # = comment). P on the tool's screen fills it from the clipboard.", path=True)


# --------------------------------------------------------------------------------------------
#  The tasks (one per old .bat file, plus recipes and quick workflows)
# --------------------------------------------------------------------------------------------

class Task:
    def __init__(self, key, title, group, was, blurb, about, opts=(), run=None, ok="", fail="",
                 next=(), preflight=None, actions=(), aliases=(), folder=None):
        self.key, self.title, self.group, self.was, self.blurb = key, title, group, was, blurb
        self.about, self.opts, self._run = about, list(opts), run
        self.ok, self.fail, self.next = ok, fail, next
        self.preflight = preflight or (lambda vals: [])
        self.actions = list(actions)
        self.aliases = list(aliases)
        self.folder = folder            # its main folder ("" = the catalog folder), or a function of the options

    def defaults(self):
        d = dict((o.key, o.initial()) for o in self.opts)
        d["__extra"] = ""
        return d

    def opt_args(self, vals):
        a = []
        for o in self.opts:
            if o.kind != "env":
                a += o.args(vals.get(o.key, o.initial()))
        return a + split_extra(vals.get("__extra", ""))

    def opt_env(self, vals):
        e = {}
        for o in self.opts:
            if o.kind == "env" and vals.get(o.key):
                e[o.flag] = vals[o.key]
        return e

    def message(self, which, vals):
        m = self.ok if which == "ok" else self.fail
        return m(vals) if callable(m) else m

    def next_steps(self, vals, rc):
        n = self.next(vals, rc) if callable(self.next) else list(self.next)
        return [k for k in n if k in TASKS]

    def folder_for(self, vals):
        return self.folder(vals) if callable(self.folder) else self.folder

    def changed(self, vals):
        return any(vals.get(o.key, o.initial()) != o.initial() for o in self.opts if o.kind != "env") or \
            bool(vals.get("__extra"))


def split_extra(s):
    if not s or not s.strip():
        return []
    try:
        parts = shlex.split(s, posix=False)
    except ValueError:
        parts = s.split()
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


def _flag(vals, task_key, flag):
    t = TASKS[task_key]
    for o in t.opts:
        if o.flag == flag and o.kind == "flag":
            return bool(vals.get(o.key))
    return False


def _opt_val(vals, task_key, flag):
    for o in TASKS[task_key].opts:
        if o.flag == flag:
            return vals.get(o.key)
    return None


# ---- the steps the tasks share ----

def do_build(run, key=None):
    return run.step("Build catalog", tool("build_catalog.py", "live", ".") + run.args(key), key="build")


def do_checklist(run, build_rc=None):
    argv = tool("sync_releases.py", "--checklist")
    if build_rc is not None:
        argv += ["--build-result", str(build_rc)]
    return run.step("Readiness checklist", argv, key="checklist")


def dlc_argv(extra):
    argv = tool("build_dlc_catalog.py", "--base-catalog", "catalog.json", "--source", "dlc_staging")
    if os.path.isdir(rp("entries_dlc")):
        argv += ["--entries", "entries_dlc"]
    argv += ["--output", "dlc.json", "--base-url",
             "https://github.com/VEXN0IR/Artemis360-Catalog/releases/download/dlc", "--flat"]
    return argv + extra


def cookies_path():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, "Artemis360", "cookies.txt")


def ia_argv(extra):
    argv = tool("build_ia_catalog.py", "-o", "ia", "--list", "ia_uploads.txt", "--version-file", "version.txt")
    if os.path.isfile(cookies_path()):
        argv += ["--cookies", cookies_path()]
    return argv + extra


def skipped_rest(run, rc, what):
    run.emit()
    run.note("Ctrl+C: %s didn't run. What was done so far is kept." % what, "warn")
    return rc if rc else 130


# ---- each task's own run ----

def run_build(run):
    return do_build(run)


def run_sync(run, github=False):
    argv = tool("sync_releases.py") + (["--github"] if github else []) + run.args()
    s = run.step("Sync GitHub releases" if github else "Sync releases folder", argv, run.env())
    if run.stopped:
        return skipped_rest(run, s, "Build catalog and the checklist")
    b = do_build(run, "build")
    do_checklist(run, b)
    return b


def run_checklist(run):
    return run.step("Readiness checklist", tool("sync_releases.py", "--checklist") + run.args())


def run_build_dlc(run):
    os.makedirs(rp("dlc_staging"), exist_ok=True)
    return run.step("Build DLC catalog", dlc_argv(run.args()))


def run_build_ia(run):
    return run.step("Build Internet Archive catalog", ia_argv(run.args()))


def run_import(run):
    return run.step("Import my links", tool("import_sources.py") + run.args())


def run_import_dlc(run):
    return run.step("Import my add-on links", tool("import_dlc.py") + run.args())


def run_import_missing(run):
    return run.step("Hunt for missing downloads", tool("import_missing.py") + run.args())


def run_build_local(run):
    return run.step("Build USB catalog", tool("build_catalog.py", "local", ".") + run.args())


def run_import_split(run):
    return run.step("Import links as entries", tool("import_and_split.py") + run.args())


def run_split(run):
    return run.step("Split my items", tool("split_catalog_to_entries.py") + run.args())


def run_split_dlc(run):
    return run.step("Split my add-ons", tool("split_dlc_to_entries.py") + run.args())


def run_pull_tus(run, everything=False):
    argv = tool("build_catalog.py", "pull-tus", ".") + (["--all"] if everything else []) + run.args()
    p = run.step("Every title update on XboxUnity" if everything else "Title updates", argv)
    if run.stopped:
        return skipped_rest(run, p, "Build catalog and the checklist")
    b = do_build(run, "build")
    do_checklist(run, b)
    return b


def run_pull_titles(run):
    return run.step("Game directory", tool("build_catalog.py", "pull-titles", ".") + run.args())


def run_title_id(run):
    paths = list(run.extra)
    if not paths:
        if not run.interactive:
            print("Give a game folder, a GOD package or a title update:  artemis_builder.py title-id <path> ...")
            return 2
        print()
        print(paint("  Drag a game folder (with default.xex or default.xbe), a GOD package or a title update", "white"))
        print(paint("  onto this window, then press Enter. Several at once are fine.", "white"))
        print(paint("  Enter alone goes back · P then Enter pastes a path from the clipboard", "dim"))
        drain_keys()
        try:
            typed = input(paint("  > ", "lilac", True)).strip()
        except EOFError:
            typed = ""
        if typed.lower() == "p":
            clip = read_clipboard() or ""
            paths = [l.strip().strip('"') for l in clip.splitlines() if l.strip()]
            if not paths:
                print(paint("  The clipboard is empty or holds no text.", "warn"))
                return None
        else:
            paths = [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', typed)]
        if not paths:
            return None
    return run.step("Title ID", tool("build_catalog.py", "title-id") + paths)


def run_publish(run):
    b = do_build(run, "build")
    if run.stopped:
        return skipped_rest(run, b, "the other steps")
    if b != 0:
        do_checklist(run, b)
        return b
    staged, entries = dlc_sources()
    if staged or entries:
        os.makedirs(rp("dlc_staging"), exist_ok=True)
        d = run.step("Build DLC catalog", dlc_argv(run.args("build-dlc")), key="build-dlc")
        if run.stopped:
            return skipped_rest(run, d, "the other steps")
        if d != 0:
            return d
    else:
        run.emit()
        run.note("Build DLC catalog skipped: dlc_staging\\ and entries_dlc\\ hold no add-ons "
                 "(it would have written an empty dlc.json).", "warn")
    n = active_lines(rp("ia_uploads.txt"))
    if n:
        i = run.step("Build Internet Archive catalog", ia_argv(run.args("build-ia")), key="build-ia")
        if run.stopped:
            return skipped_rest(run, i, "the checklist")
        if i != 0:
            return i
    else:
        run.emit()
        run.note("Build Internet Archive catalog skipped: ia_uploads.txt lists no uploads.", "dim")
    do_checklist(run, 0)
    return 0


def run_usb(run):
    b = do_build(run, "build")
    if run.stopped:
        return skipped_rest(run, b, "Build USB catalog")
    if b != 0:
        return b
    return run.step("Build USB catalog", tool("build_catalog.py", "local", ".") + run.args("build-local"),
                    key="build-local")


def run_flow_links(run):
    i = run.step("Import my links", tool("import_sources.py") + run.args("import") + run.extra, key="import")
    if run.stopped:
        return skipped_rest(run, i, "Sync GitHub releases, Build catalog and the checklist")
    if i != 0:
        return i
    s = run.step("Sync GitHub releases", tool("sync_releases.py", "--github") + run.args("sync-github"),
                 run.env("sync-github"), key="sync-github")
    if run.stopped:
        return skipped_rest(run, s, "Build catalog and the checklist")
    b = do_build(run, "build")
    do_checklist(run, b)
    return b


def run_flow_dlc(run):
    os.makedirs(rp("dlc_staging"), exist_ok=True)
    d = run.step("Build DLC catalog", dlc_argv(run.args("build-dlc") + run.extra), key="build-dlc")
    if run.stopped:
        return skipped_rest(run, d, "the checklist")
    if d != 0:
        return d
    do_checklist(run)
    return 0


# ---- checks shown on a task's screen before you run it ----

def pre_build(vals):
    return [] if has_pillow() else [("warn", "Pillow isn't installed: the pictures need it (Setup check installs it).")]


def pre_sync(vals):
    rel = release_files()
    if rel:
        return [("info", "releases\\ has %d file%s to read." % (len(rel), "" if len(rel) == 1 else "s"))]
    return [("warn", "releases\\ is empty: put the exact files people download there first (O opens it).")]


def pre_sync_github(vals):
    t = TASKS["sync-github"]
    tok = [o for o in t.opts if o.kind == "env"][0]
    if vals.get(tok.key) or os.environ.get("GITHUB_TOKEN"):
        return [("info", "Using a GitHub token (sent only to GitHub's API, never written to a file).")]
    return [("info", "No GitHub token: GitHub allows 60 requests an hour without one - plenty for a few repositories.")]


def pre_build_dlc(vals):
    staged, entries = dlc_sources()
    if not staged and not entries:
        return [("warn", "dlc_staging\\ and entries_dlc\\ hold no add-ons: this would write an EMPTY dlc.json "
                         "(the store would show no add-ons). You'll be asked first.")]
    return [("info", "Add-ons to read: %d in dlc_staging\\, %s in entries_dlc\\. Run Build catalog first if you changed "
                     "entries - dlc.json is matched to catalog.json." % (staged, _num(entries)))]


def pre_build_ia(vals):
    msgs = []
    n = active_lines(rp("ia_uploads.txt"))
    if not n:
        msgs.append(("warn", "ia_uploads.txt lists no uploads yet (every line starts with #). Open it and add yours."))
    else:
        msgs.append(("info", "ia_uploads.txt lists %d upload%s." % (n, "" if n == 1 else "s")))
    if os.path.isfile(cookies_path()):
        msgs.append(("info", "archive.org cookies found (for private uploads; sent to archive.org only)."))
    else:
        msgs.append(("info", "No cookies at %s - only private uploads need them." % cookies_path()))
    return msgs


def pre_import_missing(vals):
    msgs = []
    csv = rp("missing_downloads.csv")
    if not os.path.isfile(csv) and not _opt_val(vals, "import-missing", "--missing"):
        msgs.append(("warn", "missing_downloads.csv isn't here - set the report file below."))
    return msgs


def pre_build_local(vals):
    if not os.path.isfile(rp("user_sources.json")):
        return [("info", "user_sources.json isn't here yet - Import my links makes it.")]
    return []


def pre_split(vals):
    if not (os.path.isfile(rp("local_catalog", "Artemis360", "catalog.json")) or _opt_val(vals, "split", "--input")):
        return [("info", "No local_catalog\\Artemis360\\catalog.json yet: it reads catalog.json instead.")]
    return []


def pre_pull_tus(vals):
    n = active_lines(rp("tu_titles.txt"))
    if not n:
        return [("warn", "tu_titles.txt lists no games yet (every line starts with #). Open it and add title IDs.")]
    return [("info", "tu_titles.txt lists %d game%s." % (n, "" if n == 1 else "s"))]


def pre_publish(vals):
    msgs = [("info", "Uses the options set on Build catalog, Build DLC catalog and Build Internet Archive catalog.")]
    staged, entries = dlc_sources()
    if not staged and not entries:
        msgs.append(("info", "No add-ons in dlc_staging\\ or entries_dlc\\: the DLC step will be skipped."))
    if not active_lines(rp("ia_uploads.txt")):
        msgs.append(("info", "ia_uploads.txt lists no uploads: the Internet Archive step will be skipped."))
    return msgs + pre_build(vals)


def pre_usb(vals):
    msgs = [("info", "local_catalog\\Artemis360\\ is built." if local_ready() else
             "local_catalog\\Artemis360\\ isn't built yet.")]
    return msgs + pre_build(vals)


LOCAL = os.path.join("local_catalog", "Artemis360")
TU_DIR = os.path.join("entries", "title_updates")

OUT_HERE = F(None, "Write into this folder's own catalog.json", "--out . : your entries go straight into this folder's "
             "catalog.json and version.txt (public once you push), covers in art\\local\\", tokens=["--out", "."])

TASKS = {}
GROUPS = [
    ("publish", "Build & publish", "catalog.json, dlc.json, the Internet Archive catalog, releases"),
    ("mine", "My links & USB catalog", "your own links, kept on your PC, for a USB drive"),
    ("entries", "Entries files", "turn imported links into entries\\ and entries_dlc\\ files"),
    ("unity", "XboxUnity", "title updates and the game directory (no game downloads)"),
]


def add(t):
    TASKS[t.key] = t
    return t


add(Task("publish-all", "Publish everything", "top", "new",
         "Build catalog → Build DLC catalog → Build Internet Archive catalog → checklist",
         "Runs the three builds in the right order and stops at the first one that fails. The DLC step is skipped when "
         "there are no add-ons to read (so it never empties dlc.json), and the Internet Archive step when "
         "ia_uploads.txt lists no uploads.",
         run=run_publish,
         ok="Done. Upload any new files in dlc_staging to the release \"dlc\", then commit and push this folder.",
         fail="Stopped at the step named above - nothing after it ran. Fix it and run Publish everything again.",
         preflight=pre_publish, aliases=["publish"], folder=""))

add(Task("build", "Build catalog", "publish", "build.bat",
         "entries\\ + raw_art\\ → catalog.json, art\\, shots\\, art_pack.zip, version.txt",
         "Checks every entry, fills in the pictures (yours, community_art, XboxUnity, else a placeholder) and writes "
         "what the store downloads. Nothing is changed if an entry has a problem.",
         opts=[C("--unity-covers", "XboxUnity covers",
                 [("all", "all entries"), ("retail", "retail only"), ("off", "off")], "all",
                 "all: any entry with a title_id · retail: only games, title updates, DLC and the xbox360 / og_xbox "
                 "sections (ports and homebrew get placeholders) · off: ask XboxUnity nothing"),
               F("--refresh-unity", "Ask again about titles with no cover", "ask XboxUnity again for titles it had no "
                 "cover for (otherwise remembered for 30 days)"),
               F("--no-placeholders", "No placeholder covers", "no Night Hunt placeholder for entries without a cover"),
               F("--keep-going", "Leave out broken entries", "leave out entries with problems instead of stopping"),
               F("--check-links", "Check every download link", "ask each server for its file's size: fills a missing "
                 "size_bytes and reports broken links (slow)"),
               F("--compute-sha256", "…and hash files with no SHA-256", "with the link check: download and hash files "
                 "that have no sha256 yet (very slow)"),
               C("--read-headers", "Disc headers", [("copies", "games with copies"), ("all", "every game"),
                                                    ("off", "off")], "copies",
                 "read each download's disc media ID (two small requests per zip): games with more than one copy, "
                 "every game, or none"),
               C("--read-xex", "Regions from default.xex", [("copies", "games with copies"), ("off", "off")], "copies",
                 "2.16: read the region (USA / Europe / Japan / Region Free) from default.xex inside each copy's GOD "
                 "package - games with more than one copy, a few small requests per zip, remembered for good · off: skip"),
               F("--refresh-headers", "Read every disc header and region again", "normally each disc header and "
                 "default.xex region is read once and remembered"),
               F("--refresh-genres", "Ask Wikipedia for genres again now", "otherwise once a month"),
               F("--no-wikipedia", "No Wikipedia genres", "title rules and genres.txt only"),
               F("--pack-title-covers", "Title-update covers in art_pack.zip", "by default the store fetches each one "
                 "the first time it's shown"),
               F("--no-pack-recompress", "Don't shrink the pack's covers", "the 2.13 way: covers that don't fit under "
                 "95 MiB load one by one")],
         run=run_build,
         ok="Done. Commit and push this folder; consoles pick it up at their next start.",
         fail="Nothing was changed - fix the entries named above and run Build catalog again.",
         next=["build-dlc", "build-ia", "build-local"], preflight=pre_build, folder="entries"))

add(Task("sync", "Sync releases folder", "publish", "sync_releases.bat",
         "releases\\ → size_bytes + sha256 in entries\\, then Build catalog and the checklist",
         "Reads every .zip / .7z / .rar (and .json port manifest) in releases\\, finds its entry and writes its exact "
         "size and SHA-256 (changed entries are backed up to .sync_backup\\ first). Then builds and shows which entries "
         "are ready.",
         opts=[DRY, VERBOSE], run=run_sync, preflight=pre_sync, next=["sync-github"], folder="releases"))

add(Task("sync-github", "Sync GitHub releases", "publish", "sync_github.bat",
         "your latest GitHub releases → archive_url, sizes, hashes; then Build catalog and the checklist",
         "Does what Sync releases folder does, and also reads the latest release of each public VEXN0IR repository: "
         "each matched entry gets the asset's download link, its size, and its SHA-256 when GitHub has it.",
         opts=[E("GITHUB_TOKEN", "GitHub token", "only needed for more than 60 requests an hour. Kept for this "
                 "session only, sent only to GitHub's API, never written to a file."),
               X("--repos", "Only these repositories", "comma-separated repository names"),
               F("--include-forks", "Forks too", "also read your forks' releases"),
               F("--no-local", "Skip releases\\ (GitHub only)", "don't read the releases folder"),
               DRY, VERBOSE],
         run=lambda r: run_sync(r, github=True), preflight=pre_sync_github, folder="releases"))

add(Task("build-dlc", "Build DLC catalog", "publish", "build_dlc.bat",
         "dlc_staging\\ + entries_dlc\\ → dlc.json (and dlc_sha256 in version.txt)",
         "Lists the add-ons of games that are in catalog.json, matched by title ID. Only your own ports, patches and "
         "homebrew packed as add-ons.",
         opts=[DRY,
               F("--keep-unmatched", "Keep add-ons for games not in catalog.json", "normally they're left out"),
               F("--include-tu", "Also list title updates", "title updates (000B0000) packed for Content"),
               X("--allow-type", "Also list these content types", "00030000 themes, 00020000 gamer pictures, 00009000 "
                 "avatar items (several: separate with spaces)", repeat=True),
               F("--refresh-cache", "Look at every remote archive again", "the inspection cache is rewritten"),
               F("--no-sha256", "Don't hash local files", ""),
               F("--compute-sha256", "Hash URL-only items", "download URL-only items once to hash them"),
               VERBOSE],
         run=run_build_dlc,
         ok="Done. Upload the files in dlc_staging to the release \"dlc\", then commit and push dlc.json and version.txt.",
         fail="dlc.json was not written - fix what is named above and run Build DLC catalog again.",
         preflight=pre_build_dlc, folder="dlc_staging"))

add(Task("build-ia", "Build Internet Archive catalog", "publish", "build_ia.bat",
         "ia_uploads.txt → ia\\catalog.json + ia\\manifests\\ (and ia_sha256 in version.txt)",
         "Up to 8 of your uploads; every top-level folder of an upload becomes one app in the store. Run it after "
         "Build catalog. Private uploads use %USERPROFILE%\\Artemis360\\cookies.txt when it's there.",
         opts=[F("--refresh", "Ask the Archive again", "instead of using the metadata cache"),
               F("--keep-going", "Skip an upload that can't be read", "instead of stopping"),
               F("--include-derivatives", "Keep files the Archive derived", ""),
               X("--id-prefix", "App id prefix", "put this in front of every app id (for example ia-)")],
         run=run_build_ia,
         ok="Done. Commit and push this folder; consoles pick it up at their next start.",
         fail="Nothing was changed - fix what's named above and run it again.",
         preflight=pre_build_ia, actions=[("Open ia_uploads.txt", "ia_uploads.txt")], folder="ia"))

add(Task("checklist", "Readiness checklist", "publish", "new",
         "which entries have a download link, a real SHA-256 and a cover",
         "Only reports (from the last sync): CHECK = the link points to another file than the one hashed, zeros = "
         "placeholder hash, STALE = the GitHub file changed and GitHub gave no hash.",
         run=run_checklist, folder="entries"))

add(Task("import", "Import my links", "mine", "import_sources.bat",
         "paste up to 12 of your own links → user_sources.json (stays on your PC)",
         "A file, a server's folder page, or an item's /details/ or /metadata/ link. Run it again any time: it lists the "
         "links you've added, and typing  again  checks them for new files.",
         opts=[DRY,
               F("--recheck", "Check the old ones again too", "sizes and logins of the files already in "
                 "user_sources.json; keeps their ids and your edits"),
               C("--section", "Section", [(None, "ask me"), ("360", "Xbox 360"), ("original_xbox", "Original Xbox"),
                                          ("homebrew", "Homebrew"), ("ports", "Ports"), ("patches", "Patches")], None,
                 "the section for the new entries (asked if left on 'ask me')"),
               X("--title-id", "Base game's title ID", "for ports and patches"),
               F("--quick", "Quick", "trust item metadata sizes (no request per file)"),
               F("--subfolders", "Read subfolders too", "a folder page's subfolders (one level) without asking"),
               F("--yes", "Take every default", "don't ask anything"),
               F("--hash", "Hash ports and patches", "download and SHA-256 the ones with no hash (optional)"),
               LINKS,
               X("--keyword", "Keep names with these words", "for folders and items with many files; -word leaves out"),
               X("--ext", "Keep these file types", "for folders and items with many files: zip 7z rar package")],
         run=run_import, ok="Next: Build catalog if your catalog changed, then Build USB catalog.",
         fail="Nothing was written.", next=["build-local", "build"], folder=""))

add(Task("import-dlc", "Import my add-on (DLC) links", "mine", "import_dlc.bat",
         "paste up to 12 add-on links → user_dlc_sources.json (stays on your PC)",
         "A .zip / .7z / .rar, a raw add-on package, a folder page or an item link. The title ID comes from the file "
         "name, a folder in the link or the item's title; you're asked only for files that have none.",
         opts=[F("--to-entries-dlc", "Write entries_dlc\\ files instead", "one file per add-on, for Build DLC catalog "
                 "(the public dlc.json)"),
               DRY,
               F("--recheck", "Check the old ones again too", "and update their entries"),
               X("--title-id", "Title ID for files without one", "asked if left out"),
               X("--allow-type", "Also take these types", "00030000 themes, 00020000 gamer pictures, 00009000 avatar "
                 "items (several: separate with spaces)", repeat=True),
               F("--quick", "Quick", "trust item metadata sizes (no request per archive)"),
               F("--subfolders", "Read subfolders too", "one level, without asking"),
               F("--yes", "Take every default", "don't ask anything"),
               LINKS,
               X("--keyword", "Keep names with these words", "-word leaves out"),
               X("--ext", "Keep these file types", "zip 7z rar package")],
         run=run_import_dlc,
         ok=lambda v: ("Next: Build DLC catalog reads entries_dlc\\ into dlc.json."
                       if _flag(v, "import-dlc", "--to-entries-dlc")
                       else "Next: Build USB catalog puts your add-ons in local_catalog\\Artemis360\\dlc.json."),
         fail="Nothing was written.",
         next=lambda v, rc: ["build-dlc"] if _flag(v, "import-dlc", "--to-entries-dlc") else ["build-local"],
         folder=lambda v: "entries_dlc" if _flag(v, "import-dlc", "--to-entries-dlc") else ""))

add(Task("import-missing", "Hunt for missing downloads", "mine", "import_missing.bat",
         "missing_downloads.csv + up to 20 of your links → user_sources.json",
         "Looks through your storage links for the titles your missing-downloads report lists and adds only those. "
         "Type  again  at the paste prompt to hunt through the links your entries came from.",
         opts=[DRY,
               F("--include-aliases", "Also hunt shared-ID rows", "rows marked \"Under shared indie ID 584E07D2\" or "
                 "\"Under another title ID\""),
               F("--probe-unknown", "Look inside files with no title ID", "read a .zip's file list / a package's header "
                 "(a few small requests each)"),
               F("--still-missing", "Save what's still missing", "the title IDs still missing go to still_missing.txt"),
               F("--latest-only", "Newest version only", "of a title's files in one link (per disc)"),
               F("--verify", "Check size and login of matches", "one request each, even when the listing gives a size"),
               F("--subfolders", "Read subfolders too", "a folder page's real subfolders, one level"),
               F("--yes", "Write without asking", ""),
               LINKS,
               X("--missing", "Report file", "a CSV (Title ID, Title, Type, Status) or a TXT list of title IDs "
                 "(default missing_downloads.csv)", path=True)],
         run=run_import_missing,
         ok="Next: Build USB catalog puts the new entries in local_catalog\\Artemis360\\catalog.json.",
         fail="Nothing was added to user_sources.json.", next=["build-local"], preflight=pre_import_missing, folder=""))

add(Task("build-local", "Build USB catalog", "mine", "build_local.bat",
         "catalog.json + your links → local_catalog\\Artemis360\\ for a USB drive",
         "This catalog + dlc.json + ia\\ + your own entries and add-ons, with covers. Run Build catalog first. The "
         "folder's own catalog.json and dlc.json aren't touched (unless you pick --out . below).",
         opts=[OUT_HERE,
               F("--only-mine", "Just my entries", "without the published catalog"),
               F("--keep-going", "Leave out broken entries", "instead of stopping"),
               F("--no-covers", "No cover pictures", "for your entries"),
               F("--no-unity", "Don't ask XboxUnity for covers", "only your catalog's and raw_art\\titles"),
               F("--tu-titles", "Add my games to tu_titles.txt", "so Title updates gets their official updates"),
               F("--refresh-unity", "Ask again about titles with no cover", ""),
               F("--no-dlc", "Leave my add-ons out", "user_dlc_sources.json isn't merged into dlc.json")],
         run=run_build_local,
         ok=lambda v: ("Done. Your entries are in this folder's own catalog.json and version.txt - commit and push."
                       if v.get(OUT_HERE.key) else
                       "Done. Copy local_catalog\\Artemis360 to the root of your USB drive, then on the console: "
                       "Settings > Store catalog > the USB copy."),
         fail="Nothing was written - fix the entries named above in user_sources.json and run Build USB catalog again.",
         next=lambda v, rc: (["pull-tus"] if _flag(v, "build-local", "--tu-titles") else []),
         preflight=pre_build_local, folder=lambda v: "" if v.get(OUT_HERE.key) else LOCAL))

add(Task("usb", "Fresh USB catalog", "mine", "new",
         "Build catalog → Build USB catalog",
         "Rebuilds catalog.json from entries\\, then makes local_catalog\\Artemis360\\ for your USB drive. Uses the "
         "options set on those two screens.",
         run=run_usb,
         ok="Done. Copy local_catalog\\Artemis360 to the root of your USB drive, then on the console: "
            "Settings > Store catalog > the USB copy.",
         fail="Stopped at the step named above. Fix it and run Fresh USB catalog again.",
         preflight=pre_usb, folder=LOCAL))

add(Task("import-split", "Import links as entries files", "entries", "import_and_split.bat",
         "paste 1-12 links → entries\\<id>.json + local_catalog\\Artemis360\\imported_catalog.json",
         "archive.org item links, folder pages or direct .zip / .7z / .rar links; you pick a section for each. Files "
         "already in entries\\ are left alone. Remember: entries\\ goes into the public catalog when you push.",
         opts=[DRY,
               C("--group", "Section for every link", [(None, "ask me"), ("games", "games"), ("arcade", "arcade"),
                                                       ("indie", "indie"), ("demos", "demos"), ("og", "Original Xbox")],
                 None, "asked for each link when left on 'ask me'"),
               F("--latest-only", "Newest version only", "the highest version per title ID (per disc and region tag)"),
               F("--dedupe-sha1", "Skip duplicate files", "files whose SHA-1 is already in this run or in entries"),
               F("--force", "Refresh files of the same links", "id, added date, likes, downloads and hand-added fields "
                 "are kept"),
               F("--yes", "No questions", "sections guessed, no confirmation"),
               F("--no-probe", "Don't ask servers for sizes", "for files a listing gave no size for"),
               LINKS,
               X("--output-dir", "Write the entries somewhere else", "default entries\\ - a folder outside it keeps "
                 "these imports out of the public catalog", path=True)],
         run=run_import_split, ok="Next: Build catalog.", next=["build"],
         folder=lambda v: _opt_val(v, "import-split", "--output-dir") or "entries"))

add(Task("split", "Split my items into entries\\", "entries", "split_entries.bat",
         "the \"my-\" items of local_catalog\\Artemis360\\catalog.json → entries\\<id>.json",
         "Titles are cleaned (title ID and version move to their own fields). Files already in entries\\ are left "
         "alone. Remember: entries\\ goes into the public catalog when you push.",
         opts=[DRY,
               F("--latest-only", "Newest version only", "per title ID keep only the highest version"),
               F("--force", "Overwrite files that exist", "entries\\<id>.json files that are already there"),
               F("--all", "Every item", "not only ids starting with \"my-\""),
               F("--keep-extra", "Keep extra fields", "fields the entries don't normally use"),
               X("--input", "Read another catalog file", "default local_catalog\\Artemis360\\catalog.json, else "
                 "catalog.json", path=True)],
         run=run_split, ok="Next: Build catalog.", next=["build"], preflight=pre_split, folder="entries"))

add(Task("split-dlc", "Split my add-ons into entries_dlc\\", "entries", "split_dlc_entries.bat",
         "user_dlc_sources.json → entries_dlc\\<title ID>\\<id>.json",
         "One file per add-on, for Build DLC catalog. Files already in entries_dlc\\ are left alone.",
         opts=[DRY,
               F("--only-my", "Only \"my-\" add-ons", ""),
               F("--force", "Overwrite files that exist", "entries_dlc files that are already there"),
               F("--include-published", "Include ones already published", "add-ons whose link is already in the "
                 "folder's own dlc.json"),
               X("--input", "Read another add-on list", "default user_dlc_sources.json, else "
                 "local_catalog\\Artemis360\\dlc.json", path=True)],
         run=run_split_dlc, ok="Next: Build DLC catalog.", next=["build-dlc"], folder="entries_dlc"))

VERIFY = C("--verify-tus", "Check XboxUnity's hashes", [("first", "first one only"), ("all", "every update"),
                                                       ("off", "off")], "first",
           "first: download one update once to check XboxUnity's hash is the file's SHA-1 · all: download every update "
           "and record its SHA-1 and SHA-256 · off: take XboxUnity's hash as it is")

add(Task("pull-tus", "Title updates for tu_titles.txt", "unity", "pull_tus.bat",
         "tu_titles.txt → entries\\title_updates\\tu_*.json, then Build catalog and the checklist",
         "Official title updates from XboxUnity for the games you list, one entry per disc version (the newest update "
         "each). Your own entries are never touched.",
         opts=[F("--all-versions", "Every title update", "not only the newest for each disc version"),
               VERIFY,
               F("--no-covers", "No game covers", "don't fetch the games' covers"),
               F("--refresh-unity", "Ask again about every game", "games that had no cover, and every update list")],
         run=lambda r: run_pull_tus(r), preflight=pre_pull_tus,
         actions=[("Open tu_titles.txt", "tu_titles.txt")], folder=TU_DIR))

add(Task("pull-all-tus", "Every title update on XboxUnity", "unity", "pull_all_tus.bat",
         "every Xbox 360 game's title updates, with covers, then Build catalog and the checklist",
         "The first run takes roughly 15-25 minutes (thousands of small requests, paced gently); later runs take "
         "seconds. Ctrl+C is safe: it keeps what it checked - run it again to carry on. No game downloads are added.",
         opts=[F("--include-xbla", "Xbox Live Arcade games too", ""),
               F("--all-versions", "Every title update", "not only the newest for each disc version"),
               VERIFY,
               F("--no-covers", "No game covers", ""),
               F("--refresh-unity", "Ask again about every game", "")],
         run=lambda r: run_pull_tus(r, everything=True), folder=TU_DIR))

add(Task("pull-titles", "Game directory (games_index.json)", "unity", "pull_titles.bat",
         "XboxUnity's Xbox 360 / XBLA game list → games_index.json + covers in raw_art\\titles",
         "Title ID, name and cover for every game - never a download link. The first run fetches thousands of covers "
         "(Ctrl+C and running it again carries on).",
         opts=[F("--no-xbla", "Xbox 360 games only", "no Xbox Live Arcade"),
               C("--covers", "Covers", [("missing", "fetch missing ones"), ("off", "off")], "missing",
                 "missing: fetch the covers raw_art\\titles doesn't have yet · off: none"),
               F("--refresh-unity", "Ask again about games with no cover", "")],
         run=run_pull_titles, ok="Next: Build catalog, then push.",
         fail="Stopped - see above. Covers fetched so far are kept; run Game directory again to carry on.",
         next=["build"], folder=os.path.join("raw_art", "titles")))

add(Task("title-id", "Title ID lookup", "top", "title_id.bat",
         "a game folder, GOD package or title update → its title ID",
         "The \"title_id\" / \"needs_title_id\" for an entry, and what Build catalog asks XboxUnity for its cover. "
         "Original Xbox games give the XBE's title ID (for example 5454000E). You can also drag things onto "
         "\"Artemis360 Builder.bat\".",
         run=run_title_id))

add(Task("flow-links", "New game/app links", "flow", "new",
         "Import my links → Sync GitHub releases → Build catalog → checklist",
         "Adds the links you paste to user_sources.json (stays on this PC), reads your latest GitHub releases, builds "
         "the catalog once and shows the checklist. Build USB catalog then puts the pasted links on your USB drive.",
         run=run_flow_links,
         ok="Done. Commit and push this folder for the public catalog; Build USB catalog puts your new links on the "
            "USB drive.",
         fail="Stopped at the step named above - nothing after it ran.",
         next=["build-local"], folder=""))

add(Task("flow-dlc", "New DLC packages", "flow", "new",
         "Build DLC catalog → Readiness checklist",
         "Writes dlc.json from dlc_staging\\ and entries_dlc\\, then shows the checklist.",
         run=run_flow_dlc,
         ok="Done. Upload the files in dlc_staging to the release \"dlc\", then commit and push dlc.json and version.txt.",
         fail="dlc.json was not written - fix what is named above and run it again.",
         preflight=pre_build_dlc, folder="dlc_staging"))

WORKFLOWS = [
    ("flow-links", "Added new game/app links", "import → sync → build",
     "Adds the links you paste to user_sources.json (stays on this PC), syncs your GitHub releases, builds the catalog "
     "once and shows the checklist."),
    ("sync", "Dropped new files into releases\\", "sync → build → checklist",
     "Writes each file's exact size and SHA-256 into its entry, builds the catalog and shows which entries are ready."),
    ("flow-dlc", "Added DLC packages to dlc_staging\\", "DLC → checklist",
     "Writes dlc.json from dlc_staging\\ and entries_dlc\\, then shows the checklist. Upload the packages to the "
     "release \"dlc\" after."),
    ("usb", "Updating USB / local catalog only", "build → USB catalog",
     "Rebuilds catalog.json, then makes local_catalog\\Artemis360\\ - copy that folder to the root of your USB drive."),
]

DLC_GUARDED = ("build-dlc", "flow-dlc")


def find_task(name):
    n = name.lower().strip()
    if n.endswith(".bat"):
        n = n[:-4]
    n = n.replace("_", "-")
    if n in TASKS:
        return TASKS[n]
    for t in TASKS.values():
        stem = t.was[:-4].replace("_", "-") if t.was.endswith(".bat") else None
        if n == stem or n in t.aliases:
            return t
    return {"sync-releases": TASKS["sync"], "import-sources": TASKS["import"], "split-entries": TASKS["split"],
            "split-dlc-entries": TASKS["split-dlc"], "import-and-split": TASKS["import-split"],
            "title-ids": TASKS["title-id"]}.get(n)


def menu_path(t):
    if t.group == "flow":
        return "Quick workflows › " + t.title
    g = dict((k, title) for k, title, _ in GROUPS).get(t.group)
    return (g + " › " if g else "") + t.title


SESSION = {}


# --------------------------------------------------------------------------------------------
#  Saved options (.builder_prefs.json - never the GitHub token)
# --------------------------------------------------------------------------------------------

def load_prefs():
    try:
        with open(rp(PREFS_FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return 0
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, dict):
        return 0
    n = 0
    for key, saved in tasks.items():
        t = TASKS.get(key)
        if not t or not isinstance(saved, dict):
            continue
        vals = SESSION.get(key) or t.defaults()
        for o in t.opts:
            if o.kind == "env" or o.pref not in saved:
                continue
            v = saved[o.pref]
            if o.kind == "flag" and isinstance(v, bool):
                vals[o.key] = v
            elif o.kind == "choice" and v in [c[0] for c in o.choices]:
                vals[o.key] = v
            elif o.kind == "text" and isinstance(v, str) and not is_pasted_links(v):
                vals[o.key] = v
        if isinstance(saved.get("__extra"), str):
            vals["__extra"] = saved["__extra"]
        SESSION[key] = vals
        n += 1
    return n


def saved_prefs():
    data = {}
    for key, vals in SESSION.items():
        t = TASKS.get(key)
        if not t:
            continue
        d = {}
        for o in t.opts:
            if o.kind == "env":                  # the GitHub token is never written anywhere
                continue
            v = vals.get(o.key, o.initial())
            if v == o.initial() or (o.kind == "text" and is_pasted_links(v)):
                continue
            d[o.pref] = v
        if vals.get("__extra"):
            d["__extra"] = vals["__extra"]
        if d:
            data[key] = d
    return data


def save_prefs():
    data = saved_prefs()
    path = rp(PREFS_FILE)
    try:
        if not data:
            if os.path.exists(path):
                os.remove(path)
            return True
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"about": "Artemis 360 Builder's remembered options (created by %s). Stays on this PC; "
                                "never holds the GitHub token." % CREATOR,
                       "version": 1, "tasks": data}, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
        ensure_gitignore()
        return True
    except OSError:
        return False


def ensure_gitignore():
    """Keeps .builder_prefs.json out of commits when the folder has a .gitignore."""
    gi = rp(".gitignore")
    if not os.path.isfile(gi):
        return
    try:
        with open(gi, "rb") as f:
            data = f.read()
        lines = [l.strip() for l in data.decode("utf-8", "replace").splitlines()]
        if PREFS_FILE in lines or "/" + PREFS_FILE in lines:
            return
        nl = b"\r\n" if b"\r\n" in data else b"\n"
        add_ = b"" if (not data or data.endswith((b"\n", b"\r"))) else nl
        add_ += nl + b"# Artemis 360 Builder's remembered options (they stay on this PC)" + nl + PREFS_FILE.encode() + nl
        with open(gi, "ab") as f:
            f.write(add_)
    except OSError:
        pass


def reset_task(task):
    """Back to defaults - the session's GitHub token stays."""
    vals = SESSION.get(task.key) or task.defaults()
    fresh = task.defaults()
    for o in task.opts:
        if o.kind == "env":
            fresh[o.key] = vals.get(o.key, "")
    SESSION[task.key] = fresh


# --------------------------------------------------------------------------------------------
#  Screens
# --------------------------------------------------------------------------------------------

class GoTo(Exception):
    def __init__(self, where):
        Exception.__init__(self, where)
        self.where = where


class Quit(Exception):
    pass


TASK_TOOLS = {
    "build": ["build_catalog.py"], "build-local": ["build_catalog.py"], "pull-tus": ["build_catalog.py"],
    "pull-all-tus": ["build_catalog.py"], "pull-titles": ["build_catalog.py"], "title-id": ["build_catalog.py"],
    "usb": ["build_catalog.py"], "sync": ["sync_releases.py", "build_catalog.py"],
    "sync-github": ["sync_releases.py", "build_catalog.py"], "checklist": ["sync_releases.py"],
    "build-dlc": ["build_dlc_catalog.py"], "build-ia": ["build_ia_catalog.py"], "import": ["import_sources.py"],
    "import-dlc": ["import_dlc.py", "import_sources.py"], "import-missing": ["import_missing.py", "import_sources.py"],
    "import-split": ["import_and_split.py", "build_catalog.py"],
    "split": ["split_catalog_to_entries.py"],
    "split-dlc": ["split_dlc_to_entries.py"],
    "publish-all": ["build_catalog.py", "build_dlc_catalog.py", "build_ia_catalog.py", "sync_releases.py"],
    "flow-links": ["import_sources.py", "sync_releases.py", "build_catalog.py"],
    "flow-dlc": ["build_dlc_catalog.py", "sync_releases.py"],
}


def task_missing(task):
    """Tools this task needs that this builder file doesn't carry (only after a damaged copy)."""
    b = bundle()
    return [s for s in TASK_TOOLS.get(task.key, []) if s not in b]


def task_intro(task, vals, width, flash=()):
    title = [("  " + task.title, "white", True)]
    b = badge(task.key)
    if b:
        title.append(("  " + b[0], b[1]))
    lines = [title]
    if task.was.endswith(".bat"):
        was = "Replaces " + task.was
    else:
        was = "One click: several tools in order" if task.key in ("publish-all", "usb") or task.group == "flow" \
            else "New"
    lines.append([("  " + was, "lilac"), ("  ·  " + task.blurb, "dim")])
    for l in _wrap(task.about, width - 4):
        lines.append([("  " + l, "white")])
    checks = list(task.preflight(vals))
    gone = task_missing(task)
    if gone:
        checks.insert(0, ("warn", "Can't run: this builder file lacks its built-in %s - get a fresh "
                                  "artemis_builder.py." % ", ".join(gone)))
    for level, text in checks:
        colour = "warn" if level == "warn" else "dim"
        mark = "! " if level == "warn" else "· "
        for n, l in enumerate(_wrap(text, width - 6)):
            lines.append([("  " + (mark if n == 0 else "  ") + l, colour)])
    for colour, text in flash:
        for n, l in enumerate(_wrap(text, width - 6)):
            lines.append([("  " + ("» " if n == 0 else "  ") + l, colour)])
    lines.append("")
    return lines


def task_footer(hot):
    keys = "↑↓ move  Enter select  ←→ change  1-9 jump"
    if "o" in hot:
        keys += "  O folder"
    if "p" in hot:
        keys += "  P paste links"
    return keys + "  Esc back"


def task_screen(task):
    """A task's own screen: what it does, Run, its options, O for its folder, P to paste links."""
    index = None
    flash = []

    def build():
        vals = SESSION.setdefault(task.key, task.defaults())
        width = term_size()[0] - 1
        items = [Item("Run", "run", help=preview_cmd(task, vals))]
        if task.opts:
            items += [Gap(), Head("Options")]
            for o in task.opts:
                v = vals.get(o.key, o.initial())
                if o.kind == "flag":
                    items.append(Item("%s %s" % (o.shown(v), o.label), o.key, help=o.help,
                                      colour="white" if v else "dim"))
                else:
                    items.append(Item(o.label, o.key, right=o.shown(v), help=o.help, cycle=(o.kind == "choice"),
                                      colour="white" if (v and v != o.default) else "dim"))
        if task.key != "title-id":
            ex = vals.get("__extra", "")
            items.append(Item("More options (typed)", "__extra", right=ex if ex else "",
                              help="any other option of the script, typed as on a command line (e.g. --timeout 40)",
                              colour="white" if ex else "dim"))
        items.append(Gap())
        hot = {}
        folder = task.folder_for(vals)
        if folder is not None:
            items.append(Item("[O] Open " + folder_label(folder), "folder",
                              help="opens it in Explorer - the checks above refresh by themselves when you come back"))
            hot["o"] = "folder"
        if LINKS in task.opts:
            v = vals.get(LINKS.key, "")
            items.append(Item("[P] Paste links from the clipboard", "paste",
                              right=("%d pasted" % count_links(v)) if is_pasted_links(v) else "",
                              help="copy your links anywhere (browser, Notepad), press P: they're read from a links "
                                   "file instead of being pasted into the window one by one"))
            hot["p"] = "paste"
        for label, rel in task.actions:
            items.append(Item(label, ("open", rel), help="opens " + rel))
        if task.changed(vals):
            items.append(Item("Reset options to defaults", "reset",
                              help="every switch above back to how the .bat ran it (the GitHub token stays)"))
        items.append(Item("Back", "back"))
        return items, task_intro(task, vals, width, flash), hot

    while True:
        items, intro, hot = build()
        act, val = menu(items, intro=intro, index=index, hotkeys=hot, footer=task_footer(hot),
                        refresh=lambda: build()[:2])
        flash[:] = []
        index = _CUR[0]
        if act is None or val == "back":
            return
        vals = SESSION.setdefault(task.key, task.defaults())
        if val == "run":
            if task.key in DLC_GUARDED and not guard_empty_dlc():
                continue
            try:
                after_run(task, execute(task, interactive=True))
            finally:
                if is_pasted_links(vals.get(LINKS.key, "")):
                    vals[LINKS.key] = ""             # pasted links are used once
            return
        if val == "folder":
            rel = task.folder_for(vals)
            ok, path = open_folder(rel)
            flash.append(("lilac", "Opened %s in Explorer - the checks above refresh by themselves." % path) if ok
                         else ("warn", "Couldn't open %s." % path))
            continue
        if val == "paste":
            clip = read_clipboard()
            path, n = write_links_file(task.key, clip) if clip else (None, 0)
            if path:
                vals[LINKS.key] = path
                flash.append(("ok", "Pasted %d link%s - Run reads them instead of asking." % (n, "" if n == 1 else "s")))
            else:
                flash.append(("warn", "The clipboard is empty or holds no text - copy your links first."))
            continue
        if isinstance(val, tuple) and val[0] == "open":
            if not open_path(val[1]):
                flash.append(("warn", "Couldn't open %s." % rp(val[1])))
            continue
        if val == "reset":
            reset_task(task)
            save_prefs()
            flash.append(("lilac", "Options are back to their defaults."))
            continue
        if val == "__extra":
            vals["__extra"] = ask_text("More options (typed)", "Any other option of the script, written as on a "
                                       "command line. They're added after the switches above.", vals.get("__extra", ""))
            save_prefs()
            continue
        opt = next(o for o in task.opts if o.key == val)
        cur = vals.get(opt.key, opt.initial())
        if opt.kind == "flag":
            vals[opt.key] = not cur
        elif opt.kind == "choice":
            keys = [c[0] for c in opt.choices]
            i = keys.index(cur) if cur in keys else 0
            vals[opt.key] = keys[(i - 1) % len(keys)] if act == "left" else keys[(i + 1) % len(keys)]
        elif opt.kind == "env":
            vals[opt.key] = ask_secret(opt.label, opt.help, cur)
        else:
            vals[opt.key] = ask_text(opt.label, opt.help, cur, path=opt.path,
                                     links_key=task.key if opt is LINKS else None)
        save_prefs()


def preview_cmd(task, vals):
    a = task.opt_args(vals)
    scripts = {
        "build": "build_catalog live .", "sync": "sync_releases", "sync-github": "sync_releases --github",
        "checklist": "sync_releases --checklist",
        "import": "import_sources", "import-dlc": "import_dlc", "import-missing": "import_missing",
        "build-local": "build_catalog local .", "import-split": "import_and_split",
        "split": "split_catalog_to_entries", "split-dlc": "split_dlc_to_entries",
        "pull-tus": "build_catalog pull-tus .", "pull-all-tus": "build_catalog pull-tus . --all",
        "pull-titles": "build_catalog pull-titles .", "title-id": "build_catalog title-id <what you drag in>",
    }
    if task.key == "build-dlc":
        return show_cmd(dlc_argv(a))
    if task.key == "build-ia":
        return show_cmd(ia_argv(a))
    if task.key in scripts:
        s = scripts[task.key] + ("" if not a else " " + show_cmd(a))
        if task.key in ("sync", "sync-github", "pull-tus", "pull-all-tus"):
            s += "  →  Build catalog  →  checklist"
        return s
    return task.blurb


def guard_empty_dlc():
    staged, entries = dlc_sources()
    vals = SESSION.get("build-dlc") or TASKS["build-dlc"].defaults()
    if staged or entries or _flag(vals, "build-dlc", "--dry-run"):
        return True
    clear_screen()
    print(paint("  dlc_staging\\ has no add-on packages and entries_dlc\\ has no files.", "warn", True))
    print(paint("  Building now writes an EMPTY dlc.json: after you push, the store shows no add-ons at all.", "white"))
    return ask_yes_no("Write an empty dlc.json anyway?", default=False)


def execute(task, interactive, extra=None):
    """Runs a task: returns (rc, seconds, run) - rc None when nothing ran."""
    vals = SESSION.get(task.key) or task.defaults()
    if interactive:
        clear_screen()
        print(compact_header(term_size()[0] - 1))
    run = Run(task, vals, extra, interactive)
    _ctrl_c_seen[0] = 0
    t0 = time.time()
    rc = task._run(run)
    return rc, time.time() - t0, run


def result_lines(task, rc, secs, run):
    vals = SESSION.get(task.key) or task.defaults()
    if rc is None:
        return []
    lines = ["", rule(task.title)]
    if rc == 0 and not run.stopped:
        lines.append(paint("  √ Done", "ok", True) + paint("  ·  " + fmt_time(secs), "dim"))
        msg = task.message("ok", vals)
    elif run.stopped or rc in CTRL_C_CODES:
        lines.append(paint("  × Stopped with Ctrl+C", "warn", True) + paint("  ·  " + fmt_time(secs), "dim"))
        msg = "What was checked so far is kept. Run it again to carry on."
    else:
        lines.append(paint("  × Stopped", "bad", True) + paint("  ·  exit code %s  ·  %s" % (rc, fmt_time(secs)), "dim"))
        msg = task.message("fail", vals)
    if msg:
        for l in _wrap(msg, term_size()[0] - 6):
            lines.append(paint("    " + l, "white"))
    return lines


def after_run(task, result):
    """The screen under a finished run: the suggested next tool first, L for the log, O for the folder."""
    rc, secs, run = result
    if rc is None:          # nothing ran (e.g. nothing dragged in)
        return
    for l in result_lines(task, rc, secs, run):
        run.emit(l)
    drain_keys()
    vals = SESSION.get(task.key) or task.defaults()
    items = []
    sugg, bat = run.suggestion()
    if sugg:
        items.append(Item("Next: " + TASKS[sugg].title, ("task", sugg), hint="the output suggested " + bat,
                          badge=badge(sugg), help="opens its screen, ready to run"))
    if task.key == "title-id":
        items.append(Item("Look up another one", ("again", task.key)))
    items.append(Item("Back to the menu", "menu"))
    if rc == 0 and not run.stopped:
        for k in task.next_steps(vals, rc):
            if k != sugg:
                items.append(Item("Next: " + TASKS[k].title, ("task", k), hint=TASKS[k].blurb, badge=badge(k)))
    hot = {"l": "log"}
    folder = task.folder_for(vals)
    if folder is not None:
        items.append(Item("[O] Open " + folder_label(folder), "folder"))
        hot["o"] = "folder"
    items.append(Item("[L] Open full log in Notepad", "log",
                      help="everything this run printed, saved as a .txt in your temp folder"))
    items.append(Item("Exit", "exit"))
    index, flash, replace = 0, None, 0
    footer = "↑↓ move   Enter select   L log" + ("   O folder" if "o" in hot else "") + "   Esc back to the menu"
    while True:
        intro = [""] + ([[("  » " + flash[1], flash[0])]] if flash else [])
        act, val = menu(items, intro=intro, inline=True, index=index, hotkeys=hot, footer=footer, replace=replace)
        replace = _INLINE[0]
        index = _CUR[0] if act == "hotkey" else next((i for i, it in enumerate(items) if it.value == val), index)
        if val == "log":
            try:
                path = save_log(run, task, rc, secs)
                flash = ("lilac", "Log: %s" % path) if open_file(path) else \
                    ("warn", "Log saved to %s (couldn't open it)" % path)
            except OSError as ex:
                flash = ("warn", "Couldn't write the log: %s" % ex)
            continue
        if val == "folder":
            ok, path = open_folder(folder)
            flash = ("lilac", "Opened %s" % path) if ok else ("warn", "Couldn't open %s" % path)
            continue
        break
    if val == "exit":
        raise Quit()
    if isinstance(val, tuple) and val[0] == "task":
        raise GoTo(("task", val[1]))
    if isinstance(val, tuple) and val[0] == "again":
        raise GoTo(("run", val[1]))


def run_now(key):
    """Quick workflows: Enter runs the task straight away (the DLC safety question still comes first)."""
    task = TASKS[key]
    if key in DLC_GUARDED and not guard_empty_dlc():
        return
    after_run(task, execute(task, interactive=True))


def workflows_screen():
    index = None

    def build():
        items = []
        for key, label, chain, explain in WORKFLOWS:
            items.append(Item(label, key, hint=chain, help=explain, badge=badge(key)))
        items += [Gap(), Item("Back", "back")]
        width = term_size()[0] - 1
        intro = [[("  Quick workflows", "white", True)]]
        for l in _wrap("Pick what you just did. Enter runs its steps in order, with the options set on each tool's "
                       "screen, and stops at the first problem.", width - 4):
            intro.append([("  " + l, "dim")])
        return items, intro + [""]

    while True:
        items, intro = build()
        act, val = menu(items, intro=intro, index=index, refresh=build,
                        footer="↑↓ move   Enter run it   1-4 jump   Esc back")
        if act is None or val == "back":
            return
        index = next(i for i, it in enumerate(items) if it.value == val)
        run_now(val)


def group_menu(group_key, title):
    index = None
    tasks = [t for t in TASKS.values() if t.group == group_key]

    def build():
        items = [Item(t.title, t.key, hint=("" if t.was == "new" else t.was), help=t.blurb, badge=badge(t.key))
                 for t in tasks]
        items += [Gap(), Item("Back", "back")]
        return items, [[("  " + title, "white", True)], ""]

    while True:
        items, intro = build()                      # counts are fresh every time you come back here
        act, val = menu(items, intro=intro, index=index, refresh=build)
        if act is None or val == "back":
            return
        index = next(i for i, it in enumerate(items) if it.value == val)
        task_screen(TASKS[val])


def main_menu():
    index = None
    while True:
        items = [Item("Quick workflows", "flows", hint="the 4 usual jobs, one key each",
                      help="new links · files in releases\\ · DLC packages · USB catalog - Enter runs the right tools "
                           "in order"),
                 Item("Publish everything", "publish-all", hint="build → DLC → Archive → checklist",
                      help=TASKS["publish-all"].blurb)]
        for key, title, blurb in GROUPS:
            n = len([t for t in TASKS.values() if t.group == key])
            items.append(Item(title, ("group", key, title), right="›", hint="%d tools" % n, help=blurb))
        items.append(Item("Title ID lookup", "title-id", hint="title_id.bat", help=TASKS["title-id"].blurb))
        items += [Gap(),
                  Item("Setup check", "setup", help="Python, Pillow, the built-in tools and their versions, 7-Zip, git, "
                                                    "GitHub token, archive.org cookies, saved options"),
                  Item("Tidy up the old .py and .bat files", "tidy", help="the tools are built in now: move the old "
                       "separate files into old_tools\\ (or put them back)"),
                  Item("About", "about", help="what each old .bat became, keys, command line"),
                  Item("Exit", "exit")]
        act, val = menu(items, index=index, intro=[])
        if act is None or val == "exit":
            raise Quit()
        index = next(i for i, it in enumerate(items) if it.value == val)
        if isinstance(val, tuple):
            group_menu(val[1], val[2])
        elif val == "flows":
            workflows_screen()
        elif val == "setup":
            setup_screen()
        elif val == "tidy":
            tidy_screen()
        elif val == "about":
            about_screen()
        else:
            task_screen(TASKS[val])


def find_7z():
    for n in ("7z", "7za", "7zz", r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        p = shutil.which(n) or (n if os.path.isfile(n) else None)
        if p:
            return p
    return None


def setup_screen():
    while True:
        clear_screen()
        print(compact_header(term_size()[0] - 1))
        print()
        print(rule("Setup check"))
        rows = []
        ok_py = sys.version_info >= (3, 8)
        rows.append((ok_py, "Python", "%d.%d.%d  %s" % (sys.version_info[:3] + (PY,)),
                     "" if ok_py else "needs Python 3.8 or newer"))
        pil = has_pillow()
        ver = ""
        if pil:
            try:
                import PIL
                ver = getattr(PIL, "__version__", "")
            except Exception:
                pass
        rows.append((pil, "Pillow", ver or ("installed" if pil else "not installed"),
                     "" if pil else "Build catalog and the XboxUnity pulls need it for the pictures"))
        z = find_7z()
        rows.append((True if z else None, "7-Zip", z or "not found",
                     "" if z else "optional: Build DLC catalog uses it to look inside .7z / .rar add-ons"))
        g = shutil.which("git")
        rows.append((True if g else None, "git", g or "not found", "" if g else "optional: GitHub Desktop works too"))
        tok = bool(os.environ.get("GITHUB_TOKEN") or (SESSION.get("sync-github") and
                                                     TASKS["sync-github"].opt_env(SESSION["sync-github"])))
        rows.append((True if tok else None, "GitHub token", "set" if tok else "not set",
                     "" if tok else "optional: Sync GitHub releases works without it (60 requests an hour)"))
        ck = os.path.isfile(cookies_path())
        rows.append((True if ck else None, "archive.org cookies", cookies_path() if ck else "none",
                     "" if ck else "only private Internet Archive uploads need %s" % cookies_path()))
        b = bundle()
        have = [n for n in TOOL_FILES if n in b]
        rows.append((len(have) == len(TOOL_FILES), "Built-in tools",
                     "%d of %d in this file - no .py or .bat needed in the folder" % (len(have), len(TOOL_FILES)),
                     "they run from " + tools_dir()))
        newer = dict((n, v) for n, v, _ in newer_on_disk())
        for n in TOOL_FILES:
            if n not in b:
                rows.append((False, "", n, "missing from this builder file - get a fresh artemis_builder.py"))
                continue
            note = ""
            if not b[n]["ok"]:
                note = "changed since this builder was made (it still runs)"
            if n in newer:
                note = "%s in the folder is %s - newer; the built-in %s is what runs" % (old_path(n), newer[n],
                                                                                          b[n]["version"])
            rows.append((True if not note else None, "", "%-28s %s" % (n[:-3], b[n].get("version", "?")), note))
        left = old_files()
        if left:
            rows.append((None, "Old separate files", "%d still in the folder (not used)" % len(left),
                         "Tidy up moves them into %s\\" % OLD_DIR))
        saved = saved_prefs()
        rows.append((True if saved else None, "Saved options",
                     "%s - %d tool%s" % (PREFS_FILE, len(saved), "" if len(saved) == 1 else "s") if saved else "none yet",
                     "never the GitHub token; kept out of git by .gitignore"))
        rows.append((True, "Folder", ROOT, ""))
        room = max(30, term_size()[0] - 25)
        for ok, name, value, note in rows:
            mark = paint(" √ ", "ok", True) if ok else (paint(" × ", "bad", True) if ok is False else paint(" – ", "dim"))
            print(mark + paint("%-20s" % name, "white", True) + paint(value, "white" if ok else "dim"))
            for l in (_wrap(note, room) if note else []):
                print(paint(" " * 24 + l, "warn" if ok is False else "dim"))
        items = []
        if not pil:
            items.append(Item("Install Pillow now", "pillow", help="runs: py -m pip install pillow"))
        if saved:
            items.append(Item("Forget the saved options", "forget", help="every tool's switches back to their defaults"))
        items.append(Item("Back", "back"))
        act, val = menu(items, intro=[""], inline=True, footer="↑↓ move   Enter select   Esc back")
        if val == "pillow":
            print()
            print(rule("Installing Pillow"))
            rc = spawn([PY, "-m", "pip", "install", "pillow"])
            importlib.invalidate_caches()
            print(paint("\n  √ Pillow installed." if rc == 0 and has_pillow() else
                        "\n  × pip stopped (exit code %s) - see above." % rc, "ok" if rc == 0 else "bad"))
            press_any_key("Press any key to check again.")
            continue
        if val == "forget":
            if ask_yes_no("Put every tool's options back to their defaults?", default=False):
                for key in list(SESSION):
                    reset_task(TASKS[key])
                save_prefs()
            continue
        return


def old_files():
    """The old separate tool files and .bat launchers still in the catalog folder (the builder doesn't use them)."""
    names = OLD_BATS + [old_path(n) for n in TOOL_FILES]
    return [n for n in names if os.path.isfile(rp(n))]


def tidy_screen():
    while True:
        names = OLD_BATS + [old_path(n) for n in TOOL_FILES]
        here = old_files()
        kept = [n for n in names if os.path.isfile(rp(OLD_DIR, n))]
        clear_screen()
        print(compact_header(term_size()[0] - 1))
        print()
        print(rule("Tidy up the old .py and .bat files"))
        width = term_size()[0] - 6
        if here:
            print(paint("  %d old file%s still in this folder (the builder doesn't use them):"
                        % (len(here), "" if len(here) == 1 else "s"), "white"))
            for l in _wrap(", ".join(n.replace("/", "\\") for n in here), width):
                print(paint("    " + l, "dim"))
            print()
            for l in _wrap("Every tool is built into artemis_builder.py now, so these separate copies do nothing. "
                           "Moving them into %s\\ leaves artemis_builder.py and \"Artemis360 Builder.bat\" as the "
                           "only tools here. \"Put them back\" returns them." % OLD_DIR, width):
                print(paint("  " + l, "white"))
            if "title_id.bat" in here:
                for l in _wrap("Note: CONTRIBUTING_ART.md tells art contributors to drag a game folder onto "
                               "title_id.bat; after tidying, dragging it onto artemis_builder.py does the same.", width):
                    print(paint("  " + l, "dim"))
        else:
            print(paint("  No old .py or .bat files in this folder.", "white"))
        if kept:
            print()
            print(paint("  %d in %s\\." % (len(kept), OLD_DIR), "dim"))
        items = []
        if here:
            items.append(Item("Move them into %s\\" % OLD_DIR, "move"))
        if kept:
            items.append(Item("Put them back", "restore"))
        items.append(Item("Back", "back"))
        act, val = menu(items, intro=[""], inline=True, footer="↑↓ move   Enter select   Esc back")
        if val == "move":
            if not ask_yes_no("Move %d old file%s into %s\\?" % (len(here), "" if len(here) == 1 else "s", OLD_DIR),
                              default=True):
                continue
            done, bad = move_files(here, ROOT, rp(OLD_DIR))
            try:                                      # the emptied tools\ folder goes too
                d = rp("tools")
                if os.path.isdir(d) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass
            report_moves("Moved", done, bad)
            continue
        if val == "restore":
            done, bad = move_files(kept, rp(OLD_DIR), ROOT)
            report_moves("Put back", done, bad)
            for d in (rp(OLD_DIR, "tools"), rp(OLD_DIR)):
                try:
                    os.rmdir(d)
                except OSError:
                    pass
            continue
        return


def move_files(names, src, dst):
    done, bad = [], []
    for n in names:
        s, d = os.path.join(src, n), os.path.join(dst, n)
        try:
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if os.path.exists(d):
                bad.append((n, "a file with that name is already there"))
                continue
            shutil.move(s, d)
            done.append(n)
        except OSError as ex:
            bad.append((n, str(ex)))
    return done, bad


def report_moves(verb, done, bad):
    print()
    if done:
        print(paint("  √ %s %d file%s." % (verb, len(done), "" if len(done) == 1 else "s"), "ok"))
    for n, why in bad:
        print(paint("  × %s: %s" % (n, why), "bad"))
    press_any_key("Press any key.")


def about_screen():
    clear_screen()
    w = term_size()[0] - 1
    for l in banner_lines(w):
        print(l)
    print()
    print(paint("  Artemis 360 Builder %s" % VERSION, "white", True) + paint("  ·  Created by " + CREATOR, "lilac", True))
    print(paint("  " + REPO, "dim"))
    print()
    for l in _wrap("Every catalog tool in one file. build_catalog, build_dlc_catalog, build_ia_catalog, sync_releases, "
                   "import_sources, import_dlc, import_missing, import_and_split and the two split tools are built into "
                   "artemis_builder.py, so the catalog folder needs no other .py or .bat file: updating the tools means "
                   "replacing this one file. Each menu item runs its tool with the same arguments its old .bat used, "
                   "so the catalog comes out exactly the same.", w - 4):
        print(paint("  " + l, "white"))
    b = bundle()
    print(paint("  Built in: " + " · ".join("%s %s" % (n[:-3], b[n].get("version", "?")) for n in TOOL_FILES if n in b)
                [:max(20, w * 3)], "dim"))
    print()
    print(rule("Old .bat → menu item", w))
    for b in OLD_BATS:
        t = next((x for x in TASKS.values() if x.was == b), None)
        if t:
            print(paint("  %-24s" % b, "dim") + paint(menu_path(t), "white"))
    for l in _wrap("When a script's message names one of these (\"run build.bat\"), a Hint line under it says "
                   "where that tool is, and the screen after the run offers it first.", w - 4):
        print(paint("  " + l, "dim"))
    print()
    print(rule("Keys", w))
    print(paint("  ↑↓ (or W/S) move · Enter pick · ←→ change a setting · 1-9 jump · Esc back", "white"))
    print(paint("  O opens a tool's folder · P pastes links from the clipboard · L (after a run) opens the full log",
                "white"))
    print(paint("  In a text box: P then Enter pastes from the clipboard · - clears it · Enter keeps it", "white"))
    print(paint("  Ctrl+C while a step runs lets that step stop and save what it has; the steps after it are skipped.",
                "white"))
    print(paint("  Your switches are remembered in %s (never the GitHub token)." % PREFS_FILE, "white"))
    print()
    print(rule("Command line", w))
    print(paint("  py artemis_builder.py --list              every task", "white"))
    print(paint("  py artemis_builder.py build --keep-going  one task; the options go to its script", "white"))
    print(paint("  py artemis_builder.py build_local --out . the old .bat names work too (no saved options here)",
                "white"))
    print(paint("  py artemis_builder.py build_catalog.py live .   an old \"py <tool>.py\" command, unchanged", "white"))
    print(paint("  py artemis_builder.py --tools / --extract-tools DIR   list the built-in tools / write them out",
                "white"))
    press_any_key()


# --------------------------------------------------------------------------------------------
#  Command line
# --------------------------------------------------------------------------------------------

def print_list():
    print("Artemis 360 Builder %s - created by %s" % (VERSION, CREATOR))
    print()
    print("  %-14s %-24s %s" % ("task", "was", "what it does"))
    for t in TASKS.values():
        print("  %-14s %-24s %s" % (t.key, t.was if t.was != "new" else "-", t.title))
    print()
    print("py artemis_builder.py <task> [options for its script]")


def cli(argv):
    if argv[0] in ("-h", "--help", "/?"):
        print(__doc__.strip())
        return 0
    if argv[0] in ("--list", "list"):
        print_list()
        return 0
    if argv[0] == "--version":
        print("Artemis 360 Builder %s (created by %s)" % (VERSION, CREATOR))
        return 0
    if argv[0] == "--tools":
        b = bundle()
        print("Artemis 360 Builder %s - built-in tools (created by %s):" % (VERSION, CREATOR))
        for n in TOOL_FILES:
            m = b.get(n)
            print("  %-30s %s" % (n, ("%s%s" % (m.get("version", "?"), "" if m["ok"] else "  (changed)")) if m else "MISSING"))
        print("They run from " + tools_dir())
        return 0 if not tool_problems() else 1
    if argv[0] == "--extract-tools":
        if len(argv) < 2:
            print("py artemis_builder.py --extract-tools <folder>   (writes the built-in tools there as .py files)")
            return 2
        for path in extract_tools(argv[1]):
            print("  wrote " + path)
        return 0
    base = os.path.basename(argv[0].replace("\\", "/"))
    if base in TOOL_FILES:                          # an old "py build_catalog.py ..." command: run the built-in tool
        if base not in bundle():
            print("This builder file lacks its built-in %s - get a fresh artemis_builder.py." % base)
            return 1
        ensure_tools()
        return subprocess.call(tool(base) + argv[1:])
    task = find_task(argv[0])
    if task is None and all(os.path.exists(a.strip('"')) for a in argv) and base not in TOOL_FILES:
        task, argv = TASKS["title-id"], ["title-id"] + argv
    if task is None:
        print("Unknown task: %s   (py artemis_builder.py --list shows them all)" % argv[0])
        return 2
    extra = argv[1:]
    if task.key in DLC_GUARDED:
        staged, entries = dlc_sources()
        if not staged and not entries and "--dry-run" not in extra:
            print("dlc_staging\\ and entries_dlc\\ hold no add-ons: that would write an empty dlc.json.")
            print("Nothing was run. (Open the menu to write an empty one anyway.)")
            return 1
    rc, secs, run = execute(task, interactive=False, extra=extra)
    for l in result_lines(task, rc, secs, run):
        print(l)
    sugg, bat = run.suggestion()
    if sugg:
        print(paint("  Suggested next (%s): py artemis_builder.py %s" % (bat, sugg), "lilac"))
    return rc or 0


def dragged(paths):
    """Things dragged onto the launcher: their title IDs, then the menu if you want it."""
    task = TASKS["title-id"]
    res = execute(task, interactive=True, extra=[p.strip('"') for p in paths])
    start = None
    try:
        after_run(task, res)
    except GoTo as g:
        start = g.where
    except Quit:
        return
    interactive_loop(start)


def interactive_loop(start=None):
    where = start
    while True:
        try:
            if where is None:
                main_menu()
            elif where[0] == "task":
                w, where = where, None
                task_screen(TASKS[w[1]])
            elif where[0] == "run":
                w, where = where, None
                t = TASKS[w[1]]
                after_run(t, execute(t, interactive=True))
            where = None
        except GoTo as g:
            where = g.where
        except Quit:
            return


def main(argv):
    term_init()
    if sys.version_info < (3, 8):
        print("Artemis 360 Builder needs Python 3.8 or newer (this is %d.%d)." % sys.version_info[:2])
        return 1
    drag = bool(argv) and find_task(argv[0]) is None and \
        os.path.basename(argv[0].replace("\\", "/")) not in TOOL_FILES and \
        all(os.path.exists(a.strip('"')) for a in argv)
    if argv and not (drag and T.tty):
        return cli(argv)
    if not T.tty:
        print_list()
        return 0
    load_prefs()
    try:
        if drag:
            dragged(argv)
        else:
            interactive_loop()
    except KeyboardInterrupt:
        pass
    except Exception:                       # never vanish: a double-clicked window would close on its own
        import traceback
        cursor(True)
        out("\x1b[0m\n" if T.vt else "\n")
        traceback.print_exc()
        print("\nArtemis 360 Builder %s stopped on the error above. Press Enter to close this window." % VERSION)
        try:
            input()
        except Exception:
            pass
        return 1
    finally:
        cursor(True)
        if T.vt:
            out("\x1b[0m")
    clear_screen()
    print(paint("  Artemis 360 Builder - see you next time.", "lilac") + paint("  (%s)" % CREATOR, "dim"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


# ==================================================================================================
#  BUILT-IN TOOLS - created by V£XNØIR. Each block is one tool's complete source, with "#|" in front of
#  every line. The builder writes them to its cache folder and runs them from there; the catalog folder
#  needs no separate .py or .bat file. To update a tool, replace its block (or the whole file).
# ==================================================================================================

#@tool build_catalog.py version=2.16 sha256=1d411d6f95900dafab0377bd712ac5bbb37b72ab887caf1fea1b9fb702500302 lines=5087
#|#!/usr/bin/env python3
#|"""
#|build_catalog.py - make an Artemis 360 catalog.json from a list of your own
#|direct download links. Python 3 standard library only. Created by V£XNØIR.
#|
#|    py build_catalog.py links.txt -o catalog.json
#|
#|links.txt: one direct HTTP(S) link per line; '#' starts a comment. Optional
#|fields after the link, separated by '|':
#|
#|    https://my.server/backups/My Game.7z | My Game | 4D5307E6
#|    https://my.server/homebrew/tool.zip  | My Tool |          | homebrew
#|    https://my.server/backups/Other.iso
#|    https://archive.org/download/my-item/My Disc.rar | My Disc | | | auth
#|
#|The 5th field "auth" marks an item that needs a login ("requires_auth": true:
#|a lock badge on the console). Items are also marked automatically when the
#|server answers 401/403 without a login and works with yours (see --auth-cfg).
#|
#|Multi-volume RAR: list the volumes in order (x.part1.rar, x.part2.rar, ...);
#|they become one item with "archive_parts".
#|
#|Logins on the PC: --auth-cfg auth.cfg (the console's own file format) and/or
#|--cookies cookies.txt (a browser export). They're used only to ask YOUR
#|servers for sizes/hashes, sent only to the hosts they're for (also after
#|redirects), and NEVER written into catalog.json.
#|
#|For each link it:
#|  - asks the server for the size (HEAD; if HEAD isn't allowed, a 1-byte
#|    Range GET), following redirects, and notes whether Range works (Artemis
#|    needs it to resume and to use several connections);
#|  - looks for a SHA-256 next to the file: <file>.sha256, then a SHA256SUMS or
#|    sha256sums.txt in the same folder, then <file>.json with any of
#|    "title", "title_id", "sha256", "kind";
#|  - with --compute-sha256, downloads files that have no SHA-256 and hashes
#|    them (slow for big files);
#|  - writes items in the short artemis.catalog/1 form. The link itself is kept
#|    (not the redirect target), so signed links can be resolved again.
#|
#|Put the catalog in Hdd1:\\Artemis360\\catalog.json (or on a USB drive), or host
#|it and point an "https_catalog" source in sources.json at it.
#|
#|LIVE CATALOG (2.0) - the VEXN0IR/Artemis360-Catalog repo:
#|
#|    py build_catalog.py live Artemis360-Catalog
#|
#|reads   entries/*.json   one item per file (your words, numbers and links)
#|        raw_art/         your pictures, any size: <id>_cover.png, <id>_banner.png,
#|                         <id>_shot1.png ... <id>_shot8.png (png, jpg, webp or bmp)
#|writes  catalog.json     every entry, checked, with the picture links filled in
#|        art/             covers 240x340 and banners 960x540 (baseline JPEG: the
#|                         console's decoder doesn't do progressive JPEG)
#|        shots/           screenshots 1920x1080 (baseline JPEG), fetched on demand
#|        art_pack.zip     art/ in one file: the console downloads it once per change
#|        version.txt      the version (made from the hashes of catalog.json and
#|                         art_pack.zip); the console reads only this at start and
#|                         downloads the rest only when it changed. Store 0.6.3 doesn't
#|                         check catalog_sha256 any more: any catalog.json is used
#|The pictures need Pillow (py -m pip install pillow). Nothing is uploaded: commit
#|and push the folder yourself.
#|
#|LOCAL CATALOG (your own links):
#|
#|    py build_catalog.py local Artemis360-Catalog        (build_local.bat)
#|
#|reads   catalog.json        what build.bat made (picture links are pointed at the published repo)
#|        user_sources.json   your entries from import_sources.py (import_sources.bat), checked like entries/*.json
#|        user_dlc_sources.json  2.12: your add-ons from import_dlc.py (import_dlc.bat), merged with dlc.json
#|writes  local_catalog/Artemis360/catalog.json (+ dlc.json, ia/): copy the Artemis360 folder to a USB drive's root and pick the
#|        USB copy in Settings > Store catalog. catalog.json, version.txt and art_pack.zip in the repo aren't touched.
#|        2.9: --out . (the catalog folder itself) writes your entries straight into its own catalog.json instead, with
#|        version.txt updated, so consoles pick it up at their next start (your covers go in art/local/). Running it
#|        again replaces the entries it added last time (.local_merge.json lists them); build.bat goes back to entries/ only.
#|        2.9: sha256 / sha1 are optional for every kind, ports and patches included: missing, "" or all zeros = not checked.
#|
#|Covers (2.1): an entry with a title_id and no <id>_cover.* in raw_art gets one from
#|XboxUnity, fetched once and kept as raw_art/<id>_cover.jpg (CoverInfo.php?titleid=
#|picks the cover - official first, then the best rated - and Cover.php?size=large&cid=
#|downloads it). Titles XboxUnity has no cover for are remembered in .unity_cache.json
#|for 30 days. Any entry still without a cover gets a Night Hunt placeholder made at
#|build time (not saved in raw_art, so a real cover dropped there later wins).
#|--unity-covers retail fetches only for games, title updates, DLC and anything in
#|the xbox360 / og_xbox sections (ports and homebrew are left to placeholders); off
#|fetches nothing; --no-placeholders.
#|2.6: covers come straight from XboxUnity's picture server (assets.xboxunity.net/web/Covers/
#|<TID>/<CoverID>/Cover.jpg), with Cover.php as the second way; redirects are followed the way
#|browsers read them (XboxUnity moved to https and Cover.php's redirect target was one Python
#|refused: "no host given"), and such an address problem isn't counted as XboxUnity being down.
#|2.5: only a proper "no cover" answer from XboxUnity is remembered (an error or a
#|timeout never is, and "no cover" notes from 2.4 and older are asked again once);
#|each cover request may take 25 s in all; after 3 failed lookups in a row the build
#|stops asking XboxUnity (the pull: after 8). The pull saves its progress every minute.
#|2.4: Original Xbox entries work the same way: XboxUnity keeps Original Xbox covers
#|under the XBE's title ID (5454000E GTA III, 54540073 Vice City, 545400A3 San
#|Andreas Rev 1). "section" also takes "original_xbox" / "xbox_360" (written as
#|og_xbox / xbox360). A cover pull_all_tus.bat already saved in raw_art/titles is
#|used without asking XboxUnity again. Entry fields are listed in entries/README.txt
#|(and in LIVE_FIELDS below).
#|2.7: community_art/ - covers, banners and screenshots other people make (XboxUnity takes no new uploads), in
#|community_art/<id>/ (one entry) or community_art/<TITLEID>/ (every entry with that title ID): cover.png,
#|banner.png, shot1.png ... shot8.png (png, jpg, webp or bmp) and an optional credit.txt (the artist's name, shown
#|on the console as "art by ..."). CONTRIBUTING_ART.md says how. Each picture comes from the first of:
#|raw_art (your own) -> community_art -> XboxUnity -> a placeholder. XboxUnity covers now go to
#|raw_art/xboxunity/<TITLEID>.jpg (pushed with the repo, like raw_art) instead of raw_art/<id>_cover.jpg, where
#|2.6 and older put them and where they beat community art: such a copy that is the same as the one in
#|raw_art/xboxunity or raw_art/titles is still treated as XboxUnity's; for any other, the build says so.
#|Every real cover is also written full size to art/hd/<id>_cover.jpg (a whole case wrap at 900x600, a front cover
#|600 pixels tall) as "cover_hd_url": the console's Download Artwork uses it for Aurora. Not in art_pack.zip.
#|Placeholder covers are marked "cover_placeholder": true, so the console never puts one over Aurora's own.
#|2.8: 2.7 merged with the newer "local", pull-titles and games_index work (store 0.6.1 kits). Title update covers,
#|games_index.json and the local catalog also take a title's cover from raw_art/xboxunity (after raw_art/titles), so a
#|fresh copy of the repo doesn't ask XboxUnity again; the cover summary counts covers shared by title ID on their own.
#|2.9 (store 0.6.3): per-item sha256 is optional for every kind (ports and patches too); missing, "" or all zeros
#|("0000...") is left out of catalog.json and the console doesn't check that download; a non-zero value must still be
#|64 hex digits (sha1: 40). "local --out <the catalog folder>" is allowed: it writes the folder's own catalog.json and
#|version.txt. Nothing adds user_sources.json or local_catalog/ to .gitignore any more.
#|2.10 (store 0.6.4): title-id reads one-file packages (PIRS / LIVE / CON with no .data folder) in any content folder of a
#|Content title folder (000D0000 Arcade, 00080000 demo ...), not just 00007000 / 00005000 / 000B0000, and names their type.
#|A "raw" entry whose file is a one-file package installs into Content\\0000000000000000\\<title ID>\\<type> by its header.
#|2.11 (store 0.6.5): every link written to catalog.json (archive_url, archive_parts, tu_url, boxart_url, banner_url,
#|cover_hd_url, screenshots; the legacy builder's archive_url too) is UTF-8 percent-encoded: spaces, accents and other
#|non-ASCII letters become %XX (Viva Pi\u00f1ata -> Viva%20Pi%C3%B1ata), a %XX already there stays as it is (never
#|%25XX), the ://, /, :, ?, & and = delimiters stay, an international host name gets its xn-- form. A "raw" entry may be
#|a Games on Demand game kept as one file (SVOD header + its parts): the store splits it on the console.
#|2.12: "local" also reads user_dlc_sources.json (import_dlc.py's add-ons): its items are checked the way the store
#|checks dlc.json items (id, title ID, add-on content type, install path, http(s) link with no token, package type,
#|sha256, FATX file names) and merged with the folder's dlc.json, keyed by title ID, into local_catalog/Artemis360/
#|dlc.json (artemis.dlc/1, sparse: no game without add-ons; a link already in dlc.json is left out; each game's name
#|from dlc.json, catalog.json, games_index.json, then the entry's game_title). The folder's own dlc.json and
#|entries_dlc/ are never written; with --out . your add-ons aren't merged at all (that dlc.json is the public one).
#|The store's limits are checked (4 MiB, 4,096 games, 16,384 add-ons, 512 per game). user_sources.json may be
#|missing when user_dlc_sources.json is there (only your add-ons are added then). --no-dlc leaves your add-ons out.
#|2.13: art_pack.zip stops at 95 MiB (--pack-max-mb). GitHub refuses a pushed file over 100 MiB, and with thousands of
#|covers the pack had grown past it (128 MiB at 7,283 items), so the push failed. The pack now holds the pictures seen
#|most - banners, then the covers of games, ports, patches and homebrew, then the covers of title updates and add-ons,
#|then (with --pack-title-covers) art/titles - as long as it fits; the rest stay in art/ as before, and the store
#|fetches each of those the first time it's shown (it has done that for any picture the pack doesn't hold since 0.5.0),
#|so no store update is needed. Every picture in art/ is kept and pushed as before. --pack-max-mb 0 makes no pack at all
#|(version.txt then names none and every picture loads one by one).
#|2.14 (store 0.7.0 drop 2): "live" fills in, in catalog.json only (entries/ are never written, an entry's own value
#|wins): "category" - one of the store's 9 (Action, Adventure, Horror, Platformer, Racing, RPG, Shooter, Sports,
#|Tools & apps) from genres.txt, the homebrew section, the franchise rules, the Genre(s) column of Wikipedia's two
#|"List of Xbox 360 games" pages (XboxUnity has no genre; asked for every 30 days, kept in .genre_cache.json), words in
#|the title, else Action; the import tools' old labels (Indie, Arcade, Games, Demos) move to "collection".
#|"copy_group" - the newest copy's id on every download of one game (same title ID and name, trials apart).
#|"media_id" / "base_version" - read from each copy's package header with two byte-range requests (zip64 too), cached.
#|"region" (16 bytes at most: USA · NTSC-U, Europe · PAL, Japan · NTSC-J, Asia · NTSC-J, Korea · NTSC-J, Region Free,
#|else Build v0.0.0.x / Disc <media ID> / Copy N) and "languages" - from regions.txt, Redump's Xbox 360 DAT (when it
#|knows one release region for the game), Japanese / Korean letters in the title. "bestseller_rank" (1-10) and
#|"bestseller_list" (Xbox 360 / Original Xbox) from two curated top-10 lists by title ID. art_pack.zip holds every
#|picture: when they don't fit under --pack-max-mb as they are, the pack's copies are saved again at the highest JPEG
#|quality that fits (85 ... 60; art/ keeps full quality; --no-pack-recompress for the 2.13 way), and version.txt notes
#|art_pack_pictures / art_pack_quality. A .gitignore line naming art_pack.zip (it kept the pack off GitHub, so consoles
#|got HTTP 404) is taken out (--leave-gitignore to keep it), and .genre_cache.json is added there.
#|2.15 (store 0.7.3): "shelf" - the store's curated Xbox 360 A-Z Top-10 shelves. The list (SHELF_TOP10 below, or
#|shelves.txt in the repo: "[A]" then one title a line, "Title = catalog title" to point a title at another name) is
#|matched to each game's head copy by name (no accents / punctuation, roman numerals as digits, edition words and
#|"Tom Clancy's"-style prefixes dropped; full games first, trials never) and written as letter + place ("E1 T1": the
#|game is first on the E row and on the T row). Places count the titles found, so a row has no gaps; the store fills
#|a row past them with its best-first order. Titles not in the catalog are listed in shelves_missing.txt. "region" is
#|only written when it is known (entry, regions.txt, Redump, the title's script): no more "Build v0.0.0.x" / "Disc" /
#|"Copy N" stand-ins - the store names copies itself, and shows a build number only when two copies share a region.
#|2.16 (store 0.7.4): a real "region" for each copy of a game with several, automatically. In order: the entry's own
#|value, regions.txt, a region marker in the download's file name ("(USA)", "[PAL]", "_NTSC-J_" ... - never words of
#|the title: "World at War" isn't a region), the region the game itself was made for - the game region mask in the
#|security info of the copy's default.xex, read from the GOD package inside the zip with a few byte-range requests
#|(0x000000FF NTSC-U, 0x0000FF00 NTSC-J, 0x00FF0000 PAL, 0xFFFFFFFF region free; the XEX's title ID must match the
#|package's) and kept in .genre_cache.json for good - then another copy with the same disc media ID, Redump's DAT and
#|the title's script. A copy with none of these stays without a region (the store shows "Copy N"). --read-xex off
#|skips the XEX reads; a zip packed with Deflate is read from its start, up to --xex-budget-mib (48) a copy.
#|"""
#|import argparse, hashlib, json, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request
#|
#|VERSION = "2.16"
#|UA = "Artemis360-build_catalog/" + VERSION
#|HEX64 = re.compile(r"\b([0-9a-fA-F]{64})\b")
#|TID = re.compile(r"^[0-9A-Fa-f]{8}$")
#|KINDS = ("game", "port", "patch", "homebrew", "title_update", "dlc")
#|
#|# 2.11: UTF-8 percent-encoding for every link catalog.json gets (the same as import_sources.py 1.4's)
#|PCT_ESC = re.compile(r"%[0-9A-Fa-f]{2}")
#|URL_PATH_SAFE = "/:@!$&'()*+,;=~-._"
#|URL_QUERY_SAFE = "/?:@!$&'()*+,;=~-._"
#|
#|
#|def _pct(s, safe):
#|    out, pos = [], 0
#|    for m in PCT_ESC.finditer(s):                 # a %XX already there stays (upper-case hex): never encoded twice
#|        out.append(urllib.parse.quote(s[pos:m.start()], safe=safe))
#|        out.append(m.group(0).upper())
#|        pos = m.end()
#|    out.append(urllib.parse.quote(s[pos:], safe=safe))
#|    return "".join(out)
#|
#|
#|def url_encode(url):
#|    """a link as the console wants it: spaces and non-ASCII characters in the path, query and fragment UTF-8
#|    percent-encoded, %XX kept as it is, the ://, /, :, ?, & and = delimiters kept, an international host name in its
#|    IDNA (xn--) form; a relative link (art/x.jpg) gets the same path rule. Running it again changes nothing."""
#|    if not isinstance(url, str) or not url.strip():
#|        return url
#|    u = urllib.parse.urlsplit(url.strip())
#|    netloc = u.netloc
#|    if netloc and "@" not in netloc and not netloc.startswith("["):
#|        host, port = (netloc.rsplit(":", 1) + [""])[:2] if netloc.count(":") == 1 else (netloc, "")
#|        if not host.isascii():
#|            try:
#|                host = ".".join(lab.encode("idna").decode("ascii") if not lab.isascii() else lab for lab in host.split("."))
#|            except UnicodeError:
#|                pass
#|        netloc = host + (":" + port if port else "")
#|    return urllib.parse.urlunsplit((u.scheme, netloc, _pct(u.path, URL_PATH_SAFE), _pct(u.query, URL_QUERY_SAFE),
#|                                    _pct(u.fragment, URL_QUERY_SAFE)))
#|
#|URL_FIELDS = ("archive_url", "tu_url", "boxart_url", "banner_url", "cover_hd_url", "cover_url")
#|URL_LISTS = ("archive_parts", "screenshots")
#|
#|
#|def encode_entry_urls(e):
#|    """every link field of an entry through url_encode (in place); -> e"""
#|    for k in URL_FIELDS:
#|        if isinstance(e.get(k), str) and e[k]:
#|            e[k] = url_encode(e[k])
#|    for k in URL_LISTS:
#|        if isinstance(e.get(k), list):
#|            e[k] = [url_encode(x) if isinstance(x, str) else x for x in e[k]]
#|    return e
#|
#|
#|# ------------------------------------------------------------------ logins
#|# The same rules as the console's art_auth: a login goes only to the hosts its
#|# [site] lists ("x.org" exact, "*.x.org" = the domain and its sub-domains,
#|# optional ":port"), only over https unless "https_only = no", worked out again
#|# for every redirect hop.
#|class Auth:
#|    def __init__(self):
#|        self.sites = []   # dicts: hosts, cookies [(name, value, path, secure)], basic, low, bearer, header, https_only, path
#|
#|    @staticmethod
#|    def _match(pat, host, port):
#|        base, _, p = pat.partition(":")
#|        if p and int(p) != port:
#|            return 0
#|        wild = base.startswith("*.")
#|        if wild:
#|            base = base[2:]
#|        host = host.lower()
#|        if host == base:
#|            return (500 if wild else 1000) + len(base) + (1 if p else 0)
#|        if wild and host.endswith("." + base):
#|            return len(base) + 1 + (1 if p else 0)
#|        return 0
#|
#|    def load_cfg(self, path):
#|        cur = None
#|        for no, line in enumerate(open(path, encoding="utf-8-sig"), 1):
#|            line = line.strip()
#|            if not line or line[0] in "#;":
#|                continue
#|            if line.lower().startswith("[site]"):
#|                cur = {"hosts": [], "cookies": [], "https_only": True, "path": "/"}
#|                self.sites.append(cur)
#|                continue
#|            if cur is None or "=" not in line:
#|                continue
#|            k, v = [x.strip() for x in line.split("=", 1)]
#|            k = k.lower()
#|            if k in ("host", "hosts"):
#|                cur["hosts"] += [h.strip().lower() for h in v.split(",") if h.strip()]
#|            elif k == "cookie":
#|                bits = [b.strip() for b in v.split(";")]
#|                n, _, val = bits[0].partition("=")
#|                path = next((b[5:] for b in bits[1:] if b.lower().startswith("path=")), "/")
#|                self.add_cookie(cur, n, val, path, any(b.lower() == "secure" for b in bits[1:]))
#|            elif k in ("basic", "low", "bearer", "header", "name"):
#|                cur[k] = v
#|            elif k == "https_only":
#|                cur["https_only"] = not v[:1].lower() in ("n", "0", "f")
#|            elif k == "path":
#|                cur["path"] = v
#|        self.sites = [s for s in self.sites if s["hosts"]]
#|
#|    @staticmethod
#|    def add_cookie(site, n, v, path, secure):
#|        if "\r" in v or "\n" in v or ";" in v or not n:
#|            return
#|        site["cookies"] = [c for c in site["cookies"] if c[0] != n] + [(n, v, path, secure)]
#|
#|    def load_cookies_txt(self, path, allow_hosts):
#|        kept = other = 0
#|        for line in open(path, encoding="utf-8", errors="replace"):
#|            line = line.rstrip("\r\n")
#|            if line.startswith("#HttpOnly_"):
#|                line = line[10:]
#|            elif line.startswith("#") or not line.strip():
#|                continue
#|            f = line.split("\t")
#|            if len(f) != 7:
#|                continue
#|            dom, sub, path, secure, exp, name, value = f
#|            sub = sub.upper() == "TRUE" or dom.startswith(".")
#|            dom = dom.lstrip(".").lower()
#|            if exp.isdigit() and int(exp) and int(exp) < time.time():
#|                continue
#|            if not any(self._match(h, dom, 0) or self._match("*." + h, dom, 0) for h in allow_hosts):
#|                other += 1
#|                continue
#|            pat = ("*." if sub else "") + dom
#|            site = next((s for s in self.sites if pat in s["hosts"]), None)
#|            if site is None:
#|                site = {"hosts": [pat] + ([dom] if sub else []), "cookies": [], "https_only": True, "path": "/"}
#|                self.sites.append(site)
#|            self.add_cookie(site, name, value, path or "/", secure.upper() == "TRUE")
#|            kept += 1
#|        return kept, other
#|
#|    def headers(self, url):
#|        u = urllib.parse.urlsplit(url)
#|        https = u.scheme == "https"
#|        port = u.port or (443 if https else 80)
#|        path = u.path or "/"
#|        best, bs = None, 0
#|        for s in self.sites:
#|            if not path.startswith(s.get("path", "/")):
#|                continue
#|            for h in s["hosts"]:
#|                sc = self._match(h, u.hostname or "", port)
#|                if sc > bs:
#|                    best, bs = s, sc
#|        if not best or (best["https_only"] and not https):
#|            return {}
#|        out = {}
#|        ck = ["%s=%s" % (n, v) for (n, v, p, sec) in best["cookies"] if (https or not sec) and path.startswith(p)]
#|        if ck:
#|            out["Cookie"] = "; ".join(ck)
#|        if best.get("low"):
#|            out["Authorization"] = "LOW " + best["low"]
#|        elif best.get("basic"):
#|            import base64
#|            out["Authorization"] = "Basic " + base64.b64encode(best["basic"].encode("utf-8")).decode()
#|        elif best.get("bearer"):
#|            out["Authorization"] = "Bearer " + best["bearer"]
#|        if best.get("header") and ":" in best["header"]:
#|            k, v = best["header"].split(":", 1)
#|            out[k.strip()] = v.strip()
#|        return out
#|
#|
#|AUTH = Auth()
#|USE_AUTH = [False]          # switched on per request by request(..., auth=True)
#|
#|
#|class ScopedRedirect(urllib.request.HTTPRedirectHandler):
#|    """Keep Range etc. on redirects, but work the login out again for the new host."""
#|    def redirect_request(self, req, fp, code, msg, headers, newurl):
#|        new = super().redirect_request(req, fp, code, msg, headers, newurl)
#|        if new is None:
#|            return None
#|        for k in ("Cookie", "Authorization"):
#|            new.headers.pop(k, None)
#|            new.unredirected_hdrs.pop(k, None)
#|        for h in list(new.headers):
#|            if h.lower() not in ("range", "user-agent", "accept"):
#|                new.headers.pop(h, None)
#|        if getattr(req, "_art_auth", False):
#|            for k, v in AUTH.headers(newurl).items():
#|                new.add_unredirected_header(k, v)
#|            new._art_auth = True
#|        return new
#|
#|
#|def opener():
#|    ctx = ssl.create_default_context()
#|    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), ScopedRedirect())
#|
#|
#|OPEN = opener()
#|
#|
#|def request(url, method="GET", headers=None, timeout=20, auth=None):
#|    h = {"User-Agent": UA}
#|    h.update(headers or {})
#|    r = urllib.request.Request(url, method=method, headers=h)
#|    if USE_AUTH[0] if auth is None else auth:
#|        for k, v in AUTH.headers(url).items():
#|            r.add_unredirected_header(k, v)      # this host only; ScopedRedirect redoes it per hop
#|        r._art_auth = True
#|    return OPEN.open(r, timeout=timeout)
#|
#|
#|def probe(url, timeout):
#|    """-> (size or None, range_ok, final_url, note)"""
#|    note = ""
#|    try:
#|        with request(url, "HEAD", timeout=timeout) as r:
#|            size = r.headers.get("Content-Length")
#|            ranges = (r.headers.get("Accept-Ranges") or "").lower() == "bytes"
#|            final = r.geturl()
#|            if size is not None and size.isdigit():
#|                if not ranges:   # some servers don't say it on HEAD: ask once
#|                    ranges = range_works(final, timeout)
#|                return int(size), ranges, final, note
#|    except urllib.error.HTTPError as e:
#|        if e.code not in (400, 403, 405, 501):
#|            return None, False, url, "HTTP %d" % e.code
#|        note = "HEAD refused (HTTP %d), used a Range GET" % e.code
#|    except (urllib.error.URLError, OSError) as e:
#|        return None, False, url, "can't connect: %s" % getattr(e, "reason", e)
#|    try:
#|        with request(url, headers={"Range": "bytes=0-0"}, timeout=timeout) as r:
#|            final = r.geturl()
#|            cr = r.headers.get("Content-Range") or ""
#|            m = re.match(r"bytes\s+\d+-\d+/(\d+)", cr)
#|            if r.status == 206 and m:
#|                return int(m.group(1)), True, final, note
#|            size = r.headers.get("Content-Length")
#|            return (int(size) if size and size.isdigit() else None), False, final, note or "no Range support"
#|    except urllib.error.HTTPError as e:
#|        return None, False, url, "HTTP %d" % e.code
#|    except (urllib.error.URLError, OSError) as e:
#|        return None, False, url, "can't connect: %s" % getattr(e, "reason", e)
#|
#|
#|def range_works(url, timeout):
#|    try:
#|        with request(url, headers={"Range": "bytes=0-0"}, timeout=timeout) as r:
#|            return r.status == 206
#|    except (urllib.error.URLError, OSError):
#|        return False
#|
#|
#|def fetch_small(url, timeout, limit=1 << 20):
#|    try:
#|        with request(url, timeout=timeout) as r:
#|            if r.status != 200:
#|                return None
#|            data = r.read(limit + 1)
#|            return None if len(data) > limit else data
#|    except (urllib.error.URLError, OSError, ValueError):
#|        return None
#|
#|
#|def sidecars(url, timeout):
#|    """-> (sha256 or None, metadata dict, where the sha came from)"""
#|    meta = {}
#|    name = urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(url).path))
#|    folder = url.rsplit("/", 1)[0] + "/"
#|    d = fetch_small(url + ".json", timeout)
#|    if d:
#|        try:
#|            j = json.loads(d.decode("utf-8-sig"))
#|            if isinstance(j, dict):
#|                meta = j
#|        except (ValueError, UnicodeDecodeError):
#|            pass
#|    sha = meta.get("sha256") if isinstance(meta.get("sha256"), str) and HEX64.fullmatch(meta.get("sha256", "")) else None
#|    if sha:
#|        return sha.lower(), meta, "metadata .json"
#|    d = fetch_small(url + ".sha256", timeout)
#|    if d:
#|        m = HEX64.search(d.decode("utf-8", "replace"))
#|        if m:
#|            return m.group(1).lower(), meta, ".sha256 file"
#|    for listing in ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt"):
#|        d = fetch_small(folder + listing, timeout, 8 << 20)
#|        if not d:
#|            continue
#|        for line in d.decode("utf-8", "replace").splitlines():
#|            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
#|            if m and os.path.basename(m.group(2)) == name:
#|                return m.group(1).lower(), meta, listing
#|    return None, meta, ""
#|
#|
#|def compute_sha256(url, size, timeout):
#|    h = hashlib.sha256()
#|    got, t0, last = 0, time.time(), 0
#|    with request(url, timeout=timeout) as r:
#|        while True:
#|            b = r.read(1 << 20)
#|            if not b:
#|                break
#|            h.update(b)
#|            got += len(b)
#|            if time.time() - last > 2:
#|                last = time.time()
#|                pct = " (%d%%)" % (got * 100 // size) if size else ""
#|                print("      hashing %d MiB%s, %.1f MiB/s" % (got >> 20, pct, got / 1048576 / max(0.1, time.time() - t0)), flush=True)
#|    if size and got != size:
#|        raise IOError("got %d bytes, expected %d" % (got, size))
#|    return h.hexdigest()
#|
#|
#|def fmt_of(name):
#|    n = name.lower()
#|    for ext, f in ((".7z", "7z"), (".zip", "zip"), (".rar", "rar"), (".iso", "iso")):
#|        if n.endswith(ext):
#|            return f
#|    return "raw"
#|
#|
#|PART = re.compile(r"^(.*)\.part(\d+)\.rar$", re.I)
#|
#|
#|def title_of(name):
#|    base = re.sub(r"\.part\d+\.rar$", "", name, flags=re.I)
#|    base = re.sub(r"\.(7z|zip|rar|iso|bin|xex)$", "", base, flags=re.I)
#|    return re.sub(r"[_]+", " ", base).strip() or "Untitled"
#|
#|
#|def parse_line(line):
#|    line = line.strip()
#|    if not line or line.startswith("#"):
#|        return None
#|    parts = [p.strip() for p in line.split("|")]
#|    while len(parts) < 5:
#|        parts.append("")
#|    return parts[:5]
#|
#|
#|def main():
#|    ap = argparse.ArgumentParser(description="Make an Artemis 360 catalog.json from your own direct links.")
#|    ap.add_argument("links", help="text file: one direct HTTP(S) link per line, optional | title | title_id | kind")
#|    ap.add_argument("-o", "--output", default="catalog.json")
#|    ap.add_argument("--kind", default="game", choices=KINDS, help="kind for lines that don't say (default game)")
#|    ap.add_argument("--compute-sha256", action="store_true", help="download and hash files with no SHA-256 next to them")
#|    ap.add_argument("--catalog-id", default="", help="optional catalog id (a-z 0-9 . _ -)")
#|    ap.add_argument("--name", default="", help="optional catalog name shown on the console")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--auth-cfg", help="auth.cfg with your logins (same format as on the console); never copied into the catalog")
#|    ap.add_argument("--cookies", help="cookies.txt export; only cookies for hosts in links.txt are used")
#|    ap.add_argument("--requires-auth", action="store_true", help="mark every item as needing a login")
#|    a = ap.parse_args()
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|
#|    with open(a.links, encoding="utf-8-sig") as f:
#|        lines = f.readlines()
#|    items, problems = [], 0
#|    print("build_catalog %s - created by V\u00a3XN\u00d8IR" % VERSION)
#|    if a.auth_cfg:
#|        AUTH.load_cfg(a.auth_cfg)
#|        print("  logins: %d site(s) from %s (used only for your own links, never written to the catalog)" % (len(AUTH.sites), a.auth_cfg))
#|    if a.cookies:
#|        hosts = sorted({(urllib.parse.urlsplit(p[0]).hostname or "").lower() for p in map(parse_line, lines) if p})
#|        kept, other = AUTH.load_cookies_txt(a.cookies, [h for h in hosts if h])
#|        print("  cookies.txt: kept %d cookie(s) for the hosts in %s, ignored %d for other sites" % (kept, a.links, other))
#|    for no, raw in enumerate(lines, 1):
#|        p = parse_line(raw)
#|        if not p:
#|            continue
#|        url, title, tid, kind, flags = p
#|        needs_auth = a.requires_auth or "auth" in flags.lower().split()
#|        u = urllib.parse.urlsplit(url)
#|        if u.scheme not in ("http", "https") or not u.netloc:
#|            print("  line %d: not an http(s) link, skipped: %s" % (no, url))
#|            problems += 1
#|            continue
#|        name = urllib.parse.unquote(os.path.basename(u.path)) or u.netloc
#|        print("  %s" % url)
#|        USE_AUTH[0] = False
#|        size, range_ok, final, note = probe(url, a.timeout)
#|        if size is None and note in ("HTTP 401", "HTTP 403") and AUTH.headers(url):
#|            USE_AUTH[0] = True                    # it wants a login: try yours
#|            size, range_ok, final, note2 = probe(url, a.timeout)
#|            if size is not None:
#|                needs_auth = True
#|                note = "needs a login (works with yours)"
#|            else:
#|                note = note2 + " (also with your login)"
#|        elif size is None and note in ("HTTP 401", "HTTP 403"):
#|            note += ": needs a login - give --auth-cfg or --cookies"
#|        m = PART.match(name)
#|        if m and int(m.group(2)) > 1 and items and items[-1].get("_part_base") == m.group(1).lower():
#|            if size is None:
#|                print("    volume skipped: %s" % note)
#|                problems += 1
#|                continue
#|            items[-1].setdefault("archive_parts", []).append(url_encode(url))
#|            items[-1]["_parts_total"] += size
#|            print("    volume %s of %s: %s bytes" % (m.group(2), items[-1]["title"], format(size, ",")))
#|            continue
#|        if size is None:
#|            print("    skipped: %s" % (note or "the server didn't give a size"))
#|            problems += 1
#|            continue
#|        sha, meta, where = sidecars(final if final else url, a.timeout)
#|        if not sha and final != url:
#|            sha, meta2, where = sidecars(url, a.timeout)
#|            meta = meta or meta2
#|        if not sha and a.compute_sha256:
#|            try:
#|                sha = compute_sha256(url, size, a.timeout)
#|                where = "computed"
#|            except (urllib.error.URLError, OSError) as e:
#|                print("    couldn't hash it: %s" % e)
#|        title = title or (meta.get("title") if isinstance(meta.get("title"), str) else "") or title_of(name)
#|        tid = tid or (meta.get("title_id") if isinstance(meta.get("title_id"), str) else "")
#|        kind = kind or (meta.get("kind") if meta.get("kind") in KINDS else "") or a.kind
#|        if tid and not TID.match(tid):
#|            print("    title_id %r isn't 8 hex digits: left out" % tid)
#|            tid = ""
#|            problems += 1
#|        if kind not in KINDS:
#|            print("    kind %r unknown: using %s" % (kind, a.kind))
#|            kind = a.kind
#|        it = {"title": title[:128]}
#|        if tid:
#|            it["title_id"] = tid.upper()
#|        if kind != "game":
#|            it["kind"] = kind
#|        it["archive_url"] = url_encode(url)          # 2.11
#|        it["archive_format"] = fmt_of(name)
#|        it["size"] = size
#|        it["sha256"] = sha or ""
#|        it["boxart_url"] = ""
#|        if needs_auth:
#|            it["requires_auth"] = True
#|        if m and int(m.group(2)) == 1:
#|            it["_part_base"] = m.group(1).lower()
#|            it["_parts_total"] = size
#|        items.append(it)
#|        bits = ["%s bytes" % format(size, ","), "Range ok" if range_ok else "NO Range (no resume, one connection)",
#|                "sha256 from %s" % where if sha else "no sha256"]
#|        if note:
#|            bits.append(note)
#|        if final != url:
#|            bits.append("redirects to %s" % urllib.parse.urlsplit(final).netloc)
#|        print("    " + ", ".join(bits))
#|        if not tid and kind == "game":
#|            print("    (no title_id: Artemis reads it from default.xex after the download)")
#|    cat = {"format": "artemis.catalog/1"}
#|    if a.catalog_id:
#|        cat["catalog_id"] = a.catalog_id
#|    if a.name:
#|        cat["name"] = a.name
#|    cat["generated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
#|    for it in items:
#|        if it.pop("_part_base", None) is not None:
#|            total = it.pop("_parts_total")
#|            if it.get("archive_parts"):
#|                print("  %s: %d volumes, %s bytes in all" % (it["title"], 1 + len(it["archive_parts"]), format(total, ",")))
#|        it.pop("_parts_total", None)
#|    cat["items"] = items
#|    with open(a.output, "w", encoding="utf-8", newline="\n") as f:
#|        json.dump(cat, f, indent=2, ensure_ascii=False)
#|        f.write("\n")
#|    print("Wrote %s: %d item%s%s." % (a.output, len(items), "" if len(items) == 1 else "s",
#|                                     ", %d line%s skipped or with problems" % (problems, "" if problems == 1 else "s") if problems else ""))
#|    return 0 if items else 1
#|
#|
#|# ------------------------------------------------------------------ 2.0: the Live Catalog
#|LIVE_FIELDS = {   # field: (type, required) - the order catalog.json gets them in
#|    "id": ("id", True), "title": ("str128", True), "section": ("section", True), "kind": ("kind", False),
#|    "category": ("str48", False), "collection": ("str32", False), "region": ("str16", False),            # 2.14
#|    "languages": ("str96", False), "copy_group": ("id", False), "bestseller_rank": ("rank", False),        # 2.14
#|    "bestseller_list": ("str16", False),                                                                   # 2.14
#|    "shelf": ("shelf", False),                                                                             # 2.15
#|    "featured_rank": ("rank", False), "weekly_downloads": ("count", False),
#|    "likes": ("count", False), "added_date": ("date", False), "version": ("str32", False),
#|    "description": ("str4096", False), "changelog": ("lines", False), "title_id": ("hex8", False),
#|    "media_id": ("hex8", False), "works_with": ("list", False), "needs_title_id": ("hex8", False),
#|    "needs_tu": ("count", False), "package_type": ("format", True), "archive_url": ("url", True),
#|    "archive_parts": ("urls", False), "size_bytes": ("count", False), "uncompressed_size": ("count", False),
#|    "sha256": ("sha", False), "sha1": ("sha1", False), "base_version": ("hex8", False), "tu_file": ("fatx", False),
#|    "requires_auth": ("bool", False), "install_path": ("str128", False),
#|    "platform": ("platform", False), "screenshots": ("urls", False), "boxart_url": ("str1024", False),
#|    "banner_url": ("str1024", False),
#|    "cover_hd_url": ("str1024", False), "cover_placeholder": ("bool", False), "art_by": ("str64", False),   # 2.7
#|}
#|SECTIONS = ("ports", "og_xbox", "xbox360", "homebrew")
#|SECTION_ALIAS = {"xbox_360": "xbox360", "360": "xbox360", "x360": "xbox360", "xbox360": "xbox360",   # 2.4: other spellings
#|                 "original_xbox": "og_xbox", "og_xbox": "og_xbox", "ogxbox": "og_xbox", "og": "og_xbox", "xbox1": "og_xbox",
#|                 "xbox_1": "og_xbox", "xbox": "og_xbox", "classic": "og_xbox", "xbox_classic": "og_xbox",
#|                 "port": "ports", "ports": "ports", "homebrew": "homebrew"}
#|COVER_SECTIONS = ("xbox360", "og_xbox")   # 2.4: sections whose title IDs are the games' own (XboxUnity has their covers)
#|FORMATS = ("god", "zip", "7z", "rar", "iso", "raw", "raw_tu", "port")
#|FATX_NAME = re.compile(r"^[A-Za-z0-9 !#$%&'()\-.@\[\]^_`{}~]{1,42}$")
#|ID_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
#|DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
#|HASH_ZEROS = re.compile(r"^\s*0+\s*$")     # 2.9: a sha256 / sha1 placeholder ("0000..."): not checked
#|IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
#|COMMUNITY = "community_art"              # 2.7
#|HD_COVER_H = 600                         # 2.7: art/hd front covers (whole case wraps: 900x600, Aurora's size)
#|COVER = (240, 340)
#|BANNER = (960, 540)
#|SHOT = (1920, 1080)
#|MAX_SHOTS = 8
#|
#|
#|def live_check(e, fname):
#|    """-> (clean entry, [problems], [warnings])"""
#|    out, bad, warn = {}, [], []
#|    for k in e:
#|        if k.startswith("_"):
#|            continue
#|        if k not in LIVE_FIELDS:
#|            if k in ("auth", "cookie", "cookies", "password", "token", "authorization", "credentials"):
#|                bad.append("%s: logins never go in the catalog (they live in Hdd1:\\Artemis360\\auth.cfg on the console)" % k)
#|            elif k in ("archive_format", "size"):
#|                bad.append("%s: use %s in a Live Catalog entry" % (k, "package_type" if k == "archive_format" else "size_bytes"))
#|            else:
#|                warn.append("%s: not a catalog field, left out" % k)
#|    for k, (t, req) in LIVE_FIELDS.items():
#|        if k not in e or e[k] is None or e[k] == "" or e[k] == []:
#|            if req:
#|                bad.append("%s: missing" % k)
#|            continue
#|        v = e[k]
#|        ok = True
#|        if t == "id":
#|            ok = isinstance(v, str) and bool(ID_RE.match(v))
#|        elif t.startswith("str"):
#|            if k in URL_FIELDS and isinstance(v, str):   # 2.11: boxart_url / banner_url / cover_hd_url: links too
#|                v = url_encode(v)
#|            ok = isinstance(v, str) and len(v.encode("utf-8")) <= int(t[3:])
#|        elif t == "section":
#|            if isinstance(v, str):                    # 2.4: "original_xbox", "xbox_360", "Original Xbox" ... -> og_xbox / xbox360
#|                v = SECTION_ALIAS.get(re.sub(r"[\s-]+", "_", v.strip().lower()), v)
#|            ok = v in SECTIONS
#|        elif t == "kind":
#|            ok = v in KINDS
#|        elif t == "platform":
#|            ok = v in ("xbox360", "xbox")
#|        elif t == "format":
#|            if v == "title_update":                   # 2.2: the same as raw_tu
#|                v = "raw_tu"
#|            ok = v in FORMATS
#|        elif t == "sha1":
#|            if isinstance(v, str) and HASH_ZEROS.match(v):    # 2.9: "0000..." = not filled in: left out, not checked
#|                continue
#|            ok = isinstance(v, str) and bool(re.match(r"^[0-9a-fA-F]{40}$", v))
#|            if ok:
#|                v = v.upper()
#|        elif t == "fatx":
#|            ok = isinstance(v, str) and bool(FATX_NAME.match(v)) and v not in (".", "..") and not v.endswith((" ", "."))
#|        elif t == "rank":
#|            ok = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10
#|        elif t == "shelf":                           # 2.15: "E1 T1" - letter (# or A-Z) + place 1-10
#|            ok = isinstance(v, str) and bool(re.match(r"^(?:[#A-Z](?:10|[1-9]))(?: [#A-Z](?:10|[1-9]))*$", v))
#|        elif t == "count":
#|            ok = isinstance(v, int) and not isinstance(v, bool) and v >= 0
#|        elif t == "bool":
#|            ok = isinstance(v, bool)
#|        elif t == "date":
#|            m = DATE_RE.match(v) if isinstance(v, str) else None
#|            ok = bool(m) and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31
#|        elif t == "hex8":
#|            ok = isinstance(v, str) and bool(TID.match(v))
#|            if ok:
#|                v = v.upper()
#|        elif t == "sha":
#|            if isinstance(v, str) and HASH_ZEROS.match(v):    # 2.9: "0000..." = not filled in: left out, not checked
#|                continue
#|            ok = isinstance(v, str) and bool(re.match(r"^[0-9a-fA-F]{64}$", v))
#|            if ok:
#|                v = v.lower()
#|        elif t == "lines":
#|            ok = isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))
#|            if ok and isinstance(v, str):
#|                v = [x for x in v.splitlines()]
#|            if ok:
#|                v = [x.strip() for x in v if x.strip()]
#|                ok = len("\n".join(v).encode("utf-8")) <= 4096
#|        elif t == "list":
#|            ok = isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))
#|            if ok and isinstance(v, str):
#|                v = [v]
#|            ok = ok and len(", ".join(v).encode("utf-8")) <= 160
#|        elif t == "url":
#|            u = urllib.parse.urlsplit(v) if isinstance(v, str) else None
#|            ok = bool(u and u.scheme in ("http", "https") and u.netloc)
#|            if ok:
#|                v = url_encode(v)                     # 2.11: UTF-8 percent-encoded, %XX never doubled
#|        elif t == "urls":
#|            ok = isinstance(v, list) and all(isinstance(x, str) and x for x in v)
#|            if ok:
#|                v = [url_encode(x) for x in v]
#|        if not ok:
#|            bad.append("%s: %r isn't valid (%s)" % (k, v, {"id": "a-z 0-9 . _ -, up to 64", "rank": "a whole number 0-10",
#|                       "count": "a whole number", "date": "YYYY-MM-DD", "hex8": "8 hex digits", "sha": "64 hex digits",
#|                       "url": "an absolute http(s) link", "format": "/".join(FORMATS), "section": "/".join(SECTIONS),
#|                       "sha1": "40 hex digits", "fatx": "a file name the console can use (42 characters at most)"}.get(t, t)))
#|            continue
#|        out[k] = v
#|    if out.get("id") and os.path.splitext(fname)[0] != out["id"]:
#|        warn.append("the file is %s but the id is %s (fine, but easy to mix up)" % (fname, out["id"]))
#|    kind = out.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(out.get("section"), "game")
#|    if out.get("package_type") == "raw" and kind == "title_update":
#|        out["package_type"] = "raw_tu"
#|    if out.get("package_type") == "raw_tu":           # 2.2: one title update file, installed by the store itself
#|        if out.get("kind") not in (None, "title_update"):
#|            bad.append("package_type raw_tu: only for kind title_update")
#|        kind = out["kind"] = "title_update"
#|        if "tu_file" not in out:
#|            warn.append("no tu_file: the console names it tu<version>_00000000 (fine for most; cache updates named TU_... need their name)")
#|        if out.pop("install_path", None):
#|            warn.append("install_path: a raw_tu goes to its game's 000B0000 folder (or Hdd1:\\Cache), left out")
#|    elif "tu_file" in out:
#|        warn.append("tu_file: only used by package_type raw_tu, left out")
#|        out.pop("tu_file")
#|    if kind not in ("game", "homebrew") and "title_id" not in out:
#|        bad.append("title_id: required for a %s" % kind)
#|    if "sha256" not in out and "sha1" not in out:      # 2.9: optional for every kind (ports and patches too)
#|        warn.append("no sha256 or sha1: the download can't be checked")
#|    if "size_bytes" not in out:
#|        warn.append("no size_bytes: the free-space check before a download is skipped for it")
#|    if "needs_tu" in out and "needs_title_id" not in out:
#|        bad.append("needs_tu: needs needs_title_id too")
#|    if "added_date" not in out:
#|        warn.append("no added_date: it sorts last under Newest added")
#|    return out, bad, warn
#|
#|
#|def live_art_index(raw):
#|    """2.3: every id's pictures in raw_art, from one listing -> {id: live_art_files(...)}"""
#|    idx = {}
#|    if os.path.isdir(raw):
#|        for n in os.listdir(raw):
#|            m = re.match(r"^(.+?)[_-](cover|boxart|box|banner|hero|shot|screenshot)(\d*)$", os.path.splitext(n)[0], re.I)
#|            if m and os.path.splitext(n)[1].lower() in IMG_EXT:
#|                idx.setdefault(m.group(1).lower(), None)
#|    return {i: live_art_files(raw, i) for i in idx}
#|
#|
#|def live_art_files(raw, iid):
#|    """-> {"cover": path, "banner": path, "shots": [paths in order]}"""
#|    found = {"cover": None, "banner": None, "shots": []}
#|    if not os.path.isdir(raw):
#|        return found
#|    shots = []
#|    for n in sorted(os.listdir(raw)):
#|        b, x = os.path.splitext(n)
#|        if x.lower() not in IMG_EXT:
#|            continue
#|        m = re.match(r"^(.+?)[_-](cover|boxart|box|banner|hero|shot|screenshot)(\d*)$", b, re.I)
#|        if not m or m.group(1).lower() != iid:
#|            continue
#|        what = m.group(2).lower()
#|        p = os.path.join(raw, n)
#|        if what in ("cover", "boxart", "box"):
#|            found["cover"] = found["cover"] or p
#|        elif what in ("banner", "hero"):
#|            found["banner"] = found["banner"] or p
#|        else:
#|            shots.append((int(m.group(3) or 0), n, p))
#|    found["shots"] = [p for _, _, p in sorted(shots)][:MAX_SHOTS]
#|    return found
#|
#|
#|def community_files(folder):
#|    """2.7: one community_art folder -> {"cover", "banner", "shots", "credit"}"""
#|    found = {"cover": None, "banner": None, "shots": [], "credit": None}
#|    shots = []
#|    for nm in sorted(os.listdir(folder)):
#|        p = os.path.join(folder, nm)
#|        if not os.path.isfile(p):
#|            continue
#|        b, ext = os.path.splitext(nm)
#|        if ext.lower() in IMG_EXT:
#|            m = re.match(r"^(cover|boxart|box|front|banner|hero|shot|screenshot)[_-]?(\d*)$", b, re.I)
#|            if not m:
#|                continue
#|            what = m.group(1).lower()
#|            if what in ("cover", "boxart", "box", "front"):
#|                found["cover"] = found["cover"] or p
#|            elif what in ("banner", "hero"):
#|                found["banner"] = found["banner"] or p
#|            else:
#|                shots.append((int(m.group(2) or 0), nm, p))
#|        elif nm.lower() in ("credit.txt", "credits.txt", "artist.txt"):
#|            try:
#|                with open(p, encoding="utf-8-sig", errors="replace") as f:
#|                    for line in f:
#|                        line = line.strip()
#|                        if line and not line.startswith("#"):
#|                            found["credit"] = line.encode("utf-8")[:64].decode("utf-8", "ignore").strip()
#|                            break
#|            except OSError:
#|                pass
#|    found["shots"] = [p for _, _, p in sorted(shots)][:MAX_SHOTS]
#|    return found
#|
#|
#|def community_index(repo):
#|    """2.7: every folder in community_art -> {name (lower case): community_files(...)}"""
#|    root = os.path.join(repo, COMMUNITY)
#|    idx = {}
#|    if not os.path.isdir(root):
#|        return idx
#|    for nm in sorted(os.listdir(root)):
#|        p = os.path.join(root, nm)
#|        if os.path.isdir(p) and not nm.startswith("."):
#|            f = community_files(p)
#|            if f["cover"] or f["banner"] or f["shots"]:
#|                idx[nm.lower()] = f
#|    return idx
#|
#|
#|def same_file(a, b):
#|    try:
#|        if os.path.getsize(a) != os.path.getsize(b):
#|            return False
#|        with open(a, "rb") as fa, open(b, "rb") as fb:
#|            return fa.read() == fb.read()
#|    except OSError:
#|        return False
#|
#|
#|def live_hd(src, dst):
#|    """2.7: the cover at full size for the console's Download Artwork: a whole case wrap (wider than 1.2:1) at
#|    900x600 (Aurora's cover size), a front cover HD_COVER_H pixels tall (never enlarged); baseline JPEG"""
#|    from PIL import Image, ImageOps
#|    with Image.open(src) as im:
#|        im = ImageOps.exif_transpose(im)
#|        if im.mode in ("RGBA", "LA", "P"):
#|            im = im.convert("RGBA")
#|            bg = Image.new("RGBA", im.size, (10, 15, 30, 255))
#|            bg.alpha_composite(im)
#|            im = bg
#|        im = im.convert("RGB")
#|        w, h = im.size
#|        if w > h * 1.2:
#|            im = im.resize((900, 600), Image.LANCZOS)
#|        elif h > HD_COVER_H:
#|            im = im.resize((max(1, round(w * HD_COVER_H / h)), HD_COVER_H), Image.LANCZOS)
#|        os.makedirs(os.path.dirname(dst), exist_ok=True)
#|        im.save(dst, "JPEG", quality=90, progressive=False, optimize=True, subsampling="4:2:0")
#|    return os.path.getsize(dst)
#|
#|
#|def live_picture(src, dst, size):
#|    """center-crop to the shape, resize, save as a baseline (not progressive) JPEG; -> bytes written"""
#|    from PIL import Image
#|    with Image.open(src) as im:
#|        return live_save(im, dst, size)
#|
#|
#|def live_save(im, dst, size):
#|    from PIL import Image, ImageOps
#|    if True:
#|        im = ImageOps.exif_transpose(im)
#|        if im.mode in ("RGBA", "LA", "P"):
#|            im = im.convert("RGBA")
#|            bg = Image.new("RGBA", im.size, (10, 15, 30, 255))
#|            bg.alpha_composite(im)
#|            im = bg
#|        im = im.convert("RGB")
#|        w, h = im.size
#|        tw_, th_ = size
#|        if size == COVER and w > h * 1.2:      # a full case wrap (back | spine | front): the front is the right 129 of 273 mm
#|            fw = min(w, int(round(h * 129.0 / 183.0)))
#|            im = im.crop((w - fw, 0, w, h))
#|            w, h = im.size
#|        if w * th_ > tw_ * h:               # too wide: crop the sides
#|            nw = h * tw_ // th_
#|            im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
#|        else:                                # too tall: crop top and bottom
#|            nh = w * th_ // tw_
#|            im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
#|        im = im.resize(size, Image.LANCZOS)
#|        os.makedirs(os.path.dirname(dst), exist_ok=True)
#|        im.save(dst, "JPEG", quality=90 if size != SHOT else 88, progressive=False, optimize=True, subsampling="4:2:0")
#|    return os.path.getsize(dst)
#|
#|
#|UNITY = "http://xboxunity.net/Resources/Lib/"
#|UNITY_ASSETS = "http://assets.xboxunity.net/web/Covers/"   # 2.6: where Cover.php's pictures live: <TID>/<CoverID>/Cover.jpg
#|
#|
#|def fix_location(loc, base):
#|    """2.6: a redirect target read the way browsers read it (the WHATWG URL rules for http/https). XboxUnity's site
#|    moved to https, and Cover.php then answers with a target like "http:\\assets.xboxunity.net\\web\\..." or
#|    "http:/assets..." - fine in a browser, "no host given" in Python. Backslashes count as slashes; with a scheme other
#|    than the page's, any number of slashes may come before the host."""
#|    loc = "".join(ch for ch in loc.strip() if ch not in "\t\r\n")
#|    m = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*):(.*)$", loc)
#|    bscheme = urllib.parse.urlsplit(base).scheme.lower()
#|    if not m:
#|        return loc.replace("\\", "/") if bscheme in ("http", "https") else loc
#|    scheme, rest = m.group(1).lower(), m.group(2)
#|    if scheme not in ("http", "https"):
#|        return loc
#|    rest = rest.replace("\\", "/")
#|    if scheme == bscheme and not rest.startswith("//"):
#|        return rest                                   # same scheme, no "//": a path on the same site
#|    return scheme + "://" + rest.lstrip("/")
#|
#|
#|class FixRedirect(urllib.request.HTTPRedirectHandler):
#|    """2.6: follow XboxUnity's redirects as a browser would (see fix_location)"""
#|
#|    def http_error_302(self, req, fp, code, msg, headers):
#|        for k in ("location", "uri"):
#|            if k in headers:
#|                fixed = fix_location(headers[k], req.full_url)
#|                if fixed != headers[k]:
#|                    del headers[k]
#|                    headers[k] = fixed
#|                break
#|        return urllib.request.HTTPRedirectHandler.http_error_302(self, req, fp, code, msg, headers)
#|
#|    http_error_301 = http_error_303 = http_error_307 = http_error_302
#|
#|    def http_error_308(self, req, fp, code, msg, headers):
#|        return self.http_error_302(req, fp, code, msg, headers)
#|
#|
#|UNITY_OPENER = urllib.request.build_opener(FixRedirect)
#|
#|
#|def unity_assets_for(a):
#|    """the picture server: XboxUnity's own, or - for a stand-in given with --unity-base - the same host"""
#|    if getattr(a, "unity_assets", None):
#|        return a.unity_assets
#|    if getattr(a, "unity_base", UNITY) == UNITY:
#|        return UNITY_ASSETS
#|    return urllib.parse.urljoin(a.unity_base, "/web/Covers/")
#|
#|
#|def is_conn_error(x):
#|    """2.6: a dropped or refused connection or a timeout (worth retrying, and counted towards "XboxUnity is down"),
#|    not an address problem like "no host given" (which retrying never fixes)"""
#|    if isinstance(x, urllib.error.HTTPError):
#|        return False
#|    if isinstance(x, urllib.error.URLError):
#|        return isinstance(x.reason, OSError)
#|    return isinstance(x, OSError)
#|
#|UNITY_RETRY_DAYS = 30
#|COVER_DEADLINE = float(os.environ.get("ARTEMIS_COVER_DEADLINE", "25"))   # 2.5: seconds one cover request may take in all
#|COVER_STOP_BUILD = 3       # 2.5: failed cover lookups in a row before build.bat stops asking XboxUnity
#|COVER_STOP_PULL = 8        # 2.5: ... before pull_tus / pull_all_tus stop asking for covers
#|NONE_V = 2                 # 2.5: "no cover" records written by 2.4 and older can't be trusted (an error could be saved
#|                           #      as one), so they are asked again once
#|
#|
#|def none_fresh(c, refresh):
#|    """2.5: a "no cover on XboxUnity" record that still holds: made by 2.5 or later, under 30 days old"""
#|    import datetime
#|    if refresh or not c or c.get("result") != "none" or c.get("v", 1) < NONE_V:
#|        return False
#|    try:
#|        return (datetime.date.today() - datetime.date.fromisoformat(c.get("when", "1970-01-01"))).days < UNITY_RETRY_DAYS
#|    except ValueError:
#|        return False
#|
#|
#|def none_record():
#|    import datetime
#|    return {"result": "none", "when": datetime.date.today().isoformat(), "v": NONE_V}
#|
#|
#|def read_capped(r, limit, deadline):
#|    """2.5: a response body, at most `limit` bytes, giving up once `deadline` (time.monotonic) has passed"""
#|    out = bytearray()
#|    while len(out) < limit:
#|        if deadline and time.monotonic() > deadline:
#|            raise TimeoutError("took longer than %d s" % COVER_DEADLINE)
#|        n = min(64 << 10, limit - len(out))
#|        b = r.read1(n) if hasattr(r, "read1") else r.read(n)    # read1: whatever has arrived, so a trickle can't hold us
#|        if not b:
#|            break
#|        out += b
#|    return bytes(out)
#|
#|
#|def unity_get(url, timeout):
#|    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Referer": "http://xboxunity.net/"})
#|    with UNITY_OPENER.open(req, timeout=timeout) as r:                                   # 2.6: browser-style redirects
#|        return r.status, read_capped(r, 4 << 20, time.monotonic() + COVER_DEADLINE)      # 2.5: a whole-request limit too
#|
#|
#|def unity_cover(tid, base, timeout, assets=UNITY_ASSETS):
#|    """-> (image bytes or None, why). CoverInfo.php lists the covers; Cover.php serves one by its id.
#|    The title-ID form of Cover.php is tried last.
#|    2.5: why is "ok", "none" (XboxUnity answered properly and has no cover), "unreachable: ..." (no connection) or
#|    "error: ..." (an HTTP error, a timeout, a cover it lists that won't download) - only "none" is ever remembered."""
#|    from PIL import Image
#|    import io
#|    urls = []
#|    try:
#|        st, body = unity_get(base + "CoverInfo.php?titleid=" + tid, timeout)
#|        covers = (json.loads(body.decode("utf-8", "replace") or "{}") or {}).get("Covers") or []
#|    except urllib.error.HTTPError as x:
#|        return None, "error: CoverInfo.php answered %d" % x.code
#|    except (urllib.error.URLError, OSError) as x:
#|        return None, "unreachable: " + str(getattr(x, "reason", x))
#|    except ValueError:
#|        return None, "error: CoverInfo.php didn't answer with a cover list"
#|    covers = sorted(covers, key=lambda c: str(c.get("UploadedDate") or ""), reverse=True)
#|    covers = sorted(covers, key=lambda c: (str(c.get("Official")) != "1", -int(c.get("Rating") or 0) if str(c.get("Rating") or "0").isdigit() else 0))
#|    for c in covers[:3]:
#|        cid = str(c.get("CoverID") or "")
#|        if cid.isdigit():                         # 2.6: straight from the picture server, then Cover.php (which redirects there)
#|            urls += [assets + "%s/%s/Cover.jpg" % (tid.upper(), cid), base + "Cover.php?size=large&cid=" + cid]
#|    urls += [base + "Cover.php?tid=%s&size=large" % tid, base + "Cover.php?tid=" + tid]
#|    trouble = None
#|    for u in urls:
#|        try:
#|            st, body = unity_get(u, timeout)
#|        except urllib.error.HTTPError as x:
#|            trouble = trouble or "Cover.php answered %d" % x.code
#|            continue
#|        except (urllib.error.URLError, OSError) as x:            # timeouts included
#|            trouble = trouble or "%s: %s" % ("the picture server" if u.startswith(assets) else "Cover.php", getattr(x, "reason", x))
#|            if not is_conn_error(x) or (len(urls) > 2 and u == urls[0]):
#|                continue                                           # an address problem: the next way may work
#|            break                                                  # one slow download is enough: don't wait on the rest
#|        try:
#|            with Image.open(io.BytesIO(body)) as im:
#|                im.load()
#|                if im.size[0] >= 64 and im.size[1] >= 64:
#|                    return body, "ok"
#|        except Exception:                                          # noqa: BLE001 - not a picture (XboxUnity's "none" is empty)
#|            continue
#|    if covers:
#|        return None, "error: the cover%s CoverInfo.php lists didn't download (%s)" % ("" if len(covers) == 1 else "s", trouble or "not a picture")
#|    if trouble:
#|        return None, "error: " + trouble
#|    return None, "none"
#|
#|
#|def unity_fetch_cover(raw, iid, tid, cache, a, stats, dst=None):
#|    """one cover from XboxUnity into raw_art/<id>_cover.jpg; each title ID is asked once per build,
#|    and a title with no cover there is remembered (asked again after 30 days, or with --refresh-unity).
#|    2.5: only a proper "no cover" answer is remembered; after COVER_STOP_BUILD failed lookups in a row the build stops
#|    asking XboxUnity (nothing is remembered as missing, so the next build asks again)."""
#|    import io
#|    from PIL import Image
#|    mem = stats["mem"]
#|    if tid in mem:
#|        body = mem[tid]
#|    else:
#|        if none_fresh(cache.get(tid), a.refresh_unity):
#|            stats["none_tids"].add(tid)
#|            mem[tid] = None
#|            return False
#|        body, why = unity_cover(tid, a.unity_base, min(a.timeout, 15), unity_assets_for(a))
#|        time.sleep(0.2)                           # gently: one title at a time
#|        if body is None and why != "none":
#|            mem[tid] = None                       # not again this build - but not remembered either
#|            stats["err_row"] = stats.get("err_row", 0) + 1
#|            if why.startswith("unreachable"):
#|                stats["unreachable"] += 1
#|                stats["why"] = why
#|            elif stats["err_row"] >= COVER_STOP_BUILD:
#|                stats["unreachable"] = max(stats["unreachable"], 2)
#|                stats["why"] = why
#|                stats["errors"] = True
#|            stats["failed"] = stats.get("failed", 0) + 1
#|            return False
#|        stats["err_row"] = 0
#|        mem[tid] = body
#|        if body is None:
#|            cache[tid] = none_record()
#|            stats["none_tids"].add(tid)
#|    if body is None:
#|        return False
#|    os.makedirs(raw, exist_ok=True)
#|    dst = dst or os.path.join(raw, iid + "_cover.jpg")
#|    if body[:3] == b"\xff\xd8\xff":
#|        with open(dst, "wb") as f:
#|            f.write(body)
#|    else:
#|        with Image.open(io.BytesIO(body)) as im:
#|            im.convert("RGB").save(dst, "JPEG", quality=95, progressive=False)
#|    cache.pop(tid, None)
#|    stats["fetched"] += 1
#|    return True
#|
#|
#|SECTION_LABEL = {"ports": "PORT", "og_xbox": "ORIGINAL XBOX", "xbox360": "XBOX 360", "homebrew": "HOMEBREW"}
#|KIND_LABEL = {"port": "PORT", "patch": "PATCH", "homebrew": "HOMEBREW", "title_update": "TITLE UPDATE", "dlc": "DLC"}
#|
#|
#|def night_font(repo, bold, size):
#|    from PIL import ImageFont
#|    name = "Outfit-Bold.ttf" if bold else "Outfit-Regular.ttf"
#|    here = os.path.dirname(os.path.abspath(__file__))
#|    for d in (os.path.join(repo, "fonts"), os.path.join(here, "fonts"), os.path.join(here, "..", "app", "fonts")):
#|        p = os.path.join(d, name)
#|        if os.path.exists(p):
#|            return ImageFont.truetype(p, size)
#|    try:
#|        return ImageFont.load_default(size)
#|    except TypeError:
#|        return ImageFont.load_default()
#|
#|
#|def night_hunt_cover(repo, it):
#|    """a placeholder box art in the store's Night Hunt look: night sky, moon, mountains, the title"""
#|    import random
#|    from PIL import Image, ImageDraw
#|    W, H = 480, 680
#|    im = Image.new("RGB", (W, H))
#|    px = ImageDraw.Draw(im)
#|    for y in range(H):                            # sky: #16224A at the top to #0A0F1E at the bottom
#|        t = y / (H - 1)
#|        px.line([(0, y), (W, y)], fill=(int(22 + (10 - 22) * t), int(34 + (15 - 34) * t), int(74 + (30 - 74) * t)))
#|    rnd = random.Random(hashlib.sha256(it["id"].encode()).digest())
#|    for _ in range(26):                           # stars, the same for the same id
#|        x, y, r = rnd.randrange(12, W - 12), rnd.randrange(12, 330), rnd.choice((1, 1, 1, 2))
#|        px.ellipse([x - r, y - r, x + r, y + r], fill=(200, 208, 232))
#|    moon = Image.new("L", (W, H), 0)              # crescent: a disc minus an offset disc
#|    md = ImageDraw.Draw(moon)
#|    mx, my, mr = 352, 150, 62
#|    md.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=255)
#|    md.ellipse([mx - mr + 34, my - mr - 22, mx + mr + 34, my + mr - 22], fill=0)
#|    im.paste((94, 100, 128), (0, 0), moon)
#|    px.polygon([(0, 430), (70, 350), (130, 400), (210, 300), (300, 410), (370, 340), (480, 420), (480, 520), (0, 520)], fill=(24, 34, 66))
#|    px.polygon([(0, 470), (90, 390), (160, 450), (250, 370), (330, 455), (420, 395), (480, 440), (480, 680), (0, 680)], fill=(11, 18, 38))
#|    kind = it.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(it.get("section"), "game")
#|    label = KIND_LABEL.get(kind) or SECTION_LABEL.get(it.get("section"), "XBOX 360")
#|    f = night_font(repo, True, 19)
#|    x = 34
#|    widths = [px.textlength(ch, font=f) for ch in label]
#|    cw = int(sum(widths) + 3 * (len(label) - 1)) + 28
#|    px.rounded_rectangle([28, 30, 28 + cw, 66], radius=7, outline=(94, 234, 212), width=2, fill=(10, 15, 30))
#|    for ch, w in zip(label, widths):              # letter-spaced, like the store's chips
#|        px.text((x + 8, 37), ch, font=f, fill=(94, 234, 212))
#|        x += w + 3
#|    title = str(it.get("title") or it["id"])
#|    for size in (46, 42, 38, 34, 30, 27, 24):     # the biggest size that fits in 3 lines
#|        ft = night_font(repo, True, size)
#|        words, lines, cur = title.split(), [], ""
#|        for w in words:
#|            t = (cur + " " + w).strip()
#|            if px.textlength(t, font=ft) <= W - 64:
#|                cur = t
#|            else:
#|                if cur:
#|                    lines.append(cur)
#|                cur = w
#|        if cur:
#|            lines.append(cur)
#|        if len(lines) <= 3 and all(px.textlength(l, font=ft) <= W - 64 for l in lines):
#|            break
#|    lines = lines[:3]
#|    y = 600 - len(lines) * int(size * 1.12)
#|    for l in lines:
#|        px.text((32, y), l, font=ft, fill=(255, 255, 255))
#|        y += int(size * 1.12)
#|    px.text((32, 628), "ARTEMIS 360", font=night_font(repo, True, 16), fill=(90, 100, 128))
#|    return im
#|
#|
#|GITHUB_FILE_MAX = 100 << 20       # GitHub refuses a pushed file over 100 MiB
#|PACK_MAX_MB = 95.0                 # 2.13: art_pack.zip stops here, some room under GitHub's limit
#|
#|
#|def pack_pick(art, items, cap):
#|    """2.13: the pictures art_pack.zip holds, most seen first, while the stored zip stays at or under cap bytes
#|    (None: no cap). Returns (picked, left_out); left-out pictures stay in art/ and load one by one on the console."""
#|    kind = {it.get("id"): it.get("kind") for it in items}
#|
#|    def rank(e):
#|        rel = e[0]
#|        if rel.startswith("art/titles/"):
#|            return 3                                  # the games' covers title updates use (--pack-title-covers)
#|        base = rel[4:]
#|        if base.endswith("_banner.jpg"):
#|            return 0                                  # Discover's banners
#|        iid = base[:-len("_cover.jpg")] if base.endswith("_cover.jpg") else base
#|        return 2 if kind.get(iid) in ("title_update", "dlc") else 1
#|    picked, left, total = [], [], 22                  # 22: the end-of-directory record
#|    for i in sorted(range(len(art)), key=lambda k: (rank(art[k]), k)):
#|        rel, src = art[i]
#|        n = len(rel.encode("utf-8"))
#|        cost = 30 + n + os.path.getsize(src) + 46 + n  # stored entry: local header + data + central directory record
#|        if cap is None or total + cost <= cap:
#|            picked.append(art[i])
#|            total += cost
#|        else:
#|            left.append(art[i])
#|    return picked, left
#|
#|
#|def live_zip(path, files):
#|    """a zip that's byte-identical when the pictures are: sorted names, fixed dates, stored (JPEG is packed already)"""
#|    import zipfile
#|    tmp = path + ".part"
#|    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
#|        for arc, src in sorted(files):
#|            zi = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
#|            zi.compress_type = zipfile.ZIP_STORED
#|            zi.external_attr = 0o644 << 16
#|            with open(src, "rb") as f:
#|                z.writestr(zi, f.read())
#|    os.replace(tmp, path)
#|
#|
#|def sha256_file(path):
#|    h = hashlib.sha256()
#|    with open(path, "rb") as f:
#|        for b in iter(lambda: f.read(1 << 20), b""):
#|            h.update(b)
#|    return h.hexdigest()
#|
#|
#|# ------------------------------------------------------------------ 2.14: categories, region labels, best sellers
#|CATEGORIES = ("Action", "Adventure", "Horror", "Platformer", "Racing", "RPG", "Shooter", "Sports", "Tools & apps")
#|CATEGORY_ALIAS = {"rpg": "RPG", "rpgs": "RPG", "role playing": "RPG", "roleplaying": "RPG", "tools": "Tools & apps",
#|                  "apps": "Tools & apps", "tools and apps": "Tools & apps", "app": "Tools & apps", "tool": "Tools & apps",
#|                  "shooters": "Shooter", "platformers": "Platformer", "platform": "Platformer", "sport": "Sports"}
#|# the store-style labels the import tools wrote before 2.14 - not a choice anyone made, so 2.14 replaces them
#|# (the old label moves to "collection"); any other category in an entry is kept as it is
#|LEGACY_CATEGORIES = {"indie", "indie games", "arcade", "xbla", "xblig", "games", "game", "demos", "demo", "trials",
#|                     "trial", "games on demand", "god", "retail", "other", "misc", "uncategorized", "uncategorised", "none"}
#|GENRE_CACHE = ".genre_cache.json"
#|GENRES_TXT = "genres.txt"
#|REGIONS_TXT = "regions.txt"
#|WIKI_API = "https://en.wikipedia.org/w/api.php"
#|WIKI_PAGES = ("List of Xbox 360 games (A\u2013L)", "List of Xbox 360 games (M\u2013Z)")
#|WIKI_DAYS = 30                 # the Wikipedia lists are asked for again after this many days (or --refresh-genres)
#|HEADER_RETRY_DAYS = 14         # a disc header that couldn't be read is tried again after this many days
#|REGION_MAX = 16                # the store drops an item whose "region" is longer (bytes)
#|LANG_MAX = 96
#|
#|# the user's own franchise picks: before the Wikipedia genres (genres.txt and an entry's own category still win)
#|FRANCHISES = (
#|    ("Shooter", ("call of duty", "halo", "battlefield", "gears of war", "gears", "bioshock")),
#|    ("Racing", ("forza", "dirt", "burnout", "need for speed")),
#|    ("Horror", ("resident evil", "dead space", "silent hill", "alan wake")),
#|    ("Sports", ("fifa", "madden", "nba", "wwe", "skate")),
#|    ("RPG", ("skyrim", "fallout", "mass effect", "dark souls", "final fantasy")),
#|    ("Platformer", ("sonic", "rayman", "banjo", "lego")),
#|    ("Adventure", ("assassins creed", "tomb raider", "grand theft auto", "gta", "red dead")),
#|)
#|# a Wikipedia genre -> category. Order = priority when a game has several genres ("First-person shooter, survival
#|# horror" is Horror; "Action-adventure, platformer" is Platformer). A trailing * matches the start of a word.
#|GENRE_RULES = (
#|    ("Tools & apps", ("application", "utility", "media player", "non game", "app")),
#|    ("Horror", ("horror",)),
#|    ("Shooter", ("shooter", "shoot em up", "shmup", "bullet hell", "light gun", "combat flight", "flight combat",
#|                 "tank", "mecha", "gun")),
#|    ("Racing", ("racing", "racer", "driving", "kart", "vehicular combat")),
#|    ("Sports", ("sport*", "hunting", "fishing", "baseball", "basketball", "football", "soccer", "golf", "tennis",
#|                "bowling", "rugby", "boxing", "wrestling", "skateboard*", "snowboard*", "skiing", "hockey", "cricket",
#|                "olympic*", "fitness", "exercise", "billiards", "darts", "volleyball", "surfing", "cycling", "mma")),
#|    ("RPG", ("role playing", "roleplaying", "rpg", "jrpg", "dungeon crawl*", "roguelike", "mmo*")),
#|    ("Platformer", ("platform*", "metroidvania")),
#|    ("Adventure", ("adventure", "open world", "stealth", "visual novel", "point and click", "interactive movie",
#|                   "interactive fiction", "dating sim")),
#|)
#|# words in a title, for games no list knows (mostly indie games) - after the Wikipedia genres
#|TITLE_WORDS = (
#|    ("Tools & apps", ("massage", "massager", "vibrat*", "viewer", "visualizer", "visualiser", "calculator", "clock",
#|                      "timer", "stopwatch", "countdown", "screensaver", "metronome", "tuner", "browser", "slideshow",
#|                      "media player", "music player", "video player", "soundboard", "flashlight")),
#|    ("Horror", ("horror", "scary", "haunted", "haunt", "nightmare", "creepy", "terror", "zombie", "zombies",
#|                "slender", "asylum")),
#|    ("Shooter", ("shooter", "shoot", "shooting", "shootout", "sniper", "gun", "guns", "gunner", "blaster", "invaders",
#|                 "shmup", "bullet", "bullets", "fps", "gunship", "tank", "tanks")),
#|    ("Racing", ("racing", "racer", "racers", "race", "rally", "kart", "karts", "drift", "derby", "motocross",
#|                "speedway", "grand prix", "rc")),
#|    ("Sports", ("soccer", "football", "futbol", "golf", "minigolf", "mini golf", "basketball", "baseball", "tennis",
#|                "bowling", "volleyball", "hockey", "boxing", "fishing", "hunting", "skate", "skateboard*",
#|                "snowboard*", "ski", "skiing", "pool", "billiards", "darts", "cricket", "rugby", "wrestling",
#|                "ping pong", "table tennis", "sports", "sport", "fitness", "workout", "yoga", "dodgeball",
#|                "beer pong", "nfl", "nhl", "mlb", "ufc")),
#|    ("RPG", ("rpg", "jrpg", "dungeon", "dungeons", "quest", "rogue", "roguelike")),
#|    ("Platformer", ("platformer", "platform", "jump", "jumper", "jumping")),
#|    ("Adventure", ("adventure", "adventures", "explorer", "escape", "mystery", "detective", "journey", "treasure")),
#|)
#|# curated best sellers, matched by title ID (both lists checked against Wikipedia's best-selling lists, Jan 2027).
#|# Original Xbox games also count under their Xbox 360 "Xbox Originals" title ID (Splinter Cell 555308DA, Fable 4D530854).
#|BESTSELLERS = (
#|    ("Xbox 360", (
#|        (1, "Kinect Adventures!", ("4D5308ED",)),
#|        (2, "Grand Theft Auto V", ("545408A7",)),
#|        (3, "Minecraft: Xbox 360 Edition", ("584111F7", "58411437")),
#|        (4, "Call of Duty: Black Ops", ("41560855",)),
#|        (5, "Call of Duty: Modern Warfare 3", ("415608CB",)),
#|        (6, "Call of Duty: Black Ops II", ("415608C3",)),
#|        (7, "Halo 3", ("4D5307E6",)),
#|        (8, "The Elder Scrolls V: Skyrim", ("425307E6",)),
#|        (9, "Gears of War", ("4D5307D5",)),
#|        (10, "Halo: Reach", ("4D53085B",)))),
#|    ("Original Xbox", (
#|        (1, "Halo 2", ("4D530064",)),
#|        (2, "Halo: Combat Evolved", ("4D530004",)),
#|        (3, "Tom Clancy's Splinter Cell", ("5553000C", "555308DA")),
#|        (4, "Grand Theft Auto: San Andreas", ("54540082",)),
#|        (5, "Grand Theft Auto: Vice City", ("5454000F",)),
#|        (6, "Fable", ("4D53000D", "4D530854")),
#|        (7, "Project Gotham Racing", ("4D530003",)),
#|        (8, "Star Wars: Knights of the Old Republic", ("4C410003",)),
#|        (9, "Grand Theft Auto III", ("5454000E",)),
#|        (10, "Need for Speed: Underground 2", ("4541005A",)))),
#|)
#|REGION_WORDS = {   # regions.txt / Redump region names -> a short code
#|    "usa": "usa", "us": "usa", "america": "usa", "north america": "usa", "canada": "usa", "ntsc u": "usa",
#|    "ntsc": "usa", "latin america": "usa", "mexico": "usa", "brazil": "usa",
#|    "europe": "eu", "pal": "eu", "uk": "eu", "united kingdom": "eu", "germany": "eu", "france": "eu", "spain": "eu",
#|    "italy": "eu", "netherlands": "eu", "sweden": "eu", "scandinavia": "eu", "australia": "eu", "poland": "eu",
#|    "russia": "eu", "portugal": "eu", "greece": "eu", "austria": "eu", "switzerland": "eu", "belgium": "eu",
#|    "denmark": "eu", "finland": "eu", "norway": "eu", "ireland": "eu", "new zealand": "eu",
#|    "japan": "jp", "ntsc j": "jp", "asia": "asia", "taiwan": "asia", "china": "asia", "hong kong": "asia",
#|    "singapore": "asia", "korea": "kr", "south korea": "kr",
#|    "world": "world", "region free": "world", "regionfree": "world", "all": "world",
#|}
#|REGION_LABEL = {"usa": "USA \u00b7 NTSC-U", "eu": "Europe \u00b7 PAL", "jp": "Japan \u00b7 NTSC-J",
#|                "asia": "Asia \u00b7 NTSC-J", "kr": "Korea \u00b7 NTSC-J", "world": "Region Free"}
#|REGION_SHORT = {"usa": "USA", "eu": "Europe", "jp": "Japan", "asia": "Asia", "kr": "Korea"}
#|LANG_CODES = {"en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "ja": "Japanese",
#|              "ko": "Korean", "zh": "Chinese", "pt": "Portuguese", "pl": "Polish", "ru": "Russian", "nl": "Dutch",
#|              "sv": "Swedish", "no": "Norwegian", "da": "Danish", "fi": "Finnish", "cs": "Czech", "hu": "Hungarian",
#|              "tr": "Turkish", "ar": "Arabic", "el": "Greek", "he": "Hebrew"}
#|ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
#|EDITION_TAIL = re.compile(r"\s+(?:(?:game of the year|goty|complete|ultimate|special|limited|collectors|deluxe|gold|"
#|                          r"definitive|anniversary|platinum|premium|standard|enhanced|legendary)(?:\s+edition)?|"
#|                          r"edition|classics|platinum hits)$")
#|KEY_PREFIX = re.compile(r"^(?:tom clancys|sid meiers|disneys|disney pixars|disney pixar|disney|marvels|marvel|peter jacksons|"
#|                        r"james camerons|clive barkers|shaun whites|tony hawks) ")
#|JP_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]")
#|KR_SCRIPT = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
#|
#|
#|def gkey(s):
#|    """2.14: a title as a lookup key - no accents, marks or punctuation, & -> and, no leading "the"
#|    ("The Elder Scrolls V: Skyrim" and "Elder Scrolls V Skyrim" give the same key)"""
#|    import unicodedata
#|    s = unicodedata.normalize("NFKD", str(s or ""))
#|    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
#|    s = re.sub(r"[\u2122\u00ae\u00a9]|\((?:tm|r|c)\)", " ", s)
#|    s = s.replace("&", " and ").replace("'", "").replace("\u2019", "").replace("`", "")
#|    s = re.sub(r"[^0-9a-z\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+", " ", s).strip()
#|    return s[4:] if s.startswith("the ") else s
#|
#|
#|def gkeys(s):
#|    """2.14: the key, then looser ones: roman numerals as digits, no edition words at the end, no "Tom Clancy's"-style
#|    prefix - most exact first"""
#|    if "~" in str(s or ""):                          # "Crackdown ~ Riot Act": each name on its own too
#|        out = []
#|        for part in [s] + str(s).split("~"):
#|            out += [x for x in gkeys(part.replace("~", " ")) if x not in out]
#|        return out
#|    k = gkey(s)
#|    out = [k] if k else []
#|    t = k.split()
#|    r = " ".join(t[:1] + [ROMAN.get(w, w) for w in t[1:]])
#|    for x in (r, EDITION_TAIL.sub("", r), KEY_PREFIX.sub("", r), KEY_PREFIX.sub("", EDITION_TAIL.sub("", r))):
#|        x = x.strip()
#|        while True:
#|            y = EDITION_TAIL.sub("", x).strip()
#|            if y == x:
#|                break
#|            x = y
#|        if x and x not in out:
#|            out.append(x)
#|    return out
#|
#|
#|def _words_re(words):
#|    bits = []
#|    for w in words:
#|        w = gkey(w) if not w.endswith("*") else gkey(w[:-1]) + "*"
#|        if w.endswith("*"):
#|            bits.append(r"\b" + re.escape(w[:-1]).replace(r"\ ", r"\s+") + r"\w*")
#|        else:
#|            bits.append(r"\b" + re.escape(w).replace(r"\ ", r"\s+") + r"(?:s|es)?\b")
#|    return re.compile("|".join(bits))
#|
#|
#|_FRANCHISE_RE = [(c, re.compile("|".join(r"\b" + re.escape(gkey(w)).replace(r"\ ", r"\s+") + r"\b" for w in ws)))
#|                 for c, ws in FRANCHISES]
#|_GENRE_RE = [(c, _words_re(ws)) for c, ws in GENRE_RULES]
#|_TITLE_RE = [(c, _words_re(ws)) for c, ws in TITLE_WORDS]
#|
#|
#|def genre_category(genres):
#|    """2.14: Wikipedia's genre names for a game -> one of the 9 categories (Action when nothing closer fits)"""
#|    found = set()
#|    for g in genres:
#|        g = gkey(g.replace("-", " ").replace("/", " "))
#|        for c, rx in _GENRE_RE:
#|            if rx.search(g):
#|                found.add(c)
#|    for c, _ in _GENRE_RE:
#|        if c in found:
#|            return c
#|    return "Action"
#|
#|
#|def franchise_category(title):
#|    k = gkey(title)
#|    for c, rx in _FRANCHISE_RE:
#|        if rx.search(k):
#|            return c
#|    return None
#|
#|
#|def title_word_category(title):
#|    k = gkey(title)
#|    for c, rx in _TITLE_RE:
#|        if rx.search(k):
#|            return c
#|    return None
#|
#|
#|def category_name(s):
#|    """"rpg", "Tools and apps", "SHOOTER" -> the store's spelling, or None"""
#|    k = re.sub(r"\s+", " ", str(s or "").strip().lower().replace("&", "and"))
#|    for c in CATEGORIES:
#|        if k == c.lower().replace("&", "and"):
#|            return c
#|    return CATEGORY_ALIAS.get(k)
#|
#|
#|# ---- Wikipedia: the Xbox 360 game lists carry a Genre(s) column (XboxUnity has no genre field)
#|def _wiki_plain(s, br=", "):
#|    s = re.sub(r"<ref[^>]*/>", "", s)
#|    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
#|    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
#|    s = re.sub(r"<br\s*/?>", br, s, flags=re.I)
#|    s = re.sub(r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]", r"\1", s)
#|    s = re.sub(r"\[\[([^\[\]|]*)\]\]", r"\1", s)
#|
#|    def tpl(m):
#|        parts = m.group(1).split("|")
#|        name = parts[0].strip().lower()
#|        args = [p for p in parts[1:] if "=" not in p.split("|")[0]]
#|        if name in ("hlist", "flatlist", "ubl", "unbulleted list", "plainlist", "plain list"):
#|            return ", ".join(a.strip() for a in args if a.strip())
#|        if name in ("sort", "sortname", "nowrap", "nobr", "vgy", "lang", "nihongo", "nihongo2") and args:
#|            return args[-1] if name in ("sort", "sortname") else args[0] if name != "lang" else args[-1]
#|        if name == "abbr" and args:
#|            return args[0]
#|        return ""
#|    for _ in range(6):
#|        t = re.sub(r"\{\{([^{}]*)\}\}", tpl, s)
#|        if t == s:
#|            break
#|        s = t
#|    s = re.sub(r"<[^>]+>", "", s).replace("&nbsp;", " ").replace("&amp;", "&")
#|    s = s.replace("'''", "").replace("''", "")
#|    return re.sub(r"\s+", " ", s).strip(" ,")
#|
#|
#|def _wiki_cells(line):
#|    """a table line ("| a || b" / "!x | y") -> its cells' texts (attributes before a lone | dropped)"""
#|    body = line[1:]
#|    cells, cur, depth, i = [], "", 0, 0
#|    while i < len(body):
#|        two = body[i:i + 2]
#|        if two in ("[[", "{{"):
#|            depth += 1
#|            cur += two
#|            i += 2
#|            continue
#|        if two in ("]]", "}}"):
#|            depth = max(0, depth - 1)
#|            cur += two
#|            i += 2
#|            continue
#|        if depth == 0 and two in ("||", "!!"):
#|            cells.append(cur)
#|            cur = ""
#|            i += 2
#|            continue
#|        cur += body[i]
#|        i += 1
#|    cells.append(cur)
#|    out = []
#|    for c in cells:
#|        depth, cut = 0, -1
#|        for k in range(len(c)):
#|            if c[k:k + 2] in ("[[", "{{"):
#|                depth += 1
#|            elif c[k:k + 2] in ("]]", "}}"):
#|                depth = max(0, depth - 1)
#|            elif depth == 0 and c[k] == "|" and c[k:k + 2] != "||" and (k == 0 or c[k - 1] != "|"):
#|                cut = k
#|                break
#|        if cut >= 0 and "=" in c[:cut] and "[[" not in c[:cut] and "''" not in c[:cut]:
#|            c = c[cut + 1:]
#|        out.append(c)
#|    return out
#|
#|
#|def wiki_genres(text):
#|    """2.14: a Wikipedia list page's wikitext -> {title: [genre, ...]} from every table with a Title and a Genre column"""
#|    out = {}
#|    for tbl in re.findall(r"\{\|.*?\n\|\}", text, flags=re.S):
#|        rows = re.split(r"\n\|-[^\n]*", tbl)
#|        ti = gi = None
#|        for row in rows:
#|            cells = []
#|            for line in row.split("\n"):
#|                if line.startswith(("{|", "|}", "|+")):
#|                    continue
#|                if line.startswith(("|", "!")):
#|                    hdr = line.startswith("!")
#|                    cells.extend((hdr, c) for c in _wiki_cells(line))
#|                elif cells and line.strip():
#|                    cells[-1] = (cells[-1][0], cells[-1][1] + "\n" + line)
#|            if not cells:
#|                continue
#|            if gi is None:
#|                if all(h for h, _ in cells):
#|                    names = [_wiki_plain(c).lower() for _, c in cells]
#|                    t = [k for k, n in enumerate(names) if n.startswith("title")]
#|                    g = [k for k, n in enumerate(names) if n.startswith("genre")]
#|                    if t and g:
#|                        ti, gi = t[0], g[0]
#|                continue
#|            if all(h for h, _ in cells) or len(cells) <= max(ti, gi):
#|                continue
#|            title = _wiki_plain(cells[ti][1], " ")
#|            genre = _wiki_plain(cells[gi][1])
#|            if title and genre:
#|                gl = [x.strip() for x in re.split(r"\s*[,;/\n]\s*", genre) if x.strip()]
#|                out.setdefault(title, gl)
#|    return out
#|
#|
#|def wiki_fetch(page, timeout):
#|    import gzip
#|    q = urllib.parse.urlencode({"action": "parse", "page": page, "prop": "wikitext", "format": "json",
#|                                "formatversion": "2", "redirects": "1"})
#|    req = urllib.request.Request(WIKI_API + "?" + q, headers={
#|        "User-Agent": UA + " (https://github.com/VEXN0IR/Artemis360-Catalog; catalog genre lookup)",
#|        "Accept-Encoding": "gzip"})
#|    with urllib.request.urlopen(req, timeout=timeout) as r:
#|        body = r.read()
#|        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
#|            body = gzip.decompress(body)
#|    j = json.loads(body.decode("utf-8"))
#|    if "parse" not in j:
#|        raise ValueError((j.get("error") or {}).get("info") or "no page")
#|    return j["parse"]["wikitext"]
#|
#|
#|# ---- disc headers: each copy's media ID, read with two small byte-range requests from its zip
#|GOD_MEMBER = re.compile(r"(?:^|/)([0-9A-Fa-f]{8})/([0-9A-Fa-f]{8})/([^/]+)$")
#|
#|
#|class _Stopper:
#|    def __init__(self):
#|        import threading
#|        self.stop = threading.Event()
#|
#|
#|def http_range(url, start, end, timeout):
#|    """bytes start..end of url (start < 0: the last -start bytes) -> (data, the file's size or None). Only a 206
#|    answer is read: a server that ignores Range would send the whole file."""
#|    rng = "bytes=%d" % start if start < 0 else "bytes=%d-%d" % (start, end)
#|    want = -start if start < 0 else end - start + 1
#|    with request(url, headers={"Range": rng}, timeout=timeout) as r:
#|        st = r.getcode()
#|        if st != 206:
#|            raise ValueError("the server doesn't answer byte ranges (HTTP %d)" % st)
#|        cr = r.headers.get("Content-Range") or ""
#|        data = r.read(want + 16)
#|    total = cr.rsplit("/", 1)[1].strip() if "/" in cr else ""
#|    return data, (int(total) if total.isdigit() else None)
#|
#|
#|def zip_members(url, timeout):
#|    """the central directory of a remote zip (zip64 too) -> [(name, method, csize, usize, offset, flags)]"""
#|    import struct
#|    for back in (24576, 131072):                    # a GOD zip's directory is a few KiB; a long zip comment needs more
#|        tail, total = http_range(url, -back, None, timeout)
#|        if total is None:
#|            raise ValueError("the server didn't say how big the file is")
#|        i = tail.rfind(b"PK\x05\x06")
#|        if (i >= 0 and i + 22 <= len(tail)) or len(tail) >= total:
#|            break
#|    base = total - len(tail)
#|    if i < 0 or i + 22 > len(tail):
#|        raise ValueError("not a zip (no end record in its last 128 KiB)")
#|    n_total, cd_size, cd_off = struct.unpack("<HII", tail[i + 10:i + 20])
#|    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or n_total == 0xFFFF:
#|        j = tail.rfind(b"PK\x06\x07", 0, i)
#|        if j < 0:
#|            raise ValueError("a zip64 zip without its locator")
#|        z64 = struct.unpack("<Q", tail[j + 8:j + 16])[0]
#|        rec = tail[z64 - base:z64 - base + 56] if z64 >= base else http_range(url, z64, z64 + 55, timeout)[0]
#|        if rec[:4] != b"PK\x06\x06":
#|            raise ValueError("a zip64 zip without its end record")
#|        n_total, cd_size, cd_off = struct.unpack("<QQQ", rec[32:56])
#|    if cd_size > (8 << 20):
#|        raise ValueError("the zip's directory is %d bytes" % cd_size)
#|    cd = tail[cd_off - base:cd_off - base + cd_size] if cd_off >= base else http_range(url, cd_off, cd_off + cd_size - 1, timeout)[0]
#|    out, p = [], 0
#|    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
#|        (flags, method, csize, usize, nlen, elen, clen, loff) = (
#|            struct.unpack("<H", cd[p + 8:p + 10])[0], struct.unpack("<H", cd[p + 10:p + 12])[0],
#|            struct.unpack("<I", cd[p + 20:p + 24])[0], struct.unpack("<I", cd[p + 24:p + 28])[0],
#|            struct.unpack("<H", cd[p + 28:p + 30])[0], struct.unpack("<H", cd[p + 30:p + 32])[0],
#|            struct.unpack("<H", cd[p + 32:p + 34])[0], struct.unpack("<I", cd[p + 42:p + 46])[0])
#|        name = cd[p + 46:p + 46 + nlen]
#|        extra = cd[p + 46 + nlen:p + 46 + nlen + elen]
#|        if 0xFFFFFFFF in (csize, usize, loff):
#|            q = 0
#|            while q + 4 <= len(extra):
#|                hid, hlen = struct.unpack("<HH", extra[q:q + 4])
#|                if hid == 1:
#|                    body, k = extra[q + 4:q + 4 + hlen], 0
#|                    if usize == 0xFFFFFFFF:
#|                        usize, k = struct.unpack("<Q", body[k:k + 8])[0], k + 8
#|                    if csize == 0xFFFFFFFF:
#|                        csize, k = struct.unpack("<Q", body[k:k + 8])[0], k + 8
#|                    if loff == 0xFFFFFFFF:
#|                        loff, k = struct.unpack("<Q", body[k:k + 8])[0], k + 8
#|                    break
#|                q += 4 + hlen
#|        out.append((name.decode("utf-8" if flags & 0x800 else "cp437", "replace"), method, csize, usize, loff, flags))
#|        p += 46 + nlen + elen + clen
#|    return out
#|
#|
#|def read_disc_header(url, timeout):
#|    """2.14: a GOD / Xbox Originals / arcade zip's package header -> {media_id, version, base_version, disc, discs,
#|    type, title_id, name}. Raises ValueError with a plain reason when it can't."""
#|    import struct, zlib
#|    mem = zip_members(url, timeout)
#|    cand = []
#|    for name, method, csize, usize, loff, flags in mem:
#|        m = GOD_MEMBER.search(name.replace("\\", "/"))
#|        if m and ".data/" not in name.lower().replace("\\", "/") and 0x400 <= usize <= 0x100000:
#|            pref = {"00007000": 0, "00005000": 1, "000D0000": 2}.get(m.group(2).upper(), 3)
#|            cand.append((pref, name, method, csize, usize, loff, flags))
#|    if not cand:
#|        raise ValueError("no package header in the zip (not a Games on Demand / arcade layout)")
#|    cand.sort()
#|    _, name, method, csize, usize, loff, flags = cand[0]
#|    if flags & 1:
#|        raise ValueError("the zip is password-protected")
#|    if method not in (0, 8):
#|        raise ValueError("the header is packed with zip method %d (only stored and deflate are read)" % method)
#|    want = min(csize, 0x1000 if method == 0 else 0x2000)   # only the start is needed (the fields end at 0x491)
#|    b = http_range(url, loff, loff + 30 + 1024 + want - 1, timeout)[0]
#|    if b[:4] != b"PK\x03\x04":
#|        raise ValueError("the zip's local header isn't where its directory says")
#|    nlen, elen = struct.unpack("<HH", b[26:30])
#|    data = b[30 + nlen + elen:30 + nlen + elen + want]
#|    if len(data) < want:
#|        data = http_range(url, loff + 30 + nlen + elen, loff + 30 + nlen + elen + want - 1, timeout)[0][:want]
#|    raw = data if method == 0 else zlib.decompressobj(-15).decompress(data, 0x2000)
#|    if len(raw) < TU_HDR and want < csize:          # packed so tightly the first 8 KiB wasn't enough
#|        data = http_range(url, loff + 30 + nlen + elen, loff + 30 + nlen + elen + csize - 1, timeout)[0][:csize]
#|        raw = data if method == 0 else zlib.decompressobj(-15).decompress(data, 0x2000)
#|    h = tu_header(raw[:TU_HDR] if len(raw) >= TU_HDR else raw)
#|    if not h:
#|        raise ValueError("the header isn't an Xbox package (no LIVE/PIRS/CON)")
#|    return {"media_id": h["media_id"], "version": h["version"], "base_version": h["base_version"],
#|            "title_id": h["title_id"], "type": "%08X" % h["content_type"], "disc": raw[0x366], "discs": raw[0x367],
#|            "name": h["name"][:80]}
#|
#|
#|# ---- 2.16: the region a copy's game was made for - the game region mask in its default.xex, read from the GOD
#|# package inside the zip by byte ranges (the GOD layout is Artemis Convert's, the one the console installs)
#|GDF_MAGIC = b"MICROSOFT*XBOX*MEDIA"
#|GOD_BLOCKS_PER_PART, GOD_BLOCKS_PER_SUB, GOD_SUB_SIZE = 0xA1C4, 0xCC, 0xCD000
#|XEX_EXEC_INFO = 0x00040006
#|
#|
#|class ZipEntryReader:
#|    """one member of a remote zip: stored members by byte ranges (64 KiB blocks, cached), deflate-packed ones
#|    inflated from their start - up to `budget` bytes fetched in all (raises ValueError past it)"""
#|    def __init__(self, url, member, timeout, budget):
#|        name, self.method, self.csize, self.usize, self.loff, flags = member
#|        if flags & 1:
#|            raise ValueError("the zip is password-protected")
#|        if self.method not in (0, 8):
#|            raise ValueError("%s is packed with zip method %d (only stored and deflate are read)" % (name.rsplit("/", 1)[-1], self.method))
#|        self.url, self.timeout, self.budget, self.name = url, timeout, budget, name
#|        self.data_off, self.cache, self.fetched = None, {}, 0
#|        self.z = None
#|
#|    def _get(self, lo, hi):
#|        self.fetched += hi - lo + 1
#|        if self.fetched > self.budget:
#|            raise ValueError("default.xex is further into %s than the %d MiB read for it (%s)" % (
#|                self.name.rsplit("/", 1)[-1], self.budget >> 20, "Deflate-packed" if self.method == 8 else "stored"))
#|        return http_range(self.url, lo, hi, self.timeout)[0]
#|
#|    def _begin(self):
#|        import struct
#|        if self.data_off is None:
#|            b = self._get(self.loff, self.loff + 30 + 1023)
#|            if b[:4] != b"PK\x03\x04":
#|                raise ValueError("the zip's local header isn't where its directory says")
#|            nlen, elen = struct.unpack("<HH", b[26:30])
#|            self.data_off = self.loff + 30 + nlen + elen
#|
#|    def _inflate_reset(self):
#|        import zlib
#|        self.z, self.zin, self.upos, self.win, self.win_start = zlib.decompressobj(-15), 0, 0, b"", 0
#|
#|    def read(self, off, n):
#|        if off < 0 or n < 0 or off + n > self.usize:
#|            raise ValueError("a read past the end of %s (%d bytes)" % (self.name.rsplit("/", 1)[-1], self.usize))
#|        self._begin()
#|        out = bytearray()
#|        if self.method == 0:
#|            while n:
#|                blk = off >> 16
#|                if blk not in self.cache:
#|                    lo = self.data_off + (blk << 16)
#|                    self.cache[blk] = self._get(lo, min(self.data_off + self.csize, lo + 0x10000) - 1)
#|                d, at = self.cache[blk], off & 0xFFFF
#|                take = min(n, len(d) - at)
#|                if take <= 0:
#|                    raise ValueError("the server sent less than asked")
#|                out += d[at:at + take]
#|                off += take
#|                n -= take
#|            return bytes(out)
#|        if self.z is None or off < self.win_start:            # inflate again from the start
#|            self._inflate_reset()
#|        while self.upos < off + n:
#|            if self.zin >= self.csize:
#|                raise ValueError("%s ends early" % self.name.rsplit("/", 1)[-1])
#|            k = min(1 << 20, self.csize - self.zin)
#|            data = self.z.decompress(self._get(self.data_off + self.zin, self.data_off + self.zin + k - 1))
#|            self.zin += k
#|            self.win += data
#|            self.upos += len(data)
#|            if len(self.win) > (8 << 20):                     # keep the last 8 MiB
#|                cut = len(self.win) - (4 << 20)
#|                self.win, self.win_start = self.win[cut:], self.win_start + cut
#|        return self.win[off - self.win_start:off - self.win_start + n]
#|
#|
#|class GodImage:
#|    """a GOD package's disc image (the game partition) read through its DataNNNN parts"""
#|    def __init__(self, parts):
#|        self.parts, self.shift = parts, 0
#|
#|    def read(self, off, n):
#|        out = bytearray()
#|        if off < self.shift:                                   # before an enhanced layout's first block: zeros
#|            z = min(n, self.shift - off)
#|            out += b"\0" * z
#|            off, n = off + z, n - z
#|        off -= self.shift
#|        while n:
#|            block, within = off >> 12, off & 0xFFF
#|            part, bi = divmod(block, GOD_BLOCKS_PER_PART)
#|            sub, b = divmod(bi, GOD_BLOCKS_PER_SUB)
#|            if part >= len(self.parts):
#|                raise ValueError("the disc image is shorter than its folder tables say")
#|            take = min(n, (GOD_BLOCKS_PER_SUB - b) * 0x1000 - within)
#|            out += self.parts[part].read(0x1000 + sub * GOD_SUB_SIZE + 0x1000 + b * 0x1000 + within, take)
#|            off += take
#|            n -= take
#|        return bytes(out)
#|
#|
#|def gdf_find(img, want=b"default.xex"):
#|    """-> (sector, size) of a file in the image's root folder, or None"""
#|    import struct
#|    vd = img.read(0x10000, 0x20)
#|    root, rsize = struct.unpack("<II", vd[0x14:0x1C])
#|    if not root or not rsize or rsize > (4 << 20):
#|        raise ValueError("the disc's root folder table is odd (sector %d, %d bytes)" % (root, rsize))
#|    t = img.read(root * 0x800, rsize)
#|    stack, seen = [0], set()
#|    while stack:
#|        o = stack.pop()
#|        if o in seen or o + 14 > len(t):
#|            continue
#|        seen.add(o)
#|        left, right, sec, size = struct.unpack("<HHII", t[o:o + 12])
#|        nlen = t[o + 13]
#|        if left == 0xFFFF and right == 0xFFFF and sec == 0xFFFFFFFF:
#|            continue
#|        if t[o + 14:o + 14 + nlen].lower() == want:
#|            return sec, size
#|        for c in (left, right):
#|            if c and c != 0xFFFF:
#|                stack.append(c * 4)
#|    return None
#|
#|
#|def xex_region_codes(mask):
#|    """the XEX game region mask -> region codes ('world' for all)"""
#|    if mask == 0xFFFFFFFF or (mask & 0x00FFFFFF) == 0x00FFFFFF:
#|        return ["world"]
#|    out = []
#|    if mask & 0x000000FF:
#|        out.append("usa")
#|    if mask & 0x00FF0000:
#|        out.append("eu")
#|    if mask & 0x0000FF00:
#|        out.append("jp" if mask & 0x00000100 else "asia")
#|    return out
#|
#|
#|def read_xex_region(url, timeout, budget):
#|    """2.16: a GOD zip -> {xex_region (8 hex digits), xex_title_id, xex_media_id}. Raises ValueError with a plain
#|    reason when it can't (not a GOD zip, a method it can't read, default.xex too far in a Deflate zip ...)."""
#|    import struct
#|    mem = zip_members(url, timeout)
#|    heads = []
#|    for m in mem:
#|        g = GOD_MEMBER.search(m[0].replace("\\", "/"))
#|        if g and ".data/" not in m[0].lower().replace("\\", "/") and 0x400 <= m[3] <= 0x100000 and g.group(2).upper() == "00007000":
#|            heads.append(m)
#|    if not heads:
#|        raise ValueError("no Games on Demand package in the zip")
#|    head = sorted(heads, key=lambda m: m[0])[0]
#|    hr = ZipEntryReader(url, head, timeout, 1 << 20)
#|    raw = hr.read(0, min(head[3], 0x1000))
#|    if raw[:4] not in (b"LIVE", b"PIRS", b"CON "):
#|        raise ValueError("the package header isn't an Xbox package")
#|    god_tid = "%08X" % struct.unpack(">I", raw[0x360:0x364])[0]
#|    features, nparts = raw[0x391], struct.unpack(">I", raw[0x39D:0x3A1])[0]
#|    base = head[0].replace("\\", "/") + ".data/"
#|    parts = {}
#|    for m in mem:
#|        nm = m[0].replace("\\", "/")
#|        if nm.lower().startswith(base.lower()):
#|            leaf = nm[len(base):]
#|            if re.match(r"^Data\d{4}$", leaf, re.I):
#|                parts[int(leaf[4:])] = m
#|    if not parts or 0 not in parts:
#|        raise ValueError("the GOD package's data parts aren't in the zip")
#|    n = max(parts) + 1
#|    if nparts and nparts != n:
#|        n = min(n, nparts)
#|    readers = []
#|    for i in range(n):
#|        if i not in parts:
#|            raise ValueError("GOD part Data%04d is missing from the zip" % i)
#|        readers.append(ZipEntryReader(url, parts[i], timeout, budget))
#|    img = GodImage(readers)
#|    for shift in ((0x10000, 0) if features & 0x40 else (0, 0x10000)):   # 0x40: the enhanced layout starts at the GDF header
#|        img.shift = shift
#|        if img.read(0x10000, 20) == GDF_MAGIC:
#|            break
#|    else:
#|        raise ValueError("no disc file system in the GOD package (GDF header not found)")
#|    hit = gdf_find(img)
#|    if not hit:
#|        raise ValueError("no default.xex in the disc's root folder")
#|    sec, size = hit
#|    xo = sec * 0x800
#|    h = img.read(xo, 0x18)
#|    if h[:4] != b"XEX2":
#|        raise ValueError("default.xex isn't an XEX2 file")
#|    sec_off, nopt = struct.unpack(">II", h[0x10:0x18])
#|    if not (0x18 <= sec_off < min(size, 0x100000) - 0x180) or nopt > 64:
#|        raise ValueError("default.xex's header is odd")
#|    opts = img.read(xo + 0x18, nopt * 8)
#|    x_tid = x_media = None
#|    for k in range(nopt):
#|        key, val = struct.unpack(">II", opts[k * 8:k * 8 + 8])
#|        if key == XEX_EXEC_INFO and val + 0x18 <= size:
#|            ex = img.read(xo + val, 0x18)
#|            x_media, x_tid = "%08X" % struct.unpack(">I", ex[0:4])[0], "%08X" % struct.unpack(">I", ex[12:16])[0]
#|    if x_tid and god_tid not in ("00000000", x_tid):
#|        raise ValueError("default.xex is title %s but the package says %s" % (x_tid, god_tid))
#|    mask = struct.unpack(">I", img.read(xo + sec_off + 0x178, 4))[0]
#|    return {"xex_region": "%08X" % mask, "xex_title_id": x_tid or god_tid, "xex_media_id": x_media,
#|            "xex_read": sum(r.fetched for r in readers) + hr.fetched}
#|
#|
#|# 2.16: region markers in a download's file name - only in brackets, or standing alone between separators in
#|# upper case (never a title's own words: "Call of Duty World at War" has no region)
#|NAME_REGION_BRACKET = re.compile(r"[\(\[]([^\)\]]{1,40})[\)\]]")
#|NAME_REGION_ALONE = re.compile(r"(?:^|[_\-. ])(USA|NTSC-U|NTSCU|NTSC_U|PAL|EUR|EU|JPN|JAP|NTSC-J|NTSCJ|NTSC_J|KOR|RF|REGION-?FREE)(?=$|[_\-. ])")
#|NAME_SHORT = {"u": "usa", "us": "usa", "usa": "usa", "ntscu": "usa", "ntsc-u": "usa", "ntsc u": "usa", "e": "eu", "eu": "eu", "eur": "eu",
#|              "pal": "eu", "europe": "eu", "j": "jp", "jp": "jp", "jpn": "jp", "jap": "jp", "japan": "jp", "ntscj": "jp",
#|              "ntsc-j": "jp", "ntsc j": "jp", "k": "kr", "kor": "kr", "korea": "kr", "asia": "asia", "world": "world",
#|              "rf": "world", "region free": "world", "region-free": "world", "regionfree": "world", "w": "world"}
#|
#|
#|def name_region(url):
#|    """2.16: a download's file name -> region codes from its markers, or []"""
#|    leaf = urllib.parse.unquote((url or "").split("?", 1)[0].rsplit("/", 1)[-1])
#|    leaf = re.sub(r"\.(zip|7z|rar|iso|god)$", "", leaf, flags=re.I)
#|    codes = []
#|    for grp in NAME_REGION_BRACKET.findall(leaf):
#|        parts = [p.strip().lower() for p in re.split(r"[,/+&]", grp)]
#|        got = [NAME_SHORT.get(p) or REGION_WORDS.get(p) for p in parts]
#|        if parts and all(got):                          # "(USA, Europe)" yes; "(Avatar Edition)" no
#|            codes += [c for c in got if c not in codes]
#|    for tok in NAME_REGION_ALONE.findall(leaf):
#|        c = NAME_SHORT.get(tok.lower().replace("_", "-"))
#|        if c and c not in codes:
#|            codes.append(c)
#|    return codes
#|
#|
#|# ---- local files: genres.txt, regions.txt, a Redump DAT
#|def read_pairs(path):
#|    """'key = value' lines ('#' starts a comment) -> [(line number, key, value)]"""
#|    out = []
#|    if not os.path.exists(path):
#|        return out
#|    with open(path, encoding="utf-8-sig") as f:
#|        for no, line in enumerate(f, 1):
#|            line = line.split("#", 1)[0].strip()
#|            if not line:
#|                continue
#|            if "=" not in line:
#|                out.append((no, line, None))
#|                continue
#|            k, v = line.split("=", 1)
#|            out.append((no, k.strip(), v.strip()))
#|    return out
#|
#|
#|def region_code(s):
#|    """'USA', 'Europe · PAL', 'NTSC-J', 'Region Free' -> a code, or None"""
#|    k = re.sub(r"\s+", " ", re.sub(r"[^a-z ]+", " ", str(s or "").lower().replace("\u00b7", " "))).strip()
#|    if k in REGION_WORDS:
#|        return REGION_WORDS[k]
#|    for part in (k.split(" ")[0], " ".join(k.split(" ")[:2])):
#|        if part in REGION_WORDS:
#|            return REGION_WORDS[part]
#|    return None
#|
#|
#|def region_label(codes):
#|    codes = sorted(set(codes), key=lambda c: ("usa", "eu", "jp", "asia", "kr", "world").index(c))
#|    if not codes:
#|        return None
#|    if "world" in codes:
#|        return REGION_LABEL["world"]
#|    if len(codes) == 1:
#|        return REGION_LABEL[codes[0]]
#|    lab = " \u00b7 ".join(REGION_SHORT[c] for c in codes)
#|    return lab if len(codes) == 2 and len(lab.encode("utf-8")) <= REGION_MAX else "Multi-region"
#|
#|
#|def languages_text(langs):
#|    """['En', 'fr', 'German'] -> 'English, French, German' (96 bytes at most)"""
#|    names = []
#|    for x in langs:
#|        x = str(x).strip()
#|        if not x:
#|            continue
#|        n = LANG_CODES.get(x.lower().split("-")[0], x if len(x) > 2 else None)
#|        if n and n not in names:
#|            names.append(n[:1].upper() + n[1:])
#|    out = ""
#|    for k, n in enumerate(names):
#|        nxt = (out + ", " if out else "") + n
#|        more = len(names) - k - 1
#|        if len((nxt + (", +%d more" % more if more else "")).encode("utf-8")) > LANG_MAX:
#|            return out + ", +%d more" % (len(names) - k)
#|        out = nxt
#|    return out or None
#|
#|
#|def redump_find(repo, given):
#|    """the Redump Xbox 360 DAT (name has 'Xbox 360', .dat or a .zip holding one) in the folder or redump/"""
#|    if given:
#|        return [given] if os.path.exists(given) else []
#|    found = []
#|    for d in (repo, os.path.join(repo, "redump")):
#|        if os.path.isdir(d):
#|            for n in sorted(os.listdir(d)):
#|                low = n.lower()
#|                if low.endswith((".dat", ".zip", ".xml")) and "xbox 360" in low.replace("_", " ").replace("-", " "):
#|                    found.append(os.path.join(d, n))
#|    return found
#|
#|
#|def redump_load(paths):
#|    """2.14: Redump DAT game names ("Title (USA, Europe) (En,Fr,De) (Rev 1)") -> {title key: [(codes, langs)]}"""
#|    import zipfile
#|    out = {}
#|    skip = re.compile(r"\((?:Beta|Proto|Prototype|Demo|Kiosk|Debug|Sample|Preview|Promo|Alt|Unl)\b[^)]*\)", re.I)
#|    for p in paths:
#|        texts = []
#|        try:
#|            if p.lower().endswith(".zip"):
#|                with zipfile.ZipFile(p) as z:
#|                    for n in z.namelist():
#|                        if n.lower().endswith((".dat", ".xml")):
#|                            texts.append(z.read(n).decode("utf-8", "replace"))
#|            else:
#|                with open(p, encoding="utf-8", errors="replace") as f:
#|                    texts.append(f.read())
#|        except (OSError, zipfile.BadZipFile) as x:
#|            print("  Redump DAT %s couldn't be read (%s) - left out" % (os.path.basename(p), x))
#|            continue
#|        for t in texts:
#|            for m in re.finditer(r"<game\s+name=\"([^\"]+)\"", t):
#|                name = m.group(1).replace("&amp;", "&").replace("&apos;", "'").replace("&quot;", '"')
#|                if skip.search(name):
#|                    continue
#|                mm = re.match(r"^(.+?) \(([^()]*)\)(.*)$", name)
#|                if not mm:
#|                    continue
#|                codes = [region_code(x) for x in mm.group(2).split(",")]
#|                if not codes or None in codes:
#|                    continue
#|                lm = re.search(r"\(((?:[A-Z][a-z](?:-[A-Za-z]+)?)(?:,[A-Z][a-z](?:-[A-Za-z]+)?)*)\)", mm.group(3))
#|                langs = lm.group(1).split(",") if lm else []
#|                out.setdefault(gkey(re.sub(r"\s+-\s+", " ", mm.group(1))), []).append((tuple(sorted(set(codes))), langs))
#|    return out
#|
#|
#|def is_demo(it):
#|    low = (it.get("collection") or it.get("category") or "").lower()
#|    path = urllib.parse.unquote(urllib.parse.urlsplit(it.get("archive_url") or "").path).lower()
#|    return low in ("demos", "demo", "trials", "trial") or "_trials/" in path or "_demos/" in path or "/demos/" in path
#|
#|
#|def is_indie(it):
#|    low = (it.get("collection") or it.get("category") or "").lower()
#|    path = urllib.parse.unquote(urllib.parse.urlsplit(it.get("archive_url") or "").path).lower()
#|    return low in ("indie", "indie games", "xblig") or "indie_games" in path
#|
#|
#|def is_og(it):
#|    path = urllib.parse.unquote(urllib.parse.urlsplit(it.get("archive_url") or "").path).lower()
#|    return it.get("section") == "og_xbox" or it.get("platform") == "xbox" or "xbox_original" in path
#|
#|
#|def item_kind(it):
#|    """the kind the store gives an entry (ports and homebrew have none written)"""
#|    return it.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(it.get("section"), "game")
#|
#|
#|def version_tuple(v):
#|    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)
#|
#|
#|def labels_apply(repo, items, a, today):
#|    """2.14: fill in category (9 store categories), region / languages / media_id for game copies, copy_group for a
#|    game with several copies, and bestseller_rank / bestseller_list. Entries' own values always win; nothing is
#|    written back to entries/. Caches in .genre_cache.json."""
#|    cpath = os.path.join(repo, GENRE_CACHE)
#|    try:
#|        with open(cpath, encoding="utf-8") as f:
#|            cache = json.load(f)
#|        if not isinstance(cache, dict):
#|            cache = {}
#|    except (OSError, ValueError):
#|        cache = {}
#|    cache["schema"] = 1
#|    wc = cache.setdefault("wikipedia", {})
#|    hc = cache.setdefault("headers", {})
#|    games = [it for it in items if item_kind(it) not in ("title_update", "dlc")]
#|
#|    # -- 1. Wikipedia's genres (cached; asked again after WIKI_DAYS days)
#|    wiki = {}
#|    fresh = False
#|    if not a.no_wikipedia:
#|        old = wc.get("fetched") or ""
#|        try:
#|            age = (time.mktime(time.strptime(today, "%Y-%m-%d")) - time.mktime(time.strptime(old, "%Y-%m-%d"))) / 86400
#|        except ValueError:
#|            age = 9999
#|        if a.refresh_genres or age >= WIKI_DAYS or not wc.get("titles"):
#|            got, why = {}, ""
#|            for page in WIKI_PAGES:
#|                try:
#|                    got.update(wiki_genres(wiki_fetch(page, a.timeout)))
#|                except (OSError, ValueError, KeyError, urllib.error.URLError) as x:
#|                    why = "%s: %s" % (page, x)
#|                    break
#|            if not why and len(got) > 500:
#|                wc.update(fetched=today, titles=got, source="en.wikipedia.org: " + " + ".join(WIKI_PAGES))
#|                fresh = True
#|            else:
#|                print("  genres: Wikipedia's Xbox 360 lists didn't come (%s) - %s" % (
#|                    why or "only %d games" % len(got), "using the copy from %s" % old if wc.get("titles") else "using the title rules only"))
#|        titles = wc.get("titles") or {}
#|        for t, gl in titles.items():
#|            for k in gkeys(t):
#|                wiki.setdefault(k, gl)
#|    wiki_sorted = sorted((k for k in wiki if len(k) >= 6 and " " in k), key=len, reverse=True)
#|    prefix_memo = {}
#|
#|    def wiki_lookup(title):
#|        ks = gkeys(title)
#|        for k in ks:
#|            if k in wiki:
#|                return wiki[k]
#|        k = ks[-1] if ks else ""
#|        if k in prefix_memo:
#|            return prefix_memo[k]
#|        hit = None
#|        for w in wiki_sorted:                         # "fable 2 gioco dellanno" -> "fable 2"
#|            if k.startswith(w + " "):
#|                hit = wiki[w]
#|                break
#|        prefix_memo[k] = hit
#|        return hit
#|
#|    # -- 2. genres.txt: KEY = Category (entry id, title ID, or a title)
#|    gover, bad_lines = {}, []
#|    for no, k, v in read_pairs(os.path.join(repo, GENRES_TXT)):
#|        c = category_name(v) if v is not None else None
#|        if not c:
#|            bad_lines.append("%s line %d: \"%s\" - use KEY = one of %s" % (GENRES_TXT, no, v if v is not None else k, ", ".join(CATEGORIES)))
#|            continue
#|        gover[k.upper() if TID.match(k) else k.lower() if ID_RE.match(k.lower()) and "-" in k else gkey(k)] = c
#|
#|    st = {"entry": 0, "custom": [], "genres.txt": 0, "your rules": 0, "Wikipedia": 0, "section": 0, "title words": 0,
#|          "default": 0}
#|    for it in games:
#|        cur = (it.get("category") or "").strip()
#|        if cur and cur.lower() not in LEGACY_CATEGORIES:
#|            c = category_name(cur)
#|            if c:
#|                it["category"] = c
#|                st["entry"] += 1
#|            else:
#|                st["custom"].append("%s (%s)" % (it["id"], cur))
#|            continue
#|        if cur and not it.get("collection"):
#|            it["collection"] = cur[:32]
#|        title = it.get("title") or ""
#|        c = gover.get(it["id"]) or gover.get(it.get("title_id") or "-") or gover.get(gkey(title))
#|        src = "genres.txt"
#|        if not c and (it.get("section") == "homebrew" or it.get("kind") == "homebrew"):
#|            c, src = "Tools & apps", "section"
#|        if not c:
#|            c, src = franchise_category(title), "your rules"
#|        if not c:
#|            gl = wiki_lookup(title)
#|            if gl:
#|                c, src = genre_category(gl), "Wikipedia"
#|        if not c:
#|            c, src = title_word_category(title), "title words"
#|        if not c:
#|            c, src = "Action", "default"
#|        it["category"] = c
#|        st[src] += 1
#|
#|    # -- 3. copies: one game with several downloads (same title ID and name; trials kept apart)
#|    groups = {}
#|    for it in games:
#|        if item_kind(it) != "game":
#|            continue
#|        if it.get("copy_group"):                      # an entry's own copy_group joins copies the names don't
#|            groups.setdefault(("=", it["copy_group"]), []).append(it)
#|        elif it.get("title_id"):
#|            groups.setdefault((it["title_id"], gkey(it.get("title")), is_demo(it)), []).append(it)
#|    multi = []
#|    for key, g in groups.items():
#|        if len(g) < 2:
#|            continue
#|        g.sort(key=lambda x: (version_tuple(x.get("version")), x["id"]), reverse=True)
#|        for x in g:
#|            x["copy_group"] = key[1] if key[0] == "=" else g[0]["id"]
#|        multi.append(g)
#|
#|    # -- 4. disc headers -> media_id (and base_version) for copies
#|    hstats = {"read": 0, "cached": 0, "failed": 0, "why": {}}
#|    if a.read_headers != "off":
#|        want = [it for g in (multi if a.read_headers == "copies" else [[x] for x in games if item_kind(x) == "game"])
#|                for it in g if not it.get("requires_auth") and (it.get("archive_url") or "").lower().endswith(".zip")
#|                and (it.get("package_type") in ("zip", "god", None))]
#|        todo = []
#|        for it in want:
#|            c = hc.get(it["archive_url"])
#|            if c and c.get("size") == it.get("size_bytes") and not a.refresh_headers:
#|                if c.get("media_id") or (c.get("why") and c.get("when", "") > time.strftime("%Y-%m-%d", time.gmtime(time.time() - HEADER_RETRY_DAYS * 86400))):
#|                    hstats["cached"] += 1
#|                    continue
#|            todo.append(it)
#|        if todo:
#|            print("  disc headers: reading %s cop%s' media IDs (two small requests each; kept in %s for next time)" % (
#|                format(len(todo), ","), "y" if len(todo) == 1 else "ies", GENRE_CACHE), flush=True)
#|
#|            def one(it):
#|                return read_disc_header(it["archive_url"], a.timeout)
#|            res = run_pool(todo, one, a.header_workers, _Stopper(), Progress("disc headers", len(todo), len(todo) > 30))
#|            for it, r in zip(todo, res):
#|                if isinstance(r, KeyboardInterrupt):
#|                    raise r
#|                if isinstance(r, dict):
#|                    r.update(size=it.get("size_bytes"), when=today)
#|                    hc[it["archive_url"]] = r
#|                    hstats["read"] += 1
#|                else:
#|                    why = str(r) if isinstance(r, ValueError) else ("HTTP %d" % r.code if isinstance(r, urllib.error.HTTPError) else
#|                                                                  "%s: %s" % (type(r).__name__, r))
#|                    hc[it["archive_url"]] = {"size": it.get("size_bytes"), "why": why[:160], "when": today}
#|                    hstats["failed"] += 1
#|                    hstats["why"][why[:80]] = hstats["why"].get(why[:80], 0) + 1
#|    # -- 4b. 2.16: each copy's default.xex region mask (copies of games with several; kept for good once read)
#|    xstats = {"read": 0, "cached": 0, "failed": 0, "why": {}, "mib": 0}
#|    if getattr(a, "read_xex", "copies") != "off" and a.read_headers != "off":
#|        todo = []
#|        for g in multi:
#|            for it in g:
#|                u = it.get("archive_url") or ""
#|                if it.get("requires_auth") or not u.lower().endswith(".zip") or it.get("package_type") not in ("zip", "god", None):
#|                    continue
#|                c = hc.get(u) or {}
#|                if c.get("xex_region") and not a.refresh_headers:
#|                    xstats["cached"] += 1
#|                    continue
#|                if c.get("xex_why") and c.get("xex_when", "") > time.strftime("%Y-%m-%d", time.gmtime(time.time() - HEADER_RETRY_DAYS * 86400)) and not a.refresh_headers:
#|                    xstats["cached"] += 1
#|                    continue
#|                todo.append(it)
#|        if todo:
#|            print("  game regions: reading %s cop%s' default.xex region (a few small requests each; kept in %s for good)" % (
#|                format(len(todo), ","), "y" if len(todo) == 1 else "ies", GENRE_CACHE), flush=True)
#|
#|            def xone(it):
#|                return read_xex_region(it["archive_url"], a.timeout, getattr(a, "xex_budget_mib", 48) << 20)
#|            res = run_pool(todo, xone, a.header_workers, _Stopper(), Progress("game regions", len(todo), len(todo) > 30))
#|            for it, r in zip(todo, res):
#|                if isinstance(r, KeyboardInterrupt):
#|                    raise r
#|                c = hc.setdefault(it["archive_url"], {"size": it.get("size_bytes")})
#|                if isinstance(r, dict):
#|                    c.update(xex_region=r["xex_region"], xex_title_id=r.get("xex_title_id"), xex_when=today)
#|                    if r.get("xex_media_id"):
#|                        c["xex_media_id"] = r["xex_media_id"]
#|                    c.pop("xex_why", None)
#|                    xstats["read"] += 1
#|                    xstats["mib"] += (r.get("xex_read") or 0) >> 20
#|                else:
#|                    why = str(r) if isinstance(r, ValueError) else ("HTTP %d" % r.code if isinstance(r, urllib.error.HTTPError) else
#|                                                                  "%s: %s" % (type(r).__name__, r))
#|                    c.update(xex_why=why[:160], xex_when=today)
#|                    xstats["failed"] += 1
#|                    xstats["why"][why[:80]] = xstats["why"].get(why[:80], 0) + 1
#|    media_set = 0
#|    for it in games:
#|        c = hc.get(it.get("archive_url") or "")
#|        if c and not c.get("media_id") and c.get("xex_media_id") and (not it.get("title_id") or c.get("xex_title_id") in (None, it["title_id"])):
#|            if not it.get("media_id"):                # 2.16: the XEX says which disc it is too
#|                it["media_id"] = c["xex_media_id"]
#|                media_set += 1
#|        if c and c.get("media_id") and c.get("size") == it.get("size_bytes") and (not it.get("title_id") or c.get("title_id") in (None, it["title_id"])):
#|            if not it.get("media_id"):
#|                it["media_id"] = c["media_id"]
#|                media_set += 1
#|            if not it.get("base_version") and c.get("base_version") and c["base_version"] != "00000000":
#|                it["base_version"] = c["base_version"]
#|
#|    # -- 5. region + languages
#|    rover, rbad = {}, []
#|    for no, k, v in read_pairs(os.path.join(repo, REGIONS_TXT)):
#|        reg, _, lang = (v or "").partition("|")
#|        code = region_code(reg) if reg.strip() else None
#|        if v is None or (reg.strip() and not code and reg.strip().lower() != "none"):
#|            rbad.append("%s line %d: \"%s\" - use KEY = USA / Europe / Japan / Asia / Korea / Region Free [| En,Fr,...]" % (REGIONS_TXT, no, v if v is not None else k))
#|            continue
#|        lab = REGION_LABEL.get(code) if code else None
#|        langs = languages_text(re.split(r"[,\s]+", lang.strip())) if lang.strip() else None
#|        kk = k.split()
#|        if len(kk) == 2 and kk[0].lower() == "media" and TID.match(kk[1]):
#|            key = "media:" + kk[1].upper()
#|        elif len(kk) == 2 and TID.match(kk[0]):
#|            key = "tv:%s:%s" % (kk[0].upper(), kk[1].lower().lstrip("v"))
#|        elif len(kk) == 1 and TID.match(kk[0]):
#|            key = "tid:" + kk[0].upper()
#|        else:
#|            key = "id:" + k.lower()
#|        rover[key] = (lab, langs)
#|    redump = {}
#|    rpaths = redump_find(repo, a.redump)
#|    if rpaths:
#|        redump = redump_load(rpaths)
#|    rst = {"entry": 0, "regions.txt": 0, "file name": 0, "default.xex": 0, "same disc": 0, "Redump": 0, "title script": 0, "languages": 0}
#|    for it in games:
#|        if item_kind(it) != "game":
#|            continue
#|        if it.get("region") and not re.match(r"^(?:Build|Disc|Copy) ", it["region"]):
#|            rst["entry"] += 1
#|            continue
#|        it.pop("region", None)                        # 2.15: an old stand-in label carried in an entry
#|        lab = langs = None
#|        src = None
#|        for key in ("id:" + it["id"], "tv:%s:%s" % (it.get("title_id"), (it.get("version") or "").lower().lstrip("v")),
#|                    "media:%s" % it.get("media_id"), "tid:%s" % it.get("title_id")):
#|            if key in rover:
#|                lab, langs = rover[key]
#|                src = "regions.txt"
#|                break
#|        if not lab:                                   # 2.16: a marker in the file name, then the game's own XEX
#|            nc = name_region(it.get("archive_url"))
#|            if nc:
#|                lab, src = region_label(nc), "file name"
#|        if not lab:
#|            c = hc.get(it.get("archive_url") or "") or {}
#|            if c.get("xex_region") and (not it.get("title_id") or c.get("xex_title_id") in (None, it["title_id"])):
#|                lab, src = region_label(xex_region_codes(int(c["xex_region"], 16))), "default.xex"
#|        if not lab and not langs and redump:
#|            rel = None
#|            for k in gkeys(it.get("title")):
#|                if k in redump:
#|                    rel = redump[k]
#|                    break
#|            if rel:
#|                labs = {region_label(c) for c, _ in rel}
#|                if len(labs) == 1:
#|                    lab = labs.pop()
#|                    ll = []
#|                    for _, l in rel:
#|                        ll += [x for x in l if x not in ll]
#|                    langs = languages_text(ll) if ll else None
#|                    src = "Redump"
#|        title = it.get("title") or ""
#|        if not lab and not langs:
#|            if KR_SCRIPT.search(title):
#|                lab, langs, src = (None if is_indie(it) else REGION_LABEL["kr"]), "Korean", "title script"
#|            elif JP_SCRIPT.search(title):
#|                lab, langs, src = (None if is_indie(it) else REGION_LABEL["jp"]), "Japanese", "title script"
#|        if lab:
#|            it["region"] = lab
#|        if langs and not it.get("languages"):
#|            it["languages"] = langs
#|            rst["languages"] += 1
#|        if src and (lab or langs):
#|            rst[src] += 1
#|    # 2.16: a copy still without a region takes the one another download of the same disc (media ID) has
#|    by_media = {}
#|    for it in games:
#|        if it.get("region") and it.get("media_id") and item_kind(it) == "game":
#|            by_media.setdefault(it["media_id"], set()).add(it["region"])
#|    for it in games:
#|        if item_kind(it) == "game" and not it.get("region") and it.get("media_id") and len(by_media.get(it["media_id"], ())) == 1:
#|            it["region"] = next(iter(by_media[it["media_id"]]))
#|            rst["same disc"] += 1
#|    # 2.15: a copy without a known region gets none (2.14 wrote "Build v0.0.0.x" / "Disc <media ID>" / "Copy N"):
#|    # the store names such copies itself and adds the build number only where two copies share a label
#|
#|    # -- 6. best sellers, by title ID (Original Xbox ones also by name among original Xbox games)
#|    bst = []
#|    for lst, ranks in BESTSELLERS:
#|        hit, miss, byname = 0, [], []
#|        for rank, name, tids in ranks:
#|            got = [it for it in games if item_kind(it) == "game" and it.get("title_id") in tids and not is_demo(it)]
#|            how = ""
#|            if not got and lst == "Original Xbox":
#|                ks = set(gkeys(name))
#|                got = [it for it in games if item_kind(it) == "game" and is_og(it) and not is_demo(it)
#|                       and set(gkeys(it.get("title"))) & ks]
#|                how = " (by name)" if got else ""
#|            for it in got:
#|                if "bestseller_rank" not in it:
#|                    it["bestseller_rank"] = rank
#|                    it["bestseller_list"] = lst
#|            if got:
#|                hit += 1
#|                if how:
#|                    byname.append(name)
#|            else:
#|                miss.append(name)
#|        bst.append((lst, hit, len(ranks), miss, byname))
#|
#|    # -- 7. 2.15: the store's curated Xbox 360 A-Z shelves
#|    shelf_rows, shelf_missing = shelves_apply(repo, games)
#|
#|    try:
#|        with open(cpath + ".part", "w", encoding="utf-8") as f:
#|            json.dump(cache, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
#|        os.replace(cpath + ".part", cpath)
#|    except OSError:
#|        pass
#|
#|    # -- report
#|    counts = {}
#|    for it in games:
#|        counts[it.get("category")] = counts.get(it.get("category"), 0) + 1
#|    print("  categories: " + ", ".join("%s %s" % (c, format(counts.get(c, 0), ",")) for c in CATEGORIES) +
#|          ("" if not st["custom"] else ", other %d" % len(st["custom"])))
#|    print("      from: " + ", ".join("%s %s" % (k, format(st[k], ",")) for k in
#|                                     ("entry", "genres.txt", "your rules", "Wikipedia", "section", "title words", "default") if st[k]) +
#|          ("  (Wikipedia list: %s games, %s)" % (format(len(wc.get("titles") or {}), ","), "just fetched" if fresh else "from %s" % wc.get("fetched"))
#|           if wc.get("titles") and not a.no_wikipedia else ""))
#|    for s in st["custom"][:5]:
#|        print("      note: %s - not one of the store's 9 categories; kept (the Category filter won't list it)" % s)
#|    for s in bad_lines[:5] + rbad[:5]:
#|        print("      note: " + s)
#|    if multi:
#|        print("  copies: %s games have more than one copy (%s downloads) - each gets copy_group" % (
#|            format(len(multi), ","), format(sum(len(g) for g in multi), ",")))
#|    if a.read_headers != "off":
#|        print("  disc headers: %s media ID%s on copies (%s read now, %s from %s%s)" % (
#|            format(media_set, ","), "" if media_set == 1 else "s", format(hstats["read"], ","), format(hstats["cached"], ","), GENRE_CACHE,
#|            ", %s couldn't be read" % format(hstats["failed"], ",") if hstats["failed"] else ""))
#|        for why, n in sorted(hstats["why"].items(), key=lambda kv: -kv[1])[:3]:
#|            print("      %d: %s" % (n, why))
#|    if getattr(a, "read_xex", "copies") != "off" and a.read_headers != "off" and (xstats["read"] or xstats["cached"] or xstats["failed"]):
#|        print("  game regions: %s copies' default.xex region known (%s read now%s, %s from %s%s)" % (
#|            format(sum(1 for c in hc.values() if isinstance(c, dict) and c.get("xex_region")), ","),
#|            format(xstats["read"], ","), " - %d MiB" % xstats["mib"] if xstats["mib"] else "", format(xstats["cached"], ","), GENRE_CACHE,
#|            ", %s couldn't be read" % format(xstats["failed"], ",") if xstats["failed"] else ""))
#|        for why, n in sorted(xstats["why"].items(), key=lambda kv: -kv[1])[:4]:
#|            print("      %d: %s" % (n, why))
#|    if multi:
#|        mc = [it for g in multi for it in g]
#|        named = [it for it in mc if it.get("region")]
#|        full = sum(1 for g in multi if all(x.get("region") for x in g))
#|        print("  copies with a region: %s of %s (in %s games with more than one copy; %s games have a region on every copy). "
#|              "The rest show as Copy 1, Copy 2 ... in the store" % (format(len(named), ","), format(len(mc), ","), format(len(multi), ","), format(full, ",")))
#|    lab_counts = {}
#|    for it in games:
#|        if it.get("region"):
#|            k = it["region"] if not re.match(r"^(?:Build|Disc|Copy) ", it["region"]) else it["region"].split(" ")[0] + " ..."
#|            lab_counts[k] = lab_counts.get(k, 0) + 1
#|    print("  regions: " + (", ".join("%s %s" % (k, format(v, ",")) for k, v in sorted(lab_counts.items(), key=lambda kv: -kv[1])) or "none") +
#|          "; languages on %s" % format(sum(1 for it in games if it.get("languages")), ","))
#|    print("      from: " + ", ".join("%s %s" % (k, format(v, ",")) for k, v in rst.items() if v and k != "languages") +
#|          ("  (Redump DAT: %s)" % ", ".join(os.path.basename(p) for p in rpaths) if rpaths else ""))
#|    for lst, hit, n, miss, byname in bst:
#|        print("  best sellers, %s: %d of %d ranked%s%s" % (lst, hit, n, " (not in the catalog: %s)" % ", ".join(miss) if miss else "",
#|                                                           "; found by name: %s" % ", ".join(byname) if byname else ""))
#|    found = sum(len(v) for v in shelf_rows.values())
#|    print("  A-Z shelves (Xbox 360): %d of %d curated titles found on %d rows%s" % (
#|        found, found + len(shelf_missing), len(shelf_rows),
#|        "; not in the catalog (%s): %s" % (SHELF_MISSING, ", ".join(shelf_missing[:8]) + (" ..." if len(shelf_missing) > 8 else "")) if shelf_missing else ""))
#|    try:
#|        with open(os.path.join(repo, SHELF_MISSING), "w", encoding="utf-8", newline="\n") as f:
#|            f.write("# build_catalog %s: curated A-Z shelf titles with no game in this catalog (created by V\u00a3XN\u00d8IR)\n" % VERSION)
#|            for t in shelf_missing:
#|                f.write(t + "\n")
#|    except OSError:
#|        pass
#|
#|
#|# ------------------------------------------------------------------ 2.15: the store's curated A-Z shelves
#|SHELVES_TXT = "shelves.txt"
#|SHELF_MISSING = "shelves_missing.txt"
#|SHELF_TOP10 = (   # store 0.7.3: the Xbox 360 A-Z Top-10, best first (a title may sit on two rows: Skyrim on E and T)
#|    ("#", ("007: Quantum of Solace", "50 Cent: Blood on the Sand", "007: Blood Stone", "007 Legends", "1 vs. 100",
#|           "1942: Joint Strike", "0 Day Attack on Earth", "0D Beat Drop", "10000000", "3D Ultra Pinball: Thrillride")),
#|    ("A", ("Assassin's Creed III", "Assassin's Creed II", "Assassin's Creed", "Assassin's Creed: Brotherhood",
#|           "Assassin's Creed: Revelations", "Assassin's Creed IV: Black Flag", "Alan Wake", "Army of Two",
#|           "Aliens vs. Predator", "Army of Two: The 40th Day")),
#|    ("B", ("Batman: Arkham City", "Battlefield 3", "Batman: Arkham Asylum", "Borderlands 2", "BioShock",
#|           "Battlefield: Bad Company 2", "Borderlands", "BioShock Infinite", "Battlefield: Bad Company", "Burnout Paradise")),
#|    ("C", ("Call of Duty: Modern Warfare 3", "Call of Duty: Black Ops", "Call of Duty: Black Ops II",
#|           "Call of Duty: Modern Warfare 2", "Call of Duty: Ghosts", "Call of Duty 4: Modern Warfare",
#|           "Call of Duty: World at War", "Crackdown", "Call of Duty 2", "Call of Duty 3")),
#|    ("D", ("Dance Central", "Destiny", "Dragon Age: Origins", "Dead Island", "Dead Space 2", "Dead Rising 2", "Dishonored",
#|           "Dead Space", "Devil May Cry 4", "Dark Souls")),
#|    ("E", ("The Elder Scrolls V: Skyrim", "The Elder Scrolls IV: Oblivion", "The Evil Within", "Enslaved: Odyssey to the West",
#|           "Epic Mickey 2: The Power of Two", "Earth Defense Force: Insect Armageddon", "Enchanted Arms",
#|           "Eat Lead: The Return of Matt Hazard", "Earthworm Jim HD", "Eternal Sonata")),
#|    ("F", ("Fable II", "Forza Motorsport 3", "Forza Motorsport 2", "Forza Motorsport 4", "Fable III", "Fallout 3", "FIFA 12",
#|           "FIFA 11", "FIFA 13", "Forza Horizon")),
#|    ("G", ("Grand Theft Auto V", "Grand Theft Auto IV", "Gears of War", "Gears of War 2", "Gears of War 3", "Guitar Hero II",
#|           "Guitar Hero III: Legends of Rock", "Tom Clancy's Ghost Recon Advanced Warfighter", "Guitar Hero World Tour",
#|           "Gears of War: Judgment")),
#|    ("H", ("Halo 3", "Halo: Reach", "Halo 4", "Halo 3: ODST", "Halo Wars", "Halo: Combat Evolved Anniversary", "Homefront",
#|           "Hitman: Absolution", "Hitman: Blood Money", "Harry Potter and the Order of the Phoenix")),
#|    ("I", ("Injustice: Gods Among Us", "Iron Brigade", "I Am Alive", "Infinite Undiscovery", "ilomilo", "Iron Man", "Ikaruga",
#|           "Insanely Twisted Shadow Planet", "Iron Man 2", "IL-2 Sturmovik: Birds of Prey")),
#|    ("J", ("Just Cause 2", "Just Dance 3", "Just Dance 4", "Just Dance 2014", "Joy Ride Turbo", "John Woo Presents Stranglehold",
#|           "Jetpac Refuelled", "Just Cause", "James Cameron's Avatar: The Game", "James Bond 007: Blood Stone")),
#|    ("K", ("Kingdoms of Amalur: Reckoning", "Kung Fu Panda", "Kane & Lynch: Dead Men", "Kane & Lynch 2: Dog Days",
#|           "Kameo: Elements of Power", "King Kong: The Official Game of the Movie", "Kingdom Under Fire: Circle of Doom",
#|           "Kung Fu Panda 2", "Killer Is Dead", "Kinect Star Wars")),
#|    ("L", ("LEGO Indiana Jones: The Original Adventures", "LEGO Batman: The Videogame", "Left 4 Dead 2",
#|           "LEGO Star Wars: The Complete Saga", "L.A. Noire", "Lost Planet: Extreme Condition", "LEGO Star Wars III: The Clone Wars",
#|           "Left 4 Dead", "LEGO Pirates of the Caribbean: The Video Game", "LEGO Batman 2: DC Super Heroes")),
#|    ("M", ("Minecraft: Xbox 360 Edition", "Madden NFL 09", "Madden NFL 07", "Mass Effect 2", "Mass Effect", "Madden NFL 10",
#|           "Mass Effect 3", "Madden NFL 08", "Madden NFL 13", "Madden NFL 11")),
#|    ("N", ("Ninja Gaiden II", "Naruto: Rise of a Ninja", "Naruto Shippuden: Ultimate Ninja Storm 3", "Naughty Bear",
#|           "Naruto Shippuden: Ultimate Ninja Storm 2", "Naruto: The Broken Bond", "Ninja Gaiden 3",
#|           "Naruto Shippuden: Ultimate Ninja Storm Generations", "Nier", "Ninety-Nine Nights")),
#|    ("O", ("The Orange Box", "Operation Flashpoint: Dragon Rising", "Overlord", "Overlord II", "Operation Flashpoint: Red River",
#|           "Outland", "Open Season", "Over G Fighters", "Outpost Kaloki X", "Orcs Must Die!")),
#|    ("P", ("Portal 2", "Project Gotham Racing 3", "Perfect Dark Zero", "Project Gotham Racing 4", "Plants vs. Zombies", "Peggle",
#|           "PAYDAY 2", "Prototype", "Pro Evolution Soccer 2008", "Prince of Persia")),
#|    ("Q", ("Quantum of Solace", "Quake 4", "Quantum Conundrum", "Quake Arena Arcade", "Quantum Theory", "Quarrel", "Qix++",
#|           "Qubed")),
#|    ("R", ("Red Dead Redemption", "Rock Band", "Resident Evil 5", "Rock Band 2", "Resident Evil 6",
#|           "Red Dead Redemption: Undead Nightmare", "RAGE", "Rocksmith", "Red Faction: Guerrilla", "Rayman Origins")),
#|    ("S", ("Star Wars: The Force Unleashed", "Saints Row: The Third", "Skate 3", "Saints Row 2", "Saints Row", "Street Fighter IV",
#|           "SoulCalibur IV", "Saints Row IV", "Skate 2", "Sleeping Dogs")),
#|    ("T", ("The Elder Scrolls V: Skyrim", "The Elder Scrolls IV: Oblivion", "Tom Clancy's Splinter Cell: Conviction",
#|           "Tom Clancy's Ghost Recon Advanced Warfighter", "Tom Clancy's Rainbow Six: Vegas", "Tom Clancy's Rainbow Six: Vegas 2",
#|           "Tomb Raider", "Tom Clancy's Ghost Recon Advanced Warfighter 2", "Tom Clancy's Ghost Recon: Future Soldier",
#|           "The Sims 3")),
#|    ("U", ("UNO", "UFC 2009 Undisputed", "Unreal Tournament 3", "Undertow", "UFC Undisputed 2010", "Ultimate Marvel vs. Capcom 3",
#|           "UFC Undisputed 3", "Ultimate Mortal Kombat 3", "Ultra Street Fighter IV", "uDraw Studio: Instant Artist")),
#|    ("V", ("Viva Pi\u00f1ata", "Vanquish", "Virtua Fighter 5 Final Showdown", "Viva Pi\u00f1ata: Trouble in Paradise",
#|           "Viva Pi\u00f1ata: Party Animals", "Viking: Battle for Asgard", "Virtua Tennis 3", "Virtua Fighter 5", "Voice Studio",
#|           "Velvet Assassin")),
#|    ("W", ("Watch Dogs", "WWE SmackDown vs. Raw 2011", "WWE '12", "WWE '13", "WWE 2K14", "Warhammer 40,000: Space Marine",
#|           "Wolfenstein: The New Order", "Wolfenstein", "WWE SmackDown vs. Raw 2008", "WWE SmackDown vs. Raw 2009")),
#|    ("X", ("XCOM: Enemy Unknown", "X-Men Origins: Wolverine", "X-Men Arcade", "X-Men: Destiny", "X-Men: The Official Game",
#|           "XCOM: Enemy Within", "X-Blades", "Xevious", "Xbox Live Arcade Unplugged Volume 1", "Xotic")),
#|    ("Y", ("Your Shape: Fitness Evolved", "Yaris", "Yu-Gi-Oh! 5D's Decade Duels Plus", "You're in the Movies",
#|           "You Don't Know Jack", "Your Shape: Fitness Evolved 2012", "Yu-Gi-Oh! Millennium Duels", "Yoostar 2: In The Movies",
#|           "YAIBA: NINJA GAIDEN Z", "Young Justice: Legacy")),
#|    ("Z", ("Zuma", "Zuma's Revenge!", "Zombie Apocalypse", "Zone of the Enders HD Collection", "Zumba Fitness", "Zoo Tycoon",
#|           "Zombie Apocalypse: Never Die Alone", "Zombie Driver HD", "Zumba Fitness: Rush", "Zeno Clash: Ultimate Edition")),
#|)
#|SHELF_ALIASES = {   # a curated title -> other names the same game goes by in the Internet Archive sets
#|    "Burnout Paradise": ("Burnout Paradise The Ultimate Box",),
#|    "Kung Fu Panda": ("DreamWorks Kung Fu Panda",),
#|    "Kung Fu Panda 2": ("DreamWorks Kung Fu Panda 2",),
#|    "Zeno Clash: Ultimate Edition": ("Zeno Clash UE",),
#|    "Naruto Shippuden: Ultimate Ninja Storm 3": ("Naruto Shippuuden Narutimate Storm 3", "Naruto Shippuden Ultimate Ninja Storm 3 Full Burst"),
#|    "Naruto Shippuden: Ultimate Ninja Storm 2": ("Naruto Shippuuden Narutimate Storm 2",),
#|    "Naruto Shippuden: Ultimate Ninja Storm Generations": ("Naruto Shippuuden Narutimate Storm Generations",),
#|    "Fable II": ("Fable II Game of the Year", "Fable II Gioco dell'Anno"),
#|    "Lost Planet: Extreme Condition": ("Lost Planet Extreme Condition Colonies Edition",),
#|    "I Am Alive": ("I Am Alive\u2122",),
#|    "Minecraft: Xbox 360 Edition": ("Minecraft",),
#|    "The Orange Box": ("Orange Box",),
#|    "Grand Theft Auto IV": ("Grand Theft Auto IV Complete Edition",),
#|    "Halo: Combat Evolved Anniversary": ("Halo Combat Evolved Anniversary", "Halo CE Anniversary"),
#|    "WWE SmackDown vs. Raw 2011": ("WWE Smackdown vs. Raw 2011",),
#|    "Resident Evil 5": ("Resident Evil 5 Gold Edition",),
#|    "Ninety-Nine Nights": ("N3 Ninety-Nine Nights",),
#|}
#|
#|
#|def shelf_list(repo):
#|    """2.15: (letter, (title, [other names])) rows - shelves.txt in the repo when there is one, else SHELF_TOP10"""
#|    path = os.path.join(repo, SHELVES_TXT)
#|    rows = []
#|    if os.path.exists(path):
#|        cur = None
#|        for line in open(path, encoding="utf-8-sig"):
#|            t = line.strip()
#|            if not t or t.startswith(";"):
#|                continue
#|            m = re.match(r"^\[\s*([#A-Za-z])\s*\]$", t)
#|            if m:
#|                cur = (m.group(1).upper(), [])
#|                rows.append(cur)
#|                continue
#|            if cur is None:
#|                continue
#|            t = re.sub(r"^\d+\.\s+", "", t)                              # "1. Title" (a pasted, numbered list)
#|            t = re.sub(r"\s*\(\s*[\d.,]+\s*million\s*\)\s*$", "", t, flags=re.I)   # "Skate 3 (2.71 million)"
#|            name, _, other = t.partition(" = ")
#|            name = name.strip()
#|            cur[1].append((name, ([other.strip()] if other.strip() else []) + list(SHELF_ALIASES.get(name, ()))))   # plus the built-in aliases
#|        return [(l, tuple(v)) for l, v in rows]
#|    return [(l, tuple((t, list(SHELF_ALIASES.get(t, ()))) for t in ts)) for l, ts in SHELF_TOP10]
#|
#|
#|def shelves_apply(repo, games):
#|    """2.15: "shelf" on each matched game's head copy. Returns ({letter: [ids]}, [titles not found])"""
#|    rank = {"Games": 0, "Arcade": 1, None: 2, "Indie": 3, "Demos": 9}
#|    index = {}
#|    for it in games:
#|        if item_kind(it) != "game" or it.get("section") != "xbox360" or is_demo(it):
#|            continue
#|        head = it.get("copy_group") or it["id"]
#|        for k in gkeys(it.get("title")):
#|            index.setdefault(k, []).append((rank.get(it.get("collection"), 2), head))
#|    by_id = {it["id"]: it for it in games}
#|    for it in games:
#|        it.pop("shelf", None)
#|    rows, missing, tags = {}, [], {}
#|    for letter, titles in shelf_list(repo):
#|        got = rows.setdefault(letter, [])
#|        for title, other in titles:
#|            hit = None
#|            for name in [title] + list(other):
#|                for k in gkeys(name):
#|                    if k in index:
#|                        hit = sorted(index[k])[0][1]
#|                        break
#|                if hit:
#|                    break
#|            if not hit or hit not in by_id:
#|                missing.append("%s: %s" % (letter, title))
#|                continue
#|            if hit in got or len(got) >= 10:
#|                continue
#|            got.append(hit)
#|            tags.setdefault(hit, []).append("%s%d" % (letter, len(got)))
#|    for hid, t in tags.items():
#|        by_id[hid]["shelf"] = " ".join(t)
#|    return {l: v for l, v in rows.items() if v}, missing
#|
#|
#|# ------------------------------------------------------------------ 2.14: every cover in art_pack.zip
#|PACK_QUALITIES = (85, 82, 80, 78, 75, 72, 70, 65, 60)
#|
#|
#|def pack_fit(art, items, cap, have_pil):
#|    """2.14: art_pack.zip with every picture when it can be done: when the pictures don't fit under cap as they are,
#|    the pack's copies are saved again at a lower JPEG quality (the highest of PACK_QUALITIES that fits; art/ keeps the
#|    full-quality files the store fetches one by one). -> ([(name in the zip, bytes)], left_out, quality or None)"""
#|    def cost(n, size):
#|        return 30 + n + size + 46 + n
#|
#|    names = [(rel, src, len(rel.encode("utf-8"))) for rel, src in art]
#|    full = 22 + sum(cost(n, os.path.getsize(src)) for rel, src, n in names)
#|    if cap is None or full <= cap:
#|        return [(rel, None) for rel, src, n in names], [], None
#|    if not have_pil:
#|        picked, left = pack_pick(art, items, cap)
#|        return [(rel, None) for rel, src in picked], left, None
#|    import io
#|    from PIL import Image
#|
#|    def enc(src, q):
#|        with open(src, "rb") as f:
#|            orig = f.read()
#|        try:
#|            im = Image.open(io.BytesIO(orig))
#|            im.load()
#|            b = io.BytesIO()
#|            im.convert("RGB").save(b, "JPEG", quality=q, optimize=True, progressive=False, subsampling="4:2:0")
#|            d = b.getvalue()
#|        except (OSError, ValueError):
#|            return orig
#|        return d if len(d) < len(orig) else orig
#|    step = max(1, len(names) // 300)
#|    sample = names[::step]
#|    samp_full = sum(os.path.getsize(src) for rel, src, n in sample) or 1
#|    last = None
#|    for q in PACK_QUALITIES:
#|        est = full * sum(len(enc(src, q)) for rel, src, n in sample) / samp_full
#|        if est > cap * 1.02 and q != PACK_QUALITIES[-1]:
#|            continue
#|        data = [(rel, enc(src, q)) for rel, src, n in names]
#|        total = 22 + sum(cost(len(rel.encode("utf-8")), len(d)) for rel, d in data)
#|        last = (q, data, total)
#|        if total <= cap:
#|            return data, [], q
#|    q, data, total = last
#|    byrel = dict(data)                                 # even the lowest quality is too big: the 2.13 order, smaller pictures
#|    picked, left, tot = [], [], 22
#|    rankd = {rel: k for k, (rel, _) in enumerate(pack_pick(art, items, None)[0])}
#|    for rel, src in sorted(art, key=lambda e: rankd.get(e[0], 0)):
#|        c = cost(len(rel.encode("utf-8")), len(byrel[rel]))
#|        if tot + c <= cap:
#|            picked.append((rel, byrel[rel]))
#|            tot += c
#|        else:
#|            left.append((rel, src))
#|    return picked, left, q
#|
#|
#|def pack_zip(path, entries, srcs):
#|    """live_zip for (name, bytes or None) entries - None = the file in srcs[name] as it is. Byte-identical when the
#|    pictures are: sorted names, fixed dates, stored."""
#|    import zipfile
#|    tmp = path + ".part"
#|    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
#|        for arc, d in sorted(entries, key=lambda e: e[0]):
#|            zi = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
#|            zi.compress_type = zipfile.ZIP_STORED
#|            zi.external_attr = 0o644 << 16
#|            if d is None:
#|                with open(srcs[arc], "rb") as f:
#|                    d = f.read()
#|            z.writestr(zi, d)
#|    os.replace(tmp, path)
#|
#|
#|def gitignore_fix(repo, leave):
#|    """2.14: a .gitignore that lists art_pack.zip keeps it off GitHub (the consoles then get HTTP 404 and load every
#|    cover one by one): that line is taken out, and the genre cache is added to the local caches"""
#|    p = os.path.join(repo, ".gitignore")
#|    if not os.path.exists(p):
#|        return
#|    with open(p, "rb") as f:
#|        raw = f.read()
#|    nl = b"\r\n" if b"\r\n" in raw else b"\n"
#|    lines = raw.decode("utf-8", "replace").splitlines()
#|    hit = [ln for ln in lines if ln.strip().lstrip("/") in ("art_pack.zip", "art_pack*.zip", "*.zip")]
#|    if leave:
#|        if hit:
#|            print("  note: .gitignore lists %s - art_pack.zip won't be pushed and the consoles load every cover one by one "
#|                  "(without --leave-gitignore build.bat takes that line out)" % hit[0].strip())
#|        return
#|    new = [ln for ln in lines if ln not in hit]
#|    if GENRE_CACHE not in [ln.strip() for ln in new]:
#|        new += ["", "# build.bat's genre list and disc-header cache (made again when missing; 2.14)", GENRE_CACHE]
#|    if new != lines:
#|        with open(p + ".part", "wb") as f:
#|            f.write(nl.join(x.encode("utf-8") for x in new) + nl)
#|        os.replace(p + ".part", p)
#|        if hit:
#|            print("  .gitignore: took out \"%s\" - art_pack.zip fits under GitHub's limit now and has to be pushed "
#|                  "(the consoles got HTTP 404 for it)" % hit[0].strip())
#|
#|
#|def main_live(argv):
#|    ap = argparse.ArgumentParser(prog="build_catalog.py live", description="Build the Artemis 360 Live Catalog (catalog.json, art_pack.zip, version.txt) from entries/ and raw_art/.")
#|    ap.add_argument("repo", help="the Artemis360-Catalog folder (has entries/ and raw_art/)")
#|    ap.add_argument("--catalog-id", default="artemis360-catalog")
#|    ap.add_argument("--name", default="Artemis 360 Catalog")
#|    ap.add_argument("--check-links", action="store_true", help="ask each archive_url's server for its size (fills a missing size_bytes, reports broken links)")
#|    ap.add_argument("--compute-sha256", action="store_true", help="with --check-links: download and hash files that have no sha256")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--keep-going", action="store_true", help="leave out entries with problems instead of stopping")
#|    ap.add_argument("--unity-covers", choices=("all", "retail", "off"), default="all",
#|                    help="fetch missing covers from XboxUnity by title_id: all entries (default), retail only (games, title updates, DLC "
#|                         "and everything in the xbox360 / og_xbox sections), or off")
#|    ap.add_argument("--refresh-unity", action="store_true", help="ask XboxUnity again for titles it had no cover for")
#|    ap.add_argument("--no-placeholders", action="store_true", help="no Night Hunt placeholder for entries without a cover")
#|    ap.add_argument("--pack-title-covers", action="store_true",
#|                    help="put the games' covers that title updates use (art/titles) in art_pack.zip too; by default the store "
#|                         "fetches each one when it's first shown")
#|    ap.add_argument("--pack-max-mb", type=float, default=PACK_MAX_MB, metavar="MB",
#|                    help="2.13: the most art_pack.zip may hold, in MiB (default %g: GitHub refuses files over 100); the pictures "
#|                         "that don't fit stay in art/ and the store fetches each when it's first shown. 0 = no pack" % PACK_MAX_MB)
#|    ap.add_argument("--no-pack-recompress", action="store_true",
#|                    help="2.14: don't save the pack's covers again at a lower JPEG quality to fit every picture under "
#|                         "--pack-max-mb (the 2.13 way: the pictures that don't fit load one by one)")
#|    ap.add_argument("--leave-gitignore", action="store_true",
#|                    help="2.14: don't take an art_pack.zip line out of .gitignore (only say so)")
#|    ap.add_argument("--no-wikipedia", action="store_true",
#|                    help="2.14: don't ask Wikipedia for the Xbox 360 games' genres (title rules and genres.txt only)")
#|    ap.add_argument("--refresh-genres", action="store_true", help="2.14: ask Wikipedia for the genre lists again now "
#|                    "(otherwise once every %d days)" % WIKI_DAYS)
#|    ap.add_argument("--read-headers", choices=("copies", "all", "off"), default="copies",
#|                    help="2.14: read the disc media ID from each download's package header (two small requests per zip, "
#|                         "kept in %s): games with more than one copy (default), all games, or off" % GENRE_CACHE)
#|    ap.add_argument("--refresh-headers", action="store_true", help="2.14: read every disc header again (2.16: and every default.xex region)")
#|    ap.add_argument("--read-xex", choices=("copies", "off"), default="copies",
#|                    help="2.16: read the region mask from default.xex inside each copy's GOD package (games with more than one "
#|                         "copy; a few small requests per zip, kept in %s for good)" % GENRE_CACHE)
#|    ap.add_argument("--xex-budget-mib", type=int, default=48, help=argparse.SUPPRESS)
#|    ap.add_argument("--header-workers", type=int, default=8, help=argparse.SUPPRESS)
#|    ap.add_argument("--redump", metavar="DAT", help="2.14: Redump's Xbox 360 DAT (.dat or .zip) for region and language "
#|                    "labels; by default one named '...Xbox 360...' in the folder or in redump\\ is used when it's there")
#|    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
#|    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    print("build_catalog %s (Live Catalog) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
#|    repo = a.repo
#|    ed, raw = os.path.join(repo, "entries"), os.path.join(repo, "raw_art")
#|    if not os.path.isdir(ed):
#|        print("No entries folder in %s - make %s with one .json file per item." % (repo, ed))
#|        return 1
#|    try:
#|        import PIL  # noqa: F401
#|        have_pil = True
#|    except ImportError:
#|        have_pil = False
#|    items, ids, problems, art, shots_made = [], set(), 0, [], 0
#|    ucache_path = os.path.join(repo, ".unity_cache.json")
#|    try:
#|        with open(ucache_path, encoding="utf-8") as f:
#|            ucache = json.load(f)
#|    except (OSError, ValueError):
#|        ucache = {}
#|    ustats = {"fetched": 0, "none_tids": set(), "mem": {}, "unreachable": 0, "placeholders": 0, "why": ""}
#|    names = sorted(n for n in os.listdir(ed) if n.lower().endswith(".json"))
#|    tdir = os.path.join(ed, TU_DIR)
#|    if os.path.isdir(tdir):                    # 2.3: what pull_tus.bat / pull_all_tus.bat made
#|        names += sorted(TU_DIR + "/" + n for n in os.listdir(tdir) if n.lower().endswith(".json"))
#|    acache_path = os.path.join(repo, ".art_cache.json")
#|    try:
#|        with open(acache_path, encoding="utf-8") as f:
#|            acache = json.load(f)
#|    except (OSError, ValueError):
#|        acache = {}
#|    acache_new = {}
#|
#|    def picture(src, dst, size):
#|        """live_picture, skipped when the source is the one made last time (2.3: thousands of covers)"""
#|        k = os.path.relpath(dst, repo).replace("\\", "/")
#|        st = os.stat(src)
#|        sig = [os.path.relpath(src, repo).replace("\\", "/"), st.st_size, st.st_mtime_ns, list(size), VERSION]
#|        if acache.get(k) == sig and os.path.exists(dst):
#|            acache_new[k] = sig
#|            return
#|        live_picture(src, dst, size)
#|        acache_new[k] = sig
#|
#|    def hd_picture(src, dst):
#|        """2.7: live_hd, skipped when the source is the one made last time"""
#|        k = os.path.relpath(dst, repo).replace("\\", "/")
#|        st = os.stat(src)
#|        sig = [os.path.relpath(src, repo).replace("\\", "/"), st.st_size, st.st_mtime_ns, "hd", VERSION]
#|        if acache.get(k) == sig and os.path.exists(dst):
#|            acache_new[k] = sig
#|            return
#|        live_hd(src, dst)
#|        acache_new[k] = sig
#|
#|    def placeholder(it, dst):
#|        k = os.path.relpath(dst, repo).replace("\\", "/")
#|        sig = ["placeholder", it["id"], it.get("title"), it.get("kind"), it.get("section"), VERSION]
#|        if acache.get(k) == sig and os.path.exists(dst):
#|            acache_new[k] = sig
#|            return
#|        live_save(night_hunt_cover(repo, it), dst, COVER)
#|        acache_new[k] = sig
#|    art_index = live_art_index(raw)
#|    comm_index = community_index(repo)               # 2.7
#|    cstats = {"cover": 0, "banner": 0, "shots": 0, "entries": 0, "beaten": [], "unused": set(comm_index)}
#|    hd_keep = set()
#|    raw_titles = os.path.join(repo, *RAW_TITLES)
#|    unity_dir = os.path.join(raw, "xboxunity")       # 2.7: XboxUnity's covers, by title ID (pushed)
#|
#|    def unity_known(tid):
#|        """2.7: XboxUnity's cover for a title ID that is already here: raw_art/xboxunity, then raw_art/titles"""
#|        return [os.path.join(d, tid + x) for d in (unity_dir, raw_titles) for x in (".jpg", ".png", ".jpeg") if os.path.exists(os.path.join(d, tid + x))]
#|    title_art, art_titles, tstats = {}, [], {"cover": 0, "placeholder": 0, "game": 0, "missing": set(), "budget": 40, "entries": 0, "tids": set()}
#|    loaded = []
#|    for n in names:
#|        try:
#|            with open(os.path.join(ed, n), encoding="utf-8-sig") as f:
#|                e = json.load(f)
#|        except (OSError, ValueError) as x:
#|            print("  %s: not valid JSON - %s" % (n, x))
#|            problems += 1
#|            continue
#|        if not isinstance(e, dict):
#|            print("  %s: must be one JSON object {...}" % n)
#|            problems += 1
#|            continue
#|        loaded.append((n, e))
#|    # 2.2: title updates last, so they can share their game's cover (one picture per title ID, not one each)
#|    loaded.sort(key=lambda ne: (ne[1].get("kind") == "title_update" or ne[1].get("package_type") in ("raw_tu", "title_update"), ne[0]))
#|    tid_cover = {}
#|
#|    def title_cover(tid, game):
#|        """2.3: one cover per game for its title updates: its game entry's, raw_art/titles/<TID>, XboxUnity (a few
#|        per build - pull_all_tus.bat fetches the rest), else a placeholder with the game's name -> (url, what)"""
#|        if tid in tid_cover:
#|            tstats["game"] += 1
#|            return tid_cover[tid], "its game's cover"
#|        src = tid_raw_cover(repo, tid)
#|        if not src and have_pil and a.unity_covers != "off" and ustats["unreachable"] < 2:
#|            if tstats["budget"] > 0:
#|                tstats["budget"] -= 1
#|                if unity_fetch_cover(raw_titles, tid, tid, ucache, a, ustats, dst=os.path.join(raw_titles, tid + ".jpg")):
#|                    src = os.path.join(raw_titles, tid + ".jpg")
#|            elif tid not in ustats["none_tids"]:
#|                tstats["missing"].add(tid)
#|        dst = os.path.join(repo, "art", "titles", tid + ".jpg")
#|        url = "art/titles/%s.jpg" % tid
#|        if src and have_pil:
#|            picture(src, dst, COVER)
#|            art_titles.append((url, dst))
#|            tstats["cover"] += 1
#|            return url, "cover"
#|        if have_pil and not a.no_placeholders:
#|            placeholder({"id": "title-" + tid.lower(), "title": game, "kind": "title_update", "section": "xbox360"}, dst)
#|            art_titles.append((url, dst))
#|            tstats["placeholder"] += 1
#|            return url, "placeholder cover"
#|        return None, None
#|    tu_notes = []
#|    for n, e in loaded:
#|        e.setdefault("id", os.path.splitext(os.path.basename(n))[0].lower())
#|        it, bad, warn = live_check(e, os.path.basename(n))
#|        if it.get("id") in ids:
#|            bad.append("id: %s is used by another entry" % it["id"])
#|        if bad:
#|            problems += 1
#|            print("  %s: %s" % (n, "; ".join(bad)))
#|            continue
#|        ids.add(it["id"])
#|        iid = it["id"]
#|        pics = art_index.get(iid) or {"cover": None, "banner": None, "shots": []}
#|        made = []
#|        quiet = n.startswith(TU_DIR + "/")         # 2.3: pulled title updates are summed up, not listed one by one
#|        if any([pics["cover"], pics["banner"], pics["shots"]]) and not have_pil:
#|            print("  %s: pictures in raw_art need Pillow - run: py -m pip install pillow" % n)
#|            return 1
#|        kind = it.get("kind") or {"ports": "port", "homebrew": "homebrew"}.get(it.get("section"), "game")
#|        if kind == "title_update" and not pics["cover"] and not it.get("boxart_url") and it.get("title_id"):
#|            tid = it["title_id"]
#|            if tid not in title_art:
#|                title_art[tid] = title_cover(tid, re.sub(r"\s*\u00b7\s*Title Update \d+$", "", it["title"]))
#|            elif title_art[tid][1] == "its game's cover":
#|                tstats["game"] += 1
#|            if title_art[tid][0]:
#|                it["boxart_url"] = title_art[tid][0]
#|                made.append(title_art[tid][1])
#|        # 2.7: raw_art (yours) -> community_art/<id>, then community_art/<TITLEID> -> XboxUnity -> placeholder, per picture
#|        tid = it.get("title_id")
#|        com = [c for c in (comm_index.get(iid.lower()), comm_index.get(tid.lower()) if tid else None) if c]
#|        for key in (iid.lower(), (tid or "").lower()):
#|            cstats["unused"].discard(key)
#|        unity_raw = None
#|        if pics["cover"] and tid:                     # 2.6 and older copied XboxUnity's cover into raw_art
#|            for t in unity_known(tid):
#|                if same_file(t, pics["cover"]):
#|                    unity_raw = pics["cover"]
#|                    break
#|        credit = None
#|        com_cover = next((c for c in com if c["cover"]), None)
#|        if kind != "title_update" and com_cover and pics["cover"] and not unity_raw:
#|            cstats["beaten"].append(iid)
#|        if kind != "title_update" and com_cover and (not pics["cover"] or unity_raw):
#|            pics = dict(pics, cover=com_cover["cover"])
#|            credit = credit or com_cover["credit"]
#|            made.append("cover from community_art")
#|            cstats["cover"] += 1
#|            unity_raw = None
#|        if not pics["banner"]:
#|            com_banner = next((c for c in com if c["banner"]), None)
#|            if com_banner:
#|                pics = dict(pics, banner=com_banner["banner"])
#|                credit = credit or com_banner["credit"]
#|                made.append("banner from community_art")
#|                cstats["banner"] += 1
#|        if not pics["shots"]:
#|            com_shots = next((c for c in com if c["shots"]), None)
#|            if com_shots:
#|                pics = dict(pics, shots=com_shots["shots"])
#|                credit = credit or com_shots["credit"]
#|                cstats["shots"] += len(com_shots["shots"])
#|        if credit:
#|            cstats["entries"] += 1
#|            if not it.get("art_by"):
#|                it["art_by"] = credit
#|        if unity_raw:
#|            made.append("cover from XboxUnity")
#|        if (kind != "title_update" and not pics["cover"] and not it.get("boxart_url") and it.get("title_id") and have_pil and a.unity_covers != "off" and
#|                (a.unity_covers == "all" or kind in ("game", "title_update", "dlc") or it.get("section") in COVER_SECTIONS)):
#|            # 2.4: the same XboxUnity cover for Xbox 360 and Original Xbox entries (an XBE's title ID works the same as a
#|            # XEX's: 5454000E GTA III, 54540073 Vice City, 545400A3 / 54540086 San Andreas); one pull_all_tus.bat already
#|            # fetched (raw_art/titles/<TID>) is used without asking again. 2.7: kept in raw_art/titles only (a copy in
#|            # raw_art would beat community art later); raw_art/xboxunity is pushed with the repo, raw_art/titles is not
#|            known = unity_known(tid)
#|            have = known[0] if known else None
#|            from_titles = bool(have) and not have.startswith(unity_dir + os.sep)
#|            if from_titles:
#|                import shutil                             # pulled into the local cache: keep a copy that is pushed
#|                os.makedirs(unity_dir, exist_ok=True)
#|                keep = os.path.join(unity_dir, tid + os.path.splitext(have)[1].lower().replace(".jpeg", ".jpg"))
#|                shutil.copyfile(have, keep)
#|                have = keep
#|            if have:
#|                pics = dict(pics, cover=have)
#|                made.append("cover from XboxUnity")
#|                # raw_art/titles = pulled by pull_tus / pull_all_tus; raw_art/xboxunity = fetched earlier (this build or
#|                # a past one) for this title ID, so entries that share a game's ID ask XboxUnity once
#|                k = "reused" if from_titles else "shared"
#|                ustats[k] = ustats.get(k, 0) + 1
#|            elif ustats["unreachable"] < 2 and unity_fetch_cover(unity_dir, iid, tid, ucache, a, ustats, dst=os.path.join(unity_dir, tid + ".jpg")):
#|                pics = dict(pics, cover=os.path.join(unity_dir, tid + ".jpg"))
#|                made.append("cover from XboxUnity")
#|        if pics["cover"]:
#|            picture(pics["cover"], os.path.join(repo, "art", iid + "_cover.jpg"), COVER)
#|            it["boxart_url"] = "art/%s_cover.jpg" % iid
#|            art.append(("art/%s_cover.jpg" % iid, os.path.join(repo, "art", iid + "_cover.jpg")))
#|            if not any(m.startswith("cover from") for m in made):
#|                made.append("cover")
#|            if it.get("title_id") and kind in ("game", "title_update"):
#|                tid_cover.setdefault(it["title_id"], it["boxart_url"])
#|            if kind not in ("title_update", "dlc"):           # 2.7: full size, for Download Artwork (Aurora)
#|                hd_picture(pics["cover"], os.path.join(repo, "art", "hd", iid + "_cover.jpg"))
#|                it["cover_hd_url"] = "art/hd/%s_cover.jpg" % iid
#|                hd_keep.add(iid + "_cover.jpg")
#|        elif not it.get("boxart_url") and have_pil and not a.no_placeholders:
#|            placeholder(it, os.path.join(repo, "art", iid + "_cover.jpg"))
#|            it["boxart_url"] = "art/%s_cover.jpg" % iid
#|            it["cover_placeholder"] = True                    # 2.7: never put over a dashboard's own cover
#|            art.append(("art/%s_cover.jpg" % iid, os.path.join(repo, "art", iid + "_cover.jpg")))
#|            made.append("placeholder cover")
#|            ustats["placeholders"] += 1
#|        if pics["banner"]:
#|            picture(pics["banner"], os.path.join(repo, "art", iid + "_banner.jpg"), BANNER)
#|            it["banner_url"] = "art/%s_banner.jpg" % iid
#|            art.append(("art/%s_banner.jpg" % iid, os.path.join(repo, "art", iid + "_banner.jpg")))
#|            made.append("banner")
#|        if pics["shots"]:
#|            it["screenshots"] = []
#|            for k, sp in enumerate(pics["shots"], 1):
#|                picture(sp, os.path.join(repo, "shots", "%s_%d.jpg" % (iid, k)), SHOT)
#|                it["screenshots"].append("shots/%s_%d.jpg" % (iid, k))
#|                shots_made += 1
#|            made.append("%d screenshot%s" % (len(pics["shots"]), "" if len(pics["shots"]) == 1 else "s"))
#|        if a.check_links:
#|            size, range_ok, final, note = probe(it["archive_url"], a.timeout)
#|            if size is None:
#|                warn.append("archive_url: %s" % (note or "no answer"))
#|            else:
#|                if "size_bytes" in it and it["size_bytes"] != size:
#|                    warn.append("size_bytes says %s, the server says %s - using the server's" % (format(it["size_bytes"], ","), format(size, ",")))
#|                it["size_bytes"] = size
#|                if not range_ok:
#|                    warn.append("the server doesn't do Range: no resume, one connection")
#|                if a.compute_sha256 and "sha256" not in it:
#|                    try:
#|                        it["sha256"] = compute_sha256(it["archive_url"], size, a.timeout)
#|                    except (urllib.error.URLError, OSError) as x:
#|                        warn.append("couldn't hash it: %s" % x)
#|        items.append(it)
#|        if quiet:
#|            tstats["entries"] += 1
#|            tstats["tids"].add(it.get("title_id"))
#|            if any(w.startswith("no sha256 or sha1") for w in warn):    # 2.5: summed up below instead of one note each
#|                tstats["nohash"] = tstats.get("nohash", 0) + 1
#|                warn = [w for w in warn if not w.startswith("no sha256 or sha1")]
#|            tu_notes += ["%s: %s" % (iid, w) for w in warn]
#|            continue
#|        print("  %-22s %-9s %s%s" % (iid, it["section"], it["title"], " (+ %s)" % ", ".join(made) if made else ""))
#|        for w in warn:
#|            print("      note: %s" % w)
#|    if tstats["entries"]:
#|        bits = ["%s for %s game%s" % (format(tstats["entries"], ","), format(len(tstats["tids"]), ","), "" if len(tstats["tids"]) == 1 else "s")]
#|        cov = []
#|        if tstats["cover"]:
#|            cov.append("%s cover%s" % (format(tstats["cover"], ","), "" if tstats["cover"] == 1 else "s"))
#|        if tstats["placeholder"]:
#|            cov.append("%s placeholder%s" % (format(tstats["placeholder"], ","), "" if tstats["placeholder"] == 1 else "s"))
#|        if cov:
#|            bits.append("game covers: " + ", ".join(cov) + (" (in art_pack.zip)" if a.pack_title_covers else " (the store fetches each one when it's shown)"))
#|        if tstats.get("nohash"):
#|            bits.append("%s without a hash (XboxUnity's hashes aren't the files' SHA-1s; the store checks each file's header "
#|                        "before installing it)" % format(tstats["nohash"], ","))
#|        print("  title updates (entries\\%s): %s" % (TU_DIR, "; ".join(bits)))
#|        for w in tu_notes[:5]:
#|            print("      note: %s" % w)
#|        if len(tu_notes) > 5:
#|            print("      ... %d more notes on title update entries" % (len(tu_notes) - 5))
#|        if tstats["missing"]:
#|            print("      %s game%s have no cover yet - pull_all_tus.bat (or pull_tus.bat) fetches them" % (
#|                format(len(tstats["missing"]), ","), "" if len(tstats["missing"]) == 1 else "s"))
#|    ustats["placeholders"] += tstats["placeholder"]       # 2.3: + the one-per-game placeholders title updates share
#|    if ustats["fetched"] or ustats["none_tids"] or ustats["unreachable"] or ustats["placeholders"] or ustats.get("reused") or ustats.get("shared"):
#|        bits = []
#|        if ustats["fetched"]:
#|            bits.append("%d cover%s fetched (kept in raw_art)" % (ustats["fetched"], "" if ustats["fetched"] == 1 else "s"))
#|        if ustats.get("reused"):
#|            bits.append("%d taken from raw_art\\titles (pulled before, not asked again)" % ustats["reused"])
#|        if ustats.get("shared"):
#|            bits.append("%d already in raw_art\\xboxunity (not asked again)" % ustats["shared"])
#|        if ustats["none_tids"]:
#|            bits.append("%d title%s without a cover there" % (len(ustats["none_tids"]), "" if len(ustats["none_tids"]) == 1 else "s"))
#|        if ustats.get("errors"):
#|            bits.append("XboxUnity isn't answering cover requests properly (%s) - stopped asking for this build; nothing was "
#|                        "marked as missing, so the next build asks again" % ustats["why"].replace("error: ", ""))
#|        elif ustats["unreachable"]:
#|            bits.append("XboxUnity not reachable (%s) - tried again next build" % ustats["why"].replace("unreachable: ", ""))
#|        if ustats["placeholders"]:
#|            bits.append("%d placeholder cover%s made" % (ustats["placeholders"], "" if ustats["placeholders"] == 1 else "s"))
#|        print("  covers: " + "; ".join(bits))
#|    if comm_index:                                # 2.7
#|        bits = []
#|        if cstats["cover"]:
#|            bits.append("%d cover%s" % (cstats["cover"], "" if cstats["cover"] == 1 else "s"))
#|        if cstats["banner"]:
#|            bits.append("%d banner%s" % (cstats["banner"], "" if cstats["banner"] == 1 else "s"))
#|        if cstats["shots"]:
#|            bits.append("%d screenshot%s" % (cstats["shots"], "" if cstats["shots"] == 1 else "s"))
#|        print("  community_art: %s%s" % (", ".join(bits) or "nothing used", " (%d credited)" % cstats["entries"] if cstats["entries"] else ""))
#|        for iid in cstats["beaten"][:5]:
#|            print("      note: %s - raw_art's cover comes first; if raw_art\\%s_cover.* came from XboxUnity (build_catalog 2.6 "
#|                  "and older copied it there), delete it so community_art\\%s is used" % (iid, iid, iid))
#|        unused = sorted(k for k in cstats["unused"] if not TID.match(k))
#|        for k in unused[:5]:
#|            print("      note: community_art\\%s matches no entry id (folder names are entry ids or 8-hex title IDs)" % k)
#|    try:
#|        with open(ucache_path + ".part", "w", encoding="utf-8") as f:
#|            json.dump(ucache, f, indent=1, sort_keys=True)
#|        os.replace(ucache_path + ".part", ucache_path)
#|    except OSError:
#|        pass
#|    if problems and not a.keep_going:
#|        print("Stopped: %d entr%s with problems (fix them, or --keep-going to leave them out). Nothing was written." % (problems, "y" if problems == 1 else "ies"))
#|        return 1
#|    labels_apply(repo, items, a, time.strftime("%Y-%m-%d"))   # 2.14: categories, regions, copies, best sellers
#|    ranks = {}
#|    for it in items:
#|        r = it.get("featured_rank", 0)
#|        if r:
#|            ranks.setdefault(r, []).append(it["id"])
#|    for r, who in sorted(ranks.items()):
#|        if len(who) > 1:
#|            print("  note: featured_rank %d is used by %s - they show in file order" % (r, ", ".join(who)))
#|    # the XboxUnity game directory (pull_titles.bat): each game's cover the way the store shows it, in art/titles
#|    try:
#|        idoc, ititles = index_load(repo)
#|    except ValueError as x:
#|        print("Stopped: %s. Nothing was written." % x)
#|        return 1
#|    isha = icount = icov = 0
#|    if idoc is not None:
#|        have_rel = {u for u, _ in art_titles}
#|        for t in ititles:
#|            tid = t["title_id"]
#|            rel = "art/titles/%s.jpg" % tid
#|            dst = os.path.join(repo, "art", "titles", tid + ".jpg")
#|            t.pop("cover_url", None)
#|            src = tid_raw_cover(repo, tid)
#|            if src and have_pil:
#|                if rel not in acache_new:
#|                    picture(src, dst, COVER)
#|                t["cover_url"] = rel
#|            elif isinstance(acache_new.get(rel), list) and acache_new[rel][0] != "placeholder":
#|                t["cover_url"] = rel
#|            elif os.path.exists(dst) and isinstance(acache.get(rel), list) and acache[rel][0] != "placeholder":
#|                acache_new[rel] = acache[rel]                # a cover made before; its source isn't on this PC
#|                t["cover_url"] = rel
#|            if t.get("cover_url"):
#|                icov += 1
#|                if rel not in have_rel:
#|                    art_titles.append((rel, dst))
#|                    have_rel.add(rel)
#|        isha, icount = index_write(repo, ititles, idoc.get("source") or "XboxUnity title list (metadata only - no download links)")
#|        print("  game directory (%s): %s games, %s with a cover" % (INDEX_FILE, format(icount, ","), format(icov, ",")))
#|    # 2.3: compact, one item per line - about a third smaller than indented, and still easy to diff
#|    head = json.dumps({"schema": "artemis.catalog/1", "catalog_id": a.catalog_id, "name": a.name}, ensure_ascii=False, separators=(",", ":"))
#|    body = head[:-1] + ',"items":[\n' + ",\n".join(json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items) + "\n]}\n"
#|    cpath = os.path.join(repo, "catalog.json")
#|    with open(cpath + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write(body)
#|    os.replace(cpath + ".part", cpath)
#|    ppath = os.path.join(repo, "art_pack.zip")
#|    title_keep = {os.path.basename(p) for _, p in art_titles}
#|    if a.pack_title_covers:
#|        art = art + art_titles
#|    # 2.13: the pack stops at --pack-max-mb (GitHub refuses a file over 100 MiB); art/ keeps every picture either way
#|    cap = None if a.pack_max_mb < 0 else int(a.pack_max_mb * (1 << 20))
#|    pq = None
#|    if art and cap != 0:                     # 2.14: every picture, saved again at a lower JPEG quality when needed
#|        pack, left_out, pq = pack_fit(art, items, cap, have_pil and not a.no_pack_recompress)
#|    else:
#|        pack, left_out = [], list(art)
#|    if pack:
#|        pack_zip(ppath, pack, dict(art))
#|        if os.path.getsize(ppath) > (cap if cap is not None else GITHUB_FILE_MAX):
#|            print("  note: art_pack.zip is %s bytes - over %s" % (format(os.path.getsize(ppath), ","),
#|                  "the --pack-max-mb limit" if cap is not None else "GitHub's 100 MiB limit: the push will be refused"))
#|    elif os.path.exists(ppath):
#|        os.remove(ppath)                     # no pictures in the pack: no pack, and version.txt names none
#|    # pictures no entry uses any more
#|    for sub, keep in (("art", {os.path.basename(p) for _, p in art}), (os.path.join("art", "titles"), title_keep), (os.path.join("art", "hd"), hd_keep),
#|                      ("shots", {os.path.basename(s) for it in items for s in it.get("screenshots", []) if s.startswith("shots/")})):
#|        d = os.path.join(repo, sub)
#|        if os.path.isdir(d):
#|            for n in os.listdir(d):
#|                if n.lower().endswith(".jpg") and n not in keep:
#|                    os.remove(os.path.join(d, n))
#|    try:
#|        with open(acache_path + ".part", "w", encoding="utf-8") as f:
#|            json.dump(acache_new, f, separators=(",", ":"), sort_keys=True)
#|        os.replace(acache_path + ".part", acache_path)
#|    except OSError:
#|        pass
#|    csha = sha256_file(cpath)
#|    psha, psize = (sha256_file(ppath), os.path.getsize(ppath)) if pack else ("", 0)
#|    vpath = os.path.join(repo, "version.txt")
#|    built = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
#|    own = ("version", "catalog_sha256", "art_pack_sha256", "art_pack_size", "items", "built", "index_sha256", "index_titles",
#|           "art_pack_pictures", "art_pack_quality")
#|    foreign = []                                     # other tools' lines (build_dlc: dlc_*, build_ia: ia_*): kept as they are
#|    try:
#|        with open(vpath, encoding="utf-8") as f:
#|            old = f.read()
#|        if ("catalog_sha256=" + csha) in old and ("art_pack_sha256=" + psha) in old and (not isha or ("index_sha256=" + isha) in old):
#|            m = re.search(r"^built=(\S+)", old, re.M)
#|            built = m.group(1) if m else built
#|        foreign = [ln for ln in old.splitlines() if "=" in ln and not ln.lstrip().startswith("#") and ln.split("=", 1)[0].strip() not in own]
#|    except OSError:
#|        pass
#|    ver = hashlib.sha256((csha + psha + (isha or "")).encode()).hexdigest()[:12]
#|    with open(vpath, "w", encoding="utf-8", newline="\n") as f:
#|        f.write("# Artemis360-Catalog - read by the store at every start; made by build_catalog.py %s (created by V\u00a3XN\u00d8IR)\n" % VERSION)
#|        f.write("version=%s\ncatalog_sha256=%s\nart_pack_sha256=%s\nart_pack_size=%d\nitems=%d\nbuilt=%s\n" % (ver, csha, psha, psize, len(items), built))
#|        if isha:
#|            f.write("index_sha256=%s\nindex_titles=%d\n" % (isha, icount))
#|        if pack:                                     # 2.14: for people reading the file; the store doesn't need them
#|            f.write("art_pack_pictures=%d\n" % len(pack))
#|            if pq:
#|                f.write("art_pack_quality=%d\n" % pq)
#|        f.write("".join(ln + "\n" for ln in foreign))
#|    print("Wrote catalog.json (%d item%s, %s bytes), %s, %d screenshot%s, version.txt (version %s)." % (
#|        len(items), "" if len(items) == 1 else "s", format(len(body.encode("utf-8")), ","),
#|        ("art_pack.zip (%d picture%s, %s bytes)" % (len(pack), "" if len(pack) == 1 else "s", format(psize, ",")) if pack else
#|         "no art_pack.zip (--pack-max-mb 0)" if art else "no art_pack.zip (no pictures in raw_art yet)"),
#|        shots_made, "" if shots_made == 1 else "s", ver))
#|    if pq and not left_out:                          # 2.14
#|        print("  art_pack.zip holds all %s pictures, saved again at JPEG quality %d so it stays under %s MiB (GitHub "
#|              "refuses files over 100 MiB); art/ keeps them at full quality." % (format(len(pack), ","), pq, "%g" % a.pack_max_mb))
#|    if pack:
#|        gitignore_fix(repo, a.leave_gitignore)       # 2.14: an art_pack.zip line there kept the pack off GitHub
#|    if left_out and pack:                            # 2.13
#|        print("  art_pack.zip holds %s of %s pictures (it stops at %s MiB: GitHub refuses files over 100 MiB); the other %s "
#|              "stay in art/ and the store fetches each the first time it's shown." % (
#|                  format(len(pack), ","), format(len(art), ","), "%g" % a.pack_max_mb, format(len(left_out), ",")))
#|    print("Next: commit and push the folder (catalog.json, version.txt%s%s). Consoles pick it up at their next start." % (
#|        ", art_pack.zip, art/ (with art/hd), shots/" if art else "", ", %s, art/titles/" % INDEX_FILE if isha else ""))
#|    return 0
#|
#|
#|# ------------------------------------------------------------------ 2.2: title updates from XboxUnity
#|TU_LIST = "tu_titles.txt"
#|TU_TEMPLATE = """# tu_titles.txt - the games pull_tus.bat gets official title updates for (from XboxUnity).
#|# One title ID per line. Add disc media IDs after it to get only the updates for those discs;
#|# with none, every disc version XboxUnity knows gets its newest update.
#|# '#' starts a comment.
#|#
#|# Remove the # at the start of a line below to use it:
#|#
#|#415608C3              # Call of Duty: Black Ops II, every disc version
#|#415608C3 05C7492A     # Black Ops II, just the disc with media ID 05C7492A
#|#
#|# Your game's media ID: Artemis shows it next to each title update on the game's page
#|# ("disc ..."), and Aurora shows it under the game's details.
#|"""
#|TU_HDR = 0x491          # enough of the STFS header for the fields read below
#|
#|
#|def tu_titles(path):
#|    """-> ([(title ID, set of media IDs or None, line number)], [(line number, text that isn't a title ID)])"""
#|    out, other = [], []
#|    with open(path, encoding="utf-8-sig") as f:
#|        for no, line in enumerate(f, 1):
#|            line = line.split("#", 1)[0].strip()
#|            if not line:
#|                continue
#|            bits = line.replace(",", " ").split()
#|            if TID.match(bits[0]) and all(TID.match(b) for b in bits[1:]):
#|                media = {b.upper() for b in bits[1:]} or None
#|                for k, (t, m, _) in enumerate(out):
#|                    if t == bits[0].upper():          # the same game twice: the media lists add up
#|                        out[k] = (t, None if m is None or media is None else m | media, out[k][2])
#|                        break
#|                else:
#|                    out.append((bits[0].upper(), media, no))
#|            else:
#|                other.append((no, line))
#|    return out, other
#|
#|
#|def tu_header(b):
#|    """the fields of a title update's STFS header, or None when it isn't one"""
#|    if len(b) < TU_HDR or b[:4] not in (b"LIVE", b"PIRS", b"CON "):
#|        return None
#|    be = lambda o: int.from_bytes(b[o:o + 4], "big")
#|    name = b[0x411:0x491].decode("utf-16-be", "replace").split("\x00", 1)[0].strip()
#|    return {"magic": b[:4].decode("ascii").strip(), "content_type": be(0x344), "media_id": "%08X" % be(0x354),
#|            "version": be(0x358), "base_version": "%08X" % be(0x35C), "title_id": "%08X" % be(0x360), "name": name}
#|
#|
#|def tu_disposition(cd):
#|    if not cd:
#|        return None
#|    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd) or re.search(r'filename\s*=\s*"([^"]+)"', cd) or \
#|        re.search(r"filename\s*=\s*([^;]+)", cd)
#|    if not m:
#|        return None
#|    return os.path.basename(urllib.parse.unquote(m.group(1).strip().strip('"')).replace("\\", "/"))
#|
#|
#|TU_DIR = "title_updates"                 # 2.3: entries\title_updates\ - what pull_tus.bat / pull_all_tus.bat write
#|RAW_TITLES = ("raw_art", "titles")       # 2.3: one cover per title ID as XboxUnity sent it (a cache: not pushed)
#|RAW_UNITY = ("raw_art", "xboxunity")     # 2.7: XboxUnity covers by title ID that build.bat fetched (pushed with the repo)
#|
#|
#|def tid_raw_cover(repo, tid):
#|    """2.8: a title ID's XboxUnity cover already on this PC: raw_art/titles (pull_tus / pull_all_tus; not pushed), then
#|    raw_art/xboxunity (build.bat 2.7 and newer; pushed, so it's there on any PC with the repo) -> path or None"""
#|    for d in (os.path.join(repo, *RAW_TITLES), os.path.join(repo, *RAW_UNITY)):
#|        for x in (".jpg", ".png", ".jpeg"):
#|            p = os.path.join(d, tid + x)
#|            if os.path.exists(p):
#|                return p
#|    return None
#|PULL_GIVE_UP = 10                        # connection failures in a row before a full pull stops asking
#|
#|
#|class UnityDown(Exception):
#|    pass
#|
#|
#|class Unity:
#|    """Requests to XboxUnity from any number of threads: one shared pace (rate per second), retries with
#|    backoff on 429 / 5xx / dropped connections (Retry-After honoured, and the pace halves each time), and
#|    a stop once `give_up` connections in a row have failed. XboxUnity is a community site: be gentle."""
#|
#|    def __init__(self, base, rate, timeout, give_up):
#|        import threading
#|        self.base, self.timeout, self.give_up = base, timeout, give_up
#|        local = urllib.parse.urlsplit(base).hostname in ("127.0.0.1", "localhost")    # the tests' stand-in only
#|        self.gap = 1.0 / max(0.5, min(float(rate), 1000.0 if local else 10.0))
#|        self.next_t = 0.0
#|        self.lock = threading.Lock()
#|        self.fails = 0
#|        self.down = None
#|        self.stop = threading.Event()
#|        self.requests = self.retries = self.slowdowns = 0
#|
#|    def _turn(self):
#|        with self.lock:
#|            now = time.monotonic()
#|            t = max(now, self.next_t)
#|            self.next_t = t + self.gap
#|        if t > now:
#|            time.sleep(t - now)
#|
#|    def _slow(self, wait):
#|        with self.lock:
#|            self.gap = min(self.gap * 2, 2.0)
#|            self.slowdowns += 1
#|            self.next_t = max(self.next_t, time.monotonic() + min(wait, 120))
#|
#|    def fetch(self, url, headers=None, limit=4 << 20, sink=None, deadline=0, attempts=4):
#|        """-> (status, body (at most `limit` bytes; b"" with sink), response headers, final url).
#|        2.5: deadline = seconds the whole request may take (0: no limit); attempts = tries in all."""
#|        h = {"User-Agent": UA, "Accept": "*/*", "Referer": "http://xboxunity.net/"}
#|        h.update(headers or {})
#|        last = None
#|        for attempt in range(attempts):
#|            if self.stop.is_set():
#|                raise KeyboardInterrupt
#|            if self.down:
#|                raise UnityDown(self.down)
#|            self._turn()
#|            with self.lock:
#|                self.requests += 1
#|            try:
#|                with UNITY_OPENER.open(urllib.request.Request(url, headers=h), timeout=self.timeout) as r:    # 2.6
#|                    if sink:
#|                        while True:
#|                            b = r.read(1 << 20)
#|                            if not b:
#|                                break
#|                            sink(b)
#|                        body = b""
#|                    else:
#|                        body = read_capped(r, limit, time.monotonic() + deadline) if deadline else r.read(limit)
#|                    with self.lock:
#|                        self.fails = 0
#|                    return r.status, body, r.headers, r.geturl()
#|            except urllib.error.HTTPError as x:
#|                if x.code in (429, 502, 503, 504) and attempt < attempts - 1:
#|                    ra = (x.headers.get("Retry-After") or "").strip() if x.headers else ""
#|                    self._slow(float(ra) if ra.isdigit() else 2 ** attempt)
#|                    with self.lock:
#|                        self.retries += 1
#|                    last = x
#|                    continue
#|                raise
#|            except (urllib.error.URLError, OSError) as x:
#|                if not is_conn_error(x):          # 2.6: "no host given" and the like: not XboxUnity being down, no retry
#|                    raise
#|                last = x
#|                with self.lock:
#|                    self.fails += 1
#|                    if self.fails >= self.give_up and not self.down:
#|                        self.down = str(getattr(x, "reason", x))
#|                    self.retries += 1
#|                if self.down:
#|                    raise UnityDown(self.down)
#|                if attempt < attempts - 1:
#|                    time.sleep(min(2 ** attempt, 8))
#|        if isinstance(last, urllib.error.HTTPError):
#|            raise last
#|        raise UnityDown(str(getattr(last, "reason", last)))
#|
#|    def json(self, page):
#|        st, body, hd, fin = self.fetch(self.base + page)
#|        return json.loads(body.decode("utf-8", "replace") or "{}") or {}
#|
#|
#|class Progress:
#|    """a progress line every 5 seconds (and at the end) for long phases"""
#|
#|    def __init__(self, label, total, show):
#|        self.label, self.total, self.done, self.show = label, total, 0, show
#|        self.t0 = self.last = time.monotonic()
#|
#|    def step(self):
#|        self.done += 1
#|        now = time.monotonic()
#|        if self.show and (now - self.last >= 5 or self.done == self.total):
#|            self.last = now
#|            el = now - self.t0
#|            left = el / self.done * (self.total - self.done)
#|            print("    %s: %s of %s%s" % (self.label, format(self.done, ","), format(self.total, ","),
#|                                       " (about %s left)" % secs_text(left) if self.done < self.total and el > 4 else ""), flush=True)
#|
#|
#|def secs_text(s):
#|    s = int(s + 0.5)
#|    return "%d s" % s if s < 90 else "%d min" % ((s + 30) // 60)
#|
#|
#|def run_pool(items, fn, workers, un, prog, tick=None):
#|    """fn(item) on up to `workers` threads -> [result or the exception it raised], in the items' order.
#|    Ctrl+C stops it (the threads finish the request they're in, nothing new starts)."""
#|    import concurrent.futures as cf
#|    out = [None] * len(items)
#|    if not items:
#|        return out
#|    ex = cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))))
#|    futs = {ex.submit(fn, it): k for k, it in enumerate(items)}
#|    pending = set(futs)
#|    try:
#|        while pending:
#|            done, pending = cf.wait(pending, timeout=0.5, return_when=cf.FIRST_COMPLETED)   # short waits: Ctrl+C gets through
#|            if tick:
#|                tick()
#|            for f in done:
#|                try:
#|                    out[futs[f]] = f.result()
#|                except Exception as x:              # noqa: BLE001 - reported per item
#|                    out[futs[f]] = x
#|                prog.step()
#|    except KeyboardInterrupt:
#|        un.stop.set()
#|        for f in pending:
#|            f.cancel()
#|        ex.shutdown(wait=True)
#|        raise
#|    ex.shutdown(wait=True)
#|    return out
#|
#|
#|def tu_probe(un, url):
#|    """-> (info dict or None, why). One small Range request: the exact size, the file name the server
#|    gives it, and the STFS header (title ID, disc media ID, base version, version, name)."""
#|    try:
#|        st, head, hd, fin = un.fetch(url, {"Range": "bytes=0-%d" % (TU_HDR - 1)}, limit=TU_HDR)
#|    except urllib.error.HTTPError as x:
#|        return None, "the download answered %d" % x.code
#|    except UnityDown as x:
#|        return None, "unreachable: %s" % x
#|    cr, cl = hd.get("Content-Range") or "", hd.get("Content-Length")
#|    if st == 206 and "/" in cr and cr.rsplit("/", 1)[1].strip().isdigit():
#|        size = int(cr.rsplit("/", 1)[1])
#|    elif st == 200 and cl and cl.isdigit():
#|        size = int(cl)
#|    else:
#|        size = None
#|    name = tu_disposition(hd.get("Content-Disposition"))
#|    if not name:
#|        last = os.path.basename(urllib.parse.urlsplit(fin).path)
#|        if last and not last.lower().endswith((".php", ".asp", ".aspx", ".html")):
#|            name = urllib.parse.unquote(last)
#|    h = tu_header(head)
#|    if not h:
#|        return None, "the download isn't an Xbox package (no LIVE/PIRS header)"
#|    if h["magic"] == "CON":
#|        return None, "the download is a CON package, not an official (LIVE/PIRS) title update"
#|    if h["content_type"] != 0x000B0000:
#|        return None, "the download isn't a title update (content type %08X)" % h["content_type"]
#|    if not size:
#|        return None, "the server didn't say how big the file is"
#|    h.update({"size": size, "file": name if name and FATX_NAME.match(name) and not name.endswith((" ", ".")) else None,
#|              "server_name": name})
#|    return h, "ok"
#|
#|
#|def tu_hash(un, url):
#|    """-> (sha1 upper, sha256 lower, size) of the whole file"""
#|    h1, h2, n = hashlib.sha1(), hashlib.sha256(), [0]
#|
#|    def sink(b):
#|        h1.update(b)
#|        h2.update(b)
#|        n[0] += len(b)
#|    un.fetch(url, sink=sink)
#|    return h1.hexdigest().upper(), h2.hexdigest(), n[0]
#|
#|
#|def tu_title_cover(un, repo, tid, cache, refresh):
#|    """one cover for a title ID into raw_art\\titles\\<TID>.jpg (the same choice as build.bat makes:
#|    official first, then the best rated). -> "got" / "have" / "none" / "error: why".
#|    2.5: "none" (remembered for 30 days) only when XboxUnity answered properly that it has no cover; an HTTP error,
#|    a timeout or a listed cover that won't download is an "error" and is asked again next time."""
#|    import io
#|    dst = os.path.join(repo, *RAW_TITLES, tid + ".jpg")
#|    if os.path.exists(dst):
#|        return "have"
#|    if none_fresh(cache.get(tid), refresh):
#|        return "none"
#|    try:
#|        from PIL import Image
#|    except ImportError:
#|        return "error: Pillow isn't installed"
#|    try:
#|        st, body, hd, fin = un.fetch(un.base + "CoverInfo.php?titleid=" + tid, deadline=COVER_DEADLINE, attempts=2)
#|        covers = (json.loads(body.decode("utf-8", "replace") or "{}") or {}).get("Covers") or []
#|    except urllib.error.HTTPError as x:
#|        return "error: CoverInfo.php answered %d" % x.code
#|    except urllib.error.URLError as x:
#|        return "error: CoverInfo.php: %s" % x.reason
#|    except ValueError:
#|        return "error: CoverInfo.php didn't answer with a cover list"
#|    covers = sorted(covers, key=lambda c: str(c.get("UploadedDate") or ""), reverse=True)
#|    covers = sorted(covers, key=lambda c: (str(c.get("Official")) != "1", -int(c.get("Rating") or 0) if str(c.get("Rating") or "0").isdigit() else 0))
#|    urls = []
#|    assets = getattr(un, "assets", UNITY_ASSETS)
#|    for c in covers[:2]:
#|        cid = str(c.get("CoverID") or "")
#|        if cid.isdigit():                         # 2.6: straight from the picture server, then Cover.php (which redirects there)
#|            urls += [assets + "%s/%s/Cover.jpg" % (tid.upper(), cid), un.base + "Cover.php?size=large&cid=" + cid]
#|    urls += [un.base + "Cover.php?tid=%s&size=large" % tid]
#|    trouble = None
#|    for u in urls:
#|        where = "the picture server" if u.startswith(assets) else "Cover.php"
#|        try:
#|            st, body, hd, fin = un.fetch(u, deadline=COVER_DEADLINE, attempts=2)
#|        except urllib.error.HTTPError as x:
#|            trouble = trouble or "%s answered %d" % (where, x.code)
#|            continue
#|        except urllib.error.URLError as x:        # 2.6: an address it can't follow - try the next way
#|            trouble = trouble or "%s: %s" % (where, x.reason)
#|            continue
#|        except TimeoutError as x:
#|            trouble = trouble or "%s: %s" % (where, x)
#|            break
#|        try:
#|            with Image.open(io.BytesIO(body)) as im:
#|                im.load()
#|                if im.size[0] < 64 or im.size[1] < 64:
#|                    continue
#|                os.makedirs(os.path.dirname(dst), exist_ok=True)
#|                if body[:3] == b"\xff\xd8\xff":
#|                    with open(dst + ".part", "wb") as f:
#|                        f.write(body)
#|                else:
#|                    im.convert("RGB").save(dst + ".part", "JPEG", quality=95, progressive=False)
#|                os.replace(dst + ".part", dst)
#|                cache.pop(tid, None)
#|                return "got"
#|        except Exception:                           # noqa: BLE001 - not a picture Pillow reads
#|            continue
#|    if covers:
#|        return "error: the cover%s CoverInfo.php lists didn't download (%s)" % ("" if len(covers) == 1 else "s", trouble or "not a picture")
#|    if trouble:
#|        return "error: " + trouble
#|    cache[tid] = none_record()
#|    return "none"
#|
#|
#|def tu_game_titles(ed):
#|    """title ID -> the title of your own game entry for it (nicer than XboxUnity's short names)"""
#|    t = {}
#|    for n in sorted(os.listdir(ed)):
#|        if not n.lower().endswith(".json"):
#|            continue
#|        try:
#|            with open(os.path.join(ed, n), encoding="utf-8-sig") as f:
#|                e = json.load(f)
#|        except (OSError, ValueError):
#|            continue
#|        if isinstance(e, dict) and e.get("kind", "game") == "game" and isinstance(e.get("title_id"), str) and \
#|                isinstance(e.get("title"), str) and "_unity" not in e:
#|            t.setdefault(e["title_id"].upper(), e["title"])
#|    return t
#|
#|
#|def tu_write(path, e):
#|    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        json.dump(e, f, indent=2, ensure_ascii=False)
#|        f.write("\n")
#|    os.replace(path + ".part", path)
#|
#|
#|def tu_entry_files(ed):
#|    """-> {id: (path, entry)} of every pulled entry (with "_unity"), wherever it is, and the set of ids of
#|    your own entries (which a pull never overwrites or duplicates)"""
#|    pulled, own = {}, set()
#|    for d in (ed, os.path.join(ed, TU_DIR)):
#|        if not os.path.isdir(d):
#|            continue
#|        for n in sorted(os.listdir(d)):
#|            if not n.lower().endswith(".json"):
#|                continue
#|            p = os.path.join(d, n)
#|            try:
#|                with open(p, encoding="utf-8-sig") as f:
#|                    e = json.load(f)
#|            except (OSError, ValueError):
#|                continue
#|            if not isinstance(e, dict):
#|                continue
#|            iid = str(e.get("id") or n[:-5]).lower()
#|            if "_unity" in e:
#|                pulled[iid] = (p, e)
#|            else:
#|                own.add(iid)
#|    return pulled, own
#|
#|
#|def save_cache(path, cache):
#|    """2.5: safe while worker threads add to it - a snapshot first (list() / dict() copies are atomic in CPython;
#|    the values inside are replaced, never changed in place)"""
#|    for _ in range(5):
#|        try:
#|            snap = {k: (dict(v) if isinstance(v, dict) else v) for k, v in list(cache.items())}
#|            break
#|        except RuntimeError:
#|            continue
#|    else:
#|        return
#|    try:
#|        with open(path + ".part", "w", encoding="utf-8") as f:
#|            json.dump(snap, f, separators=(",", ":"), sort_keys=True)
#|        os.replace(path + ".part", path)
#|    except OSError:
#|        pass
#|
#|
#|def main_pull_tus(argv):
#|    ap = argparse.ArgumentParser(prog="build_catalog.py pull-tus",
#|                                 description="Make entries\\title_updates\\tu_*.json for the official title updates of the games in "
#|                                             "tu_titles.txt (or of every Xbox 360 game on XboxUnity with --all), with their covers.")
#|    ap.add_argument("repo", nargs="?", default=".", help="the catalog repo folder (default: here)")
#|    ap.add_argument("--titles", help="the list of title IDs (default: <repo>\\tu_titles.txt)")
#|    ap.add_argument("--all", "--all-unity-tus", dest="all", action="store_true",
#|                    help="every Xbox 360 game on XboxUnity that has title updates (pull_all_tus.bat)")
#|    ap.add_argument("--include-xbla", action="store_true", help="with --all: Xbox Live Arcade games too")
#|    ap.add_argument("--all-versions", action="store_true", help="every title update, not only the newest for each disc version")
#|    ap.add_argument("--verify-tus", choices=("first", "all", "off"), default="first",
#|                    help="first (default): download one title update once to check that XboxUnity's hash is the file's SHA-1; "
#|                         "all: download every one and record its SHA-1 and SHA-256; off: take XboxUnity's hash as it is")
#|    ap.add_argument("--no-covers", action="store_true", help="don't fetch the games' covers")
#|    ap.add_argument("--refresh-unity", action="store_true", help="ask again about games that had no cover, and every game's update list")
#|    ap.add_argument("--workers", type=int, default=6, help="requests in flight at once, 1-8 (default 6)")
#|    ap.add_argument("--rate", type=float, default=6, help="requests per second at most, 0.5-10 (default 6)")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
#|    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    print("build_catalog %s (title updates from XboxUnity) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
#|    repo = a.repo
#|    ed = os.path.join(repo, "entries")
#|    if not os.path.isdir(ed):
#|        print("No entries folder in %s." % repo)
#|        return 1
#|    workers = max(1, min(a.workers, 8))
#|    un = Unity(a.unity_base, a.rate, a.timeout, PULL_GIVE_UP if a.all else 2)
#|    un.assets = unity_assets_for(a)
#|    ucache_path = os.path.join(repo, ".unity_cache.json")
#|    try:
#|        with open(ucache_path, encoding="utf-8") as f:
#|            ucache = json.load(f)
#|    except (OSError, ValueError):
#|        ucache = {}
#|    try:
#|        return pull_tus_run(a, repo, ed, un, workers, ucache)
#|    except KeyboardInterrupt:
#|        print("\nStopped. Everything checked so far is kept: run it again to carry on from here.", flush=True)
#|        return 130
#|    finally:
#|        save_cache(ucache_path, ucache)
#|
#|
#|def pull_tus_run(a, repo, ed, un, workers, ucache):
#|    import datetime, shutil
#|    today = datetime.date.today().isoformat()
#|    every = float(os.environ.get("ARTEMIS_CACHE_SAVE_SECS", "60"))
#|    saved = [time.monotonic()]
#|
#|    def tick():                                  # 2.5: from the main thread, between results
#|        if time.monotonic() - saved[0] >= every:
#|            save_cache(os.path.join(repo, ".unity_cache.json"), ucache)
#|            saved[0] = time.monotonic()
#|    tcache = ucache.setdefault("title_updates", {})       # TitleUpdateID -> the file's size, name and header
#|    lcache = ucache.setdefault("titles", {})              # title ID -> XboxUnity's update list, and its Updates / NewestContent
#|    t0 = time.monotonic()
#|
#|    # 1. the games: tu_titles.txt, or XboxUnity's whole list
#|    names, unity_meta = {}, {}
#|    if a.all:
#|        print("  asking XboxUnity for its list of games...", flush=True)
#|        try:
#|            first = un.json("TitleList.php?page=0&count=100&search=&sort=3&direction=1&category=0&filter=0")
#|        except (UnityDown, urllib.error.HTTPError, ValueError) as x:
#|            print("  XboxUnity not reachable (%s) - nothing changed." % x)
#|            return 1
#|        pages = int(first.get("Pages") or 1)
#|        lists = [first] + run_pool(list(range(1, pages)), lambda n: un.json(
#|            "TitleList.php?page=%d&count=100&search=&sort=3&direction=1&category=0&filter=0" % n), workers, un,
#|            Progress("game list pages", max(pages - 1, 0), pages > 10))
#|        types = ("360", "XBLA") if a.include_xbla else ("360",)
#|        missing_pages = sum(1 for x in lists if not isinstance(x, dict))
#|        for lst in lists:
#|            if not isinstance(lst, dict):
#|                continue
#|            for it in lst.get("Items") or []:
#|                tid = str(it.get("TitleID") or "").upper()
#|                if not TID.match(tid) or str(it.get("TitleType")) not in types or not str(it.get("Updates") or "0").isdigit() or int(it.get("Updates")) < 1:
#|                    continue
#|                names[tid] = str(it.get("Name") or "").strip()
#|                unity_meta[tid] = {"updates": int(it["Updates"]), "newest": str(it.get("NewestContent") or ""),
#|                                   "covers": int(it.get("Covers") or 0) if str(it.get("Covers") or "0").isdigit() else 0}
#|        titles = [(t, None, 0) for t in sorted(names)]
#|        print("  XboxUnity: %s games with title updates (%s)%s" % (format(len(titles), ","), " + ".join(types),
#|              " - %d page%s of the list didn't come, those games are left as they were" % (missing_pages, "" if missing_pages == 1 else "s") if missing_pages else ""), flush=True)
#|    else:
#|        lst = a.titles or os.path.join(repo, TU_LIST)
#|        if not os.path.exists(lst):
#|            with open(lst, "w", encoding="utf-8", newline="\r\n") as f:
#|                f.write(TU_TEMPLATE)
#|            print("Made %s - add your games' title IDs to it (one per line), then run this again." % lst)
#|            return 1
#|        titles, other = tu_titles(lst)
#|        for no, text in other:
#|            hint = ""
#|            try:
#|                found = un.json("TitleList.php?page=0&count=5&search=%s&sort=3&direction=1&category=0&filter=0" % urllib.parse.quote(text)).get("Items") or []
#|                hint = "; ".join("%s %s" % (x.get("TitleID"), x.get("Name")) for x in found[:5] if x.get("TitleID"))
#|            except (UnityDown, urllib.error.HTTPError, ValueError):
#|                pass
#|            print("  line %d: \"%s\" isn't a title ID%s" % (no, text, " - XboxUnity has: " + hint if hint else ""))
#|        if not titles:
#|            print("No title IDs in %s yet." % lst)
#|            return 1
#|    few = len(titles) <= 20
#|
#|    # 2. each game's update list (a full pull asks again only for games whose Updates / NewestContent changed)
#|    def ask(t):
#|        tid = t[0]
#|        m = unity_meta.get(tid)
#|        c = lcache.get(tid)
#|        if m and c and not a.refresh_unity and c.get("updates") == m["updates"] and c.get("newest") == m["newest"] and "medias" in c:
#|            return c["medias"], True
#|        info = un.json("TitleUpdateInfo.php?titleid=" + tid)
#|        medias = []
#|        for md in info.get("MediaIDS") or []:
#|            mid = str(md.get("MediaID") or "").upper()
#|            if not TID.match(mid):
#|                continue
#|            ups = [[str(u.get("TitleUpdateID")), int(u.get("Version")), str(u.get("BaseVersion") or ""), str(u.get("hash") or "").upper(),
#|                    str(u.get("UploadDate") or "")[:10], str(u.get("Name") or "").strip()]
#|                   for u in md.get("Updates") or [] if str(u.get("TitleUpdateID") or "").isdigit() and str(u.get("Version") or "").isdigit()]
#|            medias.append([mid, ups])
#|        entry = {"medias": medias, "when": today}
#|        if m:
#|            entry.update(updates=m["updates"], newest=m["newest"])
#|        lcache[tid] = entry
#|        return medias, False
#|    todo = [t for t in titles]
#|    asked = sum(1 for t in todo if not (unity_meta.get(t[0]) and lcache.get(t[0]) and not a.refresh_unity and
#|                                        lcache[t[0]].get("updates") == unity_meta[t[0]]["updates"] and
#|                                        lcache[t[0]].get("newest") == unity_meta[t[0]]["newest"] and "medias" in lcache[t[0]]))
#|    if a.all:
#|        print("  %s game%s to ask about (the other %s haven't changed since the last pull)" % (
#|            format(asked, ","), "" if asked == 1 else "s", format(len(todo) - asked, ",")), flush=True)
#|    res = run_pool(todo, ask, workers, un, Progress("update lists", len(todo), asked > 20), tick)
#|    plan, failed_tids, down_said = [], set(), False
#|    for (tid, media_want, no), r in zip(todo, res):
#|        if isinstance(r, KeyboardInterrupt):
#|            raise r
#|        if isinstance(r, Exception):
#|            failed_tids.add(tid)
#|            if isinstance(r, UnityDown):
#|                if not down_said:
#|                    print("  XboxUnity not reachable (%s) - stopped asking" % r)
#|                    down_said = True
#|            elif isinstance(r, urllib.error.HTTPError):
#|                print("  %s: XboxUnity answered %d" % (tid, r.code))
#|            else:
#|                print("  %s: XboxUnity's answer wasn't readable" % tid)
#|            continue
#|        medias, cached = r
#|        picked, seen = [], set()
#|        for mid, ups in medias:
#|            seen.add(mid)
#|            if media_want and mid not in media_want:
#|                continue
#|            groups = {}
#|            for u in ups:
#|                groups.setdefault(u[2], []).append(u)
#|            for bv, us in sorted(groups.items()):
#|                us.sort(key=lambda u: (u[1], u[4]), reverse=True)
#|                for u in (us if a.all_versions else us[:1]):
#|                    picked.append((mid, u))
#|        if media_want:
#|            for mid in sorted(media_want - seen):
#|                print("  %s: XboxUnity has no updates for disc %s (it lists %s)" % (tid, mid, ", ".join(sorted(seen)) or "none"))
#|        if few:
#|            if not picked:
#|                print("  %s: no title updates on XboxUnity%s" % (tid, " for those discs" if media_want else ""))
#|            else:
#|                print("  %s: %d disc version%s on XboxUnity - %d update%s" % (
#|                    tid, len(seen), "" if len(seen) == 1 else "s", len(picked), "" if len(picked) == 1 else "s"), flush=True)
#|        for mid, u in picked:
#|            plan.append({"tid": tid, "media": mid, "u": u, "url": un.base + "TitleUpdate.php?tuid=" + u[0]})
#|
#|    # 3. each update's real file: size, name, header - once per TitleUpdateID (kept in the cache, and in the entries)
#|    pulled, own = tu_entry_files(ed)
#|    for iid, (p, e) in pulled.items():                   # a fresh copy of the repo: what the entries say counts as checked
#|        tuid = str((e.get("_unity") or {}).get("tuid") or "")
#|        if tuid and tuid not in tcache and e.get("size_bytes") and e.get("tu_file") and e.get("media_id") and e.get("base_version"):
#|            tcache[tuid] = {"size": e["size_bytes"], "file": e["tu_file"], "media_id": e["media_id"], "base_version": e["base_version"],
#|                            "title_id": str(e.get("title_id") or "").upper(), "magic": "LIVE", "content_type": 0x000B0000, "name": "",
#|                            "server_name": e["tu_file"], "when": today}
#|            if e.get("sha256") and e.get("sha1"):
#|                tcache[tuid].update(sha1=e["sha1"], sha256=e["sha256"])
#|    probe = [p for p in plan if not (tcache.get(p["u"][0]) or {}).get("size")]
#|    if a.all or len(probe) > 20:
#|        print("  %s update%s to check (one small request each), %s already checked" % (
#|            format(len(probe), ","), "" if len(probe) == 1 else "s", format(len(plan) - len(probe), ",")), flush=True)
#|    seq = {id(p): k for k, p in enumerate(probe, 1)}
#|
#|    def check(p):
#|        h, why = tu_probe(un, p["url"])
#|        if few and len(probe) <= 20:
#|            print("    checked %d of %d: %s TU%s, disc %s - %s" % (seq[id(p)], len(probe), p["tid"], p["u"][1], p["media"],
#|                  "ok, %s bytes" % format(h["size"], ",") if h else why), flush=True)
#|        return h, why
#|    res = run_pool(probe, check, workers, un, Progress("updates checked", len(probe), len(probe) > 20), tick)
#|    for p, r in zip(probe, res):
#|        if isinstance(r, KeyboardInterrupt):
#|            raise r
#|        h, why = (None, str(r)) if isinstance(r, Exception) else r
#|        p["hdr"], p["why"] = h, why
#|        if h:
#|            h["when"] = today
#|            tcache[p["u"][0]] = h
#|    for p in plan:
#|        if "hdr" not in p:
#|            p["hdr"], p["why"] = tcache[p["u"][0]], "ok"
#|
#|    # 4. is XboxUnity's hash the whole file's SHA-1? (checked once, on the smallest one)
#|    check_r = ucache.get("tu_hash_check") or {}
#|    usable = [p for p in plan if p["hdr"]]
#|    if a.verify_tus == "first" and usable and check_r.get("result") not in ("file_sha1", "not_file_sha1"):
#|        p = min(usable, key=lambda q: q["hdr"]["size"])
#|        print("  checking XboxUnity's hashes once: downloading %s TU%s (%s bytes)..." % (p["tid"], p["u"][1], format(p["hdr"]["size"], ",")), flush=True)
#|        try:
#|            s1, s2, n = tu_hash(un, p["url"])
#|            if n != p["hdr"]["size"]:
#|                print("    the download was %s bytes, not %s - not decided, tried again next time" % (format(n, ","), format(p["hdr"]["size"], ",")))
#|            else:
#|                ok = s1 == p["u"][3]
#|                check_r = {"result": "file_sha1" if ok else "not_file_sha1", "tuid": p["u"][0], "when": today}
#|                ucache["tu_hash_check"] = check_r
#|                p["hdr"].update({"sha1": s1, "sha256": s2})
#|                print("    %s" % ("it is: XboxUnity's hashes are used as the files' SHA-1" if ok else
#|                                   "it isn't: entries get a SHA-1 only when the file was downloaded here (--verify-tus all)"))
#|        except (UnityDown, urllib.error.HTTPError, OSError) as x:
#|            print("    couldn't download it (%s) - tried again next time" % x)
#|    trust = a.verify_tus == "off" or check_r.get("result") == "file_sha1"
#|    if a.verify_tus == "all":
#|        need = [p for p in usable if not (p["hdr"].get("sha1") and p["hdr"].get("sha256"))]
#|        if need:
#|            print("  downloading %d update%s for their hashes (%s bytes in all)..." % (
#|                len(need), "" if len(need) == 1 else "s", format(sum(p["hdr"]["size"] for p in need), ",")), flush=True)
#|
#|        def full(p):
#|            return tu_hash(un, p["url"])
#|        res = run_pool(need, full, min(workers, 3), un, Progress("downloaded", len(need), len(need) > 3))
#|        for p, r in zip(need, res):
#|            if isinstance(r, KeyboardInterrupt):
#|                raise r
#|            if isinstance(r, Exception):
#|                print("    %s TU%s: couldn't download it (%s)" % (p["tid"], p["u"][1], r))
#|            elif r[2] == p["hdr"]["size"]:
#|                p["hdr"].update({"sha1": r[0], "sha256": r[1]})
#|            else:
#|                print("    %s TU%s: the download was %s bytes, not %s - left without hashes" % (p["tid"], p["u"][1], format(r[2], ","), format(p["hdr"]["size"], ",")))
#|
#|    # 5. covers: one per game, into raw_art\titles (build.bat turns them into the store's 240x340 covers)
#|    cover_stats = {}
#|    if not a.no_covers:
#|        try:
#|            import PIL  # noqa: F401
#|            have_pil = True
#|        except ImportError:
#|            have_pil = False
#|            print("  covers skipped: Pillow isn't installed (py -m pip install pillow)")
#|        want = sorted({p["tid"] for p in usable})
#|        want = [t for t in want if not os.path.exists(os.path.join(repo, *RAW_TITLES, t + ".jpg")) and
#|                not (unity_meta.get(t, {}).get("covers", 1) == 0)]
#|        if have_pil and want and not un.down:
#|            print("  %s cover%s to fetch" % (format(len(want), ","), "" if len(want) == 1 else "s"), flush=True)
#|            import threading
#|            row = {"n": 0, "stopped": None, "why": None}
#|            rlock = threading.Lock()
#|
#|            def one_cover(t):
#|                with rlock:
#|                    if row["stopped"]:
#|                        return "skipped"
#|                try:
#|                    r = tu_title_cover(un, repo, t, ucache, a.refresh_unity)
#|                except (UnityDown, TimeoutError, OSError) as x:
#|                    r = "error: %s" % x
#|                with rlock:
#|                    if r.startswith("error"):
#|                        row["n"] += 1
#|                        row["why"] = r[7:]
#|                        if row["n"] >= COVER_STOP_PULL and not row["stopped"]:
#|                            row["stopped"] = row["why"]
#|                    else:
#|                        row["n"] = 0
#|                return r
#|            res = run_pool(want, one_cover, workers, un, Progress("covers", len(want), len(want) > 20), tick)
#|            for t, r in zip(want, res):
#|                if isinstance(r, KeyboardInterrupt):
#|                    raise r
#|                k = r if isinstance(r, str) and r in ("got", "have", "none", "skipped") else "failed"
#|                cover_stats[k] = cover_stats.get(k, 0) + 1
#|            if row["stopped"]:
#|                print("  covers: stopped after %d failed in a row - XboxUnity isn't serving covers right now (%s). Nothing was "
#|                      "marked as missing: run it again later (pull_all_tus.bat) and it fetches just the covers." % (COVER_STOP_PULL, row["stopped"]),
#|                      flush=True)
#|
#|    # 6. the entries, in entries\title_updates\
#|    td = os.path.join(ed, TU_DIR)
#|    os.makedirs(td, exist_ok=True)
#|    moved = 0
#|    for iid, (p, e) in list(pulled.items()):             # 2.2's pulls sat in entries\: move them in with the rest
#|        if os.path.dirname(os.path.abspath(p)) != os.path.abspath(td):
#|            dst = os.path.join(td, os.path.basename(p))
#|            if not os.path.exists(dst):
#|                shutil.move(p, dst)
#|                pulled[iid] = (dst, e)
#|                moved += 1
#|    if moved:
#|        print("  moved %d earlier pulled entr%s into entries\\%s\\" % (moved, "y" if moved == 1 else "ies", TU_DIR))
#|    game_title = tu_game_titles(ed)
#|    loud = len(plan) <= 50
#|    written, updated, same, kept_own, skipped, produced, skipped_tids, own_wins = 0, 0, 0, 0, 0, set(), set(), []
#|    for p in plan:
#|        h, u = p["hdr"], p["u"]
#|        why = None
#|        if not h:
#|            why = "left out - %s" % p["why"]
#|        elif h["title_id"] != p["tid"]:
#|            why = "left out - the file is for title ID %s" % h["title_id"]
#|        elif not h.get("file"):
#|            why = "left out - the server gave no usable file name (%s)" % (h.get("server_name") or "none")
#|        if why:
#|            if loud or skipped < 20:
#|                print("  %s TU%s (disc %s): %s" % (p["tid"], u[1], p["media"], why))
#|            skipped += 1
#|            skipped_tids.add(p["tid"])
#|            continue
#|        if h["media_id"] != p["media"] and loud:
#|            print("  note: %s TU%s is listed under disc %s, but the file says %s - using the file's" % (p["tid"], u[1], p["media"], h["media_id"]))
#|        num = u[1]
#|        # the id names the game, the disc, the base version and the update, so it stays the same pull after pull
#|        iid = "tu_%s_%s_%s_%d" % (p["tid"].lower(), h["media_id"].lower(), h["base_version"].lower(), num)
#|        if iid in produced:
#|            continue
#|        produced.add(iid)
#|        if iid in own:
#|            if loud or kept_own < 20:
#|                print("  %s: your own entry has this id - kept as it is" % iid)
#|            kept_own += 1
#|            if iid in pulled:                           # an earlier pull of it: yours replaces it
#|                own_wins.append(pulled[iid][0])
#|            continue
#|        game = game_title.get(p["tid"]) or names.get(p["tid"]) or u[5] or h.get("name") or p["tid"]
#|        sha1 = h.get("sha1") or (u[3] if trust and re.match(r"^[0-9A-F]{40}$", u[3]) else None)
#|        gen = {
#|            "title": "%s \u00b7 Title Update %d" % (game[:100], num),
#|            "section": "xbox360", "kind": "title_update", "category": "Title Update", "version": "TU%d" % num,
#|            "title_id": p["tid"], "media_id": h["media_id"], "base_version": h["base_version"],
#|            "package_type": "raw_tu", "tu_file": h["file"], "archive_url": p["url"], "size_bytes": h["size"],
#|        }
#|        if sha1:
#|            gen["sha1"] = sha1
#|        if h.get("sha256"):
#|            gen["sha256"] = h["sha256"]
#|        meta = {"tuid": u[0], "xboxunity_media": p["media"], "xboxunity_base": u[2], "xboxunity_hash": u[3], "pulled": today,
#|                "note": "made by pull_tus.bat - edit freely; a new pull updates the download fields only"}
#|        path = os.path.join(td, iid + ".json")
#|        old = pulled.get(iid, (None, None))[1]
#|        if old is not None:
#|            path = pulled[iid][0]
#|        if old is None:
#|            e = {"id": iid}
#|            e.update(gen)
#|            if DATE_RE.match(u[4]):
#|                e["added_date"] = u[4]
#|            e["description"] = "Official title update %d for the disc with media ID %s (base version %s), from XboxUnity." % (num, h["media_id"], h["base_version"])
#|            e["_unity"] = meta
#|            tu_write(path, e)
#|            written += 1
#|            if loud:
#|                print("  + %-34s %s, %s bytes%s" % (iid, h["file"], format(h["size"], ","), "" if sha1 else " (no hash)"))
#|        else:
#|            e = dict(old)                              # title, category, description, dates: yours to edit
#|            for k, v in gen.items():
#|                if k in ("title", "category"):
#|                    e.setdefault(k, v)
#|                else:
#|                    e[k] = v
#|            if not sha1:
#|                e.pop("sha1", None)
#|            if not h.get("sha256"):
#|                e.pop("sha256", None)
#|            m2 = dict(old.get("_unity") or {})
#|            pulled_before = m2.get("pulled")
#|            m2.update(meta)
#|            e["_unity"] = m2
#|            if {k: v for k, v in e.items() if k != "_unity"} == {k: v for k, v in old.items() if k != "_unity"}:
#|                m2["pulled"] = pulled_before or today
#|                same += 1
#|                continue
#|            tu_write(path, e)
#|            updated += 1
#|            if loud:
#|                print("  ~ %-34s updated (%s)" % (iid, ", ".join(k for k in gen if old.get(k) != e.get(k)) or "details"))
#|    if skipped > 20 and not loud:
#|        print("  ... %d left out in all" % skipped)
#|
#|    # 7. older pulls of these games that this pull didn't make again (a newer update replaced them): backed up,
#|    #    then removed - not for a game where something went wrong this time (XboxUnity may just have had a bad moment)
#|    done_tids = {t for t, _, _ in titles} - failed_tids - skipped_tids
#|    listed = {t for t, _, _ in titles}
#|    stale, gone_list = [], 0
#|    for iid, (p, e) in sorted(tu_entry_files(ed)[0].items()):
#|        if iid in produced:
#|            continue
#|        tid = str(e.get("title_id") or "").upper()
#|        if tid in done_tids:
#|            stale.append(p)
#|        elif tid not in listed:
#|            gone_list += 1
#|    if stale or own_wins:
#|        bk = os.path.join(repo, ".sync_backup", datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-pull_tus")
#|        os.makedirs(bk, exist_ok=True)
#|        for p in own_wins:
#|            shutil.move(p, os.path.join(bk, os.path.basename(p)))
#|        for p in stale:
#|            shutil.move(p, os.path.join(bk, os.path.basename(p)))
#|            if loud or len(stale) <= 20:
#|                print("  - %-34s replaced by a newer update (backed up in .sync_backup)" % os.path.basename(p)[:-5])
#|    el = time.monotonic() - t0
#|    print("Title updates: %d new, %d updated, %d unchanged%s%s%s%s." % (
#|        written, updated, same, ", %d removed (replaced)" % len(stale) if stale else "",
#|        ", %d left out" % skipped if skipped else "", ", %d of your own entries kept" % kept_own if kept_own else "",
#|        "; %d game%s couldn't be asked" % (len(failed_tids), "" if len(failed_tids) == 1 else "s") if failed_tids else ""))
#|    if cover_stats:
#|        print("Covers: %s." % ", ".join("%d %s" % (v, {"got": "fetched", "have": "already here", "none": "with no cover on XboxUnity",
#|                                                       "failed": "not fetched (tried again next time)",
#|                                                       "skipped": "not asked (XboxUnity stopped answering; asked next time)"}[k])
#|                                       for k, v in sorted(cover_stats.items())))
#|    if a.all or el > 30:
#|        print("  (%s, %s requests to XboxUnity%s)" % (secs_text(el), format(un.requests, ","),
#|              ", it asked us to slow down %d time%s" % (un.slowdowns, "" if un.slowdowns == 1 else "s") if un.slowdowns else ""))
#|    if gone_list and not a.all:
#|        print("  (%d title update entr%s for games no longer in %s are still in entries\\%s - delete them if you don't want them)"
#|              % (gone_list, "y" if gone_list == 1 else "ies", TU_LIST, TU_DIR))
#|    if usable and not trust and a.verify_tus != "all":
#|        print("  note: XboxUnity's hashes aren't checked yet, so these entries have no SHA-1 - Artemis still checks each file's header.")
#|    if failed_tids and not (written or updated or same):
#|        return 1
#|    return 0
#|
#|
#|# ---------------------------------------------------------------------------- 2.4: title-id
#|def game_id(path):
#|    """the title ID of a game file or folder, read the way the store reads it (core art_gameid):
#|    default.xex (XEX2 execution info), default.xbe (Original Xbox certificate), or a GOD / STFS header
#|    (00007000 Xbox 360, 00005000 Original Xbox, 000B0000 title update) -> dict or None"""
#|    if os.path.isdir(path):
#|        for n in ("default.xex", "default.xbe"):
#|            hit = next((os.path.join(path, f) for f in os.listdir(path) if f.lower() == n), None)
#|            if hit:
#|                r = game_id(hit)
#|                if r:
#|                    return r
#|        subs = [x for x in ("00007000", "00005000", "000B0000") if os.path.isdir(os.path.join(path, x))]
#|        subs += sorted(x for x in os.listdir(path) if re.fullmatch(r"[0-9A-Fa-f]{8}", x) and x.upper() not in subs and
#|                       os.path.isdir(os.path.join(path, x)))           # 2.10: one-file packages in any content folder
#|        for sub in subs:                                          # a Content title folder (Content\0000000000000000\<TID>)
#|            d = os.path.join(path, sub)
#|            if os.path.isdir(d):
#|                for f in sorted(os.listdir(d)):
#|                    if os.path.isfile(os.path.join(d, f)):
#|                        r = game_id(os.path.join(d, f))
#|                        if r:
#|                            return r
#|        return None
#|    try:
#|        with open(path, "rb") as f:
#|            b = f.read(0x200)
#|            if b[:4] == b"XEX2" and len(b) >= 0x18:
#|                b += f.read(max(0, min(int.from_bytes(b[8:12], "big"), 256 * 1024) - len(b)))
#|            elif b[:4] == b"XBEH" and len(b) >= 0x10C:
#|                b += f.read(max(0, min(int.from_bytes(b[0x108:0x10C], "little"), 64 * 1024) - len(b)))
#|            elif b[:4] in (b"LIVE", b"PIRS", b"CON "):
#|                b += f.read(TU_HDR - len(b))
#|    except OSError:
#|        return None
#|    be = lambda o: int.from_bytes(b[o:o + 4], "big")
#|    le = lambda o: int.from_bytes(b[o:o + 4], "little")
#|    if b[:4] == b"XEX2":
#|        for i in range(min(be(0x14), 0x400)):
#|            o = 0x18 + i * 8
#|            if o + 8 > len(b):
#|                break
#|            if be(o) == 0x00040006:
#|                x = be(o + 4)
#|                if x + 16 <= len(b) and be(x + 12) not in (0, 0xFFFFFFFF):
#|                    return {"file": path, "kind": "Xbox 360 (default.xex)", "title_id": "%08X" % be(x + 12),
#|                            "media_id": "%08X" % be(x), "base_version": "%08X" % be(x + 8), "name": ""}
#|        return None
#|    if b[:4] == b"XBEH":
#|        base, cert = le(0x104), le(0x118)
#|        c = cert - base
#|        if cert < base or c + 12 > len(b) or le(c + 8) in (0, 0xFFFFFFFF):
#|            return None
#|        name = b[c + 0x0C:c + 0x0C + 80].decode("utf-16-le", "replace").split("\x00", 1)[0].strip() if c + 0x5C <= len(b) else ""
#|        return {"file": path, "kind": "Original Xbox (default.xbe)", "title_id": "%08X" % le(c + 8), "name": name}
#|    h = tu_header(b)
#|    if h and h["title_id"] not in ("00000000", "FFFFFFFF"):
#|        kinds = {0x00007000: "Xbox 360 GOD (00007000)", 0x00005000: "Original Xbox GOD (00005000)", 0x000B0000: "title update (000B0000)",
#|                 0x000D0000: "Xbox Live Arcade (000D0000)", 0x00080000: "game demo (00080000)", 0x00000002: "add-on (00000002)",
#|                 0x00004000: "installed game (00004000)", 0x000E0000: "XNA game (000E0000)", 0x02000000: "community game (02000000)"}
#|        return {"file": path, "kind": kinds.get(h["content_type"], "package %08X" % h["content_type"]), "title_id": h["title_id"],
#|                "media_id": h["media_id"], "base_version": h["base_version"], "name": h["name"]}
#|    return None
#|
#|
#|def main_title_id(argv):
#|    """py build_catalog.py title-id <game folder or file> ... - the 8-hex title_id for an entry (and its XboxUnity cover)"""
#|    if not argv:
#|        print("Drag a game folder (with default.xex or default.xbe), a GOD package or a title update onto title_id.bat,")
#|        print("or: py build_catalog.py title-id <folder or file> ...")
#|        return 2
#|    bad = 0
#|    for p in argv:
#|        r = game_id(p.strip('"'))
#|        if not r:
#|            print("%s: no default.xex, default.xbe or package header with a title ID found" % p)
#|            bad += 1
#|            continue
#|        extra = ""
#|        if r.get("media_id") and r["media_id"] != "00000000":
#|            extra = ", media ID %s, base version %s" % (r["media_id"], r["base_version"])
#|        print("%s" % r["file"])
#|        print("    %s: title_id %s%s%s" % (r["kind"], r["title_id"], extra, (' - "%s"' % r["name"]) if r.get("name") else ""))
#|        print('    in an entry:  "title_id": "%s",  "needs_title_id": "%s"' % (r["title_id"], r["title_id"]))
#|    return 1 if bad else 0
#|
#|
#|# ------------------------------------------------------------------ pull-titles: the XboxUnity game directory (games_index.json)
#|# Metadata only: title ID, name, section and a cover picture per game - no download links, ever. The store shows these
#|# games (covers, title updates, Download artwork) even before you link a source for them; build_local.bat binds your
#|# own links (user_sources.json) to them, on your PC only.
#|INDEX_FILE = "games_index.json"
#|INDEX_SCHEMA = "artemis.index/1"
#|INDEX_TYPES = {"360": "xbox360", "XBLA": "xbox360"}
#|INDEX_KEYS = ("title_id", "title", "section", "arcade", "cover_url", "updates")
#|INDEX_MAX = 12000                                 # the console's limit (art_index)
#|
#|
#|def index_load(repo):
#|    """-> (doc, [titles]) or (None, []) when there's no games_index.json; links of any kind are refused"""
#|    path = os.path.join(repo, INDEX_FILE)
#|    try:
#|        with open(path, encoding="utf-8-sig") as f:
#|            doc = json.load(f)
#|    except OSError:
#|        return None, []
#|    if not isinstance(doc, dict) or not isinstance(doc.get("titles"), list):
#|        raise ValueError("%s has no \"titles\" list" % INDEX_FILE)
#|    out = []
#|    for t in doc["titles"]:
#|        if not isinstance(t, dict) or not TID.match(str(t.get("title_id", ""))) or not isinstance(t.get("title"), str):
#|            continue
#|        bad = [k for k in t if k not in INDEX_KEYS]
#|        if any(k.endswith("_url") and k != "cover_url" or k in ("archive_url", "archive_parts", "mirrors", "size_bytes") for k in bad):
#|            raise ValueError("%s: %s has %s - the game directory never holds download links" % (INDEX_FILE, t.get("title_id"), ", ".join(bad)))
#|        out.append({k: t[k] for k in INDEX_KEYS if k in t})
#|    return doc, out
#|
#|
#|def index_write(repo, titles, source_note):
#|    """games_index.json: one game per line, A-Z, compact; -> (sha256, count)"""
#|    titles = sorted(titles, key=lambda t: (t["title"].casefold(), t["title_id"]))[:INDEX_MAX]
#|    for t in titles:
#|        if any(k not in INDEX_KEYS for k in t):
#|            raise ValueError("index entry %s has a field the directory doesn't allow" % t.get("title_id"))
#|        cu = t.get("cover_url")
#|        if cu and (urllib.parse.urlsplit(cu).scheme or ".." in cu):
#|            raise ValueError("index entry %s: cover_url must be a relative path in this repo" % t["title_id"])
#|    head = json.dumps({"schema": INDEX_SCHEMA, "source": source_note, "count": len(titles)}, ensure_ascii=False, separators=(",", ":"))
#|    body = head[:-1] + ',"titles":[\n' + ",\n".join(json.dumps({k: t[k] for k in INDEX_KEYS if k in t}, ensure_ascii=False,
#|                                                                 separators=(",", ":")) for t in titles) + "\n]}\n"
#|    path = os.path.join(repo, INDEX_FILE)
#|    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write(body)
#|    os.replace(path + ".part", path)
#|    return hashlib.sha256(body.encode("utf-8")).hexdigest(), len(titles)
#|
#|
#|def main_pull_titles(argv):
#|    ap = argparse.ArgumentParser(prog="build_catalog.py pull-titles",
#|                                 description="XboxUnity's list of Xbox 360 / XBLA games -> games_index.json (metadata only: no download links) "
#|                                             "and their covers in raw_art\\titles. Then run build.bat.")
#|    ap.add_argument("repo", help="the Artemis360-Catalog folder")
#|    ap.add_argument("--no-xbla", action="store_true", help="Xbox 360 games only, no Xbox Live Arcade")
#|    ap.add_argument("--covers", choices=("missing", "off"), default="missing",
#|                    help="missing (default): fetch the covers raw_art\\titles doesn't have yet (kept, so a rerun is quick); off: none")
#|    ap.add_argument("--refresh-unity", action="store_true", help="ask again about games that had no cover")
#|    ap.add_argument("--workers", type=int, default=6, help="requests in flight at once, 1-8 (default 6)")
#|    ap.add_argument("--rate", type=float, default=6, help="requests per second at most, 0.5-10 (default 6)")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
#|    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    print("build_catalog %s (the XboxUnity game directory) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
#|    repo = a.repo
#|    if not os.path.isdir(repo):
#|        print("No folder %s." % repo)
#|        return 1
#|    workers = max(1, min(a.workers, 8))
#|    un = Unity(a.unity_base, a.rate, a.timeout, PULL_GIVE_UP)
#|    un.assets = unity_assets_for(a)
#|    ucache_path = os.path.join(repo, ".unity_cache.json")
#|    try:
#|        with open(ucache_path, encoding="utf-8") as f:
#|            ucache = json.load(f)
#|    except (OSError, ValueError):
#|        ucache = {}
#|    t0 = time.monotonic()
#|    try:
#|        print("  asking XboxUnity for its list of games...", flush=True)
#|        try:
#|            first = un.json("TitleList.php?page=0&count=100&search=&sort=3&direction=1&category=0&filter=0")
#|        except (UnityDown, urllib.error.HTTPError, urllib.error.URLError, ValueError) as x:
#|            print("  XboxUnity not reachable (%s) - nothing changed." % x)
#|            return 1
#|        pages = int(first.get("Pages") or 1)
#|        lists = [first] + run_pool(list(range(1, pages)), lambda n: un.json(
#|            "TitleList.php?page=%d&count=100&search=&sort=3&direction=1&category=0&filter=0" % n), workers, un,
#|            Progress("game list pages", max(pages - 1, 0), pages > 10))
#|        missing_pages = sum(1 for x in lists if not isinstance(x, dict))
#|        if missing_pages:
#|            print("  %d page%s of the list didn't come - nothing changed; run pull_titles.bat again." % (missing_pages, "" if missing_pages == 1 else "s"))
#|            return 1
#|        types = {"360": "xbox360"} if a.no_xbla else INDEX_TYPES
#|        found, other = {}, 0
#|        for lst in lists:
#|            for it in lst.get("Items") or []:
#|                tid = str(it.get("TitleID") or "").upper()
#|                typ = str(it.get("TitleType") or "")
#|                name = re.sub(r"\s+", " ", str(it.get("Name") or "")).strip()
#|                if not TID.match(tid) or tid in ("00000000", "FFFFFFFF") or not name:
#|                    continue
#|                if typ not in types:
#|                    other += 1
#|                    continue
#|                t = {"title_id": tid, "title": name.encode("utf-8")[:128].decode("utf-8", "ignore").strip(), "section": types[typ]}
#|                if typ == "XBLA":
#|                    t["arcade"] = True
#|                ups = str(it.get("Updates") or "0")
#|                if ups.isdigit() and int(ups):
#|                    t["updates"] = int(ups)
#|                found.setdefault(tid, t)
#|        print("  XboxUnity: %s games (%s)%s" % (format(len(found), ","), " + ".join(sorted(t for t in types)),
#|              ", %s other titles left out" % format(other, ",") if other else ""), flush=True)
#|        # covers into raw_art\titles (build.bat makes the 240x340 ones the store shows)
#|        got = {"got": 0, "have": 0, "none": 0, "error": 0}
#|        if a.covers != "off":
#|            need = [t for t in sorted(found) if not any(os.path.exists(os.path.join(repo, *RAW_TITLES, t + x)) for x in (".jpg", ".png", ".jpeg"))]
#|            got["have"] = len(found) - len(need)
#|            if need:
#|                print("  covers: %s to fetch (%s kept from before)%s" % (format(len(need), ","), format(got["have"], ","),
#|                      " - this takes a while the first time; Ctrl+C stops, run it again to carry on" if len(need) > 200 else ""), flush=True)
#|            every = float(os.environ.get("ARTEMIS_CACHE_SAVE_SECS", "60"))
#|            saved = [time.monotonic()]
#|
#|            def tick():
#|                if time.monotonic() - saved[0] >= every:
#|                    save_cache(ucache_path, ucache)
#|                    saved[0] = time.monotonic()
#|            res = run_pool(need, lambda t: tu_title_cover(un, repo, t, ucache, a.refresh_unity), workers, un,
#|                           Progress("covers", len(need), len(need) > 20), tick)
#|            for r in res:
#|                k = r if r in ("got", "none", "have") else "error"
#|                got[k] += 1
#|        doc, old = index_load(repo)
#|        keep_cover = {t["title_id"]: t["cover_url"] for t in old if t.get("cover_url")}
#|        titles = []
#|        for tid in sorted(found):
#|            t = dict(found[tid])
#|            if tid in keep_cover:
#|                t["cover_url"] = keep_cover[tid]            # build.bat refreshes these
#|            titles.append(t)
#|        sha, n = index_write(repo, titles, "XboxUnity title list (metadata only - no download links)")
#|        bits = []
#|        if a.covers != "off":
#|            bits.append("covers: %d fetched, %d kept from before, %d without one%s" % (got["got"], got["have"], got["none"],
#|                        ", %d to ask again next time" % got["error"] if got["error"] else ""))
#|        print("Wrote %s: %s games (%s). %s" % (INDEX_FILE, format(n, ","), secs_text(time.monotonic() - t0), "; ".join(bits)), flush=True)
#|        print("Next: build.bat (it makes the covers the store shows and adds index_sha256 to version.txt), then push.")
#|        return 0
#|    except KeyboardInterrupt:
#|        print("\nStopped. The covers fetched so far are kept: run it again to carry on.", flush=True)
#|        return 130
#|    finally:
#|        save_cache(ucache_path, ucache)
#|
#|
#|# ------------------------------------------------------------------ local: your catalog + user_sources.json (stays on your PC)
#|# import_sources.py writes user_sources.json ("artemis.user_sources/1": items in the same form as entries/*.json).
#|# By default "local" writes local_catalog/Artemis360/catalog.json (+ dlc.json) for the USB copy and leaves this folder's
#|# catalog.json, version.txt and art_pack.zip alone. 2.9: --out <this folder> merges your entries into its own catalog.json
#|# (and version.txt) instead; .local_merge.json remembers which ids that added, so the next run replaces them.
#|USER_SOURCES_SCHEMA = "artemis.user_sources/1"
#|LOCAL_MERGE = ".local_merge.json"        # 2.9: the ids "local --out ." put into the folder's own catalog.json last time
#|LOCAL_BASE_URL = "https://raw.githubusercontent.com/VEXN0IR/Artemis360-Catalog/main/"   # the store's default catalog_url
#|LOCAL_SECRET = re.compile(r"^(?:token|access_?token|auth|auth_?token|authorization|api_?key|apikey|key|sig|signature|secret|session|"
#|                          r"session_?id|sessid|sid|cookie|password|passwd|pass|pwd|expires|policy|key-pair-id|x-amz-.*|x-goog-.*|"
#|                          r"googleaccessid|se|sp|sv|sr|st|skoid|sktid|skt|ske|sks|skv)$", re.I)
#|
#|
#|def local_url_secret(u):
#|    s = urllib.parse.urlsplit(u)
#|    if "@" in s.netloc:
#|        return "user:password@ in the link"
#|    bad = [k for k, _ in urllib.parse.parse_qsl(s.query, keep_blank_values=True) if LOCAL_SECRET.match(k)]
#|    return ("token-like parameter %s in the link" % ", ".join(bad)) if bad else ""
#|
#|
#|def local_absolute(v, base):
#|    if isinstance(v, str) and v and not urllib.parse.urlsplit(v).scheme:
#|        return urllib.parse.urljoin(base, v.replace("\\", "/"))
#|    return v
#|
#|
#|def local_rebase(obj, base):
#|    """relative picture and file links -> links on the published repo (the USB catalog sits somewhere else)"""
#|    if isinstance(obj, dict):
#|        for k, v in list(obj.items()):
#|            if k.endswith("_url") and isinstance(v, str):
#|                obj[k] = local_absolute(v, base)
#|            elif k in ("screenshots", "archive_parts") and isinstance(v, list):
#|                obj[k] = [local_absolute(x, base) for x in v]
#|            elif isinstance(v, (dict, list)):
#|                local_rebase(v, base)
#|    elif isinstance(obj, list):
#|        for x in obj:
#|            local_rebase(x, base)
#|    return obj
#|
#|
#|def local_version(repo, csha, count):
#|    """2.9: version.txt after "local --out ." rewrote catalog.json: catalog_sha256 / items / built / version updated (the
#|    version made the way build.bat makes it, so consoles download the new catalog.json); every other line is kept"""
#|    vpath = os.path.join(repo, "version.txt")
#|    try:
#|        with open(vpath, encoding="utf-8-sig") as f:
#|            lines = f.read().splitlines()
#|    except OSError:
#|        lines = ["# Artemis360-Catalog - read by the store at every start; made by build_catalog.py %s (created by V\u00a3XN\u00d8IR)" % VERSION]
#|    kv = {ln.split("=", 1)[0].strip(): ln.split("=", 1)[1].strip() for ln in lines if "=" in ln and not ln.lstrip().startswith("#")}
#|    ver = hashlib.sha256((csha + kv.get("art_pack_sha256", "") + kv.get("index_sha256", "")).encode()).hexdigest()[:12]
#|    new = {"version": ver, "catalog_sha256": csha, "items": str(count), "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
#|    out, seen = [], set()
#|    for ln in lines:
#|        k = ln.split("=", 1)[0].strip() if "=" in ln and not ln.lstrip().startswith("#") else None
#|        if k in new:
#|            out.append("%s=%s" % (k, new[k]))
#|            seen.add(k)
#|        else:
#|            out.append(ln)
#|    for k in ("version", "catalog_sha256", "items", "built"):
#|        if k not in seen:
#|            out.append("%s=%s" % (k, new[k]))
#|    with open(vpath + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write("\n".join(out) + "\n")
#|    os.replace(vpath + ".part", vpath)
#|    return ver
#|
#|
#|LOCAL_NAME_ID = re.compile(r"^(?P<name>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?(?:[\s_]+v?(?P<ver>\d+(?:\.\d+){1,3}))?\s*$")
#|
#|
#|def local_title_id(title):
#|    """'Call of Duty Black Ops 41560855 v0.0.0.19' -> ('Call of Duty Black Ops', '41560855', '0.0.0.19'); no ID -> (title, '', '')"""
#|    m = LOCAL_NAME_ID.match(title or "")
#|    if not m:
#|        return title, "", ""
#|    tid = m.group("tid").upper()
#|    name = m.group("name").strip(" -_[(")
#|    if tid in ("00000000", "FFFFFFFF") or not name:
#|        return title, "", ""
#|    return name, tid, m.group("ver") or ""
#|
#|
#|def local_names(items):
#|    """your entries' names that carry the game's title ID (and version): the ID goes in title_id (covers, title updates,
#|    installed badges), the name is shown without it; same-named entries keep their version to tell them apart"""
#|    found, seen = 0, {}
#|    for e in items:
#|        if not isinstance(e, dict) or not isinstance(e.get("title"), str):
#|            continue
#|        name, tid, ver = local_title_id(e["title"])
#|        if not tid:
#|            continue
#|        if e.get("title_id") and str(e["title_id"]).upper() != tid:
#|            continue                              # you set another ID by hand: yours wins, the name stays as it is
#|        e["title_id"] = tid
#|        e["title"] = name
#|        if ver and not e.get("version"):
#|            e["version"] = ver
#|        e["_name_ver"] = ver
#|        e["_named"] = True
#|        found += 1
#|        seen.setdefault(name.casefold(), []).append(e)
#|    for group in seen.values():
#|        if len(group) > 1:
#|            for e in group:
#|                e["title"] = "%s (%s)" % (e["title"], "v" + e["_name_ver"] if e["_name_ver"] else e["title_id"])
#|    for e in items:
#|        if isinstance(e, dict):
#|            e.pop("_name_ver", None)
#|    return found
#|
#|
#|def local_covers(repo, out, mine, tid_src, a, sub="art"):
#|    """a cover for each of your entries with a title ID: your catalog's own (title updates carry their game's), your
#|    pulled covers in raw_art/titles, else XboxUnity (kept in raw_art/titles, so it's asked once). They go on the USB
#|    copy as art/<TITLEID>.jpg (240x340 baseline JPEG, like the published ones); the console reads them from the drive."""
#|    import shutil
#|    try:
#|        import PIL  # noqa: F401
#|    except ImportError:
#|        print("  covers: skipped - they need Pillow (py -m pip install pillow)")
#|        return
#|    raw_titles = os.path.join(repo, *RAW_TITLES)
#|    ucache_path = os.path.join(repo, ".unity_cache.json")
#|    try:
#|        with open(ucache_path, encoding="utf-8") as f:
#|            ucache = json.load(f)
#|    except (OSError, ValueError):
#|        ucache = {}
#|    ustats = {"fetched": 0, "none_tids": set(), "mem": {}, "unreachable": 0, "why": "", "placeholders": 0}
#|    tids = sorted({it["title_id"] for it in mine if it.get("title_id") and not it.get("boxart_url")})
#|    made, got = {}, {"catalog": 0, "raw_art": 0, "xboxunity": 0, "none": 0}
#|    adir = os.path.join(out, *sub.split("/"))       # 2.9: art/local in the catalog folder itself (art/ is build.bat's)
#|    os.makedirs(adir, exist_ok=True)
#|    t0, last = time.time(), time.time()
#|    for k, tid in enumerate(tids, 1):
#|        dst = os.path.join(adir, tid + ".jpg")
#|        src, how = tid_src.get(tid), "catalog"
#|        if not src:
#|            src = tid_raw_cover(repo, tid)
#|            how = "raw_art"
#|        if not src and ustats["unreachable"] < 2 and not a.no_unity:
#|            if unity_fetch_cover(raw_titles, tid, tid, ucache, a, ustats, dst=os.path.join(raw_titles, tid + ".jpg")):
#|                src, how = os.path.join(raw_titles, tid + ".jpg"), "xboxunity"
#|        try:
#|            if src and how == "catalog":
#|                shutil.copyfile(src, dst)
#|            elif src:
#|                live_picture(src, dst, COVER)
#|        except (OSError, ValueError) as x:
#|            print("  cover %s: %s" % (tid, x))
#|            src = None
#|        made[tid] = "%s/%s.jpg" % (sub, tid) if src else None
#|        got[how if src else "none"] += 1
#|        if time.time() - last > 10:
#|            last = time.time()
#|            print("  covers: %d of %d games (%d fetched from XboxUnity so far)" % (k, len(tids), got["xboxunity"]), flush=True)
#|    for it in mine:
#|        if it.get("title_id") and not it.get("boxart_url") and made.get(it["title_id"]):
#|            it["boxart_url"] = made[it["title_id"]]
#|    keep = {t + ".jpg" for t, v in made.items() if v}
#|    for fn in os.listdir(adir):
#|        if fn.lower().endswith(".jpg") and fn not in keep:
#|            os.remove(os.path.join(adir, fn))
#|    try:
#|        with open(ucache_path + ".part", "w", encoding="utf-8") as f:
#|            json.dump(ucache, f, indent=1, sort_keys=True)
#|        os.replace(ucache_path + ".part", ucache_path)
#|    except OSError:
#|        pass
#|    bits = ["%d from your catalog" % got["catalog"]] if got["catalog"] else []
#|    if got["raw_art"]:
#|        bits.append("%d from raw_art\\titles" % got["raw_art"])
#|    if got["xboxunity"]:
#|        bits.append("%d fetched from XboxUnity (kept in raw_art\\titles)" % got["xboxunity"])
#|    if got["none"]:
#|        bits.append("%d without one%s" % (got["none"], " (XboxUnity not asked: --no-unity)" if a.no_unity else
#|                                          " (XboxUnity has none)" if not ustats["unreachable"] else
#|                                          " (XboxUnity didn't answer: %s - run build_local.bat again later)" % ustats["why"]))
#|    print("  covers for %d game%s: %s (%.0f s)" % (len(tids), "" if len(tids) == 1 else "s", ", ".join(bits) or "none needed",
#|                                                  time.time() - t0), flush=True)
#|
#|
#|# 2.12: your add-ons (import_dlc.py -> user_dlc_sources.json) merged with dlc.json for the USB copy only
#|USER_DLC_SCHEMA = "artemis.user_dlc_sources/1"
#|USER_DLC = "user_dlc_sources.json"
#|DLC_SCHEMA = "artemis.dlc/1"
#|DLC_ROOT = "Hdd1:\\Content\\0000000000000000"
#|DLC_TYPES = {0x00000002: None, 0x000B0000: "title_update", 0x00030000: "theme", 0x00020000: "gamer_picture", 0x00009000: "avatar_item"}
#|DLC_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
#|DLC_MAX_BYTES, DLC_MAX_TITLES, DLC_MAX_ITEMS, DLC_MAX_PER_TITLE, DLC_MAX_FILES, DLC_NAME_MAX = 4 << 20, 4096, 16384, 512, 16, 200
#|_DLC_TU = re.compile(r"\s*(?:\u00b7|-|\u2013|:)?\s*(?:Title Update|TU)\s*#?\s*\d+\s*$", re.I)
#|
#|
#|def local_dlc_item(e):
#|    """one user_dlc_sources.json item -> (dlc.json item, title ID, game name hint, [problems]) - the store's own rules
#|    for a dlc.json item (core dlc.c parse_item)"""
#|    bad = []
#|    tid = str(e.get("title_id") or "").strip().upper()
#|    if not re.fullmatch(r"[0-9A-F]{8}", tid) or tid in ("00000000", "FFFFFFFF"):
#|        bad.append("title_id: missing or not 8 hex digits")
#|    iid = e.get("id")
#|    if not isinstance(iid, str) or not DLC_ID.match(iid):
#|        bad.append("id: missing or not a-z 0-9 . _ - (64 at most)")
#|    try:
#|        ct = int(str(e.get("content_type") or "00000002"), 16)
#|    except ValueError:
#|        ct = -1
#|    if ct not in DLC_TYPES:
#|        bad.append("content_type: %s isn't an add-on type" % e.get("content_type"))
#|    want = "%s\\%s\\%08X\\" % (DLC_ROOT, tid, max(ct, 0))
#|    ip = e.get("install_path")
#|    if isinstance(ip, str) and ip and ip.replace("/", "\\").rstrip("\\").lower() != want.rstrip("\\").lower():
#|        bad.append("install_path: isn't %s" % want)
#|    url = e.get("archive_url")
#|    if not isinstance(url, str) or not re.match(r"https?://", url, re.I):
#|        bad.append("archive_url: not an http(s) link")
#|        url = ""
#|    else:
#|        url = url_encode(url)
#|        if local_url_secret(url):
#|            bad.append("archive_url: %s - links can't carry logins (they live in Hdd1:\\Artemis360\\auth.cfg)" % local_url_secret(url))
#|    pt = e.get("package_type") or os.path.splitext(urllib.parse.urlsplit(url).path)[1].lstrip(".").lower()
#|    if pt not in ("raw", "zip", "7z", "rar"):
#|        bad.append("package_type: not raw, zip, 7z or rar")
#|    size = e.get("size_bytes", 0)
#|    if size is None:
#|        size = 0
#|    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
#|        bad.append("size_bytes: not a whole number")
#|    sha = e.get("sha256") or ""
#|    if not isinstance(sha, str) or (sha and not re.fullmatch(r"[0-9a-fA-F]{64}", sha)):
#|        bad.append("sha256: not 64 hex digits")
#|    files = e.get("files")
#|    if files is not None and (not isinstance(files, list) or len(files) > DLC_MAX_FILES or not all(
#|            isinstance(x, str) and FATX_NAME.match(x) and not x.endswith((" ", ".")) for x in files)):
#|        bad.append("files: a name that doesn't fit FATX (42 plain characters, 16 names at most)")
#|    name = e.get("name") if isinstance(e.get("name"), str) and e["name"].strip() else iid
#|    if isinstance(name, str):
#|        name = name.strip().encode("utf-8")[:DLC_NAME_MAX].decode("utf-8", "ignore").rstrip()
#|    if bad:
#|        return None, tid, "", bad
#|    it = {"id": iid, "name": name, "content_type": "%08X" % ct, "install_path": want, "archive_url": url,
#|          "size_bytes": size, "sha256": sha.lower(), "package_type": pt}
#|    if DLC_TYPES[ct]:
#|        it["kind"] = DLC_TYPES[ct]
#|    if files:
#|        it["files"] = files
#|    if isinstance(e.get("magic"), (str, list)) and e["magic"]:
#|        it["magic"] = e["magic"]
#|    if e.get("inspected") is False:
#|        it["inspected"] = False
#|    if e.get("requires_auth") is True:
#|        it["requires_auth"] = True
#|    hint = e.get("game_title") if isinstance(e.get("game_title"), str) else ""
#|    return it, tid, hint.strip(), []
#|
#|
#|def local_dlc_names(items, ititles):
#|    """title ID -> game name: catalog entries (game_title, games, title updates' titles), then games_index.json"""
#|    names, rank = {}, {}
#|    for it in items:
#|        t = it.get("title_id")
#|        if not isinstance(t, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", t):
#|            continue
#|        t = t.upper()
#|        title = it.get("title") if isinstance(it.get("title"), str) else ""
#|        for r, nm in ((0, it.get("game_title") if isinstance(it.get("game_title"), str) else ""),
#|                      (1, title if it.get("kind", "game") == "game" else ""),
#|                      (2, _DLC_TU.sub("", title) if it.get("kind") == "title_update" and _DLC_TU.search(title) else "")):
#|            nm = re.sub(r" \((?:v[\d.]+|[0-9A-F]{8})\)$", "", (nm or "").strip())
#|            if nm and r < rank.get(t, 99):
#|                names[t], rank[t] = nm, r
#|    for t in ititles or []:
#|        if isinstance(t, dict) and isinstance(t.get("title_id"), str) and t.get("title"):
#|            names.setdefault(t["title_id"].upper(), str(t["title"]).strip())
#|    return names
#|
#|
#|def local_dlc_write(out, doc):
#|    with open(os.path.join(out, "dlc.json.part"), "w", encoding="utf-8", newline="\n") as f:
#|        f.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
#|    os.replace(os.path.join(out, "dlc.json.part"), os.path.join(out, "dlc.json"))
#|
#|
#|def local_dlc(repo, out, dsrc, a, base, catalog_items, ititles):
#|    """the folder's dlc.json (links rebased) + user_dlc_sources.json -> <out>/dlc.json; never the folder's own.
#|    -> (note for the summary, False when the result was too big for the store)"""
#|    public, pub_path = None, os.path.join(repo, "dlc.json")
#|    if not a.only_mine and os.path.exists(pub_path):
#|        try:
#|            with open(pub_path, encoding="utf-8-sig") as f:
#|                public = json.load(f)
#|            if not isinstance(public, dict) or not isinstance(public.get("titles"), dict):
#|                raise ValueError("no \"titles\" object")
#|        except (OSError, ValueError) as x:
#|            print("  note: dlc.json not copied (%s)" % x)
#|            public = None
#|    user = None
#|    if dsrc and not a.no_dlc and os.path.exists(dsrc):
#|        try:
#|            with open(dsrc, encoding="utf-8-sig") as f:
#|                user = json.load(f)
#|            if not isinstance(user, dict) or not isinstance(user.get("items"), list):
#|                raise ValueError("no \"items\" list (it should be an %s file from import_dlc.py)" % USER_DLC_SCHEMA)
#|            if user.get("schema") not in (None, USER_DLC_SCHEMA):
#|                print("  note: %s: schema is %r, expected %s - reading it anyway" % (os.path.basename(dsrc), user.get("schema"), USER_DLC_SCHEMA))
#|        except (OSError, ValueError) as x:
#|            print("  %s can't be read (%s) - your add-ons are left out of dlc.json." % (os.path.basename(dsrc), x))
#|            user = None
#|    if public is None and user is None:
#|        return "", True
#|    if public is not None:
#|        local_rebase(public, base)
#|    if user is None:                                   # only the published one: copied as before
#|        local_dlc_write(out, public)
#|        return " and dlc.json", True
#|    titles = {k: v for k, v in (public or {}).get("titles", {}).items() if isinstance(v, dict)}
#|    urls, ids = set(), set()
#|    for t in titles.values():
#|        for it in t.get("items") or []:
#|            if isinstance(it, dict):
#|                if isinstance(it.get("archive_url"), str):
#|                    urls.add(url_encode(it["archive_url"]))
#|                if isinstance(it.get("id"), str):
#|                    ids.add(it["id"])
#|    names = local_dlc_names(catalog_items, ititles)
#|    added, same, problems, touched, hints = 0, 0, 0, set(), {}
#|    for n, e in enumerate(user["items"], 1):
#|        if not isinstance(e, dict):
#|            print("  add-on %d: not a JSON object" % n)
#|            problems += 1
#|            continue
#|        it, tid, hint, bad = local_dlc_item(e)
#|        if bad:
#|            problems += 1
#|            print("  add-on %s: %s" % (e.get("id") or n, "; ".join(bad)))
#|            continue
#|        if it["archive_url"] in urls:
#|            same += 1
#|            continue
#|        first, k = it["id"], 2
#|        while it["id"] in ids:
#|            it["id"] = "%s-%d" % (first[:60].rstrip("-._"), k)
#|            k += 1
#|        ids.add(it["id"])
#|        urls.add(it["archive_url"])
#|        t = titles.get(tid)
#|        if t is None:
#|            t = titles[tid] = {"game_title": None, "dlc_count": 0, "items": []}
#|        if not isinstance(t.get("items"), list):
#|            t["items"] = []
#|        t["items"].append(it)
#|        if hint:
#|            hints.setdefault(tid, hint)
#|        touched.add(tid)
#|        added += 1
#|    for tid in touched:
#|        t = titles[tid]
#|        if not t.get("game_title"):
#|            t["game_title"] = names.get(tid) or hints.get(tid) or "Title %s" % tid
#|        t["items"].sort(key=lambda i: (str(i.get("name") or "").casefold(), str(i.get("id"))))
#|        t["dlc_count"] = len(t["items"])
#|    titles = {k: titles[k] for k in sorted(titles) if titles[k].get("items")}           # sparse: no game without add-ons
#|    nitems = sum(len(t["items"]) for t in titles.values())
#|    if same:
#|        print("  your add-ons: %d already in dlc.json (the same link) - left out" % same)
#|    if problems:
#|        print("  your add-ons: %d with problems left out (fix them in %s)" % (problems, os.path.basename(dsrc)))
#|    over = [k for k, t in titles.items() if len(t["items"]) > DLC_MAX_PER_TITLE]
#|    if over:
#|        print("  note: %d game%s more than %d add-ons (%s) - the store shows the first %d" % (
#|            len(over), " has" if len(over) == 1 else "s have", DLC_MAX_PER_TITLE, ", ".join(over[:4]), DLC_MAX_PER_TITLE))
#|    missing = sorted(t for t in touched if t not in names)
#|    if missing:
#|        print("  your add-ons: %d game%s not in your catalog or game directory (%s%s) - the store shows add-ons on a game's page"
#|              % (len(missing), " is" if len(missing) == 1 else "s are", ", ".join(missing[:6]), " ..." if len(missing) > 6 else ""))
#|    doc = {"schema": DLC_SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
#|           "generator": "build_catalog.py %s local (created by V\u00a3XN\u00d8IR)" % VERSION, "titles": titles}
#|    size = len(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
#|    if len(titles) > DLC_MAX_TITLES or nitems > DLC_MAX_ITEMS or size > DLC_MAX_BYTES:
#|        print("WARNING: the local dlc.json would hold %s games, %s add-ons, %.1f MB - the store reads up to %s games, %s add-ons "
#|              "and 4 MB and would ignore all of it, so dlc.json was NOT written. Take some add-ons out of %s." % (
#|                  format(len(titles), ","), format(nitems, ","), size / 1048576.0, format(DLC_MAX_TITLES, ","),
#|                  format(DLC_MAX_ITEMS, ","), os.path.basename(dsrc)))
#|        return "", False
#|    local_dlc_write(out, doc)
#|    print("  dlc.json: %d add-on%s of yours for %d game%s%s - %s add-ons for %s games in all" % (
#|        added, "" if added == 1 else "s", len(touched), "" if len(touched) == 1 else "s",
#|        " + the published dlc.json" if public is not None else "", format(nitems, ","), format(len(titles), ",")))
#|    return " and dlc.json", True
#|
#|
#|def main_local(argv):
#|    ap = argparse.ArgumentParser(prog="build_catalog.py local",
#|                                 description="Your published catalog.json + user_sources.json -> local_catalog/Artemis360/catalog.json "
#|                                             "for the USB copy, or with --out . straight into the folder's own catalog.json.")
#|    ap.add_argument("repo", help="the Artemis360-Catalog folder (run build.bat there first)")
#|    ap.add_argument("sources", nargs="?", help="user_sources.json (default: the one in the repo folder)")
#|    ap.add_argument("--out", help="output folder (default: <repo>/local_catalog); Artemis360\\ is made inside it. "
#|                                  "The catalog folder itself (--out .) writes its own catalog.json and version.txt")
#|    ap.add_argument("--base-url", default=LOCAL_BASE_URL,
#|                    help="where the published catalog lives, for its relative picture links (default: %(default)s)")
#|    ap.add_argument("--only-mine", action="store_true", help="just your entries, without the published catalog")
#|    ap.add_argument("--keep-going", action="store_true", help="leave out entries with problems instead of stopping")
#|    ap.add_argument("--catalog-id", default="artemis360-local")
#|    ap.add_argument("--name", default="Artemis 360 + my links")
#|    ap.add_argument("--no-covers", action="store_true", help="no cover pictures for your entries")
#|    ap.add_argument("--no-unity", action="store_true", help="covers only from your catalog and raw_art\\titles, don't ask XboxUnity")
#|    ap.add_argument("--tu-titles", action="store_true",
#|                    help="add your games' title IDs to tu_titles.txt, so pull_tus.bat gets their official title updates")
#|    ap.add_argument("--refresh-unity", action="store_true", help="ask XboxUnity again for titles it had no cover for")
#|    ap.add_argument("--dlc-sources", help="2.12: your add-ons from import_dlc.py (default: user_dlc_sources.json in the repo folder)")
#|    ap.add_argument("--no-dlc", action="store_true", help="2.12: leave your add-ons (user_dlc_sources.json) out of dlc.json")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--unity-base", default=UNITY, help=argparse.SUPPRESS)
#|    ap.add_argument("--unity-assets", default=None, help=argparse.SUPPRESS)
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    print("build_catalog %s (local catalog: yours + user_sources.json + user_dlc_sources.json) - created by V\u00a3XN\u00d8IR" % VERSION, flush=True)
#|    repo = os.path.abspath(a.repo)
#|    src = os.path.abspath(a.sources or os.path.join(repo, "user_sources.json"))
#|    dsrc = os.path.abspath(a.dlc_sources or os.path.join(repo, USER_DLC))
#|    has_dlc = os.path.exists(dsrc) and not a.no_dlc
#|    out_root = os.path.abspath(a.out or os.path.join(repo, "local_catalog"))
#|    root = os.path.normcase(out_root) == os.path.normcase(repo)      # 2.9: straight into the folder's own catalog.json
#|    out = repo if root else os.path.join(out_root, "Artemis360")
#|    for d in (os.path.join(repo, "entries"), os.path.join(repo, "raw_art")):    # build.bat reads these two: nothing goes in them
#|        if os.path.normcase(out).startswith(os.path.normcase(d) + os.sep) or os.path.normcase(out_root) == os.path.normcase(d):
#|            print("--out %s is inside %s, which build.bat reads - pick another folder (or --out . for the catalog folder itself)." % (
#|                a.out, os.path.basename(d)))
#|            return 1
#|    if root and a.only_mine:
#|        print("--only-mine with --out . would leave only your entries in the folder's catalog.json - drop one of them.")
#|        return 1
#|    try:
#|        with open(src, encoding="utf-8-sig") as f:
#|            doc = json.load(f)
#|    except OSError:
#|        if not has_dlc:
#|            print("No %s - run import_sources.bat first (it writes your links there; import_dlc.bat writes %s)." % (src, USER_DLC))
#|            return 1
#|        print("  no %s - only your add-ons (%s) are added" % (os.path.basename(src), USER_DLC))
#|        doc = {"schema": USER_SOURCES_SCHEMA, "items": []}
#|    except ValueError as x:
#|        print("%s isn't valid JSON: %s" % (src, x))
#|        return 1
#|    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
#|        print("%s has no \"items\" list (it should be an %s file from import_sources.py)." % (src, USER_SOURCES_SCHEMA))
#|        return 1
#|    if doc.get("schema") not in (None, USER_SOURCES_SCHEMA):
#|        print("  note: schema is %r, expected %s - reading it anyway" % (doc.get("schema"), USER_SOURCES_SCHEMA))
#|    base_items, tid_src, idoc, ititles, bound = [], {}, None, [], 0
#|    named = local_names(doc["items"])
#|    cat, dropped = {}, 0
#|    # 2.9: your entries replace any copy of them already in catalog.json (a local catalog dropped into the folder, or the
#|    # last "--out ." run); with --out . the ids that run added (.local_merge.json) go too, so removed entries don't stay
#|    replace = {e.get("id") for e in doc["items"] if isinstance(e, dict) and e.get("id")}
#|    if root:
#|        try:
#|            with open(os.path.join(repo, LOCAL_MERGE), encoding="utf-8") as f:
#|                replace |= set(json.load(f).get("ids") or [])
#|        except (OSError, ValueError, AttributeError, TypeError):
#|            pass
#|    if not a.only_mine:
#|        cpath = os.path.join(repo, "catalog.json")
#|        try:
#|            with open(cpath, encoding="utf-8-sig") as f:
#|                cat = json.load(f)
#|            base_items = [it for it in cat.get("items", []) if isinstance(it, dict)]
#|        except (OSError, ValueError, AttributeError) as x:
#|            print("Can't read %s (%s) - run build.bat first, or use --only-mine for just your entries." % (cpath, x))
#|            return 1
#|        n0 = len(base_items)
#|        base_items = [it for it in base_items if it.get("id") not in replace]
#|        dropped = n0 - len(base_items)
#|        if dropped and not root:
#|            print("  %d of your entries were in catalog.json already (a local catalog copied into the folder?) - yours are used" % dropped)
#|        base = a.base_url if a.base_url.endswith("/") else a.base_url + "/"
#|        try:                                          # which of build.bat's pictures are real covers (not placeholders)
#|            with open(os.path.join(repo, ".art_cache.json"), encoding="utf-8") as f:
#|                acache = json.load(f)
#|        except (OSError, ValueError):
#|            acache = {}
#|        for it in base_items:
#|            rel = it.get("boxart_url")
#|            sig = acache.get(rel) if isinstance(rel, str) else None
#|            if it.get("title_id") and it.get("kind", "game") in ("game", "title_update") and isinstance(sig, list) and sig and \
#|                    sig[0] != "placeholder" and not urllib.parse.urlsplit(rel).scheme and os.path.exists(os.path.join(repo, rel.replace("/", os.sep))):
#|                if it.get("kind", "game") == "game" or it["title_id"] not in tid_src:
#|                    tid_src[it["title_id"]] = os.path.join(repo, rel.replace("/", os.sep))
#|            if not root:                              # next to catalog.json its relative links already work
#|                local_rebase(it, base)
#|        try:                                          # the XboxUnity game directory (pull_titles.bat)
#|            idoc, ititles = index_load(repo)
#|        except ValueError as x:
#|            print("Stopped: %s. Nothing was written." % x)
#|            return 1
#|        if idoc is not None:
#|            tidx = {t["title_id"]: t for t in ititles}
#|            for t in ititles:
#|                rel = t.get("cover_url")
#|                sig = acache.get(rel) if rel else None
#|                if rel and isinstance(sig, list) and sig and sig[0] != "placeholder" and os.path.exists(os.path.join(repo, rel.replace("/", os.sep))):
#|                    tid_src.setdefault(t["title_id"], os.path.join(repo, rel.replace("/", os.sep)))
#|            for e in doc["items"]:                    # your links bound to their games: the directory's name and section
#|                if isinstance(e, dict) and e.get("_named") and e.get("title_id") in tidx:
#|                    t = tidx[e["title_id"]]
#|                    m = re.search(r" \((v[\d.]+|[0-9A-F]{8})\)$", e.get("title", ""))
#|                    e["title"] = (t["title"] + (m.group(0) if m else ""))[:128]
#|                    e["section"] = t.get("section", e.get("section"))
#|                    bound += 1
#|    for e in doc["items"]:
#|        if isinstance(e, dict):
#|            e.pop("_named", None)
#|    ids = {it.get("id") for it in base_items}
#|    urls = {it.get("archive_url") for it in base_items}
#|    mine, problems, same, nohash, nosize = [], 0, 0, 0, 0
#|    for n, e in enumerate(doc["items"], 1):
#|        if not isinstance(e, dict):
#|            print("  item %d: not a JSON object" % n)
#|            problems += 1
#|            continue
#|        name = "%s.json" % (e.get("id") or "item %d" % n)
#|        it, bad, warn = live_check(dict(e), name)
#|        for u in [it.get("archive_url")] + list(it.get("archive_parts") or []):
#|            if isinstance(u, str) and local_url_secret(u):
#|                bad.append("archive_url: %s - links can't carry logins (they live in Hdd1:\\Artemis360\\auth.cfg)" % local_url_secret(u))
#|        if it.get("id") in ids:
#|            bad.append("id: %s is also in your catalog - give this entry another id in %s" % (it["id"], os.path.basename(src)))
#|        if it.get("archive_url") in urls and it.get("id") not in ids:
#|            same += 1
#|            print("  %s: the same link is already in your catalog - left out" % it.get("id"))
#|            continue
#|        if bad:
#|            problems += 1
#|            print("  %s: %s" % (e.get("id") or "item %d" % n, "; ".join(bad)))
#|            continue
#|        nohash += any(w.startswith("no sha256 or sha1") for w in warn)
#|        nosize += any(w.startswith("no size_bytes") for w in warn)
#|        warn = [w for w in warn if not w.startswith(("the file is ", "no sha256 or sha1", "no size_bytes"))]
#|        ids.add(it["id"])
#|        urls.add(it["archive_url"])
#|        mine.append(it)
#|        if len(doc["items"]) <= 40:
#|            print("  %-30s %-9s %s%s" % (it["id"], it["section"], it["title"], " (login)" if it.get("requires_auth") else ""))
#|            for w in warn:
#|                print("      note: %s" % w)
#|    if nohash or nosize:
#|        print("  %s" % "; ".join(x for x in (
#|            "%d without a sha256 or sha1 (the console can't check those downloads)" % nohash if nohash else "",
#|            "%d without a size (no free-space check before they download)" % nosize if nosize else "") if x))
#|    if problems and not a.keep_going:
#|        print("Stopped: %d entr%s with problems (fix them in %s, or --keep-going to leave them out). Nothing was written." % (
#|            problems, "y" if problems == 1 else "ies", os.path.basename(src)))
#|        return 1
#|    if not mine and not base_items and not (has_dlc and not root):
#|        print("Nothing to write.")
#|        return 1
#|    os.makedirs(out, exist_ok=True)
#|    if named:
#|        print("  title IDs: %d of your entries have one in their name (shown without it; covers and title updates go by it)" % named)
#|    if idoc is not None:
#|        itids = {t["title_id"] for t in ititles}
#|        bound = sum(1 for it in mine if it.get("title_id") in itids)
#|        bgames = len({it.get("title_id") for it in mine if it.get("title_id") in itids})
#|        print("  game directory: %d of your entries bound to %d of its %s games (they show its names; the rest show "
#|              "\"No source linked\")" % (bound, bgames, format(len(ititles), ",")))
#|    if mine and not a.no_covers:
#|        local_covers(repo, out, mine, tid_src, a, "art/local" if root else "art")
#|    tu_tids = {it.get("title_id") for it in base_items if it.get("kind") == "title_update"}
#|    my_tids = {it.get("title_id") for it in mine if it.get("title_id")}
#|    if my_tids:
#|        print("  title updates: your catalog has some for %d of your %d games%s" % (
#|            len(my_tids & tu_tids), len(my_tids), "" if my_tids <= tu_tids or a.tu_titles else
#|            " (build_local.bat --tu-titles, then pull_tus.bat, gets the official ones for the rest)"))
#|    if a.tu_titles and my_tids:
#|        tpath = os.path.join(repo, TU_LIST)
#|        try:
#|            with open(tpath, encoding="utf-8-sig") as f:
#|                ttext = f.read()
#|        except OSError:
#|            ttext = TU_TEMPLATE
#|        have = {m.group(1).upper() for m in re.finditer(r"^\s*([0-9A-Fa-f]{8})\b", ttext, re.M)}
#|        names = {}
#|        for it in mine:
#|            if it.get("title_id"):
#|                names.setdefault(it["title_id"], re.sub(r" \(v[\d.]+\)$", "", it["title"]))
#|        add = sorted(t for t in my_tids if t not in have)
#|        if add:
#|            if os.path.exists(tpath):
#|                import shutil
#|                shutil.copyfile(tpath, tpath + ".bak")
#|            with open(tpath, "w", encoding="utf-8", newline="\n") as f:
#|                f.write(ttext.rstrip("\n") + "\n\n# your games (build_local.bat --tu-titles)\n")
#|                f.write("".join("%s   # %s\n" % (t, names.get(t, "")[:80]) for t in add))
#|        print("  tu_titles.txt: %d of your games added (%d were in it already). Next: pull_tus.bat, build.bat, build_local.bat." % (
#|            len(add), len(my_tids) - len(add)))
#|    mine.sort(key=lambda it: it["title"].casefold())      # A-Z: the store's grids open A-Z and load covers in this order
#|    items = base_items + mine
#|    if root and has_dlc:                              # 2.12: the folder's dlc.json is the public one - never yours
#|        print("  %s: not merged with --out . (the folder's dlc.json stays as build_dlc.bat made it); build_local.bat without"
#|              " --out puts your add-ons in local_catalog\\Artemis360\\dlc.json" % USER_DLC)
#|    hd = {"schema": "artemis.catalog/1", "catalog_id": a.catalog_id, "name": a.name}
#|    if root:                                          # 2.9: the folder's own catalog keeps its name
#|        hd.update({k: cat[k] for k in ("schema", "catalog_id", "name") if isinstance(cat.get(k), str) and cat[k]})
#|    head = json.dumps(hd, ensure_ascii=False, separators=(",", ":"))
#|    body = head[:-1] + ',"items":[\n' + ",\n".join(json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items) + "\n]}\n"
#|    cpath = os.path.join(out, "catalog.json")
#|    with open(cpath + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write(body)
#|    os.replace(cpath + ".part", cpath)
#|    if root:                                          # 2.9: version.txt names the new catalog.json; dlc.json, ia\ and
#|        ver = local_version(repo, sha256_file(cpath), len(items))   # games_index.json are already in this folder
#|        with open(os.path.join(repo, LOCAL_MERGE + ".part"), "w", encoding="utf-8", newline="\n") as f:
#|            json.dump({"about": "ids build_catalog.py local --out . added to catalog.json (replaced on its next run)",
#|                       "ids": sorted(it["id"] for it in mine)}, f, indent=1)
#|        os.replace(os.path.join(repo, LOCAL_MERGE + ".part"), os.path.join(repo, LOCAL_MERGE))
#|        print("Wrote %s: %d entr%s of yours + %d from your published catalog%s%s; version.txt (version %s)." % (
#|            cpath, len(mine), "y" if len(mine) == 1 else "ies", len(base_items),
#|            " (%d earlier cop%s of yours replaced)" % (dropped, "y" if dropped == 1 else "ies") if dropped else "",
#|            ", %d left out" % (problems + same) if problems or same else "", ver))
#|        print("Next: push the folder; consoles pick the new catalog.json up at their next start. build.bat rebuilds catalog.json from"
#|              " entries\\ alone, so run this again after it.")
#|        return 0
#|    if idoc is not None:                              # the directory, its covers pointed at the published repo
#|        local_rebase(ititles, base)
#|        ihead = json.dumps({"schema": INDEX_SCHEMA, "source": idoc.get("source") or "", "count": len(ititles)}, ensure_ascii=False, separators=(",", ":"))
#|        ibody = ihead[:-1] + ',"titles":[\n' + ",\n".join(json.dumps(t, ensure_ascii=False, separators=(",", ":")) for t in ititles) + "\n]}\n"
#|        with open(os.path.join(out, INDEX_FILE + ".part"), "w", encoding="utf-8", newline="\n") as f:
#|            f.write(ibody)
#|        os.replace(os.path.join(out, INDEX_FILE + ".part"), os.path.join(out, INDEX_FILE))
#|    dlc_note, _ = local_dlc(repo, out, dsrc, a, a.base_url if a.base_url.endswith("/") else a.base_url + "/",
#|                            items, ititles)       # 2.12: dlc.json + your add-ons (user_dlc_sources.json)
#|    ia_note = ""
#|    isrc = os.path.join(repo, "ia", "catalog.json")
#|    if not a.only_mine and os.path.exists(isrc):      # store 0.6.0: the Internet Archive catalog (manifests are relative to it)
#|        import shutil
#|        try:
#|            iout = os.path.join(out, "ia")
#|            if os.path.isdir(os.path.join(iout, "manifests")):
#|                shutil.rmtree(os.path.join(iout, "manifests"))
#|            os.makedirs(os.path.join(iout, "manifests"), exist_ok=True)
#|            shutil.copyfile(isrc, os.path.join(iout, "catalog.json"))
#|            mdir = os.path.join(repo, "ia", "manifests")
#|            nman = 0
#|            if os.path.isdir(mdir):
#|                for fn in os.listdir(mdir):
#|                    if fn.lower().endswith(".json"):
#|                        shutil.copyfile(os.path.join(mdir, fn), os.path.join(iout, "manifests", fn))
#|                        nman += 1
#|            ia_note = ", ia\\catalog.json (+ %d manifest%s)" % (nman, "" if nman == 1 else "s")
#|        except OSError as x:
#|            print("  note: ia\\ not copied (%s)" % x)
#|    nauth = sum(1 for it in mine if it.get("requires_auth"))
#|    print("Wrote %s%s%s: %d entr%s of yours%s%s." % (
#|        cpath, dlc_note, ia_note, len(mine), "y" if len(mine) == 1 else "ies",
#|        " + %d from your published catalog" % len(base_items) if base_items else "",
#|        ", %d left out" % (problems + same) if problems or same else ""))
#|    print("Next: copy the Artemis360 folder from %s to the root of a USB drive (Usb0:\\Artemis360\\catalog.json) and pick the"
#|          " USB copy in Artemis's Settings > Store catalog." % out_root)
#|    if nauth:
#|        print("      %d of your entr%s a login: put an auth.cfg (or cookies.txt) for those sites on the same USB drive, or enter it"
#|              " on Settings > Network > Server logins from your phone/PC." % (nauth, "y needs" if nauth == 1 else "ies need"))
#|    ncov = sum(1 for it in mine if it.get("boxart_url"))
#|    print("      %s" % ("%d of your entries have a cover (in %s)." % (ncov, os.path.join(out, "art")) if ncov else
#|                       "Your entries have no cover pictures."))
#|    return 0
#|
#|
#|if __name__ == "__main__":
#|    if len(sys.argv) > 1 and sys.argv[1] == "live":
#|        sys.exit(main_live(sys.argv[2:]))
#|    if len(sys.argv) > 1 and sys.argv[1] in ("pull-tus", "--pull-unity"):
#|        sys.exit(main_pull_tus(sys.argv[2:]))
#|    if len(sys.argv) > 1 and sys.argv[1] in ("title-id", "--title-id"):   # 2.4
#|        sys.exit(main_title_id(sys.argv[2:]))
#|    if len(sys.argv) > 1 and sys.argv[1] == "pull-titles":                 # the XboxUnity game directory (no links)
#|        sys.exit(main_pull_titles(sys.argv[2:]))
#|    if len(sys.argv) > 1 and sys.argv[1] == "local":                       # your links -> local_catalog (never the repo)
#|        sys.exit(main_local(sys.argv[2:]))
#|    sys.exit(main())
#@end build_catalog.py

#@tool build_dlc_catalog.py version=1.2 sha256=644a46f1c08329a758063495ee7c055d2f8c9e66bfdea9a3f5a187765db54f8e lines=1945
#|#!/usr/bin/env python3
#|"""
#|build_dlc_catalog.py - make dlc.json (schema "artemis.dlc/1"), the Artemis 360
#|store's add-on catalog, from your own add-on packages. Python 3 standard
#|library only. Created by V\u00a3XN\u00d8IR.
#|
#|    py build_dlc_catalog.py --base-catalog catalog.json --source dlc_staging --output dlc.json
#|
#|dlc.json is SPARSE: a game is in it only when it has at least one add-on, so
#|catalog.json never carries empty DLC lists and the store shows the
#|"DLC / Add-ons" row only on games that have some.
#|
#|--base-catalog  your catalog.json (artemis.catalog/1). Every 8-hex title ID in it
#|                (title_id, needs_title_id, requires[]) is a game add-ons may
#|                belong to; the game's name comes from a "game" entry, a title
#|                update's title ("Halo: Reach · Title Update 1" -> "Halo: Reach")
#|                or an explicit "game_title" field.
#|--source        (repeatable) one of:
#|                - a folder: every .zip / .7z / .rar / raw STFS file in it (any
#|                  depth) is one add-on item;
#|                - a JSON index of files you host (a local path or an http(s) URL):
#|                    {"base_url": "https://my.server/dlc/",
#|                     "items": [ "https://my.server/dlc/Pack 1.zip",
#|                                {"url": "Pack 2.7z", "path": "D:/staging/Pack 2.7z"},
#|                                {"url": "https://my.server/dlc/x.bin", "title_id": "41560855",
#|                                 "name": "My Add-on", "size_bytes": 1234, "sha256": "..."} ]}
#|                  An item with a local "path" is read from disk; one with only a
#|                  URL is looked at over HTTP Range requests (the zip's file list
#|                  and the first 5.9 KB of each package, not the whole file);
#|                  --no-remote-peek trusts the fields you wrote instead.
#|--entries       (1.1, repeatable) a folder of add-on entries, one JSON file each - entries_dlc\\<title ID>\\<id>.json
#|                as import_dlc.py --to-entries-dlc writes them: archive_url, title_id (or the folder's name),
#|                name, id, content_type, size_bytes, sha256, files, game_title. Each is looked at over HTTP
#|                Range like an index item (--no-remote-peek, or "requires_auth": true, trusts the fields
#|                instead); "game_title" names a game the base catalog has no name for.
#|--output        dlc.json to write.
#|
#|1.2 - remote archives quickly (hundreds of .zip bundles on archive.org and the like):
#|  - dlc_inspect_cache.json (next to --output; --cache FILE, --no-cache): what each remote archive held, keyed
#|    by (archive_url, size_bytes, sha1). The next run reuses it with no request at all; --refresh-cache looks at
#|    everything again. It's saved every 25 archives and when the run ends or is stopped (Ctrl+C), so nothing
#|    looked at is lost, and .gitignore gets a line for it.
#|  - one kept-alive connection per server (a new one only when the server closed it), redirects followed once,
#|    256 KiB blocks, and neighbouring blocks asked for in one request; --jobs N archives at once (default 4).
#|    Links behind a proxy (HTTPS_PROXY ...) go through urllib as before.
#|  - --max-inspect-members N (default 8): in a remote archive with more packages than that, the headers of N
#|    are read; once they're one game's add-ons, the others (named like packages) are listed with their
#|    sibling's header instead of a request each - every package in the zip's file list is still counted and
#|    listed in "files". SVOD headers and files with other names are always read. --inspect-all-members reads
#|    every header (a cache entry made with the cap isn't used then).
#|  - a progress line every 25 remote archives: [100/882] inspected - cached: 75, probed: 25.
#|  - --no-inspect: no request at all - every entry / index item is built from its own fields (title_id, name or
#|    title, archive_url, size_bytes, sha256, requires_auth), like --no-remote-peek; local files are still read.
#|  - title ID remap for add-ons whose title ID comes from their entry or path, not a header: 0001F821 ->
#|    FFFE07DF (both name "Optional Media Update"), more with --remap OLD=NEW. A header's title ID is never
#|    changed: the console refuses an add-on whose header names another game than the one it's listed under.
#|
#|What makes a package an add-on: an Xbox 360 STFS package ("LIVE" or "PIRS"
#|at offset 0; "CON " too with --allow-con) whose content type is 00000002
#|(Marketplace content). With --include-tu a title update (000B0000) kept in
#|Content is listed too (tagged "kind": "title_update"); --allow-type adds
#|themes (00030000), gamer pictures (00020000) or avatar items (00009000).
#|Inside a .zip / .7z the packages are found by their header bytes; a .rar is
#|read with 7-Zip if it's installed (7z / 7za / 7zz), otherwise - like a 7z
#|the reader can't open - its title ID comes from the folder or file name
#|(".../41560855/My Pack.rar", "41560855 My Pack.rar").
#|
#|Only items whose title ID is in the base catalog are written (the others are
#|listed as warnings; --keep-unmatched keeps them, named from the package).
#|An archive must hold one game's packages; readme / .nfo / pictures next to
#|them are fine, anything else stops that archive (the console would refuse
#|it the same way).
#|
#|Links: a folder item's archive_url is --base-url + its path in the folder
#|(--flat: the file name only, for GitHub Releases), or the path alone, which
#|the console resolves next to dlc.json. Sizes and SHA-256 are read from local
#|files; for URL-only items they come from the index, or --compute-sha256
#|downloads them once.
#|
#|If version.txt sits next to the output (or --version-file names one), its
#|dlc_sha256 / dlc_titles / dlc_items lines are updated and every other line
#|is kept: the store then downloads dlc.json only when it changed. build.bat
#|rewrites version.txt, so run this after it (build_dlc.bat does).
#|"""
#|
#|import argparse
#|import bz2
#|import collections
#|import concurrent.futures
#|import datetime
#|import hashlib
#|import http.client
#|import io
#|import json
#|import lzma
#|import os
#|import re
#|import shutil
#|import ssl
#|import struct
#|import subprocess
#|import sys
#|import threading
#|import time
#|import urllib.error
#|import urllib.parse
#|import urllib.request
#|import zipfile
#|import zlib
#|
#|VERSION = "1.2"
#|SCHEMA = "artemis.dlc/1"
#|CONTENT_ROOT = "Hdd1:\\Content\\0000000000000000"
#|USER_AGENT = "Artemis360-DLC-Builder/%s" % VERSION
#|
#|STFS_HEAD = 0x1712            # through the title name (0x1691 + 0x80) and the transfer flags
#|STFS_MIN = 0x364              # through the title ID
#|MAGICS = (b"LIVE", b"PIRS", b"CON ")
#|
#|CT_DLC = 0x00000002
#|CT_TU = 0x000B0000
#|ADDON_KINDS = {0x00000002: "dlc", 0x000B0000: "title_update", 0x00030000: "theme",
#|               0x00020000: "gamer_picture", 0x00009000: "avatar_item"}
#|CT_NAMES = {
#|    0x00000001: "saved game", 0x00000002: "Marketplace content (DLC)", 0x00000003: "publisher",
#|    0x00001000: "Xbox 360 title", 0x00002000: "IPTV pause buffer", 0x00004000: "installed game",
#|    0x00005000: "original Xbox game", 0x00007000: "Games on Demand", 0x00009000: "avatar item",
#|    0x00010000: "profile", 0x00020000: "gamer picture", 0x00030000: "theme", 0x00040000: "cache file",
#|    0x00050000: "storage download", 0x00060000: "Xbox saved game", 0x00070000: "Xbox download",
#|    0x00080000: "game demo", 0x00090000: "video", 0x000A0000: "game title", 0x000B0000: "title update",
#|    0x000C0000: "game trailer", 0x000D0000: "Arcade title", 0x000E0000: "XNA", 0x000F0000: "license store",
#|    0x00100000: "movie", 0x00200000: "TV", 0x00300000: "music video", 0x00400000: "game video",
#|    0x00500000: "podcast video", 0x00600000: "viral video", 0x02000000: "community game",
#|}
#|
#|SIG_ZIP = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
#|SIG_7Z = b"7z\xbc\xaf\x27\x1c"
#|SIG_RAR = b"Rar!\x1a\x07"
#|JUNK_EXT = (".txt", ".nfo", ".url", ".md", ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".sfv", ".diz",
#|            ".htm", ".html", ".pdf", ".rtf", ".sha256", ".md5", ".sha1")
#|JUNK_NAMES = ("thumbs.db", "desktop.ini", ".ds_store")
#|SIDE_EXT = (".sha256", ".json")       # <file>.sha256 / <file>.json next to a folder item
#|FATX_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !#$%&'()-.@[]^_`{}~")
#|HEX8 = re.compile(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{8})(?![0-9A-Fa-f])")
#|DATA_PART = re.compile(r"^Data\d{4}$", re.I)
#|DEFAULT_MAX_MEMBERS = 8      # 1.2: package headers read per remote archive (the rest take a sibling's)
#|PROGRESS_EVERY = 25          # 1.2: a progress line every this many remote archives
#|SYSTEM_TID_REMAP = {         # 1.2: title IDs from an entry or a path (never from a header) moved to another
#|    "0001F821": "FFFE07DF",  # Optional Media Update: listed under both; FFFE07DF is the one in games_index.json
#|}
#|REMOTE_7Z_BUDGET = 64 << 20   # unpacked bytes a remote solid 7z may be decoded for its headers
#|
#|
#|class BuildError(Exception):
#|    pass
#|
#|
#|class Log(object):
#|    def __init__(self, verbose=False):
#|        self.verbose = verbose
#|        self.warnings = []
#|
#|    def warn(self, msg):
#|        self.warnings.append(msg)
#|        print("warning: " + msg, file=sys.stderr)
#|
#|    def info(self, msg):
#|        if self.verbose:
#|            print("  " + msg)
#|
#|
#|LOG = Log()
#|
#|
#|# --------------------------------------------------------------------------- STFS
#|def _be32(b, off):
#|    return struct.unpack_from(">I", b, off)[0]
#|
#|
#|def _utf16be(b, off, size):
#|    raw = bytes(b[off:off + size])
#|    out = []
#|    for i in range(0, len(raw) - 1, 2):
#|        c = (raw[i] << 8) | raw[i + 1]
#|        if c == 0:
#|            break
#|        out.append(chr(c) if c >= 32 else " ")
#|    return "".join(out).strip()
#|
#|
#|class Stfs(object):
#|    """The fields of an Xbox 360 package header (big-endian) that matter here."""
#|
#|    def __init__(self, head):
#|        self.magic = head[:4].decode("ascii").strip()
#|        self.content_id = bytes(head[0x32C:0x340]).hex().upper()
#|        self.content_type = _be32(head, 0x344)
#|        self.media_id = _be32(head, 0x354)
#|        self.version = _be32(head, 0x358)
#|        self.base_version = _be32(head, 0x35C)
#|        self.title_id = _be32(head, 0x360)
#|        self.data_files = _be32(head, 0x39D) if len(head) >= 0x3A1 else 0
#|        self.descriptor = _be32(head, 0x3A9) if len(head) >= 0x3AD else 0      # 0 STFS, 1 SVOD
#|        self.display_name = _utf16be(head, 0x411, 0x80) if len(head) >= 0x491 else ""
#|        self.title_name = _utf16be(head, 0x1691, 0x80) if len(head) >= 0x1711 else ""
#|
#|    @classmethod
#|    def from_fields(cls, fields):
#|        """1.2: from the inspection cache"""
#|        s = cls.__new__(cls)
#|        for f in ("magic", "content_id", "display_name", "title_name"):
#|            setattr(s, f, str(fields[f]))
#|        for f in ("content_type", "media_id", "version", "base_version", "title_id", "data_files", "descriptor"):
#|            setattr(s, f, int(fields[f]))
#|        return s
#|
#|    @property
#|    def tid(self):
#|        return "%08X" % self.title_id
#|
#|    @property
#|    def svod(self):
#|        return self.descriptor == 1
#|
#|
#|def parse_stfs(head):
#|    if not head or len(head) < STFS_MIN or bytes(head[:4]) not in MAGICS:
#|        return None
#|    s = Stfs(head)
#|    if s.title_id in (0, 0xFFFFFFFF):
#|        return None
#|    return s
#|
#|
#|def ct_text(ct):
#|    return "%08X (%s)" % (ct, CT_NAMES.get(ct, "unknown type"))
#|
#|
#|# --------------------------------------------------------------------------- names
#|def is_junk(path):
#|    parts = path.replace("\\", "/").split("/")
#|    if any(p.lower() == "__macosx" for p in parts):
#|        return True
#|    last = parts[-1].lower()
#|    return last in JUNK_NAMES or last.endswith(JUNK_EXT)
#|
#|
#|def data_part_of(path):
#|    """'.../X.data/Data0003' -> 'X'; else None"""
#|    parts = [p for p in path.replace("\\", "/").split("/") if p]
#|    if len(parts) >= 2 and DATA_PART.match(parts[-1]) and parts[-2].lower().endswith(".data") and len(parts[-2]) > 5:
#|        return parts[-2][:-5]
#|    return None
#|
#|
#|def fatx_ok(name):
#|    return 0 < len(name) <= 42 and name not in (".", "..") and not name.endswith((" ", ".")) and all(c in FATX_OK for c in name)
#|
#|
#|def slugify(text, limit=40):
#|    t = text.lower()
#|    t = t.replace("\u00e9", "e").replace("\u00e8", "e").replace("\u00e0", "a").replace("\u00f6", "o").replace("\u00fc", "u")
#|    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
#|    return (t[:limit].rstrip("-")) or "addon"
#|
#|
#|def name_from_file(fname):
#|    stem = os.path.splitext(os.path.basename(fname))[0]
#|    stem = HEX8.sub("", stem, count=1) if HEX8.match(stem) else stem
#|    stem = re.sub(r"[_]+", " ", stem)
#|    stem = re.sub(r"\s+", " ", stem).strip(" -.")
#|    return stem or os.path.basename(fname)
#|
#|
#|def tid_from_path(relpath):
#|    """the first 8-hex token of a path: folders first, then the file name"""
#|    parts = relpath.replace("\\", "/").split("/")
#|    for p in parts[:-1] + [os.path.splitext(parts[-1])[0]]:
#|        m = HEX8.search(p)
#|        if m and m.group(1).upper() not in ("00000000", "FFFFFFFF") and not re.fullmatch(r"0{16}", p):
#|            return m.group(1).upper()
#|    return None
#|
#|
#|# --------------------------------------------------------------------------- base catalog
#|_TU_SUFFIX = re.compile(r"\s*(?:\u00b7|-|\u2013|:)?\s*(?:Title Update|TU)\s*#?\s*\d+\s*$", re.I)
#|
#|
#|def load_base_catalog(path):
#|    try:
#|        with open(path, encoding="utf-8-sig") as f:
#|            cat = json.load(f)
#|    except (OSError, ValueError) as e:
#|        raise BuildError("can't read the base catalog %s: %s" % (path, e))
#|    schema = str(cat.get("schema") or cat.get("format") or "")
#|    if not schema.startswith("artemis.catalog/"):
#|        raise BuildError("%s isn't an artemis.catalog/1 catalog (schema %r)" % (path, schema))
#|    names, rank = {}, {}
#|
#|    def put(tid, name, r):
#|        if not isinstance(tid, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", tid.strip()):
#|            return
#|        tid = tid.strip().upper()
#|        if tid in ("00000000", "FFFFFFFF"):
#|            return
#|        if tid not in names:
#|            names[tid], rank[tid] = None, 99
#|        if name and r < rank[tid]:
#|            names[tid], rank[tid] = name.strip(), r
#|
#|    for it in cat.get("items") or []:
#|        if not isinstance(it, dict):
#|            continue
#|        kind = it.get("kind")
#|        title = it.get("title") if isinstance(it.get("title"), str) else ""
#|        gt = it.get("game_title") if isinstance(it.get("game_title"), str) else ""
#|        tid = it.get("title_id")
#|        if gt:
#|            put(tid, gt, 0)
#|        elif kind == "game":
#|            put(tid, title, 1)
#|        elif kind == "title_update" and _TU_SUFFIX.search(title or ""):
#|            put(tid, _TU_SUFFIX.sub("", title), 2)
#|        else:
#|            put(tid, None, 99)
#|        put(it.get("needs_title_id"), None, 99)
#|        for rq in it.get("requires") or []:
#|            if isinstance(rq, dict):
#|                put(rq.get("title_id"), None, 99)
#|    if not names:
#|        raise BuildError("the base catalog %s has no title IDs" % path)
#|    return names
#|
#|
#|# --------------------------------------------------------------------------- HTTP
#|# 1.2: one kept-alive connection per host and thread (a new one only when the server closed the old one), so a
#|# remote archive costs a few requests on one connection instead of a new TLS handshake for every block.
#|class _Pool(threading.local):
#|    def __init__(self):
#|        self.conns = {}
#|
#|
#|_POOL = _Pool()
#|NET = {"requests": 0, "connections": 0}
#|_NET_LOCK = threading.Lock()
#|_NET_ERRORS = (http.client.HTTPException, OSError)       # OSError covers resets, timeouts and TLS errors
#|
#|
#|def _count(key, n=1):
#|    with _NET_LOCK:
#|        NET[key] += n
#|
#|
#|def _proxied(url):
#|    """a proxy is set for this link (HTTPS_PROXY ...): such links go through urllib, which knows proxies"""
#|    try:
#|        s = urllib.parse.urlsplit(url)
#|        return bool(urllib.request.getproxies().get(s.scheme.lower())) and not urllib.request.proxy_bypass(s.hostname or "")
#|    except Exception:
#|        return False
#|
#|
#|def _conn_key(url):
#|    s = urllib.parse.urlsplit(url)
#|    scheme = s.scheme.lower()
#|    if scheme not in ("http", "https") or not s.hostname:
#|        raise BuildError("%s: not an http(s) link" % url)
#|    return scheme, s.hostname, s.port or (443 if scheme == "https" else 80)
#|
#|
#|def _conn(key, timeout):
#|    c = _POOL.conns.get(key)
#|    if c is None:
#|        scheme, host, port = key
#|        if scheme == "https":
#|            c = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
#|        else:
#|            c = http.client.HTTPConnection(host, port, timeout=timeout)
#|        _POOL.conns[key] = c
#|        _count("connections")
#|    return c
#|
#|
#|def _drop(key):
#|    c = _POOL.conns.pop(key, None)
#|    if c is not None:
#|        try:
#|            c.close()
#|        except Exception:
#|            pass
#|
#|
#|class _Reply(object):
#|    """an answer on a kept-alive connection: read its body (or discard it) before the next request"""
#|
#|    def __init__(self, key, resp, url):
#|        self.key, self.resp, self.url, self.status = key, resp, url, resp.status
#|
#|    def header(self, name):
#|        return self.resp.getheader(name) or ""
#|
#|    def body(self, limit=None):
#|        try:
#|            if limit is None:
#|                return self.resp.read()
#|            data = self.resp.read(limit)
#|            if not self.resp.isclosed():
#|                _drop(self.key)                  # body left unread: that connection can't carry another request
#|            return data
#|        except _NET_ERRORS as e:
#|            _drop(self.key)
#|            raise BuildError("%s: %s" % (self.url, e))
#|
#|    def close(self):
#|        _drop(self.key)                          # a body we won't read: the connection goes with it
#|
#|    def discard(self):
#|        n = self.resp.getheader("Content-Length") or ""
#|        if n.isdigit() and int(n) <= (64 << 10):
#|            try:
#|                self.resp.read()                 # a small error page: read it, the connection stays usable
#|                return
#|            except _NET_ERRORS:
#|                pass
#|        _drop(self.key)
#|
#|
#|class _UrllibReply(object):
#|    """the same answer through urllib (links behind a proxy): no connection reuse"""
#|
#|    def __init__(self, url, rng, timeout):
#|        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
#|        if rng:
#|            req.add_header("Range", "bytes=%d-%d" % rng)
#|        self.r, self.url = None, url
#|        try:
#|            self.r = urllib.request.urlopen(req, timeout=timeout)
#|            self.status, self.url = self.r.status, self.r.geturl()
#|        except urllib.error.HTTPError as e:
#|            self.status = e.code
#|            e.close()
#|        except (urllib.error.URLError, OSError) as e:
#|            raise BuildError("%s: %s" % (url, getattr(e, "reason", e)))
#|        _count("requests")
#|        _count("connections")
#|
#|    def header(self, name):
#|        return (self.r.headers.get(name) if self.r else "") or ""
#|
#|    def body(self, limit=None):
#|        if self.r is None:
#|            return b""
#|        try:
#|            return self.r.read() if limit is None else self.r.read(limit)
#|        except OSError as e:
#|            raise BuildError("%s: %s" % (self.url, e))
#|        finally:
#|            self.r.close()
#|
#|    def discard(self):
#|        if self.r is not None:
#|            self.r.close()
#|
#|    close = discard
#|
#|
#|def http_open(url, rng=None, timeout=30):
#|    """GET (with a Range) on the thread's kept-alive connection to that host; redirects are followed; a connection
#|    the server closed in between is opened again and the request sent once more"""
#|    if _proxied(url):
#|        return _UrllibReply(url, rng, timeout)
#|    for _ in range(10):
#|        key = _conn_key(url)
#|        s = urllib.parse.urlsplit(url)
#|        path = (s.path or "/") + ("?" + s.query if s.query else "")
#|        hdr = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
#|        if rng:
#|            hdr["Range"] = "bytes=%d-%d" % rng
#|        while True:
#|            reused = key in _POOL.conns
#|            c = _conn(key, timeout)
#|            try:
#|                c.request("GET", path, headers=hdr)
#|                resp = c.getresponse()
#|                break
#|            except _NET_ERRORS as e:
#|                _drop(key)
#|                if not reused:                   # a new connection that fails (refused, timeout, TLS): a real failure
#|                    raise BuildError("%s: %s" % (url, e))
#|                # a kept-alive connection the server closed in between (RemoteDisconnected, reset): once more, new
#|        _count("requests")
#|        loc = resp.getheader("Location")
#|        if resp.status in (301, 302, 303, 307, 308) and loc:
#|            _Reply(key, resp, url).discard()
#|            url = urllib.parse.urljoin(url, loc)
#|            continue
#|        return _Reply(key, resp, url)
#|    raise BuildError("%s: too many redirects" % url)
#|
#|
#|class HttpRangeFile(io.RawIOBase):
#|    """A read-only, seekable view of an http(s) file through Range requests, so zipfile and the 7z reader read
#|    only the parts they need. 1.2: requests share a kept-alive connection (http_open), blocks are 256 KiB, the
#|    first block comes with the size probe, and a read that needs several missing blocks asks for all of them in
#|    one request (zipfile's central directory, neighbouring members)."""
#|
#|    BLOCK = 256 << 10
#|    SPAN = 8 << 20               # most bytes in one request
#|    KEEP = 96                    # blocks kept in memory (24 MiB)
#|
#|    def __init__(self, url, timeout=30):
#|        super().__init__()
#|        self.url = self.final = url
#|        self.timeout, self.pos, self.fetched, self.requests = timeout, 0, 0, 0
#|        self.cache = collections.OrderedDict()
#|        self.whole = None
#|        self.size = self._probe()
#|
#|    def _get(self, url, rng):
#|        self.requests += 1
#|        return http_open(url, rng, self.timeout)
#|
#|    def _probe(self):
#|        r = self._get(self.url, (0, self.BLOCK - 1))
#|        self.final = r.url                       # after redirects (a storage node): the next requests go there
#|        if r.status == 206:
#|            m = re.match(r"bytes\s+(\d+)-(\d+)/(\d+)", r.header("Content-Range"))
#|            if not m or int(m.group(1)) != 0:
#|                r.discard()
#|                raise BuildError("%s: a Range answer without a usable Content-Range" % self.url)
#|            total = int(m.group(3))
#|            data = r.body()
#|            self.fetched += len(data)
#|            if len(data) == min(self.BLOCK, total):
#|                self._put(0, data)
#|            return total
#|        if r.status == 200:
#|            n = int(r.header("Content-Length") or 0)
#|            if n and n <= (64 << 20):            # no Range support: a small file is read whole
#|                self.whole = r.body()
#|                self.fetched += len(self.whole)
#|                return len(self.whole)
#|            r.close()                            # don't download a big file whole
#|            raise BuildError("%s: the server doesn't answer Range requests (the console needs them too)" % self.url)
#|        r.discard()
#|        raise BuildError("%s: HTTP %d" % (self.url, r.status))
#|
#|    def _put(self, i, data):
#|        self.cache[i] = data
#|        self.cache.move_to_end(i)
#|        while len(self.cache) > self.KEEP:
#|            self.cache.popitem(last=False)
#|
#|    def _blen(self, i):
#|        return max(0, min(self.BLOCK, self.size - i * self.BLOCK))
#|
#|    def _fetch(self, i, j):
#|        """blocks i..j in one request"""
#|        start, end = i * self.BLOCK, min(self.size, (j + 1) * self.BLOCK) - 1
#|        url = self.final
#|        for attempt in (0, 1):
#|            r = self._get(url, (start, end))
#|            if r.status == 206:
#|                data = r.body()
#|                break
#|            if r.status == 200:                  # Range ignored this time: take the bytes, drop the rest
#|                data = r.body(end + 1)[start:end + 1]
#|                break
#|            r.discard()
#|            if attempt == 0 and url != self.url:
#|                url = self.url                   # the redirect target stopped answering: start from the link again
#|                continue
#|            raise BuildError("%s: HTTP %d" % (self.url, r.status))
#|        self.final = r.url
#|        self.fetched += len(data)
#|        for k in range(i, j + 1):
#|            o = (k - i) * self.BLOCK
#|            piece = data[o:o + self.BLOCK]
#|            if piece and len(piece) == self._blen(k):    # a short answer: only whole blocks are kept
#|                self._put(k, piece)
#|
#|    def _block(self, i):
#|        if self.whole is not None:
#|            return self.whole[i * self.BLOCK:(i + 1) * self.BLOCK]
#|        if i not in self.cache:
#|            self._fetch(i, i)
#|            if i not in self.cache:
#|                raise BuildError("%s: the server sent less than asked for" % self.url)
#|        self.cache.move_to_end(i)
#|        return self.cache[i]
#|
#|    def readable(self):
#|        return True
#|
#|    def seekable(self):
#|        return True
#|
#|    def tell(self):
#|        return self.pos
#|
#|    def seek(self, off, whence=0):
#|        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
#|        return self.pos
#|
#|    def readinto(self, b):
#|        want = min(len(b), max(0, self.size - self.pos))
#|        if want and self.whole is None:          # missing neighbouring blocks: one request for the run
#|            first, last = self.pos // self.BLOCK, (self.pos + want - 1) // self.BLOCK
#|            k, per = first, max(1, self.SPAN // self.BLOCK)
#|            while k <= last:
#|                if k in self.cache:
#|                    k += 1
#|                    continue
#|                j = k
#|                while j < last and (j + 1) not in self.cache and j + 1 - k < per:
#|                    j += 1
#|                self._fetch(k, j)
#|                k = j + 1
#|        got = 0
#|        while got < want:
#|            i, o = divmod(self.pos, self.BLOCK)
#|            blk = self._block(i)
#|            n = min(want - got, len(blk) - o)
#|            if n <= 0:
#|                break
#|            b[got:got + n] = blk[o:o + n]
#|            got += n
#|            self.pos += n
#|        return got
#|
#|
#|def http_sha256(url, timeout=60):
#|    h, n = hashlib.sha256(), 0
#|    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
#|    try:
#|        with urllib.request.urlopen(req, timeout=timeout) as r:
#|            while True:
#|                b = r.read(1 << 20)
#|                if not b:
#|                    break
#|                h.update(b)
#|                n += len(b)
#|    except (urllib.error.URLError, OSError) as e:
#|        raise BuildError("%s: %s" % (url, getattr(e, "reason", e)))
#|    return h.hexdigest(), n
#|
#|
#|def read_text_source(src):
#|    if re.match(r"https?://", src, re.I):
#|        req = urllib.request.Request(src, headers={"User-Agent": USER_AGENT})
#|        try:
#|            with urllib.request.urlopen(req, timeout=30) as r:
#|                return r.read().decode("utf-8-sig")
#|        except (urllib.error.URLError, OSError) as e:
#|            raise BuildError("can't fetch the index %s: %s" % (src, getattr(e, "reason", e)))
#|    with open(src, encoding="utf-8-sig") as f:
#|        return f.read()
#|
#|
#|# --------------------------------------------------------------------------- 7z (headers + the first bytes of each file)
#|class SevenZipPeek(object):
#|    """Enough of 7-Zip's format (7zFormat.txt) to list an archive and read the
#|    first bytes of its files: Copy, LZMA, LZMA2, Deflate, BZip2 with BCJ / PPC /
#|    Delta - the same coders the console unpacks. Works on any seekable file."""
#|
#|    def __init__(self, f):
#|        self.f = f
#|        f.seek(0)
#|        sh = f.read(32)
#|        if len(sh) < 32 or sh[:6] != SIG_7Z:
#|            raise BuildError("not a 7z archive")
#|        if zlib.crc32(sh[12:32]) != struct.unpack_from("<I", sh, 8)[0]:
#|            raise BuildError("the 7z start header is damaged")
#|        off, size, crc = struct.unpack_from("<QQI", sh, 12)
#|        self.entries, self.folders, self.method, self.st = [], [], "", None
#|        if size == 0:
#|            return
#|        f.seek(32 + off)
#|        hdr = f.read(size)
#|        if len(hdr) != size or zlib.crc32(hdr) != crc:
#|            raise BuildError("the 7z file list is missing or damaged (was it fully uploaded?)")
#|        for _ in range(4):
#|            if hdr[:1] != b"\x17":
#|                break
#|            pos = [1]
#|            st = self._streams(hdr, pos)
#|            hdr = b"".join(self._folder_data(st, 0))
#|        self._header(hdr)
#|
#|    @staticmethod
#|    def _num(b, pos):
#|        first = b[pos[0]]
#|        pos[0] += 1
#|        mask, v = 0x80, 0
#|        for i in range(8):
#|            if not first & mask:
#|                return v | ((first & (mask - 1)) << (8 * i))
#|            v |= b[pos[0]] << (8 * i)
#|            pos[0] += 1
#|            mask >>= 1
#|        return v
#|
#|    @staticmethod
#|    def _bits(b, pos, n):
#|        out, byte, mask = [], 0, 0
#|        for _ in range(n):
#|            if not mask:
#|                byte, mask = b[pos[0]], 0x80
#|                pos[0] += 1
#|            out.append(bool(byte & mask))
#|            mask >>= 1
#|        return out
#|
#|    def _defined(self, b, pos, n):
#|        allv = b[pos[0]]
#|        pos[0] += 1
#|        return [True] * n if allv else self._bits(b, pos, n)
#|
#|    def _digests(self, b, pos, n):
#|        out = []
#|        for x in self._defined(b, pos, n):
#|            if x:
#|                out.append(struct.unpack_from("<I", b, pos[0])[0])
#|                pos[0] += 4
#|            else:
#|                out.append(None)
#|        return out
#|
#|    def _streams(self, b, pos):
#|        st = {"pack_pos": 0, "pack_sizes": [], "folders": [], "subs": None}
#|        while True:
#|            t = self._num(b, pos)
#|            if t == 0:
#|                break
#|            if t == 0x06:
#|                st["pack_pos"] = self._num(b, pos)
#|                n = self._num(b, pos)
#|                while True:
#|                    k = self._num(b, pos)
#|                    if k == 0:
#|                        break
#|                    if k == 0x09:
#|                        st["pack_sizes"] = [self._num(b, pos) for _ in range(n)]
#|                    elif k == 0x0A:
#|                        self._digests(b, pos, n)
#|                    else:
#|                        pos[0] += self._num(b, pos)
#|            elif t == 0x07:
#|                if self._num(b, pos) != 0x0B:
#|                    raise BuildError("the 7z file list is damaged")
#|                nf = self._num(b, pos)
#|                if b[pos[0]] != 0:
#|                    raise BuildError("the 7z file list is damaged")
#|                pos[0] += 1
#|                for _ in range(nf):
#|                    st["folders"].append(self._folder(b, pos))
#|                if self._num(b, pos) != 0x0C:
#|                    raise BuildError("the 7z file list is damaged")
#|                for fo in st["folders"]:
#|                    fo["sizes"] = [self._num(b, pos) for _ in range(fo["nout"])]
#|                while True:
#|                    k = self._num(b, pos)
#|                    if k == 0:
#|                        break
#|                    if k == 0x0A:
#|                        for fo, c in zip(st["folders"], self._digests(b, pos, nf)):
#|                            fo["crc"] = c
#|                    else:
#|                        pos[0] += self._num(b, pos)
#|            elif t == 0x08:
#|                st["subs"] = self._substreams(b, pos, st["folders"])
#|            else:
#|                raise BuildError("the 7z file list is damaged")
#|        if st["subs"] is None:
#|            st["subs"] = [[(fo["sizes"][fo["main"]], fo.get("crc"))] for fo in st["folders"]]
#|        return st
#|
#|    def _folder(self, b, pos):
#|        coders = []
#|        for _ in range(self._num(b, pos)):
#|            flag = b[pos[0]]
#|            pos[0] += 1
#|            idn = flag & 0x0F
#|            cid = int.from_bytes(b[pos[0]:pos[0] + idn], "big")
#|            pos[0] += idn
#|            nin = nout = 1
#|            if flag & 0x10:
#|                nin, nout = self._num(b, pos), self._num(b, pos)
#|            props = b""
#|            if flag & 0x20:
#|                n = self._num(b, pos)
#|                props = bytes(b[pos[0]:pos[0] + n])
#|                pos[0] += n
#|            coders.append({"id": cid, "nin": nin, "nout": nout, "props": props})
#|        nin = sum(c["nin"] for c in coders)
#|        nout = sum(c["nout"] for c in coders)
#|        binds = [(self._num(b, pos), self._num(b, pos)) for _ in range(nout - 1)]
#|        npacked = nin - len(binds)
#|        if npacked > 1:
#|            packed = [self._num(b, pos) for _ in range(npacked)]
#|        else:
#|            packed = [i for i in range(nin) if i not in [x[0] for x in binds]]
#|        main = [i for i in range(nout) if i not in [x[1] for x in binds]][0]
#|        return {"coders": coders, "binds": binds, "packed": packed, "main": main, "nin": nin, "nout": nout, "crc": None}
#|
#|    def _substreams(self, b, pos, folders):
#|        counts = [1] * len(folders)
#|        t = self._num(b, pos)
#|        if t == 0x0D:
#|            counts = [self._num(b, pos) for _ in folders]
#|            t = self._num(b, pos)
#|        sizes = []
#|        for fo, n in zip(folders, counts):
#|            if not n:
#|                sizes.append([])
#|                continue
#|            total, got = fo["sizes"][fo["main"]], []
#|            if t == 0x09:
#|                got = [self._num(b, pos) for _ in range(n - 1)]
#|            got.append(total - sum(got))
#|            sizes.append(got)
#|        if t == 0x09:
#|            t = self._num(b, pos)
#|        need = sum(n for fo, n in zip(folders, counts) if not (n == 1 and fo.get("crc") is not None))
#|        crcs = []
#|        while t != 0:
#|            if t == 0x0A:
#|                crcs = self._digests(b, pos, need)
#|            else:
#|                pos[0] += self._num(b, pos)
#|            t = self._num(b, pos)
#|        out, k = [], 0
#|        for fo, n, sz in zip(folders, counts, sizes):
#|            if n == 1 and fo.get("crc") is not None:
#|                out.append([(sz[0], fo["crc"])])
#|            else:
#|                out.append([(sz[i], crcs[k + i] if crcs else None) for i in range(n)])
#|                k += n
#|        return out
#|
#|    def _header(self, b):
#|        if b[:1] != b"\x01":
#|            raise BuildError("the 7z file list is damaged")
#|        pos = [1]
#|        st = {"pack_pos": 0, "pack_sizes": [], "folders": [], "subs": []}
#|        names, empty, efile, nfiles = [], [], [], 0
#|        while True:
#|            t = self._num(b, pos)
#|            if t == 0:
#|                break
#|            if t == 0x02:
#|                while self._num(b, pos):
#|                    pos[0] += self._num(b, pos)
#|            elif t == 0x03:
#|                self._streams(b, pos)
#|            elif t == 0x04:
#|                st = self._streams(b, pos)
#|            elif t == 0x05:
#|                nfiles = self._num(b, pos)
#|                empty = [False] * nfiles
#|                while True:
#|                    k = self._num(b, pos)
#|                    if k == 0:
#|                        break
#|                    size = self._num(b, pos)
#|                    end = pos[0] + size
#|                    if k == 0x0E:
#|                        empty = self._bits(b, pos, nfiles)
#|                    elif k == 0x0F:
#|                        efile = self._bits(b, pos, sum(empty))
#|                    elif k == 0x11:
#|                        names = bytes(b[pos[0] + 1:end]).decode("utf-16-le").split("\x00")[:nfiles]
#|                    pos[0] = end
#|            else:
#|                raise BuildError("the 7z file list is damaged")
#|        self.st, self.folders = st, st["folders"]
#|        subs = [(fi, x) for fi, lst in enumerate(st["subs"]) for x in lst]
#|        k = e = 0
#|        for i in range(nfiles):
#|            name = (names[i] if i < len(names) else "_").replace("\\", "/").strip("/") or "_"
#|            if empty[i]:
#|                is_dir = not (efile[e] if e < len(efile) else False)
#|                e += 1
#|                self.entries.append({"name": name, "size": 0, "dir": is_dir, "folder": None})
#|                continue
#|            fi, (size, _crc) = subs[k]
#|            k += 1
#|            self.entries.append({"name": name, "size": size, "dir": False, "folder": fi})
#|        if self.folders:
#|            self.method = " ".join(self._coder_name(c["id"]) for c in self.folders[0]["coders"])
#|
#|    @staticmethod
#|    def _coder_name(cid):
#|        return {0x00: "Copy", 0x21: "LZMA2", 0x030101: "LZMA", 0x03030103: "BCJ", 0x04: "BCJ", 0x03030205: "PPC",
#|                0x05: "PPC", 0x03: "Delta", 0x040108: "Deflate", 0x040109: "Deflate64", 0x040202: "BZip2",
#|                0x0303011B: "BCJ2", 0x06F10701: "AES", 0x030401: "PPMd"}.get(cid, "%X" % cid)
#|
#|    def _decoder(self, fo):
#|        cs = fo["coders"]
#|        if any(c["nin"] != 1 or c["nout"] != 1 for c in cs):
#|            raise BuildError("this 7z uses %s, which the console can't unpack; re-pack it with LZMA2" % self.method)
#|        order, cur = [], fo["packed"][0]
#|        for _ in cs:
#|            order.append(cur)
#|            nxt = [bi for bi, bo in fo["binds"] if bo == cur]
#|            if not nxt:
#|                break
#|            cur = nxt[0]
#|        chain = [cs[i] for i in order]
#|        ids = [c["id"] for c in chain]
#|        if all(i in (0x21, 0x030101, 0x03030103, 0x04, 0x03030205, 0x05, 0x03, 0x00) for i in ids):
#|            filters = []
#|            for c in reversed(chain):
#|                i, p = c["id"], c["props"]
#|                if i == 0x21:
#|                    filters.append({"id": lzma.FILTER_LZMA2, "dict_size": min((2 | (p[0] & 1)) << (p[0] // 2 + 11), 1 << 30)})
#|                elif i == 0x030101:
#|                    d = p[0]
#|                    filters.append({"id": lzma.FILTER_LZMA1, "lc": d % 9, "lp": (d // 9) % 5, "pb": d // 45,
#|                                    "dict_size": struct.unpack_from("<I", p, 1)[0]})
#|                elif i in (0x03030103, 0x04):
#|                    filters.append({"id": lzma.FILTER_X86})
#|                elif i in (0x03030205, 0x05):
#|                    filters.append({"id": lzma.FILTER_POWERPC})
#|                elif i == 0x03:
#|                    filters.append({"id": lzma.FILTER_DELTA, "dist": p[0] + 1})
#|            if not filters:
#|                return lambda data, final: data
#|            if filters[-1]["id"] not in (lzma.FILTER_LZMA1, lzma.FILTER_LZMA2):
#|                raise BuildError("unsupported 7z coder chain (%s)" % self.method)
#|            d = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
#|            return lambda data, final: d.decompress(data)
#|        if ids == [0x040108]:
#|            z = zlib.decompressobj(-15)
#|            return lambda data, final: z.decompress(data) + (z.flush() if final else b"")
#|        if ids == [0x040202]:
#|            bzd = bz2.BZ2Decompressor()
#|            return lambda data, final: bzd.decompress(data) if data else b""
#|        raise BuildError("this 7z uses %s, which the console can't unpack; re-pack it with LZMA2" % self.method)
#|
#|    def _folder_data(self, st, fi):
#|        fo = st["folders"][fi]
#|        pack_index = sum(f2["nin"] - len(f2["binds"]) for f2 in st["folders"][:fi])
#|        off = 32 + st["pack_pos"] + sum(st["pack_sizes"][:pack_index])
#|        left = st["pack_sizes"][pack_index]
#|        want = fo["sizes"][fo["main"]]
#|        dec = self._decoder(fo)
#|        out = 0
#|        while out < want:
#|            self.f.seek(off)
#|            chunk = self.f.read(min(left, 1 << 20)) if left else b""
#|            off += len(chunk)
#|            left -= len(chunk)
#|            data = dec(chunk, left == 0)
#|            if not chunk and not data:
#|                raise BuildError("the 7z data is cut short or damaged")
#|            if out + len(data) > want:
#|                data = data[:want - out]
#|            out += len(data)
#|            if data:
#|                yield data
#|
#|    def heads(self, wanted, nbytes, budget=None):
#|        """{entry name: its first nbytes} for the names in wanted; a solid block
#|        is decoded only as far as its last wanted file starts (budget: most
#|        unpacked bytes to decode in all, None = no limit)"""
#|        out, used = {}, 0
#|        for fi in range(len(self.folders)):
#|            members = [e for e in self.entries if e["folder"] == fi]
#|            want_here = [e for e in members if e["name"] in wanted]
#|            if not want_here:
#|                continue
#|            last = members.index(want_here[-1])
#|            gen = self._folder_data(self.st, fi)
#|            buf = b""
#|            for e in members[:last + 1]:
#|                take_head = e["name"] in wanted
#|                left, head = e["size"], b""
#|                while left:
#|                    if not buf:
#|                        if budget is not None and used >= budget:
#|                            return out
#|                        buf = next(gen, b"")
#|                        used += len(buf)
#|                        if not buf:
#|                            raise BuildError("the 7z data is cut short or damaged")
#|                    piece = buf[:left]
#|                    buf = buf[len(piece):]
#|                    left -= len(piece)
#|                    if take_head and len(head) < nbytes:
#|                        head += piece[:nbytes - len(head)]
#|                    if take_head and len(head) >= nbytes and e is want_here[-1]:
#|                        left = 0          # nothing after this one is needed
#|                if take_head:
#|                    out[e["name"]] = head
#|            gen.close()
#|        return out
#|
#|
#|# --------------------------------------------------------------------------- 7-Zip on the PC (for .rar)
#|def seven_zip_exe():
#|    for n in ("7z", "7za", "7zz", r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
#|        p = shutil.which(n) or (n if os.path.isfile(n) else None)
#|        if p:
#|            return p
#|    return None
#|
#|
#|def rar_listing(path, exe):
#|    """[(name, size)] of the files in an archive, via 7-Zip"""
#|    try:
#|        out = subprocess.run([exe, "l", "-slt", "-ba", path], capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
#|    except (OSError, subprocess.SubprocessError):
#|        return None
#|    files, cur = [], {}
#|    for line in out.splitlines() + [""]:
#|        if not line.strip():
#|            if cur.get("Path") and cur.get("Folder", "-") != "+" and "D" not in cur.get("Attributes", ""):
#|                files.append((cur["Path"].replace("\\", "/"), int(cur.get("Size") or 0)))
#|            cur = {}
#|        elif " = " in line:
#|            k, v = line.split(" = ", 1)
#|            cur[k.strip()] = v.strip()
#|    return files
#|
#|
#|def rar_head(path, exe, member, nbytes):
#|    try:
#|        p = subprocess.Popen([exe, "e", "-so", "-bd", path, member], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
#|        data = p.stdout.read(nbytes)
#|        p.kill()
#|        p.wait()
#|        return data
#|    except (OSError, subprocess.SubprocessError):
#|        return None
#|
#|
#|# --------------------------------------------------------------------------- inspecting one archive / file
#|class Package(object):
#|    def __init__(self, path, size, stfs, assumed=False):
#|        self.path, self.size, self.stfs = path, size, stfs
#|        self.assumed = assumed        # 1.2: header not read (--max-inspect-members): stfs is a sibling's
#|
#|    @property
#|    def file(self):
#|        return self.path.replace("\\", "/").split("/")[-1]
#|
#|
#|class Inspection(object):
#|    def __init__(self, kind):
#|        self.kind = kind              # raw / zip / 7z / rar
#|        self.packages = []            # Package with a header
#|        self.parts = {}               # SVOD data parts: package file name -> count
#|        self.extras = 0
#|        self.unknown = []             # files that are neither packages nor readme litter
#|        self.inspected = True         # False: the headers couldn't be read (name-based item)
#|        self.reason = ""
#|        self.members = 0              # 1.2: files that could be packages (not readme litter, not SVOD data parts)
#|        self.probed = 0               # 1.2: headers read
#|        self.assumed = 0              # 1.2: packages listed with a sibling's header
#|
#|
#|def sniff(head):
#|    if head[:4] in MAGICS:
#|        return "raw"
#|    if head[:4] in SIG_ZIP:
#|        return "zip"
#|    if head[:6] == SIG_7Z:
#|        return "7z"
#|    if head[:6] == SIG_RAR:
#|        return "rar"
#|    return None
#|
#|
#|def _pkg_like(name):
#|    """named like a package: no extension (content IDs, TU_..., titles) or .pirs / .live / .con / .stfs"""
#|    base = name.replace("\\", "/").rsplit("/", 1)[-1]
#|    return "." not in base or base.lower().endswith((".pirs", ".live", ".con", ".stfs"))
#|
#|
#|def inspect_members(ins, members, read_head, cap=None):
#|    """members: [(name, size)]; read_head(names) -> {name: first bytes}. 1.2: with cap, an archive with more
#|    package-like files than cap has only cap of them read (plus every SVOD header and every file named some
#|    other way); when those are one game's packages, the rest are listed with the first non-SVOD one's header."""
#|    want = []
#|    for name, size in members:
#|        if is_junk(name):
#|            ins.extras += 1
#|            continue
#|        base = data_part_of(name)
#|        if base is not None:
#|            ins.parts[base] = ins.parts.get(base, 0) + 1
#|            continue
#|        want.append((name, size))
#|    ins.members = len(want)
#|
#|    def read(batch):
#|        heads = read_head([n for n, _ in batch]) if batch else {}
#|        for name, size in batch:
#|            h = heads.get(name)
#|            if h is None:
#|                ins.inspected = False
#|                ins.reason = ins.reason or "not every file's header could be read"
#|                continue
#|            s = parse_stfs(h)
#|            if s:
#|                ins.packages.append(Package(name, size, s))
#|            else:
#|                ins.unknown.append(name)
#|        ins.probed += len(batch)
#|
#|    first, rest = want, []
#|    if cap and len(want) > cap:
#|        svod_heads = set(ins.parts)
#|
#|        def must(n):
#|            return not _pkg_like(n) or n.replace("\\", "/").rsplit("/", 1)[-1] in svod_heads
#|        musts = [m for m in want if must(m[0])]
#|        maybes = [m for m in want if not must(m[0])]
#|        if len(maybes) > cap:
#|            first, rest = musts + maybes[:cap], maybes[cap:]
#|    read(first)
#|    if not rest:
#|        return
#|    if not ins.inspected or ins.unknown or len({p.stfs.title_id for p in ins.packages}) > 1:
#|        return                                       # the archive is skipped or name-based anyway
#|    tpl = next((p for p in ins.packages if not p.stfs.svod), None)
#|    if tpl is None:
#|        read(rest)                                   # nothing safe to copy from: every header is read
#|        return
#|    for name, size in rest:
#|        ins.packages.append(Package(name, size, tpl.stfs, assumed=True))
#|    ins.assumed = len(rest)
#|
#|
#|def inspect_file(f, size, label, remote=False, exe=None, local_path=None, cap=None):
#|    """f: a seekable binary file. Returns an Inspection or raises BuildError. cap (1.2): see inspect_members -
#|    remote archives only, a local file is read whole."""
#|    cap = cap if remote else None
#|    f.seek(0)
#|    head = f.read(STFS_HEAD)
#|    kind = sniff(head)
#|    if kind is None:
#|        raise BuildError("not an Xbox package or an archive")
#|    ins = Inspection(kind)
#|    if kind == "raw":
#|        s = parse_stfs(head)
#|        if not s:
#|            raise BuildError("an STFS magic but not a usable package header")
#|        name = urllib.parse.unquote(label.replace("\\", "/").split("?")[0].rsplit("/", 1)[-1]) if remote else \
#|            os.path.basename(label.replace("\\", "/").split("?")[0])
#|        if not fatx_ok(name):          # 1.1: the store names a raw package by its content ID then (core install_raw)
#|            name = s.content_id
#|        ins.packages.append(Package(name, size, s))
#|        return ins
#|    if kind == "zip":
#|        try:
#|            zf = zipfile.ZipFile(f)
#|        except (zipfile.BadZipFile, OSError, ValueError) as e:
#|            raise BuildError("damaged zip (%s)" % e)
#|        infos = [i for i in zf.infolist() if not i.is_dir()]
#|        if any(i.flag_bits & 1 for i in infos):
#|            raise BuildError("the zip is password-protected (the console can't open it)")
#|
#|        def zread(names):
#|            out = {}
#|            names = set(names)
#|            for i in sorted(infos, key=lambda z: z.header_offset):    # 1.2: in file order - neighbours share blocks
#|                if i.filename in names:
#|                    try:
#|                        with zf.open(i) as m:
#|                            out[i.filename] = m.read(STFS_HEAD)
#|                    except (zipfile.BadZipFile, NotImplementedError, zlib.error, OSError, EOFError) as e:
#|                        raise BuildError("%s in the zip can't be read (%s)" % (i.filename, e))
#|            return out
#|        inspect_members(ins, [(i.filename, i.file_size) for i in infos], zread, cap)
#|        return ins
#|    if kind == "7z":
#|        try:
#|            sz = SevenZipPeek(f)
#|        except (BuildError, lzma.LZMAError, zlib.error, EOFError, IndexError, struct.error, UnicodeDecodeError) as e:
#|            ins.inspected = False
#|            ins.reason = "the 7z can't be read here (%s)" % e
#|            return ins
#|        files = [e for e in sz.entries if not e["dir"]]
#|
#|        def sread(names):
#|            try:
#|                return sz.heads(set(names), STFS_HEAD, REMOTE_7Z_BUDGET if remote else None)
#|            except (BuildError, lzma.LZMAError, zlib.error, EOFError, OSError) as e:
#|                raise BuildError("7z: %s" % e)
#|        inspect_members(ins, [(e["name"], e["size"]) for e in files], sread, cap)
#|        return ins
#|    # rar: 7-Zip on this PC, if there is one, for local files
#|    if exe and local_path:
#|        lst = rar_listing(local_path, exe)
#|        if lst is not None:
#|            inspect_members(ins, lst, lambda names: {n: rar_head(local_path, exe, n, STFS_HEAD) for n in names})
#|            return ins
#|    ins.inspected = False
#|    ins.reason = "a .rar needs 7-Zip on this PC to look inside" if not remote else "a remote .rar can't be looked inside"
#|    return ins
#|
#|
#|# --------------------------------------------------------------------------- 1.2: inspection cache
#|CACHE_NAME = "dlc_inspect_cache.json"
#|CACHE_SCHEMA = "artemis.dlc_inspect_cache/1"
#|CACHE_SAVE_EVERY = 25
#|STFS_FIELDS = ("magic", "content_id", "content_type", "media_id", "version", "base_version", "title_id",
#|               "data_files", "descriptor", "display_name", "title_name")
#|
#|
#|def ins_to_cache(ins, size):
#|    """an Inspection -> JSON (headers as their fields; a package that took a sibling's header points at it)"""
#|    pk, index_of = [], {}
#|    for p in ins.packages:
#|        if p.assumed:
#|            pk.append({"path": p.path, "size": p.size, "like": index_of[id(p.stfs)]})
#|        else:
#|            index_of.setdefault(id(p.stfs), len(pk))
#|            pk.append({"path": p.path, "size": p.size, "h": {f: getattr(p.stfs, f) for f in STFS_FIELDS}})
#|    return {"size": size, "kind": ins.kind, "inspected": ins.inspected, "reason": ins.reason, "extras": ins.extras,
#|            "parts": ins.parts, "unknown": ins.unknown, "packages": pk, "members": ins.members, "probed": ins.probed,
#|            "complete": not ins.assumed, "builder": VERSION, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
#|
#|
#|def ins_from_cache(e):
#|    """JSON -> (Inspection, size); ValueError when the entry doesn't fit"""
#|    try:
#|        ins = Inspection(str(e["kind"]))
#|        ins.inspected, ins.reason, ins.extras = bool(e["inspected"]), str(e.get("reason") or ""), int(e.get("extras") or 0)
#|        ins.parts = {str(k): int(v) for k, v in (e.get("parts") or {}).items()}
#|        ins.unknown = [str(u) for u in e.get("unknown") or []]
#|        ins.members, ins.probed = int(e.get("members") or 0), int(e.get("probed") or 0)
#|        for p in e.get("packages") or []:
#|            if "like" in p:
#|                tpl = ins.packages[int(p["like"])]
#|                ins.packages.append(Package(str(p["path"]), int(p["size"]), tpl.stfs, assumed=True))
#|                ins.assumed += 1
#|            else:
#|                ins.packages.append(Package(str(p["path"]), int(p["size"]), Stfs.from_fields(p["h"])))
#|        return ins, int(e["size"])
#|    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as x:
#|        raise ValueError("cache entry doesn't fit (%s)" % x)
#|
#|
#|def ensure_gitignore(folder, line):
#|    """line in <folder>/.gitignore (made if missing), keeping its BOM and line ends"""
#|    path = os.path.join(folder, ".gitignore")
#|    try:
#|        with open(path, "rb") as f:
#|            raw = f.read()
#|    except OSError:
#|        raw = b""
#|    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
#|    text = raw[len(bom):].decode("utf-8", "replace")
#|    if line in {ln.strip().lstrip("/") for ln in text.splitlines()}:
#|        return False
#|    nl = "\r\n" if "\r\n" in text else "\n"
#|    if text and not text.endswith("\n"):
#|        text += nl
#|    text += (nl if text else "") + "# build_dlc_catalog.py's inspection cache (made again when missing)" + nl + line + nl
#|    try:
#|        with open(path + ".part", "wb") as f:
#|            f.write(bom + text.encode("utf-8"))
#|        os.replace(path + ".part", path)
#|    except OSError as e:
#|        LOG.warn("couldn't add %s to %s (%s)" % (line, path, e))
#|        return False
#|    return True
#|
#|
#|class InspectCache(object):
#|    """dlc_inspect_cache.json: what a remote archive held, keyed by (archive_url, size_bytes, sha1), so the next
#|    run needs no request for it. Saved every CACHE_SAVE_EVERY new entries and at the end (Ctrl+C included)."""
#|
#|    def __init__(self, path, refresh=False):
#|        self.path, self.refresh = os.path.abspath(path), refresh
#|        self.entries, self.new, self.hits, self.misses, self.saved_once = {}, 0, 0, 0, False
#|        try:
#|            with open(self.path, encoding="utf-8-sig") as f:
#|                doc = json.load(f)
#|            if isinstance(doc, dict) and doc.get("schema") == CACHE_SCHEMA and isinstance(doc.get("entries"), dict):
#|                self.entries = doc["entries"]
#|            else:
#|                LOG.warn("%s isn't an inspection cache - it will be made again" % self.path)
#|        except FileNotFoundError:
#|            pass
#|        except (OSError, ValueError) as e:
#|            LOG.warn("%s can't be read (%s) - it will be made again" % (self.path, e))
#|
#|    @staticmethod
#|    def key(url, size, sha1):
#|        try:
#|            size = int(size) if size else ""
#|        except (TypeError, ValueError):
#|            size = ""
#|        return "%s|%s|%s" % (url, size, (sha1 or "").strip().lower() if isinstance(sha1, str) else "")
#|
#|    def get(self, key, need_complete=False):
#|        """-> (Inspection, size) or None"""
#|        if self.refresh:
#|            return None
#|        e = self.entries.get(key)
#|        if not isinstance(e, dict) or (need_complete and not e.get("complete")):
#|            return None
#|        try:
#|            got = ins_from_cache(e)
#|        except ValueError:
#|            return None
#|        self.hits += 1
#|        return got
#|
#|    def put(self, key, ins, size):
#|        self.entries[key] = ins_to_cache(ins, size)
#|        self.new += 1
#|        self.misses += 1
#|        if self.new >= CACHE_SAVE_EVERY:
#|            self.save()
#|
#|    def save(self):
#|        if not self.new:
#|            return
#|        doc = {"schema": CACHE_SCHEMA,
#|               "about": "What build_dlc_catalog.py found inside remote add-on archives, so build_dlc.bat doesn't ask "
#|                        "the servers again. Safe to delete; --refresh-cache looks at everything again.",
#|               "entries": self.entries}
#|        try:
#|            with open(self.path + ".part", "w", encoding="utf-8", newline="\n") as f:
#|                json.dump(doc, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
#|            os.replace(self.path + ".part", self.path)
#|        except OSError as e:
#|            LOG.warn("the inspection cache %s couldn't be saved (%s)" % (self.path, e))
#|            return
#|        self.new = 0
#|        if not self.saved_once:
#|            self.saved_once = True
#|            ensure_gitignore(os.path.dirname(self.path), os.path.basename(self.path))
#|
#|
#|def remote_inspect(url, cap, timeout=30):
#|    """one remote archive over Range requests -> (Inspection, size, bytes fetched, requests); BuildError if it can't"""
#|    hf = HttpRangeFile(url, timeout)
#|    ins = inspect_file(io.BufferedReader(hf, buffer_size=STFS_HEAD), hf.size, url, remote=True, cap=cap)
#|    return ins, hf.size, hf.fetched, hf.requests
#|
#|
#|# --------------------------------------------------------------------------- items
#|def _elapsed(sec):
#|    sec = int(sec)
#|    return "%dm%02ds" % (sec // 60, sec % 60) if sec >= 60 else "%ds" % sec
#|
#|
#|class Builder(object):
#|    def __init__(self, args, names, cache=None):
#|        self.a, self.names, self.cache = args, names, cache
#|        self.remap = dict(SYSTEM_TID_REMAP)
#|        for r in getattr(args, "remap", None) or []:
#|            m = re.fullmatch(r"\s*([0-9A-Fa-f]{8})\s*[=:>-]+\s*([0-9A-Fa-f]{8})\s*", r)
#|            if not m:
#|                raise BuildError("--remap %s: give OLD=NEW, two 8-hex title IDs (e.g. 0001F821=FFFE07DF)" % r)
#|            self.remap[m.group(1).upper()] = m.group(2).upper()
#|        self.remapped = []
#|        self.allowed = {CT_DLC}
#|        if args.include_tu:
#|            self.allowed.add(CT_TU)
#|        for t in args.allow_type or []:
#|            v = int(t, 16)
#|            if v not in ADDON_KINDS:
#|                raise BuildError("--allow-type %s: only %s" % (t, ", ".join("%08X" % k for k in sorted(ADDON_KINDS))))
#|            self.allowed.add(v)
#|        self.titles = {}            # tid -> [item]
#|        self.ids = set()
#|        self.unmatched = {}
#|        self.skipped = 0
#|        self.exe = seven_zip_exe()
#|
#|    # one archive / raw file -> one item (or a warning)
#|    def add(self, label, url, size, sha, ins, over):
#|        """over: fields from an index entry or a <file>.json sidecar"""
#|        over = over or {}
#|        pkgs = ins.packages
#|        if ins.unknown:
#|            LOG.warn("%s: skipped - %s isn't an Xbox package (the console would refuse the archive)" % (label, ins.unknown[0]))
#|            self.skipped += 1
#|            return
#|        for p in pkgs:
#|            if p.stfs.magic == "CON" and not self.a.allow_con:
#|                LOG.warn("%s: skipped - %s is a CON package (console-signed); --allow-con lists those" % (label, p.file))
#|                self.skipped += 1
#|                return
#|        if ins.inspected and not pkgs:
#|            LOG.warn("%s: skipped - no Xbox package inside" % label)
#|            self.skipped += 1
#|            return
#|        if ins.inspected:
#|            probed = [p for p in pkgs if not p.assumed] or pkgs      # 1.2: the headers really read
#|            tids = sorted(set(p.stfs.tid for p in pkgs))
#|            if len(tids) > 1:
#|                LOG.warn("%s: skipped - packages for %d games (%s); keep one game's add-ons per archive" % (label, len(tids), ", ".join(tids)))
#|                self.skipped += 1
#|                return
#|            bad = [p for p in pkgs if p.stfs.content_type not in self.allowed]
#|            if bad:
#|                p = bad[0]
#|                hint = " (--include-tu lists title updates)" if p.stfs.content_type == CT_TU else ""
#|                LOG.warn("%s: skipped - %s is %s, not an add-on%s" % (label, p.file, ct_text(p.stfs.content_type), hint))
#|                self.skipped += 1
#|                return
#|            for p in pkgs:
#|                if p.stfs.svod and not fatx_ok(p.file + ".data"):
#|                    LOG.warn("%s: skipped - %s.data, the SVOD data folder, is longer than the console's drive allows (42 characters)" % (label, p.file))
#|                    self.skipped += 1
#|                    return
#|                if p.stfs.svod:
#|                    have = ins.parts.get(p.file, 0)
#|                    if ins.kind == "raw" or have != p.stfs.data_files:
#|                        LOG.warn("%s: skipped - %s is an SVOD package that needs %d data part(s) in %s.data\\, the archive has %d" % (
#|                            label, p.file, p.stfs.data_files, p.file, have))
#|                        self.skipped += 1
#|                        return
#|                if not fatx_ok(p.file):
#|                    LOG.warn("%s: skipped - the file name %r doesn't fit the console's drive (42 characters, plain letters)" % (label, p.file))
#|                    self.skipped += 1
#|                    return
#|            tid = tids[0]
#|            if over.get("title_id") and str(over["title_id"]).upper() != tid:
#|                LOG.warn("%s: the index says title ID %s, the package header says %s - the header wins" % (label, over["title_id"].upper(), tid))
#|            cts = [p.stfs.content_type for p in pkgs]
#|            ct = CT_DLC if CT_DLC in cts else cts[0]
#|            first = sorted(probed, key=lambda p: (p.stfs.content_type != ct, -p.size, p.path.lower()))[0]   # the biggest is the main pack
#|            pname = first.stfs.display_name
#|            files = sorted(set(p.file for p in pkgs if p.stfs.content_type == ct), key=str.lower)   # where "installed" looks
#|            magic = sorted(set(p.stfs.magic for p in probed))
#|            title_hint = first.stfs.title_name
#|        else:
#|            tid = (over.get("title_id") or tid_from_path(label) or "").upper()
#|            if not re.fullmatch(r"[0-9A-F]{8}", tid):
#|                LOG.warn("%s: skipped - %s, and no title ID in the index or the path" % (label, ins.reason or "not inspected"))
#|                self.skipped += 1
#|                return
#|            ct = int(over["content_type"], 16) if over.get("content_type") else (CT_TU if "/000B0000/" in "/" + label.upper().replace("\\", "/") else CT_DLC)
#|            if ct not in self.allowed:
#|                LOG.warn("%s: skipped - content type %s isn't listed (see --include-tu / --allow-type)" % (label, ct_text(ct)))
#|                self.skipped += 1
#|                return
#|            if tid in self.remap:                  # 1.2: never for a header's title ID
#|                LOG.info("%s: title ID %s -> %s (remap)" % (label, tid, self.remap[tid]))
#|                self.remapped.append((label, tid, self.remap[tid]))
#|                tid = self.remap[tid]
#|            LOG.info("%s: %s - title ID %s from %s" % (label, ins.reason, tid, "the index" if over.get("title_id") else "the path"))
#|            pname, files, magic, title_hint = "", [f for f in (over.get("files") or []) if isinstance(f, str)], [], ""
#|        hint = over.get("game_title") if isinstance(over.get("game_title"), str) and over["game_title"].strip() else ""
#|        if tid not in self.names:
#|            self.unmatched.setdefault(tid, []).append(label)
#|            if not self.a.keep_unmatched:
#|                self.skipped += 1
#|                return
#|            self.names[tid] = title_hint or hint.strip() or None
#|        elif not self.names[tid] and hint:
#|            self.names[tid] = hint.strip()            # 1.1: an entry's game_title names a game the catalog has no name for
#|        name = (over.get("name") or pname or name_from_file(label)).strip()
#|        item = {
#|            "id": self.make_id(over.get("id"), tid, name),
#|            "name": name,
#|            "content_type": "%08X" % ct,
#|            "install_path": "%s\\%s\\%08X\\" % (CONTENT_ROOT, tid, ct),
#|            "archive_url": url,
#|            "size_bytes": int(size or 0),
#|            "sha256": (sha or "").lower(),
#|            "package_type": ins.kind,
#|        }
#|        if ADDON_KINDS.get(ct, "dlc") != "dlc":
#|            item["kind"] = ADDON_KINDS[ct]
#|        if files:
#|            item["files"] = files
#|        if magic:
#|            item["magic"] = magic[0] if len(magic) == 1 else magic
#|        if not ins.inspected:
#|            item["inspected"] = False
#|        if over.get("requires_auth") is True:
#|            item["requires_auth"] = True              # 1.1: the lock badge, as in catalog.json
#|        self.titles.setdefault(tid, []).append(item)
#|        LOG.info("%s -> %s %r (%s, %d package%s%s)" % (label, tid, name, ins.kind, len(files), "" if len(files) == 1 else "s",
#|                                                     ", %d header%s read" % (ins.probed, "" if ins.probed == 1 else "s") if ins.assumed else ""))
#|
#|    def make_id(self, want, tid, name):
#|        if want and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", want) and want not in self.ids:
#|            self.ids.add(want)
#|            return want
#|        if want:
#|            LOG.warn("id %r isn't usable (lower-case letters, digits, . _ -; unique) - made one" % want)
#|        base = ("%s-%s" % (tid.lower(), slugify(name)))[:56].rstrip("-")
#|        cand, n = base, 2
#|        while cand in self.ids:
#|            cand = "%s-%d" % (base[:52], n)
#|            n += 1
#|        self.ids.add(cand)
#|        return cand
#|
#|    # ---------------------------------------------------------------- 1.2: remote archives, many at once
#|    def _probe_one(self, row, cap):
#|        try:
#|            got = remote_inspect(row["remote"], cap, self.a.timeout)
#|            if row.get("want_sha"):
#|                row["sha"], _ = http_sha256(row["remote"])
#|            return got
#|        except BuildError:
#|            raise
#|        except Exception as e:                       # a reader error nobody expected: that archive only
#|            raise BuildError("can't be read (%s: %s)" % (type(e).__name__, e))
#|
#|    def run_remote(self, rows):
#|        """every row with row["remote"] (a link): from the inspection cache when it's there, else over HTTP with
#|        --jobs connections at once; a progress line every PROGRESS_EVERY. Fills row["ins"] + row["server_size"],
#|        or row["error"]."""
#|        todo = [r for r in rows if r.get("remote") and not r.get("error")]
#|        if not todo:
#|            return
#|        cap = None if self.a.inspect_all_members or self.a.max_inspect_members <= 0 else self.a.max_inspect_members
#|        st = {"done": 0, "cached": 0, "probed": 0, "failed": 0}
#|        total, t0 = len(todo), time.time()
#|
#|        def progress(last=False):
#|            if st["done"] and (st["done"] % PROGRESS_EVERY == 0 or last):
#|                print("  [%d/%d] inspected - cached: %d, probed: %d%s  (%s)" % (
#|                    st["done"], total, st["cached"], st["probed"], ", failed: %d" % st["failed"] if st["failed"] else "",
#|                    _elapsed(time.time() - t0)), flush=True)
#|        pending = []
#|        for r in todo:
#|            got = self.cache.get(r["key"], need_complete=cap is None) if self.cache else None
#|            if got:
#|                r["ins"], r["server_size"] = got
#|                st["cached"] += 1
#|                st["done"] += 1
#|                progress()
#|            else:
#|                pending.append(r)
#|        jobs = max(1, min(16, self.a.jobs))
#|        print("Remote add-ons: %d - %d from %s, %d to look at over HTTP (%d at a time)." % (
#|            total, st["cached"], os.path.basename(self.cache.path) if self.cache else "no cache", len(pending), jobs), flush=True)
#|        if pending:
#|            ex = concurrent.futures.ThreadPoolExecutor(max_workers=jobs)
#|            try:
#|                futs = {ex.submit(self._probe_one, r, cap): r for r in pending}
#|                left = set(futs)
#|                while left:
#|                    # short waits: Ctrl+C gets through on Windows too (a lock wait there can't be interrupted)
#|                    done, left = concurrent.futures.wait(left, timeout=0.5, return_when=concurrent.futures.FIRST_COMPLETED)
#|                    for fut in sorted(done, key=lambda f: futs[f]["label"]):
#|                        r = futs[fut]
#|                        try:
#|                            ins, size, fetched, reqs = fut.result()
#|                        except BuildError as e:
#|                            r["error"] = str(e)
#|                            st["failed"] += 1
#|                        else:
#|                            r["ins"], r["server_size"] = ins, size
#|                            LOG.info("%s: looked at %d of %d bytes in %d request%s" % (r["remote"], fetched, size, reqs, "" if reqs == 1 else "s"))
#|                            if self.cache:
#|                                self.cache.put(r["key"], ins, size)          # saved every CACHE_SAVE_EVERY
#|                            st["probed"] += 1
#|                        st["done"] += 1
#|                        progress()
#|            except KeyboardInterrupt:
#|                try:
#|                    ex.shutdown(wait=False, cancel_futures=True)
#|                except TypeError:                                         # Python < 3.9
#|                    ex.shutdown(wait=False)
#|                raise
#|            ex.shutdown(wait=True)
#|        if st["done"] % PROGRESS_EVERY:
#|            progress(last=True)
#|
#|    def finish(self, row):
#|        """one collected row -> add() (or its warning), in the order the rows came"""
#|        if row.get("error"):
#|            LOG.warn("%s: skipped - %s" % (row["label"], row["error"]))
#|            self.skipped += 1
#|            return
#|        size, sha = row["size"], row["sha"]
#|        if row.get("remote"):
#|            if size and int(size) != row["server_size"]:
#|                LOG.warn("%s: %s says %s bytes, the server %d - the server wins" % (row["says_label"], row["says"], size, row["server_size"]))
#|            size = row["server_size"]
#|        if isinstance(sha, str) and row.get("zeros_ok") and re.fullmatch(r"0+", sha):
#|            sha = ""                                  # zeros = "not filled in yet"
#|        if sha and not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
#|            LOG.warn("%s: %s - left out" % (row["label"], row["bad_sha"]))
#|            sha = ""
#|        self.add(row["label"], row["url"], size, sha, row["ins"], row["over"])
#|
#|    # ---------------------------------------------------------------- sources
#|    def folder(self, root):
#|        root = os.path.abspath(root)
#|        for dirpath, dirnames, filenames in os.walk(root):
#|            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d.lower() != "__macosx")
#|            for fn in sorted(filenames, key=str.lower):
#|                path = os.path.join(dirpath, fn)
#|                rel = os.path.relpath(path, root).replace(os.sep, "/")
#|                low = fn.lower()
#|                if fn.startswith(".") or low.endswith(SIDE_EXT) or is_junk(rel) or low.endswith(".part"):
#|                    continue
#|                if re.search(r"\.(part0*[2-9]\d*|r\d\d)(\.rar)?$", low) and not re.search(r"\.part0*1\.rar$", low):
#|                    continue                                    # later volumes of a RAR set
#|                try:
#|                    size = os.path.getsize(path)
#|                    with open(path, "rb") as f:
#|                        ins = inspect_file(f, size, rel, exe=self.exe, local_path=path)
#|                except BuildError as e:
#|                    if str(e) == "not an Xbox package or an archive":
#|                        LOG.info("%s: not a package or an archive - left out" % rel)
#|                    else:
#|                        LOG.warn("%s: skipped - %s" % (rel, e))
#|                        self.skipped += 1
#|                    continue
#|                except OSError as e:
#|                    LOG.warn("%s: skipped - %s" % (rel, e))
#|                    self.skipped += 1
#|                    continue
#|                over = self.sidecar(path)
#|                sha = over.get("sha256") or (None if self.a.no_sha256 else sha256_file(path))
#|                self.add(rel, over.get("url") or self.url_for(rel), size, sha, ins, over)
#|
#|    def sidecar(self, path):
#|        over = {}
#|        try:
#|            with open(path + ".json", encoding="utf-8-sig") as f:
#|                d = json.load(f)
#|            if isinstance(d, dict):
#|                over.update({k: d[k] for k in ("name", "title_id", "id", "url", "content_type", "sha256") if isinstance(d.get(k), str)})
#|        except (OSError, ValueError):
#|            pass
#|        try:
#|            with open(path + ".sha256", encoding="utf-8-sig") as f:
#|                m = re.search(r"\b([0-9a-fA-F]{64})\b", f.read())
#|            if m:
#|                over["sha256"] = m.group(1)
#|        except OSError:
#|            pass
#|        return over
#|
#|    def url_for(self, rel):
#|        p = os.path.basename(rel) if self.a.flat else rel
#|        if self.a.flat and re.search(r"[^A-Za-z0-9._+-]", p):
#|            LOG.warn("%s: GitHub Releases renames spaces and other characters in asset names (\"%s\" becomes \"%s\") - rename the file to that before uploading" % (
#|                rel, p, re.sub(r"[^A-Za-z0-9._+-]+", ".", p)))
#|        q = urllib.parse.quote(p, safe="/")
#|        if self.a.base_url:
#|            return self.a.base_url.rstrip("/") + "/" + q
#|        return q
#|
#|    def index(self, src):
#|        try:
#|            d = json.loads(read_text_source(src))
#|        except ValueError as e:
#|            raise BuildError("the index %s isn't valid JSON: %s" % (src, e))
#|        except OSError as e:
#|            raise BuildError("can't read the index %s: %s" % (src, e))
#|        base = self.a.base_url or ""
#|        items = d
#|        if isinstance(d, dict):
#|            base = d.get("base_url") or base
#|            items = d.get("items")
#|        if not isinstance(items, list):
#|            raise BuildError("the index %s has no \"items\" list" % src)
#|        here = os.path.dirname(os.path.abspath(src)) if not re.match(r"https?://", src, re.I) else None
#|        rows = []
#|        for n, e in enumerate(items, 1):
#|            if isinstance(e, str):
#|                e = {"url": e}
#|            if not isinstance(e, dict):
#|                LOG.warn("%s item %d: not a link or an object - left out" % (src, n))
#|                continue
#|            url = e.get("url") or e.get("archive_url") or ""
#|            path = e.get("path") or e.get("file") or ""
#|            if path and here and not os.path.isabs(path):
#|                path = os.path.join(here, path)
#|            if not url and path and base:
#|                url = urllib.parse.quote(os.path.basename(path))
#|            if not url:
#|                LOG.warn("%s item %d: no url - left out" % (src, n))
#|                continue
#|            full = urllib.parse.urljoin(base, url) if base and not re.match(r"https?://", url, re.I) else url
#|            label = full if re.match(r"https?://", full, re.I) else (path or url)
#|            over = {k: e[k] for k in ("name", "title_id", "id", "content_type", "files") if e.get(k)}
#|            row = {"label": label, "url": full if (base and not re.match(r"https?://", url, re.I)) else url,
#|                   "size": e.get("size_bytes") or e.get("size") or 0, "sha": e.get("sha256") or "", "over": over,
#|                   "says": "the index", "says_label": full, "bad_sha": "the sha256 in the index isn't 64 hex digits"}
#|            try:
#|                if path:
#|                    if not os.path.isfile(path):
#|                        raise BuildError("the local copy %s isn't there" % path)
#|                    row["size"] = os.path.getsize(path)
#|                    with open(path, "rb") as f:
#|                        row["ins"] = inspect_file(f, row["size"], full, exe=self.exe, local_path=path)
#|                    if not row["sha"] and not self.a.no_sha256:
#|                        row["sha"] = sha256_file(path)
#|                elif re.match(r"https?://", full, re.I) and not self.a.no_remote_peek:
#|                    row["remote"] = full
#|                    row["key"] = InspectCache.key(full, e.get("size_bytes") or e.get("size"), e.get("sha1"))
#|                    row["want_sha"] = not row["sha"] and self.a.compute_sha256
#|                else:
#|                    ins = Inspection(os.path.splitext(urllib.parse.urlparse(full).path)[1].lstrip(".").lower() or "raw")
#|                    if ins.kind not in ("zip", "7z", "rar", "raw"):
#|                        ins.kind = "raw"
#|                    ins.inspected = False
#|                    ins.reason = ("not looked at (--no-inspect)" if self.a.no_inspect else "not looked at (--no-remote-peek)") \
#|                        if self.a.no_remote_peek else "a relative link with no local copy"
#|                    if not row["sha"] and self.a.compute_sha256 and re.match(r"https?://", full, re.I):
#|                        row["sha"], row["size"] = http_sha256(full)
#|                    row["ins"] = ins
#|            except BuildError as ex:
#|                row["error"] = str(ex)
#|            rows.append(row)
#|        self.run_remote(rows)
#|        for row in rows:
#|            self.finish(row)
#|
#|    def entries(self, root):
#|        """1.1: entries_dlc\\<title ID>\\<id>.json (import_dlc.py --to-entries-dlc, split_dlc_to_entries.py): one add-on
#|        per file. 1.2: the remote ones are looked at together (cache, --jobs), then added in file order."""
#|        root = os.path.abspath(root)
#|        if not os.path.isdir(root):
#|            raise BuildError("--entries %s isn't a folder" % root)
#|        rows = []
#|        for dirpath, dirnames, filenames in os.walk(root):
#|            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
#|            for fn in sorted(filenames, key=str.lower):
#|                if fn.startswith(".") or not fn.lower().endswith(".json"):
#|                    continue
#|                path = os.path.join(dirpath, fn)
#|                rel = os.path.relpath(path, root).replace(os.sep, "/")
#|                try:
#|                    with open(path, encoding="utf-8-sig") as f:
#|                        e = json.load(f)
#|                except (OSError, ValueError) as ex:
#|                    LOG.warn("%s: skipped - %s" % (rel, ex))
#|                    self.skipped += 1
#|                    continue
#|                if not isinstance(e, dict):
#|                    LOG.warn("%s: skipped - not a JSON object" % rel)
#|                    self.skipped += 1
#|                    continue
#|                url = e.get("archive_url") or e.get("url") or ""
#|                if not isinstance(url, str) or not re.match(r"https?://", url, re.I):
#|                    LOG.warn("%s: skipped - no http(s) archive_url" % rel)
#|                    self.skipped += 1
#|                    continue
#|                over = {k: e[k] for k in ("name", "title_id", "id", "content_type", "files", "game_title") if e.get(k)}
#|                if not over.get("name") and isinstance(e.get("title"), str) and e["title"].strip():
#|                    over["name"] = e["title"].strip()             # 1.2: split_dlc_to_entries.py writes both
#|                if e.get("requires_auth") is True:
#|                    over["requires_auth"] = True
#|                folder = os.path.basename(dirpath)
#|                if not over.get("title_id") and re.fullmatch(r"[0-9A-Fa-f]{8}", folder):
#|                    over["title_id"] = folder.upper()
#|                row = {"label": rel, "url": url, "size": e.get("size_bytes") or 0, "sha": e.get("sha256") or "", "over": over,
#|                       "says": "the entry", "says_label": rel, "bad_sha": "the sha256 isn't 64 hex digits", "zeros_ok": True}
#|                try:
#|                    if e.get("requires_auth") is True or self.a.no_remote_peek:
#|                        kind = e.get("package_type") if e.get("package_type") in ("raw", "zip", "7z", "rar") else \
#|                            (os.path.splitext(urllib.parse.urlparse(url).path)[1].lstrip(".").lower() or "raw")
#|                        ins = Inspection(kind if kind in ("raw", "zip", "7z", "rar") else "raw")
#|                        ins.inspected = False
#|                        ins.reason = "needs a login, not looked at" if e.get("requires_auth") is True else \
#|                            "not looked at (--no-inspect)" if self.a.no_inspect else "not looked at (--no-remote-peek)"
#|                        sha = row["sha"]
#|                        if (not sha or re.fullmatch(r"0+", str(sha))) and self.a.compute_sha256 and e.get("requires_auth") is not True:
#|                            row["sha"], row["size"] = http_sha256(url)
#|                        row["ins"] = ins
#|                    else:
#|                        row["remote"] = url
#|                        row["key"] = InspectCache.key(url, e.get("size_bytes"), e.get("sha1"))
#|                        sha = row["sha"]
#|                        row["want_sha"] = (not sha or bool(re.fullmatch(r"0+", str(sha)))) and self.a.compute_sha256
#|                except BuildError as ex:
#|                    row["error"] = str(ex)
#|                rows.append(row)
#|        self.run_remote(rows)
#|        for row in rows:
#|            self.finish(row)
#|
#|    # ---------------------------------------------------------------- output
#|    def document(self):
#|        titles = {}
#|        for tid in sorted(self.titles):
#|            items = sorted(self.titles[tid], key=lambda i: (i["name"].casefold(), i["id"]))
#|            if not items:
#|                continue                                   # the sparse rule: no empty games
#|            titles[tid] = {"game_title": self.names.get(tid) or "Title %s" % tid, "dlc_count": len(items), "items": items}
#|        return titles
#|
#|
#|def sha256_file(path):
#|    h = hashlib.sha256()
#|    with open(path, "rb") as f:
#|        while True:
#|            b = f.read(1 << 20)
#|            if not b:
#|                break
#|            h.update(b)
#|    return h.hexdigest()
#|
#|
#|def write_output(path, titles, stamp=None):
#|    """writes dlc.json; returns (changed, sha256 of the file)"""
#|    old = None
#|    try:
#|        with open(path, encoding="utf-8") as f:
#|            old = json.load(f)
#|    except (OSError, ValueError):
#|        pass
#|    if old and isinstance(old, dict) and old.get("titles") == titles and old.get("schema") == SCHEMA and not stamp:
#|        return False, sha256_file(path)
#|    doc = {"schema": SCHEMA,
#|           "generated_at": stamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
#|           "generator": "build_dlc_catalog.py %s (created by V\u00a3XN\u00d8IR)" % VERSION,
#|           "titles": titles}
#|    body = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
#|    d = os.path.dirname(os.path.abspath(path))
#|    os.makedirs(d, exist_ok=True)
#|    tmp = path + ".part"
#|    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
#|        f.write(body)
#|    os.replace(tmp, path)
#|    return True, hashlib.sha256(body.encode("utf-8")).hexdigest()
#|
#|
#|def update_version_file(vpath, sha, ntitles, nitems):
#|    with open(vpath, encoding="utf-8") as f:
#|        lines = f.read().splitlines()
#|    keep = [l for l in lines if not re.match(r"^dlc_(sha256|titles|items)=", l)]
#|    keep += ["dlc_sha256=%s" % sha, "dlc_titles=%d" % ntitles, "dlc_items=%d" % nitems]
#|    with open(vpath + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write("\n".join(keep) + "\n")
#|    os.replace(vpath + ".part", vpath)
#|
#|
#|def main(argv=None):
#|    ap = argparse.ArgumentParser(prog="build_dlc_catalog.py",
#|                                 description="Make dlc.json (artemis.dlc/1), the Artemis 360 store's sparse add-on catalog. Created by V\u00a3XN\u00d8IR.")
#|    ap.add_argument("--base-catalog", required=True, help="your catalog.json (artemis.catalog/1)")
#|    ap.add_argument("--source", action="append", default=[], help="a folder of packages, or a JSON index (path or URL); repeatable")
#|    ap.add_argument("--entries", action="append", default=[], metavar="DIR",
#|                    help="a folder of add-on entries, one JSON file each (entries_dlc, from import_dlc.py --to-entries-dlc); repeatable")
#|    ap.add_argument("--output", required=True, help="the dlc.json to write")
#|    ap.add_argument("--base-url", default="", help="links for folder items: this + the file's path in the folder")
#|    ap.add_argument("--flat", action="store_true", help="folder items: --base-url + the file name only (GitHub Releases)")
#|    ap.add_argument("--keep-unmatched", action="store_true", help="keep add-ons whose title ID isn't in the base catalog")
#|    ap.add_argument("--include-tu", action="store_true", help="also list title updates (000B0000) packed for Content")
#|    ap.add_argument("--allow-type", action="append", metavar="HEX", help="also list 00030000 themes, 00020000 gamer pictures or 00009000 avatar items")
#|    ap.add_argument("--allow-con", action="store_true", help="accept CON (console-signed) packages")
#|    ap.add_argument("--no-sha256", action="store_true", help="don't hash local files")
#|    ap.add_argument("--compute-sha256", action="store_true", help="download URL-only items once to hash them")
#|    ap.add_argument("--no-remote-peek", action="store_true", help="don't look inside URL-only items; trust the index")
#|    ap.add_argument("--no-inspect", action="store_true",
#|                    help="1.2: no request at all - build every entry / index item from its own fields (title_id, name or title, "
#|                         "archive_url, size_bytes, sha256, requires_auth); local files are still read")
#|    ap.add_argument("--cache", default=None, metavar="FILE", help="1.2: the inspection cache (default: %s next to --output)" % CACHE_NAME)
#|    ap.add_argument("--no-cache", action="store_true", help="1.2: neither read nor write the inspection cache")
#|    ap.add_argument("--refresh-cache", action="store_true", help="1.2: look at every remote archive again (the cache is rewritten)")
#|    ap.add_argument("--max-inspect-members", type=int, default=DEFAULT_MAX_MEMBERS, metavar="N",
#|                    help="1.2: package headers read per remote archive (default %(default)s; 0 = all); the others take a sibling's")
#|    ap.add_argument("--inspect-all-members", action="store_true", help="1.2: read every package header of every remote archive")
#|    ap.add_argument("--jobs", type=int, default=4, metavar="N", help="1.2: remote archives looked at at once (default %(default)s, 16 at most)")
#|    ap.add_argument("--remap", action="append", metavar="OLD=NEW",
#|                    help="1.2: list add-ons whose title ID comes from their entry or path under another title ID (0001F821=FFFE07DF is built in)")
#|    ap.add_argument("--timeout", type=float, default=30, help="1.2: seconds to wait for a server (default %(default)s)")
#|    ap.add_argument("--version-file", default=None, help="version.txt to update (default: next to --output, if it exists)")
#|    ap.add_argument("--generated-at", default=None, help=argparse.SUPPRESS)
#|    ap.add_argument("--dry-run", action="store_true", help="show what would be written")
#|    ap.add_argument("--strict", action="store_true", help="exit 2 when there were warnings")
#|    ap.add_argument("-v", "--verbose", action="store_true")
#|    a = ap.parse_args(argv)
#|    if not a.source and not a.entries:
#|        ap.error("give at least one --source or --entries")
#|    if a.no_inspect:
#|        a.no_remote_peek = True
#|    LOG.verbose = a.verbose
#|    LOG.warnings = []
#|    cache = None
#|    if not (a.no_cache or a.no_remote_peek):
#|        cache = InspectCache(a.cache or os.path.join(os.path.dirname(os.path.abspath(a.output)), CACHE_NAME), a.refresh_cache)
#|    try:
#|        names = load_base_catalog(a.base_catalog)
#|        b = Builder(a, names, cache)
#|        for src in a.source:
#|            if re.match(r"https?://", src, re.I) or os.path.isfile(src):
#|                b.index(src)
#|            elif os.path.isdir(src):
#|                b.folder(src)
#|            else:
#|                raise BuildError("--source %s is neither a folder nor an index file" % src)
#|        for ed in a.entries:
#|            b.entries(ed)
#|    except BuildError as e:
#|        print("error: %s" % e, file=sys.stderr)
#|        return 1
#|    except KeyboardInterrupt:
#|        if cache:
#|            cache.save()
#|        print("\nStopped - dlc.json wasn't written. %s" % (
#|            "The inspection cache was saved (%d archive%s in it): run build_dlc.bat again and it carries on where it stopped."
#|            % (len(cache.entries), "" if len(cache.entries) == 1 else "s") if cache else ""), flush=True)
#|        return 130
#|    finally:
#|        if cache:
#|            cache.save()                              # what was looked at is kept, whatever happens next
#|    for tid in sorted(b.unmatched):
#|        LOG.warn("title ID %s isn't in the base catalog - %s %s (%s)" % (
#|            tid, "kept" if a.keep_unmatched else "left out:", ", ".join(b.unmatched[tid][:3]) + (" ..." if len(b.unmatched[tid]) > 3 else ""),
#|            "--keep-unmatched" if a.keep_unmatched else "add the game to catalog.json or use --keep-unmatched"))
#|    titles = b.document()
#|    nitems = sum(t["dlc_count"] for t in titles.values())
#|    if a.dry_run:
#|        print(json.dumps({"schema": SCHEMA, "titles": titles}, indent=2, ensure_ascii=False))
#|        print("dry run: %d game%s, %d add-on%s, %d skipped - nothing written" % (
#|            len(titles), "" if len(titles) == 1 else "s", nitems, "" if nitems == 1 else "s", b.skipped))
#|        return 2 if a.strict and LOG.warnings else 0
#|    changed, sha = write_output(a.output, titles, a.generated_at)
#|    vpath = a.version_file or os.path.join(os.path.dirname(os.path.abspath(a.output)), "version.txt")
#|    vnote = ""
#|    if os.path.isfile(vpath):
#|        update_version_file(vpath, sha, len(titles), nitems)
#|        vnote = ", version.txt updated (dlc_sha256 %s...)" % sha[:12]
#|    elif a.version_file:
#|        LOG.warn("--version-file %s isn't there - not made" % a.version_file)
#|    print("%s %s: %d game%s with add-ons, %d add-on%s, %d skipped%s." % (
#|        "Wrote" if changed else "Unchanged:", a.output, len(titles), "" if len(titles) == 1 else "s", nitems,
#|        "" if nitems == 1 else "s", b.skipped, vnote))
#|    if b.remapped:
#|        pairs = sorted(set("%s -> %s" % (o, n) for _, o, n in b.remapped))
#|        print("%d add-on%s listed under another title ID (remap: %s)." % (len(b.remapped), "" if len(b.remapped) == 1 else "s", ", ".join(pairs)))
#|    if NET["requests"] or (cache and cache.hits):
#|        print("Remote: %d request%s on %d connection%s%s." % (
#|            NET["requests"], "" if NET["requests"] == 1 else "s", NET["connections"], "" if NET["connections"] == 1 else "s",
#|            "; inspection cache %s: %d used, %d new" % (os.path.basename(cache.path), cache.hits, cache.misses) if cache else ""))
#|    if LOG.warnings:
#|        print("%d warning%s (above)." % (len(LOG.warnings), "" if len(LOG.warnings) == 1 else "s"))
#|    return 2 if a.strict and LOG.warnings else 0
#|
#|
#|if __name__ == "__main__":
#|    sys.exit(main())
#@end build_dlc_catalog.py

#@tool build_ia_catalog.py version=1.0 sha256=43aeb8f85d8717de724377c8b402060e3d54a97a11608287d0f3b96000a4f178 lines=524
#|#!/usr/bin/env python3
#|"""build_ia_catalog.py 1.0 - Artemis 360's Internet Archive catalog (two tiers).   Created by V£XNØIR.
#|
#|Reads up to 8 Internet Archive items (your own uploads, or community uploads that may be shared)
#|and writes, into one output folder:
#|
#|    catalog.json          Tier 1, "artemis.ia_catalog/1": one line per app (a top-level folder of an
#|                          item). The console loads it at start next to the store catalog.
#|    manifests/<id>.json   Tier 2, "artemis.ia_manifest/1": that app's files (rel_path, size, sha1).
#|                          The console fetches it only when the app is queued.
#|    .ia_meta_cache/       the raw https://archive.org/metadata/<identifier> answers (git-ignored);
#|                          --refresh asks again.
#|
#|Nothing about a source is built into the console: the identifiers come from you, here, and end up
#|only in catalog.json's "sources". No login ever goes into any file this writes.
#|
#|Usage (run in your catalog folder, so ia/ sits next to catalog.json):
#|    python tools/build_ia_catalog.py -o ia --list ia_uploads.txt --version-file version.txt
#|    python tools/build_ia_catalog.py -o ia my-homebrew-1:app my-emulators:app my-disc-backups:game
#|
#|    ia_uploads.txt: one identifier per line, optionally followed by its kind; # starts a comment.
#|        my-homebrew-1        app
#|        my-og-backups        og
#|
#|Kinds (where a loose app installs on the console, and which store tab lists it):
#|    app   Apps & homebrew folder (apps_path), Xbox 360 tab, category "Tools & apps"   (default)
#|    game  Games folder (games_path), Xbox 360 tab
#|    og    Games folder (games_path), Original Xbox tab
#|
#|Private / sign-in items: --cookies cookies.txt (Netscape format, e.g. exported from your browser).
#|The cookies are sent to archive.org hosts only and never written or printed.
#|
#|What becomes an app: every top-level folder of an item. Left out: files at the item's root,
#|the Internet Archive's own files (*_meta.xml, *_files.xml, *_meta.sqlite, *_reviews.xml,
#|*_archive.torrent, __ia_thumb.jpg, source "metadata"), derivatives the Archive made
#|(source "derivative"; --include-derivatives keeps them), history/files/, __MACOSX and
#|Thumbs.db / .DS_Store / desktop.ini.
#|
#|package_mode "archive": the folder holds one .zip / .7z / .rar (readme / .nfo / pictures may sit
#|beside it); the console streams or unpacks that archive. Everything else is "folder": the console
#|downloads the files one by one into a folder. A multi-part archive (.part2.rar, .r00, .z01, .001)
#|stays "folder" (its parts are downloaded as they are) and is reported.
#|"""
#|import argparse, hashlib, http.cookiejar, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
#|from datetime import datetime, timezone
#|
#|VERSION = "1.0"
#|FORMAT_CAT = "artemis.ia_catalog/1"
#|FORMAT_MAN = "artemis.ia_manifest/1"
#|MAX_SOURCES = 8
#|ID_MAX = 40                     # the console's temp\<id> folder must stay inside FATX's 42
#|CONSOLE_CAT_MAX = 8 << 20       # what the console's parser takes (art_ia_cat.h)
#|CONSOLE_APPS_MAX = 12000
#|CONSOLE_MAN_MAX = 4 << 20
#|CONSOLE_FILES_MAX = 20000
#|KINDS = ("app", "game", "og")
#|IA_META_SUFFIXES = ("_meta.xml", "_files.xml", "_meta.sqlite", "_reviews.xml", "_archive.torrent")
#|JUNK_FILES = {"thumbs.db", ".ds_store", "desktop.ini"}
#|EXTRA_EXT = {".txt", ".nfo", ".url", ".md", ".jpg", ".jpeg", ".png", ".sfv", ".diz", ".htm", ".html"}
#|ARCHIVE_EXT = {".zip", ".7z", ".rar"}
#|MULTIPART_RE = re.compile(r"(\.part0*[2-9]\d*\.rar|\.part0*1\d+\.rar|\.r\d\d|\.z\d\d|\.\d{3})$", re.I)
#|FIRSTPART_RE = re.compile(r"(\.part0*1\.rar|\.7z\.001|\.zip\.001)$", re.I)
#|IDENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
#|FATX_OK = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 !#$%&'()-.@[]^_`{}~")
#|
#|
#|def die(msg, code=2):
#|    print("build_ia_catalog: " + msg, file=sys.stderr)
#|    sys.exit(code)
#|
#|
#|# ------------------------------------------------------------------ inputs
#|def parse_sources(args):
#|    """[(identifier, kind)] from positional args (id or id:kind) and --list."""
#|    out = []
#|    def add(ident, kind, where):
#|        ident = ident.strip()
#|        kind = (kind or args.kind).strip().lower()
#|        if not IDENT_RE.match(ident):
#|            die("%s: %r isn't an Internet Archive identifier (letters, digits, . _ -)" % (where, ident))
#|        if kind not in KINDS:
#|            die("%s: kind %r for %s - use app, game or og" % (where, kind, ident))
#|        if any(i == ident for i, _ in out):
#|            die("%s: %s is listed twice" % (where, ident))
#|        out.append((ident, kind))
#|    if args.list:
#|        try:
#|            with open(args.list, encoding="utf-8-sig") as f:
#|                for n, line in enumerate(f, 1):
#|                    line = line.split("#", 1)[0].strip()
#|                    if not line:
#|                        continue
#|                    parts = line.replace(":", " ").split()
#|                    if len(parts) > 2:
#|                        die("%s line %d: expected 'identifier [kind]'" % (args.list, n))
#|                    add(parts[0], parts[1] if len(parts) > 1 else None, "%s line %d" % (args.list, n))
#|        except OSError as e:
#|            die("can't read %s: %s" % (args.list, e))
#|    for a in args.identifiers:
#|        ident, _, kind = a.partition(":")
#|        add(ident, kind or None, "argument")
#|    if not out:
#|        die("no identifiers: give them as arguments or with --list")
#|    if len(out) > MAX_SOURCES:
#|        die("%d identifiers - the catalog takes %d at most (s0..s7)" % (len(out), MAX_SOURCES))
#|    return out
#|
#|
#|def load_cookies(path):
#|    if not path:
#|        return None
#|    jar = http.cookiejar.MozillaCookieJar()
#|    try:
#|        jar.load(path, ignore_discard=True, ignore_expires=True)
#|    except (OSError, http.cookiejar.LoadError) as e:
#|        die("can't read the cookies file (%s)" % type(e).__name__)
#|    return jar
#|
#|
#|def cookie_header(jar, url):
#|    """Cookie header for url, only for archive.org hosts (or the test host given with --metadata-url)."""
#|    if jar is None:
#|        return None
#|    host = urllib.parse.urlsplit(url).hostname or ""
#|    pairs = []
#|    for c in jar:
#|        d = c.domain.lstrip(".").lower()
#|        if host == d or host.endswith("." + d):
#|            pairs.append("%s=%s" % (c.name, c.value))
#|    return "; ".join(pairs) or None
#|
#|
#|# ------------------------------------------------------------------ metadata
#|def fetch_metadata(meta_base, ident, jar, tries=4):
#|    url = "%s/%s" % (meta_base.rstrip("/"), urllib.parse.quote(ident))
#|    delay = 1.0
#|    last = None
#|    for attempt in range(tries):
#|        req = urllib.request.Request(url, headers={"User-Agent": "Artemis360-build_ia_catalog/" + VERSION,
#|                                                   "Accept": "application/json"})
#|        ck = cookie_header(jar, url)
#|        allowed = urllib.parse.urlsplit(url).hostname or ""
#|        if ck and (allowed == "archive.org" or allowed.endswith(".archive.org") or allowed in ("127.0.0.1", "localhost")):
#|            req.add_header("Cookie", ck)
#|        try:
#|            with urllib.request.urlopen(req, timeout=60) as r:
#|                return r.read()
#|        except urllib.error.HTTPError as e:
#|            last = "HTTP %d" % e.code
#|            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < tries:
#|                ra = e.headers.get("Retry-After")
#|                wait = float(ra) if ra and ra.isdigit() else delay
#|                time.sleep(min(wait, 30.0))
#|                delay *= 2
#|                continue
#|            raise RuntimeError("metadata for %s: %s" % (ident, last))
#|        except (urllib.error.URLError, OSError, TimeoutError) as e:
#|            last = type(e).__name__
#|            if attempt + 1 < tries:
#|                time.sleep(delay)
#|                delay *= 2
#|                continue
#|    raise RuntimeError("metadata for %s: %s" % (ident, last))
#|
#|
#|def get_metadata(ident, cache_dir, meta_base, jar, refresh):
#|    path = os.path.join(cache_dir, ident + ".json")
#|    raw = None
#|    from_cache = False
#|    if not refresh and os.path.isfile(path):
#|        with open(path, "rb") as f:
#|            raw = f.read()
#|        from_cache = True
#|    if raw is None:
#|        raw = fetch_metadata(meta_base, ident, jar)
#|    try:
#|        meta = json.loads(raw.decode("utf-8"))
#|    except (UnicodeDecodeError, ValueError):
#|        raise RuntimeError("metadata for %s isn't JSON%s" % (ident, " (cached copy: try --refresh)" if from_cache else ""))
#|    if not isinstance(meta, dict) or not meta:
#|        raise RuntimeError("%s: the Archive has no such item, or it's private (sign in with --cookies)" % ident)
#|    if meta.get("is_dark"):
#|        raise RuntimeError("%s: the item is dark (taken down or hidden) on the Archive" % ident)
#|    if not isinstance(meta.get("files"), list):
#|        raise RuntimeError("%s: the metadata lists no files%s" % (ident, " - private items need --cookies" if not jar else ""))
#|    if not from_cache:
#|        os.makedirs(cache_dir, exist_ok=True)
#|        with open(path + ".part", "wb") as f:
#|            f.write(raw)
#|        os.replace(path + ".part", path)
#|    return meta, from_cache
#|
#|
#|# ------------------------------------------------------------------ grouping
#|def keep_file(f, include_derivatives):
#|    """(keep, reason) for one metadata files[] entry."""
#|    name = f.get("name")
#|    if not isinstance(name, str) or not name:
#|        return False, "no name"
#|    src = (f.get("source") or "").lower()
#|    if src == "metadata":
#|        return False, "archive file"
#|    if src == "derivative" and not include_derivatives:
#|        return False, "derivative"
#|    low = name.lower()
#|    if "/" not in name:
#|        return False, "root file"
#|    if low.endswith(IA_META_SUFFIXES) or low.endswith("__ia_thumb.jpg"):
#|        return False, "archive file"
#|    if low.startswith("history/files/"):
#|        return False, "old version"
#|    top = name.split("/", 1)[0]
#|    if top.lower() == "__macosx":
#|        return False, "junk"
#|    if low.rsplit("/", 1)[-1] in JUNK_FILES:
#|        return False, "junk"
#|    rel = name.split("/", 1)[1]
#|    if not rel or rel.endswith("/") or "//" in name or any(seg in (".", "..") for seg in name.split("/")):
#|        return False, "odd path"
#|    return True, None
#|
#|
#|def size_of(f):
#|    try:
#|        v = int(str(f.get("size", "")).strip())
#|        return v if v >= 0 else None
#|    except ValueError:
#|        return None
#|
#|
#|def sha1_of(f):
#|    s = str(f.get("sha1") or "").strip().lower()
#|    return s if re.fullmatch(r"[0-9a-f]{40}", s) else ""
#|
#|
#|def ext_of(name):
#|    base = name.rsplit("/", 1)[-1]
#|    i = base.rfind(".")
#|    return base[i:].lower() if i > 0 else ""
#|
#|
#|def package_mode(files):
#|    """("archive", rel_path) or ("folder", None), plus a note for multi-part sets."""
#|    archives = [f for f in files if ext_of(f["rel_path"]) in ARCHIVE_EXT and not MULTIPART_RE.search(f["rel_path"])]
#|    multipart = [f for f in files if MULTIPART_RE.search(f["rel_path"]) or FIRSTPART_RE.search(f["rel_path"])]
#|    if multipart:
#|        return "folder", None, "multi-part archive"
#|    if len(archives) == 1 and all(f is archives[0] or ext_of(f["rel_path"]) in EXTRA_EXT for f in files):
#|        return "archive", archives[0]["rel_path"], None
#|    return "folder", None, None
#|
#|
#|def slug(folder):
#|    folded = "".join(c for c in unicodedata.normalize("NFKD", folder) if not unicodedata.combining(c))
#|    s = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
#|    return s
#|
#|
#|def short_hash(*parts, n=6):
#|    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()[:n]
#|
#|
#|def make_ids(apps, prefix):
#|    """Give every app a unique id: [a-z0-9-], <= 40 characters, the same build after build."""
#|    budget = ID_MAX - len(prefix)
#|    for a in apps:
#|        s = slug(a["folder"])
#|        if not s:
#|            s = "app-" + short_hash(a["ident"], a["folder"], n=8)
#|        if len(s) > budget:
#|            s = s[:budget - 7].rstrip("-") + "-" + short_hash(a["ident"], a["folder"])
#|        a["_base"] = prefix + s
#|    groups = {}
#|    for a in apps:
#|        groups.setdefault(a["_base"], []).append(a)
#|    for base, members in groups.items():
#|        members.sort(key=lambda a: (a["ident"], a["folder"]))
#|        members[0]["id"] = base
#|        for a in members[1:]:
#|            h = short_hash(a["ident"], a["folder"])
#|            b = base if len(base) + 7 <= ID_MAX else base[:ID_MAX - 7].rstrip("-")
#|            a["id"] = b + "-" + h
#|    seen = set()
#|    for a in apps:                            # hash suffixes colliding with a plain id: lengthen
#|        n = 6
#|        while a["id"] in seen:
#|            n += 2
#|            b = a["_base"][:ID_MAX - n - 1].rstrip("-")
#|            a["id"] = b + "-" + short_hash(a["ident"], a["folder"], n=n)
#|        seen.add(a["id"])
#|        del a["_base"]
#|
#|
#|def nice_name(folder):
#|    n = re.sub(r"\s+", " ", folder.replace("_", " ")).strip()
#|    return n or folder
#|
#|
#|def fatx_unsafe(seg):
#|    return len(seg) > 42 or any(ch not in FATX_OK for ch in seg) or seg.endswith((" ", "."))
#|
#|
#|# ------------------------------------------------------------------ output
#|def dumps(obj):
#|    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
#|
#|
#|def write_if_changed(path, text):
#|    data = text.encode("utf-8")
#|    try:
#|        with open(path, "rb") as f:
#|            if f.read() == data:
#|                return False
#|    except OSError:
#|        pass
#|    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
#|    with open(path + ".part", "wb") as f:
#|        f.write(data)
#|    os.replace(path + ".part", path)
#|    return True
#|
#|
#|def catalog_text(sources, apps, generated_at):
#|    head = ['{"format":"%s",' % FORMAT_CAT,
#|            '"generator":"build_ia_catalog.py %s",' % VERSION,
#|            '"generated_at":"%s",' % generated_at,
#|            '"app_count":%d,' % len(apps),
#|            '"sources":%s,' % dumps(sources),
#|            '"apps":[']
#|    lines = [dumps(a) for a in apps]
#|    return "\n".join(head) + "\n" + ",\n".join(lines) + "\n]}\n"
#|
#|
#|def manifest_text(m):
#|    head = '{"format":"%s","id":%s,"src":"%s","folder":%s,"package_mode":"%s",%s"total_size":%d,"file_count":%d,"files":[' % (
#|        FORMAT_MAN, dumps(m["id"]), m["src"], dumps(m["folder"]), m["package_mode"],
#|        ('"archive":%s,' % dumps(m["archive"])) if m.get("archive") else "", m["total_size"], len(m["files"]))
#|    return head + "\n" + ",\n".join(dumps(f) for f in m["files"]) + "\n]}\n"
#|
#|
#|def update_version_file(vpath, sha, napps, nbytes):
#|    with open(vpath, encoding="utf-8") as f:
#|        lines = f.read().splitlines()
#|    keep = [l for l in lines if not re.match(r"^ia_(sha256|apps|bytes)=", l)]
#|    keep += ["ia_sha256=%s" % sha, "ia_apps=%d" % napps, "ia_bytes=%d" % nbytes]
#|    with open(vpath + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write("\n".join(keep) + "\n")
#|    os.replace(vpath + ".part", vpath)
#|
#|
#|def human(n):
#|    for unit in ("bytes", "KB", "MB", "GB", "TB"):
#|        if n < 1000 or unit == "TB":
#|            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
#|        n /= 1000.0
#|
#|
#|# ------------------------------------------------------------------ main
#|def build(args):
#|    sources_in = parse_sources(args)
#|    out = args.out
#|    cache = args.cache or os.path.join(out, ".ia_meta_cache")
#|    jar = load_cookies(args.cookies)
#|    os.makedirs(out, exist_ok=True)
#|    gi = os.path.join(out, ".gitignore")
#|    if not os.path.exists(gi):
#|        with open(gi, "w", encoding="utf-8", newline="\n") as f:
#|            f.write(".ia_meta_cache/\n")
#|
#|    sources, apps, notes = {}, [], []
#|    skipped = {}
#|    for si, (ident, kind) in enumerate(sources_in):
#|        key = "s%d" % si
#|        sources[key] = "%s/%s" % (args.download_url.rstrip("/"), urllib.parse.quote(ident, safe=""))
#|        try:
#|            meta, cached = get_metadata(ident, cache, args.metadata_url, jar, args.refresh)
#|        except RuntimeError as e:
#|            if args.keep_going:
#|                notes.append(str(e) + " - left out")
#|                print("  %s: %s - left out" % (key, e))
#|                continue
#|            die(str(e) + " (nothing written)", 1)
#|        groups = {}
#|        for f in meta["files"]:
#|            ok, why = keep_file(f, args.include_derivatives)
#|            if not ok:
#|                skipped[why] = skipped.get(why, 0) + 1
#|                continue
#|            size = size_of(f)
#|            if size is None:
#|                skipped["no size"] = skipped.get("no size", 0) + 1
#|                notes.append("%s: %s has no size - left out" % (ident, f["name"]))
#|                continue
#|            top, rel = f["name"].split("/", 1)
#|            groups.setdefault(top, []).append({"rel_path": rel, "size": size, "sha1": sha1_of(f)})
#|        napps = nfiles = nbytes = 0
#|        for folder in sorted(groups):
#|            files = sorted(groups[folder], key=lambda x: x["rel_path"])
#|            seen = set()
#|            dedup = []
#|            for x in files:                   # the metadata can list a name twice; keep the first
#|                if x["rel_path"] in seen:
#|                    continue
#|                seen.add(x["rel_path"])
#|                dedup.append(x)
#|            mode, archive, why = package_mode(dedup)
#|            a = {"ident": ident, "src": key, "kind": kind, "folder": folder, "files": dedup,
#|                 "mode": mode, "archive": archive, "total": sum(x["size"] for x in dedup)}
#|            if why:
#|                notes.append("%s/%s: %s - downloaded as files" % (ident, folder, why))
#|            nosha = sum(1 for x in dedup if not x["sha1"])
#|            if nosha:
#|                notes.append("%s/%s: %d file%s without a SHA-1 (checked by size only)" % (ident, folder, nosha, "" if nosha == 1 else "s"))
#|            long_ = [s for x in dedup for s in x["rel_path"].split("/") if fatx_unsafe(s)]
#|            if fatx_unsafe(folder) or long_:
#|                a["fatx_renames"] = len(long_) + (1 if fatx_unsafe(folder) else 0)
#|            if len(dedup) > CONSOLE_FILES_MAX:
#|                notes.append("%s/%s: %d files - the console takes %d per app; left out" % (ident, folder, len(dedup), CONSOLE_FILES_MAX))
#|                continue
#|            apps.append(a)
#|            napps += 1; nfiles += len(dedup); nbytes += a["total"]
#|        print("  %s %-40s %-4s %5d app%s, %6d files, %s%s" % (key, ident, kind, napps, " " if napps == 1 else "s",
#|              nfiles, human(nbytes), "  (cached metadata)" if cached else ""))
#|
#|    if not apps:
#|        die("no apps found (every item's files sit at its root, or nothing could be read) - nothing written", 1)
#|    if len(apps) > CONSOLE_APPS_MAX:
#|        die("%d apps - the console takes %d - nothing written" % (len(apps), CONSOLE_APPS_MAX), 1)
#|    make_ids(apps, args.id_prefix)
#|    apps.sort(key=lambda a: (nice_name(a["folder"]).lower(), a["id"]))
#|
#|    tier1, manifests = [], {}
#|    for a in apps:
#|        e = {"id": a["id"], "name": nice_name(a["folder"]), "src": a["src"], "folder": a["folder"], "kind": a["kind"],
#|             "total_size": a["total"], "file_count": len(a["files"]), "package_mode": a["mode"]}
#|        if a["archive"]:
#|            e["archive"] = a["archive"]
#|        e["manifest"] = "manifests/%s.json" % a["id"]
#|        tier1.append(e)
#|        m = {"id": a["id"], "src": a["src"], "folder": a["folder"], "package_mode": a["mode"], "archive": a["archive"],
#|             "total_size": a["total"], "files": a["files"]}
#|        manifests[a["id"]] = manifest_text(m)
#|
#|    cpath = os.path.join(out, "catalog.json")
#|    gen = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
#|    try:                                      # keep generated_at when nothing else changed
#|        with open(cpath, encoding="utf-8") as f:
#|            old = f.read()
#|        m_ = re.search(r'"generated_at":"([^"]*)"', old)
#|        if m_ and catalog_text(sources, tier1, m_.group(1)) == old:
#|            gen = m_.group(1)
#|    except OSError:
#|        pass
#|    ctext = catalog_text(sources, tier1, gen)
#|    if len(ctext.encode("utf-8")) > CONSOLE_CAT_MAX:
#|        die("catalog.json would be %s - the console reads %s at most - nothing written" % (human(len(ctext.encode())), human(CONSOLE_CAT_MAX)), 1)
#|    big = [i for i, t in manifests.items() if len(t.encode("utf-8")) > CONSOLE_MAN_MAX]
#|    if big:
#|        die("%d manifest(s) over 4 MB (first: %s) - nothing written" % (len(big), big[0]), 1)
#|
#|    mdir = os.path.join(out, "manifests")
#|    os.makedirs(mdir, exist_ok=True)
#|    changed = sum(1 for i, t in manifests.items() if write_if_changed(os.path.join(mdir, i + ".json"), t))
#|    stale = 0
#|    for fn in os.listdir(mdir):
#|        if fn.endswith(".json") and fn[:-5] not in manifests:
#|            os.remove(os.path.join(mdir, fn)); stale += 1
#|    cat_changed = write_if_changed(cpath, ctext)
#|    sha = hashlib.sha256(ctext.encode("utf-8")).hexdigest()
#|    total_bytes = sum(a["total"] for a in apps)
#|
#|    vnote = ""
#|    vpath = args.version_file
#|    if vpath:
#|        if os.path.isfile(vpath):
#|            update_version_file(vpath, sha, len(apps), total_bytes)
#|            vnote = ", version.txt updated (ia_sha256 %s...)" % sha[:12]
#|        else:
#|            vnote = ", no version.txt at %s (the console then fetches catalog.json at every start)" % vpath
#|
#|    narch = sum(1 for a in apps if a["mode"] == "archive")
#|    nfx = sum(1 for a in apps if a.get("fatx_renames"))
#|    print("Wrote %s (%d app%s: %d archive, %d folder; %s, %s)%s; manifests: %d written, %d unchanged, %d removed%s." % (
#|        cpath, len(apps), "" if len(apps) == 1 else "s", narch, len(apps) - narch, human(total_bytes),
#|        human(len(ctext.encode("utf-8"))), "" if cat_changed else " - unchanged", changed, len(manifests) - changed, stale, vnote))
#|    if skipped:
#|        print("Left out: " + ", ".join("%d %s" % (n, w) for w, n in sorted(skipped.items(), key=lambda x: -x[1])) + ".")
#|    if nfx:
#|        print("%d app%s have names longer than 42 characters or characters FATX doesn't take: the console shortens them as it saves." % (nfx, "" if nfx == 1 else "s"))
#|    for n in notes[:20]:
#|        print("  note: " + n)
#|    if len(notes) > 20:
#|        print("  ... and %d more notes" % (len(notes) - 20))
#|    print("Next: commit and push %s (catalog.json, manifests/%s). Consoles pick it up at their next start." % (
#|        out, ", version.txt" if vnote.startswith(", version.txt updated") else ""))
#|    return 0
#|
#|
#|def main(argv=None):
#|    ap = argparse.ArgumentParser(prog="build_ia_catalog.py",
#|                                 description="Artemis 360: a two-tier catalog of Internet Archive items (catalog.json + manifests/). Created by V\u00a3XN\u00d8IR.")
#|    ap.add_argument("identifiers", nargs="*", help="identifier or identifier:kind (kind: app, game, og)")
#|    ap.add_argument("-o", "--out", default="ia", help="output folder (default: ia)")
#|    ap.add_argument("--list", help="text file: one 'identifier [kind]' per line")
#|    ap.add_argument("--kind", default="app", help="kind for identifiers that don't name one (default: app)")
#|    ap.add_argument("--refresh", action="store_true", help="ask the Archive again instead of using .ia_meta_cache")
#|    ap.add_argument("--cache", help="metadata cache folder (default: <out>/.ia_meta_cache)")
#|    ap.add_argument("--cookies", help="cookies.txt (Netscape) for private items; sent to archive.org only, never written")
#|    ap.add_argument("--version-file", help="version.txt to update with ia_sha256 / ia_apps / ia_bytes")
#|    ap.add_argument("--id-prefix", default="", help="put this in front of every app id (e.g. ia-)")
#|    ap.add_argument("--include-derivatives", action="store_true", help="keep files the Archive derived")
#|    ap.add_argument("--keep-going", action="store_true", help="leave out an item that can't be read instead of stopping")
#|    ap.add_argument("--metadata-url", default="https://archive.org/metadata", help=argparse.SUPPRESS)
#|    ap.add_argument("--download-url", default="https://archive.org/download", help=argparse.SUPPRESS)
#|    args = ap.parse_args(argv)
#|    if args.id_prefix and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,9}", args.id_prefix):
#|        die("--id-prefix: up to 10 of a-z 0-9 . _ -")
#|    if args.kind not in KINDS:
#|        die("--kind: app, game or og")
#|    return build(args)
#|
#|
#|if __name__ == "__main__":
#|    sys.exit(main())
#@end build_ia_catalog.py

#@tool sync_releases.py version=1.2 sha256=e6890d1785be73e8ad26eaf7f9e0aa8aa79f40bba0e5fd5f222cebeb305cb7df lines=754
#|#!/usr/bin/env python3
#|"""
#|sync_releases.py - fill in the Artemis360-Catalog entries from your release files.
#|Python 3 standard library only. Created by V£XNØIR.
#|
#|    py sync_releases.py                 releases\\ -> size_bytes + sha256 in entries\\*.json
#|    py sync_releases.py --github        ... and VEXN0IR's latest GitHub releases -> archive_url,
#|                                        size_bytes (+ sha256 when GitHub gives the asset's digest)
#|    py sync_releases.py --checklist     the readiness table (sync_releases.bat runs it after build.bat)
#|
#|Run it in the Artemis360-Catalog folder (sync_releases.bat / sync_github.bat do), or give the
#|folder:  py sync_releases.py <folder>.
#|
#|releases\\ is a drop folder: put the exact files people will download there (.zip, .7z, .rar;
#|.json for a port's manifest). Each file is matched to one entry, in this order:
#|  1. the entry says so:            "_release": "PaPLoader_2.0.1.zip"  (or a pattern that keeps
#|                                    working across versions: "Kaos-Byte*-Peer-Pressure.zip")
#|  2. the entry's archive_url ends in that file name
#|  3. the file name is the entry's id   (paploader, PaPLoader_2.0.1.zip, PAPLOADER-v2.zip ...;
#|                                        case, - _ . and a trailing version don't matter)
#|  4. the file name is the entry's title
#|  5. the file name starts with the entry's id (when only one entry fits)
#|Only size_bytes and sha256 change (and package_type when it was another archive type); every
#|other field - description, featured_rank, changelog... - and the file's layout stay as they
#|are. A changed file is backed up to .sync_backup\\<time>\\ first. Hashes are kept in
#|.sync_cache.json, so a big file is hashed once until it changes.
#|
#|--github lists the public repositories of the owner (VEXN0IR unless you give another), reads
#|each one's latest release and matches its assets the same way ("_repo": "PaPLoader" in an entry
#|limits it to that repository; an archive_url already pointing at a release of a repository wins).
#|A "_repo" whose latest release has a single archive matches it whatever its name. Several files
#|that fit one entry equally and aren't versions of one another (a Peer Pressure and a Dashlaunch
#|build, a full package and an update) are never guessed: the entry needs a "_release".
#|It sets archive_url to the asset's download link and size_bytes to its size, and sha256 from the
#|asset's digest when GitHub has one (assets uploaded before mid-2025 may not: then drop the same
#|file in releases\\). Without a token GitHub allows 60 requests an hour; set GITHUB_TOKEN (or use
#|--token-file) for more. The token is only sent to the API, and never written anywhere.
#|
#|"_release" and "_repo" start with "_", so build_catalog.py leaves them out of catalog.json.
#|releases\\, .sync_backup\\ and .sync_cache.json are in .gitignore: the files themselves go in
#|GitHub Releases, not in the repository.
#|"""
#|import argparse, fnmatch, hashlib, json, os, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request
#|
#|VERSION = "1.2"
#|UA = "Artemis360-sync_releases/" + VERSION
#|ARCHIVES = (".zip", ".7z", ".rar")
#|ZERO = "0" * 64
#|VALUE = r'(?:"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null)'
#|PART = re.compile(r"^(.*)\.part0*(\d+)\.rar$", re.I)
#|VERSUFFIX = re.compile(r"[\s._-]*v?(\d+(?:[._]\d+)+)[a-z]?$|[\s._-]+v(\d+)$", re.I)
#|VERANY = re.compile(r"v?(\d+(?:[._]\d+)+)v?", re.I)      # a version anywhere: Kaos-Byte4.1.0v-Peer-Pressure
#|IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
#|
#|
#|def out(s=""):
#|    print(s)
#|    sys.stdout.flush()
#|
#|
#|def norm(s):
#|    return re.sub(r"[^a-z0-9]", "", (s or "").lower())
#|
#|
#|def split_name(name):
#|    """file name -> (normalised stem, version tuple or None, RAR volume number or 0)"""
#|    n = os.path.basename(name)
#|    vol = 0
#|    m = PART.match(n)
#|    if m:
#|        n, vol = m.group(1), int(m.group(2))
#|    else:
#|        n = os.path.splitext(n)[0]
#|    ver = None
#|    m = VERSUFFIX.search(n)
#|    if m and m.start() > 0:
#|        digits = m.group(1) or m.group(2)
#|        ver = tuple(int(x) for x in re.split(r"[._]", digits))
#|        n = n[:m.start()]
#|    else:
#|        m = VERANY.search(n)
#|        if m and m.start() > 0:
#|            ver = tuple(int(x) for x in re.split(r"[._]", m.group(1)))
#|    return norm(n), ver, vol
#|
#|
#|def base_key(name):
#|    """the name without its version and extension: two files with the same key are versions of one file"""
#|    n = os.path.basename(name)
#|    m = PART.match(n)
#|    n = m.group(1) if m else os.path.splitext(n)[0]
#|    return norm(VERANY.sub("", n))
#|
#|
#|def url_file(u):
#|    try:
#|        return urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(u).path))
#|    except ValueError:
#|        return ""
#|
#|
#|def gh_repo_of(u, owner):
#|    """'https://github.com/OWNER/REPO/releases/download/TAG/NAME' -> REPO (lower) or None"""
#|    try:
#|        p = urllib.parse.urlsplit(u)
#|    except ValueError:
#|        return None
#|    parts = [x for x in p.path.split("/") if x]
#|    if p.netloc.lower() == "github.com" and len(parts) >= 6 and parts[2:4] == ["releases", "download"] and parts[0].lower() == owner.lower():
#|        return parts[1].lower()
#|    return None
#|
#|
#|# ------------------------------------------------------------------ entries
#|class Entry:
#|    def __init__(self, path):
#|        self.path = path
#|        self.fname = os.path.basename(path)
#|        with open(path, "rb") as f:
#|            raw = f.read()
#|        self.bom = raw.startswith(b"\xef\xbb\xbf")
#|        self.text = raw.decode("utf-8-sig")
#|        self.obj = json.loads(self.text)
#|        if not isinstance(self.obj, dict):
#|            raise ValueError("not one JSON object {...}")
#|        self.id = str(self.obj.get("id") or os.path.splitext(self.fname)[0]).lower()
#|        self.updates = {}
#|        self.notes = []
#|
#|    def get(self, k, d=None):
#|        return self.updates.get(k, self.obj.get(k, d))
#|
#|    def set(self, k, v):
#|        if self.obj.get(k) != v or k not in self.obj:
#|            self.updates[k] = v
#|        elif k in self.updates:
#|            del self.updates[k]
#|
#|
#|ANCHOR = {"package_type": ("section", "kind"), "archive_url": ("package_type",), "size_bytes": ("archive_parts", "archive_url"),
#|          "sha256": ("size_bytes", "archive_url")}
#|
#|
#|def edit_text(e):
#|    """the entry's text with e.updates applied: values replaced where they are (the rest untouched);
#|    a key that isn't there yet means writing the object again, keys in their order"""
#|    want = dict(e.obj)
#|    want.update(e.updates)
#|    new, ok = e.text, True
#|    for k, v in e.updates.items():
#|        if k not in e.obj:
#|            ok = False
#|            break
#|        pat = re.compile(r'("%s"\s*:\s*)%s' % (re.escape(k), VALUE))
#|        ms = list(pat.finditer(new))
#|        if len(ms) != 1:
#|            ok = False
#|            break
#|        new = new[:ms[0].start()] + ms[0].group(1) + json.dumps(v, ensure_ascii=False) + new[ms[0].end():]
#|    if ok:
#|        try:
#|            ok = json.loads(new) == want
#|        except ValueError:
#|            ok = False
#|    if ok:
#|        return new
#|    res = {}
#|    missing = [k for k in e.updates if k not in e.obj]
#|    present = set(e.obj) | set(missing)
#|    after = {}                                    # a new key goes right after its first anchor that's there
#|    for m in missing:
#|        a = next((x for x in ANCHOR.get(m, ()) if x in present and x != m), None)
#|        after.setdefault(a, []).append(m)
#|
#|    def emit(k):
#|        res[k] = e.updates.get(k, e.obj.get(k))
#|        for m in after.get(k, []):
#|            emit(m)
#|    for k in e.obj:
#|        emit(k)
#|    for m in after.get(None, []):
#|        emit(m)
#|    nl = "\r\n" if "\r\n" in e.text else "\n"
#|    return json.dumps(res, indent=2, ensure_ascii=False).replace("\n", nl) + nl
#|
#|
#|def load_entries(repo):
#|    ed = os.path.join(repo, "entries")
#|    es, bad = [], 0
#|    names = sorted(os.listdir(ed))
#|    td = os.path.join(ed, "title_updates")            # 1.2: what pull_tus.bat / pull_all_tus.bat write
#|    if os.path.isdir(td):
#|        names += sorted(os.path.join("title_updates", n) for n in os.listdir(td))
#|    for n in names:
#|        if not n.lower().endswith(".json"):
#|            continue
#|        try:
#|            es.append(Entry(os.path.join(ed, n)))
#|        except (OSError, ValueError) as x:
#|            out("  entries\\%s: can't be read - %s (left alone; build.bat will say more)" % (n, x))
#|            bad += 1
#|    return es, bad
#|
#|
#|# ------------------------------------------------------------------ matching
#|def match_levels(it, e, owner="VEXN0IR"):
#|    """how well a file / asset fits an entry: 1 best .. 5, or None"""
#|    name, repo = it["name"], it.get("repo")
#|    rhint = e.get("_repo")
#|    rhint = rhint.strip().lower() if isinstance(rhint, str) and rhint.strip() else None
#|    if repo and rhint and rhint != repo.lower():
#|        return None
#|    hint = e.get("_release")
#|    if isinstance(hint, str) and hint.strip():          # exact, or a pattern: "Kaos-Byte*-Peer-Pressure.zip"
#|        h = hint.strip().lower()
#|        return (1, "_release") if (fnmatch.fnmatchcase(name.lower(), h) if any(c in h for c in "*?[") else h == name.lower()) else None
#|    ext = os.path.splitext(name)[1].lower()
#|    if ext == ".json" and e.get("package_type") != "port":
#|        return None
#|    if bool(it.get("tu")) != is_raw_tu(e):        # 0.5.1: title update files only for raw_tu entries, and the other way round
#|        return None
#|    au = e.get("archive_url") or ""
#|    if url_file(au).lower() == name.lower() and (not repo or gh_repo_of(au, owner) in (None, repo.lower())):
#|        return (2, "archive_url")
#|    stem, _, _ = split_name(name)
#|    if repo and gh_repo_of(au, owner) == repo.lower() and stem and stem == split_name(url_file(au))[0]:
#|        return (2, "archive_url")                 # the same file, a newer version, in the same repository
#|    tu = it.get("tu")
#|    if tu:                                        # the file's header names the game and, mostly, the update
#|        num = None
#|        m = re.search(r"(\d{1,4})", str(e.get("version") or ""))
#|        if m:
#|            num = int(m.group(1))
#|        tid, media = str(e.get("title_id") or "").upper(), str(e.get("media_id") or "").upper()
#|        if tid == tu["tid"] and num and tu["num"] == num and (not media or media == tu["media"]):
#|            return (3, "title ID + TU number")
#|        return None
#|    if not stem:
#|        return None
#|    if stem == norm(e.id):
#|        return (3, "id")
#|    if repo and rhint and it.get("repo_assets") == 1:
#|        return (3, "_repo")                       # "_repo" names it, and its release has this one file
#|    if stem == norm(e.get("title")):
#|        return (4, "title")
#|    if len(norm(e.id)) >= 4 and stem.startswith(norm(e.id)):
#|        return (5, "id prefix")
#|    return None
#|
#|
#|def assign(items, entries, describe):
#|    """items: dicts with 'name' (and 'repo', 'version', 'mtime'); -> {entry: item}, report lines"""
#|    best = {}                                     # entry -> [(level, item)]
#|    lines = []
#|    for it in items:
#|        lv = [(match_levels(it, e), e) for e in entries]
#|        lv = [(l, e) for l, e in lv if l]
#|        hows = {id(e): l[1] for l, e in lv}
#|        lv = [(l[0], e) for l, e in lv]
#|        if not lv:
#|            lines.append(("none", it, None, "no entry fits - name it after the entry's id, or put \"_release\": \"%s\" in its entry" % it["name"]))
#|            continue
#|        top = min(l for l, _ in lv)
#|        hits = [e for l, e in lv if l == top]
#|        if len(hits) > 1:
#|            if it.get("repo"):                    # an asset: the entry named like the repository wins
#|                hr = [e for e in hits if norm(e.id) == norm(it["repo"]) or norm(e.get("title")) == norm(it["repo"])]
#|                if len(hr) == 1:
#|                    hits = hr
#|            if len(hits) > 1:
#|                lines.append(("ambiguous", it, None, "fits %s equally - add \"_release\": \"%s\" to the right one" % (", ".join(e.id for e in hits), it["name"])))
#|                continue
#|        it = dict(it, how=hows[id(hits[0])])
#|        best.setdefault(hits[0], []).append((top, it))
#|    chosen = {}
#|    for e, cands in best.items():
#|        cands.sort(key=lambda c: (c[0], tuple(-x for x in (c[1].get("version") or ())), -c[1].get("mtime", 0)))
#|        top = [c for c in cands if c[0] == cands[0][0]]
#|        if len({base_key(c[1]["name"]) for c in top}) > 1:   # different files, not versions of one file: ask
#|            names = ", ".join(c[1]["name"] for c in top)
#|            lines.append(("ambiguous", top[0][1], e, "%d files fit %s equally (%s) - put \"_release\": \"<the one the store should offer>\" in entries\\%s "
#|                          "(a * pattern like \"Name*-Peer-Pressure.zip\" keeps working when the version changes)" % (len(top), e.id, names, e.fname)))
#|            continue
#|        chosen[e] = cands[0]
#|        for lvl, it in cands[1:]:
#|            lines.append(("skipped", it, e, "%s also fits %s - using %s (newer); move the old one out" % (describe(it), e.id, describe(cands[0][1]))))
#|    return chosen, lines
#|
#|
#|# ------------------------------------------------------------------ local files
#|def sha256_cached(path, cache):
#|    st = os.stat(path)
#|    key = "%s|%d|%d" % (os.path.basename(path), st.st_size, int(st.st_mtime))
#|    h = cache.get("hashes", {}).get(key)
#|    if h:
#|        return h, True
#|    d = hashlib.sha256()
#|    done, last = 0, time.time()
#|    with open(path, "rb") as f:
#|        for b in iter(lambda: f.read(4 << 20), b""):
#|            d.update(b)
#|            done += len(b)
#|            if st.st_size > (256 << 20) and time.time() - last > 2:
#|                out("      hashing %s: %d%%" % (os.path.basename(path), done * 100 // st.st_size))
#|                last = time.time()
#|    h = d.hexdigest()
#|    cache.setdefault("hashes", {})[key] = h
#|    return h, False
#|
#|
#|def tu_file_header(path):
#|    """0.5.1: a bare title update (STFS LIVE/PIRS, content type 000B0000) -> {tid, media, num} or None"""
#|    try:
#|        with open(path, "rb") as f:
#|            b = f.read(0x491)
#|    except OSError:
#|        return None
#|    if len(b) < 0x491 or b[:4] not in (b"LIVE", b"PIRS") or int.from_bytes(b[0x344:0x348], "big") != 0x000B0000:
#|        return None
#|    name = b[0x411:0x491].decode("utf-16-be", "replace").split("\x00", 1)[0]
#|    m = re.search(r"(?i)(?:title update|\btu)\s*#?\s*(\d{1,4})\b", name)
#|    return {"tid": "%08X" % int.from_bytes(b[0x360:0x364], "big"), "media": "%08X" % int.from_bytes(b[0x354:0x358], "big"),
#|            "num": int(m.group(1)) if m else None}
#|
#|
#|def is_raw_tu(e):
#|    pt = e.get("package_type")
#|    return pt in ("raw_tu", "title_update") or (pt == "raw" and e.get("kind") == "title_update")
#|
#|
#|def scan_releases(repo):
#|    rd = os.path.join(repo, "releases")
#|    items, extra = [], []
#|    if not os.path.isdir(rd):
#|        return items, extra, False
#|    for root, dirs, files in os.walk(rd):
#|        dirs[:] = [d for d in dirs if not d.startswith(".")]
#|        for n in sorted(files):
#|            x = os.path.splitext(n)[1].lower()
#|            p = os.path.join(root, n)
#|            if x not in ARCHIVES and x != ".json":
#|                tu = tu_file_header(p)            # 0.5.1: bare title update files (tu18.bin, tu00000012_00000000, TU_...)
#|                if tu:
#|                    items.append({"name": n, "path": p, "size": os.path.getsize(p), "version": None, "mtime": os.path.getmtime(p), "vol": 0, "tu": tu})
#|                continue
#|            stem, ver, vol = split_name(n)
#|            if vol > 1:
#|                extra.append(n)
#|                continue
#|            items.append({"name": n, "path": p, "size": os.path.getsize(p), "version": ver, "mtime": os.path.getmtime(p), "vol": vol})
#|    return items, extra, True
#|
#|
#|def sync_local(repo, entries, cache, report):
#|    prev = cache.get("last_sync", {})
#|    items, extra, have = scan_releases(repo)
#|    if not have:
#|        os.makedirs(os.path.join(repo, "releases"), exist_ok=True)
#|        out("releases\\ didn't exist - made it. Drop your release files (.zip, .7z, .rar, or a bare title update) in it.")
#|        return
#|    out("releases\\: %d file%s" % (len(items), "" if len(items) == 1 else "s"))
#|    chosen, lines = assign(items, entries, lambda it: it["name"])
#|    for kind, it, e, msg in lines:
#|        out("  %-30s %s" % ((e.id if kind == "ambiguous" and e is not None else it["name"]), msg))
#|    for n in extra:
#|        out("  %-30s an extra RAR volume - the store downloads one file per item; upload the set as one archive" % n)
#|    for e, (lvl, it) in sorted(chosen.items(), key=lambda c: c[0].id):
#|        link = url_file(e.get("archive_url") or "")
#|        if prev.get(e.id, {}).get("url_from") == "github" and link and link.lower() != it["name"].lower():
#|            out("  %-30s -> %-16s skipped: its link (from GitHub) is %s, a different file - upload this one, or move it out" % (it["name"], e.id, link))
#|            continue
#|        sha, cached = sha256_cached(it["path"], cache)
#|        e.set("size_bytes", it["size"])
#|        e.set("sha256", sha)
#|        x = os.path.splitext(it["name"])[1].lower()
#|        pt = e.get("package_type")
#|        if x in ARCHIVES and pt in ("zip", "7z", "rar") and pt != x[1:]:
#|            e.set("package_type", x[1:])
#|            e.notes.append("package_type %s -> %s (the file is %s)" % (pt, x[1:], x))
#|        elif x in ARCHIVES and pt in ("god", "iso", "raw", "port"):
#|            e.notes.append("package_type is %s but the file is %s - check it" % (pt, x))
#|        if it["vol"] == 1:
#|            e.notes.append("%s is volume 1 of a RAR set: the store downloads archive_url only" % it["name"])
#|        if it.get("tu") and str(e.get("title_id") or "").upper() != it["tu"]["tid"]:
#|            e.notes.append("the file is a title update for %s, the entry says %s" % (it["tu"]["tid"], e.get("title_id")))
#|        if it.get("version") and e.get("version") and ".".join(map(str, it["version"])) != str(e.get("version")).lstrip("vV"):
#|            e.notes.append("the file says version %s, the entry says %s" % (".".join(map(str, it["version"])), e.get("version")))
#|        how = it["how"]
#|        report.setdefault(e.id, {})["sha_from"] = "file"
#|        report[e.id]["size_from"] = "file"
#|        report[e.id]["file"] = it["name"]
#|        out("  %-30s -> %-16s (by %s) %s bytes, sha256 %s...%s" % (it["name"], e.id, how, format(it["size"], ","), sha[:12], " (cached)" if cached else ""))
#|
#|
#|# ------------------------------------------------------------------ GitHub
#|class GitHub:
#|    def __init__(self, base, token, timeout):
#|        self.base = base.rstrip("/")
#|        self.host = urllib.parse.urlsplit(self.base).netloc.lower()
#|        self.token = token
#|        self.timeout = timeout
#|        self.calls = 0
#|
#|    def get(self, path):
#|        url = path if path.startswith("http") else self.base + path
#|        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": UA}
#|        if self.token and urllib.parse.urlsplit(url).netloc.lower() == self.host:   # the token goes to the API only
#|            h["Authorization"] = "Bearer " + self.token
#|        self.calls += 1
#|        req = urllib.request.Request(url, headers=h)
#|        try:
#|            with urllib.request.urlopen(req, timeout=self.timeout) as r:
#|                return r.status, json.loads(r.read().decode("utf-8") or "null"), r.headers
#|        except urllib.error.HTTPError as x:
#|            try:
#|                body = json.loads(x.read().decode("utf-8") or "null")
#|            except ValueError:
#|                body = None
#|            return x.code, body, x.headers
#|
#|
#|def gh_assets(args, report):
#|    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
#|    if args.token_file:
#|        with open(args.token_file, encoding="utf-8") as f:
#|            token = f.read().strip()
#|    gh = GitHub(args.api_base, token, args.timeout)
#|    owner = args.github
#|    repos = []
#|    if args.repos:
#|        repos = [r.strip() for r in args.repos.split(",") if r.strip()]
#|    else:
#|        page = 1
#|        while True:
#|            st, body, hd = gh.get("/users/%s/repos?per_page=100&type=owner&sort=pushed&page=%d" % (urllib.parse.quote(owner), page))
#|            if st != 200:
#|                gh_fail(st, body, hd, "listing %s's repositories" % owner)
#|                return [], gh
#|            for r in body or []:
#|                if r.get("fork") and not args.include_forks:
#|                    continue
#|                repos.append(r["name"])
#|            if len(body or []) < 100:
#|                break
#|            page += 1
#|    assets, with_rel = [], 0
#|    for r in repos:
#|        st, body, hd = gh.get("/repos/%s/%s/releases/latest" % (urllib.parse.quote(owner), urllib.parse.quote(r)))
#|        if st == 404:
#|            continue
#|        if st != 200:
#|            gh_fail(st, body, hd, "reading %s/%s's latest release" % (owner, r))
#|            if st in (401, 403, 429):
#|                break
#|            continue
#|        with_rel += 1
#|        mine = []
#|        for a in body.get("assets") or []:
#|            stem, ver, vol = split_name(a.get("name", ""))
#|            x = os.path.splitext(a.get("name", ""))[1].lower()
#|            if (x not in ARCHIVES and x != ".json") or vol > 1:
#|                continue
#|            d = a.get("digest") or ""
#|            mine.append({"name": a["name"], "repo": r, "tag": body.get("tag_name", ""), "url": a.get("browser_download_url", ""),
#|                         "size": a.get("size", 0), "sha": d[7:].lower() if d.lower().startswith("sha256:") and len(d) == 71 else None,
#|                         "version": ver, "mtime": 0, "vol": vol})
#|        for m in mine:
#|            m["repo_assets"] = len(mine)
#|        assets += mine
#|    out("GitHub %s: %d repositor%s, %d with a release, %d asset%s to match (%d API request%s%s)" % (
#|        owner, len(repos), "y" if len(repos) == 1 else "ies", with_rel, len(assets), "" if len(assets) == 1 else "s",
#|        gh.calls, "" if gh.calls == 1 else "s", ", with your token" if token else ""))
#|    return assets, gh
#|
#|
#|def gh_fail(st, body, hd, what):
#|    msg = (body or {}).get("message", "") if isinstance(body, dict) else ""
#|    if st in (403, 429) and hd is not None and hd.get("X-RateLimit-Remaining") == "0":
#|        reset = hd.get("X-RateLimit-Reset")
#|        when = time.strftime("%H:%M", time.localtime(int(reset))) if reset and reset.isdigit() else "later"
#|        out("  GitHub: the hourly limit is used up (60 requests without a token) - try again after %s, or set GITHUB_TOKEN" % when)
#|    elif st == 404:
#|        out("  GitHub: %s - not found (is the name right, and the repository public?)" % what)
#|    elif st == 401:
#|        out("  GitHub: the token was refused (401) - check GITHUB_TOKEN / --token-file")
#|    else:
#|        out("  GitHub: %s failed - HTTP %s %s" % (what, st, msg))
#|
#|
#|def sync_github(args, entries, report):
#|    try:
#|        assets, gh = gh_assets(args, report)
#|    except (urllib.error.URLError, OSError) as x:
#|        out("GitHub: can't reach %s (%s) - the entries keep their links" % (args.api_base, getattr(x, "reason", x)))
#|        return
#|    chosen, lines = assign(assets, entries, lambda it: "%s/%s" % (it["repo"], it["name"]))
#|    for kind, it, e, msg in lines:
#|        if kind == "ambiguous" and e is not None:
#|            out("  %-16s %s" % (e.id, msg))
#|        elif kind != "none" or args.verbose:
#|            out("  %-30s %s" % ("%s/%s" % (it["repo"], it["name"]), msg))
#|    for e, (lvl, a) in sorted(chosen.items(), key=lambda c: c[0].id):
#|        old_size, old_sha = e.get("size_bytes"), e.get("sha256")
#|        local = report.get(e.id, {}).get("sha_from") == "file"
#|        e.set("archive_url", a["url"])
#|        changed = ["archive_url"] if "archive_url" in e.updates else []
#|        if a["size"]:
#|            if local and old_size != a["size"]:
#|                e.notes.append("releases\\ has a %s-byte file, the GitHub asset is %s bytes - they aren't the same file" % (format(old_size, ","), format(a["size"], ",")))
#|            e.set("size_bytes", a["size"])
#|        if a["sha"]:
#|            if local and old_sha and old_sha != a["sha"]:
#|                e.notes.append("the GitHub asset's sha256 differs from the file in releases\\ - using GitHub's (that's what consoles download)")
#|            e.set("sha256", a["sha"])
#|            report.setdefault(e.id, {})["sha_from"] = "github"
#|        elif old_size != a["size"] and not (local and old_size == a["size"]):
#|            if old_sha and old_sha != ZERO:
#|                report.setdefault(e.id, {})["sha_stale"] = True
#|                e.notes.append("the asset's size changed and GitHub gives no digest for it - drop the file in releases\\ so its sha256 is right")
#|        report.setdefault(e.id, {})["url_from"] = "github"
#|        report[e.id]["release"] = "%s %s" % (a["repo"], a["tag"])
#|        for k in ("size_bytes", "sha256"):
#|            if k in e.updates:
#|                changed.append(k)
#|        if a.get("version") and e.get("version") and ".".join(map(str, a["version"])) != str(e.get("version")).lstrip("vV"):
#|            e.notes.append("the release is %s, the entry's version is %s" % (a["tag"] or ".".join(map(str, a["version"])), e.get("version")))
#|        how = a["how"]
#|        out("  %-16s <- %s %s  %s (by %s)%s" % (e.id, a["repo"], a["tag"], a["name"], how,
#|            ("  " + ", ".join(sorted(set(changed))) + (" (GitHub digest)" if a["sha"] and "sha256" in changed else "")) if changed else "  already up to date"))
#|
#|
#|# ------------------------------------------------------------------ writing
#|def write_changes(repo, entries, dry):
#|    changed = [e for e in entries if e.updates]
#|    if not changed:
#|        out("Entries: nothing to change.")
#|        return 0
#|    if dry:
#|        for e in changed:
#|            out("  would change entries\\%s: %s" % (e.fname, ", ".join("%s=%s" % (k, json.dumps(v)[:60]) for k, v in e.updates.items())))
#|        out("Dry run: %d entr%s would change; nothing written." % (len(changed), "y" if len(changed) == 1 else "ies"))
#|        return len(changed)
#|    stamp = time.strftime("%Y%m%d-%H%M%S")
#|    bdir = os.path.join(repo, ".sync_backup", stamp)
#|    os.makedirs(bdir, exist_ok=True)
#|    for e in changed:
#|        new = edit_text(e)
#|        json.loads(new)                          # never write something that doesn't parse
#|        shutil.copy2(e.path, os.path.join(bdir, e.fname))
#|        tmp = e.path + ".part"
#|        with open(tmp, "wb") as f:
#|            f.write((b"\xef\xbb\xbf" if e.bom else b"") + new.encode("utf-8"))
#|        os.replace(tmp, e.path)
#|    runs = sorted(d for d in os.listdir(os.path.join(repo, ".sync_backup")) if re.match(r"^\d{8}-\d{6}$", d))
#|    for d in runs[:-10]:                         # the last 10 runs are enough
#|        shutil.rmtree(os.path.join(repo, ".sync_backup", d), ignore_errors=True)
#|    out("Entries: %d updated (%s) - the old files are in .sync_backup\\%s" % (len(changed), ", ".join(e.id for e in changed), stamp))
#|    return len(changed)
#|
#|
#|GITIGNORE = ("# Artemis360-Catalog: the release files go in GitHub Releases, not in the repository\nreleases/\n.sync_backup/\n.sync_cache.json\n"
#|             ".unity_cache.json\n.art_cache.json\nraw_art/titles/\n*.part\n")
#|
#|
#|def ensure_gitignore(repo):
#|    p = os.path.join(repo, ".gitignore")
#|    try:
#|        with open(p, encoding="utf-8") as f:
#|            have = f.read()
#|    except OSError:
#|        have = ""
#|    need = [l for l in ("releases/", ".sync_backup/", ".sync_cache.json", ".unity_cache.json", ".art_cache.json", "raw_art/titles/")
#|            if l not in have.split()]
#|    if need:
#|        with open(p, "a", encoding="utf-8", newline="\n") as f:
#|            f.write(("" if not have or have.endswith("\n") else "\n") + (GITIGNORE if not have else "\n".join(need) + "\n"))
#|
#|
#|# ------------------------------------------------------------------ the checklist
#|def checklist(repo, report, build_result):
#|    es, bad = load_entries(repo)
#|    raw = os.path.join(repo, "raw_art")
#|    rawn = [n.lower() for n in os.listdir(raw)] if os.path.isdir(raw) else []
#|    def pic(iid, words):
#|        return any(re.match(r"^%s[_-](%s)\d*\.(png|jpe?g|webp|bmp)$" % (re.escape(iid), words), n) for n in rawn)
#|    rows, ready = [], 0
#|    tu = {"all": 0, "ready": 0, "missing": []}
#|    try:                                          # what build.bat just made: covers a title update shares with its game
#|        with open(os.path.join(repo, "catalog.json"), encoding="utf-8") as f:
#|            built = {str(i.get("id")): i for i in (json.load(f).get("items") or []) if isinstance(i, dict)}
#|    except (OSError, ValueError, AttributeError):
#|        built = {}
#|    for e in es:
#|        r = report.get(e.id, {})
#|        au, sha, size = e.get("archive_url"), e.get("sha256"), e.get("size_bytes")
#|        u_ok = isinstance(au, str) and au.lower().startswith(("http://", "https://"))
#|        url = ("github" if r.get("url_from") == "github" else "ok") if u_ok else "MISSING"
#|        if u_ok and r.get("file") and r.get("sha_from") != "github" and url_file(au).lower() != r["file"].lower():
#|            url = "CHECK"                         # the hash is for a file the link doesn't point to
#|        sha1 = e.get("sha1")
#|        if (not isinstance(sha, str) or not re.match(r"^[0-9a-fA-F]{64}$", sha)) and isinstance(sha1, str) and \
#|                re.match(r"^[0-9a-fA-F]{40}$", sha1) and sha1.strip("0"):
#|            sh = "sha1"                           # 0.5.1: title updates from XboxUnity come with a SHA-1
#|        elif not isinstance(sha, str) or not re.match(r"^[0-9a-fA-F]{64}$", sha):
#|            sh = "MISSING"
#|        elif sha == ZERO:
#|            sh = "zeros"
#|        elif r.get("sha_stale"):
#|            sh = "STALE"
#|        else:
#|            sh = "ok"
#|        shared = str((built.get(e.id) or {}).get("boxart_url") or "")
#|        if pic(e.id, "cover|boxart|box") or e.get("boxart_url"):
#|            cov = "ok"                            # yours, or fetched from XboxUnity into raw_art
#|        elif shared.startswith("art/") and shared != "art/%s_cover.jpg" % e.id and os.path.exists(os.path.join(repo, shared)):
#|            cov = "ok"                            # 0.5.1: a title update showing its game's cover
#|        elif os.path.exists(os.path.join(repo, "art", e.id + "_cover.jpg")):
#|            cov = "placeholder"                   # build_catalog.py made a Night Hunt one
#|        else:
#|            cov = "MISSING"
#|        extras = []
#|        if pic(e.id, "banner|hero"):
#|            extras.append("banner")
#|        shots = sum(1 for n in rawn if re.match(r"^%s[_-](shot|screenshot)\d*\." % re.escape(e.id), n))
#|        if shots:
#|            extras.append("%d shot%s" % (shots, "" if shots == 1 else "s"))
#|        if not size:
#|            extras.append("no size")
#|        ok = url in ("ok", "github") and sh in ("ok", "sha1") and cov in ("ok", "placeholder")
#|        need = []
#|        if url == "MISSING":
#|            need.append("archive_url (upload it, then sync_github.bat)")
#|        elif url == "CHECK":
#|            need.append("archive_url points to %s, but the hashed file is %s - upload it, then sync_github.bat" % (url_file(au), r["file"]))
#|        if sh == "MISSING" and e.get("_unity") is not None:
#|            need.append("a hash - run pull_tus.bat --verify-tus all")
#|        elif sh not in ("ok", "sha1"):
#|            need.append({"zeros": "a real sha256 (placeholder zeros)", "STALE": "a new sha256 (the file changed)"}.get(sh, "sha256") + " - drop the file in releases\\")
#|        if cov == "MISSING":
#|            need.append("raw_art\\%s_cover.png (or run build.bat for a placeholder)" % e.id)
#|        if e.get("_unity") is not None:           # 1.2: pulled title updates are summed up in one line, not listed
#|            tu["all"] += 1
#|            tu["ready"] += ok
#|            if not ok:
#|                tu["missing"].append((e.id, "; ".join(need)))
#|            continue
#|        ready += ok
#|        rows.append((ok, e.id, str(e.get("title") or "")[:26], url, sh, cov, ", ".join(extras), "; ".join(need)))
#|    iw = max([15] + [min(34, len(r[1])) for r in rows] + [min(34, len(m[0])) for m in tu["missing"][:10]])
#|    out("")
#|    out("READINESS CHECKLIST  (ready = download link + SHA-256 (or a title update's SHA-1) + cover art; a placeholder cover counts)")
#|    out("  %-*s %-26s %-8s %-8s %-11s %s" % (iw, "ENTRY", "TITLE", "URL", "SHA-256", "COVER", "EXTRAS"))
#|    out("  " + "-" * (77 + iw))
#|    for ok, iid, title, url, sh, cov, extras, need in sorted(rows, key=lambda r: (not r[0], r[1])):
#|        out("  %-*s %-26s %-8s %-8s %-11s %s" % (iw, iid[:iw], title, url, sh, cov, extras))
#|    out("  " + "-" * (77 + iw))
#|    ph = sum(1 for r in rows if r[0] and r[5] == "placeholder")
#|    out("  Ready: %d of %d%s" % (ready, len(rows), " (%d with a placeholder cover - put a real one in raw_art\\ any time)" % ph if ph else ""))
#|    if tu["all"]:
#|        out("  Title updates from XboxUnity (entries\\title_updates): %s of %s ready" % (format(tu["ready"], ","), format(tu["all"], ",")))
#|    missing = [r for r in rows if not r[0]]
#|    if missing or tu["missing"]:
#|        out("")
#|        out("STILL MISSING")
#|        for ok, iid, title, url, sh, cov, extras, need in sorted(missing, key=lambda r: r[1]):
#|            out("  %-*s %s" % (iw, iid[:iw], need))
#|        for iid, need in sorted(tu["missing"])[:10]:
#|            out("  %-*s %s" % (iw, iid[:iw], need))
#|        if len(tu["missing"]) > 10:
#|            out("  ... and %d more title updates" % (len(tu["missing"]) - 10))
#|    if bad:
#|        out("  (%d entr%s couldn't be read - see above)" % (bad, "y" if bad == 1 else "ies"))
#|    if build_result is not None:
#|        out("")
#|        out("build.bat: " + ("catalog.json, art_pack.zip and version.txt are up to date - commit and push the folder."
#|                             if build_result == 0 else "stopped - catalog.json wasn't updated. Fix the entries it named and run this again."))
#|    return ready + tu["ready"], len(rows) + tu["all"]
#|
#|
#|# ------------------------------------------------------------------ main
#|def main():
#|    ap = argparse.ArgumentParser(description="Fill in Artemis360-Catalog entries from releases\\ (and GitHub releases), then check what's ready.")
#|    ap.add_argument("repo", nargs="?", help="the Artemis360-Catalog folder (default: this script's folder if it has entries\\, else the current folder)")
#|    ap.add_argument("--github", nargs="?", const="VEXN0IR", metavar="OWNER", help="also read OWNER's latest GitHub releases (default VEXN0IR)")
#|    ap.add_argument("--repos", help="with --github: only these repositories (comma-separated)")
#|    ap.add_argument("--include-forks", action="store_true", help="with --github: forks too")
#|    ap.add_argument("--token-file", help="with --github: a file holding a GitHub token (or set GITHUB_TOKEN); never written anywhere")
#|    ap.add_argument("--api-base", default="https://api.github.com", help=argparse.SUPPRESS)
#|    ap.add_argument("--no-local", action="store_true", help="skip releases\\ (GitHub only)")
#|    ap.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
#|    ap.add_argument("--checklist", action="store_true", help="only print the readiness checklist")
#|    ap.add_argument("--build-result", type=int, help=argparse.SUPPRESS)
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("-v", "--verbose", action="store_true")
#|    a = ap.parse_args()
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    here = os.path.dirname(os.path.abspath(__file__))
#|    repo = a.repo or (here if os.path.isdir(os.path.join(here, "entries")) else os.getcwd())
#|    if not os.path.isdir(os.path.join(repo, "entries")):
#|        out("No entries folder in %s - run this in the Artemis360-Catalog folder." % repo)
#|        return 1
#|    cpath = os.path.join(repo, ".sync_cache.json")
#|    try:
#|        with open(cpath, encoding="utf-8") as f:
#|            cache = json.load(f)
#|    except (OSError, ValueError):
#|        cache = {}
#|    if a.checklist:
#|        checklist(repo, cache.get("last_sync", {}), a.build_result)
#|        return 0
#|    out("sync_releases %s - created by V\u00a3XN\u00d8IR" % VERSION)
#|    entries, bad = load_entries(repo)
#|    out("entries\\: %d" % len(entries))
#|    report = {}
#|    # store 0.5.1: title updates pulled from XboxUnity (pull_tus.bat) aren't your releases - never matched here
#|    mine = [e for e in entries if e.get("_unity") is None]
#|    if len(mine) != len(entries):
#|        out("  (%d title update entr%s from XboxUnity left as they are)" % (len(entries) - len(mine), "y" if len(entries) - len(mine) == 1 else "ies"))
#|    if not a.no_local:
#|        sync_local(repo, mine, cache, report)
#|    if a.github:
#|        sync_github(a, mine, report)
#|    for e in entries:                           # after both passes: does the link point at the hashed file?
#|        f = report.get(e.id, {}).get("file")
#|        if f and report[e.id].get("sha_from") == "file" and url_file(e.get("archive_url") or "").lower() != f.lower():
#|            e.notes.append("archive_url ends in %s, not %s - upload it under that name, or run sync_github.bat after uploading" % (url_file(e.get("archive_url") or "") or "nothing", f))
#|        for n in e.notes:
#|            out("      note (%s): %s" % (e.id, n))
#|    write_changes(repo, entries, a.dry_run)
#|    if not a.dry_run:
#|        prev = cache.get("last_sync", {})
#|        for iid, r in report.items():          # what this run learnt; GitHub's say stays until it's run again
#|            keep = {k: v for k, v in prev.get(iid, {}).items() if k in ("url_from", "release", "file", "sha_from")}
#|            if a.github and "url_from" not in r:
#|                keep.pop("url_from", None)
#|            keep.update(r)
#|            prev[iid] = keep
#|        for e in entries:                       # a hash from a file or a digest isn't stale any more
#|            if report.get(e.id, {}).get("sha_from") and prev.get(e.id, {}).get("sha_stale") and not report[e.id].get("sha_stale"):
#|                prev[e.id].pop("sha_stale", None)
#|        cache["last_sync"] = prev
#|        tmp = cpath + ".part"
#|        with open(tmp, "w", encoding="utf-8") as f:
#|            json.dump(cache, f, indent=1)
#|        os.replace(tmp, cpath)
#|        ensure_gitignore(repo)
#|    return 1 if bad else 0
#|
#|
#|if __name__ == "__main__":
#|    sys.exit(main())
#@end sync_releases.py

#@tool import_sources.py version=1.4 sha256=331738b3aadc7559119549431243f6a51ddeb1dc82d2a74d4ad631610b1c0a59 lines=1507
#|#!/usr/bin/env python3
#|"""
#|import_sources.py - turn up to 12 of your own HTTP(S) storage links into Artemis 360
#|catalog entries. Python 3 standard library only. Created by V£XNØIR.
#|
#|    py import_sources.py                 (asks for the links, then a few questions)
#|    import_sources.bat                   (the same, from the catalog folder)
#|
#|Paste 1 to 12 links, one per line, and finish with a blank line. Each link can be:
#|
#|  a) a direct file: .zip, .7z, .rar (x.part1.rar finds its other volumes), or a raw
#|     Xbox package - one LIVE/PIRS file with no .data folder (no extension, or .pirs /
#|     .live / .con / .stfs): a title update, or (1.3) an Arcade game, a demo or any
#|     other content that goes to Content\\0000000000000000\\<title ID>\\<type>;
#|  b) a folder page from an HTTP server (Apache, nginx, lighttpd, IIS "index of"
#|     pages, or nginx's JSON listing): the .zip/.7z/.rar/package files in it;
#|  c) an item metadata link that answers JSON with a "files" list:
#|     https://host/metadata/<id> (a https://host/details/<id> link is read from
#|     https://host/metadata/<id>); each file becomes https://host/download/<id>/<name>.
#|
#|Files that aren't .zip/.7z/.rar or Xbox packages are left out, and so are index and
#|system files (_meta.xml, _files.xml, *.sqlite, thumbnails, .torrent ...). A link that
#|holds several files lets you keep only some (by words in the name or by type), then
#|you pick the section (360, original_xbox, homebrew, ports, patches) and kind.
#|
#|Logins: nothing here signs in, and no login, cookie or token is ever written. A link
#|that answers 401/403, sends you to a sign-in page, gives a sign-in page instead of the
#|file, or is marked restricted in its metadata gets "requires_auth": true (the lock
#|badge); the console uses the login in Hdd1:\\Artemis360\\auth.cfg. Tokens in a link
#|(?token=, signatures, keys ...) are taken out of it, and user:password@ is refused.
#|
#|Writes user_sources.json (your entries). 1.2: .gitignore isn't changed any more, so the
#|file (and local_catalog/) can sit in the catalog folder and be tracked like the rest.
#|
#|One-file packages (1.3): the header gives the title ID, content type and name. Title updates
#|(000B0000) become raw_tu entries as before; add-ons (DLC, themes, gamer pictures, avatar
#|items) still go in dlc.json (build_dlc.bat); an SVOD (GOD-style) header without its .data
#|folder, a saved game or profile, a damaged header and CON packages are left out with the
#|reason; every other one becomes a "raw" entry the store installs into Content by its header.
#|
#|Games on Demand games kept as one file (1.4): an SVOD header of type 00007000 (or 00005000)
#|with all of its data parts right behind it - the file's size is the header's 0xB000 bytes plus
#|the parts' total size in the header - becomes a "raw" entry too (section xbox360 / og_xbox):
#|the store splits it into <name> + <name>.data\\Data0000, Data0001 ... as it downloads, also past
#|4 GB. Left out with the reason: an STFS package of a GOD type (a GOD game is SVOD, it can't be
#|split), and any other one-file package over 4 GB (FATX can't hold one file that big).
#|
#|Links (1.4): every archive_url / archive_parts link written to user_sources.json is UTF-8
#|percent-encoded - spaces, accents and other non-ASCII letters (Viva Pi\u00f1ata, Japanese
#|titles ...) become %XX, a %XX already in the link stays as it is (never %25XX), the ://, /,
#|:, ?, & and = delimiters stay, and an international host name gets its xn-- form.
#|
#|SHA-256 (1.2): optional for every section, ports and patches included. A SHA256SUMS /
#|sha256sums.txt listing or a <file>.sha256 next to a file is still read; otherwise the
#|entry has no sha256 and the console doesn't check that download. --hash downloads and
#|hashes ports and patches that have none (never asked).
#|
#|Adding to it (1.1): run it again and paste only what you forgot - everything already in
#|user_sources.json stays as it is and isn't checked again. It lists the links you added
#|before; paste one of them again (or type  again  to go through all of them) and you only
#|see the files from it that aren't in your list yet. --recheck checks those again too
#|(sizes, logins) and updates their entries (ids and your own edits kept).
#|
#|Then:
#|
#|    py build_catalog.py local .          (build_local.bat)
#|
#|builds local_catalog\\Artemis360\\catalog.json = your published catalog + these
#|entries, for the USB copy (Usb0:\\Artemis360\\catalog.json). build_local.bat --out .
#|puts them straight into the catalog folder's own catalog.json (and version.txt).
#|"""
#|import argparse, concurrent.futures, hashlib, html.parser, importlib.util, json, os, re, shutil, ssl, sys, \
#|    threading, time, unicodedata, urllib.error, urllib.parse, urllib.request
#|
#|VERSION = "1.4"
#|UA = "Artemis360-import_sources/" + VERSION
#|SCHEMA = "artemis.user_sources/1"
#|MAX_LINKS = 12
#|MAX_FILES = 2000                 # entries one run may add
#|MAX_PAGES = 64                   # folder pages read for one link (with subfolders)
#|PAGE_CAP = 8 << 20               # biggest folder page read
#|META_CAP = 32 << 20              # biggest metadata answer read
#|SUMS_CAP = 8 << 20
#|STFS_HDR = 0x491                 # enough of an STFS header for title ID, media ID, base version and name
#|ID_PREFIX = "my-"                # your entries never clash with the published catalog's ids
#|WORKERS = 4
#|
#|# (answer, label, section written, kind) - sections as build_catalog.py's LIVE_FIELDS knows them
#|SECTIONS = [
#|    ("360", "Xbox 360", "xbox360", "game"),
#|    ("original_xbox", "Original Xbox", "og_xbox", "game"),
#|    ("homebrew", "Homebrew", "homebrew", "homebrew"),
#|    ("ports", "Ports", "ports", "port"),
#|    ("patches", "Patches", None, "patch"),          # a patch is kind patch in the 360 or Original Xbox section
#|]
#|SECTION_ALIAS = {"1": "360", "360": "360", "xbox360": "360", "xbox_360": "360", "x360": "360",
#|                 "2": "original_xbox", "original_xbox": "original_xbox", "og_xbox": "original_xbox", "og": "original_xbox",
#|                 "xbox1": "original_xbox", "xbox": "original_xbox", "classic": "original_xbox",
#|                 "3": "homebrew", "homebrew": "homebrew", "apps": "homebrew",
#|                 "4": "ports", "ports": "ports", "port": "ports",
#|                 "5": "patches", "patches": "patches", "patch": "patches"}
#|KINDS = ("game", "port", "patch", "homebrew", "title_update", "dlc")
#|
#|IGNORE_NAME = re.compile(r"(?:_meta\.xml|_files\.xml|_meta\.sqlite|_reviews\.xml|\.sqlite3?|_thumb\.[a-z0-9]+|__ia_thumb\.[a-z0-9]+|"
#|                         r"_itemimage\.[a-z0-9]+|\.torrent|thumbs\.db|desktop\.ini|\.ds_store|\.htaccess|\.htpasswd|"
#|                         r"^(?:sha256sums|sha1sums|md5sums|sha512sums|readme|license|licence|changelog|copying|authors|index))$", re.I)
#|PART_RAR = re.compile(r"^(.*)\.part0*(\d+)\.rar$", re.I)
#|OLD_VOL = re.compile(r"^(.*)\.r(\d\d)$", re.I)
#|HAS_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
#|LOGIN_SEG = re.compile(r"^(?:login|signin|sign-in|sign_in|logon|log-in|log_in)(?:\.(?:php|html?|aspx|jsp))?$", re.I)
#|SECRET_PARAM = re.compile(r"^(?:token|access_?token|auth|auth_?token|authorization|api_?key|apikey|key|sig|signature|secret|session|"
#|                          r"session_?id|sessid|sid|cookie|password|passwd|pass|pwd|expires|policy|key-pair-id|x-amz-.*|x-goog-.*|"
#|                          r"googleaccessid|se|sp|sv|sr|st|skoid|sktid|skt|ske|sks|skv)$", re.I)
#|BANNED_KEYS = ("auth", "cookie", "cookies", "password", "token", "authorization", "credentials")
#|FATX_NAME = re.compile(r"^[A-Za-z0-9 !#$%&'()\-.@\[\]^_`{}~]{1,42}$")
#|TID_RE = re.compile(r"^[0-9A-Fa-f]{8}$")
#|# 1.0.1: "Halo 3 4D5307E6 v0.0.0.5" - the game's title ID in a file name (build_local.bat binds the entry to that game)
#|NAME_TID = re.compile(r"^(?P<name>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?(?:[\s_]+v?(?P<ver>\d+(?:\.\d+){1,3}))?\s*$")
#|STFS_TYPES = {0x00000001: "saved game", 0x00000002: "add-on (DLC)", 0x00000003: "publisher content", 0x00001000: "Xbox 360 title",
#|              0x00002000: "IPTV pause buffer", 0x00004000: "installed game", 0x00005000: "Original Xbox game",
#|              0x00007000: "Games on Demand", 0x00009000: "avatar item", 0x00010000: "profile", 0x00020000: "gamer picture",
#|              0x00030000: "theme", 0x00040000: "cache file", 0x00050000: "storage download", 0x00060000: "Original Xbox saved game",
#|              0x00070000: "Original Xbox download", 0x00080000: "game demo", 0x00090000: "video", 0x000A0000: "game title",
#|              0x000B0000: "title update", 0x000C0000: "game trailer", 0x000D0000: "Xbox Live Arcade game", 0x000E0000: "XNA game",
#|              0x000F0000: "license store", 0x00100000: "movie", 0x00200000: "TV show", 0x00300000: "music video",
#|              0x00400000: "game video", 0x00500000: "podcast video", 0x00600000: "viral video", 0x02000000: "community game"}
#|ADDON_TYPES = (0x00000002, 0x00030000, 0x00020000, 0x00009000)     # build_dlc_catalog.py's: they go in dlc.json
#|PROFILE_TYPES = (0x00000001, 0x00010000, 0x00060000)               # live in a profile's folder, not 0000000000000000
#|PKG_EXT = (".pirs", ".live", ".con", ".stfs")                      # 1.3: names a one-file package can have
#|GOD_TYPES = (0x00007000, 0x00005000)                                # 1.4: Games on Demand (Xbox 360 / Original Xbox): always SVOD
#|FATX_MAX = 0xFFFFFFFF                                               # 1.4: the biggest file FATX holds
#|
#|# 1.4: UTF-8 percent-encoding for the links written to user_sources.json (the same as build_catalog.py 2.11's)
#|PCT_ESC = re.compile(r"%[0-9A-Fa-f]{2}")
#|URL_PATH_SAFE = "/:@!$&'()*+,;=~-._"
#|URL_QUERY_SAFE = "/?:@!$&'()*+,;=~-._"
#|URL_FIELDS = ("archive_url", "tu_url", "boxart_url", "banner_url", "cover_hd_url", "cover_url")
#|URL_LISTS = ("archive_parts", "screenshots")
#|
#|
#|def _pct(s, safe):
#|    out, pos = [], 0
#|    for m in PCT_ESC.finditer(s):                 # a %XX already there stays (upper-case hex): never encoded twice
#|        out.append(urllib.parse.quote(s[pos:m.start()], safe=safe))
#|        out.append(m.group(0).upper())
#|        pos = m.end()
#|    out.append(urllib.parse.quote(s[pos:], safe=safe))
#|    return "".join(out)
#|
#|
#|def url_encode(url):
#|    """a link as the console wants it: spaces and non-ASCII characters in the path, query and fragment UTF-8
#|    percent-encoded (Viva Pi\u00f1ata -> Viva%20Pi%C3%B1ata), %XX kept as it is, the ://, /, :, ?, & and = delimiters
#|    kept, an international host name in its IDNA (xn--) form. A relative link (art/x.jpg) gets the same path rule.
#|    Running it again changes nothing."""
#|    if not isinstance(url, str) or not url.strip():
#|        return url
#|    u = urllib.parse.urlsplit(url.strip())
#|    netloc = u.netloc
#|    if netloc and "@" not in netloc and not netloc.startswith("["):
#|        host, port = (netloc.rsplit(":", 1) + [""])[:2] if netloc.count(":") == 1 else (netloc, "")
#|        if not host.isascii():
#|            try:
#|                host = ".".join(lab.encode("idna").decode("ascii") if not lab.isascii() else lab for lab in host.split("."))
#|            except UnicodeError:
#|                pass
#|        netloc = host + (":" + port if port else "")
#|    return urllib.parse.urlunsplit((u.scheme, netloc, _pct(u.path, URL_PATH_SAFE), _pct(u.query, URL_QUERY_SAFE),
#|                                    _pct(u.fragment, URL_QUERY_SAFE)))
#|
#|
#|def encode_entry_urls(e):
#|    """every link field of an entry through url_encode (in place); -> e"""
#|    for k in URL_FIELDS:
#|        if isinstance(e.get(k), str) and e[k]:
#|            e[k] = url_encode(e[k])
#|    for k in URL_LISTS:
#|        if isinstance(e.get(k), list):
#|            e[k] = [url_encode(x) if isinstance(x, str) else x for x in e[k]]
#|    return e
#|
#|TIMEOUT = [20.0]
#|QUIET = [False]
#|
#|
#|# ------------------------------------------------------------------ small helpers
#|def say(s=""):
#|    if not QUIET[0]:
#|        print(s, flush=True)
#|
#|
#|def fmt_size(n):
#|    if n is None:
#|        return "size unknown"
#|    for unit, shift in (("GB", 30), ("MB", 20), ("KB", 10)):
#|        if n >= 1 << shift:
#|            return "%.1f %s" % (n / float(1 << shift), unit)
#|    return "%d bytes" % n
#|
#|
#|def short(url, width=90):
#|    return url if len(url) <= width else url[:width // 2 - 2] + " ... " + url[-(width // 2 - 3):]
#|
#|
#|def plural(n, word, many=None):
#|    return "%s %s" % (format(n, ","), word if n == 1 else (many or word + "s"))
#|
#|
#|def utf8_cut(s, limit):
#|    b = s.encode("utf-8")
#|    if len(b) <= limit:
#|        return s
#|    return b[:limit].decode("utf-8", "ignore").rstrip()
#|
#|
#|def last_name(url):
#|    return urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])
#|
#|
#|def is_login_url(url):
#|    return any(LOGIN_SEG.match(seg) for seg in urllib.parse.urlsplit(url).path.split("/") if seg)
#|
#|
#|def clean_link(raw):
#|    """-> (clean URL, [notes], refusal or ""). Takes tokens out, refuses user:password@, encodes spaces."""
#|    s = raw.strip().strip("<>\"'").strip()
#|    notes = []
#|    u = urllib.parse.urlsplit(s)
#|    if u.scheme.lower() not in ("http", "https") or not u.netloc:
#|        return None, notes, "not an http(s) link"
#|    if "@" in u.netloc:
#|        return None, notes, "it has a user name and password in it (user:pass@host). Links can't carry logins: paste the " \
#|                            "plain link, and the login goes in auth.cfg on the console"
#|    path = _pct(u.path or "/", URL_PATH_SAFE)           # 1.4: %XX kept, a lone % becomes %25, UTF-8 for the rest
#|    kept, gone = [], []
#|    for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True):
#|        (gone if SECRET_PARAM.match(k) else kept).append((k, v))
#|    if gone:
#|        notes.append("took %s out of the link (a token or signature can't be kept in a catalog)" %
#|                     ", ".join(sorted({k for k, _ in gone})))
#|    q = urllib.parse.urlencode(kept, quote_via=urllib.parse.quote, safe="/:@!$'()*+,;~-._")
#|    return url_encode(urllib.parse.urlunsplit((u.scheme.lower(), u.netloc.lower(), path, q, ""))), notes, ""
#|
#|
#|def url_secret(url):
#|    """the reason a URL can't go in the file, or "" (last check before writing)"""
#|    u = urllib.parse.urlsplit(url)
#|    if "@" in u.netloc:
#|        return "user:password@ in the link"
#|    bad = [k for k, _ in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if SECRET_PARAM.match(k)]
#|    return ("token-like parameter %s in the link" % ", ".join(bad)) if bad else ""
#|
#|
#|def file_type(name):
#|    """-> zip | 7z | rar | rvol | stfs? | None (left out)"""
#|    base = name.rstrip("/").rsplit("/", 1)[-1]
#|    if not base or base.startswith(".") or IGNORE_NAME.search(base):
#|        return None
#|    low = base.lower()
#|    if low.endswith(".zip"):
#|        return "zip"
#|    if low.endswith(".7z"):
#|        return "7z"
#|    if low.endswith(".rar"):
#|        return "rar"
#|    if OLD_VOL.match(base):
#|        return "rvol"
#|    if low.endswith(PKG_EXT):        # 1.3: "Game.pirs" - checked by its header like an extension-less one
#|        return "stfs?"
#|    if not HAS_EXT.search(base):
#|        return "stfs?"               # no extension: an Xbox package maybe (checked by its header)
#|    return None
#|
#|
#|def title_from(name):
#|    base = urllib.parse.unquote(name).rstrip("/").rsplit("/", 1)[-1]
#|    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
#|    base = re.sub(r"\.(zip|7z|rar|pirs|live|con|stfs)$", "", base, flags=re.I)
#|    base = base.replace("_", " ")
#|    base = re.sub(r"\s+", " ", base).strip(" .-")
#|    return utf8_cut(base or "Untitled", 128)
#|
#|
#|def slug(text):
#|    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
#|    t = re.sub(r"[^a-z0-9._-]+", "-", t)
#|    return re.sub(r"-{2,}", "-", t).strip("-._")
#|
#|
#|def make_id(title, url, taken):
#|    sl = slug(title) or "item"
#|    base = (sl if sl.startswith(ID_PREFIX) else ID_PREFIX + sl)[:64].rstrip("-._")
#|    if base not in taken:
#|        return base
#|    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
#|    cand = base[:57].rstrip("-._") + "-" + h[:6]
#|    n = 6
#|    while cand in taken and n < 40:
#|        n += 2
#|        cand = base[:63 - n].rstrip("-._") + "-" + h[:n]
#|    return cand
#|
#|
#|def stfs_header(b):
#|    if len(b) < STFS_HDR or b[:4] not in (b"LIVE", b"PIRS", b"CON "):
#|        return None
#|    be = lambda o: int.from_bytes(b[o:o + 4], "big")
#|    name = b[0x411:0x491].decode("utf-16-be", "replace").split("\x00", 1)[0].strip()
#|    return {"magic": b[:4].decode("ascii").strip(), "content_type": be(0x344), "media_id": "%08X" % be(0x354),
#|            "version": be(0x358), "base_version": "%08X" % be(0x35C), "title_id": "%08X" % be(0x360), "name": name,
#|            "header_size": be(0x340), "data_parts": be(0x39D), "descriptor": be(0x3A9),        # 1.3
#|            "parts_size": int.from_bytes(b[0x3A1:0x3A9], "big")}                                  # 1.4
#|
#|
#|def stfs_problem(h, size=None):
#|    """1.3: the store's own header check (core art_pkg_parse) on a package header -> why it's unusable, or "" """
#|    if not (0x3AD <= h["header_size"] <= 0x20000):
#|        return "its header size field (%08X) doesn't make sense" % h["header_size"]
#|    if h["title_id"] in ("00000000", "FFFFFFFF"):
#|        return "its header has no title ID"
#|    if h["content_type"] not in STFS_TYPES:
#|        return "its content type (%08X) isn't one the console knows" % h["content_type"]
#|    if h["descriptor"] > 1:
#|        return "its volume type is neither STFS nor SVOD"
#|    hb = (h["header_size"] + 0xFFF) & ~0xFFF
#|    if h["descriptor"] == 1:
#|        if h["content_type"] in GOD_TYPES and h.get("data_parts") and h.get("parts_size") and size is not None and size > hb:
#|            if size == hb + h["parts_size"] and 1 <= h["data_parts"] <= 9999:
#|                return ""                     # 1.4: a GOD game kept as one file - the store splits it into its parts
#|            return "it's a Games on Demand header with %s bytes of parts, but the file is %s bytes (cut short or something added)" % (
#|                format(h["parts_size"], ","), format(size, ","))
#|        if h["content_type"] in GOD_TYPES and size is None and h.get("parts_size"):
#|            return "it's a Games on Demand header, but the server doesn't say the file's size, so it can't be told from a header alone"
#|        return "it's an SVOD (GOD-style) header: its data is in a .data folder next to it - add the archive that has both"
#|    if h["content_type"] in GOD_TYPES:
#|        return "it's an STFS package of a Games on Demand type - a GOD game is SVOD, so the store can't split it into a GOD game"
#|    if size is not None and size <= hb:
#|        return "the file stops where its data should start (incomplete upload?)"
#|    if size is not None and size > FATX_MAX:
#|        return "it's one file over 4 GB - FATX can't hold that, and only a Games on Demand game can be split into parts"
#|    return ""
#|
#|
#|def is_onefile_god(h):
#|    """1.4: a GOD game kept as one file (stfs_problem already said it fits)"""
#|    return bool(h) and h.get("descriptor") == 1 and h.get("content_type") in GOD_TYPES
#|
#|
#|def looks_like_login(body):
#|    t = body[:262144].decode("utf-8", "replace")
#|    if re.search(r"<input[^>]+type\s*=\s*[\"']?password", t, re.I):
#|        return True
#|    return bool(re.search(r"<form", t, re.I) and re.search(r"\b(sign[ -]?in|log[ -]?in)\b", t, re.I))
#|
#|
#|# ------------------------------------------------------------------ HTTP (no cookies, no logins - ever)
#|class LoginRedirect(Exception):
#|    def __init__(self, url):
#|        Exception.__init__(self, url)
#|        self.url = url
#|
#|
#|class Redirects(urllib.request.HTTPRedirectHandler):
#|    max_redirections = 10
#|
#|    def redirect_request(self, req, fp, code, msg, headers, newurl):
#|        if is_login_url(urllib.parse.urljoin(req.full_url, newurl)):
#|            raise LoginRedirect(urllib.parse.urljoin(req.full_url, newurl))      # the core's rule: never follow it
#|        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)
#|
#|
#|OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), Redirects())
#|
#|
#|class Resp(object):
#|    def __init__(self, status, url, headers=None, body=b"", note=""):
#|        self.status, self.url, self.body, self.note = status, url, body, note
#|        self.headers = headers if headers is not None else {}
#|
#|    def h(self, k):
#|        try:
#|            return self.headers.get(k) or ""
#|        except AttributeError:
#|            return ""
#|
#|    @property
#|    def ctype(self):
#|        return self.h("Content-Type").split(";", 1)[0].strip().lower()
#|
#|    @property
#|    def size(self):
#|        cr = self.h("Content-Range")
#|        m = re.match(r"bytes\s+\d+-\d+/(\d+)", cr)
#|        if self.status == 206 and m:
#|            return int(m.group(1))
#|        cl = self.h("Content-Length")
#|        if self.status == 200 and cl.isdigit():
#|            return int(cl)
#|        return None
#|
#|    @property
#|    def disposition_name(self):
#|        cd = self.h("Content-Disposition")
#|        m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd) or re.search(r'filename\s*=\s*"([^"]+)"', cd) or \
#|            re.search(r"filename\s*=\s*([^;]+)", cd)
#|        return os.path.basename(urllib.parse.unquote(m.group(1).strip().strip('"')).replace("\\", "/")) if m else ""
#|
#|
#|def http(url, method="GET", rng=None, cap=0, more=None):
#|    """One request. cap = bytes of body to read; more(resp) -> a bigger cap once the headers are in (pages)."""
#|    hd = {"User-Agent": UA, "Accept-Encoding": "identity"}
#|    if rng:
#|        hd["Range"] = rng
#|    req = urllib.request.Request(url, method=method, headers=hd)
#|    try:
#|        with OPENER.open(req, timeout=TIMEOUT[0]) as r:
#|            resp = Resp(r.status, r.geturl(), r.headers)
#|            if method != "HEAD":
#|                limit = cap
#|                if more:
#|                    limit = max(limit, more(resp))
#|                chunks, got = [], 0
#|                while got < limit:
#|                    b = r.read(min(65536, limit - got))
#|                    if not b:
#|                        break
#|                    chunks.append(b)
#|                    got += len(b)
#|                resp.body = b"".join(chunks)
#|            return resp
#|    except LoginRedirect as x:
#|        return Resp("login", x.url, note="sends you to a sign-in page")
#|    except urllib.error.HTTPError as e:
#|        body = b""
#|        try:
#|            body = e.read(65536)
#|        except Exception:
#|            pass
#|        return Resp(e.code, e.geturl() or url, e.headers, body)
#|    except (urllib.error.URLError, OSError, ValueError) as e:
#|        return Resp(None, url, note="can't connect: %s" % getattr(e, "reason", e))
#|
#|
#|def auth_reason(r):
#|    if r.status == "login":
#|        return "sends you to a sign-in page (%s)" % urllib.parse.urlsplit(r.url).netloc
#|    if r.status in (401, 403):
#|        return "answers HTTP %d (needs a login)" % r.status
#|    return ""
#|
#|
#|# ------------------------------------------------------------------ what a link holds
#|class FileItem(object):
#|    def __init__(self, url, name, ftype, size=None, sha1="", auth="", found_by=""):
#|        self.url, self.name, self.ftype, self.size, self.sha1 = url, name, ftype, size, sha1
#|        self.auth, self.found_by = auth, found_by        # auth: why it needs a login ("" = it doesn't)
#|        self.sha256, self.parts, self.stfs, self.drop, self.note = "", [], None, "", ""
#|        self.range_ok = None
#|        self.listed_sums = None        # URL of a SHA256SUMS listed next to it
#|
#|
#|class Source(object):
#|    def __init__(self, link):
#|        self.link, self.files, self.why, self.notes, self.label, self.sub = link, [], "", [], "", []
#|
#|
#|class LinkParser(html.parser.HTMLParser):
#|    def __init__(self):
#|        html.parser.HTMLParser.__init__(self, convert_charrefs=True)
#|        self.links, self.base = [], None
#|
#|    def handle_starttag(self, tag, attrs):
#|        a = dict(attrs)
#|        if tag == "a" and a.get("href"):
#|            self.links.append(a["href"])
#|        elif tag == "base" and a.get("href") and self.base is None:
#|            self.base = a["href"]
#|
#|
#|def page_links(body, page_url):
#|    """-> (file URLs, subfolder URLs) under the page's own folder (no parent, no sort links, no other sites)"""
#|    p = LinkParser()
#|    try:
#|        p.feed(body.decode("utf-8", "replace"))
#|    except Exception:
#|        pass
#|    base = urllib.parse.urljoin(page_url, p.base) if p.base else page_url
#|    bu = urllib.parse.urlsplit(base)
#|    folder = bu.path if bu.path.endswith("/") else bu.path.rsplit("/", 1)[0] + "/"
#|    files, subs, seen = [], [], set()
#|    for href in p.links:
#|        href = href.strip()
#|        if not href or href.startswith(("?", "#", "mailto:", "javascript:")):
#|            continue
#|        u = urllib.parse.urlsplit(urllib.parse.urljoin(base, href))
#|        if u.scheme != bu.scheme or u.netloc != bu.netloc or u.query or not u.path.startswith(folder):
#|            continue
#|        absu = url_encode(urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "", "")))   # 1.4: "a b.zip" / "%20" alike
#|        if absu in seen or u.path == folder:
#|            continue
#|        seen.add(absu)
#|        (subs if u.path.endswith("/") else files).append(absu)
#|    return files, subs
#|
#|
#|def json_or_none(body):
#|    try:
#|        return json.loads(body.decode("utf-8-sig"))
#|    except (ValueError, UnicodeDecodeError):
#|        return None
#|
#|
#|def meta_url_of(link):
#|    """https://host/details/<id>[/file] or /metadata/<id> -> (metadata URL, id, file name or "") or None"""
#|    u = urllib.parse.urlsplit(link)
#|    m = re.match(r"^/(?:details|metadata)/([^/]+)/?(.*)$", u.path)
#|    if not m:
#|        return None
#|    ident = urllib.parse.unquote(m.group(1))
#|    rest = urllib.parse.unquote(m.group(2)).strip("/")
#|    return "%s://%s/metadata/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe="")), ident, rest
#|
#|
#|def from_metadata(src, meta_url, ident, only, data):
#|    """an item's JSON metadata -> files at /download/<id>/<name>"""
#|    if not isinstance(data, dict) or not data:
#|        src.why = "no item called %s there (the metadata answer is empty)" % ident
#|        return
#|    if data.get("error"):
#|        src.why = "the metadata answer says: %s" % str(data["error"])[:160]
#|        return
#|    if data.get("is_dark"):
#|        src.why = "the item %s isn't available (it's dark)" % ident
#|        return
#|    md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
#|    ident = md.get("identifier") or ident
#|    if str(md.get("mediatype", "")).lower() == "collection":
#|        src.why = "%s is a collection, not an item: open it and paste the links of the items you want (up to 12)" % ident
#|        return
#|    files = data.get("files")
#|    if not isinstance(files, list):
#|        src.why = "the metadata answer has no \"files\" list"
#|        return
#|    restricted = str(md.get("access-restricted-item", "")).lower() == "true" or str(md.get("access-restricted", "")).lower() == "true"
#|    if restricted:
#|        src.notes.append("the item is marked restricted: every file gets the lock badge (requires_auth)")
#|    u = urllib.parse.urlsplit(meta_url)
#|    names = {f.get("name") for f in files if isinstance(f, dict)}
#|    sums = next((n for n in ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt") if n in names), "")
#|    src.label = md.get("title") if isinstance(md.get("title"), str) else ident
#|    left = 0
#|    for f in files:
#|        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
#|            continue
#|        name = f["name"]
#|        if only and name != only:
#|            continue
#|        ft = file_type(name)
#|        if not ft:
#|            left += 1
#|            continue
#|        url = "%s://%s/download/%s/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""), urllib.parse.quote(name, safe="/"))
#|        size = int(f["size"]) if str(f.get("size", "")).isdigit() else None
#|        sha1 = f["sha1"] if isinstance(f.get("sha1"), str) and re.match(r"^[0-9a-fA-F]{40}$", f["sha1"]) else ""
#|        auth = ""
#|        if restricted:
#|            auth = "the item is marked restricted"
#|        elif str(f.get("private", "")).lower() == "true":
#|            auth = "the file is marked private"
#|        fi = FileItem(url, name, ft, size, sha1, auth, "item metadata")
#|        if sums:
#|            fi.listed_sums = "%s://%s/download/%s/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""), sums)
#|        src.files.append(fi)
#|    if only and not src.files:
#|        src.why = "%s has no file called %s that Artemis can use" % (ident, only)
#|    elif not src.files:
#|        src.why = "%s has no .zip/.7z/.rar or Xbox package files (%s left out)" % (ident, plural(left, "other file"))
#|    elif left:
#|        src.notes.append("%s left out (not .zip/.7z/.rar/package, or index and system files)" % plural(left, "file"))
#|
#|
#|def from_nginx_json(src, page_url, data):
#|    folder = page_url if page_url.endswith("/") else page_url.rsplit("/", 1)[0] + "/"
#|    left = 0
#|    for e in data:
#|        if not isinstance(e, dict) or not isinstance(e.get("name"), str):
#|            continue
#|        if e.get("type") == "directory":
#|            src.sub.append(urllib.parse.urljoin(folder, urllib.parse.quote(e["name"]) + "/"))
#|            continue
#|        ft = file_type(e["name"])
#|        if not ft:
#|            left += 1
#|            continue
#|        size = e.get("size") if isinstance(e.get("size"), int) and not isinstance(e.get("size"), bool) else None
#|        src.files.append(FileItem(urllib.parse.urljoin(folder, urllib.parse.quote(e["name"])), e["name"], ft, size,
#|                                  found_by="folder listing"))
#|    return left
#|
#|
#|def read_page(url):
#|    """GET a page (folder index or JSON) whole, up to PAGE_CAP"""
#|    return http(url, more=lambda r: PAGE_CAP if (r.ctype in ("text/html", "application/xhtml+xml", "application/json", "text/plain")
#|                                                 or r.ctype.endswith("+json")) else STFS_HDR)
#|
#|
#|def add_page_files(src, body, page_url):
#|    files, subs = page_links(body, page_url)
#|    left = 0
#|    names = {last_name(f): f for f in files}
#|    sums = next((names[n] for n in ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt") if n in names), None)
#|    for f in files:
#|        ft = file_type(last_name(f))
#|        if not ft:
#|            left += 1
#|            continue
#|        fi = FileItem(f, last_name(f), ft, found_by="folder page")
#|        fi.listed_sums = sums
#|        src.files.append(fi)
#|    src.sub += subs
#|    return left
#|
#|
#|def expand(link, ask_sub):
#|    """-> Source with the files a link holds (sizes and logins not checked yet)"""
#|    src = Source(link)
#|    mu = meta_url_of(link)
#|    if mu:
#|        meta_url, ident, only = mu
#|        if meta_url != link.split("?", 1)[0].rstrip("/"):
#|            say("  reading the item's metadata: %s" % short(meta_url))
#|        r = http(meta_url, cap=META_CAP)
#|        why = auth_reason(r)
#|        if why:
#|            src.why = "the metadata link %s - its file list can't be read without a login; paste the file links instead" % why
#|            return src
#|        if r.status != 200:
#|            src.why = "the metadata link answers %s" % (r.note or "HTTP %s" % r.status)
#|            return src
#|        data = json_or_none(r.body)
#|        if data is None:
#|            src.why = "the metadata link doesn't answer JSON (is it really a /metadata/ endpoint?)"
#|            return src
#|        from_metadata(src, meta_url, ident, only, data)
#|        return src
#|    name = last_name(link)
#|    ft = file_type(name) if not link.endswith("/") else None
#|    if ft in ("zip", "7z", "rar"):
#|        src.files.append(FileItem(link, name, ft, found_by="direct link"))
#|        return src
#|    if ft == "rvol":
#|        src.why = "that's a later volume of a RAR set - paste the link of its .rar (first volume)"
#|        return src
#|    # anything else: look at what it answers (a folder page, a JSON listing, or a file without a known extension)
#|    r = read_page(link)
#|    why = auth_reason(r)
#|    if why:
#|        if ft == "stfs?" and r.status in (401, 403):
#|            src.why = "it %s, so its header can't be read to see what it is" % why
#|        else:
#|            src.why = "it %s - a folder needs to be readable; paste the file links instead (they'll get the lock badge)" % why
#|        return src
#|    if r.status in (404, 410):
#|        src.why = "not found (HTTP %d)" % r.status
#|        return src
#|    if r.status not in (200, 206):
#|        src.why = r.note or "the server answers HTTP %s" % r.status
#|        return src
#|    body = r.body
#|    final = r.url
#|    looks_json = r.ctype.endswith("json") or body[:1] in (b"{", b"[")
#|    if looks_json:
#|        data = json_or_none(body)
#|        if isinstance(data, dict) and isinstance(data.get("files"), list):
#|            fu = urllib.parse.urlsplit(final)
#|            m = re.match(r"^/(?:metadata|details)/([^/]+)", fu.path)
#|            ident = urllib.parse.unquote(m.group(1)) if m else name
#|            from_metadata(src, final, ident, "", data)
#|            return src
#|        if isinstance(data, list) and data and all(isinstance(e, dict) and "name" in e for e in data):
#|            left = from_nginx_json(src, final, data)
#|            src.label = urllib.parse.urlsplit(final).path
#|            if left:
#|                src.notes.append("%s left out (not .zip/.7z/.rar/package)" % plural(left, "file"))
#|            return folder_more(src, ask_sub) if src.sub else src
#|        if data is not None:
#|            src.why = "it answers JSON, but not a file list Artemis knows (an item's \"files\" or an nginx listing)"
#|            return src
#|    if r.ctype in ("text/html", "application/xhtml+xml") or body[:256].lstrip().lower().startswith((b"<!doctype html", b"<html")):
#|        left = add_page_files(src, body, final)
#|        src.label = urllib.parse.unquote(urllib.parse.urlsplit(final).path)
#|        if not src.files and not src.sub:
#|            if looks_like_login(body):
#|                src.why = "it gives a sign-in page - paste the direct file links instead (they'll get the lock badge)"
#|            else:
#|                src.why = "the page has no links to .zip/.7z/.rar or Xbox package files"
#|            return src
#|        if left:
#|            src.notes.append("%s left out (not .zip/.7z/.rar/package, or index and system files)" % plural(left, "link"))
#|        return folder_more(src, ask_sub) if src.sub else src
#|    # a file: an Xbox package, or an archive behind a link without its name
#|    h = stfs_header(body)
#|    if h:
#|        fi = FileItem(link, r.disposition_name or name, "stfs?", r.size, found_by="direct link")
#|        src.files.append(fi)
#|        return src
#|    dn = r.disposition_name or last_name(final)
#|    dft = file_type(dn)
#|    if dft in ("zip", "7z", "rar"):
#|        src.files.append(FileItem(link, dn, dft, r.size, found_by="direct link"))
#|        return src
#|    src.why = "it isn't a .zip/.7z/.rar, an Xbox package or a folder page (%s)" % (r.ctype or "no content type")
#|    return src
#|
#|
#|def folder_more(src, ask_sub):
#|    """subfolders: one level down when the user says so"""
#|    subs = list(dict.fromkeys(src.sub))
#|    src.sub = []
#|    if not subs:
#|        return src
#|    if not ask_sub(len(subs), bool(src.files)):
#|        if not src.files:
#|            src.why = "the folder only has subfolders (%d) and you didn't look inside them" % len(subs)
#|        return src
#|    for n, s in enumerate(subs[:MAX_PAGES], 1):
#|        say("    folder %d of %d: %s" % (n, min(len(subs), MAX_PAGES), short(urllib.parse.unquote(urllib.parse.urlsplit(s).path), 70)))
#|        r = read_page(s)
#|        if r.status != 200:
#|            src.notes.append("subfolder %s: %s" % (last_name(s), auth_reason(r) or r.note or "HTTP %s" % r.status))
#|            continue
#|        data = json_or_none(r.body) if (r.ctype.endswith("json") or r.body[:1] == b"[") else None
#|        if isinstance(data, list):
#|            from_nginx_json(src, r.url, data)
#|        else:
#|            add_page_files(src, r.body, r.url)
#|        src.sub = []          # one level only
#|    if len(subs) > MAX_PAGES:
#|        src.notes.append("only the first %d subfolders were read" % MAX_PAGES)
#|    if not src.files:
#|        src.why = "no .zip/.7z/.rar or Xbox package files in the folder or its subfolders"
#|    return src
#|
#|
#|def group_volumes(files):
#|    """x.part1.rar + x.part2.rar ... and x.rar + x.r00 ... -> one item each (archive_parts)"""
#|    sets, out, rvols = {}, [], {}
#|    for fi in files:
#|        base = fi.name.rsplit("/", 1)[-1]
#|        m = PART_RAR.match(base)
#|        if fi.ftype == "rar" and m:
#|            sets.setdefault((fi.url.rsplit("/", 1)[0], m.group(1).lower()), []).append((int(m.group(2)), fi))
#|        elif fi.ftype == "rvol":
#|            m2 = OLD_VOL.match(base)
#|            rvols.setdefault((fi.url.rsplit("/", 1)[0], m2.group(1).lower()), []).append((int(m2.group(2)), fi))
#|        else:
#|            out.append(fi)
#|    dropped = 0
#|    for key, vols in sets.items():
#|        vols.sort(key=lambda v: v[0])
#|        if vols[0][0] != 1:
#|            dropped += len(vols)
#|            continue
#|        first = vols[0][1]
#|        first.parts = [v[1] for v in vols[1:]]
#|        out.append(first)
#|    for fi in list(out):
#|        if fi.ftype == "rar" and not PART_RAR.match(fi.name.rsplit("/", 1)[-1]):
#|            key = (fi.url.rsplit("/", 1)[0], fi.name.rsplit("/", 1)[-1][:-4].lower())
#|            if key in rvols:
#|                fi.parts = [v[1] for v in sorted(rvols.pop(key), key=lambda v: v[0])]
#|    dropped += sum(len(v) for v in rvols.values())
#|    order = {f.url: i for i, f in enumerate(files)}
#|    out.sort(key=lambda f: order.get(f.url, 0))
#|    return out, dropped
#|
#|
#|def find_more_volumes(fi):
#|    """a pasted x.part1.rar / x.rar: look for its next volumes (stops at the first that isn't there)"""
#|    base = fi.name.rsplit("/", 1)[-1]
#|    folder = fi.url.rsplit("/", 1)[0] + "/"
#|    m = re.match(r"^(.*)\.part(0*1)\.rar$", base, re.I)
#|    if m:
#|        stem, width = m.group(1), len(m.group(2))
#|        name_of = lambda n: "%s.part%0*d.rar" % (stem, width, n)
#|        nums = range(2, 1000)
#|    elif base.lower().endswith(".rar") and not PART_RAR.match(base):
#|        stem = base[:-4]
#|        name_of = lambda n: "%s.r%02d" % (stem, n)
#|        nums = range(0, 100)
#|    else:
#|        return
#|    for n in nums:
#|        nm = name_of(n)
#|        url = folder + urllib.parse.quote(nm)
#|        r = http(url, "HEAD")
#|        if r.status in (400, 403, 405, 501):
#|            r = http(url, rng="bytes=0-0", cap=1)
#|        if r.status not in (200, 206, 401, 403, "login"):
#|            break
#|        p = FileItem(url, nm, "rvol", r.size, found_by="next volume")
#|        p.auth = auth_reason(r)
#|        fi.parts.append(p)
#|
#|
#|# ------------------------------------------------------------------ checking each file (size, login, package header)
#|def probe(fi):
#|    """fills size / range_ok / auth / stfs, or drop (why it's left out)"""
#|    if fi.ftype == "stfs?":
#|        r = http(fi.url, rng="bytes=0-%d" % (STFS_HDR - 1), cap=STFS_HDR)
#|        why = auth_reason(r)
#|        if why:
#|            fi.drop = "it %s, so its header can't be read to see what it is" % why
#|            return
#|        if r.status not in (200, 206):
#|            fi.drop = r.note or "HTTP %s" % r.status
#|            return
#|        h = stfs_header(r.body)
#|        if not h:
#|            fi.drop = "not an Xbox package (no LIVE/PIRS header)"
#|            return
#|        if h["magic"] == "CON":
#|            fi.drop = "a CON package (signed by a console), not an official LIVE/PIRS one"
#|            return
#|        if h["content_type"] == 0x000B0000 and h["title_id"] in ("00000000", "FFFFFFFF"):
#|            fi.drop = "a title update without a title ID in its header"
#|            return
#|        if h["content_type"] in ADDON_TYPES:
#|            fi.drop = "it's an Xbox package of the %s kind: add-ons go in dlc.json (build_dlc.bat), not in the main catalog" % STFS_TYPES[h["content_type"]]
#|            return
#|        if h["content_type"] in PROFILE_TYPES:
#|            fi.drop = "it's a %s: it belongs in a profile's folder, not in Content\\0000000000000000" % STFS_TYPES[h["content_type"]]
#|            return
#|        why = "" if h["content_type"] == 0x000B0000 else stfs_problem(h, r.size)   # 1.3: any other sound one-file package is kept
#|        if why:
#|            fi.drop = "an Xbox package, but %s" % why
#|            return
#|        fi.stfs = h
#|        fi.size = r.size or fi.size
#|        fi.range_ok = r.status == 206
#|        return
#|    r = http(fi.url, "HEAD")
#|    if r.status in (400, 403, 405, 501) or (r.status == 200 and r.size is None):
#|        r2 = http(fi.url, rng="bytes=0-0", cap=1)
#|        if r2.status in (200, 206) or r.status in (400, 405, 501) or r.status == 200:
#|            r = r2
#|    why = auth_reason(r)
#|    if why:
#|        fi.auth = fi.auth or why
#|        for p in fi.parts:
#|            p.auth = p.auth or why
#|        return
#|    if r.status in (404, 410):
#|        fi.drop = "not found (HTTP %d)" % r.status
#|        return
#|    if r.status not in (200, 206):
#|        fi.note = "couldn't check it (%s) - kept without a size" % (r.note or "HTTP %s" % r.status)
#|        return
#|    if r.ctype in ("text/html", "application/xhtml+xml") and (r.size is None or r.size < (4 << 20)) and \
#|            not fi.name.lower().endswith((".htm", ".html")) and (fi.size is None or r.size != fi.size):
#|        page = http(fi.url, cap=262144)
#|        if looks_like_login(page.body):
#|            fi.auth = "gives a sign-in page instead of the file"
#|        else:
#|            fi.drop = "the link gives a web page, not the file"
#|        return
#|    if r.size is not None:
#|        if fi.size is not None and fi.size != r.size:
#|            fi.note = "the listing said %s bytes, the server says %s - using the server's" % (format(fi.size, ","), format(r.size, ","))
#|        fi.size = r.size
#|    fi.range_ok = r.status == 206 or (r.h("Accept-Ranges").lower() == "bytes")
#|    if r.status == 200 and not fi.range_ok and r.size is not None:
#|        r3 = http(r.url, rng="bytes=0-0", cap=1)
#|        fi.range_ok = r3.status == 206
#|
#|
#|SUMS_CACHE, SUMS_LOCK = {}, threading.Lock()
#|
#|
#|def sums_for(url):
#|    """a SHA256SUMS listing -> {name: sha256}, read once"""
#|    with SUMS_LOCK:
#|        if url in SUMS_CACHE:
#|            return SUMS_CACHE[url]
#|    out = {}
#|    r = http(url, cap=SUMS_CAP)
#|    if r.status == 200 and r.ctype not in ("text/html",):
#|        for line in r.body.decode("utf-8", "replace").splitlines():
#|            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
#|            if m:
#|                out[os.path.basename(m.group(2).replace("\\", "/"))] = m.group(1).lower()
#|    with SUMS_LOCK:
#|        SUMS_CACHE[url] = out
#|    return out
#|
#|
#|def find_sha256(fi, blind):
#|    base = fi.name.rsplit("/", 1)[-1]
#|    if fi.listed_sums:
#|        fi.sha256 = sums_for(fi.listed_sums).get(base, "")
#|    elif blind:
#|        folder = fi.url.rsplit("/", 1)[0] + "/"
#|        for n in ("SHA256SUMS", "sha256sums.txt"):
#|            fi.sha256 = sums_for(folder + n).get(base, "")
#|            if fi.sha256:
#|                break
#|    if not fi.sha256 and blind and not fi.auth:
#|        r = http(fi.url + ".sha256", cap=4096)
#|        if r.status == 200 and r.ctype != "text/html":
#|            m = re.search(r"\b([0-9a-fA-F]{64})\b", r.body.decode("utf-8", "replace"))
#|            fi.sha256 = m.group(1).lower() if m else ""
#|
#|
#|def hash_file(fi):
#|    h, got, t0 = hashlib.sha256(), 0, time.time()
#|    last = t0
#|    req = urllib.request.Request(fi.url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
#|    with OPENER.open(req, timeout=TIMEOUT[0]) as r:
#|        while True:
#|            b = r.read(1 << 20)
#|            if not b:
#|                break
#|            h.update(b)
#|            got += len(b)
#|            if time.time() - last > 2:
#|                last = time.time()
#|                pct = " (%d%%)" % (got * 100 // fi.size) if fi.size else ""
#|                say("      hashing %s: %d MB%s, %.1f MB/s" % (title_from(fi.name)[:40], got >> 20, pct,
#|                                                           got / 1048576.0 / max(0.1, time.time() - t0)))
#|    if fi.size and got != fi.size:
#|        raise IOError("got %d bytes, expected %d" % (got, fi.size))
#|    fi.sha256 = h.hexdigest()
#|
#|
#|# ------------------------------------------------------------------ questions
#|class Asker(object):
#|    def __init__(self, yes):
#|        self.yes = yes
#|
#|    def ask(self, prompt, default=""):
#|        if self.yes:
#|            say("%s%s" % (prompt, default))
#|            return default
#|        try:
#|            v = input(prompt)
#|        except EOFError:
#|            say("")
#|            return default
#|        v = v.strip()
#|        return v if v else default
#|
#|    def yesno(self, prompt, default):
#|        v = self.ask("%s [%s] " % (prompt, "Y/n" if default else "y/N"), "y" if default else "n").lower()
#|        return v.startswith("y") if v else default
#|
#|
#|def read_links(asker, path, before=()):
#|    """-> [(url, notes)]; "again" (typed, or in the --links file) = every link you added before"""
#|    raw = []
#|    if path:
#|        with open(path, encoding="utf-8-sig") as f:
#|            raw = [ln for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
#|    else:
#|        say("Paste 1 to %d links, one per line. Finish with an empty line." % MAX_LINKS)
#|        if before:
#|            say("Or type  again  to look through the %s you added before for files you left out." % plural(len(before), "link"))
#|        while True:
#|            try:
#|                ln = input("  link %d: " % (len(raw) + 1))
#|            except EOFError:
#|                break
#|            if not ln.strip():
#|                break
#|            if ln.strip().lower() == "again":
#|                raw.append("again")
#|                break
#|            parts = re.findall(r"https?://\S+", ln, re.I)
#|            raw += parts if len(parts) > 1 else [ln]
#|            if len(raw) >= MAX_LINKS:
#|                say("  that's %d links - the most one run takes." % MAX_LINKS)
#|                break
#|    if any(ln.strip().lower() == "again" for ln in raw):
#|        if not before:
#|            say("  again: there are no links from before in your list.")
#|        raw = [ln for ln in raw if ln.strip().lower() != "again"] + list(before)
#|    links, seen = [], set()
#|    for ln in raw:
#|        url, notes, refused = clean_link(ln)
#|        if refused:
#|            say("  left out %s: %s" % ("a link" if "@" in ln else short(ln.strip(), 70), refused))
#|            continue
#|        if url in seen:
#|            continue
#|        seen.add(url)
#|        links.append((url, notes))
#|    fresh = [x for x in links if x[0] not in before]
#|    if len(fresh) > MAX_LINKS:                        # links from before don't count: they're only looked through again
#|        say("  %d new links given - only the first %d are read." % (len(fresh), MAX_LINKS))
#|        keep = {x[0] for x in fresh[:MAX_LINKS]}
#|        links = [x for x in links if x[0] in before or x[0] in keep]
#|    return links
#|
#|
#|def list_files(files, limit=25):
#|    w = min(60, max(len(title_from(f.name)) for f in files)) if files else 10
#|    for i, f in enumerate(files[:limit], 1):
#|        bits = [fmt_size(f.size) if f.size is not None else ""]
#|        if f.parts:
#|            bits.append("%d volumes" % (1 + len(f.parts)))
#|        if f.auth:
#|            bits.append("login")
#|        say("    %3d. %-*s %s" % (i, w, title_from(f.name)[:w], "  ".join(b for b in bits if b)))
#|    if len(files) > limit:
#|        say("         ... and %d more" % (len(files) - limit))
#|
#|
#|def pick_numbers(text, n):
#|    keep = set()
#|    for part in re.split(r"[,\s]+", text.strip()):
#|        if not part:
#|            continue
#|        m = re.match(r"^(\d+)(?:-(\d+))?$", part)
#|        if not m:
#|            return None
#|        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
#|        if a < 1 or b > n or a > b:
#|            return None
#|        keep.update(range(a, b + 1))
#|    return sorted(keep)
#|
#|
#|def apply_filters(files, words, exts):
#|    out = files
#|    if exts:
#|        want = {e.lower().lstrip(".") for e in re.split(r"[,\s]+", exts) if e}
#|        want = {"package" if e in ("stfs", "package", "pkg", "tu", "none") else e for e in want}
#|        out = [f for f in out if (("package" if f.ftype == "stfs?" else f.ftype) in want)]
#|    for w in [w for w in re.split(r"\s+", words.strip()) if w]:
#|        neg = w.startswith("-") and len(w) > 1
#|        w = w[1:].lower() if neg else w.lower()
#|        out = [f for f in out if (w in urllib.parse.unquote(f.name).lower()) != neg]
#|    return out
#|
#|
#|def choose_files(asker, src, a):
#|    files = src.files
#|    if len(files) <= 1:
#|        return files
#|    say("  Found %s%s:" % (plural(len(files), "file"), (", %s in all" % fmt_size(sum(f.size for f in files)))
#|                           if all(f.size is not None for f in files) else ""))
#|    list_files(files)
#|    while True:
#|        types = sorted({("package" if f.ftype == "stfs?" else f.ftype) for f in files})
#|        words = asker.ask("  Keep only names with these words (Enter = all; -word leaves out, e.g. usa -demo): ", a.keyword or "")
#|        exts = ""
#|        if len(types) > 1:
#|            exts = asker.ask("  Keep only these types (Enter = all of %s): " % " ".join(types), a.ext or "")
#|        kept = apply_filters(files, words, exts)
#|        if not kept:
#|            say("  Nothing matches that - try again.")
#|            if asker.yes:
#|                return []
#|            continue
#|        if len(kept) != len(files):
#|            say("  %s kept:" % plural(len(kept), "file"))
#|            list_files(kept)
#|        v = asker.ask("  Add these %d? Enter = yes, n = filter again, or numbers like 1-5,8: " % len(kept), "y")
#|        if v.lower().startswith("y"):
#|            return kept
#|        if v.lower().startswith("n"):
#|            continue
#|        nums = pick_numbers(v, len(kept))
#|        if nums:
#|            return [kept[i - 1] for i in nums]
#|        say("  Didn't understand %r." % v)
#|
#|
#|def section_key(it):
#|    """an entry's section/kind -> the answer that gives it (360, original_xbox, homebrew, ports, patches)"""
#|    if it.get("kind") == "patch":
#|        return "patches"
#|    return {"xbox360": "360", "og_xbox": "original_xbox", "homebrew": "homebrew", "ports": "ports"}.get(it.get("section"))
#|
#|
#|def choose_section(asker, a, last, used=None):
#|    default = a.section or used or last or "360"
#|    say("  Section: 1 = 360   2 = original_xbox   3 = homebrew   4 = ports   5 = patches")
#|    while True:
#|        v = asker.ask("  Section [%s]: " % default, default).strip().lower()
#|        key = SECTION_ALIAS.get(v.replace(" ", "_"))
#|        if key:
#|            break
#|        say("  Pick 1-5 or a name: 360, original_xbox, homebrew, ports, patches")
#|        if asker.yes:
#|            key = "360"
#|            break
#|    sec = next(s for s in SECTIONS if s[0] == key)
#|    section, kind = sec[2], sec[3]
#|    if key == "patches":
#|        v = asker.ask("  Patches for which console? 1 = Xbox 360, 2 = Original Xbox [1]: ", "1").strip().lower()
#|        section = "og_xbox" if v in ("2", "og", "og_xbox", "original_xbox", "xbox", "original") else "xbox360"
#|    k = (a.kind or "").strip().lower() or asker.ask("  Kind [%s] (game, port, patch, homebrew): " % kind, kind).strip().lower()
#|    if k in KINDS and k not in ("title_update", "dlc"):
#|        kind = k
#|    elif k != kind:
#|        say("  %r isn't a kind for these - keeping %s" % (k, kind))
#|    return key, section, kind
#|
#|
#|def ask_title_id(asker, a, kind):
#|    while True:
#|        v = (a.title_id or asker.ask("  Title ID of the game these %s are for (8 hex digits; Enter = fill it in later): " %
#|                                     {"port": "ports", "patch": "patches"}.get(kind, kind), "")).strip()
#|        if not v or TID_RE.match(v):
#|            return v.upper()
#|        say("  %r isn't 8 hex digits (e.g. 545400A3)." % v)
#|        if a.title_id or asker.yes:
#|            return ""
#|
#|
#|# ------------------------------------------------------------------ the file
#|def load_existing(path):
#|    if not os.path.exists(path):
#|        return {"schema": SCHEMA, "items": []}
#|    with open(path, encoding="utf-8-sig") as f:
#|        doc = json.load(f)
#|    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
#|        raise ValueError("it isn't an %s file (no \"items\" list)" % SCHEMA)
#|    return doc
#|
#|
#|def taken_ids(out_dir, items):
#|    ids = {str(it.get("id")) for it in items if isinstance(it, dict) and it.get("id")}
#|    ed = os.path.join(out_dir, "entries")
#|    for d in (ed, os.path.join(ed, "title_updates")):
#|        if os.path.isdir(d):
#|            ids.update(os.path.splitext(n)[0].lower() for n in os.listdir(d) if n.lower().endswith(".json"))
#|    return ids
#|
#|
#|def make_entry(fi, section, kind, title_id, today, link):
#|    e = {}
#|    if fi.stfs and fi.stfs["content_type"] != 0x000B0000:     # 1.3: a one-file package: Content\0000000000000000\<TID>\<type>
#|        h = fi.stfs
#|        base = urllib.parse.unquote(fi.name).rsplit("/", 1)[-1]
#|        title = title_from(fi.name)
#|        if h["name"] and re.match(r"^[0-9a-f]{16,42}(\.(pirs|live|con|stfs))?$", base, re.I):
#|            title = h["name"]                                 # named by its content ID: the header's name reads better
#|        god = is_onefile_god(h)
#|        e.update({"title": utf8_cut(title, 128), "section": "og_xbox" if h["content_type"] == 0x00005000 else "xbox360",
#|                  "kind": "game", "title_id": h["title_id"], "media_id": h["media_id"], "package_type": "raw",
#|                  "_content_type": "%08X (%s)" % (h["content_type"], STFS_TYPES.get(h["content_type"], "content")) +
#|                  (" - one file, %d SVOD part%s: the store splits it on the console" % (h["data_parts"], "" if h["data_parts"] == 1 else "s") if god else "")})
#|    elif fi.stfs:
#|        h = fi.stfs
#|        base = urllib.parse.unquote(fi.name).rsplit("/", 1)[-1]
#|        tu = re.search(r"(?:\bTU|Title[ _]?Update)[ _]?(\d{1,3})\b", base, re.I)
#|        title = title_from(fi.name)
#|        if h["name"] and re.match(r"^(tu[0-9a-f]{8}_[0-9a-f]{8}|[0-9a-f]{16,42})$", base, re.I):
#|            title = "%s \u00b7 Title Update%s" % (h["name"], " %d" % int(tu.group(1)) if tu else "")
#|        e.update({"title": utf8_cut(title, 128), "section": "xbox360", "kind": "title_update", "title_id": h["title_id"],
#|                  "media_id": h["media_id"], "package_type": "raw_tu"})
#|    else:
#|        e.update({"title": title_from(fi.name), "section": section, "kind": kind})
#|        m = NAME_TID.match(e["title"]) if kind == "game" and not title_id else None
#|        if m and m.group("tid").upper() not in ("00000000", "FFFFFFFF"):
#|            title_id = m.group("tid").upper()          # the name stays as it is; build_local.bat shows the game's name
#|        if title_id:
#|            e["title_id"] = title_id
#|        e["package_type"] = fi.ftype
#|    e["archive_url"] = url_encode(fi.url)                          # 1.4: UTF-8 percent-encoded, %XX never doubled
#|    if fi.parts:
#|        e["archive_parts"] = [url_encode(p.url) for p in fi.parts]
#|    if fi.size is not None:
#|        e["size_bytes"] = fi.size        # x.part1.rar: the first volume's size, like build_catalog.py --check-links
#|    if fi.sha256:
#|        e["sha256"] = fi.sha256
#|    if fi.sha1:
#|        e["sha1"] = fi.sha1.upper()
#|    if fi.stfs and fi.stfs["content_type"] == 0x000B0000:
#|        e["base_version"] = fi.stfs["base_version"]
#|        base = fi.name.rsplit("/", 1)[-1]
#|        if FATX_NAME.match(base) and not base.endswith((" ", ".")):
#|            e["tu_file"] = base
#|    if fi.auth or any(p.auth for p in fi.parts):
#|        e["requires_auth"] = True
#|    e["added_date"] = today
#|    e["_source"] = link                  # "_" fields: build_catalog.py leaves them out of catalog.json
#|    e["_found_by"] = fi.found_by
#|    return e
#|
#|
#|ORDER = ("id", "title", "section", "kind", "title_id", "media_id", "package_type", "archive_url", "archive_parts", "size_bytes",
#|         "sha256", "sha1", "base_version", "tu_file", "requires_auth", "added_date")
#|
#|
#|def ordered(e):
#|    out = {k: e[k] for k in ORDER if k in e}
#|    out.update((k, v) for k, v in e.items() if k not in out and not k.startswith("_"))
#|    out.update((k, v) for k, v in e.items() if k not in out)
#|    return out
#|
#|
#|def merge(existing, new):
#|    """new entries into the file: a link already there is updated (its id and your words kept)"""
#|    items = [encode_entry_urls(it) for it in existing if isinstance(it, dict)]   # 1.4: older entries' links encoded too
#|    by_url = {it.get("archive_url"): it for it in items}
#|    added = updated = 0
#|    for e in new:
#|        encode_entry_urls(e)
#|        old = by_url.get(e["archive_url"])
#|        if old is None:
#|            items.append(e)
#|            by_url[e["archive_url"]] = e
#|            added += 1
#|            continue
#|        for k in ("size_bytes", "archive_parts", "sha1", "requires_auth", "_found_by", "_source"):
#|            if k in e:
#|                old[k] = e[k]
#|            elif k == "requires_auth":
#|                old.pop(k, None)
#|        for k in ("sha256", "media_id", "base_version", "tu_file", "title_id"):
#|            if k in e and not old.get(k):
#|                old[k] = e[k]
#|        updated += 1
#|    return [ordered(it) for it in items], added, updated
#|
#|
#|def safety_check(items):
#|    bad = []
#|    for it in items:
#|        for k in it:
#|            if k.lower() in BANNED_KEYS:
#|                bad.append("%s: field %s" % (it.get("id"), k))
#|        for u in [it.get("archive_url"), it.get("_source")] + list(it.get("archive_parts") or []):
#|            if isinstance(u, str) and url_secret(u):
#|                bad.append("%s: %s" % (it.get("id"), url_secret(u)))
#|    return bad
#|
#|
#|def write_json(path, doc):
#|    if os.path.exists(path):
#|        shutil.copyfile(path, path + ".bak")
#|    body = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
#|    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write(body)
#|    os.replace(path + ".part", path)
#|
#|
#|def load_build_catalog(path, out_dir):
#|    cands = [path] if path else [os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_catalog.py"),
#|                                 os.path.join(out_dir, "build_catalog.py")]
#|    for c in cands:
#|        if c and os.path.isfile(c):
#|            try:
#|                spec = importlib.util.spec_from_file_location("artemis_build_catalog", c)
#|                mod = importlib.util.module_from_spec(spec)
#|                spec.loader.exec_module(mod)
#|                if hasattr(mod, "live_check"):
#|                    return mod, c
#|            except Exception as x:          # an old or broken copy: checking is a bonus, not a must
#|                say("  (couldn't load %s to check the entries: %s)" % (c, x))
#|    return None, None
#|
#|
#|# ------------------------------------------------------------------ main
#|def main(argv=None):
#|    ap = argparse.ArgumentParser(description="Turn up to 12 of your own HTTP(S) storage links into Artemis 360 catalog entries "
#|                                             "(user_sources.json).")
#|    ap.add_argument("-o", "--output", default="user_sources.json", help="the file to write (default user_sources.json here)")
#|    ap.add_argument("--links", help="read the links from this text file instead of asking (one per line, # = comment)")
#|    ap.add_argument("--section", help="360, original_xbox, homebrew, ports or patches (asked if left out)")
#|    ap.add_argument("--kind", help="game, port, patch or homebrew (default: the section's)")
#|    ap.add_argument("--title-id", help="the base game's title ID for ports and patches")
#|    ap.add_argument("--keyword", help="for folders and items with many files: keep names with these words (-word leaves out)")
#|    ap.add_argument("--ext", help="for folders and items with many files: keep these types (zip 7z rar package)")
#|    ap.add_argument("--subfolders", action="store_true", help="also read a folder page's subfolders (one level) without asking")
#|    ap.add_argument("--hash", action="store_true", help="download and SHA-256 ports and patches that have no hash (optional: "
#|                                                        "without it they're written with no sha256)")
#|    ap.add_argument("--quick", action="store_true", help="trust item metadata sizes (no request per file)")
#|    ap.add_argument("--yes", action="store_true", help="take every default without asking")
#|    ap.add_argument("--dry-run", action="store_true", help="show what would be written, write nothing")
#|    ap.add_argument("--recheck", action="store_true",
#|                    help="also check again the files already in user_sources.json (sizes, logins) and update their entries")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--build-catalog", help="build_catalog.py to check the entries with (default: the one next to this script)")
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    TIMEOUT[0] = a.timeout
#|    asker = Asker(a.yes)
#|    say("import_sources %s - your own links -> Artemis 360 catalog entries - created by V\u00a3XN\u00d8IR" % VERSION)
#|    out = os.path.abspath(a.output)
#|    out_dir = os.path.dirname(out)
#|    try:
#|        doc = load_existing(out)
#|    except (OSError, ValueError) as x:
#|        say("%s can't be read (%s). Fix or move it first - nothing was changed." % (out, x))
#|        return 1
#|    olds = [it for it in doc["items"] if isinstance(it, dict)]
#|    known = set()                                    # every link already in the list: never checked again (unless --recheck)
#|    for it in olds:
#|        if isinstance(it.get("archive_url"), str):
#|            known.add(url_encode(it["archive_url"]))             # 1.4: compared encoded
#|        known.update(url_encode(u) for u in it.get("archive_parts") or [] if isinstance(u, str))
#|    by_source = {}
#|    for it in olds:
#|        by_source.setdefault(it.get("_source") or "", []).append(it)
#|    before = [u for u in sorted(by_source, key=lambda u: -len(by_source[u])) if u.startswith(("http://", "https://"))]
#|    if olds:
#|        say("%s has %s already, from %s:" % (os.path.basename(out), plural(len(olds), "entry", "entries"), plural(len(before), "link")))
#|        for u in before[:15]:
#|            say("  %6s  %s" % (format(len(by_source[u]), ","), short(u, 80)))
#|        if len(before) > 15:
#|            say("          ... and %d more" % (len(before) - 15))
#|        say("They stay as they are. Paste what you forgot%s." % (
#|            " - files already in the list aren't checked again" if not a.recheck else " (--recheck: links already in the list are checked again)"))
#|    say("")
#|    links = read_links(asker, a.links, before)
#|    if not links:
#|        say("No links - nothing written.")
#|        return 1
#|    today = time.strftime("%Y-%m-%d")
#|    taken = taken_ids(out_dir, doc["items"])
#|    existing_by_url = {it.get("archive_url"): it for it in doc["items"] if isinstance(it, dict)}
#|    new, last_section, skipped, kept_known = [], None, [], [0]
#|    sub_answer = [a.subfolders or None]
#|
#|    def ask_sub(n, has_files):
#|        if sub_answer[0] is None:
#|            sub_answer[0] = asker.yesno("  The folder has %s. Look inside %s too (one level down)?" % (
#|                plural(n, "subfolder"), "it" if n == 1 else "them"),
#|                                        not has_files)
#|        return sub_answer[0]
#|
#|    for no, (link, notes) in enumerate(links, 1):
#|        say("[%d/%d] %s" % (no, len(links), short(link)))
#|        for n in notes:
#|            say("  note: %s" % n)
#|        sub_answer[0] = a.subfolders or None
#|        src = expand(link, ask_sub)
#|        for n in src.notes:
#|            say("  note: %s" % n)
#|        if src.files:
#|            src.files, dropped = group_volumes(src.files)
#|            if dropped:
#|                say("  note: %s left out (RAR volumes without their first volume)" % plural(dropped, "volume"))
#|                if not src.files:
#|                    src.why = "only later volumes of a RAR set - paste the link of its first volume (.part1.rar or .rar)"
#|        if src.files and not a.recheck:
#|            had = [f for f in src.files if url_encode(f.url) in known]
#|            if had:
#|                src.files = [f for f in src.files if url_encode(f.url) not in known]
#|                kept_known[0] += len(had)
#|                say("  %s already in your list - left as %s, not checked again%s" % (
#|                    plural(len(had), "file"), "it is" if len(had) == 1 else "they are", "" if src.files else " (nothing new in this link)"))
#|                if not src.files:
#|                    say("")
#|                    continue
#|        if not src.files:
#|            say("  skipped: %s" % src.why)
#|            skipped.append((link, src.why))
#|            say("")
#|            continue
#|        files = choose_files(asker, src, a)
#|        if not files:
#|            say("  skipped: no files picked")
#|            say("")
#|            continue
#|        if len(files) + len(new) > MAX_FILES:
#|            say("  only %d more entries fit in one run - the rest of this link is left out" % (MAX_FILES - len(new)))
#|            files = files[:MAX_FILES - len(new)]
#|        if len(files) == 1 and files[0].found_by == "direct link" and files[0].ftype == "rar" and not files[0].parts:
#|            find_more_volumes(files[0])
#|            if files[0].parts:
#|                say("  found %d more volume%s of this RAR set" % (len(files[0].parts), "" if len(files[0].parts) == 1 else "s"))
#|        need = [f for f in files if not (a.quick and f.size is not None and f.found_by == "item metadata" and f.ftype != "stfs?")]
#|        if need:
#|            say("  checking %s (size, login, package header) ..." % plural(len(need), "file"))
#|            with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
#|                list(pool.map(probe, need))
#|        for f in files:
#|            if f.drop:
#|                say("  left out %s: %s" % (title_from(f.name)[:50], f.drop))
#|        files = [f for f in files if not f.drop]
#|        if not files:
#|            skipped.append((link, "nothing usable in it"))
#|            say("  skipped: nothing usable in it")
#|            say("")
#|            continue
#|        locked = [f for f in files if f.auth]
#|        tus = [f for f in files if f.stfs]
#|        rest = [f for f in files if not f.stfs]
#|        total = sum(f.size for f in files if f.size is not None)
#|        say("  %s, %s%s%s" % (plural(len(files), "file"), fmt_size(total) if total else "size unknown",
#|                              " (%d without a size)" % sum(1 for f in files if f.size is None) if total and any(f.size is None for f in files) else "",
#|                              ", %d need%s a login (lock badge)" % (len(locked), "s" if len(locked) == 1 else "") if locked else ""))
#|        for f in locked[:3]:
#|            say("    login: %s - %s" % (title_from(f.name)[:50], f.auth))
#|        for f in files:
#|            if f.note:
#|                say("    note: %s - %s" % (title_from(f.name)[:50], f.note))
#|            if f.range_ok is False and not f.auth:
#|                say("    note: %s - the server doesn't do Range: no resume or extra connections on the console" % title_from(f.name)[:50])
#|        if tus:
#|            ntu = sum(1 for f in tus if f.stfs["content_type"] == 0x000B0000)
#|            if ntu:
#|                say("  %s found by their headers (section 360, kind title_update)" % plural(ntu, "title update"))
#|            if len(tus) > ntu:                    # 1.3
#|                kinds = sorted({STFS_TYPES.get(f.stfs["content_type"], "content") for f in tus if f.stfs["content_type"] != 0x000B0000})
#|                say("  %s found by their headers (%s): they install into Content by their title ID and type" % (
#|                    plural(len(tus) - ntu, "one-file Xbox package"), ", ".join(kinds)))
#|        section = kind = title_id = None
#|        if rest:
#|            used = [section_key(it) for it in by_source.get(link, [])]
#|            last_section, section, kind = choose_section(asker, a, last_section, max(set(used) - {None}, key=used.count) if any(used) else None)
#|            if kind in ("port", "patch"):
#|                title_id = ask_title_id(asker, a, kind)
#|                for f in rest:                    # 1.2: a SHA256SUMS / .sha256 next to it, if there is one; never asked
#|                    if not f.sha256:
#|                        find_sha256(f, blind=True)
#|                can = [f for f in rest if not f.sha256 and not f.auth] if a.hash else []
#|                for f in can:                     # --hash only
#|                    try:
#|                        hash_file(f)
#|                    except LoginRedirect:
#|                        say("    couldn't hash %s: it sends you to a sign-in page" % title_from(f.name)[:50])
#|                    except (urllib.error.URLError, OSError, ValueError) as x:
#|                        say("    couldn't hash %s: %s" % (title_from(f.name)[:50], x))
#|            else:
#|                for f in rest:
#|                    if not f.sha256 and (f.listed_sums or f.found_by in ("direct link", "folder page")):
#|                        find_sha256(f, blind=f.found_by == "direct link")
#|        for f in files:
#|            old = existing_by_url.get(f.url)
#|            e = make_entry(f, section, kind, title_id, today, link)
#|            if old and old.get("id"):
#|                e["id"] = old["id"]
#|                e["added_date"] = old.get("added_date") or today
#|            else:
#|                e["id"] = make_id(e["title"], f.url, taken)
#|                taken.add(e["id"])
#|            new.append(ordered(e))
#|        say("")
#|    if not new:
#|        say("Nothing new to add%s - nothing written." % (" (%s already in your list)" % plural(kept_known[0], "file") if kept_known[0] else ""))
#|        return 1
#|    items, added, updated = merge(doc["items"], new)
#|    bad = safety_check(items)
#|    if bad:
#|        say("Stopped before writing: something that looks like a login is in an entry (%s). Nothing was written." % "; ".join(bad[:3]))
#|        return 1
#|    bc, bc_path = load_build_catalog(a.build_catalog, out_dir)
#|    problems = 0
#|    if bc:
#|        new_ids = {e["id"] for e in new}
#|        for it in items:
#|            if it.get("id") not in new_ids:
#|                continue
#|            _, errs, warns = bc.live_check(dict(it), it["id"] + ".json")
#|            warns = [w for w in warns if not w.startswith(("no sha256 or sha1", "no size_bytes"))]
#|            if errs:
#|                problems += 1
#|                say("  %s: %s" % (it["id"], "; ".join(errs)))
#|            for w in warns:
#|                say("  %s: note: %s" % (it["id"], w))
#|    say("Entries: %d new, %d updated, %d kept as they were (%s in %s)%s." % (
#|        added, updated, len(items) - added - updated, plural(len(items), "entry", "entries"), os.path.basename(out),
#|        "; %s found already in the list weren't checked again" % plural(kept_known[0], "file") if kept_known[0] else ""))
#|    nauth = sum(1 for e in new if e.get("requires_auth"))
#|    nosize = sum(1 for e in new if "size_bytes" not in e)
#|    if nauth:
#|        say("  %d need%s a login: on the console %s a lock and %s the login in Hdd1:\\Artemis360\\auth.cfg "
#|            "(Settings > Network > Server logins on your phone/PC)." % (nauth, "s" if nauth == 1 else "", "it shows" if nauth == 1 else
#|                                                                         "they show", "uses" if nauth == 1 else "use"))
#|    if nosize:
#|        say("  %d without a size: the console's free-space check is skipped for them." % nosize)
#|    if problems:
#|        say("  %s that build_catalog.py would stop on - fix them in %s (or paste their links again)." % (
#|            plural(problems, "entry", "entries"), os.path.basename(out)))
#|    if skipped:
#|        say("  %s skipped (above)." % plural(len(skipped), "link"))
#|    if a.dry_run:
#|        say("Dry run: nothing written.")
#|        return 0
#|    if not a.yes and not asker.yesno("Write %s?" % os.path.basename(out), True):
#|        say("Nothing written.")
#|        return 1
#|    doc_out = {"schema": SCHEMA,
#|               "about": "Your own links for Artemis 360, made by import_sources.py %s (created by V\u00a3XN\u00d8IR). "
#|                        "build_catalog.py local adds them to local_catalog\\Artemis360\\catalog.json (or with --out . to the "
#|                        "folder's own catalog.json). Never put a login, cookie or token in here." % VERSION,
#|               "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "items": items}
#|    write_json(out, doc_out)
#|    say("Wrote %s (%s)." % (out, plural(len(items), "entry", "entries")))
#|    say("Next: build_local.bat (py build_catalog.py local .) makes local_catalog\\Artemis360\\catalog.json for your USB drive.")
#|    return 0
#|
#|
#|if __name__ == "__main__":
#|    try:
#|        sys.exit(main())
#|    except KeyboardInterrupt:
#|        print("\nStopped - nothing was written.")
#|        sys.exit(130)
#@end import_sources.py

#@tool import_dlc.py version=1.0 sha256=90eaaaa07946ed53dd0cfd58b45f393707a4a032385f12e793c3674e728b5aac lines=841
#|#!/usr/bin/env python3
#|"""
#|import_dlc.py - turn up to 12 HTTP(S) links to Xbox 360 add-on packages (DLC, content type 00000002) into Artemis
#|360 add-on entries for dlc.json (schema "artemis.dlc/1"). Python 3 standard library only. Created by V\u00a3XN\u00d8IR.
#|
#|    py import_dlc.py                    (asks for the links, then a few questions)
#|    import_dlc.bat                      (the same, from the catalog folder)
#|    py import_dlc.py --to-entries-dlc   (one file per add-on in entries_dlc\\<title ID>\\, for build_dlc.bat)
#|
#|It works like import_sources.py and reads links with it, so keep the two side by side (import_sources.py 1.4 or
#|later). Paste 1 to 12 links, one per line, and finish with a blank line. Each link can be:
#|
#|  a) a direct file: a .zip, .7z or .rar holding one game's add-ons, or one raw add-on package (LIVE/PIRS, no
#|     extension or .pirs / .live / .con / .stfs);
#|  b) a folder page from an HTTP server (Apache, nginx, lighttpd, IIS "index of" pages, or nginx's JSON listing):
#|     the archives and packages in it (subfolders one level down, asked);
#|  c) an item metadata link that answers JSON with a "files" list: https://host/metadata/<id> (a
#|     https://host/details/<id> link is read from /metadata/<id>); each file is https://host/download/<id>/<name>.
#|
#|Index and system files (_meta.xml, _files.xml, *.sqlite, thumbnails, .torrent, SHA256SUMS, README, LICENSE ...),
#|the parent-folder, sort and other-site links of a folder page, and anything that isn't an archive or a package are
#|left out. A link with many files lets you keep some: by words in the name (word, -word leaves out), by type, or by
#|number (1-5,8).
#|
#|Title IDs and names
#|  - An archive named "<Game title>_<title ID>.zip" gives both: "Alan Wake_4D530805.zip" -> "Alan Wake", 4D530805;
#|    "\u30b5\u30a4\u30b3\u30d6\u30ec\u30a4\u30af_425307F7.zip" works the same way (any language). Otherwise the title ID can come from a folder in
#|    the link (".../4D530805/Pack 1.zip", ".../Alan Wake (4D530805)/Pack 1.zip") or the item's own title. You're asked
#|    only for the files that have none (one title ID for all of them, or one each; Enter leaves them out).
#|  - A raw package is read by its header (one Range request): title ID, name and game name come from it. Only add-ons
#|    are taken - content type 00000002 (--allow-type adds themes 00030000, gamer pictures 00020000, avatar items
#|    00009000). Title updates (000B0000), games (00007000 Games on Demand, Arcade, demos ...) go through
#|    import_sources.bat instead; CON packages (signed by a console) are refused.
#|  - Left out with the reason: a RAR split in volumes (x.part1.rar, x.rar + x.r00 ...) - the store's add-on
#|    downloads take one file, so repack it as one .zip / .7z / .rar; an SVOD add-on kept as one file (its .data
#|    folder is missing); a file that's already in your list or in the published dlc.json.
#|
#|Logins: as import_sources.py - nothing here signs in, and no login, cookie or token is ever written. A link that
#|answers 401/403, sends you to a sign-in page, gives a sign-in page instead of the file, or is marked restricted /
#|private in its metadata gets "requires_auth": true; tokens in a link (?token=, signatures, keys ...) are taken out
#|of it and user:password@ links are refused.
#|
#|Links: UTF-8 percent-encoded the same way as import_sources.py 1.4 (spaces, \u2122, \u00ae, accents, Japanese, Korean ...
#|become %XX; a %XX already in the link stays as it is, never %25XX; an international host name gets its xn-- form).
#|sha1 and sizes come from item metadata or the server (HEAD / Range); a SHA256SUMS listing or <file>.sha256 next
#|to a file gives the sha256.
#|
#|Where they go
#|  - Default: user_dlc_sources.json ("artemis.user_dlc_sources/1", one item per add-on, written through .part with a
#|    .bak of the old file), and .gitignore gets a user_dlc_sources.json line: it stays on your PC.
#|    build_local.bat (build_catalog.py local) merges it with the folder's dlc.json into
#|    local_catalog\\Artemis360\\dlc.json for your USB drive; the folder's own dlc.json and entries_dlc\\ are never
#|    changed by that.
#|  - --to-entries-dlc: entries_dlc\\<title ID>\\<id>.json instead, one file per add-on; build_dlc.bat puts them in the
#|    folder's dlc.json - the public one, pushed with the repo.
#|
#|Adding to it: run it again and paste only what you forgot - what's already in your list stays as it is and isn't
#|checked again. It lists the links you used before; paste one again (or type  again  to go through all of them) and
#|you only see its files that aren't in your list yet. --recheck checks those again too (sizes, logins) and updates
#|their entries (ids, names and your own edits kept).
#|"""
#|import argparse, codecs, concurrent.futures, hashlib, importlib.util, json, os, re, sys, time, urllib.error, urllib.parse
#|
#|VERSION = "1.0"
#|SCHEMA = "artemis.user_dlc_sources/1"
#|DLC_SCHEMA = "artemis.dlc/1"
#|DEFAULT_OUT = "user_dlc_sources.json"
#|ENTRIES_DIR = "entries_dlc"
#|CONTENT_ROOT = "Hdd1:\\Content\\0000000000000000"
#|DLC_HEAD = 0x1712                # through the game's name (0x1691 + 0x80): one Range request per raw package
#|CT_DLC = 0x00000002
#|CT_TU = 0x000B0000
#|EXTRA_TYPES = {0x00030000: "theme", 0x00020000: "gamer_picture", 0x00009000: "avatar_item"}   # --allow-type
#|ID_MAX = 64                      # the store's ART_DLC_ID_MAX
#|NAME_MAX = 200                   # the store's ART_DLC_NAME_MAX (bytes)
#|FILES_MAX = 16                   # the store's ART_DLC_MAX_FILES
#|GITIGNORE_LINES = ("user_dlc_sources.json", "user_dlc_sources.json.bak")
#|ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
#|HEX8 = re.compile(r"^[0-9A-Fa-f]{8}$")
#|HEX8_TOKEN = re.compile(r"(?<![0-9A-Za-z])([0-9A-Fa-f]{8})(?![0-9A-Za-z])")
#|# "Alan Wake_4D530805", "Alan Wake (4D530805)", "Alan Wake - 4D530805", "[4D530805]"
#|NAME_TID_END = re.compile(r"^(?P<name>.*?)[\s_.\-]*[\[(]?(?<![0-9A-Za-z])(?P<tid>[0-9A-Fa-f]{8})[\])]?$")
#|DATE_LIKE = re.compile(r"^(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")
#|SUMS_NAMES = ("SHA256SUMS", "sha256sums.txt", "SHA256SUMS.txt")
#|
#|
#|def _load_import_sources():
#|    """import_sources.py from this script's folder: the link reading, URL encoding and login rules are its own"""
#|    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "import_sources.py")
#|    if not os.path.isfile(path):
#|        return None, "import_sources.py isn't next to import_dlc.py (%s) - keep the two together" % os.path.dirname(path)
#|    try:
#|        spec = importlib.util.spec_from_file_location("artemis_import_sources", path)
#|        mod = importlib.util.module_from_spec(spec)
#|        spec.loader.exec_module(mod)
#|    except Exception as x:                       # a broken copy: say so instead of a traceback
#|        return None, "import_sources.py next to import_dlc.py can't be loaded (%s)" % x
#|    try:
#|        ver = tuple(int(p) for p in str(getattr(mod, "VERSION", "0")).split("."))
#|    except ValueError:
#|        ver = (0,)
#|    if ver < (1, 4) or not hasattr(mod, "url_encode"):
#|        return None, "import_sources.py next to import_dlc.py is %s - import_dlc.py needs 1.4 or later" % getattr(mod, "VERSION", "?")
#|    return mod, ""
#|
#|
#|I, I_ERROR = _load_import_sources()
#|
#|
#|def say(s=""):
#|    if I:
#|        I.say(s)
#|    else:
#|        print(s, flush=True)
#|
#|
#|# ------------------------------------------------------------------ names and title IDs
#|def tid_ok(t):
#|    """an 8-hex token that can be a title ID: not 00000000 / FFFFFFFF, has a digit (every publisher code does), not a date"""
#|    return bool(t) and HEX8.match(t) is not None and re.search(r"\d", t) is not None and \
#|        t.upper() not in ("00000000", "FFFFFFFF") and not DATE_LIKE.match(t)
#|
#|
#|def tidy(text):
#|    t = text.replace("_", " ")
#|    t = re.sub(r"[\[(]\s*[\])]", " ", t)                 # brackets left empty
#|    t = re.sub(r"\s+", " ", t).strip(" -_.,;:[](){}")
#|    return t
#|
#|
#|def stem_of(name):
#|    base = urllib.parse.unquote(name).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
#|    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
#|    return re.sub(r"\.(zip|7z|rar|pirs|live|con|stfs)$", "", base, flags=re.I)
#|
#|
#|def parse_name(text):
#|    """'Alan Wake_4D530805.zip' -> ('Alan Wake', '4D530805', True); a title ID elsewhere in the name -> (name without
#|    it, ID, False); none -> (clean name, '', False). The third value: the ID ended the name (the name is the game's)."""
#|    stem = stem_of(text)
#|    m = NAME_TID_END.match(stem)
#|    if m and tid_ok(m.group("tid")):
#|        return tidy(m.group("name")), m.group("tid").upper(), True
#|    toks = [mm for mm in HEX8_TOKEN.finditer(stem) if tid_ok(mm.group(1))]
#|    if toks:
#|        mm = toks[-1]
#|        return tidy(stem[:mm.start()] + " " + stem[mm.end():]), mm.group(1).upper(), False
#|    return tidy(stem), "", False
#|
#|
#|def game_hint(name):
#|    """a folder's or item's name as the game's name - not when it reads like a slug (xbox360-dlc)"""
#|    return name if name and (" " in name or not re.fullmatch(r"[A-Za-z0-9._-]+", name)) else ""
#|
#|
#|def tid_from_link(url, src_label=""):
#|    """a title ID from the link's folders (nearest first) or the item's own title -> (ID, game name hint)"""
#|    segs = [s for s in urllib.parse.unquote(urllib.parse.urlsplit(url).path).split("/") if s][:-1]
#|    for seg in reversed(segs):
#|        if seg.lower() in ("download", "metadata", "details", "files"):
#|            continue
#|        name, tid, _ = parse_name(seg)
#|        if tid:
#|            return tid, game_hint(name)
#|    if src_label:
#|        name, tid, _ = parse_name(src_label)
#|        if tid:
#|            return tid, game_hint(name)
#|    return "", ""
#|
#|
#|def cut(text, limit=NAME_MAX):
#|    return I.utf8_cut(text, limit) if text else text
#|
#|
#|def known_games(repo):
#|    """title ID -> game name from the folder's catalog.json (game entries, game_title, title updates' titles) and
#|    games_index.json (pull_titles.bat) - only to show names; nothing depends on them"""
#|    names = {}
#|    tu = re.compile(r"\s*(?:\u00b7|-|\u2013|:)?\s*(?:Title Update|TU)\s*#?\s*\d+\s*$", re.I)
#|    try:
#|        with open(os.path.join(repo, "catalog.json"), encoding="utf-8-sig") as f:
#|            cat = json.load(f)
#|        for it in cat.get("items") or []:
#|            if not isinstance(it, dict) or not isinstance(it.get("title_id"), str) or not HEX8.match(it["title_id"]):
#|                continue
#|            t = it["title_id"].upper()
#|            if isinstance(it.get("game_title"), str) and it["game_title"].strip():
#|                names[t] = it["game_title"].strip()
#|            elif it.get("kind", "game") == "game" and isinstance(it.get("title"), str) and t not in names:
#|                names[t] = it["title"].strip()
#|            elif it.get("kind") == "title_update" and isinstance(it.get("title"), str) and tu.search(it["title"]):
#|                names.setdefault(t, tu.sub("", it["title"]).strip())
#|    except (OSError, ValueError, AttributeError):
#|        pass
#|    try:
#|        with open(os.path.join(repo, "games_index.json"), encoding="utf-8-sig") as f:
#|            idx = json.load(f)
#|        for t in idx.get("titles") or []:
#|            if isinstance(t, dict) and isinstance(t.get("title_id"), str) and HEX8.match(t["title_id"]) and t.get("title"):
#|                names.setdefault(t["title_id"].upper(), str(t["title"]).strip())
#|    except (OSError, ValueError, AttributeError):
#|        pass
#|    return names
#|
#|
#|# ------------------------------------------------------------------ raw packages
#|def utf16be(b, off, size):
#|    if len(b) < off + 2:
#|        return ""
#|    return b[off:off + size].decode("utf-16-be", "replace").split("\x00", 1)[0].strip()
#|
#|
#|def probe(fi, allowed):
#|    """sizes, logins and a raw package's header; fi.drop = why it's left out"""
#|    if fi.ftype != "stfs?":
#|        I.probe(fi)                              # HEAD / Range: size, login, a web page instead of the file
#|        return
#|    r = I.http(fi.url, rng="bytes=0-%d" % (DLC_HEAD - 1), cap=DLC_HEAD)
#|    why = I.auth_reason(r)
#|    if why:
#|        fi.drop = "it %s, so its header can't be read to see what it is" % why
#|        return
#|    if r.status not in (200, 206):
#|        fi.drop = r.note or "HTTP %s" % r.status
#|        return
#|    h = I.stfs_header(r.body)
#|    if not h:
#|        fi.drop = "not an Xbox package (no LIVE/PIRS header)"
#|        return
#|    ct = h["content_type"]
#|    kind = I.STFS_TYPES.get(ct, "content of type %08X" % ct)
#|    if h["magic"] == "CON":
#|        fi.drop = "a CON package (signed by a console) - add-ons have to be official LIVE or PIRS packages"
#|        return
#|    if ct == CT_TU:
#|        fi.drop = "a title update (000B0000): those go in the main catalog - import_sources.bat"
#|        return
#|    if ct in I.GOD_TYPES or ct in (0x000D0000, 0x00080000, 0x00001000, 0x000E0000, 0x02000000):
#|        fi.drop = "a game (%s, %08X): games go in the main catalog - import_sources.bat" % (kind, ct)
#|        return
#|    if ct in I.PROFILE_TYPES:
#|        fi.drop = "a %s: it belongs in a profile's folder, not with add-ons" % kind
#|        return
#|    if ct != CT_DLC and ct not in allowed:
#|        if ct in EXTRA_TYPES:
#|            fi.drop = "a %s (%08X), not DLC - --allow-type %08X takes those" % (kind, ct, ct)
#|        else:
#|            fi.drop = "%s (%08X), not an add-on" % (kind, ct)
#|        return
#|    why = I.stfs_problem(h, r.size)
#|    if why:
#|        fi.drop = "an add-on package, but %s" % why
#|        return
#|    h["content_id"] = r.body[0x32C:0x340].hex().upper()
#|    h["title_name"] = utf16be(r.body, 0x1691, 0x80)
#|    fi.stfs = h
#|    fi.size = r.size or fi.size
#|    fi.range_ok = r.status == 206
#|
#|
#|def raw_file_name(fi):
#|    """the name the store gives a raw package: the link's file name if it fits FATX, else the header's content ID"""
#|    base = urllib.parse.unquote(fi.name).replace("\\", "/").rsplit("/", 1)[-1]
#|    if I.FATX_NAME.match(base) and not base.endswith((" ", ".")):
#|        return base
#|    return fi.stfs["content_id"]
#|
#|
#|# ------------------------------------------------------------------ title IDs for files that have none
#|def ask_title_ids(asker, a, missing):
#|    """missing: [(FileItem, info)]; fills info["tid"] (or leaves "" = left out)"""
#|    if not missing:
#|        return
#|    if a.title_id:
#|        v = a.title_id.strip()
#|        if HEX8.match(v) and v.upper() not in ("00000000", "FFFFFFFF"):
#|            for _, info in missing:
#|                info["tid"] = v.upper()
#|            say("  %s without a title ID in the name or link: --title-id %s used" % (I.plural(len(missing), "file"), v.upper()))
#|            return
#|        say("  --title-id %r isn't 8 hex digits - files without a title ID are left out" % v)
#|        return
#|    say("  %s with no title ID in the name, the link's folders or the item's title:" % I.plural(len(missing), "file"))
#|    for fi, _ in missing[:10]:
#|        say("      %s" % I.title_from(fi.name)[:70])
#|    if len(missing) > 10:
#|        say("      ... and %d more" % (len(missing) - 10))
#|    if asker.yes:
#|        say("  --yes: left out (give --title-id to keep them)")
#|        return
#|    while True:
#|        v = asker.ask("  Title ID for %s (8 hex digits), \"each\" to give one per file, or Enter to leave %s out: " % (
#|            "it" if len(missing) == 1 else "all of them", "it" if len(missing) == 1 else "them"), "").strip()
#|        if not v:
#|            return
#|        if HEX8.match(v) and v.upper() not in ("00000000", "FFFFFFFF"):
#|            for _, info in missing:
#|                info["tid"] = v.upper()
#|            return
#|        if v.lower() == "each":
#|            for fi, info in missing:
#|                while True:
#|                    w = asker.ask("    %s - title ID (Enter = leave it out): " % I.title_from(fi.name)[:50], "").strip()
#|                    if not w or (HEX8.match(w) and w.upper() not in ("00000000", "FFFFFFFF")):
#|                        info["tid"] = w.upper()
#|                        break
#|                    say("    %r isn't 8 hex digits (e.g. 4D530805)." % w)
#|            return
#|        say("  %r isn't 8 hex digits (e.g. 4D530805)." % v)
#|
#|
#|# ------------------------------------------------------------------ entries
#|def make_id(tid, name, url, taken, prefix):
#|    sl = (I.slug(name)[:40].strip("-._") or "addon")
#|    base = ("%s%s-%s" % (prefix, tid.lower(), sl))[:ID_MAX].rstrip("-._")
#|    if base not in taken:
#|        return base
#|    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
#|    cand, n = base[:ID_MAX - 7].rstrip("-._") + "-" + h[:6], 6
#|    while cand in taken and n < 40:
#|        n += 2
#|        cand = base[:ID_MAX - 1 - n].rstrip("-._") + "-" + h[:n]
#|    return cand
#|
#|
#|def make_entry(fi, info, today, link):
#|    tid, ct = info["tid"], info["ct"]
#|    e = {"title_id": tid}
#|    if info.get("game"):
#|        e["game_title"] = cut(info["game"])
#|    e["name"] = cut(info["name"]) or "Add-on %s" % tid
#|    if ct != CT_DLC:
#|        e["kind"] = EXTRA_TYPES.get(ct, "dlc")
#|    e["content_type"] = "%08X" % ct
#|    e["install_path"] = "%s\\%s\\%08X\\" % (CONTENT_ROOT, tid, ct)
#|    e["package_type"] = "raw" if fi.stfs else fi.ftype
#|    e["archive_url"] = I.url_encode(fi.url)                    # UTF-8 percent-encoded, %XX never doubled
#|    if fi.size is not None:
#|        e["size_bytes"] = fi.size
#|    if fi.sha256:
#|        e["sha256"] = fi.sha256.lower()
#|    if fi.sha1:
#|        e["sha1"] = fi.sha1.upper()
#|    if fi.stfs:
#|        e["files"] = [raw_file_name(fi)]                       # where the store's "installed" check looks
#|        e["magic"] = fi.stfs["magic"]
#|    else:
#|        e["inspected"] = False                                 # an archive: its packages weren't looked at here
#|    if fi.auth:
#|        e["requires_auth"] = True
#|    e["added_date"] = today
#|    e["_source"] = link                                        # "_" fields: left out of dlc.json
#|    e["_found_by"] = fi.found_by
#|    return e
#|
#|
#|ORDER = ("id", "title_id", "game_title", "name", "kind", "content_type", "install_path", "package_type", "archive_url",
#|         "size_bytes", "sha256", "sha1", "files", "magic", "inspected", "requires_auth", "added_date")
#|
#|
#|def ordered(e):
#|    out = {k: e[k] for k in ORDER if k in e}
#|    out.update((k, v) for k, v in e.items() if k not in out and not k.startswith("_"))
#|    out.update((k, v) for k, v in e.items() if k not in out)
#|    return out
#|
#|
#|def check_entry(e):
#|    """the store's own rules for a dlc.json item (core dlc.c parse_item) -> [problems]"""
#|    bad = []
#|    if not isinstance(e.get("id"), str) or not ID_RE.match(e["id"]):
#|        bad.append("id: missing or not a-z 0-9 . _ - (64 at most)")
#|    if not isinstance(e.get("title_id"), str) or not HEX8.match(e["title_id"]) or e["title_id"].upper() in ("00000000", "FFFFFFFF"):
#|        bad.append("title_id: not 8 hex digits")
#|    try:
#|        ct = int(str(e.get("content_type", "00000002")), 16)
#|    except ValueError:
#|        ct = -1
#|    if ct not in (CT_DLC,) + tuple(EXTRA_TYPES):
#|        bad.append("content_type: not an add-on type")
#|    elif isinstance(e.get("title_id"), str) and e.get("install_path") and \
#|            e["install_path"].replace("/", "\\").rstrip("\\").lower() != ("%s\\%s\\%08X" % (CONTENT_ROOT, e["title_id"], ct)).lower():
#|        bad.append("install_path: isn't Hdd1:\\Content\\0000000000000000\\<title ID>\\<content type>\\")
#|    u = e.get("archive_url")
#|    if not isinstance(u, str) or not re.match(r"https?://", u, re.I):
#|        bad.append("archive_url: not an http(s) link")
#|    elif I.url_secret(u):
#|        bad.append("archive_url: %s" % I.url_secret(u))
#|    if e.get("package_type") not in ("raw", "zip", "7z", "rar"):
#|        bad.append("package_type: not raw, zip, 7z or rar")
#|    if e.get("sha256") and not re.match(r"^[0-9a-fA-F]{64}$", str(e["sha256"])):
#|        bad.append("sha256: not 64 hex digits")
#|    if "files" in e and (not isinstance(e["files"], list) or len(e["files"]) > FILES_MAX or
#|                         not all(isinstance(x, str) and I.FATX_NAME.match(x) for x in e["files"])):
#|        bad.append("files: a name that doesn't fit FATX")
#|    if isinstance(e.get("name"), str) and len(e["name"].encode("utf-8")) > NAME_MAX:
#|        bad.append("name: longer than %d bytes" % NAME_MAX)
#|    return bad
#|
#|
#|def merge(existing, new):
#|    """new entries into the list: a link already there is updated (its id, name and added_date kept)"""
#|    items = [I.encode_entry_urls(it) for it in existing if isinstance(it, dict)]
#|    by_url = {it.get("archive_url"): it for it in items}
#|    added = updated = 0
#|    for e in new:
#|        I.encode_entry_urls(e)
#|        old = by_url.get(e["archive_url"])
#|        if old is None:
#|            items.append(e)
#|            by_url[e["archive_url"]] = e
#|            added += 1
#|            continue
#|        for k in ("size_bytes", "sha1", "requires_auth", "files", "magic", "inspected", "_found_by", "_source"):
#|            if k in e:
#|                old[k] = e[k]
#|            elif k in ("requires_auth", "inspected"):
#|                old.pop(k, None)
#|        for k in ("sha256", "title_id", "game_title", "install_path", "content_type"):
#|            if k in e and not old.get(k):
#|                old[k] = e[k]
#|        updated += 1
#|    return [ordered(it) for it in items], added, updated
#|
#|
#|# ------------------------------------------------------------------ files on disk
#|def load_user_file(path):
#|    if not os.path.exists(path):
#|        return {"schema": SCHEMA, "items": []}
#|    with open(path, encoding="utf-8-sig") as f:
#|        doc = json.load(f)
#|    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
#|        raise ValueError("it isn't an %s file (no \"items\" list)" % SCHEMA)
#|    if doc.get("schema") not in (None, SCHEMA):
#|        raise ValueError("its schema is %r, not %s" % (doc.get("schema"), SCHEMA))
#|    return doc
#|
#|
#|def load_entries_dir(edir):
#|    """entries_dlc\\**\\*.json -> [(path, entry)]"""
#|    out = []
#|    if not os.path.isdir(edir):
#|        return out
#|    for dirpath, dirnames, filenames in os.walk(edir):
#|        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
#|        for fn in sorted(filenames, key=str.lower):
#|            if fn.lower().endswith(".json") and not fn.startswith("."):
#|                p = os.path.join(dirpath, fn)
#|                try:
#|                    with open(p, encoding="utf-8-sig") as f:
#|                        e = json.load(f)
#|                except (OSError, ValueError) as x:
#|                    say("  note: %s can't be read (%s) - left as it is" % (os.path.relpath(p, edir), x))
#|                    continue
#|                if isinstance(e, dict):
#|                    out.append((p, e))
#|    return out
#|
#|
#|def published_dlc(repo):
#|    """the folder's own dlc.json -> (its links, encoded; its item ids)"""
#|    urls, ids = set(), set()
#|    try:
#|        with open(os.path.join(repo, "dlc.json"), encoding="utf-8-sig") as f:
#|            doc = json.load(f)
#|        base = doc.get("base_url") if isinstance(doc.get("base_url"), str) else ""
#|        for t in (doc.get("titles") or {}).values():
#|            for it in (t.get("items") or []) if isinstance(t, dict) else []:
#|                if not isinstance(it, dict):
#|                    continue
#|                u = it.get("archive_url")
#|                if isinstance(u, str) and u:
#|                    if base and not urllib.parse.urlsplit(u).scheme:
#|                        u = urllib.parse.urljoin(base, u)
#|                    urls.add(I.url_encode(u))
#|                if isinstance(it.get("id"), str):
#|                    ids.add(it["id"])
#|    except (OSError, ValueError, AttributeError):
#|        pass
#|    return urls, ids
#|
#|
#|def write_bytes(path, data):
#|    with open(path + ".part", "wb") as f:
#|        f.write(data)
#|    os.replace(path + ".part", path)
#|
#|
#|def ensure_gitignore(repo, dry):
#|    """user_dlc_sources.json (+ .bak) in .gitignore, keeping its BOM and line ends -> (lines added, git tracks it already)"""
#|    path = os.path.join(repo, ".gitignore")
#|    try:
#|        with open(path, "rb") as f:
#|            raw = f.read()
#|    except OSError:
#|        raw = b""
#|    bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
#|    text = raw[len(bom):].decode("utf-8", "replace")
#|    nl = "\r\n" if "\r\n" in text else "\n"
#|    have = {ln.strip().lstrip("/") for ln in text.splitlines()}
#|    add = [ln for ln in GITIGNORE_LINES if ln not in have]
#|    tracked = False
#|    try:
#|        with open(os.path.join(repo, ".git", "index"), "rb") as f:
#|            tracked = GITIGNORE_LINES[0].encode() + b"\x00" in f.read()
#|    except OSError:
#|        pass
#|    if add and not dry:
#|        body = text
#|        if body and not body.endswith("\n"):
#|            body += nl
#|        if body:
#|            body += nl
#|        body += "# your own add-on links (import_dlc.py): they stay on your PC" + nl + nl.join(add) + nl
#|        write_bytes(path, bom + body.encode("utf-8"))
#|    return add, tracked
#|
#|
#|# ------------------------------------------------------------------ main
#|def main(argv=None):
#|    ap = argparse.ArgumentParser(description="Turn up to 12 HTTP(S) links to Xbox 360 add-on packages (DLC) into Artemis 360 "
#|                                             "add-on entries (user_dlc_sources.json, or entries_dlc\\ with --to-entries-dlc).",
#|                                 epilog="Created by V\u00a3XN\u00d8IR.")
#|    ap.add_argument("-o", "--output", default=DEFAULT_OUT, help="the file to write (default %(default)s here)")
#|    ap.add_argument("--to-entries-dlc", action="store_true",
#|                    help="write entries_dlc\\<title ID>\\<id>.json files for build_dlc.bat (the public dlc.json) instead")
#|    ap.add_argument("--entries-dir", default=ENTRIES_DIR, help="the folder --to-entries-dlc writes (default %(default)s)")
#|    ap.add_argument("--links", help="read the links from this text file instead of asking (one per line, # = comment)")
#|    ap.add_argument("--title-id", help="the title ID for files that have none in their name or link (asked if left out)")
#|    ap.add_argument("--allow-type", action="append", metavar="HEX",
#|                    help="also take raw packages of this add-on type: 00030000 themes, 00020000 gamer pictures, 00009000 avatar items")
#|    ap.add_argument("--keyword", help="for folders and items with many files: keep names with these words (-word leaves out)")
#|    ap.add_argument("--ext", help="for folders and items with many files: keep these types (zip 7z rar package)")
#|    ap.add_argument("--subfolders", action="store_true", help="also read a folder page's subfolders (one level) without asking")
#|    ap.add_argument("--quick", action="store_true", help="trust item metadata sizes (no request per archive)")
#|    ap.add_argument("--yes", action="store_true", help="take every default without asking")
#|    ap.add_argument("--dry-run", action="store_true", help="show what would be written, write nothing")
#|    ap.add_argument("--recheck", action="store_true", help="also check again the files already in your list and update their entries")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    if I is None:
#|        print("import_dlc %s: %s. Nothing was written." % (VERSION, I_ERROR))
#|        return 1
#|    allowed = set()
#|    for t in a.allow_type or []:
#|        try:
#|            v = int(t, 16)
#|        except ValueError:
#|            v = -1
#|        if v not in EXTRA_TYPES:
#|            say("--allow-type %s: only %s" % (t, ", ".join("%08X (%s)" % kv for kv in sorted(EXTRA_TYPES.items()))))
#|            return 1
#|        allowed.add(v)
#|    I.TIMEOUT[0] = a.timeout
#|    asker = I.Asker(a.yes)
#|    say("import_dlc %s - add-on (DLC) links -> Artemis 360 add-on entries - created by V\u00a3XN\u00d8IR" % VERSION)
#|    entries_mode = a.to_entries_dlc
#|    if entries_mode:
#|        edir = os.path.abspath(a.entries_dir)
#|        repo = os.path.dirname(edir)
#|        olds_paths = load_entries_dir(edir)
#|        olds = [e for _, e in olds_paths]
#|        try:
#|            where = os.path.relpath(edir) if not os.path.relpath(edir).startswith("..") else edir
#|        except ValueError:                           # another drive (Windows)
#|            where = edir
#|        doc = None
#|    else:
#|        out = os.path.abspath(a.output)
#|        repo = os.path.dirname(out)
#|        try:
#|            doc = load_user_file(out)
#|        except (OSError, ValueError) as x:
#|            say("%s can't be read (%s). Fix or move it first - nothing was changed." % (out, x))
#|            return 1
#|        olds = [it for it in doc["items"] if isinstance(it, dict)]
#|        where = os.path.basename(out)
#|    known = set()                                    # every link already in the list: never checked again (unless --recheck)
#|    for it in olds:
#|        if isinstance(it.get("archive_url"), str):
#|            known.add(I.url_encode(it["archive_url"]))
#|    pub_urls, pub_ids = published_dlc(repo)
#|    games = known_games(repo)
#|    by_source = {}
#|    for it in olds:
#|        by_source.setdefault(it.get("_source") or "", []).append(it)
#|    before = [u for u in sorted(by_source, key=lambda u: -len(by_source[u])) if u.startswith(("http://", "https://"))]
#|    if entries_mode:
#|        say("--to-entries-dlc: one file per add-on in %s\\<title ID>\\ - build_dlc.bat puts them in the folder's (public) dlc.json." % where)
#|    if olds:
#|        say("%s has %s already, from %s:" % (where, I.plural(len(olds), "add-on"), I.plural(len(before), "link")))
#|        for u in before[:15]:
#|            say("  %6s  %s" % (format(len(by_source[u]), ","), I.short(u, 80)))
#|        if len(before) > 15:
#|            say("          ... and %d more" % (len(before) - 15))
#|        say("They stay as they are. Paste what you forgot%s." % (
#|            " - files already in the list aren't checked again" if not a.recheck else " (--recheck: links already in the list are checked again)"))
#|    say("")
#|    links = I.read_links(asker, a.links, before)
#|    if not links:
#|        say("No links - nothing written.")
#|        return 1
#|    today = time.strftime("%Y-%m-%d")
#|    taken = {str(it.get("id")) for it in olds if it.get("id")} | pub_ids
#|    existing_by_url = {I.url_encode(it["archive_url"]): it for it in olds if isinstance(it.get("archive_url"), str)}
#|    new, skipped, kept_known, in_public = [], [], [0], [0]
#|    sub_answer = [a.subfolders or None]
#|    prefix = "" if entries_mode else I.ID_PREFIX
#|
#|    def ask_sub(n, has_files):
#|        if sub_answer[0] is None:
#|            sub_answer[0] = asker.yesno("  The folder has %s. Look inside %s too (one level down)?" % (
#|                I.plural(n, "subfolder"), "it" if n == 1 else "them"), not has_files)
#|        return sub_answer[0]
#|
#|    for no, (link, notes) in enumerate(links, 1):
#|        say("[%d/%d] %s" % (no, len(links), I.short(link)))
#|        for n in notes:
#|            say("  note: %s" % n)
#|        sub_answer[0] = a.subfolders or None
#|        src = I.expand(link, ask_sub)
#|        for n in src.notes:
#|            say("  note: %s" % n)
#|        multi = []
#|        if src.files:
#|            src.files, dropped = I.group_volumes(src.files)
#|            if dropped:
#|                say("  note: %s left out (RAR volumes without their first volume)" % I.plural(dropped, "volume"))
#|            multi = [f for f in src.files if f.parts]
#|            src.files = [f for f in src.files if not f.parts]
#|            for f in multi:
#|                say("  left out %s: a RAR in %d volumes - the store's add-on downloads take one file; repack it as one "
#|                    ".zip / .7z / .rar" % (I.title_from(f.name)[:50], 1 + len(f.parts)))
#|            if not src.files and not src.why:
#|                src.why = "only RAR sets split in volumes" if multi else "only later volumes of a RAR set"
#|        if src.files:
#|            pub = [f for f in src.files if I.url_encode(f.url) in pub_urls]
#|            if pub:
#|                src.files = [f for f in src.files if I.url_encode(f.url) not in pub_urls]
#|                in_public[0] += len(pub)
#|                say("  %s already in the folder's dlc.json - left out" % I.plural(len(pub), "file"))
#|        if src.files and not a.recheck:
#|            had = [f for f in src.files if I.url_encode(f.url) in known]
#|            if had:
#|                src.files = [f for f in src.files if I.url_encode(f.url) not in known]
#|                kept_known[0] += len(had)
#|                say("  %s already in your list - left as %s, not checked again%s" % (
#|                    I.plural(len(had), "file"), "it is" if len(had) == 1 else "they are", "" if src.files else " (nothing new in this link)"))
#|                if not src.files:
#|                    say("")
#|                    continue
#|        if not src.files:
#|            say("  skipped: %s" % (src.why or "nothing usable in it"))
#|            skipped.append((link, src.why))
#|            say("")
#|            continue
#|        files = I.choose_files(asker, src, a)
#|        if not files:
#|            say("  skipped: no files picked")
#|            say("")
#|            continue
#|        if len(files) + len(new) > I.MAX_FILES:
#|            say("  only %d more entries fit in one run - the rest of this link is left out" % (I.MAX_FILES - len(new)))
#|            files = files[:I.MAX_FILES - len(new)]
#|        if len(files) == 1 and files[0].found_by == "direct link" and files[0].ftype == "rar":
#|            I.find_more_volumes(files[0])
#|            if files[0].parts:
#|                say("  left out %s: a RAR in %d volumes - the store's add-on downloads take one file; repack it as one "
#|                    ".zip / .7z / .rar" % (I.title_from(files[0].name)[:50], 1 + len(files[0].parts)))
#|                skipped.append((link, "a RAR split in volumes"))
#|                say("")
#|                continue
#|        need = [f for f in files if not (a.quick and f.size is not None and f.found_by == "item metadata" and f.ftype != "stfs?")]
#|        if need:
#|            say("  checking %s (size, login, package header) ..." % I.plural(len(need), "file"))
#|            with concurrent.futures.ThreadPoolExecutor(max_workers=I.WORKERS) as pool:
#|                list(pool.map(lambda f: probe(f, allowed), need))
#|        for f in files:
#|            if f.drop:
#|                say("  left out %s: %s" % (I.title_from(f.name)[:50], f.drop))
#|        files = [f for f in files if not f.drop]
#|        # title ID, name and game name for each file
#|        infos, missing = [], []
#|        for f in files:
#|            if f.stfs:
#|                h = f.stfs
#|                fname, ftid, _ = parse_name(f.name)
#|                nm = h["name"] or fname
#|                if re.match(r"^[0-9A-Fa-f]{16,42}$", stem_of(f.name)) and h["name"]:
#|                    nm = h["name"]                               # named by its content ID: the header's name reads better
#|                if ftid and ftid != h["title_id"]:
#|                    f.note = "the name says title ID %s, the header %s - the header's is used" % (ftid, h["title_id"])
#|                info = {"tid": h["title_id"], "ct": h["content_type"], "name": nm or "Add-on",
#|                        "game": games.get(h["title_id"]) or h.get("title_name") or ""}
#|            else:
#|                name, tid, whole = parse_name(f.name)
#|                game = name if whole else ""
#|                if not tid:
#|                    tid, game = tid_from_link(f.url, src.label if isinstance(src.label, str) else "")
#|                info = {"tid": tid, "ct": CT_DLC, "name": name or I.title_from(f.name), "game": game}
#|                if tid:
#|                    info["game"] = games.get(tid) or info["game"]
#|                else:
#|                    missing.append((f, info))
#|            infos.append((f, info))
#|        ask_title_ids(asker, a, missing)
#|        for f, info in missing:
#|            if info["tid"]:
#|                info["game"] = games.get(info["tid"]) or info["game"]
#|        lost = [f for f, info in infos if not info["tid"]]
#|        if lost:
#|            say("  left out %s with no title ID" % I.plural(len(lost), "file"))
#|        infos = [(f, info) for f, info in infos if info["tid"]]
#|        if not infos:
#|            skipped.append((link, "nothing usable in it"))
#|            say("  skipped: nothing usable in it")
#|            say("")
#|            continue
#|        locked = [f for f, _ in infos if f.auth]
#|        total = sum(f.size for f, _ in infos if f.size is not None)
#|        tids = sorted({info["tid"] for _, info in infos})
#|        say("  %s for %s, %s%s" % (I.plural(len(infos), "add-on"), I.plural(len(tids), "game"),
#|                                   I.fmt_size(total) if total else "size unknown",
#|                                   ", %d need%s a login (lock badge)" % (len(locked), "s" if len(locked) == 1 else "") if locked else ""))
#|        for t in tids[:6]:
#|            names = [info["name"] for _, info in infos if info["tid"] == t]
#|            g = next((info["game"] for _, info in infos if info["tid"] == t and info["game"]), "")
#|            say("    %s  %s: %s" % (t, (g or "(game not named)")[:40], ", ".join(n[:30] for n in names[:3]) + (" ..." if len(names) > 3 else "")))
#|        if len(tids) > 6:
#|            say("    ... and %d more games" % (len(tids) - 6))
#|        for f in locked[:3]:
#|            say("    login: %s - %s" % (I.title_from(f.name)[:50], f.auth))
#|        for f, _ in infos:
#|            if f.note:
#|                say("    note: %s - %s" % (I.title_from(f.name)[:50], f.note))
#|            if f.range_ok is False and not f.auth:
#|                say("    note: %s - the server doesn't do Range: no resume or extra connections on the console" % I.title_from(f.name)[:50])
#|            if not f.sha256 and (f.listed_sums or f.found_by in ("direct link", "folder page")):
#|                I.find_sha256(f, blind=f.found_by == "direct link")
#|        for f, info in infos:
#|            e = make_entry(f, info, today, link)
#|            old = existing_by_url.get(I.url_encode(f.url))
#|            if old and old.get("id"):
#|                e["id"] = old["id"]
#|                e["added_date"] = old.get("added_date") or today
#|                e["name"] = old.get("name") or e["name"]            # your own name kept
#|            else:
#|                e["id"] = make_id(info["tid"], e["name"], f.url, taken, prefix)
#|                taken.add(e["id"])
#|            new.append(ordered(e))
#|        say("")
#|    if not new:
#|        bits = []
#|        if kept_known[0]:
#|            bits.append("%s already in your list" % I.plural(kept_known[0], "file"))
#|        if in_public[0]:
#|            bits.append("%s already in dlc.json" % I.plural(in_public[0], "file"))
#|        say("Nothing new to add%s - nothing written." % (" (%s)" % ", ".join(bits) if bits else ""))
#|        return 1
#|    items, added, updated = merge(olds, new)
#|    bad = I.safety_check(items)
#|    if bad:
#|        say("Stopped before writing: something that looks like a login is in an entry (%s). Nothing was written." % "; ".join(bad[:3]))
#|        return 1
#|    new_urls = {e["archive_url"] for e in new}
#|    problems = []
#|    for it in items:
#|        if it.get("archive_url") in new_urls:
#|            for p in check_entry(it):
#|                problems.append((it, p))
#|    if problems:
#|        for it, p in problems[:10]:
#|            say("  %s: %s" % (it.get("id"), p))
#|        drop = {id(it) for it, _ in problems}
#|        items = [it for it in items if id(it) not in drop]
#|        say("  %s left out (the store would refuse %s)." % (I.plural(len(drop), "add-on"), "it" if len(drop) == 1 else "them"))
#|    say("Add-ons: %d new, %d updated, %d kept as they were (%s in %s)%s." % (
#|        added, updated, len(items) - added - updated, I.plural(len(items), "add-on"), where,
#|        "; %s found already in the list weren't checked again" % I.plural(kept_known[0], "file") if kept_known[0] else ""))
#|    nauth = sum(1 for e in new if e.get("requires_auth"))
#|    nosize = sum(1 for e in new if "size_bytes" not in e)
#|    nogame = sorted({e["title_id"] for e in new if e["title_id"] not in games})
#|    if nauth:
#|        say("  %d need%s a login: on the console %s a lock and %s the login in Hdd1:\\Artemis360\\auth.cfg." % (
#|            nauth, "s" if nauth == 1 else "", "it shows" if nauth == 1 else "they show", "uses" if nauth == 1 else "use"))
#|    if nosize:
#|        say("  %d without a size: the console's free-space check is skipped for them." % nosize)
#|    if nogame and games:
#|        say("  %s not in catalog.json or games_index.json (%s%s): the store shows add-ons on a game's page." % (
#|            I.plural(len(nogame), "title ID"), ", ".join(nogame[:6]), " ..." if len(nogame) > 6 else ""))
#|    if skipped:
#|        say("  %s skipped (above)." % I.plural(len(skipped), "link"))
#|    if a.dry_run:
#|        say("Dry run: nothing written.")
#|        return 0
#|    target = where if not entries_mode else "%s\\ (%s)" % (where, I.plural(added + updated, "file"))
#|    if not a.yes and not asker.yesno("Write %s?" % target, True):
#|        say("Nothing written.")
#|        return 1
#|    if entries_mode:
#|        path_of = {I.url_encode(e["archive_url"]): p for p, e in olds_paths if isinstance(e.get("archive_url"), str)}
#|        wrote = 0
#|        for it in items:
#|            if it.get("archive_url") not in new_urls:
#|                continue
#|            p = path_of.get(it["archive_url"]) or os.path.join(edir, it["title_id"].upper(), it["id"] + ".json")
#|            os.makedirs(os.path.dirname(p), exist_ok=True)
#|            write_bytes(p, (json.dumps(it, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
#|            wrote += 1
#|        say("Wrote %s in %s." % (I.plural(wrote, "file"), edir))
#|        say("Next: build.bat if your catalog changed, then build_dlc.bat - it reads entries_dlc\\ and writes the folder's dlc.json"
#|            " (public: it goes to GitHub with the repo).")
#|        return 0
#|    doc_out = {"schema": SCHEMA,
#|               "about": "Your own add-on (DLC) links for Artemis 360, made by import_dlc.py %s (created by V\u00a3XN\u00d8IR). "
#|                        "build_catalog.py local (build_local.bat) merges them with dlc.json into local_catalog\\Artemis360\\dlc.json "
#|                        "for your USB drive; the folder's own dlc.json isn't changed. Never put a login, cookie or token in here." % VERSION,
#|               "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "items": items}
#|    I.write_json(out, doc_out)
#|    say("Wrote %s (%s)." % (out, I.plural(len(items), "add-on")))
#|    add, tracked = ensure_gitignore(repo, False)
#|    if add:
#|        say("  .gitignore: added %s, so it stays on your PC." % " and ".join(add))
#|    if tracked:
#|        say("  note: git already tracks %s - .gitignore doesn't change that; run  git rm --cached %s  once." % (
#|            GITIGNORE_LINES[0], GITIGNORE_LINES[0]))
#|    say("Next: build_local.bat (py build_catalog.py local .) merges them into local_catalog\\Artemis360\\dlc.json for your USB drive.")
#|    return 0
#|
#|
#|if __name__ == "__main__":
#|    try:
#|        sys.exit(main())
#|    except KeyboardInterrupt:
#|        print("\nStopped - nothing was written.")
#|        sys.exit(130)
#@end import_dlc.py

#@tool import_missing.py version=1.0 sha256=9ccca298c3420cf8e15edc807c3c550a31b96bf08a401df340d19e0a7708af78 lines=1325
#|#!/usr/bin/env python3
#|"""
#|import_missing.py 1.0 - hunt your own storage links for the games your Artemis 360 catalog still has no download for,
#|and add only those to user_sources.json. Python 3 standard library only. Created by V\u00a3XN\u00d8IR.
#|
#|    import_missing.bat                                (asks for the links)
#|    py import_missing.py --links links.txt            (one link per line, # = comment)
#|    py import_missing.py --missing still_missing.txt  (carry on from the list an earlier run saved)
#|
#|1. The targets. It reads a "missing downloads" report: missing_downloads.csv in this folder (--missing picks another;
#|   with no missing_downloads.csv here, a .csv whose name has "missing" and "download" in it is used). The CSV needs a
#|   Title ID column; Title, Type and Status are used when they're there. Rows whose Status is "No download" are hunted;
#|   "Under shared indie ID 584E07D2" and "Under another title ID" rows only with --include-aliases. A .txt list (one
#|   title ID per line, "TID<tab>Title<tab>Type" - what --still-missing writes) is hunted whole. Title IDs that already
#|   have a game download in user_sources.json, local_catalog\\Artemis360\\catalog.json, local_catalog\\Artemis360\\
#|   imported_catalog.json, catalog.json or entries\\*.json are left out (a title update alone doesn't count).
#|
#|2. The links (1 to 20, a blank line finishes; --links FILE; "again" = the links your user_sources.json and
#|   imported_catalog.json came from, which don't count toward the 20). Each can be a folder page (Apache, nginx,
#|   lighttpd, IIS), an nginx JSON listing, an item link (/details/<id>, /metadata/<id>; an archive.org /download/<id>/
#|   folder is read from its metadata too) or a direct file. Only the page's own files are taken: no parent, sort, menu
#|   or other-site links, no archive.org "(View Contents)" pages (they list the inside of one archive), and subfolders
#|   only with --subfolders (one level). There is no cap on files: every file of every link is looked at.
#|
#|3. The matching costs nothing per file: the 8-hex title ID comes from the file name ("Alan Wake_4D530805_v0.0.0.0.zip",
#|   "Alan Wake 4D530805.zip", "(4D530805)", "[4D530805]"), else from its folder's name. A file whose title ID isn't a
#|   target is skipped there and then - no request is made for games you already have. Requests go only to:
#|     - matched files whose size isn't in the listing (folder pages): one HEAD, for the size and a login check;
#|     - matched raw packages (.pirs / .live / no extension): their header, which must agree it's that game;
#|     - with --probe-unknown, files whose name has no title ID: a .zip's own file list (2-3 Range requests; GOD zips
#|       hold <title ID>\\<type>\\...) and a raw package's header. A .7z or .rar can't be read that way.
#|   --verify also checks matched files whose size an item's metadata already gives. A title found in one link isn't
#|   taken again from a later one; all of its files in that link are kept (discs, versions; --latest-only keeps the
#|   newest version of each). Names or folders saying DLC, TU<n>, Title Update, add-on, theme ... are left out unless
#|   the report's title says so too, and so are links already in your user_dlc_sources.json / dlc.json.
#|
#|4. user_sources.json gets the new entries the way import_sources.py writes them, plus what it knows: id my-<title>-
#|   <title id>-v<version>, the title from the file name (the report's title when the ID came from a folder or a zip's
#|   file list, the header's name for a package named by its content ID), section xbox360, kind game, category Arcade (report Type Arcade, or a 5841xxxx title ID),
#|   Indie or Games, title_id, version, package_type, archive_url (UTF-8 percent-encoded, as import_sources.py 1.4),
#|   size_bytes, sha1, requires_auth (a 401/403, a sign-in page, or an item / file marked restricted or private).
#|   Nothing in the file changes but the new entries; .part + .bak as import_sources.py. .gitignore gets a
#|   user_sources.json line, so the file stays on your PC (if git already tracks it, it says what to do).
#|   The kind is "game" for Arcade titles too: build_catalog.py and the console know game, port, patch, homebrew,
#|   title_update and dlc only - the console drops an item with any other kind.
#|
#|Logins: as import_sources.py - nothing signs in, no login, cookie or token is ever sent or written.
#|
#|Then build_local.bat (py build_catalog.py local .) puts them in local_catalog\\Artemis360\\catalog.json.
#|Needs import_sources.py 1.4 or later next to it (the link reading, encoding and login rules are its own).
#|"""
#|import argparse, codecs, concurrent.futures, csv, hashlib, importlib.util, io, json, os, re, sys, threading, time, \
#|    unicodedata, urllib.parse
#|
#|VERSION = "1.0"
#|MAX_LINKS = 20
#|DEFAULT_MISSING = "missing_downloads.csv"
#|DEFAULT_OUT = "user_sources.json"
#|STILL_MISSING = "still_missing.txt"
#|SCHEMA = "artemis.user_sources/1"
#|WORKERS = 8
#|CLEAN_ID_MAX = 61                       # "my-" + 61 = 64, the catalog's id limit (import_and_split.py's rule)
#|HAVE_FILES = (os.path.join("local_catalog", "Artemis360", "catalog.json"),
#|              os.path.join("local_catalog", "Artemis360", "imported_catalog.json"), "catalog.json")
#|ADDON_FILES = ("user_dlc_sources.json", "dlc.json", os.path.join("local_catalog", "Artemis360", "dlc.json"))
#|BEFORE_FILES = (os.path.join("local_catalog", "Artemis360", "imported_catalog.json"),)
#|GITIGNORE_LINES = ("user_sources.json", "user_sources.json.bak")
#|ZIP_TAIL = 65536 + 22                   # a zip's end record and its comment
#|ZIP_CD_CAP = 4 << 20                    # the most of a zip's file list read (the title ID folder comes first)
#|ZIP_NAMES = 4000
#|GAME_TYPES = ("00007000", "00005000", "000D0000", "00004000", "00080000")   # content folders a game lives in
#|
#|# "<Game Title>_<TITLEID>_v<VERSION>[_<SHA-1>]" (spaces work as well as "_"; "(TITLEID)" / "[TITLEID]" too) -
#|# the same patterns as import_and_split.py 1.0 and build_catalog.py's local_title_id
#|NAME_FULL = re.compile(r"^(?P<title>.*?)[\s_]+[\[(]?(?P<tid>[0-9A-Fa-f]{8})[\])]?[\s_]+[vV](?P<ver>\d+(?:\.\d+){0,5})"
#|                       r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?(?P<tags>(?:[\s_]*[\[(][^\])]*[\])])*)[\s_]*$")
#|NAME_TID = re.compile(r"^(?P<title>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?"
#|                      r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?$")
#|NAME_SHA1 = re.compile(r"^(?P<title>.*?\S)[\s_]+(?P<sha1>[0-9A-Fa-f]{40})$")
#|HEX8 = re.compile(r"(?<![0-9A-Za-z])([0-9A-Fa-f]{8})(?![0-9A-Za-z])")       # a title-ID-shaped word anywhere
#|HEX_NAME = re.compile(r"^[0-9A-Fa-f]{16,42}$")
#|DISC_RE = re.compile(r"\b(?:disc|disk|dvd|cd)\s*[-_#]?\s*(\d+)\b", re.I)
#|ZIP_TID_DIR = re.compile(r"(?:^|/)([0-9A-Fa-f]{8})/([0-9A-Fa-f]{8})/")       # <title ID>/<content type>/...
#|VIEW_CONTENTS = re.compile(r"\.(?:zip|7z|rar|iso|pirs|live|con|stfs|tar|gz|tgz|xex|xbe)$", re.I)
#|ADDON_RE = re.compile(r"\b(dlc|tu ?\d{1,3}|title ?updates?|add ?ons?|avatar items?|gamer ?pic(?:ture)?s?|themes?)\b")
#|WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(10)} | {"lpt%d" % i for i in range(10)}
#|ORDER = ("id", "title", "section", "kind", "category", "title_id", "version", "media_id", "package_type", "archive_url",
#|         "archive_parts", "size_bytes", "sha256", "sha1", "base_version", "tu_file", "requires_auth", "added_date")
#|
#|
#|def _load_import_sources():
#|    """import_sources.py from this script's folder: the link reading, URL encoding and login rules are its own"""
#|    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "import_sources.py")
#|    if not os.path.isfile(path):
#|        return None, "import_sources.py isn't next to import_missing.py (%s) - keep the two together" % os.path.dirname(path)
#|    try:
#|        spec = importlib.util.spec_from_file_location("artemis_import_sources", path)
#|        mod = importlib.util.module_from_spec(spec)
#|        spec.loader.exec_module(mod)
#|    except Exception as x:                       # a broken copy: say so instead of a traceback
#|        return None, "import_sources.py next to import_missing.py can't be loaded (%s)" % x
#|    try:
#|        ver = tuple(int(p) for p in str(getattr(mod, "VERSION", "0")).split("."))
#|    except ValueError:
#|        ver = (0,)
#|    if ver < (1, 4) or not hasattr(mod, "url_encode"):
#|        return None, "import_sources.py next to import_missing.py is %s - import_missing.py needs 1.4 or later" % (
#|            getattr(mod, "VERSION", "?"))
#|    return mod, ""
#|
#|
#|IS, IS_ERROR = _load_import_sources()
#|REQUESTS, REQ_LOCK = [0], threading.Lock()
#|
#|if IS:
#|    _plain_http = IS.http
#|
#|    def _counted_http(*args, **kw):              # every request import_sources.py makes for us goes through here
#|        with REQ_LOCK:
#|            REQUESTS[0] += 1
#|        return _plain_http(*args, **kw)
#|
#|    IS.http = _counted_http
#|
#|
#|def say(s=""):
#|    print(s, flush=True)
#|
#|
#|def plural(n, word, many=None):
#|    return "%s %s" % (format(n, ","), word if n == 1 else (many or word + "s"))
#|
#|
#|def short(url, width=90):
#|    return url if len(url) <= width else url[:width // 2 - 2] + " ... " + url[-(width // 2 - 3):]
#|
#|
#|def utf8_cut(s, limit):
#|    b = s.encode("utf-8")
#|    return s if len(b) <= limit else b[:limit].decode("utf-8", "ignore").rstrip()
#|
#|
#|# ------------------------------------------------------------------ names (import_and_split.py 1.0's rules)
#|def tid_ok(tid, strict):
#|    t = tid.upper()
#|    if t in ("00000000", "FFFFFFFF"):
#|        return False
#|    if strict:
#|        return True
#|    if not re.search(r"\d", t):
#|        return False                                  # ACCEDED, FACADE00 ... : a word, not a title ID
#|    if t.isdigit() and re.match(r"^(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$", t):
#|        return False                                  # 20061122: a date
#|    return True
#|
#|
#|def stem_of(name):
#|    base = urllib.parse.unquote(name).rstrip("/").rsplit("/", 1)[-1]
#|    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
#|    return re.sub(r"\.(zip|7z|rar|pirs|live|con|stfs)$", "", base, flags=re.I)
#|
#|
#|def tidy_title(s):
#|    s = s.replace("_", " ")
#|    s = re.sub(r"[(\[]\s*[)\]]", "", s)
#|    s = re.sub(r"\s+", " ", s)
#|    return s.strip(" -._,;:|\u2013\u2014")
#|
#|
#|def parse_name(name):
#|    """-> (title, title_id, version without v, sha1) from a file name"""
#|    stem = stem_of(name)
#|    m = NAME_FULL.match(stem)
#|    if m and tid_ok(m.group("tid"), True):
#|        title = tidy_title(m.group("title") + " " + (m.group("tags") or ""))
#|        return title or tidy_title(stem), m.group("tid").upper(), m.group("ver"), (m.group("sha1") or "").upper()
#|    m = NAME_TID.match(stem)
#|    if m and tid_ok(m.group("tid"), False):
#|        return tidy_title(m.group("title")) or tidy_title(stem), m.group("tid").upper(), "", (m.group("sha1") or "").upper()
#|    m = NAME_SHA1.match(stem)
#|    if m:
#|        return tidy_title(m.group("title")) or tidy_title(stem), "", "", m.group("sha1").upper()
#|    return tidy_title(stem), "", "", ""
#|
#|
#|def words_tids(text):
#|    """title-ID-shaped words in a text, in order"""
#|    return [t.upper() for t in HEX8.findall(text or "") if tid_ok(t, False)]
#|
#|
#|def version_key(version):
#|    parts = [int(p) for p in (version or "").lstrip("vV").split(".") if p.isdigit()]
#|    while parts and parts[-1] == 0:
#|        parts.pop()
#|    return tuple(parts)
#|
#|
#|def slug(text):
#|    t = re.sub(r"[\u2122\u2120\u00a9\u00ae]", "", text)
#|    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii").lower()
#|    t = re.sub(r"[^a-z0-9._-]+", "-", t)
#|    return re.sub(r"-{2,}", "-", t).strip("-._")
#|
#|
#|def make_clean_id(title, tid, version, suffix=""):
#|    """'Alan Wake', 4D530805, 0.0.0.1 -> alan-wake-4d530805-v0.0.0.1 (at most 61: the title part is shortened, never
#|    the title ID or version)"""
#|    tail = "-".join(x for x in (tid.lower(), slug("v" + version) if version else "", suffix) if x)
#|    head = slug(title)
#|    room = CLEAN_ID_MAX - len(tail) - 1
#|    head = head[:max(room, 0)].rstrip("-._")
#|    cid = ((head + "-" + tail) if head else tail)[:CLEAN_ID_MAX].rstrip("-._")
#|    if cid.split(".")[0] in WINDOWS_RESERVED:
#|        cid += "-item"
#|    return cid
#|
#|
#|def norm_words(s):
#|    s = urllib.parse.unquote(s or "").lower()
#|    return re.sub(r"[\s_\-./+:=?&#%()\[\]]+", " ", s)
#|
#|
#|def addon_words(text):
#|    out = set()
#|    for m in ADDON_RE.finditer(norm_words(text)):
#|        w = m.group(1).replace(" ", "")
#|        w = re.sub(r"^tu\d+$", "tu", w)
#|        w = {"titleupdates": "titleupdate", "addons": "addon", "avataritem": "avataritems", "themes": "theme"}.get(w, w)
#|        w = re.sub(r"^gamerpic.*$", "gamerpic", w)
#|        out.add(w)
#|    return out
#|
#|
#|# ------------------------------------------------------------------ the report
#|class Target(object):
#|    __slots__ = ("tid", "title", "type", "status")
#|
#|    def __init__(self, tid, title, typ, status):
#|        self.tid, self.title, self.type, self.status = tid, title, typ, status
#|
#|
#|def status_kind(status):
#|    s = (status or "").strip().casefold()
#|    if not s or s == "no download":
#|        return "target"
#|    if s.startswith("under shared indie id") or s.startswith("under another title id"):
#|        return "alias"
#|    return "other"
#|
#|
#|def find_report(path, folders):
#|    """--missing as given, else missing_downloads.csv, else one .csv with "missing" and "download" in its name"""
#|    if path and path != DEFAULT_MISSING:
#|        return path if os.path.isfile(path) else None, ""
#|    for d in folders:
#|        p = os.path.join(d, DEFAULT_MISSING)
#|        if os.path.isfile(p):
#|            return p, ""
#|    for d in folders:
#|        try:
#|            names = sorted(n for n in os.listdir(d) if n.lower().endswith(".csv") and "missing" in n.lower()
#|                           and "download" in n.lower())
#|        except OSError:
#|            continue
#|        if len(names) == 1:
#|            return os.path.join(d, names[0]), "no %s here - using %s" % (DEFAULT_MISSING, names[0])
#|        if len(names) > 1:
#|            return None, "no %s here, and %d CSVs look like one (%s): name one with --missing" % (
#|                DEFAULT_MISSING, len(names), ", ".join(names[:3]))
#|    return None, ""
#|
#|
#|def read_text(path):
#|    raw = open(path, "rb").read()
#|    for enc in ("utf-8-sig", "cp1252"):
#|        try:
#|            return raw.decode(enc)
#|        except UnicodeDecodeError:
#|            continue
#|    return raw.decode("utf-8", "replace")
#|
#|
#|def load_report(path, include_aliases):
#|    """-> (targets {tid: Target}, aliases {tid: Target} not hunted, stats)"""
#|    text = read_text(path)
#|    st = {"rows": 0, "bad": 0, "dupes": 0, "target": 0, "alias": 0, "other": 0, "other_names": {}, "status_col": False}
#|    targets, aliases, rows = {}, {}, []
#|    first = next((ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
#|    is_csv = path.lower().endswith((".csv", ".tsv")) or bool(re.match(r"^\ufeff?\"?title\s*_?id\"?\s*[,;]|^[^\t]*[,;]\s*\"?title\s*_?id\b",
#|                                                                  first, re.I))
#|    if is_csv:
#|        try:
#|            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
#|        except csv.Error:
#|            dialect = csv.excel
#|        rd = csv.reader(io.StringIO(text), dialect)
#|        head = next(rd, [])
#|        col = {}
#|        for i, h in enumerate(head):
#|            k = re.sub(r"[\s_\-]+", "", h.strip().lower())
#|            if k in ("titleid", "tid", "id") and "tid" not in col:
#|                col["tid"] = i
#|            elif k in ("title", "name", "game", "gametitle") and "title" not in col:
#|                col["title"] = i
#|            elif k in ("type", "kind") and "type" not in col:
#|                col["type"] = i
#|            elif k == "status" and "status" not in col:
#|                col["status"] = i
#|        st["status_col"] = "status" in col
#|        if "tid" not in col:
#|            raise ValueError("it has no Title ID column (its first row is: %s)" % ", ".join(head)[:120])
#|        cell = lambda r, k: r[col[k]].strip() if k in col and col[k] < len(r) else ""
#|        for r in rd:
#|            if not any(c.strip() for c in r):
#|                continue
#|            rows.append((cell(r, "tid"), cell(r, "title"), cell(r, "type"), cell(r, "status")))
#|    else:
#|        for ln in text.splitlines():
#|            s = ln.strip()
#|            if not s or s.startswith("#"):
#|                continue
#|            cols = [c.strip() for c in ln.split("\t")]
#|            m = HEX8.search(cols[0]) or HEX8.search(s)
#|            tid = m.group(1) if m else cols[0]
#|            title = cols[1] if len(cols) > 1 else s.replace(tid, "").strip(" \t-:|")
#|            rows.append((tid, title, cols[2] if len(cols) > 2 else "", ""))
#|    for tid, title, typ, status in rows:
#|        st["rows"] += 1
#|        if not re.match(r"^[0-9A-Fa-f]{8}$", tid) or not tid_ok(tid, True):
#|            st["bad"] += 1
#|            continue
#|        tid = tid.upper()
#|        if tid in targets or tid in aliases:
#|            st["dupes"] += 1
#|            continue
#|        k = status_kind(status)
#|        t = Target(tid, title or tid, typ, status)
#|        if k == "target" or (k == "alias" and include_aliases):
#|            targets[tid] = t
#|            st["target" if k == "target" else "alias"] += 1
#|        elif k == "alias":
#|            aliases[tid] = t
#|            st["alias"] += 1
#|        else:
#|            st["other"] += 1
#|            st["other_names"][status] = st["other_names"].get(status, 0) + 1
#|    return targets, aliases, st
#|
#|
#|# ------------------------------------------------------------------ what you have already
#|def json_items(path):
#|    """-> the "items" of a catalog-shaped JSON file (None if it isn't one)"""
#|    with open(path, encoding="utf-8-sig") as f:
#|        doc = json.load(f)
#|    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
#|        return [it for it in doc["items"] if isinstance(it, dict)]
#|    return None
#|
#|
#|def item_tid(it):
#|    """an entry's title ID: its title_id, else the one in its title (import_sources.py 1.0 entries have none), else in
#|    its link's file name"""
#|    t = it.get("title_id")
#|    if isinstance(t, str) and re.match(r"^[0-9A-Fa-f]{8}$", t):
#|        return t.upper()
#|    for s in (it.get("title"), IS.last_name(it["archive_url"]) if isinstance(it.get("archive_url"), str) else ""):
#|        if isinstance(s, str) and s:
#|            tid = parse_name(s)[1]
#|            if tid:
#|                return tid
#|    return ""
#|
#|
#|def is_game_download(it):
#|    kind = it.get("kind") or "game"
#|    return kind not in ("title_update", "dlc") and it.get("package_type") not in ("raw_tu", "title_update") and \
#|        not it.get("dir_only") and bool(it.get("archive_url") or it.get("archive_parts"))
#|
#|
#|def item_links(it):
#|    out = []
#|    if isinstance(it.get("archive_url"), str):
#|        out.append(IS.url_encode(it["archive_url"]))
#|    out += [IS.url_encode(u) for u in it.get("archive_parts") or [] if isinstance(u, str)]
#|    return out
#|
#|
#|def load_have(root, out_items, out_name):
#|    """-> ({source: set of title IDs with a game download}, links already in a catalog, [notes])"""
#|    by_src, links, notes = {}, set(), []
#|
#|    def take(name, items):
#|        s = by_src.setdefault(name, set())
#|        for it in items:
#|            if is_game_download(it):
#|                tid = item_tid(it)
#|                if tid:
#|                    s.add(tid)
#|            links.update(item_links(it))
#|
#|    take(out_name, out_items)
#|    for rel in HAVE_FILES:
#|        p = os.path.join(root, rel)
#|        if not os.path.isfile(p):
#|            continue
#|        try:
#|            items = json_items(p)
#|        except (OSError, ValueError) as x:
#|            notes.append("%s can't be read (%s) - its games aren't counted as yours" % (rel, x))
#|            continue
#|        if items is not None:
#|            take(rel.replace(os.sep, "\\"), items)
#|    ed = os.path.join(root, "entries")
#|    if os.path.isdir(ed):
#|        items = []
#|        for n in sorted(os.listdir(ed)):
#|            if n.lower().endswith(".json"):
#|                try:
#|                    with open(os.path.join(ed, n), encoding="utf-8-sig") as f:
#|                        e = json.load(f)
#|                    if isinstance(e, dict):
#|                        items.append(e)
#|                except (OSError, ValueError):
#|                    pass
#|        take("entries\\", items)
#|    return by_src, links, notes
#|
#|
#|def collect_urls(obj, out):
#|    if isinstance(obj, dict):
#|        for k, v in obj.items():
#|            if k in ("archive_url",) and isinstance(v, str):
#|                out.add(IS.url_encode(v))
#|            elif k == "archive_parts" and isinstance(v, list):
#|                out.update(IS.url_encode(u) for u in v if isinstance(u, str))
#|            else:
#|                collect_urls(v, out)
#|    elif isinstance(obj, list):
#|        for v in obj:
#|            collect_urls(v, out)
#|
#|
#|def load_addon_links(root):
#|    out = set()
#|    for rel in ADDON_FILES:
#|        p = os.path.join(root, rel)
#|        if os.path.isfile(p):
#|            try:
#|                with open(p, encoding="utf-8-sig") as f:
#|                    collect_urls(json.load(f), out)
#|            except (OSError, ValueError):
#|                pass
#|    return out
#|
#|
#|def links_before(out_items, root):
#|    """the links your entries came from (their _source), most entries first"""
#|    count = {}
#|    for it in out_items:
#|        s = it.get("_source")
#|        if isinstance(s, str) and s.startswith(("http://", "https://")):
#|            count[s] = count.get(s, 0) + 1
#|    for rel in BEFORE_FILES:
#|        p = os.path.join(root, rel)
#|        if os.path.isfile(p):
#|            try:
#|                for it in json_items(p) or []:
#|                    s = it.get("_source")
#|                    if isinstance(s, str) and s.startswith(("http://", "https://")):
#|                        count[s] = count.get(s, 0) + 1
#|            except (OSError, ValueError):
#|                pass
#|    return sorted(count, key=lambda u: (-count[u], u)), count
#|
#|
#|# ------------------------------------------------------------------ reading a link (no request per file)
#|def ia_folder(link):
#|    """an archive.org /download/<id>[/sub/] folder link -> (id, sub) - read from the item's metadata, not its page"""
#|    u = urllib.parse.urlsplit(link)
#|    host = u.netloc.lower().split(":")[0]
#|    if not (host == "archive.org" or host.endswith(".archive.org")):
#|        return None
#|    m = re.match(r"^/download/([^/]+)/?(.*)$", u.path)
#|    if not m:
#|        return None
#|    rest = urllib.parse.unquote(m.group(2))
#|    last = rest.rstrip("/").rsplit("/", 1)[-1]
#|    if rest and not rest.endswith("/") and IS.file_type(last) in ("zip", "7z", "rar", "rvol"):
#|        return None                                   # a file: read as a direct link
#|    return urllib.parse.unquote(m.group(1)), rest.strip("/")
#|
#|
#|def read_metadata(src, meta_url, ident, only=""):
#|    r = IS.http(meta_url, cap=IS.META_CAP)
#|    why = IS.auth_reason(r)
#|    if why:
#|        src.why = "the metadata link %s - its file list can't be read without a login" % why
#|        return False
#|    if r.status != 200:
#|        src.why = "the metadata link answers %s" % (r.note or "HTTP %s" % r.status)
#|        return False
#|    data = IS.json_or_none(r.body)
#|    if data is None:
#|        src.why = "the metadata link doesn't answer JSON"
#|        return False
#|    IS.from_metadata(src, meta_url, ident, only, data)
#|    return True
#|
#|
#|def scan_link(link, a):
#|    """-> import_sources Source with the files a link holds (no request per file); .kind, .vc, .subs_left"""
#|    src = IS.Source(link)
#|    src.kind, src.vc, src.subs_left = "page", 0, 0
#|    ia = ia_folder(link)
#|    if ia:
#|        ident, sub = ia
#|        u = urllib.parse.urlsplit(link)
#|        meta_url = "%s://%s/metadata/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""))
#|        say("  reading the item's file list: %s" % short(meta_url))
#|        if read_metadata(src, meta_url, ident):
#|            src.kind = "metadata"
#|            if sub:
#|                src.files = [f for f in src.files if f.name.startswith(sub + "/")]
#|                if not src.files:
#|                    src.why = "%s has no .zip/.7z/.rar or Xbox package files in %s/" % (ident, sub)
#|            return src
#|        say("  (%s - reading the page instead)" % src.why)
#|        src = IS.Source(link)
#|        src.kind, src.vc, src.subs_left = "page", 0, 0
#|    if IS.meta_url_of(link):
#|        mu = IS.meta_url_of(link)
#|        if mu[0] != link.split("?", 1)[0].rstrip("/"):
#|            say("  reading the item's file list: %s" % short(mu[0]))
#|        read_metadata(src, mu[0], mu[1], mu[2])
#|        src.kind = "metadata"
#|        return src
#|    return scan_page(src, link, a)
#|
#|
#|def scan_page(src, link, a):
#|    name = IS.last_name(link)
#|    ft = IS.file_type(name) if not link.endswith("/") else None
#|    if ft in ("zip", "7z", "rar") or (ft == "stfs?" and name.lower().endswith(IS.PKG_EXT)):
#|        src.files.append(IS.FileItem(link, name, ft, found_by="direct link"))
#|        src.kind = "direct"
#|        return src
#|    if ft == "rvol":
#|        src.why = "that's a later volume of a RAR set - paste the link of its .rar (first volume)"
#|        return src
#|    r = IS.read_page(link)
#|    why = IS.auth_reason(r)
#|    if why:
#|        src.why = "it %s - a folder needs to be readable without a login" % why
#|        return src
#|    if r.status in (404, 410):
#|        src.why = "not found (HTTP %d)" % r.status
#|        return src
#|    if r.status not in (200, 206):
#|        src.why = r.note or "the server answers HTTP %s" % r.status
#|        return src
#|    body, final = r.body, r.url
#|    if r.ctype.endswith("json") or body[:1] in (b"{", b"["):
#|        data = IS.json_or_none(body)
#|        if isinstance(data, dict) and isinstance(data.get("files"), list):
#|            m = re.match(r"^/(?:metadata|details)/([^/]+)", urllib.parse.urlsplit(final).path)
#|            IS.from_metadata(src, final, urllib.parse.unquote(m.group(1)) if m else name, "", data)
#|            src.kind = "metadata"
#|            return src
#|        if isinstance(data, list) and data and all(isinstance(e, dict) and "name" in e for e in data):
#|            IS.from_nginx_json(src, final, data)
#|            src.label = urllib.parse.urlsplit(final).path
#|            return more_folders(src, a)
#|        if data is not None:
#|            src.why = "it answers JSON, but not a file list Artemis knows (an item's \"files\" or an nginx listing)"
#|            return src
#|    if r.ctype in ("text/html", "application/xhtml+xml") or body[:256].lstrip().lower().startswith((b"<!doctype html", b"<html")):
#|        IS.add_page_files(src, body, final)
#|        src.label = urllib.parse.unquote(urllib.parse.urlsplit(final).path)
#|        if not src.files and not src.sub and IS.looks_like_login(body):
#|            src.why = "it gives a sign-in page - a folder needs to be readable without a login"
#|            return src
#|        return more_folders(src, a)
#|    h = IS.stfs_header(body)
#|    if h:
#|        src.files.append(IS.FileItem(link, r.disposition_name or name, "stfs?", r.size, found_by="direct link"))
#|        src.kind = "direct"
#|        return src
#|    dn = r.disposition_name or IS.last_name(final)
#|    if IS.file_type(dn) in ("zip", "7z", "rar"):
#|        src.files.append(IS.FileItem(link, dn, IS.file_type(dn), r.size, found_by="direct link"))
#|        src.kind = "direct"
#|        return src
#|    src.why = "it isn't a .zip/.7z/.rar, an Xbox package or a folder page (%s)" % (r.ctype or "no content type")
#|    return src
#|
#|
#|def more_folders(src, a):
#|    """real subfolders one level down with --subfolders; "(View Contents)" links (x.zip/) never"""
#|    subs = []
#|    for s in dict.fromkeys(src.sub):
#|        if VIEW_CONTENTS.search(urllib.parse.unquote(s.rstrip("/").rsplit("/", 1)[-1])):
#|            src.vc += 1
#|        else:
#|            subs.append(s)
#|    src.sub = []
#|    if subs and not a.subfolders:
#|        src.subs_left = len(subs)
#|    elif subs:
#|        for n, s in enumerate(subs[:IS.MAX_PAGES], 1):
#|            say("    folder %d of %d: %s" % (n, min(len(subs), IS.MAX_PAGES), short(urllib.parse.unquote(urllib.parse.urlsplit(s).path), 70)))
#|            r = IS.read_page(s)
#|            if r.status != 200:
#|                src.notes.append("subfolder %s: %s" % (IS.last_name(s), IS.auth_reason(r) or r.note or "HTTP %s" % r.status))
#|                continue
#|            data = IS.json_or_none(r.body) if (r.ctype.endswith("json") or r.body[:1] == b"[") else None
#|            if isinstance(data, list):
#|                IS.from_nginx_json(src, r.url, data)
#|            else:
#|                IS.add_page_files(src, r.body, r.url)
#|            src.sub = []
#|        if len(subs) > IS.MAX_PAGES:
#|            src.notes.append("only the first %d subfolders were read" % IS.MAX_PAGES)
#|    if not src.files and not src.why:
#|        src.why = "no .zip/.7z/.rar or Xbox package files%s" % (
#|            " (%s not read: --subfolders reads them)" % plural(src.subs_left, "subfolder") if src.subs_left else "")
#|    return src
#|
#|
#|# ------------------------------------------------------------------ title IDs
#|def folder_parts(fi, link):
#|    """the folders a file sits in under the link (and the link's own last folder)"""
#|    parts = [p for p in urllib.parse.unquote(fi.name).split("/")[:-1] if p]         # item metadata: sub/dir/file.zip
#|    if fi.found_by in ("folder page", "folder listing"):
#|        lp = urllib.parse.unquote(urllib.parse.urlsplit(link).path)
#|        fp = urllib.parse.unquote(urllib.parse.urlsplit(fi.url).path)
#|        own = lp.rstrip("/").rsplit("/", 1)[-1]
#|        rest = fp[len(lp):] if fp.startswith(lp) else ""
#|        parts = ([own] if own else []) + [p for p in rest.split("/")[:-1] if p]
#|    return parts
#|
#|
#|def identify(fi, link, targets):
#|    """-> (title ID, how) from the name, else the folders; "" if neither has one. Fills fi.ptitle / fi.ver."""
#|    base = urllib.parse.unquote(fi.name).rsplit("/", 1)[-1]
#|    title, tid, ver, _ = parse_name(base)
#|    fi.ptitle, fi.ver = title, ver
#|    if tid:
#|        if tid not in targets:                        # "Game 1234ABCD 4D530805.zip": a target named later wins
#|            tid = next((t for t in words_tids(stem_of(base)) if t in targets), tid)
#|        return tid, "name"
#|    toks = words_tids(stem_of(base))
#|    if toks:
#|        tid = next((t for t in toks if t in targets), toks[0])
#|        fi.ptitle = tidy_title(re.sub(r"[\[(]?(?<![0-9A-Za-z])%s(?![0-9A-Za-z])[\])]?" % tid, " ", stem_of(base), flags=re.I))
#|        return tid, "name"
#|    for part in reversed(folder_parts(fi, link)):
#|        toks = words_tids(part)
#|        if toks:
#|            return next((t for t in toks if t in targets), toks[0]), "folder"
#|    return "", ""
#|
#|
#|def zip_names(fi):
#|    """--probe-unknown: the names inside a .zip, from its central directory (Range requests only) -> [names] or None"""
#|    size = fi.size
#|    if size is None:
#|        r = IS.http(fi.url, rng="bytes=0-0", cap=1)
#|        if IS.auth_reason(r):
#|            fi.auth = fi.auth or IS.auth_reason(r)
#|            fi.note = "it %s, so its file list can't be read" % IS.auth_reason(r)
#|            return None
#|        if r.status != 206 or r.size is None:
#|            fi.note = "the server doesn't do Range, so its file list can't be read"
#|            return None
#|        size = fi.size = r.size
#|
#|    def get(off, n):
#|        r = IS.http(fi.url, rng="bytes=%d-%d" % (off, off + n - 1), cap=n)
#|        return r.body if r.status == 206 or (r.status == 200 and off == 0) else b""
#|
#|    n = min(size, ZIP_TAIL)
#|    buf = get(size - n, n)
#|    base = size - len(buf)
#|    i = buf.rfind(b"PK\x05\x06")
#|    if len(buf) != n or i < 0 or i + 22 > len(buf):
#|        fi.note = "no zip file list at its end"
#|        return None
#|    u16 = lambda b, o: int.from_bytes(b[o:o + 2], "little")
#|    u32 = lambda b, o: int.from_bytes(b[o:o + 4], "little")
#|    u64 = lambda b, o: int.from_bytes(b[o:o + 8], "little")
#|    cd_size, cd_off = u32(buf, i + 12), u32(buf, i + 16)
#|    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF or u16(buf, i + 10) == 0xFFFF:     # ZIP64
#|        j = buf.rfind(b"PK\x06\x07", 0, i)
#|        if j >= 0:
#|            e64 = u64(buf, j + 8)
#|            rec = buf[e64 - base:e64 - base + 56] if e64 >= base else get(e64, 56)
#|            if rec[:4] == b"PK\x06\x06" and len(rec) >= 56:
#|                cd_size, cd_off = u64(rec, 40), u64(rec, 48)
#|    want = min(cd_size, ZIP_CD_CAP)
#|    cd = buf[cd_off - base:cd_off - base + want] if cd_off >= base else get(cd_off, want)
#|    names, p = [], 0
#|    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02" and len(names) < ZIP_NAMES:
#|        flags, nlen, xlen, clen = u16(cd, p + 8), u16(cd, p + 28), u16(cd, p + 30), u16(cd, p + 32)
#|        raw = cd[p + 46:p + 46 + nlen]
#|        names.append(raw.decode("utf-8", "replace") if flags & 0x800 else raw.decode("cp437", "replace"))
#|        p += 46 + nlen + xlen + clen
#|    if not names:
#|        fi.note = "its zip file list couldn't be read"
#|        return None
#|    return names
#|
#|
#|def tid_from_zip(names, targets):
#|    """GOD zips hold <title ID>/<content type>/<package> (also under Content/0000000000000000/) -> (tid, type) or ("", "")"""
#|    found = []
#|    for nm in names:
#|        for m in ZIP_TID_DIR.finditer(nm.replace("\\", "/")):
#|            if tid_ok(m.group(1), True):
#|                found.append((m.group(1).upper(), m.group(2).upper()))
#|    for tid, typ in found:
#|        if tid in targets:
#|            return tid, typ
#|    if found:
#|        return found[0]
#|    for nm in names:
#|        for t in words_tids(nm):
#|            if t in targets:
#|                return t, ""
#|    return "", ""
#|
#|
#|def probe_unknown(fi, targets):
#|    """--probe-unknown: a title ID for a file whose name has none -> fi.tid / fi.how (or a note)"""
#|    fi.tid = fi.how = ""
#|    if fi.ftype == "zip":
#|        names = zip_names(fi)
#|        if names:
#|            tid, typ = tid_from_zip(names, targets)
#|            if tid and typ and typ not in GAME_TYPES:
#|                fi.drop = "its zip holds %s\\%s\\ - an add-on or title update, not the game" % (tid, typ)
#|            elif tid:
#|                fi.tid, fi.how = tid, "its zip's file list (%s\\%s)" % (tid, typ) if typ else "its zip's file list"
#|    elif fi.ftype == "stfs?":
#|        IS.probe(fi)
#|        if fi.stfs:
#|            fi.tid, fi.how = fi.stfs["title_id"], "its package header"
#|
#|
#|def check_match(fi):
#|    """a matched file: its size / login (when the listing didn't give them, or --verify) and a raw package's header"""
#|    if fi.ftype == "stfs?" and not fi.stfs:
#|        IS.probe(fi)
#|    elif fi.need_probe:
#|        IS.probe(fi)
#|    if fi.drop or not fi.stfs:
#|        return
#|    if fi.stfs["content_type"] == 0x000B0000:
#|        fi.drop = "it's a title update (000B0000), not the game - import_sources.bat adds title updates"
#|    elif fi.stfs["title_id"] != fi.tid:
#|        fi.drop = "its header is for title ID %s, not %s" % (fi.stfs["title_id"], fi.tid)
#|
#|
#|def run_pool(fn, items, workers, label):
#|    if not items:
#|        return
#|    say("  %s %s ..." % (label, plural(len(items), "file")))
#|    done = [0]
#|    t0 = time.time()
#|    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
#|        for _ in pool.map(fn, items):
#|            done[0] += 1
#|            if len(items) > 50 and (done[0] % 50 == 0) and time.time() - t0 > 2:
#|                say("    %d of %d" % (done[0], len(items)))
#|
#|
#|# ------------------------------------------------------------------ entries
#|def category_of(target, tid):
#|    t = (target.type or "").lower()
#|    if "arcade" in t or "xbla" in t or tid.startswith("5841"):
#|        return "Arcade"
#|    if "indie" in t or tid.startswith("5855"):
#|        return "Indie"
#|    return "Games"
#|
#|
#|def make_entry(fi, target, link, today, taken):
#|    tid = fi.tid
#|    title = fi.ptitle if fi.how == "name" else ""
#|    if fi.stfs and fi.stfs.get("name") and (not title or HEX_NAME.match(title)):
#|        title = fi.stfs["name"]
#|    if not title or HEX_NAME.match(title) or title.casefold() == tid.casefold():
#|        title = target.title
#|    title = utf8_cut(title, 128)
#|    e = {"title": title, "section": "xbox360", "kind": "game", "category": category_of(target, tid), "title_id": tid}
#|    if fi.ver:
#|        e["version"] = fi.ver
#|    if fi.stfs:
#|        e["media_id"] = fi.stfs["media_id"]
#|        e["package_type"] = "raw"
#|    else:
#|        e["package_type"] = fi.ftype
#|    e["archive_url"] = IS.url_encode(fi.url)
#|    if fi.parts:
#|        e["archive_parts"] = [IS.url_encode(p.url) for p in fi.parts]
#|    if fi.size is not None:
#|        e["size_bytes"] = fi.size
#|    if fi.sha256:
#|        e["sha256"] = fi.sha256
#|    if fi.sha1:
#|        e["sha1"] = fi.sha1.upper()
#|    if fi.auth or any(p.auth for p in fi.parts):
#|        e["requires_auth"] = True
#|    e["added_date"] = today
#|    e["_source"] = link
#|    how = {"name": "title ID in the name", "folder": "title ID in its folder's name"}.get(fi.how, fi.how)
#|    e["_found_by"] = "%s, %s (import_missing %s: %s, %s)" % (fi.found_by, how, VERSION, target.title, target.type or "?")
#|    cid = "my-" + make_clean_id(title, tid, fi.ver)
#|    if cid in taken:
#|        h = hashlib.sha1(e["archive_url"].encode("utf-8")).hexdigest()
#|        cid = "my-" + make_clean_id(title, tid, fi.ver, h[:6])
#|        n = 6
#|        while cid in taken and n < 40:
#|            n += 2
#|            cid = "my-" + make_clean_id(title, tid, fi.ver, h[:n])
#|    taken.add(cid)
#|    e["id"] = cid
#|    return e
#|
#|
#|def ordered(e):
#|    out = {k: e[k] for k in ORDER if k in e}
#|    out.update((k, v) for k, v in e.items() if k not in out and not k.startswith("_"))
#|    out.update((k, v) for k, v in e.items() if k not in out)
#|    return out
#|
#|
#|def tell_apart(entries):
#|    """two new entries with one title (versions of a game): '(v...)' after each, as build_catalog.py local does"""
#|    seen = {}
#|    for e in entries:
#|        seen.setdefault((e["title"].casefold(), e["title_id"]), []).append(e)
#|    for group in seen.values():
#|        if len(group) > 1 and len({e.get("version") for e in group}) == len(group):
#|            for e in group:
#|                if e.get("version"):
#|                    e["title"] = utf8_cut("%s (v%s)" % (e["title"], e["version"]), 128)
#|
#|
#|def ensure_gitignore(root, dry):
#|    """user_sources.json (+ .bak) in .gitignore, its BOM and line ends kept -> (lines added, git tracks it already)"""
#|    path = os.path.join(root, ".gitignore")
#|    try:
#|        with open(path, "rb") as f:
#|            raw = f.read()
#|    except OSError:
#|        raw = b""
#|    bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
#|    text = raw[len(bom):].decode("utf-8", "replace")
#|    nl = "\r\n" if "\r\n" in text else "\n"
#|    have = {ln.strip().lstrip("/") for ln in text.splitlines()}
#|    add = [ln for ln in GITIGNORE_LINES if ln not in have]
#|    tracked = git_tracks(root, GITIGNORE_LINES[0])
#|    if add and not dry:
#|        body = text
#|        if body and not body.endswith("\n"):
#|            body += nl
#|        if body:
#|            body += nl
#|        body += "# your own links (import_sources.py, import_missing.py): they stay on your PC" + nl + nl.join(add) + nl
#|        with open(path + ".part", "wb") as f:
#|            f.write(bom + body.encode("utf-8"))
#|        os.replace(path + ".part", path)
#|    return add, tracked
#|
#|
#|def git_tracks(root, name):
#|    """is <name> (in the folder's top level) in git's index? Read from .git\\index (versions 2 and 3: the name length
#|    is in the two bytes before the path); version 4 shortens paths, so any match of the bare name counts there"""
#|    try:
#|        with open(os.path.join(root, ".git", "index"), "rb") as f:
#|            raw = f.read()
#|    except OSError:
#|        return False
#|    if raw[:4] != b"DIRC":
#|        return False
#|    ver = int.from_bytes(raw[4:8], "big")
#|    pat = name.encode("utf-8") + b"\x00"
#|    i = raw.find(pat)
#|    while i >= 0:
#|        if ver >= 4:
#|            return True
#|        if i >= 2 and (int.from_bytes(raw[i - 2:i], "big") & 0x0FFF) == len(name):
#|            return True
#|        i = raw.find(pat, i + 1)
#|    return False
#|
#|
#|def write_lines(path, lines):
#|    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
#|        f.write("\n".join(lines) + "\n")
#|    os.replace(path + ".part", path)
#|
#|
#|# ------------------------------------------------------------------ the links
#|def read_links(path, before):
#|    """-> [(url, notes)] (links from before after the new ones); "again" = every link from before"""
#|    raw = []
#|    if path:
#|        with open(path, encoding="utf-8-sig") as f:
#|            raw = [ln for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
#|    else:
#|        say("Paste 1 to %d links, one per line. Finish with an empty line." % MAX_LINKS)
#|        if before:
#|            say("Or type  again  to hunt through the %s your entries came from." % plural(len(before), "link"))
#|        while True:
#|            try:
#|                ln = input("  link %d: " % (len(raw) + 1))
#|            except EOFError:
#|                break
#|            if not ln.strip():
#|                break
#|            if ln.strip().lower() == "again":
#|                raw.append("again")
#|                break
#|            parts = re.findall(r"https?://\S+", ln, re.I)
#|            raw += parts if len(parts) > 1 else [ln]
#|            if sum(1 for x in raw if x != "again") >= MAX_LINKS:
#|                say("  that's %d links - the most one run takes." % MAX_LINKS)
#|                break
#|    again = any(ln.strip().lower() == "again" for ln in raw)
#|    raw = [ln for ln in raw if ln.strip().lower() != "again"]
#|    links, seen = [], set()
#|    for ln in raw:
#|        url, notes, refused = IS.clean_link(ln)
#|        if refused:
#|            say("  left out %s: %s" % ("a link" if "@" in ln else short(ln.strip(), 70), refused))
#|            continue
#|        if url not in seen:
#|            seen.add(url)
#|            links.append((url, notes))
#|    if len(links) > MAX_LINKS:
#|        say("  %d links given - only the first %d are read." % (len(links), MAX_LINKS))
#|        links = links[:MAX_LINKS]
#|    if again:
#|        if not before:
#|            say("  again: none of your entries says which link it came from.")
#|        for u in before:
#|            url, notes, refused = IS.clean_link(u)
#|            if url and not refused and url not in seen:
#|                seen.add(url)
#|                links.append((url, notes))
#|    return links
#|
#|
#|# ------------------------------------------------------------------ main
#|def main(argv=None):
#|    ap = argparse.ArgumentParser(description="Hunt your own storage links for the titles a missing-downloads report lists and "
#|                                             "add only those to user_sources.json.", epilog="Created by V\u00a3XN\u00d8IR.")
#|    ap.add_argument("--missing", default=DEFAULT_MISSING, help="the report: a CSV (Title ID, Title, Type, Status columns) or a "
#|                                                               "TXT list of title IDs (default %(default)s here)")
#|    ap.add_argument("--include-aliases", action="store_true", help="also hunt rows marked \"Under shared indie ID 584E07D2\" "
#|                                                                   "or \"Under another title ID\"")
#|    ap.add_argument("--links", help="read the links from this text file instead of asking (one per line, # = comment, "
#|                                    "again = the links your entries came from)")
#|    ap.add_argument("-o", "--output", default=DEFAULT_OUT, help="the file to add to (default %(default)s here)")
#|    ap.add_argument("--probe-unknown", action="store_true", help="for files with no title ID in their name: read a .zip's own "
#|                                                                 "file list / a package's header (a few Range requests each)")
#|    ap.add_argument("--verify", action="store_true", help="also check size and login of matched files whose size the listing "
#|                                                          "already gives (one request each)")
#|    ap.add_argument("--subfolders", action="store_true", help="also read a folder page's real subfolders (one level)")
#|    ap.add_argument("--latest-only", action="store_true", help="of a title's files in one link keep only the newest version "
#|                                                               "(per disc)")
#|    ap.add_argument("--still-missing", nargs="?", const=STILL_MISSING, metavar="FILE",
#|                    help="save the title IDs still missing after this run (default file %s)" % STILL_MISSING)
#|    ap.add_argument("--workers", type=int, default=WORKERS, help="requests at a time (default %(default)s)")
#|    ap.add_argument("--yes", action="store_true", help="write without asking")
#|    ap.add_argument("--dry-run", action="store_true", help="show what would be added, write nothing")
#|    ap.add_argument("--timeout", type=float, default=20)
#|    ap.add_argument("--build-catalog", help="build_catalog.py to check the entries with (default: the one next to this script)")
#|    ap.add_argument("--version", action="version", version="import_missing.py " + VERSION)
#|    a = ap.parse_args(argv)
#|    try:
#|        sys.stdout.reconfigure(errors="replace")
#|    except Exception:
#|        pass
#|    say("import_missing %s - hunt your links for the titles your catalog has no download for - created by V\u00a3XN\u00d8IR" % VERSION)
#|    if not IS:
#|        say(IS_ERROR)
#|        return 2
#|    IS.TIMEOUT[0] = a.timeout
#|    workers = max(1, min(a.workers, 32))
#|    t0 = time.time()
#|    out = os.path.abspath(a.output)
#|    root = os.path.dirname(out)
#|    out_name = os.path.basename(out)
#|
#|    # 1. the targets
#|    rpath, rnote = find_report(a.missing, list(dict.fromkeys([os.getcwd(), root])))
#|    if rnote:
#|        say(rnote)
#|    if not rpath:
#|        say("Can't find the report %s. Put missing_downloads.csv here, or name it: --missing <file.csv or .txt>." % a.missing)
#|        return 2
#|    try:
#|        targets, aliases, st = load_report(rpath, a.include_aliases)
#|    except (OSError, ValueError) as x:
#|        say("%s can't be read: %s" % (rpath, x))
#|        return 2
#|    try:
#|        doc = {"schema": SCHEMA, "items": []}
#|        if os.path.exists(out):
#|            with open(out, encoding="utf-8-sig") as f:
#|                doc = json.load(f)
#|            if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
#|                raise ValueError("it isn't an %s file (no \"items\" list)" % SCHEMA)
#|    except (OSError, ValueError) as x:
#|        say("%s can't be read (%s). Fix or move it first - nothing was changed." % (out, x))
#|        return 1
#|    olds = [it for it in doc["items"] if isinstance(it, dict)]
#|    have_by, known_links, notes = load_have(root, olds, out_name)
#|    for n in notes:
#|        say("  note: %s" % n)
#|    have_all = set().union(*have_by.values()) if have_by else set()
#|    addon_links = load_addon_links(root)
#|    listed = len(targets)
#|    covered = {}
#|    for tid in list(targets):
#|        src = next((s for s, tids in have_by.items() if tid in tids), None)
#|        if src:
#|            covered[src] = covered.get(src, 0) + 1
#|            del targets[tid]
#|    rname = os.path.basename(rpath)
#|    say("Loaded %s to hunt from %s" % (plural(len(targets), "target Title ID"), rname))
#|    bits = []
#|    if st["target"]:
#|        bits.append("%s marked No download" % plural(st["target"], "row") if st["status_col"] else
#|                    "%s in the list" % plural(st["target"], "title ID"))
#|    if a.include_aliases and st["alias"]:
#|        bits.append("%s marked Under shared indie ID / another title ID (--include-aliases)" % plural(st["alias"], "row"))
#|    say("  " + ("; ".join(bits) or "%s in the list" % plural(listed, "title ID")))
#|    if st["alias"] and not a.include_aliases:
#|        say("  %s marked Under shared indie ID 584E07D2 / Under another title ID left out (--include-aliases hunts them too)" %
#|            plural(st["alias"], "row"))
#|    for s, n in sorted(covered.items(), key=lambda x: -x[1]):
#|        say("  %s left out: already %s a game download in %s" % (plural(n, "title ID"), "has" if n == 1 else "have", s))
#|    if st["other"]:
#|        say("  %s with another status left out (%s)" % (plural(st["other"], "row"),
#|                                                       ", ".join("%s: %d" % kv for kv in list(st["other_names"].items())[:4])))
#|    if st["bad"] or st["dupes"]:
#|        say("  %s without a valid title ID, %s listed twice - left out" % (plural(st["bad"], "row"), plural(st["dupes"], "row")))
#|    if not targets:
#|        say("Nothing to hunt - every title ID in the report already has a download (or none is marked No download).")
#|        if a.still_missing and not a.dry_run:
#|            write_still(a.still_missing, root, {}, rname)
#|        return 1
#|    before, before_n = links_before(olds, root)
#|
#|    # 2. the links
#|    say("")
#|    links = read_links(a.links, before)
#|    if not links:
#|        say("No links - nothing written.")
#|        return 1
#|    today = time.strftime("%Y-%m-%d")
#|    taken = IS.taken_ids(root, olds)
#|    remaining = dict(targets)
#|    found_tids, new, per_link, refused = {}, [], [], []
#|    tot = {"files": 0, "known": 0, "addon_link": 0, "have": 0, "alias": 0, "not_listed": 0, "unknown": 0, "earlier": 0,
#|           "addon_name": 0, "dropped": 0, "unreadable": 0}
#|    for no, (link, lnotes) in enumerate(links, 1):
#|        say("[%d/%d] %s%s" % (no, len(links), short(link), "  (from before)" if link in before_n else ""))
#|        for n in lnotes:
#|            say("  note: %s" % n)
#|        src = scan_link(link, a)
#|        for n in src.notes:
#|            say("  note: %s" % n)
#|        if src.files:
#|            src.files, dropped = IS.group_volumes(src.files)
#|            if dropped:
#|                say("  note: %s left out (RAR volumes without their first volume)" % plural(dropped, "volume"))
#|        if not src.files:
#|            say("  skipped: %s" % (src.why or "nothing in it"))
#|            per_link.append((link, 0, []))
#|            say("")
#|            continue
#|        c = dict.fromkeys(tot, 0)
#|        c["files"] = len(src.files)
#|        matched, unknown = [], []
#|        for fi in src.files:
#|            fi.tid = fi.how = ""
#|            fi.need_probe = False
#|            if IS.url_encode(fi.url) in known_links:
#|                c["known"] += 1
#|                continue
#|            if IS.url_encode(fi.url) in addon_links:
#|                c["addon_link"] += 1
#|                continue
#|            tid, how = identify(fi, link, remaining)
#|            if not tid:
#|                unknown.append(fi)
#|                continue
#|            fi.tid, fi.how = tid, how
#|            if tid in remaining:
#|                matched.append(fi)
#|            elif tid in found_tids:
#|                c["earlier"] += 1
#|            elif tid in have_all:
#|                c["have"] += 1
#|            elif tid in aliases:
#|                c["alias"] += 1
#|            else:
#|                c["not_listed"] += 1
#|        if unknown and a.probe_unknown:
#|            can = [f for f in unknown if f.ftype in ("zip", "stfs?")]
#|            run_pool(lambda f: probe_unknown(f, remaining), can, workers, "reading the file list / header of")
#|            for f in can:
#|                if f.drop:
#|                    c["dropped"] += 1
#|                    say("  left out %s: %s" % (stem_of(f.name)[:50], f.drop))
#|                elif f.tid and f.tid in remaining:
#|                    matched.append(f)
#|                elif f.tid in found_tids:
#|                    c["earlier"] += 1
#|                elif f.tid in have_all:
#|                    c["have"] += 1
#|                elif f.tid:
#|                    c["not_listed"] += 1
#|                else:
#|                    c["unknown"] += 1
#|            c["unreadable"] += len(unknown) - len(can)
#|        else:
#|            c["unknown"] += len(unknown)
#|        keep = []
#|        for f in matched:                             # "Alan Wake DLC_4D530805.zip": not the game, unless the title says so
#|            extra = addon_words(" ".join([stem_of(f.name)] + folder_parts(f, link) + [urllib.parse.urlsplit(link).path])) - \
#|                addon_words(remaining[f.tid].title)
#|            if extra:
#|                c["addon_name"] += 1
#|                say("  left out %s: it looks like an add-on or title update (%s), not the game" % (stem_of(f.name)[:50],
#|                                                                                                ", ".join(sorted(extra))))
#|            else:
#|                keep.append(f)
#|        matched = keep
#|        if a.latest_only and matched:
#|            best = {}
#|            for f in matched:
#|                k = (f.tid, (DISC_RE.search(f.name) or [None, ""])[1])
#|                if k not in best or version_key(f.ver) > version_key(best[k].ver):
#|                    best[k] = f
#|            c["dropped"] += len(matched) - len(best)
#|            matched = [f for f in matched if best.get((f.tid, (DISC_RE.search(f.name) or [None, ""])[1])) is f]
#|        for f in matched:
#|            f.need_probe = a.verify or f.size is None or (f.found_by == "direct link")
#|        needs = [f for f in matched if f.need_probe or (f.ftype == "stfs?" and not f.stfs)]
#|        run_pool(check_match, needs, workers, "checking (size, login, package header) of")
#|        for f in matched:
#|            if f not in needs:
#|                check_match(f)                        # no request: a header read already, or the listing's size
#|        for f in matched:
#|            if len(matched) == 1 and f.found_by == "direct link" and f.ftype == "rar" and not f.parts:
#|                IS.find_more_volumes(f)
#|            if f.drop:
#|                c["dropped"] += 1
#|                say("  left out %s: %s" % (stem_of(f.name)[:50], f.drop))
#|        matched = [f for f in matched if not f.drop]
#|        got = {}
#|        link_new = []
#|        for f in matched:
#|            e = make_entry(f, remaining[f.tid], link, today, taken)
#|            link_new.append(e)
#|            got.setdefault(f.tid, []).append(e)
#|        tell_apart(link_new)
#|        new += link_new
#|        for tid in got:
#|            found_tids[tid] = link
#|            del remaining[tid]
#|        for k in tot:
#|            tot[k] += c[k]
#|        bits = ["%s listed" % plural(c["files"], "file")]
#|        if c["known"]:
#|            bits.append("%d already in your files" % c["known"])
#|        if c["have"]:
#|            bits.append("%d for games you have" % c["have"])
#|        if c["not_listed"]:
#|            bits.append("%d not in the report" % c["not_listed"])
#|        if c["alias"]:
#|            bits.append("%d alias rows" % c["alias"])
#|        if c["earlier"]:
#|            bits.append("%d for titles found earlier in this run" % c["earlier"])
#|        if c["addon_link"]:
#|            bits.append("%d in your add-on lists" % c["addon_link"])
#|        if c["unknown"]:
#|            bits.append("%d with no title ID in the name%s" % (c["unknown"], "" if a.probe_unknown else " (--probe-unknown)"))
#|        if c["unreadable"]:
#|            bits.append("%d .7z/.rar with no title ID (can't be read without downloading)" % c["unreadable"])
#|        say("  " + ", ".join(bits))
#|        if src.vc:
#|            say("  %s left alone (they list the inside of one archive)" % plural(src.vc, "(View Contents) link"))
#|        if src.subs_left:
#|            say("  %s not read (--subfolders reads them, one level down)" % plural(src.subs_left, "subfolder"))
#|        if got:
#|            names = ["%s (%s)" % (remaining_title(targets, t), t) for t in got]
#|            say("  found %s: %s%s" % (plural(len(got), "missing title"), ", ".join(names[:8]),
#|                                      " ... and %d more" % (len(names) - 8) if len(names) > 8 else ""))
#|            locked = sum(1 for e in link_new if e.get("requires_auth"))
#|            if locked:
#|                say("  %d of them need%s a login (lock badge: the console uses Hdd1:\\Artemis360\\auth.cfg)" % (locked, "s" if locked == 1 else ""))
#|        else:
#|            say("  no missing titles in it")
#|        per_link.append((link, len(got), list(got)))
#|        say("")
#|
#|    # 3. merge, check, write
#|    bc, _ = IS.load_build_catalog(a.build_catalog, root)
#|    if bc and new:
#|        ok_new = []
#|        for e in new:
#|            _, errs, warns = bc.live_check(dict(e), e["id"] + ".json")
#|            if errs:
#|                refused.append((e, errs))
#|                remaining[e["title_id"]] = targets[e["title_id"]]
#|                found_tids.pop(e["title_id"], None)
#|            else:
#|                ok_new.append(e)
#|        new = ok_new
#|        for e, errs in refused:
#|            say("  left out %s: build_catalog.py would stop on it (%s)" % (e["id"], "; ".join(errs)))
#|        for tid in {e["title_id"] for e in new}:     # a title with one entry refused and another kept is still found
#|            remaining.pop(tid, None)
#|    secs = time.time() - t0
#|    nfound = len({e["title_id"] for e in new})
#|    say("Scanned %s: %s listed; %s skipped without a request; %s in %.1f s." % (
#|        plural(len(links), "link"), plural(tot["files"], "file"),
#|        format(tot["known"] + tot["have"] + tot["not_listed"] + tot["alias"] + tot["earlier"] + tot["addon_link"] +
#|               (0 if a.probe_unknown else tot["unknown"]) + tot["unreadable"], ","),
#|        plural(REQUESTS[0], "request"), secs))
#|    say("Found %s of the %s hunted (%s)." % (plural(nfound, "missing title"), format(len(targets), ","),
#|                                             plural(len(new), "new entry", "new entries")))
#|    yields = [(l, n, t) for l, n, t in per_link if n]
#|    if yields:
#|        say("Links that found titles:")
#|        for l, n, t in yields:
#|            say("  %5s  %s" % (format(n, ","), short(l, 84)))
#|    say("Still missing: %s." % plural(len(remaining), "target Title ID"))
#|    if tot["unknown"] and not a.probe_unknown:
#|        say("  %s had no title ID in the name: --probe-unknown reads a .zip's file list / a package's header to tell." %
#|            plural(tot["unknown"], "file"))
#|    if not new:
#|        say("Nothing new to add - nothing written.")
#|        if a.still_missing and not a.dry_run:
#|            write_still(a.still_missing, root, remaining, rname)
#|        return 1
#|    if a.dry_run:
#|        for e in new[:20]:
#|            say("  would add %s  %s" % (e["title_id"], e["title"]))
#|        if len(new) > 20:
#|            say("  ... and %d more" % (len(new) - 20))
#|        say("Dry run: nothing written.")
#|        return 0
#|    if not a.yes:
#|        try:
#|            v = input("Add %s to %s? [Y/n] " % (plural(len(new), "entry", "entries"), out_name)).strip().lower()
#|        except EOFError:
#|            v = ""
#|        if v and not v.startswith("y"):
#|            say("Nothing written.")
#|            return 1
#|    items = [IS.ordered(IS.encode_entry_urls(it)) for it in olds] + [ordered(e) for e in new]
#|    bad = IS.safety_check(items)
#|    if bad:
#|        say("Stopped before writing: something that looks like a login is in an entry (%s). Nothing was written." % "; ".join(bad[:3]))
#|        return 1
#|    doc_out = dict(doc)
#|    doc_out["schema"] = doc.get("schema") or SCHEMA
#|    if not doc.get("about"):
#|        doc_out["about"] = ("Your own links for Artemis 360 (import_sources.py / import_missing.py, created by V\u00a3XN\u00d8IR). "
#|                            "build_catalog.py local adds them to local_catalog\\Artemis360\\catalog.json. Never put a login, "
#|                            "cookie or token in here.")
#|    doc_out["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
#|    doc_out["items"] = items
#|    head = [k for k in ("schema", "about", "updated", "items") if k in doc_out]
#|    doc_out = dict([(k, doc_out[k]) for k in head] + [(k, v) for k, v in doc_out.items() if k not in head])
#|    try:
#|        IS.write_json(out, doc_out)
#|    except OSError as x:
#|        say("Couldn't write %s: %s" % (out, x))
#|        return 1
#|    say("Wrote %s: %s added (%s in all)." % (out_name, plural(len(new), "entry", "entries"), plural(len(items), "entry", "entries")))
#|    add, tracked = ensure_gitignore(root, False)
#|    if add:
#|        say("  .gitignore: added %s, so it stays on your PC." % " and ".join(add))
#|    if tracked:
#|        say("  note: git already tracks %s, and .gitignore doesn't change that. Not published yet: Undo the commit in GitHub "
#|            "Desktop and commit again. Published already: run  git rm --cached %s  once, then commit." % (out_name, out_name))
#|    if a.still_missing:
#|        write_still(a.still_missing, root, remaining, rname)
#|    say("Next: build_local.bat (py build_catalog.py local .) puts them in local_catalog\\Artemis360\\catalog.json.")
#|    return 0
#|
#|
#|def remaining_title(targets, tid):
#|    t = targets.get(tid)
#|    return t.title if t else tid
#|
#|
#|def write_still(path, root, remaining, rname):
#|    p = path if os.path.isabs(path) else os.path.join(root, path)
#|    lines = ["# %s - import_missing.py %s (created by V\u00a3XN\u00d8IR), %s: %s still missing from %s." % (
#|        os.path.basename(p), VERSION, time.strftime("%Y-%m-%d %H:%M"), plural(len(remaining), "title ID"), rname),
#|             "# Title ID<tab>Title<tab>Type. Carry on with:  import_missing.bat --missing %s" % os.path.basename(p)]
#|    for t in sorted(remaining.values(), key=lambda t: (t.title.casefold(), t.tid)):
#|        lines.append("%s\t%s\t%s" % (t.tid, t.title.replace("\t", " "), t.type.replace("\t", " ")))
#|    try:
#|        write_lines(p, lines)
#|        say("Saved %s (%s)." % (os.path.basename(p), plural(len(remaining), "title ID")))
#|    except OSError as x:
#|        say("Couldn't write %s: %s" % (p, x))
#|
#|
#|if __name__ == "__main__":
#|    try:
#|        sys.exit(main())
#|    except KeyboardInterrupt:
#|        print("\nStopped - nothing was written.")
#|        sys.exit(130)
#@end import_missing.py

#@tool import_and_split.py version=1.0 sha256=530bf87d8f20f4862380c0f601f6abb0792e36327244d0ebe8b6b4058d55b3d4 lines=1636
#|#!/usr/bin/env python3
#|# -*- coding: utf-8 -*-
#|"""
#|import_and_split.py 1.0 - Artemis 360 catalog tools
#|Created by V\u00a3XN\u00d8IR. Python 3, standard library only (nothing to install).
#|
#|Two jobs in one run:
#|
#|  A  IMPORT  Reads 1 to 12 storage links and puts every .zip / .7z / .rar in them
#|             into ONE combined catalog (schema artemis.catalog/1, ids "my-..."):
#|                 local_catalog\\Artemis360\\imported_catalog.json     (--catalog-out)
#|  B  SPLIT   Writes each of those items as its own entries\\<id>.json ("my-" taken
#|             off), the form build.bat compiles into catalog.json.    (--output-dir)
#|
#|Links it reads
#|  - item links   https://archive.org/details/<id>   or   .../metadata/<id>
#|                 (the item's JSON file list; if that fails, <id>_files.xml; then
#|                 the /download/<id>/ folder page)
#|  - folder pages https://archive.org/download/<id>/ (read through the item's
#|                 metadata), Apache / nginx / IIS "Index of" pages, nginx JSON
#|  - direct links to one .zip / .7z / .rar (x.part1.rar finds its other volumes)
#|
#|File names it understands
#|  <Game Title>_<TITLEID>_v<VERSION>.zip
#|  <Game Title>_<TITLEID>_v<VERSION>_<40-hex SHA-1>.zip
#|    -> title, title_id (8 hex, upper case), version ("v0.0.1.2"), sha1
#|
#|Sections (guessed from the link, the item's title and folder names, or picked by you)
#|  1  Games          xbox360 / game / Games
#|  2  Arcade (XBLA)  xbox360 / game / Arcade
#|  3  Indie (XNA)    xbox360 / game / Indie
#|  4  Demos          xbox360 / demo / Demos  (kind "game" while build_catalog.py has
#|                                             no "demo" kind - build.bat would stop)
#|  5  Original Xbox  og_xbox / game / Original Xbox
#|
#|Use
#|  import_and_split.bat                       paste links, answer the questions
#|  import_and_split.bat --url LINK --url LINK2 --latest-only
#|  import_and_split.bat --links links.txt --dedupe-sha1 --dry-run
#|  links.txt: one link per line, '#' starts a comment; "| arcade" after a link
#|  (games / arcade / indie / demos / og) picks that link's section.
#|
#|Safety
#|  - nothing in entries\\ is overwritten without --force; --force refreshes the
#|    files that hold the same links and keeps their id, added_date, likes,
#|    weekly_downloads and any field you added by hand
#|  - a link that is already in entries\\ (under any file name) is never added twice
#|  - logins: none are ever sent or written; token / signature parameters are taken
#|    out of links, user:password@ links are refused; HTTP 401/403, sign-in pages,
#|    restricted items and private files get "requires_auth": true
#|  - every entry is checked with build_catalog.py's own live_check (when it's in
#|    the catalog folder), so build.bat won't stop on it
#|
#|Exit codes: 0 OK, 1 a file couldn't be written, 2 nothing usable / bad options.
#|"""
#|
#|import argparse
#|import concurrent.futures
#|import datetime
#|import hashlib
#|import html.parser
#|import http.client
#|import importlib.util
#|import json
#|import os
#|import re
#|import sys
#|import time
#|import unicodedata
#|import urllib.error
#|import urllib.parse
#|import urllib.request
#|import xml.etree.ElementTree as ET
#|from pathlib import Path
#|
#|TOOL_NAME = "import_and_split"
#|TOOL_VERSION = "1.0"
#|CREATOR = "V\u00a3XN\u00d8IR"
#|UA = "Artemis360-%s/%s" % (TOOL_NAME, TOOL_VERSION)
#|
#|MAX_LINKS = 12
#|USER_PREFIX = "my-"
#|ID_MAX = 64                       # build_catalog's ID_RE: a-z 0-9 . _ -, up to 64
#|CLEAN_ID_MAX = ID_MAX - len(USER_PREFIX)   # so "my-" + id still fits
#|TITLE_MAX = 128                   # LIVE_FIELDS title: str128 (bytes)
#|CATEGORY_MAX = 48
#|ZERO_SHA256 = "0" * 64
#|DEFAULT_CATALOG = os.path.join("local_catalog", "Artemis360", "imported_catalog.json")
#|DEFAULT_OUTPUT = "entries"
#|CATALOG_SCHEMA = "artemis.catalog/1"
#|CATALOG_ID = "artemis360-imported"
#|CATALOG_NAME = "Artemis 360 imported links"
#|MAX_BODY = 64 << 20               # a metadata answer for a 3,500-file item is a few MB
#|
#|# entries\<id>.json fields, in this order
#|ORDER = ("id", "title", "section", "kind", "category", "weekly_downloads", "likes", "added_date", "version",
#|         "description", "title_id", "package_type", "archive_url", "archive_parts", "size_bytes", "sha1", "sha256",
#|         "requires_auth")
#|TOOL_FIELDS = set(ORDER)
#|KEEP_ON_FORCE = ("id", "added_date", "weekly_downloads", "likes")
#|
#|# (key, label, section, kind, category)
#|GROUPS = (
#|    ("games", "Games", "xbox360", "game", "Games"),
#|    ("arcade", "Arcade (XBLA)", "xbox360", "game", "Arcade"),
#|    ("indie", "Indie (XNA)", "xbox360", "game", "Indie"),
#|    ("demos", "Demos", "xbox360", "demo", "Demos"),
#|    ("og", "Original Xbox", "og_xbox", "game", "Original Xbox"),
#|)
#|GROUP = {g[0]: g for g in GROUPS}
#|GROUP_ALIAS = {
#|    "1": "games", "games": "games", "game": "games", "full": "games", "360": "games", "xbox360": "games", "god": "games",
#|    "2": "arcade", "arcade": "arcade", "xbla": "arcade",
#|    "3": "indie", "indie": "indie", "indies": "indie", "xna": "indie", "xblig": "indie",
#|    "4": "demos", "demos": "demos", "demo": "demos", "trial": "demos", "trials": "demos",
#|    "5": "og", "og": "og", "og_xbox": "og", "ogxbox": "og", "original": "og", "original_xbox": "og", "xbox1": "og",
#|    "bc": "og", "classic": "og",
#|}
#|# checked in this order on the link + item title (+ collections), then on each file's folders
#|GROUP_RULES = (
#|    ("demos", re.compile(r"\b(?:demos?|trials?)\b")),
#|    ("indie", re.compile(r"\b(?:indies?|xna|xblig|community games?)\b")),
#|    ("og", re.compile(r"\b(?:original xbox|og xbox|ogxbox|xbox ?1|xbox classic|classic xbox|"
#|                      r"backwards? compatib\w*|bc)\b")),
#|    ("arcade", re.compile(r"\b(?:xbla|arcade)\b")),
#|)
#|
#|SECTIONS = ("xbox360", "og_xbox", "ports", "homebrew")
#|SECTION_ALIAS = {"xbox_360": "xbox360", "360": "xbox360", "x360": "xbox360", "xbox360": "xbox360",
#|                 "original_xbox": "og_xbox", "og_xbox": "og_xbox", "ogxbox": "og_xbox", "og": "og_xbox",
#|                 "xbox1": "og_xbox", "xbox_1": "og_xbox", "classic": "og_xbox", "xbox_classic": "og_xbox",
#|                 "port": "ports", "ports": "ports", "homebrew": "homebrew"}
#|KINDS = ("game", "port", "patch", "homebrew", "title_update", "dlc", "demo")
#|
#|IGNORE_NAME = re.compile(r"(?:_meta\.xml|_files\.xml|_meta\.sqlite|_reviews\.xml|\.sqlite3?|_thumb\.[a-z0-9]+|"
#|                         r"__ia_thumb\.[a-z0-9]+|_itemimage\.[a-z0-9]+|\.torrent|thumbs\.db|desktop\.ini|\.ds_store|"
#|                         r"\.htaccess|\.htpasswd|^(?:sha256sums|sha1sums|md5sums|sha512sums|readme|license|licence|"
#|                         r"changelog|copying|authors|index)(?:\.(?:txt|md|html?))?)$", re.I)
#|ARCHIVE_EXT = {".zip": "zip", ".7z": "7z", ".rar": "rar"}
#|PART_RAR = re.compile(r"^(?P<base>.*)\.part(?P<n>\d+)\.rar$", re.I)
#|OLD_VOL = re.compile(r"^(?P<base>.*)\.r(?P<n>\d\d)$", re.I)
#|LOGIN_SEG = re.compile(r"^(?:login|signin|sign-in|sign_in|logon|log-in|log_in)(?:\.(?:php|html?|aspx|jsp))?$", re.I)
#|SECRET_PARAM = re.compile(r"^(?:token|access_?token|auth|auth_?token|authorization|api_?key|apikey|key|sig|signature|"
#|                          r"secret|session|session_?id|sessid|sid|cookie|password|passwd|pass|pwd|expires|policy|"
#|                          r"key-pair-id|x-amz-.*|x-goog-.*|googleaccessid|se|sp|sv|sr|st|skoid|sktid|skt|ske|sks|skv)$",
#|                          re.I)
#|
#|# "<Game Title>_<TITLEID>_v<VERSION>[_<SHA-1>]" (spaces work as well as "_"; "(TITLEID)" / "[TITLEID]" too)
#|NAME_FULL = re.compile(r"^(?P<title>.*?)[\s_]+[\[(]?(?P<tid>[0-9A-Fa-f]{8})[\])]?[\s_]+[vV](?P<ver>\d+(?:\.\d+){0,5})"
#|                       r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?(?P<tags>(?:[\s_]*[\[(][^\])]*[\])])*)[\s_]*$")
#|NAME_TID = re.compile(r"^(?P<title>.*?\S)[\s_]*[\[(]?\b(?P<tid>[0-9A-Fa-f]{8})\b[\])]?"
#|                      r"(?:[\s_]+(?P<sha1>[0-9A-Fa-f]{40}))?$")
#|NAME_SHA1 = re.compile(r"^(?P<title>.*?\S)[\s_]+(?P<sha1>[0-9A-Fa-f]{40})$")
#|HEX40 = re.compile(r"^[0-9A-Fa-f]{40}$")
#|DISC_RE = re.compile(r"\b(?:disc|disk|dvd|cd)\s*[-_#]?\s*(\d+)\b", re.I)
#|TAG_RE = re.compile(r"[(\[]([^)\]]+)[)\]]")
#|REGION_WORDS = {
#|    "usa", "us", "ntsc", "ntsc-u", "ntsc-uc", "ntsc-j", "ntsc-k", "europe", "eu", "eur", "pal", "japan", "jp", "jpn",
#|    "asia", "korea", "kor", "kr", "australia", "aus", "au", "uk", "germany", "ger", "de", "france", "fra", "fr",
#|    "spain", "spa", "es", "italy", "ita", "it", "world", "russia", "rus", "ru", "china", "chn", "cn", "brazil", "br",
#|    "taiwan", "tw", "hong kong", "hk", "nordic", "scandinavia", "netherlands", "nl", "poland", "pl", "canada", "ca",
#|    "latin america", "mexico", "mx", "region free", "en", "ja", "ko", "zh", "pt", "sv", "multi", "multi3", "multi5",
#|    "multi6", "rev 1", "rev 2", "rev 3", "rev a", "rev b", "v1", "v2", "beta", "proto", "prototype",
#|}
#|WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(10)} | {"lpt%d" % i for i in range(10)}
#|
#|TIMEOUT = [30.0]
#|QUIET = [False]
#|
#|
#|# ====================================================================== small helpers
#|def say(s=""):
#|    if not QUIET[0]:
#|        print(s, flush=True)
#|
#|
#|def plural(n, word, many=None):
#|    return "%s %s" % (format(n, ","), word if n == 1 else (many or word + "s"))
#|
#|
#|def fmt_size(n):
#|    if n is None:
#|        return "size unknown"
#|    for unit, shift in (("GB", 30), ("MB", 20), ("KB", 10)):
#|        if n >= 1 << shift:
#|            return "%.1f %s" % (n / float(1 << shift), unit)
#|    return "%d bytes" % n
#|
#|
#|def short(url, width=96):
#|    return url if len(url) <= width else url[:width // 2 - 2] + " ... " + url[-(width // 2 - 3):]
#|
#|
#|def utf8_cut(s, limit):
#|    b = s.encode("utf-8")
#|    if len(b) <= limit:
#|        return s
#|    return b[:limit].decode("utf-8", "ignore").rstrip()
#|
#|
#|def find_repo_root():
#|    """the catalog folder: the first of cwd / the script's parent / the script's own folder that has entries\\ or
#|    build.bat in it"""
#|    here = Path(__file__).resolve().parent
#|    for cand in (Path.cwd(), here.parent, here):
#|        if (cand / "entries").is_dir() or (cand / "build.bat").is_file() or (cand / "build_catalog.py").is_file():
#|            return cand
#|    return Path.cwd()
#|
#|
#|def show_path(path, root):
#|    try:
#|        return str(Path(path).resolve().relative_to(Path(root).resolve()))
#|    except ValueError:
#|        return str(path)
#|
#|
#|def write_atomic(path, data, backup=False):
#|    path = Path(path)
#|    path.parent.mkdir(parents=True, exist_ok=True)
#|    tmp = path.with_name(path.name + ".part")
#|    with open(str(tmp), "wb") as f:
#|        f.write(data)
#|    if backup and path.exists():
#|        bak = path.with_name(path.name + ".bak")
#|        try:
#|            if bak.exists():
#|                bak.unlink()
#|            os.replace(str(path), str(bak))
#|        except OSError:
#|            pass
#|    os.replace(str(tmp), str(path))
#|
#|
#|def today_str():
#|    return datetime.date.today().isoformat()
#|
#|
#|# ====================================================================== links
#|PCT_ESC = re.compile(r"%[0-9A-Fa-f]{2}")
#|URL_PATH_SAFE = "/:@!$&'()*+,;=~-._"
#|URL_QUERY_SAFE = "/?:@!$&'()*+,;=~-._"
#|
#|
#|def _pct(s, safe):
#|    out, pos = [], 0
#|    for m in PCT_ESC.finditer(s):                 # a %XX already there stays (upper-case hex): never encoded twice
#|        out.append(urllib.parse.quote(s[pos:m.start()], safe=safe))
#|        out.append(m.group(0).upper())
#|        pos = m.end()
#|    out.append(urllib.parse.quote(s[pos:], safe=safe))
#|    return "".join(out)
#|
#|
#|def url_encode(url):
#|    """the same rule as build_catalog.py 2.11+ / import_sources.py 1.4+: spaces and non-ASCII characters in the path,
#|    query and fragment UTF-8 percent-encoded (\u2122 -> %E2%84%A2), %XX kept as it is (never doubled), the delimiters
#|    kept, an international host name in its IDNA form. Running it again changes nothing."""
#|    if not isinstance(url, str) or not url.strip():
#|        return url
#|    u = urllib.parse.urlsplit(url.strip())
#|    netloc = u.netloc
#|    if netloc and "@" not in netloc and not netloc.startswith("["):
#|        host, port = (netloc.rsplit(":", 1) + [""])[:2] if netloc.count(":") == 1 else (netloc, "")
#|        if not host.isascii():
#|            try:
#|                host = ".".join(lab.encode("idna").decode("ascii") if not lab.isascii() else lab for lab in host.split("."))
#|            except UnicodeError:
#|                pass
#|        netloc = host + (":" + port if port else "")
#|    return urllib.parse.urlunsplit((u.scheme, netloc, _pct(u.path, URL_PATH_SAFE), _pct(u.query, URL_QUERY_SAFE),
#|                                    _pct(u.fragment, URL_QUERY_SAFE)))
#|
#|
#|def url_key(url):
#|    """a link compared by what it points at: http/https, www., %26 / & and %20 / space count as the same"""
#|    if not isinstance(url, str):
#|        return ""
#|    u = urllib.parse.urlsplit(url.strip())
#|    host = u.netloc.lower()
#|    if host.startswith("www."):
#|        host = host[4:]
#|    q = urllib.parse.unquote(u.query)
#|    return host + urllib.parse.unquote(u.path) + ("?" + q if q else "")
#|
#|
#|def is_login_url(url):
#|    return any(LOGIN_SEG.match(seg) for seg in urllib.parse.urlsplit(url).path.split("/") if seg)
#|
#|
#|def clean_link(raw):
#|    """-> (clean link, [notes], refusal or ""). Takes tokens out, refuses user:password@, encodes the rest."""
#|    s = raw.strip().strip("<>\"'").strip()
#|    notes = []
#|    u = urllib.parse.urlsplit(s)
#|    if u.scheme.lower() not in ("http", "https") or not u.netloc:
#|        return None, notes, "not an http(s) link"
#|    if "@" in u.netloc:
#|        return None, notes, ("it has a user name and password in it (user:pass@host). Links can't carry logins: "
#|                             "paste the plain link (the login goes in auth.cfg on the console)")
#|    kept, gone = [], []
#|    for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True):
#|        (gone if SECRET_PARAM.match(k) else kept).append((k, v))
#|    if gone:
#|        notes.append("took %s out of the link (a token or signature can't be kept in a catalog)" %
#|                     ", ".join(sorted({k for k, _ in gone})))
#|    host = u.netloc.lower()
#|    if host == "www.archive.org":
#|        host = "archive.org"
#|    q = urllib.parse.urlencode(kept, quote_via=urllib.parse.quote, safe="/:@!$'()*+,;~-._")
#|    return url_encode(urllib.parse.urlunsplit((u.scheme.lower(), host, _pct(u.path or "/", URL_PATH_SAFE), q, ""))), notes, ""
#|
#|
#|def url_secret(url):
#|    """the reason a link can't be written, or "" (the last check before anything is written)"""
#|    u = urllib.parse.urlsplit(url)
#|    if "@" in u.netloc:
#|        return "user:password@ in the link"
#|    bad = [k for k, _ in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if SECRET_PARAM.match(k)]
#|    return ("token-like parameter %s in the link" % ", ".join(bad)) if bad else ""
#|
#|
#|def last_name(url):
#|    return urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])
#|
#|
#|def file_type(name):
#|    """-> zip | 7z | rar | rvol | None (left out)"""
#|    base = name.rstrip("/").rsplit("/", 1)[-1]
#|    if not base or base.startswith(".") or IGNORE_NAME.search(base):
#|        return None
#|    low = base.lower()
#|    for ext, t in ARCHIVE_EXT.items():
#|        if low.endswith(ext):
#|            return t
#|    if OLD_VOL.match(base):
#|        return "rvol"
#|    return None
#|
#|
#|# ====================================================================== HTTP (no logins, ever)
#|class LoginRedirect(Exception):
#|    def __init__(self, url):
#|        Exception.__init__(self, url)
#|        self.url = url
#|
#|
#|class Redirects(urllib.request.HTTPRedirectHandler):
#|    def redirect_request(self, req, fp, code, msg, headers, newurl):
#|        if urllib.parse.urlsplit(newurl).scheme.lower() not in ("http", "https"):
#|            raise urllib.error.HTTPError(newurl, code, "redirect to a non-web link", headers, fp)
#|        if is_login_url(newurl):
#|            raise LoginRedirect(newurl)
#|        new = urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)
#|        if new is not None and req.get_method() == "HEAD":
#|            new.method = "HEAD"           # urllib turns a redirected HEAD into a GET (= the whole file)
#|        return new
#|
#|
#|OPENER = urllib.request.build_opener(Redirects)
#|
#|
#|class Resp(object):
#|    def __init__(self, status, url, headers=None, body=b"", note=""):
#|        self.status, self.url, self.headers, self.body, self.note = status, url, headers, body, note
#|
#|    def header(self, name):
#|        return (self.headers.get(name) if self.headers is not None else None) or ""
#|
#|
#|def fetch(url, method="GET", headers=None, limit=MAX_BODY, timeout=None):
#|    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity"}
#|    if headers:
#|        h.update(headers)
#|    req = urllib.request.Request(url, headers=h, method=method)
#|    try:
#|        with OPENER.open(req, timeout=timeout or TIMEOUT[0]) as r:
#|            body = b""
#|            if method != "HEAD" and limit:
#|                chunks, got = [], 0
#|                while got < limit:
#|                    b = r.read(min(1 << 16, limit - got))
#|                    if not b:
#|                        break
#|                    chunks.append(b)
#|                    got += len(b)
#|                body = b"".join(chunks)
#|            return Resp(r.status, r.geturl(), r.headers, body)
#|    except LoginRedirect as x:
#|        return Resp("login", x.url, note="sends you to a sign-in page")
#|    except urllib.error.HTTPError as e:
#|        body = b""
#|        try:
#|            body = e.read(1 << 16)
#|        except Exception:
#|            pass
#|        return Resp(e.code, e.geturl() or url, e.headers, body)
#|    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
#|        return Resp(None, url, note="can't connect: %s" % getattr(e, "reason", e))
#|
#|
#|def fetch_retry(url, tries=3, **kw):
#|    r = None
#|    for i in range(tries):
#|        r = fetch(url, **kw)
#|        if r.status is None or r.status in (429, 500, 502, 503, 504):
#|            if i + 1 < tries:
#|                time.sleep((2, 5, 10)[i])
#|                continue
#|        return r
#|    return r
#|
#|
#|def auth_reason(r):
#|    if r.status == "login":
#|        return "sends you to a sign-in page (%s)" % urllib.parse.urlsplit(r.url).netloc
#|    if r.status in (401, 403):
#|        return "answers HTTP %d (needs a login)" % r.status
#|    return ""
#|
#|
#|def disposition_name(cd):
#|    if not cd:
#|        return ""
#|    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd)
#|    if m:
#|        return urllib.parse.unquote(m.group(1).strip().strip('"'))
#|    m = re.search(r'filename\s*=\s*"([^"]+)"', cd) or re.search(r"filename\s*=\s*([^;]+)", cd)
#|    return m.group(1).strip() if m else ""
#|
#|
#|def json_or_none(body):
#|    try:
#|        return json.loads(body.decode("utf-8-sig"))
#|    except (ValueError, UnicodeDecodeError):
#|        return None
#|
#|
#|# ====================================================================== what a link holds
#|class FileRec(object):
#|    def __init__(self, url, name, ftype, size=None, sha1="", auth="", found_by=""):
#|        self.url, self.name, self.ftype, self.size = url, name, ftype, size
#|        self.sha1 = sha1.upper() if sha1 and HEX40.match(sha1) else ""
#|        self.auth, self.found_by = auth, found_by   # auth: why it needs a login ("" = it doesn't)
#|        self.parts = []                             # RAR volumes after the first
#|        self.probe = size is None or found_by == "direct link"
#|        self.missing = ""
#|        self.source = None
#|
#|
#|class Source(object):
#|    def __init__(self, link, explicit=None):
#|        self.link, self.explicit = link, explicit   # explicit: a group key picked for this link (or None)
#|        self.files, self.notes, self.why = [], [], ""
#|        self.label, self.ident, self.found_by = "", "", ""
#|        self.text = link                            # what the section guess looks at
#|        self.auto = "games"
#|        self.left = 0                               # files left out (sidecars, other types)
#|        self.chosen = None                          # group picked at the prompt
#|
#|
#|class LinkParser(html.parser.HTMLParser):
#|    def __init__(self):
#|        html.parser.HTMLParser.__init__(self, convert_charrefs=True)
#|        self.links, self.base = [], None
#|
#|    def handle_starttag(self, tag, attrs):
#|        a = dict(attrs)
#|        if tag == "a" and a.get("href"):
#|            self.links.append(a["href"])
#|        elif tag == "base" and a.get("href") and self.base is None:
#|            self.base = a["href"]
#|
#|
#|def page_links(body, page_url):
#|    """-> file links in the page's own folder only (no parent, sub-folders, sort links, other sites or site menus)"""
#|    p = LinkParser()
#|    try:
#|        p.feed(body.decode("utf-8", "replace"))
#|    except Exception:
#|        pass
#|    base = urllib.parse.urljoin(page_url, p.base) if p.base else page_url
#|    bu = urllib.parse.urlsplit(base)
#|    folder = bu.path if bu.path.endswith("/") else bu.path.rsplit("/", 1)[0] + "/"
#|    out, seen = [], set()
#|    for href in p.links:
#|        href = href.strip()
#|        if not href or href.startswith(("?", "#", "mailto:", "javascript:")):
#|            continue
#|        u = urllib.parse.urlsplit(urllib.parse.urljoin(base, href))
#|        if u.scheme != bu.scheme or u.netloc.lower() != bu.netloc.lower() or u.query or not u.path.startswith(folder):
#|            continue
#|        rest = u.path[len(folder):]
#|        if not rest or "/" in rest.rstrip("/") or rest.endswith("/"):
#|            continue                                # the folder itself, deeper paths, sub-folders
#|        absu = url_encode(urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "", "")))
#|        k = url_key(absu)
#|        if k in seen:
#|            continue
#|        seen.add(k)
#|        out.append(absu)
#|    return out
#|
#|
#|def ia_parts(link):
#|    """/details/<id>[/x], /metadata/<id>[/x], /download/<id>[/x] -> (kind, id, rest) or None"""
#|    u = urllib.parse.urlsplit(link)
#|    m = re.match(r"^/(details|metadata|download)/([^/]+)/?(.*)$", u.path)
#|    if not m:
#|        return None
#|    return m.group(1), urllib.parse.unquote(m.group(2)), urllib.parse.unquote(m.group(3)).strip("/")
#|
#|
#|def is_ia_host(link):
#|    host = urllib.parse.urlsplit(link).netloc.lower().split(":")[0]
#|    return host == "archive.org" or host.endswith(".archive.org")
#|
#|
#|def ia_download_url(link, ident, name):
#|    u = urllib.parse.urlsplit(link)
#|    return url_encode("%s://%s/download/%s/%s" % (u.scheme, u.netloc, urllib.parse.quote(ident, safe=""),
#|                                                  urllib.parse.quote(name, safe="/")))
#|
#|
#|def add_file(src, url, name, size=None, sha1="", auth="", found_by=""):
#|    ft = file_type(name)
#|    if not ft:
#|        src.left += 1
#|        return None
#|    f = FileRec(url, name, ft, size, sha1, auth, found_by)
#|    f.source = src
#|    src.files.append(f)
#|    return f
#|
#|
#|def from_metadata(src, link, ident, only, prefix, data):
#|    """an item's JSON metadata -> files at /download/<id>/<name>. -> True if it was a usable answer"""
#|    if not isinstance(data, dict):
#|        return False
#|    if not data:
#|        src.why = "no item called %s there (the metadata answer is empty)" % ident
#|        return True
#|    if data.get("error"):
#|        src.why = "the metadata answer says: %s" % str(data["error"])[:160]
#|        return True
#|    if data.get("is_dark"):
#|        src.why = "the item %s isn't available (it's dark)" % ident
#|        return True
#|    md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
#|    ident = md.get("identifier") or ident
#|    src.ident = ident
#|    title = md.get("title")
#|    if isinstance(title, list):
#|        title = " ".join(str(t) for t in title)
#|    src.label = title if isinstance(title, str) and title.strip() else ident
#|    coll = md.get("collection")
#|    coll = " ".join(coll) if isinstance(coll, list) else (coll if isinstance(coll, str) else "")
#|    src.text = " ".join((src.link, ident, src.label, coll))
#|    if str(md.get("mediatype", "")).lower() == "collection":
#|        src.why = ("%s is a collection, not an item: open it and paste the links of the items you want (up to %d)" %
#|                   (ident, MAX_LINKS))
#|        return True
#|    files = data.get("files")
#|    if not isinstance(files, list):
#|        return False
#|    restricted = str(md.get("access-restricted-item", "")).lower() == "true" or \
#|        str(md.get("access-restricted", "")).lower() == "true"
#|    if restricted:
#|        src.notes.append("the item is marked restricted: every file gets \"requires_auth\": true (a lock badge)")
#|    src.found_by = "item metadata"
#|    for f in files:
#|        if not isinstance(f, dict) or not isinstance(f.get("name"), str):
#|            continue
#|        name = f["name"]
#|        if only and name != only:
#|            continue
#|        if prefix and not name.startswith(prefix + "/"):
#|            continue
#|        size = int(f["size"]) if str(f.get("size", "")).strip().isdigit() else None
#|        sha1 = f.get("sha1") if isinstance(f.get("sha1"), str) else ""
#|        auth = "the item is marked restricted" if restricted else \
#|            ("the file is marked private" if str(f.get("private", "")).lower() == "true" else "")
#|        add_file(src, ia_download_url(link, ident, name), name, size, sha1, auth, "item metadata")
#|    return True
#|
#|
#|def from_files_xml(src, link, ident, only, prefix, body):
#|    """<id>_files.xml (the item's file list as XML) -> True if it could be read"""
#|    text = body.decode("utf-8", "replace")
#|    if "<!DOCTYPE" in text or "<!ENTITY" in text:
#|        return False                                # never expand entities from a server
#|    try:
#|        root = ET.fromstring(text)
#|    except ET.ParseError:
#|        return False
#|    if root.tag != "files":
#|        return False
#|    src.ident = src.ident or ident
#|    src.label = src.label or ident
#|    src.found_by = "item file list (_files.xml)"
#|    for f in root.findall("file"):
#|        name = f.get("name")
#|        if not name or (only and name != only) or (prefix and not name.startswith(prefix + "/")):
#|            continue
#|        size_t = (f.findtext("size") or "").strip()
#|        priv = (f.findtext("private") or "").strip().lower() == "true"
#|        add_file(src, ia_download_url(link, ident, name), name, int(size_t) if size_t.isdigit() else None,
#|                 (f.findtext("sha1") or "").strip(), "the file is marked private" if priv else "",
#|                 "item file list (_files.xml)")
#|    return True
#|
#|
#|def from_listing(src, page_url, r):
#|    """an HTML folder page or an nginx JSON listing (already fetched) -> files"""
#|    ctype = r.header("Content-Type").lower()
#|    body = r.body or b""
#|    head = body[:64].lstrip()
#|    if "json" in ctype or head.startswith(b"["):
#|        data = json_or_none(body)
#|        if isinstance(data, list):
#|            folder = page_url if page_url.endswith("/") else page_url.rsplit("/", 1)[0] + "/"
#|            src.found_by = "folder listing (JSON)"
#|            for e in data:
#|                if not isinstance(e, dict) or not isinstance(e.get("name"), str) or e.get("type") == "directory":
#|                    continue
#|                size = e.get("size") if isinstance(e.get("size"), int) and not isinstance(e.get("size"), bool) else None
#|                add_file(src, url_encode(urllib.parse.urljoin(folder, urllib.parse.quote(e["name"]))), e["name"],
#|                         size, found_by="folder listing (JSON)")
#|            return True
#|    if "html" in ctype or head[:1] == b"<":
#|        src.found_by = "folder page"
#|        m = re.search(rb"<title[^>]*>(.*?)</title>", body[:65536], re.I | re.S)
#|        if m and not src.label:
#|            src.label = re.sub(r"\s+", " ", html.unescape(m.group(1).decode("utf-8", "replace"))).strip()
#|        for u in page_links(body, r.url or page_url):
#|            add_file(src, u, last_name(u), found_by="folder page")
#|        return True
#|    return False
#|
#|
#|def scan_ia_item(src, link, ident, only="", prefix=""):
#|    host = urllib.parse.urlsplit(link)
#|    meta = "%s://%s/metadata/%s" % (host.scheme, host.netloc, urllib.parse.quote(ident, safe=""))
#|    src.ident = ident
#|    r = fetch_retry(meta, timeout=max(TIMEOUT[0], 60))
#|    if r.status == 200 and from_metadata(src, link, ident, only, prefix, json_or_none(r.body)):
#|        return
#|    if auth_reason(r):
#|        src.why = "the item's file list %s - it can't be read without one" % auth_reason(r)
#|        return
#|    note = "item metadata: %s" % (r.note or ("HTTP %s" % r.status) if r.status != 200 else "not a usable answer")
#|    xml_url = "%s://%s/download/%s/%s_files.xml" % (host.scheme, host.netloc, urllib.parse.quote(ident, safe=""),
#|                                                     urllib.parse.quote(ident, safe=""))
#|    r2 = fetch_retry(xml_url, timeout=max(TIMEOUT[0], 60))
#|    if r2.status == 200 and from_files_xml(src, link, ident, only, prefix, r2.body):
#|        src.notes.append(note + " - read %s_files.xml instead" % ident)
#|        return
#|    page = "%s://%s/download/%s/%s" % (host.scheme, host.netloc, urllib.parse.quote(ident, safe=""),
#|                                        (urllib.parse.quote(prefix) + "/") if prefix else "")
#|    r3 = fetch_retry(page)
#|    if auth_reason(r3):
#|        src.why = "the item's folder page %s" % auth_reason(r3)
#|        return
#|    if r3.status == 200 and from_listing(src, page, r3):
#|        src.notes.append(note + " - read the item's folder page instead (sizes are asked one by one)")
#|        if only:
#|            src.files = [f for f in src.files if f.name == only.rsplit("/", 1)[-1]]
#|        return
#|    src.why = "couldn't read the item %s (%s; folder page: %s)" % (ident, note, r3.note or "HTTP %s" % r3.status)
#|
#|
#|def find_more_volumes(f):
#|    """x.part1.rar given alone: ask for x.part2.rar, x.part3.rar ... until one isn't there"""
#|    m = PART_RAR.match(last_name(f.url))
#|    if not m or int(m.group("n")) != 1:
#|        return
#|    width = len(m.group("n"))
#|    stem = f.url[:f.url.lower().rfind(".part")]
#|    for n in range(2, 200):
#|        u = "%s.part%0*d.rar" % (stem, width, n)
#|        r = fetch(u, "HEAD")
#|        if r.status not in (200, 206):
#|            break
#|        f.parts.append(u)
#|
#|
#|def scan_link(src):
#|    link = src.link
#|    ia = ia_parts(link)
#|    if ia and (ia[0] in ("details", "metadata") or is_ia_host(link)):
#|        kind, ident, rest = ia
#|        if kind == "download" and rest and file_type(rest):
#|            # one file of an item: its size / SHA-1 / private flag from the item's metadata
#|            src.found_by = "direct link"
#|            name = rest
#|            f = add_file(src, link, last_name(link), found_by="direct link")
#|            if f is None:
#|                src.why = "%s isn't a .zip/.7z/.rar" % last_name(link)
#|                return
#|            r = fetch_retry(link.split("/download/")[0] + "/metadata/" + urllib.parse.quote(ident, safe=""),
#|                            timeout=max(TIMEOUT[0], 60))
#|            data = json_or_none(r.body) if r.status == 200 else None
#|            if isinstance(data, dict):
#|                md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
#|                src.label = md.get("title") if isinstance(md.get("title"), str) else ident
#|                coll = md.get("collection")
#|                coll = " ".join(coll) if isinstance(coll, list) else (coll if isinstance(coll, str) else "")
#|                src.text = " ".join((link, ident, src.label, coll))
#|                restricted = str(md.get("access-restricted-item", "")).lower() == "true"
#|                for fi in data.get("files") or []:
#|                    if isinstance(fi, dict) and fi.get("name") == name:
#|                        if str(fi.get("size", "")).isdigit():
#|                            f.size = int(fi["size"])
#|                        if isinstance(fi.get("sha1"), str) and HEX40.match(fi["sha1"]):
#|                            f.sha1 = fi["sha1"].upper()
#|                        if restricted or str(fi.get("private", "")).lower() == "true":
#|                            f.auth = "the item is marked restricted" if restricted else "the file is marked private"
#|            if f.ftype == "rar":
#|                find_more_volumes(f)
#|            return
#|        prefix = rest if kind == "download" else ""
#|        only = rest if kind in ("details", "metadata") and rest else ""
#|        scan_ia_item(src, link, ident, only, prefix)
#|        return
#|    name = last_name(link)
#|    if file_type(name) in ("zip", "7z", "rar"):
#|        src.found_by = "direct link"
#|        f = add_file(src, link, name, found_by="direct link")
#|        if f.ftype == "rar":
#|            find_more_volumes(f)
#|        return
#|    # anything else: a folder page, a JSON listing, or a file behind a link without a file name
#|    r = fetch(link, "HEAD")
#|    if r.status in (405, 501) or r.status is None:
#|        r = None
#|    if r is not None:
#|        if auth_reason(r):
#|            src.why = "the link %s" % auth_reason(r)
#|            return
#|        if r.status not in (200, 206):
#|            src.why = "the link answers HTTP %s" % r.status
#|            return
#|        cd_name = disposition_name(r.header("Content-Disposition"))
#|        ctype = r.header("Content-Type").lower()
#|        if cd_name and file_type(cd_name) in ("zip", "7z", "rar"):
#|            src.found_by = "direct link"
#|            size = r.header("Content-Length")
#|            f = add_file(src, link, cd_name, int(size) if size.isdigit() else None, found_by="direct link")
#|            f.probe = False
#|            return
#|        if not ("html" in ctype or "json" in ctype or not ctype):
#|            src.why = "the link is a %s file, not a folder page or a .zip/.7z/.rar" % (ctype.split(";")[0] or "?")
#|            return
#|    r = fetch(link, limit=16 << 20)
#|    if auth_reason(r):
#|        src.why = "the link %s" % auth_reason(r)
#|        return
#|    if r.status != 200:
#|        src.why = "the link answers %s" % (r.note or "HTTP %s" % r.status)
#|        return
#|    if not from_listing(src, link, r):
#|        src.why = "not a folder page, a JSON listing or a direct .zip/.7z/.rar link"
#|        return
#|    if not src.files and src.left == 0:
#|        src.why = "the page has no links to files in its own folder"
#|
#|
#|def group_volumes(src):
#|    """x.part1.rar + x.part2.rar ... (or x.rar + x.r00 ...) -> one file with parts"""
#|    sets, old = {}, {}
#|    for f in src.files:
#|        m = PART_RAR.match(f.name)
#|        if m:
#|            sets.setdefault(m.group("base").lower(), []).append((int(m.group("n")), f))
#|        m2 = OLD_VOL.match(f.name)
#|        if m2 and f.ftype == "rvol":
#|            old.setdefault(m2.group("base").lower(), []).append((int(m2.group("n")), f))
#|    drop = set()
#|    for base, vols in sets.items():
#|        vols.sort(key=lambda x: x[0])
#|        nums = [n for n, _ in vols]
#|        if nums != list(range(1, len(nums) + 1)):
#|            src.notes.append("%s: RAR volumes %s - one is missing, the set was left out" %
#|                             (vols[0][1].name, ",".join(str(n) for n in nums)))
#|            drop.update(id(f) for _, f in vols)
#|            continue
#|        if len(vols) > 1:                       # a lone x.part1.rar keeps the volumes find_more_volumes found
#|            vols[0][1].parts = [f.url for _, f in vols[1:]]
#|            drop.update(id(f) for _, f in vols[1:])
#|    by_name = {f.name.lower(): f for f in src.files}
#|    for base, vols in old.items():
#|        vols.sort(key=lambda x: x[0])
#|        head = by_name.get(base + ".rar")
#|        nums = [n for n, _ in vols]
#|        if head is None or nums != list(range(0, len(nums))):
#|            drop.update(id(f) for _, f in vols)
#|            if head is not None:
#|                drop.add(id(head))
#|            src.notes.append("%s.rar: old-style RAR volumes incomplete - left out" % base)
#|            continue
#|        head.parts = [f.url for _, f in vols]
#|        drop.update(id(f) for _, f in vols)
#|    for f in src.files:
#|        if f.ftype == "rvol" and id(f) not in drop:
#|            drop.add(id(f))
#|    if drop:
#|        src.files = [f for f in src.files if id(f) not in drop]
#|
#|
#|# ====================================================================== sizes and logins (HEAD)
#|def probe_one(f):
#|    r = fetch(f.url, "HEAD")
#|    if r.status in (405, 501) or (r.status == 200 and not r.header("Content-Length")):
#|        r = fetch(f.url, headers={"Range": "bytes=0-0"}, limit=1)
#|    a = auth_reason(r)
#|    if a:
#|        f.auth = a
#|        return
#|    if r.status in (404, 410):
#|        f.missing = "HTTP %d" % r.status
#|        return
#|    if r.status not in (200, 206):
#|        return                                       # can't tell: kept without a size
#|    if "text/html" in r.header("Content-Type").lower():
#|        f.auth = "answers a web page instead of the file (a sign-in page?)"
#|        return
#|    size = None
#|    cr = r.header("Content-Range")
#|    m = re.search(r"/(\d+)\s*$", cr)
#|    if r.status == 206 and m:
#|        size = int(m.group(1))
#|    elif r.status == 200 and r.header("Content-Length").isdigit():
#|        size = int(r.header("Content-Length"))
#|    if size is not None and f.size is None:
#|        f.size = size
#|
#|
#|def probe_all(files, workers):
#|    todo = [f for f in files if f.probe]
#|    if not todo:
#|        return
#|    say("Checking %s (size and login) with %d at a time ..." % (plural(len(todo), "file"), workers))
#|    done, last = 0, time.time()
#|    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
#|        for _ in ex.map(probe_one, todo):
#|            done += 1
#|            if time.time() - last > 5 or done == len(todo):
#|                say("  %s of %s checked" % (format(done, ","), format(len(todo), ",")))
#|                last = time.time()
#|
#|
#|# ====================================================================== names -> title, title ID, version
#|def tid_ok(tid, strict):
#|    t = tid.upper()
#|    if t in ("00000000", "FFFFFFFF"):
#|        return False
#|    if strict:
#|        return True
#|    if not re.search(r"\d", t):
#|        return False
#|    if t.isdigit() and re.match(r"^(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$", t):
#|        return False                                 # 20061122: a date, not a title ID
#|    return True
#|
#|
#|def stem_of(name):
#|    base = urllib.parse.unquote(name).rstrip("/").rsplit("/", 1)[-1]
#|    base = re.sub(r"\.part0*1\.rar$", "", base, flags=re.I)
#|    return re.sub(r"\.(zip|7z|rar)$", "", base, flags=re.I)
#|
#|
#|def tidy_title(s):
#|    s = s.replace("_", " ")
#|    s = re.sub(r"[(\[]\s*[)\]]", "", s)
#|    s = re.sub(r"\s+", " ", s)
#|    return s.strip(" -._,;:|\u2013\u2014")
#|
#|
#|def parse_name(name):
#|    """-> (title, title_id, version, sha1) from a file name"""
#|    stem = stem_of(name)
#|    m = NAME_FULL.match(stem)
#|    if m and tid_ok(m.group("tid"), True):
#|        title = tidy_title(m.group("title") + " " + (m.group("tags") or ""))   # "..._v1.0 (Alt)": tags join the title
#|        return (title or tidy_title(stem), m.group("tid").upper(), "v" + m.group("ver"),
#|                (m.group("sha1") or "").upper())
#|    m = NAME_TID.match(stem)
#|    if m and tid_ok(m.group("tid"), False):
#|        title = tidy_title(m.group("title"))
#|        return title or tidy_title(stem), m.group("tid").upper(), "", (m.group("sha1") or "").upper()
#|    m = NAME_SHA1.match(stem)
#|    if m:
#|        return tidy_title(m.group("title")) or tidy_title(stem), "", "", m.group("sha1").upper()
#|    return tidy_title(stem) or "Untitled", "", "", ""
#|
#|
#|def version_key(version):
#|    """v0.0.0.19 -> (0, 0, 0, 19); trailing zeros dropped so v1.0 == v1.0.0; no version -> ()"""
#|    if not version:
#|        return ()
#|    parts = [int(p) for p in version.lstrip("vV").split(".") if p.isdigit()]
#|    while parts and parts[-1] == 0:
#|        parts.pop()
#|    return tuple(parts)
#|
#|
#|def variant_key(title):
#|    """disc number + region / build tags in brackets: (USA), [PAL], (Europe, Japan), (Disc 2) ..."""
#|    disc = DISC_RE.search(title)
#|    tags = []
#|    for m in TAG_RE.finditer(title):
#|        words = [w.strip().lower() for w in re.split(r"[,+/&]", m.group(1)) if w.strip()]
#|        if words and all(w in REGION_WORDS for w in words):
#|            tags.append(",".join(sorted(words)))
#|    return (disc.group(1) if disc else "", tuple(sorted(tags)))
#|
#|
#|def slug(text):
#|    t = re.sub(r"[\u2122\u2120\u00a9\u00ae]", "", text)           # \u2122 \u2120 \u00a9 \u00ae: not "tm" in an id
#|    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii").lower()
#|    t = re.sub(r"[^a-z0-9._-]+", "-", t)
#|    return re.sub(r"-{2,}", "-", t).strip("-._")
#|
#|
#|def windows_safe(cid):
#|    cid = cid.strip(" .-_")
#|    if cid.split(".")[0] in WINDOWS_RESERVED:
#|        cid = cid + "-item"
#|    return cid
#|
#|
#|def make_clean_id(title, tid, version, suffix=""):
#|    """'0 day Attack on Earth', 584109B7, v0.0.1.2 -> 0-day-attack-on-earth-584109b7-v0.0.1.2 (at most 61, so the
#|    combined catalog's "my-" id fits in 64). The title part is shortened first, never the title ID or version."""
#|    tail = "-".join(x for x in (tid.lower(), slug(version), suffix) if x)
#|    head = slug(title)
#|    if tail:
#|        room = CLEAN_ID_MAX - len(tail) - 1
#|        head = head[:max(room, 0)].rstrip("-._")
#|        cid = (head + "-" + tail) if head else tail
#|    else:
#|        cid = head[:CLEAN_ID_MAX].rstrip("-._") or "item"
#|    return windows_safe(cid[:CLEAN_ID_MAX].rstrip("-._"))
#|
#|
#|# ====================================================================== sections
#|def norm_text(s):
#|    s = urllib.parse.unquote(s or "").lower()
#|    return re.sub(r"[\s_\-./+:=?&#%]+", " ", s)
#|
#|
#|def detect_group(text, default="games"):
#|    t = norm_text(text)
#|    for key, rx in GROUP_RULES:
#|        if rx.search(t):
#|            return key
#|    return default
#|
#|
#|def folder_of(name):
#|    return name.rsplit("/", 1)[0] if "/" in name else ""
#|
#|
#|def pick_group_prompt(src, auto, counts):
#|    labels = "  ".join("%d %s" % (i + 1, g[1]) for i, g in enumerate(GROUPS))
#|    while True:
#|        try:
#|            a = input("      Enter = keep, or pick %s: " % labels).strip().lower()
#|        except EOFError:
#|            return None
#|        if not a:
#|            return None
#|        k = GROUP_ALIAS.get(a)
#|        if k:
#|            return k
#|        say("      Type a number from 1 to %d (or just press Enter)." % len(GROUPS))
#|
#|
#|# ====================================================================== existing entries
#|class Existing(object):
#|    def __init__(self):
#|        self.ids = {}       # casefolded id / file stem -> path
#|        self.urls = {}      # url_key -> (path, id)
#|        self.sha1 = {}      # SHA-1 -> path
#|        self.count = 0
#|        self.broken = []
#|
#|
#|def index_entries(out_dir):
#|    ex = Existing()
#|    if not out_dir.is_dir():
#|        return ex
#|    for path in sorted(out_dir.rglob("*.json")):
#|        ex.ids.setdefault(path.stem.casefold(), path)
#|        try:
#|            with open(str(path), "r", encoding="utf-8-sig") as f:
#|                data = json.load(f)
#|        except (OSError, ValueError):
#|            ex.broken.append(path)
#|            continue
#|        if not isinstance(data, dict):
#|            continue
#|        ex.count += 1
#|        iid = data.get("id") if isinstance(data.get("id"), str) else path.stem
#|        ex.ids.setdefault(iid.strip().casefold(), path)
#|        if isinstance(data.get("archive_url"), str) and data["archive_url"]:
#|            ex.urls.setdefault(url_key(data["archive_url"]), (path, iid))
#|        s = data.get("sha1")
#|        if isinstance(s, str) and HEX40.match(s) and not re.match(r"^0+$", s):
#|            ex.sha1.setdefault(s.upper(), path)
#|    return ex
#|
#|
#|def entry_bytes(e):
#|    return (json.dumps(e, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
#|
#|
#|def ordered(e, extra=None):
#|    out = {k: e[k] for k in ORDER if k in e}
#|    for k, v in (extra or {}).items():
#|        if k not in out:
#|            out[k] = v
#|    return out
#|
#|
#|# ====================================================================== build_catalog.py's own check
#|def load_build_catalog(path, roots):
#|    cands = [Path(path)] if path else [Path(r) / "build_catalog.py" for r in roots]
#|    for c in cands:
#|        if c.is_file():
#|            try:
#|                sys.dont_write_bytecode = True
#|                spec = importlib.util.spec_from_file_location("artemis_build_catalog", str(c))
#|                mod = importlib.util.module_from_spec(spec)
#|                spec.loader.exec_module(mod)
#|                if hasattr(mod, "live_check"):
#|                    return mod, c
#|            except Exception as x:                  # an old or broken copy: checking is a bonus, not a must
#|                say("  (couldn't load %s to check the entries: %s)" % (c, x))
#|    return None, None
#|
#|
#|# ====================================================================== links in
#|def parse_link_line(line):
#|    """'https://... | arcade' -> (link, group key or None, problem)"""
#|    s = line.strip()
#|    if not s or s.startswith("#"):
#|        return None, None, ""
#|    grp = None
#|    if "|" in s:
#|        s, _, g = s.partition("|")
#|        g = g.strip().lower()
#|        if g:
#|            grp = GROUP_ALIAS.get(g)
#|            if not grp:
#|                return s.strip(), None, "\"%s\" isn't a section (games / arcade / indie / demos / og)" % g
#|    return s.strip(), grp, ""
#|
#|
#|def read_links(a, interactive):
#|    """-> [(link, group or None)] or None (with a message) on a problem"""
#|    raw = []
#|    for u in a.urls or []:
#|        raw.append(u)
#|    for u in a.url or []:
#|        raw.append(u)
#|    if a.links:
#|        try:
#|            with open(a.links, "r", encoding="utf-8-sig") as f:
#|                raw.extend(f.read().splitlines())
#|        except OSError as x:
#|            say("Can't read %s: %s" % (a.links, x))
#|            return None
#|    if not raw and not interactive:
#|        raw = sys.stdin.read().splitlines()
#|    out, seen = [], set()
#|    if raw:
#|        for line in raw:
#|            link, grp, prob = parse_link_line(line)
#|            if link is None:
#|                continue
#|            if prob:
#|                say("  %s: %s" % (short(link), prob))
#|                return None
#|            k = url_key(link)
#|            if k in seen:
#|                continue
#|            seen.add(k)
#|            out.append((link, grp))
#|        if len(out) > MAX_LINKS:
#|            say("%d links given - at most %d in one run. Split them over two runs." % (len(out), MAX_LINKS))
#|            return None
#|        return out
#|    say("Paste 1 to %d links, one per line: item links (/details/... or /metadata/...), folder pages," % MAX_LINKS)
#|    say("or direct .zip/.7z/.rar links. Add \"| arcade\" (games/arcade/indie/demos/og) to pick a section.")
#|    say("An empty line starts.")
#|    while len(out) < MAX_LINKS:
#|        try:
#|            line = input("  link %d: " % (len(out) + 1))
#|        except EOFError:
#|            break
#|        if not line.strip():
#|            break
#|        link, grp, prob = parse_link_line(line)
#|        if link is None:
#|            continue
#|        if prob:
#|            say("    %s - type the link again" % prob)
#|            continue
#|        k = url_key(link)
#|        if k in seen:
#|            say("    (already in the list)")
#|            continue
#|        seen.add(k)
#|        out.append((link, grp))
#|    if len(out) == MAX_LINKS:
#|        say("  %d links - starting." % MAX_LINKS)
#|    return out
#|
#|
#|# ====================================================================== main
#|def parse_args(argv):
#|    ap = argparse.ArgumentParser(
#|        prog="import_and_split.py",
#|        description="Artemis 360 (created by %s): read 1-%d storage links, write one combined catalog "
#|                    "(artemis.catalog/1) and one entries\\<id>.json per item." % (CREATOR, MAX_LINKS),
#|        formatter_class=argparse.RawDescriptionHelpFormatter,
#|        epilog="With no links on the command line it asks for them (that's what double-clicking the .bat does).")
#|    ap.add_argument("urls", nargs="*", help="links (or use --url / --links)")
#|    ap.add_argument("--url", action="append", metavar="URL", help="a link (repeat for more, up to %d)" % MAX_LINKS)
#|    ap.add_argument("--links", metavar="FILE", help="a text file with one link per line ('#' comments, \"| arcade\")")
#|    ap.add_argument("--group", metavar="NAME", help="section for every link: games, arcade, indie, demos or og")
#|    ap.add_argument("--section", help="section for every item (xbox360, og_xbox, ports, homebrew)")
#|    ap.add_argument("--kind", help="kind for every item (game, demo, homebrew, port, patch ...)")
#|    ap.add_argument("--category", help="category for every item (Games, Arcade, Indie, Demos ...)")
#|    ap.add_argument("--output-dir", metavar="DIR", help="where the entry files go (default: entries)")
#|    ap.add_argument("--catalog-out", metavar="FILE", help="the combined catalog (default: %s)" % DEFAULT_CATALOG)
#|    ap.add_argument("--latest-only", action="store_true",
#|                    help="keep only the highest version per title ID (per disc and region tag)")
#|    ap.add_argument("--dedupe-sha1", action="store_true",
#|                    help="leave out files whose SHA-1 is already in this run or in entries")
#|    ap.add_argument("--force", action="store_true",
#|                    help="refresh entry files that hold the same links (id, added_date, likes, downloads and "
#|                         "hand-added fields kept)")
#|    ap.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
#|    ap.add_argument("--yes", "-y", action="store_true", help="no questions (sections guessed, no confirmation)")
#|    ap.add_argument("--no-probe", action="store_true",
#|                    help="don't ask servers for the sizes of files a listing gave no size for")
#|    ap.add_argument("--workers", type=int, default=8, help="size checks at a time (default 8)")
#|    ap.add_argument("--timeout", type=float, default=30.0, help="seconds per request (default 30)")
#|    ap.add_argument("--build-catalog", metavar="FILE", help="build_catalog.py to check entries with "
#|                                                            "(default: the one in the catalog folder)")
#|    ap.add_argument("--no-check", action="store_true", help="don't check entries with build_catalog.py's live_check")
#|    ap.add_argument("--quiet", action="store_true", help="only the summary")
#|    ap.add_argument("--version", action="version",
#|                    version="%s %s - Artemis 360 catalog tools - created by %s" % (TOOL_NAME, TOOL_VERSION, CREATOR))
#|    return ap.parse_args(argv)
#|
#|
#|def main(argv=None):
#|    for stream in (sys.stdout, sys.stderr):
#|        try:
#|            stream.reconfigure(errors="replace")
#|        except Exception:
#|            pass
#|    a = parse_args(sys.argv[1:] if argv is None else argv)
#|    TIMEOUT[0] = max(5.0, a.timeout)
#|    workers = max(1, min(32, a.workers))
#|    root = find_repo_root()
#|    out_dir = Path(a.output_dir) if a.output_dir else root / DEFAULT_OUTPUT
#|    cat_path = Path(a.catalog_out) if a.catalog_out else root / DEFAULT_CATALOG
#|
#|    say("%s %s - Artemis 360 catalog tools - created by %s" % (TOOL_NAME, TOOL_VERSION, CREATOR))
#|    say("Catalog folder: %s" % root)
#|
#|    # ---- options
#|    group_all = None
#|    if a.group:
#|        group_all = GROUP_ALIAS.get(a.group.strip().lower())
#|        if not group_all:
#|            say("--group %s: use games, arcade, indie, demos or og." % a.group)
#|            return 2
#|    sec_o = kind_o = cat_o = None
#|    if a.section:
#|        sec_o = SECTION_ALIAS.get(re.sub(r"[\s-]+", "_", a.section.strip().lower()))
#|        if sec_o not in SECTIONS:
#|            say("--section %s: use %s." % (a.section, " / ".join(SECTIONS)))
#|            return 2
#|    if a.kind:
#|        kind_o = a.kind.strip().lower()
#|        if kind_o not in KINDS:
#|            say("--kind %s: use %s." % (a.kind, " / ".join(KINDS)))
#|            return 2
#|    if a.category is not None:
#|        cat_o = a.category.strip()
#|        if not cat_o or len(cat_o.encode("utf-8")) > CATEGORY_MAX:
#|            say("--category: 1 to %d characters." % CATEGORY_MAX)
#|            return 2
#|    interactive = not (a.urls or a.url or a.links) and sys.stdin.isatty()
#|    ask = interactive and not a.yes
#|    QUIET[0] = a.quiet
#|
#|    # ---- build_catalog.py (the same check build.bat makes)
#|    bc = bc_path = None
#|    if not a.no_check:
#|        bc, bc_path = load_build_catalog(a.build_catalog, (root, Path(__file__).resolve().parent))
#|        if bc:
#|            say("Entries are checked with %s %s." % (show_path(bc_path, root), getattr(bc, "VERSION", "")))
#|        else:
#|            say("(build_catalog.py not found - entries aren't checked; build.bat will check them)")
#|    bc_kinds = tuple(getattr(bc, "KINDS", ())) if bc else ()
#|    say("")
#|
#|    # ---- links
#|    links = read_links(a, interactive)
#|    if links is None:
#|        return 2
#|    if not links:
#|        say("No links - nothing to do.")
#|        return 2
#|
#|    # ---- read every link
#|    sources, refused = [], 0
#|    for i, (raw, grp) in enumerate(links, 1):
#|        link, notes, refusal = clean_link(raw)
#|        if refusal:
#|            say("[%d/%d] refused: %s" % (i, len(links), refusal))    # never echoed: it may hold a password
#|            refused += 1
#|            continue
#|        src = Source(link, grp or group_all)
#|        src.notes.extend(notes)
#|        say("[%d/%d] %s" % (i, len(links), short(link)))
#|        scan_link(src)
#|        group_volumes(src)
#|        sources.append(src)
#|        if src.why:
#|            say("      left out: %s" % src.why)
#|            continue
#|        src.auto = detect_group(src.text)
#|        folders = {}
#|        for f in src.files:
#|            g = detect_group(folder_of(f.name), default="")
#|            if g:
#|                folders[g] = folders.get(g, 0) + 1
#|        nauth = sum(1 for f in src.files if f.auth)
#|        say("      %s%s: %s%s%s" % (src.found_by or "read", (' "%s"' % src.label) if src.label and
#|                                    src.label != src.ident else "", plural(len(src.files), "archive"),
#|                                    " (%s left out)" % plural(src.left, "other file") if src.left else "",
#|                                    ", %d need a login" % nauth if nauth else ""))
#|        for n in src.notes:
#|            say("      note: %s" % n)
#|        if not src.files:
#|            continue
#|        if src.explicit or sec_o or kind_o or cat_o:
#|            g = GROUP[src.explicit] if src.explicit else None
#|            say("      section: %s" % (g[1] if g else "from your options"))
#|            continue
#|        g = GROUP[src.auto]
#|        extra = ""
#|        if folders:
#|            extra = " (folders: %s)" % ", ".join("%s %d" % (GROUP[k][1], n) for k, n in folders.items())
#|        say("      looks like: %s -> %s / %s / %s%s" % (g[1], g[2], g[3], g[4], extra))
#|        if ask:
#|            src.chosen = pick_group_prompt(src, src.auto, folders)
#|            if src.chosen:
#|                say("      -> %s" % GROUP[src.chosen][1])
#|    say("")
#|
#|    files = [f for s in sources if not s.why for f in s.files]
#|    if not files:
#|        say("Nothing to import: no .zip/.7z/.rar files found in %s." % plural(len(links), "link"))
#|        return 2
#|
#|    # ---- sizes / logins for files a listing gave no size for
#|    if a.no_probe:
#|        for f in files:
#|            if f.found_by != "direct link":
#|                f.probe = False
#|    probe_all(files, workers)
#|    missing = [f for f in files if f.missing]
#|    if missing:
#|        say("  %s not there any more (left out): %s" % (plural(len(missing), "file"),
#|                                                       ", ".join(f.name for f in missing[:5]) +
#|                                                       (" ..." if len(missing) > 5 else "")))
#|        files = [f for f in files if not f.missing]
#|
#|    # ---- items
#|    today = today_str()
#|    items, adapted = [], 0
#|    for f in files:
#|        src = f.source
#|        title, tid, ver, sha1_name = parse_name(f.name)
#|        title = utf8_cut(title, TITLE_MAX)
#|        if src.explicit or src.chosen:
#|            gk = src.explicit or src.chosen
#|        else:
#|            gk = detect_group(folder_of(f.name), default="") or src.auto
#|        _, _, section, kind, category = GROUP[gk]
#|        section, category = sec_o or section, cat_o or category
#|        if kind_o:
#|            kind = kind_o
#|        elif kind == "demo" and bc and "demo" not in bc_kinds:
#|            kind = "game"                            # build.bat would stop on kind "demo"
#|            adapted += 1
#|        if tid and ver:
#|            desc = "%s (Title ID: %s, %s)." % (title, tid, ver)
#|        elif tid:
#|            desc = "%s (Title ID: %s)." % (title, tid)
#|        else:
#|            desc = "%s." % title
#|        e = {"title": title, "section": section, "kind": kind, "category": category, "weekly_downloads": 0,
#|             "likes": 0, "added_date": today}
#|        if ver:
#|            e["version"] = ver
#|        e["description"] = desc
#|        if tid:
#|            e["title_id"] = tid
#|        e["package_type"] = "rar" if f.parts else f.ftype
#|        e["archive_url"] = f.url
#|        if f.parts:
#|            e["archive_parts"] = [f.url] + f.parts
#|        if f.size is not None:
#|            e["size_bytes"] = f.size
#|        sha1 = f.sha1 or sha1_name
#|        if sha1:
#|            e["sha1"] = sha1
#|        e["sha256"] = ZERO_SHA256
#|        e["requires_auth"] = bool(f.auth)
#|        items.append({"e": e, "f": f, "base": make_clean_id(title, tid, ver), "key": url_key(f.url),
#|                      "tid": tid, "ver": ver, "title": title})
#|    found = len(items)
#|
#|    # ---- filters
#|    seen, dup_links = set(), 0
#|    kept = []
#|    for it in items:
#|        if it["key"] in seen:
#|            dup_links += 1
#|            continue
#|        seen.add(it["key"])
#|        kept.append(it)
#|    items = kept
#|    dropped_sha1 = 0
#|    if a.dedupe_sha1:
#|        seen_sha, kept = set(), []
#|        for it in items:
#|            s = it["e"].get("sha1")
#|            if s and s in seen_sha:
#|                dropped_sha1 += 1
#|                continue
#|            if s:
#|                seen_sha.add(s)
#|            kept.append(it)
#|        items = kept
#|    dropped_old = variants = 0
#|    if a.latest_only:
#|        groups = {}
#|        for n, it in enumerate(items):
#|            if not it["tid"]:
#|                continue
#|            k = (it["e"]["section"], it["e"]["kind"], it["tid"], variant_key(it["title"]))
#|            groups.setdefault(k, []).append(n)
#|        drop = set()
#|        for k, idx in groups.items():
#|            best = max(version_key(items[n]["ver"]) for n in idx)
#|            top, same = [], set()
#|            for n in idx:
#|                if version_key(items[n]["ver"]) != best:
#|                    drop.add(n)
#|                    continue
#|                e = items[n]["e"]
#|                ident = ("sha1", e["sha1"]) if e.get("sha1") else \
#|                    (("size", e["size_bytes"], items[n]["title"].casefold()) if "size_bytes" in e else ("any",))
#|                if ident in same:
#|                    drop.add(n)
#|                    continue
#|                same.add(ident)
#|                top.append(n)
#|            if len(top) > 1:
#|                variants += len(top) - 1
#|        dropped_old = len(drop)
#|        items = [it for n, it in enumerate(items) if n not in drop]
#|
#|    # ---- ids (made unique against entries\ and this run)
#|    ex = index_entries(out_dir)
#|    taken = set(ex.ids)
#|    run_ids = {}
#|    renamed = 0
#|    for it in items:
#|        k = it["key"]
#|        if k in ex.urls:
#|            it["existing"], it["id"] = ex.urls[k]
#|            continue
#|        it["existing"] = None
#|        cid = it["base"]
#|        if cid.casefold() in taken and run_ids.get(cid.casefold()) != k:
#|            h = hashlib.sha1(k.encode("utf-8")).hexdigest()
#|            n = 6
#|            cid = make_clean_id(it["title"], it["tid"], it["ver"], h[:n])
#|            while cid.casefold() in taken and n < 40:
#|                n += 2
#|                cid = make_clean_id(it["title"], it["tid"], it["ver"], h[:n])
#|            renamed += 1
#|        taken.add(cid.casefold())
#|        run_ids[cid.casefold()] = k
#|        it["id"] = cid
#|
#|    # ---- the check build.bat makes, plus the last safety scan
#|    bad, warn_kinds = [], {}
#|    final = []
#|    for it in items:
#|        e = ordered(dict(it["e"], id=it["id"]))
#|        it["e"] = e
#|        why = url_secret(e["archive_url"]) or next((url_secret(p) for p in e.get("archive_parts", []) if url_secret(p)), "")
#|        if why:
#|            bad.append((it["id"], why))
#|            continue
#|        if bc:
#|            try:
#|                _, errs, warns = bc.live_check(dict(e), e["id"] + ".json")
#|            except Exception as x:
#|                errs, warns = ["live_check failed: %s" % x], []
#|            if errs:
#|                bad.append((it["id"], "; ".join(errs)))
#|                continue
#|            for w in warns:
#|                if "easy to mix up" in w:
#|                    continue
#|                wk = w.split(":")[0]
#|                warn_kinds[wk] = warn_kinds.get(wk, 0) + 1
#|        final.append(it)
#|    items = final
#|
#|    # ---- the combined catalog (merged with earlier runs by link)
#|    cat_items = []
#|    for it in items:
#|        cid = USER_PREFIX + it["id"]
#|        if len(cid) > ID_MAX:
#|            h = hashlib.sha1(it["key"].encode("utf-8")).hexdigest()[:6]
#|            cid = USER_PREFIX + it["id"][:ID_MAX - len(USER_PREFIX) - 7].rstrip("-._") + "-" + h
#|        c = dict(it["e"], id=cid)
#|        c = ordered(c)
#|        c["_source"] = it["f"].source.link
#|        cat_items.append(c)
#|    old_items, old_problem = [], ""
#|    if cat_path.is_file():
#|        try:
#|            with open(str(cat_path), "r", encoding="utf-8-sig") as fh:
#|                old = json.load(fh)
#|            if isinstance(old, dict) and isinstance(old.get("items"), list):
#|                old_items = [x for x in old["items"] if isinstance(x, dict)]
#|            else:
#|                old_problem = "it has no \"items\" list"
#|        except (OSError, ValueError) as x:
#|            old_problem = str(x)
#|    new_by_key = {url_key(c["archive_url"]): c for c in cat_items}
#|    new_ids = {c["id"] for c in cat_items}
#|    merged, placed, n_updated, n_kept_old, n_dropped_old = [], set(), 0, 0, 0
#|    for o in old_items:
#|        k = url_key(o.get("archive_url", ""))
#|        if k in new_by_key:
#|            if k not in placed:
#|                merged.append(new_by_key[k])
#|                placed.add(k)
#|                n_updated += 1
#|            continue
#|        if o.get("id") in new_ids:
#|            n_dropped_old += 1
#|            continue
#|        merged.append(o)
#|        n_kept_old += 1
#|    n_new_cat = 0
#|    for c in cat_items:
#|        k = url_key(c["archive_url"])
#|        if k not in placed:
#|            merged.append(c)
#|            placed.add(k)
#|            n_new_cat += 1
#|
#|    # ---- entries\ plan
#|    plan = []      # (action, path, bytes, item)  action: create / overwrite / unchanged / skip-exists / skip-sha1
#|    for it in items:
#|        e = it["e"]
#|        if it["existing"] is not None:
#|            path = it["existing"]
#|            if not a.force:
#|                plan.append(("skip-exists", path, None, it))
#|                continue
#|            try:
#|                with open(str(path), "r", encoding="utf-8-sig") as fh:
#|                    old = json.load(fh)
#|                old_raw = path.read_bytes()
#|            except (OSError, ValueError):
#|                old, old_raw = {}, b""
#|            if not isinstance(old, dict):
#|                old = {}
#|            new = dict(e)
#|            for k2 in KEEP_ON_FORCE:
#|                if k2 in old:
#|                    new[k2] = old[k2]
#|            extra = {k2: v for k2, v in old.items() if k2 not in TOOL_FIELDS}
#|            data = entry_bytes(ordered(new, extra))
#|            plan.append(("unchanged" if data == old_raw else "overwrite", path, data, it))
#|            continue
#|        if a.dedupe_sha1 and e.get("sha1") and e["sha1"] in ex.sha1:
#|            plan.append(("skip-sha1", ex.sha1[e["sha1"]], None, it))
#|            continue
#|        plan.append(("create", out_dir / (it["id"] + ".json"), entry_bytes(e), it))
#|
#|    counts = {}
#|    for p in plan:
#|        counts[p[0]] = counts.get(p[0], 0) + 1
#|    n_create, n_over = counts.get("create", 0), counts.get("overwrite", 0)
#|
#|    # ---- show and confirm
#|    if bad:
#|        say("%s left out - build_catalog.py would stop on %s:" % (plural(len(bad), "item"),
#|                                                                  "it" if len(bad) == 1 else "them"))
#|        for iid, why in bad[:10]:
#|            say("  %s: %s" % (iid, why))
#|        if len(bad) > 10:
#|            say("  ... and %d more" % (len(bad) - 10))
#|        if any("kind" in w for _, w in bad) and kind_o == "demo":
#|            say("  (build_catalog.py %s has no \"demo\" kind: leave out --kind demo and demos are written as kind "
#|                "game, category Demos)" % getattr(bc, "VERSION", ""))
#|    if not items:
#|        say("Nothing left to write.")
#|        return 2
#|    if ask and not a.dry_run and (n_create or n_over or n_new_cat or n_updated):
#|        say("Ready: %s in %s, %s%s in %s." % (
#|            plural(len(merged), "item"), show_path(cat_path, root), plural(n_create, "new file"),
#|            " + %d refreshed" % n_over if n_over else "", show_path(out_dir, root)))
#|        try:
#|            ans = input("Write them? [Y/n] ").strip().lower()
#|        except EOFError:
#|            ans = "n"
#|        if ans not in ("", "y", "yes"):
#|            say("Nothing was written.")
#|            return 0
#|
#|    # ---- write
#|    failed = 0
#|    if not a.dry_run:
#|        if old_problem:
#|            say("note: %s couldn't be read (%s) - it's replaced (the old file is kept as .bak)" %
#|                (show_path(cat_path, root), old_problem))
#|        head = {"schema": CATALOG_SCHEMA, "catalog_id": CATALOG_ID, "name": CATALOG_NAME,
#|                "about": "Made by %s.py %s (created by %s): your imported links, ids \"my-...\". "
#|                         "Each item is also in entries\\<id>.json (without \"my-\")." % (TOOL_NAME, TOOL_VERSION, CREATOR),
#|                "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
#|        hj = json.dumps(head, ensure_ascii=False, separators=(",", ":"))
#|        body = hj[:-1] + ',"items":[\n' + ",\n".join(json.dumps(c, ensure_ascii=False, separators=(",", ":"))
#|                                                     for c in merged) + "\n]}\n"
#|        try:
#|            write_atomic(cat_path, body.encode("utf-8"), backup=True)
#|        except OSError as x:
#|            say("Couldn't write %s: %s" % (cat_path, x))
#|            failed += 1
#|        for action, path, data, it in plan:
#|            if action not in ("create", "overwrite"):
#|                continue
#|            try:
#|                write_atomic(path, data)
#|            except OSError as x:
#|                say("Couldn't write %s: %s" % (path, x))
#|                failed += 1
#|                counts[action] -= 1
#|
#|    # ---- summary
#|    w = "would be " if a.dry_run else ""
#|    say("")
#|    say("Summary%s" % (" (dry run - nothing was written)" if a.dry_run else ""))
#|    ok_src = [s for s in sources if not s.why]
#|    say("  Links scanned:      %d of %d%s" % (len(ok_src), len(links),
#|                                              " (%d left out, %d refused)" % (len(sources) - len(ok_src), refused)
#|                                              if len(ok_src) < len(links) else ""))
#|    nleft = sum(s.left for s in sources)
#|    say("  Archives found:     %s%s" % (format(found + len(missing), ","),
#|                                         " (%s sidecar/other files left out)" % format(nleft, ",") if nleft else ""))
#|    gone = []
#|    if missing:
#|        gone.append("%s not there" % format(len(missing), ","))
#|    if dup_links:
#|        gone.append("%s duplicate links" % format(dup_links, ","))
#|    if dropped_sha1:
#|        gone.append("%s same SHA-1 (--dedupe-sha1)" % format(dropped_sha1, ","))
#|    if dropped_old:
#|        gone.append("%s older versions (--latest-only)" % format(dropped_old, ","))
#|    if bad:
#|        gone.append("%s refused by the check" % format(len(bad), ","))
#|    say("  Items kept:         %s%s" % (format(len(items), ","), (" - left out: " + ", ".join(gone)) if gone else ""))
#|    if variants:
#|        say("                      (%d kept as variants: same title ID and version, different file)" % variants)
#|    say("  Combined catalog:   %s - %s %swritten (%d new, %d updated, %d kept from earlier runs%s)" % (
#|        show_path(cat_path, root), plural(len(merged), "item"), w, n_new_cat, n_updated, n_kept_old,
#|        ", %d old with the same id dropped" % n_dropped_old if n_dropped_old else ""))
#|    parts = ["%s %screated" % (format(counts.get("create", 0), ","), w)]
#|    if counts.get("overwrite"):
#|        parts.append("%s %soverwritten (--force)" % (format(counts["overwrite"], ","), w))
#|    if counts.get("unchanged"):
#|        parts.append("%s unchanged" % format(counts["unchanged"], ","))
#|    if counts.get("skip-exists"):
#|        parts.append("%s skipped (link already in %s%s)" % (format(counts["skip-exists"], ","),
#|                                                            show_path(out_dir, root),
#|                                                            "" if a.force else "; --force refreshes them"))
#|    if counts.get("skip-sha1"):
#|        parts.append("%s skipped (same SHA-1 already in %s)" % (format(counts["skip-sha1"], ","),
#|                                                                 show_path(out_dir, root)))
#|    say("  Entry files:        %s" % ", ".join(parts))
#|    if renamed:
#|        say("                      %d got a short hash suffix (another file already had the same id)" % renamed)
#|    nauth = sum(1 for it in items if it["e"].get("requires_auth"))
#|    if nauth:
#|        say("  Need a login:       %d (\"requires_auth\": true - the console shows a lock)" % nauth)
#|    if adapted:
#|        say("  Demos:              %d written as kind \"game\", category \"Demos\" (build_catalog.py %s has no "
#|            "\"demo\" kind)" % (adapted, getattr(bc, "VERSION", "")))
#|    if warn_kinds:
#|        say("  Notes from the check: %s" % ", ".join("%s x%d" % (k, n) for k, n in sorted(warn_kinds.items())))
#|    if ex.broken:
#|        say("  (%d file%s in %s aren't valid JSON and were ignored when looking for duplicates)" %
#|            (len(ex.broken), "" if len(ex.broken) == 1 else "s", show_path(out_dir, root)))
#|    if failed:
#|        say("%d file%s couldn't be written (see above)." % (failed, "" if failed == 1 else "s"))
#|        return 1
#|    if not a.dry_run and (counts.get("create") or counts.get("overwrite")):
#|        say("Next: run build.bat to compile %s into catalog.json." % show_path(out_dir, root))
#|    return 0
#|
#|
#|if __name__ == "__main__":
#|    try:
#|        sys.exit(main())
#|    except KeyboardInterrupt:
#|        print("\nStopped - nothing more was written.")
#|        sys.exit(130)
#@end import_and_split.py

#@tool split_catalog_to_entries.py version=1.0 sha256=03cd2c4a00e84c8145b586ccab6bcec7a3b1052a069c17e768f1e160d0a30aa4 lines=618
#|#!/usr/bin/env python3
#|# -*- coding: utf-8 -*-
#|"""
#|split_catalog_to_entries.py 1.0 - Artemis 360 catalog tools
#|Created by V£XNØIR.
#|
#|Reads a built catalog.json, takes the items whose id starts with "my-",
#|tidies each one into the entries/*.json form and writes it as its own
#|entries/<id>.json file, so build.bat can compile them into the main catalog.
#|
#|What it does to each item
#|  id      "my-" is removed; characters Windows can't use in a file name
#|          are replaced with "-". The file is entries/<id>.json.
#|  title   the 8-character Title ID (415607D1) and the version (v0.0.0.10)
#|          are taken out of the title into "title_id" and "version".
#|  kept    section, kind, added_date, package_type, archive_url (exactly as
#|          it is), size_bytes, sha1, archive_parts, requires_auth.
#|  filled  category "Games", weekly_downloads 0, likes 0, requires_auth false,
#|          a description and a placeholder (all-zero) sha256 - only when the
#|          item doesn't already have them.
#|  dropped internal "_..." hints and any field the entries don't use (the
#|          summary lists them; --keep-extra keeps them).
#|
#|Default input: local_catalog/Artemis360/catalog.json, else catalog.json.
#|Default output: entries/  (existing files are never overwritten without --force)
#|
#|Usage (from the catalog folder, or double-click split_entries.bat):
#|  python tools/split_catalog_to_entries.py
#|  python tools/split_catalog_to_entries.py --dry-run
#|  python tools/split_catalog_to_entries.py --latest-only
#|  python tools/split_catalog_to_entries.py --force
#|  python tools/split_catalog_to_entries.py --all
#|  python tools/split_catalog_to_entries.py --input "D:/backup/catalog.json"
#|
#|Python 3.6+ standard library only.
#|"""
#|
#|import argparse
#|import datetime
#|import json
#|import os
#|import re
#|import sys
#|from pathlib import Path
#|
#|TOOL_NAME = "split_catalog_to_entries"
#|TOOL_VERSION = "1.0"
#|CREATOR = "V\u00a3XN\u00d8IR"
#|
#|USER_PREFIX = "my-"
#|ZERO_SHA256 = "0" * 64
#|DEFAULT_CATEGORY = "Games"
#|DEFAULT_INPUTS = ("local_catalog/Artemis360/catalog.json", "catalog.json")
#|DEFAULT_OUTPUT = "entries"
#|
#|# Fields written in this order (when the entry has them).
#|ORDER = (
#|    "id", "title", "section", "kind", "category", "weekly_downloads", "likes",
#|    "added_date", "version", "description", "title_id", "package_type",
#|    "archive_url", "size_bytes", "sha256", "sha1", "requires_auth",
#|)
#|# Download-related fields that some entries carry; kept as they are.
#|KEEP_AS_IS = (
#|    "archive_parts", "archive_format", "uncompressed_size",
#|    "tu_file", "media_id", "base_version",
#|)
#|
#|# 8 uppercase hex characters standing on their own (415607D1, 41560817).
#|TITLE_ID_RE = re.compile(r"(?<![0-9A-Za-z])[0-9A-F]{8}(?![0-9A-Za-z])")
#|HEX8_RE = re.compile(r"[0-9A-Fa-f]{8}")
#|# v0.0.0.10, v1.0.254.2, V2.1 (at least one dot).
#|VERSION_RE = re.compile(r"(?<![0-9A-Za-z])[vV](\d+(?:\.\d+)+)(?!\.?[0-9A-Za-z])")
#|VERSION_FIELD_RE = re.compile(r"[vV]?(\d+(?:\.\d+)*)")
#|# Disc 2, Disk2, DVD 2, CD-2 - keeps multi-disc games apart in --latest-only.
#|DISC_RE = re.compile(r"\b(?:disc|disk|dvd|cd)\s*[-_#]?\s*(\d+)\b", re.IGNORECASE)
#|
#|BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
#|WINDOWS_RESERVED = (
#|    {"CON", "PRN", "AUX", "NUL"}
#|    | {"COM%d" % i for i in range(10)}
#|    | {"LPT%d" % i for i in range(10)}
#|)
#|TITLE_EDGE_CHARS = " -_,;:|/\u2013\u2014"
#|
#|
#|# --------------------------------------------------------------------------
#|# Small helpers
#|# --------------------------------------------------------------------------
#|
#|def say(text=""):
#|    print(text, flush=True)
#|
#|
#|def plural(n, one, many=None):
#|    return "%s %s" % (format(n, ","), one if n == 1 else (many or one + "s"))
#|
#|
#|def find_repo_root():
#|    """The catalog folder: the first of cwd / the script's parent / the
#|    script's own folder that has entries\\ or build.bat in it."""
#|    here = Path(__file__).resolve().parent
#|    for cand in (Path.cwd(), here.parent, here):
#|        if (cand / "entries").is_dir() or (cand / "build.bat").is_file():
#|            return cand
#|    return Path.cwd()
#|
#|
#|def show_path(path, root):
#|    try:
#|        return str(path.resolve().relative_to(root.resolve()))
#|    except ValueError:
#|        return str(path)
#|
#|
#|def clean_id(raw):
#|    """my-call-of-duty-2-415607d1-v0.0.0.10 -> call-of-duty-2-415607d1-v0.0.0.10,
#|    made safe as a Windows file name."""
#|    s = raw.strip()
#|    if s.startswith(USER_PREFIX):
#|        s = s[len(USER_PREFIX):]
#|    s = BAD_FILENAME_CHARS.sub("-", s)
#|    s = re.sub(r"-{2,}", "-", s)
#|    s = s.strip(" .-")  # Windows drops trailing dots/spaces
#|    if s and s.split(".")[0].upper() in WINDOWS_RESERVED:
#|        head, dot, tail = s.partition(".")
#|        s = head + "-" + dot + tail  # con -> con-, nul.x -> nul-.x
#|    return s
#|
#|
#|def tidy_title(s):
#|    prev = None
#|    while prev != s:
#|        prev = s
#|        # brackets left empty (or holding only separators) once the Title ID
#|        # and version are gone: "()", "[ ]", "(, )"
#|        s = re.sub(r"[(\[{][\s,;:\-_/|.]*[)\]}]", " ", s)
#|        # separators left side by side: "Name -  - Disc 1" -> "Name - Disc 1"
#|        s = re.sub(r"(?:\s*[-|\u2013\u2014]\s*){2,}", " - ", s)
#|        s = re.sub(r"\s{2,}", " ", s)
#|        s = s.strip(TITLE_EDGE_CHARS)
#|    return s
#|
#|
#|def parse_title(raw_title, field_title_id, field_version):
#|    """Returns (title_id, version, clean_title). Either of the first two can
#|    be None. clean_title can be "" (the caller falls back)."""
#|    title = raw_title
#|
#|    title_id = None
#|    if isinstance(field_title_id, str) and HEX8_RE.fullmatch(field_title_id.strip()):
#|        title_id = field_title_id.strip().upper()
#|    if title_id is None:
#|        found = TITLE_ID_RE.findall(title)
#|        if found:
#|            title_id = found[-1]  # the one nearest the end
#|    if title_id:
#|        title = re.sub(r"(?<![0-9A-Za-z])%s(?![0-9A-Za-z])" % title_id, " ",
#|                       title, flags=re.IGNORECASE)
#|
#|    version = None
#|    found = VERSION_RE.findall(title)
#|    if found:
#|        digits = found[-1]
#|        version = "v" + digits
#|        title = re.sub(r"(?<![0-9A-Za-z])[vV]%s(?!\.?[0-9A-Za-z])" % re.escape(digits),
#|                       " ", title)
#|    elif isinstance(field_version, str):
#|        m = VERSION_FIELD_RE.fullmatch(field_version.strip())
#|        if m:
#|            version = "v" + m.group(1)
#|
#|    return title_id, version, tidy_title(title)
#|
#|
#|def version_key(version):
#|    """v0.0.0.19 -> (0, 0, 0, 19). Trailing zeros are dropped so v1.0 and
#|    v1.0.0 compare equal. No version -> () which loses to any version."""
#|    if not version:
#|        return ()
#|    parts = [int(p) for p in version.lstrip("vV").split(".") if p.isdigit()]
#|    while parts and parts[-1] == 0:
#|        parts.pop()
#|    return tuple(parts)
#|
#|
#|def is_blank(value):
#|    return value is None or (isinstance(value, str) and not value.strip())
#|
#|
#|# --------------------------------------------------------------------------
#|# Building one entry
#|# --------------------------------------------------------------------------
#|
#|def build_entry(item, new_id, keep_extra, today):
#|    """Returns (entry_dict, info) - info holds what the summary needs."""
#|    raw_title = item.get("title")
#|    raw_title = raw_title.strip() if isinstance(raw_title, str) else ""
#|    title_id, version, title = parse_title(raw_title, item.get("title_id"),
#|                                           item.get("version"))
#|    if not title:
#|        title = raw_title or new_id
#|
#|    e = {}
#|    e["id"] = new_id
#|    e["title"] = title
#|    for key in ("section", "kind"):
#|        if key in item:
#|            e[key] = item[key]
#|    e["category"] = DEFAULT_CATEGORY if is_blank(item.get("category")) else item["category"]
#|    for key in ("weekly_downloads", "likes"):
#|        e[key] = item[key] if isinstance(item.get(key), int) and not isinstance(item.get(key), bool) else 0
#|
#|    filled_date = is_blank(item.get("added_date"))
#|    e["added_date"] = today if filled_date else item["added_date"]
#|    if version:
#|        e["version"] = version
#|
#|    if is_blank(item.get("description")):
#|        bits = []
#|        if title_id:
#|            bits.append("Title ID: " + title_id)
#|        if version:
#|            bits.append(version)
#|        e["description"] = "%s (%s)." % (title, ", ".join(bits)) if bits else title + "."
#|    else:
#|        e["description"] = item["description"]
#|
#|    if title_id:
#|        e["title_id"] = title_id
#|    for key in ("package_type", "archive_url", "size_bytes"):
#|        if key in item:
#|            e[key] = item[key]  # verbatim - URLs are never touched
#|    e["sha256"] = ZERO_SHA256 if is_blank(item.get("sha256")) else item["sha256"]
#|    if not is_blank(item.get("sha1")):
#|        e["sha1"] = item["sha1"]
#|    e["requires_auth"] = item["requires_auth"] if isinstance(item.get("requires_auth"), bool) else False
#|
#|    for key in KEEP_AS_IS:
#|        if key in item and key not in e:
#|            e[key] = item[key]
#|
#|    used = set(ORDER) | set(KEEP_AS_IS)
#|    dropped = []
#|    for key in item:
#|        if key in e or key in used or key.startswith("_"):
#|            continue
#|        if keep_extra:
#|            e[key] = item[key]
#|        else:
#|            dropped.append(key)
#|
#|    ordered = {k: e[k] for k in ORDER if k in e}
#|    ordered.update((k, v) for k, v in e.items() if k not in ordered)
#|
#|    disc = DISC_RE.search(raw_title)
#|    info = {
#|        "title_id": title_id,
#|        "version": version,
#|        "vkey": version_key(version),
#|        "disc": int(disc.group(1)) if disc else None,
#|        "dropped": dropped,
#|        "filled_date": filled_date,
#|    }
#|    return ordered, info
#|
#|
#|def entry_bytes(entry):
#|    return (json.dumps(entry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
#|
#|
#|# --------------------------------------------------------------------------
#|# --latest-only
#|# --------------------------------------------------------------------------
#|
#|def keep_latest(records):
#|    """Groups by (section, kind, title_id, disc) and keeps the highest
#|    version. Ties: newer added_date, then the first one in the catalog.
#|    Items without a Title ID are always kept.
#|    Returns (kept_records_in_catalog_order, [(dropped, winner), ...])."""
#|    best = {}
#|    for rec in records:
#|        if not rec["title_id"]:
#|            continue
#|        key = (rec["entry"].get("section"), rec["entry"].get("kind"),
#|               rec["title_id"], rec["disc"])
#|        rank = (rec["vkey"], str(rec["entry"].get("added_date") or ""), -rec["index"])
#|        if key not in best or rank > best[key][0]:
#|            best[key] = (rank, rec)
#|
#|    winners = {id(r) for _, r in best.values()}
#|    kept, dropped = [], []
#|    for rec in records:
#|        if not rec["title_id"] or id(rec) in winners:
#|            kept.append(rec)
#|        else:
#|            key = (rec["entry"].get("section"), rec["entry"].get("kind"),
#|                   rec["title_id"], rec["disc"])
#|            dropped.append((rec, best[key][1]))
#|    return kept, dropped
#|
#|
#|# --------------------------------------------------------------------------
#|# Existing entries
#|# --------------------------------------------------------------------------
#|
#|def index_existing(out_dir):
#|    """casefolded id -> file, from file names and the "id" inside each file
#|    (sub-folders such as entries/title_updates included)."""
#|    found = {}
#|    if not out_dir.is_dir():
#|        return found
#|    for path in sorted(out_dir.rglob("*.json")):
#|        found.setdefault(path.stem.casefold(), path)
#|        try:
#|            with open(str(path), "r", encoding="utf-8-sig") as f:
#|                data = json.load(f)
#|        except (OSError, ValueError):
#|            continue
#|        if isinstance(data, dict) and isinstance(data.get("id"), str):
#|            found.setdefault(data["id"].strip().casefold(), path)
#|    return found
#|
#|
#|def write_atomic(path, data):
#|    tmp = path.with_name(path.name + ".part")
#|    with open(str(tmp), "wb") as f:
#|        f.write(data)
#|    os.replace(str(tmp), str(path))
#|
#|
#|# --------------------------------------------------------------------------
#|# Main
#|# --------------------------------------------------------------------------
#|
#|def parse_args(argv):
#|    p = argparse.ArgumentParser(
#|        prog=TOOL_NAME + ".py",
#|        description="Split the \"my-\" items of an Artemis 360 catalog.json into "
#|                    "entries/<id>.json files for build.bat.",
#|        epilog="Created by %s." % CREATOR)
#|    p.add_argument("--input", metavar="FILE",
#|                   help="catalog.json to read (default: local_catalog/Artemis360/"
#|                        "catalog.json, else catalog.json)")
#|    p.add_argument("--output-dir", metavar="DIR",
#|                   help="where the entry files go (default: entries)")
#|    p.add_argument("--latest-only", action="store_true",
#|                   help="per Title ID keep only the highest version")
#|    p.add_argument("--dry-run", action="store_true",
#|                   help="show what would happen, write nothing")
#|    p.add_argument("--force", action="store_true",
#|                   help="overwrite entries/<id>.json files that already exist")
#|    p.add_argument("--all", action="store_true",
#|                   help="take every item, not only ids starting with \"my-\"")
#|    p.add_argument("--keep-extra", action="store_true",
#|                   help="keep fields the entries don't normally use")
#|    p.add_argument("--quiet", action="store_true",
#|                   help="print only the summary")
#|    p.add_argument("--version", action="version",
#|                   version="%s %s (by %s)" % (TOOL_NAME, TOOL_VERSION, CREATOR))
#|    return p.parse_args(argv)
#|
#|
#|def main(argv=None):
#|    for stream in (sys.stdout, sys.stderr):
#|        if hasattr(stream, "reconfigure"):
#|            stream.reconfigure(errors="replace")
#|
#|    args = parse_args(argv)
#|    root = find_repo_root()
#|    today = datetime.date.today().isoformat()
#|
#|    say("Artemis 360 - split catalog into entries %s (by %s)" % (TOOL_VERSION, CREATOR))
#|    say()
#|
#|    # ---- input -----------------------------------------------------------
#|    if args.input:
#|        in_path = Path(args.input)
#|        if not in_path.is_file():
#|            say("ERROR: can't find %s" % in_path)
#|            return 2
#|    else:
#|        tried = []
#|        bases = [root] + ([Path.cwd()] if Path.cwd().resolve() != root.resolve() else [])
#|        in_path = None
#|        for base in bases:
#|            for rel in DEFAULT_INPUTS:
#|                cand = base / rel
#|                tried.append(cand)
#|                if cand.is_file():
#|                    in_path = cand
#|                    break
#|            if in_path:
#|                break
#|        if in_path is None:
#|            say("ERROR: no catalog.json found. Looked for:")
#|            for cand in tried:
#|                say("  " + str(cand))
#|            say("Run build_local.bat first, or pass --input <file>.")
#|            return 2
#|
#|    out_dir = Path(args.output_dir) if args.output_dir else root / DEFAULT_OUTPUT
#|
#|    try:
#|        with open(str(in_path), "r", encoding="utf-8-sig") as f:
#|            catalog = json.load(f)
#|    except ValueError as exc:
#|        say("ERROR: %s isn't valid JSON (%s)" % (in_path, exc))
#|        return 2
#|    except OSError as exc:
#|        say("ERROR: can't read %s (%s)" % (in_path, exc))
#|        return 2
#|
#|    items = catalog.get("items") if isinstance(catalog, dict) else catalog
#|    if not isinstance(items, list):
#|        say("ERROR: %s has no \"items\" list" % in_path)
#|        return 2
#|
#|    say("Input:  %s (%s)" % (show_path(in_path, root), plural(len(items), "item")))
#|    say("Output: %s%s" % (show_path(out_dir, root), os.sep))
#|    flags = [f for f, on in (("--all", args.all), ("--latest-only", args.latest_only),
#|                             ("--force", args.force), ("--dry-run", args.dry_run),
#|                             ("--keep-extra", args.keep_extra)) if on]
#|    if flags:
#|        say("Options: " + " ".join(flags))
#|    say()
#|
#|    # ---- pick + build ------------------------------------------------------
#|    # The first item with an id wins (same as a catalog build); later items
#|    # that clean to the same id - Windows ignores case - are skipped.
#|    records, bad, skip_dup = [], [], []
#|    seen = {}
#|    for index, item in enumerate(items):
#|        if not isinstance(item, dict):
#|            if args.all:
#|                bad.append((index, "not an object"))
#|            continue
#|        raw_id = item.get("id")
#|        if not isinstance(raw_id, str) or not raw_id.strip():
#|            if args.all:
#|                bad.append((index, "no id"))
#|            continue
#|        raw_id = raw_id.strip()
#|        if not args.all and not raw_id.startswith(USER_PREFIX):
#|            continue
#|        new_id = clean_id(raw_id)
#|        if not new_id:
#|            bad.append((index, "id \"%s\" is empty once cleaned" % raw_id))
#|            continue
#|        entry, info = build_entry(item, new_id, args.keep_extra, today)
#|        rec = {"index": index, "raw_id": raw_id, "entry": entry}
#|        rec.update(info)
#|        key = new_id.casefold()
#|        if key in seen:
#|            skip_dup.append((rec, seen[key]))
#|            continue
#|        seen[key] = rec
#|        records.append(rec)
#|
#|    picked = len(records) + len(skip_dup) + len(bad)
#|    deduped = []
#|    if args.latest_only:
#|        records, deduped = keep_latest(records)
#|
#|    # ---- write -------------------------------------------------------------
#|    existing = index_existing(out_dir)
#|    out_resolved = out_dir.resolve()
#|    created, overwritten, unchanged = [], [], []
#|    skip_exists, skip_elsewhere, failed = [], [], []
#|
#|    if not args.dry_run and records and not out_dir.is_dir():
#|        try:
#|            out_dir.mkdir(parents=True, exist_ok=True)
#|        except OSError as exc:
#|            say("ERROR: can't create %s (%s)" % (out_dir, exc))
#|            return 2
#|
#|    for rec in records:
#|        new_id = rec["entry"]["id"]
#|        key = new_id.casefold()
#|        target = out_dir / (new_id + ".json")
#|        old = existing.get(key)
#|        if old is not None:
#|            same_slot = (old.parent.resolve() == out_resolved
#|                         and old.name.casefold() == target.name.casefold())
#|            if not same_slot:
#|                skip_elsewhere.append((rec, old))
#|                continue
#|            target = old  # keep the file's own name casing
#|            if not args.force:
#|                skip_exists.append((rec, old))
#|                continue
#|
#|        data = entry_bytes(rec["entry"])
#|        if old is not None:
#|            try:
#|                with open(str(target), "rb") as f:
#|                    if f.read() == data:
#|                        unchanged.append(rec)
#|                        continue
#|            except OSError:
#|                pass
#|
#|        if not args.dry_run:
#|            try:
#|                write_atomic(target, data)
#|            except OSError as exc:
#|                failed.append((rec, str(exc)))
#|                continue
#|        (overwritten if old is not None else created).append((rec, target))
#|
#|    # ---- per-item lines ----------------------------------------------------
#|    if not args.quiet:
#|        would = "would " if args.dry_run else ""
#|        def line(tag, text):
#|            say("  %-14s %s" % (tag, text))
#|        for rec, target in created:
#|            e = rec["entry"]
#|            line(would + "create", "%s   %s | %s | %s" % (
#|                target.name, e["title"], e.get("title_id", "-"), e.get("version", "-")))
#|        for rec, target in overwritten:
#|            line(would + "overwrite", target.name)
#|        for rec in unchanged:
#|            line("unchanged", rec["entry"]["id"] + ".json")
#|        for rec, old in skip_exists:
#|            line("exists", show_path(old, root))
#|        for rec, old in skip_elsewhere:
#|            line("id in use", "%s (already used by %s)" % (rec["entry"]["id"], show_path(old, root)))
#|        for rec, first in skip_dup:
#|            line("duplicate", "%s (item #%d, same id as item #%d %s)" % (
#|                rec["raw_id"], rec["index"], first["index"], first["raw_id"]))
#|        for rec, winner in deduped:
#|            line("older", "%s (kept %s)" % (rec["entry"]["id"], winner["entry"].get("version") or winner["entry"]["id"]))
#|        for index, why in bad:
#|            line("bad item", "#%d: %s" % (index, why))
#|        for rec, why in failed:
#|            line("FAILED", "%s: %s" % (rec["entry"]["id"], why))
#|        say()
#|
#|    # ---- summary -----------------------------------------------------------
#|    say("=" * 60)
#|    say("Summary%s" % (" (DRY RUN - nothing was written)" if args.dry_run else ""))
#|    say("=" * 60)
#|    say("  Picked:        %s%s" % (plural(picked, "item"),
#|                                   "" if args.all else " (id starts with \"my-\")"))
#|    say("  Created:       %s" % format(len(created), ","))
#|    if args.force or overwritten or unchanged:
#|        say("  Overwritten:   %s" % format(len(overwritten), ","))
#|        say("  Unchanged:     %s" % format(len(unchanged), ","))
#|    skipped = len(skip_exists) + len(skip_elsewhere) + len(skip_dup) + len(bad)
#|    say("  Skipped:       %s" % format(skipped, ","))
#|    if skip_exists:
#|        say("                   %s already in %s (--force overwrites)" % (
#|            format(len(skip_exists), ","), show_path(out_dir, root)))
#|    if skip_elsewhere:
#|        say("                   %s whose id another entries file already uses" %
#|            format(len(skip_elsewhere), ","))
#|    if skip_dup:
#|        say("                   %s giving the same id as an earlier item" %
#|            format(len(skip_dup), ","))
#|    if bad:
#|        say("                   %s bad" % format(len(bad), ","))
#|    if args.latest_only:
#|        say("  Deduplicated:  %s older version%s left out (--latest-only)" % (
#|            format(len(deduped), ","), "" if len(deduped) == 1 else "s"))
#|    if failed:
#|        say("  FAILED:        %s (see the lines above)" % format(len(failed), ","))
#|
#|    # notes on what was actually written (or would be)
#|    done = [rec for rec, _ in created + overwritten]
#|    notes = []
#|    n = sum(1 for r in done if not r["title_id"])
#|    if n:
#|        notes.append("%s without a Title ID" % format(n, ","))
#|    n = sum(1 for r in done if not r["version"])
#|    if n:
#|        notes.append("%s without a version" % format(n, ","))
#|    n = sum(1 for r in done if r["filled_date"])
#|    if n:
#|        notes.append("%s had no added_date (set to %s)" % (format(n, ","), today))
#|    kinds = {}
#|    for r in done:
#|        k = r["entry"].get("kind")
#|        if k != "game" and r["entry"].get("category") == DEFAULT_CATEGORY:
#|            kinds[str(k)] = kinds.get(str(k), 0) + 1
#|    if kinds:
#|        notes.append("category \"Games\" given to non-game kinds: " +
#|                     ", ".join("%s %d" % kv for kv in sorted(kinds.items())))
#|    dropped = {}
#|    for r in done:
#|        for k in r["dropped"]:
#|            dropped[k] = dropped.get(k, 0) + 1
#|    if dropped:
#|        notes.append("fields left out: " +
#|                     ", ".join("%s (%d)" % kv for kv in sorted(dropped.items())) +
#|                     " - add --keep-extra to keep them")
#|    if notes:
#|        say("  Notes:")
#|        for text in notes:
#|            say("    - " + text)
#|
#|    say()
#|    if args.dry_run:
#|        say("Dry run: run again without --dry-run to write the files.")
#|    elif created or overwritten:
#|        say("Next: run build.bat to compile the new entries into catalog.json.")
#|    else:
#|        say("Nothing new was written.")
#|    return 1 if failed else 0
#|
#|
#|if __name__ == "__main__":
#|    try:
#|        sys.exit(main())
#|    except KeyboardInterrupt:
#|        print("\nStopped.")
#|        sys.exit(130)
#|    except BrokenPipeError:
#|        sys.exit(1)
#@end split_catalog_to_entries.py

#@tool split_dlc_to_entries.py version=1.0 sha256=7c39cc274590c6608bfae9babb196183999dcee4c23469466f8967a57463ed2a lines=564
#|#!/usr/bin/env python3
#|# -*- coding: utf-8 -*-
#|"""
#|split_dlc_to_entries.py 1.0 - Artemis 360 catalog tools
#|Created by V£XNØIR.
#|
#|Reads your local add-on list and writes every add-on in it as its own entries_dlc/<TITLE ID>/<id>.json, the form
#|build_dlc.bat (build_dlc_catalog.py 1.1 --entries) reads into the folder's dlc.json.
#|
#|Input (default user_dlc_sources.json, else local_catalog/Artemis360/dlc.json; --input overrides), either form:
#|  sparse artemis.dlc/1   {"titles": {"<TITLE ID>": {"game_title": ..., "items": [ ... ]}}}
#|  flat                   {"items": [ ... ]}   (user_dlc_sources.json from import_dlc.py, title_id in each item)
#|
#|What it does to each add-on
#|  title ID  the group's key, else the item's title_id, else one at the end of its title or in its id;
#|            written as 8 upper-case hex digits; the folder entries_dlc/<TITLE ID>/ is made as needed.
#|  id        "my-" is removed, then it's made to fit the store's id rule (a-z 0-9 . _ -, 64 at most), which
#|            also makes it a safe Windows file name. The file is <id>.json.
#|  title     "title" (or "name") with a trailing _<TITLE ID> / <TITLE ID> taken off. Written as "title" and as
#|            "name" (build_dlc_catalog.py reads "name"). game_title comes from the title group.
#|  kept      package_type, archive_url (exactly as it is), size_bytes, sha1, sha256, added_date, requires_auth,
#|            kind, content_type, files.
#|  filled    kind "dlc", requires_auth false, sha256 all zeros (= not checked), added_date today - only when
#|            missing. "_..." fields, install_path, inspected and magic are left out (build_dlc.bat works them out).
#|
#|Safety
#|  - An existing entries_dlc file is never overwritten without --force (identical files count as "unchanged").
#|  - A link that's already in another entries_dlc file, or in the folder's own (public) dlc.json, is left out -
#|    build_dlc.bat would list it twice otherwise (--include-published writes those anyway).
#|  - An id another add-on already uses gets a short suffix from its link instead of overwriting it.
#|
#|Usage (from the catalog folder, or double-click split_dlc_entries.bat):
#|  python tools/split_dlc_to_entries.py
#|  python tools/split_dlc_to_entries.py --dry-run
#|  python tools/split_dlc_to_entries.py --only-my
#|  python tools/split_dlc_to_entries.py --force
#|  python tools/split_dlc_to_entries.py --input local_catalog/Artemis360/dlc.json
#|
#|Python 3.6+ standard library only.
#|"""
#|
#|import argparse
#|import datetime
#|import hashlib
#|import json
#|import os
#|import re
#|import sys
#|import unicodedata
#|import urllib.parse
#|from pathlib import Path
#|
#|TOOL_NAME = "split_dlc_to_entries"
#|TOOL_VERSION = "1.0"
#|CREATOR = "V\u00a3XN\u00d8IR"
#|
#|USER_PREFIX = "my-"
#|ZERO_SHA256 = "0" * 64
#|DEFAULT_INPUTS = ("user_dlc_sources.json", "local_catalog/Artemis360/dlc.json")
#|DEFAULT_OUTPUT = "entries_dlc"
#|PUBLIC_DLC = "dlc.json"
#|PUBLISHED_BASE = "https://raw.githubusercontent.com/VEXN0IR/Artemis360-Catalog/main/"   # build_local's base for relative links
#|ID_MAX = 64                                   # the store's ART_DLC_ID_MAX
#|
#|ORDER = ("id", "title", "name", "title_id", "game_title", "kind", "package_type", "archive_url", "size_bytes",
#|         "sha1", "sha256", "added_date", "requires_auth", "content_type", "files")
#|
#|HEX8 = re.compile(r"[0-9A-Fa-f]{8}")
#|TOKEN = re.compile(r"(?<![0-9A-Za-z])([0-9A-Fa-f]{8})(?![0-9A-Za-z])")
#|TITLE_TID_END = re.compile(r"^(?P<name>.*?)[\s_.\-]*[\[(]?(?<![0-9A-Za-z])(?P<tid>[0-9A-Fa-f]{8})[\])]?\s*$")
#|DATE_LIKE = re.compile(r"^(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")
#|WINDOWS_RESERVED = ({"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(10)} | {"LPT%d" % i for i in range(10)})
#|
#|
#|# --------------------------------------------------------------------------
#|# Small helpers
#|# --------------------------------------------------------------------------
#|
#|def say(text=""):
#|    print(text, flush=True)
#|
#|
#|def plural(n, one, many=None):
#|    return "%s %s" % (format(n, ","), one if n == 1 else (many or one + "s"))
#|
#|
#|def find_repo_root():
#|    """The catalog folder: the first of cwd / the script's parent / the script's own folder that has
#|    entries_dlc\\, entries\\, build_dlc.bat or build.bat in it."""
#|    here = Path(__file__).resolve().parent
#|    for cand in (Path.cwd(), here.parent, here):
#|        if any((cand / n).exists() for n in ("entries_dlc", "entries", "build_dlc.bat", "build.bat")):
#|            return cand
#|    return Path.cwd()
#|
#|
#|def show_path(path, root):
#|    try:
#|        return str(path.resolve().relative_to(root.resolve()))
#|    except ValueError:
#|        return str(path)
#|
#|
#|def norm_tid(value):
#|    """'415608c3' / '0x415608C3' -> '415608C3'; anything else -> ''"""
#|    if not isinstance(value, str):
#|        return ""
#|    s = value.strip()
#|    if s.lower().startswith("0x"):
#|        s = s[2:]
#|    s = s.upper()
#|    return s if HEX8.fullmatch(s) and s not in ("00000000", "FFFFFFFF") else ""
#|
#|
#|def looks_like_tid(token):
#|    """an 8-hex token that reads like a title ID: has a digit (every publisher code does), isn't a date"""
#|    return bool(norm_tid(token)) and re.search(r"\d", token) is not None and not DATE_LIKE.match(token)
#|
#|
#|def clean_title(title, tid):
#|    """'Black Ops II DLC_415608C3' -> ('Black Ops II DLC', '415608C3'); no title ID at the end -> (title, '')"""
#|    t = (title or "").strip()
#|    m = TITLE_TID_END.match(t)
#|    if m:
#|        token = m.group("tid").upper()
#|        if token == tid or (looks_like_tid(token) and not tid) or (looks_like_tid(token) and tid and token != tid):
#|            rest = re.sub(r"[\[(]\s*[\])]\s*$", "", m.group("name")).strip(" _-.")
#|            return (rest or t), token
#|    return t, ""
#|
#|
#|def slug(text):
#|    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
#|    t = re.sub(r"[^a-z0-9._-]+", "-", t)
#|    return re.sub(r"-{2,}", "-", t).strip("-._")
#|
#|
#|def clean_id(raw):
#|    """my-Call of Duty: BO2? -> call-of-duty-bo2: "my-" off, then the store's id rule (a-z 0-9 . _ -, 64 at most,
#|    starting with a letter or digit) - every character left is fine in a Windows file name too"""
#|    s = (raw or "").strip()
#|    if s.lower().startswith(USER_PREFIX):
#|        s = s[len(USER_PREFIX):]
#|    s = slug(s)[:ID_MAX].rstrip("-._")
#|    head = s.split(".")[0].upper()
#|    if head in WINDOWS_RESERVED:                       # con, nul.x ... can't be file names on Windows
#|        s = (s.split(".")[0] + "-dlc" + s[len(head):])[:ID_MAX]
#|    return s
#|
#|
#|def with_suffix(cid, url, taken):
#|    """another add-on has this id: add a short hash of the link"""
#|    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
#|    n = 6
#|    cand = cid[:ID_MAX - 1 - n].rstrip("-._") + "-" + h[:n]
#|    while cand.casefold() in taken and n < 40:
#|        n += 2
#|        cand = cid[:ID_MAX - 1 - n].rstrip("-._") + "-" + h[:n]
#|    return cand
#|
#|
#|def canon_url(url, base=""):
#|    """a link in one comparable form (for finding the same add-on twice only - links are never changed)"""
#|    u = url.strip()
#|    if base and not urllib.parse.urlsplit(u).scheme:
#|        u = urllib.parse.urljoin(base, u.replace("\\", "/"))
#|    s = urllib.parse.urlsplit(u)
#|    return urllib.parse.urlunsplit((s.scheme.lower(), s.netloc.lower(), urllib.parse.unquote(s.path),
#|                                    urllib.parse.unquote(s.query), ""))
#|
#|
#|# --------------------------------------------------------------------------
#|# Reading
#|# --------------------------------------------------------------------------
#|
#|def read_items(doc):
#|    """-> [(group title ID, group game_title, item, where)] from the sparse or the flat form; None if neither"""
#|    out = []
#|    if isinstance(doc, dict) and isinstance(doc.get("titles"), dict):
#|        for key, group in doc["titles"].items():
#|            if not isinstance(group, dict):
#|                out.append((key, "", None, "title %s" % key))
#|                continue
#|            game = group.get("game_title") if isinstance(group.get("game_title"), str) else ""
#|            for n, it in enumerate(group.get("items") or [], 1):
#|                out.append((key, game, it, "%s item %d" % (key, n)))
#|        return out
#|    if isinstance(doc, dict) and isinstance(doc.get("titles"), list):          # [{"title_id": ..., "items": [...]}]
#|        for g in doc["titles"]:
#|            if isinstance(g, dict):
#|                key = g.get("title_id") if isinstance(g.get("title_id"), str) else ""
#|                game = g.get("game_title") if isinstance(g.get("game_title"), str) else ""
#|                for n, it in enumerate(g.get("items") or [], 1):
#|                    out.append((key, game, it, "%s item %d" % (key or "?", n)))
#|        return out
#|    items = doc.get("items") if isinstance(doc, dict) else doc
#|    if not isinstance(items, list):
#|        return None
#|    return [("", "", it, "item %d" % n) for n, it in enumerate(items, 1)]
#|
#|
#|def published_links(root):
#|    """the folder's own dlc.json -> its links (comparable form)"""
#|    links = set()
#|    try:
#|        with open(str(root / PUBLIC_DLC), "r", encoding="utf-8-sig") as f:
#|            doc = json.load(f)
#|    except (OSError, ValueError):
#|        return links
#|    base = doc.get("base_url") if isinstance(doc, dict) and isinstance(doc.get("base_url"), str) and doc["base_url"] else PUBLISHED_BASE
#|    for _, _, it, _ in read_items(doc) or []:
#|        if isinstance(it, dict) and isinstance(it.get("archive_url"), str) and it["archive_url"].strip():
#|            links.add(canon_url(it["archive_url"], base))
#|    return links
#|
#|
#|def index_existing(out_dir):
#|    """entries_dlc/**/*.json -> ({casefolded id: file}, {link: file})"""
#|    ids, links = {}, {}
#|    if not out_dir.is_dir():
#|        return ids, links
#|    for path in sorted(out_dir.rglob("*.json")):
#|        ids.setdefault(path.stem.casefold(), path)
#|        try:
#|            with open(str(path), "r", encoding="utf-8-sig") as f:
#|                data = json.load(f)
#|        except (OSError, ValueError):
#|            continue
#|        if isinstance(data, dict):
#|            if isinstance(data.get("id"), str) and data["id"].strip():
#|                ids.setdefault(data["id"].strip().casefold(), path)
#|            u = data.get("archive_url") or data.get("url")
#|            if isinstance(u, str) and u.strip():
#|                links.setdefault(canon_url(u), path)
#|    return ids, links
#|
#|
#|def entry_bytes(entry):
#|    return (json.dumps(entry, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
#|
#|
#|def write_atomic(path, data):
#|    tmp = path.with_name(path.name + ".part")
#|    with open(str(tmp), "wb") as f:
#|        f.write(data)
#|    os.replace(str(tmp), str(path))
#|
#|
#|# --------------------------------------------------------------------------
#|# One add-on
#|# --------------------------------------------------------------------------
#|
#|def build_entry(group_tid, group_game, it, today):
#|    """-> (entry, info) or (None, why it can't be used)"""
#|    url = it.get("archive_url") if isinstance(it.get("archive_url"), str) else it.get("url")
#|    if not isinstance(url, str) or not re.match(r"https?://", url.strip(), re.I):
#|        return None, "no http(s) archive_url"
#|    raw_id = it.get("id").strip() if isinstance(it.get("id"), str) else ""
#|    raw_title = next((it[k] for k in ("title", "name") if isinstance(it.get(k), str) and it[k].strip()), "")
#|    tid = norm_tid(group_tid) or norm_tid(it.get("title_id"))
#|    title, title_tid = clean_title(raw_title, tid)
#|    how = "group" if norm_tid(group_tid) else "title_id" if tid else ""
#|    if not tid and title_tid:
#|        tid, how = title_tid, "title"
#|    if not tid:
#|        toks = [t for t in TOKEN.findall(raw_id) if looks_like_tid(t)]
#|        if toks:
#|            tid, how = toks[-1].upper(), "id"
#|    if not tid:
#|        return None, "no title ID (not in its group, its title_id, its title or its id)"
#|    game = (group_game or (it.get("game_title") if isinstance(it.get("game_title"), str) else "") or "").strip()
#|    cid = clean_id(raw_id) or ("%s-%s" % (tid.lower(), slug(title) or "dlc"))[:ID_MAX].rstrip("-._")
#|    if not title:
#|        title = game or cid
#|    e = {"id": cid, "title": title, "name": title, "title_id": tid}
#|    if game:
#|        e["game_title"] = game
#|    e["kind"] = it["kind"] if isinstance(it.get("kind"), str) and it["kind"].strip() else "dlc"
#|    guessed = False
#|    if isinstance(it.get("package_type"), str) and it["package_type"].strip():
#|        e["package_type"] = it["package_type"]
#|    else:
#|        ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lstrip(".").lower()
#|        e["package_type"] = ext if ext in ("zip", "7z", "rar") else "raw"
#|        guessed = True
#|    e["archive_url"] = url                                       # verbatim - links are never touched
#|    if "size_bytes" in it and it["size_bytes"] is not None:
#|        e["size_bytes"] = it["size_bytes"]
#|    if isinstance(it.get("sha1"), str) and it["sha1"].strip():
#|        e["sha1"] = it["sha1"]
#|    e["sha256"] = it["sha256"] if isinstance(it.get("sha256"), str) and it["sha256"].strip() else ZERO_SHA256
#|    filled_date = not (isinstance(it.get("added_date"), str) and it["added_date"].strip())
#|    e["added_date"] = today if filled_date else it["added_date"]
#|    e["requires_auth"] = it["requires_auth"] if isinstance(it.get("requires_auth"), bool) else False
#|    if isinstance(it.get("content_type"), str) and it["content_type"].strip():
#|        e["content_type"] = it["content_type"]
#|    if isinstance(it.get("files"), list) and it["files"]:
#|        e["files"] = it["files"]
#|    entry = {k: e[k] for k in ORDER if k in e}
#|    info = {"raw_id": raw_id, "how": how, "title_tid": title_tid, "filled_date": filled_date, "guessed": guessed,
#|            "nosize": "size_bytes" not in e, "my": raw_id.startswith(USER_PREFIX)}
#|    return entry, info
#|
#|
#|# --------------------------------------------------------------------------
#|# Main
#|# --------------------------------------------------------------------------
#|
#|def parse_args(argv):
#|    p = argparse.ArgumentParser(
#|        prog=TOOL_NAME + ".py",
#|        description="Split a local add-on list (user_dlc_sources.json or local_catalog/Artemis360/dlc.json) into "
#|                    "entries_dlc/<TITLE ID>/<id>.json files for build_dlc.bat.",
#|        epilog="Created by %s." % CREATOR)
#|    p.add_argument("--input", metavar="FILE",
#|                   help="the add-on list to read (default: user_dlc_sources.json, else local_catalog/Artemis360/dlc.json)")
#|    p.add_argument("--output-dir", metavar="DIR", help="where the entry files go (default: entries_dlc)")
#|    p.add_argument("--only-my", action="store_true", help="only add-ons whose id starts with \"my-\"")
#|    p.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
#|    p.add_argument("--force", action="store_true", help="overwrite entries_dlc files that already exist")
#|    p.add_argument("--include-published", action="store_true",
#|                   help="also write add-ons whose link is already in the folder's own dlc.json")
#|    p.add_argument("--quiet", action="store_true", help="print only the summary")
#|    p.add_argument("--version", action="version", version="%s %s (by %s)" % (TOOL_NAME, TOOL_VERSION, CREATOR))
#|    return p.parse_args(argv)
#|
#|
#|def main(argv=None):
#|    for stream in (sys.stdout, sys.stderr):
#|        if hasattr(stream, "reconfigure"):
#|            stream.reconfigure(errors="replace")
#|    args = parse_args(argv)
#|    root = find_repo_root()
#|    today = datetime.date.today().isoformat()
#|
#|    say("Artemis 360 - split add-ons (DLC) into entries_dlc %s (by %s)" % (TOOL_VERSION, CREATOR))
#|    say()
#|
#|    # ---- input -----------------------------------------------------------
#|    if args.input:
#|        in_path = Path(args.input)
#|        if not in_path.is_file():
#|            say("ERROR: can't find %s" % in_path)
#|            return 2
#|    else:
#|        tried, in_path = [], None
#|        bases = [root] + ([Path.cwd()] if Path.cwd().resolve() != root.resolve() else [])
#|        for base in bases:
#|            for rel in DEFAULT_INPUTS:
#|                cand = base / rel
#|                tried.append(cand)
#|                if cand.is_file():
#|                    in_path = cand
#|                    break
#|            if in_path:
#|                break
#|        if in_path is None:
#|            say("ERROR: no add-on list found. Looked for:")
#|            for cand in tried:
#|                say("  " + str(cand))
#|            say("Run import_dlc.bat (user_dlc_sources.json) or build_local.bat first, or pass --input <file>.")
#|            return 2
#|    out_dir = Path(args.output_dir) if args.output_dir else root / DEFAULT_OUTPUT
#|    try:
#|        with open(str(in_path), "r", encoding="utf-8-sig") as f:
#|            doc = json.load(f)
#|    except ValueError as exc:
#|        say("ERROR: %s isn't valid JSON (%s)" % (in_path, exc))
#|        return 2
#|    except OSError as exc:
#|        say("ERROR: can't read %s (%s)" % (in_path, exc))
#|        return 2
#|    rows = read_items(doc)
#|    if rows is None:
#|        say("ERROR: %s has neither a \"titles\" object (artemis.dlc/1) nor an \"items\" list" % in_path)
#|        return 2
#|    form = "sparse artemis.dlc/1" if isinstance(doc, dict) and "titles" in doc else "flat item list"
#|    say("Input:  %s (%s, %s)" % (show_path(in_path, root), form, plural(len(rows), "add-on")))
#|    say("Output: %s%s" % (show_path(out_dir, root), os.sep))
#|    flags = [f for f, on in (("--only-my", args.only_my), ("--force", args.force), ("--dry-run", args.dry_run),
#|                             ("--include-published", args.include_published)) if on]
#|    if flags:
#|        say("Options: " + " ".join(flags))
#|    say()
#|
#|    # ---- build -----------------------------------------------------------
#|    pub = set() if args.include_published else published_links(root)
#|    ex_ids, ex_links = index_existing(out_dir)
#|    taken = set(ex_ids)                       # casefolded ids already used (files on disk + this run)
#|    seen_links = {}
#|    per_tid = {}                              # tid -> {"game": ..., "counts": {...}}
#|    created, overwritten, unchanged, renamed = [], [], [], []
#|    skip_exists, skip_samelink, skip_pub, skip_dup, skip_notmy, bad, failed = [], [], [], [], [], [], []
#|    notes = {"filled_date": 0, "guessed": 0, "nosize": 0, "mismatch": []}
#|
#|    def count(tid, game, what):
#|        t = per_tid.setdefault(tid, {"game": game, "counts": {}})
#|        if game and not t["game"]:
#|            t["game"] = game
#|        t["counts"][what] = t["counts"].get(what, 0) + 1
#|
#|    for gtid, ggame, it, where in rows:
#|        if not isinstance(it, dict):
#|            bad.append((where, "not a JSON object"))
#|            continue
#|        raw_id = it.get("id").strip() if isinstance(it.get("id"), str) else ""
#|        if args.only_my and not raw_id.startswith(USER_PREFIX):
#|            skip_notmy.append(raw_id or where)
#|            continue
#|        entry, info = build_entry(gtid, ggame, it, today)
#|        if entry is None:
#|            bad.append(("%s (%s)" % (raw_id, where) if raw_id else where, info))
#|            continue
#|        tid, game = entry["title_id"], entry.get("game_title", "")
#|        link = canon_url(entry["archive_url"])
#|        if info["title_tid"] and info["title_tid"] != tid:
#|            notes["mismatch"].append("%s: its title ends in %s, its group is %s - the group's is used" % (entry["id"], info["title_tid"], tid))
#|        if link in pub:
#|            skip_pub.append(entry)
#|            count(tid, game, "in dlc.json")
#|            continue
#|        if link in seen_links:
#|            skip_dup.append((entry, seen_links[link]))
#|            count(tid, game, "duplicate")
#|            continue
#|        seen_links[link] = entry
#|        target = out_dir / tid / (entry["id"] + ".json")
#|
#|        def is_target(p):
#|            return p.parent.resolve() == target.parent.resolve() and p.name.casefold() == target.name.casefold()
#|        old = None                                # the file this add-on would replace: it already has this link
#|        old_link_file = ex_links.get(link)
#|        if old_link_file is not None:
#|            if not is_target(old_link_file):
#|                skip_samelink.append((entry, old_link_file))
#|                count(tid, game, "same link elsewhere")
#|                continue
#|            old = old_link_file
#|        key = entry["id"].casefold()
#|        if old is None and (key in taken or target.exists()):
#|            # the id is another add-on's (a different link, or one written earlier in this run): keep both
#|            new_id = with_suffix(entry["id"], entry["archive_url"], taken)
#|            renamed.append((entry["id"], new_id))
#|            entry["id"] = new_id
#|            key = new_id.casefold()
#|            target = out_dir / tid / (new_id + ".json")
#|        taken.add(key)
#|        same_slot = old is not None
#|        data = entry_bytes(entry)
#|        if same_slot:
#|            target = old
#|            if not args.force:
#|                skip_exists.append((entry, old))
#|                count(tid, game, "exists")
#|                continue
#|            try:
#|                with open(str(old), "rb") as f:
#|                    if f.read() == data:
#|                        unchanged.append((entry, old))
#|                        count(tid, game, "unchanged")
#|                        continue
#|            except OSError:
#|                pass
#|        if not args.dry_run:
#|            try:
#|                target.parent.mkdir(parents=True, exist_ok=True)
#|                write_atomic(target, data)
#|            except OSError as exc:
#|                failed.append((entry, str(exc)))
#|                count(tid, game, "failed")
#|                continue
#|        (overwritten if same_slot else created).append((entry, target, info))
#|        count(tid, game, "overwritten" if same_slot else "created")
#|        notes["filled_date"] += info["filled_date"]
#|        notes["guessed"] += info["guessed"]
#|        notes["nosize"] += info["nosize"]
#|
#|    # ---- per-item lines --------------------------------------------------
#|    if not args.quiet:
#|        would = "would " if args.dry_run else ""
#|
#|        def line(tag, text):
#|            say("  %-15s %s" % (tag, text))
#|        for entry, target, info in created:
#|            line(would + "create", "%s   %s" % (show_path(target, out_dir), entry["title"]))
#|        for entry, target, info in overwritten:
#|            line(would + "overwrite", show_path(target, out_dir))
#|        for entry, old in unchanged:
#|            line("unchanged", show_path(old, out_dir))
#|        for entry, old in skip_exists:
#|            line("exists", show_path(old, out_dir))
#|        for entry, old in skip_samelink:
#|            line("same link", "%s (already in %s)" % (entry["id"], show_path(old, root)))
#|        for entry in skip_pub:
#|            line("in dlc.json", "%s (the published dlc.json has this link)" % entry["id"])
#|        for entry, first in skip_dup:
#|            line("duplicate", "%s (same link as %s)" % (entry["id"], first["id"]))
#|        for old_id, new_id in renamed:
#|            line("renamed", "%s -> %s (another add-on has that id)" % (old_id, new_id))
#|        for where, why in bad:
#|            line("bad", "%s: %s" % (where, why))
#|        for entry, why in failed:
#|            line("FAILED", "%s: %s" % (entry["id"], why))
#|        say()
#|
#|    # ---- summary ---------------------------------------------------------
#|    say("=" * 64)
#|    say("Summary%s" % (" (DRY RUN - nothing was written)" if args.dry_run else ""))
#|    say("=" * 64)
#|    say("  Title IDs:     %s" % format(len(per_tid), ","))
#|    for tid in sorted(per_tid)[:40]:
#|        t = per_tid[tid]
#|        c = ", ".join("%d %s" % (n, w) for w, n in sorted(t["counts"].items(), key=lambda kv: (kv[0] != "created", kv[0])))
#|        say("    %s  %-36s %s" % (tid, (t["game"] or "-")[:36], c))
#|    if len(per_tid) > 40:
#|        say("    ... and %d more" % (len(per_tid) - 40))
#|    say("  Created:       %s" % format(len(created), ","))
#|    if args.force or overwritten or unchanged:
#|        say("  Overwritten:   %s" % format(len(overwritten), ","))
#|        say("  Unchanged:     %s" % format(len(unchanged), ","))
#|    skipped = len(skip_exists) + len(skip_samelink) + len(skip_pub) + len(skip_dup) + len(skip_notmy) + len(bad)
#|    say("  Skipped:       %s" % format(skipped, ","))
#|    for n, text in ((len(skip_exists), "already in %s (--force overwrites)" % show_path(out_dir, root)),
#|                    (len(skip_samelink), "whose link another entries_dlc file already has"),
#|                    (len(skip_pub), "already in the folder's dlc.json (--include-published writes them)"),
#|                    (len(skip_dup), "listed twice in the input"),
#|                    (len(skip_notmy), "not \"my-\" (--only-my)"),
#|                    (len(bad), "bad (no http(s) link or no title ID)")):
#|        if n:
#|            say("                   %s %s" % (format(n, ","), text))
#|    if renamed:
#|        say("  Renamed:       %s (another add-on had the id: a short suffix was added)" % format(len(renamed), ","))
#|    if failed:
#|        say("  FAILED:        %s (see the lines above)" % format(len(failed), ","))
#|    extra = []
#|    if notes["filled_date"]:
#|        extra.append("%d had no added_date (set to %s)" % (notes["filled_date"], today))
#|    if notes["guessed"]:
#|        extra.append("%d had no package_type (taken from the link)" % notes["guessed"])
#|    if notes["nosize"]:
#|        extra.append("%d without size_bytes" % notes["nosize"])
#|    extra += notes["mismatch"][:5]
#|    if extra:
#|        say("  Notes:")
#|        for text in extra:
#|            say("    - " + text)
#|    say()
#|    if args.dry_run:
#|        say("Dry run: run again without --dry-run to write the files.")
#|    elif created or overwritten:
#|        say("Next: build.bat if your catalog changed, then build_dlc.bat - it reads entries_dlc\\ into the folder's dlc.json.")
#|    else:
#|        say("Nothing new was written.")
#|    return 1 if failed else 0
#|
#|
#|if __name__ == "__main__":
#|    try:
#|        sys.exit(main())
#|    except KeyboardInterrupt:
#|        print("\nStopped.")
#|        sys.exit(130)
#|    except BrokenPipeError:
#|        sys.exit(1)
#@end split_dlc_to_entries.py
