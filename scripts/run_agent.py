"""Run B (one crop) or C (adaptive reinspection) against a frozen question manifest."""
import argparse
import base64
from contextlib import ExitStack, contextmanager
import errno
import fcntl
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from agent_loop import AgentLoop, CROP_LIMIT, TOOL_BUDGET
from document_tools import CROP_LONG_EDGE, crop_region
import evidence_tools
from fetch_assets import DATA_REV, MODEL_REV, MODEL_NAME, PROJECTOR, ROOT
from financial_tools import OPERATIONS
from prepare_examples import LONG_EDGE, MANIFEST, write_json
from run_examples import ALIAS, SERVER_ARGS, SETTINGS, URL, local_server, sha
from score_examples import score


FIRST = """Look at the full financial report page and the question. Locate the requested row or
paragraph. Name the visible evidence you need. Choose inspect_table for a table row: point to
the row including its values and the tool adds surrounding space above and beside it for column
headings and the unit caption. Choose inspect for an exact text region such as a self-contained
paragraph. Return its bounding box on the FULL page in integer coordinates 0..1000, origin top
left, in order [left,top,right,bottom]."""
NEXT = """You are controlling a financial document QA agent. The image is the original FULL page.
Use actual source IDs from the observations. Decide the next action from the tool feedback.
answer: for a supported direct reading set ids to its one source ID. If calculator_result is
present and appropriate, submit it using answer with ids=[].
calculate: select a named operation and the source IDs in order. For a change use difference
with new,old; for percent_change use old,new. Use output_scale=auto unless another scale is requested.
expand: when the previous crop shows the relevant row but its date or scale is missing,
choose expand with box=[] to zoom out around that row and include the caption and headings above.
inspect: if a different part of the document is needed and another crop is allowed, choose a new box
on the full page (integers 0..1000). Use inspect_table to include context around a newly located row.
Read visible_text_excerpt to locate what was missed. Repeating the same view stops the session.
Do not submit source IDs whose validation failed without resolving the reported problem. abstain when you cannot
support an answer. Use empty lists for unused ids/box, read for an unused operation. Each crop
uses one tool call, plus one for OCR when available. Calculations and rejected submissions use one.
Give a short factual observation and purpose for your choice."""
BOX = {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000}}
START_FIELDS = {"observation": {"type": "string"}, "action": {"enum": ["inspect_table", "inspect"]},
                "box": {**BOX, "minItems": 4, "maxItems": 4}}
ACTION_FIELDS = {"observation": {"type": "string"},
                 "action": {"enum": ["answer", "calculate", "expand", "inspect_table", "inspect", "abstain"]}, "box": BOX,
                 "ids": {"type": "array", "items": {"type": "string"}},
                 "operation": {"enum": ["read", *OPERATIONS]},
                 "output_scale": {"enum": ["auto", "", "thousand", "million", "billion", "percent"]}}


def schema(fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


@contextmanager
def agent_server(executable, run):
    # The baseline's exclusive-port probe can hit TIME_WAIT immediately after a run.
    with ExitStack() as stack:
        deadline = time.monotonic() + 70
        while True:
            try:
                stack.enter_context(local_server(executable, run))
                break
            except OSError as exc:
                if exc.errno != errno.EADDRINUSE or time.monotonic() >= deadline:
                    raise
                time.sleep(2)
        yield


def decide_on_page(image_path, question, context, first):
    prompt = (FIRST if first else NEXT) + "\nQuestion: " + question
    if not first:
        prompt += "\nCurrent observations and feedback: " + json.dumps(context, separators=(",", ":"))
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," +
                base64.b64encode(image_path.read_bytes()).decode("ascii")}}, {"type": "text", "text": prompt}]
    payload = {"model": ALIAS, **SETTINGS, "messages": [{"role": "user", "content": content}],
               "response_format": {"type": "json_schema", "json_schema": {"name": "action", "strict": True,
                                   "schema": schema(START_FIELDS if first else ACTION_FIELDS)}}}
    req = Request(URL + "/v1/chat/completions", json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    start = time.monotonic()
    with urlopen(req, timeout=300) as response:
        reply = json.load(response)
    choice = reply["choices"][0]
    raw = choice["message"]["content"]
    parsed = None
    if choice.get("finish_reason") == "stop":
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                parsed = data
        except (TypeError, ValueError):
            pass
    return {"parsed": parsed, "raw": raw, "finish_reason": choice.get("finish_reason"),
            "seconds": round(time.monotonic() - start, 3), "usage": reply.get("usage")}


def run_item(row, variant, run, swift):
    page = ROOT / row["image_path"]

    def inspect(box, number, allow_ocr):
        output = run / "crops" / row["question_id"] / f"{number}.png"
        start = time.monotonic()
        crop = crop_region(page.with_suffix(".pdf"), row["page"], box, output)
        crop["seconds"] = round(time.monotonic() - start, 3)
        if not crop["ok"]:
            if crop["error"]["code"] in ("pdf_error", "write_error"):
                raise OSError(crop["error"]["message"])
            return {"crop": crop}
        crop["crop_path"] = str(output.relative_to(ROOT))
        crop["sha256"] = sha(output.read_bytes())
        region = f"{row['document_id']}:p{row['page']}:{crop['sha256'][:12]}"
        observation = evidence_tools.read_crop(row["question"], output, region)
        ocr = None
        if allow_ocr:
            start = time.monotonic()
            layout = json.loads(subprocess.check_output(
                [swift, Path(__file__).with_name("ocr_crop.swift"), output, "--layout"], timeout=120))
            ocr = {"region_id": region, "lines": [r["text"] for r in layout], "layout": layout,
                   "seconds": round(time.monotonic() - start, 3)}
        return {"crop": crop, "observation": observation, "ocr": ocr}

    def decide(question, context, first):
        return decide_on_page(page, question, context, first)

    return {**row, **AgentLoop(row["question"], variant, decide, inspect).run()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", required=True, choices=CROP_LIMIT)
    parser.add_argument("--split", choices=("train2", "dev30", "test100"), default="train2")
    parser.add_argument("--pilot6", action="store_true", help="Only run the frozen six-question dev30 pilot")
    parser.add_argument("--max-new", type=int, help="Pause after this many new questions")
    args = parser.parse_args()
    if args.pilot6 and args.split != "dev30":
        parser.error("--pilot6 requires --split dev30")
    if args.max_new is not None and args.max_new < 1:
        parser.error("--max-new must be positive")
    executable, swift = shutil.which("llama-server"), shutil.which("swift")
    if not executable or not swift:
        raise SystemExit("Install llama.cpp and the macOS Swift toolchain.")
    manifest = MANIFEST.with_name(args.split + ".jsonl")
    contents = manifest.read_bytes()
    if args.split != "train2":
        expected = json.loads(manifest.with_name("selection.json").read_bytes())[args.split]["manifest_sha256"]
        if sha(contents) != expected:
            raise ValueError("Manifest differs from frozen selection")
    rows = [json.loads(line) for line in contents.splitlines()]
    selected = rows
    if args.pilot6:
        pilot = manifest.with_name("dev6.jsonl").read_bytes()
        if sha(pilot) != "edbbe71880b55b1e2dde2a0e9dfba591d583259aebf7cd1cbf0408f85e9e0a58":
            raise ValueError("Pilot manifest differs from the frozen selection")
        selected = [json.loads(line) for line in pilot.splitlines()]
        ids = {r["question_id"] for r in selected}
        if len(ids) != 6 or selected != [r for r in rows if r["question_id"] in ids]:
            raise ValueError("Pilot rows must be an unchanged subsequence of dev30")
    sources = {}
    for row in rows:
        image = ROOT / row["image_path"]
        sources[row["document_id"]] = {"png": sha(image.read_bytes()), "pdf": sha(image.with_suffix(".pdf").read_bytes())}
    code = ["run_agent.py", "agent_loop.py", "evidence_tools.py", "document_tools.py", "financial_tools.py",
            "ocr_crop.swift", "table_evidence.py", "run_examples.py", "prepare_examples.py"]
    config = {"variant": args.variant, "split": args.split, "manifest_sha256": sha(contents), "sources": sources,
              "dataset_revision": DATA_REV, "model_revision": MODEL_REV, "weights": MODEL_NAME, "projector": PROJECTOR,
              "code_sha256": {f: sha(Path(__file__).with_name(f).read_bytes()) for f in code},
              "llama_cpp": subprocess.check_output([executable, "--version"], stderr=subprocess.STDOUT, text=True).strip(),
              "python": platform.python_version(), "macos": platform.mac_ver()[0],
              "packages": subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True).splitlines(),
              "server_args": SERVER_ARGS, "long_edge": LONG_EDGE, "crop_long_edge": CROP_LONG_EDGE,
              "first_prompt": FIRST, "decision_prompt": NEXT, "first_schema": schema(START_FIELDS),
              "decision_schema": schema(ACTION_FIELDS), "generation": SETTINGS, "reader_prompt": evidence_tools.PROMPT,
              "reader_schema": evidence_tools.SCHEMA, "reader_generation": evidence_tools.GENERATION,
              "max_tools": TOOL_BUDGET, "max_crop_attempts": CROP_LIMIT[args.variant]}
    run = ROOT / "runs" / f"{args.split}-{args.variant}-{sha(json.dumps(config, sort_keys=True).encode())[:12]}"
    items = run / "items"
    items.mkdir(parents=True, exist_ok=True)
    with (run / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run / "config.json", config)
        pending = [r for r in selected if not (items / (r["question_id"] + ".json")).exists()]
        print(run.name, len(pending), "pending", flush=True)
        if pending:
            with agent_server(executable, run):
                for row in pending[:args.max_new]:
                    try:
                        item = run_item(row, args.variant, run, swift)
                    except (OSError, subprocess.SubprocessError) as exc:
                        with (run / "technical-errors.jsonl").open("a") as log:
                            log.write(json.dumps({"question_id": row["question_id"], "error": str(exc), "time": time.time()}) + "\n")
                        raise
                    write_json(items / (row["question_id"] + ".json"), item)
                    print(item["question_id"], item["stop_reason"], item["prediction"], flush=True)
        if all((items / (r["question_id"] + ".json")).exists() for r in rows):
            predictions = {r["question_id"]: json.loads((items / (r["question_id"] + ".json")).read_bytes())["prediction"] for r in rows}
            write_json(run / "predictions.json", predictions)
            score(run)


if __name__ == "__main__":
    main()
