import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_as_built_joint_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def as_built_step(joint_type=2):
    return {"index": 7, "name": "Joint1", "entity": "AsBuiltJoint",
            "x": {"props": {"jointMotion": {"jointType": joint_type,
                                             "rotationLimits": {}, "slideLimits": {}},
                            "occurrenceOne": {"name": "PartA:1", "full_path": "PartA:1"},
                            "occurrenceTwo": {"name": "PartB:1", "full_path": "PartB:1"}}}}


def context():
    return {"created_occurrences": {"PartA:1", "PartB:1"}}


class AsBuiltJointTests(unittest.TestCase):
    def test_revolute_as_built_joint(self):
        out = []
        MOD.emit_as_built_joint(as_built_step(1), out, context())
        self.assertEqual(out[0]["command"], "joint.as_built")
        self.assertEqual(out[0]["params"]["type"], "revolute")
        self.assertEqual(out[0]["params"]["a"], "PartA:1")
        self.assertEqual(out[0]["params"]["b"], "PartB:1")
        self.assertEqual(out[0]["params"]["name"], "Joint1")

    def test_slider_as_built_joint(self):
        out = []
        MOD.emit_as_built_joint(as_built_step(2), out, context())
        self.assertEqual(out[0]["params"]["type"], "slider")

    def test_missing_occurrence_is_refused(self):
        with self.assertRaises(MOD.Skip):
            MOD.emit_as_built_joint(as_built_step(), [], {"created_occurrences": set()})

    def test_limits_are_refused(self):
        step = as_built_step()
        step["x"]["props"]["jointMotion"]["slideLimits"] = {"items": [1]}
        with self.assertRaises(MOD.Skip):
            MOD.emit_as_built_joint(step, [], context())

    def test_unsupported_type_is_refused(self):
        with self.assertRaises(MOD.Skip):
            MOD.emit_as_built_joint(as_built_step(99), [], context())


if __name__ == "__main__":
    unittest.main()
