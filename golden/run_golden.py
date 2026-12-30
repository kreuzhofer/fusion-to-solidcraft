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
from timeline_to_solidcraft import find_cli, save_sc_file  # noqa: E402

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


def case_through_all_cut():
    """Fusion's "Through all" extent: no distance and no target, the extrude runs on through
    every body -- the engine's through_all, here as a cut of a rectangular hole."""
    W, H, T, w, h = 40.0, 20.0, 10.0, 10.0, 10.0
    doc = design("ThroughAllCut", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(w, h, name="Sketch2", x0=15.0, y0=5.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "extent_definition": "ThroughAllExtentDefinition", "operation": "1",
         "profiles": [{"sketch": "Sketch2", "point": [20.0, 10.0], "area_mm2": w * h}]}])
    return doc, W * H * T - w * h * T, 4


def case_unreadable_profiles():
    W, H, T = 10.0, 10.0, 5.0
    body = {"name": "Body1", "component": "Root", "solid": True, "faces": 6,
            "volume_mm3": W * H * T, "area_mm2": 2 * W * H + 4 * W * T,
            "bbox_mm": [[0, 0, 0], [W, H, T]]}
    empty = {"name": "Sketch2", "plane": {"name": "XY"},
             "curves": [{"type": "line", "construction": False, "start": [0, 0],
                         "end": [5, 0], "token": "line2"},
                        {"type": "ellipse", "construction": False, "center": [0, 0],
                         "major_end": [5, 0], "minor_radius_mm": 2,
                         "orientation_unrecorded": True, "token": "ellipse2"}],
             "constraints": [], "dimensions": [], "profile_count": 1}
    duplicate_profiles = [{"sketch": "Sketch3", "point": [W / 2, H / 2],
                           "area_mm2": W * H} for _ in range(3)]
    doc = design("UnreadableProfiles", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H, name="Sketch1")},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [body]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": empty},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [0, 0], "area_mm2": 20}],
         "bodies_after": [body]},
        {"index": 4, "name": "Sketch3", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H, name="Sketch3")},
        {"index": 5, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": duplicate_profiles, "bodies_after": [body]}])
    return doc, W * H * T, 4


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

def case_thread_cosmetic():
    radius, height = 3.0, 20.0
    body = {"name": "Body1", "solid": True, "faces": 3,
            "volume_mm3": math.pi * radius * radius * height,
            "area_mm2": 2 * math.pi * radius * height + 2 * math.pi * radius * radius,
            "bbox_mm": [[-radius, -radius, 0], [radius, radius, height]]}
    face = {"surface": {"type": "Cylinder", "origin": [0, 0, 0],
                        "axis": [0, 0, 1], "radius_mm": radius},
            "point": [radius, 0, height / 2], "body": "Body1"}
    doc = design("ThreadCosmetic", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": {"name": "Sketch1", "plane": {"name": "XY"},
                    "curves": [{"type": "circle", "construction": False,
                                "center": [0, 0], "radius_mm": radius}],
                    "constraints": [], "dimensions": [], "profile_count": 1}},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": height}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [0, 0],
                       "area_mm2": math.pi * radius * radius}],
         "bodies_after": [body]},
        {"index": 2, "name": "Thread1", "entity": "ThreadFeature", "suppressed": False,
         "thread": {"full_length": "True", "designation": "M6x1", "class": "6g"},
         "bodies_after": [body],
         "x": {"props": {"type": "ThreadFeature", "isModeled": False,
                         "isRightHanded": True, "isFullLength": True,
                         "threadInfo": {"threadDesignation": "M6x1", "threadClass": "6g"}},
               "faces": [face], "bodies": [body], "body_count": 1, "face_count": 1}}])
    return doc, math.pi * radius * radius * height, 3

def case_cut_paste():
    body = {"name": "Body1", "solid": True, "faces": 6, "volume_mm3": 1000.0,
            "area_mm2": 600.0, "bbox_mm": [[0, 0, 0], [10, 10, 10]]}
    doc = design("CutPasteState", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [5, 5], "area_mm2": 100}],
         "bodies_after": [body]},
        {"index": 2, "name": "CutPaste1", "entity": "CutPasteBody", "suppressed": False,
         "x": {"props": {"type": "CutPasteBody", "name": "CutPaste1"},
               "inputs": {"sourceBody": {"_": "list", "items": [{"_": "body", "body": body}]}}},
         "state_step": {"scope": "changed", "bodies": ["Body1"],
                        "file": "CutPasteSource.step"}}])
    return doc, 2000.0, 3


def case_snapshot():
    W, H, T = 30.0, 20.0, 8.0
    body = {"name": "Body1", "solid": True, "faces": 6,
            "volume_mm3": W * H * T, "area_mm2": 2 * (W * H + W * T + H * T),
            "bbox_mm": [[0, 0, 0], [W, H, T]]}
    doc = design("SnapshotCarried", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "8 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [body]},
        {"index": 2, "name": "Snapshot1", "entity": "Snapshot", "suppressed": False,
         "bodies_after": [body], "x": {"props": {"type": "Snapshot", "name": "Snapshot1"}}}])
    return doc, W * H * T, 3


def case_sweep_path():
    W, H, L = 10.0, 6.0, 20.0
    profile = sketch_rect(W, H, name="Profile", x0=-W / 2, y0=-H / 2)
    profile["plane"] = {"name": "XZ"}
    path = {"name": "Path", "plane": {"name": "XY"},
            "curves": [{"type": "line", "construction": False,
                        "start": [0, 0], "end": [0, L], "token": "path-line"}],
            "constraints": [], "dimensions": [], "profile_count": 0}
    doc = design("SweepPath", [], [
        {"index": 0, "name": "Profile", "entity": "Sketch", "suppressed": False,
         "sketch": profile},
        {"index": 1, "name": "Path", "entity": "Sketch", "suppressed": False,
         "sketch": path},
        {"index": 2, "name": "Sweep1", "entity": "SweepFeature", "suppressed": False,
         "operation": 3, "profiles": [{"sketch": "Profile", "point": [0, 0],
                                        "area_mm2": W * H}],
         "x": {"props": {"type": "SweepFeature", "orientation": 1,
                         "isDirectionFlipped": False, "guideSurfaces": {"items": []},
                         "profileScaling": 0, "taperAngle": {"value": 0},
                         "twistAngle": {"value": 0}},
               "inputs": {"path": {"items": [{"entity": {
                   "_": "sketch_entity", "type": "SketchLine",
                   "sketch": "Path", "token": "path-line"}}]}}}}])
    return doc, W * H * L, 3


def case_sweep_spline():
    W, H, L = 10.0, 6.0, 20.0
    profile = sketch_rect(W, H, name="Profile", x0=-W / 2, y0=-H / 2)
    profile["plane"] = {"name": "XZ"}
    path = {"name": "Path", "plane": {"name": "XY"},
            "curves": [{"type": "control_spline", "construction": False,
                        "samples": [[0, 0], [0, L / 2], [0, L]], "token": "path-spline"}],
            "constraints": [], "dimensions": [], "profile_count": 0}
    doc = design("SweepSpline", [], [
        {"index": 0, "name": "Profile", "entity": "Sketch", "suppressed": False,
         "sketch": profile},
        {"index": 1, "name": "Path", "entity": "Sketch", "suppressed": False,
         "sketch": path},
        {"index": 2, "name": "Sweep1", "entity": "SweepFeature", "suppressed": False,
         "operation": 3, "profiles": [{"sketch": "Profile", "point": [0, 0],
                                        "area_mm2": W * H}],
         "x": {"props": {"type": "SweepFeature", "orientation": 1,
                         "isDirectionFlipped": False, "guideSurfaces": {"items": []},
                         "profileScaling": 0, "taperAngle": {"value": 0},
                         "twistAngle": {"value": 0}},
               "inputs": {"path": {"items": [{"entity": {
                   "_": "sketch_entity", "type": "SketchControlPointSpline",
                   "sketch": "Path", "token": "path-spline"}}]}}}}])
    return doc, W * H * L, 3


def case_delete_face():
    """Delete Face on a fillet: the engine heals the neighbours across the gap and the sharp
    edge comes back, so the volume is the unfilleted box's."""
    S, T, R = 20.0, 10.0, 5.0
    d = R / math.sqrt(2)  # the blend's 45-degree point, R/sqrt(2) from each tangent edge
    doc = design("DeleteFace", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(S, S)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "radius": {"expression": "5 mm", "value_mm": R}, "edge_count": 1,
         "edge_points": [[S / 2, 0, T]]},
        {"index": 3, "name": "DeleteFace1", "entity": "DeleteFaceFeature", "suppressed": False,
         "x": {"props": {"type": "DeleteFaceFeature", "name": "DeleteFace1",
                         "timeline_index": "3", "isParametric": "True",
                         "isSuppressed": "False"},
               "body_count": 1,
               "bodies": [{"name": "Body1",
                          "volume_mm3": S * S * T - (R * R - math.pi * R * R / 4) * S}],
               "face_count": 1,
               "faces": [{"point": [S / 2, R - d, T - R + d],
                         "area_mm2": math.pi * R / 2 * S,
                         "body": "Body1",
                          "surface": {"type": "Cylinder"}}]}}])
    return doc, S * S * T, 4


def case_loft_sections():
    W, H, T = 20.0, 10.0, 10.0
    def section_sketch(name, z):
        sk = sketch_rect(W, H, name=name)
        sk["plane"] = {"name": "Custom"}
        sk["transform"] = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z / 10.0]
        return sk
    sections = [{"entity": {"_": "profile", "sketch": name,
                            "area_mm2": W * H, "centroid_raw": [W / 2, H / 2, 0]},
                 "endCondition": {"type": "LoftFreeEndCondition"}}
                for name in ("Sketch1", "Sketch2")]
    doc = design("LoftSections", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": section_sketch("Sketch1", 0)},
        {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": section_sketch("Sketch2", T)},
        {"index": 2, "name": "Loft1", "entity": "LoftFeature", "suppressed": False,
         "operation": 3,
         "x": {"props": {"type": "LoftFeature", "isSolid": True,
                         "centerLineOrRails": {"items": []}},
               "inputs": {"loftSections": {"items": sections}}}}])
    return doc, W * H * T, 3


def case_mirror_feature_inputs():
    source = {"name": "SourceA", "solid": True, "volume_mm3": 1000,
              "bbox_mm": [[0, 0, 0], [10, 10, 10]]}
    mirrored = {"name": "Mirrored", "solid": True, "volume_mm3": 2000,
                "bbox_mm": [[0, -10, 0], [10, 10, 10]]}
    doc = design("MirrorFeatureInputs", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, name="Sketch1")},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [5, 5], "area_mm2": 100}],
         "x": {"bodies": [source]}, "bodies_after": [source]},
        {"index": 2, "name": "Mirror1", "entity": "MirrorFeature", "suppressed": False,
         "x": {"body_count": 1, "bodies": [mirrored],
               "inputs": {"inputEntities": {"_": "list", "count": 1, "items": [
                   {"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1}]}},
               "props": {"isCombine": True,
                         "mirrorPlane": {"_": "construction_plane", "origin": [0, 0, 0],
                                         "normal": [0, 1, 0]}}},
         "bodies_after": [mirrored]}])
    return doc, 2000.0, 3


def case_mirror_overlap():
    source = {"name": "SourceA", "solid": True, "volume_mm3": 1000,
              "bbox_mm": [[-5, -5, 0], [5, 5, 10]]}
    mirrored = {"name": "Mirrored", "solid": True, "volume_mm3": 1000,
                "bbox_mm": [[-5, -5, 0], [5, 5, 10]]}
    doc = design("MirrorOverlap", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(10, 10, name="Sketch1", x0=-5, y0=-5)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [0, 0], "area_mm2": 100}],
         "x": {"bodies": [source]}, "bodies_after": [source]},
        {"index": 2, "name": "Mirror1", "entity": "MirrorFeature", "suppressed": False,
         "x": {"body_count": 1, "bodies": [mirrored],
               "inputs": {"inputEntities": {"_": "list", "count": 1, "items": [
                   {"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1}]}},
               "props": {"isCombine": False,
                         "mirrorPlane": {"_": "construction_plane", "origin": [0, 0, 0],
                                         "normal": [0, 1, 0]}}},
         "bodies_after": [mirrored]}])
    return doc, 1000.0, 3


CASES = [case_rounded_plate, case_chamfered_block, case_shelled_box,
         case_parametric_rebuild, case_negative_controls,
         case_constrained_sketch, case_dimensionless_parameter,
         case_extrude_targets, case_sketch_naming_drift, case_same_name_targets,
         case_fillet_radius_rescue, case_symmetric_extrude, case_consumed_body_target
         , case_through_all_cut
         , case_thread_cosmetic
         , case_cut_paste
         , case_snapshot
         , case_sweep_path
         , case_sweep_spline
         , case_delete_face
         , case_loft_sections
         , case_unreadable_profiles
         , case_mirror_feature_inputs
         , case_mirror_overlap
         ]



def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def ensure_cut_paste_source():
    path = os.path.join(HERE, "CutPasteSource.step")
    if os.path.exists(path):
        return
    script = os.path.join(HERE, "_cut_paste_source.json")
    commands = [
        {"command": "solid.box", "params": {"length": 10, "width": 10, "height": 10,
                                             "corner": [50, 0, 0]}},
        {"command": "file.export_step", "params": {"path": path}},
    ]
    with open(script, "w", encoding="utf-8") as fh:
        json.dump({"commands": commands}, fh)
    result = run([CLI, "run", script, "--quiet"])
    if result.returncode != 0 or not os.path.exists(path):
        raise RuntimeError("could not generate CutPasteSource.step: " + (result.stderr or result.stdout))


def measure(path):
    p = run([CLI, "eval", os.path.abspath(path)])
    txt = (p.stdout or "").strip()
    if not txt.startswith("{"):
        return None, (p.stderr or p.stdout or "no output").strip()[:200]
    d = json.loads(txt)
    return d, None


def check_stale_sc_not_served_as_current():
    """2026-12-12: a .sc left at the save path from an earlier run must never be mistaken for
    this run's result. Pre-seed a stale placeholder, then save a script whose replay fails
    outright (an unknown body -- no amount of --allow-errors recovers that one), and confirm
    the stale file is gone afterward and the failure is on record, rather than the stale file
    being left in place and reported as though this run had produced it. -> None, or why it
    failed."""
    sc_path = os.path.join(HERE, "_stale_check.sc")
    out_path = os.path.join(HERE, "_stale_check.json")
    script = {"commands": [
        {"command": "solid.box", "params": {"body_name": "Box1", "length": "10", "width": "10", "height": "10"}},
        {"command": "solid.remove", "params": {"bodies": ["DoesNotExist"]}}]}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(script, fh)
    with open(sc_path, "w", encoding="utf-8") as fh:
        fh.write("a .sc from an earlier, unrelated run")
    report = {"verify": {"bodies": 1}}
    save_sc_file(CLI, out_path, sc_path, report)
    if os.path.exists(sc_path):
        return "the stale .sc was still there after its regeneration failed"
    if not report.get("sc_replay_errors"):
        return "a failed regeneration went unrecorded"
    if report.get("sc_file"):
        return "sc_file was reported even though nothing was written this run"
    return None


def main():
    if not os.path.exists(CLI):
        sys.exit("solidcraft-cli not found at " + CLI)
    ensure_cut_paste_source()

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

    print("\nstale .sc check")
    why = check_stale_sc_not_served_as_current()
    if why:
        failures.append(("StaleSc", why))
        print("  FAILED: {}".format(why))
    else:
        print("  a .sc left from an earlier run is not served as this run's result  pass")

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
