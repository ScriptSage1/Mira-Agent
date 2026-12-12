"""Run from anywhere: python docs/readme/make_art.py. Builds the README artwork for Mira-Agent: banner.svg, divider.svg and icon-*.svg (pixel art)."""
import base64
import io
import random
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]  # repository root
BRAND = ROOT / "frontend" / "public" / "brand"
OUT = ROOT / "docs" / "readme"
OUT.mkdir(parents=True, exist_ok=True)

PLUM, PLUM2, TEAL, CREAM, ORANGE = "#3a1233", "#5a2450", "#1fbdb5", "#fbf6f1", "#fdc254"
GREEN, AMBER, INK, PEACH = "#1a8c45", "#d98505", "#2b3a67", "#ffb38a"
FONT = "'Courier New', Consolas, monospace"


def png_uri(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def rect(x, y, w, h, fill, extra=""):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}"{extra}/>'


# ---------------------------------------------------------------- banner
W, H, P = 960, 320, 8
rng = random.Random(7)
parts: list[str] = []

# Sky: colour bands with a dithered seam between each pair.
bands = ["#0b6f74", "#0e8a8c", "#13a3a2", "#1fbdb5", "#56cdc1", "#93dfd2"]
rows = H // P
band_h = rows / len(bands)
for r in range(rows):
    b = min(int(r / band_h), len(bands) - 1)
    parts.append(rect(0, r * P, W, P, bands[b]))
    pos = r / band_h - b
    if b + 1 < len(bands) and pos > 0.7:  # checker pixels of the next band near the seam
        nxt = bands[b + 1]
        step = 2 if pos > 0.85 else 4
        for c in range((r % 2), W // P, step):
            parts.append(rect(c * P, r * P, P, P, nxt))

# Pixel clouds.
CLOUD = ["....XXXX......",
         "..XXXXXXXX.XX.",
         ".XXXXXXXXXXXXX",
         "XXXXXXXXXXXXXX",
         ".SSSSSSSSSSSS."]
def cloud(cx, cy, scale=P):
    out = []
    for j, line in enumerate(CLOUD):
        for i, ch in enumerate(line):
            if ch != ".":
                out.append(rect(cx + i * scale, cy + j * scale, scale, scale, CREAM if ch == "X" else "#cfeee8"))
    return out
for cx, cy in [(24, 16), (424, 40), (888, 16), (512, 232)]:
    parts += cloud(cx, cy)

# Skyline: two seeded layers, lit windows twinkle.
def skyline(seed, base, color, hmin, hmax, lit):
    r = random.Random(seed)
    out, x = [], 0
    while x < W:
        bw = r.choice([4, 5, 6, 7]) * P
        bh = r.randint(hmin, hmax) * P
        out.append(rect(x, H - bh - base, bw, bh + base, color))
        if lit:
            for wy in range(H - bh - base + P, H - P, 2 * P):
                for wx in range(x + P, x + bw - P, 2 * P):
                    if r.random() < 0.12:
                        cls = ' class="tw" style="animation-delay:%.1fs"' % (r.random() * 3)
                        out.append(rect(wx, wy, P, P, PEACH, cls))
        x += bw
    return out
parts += skyline(3, 0, PLUM2, 3, 7, False)
parts += skyline(11, 0, PLUM, 1, 4, True)

# Logo in a rounded teal frame with a plum ring, then the wordmark and tagline.
logo = Image.open(BRAND / "mira-logo-256.png").convert("RGBA")
word = Image.open(BRAND / "mira-wordmark.png").convert("RGBA")
wh = 104  # 2x the display height, for sharp text on high-density screens
word = word.resize((round(word.width * wh / word.height), wh), Image.LANCZOS)
parts.append(f'<rect x="36" y="52" width="136" height="136" rx="22" fill="{PLUM}"/>')
parts.append(f'<rect x="42" y="58" width="124" height="124" rx="18" fill="{TEAL}"/>')
parts.append(f'<clipPath id="lc"><rect x="42" y="58" width="124" height="124" rx="18"/></clipPath>')
parts.append(f'<image href="{png_uri(logo)}" x="42" y="58" width="124" height="124" clip-path="url(#lc)" preserveAspectRatio="xMidYMid meet"/>')
ww = round(word.width / 2)
parts.append(f'<image href="{png_uri(word)}" x="190" y="66" width="{ww}" height="52"/>')
tag = [("Marks answer sheets against your rubric", 152), ("and shows the evidence on the page.", 176)]
for text, y in tag:
    parts.append(f'<text x="192" y="{y + 1}" font-family="{FONT}" font-size="15" font-weight="700" fill="{PLUM}" fill-opacity="0.45">{text}</text>')
    parts.append(f'<text x="191" y="{y}" font-family="{FONT}" font-size="15" font-weight="700" fill="{CREAM}">{text}</text>')
x = 191
for chip in ["rubric-bound", "evidence boxes", "teacher approves"]:
    w = round(len(chip) * 7.3) + 16
    parts.append(rect(x, 194, w, 24, PLUM))
    parts.append(rect(x + 2, 196, w - 4, 20, PLUM2))
    parts.append(f'<text x="{x + 8}" y="210" font-family="{FONT}" font-size="12" font-weight="700" fill="{ORANGE}">{chip}</text>')
    x += w + 6

# Mini answer sheet with boxes and notes that appear in turn (10 s loop).
cx, cy, cw, ch = 568, 30, 220, 236
parts.append(rect(cx + 8, cy + 8, cw, ch, PLUM, ' fill-opacity="0.55"'))
parts.append(rect(cx - 4, cy - 4, cw + 8, ch + 8, PLUM))
parts.append(rect(cx, cy, cw, ch, CREAM))
for ly in range(cy + 40, cy + ch - 8, 22):
    parts.append(rect(cx + 8, ly, cw - 16, 2, "#ddd2e2"))
parts.append(rect(cx + 30, cy + 8, 2, ch - 16, "#f0a7b5"))
parts.append(f'<text x="{cx + 38}" y="{cy + 24}" font-family="{FONT}" font-size="13" font-weight="700" fill="{INK}">Q1 a)</text>')
hand = random.Random(5)
def scribble(y, x0, x1):
    out, x = [], x0
    while x < x1 - 8:
        wlen = hand.randint(3, 8) * 4
        wlen = min(wlen, x1 - x)
        out.append(rect(x, y + 6, wlen, 4, INK))
        for k in range(x, x + wlen - 4, 8):
            if hand.random() < 0.35:
                out.append(rect(k, y + 2 if hand.random() < 0.6 else y + 10, 4, 4, INK))
        x += wlen + hand.choice([8, 12])
    return out
lines_y = [cy + 26 + 22 * i for i in range(9)]
for i, ly in enumerate(lines_y):
    if i == 0:
        parts += scribble(ly, cx + 92, cx + cw - 20)
    elif i in (3, 6):
        continue
    else:
        parts += scribble(ly, cx + 38, cx + cw - 16 - hand.randint(0, 50))

# Reading sweep: a translucent bar moves down the sheet at the start.
parts.append(f'<rect class="sweep" x="{cx}" y="{cy}" width="{cw}" height="10" fill="{TEAL}" fill-opacity="0.35"/>')

boxes = [  # (first line, last line, colour, note title, note text, start %)
    (1, 2, GREEN, "Q1a  1/1", "Defined clearly.", 18),
    (4, 5, AMBER, "Q1b  1.5/2", "One level missing.", 40),
    (7, 8, GREEN, "Q2  3/3", "V(G) = 2, correct.", 62),
]
style = [
    "svg{shape-rendering:crispEdges}",
    ".tw{animation:tw 3s steps(1) infinite}@keyframes tw{0%,100%{opacity:.25}50%{opacity:1}}",
    f".sweep{{animation:sweep 10s steps(22) infinite}}@keyframes sweep{{0%{{transform:translateY(0);opacity:1}}15%{{transform:translateY({ch - 10}px);opacity:1}}15.01%,100%{{opacity:0}}}}",
]
for n, (a, b, color, title, text, start) in enumerate(boxes):
    y0, y1 = lines_y[a] - 2, lines_y[b] + 18
    style.append(f".s{n}{{animation:s{n} 10s steps(1) infinite}}@keyframes s{n}{{0%,{start}%{{opacity:0}}{start + 0.01}%,93%{{opacity:1}}93.01%,100%{{opacity:0}}}}")
    g = [f'<g class="s{n}">',
         f'<rect x="{cx + 34}" y="{y0}" width="{cw - 46}" height="{y1 - y0}" rx="3" fill="none" stroke="{color}" stroke-width="5"/>',
         rect(cx + cw + 14, y0, 140, 40, "#ffffff"), rect(cx + cw + 14, y0, 5, 40, color),
         f'<text x="{cx + cw + 25}" y="{y0 + 15}" font-family="{FONT}" font-size="12" font-weight="700" fill="{color}">{title}</text>',
         f'<text x="{cx + cw + 25}" y="{y0 + 31}" font-family="{FONT}" font-size="11" fill="#3d3640">{text}</text>',
         "</g>"]
    parts += g
style.append(".sc{animation:sc 10s steps(1) infinite}@keyframes sc{0%,80%{opacity:0}80.01%,93%{opacity:1}93.01%,100%{opacity:0}}")
parts += [f'<g class="sc">', rect(cx + cw - 82, cy + 6, 74, 26, PLUM), rect(cx + cw - 80, cy + 8, 70, 22, "#7a2c6e"),
          f'<text x="{cx + cw - 72}" y="{cy + 24}" font-family="{FONT}" font-size="14" font-weight="700" fill="{CREAM}">39/45</text>', "</g>"]

label = "Mira-Agent: marks answer sheets against your rubric and shows the evidence on the page"
banner = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{label}">'
          f"<title>{label}</title><style>{''.join(style)}</style>" + "".join(parts) + "</svg>")
(OUT / "banner.svg").write_text(banner, encoding="utf-8")

# ---------------------------------------------------------------- divider
d = []
for i, xx in enumerate(range(0, 960, 12)):
    t = 1 - abs(xx + 2 - 480) / 480
    d.append(rect(xx, 8, 4, 4, TEAL, f' fill-opacity="{0.12 + 0.75 * t ** 2:.2f}"'))
d += [rect(476, 4, 8, 4, PLUM), rect(472, 8, 16, 4, PLUM), rect(476, 12, 8, 4, PLUM), rect(478, 8, 4, 4, ORANGE)]
(OUT / "divider.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 20" width="960" height="20" aria-hidden="true">'
                                 "<style>svg{shape-rendering:crispEdges}</style>" + "".join(d) + "</svg>", encoding="utf-8")

# ---------------------------------------------------------------- icons (16x16 grids, 4 px cells)
PAL = {"c": CREAM, "i": TEAL, "a": TEAL, "g": "#3ccf73", "o": ORANGE, "m": AMBER}
ICONS = {
    "evidence": ["................", "..ccccccccccc...", "..c.........cc..", "..c.iiii.....c..", "..c...........c.",
                 "..c.gggggggggc..", "..c.g.iiii..gc..", "..c.g.iii...gc..", "..c.gggggggggc..", "..c...........c.",
                 "..c.iiiii....c..", "..c...........c.", "..c.iii......c..", "..c...........c.", "..ccccccccccccc.", "................"],
    "rubric": ["................", ".......g........", "..cc..g..ccccccc", "..c.cg..........", "..cg.c..........",
               "..cccc..ccccc...", "................", ".......g........", "..cc..g..ccccccc", "..c.cg..........",
               "..cg.c..........", "..cccc..cccc....", "................", "..cccc...ccccccc", "..c..c..........", "..cccc...ccccc.."],
    "approve": ["................", ".....aaaaaa.....", "...aa......aa...", "..a..........a..", ".a............a.",
                ".a..........g.a.", "a..........gg..a", "a.........gg...a", "a..g.....gg....a", "a..gg...gg.....a",
                ".a..gg.gg.....a.", ".a...ggg......a.", "..a...g......a..", "...aa......aa...", ".....aaaaaa.....", "................"],
    "handwriting": ["................", "............oo..", "...........oooo.", "..........oooo..", ".........cooo...",
                    "........ccco....", ".......ccc......", "......ccc.......", ".....ccc........", "....ccc.........",
                    "...aac..........", "...aa...........", "..a.............", "................", ".i.ii.iii.ii.ii.", "................"],
    "private": ["................", "................", ".....cccccc.....", "....c......c....", "....c......c....",
                "....c......c....", "..oooooooooooo..", "..oooooooooooo..", "..oooooccooooo..", "..oooooccooooo..",
                "..ooooooccoooo..", "..ooooooccoooo..", "..oooooooooooo..", "..oooooooooooo..", "................", "................"],
    "claude": ["................", ".......o........", ".......o........", "......ooo.......", "......ooo.......",
               ".ooooooooooooo..", "...ooooooooo....", "......ooo.......", "......ooo.......", ".......o.....a..",
               ".......o....aaa.", ".............a..", "..a.............", ".aaa............", "..a.............", "................"],
}
for name, grid in ICONS.items():
    assert len(grid) == 16 and all(len(r) == 16 for r in grid), name
    paths: dict[str, list[str]] = {}
    for y, line in enumerate(grid):
        for x, chx in enumerate(line):
            if chx != ".":
                paths.setdefault(PAL[chx], []).append(f"M{x * 4} {y * 4}h4v4h-4z")
    body = "".join(f'<path d="{"".join(v)}" fill="{k}"/>' for k, v in paths.items())
    (OUT / f"icon-{name}.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -4 72 72" width="72" height="72" aria-hidden="true">'
        "<style>svg{shape-rendering:crispEdges}</style>"
        f'<rect x="-4" y="-4" width="72" height="72" rx="10" fill="{PLUM}"/>{body}</svg>', encoding="utf-8")

for f in sorted(OUT.iterdir()):
    print(f.name, f.stat().st_size)
