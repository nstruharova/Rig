"""PDF adapter.

Two strategies behind one door, chosen by what the file actually contains:

* **diagram** -- a flat-pack manual. Few words, numbered panels of line art.
  Steps come from panel segmentation on a page raster; the PDF text layer is
  used only to read step badges and part labels.
* **prose** -- a written how-to that happens to be a PDF. Steps come from the
  text itself; images are the embedded rasters nearest each step.

The split is decided by words per page, not by filename or by asking.
"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import fitz
import numpy as np

from ..model import Box, Manual, Part, SourceRef, Step
from ..vision import badges as badge_reader
from ..vision.panels import _trim, ink_mask
from ._pages import (Span, _lines, line_text, looks_like_front_matter,
                     parse_parts, steps_from_page)
from .base import Options

SEP = r"[.):\u2013\u2014\u00b7|/-]"
STEP_HEAD_RE = re.compile(rf"^\s*(?:step\s*)?(\d{{1,3}})\s*(?:{SEP}\s*|$)(.*)$", re.I)
PROSE_WORDS_PER_PAGE = 120
# A printed manual sets its step numerals hard against the left margin, in a
# band this wide. Everything the recognizer finds further right -- a quantity
# on a callout, a part number, a digit that is really a piece of artwork -- is
# not a step number, and the band is the cheapest way to say so.
NUMERAL_MARGIN = 0.22
# Step numerals are also left-aligned with *each other* down the whole manual.
# That is a far sharper filter than the margin band: a quantity or a piece of
# artwork that happens to read as a digit almost never lands on the same rule.
NUMERAL_ALIGN_TOL = 0.03
MIN_STEP_HEIGHT = 0.07      # of page height; shorter than this is a sliver
TEXTLESS_WORDS_PER_PAGE = 3


class PdfAdapter:
    name = "pdf"

    @staticmethod
    def sniff(path: Path) -> float:
        if path.is_dir():
            return 0.0
        if path.suffix.lower() == ".pdf":
            return 1.0
        try:
            return 0.9 if path.read_bytes()[:5] == b"%PDF-" else 0.0
        except OSError:
            return 0.0

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _render(page: fitz.Page, dpi: int) -> np.ndarray:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
        return cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)

    @staticmethod
    def _spans(page: fitz.Page, dpi: int) -> list[Span]:
        k = dpi / 72.0
        out: list[Span] = []
        for blk in page.get_text("dict").get("blocks", []):
            for line in blk.get("lines", []):
                for sp in line.get("spans", []):
                    t = sp.get("text", "")
                    if not t.strip():
                        continue
                    x0, y0, x1, y1 = sp["bbox"]
                    out.append(Span(
                        text=t,
                        box=Box(x0 * k, y0 * k, (x1 - x0) * k, (y1 - y0) * k),
                        size=float(sp.get("size", 10)) * k,
                    ))
        return out

    @staticmethod
    def _title(doc: fitz.Document, path: Path) -> str:
        meta = (doc.metadata or {}).get("title") or ""
        if meta.strip() and "untitled" not in meta.lower():
            return meta.strip()
        # Otherwise: the largest text on page 1.
        spans = PdfAdapter._spans(doc[0], 72)
        if spans:
            big = max(s.size for s in spans)
            head = [s for s in spans if s.size >= big - 0.5]
            text = " ".join(line_text(l) for l in _lines(head)).strip()
            if 2 <= len(text) <= 80:
                return text
        return path.stem.replace("_", " ").replace("-", " ").strip()

    # -- strategies ------------------------------------------------------

    @staticmethod
    def _merge_numerals(glyphs: list) -> list:
        """Join digits printed side by side: a "1" and a "0" are step ten."""
        out: list = []
        for g in sorted(glyphs, key=lambda g: (g.box.y, g.box.x)):
            if out:
                last = out[-1]
                same_line = abs((last.box.y + last.box.h / 2)
                                - (g.box.y + g.box.h / 2)) < 0.5 * max(last.box.h, g.box.h)
                close = 0 <= g.box.x - last.box.x1 < 0.6 * max(last.box.h, g.box.h)
                if same_line and close:
                    out[-1] = badge_reader.Glyph(last.text + g.text,
                                                 min(last.conf, g.conf),
                                                 last.box.union(g.box))
                    continue
            out.append(g)
        return out

    def _parse_numbered_diagram(self, doc, path, opts, manual) -> Manual:
        """For a manual with no text layer at all.

        A printed IKEA manual carries no text: the step numbers, part numbers
        and quantities are all vector outlines, so there is nothing for the PDF
        text layer to give us. Worse, its steps butt up against each other with
        no whitespace gutter between them, so whitespace segmentation returns
        one panel for a page holding two steps.

        The numerals are the way in. Each one marks where a step begins, so the
        page is cut at the numerals rather than at the whitespace. Steps are
        numbered by *position* -- the order the numerals appear down the page --
        and the digits that were actually recognized only check that numbering,
        for the same reason as in a scan: where a numeral is can be trusted,
        what it says cannot always be.
        """
        scratch = opts.out_dir / ".work"
        found: list[tuple[int, "np.ndarray", list]] = []
        for pno in range(len(doc)):
            img = self._render(doc[pno], opts.dpi)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            nums = [g for g in badge_reader.read_numerals(gray, scratch, opts.languages)
                    if g.box.x < NUMERAL_MARGIN * gray.shape[1]]
            # A lone "0" is never a step number. It is almost always the ring
            # of an information symbol, which sits in the same margin and is
            # exactly the size of a numeral.
            nums = [g for g in self._merge_numerals(nums) if g.text != "0"]
            found.append((pno, img, nums))

        found = self._keep_aligned(found)
        first = next((i for i, (_, _, n) in enumerate(found) if n), None)
        if first is None:
            manual.warnings.append(
                "no step numerals found; falling back to whitespace segmentation")
            return self._parse_diagram(doc, path, opts, manual, _numbered=False)
        if first:
            manual.warnings.append(
                f"pages 1-{first} carry no step number and were treated as front "
                f"matter; this manual has no text layer, so its parts list could "
                f"not be read")

        observations: list[tuple[int, int]] = []
        for pno, img, nums in found[first:]:
            h, w = img.shape[:2]
            mask = ink_mask(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
            if not nums:
                # A continuation page: its artwork belongs to the step before it.
                if manual.steps:
                    manual.steps[-1].confidence = min(manual.steps[-1].confidence, 0.7)
                    manual.warnings.append(
                        f"page {pno + 1} has no step number; treated as a "
                        f"continuation of step {manual.steps[-1].index}")
                continue
            tops = [round(g.box.y) for g in nums] + [h]
            for i, g in enumerate(nums):
                top = max(0, tops[i] - opts.crop_pad)
                bottom = tops[i + 1] - opts.crop_pad if i + 1 < len(nums) else h
                region = _trim(mask, Box(0, top, w, max(1, bottom - top)))
                if region is None or region.h < MIN_STEP_HEIGHT * h:
                    continue
                index = len(manual.steps) + 1
                crop = self._crop_region(img, region, opts.crop_pad)
                name = f"p{pno:03d}_s{i:02d}.png"
                cv2.imwrite(str(opts.assets / name), crop)
                manual.steps.append(Step(
                    index=index,
                    image=str(opts.assets / name),
                    source=SourceRef(path=str(path), page=pno,
                                     box=region.as_tuple()),
                    confidence=0.8,
                ))
                if g.text.isdigit():
                    observations.append((index, int(g.text)))

        self._reconcile(manual, observations)
        return manual

    @staticmethod
    def _keep_aligned(found: list) -> list:
        """Drop numerals that do not sit on the manual's own numeral rule."""
        xs = [g.box.x for _, _, nums in found for g in nums]
        if len(xs) < 3:
            return found
        rule = float(np.median(xs))
        width = found[0][1].shape[1]
        tol = max(NUMERAL_ALIGN_TOL * width, 25.0)
        return [(pno, img, [g for g in nums if abs(g.box.x - rule) <= tol])
                for pno, img, nums in found]

    @staticmethod
    def _crop_region(img, box: Box, pad: int):
        h, w = img.shape[:2]
        b = Box(box.x - pad, box.y - pad, box.w + 2 * pad, box.h + 2 * pad).clamp(w, h)
        x, y, bw, bh = b.as_tuple()
        return img[y:y + bh, x:x + bw]

    @staticmethod
    def _reconcile(manual: Manual, observations: list[tuple[int, int]]) -> None:
        """Positional numbering stands; recognized digits only corroborate it."""
        from collections import Counter
        if not observations:
            manual.warnings.append(
                "no step numerals could be read; numbering follows page order")
            return
        offsets = Counter(num - pos for pos, num in observations)
        (offset, agree), = offsets.most_common(1)
        disagree = len(observations) - agree
        if disagree:
            manual.warnings.append(
                f"{agree} of {len(observations)} printed step numbers match the "
                f"order Rig found; {disagree} disagree and were ignored")
        if offset:
            for s in manual.steps:
                s.index += offset
            manual.warnings.append(
                f"printed step numbers start at {1 + offset}; renumbered to match")

    def _parse_diagram(self, doc, path, opts, manual, _numbered: bool = True) -> Manual:
        next_index = 1
        for pno in range(len(doc)):
            page = doc[pno]
            img = self._render(page, opts.dpi)
            spans = self._spans(page, opts.dpi)
            steps, conf = steps_from_page(img, pno, spans, opts, str(path), next_index)
            if looks_like_front_matter(spans, steps):
                manual.parts.extend(parse_parts(spans))
                continue
            if conf < 0.4:
                manual.warnings.append(
                    f"page {pno + 1}: low segmentation confidence ({conf}); "
                    f"check `rig proof`")
            manual.steps.extend(steps)
            next_index += len(steps)
        self._order(manual)
        return manual

    def _parse_prose(self, doc, path, opts, manual) -> Manual:
        images = self._page_images(doc, opts, path)
        cur: Step | None = None
        for pno in range(len(doc)):
            page = doc[pno]
            k = opts.dpi / 72.0
            for line in _lines(self._spans(page, opts.dpi)):
                text = line_text(line)
                if not text:
                    continue
                size = max(s.size for s in line)
                m = STEP_HEAD_RE.match(text)
                heading = m and (len(text) < 90) and (size >= 1.08 * self._body_size(doc, opts))
                if heading:
                    if cur:
                        manual.steps.append(cur)
                    y = min(s.box.y for s in line)
                    cur = Step(
                        index=int(m.group(1)),
                        title=re.sub(rf"^\s*{SEP}\s*", "", m.group(2) or "")
                              .strip(" .:\u2013\u2014") or f"Step {m.group(1)}",
                        source=SourceRef(path=str(path), page=pno),
                        image=self._nearest_image(images, pno, y),
                    )
                elif cur is not None:
                    cur.body = (cur.body + " " + text).strip()
                    cur.parts.extend(parse_parts(line))
        if cur:
            manual.steps.append(cur)
        if not manual.steps:
            manual.warnings.append(
                "no numbered step headings found; falling back to panel detection")
            return self._parse_diagram(doc, path, opts, manual)
        self._order(manual)
        return manual

    _body_cache: dict[int, float] = {}

    def _body_size(self, doc, opts) -> float:
        key = id(doc)
        if key not in self._body_cache:
            sizes = [s.size for pno in range(min(len(doc), 6))
                     for s in self._spans(doc[pno], opts.dpi)]
            self._body_cache[key] = float(np.median(sizes)) if sizes else 10.0
        return self._body_cache[key]

    def _page_images(self, doc, opts: Options, path: Path) -> list[tuple[int, float, str]]:
        """Every embedded raster, as (page, y in raster px, saved path)."""
        out = []
        k = opts.dpi / 72.0
        for pno in range(len(doc)):
            page = doc[pno]
            for i, info in enumerate(page.get_images(full=True)):
                xref = info[0]
                try:
                    rects = page.get_image_rects(xref)
                except Exception:
                    rects = []
                if not rects:
                    continue
                r = rects[0]
                if r.width * r.height < 0.02 * page.rect.width * page.rect.height:
                    continue  # logos, icons, rules
                try:
                    pix = fitz.Pixmap(doc, xref)
                    if pix.n - pix.alpha >= 4:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    dest = opts.assets / f"p{pno:03d}_img{i:02d}.png"
                    pix.save(str(dest))
                except Exception:
                    continue
                out.append((pno, r.y0 * k, str(dest)))
        return out

    @staticmethod
    def _nearest_image(images, pno: int, y: float) -> str | None:
        """The image that belongs to a step: the next one at or below its heading."""
        same = [im for im in images if im[0] == pno and im[1] >= y - 20]
        if same:
            return min(same, key=lambda im: im[1])[2]
        later = [im for im in images if im[0] > pno]
        return min(later, key=lambda im: (im[0], im[1]))[2] if later else None

    @staticmethod
    def _order(manual: Manual) -> None:
        """Trust badge numbers when they form a sane sequence; otherwise keep
        document order and renumber."""
        nums = [s.index for s in manual.steps]
        if nums and len(set(nums)) == len(nums) and nums == sorted(nums):
            return
        if nums and len(set(nums)) == len(nums) and sorted(nums) == list(range(min(nums), min(nums) + len(nums))):
            manual.steps.sort(key=lambda s: s.index)
            return
        manual.warnings.append(
            "step numbers were not a clean sequence; using document order")
        manual.renumber()

    # -- entry point -----------------------------------------------------

    def parse(self, path: Path, opts: Options) -> Manual:
        doc = fitz.open(str(path))
        manual = Manual(title=self._title(doc, path), source_path=str(path),
                        adapter=self.name, pages=len(doc))
        words = sum(len(doc[p].get_text().split()) for p in range(min(len(doc), 8)))
        per_page = words / max(1, min(len(doc), 8))
        try:
            if per_page >= PROSE_WORDS_PER_PAGE:
                return self._parse_prose(doc, path, opts, manual)
            if per_page < TEXTLESS_WORDS_PER_PAGE:
                if not opts.ocr:
                    manual.warnings.append(
                        "this PDF has no text layer and --no-ocr was given, so step "
                        "numbers cannot be read; segmenting on whitespace alone")
                    return self._parse_diagram(doc, path, opts, manual)
                return self._parse_numbered_diagram(doc, path, opts, manual)
            return self._parse_diagram(doc, path, opts, manual)
        finally:
            doc.close()
