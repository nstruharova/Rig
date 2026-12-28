from rig.model import Box, Manual, Part, SourceRef, Step


def test_box_geometry():
    b = Box(10, 20, 30, 40)
    assert (b.x1, b.y1, b.area) == (40, 60, 1200)
    assert b.union(Box(0, 0, 5, 5)) == Box(0, 0, 40, 60)
    assert b.intersects(Box(41, 20, 5, 5), pad=2)
    assert not b.intersects(Box(41, 20, 5, 5))
    assert b.clamp(35, 100) == Box(10, 20, 25, 40)
    assert b.normalized(100, 200) == (0.1, 0.1, 0.3, 0.2)


def test_manual_json_round_trip():
    m = Manual(
        title="T", adapter="pdf", pages=2,
        parts=[Part("A Side", 2, "A")],
        steps=[Step(1, "Title", "Body", image="x.png", callout=(0.1, 0.2, 0.3, 0.4),
                    parts=[Part("dowel", 4)], source=SourceRef("f.pdf", 1, (0, 0, 9, 9)))],
        warnings=["w"])
    back = Manual.from_json(m.to_json())
    assert back.title == "T" and back.pages == 2 and back.warnings == ["w"]
    assert back.steps[0].callout == (0.1, 0.2, 0.3, 0.4)
    assert back.steps[0].parts[0].qty == 4
    assert back.steps[0].source.box == [0, 0, 9, 9]
    assert back.parts[0].key == "A"


def test_renumber_is_positional():
    m = Manual("t", steps=[Step(7), Step(3), Step(9)])
    assert [s.index for s in m.renumber().steps] == [1, 2, 3]
