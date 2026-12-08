"""Test-only read plugin, exercised by module configuration through chat and message persistence."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import BaseModel
from qdrant_client import AsyncQdrantClient
from sqlalchemy import JSON, Column, MetaData, Table, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from kira.assistant.conversations.repository import get_recent_owned_messages
from kira.assistant.conversations.sse import stream_chat_events
from kira.assistant.registry import Plugin, Registry
from kira.assistant.schemas import Part
from kira.assistant.service import AgentChat
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.search.service import SearchDocuments
from kira.capabilities.knowledge.search.sparse import encode_document
from kira.capabilities.services import Services
from kira.config import Settings
from kira.db.models import Conversation, Message
from kira.providers.vector_store import QdrantVectorStore, VectorDocument

READ_MODULES = "kira.capabilities.knowledge.plugin,kira.capabilities.weather.plugin"
TOPICS = ("vé tàu", "lưu trú")


class OfficeHours(BaseModel):
    office: str


def create(_services: Services) -> Plugin:
    """This module's only extension entry point, like an independently installed plugin."""

    async def hours(args, _context):
        return Part(plugin="office_hours", text=f"{args.office}: 08:00", attribution="Directory")

    return Plugin("office_hours", "Read local office hours", OfficeHours, hours, roles=("admin",))


def configured_registry(monkeypatch, answer, enabled):
    modules = f"{READ_MODULES},{__name__}" if enabled else READ_MODULES
    monkeypatch.setenv("AGENT_PLUGINS", modules)
    settings = Settings(_env_file=None, app_env="test", jwt_secret_key="test-only")
    return Registry.load(settings.agent_plugins, Services(settings, answer))


@pytest.mark.parametrize(("enabled", "role"), [(False, "admin"), (True, "user")])
async def test_disabled_or_unauthorized_module_cannot_be_invoked(monkeypatch, enabled, role):
    class ProbeRuntime:
        async def run(self, question, history, tools, call):
            assert {tool["function"]["name"] for tool in tools} == {"documents", "weather"}
            with pytest.raises(ValueError, match="Tool unavailable"):
                await call("office_hours", {"office": "Oslo"})
            return "Trả lời trực tiếp"

    agent = AgentChat(configured_registry(monkeypatch, None, enabled), ProbeRuntime(), role)
    events = [event async for event in agent.stream("?", uuid4(), [])]
    assert events[-1].data["answer"] == "Trả lời trực tiếp"


class MixedRuntime:
    async def run(self, question, history, tools, call):
        assert {tool["function"]["name"] for tool in tools} == {
            "documents",
            "weather",
            "office_hours",
        }
        await call("documents", {"query": TOPICS[0]})
        await call("office_hours", {"office": "Oslo"})
        await call("documents", {"query": TOPICS[1]})
        return ""


def passage(owner, document, topic, page):
    return VectorDocument(
        id=str(uuid4()),
        text=f"{topic} — {document}",
        dense=[1.0, 0.0],
        sparse=encode_document(topic),
        payload={
            "user_id": str(owner),
            "legal": True,
            "in_force": True,
            "document_id": document,
            "filename": "quy-che.pdf",
            "page_start": page,
            "page_end": page,
            "boxes": [{"page": page, "bbox": [12, page * 10, 180, page * 10 + 12]}],
        },
    )


def answer_with(store):
    class FixtureLLM:
        async def stream(self, messages, max_tokens):
            yield "Theo quy chế [1]"

    embedding = AsyncMock()
    embedding.embed.return_value = [1.0, 0.0]
    reranker = AsyncMock()
    reranker.rerank.side_effect = lambda query, texts: [float(query in text) for text in texts]
    return AnswerQuestion(SearchDocuments(embedding, store, reranker), FixtureLLM(), 0.5)


@pytest.fixture
def message_db(tmp_path):
    # SQLite provides a real commit and fresh-session read without an external database.
    # Copy the two ORM table layouts using SQLite JSON storage for PostgreSQL JSONB fields.
    engine = create_engine(f"sqlite:///{tmp_path / 'messages.db'}")
    metadata = MetaData()
    for model in (Conversation, Message):
        Table(
            model.__tablename__,
            metadata,
            *(
                Column(
                    c.name, JSON if isinstance(c.type, JSONB) else c.type, primary_key=c.primary_key
                )
                for c in model.__table__.columns
            ),
        )
    metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def async_session(session):
    return SimpleNamespace(
        add=session.add,
        execute=AsyncMock(wraps=session.execute),
        flush=AsyncMock(wraps=session.flush),
        refresh=AsyncMock(wraps=session.refresh),
        commit=AsyncMock(wraps=session.commit),
    )


async def test_configured_extension_and_two_corpus_calls_round_trip_for_each_user(
    monkeypatch, message_db
):
    owners = [uuid4(), uuid4()]
    conversations = [uuid4(), uuid4()]
    # The legal corpus is shared: both users cite the same passages; their chats stay apart.
    corpus = [passage(uuid4(), str(uuid4()), topic, page) for page, topic in enumerate(TOPICS, 2)]
    client = AsyncQdrantClient(location=":memory:")
    store = QdrantVectorStore(client, "same_filename", 2)
    try:
        await store.upsert(corpus)
        registry = configured_registry(monkeypatch, answer_with(store), enabled=True)
        for owner, cid in zip(owners, conversations, strict=True):
            chunks = corpus
            agent = AgentChat(registry, MixedRuntime(), role="admin", conversation_id=cid)
            with Session(message_db) as session:
                session.add(Conversation(id=cid, user_id=owner, title="Existing chat"))
                session.commit()
                events = [
                    json.loads(line.removeprefix("data: "))
                    async for line in stream_chat_events(
                        "Mixed", owner, cid, async_session(session), agent
                    )
                ]
            assert events[-1]["type"] == "done"
            live = {event["type"]: event["data"] for event in events}
            assert live["token"]["text"] == "Theo quy chế [1]\n\nOslo: 08:00\n\nTheo quy chế [2]"
            with Session(message_db) as reopened:
                db = async_session(reopened)
                user, assistant = await get_recent_owned_messages(cid, owner, db)
                assert (
                    await get_recent_owned_messages(cid, next(o for o in owners if o != owner), db)
                    == []
                )
                assert user.role == "user" and assistant.role == "assistant"
                assert str(assistant.id) == live["done"]["message_id"]
                assert assistant.content == live["token"]["text"]
                assert assistant.meta_data["parts_version"] == 1
                assert assistant.meta_data["parts"] == live["parts"]["parts"]
                assert [step["state"] for step in assistant.meta_data["steps"]] == ["done"] * 3
                assert assistant.meta_data["parts"][1]["attribution"] == "Directory"
                assert assistant.sources == live["citations"]["citations"]
                for n, (ref, chunk) in enumerate(zip(assistant.sources, chunks, strict=True), 1):
                    assert ref["number"] == n and ref["chunk_id"] == chunk.id
                    assert ref["text"] == chunk.text
                    for key in ("filename", "document_id", "page_start", "page_end", "boxes"):
                        assert ref[key] == chunk.payload[key]
    finally:
        await client.close()
