"""Resolve model-transcribed row, column and unit quotations to OCR coordinates."""

import re
from review_evidence import (
    PERCENT_OF,
    RELATIVE,
    TOKEN,
    accounting_text,
    cell,
    contains_scale,
    number,
    same_line,
    horizontal_center,
    verify,
)
from evidence_tools import SCALE_MARKERS

WORD = re.compile(r"[^\W_]+", re.UNICODE)
CAPTION = re.compile(
    r"\b(?:in|expressed as|reported as)\s+(?:(?:U\.S\.|US|Canadian)\s+)?(?:thousands?|millions?|billions?|percent(?:ages?)?|tonnes?|tons?|units?|dollars?|(?:['’]?000s?))\b"
    r"|^\s*\(?\s*(?:(?:[$£€¥]|USD|CAD|GBP|EUR)\s*)?(?:thousands?|millions?|billions?|['’]000s?|%|per share)\s*\)?\s*$"
    r"|^\s*\(?\s*(?:number|no\.)\s+of\s+(?:[\w-]+\s+){0,3}(?:shares?|rights?|units?|employees?)\b"
    r"|^\s*\(?\s*(?:[$£€¥]\s*[mkb]|(?:in\s+)?000s?)\s*\)?\s*$",
    re.I,
)


def normalized(text):
    return " ".join(WORD.findall(text.casefold()))


def row_name(text):
    return normalized(re.sub(r"(?:\(\d{1,2}\)|[¹²³⁴⁵⁶⁷⁸⁹])\s*[.·… ]*$", "", text.strip()))


def quotes(text, fragment):
    whole, part = normalized(text), normalized(fragment)
    return bool(part) and (" " + part + " ") in (" " + whole + " ")


def numeric_lines(layout, printed):
    expected = number(printed)
    if expected is None:
        return []
    return [
        i
        for i, o in enumerate(layout)
        if expected in [number(t.group()) for t in TOKEN.finditer(accounting_text(o["text"]))]
    ]


def title_ids(layout, quote, value, is_table):
    if not quote.strip():
        return [-1]
    matches = []
    for i, line in enumerate(layout):
        if not quotes(line["text"], quote):
            continue
        if is_table and line["box"][1] > value["box"][1]:
            continue
        matches.append(i)
    return matches


def caps(layout, entry, value, row):
    """A table-wide correction requires explicit caption language or a nearby column unit."""
    vbox = value["box"]
    source = entry["scale_quote"].strip()
    if entry["kind"] == "table" and contains_scale(value["text"], "percent"):
        if len(list(TOKEN.finditer(value["text"]))) == 1 and re.fullmatch(r"[\d\s.,()%+−-]+", value["text"]):
            return [(entry["value_id"], "percent")]
    candidates = []
    for i, line in enumerate(layout):
        t, b = line["text"], line["box"]
        if entry["kind"] == "prose":
            if abs(b[1] - vbox[1]) > 0.12 or not source or not quotes(t, source):
                continue
            # A scale for a different amount in the same sentence cannot prove this value's scale.
            if re.search(r"\d", t) and number(entry["printed"]) not in [
                number(n.group()) for n in TOKEN.finditer(t)
            ]:
                continue
        else:
            if b[1] > vbox[3] + 0.02 or not CAPTION.search(t):
                continue
            if (len(t) > 100 or re.search(r"\d", t)) and not re.search(
                r"\b(in|expressed in|reported in)\s+(?:thousands?|millions?|billions?|tonnes?)\b", t, re.I
            ):
                if i != entry.get("value_id") and not re.fullmatch(r".*(?:['’]000s?|\b000s|%).*", t):
                    continue
            if b[0] > row["box"][2] + 0.04 and not b[0] - 0.065 <= horizontal_center(vbox) <= b[2] + 0.065:
                continue
        markers = {s for s in SCALE_MARKERS if contains_scale(t, s)}
        if not markers and contains_scale(t, ""):
            markers = {""}
        if len(markers) != 1:
            continue
        marker = next(iter(markers))
        # A table caption and a number caption inside unrelated prose have different scope.
        exact = bool(source and quotes(t, source))
        if not exact and not CAPTION.search(t):
            continue
        candidates.append((0 if exact else 1, abs(vbox[1] - b[1]), i, marker))
    if not candidates:
        return []
    candidates.sort()
    best = candidates[0]
    if any(c[0] == best[0] and abs(c[1] - best[1]) < 0.07 and c[3] != best[3] for c in candidates):
        return []
    return [(best[2], best[3])]


def resolve_operand(layout, entry, relative=False):
    table = entry["kind"] == "table"
    results = {}
    for vi in numeric_lines(layout, entry["printed"]):
        value = layout[vi]
        if table:
            row_ids = [
                i
                for i, r in enumerate(layout)
                if row_name(r["text"]) == row_name(entry["row"]) and same_line(r["box"], value["box"])
            ]
        else:
            row_ids = (
                [vi]
                if quotes(value["text"], entry["row"])
                else [
                    i
                    for i, r in enumerate(layout)
                    if quotes(r["text"], entry["row"]) and abs(r["box"][1] - value["box"][1]) <= 0.07
                ]
            )
        for ri in row_ids:
            periods = title_ids(layout, entry["period"], value, table)
            columns = title_ids(layout, entry["column"], value, table) if table else [-1]
            scales = caps(layout, dict(entry, value_id=vi), value, layout[ri])
            if not scales and (entry["scale"] == "unknown" or relative):
                scales = [(-1, "unknown")]
            for pi in periods:
                for ci in columns:
                    for si, scale in scales:
                        e = {
                            **entry,
                            "value_id": vi,
                            "row_id": ri,
                            "period_id": pi,
                            "column_id": ci,
                            "scale_id": si,
                            "scale": scale,
                        }

                        try:
                            cell(layout, e, True)
                        except (ValueError, KeyError):
                            continue
                        # Duplicate OCR witnesses for the same cell and scale are the same numeric claim.
                        results[(vi, ri, scale)] = e
    if len(results) != 1:
        raise ValueError("Cannot uniquely bind the quoted value to its row, period, column and unit.")
    return next(iter(results.values()))


def resolve(question, reading, layout, region):
    if not reading or reading.get("status") != "supported":
        return None, {"ok": False, "reason": "The visual reader requests additional source context."}
    try:
        entries = [resolve_operand(layout, e, reading["operation"] in RELATIVE) for e in reading["operands"]]
    except (KeyError, ValueError, TypeError) as exc:
        return None, {"ok": False, "reason": str(exc)}
    if reading["operation"] == "read" and len(entries) > 1:
        # Repeated observations of the very same source cell represent one direct reading.
        fields = ("kind", "row_id", "value_id", "period_id", "column_id", "scale", "unit")
        if len({tuple(e[k] for k in fields) + (number(e["printed"]),) for e in entries}) == 1:
            entries = entries[:1]
    parsed = {**reading, "operands": entries}
    if parsed["operation"] == "ratio" and PERCENT_OF.search(question):
        parsed["output_scale"] = "percent"
    for e in entries:
        label = normalized(e["row"])
        if (
            label.startswith("total ")
            and "total" not in normalized(question).split()
            and quotes(question, label[6:])
            and any(normalized(o["text"]) == label[6:] for o in layout)
        ):
            return None, {
                "ok": False,
                "reason": "A component row requested by name is visible, but the proposed cell is from its total.",
            }
    checked = verify(question, parsed, layout, region)
    if (
        checked.get("reason") == "The proposed operands reverse the requested annual change."
        and len(entries) == 2
    ):
        ordered = {**parsed, "operands": list(reversed(entries))}
        fixed = verify(question, ordered, layout, region)
        if fixed["ok"]:
            fixed["ordering"] = (
                "Reordered the two verified annual values to match the direction in the question."
            )
            return ordered, fixed
    return parsed, checked
