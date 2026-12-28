from pathlib import Path

import pytest
from PIL import Image

from rig.model import Manual, Part, Step
from rig.render import frames, player
from rig.render.theme import Theme
from rig.render.video import Segment, _chapters


@pytest.fixture
def manual(tmp_path):
    art = tmp_path / "a.png"
    Image.new("RGB", (900, 500), "white").save(art)
    return Manual("Shelf", source_path="shelf.pdf",
                  parts=[Part("A  Side panel", 2, "A")],
                  steps=[Step(1, "First", "Do the first thing.", image=str(art),
                              narration="Step one of two.", duration=4.0, start=3.0),
                         Step(2, "Second", "Do the second thing.", image=str(art),
                              narration="Step two of two.", duration=5.0, start=7.0)])


def test_stage_image_is_the_stage_size(manual, tmp_path):
    t = Theme()
    out = frames.stage_image(manual.steps[0], t, tmp_path / "s.png")
    assert Image.open(out).size == (t.stage[2] * 2, t.stage[3] * 2)


def test_chrome_punches_a_hole_for_the_artwork(manual, tmp_path):
    t = Theme()
    img = Image.open(frames.chrome_image(manual, manual.steps[0], t, tmp_path / "c.png"))
    assert img.size == (t.width, t.height)
    assert img.mode == "RGBA"
    x, y, w, h = t.stage
    assert img.getpixel((x + w // 2, y + h // 2))[3] == 0, "stage must be transparent"
    assert img.getpixel((4, 4))[3] == 255, "the surround must not be"


def test_artwork_is_not_distorted(tmp_path):
    """A letterboxed panel keeps its aspect ratio; a stretched diagram lies
    about what the part looks like."""
    wide = Image.new("RGB", (1000, 100), "white")
    wide.paste(Image.new("RGB", (1000, 4), "black"), (0, 48))
    src = tmp_path / "w.png"
    wide.save(src)
    t = Theme()
    out = Image.open(frames.stage_image(Step(1, image=str(src)), t, tmp_path / "s.png"))
    px = out.load()
    dark_rows = [y for y in range(out.height) if px[out.width // 2, y][0] < 100]
    assert dark_rows, "the artwork vanished"
    scale = (out.width - 52) / 1000
    assert len(dark_rows) == pytest.approx(4 * scale, abs=3)


def test_chapters_are_cumulative():
    segs = [Segment(2.0, "Intro"), Segment(3.5, "Step 1"), Segment(1.5, "Done")]
    text = _chapters(segs)
    assert "START=0\nEND=2000" in text
    assert "START=2000\nEND=5500" in text
    assert text.count("[CHAPTER]") == 3
    assert "title=Step 1" in text


def test_chapter_titles_are_escaped():
    assert "\\=" in _chapters([Segment(1.0, "a=b")])


def test_player_is_one_self_contained_file(manual, tmp_path):
    out = player.write(manual, tmp_path / "player.html", video="video.mp4")
    html = out.read_text()
    assert html.count("<script") == 1 and "src=\"http" not in html
    for step in manual.steps:
        assert step.title in html
    assert '"start": 3.0' in html or '"start":3.0' in html
    assert "video.mp4" in html
    assert "Side panel" in html


def test_player_without_a_video_falls_back_to_stills(manual, tmp_path):
    html = player.write(manual, tmp_path / "p.html").read_text()
    assert "<video" not in html
    assert 'id="still"' in html
    assert "HAS_VIDEO = false" in html


def test_player_image_paths_are_relative_to_the_page(manual, tmp_path):
    sub = tmp_path / "panels"
    sub.mkdir()
    art = sub / "p.png"
    Image.new("RGB", (10, 10), "white").save(art)
    manual.steps[0].image = str(art)
    html = player.write(manual, tmp_path / "player.html").read_text()
    assert "panels/p.png" in html
    assert str(tmp_path) not in html, "no absolute paths in a page meant to be moved"


def test_player_embeds_images_when_asked(manual, tmp_path):
    html = player.write(manual, tmp_path / "p.html", embed=True).read_text()
    assert "data:image/png;base64," in html


def test_warnings_reach_the_reader(manual, tmp_path):
    manual.warnings.append("page 3 segmented badly")
    assert "page 3 segmented badly" in player.write(manual, tmp_path / "p.html").read_text()


def test_keyboard_guard_survives_a_non_element_target(manual, tmp_path):
    """`e.target` is the window when focus is on the document itself; calling
    .matches on that throws and takes the whole key handler with it."""
    js = player.write(manual, tmp_path / "p.html", video="v.mp4").read_text()
    assert "e.target.matches" not in js
    assert "instanceof Element" in js


def test_caption_stays_clear_of_the_player_controls(manual, tmp_path):
    """A native control bar covers the bottom of the frame on hover. A caption
    under it is a caption nobody reads."""
    t = Theme()
    assert t.caption_lines >= 2, "one line is not enough caption for a real step"
    bottom = t.text_y + t.title_leading + t.caption_lines * t.caption_leading
    assert bottom <= t.safe_bottom
    # And the drawn frame agrees: nothing but background below the safe line.
    long_step = Step(1, "A title that is itself quite long for a step",
                     "A caption long enough to wrap several times over. " * 8,
                     narration="x")
    img = Image.open(frames.chrome_image(manual, long_step, t, tmp_path / "c.png"))
    band = img.crop((0, t.safe_bottom, t.width, t.bar_y - 4)).convert("RGB")
    assert band.getcolors(maxcolors=8), "text is spilling under the control bar"


class TestModel3D:
    """The model is a function of time. These check what happens *during* steps."""

    @staticmethod
    def _asm():
        from rig.model3d import malm_low_bed
        return malm_low_bed()

    @staticmethod
    def _at(a, name, T):
        return a.pose(next(p for p in a.parts if p.name == name), T)

    def test_every_component_the_manual_counts_is_present(self):
        counts = {}
        import re
        names = {}
        for p in self._asm().parts:
            if p.art and p.kind != "tool":     # a component may be several solids: count components
                names.setdefault(p.art, set()).add(re.sub(r"\s*\([^)]*\)$", "", p.name))
        counts = {art: len(n) for art, n in names.items()}
        assert counts["101359"] == 12, "twelve dowels"
        assert counts["110789"] == 20, "twenty screws for the 200 cm bed"
        for art, n in (("114334", 4), ("102372", 6), ("122998", 4), ("114254", 4),
                       ("117228", 4), ("116791", 2), ("102267", 8), ("105163", 8)):
            assert counts[art] == n, art

    def test_nothing_is_assembled_in_the_first_two_steps(self):
        """Steps 1 and 2 happen on the floor: both panels flat, no frame yet."""
        a = self._asm()
        for T in (1.0, 1.5, 1.999, 2.5, 2.999):
            names = {p.name for p, _, _ in a.at_step(T)}
            assert not any("Side rail" in n for n in names), f"rails exist at T={T}"
            for board in ("Headboard", "Footboard"):
                m, _ = self._at(a, board, T)
                assert abs(abs(m[1][2]) - 1) < 1e-9, f"{board} is not lying flat at T={T}"
            for part, _, _ in a.at_step(T):
                assert min(v[1] for v in a.world_verts(part, T)) < 12, part.name

    def test_step_one_drives_the_hook_screws_turning(self):
        """The drawing's turning arrow: the screw goes down *and* round."""
        a = self._asm()
        screw = next(p for p in a.parts if p.name == "Hook screw, headboard left")
        w0, w1 = screw.win(1)
        early, late = 1 + w0 + 0.02, 1 + w1 - 0.02
        (m_e, t_e), (m_l, t_l) = a.pose(screw, early), a.pose(screw, late)
        assert t_l[1] < t_e[1] - 2, "it does not go in"
        assert max(abs(m_e[i][j] - m_l[i][j]) for i in range(3) for j in range(3)) > 0.1, \
            "it does not turn"
        assert not any(p.name == screw.name for p, _, _ in a.at_step(1.0)), \
            "it should not be there before its turn"

    def test_the_stud_is_left_standing(self):
        """Driven halfway: the machine-thread half stays out for the bracket."""
        a = self._asm()
        screw = next(p for p in a.parts if p.name == "Hook screw, headboard left")
        top = max(v[1] for v in a.world_verts(screw, 1.999))
        assert top > 3.4 + 3.0, "the stud is sunk flush; the manual leaves it standing"

    def test_each_step_moves_only_its_own_parts(self):
        a = self._asm()
        moving_in = {
            1: lambda p: p.name.startswith("Hook screw"),
            2: lambda p: p.name.startswith("Glide"),
            5: lambda p: p.name.startswith("Carrier"),
            9: lambda p: p.name.startswith("Centre beam"),
        }
        for s, allowed in moving_in.items():
            for p in a.parts:
                if p.first_step > s or allowed(p) or p.kind == "tool":
                    continue
                (_, t0), (_, t1) = a.pose(p, s + 0.001), a.pose(p, s + 0.999)
                assert max(abs(t0[i] - t1[i]) for i in range(3)) < 1e-9, \
                    f"{p.name} moves during step {s}"

    def test_fixed_hardware_rides_with_its_board(self):
        import math
        a = self._asm()
        for child, parent, step in (("Hook screw, headboard right", "Headboard", 3),
                                    ("Glide, footboard centre", "Footboard", 3),
                                    ("Dowel, left rail foot 2", "Side rail, left", 4)):
            d = {round(math.dist(self._at(a, child, T)[1], self._at(a, parent, T)[1]), 6)
                 for T in (step + 0.6, step + 0.1, step + 0.25, step + 0.4, step + 0.999)}
            assert len(d) == 1, f"{child} drifts off {parent} in step {step}: {d}"

    def test_scrubbing_back_undoes_a_step(self):
        """Nothing depends on where you came from -- the old viewer's bug."""
        a = self._asm()
        before = [(p.name, a.pose(p, 1.3)) for p, _, _ in a.at_step(1.3)]
        for T in (11.0, 4.2, 2.7, 9.9):
            a.at_step(T)
        after = [(p.name, a.pose(p, 1.3)) for p, _, _ in a.at_step(1.3)]
        assert before == after

    def test_nothing_goes_through_the_floor(self):
        a = self._asm()
        for i in range(401):
            T = 1 + 10 * i / 400
            for part, _, _ in a.at_step(T):
                if part.kind != "tool":
                    low = min(v[1] for v in a.world_verts(part, T))
                    assert low > -0.5, f"{part.name} is {low:.2f} below the floor at T={T}"

    def test_motion_is_continuous(self):
        import math
        a = self._asm()
        for p in a.parts:
            prev = None
            for i in range(1001):
                _, t = a.pose(p, 1 + 10 * i / 1000)
                assert prev is None or math.dist(prev, t) < 6, f"{p.name} jumps"
                prev = t

    def test_the_diagonal_straps_are_there_from_step_seven(self):
        """The long slotted 117228 straps run corner to corner in every drawing
        from step 7 on. The first model mistook them for rails along the sides,
        so the diagonals never appeared."""
        import math
        a = self._asm()
        straps = [p for p in a.parts if p.art == "117228"]
        assert len(straps) == 4
        for s in straps:
            assert s.first_step == 7
            for T in (8.5, 9.5, a.final_step):
                m, _ = a.pose(s, T)
                assert abs(m[0][2]) > 0.3 and abs(m[2][2]) > 0.3, f"{s.name} is not diagonal"
            # From a tab on the centre bracket to the middle of a side rail.
            vs = a.world_verts(s, a.final_step)
            end, side = s.name.split(", ")[1].split()
            tab = next(p for p in a.parts if p.name == f"Centre bracket, {end} (tab {side})")
            _, tab_at = a.pose(tab, a.final_step)
            assert min(math.dist(v, tab_at) for v in vs) < 2.0, f"{s.name} does not start under its tab"
            assert min(abs(v[2]) for v in vs) < 3, f"{s.name} does not reach the middle of the rail"

    def test_the_side_rails_arrive_bare(self):
        """The carriers that hold the mattress go on in step 5, not before."""
        a = self._asm()
        carriers = [p for p in a.parts if p.name.startswith("Carrier, ")]
        assert len(carriers) == 4
        for T in (3.0, 3.5, 3.999, 4.5, 4.999):
            assert not any(p is c for p, _, _ in a.at_step(T) for c in carriers), \
                f"carrier present at T={T}"
        assert all(any(p is c for p, _, _ in a.at_step(5.999)) for c in carriers)
        first_screw = min(p.appears for p in a.parts if p.name.startswith("Carrier screw"))
        carriers_seated = 5 + max(c.win(5)[1] for c in carriers)
        assert first_screw >= carriers_seated - 0.01, "screws go in before the carrier is in place"

    def test_the_centre_beam_is_one_piece_and_hooks_onto_both_brackets(self):
        """Nothing in the manual joins two beam parts, so it comes as one. Step 9
        shows its hooked ends dropping over the ledges on the centre brackets."""
        import re
        a = self._asm()
        beam_solids = [p for p in a.parts if p.name.startswith("Centre beam")]
        assert {re.sub(r"\s*\([^)]*\)$", "", p.name) for p in beam_solids} == {"Centre beam"}
        box = lambda name, T=a.final_step: (
            lambda vs: ([min(v[i] for v in vs) for i in range(3)], [max(v[i] for v in vs) for i in range(3)])
        )(a.world_verts(next(p for p in a.parts if p.name == name), T))
        bar_lo, bar_hi = box("Centre beam")
        for end, nz in (("head", -1), ("foot", 1)):
            l_lo, l_hi = box(f"Centre bracket, {end} (ledge)")
            h_lo, h_hi = box(f"Centre beam ({end} hook)")
            assert abs(bar_lo[1] - l_hi[1]) < 0.05, "the bar does not rest on the ledge"
            over = (min(bar_hi[2], l_hi[2]) - max(bar_lo[2], l_lo[2]))
            assert over > 1.0, "the bar does not reach over the ledge"
            face = l_hi[2] if nz < 0 else l_lo[2]              # the ledge face toward the bed
            back = h_lo[2] if nz < 0 else h_hi[2]              # the hook face toward the panel
            assert abs(face - back) < 0.05, f"the {end} hook is not against the ledge"
            assert h_lo[1] < l_hi[1] - 0.5, f"the {end} hook does not hang down over the ledge"
            # Before it is lowered, the hook is clear above the ledge.
            p_lo, _ = box(f"Centre beam ({end} hook)", 9.0)
            assert p_lo[1] > l_hi[1] + 10

    def test_every_driven_fastener_gets_its_tool(self):
        """The spanner visits every hook screw and nut, a screwdriver every screw --
        one tool of each kind at a time, and all of them put away at the end."""
        a = self._asm()
        tools = [p for p in a.parts if p.kind == "tool"]
        by_parent = {}
        for tl in tools:
            by_parent.setdefault(tl.parent, []).append(tl)
        spanner_arts, driver_arts = ("114334", "114254"), ("110789", "117327", "105163")
        driven = [p for p in a.parts if p.art in spanner_arts + driver_arts]
        assert len(driven) == 4 + 4 + 20 + 12 + 8
        for f in driven:
            assert len(by_parent.get(f.name, [])) == 1, f.name
            tl = by_parent[f.name][0]
            assert tl.shape == ("spanner" if f.art in spanner_arts else "driver"), f.name
            s = f.first_step
            w0, w1 = f.win(s)
            here = lambda T: a.alpha(tl, T) == 1.0
            assert not here(s + w0 - 0.003) and here(s + (w0 + w1) / 2) and not here(s + w1 + 0.003)
        for i in range(4001):
            T = 1 + 10 * i / 4000
            live = [tl for tl in tools if a.alpha(tl, T) == 1.0]
            assert sum(tl.shape == "spanner" for tl in live) <= 1, f"two spanners at T={T}"
            assert sum(tl.shape == "driver" for tl in live) <= 1, f"two screwdrivers at T={T}"
        assert not any(p.kind == "tool" for p, _, _ in a.at_step(a.final_step))

    def test_spanners_stay_clear_of_the_boards(self):
        """A spanner on a corner nut once spun its handle straight through the side
        rail. Sample along every handle through its whole swing."""
        from rig.model3d import apply
        a = self._asm()
        for sp in (p for p in a.parts if p.shape == "spanner"):
            h = max((i for i in range(3) if i != sp.axis), key=lambda i: sp.size[i])
            d = 1 if sp.drive >= 0 else -1
            f = next(p for p in a.parts if p.name == sp.parent)
            s = f.first_step
            w0, w1 = f.win(s)
            for k in range(21):
                T = s + w0 + (w1 - w0) * k / 20
                boards = []
                for p, _, _ in a.at_step(T):
                    if p.kind == "panel":
                        vs = a.world_verts(p, T)
                        boards.append((p.name, [min(v[i] for v in vs) for i in range(3)],
                                       [max(v[i] for v in vs) for i in range(3)]))
                m, t = a.pose(sp, T)
                for j in range(41):
                    q = [0.0, 0.0, 0.0]
                    q[h] = d * (1.5 + (sp.size[h] - 1.5) * j / 40)
                    w = apply(m, q, t)
                    assert w[1] > 0, f"{sp.name} goes through the floor at T={T:.3f}"
                    for name, lo, hi in boards:
                        assert not all(lo[i] + 0.05 < w[i] < hi[i] - 0.05 for i in range(3)), \
                            f"{sp.name} passes through {name} at T={T:.3f}"

    def test_a_board_never_paints_over_what_is_fixed_to_it(self):
        """The centre bracket sits 1.4 cm proud of the headboard. Depth-sorted with
        the headboard's own tiles, the tile beside it won whenever you looked along
        the board, and half the bracket vanished. Render it red with the headboard
        and without: the headboard is behind it, so it must never take pixels."""
        import math
        import tools.render3d as R
        a = self._asm()
        for p in a.parts:
            if p.name == "Centre bracket, head":
                p.color = (1.0, 0.0, 0.0)
        T = 7.5
        aim, d0 = R.camera(a, T)
        red = lambda img: sum(1 for r, g, b in img.getdata() if r > 120 and r - g > 60 and r - b > 60)
        orig, checked = R.camera, 0
        R.camera = lambda asm, TT: (aim, d0 * 0.4)
        try:
            for el in (0.12, 0.5):
                for k in range(18):
                    az = 2 * math.pi * k / 18
                    dist = d0 * 0.4
                    if aim[2] - dist * math.cos(el) * math.cos(az) <= -98.6:
                        continue                          # behind the headboard
                    with_board = red(R.render(a, T, size=(320, 210), az=az, el=el, tools=False))
                    keep = a.parts
                    a.parts = [p for p in keep if p.name != "Headboard"]
                    try:
                        without = red(R.render(a, T, size=(320, 210), az=az, el=el, tools=False))
                    finally:
                        a.parts = keep
                    if without < 6:
                        continue
                    checked += 1
                    assert with_board >= 0.9 * without - 2, \
                        f"headboard paints over the bracket at az={az:.2f} el={el}: {with_board}/{without} px"
        finally:
            R.camera = orig
        assert checked >= 10

    def test_busy_steps_play_longer(self):
        a = self._asm()
        assert a.step_seconds[5] > a.step_seconds[9] and set(a.step_seconds) >= set(range(1, 11))

    def test_nothing_the_manual_does_not_show(self):
        names = " ".join(p.name for p in self._asm().parts)
        assert "Slat base" not in names and "Centre leg" not in names

    def test_the_panels_stand_up_in_step_three(self):
        a = self._asm()
        m_flat, t_flat = self._at(a, "Headboard", 3.0)
        m_up, t_up = self._at(a, "Headboard", 3.999)
        assert abs(abs(m_flat[1][2]) - 1) < 1e-9 and abs(m_up[1][1] - 1) < 1e-9
        assert t_up[1] > t_flat[1] + 20

    def test_every_step_installs_something(self):
        a = self._asm()
        firsts = {p.first_step for p in a.parts}
        assert set(range(1, a.steps + 1)) <= firsts

    def test_the_scene_only_grows(self):
        a = self._asm()
        # Bed parts only: a tool still on the last screw of a step is not part of the scene's growth.
        counts = [sum(p.kind != "tool" for p, _, _ in a.at_step(s + 0.999)) for s in range(1, a.steps + 1)]
        assert counts == sorted(counts)
        assert counts[-1] == len([p for p in a.parts if p.leaves is None])

    def test_boards_do_not_interpenetrate_when_assembled(self):
        a = self._asm()
        boxes = []
        for p, _, _ in a.at_step(a.final_step):
            if p.kind == "panel":
                vs = a.world_verts(p, a.final_step)
                boxes.append((p.name, [min(v[i] for v in vs) for i in range(3)],
                              [max(v[i] for v in vs) for i in range(3)]))
        for i, (na, la, ha) in enumerate(boxes):
            for nb, lb, hb in boxes[i + 1:]:
                gap = [min(ha[j], hb[j]) - max(la[j], lb[j]) for j in range(3)]
                assert min(gap) < 0.05, f"{na} intersects {nb}"

    def test_every_step_is_described(self):
        a = self._asm()
        assert set(a.step_notes) == set(range(1, a.final_step + 1))

    def test_the_finished_state_has_everything_seated(self):
        a = self._asm()
        done = a.at_step(a.final_step)
        assert len(done) == len([p for p in a.parts if p.leaves is None])
        assert all(a.alpha(p, a.final_step) == 1 for p, _, _ in done)
        beam = next(p for p in a.parts if p.name == "Centre beam")
        assert a.pose(beam, a.final_step)[1][1] < a.pose(beam, 9.0)[1][1] - 10

    def test_gltf_is_structurally_valid(self, tmp_path):
        import base64
        import json
        a = self._asm()
        doc = json.loads(a.to_gltf(tmp_path / "m.gltf").read_text())
        assert doc["asset"]["version"] == "2.0"
        assert len(doc["nodes"]) == len(a.at_step(a.final_step))
        raw = base64.b64decode(doc["buffers"][0]["uri"].split(",", 1)[1])
        assert len(raw) == doc["buffers"][0]["byteLength"]
        for view in doc["bufferViews"]:
            assert view["byteOffset"] + view["byteLength"] <= len(raw)
        for acc in doc["accessors"]:
            per = {"VEC3": 3, "SCALAR": 1}[acc["type"]]
            size = {5126: 4, 5123: 2}[acc["componentType"]]
            view = doc["bufferViews"][acc["bufferView"]]
            assert acc["count"] * per * size <= view["byteLength"]

    def test_obj_carries_every_part(self, tmp_path):
        a = self._asm()
        text = a.to_obj(tmp_path / "m.obj").read_text()
        assert text.count("\no ") == len(a.at_step(a.final_step))

    def test_solids_are_closed_and_wound_outward(self):
        from rig.model3d import Key, Part3D, _geometry
        for shape in ("cyl", "hex", "box"):
            for axis in (0, 1, 2):
                size = [0.8, 0.8, 0.8]
                size[axis] = 3.0
                verts, faces = _geometry(Part3D("c", tuple(size), [Key(1, (0, 0, 0))],
                                                shape=shape, axis=axis))
                edges = {}
                for f in faces:
                    for i in range(len(f)):
                        e = tuple(sorted((f[i], f[(i + 1) % len(f)])))
                        edges[e] = edges.get(e, 0) + 1
                assert all(n == 2 for n in edges.values()), f"{shape}/{axis} has a hole"
                for f in faces:
                    a, b, c = (verts[f[k]] for k in range(3))
                    u = [b[k] - a[k] for k in range(3)]
                    w = [c[k] - a[k] for k in range(3)]
                    n = [u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0]]
                    fc = [sum(verts[i][k] for i in f) / len(f) for k in range(3)]
                    assert sum(n[k] * fc[k] for k in range(3)) > 0, \
                        f"{shape} along axis {axis} has a face wound inward"
