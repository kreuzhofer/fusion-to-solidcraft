import importlib.util
import os
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_extrude_groups_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def profile(sketch):
    return {"sketch": sketch, "kind": "region"}


class ExtrudeProfileGroupTests(unittest.TestCase):
    def test_join_splits_profiles_by_sketch(self):
        profiles = [profile("A"), profile("A"), profile("B")]
        step = {"operation": 0, "profiles": profiles}
        calls = []

        def emit(one, _out, _ctx):
            calls.append(one["profiles"])
            return {}

        with mock.patch.object(MOD, "_emit_extrude_one", side_effect=emit):
            MOD.emit_extrude(step, [], {})
        self.assertEqual(calls, [[profiles[0], profiles[1]], [profiles[2]]])

    def test_intersect_is_not_split(self):
        profiles = [profile("A"), profile("B")]
        step = {"operation": 2, "profiles": profiles}
        with mock.patch.object(MOD, "_emit_extrude_one", return_value={}) as emit:
            MOD.emit_extrude(step, [], {})
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0]["profiles"], profiles)

    def test_single_sketch_is_not_split(self):
        profiles = [profile("A"), profile("A")]
        step = {"operation": 0, "profiles": profiles}
        with mock.patch.object(MOD, "_emit_extrude_one", return_value={}) as emit:
            MOD.emit_extrude(step, [], {})
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0]["profiles"], profiles)


if __name__ == "__main__":
    unittest.main()
