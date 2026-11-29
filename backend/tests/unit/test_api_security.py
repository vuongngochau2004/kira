"""Security regressions: bounded uploads, download auth, message persistence, rate limits."""

import io
import uuid
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.conversations import messages as chat_messages
from kira.assistant.conversations import repository as conversation_repository
from kira.auth import dependencies as auth_dependencies
from kira.auth import rate_limit
from kira.auth.dependencies import get_current_user
from kira.capabilities.knowledge.documents import router as document_endpoints
from kira.db.models import Conversation, Message
from kira.db.session import get_session


async def test_upload_reader_rejects_oversized_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_endpoints, "MAX_UPLOAD_FILE_BYTES", 3)
    file = UploadFile(file=io.BytesIO(b"1234"), filename="large.txt")

    with pytest.raises(HTTPException) as error:
        await document_endpoints._read_bounded_upload(file)

    assert error.value.status_code == 413


def test_document_download_rejects_query_token_without_cookie_or_header() -> None:
    app = FastAPI()
    app.include_router(document_endpoints.router, prefix="/documents")
    app.dependency_overrides[get_session] = lambda: None

    response = TestClient(app).get(
        "/documents/00000000-0000-0000-0000-000000000001/download?token=secret"
    )

    assert response.status_code == 401


def test_document_download_rejects_refresh_token_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = FastAPI()
    app.include_router(document_endpoints.router, prefix="/documents")
    app.dependency_overrides[get_session] = lambda: None
    monkeypatch.setattr(
        auth_dependencies,
        "decode_token",
        lambda token: {"sub": "user-1", "type": "refresh"},
    )

    client = TestClient(app)
    client.cookies.set("access_token", "refresh-token")
    response = client.get("/documents/00000000-0000-0000-0000-000000000001/download")

    assert response.status_code == 401


def test_document_upload_rejects_more_than_ten_files() -> None:
    app = FastAPI()
    app.include_router(document_endpoints.router, prefix="/documents")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="user-1")
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[document_endpoints.limit_document_upload] = lambda: None
    files = [("files", (f"file-{index}.txt", b"x", "text/plain")) for index in range(11)]

    response = TestClient(app).post("/documents/upload", files=files)

    assert response.status_code == 413


async def test_stream_message_pair_commits_once_after_both_inserts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()

    class FakeSession:
        commits = 0

        async def commit(self) -> None:
            self.commits += 1

    session = FakeSession()
    created_roles: list[str] = []

    async def ensure_conversation(*args: object, **kwargs: object) -> uuid.UUID:
        assert kwargs["commit"] is False
        assert session.commits == 0
        return conversation_id

    async def create_message(*args: object, **kwargs: object) -> SimpleNamespace:
        assert kwargs["commit"] is False
        assert session.commits == 0
        created_roles.append(str(kwargs["role"]))
        return SimpleNamespace(id=message_id)

    async def title_conversation(conversation: uuid.UUID, title: str, db: object) -> None:
        assert session.commits == 0
        created_roles.append(f"title:{title}")

    monkeypatch.setattr(chat_messages, "ensure_conversation_exists", ensure_conversation)
    monkeypatch.setattr(chat_messages, "title_new_conversation", title_conversation)
    monkeypatch.setattr(chat_messages, "create_message", create_message)

    saved = await chat_messages.save_streamed_messages(
        None, uuid.uuid4(), "question", ["verified"], [], {}, session
    )

    assert saved == (conversation_id, message_id)
    assert created_roles == ["title:question", "user", "assistant"]
    assert session.commits == 1


async def test_chat_repository_flushes_ids_without_early_commit() -> None:
    """The real repository must leave the new conversation and both messages uncommitted."""

    class TrackingSession:
        def __init__(self) -> None:
            self.added: list[Conversation | Message] = []
            self.commits = 0
            self.flushes = 0
            self.executions = 0

        def add(self, item: Conversation | Message) -> None:
            self.added.append(item)

        async def execute(self, statement: object) -> None:
            self.executions += 1

        async def flush(self) -> None:
            self.flushes += 1
            for item in self.added:
                if item.id is None:
                    item.id = uuid.uuid4()

        async def refresh(self, item: Conversation | Message) -> None:
            assert isinstance(item.id, uuid.UUID)

        async def commit(self) -> None:
            self.commits += 1

    session = TrackingSession()
    db = cast(AsyncSession, session)
    conversation = await conversation_repository.create_conversation(
        user_id=uuid.uuid4(), title="question", db=db, commit=False
    )
    user_message = await conversation_repository.create_message(
        conversation_id=conversation.id, role="user", content="question", db=db, commit=False
    )
    assistant_message = await conversation_repository.create_message(
        conversation_id=conversation.id, role="assistant", content="answer", db=db, commit=False
    )

    assert all(isinstance(item.id, uuid.UUID) for item in session.added)
    assert [item.id for item in session.added] == [
        conversation.id,
        user_message.id,
        assistant_message.id,
    ]
    assert session.flushes == 3
    assert session.executions == 2
    assert session.commits == 0


@pytest.mark.parametrize("filename", ["slides.pptx", "photo.png", "no-extension"])
def test_document_upload_rejects_unsupported_types(filename: str) -> None:
    app = FastAPI()
    app.include_router(document_endpoints.router, prefix="/documents")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="user-1")
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[document_endpoints.limit_document_upload] = lambda: None

    response = TestClient(app).post(
        "/documents/upload", files=[("file", (filename, b"x", "application/octet-stream"))]
    )

    assert response.status_code == 415


class FakeRedis:
    calls: dict[str, int] = {}

    @classmethod
    def from_url(cls, url: str, **kwargs: object) -> "FakeRedis":
        assert url.startswith("redis://") or url.startswith("rediss://")
        return cls(**kwargs)

    def __init__(self, **kwargs: object) -> None:
        self.closed = False

    async def eval(self, script: str, key_count: int, key: str, expiry: int) -> int:
        assert key_count == 1 and expiry > 0 and "INCR" in script
        self.calls[key] = self.calls.get(key, 0) + 1
        return self.calls[key]

    async def aclose(self) -> None:
        self.closed = True


async def test_redis_rate_limit_rejects_request_above_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeRedis.calls = {}
    monkeypatch.setattr(rate_limit, "Redis", FakeRedis)

    await rate_limit._check_limit("chat", "user:123", maximum=2, window_seconds=60)
    await rate_limit._check_limit("chat", "user:123", maximum=2, window_seconds=60)
    with pytest.raises(HTTPException) as error:
        await rate_limit._check_limit("chat", "user:123", maximum=2, window_seconds=60)

    assert error.value.status_code == 429
    assert error.value.headers == {"Retry-After": "60"}
    assert all("user:123" not in key for key in FakeRedis.calls)


class UnavailableRedis(FakeRedis):
    async def eval(self, script: str, key_count: int, key: str, expiry: int) -> int:
        raise RedisError("connection unavailable")


async def test_redis_rate_limit_fails_closed_when_storage_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limit, "Redis", UnavailableRedis)

    with pytest.raises(HTTPException) as error:
        await rate_limit._check_limit("login", "ip:127.0.0.1", maximum=10, window_seconds=60)

    assert error.value.status_code == 503
    assert error.value.detail == "Request limit service unavailable"
