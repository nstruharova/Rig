"""Read the characters a diagram manual prints on its own: step badges, part
letters.

**What to expect.** Measured against the scan fixture, Vision returns a correct
answer for roughly a third of isolated badge digits and refuses the rest -- it
is built for lines of words, and one character in a circle is not that. The
preparation below lifts it from nothing to a third; no amount of further
tuning got it to reliable. So callers must treat a badge as *corroboration*
for numbering derived from reading order, never as its source. `ImagesAdapter`
does exactly that, and says so when the two disagree.

General OCR will not do this. Vision reads a page of prose happily and refuses
a single "1" inside a circle -- it takes the ring for part of the glyph and
returns "o", or nothing at all. Tesseract is no better without a page
segmentation mode nobody would guess.

So the character is prepared before it is shown to the recognizer. Rig labels
every ink component on the page and rasterizes the candidate glyph *from its own
label only* -- the surrounding ring, the arrow, the artwork behind it are not
merely cropped away, they were never drawn. That image is then binarized, scaled
up and padded with white margin, and on it Vision is reliable. The preparation
is the whole trick; the recognizer is interchangeable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from ..model import Box
from .panels import ink_mask

GLYPH_MIN_H = 0.008      # of page height -- below this is body text
GLYPH_MAX_H = 0.090      # above this is artwork
RING_FILL_MAX = 0.34     # a ring encloses mostly nothing
TARGET_H = 130           # px the glyph is scaled to before recognition
MARGIN = 140             # px of white around it


@dataclass
class Glyph:
    text: str
    conf: float
    box: Box
    ringed: bool = False   # printed inside a circle, i.e. almost certainly a step number


@dataclass
class _Comp:
    label: int
    box: Box
    area: int

    @property
    def fill(self) -> float:
        return self.area / max(1.0, self.box.area)

    @property
    def squarish(self) -> bool:
        return 0.72 <= self.box.w / max(1.0, self.box.h) <= 1.38


def _components(mask: np.ndarray) -> tuple[np.ndarray, list[_Comp]]:
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    comps = [_Comp(i, Box(*stats[i][:4]), int(stats[i][4])) for i in range(1, n)]
    return labels, comps


def _contains(outer: Box, inner: Box, tol: float = 2.0) -> bool:
    return (outer.x - tol <= inner.x and outer.y - tol <= inner.y
            and outer.x1 + tol >= inner.x1 and outer.y1 + tol >= inner.y1
            and outer.area > inner.area * 1.4)


def _group(comps: list[_Comp]) -> list[list[_Comp]]:
    """Join characters that sit side by side on one baseline: '1' '0' -> '10'."""
    groups: list[list[_Comp]] = []
    for c in sorted(comps, key=lambda c: (c.box.y, c.box.x)):
        b = c.box
        for g in groups:
            last = g[-1].box
            same_line = abs((last.y + last.h / 2) - (b.y + b.h / 2)) < 0.45 * max(last.h, b.h)
            close = 0 <= b.x - last.x1 < 0.55 * max(last.h, b.h)
            similar = abs(last.h - b.h) < 0.4 * max(last.h, b.h)
            if same_line and close and similar:
                g.append(c)
                break
        else:
            groups.append([c])
    return groups


def _render(labels: np.ndarray, group: list[_Comp], out_path) -> Box | None:
    """Draw only this group's own pixels, black on white, scaled up and padded."""
    box = group[0].box
    for c in group[1:]:
        box = box.union(c.box)
    x, y, w, h = box.as_tuple()
    window = labels[y:y + h, x:x + w]
    keep = np.isin(window, [c.label for c in group])
    if not keep.any():
        return None
    img = np.where(keep, 0, 255).astype(np.uint8)
    k = max(1.0, TARGET_H / img.shape[0])
    big = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    # Leave the upscale's soft edges alone. Re-thresholding here gives the glyph
    # a staircase outline, and measurably fewer of them come back recognized.
    big = cv2.GaussianBlur(big, (5, 5), 0)
    big = cv2.copyMakeBorder(big, MARGIN, MARGIN, MARGIN, MARGIN,
                             cv2.BORDER_CONSTANT, value=255)
    return box if cv2.imwrite(str(out_path), big) else None


NUMERAL_MIN_H = 0.018    # of page height -- a step numeral is set large
NUMERAL_MAX_H = 0.075
NUMERAL_FILL = 0.30      # solid type, versus the hairline outlines of the art


def read_numerals(gray: np.ndarray, scratch, languages: list[str] | None = None,
                  limit: int = 40) -> list[Glyph]:
    """Find the big set-solid numerals a printed manual uses to number its steps.

    Different selection from `read`, for a different thing. `read` looks for a
    character standing alone -- right for a badge in the corner of a panel,
    wrong here, because a real manual sets its step numeral hard against the
    artwork and the isolation test throws it away. What separates a numeral
    from the drawing is not space around it but *weight*: assembly art is drawn
    in hairlines, so a component that is both glyph-sized and mostly filled is
    type, and almost nothing else on the page is.

    Everything that passes goes to the recognizer, which rejects the few blobs
    that are not digits. That is cheap and it is the right way round -- a false
    candidate costs one batched OCR call, a missed numeral costs a step.
    """
    from ..ocr import read_batch

    h, w = gray.shape[:2]
    labels, comps = _components(ink_mask(gray))
    cands = [c for c in comps
             if NUMERAL_MIN_H * h <= c.box.h <= NUMERAL_MAX_H * h
             and c.fill >= NUMERAL_FILL
             and 0.25 <= c.box.w / max(1.0, c.box.h) <= 1.30]
    if not cands:
        return []
    groups = sorted(_group(cands), key=lambda g: -sum(c.area for c in g))[:limit]

    scratch = scratch / "numerals"
    scratch.mkdir(parents=True, exist_ok=True)
    prepared = []
    for i, g in enumerate(groups):
        dest = scratch / f"n{i:03d}.png"
        box = _render(labels, g, dest)
        if box is not None:
            prepared.append((box, str(dest), g))
    if not prepared:
        return []

    # Two independent readers, because each fails on cases the other handles:
    # Vision refuses large isolated digits, template matching misreads faces it
    # has no template for. Either one is enough to keep the numeral.
    from .digits import classify

    out: list[Glyph] = []
    vision = read_batch([p for _, p, _ in prepared], "glyph", languages)
    for (box, _, group), rows in zip(prepared, vision):
        text, conf = None, 0.0
        for row in rows:
            t = row["text"].strip()
            if re.fullmatch(r"[0-9]{1,2}", t) and row["conf"] >= 0.5:
                text, conf = t, row["conf"]
                break
        if text is None:
            digits, worst = "", 1.0
            for c in sorted(group, key=lambda c: c.box.x):
                x, y, w_, h_ = c.box.as_tuple()
                d, sc = classify(np.isin(labels[y:y + h_, x:x + w_], [c.label]))
                if d is None:
                    digits, worst = "", 0.0
                    break
                digits += d
                worst = min(worst, sc)
            if digits:
                text, conf = digits, worst
        if text is not None:
            out.append(Glyph(text, conf, box))
    out.sort(key=lambda g: (g.box.y, g.box.x))
    return out


def read(gray: np.ndarray, scratch, languages: list[str] | None = None,
         limit: int = 32) -> list[Glyph]:
    """Every isolated character Rig can find on a page, with its page position."""
    from ..ocr import read_batch

    h, w = gray.shape[:2]
    mask = ink_mask(gray)
    labels, comps = _components(mask)
    if not comps:
        return []

    rings = [c for c in comps
             if c.squarish and c.fill <= RING_FILL_MAX
             and GLYPH_MIN_H * h <= c.box.h <= GLYPH_MAX_H * h * 2.2]

    def glyph_shaped(c: _Comp) -> bool:
        b = c.box
        return (GLYPH_MIN_H * h <= b.h <= GLYPH_MAX_H * h
                and b.w <= 2.2 * b.h and b.h <= 6 * b.w
                and c.fill >= 0.16)

    def enclosing_ring(c: _Comp) -> _Comp | None:
        return next((r for r in rings if r.label != c.label and _contains(r.box, c.box)), None)

    def isolated(c: _Comp, ring: _Comp | None) -> bool:
        """Nothing else inked within a glyph's height -- badges stand alone."""
        r = c.box.h * 0.7
        near = Box(c.box.x - r, c.box.y - r, c.box.w + 2 * r, c.box.h + 2 * r).clamp(w, h)
        x, y, bw, bh = near.as_tuple()
        window = labels[y:y + bh, x:x + bw]
        ignore = {0, c.label} | ({ring.label} if ring else set())
        return not np.isin(window, list(ignore), invert=True).any()

    candidates: list[tuple[_Comp, bool]] = []
    for c in comps:
        if not glyph_shaped(c):
            continue
        ring = enclosing_ring(c)
        if isolated(c, ring):
            candidates.append((c, ring is not None))
    if not candidates:
        return []

    ringed = {c.label for c, r in candidates if r}
    groups = _group([c for c, _ in candidates])
    groups = sorted(groups, key=lambda g: -sum(c.area for c in g))[:limit]

    scratch = scratch / "glyphs"
    scratch.mkdir(parents=True, exist_ok=True)
    prepared: list[tuple[Box, bool, str]] = []
    for i, g in enumerate(groups):
        dest = scratch / f"g{i:03d}.png"
        box = _render(labels, g, dest)
        if box is not None:
            prepared.append((box, any(c.label in ringed for c in g), str(dest)))
    if not prepared:
        return []

    results = read_batch([p for _, _, p in prepared], "glyph", languages)
    out: list[Glyph] = []
    for (box, is_ringed, _), rows in zip(prepared, results):
        for row in rows:
            text = row["text"].strip()
            # A prepared image holds one token; anything longer is a misread.
            if re.fullmatch(r"[0-9]{1,3}|[A-Za-z]", text) and row["conf"] >= 0.3:
                out.append(Glyph(text.upper(), row["conf"], box, is_ringed))
                break
    return out
