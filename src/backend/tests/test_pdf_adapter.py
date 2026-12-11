from pathlib import Path

import pytest
from pypdf import PdfReader

from app.config import get_settings
from app.forms.pdf import PdfAdapter
from tests.fixtures.make_pdf import FIELDS, write_sample

adapter = PdfAdapter()


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    return write_sample(tmp_path / "form.pdf")


def test_kind(tmp_path: Path, sample: Path):
    assert adapter.kind(sample) == "acroform"
    assert adapter.kind(write_sample(tmp_path / "xfa.pdf", xfa=True)) == "xfa"
    assert adapter.kind(write_sample(tmp_path / "flat.pdf", flat=True)) == "flat"


def test_inspect_fields(sample: Path):
    fields = adapter.inspect(sample)
    by_id = {f.field_id: f for f in fields}

    assert [f.field_id for f in fields] == [name for name, *_ in FIELDS]  # reading order
    assert by_id["nif"].label == "NIF / NIE"
    assert by_id["nom"].field_type == "text"
    assert by_id["data_naixement"].field_type == "date"
    assert by_id["observacions"].field_type == "text"
    assert by_id["provincia"].field_type == "select"
    assert by_id["provincia"].options == ["Barcelona", "Girona", "Lleida", "Tarragona"]
    assert by_id["sexe"].field_type == "radio"
    assert by_id["sexe"].options == ["Dona", "Home", "Altre"]
    assert by_id["declaracio"].field_type == "checkbox"


def test_inspect_never_returns_values(tmp_path: Path):
    prefilled = write_sample(tmp_path / "prefilled.pdf", prefill=True)
    assert PdfReader(prefilled).get_fields()["nom"].get("/V") == "SECRET-nom"  # sanity
    dumped = " ".join(f.model_dump_json() for f in adapter.inspect(prefilled))
    assert "SECRET" not in dumped


def test_inspect_non_acroform_is_empty(tmp_path: Path):
    assert adapter.inspect(write_sample(tmp_path / "xfa.pdf", xfa=True)) == []
    assert adapter.inspect(write_sample(tmp_path / "flat.pdf", flat=True)) == []


def test_fill_round_trip(tmp_path: Path, sample: Path):
    out = adapter.fill(sample, {
        "nom": "Maria",
        "nif": "12345678Z",
        "observacions": "Línia 1, amb accents: àèòç",
        "provincia": "Girona",
        "sexe": "Dona",
        "declaracio": "true",
    }, tmp_path / "out" / "filled.pdf")

    filled = PdfReader(out)
    got = filled.get_fields()
    assert got["nom"]["/V"] == "Maria"
    assert got["nif"]["/V"] == "12345678Z"
    assert got["observacions"]["/V"] == "Línia 1, amb accents: àèòç"
    assert got["provincia"]["/V"] == "Girona"
    assert got["sexe"]["/V"] == "/Dona"
    assert got["declaracio"]["/V"] == "/Yes"
    assert "/V" not in got["cognoms"] or not got["cognoms"]["/V"]
    # Still an editable form, and the original is untouched.
    assert filled.trailer["/Root"]["/AcroForm"]["/NeedAppearances"]
    assert adapter.inspect(out) == adapter.inspect(sample)
    assert PdfReader(sample).get_fields()["nom"].get("/V") is None


def test_fill_unchecked_checkbox(tmp_path: Path, sample: Path):
    out = adapter.fill(sample, {"declaracio": "no"}, tmp_path / "filled.pdf")
    assert PdfReader(out).get_fields()["declaracio"]["/V"] == "/Off"


def test_fill_rejects_bad_input(tmp_path: Path, sample: Path):
    with pytest.raises(ValueError, match="Unknown fields"):
        adapter.fill(sample, {"nope": "x"}, tmp_path / "a.pdf")
    with pytest.raises(ValueError, match="not one of"):
        adapter.fill(sample, {"sexe": "Robot"}, tmp_path / "b.pdf")
    with pytest.raises(ValueError, match="xfa"):
        adapter.fill(write_sample(tmp_path / "xfa.pdf", xfa=True), {}, tmp_path / "c.pdf")


def test_real_gencat_pdfs_do_not_crash():
    """Drop real GenCat PDFs under DATA_DIR/forms-samples/ to check them locally."""
    samples = sorted((get_settings().data_path / "forms-samples").glob("*.pdf"))
    if not samples:
        pytest.skip("no real PDFs in DATA_DIR/forms-samples")
    for pdf in samples:
        kind = adapter.kind(pdf)
        fields = adapter.inspect(pdf)
        assert (kind == "acroform") or fields == [], pdf.name
