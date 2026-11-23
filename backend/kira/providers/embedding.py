"""Self-hosted dense embeddings through Hugging Face Text Embeddings Inference (TEI).

Supports the native ``/embed`` endpoint with a fallback to the OpenAI-compatible ``/v1/embeddings``.
"""

import logging

import httpx

from kira.config import settings

logger = logging.getLogger(__name__)


async def tei_health_status(
    base_url: str, kind: str, api_key: str = "", timeout: float = 5.0
) -> int:
    """HTTP status of a TEI health probe.

    A gateway serving several models answers on ``/health/{kind}`` (``embedding``, ``rerank``); a plain
    TEI server only has ``/health``, so a 404 on the first path falls back to it.
    """
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    root = base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(f"{root}/health/{kind}", headers=headers)
        if response.status_code == 404:
            response = await client.get(f"{root}/health", headers=headers)
    return response.status_code


class TEIEmbedding:
    """Client for a TEI server hosting the embedding model (default BAAI/bge-m3)."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        embedding_dim: int | None = None,
        timeout: float | None = None,
        batch_size: int | None = None,
    ):
        """Initialize TEI embedding adapter.

        Args:
            base_url: TEI server base URL
            api_key: Bearer token for authentication
            model: Model name (e.g. BAAI/bge-m3)
            embedding_dim: Expected embedding dimension (default: 1024)
            timeout: Per-request timeout in seconds (default: settings.tei_timeout_seconds)
            batch_size: Texts per request (default: settings.tei_embed_batch_size)
        """
        self._base_url = (base_url or settings.tei_base_url).rstrip("/")
        self._api_key = api_key or settings.tei_api_key
        self._model = model or settings.tei_embedding_model
        self._dimension = embedding_dim or settings.tei_embedding_dim
        self._timeout = timeout or settings.tei_timeout_seconds
        self._batch_size = batch_size or settings.tei_embed_batch_size

    def _get_headers(self) -> dict[str, str]:
        """Build request headers with auth token."""
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def embed(self, text: str) -> list[float]:
        """Embed a single text string.

        Args:
            text: Input text to embed

        Returns:
            Dense vector as list of floats
        """
        result = await self.embed_batch([text])
        return result[0] if result else []

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed multiple texts concurrently using batch requests.

        Args:
            texts: List of texts to embed

        Returns:
            List of dense vectors in same order as input
        """
        if not texts:
            return []

        results: list[list[float]] = []
        headers = self._get_headers()

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for i in range(0, len(texts), self._batch_size):
                batch = texts[i : i + self._batch_size]
                batch_embeddings = await self._call_tei_embed(client, batch, headers)
                results.extend(batch_embeddings)

        return results

    async def _call_tei_embed(
        self,
        client: httpx.AsyncClient,
        batch: list[str],
        headers: dict[str, str],
    ) -> list[list[float]]:
        """Call TEI /embed endpoint with fallback to /v1/embeddings."""
        # 1. Try native TEI endpoint: POST /embed
        native_url = f"{self._base_url}/embed"
        payload = {"inputs": batch, "normalize": True, "truncate": True}
        try:
            response = await client.post(native_url, json=payload, headers=headers)
            if response.status_code == 200:
                data = response.json()
                if isinstance(data, list):
                    return data
                if isinstance(data, dict) and "embeddings" in data:
                    return data["embeddings"]
            logger.debug(
                "TEI /embed returned status %d, falling back to /v1/embeddings",
                response.status_code,
            )
        except httpx.TimeoutException:
            # A slow server stays slow on the compat endpoint; retrying there only
            # doubles the wait before the same failure.
            logger.warning(
                "TEI /embed timed out after %.0fs for a batch of %d texts",
                self._timeout,
                len(batch),
            )
            raise
        except httpx.HTTPError as e:
            logger.debug("TEI native /embed call failed (%s), trying /v1/embeddings", e)

        # 2. Fallback to OpenAI-compatible endpoint: POST /v1/embeddings
        compat_url = f"{self._base_url}/v1/embeddings"
        compat_payload = {"model": self._model, "input": batch}
        response = await client.post(compat_url, json=compat_payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        return [item["embedding"] for item in data["data"]]

    async def health_check(self) -> bool:
        """True when the embedding model answers its health probe."""
        try:
            status = await tei_health_status(
                self._base_url, "embedding", self._api_key, min(self._timeout, 5.0)
            )
        except httpx.HTTPError:
            return False
        return status == 200

    @property
    def dimension(self) -> int:
        """Return embedding vector dimension."""
        return self._dimension
