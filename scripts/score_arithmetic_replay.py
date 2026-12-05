"""Score transcribed baseline calculations with their original operands and submitted scale."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

from financial_tools import calculate
from prepare_examples import GOLD, write_json
from run_examples import sha
from score_examples import evaluator


def exact_match(metric, label, answer, scale):
    scorer = metric()
    scorer(label, answer, scale)
    return int(scorer.get_overall_metric()[0])


def calculate_expression(expression):
    values = expression["operands"]
    operation = expression["operation"]
    operands = [dict(value=value, period="as written", unit="amount", scale="") for value in values]
    if "numerator_operation" in expression:
        if operation != "ratio" or expression["numerator_operation"] not in ("sum", "difference"):
            raise ValueError("A compound ratio needs an explicit numerator sum or difference.")
        # Preserve each input decimal place when forming the subtotal. Only the quotient is rounded.
        places = max(0, *(-Decimal(v.replace(",", "")).as_tuple().exponent for v in values[:-1]))
        subtotal = calculate(expression["numerator_operation"], operands[:-1], places=places)
        if not subtotal["ok"]:
            raise ValueError(subtotal["error"])
        operands = [dict(operands[0], value=subtotal["answer"]), operands[-1]]
    kwargs = {"output_scale": "percent"} if expression.get("ratio_as_percent") else {}
    if kwargs and operation != "ratio":
        raise ValueError("Percentage conversion requires an explicit ratio.")
    return calculate(operation, operands, **kwargs)


def replay(baseline, transcription, output):
    config = json.loads((baseline / "config.json").read_bytes())
    if config["variant"] != "A":
        raise ValueError("Provide the single-pass baseline.")
    labels = json.loads(GOLD.with_name(config["split"] + ".json").read_bytes())
    expressions = json.loads(transcription.read_bytes())
    arithmetic = {uid for uid, label in labels.items() if label["group"] == "arithmetic"}
    if set(expressions) != arithmetic:
        raise ValueError("Each arithmetic item needs a transcription or an explicit exclusion.")
    metric = evaluator()
    rows = {}
    for uid, expression in expressions.items():
        record = json.loads((baseline / "items" / (uid + ".json")).read_bytes())
        raw = record["raw"]
        if sha(raw.encode()) != expression["raw_sha256"]:
            raise ValueError(f"Transcribed response differs from the original for {uid}.")
        model_answer, scale = record["prediction"]
        row = {"raw_response": raw, "model_answer": model_answer, "scale": scale}
        rows[uid] = row
        if "exclusion" in expression:
            row["exclusion"] = expression["exclusion"]
            continue
        result = calculate_expression(expression)
        if not result["ok"]:
            if result["error"]["code"] != "zero_denominator":
                raise ValueError(f"{uid}: {result['error']}")
            row["calculator_error"] = result["error"]["code"]
        answer = result.get("answer")
        row.update({k: v for k, v in expression.items() if k != "raw_sha256"})
        row.update(calculator_answer=answer,
                   model_em=exact_match(metric, labels[uid], model_answer, scale),
                   calculator_em=exact_match(metric, labels[uid], answer, scale))
    eligible = [row for row in rows.values() if "exclusion" not in row]
    counts = {name: sum(row[name] for row in eligible) for name in ("model_em", "calculator_em")}
    result = {"split": config["split"], "manifest_sha256": config["manifest_sha256"],
              "transcription_sha256": sha(transcription.read_bytes()), "arithmetic_questions": len(rows),
              "eligible": len(eligible), **counts,
              "gained": sum(row["calculator_em"] > row["model_em"] for row in eligible),
              "lost": sum(row["calculator_em"] < row["model_em"] for row in eligible), "items": rows}
    write_json(output, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("transcription", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = replay(args.baseline, args.transcription, args.output)
    print({k: v for k, v in result.items() if k != "items"})
