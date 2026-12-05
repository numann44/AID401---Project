from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from recover_dev_answers import dispatch_submission, heading_box, select_answer


class AnswerRecoveryTests(unittest.TestCase):
    def event(self, *, action="inspect_table", issue="unconfirmed_year", top=300):
        return {"decision": {"parsed": {"action": action}}, "render_box": [40, top, 950, 620],
                "feedback": {"validation": {"ok": False, "issues": [{"code": issue}]}}}

    def test_review_keeps_original_row_and_columns_and_adds_space_above(self):
        self.assertEqual(heading_box(self.event()), [40, 0, 950, 620])
        self.assertIsNone(heading_box(self.event(top=0)))

    def test_unrelated_issues_and_prose_do_not_trigger_table_search(self):
        self.assertIsNone(heading_box(self.event(issue="invalid_number")))
        self.assertIsNone(heading_box(self.event(action="inspect")))

    def test_keep_verified_zero_even_when_the_full_page_answer_disagrees(self):
        self.assertEqual(select_answer([0, "million"], [3, "million"]), ([0, "million"], "agent"))

    def test_fallback_retains_scale_and_unverified_origin(self):
        self.assertEqual(select_answer([None, ""], ["12", "thousand"]),
                         (["12", "thousand"], "unverified_full_page"))
        self.assertEqual(select_answer([None, ""], [None, ""]), ([None, ""], "unanswered"))

    def test_dispatch_executes_only_the_requested_supported_operation(self):
        ids = ["r2v1", "r2v2"]
        reply = {"parsed": {"action": "answer", "ids": ids, "operation": "average"}, "raw": "model reply"}
        feedback = {"operation_read": "average", "source_ids_in_order": ids, "validation": {"ok": True}}
        context = {"feedback": feedback, "previous_boxes": [{}, {}], "tools_left": 1}
        dispatched = dispatch_submission(reply, context)
        self.assertEqual(dispatched["parsed"]["action"], "calculate")
        self.assertEqual(dispatched["requested_action"], reply["parsed"])
        self.assertEqual(dispatched["raw"], reply["raw"])
        self.assertEqual(dispatch_submission(reply, dict(context, tools_left=0)), reply)
        for change in ({"validation": {"ok": False}}, {"source_ids_in_order": ids[::-1]},
                       {"operation_read": "difference"}):
            self.assertEqual(dispatch_submission(reply, dict(context, feedback={**feedback, **change})), reply)

    def test_distinct_sources_for_same_direct_read_can_corroborate_but_not_disagree(self):
        item = dict(label="Revenue", period="2020", unit="dollar", scale="million", value="$ 10")
        reply = {"parsed": {"action": "answer", "ids": ["old", "new"], "operation": "read"}}
        context = {"feedback": {"validation": {"ok": True}, "operation_read": "read",
                                "source_ids_in_order": ["new"]}, "previous_boxes": [{}, {}],
                   "sources": {"old": item, "new": dict(item, value="$10")}}
        self.assertEqual(dispatch_submission(reply, context)["parsed"]["ids"], ["new"])
        for field, other in (("value", "$11"), ("label", "Cost"), ("period", "2019"),
                             ("scale", "thousand"), ("unit", "shares")):
            changed = dict(context, sources={"old": dict(item, **{field: other}), "new": item})
            self.assertEqual(dispatch_submission(reply, changed), reply)


if __name__ == "__main__":
    unittest.main()
