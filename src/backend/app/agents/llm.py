"""OpenAI-compatible client for the BSC hackathon endpoint (D13)."""

from functools import lru_cache

from openai import OpenAI

from app.config import get_settings


@lru_cache
def client() -> OpenAI:
    s = get_settings()
    return OpenAI(base_url=s.llm_base_url, api_key=s.llm_api_key or "missing")


def chat_model() -> str:
    return get_settings().llm_model


def extraction_model() -> str:
    s = get_settings()
    return s.llm_extraction_model or s.llm_model
