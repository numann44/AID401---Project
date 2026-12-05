"""Run a separate dev-only intervention that removes the header from C's first crop."""
import argparse
import fcntl
import json
from pathlib import Path
import shutil
from unittest.mock import patch

import run_agent
from document_tools import crop_region
from fetch_assets import ROOT
from prepare_examples import MANIFEST, write_json
from run_examples import sha


QUESTION = "62cc75239e8cda1ae5668c5d3a7adb27"
PAGE_TOP = 0.19


def main(base_run):
    settings = base_run / "config.json"
    base = json.loads(settings.read_bytes())
    if (base["split"], base["variant"]) != ("dev30", "C"):
        raise ValueError("Select the full agent's development run.")
    for name, digest in base["code_sha256"].items():
        if sha(Path(__file__).with_name(name).read_bytes()) != digest:
            raise ValueError(f"Control and development inference differ: {name}")
    manifest = MANIFEST.with_name("dev6.jsonl").read_bytes()
    row = next(r for r in map(json.loads, manifest.splitlines()) if r["question_id"] == QUESTION)
    config = {"base_config": str(settings.relative_to(ROOT)), "base_config_sha256": sha(settings.read_bytes()),
              "pilot_sha256": sha(manifest), "script_sha256": sha(Path(__file__).read_bytes()),
              "question_id": QUESTION, "first_crop_minimum_page_y": PAGE_TOP,
              "intervention": "Render only the portion below the cutoff on the first model-selected crop."}
    run = ROOT / "runs/heading-controls" / sha(json.dumps(config, sort_keys=True).encode())[:12]
    run.mkdir(parents=True, exist_ok=True)
    count = 0

    def control_crop(pdf, page, box, output):
        nonlocal count
        count += 1
        actual = list(box)
        if count == 1:
            if not actual[1] < PAGE_TOP < actual[3]:
                raise ValueError("The first crop does not straddle the registered cutoff.")
            actual[1] = PAGE_TOP
        result = crop_region(pdf, page, actual, output)
        result["requested_box"] = box
        return result

    with (run / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run / "config.json", config)
        path = run / "item.json"
        if not path.exists():
            with run_agent.agent_server(shutil.which("llama-server"), run):
                with patch.object(run_agent, "crop_region", control_crop):
                    item = run_agent.run_item(row, "C", run, shutil.which("swift"))
            write_json(path, item)
        item = json.loads(path.read_bytes())
        print(run.relative_to(ROOT), item["prediction"], item["stop_reason"], item["crop_attempts"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_run", type=Path)
    main(parser.parse_args().base_run.resolve())
