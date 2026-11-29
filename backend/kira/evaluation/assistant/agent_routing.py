"""Evaluate the real Harness/model with synthetic tools. No weather, document or DB access."""

import argparse
import asyncio
import json
import time
import unicodedata
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import UUID

import httpx

from kira.assistant.harness.runtime import Runtime
from kira.assistant.mcp.builtin import bind_builtin
from kira.assistant.registry import Registry
from kira.assistant.schemas import Part
from kira.assistant.service import AgentChat
from kira.capabilities.diagrams import plugin as diagrams
from kira.capabilities.knowledge import plugin as documents
from kira.capabilities.knowledge.answer import NOT_FOUND
from kira.capabilities.services import Services
from kira.capabilities.weather import plugin as weather
from kira.config import REPO_ROOT, settings
from kira.evaluation.assistant.diagram_fixtures import PARENT_ID, SOURCE_ID, fixture_scope
from kira.evaluation.knowledge.report import percentile

CORPUS = REPO_ROOT / "eval/agent/routing.json"
FIXTURE_USER = UUID("00000000-0000-4000-8000-000000000001")
FIXTURE_DOC = "Theo quy chế giả lập, giữ vé tàu để Phòng Hành chính duyệt hoàn tiền [1]."


def normalized(text: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
        if not unicodedata.combining(char)
    )


def requests_location(answer: str) -> bool:
    text = normalized(answer)
    asks = "?" in text or any(
        request in text for request in ("cho toi biet", "vui long cung cap", "can biet")
    )
    places = (
        "o dau",
        "dia diem",
        "thanh pho",
        "khu vuc",
        "noi nao",
        "diem den",
        "dia danh",
        "vi tri",
        "den dau",
    )
    return asks and any(place in text for place in places)


def fixture_registry(case: dict, calls: list[dict]) -> Registry:

    async def document(args: documents.DocumentQuestion, _context) -> Part:
        calls.append({"name": "documents", "args": args.model_dump()})
        if case.get("no_evidence"):
            return Part(plugin="documents", text=NOT_FOUND, status="missing")
        return Part(
            plugin="documents",
            text=FIXTURE_DOC,
            summary=FIXTURE_DOC,
            citations=[{"number": 1, "page_start": 2}],
        )

    observed_at = datetime(2026, 11, 27, 8, tzinfo=UTC)

    def weather_response(request: httpx.Request) -> httpx.Response:
        if case.get("fail") == "weather":
            return httpx.Response(503)
        if "daily" in request.url.params:
            day = request.url.params["start_date"]
            payload = {
                "daily_units": {"temperature_2m_min": "°C", "temperature_2m_max": "°C"},
                "daily": {
                    "time": [day],
                    "temperature_2m_min": [1],
                    "temperature_2m_max": [3],
                    "weather_code": [3],
                },
            }
        else:
            payload = {
                "current_units": {"temperature_2m": "°C", "time": "unixtime"},
                "current": {
                    "time": int(observed_at.timestamp()),
                    "temperature_2m": 3,
                    "weather_code": 3,
                },
            }
        return httpx.Response(200, json=payload)

    services = Services(settings, None)  # type: ignore[arg-type]
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(weather_response))
    weather_plugin = weather.create(services, client_factory=client)

    async def forecast(args: weather.WeatherArgs, context) -> Part:
        calls.append({"name": "weather", "args": args.model_dump()})
        return await weather_plugin.handler(args, replace(context, now=observed_at))

    plugins = [
        bind_builtin(
            documents.SERVER,
            replace(documents.create_workflow(services.answer), handler=document),
        ),
        replace(weather_plugin, handler=forecast),
    ]
    for plugin in (*documents.create_all(services)[1:], *diagrams.create(services)):

        async def trace(arguments, context, target=plugin):
            calls.append({"name": target.name})
            return await target.handler(arguments, context)

        plugins.append(replace(plugin, handler=trace))
    return Registry([p for p in plugins if p.name not in case.get("disabled", [])])


def score_content(case: dict, calls: list[dict], final: dict, trace: dict) -> bool:
    parts = final.get("metadata", {}).get("parts", [])
    answer = final.get("answer", "")
    content = bool(answer.strip()) and not trace.get("failure_stage")
    if case.get("clarify"):
        content &= requests_location(answer)
    for group in case.get("answer_groups", []):
        content &= any(normalized(anchor) in normalized(answer) for anchor in group)
    if required_status := case.get("required_status"):
        focused_question = (
            case.get("diagram") is False
            and required_status == "clarification"
            and "?" in answer
            and bool(case.get("answer_groups"))
        )
        content &= focused_question or any(p["status"] == required_status for p in parts)
    if case.get("no_evidence"):
        content &= NOT_FOUND in answer and not final.get("citations")
    elif "documents" in case["tools"]:
        content &= FIXTURE_DOC in answer and any(
            c.get("page_start") == 2 for c in final.get("citations", [])
        )
    if "weather" in case["tools"]:
        weather_calls = [c["args"] for c in calls if c["name"] == "weather"]
        content &= any(
            normalized(c["location"]) in case["locations"] and c["when"] in case["when"]
            for c in weather_calls
        )
        status = "unavailable" if case.get("fail") else "success"
        content &= any(p["plugin"] == "weather" and p["status"] == status for p in parts)
        content &= ("3 °C" in answer) == (status == "success")
    if case["id"] == "W1":
        content &= all(
            x in answer for x in ("đại diện", "Oslo", "Stockholm", "Helsinki", "Open-Meteo")
        )
    return content


def score_graph(case: dict, final: dict) -> bool | None:
    if "diagram" not in case:
        return None
    parts = final.get("metadata", {}).get("parts", [])
    graphs = [part["diagram"] for part in parts if part.get("diagram")]
    if not case["diagram"]:
        return not graphs
    if len(graphs) != 1:
        return False
    [diagram] = graphs
    graph = diagram["graph"]
    nodes = {node["id"]: normalized(node["label"]) for node in graph["nodes"]}
    edges = [
        (nodes[edge["from"]], nodes[edge["to"]], normalized(edge.get("label") or ""))
        for edge in graph["edges"]
    ]
    expected = case["diagram"]
    step_matches = sorted(
        (
            {node_id for node_id, text in nodes.items() if normalized(label) in text}
            for label in expected["steps"]
        ),
        key=len,
    )
    allocated: set[str] = set()
    for matches in step_matches:
        available_nodes = matches - allocated
        if not available_nodes:
            return False
        allocated.add(min(available_nodes))
    for edge in expected.get("edges", []):
        requirement = [normalized(part) for part in edge]
        if not any(
            all(anchor in field for anchor, field in zip(requirement, actual, strict=True))
            for actual in edges
        ):
            return False
    description = " ".join(nodes.values()) + " " + " ".join(edge[2] for edge in edges)
    if any(normalized(phrase) in description for phrase in expected.get("forbidden", [])):
        return False
    if expected.get("parent") and diagram["parent_version_id"] != str(PARENT_ID):
        return False
    return not expected.get("source") or {
        source["document_id"] for source in diagram["source_refs"]
    } == {str(SOURCE_ID)}


async def evaluate(case: dict) -> dict:
    calls: list[dict] = []
    registry = fixture_registry(case, calls)
    runtime = Runtime(settings)
    begin = time.monotonic()
    first = None
    final: dict = {}
    error = None
    try:
        stream = AgentChat(registry, runtime).stream(
            case["question"],
            FIXTURE_USER,
            case.get("history", []),
            scope=fixture_scope(case, FIXTURE_USER),
        )
        async for event in stream:
            if event.kind == "token" and first is None:
                first = round((time.monotonic() - begin) * 1000)
            if event.kind == "final":
                final = event.data
    except Exception as exc:
        error = type(exc).__name__
    attempted = runtime.last_trace.get("tool_order", [call["name"] for call in calls])
    names = list(dict.fromkeys(attempted))
    graph_ok = score_graph(case, final)
    accepted_orders = [case["tools"], *case.get("alternative_tools", [])]
    return {
        "id": case["id"],
        "class": case["class"],
        "split": case["split"],
        "expected": case["tools"],
        "calls": calls,
        "routing_ok": bool(final) and any(set(names) == set(order) for order in accepted_orders),
        "order_ok": names in accepted_orders,
        "content_ok": score_content(case, calls, final, runtime.last_trace)
        and graph_ok is not False,
        "graph_ok": graph_ok,
        "diagrams": [
            part["diagram"]
            for part in final.get("metadata", {}).get("parts", [])
            if part.get("diagram")
        ],
        "answer": final.get("answer", ""),
        "first_visible_ms": first,
        "error": error,
        **runtime.last_trace,
    }


async def run(split: str, out: Path) -> int:
    cases = json.loads(CORPUS.read_text())
    rows = []
    out.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        if case["split"] == split:
            row = await evaluate(case)
            rows.append(row)
            out.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
            print(
                case["id"],
                "route",
                row["routing_ok"],
                "content",
                row["content_ok"],
                "elapsed_ms",
                row.get("elapsed_ms"),
                flush=True,
            )

    groups = defaultdict(list)
    for row in rows:
        groups[row["class"]].append(row)
    passed = True
    for name, members in groups.items():
        n = len(members)
        routes = sum(r["routing_ok"] for r in members)
        ordered = sum(r["order_ok"] for r in members)
        answers = sum(r["content_ok"] for r in members)
        print(f"{name}: route={routes}/{n}, order={ordered}/{n}, content={answers}/{n}")
        first_text = [
            row["first_visible_ms"] for row in members if row["first_visible_ms"] is not None
        ]
        for label, values in (
            ("first answer", first_text),
            ("total", [row["elapsed_ms"] for row in members if "elapsed_ms" in row]),
        ):
            if values:
                print(
                    f"  {label} (ms, n={len(values)}): p50={percentile(values, 50)}, p95={percentile(values, 95)}"
                )
        passed &= routes >= 0.9 * n and ordered == n and answers == n
    return 0 if groups and passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=("dev", "heldout", "degraded", "validation"), required=True
    )
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    raise SystemExit(asyncio.run(run(arguments.split, arguments.out)))
