"""Coordinate one user-scoped turn and emit canonical, host-rendered answers."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ValidationError

from kira.agent.actions import prepare_action
from kira.agent.registry import Plugin, Registry
from kira.agent.runtime import RemainingNotice, Runtime
from kira.agent.schemas import Part, TurnContext
from kira.chat.answer import AnswerEvent
from kira.chat.citations import MARKER

logger = logging.getLogger(__name__)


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
        display.append({**part.model_dump(mode="json", exclude={"citations"}), "text": text})
    return display, sources, "\n\n".join(p["text"] for p in display)


class TurnTools:
    def __init__(
        self, registry: Registry, context: TurnContext, max_calls: int, progress: asyncio.Queue
    ):
        self.allowed = registry.authorized(context.role)
        self.context, self.max_calls, self.progress = context, max_calls, progress
        self.calls = 0
        self.results: list[Part | None] = []
        self.replies: dict[tuple[str, str], asyncio.Future[dict]] = {}

    async def call(self, name: str, arguments: dict) -> dict:
        if name not in self.allowed or self.calls >= self.max_calls:
            raise ValueError("Tool unavailable or turn budget exhausted")
        self.calls += 1
        plugin = self.allowed[name]
        try:
            if set(arguments) - plugin.arguments.model_fields.keys():
                raise ValueError("Unexpected argument")
            args = plugin.arguments.model_validate(arguments)
        except (ValidationError, ValueError):
            return {
                "status": "invalid_arguments",
                "message": "Check the advertised argument schema and retry.",
            }

        key = (name, json.dumps(args.model_dump(mode="json"), sort_keys=True))
        if key in self.replies:
            return await asyncio.shield(self.replies[key])
        reply = self.replies[key] = asyncio.get_running_loop().create_future()
        index = len(self.results)
        self.results.append(None)
        self.progress.put_nowait(
            AnswerEvent("status", {"stage": "tool", "label": plugin.label or name})
        )
        try:
            part = await self._execute(plugin, args)
        except asyncio.CancelledError:
            reply.cancel()
            raise
        self.results[index] = part
        receipt = {"status": part.status, "part": index + 1}
        if part.summary:
            receipt["summary"] = part.summary
        reply.set_result(receipt)
        return receipt

    async def _execute(self, plugin: Plugin, args: BaseModel) -> Part:
        try:
            part = await plugin.handler(args, self.context)
            if part.plugin != plugin.name:
                raise ValueError("Mismatched result origin")
            return prepare_action(plugin, args, part, self.context.now)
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
        document_ids: tuple[UUID, ...] = (),
    ):
        self.document_ids = document_ids
        self.registry, self.runtime = registry, runtime
        self.role, self.conversation_id, self.max_calls = role, conversation_id, max_calls

    async def stream(
        self, question: str, user_id: UUID, history: list[dict[str, str]]
    ) -> AsyncGenerator[AnswerEvent, None]:
        context = TurnContext(
            user_id, self.conversation_id, self.role, history, datetime.now(UTC), self.document_ids
        )
        progress: asyncio.Queue[AnswerEvent | None] = asyncio.Queue()
        tools = TurnTools(self.registry, context, self.max_calls, progress)
        results = tools.results

        async def drive() -> str:
            try:
                return await self.runtime.run(
                    question, history, [p.spec() for p in tools.allowed.values()], tools.call
                )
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
                if not any(results):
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
        if isinstance(direct, RemainingNotice) and direct.strip() and not all_unavailable:
            parts.append(Part(plugin="agent", status=direct.status, text=direct.strip()))
        elif not parts:
            if not direct.strip() or tools.calls:
                raise RuntimeError("Agent returned no usable result")
            parts.append(Part(plugin="agent", text=direct.strip()))
        display, citations, answer = _assemble(parts)
        yield AnswerEvent("token", {"text": answer})
        yield AnswerEvent("parts", {"version": 1, "parts": display})
        yield AnswerEvent(
            "final",
            {
                "answer": answer,
                "citations": citations,
                "metadata": {"parts_version": 1, "parts": display},
                "sources": [hit for p in parts for hit in p.evidence],
            },
        )
