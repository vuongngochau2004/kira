"""Errors and results of document operations."""

from dataclasses import dataclass, field

from kira.capabilities.knowledge.documents.ingestion.model import Block


class DocumentNotFoundError(Exception):
    """No such document for this user."""


class DocumentConflictError(Exception):
    """The document's state does not allow the operation (the message says why)."""


class PageNotAvailableError(Exception):
    """The requested physical page or its content is unavailable."""


class PageUnreadableError(PageNotAvailableError):
    """The stored model contains this physical page but it has no readable text."""


@dataclass(frozen=True)
class PageContent:
    """Reading-ordered evidence and extraction status of a physical page."""

    number: int
    filename: str
    blocks: list[Block]
    ocr_used: bool
    ocr_confidence: float | None
    error: str | None


@dataclass(frozen=True)
class StoredFile:
    """The original upload of a document."""

    filename: str
    data: bytes
    media_type: str


@dataclass(frozen=True)
class CleanupReport:
    """External data that could not be removed, by target (``qdrant``, ``minio``, ``minio-model``)."""

    errors: dict[str, str] = field(default_factory=dict)
