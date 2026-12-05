"""Bind proposed monetary amounts to explicit magnitudes and following years in one paragraph."""

import re

from annual_table import GRAMMAR_WORDS
from review_evidence import YEAR, number, verify
from review_quotes import normalized

AMOUNT = re.compile(
    r"(?P<currency>[$£€¥])\s*(?P<number>[-−]?\d+(?:,\d{3})*(?:\.\d+)?)\s+"
    r"(?P<scale>thousand|million|billion)\b",
    re.I,
)
SENTENCE_END = re.compile(r"[.!?](?=\s|$)")


def adjacent(a, b):
    box, other = a["box"], b["box"]
    height = max(box[3] - box[1], other[3] - other[1])
    return abs(box[0] - other[0]) <= 0.045 and -0.25 * height <= other[1] - box[3] <= 1.25 * height


def paragraphs(layout):
    lines = sorted(range(len(layout)), key=lambda i: (layout[i]["box"][1], layout[i]["box"][0]))
    block = []
    for i in lines:
        if len(layout[i]["text"].split()) < 4 or (block and not adjacent(layout[block[-1]], layout[i])):
            if block:
                yield block
            block = []
        if len(layout[i]["text"].split()) >= 4:
            block.append(i)
    if block:
        yield block


def candidates(block, layout):
    text = ""
    starts = []
    for i in block:
        starts.append((len(text), i))
        text += layout[i]["text"] + " "
    amounts = list(AMOUNT.finditer(text))
    for n, match in enumerate(amounts):
        line = max(i for i, (start, _) in enumerate(starts) if start <= match.start())
        value_id = starts[line][1]
        if match.end() > starts[line][0] + len(layout[value_id]["text"]):
            continue
        end = min(match.end() + 115, amounts[n + 1].start() if n + 1 < len(amounts) else len(text))
        tail = SENTENCE_END.split(text[match.end() : end], maxsplit=1)[0]
        dates = list(YEAR.finditer(tail))
        if len(dates) != 1:
            continue
        pos = match.end() + dates[0].start()
        year_id = next(i for start, i in reversed(starts) if start <= pos)
        yield {
            "kind": "prose",
            "printed": match["number"].replace("−", "-"),
            "scale": match["scale"].lower(),
            "unit": {"$": "dollar", "£": "GBP", "€": "EUR", "¥": "amount"}[match["currency"]],
            "row_id": value_id,
            "value_id": value_id,
            "scale_id": value_id,
            "column_id": -1,
            "period_id": year_id,
            "period": dates[0].group(),
            "inline_quote": match.group() + tail[: dates[0].end()],
            "start": match.start(),
            "end": pos + len(dates[0].group()),
            "currency": match["currency"],
        }, text


def recover(question, reading, layout, region):
    if not reading or reading.get("status") != "supported":
        return None
    op = reading.get("operation")
    words = normalized(question).split()
    if op == "sum" and not (set(words) & {"sum", "total", "combined"}):
        return None
    if op == "average" and not (set(words) & {"average", "mean"}):
        return None
    requested = set(YEAR.findall(question))
    proposals = reading.get("operands", [])
    if op not in ("sum", "average") or len(proposals) != 2 or len(requested) != 2:
        return None
    keys = []
    for item in proposals:
        dates = YEAR.findall(item.get("period", ""))
        value = number(item.get("printed", ""))
        if len(dates) != 1 or value is None:
            return None
        keys.append((value, dates[0]))
    if {k[1] for k in keys} != requested:
        return None
    subjects = {w for w in words if w not in GRAMMAR_WORDS and not w.isdigit() and len(w) > 2}
    valid = []
    for block in paragraphs(layout):
        found = {}
        for entry, text in candidates(block, layout):
            key = (number(entry["printed"]), entry["period"])
            if key in keys:
                found.setdefault(key, []).append(entry)
        if any(len(found.get(key, [])) != 1 for key in keys):
            continue
        entries = [found[key][0] for key in keys]
        first, last = sorted(entries, key=lambda e: e["start"])
        if first["currency"] != last["currency"] or last["end"] - first["start"] > 310:
            continue
        bridge = text[first["end"] : last["start"]]
        if SENTENCE_END.search(bridge) or not re.search(
            r"\b(and|versus|compared|respectively)\b", bridge, re.I
        ):
            continue
        prefix = SENTENCE_END.split(text[: first["start"]])[-1][-220:]
        fragment = prefix + text[first["start"] : last["end"]]
        if len(subjects) < 2 or len(subjects & set(normalized(fragment).split())) < max(
            2, 0.75 * len(subjects)
        ):
            continue
        proposal = {"status": "supported", "operation": op, "operands": entries, "output_scale": "auto"}
        checked = verify(question, proposal, layout, region)
        if checked["ok"]:
            for operand, e in zip(checked["operands"], entries):
                operand["inline_quote"] = e["inline_quote"]
            valid.append((proposal, checked))
    return valid[0] if len(valid) == 1 else None
