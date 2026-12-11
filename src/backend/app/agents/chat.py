"""Chat agent (D10). Loop: system prompt + WorkspaceContext summary + history + redacted user
message → tool calls (max N rounds) → final answer + collected UI actions.

The system prompt must state: answer in the user's language (Catalan by default), cite official
source URLs, never ask the user to type personal data in the chat (use request_missing_values),
and only change the UI through ui_* tools.

Model notes (spike #8): use `llm.chat_model()` with reasoning on (default). Put the workspace state
as explicit ids in the system prompt (open procedure_id, modality_id, step ids, form_refs) and say
"this procedure" / "step sN" refer to them: without that the model asks or re-searches (7/13 vs
11/13 correct tool choices). Redact the user message first: the model echoes pasted IDs."""

from app.schemas import ChatRequest, ChatResponse


def respond(request: ChatRequest) -> ChatResponse:
    raise NotImplementedError
