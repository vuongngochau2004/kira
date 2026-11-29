"""HTTP API of the OCR server, as KIRA's ``kira/providers/ocr.py`` calls it (docs/deployment.md).

POST /ocr     multipart: file=<page image>, lang=vi -> {"lines": [{"text", "box", "score"}]}
GET  /health  200 once the models are loaded: {"status": "ok", "device": "gpu" | "cpu"}

For testing by hand: GET / is a page that shows the lines read on an image or PDF page, and
POST /render turns one PDF page into the PNG that KIRA would send.
"""

import io
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Protocol

import numpy as np
import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from PIL import Image, UnidentifiedImageError

from ocr_server.engine import Line

logger = logging.getLogger(__name__)

LANGUAGES = frozenset({"vi"})
MAX_UPLOAD_BYTES = 30 * 1024 * 1024
RENDER_ZOOM = 3.0  # as kira/capabilities/knowledge/documents/ingestion/pdf.py OCR_ZOOM: 216 dpi
TEST_PAGE = Path(__file__).with_name("test_page.html")


class Recognizer(Protocol):
    device: str

    def recognize(self, image: np.ndarray) -> list[Line]: ...


def _load_engine() -> Recognizer:
    from ocr_server.engine import Engine

    return Engine()


async def _read(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File larger than 30 MB")
    return data


def _decode(data: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return np.asarray(image.convert("RGB"))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"Not a readable image: {exc}") from exc


def render_pdf_page(data: bytes, page: int) -> tuple[bytes, int]:
    """PNG of a 1-based PDF page at KIRA's OCR resolution, and the document's page count."""
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=f"Not a readable PDF: {exc}") from exc
    with document:
        if not document.is_pdf:  # PyMuPDF also opens images as one-page documents
            raise HTTPException(status_code=400, detail="Not a PDF")
        if not 1 <= page <= document.page_count:
            raise HTTPException(
                status_code=400, detail=f"Page {page} outside 1..{document.page_count}"
            )
        matrix = pymupdf.Matrix(RENDER_ZOOM, RENDER_ZOOM)
        return document[page - 1].get_pixmap(matrix=matrix).tobytes("png"), document.page_count


def create_app(load_engine: Callable[[], Recognizer] = _load_engine) -> FastAPI:
    engine: list[Recognizer] = []

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        engine.append(await run_in_threadpool(load_engine))
        logger.info("OCR models loaded")
        yield

    app = FastAPI(title="KIRA OCR", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "device": engine[0].device}

    @app.post("/ocr")
    async def ocr(
        file: Annotated[UploadFile, File()],
        lang: Annotated[str, Form()] = "vi",
    ) -> dict[str, list[dict[str, object]]]:
        if lang not in LANGUAGES:
            raise HTTPException(status_code=400, detail=f"Unsupported language {lang!r}")
        image = _decode(await _read(file))
        lines = await run_in_threadpool(engine[0].recognize, image)
        return {"lines": [asdict(line) for line in lines]}

    @app.post("/render")
    async def render(
        file: Annotated[UploadFile, File()],
        page: Annotated[int, Form()] = 1,
    ) -> Response:
        png, page_count = await run_in_threadpool(render_pdf_page, await _read(file), page)
        return Response(png, media_type="image/png", headers={"X-Page-Count": str(page_count)})

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def test_page() -> str:
        return TEST_PAGE.read_text(encoding="utf-8")

    return app
