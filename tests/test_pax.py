"""PAX, the second manual: its own checks, and the viewer parity every model needs."""
import json
import math
import re
import shutil
import subprocess

import pytest

from rig.model3d import _geometry, pax_wardrobe
from rig.render import viewer3d

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
END = 25.0


@pytest.fixture(scope="module")
def asm():
    return pax_wardrobe()


def _base(name):
    return re.sub(r"\s*\([^)]*\)$", "", name)


def _by(a, name):
    return next(p for p in a.parts if p.name == name)


def _box(a, p, T):
    vs = a.world_verts(p, T)
    return [min(v[i] for v in vs) for i in range(3)], [max(v[i] for v in vs) for i in range(3)]


def test_every_part_in_the_hardware_list_is_there(asm):
    names = {}
    for p in asm.parts:
        if p.art and p.kind != "tool":
            names.setdefault(p.art, set()).add(_base(p.name))
    assert {art: len(n) for art, n in names.items()} == {
        "112996": 12, "124593": 50, "113434": 12, "101375": 16, "100347": 4, "115345": 4, "123773": 2, "115753": 2, "103693": 2, "110618": 2,
        "110617": 2, "100751": 2}
    assert all(p.kind == "tool" for p in asm.parts if p.art == "105494")
    assert {p.name for p in asm.parts if p.kind == "panel"} == {
        "Side panel, left", "Side panel, right", "Top panel", "Bottom panel",
        "Plinth, front", "Plinth, back", "Back panel, left half", "Back panel, right half"}


def test_every_step_is_described_and_moves_something(asm):
    assert set(asm.step_notes) == set(range(1, 26))
    for s in range(1, 25):
        moved = False
        for p in asm.parts:
            if p.kind == "tool" or p.appears > s + 0.999:
                continue
            # sampled through the step: a leg turned one whole turn ends where it started
            (m0, t0) = asm.pose(p, s + 0.001)
            for f in (0.2, 0.4, 0.6, 0.8, 0.999):
                m1, t1 = asm.pose(p, s + f)
                if math.dist(t0, t1) > 1e-6 or any(abs(m0[i][k] - m1[i][k]) > 1e-6
                                                    for i in range(3) for k in range(3)):
                    moved = True
                    break
            if moved:
                break
        # Step 10 only measures the room: the tape measure is its one moving thing.
        assert moved == (s != 10), f"step {s}"
    tape = _by(asm, "Tape measure")
    assert asm.alpha(tape, 10.5) == 1 and asm.alpha(tape, 11.0) == 0


def test_cam_bolts_three_at_each_end_and_a_lock_for_each(asm):
    bolts = [p for p in asm.parts if p.art == "112996"]
    by_end = {}
    for b in bolts:                          # "Cam bolt, left top front"
        side, end, _ = b.name.split(", ")[1].split()
        by_end.setdefault((side, end), []).append(b)
    assert {k: len(v) for k, v in by_end.items()} == {(s, e): 3 for s in ("left", "right") for e in ("top", "bottom")}
    assert [b.first_step for b in bolts].count(2) == 4
    locks = {p.first_step: 0 for p in asm.parts if p.art == "113434"}
    for p in asm.parts:
        if p.art == "113434":
            locks[p.first_step] += 1
    assert locks == {13: 3, 16: 6, 17: 3}
    # A lock sits within reach of a bolt head once the frame is closed.
    for lock in (p for p in asm.parts if p.art == "113434"):
        _, at = asm.pose(lock, END)
        nearest = min(math.dist(at, asm.pose(b, END)[1]) for b in bolts)
        assert nearest < 4.0, lock.name


def test_side_panels_lie_flat_then_stand(asm):
    left, right = _by(asm, "Side panel, left"), _by(asm, "Side panel, right")
    for T in (1.0, 5.5, 10.99):
        for p in (left, right):
            lo, hi = _box(asm, p, T)
            assert hi[1] - lo[1] < 2.0, f"{p.name} not flat at {T}"
    assert _box(asm, left, 11.999)[1][1] > 200 and _box(asm, right, 12.999)[1][1] < 2.0
    assert _box(asm, right, 13.999)[1][1] > 200
    for p, x in ((left, 49.1), (right, -49.1)):     # from the front, the left panel is on your left
        _, at = asm.pose(p, END)
        assert abs(at[0] - x) < 1e-6 and abs(at[2]) < 1e-6


def test_the_frame_closes_square(asm):
    lo, hi = [1e9] * 3, [-1e9] * 3
    for p in asm.parts:
        if p.kind == "panel":
            a, b = _box(asm, p, END)
            lo, hi = [min(lo[i], a[i]) for i in range(3)], [max(hi[i], b[i]) for i in range(3)]
    assert abs(hi[0] - lo[0] - 100) < 0.01 and abs(hi[1] - 201) < 0.01 and abs(lo[1]) < 0.01
    assert abs(hi[2] - lo[2] - 58.3) < 0.01
    bottom = _box(asm, _by(asm, "Bottom panel"), END)
    plinth = _box(asm, _by(asm, "Plinth, front"), END)
    assert abs(bottom[0][1] - plinth[1][1]) < 1e-6, "the bottom panel does not rest on the plinths"
    for side in ("left", "right"):
        foot = _box(asm, _by(asm, f"Leg foot, {side}"), END)
        assert abs(foot[0][1]) < 1e-6, f"the {side} foot does not reach the floor"
        assert foot[0][2] > plinth[1][2], f"the {side} leg is behind the front plinth"


def _obb(a, p, T):
    m, t = a.pose(p, T)
    return t, [tuple(m[r][c] for r in range(3)) for c in range(3)], [s / 2 for s in p.size]


def _penetration(A, B):
    """Separating-axis test for two boxes: how far they overlap (0 if they do not)."""
    (ca, ua, ea), (cb, ub, eb) = A, B
    d = [cb[i] - ca[i] for i in range(3)]
    dot = lambda x, y: sum(x[i] * y[i] for i in range(3))
    cross = lambda x, y: (x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0])
    deepest = math.inf
    for L in ua + ub + [cross(x, y) for x in ua for y in ub]:
        n = math.sqrt(dot(L, L))
        if n < 1e-6:
            continue
        L = [c / n for c in L]
        ra = sum(ea[i] * abs(dot(ua[i], L)) for i in range(3))
        rb = sum(eb[i] * abs(dot(ub[i], L)) for i in range(3))
        pen = ra + rb - abs(dot(d, L))
        if pen <= 0.05:
            return 0.0
        deepest = min(deepest, pen)
    return deepest


def test_no_board_ever_passes_through_another(asm):
    """The floor is laid out, and each board's path chosen, so that nothing goes
    through anything on its way into place -- checked along the whole build."""
    boards = [p for p in asm.parts if p.kind == "panel"]
    for i in range(2401):
        T = 1 + 24 * i / 2400
        here = [p for p in boards if T >= p.appears - 1e-9]
        boxes = [(p, _obb(asm, p, T)) for p in here]
        for k, (pa, A) in enumerate(boxes):
            for pb, B in boxes[k + 1:]:
                pen = _penetration(A, B)
                assert pen == 0.0, f"{pa.name} goes {pen:.2f} cm into {pb.name} at T={T:.3f}"


def test_nothing_goes_through_the_floor(asm):
    watched = [p for p in asm.parts if p.kind in ("panel", "steel") or p.name.startswith("Leg")]
    for i in range(1201):
        T = 1 + 24 * i / 1200
        for p in watched:
            if T >= p.appears - 1e-9:
                low = min(v[1] for v in asm.world_verts(p, T))
                assert low > -0.5, f"{p.name} is {low:.2f} below the floor at T={T:.3f}"


def test_boards_move_smoothly(asm):
    for p in (q for q in asm.parts if q.kind == "panel" or q.name.startswith("Leg")):
        prev = None
        for i in range(6001):
            _, t = asm.pose(p, 1 + 24 * i / 6000)
            assert prev is None or math.dist(prev, t) < 6, f"{p.name} jumps"
            prev = t


def test_hardware_rides_with_its_board(asm):
    for child, parent, span in (("Cam bolt, left top front", "Side panel, left", (11.0, 11.3)),
                                ("Wall bracket, right", "Side panel, right", (13.55, 15.8)),
                                ("Leg foot, left", "Bottom panel", (11.3, 12.9))):
        c, b = _by(asm, child), _by(asm, parent)
        d = {round(math.dist(asm.pose(c, T)[1], asm.pose(b, T)[1]), 6)
             for T in [span[0] + (span[1] - span[0]) * k / 10 for k in range(11)]}
        assert len(d) == 1, f"{child} drifts off {parent}: {d}"


def test_tools_one_of_a_kind_at_a_time_and_where_the_drawings_use_them(asm):
    tools = [p for p in asm.parts if p.kind == "tool"]
    kinds = {"driver": [], "hammer": [], "guide": []}
    for tl in tools:
        if tl.shape in ("driver", "hammer"):
            kinds[tl.shape].append(tl)
        elif tl.art == "105494":
            kinds["guide"].append(tl)
    assert len(kinds["hammer"]) == 2 + 50 and len(kinds["guide"]) == 50
    # bracket screws 4, two cam bolts, 12 cam locks, legs levelled, wall screws twice
    assert len(kinds["driver"]) == 4 + 2 + 12 + 2 + 4
    for i in range(6001):
        T = 1 + 24 * i / 6000
        for kind, group in kinds.items():
            assert sum(asm.alpha(tl, T) == 1.0 for tl in group) <= 1, f"two {kind}s at T={T:.4f}"
    assert not any(p.kind == "tool" for p, _, _ in asm.at_step(END))
    hand = [p.name for p in asm.parts if p.art == "112996" and p.first_step == 2]
    driven = {tl.parent for tl in kinds["driver"]}
    assert sum(n in driven for n in hand) == 2, "step 2: two by screwdriver, two by hand"


def test_the_back_is_nailed_from_behind(asm):
    import tools.render3d as R
    for s in (18, 19, 20):
        az, el = R.view_angles(asm, s + 0.5)
        assert -math.cos(az) < 0, f"step {s} is not seen from behind"
    az, _ = R.view_angles(asm, 21.5)
    assert -math.cos(az) > 0, "step 21 should come back round to the front"
    # Seen from the front (looking toward -z, so +x is on your left), left is left.
    import math as _m
    az, el = R.view_angles(asm, 5.5)
    right_on_screen = (_m.cos(az), 0.0, _m.sin(az))          # world direction of screen-right
    left_x = asm.pose(_by(asm, "Side panel, left"), END)[1][0]
    assert left_x * right_on_screen[0] < 0, "the left side panel shows on the right"
    for nail in (p for p in asm.parts if p.art == "124593"):
        lo, hi = _box(asm, nail, END)
        assert lo[2] < -29.0 < hi[2], f"{nail.name} does not go through the back into the frame"


def test_the_scene_only_grows(asm):
    counts = [sum(p.kind != "tool" for p, _, _ in asm.at_step(s + 0.999)) for s in range(1, 25)]
    assert counts == sorted(counts)


def _block():
    return re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                     viewer3d.JS_PATH.read_text(), flags=re.S).group(1)


@needs_node
def test_script_poses_match_the_python_model(asm, tmp_path):
    times = [1.0, 1.5, 6.8, 7.5, 8.3, 11.1, 11.4, 11.8, 12.5, 13.7, 14.4, 15.3, 16.5, 19.4, 20.6,
             21.3, 22.5, 23.2, 23.8, 24.5, 25.0]
    cases = [[p.name, T] for p in asm.parts for T in times]
    harness = ("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() +
               "\nconst CASES = " + json.dumps(cases) + ";\n"
               "console.log(JSON.stringify(CASES.map(([n, T]) => {"
               " const p = BY_NAME[n], r = pose(p, T);"
               " return {m: r.m, t: r.t, a: alphaOf(p, T), s: inScene(p, T)}; })));")
    f = tmp_path / "harness.js"
    f.write_text(harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    by = {p.name: p for p in asm.parts}
    for (name, T), js in zip(cases, json.loads(r.stdout)):
        m, t = asm.pose(by[name], T)
        assert max(abs(js["t"][i] - t[i]) for i in range(3)) < 1e-6, (name, T)
        assert max(abs(js["m"][i][k] - m[i][k]) for i in range(3) for k in range(3)) < 1e-6, (name, T)
        assert abs(js["a"] - asm.alpha(by[name], T)) < 1e-9, (name, T)


@needs_node
def test_script_geometry_matches_the_python_model(asm, tmp_path):
    picks = {}
    for p in asm.parts:
        picks.setdefault((p.shape, p.axis, p.drive, tuple(p.size)), p)
    names = [p.name for p in picks.values()]
    f = tmp_path / "geo.js"
    f.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() +
                 "\nconsole.log(JSON.stringify(" + json.dumps(names) + ".map(n => geometry(BY_NAME[n]))));")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for name, js in zip(names, json.loads(r.stdout)):
        verts, faces = _geometry(_by(asm, name))
        assert js["faces"] == [list(fc) for fc in faces], name
        for jv, pv in zip(js["verts"], verts):
            assert max(abs(jv[i] - pv[i]) for i in range(3)) < 1e-9, name
    assert "hammer" in {k[0] for k in picks}


def test_the_page_builds_for_pax(asm, tmp_path):
    shots = [{"step": s, "file": f"steps/step{s:02d}.png", "w": 700, "h": 500, "page": 8}
             for s in range(1, 25)]
    page = viewer3d.write(asm, tmp_path, shots, page="pax").read_bytes()
    assert all(b < 128 for b in page)
    html = page.decode("ascii")
    assert "<title>PAX Assembly Model</title>" in html and "24 steps" in html
    assert "__" not in re.sub(r"<script>.*?</script>", "", html, flags=re.S)


@needs_node
def test_follow_mode_frames_the_nails_and_cam_locks(asm, tmp_path):
    """The PAX work is small and far apart: a nail in the back panel, a cam lock in the
    top panel. Follow has to put each of them on screen, from that step's own angle."""
    import tools.render3d as R
    cases = []
    for name, step in (("Nail, left half 7", 19), ("Cam lock, top left middle", 16),
                       ("Cover cap, right top", 24), ("Leg bolt, left", 8)):
        p = _by(asm, name)
        w0, w1 = p.win(step)
        T = step + (w0 + w1) / 2
        az, el = R.view_angles(asm, T)
        cases.append([name, T, az, el])
    harness = ("\nconst CX = 400, CY = 300, FOCAL = 900, FB = {aim: [0, 100, 0], dist: 520}, cache = {};\n"
               "const CASES = " + json.dumps(cases) + ";\n"
               "console.log(JSON.stringify(CASES.map(([name, T, az, el]) => {\n"
               "  const shot = followed(T, () => FB, cache, {az, el}), {t} = pose(BY_NAME[name], T);\n"
               "  const ang = shot.view || {az, el};\n"
               "  const v = toView(t, shot.aim, shot.dist, camBasis(ang.az, ang.el));\n"
               "  return {name, dist: shot.dist, z: v[2],\n"
               "          screen: [CX + v[0] * FOCAL / v[2], CY - v[1] * FOCAL / v[2]]};\n"
               "})));")
    f = tmp_path / "paxfollow.js"
    f.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for c in json.loads(r.stdout):
        assert c["z"] > 0, c
        assert 0 < c["screen"][0] < 800 and 0 < c["screen"][1] < 600, c
        # Closer than the whole frame -- except the cover caps, which go in at the same
        # time at opposite ends, so one shot has to hold both.
        limit = 520 if c["name"].startswith("Cover cap") else 0.7 * 520
        assert c["dist"] < limit, c


@needs_node
def test_follow_holds_its_shot_and_shows_both_pieces_joining(asm, tmp_path):
    """Across PAX's long nailing steps the camera must stay in close, and when the
    right side panel is pushed onto the frame both panels have to be fully in view."""
    import tools.render3d as R
    az15, el15 = R.view_angles(asm, 15.999)
    harness = ("\nconst CX = 400, CY = 300, FOCAL = 900, FB = {aim: [0, 100, 0], dist: 520}, cache = {};\n"
               "const out = {wide: {}, joined: []};\n"
               "for (const s of [1, 16, 19, 20]) {\n"   # steps whose fastenings go in one at a time
               "  let worst = 0;\n"   # sampled past the ease out of the previous step's shot
               "  for (let i = 0; i <= 400; i++) worst = Math.max(worst, followed(s + 0.25 + 0.74 * i / 400, () => FB, cache).dist);\n"
               "  out.wide[s] = worst;\n"
               "}\n"
               "const T = 15.999, shot = followed(T, () => FB, cache), b = camBasis(" + repr(az15) + ", " + repr(el15) + ");\n"
               "for (const name of ['Side panel, left', 'Side panel, right', 'Top panel']) {\n"
               "  const p = BY_NAME[name], {m, t} = pose(p, T);\n"
               "  let inside = true, behind = false;\n"
               "  for (const v of (p.geo || (p.geo = geometry(p))).verts) {\n"
               "    const c = toView(apply(m, v, t), shot.aim, shot.dist, b);\n"
               "    if (c[2] <= 1) { behind = true; continue; }\n"
               "    const sx = CX + c[0] * FOCAL / c[2], sy = CY - c[1] * FOCAL / c[2];\n"
               "    if (sx < 0 || sx > 800 || sy < 0 || sy > 600) inside = false;\n"
               "  }\n"
               "  out.joined.push({name, inside, behind, dist: shot.dist});\n"
               "}\n"
               "console.log(JSON.stringify(out));")
    f = tmp_path / "paxshots.js"
    f.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    for step, worst in got["wide"].items():
        assert worst < 0.6 * 520, f"step {step} pulls out to {worst:.0f}"
    for c in got["joined"]:
        assert c["inside"] and not c["behind"], c


@needs_node
def test_follow_can_see_every_piece_of_work(asm, tmp_path):
    """PAX is a box: nails go in from behind it, the wall fittings sit in its top back
    corner. Each shot has to stand where the line to the work is actually clear."""
    import tools.render3d as R
    views = {str(s): dict(zip(("az", "el"), R.view_angles(asm, s + 0.5)))
             for s in range(1, asm.steps + 1)}
    harness = ("\nconst VIEWS = " + json.dumps(views) + ";\n"
               "const out = {blocked: [], n: 0};\n"
               "for (let s = 1; s <= ASM.steps; s++) for (const shot of focusShots(s, VIEWS[s]).shots) {\n"
               "  out.n++;\n"
               "  for (const f of [0.3, 0.6]) {\n"   # while it is being driven
               "    const T = Math.min(F, shot.t0 + (shot.t1 - shot.t0) * f);\n"
               "    const eye = eyeAt(shot.aim, shot.dist, shot.view);\n"
               "    for (const pt of shotTargets(shot, T))\n"
               "      if (!sightClear(T, eye, pt, shot.parts)) out.blocked.push(shot.parts[0].name + '@' + T.toFixed(2));\n"
               "  }\n}\nconsole.log(JSON.stringify(out));")
    f = tmp_path / "paxsight.js"
    f.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["n"] > 40 and not got["blocked"], got["blocked"][:6]


@needs_node
def test_legs_dowels_and_nuts_get_their_own_close_look(asm, tmp_path):
    """A leg is parked a metre away before it is screwed on: it is still a fitting, and
    the shot frames where it lands, not the whole flight."""
    import tools.render3d as R
    wanted = [("T-nut, left", 6), ("Leg foot, left", 7), ("Leg bolt, left", 22),
              ("Dowel, top panel left front", 5), ("Cam lock, top left front", 16)]
    views = {str(s): dict(zip(("az", "el"), R.view_angles(asm, s + 0.5))) for s, in {(w[1],) for w in wanted}}
    harness = ("\nconst CX = 400, CY = 300, FOCAL = 900, out = [];\n"
               "const VIEWS = " + json.dumps(views) + ", WANTED = " + json.dumps(wanted) + ";\n"
               "for (const [name, step] of WANTED) {\n"
               "  const shot = focusShots(step, VIEWS[step], 1e9).shots.find(x => x.parts.some(p => p.name === name));\n"
               "  if (!shot) { out.push({name, missing: true}); continue; }\n"
               "  const b = camBasis(shot.view.az, shot.view.el);\n"
               "  const seat = pose(shot.parts.find(p => p.name === name), Math.min(F, shot.t1)).t;\n"
               "  const v = toView(seat, shot.aim, shot.dist, b);\n"
               "  out.push({name, piece: !!shot.piece, dist: shot.dist,\n"
               "            dx: Math.abs(v[0] * FOCAL / v[2]) / 800, dy: Math.abs(v[1] * FOCAL / v[2]) / 600});\n"
               "}\nconsole.log(JSON.stringify(out));")
    f = tmp_path / "paxfittings.js"
    f.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for c in json.loads(r.stdout):
        assert not c.get("missing"), c
        assert not c["piece"], c
        assert c["dist"] < 220, c
        assert c["dx"] < 0.3 and c["dy"] < 0.3, c


@needs_node
def test_the_camera_is_always_behind_the_nail(asm, tmp_path):
    """Her rule: a nail, screw or dowel is always driven AWAY from the camera, never
    towards it. It holds even where a clearer view exists from in front."""
    import tools.render3d as R
    views = {str(s): dict(zip(("az", "el"), R.view_angles(asm, s + 0.5)))
             for s in range(1, asm.steps + 1)}
    harness = ("\nconst VIEWS = " + json.dumps(views) + ";\n"
               "const out = {sided: 0, behind: 0, minDot: 9, worst: null};\n"
               "for (let s = 1; s <= ASM.steps; s++) for (const shot of focusShots(s, VIEWS[s], 1e9).shots) {\n"
               "  if (!shot.out) continue;\n"
               "  const n = Math.hypot(...shot.out), drive = shot.out.map(c => -c / n);\n"
               "  const f = fwdOf(shot.view.az, shot.view.el);\n"
               "  const dot = f[0]*drive[0] + f[1]*drive[1] + f[2]*drive[2];\n"
               "  out.sided++;\n"
               "  if (dot > 0) out.behind++;\n"
               "  if (dot < out.minDot) { out.minDot = dot; out.worst = shot.parts[0].name; }\n"
               "}\nconsole.log(JSON.stringify(out));")
    f = tmp_path / "paxbehind.js"
    f.write_text("const ASM = " + json.dumps(asm.to_dict()) + ";\n" + _block() + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["sided"] > 40, got
    assert got["behind"] == got["sided"], got
    assert got["minDot"] >= 0.25, got          # squarely behind, not just barely
