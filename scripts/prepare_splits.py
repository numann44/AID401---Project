"""Freeze the two balanced evaluation manifests, render original pages and audit scoring."""
from collections import Counter
import fcntl
import hashlib
import json
import re
from zipfile import ZipFile

from fetch_assets import DATA_REV, ROOT, TRAIN_DIR
from prepare_examples import EXAMPLES, GOLD, atomic_write, render_single_page, write_json, write_png
from score_examples import check_controls, evaluator

SEED = 401
MANIFESTS = ROOT / "data/manifests"
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
MONEY = rf"[$£€¥]?\s*(?:[+-]?{NUMBER}|\({NUMBER}\))"
SINGLE_VALUE = re.compile(rf"{MONEY}\s*(?:%|percent|thousand|million|billion)?", re.I)


def task_group(q):
    if q["answer_type"] == "arithmetic":
        return "arithmetic"
    if q["answer_type"] != "span" or q.get("req_comparison") or q.get("derivation"):
        return None
    values = q["answer"]
    if not isinstance(values, list) or len(values) != 1:
        return None
    value = str(values[0]).strip()
    if not SINGLE_VALUE.fullmatch(value):
        return None
    if not q["scale"] and re.fullmatch(r"(?:19|20)\d{2}", value):
        return None
    return "direct"


def rank(uid):
    return hashlib.sha256(f"TAT-DQA/{SEED}/{uid}".encode()).digest()


def load_docs(name):
    return json.loads((TRAIN_DIR / f"tatdqa_dataset_{name}.json").read_bytes())


def question_index(docs):
    index = {}
    for record in docs:
        for q in record["questions"]:
            uid = q["uid"]
            if uid in index:
                raise ValueError(f"Duplicate question: {uid}")
            index[uid] = (record["doc"]["uid"], q["question"])
    return index


def select(docs, archive, split, per_group, excluded_sources):
    page_counts = Counter()
    for name in archive.namelist():
        m = re.fullmatch(rf"{split}/([0-9a-f]{{32}})_\d+\.png", name)
        if m:
            page_counts[m[1]] += 1
    pools = {"direct": [], "arithmetic": []}
    for record in docs:
        doc = record["doc"]
        if doc["uid"] not in page_counts:
            raise ValueError(f"Missing source pages: {doc['uid']}")
        if page_counts[doc["uid"]] == 1:
            for q in record["questions"]:
                group = task_group(q)
                if group:
                    pools[group].append((doc, q))
    chosen, used_docs = [], set()
    for group, pool in pools.items():
        count = 0
        for doc, q in sorted(pool, key=lambda entry: rank(entry[1]["uid"])):
            if doc["uid"] in used_docs or doc["source"] in excluded_sources:
                continue
            chosen.append((group, doc, q))
            used_docs.add(doc["uid"])
            count += 1
            if count == per_group:
                break
        if count != per_group:
            raise ValueError(f"{split}/{group}: only {count} eligible distinct documents")
    chosen.sort(key=lambda entry: rank(entry[2]["uid"]))
    return chosen, {group: len(pool) for group, pool in pools.items()}


def check_frozen(path, content):
    if path.exists() and path.read_bytes() != content:
        raise ValueError(f"Selection differs from the frozen file: {path}")


def format_audit(labels):
    """Compare the published direct-span label with the equivalent number and scale output."""
    metric_type = evaluator()
    checked, mismatches = 0, []
    for uid, label in labels.items():
        if label["group"] != "direct":
            continue
        text = label["answer"][0].strip().lower()
        number = re.search(rf"[+-]?{NUMBER}", text).group().replace(",", "")
        if "(" in text:
            number = "-" + number
        suffix = re.search(r"(thousand|million|billion|percent|%)$", text)
        scale = suffix.group().replace("%", "percent") if suffix else label["scale"]
        metric = metric_type()
        metric(label, number, scale)
        checked += 1
        if metric.get_overall_metric()[0] != 1:
            mismatches.append(uid)
    return {"checked_direct_questions": checked, "mismatch_count": len(mismatches),
            "question_ids": mismatches}


def prepare(split, per_group, excluded_sources):
    name = f"{split}{2 * per_group}"
    docs = load_docs("test_gold" if split == "test" else split)
    raw_questions = question_index(docs)
    if split == "test":
        public = question_index(load_docs("test"))
        if public != raw_questions:
            raise ValueError("Public test questions differ from labelled questions")
        raw_questions = public
    rows, labels = [], {}
    with ZipFile(TRAIN_DIR / f"tatdqa_docs_{split}.zip") as archive:
        chosen, eligible = select(docs, archive, split, per_group, excluded_sources)
        folder = ROOT / "data/pages" / split
        for group, doc, q in chosen:
            uid = q["uid"]
            doc_id, question = raw_questions[uid]
            image_path = folder / f"{doc_id}.png"
            rows.append({"question_id": uid, "document_id": doc_id, "page": 1,
                         "image_path": str(image_path.relative_to(ROOT)), "question": question})
            labels[uid] = {**q, "group": group, "source": doc["source"]}
        content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
        manifest = MANIFESTS / f"{name}.jsonl"
        check_frozen(manifest, content)
        check_controls(labels)
        for row in rows:
            page = ROOT / row["image_path"]
            pdf_data = archive.read(f"{split}/{row['document_id']}.pdf")
            image = render_single_page(pdf_data)
            write_png(page, image)
            atomic_write(page.with_suffix(".pdf"), pdf_data)
    write_json(GOLD.parent / f"{name}.json", labels)
    atomic_write(manifest, content)
    summary = {"eligible_questions_on_single_pages": eligible,
               "selected": dict(Counter(label["group"] for label in labels.values())),
               "documents": len({r["document_id"] for r in rows}),
               "source_reports": len({label["source"] for label in labels.values()}),
               "manifest_sha256": hashlib.sha256(content).hexdigest()}
    return rows, labels, summary


def main():
    train = load_docs("train")
    smoke_sources = {d["doc"]["source"] for d in train if d["doc"]["uid"] in EXAMPLES}
    smoke_questions = set(EXAMPLES.values())
    dev_rows, dev_gold, dev_stats = prepare("dev", 15, smoke_sources)
    dev_sources = {v["source"] for v in dev_gold.values()}
    test_rows, test_gold, test_stats = prepare("test", 50, smoke_sources | dev_sources)
    if set(dev_gold) & set(test_gold) or (set(dev_gold) | set(test_gold)) & smoke_questions:
        raise ValueError("Overlapping question IDs")
    if {r["document_id"] for r in dev_rows} & {r["document_id"] for r in test_rows}:
        raise ValueError("Overlapping document IDs")
    summary = {"dataset_revision": DATA_REV, "seed": SEED,
               "selection": "SHA-256(TAT-DQA/401/question_id); direct first, one question per "
                            "document; exclude the two smoke-test reports and all dev reports from test",
               "dev30": dev_stats, "test100": test_stats}
    path = MANIFESTS / "selection.json"
    content = (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode()
    check_frozen(path, content)
    atomic_write(path, content)
    write_json(GOLD.parent / "format_audit.json",
               {"dev30": format_audit(dev_gold), "test100": format_audit(test_gold)})
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    MANIFESTS.mkdir(parents=True, exist_ok=True)
    with (MANIFESTS / "prepare.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        main()
