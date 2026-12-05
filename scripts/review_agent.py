"""Review a full-page draft with source-linked table cells or an explicit paragraph."""

import base64
import json
from functools import lru_cache
from pathlib import Path
import subprocess
import time
from urllib.request import Request, urlopen

from annual_table import locate, quoted_draft_row
from agent_loop import expanded_box
from document_tools import crop_region
from fetch_assets import MODEL_REV, PROJECTOR, ROOT
from prepare_examples import write_json
from financial_tools import OPERATIONS
import pdf_source_check
from prose_amounts import recover as recover_prose_amounts
from review_evidence import SCALES, execute, percentage_working, requested_column_conflict, verify
from run_agent import BOX, FIRST, decide_on_page, schema
from review_quotes import CAPTION, normalized, resolve
from run_examples import ALIAS, SETTINGS, URL, sha

TEXT = {"type": "string"}
ID = {"type": "integer", "minimum": -1}
OP = {"enum": ["read", *OPERATIONS]}
FIELDS = {
    "kind": {"enum": ["table", "prose"]},
    "printed": {"type": "string", "pattern": r"^[-(]?[0-9][0-9,.]*[)]?$"},
    "row": TEXT,
    "column": TEXT,
    "scale_quote": TEXT,
    "period": TEXT,
    "unit": {"enum": ["dollar", "EUR", "GBP", "amount", "shares", "count", "rate", "ratio"]},
    "scale": {"enum": [*SCALES, "unknown"]},
}
READ_SCHEMA = schema(
    {
        "status": {"enum": ["supported", "need_context"]},
        "operation": OP,
        "operands": {"type": "array", "items": schema(FIELDS), "maxItems": 8},
        "output_scale": {"enum": ["auto", *SCALES]},
        "observation": TEXT,
    }
)
READ_PROMPT = """Read the cropped financial report page. Verify or correct the earlier full-page draft.
Copy literal evidence. For each operand: printed is ONLY a signed number, row copies the exact table
row label or a short phrase on the same line in prose, period copies the year or printed period,
column copies the requested distinguishing column heading if any, and scale_quote copies the
caption, column unit or nearby wording. Leave absent text fields empty. Do not invent a magnitude.
In a paragraph, use read when the requested total, change or value is explicitly stated in the sentence.
For a table use the requested component or category, not a nearby total or closing balance.
No thousands/millions multiplier is needed for an explicit count of units or shares. Use unknown
when the heading is missing. Choose the operation yourself. Difference takes new, old; percent_change
takes old, new; the percentage-point difference is a separate operation. Sum distinct periods for a
total across years. Keep the figures and correct units even when you need another view for the caption."""

VERDICTS = {
    "verified": "The source and proposed operation answer the question.",
    "wrong_row_or_entity": "The source is for another row, group, entity or subtotal.",
    "wrong_period_or_column": "The period or column does not match the question.",
    "wrong_unit": "The cited unit does not apply to these amounts.",
    "wrong_operation": "The selected operation or operand order does not answer the question.",
    "insufficient_context": "Another view is needed to see the source or disambiguate the question.",
}
JUDGE_SCHEMA = schema({"verdict": {"enum": list(VERDICTS)}})
JUDGE_PROMPT = """Inspect the crop, the original question and the cited evidence. Decide whether
the cited source row, column, period, entity and unit answer this question. For a calculation,
check the selected operation and its ordered source values. Python has already evaluated that
operation exactly. A named component and its total can appear on adjacent rows. A percentage
change and a percentage-point difference are distinct. Return the one verdict that applies."""
RETRY_SCHEMA = schema(
    {
        "action": {"enum": ["inspect_table_heading", "inspect_new_region", "inspect_full_page", "keep_draft"]},
        "box": BOX,
        "reason": TEXT,
    }
)
RETRY_PROMPT = """Look at the original full page. An inspection failed a source check. Select a new
region containing a complete relevant sentence, or a table row AND its column/year headings and
unit caption. If the previous region is adequate except for a heading above it choose
inspect_table_heading. For inspect_new_region give [left,top,right,bottom] on the full page,
integers 0..1000. If a missing caption or a second occurrence of the measure could be elsewhere on
the page, choose inspect_full_page to render the complete page at higher resolution and read its
OCR. When the operands are already visible but their unit is missing, select a view containing
the printed unit and the table it qualifies. Repeating only the same data cells cannot verify the
unit. Select keep_draft when you cannot improve the evidence."""


@lru_cache(maxsize=1)
def backend_identity():
    version = subprocess.check_output(
        ["llama-server", "--version"], stderr=subprocess.STDOUT, text=True
    ).strip()
    return json.dumps([MODEL_REV, PROJECTOR, version])


def request(image, prompt, fields, name, max_tokens):
    content = [
        {
            "type": "image_url",
            "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode("ascii")
            },
        },
        {"type": "text", "text": prompt},
    ]
    payload = {
        "model": ALIAS,
        **SETTINGS,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": content}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": fields},
        },
    }
    body = json.dumps(payload).encode()
    key = sha(backend_identity().encode() + body)
    cache = ROOT / "runs/review-requests" / key[:2] / (key + ".json")
    if cache.exists():
        return json.loads(cache.read_bytes())
    start = time.monotonic()
    req = Request(URL + "/v1/chat/completions", body, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=300) as response:
        reply = json.load(response)
    choice = reply["choices"][0]
    raw = choice["message"]["content"]
    try:
        parsed = json.loads(raw) if choice["finish_reason"] == "stop" else None
    except ValueError:
        parsed = None
    result = {
        "request_sha256": key,
        "raw": raw,
        "parsed": parsed,
        "usage": reply.get("usage"),
        "seconds": round(time.monotonic() - start, 3),
        "finish_reason": choice["finish_reason"],
    }
    write_json(cache, result)
    return result


def inspect(row, box, target):
    page = ROOT / row["image_path"]
    start = time.monotonic()
    crop = crop_region(page.with_suffix(".pdf"), row["page"], [v / 1000 for v in box], target)
    if not crop["ok"]:
        raise ValueError(crop["error"])
    crop.update(
        crop_path=str(target.relative_to(ROOT)),
        sha256=sha(target.read_bytes()),
        seconds=round(time.monotonic() - start, 3),
    )
    start = time.monotonic()
    layout = json.loads(
        subprocess.check_output(
            ["swift", Path(__file__).with_name("ocr_crop.swift"), target, "--layout"], timeout=120
        )
    )
    return {"crop": crop, "layout": layout, "ocr_seconds": round(time.monotonic() - start, 3)}


def checked_box(box):
    return (
        isinstance(box, list)
        and len(box) == 4
        and all(type(v) is int and 0 <= v <= 1000 for v in box)
        and box[0] < box[2]
        and box[1] < box[3]
    )


def acquire(row, out, cache):
    if cache:
        old = json.loads((cache / "items" / (row["question_id"] + ".json")).read_bytes())
        if any(old[k] != v for k, v in row.items()):
            raise ValueError("Cached full-page question differs.")
        e = old["trace"][0]
        crop = e["inspection"]["crop"]
        if sha((ROOT / crop["crop_path"]).read_bytes()) != crop["sha256"]:
            raise ValueError("Cached crop changed.")
        return {
            "plan": e["decision"],
            "box": e["render_box"],
            "crop": crop,
            "layout": e["inspection"]["ocr"]["layout"],
            "ocr_seconds": e["inspection"]["ocr"]["seconds"],
        }
    plan = decide_on_page(ROOT / row["image_path"], row["question"], {}, True)
    a = plan["parsed"] or {}
    box = a.get("box")
    if a.get("action") not in ("inspect", "inspect_table") or not checked_box(box):
        return {"plan": plan, "error": "invalid_initial_region"}
    if a["action"] == "inspect_table":
        box = expanded_box(box)
    return {"plan": plan, "box": box, **inspect(row, box, out)}


def draft_text(draft):
    try:
        work = json.loads(draft["raw"])["working"]
    except (ValueError, KeyError, TypeError):
        work = ""
    return json.dumps({"answer": draft["prediction"], "working": work[:650]})


def line_text(layout):
    # Keep fixed source IDs while ordering the visible lines approximately by row.
    lines = sorted(enumerate(layout), key=lambda p: (round(p[1]["box"][1], 2), p[1]["box"][0]))
    return "\n".join(f"{i} {o['text']}" for i, o in lines)[:4350]


def reread_lines(layout, question):
    """For a long reinspection, show source rows near literal question terms and headings."""
    ordered = sorted(range(len(layout)), key=lambda i: (round(layout[i]["box"][1], 2), layout[i]["box"][0]))
    lines = {i: f"{i} {layout[i]['text']}" for i in ordered}
    if sum(len(s) + 1 for s in lines.values()) <= 4350:
        return "\n".join(lines.values())
    stop = {
        "what",
        "were",
        "between",
        "from",
        "year",
        "amount",
        "much",
        "change",
        "total",
        "percentage",
        "company",
        "during",
        "fiscal",
        "value",
        "which",
    }
    terms = {w for w in normalized(question).split() if len(w) >= 3 and w not in stop and not w.isdigit()}
    words = [set(normalized(o["text"]).split()) & terms for o in layout]
    weights = {w: 1 / sum(w in row for row in words) for w in terms if any(w in row for row in words)}
    ranks = sorted(ordered, key=lambda i: -sum(weights[w] for w in words[i]))
    anchors = [layout[i]["box"][1] for i in ranks[:5] if words[i]]
    if not anchors:
        return line_text(layout)

    def priority(i):
        line = layout[i]
        distance = min(abs(line["box"][1] - y) for y in anchors)
        distance -= 0.055 if CAPTION.search(line["text"]) else 0
        return distance

    selected = set()
    length = 0
    for i in sorted(ordered, key=priority):
        size = len(lines[i]) + 1
        if size + length <= 4350:
            selected.add(i)
            length += size
    return "\n".join(lines[i] for i in ordered if i in selected)


def attempt(row, draft, view, budget):
    target = ROOT / view["crop"]["crop_path"]
    context = "\nQuestion: " + row["question"] + "\nFull-page draft: " + draft_text(draft)
    working = json.loads(draft_text(draft))["working"]
    reconstructed = percentage_working(row["question"], working, view["layout"])
    checked = verify(row["question"], reconstructed, view["layout"], view["crop"]["sha256"])
    annual = locate(row["question"], view["layout"], view["crop"]["sha256"])
    scale_correction = (
        None
        if annual or reconstructed
        else quoted_draft_row(
            row["question"], draft["prediction"], working, view["layout"], view["crop"]["sha256"]
        )
    )
    if annual:
        parsed, checked = annual
        event = {"matched_annual_row": parsed, "validation": checked, "calls": 0, "tools": 0, "seconds": 0.0}
    elif reconstructed and checked["ok"]:
        parsed = reconstructed
        event = {"draft_formula": reconstructed, "validation": checked, "calls": 0, "tools": 0, "seconds": 0.0}
    elif scale_correction:
        parsed, checked = scale_correction
        event = {"draft_row_unit": parsed, "validation": checked, "calls": 0, "tools": 0, "seconds": 0.0}
    else:
        reading = request(
            target,
            READ_PROMPT
            + context
            + "\nIndexed OCR:\n"
            + (
                reread_lines(view["layout"], row["question"])
                if view.get("reinspection")
                else line_text(view["layout"])
            ),
            READ_SCHEMA,
            "read_evidence",
            620,
        )
        parsed, checked = resolve(row["question"], reading["parsed"], view["layout"], view["crop"]["sha256"])
        event = {
            "reading": reading,
            "validation": checked,
            "calls": 1,
            "tools": 0,
            "seconds": reading["seconds"],
        }
        if not checked["ok"]:
            recovered = recover_prose_amounts(
                row["question"], reading["parsed"], view["layout"], view["crop"]["sha256"]
            )
            if recovered:
                parsed, checked = recovered
                event.update(
                    prose_period_amounts=parsed, initial_validation=event["validation"], validation=checked
                )
    if not checked["ok"]:
        return dict(event, reason=checked["reason"])
    if "prediction" in checked:
        working = json.loads(draft_text(draft))["working"]
        conflict = requested_column_conflict(row["question"], working, checked, parsed, draft["prediction"])
        if conflict:
            return dict(event, reason=conflict)
        prediction = checked["prediction"]
        if prediction == draft["prediction"]:
            return dict(event, candidate=prediction, accepted=True, corroborated_draft=True)
    elif budget >= 1:
        calculation = execute(checked, parsed["output_scale"])
        event.update(calculator=calculation, tools=1)
        if not calculation["ok"]:
            return dict(event, reason=calculation["error"]["message"])
        prediction = calculation["prediction"]
    else:
        return dict(event, reason="No calculator call remains.")
    evidence = json.dumps(
        {"operation": parsed["operation"], "sources": checked["operands"], "candidate": prediction},
        ensure_ascii=False,
    )
    judge = request(
        target,
        JUDGE_PROMPT + "\nQuestion: " + row["question"] + "\nChecked evidence: " + evidence,
        JUDGE_SCHEMA,
        "review_answer",
        64,
    )
    result = judge["parsed"] or {}
    event.update(
        judge=judge,
        candidate=prediction,
        calls=event["calls"] + 1,
        seconds=round(event["seconds"] + judge["seconds"], 3),
    )
    verdict = result.get("verdict")
    if verdict == "verified":
        return dict(event, accepted=True)
    if verdict == "insufficient_context" and annual and event["tools"] < budget:
        if pdf_source_check.eligible(row["question"], parsed, checked):
            start = time.monotonic()
            proof = pdf_source_check.check(
                (ROOT / row["image_path"]).with_suffix(".pdf"), row["page"], view, parsed
            )
            event.update(
                pdf_source_check=proof,
                tools=event["tools"] + 1,
                seconds=round(event["seconds"] + time.monotonic() - start, 3),
            )
            if proof["ok"]:
                return dict(event, accepted=True, completion_evidence="matching PDF text in every cited cell")
    return dict(
        event,
        reason=VERDICTS.get(verdict, "Incomplete model judgment."),
    )


PARAGRAPH_HINT = """The first crop contains only a few lines of prose. The sentence may continue
below it, including a second amount, its year or its unit. Choose inspect_surrounding_lines to read
the whole paragraph around the previous selection, or use another action if the target is elsewhere."""
PARAGRAPH_SCHEMA = schema(
    {
        "action": {"enum": [*RETRY_SCHEMA["properties"]["action"]["enum"], "inspect_surrounding_lines"]},
        "box": BOX,
        "reason": TEXT,
    }
)


def retry(row, draft, view, failure, trial=None):
    prompt = RETRY_PROMPT + "\nQuestion: " + row["question"] + "\nDraft: " + draft_text(draft)
    prompt += "\nPrevious box: " + json.dumps(view["box"]) + "\nFeedback: " + failure
    trial = trial or {}
    reading = trial.get("reading", {}).get("parsed") or trial.get("matched_annual_row") or {}
    prior = [
        {k: e.get(k) for k in ("printed", "row", "period", "column", "scale", "scale_quote") if k in e}
        for e in reading.get("operands", [])[:4]
    ]
    captions = [line["text"][:100] for line in view["layout"] if CAPTION.search(line["text"])][:5]
    prompt += (
        "\nFirst-view observations (candidate values remain unverified): "
        + json.dumps(
            {
                "reading": str(reading.get("observation", ""))[:180],
                "operands": prior,
                "visible_unit_captions": captions,
            },
            ensure_ascii=False,
        )[:1100]
    )
    l, t, r, b = view["box"]
    narrow_prose = b - t < 100 and any(len(o["text"].split()) >= 10 for o in view["layout"])
    fields = RETRY_SCHEMA
    if narrow_prose:
        prompt += "\n" + PARAGRAPH_HINT
        fields = PARAGRAPH_SCHEMA
    decision = request(ROOT / row["image_path"], prompt, fields, "find_new_region", 155)
    action = decision["parsed"] or {}
    box = None
    if action.get("action") == "inspect_table_heading":
        box = [max(0, l - 80), max(0, t - max(240, b - t)), min(1000, r + 80), min(1000, b + 40)]
    elif action.get("action") == "inspect_full_page":
        box = [0, 0, 1000, 1000]
    elif narrow_prose and action.get("action") == "inspect_surrounding_lines":
        box = [max(0, l - 45), max(0, t - 65), min(1000, r + 45), min(1000, b + 100)]
    elif action.get("action") == "inspect_new_region":
        box = action.get("box")
    if not checked_box(box) or box == view["box"]:
        box = None
    return decision, box
