import uuid
from typing import Any

import pytest

from kira.assistant.events import AnswerEvent
from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.evaluation.knowledge.golden import Evidence, GoldenQuestion
from kira.evaluation.knowledge.runner import EvalRunner

USER = uuid.uuid4()


def _hit(index: int, filename: str, page: int, text: str) -> SearchHit:
    return SearchHit(
        id=f"p{index}", document_id="d1", filename=filename, chunk_index=index, section=index,
        text=text, score=0.9, reranked=True, page_start=page, page_end=page,
    )  # fmt: skip


def _citation(number: int, hit: SearchHit) -> dict:
    return {"number": number, "filename": hit.filename, "page_start": hit.page_start,
            "page_end": hit.page_end, "text": hit.text}  # fmt: skip


RIGHT = _hit(1, "doc13.pdf", 1, "Điều 2. Quyết định này có hiệu lực kể từ ngày ký.")
WRONG = _hit(2, "doc13.pdf", 1, "Điều 3. Các đơn vị chịu trách nhiệm thi hành.")


class FakeAnswer:
    def __init__(self, sources: list[SearchHit], cited: list[SearchHit], error: bool = False):
        self.sources, self.cited, self.error = sources, cited, error
        self.calls: list[tuple] = []

    async def stream(self, question: str, user_id: uuid.UUID, history: list[dict[str, str]]):
        self.calls.append((question, user_id, history))
        yield AnswerEvent("status", {"stage": "searching"})
        if self.error:
            raise RuntimeError("search down")
        yield AnswerEvent("token", {"text": "Kể từ ngày ký [1]."})
        citations = [_citation(n, hit) for n, hit in enumerate(self.cited, 1)]
        yield AnswerEvent("final", {"answer": "Kể từ ngày ký [1].", "citations": citations,
                                    "metadata": {"search_query": "q"}, "sources": self.sources})  # fmt: skip


class FakeJudge:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def grade(self, question: str, reference: str, answer: str) -> Any:
        self.calls.append((question, reference, answer))
        return "correct"


QUESTION = GoldenQuestion(
    id="q1", kind="followup", question="Có hiệu lực khi nào?",
    evidence=[Evidence("doc13.pdf", 1, "kể từ ngày ký"), Evidence("quy-trinh.docx")],
    history=[{"role": "user", "content": "Quyết định 1280"}], answer="Kể từ ngày ký",
)  # fmt: skip


async def test_scores_recall_and_citations_against_the_evidence() -> None:
    answer, judge = FakeAnswer([RIGHT, WRONG], [RIGHT, WRONG]), FakeJudge()

    result = await EvalRunner(answer, judge).run(QUESTION, USER)  # type: ignore[arg-type]

    assert answer.calls == [("Có hiệu lực khi nào?", USER, QUESTION.history)]
    assert (result.evidence_found, result.evidence_total, result.recall) == (1, 2, 0.5)
    assert (result.citations_correct, len(result.citations), result.refused) == (1, 2, False)
    assert result.verdict == "correct" and judge.calls == [
        ("Có hiệu lực khi nào?", "Kể từ ngày ký", "Kể từ ngày ký [1].")
    ]
    assert result.first_token_seconds is not None and result.total_seconds is not None
    assert result.sources[0]["text"] == RIGHT.text and result.search_query == "q"
    assert result.error is None


async def test_no_citation_is_a_refusal_and_needs_no_judge() -> None:
    question = GoldenQuestion(id="q2", kind="no_answer", question="Học phí?")

    result = await EvalRunner(FakeAnswer([], []), None).run(question, USER)  # type: ignore[arg-type]

    assert result.refused and result.recall is None and result.verdict is None


async def test_a_failing_question_is_recorded_not_raised() -> None:
    result = await EvalRunner(FakeAnswer([], [], error=True), None).run(QUESTION, USER)  # type: ignore[arg-type]

    assert result.error == "RuntimeError: search down"
    assert result.total_seconds is not None
    assert result.failure_stage == "searching"
    assert result.trace["model_calls"] == 0


@pytest.mark.parametrize(
    ("plugin", "status", "expected"),
    [
        ("agent", "success", False),
        ("documents", "unavailable", False),
        ("documents", "missing", True),
    ],
)
async def test_agent_not_found_requires_a_missing_document_result(plugin, status, expected):
    class MultipartAnswer(FakeAnswer):
        async def stream(self, question, user_id, history):
            async for event in super().stream(question, user_id, history):
                if event.kind == "final":
                    event.data["metadata"]["parts"] = [{"plugin": plugin, "status": status}]
                yield event

    question = GoldenQuestion(id="q2", kind="no_answer", question="Học phí?")
    result = await EvalRunner(MultipartAnswer([], []), None).run(question, USER)
    assert result.not_found is expected
