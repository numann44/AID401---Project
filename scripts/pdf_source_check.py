"""Independently reread only OCR-selected cells in the embedded text of the same PDF region."""

from contextlib import closing

import pypdfium2 as pdfium

from review_evidence import TOKEN, YEAR, contains_scale, number
from review_quotes import normalized, row_name


def eligible(question, proposal, checked):
    operands = checked.get("operands", [])
    if proposal.get("operation") not in ("sum", "difference", "average", "percent_change") or len(operands) < 2:
        return False
    label = row_name(operands[0]["label"])
    periods = {o["period"] for o in operands}
    return (
        bool(label)
        and (" " + label + " ") in (" " + normalized(question) + " ")
        and all(
            o["label"] == operands[0]["label"] and o["scale"] != "unknown" and o["scale_quote"]
            for o in operands
        )
        and periods == set(YEAR.findall(question))
        and len(periods) == len(operands)
    )


def pdf_box(line, region, bounds):
    """Map a crop-normalized OCR box to the PDF bounding box, keeping all padding inside the crop."""
    x0, y0, x1, y1 = line
    dx, dy = 0.008, (y1 - y0) * 0.14
    l, t, r, b = region
    x0, x1 = l + max(0, x0 - dx) * (r - l), l + min(1, x1 + dx) * (r - l)
    y0, y1 = t + max(0, y0 - dy) * (b - t), t + min(1, y1 + dy) * (b - t)
    left, bottom, right, top = bounds
    return [
        left + x0 * (right - left),
        top - y1 * (top - bottom),
        left + x1 * (right - left),
        top - y0 * (top - bottom),
    ]


def check(path, page_number, view, proposal):
    witnesses = []
    try:
        with closing(pdfium.PdfDocument(path)) as pdf, closing(pdf[page_number - 1]) as page:
            if page.get_rotation() != 0:
                return {"ok": False, "reason": "The PDF page is rotated.", "witnesses": []}
            with closing(page.get_textpage()) as text:
                for entry in proposal["operands"]:
                    checks = {}
                    for role in ("row", "value", "period", "scale"):
                        i = entry[role + "_id"]
                        if i < 0:
                            return {"ok": False, "reason": "Missing OCR source box.", "witnesses": witnesses}
                        line = view["layout"][i]
                        box = pdf_box(line["box"], view["crop"]["box"], page.get_bbox())
                        actual = text.get_text_bounded(*box).strip()
                        checks[role] = {"pdf_box": box, "text": actual, "ocr": line["text"]}
                    witnesses.append(checks)
                    values = [number(m.group()) for m in TOKEN.finditer(checks["value"]["text"])]
                    if (
                        row_name(checks["row"]["text"]) != row_name(checks["row"]["ocr"])
                        or values != [number(entry["printed"])]
                        or set(YEAR.findall(checks["period"]["text"])) != {entry["period"]}
                        or not contains_scale(checks["scale"]["text"], entry["scale"])
                    ):
                        return {
                            "ok": False,
                            "reason": "The embedded cells do not confirm every OCR field.",
                            "witnesses": witnesses,
                        }
    except (OSError, ValueError, IndexError, pdfium.PdfiumError) as error:
        return {"ok": False, "reason": str(error), "witnesses": witnesses}
    return {"ok": bool(witnesses), "witnesses": witnesses}
