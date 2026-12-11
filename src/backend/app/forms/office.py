"""DOCX/XLSX adapters (P1, `uv sync --extra office`). DOCX: content controls or placeholder
patterns such as `{{field}}` or blanks after labels. XLSX: cells next to label cells."""

from pathlib import Path

from app.schemas import FormField


class DocxAdapter:
    def inspect(self, path: Path) -> list[FormField]:
        raise NotImplementedError

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        raise NotImplementedError


class XlsxAdapter:
    def inspect(self, path: Path) -> list[FormField]:
        raise NotImplementedError

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        raise NotImplementedError
