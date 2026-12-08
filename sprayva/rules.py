"""Deterministic spray-window rule engine (the decision-rule tool).

Status levels, worst first: WAIT > INSUFFICIENT_INFO > CAUTION > SAFE.
- WAIT: a label limit (or a drift/rain hazard) is violated in the window.
- INSUFFICIENT_INFO: critical data (wind, rain, product label) is missing.
- CAUTION: only soft / general-guidance concerns (heat, low RH, inversion risk).
- SAFE: every checked factor is inside its limit.
The LLM never computes these thresholds itself; it explains this output.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .products import resolve_product, resolve_thresholds

SEVERITY = {"SAFE": 0, "CAUTION": 1, "INSUFFICIENT_INFO": 2, "WAIT": 3}
BEE_FORAGING_HOURS = range(7, 19)  # 07:00-18:59 local: typical active foraging period
MEASURABLE_RAIN_IN = 0.01
SOME_RAIN_CHANCE_PCT = 20


def _worst(*statuses: str) -> str:
    return max(statuses, key=lambda s: SEVERITY[s]) if statuses else "SAFE"


def _parse(t: str) -> datetime:
    return datetime.fromisoformat(t)


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M")


def _cite(th: dict) -> str:
    src = th.get("source") or "no source"
    kind = {"label": "label requirement", "label_advisory": "label advisory"}.get(th["origin"], "general guidance")
    return f"{src} ({kind})"


def check_hour(row: dict, th: dict, bee_toxic: bool = False, near_pollinators: bool = False) -> dict:
    """Check the conditions during one application hour (not the rain-free period)."""
    reasons, status, missing = [], "SAFE", []
    wind, gust, temp, rh = row.get("wind_mph"), row.get("gust_mph"), row.get("temp_f"), row.get("rh_pct")
    pop, precip = row.get("precip_prob_pct"), row.get("precip_in")

    # wind (critical)
    if wind is None:
        missing.append("wind")
        status = _worst(status, "INSUFFICIENT_INFO")
    else:
        t = th.get("wind_max_mph")
        if t and wind > t["value"]:
            status = _worst(status, "WAIT")
            reasons.append(f"wind {wind:.0f} mph > max {t['value']} mph [{_cite(t)}]")
        t = th.get("wind_min_mph")
        if t and wind < t["value"]:
            lvl = "WAIT" if t["origin"] == "label" else "CAUTION"
            status = _worst(status, lvl)
            reasons.append(f"wind {wind:.0f} mph < min {t['value']} mph: inversion/drift risk [{_cite(t)}]")
    t = th.get("gust_max_mph")
    if gust is not None and t and gust > t["value"]:
        status = _worst(status, "WAIT")
        reasons.append(f"gusts {gust:.0f} mph > {t['value']} mph [{_cite(t)}]")

    # rain during application (critical)
    if pop is None and precip is None:
        missing.append("precipitation")
        status = _worst(status, "INSUFFICIENT_INFO")
    else:
        rp = th["rain_prob_threshold_pct"]["value"]
        if (precip or 0) >= MEASURABLE_RAIN_IN or (pop or 0) >= rp:
            status = _worst(status, "WAIT")
            reasons.append(f"rain during application ({pop or 0:.0f}% chance, {precip or 0:.2f} in)")

    # temperature
    if temp is None:
        missing.append("temperature")
        status = _worst(status, "CAUTION")
    else:
        t = th.get("temp_max_f")
        if t and temp > t["value"]:
            status = _worst(status, "WAIT" if t["origin"] == "label" else "CAUTION")
            reasons.append(f"temperature {temp:.0f}°F > {t['value']}°F [{_cite(t)}]")
        t = th.get("temp_min_f")
        if t and temp < t["value"]:
            status = _worst(status, "WAIT" if t["origin"] == "label" else "CAUTION")
            reasons.append(f"temperature {temp:.0f}°F < {t['value']}°F [{_cite(t)}]")

    # humidity (soft)
    if rh is None:
        missing.append("humidity")
        status = _worst(status, "CAUTION")
        reasons.append("humidity data unavailable; evaporation/volatility risk not checked")
    else:
        t = th.get("rh_min_pct")
        if t and rh < t["value"]:
            status = _worst(status, "WAIT" if t["origin"] == "label" else "CAUTION")
            reasons.append(f"relative humidity {rh:.0f}% < {t['value']}% [{_cite(t)}]")

    # pollinators
    hour = _parse(row["time"]).hour
    if bee_toxic and hour in BEE_FORAGING_HOURS:
        lvl = "WAIT" if near_pollinators else "CAUTION"
        status = _worst(status, lvl)
        reasons.append("bee-toxic product during daytime foraging hours; label/extension advise early morning or evening")
    return {"time": row["time"], "status": status, "reasons": reasons, "missing": missing}


def _rain_free_check(rows_by_time: dict, end: datetime, hours: float, th: dict) -> tuple[str, list, list]:
    """Check the rain-free period that must follow the application."""
    n = max(1, math.ceil(hours))
    rp = th["rain_prob_threshold_pct"]["value"]
    # an advisory rain-free period only hard-blocks rain inside the short general minimum (2 h)
    hard_hours = n if th["rain_free_hours"]["origin"] != "label_advisory" else 2
    status, reasons, missing = "SAFE", [], []
    for i in range(n):
        t = _fmt(end + timedelta(hours=i))
        row = rows_by_time.get(t)
        if row is None:
            status = _worst(status, "INSUFFICIENT_INFO")
            missing.append(f"forecast for {t} (rain-free period extends past forecast horizon)")
            break
        pop, precip = row.get("precip_prob_pct"), row.get("precip_in")
        if pop is None and precip is None:
            status = _worst(status, "INSUFFICIENT_INFO")
            missing.append(f"precipitation at {t}")
            continue
        if (precip or 0) >= MEASURABLE_RAIN_IN or (pop or 0) >= rp:
            status = _worst(status, "WAIT" if i < hard_hours else "CAUTION")
            reasons.append(f"rain expected at {t} ({pop or 0:.0f}%, {precip or 0:.2f} in) within the "
                           f"{hours:g} h rain-free period after application [{_cite(th['rain_free_hours'])}]")
        elif (pop or 0) >= SOME_RAIN_CHANCE_PCT:
            status = _worst(status, "CAUTION")
            reasons.append(f"{pop:.0f}% rain chance at {t} within the rain-free period (below the "
                           f"{rp}% wait threshold, but not zero)")
    return status, reasons, missing


def check_window(forecast: dict, start_time: str, duration_hours: float = 2, product: str | None = None,
                 near_pollinators: bool = False) -> dict:
    """Evaluate a proposed application window against the forecast and label thresholds."""
    key = resolve_product(product)
    resolved = resolve_thresholds(key)
    th = resolved["thresholds"]
    prod = resolved["product"] or {}
    rows = forecast.get("hourly", [])
    by_time = {r["time"]: r for r in rows}
    start = _parse(start_time).replace(minute=0, second=0, microsecond=0)
    now = _parse(forecast["now"])
    dur = max(1, math.ceil(duration_hours))
    out = {
        "tool": "check_spray_window",
        "window": {"start": _fmt(start), "end": _fmt(start + timedelta(hours=dur)), "duration_hours": dur},
        "product_requested": product,
        "product_known": resolved["product_known"],
        "product_name": prod.get("name"),
        "thresholds_used": th,
        "forecast_source": forecast.get("source"),
        "forecast_issued": forecast.get("issued"),
        "location": forecast.get("location", {}).get("name"),
    }
    if start < now - timedelta(minutes=59):
        out.update(status="INSUFFICIENT_INFO", reasons=[f"requested start {_fmt(start)} is in the past (now {forecast['now']})"],
                   hourly=[], missing=["valid future start time"])
        return out

    hourly, statuses, reasons, missing = [], [], [], []
    for i in range(dur):
        t = _fmt(start + timedelta(hours=i))
        row = by_time.get(t)
        if row is None:
            statuses.append("INSUFFICIENT_INFO")
            missing.append(f"forecast for {t} (outside forecast horizon)")
            continue
        h = check_hour(row, th, bee_toxic=bool(prod.get("bee_toxic")), near_pollinators=near_pollinators)
        hourly.append({**h, "conditions": _compact(row)})
        statuses.append(h["status"])
        reasons += [f"{t}: {r}" for r in h["reasons"]]
        missing += h["missing"]

    rf = th.get("rain_free_hours")
    if rf:
        s, r, m = _rain_free_check(by_time, start + timedelta(hours=dur), rf["value"], th)
        statuses.append(s)
        reasons += r
        missing += m

    weather_status = _worst(*statuses)
    status = weather_status
    if not resolved["product_known"]:
        reasons.append("product label not identified: only general extension guidance was applied; "
                       "label-specific limits (rain-free period, temperature, wind) are unknown")
        if weather_status in ("SAFE", "CAUTION"):
            status = "INSUFFICIENT_INFO"
        missing.append("product label")
    out.update(status=status, weather_only_status=weather_status, reasons=_dedupe(reasons),
               missing=_dedupe(missing), hourly=hourly)
    return out


def find_window(forecast: dict, product: str | None = None, duration_hours: float = 2, horizon_hours: int = 48,
                earliest_start: str | None = None, near_pollinators: bool = False) -> dict:
    """Scan forward for the first SAFE window (else best CAUTION window) within the horizon."""
    now = _parse(forecast["now"]).replace(minute=0)
    start = max(now, _parse(earliest_start)) if earliest_start else now
    end_limit = now + timedelta(hours=horizon_hours)
    candidates = []
    t = start
    while t + timedelta(hours=math.ceil(duration_hours)) <= end_limit:
        res = check_window(forecast, _fmt(t), duration_hours, product, near_pollinators)
        candidates.append(res)
        t += timedelta(hours=1)
    key = resolve_product(product)
    summary = {
        "tool": "find_spray_window",
        "product_requested": product,
        "product_known": key is not None,
        "duration_hours": duration_hours,
        "search_from": _fmt(start),
        "search_to": _fmt(end_limit),
        "forecast_source": forecast.get("source"),
        "forecast_issued": forecast.get("issued"),
    }
    if not candidates:
        summary.update(status="INSUFFICIENT_INFO", best_window=None, reasons=["no complete window fits in the horizon"])
        return summary
    order = ["SAFE", "CAUTION", "INSUFFICIENT_INFO", "WAIT"]
    if key is None:  # rank by weather-only status, but overall result can't be SAFE without a label
        best = min(candidates, key=lambda c: order.index(c["weather_only_status"]))
    else:
        best = min(candidates, key=lambda c: order.index(c["status"]))
    # count how often each blocking factor appears, to explain a WAIT result
    blockers: dict[str, int] = {}
    for c in candidates:
        for r in c.get("reasons", []):
            k = r.split(": ", 1)[-1].split(" [")[0]
            k = " ".join(k.split()[:3])
            blockers[k] = blockers.get(k, 0) + 1
    other_ok = [c["window"]["start"] for c in candidates
                if c["status"] == best["status"] and c is not best][:5]
    summary.update(
        status=best["status"],
        best_window=best["window"],
        best_window_reasons=best["reasons"],
        best_window_hourly=best["hourly"],
        thresholds_used=best["thresholds_used"],
        other_windows_same_status=other_ok,
        common_blocking_factors=sorted(blockers.items(), key=lambda kv: -kv[1])[:5],
    )
    if best["status"] == "WAIT":
        summary["reasons"] = ["no acceptable window found within the horizon"]
    return summary


def _compact(row: dict) -> dict:
    return {k: row.get(k) for k in ("temp_f", "rh_pct", "precip_prob_pct", "precip_in", "wind_mph", "gust_mph", "wind_dir_deg")}


def _dedupe(xs: list) -> list:
    seen, out = set(), []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out
