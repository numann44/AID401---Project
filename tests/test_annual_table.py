import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from annual_table import locate, quoted_draft_row
from review_evidence import execute


def line(t, x, y, w=0.1):
    return {"text": t, "box": [x, y, x + w, y + 0.035]}


class AnnualMetricTests(unittest.TestCase):
    def setUp(self):
        self.layout = [
            line("(in thousands)", 0.05, 0.01, 0.25),
            line("2018", 0.58, 0.10),
            line("2019", 0.78, 0.10),
            line("Loans(1) ...", 0.04, 0.44, 0.28),
            line("120", 0.58, 0.44),
            line("135", 0.78, 0.44),
            line("Total loans", 0.04, 0.62, 0.28),
            line("200", 0.58, 0.62),
            line("230", 0.78, 0.62),
        ]

    def test_component_row_is_not_confused_with_total(self):
        p, c = locate("What was the change in Loans from 2018 to 2019?", self.layout, "v")
        self.assertEqual([e["row_id"] for e in p["operands"]], [3, 3])
        self.assertEqual(execute(c, "auto")["prediction"], ["15", "thousand"])

    def test_distinguishing_entities_and_missing_period_are_not_guessed(self):
        self.assertIsNone(locate("What were European loans in 2019?", self.layout, "v"))
        self.assertIsNone(locate("What were loans in 2017?", self.layout, "v"))

    def test_year_headers_must_be_above_the_value(self):
        self.layout[2] = line("2019", 0.78, 0.85)
        self.assertIsNone(locate("What were loans in 2019?", self.layout, "v"))

    def test_average_word_inside_the_row_label_does_not_select_a_calculation(self):
        self.layout[3] = line("Average shares", 0.04, 0.44, 0.28)
        p, c = locate("What were Average shares in 2019?", self.layout, "v")
        self.assertEqual(p["operation"], "read")
        self.assertEqual(c["prediction"], ["135", "thousand"])

    def test_fiscal_abbreviation_and_numbered_metric_keep_the_literal_header(self):
        self.layout[2] = line("FY 21**", 0.78, 0.10)
        self.layout[3] = line("Energy (Scope 2)", 0.04, 0.44, 0.28)
        self.layout.extend([line("2018 restated", 0.91, 0.10, 0.085), line("128", 0.91, 0.44, 0.085)])
        p, checked = locate("What was Energy (Scope 2) for FY21?", self.layout, "region")
        self.assertEqual(p["operands"][0]["period"], "FY 21")
        self.assertEqual(checked["prediction"], ["135", "thousand"])
        self.assertIsNone(locate("What was Energy (Scope 2) for 2018?", self.layout, "region"))

    def test_qualified_other_row_requires_the_section_and_two_unambiguous_years(self):
        self.layout[3] = line("Other", 0.04, 0.44, 0.28)
        self.layout.append(line("Lease expenses", 0.04, 0.29, 0.28))
        question = "What is the percentage change in Other for lease expenses?"
        p, checked = locate(question, self.layout, "region")
        self.assertEqual(checked["operands"][0]["section_heading"], "lease expenses")
        self.assertEqual(execute(checked, p["output_scale"])["prediction"], ["12.5", "percent"])
        self.assertIsNone(locate(question.replace("lease", "pension"), self.layout, "region"))
        self.layout[2] = line("2021", 0.78, 0.10)
        self.assertIsNone(locate(question, self.layout, "region"))

    def test_local_percent_sign_precedes_a_distant_count_caption(self):
        self.layout[3] = line("Rental yield", 0.04, 0.44, 0.28)
        self.layout[4] = line("4.75 %", 0.58, 0.44)
        self.layout[5] = line("5.12 %", 0.78, 0.44)
        p, c = locate("What was the change in rental yield from 2018 to 2019?", self.layout, "v")
        self.assertEqual(execute(c, p["output_scale"])["prediction"], ["0.37", "percent"])

    def test_ocr_open_accounting_parenthesis_preserves_the_negative(self):
        self.layout[4] = line("(120)", 0.58, 0.44)
        self.layout[5] = line("(135", 0.78, 0.44)
        p, c = locate("What was the change in loans between 2018 and 2019?", self.layout, "v")
        self.assertEqual(execute(c, p["output_scale"])["prediction"], ["-15", "thousand"])
        self.assertEqual(c["operands"][0]["value_text"], "(135")

    def test_percentage_of_two_rows_uses_the_same_year_and_both_amounts(self):
        q = "What were Loans as a percentage of Total loans in 2019?"
        p, c = locate(q, self.layout, "v")
        self.assertEqual(execute(c, p["output_scale"])["prediction"], ["58.7", "percent"])
        self.assertIsNone(locate(q.replace("Total loans", "Total revenue"), self.layout, "v"))

    def test_currency_and_magnitude_caption_wins_over_narrative_mentions(self):
        self.layout[0] = line("€ millions", 0.05, 0.01, 0.25)
        self.layout.append(line("Other revenue increased 13% in the same period.", 0.03, 0.32, 0.70))
        _, c = locate("What were Loans in 2019?", self.layout, "v")
        self.assertEqual(c["prediction"], ["135", "million"])

    def test_average_over_a_written_range_needs_each_intervening_year(self):
        self.layout[1] = line("2017", 0.58, 0.10)
        q = "What was the average Loans from 2017-2019?"
        self.assertIsNone(locate(q, self.layout, "v"))
        self.layout.extend([line("2018", 0.91, 0.10, 0.08), line("45", 0.91, 0.44, 0.08)])
        p, checked = locate(q, self.layout, "v")
        self.assertEqual(execute(checked, p["output_scale"])["prediction"], ["100", "thousand"])

    def test_draft_row_may_change_only_the_unit_after_relocating_its_number(self):
        self.layout[3] = line("Equipment finance obligations", 0.04, 0.44, 0.30)
        question = "What was the fair value of the equipment obligations in 2019?"
        work = "Read the row 'Equipment finance obligations' in the 2019 column."
        result = quoted_draft_row(question, ["135", ""], work, self.layout, "region")
        self.assertEqual(result[1]["prediction"], ["135", "thousand"])
        self.assertIsNone(quoted_draft_row(question, ["120", ""], work, self.layout, "region"))
        self.assertIsNone(quoted_draft_row(question, ["135", "thousand"], work, self.layout, "region"))
        self.assertIsNone(quoted_draft_row(question, ["135", ""], "It is 135", self.layout, "region"))

    def test_visual_verdict_checks_the_cited_source_after_calculation(self):
        from review_agent import attempt

        row = {"question": "What was the change in Loans from 2018 to 2019?"}
        draft = {"raw": '{"working":"My unverified working"}', "prediction": ["99999", "thousand"]}
        view = {"crop": {"sha256": "crop", "crop_path": "example.png"}, "layout": self.layout}
        for verdict in ("verified", "wrong_row_or_entity"):
            with patch(
                "review_agent.request", return_value={"parsed": {"verdict": verdict}, "seconds": 1.0}
            ) as ask:
                result = attempt(row, draft, view, 1)
            self.assertEqual(result["candidate"], ["15", "thousand"])
            self.assertEqual(bool(result.get("accepted")), verdict == "verified")
            self.assertEqual(result["tools"], 1)
            self.assertNotIn("99999", ask.call_args.args[1])
            self.assertNotIn("unverified working", ask.call_args.args[1])
