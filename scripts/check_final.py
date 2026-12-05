"""Verify the frozen development settings and final inputs without starting inference."""
import hashlib
import json
import platform
import subprocess
import sys

from fetch_assets import ROOT


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def config_id(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def test_sources():
    manifest_dir = ROOT / "data/manifests"
    rows = [json.loads(line) for line in (manifest_dir / "test100.jsonl").read_bytes().splitlines()]
    dev = [json.loads(line) for line in (manifest_dir / "dev30.jsonl").read_bytes().splitlines()]
    require(len(rows) == 100, "Expected 100 test questions.")
    for field in ("question_id", "document_id"):
        ids = {row[field] for row in rows}
        require(len(ids) == 100 and ids.isdisjoint(r[field] for r in dev), f"Duplicate or overlapping {field}.")
    sources = {}
    for row in rows:
        require(set(row) == {"question_id", "document_id", "question", "page", "image_path"},
                "Unexpected fields in a model input.")
        page = ROOT / row["image_path"]
        require(row["page"] == 1 and page == ROOT / "data/pages/test" / (row["document_id"] + ".png"),
                "Unexpected page or document path.")
        sources[row["document_id"]] = {"png": file_hash(page), "pdf": file_hash(page.with_suffix(".pdf"))}
    return sources


def verify():
    freeze = json.loads((ROOT / "experiments/final-freeze.json").read_bytes())
    for relative, expected in freeze["sha256"].items():
        require(file_hash(ROOT / relative) == expected, f"Frozen file differs: {relative}")
    sources = test_sources()
    source_digest = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
    require(source_digest == freeze["test_sources_sha256"], "Final page inputs changed.")
    version = subprocess.check_output(["llama-server", "--version"], stderr=subprocess.STDOUT, text=True).strip()
    swift = subprocess.check_output(["swift", "--version"], stderr=subprocess.STDOUT, text=True).strip()
    packages = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True).splitlines()
    require(swift == freeze["swift"], "Swift version differs from the frozen OCR environment.")
    configs = {v: json.loads((ROOT / p / "config.json").read_bytes()) for v, p in freeze["dev_runs"].items()}
    for v, config in configs.items():
        require(config["variant"] == v and config["split"] == "dev30", f"Wrong development run for {v}.")
        require(config["llama_cpp"] == version and config["packages"] == packages
                and config["python"] == platform.python_version(), f"Runtime differs for {v}.")
        if v == "A":
            require(config["machine"] == platform.machine(), "Machine architecture differs.")
            files = {"run_examples.py": config["runner_sha256"]}
        else:
            require(config["macos"] == platform.mac_ver()[0], "macOS OCR environment differs.")
            files = config["code_sha256"]
        for name, expected in files.items():
            require(file_hash(ROOT / "scripts" / name) == expected, f"Inference code differs: {name}")
        final = dict(config, split="test100", manifest_sha256=freeze["sha256"]["data/manifests/test100.jsonl"])
        if v == "A":
            final["images_sha256"] = {doc: hashes["png"] for doc, hashes in sources.items()}
        else:
            final["sources"] = sources
        run = f"runs/test100-{v}-{config_id(final)}"
        existing = ROOT / run / "config.json"
        if existing.exists():
            require(json.loads(existing.read_bytes()) == final, f"Existing test settings disagree: {v}")
        print(f"{v} settings verified. Expected final directory: {run}")
    print("Verified 100 unlabelled page inputs, source PDFs, model files, evaluator and runtime.")


if __name__ == "__main__":
    verify()
