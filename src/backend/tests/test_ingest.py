from datetime import date

from app.catalogue.ingest import category_paths, load, summary_of, to_detail
from app.catalogue.models import Procedure
from app.db import CatalogueSession

RECORD = {
    "id": "9444",
    "titol": "Preinscripció universitària",
    "que_es": "Si vols accedir al primer curs d'un grau, has de fer la preinscripció.\nSegona línia.",
    "a_qui_va_dirigit": "A qualsevol persona que vulgui accedir a la universitat.",
    "tipus": "Proves d'accés, preinscripcions i matrícules",
    "perfils": ["Estudiants", ""],
    "per_internet": True,
    "organisme": {"nom": "Oficina d'Accés a la Universitat"},
    "categories": ["Universitats", "Preinscripció i matriculació", "Educació"],
    "temes": ["Universitats", "Educació"],
    "url": "https://web.gencat.cat/ca/seu-electronica/tramitacio/9444",
    "urls_tramitacio": ["https://accesuniversitat.gencat.cat/"],
    "modalitats": [{
        "titol": "Preinscriure't a la universitat",
        "comunicacio_clara": True,
        "terminis": "Del 2 al 26 de juny de 2026.",
        "taxes": "No s'han de pagar taxes per a aquest tràmit.",
        "documentacio": "La documentació varia segons els estudis previs.",
        "requisits": "Has de tenir la prova superada.",
        "informacio_addicional_titol": "Reserva de places",
        "informacio_addicional": "Més grans de 25 anys: 3%.",
        "passos": [{
            "pas": "1",
            "titol": "Preinscriure't",
            "descripcio": "",
            "avis": "",
            "terminis": [{"inici": "2026-06-02", "fi": "2026-06-26", "fora_termini": False}],
            "canals": {
                "internet": {"descripcio": "Fins a vuit preferències.",
                             "plataforma_departamental_url": "https://accesuniversitat.gencat.cat/"},
                "correu_postal": {"descripcio": "Per correu."},
                "desconegut": {"descripcio": "Ignorat."},
            },
        }],
    }],
}


def test_category_paths_attach_subtopics_to_the_topic_before_them():
    assert category_paths(["Treball", "Cooperatives", "Salut"], ["Treball", "Salut"]) == [
        ["Treball", "Cooperatives"],
        ["Salut"],
    ]
    assert category_paths(["A", "a1", "a2"], ["A"]) == [["A", "a1"], ["A", "a2"]]
    assert category_paths([], []) == []


def test_summary_is_the_first_line_cut_at_a_word():
    assert summary_of("Primera línia.\nSegona.") == "Primera línia."
    long = "paraula " * 60
    s = summary_of(long, limit=50)
    assert len(s) <= 51 and s.endswith("…") and not s[:-1].endswith(" ")


def test_to_detail_maps_the_bundle_record():
    d = to_detail(RECORD)
    assert d.id == "9444" and d.online and d.profiles == ["Estudiants"]
    assert d.summary.startswith("Si vols accedir") and "Segona" not in d.summary
    assert d.categories == [["Universitats", "Preinscripció i matriculació"], ["Educació"]]
    assert d.source_urls[0].endswith("/9444")
    m = d.modalities[0]
    assert m.id == "1" and m.plain_language and m.other_documentation.startswith("Reserva de places\n")
    step = m.steps[0]
    assert step.id == "1.1"
    assert step.deadlines == [(date(2026, 6, 2), date(2026, 6, 26))]
    assert [c.kind for c in step.channels] == ["internet", "postal"]
    assert step.channels[0].url == "https://accesuniversitat.gencat.cat/"


def test_load_replaces_the_table_and_is_idempotent():
    d = to_detail(RECORD)
    extra = {"9444": {"tipus": RECORD["tipus"], "latest_edition": ""}}
    load([d], extra)
    load([d], extra)
    with CatalogueSession() as db:
        rows = db.query(Procedure).all()
    assert len(rows) == 1
    assert rows[0].tipus == RECORD["tipus"] and rows[0].latest_edition == "9444"
    assert rows[0].detail["modalities"][0]["steps"][0]["id"] == "1.1"


def test_repeated_steps_merge_and_online_documents_become_forms():
    # 23596: one dataset row per document, all under pas 1, listed as online channels (#106).
    base = "https://documents.espai.educacio.gencat.cat/FormularisModels/CentresAjutsServeis"
    rec = {
        "id": 23596,
        "titol": "Subvencions per a projectes de recerca educativa",
        "urls_tramitacio": [f"{base}/A1316.docx", f"{base}/A1313.pdf", "https://ovt.gencat.cat/tramit"],
        "modalitats": [{"titol": "Sol·licitud", "passos": [
            {"pas": 1, "titol": "", "canals": {"internet": {"plataforma_departamental_url": f"{base}/A1316.docx"}}},
            {"pas": 1, "titol": "Sol·licitar la subvenció",
             "canals": {"internet": {"plataforma_departamental_url": f"{base}/A1313.pdf"}}},
            {"pas": 2, "titol": "Rebre resposta", "canals": {}},
        ]}],
    }
    d = to_detail(rec)
    steps = d.modalities[0].steps
    assert [(s.id, s.title, len(s.channels)) for s in steps] == [
        ("1.1", "Sol·licitar la subvenció", 2), ("1.2", "Rebre resposta", 0)]
    assert [(f.format, f.title) for f in d.forms] == [("docx", "A1316.docx"), ("pdf", "A1313.pdf")]
    assert d.online_urls == ["https://ovt.gencat.cat/tramit"]
