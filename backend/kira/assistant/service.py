"""Coordinate one user-scoped turn and emit canonical, host-rendered answers."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError

from kira.assistant.actions.service import prepare_action
from kira.assistant.citations import MARKER
from kira.assistant.diagrams import DiagramBasis, SavedDiagram
from kira.assistant.errors import ContextUnavailableError
from kira.assistant.events import AnswerEvent
from kira.assistant.harness.runtime import (
    FRAME_LIMIT,
    RemainingNotice,
    Runtime,
    remote_call_deadline,
)
from kira.assistant.registry import Plugin, Registry
from kira.assistant.schemas import Part, TurnContext
from kira.assistant.scope import TurnScope, describe_read

logger = logging.getLogger(__name__)

INVALID_ARGUMENTS = "Gọi sai tham số, đang thử lại"
STOPPED = (
    "Chưa hoàn tất yêu cầu: mô hình dừng lại trước khi tạo kết quả. "
    "Xem các bước đã thực hiện ở trên, rồi thử lại hoặc nói rõ hơn điều bạn cần."
)


def _assemble(parts: list[Part]) -> tuple[list[dict], list[dict], str]:
    display, sources = [], []
    for part in parts:
        numbers = {}
        for ref in part.citations:
            number = len(sources) + 1
            numbers[ref["number"]] = number
            sources.append({**ref, "number": number})
        text = part.text
        if numbers:

            def reindex(match, numbers=numbers):
                ids = [int(n) for n in match[2].split(",")]
                return match[1] + "".join(f"[{numbers[n]}]" for n in ids if n in numbers)

            text = MARKER.sub(reindex, text)
        dump = part.model_dump(mode="json", by_alias=True, exclude={"citations"})
        if dump["diagram"] is None:
            del dump["diagram"]
        display.append({**dump, "text": text})
    return display, sources, "\n\n".join(p["text"] for p in display)


def _inline_schema(value: object, definitions: dict) -> object:
    if isinstance(value, list):
        return [_inline_schema(item, definitions) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        return _inline_schema(definitions[value["$ref"].split("/")[-1]], definitions)
    return {key: _inline_schema(item, definitions) for key, item in value.items() if key != "$defs"}


def _failed_diagram_outline(arguments: dict) -> str:
    nodes = arguments.get("nodes")
    if not isinstance(nodes, list):
        return ""
    labels = [
        node["label"].strip()[:120]
        for node in nodes[:40]
        if isinstance(node, dict) and isinstance(node.get("label"), str) and node["label"].strip()
    ]
    return "\n".join(f"- {label}" for label in labels)


def _step_detail(part: Part) -> str:
    """One line on what a tool call returned, for the user following the turn."""
    if part.status != "success":
        return part.text[:200]
    if part.context_data is not None:
        return describe_read(part.context_data)
    if part.diagram_result is not None:
        return part.diagram_result.graph.title
    return f"{len(part.citations)} nguồn" if part.citations else ""


def _context_available(kind: str, scope: TurnScope) -> bool:
    if kind == "diagram":
        return bool(scope.parents)
    return bool(scope.selected_documents)


class TurnTools:
    def __init__(
        self, registry: Registry, context: TurnContext, max_calls: int, progress: asyncio.Queue
    ):
        available = registry.authorized(context.role)
        scope = context.scope
        self.allowed = {
            key: plugin
            for key, plugin in available.items()
            if plugin.context_kind is None
            or scope is not None
            and _context_available(plugin.context_kind, scope)
        }
        self.context, self.max_calls, self.progress = context, max_calls, progress
        self.calls = 0
        self.draft_outline = ""
        # What each tool call did, streamed as `step` events and saved with the answer.
        self.steps: list[dict] = []
        self.results: list[Part | None] = []
        self.replies: dict[tuple[str, str], asyncio.Future[dict]] = {}

    def advertise(self, remote: list[Plugin]) -> list[dict]:
        specs = [self._spec(plugin) for plugin in self.allowed.values()]
        if self.context.scope and self.context.scope.private:
            return specs
        # The MCP list response must fit in a single bridge frame, including JSON separators.
        schemas = [spec["function"] for spec in specs]
        used = len(json.dumps({"tools": schemas}, ensure_ascii=False).encode())
        for plugin in remote:
            if plugin.name in self.allowed:
                logger.warning("Skipping conflicting MCP tool %s", plugin.name)
                continue
            spec = plugin.spec()
            size = 2 + len(json.dumps(spec["function"], ensure_ascii=False).encode())
            if used + size > FRAME_LIMIT:
                logger.warning("Skipping MCP tool %s exceeding turn catalog budget", plugin.name)
                continue
            used += size
            specs.append(spec)
            self.allowed[plugin.name] = plugin
        return specs

    def _step(self, plugin: Plugin, state: str, detail: str = "", index: int | None = None) -> int:
        entry = {"label": plugin.label or plugin.name, "state": state, "detail": detail}
        if index is None:
            index = len(self.steps)
            self.steps.append(entry)
        else:
            self.steps[index] = entry
        self.progress.put_nowait(AnswerEvent("step", {"index": index, **entry}))
        return index

    @staticmethod
    def _spec(plugin: Plugin) -> dict:
        spec = plugin.spec()
        if plugin.diagram_basis:
            schema = spec["function"]["parameters"]
            basis = DiagramBasis.model_json_schema()
            basis["description"] = (
                "Host context. kind=message for inline descriptions, kind=documents with "
                "reads from read_ref, or kind=revision with the loaded parent_version_id."
            )
            schema["properties"]["basis"] = basis
            spec["function"]["parameters"] = _inline_schema(schema, schema.get("$defs", {}))
        return spec

    async def call(self, name: str, arguments: dict) -> dict:
        if name not in self.allowed or self.calls >= self.max_calls:
            raise ValueError("Tool unavailable or turn budget exhausted")
        self.calls += 1
        plugin = self.allowed[name]
        basis = None
        try:
            if plugin.diagram_basis and "basis" in arguments:
                arguments = arguments.copy()
                basis = DiagramBasis.model_validate(arguments.pop("basis"))
            if plugin.remote_schema is not None:
                args = await asyncio.to_thread(plugin.validate_arguments, arguments)
            else:
                args = plugin.validate_arguments(arguments)
        except ValidationError as exc:
            if plugin.diagram_basis:
                self.draft_outline = _failed_diagram_outline(arguments) or self.draft_outline
            error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
            location = ".".join(map(str, error["loc"]))
            message = f"{location}: {error['msg']}" if location else error["msg"]
            self._step(plugin, "failed", INVALID_ARGUMENTS)
            return {"status": "invalid_arguments", "message": message[:250]}
        except ValueError:
            self._step(plugin, "failed", INVALID_ARGUMENTS)
            return {"status": "invalid_arguments", "message": "Check the advertised schema."}

        key = (
            name,
            json.dumps(
                [args.model_dump(mode="json"), basis.model_dump(mode="json") if basis else None],
                sort_keys=True,
            ),
        )
        if key in self.replies:
            return await asyncio.shield(self.replies[key])
        reply = self.replies[key] = asyncio.get_running_loop().create_future()
        index = len(self.results)
        self.results.append(None)
        self.progress.put_nowait(
            AnswerEvent("status", {"stage": "tool", "label": plugin.label or name})
        )
        step = self._step(plugin, "running")
        try:
            part = await self._execute(plugin, args, basis)
        except asyncio.CancelledError:
            reply.cancel()
            raise
        self._step(
            plugin, "done" if part.status == "success" else "failed", _step_detail(part), step
        )
        receipt: dict
        if part.context_data is not None or part.status == "clarification" and plugin.diagram_basis:
            receipt = {"status": part.status, "context": part.context_data, "message": part.text}
        else:
            self.results[index] = part
            receipt = {"status": part.status, "part": index + 1}
        if part.summary:
            receipt["summary"] = part.summary
        reply.set_result(receipt)
        return receipt

    async def _execute(self, plugin: Plugin, args: BaseModel, basis: DiagramBasis | None) -> Part:
        scope = self.context.scope
        try:
            if scope is not None:
                if plugin.remote_schema is not None and scope.private:
                    raise PermissionError("Remote tool cannot receive managed private context")
                if plugin.context_kind or plugin.private_results:
                    scope.private = scope.exposed_private = True
            parent, sources = (
                await scope.diagram_sources(basis) if scope and plugin.diagram_basis else (None, [])
            )
            deadline = remote_call_deadline.get() if plugin.remote_schema is not None else None
            async with asyncio.timeout_at(deadline):
                part = await plugin.handler(args, self.context)
            if part.plugin != plugin.name or part.diagram is not None:
                raise ValueError("Mismatched result origin or identity")
            if part.diagram_result is not None:
                if part.status != "success" or plugin.effect != "read":
                    raise ValueError("Invalid typed result")
                diagram = SavedDiagram(
                    version_id=uuid4(),
                    parent_version_id=parent,
                    graph=part.diagram_result.graph,
                    source_refs=sources,
                )
                part = part.model_copy(update={"diagram": diagram})
            return prepare_action(plugin, args, part, self.context.now)
        except ContextUnavailableError as exc:
            return Part(plugin=plugin.name, status="clarification", format="text", text=str(exc))
        except Exception as exc:
            logger.warning("Agent tool %s failed (%s)", plugin.name, type(exc).__name__)
            return Part(
                plugin=plugin.name,
                status="unavailable",
                text=f"{plugin.label or plugin.name}: tạm thời không thể lấy kết quả.",
            )


class AgentChat:
    def __init__(
        self,
        registry: Registry,
        runtime: Runtime,
        role: str = "user",
        conversation_id: UUID | None = None,
        max_calls: int = 8,
        connections: Callable[[str], list[Plugin]] | None = None,
    ):
        self.connections = connections
        self.registry, self.runtime = registry, runtime
        self.role, self.conversation_id, self.max_calls = role, conversation_id, max_calls

    async def stream(
        self,
        question: str,
        user_id: UUID,
        history: list[dict[str, str]],
        *,
        scope: TurnScope | None = None,
    ) -> AsyncGenerator[AnswerEvent, None]:
        context = TurnContext(
            user_id, self.conversation_id, self.role, history, datetime.now(UTC), scope
        )
        progress: asyncio.Queue[AnswerEvent | None] = asyncio.Queue()
        tools = TurnTools(self.registry, context, self.max_calls, progress)
        results = tools.results

        async def drive() -> str:
            try:
                remote = self.connections(context.role) if self.connections else []
                args = (question, history, tools.advertise(remote), tools.call)
                context_data = scope.model_context() if scope else ""
                if context_data:
                    return await self.runtime.run(*args, context_data=context_data)
                return await self.runtime.run(*args)
            finally:
                progress.put_nowait(None)

        yield AnswerEvent("status", {"stage": "generating"})
        task = asyncio.create_task(drive())
        try:
            while (event := await progress.get()) is not None:
                yield event
            try:
                direct = await task
            except Exception:
                if not any(results) and not (scope and scope.read_problem):
                    raise
                results.append(
                    Part(
                        plugin="agent",
                        status="unavailable",
                        text="Chưa thể hoàn tất các phần còn lại của yêu cầu.",
                    )
                )
                direct = ""
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        parts: list[Part] = []
        for result in results:
            if result is not None and result not in parts:
                parts.append(result)
        # An upstream outage is not evidence of absence. Only the host describes a turn
        # in which every attempted tool was unavailable.
        all_unavailable = bool(parts) and all(part.status == "unavailable" for part in parts)
        if (
            isinstance(direct, RemainingNotice)
            and direct.strip()
            and (not all_unavailable or direct.status == "outline")
        ):
            if direct.status == "outline":
                parts.append(Part(plugin="agent", format="text", text=f"Dàn ý\n{direct.strip()}"))
            else:
                parts.append(Part(plugin="agent", status=direct.status, text=direct.strip()))
        if scope and scope.read_problem:
            parts.append(
                Part(plugin="agent", status="missing", format="text", text=scope.read_problem)
            )
        if tools.draft_outline and not any(
            part.diagram or part.text.startswith("Dàn ý") for part in parts
        ):
            parts.append(
                Part(
                    plugin="agent",
                    format="text",
                    status="unavailable",
                    text=f"Chưa tạo được sơ đồ hoàn chỉnh.\nDàn ý từ lượt này\n{tools.draft_outline}",
                )
            )
        if not parts and tools.calls and not direct.strip():
            # The saved steps show how far the turn got; say that it stopped instead of failing.
            parts.append(Part(plugin="agent", status="unavailable", format="text", text=STOPPED))
        if not parts:
            if not direct.strip():
                raise RuntimeError("Agent returned no usable result")
            parts.append(Part(plugin="agent", text=direct.strip()))
        display, citations, answer = _assemble(parts)
        version = 2 if any(part.diagram for part in parts) else 1
        yield AnswerEvent("token", {"text": answer}, after_save=version == 2)
        yield AnswerEvent("parts", {"version": version, "parts": display}, after_save=version == 2)
        yield AnswerEvent(
            "final",
            {
                "answer": answer,
                "citations": citations,
                "metadata": {"parts_version": version, "parts": display, "steps": tools.steps},
                "sources": [hit for p in parts for hit in p.evidence],
            },
        )
