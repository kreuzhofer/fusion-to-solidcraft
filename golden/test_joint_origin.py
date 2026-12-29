import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_joint_origin_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def occurrence(name="Halter:1", component="Halter", full_path=None):
    return {"index": 0, "entity": "Occurrence", "component": component,
            "occurrence_name": name, "name": name, "full_path": full_path or name}


def origin_step():
    return {"index": 65, "name": "Minuspol", "entity": "JointOrigin", "parent_component": "Halter",
            "x": {"props": {"geometry": {"origin": {"_": "point", "mm": [-37.25, 0, 0]}},
                            "primaryAxisVector": {"_": "vector", "v": [1, 0, 0]},
                            "thirdAxisVector": {"_": "vector", "v": [0, -1, 0]}}}}


def joint_reference():
    return {"index": 1, "entity": "Joint", "x": {"props": {
        "geometryOrOriginOne": {"timeline_index": 65},
        "occurrenceOne": {"_": "occurrence", "name": "Halter:1", "full_path": "Halter:1"}}}}


class JointOriginTests(unittest.TestCase):
    def test_origin_uses_joint_occurrence_and_axes(self):
        doc = {"timeline": [occurrence(), origin_step(), joint_reference()]}
        ctx = MOD._occurrence_context(doc)
        out = []
        MOD.emit_joint_origin(origin_step(), out, ctx)
        params = out[0]["params"]
        self.assertEqual(out[0]["command"], "joint.origin")
        self.assertEqual(params["occurrence"], "Halter:1")
        self.assertEqual(params["point"], [-37.25, 0.0, 0.0])
        self.assertEqual(params["x"], [1.0, 0.0, 0.0])
        self.assertEqual(params["z"], [0.0, -1.0, 0.0])

    def test_unique_component_occurrence_is_fallback(self):
        doc = {"timeline": [occurrence(), origin_step()]}
        ctx = MOD._occurrence_context(doc)
        out = []
        MOD.emit_joint_origin(origin_step(), out, ctx)
        self.assertEqual(out[0]["params"]["occurrence"], "Halter:1")

    def test_ambiguous_component_occurrence_is_refused(self):
        doc = {"timeline": [occurrence(), occurrence("Halter:2"), origin_step()]}
        ctx = MOD._occurrence_context(doc)
        with self.assertRaises(MOD.Skip):
            MOD.emit_joint_origin(origin_step(), [], ctx)

    def test_missing_axes_are_refused(self):
        step = origin_step()
        del step["x"]["props"]["primaryAxisVector"]
        with self.assertRaises(MOD.Skip):
            MOD.emit_joint_origin(step, [], MOD._occurrence_context({"timeline": [step]}))

    def test_nested_occurrence_path_is_refused(self):
        doc = {"timeline": [occurrence(full_path="Root/Child"), origin_step()]}
        ctx = MOD._occurrence_context(doc)
        with self.assertRaises(MOD.Skip):
            MOD.emit_joint_origin(origin_step(), [], ctx)

    def test_duplicate_origin_names_get_unique_suffixes(self):
        first = origin_step()
        second = origin_step()
        second["index"] = 66
        doc = {"timeline": [occurrence(), first, second]}
        ctx = MOD._occurrence_context(doc)
        out = []
        MOD.emit_joint_origin(first, out, ctx)
        MOD.emit_joint_origin(second, out, ctx)
        self.assertEqual([c["params"]["name"] for c in out], ["Minuspol", "Minuspol (2)"])
        self.assertEqual(ctx["joint_origin_names"][65], "Minuspol")
        self.assertEqual(ctx["joint_origin_names"][66], "Minuspol (2)")


if __name__ == "__main__":
    unittest.main()
