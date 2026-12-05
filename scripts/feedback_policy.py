"""Limit the document agent's next action to what its current evidence supports."""
import base64
import json
import time
from urllib.request import Request, urlopen

from run_agent import BOX, schema
from run_examples import ALIAS, SETTINGS, URL


PROMPT = """You are examining the original financial report page. Choose one available action.
Inspect the requested row, period, column and unit. If the preliminary numbers, operation or years
do not answer the question, look for a better table or a sentence stating the answer.
inspect_headers keeps the row and includes more space above it for table captions and year headings.
inspect_excerpt opens an exact NEW region: include the relevant sentence or the row AND its headings.
For inspect_excerpt give page coordinates [left,top,right,bottom] in integers from 0 to 1000.
For all other actions return an empty box. Do not request an already inspected view.
use_reading submits the current direct evidence or sends its ordered arithmetic operands to Python.
reverse_operands sends the pair to Python in reverse order when the checker identifies a year-order error.
submit_result accepts the calculator output. If you cannot find useful evidence, choose abstain.
Use the printed document to choose; a total across two periods calls for addition, a change for subtraction.
A total already printed in one cell can be read directly."""

READER_HINT = """For this reread identify the exact row or sentence, column and printed unit. Separate
the numerical text from a magnitude word (e.g. '2.0' and 'billion'). When a caption gives the unit
without a multiplier, quote that caption. A percentage change uses the old then the new amount.
Choose the requested operation; quantities to be combined across years require their total."""


def available_actions(context):
    feedback = context["feedback"]
    ids = feedback.get("source_ids_in_order", [])
    operation = feedback.get("operation_read")
    validation = feedback.get("validation", {})
    tools = context["tools_left"]
    actions = {}
    if context["calculator_result"]:
        actions["submit_result"] = {"action": "answer", "ids": []}
    elif ids and validation.get("ok") and (operation == "read" or tools > 0):
        name = "answer" if operation == "read" else "calculate"
        actions["use_reading"] = {"action": name, "ids": ids, "operation": operation}
    elif (tools > 0 and len(ids) == 2 and
          {issue["code"] for issue in validation.get("issues", [])} == {"operand_order"}):
        actions["reverse_operands"] = {"action": "calculate", "ids": ids[::-1], "operation": operation}
    if tools >= 2 and context["crop_attempts_left"] > 0:
        boxes = [region["box"] for region in context["previous_boxes"]]
        left, top, right, bottom = boxes[-1]
        header_box = [max(0, left - 60), max(0, top - max(250, bottom - top)), min(1000, right + 60), bottom]
        if header_box not in boxes:
            actions["inspect_headers"] = {"action": "inspect", "box": header_box}
        actions["inspect_excerpt"] = {"action": "inspect"}
    actions["abstain"] = {"action": "abstain"}
    return actions


def decide(page, question, context):
    actions = available_actions(context)
    if list(actions) == ["abstain"]:
        return {"parsed": actions["abstain"], "local_stop": True, "available_actions": list(actions),
                "reason": "No supported submission or funded crop plus OCR remains."}
    fields = {"observation": {"type": "string"}, "action": {"enum": list(actions)}, "box": BOX}
    prompt = PROMPT + "\nQuestion: " + question + "\nCurrent evidence: " + json.dumps(context, separators=(",", ":"))
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," +
                base64.b64encode(page.read_bytes()).decode("ascii")}}, {"type": "text", "text": prompt}]
    payload = {"model": ALIAS, **SETTINGS, "messages": [{"role": "user", "content": content}],
               "response_format": {"type": "json_schema", "json_schema": {
                   "name": "document_action", "strict": True, "schema": schema(fields)}}}
    start = time.monotonic()
    request = Request(URL + "/v1/chat/completions", json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=300) as response:
        reply = json.load(response)
    choice = reply["choices"][0]
    raw = choice["message"]["content"]
    result = {"raw": raw, "parsed": None, "available_actions": list(actions), "usage": reply.get("usage"),
              "seconds": round(time.monotonic() - start, 3), "finish_reason": choice["finish_reason"]}
    if choice["finish_reason"] == "stop":
        try:
            decision = json.loads(raw)
        except (TypeError, ValueError):
            return result
        if isinstance(decision, dict) and decision.get("action") in actions:
            name = decision["action"]
            parsed = dict(actions[name], observation=decision.get("observation", ""))
            if name == "inspect_excerpt":
                parsed["box"] = decision.get("box")
            result.update(model_action=name, parsed=parsed)
    return result
