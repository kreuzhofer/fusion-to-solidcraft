import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_sketch_plane_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class SketchPlaneFrameTests(unittest.TestCase):
    def test_recorded_frame_overrides_named_yz_plane(self):
        sk = {"plane": {"name": "YZ"},
              "transform": [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 0, 1]}
        spec = MOD._sketch_plane_spec(sk)
        self.assertEqual(spec["x_dir"], [0, 0, -1])
        self.assertEqual(spec["y_dir"], [0, 1, 0])
        self.assertEqual(spec["origin"], [0, 0, 0])

    def test_identity_origin_plane_keeps_named_plane(self):
        sk = {"plane": {"name": "XY"},
              "transform": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]}
        self.assertEqual(MOD._sketch_plane_spec(sk), "XY")

    def test_non_origin_identity_still_uses_recorded_frame(self):
        sk = {"plane": {"name": "Custom"},
              "transform": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]}
        spec = MOD._sketch_plane_spec(sk)
        self.assertEqual(spec["x_dir"], [1, 0, 0])
        self.assertEqual(spec["y_dir"], [0, 1, 0])

    def test_named_origin_plane_is_fallback(self):
        self.assertEqual(MOD._sketch_plane_spec({"plane": {"name": "YZ"}}), "YZ")

    def test_non_origin_plane_without_frame_is_refused(self):
        with self.assertRaises(MOD.Skip):
            MOD._sketch_plane_spec({"plane": {"name": "Custom"}})


if __name__ == "__main__":
    unittest.main()
