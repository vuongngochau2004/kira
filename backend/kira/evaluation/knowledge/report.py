"""Aggregate question results into the metrics of docs/kira-repositioning.md §6."""

import math
from collections.abc import Callable
from dataclasses import dataclass

from kira.evaluation.knowledge.runner import QuestionResult


@dataclass(frozen=True)
class Metric:
    name: str
    value: float | None  # None: no question measured it
    target: float | None  # None: reported, not gated
    higher_is_better: bool = True
    unit: str = "%"

    @property
    def passed(self) -> bool | None:
        if self.target is None or self.value is None:
            return None
        return self.value >= self.target if self.higher_is_better else self.value <= self.target

    def format(self, value: float | None) -> str:
        if value is None:
            return "-"
        return f"{value * 100:.0f}%" if self.unit == "%" else f"{value:.2f} {self.unit}"


def _ratio(hits: int, total: int) -> float | None:
    return hits / total if total else None


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (``q`` in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def summarize(results: list[QuestionResult]) -> list[Metric]:
    done = [r for r in results if r.error is None]
    answerable = [r for r in done if r.answerable]
    unanswerable = [r for r in done if not r.answerable]
    judged = [r for r in done if r.verdict is not None]
    first_tokens = [r.first_token_seconds for r in done if r.first_token_seconds is not None]
    totals = [r.total_seconds for r in done if r.total_seconds is not None]
    return [
        Metric("Retrieval recall (sources given to the LLM)",
               _mean([r.recall for r in answerable if r.recall is not None]), 0.90),
        Metric("Citation precision",
               _ratio(sum(r.citations_correct for r in answerable),
                      sum(len(r.citations) for r in answerable)), 0.90),
        Metric("Answer correct or partly correct (LLM judge)",
               _ratio(sum(r.verdict != "wrong" for r in judged), len(judged)), 0.85),
        Metric("Correct \"not found\" on unanswerable questions",
               _ratio(sum(r.not_found for r in unanswerable), len(unanswerable)), 0.90),
        Metric("Refused although answerable",
               _ratio(sum(r.refused for r in answerable), len(answerable)), None, False),
        Metric("Time to first token, p95", percentile(first_tokens, 95), 3.0, False, "s"),
        Metric("Time to full answer, p95", percentile(totals, 95), None, False, "s"),
    ]  # fmt: skip


def _cell(value: float | None, fmt: Callable[[float], str]) -> str:
    return "-" if value is None else fmt(value)


def render(results: list[QuestionResult], metrics: list[Metric]) -> str:
    """Markdown: the metric table, then one row per question."""
    status = {True: "pass", False: "FAIL", None: ""}
    lines = [
        f"Questions: {len(results)} ({sum(r.error is not None for r in results)} errors)",
        "",
        "| Metric | Value | Target | |",
        "|---|---|---|---|",
    ]
    for metric in metrics:
        target = "" if metric.target is None else metric.format(metric.target)
        sign = "" if metric.target is None else ("≥ " if metric.higher_is_better else "≤ ")
        lines.append(
            f"| {metric.name} | {metric.format(metric.value)} | {sign}{target} "
            f"| {status[metric.passed]} |"
        )
    lines += [
        "",
        "| Question | Kind | Recall | Citations ok | Refused | Judge | First token | Error |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        cited = f"{r.citations_correct}/{len(r.citations)}" if r.citations else "-"
        lines.append(
            f"| {r.id} | {r.kind} | {_cell(r.recall, lambda v: f'{v * 100:.0f}%')} | {cited} "
            f"| {'yes' if r.refused else 'no'} | {r.verdict or '-'} "
            f"| {_cell(r.first_token_seconds, lambda v: f'{v:.1f} s')} | {r.error or ''} |"
        )
    return "\n".join(lines)
