import numpy as np

from ocr_server.segments import MAX_ASPECT, crop_line, cut_points, split_line

HEIGHT = 40


def _line(words: list[int], gap: int, letter_gap: int = 2) -> np.ndarray:
    """A white line image with black 'letters' (10 px wide) grouped into words of n letters."""
    columns: list[np.ndarray] = []
    white = np.full((HEIGHT, 1), 255, np.uint8)
    for index, letters in enumerate(words):
        if index:
            columns += [white] * gap
        for letter in range(letters):
            if letter:
                columns += [white] * letter_gap
            columns.append(np.zeros((HEIGHT, 10), np.uint8))
    return np.hstack(columns)


def test_short_line_is_not_cut() -> None:
    line = _line([5, 5], gap=15)
    assert line.shape[1] <= HEIGHT * MAX_ASPECT
    assert len(split_line(line)) == 1


def test_long_line_is_cut_between_words_not_letters() -> None:
    line = _line([8] * 12, gap=15)
    pieces = split_line(line)

    assert len(pieces) > 1
    assert sum(piece.shape[1] for piece in pieces) == line.shape[1]
    assert all(piece.shape[1] <= HEIGHT * MAX_ASPECT for piece in pieces)
    # every cut lands in a word gap: the columns next to it are white
    edge = 0
    for piece in pieces[:-1]:
        edge += piece.shape[1]
        assert line[:, edge - 2 : edge + 2].min() == 255


def test_line_without_word_gaps_is_cut_at_the_limit() -> None:
    blank = np.zeros(2000, dtype=bool)
    cuts = cut_points(blank, height=HEIGHT)

    limit = int(HEIGHT * MAX_ASPECT)
    assert cuts == list(range(limit, 2000, limit))


def test_crop_line_keeps_a_margin_inside_the_image() -> None:
    image = np.zeros((100, 200, 3), np.uint8)
    box = np.array([[1, 10], [150, 10], [150, 30], [1, 30]])

    crop = crop_line(image, box)

    assert crop.shape == (26, 153, 3)  # y 7..33, x 0 (clamped)..153
