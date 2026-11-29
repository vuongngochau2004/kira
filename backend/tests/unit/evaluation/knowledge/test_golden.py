import json
from pathlib import Path

import pytest

from kira.evaluation.knowledge.golden import Evidence, GoldenSetError, load_golden


def _write(tmp_path: Path, questions: list[dict]) -> Path:
    path = tmp_path / "golden.json"
    path.write_text(json.dumps({"questions": questions}, ensure_ascii=False), encoding="utf-8")
    return path


def test_loads_questions_with_evidence_history_and_reference(tmp_path: Path) -> None:
    path = _write(tmp_path, [
        {"id": "q1", "kind": "followup", "question": " Nó thay thế quyết định nào? ",
         "history": [{"role": "user", "content": "Quyết định có hiệu lực khi nào?"},
                     {"role": "assistant", "content": "Kể từ ngày ký."}],
         "evidence": [{"file": "doc13.pdf", "page": 1, "contains": "882/QĐ-ĐHĐN"}],
         "answer": "Quyết định 882/QĐ-ĐHĐN"},
        {"id": "q2", "kind": "no_answer", "question": "Học phí năm 2026?"},
    ])  # fmt: skip

    first, second = load_golden(path)

    assert first.question == "Nó thay thế quyết định nào?" and first.answerable
    assert first.evidence == [Evidence("doc13.pdf", 1, "882/QĐ-ĐHĐN")]
    assert first.files == {"doc13.pdf"} and len(first.history) == 2
    assert not second.answerable and second.evidence == [] and second.answer is None


@pytest.mark.parametrize(
    "question",
    [
        {
            "id": "q1",
            "kind": "lookup",
            "question": "Có bằng chứng không?",
        },  # answerable, no evidence
        {"id": "q1", "kind": "no_answer", "question": "x", "evidence": [{"file": "a.pdf"}]},
        {"id": "q1", "kind": "guess", "question": "x", "evidence": [{"file": "a.pdf"}]},
        {"id": "", "kind": "lookup", "question": "x", "evidence": [{"file": "a.pdf"}]},
        {
            "id": "q1",
            "kind": "no_answer",
            "question": "x",
            "history": [{"role": "system", "content": "x"}],
        },
    ],
)
def test_rejects_malformed_questions(tmp_path: Path, question: dict) -> None:
    with pytest.raises(GoldenSetError):
        load_golden(_write(tmp_path, [question]))


def test_rejects_duplicate_ids_and_unreadable_files(tmp_path: Path) -> None:
    duplicate = {"id": "q1", "kind": "no_answer", "question": "x"}
    with pytest.raises(GoldenSetError, match="unique"):
        load_golden(_write(tmp_path, [duplicate, duplicate]))
    with pytest.raises(GoldenSetError):
        load_golden(tmp_path / "missing.json")


def test_evidence_matches_file_page_range_and_folded_text() -> None:
    evidence = Evidence("doc13.pdf", page=2, contains="Có hiệu lực  KỂ TỪ ngày ký")
    text = "Điều 2. Quyết định này có hiệu lực\nkể từ ngày ký."

    assert evidence.matches("doc13.pdf", 1, 3, text)
    assert not evidence.matches("doc14.pdf", 1, 3, text)
    assert not evidence.matches("doc13.pdf", 3, 4, text)
    assert not evidence.matches("doc13.pdf", 2, 2, "Điều 3. Thi hành.")
    assert Evidence("quy-trinh.docx").matches("quy-trinh.docx", None, None, "bất kỳ")
    assert Evidence("doc04.pdf", contains="38621002").matches("doc04.pdf", 1, 1, "số 024.3862 1002")
