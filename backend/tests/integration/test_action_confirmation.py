"""Verify the real chat routes and row locks. Only the model and invitation provider are fakes."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from kira.assistant.actions import service as actions
from kira.assistant.conversations.router import limit_chat_request, router
from kira.assistant.registry import Plugin, Registry
from kira.assistant.schemas import Part
from kira.auth.security import create_access_token
from kira.config import settings
from kira.db.models import User
from kira.db.session import Base, get_session
from kira.deps import agent_registry

pytestmark = pytest.mark.integration


class Invitation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipients: list[str]
    scheduled: str
    body: str


INVITE = Invitation(recipients=["guest@example.test"], scheduled="2026-12-01T09:00Z", body="Review")


async def draft(args, context):
    return Part(plugin="invitation", text="Bản nháp thư mời")


class Model:
    async def run(self, question, history, specs, call):
        assert [spec["function"]["name"] for spec in specs] == ["invitation"]
        with pytest.raises(ValueError):
            await call("execute_invitation", INVITE.model_dump())
        assert (await call("invitation", INVITE.model_dump()))["status"] == "success"
        return ""


class Provider:
    def __init__(self):
        self.calls = []
        self.events = []
        self.sent = {}
        self.lose_acknowledgement = False
        self.unknown_result = False

    async def execute(self, args, context, operation_id):
        self.events.append("execute")
        self.calls.append(operation_id)
        self.sent[operation_id] = args.recipients
        await asyncio.sleep(0.01)
        if self.lose_acknowledgement:
            raise TimeoutError("Simulated lost acknowledgement")

    async def reconcile(self, args, context, operation_id):
        self.events.append("reconcile")
        if self.unknown_result:
            return "unknown"
        return "completed" if operation_id in self.sent else "not_sent"


@pytest.fixture
async def database():
    schema = "kira_action_test_" + uuid4().hex
    engine = create_async_engine(
        settings.database_url, execution_options={"schema_translate_map": {None: schema}}
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(CreateSchema(schema))
            await conn.run_sync(Base.metadata.create_all)
        try:
            yield async_sessionmaker(engine, expire_on_commit=False)
        finally:
            async with engine.begin() as conn:
                await conn.execute(DropSchema(schema, cascade=True))
    finally:
        await engine.dispose()


def auth(uid):
    return {"Authorization": "Bearer " + create_access_token({"sub": str(uid)})}


class Chat:
    def __init__(self, client, app, owner, other, provider):
        self.client, self.app = client, app
        self.owner, self.other = owner, other
        self.provider = provider
        self.plugin = Plugin(
            "invitation",
            "Prepare an invitation",
            Invitation,
            draft,
            effect="prepare",
            execute=provider.execute,
            idempotent=True,
        )
        self.enable(self.plugin)

    def enable(self, *plugins):
        self.registry = Registry(plugins)
        self.app.dependency_overrides[agent_registry] = lambda: self.registry

    async def prepare(self, cid=None, now=None):
        with patch("kira.assistant.service.datetime") as clock:
            clock.now.return_value = now or datetime.now(UTC)
            stream = await self.client.post(
                "/chat/stream",
                json={"message": "Soạn thư mời", "conversation_id": cid},
                headers=auth(self.owner),
            )
        assert stream.status_code == 200
        events = [
            json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")
        ]
        assert events[-1]["type"] == "done", events
        saved = events[-1]["data"]
        cid, mid = saved["conversation_id"], saved["message_id"]
        preview = next(e["data"]["parts"][0]["action"] for e in events if e["type"] == "parts")
        assert preview["arguments"] == INVITE.model_dump() and preview["state"] == "pending"
        return cid, f"/chat/conversations/{cid}/messages/{mid}/actions/{preview['operation_id']}"

    async def decide(self, url, decision="confirm", arguments=None, uid=None):
        return await self.client.post(
            url + "/" + decision,
            headers=auth(uid or self.owner),
            json={"arguments": arguments or INVITE.model_dump()},
        )

    async def states(self, cid):
        detail = (
            await self.client.get(f"/chat/conversations/{cid}", headers=auth(self.owner))
        ).json()
        return [
            m["metadata"]["parts"][0]["action"]["state"]
            for m in detail["messages"]
            if m["role"] == "assistant"
        ]


@pytest.fixture
async def chat(database, monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "isolated-invitation-test-key")
    owner, other = uuid4(), uuid4()
    async with database.begin() as db:
        db.add_all(
            [
                User(
                    id=uid, email=f"{uid}@example.test", full_name="Test", hashed_password="unused"
                )
                for uid in (owner, other)
            ]
        )

    async def session():
        async with database() as db:
            yield db

    app = FastAPI()
    app.include_router(router, prefix="/chat")
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[limit_chat_request] = lambda: None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        chat = Chat(client, app, owner, other, Provider())
        monkeypatch.setattr("kira.deps.agent_registry", lambda: chat.registry)
        monkeypatch.setattr("kira.deps.Runtime", lambda _: Model())
        yield chat


async def test_auth_cancel_and_expiry(chat):
    cid, url = await chat.prepare()
    assert (
        await chat.client.post(url + "/confirm", json={"arguments": INVITE.model_dump()})
    ).status_code == 401
    assert (await chat.decide(url, uid=chat.other)).status_code == 404
    assert (await chat.decide(url.replace(cid, str(uuid4())))).status_code == 404
    assert (await chat.decide(url, "cancel")).json()["state"] == "cancelled"
    assert (await chat.decide(url)).status_code == 409
    _, url = await chat.prepare(cid, now=datetime.now(UTC) - timedelta(hours=1))
    assert (await chat.decide(url)).status_code == 410
    assert await chat.states(cid) == ["cancelled", "expired"]
    assert not chat.provider.calls


async def test_edited_snapshot_and_superseded_draft_cannot_execute(chat):
    cid, url = await chat.prepare()
    changed = {**INVITE.model_dump(), "recipients": ["changed@example.test"]}
    assert (await chat.decide(url, arguments=changed)).status_code == 409
    assert (await chat.decide(url)).status_code == 409
    _, earlier = await chat.prepare(cid)
    await chat.prepare(cid)
    assert (await chat.decide(earlier)).status_code == 409
    assert await chat.states(cid) == ["cancelled", "cancelled", "pending"]
    assert not chat.provider.calls


async def test_permissions_concurrent_confirmation_and_replay(chat):
    cid, url = await chat.prepare()
    chat.enable()
    assert (await chat.decide(url)).status_code == 403
    chat.enable(replace(chat.plugin, roles=("admin",)))
    assert (await chat.decide(url)).status_code == 403
    assert not chat.provider.calls
    chat.enable(chat.plugin)
    decisions = await asyncio.gather(chat.decide(url), chat.decide(url))
    assert [r.json()["state"] for r in decisions] == ["confirmed", "confirmed"]
    assert (await chat.decide(url)).json()["state"] == "confirmed"
    assert len(chat.provider.calls) == 1
    assert chat.provider.sent == {UUID(url.rsplit("/", 1)[1]): ["guest@example.test"]}
    assert await chat.states(cid) == ["confirmed"]


async def test_lost_acknowledgement_is_reconciled_before_any_non_idempotent_retry(chat):
    chat.enable(replace(chat.plugin, idempotent=False, reconcile=chat.provider.reconcile))
    chat.provider.lose_acknowledgement = True
    cid, url = await chat.prepare()
    assert (await chat.decide(url)).status_code == 503
    assert await chat.states(cid) == ["uncertain"]
    chat.provider.unknown_result = True
    assert (await chat.decide(url)).status_code == 503
    assert (await chat.decide(url, "cancel")).status_code == 409
    chat.provider.unknown_result = False
    assert (await chat.decide(url)).json()["state"] == "confirmed"
    assert len(chat.provider.calls) == 1
    assert await chat.states(cid) == ["confirmed"]


async def test_original_request_reconciles_after_a_racing_confirmation_loses_its_ack(
    chat, monkeypatch
):
    chat.enable(replace(chat.plugin, idempotent=False, reconcile=chat.provider.reconcile))
    chat.provider.lose_acknowledgement = True
    cid, url = await chat.prepare()
    reserved, resume = asyncio.Event(), asyncio.Event()
    record = actions._record

    async def pause_after_reserving(db, message, index, preview, state):
        result = await record(db, message, index, preview, state)
        if preview.state == "pending" and state == "uncertain":
            reserved.set()
            await resume.wait()
        return result

    monkeypatch.setattr(actions, "_record", pause_after_reserving)
    original = asyncio.create_task(chat.decide(url))
    try:
        async with asyncio.timeout(5):
            await reserved.wait()
            assert (await chat.decide(url)).status_code == 503
    finally:
        resume.set()
        outcome = await original
    assert outcome.json()["state"] == "confirmed"
    assert chat.provider.events == ["reconcile", "execute", "reconcile"]
    assert len(chat.provider.calls) == 1
    assert await chat.states(cid) == ["confirmed"]


async def test_diagram_replay_and_concurrent_children_keep_exact_saved_parent(chat, monkeypatch):
    from kira.capabilities.diagrams import plugin as diagrams
    from kira.capabilities.services import Services

    graph = {
        "title": "Làm bánh",
        "nodes": [
            {"id": "bake", "kind": "step", "label": "Nướng bánh"},
            {"id": "decorate", "kind": "step", "label": "Trang trí bánh"},
        ],
        "edges": [{"from": "bake", "to": "decorate"}],
    }
    calls = []

    class DiagramModel:
        async def run(self, question, history, specs, call, *, context_data=""):
            calls.append(question)
            arguments = graph
            if context_data:
                target = json.loads(context_data)["selected_parent"]
                receipt = await call(diagrams.GET, target)
                assert receipt["context"]["graph"]["edges"][0]["from"] == "bake"
                arguments = graph | {
                    "nodes": [
                        graph["nodes"][0],
                        {"id": "cool", "kind": "step", "label": question},
                        graph["nodes"][1],
                    ],
                    "edges": [
                        {"from": "bake", "to": "cool"},
                        {"from": "cool", "to": "decorate"},
                    ],
                    "basis": {"kind": "revision", "parent_version_id": target["version_id"]},
                }
            assert (await call(diagrams.CREATE, arguments))["status"] == "success"
            return ""

    monkeypatch.setattr("kira.deps.Runtime", lambda _: DiagramModel())
    chat.enable(*diagrams.create(Services(settings, None)))

    async def send(body):
        response = await chat.client.post("/chat/stream", json=body, headers=auth(chat.owner))
        assert response.status_code == 200, response.text
        events = {
            event["type"]: event["data"]
            for event in (
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            )
        }
        assert "done" in events, response.text
        return events

    initial = {"message": "Vẽ sơ đồ", "client_turn_id": str(uuid4())}
    left, right = await asyncio.gather(send(initial), send(initial))
    assert left["done"] == right["done"] and left["parts"] == right["parts"]
    calls_before_replay = len(calls)
    assert await send(initial) == {key: value for key, value in left.items() if key != "status"}
    assert len(calls) == calls_before_replay
    calls_before_conflict = len(calls)
    conflict = await chat.client.post(
        "/chat/stream", json=initial | {"message": "Yêu cầu khác"}, headers=auth(chat.owner)
    )
    assert conflict.status_code == 409 and len(calls) == calls_before_conflict

    cid, mid = left["done"]["conversation_id"], left["done"]["message_id"]
    parent = left["parts"]["parts"][0]["diagram"]["version_id"]
    base = {"conversation_id": cid, "diagram_parent": {"message_id": mid, "version_id": parent}}
    children = await asyncio.gather(
        *(
            send(base | {"message": label, "client_turn_id": str(uuid4())})
            for label in ("Chờ nguội", "Làm nguội bánh")
        )
    )
    for child in children:
        saved = child["parts"]["parts"][0]["diagram"]
        assert saved["parent_version_id"] == parent and saved["version_id"] != parent

    reopened = await chat.client.get(f"/chat/conversations/{cid}", headers=auth(chat.owner))
    messages = reopened.json()["messages"]
    assert len(messages) == 6
    versions = [
        item["metadata"]["parts"][0]["diagram"] for item in messages if item["role"] == "assistant"
    ]
    assert len({version["version_id"] for version in versions}) == 3
    assert next(version for version in versions if version["version_id"] == parent)["graph"][
        "edges"
    ] == [{"from": "bake", "to": "decorate", "label": None}]
    assert all("turn_digest" not in item["metadata"] for item in messages)
    forbidden = await chat.client.post(
        "/chat/stream", json=base | {"message": "Sửa sơ đồ"}, headers=auth(chat.other)
    )
    assert forbidden.status_code == 404
