import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.agents import chat
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def respond(body: ChatRequest):
    return chat.respond(body)


@router.post("/stream")
def stream(body: ChatRequest):
    """The same turn as `POST /chat`, as server-sent events (#112): thinking, tool, delta, reset,
    then done with the ChatResponse. See `chat.events`."""

    def sse():
        for event in chat.events(body):
            if event["type"] == "done":
                event = {"type": "done", "response": event["response"].model_dump(mode="json")}
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
