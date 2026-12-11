#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["openai>=1.40"]
# ///
"""Quick smoke test for the hackathon LLM (OpenAI-compatible endpoint).

Reads LLM_BASE_URL, LLM_MODEL, LLM_API_KEY from env or src/backend/.env.

  uv run src/backend/scripts/test_llm.py                 # default prompt
  uv run src/backend/scripts/test_llm.py "Hola, qui ets?"
  uv run src/backend/scripts/test_llm.py --tools         # function-calling test
  uv run src/backend/scripts/test_llm.py --chat          # interactive REPL
  uv run src/backend/scripts/test_llm.py --models        # list served models
"""
import argparse
import json
import os
import sys
from pathlib import Path

from openai import OpenAI

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


TOOLS = [{
    "type": "function",
    "function": {
        "name": "search_procedure",
        "description": "Search the catalogue of public administration procedures.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What the citizen wants to do"},
                "region": {"type": "string", "description": "e.g. Catalunya, Barcelona"},
            },
            "required": ["query"],
        },
    },
}]


def main() -> None:
    load_env()
    p = argparse.ArgumentParser()
    p.add_argument("prompt", nargs="?", default="Explica en dues frases què és el padró municipal.")
    p.add_argument("--tools", action="store_true", help="test function calling")
    p.add_argument("--chat", action="store_true", help="interactive multi-turn chat")
    p.add_argument("--models", action="store_true", help="list models and exit")
    p.add_argument("--no-stream", action="store_true")
    p.add_argument("--temperature", type=float, default=0.3)
    p.add_argument("--max-tokens", type=int, default=512)
    a = p.parse_args()

    key = os.environ.get("LLM_API_KEY")
    if not key:
        sys.exit(f"LLM_API_KEY not set (env or {ENV_FILE})")
    client = OpenAI(
        base_url=os.environ.get("LLM_BASE_URL", "https://hackathon-api.applied-intelligence.bsc.es/v1"),
        api_key=key,
    )
    model = os.environ.get("LLM_MODEL", "langtech-innovation/Prelude-9B-fc-evo-2611")

    if a.models:
        for m in client.models.list():
            print(m.id)
        return

    opts = dict(model=model, temperature=a.temperature, max_tokens=a.max_tokens)

    if a.tools:
        prompt = a.prompt
        if prompt == p.get_default("prompt"):
            prompt = "Vull empadronar-me a Barcelona, quin tràmit he de fer?"
        r = client.chat.completions.create(messages=[{"role": "user", "content": prompt}], tools=TOOLS, **opts)
        msg = r.choices[0].message
        print("content:", msg.content)
        for tc in msg.tool_calls or []:
            print(f"tool_call: {tc.function.name}({tc.function.arguments})")
        if not msg.tool_calls:
            print("(no tool call)")
        print("usage:", r.usage)
        return

    def ask(messages: list) -> str:
        if a.no_stream:
            r = client.chat.completions.create(messages=messages, **opts)
            out = r.choices[0].message.content or ""
            print(out)
            return out
        out = []
        for chunk in client.chat.completions.create(messages=messages, stream=True, **opts):
            if chunk.choices and (d := chunk.choices[0].delta.content):
                print(d, end="", flush=True)
                out.append(d)
        print()
        return "".join(out)

    if a.chat:
        messages = []
        while True:
            try:
                u = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not u:
                continue
            messages.append({"role": "user", "content": u})
            messages.append({"role": "assistant", "content": ask(messages)})
        return

    ask([{"role": "user", "content": a.prompt}])


if __name__ == "__main__":
    main()
