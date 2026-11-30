import json
import uuid
from typing import Any

from kira.assistant.conversations import sse
from kira.assistant.events import AnswerEvent

USER, CONVERSATION, MESSAGE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class FakeAnswer:
    def __init__(self, events: list[AnswerEvent], error: Exception | None = None) -> None:
        self.events, self.error, self.history = events, error, None

    async def stream(self, question: str, user_id: uuid.UUID, history: list[dict[str, str]]):
        self.history = history
        for event in self.events:
            yield event
        if self.error:
            raise self.error


FINAL = AnswerEvent(
    "final",
    {
        "answer": "Ba ngày [1].",
        "citations": [{"number": 1, "chunk_id": "p1", "filename": "quy-che.pdf"}],
        "metadata": {"search_query": "q", "sources": 1, "uncited": False},
    },
)
EVENTS = [
    AnswerEvent("status", {"stage": "searching"}),
    AnswerEvent("status", {"stage": "generating"}),
    AnswerEvent("token", {"text": "Ba ngày "}),
    AnswerEvent("token", {"text": "[1]."}),
    FINAL,
]


def _patch(monkeypatch, saved: list) -> None:
    async def history(conversation_id: Any, user_id: Any, db: Any) -> list[dict[str, str]]:
        return [{"role": "user", "content": "trước"}]

    async def save(*args: Any) -> tuple[uuid.UUID, uuid.UUID]:
        saved.append(args)
        return CONVERSATION, MESSAGE

    monkeypatch.setattr(sse, "load_conversation_history", history)
    monkeypatch.setattr(sse, "save_streamed_messages", save)


def _events(lines: list[str]) -> list[dict]:
    return [json.loads(line.removeprefix("data: ")) for line in lines]


async def test_stream_emits_status_tokens_citations_then_done_and_saves(monkeypatch) -> None:
    saved: list = []
    _patch(monkeypatch, saved)
    answer = FakeAnswer(EVENTS)

    lines = [
        line async for line in sse.stream_chat_events("Bao lâu?", USER, CONVERSATION, None, answer)
    ]

    events = _events(lines)
    assert [e["type"] for e in events] == [
        "status",
        "status",
        "token",
        "token",
        "citations",
        "done",
    ]
    assert events[4]["data"] == {"citations": FINAL.data["citations"]}
    assert events[5]["data"] == {"conversation_id": str(CONVERSATION), "message_id": str(MESSAGE)}
    assert all(line.endswith("\n\n") for line in lines)
    [args] = saved
    assert args[2:6] == (
        "Bao lâu?",
        ["Ba ngày [1]."],
        FINAL.data["citations"],
        FINAL.data["metadata"],
    )
    assert answer.history == [{"role": "user", "content": "trước"}]


async def test_a_failure_sends_a_safe_error_and_saves_nothing(monkeypatch) -> None:
    saved: list = []
    _patch(monkeypatch, saved)
    answer = FakeAnswer(EVENTS[:3], error=RuntimeError("upstream secret detail"))

    events = _events(
        [line async for line in sse.stream_chat_events("q", USER, CONVERSATION, None, answer)]
    )

    assert [e["type"] for e in events] == ["status", "status", "token", "error"]
    assert "secret" not in json.dumps(events)
    assert saved == []


async def test_a_client_disconnect_saves_nothing(monkeypatch) -> None:
    saved: list = []
    _patch(monkeypatch, saved)
    stream = sse.stream_chat_events("q", USER, CONVERSATION, None, FakeAnswer(EVENTS))

    assert json.loads((await anext(stream)).removeprefix("data: "))["type"] == "status"
    await stream.aclose()

    assert saved == []


async def test_a_new_conversation_has_no_history(monkeypatch) -> None:
    saved: list = []
    _patch(monkeypatch, saved)
    answer = FakeAnswer(EVENTS)

    [line async for line in sse.stream_chat_events("q", USER, None, None, answer)]

    assert answer.history == []


async def test_typed_result_is_published_only_after_save(monkeypatch) -> None:
    from unittest.mock import AsyncMock

    metadata = {"parts_version": 2, "parts": [{"text": "Diagram", "diagram": {"version_id": "v1"}}]}
    final = AnswerEvent("final", {"answer": "Diagram", "metadata": metadata, "citations": []})
    events = [
        AnswerEvent("status", {"stage": "tool"}),
        AnswerEvent("token", {"text": "Diagram"}, after_save=True),
        AnswerEvent("parts", {"version": 2, "parts": metadata["parts"]}, after_save=True),
        final,
    ]
    save = AsyncMock(return_value=(CONVERSATION, MESSAGE))
    monkeypatch.setattr(sse, "save_streamed_messages", save)
    stream = sse.stream_chat_events("q", USER, None, None, FakeAnswer(events))
    assert _events([await anext(stream)])[0]["type"] == "status"
    save.assert_not_awaited()
    assert _events([await anext(stream)])[0] == {"type": "token", "data": {"text": "Diagram"}}
    save.assert_awaited_once()
    assert [event["type"] for event in _events([line async for line in stream])] == [
        "parts",
        "citations",
        "done",
    ]


async def test_steps_stream_live_and_attachments_are_saved_on_the_question(monkeypatch) -> None:
    from unittest.mock import AsyncMock

    from kira.assistant.conversations.turns import TurnKey

    step = AnswerEvent("step", {"index": 0, "label": "Đọc tài liệu", "state": "running"})
    save = AsyncMock(return_value=(CONVERSATION, MESSAGE))
    monkeypatch.setattr(sse, "save_streamed_messages", save)
    monkeypatch.setattr(sse, "load_conversation_history", AsyncMock(return_value=[]))
    attachments = [{"id": "d1", "filename": "quy-trinh.md", "file_type": "md"}]
    key = TurnKey(MESSAGE, "digest")
    stream = sse.stream_chat_events(
        "q",
        USER,
        CONVERSATION,
        None,
        FakeAnswer([step, *EVENTS]),
        key=key,
        attachments=attachments,
    )
    assert _events([await anext(stream)])[0] == {"type": "step", "data": step.data}
    assert [e["type"] for e in _events([line async for line in stream])][-1] == "done"
    assert save.await_args.kwargs["user_metadata"] == {"attachments": attachments}
