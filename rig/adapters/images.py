"""Scanned or photographed pages: a folder of images, or a single image.

Same pipeline as a diagram PDF, with three things in front of it that a PDF
does not need -- straighten the page, recover prose with OCR, and read the
printed step badges character by character.

Numbering here is positional: steps are numbered by reading order, because that
is what segmentation is reliable about. The badges Rig manages to read are used
to *check* that numbering, not to produce it (see `rig.vision.badges` for why
only some of them come back). If the badges agree, nothing is said. If they
agree on a constant offset -- a manual whose first page is missing, or one that
starts at zero -- the offset is applied. If they disagree with each other, the
numbering stands and the disagreement is reported, because at that point Rig
does not know which page is lying and neither does anyone else.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import cv2

from ..model import Box, Manual
from ..ocr import available as ocr_available, read_text
from ..vision import badges as badge_reader
from ..vision.deskew import deskew
from ._pages import Span, looks_like_front_matter, parse_parts, steps_from_page
from .base import Options

EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".heic"}


def page_files(path: Path) -> list[Path]:
    if path.is_dir():
        return sorted((p for p in path.iterdir() if p.suffix.lower() in EXT),
                      key=lambda p: (len(p.stem), p.stem.lower()))
    return [path] if path.suffix.lower() in EXT else []


class ImagesAdapter:
    name = "images"

    @staticmethod
    def sniff(path: Path) -> float:
        files = page_files(path)
        if not files:
            return 0.0
        return 1.0 if path.is_dir() else 0.9

    @staticmethod
    def _prose_spans(img_path: Path, w: int, h: int, opts: Options) -> list[Span]:
        out = []
        for line in read_text(img_path, opts.languages):
            if line["conf"] < 0.3:
                continue
            x, y, bw, bh = line["box"]
            out.append(Span(text=line["text"], box=Box(x * w, y * h, bw * w, bh * h),
                            size=bh * h))
        return out

    def parse(self, path: Path, opts: Options) -> Manual:
        files = page_files(path)
        if not files:
            raise ValueError(f"{path}: no page images found")
        title = (path.name if path.is_dir() else path.stem).replace("_", " ").replace("-", " ")
        manual = Manual(title=title.strip().title(), source_path=str(path),
                        adapter=self.name, pages=len(files))
        engine = ocr_available() if opts.ocr else None
        if opts.ocr and not engine:
            manual.warnings.append(
                "no OCR engine available; steps will have no text and no badge check")

        scratch = opts.out_dir / ".work"
        observations: list[tuple[int, int]] = []   # (positional index, badge number)

        for pno, f in enumerate(files):
            raw = cv2.imread(str(f))
            if raw is None:
                manual.warnings.append(f"{f.name}: unreadable, skipped")
                continue
            img, angle = deskew(raw)
            ocr_src = f
            if abs(angle) > 0.15:
                ocr_src = opts.assets / f"deskewed_{pno:03d}.png"
                cv2.imwrite(str(ocr_src), img)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            h, w = gray.shape[:2]

            spans: list[Span] = []
            glyphs: list = []
            if engine:
                spans = self._prose_spans(ocr_src, w, h, opts)
                glyphs = badge_reader.read(gray, scratch, opts.languages)
                # Part letters are content; badge digits are checked separately.
                spans += [Span(g.text, g.box, g.box.h) for g in glyphs
                          if not g.ringed and g.text.isalpha()]

            start = len(manual.steps) + 1
            steps, conf = steps_from_page(img, pno, spans, opts, str(f), start)
            if looks_like_front_matter(spans, steps):
                manual.parts.extend(parse_parts(spans))
                continue
            if conf < 0.4:
                manual.warnings.append(
                    f"{f.name}: low segmentation confidence ({conf}); check `rig proof`")
            for i, step in enumerate(steps):
                step.index = start + i          # positional numbering, always
            manual.steps.extend(steps)

            for g in glyphs:
                if not (g.ringed and g.text.isdigit()):
                    continue
                for i, step in enumerate(steps):
                    if step.source and step.source.box and Box(*step.source.box).intersects(
                            g.box, opts.crop_pad):
                        observations.append((start + i, int(g.text)))
                        break

        self._reconcile(manual, observations)
        return manual

    @staticmethod
    def _reconcile(manual: Manual, observations: list[tuple[int, int]]) -> None:
        if not manual.steps:
            return
        if not observations:
            manual.warnings.append(
                "no step badges could be read; steps are numbered by reading order")
            return
        offsets = Counter(badge - pos for pos, badge in observations)
        (offset, agree), = offsets.most_common(1)
        if len(offsets) > 1:
            manual.warnings.append(
                f"the {len(observations)} step numbers Rig could read disagree with each "
                f"other ({sorted(set(offsets.elements()))}); numbering by reading order "
                f"instead — check `rig proof` for a page that segmented wrong")
            return
        if offset:
            for s in manual.steps:
                s.index += offset
            manual.warnings.append(
                f"the printed step numbers start at {1 + offset}, not 1; renumbered to "
                f"match (confirmed by {agree} badge{'s' if agree != 1 else ''})")
        for pos, _ in observations:
            idx = pos + offset
            for s in manual.steps:
                if s.index == idx:
                    s.confidence = min(1.0, s.confidence + 0.15)
