import json

import pytest

from kira.capabilities.knowledge.documents.vbpl import VbplError, parse_page, vbpl_id

BODY = "<p>Điều 1. Phạm vi điều chỉnh</p><p>Bộ luật này quy định…</p>"
DOC = {
    "docNum": "45/2019/QH14",
    "title": "Bộ Luật lao động số 45/2019/QH14",
    "docType": {"name": "Bộ luật", "code": "BL"},
    "agencyName": "Quốc hội",
    "documentIssues": [{"agencyName": "Quốc hội", "personName": "Nguyễn Thị Kim Ngân"}],
    "issueDate": "2019-11-20T00:00:00",
    "effFrom": "2021-01-01T00:00:00",
    "effTo": None,
    "effStatus": {"name": "Hết hiệu lực một phần", "code": "HHL1P"},
    "isConsolidatedDocument": False,
    "documentContent": {"content": "$2b"},
}


def _page(document: dict | None, body: str = BODY) -> str:
    """A Next.js page: the flight data split over pushes, the text row cut in the middle."""
    data = json.dumps(
        {"params": {"id": "139264"}, **({"initialDoc": document} if document else {})}
    )
    row = f"2b:T{len(body.encode()):x},{body}"
    flight = f'0:["$","$L1",null,{data}]\n{row}\n3:["$","div",null]\n'
    half = len(flight) - len(body) // 2 - 22
    pushes = [flight[:half], flight[half:]]
    scripts = "".join(
        f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>" for part in pushes
    )
    return f"<html><body><script>self.__next_f.push([2,null])</script>{scripts}</body></html>"


def test_urls_with_or_without_the_slug_name_the_same_document() -> None:
    assert vbpl_id("https://vbpl.vn/van-ban/chi-tiet/139264") == "139264"
    assert vbpl_id(" https://vbpl.vn/van-ban/chi-tiet/bo-luat-lao-dong--139264/ ") == "139264"
    for url in (
        "https://phapluat.gov.vn/legal-documents/111405",
        "https://vbpl.vn.evil.test/van-ban/chi-tiet/1",
        "ftp://vbpl.vn/van-ban/chi-tiet/1",
        "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=3851",
    ):
        with pytest.raises(VbplError):
            vbpl_id(url)


def test_metadata_and_full_text_come_from_the_flight_data() -> None:
    document = parse_page(_page(DOC), "139264")

    assert document.content_html == BODY
    legal = document.legal
    assert (legal["number"], legal["doc_type"], legal["agency"]) == (
        "45/2019/QH14",
        "Bộ luật",
        "Quốc hội",
    )
    assert (legal["issued"], legal["effective_from"], legal["effective_to"]) == (
        "2019-11-20",
        "2021-01-01",
        None,
    )
    assert (legal["status"], legal["status_name"]) == ("HHL1P", "Hết hiệu lực một phần")
    assert legal["signer"] == "Nguyễn Thị Kim Ngân" and legal["consolidated"] is False
    assert legal["source_url"] == "https://vbpl.vn/van-ban/chi-tiet/139264"
    assert legal["vbpl_id"] == "139264" and legal["fetched_at"]


def test_a_redesigned_page_or_a_document_without_text_is_reported() -> None:
    with pytest.raises(VbplError, match="initialDoc"):
        parse_page(_page(None), "1")
    with pytest.raises(VbplError, match="toàn văn"):
        parse_page(_page(DOC | {"documentContent": {"content": ""}}), "1")
