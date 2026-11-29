"""The golden set: questions over real documents and the passages that answer them.

File format (JSON)::

    {"questions": [{
        "id": "q01",
        "kind": "lookup",            # lookup | table | multi | followup | no_answer
        "question": "...",
        "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}],
        "evidence": [{"file": "doc13.pdf", "page": 1, "contains": "có hiệu lực kể từ ngày ký"}],
        "answer": "reference answer for the LLM judge"
    }]}

``no_answer`` questions have no evidence. ``page`` and ``contains`` are optional; a chunk matches an
evidence item when its file is the same, its page range covers ``page`` and its text contains ``contains``
(case and whitespace ignored).
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from kira.capabilities.knowledge.text import normalize_text

KINDS = {"lookup", "table", "multi", "followup", "no_answer"}


class GoldenSetError(ValueError):
    """The golden set file is malformed."""


@dataclass(frozen=True)
class Evidence:
    file: str
    page: int | None = None
    contains: str | None = None

    def matches(
        self, filename: str, page_start: int | None, page_end: int | None, text: str
    ) -> bool:
        if filename != self.file:
            return False
        if not self._covers(page_start, page_end):
            return False
        return self.contains is None or _folded(self.contains) in _folded(text)

    def _covers(self, page_start: int | None, page_end: int | None) -> bool:
        if self.page is None or page_start is None:  # no page to check (DOCX chunks have none)
            return True
        return page_start <= self.page <= (page_end or page_start)


@dataclass(frozen=True)
class GoldenQuestion:
    id: str
    kind: str
    question: str
    evidence: list[Evidence] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    answer: str | None = None

    @property
    def answerable(self) -> bool:
        return self.kind != "no_answer"

    @property
    def files(self) -> set[str]:
        return {item.file for item in self.evidence}


def _folded(text: str) -> str:
    # Whitespace is dropped, not collapsed: OCR and PDF text layers split numbers ("3862 1002").
    return "".join(normalize_text(text).casefold().split())


def _question(raw: dict) -> GoldenQuestion:
    qid = str(raw.get("id") or "")
    kind = raw.get("kind")
    if not qid or not str(raw.get("question") or "").strip():
        raise GoldenSetError(f"question {qid or '?'}: 'id' and 'question' are required")
    if kind not in KINDS:
        raise GoldenSetError(f"question {qid}: kind must be one of {sorted(KINDS)}")
    evidence = [
        Evidence(file=item["file"], page=item.get("page"), contains=item.get("contains"))
        for item in raw.get("evidence") or []
    ]
    if (kind == "no_answer") != (not evidence):
        raise GoldenSetError(f"question {qid}: only no_answer questions have no evidence")
    history = raw.get("history") or []
    if any(turn.get("role") not in {"user", "assistant"} for turn in history):
        raise GoldenSetError(f"question {qid}: history roles are 'user' or 'assistant'")
    return GoldenQuestion(
        id=qid,
        kind=kind,
        question=raw["question"].strip(),
        evidence=evidence,
        history=[{"role": turn["role"], "content": turn["content"]} for turn in history],
        answer=raw.get("answer"),
    )


def load_golden(path: Path) -> list[GoldenQuestion]:
    """Read and validate a golden set file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        questions = [_question(raw) for raw in data["questions"]]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise GoldenSetError(f"{path}: {exc}") from exc
    ids = [question.id for question in questions]
    if len(ids) != len(set(ids)):
        raise GoldenSetError(f"{path}: question ids must be unique")
    return questions
