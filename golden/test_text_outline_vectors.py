import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

if "adsk" not in sys.modules:
    adsk = types.ModuleType("adsk")
    adsk.core = types.ModuleType("adsk.core")
    adsk.fusion = types.ModuleType("adsk.fusion")
    sys.modules["adsk"] = adsk
    sys.modules["adsk.core"] = adsk.core
    sys.modules["adsk.fusion"] = adsk.fusion

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "extract_text_outline_test", os.path.join(REPO, "fusion", "ExtractTimeline", "ExtractTimeline.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class Curve3DVector:
    def __init__(self, items):
        self.items = items

    def __len__(self):
        return len(self.items)

    def __iter__(self):
        return iter(self.items)


class Line3D:
    pass


class TextOutlineTests(unittest.TestCase):
    def test_direct_vector_is_iterated(self):
        curve = Line3D()
        self.assertEqual(MOD.text_curve_items(Curve3DVector([curve])), [curve])

    def test_nested_vector_is_flattened(self):
        curve = Line3D()
        nested = [Curve3DVector([curve])]
        self.assertEqual(MOD.text_curve_items(nested), [curve])

    def test_sketch_text_uses_flattened_outline(self):
        curve = Line3D()
        text = types.SimpleNamespace(
            text="Region", fontName="Calibri", height=1.0, heightParameter=None,
            textStyle=1, isHorizontalFlip=False, isVerticalFlip=False, angle=0.0,
            definition=None, asCurves=lambda: [Curve3DVector([curve])])
        sketch = types.SimpleNamespace(
            sketchTexts=types.SimpleNamespace(count=1, item=lambda _i: text))
        with mock.patch.object(MOD, "token_of", return_value="token"), \
                mock.patch.object(MOD, "get", side_effect=lambda obj, name: getattr(obj, name, None)), \
                mock.patch.object(MOD, "bbox_of", return_value=None), \
                mock.patch.object(MOD, "describe_any", return_value=None), \
                mock.patch.object(MOD, "geometry_curve", side_effect=lambda c: {"type": type(c).__name__}):
            result = MOD.sketch_texts(sketch)
        self.assertEqual(result[0]["outline_count"], 1)
        self.assertEqual(result[0]["outline"], [{"type": "Line3D"}])

    def test_incomplete_outline_requires_reexport(self):
        seen = {"schema": 27, "timeline": [{"sketch": {"texts": [{
            "outline_count": 1, "outline": [{"type": "Curve3DVector"}]}]}}]}
        self.assertTrue(MOD.text_outlines_incomplete(seen))
        self.assertFalse(MOD.still_current(seen))

    def test_suppressed_empty_outline_requires_reexport(self):
        seen = {"schema": 27, "timeline": [{"suppressed": True, "sketch": {"texts": [{
            "outline_count": 0, "outline": []}]}}]}
        self.assertTrue(MOD.text_outlines_incomplete(seen))
        self.assertFalse(MOD.still_current(seen))

    def test_current_suppressed_file_reextracts_only_when_unsuppression_enabled(self):
        seen = {"schema": 29, "timeline": [{"suppressed": True, "sketch": {"texts": [{
            "outline_count": 0, "outline": []}]}}]}
        with mock.patch.object(MOD, "UNSUPPRESS_FOR_EXTRACTION", False):
            self.assertTrue(MOD.still_current(seen))
        with mock.patch.object(MOD, "UNSUPPRESS_FOR_EXTRACTION", True):
            self.assertFalse(MOD.still_current(seen))

    def test_clean_and_current_files_stay_current(self):
        clean = {"schema": 27, "timeline": [{"sketch": {"texts": [{
            "outline_count": 1, "outline": [{"type": "Line3D"}]}]}}]}
        self.assertFalse(MOD.text_outlines_incomplete(clean))
        self.assertTrue(MOD.still_current(clean))
        current = dict(clean, schema=29)
        self.assertTrue(MOD.still_current(current))


if __name__ == "__main__":
    unittest.main()
