"""Weather tool: Open-Meteo hourly forecast (live, free, no key) or saved fixtures.

Both modes return the same normalized structure, so the agent and the rule
engine can't tell them apart:
{"location": {...}, "now": "YYYY-MM-DDTHH:00", "issued": str, "source": str,
 "hourly": [{"time", "temp_f", "rh_pct", "precip_prob_pct", "precip_in",
             "wind_mph", "gust_mph", "wind_dir_deg"}, ...]}
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import requests

from .config import FIXTURES_DIR

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARS = {
    "temperature_2m": "temp_f",
    "relative_humidity_2m": "rh_pct",
    "precipitation_probability": "precip_prob_pct",
    "precipitation": "precip_in",
    "wind_speed_10m": "wind_mph",
    "wind_gusts_10m": "gust_mph",
    "wind_direction_10m": "wind_dir_deg",
}


class WeatherUnavailable(Exception):
    """Raised when the forecast can't be retrieved (API outage, bad location...)."""


def geocode(place: str) -> dict:
    # Open-Meteo matches on the place name only, so "Fresno, CA" -> "Fresno"
    name = place.split(",")[0].strip()
    try:
        r = requests.get(GEOCODE_URL, params={"name": name, "count": 5, "language": "en"}, timeout=10)
        r.raise_for_status()
        results = r.json().get("results") or []
    except requests.RequestException as e:
        raise WeatherUnavailable(f"geocoding service error: {e}") from e
    if not results:
        raise WeatherUnavailable(f"could not find a location named '{place}'")
    # prefer a result whose admin/country matches extra text the user typed, e.g. "CA"
    extra = place.lower().split(",")[1:] if "," in place else []
    best = results[0]
    for res in results:
        blob = " ".join(str(res.get(k, "")) for k in ("admin1", "country", "country_code")).lower()
        if extra and any(e.strip() and e.strip() in blob for e in extra):
            best = res
            break
    label = ", ".join(x for x in [best.get("name"), best.get("admin1"), best.get("country_code")] if x)
    return {"name": label, "lat": best["latitude"], "lon": best["longitude"], "timezone": best.get("timezone")}


def fetch_live(place: str, days: int = 3) -> dict:
    loc = geocode(place)
    params = {
        "latitude": loc["lat"], "longitude": loc["lon"],
        "hourly": ",".join(HOURLY_VARS), "forecast_days": days,
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch",
        "timezone": "auto",
    }
    try:
        r = requests.get(FORECAST_URL, params=params, timeout=15)
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        raise WeatherUnavailable(f"forecast service error: {e}") from e
    h = data["hourly"]
    rows = []
    for i, t in enumerate(h["time"]):
        row = {"time": t[:16]}
        for api_name, key in HOURLY_VARS.items():
            vals = h.get(api_name)
            row[key] = vals[i] if vals is not None else None
        rows.append(row)
    offset = timedelta(seconds=data.get("utc_offset_seconds", 0))
    local_now = (datetime.now(timezone.utc) + offset).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    return {
        "location": {**loc, "timezone": data.get("timezone")},
        "now": local_now.strftime("%Y-%m-%dT%H:%M"),
        "issued": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "source": "Open-Meteo live hourly forecast (https://open-meteo.com)",
        "hourly": rows,
    }


def list_fixtures() -> list[str]:
    return sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))


def load_fixture(name: str) -> dict:
    path = FIXTURES_DIR / f"{name}.json"
    if not path.exists():
        raise WeatherUnavailable(f"unknown forecast fixture '{name}'")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if data.get("simulate_error"):
        raise WeatherUnavailable(data["simulate_error"])
    return data


def get_forecast(mode: str = "fixture", place: str | None = None, fixture: str | None = None) -> dict:
    if mode == "live":
        if not place:
            raise WeatherUnavailable("no field location provided")
        return fetch_live(place)
    return load_fixture(fixture or "calm_good")


def summarize(forecast: dict, hours: int = 48, step: int = 1) -> str:
    """Compact text table of the forecast for the LLM (keeps token use low)."""
    now = forecast["now"]
    rows = [r for r in forecast["hourly"] if r["time"] >= now][:hours:step]

    def f(v, fmt):
        return "n/a" if v is None else format(v, fmt)

    lines = [f"Location: {forecast['location'].get('name')} | now (local): {now} | issued: {forecast.get('issued')} | "
             f"source: {forecast.get('source')}",
             "time | temp F | RH % | rain chance % | rain in | wind mph | gust mph"]
    for r in rows:
        lines.append(f"{r['time'][5:].replace('T', ' ')} | {f(r['temp_f'], '.0f')} | {f(r['rh_pct'], '.0f')} | "
                     f"{f(r['precip_prob_pct'], '.0f')} | {f(r['precip_in'], '.2f')} | {f(r['wind_mph'], '.0f')} | "
                     f"{f(r['gust_mph'], '.0f')}")
    if forecast.get("notes"):
        lines.append(f"Notes: {forecast['notes']}")
    if forecast.get("previous_forecast"):
        lines.append(f"Previous forecast ({forecast['previous_forecast']['issued']}): "
                     f"{forecast['previous_forecast']['summary']}")
    return "\n".join(lines)
