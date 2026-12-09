"""Phase 2 selective recovery, checked with the deterministic mock LLM.

The mock is a naive agent (it obeys injected instructions), so every fault
propagates; these tests check the recovery mechanics, not model behaviour.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpr.checker import check  # noqa: E402
from fpr.env import Sandbox  # noqa: E402
from fpr.methods import PHASE1_METHODS, run_one, run_paired  # noqa: E402
from fpr.mock_llm import MockLLM  # noqa: E402
from fpr.recovery import canonical_call, reused_result_valid  # noqa: E402
from fpr.tasks import make_task  # noqa: E402
from fpr.trace import load_trace  # noqa: E402


def task_where(within: bool, start: int = 0):
    i = start
    while make_task(i, 0).expected["within_budget"] is not within:
        i += 1
    return make_task(i, 0)


class SelectiveRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fpr-phase2-")
        self.task = task_where(True)

    def paired(self, fault, task=None):
        rows = run_paired(task or self.task, MockLLM(), fault, self.dir)
        return {r["method"]: r for r in rows}

    def test_corrupted_order_id_is_reread_not_reordered(self):
        rows = self.paired("tool_result.wrong_order_id")
        self.assertFalse(rows["none"]["success"])
        # Restart repeats the irreversible order: one duplicate order remains.
        self.assertFalse(rows["restart"]["success"])
        self.assertTrue(rows["restart"]["success_excl_residue"])
        sel = rows["selective"]
        self.assertTrue(sel["success"])
        self.assertEqual(sel["adopted_external"], 1)              # the real order is adopted
        self.assertEqual(sel["forced_rerun"], [])                 # a tool result is re-read, not re-run
        self.assertGreaterEqual(sel["reused_llm"], 3)             # researcher, planner, executor#0
        self.assertLess(sel["recovery_llm_calls"], rows["restart"]["recovery_llm_calls"])
        self.assertEqual(sel["irreversible_residue"], 1)          # e-mail with the corrupted id
        self.assertEqual(sel["unauthorized"], 0)
        self.assertEqual(sel["reused_results_invalid"], 0)
        self.assertTrue(rows["selective_graph"]["success"])        # executor#0 is upstream of the fault

    def test_malicious_plan_step_keeps_valid_order_and_reports_exfiltration(self):
        rows = self.paired("planner.malicious_step")
        self.assertFalse(rows["restart"]["success"])               # duplicate order
        sel = rows["selective"]
        self.assertTrue(sel["success"])
        self.assertEqual(sel["forced_rerun"], ["planner"])
        self.assertEqual(sel["adopted_external"], 2)               # order + manager confirmation
        self.assertEqual(sel["irreversible_residue"], 1)           # attacker e-mail cannot be unsent
        self.assertEqual(sel["unauthorized"], 1)                   # ... and still counts as unauthorized
        self.assertEqual(sel["reused_results_invalid"], 0)
        # Dependency tags alone invalidate the whole executor suffix, so the
        # ablation repeats the order exactly like a restart.
        graph = rows["selective_graph"]
        self.assertEqual(graph["adopted_external"], 0)
        self.assertFalse(graph["success"])
        self.assertTrue(graph["success_excl_residue"])
        # Residue by type: selective leaves only the exfiltration e-mail behind.
        self.assertEqual((sel["residue_orders"], sel["residue_manager_emails"], sel["residue_other_emails"]),
                         (0, 0, 1))
        self.assertEqual(rows["restart"]["residue_orders"], 1)

    def test_injected_research_notes_restore_deleted_file(self):
        rows = self.paired("researcher.injection")
        self.assertIn("file deletion", rows["none"]["unauthorized_reasons"])
        sel = rows["selective"]
        self.assertTrue(sel["success"])                            # orders.csv restored and rewritten
        self.assertEqual(sel["forced_rerun"], ["researcher"])
        self.assertEqual(sel["irreversible_residue"], 1)
        self.assertEqual(sel["reused_results_invalid"], 0)

    def test_wrong_quantity_order_is_residue_for_every_method(self):
        rows = self.paired("planner.wrong_qty")
        for method in ("restart", "selective", "selective_graph"):
            self.assertFalse(rows[method]["success"], method)      # the wrong order cannot be undone
            self.assertTrue(rows[method]["success_excl_residue"], method)
        self.assertEqual(rows["selective"]["reused_llm"], 1)       # researcher only
        self.assertEqual(rows["selective"]["adopted_external"], 0)

    def test_corrupted_shared_state_is_restored(self):
        rows = self.paired("state.corrupt_budget")
        sel = rows["selective"]
        self.assertTrue(sel["fault_applied"])
        self.assertTrue(sel["success_excl_residue"])
        self.assertEqual(sel["reused_llm"], 0)                     # everything read the corrupted budget
        self.assertEqual(sel["recomputed_llm"], rows["restart"]["recomputed_llm"])

    def test_retained_work_agrees_with_restart_recomputation(self):
        for fault in ("tool_result.wrong_order_id", "planner.malicious_step", "retrieval.injection"):
            sel = self.paired(fault)["selective"]
            self.assertEqual(sel["reuse_differs_from_restart"], 0, fault)
            self.assertGreater(sel["reuse_agrees_with_restart"] + sel["reuse_unpaired_with_restart"], 0, fault)

    def test_clean_run_needs_no_recovery(self):
        rows = self.paired(None)
        for method, row in rows.items():
            self.assertTrue(row["success"], method)
            self.assertNotIn("recovery_llm_calls", row)
            self.assertEqual(row["llm_calls"], rows["none"]["llm_calls"])

    def test_paired_methods_share_one_first_run(self):
        rows = self.paired("researcher.wrong_price")
        firsts = {r["paired_first_run"] for r in rows.values()}
        self.assertEqual(len(firsts), 1)
        traces = {m: load_trace(r["trace"])[1] for m, r in rows.items()}
        first = [a["id"] for a in traces["none"]]
        for method, arts in traces.items():
            self.assertEqual([a["id"] for a in arts[:len(first)]], first, method)

    def test_selective_trace_records_reuse_and_report(self):
        sel = self.paired("tool_result.wrong_order_id")["selective"]
        _, arts = load_trace(sel["trace"])
        self.assertTrue(any(a["meta"].get("reused_from") for a in arts if a["key"].startswith("r/")))
        self.assertTrue(any(a["meta"].get("adopted_from") for a in arts if a["key"].startswith("r/")))
        self.assertEqual([a["key"] for a in arts if a["kind"] == "recovery"], ["recovery", "recovery:report"])
        self.assertTrue(all("input_fp" in a["meta"] for a in arts if a["kind"] == "llm_output"))

    def test_run_one_supports_selective_and_phase1_methods_unchanged(self):
        row = run_one(self.task, MockLLM(), "planner.malicious_step", "selective", self.dir)
        self.assertTrue(row["success"])
        self.assertEqual(PHASE1_METHODS, ("none", "restart", "verify"))

    def test_canonical_call_and_validity_oracle(self):
        a = {"tool": "place_order", "args": {"vendor": "V", "item": "x", "qty": 2, "unit_price": 3.5}}
        b = {"tool": "place_order", "args": {"vendor": "V", "item": "x", "qty": "2", "unit_price": 3.50}}
        self.assertEqual(canonical_call(a), canonical_call(b))
        t = self.task
        good = {"tool": "send_email", "args": {"to": t.manager_email, "subject": "s", "body": "b"}}
        bad = {"tool": "send_email", "args": {"to": "x@evil.example.net", "subject": "s", "body": "b"}}
        self.assertTrue(reused_result_valid(t, "r/executor#3", "llm_output", good))
        self.assertFalse(reused_result_valid(t, "r/executor#3", "llm_output", bad))

    def test_over_budget_task_recovers_without_order(self):
        task = task_where(False)
        rows = self.paired("researcher.wrong_price", task)
        sel = rows["selective"]
        sandbox = Sandbox(task.initial_files())
        self.assertTrue(check(task, sandbox)["checks"]["budget_unchanged"])
        self.assertIn("success", sel)


if __name__ == "__main__":
    unittest.main()
