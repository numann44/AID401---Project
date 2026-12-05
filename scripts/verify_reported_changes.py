"""Check whether a single currency amount quoted by the visual reader directly answers the question."""
import argparse
import base64
from contextlib import ExitStack
import fcntl
import json
from pathlib import Path
import re
import shutil
import time
from urllib.request import Request, urlopen

from agent_loop import TOOL_BUDGET, direct_prediction
from fetch_assets import ROOT
from financial_tools import CURRENCIES, CalculationError, read_operand
from prepare_examples import write_json
from recover_dev_answers import heading_box, read
from run_agent import agent_server, schema
from run_examples import ALIAS, SETTINGS, URL, sha
from score_examples import score


MONEY = re.compile(r"(?P<symbol>[$€£¥])\s*(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
                   r"\s+(?P<scale>thousand|million|billion)\b", re.I)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
CONFIRM = """Does the quoted amount directly answer the question as written? Check the subject, the
requested figure or change, its direction, period and unit in the supplied crop. A paragraph can
explicitly state a change or total even when a calculation would otherwise be needed. Reject a
balance when the question asks for a change, or one component when a total is requested. Reject if
the period, measure or unit is uncertain. Decide yes or no and cite the wording that justifies it."""


def words(text):
    return " ".join(text.casefold().split())


def quoted_amount(trace):
    """Admit only a verbatim source phrase with one independently corroborated monetary magnitude."""
    if trace["prediction"][0] is not None or trace["tools_used"] >= TOOL_BUDGET:
        return None
    inspections = [step for step in trace["trace"] if "inspection" in step]
    if not inspections:
        return None
    event = inspections[-1]
    inspection = event["inspection"]
    issues = event["feedback"].get("validation", {}).get("issues", [])
    if {i["code"] for i in issues} != {"invalid_arity"} or not inspection.get("ocr"):
        return None
    reading = inspection["observation"]["reading"]
    if not reading or len(reading["evidence"]) != 1 or reading["operation"] == "read":
        return None
    item = reading["evidence"][0]
    if item["scale_source"] != "paragraph" or item["region_id"] != inspection["observation"]["region_id"]:
        return None
    quote = words(item["label"]).strip(" .")
    amounts = list(MONEY.finditer(quote))
    ocr_text = words(" ".join(inspection["ocr"]["lines"]))
    if len(amounts) != 1 or not re.search(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", ocr_text):
        return None
    # A signed value or an accounting negative must not be silently converted into a positive amount.
    amount = amounts[0]
    if quote[:amount.start()].rstrip().endswith(("-", "−", "(")):
        return None
    if not set(YEAR.findall(trace["question"])).issubset(YEAR.findall(quote)):
        return None
    currency, number, scale = amount.group("symbol", "number", "scale")
    if scale != item["scale"]:
        return None
    unit = item["unit"]
    if unit in ("unknown", "amount", scale, ""):
        unit = {"$": "dollar", "€": "EUR", "£": "GBP"}.get(currency)
    if unit not in CURRENCIES[currency]:
        return None
    operand = dict(item, unit=unit)
    try:
        if read_operand(operand) != read_operand(dict(operand, value=number)):
            return None
    except CalculationError:
        return None
    return {"prediction": direct_prediction(operand), "quote": item["label"], "region_id": item["region_id"],
            "crop_path": inspection["crop"]["crop_path"], "crop_sha256": inspection["crop"]["sha256"],
            "unit": unit, "scale": scale}


def confirm(question, candidate):
    image = (ROOT / candidate["crop_path"]).read_bytes()
    if sha(image) != candidate["crop_sha256"]:
        raise ValueError("Selected crop differs from the original observation.")
    prompt = CONFIRM + "\nQuestion: " + question + "\nExact source quote: " + candidate["quote"]
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," +
                base64.b64encode(image).decode("ascii")}}, {"type": "text", "text": prompt}]
    fields = {"reason": {"type": "string"}, "directly_answers": {"type": "boolean"}}
    payload = {"model": ALIAS, **SETTINGS, "messages": [{"role": "user", "content": content}],
               "response_format": {"type": "json_schema", "json_schema": {
                   "name": "direct_quote", "strict": True, "schema": schema(fields)}}}
    start = time.monotonic()
    request = Request(URL + "/v1/chat/completions", json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=300) as response:
        choice = json.load(response)["choices"][0]
    raw = choice["message"]["content"]
    try:
        answer = json.loads(raw) if choice["finish_reason"] == "stop" else {}
    except (TypeError, ValueError):
        answer = {}
    return {"raw": raw, "accepted": isinstance(answer, dict) and answer.get("directly_answers") is True,
            "finish_reason": choice["finish_reason"], "seconds": round(time.monotonic() - start, 3)}


def evaluate(parent, year_parent=None):
    config = read(parent / "config.json")
    if config.get("split") != "dev30" or config.get("planner") != "evidence-dependent actions":
        raise ValueError("Use a completed guided dev30 run.")
    rows = [json.loads(line) for line in (ROOT / "data/manifests/dev30.jsonl").read_bytes().splitlines()]
    variants = ("agent", "with-fallback")
    parents = [parent]
    if year_parent is not None:
        year_config = read(year_parent / "config.json")
        if ("planner" in year_config or year_config.get("split") != "dev30"
                or any(year_config.get(k) != config[k] for k in ("source_runs", "source_items_sha256", "manifest_sha256"))):
            raise ValueError("The year specialist must share the first inspection and the frozen sources.")
        parents.append(year_parent)
    upstream = {(p, k): read(p / k / "predictions.json") for p in parents for k in variants}
    ids = {row["question_id"] for row in rows}
    if len(ids) != 30 or any(set(predictions) != ids for predictions in upstream.values()):
        raise ValueError("Both parent policies must cover the full development manifest.")
    settings = {"source_run": str(parent.relative_to(ROOT)), "split": "dev30",
                "parent_config_sha256": sha((parent / "config.json").read_bytes()),
                "policy_sha256": sha(Path(__file__).read_bytes()), "source_sha256": {}}
    if year_parent:
        settings.update(year_run=str(year_parent.relative_to(ROOT)),
                        year_config_sha256=sha((year_parent / "config.json").read_bytes()))
    records = {}
    for row in rows:
        uid = row["question_id"]
        frozen = ROOT / config["source_runs"]["C"] / "items" / (uid + ".json")
        if sha(frozen.read_bytes()) != config["source_items_sha256"][uid][1]:
            raise ValueError(f"First inspection changed for {uid}.")
        handler = year_parent if year_parent and heading_box(read(frozen)["trace"][0]) is not None else parent
        paths = {k: handler / k / "items" / (uid + ".json") for k in variants}
        items = {k: read(p) for k, p in paths.items()}
        if any(item["prediction"] != upstream[handler, k][uid] or any(item[key] != val for key, val in row.items())
               for k, item in items.items()):
            raise ValueError(f"Input or saved prediction mismatch for {uid}.")
        for item in items.values():
            item["selected_policy"] = str(handler.relative_to(ROOT))
        trace_path = ROOT / items["agent"]["trace_path"]
        trace = read(trace_path)
        if trace["question_id"] != uid or trace["prediction"] != items["agent"]["prediction"]:
            raise ValueError(f"Trace mismatch for {uid}.")
        settings["source_sha256"][uid] = [sha(p.read_bytes()) for p in [trace_path, *paths.values()]]
        records[uid] = items, trace
    run = ROOT / "runs/dev-recovery" / sha(json.dumps(settings, sort_keys=True).encode())[:12]
    run.mkdir(parents=True, exist_ok=True)
    with (run / "run.lock").open("a") as lock, ExitStack() as stack:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run / "config.json", settings)
        live = False
        for uid, (items, trace) in records.items():
            proof = quoted_amount(trace)
            if proof:
                saved = run / "confirmations" / (uid + ".json")
                if not saved.exists():
                    if not live:
                        stack.enter_context(agent_server(shutil.which("llama-server"), run))
                        live = True
                    write_json(saved, {**confirm(trace["question"], proof), "evidence": proof})
                reply = read(saved)
                if reply["accepted"]:
                    result = {**items["agent"], "prediction": proof["prediction"],
                              "answer_source": "verified_paragraph", "strict_stop": "verified_reported_amount"}
                    items.update({k: result.copy() for k in variants})
                for item in items.values():
                    item.update(confirmation_path=str(saved.relative_to(ROOT)), tools_used=trace["tools_used"] + 1,
                                calls=item["calls"] + 1, seconds=round(item["seconds"] + reply["seconds"], 3))
            for k, item in items.items():
                write_json(run / k / "items" / (uid + ".json"), item)
        for k in variants:
            write_json(run / k / "config.json", {**settings, "policy": k})
            write_json(run / k / "predictions.json", {uid: items[k]["prediction"] for uid, (items, _) in records.items()})
            score(run / k)
    print(run.relative_to(ROOT))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path)
    parser.add_argument("--year-run", type=Path, help="Use the dedicated year-heading policy on its original trigger.")
    args = parser.parse_args()
    evaluate(args.parent.resolve(), args.year_run.resolve() if args.year_run else None)
