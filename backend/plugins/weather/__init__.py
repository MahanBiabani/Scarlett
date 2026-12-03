"""
Weather plugin - current conditions and short forecasts via OpenWeatherMap.

Requires OPENWEATHER_API_KEY in backend/.env (already advertised by
.env.example but previously unused). WEATHER_CITY is an optional default
city so the model can answer "what's the weather like?" without asking.
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

from plugins.base import tool

# backend/.env, regardless of the process's working directory.
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

API_ROOT = "https://api.openweathermap.org/data/2.5"

_UNIT_SYMBOL = {"metric": "°C", "imperial": "°F"}
_WIND_UNIT = {"metric": "m/s", "imperial": "mph"}


def _api_key() -> str:
    return (os.getenv("OPENWEATHER_API_KEY") or "").strip()


def _default_city() -> str:
    return (os.getenv("WEATHER_CITY") or "").strip()


def _fetch(endpoint: str, params: dict) -> dict:
    """Blocking OpenWeather call - always run through asyncio.to_thread()."""
    params = dict(params)
    params["appid"] = _api_key()
    try:
        response = requests.get(f"{API_ROOT}/{endpoint}", params=params, timeout=10)
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not reach OpenWeatherMap: {exc}") from exc

    if response.status_code == 401:
        raise RuntimeError("OpenWeatherMap rejected the API key. Check OPENWEATHER_API_KEY in Settings -> .env.")
    if response.status_code == 404:
        raise RuntimeError(f"I couldn't find a place called '{params.get('q')}'.")
    if response.status_code == 429:
        raise RuntimeError("OpenWeatherMap rate limit reached. Try again in a minute.")
    if response.status_code != 200:
        raise RuntimeError(f"OpenWeatherMap returned HTTP {response.status_code}.")
    return response.json()


def _normalise_units(units) -> str:
    return units if units in ("metric", "imperial") else "metric"


def _local_tz(offset_seconds: int):
    return timezone(timedelta(seconds=offset_seconds))


def _clock(ts: int, offset_seconds: int) -> str:
    return datetime.fromtimestamp(ts, tz=_local_tz(offset_seconds)).strftime("%H:%M")


def _describe(data: dict, units: str) -> str:
    symbol = _UNIT_SYMBOL[units]
    weather = (data.get("weather") or [{}])[0]
    main = data.get("main", {})
    wind = data.get("wind", {})
    offset = data.get("timezone", 0)

    lines = [
        f"Weather in {data.get('name', '?')}"
        + (f", {data['sys']['country']}" if data.get("sys", {}).get("country") else "")
        + f": {weather.get('description', 'unknown').capitalize()}.",
        f"Temperature {main.get('temp', 0):.0f}{symbol} "
        f"(feels like {main.get('feels_like', 0):.0f}{symbol}), "
        f"min {main.get('temp_min', 0):.0f}{symbol} / max {main.get('temp_max', 0):.0f}{symbol}.",
        f"Humidity {main.get('humidity', 0)}%, pressure {main.get('pressure', 0)} hPa, "
        f"wind {wind.get('speed', 0):.1f} {_WIND_UNIT[units]}.",
    ]
    sys_block = data.get("sys", {})
    if sys_block.get("sunrise") and sys_block.get("sunset"):
        lines.append(
            f"Sunrise {_clock(sys_block['sunrise'], offset)}, "
            f"sunset {_clock(sys_block['sunset'], offset)}."
        )
    if data.get("visibility"):
        lines.append(f"Visibility {data['visibility'] / 1000:.1f} km.")
    return "\n".join(lines)


def _summarise_forecast(data: dict, days: int, units: str) -> str:
    symbol = _UNIT_SYMBOL[units]
    offset = data.get("city", {}).get("timezone", 0)
    tz = _local_tz(offset)

    buckets: dict = {}
    for entry in data.get("list", []):
        when = datetime.fromtimestamp(entry["dt"], tz=tz)
        day = when.date()
        bucket = buckets.setdefault(
            day,
            {"min": entry["main"]["temp_min"], "max": entry["main"]["temp_max"], "noon": None, "pop": 0.0},
        )
        bucket["min"] = min(bucket["min"], entry["main"]["temp_min"])
        bucket["max"] = max(bucket["max"], entry["main"]["temp_max"])
        bucket["pop"] = max(bucket["pop"], entry.get("pop", 0.0))
        # Prefer the midday slot for the headline description.
        if bucket["noon"] is None or abs(when.hour - 12) < abs(bucket["noon"][0] - 12):
            bucket["noon"] = (when.hour, (entry.get("weather") or [{}])[0].get("description", ""))

    lines = [f"Forecast for {data.get('city', {}).get('name', '?')}:"]
    for day in sorted(buckets)[:days]:
        bucket = buckets[day]
        description = bucket["noon"][1] if bucket["noon"] else "unknown"
        rain = f", rain chance {bucket['pop'] * 100:.0f}%" if bucket["pop"] else ""
        lines.append(
            f"- {day.strftime('%a %d %b')}: {description}, "
            f"{bucket['min']:.0f}{symbol} to {bucket['max']:.0f}{symbol}{rain}"
        )
    return "\n".join(lines)


def _resolve_city(city) -> str:
    return (city or "").strip() or _default_city()


def _missing_key_message() -> str:
    return (
        "Weather isn't configured yet. Add OPENWEATHER_API_KEY to the .env section "
        "of Settings, and optionally set WEATHER_CITY as your default city."
    )


@tool(
    name="get_weather",
    description=(
        "Gets current weather conditions for a city: temperature, feels-like, humidity, wind, "
        "and sunrise/sunset. Use for questions like 'what's the weather like?' or 'is it cold outside?'."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "city": {
                "type": "STRING",
                "description": "City name, optionally with country code (e.g. 'London' or 'Tehran,IR'). Omit to use the configured default city.",
            },
            "units": {
                "type": "STRING",
                "description": "Either 'metric' (Celsius) or 'imperial' (Fahrenheit). Defaults to metric.",
                "enum": ["metric", "imperial"],
            },
        },
    },
)
async def get_weather(ctx, fc):
    if not _api_key():
        return _missing_key_message()

    city = _resolve_city(fc.args.get("city"))
    if not city:
        return "Which city should I check? You can also set WEATHER_CITY to skip this question."

    units = _normalise_units(fc.args.get("units"))
    try:
        data = await asyncio.to_thread(_fetch, "weather", {"q": city, "units": units})
    except RuntimeError as exc:
        return str(exc)
    return _describe(data, units)


@tool(
    name="get_weather_forecast",
    description=(
        "Gets a short daily weather forecast (up to 5 days) for a city, with min/max temperatures "
        "and rain chance. Use for 'will it rain tomorrow?' or planning questions."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "city": {
                "type": "STRING",
                "description": "City name, optionally with country code. Omit to use the configured default city.",
            },
            "days": {
                "type": "INTEGER",
                "description": "How many days to include, 1-5. Defaults to 3.",
            },
            "units": {
                "type": "STRING",
                "description": "Either 'metric' (Celsius) or 'imperial' (Fahrenheit). Defaults to metric.",
                "enum": ["metric", "imperial"],
            },
        },
    },
)
async def get_weather_forecast(ctx, fc):
    if not _api_key():
        return _missing_key_message()

    city = _resolve_city(fc.args.get("city"))
    if not city:
        return "Which city should I check? You can also set WEATHER_CITY to skip this question."

    units = _normalise_units(fc.args.get("units"))
    try:
        days = int(fc.args.get("days") or 3)
    except (TypeError, ValueError):
        days = 3
    days = max(1, min(days, 5))

    try:
        data = await asyncio.to_thread(_fetch, "forecast", {"q": city, "units": units})
    except RuntimeError as exc:
        return str(exc)
    return _summarise_forecast(data, days, units)
