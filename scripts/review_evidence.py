"""Check visual source pointers against the OCR geometry of the selected region."""

import re
from fractions import Fraction
from decimal import Decimal

from evidence_tools import SCALE_MARKERS, YEAR, expected_year_order
from financial_tools import OPERATIONS, calculate, read_operand, CalculationError
from table_evidence import same_line

TOKEN = re.compile(
    r"(?<![\d,.])(?:\([\s$€£¥]*\d+(?:,\d{3})*(?:\.\d+)?\s*\)|[-−+]?\s*[$€£¥]?\s*\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|[.,]\d)"
)
COUNT_UNITS = re.compile(
    r"\b(number|no\.|shares?|rights?|employees?|units?|tonnes?|tons?|tons? of|count|dollars?|per share)\b", re.I
)
RELATIVE = {"percent_change", "ratio"}
PERCENT_OF = re.compile(r"\bas\s+(?:a\s+)?(?:percentage|percent)\s+of\b", re.I)
SCALES = ("", "thousand", "million", "billion", "percent")


def accounting_text(text):
    """Retain an opening accounting minus when OCR drops only the closing parenthesis."""
    stripped = text.strip()
    if re.fullmatch(r"\(\s*[$€£¥]?\s*\d+(?:,\d{3})*(?:\.\d+)?", stripped):
        return stripped + ")"
    return text


def number(text):
    cleaned = re.sub(r"[\s,$£€¥%]", "", text).replace("−", "-")
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", cleaned):
        return None
    return Fraction(Decimal(cleaned))


def at(layout, index):
    if type(index) is not int or not 0 <= index < len(layout):
        raise ValueError("A required source pointer does not identify an OCR line.")
    return layout[index]


def horizontal_center(box):
    return (box[0] + box[2]) / 2


def contains_scale(text, scale):
    markers = {key for key, pattern in SCALE_MARKERS.items() if re.search(pattern, text, re.I)}
    if scale:
        return markers == {scale}
    return not markers and bool(COUNT_UNITS.search(text))


def cell(layout, entry, relative):
    printed = number(entry["printed"])
    value = at(layout, entry["value_id"])
    line = accounting_text(value["text"]) if entry["kind"] == "table" else value["text"]
    if printed is None or printed not in [number(m.group()) for m in TOKEN.finditer(line)]:
        raise ValueError("The selected value line does not contain the signed operand.")
    row = at(layout, entry["row_id"])
    period = at(layout, entry["period_id"]) if entry["period_id"] >= 0 else None
    col = at(layout, entry["column_id"]) if entry["column_id"] >= 0 else None
    source = at(layout, entry["scale_id"]) if entry["scale_id"] >= 0 else None
    year = entry["period"].strip()
    if year and (not period or year.lower() not in period["text"].lower()):
        raise ValueError("The cited period is absent.")
    if entry["kind"] == "table":
        vb = value["box"]
        if not same_line(row["box"], vb) or (
            row is not value and horizontal_center(row["box"]) >= horizontal_center(vb)
        ):
            raise ValueError("The value does not align with the selected row label.")
        if len(list(TOKEN.finditer(value["text"]))) != 1:
            raise ValueError("Multiple numeric cells share this OCR line.")
        peers = [
            horizontal_center(o["box"])
            for o in layout
            if o is not value and o is not row and same_line(vb, o["box"]) and TOKEN.search(o["text"])
        ]
        center = horizontal_center(vb)
        gap = min((abs(center - x) for x in peers), default=0.24)
        margin = min(0.085, max(0.018, gap * 0.45))
        for heading in [h for h in (col, period) if h]:
            hb = heading["box"]
            if hb[1] >= vb[3] or center < hb[0] - margin or center > hb[2] + margin:
                raise ValueError("The numeric cell does not align with its column heading.")
    else:
        # A caption from a different part of a page cannot establish the unit of a sentence.
        if any(abs(h["box"][1] - value["box"][1]) > 0.16 for h in (row, period, source) if h):
            raise ValueError("The sentence and the cited evidence are separated.")
    scale = entry["scale"]
    if scale == "unknown" and relative:
        pass
    elif scale not in SCALES or not source or not contains_scale(source["text"], scale):
        raise ValueError("The cited caption or sentence does not establish the magnitude.")
    if source and entry["kind"] == "table" and source["box"][1] > value["box"][3] + 0.025:
        raise ValueError("The cited magnitude is below a different part of the table.")
    return dict(
        value=entry["printed"],
        scale=scale,
        unit=entry["unit"],
        period=year or "not_applicable",
        label=row["text"],
        period_quote=period["text"] if period else "",
        column=col["text"] if col else "",
        scale_quote=source["text"] if source else "",
        value_text=value["text"],
    )


def verify(question, reply, layout, region_id):
    try:
        if not reply or reply.get("status") != "supported":
            raise ValueError("The visual reading requests additional evidence.")
        op = reply["operation"]
        entries = reply["operands"]
        if not entries or (op == "read" and len(entries) != 1):
            raise ValueError("The operation and number of selected source values disagree.")
        operands = [dict(cell(layout, e, op in RELATIVE), region_id=region_id) for e in entries]
        if len({(e["value_id"], number(e["printed"])) for e in entries}) != len(entries):
            raise ValueError("The same source value was selected twice.")
        if set(YEAR.findall(question)) - {y for o in operands for y in YEAR.findall(o["period"])}:
            raise ValueError("A requested year lacks source evidence.")
        if expected_year_order(question, op, operands):
            raise ValueError("The proposed operands reverse the requested annual change.")
        if op == "read":
            o = operands[0]
            if PERCENT_OF.search(question) and o["scale"] != "percent":
                raise ValueError("The requested share requires a percentage or its numerator and denominator.")
            read_operand(o)
            amount = number(o["value"])
            as_decimal = Decimal(amount.numerator) / Decimal(amount.denominator)
            return {"ok": True, "operands": operands, "prediction": [format(as_decimal, "f"), o["scale"]]}
        if op not in OPERATIONS or len(operands) < 2:
            raise ValueError("A calculation requires the requested operation and distinct source values.")
        if any(o["scale"] == "unknown" for o in operands):
            if (
                op not in RELATIVE
                or len(operands) != 2
                or not all(e["kind"] == "table" and e["scale"] == "unknown" for e in entries)
                or entries[0]["row_id"] != entries[1]["row_id"]
                or entries[0]["period_id"] == entries[1]["period_id"]
                or min(e["period_id"] for e in entries) < 0
                or operands[0]["unit"] != operands[1]["unit"]
            ):
                raise ValueError("No common basis for cancelling an unknown magnitude.")
            # Separate column-specific magnitude captions from currency signs on other data rows.
            currencies = []
            for e in entries:
                value_line = at(layout, e["value_id"])
                vb = value_line["box"]
                markers = set(re.findall(r"[$£€¥]", value_line["text"]))
                for line in layout:
                    b = line["box"]
                    if b[3] > vb[1] or not b[0] <= horizontal_center(vb) <= b[2]:
                        continue
                    if re.search(
                        r"%|[$€£¥]\s*(?:m|k|bn)\b|\b(?:thousands?|millions?|billions?|USD|CAD|EUR|GBP)\b",
                        line["text"],
                        re.I,
                    ):
                        raise ValueError("A column has its own currency or scale qualifier.")
                    markers.update(re.findall(r"[$£€¥]", line["text"]))
                currencies.append(markers)
            if currencies[0] != currencies[1] or len(currencies[0]) > 1:
                raise ValueError("The two columns use different currency evidence.")
            operands = [dict(o, scale="") for o in operands]
        return {"ok": True, "operands": operands, "operation": op}
    except (ValueError, KeyError, TypeError, CalculationError) as e:
        return {"ok": False, "reason": str(e)}


def execute(checked, requested_scale):
    result = calculate(
        checked["operation"],
        checked["operands"],
        output_scale=None if requested_scale == "auto" else requested_scale,
    )
    return {**result, "prediction": [result["answer"], result["scale"]]} if result["ok"] else result


def requested_column_conflict(question, working, checked, parsed, draft):
    """A different direct value cannot discard a named column shared by the question and draft."""
    if parsed["operation"] != "read" or parsed["operands"][0]["kind"] != "table" or draft[0] is None:
        return None
    if number(str(draft[0])) == number(checked["prediction"][0]):
        return None
    quoted = re.findall(r"""\bcolumn\s+(?:for\s+|under\s+|named\s+)?['“"]([^'”"]+)['”"]""", working, re.I)
    quoted += re.findall(r"""['“"]([^'”"]+)['”"]\s+column\b""", working, re.I)
    words = lambda text: set(re.findall(r"[a-z]{3,}", text.lower()))
    actual = words(checked["operands"][0]["column"])
    for heading in quoted:
        asked = words(heading) & words(question) - {"the", "and", "for", "fiscal", "year", "ended", "total"}
        if asked and not asked.issubset(actual):
            return "The proposed replacement does not cite the column named in the question and draft."
    return None


def percentage_working(question, working, layout):
    """Recover an explicit relative-change formula only when both values align on a named annual row."""
    if not re.search(
        r"\b(percent(?:age)?|%)\s*(?:change|increase|decrease|growth)|\bpercentage\b", question, re.I
    ):
        return None
    digits = r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)"
    formula = re.compile(
        r"\(\s*\(\s*\$?"
        + digits
        + r"\s*-\s*\$?"
        + digits
        + r"\s*\)\s*/\s*\$?"
        + digits
        + r"\s*\)\s*[*×]\s*100\b"
    )
    matches = list(formula.finditer(working))
    if len(matches) != 1:
        return None
    new, old, divisor = (number(t) for t in matches[0].groups())
    if old != divisor or old == new or old == 0:
        return None
    ids = []
    for value in (old, new):
        found = [
            i
            for i, line in enumerate(layout)
            if [number(t.group()) for t in TOKEN.finditer(line["text"])] == [value]
        ]
        if len(found) != 1:
            return None
        ids.append(found[0])
    vb = [layout[i]["box"] for i in ids]
    if not same_line(*vb):
        return None
    left = min(b[0] for b in vb)
    question_words = set(re.findall(r"[a-z]{3,}", question.casefold()))
    stop = {"the", "and", "for", "net", "was", "what", "other", "total", "value", "were", "from"}
    labels = [
        i
        for i, r in enumerate(layout)
        if r["box"][2] < left
        and same_line(r["box"], vb[0])
        and set(re.findall(r"[a-z]{3,}", r["text"].casefold())) - stop
        and (set(re.findall(r"[a-z]{3,}", r["text"].casefold())) - stop).issubset(question_words)
    ]
    if len(labels) != 1:
        return None
    entries = []
    years = []
    for value_id, value_text in zip(ids, (matches[0][2], matches[0][1])):
        box = layout[value_id]["box"]
        x = horizontal_center(box)
        headers = [
            i
            for i, r in enumerate(layout)
            if YEAR.fullmatch(r["text"].strip())
            and r["box"][3] <= box[1]
            and r["box"][0] - 0.035 <= x <= r["box"][2] + 0.035
        ]
        if len(headers) != 1:
            return None
        idx = headers[0]
        years.append(layout[idx]["text"].strip())
        entries.append(
            dict(
                kind="table",
                printed=value_text,
                value_id=value_id,
                row_id=labels[0],
                period_id=idx,
                column_id=idx,
                period=years[-1],
                scale="unknown",
                scale_id=-1,
                unit="amount",
            )
        )
    if years[0] >= years[1] or not same_line(
        layout[entries[0]["period_id"]]["box"], layout[entries[1]["period_id"]]["box"]
    ):
        return None
    return {
        "status": "supported",
        "operation": "percent_change",
        "operands": entries,
        "output_scale": "percent",
        "observation": "The draft specifies the operation and operands; OCR locates both under annual headings on the requested row.",
    }
