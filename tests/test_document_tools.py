from contextlib import closing
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw
import pypdfium2 as pdfium

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from document_tools import crop_region


class DocumentCropTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.pdf = self.folder / "four-corners.pdf"
        self.crop = self.folder / "crop.png"
        page = Image.new("RGB", (193, 121), "red")
        draw = ImageDraw.Draw(page)
        draw.rectangle((96, 0, 192, 60), fill="lime")
        draw.rectangle((0, 60, 95, 120), fill="blue")
        draw.rectangle((96, 60, 192, 120), fill="yellow")
        page.save(self.pdf, "PDF", resolution=72, save_all=True, quality=100,
                  append_images=[Image.new("RGB", page.size, "magenta")])

    def assert_color(self, xy, expected):
        # Pillow's small PDF fixture embeds a JPEG.
        with Image.open(self.crop) as image:
            rgb = image.getpixel((int(xy[0] * image.width), int(xy[1] * image.height)))
        self.assertLessEqual(max(abs(x - y) for x, y in zip(rgb, expected)), 5)

    def test_selects_each_corner_in_display_order(self):
        regions = [([0, 0, .4, .4], (255, 0, 0)), ([.6, 0, 1, .4], (0, 255, 0)),
                   ([0, .6, .4, 1], (0, 0, 255)), ([.6, .6, 1, 1], (255, 255, 0))]
        for box, expected in regions:
            with self.subTest(box=box):
                result = crop_region(self.pdf, 1, box, self.crop)
                self.assertTrue(result["ok"], result)
                self.assertEqual((result["document_id"], result["page"], result["box"]),
                                 (self.pdf.stem, 1, box))
                self.assert_color((.5, .5), expected)

    def test_interior_box_matches_full_render_at_same_density(self):
        with closing(pdfium.PdfDocument(self.pdf)) as document, closing(document[0]) as page:
            with closing(page.render(scale=3200 / max(page.get_size()))) as bitmap:
                full = bitmap.to_pil().convert("RGB")
        box = [.23, .32, .82, .78]
        result = crop_region(self.pdf, 1, box, self.crop)
        self.assertTrue(result["ok"], result)
        # 3200 x 2007 px canvas, independently rounded outwards.
        self.assertEqual(full.size, (3200, 2007))
        expected = full.crop((736, 642, 2624, 1566))
        self.assertEqual(result["size_px"], list(expected.size))
        with Image.open(self.crop) as image:
            for xy in [(0, 0), (850, 234), (863, 356), (1200, 640), (1887, 923)]:
                self.assertEqual(image.getpixel(xy), expected.getpixel(xy))

    def test_rotated_page_respects_visible_top_left(self):
        rotated = self.folder / "rotated.pdf"
        with closing(pdfium.PdfDocument(self.pdf)) as document:
            with closing(document[0]) as page:
                page.set_rotation(90)
            document.save(rotated)
        result = crop_region(rotated, 1, [0, 0, .4, .4], self.crop)
        self.assertTrue(result["ok"], result)
        self.assert_color((.5, .5), (0, 0, 255))

    def test_page_number_full_box_and_one_pixel_corner(self):
        preview = self.folder / "preview.png"
        result = crop_region(self.pdf, 2, [0, 0, 1, 1], self.crop, preview_path=preview)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["page"], result["size_px"]), (2, [3200, 2007]))
        self.assert_color((.5, .5), (255, 0, 255))
        with Image.open(preview) as image:
            self.assertEqual(image.format, "PNG")
        result = crop_region(self.pdf, 1, [.99999, .99999, 1, 1], self.crop)
        self.assertEqual(result["size_px"], [1, 1])
        self.assert_color((0, 0), (255, 255, 0))

    def test_invalid_boxes_return_feedback_and_create_no_image(self):
        for box in ([], None, [0, .1, 0, .2], [0, .4, 1, .2], [.7, 0, .2, 1],
                    [-.1, 0, .5, 1], [0, 0, 1.1, 1], [0, 0, True, 1], [0, 0, 1, float("nan")]):
            with self.subTest(box=box):
                result = crop_region(self.pdf, 1, box, self.crop)
                self.assertEqual(result["error"]["code"], "invalid_box")
        self.assertFalse(self.crop.exists())

    def test_invalid_page_source_and_destination(self):
        box = [0, 0, 1, 1]
        for number in (0, 3):
            self.assertEqual(crop_region(self.pdf, number, box, self.crop)["error"]["code"], "invalid_page")
        missing = self.folder / "missing.pdf"
        self.assertEqual(crop_region(missing, 1, box, self.crop)["error"]["code"], "pdf_error")
        result = crop_region(self.pdf, 1, box, self.crop, preview_path=self.crop)
        self.assertEqual(result["error"]["code"], "invalid_output")
        self.assertFalse(self.crop.exists())
