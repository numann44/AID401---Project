import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from review_evidence import cell, execute, percentage_working, requested_column_conflict, verify


def line(text, x, y, w=0.08):
    return {"text": text, "box": [x, y, x + w, y + 0.05]}


def annual():
    return [
        line("2020", 0.60, 0.1),
        line("2021", 0.82, 0.1),
        line("Revenue", 0.05, 0.5, 0.25),
        line("80", 0.60, 0.5),
        line("100", 0.82, 0.5),
    ]


class ReviewEvidenceTests(unittest.TestCase):
    def test_replay_verifies_row_year_value_and_percent_order(self):
        layout = annual()
        q = "What was the percentage change in Revenue in 2021?"
        p = percentage_working(q, "((100 - 80) / 80) * 100", layout)
        self.assertEqual(execute(verify(q, p, layout, "crop"), "percent")["prediction"], ["25", "percent"])
        self.assertIsNone(percentage_working(q, "((100 - 80) / 100) * 100", layout))
        self.assertIsNone(percentage_working(q.replace("Revenue", "Profit"), "((100 - 80) / 80) * 100", layout))
        swapped = annual()
        swapped[0]["text"], swapped[1]["text"] = "2021", "2020"
        self.assertIsNone(percentage_working(q, "((100 - 80) / 80) * 100", swapped))

    def test_common_currency_signs_are_not_conflicting_columns(self):
        q = "What was the percentage change in Revenue?"
        layout = annual()
        layout[3]["text"], layout[4]["text"] = "$80", "$100"
        p = percentage_working(q, "((100 - 80) / 80) * 100", layout)
        self.assertTrue(verify(q, p, layout, "crop")["ok"])
        layout[4]["text"] = "€100"
        self.assertFalse(verify(q, p, layout, "crop")["ok"])
        layout[4]["text"] = "$100"
        layout.append(line("in thousands", 0.81, 0.20, 0.13))
        self.assertFalse(verify(q, p, layout, "crop")["ok"])

    def test_reject_wrong_header_and_scale(self):
        layout = annual() + [line("in millions", 0.03, 0.02, 0.24)]
        e = dict(
            kind="table",
            printed="100",
            value_id=4,
            row_id=2,
            period_id=1,
            column_id=1,
            scale_id=5,
            scale="million",
            period="2021",
            unit="amount",
        )
        self.assertEqual(cell(layout, e, False)["value"], "100")
        with self.assertRaises(ValueError):
            cell(layout, dict(e, column_id=0), False)
        with self.assertRaises(ValueError):
            cell(layout, dict(e, scale=""), False)

    def test_preserve_draft_when_requested_qualifier_disappears(self):
        checked = dict(prediction=["9", "million"], operands=[{"column": "2020 closing balance"}])
        parsed = dict(operation="read", operands=[{"kind": "table"}])
        self.assertIsNotNone(
            requested_column_conflict(
                "How large were transfers in 2020?",
                "The column 'Transfers' contains the amount.",
                checked,
                parsed,
                ["3", "million"],
            )
        )
        checked["operands"][0]["column"] = "Transfers"
        self.assertIsNone(
            requested_column_conflict(
                "How large were transfers in 2020?",
                "The column 'Transfers' contains the amount.",
                checked,
                parsed,
                ["3", "million"],
            )
        )
