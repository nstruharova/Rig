"""The spine of Rig.

Every adapter produces a `Manual`. Every renderer consumes one. Nothing else is
shared between the two halves, and neither half may import the other -- an
adapter that knows what a video looks like is a bug.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class Box:
    """An axis-aligned rectangle in pixels on some page raster."""
    x: float
    y: float
    w: float
    h: float

    @property
    def x1(self) -> float:
        return self.x + self.w

    @property
    def y1(self) -> float:
        return self.y + self.h

    @property
    def area(self) -> float:
        return self.w * self.h

    def union(self, o: "Box") -> "Box":
        x, y = min(self.x, o.x), min(self.y, o.y)
        return Box(x, y, max(self.x1, o.x1) - x, max(self.y1, o.y1) - y)

    def intersects(self, o: "Box", pad: float = 0.0) -> bool:
        return not (
            self.x1 + pad < o.x or o.x1 + pad < self.x
            or self.y1 + pad < o.y or o.y1 + pad < self.y
        )

    def inset(self, d: float) -> "Box":
        return Box(self.x + d, self.y + d, max(1.0, self.w - 2 * d), max(1.0, self.h - 2 * d))

    def clamp(self, w: float, h: float) -> "Box":
        x, y = max(0.0, self.x), max(0.0, self.y)
        return Box(x, y, min(self.x1, w) - x, min(self.y1, h) - y)

    def scaled(self, k: float) -> "Box":
        return Box(self.x * k, self.y * k, self.w * k, self.h * k)

    def normalized(self, w: float, h: float) -> tuple[float, float, float, float]:
        return (self.x / w, self.y / h, self.w / w, self.h / h)

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (round(self.x), round(self.y), round(self.w), round(self.h))


@dataclass
class SourceRef:
    """Where a step came from. Every frame of the video must trace back to one."""
    path: str
    page: Optional[int] = None          # 0-based page index, None for web docs
    box: Optional[tuple[float, float, float, float]] = None  # px on the page raster
    anchor: Optional[str] = None        # DOM/heading anchor for web sources


@dataclass
class Part:
    """A component named in a step: ('8mm bolt', 4).

    `key` is the single letter a flat-pack manual prints next to a part in its
    parts list and again on each diagram. It is how a wordless panel says which
    board it means, and it is the only bridge between the two.
    """
    label: str
    qty: Optional[int] = None
    key: Optional[str] = None


@dataclass
class Step:
    index: int                                  # 1-based, as shown to a human
    title: str = ""
    body: str = ""                              # prose, may be empty (wordless manuals)
    image: Optional[str] = None                 # path to the cropped panel PNG
    callout: Optional[tuple[float, float, float, float]] = None  # normalized to `image`
    parts: list[Part] = field(default_factory=list)
    narration: str = ""                         # filled by rig.narrate
    audio: Optional[str] = None                 # filled by rig.speech
    duration: float = 0.0                       # seconds, filled by the planner
    start: float = 0.0                          # seconds into the video, for seeking
    source: Optional[SourceRef] = None
    confidence: float = 1.0                     # segmentation confidence, 0..1

    @property
    def wordless(self) -> bool:
        return not self.body.strip()


@dataclass
class Manual:
    title: str
    steps: list[Step] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)   # the global parts/hardware list
    source_path: str = ""
    adapter: str = ""
    pages: int = 0
    warnings: list[str] = field(default_factory=list)

    def renumber(self) -> "Manual":
        for i, s in enumerate(self.steps, 1):
            s.index = i
        return self

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(asdict(self), indent=indent, ensure_ascii=False)

    def write_json(self, path: Path) -> Path:
        path.write_text(self.to_json(), encoding="utf-8")
        return path

    @staticmethod
    def from_json(text: str) -> "Manual":
        d = json.loads(text)
        steps = []
        for sd in d.get("steps", []):
            sd = dict(sd)
            sd["parts"] = [Part(**p) for p in sd.get("parts", [])]
            src = sd.get("source")
            sd["source"] = SourceRef(**src) if src else None
            if sd.get("callout"):
                sd["callout"] = tuple(sd["callout"])
            steps.append(Step(**sd))
        return Manual(
            title=d.get("title", ""),
            steps=steps,
            parts=[Part(**p) for p in d.get("parts", [])],
            source_path=d.get("source_path", ""),
            adapter=d.get("adapter", ""),
            pages=d.get("pages", 0),
            warnings=d.get("warnings", []),
        )
