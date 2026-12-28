"""Two more development fixtures: a written how-to, and a 'scanned' manual.

The scan fixture is rasterized from the vector sample and then degraded the way
a phone photo degrades one: rotated a degree and a half, noisy, JPEG-crushed,
unevenly lit. It is a proxy, not a substitute -- real paper has shadows, a
gutter curve and a thumb in the corner.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import cv2
import fitz
import numpy as np

HOWTO = """# Replacing a Bicycle Inner Tube

A flat is a twenty-minute job on the side of the road if you have the parts.

## What you need

- 1 replacement inner tube (check the valve type)
- 2 tyre levers
- 1 mini pump or CO2 inflator
- 1 patch kit

## Steps

### Step 1 — Take the wheel off

Shift onto the smallest sprocket, open the brake quick-release, then open the
wheel's quick-release or undo the through-axle. Lift the frame away from the
wheel rather than pulling the wheel out of the frame.

![Wheel removed from the frame](img/step1.png)

### Step 2 — Let the rest of the air out

Unscrew the valve lock ring and press the valve core until the tyre is
completely soft. A tyre with any pressure left in it will fight every lever.

![Deflating the tyre](img/step2.png)

### Step 3 — Lever one bead off

Hook a lever under the bead away from the valve, lever it over the rim, and
hook the lever onto a spoke. Slide the second lever around the rim until one
side of the tyre is free. Only one side — the other bead stays on.

![Levering the bead over the rim](img/step3.png)

### Step 4 — Find what caused it

Pull the tube out, then run two fingers around the inside of the tyre. This is
the step people skip and it is the reason the new tube goes flat as well. Work
all the way round, gently, feeling for the thorn or shard still in the casing.

![Checking the inside of the tyre](img/step4.png)

### Step 5 — Seat the new tube

Put just enough air in the new tube to give it shape. Push the valve through
the rim, then feed the tube into the tyre all the way round without twisting it.

![Feeding the new tube in](img/step5.png)

### Step 6 — Work the bead back on

Starting at the valve, push the bead back over the rim with your thumbs. Finish
the last stiff section by hand if you can — a lever here pinches the new tube
and you will be doing this again in five minutes.

![Refitting the bead](img/step6.png)

### Step 7 — Inflate and check the bead line

Inflate to a third of the pressure and look at the moulded line just above the
rim, all the way round on both sides. If it wanders, let the air out and reseat
that section. Then inflate fully and refit the wheel.

![Checking the bead line](img/step7.png)
"""


def main(root: Path, panels_dir: Path | None = None) -> None:
    # -- the written how-to, with the sample's panels standing in for photos --
    # Step pages only -- page 0 is the cover, and its title block makes a
    # confusing stand-in for a photo of a bicycle wheel.
    panels = sorted(p for p in (panels_dir or Path("out/flatpack/panels")).glob("p0*_s*.png")
                    if not p.name.startswith("p000_"))
    img_dir = root / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    for i in range(7):
        if panels:
            shutil.copyfile(panels[i % len(panels)], img_dir / f"step{i + 1}.png")
    (root / "repair-guide.md").write_text(HOWTO, encoding="utf-8")

    # -- the 'scanned' manual --
    scan_dir = root / "scanned"
    scan_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(root / "flatpack.pdf"))
    rng = np.random.default_rng(7)
    for pno in range(1, len(doc)):          # skip the cover
        pix = doc[pno].get_pixmap(dpi=170, alpha=False)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
        img = cv2.cvtColor(img[:, :, :3], cv2.COLOR_RGB2BGR).astype(np.float32)

        h, w = img.shape[:2]
        # uneven lighting: a soft diagonal gradient, like a page lit from one side
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        img *= (0.80 + 0.22 * (xx / w) + 0.06 * (1 - yy / h))[:, :, None]
        img += rng.normal(0, 4.5, img.shape).astype(np.float32)

        angle = float(rng.uniform(-1.8, 1.8))
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        img = cv2.warpAffine(np.clip(img, 0, 255).astype(np.uint8), m, (w, h),
                             flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT,
                             borderValue=(246, 244, 240))
        dest = scan_dir / f"page{pno + 1:02d}.jpg"
        cv2.imwrite(str(dest), img, [cv2.IMWRITE_JPEG_QUALITY, 72])
        print(f"{dest}  rotated {angle:+.2f}°")
    doc.close()


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "samples"),
         Path(sys.argv[2]) if len(sys.argv) > 2 else None)
