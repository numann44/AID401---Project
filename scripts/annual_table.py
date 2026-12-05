"""Locate a literal financial metric under annual headers in a model-selected table region."""

import re
from review_evidence import PERCENT_OF, TOKEN, accounting_text, horizontal_center, number, same_line, verify
from review_quotes import caps, normalized, row_name

GRAMMAR_WORDS = set(
    (
        "what was were is are did does the a an of for from to between and in on at by during as "
        "company company's how much amount value reported year fiscal annual years periods period "
        "average mean change changed increase increased decrease decreased percentage percent "
        "growth total difference relative across calculate end ended current previous prior"
    ).split()
)

ANNUAL_PERIOD = re.compile(r"\b(?:FY\s*(?:19\d{2}|20\d{2}|\d{2})|(?:19|20)\d{2})\b", re.I)


def period_key(text):
    """Keep fiscal abbreviations distinct from calendar-year headings."""
    return re.sub(r"\s+", "", text.upper())


def nearest_section(layout, row):
    """Find the nearest short, left-hand section heading above a data row."""
    box = row["box"]
    above = []
    for line in layout:
        b = line["box"]
        label = row_name(line["text"])
        if not (b[3] <= box[1] and abs(b[0] - box[0]) < 0.07 and 1 <= len(label.split()) <= 7):
            continue
        if not re.search(r"[a-z]", label) or re.search(r"[.;!?]|\d", line["text"]):
            continue
        if any(
            peer["box"][0] > b[2] and same_line(b, peer["box"]) and TOKEN.search(peer["text"])
            for peer in layout
        ):
            continue
        above.append((b[3], label))
    return max(above)[1] if above else ""


def row_id(question, layout):
    q = normalized(question)
    scores = []
    for i, r in enumerate(layout):
        label = row_name(r["text"])
        if (
            len(label) < 3
            or len(label) > 130
            or not re.search(r"[a-z]{2,}", label)
            or ANNUAL_PERIOD.fullmatch(label)
            or (" " + label + " ") not in (" " + q + " ")
        ):
            continue
        remaining = (" " + q + " ").replace(" " + label + " ", " ", 1)
        residual = ANNUAL_PERIOD.sub(" ", remaining)
        semantic = {w for w in residual.split() if not w.isdigit() and w not in GRAMMAR_WORDS}
        section = ""
        if semantic:
            section = nearest_section(layout, r)
            if section and (" " + section + " ") in residual:
                residual = residual.replace(" " + section + " ", " ", 1)
                semantic = {w for w in residual.split() if not w.isdigit() and w not in GRAMMAR_WORDS}
            else:
                section = ""
        if len(label.split()) == 1 and label in (GRAMMAR_WORDS | {"other", "assets"}) and not section:
            continue
        if not semantic:
            scores.append((len(label), i, remaining, section))
    if not scores:
        return None
    scores.sort(reverse=True)
    if len(scores) > 1 and scores[0][0] == scores[1][0]:
        return None
    return scores[0][1:]


def annual_columns(layout, row_index):
    row = layout[row_index]
    values = [
        (i, r)
        for i, r in enumerate(layout)
        if r["box"][0] >= row["box"][2] - 0.01
        and same_line(row["box"], r["box"])
        and len(list(TOKEN.finditer(r["text"]))) == 1
    ]
    columns = {}
    for vi, v in values:
        x = horizontal_center(v["box"])
        gap = min((abs(x - horizontal_center(o["box"])) for oi, o in values if oi != vi), default=0.13)
        tolerance = min(0.06, gap * 0.40)
        heads = []
        for hi, h in enumerate(layout):
            years = ANNUAL_PERIOD.findall(h["text"])
            box = h["box"]
            if len(years) != 1 or len(h["text"]) > 36 or box[3] > v["box"][1] + 0.005:
                continue
            if box[0] - tolerance <= x <= box[2] + tolerance:
                heads.append((box[3], hi, years[0]))
        if not heads:
            continue
        heads.sort(reverse=True)
        if len(heads) > 1 and heads[0][0] - heads[1][0] < 0.025 and heads[0][2] != heads[1][2]:
            return {}
        _, hi, year = heads[0]
        key = period_key(year)
        # Duplicate columns may be restatements. Only a uniquely headed period can be used.
        columns[key] = None if key in columns else (vi, hi, year)
    return columns


def locate_share(question, layout, region, periods):
    if len(periods) != 1:
        return None
    sides = PERCENT_OF.split(question)
    if len(sides) != 2:
        return None
    operands = []
    for side in sides:
        result = locate(side + " in " + periods[0], layout, region)
        if not result or result[0]["operation"] != "read":
            return None
        operands.append(result[0]["operands"][0])
    if operands[0]["period_id"] != operands[1]["period_id"] or operands[0]["row_id"] == operands[1]["row_id"]:
        return None
    proposal = {"status": "supported", "operation": "ratio", "operands": operands, "output_scale": "percent"}
    checked = verify(question, proposal, layout, region)
    return (proposal, checked) if checked["ok"] else None


def locate(question, layout, region):
    years = sorted({period_key(y) for y in ANNUAL_PERIOD.findall(question)})
    if PERCENT_OF.search(question):
        return locate_share(question, layout, region, years)
    match = row_id(question, layout)
    if not match:
        return None
    ri, intent, section = match
    columns = annual_columns(layout, ri)
    if not years and re.search(r"\bpercent(?:age)?\s+change\b", intent):
        visible = sorted(columns)
        if len(visible) == 2 and all(re.fullmatch(r"(?:19|20)\d{2}", y) for y in visible):
            if int(visible[1]) - int(visible[0]) == 1:
                years = visible
    if not years or any(not columns.get(y) for y in years):
        return None
    if re.search(r"\baverage|\bmean\b", intent):
        op = "average"
    elif re.search(r"\bpercent(?:age)?\b", intent) and re.search(
        r"\b(change|increase|decrease|growth)\b", intent
    ):
        op = "percent_change"
    elif re.search(r"\b(change|increase|decrease|difference)\b", intent):
        op = "difference"
    elif len(years) > 1 and re.search(r"\btotal\b", intent):
        op = "sum"
    elif len(years) == 1:
        op = "read"
    else:
        return None
    if op in ("average", "sum") and len(years) == 2:
        # A written range covers its intervening years; an explicit pair can select just its endpoints.
        first, last = years
        if re.fullmatch(r"\d{4}", first) and re.fullmatch(r"\d{4}", last):
            inclusive = re.search(
                rf"\b{first}\s*[-–—]\s*{last}\b|\bfrom\s+{first}\s+(?:through|to)\s+{last}\b", question, re.I
            )
            if inclusive:
                years = [str(y) for y in range(int(first), int(last) + 1)]
                if any(not columns.get(y) for y in years):
                    return None
    if op != "read" and len(years) == 1:
        current = years[0]
        digits = current.removeprefix("FY")
        previous = current[: -len(digits)] + str(int(digits) - 1).zfill(len(digits))
        if not columns.get(previous):
            return None
        years.insert(0, previous)
    if op in ("difference", "percent_change") and len(years) != 2:
        return None
    if op == "difference":
        years = years[::-1]
    entries = []
    for year in years:
        vi, hi, literal_header = columns[year]
        raw = TOKEN.search(accounting_text(layout[vi]["text"])).group().strip()
        printed = re.sub(r"[$€£¥\s]", "", raw).replace("−", "-")
        if number(printed) is None:
            return None
        e = dict(
            kind="table",
            printed=printed,
            row_id=ri,
            value_id=vi,
            period_id=hi,
            column_id=hi,
            period=literal_header,
            unit="amount",
            scale_quote="",
        )
        candidates = caps(layout, e, layout[vi], layout[ri])
        if not candidates and op == "percent_change":
            candidates = [(-1, "unknown")]
        if len(candidates) != 1:
            return None
        e["scale_id"], e["scale"] = candidates[0]
        if e["scale"] == "percent":
            e["unit"] = "rate"
        entries.append(e)
    if len(years) > 1 and not same_line(
        layout[columns[years[0]][1]]["box"], layout[columns[years[-1]][1]]["box"]
    ):
        return None
    p = {"status": "supported", "operation": op, "operands": entries, "output_scale": "auto"}
    check = verify(question, p, layout, region)
    if check.get("reason") == "The proposed operands reverse the requested annual change.":
        p["operands"] = p["operands"][::-1]
        check = verify(question, p, layout, region)
    if not check["ok"]:
        return None
    if section:
        for operand in check["operands"]:
            operand["section_heading"] = section
    return p, check


def quoted_draft_row(question, draft, working, layout, region):
    """Check a literal row named by the draft, preserving its number and independently locating its unit."""
    years = {period_key(y) for y in ANNUAL_PERIOD.findall(question)}
    if (
        len(years) != 1
        or draft[0] is None
        or re.search(
            r"\b(?:average|mean|sum|difference|change|increase|decrease|growth|ratio|percentage)\b",
            question,
            re.I,
        )
    ):
        return None
    year = years.pop()
    quoted = re.findall(r"(?<!\w)['\"‘“]([^'\"’”\n]{3,120})['\"’”]", working)
    question_text = normalized(question)
    question_terms = {w.removesuffix("s") for w in question_text.split()} - GRAMMAR_WORDS
    claims = {}
    for label in {row_name(t) for t in quoted}:
        terms = {w.removesuffix("s") for w in label.split()} - GRAMMAR_WORDS
        if not terms or (
            (" " + label + " ") not in (" " + question_text + " ") and len(terms & question_terms) < 2
        ):
            continue
        row_ids = [i for i, o in enumerate(layout) if row_name(o["text"]) == label]
        if len(row_ids) != 1:
            continue
        evidence = locate("What was " + label + " in " + year + "?", layout, region)
        if not evidence:
            continue
        proposed, _ = evidence
        operand = proposed["operands"][0]
        if (
            proposed["operation"] != "read"
            or operand["row_id"] != row_ids[0]
            or number(operand["printed"]) != number(str(draft[0]))
        ):
            continue
        checked = verify(question, proposed, layout, region)
        if not checked["ok"] or checked["prediction"][1] == draft[1]:
            continue
        observed = checked["operands"][0]
        caption = observed["scale_quote"].lower()
        if (
            "except" in caption
            and "share" in label
            and ("per share" in label or re.search(r"except\s+(?:for\s+)?shares?\b", caption))
        ):
            continue
        claims[(operand["row_id"], operand["value_id"])] = proposed, checked
    if len(claims) == 1:
        return next(iter(claims.values()))
    return None
