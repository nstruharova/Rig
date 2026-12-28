"""Crop each step's drawing out of the PAX manual, and export the finished frame.

Writes `steps/stepNN.png` and `steps.json` (what the viewer's side panel shows for
each step), plus `pax.gltf` and `pax.obj`. The crop boxes are read off the pages by
eye: (page, top, bottom) as fractions of the page height.

    .venv/bin/python tools/pax_shots.py path/to/pax.pdf out/pax3d
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rig.model3d import pax_wardrobe  # noqa: E402

# The standing route: steps 1-10 on pages 8-13, then 11-24 on pages 20-28.
CROPS = {
    1: (8, 0.225, 0.91), 2: (9, 0.04, 0.47), 3: (9, 0.48, 0.935), 4: (10, 0.04, 0.72),
    5: (11, 0.04, 0.43), 6: (11, 0.50, 0.91), 7: (12, 0.04, 0.24), 8: (12, 0.27, 0.58),
    9: (12, 0.60, 0.95), 10: (13, 0.04, 0.93), 11: (20, 0.04, 0.83), 12: (21, 0.04, 0.47),
    13: (21, 0.50, 0.91), 14: (22, 0.04, 0.47), 15: (22, 0.50, 0.92), 16: (23, 0.04, 0.47),
    17: (23, 0.50, 0.91), 18: (24, 0.04, 0.77), 19: (25, 0.04, 0.47), 20: (25, 0.50, 0.92),
    21: (26, 0.04, 0.78), 22: (27, 0.04, 0.47), 23: (27, 0.50, 0.915), 24: (28, 0.04, 0.60),
}
LONGEST = 720          # pixels along the crop's longer side


def main(pdf: Path, out: Path) -> Path:
    doc = fitz.open(pdf)
    (out / "steps").mkdir(parents=True, exist_ok=True)
    shots = []
    for step, (page, top, bottom) in CROPS.items():
        p = doc[page - 1]
        r = p.rect
        clip = fitz.Rect(r.width * 0.05, r.height * top, r.width * 0.95, r.height * bottom)
        zoom = LONGEST / max(clip.width, clip.height)
        pix = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        name = f"steps/step{step:02d}.png"
        pix.save(out / name)
        shots.append({"step": step, "file": name, "w": pix.width, "h": pix.height, "page": page})
    (out / "steps.json").write_text(json.dumps(shots, indent=1))
    asm = pax_wardrobe()
    asm.to_gltf(out / "pax.gltf")
    asm.to_obj(out / "pax.obj")
    return out / "steps.json"


if __name__ == "__main__":
    print(main(Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else "out/pax3d")))
