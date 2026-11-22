"""Pick the extractor for a file type.

- PDF: Docling, falling back to PyMuPDF + OCR when Docling fails or its text fails the
  Vietnamese quality gate.
- DOCX: python-docx.
- TXT / MD: plain read.
"""

import asyncio
import logging
from dataclasses import asdict
from pathlib import Path

from kira.config import settings
from kira.documents.processing.constants import SUPPORTED_TYPES
from kira.documents.processing.extraction.docx import extract_docx
from kira.documents.processing.extraction.pdf_docling import extract_pdf_docling
from kira.documents.processing.extraction.pdf_pymupdf import extract_pdf_pymupdf
from kira.documents.processing.extraction.text import extract_text_file
from kira.documents.processing.models import ExtractionResult
from kira.documents.processing.quality_checker import analyze_vietnamese_text_quality
from kira.providers.ocr import PaddleOCR

logger = logging.getLogger(__name__)


async def extract_pdf(file_path: str, ocr: PaddleOCR | None = None) -> ExtractionResult:
    """Extract a PDF with Docling; fall back to PyMuPDF + OCR on failure or poor text."""
    docling_result = await extract_pdf_docling(file_path)
    if docling_result.success:
        report = analyze_vietnamese_text_quality(
            docling_result.text,
            lang=settings.ocr_lang,
            fallback_score=settings.docling_quality_fallback_score,
        )
        if not report.should_fallback:
            if report.issues:
                docling_result.metadata["docling_quality"] = asdict(report)
            return docling_result
        reason = "Docling text failed the Vietnamese quality gate: " + ", ".join(report.issues)
    else:
        reason = docling_result.error or "Docling extraction failed"

    logger.warning("Falling back to PyMuPDF + OCR for %s: %s", file_path, reason)
    fallback = await extract_pdf_pymupdf(
        file_path, use_ocr_fallback=True, force_ocr_all=True, ocr=ocr
    )
    fallback.metadata["fallback_from"] = "docling"
    fallback.metadata["docling_error"] = reason
    return fallback


async def extract_content(
    file_path: str, file_type: str, ocr: PaddleOCR | None = None
) -> ExtractionResult:
    """Extract text from a supported file."""
    if not Path(file_path).exists():
        return ExtractionResult(success=False, error=f"File not found: {file_path}")

    file_type = file_type.lower().strip().lstrip(".")
    if file_type not in SUPPORTED_TYPES:
        return ExtractionResult(success=False, error=f"Unsupported file type: {file_type}")

    logger.info("Extracting %s (format: %s)", file_path, file_type)
    try:
        if file_type == "pdf":
            result = await extract_pdf(file_path, ocr=ocr)
        elif file_type == "docx":
            result = extract_docx(file_path)
        else:
            result = extract_text_file(file_path)
    except Exception as e:
        logger.error("Extraction failed for %s: %s", file_path, e, exc_info=True)
        return ExtractionResult(success=False, error=f"Extraction failed: {e}")

    if not result.success:
        logger.error("Extraction failed for %s: %s", file_path, result.error)
        return result

    result.metadata.setdefault("ocr_used", False)
    result.metadata.setdefault(
        "extraction_method", "ocr" if result.metadata["ocr_used"] else "normal"
    )
    logger.info(
        "Extraction done: method=%s pages=%d",
        result.metadata["extraction_method"],
        result.pages,
    )
    return result


def extract_content_sync(
    file_path: str, file_type: str, ocr: PaddleOCR | None = None
) -> ExtractionResult:
    """Synchronous wrapper for ``extract_content``."""
    return asyncio.run(extract_content(file_path, file_type, ocr=ocr))
