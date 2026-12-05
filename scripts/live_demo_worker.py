"""Run one fresh inference session using the verified final policy and a private cache."""

import hashlib
import json
from pathlib import Path
import shutil
import sys
import traceback
from zipfile import ZipFile

import fetch_assets

PROJECT = fetch_assets.ROOT


def read(path):
    return json.loads(path.read_bytes())


def run(session):
    request = read(session / "request.json")
    row = request["input"]
    selected = read(PROJECT / "experiments/review-policy.json")
    snapshot = PROJECT / selected["policy_path"]
    if hashlib.sha256(snapshot.read_bytes()).hexdigest() != request["policy_sha256"]:
        raise ValueError("The archived policy differs from the final evaluation.")
    policy = read(snapshot)
    folder = session / "scripts"
    folder.mkdir()
    with ZipFile(snapshot.with_name("source.zip")) as archive:
        for name, expected in policy["code"].items():
            if Path(name).name != name:
                raise ValueError("Invalid archived filename.")
            source = archive.read("scripts/" + name)
            if hashlib.sha256(source).hexdigest() != expected:
                raise ValueError(f"Archived source differs: {name}")
            (folder / name).write_bytes(source)

    # The archived modules take their run and response-cache roots from fetch_assets.
    # Keep the installed model paths. Expose only the selected page to this run.
    fetch_assets.ROOT = session
    sys.path.insert(0, str(folder))
    from prepare_examples import write_json
    from run_examples import predict
    from run_review import agent_server, process

    image = Path(row["image_path"])
    for rel, expected in zip((image, image.with_suffix(".pdf")), request["page_sha256"], strict=True):
        source = PROJECT / rel
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError("The selected report page differs from the frozen input.")
        target = session / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)
    binary = shutil.which("llama-server")
    if not binary or not shutil.which("swift"):
        raise RuntimeError("Install llama.cpp and the Swift command-line tools before running live.")
    for name in (fetch_assets.MODEL_NAME, fetch_assets.PROJECTOR):
        if not (fetch_assets.MODEL_DIR / name).is_file():
            raise FileNotFoundError("Missing model file. Run scripts/fetch_assets.py first.")
    with agent_server(binary, session):
        write_json(session / "phase.json", {"phase": "Reading the full page"})
        draft = predict(row)
        write_json(session / "A.json", draft)
        write_json(session / "phase.json", {"phase": "Locating evidence on the page"})
        first, full = process(row, draft, session, None)
        write_json(session / "B.json", first)
        write_json(session / "C.json", full)


if __name__ == "__main__":
    directory = Path(sys.argv[1]).resolve()
    try:
        run(directory)
    except Exception as exc:
        traceback.print_exc()
        message = str(exc)
        if isinstance(exc, OSError) and exc.errno == 48:
            message = "Model port 8140 is busy. Wait for the other local run to finish and try again."
        path = directory / "error.tmp"
        path.write_text(json.dumps({"message": message or type(exc).__name__}))
        path.replace(directory / "error.json")
        sys.exit(1)
