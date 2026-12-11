"""AcroForm PDF adapter (pypdf). Flat PDFs without fields are out of scope (D2): `inspect`
returns an empty list and the UI tells the user to fill that form by hand."""

from pathlib import Path

from app.schemas import FormField


class PdfAdapter:
    def inspect(self, path: Path) -> list[FormField]:
        raise NotImplementedError

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        raise NotImplementedError
