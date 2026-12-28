from __future__ import annotations

from pathlib import Path

from .base import Adapter, Options
from . import pdf, web, images

REGISTRY: list = [pdf.PdfAdapter, web.WebAdapter, images.ImagesAdapter]


def pick(path: Path) -> type:
    """Choose the adapter that claims `path` most confidently."""
    scored = sorted(((a.sniff(path), a) for a in REGISTRY), key=lambda t: -t[0])
    best, adapter = scored[0]
    if best <= 0:
        raise ValueError(
            f"No adapter handles {path.name}. Supported: PDF, HTML/Markdown, "
            f"a folder or list of page images."
        )
    return adapter


def parse(path: Path, opts: Options | None = None):
    opts = opts or Options()
    return pick(path)().parse(path, opts)


__all__ = ["Adapter", "Options", "REGISTRY", "pick", "parse"]
