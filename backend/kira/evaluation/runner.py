"""Run golden questions through the real answer workflow and score each one deterministically."""

import logging
import time
from dataclasses import dataclass, field
from uuid import UUID

from kira.chat.answer import AnswerQuestion
from kira.evaluation.golden import Evidence, GoldenQuestion
from kira.evaluation.judge import AnswerJudge, Verdict
from kira.search.schemas import SearchHit

logger = logging.getLogger(__name__)


@dataclass
class QuestionResult:
    id: str
    kind: str
    answerable: bool
    answer: str = ""
    search_query: str = ""  # the standalone question after the follow-up rewrite
    sources: list[dict] = field(default_factory=list)  # what the LLM was given
    citations: list[dict] = field(default_factory=list)
    evidence_found: int = 0  # evidence items matched by at least one source
    evidence_total: int = 0
    citations_correct: int = 0  # citations that point to an evidence passage
    verdict: Verdict | None = None
    first_token_seconds: float | None = None
    total_seconds: float | None = None
    error: str | None = None

    @property
    def refused(self) -> bool:
        """No citation: the answer is "not found" or is not grounded in any source."""
        return not self.citations

    @property
    def recall(self) -> float | None:
        return self.evidence_found / self.evidence_total if self.evidence_total else None


def _matches(evidence: Evidence, item: dict) -> bool:
    return evidence.matches(item["filename"], item["page_start"], item["page_end"], item["text"])


def _source(hit: SearchHit) -> dict:
    return {
        "filename": hit.filename,
        "page_start": hit.page_start,
        "page_end": hit.page_end,
        "heading_path": hit.heading_path,
        "score": hit.score,
        "text": hit.text,
    }


def score(question: GoldenQuestion, result: QuestionResult) -> None:
    """Fill the deterministic fields of ``result`` from its sources and citations."""
    result.evidence_total = len(question.evidence)
    result.evidence_found = sum(
        any(_matches(e, source) for source in result.sources) for e in question.evidence
    )
    result.citations_correct = sum(
        any(_matches(e, citation) for e in question.evidence) for citation in result.citations
    )


class EvalRunner:
    def __init__(self, answer: AnswerQuestion, judge: AnswerJudge | None):
        self.answer = answer
        self.judge = judge

    async def run(self, question: GoldenQuestion, user_id: UUID) -> QuestionResult:
        result = QuestionResult(question.id, question.kind, question.answerable)
        started = time.perf_counter()
        try:
            async for event in self.answer.stream(question.question, user_id, question.history):
                if event.kind == "token" and result.first_token_seconds is None:
                    result.first_token_seconds = time.perf_counter() - started
                elif event.kind == "final":
                    result.answer = event.data["answer"]
                    result.citations = event.data["citations"]
                    result.search_query = event.data["metadata"]["search_query"]
                    result.sources = [_source(hit) for hit in event.data["sources"]]
            result.total_seconds = time.perf_counter() - started
            score(question, result)
            if self.judge and question.answer:
                result.verdict = await self.judge.grade(
                    question.question, question.answer, result.answer
                )
        except Exception as exc:
            logger.exception("Question %s failed", question.id)
            result.error = f"{type(exc).__name__}: {exc}"
        return result
