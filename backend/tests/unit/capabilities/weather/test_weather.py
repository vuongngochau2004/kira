import asyncio
from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from kira.assistant.schemas import TurnContext
from kira.capabilities.weather.plugin import FORECAST_URL, WeatherArgs, create

# Oslo and Helsinki are already on the next local calendar day at this instant.
NOW = datetime(2026, 11, 27, 23, 10, tzinfo=UTC)
PRIVATE_PROMPT = "Ngày mai tôi đi Oslo. Theo quy chế công ty, tôi được thanh toán khoản nào?"


def _current(valid=NOW, temp=3.9, code=63):
    return {
        "current_units": {"time": "unixtime", "temperature_2m": "°C", "weather_code": "wmo code"},
        "current": {"time": int(valid.timestamp()), "temperature_2m": temp, "weather_code": code},
    }


def _daily(day="2026-11-29"):
    return {
        "daily_units": {"time": "iso8601", "temperature_2m_min": "°C", "temperature_2m_max": "°C"},
        "daily": {
            "time": [day],
            "temperature_2m_min": [-3.5],
            "temperature_2m_max": [2.2],
            "weather_code": [71],
        },
    }


@pytest.fixture
def lookup(monkeypatch):
    def setup(handler, *, timeout=2, now=NOW):
        client = httpx.AsyncClient
        requests = []

        async def dispatch(request):
            requests.append(request)
            result = handler(request)
            return await result if asyncio.iscoroutine(result) else result

        monkeypatch.setattr(
            httpx, "AsyncClient", partial(client, transport=httpx.MockTransport(dispatch))
        )
        plugin = create(
            SimpleNamespace(
                settings=SimpleNamespace(
                    agent_weather_timeout_seconds=timeout, app_env="test", egress_allowed_hosts=""
                )
            )
        )
        context = TurnContext(
            user_id=uuid4(),
            conversation_id=uuid4(),
            role="user",
            history=[{"role": "user", "content": PRIVATE_PROMPT}],
            now=now,
        )

        async def run(location="Oslo", when="current"):
            return await plugin.handler(WeatherArgs(location=location, when=when), context)

        return run, requests

    return setup


async def test_mixed_request_sends_only_local_coordinates_and_daily_parameters(lookup):
    run, requests = lookup(lambda request: httpx.Response(200, json=_daily()))
    result = await run("Oslo, Na Uy", "tomorrow")
    assert result.status == "success"
    assert result.attribution == "Open-Meteo"
    for expected in (
        "29/11/2026",
        "Europe/Oslo",
        "-3.5 °C",
        "2.2 °C",
        "tuyết nhẹ",
        "23:10",
        "CC BY 4.0",
    ):
        assert expected in result.text
    assert len(requests) == 1
    req = requests[0]
    assert req.method == "GET"
    assert str(req.url.copy_with(query=None)) == FORECAST_URL
    assert dict(req.url.params) == {
        "latitude": "59.9139",
        "longitude": "10.7522",
        "temperature_unit": "celsius",
        "start_date": "2026-11-29",
        "end_date": "2026-11-29",
        "timezone": "Europe/Oslo",
        "daily": "temperature_2m_min,temperature_2m_max,weather_code",
    }
    assert req.content == b""
    assert not ({"authorization", "cookie", "referer"} & req.headers.keys())
    assert PRIVATE_PROMPT not in repr(req.headers)


async def test_current_regional_sample_includes_local_validity_times_and_partial_failure(lookup):
    def serve(req):
        assert "timezone" not in req.url.params
        if req.url.params["latitude"] == "59.3293":
            return httpx.Response(429)
        return httpx.Response(200, json=_current(valid=NOW - timedelta(minutes=10)))

    run, requests = lookup(serve)
    result = await run("Bắc Âu")
    assert result.status == "success"
    assert "đại diện" in result.text
    assert "Oslo lúc 00:00 28/11/2026 (Europe/Oslo)" in result.text
    assert "Helsinki lúc 01:00 28/11/2026 (Europe/Helsinki)" in result.text
    assert "Chưa lấy được dữ liệu thời tiết hợp lệ từ Open-Meteo cho Stockholm" in result.text
    assert result.text.count("3.9 °C") == 2
    assert len(requests) == 3


@pytest.mark.parametrize(
    ("location", "when", "status"),
    [
        ("Bergen", "current", "clarification"),
        ("https://unapproved.invalid", "current", "clarification"),
        (PRIVATE_PROMPT, "tomorrow", "clarification"),
        ("Oslo", "2026-02-30", "clarification"),
        ("Oslo", "lúc nào đó", "clarification"),
        ("Oslo", "2026-11-27", "missing"),
        ("Oslo", "2026-12-14", "missing"),
    ],
)
async def test_unresolved_input_does_not_contact_provider(lookup, location, when, status):
    run, requests = lookup(lambda request: pytest.fail("Unexpected external request"))
    result = await run(location, when)
    assert result.status == status
    assert not requests


async def test_qualified_bergen_resumes_the_weather_topic(lookup):
    run, requests = lookup(lambda request: httpx.Response(200, json=_daily("2026-12-13")))
    result = await run("Bergen, Norway", "2026-12-13")
    assert result.status == "success"
    assert "Bergen ngày 13/12/2026" in result.text
    assert requests[0].url.params["longitude"] == "5.3221"


@pytest.mark.parametrize("age_minutes", [61, -15])
async def test_stale_or_future_validity_does_not_return_current_values(lookup, age_minutes):
    run, _ = lookup(
        lambda req: httpx.Response(200, json=_current(NOW - timedelta(minutes=age_minutes)))
    )
    result = await run()
    assert result.status == "unavailable"
    assert "đủ mới" in result.text
    assert "3.9" not in result.text


async def test_stale_forecast_cache_age(lookup):
    run, _ = lookup(lambda req: httpx.Response(200, json=_daily(), headers={"Age": "86400"}))
    result = await run("Oslo", "tomorrow")
    assert result.status == "unavailable" and "đủ mới" in result.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        _daily("2026-11-28"),
        {**_daily(), "daily_units": {"temperature_2m_min": "°F", "temperature_2m_max": "°F"}},
        {**_daily(), "daily": {**_daily()["daily"], "temperature_2m_max": [None]}},
    ],
)
async def test_wrong_units_missing_values_or_wrong_day_do_not_produce_a_forecast(lookup, body):
    run, requests = lookup(lambda req: httpx.Response(200, json=body))
    result = await run("Oslo", "tomorrow")
    assert result.status == "unavailable"
    assert len(requests) == 1


async def test_redirect_is_rejected(lookup):
    run, requests = lookup(
        lambda req: httpx.Response(307, headers={"Location": "https://another.invalid"})
    )
    result = await run()
    assert result.status == "unavailable"
    assert len(requests) == 1


async def test_transient_read_retries_once(lookup):
    responses = iter([httpx.Response(503), httpx.Response(200, json=_current())])
    run, requests = lookup(lambda req: next(responses))
    result = await run()
    assert result.status == "success"
    assert len(requests) == 2


async def test_timeout_bounds_retry_and_preserves_cancellation(lookup):
    async def slow_provider(req):
        await asyncio.Event().wait()

    run, requests = lookup(slow_provider, timeout=0.01)
    result = await run()
    assert result.status == "unavailable"
    assert len(requests) == 1
    task = asyncio.create_task(run())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_weather_schema_rejects_model_supplied_urls_and_timezones():
    with pytest.raises(ValidationError):
        WeatherArgs.model_validate({"location": "Oslo", "url": FORECAST_URL, "timezone": "UTC"})


def test_public_weather_requires_exact_host_in_production():
    settings = SimpleNamespace(
        app_env="production",
        egress_allowed_hosts=".open-meteo.com",
        agent_weather_timeout_seconds=3,
    )
    services = SimpleNamespace(settings=settings)
    with pytest.raises(ValueError, match="api.open-meteo.com"):
        create(services)
    settings.egress_allowed_hosts = "other.local,api.open-meteo.com"
    assert create(services).name == "weather"
