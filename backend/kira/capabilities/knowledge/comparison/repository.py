"""Read and write private per-turn comparison evidence and tool budgets."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal
from uuid import UUID

from kira.capabilities.knowledge.comparison.schemas import ComparisonInputError, Side
from kira.capabilities.knowledge.documents.ingestion.model import Block


class EvidenceLedger:
    """One private SQLite file per turn, including across MCP reconnects."""

    max_page_reads = 8  # Provisional spike limit. Measure alongside the turn deadline.

    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS calls (operation TEXT NOT NULL, side TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS searched (side TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS candidates (
                    side TEXT, first INTEGER, last INTEGER, PRIMARY KEY(side, first, last)
                );
                CREATE TABLE IF NOT EXISTS page_reads (
                    side TEXT, page INTEGER, readable INTEGER NOT NULL, PRIMARY KEY(side, page)
                );
                CREATE TABLE IF NOT EXISTS evidence (
                    number INTEGER PRIMARY KEY, side TEXT NOT NULL, doc TEXT NOT NULL,
                    filename TEXT NOT NULL, page INTEGER NOT NULL, block TEXT NOT NULL,
                    excerpt TEXT NOT NULL, bbox TEXT, UNIQUE(side, doc, page, block, excerpt)
                );
            """)

    def reserve(self, operation: Literal["search", "read"], side: Side) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = [
                row[0]
                for row in db.execute("SELECT side FROM calls WHERE operation=?", (operation,))
            ]
            if operation == "search" and len(previous) >= 2 + len({*previous, side}):
                raise ComparisonInputError("Supplementary search limit reached")
            if operation == "read" and len(previous) >= self.max_page_reads:
                raise ComparisonInputError("Page read limit reached")
            db.execute("INSERT INTO calls VALUES (?, ?)", (operation, side))

    def complete_search(self, side: Side, intervals: list[tuple[int, int]]) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO searched VALUES (?) ON CONFLICT DO NOTHING", (side,))
            db.executemany(
                "INSERT INTO candidates VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                [(side, start, end) for start, end in intervals],
            )

    def complete_read(self, side: Side, page: int, *, readable: bool) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """INSERT INTO page_reads VALUES (?, ?, ?) ON CONFLICT(side, page)
                   DO UPDATE SET readable=max(readable, excluded.readable)""",
                (side, page, readable),
            )

    def record(self, side: Side, document_id: UUID, filename: str, block: Block) -> int:
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute(
                """INSERT INTO evidence(side,doc,filename,page,block,excerpt,bbox)
                   VALUES(?,?,?,?,?,?,?) ON CONFLICT(side,doc,page,block,excerpt)
                   DO UPDATE SET bbox=excluded.bbox RETURNING number""",
                (
                    side,
                    str(document_id),
                    filename,
                    block.page,
                    block.id,
                    block.text,
                    json.dumps(block.bbox) if block.bbox else None,
                ),
            ).fetchone()
            return int(row[0])


def tool_attempts(ledger: Path) -> list[dict]:
    """Retain admitted calls for diagnosis when the SDK cannot finish producing its trace."""
    if not ledger.is_file():
        return []
    try:
        with closing(sqlite3.connect(f"{ledger.as_uri()}?mode=ro", uri=True)) as db:
            return [
                {"tool": name, "side": side, "page": None}
                for operation, side in db.execute(
                    "SELECT operation, side FROM calls ORDER BY rowid"
                )
                if (
                    name := {
                        "search": "mcp__kira__search_documents",
                        "read": "mcp__kira__read_document_page",
                    }.get(operation)
                )
            ]
    except sqlite3.Error:
        return []


def read_evidence(ledger_path: Path) -> tuple[dict[int, sqlite3.Row], dict[str, int | None]]:
    # Read-only also catches a missing tool session before any answer can be accepted.
    with closing(sqlite3.connect(f"{ledger_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if {row["side"] for row in db.execute("SELECT side FROM searched")} != {"A", "B"}:
            raise ValueError("A successful search of both selected PDFs is required")
        evidence = {row["number"]: row for row in db.execute("SELECT * FROM evidence")}
        # Each hit contributes one interval, even when a chunk spans many pages.
        candidate_reads = dict(
            db.execute("""SELECT c.side, max(r.readable)
                          FROM candidates c LEFT JOIN page_reads r
                            ON c.side=r.side AND r.page BETWEEN c.first AND c.last
                          GROUP BY c.side""")
        )
    return evidence, candidate_reads
