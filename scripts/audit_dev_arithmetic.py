"""Replay the arithmetic written in the saved baseline workings, holding its scale fixed."""
import json

from fetch_assets import ROOT
from financial_tools import calculate
from prepare_examples import GOLD, write_json
from score_examples import evaluator


# Transcribed from the model's displayed arithmetic, including its choice of operation and signs.
EXPRESSIONS = {
    "b90cdd4cf5316c3d6fe8526bcc656332": ("percent_change", ["1164000", "1609000"]),
    "57a4cd6f338a31c541e3a8489caf7bea": ("sum", ["19,373", "22,626", "22,510"]),
    "bdfc0977405c56bdb17094d78bd52243": ("percent_change", ["758", "948"]),
    "ae0d4d4941416b140157a13d393cfe23": ("difference", ["140964", "111749"]),
    "0364f014a75c0374597390eeb92ab029": ("average", ["19", "41"]),
    "1eb127e42e0d7aa90d3aea0eb58fc69a": ("difference", ["83.2", "73.5"]),
    "574ef06eba1d1aadbcf91abebc29badd": None,  # Two quoted amounts, no operation stated.
    "4b5b7b3def65b832a683719f6cae1e21": ("average", ["74,132", "62,793"]),
    "32a3f7e8334a22c49ca63463f8c1b562": ("percent_change", ["1812", "1911"]),
    "0f1bd1c1c768f7a45639ec1ac8ef42ba": ("difference", ["4.00", "3.75"]),
    "29aa12b11b3ff8328db92dfd1d0751f3": ("percent_change", ["162", "134"]),
    "04a9008e7f01fe2c9ce7218c2f3657dd": ("difference", ["25600", "26700"]),
    "f3137e99edbb27d4cb15d9e6520c730e": ("average", ["433", "685"]),
    "a54fea68abb8811e205a225872303372": ("difference", ["592", "519"]),
    "4db1602aaf9f7887ddd4f1cfea6609c5": ("sum", ["143.4", "1,303.6"]),
}


def main():
    run = ROOT / "runs/dev30-A-500dd8f158ff"
    labels = json.loads(GOLD.with_name("dev30.json").read_bytes())
    if set(EXPRESSIONS) != {uid for uid, q in labels.items() if q["group"] == "arithmetic"}:
        raise ValueError("Include or explicitly exclude every arithmetic question.")
    items = {}
    metric = evaluator()
    for uid, expression in EXPRESSIONS.items():
        record = json.loads((run / "items" / f"{uid}.json").read_bytes())
        answer, scale = record["prediction"]
        row = {"model_working": json.loads(record["raw"])["working"], "model_answer": answer, "scale": scale}
        items[uid] = row
        if expression is None:
            row["exclusion"] = "No explicit operation in the saved model working."
            continue
        op, values = expression
        operands = [{"value": value, "unit": "amount", "scale": "", "period": "as written"} for value in values]
        result = calculate(op, operands)
        if not result["ok"]:
            raise ValueError(result)
        row.update(operation=op, ordered_operands=values, calculator_answer=result["answer"])
        for key, value in [("model_em", answer), ("calculator_em", result["answer"])]:
            scorer = metric()
            scorer(labels[uid], value, scale)
            row[key] = int(scorer.get_overall_metric()[0])
    eligible = [row for row in items.values() if "exclusion" not in row]
    counts = {key: sum(row[key] for row in eligible) for key in ("model_em", "calculator_em")}
    output = ROOT / "runs/calculator-checks/dev30-same-operands.json"
    write_json(output, {"run": str(run.relative_to(ROOT)), "eligible": len(eligible),
                        "arithmetic_questions": len(items), **counts, "items": items})
    print(output.relative_to(ROOT), len(eligible), counts)


if __name__ == "__main__":
    main()
