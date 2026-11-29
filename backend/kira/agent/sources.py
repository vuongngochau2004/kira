"""Host-owned references to the parts of a document a result was built from."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SourceRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    unit: Literal["page", "block"]
    start: int = Field(ge=1)
    end: int = Field(ge=1)

    @model_validator(mode="after")
    def valid_range(self) -> "SourceRange":
        if self.end < self.start:
            raise ValueError("range end precedes start")
        return self


class DiagramSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: UUID
    filename: str = Field(max_length=255)
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")
    range: SourceRange
