"""Evaluate feedback-driven rereads and an explicitly unverified full-page fallback on dev30."""
import argparse
import fcntl
import json
from contextlib import ExitStack
from pathlib import Path
import shutil
import subprocess
import time

from agent_loop import AgentLoop
from document_tools import crop_region
from evidence_tools import read_crop
from fetch_assets import ROOT
import feedback_policy
from financial_tools import OPERATIONS
from prepare_examples import write_json
from run_agent import agent_server, decide_on_page
from run_examples import sha
from score_examples import score


def read(path):
    return json.loads(path.read_bytes())


def heading_box(event):
    """Only intervene when an OCR year check failed on the first selected table region."""
    if event["decision"]["parsed"]["action"] != "inspect_table":
        return None
    validation = event["feedback"].get("validation", {})
    if not any(i["code"] == "unconfirmed_year" for i in validation.get("issues", [])):
        return None
    left, top, right, bottom = event["render_box"]
    if top == 0:
        return None
    # Include headers above the original view while retaining its row and columns.
    return [left, max(0, top - max(250, bottom - top)), right, bottom]


def select_answer(strict, baseline):
    if strict[0] is not None:
        return strict, "agent"
    if baseline[0] is not None:
        return baseline, "unverified_full_page"
    return [None, ""], "unanswered"


def dispatch_submission(reply, context):
    """Dispatch a supported submission to the tool matching the model's explicit operation."""
    action = reply.get("parsed")
    feedback = context["feedback"]
    if (not isinstance(action, dict) or len(context["previous_boxes"]) < 2
            or not feedback.get("validation", {}).get("ok") or not action.get("ids")
            or action.get("operation") != feedback.get("operation_read")):
        return reply
    operation = action["operation"]
    confirmed = feedback["source_ids_in_order"]
    ids = action["ids"]
    if (operation == "read" and action["action"] == "answer" and len(confirmed) == 1
            and len(set(ids)) == len(ids) > 1 and confirmed[0] in ids):
        # Two observations of one value are corroboration, not two operands.
        sources = context["sources"]
        if any(i not in sources for i in ids):
            return reply
        signatures = set()
        for i in ids:
            item = sources[i]
            signatures.add((item["label"].strip().casefold(), item["period"], item["unit"],
                            item["scale"], "".join(item["value"].split())))
        if len(signatures) == 1:
            return {**reply, "requested_action": action, "parsed": {**action, "ids": confirmed},
                    "dispatch_reason": "Use the corroborated reread of the same labelled value."}
    if ids != confirmed:
        return reply
    if action["action"] == "answer" and operation in OPERATIONS and context["tools_left"] > 0:
        target = "calculate"
    elif action["action"] == "calculate" and operation == "read" and len(action["ids"]) == 1:
        target = "answer"
    else:
        return reply
    return {**reply, "requested_action": action, "parsed": {**action, "action": target},
            "dispatch_reason": "Use the verified source IDs and the operation explicitly selected by the model."}


def recover(row, original, box, run, *, guided=False):
    first_event = original["trace"][0]
    page = ROOT / row["image_path"]

    def decide(question, context, first):
        if first:
            return first_event["decision"]
        if guided:
            return feedback_policy.decide(page, question, context)
        if len(context["previous_boxes"]) == 1 and context["tools_left"] == 3:
            advice = {"suggested_action": "inspect", "box": box,
                      "reason": "The OCR year check failed. Request this wider view to read the "
                                "year above the same cell. Check that the year heads the target "
                                "column. Use the new source IDs if supported. You may abstain."}
            context["feedback"] = {**context["feedback"], "header_search": advice}
        reply = decide_on_page(page, question, context, first)
        return dispatch_submission(reply, context)

    def inspect(coords, attempt, allow_ocr):
        if attempt == 1:
            cached = first_event["inspection"]
            if coords != cached["crop"]["box"] or not allow_ocr or cached["ocr"] is None:
                raise ValueError("First inspection differs from the recorded common input.")
            return cached
        output = run / "crops" / row["question_id"] / f"{attempt}.png"
        start = time.monotonic()
        crop = crop_region(page.with_suffix(".pdf"), row["page"], coords, output)
        if not crop["ok"]:
            raise RuntimeError(crop["error"])
        crop.update(seconds=round(time.monotonic() - start, 3), crop_path=str(output.relative_to(ROOT)),
                    sha256=sha(output.read_bytes()))
        region = f"{row['document_id']}:p{row['page']}:{crop['sha256'][:12]}"
        prompt = row["question"] + "\n" + feedback_policy.READER_HINT if guided else row["question"]
        observation = read_crop(prompt, output, region)
        ocr = None
        if allow_ocr:
            start = time.monotonic()
            layout = json.loads(subprocess.check_output(
                ["swift", Path(__file__).with_name("ocr_crop.swift"), output, "--layout"], timeout=120))
            ocr = {"region_id": region, "layout": layout, "lines": [line["text"] for line in layout],
                   "seconds": round(time.monotonic() - start, 3)}
        return {"crop": crop, "observation": observation, "ocr": ocr}

    item = AgentLoop(row["question"], "C", decide, inspect).run()
    if item["trace"][-1]["decision"].get("local_stop"):
        item["calls"] -= 1
        item["stop_reason"] = item["trace"][-1]["stop_reason"] = "insufficient_evidence"
    # The measured prefix ran in the original experiment; it still counts towards cost.
    item["seconds"] = round(item["seconds"] + first_event["elapsed_seconds"], 3)
    return {**row, **item, "cached_first_step": True, "suggested_header_box": box}


def main(*, guided=False):
    manifest = ROOT / "data/manifests/dev30.jsonl"
    rows = [json.loads(line) for line in manifest.read_bytes().splitlines()]
    freeze = read(ROOT / "experiments/final-freeze.json")
    a, c = (ROOT / freeze["dev_runs"][variant] for variant in ("A", "C"))
    tracked = [manifest, a / "config.json", c / "config.json", a / "predictions.json", c / "predictions.json"]
    for path in tracked:
        if sha(path.read_bytes()) != freeze["sha256"][str(path.relative_to(ROOT))]:
            raise ValueError(f"Frozen input differs: {path}")
    config_c = read(c / "config.json")
    for name, digest in config_c["code_sha256"].items():
        if sha(Path(__file__).with_name(name).read_bytes()) != digest:
            raise ValueError(f"Common inference code differs: {name}")
    config = {"split": "dev30", "source_runs": {v: freeze["dev_runs"][v] for v in ("A", "C")},
              "policy_sha256": sha(Path(__file__).read_bytes()),
              "manifest_sha256": sha(manifest.read_bytes()), "source_items_sha256": {}}
    if guided:
        config.update(planner="evidence-dependent actions",
                      planner_sha256=sha(Path(feedback_policy.__file__).read_bytes()))
    inputs = {}
    predictions_a, predictions_c = (read(p / "predictions.json") for p in (a, c))
    for row in rows:
        uid = row["question_id"]
        paths = [p / "items" / (uid + ".json") for p in (a, c)]
        baseline, original = map(read, paths)
        if any(item.get(k) != v for item in (baseline, original) for k, v in row.items()):
            raise ValueError(f"Question inputs differ: {uid}")
        if [baseline["prediction"], original["prediction"]] != [predictions_a[uid], predictions_c[uid]]:
            raise ValueError(f"Saved predictions differ: {uid}")
        config["source_items_sha256"][uid] = [sha(p.read_bytes()) for p in paths]
        inputs[uid] = baseline, original
    run = ROOT / "runs/dev-recovery" / sha(json.dumps(config, sort_keys=True).encode())[:12]
    run.mkdir(parents=True, exist_ok=True)
    with (run / "run.lock").open("a") as lock, ExitStack() as stack:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_json(run / "config.json", config)
        outputs = {"agent": {}, "with-fallback": {}}
        server_up = False
        print(run.relative_to(ROOT), flush=True)
        for row in rows:
            uid = row["question_id"]
            baseline, original = inputs[uid]
            first = original["trace"][0]
            box = heading_box(first)
            if guided:
                # The existing loop already accepts corrected operand order without a new view.
                issues = {i["code"] for i in first["feedback"]["validation"]["issues"]}
                changed = bool(issues - {"operand_order"})
            else:
                changed = box is not None
            strict = original
            trace_path = c / "items" / (uid + ".json")
            if changed:
                page = ROOT / row["image_path"]
                first_crop = original["trace"][0]["inspection"]["crop"]
                if (sha(page.read_bytes()) != config_c["sources"][row["document_id"]]["png"]
                        or sha(page.with_suffix(".pdf").read_bytes()) != config_c["sources"][row["document_id"]]["pdf"]
                        or sha((ROOT / first_crop["crop_path"]).read_bytes()) != first_crop["sha256"]):
                    raise ValueError(f"Source image differs: {uid}")
                saved = run / "rereads" / (uid + ".json")
                if not saved.exists():
                    if not server_up:
                        stack.enter_context(agent_server(shutil.which("llama-server"), run))
                        server_up = True
                    write_json(saved, recover(row, original, box, run, guided=guided))
                strict = read(saved)
                trace_path = saved
                print(uid, strict["stop_reason"], strict["prediction"], flush=True)
            pred, source = select_answer(strict["prediction"], baseline["prediction"])
            fallback_used = strict["prediction"][0] is None
            for policy, prediction in (("agent", strict["prediction"]), ("with-fallback", pred)):
                used = fallback_used and policy == "with-fallback"
                item = {**row, "prediction": prediction, "answer_source": source if used else
                        ("agent" if strict["prediction"][0] is not None else "unanswered"),
                        "fallback_attempted": used, "strict_stop": strict["stop_reason"],
                        "trace_path": str(trace_path.relative_to(ROOT)),
                        "baseline_item": str((a / "items" / (uid + ".json")).relative_to(ROOT)) if used else None,
                        "calls": strict["calls"] + (baseline["calls"] if used else 0),
                        "seconds": round(strict["seconds"] + (baseline["seconds"] if used else 0), 3)}
                write_json(run / policy / "items" / (uid + ".json"), item)
                outputs[policy][uid] = prediction
        for policy, predictions in outputs.items():
            write_json(run / policy / "config.json", {**config, "policy": policy})
            write_json(run / policy / "predictions.json", predictions)
            score(run / policy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guided", action="store_true",
                        help="Use evidence-dependent action choices after an invalid first inspection.")
    main(guided=parser.parse_args().guided)
