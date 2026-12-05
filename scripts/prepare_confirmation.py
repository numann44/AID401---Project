"""Freeze a second official-dev sample, disjoint from the selected reports, and cache baseline A."""

import argparse
import fcntl
import json
from pathlib import Path
import shutil
from collections import Counter
from zipfile import ZipFile

from fetch_assets import ROOT, TRAIN_DIR
from prepare_examples import GOLD, MANIFEST, atomic_write, render_single_page, write_json, write_png
from prepare_splits import check_frozen, load_docs, select
from run_agent import agent_server
from run_examples import predict, sha

SPLIT = "confirm30"
MAN = MANIFEST.with_name(SPLIT + ".jsonl")
META = MAN.with_suffix(".selection.json")
A_DEV = ROOT / "runs/dev30-A-500dd8f158ff"


def load(path):
    return json.loads(path.read_bytes())


def run_path(config):
    key = sha(json.dumps(config, sort_keys=True).encode())[:12]
    return ROOT / "runs" / f"{SPLIT}-A-{key}"


def prepare():
    dev, test = load_docs("dev"), load_docs("test")
    excluded = set()
    for split, docs in (("dev30", dev), ("test100", test), ("train2", load_docs("train"))):
        used = {json.loads(r)["document_id"] for r in MAN.with_name(split + ".jsonl").read_bytes().splitlines()}
        excluded.update(d["doc"]["source"] for d in docs if d["doc"]["uid"] in used)
    rows, labels = [], {}
    with ZipFile(TRAIN_DIR / "tatdqa_docs_dev.zip") as archive:
        entries, _ = select(dev, archive, "dev", 15, excluded)
        for group, doc, q in entries:
            uid, did = q["uid"], doc["uid"]
            page = ROOT / "data/pages" / SPLIT / (did + ".png")
            rows.append(
                dict(
                    question_id=uid,
                    document_id=did,
                    page=1,
                    image_path=str(page.relative_to(ROOT)),
                    question=q["question"],
                )
            )
            labels[uid] = {**q, "group": group, "source": doc["source"]}
        content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
        check_frozen(MAN, content)
        for row in rows:
            did = row["document_id"]
            page = ROOT / row["image_path"]
            data = archive.read(f"dev/{did}.pdf")
            atomic_write(page.with_suffix(".pdf"), data)
            write_png(page, render_single_page(data))
    atomic_write(MAN, content)
    write_json(GOLD.with_name(SPLIT + ".json"), labels)
    metadata = {
        "split": SPLIT,
        "source_split": "dev",
        "selection": "Same SHA-256 rank and eligibility as dev30; exclude reports in train2, dev30 and test100",
        "manifest_sha256": sha(content),
        "groups": dict(Counter(v["group"] for v in labels.values())),
        "distinct_documents": len(set(r["document_id"] for r in rows)),
        "distinct_reports": len(set(v["source"] for v in labels.values())),
    }
    if META.exists() and load(META) != metadata:
        raise ValueError("Confirmation selection changed.")
    write_json(META, metadata)
    print(metadata, flush=True)


def baseline():
    import run_examples

    contents = MAN.read_bytes()
    if sha(contents) != load(META)["manifest_sha256"]:
        raise ValueError("Confirmation manifest changed.")
    rows = list(map(json.loads, contents.splitlines()))
    config = load(A_DEV / "config.json")
    if sha(Path(run_examples.__file__).read_bytes()) != config["runner_sha256"]:
        raise ValueError("Baseline source changed.")
    config.update(
        split=SPLIT,
        manifest_sha256=sha(contents),
        images_sha256={r["document_id"]: sha((ROOT / r["image_path"]).read_bytes()) for r in rows},
    )
    run = run_path(config)
    run.mkdir(parents=True, exist_ok=True)
    with (run / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run / "config.json", config)
        paths = {r["question_id"]: run / "items" / (r["question_id"] + ".json") for r in rows}
        pending = [r for r in rows if not paths[r["question_id"]].exists()]
        if pending:
            with agent_server(shutil.which("llama-server"), run):
                for r in pending:
                    write_json(paths[r["question_id"]], predict(r))
                    print("Baseline completed", r["question_id"], flush=True)
        write_json(run / "predictions.json", {uid: load(p)["prediction"] for uid, p in paths.items()})
    print(run.relative_to(ROOT), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    prepare()
    if args.baseline:
        baseline()
