#!/usr/bin/env python3
"""Build disseny-funcional.svg (#183): the functional design on one 1920×1080 slide.

Columns are the stages of a tràmit (1–7) plus document ingest; rows are the user, the local
app (with the encrypted vault), the local privacy filter and the models behind the API.
Fonts (IBM Plex) and the motif geometry come from the CVC slide template; the fonts are
subset to the glyphs used and embedded, so the SVG renders the same everywhere.

    uv run --with fonttools --with brotli python design/figures/build_disseny_funcional.py \
        [--template ../slides_template]

Prints a warning for every text line wider than its box.
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import io
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

HERE = Path(__file__).parent
OUT = HERE / "disseny-funcional.svg"

# CVC palette (cvc/cvc.css)
RED, RED_DARK, CREAM = "#ff2a19", "#920000", "#fff5eb"
INK, INK_SOFT, INK_FAINT = "#383838", "#6e6e6e", "#a3a3a3"
BLACK, GREY_LIGHT, RULE, WHITE = "#131718", "#f6f4f4", "#e6e2e0", "#ffffff"

W, H = 1920, 1080
X0, COLW, GAP, IGAP = 76, 208, 18, 34  # first column, column width, gaps (IGAP before ingest)
PAD = 14
# rows
HEAD_Y, TIMELINE_Y = 30, 118
TRUST = (128, 640)
USER = (146, 300)
VAULT = (318, 392)
LOCAL = (440, 604)
FILTER = (654, 740)
API = (766, 1062)
CHIP = (800, 994)

FONT = "'IBM Plex Sans', Arial, sans-serif"
MONO = "'IBM Plex Mono', ui-monospace, monospace"

# ---------------------------------------------------------------- content
# One entry per column: header title lines, user card, local card, model chip.
# Model chip: list of (model, lines); None = no model in this stage.
STAGES = [
    dict(head=["Explica què", "necessites"],
         user=dict(bubble=True, lines=["«Vull demanar", "l'ajut per pagar", "el lloguer»"]),
         local=("Cerca de tràmits", ["al catàleg de la", "Generalitat, amb", "l'enllaç oficial"]),
         api=[("prelude-9b", ["entén la petició", "i proposa tràmits"])]),
    dict(head=["Tria el", "tràmit"],
         user=dict(lines=["Escull el tràmit", "entre les opcions"]),
         local=("Fitxa del tràmit", ["passos, requisits", "i formularis"]),
         api=None),
    dict(head=["Lectura del", "formulari"],
         user=dict(lines=["Obre el formulari", "(PDF o web)"]),
         local=("Camps detectats", ["etiqueta i tipus", "de cada camp,", "sense cap valor"]),
         api=[("prelude-9b", ["explica cada camp", "en llenguatge planer"])]),
    dict(head=["Emplenament", "automàtic"],
         user=dict(lines=["Revisa la llista", "i dona permís"]),
         local=("Omplert pel codi", ["valors del dipòsit,", "només als camps", "que has aprovat"]),
         api=[("prelude-9b", ["relaciona cada", "camp amb una clau", "del dipòsit"])]),
    dict(head=["Camps", "pendents"],
         user=dict(lines=["Escriu el que falta", "al panell de camps"]),
         local=("Al formulari", ["el valor mai", "passa pel xat"]),
         api=[("prelude-9b", ["et diu què falta", "i et guia"])]),
    dict(head=["Desa o", "envia"],
         user=dict(lines=["Descarrega o", "envia el tràmit"]),
         local=("Tràmit omplert", ["es pot guardar", "al dipòsit"]),
         api=None),
    dict(head=["Noves dades", "al dipòsit"],
         user=dict(lines=["Tria què vols", "conservar"]),
         local=("Desat xifrat", ["amb l'origen i la", "data de caducitat"]),
         api=[("catdecide-1", ["clau existent,", "nova o cal", "preguntar?"])]),
]
INGEST = dict(
    head=["Ingesta de", "documents"],
    user=dict(lines=["Puja un certificat", "o un document"]),
    local=("Valors restaurats", ["els marcadors es", "tornen a omplir", "aquí, en local"]),
    api=[("prelude-9b", ["què és cada marcador"]), ("catdecide-1", ["a quina clau va"])],
)

VAULT_TITLE = "Dipòsit xifrat"
VAULT_SUB = "Argon2id · AES-GCM · caducitats · registre d'accessos"
VAULT_REUSE = ["Es reutilitza en", "futurs tràmits"]
FILTER_TITLE = "Filtre de privacitat local"
FILTER_SUB = "model PII local + regles: noms, DNI, IBAN, telèfons…"
FILTER_TOKENS = "→  [NOM_1]  [DNI_1]"
FILTER_CLAIM = ["El model només veu camps, noms de claus i marcadors:", "mai les teves dades."]
LANES = [("USUARI", USER[0] - 12, USER[1] + 10), ("APP LOCAL", VAULT[0] - 10, TRUST[1]),
         ("MODELS AL NÚVOL", API[0], API[1])]
NO_MODEL = ["cap model:", "decideix l'usuari"]
LEGEND = [(RED, "dades personals: no surten del dispositiu"),
          (INK_SOFT, "metadades: camps, claus i marcadors")]


# ---------------------------------------------------------------- fonts and text
class Fonts:
    """Static instances of the template's variable fonts: measure text, then embed subsets."""

    FACES = {  # key: (file, wght, css family, css weight, css style)
        "r": ("IBMPlexSans-Var.ttf", 400, "IBM Plex Sans", 400, "normal"),
        "sb": ("IBMPlexSans-Var.ttf", 600, "IBM Plex Sans", 600, "normal"),
        "b": ("IBMPlexSans-Var.ttf", 700, "IBM Plex Sans", 700, "normal"),
        "i": ("IBMPlexSans-Italic-Var.ttf", 400, "IBM Plex Sans", 400, "italic"),
        "m": ("IBMPlexMono-Medium.ttf", None, "IBM Plex Mono", 500, "normal"),
    }

    def __init__(self, font_dir: Path):
        self.fonts: dict[str, TTFont] = {}
        self.used: dict[str, set[str]] = {k: set() for k in self.FACES}
        for key, (file, wght, *_rest) in self.FACES.items():
            f = TTFont(font_dir / file)
            if "fvar" in f:
                axes = {a.axisTag: a.defaultValue for a in f["fvar"].axes}
                axes["wght"] = wght
                f = instantiateVariableFont(f, axes)
            self.fonts[key] = f

    def width(self, key: str, text: str, size: float) -> float:
        f = self.fonts[key]
        cmap, hmtx, upem = f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm
        self.used[key].update(text)
        missing = [c for c in text if ord(c) not in cmap]
        if missing:
            print(f"WARN glyph missing in {key}: {missing!r}")
        return sum(hmtx[cmap[ord(c)]][0] for c in text if ord(c) in cmap) * size / upem

    def css(self) -> str:
        rules = []
        for key, (_file, _w, family, weight, style) in self.FACES.items():
            if not self.used[key]:
                continue
            f = self.fonts[key]
            opts = subset.Options()
            opts.flavor = "woff2"
            opts.layout_features = ["kern", "liga"]
            opts.name_IDs = ["*"]
            sub = subset.Subsetter(opts)
            sub.populate(text="".join(sorted(self.used[key])) + " ")
            sub.subset(f)
            buf = io.BytesIO()
            f.flavor = "woff2"
            f.save(buf)
            data = base64.b64encode(buf.getvalue()).decode()
            rules.append(f"@font-face{{font-family:'{family}';font-weight:{weight};font-style:{style};"
                         f"src:url(data:font/woff2;base64,{data}) format('woff2');}}")
        return "\n".join(rules)


FONTS: Fonts
OUT_PARTS: list[str] = []


def emit(s: str) -> None:
    OUT_PARTS.append(s)


def text(x, y, lines, *, size=18, face="r", fill=INK, anchor="start", lh=None, maxw=None,
         family=FONT):
    """Text block; y is the first baseline. Warns when a line is wider than maxw."""
    if isinstance(lines, str):
        lines = [lines]
    lh = lh or round(size * 1.3)
    weight, style = {"r": (400, "normal"), "sb": (600, "normal"), "b": (700, "normal"),
                     "i": (400, "italic"), "m": (500, "normal")}[face]
    for line in lines:
        w = FONTS.width(face, line, size)
        if maxw and w > maxw:
            print(f"WARN overflow {w:.0f}>{maxw:.0f}px: {line!r}")
    spans = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else lh}">{escape(t)}</tspan>'
                    for i, t in enumerate(lines))
    emit(f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
         f'font-style="{style}" fill="{fill}" text-anchor="{anchor}">{spans}</text>')


def wrap(lines, face, size, maxw):
    """Re-flow a list of lines (joined by spaces) to the measured width."""
    words, out = " ".join(lines if isinstance(lines, list) else [lines]).split(), []
    for w in words:
        if out and FONTS.width(face, out[-1] + " " + w, size) <= maxw:
            out[-1] += " " + w
        else:
            out.append(w)
    return out


def fits(y_last, bottom, what):
    if y_last > bottom:
        print(f"WARN text below its box by {y_last - bottom:.0f}px: {what}")


def rect(x, y, w, h, *, fill=WHITE, stroke=None, sw=2, r=12, dash=None, extra=""):
    s = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    emit(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"{s}{d}{extra}/>')


def arrow(points, *, color=INK_SOFT, sw=2.5, both=False, dash=None):
    mid = "red" if color == RED else "grey"
    pts = " ".join(f"{x},{y}" for x, y in points)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    start = f' marker-start="url(#a-{mid})"' if both else ""
    emit(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{sw}" '
         f'stroke-linejoin="round"{d}{start} marker-end="url(#a-{mid})"/>')


def lock(x, y, s=1.0, color=BLACK):
    """Padlock, top-left at (x, y), 22×28 at s=1."""
    emit(f'<g transform="translate({x},{y}) scale({s})" fill="none" stroke="{color}" stroke-width="3">'
         f'<path d="M5 13 V8 a6 6 0 0 1 12 0 V13"/>'
         f'<rect x="1.5" y="13" width="19" height="14" rx="3" fill="{color}"/></g>')


# ---------------------------------------------------------------- motif (CVC grid shapes)
def load_motif(template: Path):
    spec = importlib.util.spec_from_file_location("make_motif", template / "make-motif.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


COMPACT = [(0, 1), (1, 0), (2, 1), (1, 1), (1, 2), (3, 0), (3, 2), (0, -1), (2, -1)]  # cvc/motif.js


def counter_rows(n):
    cells = COMPACT[:n]
    minx, miny = min(c[0] for c in cells), min(c[1] for c in cells)
    maxx, maxy = max(c[0] for c in cells), max(c[1] for c in cells)
    rows = [["."] * (maxx - minx + 1) for _ in range(maxy - miny + 1)]
    for x, y in cells:
        rows[y - miny][x - minx] = "#"
    return ["".join(r) for r in rows]


def motif(mm, rows, x, y, cell, color):
    filled = {(cx, cy) for cy, row in enumerate(rows) for cx, c in enumerate(row) if c == "#"}
    paths = [mm.cell_path(cx, cy, filled) for cx, cy in sorted(filled)]
    for cy in range(len(rows)):
        for cx in range(max(len(r) for r in rows)):
            if (cx, cy) in filled:
                continue
            for dx, dy in mm.CORNERS:
                if (cx + dx, cy) in filled and (cx, cy + dy) in filled:
                    paths.append(mm.fillet_path(cx, cy, dx, dy))
    k = cell / mm.CELL
    emit(f'<path transform="translate({x},{y}) scale({k})" fill="{color}" d="{" ".join(paths)}"/>')
    return len(rows[0]) * cell, len(rows) * cell


# ---------------------------------------------------------------- drawing
def col_x(i):
    return X0 + i * (COLW + GAP) if i < 7 else X0 + 6 * (COLW + GAP) + COLW + IGAP


def header(mm, i, st):
    x = col_x(i)
    rows = counter_rows(i + 1) if i < 7 else [".#.", "###", ".#."]
    color = RED if i < 7 else INK
    motif(mm, rows, x, HEAD_Y + (48 - 12 * len(rows)) / 2, 12, color)
    text(x + 60, HEAD_Y + 20, st["head"], size=22, face="sb", fill=BLACK, lh=27, maxw=COLW - 60)


def user_card(i, u):
    x, (y0, y1) = col_x(i), USER
    if u.get("bubble"):
        rect(x, y0, COLW, y1 - y0 - 14, fill=WHITE, stroke=INK, sw=2, r=18)
        tx = x + 40
        emit(f'<path d="M{tx},{y1 - 15} l14,16 l6,-16" fill="{WHITE}" stroke="{INK}" stroke-width="2" '
             f'stroke-linejoin="round"/><path d="M{tx + 2},{y1 - 16.5} h17" stroke="{WHITE}" stroke-width="3"/>')
    else:
        rect(x, y0, COLW, y1 - y0 - 14, fill=WHITE, stroke=RULE)
    face = "i" if u.get("bubble") else "r"
    lines = wrap(u["lines"], face, 21, COLW - 2 * PAD)
    text(x + PAD, y0 + 38, lines, size=21, face=face, fill=BLACK if face == "i" else INK, lh=28,
         maxw=COLW - 2 * PAD)
    fits(y0 + 38 + 28 * (len(lines) - 1) + 8, y1 - 14, lines)


def local_card(i, loc):
    x, (y0, y1) = col_x(i), LOCAL
    title, lines = loc
    rect(x, y0, COLW, y1 - y0, fill=WHITE, stroke=RULE)
    text(x + PAD, y0 + 36, title, size=21, face="sb", fill=BLACK, maxw=COLW - 2 * PAD)
    lines = wrap(lines, "r", 20, COLW - 2 * PAD)
    text(x + PAD, y0 + 68, lines, size=20, fill=INK, lh=26, maxw=COLW - 2 * PAD)
    fits(y0 + 68 + 26 * (len(lines) - 1) + 8, y1, lines)


def api_chip(i, models):
    x, (y0, y1) = col_x(i), CHIP
    if models is None:
        rect(x, y0, COLW, y1 - y0, fill="none", stroke=INK_FAINT, dash="6 6", sw=1.5)
        text(x + COLW / 2, (y0 + y1) / 2 - 4, NO_MODEL, size=20, face="i", fill=INK,
             anchor="middle", lh=24, maxw=COLW - 2 * PAD)
        return
    rect(x, y0, COLW, y1 - y0, fill=WHITE, stroke=RULE)
    y = y0 + 38
    for model, lines in models:
        # The Aina models are the project's own choice: red and bold. Any other model stays black.
        aina = model in ("prelude-9b", "catdecide-1")
        text(x + PAD, y, model, size=24, face="b" if aina else "r", fill=RED if aina else BLACK,
             maxw=COLW - 2 * PAD)
        lines = wrap(lines, "r", 20, COLW - 2 * PAD)
        text(x + PAD, y + 32, lines, size=20, fill=INK, lh=26, maxw=COLW - 2 * PAD)
        fits(y + 32 + 26 * (len(lines) - 1) + 8, y1, lines)
        y += 32 + 26 * len(lines) + 30


def build(template: Path) -> str:
    global FONTS
    FONTS = Fonts(template / "cvc" / "fonts")
    mm = load_motif(template)
    cols = STAGES + [INGEST]
    cx = [col_x(i) + COLW / 2 for i in range(8)]

    # zones
    rect(20, TRUST[0], W - 40, FILTER[0] - TRUST[0] + 30, fill=CREAM, r=16)
    rect(20, FILTER[1] - 30, W - 40, API[1] - FILTER[1] + 30, fill=GREY_LIGHT, r=16)
    emit(f'<line x1="{X0}" y1="{USER[1] + 8}" x2="{W - 36}" y2="{USER[1] + 8}" stroke="{RULE}" stroke-width="2"/>')
    sep = col_x(7) - IGAP / 2
    emit(f'<line x1="{sep}" y1="{HEAD_Y - 6}" x2="{sep}" y2="{API[1] - 10}" stroke="{INK_FAINT}" '
         f'stroke-width="2.5" stroke-dasharray="5 8"/>')
    for label, y0, y1 in LANES:
        y = (y0 + y1) / 2
        FONTS.width("m", label, 18)
        emit(f'<text transform="translate(50,{y}) rotate(-90)" font-family="{MONO}" font-size="18" '
             f'font-weight="500" letter-spacing="2" fill="{INK}" text-anchor="middle">{escape(label)}</text>')

    # headers and the timeline of the seven stages
    for i, st in enumerate(cols):
        header(mm, i, st)
    arrow([(col_x(0), TIMELINE_Y), (col_x(6) + COLW, TIMELINE_Y)], color=RED, sw=2)

    # vault (stages 4–7)
    vx0, vx1 = col_x(3), col_x(6) + COLW
    rect(vx0, VAULT[0], vx1 - vx0, VAULT[1] - VAULT[0], fill=RED, r=12)
    lock(vx0 + 18, VAULT[0] + 22, 1.15, WHITE)
    text(vx0 + 56, VAULT[0] + 34, VAULT_TITLE, size=26, face="b", fill=WHITE)
    text(vx0 + 56, VAULT[0] + 62, VAULT_SUB, size=19, fill=WHITE)
    text(vx1 - 18, VAULT[0] + 32, VAULT_REUSE, size=19, face="sb", fill=WHITE, anchor="end", lh=24)

    # cards
    for i, st in enumerate(cols):
        user_card(i, st["user"])
        local_card(i, st["local"])
        api_chip(i, st["api"])

    # user → local (where the vault is not in between)
    for i in (0, 1, 2):
        arrow([(cx[i], USER[1] - 12), (cx[i], LOCAL[0] - 4)])
    arrow([(cx[7] + 40, USER[1] - 12), (cx[7] + 40, LOCAL[0] - 4)])

    # personal values: vault ⇄ stages, ingest → vault (red, all inside the trust zone)
    arrow([(cx[3], VAULT[1] + 2), (cx[3], LOCAL[0] - 4)], color=RED, sw=3.5)
    arrow([(cx[6], LOCAL[0] - 2), (cx[6], VAULT[1] + 4)], color=RED, sw=3.5)
    arrow([(cx[5], LOCAL[0] - 2), (cx[5], VAULT[1] + 4)], color=RED, sw=3, dash="8 5")
    vy = (VAULT[0] + VAULT[1]) / 2
    arrow([(cx[7] - 40, LOCAL[0] - 2), (cx[7] - 40, vy), (vx1 + 4, vy)], color=RED, sw=3.5)

    # privacy filter: every exchange with a model goes through it
    rect(30, FILTER[0], W - 60, FILTER[1] - FILTER[0], fill=WHITE, stroke=RED, sw=3, r=14)
    lock(46, FILTER[0] + 28, 1.1, BLACK)
    text(84, FILTER[0] + 36, FILTER_TITLE, size=24, face="b", fill=BLACK)
    w = FONTS.width("r", FILTER_SUB, 18)
    text(84, FILTER[0] + 66, FILTER_SUB, size=18, fill=BLACK)
    text(84 + w + 10, FILTER[0] + 66, FILTER_TOKENS, size=17, face="m", fill=INK, family=MONO)
    text(W - 52, FILTER[0] + 36, FILTER_CLAIM, size=21, face="i", fill=RED_DARK, anchor="end", lh=28)
    for i, st in enumerate(cols):
        if st["api"] is None:
            continue
        arrow([(cx[i], LOCAL[1] + 4), (cx[i], FILTER[0] - 4)], both=True)
        arrow([(cx[i], FILTER[1] + 4), (cx[i], CHIP[0] - 4)], both=True)

    # legend
    lx = col_x(0)
    for color, label in LEGEND:
        arrow([(lx, API[1] - 28), (lx + 46, API[1] - 28)], color=color, sw=3 if color == RED else 2.5)
        text(lx + 58, API[1] - 22, label, size=20, fill=INK)
        lx += 58 + FONTS.width("r", label, 20) + 56

    defs = (f'<defs><style>{FONTS.css()}</style>'
            + "".join(f'<marker id="a-{k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" '
                      f'orient="auto-start-reverse" markerUnits="strokeWidth"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
                      for k, c in (("red", RED), ("grey", INK_SOFT)))
            + "</defs>")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">\n'
            f'<title>Disseny funcional: del llenguatge natural al tràmit emplenat</title>\n{defs}\n'
            f'<rect width="{W}" height="{H}" fill="{WHITE}"/>\n' + "\n".join(OUT_PARTS) + "\n</svg>\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--template", type=Path, default=HERE.parents[2] / "slides_template",
                    help="CVC slide template (fonts, make-motif.py)")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    svg = build(args.template.resolve())
    args.out.write_text(svg)
    print(f"wrote {args.out} ({len(svg) // 1024} KiB)")


if __name__ == "__main__":
    main()
