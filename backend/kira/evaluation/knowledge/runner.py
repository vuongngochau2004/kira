"""Run golden questions through the real answer workflow and score each one deterministically."""

import logging
import time
from dataclasses import asdict, dataclass, field
from uuid import UUID

from kira.assistant.service import AgentChat
from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.core.request_trace import request_trace
from kira.evaluation.knowledge.golden import Evidence, GoldenQuestion
from kira.evaluation.knowledge.judge import AnswerJudge, Verdict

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
    document_workflow_missing: bool | None = None
    error: str | None = None
    failure_stage: str | None = None
    trace: dict = field(default_factory=dict)

    @property
    def refused(self) -> bool:
        """No citation: the answer is "not found" or is not grounded in any source."""
        return not self.citations

    @property
    def not_found(self) -> bool:
        """An agent must actually consult the library to report missing document evidence."""
        return self.refused and self.document_workflow_missing is not False

    @property
    def recall(self) -> float | None:
        return self.evidence_found / self.evidence_total if self.evidence_total else None


def _matches(evidence: Evidence, item: dict) -> bool:
    return evidence.matches(item["filename"], item["page_start"], item["page_end"], item["text"])


def _source(hit: SearchHit | dict) -> dict:
    """Project a source; agent turns hand back evidence that crossed MCP as plain dicts."""
    data = hit if isinstance(hit, dict) else asdict(hit)
    keys = ("filename", "page_start", "page_end", "heading_path", "score", "text")
    return {key: data[key] for key in keys}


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
    def __init__(self, answer: AnswerQuestion | AgentChat, judge: AnswerJudge | None):
        self.answer = answer
        self.judge = judge

    async def run(self, question: GoldenQuestion, user_id: UUID) -> QuestionResult:
        result = QuestionResult(question.id, question.kind, question.answerable)
        stage = "starting"
        try:
            with request_trace(capture_usage=True) as trace:
                try:
                    stream = self.answer.stream(question.question, user_id, question.history)
                    async for event in stream:
                        if event.kind == "status":
                            stage = event.data["stage"]
                        elif event.kind == "token" and result.first_token_seconds is None:
                            result.first_token_seconds = time.perf_counter() - trace.started
                        elif event.kind == "final":
                            result.answer = event.data["answer"]
                            result.citations = event.data["citations"]
                            metadata = event.data["metadata"]
                            result.search_query = metadata.get("search_query", "")
                            if "parts" in metadata:
                                result.document_workflow_missing = any(
                                    p["plugin"] == "documents" and p["status"] == "missing"
                                    for p in metadata["parts"]
                                )
                            result.sources = [_source(hit) for hit in event.data["sources"]]
                finally:
                    result.total_seconds = time.perf_counter() - trace.started
                    result.trace = {
                        "model_calls": trace.model_calls,
                        "search_calls": trace.search_calls,
                        "input_tokens": trace.input_tokens,
                        "output_tokens": trace.output_tokens,
                        "first_token_ms": trace.first_model_token_ms,
                    }
            if isinstance(self.answer, AgentChat):
                result.trace["routing"] = self.answer.runtime.last_trace.copy()
            stage = "scoring"
            score(question, result)
            if self.judge and question.answer:
                stage = "judge"
                result.verdict = await self.judge.grade(
                    question.question, question.answer, result.answer
                )
        except Exception as exc:
            logger.exception("Question %s failed", question.id)
            result.error = f"{type(exc).__name__}: {exc}"
            result.failure_stage = stage
        return result
