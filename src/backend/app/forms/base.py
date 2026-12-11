"""Format-independent form handling interface. One adapter per format (pdf.py, office.py);
web forms are handled by the extension, which produces FormField lists itself."""

from pathlib import Path
from typing import Protocol

from app.schemas import FormField


class FormAdapter(Protocol):
    def inspect(self, path: Path) -> list[FormField]:
        """Return the fields WITHOUT their current values (D6). `context` should carry nearby
        text such as the tooltip (/TU) or the section heading to help the mapping agent."""
        ...

    def fill(self, path: Path, values: dict[str, str], out: Path) -> Path:
        """Write values (field_id → text) into a copy of the file at `out`."""
        ...
