"""The bed as a set of components, animated through every step of the manual.

An assembly manual is not a picture of a finished bed with parts faded in. At
step 2 the headboard and footboard lie flat on the floor with glides pressed
into their edges and *nothing is joined to anything*. So a part here is not a
position; it is a list of keyed poses, and the whole scene is a pure function of
one number, `T`.

`T` runs from 1 to `final_step`. The span from 1.0 to 2.0 *is* step 1: at 1.0 the
hook screws hang over their holes, by 2.0 they have spun halfway into the board.
Scrub back to 1.0 and they unscrew. Because nothing depends on where you came
from, stepping backwards cannot leave parts behind -- the bug the previous
viewer had, which remembered the step it came from and kept drawing its parts.

A key at step `s` is the pose at the *start* of step `s`; the pose at its end is
the next key. Within a step, a part's motion can be confined to a window of that
step (`window`), so the frame closes first and the brackets go on after, and it
can turn about its own long axis while it moves (`spin`), which is what makes a
screw read as being screwed.

Hardware that is fixed into a board is attached to it (`parent`) and keyed in
the board's own frame. When the panels stand up at step 3 the studs and glides
ride along exactly, instead of being interpolated in a straight line across the
arc the board sweeps.

Dimensions are ordinary defaults and nothing here depends on them being right.
What is taken from the manual is the inventory, the step each component belongs
to, and what happens to it in that step.
"""
from __future__ import annotations

import base64
import json
import math
import struct
from dataclasses import dataclass, field, asdict
from pathlib import Path

OAK = (0.78, 0.66, 0.51)
OAK_DARK = (0.60, 0.48, 0.35)
PALE = (0.90, 0.87, 0.79)
STEEL = (0.66, 0.68, 0.72)
ZINC = (0.78, 0.79, 0.81)
BLACK = (0.26, 0.27, 0.30)
TOOL_RED = (0.78, 0.26, 0.20)
BOARD = (0.87, 0.86, 0.83)           # white melamine, a shade off so it reads on paper
HARDBOARD = (0.74, 0.72, 0.68)       # the back panel, grey as the manual draws it
PLASTIC = (0.95, 0.94, 0.91)
TAPE = (0.93, 0.76, 0.20)

FLAT = (-math.pi / 2, 0.0, 0.0)     # a panel laid face-up on the floor
APPEAR = 0.06                        # of a step: how long a new part takes to fade in


@dataclass
class Key:
    """The pose at the start of `step`: position, and turn (radians, X then Y then Z)."""
    step: int
    at: tuple[float, float, float]
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class Part3D:
    name: str
    size: tuple[float, float, float]     # extents in the part's own frame
    keys: list[Key]
    kind: str = "panel"                  # panel | steel | fastener | tool
    shape: str = "box"                   # box | cyl | hex | screw
    axis: int = 1                        # long axis, for cyl / hex / screw
    drive: int = 1                       # screw: +1 head at the +axis end, -1 at the -axis end
    color: tuple[float, float, float] = OAK
    art: str = ""                        # IKEA article number, where printed
    note: str = ""
    parent: str | None = None            # keyed in this part's frame, and moves with it
    pivot: tuple | None = None           # local point that travels straight while the part turns
    leaves: float | None = None          # when it leaves the scene: a tool, put away
    mounted: bool = False                # lies flat on a board: drawn after boards, by line of sight
    spin: dict = field(default_factory=dict)     # step -> turns about `axis` in that step
    window: dict = field(default_factory=dict)   # step -> (start, end) fraction of that step

    @property
    def first_step(self) -> int:
        return self.keys[0].step

    def win(self, step: int) -> tuple[float, float]:
        return tuple(self.window.get(step, (0.0, 1.0)))

    @property
    def appears(self) -> float:
        """The moment the part enters the scene: the start of its own motion."""
        return self.first_step + self.win(self.first_step)[0]


# -- rotation maths ------------------------------------------------------

def rot_matrix(rot) -> tuple:
    """X, then Y, then Z -- the same order the viewer applies."""
    rx, ry, rz = rot
    cx, sx, cy, sy, cz, sz = (math.cos(rx), math.sin(rx), math.cos(ry),
                              math.sin(ry), math.cos(rz), math.sin(rz))
    X = ((1, 0, 0), (0, cx, -sx), (0, sx, cx))
    Y = ((cy, 0, sy), (0, 1, 0), (-sy, 0, cy))
    Z = ((cz, -sz, 0), (sz, cz, 0), (0, 0, 1))
    return mat_mul(Z, mat_mul(Y, X))


def axis_matrix(axis: int, angle: float) -> tuple:
    r = [0.0, 0.0, 0.0]
    r[axis] = angle
    return rot_matrix(r)


def mat_mul(a, b) -> tuple:
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
                 for i in range(3))


def apply(m, v, t=(0.0, 0.0, 0.0)) -> tuple:
    return tuple(m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] + t[i]
                 for i in range(3))


def smooth(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


@dataclass
class Assembly:
    name: str
    parts: list[Part3D] = field(default_factory=list)
    steps: int = 0
    step_notes: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    step_seconds: dict = field(default_factory=dict)   # how long each step plays
    view: tuple = (2.4, 0.5)                           # the camera angle (az, el) most steps use
    step_views: dict = field(default_factory=dict)     # step -> (az, el) where a step is seen from elsewhere

    def __post_init__(self):
        self._by_name = {p.name: p for p in self.parts}

    @property
    def final_step(self) -> int:
        """One past the last numbered step: the end of step 10, everything seated."""
        return self.steps + 1

    # -- posing ----------------------------------------------------------

    @staticmethod
    def key_at(part: Part3D, step: int) -> Key:
        key = part.keys[0]
        for k in part.keys:
            if k.step <= step:
                key = k
        return key

    def local(self, part: Part3D, T: float) -> tuple[tuple, tuple]:
        """Rotation and translation in the parent's frame (or the world's) at `T`."""
        T = max(1.0, min(float(self.final_step), T))
        s = min(math.floor(T), self.final_step)
        f = T - s
        a, b = self.key_at(part, s), self.key_at(part, s + 1)
        w0, w1 = part.win(s)
        e = smooth((f - w0) / max(1e-9, w1 - w0))
        rot = tuple(a.rot[i] + (b.rot[i] - a.rot[i]) * e for i in range(3))
        if part.pivot is None:
            at = tuple(a.at[i] + (b.at[i] - a.at[i]) * e for i in range(3))
        else:
            # Move the pivot in a straight line and turn the part about it. A panel
            # tipped upright rocks on its bottom edge; turning it about its centre
            # instead sweeps that edge down through the floor.
            pa = apply(rot_matrix(a.rot), part.pivot, a.at)
            pb = apply(rot_matrix(b.rot), part.pivot, b.at)
            pp = tuple(pa[i] + (pb[i] - pa[i]) * e for i in range(3))
            rp = apply(rot_matrix(rot), part.pivot)
            at = tuple(pp[i] - rp[i] for i in range(3))
        turns = sum(float(n) for c, n in part.spin.items() if int(c) < s)
        turns += float(part.spin.get(s, 0.0)) * e
        m = rot_matrix(rot)
        if turns:
            m = mat_mul(m, axis_matrix(part.axis, 2 * math.pi * turns))
        return m, at

    def pose(self, part: Part3D, T: float) -> tuple[tuple, tuple]:
        """World rotation and translation of `part` at `T`."""
        m, t = self.local(part, T)
        if part.parent:
            pm, pt = self.pose(self._by_name[part.parent], T)
            m, t = mat_mul(pm, m), apply(pm, t, pt)
        return m, t

    def alpha(self, part: Part3D, T: float) -> float:
        if part.kind == "tool":           # tools cut in and out; no fade
            return 1.0 if ((T >= self.final_step or T >= part.appears - 1e-9)
                           and (part.leaves is None or T < part.leaves)) else 0.0
        out = 1.0
        if part.leaves is not None:
            if T >= part.leaves:
                return 0.0
            out = min(1.0, (part.leaves - T) / APPEAR)
        # Parts present when the build starts have nothing to fade in from.
        if T >= self.final_step or part.appears <= 1.0:
            return out
        return min(out, max(0.0, min(1.0, (T - part.appears) / APPEAR + 1e-9))) if T >= part.appears else 0.0

    def at_step(self, T: float) -> list[tuple[Part3D, tuple, tuple]]:
        """Every part in the scene at `T`, with its world rotation and translation."""
        return [(p, *self.pose(p, T)) for p in self.parts
                if (T >= self.final_step or T >= p.appears - 1e-9)
                and (p.leaves is None or T < p.leaves)]

    def world_verts(self, part: Part3D, T: float) -> list[tuple]:
        m, t = self.pose(part, T)
        return [apply(m, v, t) for v in _geometry(part)[0]]

    def chapter(self, T: float) -> int:
        return min(self.final_step, max(1, math.floor(T + 1e-9)))

    def to_dict(self) -> dict:
        return {"name": self.name, "steps": self.steps, "finalStep": self.final_step,
                "notes": self.notes, "stepNotes": self.step_notes, "params": self.params,
                "stepSeconds": self.step_seconds,
                "view": {"az": self.view[0], "el": self.view[1]},
                "stepViews": {s: {"az": v[0], "el": v[1]} for s, v in self.step_views.items()},
                "parts": [asdict(p) for p in self.parts]}

    # -- exporters (the finished bed) ------------------------------------

    def to_obj(self, path: Path) -> Path:
        lines, n = [f"# {self.name} -- generated by Rig"], 0
        for part, m, t in self.at_step(self.final_step):
            verts, faces = _geometry(part)
            lines.append(f"o {part.name.replace(' ', '_')}")
            for v in verts:
                x, y, z = apply(m, v, t)
                lines.append(f"v {x:.4f} {y:.4f} {z:.4f}")
            for f in faces:
                lines.append("f " + " ".join(str(n + i + 1) for i in f))
            n += len(verts)
        path.write_text("\n".join(lines) + "\n")
        return path

    def to_gltf(self, path: Path) -> Path:
        """glTF 2.0, one file, buffer inlined. Each part is a named node."""
        buf = bytearray()
        meshes, accessors, views, materials, mat_of, nodes = [], [], [], [], {}, []
        final = self.at_step(self.final_step)
        for part, _, _ in final:
            if part.color not in mat_of:
                mat_of[part.color] = len(materials)
                metal = part.kind in ("steel", "fastener")
                materials.append({
                    "name": f"m{len(materials)}",
                    "pbrMetallicRoughness": {
                        "baseColorFactor": [*part.color, 1.0],
                        "metallicFactor": 0.6 if metal else 0.0,
                        "roughnessFactor": 0.35 if metal else 0.75}})
        for part, m, t in final:
            verts, faces = _geometry(part)
            pos = [apply(m, v, t) for v in verts]
            tris = [i for f in faces for i in _fan(f)]
            normals = _normals(pos, tris)
            while len(buf) % 4:
                buf.append(0)
            p_off = len(buf)
            for v in pos:
                buf.extend(struct.pack("<3f", *v))
            n_off = len(buf)
            for v in normals:
                buf.extend(struct.pack("<3f", *v))
            i_off = len(buf)
            for i in tris:
                buf.extend(struct.pack("<H", i))
            base = len(views)
            views += [
                {"buffer": 0, "byteOffset": p_off, "byteLength": n_off - p_off, "target": 34962},
                {"buffer": 0, "byteOffset": n_off, "byteLength": i_off - n_off, "target": 34962},
                {"buffer": 0, "byteOffset": i_off, "byteLength": len(buf) - i_off, "target": 34963},
            ]
            lo = [min(v[i] for v in pos) for i in range(3)]
            hi = [max(v[i] for v in pos) for i in range(3)]
            a = len(accessors)
            accessors += [
                {"bufferView": base, "componentType": 5126, "count": len(pos),
                 "type": "VEC3", "min": lo, "max": hi},
                {"bufferView": base + 1, "componentType": 5126, "count": len(normals),
                 "type": "VEC3"},
                {"bufferView": base + 2, "componentType": 5123, "count": len(tris),
                 "type": "SCALAR"},
            ]
            meshes.append({"name": part.name, "primitives": [
                {"attributes": {"POSITION": a, "NORMAL": a + 1}, "indices": a + 2,
                 "material": mat_of[part.color]}]})
            nodes.append({"name": part.name, "mesh": len(meshes) - 1,
                          "extras": {"step": part.first_step, "article": part.art,
                                     "kind": part.kind}})
        gltf = {
            "asset": {"version": "2.0", "generator": f"Rig — {self.name}"},
            "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
            "nodes": nodes, "meshes": meshes, "materials": materials,
            "buffers": [{"byteLength": len(buf),
                         "uri": "data:application/octet-stream;base64,"
                                + base64.b64encode(bytes(buf)).decode()}],
            "bufferViews": views, "accessors": accessors,
        }
        path.write_text(json.dumps(gltf, separators=(",", ":")))
        return path


# -- geometry ------------------------------------------------------------

def _fan(face: list[int]) -> list[int]:
    return [i for k in range(1, len(face) - 1) for i in (face[0], face[k], face[k + 1])]


def _normals(pos, tris):
    acc = [[0.0, 0.0, 0.0] for _ in pos]
    for i in range(0, len(tris), 3):
        a, b, c = (pos[tris[i + k]] for k in range(3))
        u = [b[k] - a[k] for k in range(3)]
        v = [c[k] - a[k] for k in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        for k in range(3):
            for idx in (tris[i], tris[i + 1], tris[i + 2]):
                acc[idx][k] += n[k]
    out = []
    for n in acc:
        m = math.sqrt(sum(c * c for c in n)) or 1.0
        out.append(tuple(c / m for c in n))
    return out


def _prism(axis: int, z0: float, z1: float, r: float, seg: int, base: int = 0):
    """A closed `seg`-sided prism along `axis`, from z0 to z1, radius r."""
    u, v = [i for i in range(3) if i != axis]
    verts = []
    for end in (z0, z1):
        for k in range(seg):
            a = 2 * math.pi * k / seg
            p = [0.0, 0.0, 0.0]
            p[axis], p[u], p[v] = end, r * math.cos(a), r * math.sin(a)
            verts.append(tuple(p))
    faces = [[base + k, base + (k + 1) % seg, base + seg + (k + 1) % seg, base + seg + k]
             for k in range(seg)]
    faces.append([base + k for k in range(seg - 1, -1, -1)])
    faces.append([base + seg + k for k in range(seg)])
    if axis == 1:        # (u, v, axis) = (0, 2, 1) is not cyclic: the faces came out inside-out
        faces = [f[::-1] for f in faces]
    return verts, faces


def _geometry(part: Part3D):
    """Local-frame vertices and polygon faces for one part."""
    sx, sy, sz = (s / 2 for s in part.size)
    if part.shape == "box":
        verts = [(x * sx, y * sy, z * sz)
                 for x, y, z in ((-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                                 (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1))]
        faces = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4],
                 [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]
        return verts, faces
    ax = part.axis
    half = part.size[ax] / 2
    r = min(s for i, s in enumerate(part.size) if i != ax) / 2
    if part.shape == "cyl":
        return _prism(ax, -half, half, r, 12)
    if part.shape == "hex":
        return _prism(ax, -half, half, r, 6)
    if part.shape in ("spanner", "driver", "hammer"):
        return _tool_geometry(part)
    # screw: a shaft, and a hex head at the drive end -- six corners are what
    # let you see it turn.
    head = part.size[ax] * 0.16
    d = 1 if part.drive >= 0 else -1
    shaft_v, shaft_f = _prism(ax, -half * d, (half - head) * d, r, 10)
    head_v, head_f = _prism(ax, (half - head) * d, half * d, r * 1.9, 6, base=len(shaft_v))
    if d < 0:                       # keep faces wound outward when the ends swap
        shaft_f = [f[::-1] for f in shaft_f]
        head_f = [f[::-1] for f in head_f]
    return shaft_v + head_v, shaft_f + head_f


def _box_at(lo, hi, base: int = 0):
    corners = ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))
    verts = [tuple(hi[k] if c[k] else lo[k] for k in range(3)) for c in corners]
    faces = [[base + i for i in f] for f in
             ([0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7])]
    return verts, faces


def _tool_geometry(part: Part3D):
    """A spanner: hex ring on the fastener's axis, handle out along the next axis.
    A screwdriver: thin shaft from the screw head, then a fat grip. A hammer: a head
    along the fastener's axis with its face on the head, the handle out to one side."""
    ax = part.axis
    u, v = [i for i in range(3) if i != ax]
    if part.shape == "hammer":
        h = max((i for i in range(3) if i != ax), key=lambda i: part.size[i])
        w = [i for i in range(3) if i not in (ax, h)][0]
        d = 1 if part.drive >= 0 else -1
        reach = part.size[ax]
        lo, hi = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        lo[ax], hi[ax] = min(0.0, d * reach), max(0.0, d * reach)
        lo[h], hi[h], lo[w], hi[w] = -0.8, 0.8, -0.8, 0.8
        hv, hf = _box_at(lo, hi)
        c = d * reach * 0.75
        lo, hi = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        lo[ax], hi[ax] = c - 0.45, c + 0.45
        lo[h], hi[h], lo[w], hi[w] = 0.8, part.size[h], -0.45, 0.45
        gv, gf = _box_at(lo, hi, base=len(hv))
        return hv + gv, hf + gf
    if part.shape == "spanner":
        # The handle runs along whichever cross axis is longest, on the side `drive` says.
        h = max((i for i in range(3) if i != ax), key=lambda i: part.size[i])
        w = [i for i in range(3) if i not in (ax, h)][0]
        d = 1 if part.drive >= 0 else -1
        lo, hi = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        lo[ax], hi[ax] = -0.35, 0.35
        lo[h], hi[h] = min(d * 1.5, d * part.size[h]), max(d * 1.5, d * part.size[h])
        lo[w], hi[w] = -part.size[w] / 2, part.size[w] / 2
        hv, hf = _box_at(lo, hi)
        rv, rf = _prism(ax, -0.4, 0.4, 1.9, 6, base=len(hv))
        return hv + rv, hf + rf
    d = 1 if part.drive >= 0 else -1
    reach = part.size[ax]
    tip, neck, end = 0.0, d * reach * 0.42, d * reach
    sv, sf = _prism(ax, min(tip, neck), max(tip, neck), 0.28, 8)
    gv, gf = _prism(ax, min(neck, end), max(neck, end), 1.1, 10, base=len(sv))
    return sv + gv, sf + gf


def _fastener(name, size, seated, normal, step, *, art="", shape="cyl", axis=1,
              drive=1, color=ZINC, kind="fastener", note="", poise=7.0,
              spin=0.0, window=(0.0, 1.0), parent=None) -> Part3D:
    """A component fitted during `step`: poised off its seat along `normal` at the
    start of the step, seated by its end -- the manual's arrow, played out."""
    off = tuple(seated[i] + normal[i] * poise for i in range(3))
    return Part3D(name=name, size=size, shape=shape, axis=axis, drive=drive, color=color,
                  kind=kind, art=art, note=note, parent=parent,
                  spin={step: spin} if spin else {}, window={step: tuple(window)},
                  keys=[Key(step, off), Key(step + 1, tuple(seated))])


def _stagger(i: int, n: int, start: float, end: float, overlap: float = 1.6):
    """The window for the i-th of n parts fitted one after another in [start, end]."""
    slot = (end - start) / n
    return (start + i * slot, min(end, start + i * slot + slot * overlap))


def _in_turn(step: int, groups, start: float, end: float, overlap: float = 1.0) -> None:
    """Re-time a step to run one piece of work at a time: a component, then the fasteners
    that fix it, then the next component -- not both components and then both sets of
    screws. That is how the manual's callouts draw it (a bracket with its own screws),
    and it stops anyone following the work having to cross the build and come back.

    Each group is a list of items; an item is a part, or several parts that go in
    together (a bracket and the leg that is part of it)."""
    items = [item for g in groups for item in g]
    if not items:
        return
    slot = (end - start) / len(items)
    for i, item in enumerate(items):
        w0 = start + i * slot
        for part in (item if isinstance(item, (list, tuple)) else [item]):
            part.window[step] = (w0, min(end, w0 + slot * overlap))


# -- tools ---------------------------------------------------------------

TOOL_SECONDS = {"spanner": 0.45, "driver": 0.45, "hammer": 0.22}   # extra play time per use


def _tool_visit(f: Part3D, s: int, tool: str) -> Part3D:
    """One use of a tool on fastener `f` during step `s`. It is attached to the
    fastener, so it rides and turns with it, and it is there only while that
    fastener moves -- fastenings are staggered, so one tool of a kind at a time."""
    w0, w1 = f.win(s)
    ax = f.axis
    u, v = [i for i in range(3) if i != ax]
    at = [0.0, 0.0, 0.0]
    size = [2.2, 2.2, 2.2]
    handle_sign = 1
    if tool == "spanner":
        if f.shape == "screw":             # on the hex at the drive end
            at[ax] = f.drive * (f.size[ax] / 2 - 0.08 * f.size[ax])
            handle = u                     # a flat panel: nothing in the way
        else:
            # A nut sits in a corner against a side rail. Its quarter turn is about
            # +z, which carries +x toward +y and +y toward -x, so: on the right, start
            # the handle up and it swings inward; on the left, start it inward (+x)
            # and it swings up. Either way it stays inside the bed and off the floor.
            handle = 1 if f.keys[-1].at[0] > 0 else 0
        other = [i for i in range(3) if i not in (ax, handle)][0]
        size[ax], size[handle], size[other] = 0.8, 17.0, 2.2
        name, shape, color, art = f"Spanner on {f.name}", "spanner", STEEL, "113453"
        note = "the spanner from the hardware list"
    elif tool == "hammer":
        at[ax] = f.drive * f.size[ax] / 2   # the face on the head
        size[ax], size[u], size[v] = 4.5, 20.0, 1.6
        name, shape, color, art = f"Hammer on {f.name}", "hammer", TOOL_RED, ""
        note = "a hammer: not supplied"
    else:
        at[ax] = f.drive * f.size[ax] / 2   # tip on the screw head
        size[ax] = 16.0
        name, shape, color, art = f"Screwdriver on {f.name}", "driver", TOOL_RED, ""
        note = "a screwdriver: not supplied, but every screw needs one"
    if s != f.first_step:                  # a second visit, later in the build
        name += f" (step {s})"
    return Part3D(
        name, tuple(size), kind="tool", shape=shape, axis=ax,
        drive=handle_sign if shape == "spanner" else f.drive,
        color=color, art=art, note=note, parent=f.name, leaves=s + w1,
        keys=[Key(s, tuple(at)), Key(s + 1, tuple(at))], window={s: (w0, w1)})


def _tool_visits(parts: list, jobs) -> dict:
    """Add a tool visit for each (fastener, step, tool). Returns the extra seconds
    each step plays for them, so a busy step is still watchable."""
    extra: dict = {}
    for f, s, tool in jobs:
        parts.append(_tool_visit(f, s, tool))
        extra[s] = extra.get(s, 0.0) + TOOL_SECONDS[tool]
    return extra


def _transpose(m) -> tuple:
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))


def _euler(m) -> tuple:
    """The (X, Y, Z) turn that `rot_matrix` turns back into `m`."""
    if abs(m[2][0]) > 1 - 1e-9:            # straight up or down: X and Z are one turn
        return (0.0, -math.copysign(math.pi / 2, m[2][0]), math.atan2(-m[0][1], m[1][1]))
    return (math.atan2(m[2][1], m[2][2]), -math.asin(m[2][0]), math.atan2(m[1][0], m[0][0]))


def _mirror_x(parts: list) -> None:
    """Reflect a whole build left for right, in place. A reflection keeps turns about
    x and reverses turns about y and z, so a key's (X, Y, Z) turn becomes (X, -Y, -Z);
    every key, in whatever frame, gets the same treatment, so children stay on their
    parents. Screws along x swap which end their head is. Spins are left alone: a
    screw still turns clockwise going in."""
    for p in parts:
        p.keys = [Key(k.step, (-k.at[0], k.at[1], k.at[2]), (k.rot[0], -k.rot[1], -k.rot[2]))
                  for k in p.keys]
        if p.pivot is not None:
            p.pivot = (-p.pivot[0], p.pivot[1], p.pivot[2])
        if p.axis == 0:
            p.drive = -p.drive


def _local_to(frame_rot, frame_at, world_at, world_rot=(0.0, 0.0, 0.0)):
    """A world pose, written in the frame of a part standing at (frame_at, frame_rot)."""
    rt = _transpose(rot_matrix(frame_rot))
    at = apply(rt, tuple(world_at[i] - frame_at[i] for i in range(3)))
    return at, _euler(mat_mul(rt, rot_matrix(world_rot)))


# -- the MALM low bed frame, step by step --------------------------------

def malm_low_bed(mattress_w: float = 140.0, mattress_l: float = 200.0,
                 board_t: float = 3.4, side_h: float = 26.0,
                 floor_gap: float = 1.5, head_h: float = 61.7) -> Assembly:
    ow = mattress_w + 2 * board_t
    ol = mattress_l + 2 * board_t
    y_rail = floor_gap + side_h / 2
    z_head_c = -ol / 2 + board_t / 2
    z_foot_c = ol / 2 - board_t / 2
    x_rail = (ow - board_t) / 2               # side rail centre, right hand
    x_in = ow / 2 - board_t                   # inner face of a side rail
    rail_len = ol - 2 * board_t
    x_joint = x_in - 2.0                      # where a stud sits, just inside a rail
    UP = (0.0, 0.0, 0.0)
    ENDS = ((-1, "head"), (1, "foot"))        # nz: which end; inward is -nz
    SIDES = ((-1, "left"), (1, "right"))

    parts: list[Part3D] = []

    # ---- the four boards ----------------------------------------------
    # Panel frames: x across, y up when standing, +z the face that ends up
    # inside the bed. The footboard is turned half round so its inside face
    # is the one that faces the headboard.
    parts.append(Part3D(
        "Headboard", (ow, head_h, board_t), kind="panel", color=OAK,
        note="flat for steps 1-2, stood up in step 3",
        pivot=(0.0, -head_h / 2, -board_t / 2),
        keys=[Key(1, (0, board_t / 2, -ol / 2 - 6), FLAT),
              Key(4, (0, floor_gap + head_h / 2, z_head_c), UP)],
        window={3: (0.0, 0.42)}))
    parts.append(Part3D(
        "Footboard", (ow, side_h, board_t), kind="panel", color=OAK,
        note="flat for steps 1-2, stood up in step 3, joined in step 4",
        pivot=(0.0, -side_h / 2, -board_t / 2),
        keys=[Key(1, (0, board_t / 2, ol / 2 - 22), (-math.pi / 2, math.pi, 0)),
              Key(4, (0, y_rail, z_foot_c + 46), (0, math.pi, 0)),
              Key(5, (0, y_rail, z_foot_c), (0, math.pi, 0))],
        window={3: (0.0, 0.42), 4: (0.0, 0.5)}))
    for sgn, side in SIDES:
        parts.append(Part3D(
            f"Side rail, {side}", (board_t, side_h, rail_len), kind="panel", color=OAK,
            note="set out in step 3, brought in and fixed in step 4",
            keys=[Key(3, (sgn * (x_rail + 17), y_rail, 14)),
                  Key(5, (sgn * x_rail, y_rail, 0))],
            window={3: (0.42, 1.0), 4: (0.0, 0.5)}))

    boards = (("Headboard", "headboard", head_h, y_rail - (floor_gap + head_h / 2), 1),
              ("Footboard", "footboard", side_h, 0.0, -1))

    # ---- step 1: hook screws, driven halfway into the flat panels ------
    # The drawing: a spanner on the hex, a turning arrow, and the machine-thread
    # half left standing -- it is the stud the corner bracket goes over later.
    i = 0
    for parent, label, _, ly, xs in boards:
        for sgn, side in SIDES:
            parts.append(_fastener(
                f"Hook screw, {label} {side}", (0.9, 0.9, 7.0),
                (xs * sgn * x_joint, ly, board_t / 2 + 0.5), (0, 0, 1), 1,
                shape="screw", axis=2, art="114334", parent=parent, poise=4.0,
                spin=4.5, window=_stagger(i, 4, 0.04, 0.96, 1.0),
                note="4x in the hardware list; driven halfway, stud left standing"))
            i += 1

    # ---- step 2: glides, pressed into the panels' bottom edges ---------
    i = 0
    for parent, label, h, _, xs in boards:
        for k, where in enumerate(("left", "centre", "right")):
            parts.append(_fastener(
                f"Glide, {label} {where}", (4.2, floor_gap, 2.6),
                (xs * (k - 1) * (ow / 2 - 26), -h / 2 - floor_gap / 2, 0.0),
                (0, -1, 0), 2, shape="box", color=BLACK, art="102372",
                parent=parent, poise=5.0, window=_stagger(i, 6, 0.04, 0.96),
                note="6x in the hardware list; pressed into the bottom edge. A pad "
                     "on two pegs -- read from the drawing as a floor glide"))
            i += 1

    # ---- step 3: dowels into the four rail ends -------------------------
    g = 0
    for sgn, side in SIDES:
        for nz, end in ENDS:
            for k, f in enumerate((0.28, 0.5, 0.72)):
                parts.append(_fastener(
                    f"Dowel, {side} rail {end} {k + 1}", (0.8, 0.8, 3.2),
                    (0.0, side_h * (f - 0.5), nz * rail_len / 2), (0, 0, nz), 3,
                    axis=2, color=OAK_DARK, art="101359", parent=f"Side rail, {side}",
                    poise=5.0, window=_stagger(g, 4, 0.5, 0.98),
                    note="12x in the hardware list"))
            g += 1

    # ---- step 4: brackets over the studs, nuts tightened -----------------
    corners = []
    for sgn, side in SIDES:
        for nz, end in ENDS:
            inward = -nz
            z_i = nz * (ol / 2 - board_t)
            bracket = _fastener(
                f"Corner bracket, {side} {end}", (2.6, 5.0, 2.0),
                (sgn * x_joint, y_rail, z_i + inward * 2.0), (0, 1, 0), 4,
                shape="box", color=STEEL, art="122998", poise=8.0,
                window=(0.5, 0.72), note="4x in the hardware list")
            nut = _fastener(
                f"Nut, {side} {end}", (2.4, 2.4, 1.3),
                (sgn * x_joint, y_rail, z_i + inward * 3.7), (0, 0, inward), 4,
                shape="hex", axis=2, art="114254", poise=6.0, spin=0.25,
                # a quarter turn: in a corner against the rail a spanner swings,
                # it does not spin
                window=(0.6, 1.0), note="4x in the hardware list")
            parts += [bracket, nut]
            corners.append([bracket, nut])       # each corner finished before the next
    _in_turn(4, corners, 0.5, 1.0)
    # ---- step 5: the steel carriers that hold the mattress --------------
    # The rails arrive bare in step 3; the carriers go onto their inside faces in
    # step 5, then the screws. Attached to the rail, which is fixed by then.
    web_h, flange_w, steel_t = 3.0, 3.5, 0.4
    y_carrier = floor_gap + side_h - 7.0          # top of the flange
    carrier_len = rail_len - 6
    for g, (sgn, side) in enumerate(SIDES):
        inward_x = -sgn
        for label, size, x, y in (
                ("web", (steel_t, web_h, carrier_len),
                 inward_x * (board_t / 2 + steel_t / 2), y_carrier - web_h / 2),
                ("flange", (flange_w, steel_t, carrier_len),
                 inward_x * (board_t / 2 + flange_w / 2), y_carrier - steel_t / 2)):
            parts.append(Part3D(
                f"Carrier, {side} ({label})", size, kind="steel", color=STEEL, mounted=True,
                parent=f"Side rail, {side}",
                note="holds the mattress; fitted to the inside of the side rail in step 5",
                keys=[Key(5, (x + inward_x * 7.0, y - y_rail + 9.0, 0.0)),
                      Key(6, (x, y - y_rail, 0.0))],
                window={5: _stagger(g, 2, 0.0, 0.36)}))

    # ...and screwed on once both are in place.
    i = 0
    for sgn, side in SIDES:
        for k in range(8):
            z = -carrier_len / 2 + 10 + k * (carrier_len - 20) / 7
            parts.append(_fastener(
                f"Carrier screw, {side} {k + 1}", (3.4, 0.55, 0.55),
                (sgn * (x_in + 0.9), y_carrier - web_h / 2, z), (-sgn, 0, 0), 5,
                shape="screw", axis=0, drive=-sgn, art="110789", poise=5.0,
                spin=2.5, window=_stagger(i, 16, 0.38, 1.0, 1.0),
                note="16x here (18x for the 220 cm bed), plus 4x in step 6"))
            i += 1

    # ---- step 6: a centre bracket on each end panel ---------------------
    # 116791, as the hardware page draws it: a plate screwed to the panel, a tab
    # bent forward at each bottom corner for a diagonal strap, and a ledge across
    # the front that the centre beam's hooked ends drop over in step 9.
    y_strap = y_carrier - steel_t - 0.15          # the straps run flat at this height
    plate_t, plate_h = 0.3, 7.0
    y_plate_bottom = y_strap + 0.15               # the tabs rest on the strap ends
    y_plate = y_plate_bottom + plate_h / 2
    ledge_h, ledge_d = 1.2, 1.4
    y_ledge = y_plate_bottom + ledge_h / 2
    tab_x = 5.4
    j = 0
    bracket_jobs: list = []
    for g, (nz, end) in enumerate(ENDS):
        inward = -nz
        z_i = nz * (ol / 2 - board_t)
        plate = _fastener(
            f"Centre bracket, {end}", (9.0, plate_h, plate_t),
            (0, y_plate, z_i + inward * plate_t / 2), (0, 0.4, inward), 6,
            shape="box", color=BLACK, kind="steel", art="116791", poise=9.0,
            window=_stagger(g, 2, 0.0, 0.45), note="2x in the hardware list")
        plate.mounted = True            # flat on the panel: drawn by line of sight, not sorted against it
        parts.append(plate)
        kids = []
        # The rest of the same bracket, fixed to the plate and keyed in its frame.
        for label, size, at in (
                ("ledge", (5.0, ledge_h, ledge_d),
                 (0.0, y_ledge - y_plate, inward * (plate_t / 2 + ledge_d / 2))),
                ("tab left", (2.2, 0.3, 2.4),
                 (-tab_x, 0.15 - plate_h / 2, inward * (plate_t / 2 + 1.2))),
                ("tab right", (2.2, 0.3, 2.4),
                 (tab_x, 0.15 - plate_h / 2, inward * (plate_t / 2 + 1.2)))):
            kid = Part3D(
                f"Centre bracket, {end} ({label})", size, kind="steel", color=BLACK,
                art="116791", mounted=True, parent=plate.name, note="part of the same bracket",
                keys=[Key(6, at), Key(7, at)], window=dict(plate.window))
            parts.append(kid)
            kids.append(kid)
        screws = []
        for dx in (-2.8, 2.8):
            screw = _fastener(
                f"Bracket screw, {end} {j % 2 + 1}", (0.55, 0.55, 3.4),
                (dx, y_plate + 1.8, z_i - inward * 1.1), (0, 0, inward), 6,
                shape="screw", axis=2, drive=inward, art="110789", poise=5.0,
                spin=3.0, window=(0.45, 1.0),
                note="2x per bracket, as in the step 6 callout")
            parts.append(screw)
            screws.append(screw)
            j += 1
        # the plate (with the rest of the bracket) and then its own screws, as the
        # callout draws it, before anything happens at the other end
        bracket_jobs.append([[plate] + kids] + screws)

    _in_turn(6, bracket_jobs, 0.0, 1.0)

    # ---- step 7: the four diagonal straps, and their screws -------------
    # The long slotted 117228 straps run from the centre bracket on each end panel
    # to the middle of each side rail -- the diagonals in every drawing from step 7
    # on. Head and foot straps meet there, their ends side by side.
    straps, i = [], 0
    for nz, end in ENDS:
        inward = -nz
        z_i = nz * (ol / 2 - board_t)
        for sgn, side in SIDES:
            A = (sgn * tab_x, y_strap, z_i + inward * (plate_t + 1.2))   # under the bracket's tab
            B = (sgn * (x_in - 1.8), y_strap, nz * 3.0)
            dx, dz = B[0] - A[0], B[2] - A[2]
            mid = ((A[0] + B[0]) / 2, y_strap, (A[2] + B[2]) / 2)
            yaw = math.atan2(dx, dz)
            strap = Part3D(
                f"Diagonal strap, {end} {side}", (2.4, 0.3, math.hypot(dx, dz) + 3.0),
                kind="steel", color=STEEL, art="117228",
                note="4x in the hardware list: the long slotted strap",
                keys=[Key(7, (mid[0], mid[1] + 10, mid[2]), (0, yaw, 0)),
                      Key(8, mid, (0, yaw, 0))],
                window={7: (0.0, 0.4)})
            parts.append(strap)
            straps.append((A, B, end, side, strap))
            i += 1
    strap_jobs = []
    for A, B, end, side, strap in straps:
        screws = []
        for P, where, top in ((A, "bracket end", y_strap + 0.45), (B, "rail end", y_carrier)):
            screw = _fastener(
                f"Strap screw, {end} {side} {where}", (0.45, 2.2, 0.45),
                (P[0], top + 0.2, P[2]), (0, 1, 0), 7, shape="screw", axis=1,
                art="117327", poise=6.0, spin=3.0, window=(0.4, 1.0),
                note="4x at the brackets and 4x at the rails; 4x more in step 8")
            parts.append(screw)
            screws.append(screw)
        strap_jobs.append([strap] + screws)      # a strap, then the screws that hold it
    _in_turn(7, strap_jobs, 0.0, 1.0)

    # ---- step 8: four more through the slots in the carriers ------------
    i = 0
    for nz, end in ENDS:
        for sgn, side in SIDES:
            parts.append(_fastener(
                f"Slot screw, {end} {side}", (0.45, 2.2, 0.45),
                (sgn * (x_in - 2.2), y_carrier + 0.2, nz * (carrier_len / 2 - 8)),
                (0, 1, 0), 8, shape="screw", axis=1, art="117327", poise=6.0, spin=3.0,
                window=_stagger(i, 4, 0.05, 0.95, 1.0), note="through the slots in the carriers"))
            i += 1

    # ---- step 9: the centre beam drops onto the brackets ----------------
    # One piece (it has a sliding section, but the manual never shows it being put
    # together). Its ends are hooked: lowered in, each hook drops over the ledge on a
    # centre bracket and the bar comes to rest on top of the ledge.
    beam_h, beam_w, hook_d = 4.0, 4.5, 0.5
    y_beam = y_plate_bottom + ledge_h + beam_h / 2
    beam_len = 2 * (ol / 2 - board_t - plate_t - 0.05)   # stops just short of the plates
    half_len = beam_len / 2
    parts.append(Part3D(
        "Centre beam", (beam_w, beam_h, beam_len), kind="steel", color=STEEL,
        note="one piece, lowered in step 9; its hooked ends drop over the brackets' ledges",
        keys=[Key(9, (0, y_beam + 30, 0)), Key(10, (0, y_beam, 0))],
        window={9: (0.0, 0.8)}))
    for nz, end in ENDS:
        inward = -nz
        ledge_front = nz * (ol / 2 - board_t) + inward * (plate_t + ledge_d)
        at = (0.0, y_ledge - y_beam, ledge_front + inward * hook_d / 2)
        parts.append(Part3D(
            f"Centre beam ({end} hook)", (beam_w, ledge_h, hook_d), kind="steel", color=STEEL,
            parent="Centre beam", note="the hooked end that catches the bracket's ledge",
            keys=[Key(9, at), Key(10, at)], window={9: (0.0, 0.8)}))

    # ---- step 10: fittings from above, screws from below ----------------
    spots = []
    for nz, end in ENDS:
        for dx in (-1.2, 1.2):
            spots.append((f"beam {end}", dx, y_beam + beam_h / 2, y_beam - beam_h / 2,
                          nz * (half_len - 4)))
        for sgn, side in SIDES:
            spots.append((f"{side} carrier {end}", sgn * (x_in - 1.8), y_carrier,
                          y_carrier - steel_t, nz * 60.0))
    spot_jobs = []
    for i, (label, x, top, bottom, z) in enumerate(spots):
        fitting = _fastener(
            f"Fitting, {label} {i + 1}", (0.9, 1.2, 0.9), (x, top + 0.2, z),
            (0, 1, 0), 10, art="102267", poise=6.0, window=(0.02, 0.5),
            note="8x in the hardware list, pushed in from above")
        screw = _fastener(
            f"Bottom screw, {label} {i + 1}", (0.5, 0.5, 2.2), (x, bottom - 0.75, z),
            (0, -1, 0), 10, shape="screw", axis=1, drive=-1, art="105163", poise=6.0,
            spin=3.0, window=(0.5, 1.0),
            note="8x in the hardware list, driven up from below")
        parts += [fitting, screw]
        spot_jobs.append([fitting, screw])       # both ends of one spot, then the next
    _in_turn(10, spot_jobs, 0.02, 1.0)

    # ---- tools, where the drawings use them ------------------------------
    # Each use is a short visit attached to the fastener it drives, so the tool
    # rides and turns with it and moves on to the next one when it is done.
    # Fastenings that need a tool happen one at a time, so there is only ever one
    # spanner and one screwdriver in the scene -- as there is in a flat.
    SPANNER, DRIVER = ("114334", "114254"), ("110789", "117327", "105163")
    jobs = [(f, f.first_step, "spanner" if f.art in SPANNER else "driver") for f in parts
            if f.kind == "fastener" and f.art in SPANNER + DRIVER]
    extra = _tool_visits(parts, jobs)
    # Steps with a lot to drive play longer, so each screw is still watchable.
    step_seconds = {s: round(3.2 + extra.get(s, 0.0), 2) for s in range(1, 11)}
    step_seconds[11] = 3.2

    return Assembly(
        name="MALM low bed frame",
        parts=parts,
        steps=10,
        step_seconds=step_seconds,
        params={"mattress_w": mattress_w, "mattress_l": mattress_l,
                "board_t": board_t, "side_h": side_h, "head_h": head_h,
                "outer_w": round(ow, 1), "outer_l": round(ol, 1)},
        step_notes={
            1: "Both panels flat on the floor. Four hook screws are driven halfway in "
               "and left standing \u2014 nothing is joined to anything yet.",
            2: "Still flat. Six glides are pressed into the panels' bottom edges.",
            3: "The panels stand, the side rails are set out, and twelve dowels go "
               "into the rail ends.",
            4: "The frame closes. Corner brackets drop over the studs and the nuts "
               "are tightened with the spanner.",
            5: "The steel carriers that hold the mattress go onto the inside of the "
               "side rails, fixed with sixteen screws, eight a side (eighteen for the "
               "220 cm bed).",
            6: "A centre bracket on the headboard and on the footboard, two screws each. "
               "Each has a ledge for the beam and a tab at each corner for a strap.",
            7: "Four diagonal steel straps, from the centre of the headboard and "
               "footboard to the middle of each side rail, fixed with eight small screws.",
            8: "Four more small screws, through the slots in the carriers.",
            9: "The centre beam, in one piece, is lowered in: its hooked ends drop over "
               "the ledges on the brackets at the headboard and footboard.",
            10: "Eight fittings pushed in from above and eight screws driven up from "
                "below, through the beam ends and the carriers.",
            11: "Everything seated. Not a step in the manual \u2014 its last drawing "
                "still shows these parts off their holes.",
        },
        notes=[
            "Every component in the hardware list is here and counted: 12 dowels, "
            "20 screws of type 110789 (16 in step 5, 4 in step 6), 12 of type 117327, "
            "4 diagonal straps and the rest.",
            "Whole build plays the assembly start to finish; One step narrows the "
            "timeline to a single step so you can scrub inside it. Scrub back through "
            "a step and its parts come back out.",
            "Hardware fixed into a board moves with it, so the studs, glides and "
            "dowels ride along when the panels stand and the frame closes.",
            "Which step each part belongs to is read off the drawings. The least "
            "certain are the 102267 and 105163 parts in step 10, and the 102372 parts, "
            "read as floor glides from their shape.",
            "Tools are shown where the drawings use them: the spanner from the "
            "hardware list on the hook screws and nuts, and a screwdriver on every "
            "screw. Switch them off with Tools.",
            "Dimensions are ordinary defaults, not measurements. Change them and "
            "everything follows.",
        ],
    )


# -- the PAX wardrobe frame, step by step ---------------------------------
# The manual splits after step 10: for a ceiling over 210 cm the frame is built
# lying down (page 14), for 202-210 cm it is built standing where it will go
# (page 20). This follows the standing route, whose steps run 1-24 without
# repeating a number; the parts are the same either way.

def pax_wardrobe(width: float = 100.0, depth: float = 58.0, height: float = 201.0,
                 board_t: float = 1.8) -> Assembly:
    W, D, H, t = width, depth, height, board_t
    Wi = W - 2 * t                               # between the side panels
    x_side = W / 2 - t / 2
    plinth_h, plinth_t = 8.0, 1.6
    y_plinth = 0.5 + plinth_h / 2
    z_plinth = {"front": D / 2 - 5.0 - plinth_t / 2, "back": -D / 2 + 1.5 + plinth_t / 2}
    y_bottom = 0.5 + plinth_h + t / 2            # the bottom panel rests on the plinths
    y_top = H - t / 2
    x_cam = Wi / 2 - 3.0                         # cam locks sit 3 cm in from a panel end
    x_leg, z_leg = Wi / 2 - 4.0, D / 2 - 2.7     # legs at the front corners, before the plinth
    z_joint = (D / 2 - 7.0, 0.0, -(D / 2 - 7.0))
    WHERE = ("front", "middle", "back")
    SIDES = ((-1, "left"), (1, "right"))
    UPRIGHT = (0.0, 0.0, 0.0)
    on_edge = (-math.pi / 2, 0.0, 0.0)           # a horizontal panel stood on its back edge
    face_down = (-math.pi, 0.0, 0.0)

    parts: list[Part3D] = []
    jobs: list = []                               # (fastener, step, tool)

    # ---- the boards --------------------------------------------------------
    # x across, y up, z toward the open front. A side panel's inside face is the one
    # toward the other side: +x on the left panel, -x on the right. The floor is laid
    # out so no board ever passes through another on its way into place.
    parts.append(Part3D(
        "Side panel, left", (t, H, D), kind="panel", color=BOARD,
        note="flat for steps 1-10; stood up where the wardrobe goes in step 11",
        pivot=(-t / 2, -H / 2, 0.0),
        keys=[Key(1, (-60.0, t / 2, 60.0), (0.0, 0.0, math.pi / 2)),
              Key(12, (-x_side, H / 2, 0.0), UPRIGHT)],
        window={11: (0.0, 0.3)}))
    parts.append(Part3D(
        "Side panel, right", (t, H, D), kind="panel", color=BOARD,
        note="flat until step 13, when it is stood up ready; pushed on in step 15",
        pivot=(t / 2, -H / 2, 0.0),
        keys=[Key(1, (-60.0, t / 2, 190.0), (0.0, 0.0, -math.pi / 2)),
              Key(14, (175.0, H / 2, 70.0), UPRIGHT),
              Key(16, (x_side, H / 2, 0.0), UPRIGHT)],
        window={13: (0.55, 1.0), 15: (0.0, 0.8)}))
    parts.append(Part3D(
        "Top panel", (Wi, t, D), kind="panel", color=BOARD,
        note="flat from step 5; lifted onto the left side panel in step 14",
        keys=[Key(5, (110.0, t / 2, -45.0)), Key(15, (0.0, y_top, 0.0))],
        window={14: (0.0, 0.85)}))
    # Face down for its T-nuts, on its back edge for the legs, then carried in legs down.
    parts.append(Part3D(
        "Bottom panel", (Wi, t, D), kind="panel", color=BOARD,
        note="face down in steps 5-6, on its back edge for the legs, slid in in step 12",
        pivot=(0.0, t / 2, -D / 2),
        keys=[Key(5, (110.0, t / 2, 64.1 - D / 2), face_down),
              Key(7, (110.0, D / 2, 65.0), on_edge),
              Key(12, (110.0, 30.0, 90.0), UPRIGHT),
              Key(13, (0.0, y_bottom, 0.0), UPRIGHT)],
        window={6: (0.72, 1.0), 11: (0.3, 0.52), 12: (0.0, 0.9)}))
    for i, (where, park) in enumerate((("back", 130.0), ("front", 145.0))):
        parts.append(Part3D(
            f"Plinth, {where}", (Wi, plinth_h, plinth_t), kind="panel", color=BOARD,
            note="the rail under the bottom panel; dowels in step 9, pushed into the left side in step 11",
            keys=[Key(9, (110.0, y_plinth, park)), Key(12, (0.0, y_plinth, z_plinth[where]))],
            window={11: _stagger(i, 2, 0.55, 1.0, 1.0)}))
    for i, (sgn, side) in enumerate(SIDES):
        at = (sgn * W / 4, H / 2 + 0.25, -D / 2 - 0.15)
        parts.append(Part3D(
            f"Back panel, {side} half", (W / 2 - 0.2, H - 0.5, 0.3), kind="panel", color=HARDBOARD,
            note="the back comes in two pieces for a 100 cm frame; laid on in step 18",
            keys=[Key(18, (at[0], at[1], at[2] - 35.0)), Key(19, at)],
            window={18: _stagger(i, 2, 0.04, 0.96, 1.0)}))

    # ---- step 1: a wall bracket on each side panel ---------------------------
    y_br, z_br = H / 2 - 6.0, -D / 2 + 2.2
    j = 0
    bracket_jobs: list = []
    for i, (sgn, side) in enumerate(SIDES):
        inner, panel = -sgn, f"Side panel, {side}"
        plate = _fastener(
            f"Wall bracket, {side}", (0.2, 5.0, 4.0), (inner * (t / 2 + 0.1), y_br, z_br),
            (inner, 0, 0), 1, shape="box", kind="steel", color=STEEL, art="115753",
            parent=panel, poise=6.0, window=(0.04, 0.3),
            note="2x in the hardware list: fixes the frame to the wall in step 21")
        plate.mounted = True
        parts.append(plate)
        leg_at = (inner * 1.6, 0.0, (-D / 2 + 0.4) - z_br)
        leg = Part3D(
            f"Wall bracket, {side} (wall leg)", (3.0, 5.0, 0.2), kind="steel", color=STEEL,
            art="115753", mounted=True, parent=plate.name, note="part of the same bracket",
            keys=[Key(1, leg_at), Key(2, leg_at)], window=dict(plate.window))
        parts.append(leg)
        screws = []
        for dy in (-1.4, 1.4):
            f = _fastener(
                f"Bracket screw, {side} {j % 2 + 1}", (1.4, 0.7, 0.7),
                (inner * 0.4, y_br + dy, z_br + 0.8), (inner, 0, 0), 1, shape="screw", axis=0,
                drive=inner, art="100347", parent=panel, poise=5.0, spin=3.0,
                window=(0.32, 0.98), note="4x in the hardware list, two per bracket")
            parts.append(f)
            jobs.append((f, 1, "driver"))
            screws.append(f)
            j += 1
        # one bracket screwed down before the other is even put on, as the callout draws it
        bracket_jobs.append([[plate, leg]] + screws)
    _in_turn(1, bracket_jobs, 0.04, 0.98)

    # ---- steps 2-4: twelve cam bolts, three at each end of each side panel ---
    # Step 2 is the front one at both ends (two by screwdriver, two by hand, as its two
    # callouts show), step 3 the other two at the top, step 4 the other two at the bottom.
    end_y = {"bottom": y_bottom - H / 2, "top": y_top - H / 2}
    for step, spots in ((2, (("bottom", 0), ("top", 0))),
                        (3, (("top", 1), ("top", 2))),
                        (4, (("bottom", 1), ("bottom", 2)))):
        i = 0
        for sgn, side in SIDES:
            inner = -sgn
            for end, k in spots:
                f = _fastener(
                    f"Cam bolt, {side} {end} {WHERE[k]}", (3.8, 0.8, 0.8),
                    (inner * 1.6, end_y[end], z_joint[k]), (inner, 0, 0), step,
                    shape="screw", axis=0, drive=inner, art="112996",
                    parent=f"Side panel, {side}", poise=5.0, spin=4.0,
                    window=_stagger(i, 4, 0.04, 0.96, 1.0),
                    note="12x in the hardware list: three at each end of each side panel")
                parts.append(f)
                if step == 2 and side == "left":
                    jobs.append((f, step, "driver"))
                i += 1

    # ---- step 5: dowels into the ends of the top and bottom panels ------------
    g = 0
    for panel, label in (("Top panel", "top"), ("Bottom panel", "bottom")):
        for xs, end in SIDES:
            for z in (12.0, -12.0):
                parts.append(_fastener(
                    f"Dowel, {label} panel {end} {'front' if z > 0 else 'back'}", (3.2, 0.8, 0.8),
                    (xs * (Wi / 2 + 0.8), 0.0, z), (xs, 0, 0), 5, axis=0, color=OAK_DARK,
                    art="101375", parent=panel, poise=5.0, window=_stagger(g, 8, 0.04, 0.96),
                    note="16x in the hardware list: 8 here, 8 in step 9"))
                g += 1

    # ---- step 6: T-nuts hammered into the underside of the bottom panel -------
    for i, (xs, side) in enumerate(SIDES):
        f = _fastener(
            f"T-nut, {side}", (1.8, 0.7, 1.8), (xs * x_leg, -t / 2 + 0.3, z_leg), (0, -1, 0), 6,
            shape="hex", axis=1, drive=-1, art="100751", parent="Bottom panel", poise=5.0,
            window=_stagger(i, 2, 0.04, 0.66, 1.0),
            note="2x in the hardware list: hammered in flat, never at an angle")
        parts.append(f)
        jobs.append((f, 6, "hammer"))

    # ---- steps 7-8: the legs, put together, then screwed into the T-nuts ------
    # The bottom panel stands on its back edge from the end of step 6 until step 11, so
    # a leg lying on the floor in step 7 can be written in the panel's own frame.
    stand_at = (110.0, D / 2, 65.0)
    for i, (xs, side) in enumerate(SIDES):
        park_at, park_rot = _local_to(on_edge, stand_at, (95.0 + 30.0 * i, 2.0, 92.0),
                                      (math.pi / 2, 0.0, 0.0))
        bolt = Part3D(
            f"Leg bolt, {side}", (1.0, 6.4, 1.0), kind="fastener", shape="cyl", axis=1,
            color=ZINC, art="110618", parent="Bottom panel",
            note="2x in the hardware list: the threaded stem of an adjustable leg",
            keys=[Key(7, park_at, park_rot), Key(9, (xs * x_leg, -3.7, z_leg))],
            spin={8: 3.0, 22: 1.0},
            window={8: _stagger(i, 2, 0.04, 0.96, 1.0), 22: _stagger(i, 2, 0.05, 0.95, 1.0)})
        parts.append(bolt)
        parts.append(Part3D(
            f"Leg foot, {side}", (4.0, 2.5, 4.0), kind="fastener", shape="cyl", axis=1,
            color=BLACK, art="110617", parent=bolt.name,
            note="2x in the hardware list: clicks onto the stem in step 7",
            keys=[Key(7, (0.0, -8.5, 0.0)), Key(8, (0.0, -4.45, 0.0))],
            window={7: _stagger(i, 2, 0.04, 0.9, 1.0)}))
        jobs.append((bolt, 22, "driver"))

    # ---- step 9: dowels into the plinth ends -----------------------------------
    # The two rails lie side by side, so this goes end by end rather than rail by rail:
    # everything at one end of both rails, then the other end, instead of crossing back.
    plinth_ends = []
    for xs, end in SIDES:
        at_end = []
        for where in ("back", "front"):
            for dy in (2.0, -2.0):
                dowel = _fastener(
                    f"Dowel, {where} plinth {end} {'upper' if dy > 0 else 'lower'}", (3.2, 0.8, 0.8),
                    (xs * (Wi / 2 + 0.8), dy, 0.0), (xs, 0, 0), 9, axis=0, color=OAK_DARK,
                    art="101375", parent=f"Plinth, {where}", poise=5.0,
                    window=(0.04, 0.96), note="16x in the hardware list: 8 in step 5, 8 here")
                parts.append(dowel)
                at_end.append(dowel)
        plinth_ends.append(at_end)
    _in_turn(9, plinth_ends, 0.04, 0.96)

    # ---- step 10: measure to the ceiling -----------------------------------------
    tape_at = (-45.0, 105.0, -33.0)
    parts.append(Part3D(
        "Tape measure", (2.5, 210.0, 0.3), kind="tool", shape="box", color=TAPE,
        note="a tape measure: not supplied. Floor to ceiling decides which way to build",
        keys=[Key(10, tape_at), Key(11, tape_at)], leaves=11.0, window={10: (0.08, 1.0)}))

    # ---- steps 13, 16, 17: twelve cam locks, turned onto the bolts --------------
    for step, panel, label, ends, win in ((13, "Bottom panel", "bottom", (-1,), (0.04, 0.52)),
                                          (16, "Top panel", "top", (-1, 1), (0.04, 0.96)),
                                          (17, "Bottom panel", "bottom", (1,), (0.04, 0.96))):
        i, n = 0, 3 * len(ends)
        for xs in ends:
            for k, z in enumerate(z_joint):
                f = _fastener(
                    f"Cam lock, {label} {'left' if xs < 0 else 'right'} {WHERE[k]}", (1.5, 1.2, 1.5),
                    (xs * x_cam, t / 2 - 0.5, z), (0, 1, 0), step, shape="hex", axis=1,
                    art="113434", parent=panel, poise=5.0, spin=0.5,
                    window=_stagger(i, n, win[0], win[1], 1.0),
                    note="12x in the hardware list: 3 in step 13, 6 in step 16, 3 in step 17")
                parts.append(f)
                jobs.append((f, step, "driver"))
                i += 1

    # ---- steps 19-20: fifty nails through the back, each held in the nail guide -----
    for step, (sgn, side) in ((19, SIDES[0]), (20, SIDES[1])):
        half = f"Back panel, {side} half"
        cx, cy = sgn * W / 4, H / 2 + 0.25
        spots = [(sgn * x_side, 4.0 + k * (H - 8.0) / 14) for k in range(15)]    # into the side panel
        spots += [(sgn * (6.0 + k * 10.0), y_top) for k in range(5)]             # the top panel
        spots += [(sgn * (6.0 + k * 10.0), y_bottom) for k in range(5)]          # the bottom panel
        for n, (x, y) in enumerate(spots):
            nail = _fastener(
                f"Nail, {side} half {n + 1}", (0.25, 0.25, 1.8), (x - cx, y - cy, 0.75), (0, 0, -1), step,
                shape="screw", axis=2, drive=-1, art="124593", parent=half, poise=4.0,
                window=_stagger(n, 25, 0.03, 0.97, 1.0), note="50x in the hardware list: 25 a side")
            parts.append(nail)
            jobs.append((nail, step, "hammer"))
            w0, w1 = nail.win(step)
            guide_at = (x - cx, y - cy - 1.3, -0.15 - 1.1)
            parts.append(Part3D(
                f"Nail guide on {nail.name}", (2.6, 2.0, 2.2), kind="tool", shape="box", color=BLACK,
                art="105494", parent=half, leaves=step + w1,
                note="the nail guide from the hardware list: holds each nail square to the edge",
                keys=[Key(step, guide_at), Key(step + 1, guide_at)], window={step: (w0, w1)}))

    # ---- steps 21 and 23: fixed to the wall ------------------------------------------
    # Step 21 marks the wall through the bracket, drives a wall screw (not supplied) and
    # hangs the keyhole plate on it. Step 23 tightens that screw and clicks the cover on.
    wall_jobs: list = []
    for i, (sgn, side) in enumerate(SIDES):
        inner, panel = -sgn, f"Side panel, {side}"
        screw = _fastener(
            f"Wall screw, {side}", (0.5, 0.5, 3.2), (inner * 2.6, y_br, -D / 2 + 0.25 - 1.6),
            (0, 0, 1), 21, shape="screw", axis=2, drive=1, color=STEEL, parent=panel, poise=8.0,
            spin=4.0, window=_stagger(i, 2, 0.04, 0.5, 1.0),
            note="not supplied: the manual says to choose one that suits your wall")
        screw.spin[23] = 0.5
        screw.window[23] = _stagger(i, 2, 0.04, 0.5, 1.0)
        parts.append(screw)
        jobs += [(screw, 21, "driver"), (screw, 23, "driver")]
        plate = _fastener(
            f"Keyhole plate, {side}", (2.6, 4.4, 0.15), (inner * 2.6, y_br, -D / 2 + 0.2), (0, 1, 0), 21,
            shape="box", kind="steel", color=STEEL, art="103693", parent=panel, poise=8.0,
            window=_stagger(i, 2, 0.55, 0.98, 1.0),
            note="2x in the hardware list: hangs on the wall screw, against the bracket")
        plate.mounted = True
        parts.append(plate)
        wall_jobs.append([screw, plate])          # screw it, hang its plate, then the other side
    _in_turn(21, wall_jobs, 0.04, 0.98)
    cover_jobs = []
    for i, (sgn, side) in enumerate(SIDES):
        inner = -sgn
        cover = _fastener(
            f"Bracket cover, {side}", (3.4, 5.8, 4.5), (inner * 2.8, y_br, -D / 2 + 0.1 + 2.25),
            (inner, 0, 0), 23, shape="box", kind="steel", color=PLASTIC, art="123773",
            parent=f"Side panel, {side}", poise=7.0, window=_stagger(i, 2, 0.55, 0.98, 1.0),
            note="2x in the hardware list: clicks over the bracket")
        cover.mounted = True
        parts.append(cover)
        cover_jobs.append([wall_jobs[i][0], cover])   # tighten that screw, then its cover
    _in_turn(23, cover_jobs, 0.04, 0.98)

    # ---- step 24: cover caps --------------------------------------------------------
    i = 0
    for sgn, side in SIDES:
        inner = -sgn
        for where, y in (("top", 191.5), ("bottom", 14.5)):
            parts.append(_fastener(
                f"Cover cap, {side} {where}", (0.4, 1.2, 1.2), (inner * (t / 2 + 0.2), y - H / 2, D / 2 - 3.7),
                (inner, 0, 0), 24, axis=0, color=PLASTIC, art="115345", parent=f"Side panel, {side}",
                poise=5.0, window=_stagger(i, 4, 0.04, 0.96), note="4x in the hardware list"))
            i += 1

    # ---- tools ----------------------------------------------------------------------
    extra = _tool_visits(parts, jobs)
    # Laid out above with the left side panel at -x, which from the front is on your
    # right. The manual's left panel is on your left, so the whole build is reflected.
    _mirror_x(parts)
    step_seconds = {s: round(3.2 + extra.get(s, 0.0), 2) for s in range(1, 25)}
    step_seconds[25] = 3.2

    return Assembly(
        name="PAX wardrobe frame",
        parts=parts,
        steps=24,
        step_seconds=step_seconds,
        view=(-2.55, 0.32),                                   # from the front, a little to the left
        step_views={18: (0.55, 0.3), 19: (0.55, 0.3), 20: (-0.55, 0.3)},   # round the back, near the half being nailed
        params={"width": W, "depth": D, "height": H, "board_t": t},
        step_notes={
            1: "Both side panels lie flat, inside face up. A wall bracket is screwed to the top "
               "of each, two screws apiece. Nothing is joined to anything yet.",
            2: "Four cam bolts into the front holes at both ends of the side panels — two with "
               "a screwdriver, two by hand.",
            3: "Four more cam bolts, at the top ends.",
            4: "The last four, at the bottom ends: three at each end of each panel.",
            5: "The top and bottom panels, flat: eight dowels into their end edges.",
            6: "Two T-nuts are hammered into the underside of the bottom panel at its front "
               "corners, then it is stood on its back edge.",
            7: "Each leg is put together: the foot clicks onto the threaded stem.",
            8: "The legs are screwed into the T-nuts by hand.",
            9: "Eight dowels into the ends of the two plinth rails.",
            10: "Measure to the ceiling. Over 210 cm the manual builds the frame lying down; "
                "at 202–210 cm it is built standing, which is the route shown here.",
            11: "The left side panel is stood up where the wardrobe goes, the bottom panel is "
                "picked up legs down, and both plinth rails are pushed into the left side.",
            12: "The bottom panel slides in over the plinths, onto its dowels and cam bolts.",
            13: "Three cam locks in the bottom panel are turned to lock it to the left side. "
                "The right side panel is stood up, ready.",
            14: "The top panel goes on, onto the dowels and cam bolts at the top of the left side.",
            15: "The right side panel is brought in and pushed onto the top, the bottom and the "
                "plinths.",
            16: "Six cam locks in the top panel, three at each end.",
            17: "The last three cam locks, in the bottom panel on the right.",
            18: "Round the back: the back panel, two pieces for this 100 cm frame, is laid onto "
                "the back edges.",
            19: "The left half is nailed on — 25 nails, each held square in the nail guide.",
            20: "Round to the other side, and 25 more for the right half.",
            21: "At each wall bracket: mark the wall, drive a wall screw (not supplied), and hang "
                "the keyhole plate on it.",
            22: "Level the frame: both legs are turned with a screwdriver, through the holes in "
                "the bottom panel.",
            23: "The wall screws are tightened through the keyhole plates, and a cover clicks "
                "over each bracket.",
            24: "Four cover caps are pressed into the holes at the top and bottom of the side "
                "panels.",
            25: "Everything seated. Not a step in the manual.",
        },
        notes=[
            "Every part in the hardware list is here and counted: 12 cam bolts, 12 cam locks, "
            "16 dowels, 50 nails, 2 wall brackets and their screws, keyhole plates and covers, "
            "2 legs, 2 T-nuts and 4 cover caps. The nail guide is shown as a tool.",
            "After step 10 the manual has two routes: lying down for a ceiling over 210 cm, "
            "standing for 202–210 cm. This plays the standing one, whose steps are numbered "
            "1–24 without repeats. The parts are the same either way.",
            "Not modelled: the 2 connecting screws (100402) and 2 sleeves (100644) in the bag, "
            "which only join a second frame (pages 30\u201332).",
            "Hardware fixed into a board moves with it: the cam bolts and brackets ride along "
            "when the side panels stand, the legs when the bottom panel is carried in.",
            "Boards are moved into place along paths that never pass through one another. The "
            "camera goes round the back for the back panel and its nails, as the manual does.",
            "The wall is not modelled; its screws are not supplied. Positions of the cam bolts, "
            "legs and nails are read off the drawings, not measured.",
            "Dimensions are ordinary defaults for a 100 × 58 × 201 cm frame.",
        ],
    )
