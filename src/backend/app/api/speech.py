"""Speech for the chat (#32): `/speech/transcribe` (audio → text) and `/speech/synthesize`
(text → MP3). The transcript goes back to the input box, never straight to the agent: the user
sees what was understood before sending it."""

import logging

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.agents import speech

router = APIRouter(prefix="/speech", tags=["speech"])
log = logging.getLogger("app.speech")


class Transcript(BaseModel):
    text: str


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1)


@router.get("")
def status() -> dict[str, bool]:
    """Which sides are on, so the UI shows only the buttons that work."""
    return speech.status()


@router.post("/transcribe", response_model=Transcript)
async def transcribe(file: UploadFile):
    audio = await file.read()
    if not audio:
        raise HTTPException(422, "L'enregistrament és buit")
    if len(audio) > speech.MAX_AUDIO_BYTES:
        raise HTTPException(413, "L'enregistrament és massa llarg")
    try:
        text = speech.transcribe(audio, file.filename or "audio.wav", file.content_type or "audio/wav")
    except speech.SpeechUnavailable:
        raise HTTPException(503, "El reconeixement de veu no està activat") from None
    except Exception as e:  # noqa: BLE001 (the endpoint is down or refused: tell the user, keep typing)
        log.warning("transcription failed: %s", type(e).__name__)
        raise HTTPException(502, "No s'ha pogut transcriure l'àudio") from None
    return Transcript(text=text)


@router.post("/synthesize")
def synthesize(body: SpeakRequest):
    try:
        audio = speech.synthesize(body.text)
    except speech.SpeechUnavailable:
        raise HTTPException(503, "La lectura en veu alta no està activada") from None
    except Exception as e:  # noqa: BLE001
        log.warning("speech synthesis failed: %s", type(e).__name__)
        raise HTTPException(502, "No s'ha pogut generar l'àudio") from None
    return Response(content=audio, media_type="audio/mpeg")
