from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pdf_source_check import check, pdf_box


def write_table(path):
    cells = [
        (20, 175, "in thousands"),
        (115, 145, "2018"),
        (175, 145, "2019"),
        (20, 110, "Loans"),
        (115, 110, "120"),
        (175, 110, "135"),
    ]
    stream = "\n".join(f"BT /F1 12 Tf {x} {y} Td ({s}) Tj ET" for x, y, s in cells).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(b"xref\n0 6\n0000000000 65535 f \n")
    data.extend("".join(f"{n:010} 00000 n \n" for n in offsets[1:]).encode())
    data.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)
    # Coordinate origin for the region image is at the top left.
    return [
        {"text": s, "box": [(x - 1) / 240, (200 - y - 12) / 200, (x + 6.5 * len(s) + 3) / 240, (202 - y) / 200]}
        for x, y, s in cells
    ]


class EmbeddedCellTests(unittest.TestCase):
    def test_check_reads_only_indicated_cells_and_rejects_a_different_number(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "table.pdf"
            layout = write_table(file)
            view = {"layout": layout, "crop": {"box": [0, 0, 1, 1]}}
            entry = {
                "row_id": 3,
                "value_id": 5,
                "period_id": 2,
                "scale_id": 0,
                "period": "2019",
                "printed": "135",
                "scale": "thousand",
            }
            proof = check(file, 1, view, {"operands": [entry]})
            self.assertTrue(proof["ok"], proof)
            self.assertEqual(proof["witnesses"][0]["value"]["text"], "135")
            self.assertFalse(check(file, 1, view, {"operands": [dict(entry, printed="120")]})["ok"])

    def test_context_padding_is_clipped_to_the_selected_region(self):
        self.assertEqual(pdf_box([0, 0, 1, 1], [0.25, 0.25, 0.75, 0.75], [10, 20, 210, 120]), [60, 45, 160, 95])
