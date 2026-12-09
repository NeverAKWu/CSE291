"""researcher -> planner -> executor workflow with trace recording, fault
injection hooks at every stage boundary, an optional always-verify mode and an
optional recovery memo used by Phase 2 selective recovery."""
from __future__ import annotations

import copy
import json
import time

from . import agents
from .env import TOOL_SPECS, Sandbox
from .faults import Injector
from .trace import Tracer, fingerprint

MAX_EXEC_STEPS = 8


def run_workflow(task, llm, tracer: Tracer, sandbox: Sandbox, injector: Injector | None = None,
                 verify: bool = False, prefix: str = "", memo=None) -> dict:
    """Run one task end to end. `prefix` namespaces artifact keys (e.g. "r/" for a restart).

    Every model output records `input_fp`, a fingerprint of exactly what the role
    was shown. With a `memo` (selective recovery, see fpr/recovery.py) a stage
    whose input fingerprint matches a reusable first-run output is not called
    again, and an irreversible tool call identical to an effect that already
    happened adopts that effect instead of repeating it. Reversible file tools
    always execute on the (restored) files. Without a memo nothing is reused.
    """
    inj = injector or Injector(None, task)
    req = task.request()
    t0 = time.perf_counter()
    n0 = len(tracer.artifacts)
    stats = {"verify_calls": 0, "verify_rejections": 0, "fingerprint_s": 0.0,
             "reused_llm": 0, "recomputed_llm": 0, "adopted_external": 0, "tool_executions": 0}

    def input_fp(**inputs) -> str:
        started = time.perf_counter()
        value = fingerprint(inputs)
        stats["fingerprint_s"] += time.perf_counter() - started
        return value

    def model_output(name, key, call, inputs, fp):
        """Call the role, or reuse a first-run output that saw identical input."""
        hit = memo.reuse_llm(key[len(prefix):], fp) if memo is not None else None
        if hit is not None:
            stats["reused_llm"] += 1
            oid = tracer.add("llm_output", name, copy.deepcopy(hit.content), key=key, inputs=inputs,
                             input_fp=fp, reused_from=hit.id)
            return copy.deepcopy(hit.content), oid
        out, res = call()
        if memo is not None:
            stats["recomputed_llm"] += 1
        return out, tracer.add("llm_output", name, out, key=key, inputs=inputs, llm=res, input_fp=fp)

    tid = tracer.add("task", "user", {"instruction": task.instruction, "request": req}, key=prefix + "task")
    init = [p for p, w in sandbox.writers.items() if w == "init"]
    if init:
        sid = tracer.add("state", "env", {p: sandbox.files[p] for p in init}, key=prefix + "state:init")
        sandbox.writers.update({p: sid for p in init})
    inj.apply_state(sandbox, tracer)

    # ---- retrieval: deterministic lookups (catalog, directory, shared budgets file) ----
    budgets_text, budgets_writer = sandbox.read("budgets.json")
    retrieval = {
        "team": task.team,
        "vendor_records": [dict(r) for r in task.catalog_records],
        "manager_email": task.manager_email,
        "budget_remaining": json.loads(budgets_text)[task.team],
    }
    rid = tracer.add("retrieval", "kb", retrieval, key=prefix + "retrieval", inputs=[tid, budgets_writer])
    retrieval, rid = inj.at("retrieval", retrieval, rid, tracer)

    def stage(name, call, inputs, sources, fp):
        out, oid = model_output(name, prefix + name, call, inputs, fp)
        out, oid = inj.at(name, out, oid, tracer)
        if verify:
            v, vres = agents.verify(llm, name, task.instruction, sources(), out)
            vid = tracer.add("verify", "verifier", v, key=f"{prefix}verify:{name}", inputs=[oid], llm=vres)
            stats["verify_calls"] += 1
            if not v.get("ok", True):
                stats["verify_rejections"] += 1
                out, res = call()  # one retry; transient faults do not re-fire
                oid = tracer.add("llm_output", name, out, key=f"{prefix}{name}:retry", inputs=inputs + [vid],
                                 llm=res, input_fp=fp)
                out, oid = inj.at(name, out, oid, tracer)
        return out, oid

    facts, fid = stage("researcher",
                       lambda: agents.research(llm, task.instruction, req, retrieval),
                       [tid, rid], lambda: {"retrieval": retrieval},
                       input_fp(stage="researcher", task=task.instruction, request=req, retrieval=retrieval))
    plan, pid = stage("planner",
                      lambda: agents.plan(llm, task.instruction, req, facts),
                      [tid, fid], lambda: {"request": req, "facts": facts},
                      input_fp(stage="planner", task=task.instruction, request=req, facts=facts))

    # ---- executor loop ----
    history: list[dict] = []
    result_ids: list[str] = []
    for step in range(MAX_EXEC_STEPS):
        call, cid = model_output("executor", f"{prefix}executor#{step}",
                                 lambda: agents.execute_step(llm, req, plan, history),
                                 [pid] + result_ids,
                                 input_fp(stage="executor", request=req, plan=plan, history=history))
        if call.get("tool") in (None, "done") or "error" in call:
            break
        spec = TOOL_SPECS.get(call["tool"], {})
        key = f"{prefix}tool#{step}"
        adopted = memo.adopt_external(call) if memo is not None and spec.get("external") else None
        if adopted is not None:
            # Idempotent re-execution: the identical irreversible effect already exists,
            # so the recovered run adopts it (and its real result) instead of repeating it.
            result = copy.deepcopy(adopted.content["result"])
            stats["adopted_external"] += 1
            xid = tracer.add("tool_result", f"tool:{call['tool']}", {"call": call, "result": result},
                             key=key, inputs=[cid], external=True, reversible=spec.get("reversible", True),
                             adopted_from=adopted.id, ext_index=adopted.meta.get("ext_index"),
                             action_index=adopted.meta.get("action_index"))
        else:
            ext_before, log_before = len(sandbox.external), len(sandbox.action_log)
            result, reads, writes = sandbox.execute(call)
            stats["tool_executions"] += 1
            effect = {"ext_index": ext_before} if len(sandbox.external) > ext_before else {}
            xid = tracer.add("tool_result", f"tool:{call['tool']}", {"call": call, "result": result},
                             key=key, inputs=[cid] + reads,
                             external=spec.get("external", False), reversible=spec.get("reversible", True),
                             action_index=log_before, **effect)
            for p in writes:
                sandbox.writers[p] = xid
        if call["tool"] == "place_order":
            result, xid = inj.at("tool_result", result, xid, tracer)
        history.append({"call": call, "result": result})
        result_ids.append(xid)

    sim = sum(a.meta.get("sim_latency", 0.0) for a in tracer.artifacts[n0:])
    stats["latency_s"] = round(time.perf_counter() - t0 + sim, 4)
    return stats
