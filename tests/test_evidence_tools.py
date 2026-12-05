from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from evidence_tools import validate_evidence


def source(**changes):
    item = {"region_id": "r1", "label": "Inventories", "period": "2019", "period_quote": "2019",
            "value": "450", "unit": "dollar", "unit_quote": "$", "scale": "million",
            "scale_source": "paragraph", "scale_quote": "(in millions)"}
    return {**item, **changes}


def check(items, op="read", question="What were inventories in 2019?"):
    return validate_evidence(question, {"operation": op, "evidence": items}, {"r1"})


class EvidenceTests(unittest.TestCase):
    def assert_issue(self, result, code):
        self.assertFalse(result["ok"])
        self.assertIn(code, [issue["code"] for issue in result["issues"]])

    def test_complete_source_and_two_ordered_operands(self):
        self.assertTrue(check([source(value="$450")])["ok"])
        old = source(value="240", period="2018", period_quote="December 31, 2018")
        self.assertTrue(check([source(), old], "difference", "What was the change between 2018 and 2019?")["ok"])

    def test_period_requires_visible_unambiguous_support(self):
        self.assert_issue(check([source(period_quote="")]), "missing_period")
        self.assert_issue(check([source(period_quote="2018")]), "period_conflict")
        self.assert_issue(check([source(period_quote="2019   2018")]), "ambiguous_period")
        self.assert_issue(check([source(period="2018", period_quote="2018")]), "missing_requested_period")

    def test_contextless_unit_cannot_be_used_as_an_unscaled_answer(self):
        self.assert_issue(check([source(unit="unknown")]), "missing_unit")
        self.assert_issue(check([source(unit_quote="number of shares")]), "unit_conflict")
        self.assert_issue(check([source(scale="unknown")]), "missing_scale")
        self.assert_issue(check([source(scale="", scale_quote="Inventories")]), "missing_scale")
        self.assert_issue(check([source(scale="million", scale_quote="in thousands")]), "scale_conflict")
        self.assert_issue(check([source(scale_source="unknown")]), "missing_scale")

    def test_genuinely_unitless_ratio_can_be_read(self):
        ratio = source(value="2.3", unit="ratio", unit_quote="Current ratio", scale="",
                       scale_source="cell", scale_quote="Current ratio")
        self.assertTrue(check([ratio])["ok"])

    def test_source_region_number_and_operation(self):
        self.assert_issue(check([source(region_id="unseen")]), "unknown_region")
        self.assert_issue(check([source(value="—")]), "invalid_number")
        self.assert_issue(check([source(label="")]), "missing_label")
        self.assert_issue(check([source()], op="unknown"), "missing_operation")
        self.assert_issue(check([source()], op="difference"), "invalid_arity")
        self.assert_issue(check([]), "invalid_arity")
        self.assert_issue(validate_evidence("Question", None, {"r1"}), "invalid_reading")

    def test_two_period_conflicts_and_unusable_arithmetic(self):
        old = source(period="2018", period_quote="2018", value="300")
        question = "What was the change between 2018 and 2019?"
        self.assert_issue(check([old, source()], "difference", question), "operand_order")
        self.assert_issue(check([source(), source(value="10")], "difference", question), "conflicting_record")
        self.assert_issue(check([source(), source()], "difference", question), "duplicate_record")
        self.assert_issue(check([source(), {**old, "value": "0"}], "ratio"), "zero_denominator")
        self.assert_issue(check([source(), {**old, "unit": "shares", "unit_quote": "shares"}], "sum"),
                          "incompatible_units")

    def test_independent_crop_reading_can_reject_self_consistent_invented_headers(self):
        reading = {"operation": "read", "evidence": [source()]}
        args = ("What were inventories in 2019?", reading, {"r1"})
        result = validate_evidence(*args, ocr_by_region={"r1": ["Inventories", "450", "310"]})
        self.assert_issue(result, "unconfirmed_year")
        self.assert_issue(result, "unconfirmed_scale")
        self.assert_issue(validate_evidence(*args, ocr_by_region={"other": ["2019", "in millions"]}),
                          "missing_ocr")
        self.assertTrue(validate_evidence(*args, ocr_by_region={"r1": ["2019", "in millions"]})["ok"])

    def test_explicit_change_direction_and_mixed_scale_heading(self):
        old = source(value="240", period="2018", period_quote="2018")
        self.assertTrue(check([old, source()], "difference", "What was the change from 2019 to 2018?")["ok"])
        self.assert_issue(check([source(), old], "percent_change", "What was the change from 2018 to 2019?"),
                          "operand_order")
        self.assert_issue(check([source(scale_quote="in millions except shares in thousands")]), "scale_conflict")

    def test_annual_percent_change_uses_the_starting_year_as_the_base(self):
        old = source(value="240", period="2018", period_quote="2018")
        for question in ("What was the percentage change in the company's 2018 and 2019 inventories?",
                         "How much did inventories increase in 2019 as a percentage?"):
            with self.subTest(question=question):
                self.assert_issue(check([source(), old], "percent_change", question), "operand_order")
                self.assertTrue(check([old, source()], "percent_change", question)["ok"])
        reverse = "What was the percentage change to FY 2018 from FY 2019?"
        self.assertTrue(check([source(), old], "percent_change", reverse)["ok"])
        self.assert_issue(check([old, source()], "percent_change", reverse), "operand_order")
        self.assertTrue(check([source(), old], "ratio", "What is the ratio of 2019 to 2018 inventories?")["ok"])
        different_quarters = [
            source(period="Q4 2018", period_quote="Q4 2018"),
            source(period="Q1 2019", period_quote="Q1 2019"),
        ]
        self.assertTrue(check(different_quarters, "percent_change",
                              "What was the percentage change from Q4 2018 to Q1 2019?")["ok"])
        same_year = [source(label="Closing inventory"), source(label="Opening inventory")]
        self.assertTrue(check(same_year, "difference", "What was the inventory change in 2019?")["ok"])

    def test_unspecified_annual_change_uses_chronology_for_the_same_observed_row(self):
        new = source(value="150")
        old = source(period="2018", period_quote="2018", value="100")
        question = "What is the percentage change in inventories?"
        self.assert_issue(check([new, old], "percent_change", question), "operand_order")
        self.assertTrue(check([old, new], "percent_change", question)["ok"])
        self.assertTrue(check([new, {**old, "label": "Other assets"}], "percent_change", question)["ok"])
        reverse = "What is the percentage change from the latest period back to the prior period?"
        self.assertTrue(check([new, old], "percent_change", reverse)["ok"])

    def test_thousands_must_appear_as_a_scale_on_the_crop(self):
        item = source(scale="thousand", scale_quote="in thousands")
        args = ("Inventories in 2019?", {"operation": "read", "evidence": [item]}, {"r1"})
        for amount in ("1,609,000", "$1,000", "1.000", "000", "2,000s"):
            with self.subTest(amount=amount):
                self.assert_issue(check([{**item, "scale_quote": amount}]), "scale_conflict")
                self.assert_issue(validate_evidence(*args, ocr_by_region={"r1": ["2019", amount]}),
                                  "unconfirmed_scale")
        for heading in ("in thousands", "($000)", "£’000", "in 000s"):
            with self.subTest(heading=heading):
                self.assertTrue(check([{**item, "scale_quote": heading}])["ok"])
                self.assertTrue(validate_evidence(*args, ocr_by_region={"r1": ["2019", heading]})["ok"])
        self.assert_issue(validate_evidence(*args, ocr_by_region={"r1": ["2019", "Change in", "000"]}),
                          "unconfirmed_scale")

    def test_currency_prefixed_million_headings(self):
        for caption in ("$M", "€m", "(£m)"):
            item = source(scale_quote=caption)
            self.assertTrue(check([item])["ok"])
            result = validate_evidence("Inventories in 2019?", {"operation": "read", "evidence": [item]},
                                       {"r1"}, ocr_by_region={"r1": ["2019", caption]})
            self.assertTrue(result["ok"])
        for other_text in ("m", "SM", "$Market", "$15", "35 m"):
            self.assert_issue(check([source(scale_quote=other_text)]), "scale_conflict")

    def test_order_feedback_survives_an_independent_missing_scale(self):
        new = source(scale="thousand", scale_quote="thousand", value="1,609,000")
        old = {**new, "period": "2018", "period_quote": "2018", "value": "1,164,000"}
        result = validate_evidence("Percentage change in 2018 and 2019 inventories?",
                                   {"operation": "percent_change", "evidence": [new, old]}, {"r1"},
                                   ocr_by_region={"r1": ["2019", "2018", "1,609,000", "1,164,000"]})
        self.assert_issue(result, "operand_order")
        self.assert_issue(result, "unconfirmed_scale")
