"""Resolve administrator-installed capabilities and keep executors outside model-visible tools."""

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from kira.assistant.mcp.schema import validate_remote_value
from kira.assistant.schemas import Part, TurnContext


@dataclass(frozen=True)
class Plugin:
    name: str
    description: str
    arguments: type[BaseModel]
    handler: Callable[[Any, TurnContext], Awaitable[Part]]
    roles: tuple[str, ...] = ("user", "admin")
    label: str = ""
    effect: Literal["read", "prepare"] = "read"
    execute: Callable[[Any, TurnContext, UUID], Awaitable[None]] | None = None
    idempotent: bool = False
    reconcile: (
        Callable[[Any, TurnContext, UUID], Awaitable[Literal["completed", "not_sent", "unknown"]]]
        | None
    ) = None

    remote_schema: dict | None = None
    native_name: str | None = None
    diagram_basis: bool = False
    # Host context tools, advertised only when the turn scope has that context:
    # "document" reads selected or discovered files, "document_search" discovers files.
    context_kind: Literal["document", "document_search", "diagram"] | None = None
    # Results carry the owner's private content, so later remote calls in the turn are refused.
    private_results: bool = False
    # Module-level hint for the Harness worker: (question, context_data, tools) -> (first, next).
    route: Callable[..., tuple[str | None, Callable | None]] | None = None

    def validate_arguments(self, arguments: dict) -> BaseModel:
        if self.remote_schema is not None:
            validate_remote_value(self.remote_schema, arguments)
        elif set(arguments) - self.arguments.model_fields.keys():
            raise ValueError("Unexpected argument")
        return self.arguments.model_validate(arguments)

    def spec(self) -> dict:
        schema = self.remote_schema
        if schema is None:
            schema = self.arguments.model_json_schema()
            schema["additionalProperties"] = False
        return {
            **({"remote": True} if self.remote_schema is not None else {}),
            **(
                {"route": f"{self.route.__module__}:{self.route.__qualname__}"}
                if self.route
                else {}
            ),
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


class Registry:
    def __init__(self, plugins: Sequence[Plugin]):
        self._plugins: dict[str, Plugin] = {}
        for plugin in plugins:
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", plugin.name):
                raise ValueError(f"Invalid agent plugin name: {plugin.name}")
            valid_effect = (
                plugin.effect == "read"
                and plugin.execute is None
                and plugin.reconcile is None
                or plugin.effect == "prepare"
                and callable(plugin.execute)
                and (plugin.idempotent or callable(plugin.reconcile))
            )
            if plugin.name in self._plugins or not valid_effect:
                raise ValueError(f"Duplicate or unsupported agent capability: {plugin.name}")
            self._plugins[plugin.name] = plugin

    @classmethod
    def load(cls, modules: str, services: object) -> "Registry":
        plugins = []
        for name in (part.strip() for part in modules.split(",") if part.strip()):
            try:
                module = import_module(name)
                factory = getattr(module, "create_all", module.create)
                created = factory(services)
                entries = (created,) if isinstance(created, Plugin) else created
                if not isinstance(entries, tuple) or not entries:
                    raise TypeError("create must return a Plugin or a nonempty tuple of plugins")
                for plugin in entries:
                    if not isinstance(plugin, Plugin):
                        raise TypeError("Invalid plugin")
                    plugin.spec()
                plugins.extend(entries)
            except Exception as exc:
                raise ValueError(f"Cannot initialize agent plugin {name}") from exc
        return cls(plugins)

    def private_names(self) -> set[str]:
        return {name for name, plugin in self._plugins.items() if plugin.private_results}

    def authorized(self, role: str) -> dict[str, Plugin]:
        return {name: plugin for name, plugin in self._plugins.items() if role in plugin.roles}
