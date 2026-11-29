from pathlib import Path

from kira.capabilities.knowledge.documents.ingestion.chunk import chunk_document
from kira.capabilities.knowledge.documents.ingestion.pdf import parse_pdf
from kira.evaluation.knowledge.golden import load_golden

CORPUS = Path(__file__).resolve().parents[5] / "eval" / "comparison"


async def test_comparison_passages_survive_pdf_ingestion_on_their_labeled_pages():
    questions = load_golden(CORPUS / "golden.json")
    assert {question.id for question in questions} == {"c01-approval", "c02-submission"}
    evidence = [item for question in questions for item in question.evidence]
    for filename in sorted({item.file for item in evidence}):
        model = await parse_pdf(str(CORPUS / filename), None)  # type: ignore[arg-type]
        chunks = chunk_document(model, filename, max_tokens=400)
        for item in (e for e in evidence if e.file == filename):
            assert any(
                chunk.page_start == chunk.page_end == item.page
                and item.matches(filename, chunk.page_start, chunk.page_end, chunk.text)
                for chunk in chunks
            ), item


def test_exact_page_grading_rejects_another_copy_of_the_same_file_and_extra_citations():
    from kira.evaluation.knowledge.comparison import exact_evidence

    question = load_golden(CORPUS / "golden.json")[1]
    (expected,) = question.evidence
    good = {
        "document_id": "new",
        "filename": expected.file,
        "page_start": 2,
        "page_end": 2,
        "text": expected.contains,
    }
    pair = {expected.file: "new"}
    assert exact_evidence(question, [good], pair)
    for overrides in (
        {"document_id": "other"},
        {"page_start": None},
        {"page_end": 3},
        {"text": "Điều 2. Tiếp nhận đơn"},
    ):
        assert not exact_evidence(question, [good, {**good, **overrides}], pair)
    assert not exact_evidence(question, [], pair)


def test_missing_comparison_run_and_pending_review_cannot_count_as_correct(tmp_path):
    from kira.evaluation.knowledge.comparison import compare_reports

    question = load_golden(CORPUS / "golden.json")[1]
    (expected,) = question.evidence
    citation = {
        "document_id": "new",
        "filename": expected.file,
        "page_start": 2,
        "page_end": 2,
        "text": expected.contains,
    }
    baseline = {"questions": [{"id": question.id, "answer": "sample", "citations": [citation]}]}
    ids = {expected.file: "new"}
    reports = compare_reports([question], baseline, tmp_path, ids, {})
    assert reports["fully_correct"] == {"baseline": 0, "comparison": 0}
    assert reports["cases"][0]["baseline"]["fully_correct"] is None
    assert reports["cases"][0]["comparison"]["error"]
    reviews = {question.id: {"baseline": True, "comparison": True}}
    reports = compare_reports([question], baseline, tmp_path, ids, reviews)
    assert reports["fully_correct"] == {"baseline": 1, "comparison": 0}


def test_failed_agent_keeps_model_costs_but_has_no_user_visible_answer(tmp_path):
    import json

    from kira.evaluation.knowledge.comparison import compare_reports

    question = load_golden(CORPUS / "golden.json")[0]
    (tmp_path / f"{question.id}.json").write_text("")
    trace = {
        "input_tokens": 123,
        "output_tokens": 45,
        "elapsed_ms": 8900,
        "user_visible_ms": 8900,
        "first_token_ms": 200,
        "model_calls": 2,
        "tools": [
            {"tool": "mcp__kira__search_documents", "side": "A"},
            {"tool": "mcp__kira__read_document_page", "side": "A"},
        ],
    }
    (tmp_path / f"{question.id}.log").write_text(
        json.dumps({"error": "Bad citation", "failure_stage": "evidence", "trace": trace})
    )
    baseline = {
        "questions": [
            {
                "id": question.id,
                "answer": "example",
                "first_token_seconds": 1.5,
                "total_seconds": 2.5,
                "trace": {
                    "search_calls": 1,
                    "model_calls": 1,
                    "first_token_ms": 1400,
                    "input_tokens": None,
                    "output_tokens": None,
                },
            }
        ]
    }
    result = compare_reports([question], baseline, tmp_path, {}, {})["cases"][0]
    agent = result["comparison"]
    assert agent["failure_stage"] == "evidence" and agent["error"] == "Bad citation"
    assert agent["metrics"] == {
        "elapsed_ms": 8900,
        "first_user_visible_ms": None,
        "first_model_token_ms": 200,
        "input_tokens": 123,
        "output_tokens": 45,
        "usage_source": "provider",
        "model_calls": 2,
        "search_calls": 1,
    }
    assert result["baseline"]["metrics"] == {
        "elapsed_ms": 2500,
        "first_user_visible_ms": 1500,
        "first_model_token_ms": 1400,
        "input_tokens": None,
        "output_tokens": None,
        "usage_source": "unavailable",
        "model_calls": 1,
        "search_calls": 1,
    }
