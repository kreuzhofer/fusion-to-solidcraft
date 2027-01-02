#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Golden tests for the Fusion->SolidCraft timeline translator.

Each case hand-authors a timeline exactly as ExtractTimeline.py emits it, for a part whose volume
can be computed by hand. The translator builds it and we compare against that analytic value, so a
regression shows up as a number rather than as a part that merely looks plausible.

Includes negative controls: a feature type with no mapping, and a suppressed feature with no
bodies recorded after it (a suppressed step is written and switched off only where the rebuild can
be checked against Fusion's bodies after it). A translator that silently "handles" those would be
worse than one that admits the gap, so the suite fails if they come back translated.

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
    """A feature with no mapping and a suppressed one must both be reported, not absorbed (the
    suppressed one has no bodies after it to check its switch-off against)."""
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

def case_join_shared_names():
    """As JoinApartPiece, in a design whose other bodies repeat a name (two 10 mm cubes, both
    "Pad", as two copies of one part in an assembly have): the pin is still joined into the
    second plate, the only body the step changed. All names had to be unique for the join to get
    its target, so the pin was left a body of its own."""
    import math
    pin = math.pi * 3.0 ** 2 * 5.0

    def plate(name, x0):
        return {"name": name, "solid": True, "visible": True, "faces": 6,
                "bbox_mm": [[x0, 0.0, 0.0], [x0 + 40.0, 20.0, 10.0]], "volume_mm3": 8000.0}
    one, two = plate("Body1", 0.0), plate("Body2", 100.0)
    pads = [solid("Pad", (x, 0.0, 0.0), (x + 10.0, 10.0, 10.0), 1000.0) for x in (200.0, 230.0)]
    two_pin = dict(two, faces=9, volume_mm3=8000.0 + pin,
                   bbox_mm=[[100.0, 0.0, 0.0], [140.0, 53.0, 10.0]])
    wall = {"surface": {"type": "Cylinder", "origin": [120.0, 50.0, 0.0], "axis": [0.0, 0.0, 1.0],
                        "radius_mm": 3.0},
            "point": [123.0, 50.0, 2.5], "area_mm2": 2 * math.pi * 3.0 * 5.0, "body": "Body2",
            "bbox_mm": [[117.0, 47.0, 0.0], [123.0, 53.0, 5.0]]}
    caps = [{"surface": {"type": "Plane", "origin": [120.0, 50.0, z], "normal": [0.0, 0.0, n]},
             "point": [120.0, 50.0, z], "area_mm2": math.pi * 9.0, "body": "Body2"}
            for z, n in ((0.0, -1.0), (5.0, 1.0))]
    doc = design("JoinSharedNames", [], [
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
        box_step(4, "Box1", (200.0, 0.0, 0.0), (210.0, 10.0, 10.0), [one, two, pads[0]], body="Pad"),
        box_step(5, "Box2", (230.0, 0.0, 0.0), (240.0, 10.0, 10.0), [one, two] + pads, body="Pad"),
        {"index": 6, "name": "CylinderPrimitive1", "entity": "CylinderFeature", "suppressed": False,
         "bodies_after": [one, two_pin] + pads,
         "x": {"props": {"type": "CylinderFeature", "name": "CylinderPrimitive1"},
               "face_count": 3, "faces": [wall] + caps}}])
    return doc, 18000.0 + pin, 7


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
    # the suppressed fillet is written and switched off as in Fusion (_switched_off): 4 steps
    return doc, 8000.0, 4


def _switched_off_doc(name, radius):
    """A 60 x 40 x 10 plate whose four upright edges have a fillet that is switched off in
    Fusion's timeline: Fusion's bodies after the fillet are the plate's, its x.faces empty."""
    W, H, T = 60.0, 40.0, 10.0
    plate = [{"name": "Body1", "solid": True, "visible": True, "faces": 6,
              "bbox_mm": [[0.0, 0.0, 0.0], [W, H, T]], "volume_mm3": W * H * T}]
    return design(name, [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": plate},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": True,
         "radius": {"expression": "{:g} mm".format(radius), "value_mm": radius}, "edge_count": 4,
         "edge_points": [[0, 0, T / 2], [W, 0, T / 2], [W, H, T / 2], [0, H, T / 2]],
         "x": {"faces": [], "face_count": 0}, "bodies_after": plate}])


def case_switched_off_round():
    """A fillet switched off in Fusion is written and switched off in the rebuild: 3 steps
    translated (2 when it is left out, as before 20 Dec), the plate's volume. That switched on
    it is the fillet is checked in switched_off_check."""
    return _switched_off_doc("SwitchedOffRound", 5.0), 60.0 * 40.0 * 10.0, 3


def case_switched_off_too_big():
    """A switched-off fillet SolidCraft refuses (25 mm on a 40 mm side) stays left out."""
    return _switched_off_doc("SwitchedOffTooBig", 25.0), 60.0 * 40.0 * 10.0, 2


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


def _faces_moved_doc(name, turned):
    """A drilled block whose every face a step with no API type (Fusion's Move with faces picked)
    carries 5 mm along x, -3 along y, 2 up. `turned`: the block was turned half round as well,
    so the hole sits at the other end; its extent is the same either way."""
    r, c, t = 3.0, (10.0, 10.0), (5.0, -3.0, 2.0)
    hole = math.pi * r * r * 10.0
    block = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    drilled = dict(block, faces=7, volume_mm3=8000.0 - hole)
    moved = dict(drilled, bbox_mm=[[t[0], t[1], t[2]], [40 + t[0], 20 + t[1], 10 + t[2]]])
    at = (40.0 - c[0] if turned else c[0]) + t[0], c[1] + t[1]
    return design(name, [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [block]),
        cyl_step(1, "CylinderPrimitive1", [cyl_wall(c, r, 0.0, 10.0, "Body1")], [drilled]),
        {"index": 2, "name": "MoveFace1", "entity": "Feature", "suppressed": False,
         "bodies_after": [moved],
         "x": {"props": {"type": "Feature", "name": "MoveFace1"}, "body_count": 1,
               "bodies": [dict(moved)], "face_count": 1,
               "faces": [cyl_wall(at, r, t[2], 10.0 + t[2], "Body1")]}}]), 8000.0 - hole


def case_faces_moved_whole():
    """Every face of a body moved by one vector is the body moved: a move by that vector."""
    doc, vol = _faces_moved_doc("FacesMovedWhole", False)
    return doc, vol, 3


def case_faces_turned_not_moved():
    """The same extents after a turn: the hole's face, shifted back, is not on the hole, and the
    step is not taken for a move."""
    doc, vol = _faces_moved_doc("FacesTurnedNotMoved", True)
    return doc, vol, 2
def case_cut_beside_surface():
    """A cylinder cut through a plate in a design that also holds a surface body (here from a
    linked design, written once in `linked_sets`). Fusion lists the surface body after every
    step; it is no solid, so the plate is the only body before and after the cut: a cut, not
    a new body."""
    r, c = 2.5, (12.0, 8.0)
    plate = solid("Body1", (0, 0, 0), (30, 16, 4), 1920.0)
    drilled = dict(plate, faces=7, volume_mm3=1920.0 - math.pi * r * r * 4)
    marker = {"linked_set": 1, "count": 1}
    doc = design("CutBesideSurface", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (30.0, 16.0, 4.0), [plate, marker]),
        cyl_step(1, "CylinderPrimitive1", [cyl_wall(c, r, 0.0, 4.0, "Body1")],
                 [drilled, marker])])
    doc["linked_sets"] = {"1": [{"name": "Skin", "solid": False, "visible": True, "faces": 1,
                                 "bbox_mm": [[0, 30, 0], [10, 30, 10]], "volume_mm3": 0.0,
                                 "area_mm2": 100.0}]}
    return doc, drilled["volume_mm3"], 2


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


def chamfered_push_volume(top):
    """A 20 mm cube, its top edges chamfered 2 mm, a 4 mm hole 10 mm deep along x with its axis
    16 mm up, the top pushed down to `top` (below the chamfers): the cube up to there, less the
    hole's part below it (a circular segment, or the whole circle) times its depth."""
    r, d = 2.0, 16.0 - top
    segment = (r * r * math.acos(d / r) - d * math.sqrt(r * r - d * d) if abs(d) < r
               else (math.pi * r * r if d < 0 else 0.0))
    return 20.0 * 20.0 * top - segment * 10.0


def case_chamfered_push_through_hole():
    """The top of a cube with chamfered top edges is pushed down past the chamfers and through a
    cross hole. SolidCraft refuses the offset of the face and its move; an extrude cut of the face
    leaves the chamfers standing around it. Nothing of the cube stays above the plane the face
    moves to, so the push is the cube split at that plane and the piece above taken away, which
    follows the distance."""
    cube = {"name": "Body1", "solid": True, "visible": True,
            "bbox_mm": [[0.0, 0.0, 0.0], [20.0, 20.0, 20.0]]}
    chamfered = dict(cube, volume_mm3=8000.0 - 4 * 2.0 * 20.0, faces=10)
    drilled = dict(chamfered, volume_mm3=chamfered["volume_mm3"] - math.pi * 4.0 * 10.0, faces=12)
    pushed = dict(cube, volume_mm3=chamfered_push_volume(14.5), faces=8,
                  bbox_mm=[[0.0, 0.0, 0.0], [20.0, 20.0, 14.5]])

    def top(z, w):
        return {"surface": {"type": "Plane", "origin": [10.0, 10.0, z], "normal": [0.0, 0.0, 1.0]},
                "point": [10.0, 4.0, z], "area_mm2": w * w, "body": "Body1",
                "bbox_mm": [[10.0 - w / 2, 10.0 - w / 2, z], [10.0 + w / 2, 10.0 + w / 2, z]]}
    doc = design("ChamferedPushThroughHole", [
        {"name": "push", "expression": "5.5 mm", "unit": "mm", "value": 0.55, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": 20.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [10.0, 10.0], "area_mm2": 400.0}],
         "bodies_after": [dict(cube, volume_mm3=8000.0, faces=6)]},
        {"index": 2, "name": "Chamfer1", "entity": "ChamferFeature", "suppressed": False,
         "distance": {"expression": "2 mm", "value_mm": 2.0}, "edge_count": 4,
         "edge_points": [[10.0, 0.0, 20.0], [20.0, 10.0, 20.0], [10.0, 20.0, 20.0], [0.0, 10.0, 20.0]],
         "bodies_after": [chamfered]},
        {"index": 3, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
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
        {"index": 4, "name": "OffsetFaces1", "entity": "OffsetFacesFeature", "suppressed": False,
         "distance": {"expression": "-push", "value_mm": -5.5},
         "bodies_after": [pushed],
         "x": {"props": {"type": "OffsetFacesFeature", "name": "OffsetFaces1"},
               "face_count": 1, "faces": [top(14.5, 20.0)],
               "inputs": {"inputFaces": {"_": "list", "type": "BRepFaceVector", "count": 1,
                                         "items": [{"_": "face", "face": top(20.0, 16.0)}]}}}}])
    return doc, chamfered_push_volume(14.5), 5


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


def case_chamfer_at_angle():
    """A block's bottom front edge chamfered 3 mm along the bottom face at 60 degrees from it (a
    distance and angle chamfer). Written as an equal-distance chamfer it cut a smaller bevel."""
    W, D, H, d, a = 40.0, 30.0, 20.0, 3.0, 60.0
    cut = 0.5 * d * d * math.tan(math.radians(a)) * W
    block = solid("Body1", (0, 0, 0), (W, D, H), W * D * H)
    doc = design("ChamferAtAngle", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, D)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": H}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, D / 2], "area_mm2": W * D}],
         "bodies_after": [block]},
        {"index": 2, "name": "Chamfer1", "entity": "ChamferFeature", "suppressed": False,
         "edge_sets": [{"edge_points": [[W / 2, 0.0, 0.0]],
                        "kind": "DistanceAndAngleChamferEdgeSet",
                        "distance": {"expression": "3 mm", "value_mm": d},
                        "angle": {"expression": "60 deg", "value_mm": 10.47}}],
         "edge_count": 1, "edge_points": [[W / 2, 0.0, 0.0]],
         "bodies_after": [dict(block, faces=7, volume_mm3=W * D * H - cut)],
         "x": {"props": {"type": "ChamferFeature", "name": "Chamfer1", "chamferType": 2,
                         "edgeSets": {"_": "list", "type": "ChamferEdgeSets", "count": 1,
                                      "items": [{"_": "object",
                                                 "type": "DistanceAndAngleChamferEdgeSet",
                                                 "isFlipped": False}]}}}}])
    return doc, W * D * H - cut, 3


def round_disc_top_volume(R, H, r):
    """A disc whose top rim is rounded: the corner region left of a square r x r, turned about
    the axis (Pappus; its centroid lies 2r / (3 (4 - pi)) out from the round's centre)."""
    area = r * r * (1 - math.pi / 4)
    return math.pi * R * R * H - 2 * math.pi * (R - r + 2 * r / (3 * (4 - math.pi))) * area


def case_fillet_of_a_face():
    """A fillet given the top face of a disc rounds its rim. The extractor recorded the face's
    origin as the edge pick (on no edge); the round face it made says where the rim was."""
    R, H, r = 15.0, 10.0, 3.0
    disc = solid("Body1", (-R, -R, 0), (R, R, H), math.pi * R * R * H, faces=3)
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": R}],
          "constraints": [], "dimensions": [], "profile_count": 1}
    s = math.sqrt(0.5)
    torus = {"surface": {"type": "Torus", "origin": [0.0, 0.0, H - r], "axis": [0.0, 0.0, 1.0],
                         "major_radius_mm": R - r, "minor_radius_mm": r},
             "point": [R - r + r * s, 0.0, H - r + r * s], "body": "Body1",
             "bbox_mm": [[-R, -R, H - r], [R, R, H]]}
    doc = design("FilletOfAFace", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": H}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [0.0, 0.0], "area_mm2": math.pi * R * R}],
         "bodies_after": [disc]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": [{"edge_points": [[0.0, 0.0, H]], "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "3 mm", "value_mm": r}}],
         "edge_count": 1, "edge_points": [[0.0, 0.0, H]],
         "bodies_after": [dict(disc, faces=4, volume_mm3=round_disc_top_volume(R, H, r))],
         "x": {"props": {"type": "FilletFeature", "name": "Fillet1"}, "face_count": 1,
               "faces": [torus]}}])
    return doc, round_disc_top_volume(R, H, r), 3


def case_fillet_given_face():
    """A fillet of one set given the top face of a disc and the bottom rim as an edge rounds both
    rims. The set's pick for the face is the origin of its surface, on no edge, and no round
    face was recorded; schema 28 records a point on each edge of the face it was given."""
    R, H, r = 15.0, 10.0, 3.0
    disc = solid("Body1", (-R, -R, 0), (R, R, H), math.pi * R * R * H, faces=3)
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": R}],
          "constraints": [], "dimensions": [], "profile_count": 1}
    cut = math.pi * R * R * H - round_disc_top_volume(R, H, r)
    vol = math.pi * R * R * H - 2 * cut
    top = {"surface": {"type": "Plane", "origin": [0.0, 0.0, H], "normal": [0.0, 0.0, 1.0]},
           "point": [0.0, 0.0, H], "area_mm2": math.pi * R * R, "body": "Body1",
           "bbox_mm": [[-R, -R, H], [R, R, H]]}
    picks = [[0.0, 0.0, H], [-R, 0.0, 0.0]]
    doc = design("FilletGivenFace", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": H}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [0.0, 0.0], "area_mm2": math.pi * R * R}],
         "bodies_after": [disc]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": [{"edge_points": picks, "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "3 mm", "value_mm": r},
                        "given": [{"kind": "face", "face": top, "edge_points": [[R, 0.0, H]]},
                                  {"kind": "edge"}]}],
         "edge_count": 2, "edge_points": picks,
         "bodies_after": [dict(disc, faces=5, volume_mm3=vol)],
         "x": {"props": {"type": "FilletFeature", "name": "Fillet1"}}}])
    return doc, vol, 3


def case_tube_corner_rounds():
    """The outside and inside corner of a thin square tube rounded in one fillet, 6 mm outside and
    4.5 mm inside. Rounded outside first, the round breaks through the wall; inside first, both
    build."""
    S, t, H, ro, ri = 30.0, 1.5, 10.0, 6.0, 4.5
    sk = sketch_rect(S, S)
    inner = sketch_rect(S - 2 * t, S - 2 * t, x0=t, y0=t)
    sk["curves"] += inner["curves"]
    spandrel = 1 - math.pi / 4
    vol = (S * S - (S - 2 * t) ** 2) * H - spandrel * (ro * ro - ri * ri) * H
    tube = solid("Body1", (0, 0, 0), (S, S, H), (S * S - (S - 2 * t) ** 2) * H, faces=10)
    doc = design("TubeCornerRounds", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": H}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [t / 2, S / 2],
                       "area_mm2": S * S - (S - 2 * t) ** 2}],
         "bodies_after": [tube]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": [{"edge_points": [[0.0, 0.0, H / 2]], "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "6 mm", "value_mm": ro}},
                       {"edge_points": [[t, t, H / 2]], "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "4.5 mm", "value_mm": ri}}],
         "edge_count": 2, "edge_points": [[0.0, 0.0, H / 2], [t, t, H / 2]],
         "bodies_after": [dict(tube, faces=12, volume_mm3=vol)]}])
    return doc, vol, 3


def case_fillet_two_bodies():
    """Two blocks side by side, touching, and one fillet that rounds an upright edge of each: the
    left block's edge where the blocks meet (the right block has an edge there too) and the right
    block's far edge. Fusion names no body for the fillet; the round faces say which is which."""
    H, r = 10.0, 2.0
    left = solid("Body1", (0, 0, 0), (20, 10, H), 2000.0)
    right = solid("Body2", (20, 0, 0), (40, 10, H), 2000.0)
    cut = r * r * (1 - math.pi / 4) * H
    s = math.sqrt(0.5)

    def round_face(x, body):
        return {"surface": {"type": "Cylinder", "origin": [x - r, r, H / 2], "axis": [0.0, 0.0, 1.0],
                            "radius_mm": r},
                "point": [x - r + r * s, r - r * s, H / 2], "area_mm2": math.pi * r * H / 2,
                "body": body, "bbox_mm": [[x - r, 0.0, 0.0], [x, r, H]]}
    rounded = [dict(left, faces=7, volume_mm3=2000.0 - cut), dict(right, faces=7, volume_mm3=2000.0 - cut)]
    sets = [{"edge_points": [[20.0, 0.0, H / 2]], "kind": "ConstantRadiusFilletEdgeSet",
             "radius": {"expression": "2 mm", "value_mm": r}},
            {"edge_points": [[40.0, 0.0, H / 2]], "kind": "ConstantRadiusFilletEdgeSet",
             "radius": {"expression": "2 mm", "value_mm": r}}]
    doc = design("FilletTwoBodies", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (20.0, 10.0, H), [left]),
        box_step(1, "Box2", (20.0, 0.0, 0.0), (40.0, 10.0, H), [left, right], body="Body2"),
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": sets, "edge_count": 2, "edge_points": [[20.0, 0.0, H / 2], [40.0, 0.0, H / 2]],
         "bodies_after": rounded,
         "x": {"props": {"type": "FilletFeature", "name": "Fillet1"}, "body_count": 2,
               "bodies": rounded, "face_count": 2,
               "faces": [round_face(20.0, "Body1"), round_face(40.0, "Body2")]}}])
    return doc, 4000.0 - 2 * cut, 3


def case_rim_in_two_sets():
    """A plate with its upright corners rounded 8 mm, then one fillet of two sets that both round
    the top rim at 2 mm, one picked on the front edge and one on the back edge. The rim is one
    tangent chain: the first set rounds all of it, and the second set's edge is gone by then."""
    W, D, H, R, r = 60.0, 40.0, 10.0, 8.0, 2.0
    base = (W * D - (4 - math.pi) * R * R) * H
    spandrel = r * r * (1 - math.pi / 4)
    rim = spandrel * (2 * (W - 2 * R) + 2 * (D - 2 * R)) + \
        spandrel * 2 * math.pi * (R - r + 2 * r / (3 * (4 - math.pi)))
    plate = solid("Body1", (0, 0, 0), (W, D, H), W * D * H)
    corners = dict(plate, faces=10, volume_mm3=base)
    rounded = dict(plate, faces=18, volume_mm3=base - rim)
    doc = design("RimInTwoSets", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, D)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": H}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, D / 2], "area_mm2": W * D}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "radius": {"expression": "8 mm", "value_mm": R}, "edge_count": 4,
         "edge_points": [[0, 0, H / 2], [W, 0, H / 2], [W, D, H / 2], [0, D, H / 2]],
         "bodies_after": [corners]},
        {"index": 3, "name": "Fillet2", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": [{"edge_points": [[W / 2, 0.0, H]], "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "2 mm", "value_mm": r}},
                       {"edge_points": [[W / 2, D, H]], "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "2 mm", "value_mm": r}}],
         "edge_count": 2, "edge_points": [[W / 2, 0.0, H], [W / 2, D, H]],
         "bodies_after": [rounded]}])
    return doc, base - rim, 4


def case_chamfer_off_the_rim():
    """A plate with its upright corners rounded 8 mm, then both rims chamfered 1 mm. The extractor
    recorded one point for the chamfer's edges, at the middle of a rounded corner's sharp corner,
    on no edge and equally near the top and the bottom rim. The bevel faces say where the rims
    were."""
    W, D, H, R, d = 60.0, 40.0, 10.0, 8.0, 1.0
    base = (W * D - (4 - math.pi) * R * R) * H
    tri = d * d / 2
    rims = 2 * (tri * (2 * (W - 2 * R) + 2 * (D - 2 * R)) + tri * 2 * math.pi * (R - d / 3))
    plate = solid("Body1", (0, 0, 0), (W, D, H), W * D * H)
    corners = dict(plate, faces=10, volume_mm3=base)
    bevels = []
    s = math.sqrt(0.5)
    for z, up in ((H - d / 2, 1.0), (d / 2, -1.0)):
        for p, n in (([W / 2, d / 2, z], [0.0, -s, up * s]), ([W / 2, D - d / 2, z], [0.0, s, up * s]),
                     ([d / 2, D / 2, z], [-s, 0.0, up * s]), ([W - d / 2, D / 2, z], [s, 0.0, up * s])):
            bevels.append({"surface": {"type": "Plane", "origin": p, "normal": n}, "point": p,
                           "body": "Body1"})
        for cx, cy, ux, uy in ((R, R, -s, -s), (W - R, R, s, -s), (W - R, D - R, s, s),
                               (R, D - R, -s, s)):
            rr = R - d / 2
            bevels.append({"surface": {"type": "Cone", "origin": [cx, cy, z], "axis": [0.0, 0.0, -up],
                                       "radius_mm": rr, "half_angle_rad": math.pi / 4},
                           "point": [cx + ux * rr, cy + uy * rr, z], "body": "Body1"})
    doc = design("ChamferOffTheRim", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, D)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": H}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, D / 2], "area_mm2": W * D}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "radius": {"expression": "8 mm", "value_mm": R}, "edge_count": 4,
         "edge_points": [[0, 0, H / 2], [W, 0, H / 2], [W, D, H / 2], [0, D, H / 2]],
         "bodies_after": [corners]},
        {"index": 3, "name": "Chamfer1", "entity": "ChamferFeature", "suppressed": False,
         "edge_sets": [{"edge_points": [[0.0, 0.0, H / 2]], "kind": "EqualDistanceChamferEdgeSet",
                        "distance": {"expression": "1 mm", "value_mm": d}}],
         "edge_count": 2, "edge_points": [[0.0, 0.0, H / 2]],
         "bodies_after": [dict(plate, faces=26, volume_mm3=base - rims)],
         "x": {"props": {"type": "ChamferFeature", "name": "Chamfer1"}, "face_count": len(bevels),
               "faces": bevels}}])
    return doc, base - rims, 4


def case_two_edges_one_pick():
    """A block with its two front upright edges rounded 5 mm in one set. The extractor recorded the
    same point for both edges (on the first), so the second edge was not picked at all; the round
    faces say which edges were rounded."""
    W, D, H, r = 40.0, 20.0, 10.0, 5.0
    cut = r * r * (1 - math.pi / 4) * H
    block = solid("Body1", (0, 0, 0), (W, D, H), W * D * H)
    s = math.sqrt(0.5)

    def round_face(x, sx):
        return {"surface": {"type": "Cylinder", "origin": [x + sx * r, r, H / 2],
                            "axis": [0.0, 0.0, 1.0], "radius_mm": r},
                "point": [x + sx * (r - r * s), r - r * s, H / 2], "body": "Body1",
                "bbox_mm": [[min(x, x + sx * r), 0.0, 0.0], [max(x, x + sx * r), r, H]]}
    picks = [[0.0, 0.0, H / 2], [0.0, 0.0, H / 2]]
    doc = design("TwoEdgesOnePick", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (W, D, H), [block]),
        {"index": 1, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": [{"edge_points": picks, "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "5 mm", "value_mm": r}}],
         "edge_count": 2, "edge_points": picks,
         "bodies_after": [dict(block, faces=8, volume_mm3=W * D * H - 2 * cut)],
         "x": {"props": {"type": "FilletFeature", "name": "Fillet1"}, "face_count": 2,
               "faces": [round_face(0.0, 1.0), round_face(W, -1.0)]}}])
    return doc, W * D * H - 2 * cut, 2


def case_chamfer_given_face_rims():
    """A plate with a hole through it, its top face chamfered 1 mm (Fusion was given the face, so
    every edge of it is cut: the four rims and the hole's rim). The extractor recorded the face's
    own point for the set (on no edge) and, as for a chamfer of more than 400 faces, only a point
    on each bevel face, no surfaces. The hole's bevel is a full ring whose point lies on its seam,
    where the hole's own seam is nearer than its rim: the hole's cylinder, recorded where the
    plate was made, gives the rim."""
    W, D, T, r, d = 20.0, 16.0, 5.0, 4.0, 1.0
    c = (10.0, 8.0)
    hole = math.pi * r * r
    sk = sketch_rect(W, D)
    sk["curves"].append({"type": "circle", "construction": False, "center": list(c),
                         "radius_mm": r})
    sk["profile_count"] = 2
    drilled = solid("Body1", (0, 0, 0), (W, D, T), (W * D - hole) * T, faces=7)
    rims = d * d / 2 * 2 * (W + D) - 4 * d ** 3 / 3            # the four top rims, mitred
    ring = d * d / 2 * 2 * math.pi * (r + d / 3)               # the hole's rim (Pappus)
    vol = drilled["volume_mm3"] - rims - ring
    bevels = [[W / 2, d / 2, T - d / 2], [W / 2, D - d / 2, T - d / 2], [d / 2, D / 2, T - d / 2],
              [W - d / 2, D / 2, T - d / 2], [c[0] + r + d / 2, c[1], T - d / 2]]
    doc = design("ChamferGivenFaceRims", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [2.0, 2.0], "area_mm2": W * D - hole}],
         "bodies_after": [drilled],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"}, "face_count": 7,
               "faces": [cyl_wall(c, r, 0.0, T, "Body1")]}},
        {"index": 2, "name": "Chamfer1", "entity": "ChamferFeature", "suppressed": False,
         "edge_sets": [{"edge_points": [[W / 2, D / 2 + 5.0, T]],
                        "kind": "EqualDistanceChamferEdgeSet",
                        "distance": {"expression": "1 mm", "value_mm": d}}],
         "edge_count": 1, "edge_points": [[W / 2, D / 2 + 5.0, T]],
         "face_count": len(bevels), "face_points": bevels, "face_pick_source": "faces",
         "bodies_after": [dict(drilled, faces=12, volume_mm3=vol)],
         "x": {"props": {"type": "ChamferFeature", "name": "Chamfer1"},
               "face_count": len(bevels)}}])
    return doc, vol, 3


def case_pasted_occurrence():
    """An L-shaped bracket made in a component, then the component placed twice more (copied and
    pasted): once turned 30 degrees about Z and moved to (100, 50, 0) mm, where its recorded
    transform still has it, and once turned half a turn about Z to (-60, 0, 0), but recorded where
    it was dragged later (the transform is the last placement). The new occurrences arrive with
    bodies and have no features of their own: each is a copy of the bracket."""
    pts = [[0.0, 0.0], [40.0, 0.0], [40.0, 10.0], [10.0, 10.0], [10.0, 30.0], [0.0, 30.0]]
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "line", "construction": False, "start": pts[i], "end": pts[(i + 1) % 6]}
                     for i in range(6)],
          "constraints": [], "dimensions": [], "profile_count": 1,
          "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]}
    vol = 600.0 * 8.0
    com, pick = [15.0, 10.0, 4.0], [40.0, 5.0, 4.0]
    box = [[0.0, 0.0, 0.0], [40.0, 30.0, 8.0]]

    def placed(m):
        def pt(p):
            return [sum(m[i * 4 + k] * p[k] for k in range(3)) + m[i * 4 + 3] for i in range(3)]
        corners = [pt([box[a][0], box[b][1], box[c][2]]) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
        return {"name": "Body1", "component": "Bracket", "solid": True, "visible": True, "faces": 8,
                "volume_mm3": vol, "center_of_mass": pt(com), "pick": pt(pick),
                "bbox_mm": [[min(p[k] for p in corners) for k in range(3)],
                            [max(p[k] for p in corners) for k in range(3)]]}
    c, s = math.cos(math.radians(30.0)), math.sin(math.radians(30.0))
    one = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    two = [c, -s, 0.0, 100.0, s, c, 0.0, 50.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    three = [-1.0, 0.0, 0.0, -60.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]

    def cm(m):
        return [v / 10.0 if k in (3, 7, 11) else v for k, v in enumerate(m)]
    b1, b2, b3 = placed(one), placed(two), placed(three)
    doc = design("PastedOccurrence", [], [
        {"index": 0, "name": "Bracket:1", "entity": "Occurrence", "component": "Bracket",
         "full_path": "Bracket:1", "bodies": 0, "bodies_after": [], "transform": cm(one)},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Bracket", "sketch": sk, "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Bracket",
         "distance": {"expression": "8 mm", "value_mm": 8.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 5.0], "area_mm2": 600.0,
                       "centroid_model": [15.0, 10.0, 0.0]}],
         "bodies_after": [b1],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"}, "body_count": 1, "bodies": [b1]}},
        {"index": 3, "name": "Bracket:2", "entity": "Occurrence", "component": "Bracket",
         "full_path": "Bracket:2", "bodies": 1, "bodies_after": [b1, b2], "transform": cm(two)},
        {"index": 4, "name": "Bracket:3", "entity": "Occurrence", "component": "Bracket",
         "full_path": "Bracket:3", "bodies": 1, "bodies_after": [b1, b2, b3],
         "transform": cm([1.0, 0.0, 0.0, -60.0, 0.0, 1.0, 0.0, 80.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0])}])
    doc["components"] = [{"name": "PastedOccurrence"}, {"name": "Bracket"}]
    return doc, 3 * vol, 5


def case_pasted_two_bodies():
    """A component of two blocks, placed again turned 25 degrees about the axis (1, 1, 1) and moved
    to (80, -40, 30) mm; its recorded transform is where it was dragged later. No turn along the
    world axes or between recorded placements fits: the blocks' centres and points fix it."""
    blocks = [("Body1", [0.0, 0.0, 0.0], [20.0, 10.0, 5.0], [20.0, 5.0, 2.5]),
              ("Body2", [30.0, 0.0, 0.0], [40.0, 10.0, 15.0], [35.0, 10.0, 7.5])]
    ax = [1.0 / math.sqrt(3.0)] * 3
    a = math.radians(25.0)
    c, s, t = math.cos(a), math.sin(a), 1.0 - math.cos(a)
    x, y, z = ax
    r = [t * x * x + c, t * x * y - s * z, t * x * z + s * y,
         t * x * y + s * z, t * y * y + c, t * y * z - s * x,
         t * x * z - s * y, t * y * z + s * x, t * z * z + c]
    move = r[0:3] + [80.0] + r[3:6] + [-40.0] + r[6:9] + [30.0] + [0.0, 0.0, 0.0, 1.0]
    one = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]

    def body(name, lo, hi, pick, m):
        def pt(p):
            return [sum(m[i * 4 + k] * p[k] for k in range(3)) + m[i * 4 + 3] for i in range(3)]
        box = [lo, hi]
        corners = [pt([box[i][0], box[j][1], box[k][2]]) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
        return {"name": name, "component": "Pair", "solid": True, "visible": True, "faces": 6,
                "volume_mm3": (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2]),
                "center_of_mass": pt([(lo[k] + hi[k]) / 2 for k in range(3)]), "pick": pt(pick),
                "bbox_mm": [[min(p[k] for p in corners) for k in range(3)],
                            [max(p[k] for p in corners) for k in range(3)]]}
    first = [body(n, lo, hi, p, one) for n, lo, hi, p in blocks]
    copies = [body(n, lo, hi, p, move) for n, lo, hi, p in blocks]
    vol = sum(b["volume_mm3"] for b in first)
    doc = design("PastedTwoBodies", [], [
        {"index": 0, "name": "Pair:1", "entity": "Occurrence", "component": "Pair",
         "full_path": "Pair:1", "bodies": 0, "bodies_after": [], "transform": one},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Pair", "sketch": sketch_rect(20.0, 10.0), "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Pair", "distance": {"expression": "5 mm", "value_mm": 5.0},
         "operation": "3", "profiles": [{"sketch": "Sketch1", "point": [10.0, 5.0], "area_mm2": 200.0}],
         "bodies_after": first[:1]},
        {"index": 3, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "parent_component": "Pair", "sketch": sketch_rect(10.0, 10.0, "Sketch2", x0=30.0),
         "bodies_after": first[:1]},
        {"index": 4, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Pair", "distance": {"expression": "15 mm", "value_mm": 15.0},
         "operation": "3", "profiles": [{"sketch": "Sketch2", "point": [35.0, 5.0], "area_mm2": 100.0}],
         "bodies_after": first},
        {"index": 5, "name": "Pair:2", "entity": "Occurrence", "component": "Pair",
         "full_path": "Pair:2", "bodies": 2, "bodies_after": first + copies,
         "transform": [1.0, 0.0, 0.0, 2.0, 0.0, 1.0, 0.0, 2.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]}])
    doc["components"] = [{"name": "PastedTwoBodies"}, {"name": "Pair"}]
    return doc, 2 * vol, 6


def case_captured_copies():
    """A component of two blocks placed twice, then both copies dragged and the position captured
    (a Snapshot step): the first moved 50 mm along X, the second turned a quarter about Z and
    moved. A second Snapshot moves only the second copy, and back onto where the first one
    stood; a third turns it 25 degrees about the axis (1, 1, 1). Each name is there once per
    copy, so a copy's bodies are told apart by their order."""
    blocks = [("Body1", [0.0, 0.0, 0.0], [20.0, 10.0, 5.0], [20.0, 5.0, 2.5]),
              ("Body2", [30.0, 0.0, 0.0], [40.0, 10.0, 15.0], [35.0, 10.0, 7.5])]

    def at(x, y, z, quarter=False):
        r = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0]] if quarter else [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
        return r[0] + [x] + r[1] + [y] + [0.0, 0.0, 1.0, z, 0.0, 0.0, 0.0, 1.0]
    c, s = math.cos(math.radians(25.0)), math.sin(math.radians(25.0)) / math.sqrt(3.0)
    e, p, q = c + (1.0 - c) / 3.0, (1.0 - c) / 3.0 + s, (1.0 - c) / 3.0 - s
    slanted = [e, q, p, 0.0, p, e, q, 90.0, q, p, e, 20.0, 0.0, 0.0, 0.0, 1.0]

    def pair(m):
        def pt(p):
            return [sum(m[i * 4 + k] * p[k] for k in range(3)) + m[i * 4 + 3] for i in range(3)]
        out = []
        for name, lo, hi, pick in blocks:
            ends = [pt([x, y, z]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
            out.append({"name": name, "component": "Pair", "solid": True, "visible": True, "faces": 6,
                        "volume_mm3": (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2]),
                        "center_of_mass": pt([(lo[k] + hi[k]) / 2 for k in range(3)]), "pick": pt(pick),
                        "bbox_mm": [[min(v[k] for v in ends) for k in range(3)],
                                    [max(v[k] for v in ends) for k in range(3)]]})
        return out

    def cm(m):
        return [v / 10.0 if k in (3, 7, 11) else v for k, v in enumerate(m)]

    def captured(i, name, bodies):
        return {"index": i, "name": name, "entity": "Snapshot", "suppressed": False,
                "bodies_after": bodies, "x": {"props": {"type": "Snapshot", "name": name}}}
    one, two = pair(at(0.0, 0.0, 0.0)), pair(at(0.0, 80.0, 0.0))
    vol = sum(b["volume_mm3"] for b in one)
    doc = design("CapturedCopies", [], [
        {"index": 0, "name": "Pair:1", "entity": "Occurrence", "component": "Pair",
         "full_path": "Pair:1", "bodies": 0, "bodies_after": [], "transform": cm(at(0.0, 0.0, 0.0))},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Pair", "sketch": sketch_rect(20.0, 10.0), "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Pair", "distance": {"expression": "5 mm", "value_mm": 5.0},
         "operation": "3", "profiles": [{"sketch": "Sketch1", "point": [10.0, 5.0], "area_mm2": 200.0}],
         "bodies_after": one[:1]},
        {"index": 3, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "parent_component": "Pair", "sketch": sketch_rect(10.0, 10.0, "Sketch2", x0=30.0),
         "bodies_after": one[:1]},
        {"index": 4, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Pair", "distance": {"expression": "15 mm", "value_mm": 15.0},
         "operation": "3", "profiles": [{"sketch": "Sketch2", "point": [35.0, 5.0], "area_mm2": 100.0}],
         "bodies_after": one},
        {"index": 5, "name": "Pair:2", "entity": "Occurrence", "component": "Pair",
         "full_path": "Pair:2", "bodies": 2, "bodies_after": one + two,
         "transform": cm(at(0.0, 80.0, 0.0))},
        captured(6, "Position1", pair(at(50.0, 0.0, 0.0)) + pair(at(-20.0, 30.0, 12.0, True))),
        captured(7, "Position2", pair(at(50.0, 0.0, 0.0)) + pair(at(0.0, 0.0, 0.0))),
        captured(8, "Position3", pair(at(50.0, 0.0, 0.0)) + pair(slanted))])
    doc["components"] = [{"name": "CapturedCopies"}, {"name": "Pair"}]
    return doc, 2 * vol, 9


def case_captured_plate():
    """A flat plate stood on its edge and the position captured (a Snapshot step). Several turns
    along the axes carry the plate there and all give the same plate; the step was refused
    because no single one was found."""
    def plate(lo, hi, pick):
        return dict(solid("Body1", lo, hi, 40.0 * 20.0 * 2.0), component="Plate", faces=6, visible=True,
                    center_of_mass=[(lo[k] + hi[k]) / 2 for k in range(3)], pick=pick)
    flat = plate((0.0, 0.0, 0.0), (40.0, 20.0, 2.0), [20.0, 20.0, 1.0])
    stood = plate((60.0, 5.0, 10.0), (62.0, 25.0, 50.0), [61.0, 25.0, 30.0])
    one = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design("CapturedPlate", [], [
        {"index": 0, "name": "Plate:1", "entity": "Occurrence", "component": "Plate",
         "full_path": "Plate:1", "bodies": 0, "bodies_after": [], "transform": one},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Plate", "sketch": sketch_rect(40.0, 20.0), "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Plate", "distance": {"expression": "2 mm", "value_mm": 2.0},
         "operation": "3", "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [flat]},
        {"index": 3, "name": "Position1", "entity": "Snapshot", "suppressed": False,
         "bodies_after": [stood], "x": {"props": {"type": "Snapshot", "name": "Position1"}}}])
    doc["components"] = [{"name": "CapturedPlate"}, {"name": "Plate"}]
    return doc, 1600.0, 4


def case_copy_placed_at_step():
    """The L-shaped bracket of PastedOccurrence placed again turned 37 degrees about Z and moved to
    (100, 50, 0) mm, then dragged elsewhere later (its last placement is turned 0 degrees at
    (-60, 80, 0)). No turn between recorded placements or along the axes fits one body, and one
    body's centre and point do not fix a turn; a read of schema 29 records where both occurrences
    stood right after the step (`placement_at_step`), and that motion is the copy's."""
    doc, _vol, _n = case_pasted_occurrence()
    vol = 600.0 * 8.0
    c, s = math.cos(math.radians(37.0)), math.sin(math.radians(37.0))
    one = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    turned = [c, -s, 0.0, 100.0, s, c, 0.0, 50.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    later = [1.0, 0.0, 0.0, -60.0, 0.0, 1.0, 0.0, 80.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]

    def cm(m):
        return [v / 10.0 if k in (3, 7, 11) else v for k, v in enumerate(m)]
    b1 = doc["timeline"][2]["bodies_after"][0]
    b2 = dict(b1)
    for key in ("center_of_mass", "pick"):
        p = b1[key]
        b2[key] = [sum(turned[i * 4 + k] * p[k] for k in range(3)) + turned[i * 4 + 3] for i in range(3)]
    box = b1["bbox_mm"]
    corners = [[sum(turned[i * 4 + k] * q[k] for k in range(3)) + turned[i * 4 + 3] for i in range(3)]
               for q in ([box[a][0], box[b][1], box[d][2]] for a in (0, 1) for b in (0, 1) for d in (0, 1))]
    b2["bbox_mm"] = [[min(q[k] for q in corners) for k in range(3)], [max(q[k] for q in corners) for k in range(3)]]
    doc["name"], doc["id"], doc["path"] = "CopyPlacedAtStep", "CopyPlacedAtStep", "Golden/CopyPlacedAtStep"
    doc["timeline"] = doc["timeline"][:3] + [
        {"index": 3, "name": "Bracket:2", "entity": "Occurrence", "component": "Bracket",
         "full_path": "Bracket:2", "bodies": 1, "bodies_after": [b1, b2], "transform": cm(later),
         "placement_at_step": {"transform": cm(turned),
                               "same_component": {"Bracket:1": cm(one), "Bracket:2": cm(turned)}}}]
    doc["components"] = [{"name": "CopyPlacedAtStep"}, {"name": "Bracket"}]
    return doc, 2 * vol, 4


def case_copy_nested_at_step():
    """The L-shaped bracket of PastedOccurrence placed again inside a frame component that stands
    10 mm up, turned 37 degrees about Z, at (100, 50, 0) mm in the design. The occurrence's own
    `transform` is its placement in the frame (z -10 mm); the component's placements Fusion lists
    at the step are the design's ("Frame:1+Bracket:2"), and the copy's motion is the turn between
    those. Fusion's box of the turned bracket is the bracket's own box (from its six corners),
    smaller than the turned box of the bracket's box."""
    doc, _vol, _n = case_pasted_occurrence()
    vol = 600.0 * 8.0
    c, s = math.cos(math.radians(37.0)), math.sin(math.radians(37.0))
    one = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    frame = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 10.0, 0.0, 0.0, 0.0, 1.0]
    turned = [c, -s, 0.0, 100.0, s, c, 0.0, 50.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    in_frame = list(turned)
    in_frame[11] = -10.0

    def cm(m):
        return [v / 10.0 if k in (3, 7, 11) else v for k, v in enumerate(m)]

    def pt(m, p):
        return [sum(m[i * 4 + k] * p[k] for k in range(3)) + m[i * 4 + 3] for i in range(3)]
    b1 = doc["timeline"][2]["bodies_after"][0]
    b2 = dict(b1)
    for key in ("center_of_mass", "pick"):
        b2[key] = pt(turned, b1[key])
    ell = [[0.0, 0.0], [40.0, 0.0], [40.0, 10.0], [10.0, 10.0], [10.0, 30.0], [0.0, 30.0]]
    corners = [pt(turned, [x, y, z]) for x, y in ell for z in (0.0, 8.0)]
    b2["bbox_mm"] = [[min(q[k] for q in corners) for k in range(3)], [max(q[k] for q in corners) for k in range(3)]]
    doc["name"], doc["id"], doc["path"] = "CopyNestedAtStep", "CopyNestedAtStep", "Golden/CopyNestedAtStep"
    doc["timeline"] = doc["timeline"][:3] + [
        {"index": 3, "name": "Frame:1", "entity": "Occurrence", "component": "Frame",
         "full_path": "Frame:1", "bodies": 0, "bodies_after": [b1], "transform": cm(frame)},
        {"index": 4, "name": "Bracket:2", "entity": "Occurrence", "component": "Bracket",
         "full_path": "Bracket:2", "bodies": 1, "bodies_after": [b1, b2], "transform": cm(in_frame),
         "placement_at_step": {"transform": cm(in_frame),
                               "same_component": {"Bracket:1": cm(one), "Frame:1+Bracket:2": cm(turned)}}}]
    doc["components"] = [{"name": "CopyNestedAtStep"}, {"name": "Bracket"}, {"name": "Frame"}]
    return doc, 2 * vol, 5


def _bspline(cps, knots, deg, u):
    """A point of a clamped B-spline (de Boor)."""
    n = len(cps) - 1
    k = deg
    for i in range(deg, n + 1):
        if knots[i] <= u:
            k = i
    d = [list(cps[j]) for j in range(k - deg, k + 1)]
    for r in range(1, deg + 1):
        for j in range(deg, r - 1, -1):
            i = j + k - deg
            den = knots[i + deg + 1 - r] - knots[i]
            a = (u - knots[i]) / den if den else 0.0
            d[j] = [(1 - a) * d[j - 1][x] + a * d[j][x] for x in range(2)]
    return d[deg]


def _shoelace(pts):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2.0


def case_spline_jaw():
    """A plate whose lower edge is a wavy spline, split in two by a line that ends ON the spline
    (not at its end). Drawn as a fit spline through some of Fusion's samples, the spline strays
    from the real curve and the line ends beside it: the plate stays one region and the extrude of
    the left part takes all of it. Drawn from its control points and knots, the line meets it."""
    cps = [[0.0, 0.0], [8.0, -9.0], [17.0, 6.0], [26.0, -10.0], [35.0, 7.0], [44.0, -8.0],
           [52.0, 5.0], [60.0, 0.0]]
    deg = 3
    knots = [0.0] * 4 + [0.2, 0.4, 0.5, 0.6] + [1.0] * 4
    curve = lambda u: _bspline(cps, knots, deg, u)
    samples = [[round(c, 9) for c in curve(k / 399.0)] for k in range(400)]
    ut = 0.4321                                  # not one of the samples drawn through
    tee = [round(c, 9) for c in curve(ut)]
    T = 6.0
    # the left region: the spline from its start to the tee, up the line, along the top, down
    fine = [curve(ut * k / 4000.0) for k in range(4001)]
    left = _shoelace(fine + [[tee[0], 30.0], [0.0, 30.0]])
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "constraints": [], "dimensions": [], "profile_count": 2,
          "curves": [
              {"type": "fitted_spline", "construction": False, "samples": samples,
               "nurbs": {"control_points": [q + [0.0] for q in cps], "knots": knots,
                         "degree": deg, "rational": False, "weights": [], "periodic": False}},
              {"type": "line", "construction": False, "start": [60.0, 0.0], "end": [60.0, 30.0]},
              {"type": "line", "construction": False, "start": [60.0, 30.0], "end": [0.0, 30.0]},
              {"type": "line", "construction": False, "start": [0.0, 30.0], "end": [0.0, 0.0]},
              {"type": "line", "construction": False, "start": tee, "end": [tee[0], 30.0]}]}
    body = {"name": "Body1", "solid": True, "visible": True,
            "bbox_mm": [[0.0, min(q[1] for q in fine), 0.0], [tee[0], 30.0, T]],
            "volume_mm3": left * T}
    doc = design("SplineJaw", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "6 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [tee[0] / 2.0, 20.0],
                       "centroid_model": [tee[0] / 2.0, 20.0, 0.0], "area_mm2": left}],
         "bodies_after": [body]}])
    return doc, left * T, 2


def case_pocket_start_offset():
    """A block with a pocket cut To Object (its top face) from 3 mm above the sketch on its
    floor (Offset Start), and a slot cut Through All from a sketch on its top whose normal points
    away from the block. Without the start offset the pocket goes through the floor; the Through
    All extrude was not translated, and its sketch's normal side cuts nothing."""
    blk = {"name": "Body1", "solid": True, "visible": True,
           "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 40.0, 10.0]], "volume_mm3": 16000.0}
    pocket = dict(blk, volume_mm3=16000.0 - 20.0 * 20.0 * 7.0)
    slot = dict(pocket, volume_mm3=pocket["volume_mm3"] - 4.0 * 36.0 * 10.0)
    top = sketch_rect(4.0, 36.0, name="Sketch3", x0=33.0, y0=2.0)
    top["plane"] = None
    top["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0,
                        0.0, 0.0, 0.0, 1.0]
    doc = design("PocketStartOffset", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 40.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 20.0], "area_mm2": 1600.0}],
         "bodies_after": [blk]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20.0, 20.0, name="Sketch2", x0=10.0, y0=10.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "operation": "1", "extent_type": "0", "extent_definition": "ToEntityExtentDefinition",
         "to_point": [20.0, 20.0, 10.0], "to_offset": {"expression": "0.00 mm", "value_mm": 0.0},
         "start_definition": "OffsetStartDefinition",
         "start_offset": {"expression": "3 mm", "value_mm": 3.0},
         "profiles": [{"sketch": "Sketch2", "point": [20.0, 20.0], "area_mm2": 400.0}],
         "bodies_after": [pocket]},
        {"index": 4, "name": "Sketch3", "entity": "Sketch", "suppressed": False, "sketch": top},
        {"index": 5, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "operation": "1", "extent_type": "0", "extent_definition": "ThroughAllExtentDefinition",
         "start_definition": "ProfilePlaneStartDefinition",
         "profiles": [{"sketch": "Sketch3", "point": [35.0, 20.0], "area_mm2": 144.0}],
         "bodies_after": [slot]}])
    return doc, slot["volume_mm3"], 6


def case_two_sketch_ones():
    """Two components, each with its own Sketch1: a plate, then a ring beside it. The ring's
    centroid is its hole's centre, so it can only be picked by its area and centroid among the
    regions SolidCraft finds; those were remembered by name, and the second Sketch1 was matched
    against the plate's regions, fell back to a point, and extruded the hole."""
    ring = math.pi * (10.0 ** 2 - 6.0 ** 2)
    plate = {"name": "Body1", "solid": True, "visible": True,
             "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 20.0, 5.0]], "volume_mm3": 4000.0}
    tube = {"name": "Body2", "solid": True, "visible": True,
            "bbox_mm": [[90.0, 0.0, 0.0], [110.0, 20.0, 8.0]], "volume_mm3": ring * 8.0}
    sk2 = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
           "constraints": [], "dimensions": [], "profile_count": 2,
           "curves": [{"type": "circle", "construction": False, "center": [100.0, 10.0],
                       "radius_mm": r} for r in (10.0, 6.0)]}
    doc = design("TwoSketchOnes", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0,
                       "centroid_model": [20.0, 10.0, 0.0]}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk2},
        {"index": 3, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "8 mm", "value_mm": 8.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [100.0, 10.0], "area_mm2": ring,
                       "centroid_model": [100.0, 10.0, 0.0]}],
         "bodies_after": [plate, tube]}])
    return doc, 4000.0 + ring * 8.0, 4


def case_face_joins_neighbour():
    """The end face of one plate is pulled out (an extrude of a body's face, Join) into the plate
    beside it: Fusion joins both plates into one body, the second one is gone. SolidCraft joins an
    extrude of a face only into that face's body unless the other is named as a target too."""
    def plate(name, x0, x1):
        return {"name": name, "solid": True, "visible": True,
                "bbox_mm": [[x0, 0.0, 0.0], [x1, 20.0, 10.0]], "volume_mm3": (x1 - x0) * 200.0}
    one, two = plate("Body1", 0.0, 40.0), plate("Body2", 50.0, 90.0)
    both = plate("Body1", 0.0, 90.0)
    doc = design("FaceJoinsNeighbour", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0, name="Sketch2", x0=50.0)},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [70.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [one, two]},
        {"index": 4, "name": "Extrude3", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "15 mm", "value_mm": 15.0}, "operation": "0",
         "profile_count": 1,
         "profile_faces": [{"point": [40.0, 10.0, 5.0], "body": "Body1", "area_mm2": 200.0,
                            "surface": "Plane", "normal": [1.0, 0.0, 0.0]}],
         "bodies_after": [both]}])
    return doc, 18000.0, 5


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


def fusion_thread_groove(L, P, rmaj, rmin, rp, internal):
    """The volume a groove of Fusion's modelled thread takes over L mm of a face: a trapezoid,
    root flat at the minor radius (a hole's at the major), flanks at 60 degrees through the
    pitch radius, where the groove is P/2 wide. At radius r it takes w(r) / P of the length."""
    t = math.tan(math.radians(30.0))
    n, groove = 4000, 0.0
    for i in range(n):
        r = rmin + (rmaj - rmin) * (i + 0.5) / n
        w = 0.5 * P + 2.0 * ((rp - r) if internal else (r - rp)) * t
        groove += 2.0 * math.pi * r * (w / P) * (rmaj - rmin) / n
    return groove * L


def case_partial_thread_and_nut():
    """A 12 mm shaft 30 mm long with a modelled M12x1.75 6g thread over its top 15 mm, and a
    30 x 30 x 10 block beside it with an 11 mm hole through, threaded M12x1.75 6H. Fusion's
    groove is a trapezoid from the diameters in threadInfo (its root deeper than SolidCraft's
    thread service cuts, 2 to 4 % more groove), and a thread that ends inside its face ends
    there square to the axis. The shaft is turned to the major diameter, the hole opened to the
    minor one, as both do."""
    L, R, HL = 30.0, 6.0, 15.0
    P = 1.75
    ext = (11.8335 / 2, 9.8365 / 2, 10.754 / 2)       # major, minor, pitch radius
    hole = (12.2265 / 2, 10.2735 / 2, 10.963 / 2)
    HR, B = 5.5, 30.0
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": R}],
          "constraints": [], "dimensions": [], "profile_count": 1}
    sk2 = {"name": "Sketch2", "plane": {"name": "XY", "kind": "ConstructionPlane"},
           "curves": [{"type": "line", "construction": False, "start": a, "end": b}
                      for a, b in (([20.0, -15.0], [50.0, -15.0]), ([50.0, -15.0], [50.0, 15.0]),
                                   ([50.0, 15.0], [20.0, 15.0]), ([20.0, 15.0], [20.0, -15.0]))]
           + [{"type": "circle", "construction": False, "center": [35.0, 0.0], "radius_mm": HR}],
           "constraints": [], "dimensions": [], "profile_count": 2}
    shaft0 = math.pi * R * R * L
    shaft1 = math.pi * ext[0] ** 2 * L - fusion_thread_groove(HL, P, *ext, internal=False)
    block0 = B * B * 10.0 - math.pi * HR * HR * 10.0
    block1 = (B * B * 10.0 - math.pi * hole[1] ** 2 * 10.0
              - fusion_thread_groove(10.0, P, *hole, internal=True))

    def body(name, v, box, faces):
        return {"name": name, "solid": True, "visible": True, "volume_mm3": v, "faces": faces,
                "bbox_mm": box}

    def cyl(name, o, r, z0, z1):
        return {"surface": {"type": "Cylinder", "origin": o, "axis": [0.0, 0.0, 1.0],
                            "radius_mm": r},
                "point": [o[0] + r, o[1], (z0 + z1) / 2], "body": name,
                "bbox_mm": [[o[0] - r, o[1] - r, z0], [o[0] + r, o[1] + r, z1]]}

    def flank(name, o, r, z0, z1):
        return {"surface": {"type": "NurbsSurface"}, "point": [o[0] - r, o[1], (z0 + z1) / 2],
                "body": name, "bbox_mm": [[o[0] - r, o[1] - r, z0], [o[0] + r, o[1] + r, z1]]}

    def thread(name, info, full, length=None):
        pr = {"type": "ThreadFeature", "name": name, "isFullLength": full, "isModeled": True,
              "isRightHanded": True,
              "threadInfo": dict({"_": "object", "type": "ThreadInfo", "isTapered": False,
                                  "threadDesignation": "M12x1.75", "threadPitch": P / 10,
                                  "threadAngle": 60.0, "threadType": "ISO Metric profile"},
                                 **info)}
        if length:
            pr["threadLength"] = {"_": "parameter", "expression": "{} mm".format(length),
                                  "value": length / 10}
            pr["threadOffset"] = {"_": "parameter", "expression": "0 mm", "value": 0.0}
        return pr

    def diameters(r):
        return {"majorDiameter": r[0] / 5, "minorDiameter": r[1] / 5, "pitchDiameter": r[2] / 5}
    s1 = body("Body1", shaft0, [[-R, -R, 0.0], [R, R, L]], 3)
    s2 = body("Body1", shaft1, [[-ext[0], -ext[0], 0.0], [ext[0], ext[0], L]], 7)
    b1 = body("Body2", block0, [[20.0, -15.0, 0.0], [50.0, 15.0, 10.0]], 7)
    b2 = body("Body2", block1, [[20.0, -15.0, 0.0], [50.0, 15.0, 10.0]], 9)
    tz = L - HL
    doc = design("PartialThreadAndNut", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk,
         "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "30 mm", "value_mm": L}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [0.0, 0.0], "area_mm2": math.pi * R * R}],
         "bodies_after": [s1],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"}, "body_count": 1,
               "bodies": [s1], "face_count": 1,
               "faces": [cyl("Body1", [0.0, 0.0, 0.0], R, 0.0, L)]}},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": sk2,
         "bodies_after": [s1]},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": [21.0, 0.0], "area_mm2": block0 / 10.0}],
         "bodies_after": [s1, b1],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude2"}, "body_count": 1,
               "bodies": [b1], "face_count": 1,
               "faces": [cyl("Body2", [35.0, 0.0, 0.0], HR, 0.0, 10.0)]}},
        {"index": 4, "name": "Thread1", "entity": "ThreadFeature", "suppressed": False,
         "bodies_after": [s2, b1],
         "x": {"props": thread("Thread1", dict(diameters(ext), isInternal=False,
                                                 threadClass="6g"), False, HL),
               "body_count": 1, "bodies": [s2], "face_count": 4, "faces": [
                   flank("Body1", [0.0, 0.0], ext[0], tz, L),
                   cyl("Body1", [0.0, 0.0, -1.0], ext[1], tz, L),
                   flank("Body1", [0.0, 0.0], ext[0], tz, L),
                   {"surface": {"type": "Plane", "origin": [0.0, 0.0, tz], "normal": [0, 0, 1]},
                    "point": [0.0, -5.5, tz], "body": "Body1",
                    "bbox_mm": [[-ext[0], -ext[0], tz], [ext[0], ext[0], tz]]}]}},
        {"index": 5, "name": "Thread2", "entity": "ThreadFeature", "suppressed": False,
         "bodies_after": [s2, b2],
         "x": {"props": thread("Thread2", dict(diameters(hole), isInternal=True,
                                                 threadClass="6H"), True),
               "body_count": 1, "bodies": [b2], "face_count": 3, "faces": [
                   flank("Body2", [35.0, 0.0], hole[1], 0.0, 10.0),
                   cyl("Body2", [35.0, 0.0, -2.0], hole[0], 0.0, 10.0),
                   flank("Body2", [35.0, 0.0], hole[1], 0.0, 10.0)]}}])
    return doc, shaft1 + block1, 6


def case_holes_on_sketch_points():
    """A 60 x 40 x 5 plate with one Hole feature of 6 mm through 30 mm on three sketch points:
    three holes, not only the one at the feature's `position`."""
    W, H, T = 60.0, 40.0, 5.0
    pts = [[15.0, 20.0, T], [30.0, 10.0, T], [45.0, 30.0, T]]
    vol = W * H * T - 3 * math.pi * 9.0 * T
    plate = {"name": "Body1", "solid": True, "visible": True, "faces": 6,
             "bbox_mm": [[0.0, 0.0, 0.0], [W, H, T]], "volume_mm3": W * H * T}
    drilled = dict(plate, faces=9, volume_mm3=vol)
    doc = design("HolesOnSketchPoints", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [drilled],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": pts[0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "6 mm",
                              "value": 0.6, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "30 mm", "value": 3.0,
                                               "unit": "mm"}},
             "holePositionDefinition": {
                 "_": "object", "type": "SketchPointsHolePositionDefinition",
                 "sketchPoints": {"_": "list", "type": "ObjectCollection", "count": 3,
                                  "items": [{"_": "sketch_point", "at": q[:2], "world": q,
                                             "sketch": "Sketch2"} for q in pts]}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}}])
    return doc, vol, 3


def case_tapped_hole_class_misc():
    """A 40 x 40 x 10 plate with an M12x1.75 tapped hole through, cosmetic, drilled as Fusion
    drills it: at the middle of the 6H class's minor diameter, 10.274 mm. SolidCraft refuses
    that drill for a bare M12 (10.106 to 10.2 mm) and takes it with the class."""
    W, T, D = 40.0, 10.0, 10.274
    vol = W * W * T - math.pi * (D / 2) ** 2 * T
    plate = {"name": "Body1", "solid": True, "visible": True, "faces": 6,
             "bbox_mm": [[0.0, 0.0, 0.0], [W, W, T]], "volume_mm3": W * W * T}
    doc = design("TappedHoleClassMisc", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, W), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, W / 2], "area_mm2": W * W}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [dict(plate, faces=7, volume_mm3=vol)],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 2,
             "position": {"_": "point", "mm": [20.0, 20.0, T]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "10.274 mm",
                              "value": D / 10, "unit": "mm"},
             "tappedHoleInfo": {"_": "object", "type": "ThreadInfo", "isInternal": True,
                                "threadClass": "6H", "threadDesignation": "M12x1.75",
                                "threadType": "ISO Metric profile"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "10 mm", "value": 1.0,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}}}}])
    return doc, vol, 3


def case_modelled_tapped_hole():
    """The plate of TappedHoleClass, its M12x1.75 6H hole drilled at the class's minor diameter
    (10.2735 mm) with the thread modelled: Fusion's groove (PartialThreadAndNut's nut) over the
    whole 10 mm, not a cosmetic thread."""
    W, T, P = 40.0, 10.0, 1.75
    hole = (12.2265 / 2, 10.2735 / 2, 10.963 / 2)
    vol = W * W * T - math.pi * hole[1] ** 2 * T - fusion_thread_groove(T, P, *hole, internal=True)
    plate = {"name": "Body1", "solid": True, "visible": True, "faces": 6,
             "bbox_mm": [[0.0, 0.0, 0.0], [W, W, T]], "volume_mm3": W * W * T}
    after = dict(plate, faces=9, volume_mm3=vol)

    def face(kind, r=None):
        f = {"surface": {"type": kind}, "point": [20.0 - hole[1], 20.0, 5.0], "body": "Body1",
             "bbox_mm": [[20.0 - hole[0], 20.0 - hole[0], 0.0], [20.0 + hole[0], 20.0 + hole[0], T]]}
        if r:
            f["surface"].update(origin=[20.0, 20.0, -3.0], axis=[0.0, 0.0, 1.0], radius_mm=r)
            f["point"] = [20.0 + r, 20.0, 5.0]
        return f
    info = {"_": "object", "type": "ThreadInfo", "isInternal": True, "isTapered": False,
            "isRightHanded": True, "threadClass": "6H", "threadDesignation": "M12x1.75",
            "threadType": "ISO Metric profile", "threadPitch": P / 10, "threadAngle": 60.0,
            "majorDiameter": hole[0] / 5, "minorDiameter": hole[1] / 5,
            "pitchDiameter": hole[2] / 5}
    doc = design("ModelledTappedHole", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, W), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, W / 2], "area_mm2": W * W}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [after],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 2,
             "position": {"_": "point", "mm": [20.0, 20.0, T]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "10.2735 mm",
                              "value": hole[1] / 5, "unit": "mm"},
             "tappedHoleInfo": info,
             "thread": {"_": "object", "type": "ThreadFeature", "isModeled": True,
                        "isFullLength": True},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "10 mm", "value": 1.0,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"}},
               "body_count": 1, "bodies": [after], "face_count": 3,
               "faces": [face("NurbsSurface"), face("Cylinder", hole[0]), face("NurbsSurface")]}}])
    return doc, vol, 3


def case_combine_keeps_apart():
    """Three 20 x 20 x 10 blocks in a row along x, at 0, 20 and 60 mm, joined by one Combine
    into the first: the second touches it and joins; the third touches nothing, and Fusion
    leaves it a body of its own under a new name (Body4)."""
    def block(name, x0, w=20.0):
        return {"name": name, "solid": True, "visible": True, "faces": 6,
                "bbox_mm": [[x0, 0.0, 0.0], [x0 + w, 20.0, 10.0]], "volume_mm3": w * 200.0}
    a, b, c = block("Body1", 0.0), block("Body2", 20.0), block("Body3", 60.0)
    ab, c4 = block("Body1", 0.0, 40.0), dict(c, name="Body4")
    steps = []
    made = []
    for i, (blk, x0) in enumerate(((a, 0.0), (b, 20.0), (c, 60.0))):
        made.append(blk)
        sk = "Sketch{}".format(i + 1)
        steps += [
            {"index": 2 * i, "name": sk, "entity": "Sketch", "suppressed": False,
             "sketch": sketch_rect(20.0, 20.0, name=sk, x0=x0), "bodies_after": list(made[:-1])},
            {"index": 2 * i + 1, "name": "Extrude{}".format(i + 1), "entity": "ExtrudeFeature",
             "suppressed": False, "distance": {"expression": "10 mm", "value_mm": 10.0},
             "operation": "3",
             "profiles": [{"sketch": sk, "point": [x0 + 10.0, 10.0], "area_mm2": 400.0}],
             "bodies_after": list(made)}]
    steps.append(
        {"index": 6, "name": "Combine1", "entity": "CombineFeature", "suppressed": False,
         "operation": "0", "bodies_after": [ab, c4],
         "x": {"props": {"type": "CombineFeature", "name": "Combine1", "operation": 0,
                         "isKeepToolBodies": False, "isNewComponent": False},
               "inputs": {"targetBody": {"_": "body", "body": a},
                          "toolBodies": {"_": "list", "type": "ObjectCollection", "count": 2,
                                         "items": [{"_": "body", "body": b},
                                                   {"_": "body", "body": c}]}}}})
    doc = design("CombineKeepsApart", [], steps)
    return doc, 12000.0, 7


def case_shell_two_bodies():
    """Two 40 x 20 x 10 blocks side by side (y 0 to 20 and 30 to 50), hollowed in one Shell of
    2 mm that opens both ends of each (x = 0 and x = 40): Fusion shells each body on its own;
    SolidCraft takes the faces of one body per shell."""
    TH = 2.0
    lo1, hi1 = (0.0, 0.0, 0.0), (40.0, 20.0, 10.0)
    lo2, hi2 = (0.0, 30.0, 0.0), (40.0, 50.0, 10.0)
    one, two = solid("Body1", lo1, hi1, 8000.0), solid("Body2", lo2, hi2, 8000.0)
    tube = 8000.0 - 40.0 * (20.0 - 2 * TH) * (10.0 - 2 * TH)
    one_s, two_s = dict(one, faces=8, volume_mm3=tube), dict(two, faces=8, volume_mm3=tube)

    def end(x, y, body):
        return {"_": "face", "face": {
            "surface": {"type": "Plane", "origin": [x, y, 5.0], "normal": [1.0 if x else -1.0, 0.0, 0.0]},
            "point": [x, y, 5.0], "area_mm2": 200.0, "body": body,
            "bbox_mm": [[x, y - 10.0, 0.0], [x, y + 10.0, 10.0]]}}
    ends = [end(0.0, 10.0, "Body1"), end(40.0, 10.0, "Body1"),
            end(0.0, 40.0, "Body2"), end(40.0, 40.0, "Body2")]
    doc = design("ShellTwoBodies", [], [
        box_step(0, "Box1", lo1, hi1, [one]),
        box_step(1, "Box2", lo2, hi2, [one, two], body="Body2"),
        {"index": 2, "name": "Shell1", "entity": "ShellFeature", "suppressed": False,
         "thickness": {"expression": "2 mm", "value_mm": TH},
         "bodies_after": [one_s, two_s],
         "x": {"props": {"type": "ShellFeature", "name": "Shell1", "isTangentChain": True},
               "body_count": 2, "bodies": [one_s, two_s],
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 4,
                                            "items": ends}}}}])
    return doc, 2 * tube, 3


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


def case_pipe_along_spline():
    """A round rod 2 mm across along a fitted spline, the parabola y = x^2/40 from x 0 to 40. The
    sketch holds a line and a spline before it, so the path is the sketch's second spline."""
    A, r = 40.0, 1.0
    u = 2.0 * A / 40.0       # slope at the end; length of y = x^2/40
    length = 10.0 * (u * math.sqrt(1 + u * u) + math.asinh(u))
    vol = math.pi * r * r * length

    def spline(tok, y0, n=33):
        pts = [[A * k / (n - 1.0), (A * k / (n - 1.0)) ** 2 / 40.0 + y0] for k in range(n)]
        return {"type": "fitted_spline", "construction": False, "token": tok,
                "points": [pts[0], pts[n // 2], pts[-1]], "samples": pts}
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "line", "construction": False, "token": "t1",
                      "start": [0.0, -20.0], "end": [40.0, -20.0]},
                     spline("t2", -10.0), spline("t3", 0.0)],
          "constraints": [], "dimensions": [], "profile_count": 0}
    c, sn = 1 / math.sqrt(1 + u * u), u / math.sqrt(1 + u * u)
    doc = design("PipeAlongSpline", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk,
         "bodies_after": []},
        {"index": 1, "name": "Pipe1", "entity": "PipeFeature", "suppressed": False, "operation": 3,
         "bodies_after": [{"name": "Body1", "solid": True, "visible": True, "volume_mm3": vol,
                           "bbox_mm": [[0.0, -r, -r], [A + r * sn, A + r * c, r]]}],
         "x": {"props": {"type": "PipeFeature", "name": "Pipe1", "isHollow": False,
                         "sectionType": 0, "operation": 3,
                         "distanceOne": {"_": "parameter", "expression": "1", "value": 1.0},
                         "sectionSize": {"_": "parameter", "expression": "2 mm", "value": 0.2}},
               "body_count": 1,
               "inputs": {"path": {"_": "list", "type": "Path", "count": 1, "items": [
                   {"_": "object", "type": "PathEntity",
                    "entity": {"_": "sketch_entity", "type": "SketchFittedSpline", "token": "t3",
                               "sketch": "Sketch1"}}]}}}}])
    return doc, vol, 2


def case_swept_edge_bead():
    """A 40 x 20 x 10 block with a 3 x 3 square bead swept along its top back edge, the square
    drawn on the plane x = 0 against the block's back face and joined to it."""
    W, D, T, s = 40.0, 20.0, 10.0, 3.0

    def body(v, faces, y1):
        return {"name": "Body1", "solid": True, "visible": True, "volume_mm3": v, "faces": faces,
                "bbox_mm": [[0.0, 0.0, 0.0], [W, y1, T]]}
    sk2 = sketch_rect(s, s, name="Sketch2", x0=D, y0=T - s)
    sk2["plane"] = {"name": "Plane1", "kind": "ConstructionPlane"}
    sk2["transform"] = [0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
                        0.0, 0.0, 0.0, 1.0]
    vol = W * D * T + s * s * W
    edge = {"_": "edge", "edge": {"point": [W / 2, D, T], "length_mm": W, "curve": "Line3D",
                                  "ends": [[0.0, D, T], [W, D, T]], "body": "Body1"}}
    doc = design("SweptEdgeBead", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, D), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, D / 2], "area_mm2": W * D}],
         "bodies_after": [body(W * D * T, 6, D)]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": sk2,
         "bodies_after": [body(W * D * T, 6, D)]},
        {"index": 3, "name": "Sweep1", "entity": "SweepFeature", "suppressed": False,
         "operation": "0",
         "profiles": [{"sketch": "Sketch2", "point": [D + s / 2, T - s / 2], "area_mm2": s * s}],
         "bodies_after": [body(vol, 8, D + s)],
         "x": {"props": {"type": "SweepFeature", "name": "Sweep1", "isSolid": True,
                         "operation": 0, "orientation": 1, "profileScaling": 0,
                         "guideSurfaces": {"_": "list", "type": "BRepFaceVector", "count": 0,
                                           "items": []},
                         "taperAngle": {"_": "parameter", "expression": "0.0 deg", "value": 0.0},
                         "twistAngle": {"_": "parameter", "expression": "0.0 deg", "value": 0.0}},
               "inputs": {"path": {"_": "list", "type": "Path", "count": 1,
                                   "items": [{"_": "object", "type": "PathEntity",
                                              "entity": edge, "isOpposedToEntity": False}]}}}}])
    return doc, vol, 4


def case_path_pattern_slots():
    """A 60 x 20 x 5 plate with a 2 x 10 slot 2 mm deep in its underside at x = 10, repeated
    along the plate's front bottom edge (recorded from x = 60 to x = 0, the pattern flipped to run from x = 0): its
    start point is the slot's place on the edge, and the last of 4 stands 46 mm from the start,
    so the slots are at 10, 22, 34 and 46 mm."""
    W, D, T = 60.0, 20.0, 5.0
    slot = 2.0 * 10.0 * 2.0

    def body(v, faces):
        return {"name": "Body1", "solid": True, "visible": True, "volume_mm3": v,
                "faces": faces, "bbox_mm": [[0.0, 0.0, 0.0], [W, D, T]]}

    def walls(dx):
        return [{"surface": {"type": "Plane"}, "point": [q[0] + dx, q[1], q[2]], "body": "Body1"}
                for q in ([9.0, 10.0, 1.0], [11.0, 10.0, 1.0], [10.0, 5.0, 1.0],
                          [10.0, 15.0, 1.0], [10.0, 10.0, 2.0])]
    copies = [f for k in (1, 2, 3) for f in walls(12.0 * k)]
    path = {"_": "list", "type": "Path", "count": 1, "items": [{
        "_": "object", "type": "PathEntity", "isOpposedToEntity": False,
        "entity": {"_": "edge", "edge": {"point": [W / 2, 0.0, 0.0], "length_mm": W,
                                         "curve": "Line3D", "ends": [[W, 0.0, 0.0], [0.0, 0.0, 0.0]],
                                         "body": "Body1"}}}]}
    doc = design("PathPatternSlots", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, D), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, D / 2], "area_mm2": W * D}],
         "bodies_after": [body(W * D * T, 6)]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(2.0, 10.0, name="Sketch2", x0=9.0, y0=5.0),
         "bodies_after": [body(W * D * T, 6)]},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "2 mm", "value_mm": 2.0}, "operation": "1",
         "profiles": [{"sketch": "Sketch2", "point": [10.0, 10.0], "area_mm2": 20.0}],
         "bodies_after": [body(W * D * T - slot, 11)],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude2"}, "body_count": 1,
               "face_count": 5, "faces": walls(0.0)}},
        {"index": 4, "name": "PathPattern1", "entity": "PathPatternFeature", "suppressed": False,
         "bodies_after": [body(W * D * T - 4 * slot, 26)],
         "x": {"props": {"type": "PathPatternFeature", "name": "PathPattern1",
                         "distance": {"_": "parameter", "expression": "46 mm", "value": 4.6},
                         "quantity": {"_": "parameter", "expression": "4", "value": 4.0},
                         "isFlipDirection": True, "isOrientationAlongPath": False,
                         "isSymmetric": False, "patternDistanceType": 0,
                         "startPoint": 50.0 / 60.0, "path": path,
                         "suppressedElementsIds": {"_": "object", "type": "tuple"}},
               "body_count": 1, "face_count": len(copies), "faces": copies,
               "inputs": {"path": path,
                          "inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "object", "type": "ExtrudeFeature",
                                                       "name": "Extrude2"}]}}}}])
    return doc, W * D * T - 4 * slot, 5


def case_contour_flange_ring():
    """A sheet 2 mm thick and 10 mm high bent round three quarters of a circle of 20 mm inner
    radius (a contour flange on one arc; Fusion records neither the rule nor the profile)."""
    r, t, h = 20.0, 2.0, 10.0
    th = 1.5 * math.pi
    vol = (((r + t) ** 2 - r ** 2) / 2.0) * th * h
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                        0.0, 0.0, 0.0, 1.0],
          "curves": [{"type": "arc", "construction": False, "token": "t1", "center": [0.0, 0.0],
                      "start": [r, 0.0], "end": [0.0, -r], "radius_mm": r}],
          "constraints": [], "dimensions": [], "profile_count": 0}
    caps = [{"surface": {"type": "Plane", "origin": [r + t / 2, 0.0, h / 2], "normal": [0.0, -1.0, 0.0]},
             "point": [r + t / 2, 0.0, h / 2], "area_mm2": t * h, "body": "Body1",
             "bbox_mm": [[r, 0.0, 0.0], [r + t, 0.0, h]]},
            {"surface": {"type": "Plane", "origin": [0.0, -r - t / 2, h / 2], "normal": [-1.0, 0.0, 0.0]},
             "point": [0.0, -r - t / 2, h / 2], "area_mm2": t * h, "body": "Body1",
             "bbox_mm": [[0.0, -r - t, 0.0], [0.0, -r, h]]}]
    after = [{"name": "Body1", "solid": True, "visible": True, "volume_mm3": vol, "faces": 6,
              "bbox_mm": [[-r - t, -r - t, 0.0], [r + t, r + t, h]]}]
    doc = design("ContourFlangeRing", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk,
         "bodies_after": []},
        {"index": 1, "name": "ContourFlange1", "entity": "FlangeFeature", "suppressed": False,
         "bodies_after": after,
         "x": {"props": {"type": "FlangeFeature", "name": "ContourFlange1", "definitionType": 3,
                         "definition": {"_": "object", "type": "ContourFlangeFeatureDefinition",
                                        "direction": 0, "orientation": 0,
                                        "distance": {"_": "parameter", "expression": "10 mm",
                                                     "value": 1.0},
                                        "profiles": {"_": "list", "type": "ProfileVector",
                                                     "count": 1, "items": [{"_": "profile"}]}}},
               "body_count": 1, "face_count": len(caps), "faces": caps}}])
    return doc, vol, 2


def case_joint_moves_block():
    """A block in a component, placed by a joint 12 mm along X and 4 mm up, then a second joint
    that moves nothing: the first moves the block's bodies, the second is carried."""
    def body(dx, dz):
        return {"name": "Body1", "component": "Block", "solid": True, "visible": True,
                "faces": 6, "volume_mm3": 3000.0,
                "bbox_mm": [[dx, 0.0, dz], [dx + 20.0, 15.0, dz + 10.0]],
                "center_of_mass": [dx + 10.0, 7.5, dz + 5.0], "pick": [dx + 10.0, 7.5, dz + 10.0]}
    sk = sketch_rect(20.0, 15.0)
    sk["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]

    def joint(i, after):
        return {"index": i, "name": "Joint{}".format(i), "entity": "Joint", "suppressed": False,
                "bodies_after": [after], "x": {"props": {"type": "Joint", "name": "Joint{}".format(i)}}}
    doc = design("JointMovesBlock", [], [
        {"index": 0, "name": "Block:1", "entity": "Occurrence", "component": "Block",
         "full_path": "Block:1", "bodies": 0, "bodies_after": [],
         "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                       0.0, 0.0, 0.0, 1.0]},
        {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "parent_component": "Block", "sketch": sk, "bodies_after": []},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "parent_component": "Block",
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [10.0, 7.5], "area_mm2": 300.0,
                       "centroid_model": [10.0, 7.5, 0.0]}],
         "bodies_after": [body(0.0, 0.0)],
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1"},
               "body_count": 1, "bodies": [body(0.0, 0.0)]}},
        joint(3, body(12.0, 4.0)), joint(4, body(12.0, 4.0))])
    doc["components"] = [{"name": "JointMovesBlock"}, {"name": "Block"}]
    return doc, 3000.0, 5
def case_text_token_changed():
    """A sketch that holds one text, extruded 5 mm. The text's outline (an invented letter "I", a
    10 x 20 bar) is recorded with the sketch; the extrude names the text by a different token,
    as Fusion's unstable entity tokens do, and is found by its words."""
    W, H, T = 10.0, 20.0, 5.0
    c = [[2.0, 3.0], [2.0 + W, 3.0], [2.0 + W, 3.0 + H], [2.0, 3.0 + H]]
    outline = [{"type": "Line3D", "start": c[i] + [0.0], "end": c[(i + 1) % 4] + [0.0]}
               for i in range(4)]
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [], "points": [{"token": "o1", "at": [0.0, 0.0]}], "constraints": [],
          "dimensions": [], "profile_count": 1,
          "texts": [{"token": "text-token-at-sketch-read", "text": "I", "index": 0,
                     "outline_count": 4, "outline": outline}]}
    doc = design("TextTokenChanged", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "kind": "text",
                       "text_token": "text-token-at-feature-read", "text": "I"}]}])
    return doc, W * H * T, 2


def case_split_tool_unread():
    """A 40 x 20 x 10 block split in two at x = 15. Fusion would not give the splitting tool
    (it reads None), but the two faces the split made lie in one plane: the block is split
    along it into a 15 mm and a 25 mm piece."""
    blk = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    left, right = solid("Body1", (0, 0, 0), (15, 20, 10), 3000.0), \
        solid("Body2", (15, 0, 0), (40, 20, 10), 5000.0)
    cut = [{"surface": {"type": "Plane", "origin": [15.0, 10.0, 5.0], "normal": [s, 0.0, 0.0]},
            "point": [15.0, 10.0, 5.0], "area_mm2": 200.0, "body": b,
            "bbox_mm": [[15.0, 0.0, 0.0], [15.0, 20.0, 10.0]]} for s, b in ((1.0, "Body1"),
                                                                            (-1.0, "Body2"))]
    doc = design("SplitToolUnread", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [blk]),
        {"index": 1, "name": "Split1", "entity": "SplitBodyFeature", "suppressed": False,
         "bodies_after": [left, right],
         "x": {"props": {"type": "SplitBodyFeature", "isSplittingToolExtended": True},
               "inputs": {"splitBodies": {"_": "list", "type": "ObjectCollection", "count": 1,
                                          "items": [{"_": "body", "body": blk}]},
                          "input_errors": {"splittingTool": "None"}},
               "body_count": 2, "face_count": 2, "faces": cut}}])
    return doc, 8000.0, 2


def case_delete_round_face():
    """A 40 x 20 x 10 block with its top front edge rounded (r 3 mm), then Delete Face on that
    round: Fusion heals the body and the sharp edge is back, so the block is whole again. The
    deleted face is recorded before the step (schema 28) by a point on it."""
    R = 3.0
    lost = (R * R - math.pi * R * R / 4.0) * 40.0
    blk = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    rounded = dict(blk, faces=7, volume_mm3=8000.0 - lost)
    on_round = [20.0, R - R / math.sqrt(2.0), 10.0 - R + R / math.sqrt(2.0)]
    face = {"surface": {"type": "Cylinder", "origin": [0.0, R, 10.0 - R], "axis": [1.0, 0.0, 0.0],
                        "radius_mm": R},
            "point": on_round, "area_mm2": math.pi * R / 2.0 * 40.0, "body": "Body1",
            "bbox_mm": [[0.0, 0.0, 10.0 - R], [40.0, R, 10.0]]}
    doc = design("DeleteRoundFace", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [blk]),
        {"index": 1, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "radius": {"expression": "3 mm", "value_mm": R}, "edge_count": 1,
         "edge_points": [[20.0, 0.0, 10.0]], "bodies_after": [rounded]},
        {"index": 2, "name": "DeleteFace1", "entity": "DeleteFaceFeature", "suppressed": False,
         "bodies_after": [blk],
         "x": {"props": {"type": "DeleteFaceFeature"}, "body_count": 1,
               "inputs": {"deletedFaces": {"_": "list", "type": "BRepFaces", "count": 1,
                                           "items": [{"_": "face", "face": face}]}}}}])
    return doc, 8000.0, 3


def case_mirrored_boss():
    """A 40 x 20 x 10 block with a 5 x 5 x 5 boss joined on top near one end, and a mirror of
    the boss's extrude (a mirror of features, not of bodies) about the block's middle (x = 20):
    the second boss joins the block too, one body of 8250 mm3."""
    blk = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    one = dict(solid("Body1", (0, 0, 0), (40, 20, 15), 8125.0), faces=11)
    two = dict(solid("Body1", (0, 0, 0), (40, 20, 15), 8250.0), faces=16)
    doc = design("MirroredBoss", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [blk]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": dict(sketch_rect(5.0, 5.0, name="Sketch2", x0=5.0, y0=5.0),
                        plane={"name": "XY", "kind": "ConstructionPlane"})},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "15 mm", "value_mm": 15.0}, "operation": "0",
         "profiles": [{"sketch": "Sketch2", "point": [7.5, 7.5], "area_mm2": 25.0}],
         "bodies_after": [one]},
        {"index": 4, "name": "Mirror1", "entity": "MirrorFeature", "suppressed": False,
         "bodies_after": [two],
         "x": {"props": {"type": "MirrorFeature", "isCombine": False,
                         "mirrorPlane": {"_": "construction_plane", "name": "Plane1",
                                         "origin": [20.0, 0.0, 0.0], "normal": [1.0, 0.0, 0.0]}},
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "object", "type": "ExtrudeFeature",
                                                       "name": "Extrude2", "timeline_index": 3}]}}}}])
    return doc, 8250.0, 5


def case_mirror_plane_from_copy():
    """A 10 x 10 x 10 cube at x 0..10 mirrored as a body about x = 20, the mirror plane not
    readable (as one Fusion mirror's plane raised): the plane comes from the copy's transform,
    a reflection x -> 40 - x (row-major, centimetres). Two cubes, 2000 mm3."""
    cube = solid("Body1", (0, 0, 0), (10, 10, 10), 1000.0)
    copy = solid("Body2", (30, 0, 0), (40, 10, 10), 1000.0)
    ident = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    refl = [-1.0, 0.0, 0.0, 4.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design("MirrorPlaneFromCopy", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (10.0, 10.0, 10.0), [cube]),
        {"index": 1, "name": "Mirror1", "entity": "MirrorFeature", "suppressed": False,
         "bodies_after": [cube, copy],
         "x": {"props": {"type": "MirrorFeature", "isCombine": False},
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "body", "body": cube}]},
                          "input_errors": {"mirrorPlane": "RuntimeError: (invented)"}},
               "elements": {"count": 2, "items": [
                   {"id": 1, "suppressed": False, "transform": {"_": "matrix", "row_major_cm": ident}},
                   {"id": 2, "suppressed": False, "transform": {"_": "matrix", "row_major_cm": refl}}]}}}])
    return doc, 2000.0, 2
def case_divide_by_length():
    """A 30 x 20 plate whose thickness is "(12 / 2 mm) * 1 mm * 1 mm": Fusion reads "2 mm" as
    one quantity, 12 / (2 mm), so the thickness is 6 mm (a length, not a volume)."""
    W, H, T = 30.0, 20.0, 6.0
    plate = solid("Body1", (0, 0, 0), (W, H, T), W * H * T)
    doc = design("DivideByLength", [
        {"name": "thk", "expression": "( 12 / 2 mm ) * 1 mm * 1 mm", "unit": "mm",
         "value": 0.6, "comment": ""}], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "( 12 / 2 mm ) * 1 mm * 1 mm", "value_mm": T},
         "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [plate]}])
    return doc, W * H * T, 2



def case_turned_box():
    """A 3 x 7 x 8 box primitive turned 30 degrees about X, centred at (10, 20, 30)."""
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    axes = [[1.0, 0.0, 0.0], [0.0, c, s], [0.0, -s, c]]
    size, ctr = [3.0, 7.0, 8.0], [10.0, 20.0, 30.0]
    corners = [[ctr[k] + sum(sx * size[i] / 2 * axes[i][k] for i, sx in enumerate(sg))
                for k in range(3)]
               for sg in [(a, b, d) for a in (-1, 1) for b in (-1, 1) for d in (-1, 1)]]
    faces = []
    for i in range(3):
        for sign in (-1.0, 1.0):
            n = [sign * v for v in axes[i]]
            o = [ctr[k] + n[k] * size[i] / 2 for k in range(3)]
            pts = [q for q in corners
                   if abs(sum((q[k] - o[k]) * n[k] for k in range(3))) < 1e-9]
            j, m = [t for t in range(3) if t != i]
            faces.append({"surface": {"type": "Plane", "origin": o, "normal": n}, "point": o,
                          "area_mm2": size[j] * size[m], "body": "Body1",
                          "bbox_mm": [[min(q[k] for q in pts) for k in range(3)],
                                      [max(q[k] for q in pts) for k in range(3)]]})
    box = solid("Body1", [min(q[k] for q in corners) for k in range(3)],
                [max(q[k] for q in corners) for k in range(3)], 168.0)
    doc = design("TurnedBox", [], [
        {"index": 0, "name": "Box1", "entity": "BoxFeature", "suppressed": False,
         "bodies_after": [box],
         "x": {"props": {"type": "BoxFeature", "name": "Box1"}, "face_count": 6, "faces": faces}}])
    return doc, 168.0, 1


def case_cylinder_merges_tubes():
    """Two rods (radius 2, along X, from 0 to 12 and from 28 to 40) joined by a cylinder of
    radius 5 from 10 to 30 into one body. Fusion lists the rods' faces among the cylinder's:
    the cylinder is read from its own wall and the caps within it."""
    def rod(x0, x1, name):
        return {"surface": {"type": "Cylinder", "origin": [x0, 0.0, 0.0], "axis": [1.0, 0.0, 0.0],
                            "radius_mm": 2.0},
                "point": [(x0 + x1) / 2, 0.0, 2.0], "area_mm2": 4 * math.pi * (x1 - x0),
                "body": name, "bbox_mm": [[x0, -2.0, -2.0], [x1, 2.0, 2.0]]}

    def disc(x, sign, r, name, hole=0.0):
        return {"surface": {"type": "Plane", "origin": [x, 0.0, 0.0], "normal": [sign, 0.0, 0.0]},
                "point": [x, 0.0, r - 0.1], "area_mm2": math.pi * (r * r - hole * hole),
                "body": name, "bbox_mm": [[x, -r, -r], [x, r, r]]}

    def rod_step(i, x0, x1, name, before):
        b = solid(name, (x0, -2, -2), (x1, 2, 2), 4 * math.pi * (x1 - x0), faces=3)
        return {"index": i, "name": "Rod{}".format(i + 1), "entity": "CylinderFeature",
                "suppressed": False, "bodies_after": before + [b],
                "x": {"props": {"type": "CylinderFeature"}, "face_count": 3,
                      "faces": [rod(x0, x1, name), disc(x0, -1.0, 2.0, name),
                                disc(x1, 1.0, 2.0, name)]}}, b
    s0, a = rod_step(0, 0.0, 12.0, "Body1", [])
    s1, b = rod_step(1, 28.0, 40.0, "Body2", [a])
    vol = 4 * math.pi * 20.0 + 25 * math.pi * 20.0
    joined = solid("Body1", (0, -5, -5), (40, 5, 5), vol, faces=9)
    big = {"surface": {"type": "Cylinder", "origin": [20.0, 0.0, 0.0], "axis": [1.0, 0.0, 0.0],
                       "radius_mm": 5.0},
           "point": [20.0, 0.0, 5.0], "area_mm2": 10 * math.pi * 20.0, "body": "Body1",
           "bbox_mm": [[10.0, -5.0, -5.0], [30.0, 5.0, 5.0]]}
    faces = [big, disc(10.0, -1.0, 5.0, "Body1", 2.0), disc(30.0, 1.0, 5.0, "Body1", 2.0),
             rod(0.0, 10.0, "Body1"), rod(30.0, 40.0, "Body1"),
             disc(0.0, -1.0, 2.0, "Body1"), disc(40.0, 1.0, 2.0, "Body1")]
    doc = design("CylinderMergesTubes", [], [s0, s1, {
        "index": 2, "name": "CylinderPrimitive3", "entity": "CylinderFeature", "suppressed": False,
        "bodies_after": [joined],
        "x": {"props": {"type": "CylinderFeature"}, "face_count": len(faces), "faces": faces}}])
    return doc, vol, 3


def case_cut_two_overlapping():
    """A pocket 20 x 4 x 6 cut by a box through a 40 x 20 x 10 block and a 10 x 10 x 20 post
    that stands through it as a body of its own: both lose the space they share, so together they
    lose more than the box holds."""
    a = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    b = solid("Body2", (15, 5, -5), (25, 15, 15), 2000.0)
    lo, hi = (10.0, 8.0, 2.0), (30.0, 12.0, 8.0)
    faces = [dict(f, body="Body1") for f in box_step(0, "x", lo, hi, [])["x"]["faces"]]
    for k, at in ((1, 8.0), (1, 12.0), (2, 2.0), (2, 8.0)):
        bb = [[15.0, 8.0, 2.0], [25.0, 12.0, 8.0]]
        bb[0][k] = bb[1][k] = at
        faces.append(dict(plane_face(k, at, bb, body="Body2")))
    a_cut, b_cut = dict(a, faces=12, volume_mm3=8000.0 - 480.0), \
        dict(b, faces=10, volume_mm3=2000.0 - 240.0)
    doc = design("CutTwoOverlapping", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [a]),
        box_step(1, "Box2", (15.0, 5.0, -5.0), (25.0, 15.0, 15.0), [a, b], body="Body2"),
        {"index": 2, "name": "Box3", "entity": "BoxFeature", "suppressed": False,
         "bodies_after": [a_cut, b_cut],
         "x": {"props": {"type": "BoxFeature", "name": "Box3"}, "face_count": len(faces),
               "faces": faces}}])
    return doc, 8000.0 - 480.0 + 2000.0 - 240.0, 3


def body_rec(b, component="Part"):
    return {"_": "body", "body": dict(b, component=component)}


def case_same_name_join():
    """Two blocks of one name in one component (as a split leaves its halves), 40 x 20 x 10 and
    20 x 20 x 10 side by side, joined: the target and the tool are told apart by shape."""
    left = solid("Body1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), 8000.0)
    right = solid("Body1", (40.0, 0.0, 0.0), (60.0, 20.0, 10.0), 4000.0)
    whole = solid("Body1", (0.0, 0.0, 0.0), (60.0, 20.0, 10.0), 12000.0)
    doc = design("SameNameJoin", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [left]),
        box_step(1, "Box2", (40.0, 0.0, 0.0), (60.0, 20.0, 10.0), [left, right]),
        {"index": 2, "name": "Combine1", "entity": "CombineFeature", "suppressed": False,
         "operation": "0", "bodies_after": [whole],
         "x": {"props": {"type": "CombineFeature", "name": "Combine1", "operation": 0,
                         "isKeepToolBodies": False, "isNewComponent": False},
               "inputs": {"targetBody": body_rec(right),
                          "toolBodies": {"_": "list", "type": "ObjectCollection", "count": 1,
                                         "items": [body_rec(left)]}}}}])
    return doc, 12000.0, 3


def case_tapped_hole_class():
    """A 40 x 40 x 20 block with an M12x1.75 6H tapped hole 6.1 mm deep, flat bottomed, its thread
    cosmetic. Fusion drills it at the middle of the class's minor diameter, 10.274 mm; SolidCraft
    takes that drill only with the class (without, M12 allows 10.106 to 10.2 mm)."""
    D, depth = 10.274, 6.1
    block = solid("Body1", (0.0, 0.0, 0.0), (40.0, 40.0, 20.0), 32000.0)
    tapped = dict(block, faces=8, volume_mm3=32000.0 - math.pi * (D / 2) ** 2 * depth)
    info = {"_": "object", "type": "ThreadInfo", "isInternal": True, "isRightHanded": True,
            "isTapered": False, "majorDiameter": 1.22265, "minorDiameter": D / 10,
            "threadClass": "6H", "threadDesignation": "M12x1.75", "threadPitch": 0.175,
            "threadType": "ISO Metric profile"}
    doc = design("TappedHoleClass", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 40.0, 20.0), [block]),
        {"index": 1, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [tapped],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 2,
             "position": {"_": "point", "mm": [20.0, 20.0, 20.0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "10.274 mm",
                              "value": D / 10, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "6.1 mm", "value": 0.61,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "180 deg",
                          "value": 3.14159265, "unit": "deg"},
             "tappedHoleInfo": info,
             "thread": {"_": "object", "type": "ThreadFeature", "name": "Hole1-Thread1",
                        "isFullLength": True, "isModeled": False}}}}])
    return doc, tapped["volume_mm3"], 2


def case_scale_at_sketch_point():
    """A 20 x 20 x 10 block scaled by 0.5 across X and Y about a sketch point at its corner."""
    block = solid("Body1", (0.0, 0.0, 0.0), (20.0, 20.0, 10.0), 4000.0)
    small = solid("Body1", (0.0, 0.0, 0.0), (10.0, 10.0, 10.0), 1000.0)

    def factor(name, v):
        return {"_": "parameter", "name": name, "expression": str(v), "value": v, "unit": ""}
    doc = design("ScaleAtSketchPoint", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (20.0, 20.0, 10.0), [block]),
        {"index": 1, "name": "Scale1", "entity": "ScaleFeature", "suppressed": False,
         "bodies_after": [small],
         "x": {"props": {"type": "ScaleFeature", "name": "Scale1", "isUniform": False,
                         "xScale": factor("d1", 0.5), "yScale": factor("d2", 0.5),
                         "zScale": factor("d3", 1)},
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [body_rec(block)]},
                          "point": {"_": "sketch_point", "at": [0.0, 0.0],
                                    "world": [0.0, 0.0, 0.0], "sketch": "Sketch1"}}}}])
    return doc, 1000.0, 2


def case_face_pattern():
    """A 60 x 20 x 10 plate with a 6 mm hole drilled through at (10, 10), and a pattern of the
    hole's wall (a pattern of faces), 3 along X 20 mm apart: SolidCraft patterns the hole."""
    plate = solid("Body1", (0, 0, 0), (60, 20, 10), 12000.0)
    hole = math.pi * 9.0 * 10.0
    wall = {"surface": {"type": "Cylinder", "origin": [10.0, 10.0, 0.0], "axis": [0.0, 0.0, 1.0],
                        "radius_mm": 3.0},
            "point": [13.0, 10.0, 5.0], "area_mm2": 60 * math.pi, "body": "Body1",
            "bbox_mm": [[7.0, 7.0, 0.0], [13.0, 13.0, 10.0]]}
    doc = design("FacePattern", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (60.0, 20.0, 10.0), [plate]),
        {"index": 1, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [dict(plate, faces=7, volume_mm3=12000.0 - hole)],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [10.0, 10.0, 10.0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "6 mm",
                              "value": 0.6, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "ThroughAllExtentDefinition"}},
               "face_count": 1, "faces": [wall]}},
        {"index": 2, "name": "R-Pattern1", "entity": "RectangularPatternFeature",
         "suppressed": False,
         "bodies_after": [dict(plate, faces=9, volume_mm3=12000.0 - 3 * hole)],
         "x": {"props": {"type": "RectangularPatternFeature", "name": "R-Pattern1",
                         "directionOne": {"_": "vector", "v": [1.0, 0.0, 0.0]},
                         "directionTwo": {"_": "vector", "v": [0.0, 1.0, 0.0]},
                         "distanceOne": {"_": "parameter", "expression": "20 mm", "value": 2.0},
                         "distanceTwo": {"_": "parameter", "expression": "0 mm", "value": 0.0},
                         "quantityOne": {"_": "parameter", "expression": "3", "value": 3.0},
                         "quantityTwo": {"_": "parameter", "expression": "1", "value": 1.0},
                         "isSymmetricInDirectionOne": False, "isSymmetricInDirectionTwo": False,
                         "patternDistanceType": 1, "patternEntityType": 0},
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "face", "face": wall}]}}}}])
    return doc, 12000.0 - 3 * hole, 3
def _region_sketch(curves, count, name="Sketch1"):
    return {"name": name, "plane": {"name": "XY", "kind": "ConstructionPlane"},
            "constraints": [], "dimensions": [], "profile_count": count, "curves": curves}


def _line(a, b, cons=False):
    return {"type": "line", "construction": cons, "start": a, "end": b}


def _prof(area, c, name="Sketch1"):
    return {"sketch": name, "point": list(c), "centroid_model": [c[0], c[1], 0.0], "area_mm2": area}


def _extrude_regions(name, curves, count, profs, T):
    return design(name, [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": _region_sketch(curves, count)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "{} mm".format(T), "value_mm": T}, "operation": "3",
         "profiles": profs}])


def case_noisy_corners():
    """A 16 x 20 plate split down the middle by a line through the centres of two circles that
    touch its sides at the corners, with Fusion's noise in the positions (a few 1e-7 mm). Fusion
    finds its 8 regions; the engine loses one of the quarters there, and the plate's 6 regions
    were picked by points two of which fell in one region. Redrawn at 1e-6 mm they meet."""
    X0, X1, Y0, Y1, cx = 2.4e-7, 16.00000024, 3.5e-7, 20.00000035, 8.0 - 4.5e-8
    curves = [_line([X0, Y0], [X1, Y0]), _line([X1, Y0], [X1, Y1]), _line([X1, Y1], [X0, Y1]),
              _line([X0, Y1], [X0, Y0]), _line([cx, 0.0], [cx, 20.0])] + \
             [{"type": "circle", "construction": False, "center": [cx, y], "radius_mm": 8.0}
              for y in (0.0, 20.0)]
    q, g = 16.0 * math.pi, 32.0 / (3.0 * math.pi)        # a quarter disc r 8, its centroid offset
    mid = 160.0 - 2.0 * q                               # a half of the plate between the quarters
    mx = (160.0 * 4.0 - 2.0 * q * (8.0 - g)) / mid     # the left half's centroid
    profs = []
    for sx in (-1.0, 1.0):
        profs += [_prof(q, (8.0 + sx * g, g)), _prof(q, (8.0 + sx * g, 20.0 - g)),
                  _prof(mid, (mx if sx < 0 else 16.0 - mx, 10.0))]
    return _extrude_regions("NoisyCorners", curves, 8, profs, 5.0), 320.0 * 5.0, 2


def case_side_drawn_twice():
    """A pocket outline against the right side of a plate, its side drawn once whole and again
    in two pieces (with Fusion's 0.0005 mm between them), and a line across the pocket from the
    end of a piece. The engine loses both halves of the pocket; with the pieces drawn as
    construction (the side is there whole) it finds them as Fusion does."""
    curves = [_line([0.0, 0.0], [20.0, 0.0]), _line([20.0, 0.0], [20.0, 30.0]),
              _line([20.0, 30.0], [0.0, 30.0]), _line([0.0, 30.0], [0.0, 0.0]),
              _line([20.0, 10.0], [14.0, 10.0]), _line([14.0, 10.0], [14.0, 16.0]),
              _line([14.0, 16.0], [20.0, 16.0]),
              _line([20.0, 10.0], [20.0, 13.0]), _line([20.0, 13.0005], [20.0, 16.0]),
              _line([20.0, 13.0005], [14.0, 13.0005])]
    low = 6.0 * 3.0005
    profs = [_prof(low, (17.0, 10.0 + 3.0005 / 2.0))]
    return _extrude_regions("SideDrawnTwice", curves, 3, profs, 4.0), low * 4.0, 2


def case_spline_ring():
    """A square loop of two splines (a superellipse, 40 control points each) 0.02 mm inside a
    square, and the thin ring between them extruded. Drawn as fit splines through 33 of Fusion's
    samples the loop crosses the square and the ring breaks up into 8 regions; the ring's centroid
    is the loop's centre, so its point picked the inside. Drawn from the control points (the
    engine can draw them exactly) the ring is one region again."""
    N, R, P, H = 40, 15.0, 30.0, 15.02
    curves, fine = [], []
    for t0 in (-math.pi / 2.0, math.pi / 2.0):
        cps = []
        for k in range(N):
            th = t0 + math.pi * k / (N - 1)
            c, s = math.cos(th), math.sin(th)
            r = R / ((abs(c) ** P + abs(s) ** P) ** (1.0 / P))
            cps.append([20.0 + r * c, 20.0 + r * s])
        knots = [0.0] * 4 + [k / float(N - 3) for k in range(1, N - 3)] + [1.0] * 4
        pts = [_bspline(cps, knots, 3, u / 3999.0) for u in range(4000)]
        fine += pts[:-1]
        samples = [[round(c, 9) for c in _bspline(cps, knots, 3, u / 239.0)] for u in range(240)]
        curves.append({"type": "fixed_spline", "construction": False, "samples": samples,
                       "nurbs": {"control_points": [q + [0.0] for q in cps], "knots": knots,
                                 "degree": 3, "rational": False, "weights": None,
                                 "periodic": False}})
    lo, hi = 20.0 - H, 20.0 + H
    curves = [_line([lo, lo], [hi, lo]), _line([hi, lo], [hi, hi]), _line([hi, hi], [lo, hi]),
              _line([lo, hi], [lo, lo])] + curves
    ring = (2.0 * H) ** 2 - _shoelace(fine)
    profs = [_prof(ring, (20.0, 20.0))]
    return _extrude_regions("SplineRing", curves, 2, profs, 3.0), ring * 3.0, 2


def case_sketch_drawn_on():
    """A square plate extruded as Fusion's two halves (left and right of a middle line), its
    sketch holding one more line across both: Fusion's profiles were taken before it. No region
    the engine finds is a half, and the halves' points picked the upper quarters only (65 % of
    the plate). Together the halves are every region of the sketch: the extrude takes them all."""
    curves = [_line([0.0, 0.0], [20.0, 0.0]), _line([20.0, 0.0], [20.0, 20.0]),
              _line([20.0, 20.0], [0.0, 20.0]), _line([0.0, 20.0], [0.0, 0.0]),
              _line([10.0, 0.0], [10.0, 20.0]), _line([0.0, 7.0], [20.0, 7.0])]
    profs = [_prof(200.0, (5.0, 10.0)), _prof(200.0, (15.0, 10.0))]
    return _extrude_regions("SketchDrawnOn", curves, 2, profs, 2.0), 800.0, 2


def case_splines_above_plane():
    """A D-shaped plate: a line and a spline whose points Fusion gives 0.02 mm above the sketch
    plane (all at that height, as are its profiles). The spline was left out as leaving the
    plane, the D lost its region and the extrude could not be built; it is drawn in the plane."""
    cps = [[0.0, 20.0], [9.0, 22.0], [14.0, 10.0], [9.0, -2.0], [0.0, 0.0]]
    knots = [0.0] * 4 + [0.5] + [1.0] * 4
    fine = [_bspline(cps, knots, 3, u / 3999.0) for u in range(4000)]
    samples = [[round(c, 9) for c in _bspline(cps, knots, 3, u / 239.0)] + [-0.02]
               for u in range(240)]
    curves = [_line([0.0, 0.0], [0.0, 20.0]),
              {"type": "fitted_spline", "construction": False, "samples": samples,
               "nurbs": {"control_points": [q + [-0.02] for q in cps], "knots": knots,
                         "degree": 3, "rational": False, "weights": None, "periodic": False}}]
    area = _shoelace(fine)
    cx = sum(q[0] for q in fine) / len(fine)
    prof = {"sketch": "Sketch1", "point": [cx, 10.0], "centroid_model": [cx, 10.0, -0.02],
            "area_mm2": area}
    return _extrude_regions("SplinesAbovePlane", curves, 1, [prof], 4.0), area * 4.0, 2


def case_sliver_left_out():
    """Two lines across a plate 0.0005 mm apart, the lower one ending in a small circle. Fusion
    finds the sliver between them as a region (0.006 mm2) and the extrude names it with the
    plate's lower part and the circle's lower half; the engine finds no sliver, so no point or
    region stood for it and the extrude failed. A region that small is left out."""
    a, b = 10.0, 10.0005
    curves = [_line([0.0, 0.0], [20.0, 0.0]), _line([20.0, 0.0], [20.0, 30.0]),
              _line([20.0, 30.0], [0.0, 30.0]), _line([0.0, 30.0], [0.0, 0.0]),
              _line([0.0, a], [12.0, a]), _line([0.0, b], [20.0, b]),
              {"type": "circle", "construction": False, "center": [12.0, a], "radius_mm": 0.75}]
    half = math.pi * 0.75 ** 2 / 2.0
    g = 4.0 * 0.75 / (3.0 * math.pi)
    low = 200.0 - half
    lowc = ((10.0 * 200.0 - 12.0 * half) / low, (5.0 * 200.0 - (a - g) * half) / low)
    sliver = 11.25 * 0.0005
    profs = [_prof(low, lowc), _prof(half, (12.0, a - g)), _prof(sliver, (5.625, a + 0.00025))]
    return _extrude_regions("SliverLeftOut", curves, 5, profs, 3.0), (low + half) * 3.0, 2


def case_face_and_profile():
    """A plate, then one extrude (Join, 3 mm) of a sketch region beside it and of the plate's own
    top face together. The extractor reads the face apart (it has no sketch) and the step stayed
    frozen; it is built as the extrude of the region, then the extrude of the face."""
    plate = {"name": "Body1", "solid": True, "visible": True,
             "bbox_mm": [[0.0, 0.0, 0.0], [20.0, 20.0, 5.0]], "volume_mm3": 2000.0}
    grown = dict(plate, bbox_mm=[[0.0, 0.0, 0.0], [30.0, 20.0, 8.0]], volume_mm3=3800.0)
    side = sketch_rect(10.0, 20.0, name="Sketch2", x0=20.0)
    side["plane"] = None
    side["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.5,
                         0.0, 0.0, 0.0, 1.0]
    doc = design("FaceAndProfile", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [10.0, 10.0], "area_mm2": 400.0}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": side},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "3 mm", "value_mm": 3.0}, "operation": "0",
         "profile_count": 2,
         "profiles": [{"sketch": "Sketch2", "point": [25.0, 10.0], "area_mm2": 200.0}],
         "profiles_unmapped": [{"type": "BRepFace", "why": "no parentSketch",
                                "area_mm2": 400.0, "point_on_face": [10.0, 10.0, 5.0],
                                "body": "Body1"}],
         "bodies_after": [grown]}])
    return doc, 3800.0, 4


def case_sketch_moved_later():
    """A plate extruded 5 mm from a sketch that was moved onto another plane afterwards: the
    timeline has the sketch where it ended up (XY), the extrude started 12 mm above it, where its
    profile lay then (its profile plane). The plate came out 12 mm too low."""
    plate = {"name": "Body1", "solid": True, "visible": True,
             "bbox_mm": [[0.0, 0.0, 12.0], [30.0, 20.0, 17.0]], "volume_mm3": 3000.0}
    doc = design("SketchMovedLater", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(30.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "start_definition": "ProfilePlaneStartDefinition",
         "profiles": [{"sketch": "Sketch1", "point": [15.0, 10.0], "area_mm2": 600.0,
                       "centroid_model": [15.0, 10.0, 12.0]}],
         "x": {"props": {"startExtent": {"type": "ProfilePlaneStartDefinition", "profilePlane": {
             "origin": [15.0, 10.0, 12.0], "normal": [0.0, 0.0, 1.0],
             "u": [1.0, 0.0, 0.0], "v": [0.0, 1.0, 0.0]}}}},
         "bodies_after": [plate]}])
    return doc, 3000.0, 2


def case_empty_base_feature():
    """A base feature with nothing in it, then a 40 x 20 x 10 block. Fusion wrote a STEP file
    without a solid for the first step, which SolidCraft refuses; Fusion had no body after it, so
    the step is carried and the design is the block: 8000 mm3."""
    with open(os.path.join(HERE, "EmptyBaseFeature.base0.step"), "w", encoding="ascii") as fh:
        fh.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\nFILE_NAME('','',(''),(''),'','','');\n"
                 "FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n")
    doc = design("EmptyBaseFeature", [], [
        {"index": 0, "name": "Base Feature1", "entity": "BaseFeature", "suppressed": False,
         "state_step": {"file": "EmptyBaseFeature.base0.step", "scope": "all", "bodies": []},
         "bodies_after": []},
        box_step(1, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0),
                 [solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)])])
    return doc, 8000.0, 2


def case_failed_fillet_no_op():
    """A 40 x 20 x 10 block, then a fillet Fusion itself marks as failed (schema 28 `health`):
    its edges were lost, no edge was read, and the block after it is the block before it. The
    step is a stated no-op, checked against Fusion's bodies; the block stays 8000 mm3. Then a
    chamfer whose own flag reads not suppressed but whose health says it is, and which changed
    nothing either: the same."""
    blk = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    doc = design("FailedFilletNoOp", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [blk]),
        {"index": 1, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_points_missing": True, "health": "error",
         "health_message": "Invented: the edges this fillet rounds are gone",
         "bodies_after": [dict(blk)],
         "x": {"props": {"type": "FilletFeature", "name": "Fillet1",
                         "edgeSets": {"_": "list", "type": "FilletEdgeSets", "count": 1,
                                      "items": [{"_": "object", "type": "ConstantRadiusFilletEdgeSet",
                                                 "radius": {"_": "parameter", "expression": "2 mm",
                                                            "value": 0.2, "unit": "mm"}}]}},
               "body_count": 1, "face_count": 0, "faces": []}},
        {"index": 2, "name": "Chamfer1", "entity": "ChamferFeature", "suppressed": False,
         "edge_points_missing": True, "health": "suppressed",
         "bodies_after": [dict(blk)],
         "x": {"props": {"type": "ChamferFeature", "name": "Chamfer1"}, "body_count": 1,
               "face_count": 0, "faces": []}}])
    return doc, 8000.0, 3


def case_grid_copy_switched_off():
    """A 60 x 40 x 10 plate with an 8 x 8 pocket cut 4 mm into its underside at (4, 4), and a
    3 x 2 pattern of that cut, 20 mm apart both ways. The copy at (+40, +20) is switched off in
    Fusion; the faces the pattern made were not recorded, but its own list of copies (schema 28
    `elements`, in no particular order) says which one is off: five pockets."""
    W, H, T = 60.0, 40.0, 10.0
    pocket = 8.0 * 8.0 * 4.0

    def body(v, faces):
        return {"name": "Body1", "solid": True, "visible": True, "volume_mm3": v,
                "faces": faces, "bbox_mm": [[0.0, 0.0, 0.0], [W, H, T]]}

    def el(i, dx, dy, off):
        return {"id": i, "suppressed": off, "transform": {"_": "matrix", "row_major_cm": [
            1.0, 0.0, 0.0, dx, 0.0, 1.0, 0.0, dy, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]}}
    doc = design("GridCopySwitchedOff", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(W, H), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
         "bodies_after": [body(W * H * T, 6)]},
        {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(8.0, 8.0, name="Sketch2", x0=4.0, y0=4.0),
         "bodies_after": [body(W * H * T, 6)]},
        {"index": 3, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "4 mm", "value_mm": 4.0}, "operation": "1",
         "profiles": [{"sketch": "Sketch2", "point": [8.0, 8.0], "area_mm2": 64.0}],
         "bodies_after": [body(W * H * T - pocket, 11)]},
        {"index": 4, "name": "R-Pattern1", "entity": "RectangularPatternFeature",
         "suppressed": False, "bodies_after": [body(W * H * T - 5 * pocket, 31)],
         "x": {"props": {"type": "RectangularPatternFeature", "name": "R-Pattern1",
                         "directionOne": {"_": "vector", "v": [1.0, 0.0, 0.0]},
                         "directionTwo": {"_": "vector", "v": [0.0, 1.0, 0.0]},
                         "distanceOne": {"_": "parameter", "expression": "20 mm", "value": 2.0},
                         "distanceTwo": {"_": "parameter", "expression": "20 mm", "value": 2.0},
                         "quantityOne": {"_": "parameter", "expression": "3", "value": 3.0},
                         "quantityTwo": {"_": "parameter", "expression": "2", "value": 2.0},
                         "isSymmetricInDirectionOne": False, "isSymmetricInDirectionTwo": False,
                         "patternDistanceType": 1,
                         "suppressedElementsIds": {"_": "object", "type": "tuple"}},
               "body_count": 1,
               "inputs": {"inputEntities": {"_": "list", "type": "ObjectCollection", "count": 1,
                                            "items": [{"_": "object", "type": "ExtrudeFeature",
                                                       "name": "Extrude2"}]}},
               "elements": {"count": 6, "items": [
                   el(1, 0.0, 0.0, False), el(2, 0.0, 2.0, False), el(3, 4.0, 2.0, True),
                   el(4, 2.0, 0.0, False), el(5, 4.0, 0.0, False), el(6, 2.0, 2.0, False)]}}}])
    return doc, W * H * T - 5 * pocket, 5


def case_split_by_peg():
    """A 40 x 20 x 10 block split by a peg: a solid cylinder r 3 from z -5 to 15 standing
    through the block at (20, 10), a body of its own, used as the splitting tool (not
    extended). Schema 28 records the peg's three faces; only its wall cuts the block. The block
    keeps a hole, the plug inside it is a body of its own, the peg stays as it was."""
    R, c = 3.0, (20.0, 10.0)
    blk = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    peg = solid("Body2", (17, 7, -5), (23, 13, 15), math.pi * R * R * 20.0, faces=3)
    plug = solid("Body3", (17, 7, 0), (23, 13, 10), math.pi * R * R * 10.0, faces=3)
    holed = dict(blk, faces=7, volume_mm3=8000.0 - plug["volume_mm3"])
    wall = cyl_wall(c, R, -5.0, 15.0, "Body2")
    caps = [{"surface": {"type": "Plane", "origin": [c[0], c[1], z], "normal": [0.0, 0.0, s]},
             "point": [c[0], c[1], z], "area_mm2": math.pi * R * R, "body": "Body2",
             "bbox_mm": [[c[0] - R, c[1] - R, z], [c[0] + R, c[1] + R, z]]}
            for z, s in ((15.0, 1.0), (-5.0, -1.0))]
    disc = {"name": "Sketch2", "plane": {"name": "Plane1", "kind": "ConstructionPlane"},
            "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, -0.5,
                          0.0, 0.0, 0.0, 1.0],
            "curves": [{"type": "circle", "construction": False, "center": list(c),
                        "radius_mm": R}],
            "constraints": [], "dimensions": [], "profile_count": 1}
    doc = design("SplitByPeg", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [blk]),
        {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": disc, "bodies_after": [blk]},
        {"index": 2, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "20 mm", "value_mm": 20.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch2", "point": list(c), "area_mm2": math.pi * R * R}],
         "bodies_after": [blk, peg]},
        {"index": 3, "name": "Split1", "entity": "SplitBodyFeature", "suppressed": False,
         "bodies_after": [holed, peg, plug],
         "x": {"props": {"type": "SplitBodyFeature", "isSplittingToolExtended": False},
               "inputs": {"splitBodies": {"_": "list", "type": "ObjectCollection", "count": 1,
                                          "items": [{"_": "body", "body": blk}]},
                          "splittingTool": {"_": "body", "body": peg},
                          "splitting_tool_faces": [wall] + caps},
               "body_count": 2, "face_count": 2,
               "faces": [dict(cyl_wall(c, R, 0.0, 10.0, b)) for b in ("Body1", "Body3")]}}])
    return doc, 8000.0 + peg["volume_mm3"], 4


def case_split_by_sketch_line():
    """A 40 x 20 x 10 block split by a line of a sketch on XZ (Fusion's XZ sketch: its y runs
    down the model's Z), standing upright at x = 15. Fusion sweeps the line along the sketch's
    normal and extends it: the block is cut at x = 15 into a 15 mm and a 25 mm piece. The tool
    is recorded as the sketch line with its place in the model (schema 28 `world`)."""
    blk = solid("Body1", (0, 0, 0), (40, 20, 10), 8000.0)
    left, right = solid("Body1", (0, 0, 0), (15, 20, 10), 3000.0), \
        solid("Body2", (15, 0, 0), (40, 20, 10), 5000.0)
    sk = {"name": "Sketch2", "plane": {"name": "XZ", "kind": "ConstructionPlane"},
          "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, -1.0, 0.0, 0.0,
                        0.0, 0.0, 0.0, 1.0],
          "curves": [{"type": "line", "construction": False, "token": "tokL1",
                      "start": [15.0, 5.0], "end": [15.0, -15.0]}],
          "constraints": [], "dimensions": [], "profile_count": 0}
    doc = design("SplitBySketchLine", [], [
        box_step(0, "Box1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), [blk]),
        {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sk, "bodies_after": [blk]},
        {"index": 2, "name": "Split1", "entity": "SplitBodyFeature", "suppressed": False,
         "bodies_after": [left, right],
         "x": {"props": {"type": "SplitBodyFeature", "isSplittingToolExtended": True},
               "inputs": {"splitBodies": {"_": "list", "type": "ObjectCollection", "count": 1,
                                          "items": [{"_": "body", "body": blk}]},
                          "splittingTool": {"_": "sketch_entity", "type": "SketchLine",
                                            "token": "tokL1", "sketch": "Sketch2",
                                            "world": {"type": "Line3D", "start": [15.0, 0.0, -5.0],
                                                      "end": [15.0, 0.0, 15.0]}}},
               "body_count": 2}}])
    return doc, 8000.0, 3


def _loft_section_rec(i, sketch, area, c, end="LoftFreeEndCondition"):
    return {"_": "object", "type": "LoftSection", "index": i,
            "endCondition": {"_": "object", "type": end},
            "entity": {"_": "profile", "sketch": sketch, "area_mm2": area, "centroid_raw": c}}


def case_loft_off_plane():
    """One sketch on XY holds a circle r 10 in its plane and a circle r 5 30 mm above it (a
    curve off the sketch's plane, schema 28 `z_mm`). A loft runs from the one to the other:
    two sections loft ruled, a frustum, pi h / 3 (R^2 + R r + r^2). Drawn flat, the two circles
    made a disc and a ring in the plane, and neither section was a region of them."""
    h, R, r = 30.0, 10.0, 5.0
    vol = math.pi * h / 3.0 * (R * R + R * r + r * r)
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                        0.0, 0.0, 0.0, 1.0],
          "curves": [{"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": R},
                     {"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": r, "z_mm": {"center": h}}],
          "constraints": [], "dimensions": [], "profile_count": 2}
    after = [{"name": "Body1", "solid": True, "volume_mm3": vol, "faces": 3,
              "bbox_mm": [[-R, -R, 0.0], [R, R, h]]}]
    doc = design("LoftOffPlane", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sk, "bodies_after": []},
        {"index": 1, "name": "Loft1", "entity": "LoftFeature", "suppressed": False,
         "operation": 3, "bodies_after": after,
         "x": {"props": {"type": "LoftFeature", "name": "Loft1", "isSolid": True,
                         "isClosed": False,
                         "centerLineOrRails": {"_": "list", "count": 0, "items": []}},
               "body_count": 1,
               "inputs": {"loftSections": {"_": "list", "type": "LoftSections", "count": 2, "items": [
                   _loft_section_rec(0, "Sketch1", math.pi * R * R, [0.0, 0.0, 0.0]),
                   _loft_section_rec(1, "Sketch1", math.pi * r * r, [0.0, 0.0, h])]}}}}])
    return doc, vol, 2


def case_loft_direction_ends():
    """A loft through three circles r 10 at z 0, 40 and 80, each end held square to its section
    (Fusion's direction end condition, angle 0 and weight 1, schema 28 `loft_ends`): a
    cylinder, pi r^2 h."""
    R, h = 10.0, 80.0
    vol = math.pi * R * R * h

    def disc(name, z):
        return {"name": name, "plane": {"name": "Plane" + name[-1], "kind": "ConstructionPlane"},
                "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, z / 10.0,
                              0.0, 0.0, 0.0, 1.0],
                "curves": [{"type": "circle", "construction": False, "center": [30.0, 0.0],
                            "radius_mm": R}],
                "constraints": [], "dimensions": [], "profile_count": 1}

    def end(i):
        return {"index": i, "type": "LoftDirectionEndCondition",
                "angle": {"_": "parameter", "name": "d{}".format(7 + 2 * i),
                          "expression": "0.0 deg", "value": 0.0, "unit": "deg"},
                "weight": {"_": "parameter", "name": "d{}".format(8 + 2 * i),
                           "expression": "1", "value": 1.0, "unit": ""}}
    after = [{"name": "Body1", "solid": True, "volume_mm3": vol, "faces": 3,
              "bbox_mm": [[30.0 - R, -R, 0.0], [30.0 + R, R, h]]}]
    a = math.pi * R * R
    secs = [_loft_section_rec(0, "Sketch3", a, [30.0, 0.0, 0.0], "LoftDirectionEndCondition"),
            {"_": "object", "type": "LoftSection", "index": 1,
             "entity": {"_": "profile", "sketch": "Sketch2", "area_mm2": a,
                        "centroid_raw": [30.0, 0.0, 0.0]}},
            _loft_section_rec(2, "Sketch1", a, [30.0, 0.0, 0.0], "LoftDirectionEndCondition")]
    doc = design("LoftDirectionEnds", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": disc("Sketch1", 0.0), "bodies_after": []},
        {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": disc("Sketch2", 40.0), "bodies_after": []},
        {"index": 2, "name": "Sketch3", "entity": "Sketch", "suppressed": False,
         "sketch": disc("Sketch3", h), "bodies_after": []},
        {"index": 3, "name": "Loft1", "entity": "LoftFeature", "suppressed": False,
         "operation": 3, "bodies_after": after,
         "x": {"props": {"type": "LoftFeature", "name": "Loft1", "isSolid": True,
                         "isClosed": False,
                         "centerLineOrRails": {"_": "list", "count": 0, "items": []}},
               "body_count": 1,
               "inputs": {"loftSections": {"_": "list", "type": "LoftSections", "count": 3,
                                           "items": secs},
                          "loft_ends": [end(0), end(2)]}}}])
    return doc, vol, 4


def case_extrude_off_plane():
    """One sketch on XY holds a circle r 5 at (8, 0) in its plane and a circle r 10 at the origin
    20 mm above it (schema
    28 `z_mm`). The disc of the upper circle is extruded 10 mm: a cylinder r 10 from z 20 to
    30. Drawn flat, the two circles overlap and split the disc, and the extrude took the part of
    it its centroid falls in (from the profile plane too)."""
    R, z0, d = 10.0, 20.0, 10.0
    vol = math.pi * R * R * d
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "transform": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                        0.0, 0.0, 0.0, 1.0],
          "curves": [{"type": "circle", "construction": False, "center": [8.0, 0.0],
                      "radius_mm": 5.0},
                     {"type": "circle", "construction": False, "center": [0.0, 0.0],
                      "radius_mm": R, "z_mm": {"center": z0}}],
          "constraints": [], "dimensions": [], "profile_count": 2}
    after = [{"name": "Body1", "solid": True, "volume_mm3": vol, "faces": 3,
              "bbox_mm": [[-R, -R, z0], [R, R, z0 + d]]}]
    doc = design("ExtrudeOffPlane", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sk, "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": d}, "operation": "3",
         "start_definition": "ProfilePlaneStartDefinition",
         "profiles": [{"sketch": "Sketch1", "point": [0.0, 0.0], "centroid_model": [0.0, 0.0, z0],
                       "area_mm2": math.pi * R * R,
                       "bbox_model": [[-R, -R, z0], [R, R, z0]]}],
         "bodies_after": after,
         "x": {"props": {"type": "ExtrudeFeature", "name": "Extrude1",
                         "startExtent": {"_": "object", "type": "ProfilePlaneStartDefinition",
                                         "profilePlane": {"_": "plane_geometry",
                                                          "origin": [0.0, 0.0, z0],
                                                          "normal": [0.0, 0.0, 1.0],
                                                          "u": [1.0, 0.0, 0.0],
                                                          "v": [0.0, 1.0, 0.0]}}},
               "body_count": 1}}])
    return doc, vol, 2


def case_window_rim_straight_first():
    """A tube (r 90, wall 2, 200 tall) with a frame inside it (to x = -80.5, y -35 to 18, z 30 to
    170) and a window cut through both (y -26 to 9, z 40 to 160), as it comes in from a Fusion
    STEP file (tolerance 0.01 mm). Then the window's rim on the outside is rounded 4 mm: two
    upright edges and two arcs in one fillet. In one command SolidCraft refuses it ("not a
    closed solid"); the upright edges first, then the arcs, build."""
    R, ri, H, zb = 90.0, 88.0, 200.0, 10.0
    xin, fy0, fy1, fz0, fz1 = -80.5, -35.0, 18.0, 30.0, 170.0
    wy0, wy1, wz0, wz1, r = -26.0, 9.0, 40.0, 160.0, 4.0
    name = "WindowRimStraightFirst"
    raw = os.path.join(HERE, "_" + name + "_raw.step")
    made = os.path.join(HERE, "_" + name + "_make.json")
    with open(made, "w", encoding="utf-8") as fh:
        json.dump({"commands": [
            {"command": "solid.cylinder", "params": {"radius": R, "height": H, "base": [0, 0, zb]}},
            {"command": "solid.cylinder", "params": {"radius": ri, "height": H, "base": [0, 0, zb],
                                                     "operation": "cut"}},
            {"command": "solid.cylinder", "params": {"radius": R, "height": H, "base": [0, 0, zb],
                                                     "operation": "new", "body_name": "F"}},
            {"command": "solid.box", "params": {"length": R + xin + 5, "width": fy1 - fy0,
                                                "height": fz1 - fz0, "corner": [-R - 5, fy0, fz0],
                                                "operation": "intersect", "targets": ["F"]}},
            {"command": "solid.combine", "params": {"target": "Body1", "tools": ["F"],
                                                    "operation": "join"}},
            {"command": "solid.box", "params": {"length": R + xin + 10, "width": wy1 - wy0,
                                                "height": wz1 - wz0, "corner": [-R - 5, wy0, wz0],
                                                "operation": "cut"}},
            {"command": "file.export", "params": {"path": raw.replace("\\", "/"),
                                                  "format": "step"}}]}, fh)
    run([CLI, "run", made, "--quiet"])
    try:
        with open(raw, encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
    except OSError:
        txt = ""
    # Fusion writes its STEP files with an uncertainty of 0.01 mm; SolidCraft's are 2e-5
    with open(os.path.join(HERE, name + ".base0.step"), "w", encoding="utf-8") as fh:
        fh.write(txt.replace("LENGTH_MEASURE(2.E-5)", "LENGTH_MEASURE(0.01)"))

    def strip(a, y0, y1):            # integral of sqrt(a^2 - y^2) dy
        f = lambda y: 0.5 * (y * math.sqrt(a * a - y * y) + a * a * math.asin(y / a))
        return f(y1) - f(y0)
    base = (math.pi * (R * R - ri * ri) * H
            + (strip(ri, fy0, fy1) + xin * (fy1 - fy0)) * (fz1 - fz0)
            - (strip(R, wy0, wy1) + xin * (wy1 - wy0)) * (wz1 - wz0))

    # The rounds' cross sections: a square corner along the arcs (its centroid 0.2234 r in from
    # the edge), the corner the wall makes with each side of the window along the upright edges
    # (narrower than square where the side cuts the wall at a slant); the corners where they
    # meet are left out (a few mm3).
    def spandrel(a):                 # a: the material's angle at the edge
        return r * r * (1 / math.tan(a / 2) - (math.pi - a) / 2)
    cbar = (10 - 3 * math.pi) / (3 * (4 - math.pi)) * r
    arcs = 2 * spandrel(math.pi / 2) * (R - cbar) * (math.asin(wy1 / R) - math.asin(wy0 / R))
    sides = sum(spandrel(math.pi / 2 - math.asin(abs(y) / R)) * (wz1 - wz0) for y in (wy0, wy1))
    vol = base - arcs - sides

    ym, zm = (wy0 + wy1) / 2, (wz0 + wz1) / 2
    lo, hi = (-R, -R, zb), (R, R, zb + H)
    before = solid("Body1", lo, hi, base, faces=13)

    def upright(y):                  # the round of the upright edge at the side y of the window
        yc = y + (r if y > ym else -r)
        xc = -math.sqrt((R - r) ** 2 - yc * yc)
        e = [-math.sqrt(R * R - y * y), y]
        u = [e[0] - xc, e[1] - yc]
        n = math.hypot(*u)
        return {"surface": {"type": "Cylinder", "origin": [xc, yc, zm], "axis": [0.0, 0.0, 1.0],
                            "radius_mm": r},
                "point": [xc + u[0] / n * r, yc + u[1] / n * r, zm], "body": "Body1"}

    def arc(z, up):                  # the round of the arc at the height z
        d = [-math.sqrt(R * R - ym * ym) / R, ym / R]
        zc = z + up * r
        c = [d[0] * (R - r), d[1] * (R - r), zc]
        e = [d[0] * R, d[1] * R, z]
        u = [e[k] - c[k] for k in range(3)]
        n = math.sqrt(sum(v * v for v in u))
        return {"surface": {"type": "Torus", "origin": [0.0, 0.0, zc], "axis": [0.0, 0.0, 1.0],
                            "major_radius_mm": R - r, "minor_radius_mm": r},
                "point": [c[k] + u[k] / n * r for k in range(3)], "body": "Body1"}
    picks = [[-math.sqrt(R * R - ym * ym), ym, wz1], [-math.sqrt(R * R - wy1 * wy1), wy1, zm],
             [-math.sqrt(R * R - wy0 * wy0), wy0, zm], [-math.sqrt(R * R - ym * ym), ym, wz0]]
    doc = design(name, [], [
        {"index": 0, "name": "Base Feature1", "entity": "BaseFeature", "suppressed": False,
         "state_step": {"file": name + ".base0.step", "scope": "feature", "bodies": ["Body1"]},
         "bodies_after": [before]},
        {"index": 1, "name": "Fillet1", "entity": "FilletFeature", "suppressed": False,
         "edge_sets": [{"edge_points": picks, "kind": "ConstantRadiusFilletEdgeSet",
                        "radius": {"expression": "4 mm", "value_mm": r}}],
         "edge_count": 4, "edge_points": picks,
         "bodies_after": [dict(before, faces=17, volume_mm3=vol)],
         "x": {"props": {"type": "FilletFeature", "name": "Fillet1"}, "face_count": 4,
               "faces": [arc(wz1, 1.0), upright(wy1), upright(wy0), arc(wz0, -1.0)]}}])
    return doc, vol, 2


CASES = [case_rounded_plate, case_chamfered_block, case_shelled_box,
         case_parametric_rebuild, case_negative_controls,
         case_constrained_sketch, case_counted_holes, case_named_dimension,
         case_hole_follows_face,
         case_sketch_after_face_extrude, case_join_apart_piece, case_marker_after_suppressed,
         case_step_takes_body_away,
         case_cut_through_two_plates, case_cut_beside_surface, case_boss_on_drilled_plate,
         case_block_and_slot,
         case_torus_ring, case_offset_faces_two_bodies, case_press_pull_through_hole,
         case_chamfered_push_through_hole,
         case_moved_occurrence, case_captured_position, case_pasted_occurrence,
         case_pasted_two_bodies, case_captured_copies, case_captured_plate,
         case_chamfer_at_angle, case_fillet_of_a_face, case_fillet_given_face,
         case_tube_corner_rounds,
         case_fillet_two_bodies, case_rim_in_two_sets, case_chamfer_off_the_rim,
         case_two_edges_one_pick, case_chamfer_given_face_rims,
         case_spline_jaw, case_pocket_start_offset, case_face_joins_neighbour,
         case_two_sketch_ones,
         case_sketch_leftovers, case_two_rectangle_loft, case_modelled_thread,
         case_closed_shell, case_pattern_left_out, case_hollow_pipe,
         case_swept_edge_bead, case_path_pattern_slots, case_contour_flange_ring,
         case_joint_moves_block,
         case_text_token_changed, case_split_tool_unread, case_delete_round_face,
         case_mirrored_boss, case_mirror_plane_from_copy,
         case_divide_by_length, case_turned_box, case_cylinder_merges_tubes,
         case_cut_two_overlapping, case_same_name_join, case_tapped_hole_class_misc,
         case_scale_at_sketch_point, case_face_pattern,
         case_partial_thread_and_nut, case_holes_on_sketch_points, case_combine_keeps_apart,
         case_tapped_hole_class, case_modelled_tapped_hole,
         case_noisy_corners, case_side_drawn_twice, case_spline_ring, case_sketch_drawn_on,
         case_splines_above_plane, case_sliver_left_out, case_face_and_profile,
         case_sketch_moved_later, case_failed_fillet_no_op, case_empty_base_feature, case_grid_copy_switched_off,
         case_split_by_peg, case_split_by_sketch_line, case_loft_off_plane,
         case_loft_direction_ends, case_extrude_off_plane, case_join_shared_names,
         case_shell_two_bodies, case_window_rim_straight_first,
         case_faces_moved_whole, case_faces_turned_not_moved, case_copy_placed_at_step,
         case_copy_nested_at_step,
         case_switched_off_round, case_switched_off_too_big,
         case_pipe_along_spline]

# Parameter changes that the rebuilt part must follow: (case, parameter, new expression, volume).
REBUILDS = [
    ("ParametricPlate", "thk", "20 mm", 50.0 * 25.0 * 20.0),
    ("CountedHoles", "n", "5", counted_holes_volume(5)),
    ("NamedDimension", "d1", "25 mm", named_dimension_volume(25.0)),
    ("HoleFollowsFace", "thk", "8 mm", hole_on_face_volume(8.0)),
    ("ChamferedPushThroughHole", "push", "3.5 mm", chamfered_push_volume(16.5)),
]


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def measure(path):
    p = run([CLI, "eval", os.path.abspath(path)])
    txt = (p.stdout or "").strip()
    if not txt.startswith("{"):
        import timeline_to_solidcraft as t
        return None, "\n".join(t.cli_error(p.stderr or p.stdout))[:200]
    d = json.loads(txt)
    return d, None


def group_faces_check():
    """Several rebuilt bodies stand for one of Fusion's only as its lumps. A 20 x 10 x 10 block
    that Fusion has as one body (6 faces) is not two 10 mm cubes side by side (12 faces), though
    their volume and extent are the block's; two cubes 5 mm apart in one Fusion body (12 faces)
    are its two lumps."""
    import timeline_to_solidcraft as t

    def cube(name, x0, faces=6):
        return {"name": name, "faces": faces, "volume_mm3": 1000.0,
                "bbox": {"min": [x0, 0.0, 0.0], "max": [x0 + 10.0, 10.0, 10.0]}}
    out = []
    block = [{"name": "Body1", "faces": 6, "volume_mm3": 2000.0,
              "bbox_mm": [[0.0, 0.0, 0.0], [20.0, 10.0, 10.0]]}]
    ok_touch = t.match_bodies(block, [cube("A", 0.0), cube("B", 10.0)])[1]
    apart = [{"name": "Body1", "faces": 12, "volume_mm3": 2000.0,
              "bbox_mm": [[0.0, 0.0, 0.0], [25.0, 10.0, 10.0]]}]
    ok_lumps = t.match_bodies(apart, [cube("A", 0.0), cube("B", 15.0)])[1]
    print("  touching cubes for one block: {}  two lumps of one body: {}  {}".format(
        "paired" if ok_touch else "not paired", "paired" if ok_lumps else "not paired",
        "pass" if (not ok_touch and ok_lumps) else "FAIL"))
    if ok_touch:
        out.append(("group faces", "two touching bodies passed for one of Fusion's"))
    if not ok_lumps:
        out.append(("group faces", "a body's two lumps were not paired"))
    # 19 Dec: an open body (no volume measured) with a solid body's extent is not that body
    # where the end result is judged (closed=True); 20 Dec: the step check still pairs it by
    # its extent, as it is mostly Fusion's own state read open (see match_bodies)
    one = [{"name": "Body1", "faces": 6, "volume_mm3": 1000.0,
            "bbox_mm": [[0.0, 0.0, 0.0], [10.0, 10.0, 10.0]]}]
    shell = dict(cube("S", 0.0, faces=5), volume_mm3=None)
    ok_open = t.match_bodies(one, [shell], closed=True)[1]
    ok_closed = t.match_bodies(one, [cube("C", 0.0)], closed=True)[1]
    ok_step = t.match_bodies(one, [shell])[1]
    print("  open shell in the step check: {}  {}".format(
        "paired" if ok_step else "not paired", "pass" if ok_step else "FAIL"))
    if not ok_step:
        out.append(("group faces", "the step check refused an open body with the extent of Fusion's"))
    print("  open shell for a solid: {}  the closed cube: {}  {}".format(
        "paired" if ok_open else "not paired", "paired" if ok_closed else "not paired",
        "pass" if (not ok_open and ok_closed) else "FAIL"))
    if ok_open:
        out.append(("group faces", "an open body passed for one of Fusion's solids"))
    if not ok_closed:
        out.append(("group faces", "a closed cube was not paired with Fusion's cube"))
    return out


def kept_way_doc():
    """A 40 x 20 x 10 plate, a step with no mapping that adds a body the rebuild never gets (so
    every check after it fails), then a 20 x 20 x 10 block extruded from a sketch whose profile
    plane reads 30 mm above it: the extrude has two ways, from the sketch (Fusion's block) and
    from 30 mm up. Neither passes the check; the first matches the block, the second does not."""
    plate = solid("Body1", (0.0, 0.0, 0.0), (40.0, 20.0, 10.0), 8000.0)
    lost = solid("Body2", (0.0, 50.0, 0.0), (10.0, 60.0, 10.0), 1000.0)
    block = solid("Body3", (100.0, 0.0, 0.0), (120.0, 20.0, 10.0), 4000.0)
    return design("KeptWay", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0)},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [plate]},
        {"index": 2, "name": "Rib1", "entity": "RibFeature", "suppressed": False,
         "bodies_after": [plate, lost]},
        {"index": 3, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(20.0, 20.0, name="Sketch2", x0=100.0)},
        {"index": 4, "name": "Extrude2", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "start_definition": "ProfilePlaneStartDefinition",
         "profiles": [{"sketch": "Sketch2", "point": [110.0, 10.0], "area_mm2": 400.0}],
         "x": {"props": {"startExtent": {"type": "ProfilePlaneStartDefinition", "profilePlane": {
             "origin": [110.0, 10.0, 30.0], "normal": [0.0, 0.0, 1.0],
             "u": [1.0, 0.0, 0.0], "v": [0.0, 1.0, 0.0]}}}},
         "bodies_after": [plate, lost, block]}])


def kept_way_check():
    """Where no way of a step passes the check (an earlier step left the rebuild apart from
    Fusion), the way that matched most of Fusion's bodies is kept, not the last one tried: the
    block stays on its sketch (z 0 to 10), not 30 mm above it."""
    doc = kept_way_doc()
    tj = os.path.join(HERE, doc["name"] + ".timeline.json")
    sj = os.path.join(HERE, doc["name"] + ".json")
    with open(tj, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    p = run([sys.executable, TRANSLATOR, tj, "-o", sj])
    if p.returncode != 0:
        print("  translator failed: FAIL")
        return [("KeptWay", "translator failed: " + (p.stderr or "")[:160])]
    d, err = measure(sj)
    got = [b for b in (d or {}).get("bodies") or [] if abs((b.get("volume_mm3") or 0) - 4000.0) < 8.0]
    z = got[0]["bbox"]["min"][2] if len(got) == 1 else None
    ok = z is not None and abs(z) < 1e-3
    print("  block of the step no way matched starts at z {}: {}".format(
        "-" if z is None else "{:.3f}".format(z), "pass" if ok else "FAIL"))
    return [] if ok else [("KeptWay", "the block starts at z {} (err {}), not 0".format(z, err))]


def clean_build_check():
    """A command the open session accepts but a build from nothing refuses counts as refused: the
    design is translated again with builds from nothing from that command on. The refusal is played
    (the real one needs a design's own geometry): every build from nothing refuses the fillet. The
    rebuild must then be the plate without it; and where no build works, the first result stays."""
    import timeline_to_solidcraft as t
    doc, _vol, _steps = case_rounded_plate()
    tj, sj = os.path.join(HERE, "CleanBuild.timeline.json"), os.path.join(HERE, "CleanBuild.json")
    with open(tj, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    real_verify, real_json, seen, bad = t.verify, t._cli_json, [], []

    def refusal(cmds):
        n = next((i for i, c in enumerate(cmds, 1) if c["command"] == "solid.fillet"), None)
        return n and "error: step {} (solid.fillet): refused".format(n)

    def verify(cli, script):
        with open(script, encoding="utf-8") as fh:
            cmds = json.load(fh)["commands"]
        seen.append(cmds)
        err = refusal(cmds) or (always and "error: step 1 (sketch.create): refused")
        return {"ok": False, "error": err} if err else real_verify(cli, script)
    try:
        t.verify = verify
        t._cli_json = lambda cli, args, cmds: (None, refusal(cmds)) if args == ["eval"] and refusal(cmds) \
            else real_json(cli, args, cmds)
        for always, what in ((False, "a command only the open session accepts is worked around"),
                             (True, "where no build works the first result stays")):
            del seen[:]
            r = t.one(tj, sj, CLI, True)
            with open(sj, encoding="utf-8") as fh:
                kept = json.load(fh)["commands"]
            if always:
                ok = len(seen) == 2 and kept == seen[0] and "clean_build_refused" not in r
            else:
                ok = (len(seen) == 2 and refusal(seen[0]) and kept == seen[1] and r["verify"].get("ok")
                      and abs(r["verify"]["volume_mm3"] - 60.0 * 40.0 * 12.0) < 1.0
                      and "clean_build_refused" in r)
            print("  {}: {}".format(what, "pass" if ok else "FAIL"))
            if not ok:
                bad.append(("CleanBuild", "{}: {} builds, verify {}".format(what, len(seen), r.get("verify"))))
    finally:
        t.verify, t._cli_json = real_verify, real_json
    return bad


def face_sketches_check():
    """Two pockets drawn on the top face of a plate, each sketch at first a plane fixed in space:
    both are put on the face, however long a build takes (the old way's time limit is set to
    nothing here), and the pockets follow when the plate gets thicker. Then once more with the
    first comparison said to differ, so the sketches are taken back and put on their faces one
    at a time: an undo moves the numbers SolidCraft gives its features on, and the script must
    still build from nothing. Last, the time runs out while the design is built again without a
    sketch at fault: the one already found good stays on its face."""
    import types
    import timeline_to_solidcraft as t

    def c(command, **params):
        return {"command": command, "params": params}

    def pocket(n, x):
        return [c("sketch.create", plane={"origin": [0.0, 0.0, 10.0], "x_dir": [1.0, 0.0, 0.0],
                                          "y_dir": [0.0, 1.0, 0.0]}),
                c("sketch.line", closed=True, points=[[x, 5.0], [x + 10.0, 5.0], [x + 10.0, 15.0], [x, 15.0]]),
                c("solid.extrude", sketch="Sketch{}".format(n), profiles=[0], distance="-4 mm", operation="cut")]
    cmds = [c("parameters.add", name="thk", expression="10 mm"),
            c("solid.box", length="60 mm", width="20 mm", height="thk", corner=[0, 0, 0], body_name="Body1")]
    cmds += pocket(1, 5.0) + pocket(2, 40.0)
    fails, budget, same = [], t.FACE_ATTACH_BUDGET_S, t._same_sig
    for what, first in (("all at once", True), ("one at a time", False)):
        left = [] if first else [False]
        t.FACE_ATTACH_BUDGET_S = 0.0
        t._same_sig = lambda a, b: left.pop() if left else same(a, b)
        try:
            new, stats = t.attach_faces(cmds, CLI)
        finally:
            t.FACE_ATTACH_BUDGET_S, t._same_sig = budget, same
        vols = []
        for thk in ("10 mm", "16 mm"):
            tj = os.path.join(HERE, "_face_sketches.json")
            with open(tj, "w", encoding="utf-8") as fh:
                json.dump({"commands": new + [c("parameters.change", name="thk", expression=thk)]}, fh)
            d, err = measure(tj)
            vols.append(round(((d or {}).get("total") or {}).get("volume_mm3") or 0.0, 3))
        ok = stats.get("attached") == 2 and not stats.get("in_session") and vols == [11200.0, 18400.0]
        print("  {}: {} attached, {}: {}".format(what, stats.get("attached"), vols, "pass" if ok else "FAIL"))
        if not ok:
            fails.append(("face sketches, " + what, "{} {} {}".format(stats, vols, err)))

    # the bodies as compared: right at the first mark; wrong at the end with the third sketch on
    # its face and without it, so one from before the mark is at fault: the first alone is right
    # at both marks, the first and second together are not. Then the clock is past the limit.
    cmds = cmds[:2] + pocket(1, 5.0) + pocket(2, 40.0) + [
        c("solid.box", length="5 mm", width="5 mm", height="5 mm", corner=[0, 50, 0], body_name="Spare"),
        c("solid.remove", bodies=["Spare"])] + pocket(3, 22.0)
    said, clock = [True, False, False, True, True, False], t.time
    late = types.SimpleNamespace(**dict(vars(clock), time=lambda: clock.time() + (0.0 if said else 1e6)))
    t.time, t._same_sig = late, lambda a, b: said.pop(0) if said else same(a, b)
    try:
        new, stats = t.attach_faces(cmds, CLI)
    finally:
        t.time, t._same_sig = clock, same
    tj = os.path.join(HERE, "_face_sketches.json")
    with open(tj, "w", encoding="utf-8") as fh:
        json.dump({"commands": new}, fh)
    d, err = measure(tj)
    vol = round(((d or {}).get("total") or {}).get("volume_mm3") or 0.0, 3)
    ok = stats.get("attached") == 1 and bool(stats.get("out_of_time")) and vol == 10800.0
    print("  out of time: {} attached, {}: {}".format(stats.get("attached"), vol, "pass" if ok else "FAIL"))
    if not ok:
        fails.append(("face sketches, out of time", "{} {} {} left {}".format(stats, vol, err, said)))
    return fails


def slow_undo_check():
    """An open design taken back from eight boxes to two: by undo where undo is fast; where each
    undo takes longer than building again (40 s, stood in for by the clock), by a new design
    after three. The bodies are the same either way."""
    import types
    import timeline_to_solidcraft as t
    cmds = [{"command": "solid.box", "params": {"corner": [20 * i, 0, 0], "length": 10, "width": 10,
                                                "height": 10 + i, "body_name": "Box{}".format(i)}}
            for i in range(8)]
    fails, real, clock = [], t.Session.call, t.time
    for what, secs, want in (("fast", 0.0, (6, 0)), ("slow", 40.0, (3, 1))):
        count, ahead = {"undo": 0, "new_design": 0}, [0.0]

        def call(self, tool, args):
            if tool in count:
                count[tool] += 1
            if tool == "undo":
                ahead[0] += secs
            return real(self, tool, args)
        s = t.Session(CLI)
        t.time = types.SimpleNamespace(**dict(vars(clock), time=lambda: clock.time() + ahead[0]))
        t.Session.call = call
        try:
            s.build(cmds)
            bodies, _tl, err = s.build(cmds[:2])
        finally:
            t.time, t.Session.call = clock, real
            s.close()
        vols = sorted(round(b["volume_mm3"], 3) for b in bodies or [])
        ok = (count["undo"], count["new_design"]) == want and vols == [1000.0, 1100.0]
        print("  {} undo: {} undone, {} built again, {}: {}".format(
            what, count["undo"], count["new_design"], vols, "pass" if ok else "FAIL"))
        if not ok:
            fails.append(("slow undo, " + what, "{} {} {}".format(count, vols, err)))
    return fails


def pattern_seed_check():
    """What a pattern repeats is the step Fusion names, by its place in the timeline.
    FrozenSeed: Fusion's Extrude2 (recorded 4 mm deep, but its pocket is 9 mm) is frozen; the
    Extrude3 after it then is the rebuild's own "Extrude2", and a switched-off pattern of Fusion's
    Extrude2 must not repeat that one: it stays left out. SharedName: two cuts are both called
    Extrude2, and a pattern repeats the first, smaller one."""
    import timeline_to_solidcraft as t
    W, H, T = 100.0, 40.0, 10.0

    def body(v, faces):
        return [{"name": "Body1", "solid": True, "visible": True, "volume_mm3": v, "faces": faces,
                 "bbox_mm": [[0.0, 0.0, 0.0], [W, H, T]]}]

    def cut(i, name, sk, x0, side, deep, after, **more):
        return [{"index": i, "name": sk, "entity": "Sketch", "suppressed": False,
                 "sketch": sketch_rect(side, side, name=sk, x0=x0, y0=4.0)},
                dict({"index": i + 1, "name": name, "entity": "ExtrudeFeature", "suppressed": False,
                      "distance": {"expression": "{:g} mm".format(deep), "value_mm": deep},
                      "operation": "1", "profiles": [{"sketch": sk, "point": [x0 + side / 2, 4.0 + side / 2],
                                                      "area_mm2": side * side}],
                      "bodies_after": after}, **more)]

    def pattern(i, seed, seed_at, off, after):
        return {"index": i, "name": "R-Pattern1", "entity": "RectangularPatternFeature",
                "suppressed": off, "bodies_after": after,
                "x": {"props": {"type": "RectangularPatternFeature", "name": "R-Pattern1",
                                "directionOne": {"_": "vector", "v": [0.0, 1.0, 0.0]},
                                "distanceOne": {"_": "parameter", "expression": "20 mm", "value": 2.0},
                                "quantityOne": {"_": "parameter", "expression": "2", "value": 2.0},
                                "isSymmetricInDirectionOne": False, "patternDistanceType": 1},
                      "body_count": 1, "faces": [], "face_count": 0,
                      "inputs": {"inputEntities": {
                          "_": "list", "type": "ObjectCollection", "count": 1,
                          "items": [{"_": "object", "type": "ExtrudeFeature", "name": seed,
                                     "timeline_index": seed_at}]}}}}
    full = W * H * T
    plate = [{"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
              "sketch": sketch_rect(W, H)},
             {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
              "distance": {"expression": "10 mm", "value_mm": T}, "operation": "3",
              "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
              "bodies_after": body(full, 6)}]
    one, two = full - 8 * 8 * 9.0, full - 8 * 8 * 9.0 - 14 * 14 * 4.0
    state = "FrozenSeed.base3.step"
    frozen = plate + cut(2, "Extrude2", "Sketch2", 4.0, 8.0, 4.0, body(one, 11), state_step={
        "file": state, "scope": "changed", "bodies": ["Body1"], "frozen": True}) + \
        cut(4, "Extrude3", "Sketch3", 40.0, 14.0, 4.0, body(two, 16)) + \
        [pattern(6, "Extrude2", 3, True, body(two, 16))]
    a, b = full - 8 * 8 * 4.0, full - 8 * 8 * 4.0 - 14 * 14 * 4.0
    shared = plate + cut(2, "Extrude2", "Sketch2", 4.0, 8.0, 4.0, body(a, 11)) + \
        cut(4, "Extrude2", "Sketch3", 40.0, 14.0, 4.0, body(b, 16)) + \
        [pattern(6, "Extrude2", 3, False, body(b - 8 * 8 * 4.0, 21))]

    made = os.path.join(HERE, "_frozen_seed.json")
    with open(made, "w", encoding="utf-8") as fh:
        json.dump({"commands": [
            {"command": "solid.box", "params": {"length": W, "width": H, "height": T,
                                                "corner": [0, 0, 0], "body_name": "Body1"}},
            {"command": "solid.box", "params": {"length": 8, "width": 8, "height": 9, "corner": [4, 4, 0],
                                                "operation": "cut"}}]}, fh)
    p = run([CLI, "run", made, "--out", os.path.join(HERE, state)])
    if p.returncode:
        return [("FrozenSeed", "no state file: " + (p.stderr or "")[-200:])]
    fails = []
    for name, steps, at, want in (("FrozenSeed", frozen, 3, ("frozen", "skipped")),
                                  ("SharedName", shared, 3, ("translated", "translated"))):
        tj = os.path.join(HERE, name + ".timeline.json")
        with open(tj, "w", encoding="utf-8") as fh:
            json.dump(design(name, [], steps), fh, indent=2)
        r = t.one(tj, os.path.join(HERE, name + ".json"), CLI, True)
        by = {s.get("index"): s for s in r.get("steps") or []}
        got = (by[at].get("status"), by[6].get("status"))
        why = by[6].get("switch_off_failed") or by[6].get("reason") or ""
        ok = got == want and (want[1] != "skipped" or "not in the rebuild" in why) and \
            (want[1] != "translated" or (by[6].get("lockstep") or {}).get("ok") is True)
        if os.path.exists(os.path.join(HERE, name + ".sc")):
            os.remove(os.path.join(HERE, name + ".sc"))
        print("  {}: {}: {}".format(name, got, "pass" if ok else "FAIL"))
        if not ok:
            fails.append((name, "{}, expected {}: {}".format(got, want, why)))
    return fails


def opposite_change_check():
    """A face moved the wrong way on a big body: the change is smaller than the measuring noise
    allowed on its volume, but it is the opposite of Fusion's."""
    import timeline_to_solidcraft as t
    body = lambda v: [{"name": "B", "volume_mm3": v}]
    same = {"B": "B"}
    diff = lambda built: t.change_differs(body(1e6), body(1e6 - 25.0), body(1e6), same, None,
                                          body(built), same, None)
    ok = diff(1e6 - 25.0) is None and diff(1e6 - 24.0) is None and diff(1e6 + 25.0) is not None
    print("  a face moved the wrong way on a big body is refused: " + ("pass" if ok else "FAIL"))
    return [] if ok else [("OppositeChange", "a change opposite to Fusion's passed the check")]


def reader_names_check():
    """A state read again by the default reader (_reread_failed_body) keeps the names the fast
    reader gave its bodies. cadmpeg names a body after the file, the default reader after the
    file's product, and a later command names it: a cylinder's STEP file whose product is called
    otherwise than the file, then a box joined to it by name."""
    import timeline_to_solidcraft as t
    step = os.path.join(HERE, "_reader_names.step")
    raw = os.path.join(HERE, "_reader_names_raw.step")
    made = os.path.join(HERE, "_reader_names_make.json")
    with open(made, "w", encoding="utf-8") as fh:
        json.dump({"commands": [
            {"command": "solid.cylinder", "params": {"radius": 8, "height": 10, "operation": "new"}},
            {"command": "file.export", "params": {"path": raw.replace("\\", "/"), "format": "step"}}]}, fh)
    run([CLI, "run", made, "--quiet"])
    try:
        with open(raw, encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
    except OSError:
        print("  could not write the STEP file: FAIL")
        return [("ReaderNames", "STEP export failed")]
    stem = os.path.splitext(os.path.basename(raw))[0]
    with open(step, "w", encoding="utf-8") as fh:
        fh.write(txt.replace("PRODUCT('{0}','{0}'".format(stem), "PRODUCT('Bracket','Bracket'"))
    fast = {"command": "file.insert_step", "params": {"path": step, "name": "State", "reader": "cadmpeg"}}
    name = "_reader_names"                # cadmpeg: after the file; the default reader: "Bracket"
    cmds = [fast, {"command": "solid.box", "params": {
        "corner": [6, -2, 0], "length": 6, "width": 4, "height": 10, "operation": "join",
        "targets": [name]}}]
    ctx = {"cli": CLI, "fast_imports": {name: [fast]}}
    err = "error: step 2 (solid.box): body `{}` (SMLib's check fails it as it was before this feature)".format(name)
    again = t._reread_failed_body(err, cmds, ctx)
    if not again or any((c.get("params") or {}).get("reader") for c in again):
        print("  no commands with the default reader: FAIL")
        return [("ReaderNames", "the state was not read again")]
    sj = os.path.join(HERE, "_reader_names.json")
    with open(sj, "w", encoding="utf-8") as fh:
        json.dump({"commands": again}, fh)
    d, err = measure(sj)
    # the box's part inside the cylinder: x from 6 to the circle, y from -2 to 2
    inside = 2 * math.sqrt(60) + 64 * math.asin(2 / 8) - 6 * 4
    want = (math.pi * 64 + 6 * 4 - inside) * 10
    got = d and [b for b in d.get("bodies") or [] if b.get("name") == name]
    ok = bool(got) and len(d.get("bodies") or []) == 1 and abs(got[0]["volume_mm3"] - want) / want <= TOL
    print("  read again, box joined to `{}`: expected {:.1f}, got {}  {}".format(
        name, want, "{:.4f}".format(got[0]["volume_mm3"]) if got else err, "pass" if ok else "FAIL"))
    return [] if ok else [("ReaderNames", "the body read again lost its name: " + str(err))]


def drilled_hole_volume(r=3.0, depth=3.0, tip=118.0):
    return math.pi * r * r * depth + math.pi * r * r * (r / math.tan(math.radians(tip / 2))) / 3


def kernel_ways_doc(name, drilled_faces=8):
    """A 40 x 20 x 10 block with a 6 mm hole drilled 3 mm deep with a 118 deg point up into it
    from below."""
    block = {"name": "Body1", "solid": True, "visible": True, "faces": 6,
             "bbox_mm": [[0.0, 0.0, 0.0], [40.0, 20.0, 10.0]], "volume_mm3": 8000.0}
    drilled = dict(block, faces=drilled_faces, volume_mm3=8000.0 - drilled_hole_volume())
    return design(name, [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(40.0, 20.0), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "10 mm", "value_mm": 10.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 10.0], "area_mm2": 800.0}],
         "bodies_after": [block]},
        {"index": 2, "name": "Hole1", "entity": "HoleFeature", "suppressed": False,
         "bodies_after": [drilled],
         "x": {"props": {
             "type": "HoleFeature", "name": "Hole1", "holeType": 0, "holeTapType": 0,
             "position": {"_": "point", "mm": [10.0, 10.0, 0.0]},
             "direction": {"_": "vector", "v": [0.0, 0.0, 1.0]},
             "holeDiameter": {"_": "parameter", "name": "d3", "expression": "6 mm",
                              "value": 0.6, "unit": "mm"},
             "extentDefinition": {"_": "object", "type": "DistanceExtentDefinition",
                                  "distance": {"_": "parameter", "name": "d4",
                                               "expression": "3 mm", "value": 0.3,
                                               "unit": "mm"}},
             "tipAngle": {"_": "parameter", "name": "d5", "expression": "118 deg",
                          "value": math.radians(118.0), "unit": "deg"}}}}])


def kernel_ways_check():
    """Crosslink 19 Dec: a step SolidCraft's kernel refuses is tried in another way of writing
    the same step (`kernel_ways`): a drilled hole as its point's cone cut first and the hole
    flat-bottomed after it. The refusal this is for (a drill point that only just breaks
    through a wall of a body imported from Fusion's state) could not be made on an invented
    shape, so the kernel's refusal of the drilled hole is stood in for here; the other way is
    built and checked against Fusion's bodies as in any run. Also: no other way where the body
    already failed SolidCraft's check before the step, and none kept where it changes the faces
    otherwise than Fusion's step did."""
    import timeline_to_solidcraft as t
    real = t.lockstep
    state = {}

    def refusing(cli, cmds):
        last = cmds[-1] if cmds else {}
        if last.get("command") == "solid.hole" and (last.get("params") or {}).get("type") == "drilled":
            return None, "error: step {} ({}): {}".format(len(cmds), last["command"], state["why"])
        return real(cli, cmds)
    kernel = "SMLib boolean: operation: solidcore: SmApiBoolean: (stood in for)"
    out, runs = [], {}
    t.lockstep = refusing
    try:
        for name, faces, why in (
                ("KernelWays", 8, kernel),
                ("KernelWaysInputFails", 8, "body `Body1` (SMLib's check fails it as it was "
                                            "before this feature): the operation failed"),
                ("KernelWaysOtherFaces", 9, kernel)):
            state["why"] = why
            script, rep = t.translate(kernel_ways_doc(name, faces), cli=CLI)
            runs[name] = (script, {r.get("index"): r for r in rep.get("steps") or []})
    finally:
        t.lockstep = real
    script, st = runs["KernelWays"]
    sj = os.path.join(HERE, "KernelWays.json")
    with open(sj, "w", encoding="utf-8") as fh:
        json.dump(script, fh)
    d, err = measure(sj)
    want = 8000.0 - drilled_hole_volume()
    got = d and d["total"]["volume_mm3"]
    ok = (bool(got) and abs(got - want) / want <= TOL
          and "solid.cone" in [c["command"] for c in script["commands"]]
          and st[2].get("status") == "translated" and st[2].get("kernel_ways") == 1
          and (st[2].get("lockstep") or {}).get("ok"))
    print("  refused drilled hole, point cut first: expected {:.1f}, got {}  {}".format(
        want, "{:.4f}".format(got) if got else err, "pass" if ok else "FAIL"))
    if not ok:
        out.append(("KernelWays", "the other way was not taken: {} {}".format(
            st.get(2, {}).get("status"), st.get(2, {}).get("kernel_ways"))))
    _s, st = runs["KernelWaysInputFails"]
    ok = st[2].get("status") != "translated" and not st[2].get("kernel_ways")
    print("  body already failed the check: no other way tried  {}".format("pass" if ok else "FAIL"))
    if not ok:
        out.append(("KernelWaysInputFails", "another way was tried on a body that failed the check"))
    _s, st = runs["KernelWaysOtherFaces"]
    lk = st[2].get("lockstep") or {}
    ok = st[2].get("kernel_ways") == 1 and not lk.get("ok") and "Fusion by +3" in json.dumps(
        lk.get("why"))
    print("  other way changes the faces otherwise than Fusion: not kept  {}".format(
        "pass" if ok else "FAIL"))
    if not ok:
        out.append(("KernelWaysOtherFaces", "another way with other faces than Fusion's was kept"))
    return out


def linked_design_docs():
    """An L-shaped bracket (its own design, two steps) and a plate design that links it in twice.
    The first placement is turned a quarter turn about Z and moved to (60, 10, 5) mm, where a read
    of schema 29 records it at its step (`placement_at_step`, `link`); its last placement, after a
    later move, is elsewhere. The second, read with schema 28, has no such record: it is turned
    half a turn to (110, 70, 5) mm, where its last placement still has it, and the linked design is
    found by its name. Both arrive with the bracket's body and no recipe for it."""
    pts = [[0.0, 0.0], [40.0, 0.0], [40.0, 10.0], [10.0, 10.0], [10.0, 30.0], [0.0, 30.0]]
    sk = {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
          "curves": [{"type": "line", "construction": False, "start": pts[i], "end": pts[(i + 1) % 6]}
                     for i in range(6)],
          "constraints": [], "dimensions": [], "profile_count": 1}
    vol, com, pick, box = 600.0 * 8.0, [15.0, 10.0, 4.0], [40.0, 5.0, 4.0], [[0.0, 0.0, 0.0], [40.0, 30.0, 8.0]]

    def placed(m, name="Body1", comp="LinkedBracket"):
        def pt(p):
            return [sum(m[i * 4 + k] * p[k] for k in range(3)) + m[i * 4 + 3] for i in range(3)]
        corners = [pt([box[a][0], box[b][1], box[c][2]]) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
        return {"name": name, "component": comp, "solid": True, "visible": True, "faces": 8,
                "volume_mm3": vol, "area_mm2": 2 * 600.0 + 8.0 * 140.0, "center_of_mass": pt(com),
                "pick": pt(pick), "bbox_mm": [[min(p[k] for p in corners) for k in range(3)],
                                              [max(p[k] for p in corners) for k in range(3)]]}

    def cm(m):
        return [v / 10.0 if k in (3, 7, 11) else v for k, v in enumerate(m)]
    one = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    quarter = [0.0, -1.0, 0.0, 60.0, 1.0, 0.0, 0.0, 10.0, 0.0, 0.0, 1.0, 5.0, 0.0, 0.0, 0.0, 1.0]
    later = [1.0, 0.0, 0.0, -200.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 50.0, 0.0, 0.0, 0.0, 1.0]
    half = [-1.0, 0.0, 0.0, 110.0, 0.0, -1.0, 0.0, 70.0, 0.0, 0.0, 1.0, 5.0, 0.0, 0.0, 0.0, 1.0]
    b0 = placed(one)
    src = design("LinkedBracket", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk,
         "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "8 mm", "value_mm": 8.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [20.0, 5.0], "area_mm2": 600.0,
                       "centroid_model": [15.0, 10.0, 0.0]}],
         "bodies_after": [b0]}])
    src["final_bodies"] = [b0]
    plate = {"name": "Body1", "component": "LinkedPlate", "solid": True, "visible": True, "faces": 6,
             "volume_mm3": 120.0 * 80.0 * 5.0, "bbox_mm": [[0.0, 0.0, 0.0], [120.0, 80.0, 5.0]],
             "center_of_mass": [60.0, 40.0, 2.5], "pick": [120.0, 40.0, 2.5]}
    b1 = dict(placed(quarter), linked="LinkedBracket:1")
    b2 = dict(placed(half), linked="LinkedBracket:2")
    host = design("LinkedPlate", [], [
        {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False,
         "sketch": sketch_rect(120.0, 80.0), "bodies_after": []},
        {"index": 1, "name": "Extrude1", "entity": "ExtrudeFeature", "suppressed": False,
         "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
         "profiles": [{"sketch": "Sketch1", "point": [60.0, 40.0], "area_mm2": 9600.0}],
         "bodies_after": [plate]},
        {"index": 2, "name": "LinkedBracket:1", "entity": "Occurrence", "component": "LinkedBracket",
         "full_path": "LinkedBracket:1", "referenced": True, "bodies": 1, "transform": cm(later),
         "link": {"id": "LinkedBracket", "version": 1, "latest_version": 1, "out_of_date": False},
         "placement_at_step": {"transform": cm(quarter),
                               "same_component": {"LinkedBracket:1": cm(quarter)}},
         "bodies_after": [plate, b1]},
        {"index": 3, "name": "LinkedBracket:2", "entity": "Occurrence", "component": "LinkedBracket",
         "full_path": "LinkedBracket:2", "referenced": True, "bodies": 1, "transform": cm(half),
         "bodies_after": [plate, b1, b2]}])
    host["final_bodies"] = [plate, b1, b2]
    return src, host, plate["volume_mm3"] + 2 * vol


def switched_off_check():
    """The cases SwitchedOffRound and SwitchedOffTooBig (built in the case loop above): the
    first's fillet is in the script, switched off, marked so, and switched on again it rounds
    the plate's four upright edges; the second's fillet SolidCraft refuses, so it stays left out
    as before (skipped), and its script has nothing switched off."""
    fails = []
    W, H, T, R = 60.0, 40.0, 10.0, 5.0
    for name, want_off in (("SwitchedOffRound", True), ("SwitchedOffTooBig", False)):
        sj = os.path.join(HERE, name + ".json")
        try:
            with open(os.path.splitext(sj)[0] + ".coverage.json", encoding="utf-8") as fh:
                cov = json.load(fh)
            with open(sj, encoding="utf-8") as fh:
                script = json.load(fh)
        except (OSError, ValueError) as e:
            fails.append((name, "no output: {}".format(e)))
            continue
        st = (cov.get("steps") or [{}])[-1]
        offs = [c for c in script.get("commands") or [] if c.get("command") == "timeline.suppress"]
        if want_off:
            ok = (st.get("status") == "translated" and st.get("switched_off") is True
                  and st.get("on_state_checked") is False and cov.get("steps_switched_off") == 1
                  and len(offs) == 1 and (st.get("lockstep") or {}).get("ok") is True)
            print("  {}: fillet translated and switched off: {}".format(name, "pass" if ok else "FAIL"))
            if not ok:
                fails.append((name, "step {}, {} switch-off commands".format(st.get("status"), len(offs))))
                continue
            on = dict(offs[0], params=dict(offs[0]["params"], suppressed=False))
            tj = os.path.join(HERE, "_switched_on.json")
            with open(tj, "w", encoding="utf-8") as fh:
                json.dump({"commands": script["commands"] + [on]}, fh)
            d, err = measure(tj)
            want = W * H * T - 4 * (R * R - math.pi * R * R / 4) * T
            got = ((d or {}).get("total") or {}).get("volume_mm3")
            ok = got is not None and abs(got - want) / want <= TOL
            print("  {}: switched on, the plate is rounded ({:.1f} of {:.1f}): {}".format(
                name, got or 0.0, want, "pass" if ok else "FAIL"))
            if not ok:
                fails.append((name, "switched on: {} not {} ({})".format(got, want, err)))
        else:
            ok = st.get("status") == "skipped" and st.get("switch_off_failed") and not offs
            print("  {}: refused fillet left out: {}".format(name, "pass" if ok else "FAIL"))
            if not ok:
                fails.append((name, "step {}, {} switch-off commands".format(st.get("status"), len(offs))))
    return fails


def linked_design_check():
    """A design linked into another one is linked in again (`component.insert_design` of its
    migrated file) and placed where Fusion had it at that step, checked against Fusion's bodies;
    without it the two steps are only frozen or left out."""
    import shutil
    src, host, want = linked_design_docs()
    lib = os.path.join(HERE, "_linked_library")
    out, exp = lib + "_out", lib + "_export"
    for d in (lib, out, exp):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    for doc in (src, host):
        with open(os.path.join(lib, doc["name"] + ".timeline.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
    with open(os.path.join(exp, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"designs": [{"step": d["name"] + ".step", "measure": {"volume_mm3": v}}
                               for d, v in ((src, 4800.0), (host, want))]}, fh)
    p = run([sys.executable, TRANSLATOR, lib, "--all", "--outdir", out, "--verify", "--against", exp,
             "--cli", CLI, "--jobs", "1"])
    fails = []
    try:
        with open(os.path.join(out, "rebuild-report.json"), encoding="utf-8") as fh:
            rep = {r["stem"]: r for r in json.load(fh)["designs"]}
    except (OSError, ValueError):
        print("  translator failed: FAIL")
        return [("LinkedDesign", "no report: " + (p.stderr or p.stdout or "")[-300:])]
    r = rep.get("LinkedPlate") or {}
    steps = {s.get("index"): s for s in r.get("steps") or []}
    for i, how in ((2, "recorded at the step"), (3, "Fusion's last placement")):
        s = steps.get(i) or {}
        ok = (s.get("status") == "translated" and (s.get("lockstep") or {}).get("ok") is True
              and s.get("linked_placement") == how)
        print("  linked occurrence {} ({}): {} {}".format(i, how, s.get("status"), "pass" if ok else "FAIL"))
        if not ok:
            fails.append(("LinkedDesign", "step {}: {} {} {}".format(
                i, s.get("status"), s.get("reason") or "", s.get("linked_placement"))))
    with open(os.path.join(out, "LinkedPlate.json"), encoding="utf-8") as fh:
        cmds = json.load(fh)["commands"]
    ins = [c for c in cmds if c["command"] == "component.insert_design"]
    reuse = len(ins) == 2 and ins[1]["params"].get("reuse") is True
    d, err = measure(os.path.join(out, "LinkedPlate.json"))
    got = (d or {}).get("total", {}).get("volume_mm3") or 0.0
    ok = reuse and abs(got - want) / want <= TOL and r.get("fidelity") == "exact"
    print("  linked plate: {} links, volume {:.1f} of {:.1f}, {}: {}".format(
        len(ins), got, want, r.get("fidelity"), "pass" if ok else "FAIL"))
    if not ok:
        fails.append(("LinkedDesign", "links {}, reuse {}, volume {} (err {}), grade {}".format(
            len(ins), reuse, got, err, r.get("fidelity"))))
    for d in (lib, out, exp):
        shutil.rmtree(d, ignore_errors=True)
    return fails


def write_open_shell_step(path, gap=0.0, top=True):
    """A 30 x 20 x 10 box as a STEP file the way some of Fusion's states bring a solid in: as an
    open shell (SHELL_BASED_SURFACE_MODEL), which both of SolidCraft's readers leave open. The top
    face stops `gap` short of the front wall's top edge (gap 0: it meets it); top=False leaves the
    top face out, so the shell has a hole. No pcurves, tolerance 0.01 mm, as Fusion writes it."""
    L, W, H = 30.0, 20.0, 10.0
    V = [(0, 0, 0), (L, 0, 0), (L, W, 0), (0, W, 0), (0, 0, H), (L, 0, H), (L, W, H), (0, W, H),
         (0, gap, H), (L, gap, H)]
    if gap:      # the top face's front edge 8-9 lies `gap` in from the wall's top edge 4-5
        faces = [([0, 3, 2, 1], (0, 0, -1)), ([0, 1, 5, 4], (0, -1, 0)), ([2, 3, 7, 6], (0, 1, 0)),
                 ([0, 4, 8, 7, 3], (-1, 0, 0)), ([1, 2, 6, 9, 5], (1, 0, 0)), ([8, 9, 6, 7], (0, 0, 1))]
    else:
        faces = [([0, 3, 2, 1], (0, 0, -1)), ([0, 1, 5, 4], (0, -1, 0)), ([2, 3, 7, 6], (0, 1, 0)),
                 ([0, 4, 7, 3], (-1, 0, 0)), ([1, 2, 6, 5], (1, 0, 0)), ([4, 5, 6, 7], (0, 0, 1))]
    if not top:
        faces = faces[:-1]
    out = []

    def ent(s):
        out.append("#{}={};".format(len(out) + 1, s))
        return "#{}".format(len(out))
    num = lambda v: repr(float(v)).replace("e", "E")
    pt = lambda q: ent("CARTESIAN_POINT('',({}))".format(",".join(num(c) for c in q)))
    dr = lambda d: ent("DIRECTION('',({}))".format(",".join(num(c) for c in d)))
    app = ent("APPLICATION_CONTEXT('automotive design')")
    ent("APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{})".format(app))
    prod = ent("PRODUCT('Body1','Body1','',({}))".format(ent("PRODUCT_CONTEXT('',{},'mechanical')".format(app))))
    pd = ent("PRODUCT_DEFINITION('design','',{},{})".format(
        ent("PRODUCT_DEFINITION_FORMATION('','',{})".format(prod)),
        ent("PRODUCT_DEFINITION_CONTEXT('part definition',{},'design')".format(app))))
    pds = ent("PRODUCT_DEFINITION_SHAPE('','',{})".format(pd))
    lu = ent("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    au = ent("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    su = ent("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    um = ent("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.01),{},'distance_accuracy_value','')".format(lu))
    ctx = ent("(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({}))"
              "GLOBAL_UNIT_ASSIGNED_CONTEXT(({},{},{}))REPRESENTATION_CONTEXT('',''))".format(um, lu, au, su))
    vp = [ent("VERTEX_POINT('',{})".format(pt(v))) for v in V]
    edges, fs = {}, []
    for loop, nrm in faces:
        oes = []
        for k in range(len(loop)):
            i, j = loop[k], loop[(k + 1) % len(loop)]
            a, b = min(i, j), max(i, j)
            if (a, b) not in edges:
                d = [V[b][c] - V[a][c] for c in range(3)]
                n = math.sqrt(sum(c * c for c in d))
                ln = ent("LINE('',{},{})".format(pt(V[a]), ent("VECTOR('',{},{})".format(
                    dr([c / n for c in d]), num(n)))))
                edges[(a, b)] = ent("EDGE_CURVE('',{},{},{},.T.)".format(vp[a], vp[b], ln))
            oes.append(ent("ORIENTED_EDGE('',*,*,{},{})".format(edges[(a, b)], ".T." if i == a else ".F.")))
        ref = (1, 0, 0) if abs(nrm[0]) < 0.5 else (0, 1, 0)
        pl = ent("PLANE('',{})".format(ent("AXIS2_PLACEMENT_3D('',{},{},{})".format(pt(V[loop[0]]), dr(nrm), dr(ref)))))
        bound = ent("FACE_OUTER_BOUND('',{},.T.)".format(ent("EDGE_LOOP('',({}))".format(",".join(oes)))))
        fs.append(ent("ADVANCED_FACE('',({}),{},.T.)".format(bound, pl)))
    model = ent("SHELL_BASED_SURFACE_MODEL('Body1',({}))".format(ent("OPEN_SHELL('',({}))".format(",".join(fs)))))
    origin = ent("AXIS2_PLACEMENT_3D('',{},{},{})".format(pt((0, 0, 0)), dr((0, 0, 1)), dr((1, 0, 0))))
    rep = ent("MANIFOLD_SURFACE_SHAPE_REPRESENTATION('',({},{}),{})".format(origin, model, ctx))
    ent("SHAPE_DEFINITION_REPRESENTATION({},{})".format(pds, rep))
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('golden'),'2;1');\n"
                 "FILE_NAME('golden.step','2026-12-22T00:00:00',(''),(''),'','','');\n"
                 "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
        fh.write("\n".join(out) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def open_state_body_check():
    """A body Fusion has as a solid that its state file brings in open (both readers leave it
    so): OpenShellSewn's top face stops 0.004 mm short of the wall it meets, and the end result
    sews it closed (`body.repair`, no face added) with the box's volume, so the design matches;
    OpenShellHole lacks its top face, its free edges bound a hole, the repair is refused and no
    face is patched in: the body stays open and the design does not match."""
    fails = []
    for name, gap, top in (("OpenShellSewn", 0.004, True), ("OpenShellHole", 0.0, False)):
        write_open_shell_step(os.path.join(HERE, name + ".base0.step"), gap, top)
        doc = design(name, [], [
            {"index": 0, "name": "Base Feature1", "entity": "BaseFeature", "suppressed": False,
             "state_step": {"file": name + ".base0.step", "scope": "feature", "bodies": ["Body1"]},
             "bodies_after": [solid("Body1", (0, 0, 0), (30, 20, 10), 6000.0)]}])
        tj, sj = os.path.join(HERE, name + ".timeline.json"), os.path.join(HERE, name + ".json")
        with open(tj, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        # the fast reader, as the runs use it (the default reader's reading sews worse)
        p = run([sys.executable, TRANSLATOR, tj, "-o", sj, "--step-reader", "cadmpeg"])
        try:
            with open(os.path.splitext(sj)[0] + ".coverage.json", encoding="utf-8") as fh:
                cov = json.load(fh)
            with open(sj, encoding="utf-8") as fh:
                cmds = json.load(fh)["commands"]
        except (OSError, ValueError):
            print("  {}: translator failed: FAIL".format(name))
            fails.append((name, "translator failed: " + (p.stderr or "")[-200:]))
            continue
        rep = cov.get("open_bodies_repaired") or {}
        repairs = sum(1 for c in cmds if c.get("command") == "body.repair")
        if top:
            d, err = measure(sj)
            got = ((d or {}).get("total") or {}).get("volume_mm3") or 0.0
            ok = (rep.get("repaired") == 1 and repairs == 1 and cov.get("final_bodies_match") is True
                  and abs(got - 6000.0) / 6000.0 <= TOL)
            print("  {}: repaired {}, final match {}, volume {:.4f} of 6000: {}".format(
                name, rep.get("repaired"), cov.get("final_bodies_match"), got, "pass" if ok else "FAIL"))
        else:
            ok = (rep.get("repaired") == 0 and repairs == 0 and cov.get("final_bodies_match") is False
                  and not any((c.get("params") or {}).get("patch_holes") for c in cmds))
            print("  {}: repaired {}, final match {}, {} repairs in the script: {}".format(
                name, rep.get("repaired"), cov.get("final_bodies_match"), repairs, "pass" if ok else "FAIL"))
        if not ok:
            fails.append((name, "record {}, {} repairs, final match {}".format(
                rep, repairs, cov.get("final_bodies_match"))))
    return fails


def other_export_check():
    """A design without history whose final state file brings its body in open (no top face): the
    STEP file of the safety export, where the same body is whole, is imported instead. An export
    that does not give Fusion's bodies either (it lacks the top as well) is not taken."""
    import timeline_to_solidcraft as t
    bad = []
    for name, whole in (("OtherExport", True), ("OtherExportOpen", False)):
        write_open_shell_step(os.path.join(HERE, name + ".basefinal.step"), 0.0, False)
        exp = os.path.join(HERE, name + ".export.step")
        write_open_shell_step(exp, 0.0, whole)
        doc = design(name, [], [])
        doc.update(final_state={"file": name + ".basefinal.step", "bodies": ["Body1"]}, final_meshes=[],
                   final_bodies=[solid("Body1", (0, 0, 0), (30, 20, 10), 6000.0)])
        tj, sj = os.path.join(HERE, name + ".timeline.json"), os.path.join(HERE, name + ".json")
        with open(tj, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        r = t.one(tj, sj, CLI, True, export_step=exp)
        t.compare_to_fusion(r, name, {})
        want = ("safety export", True, "imported-as-is") if whole else ("final state", False, "volume-mismatch")
        got = (r.get("import_source"), (r.get("import_bodies") or {}).get("ok"), r.get("fidelity"))
        if os.path.exists(os.path.join(HERE, name + ".sc")):
            os.remove(os.path.join(HERE, name + ".sc"))
        print("  {}: {}: {}".format(name, got, "pass" if got == want else "FAIL"))
        if got != want:
            bad.append((name, "{}, expected {}".format(got, want)))
    return bad


def error_behind_warnings_check():
    """A script the engine refuses after an import it warned about: SolidCraft 0.77 prints the
    warnings first, and the translator must still find the reason, `error: step 2 (solid.fillet)`.
    The import is the box without its top face, the fillet's edge is nowhere on it. The printed
    text is also checked on its own, for a SolidCraft that does not warn about this file."""
    import timeline_to_solidcraft as t
    want, fails = "error: step 2 (solid.fillet)", []
    step = os.path.join(HERE, "_warned.step")
    write_open_shell_step(step, 0.0, False)
    cmds = [{"command": "file.insert_step", "params": {"path": step, "name": "State", "reader": "cadmpeg"}},
            {"command": "solid.fillet", "params": {"edges": [[500, 0, 0]], "radius": 1}}]
    sj = os.path.join(HERE, "_warned.json")
    with open(sj, "w", encoding="utf-8") as fh:
        json.dump({"commands": cmds}, fh)
    printed = "a.json: step 1: warning: decode: kept 1 record\na.json: step 1: warning: Body1: error: left out\n"
    for what, err in (
            ("a check's reason", t._cli_json_run(CLI, ["eval"], cmds)[1]),
            ("the final build's reason", t.verify(CLI, sj).get("error")),
            ("warnings, then the error", t.cli_error(printed + want + ": no edge\nmore")[0]),
            ("no `error:` line", want if t.cli_error(printed + "crashed") == ["crashed"] else "missed")):
        ok = (err or "").startswith(want)
        print("  {}: {}".format(what, "pass" if ok else "FAIL: " + str(err)[:160]))
        if not ok:
            fails.append(("ErrorBehindWarnings", "{}: {}".format(what, str(err)[:160])))
    return fails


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

    print("\ngroup faces check")
    failures.extend(group_faces_check())

    print("\nreader names check")
    failures.extend(reader_names_check())

    print("\nclean build check")
    failures.extend(clean_build_check())

    print("\nother export check")
    failures.extend(other_export_check())

    print("\nface sketches check")
    failures.extend(face_sketches_check())

    print("\nslow undo check")
    failures.extend(slow_undo_check())

    print("\npattern seed check")
    failures.extend(pattern_seed_check())

    print("\nopposite change check")
    failures.extend(opposite_change_check())

    print("\nkept way check")
    failures.extend(kept_way_check())

    print("\nkernel ways check")
    failures.extend(kernel_ways_check())

    print("\nlinked design check")
    failures.extend(linked_design_check())

    print("\nswitched-off steps check")
    failures.extend(switched_off_check())

    print("\nopen state body check")
    failures.extend(open_state_body_check())

    print("\nerror behind warnings check")
    failures.extend(error_behind_warnings_check())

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
