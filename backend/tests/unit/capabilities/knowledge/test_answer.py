import uuid
from typing import Any

from kira.capabilities.knowledge.answer import NOT_FOUND, AnswerQuestion
from kira.capabilities.knowledge.search.schemas import SearchHit

USER = uuid.uuid4()


def _hit(index: int, score: float, reranked: bool = True) -> SearchHit:
    return SearchHit(
        id=f"p{index}",
        document_id="d1",
        filename="quy-che.pdf",
        chunk_index=index,
        section=index,
        text=f"Điều {index}. Nội dung số {index}.",
        score=score,
        reranked=reranked,
        page_start=index,
        page_end=index,
        heading_path=["QUY CHẾ", f"Điều {index}"],
    )


class FakeSearch:
    def __init__(self, hits: list[SearchHit]) -> None:
        self.hits, self.queries = hits, []

    async def execute(self, query: str, limit: int = 8) -> list[SearchHit]:
        self.queries.append((query, limit))
        return self.hits


class FakeLLM:
    def __init__(self, reply: list[str], rewrite: str = "", rewrite_error: bool = False) -> None:
        self.reply, self.rewrite, self.rewrite_error = reply, rewrite, rewrite_error
        self.prompts: list[list[dict[str, str]]] = []
        self.completions = 0

    async def complete(self, messages: Any, max_tokens: int, temperature: float = 0.0) -> str:
        self.completions += 1
        if self.rewrite_error:
            raise RuntimeError("LLM down")
        return self.rewrite

    async def stream(self, messages: Any, max_tokens: int, temperature: float = 0.2):
        self.prompts.append(messages)
        for part in self.reply:
            yield part


async def _run(answer: AnswerQuestion, history: list[dict[str, str]] | None = None) -> list:
    return [event async for event in answer.stream("Thời hạn là bao lâu?", USER, history or [])]


async def test_answer_streams_tokens_then_a_checked_final_result() -> None:
    search = FakeSearch([_hit(1, 0.9), _hit(2, 0.4), _hit(3, 0.05)])
    llm = FakeLLM(["Thời hạn là ", "3 ngày [1]", " theo quy chế [9]."])
    answer = AnswerQuestion(search, llm, min_score=0.15, max_sources=6, max_tokens=512)

    events = await _run(answer)

    kinds = [event.kind for event in events]
    assert kinds == ["status", "status", "token", "token", "token", "final"]
    assert events[0].data == {"stage": "searching"} and events[1].data == {"stage": "generating"}
    final = events[-1].data
    assert final["answer"] == "Thời hạn là 3 ngày [1] theo quy chế."
    assert [c["number"] for c in final["citations"]] == [1]
    assert final["metadata"] == {
        "search_query": "Thời hạn là bao lâu?",
        "sources": 2,
        "uncited": False,
    }
    assert [hit.id for hit in final["sources"]] == ["p1", "p2"]
    sources_prompt = llm.prompts[0][-1]["content"]
    assert "[1] quy-che.pdf — QUY CHẾ > Điều 1 (trang 1)" in sources_prompt
    assert "[2] quy-che.pdf" in sources_prompt and "Nội dung số 3" not in sources_prompt
    assert llm.completions == 0  # no history: no rewrite call


async def test_sources_far_below_the_best_reranker_score_are_left_out() -> None:
    search = FakeSearch([_hit(1, 0.95), _hit(2, 0.5), _hit(3, 0.3)])
    events = await _run(AnswerQuestion(search, FakeLLM(["Ba ngày [1]."]), min_score=0.15))

    assert [hit.id for hit in events[-1].data["sources"]] == ["p1", "p2"]


async def test_no_relevant_source_answers_not_found_without_calling_the_llm() -> None:
    llm = FakeLLM(["không được gọi"])
    answer = AnswerQuestion(FakeSearch([_hit(1, 0.02)]), llm, min_score=0.15)

    events = await _run(answer)

    assert [event.kind for event in events] == ["status", "token", "final"]
    assert events[1].data == {"text": NOT_FOUND}
    assert events[-1].data["citations"] == [] and events[-1].data["metadata"]["sources"] == 0
    assert llm.prompts == []


async def test_follow_up_questions_are_rewritten_with_history() -> None:
    search = FakeSearch([_hit(1, 0.9)])
    llm = FakeLLM(["Ba ngày [1]."], rewrite="Thời hạn cấp bản sao văn bằng là bao lâu?")
    history = [
        {"role": "user", "content": "Thủ tục cấp bản sao văn bằng?"},
        {"role": "assistant", "content": "Nộp đơn tại phòng Đào tạo [1]."},
    ]

    events = await _run(AnswerQuestion(search, llm, min_score=0.15), history)

    assert search.queries[0][0] == "Thời hạn cấp bản sao văn bằng là bao lâu?"
    assert events[-1].data["metadata"]["search_query"] == search.queries[0][0]
    prompt = llm.prompts[0]
    assert prompt[1] == {"role": "user", "content": "Thủ tục cấp bản sao văn bằng?"}
    assert prompt[2] == {"role": "assistant", "content": "Nộp đơn tại phòng Đào tạo."}


async def test_a_failed_rewrite_falls_back_to_the_original_question() -> None:
    search = FakeSearch([_hit(1, 0.9)])
    llm = FakeLLM(["Ba ngày [1]."], rewrite_error=True)
    history = [{"role": "user", "content": "Trước đó"}, {"role": "assistant", "content": "Đáp"}]

    await _run(AnswerQuestion(search, llm, min_score=0.15), history)

    assert search.queries[0][0] == "Thời hạn là bao lâu?"


async def test_without_reranking_the_top_fused_sources_are_used() -> None:
    llm = FakeLLM(["Đáp [1]."])
    answer = AnswerQuestion(FakeSearch([_hit(1, 0.016, reranked=False)]), llm, min_score=0.15)

    events = await _run(answer)

    assert events[-1].data["metadata"]["sources"] == 1


async def test_an_answer_without_citations_is_flagged() -> None:
    answer = AnswerQuestion(FakeSearch([_hit(1, 0.9)]), FakeLLM(["Không rõ."]), min_score=0.15)

    events = await _run(answer)

    assert events[-1].data["metadata"]["uncited"] is True
