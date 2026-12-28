/* Rig — assembly viewer. Expects `ASM` (Assembly.to_dict()) and `SHOTS` to be defined.
   The whole scene is a function of one number, T: step 1 is T in [1, 2). */

/* pose:begin — pure: no DOM. tests/test_viewer3d.py runs this block in node and
   compares it against rig/model3d.py, so the two cannot drift apart. */
const F = ASM.finalStep, APPEAR = 0.06;
const BY_NAME = Object.fromEntries(ASM.parts.map(p => [p.name, p]));
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const smooth = u => { u = clamp(u, 0, 1); return u * u * (3 - 2 * u); };

function matMul(a, b) {
  const r = [[0,0,0],[0,0,0],[0,0,0]];
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++)
    r[i][j] = a[i][0]*b[0][j] + a[i][1]*b[1][j] + a[i][2]*b[2][j];
  return r;
}
function rotMatrix([rx, ry, rz]) {                 /* X, then Y, then Z */
  const cx = Math.cos(rx), sx = Math.sin(rx), cy = Math.cos(ry), sy = Math.sin(ry),
        cz = Math.cos(rz), sz = Math.sin(rz);
  const X = [[1,0,0],[0,cx,-sx],[0,sx,cx]], Y = [[cy,0,sy],[0,1,0],[-sy,0,cy]],
        Z = [[cz,-sz,0],[sz,cz,0],[0,0,1]];
  return matMul(Z, matMul(Y, X));
}
const axisMatrix = (axis, angle) => { const r = [0,0,0]; r[axis] = angle; return rotMatrix(r); };
const apply = (m, v, t = [0,0,0]) => [0,1,2].map(i => m[i][0]*v[0] + m[i][1]*v[1] + m[i][2]*v[2] + t[i]);

function keyAt(p, s) { let k = p.keys[0]; for (const c of p.keys) if (c.step <= s) k = c; return k; }
function win(p, s) { return (p.window && p.window[s]) || [0, 1]; }
const firstStep = p => p.keys[0].step;
const appears = p => firstStep(p) + win(p, firstStep(p))[0];

function localPose(p, T) {
  T = clamp(T, 1, F);
  const s = Math.min(Math.floor(T), F), f = T - s;
  const a = keyAt(p, s), b = keyAt(p, s + 1);
  const [w0, w1] = win(p, s);
  const e = smooth((f - w0) / Math.max(1e-9, w1 - w0));
  const rot = [0,1,2].map(i => a.rot[i] + (b.rot[i] - a.rot[i]) * e);
  let at;
  if (!p.pivot) at = [0,1,2].map(i => a.at[i] + (b.at[i] - a.at[i]) * e);
  else {
    const pa = apply(rotMatrix(a.rot), p.pivot, a.at), pb = apply(rotMatrix(b.rot), p.pivot, b.at);
    const rp = apply(rotMatrix(rot), p.pivot);
    at = [0,1,2].map(i => pa[i] + (pb[i] - pa[i]) * e - rp[i]);
  }
  let turns = 0;
  for (const [c, n] of Object.entries(p.spin || {})) {
    if (+c < s) turns += +n; else if (+c === s) turns += +n * e;
  }
  let m = rotMatrix(rot);
  if (turns) m = matMul(m, axisMatrix(p.axis, 2 * Math.PI * turns));
  return {m, t: at};
}
function pose(p, T) {
  const {m, t} = localPose(p, T);
  if (!p.parent) return {m, t};
  const par = pose(BY_NAME[p.parent], T);
  return {m: matMul(par.m, m), t: apply(par.m, t, par.t)};
}
const inScene = (p, T) => (T >= F || T >= appears(p) - 1e-9) && (p.leaves == null || T < p.leaves);
/* parts present when the build starts have nothing to fade in from */
const alphaOf = (p, T) => {
  if (p.kind === 'tool') return inScene(p, T) ? 1 : 0;   /* tools cut in and out; no fade */
  let out = 1;
  if (p.leaves != null) { if (T >= p.leaves) return 0; out = Math.min(1, (p.leaves - T) / APPEAR); }
  if (T >= F || appears(p) <= 1) return out;
  return T >= appears(p) ? Math.min(out, Math.min(1, (T - appears(p)) / APPEAR + 1e-9)) : 0;
};
const COMPONENTS = ASM.parts.filter(p => p.kind !== 'tool');   /* the bed, not the spanner */
/* a component may be several solids (a bracket is a plate, a ledge and two tabs): count it once */
const componentId = p => p.name.replace(/\s*\([^)]*\)$/, '');
const countComponents = list => new Set(list.map(componentId)).size;
const chapter = T => Math.min(F, Math.max(1, Math.floor(T + 1e-9)));

function prism(axis, z0, z1, r, seg, base = 0) {
  const [u, v] = [0,1,2].filter(i => i !== axis), verts = [];
  for (const end of [z0, z1]) for (let k = 0; k < seg; k++) {
    const a = 2 * Math.PI * k / seg, q = [0,0,0];
    q[axis] = end; q[u] = r * Math.cos(a); q[v] = r * Math.sin(a); verts.push(q);
  }
  const faces = [];
  for (let k = 0; k < seg; k++) faces.push([base+k, base+(k+1)%seg, base+seg+(k+1)%seg, base+seg+k]);
  faces.push([...Array(seg).keys()].reverse().map(k => base + k));
  faces.push([...Array(seg).keys()].map(k => base + seg + k));
  /* (u, v, axis) = (0, 2, 1) is not a cyclic order: those faces came out inside-out */
  return {verts, faces: axis === 1 ? faces.map(f => f.slice().reverse()) : faces};
}
function boxAt(lo, hi, base = 0) {
  const verts = [[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1]]
    .map(c => c.map((b, k) => b ? hi[k] : lo[k]));
  const faces = [[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]].map(f => f.map(i => base + i));
  return {verts, faces};
}
/* A spanner: hex ring on the fastener's axis, handle out along the next axis.
   A screwdriver: thin shaft from the screw head, then a fat grip. A hammer: a head
   along the fastener's axis with its face on the head, the handle out to one side. */
function toolGeometry(p) {
  const ax = p.axis, [u, v] = [0,1,2].filter(i => i !== ax);
  const join = (a, b) => ({verts: a.verts.concat(b.verts), faces: a.faces.concat(b.faces)});
  if (p.shape === 'spanner') {
    /* the handle runs along whichever cross axis is longest, on the side `drive` says */
    const h = p.size[v] > p.size[u] ? v : u, w = h === u ? v : u, d = p.drive >= 0 ? 1 : -1;
    const lo = [0,0,0], hi = [0,0,0];
    lo[ax] = -0.35; hi[ax] = 0.35;
    lo[h] = Math.min(d * 1.5, d * p.size[h]); hi[h] = Math.max(d * 1.5, d * p.size[h]);
    lo[w] = -p.size[w] / 2; hi[w] = p.size[w] / 2;
    const handle = boxAt(lo, hi);
    return join(handle, prism(ax, -0.4, 0.4, 1.9, 6, handle.verts.length));
  }
  if (p.shape === 'hammer') {
    const h = p.size[v] > p.size[u] ? v : u, w = h === u ? v : u, d = p.drive >= 0 ? 1 : -1, reach = p.size[ax];
    let lo = [0,0,0], hi = [0,0,0];
    lo[ax] = Math.min(0, d * reach); hi[ax] = Math.max(0, d * reach);
    lo[h] = -0.8; hi[h] = 0.8; lo[w] = -0.8; hi[w] = 0.8;
    const head = boxAt(lo, hi), c = d * reach * 0.75;
    lo = [0,0,0]; hi = [0,0,0];
    lo[ax] = c - 0.45; hi[ax] = c + 0.45; lo[h] = 0.8; hi[h] = p.size[h]; lo[w] = -0.45; hi[w] = 0.45;
    return join(head, boxAt(lo, hi, head.verts.length));
  }
  const d = p.drive >= 0 ? 1 : -1, reach = p.size[ax], neck = d * reach * 0.42, end = d * reach;
  const shaft = prism(ax, Math.min(0, neck), Math.max(0, neck), 0.28, 8);
  return join(shaft, prism(ax, Math.min(neck, end), Math.max(neck, end), 1.1, 10, shaft.verts.length));
}
function geometry(p) {
  const [sx, sy, sz] = p.size.map(v => v / 2);
  if (p.shape === 'box') return {
    verts: [[-sx,-sy,-sz],[sx,-sy,-sz],[sx,sy,-sz],[-sx,sy,-sz],[-sx,-sy,sz],[sx,-sy,sz],[sx,sy,sz],[-sx,sy,sz]],
    faces: [[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]]};
  const ax = p.axis, half = p.size[ax] / 2;
  const r = Math.min(...p.size.filter((_, i) => i !== ax)) / 2;
  if (p.shape === 'cyl') return prism(ax, -half, half, r, 12);
  if (p.shape === 'hex') return prism(ax, -half, half, r, 6);
  if (p.shape === 'spanner' || p.shape === 'driver' || p.shape === 'hammer') return toolGeometry(p);
  const head = p.size[ax] * 0.16, d = p.drive >= 0 ? 1 : -1;
  const shaft = prism(ax, -half * d, (half - head) * d, r, 10);
  const hd = prism(ax, (half - head) * d, half * d, r * 1.9, 6, shaft.verts.length);
  let faces = shaft.faces.concat(hd.faces);
  if (d < 0) faces = faces.map(f => f.slice().reverse());
  return {verts: shaft.verts.concat(hd.verts), faces};
}
/* ---- camera maths shared by drawing and picking -------------------------
   An orbit camera: it looks at `aim` from `dist` away, turned `az` around the
   vertical and tipped `el` above the floor. */
function camBasis(az, el) { return {ca: Math.cos(az), sa: Math.sin(az), ce: Math.cos(el), se: Math.sin(el)}; }
function toView(p, aim, dist, b) {
  const x = p[0]-aim[0], y = p[1]-aim[1], z = p[2]-aim[2], x1 = x*b.ca + z*b.sa, zc = -x*b.sa + z*b.ca;
  return [x1, y*b.ce + zc*b.se, -y*b.se + zc*b.ce + dist];
}
function fromViewDir(v, b) {                  /* toView's rotation undone, for a direction */
  const y = v[1]*b.ce - v[2]*b.se, zc = v[1]*b.se + v[2]*b.ce;
  return [v[0]*b.ca - zc*b.sa, y, v[0]*b.sa + zc*b.ca];
}
/* The ray from the eye through screen point (sx, sy). */
function viewRay(aim, dist, az, el, cx, cy, focal, sx, sy) {
  const b = camBasis(az, el);
  const eye = [aim[0] + dist*b.ce*b.sa, aim[1] + dist*b.se, aim[2] - dist*b.ce*b.ca];
  const d = fromViewDir([(sx - cx) / focal, -(sy - cy) / focal, 1], b), n = Math.hypot(...d);
  return {eye, dir: d.map(v => v / n)};
}
/* Distance along a ray to an oriented box, or null if it misses. */
function rayBox(eye, dir, m, t, half) {
  const o = [0,1,2].map(i => m[0][i]*(eye[0]-t[0]) + m[1][i]*(eye[1]-t[1]) + m[2][i]*(eye[2]-t[2]));
  const d = [0,1,2].map(i => m[0][i]*dir[0] + m[1][i]*dir[1] + m[2][i]*dir[2]);
  let t0 = 0, t1 = Infinity;
  for (let i = 0; i < 3; i++) {
    if (Math.abs(d[i]) < 1e-12) { if (Math.abs(o[i]) > half[i]) return null; continue; }
    let a = (-half[i] - o[i]) / d[i], c = (half[i] - o[i]) / d[i];
    if (a > c) [a, c] = [c, a];
    t0 = Math.max(t0, a); t1 = Math.min(t1, c);
    if (t0 > t1) return null;
  }
  return t0 > 1e-6 ? t0 : null;
}
/* What the ray hits first at time T: a part of the bed, else the floor, else nothing.
   Tools are not pickable -- they come and go, and are not somewhere to stand. */
function pick(T, eye, dir) {
  let best = null;
  for (const p of ASM.parts) {
    if (p.kind === 'tool' || !inScene(p, T) || alphaOf(p, T) <= 0) continue;
    const {m, t} = pose(p, T);
    const hit = rayBox(eye, dir, m, t, p.size.map(v => v / 2));
    if (hit != null && (!best || hit < best.dist)) best = {dist: hit, part: p.name};
  }
  if (!best && dir[1] < -1e-6 && eye[1] > 0) best = {dist: -eye[1] / dir[1], part: null};
  return best && {...best, point: [0,1,2].map(i => eye[i] + dir[i] * best.dist)};
}
/* Move the aim so the scene follows a drag of (dx, dy) screen pixels. Exact at the
   aim's depth: grab a point there and it stays under the cursor. */
function panAim(aim, dist, az, el, focal, dx, dy) {
  const b = camBasis(az, el), s = Math.max(dist, MOVE_SCALE) / focal;   /* standing at a point, still move */
  const right = fromViewDir([1, 0, 0], b), up = fromViewDir([0, 1, 0], b);
  return [0,1,2].map(i => aim[i] - right[i] * dx * s + up[i] * dy * s);
}
/* Zoom by `factor` (under 1 moves in) toward screen point (sx, sy): the point under
   the cursor at the aim's depth stays under the cursor. */
function zoomAt(aim, dist, az, el, cx, cy, focal, sx, sy, factor) {
  if (dist <= 12) {                 /* standing at a point: move through the scene along the cursor */
    const {dir} = viewRay(aim, dist, az, el, cx, cy, focal, sx, sy), step = (1 - factor) * MOVE_SCALE * 4;
    return {aim: [0,1,2].map(i => aim[i] + dir[i] * step), dist};
  }
  const newDist = clamp(dist * factor, 12, 2000), k = newDist / dist;
  const b = camBasis(az, el), s = dist / focal;
  const right = fromViewDir([1, 0, 0], b), up = fromViewDir([0, 1, 0], b);
  const off = [0,1,2].map(i => right[i] * (sx - cx) * s - up[i] * (sy - cy) * s);
  return {aim: [0,1,2].map(i => aim[i] + off[i] * (1 - k)), dist: newDist};
}
/* ---- a free camera ----------------------------------------------------------
   The orbit camera above is also a free one: `dist` 0 puts the eye on `aim`, and
   then turning `az` and `el` looks around from that spot -- including straight up. */
const NEAR = 1, STANDOFF = 2.5, MOVE_SCALE = 25, MAX_EL = 1.52;
const fwdOf = (az, el) => [-Math.sin(az) * Math.cos(el), -Math.sin(el), Math.cos(az) * Math.cos(el)];
/* The (az, el) that looks along direction d. */
const anglesOf = d => ({az: Math.atan2(-d[0], d[2]), el: -Math.asin(clamp(d[1] / Math.hypot(...d), -1, 1))});
/* Angle step the short way round. */
const wrapAngle = a => { a = (a + Math.PI) % (2 * Math.PI); return (a < 0 ? a + 2 * Math.PI : a) - Math.PI; };
/* Where a double-click lands: at the hit point, STANDOFF short along the ray (right on
   the surface it would clip away), looking straight along the ray at it. */
function arrival(eye, dir, hitDist) {
  const stop = Math.max(0, hitDist - STANDOFF);
  return {aim: [0,1,2].map(i => eye[i] + dir[i] * stop), dist: 0, ...anglesOf(dir)};
}
/* Clip a view-space polygon to the part in front of the eye. */
function clipNear(pts) {
  const out = [];
  for (let i = 0; i < pts.length; i++) {
    const a = pts[i], b = pts[(i + 1) % pts.length], ain = a[2] > NEAR, bin = b[2] > NEAR;
    if (ain) out.push(a);
    if (ain !== bin) {
      const t = (NEAR + 1e-6 - a[2]) / (b[2] - a[2]);
      out.push([0,1,2].map(k => a[k] + (b[k] - a[k]) * t));
    }
  }
  return out;
}
/* Scroll toward the cursor: the eye moves along the line from itself to the point under
   the cursor -- the surface there, or failing that the point at the aim's depth -- and the
   distance to that point is multiplied by `factor` (under 1 is closer). The view does not
   turn, so the point stays under the cursor. It stops STANDOFF short, and the new aim is
   put at the depth of that point, so orbiting afterwards turns around what you went to. */
function dollyAt(aim, dist, az, el, cx, cy, focal, sx, sy, hitDist, factor) {
  const {eye, dir} = viewRay(aim, dist, az, el, cx, cy, focal, sx, sy), fwd = fwdOf(az, el);
  const along = Math.max(1e-3, dir[0]*fwd[0] + dir[1]*fwd[1] + dir[2]*fwd[2]);
  const to = hitDist != null ? hitDist : (dist > 1 ? dist / along : MOVE_SCALE * 4);
  if (factor < 1 && to <= STANDOFF) return {aim, dist};            /* already there */
  const left = clamp(to * factor, STANDOFF, 2000), step = to - left;
  const eye2 = [0,1,2].map(i => eye[i] + dir[i] * step), depth = left * along;
  return {aim: [0,1,2].map(i => eye2[i] + fwd[i] * depth), dist: depth};
}
/* ---- follow the work ------------------------------------------------------
   The step framing puts the whole build on screen, which makes a nail a speck.
   Follow mode frames what is being fitted instead. A step is cut into shots -- the
   parts that move at the same time, boxed over the whole of their motion. The camera
   holds a shot while it plays and slides straight to the next one across the gap
   between them, so it never pulls back out to the wide view in the middle of a step.
   A shot of a board takes in whatever it is being joined to, so both pieces are on
   screen; a shot of fasteners keeps a margin of the board around them. */
const MIN_FOLLOW = 60, MIN_SHOT = 0.18, MAX_SHOT = 0.7, SHOT_SPREAD = 90;
const PIECE = 40, CONTEXT = 14, TOUCH = 8;
function movesIn(p, s) {
  if (+((p.spin || {})[s] || 0)) return true;
  const a = keyAt(p, s), b = keyAt(p, s + 1);
  return [0,1,2].some(i => Math.abs(a.at[i] - b.at[i]) > 1e-9 || Math.abs(a.rot[i] - b.rot[i]) > 1e-9);
}
const emptyBox = () => ({lo: [1e9,1e9,1e9], hi: [-1e9,-1e9,-1e9]});
const boxDiag = b => Math.hypot(b.hi[0]-b.lo[0], b.hi[1]-b.lo[1], b.hi[2]-b.lo[2]);
const growBox = (b, m) => ({lo: b.lo.map(c => c - m), hi: b.hi.map(c => c + m)});
const boxHits = (a, b) => [0,1,2].every(i => Math.min(a.hi[i], b.hi[i]) >= Math.max(a.lo[i], b.lo[i]));
function mergeBox(a, b) {
  for (let i = 0; i < 3; i++) { a.lo[i] = Math.min(a.lo[i], b.lo[i]); a.hi[i] = Math.max(a.hi[i], b.hi[i]); }
  return a;
}
function partBox(p, T, box) {
  const geo = p.geo || (p.geo = geometry(p)), {m, t} = pose(p, T);
  for (const v of geo.verts) {
    const w = apply(m, v, t);
    for (let i = 0; i < 3; i++) { box.lo[i] = Math.min(box.lo[i], w[i]); box.hi[i] = Math.max(box.hi[i], w[i]); }
  }
  return box;
}
/* Is there a clear line from the eye to the work, or is a board in the way? The work's
   own parts do not count, and nor does anything the camera is already past. */
function sightClear(T, eye, aim, skip) {
  const v = [0,1,2].map(i => aim[i] - eye[i]), len = Math.hypot(...v);
  if (len < 1e-6) return true;
  const d = v.map(c => c / len);
  for (const p of ASM.parts) {
    if (p.kind === 'tool' || skip.indexOf(p) >= 0 || !inScene(p, T) || alphaOf(p, T) <= 0.5) continue;
    const {m, t} = pose(p, T);
    const hit = rayBox(eye, d, m, t, p.size.map(c => c / 2));
    if (hit != null && hit < len - 2) return false;
  }
  return true;
}
const eyeAt = (aim, dist, a) => { const f = fwdOf(a.az, a.el); return [0,1,2].map(i => aim[i] - f[i] * dist); };
/* Where to stand to watch a fastening: behind the tool -- the side it is driven in from
   -- swung off-axis so you see it go in rather than look down its shaft, and tipped down
   a little. Angles are tried in turn and the first with a clear view of the work wins,
   so a nail on the far side of a panel is watched from the side the hammer is on. */
/* Every shot is set up the same way: the work dead centre, the camera a quarter turn
   above it -- 45 degrees -- on the side the tool works from, swung off-axis so you watch
   it go in. Work fitted from underneath is watched from 45 degrees below instead, which
   means lying on the floor looking up. Only the swing changes when something is in the
   way, and the tilt only as a last resort. */
const TILT = Math.PI / 4;
const SHOT_SWINGS = [0.45, -0.45, 0.9, -0.9, 1.35, -1.35, 2.1, -2.1, Math.PI, 0];
/* off 45 degrees, only when something is in the way: flatter first (work in the top
   corner of a wardrobe, or under a bed, can only be seen from nearly level) */
const TILT_TRIES = [0, -0.25, 0.25, -0.5, 0.5, -0.75, 0.75, -1.0, -1.25];
const FLOOR_EYE = 3;                     /* the camera may lie on the floor, not under it */
const BEHIND = 0.25;                     /* how squarely behind the work the camera must be */
const GLIDE_MS = 320;                    /* a glide that does not stop the build */
const SHOT_CLOSER = [1, 0.62, 0.42, 0.28];   /* tucked in a corner or under a board: get closer */
/* What the shot has to be able to see: the middle of it, and the parts themselves --
   a shot holding a cap on either side of a wardrobe has to see both, not just the air
   between them. At most a handful of points, so the search stays cheap. */
function shotTargets(shot, T) {
  /* aim a little out along the way the part came in: by the middle of its travel a screw
     is inside the board it is going into, and testing the line to its buried centre would
     call that board an obstruction -- what has to be visible is its head */
  const out = shot.out || [0, 0, 0], lift = c => c * 2.5;
  const pts = [shot.aim.map((c, i) => c + lift(out[i]))];
  const step = Math.max(1, Math.ceil(shot.parts.length / 3));
  for (let i = 0; i < shot.parts.length; i += step) {
    const t = pose(shot.parts[i], T).t;
    pts.push([0,1,2].map(k => t[k] + lift(out[k])));
  }
  return pts;
}
const SHOT_WHEN = [0.3, 0.45, 0.6];      /* moments through the shot the view must survive */
function pickAngles(shot, view, T) {
  const n = shot.out ? Math.hypot(...shot.out) : 0;
  const base = n > 1e-6 ? shot.out.map(c => c / n) : null;
  /* the side the tool works from; straight up or down gives no side, so keep the step's */
  const flat = base ? Math.hypot(base[0], base[2]) : 0;
  const az0 = flat > 0.1 ? Math.atan2(base[0], -base[2]) : view.az;   /* look back along it */
  /* fitted from underneath -- a screw driven up into the underside -- is watched from
     below; a board that simply rises as it is stood up is not */
  const tilt = base && !shot.piece && base[1] < -0.5 ? -TILT : TILT;
  const cands = [];
  for (const dEl of TILT_TRIES) for (const dAz of SHOT_SWINGS)
    cands.push({az: az0 + dAz, el: clamp(tilt + (tilt < 0 ? -dEl : dEl), -TILT - 0.5, TILT + 0.5), off: Math.abs(dEl)});
  /* 45 degrees first, and among those the smallest turn from the angle the step is
     normally watched from */
  cands.sort((p, q) => p.off - q.off ||
    Math.abs(wrapAngle(p.az - view.az)) - Math.abs(wrapAngle(q.az - view.az)));
  /* Behind the nail, always: it has to be driven AWAY from the camera, never towards it.
     The drive is the way the part travels as it seats, so the camera must be on the far
     side of it -- angles that would watch a nail coming at you are not candidates, even
     if the view from there would be clearer. */
  if (base) {
    const drive = base.map(c => -c);
    const behind = cands.filter(c => {
      const f = fwdOf(c.az, c.el);
      return f[0] * drive[0] + f[1] * drive[1] + f[2] * drive[2] >= BEHIND;
    });
    if (behind.length) { cands.length = 0; cands.push(...behind); }
  }
  /* Boards keep arriving while a shot plays, so an angle that is clear in the middle of
     it can be blocked earlier or later. Judge each candidate across the whole shot. */
  const when = SHOT_WHEN.map(f => Math.min(F, shot.t0 + (shot.t1 - shot.t0) * f));
  const work = when.map(t => ({t, targets: shotTargets(shot, t)}));
  /* Angle first, distance second: keeping the 45 degrees and stepping closer is a better
     answer than staying put and tilting the camera to something else. */
  let best = null;
  for (const c of cands) {
    for (const k of SHOT_CLOSER) {
      const dist = Math.max(MIN_FOLLOW * 0.45, shot.dist * k);
      const eye = eyeAt(shot.aim, dist, c);
      if (eye[1] < FLOOR_EYE) continue;               /* on the floor is fine, under it is not */
      let hidden = 0;
      for (const w of work) for (const pt of w.targets)
        if (!sightClear(w.t, eye, pt, shot.parts)) hidden++;
      if (!hidden) return {az: c.az, el: c.el, dist};
      if (!best || hidden < best.hidden) best = {az: c.az, el: c.el, dist, hidden};
    }
  }
  return best || {az: cands[0].az, el: cands[0].el, dist: shot.dist};
}
function focusShots(s, view, maxDist) {
  const moving = [];
  for (const p of ASM.parts) {
    if (p.kind === 'tool' || !movesIn(p, s)) continue;
    const [w0, w1] = win(p, s);
    if (!inScene(p, Math.min(F, s + w1))) continue;
    const box = emptyBox(), tail = emptyBox();
    for (const f of [w0, (w0 + w1) / 2, w1]) partBox(p, Math.min(F, s + f), box);
    /* the end of its travel, which is what a fitting shot frames: a leg is parked a
       metre away before it is screwed on, and framing that whole flight puts the leg
       itself far too far away to see */
    for (const k of [0.45, 0.72, 1]) partBox(p, Math.min(F, s + w0 + (w1 - w0) * k), tail);
    /* where it comes in from: poised at the start of its own motion, seated at the end.
       That is the side a screwdriver or hammer works from, so it is the side to watch. */
    /* the last quarter of the travel, not the whole flight: a leg carried across the
       floor and screwed up into the panel is fitted upward, whichever way it flew in */
    const b = pose(p, Math.min(F, s + w1)).t;
    const near = pose(p, Math.min(F, s + w0 + (w1 - w0) * 0.75)).t;
    const far = pose(p, Math.min(F, s + w0)).t;
    let out = [0,1,2].map(i => near[i] - b[i]);
    if (Math.hypot(...out) < 0.2) out = [0,1,2].map(i => far[i] - b[i]);
    const n = Math.hypot(...out);
    /* a board or a fitting, by how big the thing itself is -- not by how far it travels.
       A dowel or a leg flown in from across the room is still a fitting. */
    moving.push({t0: s + w0, t1: s + w1, box, tail, seat: b, part: p,
                 piece: Math.hypot(p.size[0], p.size[1], p.size[2]) > PIECE,
                 out: n > 1e-6 ? out.map(c => c / n) : null});
  }
  moving.sort((a, b) => a.t0 - b.t0 || a.t1 - b.t1);
  const shots = [];
  for (const m of moving) {
    const cur = shots[shots.length - 1];
    /* one shot per thing happening: parts that overlap in time, and short fastenings
       that would otherwise flick past one at a time, share a shot */
    /* Same shot if they happen at the same time, or if one alone would flick past --
       but only while they are near each other, and a shot never grows past MAX_SHOT.
       Without those two limits, one screw touching the next in time chained the whole
       step into a single wide shot, and two caps a wardrobe apart shared one. */
    const span = cur ? Math.max(cur.t1, m.t1) - cur.t0 : 0;
    const spread = cur ? boxDiag(mergeBox(mergeBox(emptyBox(), cur.box), m.box)) : 0;
    /* boards and fittings never share a shot, even when they move together: a dowel
       going into a rail gets its own close look, not the rail's wide one */
    /* One shot per fastening, so the nail going in is the thing in the middle of the
       screen. Only things happening at the same moment share a shot -- they cannot each
       be centred -- and then only when they are near each other; twelve dowels at once
       across a whole bed would frame none of them. Boards joining are the exception:
       seeing both is the point of that shot. */
    const nearEnough = m.piece || spread <= SHOT_SPREAD;
    const together = cur && span <= MAX_SHOT && cur.piece === m.piece && nearEnough &&
      m.t0 < cur.t1 - 1e-9;
    if (together) {
      mergeBox(cur.box, m.box);
      mergeBox(cur.tail, m.tail);
      cur.t1 = Math.max(cur.t1, m.t1);
      cur.parts.push(m.part);
      cur.seats.push(m.seat);
      if (m.out) cur.out = cur.out ? [0,1,2].map(c => cur.out[c] + m.out[c]) : m.out.slice();
    } else shots.push({t0: m.t0, t1: m.t1, box: mergeBox(emptyBox(), m.box),
                       tail: mergeBox(emptyBox(), m.tail), parts: [m.part], seats: [m.seat],
                       piece: m.piece, out: m.out ? m.out.slice() : null});
  }
  for (const shot of shots) {
    if (shot.piece) {                 /* a board moving, not a handful of fasteners */
      /* a board going on: bring in the boards it lands against, whole, so you see the join */
      const near = growBox(shot.box, TOUCH), T1 = Math.min(F, shot.t1);
      for (const p of ASM.parts) {
        if (p.kind === 'tool' || shot.parts.indexOf(p) >= 0 || !inScene(p, T1)) continue;
        const b = partBox(p, T1, emptyBox());
        if (boxDiag(b) > PIECE && boxHits(near, b)) mergeBox(shot.box, b);
      }
    } else shot.box = growBox(shot.tail, CONTEXT);     /* where the fitting lands */
    /* aim at the work itself, not at the middle of the space it travels through, so the
       fitting sits dead centre of the screen and flies in to it */
    const at = [0, 0, 0];
    for (const t of shot.seats) for (let i = 0; i < 3; i++) at[i] += t[i] / shot.seats.length;
    shot.aim = shot.piece ? [0,1,2].map(i => (shot.box.lo[i] + shot.box.hi[i]) / 2) : at;
    /* the view fits a sphere of r at 3r; 3.8 leaves a margin, so work at the corner of
       a shot is still inside a narrow window. Never wider than the step's own shot. */
    shot.dist = Math.min(maxDist || Infinity, Math.max(MIN_FOLLOW, boxDiag(shot.box) / 2 * 3.8));
    shot.frameDist = shot.dist;          /* what the framing asked for, before the search */
    const stand = pickAngles(shot, view, Math.min(F, (shot.t0 + shot.t1) / 2));
    shot.view = {az: stand.az, el: stand.el};
    shot.dist = stand.dist;
  }
  return {shots};
}
/* The camera at T: simply the shot that is playing. It never moves inside a shot -- the
   travelling happens between them, while the build is held still (see the pause in the
   frame loop), so the camera is always in place and stopped before a fastening starts.
   A pure function of T: scrub back and you get exactly the same shot. */
function followed(T, fallbackOf, cache, view) {
  const s = chapter(T);
  if (s >= F) return fallbackOf(s);                             /* done: the whole finished build */
  const shot = followShot(T, cache, view, fallbackOf);
  return shot ? {aim: shot.aim, dist: shot.dist, view: shot.view} : fallbackOf(s);
}
/* The shot playing at T, or null when the step has nothing moving in it. */
function followShot(T, cache, view, fallbackOf) {
  const s = chapter(T);
  if (s >= F) return null;
  const {shots} = cache[s] ||
    (cache[s] = focusShots(s, view || {az: 0, el: 0.35}, fallbackOf ? fallbackOf(s).dist : null));
  if (!shots.length) return null;
  let i = 0;
  while (i < shots.length - 1 && T >= shots[i + 1].t0) i++;
  return shots[i];
}
/* Where the shot changes within a step: the moments the build waits at while the camera
   travels to the next piece of work. */
function followCuts(s, cache, view, fallbackOf) {
  const {shots} = cache[s] ||
    (cache[s] = focusShots(s, view || {az: 0, el: 0.35}, fallbackOf ? fallbackOf(s).dist : null));
  return shots.slice(1).map(x => x.t0);
}
/* pose:end */

for (const p of ASM.parts) p.geo = geometry(p);

/* ---- camera: framed per step, eased in over the first quarter of it --- */
function extent(T) {
  const lo = [1e9,1e9,1e9], hi = [-1e9,-1e9,-1e9];
  for (const p of ASM.parts) {
    if (p.kind === 'tool' || !inScene(p, T)) continue;
    const {m, t} = pose(p, T);
    for (const v of p.geo.verts) {
      const w = apply(m, v, t);
      for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], w[i]); hi[i] = Math.max(hi[i], w[i]); }
    }
  }
  const r = Math.hypot(hi[0]-lo[0], hi[1]-lo[1], hi[2]-lo[2]) / 2;
  return {aim: [0,1,2].map(i => (lo[i] + hi[i]) / 2), dist: Math.max(200, r * 2.7)};
}
const TARGETS = {};
for (let s = 1; s <= F; s++) TARGETS[s] = extent(Math.min(F, s + 0.999));
const FOLLOW_CACHE = {};
/* Follow moves the camera between shots, never during one. There is no spare time in
   the timeline -- one screw starts as the last one seats -- so the build itself waits
   while the camera travels: it stops on the cut, glides over, and only then does the
   next fastening begin. */
let camPause = null;            /* {t0, ms, from, to} while the build is waiting */
function nextCut(T) {
  const s = chapter(T);
  let best = Math.min(F, s + 1);                 /* a new step is a cut of its own */
  for (const c of followCuts(s, FOLLOW_CACHE, viewOf(s), st => TARGETS[st])) if (c > T + 1e-9 && c < best) best = c;
  return best;
}
/* Where the camera should stand at T: the shot's own angle when it has one (a screw is
   watched from the side it is driven in from), else the step's angle. */
function followView(T) {
  const shot = follow ? followShot(T, FOLLOW_CACHE, viewOf(chapter(T)), st => TARGETS[st]) : null;
  return (shot && shot.view) || autoView(T);
}
/* Where the automatic camera wants to be at T: the shot, as a place to stand. */
function shotStand(at) {
  const c = camera(at), v = followView(at);
  return {eye: eyeAt(c.aim, c.dist, v), aim: c.aim};
}
/* The camera never jumps. A move during playback holds the build still while it travels
   (hold), and every other change of target -- scrubbing, jumping to a step, switching
   mode -- glides too, while the build carries on. */
function startPause(at) {
  const b4 = Math.max(1, at - 1e-6), af = Math.min(F, at + 1e-6);
  const from = shotStand(b4), to = shotStand(af);
  /* The camera travels in a straight line from where it stands to where it is going,
     and the point it looks at slides straight from one piece of work to the next. Both
     ends are the shot exactly: the work centred, the camera a quarter turn above it. */
  const d = Math.hypot(...[0,1,2].map(i => to.eye[i] - from.eye[i]));
  const slide = Math.hypot(...[0,1,2].map(i => to.aim[i] - from.aim[i]));
  if (d < 1 && slide < 1) return false;                        /* nowhere to go */
  camPause = {t0: performance.now(), ms: REDUCED ? 0 : clamp(150 + d * 1.6, 170, 900),
              eye0: from.eye, eye1: to.eye, aim0: from.aim, aim1: to.aim, hold: true};
  return true;
}
/* A glide that does not stop the build: it starts wherever the camera is on screen right
   now and chases the shot the timeline is on, so scrubbing and step jumps slide too. */
function glideToShot() {
  if (!follow || flight) return;
  const now = viewCam(T), f = fwdOf(az, el);
  const eye0 = [0,1,2].map(i => now.aim[i] - f[i] * now.dist);
  camPause = {t0: performance.now(), ms: REDUCED ? 0 : GLIDE_MS, eye0, aim0: now.aim, hold: false};
}
/* Where the camera is during a move: straight line in, straight line for what it watches.
   A non-holding glide chases the live target, which may itself still be moving. */
function pauseCam() {
  const k = camPause.ms <= 0 ? 1 : smooth((performance.now() - camPause.t0) / camPause.ms);
  const to = camPause.hold ? {eye: camPause.eye1, aim: camPause.aim1} : shotStand(T);
  const eye = lerp3(camPause.eye0, to.eye, k), aim = lerp3(camPause.aim0, to.aim, k);
  const look = [0,1,2].map(i => aim[i] - eye[i]);
  return {aim, dist: Math.hypot(...look), angles: anglesOf(look)};
}
function camera(T) {
  if (follow) return followed(T, s => TARGETS[s], FOLLOW_CACHE, viewOf(chapter(T)));
  const s = chapter(T), prev = TARGETS[Math.max(1, s - 1)], cur = TARGETS[s];
  const k = s > 1 ? smooth((T - s) / 0.25) : 1;
  return {aim: [0,1,2].map(i => prev.aim[i] + (cur.aim[i] - prev.aim[i]) * k),
          dist: prev.dist + (cur.dist - prev.dist) * k};
}

/* ---- drawing ---------------------------------------------------------- */
const $ = id => document.getElementById(id);
const cv = $('c'), ctx = cv.getContext('2d'), css = getComputedStyle(document.documentElement);
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
const VIEW = ASM.view || {az: 2.4, el: 0.5};
const AZ = VIEW.az, EL = VIEW.el;   /* the manual's own view */
/* Some steps are seen from another side -- PAX's back panel is nailed on from behind.
   Like the framing, the angle is a function of T, turned to over the first quarter of a step. */
const viewOf = s => (ASM.stepViews && ASM.stepViews[s]) || VIEW;
function autoView(T) {
  const s = chapter(T), prev = viewOf(Math.max(1, s - 1)), cur = viewOf(s);
  const k = s > 1 ? smooth((T - s) / 0.25) : 1;
  return {az: prev.az + wrapAngle(cur.az - prev.az) * k, el: prev.el + (cur.el - prev.el) * k};
}
let userTurned = false;       /* turn the camera yourself and it stays turned, until Reset view */
let follow = false;           /* Follow: frame what is being fitted, not the whole build */
try { follow = localStorage.getItem('rig.follow') === '1'; } catch (_) {}
let az = AZ, el = EL, orbit = false,   /* the camera holds still unless asked to turn */ dragging = false, last = null, zoomMul = 1;
let CX = 0, CY = 0, FOCAL = 0, DARK = false;
const LIGHT = (() => { const v = [-0.36, 0.86, 0.36], m = Math.hypot(...v); return v.map(x => x / m); })();

function readTheme() {
  const s = document.documentElement.getAttribute('data-theme');
  DARK = s ? s === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
}
readTheme();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', readTheme);
new MutationObserver(readTheme).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});

function resize() {
  const r = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
  cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  CX = r.width / 2; CY = r.height / 2 - 10; FOCAL = Math.min(r.width, r.height) * 1.5;
}
addEventListener('resize', resize);

const toHex = c => '#' + c.map(v => Math.round(v * 255).toString(16).padStart(2, '0')).join('');
function mix(color, k) {
  const [r, g, b] = color.map(v => v * 255), t = k < 0 ? 0 : 255, a = Math.abs(k);
  return `rgb(${Math.round(r + (t - r) * a)},${Math.round(g + (t - g) * a)},${Math.round(b + (t - b) * a)})`;
}
function normal([A, B, C]) {
  const u = [B[0]-A[0], B[1]-A[1], B[2]-A[2]], v = [C[0]-A[0], C[1]-A[1], C[2]-A[2]];
  return [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]];
}

/* ---- where the camera looks ---------------------------------------------
   By default each step frames itself. Double-click (or double-tap) anything and
   the camera flies there: that point becomes the centre it orbits and zooms
   around, keeping the angle you were looking from. Reset view (or Escape) flies
   back to the automatic framing. */
const FLY_MS = 750;
let flight = null;   /* {fromAim, fromDist, toAim, toDist, t0, back, fromAz, fromEl, toAz, toEl} */
const lerp3 = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);
function viewCam(T) {
  if (camPause && !flight) {    /* the build is waiting: the camera is on its way over */
    const c = pauseCam();
    return {aim: c.aim, dist: c.dist * zoomMul};
  }
  const auto = camera(T);
  if (!flight) return {aim: auto.aim, dist: auto.dist * zoomMul};
  const k = REDUCED ? 1 : smooth((performance.now() - flight.t0) / FLY_MS);
  const toAim = flight.back ? auto.aim : flight.toAim, toDist = flight.back ? auto.dist : flight.toDist;
  const home = flight.back ? autoView(T) : null;
  const toAz = flight.back ? home.az : flight.toAz, toEl = flight.back ? home.el : flight.toEl;
  if (toAz != null) {               /* turn on the way; once there, hand the angle back to the user */
    az = flight.fromAz + wrapAngle(toAz - flight.fromAz) * k;
    el = flight.fromEl + (toEl - flight.fromEl) * k;
    if (k >= 1 && !flight.back) flight.toAz = null;
  }
  const out = {aim: lerp3(flight.fromAim, toAim, k), dist: (flight.fromDist + (toDist - flight.fromDist) * k) * zoomMul};
  if (flight.back && k >= 1) { flight = null; userTurned = false; }
  return out;
}
function flyBack() {
  camPause = null;
  const cur = viewCam(T);
  zoomMul = 1;
  flight = {fromAim: cur.aim, fromDist: cur.dist, t0: performance.now(), back: true, fromAz: az, fromEl: el};
}
/* Double-click: go right to that spot, facing it. */
function focusAt(sx, sy) {
  const cur = viewCam(T);
  const {eye, dir} = viewRay(cur.aim, cur.dist, az, el, CX, CY, FOCAL, sx, sy);
  const hit = pick(T, eye, dir);
  if (!hit) return null;
  const to = arrival(eye, dir, hit.dist);
  zoomMul = 1;
  flight = {fromAim: cur.aim, fromDist: cur.dist, toAim: to.aim, toDist: to.dist, t0: performance.now(),
            back: false, fromAz: az, fromEl: el, toAz: to.az, toEl: to.el};
  return hit;
}

/* Painter's algorithm, done properly: the eye sits above the model, faces turned
   away from it are dropped, boards and steel are tiled and drawn back to front,
   and hardware is drawn last -- only the bits with a clear sight line to the eye.
   Half a stud inside its board is hidden because the board is in the way. */
const SMALL = new Set(['fastener', 'tool']), TILE = 12, SMALL_TILE = 1, MOUNTED_TILE = 3;
/* Drawn after the boards, shown where the eye can see it: hardware, tools, and anything
   lying flat on a board. Sorted against that board's own tiles, a plate 1.4 cm proud of
   it loses to the tile beside it whenever you look along the board. */
const isDetail = p => SMALL.has(p.kind) || !!p.mounted;
const even = (len, tile) => { const n = Math.max(1, Math.ceil(len / tile - 1e-9)); return [...Array(n + 1).keys()].map(i => i / n); };
/* Cut an edge on world grid lines when it runs along a world axis, so faces lying
   against each other are cut in the same places; evenly otherwise. */
function cuts(w0, e) {
  let a = 0; for (let k = 1; k < 3; k++) if (Math.abs(e[k]) > Math.abs(e[a])) a = k;
  const len = Math.hypot(...e);
  if ([0,1,2].some(k => k !== a && Math.abs(e[k]) > 1e-6 * Math.max(1, len))) return even(len, TILE);
  const x0 = w0[a], lo = Math.min(x0, x0 + e[a]), hi = Math.max(x0, x0 + e[a]), out = [0, 1];
  for (let g = Math.ceil(lo / TILE + 1e-9) * TILE; g < hi - 1e-6; g += TILE) out.push((g - x0) / e[a]);
  return out.sort((p, q) => p - q);
}
function blocked(eye, pt, m, t, half) {        /* does the sight line enter this box first? */
  const o = [0,1,2].map(i => m[0][i]*(eye[0]-t[0]) + m[1][i]*(eye[1]-t[1]) + m[2][i]*(eye[2]-t[2]));
  const dv = [0,1,2].map(i => m[0][i]*(pt[0]-eye[0]) + m[1][i]*(pt[1]-eye[1]) + m[2][i]*(pt[2]-eye[2]));
  let t0 = 0, t1 = 1;
  for (let i = 0; i < 3; i++) {
    if (Math.abs(dv[i]) < 1e-12) { if (Math.abs(o[i]) > half[i]) return false; continue; }
    let lo = (-half[i] - o[i]) / dv[i], hi = (half[i] - o[i]) / dv[i];
    if (lo > hi) [lo, hi] = [hi, lo];
    t0 = Math.max(t0, lo); t1 = Math.min(t1, hi);
    if (t0 > t1) return false;
  }
  return t0 < 1 - 1e-4;
}

function draw(T) {
  const {aim, dist} = viewCam(T);
  const ca = Math.cos(az), sa = Math.sin(az), ce = Math.cos(el), se = Math.sin(el);
  const eye = [aim[0] + dist*ce*sa, aim[1] + dist*se, aim[2] - dist*ce*ca];
  const cam = p => {
    const x = p[0]-aim[0], y = p[1]-aim[1], z = p[2]-aim[2], x1 = x*ca + z*sa, zc = -x*sa + z*ca;
    return [x1, y*ce + zc*se, -y*se + zc*ce + dist];
  };
  const proj = c => [CX + c[0] * FOCAL / c[2], CY - c[1] * FOCAL / c[2]];
  ctx.clearRect(0, 0, cv.width, cv.height);

  /* the floor, clipped to what is in front of the eye -- standing near it, a corner falls
     behind the camera and projecting it unclipped smears the floor across the screen */
  const R = 260, floor = clipNear([[-R,0,-R],[R,0,-R],[R,0,R],[-R,0,R]].map(cam));
  if (floor.length >= 3) {
    ctx.beginPath();
    floor.map(proj).forEach((q, i) => i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]));
    ctx.closePath(); ctx.fillStyle = css.getPropertyValue('--floor').trim(); ctx.fill();
  }

  const scene = ASM.parts.filter(p => inScene(p, T) && (showTools || p.kind !== 'tool'))
    .map(p => ({p, a: alphaOf(p, T), ...pose(p, T)}));

  const occluders = [];
  for (const {p, a, m, t} of scene) {
    if (isDetail(p) || p.shape !== 'box' || a < 0.5) continue;
    const vs = p.geo.verts.map(v => cam(apply(m, v, t)));
    const zmin = Math.min(...vs.map(q => q[2]));
    if (vs.some(q => q[2] <= NEAR)) {
      /* reaches behind the eye: its screen box is unknowable, so assume it covers
         everything -- dropping it let hardware show through a board zoomed in close */
      occluders.push({m, t, half: p.size.map(x => x / 2), x0: -Infinity, x1: Infinity, y0: -Infinity, y1: Infinity, zmin});
      continue;
    }
    const sp = vs.map(proj);
    occluders.push({m, t, half: p.size.map(x => x / 2),
      x0: Math.min(...sp.map(q => q[0])), x1: Math.max(...sp.map(q => q[0])),
      y0: Math.min(...sp.map(q => q[1])), y1: Math.max(...sp.map(q => q[1])), zmin});
  }
  const visible = pt => {
    const c = cam(pt);
    if (c[2] <= NEAR) return false;
    const [sx, sy] = proj(c);
    for (const o of occluders)
      if (sx >= o.x0 && sx <= o.x1 && sy >= o.y0 && sy <= o.y1 && o.zmin < c[2] && blocked(eye, pt, o.m, o.t, o.half)) return false;
    return true;
  };
  const centroid = ws => [0,1,2].map(k => ws.reduce((s, w) => s + w[k], 0) / ws.length);

  const big = [], small = [];
  for (const {p, a, m, t} of scene) {
    if (a <= 0) continue;
    const isSmall = isDetail(p), out = isSmall ? small : big;
    const tile = Math.max(...p.size) < 20 ? SMALL_TILE : MOUNTED_TILE;
    const world = p.geo.verts.map(v => apply(m, v, t));
    for (const f of p.geo.faces) {
      const W = f.map(i => world[i]), view = W.map(cam);
      /* a face reaching behind the eye is kept and tiled, and only the tiles behind it
         dropped -- dropping the whole face made the 2 m beam vanish when you zoomed in */
      const crosses = view.some(q => q[2] <= NEAR);
      const c = centroid(view), n = normal(view);
      if (n[0]*c[0] + n[1]*c[1] + n[2]*c[2] >= 0) continue;          /* turned away */
      const wn = normal(W), wm = Math.hypot(...wn) || 1;
      const lam = Math.max(0, (wn[0]*LIGHT[0] + wn[1]*LIGHT[1] + wn[2]*LIGHT[2]) / wm);
      const fill = mix(p.color, DARK ? -(0.44 - lam * 0.40) : (0.06 + lam * 0.44));
      if (f.length === 4) {
        const e1 = [0,1,2].map(k => W[1][k] - W[0][k]), e2 = [0,1,2].map(k => W[3][k] - W[0][k]);
        const us = isSmall ? even(Math.hypot(...e1), tile) : cuts(W[0], e1);
        const vs = isSmall ? even(Math.hypot(...e2), tile) : cuts(W[0], e2);
        if (us.length * vs.length > 4) {
          const P = (u, v) => [0,1,2].map(k => W[0][k] + u*(W[1][k]-W[0][k]) + v*(W[3][k]-W[0][k])
                                                + u*v*(W[0][k]-W[1][k]+W[2][k]-W[3][k]));
          const nu = us.length - 1, nv = vs.length - 1;
          for (let i = 0; i < nu; i++) for (let jj = 0; jj < nv; jj++) {
            const ws = [P(us[i], vs[jj]), P(us[i+1], vs[jj]), P(us[i+1], vs[jj+1]), P(us[i], vs[jj+1])];
            if (isSmall && !visible(centroid(ws))) continue;
            const cs = ws.map(cam);
            if (cs.some(q => q[2] <= NEAR)) continue;
            out.push({z: (cs[0][2]+cs[1][2]+cs[2][2]+cs[3][2]) / 4, pts: cs.map(proj), fill, alpha: a, p,
                      edges: [jj === 0, i === nu - 1, jj === nv - 1, i === 0]});
          }
          continue;
        }
      }
      if (crosses) continue;
      if (isSmall && !visible(centroid(W))) continue;
      out.push({z: c[2], pts: view.map(proj), fill, alpha: a, p, edges: null});
    }
  }

  const ink = css.getPropertyValue('--ink').trim();
  ctx.lineJoin = 'round';
  for (const group of [big, small]) {
    group.sort((a, b) => b.z - a.z);
    for (const q of group) {
      ctx.globalAlpha = q.alpha;
      ctx.beginPath();
      q.pts.forEach((pt, i) => i ? ctx.lineTo(pt[0], pt[1]) : ctx.moveTo(pt[0], pt[1]));
      ctx.closePath();
      ctx.fillStyle = q.fill;
      ctx.fill();
      if (q.edges) {
        ctx.strokeStyle = q.fill; ctx.lineWidth = 0.7; ctx.stroke();   /* close antialiasing seams */
        ctx.beginPath();
        q.edges.forEach((on, k) => {
          if (!on) return;
          const a = q.pts[k], b = q.pts[(k + 1) % 4];
          ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]);
        });
      }
      ctx.strokeStyle = ink;
      ctx.lineWidth = q.p.kind === 'fastener' ? 0.55 : 0.85;
      ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
}

/* ---- transport: two modes ---------------------------------------------
   Whole build: one timeline from the first step to the end, played like a
   single video. One step: the timeline is only the chosen step, so scrubbing
   stays inside it and Play plays that step and stops. */
const CLIP = 3.2;                 /* seconds a step takes to play, unless the model says */
const clipSeconds = s => (ASM.stepSeconds && ASM.stepSeconds[s]) || CLIP;
/* Playback speed: a multiplier on how fast the timeline runs, remembered per viewer.
   A slider from a quarter speed to double; the readout puts it back to 1x. */
const SPEED_MIN = 0.25, SPEED_MAX = 2, SPEED_KEY = 0.25;
let speed = 1;
try { const saved = +localStorage.getItem('rig.speed'); if (saved > 0) speed = clamp(saved, SPEED_MIN, SPEED_MAX); } catch (_) {}
const speedInput = $('speed'), speedVal = $('speedVal');
function setSpeed(v) {
  speed = Math.round(clamp(v, SPEED_MIN, SPEED_MAX) * 20) / 20;
  speedInput.value = String(speed);
  speedVal.textContent = speed.toFixed(2) + '\u00d7';
  try { localStorage.setItem('rig.speed', String(speed)); } catch (_) {}
}
setSpeed(speed);
speedInput.addEventListener('input', () => setSpeed(+speedInput.value));
speedVal.addEventListener('click', () => setSpeed(1));
let T = 1, playing = false, mode = 'whole', seg = 1, shownChapter = 0, lastNow = null;
const scrub = $('scrub'), playBtn = $('play'), rail = $('rail'), ticks = $('ticks');
const lo = () => mode === 'step' ? seg : 1;
const hi = () => mode === 'step' ? Math.min(F, seg + 0.999) : F;

function setPlaying(on) {
  playing = on;
  playBtn.textContent = on ? 'Pause' : 'Play';
  playBtn.setAttribute('aria-pressed', on);
}
function layoutScrub() {
  scrub.min = lo(); scrub.max = hi(); scrub.step = 0.001;
  scrub.disabled = hi() <= lo();
  scrub.setAttribute('aria-label', mode === 'step' ? 'Step ' + seg + ' timeline' : 'Whole build timeline');
  ticks.innerHTML = '';
  const marks = mode === 'step' ? [0, 0.25, 0.5, 0.75, 1] : [...Array(F).keys()].map(i => i / (F - 1));
  for (const q of marks) {
    const t = document.createElement('span'); t.style.left = (q * 100) + '%'; ticks.appendChild(t);
  }
}
function setMode(m) {
  mode = m;
  $('modeWhole').setAttribute('aria-pressed', m === 'whole');
  $('modeStep').setAttribute('aria-pressed', m === 'step');
  if (m === 'step') seg = chapter(T);
  T = clamp(T, lo(), hi());
  layoutScrub();
  shownChapter = 0;                          /* refresh the panels and the address */
}
function goStep(s, play) {                   /* whole build: play on from here; one step: just this */
  glideToShot();                             /* slide across to that step's first shot */
  if (mode === 'step') { seg = s; layoutScrub(); }
  T = s; setPlaying(play && s < F);
}

$('modeWhole').addEventListener('click', () => setMode('whole'));
$('modeStep').addEventListener('click', () => { setPlaying(false); setMode('step'); });
playBtn.addEventListener('click', () => {
  if (playing) { setPlaying(false); return; }
  if (hi() <= lo()) return;
  if (T >= hi() - 1e-6) T = lo();
  setPlaying(true);
});
scrub.addEventListener('input', () => {
  glideToShot();                     /* slide to the new shot instead of cutting to it */
  T = clamp(+scrub.value, lo(), hi());
  setPlaying(false);
});

for (let s = 1; s <= F; s++) {
  const b = document.createElement('button');
  b.type = 'button'; b.textContent = s === F ? 'Done' : s;
  b.setAttribute('aria-label', s === F ? 'Finished' : 'Step ' + s);
  if (s === F) b.classList.add('done');
  b.addEventListener('click', () => goStep(s, true));
  rail.appendChild(b);
}

/* ---- the side panels follow whichever step the playhead is in -------- */
/* one component may be several solids: "Centre beam (head hook)" is still the centre beam */
const baseName = p => p.name.replace(/\s*\([^)]*\)$/, '');
const groupKey = p => p.art || baseName(p).split(',')[0];
function groupOf(list) {
  const m = new Map();
  for (const p of list) {
    const k = groupKey(p);
    if (!m.has(k)) m.set(k, {label: baseName(p).split(',')[0], art: p.art, color: p.color, kind: p.kind, note: p.note, ids: new Set()});
    /* one component can be several solids -- "Carrier, left (web)" and "(flange)" are one carrier */
    m.get(k).ids.add(baseName(p));
  }
  for (const g of m.values()) g.n = g.ids.size;
  return [...m.values()].sort((a, b) => (a.kind === 'fastener') - (b.kind === 'fastener') || b.n - a.n);
}

function showChapter(s) {
  shownChapter = s;
  const done = s === F, shot = SHOTS.find(x => x.step === Math.min(s, ASM.steps));
  [...rail.children].forEach((b, i) => b.setAttribute('aria-current', i + 1 === s));
  $('head').textContent = done ? 'Finished — not a step in the manual' : 'Step ' + s + ' — what happens';
  $('note').textContent = ASM.stepNotes[s] || '';
  const fig = $('shot');                    /* left out of a page built --no-drawings */
  if (fig) {
    fig.src = shot.file;
    fig.alt = "The manual's drawing for step " + shot.step;
    $('cap').textContent = done ? 'the manual ends at step ' + ASM.steps : 'page ' + shot.page + ' of the PDF, cropped by Rig';
  }
  const ul = $('adds'); ul.innerHTML = '';
  const added = done ? [] : groupOf(ASM.parts.filter(p => firstStep(p) === s && p.kind !== 'tool'));
  if (!added.length) ul.innerHTML = '<li class="none">' + (done ? 'Every component is seated.'
    : 'Nothing new is fitted — this step moves or turns what is already there.') + '</li>';
  for (const g of added) {
    const li = document.createElement('li');
    li.innerHTML = '<span class="sw' + (g.kind === 'fastener' ? ' r' : '') + '" style="background:' + toHex(g.color) +
      '"></span><span class="q">' + g.n + '×</span><span>' + g.label + '</span>' +
      (g.art ? '<span class="art">' + g.art + '</span>' : '');
    ul.appendChild(li);
  }
  history.replaceState(null, '', mode === 'step' ? '#step-' + s : location.pathname + location.search);
}

function updateReadouts() {
  const s = chapter(T);
  if (s !== shownChapter) showChapter(s);
  scrub.value = T;
  const inStep = s < F ? Math.round((T - s) * 100) : 100;
  $('clock').textContent = (s === F ? 'Done' : 'Step ' + s + ' · ' + inStep + '%');
  const n = countComponents(COMPONENTS.filter(p => inScene(p, T)));
  $('readout').textContent = n + ' of ' + countComponents(COMPONENTS) + ' components in the scene';
}

function frame(now) {
  const dt = lastNow == null ? 0 : clamp((now - lastNow) / 1000, 0, 0.1);   /* never backwards */
  lastNow = now;
  if (camPause && performance.now() - camPause.t0 >= camPause.ms) {
    const held = camPause.hold;
    camPause = null;
    if (held && playing) {
      T = Math.min(hi(), T + 1e-5);            /* step over the cut and carry on */
      if (T >= hi()) setPlaying(false);
    }
  }
  if (playing && camPause) {
    /* waiting for the camera */
  } else if (playing) {
    const next = T + dt * speed / clipSeconds(chapter(T));
    const cut = follow ? nextCut(T) : Infinity;
    if (follow && next >= cut && cut <= hi()) {
      T = cut;                                  /* hold the build here for the camera */
      if (!startPause(cut) && (T = Math.min(hi(), cut + 1e-5)) >= hi()) setPlaying(false);
    } else {
      T = next;
      if (T >= hi()) { T = hi(); setPlaying(false); }
    }
  }
  if (orbit && !dragging) { az += 0.0012; userTurned = true; }
  if (!flight && !userTurned) {
    if (camPause) {            /* on its way to the next piece of work, the build waiting */
      const c = pauseCam();
      az = c.angles.az; el = c.angles.el;
    } else {
      const v = followView(T);
      az = v.az; el = v.el;
    }
  }
  updateReadouts();
  draw(T);
  requestAnimationFrame(frame);
}

/* ---- orbit, zoom, keys ------------------------------------------------ */
/* ---- moving around: orbit, pan, zoom -------------------------------------
   Mouse: drag to orbit; right-drag, middle-drag or shift-drag to pan; the wheel
   zooms toward whatever is under the cursor. Touch: one finger orbits, two fingers
   pan and pinch. Panning or zooming takes the camera off automatic framing right
   where it is; Reset view (or Escape) hands it back. */
const pointers = new Map();          /* pointerId -> [x, y] in canvas CSS px */
let gesture = null;                  /* 'orbit' | 'pan' | 'pinch' */
const local = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
function holdView() {                /* freeze the camera where it is, as a user-owned view */
  camPause = null;
  const cur = viewCam(T);
  flight = {fromAim: cur.aim, toAim: cur.aim.slice(), fromDist: cur.dist, toDist: cur.dist,
            t0: -Infinity, back: false};
  zoomMul = 1;
}
function heldView() {                /* a mid-flight or automatic camera is frozen first */
  if (!flight || flight.back || performance.now() - flight.t0 < FLY_MS) holdView();
  return flight;
}
function keepAboveFloor(aim, dist) {   /* however you move, the eye stays above the floor */
  const eyeY = aim[1] + Math.sin(el) * dist;
  return eyeY < NEAR ? [aim[0], aim[1] + (NEAR - eyeY), aim[2]] : aim;
}
function panBy(dx, dy) {
  const f = heldView(), a = keepAboveFloor(panAim(f.toAim, f.toDist, az, el, FOCAL, dx, dy), f.toDist);
  f.fromAim = a; f.toAim = a;
}
function zoomBy(factor, sx, sy) {
  const f = heldView(), z = zoomAt(f.toAim, f.toDist, az, el, CX, CY, FOCAL, sx, sy, factor);
  const a = keepAboveFloor(z.aim, z.dist);
  f.fromAim = a; f.toAim = a; f.fromDist = z.dist; f.toDist = z.dist;
}
function dollyBy(factor, sx, sy) {
  const f = heldView();
  const {eye, dir} = viewRay(f.toAim, f.toDist, az, el, CX, CY, FOCAL, sx, sy);
  const hit = pick(T, eye, dir);
  const z = dollyAt(f.toAim, f.toDist, az, el, CX, CY, FOCAL, sx, sy, hit ? hit.dist : null, factor);
  const a = keepAboveFloor(z.aim, z.dist);
  f.fromAim = a; f.toAim = a; f.fromDist = z.dist; f.toDist = z.dist;
}
function lookBy(dx, dy) {           /* turn the camera where it stands: eye fixed, view swings */
  userTurned = true;
  const f = heldView(), fw0 = fwdOf(az, el);
  const eye = [0,1,2].map(i => f.toAim[i] - fw0[i] * f.toDist);
  az += dx * 0.0085;
  el = clamp(el + dy * 0.006, -MAX_EL, MAX_EL);
  const fw = fwdOf(az, el), a = [0,1,2].map(i => eye[i] + fw[i] * f.toDist);
  f.fromAim = a; f.toAim = a;
}
cv.addEventListener('contextmenu', e => e.preventDefault());     /* right-drag pans, no menu */
cv.addEventListener('pointerdown', e => {
  pointers.set(e.pointerId, local(e));
  try { cv.setPointerCapture(e.pointerId); } catch (_) {}
  dragging = true;
  if (flight && (flight.back || performance.now() - flight.t0 < FLY_MS)) holdView();   /* grabbing stops a flight */
  /* Drag orbits. Shift-drag (or right/middle-drag) moves the camera without turning
     it. ⌥/Ctrl/⌘-drag turns it where it stands. Scrolling never moves it. */
  if (pointers.size >= 2) gesture = 'pinch';
  else if (e.button === 1 || e.button === 2 || e.shiftKey) gesture = 'pan';
  else if (e.ctrlKey || e.altKey || e.metaKey) gesture = 'look';
  else gesture = 'orbit';
  if (e.button === 1) e.preventDefault();                       /* no autoscroll on middle-drag */
});
cv.addEventListener('pointermove', e => {
  if (!pointers.has(e.pointerId)) return;
  const prev = pointers.get(e.pointerId), now = local(e);
  if (gesture === 'pinch' && pointers.size >= 2) {
    const otherId = [...pointers.keys()].find(id => id !== e.pointerId), other = pointers.get(otherId);
    const mid0 = [(prev[0] + other[0]) / 2, (prev[1] + other[1]) / 2], mid1 = [(now[0] + other[0]) / 2, (now[1] + other[1]) / 2];
    const d0 = Math.hypot(prev[0] - other[0], prev[1] - other[1]), d1 = Math.hypot(now[0] - other[0], now[1] - other[1]);
    panBy(mid1[0] - mid0[0], mid1[1] - mid0[1]);
    if (d0 > 4 && d1 > 4) dollyBy(d0 / d1, mid1[0], mid1[1]);
  } else if (gesture === 'pan') {
    panBy(now[0] - prev[0], now[1] - prev[1]);
  } else if (gesture === 'look') {
    lookBy(now[0] - prev[0], now[1] - prev[1]);
  } else if (gesture === 'orbit') {
    orbitBy((now[0] - prev[0]) * 0.0085, (now[1] - prev[1]) * 0.006);
  }
  pointers.set(e.pointerId, now);
});
function orbitBy(dAz, dEl) {
  userTurned = true;
  /* Orbiting may not swing the eye under the floor. Standing at a point (dist 0) there is
     nothing to swing, so the same move just looks around, straight up included. */
  const cur = viewCam(T);
  const floorEl = cur.dist > 1 ? Math.asin(clamp((NEAR - cur.aim[1]) / cur.dist, -1, 1)) : -MAX_EL;
  az += dAz;
  el = clamp(el + dEl, Math.min(el, Math.max(-MAX_EL, floorEl)), MAX_EL);
}
for (const ev of ['pointerup', 'pointercancel']) cv.addEventListener(ev, e => {
  pointers.delete(e.pointerId);
  if (pointers.size === 0) { dragging = false; gesture = null; }
  else gesture = null;               /* one finger lifted from a pinch: wait, do not lurch into an orbit */
});
/* Scrolling (or pinching, which the browser reports as a wheel event with ctrlKey) moves
   you toward or away from whatever is under the cursor, along the line between it and
   you. Hold Shift and the same swipe moves the camera along with your fingers, without
   turning it. macOS turns Shift+scroll sideways system-wide (vertical becomes
   horizontal and back), so on a Mac the two axes are swapped back before use. */
const WHEEL_SWAPPED = /Mac/.test(navigator.platform || navigator.userAgent);
cv.addEventListener('wheel', e => {
  const [sx, sy] = local(e);
  e.preventDefault();
  const px = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;   /* lines/pages to pixels */
  if (e.ctrlKey) { dollyBy(Math.pow(1.01, clamp(e.deltaY, -25, 25)), sx, sy); return; }
  if (!e.shiftKey) { dollyBy(Math.pow(1.0012, clamp(e.deltaY * px, -120, 120)), sx, sy); return; }
  let dx = e.deltaX * px, dy = e.deltaY * px;
  if (WHEEL_SWAPPED) [dx, dy] = [dy, dx];
  if (e.altKey) lookBy(-dx * 0.4, -dy * 0.4);
  else panBy(-dx, -dy);
}, {passive: false});
function showOrbit() { $('spin').textContent = orbit ? 'Orbit: on' : 'Orbit: off'; $('spin').setAttribute('aria-pressed', orbit); }
$('spin').addEventListener('click', () => { orbit = !orbit; showOrbit(); });
showOrbit();
$('reset').addEventListener('click', () => flyBack());
/* A double-click, or a double-tap: two taps close in time and place. Detected from
   raw pointer events because browsers do not reliably send dblclick for touch. */
let downAt = null, lastTap = null;
cv.addEventListener('pointerdown', e => {
  const plain = pointers.size === 1 && e.button === 0 && !e.shiftKey;
  downAt = plain ? [e.clientX, e.clientY] : null;
  if (!plain) lastTap = null;
});
cv.addEventListener('pointerup', e => {
  if (!downAt) return;
  const moved = Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]);
  downAt = null;
  if (moved > 6) { lastTap = null; return; }                 /* that was a drag */
  const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, now = performance.now();
  if (lastTap && now - lastTap.t < 350 && Math.hypot(x - lastTap.x, y - lastTap.y) < 14) { lastTap = null; focusAt(x, y); }
  else lastTap = {t: now, x, y};
});
function showFollowLabel() { $('follow').textContent = follow ? 'Follow: on' : 'Follow: off'; $('follow').setAttribute('aria-pressed', follow); }
$('follow').addEventListener('click', () => {
  follow = !follow;
  try { localStorage.setItem('rig.follow', follow ? '1' : '0'); } catch (_) {}
  showFollowLabel();
  flyBack();                      /* hand the camera back to the automatic framing, now following */
});
showFollowLabel();
let showTools = true;             /* the spanner and screwdriver at work; the bed is the same either way */
function showToolsLabel() { $('tools').textContent = showTools ? 'Tools: on' : 'Tools: off'; $('tools').setAttribute('aria-pressed', showTools); }
$('tools').addEventListener('click', () => { showTools = !showTools; showToolsLabel(); });
showToolsLabel();

addEventListener('keydown', e => {
  if (e.target instanceof Element && e.target.closest('input, button, textarea, select')) return;
  if (e.key === ' ') { e.preventDefault(); playBtn.click(); }
  else if (e.key === 'Escape') flyBack();
  else if (e.key === ',' || e.key === '<' || e.key === '.' || e.key === '>') {
    setSpeed(speed + (e.key === ',' || e.key === '<' ? -SPEED_KEY : SPEED_KEY));
  }
  else if (e.key === 'f' || e.key === 'F') $('follow').click();
  else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
    e.preventDefault();
    const s = chapter(T);
    goStep(e.key === 'ArrowLeft' ? (T - s > 0.05 ? s : Math.max(1, s - 1)) : Math.min(F, s + 1), false);
  }
});

/* ---- the full inventory ------------------------------------------------ */
let rows = '';
for (let s = 1; s <= ASM.steps; s++) {
  const g = groupOf(ASM.parts.filter(p => firstStep(p) === s && p.kind !== 'tool'));
  if (!g.length) continue;
  rows += '<tr class="hd"><td colspan="3">Step ' + s + '</td></tr>';
  for (const x of g) rows += '<tr><td>' + x.label + (x.note ? '<br><span class="sub">' + x.note + '</span>' : '') +
    '</td><td class="n">' + (x.art || '—') + '</td><td class="q">' + x.n + '×</td></tr>';
}
$('inv').innerHTML = rows;
$('notes').innerHTML = ASM.notes.map(n => '<li>' + n + '</li>').join('');

/* ---- go ---------------------------------------------------------------- */
resize();
layoutScrub();
const start = +((location.hash.match(/^#step-(\d+)$/) || [])[1] || 0);
if (start >= 1 && start <= F) { setMode('step'); goStep(start, false); }
else if (!REDUCED) goStep(1, true);          /* open on the whole build, playing */
updateReadouts();
requestAnimationFrame(frame);
