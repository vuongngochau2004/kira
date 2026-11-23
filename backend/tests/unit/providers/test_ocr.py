from unittest.mock import AsyncMock, patch

import httpx
import pytest

from kira.providers.ocr import OCRLine, OCRPage, PaddleOCR, parse_ocr_response


def test_parse_ocr_response_reads_quadrilateral_boxes_and_scores() -> None:
    data = {
        "lines": [
            {"text": "QUYẾT ĐỊNH", "box": [[10, 20], [110, 22], [110, 50], [10, 48]], "score": 0.9},
            {"text": "  ", "box": [[0, 0], [1, 0], [1, 1], [0, 1]], "score": 0.1},
            {"text": "Điều 1.", "box": [[10, 60], [80, 60], [80, 90], [10, 90]], "score": 0.7},
        ]
    }

    page = parse_ocr_response(data)

    assert page.positioned and page.lines == [
        OCRLine(text="QUYẾT ĐỊNH", box=(10.0, 20.0, 110.0, 50.0), score=0.9),
        OCRLine(text="Điều 1.", box=(10.0, 60.0, 80.0, 90.0), score=0.7),
    ]
    assert page.confidence == pytest.approx(0.8)


def test_parse_ocr_response_without_boxes_stacks_plain_text_lines() -> None:
    page = parse_ocr_response({"text": "Dòng một\nDòng hai", "confidence": 0.6})

    assert [line.text for line in page.lines] == ["Dòng một", "Dòng hai"]
    assert page.lines[0].box[1] < page.lines[1].box[1]  # reading order only
    assert page.confidence == 0.6 and not page.positioned


def test_parse_ocr_response_of_a_blank_page_is_empty() -> None:
    assert parse_ocr_response({"lines": []}) == OCRPage([], 0.0)


async def test_recognize_retries_server_errors_then_returns_lines() -> None:
    ok = httpx.Response(
        200,
        json={"lines": [{"text": "Nội dung", "box": [[0, 0], [5, 0], [5, 2], [0, 2]], "score": 1}]},
        request=httpx.Request("POST", "http://ocr.local/ocr"),
    )
    failed = httpx.Response(503, request=httpx.Request("POST", "http://ocr.local/ocr"))
    ocr = PaddleOCR(base_url="http://ocr.local", max_retries=2, retry_delay_seconds=0)

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=[failed, ok]) as post:
        page = await ocr.recognize(b"png-bytes")

    assert [line.text for line in page.lines] == ["Nội dung"]
    assert post.await_count == 2
    assert post.await_args.kwargs["data"] == {"lang": "vi"}


async def test_recognize_fails_when_ocr_is_not_configured() -> None:
    with pytest.raises(RuntimeError, match="not configured"):
        await PaddleOCR(base_url="").recognize(b"png-bytes")
