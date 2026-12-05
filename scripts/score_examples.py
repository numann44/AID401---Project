"""Score saved answers locally with the dataset authors' pinned evaluator."""
import argparse
import csv
import io
import json
from pathlib import Path
from statistics import mean, median
import sys

from fetch_assets import METRIC_DIR, METRIC_REV
from prepare_examples import GOLD, atomic_write, write_json


def evaluator():
    sys.path.insert(0, str(METRIC_DIR))
    from tatqa_metric import TaTQAEmAndF1
    return TaTQAEmAndF1


def check_controls(gold):
    metric_class = evaluator()
    for uid, label in gold.items():
        for prediction, scale, expected in [(label["answer"], label["scale"], 1), (None, "", 0)]:
            metric = metric_class()
            metric(label, str(prediction) if isinstance(prediction, (float, int)) else prediction, scale)
            if metric.get_overall_metric()[0] != expected:
                raise RuntimeError(f"Evaluator control failed: {uid}")


def score(run_dir):
    config = run_dir / "config.json"
    split = json.loads(config.read_bytes())["split"] if config.exists() else "train2"
    if split not in {"train2", "dev30", "test100"}:
        raise ValueError(f"Unknown split: {split}")
    metric_class = evaluator()
    gold = json.loads((GOLD.parent / f"{split}.json").read_bytes())
    check_controls(gold)
    predictions = json.loads((run_dir / "predictions.json").read_bytes())
    if set(predictions) != set(gold):
        raise ValueError(f"Prediction IDs must match all {len(gold)} {split} question IDs")
    overall = metric_class()
    answers = {}
    errors = io.StringIO()
    writer = csv.writer(errors)
    writer.writerow(["question_id", "answer", "scale", "reference", "reference_scale",
                     "group", "matching_scales_with_same_number"])
    for uid, label in gold.items():
        ans, scale = predictions[uid]
        metric = metric_class()
        metric(label, ans, scale)
        overall(label, ans, scale)
        em = metric.get_overall_metric()[0]
        answers[uid] = {"answer": ans, "scale": scale, "reference": label["answer"],
                        "reference_scale": label["scale"], "exact_match": em}
        if "group" in label:
            answers[uid]["group"] = label["group"]
        if not em:
            matching = []
            if ans is not None:
                for unit in ("", "thousand", "million", "billion", "percent"):
                    if unit == scale:
                        continue
                    diagnostic = metric_class()
                    diagnostic(label, ans, unit)
                    if diagnostic.get_overall_metric()[0]:
                        matching.append(unit)
            answers[uid]["matching_scales_with_same_number"] = matching
            writer.writerow([uid, ans, scale, label["answer"], label["scale"],
                             label.get("group", ""), json.dumps(matching)])
    exact, f1, *_ = overall.get_overall_metric()
    result = {"split": split, "questions": len(gold), "correct": int(sum(
        row["exact_match"] for row in answers.values())), "exact_match": exact, "f1": f1,
        "metric_revision": METRIC_REV, "items": answers}
    groups = {}
    for row in answers.values():
        if "group" in row:
            groups.setdefault(row["group"], []).append(row)
    for group, rows in groups.items():
        result.setdefault("by_group", {})[group] = {
            "questions": len(rows), "correct": int(sum(r["exact_match"] for r in rows)),
            "exact_match": mean(r["exact_match"] for r in rows),
            "unanswered": sum(r["answer"] is None for r in rows),
            "scale_only_recoverable": sum(bool(r.get("matching_scales_with_same_number")) for r in rows)}
    if (run_dir / "items").is_dir():
        records = [json.loads((run_dir / "items" / f"{uid}.json").read_bytes()) for uid in gold]
        if any(r["prediction"] != predictions[r["question_id"]] for r in records):
            raise ValueError("Saved per-question and exported predictions disagree")
        durations = [r["seconds"] for r in records]
        result["timing"] = {"total_request_seconds": round(sum(durations), 3),
                            "mean_seconds": round(mean(durations), 3),
                            "median_seconds": round(median(durations), 3),
                            "model_calls": sum(r["calls"] for r in records)}
    write_json(run_dir / "metrics.json", result)
    atomic_write(run_dir / "errors.csv", errors.getvalue().encode())
    print(f"Official exact match: {result['correct']}/{len(gold)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    score(parser.parse_args().run_dir)
