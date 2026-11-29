"""LLM-as-judge for answer correctness, run on the self-hosted LLM."""

import logging
import re
from typing import Literal

from kira.assistant.citations import strip_markers
from kira.providers.llm import LLMClient

logger = logging.getLogger(__name__)

Verdict = Literal["correct", "partial", "wrong"]

JUDGE_SYSTEM = (
    "You grade answers of a document assistant against a reference answer. "
    "Reply with exactly one word:\n"
    "correct - the answer states the facts of the reference answer and nothing contradicting them;\n"
    "partial - the answer states some of the facts, or adds an unsupported claim;\n"
    "wrong - the answer misses or contradicts the reference answer, or says it found nothing."
)
_VERDICT = re.compile(r"\b(correct|partial|wrong)\b", re.IGNORECASE)


def judge_user_message(question: str, reference: str, answer: str) -> str:
    return f"Question: {question}\n\nReference answer: {reference}\n\nAnswer to grade: {answer}"


class AnswerJudge:
    def __init__(self, llm: LLMClient):
        self.llm = llm

    async def grade(self, question: str, reference: str, answer: str) -> Verdict | None:
        """The verdict, or ``None`` when the judge reply has none."""
        messages = [
            {"role": "system", "content": JUDGE_SYSTEM},
            {
                "role": "user",
                "content": judge_user_message(question, reference, strip_markers(answer)),
            },
        ]
        reply = await self.llm.complete(messages, max_tokens=8)
        match = _VERDICT.search(reply)
        if match is None:
            logger.warning("Judge reply has no verdict: %r", reply)
            return None
        return match.group(1).lower()  # type: ignore[return-value]
