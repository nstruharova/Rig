"""The viewer page is generated; these keep the generator and the script honest."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from rig.model3d import malm_low_bed
from rig.render import viewer3d

SHOTS = [{"step": s, "file": f"steps/step{s:02d}.png", "w": 700, "h": 500, "page": 4 + s}
         for s in range(1, 11)]
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    out = tmp_path_factory.mktemp("viewer")
    return viewer3d.write(malm_low_bed(), out, SHOTS).read_bytes()


def _script(page: bytes) -> str:
    scripts = re.findall(r"<script>(.*?)</script>", page.decode("ascii"), flags=re.S)
    assert len(scripts) == 1
    return scripts[0]


def test_page_is_plain_ascii(page):
    """Readable whatever charset the server claims -- a local server that sent none
    turned every dash on the last page into mojibake."""
    assert all(b < 128 for b in page)


def test_every_element_the_script_touches_exists(page):
    """The last viewer went blank because a patch removed an element the script
    still wrote to."""
    html = page.decode("ascii")
    js = _script(page) + viewer3d.JS_PATH.read_text()
    used = {a or b for a, b in re.findall(r"\$\('([\w-]+)'\)|getElementById\('([\w-]+)'\)", js)}
    defined = set(re.findall(r'\bid="([\w-]+)"', html))
    assert used and not used - defined, sorted(used - defined)


@needs_node
def test_script_parses(page, tmp_path):
    f = tmp_path / "v.js"
    f.write_text(_script(page))
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _node_poses(asm_dict, cases, tmp_path):
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = ("const ASM = " + json.dumps(asm_dict) + ";\n" + block +
               "\nconst CASES = " + json.dumps(cases) + ";\n"
               "console.log(JSON.stringify(CASES.map(([n, T]) => {"
               " const p = BY_NAME[n], r = pose(p, T);"
               " return {m: r.m, t: r.t, a: alphaOf(p, T), s: inScene(p, T)}; })));")
    f = tmp_path / "harness.js"
    f.write_text(harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


TIMES = [1.0, 1.137, 1.5, 1.999, 2.25, 3.2, 3.42, 4.3, 4.75, 5.5, 6.6, 7.4,
         8.8, 9.5, 10.3, 10.8, 11.0]


@needs_node
def test_script_poses_match_the_python_model(tmp_path):
    """One set of pose maths in two languages. If they drift, the video and the
    viewer show different beds."""
    a = malm_low_bed()
    cases = [[p.name, T] for p in a.parts for T in TIMES]
    got = _node_poses(a.to_dict(), cases, tmp_path)
    by = {p.name: p for p in a.parts}
    for (name, T), js in zip(cases, got):
        m, t = a.pose(by[name], T)
        assert max(abs(js["t"][i] - t[i]) for i in range(3)) < 1e-6, (name, T)
        assert max(abs(js["m"][i][j] - m[i][j]) for i in range(3) for j in range(3)) < 1e-6, (name, T)
        assert abs(js["a"] - a.alpha(by[name], T)) < 1e-9, (name, T)
        in_scene = any(p.name == name for p, _, _ in a.at_step(T))
        assert js["s"] == in_scene, (name, T)


@needs_node
def test_the_shipped_page_data_is_close_enough(page, tmp_path):
    """The page rounds its numbers to keep it small; that must stay invisible."""
    data = json.loads(re.search(r"const ASM = (\{.*?\});\n", _script(page), flags=re.S).group(1))
    a = malm_low_bed()
    cases = [[p.name, T] for p in a.parts for T in TIMES[::3]]
    got = _node_poses(data, cases, tmp_path)
    by = {p.name: p for p in a.parts}
    for (name, T), js in zip(cases, got):
        _, t = a.pose(by[name], T)
        assert max(abs(js["t"][i] - t[i]) for i in range(3)) < 0.05, (name, T)


@needs_node
def test_script_geometry_matches_the_python_model(tmp_path):
    """Tools are built from several solids; the two renderers must build the same ones."""
    from rig.model3d import _geometry
    a = malm_low_bed()
    picks = {}
    for p in a.parts:
        picks.setdefault((p.shape, p.axis, p.drive, tuple(p.size)), p)
    names = [p.name for p in picks.values()]
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    f = tmp_path / "geo.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block +
                 "\nconsole.log(JSON.stringify(" + json.dumps(names) +
                 ".map(n => geometry(BY_NAME[n]))));")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for name, js in zip(names, json.loads(r.stdout)):
        verts, faces = _geometry(next(p for p in a.parts if p.name == name))
        assert js["faces"] == [list(fc) for fc in faces], name
        assert len(js["verts"]) == len(verts), name
        for jv, pv in zip(js["verts"], verts):
            assert max(abs(jv[i] - pv[i]) for i in range(3)) < 1e-9, name
    assert {"spanner", "driver", "screw", "hex", "cyl", "box"} <= {k[0] for k in picks}


@needs_node
def test_picking_lands_on_what_is_drawn_under_the_cursor(tmp_path):
    """Double-click flies the camera to the surface under the cursor. Project a
    point on a part to the screen, cast the ray back through that pixel, and it
    has to hit that part at that point -- or the camera flies somewhere else."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const T = 11, AIM = [0, 20, 0], DIST = 420, CX = 400, CY = 300, FOCAL = 900;
const CASES = [
  ["Headboard", [0, 40, -100.01], 2.4, 0.5],      // inner face of the headboard
  ["Centre beam", [0, null, 40], 2.4, 0.6],        // top of the beam, from above
  ["Side rail, left", [-70.01, 10, 30], 2.4, 0.5], // inner face of the left rail, below its carrier
  ["Carrier, left (flange)", [-68, 20.51, 30], 2.4, 0.5], // and the carrier in front of it
  [null, [180, 0, 180], 2.4, 0.5],                 // the floor, outside the bed
];
const beam = BY_NAME["Centre beam"], bp = pose(beam, T);
CASES[1][1][1] = bp.t[1] + beam.size[1] / 2 + 0.01;
const out = CASES.map(([want, pt, az, el]) => {
  const b = camBasis(az, el), v = toView(pt, AIM, DIST, b);
  const sx = CX + v[0] * FOCAL / v[2], sy = CY - v[1] * FOCAL / v[2];
  const {eye, dir} = viewRay(AIM, DIST, az, el, CX, CY, FOCAL, sx, sy);
  const hit = pick(T, eye, dir);
  return {want, got: hit && hit.part, off: hit ? Math.hypot(...hit.point.map((c, i) => c - pt[i])) : null};
});
console.log(JSON.stringify(out));
"""
    f = tmp_path / "pick.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for case in json.loads(r.stdout):
        assert case["got"] == case["want"], case
        assert case["off"] is not None and case["off"] < 0.1, case


@needs_node
def test_panning_and_zooming_keep_the_grabbed_point_under_the_cursor(tmp_path):
    """Pan moves the scene exactly with the drag; zoom keeps whatever is under the
    cursor under the cursor. Checked from many angles, not just the default one."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const CX = 400, CY = 300, FOCAL = 900, out = [];
const screen = (p, aim, dist, az, el) => { const v = toView(p, aim, dist, camBasis(az, el));
  return [CX + v[0] * FOCAL / v[2], CY - v[1] * FOCAL / v[2]]; };
const aimPlanePoint = (aim, dist, az, el, sx, sy) => { const b = camBasis(az, el), s = dist / FOCAL;
  const r = fromViewDir([1,0,0], b), u = fromViewDir([0,1,0], b);
  return [0,1,2].map(i => aim[i] + r[i] * (sx - CX) * s - u[i] * (sy - CY) * s); };
for (const az of [0, 0.7, 2.4, 3.9, 5.5]) for (const el of [-0.15, 0.3, 0.9, 1.4]) {
  const aim = [12, 20, -30], dist = 260;
  const [sx, sy] = [520, 210], grab = aimPlanePoint(aim, dist, az, el, sx, sy);
  const before = screen(grab, aim, dist, az, el);
  const panned = panAim(aim, dist, az, el, FOCAL, 37, -21);
  const afterPan = screen(grab, panned, dist, az, el);
  const z = zoomAt(aim, dist, az, el, CX, CY, FOCAL, sx, sy, 0.6);
  const afterZoom = screen(grab, z.aim, z.dist, az, el);
  out.push({az, el, before, afterPan, afterZoom, zdist: z.dist});
}
console.log(JSON.stringify(out));
"""
    f = tmp_path / "panzoom.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for c in json.loads(r.stdout):
        assert abs(c["before"][0] - 520) < 1e-6 and abs(c["before"][1] - 210) < 1e-6, c
        assert abs(c["afterPan"][0] - (520 + 37)) < 1e-6 and abs(c["afterPan"][1] - (210 - 21)) < 1e-6, c
        assert abs(c["afterZoom"][0] - 520) < 1e-6 and abs(c["afterZoom"][1] - 210) < 1e-6, c
        assert abs(c["zdist"] - 156) < 1e-9, c


@needs_node
def test_double_click_arrives_at_the_exact_spot_facing_it(tmp_path):
    """The camera used to stop halfway. Now it must end STANDOFF short of the clicked
    point along the ray, looking straight at it -- the point dead centre of the screen.
    Also: standing there, scrolling moves along the cursor ray, panning still moves,
    looking can go straight up, and the floor polygon is clipped to the eye."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const T = 11, CX = 400, CY = 300, FOCAL = 900, out = {arrivals: []};
for (const [aim, dist, az, el, sx, sy] of [
    [[0, 20, 0], 420, 2.4, 0.5, 400, 300], [[0, 20, 0], 420, 2.4, 0.5, 250, 380],
    [[10, 30, -20], 250, 0.9, 0.2, 520, 260], [[-40, 15, 60], 180, 4.0, 1.1, 300, 330]]) {
  const {eye, dir} = viewRay(aim, dist, az, el, CX, CY, FOCAL, sx, sy);
  const hit = pick(T, eye, dir);
  if (!hit) { out.arrivals.push(null); continue; }
  const to = arrival(eye, dir, hit.dist);
  const v = toView(hit.point, to.aim, to.dist, camBasis(to.az, to.el));
  const f = fwdOf(to.az, to.el);
  out.arrivals.push({part: hit.part, view: v, eyeToHit: Math.hypot(...to.aim.map((c, i) => c - hit.point[i])),
                     fwdDotDir: f[0]*dir[0] + f[1]*dir[1] + f[2]*dir[2]});
}
// standing at a point: zoom moves along the cursor ray
const z = zoomAt([5, 20, 5], 0, 1.0, 0.3, CX, CY, FOCAL, 480, 250, 0.8);
const ray = viewRay([5, 20, 5], 0, 1.0, 0.3, CX, CY, FOCAL, 480, 250).dir;
const moved = z.aim.map((c, i) => c - [5, 20, 5][i]), len = Math.hypot(...moved);
out.dolly = {len, alongRay: (moved[0]*ray[0] + moved[1]*ray[1] + moved[2]*ray[2]) / len, dist: z.dist};
// standing at a point: pan still moves
const p = panAim([5, 20, 5], 0, 1.0, 0.3, FOCAL, 30, 0);
out.pan = Math.hypot(...p.map((c, i) => c - [5, 20, 5][i]));
// looking straight up is allowed
out.up = fwdOf(0.3, -MAX_EL)[1];
// the floor seen from 2 cm up, looking along it, is clipped in front of the eye
const b = camBasis(0.0, 0.0), eyeAim = [0, 2, 0];
const floor = clipNear([[-260,0,-260],[260,0,-260],[260,0,260],[-260,0,260]].map(q => toView(q, eyeAim, 0, b)));
out.floorMinZ = Math.min(...floor.map(q => q[2])); out.floorN = floor.length;
console.log(JSON.stringify(out));
"""
    f = tmp_path / "arrive.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    got = [x for x in o["arrivals"] if x]
    assert len(got) >= 3, o["arrivals"]
    for x in got:
        assert abs(x["view"][0]) < 1e-6 and abs(x["view"][1]) < 1e-6, x      # dead centre
        assert abs(x["view"][2] - 2.5) < 1e-6, x                              # STANDOFF ahead
        assert abs(x["eyeToHit"] - 2.5) < 1e-6 and x["fwdDotDir"] > 1 - 1e-9, x
    assert o["dolly"]["dist"] == 0 and o["dolly"]["alongRay"] > 1 - 1e-9 and o["dolly"]["len"] > 5
    assert o["pan"] > 0.5
    assert o["up"] > 0.99
    assert o["floorN"] >= 3 and o["floorMinZ"] >= 1 - 1e-6


@needs_node
def test_scrolling_moves_along_the_line_to_the_point_under_the_cursor(tmp_path):
    """Scroll toward the cursor: the eye travels the line from itself to the point under
    the cursor, that point stays under the cursor, the distance to it scales by the
    factor, and it never goes past the point."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const T = 11, CX = 400, CY = 300, FOCAL = 900, out = [];
const eyeOf = (aim, dist, az, el) => { const f = fwdOf(az, el); return aim.map((c, i) => c - f[i] * dist); };
for (const [aim, dist, az, el, sx, sy] of [
    [[0, 20, 0], 420, 2.4, 0.5, 400, 300], [[0, 20, 0], 420, 2.4, 0.5, 250, 380],
    [[10, 30, -20], 250, 0.9, 0.2, 520, 260], [[-40, 15, 60], 0, 4.0, 0.3, 300, 330]]) {
  const {eye, dir} = viewRay(aim, dist, az, el, CX, CY, FOCAL, sx, sy);
  const hit = pick(T, eye, dir);
  for (const factor of [0.5, 1.6, 0.001]) {
    const z = dollyAt(aim, dist, az, el, CX, CY, FOCAL, sx, sy, hit ? hit.dist : null, factor);
    const e2 = eyeOf(z.aim, z.dist, az, el);
    const target = hit ? hit.point : null;
    const v = target && toView(target, z.aim, z.dist, camBasis(az, el));
    const off = e2.map((c, i) => c - eye[i]);
    const crossLen = Math.hypot(off[1]*dir[2]-off[2]*dir[1], off[2]*dir[0]-off[0]*dir[2], off[0]*dir[1]-off[1]*dir[0]);
    out.push({hit: !!hit, factor, before: hit && hit.dist,
              after: target && Math.hypot(...target.map((c, i) => c - e2[i])),
              screen: v && [CX + v[0] * FOCAL / v[2], CY - v[1] * FOCAL / v[2]], want: [sx, sy], crossLen, dist: z.dist});
  }
}
console.log(JSON.stringify(out));
"""
    f = tmp_path / "dolly.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert sum(c["hit"] for c in got) >= 9
    for c in got:
        assert c["crossLen"] < 1e-6, c                          # the eye stayed on the line
        assert c["dist"] >= 0, c
        if not c["hit"]:
            continue
        want = max(2.5, c["before"] * c["factor"])
        assert abs(c["after"] - want) < 1e-6, c                 # distance scaled, never past STANDOFF
        assert abs(c["screen"][0] - c["want"][0]) < 1e-6 and abs(c["screen"][1] - c["want"][1]) < 1e-6, c


def test_the_speed_control_is_a_slider_up_to_double(page):
    html = page.decode("ascii")
    tag = re.search(r'<input id="speed"[^>]*>', html, flags=re.S).group(0)
    for want in ('type="range"', 'min="0.25"', 'max="2"', 'step="0.05"'):
        assert want in tag, tag
    assert 'id="speedVal"' in html and 'id="follow"' in html


@needs_node
def test_follow_mode_frames_what_is_being_fitted(tmp_path):
    """Follow keeps the camera on the work. The part going in at that moment has to be
    on screen and close, not a speck inside the whole-bed framing; with nothing moving
    the step's own shot is kept; and the shot never jumps, within a step or across one."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const CX = 400, CY = 300, FOCAL = 900, FB = {aim: [0, 20, 0], dist: 420}, cache = {}, out = [];
for (const [name, step] of [["Carrier screw, left 3", 5], ["Hook screw, headboard left", 1],
                            ["Nut, right foot", 4], ["Centre beam", 9]]) {
  const p = BY_NAME[name], [w0, w1] = win(p, step), T = step + (w0 + w1) / 2;
  const shot = followed(T, () => FB, cache, {az: 2.4, el: 0.5}), {t} = pose(p, T);
  const ang = shot.view || {az: 2.4, el: 0.5};      /* a fastening is watched from its own side */
  const v = toView(t, shot.aim, shot.dist, camBasis(ang.az, ang.el));
  out.push({name, dist: shot.dist, z: v[2],
            screen: [CX + v[0] * FOCAL / v[2], CY - v[1] * FOCAL / v[2]]});
}
out.push({name: "idle", dist: followed(11, () => FB, cache).dist});
/* the camera holds a shot and cuts to the next -- the move itself happens while the
   build waits, in the frame loop. So across a step it must be piecewise constant. */
let changes = 0, prev = null;
for (let i = 0; i <= 3000; i++) {
  const c = followed(4.2 + 2.6 * i / 3000, () => FB, cache).aim;
  if (prev && Math.hypot(...c.map((q, k) => q - prev[k])) > 1e-9) changes++;
  prev = c;
}
let shots = 0;
for (const s of [4, 5, 6]) shots += focusShots(s, {az: 2.4, el: 0.5}, 1e9).shots.length;
out.push({name: "changes", dist: changes});
out.push({name: "shots", dist: shots});
console.log(JSON.stringify(out));
"""
    f = tmp_path / "follow.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = {c["name"]: c for c in json.loads(r.stdout)}
    assert got.pop("idle")["dist"] == 420, "nothing moving should keep the step's shot"
    # it holds each shot and cuts to the next: at most one change per shot, plus the
    # step boundaries -- never a drift from one frame to the next
    shots = got.pop("shots")["dist"]
    assert got.pop("changes")["dist"] <= shots + 3, "the camera drifts instead of holding a shot"
    for name, c in got.items():
        assert c["z"] > 0, (name, c)                                  # in front of the eye
        assert 0 < c["screen"][0] < 800 and 0 < c["screen"][1] < 600, (name, c)
        # closer than the whole bed -- except the 2 m beam, which is nearly the whole bed
        assert c["dist"] <= 420 if name == "Centre beam" else c["dist"] < 0.7 * 420, (name, c)


@needs_node
def test_follow_never_pulls_back_out_in_the_middle_of_a_step(tmp_path):
    """The first cut of Follow fell back to the whole-bed shot in every gap between
    fastenings, so the camera flew out and dived back in for each screw. Across a busy
    step it must stay in close, and the two boards being joined must both be on screen
    when the frame closes."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const CX = 400, CY = 300, FOCAL = 900, FB = {aim: [0, 20, 0], dist: 420}, cache = {};
const out = {wide: {}, joined: []};
for (const s of [1, 8]) {              /* fastenings driven one at a time, one after another */
  let worst = 0;                                       /* past the ease out of the last step */
  for (let i = 0; i <= 400; i++) worst = Math.max(worst, followed(s + 0.25 + 0.74 * i / 400, () => FB, cache).dist);
  out.wide[s] = worst;
}
/* step 4 closes the frame: the footboard and both side rails come in over its first
   half, and the nuts are tightened after -- so the join is what step 4 shows at 0.49 */
const T = 4.49, shot = followed(T, () => FB, cache), b = camBasis(2.4, 0.5);
for (const name of ["Footboard", "Side rail, left", "Side rail, right"]) {
  const p = BY_NAME[name], {m, t} = pose(p, T);
  let inside = true, behind = false;
  for (const v of p.geo ? p.geo.verts : (p.geo = geometry(p)).verts) {
    const w = apply(m, v, t), c = toView(w, shot.aim, shot.dist, b);
    if (c[2] <= 1) { behind = true; continue; }
    const sx = CX + c[0] * FOCAL / c[2], sy = CY - c[1] * FOCAL / c[2];
    if (sx < 0 || sx > 800 || sy < 0 || sy > 600) inside = false;
  }
  out.joined.push({name, inside, behind, dist: shot.dist});
}
console.log(JSON.stringify(out));
"""
    f = tmp_path / "shots.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    for step, worst in got["wide"].items():
        assert worst < 0.6 * 420, f"step {step} pulls out to {worst:.0f}"
    for c in got["joined"]:
        assert c["inside"] and not c["behind"], c


@needs_node
def test_follow_holds_still_while_a_fastening_goes_in(tmp_path):
    """A camera that drifts the whole time is horrible to watch. It must sit dead still
    through each shot and only move once the last fastening in that shot is done."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const FB = {aim: [0, 20, 0], dist: 420}, cache = {}, out = {};
for (const s of [1, 5, 7, 8, 10]) {
  let moving = 0, n = 0, prev = null;
  for (let i = 0; i <= 2000; i++) {
    const c = followed(s + i / 2000, () => FB, cache);
    if (prev) { n++; if (Math.hypot(...c.aim.map((q, k) => q - prev[k])) > 1e-9) moving++; }
    prev = c.aim;
  }
  out[s] = moving / n;
}
console.log(JSON.stringify(out));
"""
    f = tmp_path / "still.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for step, moving in json.loads(r.stdout).items():
        assert moving < 0.45, f"step {step}: camera moving {moving:.0%} of the time"


@needs_node
def test_follow_stands_where_it_can_actually_see_the_work(tmp_path):
    """The camera goes behind the tool -- the side the screw is driven in from -- and the
    angle is only kept if the line to the work is clear. Every shot in the build must
    have a clear view of what it is framing, at its middle and at its end."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const VIEW = {az: 2.4, el: 0.5}, out = {blocked: [], n: 0, behindTool: 0, sided: 0, at45: 0, bentAnyway: []};
/* Could this shot have been watched from 45 degrees? Re-derived from the viewer's own
   constants -- behind the work, above the floor, a clear line to it at every moment the
   shot has to survive -- so the tilt is only ever bent when 45 really is blocked. */
function fortyFiveWorks(shot, view) {
  const n = shot.out ? Math.hypot(...shot.out) : 0;
  if (!n) return false;
  const base = shot.out.map(c => c / n), drive = base.map(c => -c);
  const flat = Math.hypot(base[0], base[2]);
  const az0 = flat > 0.1 ? Math.atan2(base[0], -base[2]) : view.az;
  const tilt = (!shot.piece && base[1] < -0.5) ? -TILT : TILT;
  const when = SHOT_WHEN.map(f => Math.min(F, shot.t0 + (shot.t1 - shot.t0) * f));
  for (const k of SHOT_CLOSER) {
    const dist = Math.max(MIN_FOLLOW * 0.45, (shot.frameDist || shot.dist) * k);
    for (const dAz of SHOT_SWINGS) {
      const c = {az: az0 + dAz, el: tilt}, f = fwdOf(c.az, c.el);
      if (f[0]*drive[0] + f[1]*drive[1] + f[2]*drive[2] < BEHIND) continue;
      const eye = eyeAt(shot.aim, dist, c);
      if (eye[1] < FLOOR_EYE) continue;
      let ok = true;
      for (const t of when) for (const pt of shotTargets(shot, t))
        if (!sightClear(t, eye, pt, shot.parts)) { ok = false; break; }
      if (ok) return true;
    }
  }
  return false;
}

for (let s = 1; s <= ASM.steps; s++) for (const shot of focusShots(s, VIEW).shots) {
  out.n++;
  for (const f of [0.3, 0.6]) {          /* while it is going in; a sunk screw ends inside the board */
    const T = Math.min(F, shot.t0 + (shot.t1 - shot.t0) * f);
    const eye = eyeAt(shot.aim, shot.dist, shot.view);
    for (const pt of shotTargets(shot, T))
      if (!sightClear(T, eye, pt, shot.parts))
        out.blocked.push({name: shot.parts[0].name, T: +T.toFixed(2), y: +pt[1].toFixed(1)});
  }
  const eye0 = eyeAt(shot.aim, shot.dist, shot.view);
  out.lowestEye = Math.min(out.lowestEye === undefined ? 1e9 : out.lowestEye, eye0[1]);
  if (Math.abs(Math.abs(shot.view.el) - Math.PI / 4) < 0.01) out.at45 = (out.at45 || 0) + 1;
  if (Math.abs(Math.abs(shot.view.el) * 180 / Math.PI - 45) < 0.5) out.at45++;
  else if (fortyFiveWorks(shot, VIEW)) out.bentAnyway.push(shot.parts[0].name);
  if (shot.out && !shot.piece) {        /* a fastening is watched from the tool's side;
                                           a board is watched from above as it goes on */
    const eye = eyeAt(shot.aim, shot.dist, shot.view);
    const v = [0,1,2].map(i => eye[i] - shot.aim[i]), n = Math.hypot(...v);
    const dot = [0,1,2].reduce((t, i) => t + v[i] / n * shot.out[i], 0);
    out.sided++;
    if (dot > 0) out.behindTool++;
  }
}
console.log(JSON.stringify(out));
"""
    f = tmp_path / "sight.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["n"] > 20
    # The camera is always behind the work, so the only thing it cannot see cleanly is
    # what is fitted under the bed: standing behind those means standing under the floor.
    for b in got["blocked"]:
        assert b["y"] < 25, b
    # Step 10 drives screws upward into the underside of the bed: the only way to watch
    # that is with the camera down on the floor looking up, so it must go that low.
    assert got["lowestEye"] < 20, got["lowestEye"]
    # Behind the work, always: every fastening is driven away from the camera, never
    # towards it. This is a hard rule -- it beats getting a clearer view from in front.
    assert got["behindTool"] == got["sided"], got
    # the tilt is 45 degrees unless something really is in the way at that angle --
    # never bent for any other reason
    assert not got["bentAnyway"], got["bentAnyway"][:6]
    assert got["at45"] >= 0.6 * got["n"], got


@needs_node
def test_every_fitting_gets_its_own_close_look(tmp_path):
    """Not just screws: dowels pushed into holes, glides tapped into an edge -- each is
    framed close, centred, from 45 degrees. A fitting is judged by its own size, never by
    how far it travels to get there, and never shares a shot with a board."""
    a = malm_low_bed()
    block = re.search(r"/\* pose:begin.*?\*/(.*?)/\* pose:end \*/",
                      viewer3d.JS_PATH.read_text(), flags=re.S).group(1)
    harness = r"""
const CX = 400, CY = 300, FOCAL = 900, VIEW = {az: 2.4, el: 0.5}, out = [];

/* Could this shot have been watched from 45 degrees? Re-derived from the viewer's own
   constants -- behind the work, above the floor, a clear line to it at every moment the
   shot has to survive -- so the tilt is only ever bent when 45 really is blocked. */
function fortyFiveWorks(shot, view) {
  const n = shot.out ? Math.hypot(...shot.out) : 0;
  if (!n) return false;
  const base = shot.out.map(c => c / n), drive = base.map(c => -c);
  const flat = Math.hypot(base[0], base[2]);
  const az0 = flat > 0.1 ? Math.atan2(base[0], -base[2]) : view.az;
  const tilt = (!shot.piece && base[1] < -0.5) ? -TILT : TILT;
  const when = SHOT_WHEN.map(f => Math.min(F, shot.t0 + (shot.t1 - shot.t0) * f));
  for (const k of SHOT_CLOSER) {
    const dist = Math.max(MIN_FOLLOW * 0.45, (shot.frameDist || shot.dist) * k);
    for (const dAz of SHOT_SWINGS) {
      const c = {az: az0 + dAz, el: tilt}, f = fwdOf(c.az, c.el);
      if (f[0]*drive[0] + f[1]*drive[1] + f[2]*drive[2] < BEHIND) continue;
      const eye = eyeAt(shot.aim, dist, c);
      if (eye[1] < FLOOR_EYE) continue;
      let ok = true;
      for (const t of when) for (const pt of shotTargets(shot, t))
        if (!sightClear(t, eye, pt, shot.parts)) { ok = false; break; }
      if (ok) return true;
    }
  }
  return false;
}
const WANTED = [['Dowel, left rail head 1', 3], ['Glide, headboard left', 2],
                ['Hook screw, headboard left', 1], ['Carrier screw, left 1', 5]];
for (const [name, step] of WANTED) {
  const shot = focusShots(step, VIEW, 1e9).shots.find(x => x.parts.some(p => p.name === name));
  if (!shot) { out.push({name, missing: true}); continue; }
  const T = Math.min(F, (shot.t0 + shot.t1) / 2);
  const b = camBasis(shot.view.az, shot.view.el);
  const seat = pose(shot.parts.find(p => p.name === name), Math.min(F, shot.t1)).t;
  const v = toView(seat, shot.aim, shot.dist, b);
  out.push({name, piece: !!shot.piece, deg: Math.abs(shot.view.el) * 180 / Math.PI,
            couldBe45: fortyFiveWorks(shot, VIEW), dist: shot.dist, parts: shot.parts.length,
            dx: Math.abs(CX + v[0] * FOCAL / v[2] - CX) / 800,
            dy: Math.abs(CY - v[1] * FOCAL / v[2] - CY) / 600});
}
console.log(JSON.stringify(out));
"""
    f = tmp_path / "fittings.js"
    f.write_text("const ASM = " + json.dumps(a.to_dict()) + ";\n" + block + harness)
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for c in json.loads(r.stdout):
        assert not c.get("missing"), c
        assert not c["piece"], c                      # a fitting, not lumped in with a board
        # 45 degrees, unless 45 is blocked there (a carrier flange overhangs its screws)
        assert abs(c["deg"] - 45) < 0.5 or not c["couldBe45"], c
        assert c["dist"] < 220, c                     # close enough to see
        assert c["dx"] < 0.3 and c["dy"] < 0.3, c     # and near the middle of the screen
