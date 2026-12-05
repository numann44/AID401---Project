"""Freeze the first three rows of each numeric task group in dev30's original order."""
from collections import Counter
import json

from prepare_examples import MANIFEST, GOLD, atomic_write
from run_examples import sha


PILOT = MANIFEST.with_name("dev6.jsonl")


def main():
    parent = MANIFEST.with_name("dev30.jsonl").read_bytes()
    expected = json.loads(MANIFEST.with_name("selection.json").read_bytes())["dev30"]["manifest_sha256"]
    if sha(parent) != expected:
        raise ValueError("dev30 differs from the frozen manifest")
    labels = json.loads(GOLD.with_name("dev30.json").read_bytes())
    counts = Counter()
    selected = []
    for line in parent.splitlines(keepends=True):
        row = json.loads(line)
        group = labels[row["question_id"]]["group"]
        if group in ("direct", "arithmetic") and counts[group] < 3:
            counts[group] += 1
            selected.append(line)
    if counts != {"direct": 3, "arithmetic": 3}:
        raise ValueError("Incomplete pilot selection")
    contents = b"".join(selected)
    if PILOT.exists() and PILOT.read_bytes() != contents:
        raise ValueError("Existing pilot manifest differs from selection")
    atomic_write(PILOT, contents)
    print(PILOT.name, sha(contents), dict(counts))


if __name__ == "__main__":
    main()
