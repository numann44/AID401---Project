"""Decimal-text financial calculator. The caller selects the operation and operand order."""
import json
import re
import sys
from decimal import Decimal
from fractions import Fraction
from statistics import mean


AMOUNT_SCALES = {"": 1, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
RATE_SCALES = {"": 1, "percent": Fraction(1, 100)}
NUMBER = re.compile(r"[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+)")
CURRENCIES = {"$": {"dollar", "USD", "CAD", "AUD", "NZD", "HKD", "SGD"},
              "€": {"EUR"}, "£": {"GBP"}, "¥": {"JPY", "CNY"}}


class CalculationError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read_operand(operand):
    if not isinstance(operand, dict):
        raise CalculationError("missing_input", "Each operand must contain value, period, unit and scale.")
    for field in ("value", "period", "unit", "scale"):
        if not isinstance(operand.get(field), str) or (field != "scale" and not operand[field].strip()):
            raise CalculationError("missing_input", f"Missing or invalid operand field: {field}")
    unit, scale = operand["unit"], operand["scale"]
    factors = RATE_SCALES if unit == "rate" else AMOUNT_SCALES
    if scale not in factors:
        raise CalculationError("invalid_scale", f"Invalid scale {scale!r} for {unit!r}.")

    value = operand["value"].strip().replace("−", "-")
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1].strip()
    if value[:1] in CURRENCIES:
        if unit not in CURRENCIES[value[0]]:
            raise CalculationError("incompatible_units", "Currency symbol conflicts with operand unit.")
        value = value[1:].strip()
    if value.endswith("%"):
        if (unit, scale) != ("rate", "percent"):
            raise CalculationError("invalid_scale", "A printed % requires unit rate and scale percent.")
        value = value[:-1].strip()
    if not NUMBER.fullmatch(value) or (negative and value[0] in "+-"):
        raise CalculationError("invalid_number", "Use a finite English-format number from the source.")
    amount = Fraction(Decimal(value.replace(",", "")))
    return (-amount if negative else amount) * factors[scale]


def difference(values):
    return values[0] - values[1]


def ratio(values):
    numerator, denominator = values
    if denominator == 0:
        raise CalculationError("zero_denominator", "A nonzero denominator is required.")
    return numerator / denominator


def percent_change(values):
    old, new = values
    return ratio((new - old, old)) * 100


def percentage_point_change(values):
    old, new = values
    return (new - old) * 100


OPERATIONS = {"sum": sum, "average": mean, "difference": difference, "ratio": ratio,
              "percent_change": percent_change, "percentage_point_change": percentage_point_change}


def format_result(value, places):
    # Fraction.__round__ uses exact ties-to-even; Decimal's string constructor is context-independent.
    integer = round(value * 10**places)
    text = format(Decimal(f"{integer}e-{places}"), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def calculate(operation, operands, *, output_scale=None, places=2):
    """Return a JSON-ready answer or an error code. Numbers are supplied as printed strings."""
    try:
        if not isinstance(operation, str) or operation not in OPERATIONS:
            raise CalculationError("unknown_operation", f"Unsupported operation: {operation!r}")
        if not isinstance(operands, list) or not operands:
            raise CalculationError("missing_input", "Provide at least one operand.")
        if operation not in ("sum", "average") and len(operands) != 2:
            raise CalculationError("invalid_arity", f"{operation} requires exactly two operands.")
        if type(places) is not int or places < 0:
            raise CalculationError("invalid_precision", "places must be a nonnegative integer.")
        values = [read_operand(operand) for operand in operands]
        unit = operands[0]["unit"]
        if any(operand["unit"] != unit for operand in operands):
            raise CalculationError("incompatible_units", "The operands must have the same unit.")
        if operation == "percentage_point_change" and unit != "rate":
            raise CalculationError("incompatible_units", "Percentage-point change requires two rates.")

        result = OPERATIONS[operation](values)
        if operation in ("percent_change", "percentage_point_change"):
            unit, scale = ("rate", "percent") if operation == "percent_change" else ("percentage_point", "")
            if output_scale is not None and output_scale != scale:
                raise CalculationError("invalid_scale", f"{operation} requires output scale {scale!r}.")
        else:
            scale = operands[0]["scale"] if output_scale is None else output_scale
            factors = RATE_SCALES if unit == "rate" else AMOUNT_SCALES
            if operation == "ratio":
                scale = "" if output_scale is None else output_scale
                unit, factors = ("rate" if scale == "percent" else "ratio"), RATE_SCALES
            if not isinstance(scale, str) or scale not in factors:
                raise CalculationError("invalid_scale", f"Invalid output scale for {unit}.")
            result /= factors[scale]
        return {"ok": True, "answer": format_result(result, places), "unit": unit, "scale": scale}
    except CalculationError as error:
        return {"ok": False, "error": {"code": error.code, "message": str(error)}}


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("Expected a JSON object.")
        output = calculate(**request)
    except (ValueError, TypeError) as error:
        output = {"ok": False, "error": {"code": "invalid_request", "message": str(error)}}
    print(json.dumps(output))
    sys.exit(0 if output["ok"] else 1)
