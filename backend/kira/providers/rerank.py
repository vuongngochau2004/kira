"""Cross-encoder reranking through the self-hosted TEI ``/rerank`` endpoint."""

import httpx

from kira.config import settings


class TEIReranker:
    """Score (query, passage) pairs with the reranker model (default BAAI/bge-reranker-v2-m3)."""

    def __init__(
        self, base_url: str | None = None, api_key: str | None = None, timeout: float | None = None
    ):
        self._base_url = (base_url or settings.tei_rerank_url).rstrip("/")
        self._api_key = settings.tei_api_key if api_key is None else api_key
        self._timeout = timeout or settings.tei_timeout_seconds

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        """Relevance score of each text, in the order given. Raises on HTTP errors."""
        if not texts:
            return []
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        payload = {"query": query, "texts": texts, "return_text": False, "truncate": True}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(f"{self._base_url}/rerank", json=payload, headers=headers)
        response.raise_for_status()
        scores = [0.0] * len(texts)
        for item in response.json():
            scores[int(item["index"])] = float(item["score"])
        return scores
