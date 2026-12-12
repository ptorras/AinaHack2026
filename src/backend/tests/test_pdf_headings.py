"""Section headings of PDF fields (#129, #136): the pure helpers of shared/pdf-fill/pdf-fill.js,
run with node on made-up page text."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PDF_FILL = Path(__file__).resolve().parents[2] / "shared/pdf-fill/pdf-fill.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run(body: str):
    script = f"const m = await import({json.dumps(PDF_FILL.as_uri())});\nconsole.log(JSON.stringify(await (async () => {{ {body} }})()));"
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=30,
    )
    return json.loads(out.stdout)


def item(text, x, y, bold=False, height=8, width=None):
    return {"str": text, "transform": [1, 0, 0, 1, x, y], "height": height,
            "width": width if width is not None else 4.5 * len(text), "fontName": "B" if bold else "R"}


# A page like 20558's: a title, the user's section, a free text line, the company's section, a footer.
PAGE = [
    item("Dades de la persona que interposa la denúncia", 50, 625, bold=True, height=9),
    item("Localitat:", 50, 522), item("Província:", 50, 497),
    item("Si actueu com a representant, indiqueu en representació de qui denuncieu", 50, 377),
    item("Da", 50, 274, bold=True, height=9, width=9.6), item("des d’identificació de l’empresa", 60, 274, bold=True, height=9),
    item("Localitat:", 50, 174),
    item("Recordeu:", 50, 120, bold=True),
    item("Pàgina 1 de 2", 50, 20, bold=True),
]
RECTS = [[150, 515, 350, 532], [150, 490, 350, 507], [150, 168, 350, 184]]


def test_headings_are_bold_lines_with_no_field():
    got = run(f"""
        const rows = m.textRows({json.dumps(PAGE)}, (f) => f === "B");
        return m.headingRows(rows, {json.dumps(RECTS)}, 842);
    """)
    assert [h["text"] for h in got] == [
        "Dades de la persona que interposa la denúncia",
        "Dades d’identificació de l’empresa",  # pieces split by kerning joined without a space
    ]  # not "Recordeu:" (a lead-in), not the footer, not regular text


def test_a_field_takes_the_nearest_heading_above_it():
    got = run(f"""
        const rows = m.textRows({json.dumps(PAGE)}, (f) => f === "B");
        const pages = [m.headingRows(rows, {json.dumps(RECTS)}, 842), []];
        return [m.sectionAt(pages, 0, [150, 515, 350, 532]), m.sectionAt(pages, 0, [150, 168, 350, 184]),
                m.sectionAt(pages, 1, [150, 700, 350, 716])].map((h) => h.text);
    """)
    assert got == [
        "Dades de la persona que interposa la denúncia",
        "Dades d’identificació de l’empresa",
        "Dades d’identificació de l’empresa",  # a section that continues on the next page
    ]


def test_superscript_joins_its_line_and_small_bold_text_is_not_a_heading():
    page = [
        item("Dades del/de la representant legal", 50, 469, bold=True, height=10, width=160),
        item("4", 214, 473, bold=True, height=6, width=3),
        item("(en el cas de persones menors)", 220, 469, height=9),  # regular text after the heading
        item("Text corrent del formulari", 50, 440), item("Més text corrent", 50, 430),
        item("Parentiu amb la persona", 50, 400, bold=True, height=7),
    ]
    got = run(f"""
        const rows = m.textRows({json.dumps(page)}, (f) => f === "B");
        return m.headingRows(rows, [], 842).map((h) => h.text);
    """)
    assert got == ["Dades del/de la representant legal 4 (en el cas de persones menors)"]


def test_short_address_headings_carry_the_section_before_them():
    got = run("""
        const nest = m.nester();
        return ["Adreça", "Dades de la persona convivent - segona persona sol·licitant", "Adreça",
                "Notificació electrònica", "Signatura", "Fill en comú", "Declaracions"].map(nest);
    """)
    assert got == [
        "Adreça",
        "Dades de la persona convivent - segona persona sol·licitant",
        "Dades de la persona convivent - segona persona sol·licitant › Adreça",
        "Dades de la persona convivent - segona persona sol·licitant › Notificació electrònica",
        "Signatura",  # not a part of a person's data
        "Fill en comú",
        "Declaracions",  # stands alone, not under "Fill en comú"
    ]


@pytest.mark.parametrize(
    "text, heading",
    [("C) CANVI DE DOMICILI", True), ("Recordeu:", False), ("4", False),
     ("Generalitat de Catalunya Departament de Drets Socials", False)],
)
def test_heading_text(text, heading):
    assert run(f"return m.isHeadingText({json.dumps(text)});") is heading
