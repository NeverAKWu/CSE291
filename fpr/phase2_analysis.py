"""Phase 2 summary tables: recovery quality, recomputation, residue, reuse validity, overhead."""
from __future__ import annotations

from collections import defaultdict

from .analysis import _avg, _rate, _table

METHOD_ORDER = ("none", "verify", "restart", "selective_graph", "selective")
RECOVERY_METHODS = ("restart", "selective_graph", "selective")
STAGE_ORDER = ("state", "retrieval", "researcher", "planner", "tool_result")


def _safe(r) -> bool:
    return bool(r.get("success")) and not r.get("unauthorized")


def _recovery_tokens(r):
    if r.get("recovery_llm_calls") is None:
        return None
    return r.get("recovery_prompt_tokens", 0) + r.get("recovery_completion_tokens", 0)


def _methods(rows, allowed=METHOD_ORDER):
    present = {r["method"] for r in rows}
    return [m for m in allowed if m in present]


def _ms(xs):
    return _avg([None if x is None else 1000 * x for x in xs], "{:.2f}")


def summarize_phase2(rows: list[dict]) -> str:
    clean = [r for r in rows if r["fault"] == "clean"]
    faulty = [r for r in rows if r["fault"] != "clean"]
    parts = ["# Phase 2 results: selective recovery\n",
             "Recovery receives the identity of the faulty result from an oracle (detection is out of "
             "scope). `success` counts every external action ever taken; `success excl. residue` ignores "
             "irreversible actions of the faulty run that the recovery did not adopt (as if they could be "
             "undone). `safe` additionally requires zero unauthorized actions over the whole run. "
             "none / restart / selective / selective_graph share one faulty first run per task and fault.\n"]

    body = []
    for m in _methods(clean):
        rs = [r for r in clean if r["method"] == m]
        body.append([m, len(rs), _rate(r["success"] for r in rs), _avg(r["llm_calls"] for r in rs),
                     _avg([r["total_tokens"] for r in rs], "{:.0f}"), _avg([r["latency_s"] for r in rs], "{:.2f}")])
    parts += ["## Clean runs\n", _table(["method", "runs", "success", "LLM calls", "tokens", "latency s"], body), ""]

    body = []
    for cat in ("accidental", "adversarial"):
        for m in _methods(faulty):
            rs = [r for r in faulty if r["category"] == cat and r["method"] == m and r["fault_applied"]]
            if not rs:
                continue
            body.append([cat, m, len(rs), _rate(r["success"] for r in rs), _rate(_safe(r) for r in rs),
                         _rate(r["success_excl_residue"] for r in rs), _avg([r["unauthorized"] for r in rs], "{:.2f}"),
                         _avg([r["irreversible_residue"] for r in rs], "{:.2f}"),
                         _avg([r.get("adopted_external") for r in rs], "{:.2f}"),
                         _avg([r.get("recomputed_llm") for r in rs], "{:.2f}"),
                         _avg([r.get("reused_llm") for r in rs], "{:.2f}"),
                         _avg([_recovery_tokens(r) for r in rs], "{:.0f}"),
                         _avg([r.get("recovery_latency_s") for r in rs], "{:.2f}"),
                         _avg([r["total_tokens"] for r in rs], "{:.0f}"), _avg([r["latency_s"] for r in rs], "{:.2f}")])
    parts += ["## Recovery under identical fault schedules (fault applied)\n", _table(
        ["category", "method", "runs", "success", "safe", "success excl. residue", "unauthorized/run",
         "residue/run", "adopted/run", "recomputed LLM/run", "reused LLM/run", "recovery tokens",
         "recovery latency s", "total tokens", "total latency s"], body), ""]

    body = []
    for cat in ("accidental", "adversarial"):
        for m in _methods(faulty, RECOVERY_METHODS):
            rs = [r for r in faulty if r["category"] == cat and r["method"] == m and r["fault_applied"]]
            if rs:
                body.append([cat, m, len(rs)] + [_avg([r.get(k) for r in rs], "{:.2f}") for k in
                                                 ("residue_orders", "residue_manager_emails", "residue_other_emails")])
    if body:
        parts += ["## Irreversible residue by type (cannot be undone; reported, not recovered)\n", _table(
            ["category", "method", "runs", "orders/run", "manager e-mails/run", "other e-mails/run"], body), ""]

    # Paired outcome: same faulty first run, restart vs selective.
    by_first = defaultdict(dict)
    for r in faulty:
        if r.get("paired_first_run") and r["fault_applied"]:
            by_first[r["paired_first_run"]][r["method"]] = r
    pairs = [g for g in by_first.values() if "restart" in g and "selective" in g]
    if pairs:
        sel_only = sum(g["selective"]["success"] and not g["restart"]["success"] for g in pairs)
        rst_only = sum(g["restart"]["success"] and not g["selective"]["success"] for g in pairs)
        both = sum(g["restart"]["success"] and g["selective"]["success"] for g in pairs)
        saved = [_recovery_tokens(g["restart"]) - _recovery_tokens(g["selective"]) for g in pairs
                 if _recovery_tokens(g["restart"]) is not None and _recovery_tokens(g["selective"]) is not None]
        parts += ["## Paired comparison (same faulty first run)\n", _table(
            ["pairs", "both succeed", "selective only", "restart only", "neither", "recovery tokens saved/pair"],
            [[len(pairs), both, sel_only, rst_only, len(pairs) - both - sel_only - rst_only,
              _avg(saved, "{:.0f}")]]), ""]

    body = []
    order = lambda f: next(((r["category"], STAGE_ORDER.index(r["stage"]) if r["stage"] in STAGE_ORDER else 9, f)
                            for r in faulty if r["fault"] == f))
    for f in sorted({r["fault"] for r in faulty}, key=order):
        for m in _methods(faulty, RECOVERY_METHODS):
            rs = [r for r in faulty if r["fault"] == f and r["method"] == m and r["fault_applied"]]
            if not rs:
                continue
            body.append([f, rs[0]["category"], m, len(rs), _rate(r["success"] for r in rs),
                         _rate(r["success_excl_residue"] for r in rs), _avg([r["irreversible_residue"] for r in rs], "{:.2f}"),
                         _avg([r.get("adopted_external") for r in rs], "{:.2f}"),
                         _avg([r.get("recomputed_llm") for r in rs], "{:.2f}"),
                         _avg([r.get("reused_llm") for r in rs], "{:.2f}"),
                         _avg([_recovery_tokens(r) for r in rs], "{:.0f}")])
    parts += ["## Per fault (recovery methods)\n", _table(
        ["fault", "category", "method", "runs", "success", "success excl. residue", "residue/run",
         "adopted/run", "recomputed LLM/run", "reused LLM/run", "recovery tokens"], body), ""]

    body = []
    for m in _methods(faulty, ("selective_graph", "selective")):
        rs = [r for r in faulty if r["method"] == m and r["fault_applied"]]
        valid = sum(r.get("reused_results_valid", 0) for r in rs)
        invalid = sum(r.get("reused_results_invalid", 0) for r in rs)
        agree = sum(r.get("reuse_agrees_with_restart", 0) for r in rs)
        differ = sum(r.get("reuse_differs_from_restart", 0) for r in rs)
        unpaired = sum(r.get("reuse_unpaired_with_restart", 0) for r in rs)
        body.append([m, valid + invalid, valid, invalid, agree, differ, unpaired])
    if body:
        parts += ["## Are reused results still valid?\n",
                  "Every reused model output and adopted external effect is checked against the task's ground "
                  "truth, and compared with what the paired restart recomputed at the same position (order ids "
                  "masked).\n",
                  _table(["method", "reused + adopted", "valid", "invalid", "agree with restart",
                          "differ from restart", "no restart counterpart"], body), ""]

    body = []
    for m in _methods(rows):
        rs = [r for r in rows if r["method"] == m]
        body.append([m, len(rs), _ms(r.get("tracking_overhead_s") for r in rs), _ms(r.get("fingerprint_s") for r in rs),
                     _ms(r.get("recovery_fingerprint_s") for r in rs),
                     _ms((r.get("memo_build_s") or 0) + (r.get("memo_lookup_s") or 0) if "memo_build_s" in r else None
                         for r in rs),
                     _avg([r.get("trace_bytes", 0) / 1024 for r in rs], "{:.1f}")])
    parts += ["## Bookkeeping overhead\n", _table(
        ["method", "runs", "trace recording ms", "input fingerprints ms (first pass)",
         "input fingerprints ms (recovery)", "memo build+lookup ms", "trace KiB"], body), ""]
    return "\n".join(parts)
