"""Measure the annual-table tool alone on a fixed sample of previously unused training pages."""

from collections import Counter
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

from annual_table import locate
from document_tools import crop_region
from fetch_assets import ROOT, TRAIN_DIR, DATA_REV
from prepare_examples import atomic_write, write_json
from prepare_splits import MANIFESTS, check_frozen, load_docs, select
from review_evidence import execute
from run_examples import sha
from score_examples import evaluator


def excluded_reports():
    excluded = set()
    for split, names in (("train", ("train2",)), ("dev", ("dev30", "confirm30")), ("test", ("test100",))):
        ids = {
            json.loads(line)["document_id"]
            for name in names
            for line in (MANIFESTS / (name + ".jsonl")).read_bytes().splitlines()
        }
        excluded.update(r["doc"]["source"] for r in load_docs(split) if r["doc"]["uid"] in ids)
    return excluded


def main(source_directory=None, policy=None, additional=False):
    root = ROOT / "runs/training-table-audit"
    if additional:
        root = root / "second-sample"
    scripts = source_directory or Path(__file__).resolve().parent
    files = (
        "annual_table.py",
        "review_quotes.py",
        "review_evidence.py",
        "document_tools.py",
        "ocr_crop.swift",
    )
    code = {name: sha((scripts / name).read_bytes()) for name in files}
    code["audit_training_tables.py"] = sha(Path(__file__).read_bytes())
    run = root / sha(json.dumps(code, sort_keys=True).encode())[:12]
    cache = root / "pages"
    manifest, gold = [], {}
    with ZipFile(TRAIN_DIR / "tatdqa_docs_train.zip") as archive:
        training = load_docs("train")
        excluded = excluded_reports()
        entries, _ = select(training, archive, "train", 20, excluded)
        if additional:
            excluded.update(d["source"] for _, d, _ in entries)
            entries, _ = select(training, archive, "train", 20, excluded)
        for group, doc, q in entries:
            uid, did = q["uid"], doc["uid"]
            source = archive.read(f"train/{did}.pdf")
            manifest.append(
                {"question_id": uid, "document_id": did, "question": q["question"], "pdf_sha256": sha(source)}
            )
            gold[uid] = {**q, "group": group}
            path = cache / (did + ".pdf")
            if not path.is_file():
                atomic_write(path, source)
            elif sha(path.read_bytes()) != sha(source):
                raise ValueError("Training source changed.")
    content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in manifest).encode()
    check_frozen(root / "manifest.jsonl", content)
    atomic_write(root / "manifest.jsonl", content)
    write_json(
        run / "config.json",
        {
            "dataset_revision": DATA_REV,
            "code": code,
            "manifest_sha256": sha(content),
            "input": "Fixed full-page crop; no VLM locator or answer model.",
        },
    )
    predictions = {}
    for row in manifest:
        did, uid = row["document_id"], row["question_id"]
        image = cache / (did + ".png")
        layout_path = cache / (did + "-" + code["ocr_crop.swift"][:12] + ".json")
        if not image.is_file():
            crop = crop_region(cache / (did + ".pdf"), 1, [0, 0, 1, 1], image)
            if not crop["ok"]:
                raise RuntimeError(crop["error"])
        if not layout_path.is_file():
            layout = json.loads(
                subprocess.check_output(["swift", scripts / "ocr_crop.swift", image, "--layout"], timeout=120)
            )
            write_json(layout_path, layout)
        action = locate(row["question"], json.loads(layout_path.read_bytes()), sha(image.read_bytes()))
        candidate, details = [None, ""], None
        if action:
            proposal, verification = action
            result = (
                verification
                if proposal["operation"] == "read"
                else execute(verification, proposal["output_scale"])
            )
            candidate = result.get("prediction", candidate)
            details = {"proposal": proposal, "verification": verification, "result": result}
        write_json(run / "items" / (uid + ".json"), {**row, "prediction": candidate, "actions": details})
        predictions[uid] = candidate
    write_json(run / "predictions.json", predictions)
    counts = {group: Counter(questions=0, answered=0, correct=0) for group in ("direct", "arithmetic")}
    for uid, prediction in predictions.items():
        group = counts[gold[uid]["group"]]
        group["questions"] += 1
        group["answered"] += int(prediction[0] is not None)
        metric = evaluator()()
        metric(gold[uid], *prediction)
        group["correct"] += int(metric.get_overall_metric()[0])
    write_json(run / "metrics.json", counts)
    if policy:
        write_json(
            root / "by-policy" / (policy + ".json"), {"run": str(run.relative_to(ROOT)), "groups": counts}
        )
    print(run.relative_to(ROOT), counts, flush=True)


if __name__ == "__main__":
    main()
