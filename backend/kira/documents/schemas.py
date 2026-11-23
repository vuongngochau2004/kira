"""Errors and results of document operations."""

from dataclasses import dataclass, field


class DocumentNotFoundError(Exception):
    """No such document for this user."""


class DocumentConflictError(Exception):
    """The document's state does not allow the operation (the message says why)."""


class PageNotAvailableError(Exception):
    """The document is not a PDF or has no such page."""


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
