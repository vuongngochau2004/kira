from typing import Any

from kira.evaluation.knowledge.judge import AnswerJudge


class FakeLLM:
    def __init__(self, reply: str) -> None:
        self.reply, self.messages = reply, []

    async def complete(self, messages: Any, max_tokens: int, temperature: float = 0.0) -> str:
        self.messages = messages
        return self.reply


async def test_reads_the_verdict_and_hides_citation_markers_from_the_judge() -> None:
    llm = FakeLLM("Partial.")
    verdict = await AnswerJudge(llm).grade("Hiệu lực?", "Kể từ ngày ký", "Kể từ ngày ký [1].")

    assert verdict == "partial"
    prompt = llm.messages[-1]["content"]
    assert "Reference answer: Kể từ ngày ký" in prompt and "[1]" not in prompt


async def test_a_reply_without_verdict_is_none() -> None:
    assert await AnswerJudge(FakeLLM("I cannot tell")).grade("q", "r", "a") is None
