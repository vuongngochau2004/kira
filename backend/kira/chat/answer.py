"""The answer workflow: one fixed path, at most two LLM calls.

1. rewrite a follow-up into a standalone question (only when there is history)
2. hybrid search with reranking
3. no source above ``min_score``: answer "not found" without calling the LLM
4. stream the answer, asked to cite sources as ``[n]``
5. keep only markers that point to a given source
"""

import logging
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from kira.chat.citations import check_citations, strip_markers
from kira.chat.prompts import (
    ANSWER_SYSTEM,
    REWRITE_SYSTEM,
    answer_user_message,
    rewrite_user_message,
)
from kira.providers.llm import LLMClient
from kira.search.schemas import SearchHit
from kira.search.service import SearchDocuments

logger = logging.getLogger(__name__)

NOT_FOUND = (
    "Mình không tìm thấy nội dung liên quan trong các tài liệu bạn đã tải lên. "
    "Bạn thử hỏi cụ thể hơn hoặc tải thêm tài liệu nhé."
)
_REWRITE_MAX_TOKENS = 128


@dataclass(frozen=True)
class AnswerEvent:
    """``status`` and ``token`` go to the client as they are; ``final`` carries the checked result.

    ``final.data``: ``answer``, ``citations``, ``metadata`` (saved with the message) and ``sources``
    (the ``SearchHit`` list the LLM was given; used by the evaluation, never sent to the client).
    """

    kind: Literal["status", "token", "parts", "final"]
    data: dict[str, Any]
    after_save: bool = False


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
        *,
        document_ids: list[UUID] | None = None,
    ) -> AsyncGenerator[AnswerEvent, None]:
        history = [{"role": t["role"], "content": strip_markers(t["content"])} for t in history]
        yield AnswerEvent("status", {"stage": "searching"})
        query = await self._standalone(question, history)
        scope = {"document_ids": document_ids} if document_ids else {}
        hits = await self.search.execute(query, user_id, limit=self.max_sources, **scope)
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
        return [hit for hit in hits if not hit.reranked or hit.score >= self.min_score]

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
