"""Construct comparison capabilities with a fresh DB session per concurrent tool call."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from kira.capabilities.knowledge.comparison.tools import Services
from kira.db.session import async_session_factory
from kira.deps import document_pages_service, document_repository, search_service


@asynccontextmanager
async def comparison_services() -> AsyncIterator[Services]:
    async with async_session_factory() as db:
        yield document_repository(db), search_service(), document_pages_service(db)
