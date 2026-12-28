"""Adapter contract and registry.

An adapter turns one input format into a `Manual`. It may not know anything
about rendering -- no adapter imports `rig.render`, and the test suite asserts
it stays that way.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass
class Options:
    dpi: int = 150               # page raster resolution for segmentation + crops
    crop_pad: int = 14           # px of breathing room around a cropped panel
    min_area_frac: float = 0.006
    max_panels: int = 40
    ocr: bool = True             # allowed to OCR when a source has no text layer
    fetch_remote: bool = False   # allowed to download images referenced by a doc
    languages: list[str] | None = None
    out_dir: Path = Path("out")

    @property
    def assets(self) -> Path:
        d = self.out_dir / "panels"
        d.mkdir(parents=True, exist_ok=True)
        return d


class Adapter(Protocol):
    name: str

    @staticmethod
    def sniff(path: Path) -> float:
        """Confidence in [0, 1] that this adapter should handle `path`."""

    def parse(self, path: Path, opts: Options): ...
