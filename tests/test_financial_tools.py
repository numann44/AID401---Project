import unittest

from scripts.financial_tools import calculate


def operand(value, period="2019", unit="USD", scale=""):
    return {"value": value, "period": period, "unit": unit, "scale": scale}


class FinancialToolsTests(unittest.TestCase):
    def assert_result(self, result, answer, unit, scale):
        self.assertEqual(result, {"ok": True, "answer": answer, "unit": unit, "scale": scale})

    def assert_error(self, result, code):
        self.assertFalse(result["ok"])
        self.assertNotIn("answer", result)
        self.assertEqual(result["error"]["code"], code)

    def test_kemet_difference_is_new_minus_old(self):
        values = [operand("977", "2019", scale="thousand"), operand("2,870", "2018", scale="thousand")]
        self.assert_result(calculate("difference", values), "-1893", "USD", "thousand")

    def test_bce_percent_change_uses_old_value_as_denominator(self):
        values = [operand("758", "2018", unit="table_unit"), operand("948", "2019", unit="table_unit")]
        self.assert_result(calculate("percent_change", values), "25.07", "rate", "percent")

    def test_add_two_compatible_scales(self):
        values = [operand("1", scale="million"), operand("250", scale="thousand")]
        self.assert_result(calculate("sum", values, output_scale="million"), "1.25", "USD", "million")

    def test_relative_change_and_percentage_point_change(self):
        rates = [operand("10%", "2018", "rate", "percent"), operand("0.12", "2019", "rate", "")]
        self.assert_result(calculate("percent_change", rates), "20", "rate", "percent")
        self.assert_result(calculate("percentage_point_change", rates), "2", "percentage_point", "")
        self.assert_error(calculate("percentage_point_change", [operand("10"), operand("12")]),
                          "incompatible_units")

    def test_undefined_denominators(self):
        self.assert_error(calculate("ratio", [operand("1"), operand("0")]), "zero_denominator")
        self.assert_error(calculate("percent_change", [operand("0"), operand("1")]), "zero_denominator")

    def test_incompatible_dimensions_and_currencies(self):
        for unit in ("shares", "EUR"):
            with self.subTest(unit=unit):
                self.assert_error(calculate("sum", [operand("5"), operand("3", unit=unit)]),
                                  "incompatible_units")

    def test_average_keeps_precision_until_last_step(self):
        values = [operand("($1,000.015)"), operand("1,000.045")]
        self.assert_result(calculate("average", values, places=3), "0.015", "USD", "")
        self.assert_result(calculate("average", values), "0.02", "USD", "")

    def test_ratio_returns_unscaled_or_requested_percent(self):
        values = [operand("250", scale="thousand"), operand("1", scale="million")]
        self.assert_result(calculate("ratio", values), "0.25", "ratio", "")
        self.assert_result(calculate("ratio", values, output_scale="percent"), "25", "rate", "percent")

    def test_no_silent_coercion_of_missing_or_invalid_evidence(self):
        for key in ("value", "period", "unit", "scale"):
            row = operand("3")
            del row[key]
            with self.subTest(field=key):
                self.assert_error(calculate("sum", [row]), "missing_input")
        for text in ("1,00", "NaN", "—", "(−12)", "1 + 1"):
            with self.subTest(value=text):
                self.assert_error(calculate("sum", [operand(text)]), "invalid_number")
        self.assert_error(calculate("sum", [operand("10%")]), "invalid_scale")
        self.assert_error(calculate("sum", [operand("€5")]), "incompatible_units")
        self.assert_error(calculate("ratio", [operand("10")]), "invalid_arity")
        self.assert_error(calculate("sum", []), "missing_input")
        self.assert_error(calculate("sum", [operand("10")], output_scale="percent"), "invalid_scale")
        self.assert_error(calculate("sum", [operand("10")], places=-1), "invalid_precision")
        self.assert_error(calculate("unsupported", [operand("10")]), "unknown_operation")


if __name__ == "__main__":
    unittest.main()
