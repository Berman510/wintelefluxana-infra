"""Capture the released install wizard's screens for the website (local tool, Windows only; not run in CI).

Runs the wizard function of a release (wizard-harness.ps1) in a hidden pseudo-console (ConPTY), presses the keys
a first local install would, and renders each question as a PNG plus a WebP (quality 90) copy. The text and
colours are what the wizard wrote; only the font rendering is ours (Consolas, the Windows console palette).
The last step chooses Cancel, so nothing is installed. Review every image, then record it in
security/reviewed-images.json. See README.md.

usage: python capture.py OUT_DIR RELEASE_SRC_DIR
"""
import sys, time, json
from pathlib import Path
import pyte
from PIL import Image, ImageDraw, ImageFont
from winpty import PtyProcess

COLS, ROWS = 96, 90       # one console width for every image, so they all scale alike on the page
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
SRC = sys.argv[2]
# [image name, keys pressed before the capture, title of the question to crop from (None: whole screen)]
STEPS = json.loads(sys.argv[3]) if len(sys.argv) > 3 else [
    ["wizard-local", [], None],          # 1.12.1 and later: "Install InfluxDB + Grafana on this PC" is first and preselected
    ["wizard-history", ["enter", "enter"], "Local InfluxDB + Grafana"],
    ["wizard-signin", ["enter"], "Signing in to Grafana"],
    ["wizard-options", ["enter"], "Options"],
    ["wizard-case", ["enter"], "Case display dashboard"],
    ["wizard-ready", ["enter"], "Summary"],
    ["wizard-cancelled", ["down", "down", "enter"], "Ready"],
]

# Windows console (Campbell) palette
PAL = {"black": "#0C0C0C", "red": "#C50F1F", "green": "#13A10E", "brown": "#C19C00", "yellow": "#C19C00",
       "blue": "#0037DA", "magenta": "#881798", "cyan": "#3A96DD", "white": "#CCCCCC",
       "brightblack": "#767676", "brightred": "#E74856", "brightgreen": "#16C60C", "brightyellow": "#F9F1A5",
       "brightblue": "#3B78FF", "brightmagenta": "#B4009E", "brightcyan": "#61D6D6", "brightwhite": "#F2F2F2"}
FG, BG = PAL["white"], PAL["black"]
font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 17)
CW = font.getbbox("M")[2]; CH = 21

def col(c, default):
    if c == "default": return default
    if c in PAL: return PAL[c]
    if len(c) == 6: return "#" + c
    return default

screen = pyte.Screen(COLS, ROWS); stream = pyte.Stream(screen)
proc = PtyProcess.spawn(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                         str(Path(__file__).with_name("wizard-harness.ps1")), "-Src", SRC], dimensions=(ROWS, COLS))

import threading, queue
chunks = queue.Queue()

def reader():
    while True:
        try:
            data = proc.read(65536)
        except EOFError:
            chunks.put(None); return
        if data:
            chunks.put(data)

threading.Thread(target=reader, daemon=True).start()

def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            data = chunks.get(timeout=0.05)
        except queue.Empty:
            continue
        if data is None:
            return
        stream.feed(data)

def row_text(y):
    return "".join(screen.buffer[y][x].data for x in range(COLS)).rstrip()

def render(name, title=None):
    used = max((y for y in range(ROWS) if row_text(y).strip()), default=0) + 1
    top = 0
    if title:
        hits = [y for y in range(used) if row_text(y).strip().startswith(title)]
        top = hits[-1] if hits else 0
    width = COLS
    img = Image.new("RGB", (width * CW + 32, (used - top) * CH + 32), BG)
    d = ImageDraw.Draw(img)
    for y in range(top, used):
        for x in range(width):
            ch = screen.buffer[y][x]
            fg, bg = col(ch.fg, FG), col(ch.bg, BG)
            if ch.reverse: fg, bg = bg, fg
            if bg != BG: d.rectangle([16 + x * CW, 16 + (y - top) * CH, 16 + (x + 1) * CW, 16 + (y - top + 1) * CH], fill=bg)
            if ch.data.strip(): d.text((16 + x * CW, 16 + (y - top) * CH), ch.data, font=font, fill=fg)
    img.save(OUT / f"{name}.png", optimize=True)
    img.save(OUT / f"{name}.webp", quality=90, method=6)
    text = "\n".join(row_text(y) for y in range(top, used))
    (OUT / f"{name}.txt").write_text(text, encoding="utf-8")

KEYS = {"down": "\x1b[B", "up": "\x1b[A", "enter": "\r", "space": " ", "esc": "\x1b"}
pump(8)
for name, keys, title in STEPS:
    for k in keys:
        proc.write(KEYS.get(k, k)); pump(0.6)
    pump(1.5)
    render(name, title)
pump(3)
render("zz-final")
alive = proc.isalive()
print("alive" if alive else "exited")
if alive:
    proc.terminate(force=True)
