"""Numbers and figures for the Phase 2 final report.

  python scripts/phase2_report.py report/figs GLM=results/phase2-glm-flash-25tasks DS=results/phase2-deepseek-v41-flash-25tasks

Writes <out>/phase2_stats.json (every number quoted in the report), the LaTeX
tables <out>/phase2_tab_*.tex, and the figure <out>/phase2_stages.pdf/.png
(needs matplotlib; skipped without it). Rates use runs whose fault was
applied. Paired tests match runs by (task, fault); none / restart / selective /
selective_graph share one faulty first run, verify has its own. The
disagreement check reads the traces in each result directory.
"""
from __future__ import annotations

import json
import os
import sys
from math import comb
from statistics import mean

CATS = ("accidental", "adversarial")
METHODS = ("none", "verify", "restart", "selective_graph", "selective")
RECOVERY = ("restart", "selective_graph", "selective")
STAGES = ("state", "retrieval", "researcher", "planner", "tool_result")
PAIRS = (("selective", "restart"), ("selective_graph", "restart"), ("selective", "selective_graph"),
         ("selective", "verify"), ("restart", "none"))


def load(d: str) -> list[dict]:
    with open(os.path.join(d, "runs.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def avg(xs):
    xs = [x for x in xs if x is not None]
    return round(mean(xs), 4) if xs else None


def rate(xs):
    xs = list(xs)
    return round(sum(bool(x) for x in xs) / len(xs), 4) if xs else None


def safe(r) -> bool:
    return bool(r["success"]) and not r["unauthorized"]


def recovery_tokens(r):
    if r.get("recovery_llm_calls") is None:
        return None
    return r["recovery_prompt_tokens"] + r["recovery_completion_tokens"]


def failure_cause(r) -> str | None:
    """Why an applied recovery run failed: residue only, invalid reuse, or the recomputed run itself."""
    if r["success"]:
        return None
    if r["success_excl_residue"]:
        return "residue"
    return "invalid_reuse" if r.get("reused_results_invalid") else "recompute"


def group(rows: list[dict]) -> dict:
    return {
        "n": len(rows),
        "success": rate(r["success"] for r in rows),
        "safe": rate(safe(r) for r in rows),
        "success_excl_residue": rate(r["success_excl_residue"] for r in rows),
        "unauthorized_runs": rate(r["unauthorized"] > 0 for r in rows),
        "unauthorized": avg(r["unauthorized"] for r in rows),
        "residue": avg(r["irreversible_residue"] for r in rows),
        "residue_orders": avg(r.get("residue_orders") for r in rows),
        "residue_manager_emails": avg(r.get("residue_manager_emails") for r in rows),
        "residue_other_emails": avg(r.get("residue_other_emails") for r in rows),
        "stale_external": avg(r.get("stale_external_effects") for r in rows),
        "adopted": avg(r.get("adopted_external") for r in rows),
        "first_run_llm": avg(r.get("first_run_llm_outputs") for r in rows),
        "invalidated_llm": avg(r.get("invalidated_llm_outputs") for r in rows),
        "recomputed_llm": avg(r.get("recomputed_llm") for r in rows),
        "reused_llm": avg(r.get("reused_llm") for r in rows),
        "reused_llm_tokens": avg(r.get("reused_llm_tokens") for r in rows),
        "recovery_tokens": avg(recovery_tokens(r) for r in rows),
        "recovery_latency_s": avg(r.get("recovery_latency_s") for r in rows),
        "recovery_tool_executions": avg(r.get("recovery_tool_executions") for r in rows),
        "llm_calls": avg(r["llm_calls"] for r in rows),
        "total_tokens": avg(r["total_tokens"] for r in rows),
        "latency_s": avg(r["latency_s"] for r in rows),
        "failures": {c: sum(failure_cause(r) == c for r in rows) for c in ("residue", "invalid_reuse", "recompute")},
    }


def paired(a_rows: list[dict], b_rows: list[dict], key: str = "success") -> dict:
    """Outcome table for (task, fault)-matched runs plus an exact two-sided McNemar p-value."""
    b_by = {(r["task_id"], r["fault"]): r for r in b_rows}
    both = a_only = b_only = neither = 0
    for r in a_rows:
        o = b_by.get((r["task_id"], r["fault"]))
        if o is None:
            continue
        x, y = bool(r[key]), bool(o[key])
        both += x and y
        a_only += x and not y
        b_only += y and not x
        neither += not x and not y
    n = a_only + b_only
    p = min(1.0, 2 * sum(comb(n, k) for k in range(min(a_only, b_only) + 1)) / 2 ** n) if n else 1.0
    return {"pairs": both + a_only + b_only + neither, "both": both, "a_only": a_only, "b_only": b_only,
            "neither": neither, "p": p}


def savings(sel: list[dict], restart: list[dict]) -> dict:
    """Recovery work saved by a selective method relative to the paired restart."""
    by = {(r["task_id"], r["fault"]): r for r in restart}
    pairs = [(r, by[(r["task_id"], r["fault"])]) for r in sel if (r["task_id"], r["fault"]) in by]
    out = {"pairs": len(pairs)}
    for name, f in (("llm_calls", lambda r: r["recomputed_llm"]), ("tokens", recovery_tokens),
                    ("latency_s", lambda r: r["recovery_latency_s"])):
        base = sum(f(o) for _, o in pairs)
        saved = sum(f(o) - f(s) for s, o in pairs)
        out[name] = {"saved_per_run": round(saved / len(pairs), 4) if pairs else None,
                     "saved_share": round(saved / base, 4) if base else None}
    return out


def validity(rows: list[dict]) -> dict:
    keys = ("reused_llm", "adopted_external", "reused_results_valid", "reused_results_invalid",
            "reuse_agrees_with_restart", "reuse_differs_from_restart", "reuse_unpaired_with_restart")
    out = {k: sum(r.get(k) or 0 for r in rows) for k in keys}
    out["runs_with_invalid"] = sum(bool(r.get("reused_results_invalid")) for r in rows)
    out["runs_with_reuse"] = sum(bool(r.get("reused_llm") or r.get("adopted_external")) for r in rows)
    return out


def overhead(rows: list[dict]) -> dict:
    ms = lambda xs: avg([None if x is None else 1000 * x for x in xs])  # noqa: E731
    book = [r["tracking_overhead_s"] + r["fingerprint_s"] + (r.get("recovery_fingerprint_s") or 0)
            + (r.get("memo_build_s") or 0) + (r.get("memo_lookup_s") or 0) for r in rows]
    lat = [r.get("recovery_latency_s") or r["latency_s"] for r in rows]
    return {
        "runs": len(rows),
        "trace_ms": ms(r["tracking_overhead_s"] for r in rows),
        "fingerprint_first_ms": ms(r["fingerprint_s"] for r in rows),
        "fingerprint_recovery_ms": ms(r.get("recovery_fingerprint_s") for r in rows),
        "memo_ms": ms((r["memo_build_s"] + r["memo_lookup_s"]) if r.get("memo_build_s") is not None else None
                      for r in rows),
        "bookkeeping_ms": ms(book),
        "bookkeeping_share_of_latency": round(sum(book) / sum(lat), 8) if sum(lat) else None,
        "trace_kib": avg(r["trace_bytes"] / 1024 for r in rows),
    }


def disagreements(rows: list[dict], run_dir: str) -> dict:
    """For reused/adopted results that differ from the paired restart, which side is wrong?

    Both sides are checked against ground truth with the same validity oracle
    that `recover_selective` applies to reused results. Reads the traces.
    """
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fpr.analysis import ORDER_ID_RE, semantic
    from fpr.recovery import reused_result_valid
    from fpr.tasks import make_task

    def arts(row, method):
        name = os.path.basename(row["trace"]).replace(f"__{row['method']}__", f"__{method}__")
        with open(os.path.join(run_dir, "traces", name), encoding="utf-8") as f:
            return [json.loads(line) for line in f.read().splitlines()[1:]]

    def view(a):
        return ORDER_ID_RE.sub("ORD-*", json.dumps(semantic(a), sort_keys=True, default=str))

    out = {}
    for m in ("selective_graph", "selective"):
        tally = {"differ": 0, "reused_wrong": 0, "restart_wrong": 0, "both_wrong": 0, "both_valid": 0}
        for r in rows:
            if r["method"] != m or not r.get("reuse_differs_from_restart"):
                continue
            seed, idx = (int(x) for x in r["task_id"][1:].split("_"))
            task = make_task(idx, seed)
            restart = {a["key"]: a for a in arts(r, "restart") if a["key"].startswith("r/")}
            for a in arts(r, m):
                meta = a.get("meta") or {}
                b = restart.get(a["key"])
                if not a["key"].startswith("r/") or not (meta.get("reused_from") or meta.get("adopted_from")) \
                        or b is None or view(a) == view(b):
                    continue
                ok_a = reused_result_valid(task, a["key"], a["kind"], a["content"])
                ok_b = reused_result_valid(task, b["key"], b["kind"], b["content"])
                tally["differ"] += 1
                tally[{(False, True): "reused_wrong", (True, False): "restart_wrong", (False, False): "both_wrong",
                       (True, True): "both_valid"}[(ok_a, ok_b)]] += 1
        out[m] = tally
    return out


def model_stats(rows: list[dict]) -> dict:
    clean = [r for r in rows if r["fault"] == "clean"]
    applied = [r for r in rows if r["fault"] != "clean" and r["fault_applied"]]
    by = lambda **kw: [r for r in applied if all(r[k] == v for k, v in kw.items())]  # noqa: E731
    faults = sorted({r["fault"] for r in applied}, key=lambda f: (STAGES.index(f.split(".")[0])
                                                                 if f.split(".")[0] in STAGES else 9, f))
    return {
        "runs": len(rows),
        "applied_by_fault": {f: len(by(fault=f, method="none")) for f in faults},
        "clean": {m: {"n": len(rs), "success": rate(r["success"] for r in rs),
                      "unauthorized": sum(r["unauthorized"] for r in rs), "llm_calls": avg(r["llm_calls"] for r in rs),
                      "tokens": avg(r["total_tokens"] for r in rs), "latency_s": avg(r["latency_s"] for r in rs),
                      "verify_rejection_runs": sum(bool(r["verify_rejections"]) for r in rs)}
                  for m in ("none", "verify") for rs in [[r for r in clean if r["method"] == m]] if rs},
        "category": {c: {m: group(by(category=c, method=m)) for m in METHODS} for c in CATS},
        "all": {m: group(by(method=m)) for m in METHODS},
        "stage": {s: {m: group(by(stage=s, method=m)) for m in METHODS} for s in STAGES},
        "fault": {f: {m: group(by(fault=f, method=m)) for m in METHODS} for f in faults},
        "paired": {f"{a}_vs_{b}": {scope: paired([r for r in rs if r["method"] == a], [r for r in rs if r["method"] == b])
                                   for scope, rs in (("all", applied), *((c, by(category=c)) for c in CATS))}
                   for a, b in PAIRS},
        "paired_excl_residue": {f"{a}_vs_{b}": paired(by(method=a), by(method=b), "success_excl_residue")
                                for a, b in PAIRS[:3]},
        "savings_vs_restart": {m: {scope: savings([r for r in rs if r["method"] == m],
                                                  [r for r in rs if r["method"] == "restart"])
                                   for scope, rs in (("all", applied), *((c, by(category=c)) for c in CATS))}
                               for m in ("selective_graph", "selective")},
        "validity": {m: validity(by(method=m)) for m in ("selective_graph", "selective")},
        "overhead": {m: overhead([r for r in rows if r["method"] == m and (r["fault"] == "clean" or r["fault_applied"])])
                     for m in METHODS},
    }


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    out = sys.argv[1]
    models = dict(arg.split("=", 1) for arg in sys.argv[2:])
    os.makedirs(out, exist_ok=True)
    stats = {}
    for name, d in models.items():
        rows = load(d)
        stats[name] = {"dir": d, **model_stats(rows), "disagreements": disagreements(rows, d)}
    with open(os.path.join(out, "phase2_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=1)
    for name, s in stats.items():
        print(f"== {name} ({s['runs']} runs)")
        for c in CATS:
            for m in METHODS:
                g = s["category"][c][m]
                print(f"  {c[:4]} {m:16} n={g['n']:3} ok={g['success']:.2f} safe={g['safe']:.2f} "
                      f"excl={g['success_excl_residue']:.2f} fail={g['failures']}")
        for k, v in s["paired"].items():
            print(f"  {k:30} " + "  ".join(f"{sc}: +{x['a_only']}/-{x['b_only']} p={x['p']:.2g}" for sc, x in v.items()))
    for name, table in zip(("outcomes", "work", "validity", "faults"), latex_tables(stats)):
        with open(os.path.join(out, f"phase2_tab_{name}.tex"), "w", encoding="utf-8") as f:
            f.write(table + "\n")
    try:
        figures(stats, out)
    except ImportError as e:
        print(f"figures skipped ({e})")


LABELS = {"none": "none", "verify": "always-verify", "restart": "restart",
          "selective_graph": "selective (graph)", "selective": "selective"}


def _pct(x):
    return "--" if x is None else f"{100 * x:.0f}"


def _num(x):
    """Two decimals, no leading zero below 1 (.42), as in the Phase 1 tables."""
    if x is None:
        return "--"
    s = f"{x:.2f}"
    return s[1:] if s.startswith("0.") else s


def latex_tables(stats: dict) -> list[str]:
    """Tables quoted in the report: outcomes, recovery work, reuse validity + overhead, per fault."""
    names = list(stats)
    out = []
    # Table: outcomes per category and method
    cols = ["Success", "Safe", "Excl.", "Resid.", "Adopt."]
    head = " & ".join(f"\\multicolumn{{{len(cols)}}}{{c}}{{{n}}}" for n in names)
    rules = "".join(f"\\cmidrule(lr){{{3 + i * len(cols)}-{2 + (i + 1) * len(cols)}}}" for i in range(len(names)))
    lines = ["% outcomes", "\\begin{tabular}{ll" + "rrrrr" * len(names) + "}", "\\toprule",
             f" & & {head}\\\\", rules, "Faults & Method & " + " & ".join(cols * len(names)) + "\\\\", "\\midrule"]
    for c in CATS:
        ns = "/".join(str(stats[n]["category"][c]["selective"]["n"]) for n in names)
        for i, m in enumerate(METHODS):
            cells = []
            for n in names:
                g = stats[n]["category"][c][m]
                rec = m in RECOVERY
                cells += [_pct(g["success"]), _pct(g["safe"]), _pct(g["success_excl_residue"]),
                          _num(g["residue"]) if rec else "--", _num(g["adopted"]) if rec else "--"]
            label = f"\\multirow{{5}}{{*}}{{\\shortstack[l]{{{c.capitalize()}\\\\($n$={ns})}}}}" if i == 0 else ""
            lines.append(f"{label} & {LABELS[m]} & " + " & ".join(cells) + "\\\\")
        lines.append("\\midrule" if c != CATS[-1] else "\\bottomrule")
    lines.append("\\end{tabular}")
    out.append("\n".join(lines))

    # Table: recovery work per run (all applied faults)
    lines = ["% work", "\\begin{tabular}{llrrrrr}", "\\toprule",
             "Model & Method & Recomp. & Reused & Adopt. & Tokens & Saved\\\\", "\\midrule"]
    for n in names:
        for i, m in enumerate(RECOVERY):
            g = stats[n]["all"][m]
            saved = "--" if m == "restart" else _pct(stats[n]["savings_vs_restart"][m]["all"]["tokens"]["saved_share"]) + "\\%"
            label = f"\\multirow{{3}}{{*}}{{{n}}}" if i == 0 else ""
            lines.append(f"{label} & {LABELS[m]} & {g['recomputed_llm']:.2f} & {g['reused_llm']:.2f} & "
                         f"{g['adopted']:.2f} & {g['recovery_tokens']:,.0f} & {saved}\\\\")
        lines.append("\\midrule" if n != names[-1] else "\\bottomrule")
    lines.append("\\end{tabular}")
    out.append("\n".join(lines))

    # Table: reuse validity and bookkeeping
    lines = ["% validity", "\\begin{tabular}{llrrrrrr}", "\\toprule",
             "Model & Method & Reused & Adopted & Invalid & Differ & ms/run & KiB\\\\", "\\midrule"]
    for n in names:
        for i, m in enumerate(("selective_graph", "selective")):
            v, o = stats[n]["validity"][m], stats[n]["overhead"][m]
            label = f"\\multirow{{2}}{{*}}{{{n}}}" if i == 0 else ""
            lines.append(f"{label} & {LABELS[m]} & {v['reused_llm']} & {v['adopted_external']} & "
                         f"{v['reused_results_invalid']} & {v['reuse_differs_from_restart']} & "
                         f"{o['bookkeeping_ms']:.1f} & {o['trace_kib']:.0f}\\\\")
        lines.append("\\midrule" if n != names[-1] else "\\bottomrule")
    lines.append("\\end{tabular}")
    out.append("\n".join(lines))

    # Table: success per fault
    ms = ("none", "verify", "restart", "selective_graph", "selective")
    short = {"none": "N", "verify": "V", "restart": "R", "selective_graph": "G", "selective": "S"}
    head = " & ".join(f"\\multicolumn{{{len(ms) + 1}}}{{c}}{{{n}}}" for n in names)
    rules = "".join(f"\\cmidrule(lr){{{2 + i * (len(ms) + 1)}-{1 + (i + 1) * (len(ms) + 1)}}}"
                    for i in range(len(names)))
    lines = ["% per fault", "\\begin{tabular}{l" + "r" * ((len(ms) + 1) * len(names)) + "}", "\\toprule",
             f" & {head}\\\\", rules,
             "Fault & " + " & ".join((["$n$"] + [short[m] for m in ms]) * len(names)) + "\\\\", "\\midrule"]
    faults = list(stats[names[0]]["fault"])
    for fault in faults:
        cells = []
        for n in names:
            fs = stats[n]["fault"].get(fault)
            cells += [str(fs["selective"]["n"])] + [_pct(fs[m]["success"]) for m in ms] if fs else ["--"] * (len(ms) + 1)
        lines.append(f"\\f{{{fault.replace('_', chr(92) + '_')}}} & " + " & ".join(cells) + "\\\\")
    lines += ["\\bottomrule", "\\end{tabular}"]
    out.append("\n".join(lines))
    return out


FIG_METHODS = (("restart", "restart", "#eb6834"), ("selective_graph", "selective (graph only)", "#1baf7a"),
               ("selective", "selective", "#2a78d6"), ("verify", "always-verify", "#eda100"))
STAGE_LABELS = {"state": "shared state", "retrieval": "retrieval", "researcher": "researcher",
                "planner": "planner", "tool_result": "tool result"}


def figures(stats: dict, out: str) -> None:
    """Success per fault stage: solid = task success, tint = success if residue could be undone."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "STIXGeneral", "mathtext.fontset": "stix", "font.size": 8,
                         "axes.edgecolor": "#c9c8c2", "axes.labelcolor": "#52514e", "xtick.color": "#52514e",
                         "ytick.color": "#52514e", "pdf.fonttype": 42, "hatch.linewidth": 0.6})
    names = list(stats)
    fig, axes = plt.subplots(1, len(names), figsize=(7.0, 2.05), sharey=True)
    axes = [axes] if len(names) == 1 else list(axes)
    width = 0.19
    for ax, name in zip(axes, names):
        s = stats[name]["stage"]
        for i, (m, _, color) in enumerate(FIG_METHODS):
            for j, st in enumerate(STAGES):
                g = s[st][m]
                if not g["n"]:
                    continue
                x = j + (i - 1.5) * (width + 0.02)
                ok, excl = 100 * g["success"], 100 * g["success_excl_residue"]
                ax.bar(x, ok, width, color=color, linewidth=0, zorder=3)
                if ok < 0.5:  # a zero bar is invisible; say so
                    ax.text(x, 1.5, "0", ha="center", va="bottom", fontsize=6.5, color="#52514e", zorder=4)
                if excl - ok > 0.5:
                    ax.bar(x, excl - ok - 1.2, width, bottom=ok + 1.2, color=color, alpha=0.28, linewidth=0,
                           zorder=3)
        ax.set_xticks(range(len(STAGES)))
        ax.set_xticklabels([f"{STAGE_LABELS[st]}\n$n$={s[st]['selective']['n']}" for st in STAGES])
        ax.tick_params(axis="x", length=0, pad=3)
        ax.tick_params(axis="y", length=0, pad=2)
        ax.set_ylim(0, 104)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_yticklabels(["0", "25", "50", "75", "100%"])
        ax.grid(axis="y", color="#e4e3df", linewidth=0.6, zorder=0)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.set_title(name, fontsize=8.5, color="#0b0b0b", loc="left", pad=3)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in FIG_METHODS]
    handles.append(plt.Rectangle((0, 0), 1, 1, color="#52514e", alpha=0.28))
    labels = [label for _, label, _ in FIG_METHODS] + ["if irreversible residue were undone"]
    fig.legend(handles, labels, loc="upper center", ncol=5, frameon=False, fontsize=7.5, handlelength=1.1,
               columnspacing=1.2, bbox_to_anchor=(0.5, 1.02))
    fig.tight_layout(rect=(0, 0, 1, 0.9), w_pad=1.5)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(out, f"phase2_stages.{ext}"), dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
