"""Export paired predictions and summary tables from a completed development or test comparison."""
import argparse
import csv
import io
import json
from pathlib import Path

from fetch_assets import ROOT
from prepare_examples import atomic_write


def tool_counts(trace):
    counts = {"crop": 0, "ocr": 0, "calculate": 0}
    for step in trace:
        inspection = step.get("inspection")
        if inspection is not None:
            counts["crop"] += 1
            counts["ocr"] += int(inspection.get("ocr") is not None)
        decision = step["decision"].get("parsed") or {}
        result = step["feedback"]
        if decision.get("action") == "calculate" and step["context"]["tools_left"] > 0:
            if "answer" in result or isinstance(result.get("error"), dict):
                counts["calculate"] += 1
    return counts


def export(comparison):
    data = json.loads(comparison.read_bytes())
    rows = data["items"]
    summary = ["# Matched experimental results", "",
               "| System | Correct | EM | Unanswered | Model calls | Median seconds | Total minutes |",
               "|---|---:|---:|---:|---:|---:|---:|"]
    groups = ["| System | Group | Correct | Unanswered | Scale-only recoverable errors |",
              "|---|---|---:|---:|---:|"]
    actions = ["| System | Crop calls | OCR calls | Calculator requests executed | Charged tool attempts | Questions reread |",
               "|---|---:|---:|---:|---:|---:|"]
    csv_output = io.StringIO()
    writer = csv.writer(csv_output)
    writer.writerow(["question_id", "document_id", "group", "question", "reference", "reference_scale",
                     "A_answer", "A_scale", "A_em", "B_answer", "B_scale", "B_em", "C_answer", "C_scale", "C_em",
                     "C_minus_A", "C_minus_B", "C_reread", "C_stop"])
    for uid, item in rows.items():
        outputs = [value for v in "ABC" for value in (*item[v]["prediction"], item[v]["em"])]
        writer.writerow([uid, item["document_id"], item["group"], item["question"], json.dumps(item["reference"]),
                         item["reference_scale"], *outputs, item["C"]["em"] - item["A"]["em"],
                         item["C"]["em"] - item["B"]["em"], item["C"]["reread"], item["C"]["stop"]])
    for v in "ABC":
        run = ROOT / data["runs"][v]
        metrics = json.loads((run / "metrics.json").read_bytes())
        predictions = json.loads((run / "predictions.json").read_bytes())
        if set(metrics["items"]) != set(rows) or set(predictions) != set(rows):
            raise ValueError("The paired report requires all IDs in the split.")
        totals = data["totals"][v]
        n, correct = len(rows), totals["correct"]
        counts = {"crop": 0, "ocr": 0, "calculate": 0}
        for uid, row in rows.items():
            if predictions[uid] != row[v]["prediction"] or metrics["items"][uid]["exact_match"] != row[v]["em"]:
                raise ValueError(f"Exported score or prediction differs for {v} {uid}.")
            if v != "A":
                record = json.loads((run / "items" / f"{uid}.json").read_bytes())
                for tool, count in tool_counts(record["trace"]).items():
                    counts[tool] += count
        summary.append(f"| {v} | {correct}/{n} | {correct/n:.1%} | {totals['unanswered']} | "
                       f"{totals['model_calls']} | {totals['median_seconds']:.1f} | {totals['total_seconds']/60:.1f} |")
        actions.append(f"| {v} | {counts['crop']} | {counts['ocr']} | {counts['calculate']} | "
                       f"{totals['tool_calls']} | {totals['questions_reread']} |")
        for group, g in metrics["by_group"].items():
            groups.append(f"| {v} | {group} | {g['correct']}/{g['questions']} | {g['unanswered']} | "
                          f"{g['scale_only_recoverable']} |")
    pairs = ["| Comparison | Corrected | Lost | Net correct |", "|---|---:|---:|---:|"]
    for key, result in data["paired"].items():
        fixed, lost = len(result["fixed"]), len(result["lost"])
        pairs.append(f"| {key} | {fixed} | {lost} | {fixed-lost:+d} |")
    notes = ["Unanswered items score zero. The scale diagnostic changes only the submitted scale on an incorrect answer.",
             "Tool attempts include rejected actions. Executed requests count calls at the agent interface. "
             "The calculator also checks feasibility internally during validation.",
             "[All paired predictions](paired.csv) · [Scores, recorded actions and crop paths](comparison.json)"]
    text = "\n\n".join("\n".join(section) for section in (summary, groups, actions, pairs)) + "\n\n" + "\n\n".join(notes)
    atomic_write(comparison.with_name("paired.csv"), csv_output.getvalue().encode())
    atomic_write(comparison.with_name("results.md"), (text + "\n").encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path)
    export(parser.parse_args().comparison)
