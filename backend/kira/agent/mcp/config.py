"""Administrator-configured connections to read-only MCP tool servers."""

from ipaddress import ip_address
from typing import Annotated, Literal, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ToolName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,128}$")]


class RemoteServer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)
    url: str
    allowed_tools: list[ToolName] = Field(alias="allowedTools", min_length=1, max_length=32)
    roles: list[Literal["user", "admin"]] = Field(default_factory=lambda: ["user", "admin"])
    result_bindings: dict[ToolName, Literal["diagram.v1"]] = Field(
        default_factory=dict, alias="resultBindings"
    )
    bearer_env: str | None = Field(
        default=None, alias="bearerEnv", pattern=r"^KIRA_MCP_[A-Z0-9_]+$"
    )

    @field_validator("url")
    @classmethod
    def endpoint_url(cls, value: str) -> str:
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL:
            raise ValueError("Invalid MCP endpoint URL") from None
        if (
            url.scheme not in ("http", "https")
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ValueError("Expected an HTTP(S) endpoint without credentials, query or fragment")
        return str(url)

    @field_validator("allowed_tools")
    @classmethod
    def unique_tools(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Duplicate MCP tool in allowlist")
        return value

    @model_validator(mode="after")
    def credential_transport(self) -> Self:
        if self.result_bindings.keys() - set(self.allowed_tools):
            raise ValueError("MCP result bindings must name an allowlisted tool")
        if self.bearer_env:
            url = httpx.URL(self.url)
            try:
                loopback = ip_address(url.host).is_loopback
            except ValueError:
                loopback = url.host.rstrip(".").lower() == "localhost"
            if url.scheme != "https" and not loopback:
                raise ValueError("MCP bearerEnv requires HTTPS or HTTP on loopback")
        return self
