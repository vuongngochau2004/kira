from kira.evaluation.knowledge.report import percentile, render, summarize
from kira.evaluation.knowledge.runner import QuestionResult


def _result(qid: str, answerable: bool = True, **fields) -> QuestionResult:
    return QuestionResult(qid, "lookup" if answerable else "no_answer", answerable, **fields)


RESULTS = [
    _result("q1", evidence_found=1, evidence_total=1, citations=[{}, {}], citations_correct=2,
            verdict="correct", first_token_seconds=0.5, total_seconds=4.0),
    _result("q2", evidence_found=0, evidence_total=2, citations=[{}], citations_correct=0,
            verdict="wrong", first_token_seconds=2.5, total_seconds=9.0),
    _result("q3", evidence_found=1, evidence_total=1, verdict="partial",
            first_token_seconds=1.0, total_seconds=1.0),  # answerable but refused
    _result("q4", answerable=False, first_token_seconds=0.1, total_seconds=0.2),
    _result("q5", answerable=False, citations=[{}], first_token_seconds=4.0, total_seconds=8.0),
    _result("q6", error="RuntimeError: down"),
]  # fmt: skip


def test_metrics_follow_the_definitions_and_skip_errors() -> None:
    metrics = {metric.name: metric for metric in summarize(RESULTS)}

    assert metrics["Retrieval recall (sources given to the LLM)"].value == 2 / 3  # (1 + 0 + 1) / 3
    assert metrics["Citation precision"].value == 2 / 3
    assert metrics["Answer correct or partly correct (LLM judge)"].value == 2 / 3
    assert metrics['Correct "not found" on unanswerable questions'].value == 0.5
    assert metrics["Refused although answerable"].value == 1 / 3
    first_token = metrics["Time to first token, p95"]
    assert first_token.value == 4.0 and first_token.passed is False
    assert metrics["Refused although answerable"].passed is None  # reported, not gated


def test_metrics_without_measurements_are_empty_not_failed() -> None:
    metrics = summarize([_result("q1", error="boom")])
    assert all(metric.value is None and metric.passed is None for metric in metrics)


def test_percentile_is_nearest_rank() -> None:
    assert percentile([], 95) is None
    assert percentile([3.0, 1.0, 2.0], 50) == 2.0
    assert percentile([float(v) for v in range(1, 21)], 95) == 19.0


def test_render_lists_metrics_and_questions() -> None:
    text = render(RESULTS, summarize(RESULTS))
    assert "Questions: 6 (1 errors)" in text
    assert "| Time to first token, p95 | 4.00 s | ≤ 3.00 s | FAIL |" in text
    assert "| q1 | lookup | 100% | 2/2 | no | correct | 0.5 s |  |" in text
    assert "| q6 | lookup | - | - | yes | - | - | RuntimeError: down |" in text
