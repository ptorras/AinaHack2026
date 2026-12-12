"""Model API call logging (#117): one line per request, never its content."""

import importlib
import logging

import httpx
import openai
import pytest
from openai import DefaultHttpxClient, OpenAI

from app.agents.llm import LoggingHttpClient, describe
from app.vault.key_search import search_keys

SECRET = "Carrer Secret 42"


# The httpx that openai bundles (httpx2 in openai 3.x), not the one the app imports.
hx = importlib.import_module(DefaultHttpxClient.__mro__[1].__module__.split(".")[0])


def client_with(handler) -> OpenAI:
    return OpenAI(base_url="https://api.test/v1", api_key="k", max_retries=0,
                  http_client=LoggingHttpClient(transport=hx.MockTransport(handler)))


def test_describe_counts_without_content():
    req = httpx.Request("POST", "https://api.test/v1/embeddings",
                        json={"model": "qwen3-embedding", "input": ["a", SECRET]})
    assert describe(req) == "POST /embeddings model=qwen3-embedding inputs=2"
    chat = httpx.Request("POST", "https://api.test/v1/chat/completions",
                         json={"model": "catdecide-1", "messages": [{"role": "user", "content": SECRET}],
                               "stream": True})
    assert describe(chat) == "POST /chat/completions model=catdecide-1 messages=1 stream"


def test_each_call_is_logged_without_its_content(caplog):
    def reply(request):
        return hx.Response(200, json={"object": "list", "model": "qwen3-embedding",
                                         "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
                                         "usage": {"prompt_tokens": 1, "total_tokens": 1}})

    with caplog.at_level(logging.INFO, logger="app.api"):
        client_with(reply).embeddings.create(model="qwen3-embedding", input=[SECRET])
    lines = [r.getMessage() for r in caplog.records if r.name == "app.api"]
    assert len(lines) == 1 and lines[0].startswith("POST /embeddings model=qwen3-embedding inputs=1 → 200 in ")
    assert SECRET not in caplog.text


def test_errors_are_logged_as_warnings(caplog):
    def down(request):
        raise hx.ConnectError("refused")

    with caplog.at_level(logging.INFO, logger="app.api"), pytest.raises(openai.APIConnectionError):
        client_with(down).chat.completions.create(model="catdecide-1", messages=[{"role": "user", "content": SECRET}])
    [record] = [r for r in caplog.records if r.name == "app.api"]
    assert record.levelno == logging.WARNING and "ConnectError" in record.getMessage()
    assert SECRET not in caplog.text


def test_key_search_says_whether_embeddings_were_used(caplog):
    with caplog.at_level(logging.INFO, logger="app.vault.key_search"):
        search_keys("Telèfon mòbil", 3, dense=False)
    assert "key search: BM25 only (dense off); top contacte.telefon" in caplog.text
    assert "mòbil" not in caplog.text
