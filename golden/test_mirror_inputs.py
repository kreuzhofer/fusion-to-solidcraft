import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_mirror_inputs_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)

PLANE = {"_": "construction_plane", "origin": [0, 0, 0], "normal": [0, 1, 0]}


def mirror_step(items):
    return {"x": {"inputs": {"inputEntities": {"_": "list", "count": len(items), "items": items}},
                  "props": {"mirrorPlane": PLANE},
                  "bodies": [{"name": "MirrorResult"}]}}


def context():
    return {"timeline": {
        1: {"x": {"bodies": [{"name": "SourceA"}]}},
        2: {"x": {"bodies": [{"name": "SourceB"}, {"name": "SourceA"}]}}},
        "names": {"SourceA": "BuiltA", "SourceB": "BuiltB"}, "groups": {}}


class MirrorInputTests(unittest.TestCase):
    def test_feature_inputs_use_their_source_bodies(self):
        step = mirror_step([
            {"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1},
            {"_": "object", "type": "ExtrudeFeature", "name": "Extrude2", "timeline_index": 2}])
        out = []
        MOD.emit_mirror(step, out, context())
        self.assertEqual(out[0]["params"]["bodies"], ["BuiltA", "BuiltB"])
        self.assertNotIn("MirrorResult", out[0]["params"]["bodies"])
        self.assertEqual(out[0]["params"]["plane"], {"origin": [0, 0, 0], "normal": [0, 1, 0]})

    def test_direct_body_selection_still_works(self):
        step = mirror_step([{"_": "body", "body": {"name": "SourceA"}}])
        out = []
        MOD.emit_mirror(step, out, context())
        self.assertEqual(out[0]["params"]["bodies"], ["BuiltA"])

    def test_missing_input_feature_is_refused(self):
        step = mirror_step([{"_": "object", "type": "ExtrudeFeature", "name": "Missing",
                             "timeline_index": 99}])
        with self.assertRaises(MOD.Skip):
            MOD.emit_mirror(step, [], context())

    def test_feature_without_recorded_bodies_is_refused(self):
        step = mirror_step([{"_": "object", "type": "ExtrudeFeature", "name": "Empty",
                             "timeline_index": 3}])
        ctx = context()
        ctx["timeline"][3] = {"x": {"bodies": []}}
        with self.assertRaises(MOD.Skip):
            MOD.emit_mirror(step, [], ctx)

    def test_overlapping_source_forces_combine(self):
        step = mirror_step([{"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1}])
        step["x"]["props"]["isCombine"] = False
        ctx = context()
        ctx["timeline"][1] = {"x": {"bodies": [{"name": "SourceA", "bbox_mm": [[-5, -5, 0], [5, 5, 10]]}]}}
        self.assertTrue(MOD._mirror_should_combine(step, ctx))

    def test_disjoint_source_does_not_force_combine(self):
        step = mirror_step([{"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1}])
        step["x"]["props"]["isCombine"] = False
        ctx = context()
        ctx["timeline"][1] = {"x": {"bodies": [{"name": "SourceA", "bbox_mm": [[0, 0, 0], [10, 10, 10]]}]}}
        self.assertFalse(MOD._mirror_should_combine(step, ctx))

    def test_mixed_sources_do_not_force_combine(self):
        step = mirror_step([{"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1}])
        step["x"]["props"]["isCombine"] = False
        ctx = context()
        ctx["timeline"][1] = {"x": {"bodies": [
            {"name": "SourceA", "bbox_mm": [[-5, -5, 0], [5, 5, 10]]},
            {"name": "SourceB", "bbox_mm": [[0, 0, 0], [10, 10, 10]]}]}}
        self.assertFalse(MOD._mirror_should_combine(step, ctx))

    def test_recorded_combine_is_preserved(self):
        step = mirror_step([{"_": "object", "type": "ExtrudeFeature", "name": "Extrude1", "timeline_index": 1}])
        step["x"]["props"]["isCombine"] = True
        ctx = context()
        ctx["timeline"][1] = {"x": {"bodies": [{"name": "SourceA", "bbox_mm": [[0, 0, 0], [10, 10, 10]]}]}}
        self.assertTrue(MOD._mirror_should_combine(step, ctx))


if __name__ == "__main__":
    unittest.main()
