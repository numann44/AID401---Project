"""Show an actual training example using the archived policy loaded by run_review_snapshot.py."""

import argparse
import fcntl
import json
from pathlib import Path
import shutil

from fetch_assets import ROOT
from prepare_examples import write_json
from run_agent import agent_server
from run_examples import predict, sha
from run_review import checkpoint, load, process


def display(path, draft, agent):
    print("Question:", agent["question"])
    print("Full page:", agent["image_path"])
    print("Single-pass answer:", draft["prediction"])
    for step in agent["steps"]:
        record = load(ROOT / step["record"])
        print("Action:", step["kind"])
        if "plan" in record:
            print("  Full-page observation and region choice:", record["plan"]["parsed"])
        if "crop" in record:
            print("  Selected region:", record["crop"]["crop_path"])
        if "validation" in record:
            print("  Source check:", json.dumps(record["validation"], ensure_ascii=False))
        if "calculator" in record:
            print("  Calculator:", json.dumps(record["calculator"], ensure_ascii=False))
        if "judge" in record:
            print("  Review:", record["judge"]["parsed"])
        if "pdf_source_check" in record:
            print("  Embedded source check:", json.dumps(record["pdf_source_check"], ensure_ascii=False))
        if "decision" in record:
            print("  Next decision:", record["decision"]["parsed"])
        if "reason" in record:
            print("  Feedback:", record["reason"])
    print("Agent answer:", agent["prediction"], "from", agent["answer_source"])
    print("Stop reason:", agent["stop_reason"])
    print("Records:", path.relative_to(ROOT))


def main(snapshot, arguments):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question_id", help="An ID in the two-question training manifest")
    args = parser.parse_args(arguments)
    manifest = ROOT / "data/manifests/train2.jsonl"
    rows = {r["question_id"]: r for r in map(json.loads, manifest.read_bytes().splitlines())}
    if args.question_id not in rows:
        parser.error("Choose a training example: " + ", ".join(rows))
    row = rows[args.question_id]
    # The snapshot runner has already checked the archived files before importing this module.
    image = ROOT / row["image_path"]
    fingerprint = sha(
        snapshot.read_bytes()
        + manifest.read_bytes()
        + image.read_bytes()
        + image.with_suffix(".pdf").read_bytes()
    )[:12]
    path = ROOT / "runs/review-demos" / fingerprint / args.question_id
    path.mkdir(parents=True, exist_ok=True)
    with (path / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not (path / "C.json").exists():
            with agent_server(shutil.which("llama-server"), path):
                draft = checkpoint(path / "A.json", lambda: predict(row))
                b, c = process(row, draft, path, None)
                write_json(path / "B.json", b)
                write_json(path / "C.json", c)
        display(path, load(path / "A.json"), load(path / "C.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Replay the original page, region choices and checks from a completed review."
    )
    parser.add_argument("run", type=Path)
    parser.add_argument("question_id")
    parser.add_argument("--variant", choices=("B", "C"), default="C")
    args = parser.parse_args()
    run = args.run.resolve()
    baseline = ROOT / load(run / "config.json")["baseline"]
    name = args.question_id + ".json"
    display(run, load(baseline / "items" / name), load(run / args.variant / "items" / name))
