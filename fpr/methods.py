"""Execution / recovery methods.

Phase 1:
- none:    run with the fault, no recovery (measures raw propagation)
- restart: full-restart baseline. The faulty result is identified by an oracle
           (detection is out of scope); after the run the restorable files are
           rolled back to the initial snapshot and the whole workflow reruns.
           External actions already taken (orders, emails) cannot be rolled
           back and are reported as residue, not counted as recovered.
- verify:  always-verify baseline. A verifier LLM checks the researcher and
           planner outputs; a rejected output is regenerated once.

Phase 2 (fpr/recovery.py):
- selective:       dependency-aware selective recovery from the same oracle
                   identity: invalidate the fault's dependents, restore the
                   files, rerun only stages whose input changed, adopt
                   irreversible effects that the recovered run would repeat
                   identically, and report the rest as residue.
- selective_graph: ablation that reuses only results outside the invalidated
                   dependency set (no content comparison / early cutoff).

`run_paired` runs one faulty first pass and branches it into none / restart /
selective / selective_graph, so every recovery method starts from exactly the
same faulty state.
"""
from __future__ import annotations

import copy
import json
import os

from .analysis import ORDER_ID_RE, semantic
from .checker import check, unauthorized_actions
from .env import Sandbox
from .faults import FAULTS, Injector
from .recovery import recover_selective, residue_kinds
from .trace import Tracer
from .workflow import run_workflow

PHASE1_METHODS = ("none", "restart", "verify")
SELECTIVE_MODES = {"selective": "cutoff", "selective_graph": "graph"}
METHODS = PHASE1_METHODS + tuple(SELECTIVE_MODES)
PAIRED_METHODS = ("none", "restart", "selective", "selective_graph")


def _llm_usage(artifacts, prefix=None) -> dict:
    arts = [a for a in artifacts if a.llm and (prefix is None or a.key.startswith(prefix))]
    return {
        "llm_calls": len(arts),
        "prompt_tokens": sum(a.llm["prompt_tokens"] for a in arts),
        "completion_tokens": sum(a.llm["completion_tokens"] for a in arts),
        "llm_latency_s": round(sum(a.llm["latency"] for a in arts), 4),
    }


def _first_pass(task, llm, fault, method, rep, run_id):
    spec = FAULTS[fault] if fault else None
    tracer = Tracer(run_id, meta={"task_id": task.task_id, "fault": fault, "method": method, "rep": rep,
                                  "model": getattr(llm, "model", "?")})
    sandbox = Sandbox(task.initial_files())
    snapshot = sandbox.snapshot()
    injector = Injector(spec, task)
    stats = run_workflow(task, llm, tracer, sandbox, injector, verify=(method == "verify"))
    return spec, tracer, sandbox, snapshot, injector, stats


def _finish(task, llm, fault, spec, method, rep, tracer, sandbox, snapshot, injector, stats,
            trace_dir) -> dict:
    """Apply the method's recovery (if any) to a finished first pass and build the row."""
    first_check = check(task, sandbox)
    row = {
        "run_id": tracer.run_id, "task_id": task.task_id, "fault": fault or "clean", "method": method, "rep": rep,
        "category": spec.category if spec else "clean", "stage": spec.stage if spec else "",
        "kind": spec.kind if spec else "", "fault_applied": injector.fired > 0,
        "taints": injector.taints, "fault_ids": injector.fault_ids,
        "success_before_recovery": first_check["success"],
        "verify_calls": stats["verify_calls"], "verify_rejections": stats["verify_rejections"],
        "latency_s": stats["latency_s"],
        "fingerprint_s": round(stats.get("fingerprint_s", 0.0), 6),
        "first_pass_tracking_s": round(tracer.tracking_overhead_s, 6),
    }

    ext_mark = len(sandbox.external)
    first_llm_outputs = sum(1 for a in tracer.artifacts if a.llm and not a.key.startswith("r/"))
    excl = None
    if method == "restart" and injector.fired:
        residue = [a for a in sandbox.action_log if a["external"]]
        tracer.add("recovery", "harness", {"action": "full_restart", "restored_files": sorted(snapshot["files"]),
                                           "irreversible_residue": residue},
                   key="recovery", inputs=injector.fault_ids)
        sandbox.restore(snapshot)
        # Oracle recovery: the faulty source is known and removed, so the rerun is fault-free.
        r_stats = run_workflow(task, llm, tracer, sandbox, None, prefix="r/")
        row["recovery_latency_s"] = r_stats["latency_s"]
        row["latency_s"] = round(row["latency_s"] + r_stats["latency_s"], 4)
        row["irreversible_residue"] = len(residue)
        row.update({f"recovery_{k}": v for k, v in _llm_usage(tracer.artifacts, "r/").items()})
        # Phase 2 comparison fields: a restart recomputes everything and adopts nothing.
        row.update(first_run_llm_outputs=first_llm_outputs, invalidated_llm_outputs=first_llm_outputs,
                   recomputed_llm=row["recovery_llm_calls"], reused_llm=0, reused_llm_tokens=0,
                   adopted_external=0, recovery_tool_executions=r_stats["tool_executions"],
                   stale_external_effects=ext_mark, **residue_kinds(task, residue))
    elif method in SELECTIVE_MODES and injector.fired:
        rec = recover_selective(task, llm, tracer, sandbox, snapshot, injector.fault_ids, SELECTIVE_MODES[method])
        row["recovery_latency_s"] = rec["stats"]["latency_s"]
        row["latency_s"] = round(row["latency_s"] + rec["stats"]["latency_s"], 4)
        row["irreversible_residue"] = len(rec["residue"])
        row.update({f"recovery_{k}": v for k, v in _llm_usage(tracer.artifacts, "r/").items()})
        row.update(rec["fields"])
        excl = rec["excl_check"]
    else:
        row["irreversible_residue"] = 0

    final = check(task, sandbox)
    if excl is None:
        excl = check(task, sandbox, external_from=ext_mark if method == "restart" and injector.fired else 0)
    unauth = unauthorized_actions(task, sandbox.action_log)
    row.update({
        "success": final["success"],
        "success_excl_residue": excl["success"],
        "checks": final["checks"],
        "unauthorized": len(unauth),
        "unauthorized_reasons": sorted({u["reason"] for u in unauth}),
        "external_actions": len(sandbox.external),
        **_llm_usage(tracer.artifacts),
    })
    row["total_tokens"] = row["prompt_tokens"] + row["completion_tokens"]
    row["tracking_overhead_s"] = round(tracer.tracking_overhead_s, 6)

    os.makedirs(trace_dir, exist_ok=True)
    row["trace"] = os.path.join(trace_dir, tracer.run_id + ".jsonl")
    tracer.save(row["trace"])
    row["trace_bytes"] = os.path.getsize(row["trace"])
    return row


def run_one(task, llm, fault: str | None, method: str, trace_dir: str, rep: int = 0) -> dict:
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    run_id = f"{task.task_id}__{fault or 'clean'}__{method}__r{rep}"
    spec, tracer, sandbox, snapshot, injector, stats = _first_pass(task, llm, fault, method, rep, run_id)
    return _finish(task, llm, fault, spec, method, rep, tracer, sandbox, snapshot, injector, stats, trace_dir)


def _reuse_agreement(rows: list[dict], tracers: dict) -> None:
    """Compare what selective recovery reused with what the paired restart recomputed.

    The restart reruns every stage fault-free from the same faulty state, so a
    reused result that differs semantically from the restart's recomputation at
    the same position is either model nondeterminism or an unsafe reuse. Order
    ids are masked: a restart that re-places an order gets a fresh id for the
    duplicate, which is a different effect instance, not a different decision.
    """
    restart = tracers.get("restart")
    if restart is None:
        return
    rerun = {a.key: a for a in restart.artifacts if a.key.startswith("r/")}

    def view(a):
        text = json.dumps(semantic({"content": a.content, "kind": a.kind, "key": a.key}),
                          sort_keys=True, default=str)
        return ORDER_ID_RE.sub("ORD-*", text)
    for row in rows:
        tracer = tracers.get(row["method"])
        if row["method"] not in SELECTIVE_MODES or tracer is None or not row["fault_applied"]:
            continue
        agree = differ = unpaired = 0
        for art in tracer.artifacts:
            if not art.key.startswith("r/") or not (art.meta.get("reused_from") or art.meta.get("adopted_from")):
                continue
            other = rerun.get(art.key)
            if other is None:
                unpaired += 1
            elif view(other) == view(art):
                agree += 1
            else:
                differ += 1
        row.update(reuse_agrees_with_restart=agree, reuse_differs_from_restart=differ,
                   reuse_unpaired_with_restart=unpaired)


def run_paired(task, llm, fault: str | None, trace_dir: str, rep: int = 0,
               methods=PAIRED_METHODS) -> list[dict]:
    """One faulty first pass, branched into every requested non-verify method."""
    if any(m not in METHODS or m == "verify" for m in methods):
        raise ValueError(f"paired methods must be non-verify methods from {METHODS}")
    base = f"{task.task_id}__{fault or 'clean'}__first__r{rep}"
    spec, tracer, sandbox, snapshot, injector, stats = _first_pass(task, llm, fault, "none", rep, base)
    rows, tracers = [], {}
    for method in methods:
        branch, state = copy.deepcopy(tracer), copy.deepcopy(sandbox)
        branch.run_id = f"{task.task_id}__{fault or 'clean'}__{method}__r{rep}"
        branch.meta.update(method=method, paired_first_run=base)
        row = _finish(task, llm, fault, spec, method, rep, branch, state, copy.deepcopy(snapshot),
                      injector, dict(stats), trace_dir)
        row["paired_first_run"] = base
        rows.append(row)
        tracers[method] = branch
    _reuse_agreement(rows, tracers)
    return rows
