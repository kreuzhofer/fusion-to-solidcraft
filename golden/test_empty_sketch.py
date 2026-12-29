import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_empty_sketch_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def context():
    return {"sketches": set(), "sketch_recs": {}, "plane_specs": {}, "sc_sketch": {}}


def empty_sketch():
    return {"name": "Sketch1", "plane": {"name": "XY", "kind": "ConstructionPlane"},
            "curves": [], "points": [], "constraints": [], "dimensions": [],
            "profile_count": 0, "texts": []}


class EmptySketchTests(unittest.TestCase):
    def test_empty_sketch_is_preserved(self):
        ctx = context()
        out = []
        detail = MOD.emit_sketch({"sketch": empty_sketch()}, out, ctx)
        self.assertTrue(detail["empty"])
        self.assertEqual(detail["curves_made"], 0)
        self.assertEqual(out[0]["command"], "sketch.create")
        self.assertIn("Sketch1", ctx["sketches"])

    def test_missing_profile_count_is_refused(self):
        sk = empty_sketch()
        del sk["profile_count"]
        with self.assertRaises(MOD.Skip):
            MOD.emit_sketch({"sketch": sk}, [], context())

    def test_text_only_sketch_keeps_existing_behavior(self):
        sk = empty_sketch()
        sk["texts"] = [{"token": "text1"}]
        ctx = context()
        out = []
        detail = MOD.emit_sketch({"sketch": sk}, out, ctx)
        self.assertEqual(detail["texts"], 1)
        self.assertNotIn("empty", detail)
        self.assertEqual(out, [])
        self.assertNotIn("Sketch1", ctx["sc_sketch"])


if __name__ == "__main__":
    unittest.main()
