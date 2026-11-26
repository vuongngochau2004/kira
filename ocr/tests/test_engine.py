import numpy as np
import pytest

from ocr_server.engine import configured_device, join_pieces

BOX = np.array([[0.4, 1.6], [10, 2], [10, 8], [0, 8]])


def test_pieces_of_a_line_are_joined_in_order_with_their_mean_score() -> None:
    lines = join_pieces([BOX], [0, 0], ["Căn cứ Nghị định", "số 86/2022/NĐ-CP"], [0.9, 0.8])

    assert len(lines) == 1
    assert lines[0].text == "Căn cứ Nghị định số 86/2022/NĐ-CP"
    assert lines[0].score == 0.85
    assert lines[0].box == [[0, 2], [10, 2], [10, 8], [0, 8]]


def test_low_score_pieces_are_dropped_but_the_rest_of_the_line_is_kept() -> None:
    lines = join_pieces(
        [BOX, BOX],
        [0, 0, 1],
        ["Ý kiến của lãnh đạo", "CONTERPRESSIONALIZED", "030000100000003"],
        [0.92, 0.41, 0.33],
    )

    assert [line.text for line in lines] == ["Ý kiến của lãnh đạo"]
    assert lines[0].score == 0.92


def test_device_defaults_to_gpu_and_rejects_unknown_values(monkeypatch) -> None:
    monkeypatch.delenv("OCR_DEVICE", raising=False)
    assert configured_device() == "gpu"

    monkeypatch.setenv("OCR_DEVICE", " CPU ")
    assert configured_device() == "cpu"

    monkeypatch.setenv("OCR_DEVICE", "cuda")
    with pytest.raises(RuntimeError, match="OCR_DEVICE"):
        configured_device()
