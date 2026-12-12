"""Speech endpoints (#32): transcription and synthesis through a fake client, and `speakable`."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents import llm, speech
from app.config import get_settings
from app.main import app


class FakeAudio:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail
        self.audio = SimpleNamespace(
            transcriptions=SimpleNamespace(create=self._transcribe),
            speech=SimpleNamespace(create=self._speak),
        )

    def _transcribe(self, **kw):
        if self.fail:
            raise ConnectionError
        self.calls.append(("stt", kw))
        return SimpleNamespace(text="  Com demano el bo social?  ")

    def _speak(self, **kw):
        if self.fail:
            raise ConnectionError
        self.calls.append(("tts", kw))
        return SimpleNamespace(read=lambda: b"ID3fake-mp3")


@pytest.fixture
def fake(monkeypatch):
    f = FakeAudio()
    monkeypatch.setattr(llm, "client", lambda: f)
    return f


@pytest.fixture
def api():
    return TestClient(app)


def test_status_reports_both_sides(api):
    assert api.get("/api/speech").json() == {"stt": True, "tts": True}


def test_transcribe_sends_catalan_and_trims(api, fake):
    res = api.post("/api/speech/transcribe", files={"file": ("q.wav", b"RIFFdata", "audio/wav")})
    assert res.status_code == 200
    assert res.json() == {"text": "Com demano el bo social?"}
    kind, kw = fake.calls[0]
    assert kind == "stt" and kw["model"] == get_settings().stt_model and kw["language"] == "ca"
    assert kw["file"] == ("q.wav", b"RIFFdata", "audio/wav")


def test_transcribe_rejects_empty_audio(api, fake):
    res = api.post("/api/speech/transcribe", files={"file": ("q.wav", b"", "audio/wav")})
    assert res.status_code == 422 and not fake.calls


def test_synthesize_returns_mp3_of_speakable_text(api, fake):
    res = api.post("/api/speech/synthesize", json={"text": "Mira **aquí**: https://web.gencat.cat/x 🙂"})
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/mpeg" and res.content == b"ID3fake-mp3"
    _, kw = fake.calls[0]
    assert kw["input"] == "Mira aquí: l'enllaç"
    assert kw["voice"] == get_settings().tts_voice and kw["response_format"] == "mp3"


def test_endpoint_failure_is_502(api, monkeypatch):
    monkeypatch.setattr(llm, "client", lambda: FakeAudio(fail=True))
    assert api.post("/api/speech/synthesize", json={"text": "Hola"}).status_code == 502
    res = api.post("/api/speech/transcribe", files={"file": ("q.wav", b"x", "audio/wav")})
    assert res.status_code == 502


def test_switched_off_is_503(api, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "tts_model", "")
    monkeypatch.setattr(get_settings(), "stt_model", "")
    assert api.get("/api/speech").json() == {"stt": False, "tts": False}
    assert api.post("/api/speech/synthesize", json={"text": "Hola"}).status_code == 503
    assert api.post("/api/speech/transcribe", files={"file": ("q.wav", b"x", "audio/wav")}).status_code == 503
    assert not fake.calls


def test_speakable_strips_lists_and_cuts_long_text():
    assert speech.speakable("## Passos\n- Primer\n- Segon") == "Passos\nPrimer\nSegon"
    long = "Una frase prou llarga per omplir. " * 200
    out = speech.speakable(long)
    assert len(out) <= speech.MAX_SPEECH_CHARS and out.endswith(".")
