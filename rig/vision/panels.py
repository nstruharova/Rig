"""Find the panels on a rendered page.

This is the risky part of Rig. Everything downstream is bookkeeping; if this
returns garbage, the video is garbage. `rig proof` exists to look at its output
on a real file, which is the only way to know it works.

The algorithm is a recursive XY-cut: a page is split at the widest band of
whitespace that runs clear across it, then each half is split the same way,
until no band is wide enough. This is the classic document-layout primitive and
it suits manuals well, because a manual's panels are separated by real gutters
while the parts *inside* a panel -- a step number badge, an exploded part, an
arrow -- are not separated by anything that crosses the panel. Blob-merging by
dilation was tried first and reliably tore step badges off their own panels.

The one free parameter, how wide a gutter has to be, is not a constant. It is
swept, and the partition scored on how *uniform* the resulting panels are:
manuals lay panels out on a grid, so a cut that yields six similar rectangles is
almost certainly right and one that yields a big rectangle plus a stray badge is
almost certainly wrong.
"""
from __future__ import annotations

import cv2
import numpy as np

from ..model import Box

MAX_DEPTH = 6


def to_gray(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


def ink_mask(gray: np.ndarray) -> np.ndarray:
    """Binary mask where 255 == ink. Handles clean vector renders and scans."""
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    _, otsu = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if otsu.mean() > 60:  # Otsu split a near-uniform page; trust local contrast
        otsu = cv2.adaptiveThreshold(
            g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12
        )
    return cv2.morphologyEx(otsu, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))


def _trim(mask: np.ndarray, box: Box) -> Box | None:
    """Shrink a box to the bounding box of the ink actually inside it."""
    x, y, w, h = box.as_tuple()
    sub = mask[y:y + h, x:x + w]
    if sub.size == 0 or not sub.any():
        return None
    rows = np.flatnonzero(sub.any(axis=1))
    cols = np.flatnonzero(sub.any(axis=0))
    return Box(x + cols[0], y + rows[0], cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1)


def _gaps(profile: np.ndarray, min_gap: int) -> list[tuple[int, int]]:
    """Maximal runs of empty lines at least `min_gap` long, excluding the margins."""
    empty = profile == 0
    out, start = [], None
    for i, e in enumerate(empty):
        if e and start is None:
            start = i
        elif not e and start is not None:
            if i - start >= min_gap and start > 0:
                out.append((start, i))
            start = None
    return out


def _xycut(mask: np.ndarray, box: Box, min_gap: int, depth: int = 0) -> list[Box]:
    b = _trim(mask, box)
    if b is None:
        return []
    if depth >= MAX_DEPTH:
        return [b]
    x, y, w, h = b.as_tuple()
    sub = mask[y:y + h, x:x + w]
    rows = sub.sum(axis=1)
    cols = sub.sum(axis=0)
    hgaps = _gaps(rows, min_gap)   # horizontal bands -> split top/bottom
    vgaps = _gaps(cols, min_gap)   # vertical bands   -> split left/right

    def widest(gs):
        return max(gs, key=lambda g: g[1] - g[0]) if gs else None

    hg, vg = widest(hgaps), widest(vgaps)
    if hg is None and vg is None:
        return [b]
    # Prefer the wider gutter; ties go to a horizontal cut (manuals read in rows).
    use_h = vg is None or (hg is not None and (hg[1] - hg[0]) >= (vg[1] - vg[0]))
    if use_h:
        cut = (hg[0] + hg[1]) // 2
        parts = [Box(x, y, w, cut), Box(x, y + cut, w, h - cut)]
    else:
        cut = (vg[0] + vg[1]) // 2
        parts = [Box(x, y, cut, h), Box(x + cut, y, w - cut, h)]
    return [r for p in parts for r in _xycut(mask, p, min_gap, depth + 1)]


def _reattach(keep: list[Box], orphans: list[Box], reach: float) -> list[Box]:
    """Fold under-size fragments back into the panel they belong to.

    XY-cut happily isolates a step-number badge, a loose dowel or a lone arrow
    as its own leaf. Dropping those as noise loses real content and, worse,
    loses the badge that numbers the step. Each orphan is folded into the
    nearest surviving panel, unless it is further away than `reach` -- that
    distance is what separates a stray part from page furniture like a folio.
    """
    keep = list(keep)
    for o in sorted(orphans, key=lambda b: -b.area):
        best, best_d = None, None
        for i, k in enumerate(keep):
            dx = max(0.0, max(k.x - o.x1, o.x - k.x1))
            dy = max(0.0, max(k.y - o.y1, o.y - k.y1))
            d = (dx * dx + dy * dy) ** 0.5
            if best_d is None or d < best_d:
                best, best_d = i, d
        if best is not None and best_d is not None and best_d <= reach:
            keep[best] = keep[best].union(o)
    return merge_overlapping(keep)


def _uniformity(boxes: list[Box]) -> float:
    """1.0 when every panel is the same size, falling off as they diverge."""
    if len(boxes) < 2:
        return 0.5
    a = np.array([b.area for b in boxes], dtype=float)
    return float(max(0.0, 1.0 - a.std() / max(a.mean(), 1.0)))


def detect_panels(
    gray: np.ndarray,
    min_area_frac: float = 0.006,
    max_panels: int = 40,
) -> tuple[list[Box], float]:
    """Return (panels in reading order, confidence 0..1)."""
    h, w = gray.shape[:2]
    mask = ink_mask(gray)
    if not mask.any():
        return [], 0.0
    page_area = float(w * h)
    min_area = min_area_frac * page_area
    short = min(w, h)

    best = None
    prev_sig, run = None, 0
    for frac in np.linspace(0.010, 0.075, 26):
        min_gap = max(3, int(short * frac))
        leaves = _xycut(mask, Box(0, 0, w, h), min_gap)
        keep = [b for b in leaves if b.area >= min_area]
        if not keep or len(keep) > max_panels:
            prev_sig, run = None, 0
            continue
        keep = _reattach(keep, [b for b in leaves if b.area < min_area], reach=short * 0.09)
        sig = tuple(sorted(b.as_tuple() for b in keep))
        run = run + 1 if sig == prev_sig else 1
        prev_sig = sig
        # Uniformity dominates; a long plateau breaks ties between similar cuts.
        score = _uniformity(keep) + 0.06 * run + 0.02 * min(len(keep), 8)
        if best is None or score > best[0]:
            best = (score, keep, run)

    if best is None:
        b = _trim(mask, Box(0, 0, w, h))
        return ([b], 0.15) if b else ([], 0.0)

    score, panels, run = best
    conf = min(1.0, 0.45 * _uniformity(panels) + 0.10 * run + 0.25)
    if len(panels) == 1:
        conf *= 0.6  # one panel per page is often a failed split, not a fact
    return reading_order(panels), round(conf, 2)


def reading_order(boxes: list[Box], row_tol: float = 0.5) -> list[Box]:
    """Rows top to bottom, left to right within a row.

    Two boxes share a row when their vertical spans overlap by more than
    `row_tol` of the shorter one -- panels in a row are rarely aligned exactly.
    """
    rows: list[list[Box]] = []
    for b in sorted(boxes, key=lambda b: b.y):
        for row in rows:
            ref = row[0]
            if min(ref.y1, b.y1) - max(ref.y, b.y) > row_tol * min(ref.h, b.h):
                row.append(b)
                break
        else:
            rows.append([b])
    rows.sort(key=lambda r: min(x.y for x in r))
    return [b for row in rows for b in sorted(row, key=lambda b: b.x)]


def merge_overlapping(boxes: list[Box], pad: float = 0.0) -> list[Box]:
    """Union boxes that touch (within `pad`), repeatedly, until stable."""
    boxes = list(boxes)
    changed = True
    while changed:
        changed, out = False, []
        for b in boxes:
            for i, o in enumerate(out):
                if b.intersects(o, pad):
                    out[i] = o.union(b)
                    changed = True
                    break
            else:
                out.append(b)
        boxes = out
    return boxes


def draw_proof(img: np.ndarray, boxes: list[Box], labels: list[str] | None = None) -> np.ndarray:
    """Overlay numbered boxes on a page so a human can check the segmentation."""
    out = img.copy() if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    for i, b in enumerate(boxes):
        x, y, w, h = b.as_tuple()
        cv2.rectangle(out, (x, y), (x + w, y + h), (32, 96, 255), 3)
        label = labels[i] if labels and i < len(labels) else str(i + 1)
        scale = max(0.7, min(out.shape[1], out.shape[0]) / 1100)
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 3)
        ty = y if y - th - 12 > 0 else y + th + 18
        cv2.rectangle(out, (x, ty - th - 12), (x + tw + 14, ty), (32, 96, 255), -1)
        cv2.putText(out, label, (x + 7, ty - 7), cv2.FONT_HERSHEY_SIMPLEX,
                    scale, (255, 255, 255), 3, cv2.LINE_AA)
    return out
