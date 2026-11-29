"""Validate each comparison finding against the page evidence returned to the model."""

import json
import sqlite3
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from kira.assistant.citations import MARKER
from kira.capabilities.knowledge.comparison.repository import read_evidence


class _Finding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["changed", "unchanged", "insufficient"]
    text: str = Field(min_length=1, max_length=4000)
    sources: list[int] = Field(max_length=32)


class _Response(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    findings: list[_Finding] = Field(min_length=1, max_length=16)


def _citation(row: sqlite3.Row) -> dict:
    page = row["page"]
    return {
        "number": row["number"],
        "document_id": row["doc"],
        "filename": row["filename"],
        "chunk_id": f"{row['doc']}:{page}:{row['block']}",
        "page_start": page,
        "page_end": page,
        "text": row["excerpt"],
        "heading_path": [],
        "boxes": [{"page": page, "bbox": json.loads(row["bbox"])}] if row["bbox"] else [],
    }


def validate_result(raw: str, ledger_path: Path) -> dict:
    response = _Response.model_validate_json(raw)
    evidence, candidate_reads = read_evidence(ledger_path)
    used: set[int] = set()
    lines, findings = [], []
    for finding in response.findings:
        refs = list(dict.fromkeys(finding.sources))
        if any(n not in evidence for n in refs):
            raise ValueError("Unknown evidence reference")
        sides = {evidence[n]["side"] for n in refs}
        if finding.kind == "insufficient":
            for side, readable in candidate_reads.items():
                if readable is None:
                    raise ValueError(f"Inspect a candidate page from {side} before reporting a gap")
            missing = " và ".join(sorted({"A", "B"} - sides))
            gap = (
                f"Thiếu bằng chứng ở bản {missing}."
                if missing
                else "Chưa đủ bằng chứng để kết luận."
            )
            for side, readable in candidate_reads.items():
                if side not in sides and not readable:
                    gap += f" Không đọc được văn bản ở trang ứng viên đã kiểm tra của bản {side}."
            excerpts = []
            for n in refs:
                # Keep printed PDF footnotes visible without making them KIRA source links.
                excerpt = MARKER.sub(r"\g<1>［\g<2>］", evidence[n]["excerpt"])
                excerpts.append(f"Bản {evidence[n]['side']}: {excerpt} [{n}]")
            line = "\n".join([*excerpts, gap])
        else:
            if sides != {"A", "B"} or not finding.text.strip() or MARKER.search(finding.text):
                raise ValueError("Each comparison needs its own evidence from both PDFs")
            line = finding.text.strip() + " " + "".join(f"[{n}]" for n in refs)
        used.update(refs)
        lines.append(line)
        findings.append({"kind": finding.kind, "text": line, "sources": refs})
    return {
        "answer": "\n\n".join(lines),
        "citations": [_citation(evidence[n]) for n in sorted(used)],
        "findings": findings,
    }
