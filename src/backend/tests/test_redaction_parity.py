"""The chat redacts twice (#25): in the browser (features/chat/redact.ts) and here
(agents/redaction.py). Both must mask the same identifiers, as written on paper too (#156)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.agents.redaction import redact

REDACT_TS = Path(__file__).resolve().parents[2] / "frontend/src/features/chat/redact.ts"

EXAMPLES = [
    "El meu DNI és 12345678Z i el del meu marit 87654321-X.",
    "NIF 12.345.678 Z, NIE X-1234567-L, NIE Y7654321B.",
    "IBAN ES91 2100 0418 4502 0005 1332, compte ES1200810200250001234567.",
    "Escriu-me a marta.puig@correu.example o a info@aj.cat.",
    "Truca al 699.45.12.30, al +34 699 45 12 30, al 934 567 890 o al 93 123 45 67.",
    "Expedient 2026/123456, import 2.400,00 €, base 7.3, CP 08003, any 2025.",
    "Referència 1234567890123 i codi 600123.",
]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_and_backend_redact_alike():
    script = (
        f"const {{ redact }} = await import({json.dumps(REDACT_TS.as_uri())});"
        f"console.log(JSON.stringify({json.dumps(EXAMPLES)}.map((t) => redact(t).text)));"
    )
    out = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "--input-type=module", "-e", script],
        capture_output=True, text=True, check=True, timeout=30,
    )
    browser = json.loads(out.stdout)
    backend = [redact(t)[0] for t in EXAMPLES]
    assert browser == backend
    assert "87654321-X" not in backend[0] and "699.45.12.30" not in backend[4]
