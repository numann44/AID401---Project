"""Bounded, feedback-driven decisions over source-linked financial evidence."""
import time

from evidence_tools import calculation_operands, validate_evidence
from financial_tools import AMOUNT_SCALES, RATE_SCALES, calculate, format_result, read_operand


TOOL_BUDGET = 5
CROP_LIMIT = {"B": 1, "C": 3}


def expanded_box(previous):
    """Zoom out around a found row; preceding captions need additional room above it."""
    left, top, right, bottom = previous
    dx = max(60, (right - left) // 4)
    dy = max(150, (bottom - top) // 2)
    return [max(0, left - dx), max(0, top - dy), min(1000, right + dx), min(1000, bottom + dy // 2)]


def direct_prediction(item):
    factors = RATE_SCALES if item["unit"] == "rate" else AMOUNT_SCALES
    value = read_operand(item) / factors[item["scale"]]
    fraction = item["value"].partition(".")[2]
    return [format_result(value, sum(ch.isdigit() for ch in fraction)), item["scale"]]


class AgentLoop:
    def __init__(self, question, variant, decide, inspect):
        self.question = question
        self.crop_limit = CROP_LIMIT[variant]
        self.decide = decide
        self.inspect = inspect
        self.trace = []
        self.regions = []
        self.sources = {}
        self.ocr = {}
        self.layout = {}
        self.calculation = None
        self.feedback = {}
        self.tools = 0
        self.crops = 0
        self.calls = 0
        self.seen_boxes = set()
        self.prediction = [None, ""]

    def snapshot(self):
        return {"previous_boxes": list(self.regions), "sources": {
            key: {k: item.get(k) for k in ("label", "period", "value", "unit", "scale")}
            for key, (item, _) in self.sources.items()},
            "feedback": self.feedback, "calculator_result": self.calculation,
            "tools_left": TOOL_BUDGET - self.tools, "crop_attempts_left": self.crop_limit - self.crops}

    def inspect_box(self, action, event):
        self.tools += 1
        if self.crops >= self.crop_limit:
            return "crop_limit"
        self.crops += 1
        box = action.get("box")
        if action["action"] == "expand":
            if not self.regions:
                self.feedback = {"error": "no_previous_crop"}
                return None
            box = expanded_box(self.regions[-1]["box"])
        if (not isinstance(box, list) or len(box) != 4 or not all(type(v) is int and 0 <= v <= 1000 for v in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            self.feedback = {"error": "invalid_box", "message": "Use left < right and top < bottom in 0..1000."}
            return None
        if action["action"] == "inspect_table":
            box = expanded_box(box)
        event["render_box"] = box
        coords = tuple(box)
        if coords in self.seen_boxes:
            self.feedback = {"error": "unchanged_region", "box": box}
            return "no_progress"
        self.seen_boxes.add(coords)
        result = self.inspect([v / 1000 for v in box], self.crops, self.tools < TOOL_BUDGET)
        event["inspection"] = result
        self.tools += int(result.get("ocr") is not None)
        if not result["crop"]["ok"]:
            self.feedback = result["crop"]["error"]
            return None
        self.calls += 1  # Crop reader has its own visual model request.
        region = result["observation"]["region_id"]
        reading = result["observation"]["reading"]
        self.ocr[region] = result["ocr"]["lines"] if result.get("ocr") is not None else None
        self.layout[region] = (result.get("ocr") or {}).get("layout")
        self.regions.append({"region": region, "box": list(box)})
        checked = validate_evidence(self.question, reading, self.ocr.keys(), ocr_by_region=self.ocr,
                                    layout_by_region=self.layout)
        ids = []
        if reading is not None:
            for index, item in enumerate(reading["evidence"], 1):
                key = f"r{self.crops}v{index}"
                self.sources[key] = (item, reading["operation"])
                ids.append(key)
        self.feedback = {"operation_read": reading["operation"] if reading else "unknown",
                         "source_ids_in_order": ids, "validation": checked}
        if result.get("ocr") is not None:
            self.feedback["visible_text_excerpt"] = " | ".join(result["ocr"]["lines"])[:480]
        return None

    def use_sources(self, action):
        name = action["action"]
        ids = action.get("ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in self.sources for i in ids):
            return {"error": "source_ids_required", "message": "Select existing IDs in operation order."}
        if len(set(ids)) != len(ids):
            return {"error": "duplicate_source"}
        op = action.get("operation") if name == "calculate" else "read"
        if name == "calculate" and op in (None, "read", ""):
            return {"error": "arithmetic_operation_required"}
        if name == "answer" and any(self.sources[i][1] != "read" for i in ids):
            return {"error": "calculation_required", "message": "Use calculate with IDs for arithmetic evidence."}
        operands = [self.sources[i][0] for i in ids]
        checked = validate_evidence(self.question, {"operation": op, "evidence": operands},
                                    self.ocr.keys(), ocr_by_region=self.ocr, layout_by_region=self.layout)
        if not checked["ok"]:
            return checked
        if name == "answer":
            self.prediction = direct_prediction(operands[0])
            return {"ok": True, "source_ids": ids, "prediction": self.prediction}
        scale = action.get("output_scale", "auto")
        result = calculate(op, calculation_operands(operands, checked), output_scale=None if scale == "auto" else scale)
        if result["ok"]:
            if "shared_scale" in checked:
                result["shared_scale"] = checked["shared_scale"]
            self.calculation = {"ids": list(ids), "operation": op, **result}
        return result

    def run(self):
        start = time.monotonic()
        previous_signature = None
        while True:
            before = self.tools
            context = self.snapshot()
            decision = self.decide(self.question, context, not self.trace)
            self.calls += 1
            action = decision.get("parsed")
            event = {"step": len(self.trace) + 1, "context": context, "decision": decision}
            self.trace.append(event)
            reason = None
            name = action.get("action") if isinstance(action, dict) else None
            if not name:
                reason = "invalid_model_output"
            elif len(self.trace) == 1 and name not in ("inspect", "inspect_table"):
                reason = "invalid_initial_action"
            elif name == "abstain":
                reason = "model_abstained"
            elif (name == "answer" and self.calculation
                  and (not action.get("ids") or action["ids"] == self.calculation["ids"])):
                self.prediction = [self.calculation["answer"], self.calculation["scale"]]
                self.feedback = {"ok": True, "calculator_result": self.calculation}
                reason = "verified_calculation"
            elif name in ("inspect", "inspect_table", "expand", "calculate") and before >= TOOL_BUDGET:
                reason = "tool_budget"
            elif name in ("inspect", "inspect_table", "expand"):
                self.calculation = None
                reason = self.inspect_box(action, event)
            elif name in ("answer", "calculate"):
                self.calculation = None
                self.feedback = self.use_sources(action)
                if name == "answer" and self.feedback.get("ok"):
                    reason = "verified_read"
                else:
                    self.tools += int(before < TOOL_BUDGET)
            else:
                reason = "invalid_model_output"

            if name == "calculate":
                signature = (name, action.get("operation"), action.get("ids"), action.get("output_scale", "auto"))
            elif name == "answer":
                signature = (name, action.get("ids"))
            else:
                signature = (name, action.get("box")) if name else None
            if not reason and signature == previous_signature and context["feedback"] == self.feedback:
                reason = "no_progress"
            # Permit a final submission after the last tool; a failed submission then stops.
            if not reason and before >= TOOL_BUDGET:
                reason = "tool_budget"
            previous_signature = signature
            event.update(feedback=self.feedback, tool_cost=self.tools - before, tools_used=self.tools,
                         elapsed_seconds=round(time.monotonic() - start, 3), stop_reason=reason)
            if reason:
                status = "answered" if self.prediction[0] is not None else "unanswered"
                if reason == "invalid_model_output":
                    status = "invalid_output"
                return {"prediction": self.prediction, "status": status,
                        "stop_reason": reason, "calls": self.calls, "tools_used": self.tools,
                        "crop_attempts": self.crops, "seconds": round(time.monotonic() - start, 3),
                        "trace": self.trace}
