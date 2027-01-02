#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Artemis 360 Builder 1.1 - every Artemis360-Catalog tool in one window, BadBuilder style.
Created by V£XNØIR.

Double-click "Artemis360 Builder.bat" (or run: py artemis_builder.py). Arrow keys and Enter
pick, Esc goes back. Each menu item runs the same Python script, with the same arguments,
that its old .bat file ran, so the catalog comes out exactly the same - only starting
things changed. The options the .bat files took on a command line are switches on each
item's own screen; the menu remembers them in .builder_prefs.json (never the GitHub token).

Keys on a tool's screen: O opens its folder, P pastes links from the clipboard (tools that
read links). After a run: L opens the full log in Notepad, O opens the folder.
Quick workflows (top of the menu) runs the usual jobs in one go.

Command line (no menu, no saved options - it works exactly like the .bat files did):
  py artemis_builder.py --list                  every task name
  py artemis_builder.py <task> [options]        run one task; the options go to its script
  py artemis_builder.py build --unity-covers retail
  py artemis_builder.py build_local --out .     (the old .bat names work too)
  py artemis_builder.py "D:\Games\Halo 3"       a dragged folder or file: title ID lookup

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
import tempfile
import textwrap
import threading
import subprocess
import importlib.util

VERSION = "1.1"
CREATOR = "V£XNØIR"
REPO = "github.com/VEXN0IR/Artemis360-Catalog"
IS_WIN = os.name == "nt"
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable or ("python" if IS_WIN else "python3")
PREFS_FILE = ".builder_prefs.json"
REFRESH_SECS = 2.0            # menus re-count their badges and checks this often while they wait


def _find_root():
    for d in (HERE, os.getcwd()):
        if os.path.isfile(os.path.join(d, "build_catalog.py")):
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
        segs += [("Catalog ", "dim"), (_num(v["items"]) + " items", "white", True)]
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
    w = []
    missing = [s for s in SCRIPTS if not os.path.isfile(rp(s))]
    if missing:
        w.append("Can't find " + ", ".join(missing) + " in " + ROOT + ". Keep this file in the Artemis360-Catalog folder.")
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
                head = [compact_header(w), ""] if header else []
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

SCRIPTS = ["build_catalog.py", "build_dlc_catalog.py", "build_ia_catalog.py", "sync_releases.py",
           "import_sources.py", "import_dlc.py", "import_missing.py",
           os.path.join("tools", "import_and_split.py"), os.path.join("tools", "split_catalog_to_entries.py"),
           os.path.join("tools", "split_dlc_to_entries.py")]

OLD_BATS = ["build.bat", "build_dlc.bat", "build_ia.bat", "build_local.bat", "import_and_split.bat",
            "import_dlc.bat", "import_missing.bat", "import_sources.bat", "pull_all_tus.bat", "pull_titles.bat",
            "pull_tus.bat", "split_dlc_entries.bat", "split_entries.bat", "sync_github.bat", "sync_releases.bat",
            "title_id.bat"]
OLD_DIR = "old_bats"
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
    for a in argv:
        if a == PY:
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
    return run.step("Build catalog", [PY, "build_catalog.py", "live", "."] + run.args(key), key="build")


def do_checklist(run, build_rc=None):
    argv = [PY, "sync_releases.py", "--checklist"]
    if build_rc is not None:
        argv += ["--build-result", str(build_rc)]
    return run.step("Readiness checklist", argv, key="checklist")


def dlc_argv(extra):
    argv = [PY, "build_dlc_catalog.py", "--base-catalog", "catalog.json", "--source", "dlc_staging"]
    if os.path.isdir(rp("entries_dlc")):
        argv += ["--entries", "entries_dlc"]
    argv += ["--output", "dlc.json", "--base-url",
             "https://github.com/VEXN0IR/Artemis360-Catalog/releases/download/dlc", "--flat"]
    return argv + extra


def cookies_path():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, "Artemis360", "cookies.txt")


def ia_argv(extra):
    argv = [PY, "build_ia_catalog.py", "-o", "ia", "--list", "ia_uploads.txt", "--version-file", "version.txt"]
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
    argv = [PY, "sync_releases.py"] + (["--github"] if github else []) + run.args()
    s = run.step("Sync GitHub releases" if github else "Sync releases folder", argv, run.env())
    if run.stopped:
        return skipped_rest(run, s, "Build catalog and the checklist")
    b = do_build(run, "build")
    do_checklist(run, b)
    return b


def run_checklist(run):
    return run.step("Readiness checklist", [PY, "sync_releases.py", "--checklist"] + run.args())


def run_build_dlc(run):
    os.makedirs(rp("dlc_staging"), exist_ok=True)
    return run.step("Build DLC catalog", dlc_argv(run.args()))


def run_build_ia(run):
    return run.step("Build Internet Archive catalog", ia_argv(run.args()))


def run_import(run):
    return run.step("Import my links", [PY, "import_sources.py"] + run.args())


def run_import_dlc(run):
    return run.step("Import my add-on links", [PY, "import_dlc.py"] + run.args())


def run_import_missing(run):
    return run.step("Hunt for missing downloads", [PY, "import_missing.py"] + run.args())


def run_build_local(run):
    return run.step("Build USB catalog", [PY, "build_catalog.py", "local", "."] + run.args())


def run_import_split(run):
    return run.step("Import links as entries", [PY, os.path.join("tools", "import_and_split.py")] + run.args())


def run_split(run):
    return run.step("Split my items", [PY, os.path.join("tools", "split_catalog_to_entries.py")] + run.args())


def run_split_dlc(run):
    return run.step("Split my add-ons", [PY, os.path.join("tools", "split_dlc_to_entries.py")] + run.args())


def run_pull_tus(run, everything=False):
    argv = [PY, "build_catalog.py", "pull-tus", "."] + (["--all"] if everything else []) + run.args()
    p = run.step("Every title update on XboxUnity" if everything else "Title updates", argv)
    if run.stopped:
        return skipped_rest(run, p, "Build catalog and the checklist")
    b = do_build(run, "build")
    do_checklist(run, b)
    return b


def run_pull_titles(run):
    return run.step("Game directory", [PY, "build_catalog.py", "pull-titles", "."] + run.args())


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
    return run.step("Title ID", [PY, "build_catalog.py", "title-id"] + paths)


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
    return run.step("Build USB catalog", [PY, "build_catalog.py", "local", "."] + run.args("build-local"),
                    key="build-local")


def run_flow_links(run):
    i = run.step("Import my links", [PY, "import_sources.py"] + run.args("import") + run.extra, key="import")
    if run.stopped:
        return skipped_rest(run, i, "Sync GitHub releases, Build catalog and the checklist")
    if i != 0:
        return i
    s = run.step("Sync GitHub releases", [PY, "sync_releases.py", "--github"] + run.args("sync-github"),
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
    if not os.path.isfile(rp("import_sources.py")):
        msgs.append(("warn", "import_sources.py is missing - this tool uses it."))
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
    for level, text in task.preflight(vals):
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
        "build": "build_catalog.py live .", "sync": "sync_releases.py", "sync-github": "sync_releases.py --github",
        "checklist": "sync_releases.py --checklist",
        "import": "import_sources.py", "import-dlc": "import_dlc.py", "import-missing": "import_missing.py",
        "build-local": "build_catalog.py local .", "import-split": "tools\\import_and_split.py",
        "split": "tools\\split_catalog_to_entries.py", "split-dlc": "tools\\split_dlc_to_entries.py",
        "pull-tus": "build_catalog.py pull-tus .", "pull-all-tus": "build_catalog.py pull-tus . --all",
        "pull-titles": "build_catalog.py pull-titles .", "title-id": "build_catalog.py title-id <what you drag in>",
    }
    if task.key == "build-dlc":
        return show_cmd(dlc_argv(a))
    if task.key == "build-ia":
        return show_cmd(ia_argv(a))
    if task.key in scripts:
        s = "py " + scripts[task.key] + ("" if not a else " " + show_cmd(a))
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
                  Item("Setup check", "setup", help="Python, Pillow, 7-Zip, git, GitHub token, archive.org cookies, "
                                                    "saved options"),
                  Item("Tidy up the old .bat files", "tidy", help="move the 16 old launchers into old_bats\\ (or put "
                       "them back)"),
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
        missing = [s for s in SCRIPTS if not os.path.isfile(rp(s))]
        rows.append((not missing, "Catalog scripts", "all %d found" % len(SCRIPTS) if not missing else
                     "missing: " + ", ".join(missing), ""))
        saved = saved_prefs()
        rows.append((True if saved else None, "Saved options",
                     "%s - %d tool%s" % (PREFS_FILE, len(saved), "" if len(saved) == 1 else "s") if saved else "none yet",
                     "never the GitHub token; kept out of git by .gitignore"))
        rows.append((True, "Folder", ROOT, ""))
        for ok, name, value, note in rows:
            mark = paint(" √ ", "ok", True) if ok else (paint(" × ", "bad", True) if ok is False else paint(" – ", "dim"))
            print(mark + paint("%-20s" % name, "white", True) + paint(value, "white" if ok else "dim"))
            if note:
                print(paint("    " + " " * 20 + note, "warn" if ok is False else "dim"))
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


def tidy_screen():
    while True:
        here = [b for b in OLD_BATS if os.path.isfile(rp(b))]
        kept = [b for b in OLD_BATS if os.path.isfile(rp(OLD_DIR, b))]
        clear_screen()
        print(compact_header(term_size()[0] - 1))
        print()
        print(rule("Tidy up the old .bat files"))
        width = term_size()[0] - 6
        if here:
            print(paint("  %d old launcher%s still in this folder:" % (len(here), "" if len(here) == 1 else "s"), "white"))
            for l in _wrap(", ".join(here), width):
                print(paint("    " + l, "dim"))
            print()
            for l in _wrap("Moving them into %s\\ leaves \"Artemis360 Builder.bat\" as the only thing to double-click. "
                           "They don't work from %s\\ (they look for the scripts next to themselves) - "
                           "\"Put them back\" returns them." % (OLD_DIR, OLD_DIR), width):
                print(paint("  " + l, "white"))
        else:
            print(paint("  No old launchers in this folder.", "white"))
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
            if not ask_yes_no("Move %d .bat file%s into %s\\?" % (len(here), "" if len(here) == 1 else "s", OLD_DIR),
                              default=True):
                continue
            os.makedirs(rp(OLD_DIR), exist_ok=True)
            done, bad = move_files(here, ROOT, rp(OLD_DIR))
            report_moves("Moved", done, bad)
            continue
        if val == "restore":
            done, bad = move_files(kept, rp(OLD_DIR), ROOT)
            report_moves("Put back", done, bad)
            try:
                os.rmdir(rp(OLD_DIR))
            except OSError:
                pass
            continue
        return


def move_files(names, src, dst):
    done, bad = [], []
    for n in names:
        s, d = os.path.join(src, n), os.path.join(dst, n)
        try:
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
    for l in _wrap("Every catalog tool in one window. Each menu item runs the same Python script, with the same "
                   "arguments, as its old .bat file, so the catalog comes out exactly the same.", w - 4):
        print(paint("  " + l, "white"))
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
    task = find_task(argv[0])
    if task is None and all(os.path.exists(a.strip('"')) for a in argv):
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
    drag = bool(argv) and find_task(argv[0]) is None and all(os.path.exists(a.strip('"')) for a in argv)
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
    finally:
        cursor(True)
        if T.vt:
            out("\x1b[0m")
    clear_screen()
    print(paint("  Artemis 360 Builder - see you next time.", "lilac") + paint("  (%s)" % CREATOR, "dim"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
