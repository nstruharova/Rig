"""Generate a synthetic flat-pack manual PDF for development.

SYNTHETIC. Real manuals will break things this file does not -- see the note in
README about testing against a real sample. This exists so the pipeline has
something to run on, not to prove it works.
"""
import sys
from pathlib import Path

import fitz

W, H = 595, 842  # A4 points
INK = (0.1, 0.1, 0.12)
GREY = (0.55, 0.55, 0.58)


def board(p, r, label=None, holes=0):
    """An isometric-ish board: a parallelogram with a depth edge."""
    d = min(r.width, r.height) * 0.22
    top = [(r.x0, r.y0 + d), (r.x0 + d, r.y0), (r.x1, r.y0), (r.x1 - d, r.y0 + d)]
    p.draw_polyline(top + [top[0]], color=INK, width=1.4)
    p.draw_rect(fitz.Rect(r.x0, r.y0 + d, r.x1 - d, r.y1), color=INK, width=1.4)
    p.draw_line(fitz.Point(r.x1, r.y0), fitz.Point(r.x1, r.y1 - d), color=INK, width=1.4)
    p.draw_line(fitz.Point(r.x1 - d, r.y1), fitz.Point(r.x1, r.y1 - d), color=INK, width=1.4)
    for i in range(holes):
        cx = r.x0 + (i + 1) * (r.width - d) / (holes + 1)
        cy = r.y1 - 10
        p.draw_circle(fitz.Point(cx, cy), 3, color=INK, width=1.1)
    if label:
        p.insert_text((r.x0 + 4, r.y1 + 12), label, fontsize=9, color=GREY, fontname="helv")


def dowel(p, x, y, ln=34):
    p.draw_rect(fitz.Rect(x, y - 3, x + ln, y + 3), color=INK, width=1.2)
    p.draw_circle(fitz.Point(x, y), 3, color=INK, width=1.2)


def bolt(p, x, y, ln=30):
    p.draw_rect(fitz.Rect(x, y - 4, x + 9, y + 4), color=INK, width=1.2)
    p.draw_rect(fitz.Rect(x + 9, y - 2, x + ln, y + 2), color=INK, width=1.2)
    for i in range(4):
        gx = x + 14 + i * 4
        p.draw_line(fitz.Point(gx, y - 2), fitz.Point(gx, y + 2), color=INK, width=0.8)


def arrow(p, a, b):
    a, b = fitz.Point(*a), fitz.Point(*b)
    p.draw_line(a, b, color=INK, width=1.6)
    dx, dy = b.x - a.x, b.y - a.y
    n = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / n, dy / n
    for s in (1, -1):
        p.draw_line(b, fitz.Point(b.x - 9 * ux - s * 5 * uy, b.y - 9 * uy + s * 5 * ux),
                    color=INK, width=1.6)


def badge(p, x, y, n):
    p.draw_circle(fitz.Point(x, y), 13, color=INK, width=1.6)
    p.insert_text((x - (5 if n < 10 else 9), y + 5), str(n), fontsize=15,
                  color=INK, fontname="hebo")


def panel(p, rect, n, kind):
    """Draw one numbered step panel.

    The badge sits tight against the artwork and every kind fills roughly the
    same area -- that is how real manuals lay panels out, and a fixture that
    does otherwise tests a page nobody prints.
    """
    badge(p, rect.x0 + 16, rect.y0 + 16, n)
    inner = fitz.Rect(rect.x0 + 38, rect.y0 + 6, rect.x1 - 20, rect.y1 - 16)
    cx, cy = (inner.x0 + inner.x1) / 2, (inner.y0 + inner.y1) / 2
    bw, bh = inner.width, inner.height
    if kind == "dowels":
        board(p, fitz.Rect(inner.x0, inner.y0 + bh * 0.08,
                           inner.x0 + bw * 0.42, inner.y1 - bh * 0.08), "A", holes=3)
        for i in range(3):
            dowel(p, inner.x0 + bw * 0.78, cy - 30 + i * 30, ln=bw * 0.16)
        arrow(p, (inner.x0 + bw * 0.76, cy), (inner.x0 + bw * 0.46, cy))
    elif kind == "join":
        board(p, fitz.Rect(inner.x0, inner.y0 + bh * 0.05,
                           inner.x0 + bw * 0.34, inner.y1 - bh * 0.05), "A")
        board(p, fitz.Rect(inner.x0 + bw * 0.54, inner.y0 + bh * 0.05,
                           inner.x0 + bw * 0.88, inner.y1 - bh * 0.05), "B")
        arrow(p, (inner.x0 + bw * 0.52, cy), (inner.x0 + bw * 0.38, cy))
    elif kind == "bolts":
        board(p, fitz.Rect(inner.x0, inner.y0 + bh * 0.12,
                           inner.x0 + bw * 0.5, inner.y1 - bh * 0.12), "C", holes=4)
        for i in range(2):
            bolt(p, inner.x0 + bw * 0.8, cy - 20 + i * 40, ln=bw * 0.14)
        arrow(p, (inner.x0 + bw * 0.78, cy), (inner.x0 + bw * 0.54, cy))
    elif kind == "flip":
        board(p, fitz.Rect(inner.x0 + bw * 0.04, inner.y0 + bh * 0.1,
                           inner.x0 + bw * 0.46, inner.y1 - bh * 0.12), "D")
        arrow(p, (inner.x0 + bw * 0.56, inner.y1 - bh * 0.15),
                 (inner.x0 + bw * 0.56, inner.y0 + bh * 0.12))
        p.draw_circle(fitz.Point(inner.x0 + bw * 0.78, cy), 18, color=INK, width=1.4)
        p.insert_text((inner.x0 + bw * 0.78 - 10, cy + 5), "2x",
                      fontsize=12, fontname="helv", color=INK)


def main(out: Path) -> Path:
    doc = fitz.open()
    p = doc.new_page(width=W, height=H)
    p.insert_text((56, 110), "HOLMSVIK", fontsize=34, fontname="hebo", color=INK)
    p.insert_text((56, 138), "Shelf unit, 80 x 180 cm", fontsize=13, fontname="helv", color=GREY)
    p.insert_text((56, 200), "Parts", fontsize=15, fontname="hebo", color=INK)
    parts = [("A  Side panel", 2), ("B  Top panel", 1), ("C  Shelf", 3),
             ("D  Back board", 1), ("E  Wooden dowel 8 mm", 12), ("F  Cam bolt 15 mm", 8)]
    y = 226
    for name, qty in parts:
        p.insert_text((56, y), name, fontsize=11, fontname="helv", color=INK)
        p.insert_text((300, y), f"x{qty}", fontsize=11, fontname="hebo", color=INK)
        y += 22
    p.insert_text((56, y + 30), "You will need a screwdriver and a second person.",
                  fontsize=11, fontname="helv", color=GREY)

    kinds = ["dowels", "join", "bolts", "flip", "dowels", "join", "bolts", "join"]
    n = 1
    for pg in range(4):
        p = doc.new_page(width=W, height=H)
        for row in range(2):
            r = fitz.Rect(50, 80 + row * 350, W - 50, 80 + row * 350 + 300)
            panel(p, r, n, kinds[(n - 1) % len(kinds)])
            n += 1
        p.insert_text((W - 70, H - 40), f"{pg + 2}", fontsize=10, fontname="helv", color=GREY)

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    doc.close()
    return out


if __name__ == "__main__":
    print(main(Path(sys.argv[1] if len(sys.argv) > 1 else "samples/flatpack.pdf")))
