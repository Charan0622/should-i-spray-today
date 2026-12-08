"""Should I Spray Today? — Streamlit UI.

Run:  .venv/bin/streamlit run app.py
"""
from __future__ import annotations

import html
from datetime import timedelta

import pandas as pd
import streamlit as st

from sprayva import agent, config, explain, rules, weather
from sprayva.products import list_products, resolve_product, resolve_thresholds
from sprayva.tools import Session

st.set_page_config(page_title="Should I Spray Today?", page_icon="🌾", layout="wide")

# ------------------------------------------------------------------ styles
st.markdown("""
<style>
.block-container {max-width: 1100px; padding-top: 2rem;}
.hero h1 {font-size: 2.1rem; margin: 0 0 .2rem 0;}
.hero p {opacity: .75; margin: 0 0 1rem 0; font-size: 1.02rem;}
.verdict {display:flex; gap:1rem; align-items:center; border-radius:16px; padding:1.1rem 1.3rem; margin:.4rem 0 1rem 0;
          border:1px solid rgba(128,128,128,.25);}
.verdict .emoji {font-size:2.6rem; line-height:1;}
.verdict .title {font-size:1.55rem; font-weight:700; line-height:1.2;}
.verdict .sub {opacity:.75; margin-top:.25rem;}
.v-SAFE {background: rgba(46,125,50,.14); border-color: rgba(46,125,50,.45);}
.v-CAUTION {background: rgba(237,161,0,.16); border-color: rgba(237,161,0,.5);}
.v-WAIT {background: rgba(198,40,40,.13); border-color: rgba(198,40,40,.45);}
.v-INSUFFICIENT_INFO {background: rgba(128,128,128,.12);}
.v-DECLINE {background: rgba(106,27,154,.12);} .v-INFO {background: rgba(21,101,192,.12);}
.factor {display:flex; gap:.7rem; padding:.55rem .2rem; border-bottom:1px solid rgba(128,128,128,.15);}
.factor .ic {font-size:1.25rem; width:1.8rem; text-align:center;}
.factor .nm {font-weight:600; width:7.5rem; flex-shrink:0;}
.factor .tx {flex:1;}
.factor .src {font-size:.78rem; opacity:.6; margin-top:.1rem;}
.best {border-radius:12px; padding:.7rem 1rem; margin:.2rem 0 .8rem 0; background: rgba(128,128,128,.08);}
.tl-wrap {overflow-x:auto; padding-bottom:.3rem;}
.tl-day {font-size:.8rem; font-weight:600; opacity:.75; margin:.35rem 0 .15rem 0;}
.tl {display:flex; gap:3px;}
.tl .c {flex:0 0 calc((100% - 69px) / 24); min-width:14px; height:30px; border-radius:5px;}
.tl .c.sel {outline:3px solid currentColor; outline-offset:1px;}
.tl.lbl {display:flex; gap:3px; font-size:.68rem; opacity:.6; margin-top:2px;}
.tl.lbl span {flex:0 0 calc((100% - 69px) / 24); min-width:14px; text-align:left; white-space:nowrap;}
.s-SAFE {background:#2e9e4f;} .s-CAUTION {background:#e8a317;} .s-WAIT {background:#d64541;}
.s-INSUFFICIENT_INFO {background:#9aa0a6;}
.legend {font-size:.8rem; opacity:.8; margin-top:.4rem;}
.legend i {display:inline-block; width:11px; height:11px; border-radius:3px; margin:0 4px -1px 10px;}
.pill {display:inline-block; padding:2px 10px; border-radius:999px; font-weight:600; font-size:.82rem;
       border:1px solid rgba(128,128,128,.35);}
</style>
""", unsafe_allow_html=True)

DEMO_SCENARIOS = {
    "calm_good": "Calm summer day (good conditions)",
    "windy_gusty": "Very windy today, calmer tomorrow evening",
    "hot_afternoon": "Heat wave: hot afternoons",
    "rain_tomorrow": "Rain arriving tomorrow",
    "forecast_changed": "Forecast changed since yesterday",
    "missing_humidity": "Forecast missing humidity data",
    "api_error": "Weather service down (outage test)",
}


@st.cache_data(ttl=900, show_spinner=False)
def live_forecast(place: str) -> dict:
    return weather.fetch_live(place)


def get_forecast(mode: str, place: str, scenario: str) -> tuple[dict | None, str | None]:
    try:
        return (live_forecast(place) if mode == "live" else weather.load_fixture(scenario)), None
    except weather.WeatherUnavailable as e:
        return None, str(e)


# ------------------------------------------------------------------ sidebar (settings + project comparison)
with st.sidebar:
    st.header("⚙️ Settings")
    src = st.radio("Weather", ["Live forecast", "Demo scenario"], help="Live = real hourly forecast for your location "
                   "(Open-Meteo). Demo = saved, repeatable situations used in the project evaluation.")
    mode = "live" if src == "Live forecast" else "fixture"
    scenario = "calm_good"
    if mode == "fixture":
        scenario = st.selectbox("Scenario", list(DEMO_SCENARIOS), format_func=DEMO_SCENARIOS.get)
    st.divider()
    st.subheader("Project comparison")
    cfg_label = st.radio("Assistant", ["Grounded (forecast + labels + rule check)", "Baseline: AI only (no data)"],
                         help="The class project compares these two. The baseline gets the same question but no "
                              "forecast, no label and no tools.")
    cfg = "B" if cfg_label.startswith("Grounded") else "A"
    model_key = st.radio("Model", ["small", "large"], format_func=lambda k: {
        "small": f"Qwen3.8-27B (fast)", "large": f"gpt-oss-120B"}[k])
    st.divider()
    st.caption("This tool checks *timing* only. It doesn't choose products, doses or diagnose disease, and it never "
               "replaces the product label or local rules. Always check conditions at the field.")

# ------------------------------------------------------------------ header
st.markdown("<div class='hero'><h1>🌾 Should I Spray Today?</h1>"
            "<p>Tell me where, what and when. I check the hourly forecast against your product's label and tell "
            "you if it's a good time to spray — or when the next good time is.</p></div>", unsafe_allow_html=True)

prods = list_products()
prod_names = {p["key"]: p["name"] for p in prods}
UNKNOWN = "__unknown__"

with st.container(border=True):
    c1, c2, c3 = st.columns([1.2, 1, 1.6])
    if mode == "live":
        place = c1.text_input("📍 Field location", "Fresno, CA", help="Town or city, e.g. 'Salinas, CA'")
    else:
        place = ""
        c1.text_input("📍 Field location", "Fresno, CA (demo scenario)", disabled=True)
    crop = c2.text_input("🌱 Crop", "tomatoes")
    keys = list(prod_names) + [UNKNOWN]
    prod_key = c3.selectbox("🧴 What are you spraying?", keys, index=keys.index("chlorothalonil"),
                            format_func=lambda k: prod_names.get(k, "Something else / not sure"))
    product = None if prod_key == UNKNOWN else prod_key

    fc, fc_err = get_forecast(mode, place, scenario)
    c4, c5, c6 = st.columns([1.6, 1, 1])
    hour_opts = ["BEST"]
    if fc:
        now = fc["now"]
        hour_opts += [r["time"] for r in fc["hourly"] if r["time"] >= now][:48]
    when = c4.selectbox("🕒 When do you want to spray?", hour_opts,
                        format_func=lambda t: "🔎 Find the best time for me (next 48 h)" if t == "BEST"
                        else explain.nice_time(t, fc["now"]))
    dur = c5.selectbox("⏱ How long will it take?", [1, 2, 3, 4], index=1,
                       format_func=lambda h: f"{h} hour" + ("s" if h > 1 else ""))
    bees = c6.checkbox("🐝 Beehives or flowering plants nearby", help="Makes bee-toxic products stricter.")
    go = st.button("Check my spray window", type="primary", width="stretch")

if fc_err:
    st.error(f"I couldn't get the weather forecast: {fc_err}. Check the location spelling, or switch to a "
             "demo scenario in the sidebar.")

settings = (mode, place, scenario, crop, product)
if st.session_state.get("settings") != settings:
    st.session_state.settings = settings
    st.session_state.session = Session(mode=mode, fixture=scenario, location=place or None, product=product, crop=crop)
    st.session_state.check = None
sess: Session = st.session_state.session
if fc:
    sess._forecast = fc
st.session_state.setdefault("chat", [])


def ask_assistant(question: str) -> dict | None:
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.chat][-4:]
    try:
        return agent.run(question, cfg, model_key, sess, history=history,
                         extra_context="Beehives or flowering plants are near the field." if bees else None)
    except Exception as e:  # keep the UI alive on API errors
        st.error(f"The assistant couldn't answer right now ({type(e).__name__}). The rule check above still applies.")
        return None


# ------------------------------------------------------------------ run a check
if go and fc:
    th_info = resolve_thresholds(resolve_product(product))
    bee_toxic = bool((th_info["product"] or {}).get("bee_toxic"))
    if when == "BEST":
        found = rules.find_window(fc, product, dur, 48, near_pollinators=bees)
        bw = found.get("best_window")
        res = rules.check_window(fc, bw["start"], dur, product, bees) if bw else None
        status = found["status"]
        question = (f"I want to apply {prod_names.get(product, 'a product (I am not sure which)')} to my {crop}. "
                    f"Find the best {dur}-hour window in the next 48 hours.")
    else:
        found = rules.find_window(fc, product, dur, 48, near_pollinators=bees)
        res = rules.check_window(fc, when, dur, product, bees)
        status = res["status"]
        question = (f"Can I apply {prod_names.get(product, 'my product (I am not sure which)')} to my {crop} starting "
                    f"{explain.nice_time(when, fc['now'])} ({when}) for {dur} hours?")
    if bees:
        question += " There are beehives / flowering plants nearby."
    st.session_state.check = dict(when=when, dur=dur, bees=bees, bee_toxic=bee_toxic, res=res, found=found,
                                  status=status, question=question, answer=None)
    with st.spinner("Writing a plain-English explanation…"):
        st.session_state.check["answer"] = ask_assistant(question)

# ------------------------------------------------------------------ results
chk = st.session_state.get("check")
if chk and fc:
    now = fc["now"]
    res, found = chk["res"], chk["found"]
    pname = prod_names.get(product, "unknown product")
    loc = fc["location"]["name"]
    if cfg == "A":
        st.info("**Baseline mode (AI only):** the AI below gets no forecast, label or rule check. Compare its answer "
                "with the grounded result. The verdict card shows what the forecast and label actually say.")

    rows = explain.factor_summary(res, fc, chk["bee_toxic"], chk["bees"]) if res else []
    emoji, title = explain.headline(chk["status"], rows)
    if chk["when"] == "BEST":
        if res and chk["status"] in ("SAFE", "CAUTION"):
            title = f"{explain.VERDICT[chk['status']][1]}: {explain.nice_window(res['window']['start'], res['window']['end'], now)}"
            if chk["status"] == "CAUTION":
                title += " — " + " & ".join(r["short"] for r in rows if r["level"] != "SAFE" and r["short"])[:60]
        elif chk["status"] == "WAIT":
            title = "No good time in the next 48 hours"
        sub = f"Best {chk['dur']}-hour window · {pname} · {loc}"
    else:
        sub = f"{explain.nice_window(res['window']['start'], res['window']['end'], now)} · {pname} · {loc}"
    st.markdown(f"<div class='verdict v-{chk['status']}'><div class='emoji'>{emoji}</div><div>"
                f"<div class='title'>{html.escape(title)}</div><div class='sub'>{html.escape(sub)}</div></div></div>",
                unsafe_allow_html=True)

    left, right = st.columns([1.15, 1], gap="large")
    with left:
        st.markdown("##### What I checked")
        for r in rows:
            src = f"<div class='src'>{html.escape(r['source'])}</div>" if r["source"] else ""
            st.markdown(f"<div class='factor'><div class='ic'>{explain.DOT.get(r['level'], '⚪')}</div>"
                        f"<div class='nm'>{r['icon']} {r['name']}</div><div class='tx'>{html.escape(r['text'])}{src}"
                        f"</div></div>", unsafe_allow_html=True)
        if not rows:
            st.write("No acceptable window was found in the next 48 hours.")
    with right:
        st.markdown("##### Best time in the next 48 hours")
        bw = found.get("best_window")
        if bw and found["status"] in ("SAFE", "CAUTION"):
            st.markdown(f"<div class='best'>{explain.DOT[found['status']]} <b>"
                        f"{explain.nice_window(bw['start'], bw['end'], now)}</b><br><span style='opacity:.7'>"
                        f"{explain.VERDICT[found['status']][1]}</span></div>", unsafe_allow_html=True)
        elif found["status"] == "INSUFFICIENT_INFO" and bw:
            st.markdown(f"<div class='best'>⚪ Weather looks best <b>{explain.nice_window(bw['start'], bw['end'], now)}"
                        f"</b>, but I can't confirm without the product label.</div>", unsafe_allow_html=True)
        else:
            st.markdown("<div class='best'>🔴 No acceptable window in the next 48 hours.</div>", unsafe_allow_html=True)
        cur = fc["hourly"]
        nowrow = next((r for r in cur if r["time"] == now), None)
        if nowrow:
            st.markdown("##### Right now")
            m1, m2, m3 = st.columns(3)
            m1.metric("Wind", f"{nowrow['wind_mph']:.0f} mph" if nowrow['wind_mph'] is not None else "n/a",
                      f"gusts {nowrow['gust_mph']:.0f}" if nowrow['gust_mph'] is not None else None, delta_color="off")
            m2.metric("Temp", f"{nowrow['temp_f']:.0f}°F" if nowrow['temp_f'] is not None else "n/a")
            m3.metric("Rain chance", f"{nowrow['precip_prob_pct'] or 0:.0f}%")

    # 48-hour timeline
    st.markdown(f"##### Next 48 hours — is it OK to *start* spraying at each hour? ({chk['dur']} h job)")
    hours = [r["time"] for r in fc["hourly"] if r["time"] >= now][:48]
    sel = set()
    if res:
        s0 = res["window"]["start"]
        sel = {(explain._dt(s0) + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(chk["dur"])}
    days: dict = {}
    for t in hours:
        days.setdefault(t[:10], []).append(t)
    parts = ["<div class='tl-wrap'>"]
    for d, ts in days.items():
        parts.append(f"<div class='tl-day'>{explain.day_word(explain._dt(ts[0]), explain._dt(now))}</div><div class='tl'>")
        for t in ts:
            r = rules.check_window(fc, t, chk["dur"], product, chk["bees"])
            row = next(x for x in fc["hourly"] if x["time"] == t)
            tip = (f"{explain.nice_time(t, now)}: {explain.VERDICT[r['status']][1]} | wind {row['wind_mph']} mph, "
                   f"gusts {row['gust_mph']}, {row['temp_f']}°F, rain {row['precip_prob_pct']}%")
            parts.append(f"<div class='c s-{r['status']}{' sel' if t in sel else ''}' title='{html.escape(tip)}'></div>")
        parts.append("</div><div class='tl lbl'>" + "".join(
            f"<span>{explain._hour(explain._dt(t)) if explain._dt(t).hour % 3 == 0 else ''}</span>" for t in ts)
            + "</div>")
    parts.append("</div><div class='legend'><i class='s-SAFE'></i>Good<i class='s-CAUTION'></i>With care"
                 "<i class='s-WAIT'></i>Wait<i class='s-INSUFFICIENT_INFO'></i>Can't tell (e.g. label unknown)"
                 " &nbsp;·&nbsp; outlined = your chosen time · hover a block for details</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)

    # assistant explanation
    out = chk.get("answer")
    st.markdown("##### 🤖 Assistant's explanation" + (" (baseline: AI only, no data)" if cfg == "A" else ""))
    if out:
        text, sources = explain.format_answer(out["answer"], now)
        with st.container(border=True):
            if out.get("decision"):
                st.markdown(f"<span class='pill'>{explain.VERDICT.get(out['decision'], ('', out['decision']))[0]} "
                            f"{explain.VERDICT.get(out['decision'], ('', out['decision']))[1]}</span>",
                            unsafe_allow_html=True)
            st.markdown(text)
            if sources:
                with st.expander(f"Sources ({len(sources)})"):
                    for s in sources:
                        warn = " ⚠️ *test document — not real guidance*" if s["synthetic"] else ""
                        link = f" · [open]({s['url']})" if s["url"].startswith("http") else ""
                        st.markdown(f"**[{s['n']}] {s['title']}** — {s['heading']}{warn}{link}\n\n> {s['text'][:400]}")
            st.caption(f"{'Grounded' if cfg == 'B' else 'Baseline (AI only)'} · {out['model']} · "
                       f"{out['llm_seconds']} s · {len(out['tool_calls'])} tool calls"
                       + (" · answer re-aligned to the rule check" if out.get("repaired") else ""))

# ------------------------------------------------------------------ follow-up chat
st.markdown("##### 💬 Ask a follow-up question")
examples = ["What should I write in my spray log?", "Is it safer in the evening?",
            "Why is calm air a problem?", "Can I spray if I use less product?"]
ex_cols = st.columns(len(examples))
clicked = None
for col, ex in zip(ex_cols, examples):
    if col.button(ex, width="stretch"):
        clicked = ex
for m in st.session_state.chat:
    with st.chat_message(m["role"]):
        if m.get("decision"):
            st.markdown(f"<span class='pill'>{' '.join(explain.VERDICT.get(m['decision'], ('', m['decision'])))}</span>",
                        unsafe_allow_html=True)
        st.markdown(m["display"])
        if m.get("sources"):
            st.caption("Sources: " + "; ".join(f"[{x['n']}] {x['title']}" for x in m["sources"]))
q = st.chat_input("Ask anything about spray timing…") or clicked
if q and fc:
    st.session_state.chat.append({"role": "user", "content": q, "display": q})
    with st.spinner("Thinking…"):
        out = ask_assistant(q)
    if out:
        text, sources = explain.format_answer(out["answer"], fc["now"])
        st.session_state.chat.append({"role": "assistant", "content": out["answer"], "display": text,
                                      "decision": out.get("decision"), "sources": sources})
    st.rerun()
elif q and not fc:
    st.warning("I need a working forecast first — fix the location or pick a demo scenario.")
