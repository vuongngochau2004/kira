"""Exact evidence scoring for the fixed-pair comparison spike."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from kira.evaluation.knowledge.golden import GoldenQuestion, load_golden

EDITION_A = "quy-che-nghi-phep-2025.pdf"
EDITION_B = "quy-che-nghi-phep-2026.pdf"


def exact_evidence(
    question: GoldenQuestion, citations: list[dict], document_ids: dict[str, str]
) -> bool:
    """Require coverage of every reference and reject every unrelated or inexact citation."""
    covered = set()
    for citation in citations:
        matches = {
            item
            for item in question.evidence
            if item.file in document_ids
            and citation.get("document_id") == document_ids[item.file]
            and item.page is not None
            and citation.get("page_start") == citation.get("page_end") == item.page
            and item.matches(
                citation.get("filename", ""), item.page, item.page, citation.get("text", "")
            )
        }
        if not matches:
            return False
        covered.update(matches)
    return bool(covered) and covered == set(question.evidence)


def _metrics(run: dict, baseline: bool) -> dict:
    trace = run.get("trace", {})
    model_calls = trace.get("model_calls")
    input_tokens, output_tokens = trace.get("input_tokens"), trace.get("output_tokens")
    if model_calls == 0:
        input_tokens, output_tokens, source = 0, 0, "no_model_calls"
    else:
        source = "provider" if None not in (input_tokens, output_tokens) else "unavailable"
    elapsed, visible = trace.get("elapsed_ms"), trace.get("user_visible_ms")
    searches = trace.get("search_calls")
    if baseline:
        elapsed = _milliseconds(run.get("total_seconds"))
        visible = _milliseconds(run.get("first_token_seconds"))
    else:
        if run.get("error") or not run.get("answer"):
            visible = None
        if "tools" in trace:
            searches = sum(tool["tool"] == "mcp__kira__search_documents" for tool in trace["tools"])
    return {
        "elapsed_ms": elapsed,
        "first_user_visible_ms": visible,
        "first_model_token_ms": trace.get("first_token_ms"),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "usage_source": source,
        "model_calls": model_calls,
        "search_calls": searches,
    }


def _milliseconds(seconds: float | None) -> int | None:
    return round(seconds * 1000) if seconds is not None else None


def _outcome(
    question: GoldenQuestion,
    run: dict,
    ids: dict[str, str],
    reviewed: bool | None,
    *,
    baseline: bool,
) -> dict:
    if reviewed is not None and type(reviewed) is not bool:
        raise ValueError(f"{question.id}: use true, false or null for a conclusion review")
    error = run.get("error")
    if not (run.get("answer") or "").strip():
        error = error or "No completed answer"
    pages_ok = exact_evidence(question, run.get("citations", []), ids)
    return {
        "answer": run.get("answer"),
        "error": error,
        "failure_stage": run.get("failure_stage") or ("report" if error else None),
        "metrics": _metrics(run, baseline),
        "exact_evidence": pages_ok,
        "conclusion_correct": reviewed,
        "fully_correct": False if error or not pages_ok else reviewed,
    }


def _comparison_run(path: Path) -> dict:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(run, dict):
            raise ValueError("Expected a run object")
        return run
    except (OSError, ValueError) as exc:
        error = {"error": f"{path.name}: {exc}", "failure_stage": "report"}
    log = path.with_suffix(".log")
    if log.exists():
        for line in reversed(log.read_text(encoding="utf-8").splitlines()):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("error") and record.get("failure_stage"):
                return record
    return error


def compare_reports(
    questions: list[GoldenQuestion],
    baseline: dict,
    comparison_dir: Path,
    document_ids: dict[str, str],
    reviews: dict,
) -> dict:
    results = {result["id"]: result for result in baseline["questions"]}
    cases: list[dict] = []
    for question in questions:
        path = comparison_dir / f"{question.id}.json"
        comparison = _comparison_run(path)
        verdicts = reviews.get(question.id, {})
        cases.append(
            {
                "id": question.id,
                "question": question.question,
                "reference": question.answer,
                "baseline": _outcome(
                    question,
                    results.get(question.id, {}),
                    document_ids,
                    verdicts.get("baseline"),
                    baseline=True,
                ),
                "comparison": _outcome(
                    question, comparison, document_ids, verdicts.get("comparison"), baseline=False
                ),
            }
        )
    return {
        "scope": "fixed_pair",
        "total": len(cases),
        "fully_correct": {
            mode: sum(case[mode]["fully_correct"] is True for case in cases)
            for mode in ("baseline", "comparison")
        },
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--comparison-dir", required=True, type=Path)
    parser.add_argument("--a", required=True, type=UUID, help="uploaded 2025 document UUID")
    parser.add_argument("--b", required=True, type=UUID, help="uploaded 2026 document UUID")
    parser.add_argument("--reviews", type=Path, help="per-case human conclusion grades (JSON)")
    args = parser.parse_args()
    if args.a == args.b:
        parser.error("A and B must be distinct uploads")
    result = compare_reports(
        load_golden(args.golden),
        json.loads(args.baseline.read_text(encoding="utf-8")),
        args.comparison_dir,
        {EDITION_A: str(args.a), EDITION_B: str(args.b)},
        json.loads(args.reviews.read_text(encoding="utf-8")) if args.reviews else {},
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
