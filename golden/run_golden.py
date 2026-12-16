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


CASES = [case_rounded_plate, case_chamfered_block, case_shelled_box,
         case_parametric_rebuild, case_negative_controls,
         case_constrained_sketch, case_counted_holes, case_named_dimension,
         case_hole_follows_face,
         case_sketch_after_face_extrude, case_join_apart_piece, case_moved_occurrence,
         case_captured_position]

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
