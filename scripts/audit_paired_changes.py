"""Separate answer-value and scale contributions to the gains observed over the baseline."""
import argparse
from collections import Counter
import json
from pathlib import Path

from fetch_assets import ROOT
from prepare_examples import GOLD, write_json
from score_arithmetic_replay import exact_match
from score_examples import evaluator


def audit(run, output):
    cfg = json.loads((run / "config.json").read_bytes())
    comparison = json.loads((run / "comparison.json").read_bytes())
    paired = comparison["paired"]["C-A"]
    labels = json.loads(GOLD.with_name(cfg["split"] + ".json").read_bytes())
    baseline = json.loads((ROOT / cfg["baseline"] / "predictions.json").read_bytes())
    full = json.loads((run / "C/predictions.json").read_bytes())
    metric = evaluator()
    cases = {}
    counts = Counter()
    for uid in paired["gained_ids"]:
        start_value, start_scale = baseline[uid]
        end_value, end_scale = full[uid]
        reference = labels[uid]
        if exact_match(metric, reference, start_value, start_scale) or not exact_match(metric, reference, end_value, end_scale):
            raise ValueError(f"Paired gain disagrees with the official evaluator for {uid}.")
        scale = exact_match(metric, reference, start_value, end_scale)
        value = exact_match(metric, reference, end_value, start_scale)
        if value and scale:
            contribution = "either_change_suffices"
        elif scale:
            contribution = "scale_change_suffices"
        elif value:
            contribution = "value_change_suffices"
        else:
            contribution = "both_changes_required"
        counts[contribution] += 1
        cases[uid] = dict(group=reference["group"], baseline=baseline[uid], agent=full[uid],
                          em_with_agent_scale_only=scale, em_with_agent_value_only=value,
                          contribution=contribution)
    if sum(counts.values()) != paired["gained"]:
        raise ValueError("Gain counts do not reconcile.")
    result = dict(split=cfg["split"], manifest_sha256=cfg["manifest_sha256"],
                  paired="C-A", gained=paired["gained"], lost=paired["lost"], net=paired["net"],
                  counts=dict(counts), items=cases)
    write_json(output, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(audit(args.run, args.output)["counts"])
