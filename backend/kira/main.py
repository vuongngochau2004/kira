"""FastAPI application: lifespan, CORS, error handlers and routers."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from kira.assistant.conversations.router import router as chat_router
from kira.assistant.mcp.router import create_builtin_router
from kira.auth.router import router as auth_router
from kira.capabilities.knowledge.documents.router import router as documents_router
from kira.capabilities.knowledge.legal.router import router as legal_router
from kira.capabilities.knowledge.search.router import router as search_router
from kira.config import settings
from kira.core.cors import setup_cors
from kira.core.errors import setup_exception_handlers
from kira.core.logger import setup_logging
from kira.db.session import close_db, init_db
from kira.deps import agent_registry, mcp_connections
from kira.health import log_startup_service_health


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run migrations and log dependency health on startup."""
    logger.info("Starting {}", settings.app_name)
    agent_registry()
    await init_db()
    await log_startup_service_health()
    connections = mcp_connections()
    await connections.refresh()
    try:
        yield
    finally:
        await connections.close()
        logger.info("Shutting down {}", settings.app_name)
        await close_db()


def create_app() -> FastAPI:
    """Create and configure FastAPI application."""
    # Initialize Loguru unified logging
    setup_logging(debug=settings.debug)

    app = FastAPI(
        title=settings.app_name,
        description="KIRA - on-prem document Q&A with page-level citations",
        version="1.0.0",
        lifespan=lifespan,
    )

    setup_cors(app)
    setup_exception_handlers(app)
    _setup_routes(app)
    _setup_health_checks(app)

    return app


def _setup_routes(app: FastAPI) -> None:
    """Mount the feature routers."""
    app.include_router(create_builtin_router(settings.agent_plugins), prefix="/mcp")
    app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])
    app.include_router(documents_router, prefix="/api/v1/documents", tags=["documents"])
    app.include_router(search_router, prefix="/api/v1/search", tags=["search"])
    app.include_router(legal_router, prefix="/api/v1/admin/legal", tags=["admin"])
    app.include_router(chat_router, prefix="/api/v1/chat", tags=["chat"])


def _setup_health_checks(app: FastAPI) -> None:
    """Configure health check endpoints."""

    @app.get("/health")
    async def health_check() -> dict:
        return {"status": "ok", "service": settings.app_name}


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "kira.main:app",
        host=settings.api_host,
        port=settings.backend_port,
        reload=settings.debug,
        reload_dirs=["kira"],
        log_level="debug" if settings.debug else "info",
    )
