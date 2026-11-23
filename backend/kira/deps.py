"""Where every shared object is built.

- Providers are singletons (``functools.cache``).
- Services that need a database session take ``db`` and are built per request/task.
Feature code never constructs providers itself; it receives them from here.
"""

from functools import cache

from sqlalchemy.ext.asyncio import AsyncSession

from kira.auth.repository import SqlAlchemyUserAccountRepository
from kira.auth.security import hash_password, verify_password
from kira.auth.service import IdentityService
from kira.chat.answer import AnswerQuestion
from kira.config import settings
from kira.documents.cancel import CancelDocument
from kira.documents.delete import DeleteDocument
from kira.documents.ingest import IndexDocument, ParseDocument
from kira.documents.pages import DocumentPages
from kira.documents.repository import DocumentRepository
from kira.documents.upload import UploadDocument
from kira.providers.embedding import TEIEmbedding
from kira.providers.llm import LLMClient
from kira.providers.ocr import PaddleOCR
from kira.providers.rerank import TEIReranker
from kira.providers.storage import MinioStorage
from kira.providers.vector_store import QdrantVectorStore
from kira.search.service import SearchDocuments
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


def identity_service(db: AsyncSession) -> IdentityService:
    return IdentityService(
        users=SqlAlchemyUserAccountRepository(db),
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
