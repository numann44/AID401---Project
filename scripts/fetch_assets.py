"""Fetch pinned assets for the local smoke test or the development/test manifests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DATA_REV = "bc46208b22f0bfe47152c98fd0938d238ce868c2"
MODEL_REV = "f982a07559d4a2f6c8744d840bf6fccab30eea96"
METRIC_REV = "870accc41953dcde885aabeb963d94aabdc0fbc3"
MODEL_NAME = "Qwen3VL-8B-Instruct-Q4_K_M.gguf"
PROJECTOR = "mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf"
MODEL_DIR = ROOT / "data/models" / MODEL_REV
TRAIN_DIR = ROOT / "data/raw" / DATA_REV
METRIC_DIR = ROOT / "data/evaluator" / METRIC_REV
HF = "https://huggingface.co"
MODEL_URL = f"{HF}/Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/{MODEL_REV}"
TRAIN_URL = f"{HF}/datasets/next-tat/TAT-DQA/resolve/{DATA_REV}"
METRIC_URL = f"https://raw.githubusercontent.com/NExTplusplus/TAT-QA/{METRIC_REV}"

ASSETS = [
    (MODEL_DIR, MODEL_URL, MODEL_NAME, "67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2"),
    (MODEL_DIR, MODEL_URL, PROJECTOR, "c6ba85508d82f42590e6eb77d5340369ab6fecf107a7561d809523d8aa5f3bfd"),
    (TRAIN_DIR, TRAIN_URL, "tatdqa_docs_train.zip", "412dde804ec9d5888b888a9d7179f2157bc2679b92379f9804e6f2062e7237d9"),
    (TRAIN_DIR, TRAIN_URL, "tatdqa_dataset_train.json", "2c32b712309be7d1b3a868945624f4c89c7f0fbf"),
    (METRIC_DIR, METRIC_URL, "tatqa_metric.py", "2aeeac479f89f8c76300af1cc0e8d098eb86af84bc386b38b6ab4af484a6dea8"),
    (METRIC_DIR, METRIC_URL, "tatqa_utils.py", "a84bb2f960737cf0a53733637a674cc4b20ef030a2be6a4b21dc2c4356f415ec"),
]

EVALUATION_ASSETS = [
    (TRAIN_DIR, TRAIN_URL, "tatdqa_dataset_dev.json", "80f5a5423da085888240a21695b16a6688cd4edc"),
    (TRAIN_DIR, TRAIN_URL, "tatdqa_dataset_test.json", "fc921068ef8c1f5707f277c4e40f969b4e337ec9"),
    (TRAIN_DIR, TRAIN_URL, "tatdqa_dataset_test_gold.json", "71b92ac28e47f484da10c8d44e3fddce7ecf3acd"),
    (TRAIN_DIR, TRAIN_URL, "tatdqa_docs_dev.zip", "0e463045f3f89dcfd0e7238480fc931bd5f301883d9a022d4bd54d3f9c3ee080"),
    (TRAIN_DIR, TRAIN_URL, "tatdqa_docs_test.zip", "83c3baf38102fe5b17041efe41ea770912e6afa32eb603fece5337318259ffc8"),
]


def checksum(path, expected):
    if len(expected) == 40:  # Git blob ID for the small, non-LFS annotation file.
        digest = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
    else:
        digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(4 * 1024**2), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(asset):
    folder, url, name, expected = asset
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    if target.exists() and checksum(target, expected) == expected:
        return
    partial = folder / (name + ".part")
    print(f"Downloading {name}", flush=True)
    subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "4",
                    "--connect-timeout", "20", "--continue-at", "-", "--output", str(partial),
                    f"{url}/{name}"], check=True)
    if checksum(partial, expected) != expected:
        partial.unlink()
        raise ValueError(f"Checksum mismatch for {name}. Run the download again.")
    partial.replace(target)
    print(f"Verified {name}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluation", action="store_true", help="fetch dev/test archives and metadata")
    assets = EVALUATION_ASSETS if parser.parse_args().evaluation else ASSETS
    (ROOT / "data").mkdir(exist_ok=True)
    with (ROOT / "data/download.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with ThreadPoolExecutor(max_workers=len(assets)) as pool:
            list(pool.map(fetch, assets))
