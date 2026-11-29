"""Search endpoint: hybrid retrieval over the current user's documents."""

from dataclasses import asdict

from fastapi import APIRouter, Depends

from kira.auth.dependencies import get_current_user
from kira.auth.rate_limit import limit_user_requests
from kira.capabilities.knowledge.search.schemas import SearchRequest
from kira.db.models import User
from kira.deps import search_service

router = APIRouter()
limit_search = limit_user_requests("search", maximum=60, window_seconds=60)


@router.post("")
async def search_documents(
    request: SearchRequest,
    current_user: User = Depends(get_current_user),
    _: None = Depends(limit_search),
) -> dict:
    """Best-matching chunks with filename, pages and heading path for citations."""
    hits = await search_service().execute(request.query, current_user.id, limit=request.limit)
    return {"query": request.query, "hits": [asdict(hit) for hit in hits]}
