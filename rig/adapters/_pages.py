"""Shared page->steps machinery.

Both the PDF adapter and the scanned-images adapter end up in the same place: a
raster of a page, plus a list of text spans that may have come from a PDF text
layer or from OCR. Everything from there on is identical, so it lives here and
neither adapter reimplements it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..model import Box, Part, SourceRef, Step
from ..vision.panels import detect_panels
from .base import Options

BADGE_RE = re.compile(r"^\(?(\d{1,3})[.)]?$")
QTY_RE = re.compile(r"(?:x\s*(\d{1,3})\b|\b(\d{1,3})\s*x\b|\((\d{1,3})\)$)", re.I)
# "80 x 180 cm" is a size, not eighty of something. Dimensions win over quantities.
DIM_RE = re.compile(r"\b\d{1,4}\s*[x×]\s*\d{1,4}\b", re.I)
# A label like "A  Side panel" or "3. Attach the shelf"
LABEL_RE = re.compile(r"^\s*(?:([A-Z])\b|(\d{1,3})[.)])\s+(.{2,60}?)\s*$")


@dataclass
class Span:
    text: str
    box: Box          # pixels in the page raster
    size: float       # nominal glyph height in pixels


def _lines(spans: list[Span], tol: float = 0.6) -> list[list[Span]]:
    """Group spans into visual lines by vertical overlap."""
    rows: list[list[Span]] = []
    for s in sorted(spans, key=lambda s: (s.box.y, s.box.x)):
        for r in rows:
            ref = r[0]
            if min(ref.box.y1, s.box.y1) - max(ref.box.y, s.box.y) > tol * min(ref.box.h, s.box.h):
                r.append(s)
                break
        else:
            rows.append([s])
    for r in rows:
        r.sort(key=lambda s: s.box.x)
    rows.sort(key=lambda r: min(s.box.y for s in r))
    return rows


def line_text(line: list[Span]) -> str:
    """Join spans into a line, inserting a space only where there is a real gap."""
    out = ""
    for i, s in enumerate(line):
        if i and s.box.x - line[i - 1].box.x1 > 0.25 * s.size:
            out += " "
        out += s.text
    return re.sub(r"\s+", " ", out).strip()


def find_badges(spans: list[Span]) -> list[tuple[int, Box]]:
    """Step-number badges: a bare integer set noticeably larger than body text."""
    if not spans:
        return []
    med = float(np.median([s.size for s in spans])) or 1.0
    out = []
    for s in spans:
        m = BADGE_RE.match(s.text.strip())
        if m and s.size >= 1.3 * med:
            out.append((int(m.group(1)), s.box))
    return out


def parse_parts(spans: list[Span]) -> list[Part]:
    """Pull a hardware list ('E  Wooden dowel 8 mm   x12') off a page."""
    parts: list[Part] = []
    for line in _lines(spans):
        text = line_text(line)
        if DIM_RE.search(text):
            continue
        q = QTY_RE.search(text)
        if not q:
            continue
        qty = int(next(g for g in q.groups() if g))
        label = QTY_RE.sub("", text).strip(" .:-–")
        key = None
        m = LABEL_RE.match(label)
        if m:
            key = m.group(1)
            label = f"{key}  {m.group(3)}" if key else m.group(3)
        if 1 <= len(label) <= 60 and not label.isdigit():
            parts.append(Part(label=label, qty=qty, key=key))
    return parts


PART_KEY_RE = re.compile(r"^\(?([A-Z])\)?$")


def find_part_keys(spans: list[Span]) -> list[str]:
    """Single capital letters printed on a diagram to label a component."""
    seen, out = set(), []
    for s in sorted(spans, key=lambda s: (s.box.y, s.box.x)):
        m = PART_KEY_RE.match(s.text.strip())
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            out.append(m.group(1))
    return out


def _crop(img: np.ndarray, box: Box, pad: int) -> np.ndarray:
    h, w = img.shape[:2]
    b = Box(box.x - pad, box.y - pad, box.w + 2 * pad, box.h + 2 * pad).clamp(w, h)
    x, y, bw, bh = b.as_tuple()
    return img[y:y + bh, x:x + bw]


def steps_from_page(
    img: np.ndarray,
    page_index: int,
    spans: list[Span],
    opts: Options,
    source_path: str,
    start_index: int,
) -> tuple[list[Step], float]:
    """Turn one page raster into steps. Returns (steps, segmentation confidence)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    panels, conf = detect_panels(gray, opts.min_area_frac, opts.max_panels)
    if not panels:
        return [], 0.0

    badges = find_badges(spans)
    steps: list[Step] = []
    for i, box in enumerate(panels):
        # Bind text using the same padded box the crop will use, or a label
        # sitting a hair outside the ink bounds gets shown but not read.
        pad = float(opts.crop_pad)
        # A badge inside the panel names the step; nothing else is as reliable.
        number = None
        for n, bb in badges:
            if box.intersects(bb, pad) and bb.x < box.x + 0.4 * box.w and bb.y < box.y + 0.4 * box.h:
                number = n
                break

        inside = [s for s in spans if box.intersects(s.box, pad)]
        body_spans = [s for s in inside
                      if not (number is not None and BADGE_RE.match(s.text.strip())
                              and s.size >= 1.3 * (np.median([t.size for t in spans]) or 1))]
        body = " ".join(line_text(l) for l in _lines(body_spans)).strip()
        # Single letters and "2x" are part callouts on a diagram, not prose.
        parts = parse_parts(body_spans)
        if len(body) <= 3 or re.fullmatch(r"[\sA-Z0-9x×,.]+", body or "x"):
            # Not prose -- just the part letters and counts printed on the art.
            body = ""
            have = {p.key for p in parts}
            parts += [Part(label=k, key=k) for k in find_part_keys(body_spans)
                      if k not in have]

        crop = _crop(img, box, opts.crop_pad)
        name = f"p{page_index:03d}_s{i:02d}.png"
        path = opts.assets / name
        cv2.imwrite(str(path), crop)

        steps.append(Step(
            index=number if number is not None else start_index + i,
            body=body,
            image=str(path),
            parts=parts,
            source=SourceRef(path=source_path, page=page_index, box=box.as_tuple()),
            confidence=conf if number is not None else conf * 0.8,
        ))
    return steps, conf


def looks_like_front_matter(spans: list[Span], steps: list[Step]) -> bool:
    """A cover or parts page: plenty of words, no step badges."""
    if find_badges(spans):
        return False
    words = sum(len(s.text.split()) for s in spans)
    return words >= 12 and len(parse_parts(spans)) >= 2
