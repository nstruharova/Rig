"""Turn steps into lines a voice can read.

Deterministic and template-based on purpose. The narration has to say exactly
what the manual says -- a model that paraphrases an instruction is a model that
can invent a step that ends with somebody's shelf on the floor. Every word here
comes from the source document or from a fixed template.
"""
from __future__ import annotations

import re

from .model import Manual, Part, Step

ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
        "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
        "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
        "eighty", "ninety"]

UNITS = {
    "mm": "millimetre", "cm": "centimetre", "m": "metre", "kg": "kilogram",
    "g": "gram", "ml": "millilitre", "l": "litre", "nm": "newton metre",
}

MAX_CHARS = 340


def words(n: int) -> str:
    if n < 0 or n > 999:
        return str(n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    rest = n % 100
    return ONES[n // 100] + " hundred" + (" and " + words(rest) if rest else "")


def _plural(label: str, qty: int | None) -> str:
    if not qty or qty == 1 or label.endswith("s"):
        return label
    return label + "s"


def say_part(p: Part) -> str:
    """'E  Wooden dowel 8 mm' x12  ->  'twelve eight-millimetre wooden dowels'."""
    label = re.sub(r"^[A-Z]\s{2,}", "", p.label).strip()   # drop the key letter
    label = expand_units(label).lower()
    if p.qty and p.qty > 1:
        return f"{words(p.qty)} {_plural(label, p.qty)}"
    return label if label[:1].isupper() else f"the {label}"


def expand_units(text: str) -> str:
    """'8 mm' -> 'eight millimetre'. Pluralized only when the unit ends a clause:
    a dowel is an '8 millimetre dowel', but you tighten to '5 newton metres'."""
    def sub(m):
        unit = UNITS[m.group(2).lower()]
        tail = text[m.end():m.end() + 2]
        standalone = tail.strip()[:1] in {"", ",", ".", ";", ":", "!", "?", ")"}
        if standalone and m.group(1) not in {"1", "1.0"}:
            unit += "s"
        return f"{m.group(1)} {unit}"
    return re.sub(r"\b(\d+(?:[.,]\d+)?)\s*(mm|cm|kg|ml|nm)\b", sub, text, flags=re.I)


def clean(text: str) -> str:
    """Make written prose speakable without changing what it says."""
    t = re.sub(r"https?://\S+", "", text)
    t = re.sub(r"\(\s*(?:see\s+)?(?:fig(?:ure)?\.?|image|photo|diagram)\s*[^)]*\)", "", t, flags=re.I)
    t = re.sub(r"\[[^\]]*\]\([^)]*\)", lambda m: m.group(0).split("]")[0][1:], t)  # md links
    t = re.sub(r"[*_`#>]+", " ", t)
    t = re.sub(r"\bx\s*(\d{1,3})\b", lambda m: words(int(m.group(1))), t, flags=re.I)
    t = re.sub(r"\b(\d{1,3})\s*x\b(?!\s*\d)", lambda m: words(int(m.group(1))), t, flags=re.I)
    t = expand_units(t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def trim(text: str, limit: int = MAX_CHARS) -> str:
    """Cut at a sentence boundary, never mid-clause."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end > limit * 0.45:
        return cut[:end + 1]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > 0 else cut).rstrip(" ,;:") + "…"


def for_step(step: Step, total: int) -> str:
    head = f"Step {words(step.index)} of {words(total)}."
    body = clean(step.body)
    title = clean(step.title)
    if title and title.lower() not in body.lower()[:120] and not re.fullmatch(
            r"step\s+\d+", title, re.I):
        body = f"{title}. {body}".strip(". ").strip() + "."
    if body:
        return trim(f"{head} {body}")
    # Wordless diagram: name what the panel shows, or say nothing more.
    named = [say_part(p) for p in step.parts[:3] if p.label != p.key]
    if named:
        joined = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
        return f"{head} You need {joined}."
    return head


def opening(manual: Manual) -> str:
    n = len(manual.steps)
    line = f"{clean(manual.title)}. {words(n).capitalize()} step{'s' if n != 1 else ''}."
    if len(manual.parts) == 1:
        line += " First, check you have the part."
    elif manual.parts:
        line += f" First, check you have all {words(len(manual.parts))} parts."
    return line


def closing(manual: Manual) -> str:
    return f"That is all {words(len(manual.steps))} steps. {clean(manual.title)} is complete."


def resolve_keys(manual: Manual) -> Manual:
    """Give every bare part letter on a diagram the name from the parts list.

    A panel that prints 'A' and 'B' means nothing on its own; the parts page
    says A is a side panel. Joining the two is the whole reason a wordless
    manual can be narrated at all.
    """
    named = {p.key: p for p in manual.parts if p.key}
    for step in manual.steps:
        for i, part in enumerate(step.parts):
            full = named.get(part.key) if part.key else None
            if full and part.label == part.key:
                step.parts[i] = Part(label=full.label, qty=part.qty, key=part.key)
    return manual


def annotate(manual: Manual) -> Manual:
    """Fill in `narration` for every step. Idempotent."""
    resolve_keys(manual)
    total = len(manual.steps)
    for s in manual.steps:
        s.narration = for_step(s, total)
    return manual
