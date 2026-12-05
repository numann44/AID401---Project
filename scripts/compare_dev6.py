"""Compare A/B/C on the frozen pilot, development or test set and audit rendered rereads."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

from fetch_assets import ROOT
from prepare_examples import GOLD, MANIFEST, write_json
from run_examples import sha
from score_examples import check_controls, evaluator


def load(path):
    return json.loads(path.read_bytes())


def trace_summary(item, run, verify_images):
    views = []
    trace = item["trace"]
    if trace[-1]["stop_reason"] != item["stop_reason"] or sum(s["tool_cost"] for s in trace) != item["tools_used"]:
        raise ValueError(f"Trace counters or stop reason disagree for {item['question_id']}")
    for step in trace:
        inspect = step.get("inspection")
        if not inspect or not inspect["crop"]["ok"]:
            continue
        crop = inspect["crop"]
        path = ROOT / crop["crop_path"]
        if not path.is_relative_to(run) or (verify_images and sha(path.read_bytes()) != crop["sha256"]):
            raise ValueError(f"Wrong or changed crop in {path}")
        feedback = step["feedback"]
        reading = inspect["observation"]["reading"] or {}
        views.append({"step": step["step"], "action": step["decision"]["parsed"]["action"],
                      "box": step["render_box"], "image": crop["crop_path"], "sha256": crop["sha256"],
                      "reason": step["decision"]["parsed"]["observation"],
                      "operation": reading.get("operation"), "evidence": reading.get("evidence", []),
                      "previous_feedback": step["context"]["feedback"], "validation": feedback["validation"]})
    return {"stop": item["stop_reason"], "tools": item["tools_used"], "views": views,
            "reread": len({view["sha256"] for view in views}) > 1,
            "actions": [(step["decision"].get("parsed") or {}).get("action") for step in trace]}


def compare(runs, verify_images=False, full_dev=False, final_test=False):
    split = "test100" if final_test else "dev30"
    full = full_dev or final_test
    parent = MANIFEST.with_name(split + ".jsonl").read_bytes()
    expected_hash = load(MANIFEST.with_name("selection.json"))[split]["manifest_sha256"]
    if sha(parent) != expected_hash:
        raise ValueError("Parent manifest differs from frozen selection")
    selection = parent if full else MANIFEST.with_name("dev6.jsonl").read_bytes()
    if not full and sha(selection) != "edbbe71880b55b1e2dde2a0e9dfba591d583259aebf7cd1cbf0408f85e9e0a58":
        raise ValueError("Pilot differs from frozen selection")
    rows = [json.loads(line) for line in selection.splitlines()]
    labels = load(GOLD.with_name(split + ".json"))
    row_ids = {r["question_id"] for r in rows}
    if full and (row_ids != set(labels) or len(rows) != len(row_ids) or len(rows) != (100 if final_test else 30)):
        raise ValueError("A full comparison requires one row per labelled question.")
    check_controls({r["question_id"]: labels[r["question_id"]] for r in rows})
    configs = {v: load(path / "config.json") for v, path in runs.items()}
    base = configs["A"]
    for v, config in configs.items():
        if config["variant"] != v or config["split"] != split:
            raise ValueError(f"Wrong variant or split for {v}")
        if any(config[k] != base[k] for k in ("manifest_sha256", "model_revision", "weights", "projector",
                                               "dataset_revision", "generation", "long_edge", "llama_cpp", "server_args")):
            raise ValueError("Different manifests or models")
        if full and {p.stem for p in (runs[v] / "items").glob("*.json")} != row_ids:
            raise ValueError(f"Run {v} must have exactly the frozen item IDs.")
    if final_test:
        freeze = load(ROOT / "experiments/final-freeze.json")
        for v, config in configs.items():
            path = ROOT / freeze["dev_runs"][v] / "config.json"
            if sha(path.read_bytes()) != freeze["sha256"][str(path.relative_to(ROOT))]:
                raise ValueError(f"Modified development configuration for {v}")
            ignored = {"split", "manifest_sha256", "sources" if v != "A" else "images_sha256"}
            dev = load(path)
            if {k: val for k, val in dev.items() if k not in ignored} != {k: val for k, val in config.items() if k not in ignored}:
                raise ValueError(f"Final inference settings differ from the development freeze for {v}.")
    if expected_hash != base["manifest_sha256"]:
        raise ValueError("Parent manifest changed")
    differences = {k for k in configs["B"].keys() | configs["C"].keys() if configs["B"].get(k) != configs["C"].get(k)}
    if differences != {"variant", "max_crop_attempts"}:
        raise ValueError(f"Unexpected ablation configuration differences: {differences}")
    metric = evaluator()
    items = {}
    for row in rows:
        uid = row["question_id"]
        doc = row["document_id"]
        label = labels[uid]
        image_hash = configs["B"]["sources"][doc]["png"]
        if image_hash != base["images_sha256"][doc] or (verify_images and sha((ROOT / row["image_path"]).read_bytes()) != image_hash):
            raise ValueError(f"Source image mismatch for {uid}")
        if verify_images and sha((ROOT / row["image_path"]).with_suffix(".pdf").read_bytes()) != configs["B"]["sources"][doc]["pdf"]:
            raise ValueError(f"Source PDF mismatch for {uid}")
        record = {"question": row["question"], "document_id": doc, "group": label["group"],
                  "reference": label["answer"], "reference_scale": label["scale"]}
        for v, run in runs.items():
            item = load(run / "items" / f"{uid}.json")
            if any(row[k] != item[k] for k in row):
                raise ValueError(f"Item does not match manifest: {uid}")
            answer, scale = item["prediction"]
            scorer = metric()
            scorer(label, answer, scale)
            record[v] = {"prediction": [answer, scale], "em": int(scorer.get_overall_metric()[0]),
                         "seconds": item["seconds"], "calls": item["calls"], "status": item["status"]}
            if v != "A":
                record[v].update(trace_summary(item, run, verify_images))
                if record[v]["tools"] > configs[v]["max_tools"] or item["crop_attempts"] > configs[v]["max_crop_attempts"]:
                    raise ValueError(f"Budget exceeded: {uid} {v}")
        b, c = record["B"]["views"], record["C"]["views"]
        record["same_first_crop"] = b[0]["sha256"] == c[0]["sha256"] if b and c else None
        items[uid] = record
    totals = {}
    for v in runs:
        results = [r[v] for r in items.values()]
        totals[v] = {"correct": sum(x["em"] for x in results), "questions": len(rows),
                     "by_group": {g: sum(r[v]["em"] for r in items.values() if r["group"] == g)
                                  for g in ("direct", "arithmetic")},
                     "unanswered": sum(x["prediction"][0] is None for x in results),
                     "model_calls": sum(x["calls"] for x in results), "tool_calls": sum(x.get("tools", 0) for x in results),
                     "median_seconds": median(x["seconds"] for x in results),
                     "total_seconds": round(sum(x["seconds"] for x in results), 3),
                     "questions_reread": sum(x.get("reread", False) for x in results),
                     "stop_reasons": dict(Counter(x["stop"] for x in results if "stop" in x))}
    paired = {}
    for a, b in (("A", "B"), ("A", "C"), ("B", "C")):
        fixes = [uid for uid, r in items.items() if r[a]["em"] < r[b]["em"]]
        losses = [uid for uid, r in items.items() if r[a]["em"] > r[b]["em"]]
        assert len(fixes) - len(losses) == totals[b]["correct"] - totals[a]["correct"]
        paired[f"{b}-{a}"] = {"fixed": fixes, "lost": losses}
    return {("manifest_sha256" if full else "pilot_sha256"): sha(selection),
            "runs": {v: str(p.relative_to(ROOT)) for v, p in runs.items()},
            "totals": totals, "paired": paired, "items": items}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for variant in ("A", "B", "C"):
        parser.add_argument(variant, type=Path)
    parser.add_argument("--verify-images", action="store_true", help="Also verify local page and crop bytes")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--full-dev", action="store_true", help="Compare all 30 development questions")
    selection.add_argument("--final-test", action="store_true", help="Compare all 100 final questions")
    args = parser.parse_args()
    runs = {v: getattr(args, v).resolve() for v in ("A", "B", "C")}
    results = compare(runs, verify_images=args.verify_images, full_dev=args.full_dev, final_test=args.final_test)
    pair_id = sha(json.dumps(results["runs"], sort_keys=True).encode())[:12]
    directory = "test100-comparisons" if args.final_test else ("dev30-comparisons" if args.full_dev else "dev6-comparisons")
    output = ROOT / "runs" / directory / pair_id / "comparison.json"
    write_json(output, results)
    print(output.relative_to(ROOT), json.dumps(results["totals"], ensure_ascii=False))
