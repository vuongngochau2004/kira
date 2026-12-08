"""The answer workflow: one fixed path, at most two LLM calls.

1. rewrite a follow-up into a standalone question (only when there is history)
2. hybrid search with reranking
3. no source above ``min_score``: answer "not found" without calling the LLM
4. stream the answer, asked to cite sources as ``[n]``
5. keep only markers that point to a given source
"""

import logging
from collections.abc import AsyncGenerator
from uuid import UUID

from kira.assistant.citations import strip_markers
from kira.assistant.events import AnswerEvent
from kira.capabilities.knowledge.citations import check_citations
from kira.capabilities.knowledge.prompts import (
    ANSWER_SYSTEM,
    REWRITE_SYSTEM,
    answer_user_message,
    rewrite_user_message,
)
from kira.capabilities.knowledge.search.schemas import SearchHit
from kira.capabilities.knowledge.search.service import SearchDocuments
from kira.providers.llm import LLMClient

logger = logging.getLogger(__name__)

NOT_FOUND = (
    "Mình không tìm thấy quy định liên quan trong kho văn bản pháp luật hiện có. "
    "Bạn thử hỏi cụ thể hơn, ví dụ nêu tên luật hoặc lĩnh vực."
)
_REWRITE_MAX_TOKENS = 128
# A source also needs this share of the best reranker score: far weaker sources are only loosely
# related, and the model tends to cite them anyway.
_RELATIVE_MIN_SCORE = 0.4


class AnswerQuestion:
    def __init__(
        self,
        search: SearchDocuments,
        llm: LLMClient,
        min_score: float,
        max_sources: int = 6,
        max_tokens: int = 1024,
    ):
        self.search = search
        self.llm = llm
        self.min_score = min_score
        self.max_sources = max_sources
        self.max_tokens = max_tokens

    async def stream(
        self,
        question: str,
        user_id: UUID,
        history: list[dict[str, str]],
    ) -> AsyncGenerator[AnswerEvent, None]:
        """Answer from the shared legal corpus; ``user_id`` is who asks (the corpus has no owner)."""
        history = [{"role": t["role"], "content": strip_markers(t["content"])} for t in history]
        yield AnswerEvent("status", {"stage": "searching"})
        query = await self._standalone(question, history)
        hits = await self.search.execute(query, limit=self.max_sources)
        sources = self._relevant(hits)
        if not sources:
            yield AnswerEvent("token", {"text": NOT_FOUND})
            yield self._final(NOT_FOUND, [], query, sources)
            return

        yield AnswerEvent("status", {"stage": "generating"})
        messages = [
            {"role": "system", "content": ANSWER_SYSTEM},
            *history,
            {"role": "user", "content": answer_user_message(question, sources)},
        ]
        parts: list[str] = []
        async for text in self.llm.stream(messages, max_tokens=self.max_tokens):
            parts.append(text)
            yield AnswerEvent("token", {"text": text})
        answer, citations = check_citations("".join(parts).strip(), sources)
        yield self._final(answer, citations, query, sources)

    def _relevant(self, hits: list[SearchHit]) -> list[SearchHit]:
        # Without reranker scores there is no calibrated threshold: trust the fused top results.
        best = max((hit.score for hit in hits if hit.reranked), default=0.0)
        floor = max(self.min_score, _RELATIVE_MIN_SCORE * best)
        return [hit for hit in hits if not hit.reranked or hit.score >= floor]

    async def _standalone(self, question: str, history: list[dict[str, str]]) -> str:
        if not history:
            return question
        messages = [
            {"role": "system", "content": REWRITE_SYSTEM},
            {"role": "user", "content": rewrite_user_message(history, question)},
        ]
        try:
            rewritten = await self.llm.complete(messages, max_tokens=_REWRITE_MAX_TOKENS)
        except Exception:
            logger.warning("Question rewrite failed; searching with the original", exc_info=True)
            return question
        return rewritten.splitlines()[0].strip() if rewritten.strip() else question

    def _final(
        self, answer: str, citations: list[dict], query: str, sources: list[SearchHit]
    ) -> AnswerEvent:
        metadata = {
            "search_query": query,
            "sources": len(sources),
            "uncited": bool(sources) and not citations,
        }
        if metadata["uncited"]:
            logger.warning("Answer cites none of its %d sources", len(sources))
        return AnswerEvent(
            "final",
            {"answer": answer, "citations": citations, "metadata": metadata, "sources": sources},
        )
