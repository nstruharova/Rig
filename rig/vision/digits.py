"""Recognize a clean, isolated digit by matching it against rendered type.

This exists because the general recognizer will not do it. Vision refuses a
large, perfectly crisp, vector-rendered "1" or "9" sitting on white -- it wants
lines of words. But a glyph that has already been isolated down to its own
connected component is not a recognition problem any more, it is a shape
comparison: rasterize the ten digits in a few weights, normalize both to the
same box, and take the best overlap.

Deterministic, offline, no model. It disagrees with the printed numeral
sometimes -- IKEA's face is not among the fonts here -- which is exactly why
callers must use it to *corroborate* numbering rather than to produce it.
"""
from __future__ import annotations

import functools
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BOX = 64          # both glyph and template are normalized into BOX x BOX
MIN_SCORE = 0.55  # intersection-over-union below this is not a digit
# No digit fills its own bounding box: the densest template measured here is
# "8" at 0.71. A solid blob scores well against "8" on overlap alone, so cap
# density too -- otherwise every filled arrow head in the artwork reads as an 8.
MAX_FILL = 0.78

FACES = [
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial Black.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial Narrow Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
]


def normalize(mask: np.ndarray) -> np.ndarray | None:
    """Trim a boolean ink mask to its glyph and scale it into a BOX square."""
    if mask is None or not mask.any():
        return None
    ys, xs = np.where(mask)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    return cv2.resize(crop, (BOX, BOX), interpolation=cv2.INTER_AREA) > 127


@functools.lru_cache(maxsize=1)
def _templates() -> dict[str, list[np.ndarray]]:
    out: dict[str, list[np.ndarray]] = {}
    for path, index in FACES:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, 110, index=index)
        except Exception:
            continue
        for d in "0123456789":
            img = Image.new("L", (220, 240), 255)
            ImageDraw.Draw(img).text((110, 120), d, font=font, fill=0, anchor="mm")
            norm = normalize(np.asarray(img) < 128)
            if norm is not None:
                out.setdefault(d, []).append(norm)
    return out


def classify(mask: np.ndarray) -> tuple[str | None, float]:
    """Best matching digit for one glyph mask, with its overlap score."""
    glyph = normalize(mask)
    if glyph is None:
        return None, 0.0
    if glyph.mean() > MAX_FILL:
        return None, 0.0
    best_d, best_s = None, 0.0
    for d, temps in _templates().items():
        for t in temps:
            score = float((glyph & t).sum()) / max(1.0, float((glyph | t).sum()))
            if score > best_s:
                best_d, best_s = d, score
    if best_s < MIN_SCORE:
        return None, best_s
    return best_d, best_s
