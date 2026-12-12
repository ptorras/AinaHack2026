"""OpenAI-compatible client for the BSC hackathon endpoint (D13).

Every request through it (chat, embeddings, rerank) is logged on `app.api`: endpoint, model,
number of inputs, status and time. Never the content: prompts, inputs and outputs stay out of
the log (#117).
"""

import json
import logging
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import TypeVar

from openai import DefaultHttpxClient, OpenAI

from app.config import get_settings

# A call that hangs should fail in a minute, not after the library's default 10 minutes and two
# silent retries: callers degrade gracefully (no explanations, deterministic plan).
TIMEOUT_S = 60
MAX_RETRIES = 1
PARALLEL = 4  # concurrent calls for batched work (field explanations, mapping)

T = TypeVar("T")
R = TypeVar("R")

api_log = logging.getLogger("app.api")


def describe(request) -> str:
    """`POST /embeddings model=qwen3-embedding inputs=1`: what was asked, without the content."""
    path = request.url.path.removeprefix("/v1")
    try:
        body = json.loads(request.content or b"{}")
    except Exception:  # noqa: BLE001 (not JSON, or a streamed body not read yet: log without counts)
        body = {}
    parts = [f"{request.method} {path}"]
    if isinstance(body, dict):
        if model := body.get("model"):
            parts.append(f"model={model}")
        for field, name in (("input", "inputs"), ("messages", "messages"), ("documents", "documents")):
            if field in body:
                value = body[field]
                parts.append(f"{name}={len(value) if isinstance(value, list) else 1}")
        if body.get("stream"):
            parts.append("stream")
    return " ".join(parts)


class LoggingHttpClient(DefaultHttpxClient):
    """openai's own HTTP client (it bundles its own httpx), logging each request with its status
    and time (time to headers for streamed replies). Each retry is its own line."""

    def send(self, request, **kwargs):
        what, start = describe(request), time.perf_counter()
        try:
            response = super().send(request, **kwargs)
        except Exception as e:
            api_log.warning("%s → %s after %.2fs", what, type(e).__name__, time.perf_counter() - start)
            raise
        level = logging.INFO if response.status_code < 400 else logging.WARNING
        api_log.log(level, "%s → %d in %.2fs", what, response.status_code, time.perf_counter() - start)
        return response


@lru_cache
def client() -> OpenAI:
    s = get_settings()
    return OpenAI(
        base_url=s.llm_base_url,
        api_key=s.llm_api_key or "missing",
        timeout=TIMEOUT_S,
        max_retries=MAX_RETRIES,
        http_client=LoggingHttpClient(),
    )


def parallel_map(fn: Callable[[T], R], items: Iterable[T]) -> list[R]:
    """Run independent LLM batches concurrently, results in input order."""
    items = list(items)
    if len(items) <= 1:
        return [fn(i) for i in items]
    with ThreadPoolExecutor(max_workers=min(PARALLEL, len(items))) as pool:
        return list(pool.map(fn, items))


def chat_model() -> str:
    return get_settings().llm_model


def extraction_model() -> str:
    s = get_settings()
    return s.llm_extraction_model or s.llm_model
