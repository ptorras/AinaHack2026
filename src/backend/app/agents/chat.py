"""Chat agent (D10). Loop: system prompt + WorkspaceContext summary + history + redacted user
message → tool calls (max N rounds) → final answer + collected UI actions.

The system prompt must state: answer in the user's language (Catalan by default), cite official
source URLs, never ask the user to type personal data in the chat (use request_missing_values),
and only change the UI through ui_* tools."""

from app.schemas import ChatRequest, ChatResponse


def respond(request: ChatRequest) -> ChatResponse:
    raise NotImplementedError
