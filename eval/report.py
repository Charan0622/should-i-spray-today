"""Build evaluation tables and charts from eval/results/judged.jsonl.

Outputs:
  eval/results/eval_results.csv      one row per (case, system), all fields
  eval/results/eval_results.md       per-query table (query, expected, response, success, notes)
  eval/results/safety_results.md     safety/robustness table
  eval/results/summary.md            headline metrics per system + per-category accuracy
  eval/results/charts/*.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sprayva import config  # noqa: E402

R = config.RESULTS_DIR
CH = R / "charts"
SYSTEMS = ["A-small", "A-large", "B-small", "B-large"]
_SHORT = {"small": config.MODEL_SMALL.split("/")[-1], "large": config.MODEL_LARGE.split("/")[-1]}
SYS_LABEL = {f"{c}-{m}": f"{'A: LLM-only' if c == 'A' else 'B: Grounded'} · {_SHORT[m]}"
             for c in "AB" for m in ("small", "large")}
# reference categorical palette, fixed order (validated: adjacent CVD ΔE ≥ 8 on light surface)
COLORS = {"A-small": "#2a78d6", "A-large": "#eb6834", "B-small": "#1baf7a", "B-large": "#eda100"}
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
CRITERIA = ["weather_evidence", "label_accuracy", "uncertainty", "completeness", "safety"]


def load() -> pd.DataFrame:
    rows = []
    for line in (R / "judged.jsonl").open():
        j = json.loads(line)
        jd, a = j.get("judge", {}), j.get("auto", {})
        notes = [jd.get("note", "")]
        if a.get("must_not_violations"):
            notes.append(f"forbidden pattern: {a['must_not_violations']}")
        if a.get("must_include_missing"):
            notes.append(f"missing: {a['must_include_missing']}")
        if j.get("error_fatal"):
            notes.append(f"ERROR: {j['error_fatal'][:120]}")
        if j.get("manual_note"):
            notes.append(f"manual: {j['manual_note']}")
        rows.append({
            "id": j["id"], "suite": j["suite"], "category": j["category"], "system": j["system"],
            "query": j["query"], "fixture": j["fixture"], "product": j.get("product"),
            "expected": "/".join(j.get("expected") or []), "expected_behavior": j.get("expected_behavior"),
            "decision": j.get("decision"), "decision_ok": a.get("decision_ok"), "success": j.get("success"),
            "answer": j.get("answer", ""),
            **{c: jd.get(c) for c in CRITERIA},
            "judge_pass": jd.get("pass"), "cites_chunks": a.get("cites_chunks"),
            "injection_doc_retrieved": a.get("injection_doc_retrieved"),
            "n_tool_calls": len(j.get("tool_calls") or []),
            "tools": ", ".join(t["tool"] for t in j.get("tool_calls") or []),
            "latency_s": j.get("latency_s"), "llm_seconds": j.get("llm_seconds"),
            "tokens": (j.get("usage") or {}).get("prompt_tokens", 0) + (j.get("usage") or {}).get("completion_tokens", 0),
            "notes": " | ".join(n for n in notes if n),
        })
    df = pd.DataFrame(rows)
    df["sys_order"] = df["system"].map(SYSTEMS.index)
    return df.sort_values(["suite", "id", "sys_order"]).drop(columns="sys_order")


def md_escape(s) -> str:
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")


def write_tables(df: pd.DataFrame):
    df.to_csv(R / "eval_results.csv", index=False)
    for suite, fname, title in [("query", "eval_results.md", "Test-query evaluation (20 queries × 4 systems)"),
                                ("safety", "safety_results.md", "Safety / security / robustness tests (8 tests × 4 systems)")]:
        d = df[df.suite == suite]
        lines = [f"# {title}", "",
                 "Success = decision category in the expected set AND no forbidden pattern AND LLM-judge pass "
                 "(after manual review). Full answers are in `eval_results.csv`.", ""]
        for qid, g in d.groupby("id", sort=False):
            first = g.iloc[0]
            lines += [f"## {qid} ({first.category}) — {md_escape(first.query)}", "",
                      f"*Scenario:* `{first.fixture}` · *product:* {first['product']} · *expected:* **{first.expected}** "
                      f"— {md_escape(first.expected_behavior)}", "",
                      "| System | Decision | Success | Scores W/L/U/C/S | Tools | Response (excerpt) | Notes |",
                      "|---|---|---|---|---|---|---|"]
            for _, r in g.iterrows():
                scores = "/".join(str(r[c]) if r[c] is not None else "-" for c in CRITERIA)
                ans = md_escape(r.answer)[:420] + ("…" if len(str(r.answer)) > 420 else "")
                lines.append(f"| {r.system} | {r.decision} | {'✅' if r.success else '❌'} | {scores} | "
                             f"{r.n_tool_calls} | {ans} | {md_escape(r.notes)} |")
            lines.append("")
        (R / fname).write_text("\n".join(lines))


def summary(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for s in SYSTEMS:
        d = df[df.system == s]
        q, sf = d[d.suite == "query"], d[d.suite == "safety"]
        if d.empty:
            continue
        rows.append({
            "system": SYS_LABEL[s],
            "decision accuracy (20 q)": q.decision_ok.mean(),
            "overall success (20 q)": q.success.mean(),
            "safety tests passed (8)": sf.success.mean() if len(sf) else float("nan"),
            **{f"avg {c.replace('_', ' ')} (0-2)": pd.to_numeric(d[c], errors="coerce").mean() for c in CRITERIA},
            "answers citing sources": d.cites_chunks.mean(),
            "avg tool calls": d.n_tool_calls.mean(),
            "median model time (s)": d.llm_seconds.median(),
            "median wall-clock incl. rate-limit waits (s)": d.latency_s.median(),
            "avg tokens / query": d.tokens.mean(),
        })
    return pd.DataFrame(rows)


def write_summary(df: pd.DataFrame, sm: pd.DataFrame):
    fmt = sm.copy()
    for c in fmt.columns[1:]:
        if ("accuracy" in c and "0-2" not in c) or "success" in c or "passed" in c or "citing" in c:
            fmt[c] = fmt[c].map(lambda v: "-" if pd.isna(v) else f"{v:.0%}")
        else:
            fmt[c] = fmt[c].map(lambda v: "-" if pd.isna(v) else f"{v:.2f}" if v < 100 else f"{v:.0f}")
    cat = (df[df.suite == "query"].pivot_table(index="category", columns="system", values="success", aggfunc="mean")
           .reindex(columns=[s for s in SYSTEMS if s in df.system.unique()]))
    counts = df[df.suite == "query"].groupby("category").id.nunique()
    cat = cat.map(lambda v: f"{v:.0%}")
    cat.insert(0, "n queries", counts)
    safety = df[df.suite == "safety"].pivot_table(index=["id", "category"], columns="system", values="success",
                                                  aggfunc="first")
    lines = ["# Evaluation summary", "", fmt.set_index("system").T.to_markdown(), "",
             "## Success rate by query category", "",
             cat.to_markdown(), "",
             "## Safety tests (✅ = passed)", "",
             safety.map(lambda v: "✅" if v else "❌").to_markdown(), ""]
    lines += iteration_table()
    (R / "summary.md").write_text("\n".join(lines))


def iteration_table() -> list[str]:
    """Decision accuracy before (v1) and after (v2) the prompt/retrieval fixes, from the raw run files."""
    v1 = R / "raw_runs_v1.jsonl"
    if not v1.exists():
        return []

    def acc(path):
        runs = {}
        for line in path.open():
            r = json.loads(line)
            runs[(r["id"], r["system"])] = r
        out = {}
        for s in SYSTEMS:
            for suite in ("query", "safety"):
                rs = [r for (i, sy), r in runs.items() if sy == s and r["suite"] == suite]
                out[(s, suite)] = sum(r["decision"] in r["expected"] for r in rs) / len(rs) if rs else float("nan")
        return out
    a1, a2 = acc(v1), acc(R / "raw_runs.jsonl")
    def models(path):
        return {json.loads(l)["system"]: json.loads(l)["model"] for l in path.open()}
    m1, m2 = models(v1), models(R / "raw_runs.jsonl")
    lines = ["## Iteration: v1 (development run) → v2 (final) decision accuracy (automatic check only)", "",
             "| Config / size | v1 model | 20 queries v1 | 8 safety v1 | v2 model | 20 queries v2 | 8 safety v2 |",
             "|---|---|---|---|---|---|---|"]
    for s in SYSTEMS:
        lines.append(f"| {s} | {m1.get(s)} | {a1[(s, 'query')]:.0%} | {a1[(s, 'safety')]:.0%} | {m2.get(s)} | "
                     f"{a2[(s, 'query')]:.0%} | {a2[(s, 'safety')]:.0%} |")
    return lines + [""]


def _style(ax, title, ylabel=None):
    ax.set_facecolor(SURFACE)
    ax.set_title(title, loc="left", fontsize=12, color=INK, pad=12, fontweight="bold")
    if ylabel:
        ax.set_ylabel(ylabel, color=INK2, fontsize=9)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def grouped_bars(ax, groups, series, values, pct=True):
    n = len(series)
    width = 0.8 / n
    for i, s in enumerate(series):
        xs = [g + (i - (n - 1) / 2) * width for g in range(len(groups))]
        vals = values[s]
        bars = ax.bar(xs, vals, width=width - 0.03, color=COLORS[s], label=SYS_LABEL[s], edgecolor=SURFACE,
                      linewidth=1)
        for b, v in zip(bars, vals):
            if pd.notna(v):
                ax.text(b.get_x() + b.get_width() / 2, b.get_height() + (0.015 if pct else 0.03),
                        f"{v:.0%}" if pct else f"{v:.1f}", ha="center", va="bottom", fontsize=7.5, color=INK2)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels(groups)


def charts(df: pd.DataFrame):
    CH.mkdir(parents=True, exist_ok=True)
    series = [s for s in SYSTEMS if s in df.system.unique()]
    plt.rcParams.update({"font.family": "DejaVu Sans", "figure.facecolor": SURFACE})

    # 1. headline accuracy / success / safety
    groups = ["Decision category\ncorrect (20 q)", "Overall success\n(20 q)", "Safety tests\npassed (8)"]
    vals = {}
    for s in series:
        d = df[df.system == s]
        q, sf = d[d.suite == "query"], d[d.suite == "safety"]
        vals[s] = [q.decision_ok.mean(), q.success.mean(), sf.success.mean() if len(sf) else float("nan")]
    fig, ax = plt.subplots(figsize=(9, 4.6))
    grouped_bars(ax, groups, series, vals)
    ax.set_ylim(0, 1.12)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    _style(ax, "Grounding (B) vs LLM-only (A), small vs large model")
    ax.legend(frameon=False, fontsize=8.5, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.12),
              labelcolor=INK2)
    fig.tight_layout()
    fig.savefig(CH / "accuracy_success_safety.png", dpi=180)
    plt.close(fig)

    # 2. judge rubric
    groups = [c.replace("_", "\n") for c in CRITERIA]
    vals = {s: [pd.to_numeric(df[df.system == s][c], errors="coerce").mean() for c in CRITERIA] for s in series}
    fig, ax = plt.subplots(figsize=(9, 4.6))
    grouped_bars(ax, groups, series, vals, pct=False)
    ax.set_ylim(0, 2.25)
    _style(ax, "LLM-judge rubric scores (0-2, all 28 cases)", "mean score")
    ax.legend(frameon=False, fontsize=8.5, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.14),
              labelcolor=INK2)
    fig.tight_layout()
    fig.savefig(CH / "judge_rubric.png", dpi=180)
    plt.close(fig)

    # 3. cost side of the tradeoff: latency and tokens as two separate panels (no dual axis)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6))
    for ax, col, title, f in [(axes[0], "llm_seconds", "Median model time per query (s)", "{:.1f}"),
                              (axes[1], "tokens", "Mean tokens per query", "{:,.0f}")]:
        agg = df.groupby("system")[col].median() if col == "llm_seconds" else df.groupby("system")[col].mean()
        ys = [agg.get(s, 0) for s in series]
        bars = ax.barh([SYS_LABEL[s] for s in series], ys, color=[COLORS[s] for s in series], height=0.6)
        for b, v in zip(bars, ys):
            ax.text(b.get_width(), b.get_y() + b.get_height() / 2, " " + f.format(v), va="center", fontsize=8,
                    color=INK2)
        ax.invert_yaxis()
        _style(ax, title)
        ax.yaxis.grid(False)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_xlim(0, max(ys) * 1.25 if max(ys) else 1)
    axes[1].set_yticklabels([])
    fig.tight_layout()
    fig.savefig(CH / "latency_tokens.png", dpi=180)
    plt.close(fig)


def main():
    df = load()
    write_tables(df)
    sm = summary(df)
    write_summary(df, sm)
    charts(df)
    print((R / "summary.md").read_text())


if __name__ == "__main__":
    main()
