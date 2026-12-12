"""Raw procedure flows (#7) on a hand-written procedure; no database."""

import pytest

from app.catalogue import flows
from app.catalogue.flows import guess_form_format, raw_flow
from app.schemas import Channel, Modality, ProcedureDetail, ProcedureFlow, RequirementKind, Step

PROCEDURE = ProcedureDetail(
    id="1",
    title="Ajut de prova",
    modalities=[
        Modality(
            id="1",
            title="Sol·licitar l'ajut",
            steps=[
                Step(id="1.1", title="Sol·licita l'ajut", channels=[
                    Channel(kind="internet", url="https://ovt.gencat.cat/tramit"),
                    Channel(kind="presencial", description="A qualsevol oficina",
                            form_title="Sol·licitud", form_url="https://web.gencat.cat/doc/sol.pdf"),
                ]),
                Step(id="1.2", title="Presenta la documentació", channels=[
                    Channel(kind="presencial", description="Oficina de Girona", url="https://oficina.cat"),
                ]),
                Step(id="1.3", title="Rep la resposta", channels=[Channel(kind="telefonic")]),
                Step(id="1.4", title="Consulta l'estat"),
            ],
        ),
        Modality(id="2", title="Renunciar"),
    ],
)


def test_nodes_are_the_steps_in_order():
    flow = raw_flow(PROCEDURE, "1")
    assert isinstance(flow, ProcedureFlow) and flow.source == "raw"
    assert (flow.procedure_id, flow.modality_id) == ("1", "1")
    assert [n.step_id for n in flow.nodes] == ["1.1", "1.2", "1.3", "1.4"]
    assert [n.next for n in flow.nodes] == [["1.2"], ["1.3"], ["1.4"], []]
    assert flow.nodes[0].title == "Sol·licita l'ajut"


def test_requirements_come_from_the_channels():
    nodes = raw_flow(PROCEDURE, "1").nodes
    online, paper = nodes[0].requirements
    assert (online.kind, online.form_format, online.form_url) == (
        RequirementKind.FORM, "web", "https://ovt.gencat.cat/tramit")
    assert (paper.kind, paper.title, paper.form_format, paper.submit_to) == (
        RequirementKind.FORM, "Sol·licitud", "pdf", "Presencialment")
    assert nodes[0].kind == RequirementKind.FORM
    (office,) = nodes[1].requirements
    assert (office.kind, office.description, office.submit_to) == (
        RequirementKind.IN_PERSON, "Oficina de Girona", "https://oficina.cat")
    assert nodes[1].kind == RequirementKind.IN_PERSON
    assert nodes[2].kind == RequirementKind.INFO and nodes[2].requirements[0].title == "Per telèfon"
    assert nodes[3].kind == RequirementKind.INFO and nodes[3].requirements == []
    assert [r.id for r in nodes[0].requirements] == ["1.1.1", "1.1.2"]


def test_gencat_redirect_form_links_point_to_the_file():
    """The step's button opens the same file as the forms summary: the redirect wrapper now lands
    on the search page, not the PDF."""
    detail = PROCEDURE.model_copy(deep=True)
    detail.modalities[0].steps[0].channels[1].form_url = (
        "https://web.gencat.cat/redirect?uri=/shared/OVT/Documents/f.pdf")
    paper = raw_flow(detail, "1").nodes[0].requirements[1]
    assert (paper.form_url, paper.form_format) == ("https://web.gencat.cat/shared/OVT/Documents/f.pdf", "pdf")


def test_online_channel_linking_a_document_is_that_document():
    # 23596 lists its Word and PDF forms as "internet" channels without a form (#106).
    step = Step(id="9.1", title="", channels=[
        Channel(kind="internet", url="https://documents.espai.educacio.gencat.cat/Formularis/A1316.docx"),
        Channel(kind="internet", url="https://documents.espai.educacio.gencat.cat/Formularis/A1313.pdf"),
        Channel(kind="internet", url="https://web.gencat.cat/redirect?uri=/shared/OVT/sol-licitud"),
    ])
    proc = PROCEDURE.model_copy(update={"modalities": [Modality(id="9", title="x", steps=[step])]})
    word, pdf, other = raw_flow(proc, "9").nodes[0].requirements
    assert (word.kind, word.form_format, word.title) == (RequirementKind.FORM, "docx", "A1316.docx")
    assert (pdf.form_format, pdf.title) == ("pdf", "A1313.pdf")
    assert (other.form_format, other.title) == ("web", "Tramitació en línia")


def test_modality_without_steps_and_unknown_modality():
    assert raw_flow(PROCEDURE, "2").nodes == []
    with pytest.raises(LookupError):
        raw_flow(PROCEDURE, "9")


@pytest.mark.parametrize(("url", "fmt"), [
    ("https://web.gencat.cat/doc/sol.pdf", "pdf"),
    ("https://empresa.extranet.gencat.cat/impresos/downloadFile.html?idDoc=G346-057-00.pdf", "pdf"),
    ("http://sac.gencat.cat/sacgencat/AppJava/document.jsp?doc=7_10232.doc", "docx"),
    ("https://x.cat/model.xlsx", "xlsx"),
    ("https://ovt.gencat.cat/gsitfc/AppJava/citpre/citpre.do?reqCode=simpleSearch", "web"),
    ("https://www.llull.cat/catala/subvencions/professorat_in.cfm", "web"),
    ("https://web.gencat.cat/redirect?uri=/shared/OVT/Documents/sol-licitud", "unknown"),
    ("", "unknown"),
])
def test_guess_form_format(url, fmt):
    assert guess_form_format(url) == fmt


def test_curated_file_wins(tmp_path, monkeypatch):
    curated = raw_flow(PROCEDURE, "1").model_copy(update={"nodes": raw_flow(PROCEDURE, "1").nodes[:1]})
    (tmp_path / "1.json").write_text(curated.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(flows, "CURATED_DIR", tmp_path)
    monkeypatch.setattr("app.catalogue.service.get_procedure", lambda pid: PROCEDURE if pid == "1" else None)
    flow = flows.get_flow("1")
    assert flow.source == "curated" and len(flow.nodes) == 1
    assert flows.get_flow("1", "2").source == "raw"  # the curated file is for modality 1 only
    with pytest.raises(LookupError):
        flows.get_flow("2")
