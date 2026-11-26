import io

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ocr_server.engine import Line
from ocr_server.main import create_app


class FakeEngine:
    device = "cpu"

    def __init__(self) -> None:
        self.shapes: list[tuple[int, ...]] = []

    def recognize(self, image: np.ndarray) -> list[Line]:
        self.shapes.append(image.shape)
        return [Line(text="Độc lập - Tự do", box=[[1, 2], [30, 2], [30, 9], [1, 9]], score=0.93)]


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def client(engine: FakeEngine):
    with TestClient(create_app(lambda: engine)) as test_client:
        yield test_client


def _png(mode: str = "RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, (40, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "device": "cpu"}


def test_ocr_returns_lines_in_the_contract_shape(client: TestClient, engine: FakeEngine) -> None:
    response = client.post(
        "/ocr", files={"file": ("page.png", _png("L"), "image/png")}, data={"lang": "vi"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "lines": [
            {"text": "Độc lập - Tự do", "box": [[1, 2], [30, 2], [30, 9], [1, 9]], "score": 0.93}
        ]
    }
    assert engine.shapes == [(20, 40, 3)]  # greyscale input is converted to RGB


def test_ocr_rejects_other_languages(client: TestClient) -> None:
    response = client.post(
        "/ocr", files={"file": ("page.png", _png(), "image/png")}, data={"lang": "ch"}
    )

    assert response.status_code == 400


def test_ocr_rejects_a_file_that_is_not_an_image(client: TestClient) -> None:
    response = client.post("/ocr", files={"file": ("page.png", b"not an image", "image/png")})

    assert response.status_code == 400


def _pdf(pages: int) -> bytes:
    document = pymupdf.open()
    for number in range(pages):
        document.new_page(width=200, height=100).insert_text((20, 50), f"Trang {number + 1}")
    return document.tobytes()


def test_render_returns_the_pdf_page_at_ocr_resolution(client: TestClient) -> None:
    response = client.post(
        "/render", files={"file": ("doc.pdf", _pdf(2), "application/pdf")}, data={"page": "2"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-page-count"] == "2"
    with Image.open(io.BytesIO(response.content)) as image:
        assert image.size == (600, 300)  # 200 x 100 pt at zoom 3


def test_render_rejects_a_page_outside_the_document(client: TestClient) -> None:
    response = client.post(
        "/render", files={"file": ("doc.pdf", _pdf(1), "application/pdf")}, data={"page": "3"}
    )

    assert response.status_code == 400


def test_render_rejects_a_file_that_is_not_a_pdf(client: TestClient) -> None:
    response = client.post("/render", files={"file": ("doc.pdf", _png(), "application/pdf")})

    assert response.status_code == 400


def test_test_page_is_served(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "KIRA OCR" in response.text
