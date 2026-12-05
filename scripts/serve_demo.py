"""Serve the local live financial document QA demo."""

import argparse
import csv
import errno
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from threading import Lock
import time
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import uuid4
import webbrowser

from document_tools import crop_region
from fetch_assets import ROOT
from prepare_examples import render_single_page, write_json, write_png

FINAL = ROOT / "runs/reviews/test100-eaf149287022"
CONFIG = json.loads((FINAL / "config.json").read_bytes())
BASELINE = ROOT / CONFIG["baseline"]
LIVE = ROOT / "runs/live-demo"
CASES = {
    "16dc9955cb35073dea8cd55be34d3991": "Nordic American Tankers",
    "61c8f7e1310ea7b6474d55ad96663426": "United Microelectronics Corporation",
    "77ccdc4a2f152ed1708466fec79576fb": "Cisco",
}
FILES = {"": ("index.html", "text/html"), "demo.css": ("demo.css", "text/css"),
         "demo.js": ("demo.js", "text/javascript")}
STEPS = ("first", "review1", "retry", "second", "review2")


def read(path):
    return json.loads(path.read_bytes())


def optional(path):
    return read(path) if path.is_file() else None


def inputs():
    manifest = ROOT / "data/manifests/test100.jsonl"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != CONFIG["manifest_sha256"]:
        raise ValueError("The test manifest differs from the final evaluation.")
    rows = {r["question_id"]: r for r in map(json.loads, manifest.read_bytes().splitlines())}
    return {uid: rows[uid] for uid in CASES}


ROWS = inputs()
lock = Lock()
render_lock = Lock()
active = None


def running():
    if active and active[2].poll() is None:
        return {"id": active[0], "uid": active[1]}
    return None


def launch(uid):
    global active
    with lock:
        current = running()
        if current:
            return 409, {**current, "error": "Another live run is already in progress."}
        key = uuid4().hex
        session = LIVE / key
        session.mkdir(parents=True)
        row = ROWS[uid]
        write_json(session / "request.json", {"input": row, "policy_sha256": CONFIG["policy_sha256"],
                   "page_sha256": CONFIG["page_sha256"][row["document_id"]]})
        with (session / "worker.log").open("w") as log:
            proc = subprocess.Popen([sys.executable, str(ROOT / "scripts/live_demo_worker.py"), str(session)],
                                    stdout=log, stderr=log, start_new_session=True)
        active = (key, uid, proc)
        return 202, {"id": key, "uid": uid}


def source(token, uid):
    if uid not in CASES:
        raise FileNotFoundError
    if token == "recorded":
        name = uid + ".json"
        return FINAL, BASELINE / "items" / name, FINAL / "C/items" / name
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise FileNotFoundError
    session = LIVE / token
    if read(session / "request.json")["input"]["question_id"] != uid:
        raise FileNotFoundError
    return session, session / "A.json", session / "C.json"


def dataset_reference(uid):
    with (FINAL / "paired.csv").open() as f:
        row = next(r for r in csv.DictReader(f) if r["question_id"] == uid)
    answer = json.loads(row["reference"])
    return [", ".join(map(str, answer)) if isinstance(answer, list) else str(answer), row["reference_scale"]]


def snapshot(token, uid):
    folder, draft, agent = source(token, uid)
    a, c = optional(draft), optional(agent)
    events = []
    for name in STEPS:
        record = optional(folder / "traces" / uid / (name + ".json"))
        if record is None:
            continue
        event = {"name": name}
        for field in ("validation", "calculator", "reason", "candidate", "accepted",
                      "pdf_source_check", "error", "corroborated_draft"):
            if field in record:
                event[field] = record[field]
        for field in ("plan", "decision", "judge"):
            if field in record:
                event[field] = record[field].get("parsed")
        if "crop" in record:
            event.update(box=record["crop"]["box"], size=record["crop"]["size_px"],
                         crop=f"/media/{token}/{uid}/{name}", ocr=[line["text"] for line in record["layout"]])
        events.append(event)
    phase = (optional(folder / "phase.json") or {}).get("phase", "Starting the local model")
    if events:
        phase = {"first": "Checking the first region", "review1": "Evaluating feedback",
                 "retry": "Applying the next decision", "second": "Checking the second region",
                 "review2": "Finishing the review"}[events[-1]["name"]]
    error = optional(folder / "error.json")
    state = "complete" if c else "running"
    if token != "recorded" and not c and not error:
        with lock:
            current = running()
        if not current or current["id"] != token:
            error = {"message": "The live run was interrupted. Start a new live run to retry."}
    if error:
        state, phase = "failed", error["message"]
    elif c:
        phase = "Review complete"
    elapsed = None
    if token != "recorded":
        finish = agent.stat().st_mtime if c else time.time()
        elapsed = max(0, round(finish - (folder / "request.json").stat().st_mtime))
    return {"state": state, "phase": phase, "mode": "recorded" if token == "recorded" else "live",
            "elapsed": elapsed,
            "baseline": a and a["prediction"], "reference": dataset_reference(uid) if c else None, "events": events, "result": c and {
                k: c[k] for k in ("prediction", "answer_source", "stop_reason", "tools_used", "calls", "seconds")}}


def region_image(token, uid, name):
    folder, _, _ = source(token, uid)
    if name not in ("first", "second"):
        raise FileNotFoundError
    record = read(folder / "traces" / uid / (name + ".json"))["crop"]
    target = folder / "crops" / uid / ("1.png" if name == "first" else "2.png")
    if target.is_file():
        return target
    if token != "recorded":
        raise FileNotFoundError
    # Recorded PNGs are local assets. A fresh checkout can recreate them from the PDF.
    target = LIVE / "recorded-crops" / uid / (name + ".png")
    with render_lock:
        if not target.exists():
            row = ROWS[uid]
            result = crop_region((ROOT / row["image_path"]).with_suffix(".pdf"), row["page"], record["box"], target)
            if not result["ok"] or hashlib.sha256(target.read_bytes()).hexdigest() != record["sha256"]:
                target.unlink(missing_ok=True)
                raise RuntimeError("The recorded crop could not be reproduced from the source PDF.")
    return target


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, payload, mime="application/json"):
        body = json.dumps(payload).encode() if mime == "application/json" else payload
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if mime != "image/png" else "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlsplit(self.path).path
        parts = path.strip("/").split("/")
        try:
            if path[1:] in FILES:
                name, mime = FILES[path[1:]]
                return self.send_data(200, (ROOT / "demo" / name).read_bytes(), mime)
            if path == "/api/catalog":
                with lock:
                    job = running()
                totals = read(FINAL / "comparison.json")["totals"]
                return self.send_data(200, {"examples": [
                    {"uid": uid, "company": company, "question": ROWS[uid]["question"],
                     "page": ROWS[uid]["page"]} for uid, company in CASES.items()
                ], "active": job, "scores": {v: [s["correct"], s["questions"]] for v, s in totals.items()}})
            if len(parts) == 4 and parts[:2] == ["api", "runs"]:
                return self.send_data(200, snapshot(parts[2], parts[3]))
            if len(parts) == 3 and parts[:2] == ["media", "page"] and parts[2] in CASES:
                page = ROOT / ROWS[parts[2]]["image_path"]
                return self.send_data(200, page.read_bytes(), "image/png")
            if len(parts) == 4 and parts[0] == "media":
                return self.send_data(200, region_image(*parts[1:]).read_bytes(), "image/png")
            raise FileNotFoundError
        except FileNotFoundError:
            self.send_data(404, {"error": "The requested demo resource is unavailable."})
        except (RuntimeError, ValueError, KeyError) as exc:
            self.send_data(500, {"error": str(exc)})

    def do_POST(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (origin and origin != "http://" + self.headers["Host"]):
            return self.send_data(403, {"error": "Use the local demo address."})
        if self.path != "/api/live":
            return self.send_data(404, {"error": "Unknown action."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < size <= 512:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict) or payload.get("uid") not in CASES:
                raise ValueError
        except (ValueError, TypeError):
            return self.send_data(400, {"error": "Choose a listed example."})
        self.send_data(*launch(payload["uid"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the demo in your default browser.")
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        url = f"http://127.0.0.1:{args.port}"
        try:
            with urlopen(url + "/api/catalog", timeout=2) as response:
                case_ids = [row["uid"] for row in json.load(response)["examples"]]
            if case_ids != list(CASES):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            parser.exit(1, f"Port {args.port} is busy. Choose another with --port.\n")
        print(f"Demo already running at {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        return
    with server:
        for row in ROWS.values():
            image = ROOT / row["image_path"]
            if not image.is_file():
                write_png(image, render_single_page(image.with_suffix(".pdf").read_bytes()))
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Demo available at {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if running():
                os.killpg(active[2].pid, signal.SIGTERM)
                active[2].wait()


if __name__ == "__main__":
    main()
