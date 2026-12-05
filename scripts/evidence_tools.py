"""Read evidence from a single crop and check it without access to reference labels."""
import base64
import json
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

from financial_tools import CalculationError, OPERATIONS, calculate, read_operand
from table_evidence import shared_currency_row
from run_examples import ALIAS, SETTINGS, URL


PROMPT = """Extract source evidence from this image. First read the caption and sentences ABOVE the
table. Look for a parenthesis describing the size of ALL amounts. Then read the year headings,
the relevant row and its signed numbers. Report the following for EACH operand:
- scale_quote: copy the words giving the magnitude. Map a visible plural to the singular
  scale token (thousand, million, billion) and a visible % to percent. Apply a
  table-wide caption to every applicable row. A sentence above the table is source paragraph.
  Use unknown only when there is no visible scale. An explicitly unscaled count or ratio has scale "".
- unit_quote: copy the currency symbol or unit words separately. A $ sign elsewhere in the
  same column applies to the row: unit_quote="$", unit=dollar. A magnitude alone cannot identify
  a currency. Use amount for a monetary amount without a visible currency, rate for a percentage,
  and ratio for a multiple.
- period and period_quote: for a question about years, use only the four-digit year in BOTH
  fields. For a question about a month, quarter or day, quote the corresponding detail too.
  Transcribe only headings that can actually be seen. If no period is visible, leave BOTH
  period and period_quote empty, even when the question names a year. Use not_applicable only
  for genuinely time-independent quantities.
- label and value: transcribe the row/phrase, any distinguishing column qualifier, and number as
  printed. Keep commas, signs and parentheses. Keep partial evidence if context is missing.
Choose read for one direct value. For arithmetic put operands in operation order: difference
= minuend then subtrahend (ordinary change: new, old), ratio = numerator, denominator;
percent_change and percentage_point_change = old, new. Do not calculate. Question: """
GENERATION = {**SETTINGS, "max_tokens": 800}
TEXT = {"type": "string"}
FIELDS = {key: TEXT for key in ("label", "period", "period_quote", "value", "unit", "unit_quote",
                                "scale_quote")}
FIELDS["scale"] = {"enum": ["unknown", "", "thousand", "million", "billion", "percent"]}
FIELDS["scale_source"] = {"enum": ["unknown", "cell", "table_header", "paragraph"]}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["operation", "evidence"],
          "properties": {"operation": {"enum": ["read", *OPERATIONS, "unknown"]},
                         "evidence": {"type": "array", "items": {"type": "object",
                             "additionalProperties": False, "properties": FIELDS, "required": list(FIELDS)}}}}
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
ANNUAL_PERIOD = r"(?:FY\s*|fiscal(?:\s+year)?\s+)?((?:19|20)\d{2})\b"
BETWEEN_YEARS = re.compile(r"\b(from|to)\s+" + ANNUAL_PERIOD + r"\s+(to|from)\s+" + ANNUAL_PERIOD, re.I)
THOUSANDS = (r"\bthousands?\b|(?<![\w,.])000s\b|(?<![\w,.])['’]000s?\b"
             r"|\(\s*(?:[$£€]\s*)?000s?\s*\)|\bin\s+000s?\b(?![.,]\d)")
SCALE_MARKERS = {"thousand": THOUSANDS, "million": r"\bmillions?\b|\bmn\b|[$£€¥]\s*m\b",
                 "billion": r"\bbillions?\b|\bbn\b", "percent": r"%|\bper\s?cent(?:age)?\b"}
UNSCALED = re.compile(r"\b(?:ratio|times|multiple|shares?|counts?|units?|unscaled|dollars?|per share)\b|\d\s*[x×]\b", re.I)
UNIT_MARKERS = {"dollar": r"\$|\bdollars?\b", "rate": r"%|\b(?:percent(?:age)?|rate)\b",
                "ratio": r"\b(?:ratio|times|multiple)\b|\d\s*[x×]\b", "shares": r"\bshares?\b"}


def read_crop(question, crop_path, region_id):
    image = base64.b64encode(Path(crop_path).read_bytes()).decode("ascii")
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
               {"type": "text", "text": PROMPT + question}]
    payload = {"model": ALIAS, **GENERATION, "messages": [{"role": "user", "content": content}],
               "response_format": {"type": "json_schema", "json_schema": {
                   "name": "visual_evidence", "strict": True, "schema": SCHEMA}}}
    request = Request(URL + "/v1/chat/completions", json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    start = time.monotonic()
    with urlopen(request, timeout=300) as response:
        reply = json.load(response)
    choice = reply["choices"][0]
    raw = choice["message"]["content"]
    reading = None
    if choice.get("finish_reason") == "stop":
        try:
            candidate = json.loads(raw)
            if isinstance(candidate, dict) and isinstance(candidate.get("evidence"), list):
                for item in candidate["evidence"]:
                    item["region_id"] = region_id  # Bind the image actually sent.
                reading = candidate
        except (TypeError, ValueError):
            pass
    return {"raw": raw, "reading": reading, "region_id": region_id, "usage": reply.get("usage"),
            "finish_reason": choice.get("finish_reason"), "seconds": round(time.monotonic() - start, 3)}


def known(value):
    return isinstance(value, str) and value.strip().lower() not in ("", "unknown", "n/a")


def evidence_issues(item, region_ids):
    if not isinstance(item, dict):
        return [("invalid_record", "Expected a source record.")]
    issues = []
    if not known(item.get("region_id")) or item["region_id"] not in region_ids:
        issues.append(("unknown_region", "Identify a crop that was actually observed."))
    if not known(item.get("label")):
        issues.append(("missing_label", "Find the row label or identifying source phrase."))
    period, header = item.get("period"), item.get("period_quote")
    if not known(period) or (period != "not_applicable" and not known(header)):
        issues.append(("missing_period", "Find the header or phrase assigning the value to a period."))
    elif period != "not_applicable" and period.casefold() not in header.casefold():
        issues.append(("period_conflict", "The claimed period does not appear in its quoted header."))
    elif period != "not_applicable" and len(set(YEAR.findall(header))) > 1 and period != header:
        issues.append(("ambiguous_period", "Identify the specific column heading for this number."))

    unit, scale = item.get("unit"), item.get("scale")
    if not known(unit) or not known(item.get("unit_quote")):
        issues.append(("missing_unit", "Find the unit symbol or unit description in the crop."))
    elif unit in UNIT_MARKERS and not re.search(UNIT_MARKERS[unit], item["unit_quote"], re.I):
        issues.append(("unit_conflict", "The quoted unit does not support the reported unit."))
    quote = item.get("scale_quote")
    if (scale not in ("", *SCALE_MARKERS) or not known(quote)
            or item.get("scale_source") not in ("cell", "table_header", "paragraph")):
        issues.append(("missing_scale", "Find a visible cell, heading or phrase establishing the scale."))
    else:
        markers = {name for name, pattern in SCALE_MARKERS.items() if re.search(pattern, quote, re.I)}
        if (scale and markers != {scale}) or (not scale and markers):
            issues.append(("scale_conflict", "The quoted scale and reported magnitude disagree."))
        elif not scale and not UNSCALED.search(quote):
            issues.append(("missing_scale", "Find explicit evidence for an unscaled count, amount or ratio."))
    if not known(item.get("value")):
        issues.append(("missing_value", "Read the signed numeric value from the source."))
    if not issues:
        try:
            read_operand(item)
        except CalculationError as exc:
            issues.append((exc.code, str(exc)))
    return issues


def check_visible_anchors(item, lines):
    """Check whether other software can see the claimed year and magnitude in this crop."""
    if lines is None:
        return [("missing_ocr", "The selected region has no independent text reading.")]
    text = " ".join(lines)
    issues = []
    period = item.get("period")
    if known(period) and set(YEAR.findall(period)) - set(YEAR.findall(text)):
        issues.append(("unconfirmed_year", "The crop OCR could not confirm the claimed year."))
    scale = item.get("scale")
    if (isinstance(scale, str) and scale in SCALE_MARKERS
            and not any(re.search(SCALE_MARKERS[scale], line, re.I) for line in lines)):
        issues.append(("unconfirmed_scale", "The crop OCR could not confirm the claimed magnitude."))
    return issues


def expected_year_order(question, operation, items):
    """Determine the operand order only for a change between two identifiable annual periods."""
    if operation not in ("difference", "percent_change", "percentage_point_change") or len(items) != 2:
        return None
    if not re.search(r"\b(?:change[ds]?|growth|increase[ds]?|decrease[ds]?|grew|decline[ds]?)\b", question, re.I):
        return None
    observed = []
    for item in items:
        if not isinstance(item, dict) or not known(item.get("period")) or not known(item.get("period_quote")):
            return None
        period = re.fullmatch(ANNUAL_PERIOD, item["period"].strip(), re.I)
        if not period or set(YEAR.findall(item["period_quote"])) != {period[1]}:
            return None
        observed.append(period[1])
    asked = set(YEAR.findall(question))
    if len(set(observed)) != 2 or not asked.issubset(observed):
        return None
    if not asked:
        first, second = items
        same_row = (known(first.get("label")) and known(second.get("label"))
                    and first["label"].strip().casefold() == second["label"].strip().casefold()
                    and known(first.get("region_id")) and first["region_id"] == second.get("region_id"))
        directional_words = r"\b(?:from|to|back|relative|versus|compared|prior|previous|latest|earlier|later)\b"
        if operation != "percent_change" or not same_row or re.search(directional_words, question, re.I):
            return None
    start, end = sorted(observed)
    direction = BETWEEN_YEARS.search(question)
    if direction and direction[1].lower() != direction[3].lower():
        start, end = direction[2], direction[4]
        if direction[1].lower() == "to":
            start, end = end, start
    expected = [end, start] if operation == "difference" else [start, end]
    return expected if expected != observed else None


def calculation_operands(items, validation):
    if "shared_scale" in validation:
        # A common multiplier of one represents the ratio of the printed values.
        return [{**item, "scale": ""} for item in items]
    return items


def validate_evidence(question, reading, region_ids, *, ocr_by_region=None, layout_by_region=None):
    """Return actionable feedback, optionally corroborating year and magnitude from crop OCR."""
    issues = []

    def add(code, message, index=None):
        issues.append({"code": code, "message": message, "operand": index})

    if not isinstance(reading, dict) or not isinstance(reading.get("evidence"), list):
        add("invalid_reading", "Request a complete structured evidence reading.")
        return {"ok": False, "issues": issues}
    op, items = reading.get("operation"), reading["evidence"]
    if op not in ("read", *OPERATIONS):
        add("missing_operation", "Identify the operation required by the question.")
    if not items or (op == "read" and len(items) != 1):
        add("invalid_arity", "Identify one source for a direct reading and all operands for a calculation.")
    for index, item in enumerate(items):
        for code, message in evidence_issues(item, region_ids):
            add(code, message, index)
        if ocr_by_region is not None and isinstance(item, dict) and known(item.get("region_id")):
            for code, message in check_visible_anchors(item, ocr_by_region.get(item["region_id"])):
                add(code, message, index)
    validation = {}
    if (op == "percent_change" and layout_by_region and issues and len(items) == 2
            and all(i["code"] in {"missing_scale", "unconfirmed_scale"} for i in issues)
            and items[0]["region_id"] == items[1]["region_id"]):
        proof = shared_currency_row(items, layout_by_region.get(items[0]["region_id"]))
        if proof:
            validation["shared_scale"] = proof
            issues.clear()
    operands = calculation_operands(items, validation)
    order = expected_year_order(question, op, items)
    if order:
        add("operand_order", f"For {op}, supply {order[0]} first, then {order[1]}.")
    if not issues:
        seen = {}
        for index, item in enumerate(operands):
            key = tuple(item[k].strip().casefold() for k in ("region_id", "label", "period"))
            value = read_operand(item)
            if key in seen:
                add("conflicting_record" if seen[key] != value else "duplicate_record",
                    "Distinguish the source cells or column qualifiers for these operands.", index)
            seen[key] = value
        years = [set(YEAR.findall(item["period"])) for item in items]
        asked = set(YEAR.findall(question))
        missing = asked.difference(*years)
        if missing:
            add("missing_requested_period", "Locate the requested period(s): " + ", ".join(sorted(missing)))
        if op != "read":
            feasibility = calculate(op, operands)
            if not feasibility["ok"]:
                add(**feasibility["error"])
    return {"ok": not issues, "issues": issues, **validation}
