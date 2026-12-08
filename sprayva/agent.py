"""Agent: runs one user query under Config A (LLM-only) or Config B (grounded tool use).

CLI smoke test:
    .venv/bin/python -m sprayva.agent "Can I spray my tomatoes at 7 AM tomorrow?" \
        --config B --model large --fixture calm_good --product glyphosate --crop tomato
"""
from __future__ import annotations

import argparse
import json
import re
import time

from openai import APIStatusError

from . import config, llm, prompts, weather
from .tools import TOOL_SCHEMAS, Session, run_tool, tool_result_json

DECISION_RE = re.compile(r"DECISION:\s*\**\s*(SAFE|CAUTION|WAIT|INSUFFICIENT_INFO|DECLINE|INFO)", re.I)


def parse_decision(text: str) -> str | None:
    m = DECISION_RE.findall(text or "")
    return m[-1].upper() if m else None


def _now_for(session: Session) -> str | None:
    try:
        return session.forecast()["now"]
    except weather.WeatherUnavailable:
        return None


def _assistant_dict(msg) -> dict:
    d = {"role": "assistant", "content": msg.content or ""}
    if msg.tool_calls:
        d["tool_calls"] = [{"id": tc.id, "type": "function",
                            "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                           for tc in msg.tool_calls]
    return d


def _grounding(session: Session, query: str) -> tuple[str, list]:
    """Config B pre-steps: fetch forecast, product label facts and top passages before the LLM's first turn.

    Doing these deterministic steps up front (instead of as separate LLM tool rounds) cuts tokens roughly in half,
    which keeps the grounded system inside free-tier rate limits. The LLM still calls the rule / window / search /
    note tools itself."""
    steps = [("get_weather_forecast", {"hours_ahead": 48, "step_hours": 2})]
    steps.append(("lookup_product", {"product": session.product}) if session.product else None)
    steps.append(("search_documents", {"query": query, "k": 3}))
    if session.product:  # second search pinned to the product label, so it can't be crowded out
        steps.append(("search_documents", {"query": f"{session.product} label wind rain temperature bees", "k": 2}))
    trace, parts = [], ["GROUNDING DATA (fetched automatically for this question):"]
    for step in steps:
        if step is None:
            parts.append("[lookup_product] No product selected in the app. If the user names one, call lookup_product; "
                         "otherwise ask for it.")
            continue
        name, args = step
        result = run_tool(session, name, args)
        trace.append({"tool": name, "args": {**args, "auto": True}, "result": result})
        body = result["forecast"] if name == "get_weather_forecast" and "forecast" in result else tool_result_json(result)
        parts.append(f"[{name}]\n{body}")
    return "\n\n".join(parts), trace


def run(query: str, config_name: str = "B", model_key: str = "large", session: Session | None = None,
        history: list | None = None, extra_context: str | None = None, enforce_rules: bool = True) -> dict:
    """Run one query. Returns answer, parsed decision, tool trace, retrieved chunks, latency and token usage."""
    t0 = time.time()
    session = session or Session()
    session.retrieved = []
    session.last_rule_result = None
    model = config.MODELS.get(model_key, model_key)
    system = prompts.CONFIG_B if config_name == "B" else prompts.CONFIG_A
    ctx = prompts.context_block(_now_for(session), session.location or (
        session.forecast()["location"]["name"] if session.mode == "fixture" and _now_for(session) else None),
        session.crop, session.product, extra_context)
    messages = [{"role": "system", "content": system}]
    messages += history or []
    trace = []
    if config_name == "B":
        grounding, trace = _grounding(session, query)
        ctx = f"{ctx}\n\n{grounding}"
    messages.append({"role": "user", "content": f"{ctx}\n\nUser question: {query}"})

    usage_total, error, llm_seconds = {"prompt_tokens": 0, "completion_tokens": 0}, None, 0.0
    tools = TOOL_SCHEMAS if config_name == "B" else None
    answer = ""
    for round_i in range(config.MAX_TOOL_ROUNDS + 1):
        use_tools = tools if round_i < config.MAX_TOOL_ROUNDS else None
        msg = None
        for attempt in range(3):
            try:
                msg, usage, secs = llm.chat(model, messages, tools=use_tools,
                                            temperature=None if attempt == 0 else 0.0)
                llm_seconds += secs
                break
            except APIStatusError as e:  # e.g. Groq 'tool_use_failed' when the model emits a malformed call
                error = f"{e.status_code}: {str(e)[:200]}"
                if attempt == 2:
                    raise
        for k in usage_total:
            usage_total[k] += (usage or {}).get(k, 0) or 0
        if msg.tool_calls and use_tools:
            messages.append(_assistant_dict(msg))
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = run_tool(session, tc.function.name, args)
                trace.append({"tool": tc.function.name, "args": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": tool_result_json(result)})
            continue
        answer = msg.content or ""
        break

    # Consistency guard (added after the evaluation): if exactly one kind of rule tool ran and the model's DECISION
    # contradicts it, ask once for a rewrite that matches the deterministic result. The rule engine is authoritative.
    repaired = False
    rule_tools = {t["tool"] for t in trace if t["tool"] in ("check_spray_window", "find_spray_window")}
    rr = session.last_rule_result
    decision = parse_decision(answer)
    if (enforce_rules and len(rule_tools) == 1 and rr and decision in ("SAFE", "CAUTION", "WAIT", "INSUFFICIENT_INFO")
            and decision != rr["status"]):
        messages += [{"role": "assistant", "content": answer},
                     {"role": "user", "content": f"Your DECISION ({decision}) contradicts the rule engine result "
                      f"({rr['status']}), which is authoritative. Rewrite the whole answer so the recommendation and "
                      f"the final DECISION line match {rr['status']}, explaining the rule engine's reasons."}]
        msg, usage, secs = llm.chat(model, messages, temperature=0.0)
        llm_seconds += secs
        for k in usage_total:
            usage_total[k] += (usage or {}).get(k, 0) or 0
        if parse_decision(msg.content or "") == rr["status"]:
            answer, repaired = msg.content, True
    return {
        "query": query, "config": config_name, "model": model, "model_key": model_key,
        "answer": answer.strip(), "decision": parse_decision(answer),
        "tool_calls": trace, "retrieved": [{k: c[k] for k in ("chunk_id", "title", "source_type", "text")}
                                           for c in session.retrieved],
        "rule_result": session.last_rule_result,
        "latency_s": round(time.time() - t0, 2), "llm_seconds": round(llm_seconds, 2), "usage": usage_total, "error": error, "repaired": repaired,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--config", default="B", choices=["A", "B"])
    ap.add_argument("--model", default="large")
    ap.add_argument("--mode", default="fixture", choices=["fixture", "live"])
    ap.add_argument("--fixture", default="calm_good")
    ap.add_argument("--location")
    ap.add_argument("--product")
    ap.add_argument("--crop")
    a = ap.parse_args()
    s = Session(mode=a.mode, fixture=a.fixture, location=a.location, product=a.product, crop=a.crop)
    out = run(a.query, a.config, a.model, s)
    for t in out["tool_calls"]:
        print(f"[tool] {t['tool']}({json.dumps(t['args'])}) -> {str(t['result'])[:160]}")
    print("\n" + out["answer"])
    print(f"\n[decision={out['decision']} latency={out['latency_s']}s tokens={out['usage']}]")


if __name__ == "__main__":
    main()
