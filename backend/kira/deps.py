"""Where every shared object is built.

- Providers are singletons (``functools.cache``).
- Services that need a database session take ``db`` and are built per request/task.
Feature code never constructs providers itself; it receives them from here.
"""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from functools import cache
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from kira.assistant.conversations.messages import message_history
from kira.assistant.conversations.repository import get_recent_owned_messages
from kira.assistant.conversations.turns import (
    DiagramNotFoundError,
    contains_managed_history,
    diagram_candidates,
)
from kira.assistant.diagrams import DiagramReference
from kira.assistant.harness.runtime import Runtime
from kira.assistant.mcp.builtin import BuiltinServer
from kira.assistant.mcp.client import MCPConnections
from kira.assistant.registry import Plugin, Registry
from kira.assistant.scope import TurnScope
from kira.assistant.service import AgentChat
from kira.auth.repository import SqlAlchemyUserAccountRepository
from kira.auth.security import hash_password, verify_password
from kira.auth.service import IdentityService
from kira.capabilities.knowledge import plugin as knowledge_plugin
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.documents.cancel import CancelDocument
from kira.capabilities.knowledge.documents.delete import DeleteDocument
from kira.capabilities.knowledge.documents.fetch import FetchLegalDocument
from kira.capabilities.knowledge.documents.ingest import IndexDocument, ParseDocument
from kira.capabilities.knowledge.documents.pages import DocumentPages
from kira.capabilities.knowledge.documents.reading import (
    MAX_MODEL_BYTES,
    PinnedReadings,
    ReadUnavailableError,
    StoredReading,
    ensure_readable,
    load_stored_model,
    wait_until_read,
)
from kira.capabilities.knowledge.documents.repository import DocumentRepository
from kira.capabilities.knowledge.documents.upload import UploadDocument
from kira.capabilities.knowledge.documents.vbpl import VbplDocument, fetch_document
from kira.capabilities.knowledge.legal.service import LegalCorpus
from kira.capabilities.knowledge.search.service import SearchDocuments
from kira.capabilities.services import Services
from kira.capabilities.weather import plugin as weather_plugin
from kira.config import settings
from kira.constants import DocumentStatus
from kira.core.egress import require_plugin_host
from kira.db.models import Document
from kira.db.session import async_session_factory
from kira.providers.embedding import TEIEmbedding
from kira.providers.llm import LLMClient
from kira.providers.ocr import PaddleOCR
from kira.providers.rerank import TEIReranker
from kira.providers.storage import MinioStorage
from kira.providers.vector_store import QdrantVectorStore
from kira.worker import CeleryTaskQueue

# ---------------------------------------------------------------------------
# Providers (singletons)
# ---------------------------------------------------------------------------


@cache
def get_embedding() -> TEIEmbedding:
    return TEIEmbedding()


@cache
def get_storage() -> MinioStorage:
    return MinioStorage()


@cache
def get_vector_store() -> QdrantVectorStore:
    return QdrantVectorStore()


@cache
def get_ocr() -> PaddleOCR:
    return PaddleOCR()


@cache
def get_reranker() -> TEIReranker:
    return TEIReranker()


@cache
def get_llm() -> LLMClient:
    return LLMClient()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def identity_repository(db: AsyncSession) -> SqlAlchemyUserAccountRepository:
    return SqlAlchemyUserAccountRepository(db)


def identity_service(db: AsyncSession) -> IdentityService:
    return IdentityService(
        users=identity_repository(db),
        hash_password=hash_password,
        verify_password=verify_password,
    )


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def document_repository(db: AsyncSession) -> DocumentRepository:
    return DocumentRepository(db=db)


def upload_document_service(db: AsyncSession) -> UploadDocument:
    return UploadDocument(repository=document_repository(db), storage=get_storage())


def parse_document_service(db: AsyncSession) -> ParseDocument:
    return ParseDocument(
        repository=document_repository(db),
        storage=get_storage(),
        ocr=get_ocr(),
        vector_store=get_vector_store(),
    )


def _fetch_vbpl(url: str) -> Awaitable[VbplDocument]:
    require_plugin_host("vbpl.vn import", url, settings.app_env, settings.egress_allowed_hosts)
    return fetch_document(url)


def fetch_document_service(db: AsyncSession) -> FetchLegalDocument:
    return FetchLegalDocument(document_repository(db), get_storage(), _fetch_vbpl)


def index_document_service(db: AsyncSession) -> IndexDocument:
    return IndexDocument(
        repository=document_repository(db),
        storage=get_storage(),
        embedding=get_embedding(),
        vector_store=get_vector_store(),
        max_tokens=settings.chunk_size,
        embedding_model=settings.tei_embedding_model,
    )


def document_pages_service(db: AsyncSession) -> DocumentPages:
    return DocumentPages(repository=document_repository(db), storage=get_storage())


def delete_document_service(db: AsyncSession) -> DeleteDocument:
    return DeleteDocument(
        repository=document_repository(db),
        vector_store=get_vector_store(),
        storage=get_storage(),
    )


def cancel_document_service(db: AsyncSession) -> CancelDocument:
    return CancelDocument(
        repository=document_repository(db),
        vector_store=get_vector_store(),
        storage=get_storage(),
        task_queue=CeleryTaskQueue(),
    )


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


@cache
def legal_corpus_service(db: AsyncSession) -> LegalCorpus:
    return LegalCorpus(
        document_repository(db),
        upload_document_service(db),
        delete_document_service(db),
        get_vector_store(),
    )


def search_service() -> SearchDocuments:
    return SearchDocuments(
        embedding=get_embedding(),
        vector_store=get_vector_store(),
        reranker=get_reranker(),
        rerank_top=settings.search_rerank_top,
    )


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------


@cache
def answer_service() -> AnswerQuestion:
    return AnswerQuestion(
        search=search_service(),
        llm=get_llm(),
        min_score=settings.answer_min_score,
        max_sources=settings.answer_max_sources,
        max_tokens=settings.answer_max_tokens,
    )


@cache
def mcp_connections() -> MCPConnections:
    return MCPConnections(
        settings.mcp_servers, call_timeout=min(30, settings.agent_turn_timeout_seconds / 2)
    )


@cache
def agent_registry() -> Registry:
    from importlib.metadata import PackageNotFoundError, version

    try:
        installed = (version("deepseek-harness-sdk"), version("deepseek-harness-runtime-bin"))
    except PackageNotFoundError:
        installed = None
    if installed != ("0.2.2rc2", "0.2.2rc2"):
        raise ValueError(
            "Install KIRA backend dependencies with the pinned Harness SDK and runtime"
        )
    return Registry.load(settings.agent_plugins, Services(settings, answer_service()))


def published_workflows() -> tuple[tuple[str, BuiltinServer, Callable[[], Plugin]], ...]:
    """Built-in capabilities served over MCP HTTP when their module is in AGENT_PLUGINS."""
    return (
        (
            knowledge_plugin.__name__,
            knowledge_plugin.SERVER,
            lambda: knowledge_plugin.create_workflow(answer_service()),
        ),
        (
            weather_plugin.__name__,
            weather_plugin.SERVER,
            lambda: weather_plugin.create_workflow(settings),
        ),
    )


def chat_service(role: str, conversation_id: UUID | None) -> AgentChat:
    return AgentChat(
        agent_registry(),
        Runtime(settings),
        role,
        conversation_id,
        settings.agent_max_tool_calls,
        mcp_connections().plugins,
    )


async def chat_turn_scope(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID | None,
    document_ids: list[UUID],
    selected_parent: DiagramReference | None,
    *,
    sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]] = async_session_factory,
) -> TurnScope:
    selected = await document_repository(db).get_owned_read_sources(
        user_id, document_ids, conversation_id
    )
    if set(selected) != set(document_ids):
        raise ReadUnavailableError("Không thể đọc tài liệu đã chọn.")
    if conversation_id:
        # A new chat uploads before its conversation exists; its first turn binds the files.
        # Every later turn of the conversation can read all of its attachments.
        repository = document_repository(db)
        await repository.bind_attachments(
            user_id,
            conversation_id,
            [key for key, item in selected.items() if not item.conversation_id],
        )
        attached = await repository.conversation_documents(user_id, conversation_id)
        selected |= {
            item.id: item for item in attached if item.status != DocumentStatus.CANCELLED.value
        }
    if selected_parent and not conversation_id:
        raise DiagramNotFoundError
    parents, more, messages = {}, False, []
    if conversation_id:
        parents, more = await diagram_candidates(db, user_id, conversation_id, selected_parent)
        messages = await get_recent_owned_messages(conversation_id, user_id, db)

    async def fetch(ids: list[UUID]) -> dict[UUID, Document]:
        async with sessions() as session:
            return await document_repository(session).get_owned_read_sources(
                user_id, ids, conversation_id
            )

    async def lookup(ids: list[UUID]) -> dict[UUID, Document]:
        return await wait_until_read(fetch, ids)

    async def load(document: Document) -> StoredReading:
        return await load_stored_model(get_storage(), document, max_bytes=MAX_MODEL_BYTES)

    return TurnScope(
        selected,
        lookup,
        PinnedReadings(load).read,
        parents,
        selected_parent,
        check_readable=ensure_readable,
        private_history=contains_managed_history(messages, agent_registry().private_names()),
        more_parents=more,
        history=message_history(messages),
    )
