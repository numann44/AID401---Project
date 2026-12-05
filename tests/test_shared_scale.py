from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from agent_loop import AgentLoop
from evidence_tools import validate_evidence


def box(text, x, y, width):
    return {"text": text, "box": [x, y, x + width, y + 0.04]}


class SharedScaleTests(unittest.TestCase):
    def setUp(self):
        self.question = "What was the percentage change in sales from 2018 to 2019?"
        self.layout = [box("2019", .60, .30, .04), box("2018", .80, .30, .04),
                       box("Sales", .10, .70, .16), box("$ 75", .57, .70, .07),
                       box("$", .77, .70, .02), box("50", .80, .70, .05)]
        base = {"label": "Sales", "unit": "dollar", "unit_quote": "$", "scale": "unknown",
                "scale_source": "unknown", "scale_quote": "", "region_id": "crop"}
        self.rows = [dict(base, period=y, period_quote=y, value=v) for y, v in [("2018", "50"), ("2019", "75")]]

    def check(self, op="percent_change", rows=None, layout=None):
        layout = self.layout if layout is None else layout
        return validate_evidence(self.question, {"operation": op, "evidence": self.rows if rows is None else rows},
                                 {"crop", "other"}, ocr_by_region={"crop": [r["text"] for r in layout]},
                                 layout_by_region={"crop": layout})

    def test_unknown_absolute_scale_can_cancel_on_verified_monetary_cells(self):
        self.assertTrue(self.check()["ok"])
        agent = AgentLoop(self.question, "B", None, None)
        agent.ocr["crop"] = [r["text"] for r in self.layout]
        agent.layout["crop"] = self.layout
        originals = deepcopy(self.rows)
        agent.sources = {str(i): (row, "percent_change") for i, row in enumerate(self.rows)}
        action = {"action": "calculate", "operation": "percent_change", "ids": ["0", "1"]}
        self.assertEqual(agent.use_sources(action)["answer"], "50")
        self.assertEqual(agent.calculation["shared_scale"]["cells"][0]["printed"], "$50")
        self.assertEqual(self.rows, originals)
        for op in ("read", "ratio", "difference", "sum", "average", "percentage_point_change"):
            with self.subTest(op=op):
                self.assertFalse(self.check(op=op)["ok"])

    def test_column_currency_sign_row_and_year_associations_must_agree(self):
        for index, replacement in [(0, box("2019", .80, .30, .04)), (2, box("Costs", .10, .70, .16)),
                                   (3, box("$ (75)", .57, .70, .07)), (3, box("$ 75", .57, .56, .07)),
                                   (4, box("€", .77, .70, .02)), (4, box("", .77, .70, .02))]:
            with self.subTest(replacement=replacement):
                layout = list(self.layout)
                layout[index] = replacement
                self.assertFalse(self.check(layout=layout)["ok"])
        for extra in (box("in millions", .78, .25, .13), box("CAD", .78, .35, .05),
                      box("Sales", .10, .80, .16), box("2018", .80, .42, .04)):
            with self.subTest(extra=extra):
                self.assertFalse(self.check(layout=self.layout + [extra])["ok"])

    def test_missing_layout_contradictory_operands_and_reverse_order_are_rejected(self):
        self.assertFalse(self.check(layout=[])["ok"])
        for change in ({"region_id": "other"}, {"label": "Costs"}, {"unit": "EUR"}, {"value": "501"}):
            self.assertFalse(self.check(rows=[self.rows[0], {**self.rows[1], **change}])["ok"])
        self.assertFalse(self.check(rows=[{**self.rows[0], "scale": "million"},
                                         {**self.rows[1], "scale": "thousand"}])["ok"])
        self.assertIn("operand_order", [i["code"] for i in self.check(rows=self.rows[::-1])["issues"]])

    def test_zero_start_remains_a_calculator_error(self):
        self.layout[-1] = box("0", .80, .70, .05)
        self.rows[0]["value"] = "0"
        result = self.check()
        self.assertFalse(result["ok"])
        self.assertIn("zero_denominator", [i["code"] for i in result["issues"]])
