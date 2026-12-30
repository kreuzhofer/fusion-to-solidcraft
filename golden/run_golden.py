#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Golden tests for the Fusion->SolidCraft timeline translator.

Each case hand-authors a timeline exactly as ExtractTimeline.py emits it, for a part whose volume
can be computed by hand. The translator builds it and we compare against that analytic value, so a
regression shows up as a number rather than as a part that merely looks plausible.

Includes negative controls: a feature type with no mapping, and a suppressed feature. A translator
that silently "handles" those would be worse than one that admits the gap, so the suite fails if
they come back translated.

    python run_golden.py
"""

import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TRANSLATOR = os.path.join(os.path.dirname(HERE), "timeline_to_solidcraft.py")
sys.path.insert(0, os.path.dirname(HERE))
from timeline_to_solidcraft import find_cli  # noqa: E402

CLI = find_cli()

# Measured from a control (cylinder r10 h20 reads 1.13e-4 low): curved faces are measured from a
# tessellation, so anything at or below this is the measurement floor, not a translation error.
TOL = 2e-3


def sketch_rect(w, h, name="Sketch1", x0=0.0, y0=0.0):
    c = [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]
    return {
        "name": name,
        "plane": {"name": "XY", "kind": "ConstructionPlane"},
        "curves": [{"type": "line", "construction": False,
                    "start": c[i], "end": c[(i + 1) % 4]} for i in range(4)],
        "constraints": [], "dimensions": [], "profile_count": 1,
    }


def design(name, params, timeline):
    return {"name": name, "id": name, "version": 1, "path": "Golden/" + name,
            "units": "mm", "parameters": params, "timeline": timeline,
            "components": [], "stats": {}}


def case_rounded_plate():
    W, H, T, R = 60.0, 40.0, 12.0, 5.0
    doc = design("RoundedPlate", [
        {"name": "plate_t", "expression": "12 mm", "unit": "mm", "value": 1.2, "comment": ""},
        {"name": "corner_r", "expression": "5 mm", "unit": "mm", "value": 0.5, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "plate_t", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "radius": {"expression": "corner_r", "value_mm": R}, "edge_count": 4,
         "edge_points": [[0, 0, T / 2], [W, 0, T / 2], [W, H, T / 2], [0, H, T / 2]]}])
    vol = W * H * T - 4 * (R * R - math.pi * R * R / 4) * T
    return doc, vol, 3


def case_chamfered_block():
    W, H, T, D = 50.0, 30.0, 20.0, 3.0
    doc = design("ChamferedBlock", [
        {"name": "ch", "expression": "3 mm", "unit": "mm", "value": 0.3, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]},
        {"index": 2, "name": "Chamfer1", "entity": "ChamferFeature", "suppressed": False,
         "distance": {"expression": "ch", "value_mm": D}, "edge_count": 4,
         "edge_points": [[0, 0, T / 2], [W, 0, T / 2], [W, H, T / 2], [0, H, T / 2]]}])
    vol = W * H * T - 4 * (D * D / 2) * T
    return doc, vol, 3


def case_shelled_box():
    S, T, TH = 40.0, 30.0, 2.0
    doc = design("ShelledBox", [
        {"name": "wall", "expression": "2 mm", "unit": "mm", "value": 0.2, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(S, S)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "30 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}]},
        {"index": 2, "name": "Shell1", "entity": "ShellFeature", "suppressed": False,
         "thickness": {"expression": "wall", "value_mm": TH},
         "face_count": 1, "face_points": [[S / 2, S / 2, T]]}])
    inner = (S - 2 * TH) ** 2 * (T - TH)
    return doc, S * S * T - inner, 3


def case_parametric_rebuild():
    """The point of the whole exercise: the rebuilt part must still be driven by parameters."""
    W, H = 50.0, 25.0
    doc = design("ParametricPlate", [
        {"name": "thk", "expression": "8 mm", "unit": "mm", "value": 0.8, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "thk", "value_mm": 8.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]}])
    return doc, W * H * 8.0, 2


def case_negative_controls():
    """A feature with no mapping and a suppressed one must both be reported, not absorbed."""
    W, H = 30.0, 20.0
    doc = design("NegativeControls", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]},
        {"index": 2, "name": "Loft1", "entity": "LoftFeature", "suppressed": False},
        {"index": 3, "name": "Fillet_off", "entity": "FilletFeature", "suppressed": True,
         "radius": {"expression": "2 mm", "value_mm": 2.0},
         "edge_points": [[0, 0, 5]], "edge_count": 1}])
    return doc, W * H * 10.0, 2  # only sketch+extrude should translate



def case_constrained_sketch():
    """Re-applying Fusion's constraints must not change the solid, or over-constrain it."""
    W, H, T = 45.0, 25.0, 10.0
    sk = sketch_rect(W, H)
    # Tokens are what tie a constraint back to its curves; Fusion supplies them per entity.
    for i, c in enumerate(sk["curves"]):
        c["token"] = "tok%d" % i
    sk["constraints"] = [
        {"type": "parallel", "refs": ["tok0", "tok2"]},
        {"type": "parallel", "refs": ["tok1", "tok3"]},
        {"type": "equal", "refs": ["tok0", "tok2"]},
    ]
    sk["dimensions"] = [
        {"type": "linear", "expression": "plate_w", "value_mm": W, "refs": ["tok0"]},
    ]
    doc = design("ConstrainedSketch", [
        {"name": "plate_w", "expression": "45 mm", "unit": "mm", "value": 4.5, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]}])
    return doc, W * H * T, 2


def case_dimensionless_parameter():
    """A plain count parameter (Fusion's unit "") must not default to a length when it is
    mixed with an explicit length in one formula: the result must still come out as a length.

    Crosslink: a real design's `(42 * Columns) * 1 mm + (2 * Grid_Edge)` failed with "cannot
    add an area and a length", because the translator only sent `unit` when it was non-empty,
    so a plain count like Columns (Fusion's unit "") reached the engine with no unit at all,
    and the engine defaults an untagged parameter to mm.
    """
    L, Wd = 10.0, 20.0
    width_mm = (10 * 4) * 1.0 + (2 * 1.5)  # 40 + 3 = 43.0
    doc = design("DimensionlessParameter", [
        {"name": "Count", "expression": "4", "unit": "", "value": 4.0, "comment": ""},
        {"name": "Gap", "expression": "1.5 mm", "unit": "mm", "value": 0.15, "comment": ""},
        {"name": "Width", "expression": "( 10 * Count ) * 1 mm + ( 2 * Gap )", "unit": "mm",
         "value": width_mm / 10.0, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(L, Wd)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "Width", "value_mm": width_mm}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [L / 2, Wd / 2], "area_mm2": L * Wd}]}])
    return doc, L * Wd * width_mm, 2


def case_extrude_targets():
    """A join/cut/intersect extrude must touch only the bodies Fusion actually joined it with,
    not every body its new volume happens to touch: two bodies Fusion kept separate must stay
    separate even where the new volume's profile overlaps both.

    Crosslink: a real design's Extrude4 (operation "join") merged two bodies Fusion always kept
    separate ("Bottom Cover" and "Bottom Paper Tray") into one, because solid.extrude's join
    defaults to every body the new volume touches unless `targets` says otherwise.
    """
    doc = design("ExtrudeTargets", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 20, "Sketch1", 0, 0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [5, 10], "area_mm2": 200.0}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 2000.0,
              "bbox_mm": [[0, 0, 0], [10, 20, 10]]}]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, "Sketch2", 20, 0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [25, 5], "area_mm2": 100.0}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 2000.0,
              "bbox_mm": [[0, 0, 0], [10, 20, 10]]},
             {"name": "Target", "solid": True, "volume_mm3": 1000.0,
              "bbox_mm": [[20, 0, 0], [30, 10, 10]]}]},
        {"index": 4, "name": "Sketch3", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20, 10, "Sketch3", 5, 0)},
        {"index": 5, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "0",
         "profiles": [{"sketch": "Sketch3", "point": [15, 5], "area_mm2": 200.0}],
         "x": {"bodies": [{"name": "Target"}]},
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 2000.0,
              "bbox_mm": [[0, 0, 0], [10, 20, 10]]},
             {"name": "Target", "solid": True, "volume_mm3": 2500.0,
              "bbox_mm": [[5, 0, 0], [30, 10, 10]]}]}])
    return doc, 4500.0, 6


def case_sketch_naming_drift():
    """A feature that picks a face, not a named sketch, can make SolidCraft create a sketch of
    its own; a later Fusion sketch must still be found by what the engine actually calls it, not
    by counting the sketch.create calls this script itself issued.

    Crosslink: a real design's face-picked Press Pull extrude left such a sketch behind, which
    silently shifted every later sketch's assumed name by one; a later feature then read its
    profile from the wrong sketch and built a different, wrong shape without ever failing to
    translate.
    """
    doc = design("SketchNamingDrift", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20, 20)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [10, 10], "area_mm2": 400.0}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 4000.0,
              "bbox_mm": [[0, 0, 0], [20, 20, 10]]}]},
        {"index": 2, "name": "FaceCut", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "-2 mm", "value_mm": -2.0}, "operation": "1",
         "profile_count": 1, "profile_faces": [{"point": [0, 10, 5], "body": "Anchor"}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 3600.0,
              "bbox_mm": [[2, 0, 0], [20, 20, 10]]}]},
        {"index": 3, "name": "NotchSketch", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, "NotchSketch", 25, 0)},
        {"index": 4, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "NotchSketch", "point": [30, 5], "area_mm2": 100.0}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 3600.0,
              "bbox_mm": [[2, 0, 0], [20, 20, 10]]},
             {"name": "Tab", "solid": True, "volume_mm3": 500.0,
              "bbox_mm": [[25, 0, 0], [35, 10, 5]]}]}])
    return doc, 4100.0, 5


def _sketch_two_rects(name, a, b):
    """A sketch of two disjoint rectangles, (x0, y0, w, h) each -- one Fusion sketch feeding a
    multi-profile "new body" extrude that leaves two separate bodies of one name."""
    curves = []
    for x0, y0, w, h in (a, b):
        c = [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]
        curves += [{"type": "line", "construction": False,
                    "start": c[i], "end": c[(i + 1) % 4]} for i in range(4)]
    return {"name": name, "plane": {"name": "XY", "kind": "ConstructionPlane"},
            "curves": curves, "constraints": [], "dimensions": [], "profile_count": 2}


def case_same_name_targets():
    """A multi-profile "new body" extrude can leave two Fusion bodies sharing one name (Fusion
    does not rename either). A later join must still land on the one Fusion actually joined
    with, found by this step's own recorded participant, not by name alone -- two bodies of one
    name collapse to a single dict entry, "whichever was paired last".

    Crosslink: a real design's Extrude21 (a join) grew the wrong one of two bodies both named
    "Top Cover"; the total volume came out close to right regardless, since the growth just
    landed on a different body than it should have -- only checking each body's own volume
    catches it.
    """
    doc = design("SameNameTargets", [], [
        {"index": 0, "name": "SketchAB", "entity": "Sketch", "suppressed": False,
         "sketch": _sketch_two_rects("SketchAB", (0, 0, 10, 10), (20, 0, 10, 20))},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [
             {"sketch": "SketchAB", "point": [5, 5], "area_mm2": 100.0},
             {"sketch": "SketchAB", "point": [25, 10], "area_mm2": 200.0}],
         "bodies_after": [
             {"name": "Lid", "solid": True, "volume_mm3": 500.0,
              "bbox_mm": [[0, 0, 0], [10, 10, 5]]},
             {"name": "Lid", "solid": True, "volume_mm3": 1000.0,
              "bbox_mm": [[20, 0, 0], [30, 20, 5]]}]},
        {"index": 2, "name": "SketchC", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, "SketchC", 0, -10)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "2 mm", "value_mm": 2.0}, "operation": "0",
         "profiles": [{"sketch": "SketchC", "point": [5, -5], "area_mm2": 100.0}],
         "x": {"bodies": [
             {"name": "Lid", "volume_mm3": 700.0, "bbox_mm": [[0, -10, 0], [10, 10, 5]]}]},
         "bodies_after": [
             {"name": "Lid", "solid": True, "volume_mm3": 700.0,
              "bbox_mm": [[0, -10, 0], [10, 10, 5]]},
             {"name": "Lid", "solid": True, "volume_mm3": 1000.0,
              "bbox_mm": [[20, 0, 0], [30, 20, 5]]}]}])
    return doc, 1700.0, 4, [700.0, 1000.0]


def case_fillet_radius_rescue():
    """A rolling-ball fillet whose chain would need to consume a whole face outright is refused
    by SolidCraft's kernel, which names the largest radius that does fit ("it builds at a radius
    of X mm"). Dropping the whole step instead of retrying at that radius leaves the body bigger
    than Fusion's there, which a later face-picked feature measures from and can silently
    overcut it -- cascading, growing, through everything built on that body since.

    Crosslink: a real design's Fillet3, rounding the full perimeter of a thin plate's step where
    it meets a much taller wall, at radius = exactly half the plate's thickness, failed this way;
    two features later (not this one), the body it should have trimmed was still its full,
    unfilleted size, and the divergence first became visible only there, far from the fillet that
    actually caused it.

    The expected volume is taken from one trusted build at the engine's own reported radius: a
    rolling-ball blend wrapped around a step like this one has no simple closed form to check it
    against by hand, the way a plain straight-edge fillet's does. ``expected_steps`` is the real
    check that the retry happened at all -- it only reaches 5 if the fillet comes back translated
    rather than dropped.
    """
    doc = design("FilletRadiusRescue", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20, 15, "Sketch1", 0, 0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "4 mm", "value_mm": 4.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [10, 7.5], "area_mm2": 300.0}]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(4, 15, "Sketch2", -4, 0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": 20.0}, "operation": "0",
         "profiles": [{"sketch": "Sketch2", "point": [-2, 7.5], "area_mm2": 60.0}]},
        {"index": 4, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "radius": {"expression": "2 mm", "value_mm": 2.0}, "edge_count": 9,
         "edge_points": [
             [-4, 7.5, 0], [10, 0, 0], [10, 0, 4], [20, 7.5, 0], [20, 7.5, 4],
             [20, 0, 2], [10, 15, 0], [10, 15, 4], [20, 15, 2]]}])
    return doc, 2286.959908214413, 5


def case_symmetric_extrude():
    """A symmetric extrude's own distance is what each side measures, same as typed into
    Fusion's dialog -- the engine's default instead reads it as the total thickness and splits
    it in half between the two sides, quietly halving the solid.

    Crosslink: a real design's Extrude22, a hinge knuckle's symmetric depth, built at half its
    true volume this way; matched to Fusion's own recorded volume delta only once doubled.
    """
    W, H, D = 12.0, 8.0, 3.0
    doc = design("SymmetricExtrude", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "3 mm", "value_mm": D}, "operation": "3", "extent_type": "2",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]}])
    return doc, W * H * D * 2, 2


def case_consumed_body_target():
    """Fusion's own participant list names only the body a join started on, a Join From Face's
    or Join From Sketch's; a join whose new volume also reaches a second body, never named
    there, still absorbs it -- that second body is simply gone from `bodies_after`. Restricting
    the rebuild's join to just the named participant leaves that second body apart, untouched,
    forgotten for the rest of the design, even though its own volume (and everything built on
    it since) belongs with the first body now.

    Crosslink: a real design's Extrude22, a hinge pin's knuckle repeated four times, named only
    one repeat as its participant; the other three, each its own body after the revolve before
    it, were never named again anywhere and stayed apart, 1.22 % short on the one body Fusion
    actually built.
    """
    doc = design("ConsumedBodyTarget", [], [
        {"index": 0, "name": "SketchA", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, "SketchA", 0, 0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "SketchA", "point": [5, 5], "area_mm2": 100.0}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 500.0,
              "bbox_mm": [[0, 0, 0], [10, 10, 5]]}]},
        {"index": 2, "name": "SketchB", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, "SketchB", 20, 0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "SketchB", "point": [25, 5], "area_mm2": 100.0}],
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 500.0,
              "bbox_mm": [[0, 0, 0], [10, 10, 5]]},
             {"name": "Extra", "solid": True, "volume_mm3": 500.0,
              "bbox_mm": [[20, 0, 0], [30, 10, 5]]}]},
        {"index": 4, "name": "SketchBridge", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(30, 10, "SketchBridge", 0, 0)},
        {"index": 5, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "0",
         "profiles": [{"sketch": "SketchBridge", "point": [15, 5], "area_mm2": 300.0}],
         "x": {"bodies": [
             {"name": "Anchor", "volume_mm3": 1500.0, "bbox_mm": [[0, 0, 0], [30, 10, 5]]}]},
         "bodies_after": [
             {"name": "Anchor", "solid": True, "volume_mm3": 1500.0,
              "bbox_mm": [[0, 0, 0], [30, 10, 5]]}]}])
    return doc, 1500.0, 6, [1500.0]


CASES = [case_rounded_plate, case_chamfered_block, case_shelled_box,
         case_parametric_rebuild, case_negative_controls,
         case_constrained_sketch, case_dimensionless_parameter,
         case_extrude_targets, case_sketch_naming_drift, case_same_name_targets,
         case_fillet_radius_rescue, case_symmetric_extrude, case_consumed_body_target]


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def measure(path):
    p = run([CLI, "eval", os.path.abspath(path)])
    txt = (p.stdout or "").strip()
    if not txt.startswith("{"):
        return None, (p.stderr or p.stdout or "no output").strip()[:200]
    d = json.loads(txt)
    return d, None


def main():
    if not os.path.exists(CLI):
        sys.exit("solidcraft-cli not found at " + CLI)

    print("{:<20} {:>14} {:>14} {:>10}  {}".format(
        "case", "expected", "built", "drift", "result"))
    print("-" * 78)

    failures = []
    for fn in CASES:
        result = fn()
        doc, expected_vol, expected_steps = result[:3]
        expected_bodies = result[3] if len(result) > 3 else None
        name = doc["name"]
        tj = os.path.join(HERE, name + ".timeline.json")
        sj = os.path.join(HERE, name + ".json")
        with open(tj, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)

        argv = [sys.executable, TRANSLATOR, tj, "-o", sj]
        if name == "ConstrainedSketch":
            argv.append("--constraints")
        p = run(argv)
        if p.returncode != 0:
            failures.append((name, "translator failed: " + (p.stderr or "")[:160]))
            print("{:<20} {:>14} {:>14} {:>10}  TRANSLATOR FAILED".format(name, "-", "-", "-"))
            continue

        with open(os.path.splitext(sj)[0] + ".coverage.json", encoding="utf-8") as fh:
            cov = json.load(fh)

        if cov["steps_translated"] != expected_steps:
            failures.append((name, "translated {} steps, expected {}".format(
                cov["steps_translated"], expected_steps)))

        d, err = measure(sj)
        if err:
            failures.append((name, "build failed: " + err))
            print("{:<20} {:>14.4f} {:>14} {:>10}  BUILD FAILED".format(name, expected_vol, "-", "-"))
            continue

        got = d["total"]["volume_mm3"]
        drift = abs(got - expected_vol) / expected_vol
        ok = drift <= TOL
        if not ok:
            failures.append((name, "volume drift {:.3e} over tolerance".format(drift)))
        # The total can come out right while two bodies traded volume between them (a join or
        # cut landed on the wrong one of two Fusion bodies sharing a name): check each body's
        # own volume where a case cares, since the total alone would not catch that.
        if expected_bodies is not None:
            got_vols = sorted(b.get("volume_mm3") or 0.0 for b in d.get("bodies") or [])
            want_vols = sorted(expected_bodies)
            same = len(got_vols) == len(want_vols) and all(
                abs(g - w) <= max(TOL * abs(w), 1e-6) for g, w in zip(got_vols, want_vols))
            if not same:
                ok = False
                failures.append((name, "bodies {} mm3, expected {} mm3".format(got_vols, want_vols)))
        print("{:<20} {:>14.4f} {:>14.4f} {:>10.2e}  {}".format(
            name, expected_vol, got, drift, "pass" if ok else "FAIL"))

    # The parametric case must actually rebuild when the parameter changes.
    print("\nparametric rebuild check")
    sj = os.path.join(HERE, "ParametricPlate.json")
    bump = os.path.join(HERE, "_bump.json")
    with open(bump, "w", encoding="utf-8") as fh:
        json.dump({"commands": [{"command": "parameters.change",
                                 "params": {"name": "thk", "expression": "20 mm"}}]}, fh)
    out = os.path.join(HERE, "_bumped.json")
    run([CLI, "run", os.path.abspath(sj), "--quiet", "--save", os.path.abspath(out)])
    run([CLI, "run", os.path.abspath(bump), "--in", os.path.abspath(out),
         "--quiet", "--save", os.path.abspath(out)])
    d, err = measure(out)
    want = 50.0 * 25.0 * 20.0
    if err or not d:
        failures.append(("ParametricPlate", "rebuild failed: " + str(err)))
        print("  FAILED: {}".format(err))
    else:
        got = d["total"]["volume_mm3"]
        ok = abs(got - want) / want <= TOL
        print("  thk 8mm -> 20mm: expected {:.1f}, got {:.4f}  {}".format(
            want, got, "pass" if ok else "FAIL"))
        if not ok:
            failures.append(("ParametricPlate", "rebuild gave {} not {}".format(got, want)))

    print("\n" + "=" * 78)
    if failures:
        print("{} FAILURE(S)".format(len(failures)))
        for n, why in failures:
            print("  {}: {}".format(n, why))
        return 1
    print("all golden cases pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
