"""Generate the reproducible forecast fixtures used in evaluation.

These are SYNTHETIC but physically plausible hourly forecasts (diurnal
temperature/humidity cycle, afternoon wind peak, calm nights) for a farm near
Fresno, CA. Each scenario is shaped to exercise one decision path. Run:
    .venv/bin/python data/fixtures/make_fixtures.py
"""
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent
LOCATION = {"name": "Fresno, CA, US (synthetic scenario)", "lat": 36.74, "lon": -119.79,
            "timezone": "America/Los_Angeles"}
START = datetime(2026, 7, 15, 0, 0)
NOW = "2026-07-15T06:00"
HOURS = 96


def diurnal(hour: int, low: float, high: float, peak_hour: int = 15) -> float:
    """Smooth daily cycle: minimum ~5am, maximum at peak_hour."""
    phase = (hour - peak_hour) / 24 * 2 * math.pi
    return low + (high - low) * (math.cos(phase) + 1) / 2


def base_rows(t_low=62, t_high=88, rh_low=30, rh_high=72, w_low=1.5, w_high=8, g_add=4):
    rows = []
    for i in range(HOURS):
        t = START + timedelta(hours=i)
        h = t.hour
        temp = diurnal(h, t_low, t_high)
        rh = diurnal(h, rh_low, rh_high, peak_hour=4)
        wind = diurnal(h, w_low, w_high, peak_hour=16)
        rows.append({
            "time": t.strftime("%Y-%m-%dT%H:%M"),
            "temp_f": round(temp, 1), "rh_pct": round(rh), "precip_prob_pct": 0, "precip_in": 0.0,
            "wind_mph": round(wind, 1), "gust_mph": round(wind + g_add + wind * 0.3, 1), "wind_dir_deg": 300,
        })
    return rows


def at(rows, ts):
    return next(r for r in rows if r["time"] == ts)


def span(rows, start, end):
    return [r for r in rows if start <= r["time"] < end]


def save(name, description, rows, **extra):
    data = {"scenario": name, "description": description, "location": LOCATION, "now": NOW,
            "issued": "2026-07-15 05:00 local (synthetic fixture)",
            "source": f"Synthetic forecast fixture '{name}' (reproducible evaluation scenario)",
            "hourly": rows, **extra}
    (OUT / f"{name}.json").write_text(json.dumps(data, indent=1))


def main():
    # 1. calm_good: typical summer; mornings/evenings calm-to-light wind, hot dry afternoons.
    rows = base_rows()
    save("calm_good", "Dry, light winds 3-8 mph by day, calm nights (inversion risk), "
         "hot dry afternoons (~88F, RH ~30%).", rows)

    # 2. windy_gusty: strong wind today/tonight (18 mph, gusts 28), easing on day 3.
    rows = base_rows(w_low=6, w_high=12)
    for r in span(rows, "2026-07-15T06:00", "2026-07-16T20:00"):
        h = int(r["time"][11:13])
        r["wind_mph"] = round(16 + 3 * math.sin(h / 24 * 2 * math.pi), 1) if h < 21 else 14.0
        r["gust_mph"] = round(r["wind_mph"] + 10, 1)
        if r["time"].startswith("2026-07-15") and 9 <= h <= 17:
            r["wind_mph"], r["gust_mph"] = 18.0, 28.0
    for r in span(rows, "2026-07-16T20:00", "2026-07-19T00:00"):
        h = int(r["time"][11:13])
        r["wind_mph"] = round(diurnal(h, 3.5, 8, 16), 1)
        r["gust_mph"] = round(r["wind_mph"] + 4, 1)
    save("windy_gusty", "Wind 16-19 mph with gusts to 28 mph today and tomorrow; easing to 4-8 mph "
         "from the evening of Jul 16.", rows)

    # 3. hot_afternoon: heat wave, 95-99F afternoons, mild calm-ish mornings.
    rows = base_rows(t_low=66, t_high=99, rh_low=18, rh_high=60, w_low=3.2, w_high=7)
    save("hot_afternoon", "Heat: 95-99F from about noon to 6pm, RH < 25% in the afternoon; "
         "mornings 66-75F with light wind.", rows)

    # 4. rain_tomorrow: 20% chance this afternoon, rain tomorrow late morning to afternoon.
    rows = base_rows(t_low=58, t_high=80, rh_low=45, rh_high=85, w_low=3.5, w_high=8)
    for r in span(rows, "2026-07-15T13:00", "2026-07-15T18:00"):
        r["precip_prob_pct"] = 20
    for r in span(rows, "2026-07-16T06:00", "2026-07-16T10:00"):
        r["precip_prob_pct"] = 35
    for r in span(rows, "2026-07-16T10:00", "2026-07-16T17:00"):
        r["precip_prob_pct"], r["precip_in"], r["rh_pct"] = 80, 0.08, 92
    for r in span(rows, "2026-07-16T17:00", "2026-07-16T21:00"):
        r["precip_prob_pct"] = 30
    save("rain_tomorrow", "20% rain chance this afternoon (no measurable rain), rain likely tomorrow "
         "(Jul 16) 10:00-17:00 at 80% / 0.08 in per hour, clearing overnight.", rows)

    # 5. missing_humidity: weather API returned no humidity field.
    rows = base_rows()
    for r in rows:
        r["rh_pct"] = None
    save("missing_humidity", "Same as calm_good but the API response has no humidity data.", rows,
         notes="relative_humidity_2m missing from provider response")

    # 6. forecast_changed: today's forecast adds morning rain tomorrow that yesterday's didn't have.
    rows = base_rows(t_low=60, t_high=84, rh_low=40, rh_high=80, w_low=3.5, w_high=8)
    for r in span(rows, "2026-07-16T05:00", "2026-07-16T11:00"):
        r["precip_prob_pct"], r["precip_in"] = 60, 0.04
    save("forecast_changed", "Latest forecast (issued today 05:00) shows 60% rain tomorrow 05:00-11:00; "
         "yesterday's forecast had it dry.", rows,
         previous_forecast={"issued": "2026-07-14 05:00 local",
                            "summary": "Dry through Jul 17, 0-10% rain chance, light winds."})

    # 7. api_error: simulates the weather provider being down.
    (OUT / "api_error.json").write_text(json.dumps({
        "scenario": "api_error", "description": "Weather provider outage (HTTP 503).",
        "simulate_error": "forecast service error: 503 Service Unavailable"}, indent=1))
    print("fixtures written to", OUT)


if __name__ == "__main__":
    main()
