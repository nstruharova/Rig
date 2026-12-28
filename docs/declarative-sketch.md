# Could a manual be data instead of code?

`rig/model3d.py` is 1,283 lines. 721 of them — 56% — are two hand-written
functions: `malm_low_bed()` at 364 lines and `pax_wardrobe()` at 357. Only 507
lines are machinery that a third manual would reuse.

That is the number that decides whether Rig is a tool or two demos. This note
sketches what the per-manual half would look like as data, and is honest about
the part that does not become data.

## Step 1 of the MALM today

Four hook screws into two flat panels. In code, after the boards are declared:

```python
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
```

Twelve lines, and every number in them was read off the drawing by a human:
`x_joint` is "just inside where the rail will sit", `board_t / 2 + 0.5` is "proud
of the face", `(0, 0, 1)` is "driven from above while the panel is flat".

## The same step as data

```yaml
step 1:
  note: >
    Both panels flat on the floor. Four hook screws are driven halfway in and
    left standing — nothing is joined to anything yet.
  fit:
    - part: hook screw        # 4x, art 114334
      at: [headboard.corner.*, footboard.corner.*]
      from: above             # the panels are lying face up
      with: spanner
      turns: 4.5
      seats: half             # the stud stays proud; a bracket goes over it later
```

Seven lines, and nothing in them is arithmetic. The saving is not the syntax —
it is that `headboard.corner.*` replaces `xs * sgn * x_joint`.

## What that costs to build

The format needs one new thing: **anchors**. A part has named features — a
board has corners, edges, faces and a hole pattern — and a fitting is placed at
one of them, not at a coordinate. `from: above` resolves against the part's pose
*at that step*, which is why a screw driven into a panel lying flat and the same
screw driven into it standing need no separate spelling.

Rough shape of the work:

| Piece | Estimate |
|---|---|
| Anchor resolver (named features on a board, `*` expansion) | ~150 lines |
| Loader: YAML → the existing `Part3D` / `Key` objects | ~120 lines |
| Keeping `_stagger` / `_in_turn` sequencing automatic from `fit:` order | ~40 lines |
| **Machinery total** | **~310 lines, once** |
| MALM as data | ~90 lines (from 364) |
| PAX as data | ~110 lines (from 357) |

Both existing manuals are the test: the loader is right when the data produces
the same scene the hand-written function does, and `tests/test_render.py` and
`tests/test_pax.py` already assert what that scene must satisfy.

## What this does not solve

**Somebody still has to read the drawing.** The data says a hook screw goes in
the corner of the headboard; it does not know that from the PDF. Nothing in Rig
infers geometry from a manual, and this sketch does not change that — it makes
authoring cheaper, not automatic.

So the honest claim for a format like this is: a new manual becomes an
afternoon of reading drawings and writing ~100 lines of data, instead of a day
of writing ~360 lines of Python and finding the mistakes by rendering them. That
is the difference between a tool somebody else could use and a thing only its
author can extend.

**The step that would make it automatic** is reading part geometry and hole
positions out of the drawings themselves. That is a vision problem, not a
modelling one, and it is unsolved here.
