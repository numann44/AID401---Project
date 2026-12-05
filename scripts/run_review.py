"""Run paired baseline-first agents on one frozen manifest. B uses one crop; C may reinspect."""

import argparse
from contextlib import ExitStack
import fcntl
import json
from pathlib import Path
import platform
import shutil
import subprocess
import zipfile

from fetch_assets import ROOT
from prepare_confirmation import MAN, META, A_DEV, load
from prepare_examples import write_json
from review_agent import acquire, attempt, inspect, retry
from run_agent import agent_server
from run_examples import sha

FILES = (
    "run_review.py",
    "review_agent.py",
    "review_evidence.py",
    "review_quotes.py",
    "annual_table.py",
    "prose_amounts.py",
    "pdf_source_check.py",
    "run_agent.py",
    "run_examples.py",
    "evidence_tools.py",
    "financial_tools.py",
    "document_tools.py",
    "table_evidence.py",
    "ocr_crop.swift",
    "prepare_examples.py",
    "agent_loop.py",
)
SELECTED = ROOT / "experiments/review-policy.json"


def policy_path():
    identity = sha(json.dumps(code_hashes(), sort_keys=True).encode())[:12]
    return ROOT / "experiments/review-policies" / identity / "config.json"


def code_hashes():
    return {name: sha(Path(__file__).with_name(name).read_bytes()) for name in FILES}


def freeze_policy():
    from review_agent import (
        READ_PROMPT,
        JUDGE_PROMPT,
        RETRY_PROMPT,
        READ_SCHEMA,
        JUDGE_SCHEMA,
        RETRY_SCHEMA,
        PARAGRAPH_HINT,
        PARAGRAPH_SCHEMA,
        FIRST,
    )

    base = load(A_DEV / "config.json")
    config = {
        "code": code_hashes(),
        "budget": 5,
        "variants": {
            "A": "original single pass",
            "B": "one region",
            "C": "one region plus a feedback-directed second region",
        },
        "prompts": [FIRST, READ_PROMPT, JUDGE_PROMPT, RETRY_PROMPT, PARAGRAPH_HINT],
        "schemas": [READ_SCHEMA, JUDGE_SCHEMA, RETRY_SCHEMA, PARAGRAPH_SCHEMA],
        "development": "dev30",
        "confirmation": load(META),
        "generation": base["generation"],
        "model_revision": base["model_revision"],
        "weights": base["weights"],
        "projector": base["projector"],
        "runtime": base["llama_cpp"],
        "dataset_revision": base["dataset_revision"],
        "swift": subprocess.check_output(["swift", "--version"], text=True).strip(),
        "python": platform.python_version(),
        "decision": "Retain the single-pass draft unless a checked candidate passes a visual review. Evaluate all questions once on confirmation and do not tune on its answers.",
    }
    frozen = policy_path()
    if frozen.exists() and load(frozen) != config:
        raise ValueError("Existing policy snapshot differs.")
    write_json(frozen, config)
    archive = frozen.with_name("source.zip")
    if not archive.exists():
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name in sorted(FILES):
                z.write(Path(__file__).with_name(name), "scripts/" + name)
    print("Policy snapshot:", frozen.relative_to(ROOT), flush=True)


def inputs(split):
    manifest = MAN.with_name(split + ".jsonl")
    rows = list(map(json.loads, manifest.read_bytes().splitlines()))
    hashes = load(META) if split == "confirm30" else load(MAN.with_name("selection.json"))[split]
    if sha(manifest.read_bytes()) != hashes["manifest_sha256"]:
        raise ValueError("Manifest differs from its frozen selection.")
    return rows, hashes["manifest_sha256"]


def baseline_dir(split, mh):
    dirs = [
        p.parent
        for p in (ROOT / "runs").glob(split + "-A-*/config.json")
        if load(p)["manifest_sha256"] == mh
        and load(p)["runner_sha256"] == load(A_DEV / "config.json")["runner_sha256"]
    ]
    if len(dirs) != 1:
        raise ValueError(f"Expected one matching single-pass run for {split}. Found {len(dirs)}.")
    return dirs[0]


def layout(split):
    rows, mh = inputs(split)
    baseline = baseline_dir(split, mh)
    aconfig = load(baseline / "config.json")
    proofs = {}
    for row in rows:
        p = ROOT / row["image_path"]
        h = sha(p.read_bytes())
        if h != aconfig["images_sha256"][row["document_id"]]:
            raise ValueError("Baseline page image differs.")
        proofs[row["document_id"]] = [h, sha(p.with_suffix(".pdf").read_bytes())]
    frozen = policy_path()
    freeze = load(frozen)
    if split != "dev30" and load(SELECTED)["policy_sha256"] != sha(frozen.read_bytes()):
        raise ValueError("Select the development policy before measuring a new split.")
    if freeze["code"] != code_hashes() or aconfig["model_revision"] != freeze["model_revision"]:
        raise ValueError("Review inference does not match the configuration freeze.")
    config = {
        "split": split,
        "policy_sha256": sha(frozen.read_bytes()),
        "policy_path": str(frozen.relative_to(ROOT)),
        "baseline": str(baseline.relative_to(ROOT)),
        "baseline_config_sha256": sha((baseline / "config.json").read_bytes()),
        "manifest_sha256": mh,
        "page_sha256": proofs,
    }
    root = ROOT / "runs/reviews" / (split + "-" + sha(json.dumps(config, sort_keys=True).encode())[:12])
    return rows, baseline, root, config


def checkpoint(path, work):
    if not path.exists():
        write_json(path, work())
    return load(path)


def result(row, draft, steps, reason, proposal):
    calls = draft["calls"] + sum(s["calls"] for s in steps)
    seconds = draft["seconds"] + sum(s["seconds"] for s in steps)
    tools = sum(s["tools"] for s in steps)
    if tools > 5:
        raise ValueError("Agent exceeded its tool budget.")
    accepted = bool(proposal and proposal.get("accepted"))
    prediction = proposal["candidate"] if accepted else draft["prediction"]
    return dict(
        row,
        prediction=prediction,
        draft=draft["prediction"],
        answer_source="source_review" if accepted else "draft",
        status="answered" if prediction[0] is not None else "unanswered",
        stop_reason=reason,
        calls=calls,
        seconds=round(seconds, 3),
        tools_used=tools,
        steps=steps,
    )


def node(path, kind, calls, tools, seconds):
    return {
        "record": str(path.relative_to(ROOT)),
        "kind": kind,
        "calls": calls,
        "tools": tools,
        "seconds": seconds,
    }


def process(row, draft, root, cache):
    uid = row["question_id"]
    logs = root / "traces" / uid
    first = logs / "first.json"
    v = checkpoint(first, lambda: acquire(row, root / "crops" / uid / "1.png", cache))
    if "error" in v:
        steps = [node(first, "plan", 1, 0, v["plan"]["seconds"])]
        record = result(row, draft, steps, v["error"], None)
        return record, record
    steps = [node(first, "plan_crop_ocr", 1, 2, v["plan"]["seconds"] + v["crop"]["seconds"] + v["ocr_seconds"])]
    check = logs / "review1.json"
    trial = checkpoint(check, lambda: attempt(row, draft, v, 3))
    steps.append(node(check, "review", trial["calls"], trial["tools"], trial["seconds"]))
    reason = "accepted" if trial.get("accepted") else trial.get("reason", "unsupported")
    b = result(row, draft, list(steps), reason, trial)
    if trial.get("accepted") or trial.get("keep"):
        return b, b
    if sum(s["tools"] for s in steps) + 2 > 5:
        return b, result(row, draft, steps, "insufficient_budget_for_crop_and_ocr", None)
    choose = logs / "retry.json"
    choice = checkpoint(choose, lambda: dict(zip(("decision", "box"), retry(row, draft, v, reason, trial))))
    steps.append(node(choose, "decide_reread", 1, 0, choice["decision"]["seconds"]))
    if choice["box"] is None:
        return b, result(row, draft, steps, "no_new_region", None)
    second = logs / "second.json"
    v2 = checkpoint(
        second,
        lambda: dict(
            inspect(row, choice["box"], root / "crops" / uid / "2.png"), box=choice["box"], reinspection=True
        ),
    )
    steps.append(node(second, "crop_ocr", 0, 2, v2["crop"]["seconds"] + v2["ocr_seconds"]))
    check2 = logs / "review2.json"
    left = 5 - sum(s["tools"] for s in steps)
    trial2 = checkpoint(check2, lambda: attempt(row, draft, v2, left))
    steps.append(node(check2, "review", trial2["calls"], trial2["tools"], trial2["seconds"]))
    return b, result(
        row, draft, steps, "accepted" if trial2.get("accepted") else trial2.get("reason", "unsupported"), trial2
    )


def run(split, max_new=None):
    rows, base, root, config = layout(split)
    root.mkdir(parents=True, exist_ok=True)
    old = ROOT / "runs/dev30-C-985d1706171d" if split == "dev30" else None
    if old:
        old_cfg = load(old / "config.json")
        if old_cfg["manifest_sha256"] != config["manifest_sha256"] or any(
            old_cfg["sources"][d] != {"png": v[0], "pdf": v[1]} for d, v in config["page_sha256"].items()
        ):
            raise ValueError("Cached source regions belong to different page inputs.")
    with (root / "run.lock").open("a") as lock, ExitStack() as stack:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(root / "config.json", config)
        pending = [
            r
            for r in rows
            if any(not (root / v / "items" / (r["question_id"] + ".json")).exists() for v in ("B", "C"))
        ]
        print(root.relative_to(ROOT), len(pending), "pending", flush=True)
        if pending:
            stack.enter_context(agent_server(shutil.which("llama-server"), root))
        for row in pending[:max_new]:
            uid = row["question_id"]
            draft = load(base / "items" / (uid + ".json"))
            if any(draft[k] != v for k, v in row.items()):
                raise ValueError("Draft is not paired to the same question.")
            results = process(row, draft, root, old)
            for variant, record in zip(("B", "C"), results):
                path = root / variant / "items" / (uid + ".json")
                if path.exists() and load(path) != record:
                    raise ValueError("Previously completed record differs.")
                write_json(path, record)
            print(uid, [(r["answer_source"], r["prediction"]) for r in results], flush=True)
        for v in ("B", "C"):
            items = root / v / "items"
            if all((items / (r["question_id"] + ".json")).exists() for r in rows):
                write_json(
                    root / v / "predictions.json",
                    {r["question_id"]: load(items / (r["question_id"] + ".json"))["prediction"] for r in rows},
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument(
        "--select", action="store_true", help="Select the frozen development policy for confirmation."
    )
    parser.add_argument("--split", choices=("dev30", "confirm30", "test100"))
    parser.add_argument("--max-new", type=int)
    args = parser.parse_args()
    if args.freeze:
        freeze_policy()
    if args.select:
        _, _, dev, _ = layout("dev30")
        if not (dev / "C/metrics.json").exists():
            parser.error("Score all development questions before selecting the policy.")
        selection = {
            "policy_sha256": sha(policy_path().read_bytes()),
            "policy_path": str(policy_path().relative_to(ROOT)),
            "development_run": str(dev.relative_to(ROOT)),
            "metrics_sha256": sha((dev / "C/metrics.json").read_bytes()),
        }
        if SELECTED.exists() and load(SELECTED) != selection:
            parser.error("An independent check is already registered for a different development policy.")
        write_json(SELECTED, selection)
    if args.split:
        run(args.split, args.max_new)
