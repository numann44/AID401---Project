from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from agent_loop import AgentLoop


def value(region, year="2019", amount="37.8"):
    return {"region_id": region, "label": "Assets", "period": year, "period_quote": year,
            "value": amount, "unit": "dollar", "unit_quote": "$", "scale": "million",
            "scale_source": "paragraph", "scale_quote": "in millions"}


def decision(action, **kwargs):
    return {"action": action, **kwargs}


BOX = decision("inspect", box=[80, 300, 910, 500])
WIDER = decision("inspect", box=[60, 210, 960, 540])
ANSWER = decision("answer", ids=["r1v1"])


class LoopTests(unittest.TestCase):
    def simulate(self, actions, observations, variant="C", question="What were assets in 2019?"):
        calls = []
        def choose(q, context, first):
            self.assertEqual(q, question)
            self.assertEqual(first, not calls)
            calls.append(context)
            action = actions[len(calls) - 1]
            return {"parsed": action, "raw": str(action)}

        def inspect(box, attempt, allow_ocr):
            self.assertTrue(all(0 <= x <= 1 for x in box))
            region = str(attempt)
            operation, rows, lines = observations[attempt - 1]
            reading = {"operation": operation, "evidence": [dict(item, region_id=region) for item in rows]}
            return {"crop": {"ok": True, "box": box}, "observation": {"region_id": region, "reading": reading},
                    "ocr": {"lines": lines} if allow_ocr else None}
        result = AgentLoop(question, variant, choose, inspect).run()
        self.assertEqual(len(calls), len(actions))
        self.assertEqual(sum(s["tool_cost"] for s in result["trace"]), result["tools_used"])
        self.assertLessEqual(result["tools_used"], 5)
        self.assertEqual(calls[0]["previous_boxes"], [])
        return result, calls

    def test_direct_answer_is_bound_to_reviewed_source(self):
        result, _ = self.simulate([BOX, ANSWER], [("read", [value("1", amount="(37.845)")], ["2019 in millions"])])
        self.assertEqual(result["prediction"], ["-37.845", "million"])
        self.assertEqual((result["calls"], result["tools_used"]), (3, 2))

    def test_missing_heading_causes_changed_action_and_new_evidence(self):
        readings = [("read", [value("1")], ["Assets 37.8"]), ("read", [value("2")], ["2019 in millions"])]
        result, contexts = self.simulate([BOX, WIDER, decision("answer", ids=["r2v1"])], readings)
        self.assertFalse(contexts[1]["feedback"]["validation"]["ok"])
        self.assertTrue(contexts[2]["feedback"]["validation"]["ok"])
        self.assertEqual(result["stop_reason"], "verified_read")
        limited, _ = self.simulate([BOX, WIDER], readings, variant="B")
        self.assertEqual((limited["stop_reason"], limited["prediction"]), ("crop_limit", [None, ""]))

    def test_expand_keeps_the_seen_row_and_rechecks_new_image(self):
        actions = [BOX, decision("expand"), decision("answer", ids=["r2v1"])]
        readings = [("read", [value("1")], ["Assets 37.8"]), ("read", [value("2")], ["2019 in millions"])]
        result, contexts = self.simulate(actions, readings)
        self.assertIn("37.8", contexts[1]["feedback"]["visible_text_excerpt"])
        self.assertEqual(result["trace"][1]["render_box"], [0, 150, 1000, 575])
        self.assertEqual(result["prediction"], ["37.8", "million"])
        limited, _ = self.simulate(actions[:2], readings, variant="B")
        self.assertEqual(limited["stop_reason"], "crop_limit")

    def test_failed_operation_feedback_then_verified_calculation_at_budget(self):
        readings = [("difference", [value("1"), value("1","2018","50.0")], ["2019 2018 in millions"])]
        order = ["r1v1", "r1v2"]
        actions = [BOX, decision("calculate", operation="ratio", ids=order, output_scale="billion"),
                   decision("answer", ids=order), decision("calculate", operation="difference", ids=order),
                   decision("answer", ids=[])]
        result, contexts = self.simulate(actions, readings)
        self.assertFalse(contexts[2]["feedback"]["ok"])
        self.assertEqual(contexts[3]["feedback"]["error"], "calculation_required")
        self.assertEqual(contexts[4]["calculator_result"]["answer"], "-12.2")
        self.assertEqual(result["prediction"], ["-12.2", "million"])
        self.assertEqual(result["tools_used"], 5)

    def test_combines_two_observed_regions_and_submits_final_tool_result(self):
        actions = [BOX, WIDER, decision("calculate", operation="difference", ids=["r2v1","r1v1"]),
                   decision("answer", ids=["r2v1","r1v1"])]
        readings = [("difference", [value("1","2018","50")], ["2018 in millions"]),
                    ("difference", [value("2")], ["2019 in millions"])]
        result, _ = self.simulate(actions, readings, question="What was the change between 2018 and 2019?")
        self.assertEqual((result["stop_reason"],result["prediction"]), ("verified_calculation", ["-12.2","million"]))

    def test_reordered_source_ids_resolve_annual_change_feedback(self):
        readings = [("percent_change", [value("1", "2019", "75"), value("1", "2018", "50")],
                     ["2019", "2018", "in millions"])]
        actions = [BOX, decision("calculate", operation="percent_change", ids=["r1v1", "r1v2"]),
                   decision("calculate", operation="percent_change", ids=["r1v2", "r1v1"]),
                   decision("answer", ids=[])]
        result, contexts = self.simulate(actions, readings, variant="B",
                                         question="What was the percentage change in 2018 and 2019 assets?")
        self.assertIn("operand_order", [issue["code"] for issue in contexts[2]["feedback"]["issues"]])
        self.assertIsNone(contexts[2]["calculator_result"])
        self.assertEqual(result["prediction"], ["50", "percent"])

    def test_repeated_crop_and_missing_ids(self):
        readings = [("read", [value("1")], ["2019 in millions"])]
        result, _ = self.simulate([BOX, BOX], readings)
        self.assertEqual(result["stop_reason"], "no_progress")
        bad = decision("answer", ids=["fake"])
        result, _ = self.simulate([BOX, bad, {**bad, "observation": "retry", "box": [1, 2, 3, 4]}], readings)
        self.assertEqual((result["stop_reason"],result["prediction"]), ("no_progress",[None,""]))

    def test_budget_abstention_and_invalid_outputs(self):
        actions = [BOX] + [decision("calculate", operation="sum", ids=[f"unseen{i}"]) for i in range(4)]
        result, _ = self.simulate(actions, [("read", [], [])])
        self.assertEqual((result["stop_reason"], result["tools_used"]), ("tool_budget",5))
        result, _ = self.simulate([BOX, decision("abstain")], [("read", [], [])])
        self.assertEqual(result["stop_reason"], "model_abstained")
        result, _ = self.simulate([None], [])
        self.assertEqual(result["stop_reason"], "invalid_model_output")

    def test_raw_model_number_cannot_replace_missing_evidence(self):
        actions = [BOX, decision("answer", ids=["r1v1"], answer=37.8), decision("abstain")]
        result, contexts = self.simulate(actions, [("read", [value("1")], ["Assets 37.8"])])
        self.assertFalse(contexts[2]["feedback"]["ok"])
        self.assertEqual(result["prediction"], [None, ""])

    def test_model_can_request_table_context_on_first_view_in_both_variants(self):
        table = {**BOX, "action": "inspect_table"}
        for variant in ("B", "C"):
            result, _ = self.simulate([table, ANSWER], [("read", [value("1")], ["2019 in millions"])],
                                      variant=variant)
            self.assertEqual(result["trace"][0]["decision"]["parsed"]["box"], BOX["box"])
            self.assertEqual(result["trace"][0]["render_box"], [0, 150, 1000, 575])
            self.assertEqual(result["tools_used"], 2)

    def test_invalid_boxes_consume_crop_attempts_in_both_variants(self):
        invalid = [decision("inspect", box=[500, 300, x, 450]) for x in (400, 300, 200, 100)]
        for variant, attempts in [("B", 1), ("C", 3)]:
            with self.subTest(variant=variant):
                result, _ = self.simulate(invalid[:attempts + 1], [], variant=variant)
                self.assertEqual(result["crop_attempts"], attempts)
                self.assertEqual(result["tools_used"], attempts + 1)
                self.assertEqual(result["stop_reason"], "crop_limit")
