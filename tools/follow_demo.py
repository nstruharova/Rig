"""Render the viewer's Follow camera to a video, offline.

The viewer decides its own shots in JavaScript, so this asks that same code --
run in node, the way the tests do -- where the camera stands for each piece of
work, then renders those shots with the Python renderer. The two agree because
there is only one implementation of the rule.

    .venv/bin/python tools/follow_demo.py out/demo.mp4 --steps 4 [--pax]

Each shot is held dead still while its fastening goes in; between shots the
build waits and the camera travels in a straight line, exactly as the viewer
does it.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rig.model3d import malm_low_bed, pax_wardrobe            # noqa: E402
from rig.render import viewer3d                               # noqa: E402
from tools.render3d import caption, render, view_angles       # noqa: E402

LEAD = 0.5            # a beat on the first and last shot


def glide_seconds(a, b) -> float:
    """How long the camera takes to travel, matching the viewer's own startPause:
    clamp(150 + 1.6 * centimetres, 170, 900) milliseconds."""
    d = math.dist(a, b)
    return min(900.0, max(170.0, 150 + d * 1.6)) / 1000


def shots_for(asm, steps: list[int]) -> list[dict]:
    """Ask the viewer's own JavaScript for the shots of these steps."""
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    views = {str(s): dict(zip(("az", "el"), view_angles(asm, s + 0.5))) for s in steps}
    harness = ("\nconst VIEWS = %s, STEPS = %s, out = [];\n"
               "for (const s of STEPS) for (const shot of focusShots(s, VIEWS[s], 1e9).shots)\n"
               "  out.push({t0: shot.t0, t1: shot.t1, aim: shot.aim, dist: shot.dist,\n"
               "            az: shot.view.az, el: shot.view.el,\n"
               "            parts: shot.parts.map(p => p.name)});\n"
               "console.log(JSON.stringify(out));" % (json.dumps(views), json.dumps(steps)))
    script = Path(".follow_demo.js")
    script.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + block + harness)
    try:
        r = subprocess.run(["node", str(script)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("node failed:\n" + r.stderr)
        return json.loads(r.stdout)
    finally:
        script.unlink(missing_ok=True)


def eye_of(aim, dist, az, el):
    ce, se = math.cos(el), math.sin(el)
    return (aim[0] + dist * ce * math.sin(az), aim[1] + dist * se, aim[2] - dist * ce * math.cos(az))


def stand_of(eye, aim):
    """The inverse: where the camera stands, as the renderer wants it."""
    dx, dy, dz = (eye[i] - aim[i] for i in range(3))
    dist = math.hypot(dx, dy, dz) or 1e-6
    el = math.asin(max(-1.0, min(1.0, dy / dist)))
    return aim, dist, math.atan2(dx, -dz), el


def smooth(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def frames(asm, shots: list[dict], fps: int):
    """(T, aim, dist, az, el) per frame: shots held still, glides in between."""
    out = []
    for i, shot in enumerate(shots):
        secs = asm.step_seconds.get(int(shot["t0"]), 3.2)
        span = max(1, round((shot["t1"] - shot["t0"]) * secs * fps))
        lead = round(LEAD * fps) if i == 0 else 0
        for k in range(-lead, span):
            T = shot["t0"] + max(0, k) / span * (shot["t1"] - shot["t0"])
            out.append((T, shot["aim"], shot["dist"], shot["az"], shot["el"]))
        nxt = shots[i + 1] if i + 1 < len(shots) else None
        if nxt is None:
            out += [(shot["t1"], shot["aim"], shot["dist"], shot["az"], shot["el"])] * round(LEAD * fps)
            continue
        a = eye_of(shot["aim"], shot["dist"], shot["az"], shot["el"])
        b = eye_of(nxt["aim"], nxt["dist"], nxt["az"], nxt["el"])
        n = max(1, round(glide_seconds(a, b) * fps))
        for k in range(n):                           # the build waits here
            u = smooth((k + 1) / n)
            eye = [a[j] + (b[j] - a[j]) * u for j in range(3)]
            aim = [shot["aim"][j] + (nxt["aim"][j] - shot["aim"][j]) * u for j in range(3)]
            aim, dist, az, el = stand_of(eye, aim)
            out.append((shot["t1"], aim, dist, az, el))
    return out


def build(asm, out: Path, steps: list[int], size=(900, 620), fps=24, label=True) -> Path:
    shots = shots_for(asm, steps)
    plan = frames(asm, shots, fps)
    print(f"{len(shots)} shots, {len(plan)} frames, {len(plan) / fps:.1f}s")
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for T, aim, dist, az, el in plan:
            img = render(asm, T, size=size, az=az, el=el, shot=(tuple(aim), dist))
            if label:
                caption(img, asm, asm.chapter(T), T)
            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    pax = "--pax" in sys.argv
    steps = [int(x) for a in sys.argv if a.startswith("--steps=") for x in a.split("=")[1].split(",")]
    if "--steps" in sys.argv:
        steps = [int(x) for x in sys.argv[sys.argv.index("--steps") + 1].split(",")]
    asm = pax_wardrobe() if pax else malm_low_bed()
    out = Path(args[0] if args else "out/follow-demo.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    print(build(asm, out, steps or [4]))
