from fastapi import APIRouter

from app.agents import chat
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def respond(body: ChatRequest):
    return chat.respond(body)
