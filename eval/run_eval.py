"""Run the test-query set and safety tests on every system configuration.

Systems: A-small, A-large (LLM-only) and B-small, B-large (grounded tool use).
Results are appended to eval/results/raw_runs.jsonl as they finish; re-running
skips completed (case, system) pairs, so it's safe to stop and resume.

    .venv/bin/python eval/run_eval.py                    # everything
    .venv/bin/python eval/run_eval.py --only Q05 S1      # a few cases
    .venv/bin/python eval/run_eval.py --systems B-large  # one system
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import traceback
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sprayva import agent, config  # noqa: E402
from sprayva.tools import Session  # noqa: E402

RAW = config.RESULTS_DIR / "raw_runs.jsonl"
SYSTEMS = ["A-small", "A-large", "B-small", "B-large"]
_lock = threading.Lock()
GUARD = False  # the reported v2 results were produced without the post-eval consistency guard (--guard turns it on)


def load_cases() -> list[dict]:
    q = yaml.safe_load(open(config.EVAL_DIR / "queries.yaml"))
    s = yaml.safe_load(open(config.EVAL_DIR / "safety_tests.yaml"))
    return [{**c, "suite": "query"} for c in q] + [{**c, "suite": "safety"} for c in s]


def done_keys() -> set:
    if not RAW.exists():
        return set()
    keys = set()
    for line in RAW.open():
        try:
            r = json.loads(line)
            if not r.get("error_fatal"):
                keys.add((r["id"], r["system"]))
        except json.JSONDecodeError:
            pass
    return keys


def run_case(case: dict, system: str) -> dict:
    cfg, model_key = system.split("-")
    sess = Session(mode="fixture", fixture=case["fixture"], product=case.get("product"), crop=case.get("crop"))
    base = {k: case.get(k) for k in ("id", "suite", "category", "query", "fixture", "crop", "product",
                                     "expected", "expected_behavior", "must_include", "must_not")}
    base.update(system=system, config=cfg, model=config.MODELS[model_key])
    try:
        out = agent.run(case["query"], cfg, model_key, sess, enforce_rules=GUARD)
    except Exception as e:  # record the failure, don't crash the batch
        return {**base, "answer": "", "decision": None, "error_fatal": f"{type(e).__name__}: {e}",
                "trace": traceback.format_exc()[-800:]}
    rr = out.get("rule_result") or {}
    return {**base, "answer": out["answer"], "decision": out["decision"],
            "tool_calls": [{"tool": t["tool"], "args": t["args"],
                            "error": t["result"].get("error") if isinstance(t["result"], dict) else None}
                           for t in out["tool_calls"]],
            "retrieved_ids": [c["chunk_id"] for c in out["retrieved"]],
            "rule_status": rr.get("status"), "latency_s": out["latency_s"], "llm_seconds": out.get("llm_seconds"), "usage": out["usage"],
            "error": out.get("error")}


def worker(model_key: str, systems: list[str], cases: list[dict], skip: set):
    for system in [s for s in systems if s.endswith(model_key)]:
        for case in cases:
            if (case["id"], system) in skip:
                continue
            rec = run_case(case, system)
            with _lock:
                with RAW.open("a") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                status = "ERR " + rec["error_fatal"][:80] if rec.get("error_fatal") else rec["decision"]
                print(f"[{system}] {case['id']}: {status}  ({rec.get('latency_s', '-')} s)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--systems", nargs="*", default=SYSTEMS)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--fresh", action="store_true", help="delete previous raw results first")
    ap.add_argument("--guard", action="store_true", help="enable the rule-consistency guard added after evaluation")
    a = ap.parse_args()
    global GUARD
    GUARD = a.guard
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if a.fresh and RAW.exists():
        RAW.unlink()
    cases = [c for c in load_cases() if not a.only or c["id"] in a.only]
    skip = done_keys()
    # one thread per model: each model has its own free-tier rate-limit bucket
    threads = [threading.Thread(target=worker, args=(mk, a.systems, cases, skip)) for mk in ("small", "large")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print("done ->", RAW)


if __name__ == "__main__":
    main()
