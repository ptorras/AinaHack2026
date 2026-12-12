"""Speech in and out of the chat (#32), through the same OpenAI-compatible endpoint as the LLM.

Speech-to-text: `whisper-large-v3-ca` (Catalan fine-tune, ~0.5 s per short question).
Text-to-speech: `matxa-tts-ca` (Catalan; takes the OpenAI voice names, each a different speaker).
An empty model in the settings switches that side off. Audio and text are never logged: the
API log (`llm.describe`) records only the endpoint and the model.
"""

import re

from app.agents import llm
from app.config import get_settings

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # ~5 min of 16 kHz mono WAV: far more than one question
MAX_SPEECH_CHARS = 3000  # ~2.5 min of speech; longer replies are cut at a sentence end


class SpeechUnavailable(RuntimeError):
    """That side of speech is switched off in the settings."""


def status() -> dict[str, bool]:
    s = get_settings()
    return {"stt": bool(s.stt_model), "tts": bool(s.tts_model)}


def transcribe(audio: bytes, filename: str, content_type: str) -> str:
    model = get_settings().stt_model
    if not model:
        raise SpeechUnavailable("stt")
    result = llm.client().audio.transcriptions.create(
        model=model, file=(filename, audio, content_type), language="ca"
    )
    return (result.text or "").strip()


def synthesize(text: str) -> bytes:
    """MP3 of `text` read aloud, after `speakable`."""
    s = get_settings()
    if not s.tts_model:
        raise SpeechUnavailable("tts")
    response = llm.client().audio.speech.create(
        model=s.tts_model, voice=s.tts_voice, input=speakable(text), response_format="mp3"
    )
    return response.read()


URL_RE = re.compile(r"https?://\S+")
MARKDOWN_RE = re.compile(r"\*\*|__|`|^#+\s*|^\s*[-*•]\s+", re.MULTILINE)
EMOJI_RE = re.compile(r"[☀-➿\U0001f000-\U0001faff️]")


def speakable(text: str) -> str:
    """The reply as it should sound: links become "l'enllaç" (a URL read letter by letter helps
    nobody; it stays on screen), markdown marks and emoji go, and very long replies are cut at
    the last sentence end before MAX_SPEECH_CHARS."""
    text = URL_RE.sub("l'enllaç", text)
    text = MARKDOWN_RE.sub("", text)
    text = EMOJI_RE.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n+\s*", "\n", text).strip()
    if len(text) > MAX_SPEECH_CHARS:
        cut = text[:MAX_SPEECH_CHARS]
        end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("? "), cut.rfind("! "))
        text = cut[: end + 1] if end > 0 else cut
    return text
