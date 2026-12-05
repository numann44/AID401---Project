"""Rebuild paired official scores and audit the source and action records for a review run."""

import argparse
from collections import Counter, defaultdict
import csv
import io
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from document_tools import crop_region
from fetch_assets import ROOT, METRIC_REV
from prepare_examples import GOLD, MANIFEST, atomic_write, write_json
from prepare_confirmation import load
from run_examples import sha
from score_examples import evaluator, check_controls


def csv_file(path, rows):
    if not rows:
        return
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    atomic_write(path, stream.getvalue().encode())


def matching_scales(metric_class, label, prediction, exact_match):
    """List scale-only counterfactuals that pass the official scoring rule."""
    answer, reported = prediction
    if exact_match or answer is None:
        return []
    passing = []
    for scale in ("", "thousand", "million", "billion", "percent"):
        if scale != reported:
            metric = metric_class()
            metric(label, answer, scale)
            if metric.get_overall_metric()[0]:
                passing.append(scale)
    return passing


def trace_summary(item):
    """Count performed actions and record the first observed verification failure, if any."""
    counts = Counter()
    first_issue = None
    for step in item.get("steps", []):
        kind = step["kind"]
        if kind in ("plan_crop_ocr", "crop_ocr"):
            counts.update(("render", "ocr"))
            if kind == "crop_ocr":
                counts["second_region"] += 1
        if kind != "review":
            continue
        attempt = load(ROOT / step["record"])
        for field in (
            "draft_formula",
            "draft_row_unit",
            "prose_period_amounts",
            "pdf_source_check",
            "matched_annual_row",
            "reading",
            "judge",
            "calculator",
        ):
            if field in attempt:
                counts[field] += 1
        if not first_issue and not attempt.get("accepted"):
            first_issue = attempt.get("reason")
    if counts["render"] + counts["ocr"] + counts["calculator"] + counts["pdf_source_check"] != item.get(
        "tools_used", 0
    ):
        raise ValueError("Recorded crop, OCR and calculator executions do not reproduce the tool count.")
    return dict(counts), first_issue


def evidence_only(path, records, gold, metric_class):
    predictions = {}
    verified = 0
    metric = metric_class()
    correct = 0
    for uid, item in records.items():
        accepted = item["answer_source"] == "source_review"
        prediction = item["prediction"] if accepted else [None, ""]
        predictions[uid] = prediction
        verified += int(accepted)
        metric(gold[uid], *prediction)
        one = metric_class()
        one(gold[uid], *prediction)
        correct += int(one.get_overall_metric()[0])
    count = len(predictions)
    write_json(path / "evidence_only_predictions.json", predictions)
    result = {
        "correct": correct,
        "questions": count,
        "unanswered": count - verified,
        "exact_match": metric.get_overall_metric()[0],
        "precision_among_verified": correct / verified if verified else None,
    }
    write_json(path / "evidence_only_metrics.json", result)
    return result


def verify_crop(crop, row, seen):
    path = ROOT / crop["crop_path"]
    key = (path, crop["sha256"], row["document_id"], row["page"])
    if key in seen:
        return
    if crop["document_id"] != row["document_id"] or crop["page"] != row["page"]:
        raise ValueError("Crop document or page differs from the input.")
    if path.is_file():
        digest = sha(path.read_bytes())
    else:
        # Generated PNGs are local-only. Recreate the exact bytes from the archived box on a clean checkout.
        pdf = (ROOT / row["image_path"]).with_suffix(".pdf")
        with TemporaryDirectory() as temp:
            temporary = Path(temp) / "crop.png"
            rendered = crop_region(pdf, row["page"], crop["box"], temporary)
            if not rendered["ok"]:
                raise ValueError(f"Cannot reconstruct the evaluation crop: {rendered['error']}")
            digest = sha(temporary.read_bytes())
    if digest != crop["sha256"]:
        raise ValueError("Crop hash mismatch.")
    seen.add(key)


def score(root):
    cfg = load(root / "config.json")
    split = cfg["split"]
    manifest = MANIFEST.with_name(split + ".jsonl")
    if sha(manifest.read_bytes()) != cfg["manifest_sha256"]:
        raise ValueError("Manifest hash mismatch.")
    rows = list(map(json.loads, manifest.read_bytes().splitlines()))
    ids = [r["question_id"] for r in rows]
    gold = load(GOLD.with_name(split + ".json"))
    if len(set(ids)) != len(ids) or set(ids) != set(gold):
        raise ValueError("Manifest and labels disagree.")
    check_controls(gold)
    cls = evaluator()
    totals = {}
    scores = {}
    records = {}
    costs = {}
    paired = []
    checked_crops = set()
    for v in ("A", "B", "C"):
        path = ROOT / cfg["baseline"] if v == "A" else root / v
        preds = load(path / "predictions.json")
        files = {p.stem for p in (path / "items").glob("*.json")}
        if set(ids) != set(preds) or files != set(ids):
            raise ValueError("Incomplete or unexpected prediction IDs.")
        scores[v] = {}
        records[v] = {}
        items = {}
        groups = defaultdict(list)
        summed = cls()
        stop = Counter()
        actions = Counter()
        for r in rows:
            uid = r["question_id"]
            item = load(path / "items" / (uid + ".json"))
            prediction = preds[uid]
            if any(item[k] != val for k, val in r.items()) or item["prediction"] != prediction:
                raise ValueError(f"Question or answer differs in the record: {uid}")
            if v != "A":
                if item["draft"] != records["A"][uid]["prediction"]:
                    raise ValueError("The draft differs from A.")
                steps = item["steps"]
                if sum(s["tools"] for s in steps) != item["tools_used"] or item["tools_used"] > 5:
                    raise ValueError("Tool accounting mismatch.")
                if item["calls"] != records["A"][uid]["calls"] + sum(s["calls"] for s in steps):
                    raise ValueError("Model call accounting mismatch.")
                for step in steps:
                    tr = load(ROOT / step["record"])
                    if "crop" in tr:
                        verify_crop(tr["crop"], r, checked_crops)
                if v == "C" and steps[: len(records["B"][uid]["steps"])] != records["B"][uid]["steps"]:
                    raise ValueError("The ablations do not share their first inspection.")
            records[v][uid] = item
            m = cls()
            m(gold[uid], *prediction)
            summed(gold[uid], *prediction)
            em = int(m.get_overall_metric()[0])
            alternatives = matching_scales(cls, gold[uid], prediction, em)
            performed, first_issue = trace_summary(item)
            actions.update(performed)
            scores[v][uid] = em
            groups[gold[uid]["group"]].append(em)
            stop[item.get("answer_source", "single_pass")] += 1
            items[uid] = {
                "exact_match": em,
                "prediction": prediction,
                "group": gold[uid]["group"],
                "answer_source": item.get("answer_source", "single_pass"),
                "scale_only_matches": alternatives,
                "actions": performed,
                "first_review_issue": first_issue,
            }
        ts = [i["seconds"] for i in records[v].values()]
        cs = [i["calls"] for i in records[v].values()]
        tc = [i.get("tools_used", 0) for i in records[v].values()]
        costs[v] = {
            "model_calls": sum(cs),
            "median_model_calls": median(cs),
            "charged_tools": sum(tc),
            "total_seconds": round(sum(ts), 3),
            "median_seconds": round(median(ts), 3),
        }
        overall = summed.get_overall_metric()[0]
        totals[v] = {
            "correct": sum(scores[v].values()),
            "questions": len(ids),
            "exact_match": overall,
            "by_group": {k: {"correct": sum(x), "questions": len(x)} for k, x in groups.items()},
            "unanswered": sum(p[0] is None for p in preds.values()),
            "scale_only_recoverable": sum(bool(i["scale_only_matches"]) for i in items.values()),
            "performed_actions": dict(actions),
            "answer_sources": dict(stop),
            **costs[v],
        }
        if v != "A":
            totals[v]["evidence_only"] = evidence_only(root / v, records[v], gold, cls)
        write_json(
            root / v / "metrics.json",
            {"split": split, "metric_revision": METRIC_REV, **totals[v], "items": items},
        )
    stats = {}
    for v, w in (("C", "A"), ("B", "A"), ("C", "B")):
        up = [u for u in ids if scores[v][u] > scores[w][u]]
        down = [u for u in ids if scores[v][u] < scores[w][u]]
        assert totals[v]["correct"] - totals[w]["correct"] == len(up) - len(down)
        stats[v + "-" + w] = {
            "gained": len(up),
            "lost": len(down),
            "net": len(up) - len(down),
            "gained_ids": up,
            "lost_ids": down,
        }
    for r in rows:
        u = r["question_id"]
        data = dict(
            question_id=u,
            group=gold[u]["group"],
            question=r["question"],
            reference=json.dumps(gold[u]["answer"]),
            reference_scale=gold[u]["scale"],
        )
        for v in totals:
            rec = records[v][u]
            data.update(
                {
                    v + "_answer": rec["prediction"][0],
                    v + "_scale": rec["prediction"][1],
                    v + "_em": scores[v][u],
                }
            )
            if v != "A":
                data[v + "_source"] = rec["answer_source"]
                data[v + "_stop"] = rec["stop_reason"]
        paired.append(data)
    csv_file(root / "paired.csv", paired)
    for v in totals:
        csv_file(root / v / "errors.csv", [x for x in paired if not x[v + "_em"]])
    pilot_ids = {
        json.loads(r)["question_id"] for r in MANIFEST.with_name("dev6.jsonl").read_bytes().splitlines()
    }
    sizes = {}
    if split == "dev30":
        sizes["frozen_dev6"] = {v: sum(scores[v][i] for i in pilot_ids) for v in totals}
    reread = [u for u in ids if any(s["kind"] == "crop_ocr" for s in records["C"][u]["steps"])]
    newly_supported = [
        u
        for u in reread
        if records["B"][u]["answer_source"] == "draft" and records["C"][u]["answer_source"] == "source_review"
    ]
    write_json(
        root / "comparison.json",
        {
            "split": split,
            "policy": cfg["policy_sha256"],
            "totals": totals,
            "paired": stats,
            "additional_sample_sizes": sizes,
            "rereads": {
                "questions_with_second_region": len(reread),
                "newly_source_supported": len(newly_supported),
                "newly_supported_ids": newly_supported,
                "newly_supported_correct": sum(scores["C"][u] for u in newly_supported),
                "answers_changed": sum(
                    records["B"][u]["prediction"] != records["C"][u]["prediction"] for u in reread
                ),
                "corrected": stats["C-B"]["gained"],
                "lost": stats["C-B"]["lost"],
            },
        },
    )
    print(
        split,
        {v: t["correct"] for v, t in totals.items()},
        {k: (s["gained"], s["lost"]) for k, s in stats.items()},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    score(parser.parse_args().run.resolve())
