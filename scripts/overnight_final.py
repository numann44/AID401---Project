"""Supervise the frozen final evaluation and verify its report tables on completion."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from final_review import preflight
from fetch_assets import ROOT
from prepare_confirmation import load
from prepare_examples import atomic_write, write_json
from run_examples import sha
from score_review import score


STATE = ROOT / "runs/final-overnight"
NO_PROGRESS_SECONDS = 20 * 60


def progress():
    """Count durable question and action checkpoints, without reading model outputs."""
    patterns = {
        "A": "test100-A-*/items/*.json",
        "B": "reviews/test100-*/B/items/*.json",
        "C": "reviews/test100-*/C/items/*.json",
        "actions": "reviews/test100-*/traces/*/*.json",
    }
    return {k: sum(1 for _ in (ROOT / "runs").glob(pattern)) for k, pattern in patterns.items()}


def stop_group(process):
    # Each attempt owns its own session, including its local model server.
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def watch(command, logfile, *, snapshot=progress, stall_after=NO_PROGRESS_SECONDS, interval=20):
    mark, changed = snapshot(), time.monotonic()
    with logfile.open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while process.poll() is None:
                try:
                    process.wait(timeout=interval)
                except subprocess.TimeoutExpired:
                    current = snapshot()
                    if current != mark:
                        mark, changed = current, time.monotonic()
                        print(current, flush=True)
                    elif time.monotonic() - changed >= stall_after:
                        return "No checkpoint within the watchdog interval."
        finally:
            stop_group(process)
    if process.returncode == 0:
        return None
    with logfile.open("rb") as log:
        log.seek(max(0, logfile.stat().st_size - 12000))
        tail = log.read().decode(errors="replace")
    recoverable = ("timed out", "timeout", "connection reset", "connection refused", "connection aborted",
                   "remote end closed", "broken pipe", "model server exited", "address already in use",
                   "http error 5", "resource temporarily unavailable", "sigkill", "sigterm", "sigabrt", "sigsegv")
    if process.returncode < 0 or any(message in tail.lower() for message in recoverable):
        return f"Worker exited with code {process.returncode}. See {logfile.name}."
    raise RuntimeError(f"Final worker failed. See {logfile}.\n{tail[-2200:]}")


def finish(run):
    """Re-score from saved answers and check the exact same IDs and paired arithmetic."""
    comparison = run / "comparison.json"
    first = comparison.read_bytes()
    score(run)
    if comparison.read_bytes() != first:
        raise ValueError("Re-scoring changed the comparison.")
    data = load(comparison)
    cfg = load(run / "config.json")
    manifest = ROOT / "data/manifests" / (cfg["split"] + ".jsonl")
    ids = [json.loads(line)["question_id"] for line in manifest.read_bytes().splitlines()]
    if len(set(ids)) != len(ids) or sha(manifest.read_bytes()) != cfg["manifest_sha256"]:
        raise ValueError("Manifest does not match the run.")
    rows = []
    for v in "ABC":
        path = ROOT / cfg["baseline"] if v == "A" else run / v
        metrics = data["totals"][v]
        if set(load(path / "predictions.json")) != set(ids) or metrics["questions"] != len(ids):
            raise ValueError(f"Incomplete {v} predictions.")
        def group(name):
            g = metrics["by_group"][name]
            return f"{g['correct']}/{g['questions']}"
        rows.append(f"| {v} | {metrics['correct']}/{len(ids)} | {metrics['exact_match']:.1%} | "
                    f"{group('direct')} | {group('arithmetic')} | {metrics['unanswered']} | "
                    f"{metrics['model_calls']} | {metrics['charged_tools']} | {metrics['median_seconds']:.1f} |")
    lines = [f"# {cfg['split']} evaluation results", "",
             "| System | Correct | Exact Match | Direct | Arithmetic | Unanswered | Model calls | Tool actions | Median seconds |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|", *rows, "",
             "| Comparison | Corrected | Lost | Net correct |", "|---|---:|---:|---:|"]
    for pair in ("B-A", "C-A", "C-B"):
        v, w = pair.split("-")
        p = data["paired"][pair]
        diff = data["totals"][v]["correct"] - data["totals"][w]["correct"]
        if diff != p["net"] or diff != p["gained"] - p["lost"]:
            raise ValueError(f"Paired scores disagree for {pair}.")
        lines.append(f"| {pair} | {p['gained']} | {p['lost']} | {diff:+d} |")
    rr = data["rereads"]
    lines += ["", f"Questions with a second inspection in C: {rr['questions_with_second_region']}. "
              f"Predictions changed: {rr['answers_changed']}. Newly source-supported answers: "
              f"{rr['newly_source_supported']}.", "",
              "Counts and timings include the shared steps of each system. Summing the three systems' "
              "timings would count the shared full-page response and first inspection more than once.", "",
              "| System | Errors corrected by changing only the scale | "
              "Answers supported by the agent's source check | Correct among supported |",
              "|---|---:|---:|---:|"]
    for v in "ABC":
        metrics = data["totals"][v]
        evidence = metrics.get("evidence_only")
        supported = len(ids) - evidence["unanswered"] if evidence else "n/a"
        correct = evidence["correct"] if evidence else "n/a"
        lines.append(f"| {v} | {metrics['scale_only_recoverable']} | {supported} | {correct} |")
    lines += ["", "The scale diagnostic holds the submitted number fixed and tries the other official scale labels. "
              "It does not alter the scores above.", "",
              "[All paired answers](paired.csv) · [Action counts and per-system metrics](comparison.json)", ""]
    atomic_write(run / "results.md", "\n".join(lines).encode())
    return {"split": cfg["split"], "policy_sha256": cfg["policy_sha256"], "manifest_sha256": cfg["manifest_sha256"],
            "questions": len(ids), "comparison_sha256": sha(first), "results": str((run / "results.md").relative_to(ROOT))}


def run_with_retries(command, directory, *, snapshot=progress, sleep=time.sleep, **watch_options):
    failures = 0
    while True:
        before = snapshot()
        attempt = directory / f"attempt-{time.time_ns()}.log"
        print("Running the evaluation.", attempt, flush=True)
        issue = watch(command, attempt, snapshot=snapshot, **watch_options)
        if issue is None:
            return
        after = snapshot()
        failures = failures + 1 if after == before else 1
        print(issue, after, flush=True)
        if failures >= 3:
            raise RuntimeError(f"Repeated failure at the same checkpoint. Inspect {attempt}.")
        sleep(30 * failures)


def supervise(wait_for_power=False):
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "supervisor.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        policy = preflight()
        if wait_for_power:
            print("Waiting for AC power.", flush=True)
            while "AC Power" not in subprocess.check_output(["/usr/bin/pmset", "-g", "batt"], text=True).splitlines()[0]:
                time.sleep(20)
        command = [sys.executable, "-u", str(ROOT / "scripts/final_review.py"), "--run"]
        run_with_retries(command, STATE)
        runs = [p.parent for p in (ROOT / "runs/reviews").glob("test100-*/config.json")
                if load(p)["policy_sha256"] == sha(policy.read_bytes())]
        if len(runs) != 1:
            raise ValueError("Expected one final run for the selected policy.")
        result = finish(runs[0])
        if result["questions"] != 100:
            raise ValueError("Expected 100 final questions.")
        write_json(STATE / "completed.json", result)
        print(result, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Start or resume the frozen evaluation.")
    parser.add_argument("--wait-for-power", action="store_true", help="Begin inference when the Mac has AC power.")
    args = parser.parse_args()
    if args.run:
        supervise(args.wait_for_power)
    else:
        preflight()
        print("Saved final checkpoints:", progress())
