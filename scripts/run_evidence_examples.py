"""Check visual evidence on two train questions and a controlled missing-header crop."""
import fcntl
import json
from pathlib import Path
import platform
import shutil
import subprocess

from document_tools import CROP_LONG_EDGE, crop_region
from evidence_tools import GENERATION, PROMPT, SCHEMA, read_crop, validate_evidence
from fetch_assets import DATA_REV, MODEL_NAME, MODEL_REV, PROJECTOR, ROOT
from prepare_examples import MANIFEST, write_json
from run_examples import SERVER_ARGS, local_server, sha


# Coordinates are manual training fixtures. They are never supplied to the model as text.
CASES = {
    "black-knight": ("6a975fc1177a270b3c97d52577eafef7", [.075, .303, .927, .429]),
    "kemet": ("7928b32690d0fee58874309708bd6d09", [.065, .623, .94, .786]),
    "black-knight-no-header": ("6a975fc1177a270b3c97d52577eafef7", [.075, .411, .927, .429]),
}


def main():
    executable = shutil.which("llama-server")
    if not executable:
        raise SystemExit("llama-server is required.")
    swift = shutil.which("swift")
    if not swift:
        raise SystemExit("Local crop OCR requires Swift and macOS Vision.")
    ocr_script = Path(__file__).with_name("ocr_crop.swift")
    rows = {r["question_id"]: r for r in map(json.loads, MANIFEST.read_text().splitlines())}
    config = {"split": "train2", "selection": "manual visual controls", "dataset_revision": DATA_REV,
              "model_revision": MODEL_REV, "weights": MODEL_NAME, "projector": PROJECTOR,
              "llama_cpp": subprocess.check_output([executable, "--version"], stderr=subprocess.STDOUT,
                                                    text=True).strip(), "server_args": SERVER_ARGS,
              "prompt": PROMPT, "schema": SCHEMA, "generation": GENERATION, "crop_long_edge": CROP_LONG_EDGE,
              "ocr": {"engine": "macOS Vision", "macos": platform.mac_ver()[0], "language": "en-US",
                      "script_sha256": sha(ocr_script.read_bytes())},
              "cases": {}, "reader_sha256": sha(Path(read_crop.__code__.co_filename).read_bytes()),
              "crop_tool_sha256": sha(Path(crop_region.__code__.co_filename).read_bytes())}
    for case, (uid, box) in CASES.items():
        row = rows[uid]
        pdf = Path(row["image_path"]).with_suffix(".pdf")
        config["cases"][case] = {**row, "pdf": str(pdf), "pdf_sha256": sha((ROOT / pdf).read_bytes()),
                                 "box": box}
    run = ROOT / "runs/evidence-checks" / sha(json.dumps(config, sort_keys=True).encode())[:12]
    run.mkdir(parents=True, exist_ok=True)
    with (run / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run / "config.json", config)
        pending = []
        for case, row in config["cases"].items():
            directory = run / case
            path = directory / "crop.png"
            crop = crop_region(ROOT / row["pdf"], row["page"], row["box"], path)
            if not crop["ok"]:
                raise RuntimeError(crop)
            crop["crop_path"] = str(path.relative_to(ROOT))
            crop["sha256"] = sha(path.read_bytes())
            region_id = row["document_id"] + ":p" + str(row["page"]) + ":" + crop["sha256"][:12]
            crop["region_id"] = region_id
            write_json(directory / "crop.json", crop)
            observation = directory / "observation.json"
            if not observation.exists():
                pending.append((row["question"], path, region_id, observation))
            elif json.loads(observation.read_bytes())["region_id"] != region_id:
                raise RuntimeError(f"Saved observation does not match the rendered crop: {case}")
        if pending:
            with local_server(executable, run):
                for question, path, region, observation in pending:
                    print("Reading", path.parent.name, flush=True)
                    result = read_crop(question, path, region)
                    write_json(observation, result)
        summary = {}
        for case, row in config["cases"].items():
            directory = run / case
            observation = json.loads((directory / "observation.json").read_bytes())
            region = observation["region_id"]
            ocr_path = directory / "ocr.json"
            if not ocr_path.exists():
                output = subprocess.check_output([swift, ocr_script, directory / "crop.png"], timeout=120)
                write_json(ocr_path, {"region_id": region, "lines": json.loads(output)})
            ocr = json.loads(ocr_path.read_bytes())
            summary[case] = validate_evidence(row["question"], observation["reading"], {region},
                                              ocr_by_region={ocr["region_id"]: ocr["lines"]})
        write_json(run / "validation.json", summary)
        print(run.relative_to(ROOT), json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
