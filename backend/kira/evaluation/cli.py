"""Run the golden set against the real stack (Qdrant, TEI, LLM) as one user.

    python -m kira.evaluation.cli --golden ../eval/golden.json --user eval@example.org \\
        [--only q01,q02] [--no-judge] [--out results.json]

The golden set's documents must already be in the legal corpus (imported by an admin, see eval/README.md);
the questions are asked as that user.
Questions run one after another. Exit code: 0 when every gated metric meets its target, 1 when one misses
it, 2 when the run could not start.
"""

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from kira.auth.repository import SqlAlchemyUserAccountRepository
from kira.constants import DocumentStatus
from kira.db.session import async_session_factory
from kira.deps import answer_service, chat_service, document_repository, get_llm
from kira.evaluation.knowledge.golden import GoldenQuestion, GoldenSetError, load_golden
from kira.evaluation.knowledge.judge import AnswerJudge
from kira.evaluation.knowledge.report import render, summarize
from kira.evaluation.knowledge.runner import EvalRunner


async def _corpus_files(email: str) -> tuple[UUID, set[str]] | None:
    """The asking user's id and the file names of the processed legal-corpus documents."""
    async with async_session_factory() as session:
        user = await SqlAlchemyUserAccountRepository(session).get_by_email(email)
        if user is None:
            return None
        documents = await document_repository(session).list_legal()
    completed = DocumentStatus.COMPLETED.value
    return user.id, {document.filename for document in documents if document.status == completed}


async def evaluate(
    questions: list[GoldenQuestion], email: str, judge: bool, out: Path | None, chat: bool = False
) -> int:
    found = await _corpus_files(email)
    if found is None:
        print(f"No user {email}; register it first")
        return 2
    user_id, files = found
    missing = sorted(set().union(*(q.files for q in questions)) - files)
    if missing:
        print(f"Not in the legal corpus (their questions will score 0): {', '.join(missing)}")

    service = chat_service("user", None) if chat else answer_service()
    runner = EvalRunner(service, AnswerJudge(get_llm()) if judge else None)
    results = []
    for question in questions:
        result = await runner.run(question, user_id)
        print(f"{question.id}: {'error' if result.error else f'{result.total_seconds:.1f} s'}")
        results.append(result)

    metrics = summarize(results)
    print()
    print(render(results, metrics))
    if out:
        report = {
            "metrics": [asdict(m) for m in metrics],
            "questions": [asdict(r) for r in results],
        }
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nWrote {out}")
    return 1 if any(metric.passed is False for metric in metrics) else 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m kira.evaluation.cli")
    parser.add_argument("--golden", type=Path, required=True, help="golden set JSON file")
    parser.add_argument("--user", required=True, help="email of the user who asks the questions")
    parser.add_argument("--only", help="comma-separated question ids")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM correctness judge")
    parser.add_argument("--out", type=Path, help="write metrics and per-question results as JSON")
    parser.add_argument("--chat", action="store_true", help="evaluate the full agent chat workflow")
    args = parser.parse_args()
    try:
        questions = load_golden(args.golden)
    except GoldenSetError as exc:
        print(exc)
        raise SystemExit(2) from exc
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q.id in wanted]
    raise SystemExit(
        asyncio.run(evaluate(questions, args.user, not args.no_judge, args.out, args.chat))
    )


if __name__ == "__main__":
    main()
