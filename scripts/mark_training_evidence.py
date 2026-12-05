"""Mark the row, year, unit and value on separate human-review copies of the training pages."""
from PIL import Image, ImageDraw

from prepare_examples import EXAMPLES, GOLD, ROOT, write_png


# Normalized boxes checked against the original report pages. Inference never imports these marks.
MARKS = {
    "5234f98bb83149f43344086a551cb9b2": {
        "row": [(0.081, 0.412, 0.188, 0.430)],
        "year": [(0.744, 0.377, 0.780, 0.391)],
        "unit": [(0.428, 0.329, 0.521, 0.346), (0.716, 0.394, 0.731, 0.409)],
        "value": [(0.774, 0.412, 0.810, 0.430)]},
    "1a6355211f4927c88d1a7c1325562cdc": {
        "row": [(0.077, 0.766, 0.156, 0.782)],
        "year": [(0.739, 0.711, 0.773, 0.725), (0.852, 0.711, 0.887, 0.725)],
        "unit": [(0.120, 0.665, 0.285, 0.684), (0.703, 0.727, 0.721, 0.745),
                 (0.818, 0.727, 0.836, 0.745)],
        "value": [(0.775, 0.766, 0.808, 0.783), (0.877, 0.765, 0.924, 0.784)]},
}
COLORS = {"row": "#207345", "year": "#1559b0", "unit": "#87328d", "value": "#bd321c"}


if __name__ == "__main__":
    for document, groups in MARKS.items():
        with Image.open(ROOT / "data/examples" / f"{document}.png") as original:
            marked = original.convert("RGB")
        draw = ImageDraw.Draw(marked)
        for role, boxes in groups.items():
            for left, top, right, bottom in boxes:
                draw.rectangle((left * marked.width, top * marked.height, right * marked.width, bottom * marked.height),
                               outline=COLORS[role], width=2)
        dest = GOLD.parent / f"{EXAMPLES[document]}-context.png"
        write_png(dest, marked)
        print(dest.relative_to(ROOT))
