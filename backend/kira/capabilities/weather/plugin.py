"""Read Open-Meteo forecasts for locally resolved locations and destination-local dates."""

import asyncio
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from typing import Annotated
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from kira.assistant.mcp.builtin import BuiltinServer, bind_builtin
from kira.assistant.registry import Plugin
from kira.assistant.schemas import Part, TurnContext
from kira.capabilities.services import Services
from kira.config import Settings
from kira.core.egress import require_plugin_host

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_CREDIT = (
    "Dữ liệu từ [Open-Meteo](https://open-meteo.com/) "
    "([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/))."
)
_CURRENT_MAX_AGE = timedelta(hours=1)
_FORECAST_MAX_CACHE_AGE = timedelta(hours=6)


@dataclass(frozen=True)
class City:
    name: str
    latitude: float
    longitude: float
    timezone: str
    countries: tuple[str, ...]


_CITIES = (
    City("Oslo", 59.9139, 10.7522, "Europe/Oslo", ("no", "norway", "na uy")),
    City("Stockholm", 59.3293, 18.0686, "Europe/Stockholm", ("se", "sweden", "thuy dien")),
    City("Helsinki", 60.1699, 24.9384, "Europe/Helsinki", ("fi", "finland", "phan lan")),
    City("Bergen", 60.3913, 5.3221, "Europe/Oslo", ("no", "norway", "na uy")),
    City("Copenhagen", 55.6761, 12.5683, "Europe/Copenhagen", ("dk", "denmark", "dan mach")),
    City("Reykjavík", 64.1466, -21.9426, "Atlantic/Reykjavik", ("is", "iceland", "ai xo len")),
)
_REGIONS = {"bac au", "nordic", "nordics", "nordic countries", "northern europe"}


class WeatherArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: str = Field(
        min_length=1,
        max_length=100,
        description=(
            "Only the place name, e.g. Oslo, Bergen (include country if known), or Bắc Âu. "
            "Never include the question, company information, identity or conversation."
        ),
    )
    when: str = Field(
        default="current",
        max_length=20,
        description=(
            "'current' for current conditions, 'today' or 'tomorrow' for a local-day forecast, "
            "or a date in YYYY-MM-DD format. Preserve relative dates in the destination's time zone."
        ),
    )


def _normalize(place: str) -> str:
    text = unicodedata.normalize("NFD", place.casefold().replace("đ", "d"))
    return " ".join(
        "".join(c for c in text if not unicodedata.combining(c)).replace(",", " ").split()
    )


def _locations(place: str) -> tuple[City, ...]:
    key = _normalize(place)
    if key in _REGIONS:
        return _CITIES[:3]
    for city in _CITIES:
        name = _normalize(city.name)
        if key == name and name != "bergen" or any(key == f"{name} {c}" for c in city.countries):
            return (city,)
    return ()


class _Current(BaseModel):
    model_config = ConfigDict(strict=True)
    time: int
    temperature_2m: FiniteFloat
    weather_code: int


class _Daily(BaseModel):
    model_config = ConfigDict(strict=True)
    time: Annotated[list[str], Field(min_length=1, max_length=1)]
    temperature_2m_min: Annotated[list[FiniteFloat], Field(min_length=1, max_length=1)]
    temperature_2m_max: Annotated[list[FiniteFloat], Field(min_length=1, max_length=1)]
    weather_code: Annotated[list[int], Field(min_length=1, max_length=1)]


_CONDITIONS = {
    0: "trời quang",
    1: "ít mây",
    2: "mây rải rác",
    3: "nhiều mây",
    45: "sương mù",
    48: "sương mù đóng băng",
    51: "mưa phùn nhẹ",
    53: "mưa phùn vừa",
    55: "mưa phùn dày",
    56: "mưa phùn đóng băng nhẹ",
    57: "mưa phùn đóng băng dày",
    61: "mưa nhẹ",
    63: "mưa vừa",
    65: "mưa to",
    66: "mưa đóng băng nhẹ",
    67: "mưa đóng băng mạnh",
    71: "tuyết nhẹ",
    73: "tuyết vừa",
    75: "tuyết dày",
    77: "tuyết hạt",
    80: "mưa rào nhẹ",
    81: "mưa rào vừa",
    82: "mưa rào mạnh",
    85: "tuyết rào nhẹ",
    86: "tuyết rào mạnh",
    95: "dông",
    96: "dông kèm mưa đá nhẹ",
    99: "dông kèm mưa đá mạnh",
}


def _local_day(when: str, today: date) -> date | None:
    if when == "current":
        return None
    if when in {"today", "tomorrow"}:
        return today + timedelta(days=int(when == "tomorrow"))
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", when):
        raise ValueError("Expected a calendar date")
    return date.fromisoformat(when)


def _parameters(city: City, day: date | None) -> dict[str, str]:
    params = {
        "latitude": str(city.latitude),
        "longitude": str(city.longitude),
        "temperature_unit": "celsius",
    }
    if day is None:
        params.update(current="temperature_2m,weather_code", timeformat="unixtime")
    else:
        params.update(
            daily="temperature_2m_min,temperature_2m_max,weather_code",
            start_date=day.isoformat(),
            end_date=day.isoformat(),
            timezone=city.timezone,
        )
    return params


async def _get(client: httpx.AsyncClient, params: dict[str, str]) -> httpx.Response:
    # Retry one transient read inside the caller's total timeout. Redirects stay disabled.
    try:
        response = await client.get(FORECAST_URL, params=params)
    except httpx.TransportError:
        response = None
    if response is None or response.status_code in {502, 503, 504}:
        response = await client.get(FORECAST_URL, params=params)
    response.raise_for_status()
    return response


class _StaleDataError(ValueError):
    pass


def _render(response: httpx.Response, city: City, day: date | None, retrieved: datetime) -> str:
    cache_age = int(response.headers.get("Age", 0))
    max_age = _CURRENT_MAX_AGE if day is None else _FORECAST_MAX_CACHE_AGE
    if cache_age > max_age.total_seconds():
        raise _StaleDataError
    data = response.json()
    if day is None:
        result = _Current.model_validate(data["current"])
        if (
            data["current_units"]["temperature_2m"] != "°C"
            or data["current_units"]["time"] != "unixtime"
        ):
            raise ValueError("Unexpected current units")
        valid = datetime.fromtimestamp(result.time, UTC)
        if not timedelta(0) <= retrieved - valid <= _CURRENT_MAX_AGE:
            raise _StaleDataError
        local = valid.astimezone(ZoneInfo(city.timezone))
        return (
            f"{city.name} lúc {local:%H:%M %d/%m/%Y} ({city.timezone}), "
            f"{_CONDITIONS[result.weather_code]}, {result.temperature_2m:g} °C."
        )
    daily = _Daily.model_validate(data["daily"])
    units = data["daily_units"]
    if any(units[key] != "°C" for key in ("temperature_2m_min", "temperature_2m_max")):
        raise ValueError("Unexpected daily units")
    if daily.time != [day.isoformat()]:
        raise ValueError("Provider returned a different forecast date")
    low, high = daily.temperature_2m_min[0], daily.temperature_2m_max[0]
    if low > high:
        raise ValueError("Invalid daily temperature range")
    return (
        f"{city.name} ngày {day:%d/%m/%Y} ({city.timezone}), "
        f"dự báo {_CONDITIONS[daily.weather_code[0]]}, thấp nhất {low:g} °C, cao nhất {high:g} °C."
    )


async def _lookup(
    client: httpx.AsyncClient, city: City, when: str, now: datetime, timeout: float
) -> Part:
    today = now.astimezone(ZoneInfo(city.timezone)).date()
    try:
        day = _local_day(when, today)
    except ValueError:
        return Part(plugin="weather", status="clarification", text="Bạn cần thời tiết ngày nào?")
    if day is not None and not 0 <= (day - today).days < 16:
        end = today + timedelta(days=15)
        return Part(
            plugin="weather",
            status="missing",
            text=(f"Ở {city.name}, chỉ có dự báo từ {today:%d/%m/%Y} đến {end:%d/%m/%Y}."),
        )
    started = monotonic()
    try:
        async with asyncio.timeout(timeout):
            response = await _get(client, _parameters(city, day))
            retrieved = now + timedelta(seconds=monotonic() - started)
            text = _render(response, city, day, retrieved)
    except _StaleDataError:
        return Part(
            plugin="weather",
            status="unavailable",
            text=(f"Dữ liệu thời tiết cho {city.name} không còn đủ mới."),
        )
    except (httpx.HTTPError, TimeoutError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return Part(
            plugin="weather",
            status="unavailable",
            text=(f"Chưa lấy được dữ liệu thời tiết hợp lệ từ Open-Meteo cho {city.name}."),
        )
    return Part(
        plugin="weather",
        status="success",
        text=(f"{text} Tra cứu lúc {retrieved.astimezone(UTC):%H:%M %d/%m/%Y} UTC."),
    )


def _encode(part: Part, _include_host_context: bool) -> dict:
    return {"forecast": part.text, "status": part.status, "attribution": part.attribution}


def _decode(plugin_name: str, content: dict) -> Part:
    return Part(
        plugin=plugin_name,
        status=content["status"],
        text=content["forecast"],
        attribution=content["attribution"],
    )


SERVER = BuiltinServer("weather", _encode, _decode)


def create_workflow(
    settings: Settings, *, client_factory: Callable[..., httpx.AsyncClient] | None = None
) -> Plugin:
    require_plugin_host("weather", FORECAST_URL, settings.app_env, settings.egress_allowed_hosts)
    timeout = settings.agent_weather_timeout_seconds

    open_client = client_factory or httpx.AsyncClient

    async def weather(args: WeatherArgs, context: TurnContext) -> Part:
        cities = _locations(args.location)
        if not cities:
            if _normalize(args.location) == "bergen":
                message = "Bạn muốn xem thời tiết ở Bergen thuộc quốc gia nào?"
            else:
                names = ", ".join(city.name for city in _CITIES)
                message = f"Bạn muốn xem thành phố nào trong danh sách hiện hỗ trợ ({names})?"
            return Part(plugin="weather", status="clarification", text=message)
        async with open_client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
            parts = await asyncio.gather(
                *(_lookup(client, city, args.when, context.now, timeout) for city in cities)
            )
        ok = any(part.status == "success" for part in parts)
        lines = [part.text for part in parts]
        if len(cities) > 1:
            lines = [
                "Ba thành phố đại diện ở Bắc Âu",
                *[f"- {line}" for line in lines],
                "\nBạn muốn xem cụ thể điểm đến nào?",
            ]
        if ok:
            lines.extend(["", _CREDIT])
        return Part(
            plugin="weather",
            status="success" if ok else parts[0].status,
            text="\n".join(lines),
            attribution="Open-Meteo" if ok else None,
        )

    return Plugin(
        name="weather",
        label="Thời tiết",
        description=(
            "Get current weather or a dated forecast (thời tiết, dự báo), including a bounded "
            "Nordic regional sample. Use only for weather data. Resolve relative dates locally. "
            "Use the location from an earlier tool result for a trip forecast. For stable geography answer directly."
        ),
        arguments=WeatherArgs,
        handler=weather,
        native_name="get_weather",
    )


def create(
    services: Services, *, client_factory: Callable[..., httpx.AsyncClient] | None = None
) -> Plugin:
    return bind_builtin(SERVER, create_workflow(services.settings, client_factory=client_factory))
