"""Key-naming agent (#86) with mocked models: each branch, the fallbacks and privacy.
Functional checks only; decision quality is measured by hand against the real API."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents import key_naming, llm
from app.config import get_settings
from app.main import app
from app.schemas import KeySuggestRequest, ValueType
from app.vault import catalog

DECISION = "**1. Pregunta**\n\n| Opció | Probabilitat |\n|---|---|\n" + "{rows}"
MATRICULA = {"namespace": "vehicle", "name": "matrícula", "label": "Matrícula del vehicle",
             "description": "Matrícula del cotxe de la persona.", "value_type": "string",
             "aliases": ["matrícula del vehículo", "número de matrícula"]}


def table(**probs: float) -> str:
    """table(Telèfon=95.0, cap=5.0): "cap" is "Cap d'aquestes"; other names are option texts."""
    rows = "\n".join(f"| {key_naming.NONE_OPTION if k == 'cap' else k.replace('_', ' ')} | {p} % |"
                     for k, p in probs.items())
    return DECISION.format(rows=rows)


class FakeLLM:
    """Stands in for llm.client(): replies per model from queues and records every request."""

    def __init__(self):
        self.replies: dict[str, list] = {}
        self.requests: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def queue(self, model: str, *replies) -> None:
        self.replies.setdefault(model, []).extend(replies)

    def _create(self, **kw):
        self.requests.append(kw)
        queue = self.replies.get(kw["model"]) or []
        reply = queue.pop(0) if queue else Exception(f"no reply queued for {kw['model']}")
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])

    def prompts(self) -> str:
        return "\n".join(m["content"] for r in self.requests for m in r["messages"])


@pytest.fixture
def fake(monkeypatch):
    f = FakeLLM()
    monkeypatch.setattr(get_settings(), "llm_api_key", "test")
    monkeypatch.setattr(get_settings(), "llm_model", "chat")
    monkeypatch.setattr(get_settings(), "decision_model", "decide")
    monkeypatch.setattr(llm, "client", lambda: f)
    return f


def suggest(description: str, value_type: ValueType | None = None):
    return key_naming.suggest(KeySuggestRequest(description=description, value_type=value_type))


# --- parsing and thresholds ----------------------------------------------------------------------


def test_parse_table():
    options = {"Telèfon de contacte": "contacte.telefon", "Codi postal": "adreca.codi_postal"}
    text = table(Telèfon_de_contacte=24.9, cap=71.7) + "\n| Codi postal | 3,4 % |\n| Una altra | 1 % |"
    assert key_naming.parse_table(text, options) == {"contacte.telefon": 0.249, "none": 0.717,
                                                     "adreca.codi_postal": 0.034}
    assert key_naming.parse_table("no table here", options) is None


def test_thresholds():
    assert key_naming.apply_thresholds({"a.x": 0.95, "none": 0.05}) == ("reuse", ["a.x"])
    assert key_naming.apply_thresholds({"a.x": 0.3, "none": 0.7}) == ("new", [])
    assert key_naming.apply_thresholds({"a.x": 0.8, "b.y": 0.1, "none": 0.1}) == ("ask", ["a.x"])
    assert key_naming.apply_thresholds({"a.x": 0.4, "b.y": 0.2, "none": 0.4}) == ("ask", ["a.x", "b.y"])
    assert key_naming.apply_thresholds({"a.x": 0.05, "none": 0.5}) == ("ask", ["a.x"])  # always one


# --- branches ------------------------------------------------------------------------------------


def test_exact_alias_reuses_without_models(fake):
    s = suggest("Código postal")
    assert s.decision == "reuse" and s.key == "adreca.codi_postal" and s.decided_by == "exact"
    assert fake.requests == []


def test_decision_model_reuse(fake):
    fake.queue("decide", table(Telèfon=95.0, cap=5.0))
    s = suggest("Número de mòbil per localitzar-me")
    assert s.decision == "reuse" and s.key == "contacte.telefon" and s.decided_by == "decision_model"
    assert s.new is None and [r["model"] for r in fake.requests] == ["decide"]
    prompt = fake.requests[0]["messages"][0]["content"]
    assert prompt.startswith("Text: Número de mòbil") and "Opcions: " in prompt and key_naming.NONE_OPTION in prompt


def test_decision_model_new_generates_a_definition(fake):
    fake.queue("decide", table(cap=92.0))
    fake.queue("chat", "```json\n" + json.dumps(MATRICULA) + "\n```")
    s = suggest("La matrícula del meu cotxe")
    assert s.decision == "new" and s.generated_by == "chat_model" and s.candidates == []
    assert s.new.key == "vehicle.matricula" and "número de matrícula" in s.new.aliases


def test_ask_offers_candidates_and_a_proposal(fake):
    fake.queue("decide", table(Adreça=70.0, cap=30.0))
    fake.queue("chat", json.dumps({"namespace": "adreca", "name": "adreça notificacions",
                                   "label": "Adreça de notificació", "value_type": "string"}))
    s = suggest("Adreça on vull rebre les notificacions")
    assert s.decision == "ask" and [c.key for c in s.candidates] == ["adreca.via"]
    assert s.new.key == "adreca.adreca_notificacions" and s.probabilities["adreca.via"] == 0.7


def test_generated_id_that_exists_becomes_ask(fake):
    fake.queue("decide", table(cap=90.0))
    fake.queue("chat", json.dumps({"namespace": "identitat", "name": "nif", "label": "NIF"}))
    s = suggest("Identificador fiscal estranger")
    assert s.decision == "ask" and "identitat.nif" in [c.key for c in s.candidates]


def test_value_type_is_forced_and_filters_candidates(fake):
    fake.queue("decide", table(cap=90.0))
    fake.queue("chat", json.dumps({**MATRICULA, "value_type": "number"}))
    s = suggest("Família nombrosa general o especial", ValueType.DATE)
    assert s.new.value_type == ValueType.DATE
    assert all(c.value_type == ValueType.DATE for c in s.candidates)


# --- fallbacks -----------------------------------------------------------------------------------


def test_decision_falls_back_to_the_chat_model(fake):
    fake.queue("decide", "Ho sento, no ho sé.")
    fake.queue("chat", '{"choice": 1, "confidence": 0.97}')
    s = suggest("Número de mòbil per localitzar-me")
    assert s.decided_by == "chat_model" and s.decision == "reuse"
    assert s.key == s.candidates[0].key


def test_no_model_answers_gives_ask_and_a_slug(fake):
    fake.queue("decide", RuntimeError("down"))
    fake.queue("chat", RuntimeError("down"), RuntimeError("down"))
    s = suggest("Número de mòbil per localitzar-me")
    assert s.decision == "ask" and s.decided_by == "fallback" and 1 <= len(s.candidates) <= 3
    assert s.generated_by == "slug" and s.new.namespace == "altres"


def test_invalid_proposal_is_retried_once(fake):
    fake.queue("decide", table(cap=95.0))
    fake.queue("chat", json.dumps({**MATRICULA, "namespace": "cotxe"}), json.dumps(MATRICULA))
    s = suggest("La matrícula del meu cotxe")
    assert s.generated_by == "chat_model" and s.new.key == "vehicle.matricula"
    retry = fake.requests[-1]["messages"]
    assert retry[-1]["content"].startswith("La proposta no és vàlida")


def test_proposal_with_a_value_is_rejected(fake):
    fake.queue("decide", table(cap=95.0))
    leaky = {**MATRICULA, "description": "Matrícula 1234BCD."}
    fake.queue("chat", json.dumps(leaky), json.dumps(leaky))
    s = suggest("La matrícula del meu cotxe")
    assert s.generated_by == "slug" and "1234BCD" not in s.new.model_dump_json()


def test_without_api_key_no_model_is_called(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    s = suggest("El número de la meva targeta de transport metropolità")
    assert s.decided_by in ("fallback", "empty") and s.generated_by == "slug"
    assert s.new.key.startswith("altres.") and s.new.description.startswith("El número")


def test_fallback_slug_survives_odd_input():
    assert key_naming.fallback_proposal("de la 12", None).key == "altres.dada"
    long = key_naming.fallback_proposal("paraula " * 40, ValueType.NUMBER)
    assert len(long.label) <= 60 and long.value_type == ValueType.NUMBER


# --- privacy and HTTP ----------------------------------------------------------------------------


def test_no_prompt_contains_a_value(fake):
    with TestClient(app) as c:
        assert c.post("/api/vault/unlock", json={"password": "pw"}).status_code == 200
        c.post("/api/vault/entries", json={"key": "contacte.telefon", "value": "612345678"})
        c.post("/api/vault/entries", json={"key": "adreca.via", "value": "Carrer Secret 42"})
        fake.queue("decide", table(Telèfon=50.0, cap=50.0))
        fake.queue("chat", json.dumps({"namespace": "contacte", "name": "telefon feina",
                                       "label": "Telèfon de la feina"}))
        r = c.post("/api/vault/catalog/suggest", json={"description": "Telèfon de la feina"})
        assert r.status_code == 200 and r.json()["decision"] == "ask"
    sent = fake.prompts()
    assert sent and "612345678" not in sent and "Secret" not in sent


def test_description_with_a_value_is_refused_before_any_model(fake):
    with TestClient(app) as c:
        r = c.post("/api/vault/catalog/suggest", json={"description": "El meu DNI és 12345678Z"})
        assert r.status_code == 422 and "sembla contenir una dada" in r.json()["detail"]
    assert fake.requests == []


def test_http_suggest_saves_nothing(fake):
    fake.queue("decide", table(cap=95.0))
    fake.queue("chat", json.dumps(MATRICULA))
    before = len(catalog.catalog())
    with TestClient(app) as c:  # locked vault: metadata only
        r = c.post("/api/vault/catalog/suggest", json={"description": "La matrícula del meu cotxe"})
        assert r.status_code == 200
        body = r.json()
        assert body["decision"] == "new" and body["new"]["namespace"] == "vehicle"
        assert c.post("/api/vault/catalog", json=body["new"]).status_code == 201  # the confirm step
    assert len(catalog.catalog()) == before + 1


def test_learned_alias_gives_exact_reuse_next_time(fake):
    fake.queue("decide", table(Adreça=70.0, cap=30.0))
    fake.queue("chat", json.dumps({"namespace": "adreca", "name": "notificacions", "label": "Adreça de notificació"}))
    assert suggest("Adreça a efectes de notificació").decision == "ask"
    with TestClient(app) as c:  # the user answers "Sí, és Adreça"
        assert c.post("/api/vault/catalog/adreca.via/aliases",
                      json={"text": "Adreça a efectes de notificació"}).status_code == 200
    calls = len(fake.requests)
    s = suggest("Adreça a efectes de notificació")
    assert s.decision == "reuse" and s.key == "adreca.via" and s.decided_by == "exact"
    assert len(fake.requests) == calls  # no model call
