"""Cut text-line images into pieces VietOCR can read.

VietOCR resizes every input to 32 px high and at most 512 px wide (a 16:1 ratio). A full line of an
A4 page is about 35:1, so it would be squeezed to half its width, and the model then drops or
invents words. Lines wider than ``max_aspect`` are therefore cut at the widest blank gap
(between words).
"""

import numpy as np

MAX_ASPECT = 12.0  # width / height of a piece, below VietOCR's 16:1 limit
MIN_GAP_RATIO = 0.12  # a blank run narrower than this x line height is a gap between letters
_PAD = 3  # pixels kept around a detected line box


def crop_line(image: np.ndarray, box: np.ndarray) -> np.ndarray:
    """The axis-aligned crop around a detected line polygon, with a small margin."""
    height, width = image.shape[:2]
    x0, y0 = np.floor(box.min(axis=0)).astype(int) - _PAD
    x1, y1 = np.ceil(box.max(axis=0)).astype(int) + _PAD
    return image[max(0, y0) : min(height, y1), max(0, x0) : min(width, x1)]


def _otsu_threshold(gray: np.ndarray) -> float:
    histogram = np.bincount(gray.ravel(), minlength=256).astype(float)
    total = histogram.sum()
    levels = np.arange(256)
    weight_dark = np.cumsum(histogram)
    weight_light = total - weight_dark
    sum_dark = np.cumsum(histogram * levels)
    mean_dark = sum_dark / np.maximum(weight_dark, 1)
    mean_light = (sum_dark[-1] - sum_dark) / np.maximum(weight_light, 1)
    between = weight_dark * weight_light * (mean_dark - mean_light) ** 2
    return float(np.argmax(between))


def blank_columns(line: np.ndarray) -> np.ndarray:
    """True for each column with (almost) no dark pixels."""
    gray = line if line.ndim == 2 else line[..., :3].mean(axis=2).astype(np.uint8)
    ink = (gray <= _otsu_threshold(gray)).sum(axis=0)
    return ink <= max(1, round(line.shape[0] * 0.02))


def _widest_gap(blank: np.ndarray, start: int, stop: int) -> tuple[int, int] | None:
    """(first column, length) of the widest blank run in [start, stop); the rightmost wins ties."""
    best: tuple[int, int] | None = None
    run = 0
    for x in range(start, stop):
        run = run + 1 if blank[x] else 0
        if run and (best is None or run >= best[1]):
            best = (x - run + 1, run)
    return best


def cut_points(blank: np.ndarray, height: int, max_aspect: float = MAX_ASPECT) -> list[int]:
    """Columns at which to cut a line ``len(blank)`` px wide into pieces of at most max_aspect."""
    width = len(blank)
    limit = max(1, int(height * max_aspect))
    cuts: list[int] = []
    start = 0
    while width - start > limit:
        gap = _widest_gap(blank, start + limit // 2, start + limit)
        # no space between words in reach: cut at the limit
        word_gap = gap is not None and gap[1] >= height * MIN_GAP_RATIO
        cut = gap[0] + gap[1] // 2 if gap and word_gap else start + limit
        cuts.append(cut)
        start = cut
    return cuts


def split_line(line: np.ndarray, max_aspect: float = MAX_ASPECT) -> list[np.ndarray]:
    """The line image, cut into pieces at most ``max_aspect`` times as wide as high."""
    height, width = line.shape[:2]
    if height == 0 or width <= height * max_aspect:
        return [line]
    edges = [0, *cut_points(blank_columns(line), height, max_aspect), width]
    return [line[:, left:right] for left, right in zip(edges, edges[1:], strict=False)]
