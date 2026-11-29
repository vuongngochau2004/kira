"""Read one legal document from its vbpl.vn page: metadata and full text, in one GET.

The page is a Next.js App Router page. Its ``self.__next_f.push([1, "..."])`` scripts, joined, are the
"flight" data. It holds ``"initialDoc":{...}`` with the metadata, and ``documentContent.content`` points
(``"$2b"``) to a text row ``2b:T<hex byte length>,<html>`` with the full text. Relations (amends,
replaces) are loaded by server actions whose ids change with every site build, so they are not read.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx

HOST = "vbpl.vn"
_PATH = re.compile(r"^/van-ban/chi-tiet/(?:[^/]*--)?(\d+)/?$")
_PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_INITIAL_DOC = re.compile(r'"initialDoc"\s*:\s*')
_USER_AGENT = "Mozilla/5.0 (compatible; KIRA legal import)"


class VbplError(ValueError):
    """The URL is not a vbpl.vn document page, or the page no longer has the expected data."""


@dataclass(frozen=True)
class VbplDocument:
    legal: dict
    content_html: str


def vbpl_id(url: str) -> str:
    """The document id of ``https://vbpl.vn/van-ban/chi-tiet/[<slug>--]<id>``."""
    parsed = urlparse(url.strip())
    match = _PATH.match(parsed.path)
    if parsed.scheme not in ("http", "https") or parsed.hostname != HOST or not match:
        raise VbplError(f"Không phải trang văn bản vbpl.vn: {url}")
    return match.group(1)


def source_url(document_id: str) -> str:
    return f"https://{HOST}/van-ban/chi-tiet/{document_id}"


def _flight(page: str) -> str:
    return "".join(json.loads(literal) for literal in _PUSH.findall(page))


def _initial_doc(flight: str) -> dict:
    match = _INITIAL_DOC.search(flight)
    if match is None:
        raise VbplError("Trang vbpl.vn không còn dữ liệu văn bản (initialDoc); hãy tải tệp lên.")
    document, _ = json.JSONDecoder().raw_decode(flight, match.end())
    if not isinstance(document, dict):
        raise VbplError("Dữ liệu văn bản vbpl.vn không hợp lệ.")
    return document


def _text_row(flight: str, reference: str) -> str:
    """The text of a ``$<row>`` reference; its length prefix counts UTF-8 bytes."""
    row = reference.removeprefix("$")
    match = re.search(rf"(?:^|\n){re.escape(row)}:T([0-9a-f]+),", flight)
    if not match:
        return ""
    data = flight[match.end() :].encode("utf-8")[: int(match.group(1), 16)]
    return data.decode("utf-8", errors="ignore")


def _date(value: object) -> str | None:
    return str(value)[:10] if value else None


def _metadata(document: dict, document_id: str) -> dict:
    issues = document.get("documentIssues") or [{}]
    status = document.get("effStatus") or {}
    return {
        "source_url": source_url(document_id),
        "vbpl_id": document_id,
        "number": document.get("docNum") or "",
        "title": document.get("title") or "",
        "doc_type": (document.get("docType") or {}).get("name"),
        "agency": document.get("agencyName") or issues[0].get("agencyName"),
        "signer": issues[0].get("personName"),
        "issued": _date(document.get("issueDate")),
        "effective_from": _date(document.get("effFrom")),
        "effective_to": _date(document.get("effTo")),
        "status": status.get("code"),
        "status_name": status.get("name"),
        "consolidated": bool(document.get("isConsolidatedDocument")),
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def parse_page(page: str, document_id: str) -> VbplDocument:
    flight = _flight(page)
    document = _initial_doc(flight)
    reference = (document.get("documentContent") or {}).get("content") or ""
    content = _text_row(flight, reference) if reference.startswith("$") else reference
    if not content.strip():
        raise VbplError("Văn bản trên vbpl.vn chưa có toàn văn; hãy tải tệp lên.")
    return VbplDocument(_metadata(document, document_id), content)


async def fetch_document(url: str, timeout: float = 30.0) -> VbplDocument:
    """GET the page of ``url`` and read it; raises ``VbplError`` or ``httpx.HTTPError``."""
    document_id = vbpl_id(url)
    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, headers={"User-Agent": _USER_AGENT}
    ) as client:
        response = await client.get(source_url(document_id))
        response.raise_for_status()
    return parse_page(response.text, document_id)
