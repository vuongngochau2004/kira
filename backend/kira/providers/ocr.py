"""Client for the self-hosted PaddleOCR HTTP service."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from kira.config import settings

logger = logging.getLogger(__name__)

BBox = tuple[float, float, float, float]  # x0, y0, x1, y1 in image pixels

_PLAIN_LINE_HEIGHT = 20.0  # synthetic line height when the server returns text without boxes


@dataclass(frozen=True)
class OCRLine:
    """One recognised text line and its box in image pixels."""

    text: str
    box: BBox
    score: float = 1.0


@dataclass(frozen=True)
class OCRPage:
    """All lines recognised on one page image and their mean confidence.

    ``positioned`` is False when the server returned plain text: the line boxes then only encode
    reading order and must not be used as positions on the page.
    """

    lines: list[OCRLine]
    confidence: float
    positioned: bool = True


def _box_from_points(points: list[list[float]]) -> BBox:
    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def parse_ocr_response(data: dict[str, Any]) -> OCRPage:
    """Read ``{"lines": [{text, box, score}]}``, falling back to a plain ``{"text": ...}``."""
    lines = [
        OCRLine(
            text=str(item["text"]).strip(),
            box=_box_from_points(item["box"]),
            score=float(item.get("score", 1.0)),
        )
        for item in data.get("lines") or []
        if isinstance(item, dict) and str(item.get("text", "")).strip() and item.get("box")
    ]
    if lines:
        return OCRPage(lines, sum(line.score for line in lines) / len(lines))

    texts = [text.strip() for text in str(data.get("text") or "").splitlines() if text.strip()]
    stacked = [
        OCRLine(
            text=text,
            box=(0.0, index * _PLAIN_LINE_HEIGHT, 0.0, (index + 1) * _PLAIN_LINE_HEIGHT - 2),
        )
        for index, text in enumerate(texts)
    ]
    confidence = float(data.get("confidence") or (1.0 if stacked else 0.0))
    return OCRPage(stacked, confidence, positioned=not stacked)


class PaddleOCR:
    """Recognise text lines on page images through ``POST {base_url}/ocr``."""

    def __init__(
        self,
        base_url: str | None = None,
        language: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        retry_delay_seconds: float = 1.0,
    ):
        self._base_url = (settings.ocr_base_url if base_url is None else base_url).rstrip("/")
        self._language = language or settings.ocr_lang
        self._timeout = timeout or settings.ocr_timeout
        self._max_retries = max(1, max_retries or settings.ocr_max_retries)
        self._retry_delay = retry_delay_seconds

    @property
    def available(self) -> bool:
        return settings.ocr_enabled and bool(self._base_url)

    async def recognize(self, image_bytes: bytes, language: str | None = None) -> OCRPage:
        """OCR one page image. Retries timeouts, 429 and 5xx; raises on final failure."""
        if not self.available:
            raise RuntimeError("OCR is disabled or not configured (OCR_ENABLED, OCR_BASE_URL)")

        files = {"file": ("page.png", image_bytes, "image/png")}
        data = {"lang": language or self._language}
        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for attempt in range(self._max_retries):
                try:
                    response = await client.post(f"{self._base_url}/ocr", files=files, data=data)
                    response.raise_for_status()
                    return parse_ocr_response(response.json() or {})
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    if 400 <= status < 500 and status != 429:
                        raise
                    last_error = exc
                except httpx.HTTPError as exc:
                    last_error = exc
                logger.warning(
                    "OCR attempt %d/%d failed: %s", attempt + 1, self._max_retries, last_error
                )
                if attempt < self._max_retries - 1:
                    await asyncio.sleep(self._retry_delay * 2**attempt)
        raise RuntimeError(f"OCR failed after {self._max_retries} attempts: {last_error}")

    async def health_check(self) -> bool:
        if not self.available:
            return False
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self._base_url}/health")
            return response.status_code == 200
        except httpx.HTTPError:
            return False
