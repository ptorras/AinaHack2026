"""Agent tool registry (D4). Each tool: an OpenAI function schema + a Python handler that
returns JSON-serialisable data. Tools may only call metadata functions of the vault (see
vault/service.py). `ui_*` tools do not act; they are collected and returned to the frontend as
UIAction objects.

    @tool("search_procedures", "Search the catalogue of procedures", {...json schema...})
    def search_procedures(query: str, ...): ...
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    is_ui_action: bool = False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict[str, Any], *, ui_action: bool = False):
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        REGISTRY[name] = Tool(name, description, parameters, fn, ui_action)
        return fn

    return decorator


# TODO(agent tools issue): register search_procedures, get_procedure, get_flow, list_vault_keys,
# propose_fill_plan, request_missing_values and one ui_* tool per UIActionType.
