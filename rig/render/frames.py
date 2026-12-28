"""Compose what each step looks like.

Every step becomes two images:

* a **stage** image -- the panel artwork, letterboxed onto the stage rectangle
  at double resolution, with its callout drawn on. This is the layer that moves.
* a **chrome** image -- the full frame with a hole where the stage goes: title,
  step number, narration text, progress bar.

Keeping them apart is what stops the text from drifting with the pan. A single
composited frame pushed through a zoom looks like a slideshow made in a hurry.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw

from ..model import Manual, Step
from .theme import Theme


def _fit(img: Image.Image, w: int, h: int, bg: tuple) -> Image.Image:
    """Letterbox `img` into a w*h canvas without cropping or distorting it."""
    canvas = Image.new("RGB", (w, h), bg)
    if img.width == 0 or img.height == 0:
        return canvas
    k = min(w / img.width, h / img.height)
    size = (max(1, round(img.width * k)), max(1, round(img.height * k)))
    canvas.paste(img.resize(size, Image.LANCZOS),
                 ((w - size[0]) // 2, (h - size[1]) // 2))
    return canvas


def stage_image(step: Step, theme: Theme, out: Path, scale: int = 2) -> Path:
    """The moving layer: artwork at 2x, callout drawn in artwork coordinates."""
    _, _, sw, sh = theme.stage
    w, h = sw * scale, sh * scale
    pad = 26 * scale
    if step.image and Path(step.image).exists():
        art = Image.open(step.image).convert("RGB")
    else:
        art = Image.new("RGB", (w, h), theme.card)
    if step.callout:
        art = art.copy()
        d = ImageDraw.Draw(art)
        cx, cy, cw, ch = step.callout
        box = (cx * art.width, cy * art.height,
               (cx + cw) * art.width, (cy + ch) * art.height)
        d.rounded_rectangle(box, radius=max(6, art.width // 90),
                            outline=theme.callout, width=max(3, art.width // 320))
    inner = _fit(art, w - 2 * pad, h - 2 * pad, theme.card)
    canvas = Image.new("RGB", (w, h), theme.card)
    canvas.paste(inner, (pad, pad))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


def _wrap(draw, text, font, max_w) -> list[str]:
    if not text:
        return []
    # Binary-search the character width that fits, then wrap on words.
    approx = max(12, int(len(text) * max_w / max(1, draw.textlength(text, font=font))))
    for width in range(approx, 8, -2):
        lines = textwrap.wrap(text, width=width)
        if all(draw.textlength(l, font=font) <= max_w for l in lines):
            return lines
    return textwrap.wrap(text, width=20)


def chrome_image(manual: Manual, step: Step, theme: Theme, out: Path) -> Path:
    """The static layer: everything except the artwork, with the stage cut out."""
    W, H = theme.width, theme.height
    img = Image.new("RGBA", (W, H), theme.bg + (255,))
    d = ImageDraw.Draw(img)
    x, y, sw, sh = theme.stage

    # Card behind the stage, then punch the stage itself transparent.
    d.rounded_rectangle((x - 2, y - 2, x + sw + 2, y + sh + 2), radius=14,
                        fill=theme.card + (255,), outline=theme.rule + (255,), width=2)
    d.rectangle((x, y, x + sw, y + sh), fill=(0, 0, 0, 0))

    f_small = theme.font(26)
    f_num = theme.font(34, bold=True)
    f_title = theme.font(46, bold=True)
    f_body = theme.font(34)

    d.text((theme.margin, theme.header_y), manual.title.upper(),
           font=f_small, fill=theme.muted + (255,))
    counter = f"{step.index} / {len(manual.steps)}"
    d.text((W - theme.margin - d.textlength(counter, font=f_num), theme.header_y - 4),
           counter, font=f_num, fill=theme.accent + (255,))

    ty = theme.text_y
    title = step.title or f"Step {step.index}"
    d.text((theme.margin, ty), title, font=f_title, fill=theme.ink + (255,))
    ty += theme.title_leading

    body = step.body.strip() or step.narration
    max_w = W - 2 * theme.margin
    lines = _wrap(d, body, f_body, max_w)
    shown = lines[:theme.caption_lines]
    if len(lines) > len(shown) and shown:
        shown[-1] = shown[-1].rstrip(" ,;:") + "…"   # the player has the rest
    for line in shown:
        d.text((theme.margin, ty), line, font=f_body, fill=theme.muted + (255,))
        ty += theme.caption_leading

    # Progress: one segment per step, the current one filled.
    n = max(1, len(manual.steps))
    gap, bw = 6, (W - 2 * theme.margin - 6 * (n - 1)) / n
    for i in range(n):
        bx = theme.margin + i * (bw + gap)
        done = i < step.index
        d.rounded_rectangle((bx, theme.bar_y, bx + bw, theme.bar_y + 6), radius=3,
                            fill=(theme.accent if done else theme.rule) + (255,))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def card_image(manual: Manual, theme: Theme, out: Path, title: str,
               subtitle: str = "", lines: list[str] | None = None) -> Path:
    """A full-frame text card -- the opening title and the closing frame."""
    W, H = theme.width, theme.height
    img = Image.new("RGB", (W, H), theme.bg)
    d = ImageDraw.Draw(img)
    f_title = theme.font(88, bold=True)
    f_sub = theme.font(38)
    f_item = theme.font(32)

    y = 300 if lines else H // 2 - 90
    d.text((theme.margin, y), title, font=f_title, fill=theme.ink)
    y += 112
    if subtitle:
        d.text((theme.margin, y), subtitle, font=f_sub, fill=theme.muted)
        y += 70
    d.rounded_rectangle((theme.margin, y, theme.margin + 120, y + 6), radius=3,
                        fill=theme.accent)
    y += 44
    for line in (lines or [])[:8]:
        d.text((theme.margin, y), line, font=f_item, fill=theme.muted)
        y += 44
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out
