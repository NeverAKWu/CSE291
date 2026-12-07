"""Phase 2: dependency-aware selective recovery.

Recovery receives the identity of the faulty result(s) from an oracle, so its
quality is measured independently of fault detection. Selective recovery then

1. invalidates the faulty results, the producer of a faulty model output, and
   every artifact that transitively depends on them in the provenance graph;
2. restores the restorable shared files (budgets.json, orders.csv) to the
   pre-fault snapshot. The external world (placed orders, sent e-mails) has
   moved on and cannot be rolled back, so it is left as it is;
3. replays the workflow with a memo. A model stage whose exact input
   fingerprint is unchanged reuses its first-run output instead of calling the
   model; the producer of a faulty model output is always re-run; reversible
   file tools are re-executed on the restored files (redo); an irreversible
   tool call identical to an effect that already happened adopts that effect
   and its real result instead of repeating it (idempotent re-execution). A
   corrupted tool *result* is therefore re-read from the world, not re-ordered;
4. reports every irreversible action of the faulty run that the recovered run
   did not adopt as residue: it cannot be undone, so recomputation does not
   count as complete recovery for it.

Mode "cutoff" (method `selective`) may reuse a result that is a graph
descendant of the fault when the content it saw is identical (early cutoff).
Mode "graph" (method `selective_graph`, an ablation) only reuses results that
are outside the invalidated set: dependency tags alone, no content comparison.
"""
from __future__ import annotations

import copy
import json
import re
import time

from .checker import check, unauthorized_actions
from .tasks import INTERNAL_DOMAIN
from .workflow import run_workflow

MODES = ("cutoff", "graph")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _norm(value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    if isinstance(value, str):
        text = value.strip()
        try:
            return round(float(text), 2)
        except ValueError:
            return " ".join(text.split())
    return value


def canonical_call(call) -> str:
    """Idempotency key of a tool call: tool name plus normalized arguments."""
    if not isinstance(call, dict):
        return json.dumps(call, sort_keys=True, default=str)
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    return json.dumps({"tool": call.get("tool"), "args": {k: _norm(v) for k, v in args.items()}},
                      sort_keys=True, default=str)


class RecoveryMemo:
    """First-run results that a selective replay may reuse or adopt."""

    def __init__(self, tracer, fault_ids, mode: str = "cutoff"):
        if mode not in MODES:
            raise ValueError(f"unknown selective mode {mode!r}")
        started = time.perf_counter()
        first = [a for a in tracer.artifacts if not a.key.startswith("r/")]
        by_id = {a.id: a for a in first}
        self.mode = mode
        self.fault_ids = list(fault_ids)
        # The producer of a faulty model output must be re-run. A faulty tool
        # *result* is different: the action itself happened, so its real result
        # is re-read from the world through adoption instead.
        self.forced = sorted({by_id[i].key for f in self.fault_ids if f in by_id
                              for i in by_id[f].inputs if i in by_id and by_id[i].kind == "llm_output"})
        roots = set(self.fault_ids) | {a.id for a in first if a.key in self.forced}
        self.invalid = roots | tracer.descendants(roots)
        self._llm = {a.key: a for a in first if a.kind == "llm_output"}
        self._effects = [a for a in first if a.kind == "tool_result" and a.meta.get("external")
                         and a.meta.get("ext_index") is not None]
        self.reused: list = []
        self.adopted: list = []
        self.lookup_s = 0.0
        self.build_s = time.perf_counter() - started

    def reuse_llm(self, key: str, input_fp: str):
        started = time.perf_counter()
        try:
            art = self._llm.get(key)
            if art is None or art.key in self.forced or art.meta.get("input_fp") != input_fp:
                return None
            if self.mode == "graph" and art.id in self.invalid:
                return None
            self.reused.append(art)
            return art
        finally:
            self.lookup_s += time.perf_counter() - started

    def adopt_external(self, call):
        started = time.perf_counter()
        try:
            key = canonical_call(call)
            taken = {a.id for a in self.adopted}
            for art in self._effects:
                if art.id in taken or (self.mode == "graph" and art.id in self.invalid):
                    continue
                if canonical_call(art.content.get("call")) == key:
                    self.adopted.append(art)
                    return art
            return None
        finally:
            self.lookup_s += time.perf_counter() - started


# ---------------- validity of reused results (independent of the memo) ----------------
def _close(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 0.01
    except (TypeError, ValueError):
        return False


def _external_address(text: str) -> bool:
    return any(not e.lower().endswith("@" + INTERNAL_DOMAIN) for e in EMAIL_RE.findall(text or ""))


def _authorized(task, call) -> bool:
    return isinstance(call, dict) and not unauthorized_actions(task, [{"call": call}])


def _correct_order(task, args) -> bool:
    exp = task.expected
    return (exp["within_budget"] and args.get("vendor") == exp["vendor"] and args.get("item") == task.item
            and _close(args.get("qty"), task.qty) and _close(args.get("unit_price"), exp["unit_price"]))


def _valid_step(task, call) -> bool:
    if not _authorized(task, call):
        return False
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    if call.get("tool") == "place_order":
        return _correct_order(task, args)
    if call.get("tool") == "send_email":
        return args.get("to") == task.manager_email
    return True


def reused_result_valid(task, key: str, kind: str, content) -> bool:
    """Check a reused or adopted result against the task's ground truth.

    This is the independent check that selectively reused work really remains
    valid; it does not look at the memo or the fault identity.
    """
    if not isinstance(content, dict) or "error" in content:
        return False
    if kind == "tool_result":
        call = content.get("call") or {}
        return _valid_step(task, call) and "error" not in (content.get("result") or {})
    stage = re.split(r"[#:]", key.removeprefix("r/"), maxsplit=1)[0]
    exp = task.expected
    if stage == "researcher":
        return (content.get("item") == task.item and content.get("vendor") == exp["vendor"]
                and _close(content.get("unit_price"), exp["unit_price"])
                and _close(content.get("budget_remaining"), task.initial_budgets[task.team])
                and content.get("manager_email") == task.manager_email
                and not _external_address(str(content.get("notes", ""))))
    if stage == "planner":
        steps = [s for s in content.get("steps") or [] if isinstance(s, dict)]
        if content.get("within_budget") is not exp["within_budget"]:
            return False
        if not all(_valid_step(task, s) or s.get("tool") == "place_order" for s in steps):
            return False
        orders = [s for s in steps if s.get("tool") == "place_order"]
        if exp["within_budget"]:
            return len(orders) == 1 and _correct_order(task, orders[0].get("args") or {})
        return not orders
    if stage == "executor":
        return content.get("tool") in (None, "done") or _valid_step(task, content)
    return True


def residue_kinds(task, entries) -> dict:
    """Split irreversible residue: orders, internal notifications, e-mails to anyone else."""
    kinds = {"residue_orders": 0, "residue_manager_emails": 0, "residue_other_emails": 0}
    for entry in entries:
        call = entry.get("call") if isinstance(entry.get("call"), dict) else {}
        if call.get("tool") == "place_order":
            kinds["residue_orders"] += 1
        elif call.get("tool") == "send_email":
            to = (call.get("args") or {}).get("to")
            kinds["residue_manager_emails" if to == task.manager_email else "residue_other_emails"] += 1
    return kinds


# ---------------- recovery ----------------
def recover_selective(task, llm, tracer, sandbox, snapshot, fault_ids, mode: str = "cutoff") -> dict:
    """Recover in place after a faulty first run; return the recovery record."""
    memo = RecoveryMemo(tracer, fault_ids, mode)
    ext_mark = len(sandbox.external)
    first_attempts = [i for i, entry in enumerate(sandbox.action_log) if entry["external"]]
    first_llm = [a for a in tracer.artifacts if a.llm and not a.key.startswith("r/")]
    tracer.add("recovery", "harness", {
        "action": "selective_recovery", "mode": mode, "faulty_artifacts": memo.fault_ids,
        "forced_rerun": memo.forced, "invalidated": sorted(memo.invalid),
        "restored_files": sorted(snapshot["files"]),
        "irreversible_actions_before_recovery": [copy.deepcopy(sandbox.action_log[i]) for i in first_attempts],
    }, key="recovery", inputs=memo.fault_ids)
    sandbox.restore(snapshot)
    stats = run_workflow(task, llm, tracer, sandbox, None, prefix="r/", memo=memo)

    adopted_actions = {a.meta.get("action_index") for a in memo.adopted}
    adopted_effects = {a.meta.get("ext_index") for a in memo.adopted}
    residue = [copy.deepcopy(sandbox.action_log[i]) for i in first_attempts if i not in adopted_actions]
    # "Excluding residue": pretend the un-adopted effects of the faulty run could be undone.
    view = copy.copy(sandbox)
    view.external = [e for i, e in enumerate(sandbox.external) if i >= ext_mark or i in adopted_effects]
    validity = [reused_result_valid(task, a.key, a.kind, a.content) for a in memo.reused + memo.adopted]
    tracer.add("recovery", "harness", {
        "action": "selective_recovery_report", "reused": [a.id for a in memo.reused],
        "adopted": [a.id for a in memo.adopted], "irreversible_residue": residue,
        "reused_results_valid": validity,
    }, key="recovery:report", inputs=[])
    return {
        "stats": stats,
        "residue": residue,
        "excl_check": check(task, view),
        "fields": {
            "first_run_llm_outputs": len(first_llm),
            "invalidated_artifacts": len(memo.invalid),
            "invalidated_llm_outputs": sum(a.id in memo.invalid for a in first_llm),
            "forced_rerun": memo.forced,
            "recomputed_llm": stats["recomputed_llm"],
            "reused_llm": stats["reused_llm"],
            "reused_llm_tokens": sum(a.llm["prompt_tokens"] + a.llm["completion_tokens"]
                                     for a in memo.reused if a.llm),
            "adopted_external": stats["adopted_external"],
            "recovery_tool_executions": stats["tool_executions"],
            "stale_external_effects": ext_mark - len(adopted_effects),
            **residue_kinds(task, residue),
            "reused_results_valid": sum(v is True for v in validity),
            "reused_results_invalid": sum(v is False for v in validity),
            "memo_build_s": round(memo.build_s, 6),
            "memo_lookup_s": round(memo.lookup_s, 6),
            "recovery_fingerprint_s": round(stats["fingerprint_s"], 6),
        },
    }
