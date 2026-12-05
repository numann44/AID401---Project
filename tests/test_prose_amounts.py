import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prose_amounts import recover
from review_evidence import execute


class ParagraphAmountsTests(unittest.TestCase):
    def setUp(self):
        self.question = "What was the total equipment rental income for 2020 and 2021?"
        self.reading = {
            "status": "supported",
            "operation": "sum",
            "operands": [
                {"printed": "3.5", "period": "2020", "scale": "thousand"},
                {"printed": "4.0", "period": "2021", "scale": "thousand"},
            ],
        }
        self.layout = [
            {"text": "Equipment rental income was £3.5 million", "box": [0.1, 0.3, 0.85, 0.35]},
            {"text": "in fiscal 2020 and £4.0 million in fiscal 2021.", "box": [0.1, 0.36, 0.78, 0.41]},
        ]

    def test_local_magnitudes_and_years_override_a_wrong_table_unit(self):
        p, c = recover(self.question, self.reading, self.layout, "crop")
        self.assertEqual(execute(c, p["output_scale"])["prediction"], ["7.5", "million"])
        self.assertIn("2020", c["operands"][0]["inline_quote"])

    def test_missing_line_wrong_year_or_different_currency_blocks_the_sum(self):
        self.assertIsNone(recover(self.question, self.reading, self.layout[:1], "crop"))
        for replacement in (
            "in fiscal 2018 and £4.0 million in fiscal 2021.",
            "in fiscal 2020 and €4.0 million in fiscal 2021.",
        ):
            layout = [self.layout[0], dict(self.layout[1], text=replacement)]
            self.assertIsNone(recover(self.question, self.reading, layout, "crop"))

    def test_unrelated_questions_and_separate_columns_cannot_borrow_the_amounts(self):
        self.assertIsNone(
            recover("What was the total pension expense for 2020 and 2021?", self.reading, self.layout, "crop")
        )
        layout = [self.layout[0], dict(self.layout[1], box=[0.55, 0.36, 0.98, 0.41])]
        self.assertIsNone(recover(self.question, self.reading, layout, "crop"))
