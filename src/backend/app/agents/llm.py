"""OpenAI-compatible client for the BSC hackathon endpoint (D13).

Every request through it (chat, embeddings, rerank) is logged on `app.api`: endpoint, model,
number of inputs, status and time. Never the content: prompts, inputs and outputs stay out of
the log (#117).
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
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


# The fill panel waits on mapping, explanations and the overview (#181). A healthy call takes
# 1-4 s; the endpoint sometimes hangs, so those calls give up much sooner than TIMEOUT_S.
PANEL_TIMEOUT_S = 20  # pass as `timeout=` to create()


# Disk cache of validated answers for value-free prompts (#181): the same form shows its fields
# at once, also after a restart (demos). Keyed by model + exact prompt, so a changed prompt or
# model simply misses. Only callers whose prompts hold no personal data may use it.
_cache_lock = threading.Lock()
_cache: dict[str, str] | None = None


def _cache_file() -> Path:
    return get_settings().data_path / "llm_cache.json"


def _load() -> dict[str, str]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_cache_file().read_text())
        except (OSError, ValueError):
            _cache = {}
    return _cache


def prompt_key(model: str, messages: list[dict]) -> str:
    raw = json.dumps([model, messages], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def cached_answer(key: str) -> str | None:
    if not get_settings().llm_cache:
        return None
    with _cache_lock:
        return _load().get(key)


def remember_answer(key: str, content: str) -> None:
    """Store an answer the caller has validated. A failed write only costs the next call."""
    if not get_settings().llm_cache:
        return
    with _cache_lock:
        cache = _load()
        cache[key] = content
        try:
            path = _cache_file()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False))
            tmp.replace(path)
        except OSError:
            api_log.warning("llm cache: write failed")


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
