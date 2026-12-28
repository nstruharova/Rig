from pathlib import Path

import pytest

from rig.adapters import parse, pick
from rig.adapters._pages import DIM_RE, parse_parts, Span
from rig.adapters.images import ImagesAdapter
from rig.adapters.pdf import PdfAdapter
from rig.adapters.web import WebAdapter
from rig.model import Box, Manual, Step


def test_sniffing_picks_the_right_adapter(samples, tmp_path):
    assert pick(samples / "flatpack.pdf") is PdfAdapter
    assert pick(samples / "repair-guide.md") is WebAdapter
    assert pick(samples / "scanned") is ImagesAdapter
    with pytest.raises(ValueError):
        pick(tmp_path / "nothing.xyz")


def test_flatpack_pdf(samples, opts):
    m = parse(samples / "flatpack.pdf", opts)
    assert m.adapter == "pdf"
    assert m.title == "HOLMSVIK"
    assert len(m.steps) == 8
    assert [s.index for s in m.steps] == list(range(1, 9))
    assert all(s.image and Path(s.image).exists() for s in m.steps)
    assert all(s.wordless for s in m.steps), "a diagram manual has no prose"
    # The cover is front matter, not step one.
    assert all(s.source.page >= 1 for s in m.steps)


def test_flatpack_parts_list(samples, opts):
    m = parse(samples / "flatpack.pdf", opts)
    labels = {p.key: (p.label, p.qty) for p in m.parts}
    assert labels["E"] == ("E  Wooden dowel 8 mm", 12)
    assert labels["A"][1] == 2
    assert len(m.parts) == 6, "the subtitle's '80 x 180 cm' is a size, not a part"


def test_panel_part_letters_are_captured(samples, opts):
    m = parse(samples / "flatpack.pdf", opts)
    assert {p.key for p in m.steps[0].parts} == {"A"}
    assert {p.key for p in m.steps[1].parts} == {"A", "B"}


def test_written_howto(samples, opts):
    m = parse(samples / "repair-guide.md", opts)
    assert m.adapter == "web"
    assert m.title == "Replacing a Bicycle Inner Tube"
    assert len(m.steps) == 7
    assert m.steps[0].title == "Take the wheel off"
    assert "quick-release" in m.steps[0].body
    assert all(s.image for s in m.steps)


def test_written_howto_supplies(samples, opts):
    m = parse(samples / "repair-guide.md", opts)
    assert ("tyre levers", 2) in [(p.label, p.qty) for p in m.parts]
    assert all(not p.label[0].isdigit() for p in m.parts), "the count is not part of the name"


def test_scanned_pages(samples, opts):
    m = parse(samples / "scanned", opts)
    assert m.adapter == "images"
    assert len(m.steps) == 8
    assert [s.index for s in m.steps] == list(range(1, 9))


def test_web_adapter_needs_marked_up_steps(tmp_path, opts):
    f = tmp_path / "prose.md"
    f.write_text("# Something\n\nJust a paragraph, no steps anywhere.\n")
    with pytest.raises(ValueError, match="marked up as steps"):
        parse(f, opts)


def test_remote_images_are_not_fetched_by_default(tmp_path, opts):
    f = tmp_path / "g.md"
    f.write_text("# G\n\n## Steps\n\n### Step 1 — a\n\n![x](https://example.invalid/a.png)\n"
                 "\n### Step 2 — b\n\nText.\n")
    m = parse(f, opts)
    assert all(s.image is None for s in m.steps)
    assert any("--fetch-remote" in w for w in m.warnings)


def test_dimensions_are_not_quantities():
    assert DIM_RE.search("80 x 180 cm")
    spans = [Span("Shelf unit, 80 x 180 cm", Box(0, 0, 200, 12), 12)]
    assert parse_parts(spans) == []


class TestBadgeReconciliation:
    """Positional numbering is the source of truth; badges only check it."""

    @staticmethod
    def _manual(n=4):
        return Manual("t", steps=[Step(i) for i in range(1, n + 1)])

    def test_agreeing_badges_are_silent(self):
        m = self._manual()
        ImagesAdapter._reconcile(m, [(1, 1), (3, 3)])
        assert [s.index for s in m.steps] == [1, 2, 3, 4]
        assert m.warnings == []

    def test_a_constant_offset_is_applied(self):
        m = self._manual()
        ImagesAdapter._reconcile(m, [(1, 4), (3, 6)])
        assert [s.index for s in m.steps] == [4, 5, 6, 7]
        assert any("start at 4" in w for w in m.warnings)

    def test_disagreeing_badges_do_not_renumber(self):
        m = self._manual()
        ImagesAdapter._reconcile(m, [(1, 1), (2, 9)])
        assert [s.index for s in m.steps] == [1, 2, 3, 4]
        assert any("disagree" in w for w in m.warnings)

    def test_no_badges_says_so(self):
        m = self._manual()
        ImagesAdapter._reconcile(m, [])
        assert any("reading order" in w for w in m.warnings)
