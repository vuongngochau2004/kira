"""Serve enabled built-in resources as authenticated stateless Streamable HTTP."""

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.types import Receive, Scope, Send

from kira.assistant.mcp.builtin import BuiltinServer, create_builtin_server
from kira.assistant.registry import Plugin
from kira.assistant.schemas import TurnContext
from kira.auth.dependencies import get_bearer_user
from kira.auth.rate_limit import limit_user_requests
from kira.config import settings
from kira.db.models import User
from kira.deps import published_workflows


class _MCPResponse(Response):
    """Let the SDK negotiate JSON and process MCP messages on the original ASGI request."""

    def __init__(self, resource: BuiltinServer, workflow: Plugin, user: User):
        super().__init__()
        if user.role not in workflow.roles:
            raise HTTPException(status_code=403, detail="Tool not authorized")
        context = TurnContext(user.id, None, user.role, [], datetime.now(UTC))
        self.manager = StreamableHTTPSessionManager(
            create_builtin_server(resource, workflow, context),
            stateless=True,
            json_response=True,
            max_request_body_size=64 * 1024,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async with self.manager.run():
            await self.manager.handle_request(scope, receive, send)


async def _check_origin(request: Request) -> None:
    origins = request.headers.getlist("origin")
    if origins and (len(origins) != 1 or origins[0] not in settings.cors_origins_list):
        raise HTTPException(status_code=403, detail="Origin not allowed")


def _endpoint(resource: BuiltinServer, workflow: Callable[[], Plugin]):
    async def serve(user: User = Depends(get_bearer_user)) -> Response:
        return _MCPResponse(resource, workflow(), user)

    return serve


def create_builtin_router(enabled_modules: str) -> APIRouter:
    router = APIRouter()
    enabled = {module.strip() for module in enabled_modules.split(",")}
    request_limit = limit_user_requests(
        "mcp", maximum=120, window_seconds=60, authenticate=get_bearer_user
    )
    for module, resource, workflow in published_workflows():
        if module in enabled:
            router.add_api_route(
                f"/{resource.name}",
                _endpoint(resource, workflow),
                methods=["POST"],
                dependencies=[Depends(_check_origin), Depends(request_limit)],
                include_in_schema=False,
            )
    return router
