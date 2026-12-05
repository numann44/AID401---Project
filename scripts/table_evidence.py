"""Corroborate the geometry of two annual monetary cells before cancelling their common scale."""
import re

from financial_tools import CURRENCIES, CalculationError, read_operand


QUALIFIER = re.compile(r"\b(?:thousands?|millions?|billions?|USD|CAD|AUD|NZD|HKD|SGD|EUR|GBP|JPY|CNY|mn|bn|percent|dollars?)\b"
                       r"|[$£€¥]\s*(?:k|m|mm|b|bn)\b|(?<![\w,.])000s?\b|['’]000|%", re.I)


def same_line(a, b):
    top, bottom = max(a[1], b[1]), min(a[3], b[3])
    return bottom - top > 0.5 * min(a[3] - a[1], b[3] - b[1])


def shared_currency_row(items, layout):
    """Return the OCR evidence only when two distinct year columns support the same basis."""
    if len(items) != 2 or not layout:
        return None
    first, second = items
    if (first["label"].casefold() != second["label"].casefold() or first["unit"] != second["unit"]
            or first["period"] == second["period"]
            or any(not re.fullmatch(r"(?:19|20)\d{2}", item["period"]) for item in items)):
        return None
    if any(i.get("scale") not in (None, "", "unknown", "thousand", "million", "billion") for i in items):
        return None
    scales = {i.get("scale") for i in items} - {None, "unknown"}
    if len(scales) > 1:
        return None
    rows = [r for r in layout if r["text"].casefold().strip() == first["label"].casefold().strip()]
    if len(rows) != 1:
        return None
    label = rows[0]["box"]
    headings = []
    for item in items:
        matches = [r for r in layout if r["text"].strip() == item["period"]
                   and r["box"][3] < label[1] and r["box"][0] > label[2]]
        if len(matches) != 1:
            return None
        headings.append(matches[0]["box"])
    if not same_line(*headings):
        return None
    centers = [(b[0] + b[2]) / 2 for b in headings]
    gap = abs(centers[0] - centers[1])
    if gap <= max(b[2] - b[0] for b in headings):
        return None
    # Reject column-specific scale or currency annotations above either source cell.
    if any(r["box"][0] > label[2] and r["box"][1] < label[3] and QUALIFIER.search(r["text"])
           for r in layout):
        return None
    bands = [[], []]
    for r in layout:
        box = r["box"]
        if box[0] <= label[2] or not same_line(label, box):
            continue
        x = (box[0] + box[2]) / 2
        col = min(range(2), key=lambda k: abs(x - centers[k]))
        if abs(x - centers[col]) >= gap / 2:
            return None
        bands[col].append(r)
    cells = []
    for item, band, center in zip(items, bands, centers):
        if not band:
            return None
        band.sort(key=lambda r: r["box"][0])
        printed = "".join(r["text"].strip() for r in band).replace(" ", "")
        symbol = printed.lstrip("(")[:1]
        if symbol not in CURRENCIES or item["unit"] not in CURRENCIES[symbol]:
            return None
        if not band[0]["box"][0] - gap * 0.1 <= center <= band[-1]["box"][2] + gap * 0.1:
            return None
        try:
            if read_operand(dict(item, scale="", value=printed)) != read_operand(dict(item, scale="")):
                return None
        except CalculationError:
            return None
        cells.append({"year": item["period"], "printed": printed, "symbol": symbol})
    if cells[0]["symbol"] != cells[1]["symbol"]:
        return None
    return {"region": first["region_id"], "row": rows[0]["text"], "cells": cells}
