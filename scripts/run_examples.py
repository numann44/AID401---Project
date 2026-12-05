"""Run or resume the single-pass image baseline on a fixed manifest."""
import argparse
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from fetch_assets import DATA_REV, MODEL_DIR, MODEL_NAME, MODEL_REV, PROJECTOR, ROOT
from prepare_examples import LONG_EDGE, MANIFEST, write_json
from score_examples import score

PORT = 8140
URL = f"http://127.0.0.1:{PORT}"
ALIAS = "aid401-qwen3vl8b-q4km"
PROMPT = ("Use the financial report page to answer the question. Read the relevant row, period "
          "and unit. Write a short calculation or the cell you read in working. Give the signed "
          "numeric result in answer and its scale in scale. For 12.5% use 12.5 and percent. "
          "For an unscaled value use an empty scale. If you cannot answer, use null. Question: ")
SCALES = ["", "thousand", "million", "billion", "percent"]
SCHEMA = {"type": "object", "properties": {"working": {"type": "string"},
          "answer": {"type": ["number", "null"]}, "scale": {"enum": SCALES}},
          "required": ["working", "answer", "scale"], "additionalProperties": False}
SETTINGS = {"temperature": 0, "seed": 401, "max_tokens": 320}
SERVER_ARGS = ["--ctx-size", "4096", "--image-max-tokens", "2048", "--parallel", "1"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def local_server(executable, run_dir):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", PORT))
    cmd = [executable, "-m", str(MODEL_DIR / MODEL_NAME), "--mmproj", str(MODEL_DIR / PROJECTOR),
           "--alias", ALIAS, "--host", "127.0.0.1", "--port", str(PORT), *SERVER_ARGS]
    with (run_dir / "server.log").open("a") as log:
        server = subprocess.Popen(cmd, stdout=log, stderr=log)
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError(f"Model server exited. Check {log.name}")
                try:
                    with urlopen(URL + "/v1/models", timeout=2) as response:
                        if any(row["id"] == ALIAS for row in json.load(response)["data"]):
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Local model did not start in time")
            yield
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def predict(row):
    image = base64.b64encode((ROOT / row["image_path"]).read_bytes()).decode("ascii")
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
               {"type": "text", "text": PROMPT + row["question"]}]
    payload = {"model": ALIAS, **SETTINGS, "messages": [{"role": "user", "content": content}],
               "response_format": {"type": "json_schema", "json_schema": {
                   "name": "financial_answer", "strict": True, "schema": SCHEMA}}}
    request = Request(URL + "/v1/chat/completions", json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    start = time.monotonic()
    with urlopen(request, timeout=300) as response:
        reply = json.load(response)
    raw = reply["choices"][0]["message"]["content"]
    prediction, status = [None, ""], "invalid_output"
    try:
        parsed = json.loads(raw)
        answer, scale = parsed["answer"], parsed["scale"]
        if type(answer) in (int, float) and scale in SCALES:
            prediction, status = [str(answer), scale], "answered"
        elif answer is None:
            status = "unanswered"
    except (KeyError, TypeError, ValueError):
        pass
    return {**row, "raw": raw, "prediction": prediction, "status": status, "calls": 1,
            "seconds": round(time.monotonic() - start, 3), "usage": reply.get("usage"),
            "finish_reason": reply["choices"][0].get("finish_reason")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["train2", "dev30", "test100"], default="train2")
    parser.add_argument("--max-new", type=int, help="pause cleanly after this many new answers")
    args = parser.parse_args()
    if args.max_new is not None and args.max_new < 1:
        parser.error("--max-new must be positive")
    executable = shutil.which("llama-server")
    if not executable:
        raise SystemExit("llama-server is required. Install llama.cpp first.")
    manifest = MANIFEST.with_name(f"{args.split}.jsonl")
    contents = manifest.read_bytes()
    rows = [json.loads(line) for line in contents.splitlines()]
    if args.split != "train2":
        frozen = json.loads(manifest.with_name("selection.json").read_bytes())[args.split]
        if sha(contents) != frozen["manifest_sha256"]:
            raise ValueError("Manifest differs from the frozen selection")
    version = subprocess.check_output([executable, "--version"], stderr=subprocess.STDOUT, text=True)
    config = {"variant": "A", "split": args.split, "dataset_revision": DATA_REV,
              "manifest_sha256": sha(contents), "model_revision": MODEL_REV,
              "weights": MODEL_NAME, "projector": PROJECTOR, "llama_cpp": version.strip(),
              "python": platform.python_version(), "machine": platform.machine(),
              "packages": subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True).splitlines(),
              "runner_sha256": sha(Path(__file__).read_bytes()), "long_edge": LONG_EDGE,
              "images_sha256": {r["document_id"]: sha((ROOT / r["image_path"]).read_bytes()) for r in rows},
              "prompt": PROMPT, "schema": SCHEMA, "generation": SETTINGS, "server_args": SERVER_ARGS}
    run_id = args.split + "-A-" + sha(json.dumps(config, sort_keys=True).encode())[:12]
    run_dir = ROOT / "runs" / run_id
    items = run_dir / "items"
    items.mkdir(parents=True, exist_ok=True)
    with (run_dir / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run_dir / "config.json", config)
        pending = [r for r in rows if not (items / (r["question_id"] + ".json")).exists()]
        print(f"{run_id}: {len(pending)} pending request(s)", flush=True)
        if pending:
            with local_server(executable, run_dir):
                for i, row in enumerate(pending[:args.max_new], 1):
                    try:
                        result = predict(row)
                    except (OSError, TimeoutError) as exc:
                        with (run_dir / "technical-errors.jsonl").open("a") as log:
                            log.write(json.dumps({"question_id": row["question_id"], "error": str(exc),
                                                  "time": time.time()}) + "\n")
                        raise
                    write_json(items / (row["question_id"] + ".json"), result)
                    print(f"{len(rows)-len(pending)+i}/{len(rows)}", row["question_id"],
                          result["prediction"], result["seconds"], flush=True)
            if args.max_new is not None and len(pending) > args.max_new:
                print("Paused at a question boundary. Run the same split to resume.", flush=True)
                return
        predictions = {}
        for row in rows:
            uid = row["question_id"]
            predictions[uid] = json.loads((items / (uid + ".json")).read_bytes())["prediction"]
        write_json(run_dir / "predictions.json", predictions)
        score(run_dir)


if __name__ == "__main__":
    main()
