"""Application settings, read from environment variables and the repo-root ``.env``."""

import urllib.parse
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated, Literal, Self

import httpx
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kira.core.egress import external_services

# Repository root (backend/kira/config.py -> repo). The .env file lives here.
REPO_ROOT = Path(__file__).resolve().parents[2]

_DEFAULT_JWT_SECRETS = {
    "change-this-jwt-secret",
    "change-this-in-production",
    "secret",
    "your-jwt-secret-change-this",
}


# Administrator-configured connections to read-only MCP tool servers (MCP_SERVERS).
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


class Settings(BaseSettings):
    """All runtime configuration. Every field here is read by code; add none speculatively."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ----- Application -----
    app_name: str = "kira"
    app_env: str = "development"
    # Production refuses service hosts outside private networks unless listed here (comma-separated;
    # ".example.vn" allows subdomains). For self-hosted model servers reachable under a public domain.
    egress_allowed_hosts: str = ""
    debug: bool = True
    api_host: str = "0.0.0.0"
    backend_port: int = 8006
    frontend_port: int = 3001
    cors_origins: str = ""
    service_health_timeout_seconds: float = 5.0
    celery_health_timeout_seconds: float = 1.0

    # ----- Chat capabilities -----
    agent_plugins: str = "kira.capabilities.knowledge.plugin"
    mcp_servers: dict[Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")], RemoteServer] = (
        Field(
            default_factory=dict,
            max_length=32,
            validation_alias=AliasChoices("MCP_SERVERS", "mcpServers", "mcp_servers"),
        )
    )
    agent_turn_timeout_seconds: int = Field(default=180, ge=1, le=600)
    agent_max_steps: int = Field(default=8, ge=1, le=32)
    agent_max_tool_calls: int = Field(default=8, ge=1, le=32)
    agent_weather_timeout_seconds: float = Field(default=5, gt=0, le=30)

    # ----- PostgreSQL -----
    postgres_host: str = "localhost"
    postgres_port: int = 5433
    postgres_user: str = "kira"
    postgres_password: str = "kira_secret"
    postgres_db: str = "kira_dev"

    # ----- Qdrant -----
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_collection: str = "document_chunks"

    # ----- Redis / Celery -----
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_task_always_eager: bool = False

    # ----- MinIO -----
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "kira_minio"
    minio_secret_key: str = "kira_minio_secret"
    minio_bucket: str = "kira-documents"
    minio_secure: bool = False

    # ----- JWT -----
    jwt_secret_key: str = Field(...)
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7
    jwt_issuer: str = "kira-api"
    jwt_audience: str = "kira-clients"

    # ----- Self-hosted TEI: embeddings and reranking -----
    tei_base_url: str = "http://localhost:8080"  # embeddings; also reranking unless overridden
    tei_api_key: str = ""
    tei_embedding_model: str = "BAAI/bge-m3"
    tei_embedding_dim: int = 1024
    tei_embed_batch_size: int = Field(default=32, ge=1, le=256)
    tei_timeout_seconds: float = Field(default=60.0, gt=0)
    tei_rerank_base_url: str = ""  # empty: reranker is served by TEI_BASE_URL (gateway)

    # ----- Self-hosted LLM (OpenAI-compatible, base URL ends with /v1) -----
    llm_base_url: str = Field(
        default="http://localhost:8000/v1",
        validation_alias=AliasChoices("LLM_BASE_URL", "BK_LLM_BASE_URL"),
    )
    llm_model: str = Field(default="", validation_alias=AliasChoices("LLM_MODEL", "BK_LLM_MODEL"))
    llm_api_key: str = Field(default="", validation_alias=AliasChoices("LLM_API_KEY", "BK_API_KEY"))
    llm_timeout_seconds: float = Field(default=120.0, gt=0)
    llm_disable_thinking: bool = True  # sends chat_template_kwargs.enable_thinking=false

    # ----- Search -----
    search_rerank_top: int = Field(default=12, ge=1, le=50)  # fused candidates the reranker scores

    # ----- Answering -----
    answer_min_score: float = 0.15  # reranker score a source needs to be shown to the LLM
    answer_max_sources: int = 6
    answer_max_tokens: int = 1024

    # ----- Ingestion -----
    chunk_size: int = 400  # estimated tokens per chunk (see documents/ingestion/chunk.py)
    ocr_enabled: bool = True
    ocr_base_url: str = ""
    ocr_lang: str = "vi"
    ocr_timeout: int = 30
    ocr_max_retries: int = 3

    @field_validator("debug", mode="before")
    @classmethod
    def parse_debug_value(cls, value: object) -> object:
        """Accept common DEBUG values from shells and process managers."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "prod", "production"}:
                return False
            if normalized in {"debug", "dev", "development"}:
                return True
        return value

    @model_validator(mode="after")
    def reject_default_secrets_in_production(self) -> "Settings":
        """Fail fast when production runs with a known default JWT secret."""
        if self.app_env == "production" and self.jwt_secret_key in _DEFAULT_JWT_SECRETS:
            raise ValueError("APP_ENV=production requires a non-default JWT_SECRET_KEY")
        return self

    @model_validator(mode="after")
    def reject_external_services_in_production(self) -> "Settings":
        """Require explicit authorization for production service hosts."""
        if self.app_env != "production":
            return self
        services = {
            **{f"MCP_{name}": server.url for name, server in self.mcp_servers.items()},
            "POSTGRES_HOST": self.postgres_host,
            "QDRANT_HOST": self.qdrant_host,
            "MINIO_ENDPOINT": self.minio_endpoint,
            "CELERY_BROKER_URL": self.celery_broker_url,
            "CELERY_RESULT_BACKEND": self.celery_result_backend,
            "TEI_BASE_URL": self.tei_base_url,
            "TEI_RERANK_BASE_URL": self.tei_rerank_base_url,
            "LLM_BASE_URL": self.llm_base_url,
            "OCR_BASE_URL": self.ocr_base_url if self.ocr_enabled else "",
        }
        outside = external_services(services, set(self.egress_allowed_hosts.split(",")))
        if outside:
            raise ValueError(
                "APP_ENV=production refuses services outside the deployment: "
                f"{', '.join(outside)}. List self-hosted ones in EGRESS_ALLOWED_HOSTS."
            )
        return self

    def _postgres_url(self, scheme: str) -> str:
        user = urllib.parse.quote_plus(self.postgres_user)
        password = urllib.parse.quote_plus(self.postgres_password)
        return (
            f"{scheme}://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def database_url(self) -> str:
        """Async PostgreSQL connection URL."""
        return self._postgres_url("postgresql+asyncpg")

    @property
    def database_url_sync(self) -> str:
        """Sync PostgreSQL connection URL (for Alembic)."""
        return self._postgres_url("postgresql")

    @property
    def tei_rerank_url(self) -> str:
        """Base URL of the reranker: its own server, or the shared TEI gateway."""
        return self.tei_rerank_base_url or self.tei_base_url

    @property
    def qdrant_vector_dim(self) -> int:
        """Qdrant vector size; must match the embedding model output."""
        return self.tei_embedding_dim

    @property
    def cors_origins_list(self) -> list[str]:
        """Configured CORS origins, or the local frontend origins."""
        if self.cors_origins.strip():
            return [origin.strip() for origin in self.cors_origins.split(",")]
        return [
            f"http://localhost:{self.frontend_port}",
            f"http://127.0.0.1:{self.frontend_port}",
        ]


settings = Settings()  # type: ignore[call-arg]  # required fields come from the environment
