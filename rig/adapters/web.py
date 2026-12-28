"""HTML and Markdown adapter, for written how-tos: repair guides, recipes, posts.

Steps in a prose guide are marked one of three ways, in descending order of how
much the author meant it: an ordered list, headings that say "Step N", or just
the run of subheadings under an "Instructions" section. All three are tried.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from ..model import Manual, Part, SourceRef, Step
from ._pages import DIM_RE, QTY_RE, parse_parts
from .base import Options

# Authors separate a step number from its title with any of these.
SEP = r"[.):\u2013\u2014\u00b7|/-]"
STEP_HEAD_RE = re.compile(rf"^\s*(?:step\s*)?(\d{{1,3}})\s*{SEP}?\s*(.*)$", re.I)
LEAD_QTY_RE = re.compile(r"^\s*(\d{1,3})\s*(?:x\b)?\s*")
SECTION_RE = re.compile(r"\b(steps?|instructions?|directions?|method|assembly|procedure)\b", re.I)
SUPPLY_RE = re.compile(r"\b(parts?|materials?|tools?|hardware|ingredients?|you.?ll need|what you need)\b", re.I)
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}


class WebAdapter:
    name = "web"

    @staticmethod
    def sniff(path: Path) -> float:
        if path.is_dir():
            return 0.0
        ext = path.suffix.lower()
        if ext in {".html", ".htm", ".xhtml"}:
            return 1.0
        if ext in {".md", ".markdown", ".mdown"}:
            return 1.0
        if ext in {".txt", ""}:
            try:
                head = path.read_text(errors="ignore")[:400].lstrip().lower()
            except OSError:
                return 0.0
            return 0.8 if head.startswith(("<!doctype", "<html")) else 0.3
        return 0.0

    # -- loading ---------------------------------------------------------

    @staticmethod
    def _soup(path: Path) -> BeautifulSoup:
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix.lower() in {".md", ".markdown", ".mdown"}:
            from markdown_it import MarkdownIt
            text = MarkdownIt("commonmark").enable("table").render(text)
        return BeautifulSoup(text, "html.parser")

    def _resolve_image(self, src: str, base: Path, opts: Options) -> str | None:
        if not src:
            return None
        parsed = urlparse(src)
        if parsed.scheme in {"http", "https"}:
            if not opts.fetch_remote:
                return None
            name = Path(unquote(parsed.path)).name or "remote.img"
            dest = opts.assets / f"remote_{abs(hash(src)) % 10**8}_{name}"
            if not dest.exists():
                try:
                    req = Request(src, headers={"User-Agent": "rig/0.1"})
                    with urlopen(req, timeout=30) as r, open(dest, "wb") as f:
                        shutil.copyfileobj(r, f, length=1 << 16)
                except Exception:
                    return None
            return str(dest)
        if parsed.scheme == "data":
            return None
        local = (base.parent / unquote(parsed.path)).resolve()
        if local.exists() and local.suffix.lower() in IMG_EXT:
            dest = opts.assets / local.name
            if local != dest:
                shutil.copyfile(local, dest)
            return str(dest)
        return None

    @staticmethod
    def _first_image(node) -> str | None:
        img = node.find("img") if hasattr(node, "find") else None
        return img.get("src") if img else None

    @staticmethod
    def _text(node) -> str:
        return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()

    # -- step extraction -------------------------------------------------

    def _from_ordered_list(self, soup, base, opts) -> list[Step]:
        best = None
        for ol in soup.find_all("ol"):
            items = ol.find_all("li", recursive=False)
            if len(items) >= 3 and (best is None or len(items) > len(best[0])):
                best = (items, ol)
        if not best:
            return []
        items, _ = best
        steps = []
        for i, li in enumerate(items, 1):
            src = self._first_image(li)
            steps.append(Step(
                index=i,
                body=self._text(li),
                image=self._resolve_image(src, base, opts) if src else None,
                parts=parse_parts_from_text(self._text(li)),
                source=SourceRef(path=str(base), anchor=f"ol-li-{i}"),
            ))
        return steps

    def _from_headings(self, soup, base, opts) -> list[Step]:
        heads = soup.find_all(["h1", "h2", "h3", "h4"])
        numbered = [h for h in heads if STEP_HEAD_RE.match(self._text(h))
                    and STEP_HEAD_RE.match(self._text(h)).group(1)]
        chosen = numbered
        if len(chosen) < 2:
            # Fall back to the subheadings inside an "Instructions" section.
            anchor = next((h for h in heads if SECTION_RE.search(self._text(h))), None)
            if anchor is None:
                return []
            level = int(anchor.name[1])
            chosen, node = [], anchor.find_next_sibling()
            while node is not None:
                if node.name in {"h1", "h2", "h3", "h4"}:
                    if int(node.name[1]) <= level:
                        break
                    chosen.append(node)
                node = node.find_next_sibling()
        if len(chosen) < 2:
            return []

        steps = []
        for i, h in enumerate(chosen, 1):
            title_text = self._text(h)
            m = STEP_HEAD_RE.match(title_text)
            num = int(m.group(1)) if m and m.group(1) else i
            title = (m.group(2) if m and m.group(2) else title_text)
            title = re.sub(rf"^\s*{SEP}\s*", "", title).strip(" .:") or f"Step {num}"
            body, img_src = [], None
            node = h.find_next_sibling()
            stop = {h.name} | {f"h{l}" for l in range(1, int(h.name[1]) + 1)}
            while node is not None and node.name not in stop:
                if node.name == "img" and img_src is None:
                    img_src = node.get("src")
                elif hasattr(node, "find") and img_src is None:
                    img_src = self._first_image(node)
                if node.name in {"p", "ul", "ol", "div", "blockquote", "pre", "table"}:
                    body.append(self._text(node))
                node = node.find_next_sibling()
            text = re.sub(r"\s+", " ", " ".join(b for b in body if b)).strip()
            steps.append(Step(
                index=num,
                title=title,
                body=text,
                image=self._resolve_image(img_src, base, opts) if img_src else None,
                parts=parse_parts_from_text(text),
                source=SourceRef(path=str(base), anchor=h.get("id") or title),
            ))
        return steps

    def _supplies(self, soup) -> list[Part]:
        for h in soup.find_all(["h1", "h2", "h3", "h4"]):
            if not SUPPLY_RE.search(self._text(h)):
                continue
            node = h.find_next_sibling()
            while node is not None and node.name not in {"ul", "ol", "table"}:
                if node.name in {"h1", "h2", "h3", "h4"}:
                    node = None
                    break
                node = node.find_next_sibling()
            if node is None:
                continue
            out = []
            for li in node.find_all(["li", "tr"]):
                t = self._text(li)
                if not t:
                    continue
                q = None if DIM_RE.search(t) else QTY_RE.search(t)
                num = re.match(r"^\s*(\d{1,3})\b", t)
                if q:
                    qty = int(next(g for g in q.groups() if g))
                    label = QTY_RE.sub("", t)
                elif num:
                    # "2 tyre levers" -- the count leads, so strip it from the name.
                    qty = int(num.group(1))
                    label = LEAD_QTY_RE.sub("", t)
                else:
                    qty, label = None, t
                label = label.strip(" .:-\u2013\u2014")
                out.append(Part(label=label[:80] or t[:80], qty=qty))
            if out:
                return out
        return []

    def parse(self, path: Path, opts: Options) -> Manual:
        soup = self._soup(path)
        title_node = soup.find("h1") or soup.find("title")
        title = self._text(title_node) if title_node else path.stem.replace("-", " ")
        manual = Manual(title=title, source_path=str(path), adapter=self.name, pages=1)

        steps = self._from_ordered_list(soup, path, opts)
        if len(steps) < 2:
            steps = self._from_headings(soup, path, opts)
        if not steps:
            raise ValueError(
                f"{path.name}: found no ordered list and no step headings. "
                f"Rig needs the steps to be marked up as steps.")
        manual.steps = steps
        manual.parts = self._supplies(soup)
        missing = sum(1 for s in steps if not s.image)
        if missing:
            manual.warnings.append(
                f"{missing} of {len(steps)} steps have no image"
                + ("; remote images were skipped (pass --fetch-remote)"
                   if not opts.fetch_remote and soup.find("img") else ""))
        nums = [s.index for s in steps]
        return manual if nums == sorted(nums) and len(set(nums)) == len(nums) else manual.renumber()


def parse_parts_from_text(text: str) -> list[Part]:
    """Parts named inline in a sentence: 'four 8 mm dowels', 'x4 cam bolts'."""
    out: list[Part] = []
    for m in re.finditer(r"\b(?:x\s*(\d{1,3})|(\d{1,3})\s*x)\s+([a-z][\w \-]{2,40})", text, re.I):
        if DIM_RE.search(m.group(0)):
            continue
        qty = int(m.group(1) or m.group(2))
        out.append(Part(label=m.group(3).strip(), qty=qty))
    return out[:6]
