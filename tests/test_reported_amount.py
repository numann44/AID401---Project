from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from verify_reported_changes import quoted_amount


def example():
    quote = "Operating expenses fell by €3.7 million in 2021"
    item = dict(label=quote, unit="EUR", period="2021", scale="million", value="3.7",
                scale_source="paragraph", region_id="p")
    inspection = {"observation": {"region_id": "p", "reading": {"operation": "difference", "evidence": [item]}},
                  "ocr": {"lines": ["Operating expenses fell by", "€3.7 million in 2021."]},
                  "crop": {"crop_path": "crop.png", "sha256": "hash"}}
    event = {"inspection": inspection, "feedback": {"validation": {"issues": [{"code": "invalid_arity"}]}}}
    return {"question": "How far did operating expenses fall in 2021?", "prediction": [None, ""],
            "tools_used": 4, "trace": [event]}


class ReportedAmountTests(unittest.TestCase):
    def test_exact_quote_can_be_presented_for_semantic_confirmation(self):
        self.assertEqual(quoted_amount(example())["prediction"], ["3.7", "million"])

    def test_uncorroborated_currency_year_and_numbers_are_not_candidates(self):
        for field, value in (("unit", "GBP"), ("value", "37"), ("scale", "billion"), ("region_id", "other")):
            trace = example()
            trace["trace"][0]["inspection"]["observation"]["reading"]["evidence"][0][field] = value
            self.assertIsNone(quoted_amount(trace))
        trace = example()
        trace["question"] = "How far did operating expenses fall in 2018?"
        self.assertIsNone(quoted_amount(trace))
        trace = example()
        trace["trace"][0]["inspection"]["ocr"]["lines"] = ["Sales rose €3.7 million in 2021."]
        self.assertIsNone(quoted_amount(trace))

    def test_multiple_amounts_ambiguous_sign_and_exhausted_budget_are_rejected(self):
        for quote in ("Operating expenses changed from €3.7 million to €3.0 million in 2021",
                      "Operating expenses changed by (€3.7 million) in 2021"):
            trace = example()
            inspected = trace["trace"][0]["inspection"]
            inspected["ocr"]["lines"] = [quote]
            inspected["observation"]["reading"]["evidence"][0]["label"] = quote
            self.assertIsNone(quoted_amount(trace))
        trace = example()
        trace["tools_used"] = 5
        self.assertIsNone(quoted_amount(trace))
