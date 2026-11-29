from kira.capabilities.knowledge.documents.ingestion.quality import (
    analyze_vietnamese_text_quality,
    needs_ocr,
)

CORRUPTED = (
    "CONG HOA xA 1191 CHU NGHTA VIT NAM\n"
    "Dc 1p - Tir do - Hinh phñc\n"
    "QUYET DNH\n"
    "V vic ban hãnh Quy d!nh m&i thinh giãng và quãn 1 cong tác thinh giáng\n"
    "Can cu Luat Giao duc dai hoc va cac quy dinh ve dao tao cua nha truong\n"
    "Truong Dai hoc Bach khoa ban hanh quy dinh ve cong tac quan ly dao tao\n"
    "Cac don vi, to chuc va ca nhan co lien quan chiu trach nhiem thi hanh"
)

CLEAN = (
    "CỘNG HOÀ XÃ HỘI CHỦ NGHĨA VIỆT NAM\n"
    "Độc lập - Tự do - Hạnh phúc\n"
    "QUYẾT ĐỊNH\n"
    "Về việc ban hành Quy định mời thỉnh giảng và quản lý công tác thỉnh giảng"
)


def test_corrupted_text_layer_needs_ocr() -> None:
    report = analyze_vietnamese_text_quality(CORRUPTED)

    assert {"many_unaccented_vietnamese_terms", "mojibake_or_placeholder_chars"} <= set(
        report.issues
    )
    assert needs_ocr(CORRUPTED)


def test_clean_text_layer_is_kept() -> None:
    assert analyze_vietnamese_text_quality(CLEAN).score == 0
    assert not needs_ocr(CLEAN)


def test_empty_page_needs_ocr() -> None:
    assert needs_ocr("")
    assert needs_ocr("   \n ")
