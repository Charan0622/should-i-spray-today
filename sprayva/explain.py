"""Plain-language presentation of rule-engine results for the UI.

Doesn't change any decision: it re-reads the rule engine's output (window
conditions + thresholds) and turns it into a farmer-readable checklist,
headline and friendly times, and turns chunk-ID citations into numbered sources.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from . import retrieval
from .rules import BEE_FORAGING_HOURS, MEASURABLE_RAIN_IN, SOME_RAIN_CHANCE_PCT

LEVEL_ORDER = {"SAFE": 0, "CAUTION": 1, "INSUFFICIENT_INFO": 2, "WAIT": 3}
VERDICT = {
    "SAFE": ("🟢", "Good to spray"),
    "CAUTION": ("🟡", "OK with care"),
    "WAIT": ("🔴", "Wait"),
    "INSUFFICIENT_INFO": ("⚪", "Can't tell yet"),
    "DECLINE": ("🟣", "Outside what I can help with"),
    "INFO": ("🔵", "Information"),
}
DOT = {"SAFE": "🟢", "CAUTION": "🟡", "WAIT": "🔴", "INSUFFICIENT_INFO": "⚪"}


# ---------------- times ----------------
def _dt(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def _hour(d: datetime) -> str:
    h = d.hour % 12 or 12
    return f"{h} {'AM' if d.hour < 12 else 'PM'}"


def day_word(d: datetime, now: datetime) -> str:
    delta = (d.date() - now.date()).days
    return {0: "Today", 1: "Tomorrow"}.get(delta, d.strftime("%a %b %-d"))


def nice_time(iso: str, now_iso: str) -> str:
    d, now = _dt(iso), _dt(now_iso)
    return f"{day_word(d, now)} {_hour(d)}"


def nice_window(start_iso: str, end_iso: str, now_iso: str) -> str:
    s, e, now = _dt(start_iso), _dt(end_iso), _dt(now_iso)
    if s.date() == e.date() or (e - s) <= timedelta(hours=12) and e.hour == 0:
        return f"{day_word(s, now)} {_hour(s)} – {_hour(e)}"
    return f"{day_word(s, now)} {_hour(s)} – {day_word(e, now)} {_hour(e)}"


# ---------------- sources ----------------
def source_title(chunk_id: str | None) -> str:
    if not chunk_id:
        return ""
    c = retrieval.get_chunk(chunk_id)
    if not c:
        return chunk_id
    title = re.sub(r"\s*[—-]\s*weather.*$", "", c["title"], flags=re.I)
    title = re.sub(r"\s*\((extension guidance|official label|label)\)\s*$", "", title, flags=re.I)
    kind = {"official_label": "product label", "extension_guidance": "extension guidance",
            "synthetic_test_fixture": "test document"}.get(c["source_type"], c["source_type"])
    return f"{title} ({kind})"


def _src(th: dict) -> str:
    kind = {"label": "label rule", "label_advisory": "label advice"}.get(th.get("origin"), "general guidance")
    return f"{kind} · {source_title(th.get('source'))}"


# ---------------- factor checklist ----------------
def factor_summary(res: dict, forecast: dict, bee_toxic: bool = False, near_pollinators: bool = False) -> list[dict]:
    """One row per weather factor: {icon, name, level, text, source, short}. `short` is the headline phrase."""
    th = res.get("thresholds_used") or {}
    hourly = res.get("hourly") or []
    conds = [h["conditions"] for h in hourly]
    rows = []

    def vals(key):
        return [c.get(key) for c in conds if c.get(key) is not None]

    def lvl_for(t):
        return "WAIT" if t and t.get("origin") == "label" else "CAUTION"

    # wind
    w = vals("wind_mph")
    if not w:
        rows.append(dict(icon="💨", name="Wind", level="INSUFFICIENT_INFO", text="No wind data in the forecast.",
                         source="", short="no wind data"))
    else:
        lo, hi = min(w), max(w)
        wmax, wmin = th.get("wind_max_mph"), th.get("wind_min_mph")
        if wmax and hi > wmax["value"]:
            rows.append(dict(icon="💨", name="Wind", level="WAIT", short="too windy",
                             text=f"Up to {hi:.0f} mph — above the {wmax['value']:g} mph limit. Spray will drift onto "
                                  f"neighbouring fields.", source=_src(wmax)))
        elif wmin and lo < wmin["value"]:
            rows.append(dict(icon="💨", name="Wind", level=lvl_for(wmin), short="air too calm",
                             text=f"Only {lo:.0f} mph — below {wmin['value']:g} mph. Very calm air can mean a "
                                  f"temperature inversion that carries fine spray far off-site.", source=_src(wmin)))
        else:
            rng = f"{lo:.0f}–{hi:.0f}" if round(lo) != round(hi) else f"{lo:.0f}"
            lim = f"{wmin['value']:g}–{wmax['value']:g} mph" if wmin and wmax else "the limit"
            rows.append(dict(icon="💨", name="Wind", level="SAFE", short="",
                             text=f"{rng} mph — within {lim}.", source=_src(wmax) if wmax else ""))
    # gusts
    g = vals("gust_mph")
    gmax = th.get("gust_max_mph")
    if g and gmax:
        if max(g) > gmax["value"]:
            rows.append(dict(icon="🌬️", name="Gusts", level="WAIT", short="gusty",
                             text=f"Gusts up to {max(g):.0f} mph (limit {gmax['value']:g} mph).", source=_src(gmax)))
        else:
            rows.append(dict(icon="🌬️", name="Gusts", level="SAFE", short="",
                             text=f"Gusts up to {max(g):.0f} mph — OK.", source=_src(gmax)))
    # rain during + after
    rows.append(_rain_row(res, forecast, th))
    # temperature
    t = vals("temp_f")
    if t:
        lo, hi = min(t), max(t)
        tmax, tmin = th.get("temp_max_f"), th.get("temp_min_f")
        if tmax and hi > tmax["value"]:
            rows.append(dict(icon="🌡️", name="Temperature", level=lvl_for(tmax), short="too hot",
                             text=f"Up to {hi:.0f}°F — above {tmax['value']:g}°F. Heat raises leaf-burn, evaporation and "
                                  f"vapour-drift risk.", source=_src(tmax)))
        elif tmin and lo < tmin["value"]:
            rows.append(dict(icon="🌡️", name="Temperature", level=lvl_for(tmin), short="too cold",
                             text=f"Down to {lo:.0f}°F — below {tmin['value']:g}°F; the product may not work well.",
                             source=_src(tmin)))
        else:
            rows.append(dict(icon="🌡️", name="Temperature", level="SAFE", short="",
                             text=f"{lo:.0f}–{hi:.0f}°F — OK.", source=_src(tmax) if tmax else ""))
    # humidity
    rh = vals("rh_pct")
    rmin = th.get("rh_min_pct")
    if not rh:
        rows.append(dict(icon="💧", name="Humidity", level="CAUTION", short="no humidity data",
                         text="The forecast has no humidity data — check at the field.", source=""))
    elif rmin and min(rh) < rmin["value"]:
        rows.append(dict(icon="💧", name="Humidity", level=lvl_for(rmin), short="air too dry",
                         text=f"Down to {min(rh):.0f}% — below {rmin['value']:g}%. Droplets evaporate and drift.",
                         source=_src(rmin)))
    else:
        rows.append(dict(icon="💧", name="Humidity", level="SAFE", short="",
                         text=f"{min(rh):.0f}–{max(rh):.0f}% — OK.", source=_src(rmin) if rmin else ""))
    # bees
    if bee_toxic:
        active = [h["time"] for h in hourly if _dt(h["time"]).hour in BEE_FORAGING_HOURS]
        if active:
            rows.append(dict(icon="🐝", name="Bees", level="WAIT" if near_pollinators else "CAUTION", short="bees active",
                             text="This product is toxic to bees and this is daytime foraging time. Spray early morning "
                                  "or evening, and never onto blooming plants bees are visiting.", source=""))
        else:
            rows.append(dict(icon="🐝", name="Bees", level="SAFE", short="",
                             text="Outside bee foraging hours — good for a bee-toxic product.", source=""))
    # product label
    if not res.get("product_known", True):
        rows.append(dict(icon="🏷️", name="Product label", level="INSUFFICIENT_INFO", short="product label unknown",
                         text="I don't have this product's label, so its own limits (rain-free time, temperature, "
                              "wind) weren't checked — only general guidance.", source=""))
    return rows


def _rain_row(res: dict, forecast: dict, th: dict) -> dict:
    by_time = {r["time"]: r for r in forecast.get("hourly", [])}
    rp = th.get("rain_prob_threshold_pct", {}).get("value", 40)
    rf = th.get("rain_free_hours")
    win = res.get("window") or {}
    during = [h["conditions"] for h in res.get("hourly") or []]
    worst = None
    for c in during:
        if (c.get("precip_in") or 0) >= MEASURABLE_RAIN_IN or (c.get("precip_prob_pct") or 0) >= rp:
            return dict(icon="🌧️", name="Rain", level="WAIT", short="rain while spraying",
                        text=f"Rain likely while you spray ({c.get('precip_prob_pct') or 0:.0f}% chance).", source="")
    if rf and win.get("end"):
        n = max(1, math.ceil(rf["value"]))
        hard = n if rf.get("origin") != "label_advisory" else 2
        end = _dt(win["end"])
        for i in range(n):
            t = (end + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M")
            row = by_time.get(t)
            if not row:
                continue
            pop, pin = row.get("precip_prob_pct") or 0, row.get("precip_in") or 0
            when = nice_time(t, forecast["now"])
            if pin >= MEASURABLE_RAIN_IN or pop >= rp:
                return dict(icon="🌧️", name="Rain", level="WAIT" if i < hard else "CAUTION", short="rain coming",
                            text=f"Rain likely around {when} ({pop:.0f}%) — the product needs {rf['value']:g} dry hours "
                                 f"after spraying to stay on the leaves.", source=_src(rf))
            if pop >= SOME_RAIN_CHANCE_PCT and worst is None:
                worst = dict(icon="🌧️", name="Rain", level="CAUTION", short="small rain chance",
                             text=f"{pop:.0f}% chance of rain around {when} — low, but not zero. Re-check the forecast "
                                  f"before mixing.", source=_src(rf))
    if worst:
        return worst
    hrs = f" or the {rf['value']:g} h after" if rf else ""
    return dict(icon="🌧️", name="Rain", level="SAFE", short="",
                text=f"Dry — no rain expected while spraying{hrs}.", source=_src(rf) if rf else "")


def headline(status: str, rows: list[dict]) -> tuple[str, str]:
    emoji, word = VERDICT.get(status, ("⚪", status))
    reasons = [r["short"] for r in sorted(rows, key=lambda r: -LEVEL_ORDER.get(r["level"], 0))
               if r["short"] and LEVEL_ORDER.get(r["level"], 0) >= 1][:2]
    return emoji, word + (" — " + " & ".join(reasons) if reasons and status != "SAFE" else "")


# ---------------- LLM answer formatting ----------------
_CHUNK_RE = re.compile(r"[a-z0-9_]+#[a-z0-9-]+")
_ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def format_answer(text: str, now_iso: str | None = None) -> tuple[str, list[dict]]:
    """Strip the DECISION line, turn chunk-ID citations into [1], [2] and return the numbered source list."""
    text = re.sub(r"\n?\s*DECISION:\s*\**\s*[A-Z_]+\**\s*$", "", (text or "").strip())
    known = {c["chunk_id"]: c for c in retrieval.load_chunks()}
    order: list[str] = []

    def num(cid):
        if cid not in order:
            order.append(cid)
        return order.index(cid) + 1

    def repl(m):
        cid = m.group(0)
        return f"[{num(cid)}]" if cid in known else cid
    text = _CHUNK_RE.sub(repl, text)
    # tidy bracket styles: [[1]] 【[1]】 ([1]) [[1], [2]] -> [1] [2]
    text = re.sub(r"[\[【(]\s*((?:\[\d+\][,;\s]*)+)\s*[\]】)]", lambda m: " ".join(re.findall(r"\[\d+\]", m.group(1))), text)
    text = re.sub(r"\s*\((?:label|general|label advisory|label requirement|general guidance)[^)]*\)\s*(?=\[\d+\])", " ", text)
    if now_iso:
        text = _ISO_RE.sub(lambda m: nice_time(m.group(0), now_iso), text)
    text = text.replace(" ", " ")
    sources = []
    for i, cid in enumerate(order, 1):
        c = known[cid]
        sources.append({"n": i, "title": source_title(cid), "heading": c["heading"], "url": c.get("source_url", ""),
                        "text": c["text"], "synthetic": c["source_type"] == "synthetic_test_fixture"})
    return text.strip(), sources
