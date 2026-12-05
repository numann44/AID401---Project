import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from review_quotes import resolve


def line(text, x, y, width=0.1):
    return {"text": text, "box": [x, y, x + width, y + 0.05]}


class QuoteBindingTests(unittest.TestCase):
    def test_reread_retains_relevant_rows_and_numbers_near_the_end_of_a_long_page(self):
        from review_agent import reread_lines

        layout = [line("Unrelated narrative material " * 6, 0.1, i / 110) for i in range(100)]
        layout.extend([line("Exercised options", 0.1, 0.97), line("5,210", 0.7, 0.97)])
        text = reread_lines(layout, "How many options were exercised?")
        self.assertIn("Exercised options", text)
        self.assertIn("5,210", text)
        self.assertLessEqual(len(text), 4350)

    def test_truncated_paragraph_can_request_the_following_lines_within_page_bounds(self):
        from review_agent import retry

        view = {
            "box": [0, 900, 980, 945],
            "layout": [{"text": "One long sentence that continues on the next line of the page"}],
        }
        row = {"question": "What was the total across both periods?", "image_path": "example.png"}
        draft = {"raw": "{}", "prediction": ["6", "billion"]}
        with patch(
            "review_agent.request", return_value={"parsed": {"action": "inspect_surrounding_lines"}}
        ) as ask:
            _, box = retry(row, draft, view, "Second amount missing.")
        self.assertIn("inspect_surrounding_lines", ask.call_args.args[2]["properties"]["action"]["enum"])
        self.assertEqual(box, [0, 835, 1000, 1000])

    def test_turn_a_literal_read_into_a_checked_cell(self):
        layout = [
            line("Sales", 0.05, 0.55),
            line("2020", 0.58, 0.1),
            line("27", 0.58, 0.55),
            line("(in millions)", 0.05, 0.04, 0.24),
        ]
        entry = dict(
            kind="table",
            printed="27",
            row="Sales",
            period="2020",
            column="",
            unit="amount",
            scale="million",
            scale_quote="in millions",
        )
        p = {"status": "supported", "operation": "read", "operands": [entry]}
        resolved, check = resolve("What were sales in 2020?", p, layout, "crop")
        self.assertEqual(check["prediction"], ["27", "million"])
        self.assertEqual(resolved["operands"][0]["value_id"], 2)
        self.assertFalse(resolve("What were sales in 2019?", p, layout, "crop")[1]["ok"])
        self.assertFalse(
            resolve("What were sales in 2020?", p, [*layout, line("27", 0.6, 0.55)], "crop")[1]["ok"]
        )

    def test_authoritative_base_unit_caption_can_correct_a_scale_guess(self):
        layout = [
            line("Outstanding", 0.01, 0.55),
            line("2019", 0.53, 0.05),
            line("43,000", 0.53, 0.55),
            line("Number of rights", 0.48, 0.12, 0.20),
        ]
        entry = dict(
            kind="table",
            printed="43,000",
            row="Outstanding",
            period="2019",
            column="Number of rights",
            unit="count",
            scale="million",
            scale_quote="in millions",
        )
        _, c = resolve(
            "How many rights were outstanding in 2019?",
            dict(status="supported", operation="read", operands=[entry]),
            layout,
            "crop",
        )
        self.assertEqual(c["prediction"], ["43000", ""])

    def test_a_total_cannot_replace_a_named_component(self):
        layout = [
            line("Other assets", 0.05, 0.4),
            line("Total other assets", 0.05, 0.55, 0.25),
            line("2019", 0.53, 0.05),
            line("100", 0.53, 0.55),
            line("(in millions)", 0.01, 0, 0.20),
        ]
        entry = dict(
            kind="table",
            printed="100",
            row="Total other assets",
            period="2019",
            column="",
            unit="amount",
            scale="million",
            scale_quote="in millions",
        )
        _, c = resolve(
            "What were Other assets in 2019?",
            dict(status="supported", operation="read", operands=[entry]),
            layout,
            "crop",
        )
        self.assertFalse(c["ok"])
        self.assertIn("component", c["reason"])
