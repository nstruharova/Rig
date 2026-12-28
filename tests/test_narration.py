import pytest

from rig import narrate
from rig.model import Manual, Part, Step


def test_numbers_are_spoken_not_printed():
    assert narrate.words(1) == "one"
    assert narrate.words(12) == "twelve"
    assert narrate.words(21) == "twenty-one"
    assert narrate.words(40) == "forty"
    assert narrate.words(105) == "one hundred and five"


def test_units_expand_but_stay_singular_as_modifiers():
    assert narrate.expand_units("8 mm dowel") == "8 millimetre dowel"
    assert narrate.expand_units("tighten to 5 nm.") == "tighten to 5 newton metres."
    assert narrate.expand_units("1 cm.") == "1 centimetre."


def test_clean_speaks_counts_and_drops_furniture():
    out = narrate.clean("Fit the x4 bolts (see fig. 3) to panel **A**.")
    assert out == "Fit the four bolts to panel A."
    assert "http" not in narrate.clean("Read https://example.com/x first.")


def test_trim_cuts_at_a_sentence():
    text = "One sentence here. " * 40
    out = narrate.trim(text, 100)
    assert len(out) <= 100 and out.endswith(".")


def test_wordless_step_names_its_parts():
    m = Manual("Shelf", parts=[Part("A  Side panel", 2, "A")],
               steps=[Step(1, parts=[Part("A", key="A")])])
    narrate.annotate(m)
    assert m.steps[0].narration == "Step one of one. You need the side panel."


def test_wordless_step_with_nothing_to_say_says_only_the_number():
    m = Manual("X", steps=[Step(1), Step(2)])
    narrate.annotate(m)
    assert m.steps[0].narration == "Step one of two."


def test_prose_step_keeps_the_authors_words():
    body = "Hook a lever under the bead away from the valve."
    m = Manual("X", steps=[Step(1, "Lever the bead off", body)])
    narrate.annotate(m)
    assert body in m.steps[0].narration
    assert m.steps[0].narration.startswith("Step one of one. Lever the bead off.")


def test_a_title_already_in_the_body_is_not_repeated():
    m = Manual("X", steps=[Step(1, "Fit the shelf", "Fit the shelf onto the pins.")])
    narrate.annotate(m)
    assert m.steps[0].narration.count("Fit the shelf") == 1


def test_annotate_is_idempotent():
    m = Manual("X", parts=[Part("A  Side", 2, "A")], steps=[Step(1, parts=[Part("A", key="A")])])
    first = narrate.annotate(m).steps[0].narration
    assert narrate.annotate(m).steps[0].narration == first


def test_opening_and_closing_name_the_manual():
    m = Manual("Shelf", parts=[Part("A", 1, "A")], steps=[Step(1), Step(2)])
    assert narrate.opening(m) == "Shelf. Two steps. First, check you have the part."
    m.parts.append(Part("B", 1, "B"))
    assert narrate.opening(m).endswith("check you have all two parts.")
    assert narrate.closing(m) == "That is all two steps. Shelf is complete."
