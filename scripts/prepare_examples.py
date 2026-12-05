"""Render two fixed training documents; keep answer keys and evidence out of the inputs."""
import io
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

from PIL import Image, ImageDraw
import pypdfium2 as pdfium

from fetch_assets import ROOT, TRAIN_DIR

EXAMPLES = {
    "5234f98bb83149f43344086a551cb9b2": "6a975fc1177a270b3c97d52577eafef7",
    "1a6355211f4927c88d1a7c1325562cdc": "7928b32690d0fee58874309708bd6d09",
}
MANIFEST = ROOT / "data/manifests/train2.jsonl"
GOLD = ROOT / "data/reference/train2.json"
LONG_EDGE = 1600


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
    Path(temp.name).replace(path)


def write_json(path, obj):
    atomic_write(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode())


def write_png(path, image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    atomic_write(path, buf.getvalue())


def render_single_page(pdf_bytes):
    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        if len(pdf) != 1:
            raise ValueError("Expected a single-page PDF")
        page = pdf[0]
        image = page.render(scale=LONG_EDGE / max(page.get_size())).to_pil().convert("RGB")
    finally:
        pdf.close()
    image.thumbnail((LONG_EDGE, LONG_EDGE), Image.Resampling.LANCZOS)
    return image


def draw_reference(image, ocr_page, question):
    """Highlight the source cells on an evaluation-only copy of the rendered page."""
    marked = image.copy()
    draw = ImageDraw.Draw(marked)
    blocks = {b["uuid"]: b for b in ocr_page["blocks"]}
    x_scale = image.width / ocr_page["bbox"][2]
    y_scale = image.height / ocr_page["bbox"][3]
    count = 0
    for fact in question["block_mapping"]:
        for uid, (start, end) in fact.items():
            block = blocks[uid]
            offset = 0
            for word, box in zip(block["words"]["word_list"], block["words"]["bbox_list"], strict=True):
                pos = block["text"].find(word, offset)
                if pos < 0:
                    raise ValueError(f"OCR word mismatch in {uid}: {word}")
                offset = pos + len(word)
                if pos < end and offset > start:
                    x0, y0, x1, y1 = box
                    draw.rectangle((x0*x_scale-3, y0*y_scale-3, x1*x_scale+3, y1*y_scale+3),
                                   outline="red", width=3)
                    count += 1
    if count == 0:
        raise ValueError(f"No evidence marked for {question['uid']}")
    return marked


def main():
    documents = json.loads((TRAIN_DIR / "tatdqa_dataset_train.json").read_bytes())
    by_id = {record["doc"]["uid"]: record for record in documents}
    inputs, gold = [], {}
    with ZipFile(TRAIN_DIR / "tatdqa_docs_train.zip") as archive:
        for doc_id, qid in EXAMPLES.items():
            record = by_id[doc_id]
            question = next(q for q in record["questions"] if q["uid"] == qid)
            pdf_bytes = archive.read(f"train/{doc_id}.pdf")
            atomic_write(ROOT / f"data/examples/{doc_id}.pdf", pdf_bytes)
            image = render_single_page(pdf_bytes)
            image_path = ROOT / f"data/examples/{doc_id}.png"
            write_png(image_path, image)
            ocr_page = json.loads(archive.read(f"train/{doc_id}.json"))["pages"][0]
            write_png(GOLD.parent / f"{qid}.png", draw_reference(image, ocr_page, question))
            inputs.append({"question_id": qid, "document_id": doc_id, "page": 1,
                           "image_path": str(image_path.relative_to(ROOT)), "question": question["question"]})
            gold[qid] = {**question, "source": record["doc"]["source"]}
    write_json(GOLD, gold)
    atomic_write(MANIFEST, "".join(json.dumps(r) + "\n" for r in inputs).encode())
    print(f"{len(inputs)} train examples prepared: {MANIFEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
