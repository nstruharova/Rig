"""One place for every colour and size the renderers use."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PIL import ImageFont

FONT_CANDIDATES = {
    "regular": ["/System/Library/Fonts/HelveticaNeue.ttc",
                "/System/Library/Fonts/Supplemental/Arial.ttf",
                "/Library/Fonts/Arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "bold": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
             "/System/Library/Fonts/HelveticaNeue.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


@dataclass
class Theme:
    width: int = 1920
    height: int = 1080
    margin: int = 76
    bg: tuple = (247, 246, 243)
    card: tuple = (255, 255, 255)
    rule: tuple = (223, 220, 214)
    ink: tuple = (22, 24, 29)
    muted: tuple = (122, 124, 131)
    accent: tuple = (232, 86, 34)
    callout: tuple = (232, 86, 34)
    fps: int = 30
    zoom: float = 0.06          # how far a step pushes in over its duration
    _cache: dict = field(default_factory=dict, repr=False)

    def font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        key = (size, bold)
        if key in self._cache:
            return self._cache[key]
        for path in FONT_CANDIDATES["bold" if bold else "regular"]:
            if Path(path).exists():
                try:
                    f = (ImageFont.truetype(path, size, index=1 if bold and path.endswith(".ttc") else 0))
                except Exception:
                    continue
                self._cache[key] = f
                return f
        self._cache[key] = ImageFont.load_default()
        return self._cache[key]

    # Geometry, derived once so frames and the player agree on the layout.
    @property
    def header_y(self) -> int:
        return 62

    # A player's native control bar covers the bottom eighth of the frame
    # whenever the pointer moves. Nothing readable may live below this line.
    @property
    def safe_bottom(self) -> int:
        return round(self.height * 0.88)

    @property
    def stage(self) -> tuple[int, int, int, int]:
        """The rectangle the panel artwork pans inside: (x, y, w, h)."""
        x = self.margin
        y = 124
        return (x, y, self.width - 2 * x, 620)

    @property
    def text_y(self) -> int:
        return self.stage[1] + self.stage[3] + 44

    title_leading: int = 62
    caption_leading: int = 44

    @property
    def caption_lines(self) -> int:
        """As many caption lines as fit above the control bar, never fewer than
        one. Derived rather than fixed, so changing the stage size or the frame
        height can't quietly push text under the controls."""
        room = self.safe_bottom - self.text_y - self.title_leading
        return max(1, room // self.caption_leading)

    @property
    def bar_y(self) -> int:
        return self.height - 34
