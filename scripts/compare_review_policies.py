"""Replay frozen development candidates, select on development, and evaluate the selected policy once."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from fetch_assets import ROOT
from prepare_examples import write_json
from score_review import score


def evaluate(snapshot, split):
    command = [sys.executable, "-u", ROOT / "scripts/run_review_snapshot.py", snapshot, "--", "--split", split]
    subprocess.run(command, check=True)
    matches = [
        path.parent
        for path in (ROOT / "runs/reviews").glob(f"{split}-*/config.json")
        if json.loads(path.read_bytes())["policy_path"] == str(snapshot.relative_to(ROOT))
    ]
    if len(matches) != 1:
        raise ValueError("Expected one run matching the archived policy and split.")
    score(matches[0])
    return matches[0], json.loads((matches[0] / "comparison.json").read_bytes())


def rank(candidate):
    return (
        -candidate["C_correct"],
        candidate["lost_to_A"],
        -candidate["B_correct"],
        -candidate["training_tool_net"],
        candidate["C_model_calls"],
        candidate["snapshot"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "snapshots",
        nargs="*",
        type=Path,
        help="Development policy config.json files; defaults to the registered candidate list.",
    )
    parser.add_argument("--confirm", action="store_true", help="Register the winner and run on confirm30.")
    args = parser.parse_args()
    candidates = []
    registered = json.loads((ROOT / "experiments/review-candidates.json").read_bytes())
    registered_paths = [
        ROOT / "experiments/review-policies" / meta["id"] / "config.json" for meta in registered["snapshots"]
    ]
    snapshots = registered_paths if args.confirm else (args.snapshots or registered_paths)
    for path in snapshots:
        snapshot = path.resolve()
        run, summary = evaluate(snapshot, "dev30")
        totals = summary["totals"]
        training_net = 0
        if "annual_table.py" in json.loads(snapshot.read_bytes())["code"]:
            subprocess.run(
                [
                    sys.executable,
                    ROOT / "scripts/run_review_snapshot.py",
                    snapshot,
                    "--",
                    "--training-tool-check",
                ],
                check=True,
            )
            audit = ROOT / "runs/training-table-audit/by-policy" / (snapshot.parent.name + ".json")
            groups = json.loads(audit.read_bytes())["groups"].values()
            training_net = sum(2 * g["correct"] - g["answered"] for g in groups)
        candidates.append(
            {
                "snapshot": str(snapshot.relative_to(ROOT)),
                "run": str(run.relative_to(ROOT)),
                "C_correct": totals["C"]["correct"],
                "B_correct": totals["B"]["correct"],
                "lost_to_A": summary["paired"]["C-A"]["lost"],
                "C_model_calls": totals["C"]["model_calls"],
                "training_tool_net": training_net,
            }
        )
    candidates.sort(key=rank)
    for candidate in candidates:
        print(candidate, flush=True)
    if not args.confirm:
        return
    selected = ROOT / candidates[0]["snapshot"]
    subprocess.run(
        [sys.executable, ROOT / "scripts/run_review_snapshot.py", selected, "--", "--select"], check=True
    )
    write_json(
        ROOT / "experiments/review-selection.json",
        {
            "rule": "Maximize C correct on dev30, minimize correct A answers lost, maximize B correct, maximize correct minus incorrect table-tool proposals on 40 training pages, minimize C model calls, then sort by snapshot name.",
            "candidates": candidates,
            "selected": candidates[0]["snapshot"],
        },
    )
    evaluate(selected, "confirm30")
    subprocess.run([sys.executable, ROOT / "scripts/final_review.py"], check=True)


if __name__ == "__main__":
    main()
