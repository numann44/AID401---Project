"""Run the exact archived review code. The six-question pilot uses the frozen development order."""

import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Policy config.json")
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    config = json.loads(args.snapshot.read_bytes())
    arguments = args.arguments
    pilot = args.pilot or "--pilot" in arguments
    if "--select" in arguments:
        register = PROJECT / "experiments/review-candidates.json"
        if register.exists():
            registry = json.loads(register.read_bytes())
            if registry.get("in_progress"):
                parser.error("Development is still in progress: " + registry["in_progress"])
            required = {p["id"] for p in registry["snapshots"]}
            finished = {
                Path(json.loads(p.read_bytes())["policy_path"]).parent.name
                for p in (PROJECT / "runs/reviews").glob("dev30-*/config.json")
                if (p.parent / "comparison.json").exists()
            }
            if args.snapshot.parent.name in required and required - finished:
                parser.error(
                    "Development comparison is still pending for: " + ", ".join(sorted(required - finished))
                )
    with TemporaryDirectory(prefix="aid401-policy-") as tmp:
        folder = Path(tmp) / "scripts"
        folder.mkdir()
        with ZipFile(args.snapshot.with_name("source.zip")) as z:
            for name, digest in config["code"].items():
                if Path(name).name != name:
                    raise ValueError("Invalid policy source name.")
                data = z.read("scripts/" + name)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("Archived policy source changed.")
                (folder / name).write_bytes(data)
        sys.path.insert(0, str(folder))
        if "--training-tool-check" in arguments:
            if "annual_table.py" not in config["code"]:
                parser.error("This snapshot does not use the annual-table tool.")
            from audit_training_tables import main as training_check

            training_check(folder, args.snapshot.parent.name, "--additional-training-pages" in arguments)
            return
        if "--demo" in arguments:
            from review_demo import main as demo

            demo(args.snapshot.resolve(), arguments[arguments.index("--demo") + 1 :])
            return
        if not pilot:
            sys.argv = [str(folder / "run_review.py"), *[a for a in arguments if a != "--"]]
            runpy.run_path(sys.argv[0], run_name="__main__")
            return
        from run_review import process, load, agent_server, write_json

        rows = list(map(json.loads, (PROJECT / "data/manifests/dev6.jsonl").read_bytes().splitlines()))
        root = PROJECT / "runs/review-pilots" / ("dev6-" + args.snapshot.parent.name)
        root.mkdir(parents=True, exist_ok=True)
        gold = load(PROJECT / "data/reference/dev30.json")
        from score_examples import evaluator

        counts = {v: 0 for v in ("A", "B", "C")}
        with (root / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with agent_server(shutil.which("llama-server"), root):
                for row in rows:
                    uid = row["question_id"]
                    draft = load(PROJECT / "runs/dev30-A-500dd8f158ff/items" / (uid + ".json"))
                    b, c = process(row, draft, root, PROJECT / "runs/dev30-C-985d1706171d")
                    for v, item in zip(counts, (draft, b, c)):
                        write_json(root / v / "items" / (uid + ".json"), item)
                        m = evaluator()()
                        m(gold[uid], *item["prediction"])
                        counts[v] += int(m.get_overall_metric()[0])
        write_json(
            root / "metrics.json",
            {"policy": args.snapshot.parent.name, "questions": len(rows), "correct": counts},
        )
        print(counts, flush=True)


if __name__ == "__main__":
    main()
