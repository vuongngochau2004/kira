import pytest

from kira.capabilities.knowledge.search.sparse import encode_document, encode_query, terms


def test_terms_are_lowercased_syllables_and_adjacent_pairs() -> None:
    assert terms("Văn bằng, Chứng chỉ") == [
        "văn",
        "bằng",
        "chứng",
        "chỉ",
        "văn bằng",
        "bằng chứng",
        "chứng chỉ",
    ]


def test_document_numbers_keep_their_parts_together_as_pairs() -> None:
    tokens = terms("Quyết định 1280/QĐ-ĐHĐN")

    assert {"1280", "qđ", "đhđn", "1280 qđ", "qđ đhđn"} <= set(tokens)


def test_decomposed_unicode_matches_composed_text() -> None:
    assert terms("Học viên") == terms("Học viên")


def test_document_vector_weights_repeated_terms_with_saturation() -> None:
    once = encode_document("hồ sơ")
    many = encode_document("hồ sơ hồ sơ hồ sơ hồ sơ")

    weight_once = dict(zip(once.indices, once.values, strict=True))
    weight_many = dict(zip(many.indices, many.values, strict=True))
    index = encode_query("hồ").indices[0]
    assert weight_once[index] < weight_many[index] < weight_once[index] * 4
    assert len(once.indices) == len(set(once.indices))


def test_query_vector_has_unit_weights_and_no_duplicates() -> None:
    vector = encode_query("hồ sơ hồ sơ")

    assert vector.values == [1.0] * len(vector.indices)
    assert len(vector.indices) == len(set(vector.indices)) == 4  # hồ, sơ, "hồ sơ", "sơ hồ"
    assert all(0 <= index < 2**32 for index in vector.indices)


def test_empty_text_gives_an_empty_vector() -> None:
    assert encode_document("  ").indices == []
    assert encode_query("").indices == []


@pytest.mark.parametrize("text", ["Điều 5", "điều 5"])
def test_case_does_not_matter(text: str) -> None:
    assert encode_query(text).indices == encode_query("ĐIỀU 5").indices
