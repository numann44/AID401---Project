from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from feedback_policy import available_actions, decide


class FeedbackPolicyTests(unittest.TestCase):
    def context(self, *, operation="read", issues=(), tools=3, ids=("r2v1",)):
        return {"tools_left": tools, "crop_attempts_left": 1, "calculator_result": None,
                "previous_boxes": [{"box": [20, 400, 950, 610]}],
                "feedback": {"operation_read": operation, "source_ids_in_order": list(ids),
                             "validation": {"ok": not issues, "issues": [{"code": c} for c in issues]}}}

    def test_failed_scale_offers_a_distinct_view_or_abstention(self):
        context = self.context(issues=["missing_scale"])
        actions = available_actions(context)
        self.assertEqual(set(actions), {"inspect_headers", "inspect_excerpt", "abstain"})
        self.assertEqual(actions["inspect_headers"]["box"], [0, 150, 1000, 610])
        context["previous_boxes"].append({"box": [0, 0, 1000, 610]})
        self.assertNotIn("inspect_headers", available_actions(context))

    def test_verified_read_uses_only_the_current_source_even_at_zero_budget(self):
        actions = available_actions(self.context(tools=0))
        self.assertEqual(actions["use_reading"], {"action": "answer", "operation": "read", "ids": ["r2v1"]})

    def test_budget_and_order_limit_which_calculations_can_run(self):
        ctx = self.context(operation="percent_change", tools=1, ids=["a", "b"])
        self.assertEqual(available_actions(ctx)["use_reading"]["action"], "calculate")
        bad = self.context(operation="percent_change", tools=1, ids=["a", "b"], issues=["operand_order"])
        self.assertEqual(available_actions(bad)["reverse_operands"]["ids"], ["b", "a"])
        bad["feedback"]["validation"]["issues"].append({"code": "missing_scale"})
        self.assertEqual(set(available_actions(bad)), {"abstain"})
        stop = decide(None, "Test question", bad)
        self.assertTrue(stop["local_stop"])
        self.assertEqual(stop["parsed"]["action"], "abstain")

    def test_calculator_result_can_be_reviewed_after_budget_is_spent(self):
        ctx = self.context(tools=0)
        ctx["calculator_result"] = {"answer": "1.25", "scale": "million"}
        self.assertEqual(available_actions(ctx),
                         {"submit_result": {"action": "answer", "ids": []}, "abstain": {"action": "abstain"}})
