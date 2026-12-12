"""OpenAI-compatible client for the BSC hackathon endpoint (D13)."""

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import TypeVar

from openai import OpenAI

from app.config import get_settings

# A call that hangs should fail in a minute, not after the library's default 10 minutes and two
# silent retries: callers degrade gracefully (no explanations, deterministic plan).
TIMEOUT_S = 60
MAX_RETRIES = 1
PARALLEL = 4  # concurrent calls for batched work (field explanations, mapping)

T = TypeVar("T")
R = TypeVar("R")


@lru_cache
def client() -> OpenAI:
    s = get_settings()
    return OpenAI(
        base_url=s.llm_base_url,
        api_key=s.llm_api_key or "missing",
        timeout=TIMEOUT_S,
        max_retries=MAX_RETRIES,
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
