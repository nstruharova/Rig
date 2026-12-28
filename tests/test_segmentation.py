"""The risky part. If these go red, nothing downstream is worth looking at."""
import cv2
import fitz
import numpy as np
import pytest

from rig.model import Box
from rig.vision.deskew import deskew, estimate_angle
from rig.vision.panels import detect_panels, reading_order


def render(pdf, page, dpi=150):
    pix = fitz.open(str(pdf))[page].get_pixmap(dpi=dpi, alpha=False)
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
    return cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2GRAY)


@pytest.mark.parametrize("page", [1, 2, 3, 4])
def test_two_panels_per_step_page(samples, page):
    boxes, conf = detect_panels(render(samples / "flatpack.pdf", page))
    assert len(boxes) == 2, f"page {page} segmented into {len(boxes)}"
    assert conf >= 0.6


def test_panels_keep_their_step_badge(samples):
    """A badge torn off its panel is the failure mode that broke the first
    implementation; the crop has to start at the badge, not at the artwork."""
    gray = render(samples / "flatpack.pdf", 1)
    boxes, _ = detect_panels(gray)
    doc = fitz.open(str(samples / "flatpack.pdf"))
    k = 150 / 72
    badges = [s for b in doc[1].get_text("dict")["blocks"] for l in b.get("lines", [])
              for s in l["spans"] if s["text"].strip().isdigit() and s["size"] >= 14]
    assert len(badges) == 2
    for badge in badges:
        x0, y0, x1, y1 = (v * k for v in badge["bbox"])
        assert any(b.intersects(Box(x0, y0, x1 - x0, y1 - y0), 14) for b in boxes)


def test_panels_do_not_overlap(samples):
    boxes, _ = detect_panels(render(samples / "flatpack.pdf", 2))
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not a.intersects(b)


def test_reading_order_is_rows_then_columns():
    boxes = [Box(400, 12, 100, 100), Box(20, 0, 100, 100),
             Box(400, 300, 100, 100), Box(20, 305, 100, 100)]
    assert [b.x for b in reading_order(boxes)] == [20, 400, 20, 400]
    assert [b.y for b in reading_order(boxes)] == [0, 12, 305, 300]


def test_blank_page_yields_nothing():
    boxes, conf = detect_panels(np.full((800, 600), 255, np.uint8))
    assert boxes == [] and conf == 0.0


def test_deskew_recovers_a_known_rotation(samples):
    gray = render(samples / "flatpack.pdf", 1)
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 1.6, 1.0)
    tilted = cv2.warpAffine(gray, m, (w, h), borderValue=255)
    # estimate_angle returns the correction, so it is the opposite sign.
    assert estimate_angle(tilted) == pytest.approx(-1.6, abs=0.5)
    straightened, applied = deskew(tilted)
    assert abs(estimate_angle(straightened)) < 0.4
    assert applied == pytest.approx(-1.6, abs=0.5)


def test_deskew_leaves_a_straight_page_alone(samples):
    gray = render(samples / "flatpack.pdf", 1)
    out, angle = deskew(gray)
    assert angle == 0.0 and out is gray


def test_segmentation_survives_a_degraded_scan(samples):
    """Noise, JPEG artifacts, uneven light and a tilt, all at once."""
    import glob
    pages = sorted(glob.glob(str(samples / "scanned" / "*.jpg")))
    assert pages, "scan fixture missing"
    for p in pages:
        img, _ = deskew(cv2.imread(p))
        boxes, conf = detect_panels(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        assert len(boxes) == 2, f"{p} segmented into {len(boxes)}"


class TestDigitTemplates:
    """The template matcher has to read type it has never seen."""

    @staticmethod
    def _render(digit: str, font_path: str, size: int = 90):
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("L", (220, 240), 255)
        f = ImageFont.truetype(font_path, size)
        ImageDraw.Draw(img).text((110, 120), digit, font=f, fill=0, anchor="mm")
        return np.asarray(img) < 128

    def test_reads_digits_in_a_font_that_is_not_a_template(self):
        from pathlib import Path
        from rig.vision.digits import classify
        # Georgia is a serif face and is not in FACES.
        font = "/System/Library/Fonts/Supplemental/Georgia Bold.ttf"
        if not Path(font).exists():
            pytest.skip("Georgia not installed")
        got = {d: classify(self._render(d, font))[0] for d in "0123456789"}
        correct = sum(1 for d, v in got.items() if v == d)
        assert correct >= 7, got

    def test_rejects_something_that_is_not_a_digit(self):
        from rig.vision.digits import classify
        blob = np.zeros((80, 80), bool)
        blob[10:70, 10:70] = True          # a solid square
        assert classify(blob)[0] is None

    def test_empty_mask_is_not_a_digit(self):
        from rig.vision.digits import classify
        assert classify(np.zeros((10, 10), bool)) == (None, 0.0)
