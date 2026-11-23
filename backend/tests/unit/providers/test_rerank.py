from unittest.mock import AsyncMock, patch

import httpx
import pytest

from kira.providers.rerank import TEIReranker

REQUEST = httpx.Request("POST", "http://tei.local/rerank")


async def test_rerank_returns_scores_in_input_order() -> None:
    response = httpx.Response(
        200,
        json=[{"index": 2, "score": 0.9}, {"index": 0, "score": 0.4}, {"index": 1, "score": 0.1}],
        request=REQUEST,
    )
    reranker = TEIReranker(base_url="http://tei.local/", api_key="secret")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=response) as post:
        scores = await reranker.rerank("thời hạn", ["a", "b", "c"])

    assert scores == [0.4, 0.1, 0.9]
    assert post.await_args.args[0] == "http://tei.local/rerank"
    assert post.await_args.kwargs["json"]["texts"] == ["a", "b", "c"]
    assert post.await_args.kwargs["headers"]["Authorization"] == "Bearer secret"


async def test_rerank_of_nothing_makes_no_request() -> None:
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        assert await TEIReranker(base_url="http://tei.local").rerank("q", []) == []
    post.assert_not_awaited()


async def test_rerank_raises_on_server_errors() -> None:
    response = httpx.Response(503, request=REQUEST)
    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=response),
        pytest.raises(httpx.HTTPStatusError),
    ):
        await TEIReranker(base_url="http://tei.local").rerank("q", ["a"])
