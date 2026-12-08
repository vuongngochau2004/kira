"""Admin requests for the shared legal corpus and its errors."""

from typing import Literal

from pydantic import BaseModel, Field

Validity = Literal["CHL", "HHL1P", "HHL"]
VALIDITY_NAMES: dict[str, str] = {
    "CHL": "Còn hiệu lực",
    "HHL1P": "Hết hiệu lực một phần",
    "HHL": "Hết hiệu lực toàn bộ",
}
MAX_IMPORT_URLS = 20


class ImportRequest(BaseModel):
    """Body of ``POST /admin/legal/import``: vbpl.vn document pages."""

    urls: list[str] = Field(..., min_length=1, max_length=MAX_IMPORT_URLS)


class UpdateRequest(BaseModel):
    """Body of ``PATCH /admin/legal/{id}``: what the admin may correct by hand."""

    status: Validity | None = None
    replaced_by: str | None = Field(default=None, max_length=500)


class LegalDocumentNotFoundError(Exception):
    """No live corpus document has this id."""


class LegalDocumentBusyError(Exception):
    """The document is being processed; it can be refreshed once that finishes."""
