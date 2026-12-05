"""Render an agent-selected rectangle directly from a financial report PDF."""
import argparse
from contextlib import closing
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw
import pypdfium2 as pdfium

from prepare_examples import LONG_EDGE, write_png


CROP_LONG_EDGE = 2 * LONG_EDGE  # Resolution of the full page at the crop's pixel density.


def pixel_box(box, size):
    width, height = size
    left, top, right, bottom = box
    return (math.floor(left * width), math.floor(top * height),
            math.ceil(right * width), math.ceil(bottom * height))


def render_region(page, box):
    width, height = page.get_size()
    scale = CROP_LONG_EDGE / max(width, height)
    full_width, full_height = math.ceil(width * scale), math.ceil(height * scale)
    left, top, right, bottom = pixel_box(box, (full_width, full_height))
    margins = (left, full_height - bottom, full_width - right, top)
    # PDFium rounds margins up to whole pixels. A half-pixel offset selects
    # the intended integer margin even when its PDF-unit equivalent is inexact.
    pdf_margins = tuple(max(0, pixels - 0.5) / scale for pixels in margins)
    with closing(page.render(scale=scale, crop=pdf_margins)) as bitmap:
        return bitmap.to_pil().convert("RGB")


def make_preview(page, box, crop):
    with closing(page.render(scale=LONG_EDGE / max(page.get_size()))) as bitmap:
        overview = bitmap.to_pil().convert("RGB")
    overview.thumbnail((460, 610), Image.Resampling.LANCZOS)
    left, top, right, bottom = pixel_box(box, overview.size)
    ImageDraw.Draw(overview).rectangle((left, top, right - 1, bottom - 1),
                                       outline="#b81e28", width=2)
    detail = crop.copy()
    detail.thumbnail((1050, 610), Image.Resampling.LANCZOS)
    gap = 14
    height = max(overview.height, detail.height)
    preview = Image.new("RGB", (overview.width + detail.width + 3 * gap, height + 2 * gap), "#e5e7eb")
    preview.paste(overview, (gap, gap))
    # Place the zoom alongside its location on the overview.
    y = min(max(0, (top + bottom - detail.height) // 2), height - detail.height)
    preview.paste(detail, (overview.width + 2 * gap, gap + y))
    return preview


def crop_region(pdf_path, page_number, box, output_path, *, preview_path=None):
    """Take a 1-based page and normalized [left, top, right, bottom] in display order."""
    source = Path(pdf_path)
    output = Path(output_path)
    preview = Path(preview_path) if preview_path is not None else None
    if (not isinstance(box, (list, tuple)) or len(box) != 4
            or not all(type(x) in (float, int) and 0 <= x <= 1 for x in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        return error("invalid_box", "Use four coordinates in [0,1] with left < right and top < bottom.")
    if type(page_number) is not int or page_number < 1:
        return error("invalid_page", "Page numbers start at 1.")
    if (output.suffix.lower() != ".png" or
            (preview and (preview.suffix.lower() != ".png" or preview.resolve() == output.resolve()))):
        return error("invalid_output", "Use distinct PNG paths for the crop and optional preview.")

    try:
        with closing(pdfium.PdfDocument(source)) as document:
            if page_number > len(document):
                return error("invalid_page", f"Document has {len(document)} pages.")
            with closing(document[page_number - 1]) as page:
                crop = render_region(page, box)
                if preview:
                    comparison = make_preview(page, box, crop)
    except (OSError, pdfium.PdfiumError, ValueError) as exc:
        return error("pdf_error", str(exc))

    try:
        if preview:
            write_png(preview, comparison)
        write_png(output, crop)
    except OSError as exc:
        return error("write_error", str(exc))
    return {"ok": True, "document_id": source.stem, "page": page_number, "box": list(box),
            "crop_path": str(output), "size_px": list(crop.size)}


def error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument("--box", type=float, nargs=4, required=True, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preview", type=Path, help="Save an overview next to the detail for visual inspection.")
    args = parser.parse_args()
    result = crop_region(args.pdf, args.page, args.box, args.output, preview_path=args.preview)
    print(json.dumps(result))
    raise SystemExit(0 if result["ok"] else 1)
