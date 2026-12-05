"""Check the selected review policy and final inputs. Explicitly pass --run to execute the final evaluation."""

import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from check_final import verify as verify_assets
from fetch_assets import ROOT
from prepare_confirmation import load
from run_examples import sha
from score_review import score


def preflight():
    with redirect_stdout(io.StringIO()):
        verify_assets()
    print("Verified the original model, evaluator, runtime, and all 100 unlabelled pages and source PDFs.")
    chosen = load(ROOT / "experiments/review-policy.json")
    policy = ROOT / chosen["policy_path"]
    frozen = load(policy)
    if sha(policy.read_bytes()) != chosen["policy_sha256"]:
        raise ValueError("Selected policy hash differs.")
    with ZipFile(policy.with_name("source.zip")) as archive:
        for name, digest in frozen["code"].items():
            if sha(archive.read("scripts/" + name)) != digest:
                raise ValueError(f"Archived code differs: {name}")
    dev = ROOT / chosen["development_run"]
    baseline = load(ROOT / load(dev / "config.json")["baseline"] / "config.json")
    for field in ("model_revision", "weights", "projector", "dataset_revision", "generation"):
        if baseline[field] != frozen[field]:
            raise ValueError(f"The selected review and its single-pass baseline disagree on {field}.")
    if (
        frozen["code"]["run_examples.py"] != baseline["runner_sha256"]
        or frozen["runtime"] != baseline["llama_cpp"]
    ):
        raise ValueError("The selected review and its baseline use different inference builds.")
    if sha((dev / "C/metrics.json").read_bytes()) != chosen["metrics_sha256"]:
        raise ValueError("The selected development scores changed.")
    print("Selected review policy:", policy.relative_to(ROOT))
    comparison = load(dev / "comparison.json")
    print("Development correct:", {v: r["correct"] for v, r in comparison["totals"].items()})
    for config in (ROOT / "runs/reviews").glob("confirm30-*/config.json"):
        if (
            load(config)["policy_sha256"] == chosen["policy_sha256"]
            and (config.parent / "comparison.json").is_file()
        ):
            m = load(config.parent / "comparison.json")
            print("Independent development correct:", {v: r["correct"] for v, r in m["totals"].items()})
    return policy


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="store_true", help="Run A then the two review policies on the 100 final questions."
    )
    args = parser.parse_args()
    selected = preflight()
    if args.run:
        subprocess.run(
            [sys.executable, "-u", ROOT / "scripts/run_examples.py", "--split", "test100"], check=True
        )
        subprocess.run(
            [
                sys.executable,
                "-u",
                ROOT / "scripts/run_review_snapshot.py",
                selected,
                "--",
                "--split",
                "test100",
            ],
            check=True,
        )
        runs = [
            p.parent
            for p in (ROOT / "runs/reviews").glob("test100-*/config.json")
            if load(p)["policy_sha256"] == sha(selected.read_bytes())
        ]
        if len(runs) != 1:
            raise ValueError("Expected exactly one final comparison for the selected configuration.")
        score(runs[0])
