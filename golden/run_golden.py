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


def counted_holes_volume(n):
    """A 120 x 20 plate (n * 2) mm thick with a row of n through holes of 4 mm, 20 mm apart."""
    t = n * 2.0
    return 120.0 * 20.0 * t - n * math.pi * 2.0 ** 2 * t


def case_counted_holes():
    """A unitless parameter (a count) drives a pattern and, through an expression, a length."""
    W, H, N = 120.0, 20.0, 3
    T = N * 2.0
    doc = design("CountedHoles", [
        {"name": "n", "expression": "3", "unit": "", "value": 3.0, "comment": ""},
        {"name": "thk", "expression": "( n * 2 ) * 1 mm", "unit": "mm", "value": T / 10,
         "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "thk", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}]},
        # Drilled up from the bottom face, so its position stays on the part when thk changes.
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [10.0, 10.0, 0.0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, 1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "4 mm",
                              "value": 0.4, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "30 mm", "value": 3.0,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}},
        {"index": 3, "name": "Pattern1", "entity": "RectangularPatternFeature", "suppressed": False,
         "x": {"props": {
             "type": "RectangularPatternFeature", "name": "Pattern1",
             "directionOne": {"_": "vector", "v": [1.0, 0.0, 0.0]},
             "quantityOne": {"_": "parameter", "name": "d6", "expression": "n", "value": 3.0,
                             "unit": ""},
             "distanceOne": {"_": "parameter", "name": "d7", "expression": "20 mm",
                             "value": 2.0, "unit": "mm"},
             "quantityTwo": {"_": "parameter", "name": "d8", "expression": "1", "value": 1.0,
                             "unit": ""},
             "patternDistanceType": 1,
             "isSymmetricInDirectionOne": False, "isSymmetricInDirectionTwo": False},
             "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                          "items": [{"_": "object", "type": "HoleFeature",
                                                     "name": "Hole1"}]}}}}])
    return doc, counted_holes_volume(N), 4


def named_dimension_volume(w):
    """A 40 x 20 x 10 block, and beside it a w x 30 x 5 plate with a 4 mm hole."""
    return 40.0 * 20.0 * 10.0 + (w * 30.0 - math.pi * 2.0 ** 2) * 5.0


def case_named_dimension():
    """A sketch dimension keeps Fusion's name ("d1"), also when a feature before the sketch
    would take that name in SolidCraft, so a change of d1 reaches the sketch."""
    sk = sketch_rect(20.0, 30.0, name="Sketch2")
    # Fusion's records: curves with their tokens and their end points' tokens, the sketch
    # origin as a point of its own, constraints and dimensions by those tokens.
    corners = ["p0", "p1", "p2", "p3"]
    for i, c in enumerate(sk["curves"]):
        c["token"] = "line%d" % i
        c["point_tokens"] = {"start": corners[i], "end": corners[(i + 1) % 4]}
    sk["points"] = [{"at": [0.0, 0.0], "construction": False, "token": "origin"}] + [
        {"at": c["start"], "construction": False, "token": corners[i]}
        for i, c in enumerate(sk["curves"])]
    # a construction spline drawn before the circle: its points must not get in the way of the
    # circle's own
    sk["curves"].append({"type": "fitted_spline", "construction": True, "token": "spline0",
                         "points": [[2.0, 2.0], [6.0, 4.0], [12.0, 3.0]]})
    # a hole of 4 mm in the plate, its diameter dimensioned too
    sk["curves"].append({"type": "circle", "construction": False, "center": [10.0, 22.0],
                         "radius_mm": 2.0, "token": "circle0",
                         "point_tokens": {"center": "pc"}})
    sk["points"].append({"at": [10.0, 22.0], "construction": False, "token": "pc"})
    sk["constraints"] = [
        {"type": "coincident", "refs": ["origin", "p0"]},
        {"type": "horizontal", "refs": ["line0"]}, {"type": "vertical", "refs": ["line1"]},
        {"type": "horizontal", "refs": ["line2"]}, {"type": "vertical", "refs": ["line3"]}]
    sk["dimensions"] = [
        {"type": "linear", "name": "d1", "expression": "20 mm", "value_mm": 20.0,
         "refs": ["p0", "p1"]},
        # between the two long sides, as Fusion records a distance between parallel lines
        {"type": "linear", "name": "d2", "expression": "30 mm", "value_mm": 30.0,
         "refs": ["line0", "line2"]},
        {"type": "diameter", "name": "d3", "expression": "4 mm", "value_mm": 4.0,
         "refs": ["circle0"]}]
    doc = design("NamedDimension", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [10.0, 15.0],
                       "area_mm2": 600.0 - math.pi * 4.0}]}])
    return doc, named_dimension_volume(20.0), 4


def hole_on_face_volume(t):
    """A 60 x 40 plate t mm thick with a 6 mm hole drilled from its top face."""
    return 60.0 * 40.0 * t - math.pi * 3.0 ** 2 * t


def case_hole_follows_face():
    """A hole drilled into the top face stays on it when the plate gets thicker."""
    W, H, T = 60.0, 40.0, 5.0
    plate = {"name": "Body1", "solid": True, "visible": True, "faces": 6,
             "bbox_mm": [[0.0, 0.0, 0.0], [W, H, T]], "volume_mm3": W * H * T}
    drilled = dict(plate, faces=7, volume_mm3=hole_on_face_volume(T))
    doc = design("HoleFollowsFace", [
        {"name": "thk", "expression": "5 mm", "unit": "mm", "value": 0.5, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "thk", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [drilled],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [20.0, 20.0, T]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "6 mm",
                              "value": 0.6, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "30 mm", "value": 3.0,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}}])
    return doc, hole_on_face_volume(T), 3



def case_sketch_after_face_extrude():
    """An extrude of a face (Press Pull) makes a sketch of its own in SolidCraft; a sketch drawn
    after it must still be the one the next extrude takes its profiles from."""
    two = sketch_rect(10.0, 10.0, name="Sketch2", x0=50.0)
    two["curves"] += sketch_rect(20.0, 20.0, x0=70.0)["curves"]
    two["profile_count"] = 2
    doc = design("SketchAfterFaceExtrude", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}]},
        {"index": 2, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "0",
         "profile_count": 1, "profile_faces": [{"point": [20.0, 10.0, 10.0]}]},
        {"index": 3, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": two},
        {"index": 4, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [80.0, 10.0], "area_mm2": 400.0}]}])
    return doc, 40.0 * 20.0 * 15.0 + 20.0 * 20.0 * 5.0, 5


def case_join_apart_piece():
    """A pin that touches nothing is joined into the second of two plates: Fusion keeps it in that
    body as a separate lump. Unless the plate is named as the target, SolidCraft puts it elsewhere."""
    import math
    pin = math.pi * 3.0 ** 2 * 5.0

    def plate(name, x0):
        return {"name": name, "solid": True, "visible": True, "faces": 6,
                "bbox_mm": [[x0, 0.0, 0.0], [x0 + 40.0, 20.0, 10.0]], "volume_mm3": 8000.0}
    one, two = plate("Body1", 0.0), plate("Body2", 100.0)
    two_pin = dict(two, faces=9, volume_mm3=8000.0 + pin,
                   bbox_mm=[[100.0, 0.0, 0.0], [140.0, 53.0, 10.0]])
    wall = {"surface": {"type": "Cylinder", "origin": [120.0, 50.0, 0.0], "axis": [0.0, 0.0, 1.0],
                        "radius_mm": 3.0},
            "point": [123.0, 50.0, 2.5], "area_mm2": 2 * math.pi * 3.0 * 5.0, "body": "Body2",
            "bbox_mm": [[117.0, 47.0, 0.0], [123.0, 53.0, 5.0]]}
    caps = [{"surface": {"type": "Plane", "origin": [120.0, 50.0, z], "normal": [0.0, 0.0, n]},
             "point": [120.0, 50.0, z], "area_mm2": math.pi * 9.0, "body": "Body2"}
            for z, n in ((0.0, -1.0), (5.0, 1.0))]
    doc = design("JoinApartPiece", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0, name="Sketch2", x0=100.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [120.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one, two]},
        {"index": 4, "name": "CylinderPrimitive1", "entity": "CylinderFeature", "suppressed": False,
         "bodies_after": [one, two_pin],
         "x": {"props": {"type": "CylinderFeature", "name": "CylinderPrimitive1"},
               "face_count": 3, "faces": [wall] + caps}}])
    return doc, 16000.0 + pin, 5

def case_marker_after_suppressed():
    """Saved with the timeline marker rolled back past a suppressed step: the rebuild's marker
    must stand at the same step, so the block added after the marker is not in the result."""
    def block(vol, top):
        return [{"name": "Body1", "solid": True, "visible": True, "faces": 6,
                 "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 20.0, top]], "volume_mm3": vol}]
    doc = design("MarkerAfterSuppressed", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": block(8000.0, 10.0)},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": True,
         "radius": {"expression": "2 mm", "value_mm": 2.0}, "edge_count": 1,
         "edge_points": [[0.0, 0.0, 5.0]], "bodies_after": block(8000.0, 10.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "0",
         "profile_count": 1, "profile_faces": [{"point": [20.0, 10.0, 10.0]}],
         "bodies_after": block(12000.0, 15.0)}])
    doc["marker_position"], doc["timeline_count"] = 3, 4
    doc["final_bodies"] = block(8000.0, 10.0)
    return doc, 8000.0, 3


def case_step_takes_body_away():
    """A step with no recipe that only takes a body away (a Delete Face of all its faces): Fusion
    says it changed no body, but the body is gone after it. The rebuild must lose it too, or every
    later step is compared with a body too many."""
    def block(name, x0, top=10.0):
        return {"name": name, "solid": True, "visible": True, "faces": 6,
                "bbox_mm": [[x0, 0.0, 0.0], [x0 + 40.0, 20.0, top]],
                "volume_mm3": 800.0 * top}
    one, two = block("Body1", 0.0), block("Body2", 100.0)
    doc = design("StepTakesBodyAway", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0, name="Sketch2", x0=100.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [120.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one, two]},
        {"index": 4, "name": "DeleteFace1", "entity": "DeleteFaceFeature", "suppressed": False,
         "state_step": {"frozen": True, "unchanged": True}, "bodies_after": [one]},
        {"index": 5, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "0",
         "profile_count": 1, "profile_faces": [{"point": [20.0, 10.0, 10.0]}],
         "bodies_after": [block("Body1", 0.0, 15.0)]}])
    return doc, 12000.0, 5

def box_step(index, name, lo, hi, bodies_after, body="Body1"):
    """A box primitive with all six faces, as the extractor records it."""
    faces = []
    for k in range(3):
        for end, sign in ((lo, -1.0), (hi, 1.0)):
            n = [0.0, 0.0, 0.0]
            n[k] = sign
            o = [(lo[i] + hi[i]) / 2 for i in range(3)]
            o[k] = end[k]
            bb = [list(lo), list(hi)]
            bb[0][k] = bb[1][k] = end[k]
            a, b = [i for i in range(3) if i != k]
            faces.append({"surface": {"type": "Plane", "origin": o, "normal": n}, "point": o,
                          "area_mm2": (hi[a] - lo[a]) * (hi[b] - lo[b]), "body": body,
                          "bbox_mm": bb})
    return {"index": index, "name": name, "entity": "BoxFeature", "suppressed": False,
            "bodies_after": bodies_after,
            "x": {"props": {"type": "BoxFeature", "name": name}, "face_count": 6, "faces": faces}}


def cyl_wall(c, r, z0, z1, body):
    return {"surface": {"type": "Cylinder", "origin": [c[0], c[1], (z0 + z1) / 2],
                        "axis": [0.0, 0.0, 1.0], "radius_mm": r},
            "point": [c[0] + r, c[1], (z0 + z1) / 2], "area_mm2": 2 * math.pi * r * (z1 - z0),
            "body": body, "bbox_mm": [[c[0] - r, c[1] - r, z0], [c[0] + r, c[1] + r, z1]]}


def cyl_step(index, name, faces, bodies_after):
    return {"index": index, "name": name, "entity": "CylinderFeature", "suppressed": False,
            "bodies_after": bodies_after,
            "x": {"props": {"type": "CylinderFeature", "name": name},
                  "face_count": len(faces), "faces": faces}}


def solid(name, lo, hi, volume, faces=6):
    return {"name": name, "solid": True, "visible": True, "faces": faces,
            "bbox_mm": [list(lo), list(hi)], "volume_mm3": volume}


def case_cut_through_two_plates():
    """A cylinder cut through two plates (two bodies) with a gap between them leaves a wall piece
    in each and no cap: the cylinder is the one that holds both pieces."""
    r, c = 3.0, (20.0, 10.0)
    one = solid("Body1", (0, 0, 0), (40, 20, 5), 4000.0)
    two = solid("Body2", (0, 0, 8), (40, 20, 12), 3200.0)
    hole = math.pi * r * r
    one_cut, two_cut = dict(one, faces=7, volume_mm3=4000.0 - hole * 5), \
        dict(two, faces=7, volume_mm3=3200.0 - hole * 4)
    doc = design("CutThroughTwoPlates", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 5.0), [one]),
        box_step(1, "Box2", (0.0, 0.0, 8.0), (40.0, 20.0, 12.0), [one, two], body="Body2"),
        cyl_step(2, "CylinderPrimitive1",
                 [cyl_wall(c, r, 0.0, 5.0, "Body1"), cyl_wall(c, r, 8.0, 12.0, "Body2")],
                 [one_cut, two_cut])])
    return doc, 7200.0 - hole * 9, 3


def case_boss_on_drilled_plate():
    """A boss joined over a drilled hole. Fusion lists the plate's far face among the boss's faces
    (it was merged into); the boss ends at the plate, it does not fill the hole."""
    c = (20.0, 10.0)
    plate = solid("Body1", (0, 0, 0), (40, 20, 5), 4000.0)
    drilled = dict(plate, faces=7, volume_mm3=4000.0 - math.pi * 5)
    boss = math.pi * 3.6 ** 2 * 3
    bossed = dict(drilled, faces=10, volume_mm3=drilled["volume_mm3"] + boss,
                  bbox_mm=[[0, 0, 0], [40, 20, 8]])
    cap = {"surface": {"type": "Plane", "origin": [c[0], c[1], 8.0], "normal": [0.0, 0.0, 1.0]},
           "point": [c[0], c[1], 8.0], "area_mm2": math.pi * 3.6 ** 2, "body": "Body1",
           "bbox_mm": [[c[0] - 3.6, c[1] - 3.6, 8.0], [c[0] + 3.6, c[1] + 3.6, 8.0]]}
    floor = {"surface": {"type": "Plane", "origin": [20.0, 10.0, 0.0], "normal": [0.0, 0.0, -1.0]},
             "point": [5.0, 5.0, 0.0], "area_mm2": 800.0 - math.pi, "body": "Body1",
             "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 20.0, 0.0]]}
    doc = design("BossOnDrilledPlate", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 5.0), [plate]),
        cyl_step(1, "CylinderPrimitive1", [cyl_wall(c, 1.0, 0.0, 5.0, "Body1")], [drilled]),
        cyl_step(2, "CylinderPrimitive2", [cyl_wall(c, 3.6, 5.0, 8.0, "Body1"), cap, floor],
                 [bossed])])
    return doc, bossed["volume_mm3"], 3


def plane_face(k, at, bb, body="Body1"):
    n = [0.0, 0.0, 0.0]
    n[k] = 1.0
    o = [(bb[0][i] + bb[1][i]) / 2 for i in range(3)]
    o[k] = at
    a, b = [i for i in range(3) if i != k]
    return {"surface": {"type": "Plane", "origin": o, "normal": n}, "point": o, "body": body,
            "area_mm2": (bb[1][a] - bb[0][a]) * (bb[1][b] - bb[0][b]), "bbox_mm": bb}


def case_block_and_slot():
    """A block joined onto a plate keeps only the faces outside it, three of them merged with the
    plate's sides; a slot cut across the block keeps only its floor and walls."""
    plate = solid("Body1", (0, 0, 0), (40, 20, 5), 4000.0)
    block = dict(plate, faces=10, volume_mm3=6000.0, bbox_mm=[[0, 0, 0], [40, 20, 15]])
    slot = dict(block, faces=13, volume_mm3=6000.0 - 120.0)
    step1 = box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 5.0), [plate])
    joined = [plane_face(0, 0.0, [[0, 0, 0], [0, 20, 15]]),
              plane_face(0, 10.0, [[10, 0, 5], [10, 20, 15]]),
              plane_face(1, 0.0, [[0, 0, 0], [40, 0, 15]]),
              plane_face(1, 20.0, [[0, 20, 0], [40, 20, 15]]),
              plane_face(2, 15.0, [[0, 0, 15], [10, 20, 15]])]
    cut = [plane_face(2, 12.0, [[0, 8, 12], [10, 12, 12]]),
           plane_face(1, 8.0, [[0, 8, 12], [10, 8, 15]]),
           plane_face(1, 12.0, [[0, 12, 12], [10, 12, 15]])]
    doc = design("BlockAndSlot", [], [
        step1,
        {"index": 1, "name": "Box2", "entity": "BoxFeature", "suppressed": False,
         "bodies_after": [block],
         "x": {"props": {"type": "BoxFeature", "name": "Box2"}, "face_count": 5, "faces": joined}},
        {"index": 2, "name": "Box3", "entity": "BoxFeature", "suppressed": False,
         "bodies_after": [slot],
         "x": {"props": {"type": "BoxFeature", "name": "Box3"}, "face_count": 3, "faces": cut}}])
    return doc, 5880.0, 3


def case_torus_ring():
    """A torus primitive: its one face gives centre, axis and both radii."""
    R, r = 30.0, 5.0
    vol = 2 * math.pi ** 2 * R * r * r
    ring = solid("Body1", (-35, -35, 5), (35, 35, 15), vol, faces=1)
    face = {"surface": {"type": "Torus", "origin": [0.0, 0.0, 10.0], "axis": [0.0, 0.0, 1.0],
                        "major_radius_mm": R, "minor_radius_mm": r},
            "point": [35.0, 0.0, 10.0], "area_mm2": 4 * math.pi ** 2 * R * r, "body": "Body1",
            "bbox_mm": [[-35.0, -35.0, 5.0], [35.0, 35.0, 15.0]]}
    doc = design("TorusRing", [], [
        {"index": 0, "name": "TorusPrimitive1", "entity": "TorusFeature", "suppressed": False,
         "bodies_after": [ring],
         "x": {"props": {"type": "TorusFeature", "name": "TorusPrimitive1"},
               "face_count": 1, "faces": [face]}}])
    return doc, vol, 1

def case_offset_faces_two_bodies():
    """One Press Pull moves a face of each of two plates. SolidCraft's offset takes the faces of
    one body per command: the faces are offset per body, each naming its body."""
    def plate(name, x0, y0=0.0):
        return {"name": name, "solid": True, "visible": True, "faces": 6,
                "bbox_mm": [[x0, y0, 0.0], [x0 + 40.0, 20.0, 10.0]],
                "volume_mm3": 40.0 * (20.0 - y0) * 10.0}

    def front(body, x0, y):
        return {"surface": {"type": "Plane", "origin": [x0, y, 0.0], "normal": [0.0, 1.0, 0.0]},
                "point": [x0 + 20.0, y, 5.0], "area_mm2": 400.0, "body": body,
                "bbox_mm": [[x0, y, 0.0], [x0 + 40.0, y, 10.0]]}
    one, two = plate("Body1", 0.0), plate("Body2", 60.0)
    doc = design("OffsetFacesTwoBodies", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0, name="Sketch2", x0=60.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [80.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one, two]},
        {"index": 4, "name": "OffsetFaces1", "entity": "OffsetFacesFeature", "suppressed": False,
         "distance": {"expression": "-2 mm", "value_mm": -2.0},
         "bodies_after": [plate("Body1", 0.0, 2.0), plate("Body2", 60.0, 2.0)],
         "x": {"props": {"type": "OffsetFacesFeature", "name": "OffsetFaces1"},
               "face_count": 2, "faces": [front("Body1", 0.0, 2.0), front("Body2", 60.0, 2.0)],
               "inputs": {"inputFaces": {"_": "list", "type": "BRepFaceVector", "count": 2, "items": [
                   {"_": "face", "face": front("Body1", 0.0, 0.0)},
                   {"_": "face", "face": front("Body2", 60.0, 0.0)}]}}}}])
    return doc, 2 * 40.0 * 18.0 * 10.0, 5


def press_pull_through_hole_volume():
    """A 20 mm cube with a 4 mm hole 10 mm deep along x, its axis 16 mm up, the top pushed down
    to 14.5 mm: the top runs through the hole and leaves a groove (a circular segment)."""
    r, h = 2.0, 16.0 - 14.5
    segment = r * r * math.acos(h / r) - h * math.sqrt(r * r - h * h)
    return 20.0 * 20.0 * 14.5 - segment * 10.0


def case_press_pull_through_hole():
    """The top of a cube is pushed down through a cross hole. SolidCraft refuses the offset of
    the face and its move ("its offset's loops cross"); the same push as a cut extrude of the
    face builds, and changes the volume by what Fusion's offset did."""
    cube = {"name": "Body1", "solid": True, "visible": True,
            "bbox_mm": [[0.0, 0.0, 0.0], [20.0, 20.0, 20.0]]}
    drilled = dict(cube, volume_mm3=8000.0 - math.pi * 4.0 * 10.0)
    pushed = dict(cube, volume_mm3=press_pull_through_hole_volume(),
                  bbox_mm=[[0.0, 0.0, 0.0], [20.0, 20.0, 14.5]])

    def top(z):
        return {"surface": {"type": "Plane", "origin": [10.0, 10.0, z], "normal": [0.0, 0.0, 1.0]},
                "point": [2.0, 2.0, z], "area_mm2": 400.0, "body": "Body1",
                "bbox_mm": [[0.0, 0.0, z], [20.0, 20.0, z]]}
    doc = design("PressPullThroughHole", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": 20.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [10.0, 10.0], "area_mm2": 400.0}],
         "bodies_after": [dict(cube, volume_mm3=8000.0)]},
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [drilled],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [0.0, 10.0, 16.0]},
             "direction": {"_": "vector", "v": [1.0, 0.0, 0.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "4 mm",
                              "value": 0.4, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "10 mm", "value": 1.0,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}},
        {"index": 3, "name": "OffsetFaces1", "entity": "OffsetFacesFeature", "suppressed": False,
         "distance": {"expression": "-5.5 mm", "value_mm": -5.5},
         "bodies_after": [pushed],
         "x": {"props": {"type": "OffsetFacesFeature", "name": "OffsetFaces1"},
               "face_count": 1, "faces": [top(14.5)],
               "inputs": {"inputFaces": {"_": "list", "type": "BRepFaceVector", "count": 1,
                                         "items": [{"_": "face", "face": top(20.0)}]}}}}])
    return doc, press_pull_through_hole_volume(), 4


def case_moved_occurrence():
    """A plate with a hole, made in a component whose occurrence is turned 90 degrees about Z and
    moved to (100, 50, 20). Fusion records the sketch, the plate's own body and the hole's position
    in the component's coordinates and the bodies after each step where they stand in the design;
    the rebuild must build them there."""
    hole = math.pi * 3.0 ** 2 * 5.0

    def local(vol, faces):
        return {"name": "Body1", "component": "Bracket", "solid": True, "visible": True,
                "faces": faces, "volume_mm3": vol, "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 20.0, 10.0]],
                "center_of_mass": [20.0, 10.0, 5.0], "pick": [30.0, 15.0, 10.0]}

    def world(vol, faces):
        # local (x, y, z) -> (100 - y, 50 + x, 20 + z)
        return dict(local(vol, faces), bbox_mm=[[80.0, 50.0, 20.0], [100.0, 90.0, 30.0]],
                    center_of_mass=[90.0, 70.0, 25.0], pick=[85.0, 80.0, 30.0])
    sk = sketch_rect(40.0, 20.0)
    sk["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design("MovedOccurrence", [], [
        {"index": 0, "name": "Bracket:1", "entity": "Occurrence", "component": "Bracket",
         "full_path": "Bracket:1", "bodies": 0, "bodies_after": [],
         "transform": [0.0, -1.0, 0.0, 10.0, 1.0, 0.0, 0.0, 5.0, 0.0, 0.0, 1.0, 2.0,
                       0.0, 0.0, 0.0, 1.0]},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Bracket", "sketch": sk, "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Bracket",
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0,
                       "centroid_model": [20.0, 10.0, 0.0]}],
         "bodies_after": [world(8000.0, 6)],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"},
               "body_count": 1, "bodies": [local(8000.0, 6)]}},
        {"index": 3, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "parent_component": "Bracket", "bodies_after": [world(8000.0 - hole, 8)],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [10.0, 10.0, 10.0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "6 mm",
                              "value": 0.6, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "5 mm", "value": 0.5,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}}])
    doc["components"] = [{"name": "MovedOccurrence"}, {"name": "Bracket"}]
    return doc, 8000.0 - hole, 4


def case_captured_position():
    """A block made in a component, whose occurrence is then dragged 15 mm up and 30 mm along X
    and the position captured (a Snapshot step). A hole drilled after that is recorded in the
    component's coordinates; the occurrence's recorded transform is where it ended up."""
    hole = math.pi * 2.5 ** 2 * 4.0

    def body(dx, dz, vol, faces):
        return {"name": "Body1", "component": "Block", "solid": True, "visible": True,
                "faces": faces, "volume_mm3": vol,
                "bbox_mm": [[dx, 0.0, dz], [dx + 30.0, 30.0, dz + 12.0]],
                "center_of_mass": [dx + 15.0, 15.0, dz + 6.0], "pick": [dx + 15.0, 15.0, dz + 12.0]}
    sk = sketch_rect(30.0, 30.0)
    sk["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design("CapturedPosition", [], [
        {"index": 0, "name": "Block:1", "entity": "Occurrence", "component": "Block",
         "full_path": "Block:1", "bodies": 0, "bodies_after": [],
         "transform": [1.0, 0.0, 0.0, 3.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.5,
                       0.0, 0.0, 0.0, 1.0]},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Block", "sketch": sk, "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Block",
         "distance": {"expression": "12 mm", "value_mm": 12.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [15.0, 15.0], "area_mm2": 900.0,
                       "centroid_model": [15.0, 15.0, 0.0]}],
         "bodies_after": [body(0.0, 0.0, 10800.0, 6)],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"},
               "body_count": 1, "bodies": [body(0.0, 0.0, 10800.0, 6)]}},
        {"index": 3, "name": "Position1", "entity": "Snapshot", "suppressed": False,
         "bodies_after": [body(30.0, 15.0, 10800.0, 6)],
         "x": {"props": {"type": "Snapshot", "name": "Position1"}}},
        {"index": 4, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "parent_component": "Block", "bodies_after": [body(30.0, 15.0, 10800.0 - hole, 8)],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [10.0, 20.0, 12.0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "5 mm",
                              "value": 0.5, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "4 mm", "value": 0.4,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}}])
    doc["components"] = [{"name": "CapturedPosition"}, {"name": "Block"}]
    return doc, 10800.0 - hole, 5



def case_two_rectangle_loft():
    """A loft from a 40 x 30 rectangle on XY to a 20 x 10 one 25 mm above it, on a plane given by
    its frame. Two sections loft ruled, so the solid is a prismoid: h/6 (A1 + 4 Am + A2)."""
    h = 25.0
    top = sketch_rect(20.0, 10.0, name="Sketch2", x0=10.0, y0=10.0)
    top["plane"] = {"name": "Plane1", "kind": "ConstructionPlane"}
    top["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, h / 10.0,
                        0.0, 0.0, 0.0, 1.0]

    def section(i, sketch, area, c):
        return {"_": "object", "type": "LoftSection", "index": i,
                "endCondition": {"_": "object", "type": "LoftFreeEndCondition"},
                "entity": {"_": "profile", "sketch": sketch, "area_mm2": area, "centroid_raw": c}}
    vol = h / 6.0 * (1200.0 + 4.0 * 30.0 * 20.0 + 200.0)
    after = [{"name": "Body1", "solid": True, "volume_mm3": vol,
              "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 30.0, h]]}]
    doc = design("TwoRectangleLoft", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 30.0), "bodies_after": []},
        {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": top, "bodies_after": []},
        {"index": 2, "name": "Loft1", "entity": "LoftFeature", "suppressed": False,
         "operation": 3, "bodies_after": after,
         "x": {"props": {"type": "LoftFeature", "name": "Loft1", "isSolid": True,
                         "isClosed": False,
                         "centerLineOrRails": {"_": "list", "count": 0, "items": []}},
               "body_count": 1,
               "inputs": {"loftSections": {"_": "list", "type": "LoftSections", "count": 2, "items": [
                   section(0, "Sketch1", 1200.0, [20.0, 15.0, 0.0]),
                   section(1, "Sketch2", 200.0, [20.0, 15.0, 0.0])]}}}}])
    return doc, vol, 3


def case_sketch_leftovers():
    """An empty sketch (its origin point and nothing else) and a sketch that holds, beside its
    rectangle, a line whose two ends lie together, as Fusion keeps them. The empty sketch is
    drawn empty; the line is left out, and the rectangle is extruded 10 mm."""
    W, H, T = 30.0, 20.0, 10.0
    empty = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
             "curves": [], "points": [{"token": "o1", "at": [0.0, 0.0]}],
             "constraints": [], "dimensions": [], "profile_count": 0}
    sk = sketch_rect(W, H, name="Sketch2")
    sk["curves"].append({"type": "line", "construction": False, "start": [0.0, 0.0],
                         "end": [0.0, 0.0]})
    doc = design("SketchLeftovers", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": empty},
        {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [W / 2, H / 2], "area_mm2": W * H}]}])
    return doc, W * H * T, 3


def case_closed_shell():
    """A 30 x 20 x 10 block hollowed closed (no face opened) with 2 mm walls. Fusion records the
    faces the shell made, all of them walls of the sealed void inside, and names the body it
    hollowed as its input."""
    W, H, T, TH = 30.0, 20.0, 10.0, 2.0
    vol = W * H * T - (W - 2 * TH) * (H - 2 * TH) * (T - 2 * TH)
    box = [[0.0, 0.0, 0.0], [W, H, T]]

    def body(v, faces):
        return {"name": "Body1", "solid": True, "visible": True, "volume_mm3": v,
                "faces": faces, "bbox_mm": box}
    inner = [[TH, H / 2, T / 2], [W - TH, H / 2, T / 2], [W / 2, TH, T / 2],
             [W / 2, H - TH, T / 2], [W / 2, H / 2, TH], [W / 2, H / 2, T - TH]]
    doc = design("ClosedShell", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [body(W * H * T, 6)]},
        {"index": 2, "name": "Shell1", "entity": "ShellFeature", "suppressed": False,
         "thickness": {"expression": "2 mm", "value_mm": TH},
         "face_count": 6, "face_points": inner, "face_pick_source": "faces",
         "bodies_after": [body(vol, 12)],
         "x": {"props": {"type": "ShellFeature", "name": "Shell1", "isTangentChain": True},
               "body_count": 1, "bodies": [body(vol, 12)], "face_count": 6,
               "faces": [{"surface": {"type": "Plane"}, "point": q, "body": "Body1"} for q in inner],
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "body", "body": body(W * H * T, 6)}]}}}}])
    return doc, vol, 3


def iso_thread_volume(L, P=1.75, d=11.8335, d2=10.754, r0=6.0):
    """A 2 r0 shaft L long with a modelled external ISO metric thread over its whole length: the
    shaft is first turned to the class's middle major diameter d, then the groove of the basic
    profile (60 degree flanks, crest flat P/8 at d, root flat P/4) is cut, its pitch diameter at
    the class's middle d2. At radius r the groove takes 1/2 + 2 (r - d2/2) tan 30 / P of the length."""
    t = math.tan(math.radians(30.0))
    big, mid = d / 2.0, d2 / 2.0
    root = mid - 0.25 * P / (2.0 * t)
    n, groove = 4000, 0.0
    for i in range(n):
        r = root + (big - root) * (i + 0.5) / n
        groove += 2.0 * math.pi * r * (0.5 + 2.0 * (r - mid) * t / P) * (big - root) / n
    return math.pi * big * big * L - groove * L


def case_modelled_thread():
    """A 12 mm shaft 20 mm long with a modelled M12x1.75 6g thread over its whole length. Fusion
    records the faces the thread made (its root cylinder and two flanks); the shaft's own face
    is the cylinder the extrude made before it."""
    L, R = 20.0, 6.0
    big = 11.8335 / 2.0
    vol = iso_thread_volume(L)
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": R}],
          "constraints": [], "dimensions": [], "profile_count": 1}

    def body(v, r, faces):
        return {"name": "Body1", "solid": True, "visible": True, "volume_mm3": v, "faces": faces,
                "bbox_mm": [[-r, -r, 0.0], [r, r, L]]}
    shaft = body(math.pi * R * R * L, R, 3)
    after = body(vol, big, 6)
    flank = {"surface": {"type": "NurbsSurface"}, "point": [big, 0.0, 1.0], "body": "Body1",
             "bbox_mm": [[-big, -big, 0.0], [big, big, L]]}
    doc = design("ModelledThread", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk,
         "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": L}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [0.0, 0.0], "area_mm2": math.pi * R * R}],
         "bodies_after": [shaft],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"}, "body_count": 1,
               "bodies": [shaft], "face_count": 1, "faces": [
                   {"surface": {"type": "Cylinder", "origin": [0.0, 0.0, 0.0],
                                "axis": [0.0, 0.0, 1.0], "radius_mm": R},
                    "point": [R, 0.0, L / 2], "body": "Body1",
                    "bbox_mm": [[-R, -R, 0.0], [R, R, L]]}]}},
        {"index": 2, "name": "Thread1", "entity": "ThreadFeature", "suppressed": False,
         "bodies_after": [after],
         "x": {"props": {"type": "ThreadFeature", "name": "Thread1", "isFullLength": True,
                         "isModeled": True, "isRightHanded": True,
                         "threadInfo": {"_": "object", "type": "ThreadInfo", "isInternal": False,
                                        "isTapered": False, "threadClass": "6g",
                                        "threadDesignation": "M12x1.75",
                                        "threadType": "ISO Metric profile"}},
               "body_count": 1, "bodies": [after], "face_count": 3, "faces": [
                   flank,
                   {"surface": {"type": "Cylinder", "origin": [0.0, 0.0, -3.2],
                                "axis": [0.0, 0.0, 1.0], "radius_mm": 4.91825},
                    "point": [4.91825, 0.0, 2.0], "body": "Body1",
                    "bbox_mm": [[-4.91825, -4.91825, 0.0], [4.91825, 4.91825, L]]},
                   flank]}}])
    return doc, vol, 3


def case_pattern_left_out():
    """A 100 x 20 x 10 plate with a 4 x 10 slot cut 3 mm into its underside at its middle, and a
    pattern of that cut: symmetric, 5 over 40 mm, so slots at 10, 30, 50, 70 and 90 mm. The
    copy at 90 mm is switched off in Fusion, which the timeline does not list: the faces the
    pattern made show which copies are there."""
    W, H, T = 100.0, 20.0, 10.0
    slot = 4.0 * 10.0 * 3.0

    def body(v, faces):
        return {"name": "Body1", "solid": True, "visible": True, "volume_mm3": v,
                "faces": faces, "bbox_mm": [[0.0, 0.0, 0.0], [W, H, T]]}

    def walls(dx):
        return [{"surface": {"type": "Plane"}, "point": [q[0] + dx, q[1], q[2]], "body": "Body1"}
                for q in ([48.0, 10.0, 1.5], [52.0, 10.0, 1.5], [50.0, 5.0, 1.5],
                          [50.0, 15.0, 1.5], [50.0, 10.0, 3.0])]
    copies = [f for dx in (20.0, -20.0, -40.0) for f in walls(dx)]
    doc = design("PatternLeftOut", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [body(W * H * T, 6)]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(4.0, 10.0, name="Sketch2", x0=48.0, y0=5.0),
         "bodies_after": [body(W * H * T, 6)]},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "3 mm", "value_mm": 3.0}, "operation": "1",
         "profiles": [{"sketch": "Sketch2", "point": [50.0, 10.0], "area_mm2": 40.0}],
         "bodies_after": [body(W * H * T - slot, 11)],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude2"}, "body_count": 1,
               "face_count": 5, "faces": walls(0.0)}},
        {"index": 4, "name": "R-Pattern1", "entity": "RectangularPatternFeature",
         "suppressed": False, "bodies_after": [body(W * H * T - 4 * slot, 26)],
         "x": {"props": {"type": "RectangularPatternFeature", "name": "R-Pattern1",
                         "directionOne": {"_": "vector", "v": [1.0, 0.0, 0.0]},
                         "directionTwo": {"_": "vector", "v": [0.0, 1.0, 0.0]},
                         "distanceOne": {"_": "parameter", "expression": "40 mm", "value": 4.0},
                         "distanceTwo": {"_": "parameter", "expression": "0 mm", "value": 0.0},
                         "quantityOne": {"_": "parameter", "expression": "5", "value": 5.0},
                         "quantityTwo": {"_": "parameter", "expression": "1", "value": 1.0},
                         "isSymmetricInDirectionOne": True, "isSymmetricInDirectionTwo": False,
                         "patternDistanceType": 0,
                         "suppressedElementsIds": {"_": "object", "type": "tuple"}},
               "body_count": 1, "face_count": len(copies), "faces": copies,
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "object", "type": "ExtrudeFeature",
                                                       "name": "Extrude2"}]}}}}])
    return doc, W * H * T - 4 * slot, 5


def case_hollow_pipe():
    """A tube 6 mm across with 1 mm walls along a 30 mm line and a quarter arc of 20 mm radius
    after it, drawn in one sketch: the cross-section times the path's length (Pappus)."""
    L, R = 30.0, 20.0
    vol = math.pi * (3.0 ** 2 - 2.0 ** 2) * (L + math.pi * R / 2.0)
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "line", "construction": False, "token": "t1",
                      "start": [0.0, 0.0], "end": [L, 0.0]},
                     {"type": "arc", "construction": False, "token": "t2", "center": [L, R],
                      "start": [L, 0.0], "end": [L + R, R], "radius_mm": R}],
          "constraints": [], "dimensions": [], "profile_count": 0}

    def piece(tok, kind):
        return {"_": "object", "type": "PathEntity",
                "entity": {"_": "sketch_entity", "type": kind, "token": tok, "sketch": "Sketch1"}}
    after = [{"name": "Body1", "solid": True, "visible": True, "volume_mm3": vol,
              "bbox_mm": [[0.0, -3.0, -3.0], [L + R + 3.0, R, 3.0]]}]
    doc = design("HollowPipe", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk,
         "bodies_after": []},
        {"index": 1, "name": "Pipe1", "entity": "PipeFeature", "suppressed": False,
         "operation": 3, "bodies_after": after,
         "x": {"props": {"type": "PipeFeature", "name": "Pipe1", "isHollow": True,
                         "sectionType": 0, "operation": 3,
                         "distanceOne": {"_": "parameter", "expression": "1", "value": 1.0},
                         "sectionSize": {"_": "parameter", "expression": "6 mm", "value": 0.6},
                         "sectionThickness": {"_": "parameter", "expression": "1 mm",
                                              "value": 0.1}},
               "body_count": 1,
               "inputs": {"path": {"_": "list", "type": "Path", "count": 2,
                                   "items": [piece("t1", "SketchLine"),
                                             piece("t2", "SketchArc")]}}}}])
    return doc, vol, 2


CASES = [case_rounded_plate, case_chamfered_block, case_shelled_box,
         case_parametric_rebuild, case_negative_controls,
         case_constrained_sketch, case_counted_holes, case_named_dimension,
         case_hole_follows_face,
         case_sketch_after_face_extrude, case_join_apart_piece, case_marker_after_suppressed,
         case_step_takes_body_away,
         case_cut_through_two_plates, case_boss_on_drilled_plate, case_block_and_slot,
         case_torus_ring, case_offset_faces_two_bodies, case_press_pull_through_hole,
         case_moved_occurrence, case_captured_position,
         case_sketch_leftovers, case_two_rectangle_loft, case_modelled_thread,
         case_closed_shell, case_pattern_left_out, case_hollow_pipe]

# Parameter changes that the rebuilt part must follow: (case, parameter, new expression, volume).
REBUILDS = [
    ("ParametricPlate", "thk", "20 mm", 50.0 * 25.0 * 20.0),
    ("CountedHoles", "n", "5", counted_holes_volume(5)),
    ("NamedDimension", "d1", "25 mm", named_dimension_volume(25.0)),
    ("HoleFollowsFace", "thk", "8 mm", hole_on_face_volume(8.0)),
]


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
        doc, expected_vol, expected_steps = fn()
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

        # Every step that was checked against Fusion's bodies must match them: a total volume
        # can be right with a piece in the wrong body.
        off = [st.get("index") for st in cov.get("steps") or []
               if (st.get("lockstep") or {}).get("ok") is False]
        if off:
            failures.append((name, "steps {} do not match Fusion's bodies".format(off)))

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
        print("{:<20} {:>14.4f} {:>14.4f} {:>10.2e}  {}".format(
            name, expected_vol, got, drift, "pass" if ok else "FAIL"))

    # The parametric cases must actually rebuild when a parameter changes.
    print("\nparametric rebuild check")
    for name, param, expression, want in REBUILDS:
        sj = os.path.join(HERE, name + ".json")
        bump = os.path.join(HERE, "_bump.json")
        with open(bump, "w", encoding="utf-8") as fh:
            json.dump({"commands": [{"command": "parameters.change",
                                     "params": {"name": param, "expression": expression}}]}, fh)
        out = os.path.join(HERE, "_bumped.json")
        if os.path.exists(out):
            os.remove(out)
        run([CLI, "run", os.path.abspath(sj), "--quiet", "--save", os.path.abspath(out)])
        run([CLI, "run", os.path.abspath(bump), "--in", os.path.abspath(out),
             "--quiet", "--save", os.path.abspath(out)])
        d, err = measure(out)
        if err or not d:
            failures.append((name, "rebuild failed: " + str(err)))
            print("  {} {} -> {}: FAILED: {}".format(name, param, expression, err))
            continue
        got = d["total"]["volume_mm3"]
        ok = abs(got - want) / want <= TOL
        print("  {} {} -> {}: expected {:.1f}, got {:.4f}  {}".format(
            name, param, expression, want, got, "pass" if ok else "FAIL"))
        if not ok:
            failures.append((name, "rebuild gave {} not {}".format(got, want)))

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
