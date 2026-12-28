"""Render the assembly offline, the same way the viewer draws it.

Painter's algorithm over flat-shaded faces with hairline outlines -- the idiom
the manual itself is drawn in. Everything is a function of one time value `T`
(see `rig.model3d`): step 1 is T in [1, 2), and a contact-sheet cell for step 1
is the frame at the very end of that span.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rig.model3d import Assembly, _geometry, apply, malm_low_bed, pax_wardrobe, smooth  # noqa: E402

PAPER = (250, 250, 248)
FLOOR = (242, 240, 234)
INK = (21, 23, 26)
SIGNAL = (198, 81, 31)
MUTED = (110, 112, 117)
LIGHT = (-0.36, 0.86, 0.36)
_n = math.sqrt(sum(c * c for c in LIGHT))
LIGHT = tuple(c / _n for c in LIGHT)
END = 0.999            # "the end of step s" is T = s + END
AZ, EL = 2.4, 0.50     # the manual's own view: headboard back left, bed coming toward you


def _font(size, bold=False):
    for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold
              else "/System/Library/Fonts/Supplemental/Arial.ttf",
              "/System/Library/Fonts/HelveticaNeue.ttc"):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def extent(asm: Assembly, T: float):
    lo, hi = [1e9] * 3, [-1e9] * 3
    for part, m, t in asm.at_step(T):
        if part.kind == "tool":
            continue
        for v in _geometry(part)[0]:
            w = apply(m, v, t)
            for i in range(3):
                lo[i], hi[i] = min(lo[i], w[i]), max(hi[i], w[i])
    r = math.dist(lo, hi) / 2
    return [(lo[i] + hi[i]) / 2 for i in range(3)], max(200.0, r * 2.7)


def camera(asm: Assembly, T: float, _cache={}):
    """Framing as a function of T: each step is framed for how it ends, and the
    camera eases there over the first quarter of the step. Scrubbing back gives
    back exactly the same shot."""
    key = id(asm)
    if key not in _cache:
        _cache[key] = {s: extent(asm, min(asm.final_step, s + END))
                       for s in range(1, asm.final_step + 1)}
    targets = _cache[key]
    s = asm.chapter(T)
    prev = targets[max(1, s - 1)]
    k = smooth((T - s) / 0.25) if s > 1 else 1.0
    aim = [prev[0][i] + (targets[s][0][i] - prev[0][i]) * k for i in range(3)]
    return aim, prev[1] + (targets[s][1] - prev[1]) * k


def view_angles(asm: Assembly, T: float):
    """The camera angle as a function of T, as the viewer computes it: most steps use the
    model's view, a few are seen from elsewhere, and the camera turns there over the
    first quarter of the step."""
    def at(s):
        return asm.step_views.get(s, asm.view)
    s = asm.chapter(T)
    prev, cur = at(max(1, s - 1)), at(s)
    k = smooth((T - s) / 0.25) if s > 1 else 1.0
    turn = (cur[0] - prev[0] + math.pi) % (2 * math.pi) - math.pi
    return prev[0] + turn * k, prev[1] + (cur[1] - prev[1]) * k


SMALL = ("fastener", "tool")
TILE, SMALL_TILE, MOUNTED_TILE = 12.0, 1.0, 3.0


def _detail(part) -> bool:
    """Drawn after the boards, shown where the eye can see it. Hardware, tools, and
    anything lying flat on a board: sorted against that board's own tiles, a plate
    1.4 cm proud of it loses to the tile beside it whenever you look along the board."""
    return part.kind in SMALL or part.mounted


def _even(length: float, tile: float) -> list[float]:
    n = max(1, math.ceil(length / tile - 1e-9))
    return [i / n for i in range(n + 1)]


def _blocked(eye, point, m, t, half) -> bool:
    """Does the sight line from the eye to `point` pass through this box first?"""
    o = [sum(m[r][i] * (eye[r] - t[r]) for r in range(3)) for i in range(3)]
    dv = [sum(m[r][i] * (point[r] - eye[r]) for r in range(3)) for i in range(3)]
    t0, t1 = 0.0, 1.0
    for i in range(3):
        if abs(dv[i]) < 1e-12:
            if abs(o[i]) > half[i]:
                return False
            continue
        lo, hi = (-half[i] - o[i]) / dv[i], (half[i] - o[i]) / dv[i]
        if lo > hi:
            lo, hi = hi, lo
        t0, t1 = max(t0, lo), min(t1, hi)
        if t0 > t1:
            return False
    return t0 < 1 - 1e-4


def render(asm: Assembly, T: float, size=(1280, 760), az=None, el=None, tools=True,
           shot=None) -> Image.Image:
    """Painter's algorithm, done properly: the camera sits above the model and
    looks down, faces turned away from it are dropped, boards and steel are
    tiled and drawn back to front, and hardware is drawn last -- but only the
    bits of it with a clear line of sight to the eye. The half of a stud inside
    its board is hidden because the board is in the way, not because of the
    order things happened to be sorted in."""
    W, H = size
    if az is None or el is None:
        az, el = view_angles(asm, T)
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    # shot: where the viewer's Follow camera stands at this moment, as (aim, dist).
    # Without one the camera frames the whole step, which is the still shot the
    # build video uses.
    aim, dist = shot if shot else camera(asm, T)
    cx, cy = W / 2, H / 2 - 10
    focal = min(W, H) * 1.5
    ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)
    eye = (aim[0] + dist * ce * sa, aim[1] + dist * se, aim[2] - dist * ce * ca)

    def cam(p):
        x, y, z = p[0] - aim[0], p[1] - aim[1], p[2] - aim[2]
        x1, zc = x * ca + z * sa, -x * sa + z * ca
        return (x1, y * ce + zc * se, -y * se + zc * ce + dist)

    def proj(c):
        return (cx + c[0] * focal / c[2], cy - c[1] * focal / c[2])

    R = 260
    d.polygon([proj(cam(q)) for q in ((-R, 0, -R), (R, 0, -R), (R, 0, R), (-R, 0, R))],
              fill=FLOOR)

    scene = [(p, m, t, asm.alpha(p, T)) for p, m, t in asm.at_step(T)
             if tools or p.kind != "tool"]

    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for part, m, t, a in scene:
        # Only boards cast one: a shadow is a bounding box, and a diagonal strap's
        # bounding box is most of the bed.
        if part.kind != "panel":
            continue
        pts = [apply(m, v, t) for v in _geometry(part)[0]]
        lift = min(q[1] for q in pts)
        if lift > 46:
            continue
        x0, x1 = min(q[0] for q in pts), max(q[0] for q in pts)
        z0, z1 = min(q[2] for q in pts), max(q[2] for q in pts)
        k = int(max(30, 150 - int(lift * 2.6)) * a)
        sd.polygon([proj(cam(q)) for q in
                    ((x0, 0.2, z0), (x1, 0.2, z0), (x1, 0.2, z1), (x0, 0.2, z1))], fill=k)
    shade = shade.filter(ImageFilter.GaussianBlur(9))
    img.paste(Image.new("RGB", (W, H), (196, 193, 186)), (0, 0), shade)
    d = ImageDraw.Draw(img)

    def normal(pts):
        a, b, c = pts[0], pts[1], pts[2]
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        return [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                u[0] * v[1] - u[1] * v[0]]

    # Everything that can hide hardware, with its screen footprint for a quick reject.
    occluders = []
    for part, m, t, a in scene:
        if _detail(part) or part.shape != "box" or a < 0.5:
            continue
        vs = [cam(apply(m, v, t)) for v in _geometry(part)[0]]
        if any(q[2] <= 6 for q in vs):
            # Reaches behind the eye: its screen box is unknowable, so assume it covers
            # everything. Dropping it instead let hardware show through a board you
            # had zoomed in close to.
            box = (-1e9, 1e9, -1e9, 1e9)
        else:
            sp = [proj(q) for q in vs]
            box = (min(q[0] for q in sp), max(q[0] for q in sp),
                   min(q[1] for q in sp), max(q[1] for q in sp))
        occluders.append((m, t, [s / 2 for s in part.size], *box, min(q[2] for q in vs)))

    def visible(point) -> bool:
        c = cam(point)
        if c[2] <= 6:
            return False
        sx, sy = proj(c)
        for m, t, half, x0, x1, y0, y1, zmin in occluders:
            if x0 <= sx <= x1 and y0 <= sy <= y1 and zmin < c[2] and _blocked(eye, point, m, t, half):
                return False
        return True

    big, small = [], []
    for part, m, t, a in scene:
        if a <= 0:
            continue
        is_small = _detail(part)
        tile = SMALL_TILE if max(part.size) < 20 else MOUNTED_TILE
        verts, faces = _geometry(part)
        world = [apply(m, v, t) for v in verts]
        for f in faces:
            Wf = [world[i] for i in f]
            view = [cam(w) for w in Wf]
            # A face reaching behind the eye is kept and tiled; only the tiles behind
            # the eye are dropped. Dropping the whole face made a 2 m beam vanish
            # whenever the camera stood over it.
            crosses = any(q[2] <= 6 for q in view)
            c = [sum(q[i] for q in view) / len(view) for i in range(3)]
            n = normal(view)
            if n[0] * c[0] + n[1] * c[1] + n[2] * c[2] >= 0:
                continue                                   # turned away from the eye
            wn = normal(Wf)
            mm = math.sqrt(sum(x * x for x in wn)) or 1.0
            lam = max(0.0, sum(wn[i] * LIGHT[i] for i in range(3)) / mm)
            k = 0.06 + lam * 0.44
            fill = [255 * (b + (1 - b) * k) for b in part.color]
            # PIL has no per-polygon alpha: fade a new part in by mixing toward paper.
            fill = tuple(round(PAPER[i] + (fill[i] - PAPER[i]) * a) for i in range(3))
            line = tuple(round(PAPER[i] + (INK[i] - PAPER[i]) * a) for i in range(3))
            out = small if is_small else big
            if len(f) == 4:
                e1 = [Wf[1][i] - Wf[0][i] for i in range(3)]
                e2 = [Wf[3][i] - Wf[0][i] for i in range(3)]
                if is_small:
                    us = _even(math.sqrt(sum(x * x for x in e1)), tile)
                    vs = _even(math.sqrt(sum(x * x for x in e2)), tile)
                else:
                    us, vs = _cuts(Wf[0], e1, TILE), _cuts(Wf[0], e2, TILE)
                if len(us) * len(vs) > 4:
                    def P(u, v, Wf=Wf):
                        return [Wf[0][k] + u * (Wf[1][k] - Wf[0][k]) + v * (Wf[3][k] - Wf[0][k])
                                + u * v * (Wf[0][k] - Wf[1][k] + Wf[2][k] - Wf[3][k]) for k in range(3)]
                    nu, nv = len(us) - 1, len(vs) - 1
                    for i in range(nu):
                        for jj in range(nv):
                            ws = [P(us[i], vs[jj]), P(us[i + 1], vs[jj]),
                                  P(us[i + 1], vs[jj + 1]), P(us[i], vs[jj + 1])]
                            if is_small and not visible([sum(w[k] for w in ws) / 4 for k in range(3)]):
                                continue
                            cs = [cam(w) for w in ws]
                            if any(q[2] <= 6 for q in cs):
                                continue
                            out.append((sum(q[2] for q in cs) / 4, [proj(q) for q in cs], fill,
                                        line, (jj == 0, i == nu - 1, jj == nv - 1, i == 0)))
                    continue
            if crosses:
                continue
            if is_small and not visible([sum(w[k] for w in Wf) / len(Wf) for k in range(3)]):
                continue
            out.append((c[2], [proj(q) for q in view], fill, line, None))

    for group in (big, small):
        group.sort(key=lambda q: -q[0])
        for _, pts, fill, line, edges in group:
            if edges is None:
                d.polygon(pts, fill=fill, outline=line)
                continue
            d.polygon(pts, fill=fill)
            for k, on in enumerate(edges):
                if on:
                    d.line([pts[k], pts[(k + 1) % 4]], fill=line, width=1)
    return img


def _cuts(w0, e, tile):
    """Where to cut an edge: on world grid lines when it runs along a world axis,
    so faces lying against each other are cut in the same places; evenly otherwise."""
    a = max(range(3), key=lambda k: abs(e[k]))
    length = math.sqrt(sum(x * x for x in e))
    if any(k != a and abs(e[k]) > 1e-6 * max(1.0, length) for k in range(3)):
        n = max(1, math.ceil(length / tile))
        return [i / n for i in range(n + 1)]
    x0 = w0[a]
    lo, hi = min(x0, x0 + e[a]), max(x0, x0 + e[a])
    out, g = [0.0, 1.0], math.ceil(lo / tile + 1e-9) * tile
    while g < hi - 1e-6:
        out.append((g - x0) / e[a])
        g += tile
    return sorted(out)


def _components(asm: Assembly, T: float | None = None) -> int:
    """Components of the bed. Tools do not count, and a component built from several
    solids -- a bracket is a plate, a ledge and two tabs -- counts once."""
    import re
    parts = asm.parts if T is None else [p for p, _, _ in asm.at_step(T)]
    return len({re.sub(r"\s*\([^)]*\)$", "", p.name) for p in parts if p.kind != "tool"})


def label(asm: Assembly, s: int) -> str:
    return "DONE" if s == asm.final_step else str(s)


def sheet(asm: Assembly, out: Path, cols=4, cell=(620, 400)) -> Path:
    """One cell per step, each showing how that step ends."""
    n_cells = asm.final_step
    rows = math.ceil(n_cells / cols)
    cw, ch = cell
    pad = 34
    sh = Image.new("RGB", (cols * cw, rows * (ch + pad)), PAPER)
    d = ImageDraw.Draw(sh)
    f_lab = _font(15)
    for s in range(1, n_cells + 1):
        T = min(asm.final_step, s + END)
        x, y = ((s - 1) % cols) * cw, ((s - 1) // cols) * (ch + pad)
        sh.paste(render(asm, T, size=(cw, ch), tools=False), (x, y + pad))   # tools put away
        last = s == asm.final_step
        d.text((x + 14, y + 4), label(asm, s), font=_font(20 if last else 26, True),
               fill=SIGNAL)
        d.text((x + (74 if last else 58), y + 12),
               f"{_components(asm, T)} of {_components(asm)} components",
               font=f_lab, fill=MUTED)
    sh.save(out)
    return out


def caption(img: Image.Image, asm: Assembly, s: int, T: float) -> Image.Image:
    d = ImageDraw.Draw(img)
    W, H = img.size
    d.rectangle((0, H - 92, W, H), fill=PAPER)
    d.line((0, H - 92, W, H - 92), fill=(220, 218, 212))
    # A progress rule through the current step, so the clip reads as a clip.
    if s < asm.final_step:
        d.line((0, H - 92, int(W * (T - s)), H - 92), fill=SIGNAL, width=3)
    d.text((44, H - 74), label(asm, s), font=_font(40, True), fill=SIGNAL)
    f = _font(19)
    count = f"{_components(asm, T)} / {_components(asm)} components"
    limit = W - 150 - 44 - 32 - d.textlength(count, font=f)   # stop short of the counter
    words, line, y = asm.step_notes.get(s, "").split(), "", H - 76
    for w in words:
        trial = (line + " " + w).strip()
        if d.textlength(trial, font=f) > limit:
            d.text((150, y), line, font=f, fill=INK)
            y += 26
            line = w
        else:
            line = trial
    if line:
        d.text((150, y), line, font=f, fill=INK)
    t = f"{_components(asm, T)} / {_components(asm)} components"
    d.text((W - 44 - d.textlength(t, font=f), H - 76), t, font=f, fill=MUTED)
    return img


def build_video(asm: Assembly, out: Path, size=(1280, 760), fps=24,
                clip=3.0, hold=0.5, done_hold=2.0, tools=True) -> Path:
    """The whole build as one continuous shot: each step plays as a clip."""
    import subprocess

    W, H = size
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
           "-c:v", "libx264", "-profile:v", "main", "-preset", "medium",
           "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    times: list[float] = []
    for s in range(1, asm.final_step):
        n = round(asm.step_seconds.get(s, clip) * fps)
        times += [s + k / n for k in range(n)]
        times += [s + END] * round(hold * fps)
    times += [float(asm.final_step)] * round(done_hold * fps)

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for n, T in enumerate(times):
            img = render(asm, T, size=size, tools=tools)   # a still camera: the parts move, not the view
            caption(img, asm, asm.chapter(T), T)
            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show_tools = "--no-tools" not in sys.argv
    pax = "--pax" in sys.argv
    asm = pax_wardrobe() if pax else malm_low_bed()
    out = Path(args[0] if args else ("out/pax3d/sheet.png" if pax else "out/malm3d/sheet.png"))
    out.parent.mkdir(parents=True, exist_ok=True)
    print(build_video(asm, out, tools=show_tools) if out.suffix == ".mp4" else sheet(asm, out))
