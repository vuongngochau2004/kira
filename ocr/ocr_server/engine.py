"""OCR models: PaddleOCR finds the text lines, VietOCR reads them.

PaddleOCR's own recognition models (PP-OCRv5 latin, PP-OCRv6) lack most Vietnamese letters
(ạ, ậ, ộ, ự, ế, ...), so only its language-independent line detector is used.

Both run on the GPU by default (OCR_DEVICE=gpu): about 1.5 s per dense A4 page on an RTX 5060 Ti,
against about 11 s on the CPU (OCR_DEVICE=cpu), with the same text.

Run ``python -m ocr_server.engine`` to download every model ahead of time (the Docker build does).
"""

import hashlib
import logging
import os
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
from PIL import Image

from ocr_server.segments import crop_line, split_line

logger = logging.getLogger(__name__)

DETECTION_MODEL = "PP-OCRv5_server_det"
RECOGNITION_CONFIG = Path(__file__).with_name("vgg_transformer.yml")
WEIGHTS_URL = "https://vocr.vn/data/vietocr/vgg_transformer.pth"
WEIGHTS_SHA256 = "380512193a8b6cbf6fad80deacdc9b6939d10d473d199892fc6408d13775ea59"
MIN_PIECE_SCORE = 0.6
MODEL_DIR = Path(os.environ.get("OCR_MODEL_DIR", Path.home() / ".cache" / "kira-ocr"))
DEVICES = ("gpu", "cpu")


@dataclass(frozen=True)
class Line:
    """One recognised line: its text, the detected polygon in image pixels, and a confidence."""

    text: str
    box: list[list[int]]
    score: float


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def recognition_weights(model_dir: Path = MODEL_DIR) -> Path:
    """The VietOCR weights file, downloaded once and checked against its SHA-256."""
    path = model_dir / "vgg_transformer.pth"
    if not path.exists():
        model_dir.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        logger.info("Downloading %s", WEIGHTS_URL)
        urllib.request.urlretrieve(WEIGHTS_URL, partial)  # noqa: S310 (fixed https URL)
        partial.rename(path)
    if _sha256(path) != WEIGHTS_SHA256:
        raise RuntimeError(f"{path} does not match the expected SHA-256; delete it and retry")
    return path


def configured_device() -> str:
    """OCR_DEVICE, ``gpu`` (default) or ``cpu``."""
    device = os.environ.get("OCR_DEVICE", "gpu").strip().lower()
    if device not in DEVICES:
        raise RuntimeError(f"OCR_DEVICE must be one of {', '.join(DEVICES)}, not {device!r}")
    return device


def _require_gpu() -> None:
    import paddle
    import torch

    if not (paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0):
        raise RuntimeError("OCR_DEVICE=gpu but PaddlePaddle sees no CUDA GPU (set OCR_DEVICE=cpu)")
    if not torch.cuda.is_available():
        raise RuntimeError("OCR_DEVICE=gpu but PyTorch sees no CUDA GPU (set OCR_DEVICE=cpu)")


def _reading_order(box: np.ndarray) -> tuple[float, float]:
    return float(box[:, 1].min()), float(box[:, 0].min())


def join_pieces(
    boxes: list[np.ndarray], owners: list[int], texts: list[str], scores: list[float]
) -> list[Line]:
    """One line per box from the pieces read in it. Pieces below MIN_PIECE_SCORE are dropped:
    VietOCR invents words for handwriting, signatures and stamps, and scores them about 0.5 or
    less, while printed text scores above 0.8."""
    parts: list[list[str]] = [[] for _ in boxes]
    confidences: list[list[float]] = [[] for _ in boxes]
    for owner, text, score in zip(owners, texts, scores, strict=True):
        if text.strip() and score >= MIN_PIECE_SCORE:
            parts[owner].append(text.strip())
            confidences[owner].append(float(score))
    return [
        Line(
            text=" ".join(line_parts),
            box=np.asarray(box).round().astype(int).tolist(),
            score=round(sum(line_scores) / len(line_scores), 4),
        )
        for box, line_parts, line_scores in zip(boxes, parts, confidences, strict=True)
        if line_parts
    ]


class Engine:
    """Detect and read the text lines of one page image. One page at a time (the models are not
    thread-safe), so concurrent requests wait for each other."""

    def __init__(self, model_dir: Path = MODEL_DIR, device: str | None = None):
        from paddleocr import TextDetection
        from vietocr.tool.config import Cfg
        from vietocr.tool.predictor import Predictor

        self.device = device or configured_device()
        if self.device == "gpu":
            _require_gpu()
            self._detector = TextDetection(model_name=DETECTION_MODEL, device="gpu:0")
        else:
            # oneDNN fails on PaddlePaddle 3.3-3.4 CPU inference
            # ("ConvertPirAttribute2RuntimeAttribute").
            self._detector = TextDetection(
                model_name=DETECTION_MODEL, device="cpu", enable_mkldnn=False
            )
        config = Cfg(yaml.safe_load(RECOGNITION_CONFIG.read_text(encoding="utf-8")))
        config["weights"] = str(recognition_weights(model_dir))
        config["device"] = "cuda" if self.device == "gpu" else "cpu"
        self._recognizer = Predictor(config)
        self._lock = threading.Lock()
        logger.info("OCR engine on %s", self.device)

    def recognize(self, image: np.ndarray) -> list[Line]:
        """Lines of an RGB page image, top to bottom."""
        with self._lock:
            found = self._detector.predict(np.ascontiguousarray(image[:, :, ::-1]))  # BGR
            boxes = sorted(found[0]["dt_polys"], key=_reading_order)
            pieces: list[Image.Image] = []
            owners: list[int] = []
            for index, box in enumerate(boxes):
                for piece in split_line(crop_line(image, box)):
                    if piece.size:
                        pieces.append(Image.fromarray(piece))
                        owners.append(index)
            if not pieces:
                return []
            texts, scores = self._recognizer.predict_batch(pieces, return_prob=True)
        return join_pieces(boxes, owners, texts, scores)


def download_models(model_dir: Path = MODEL_DIR) -> None:
    """Fetch both models into their caches without loading them. Importing the CUDA build of
    PaddlePaddle needs the GPU driver (libcuda.so.1), which a docker build does not have; PaddleX's
    downloader does not import it."""
    from paddlex.inference.utils.official_models import official_models

    recognition_weights(model_dir)
    official_models[DETECTION_MODEL]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    download_models()
    print(f"Models ready ({DETECTION_MODEL}, VietOCR vgg_transformer in {MODEL_DIR})")
