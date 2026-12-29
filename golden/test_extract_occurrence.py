import importlib.util
import os
import sys
import types
import unittest
from types import SimpleNamespace

for name in ("adsk", "adsk.core", "adsk.fusion"):
    sys.modules.setdefault(name, types.ModuleType(name))

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "extract_timeline_occurrence_test", os.path.join(REPO, "fusion", "ExtractTimeline", "ExtractTimeline.py"))
EXTRACT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXTRACT)


class Matrix:
    def asArray(self):
        return [1.0, 0.0, 0.0, 0.0,
                0.0, 1.0, 0.0, 0.0,
                0.0, 0.0, 1.0, 0.0,
                0.0, 0.0, 0.0, 1.0]


class OccurrenceMetadataTests(unittest.TestCase):
    def test_describe_occurrence_records_stable_ids(self):
        component = SimpleNamespace(name="Part", id=42, entityToken="component-token")
        occurrence = SimpleNamespace(
            component=component, sourceComponent=component, name="Part:1", entityToken="occurrence-token",
            fullPathName="Part:1", isReferencedComponent=False, isGrounded=True, isLightBulbOn=True,
            transform=Matrix(), transform2=None, initialTransform=None,
            bRepBodies=SimpleNamespace(count=2), documentReference=None)
        rec = EXTRACT.describe_occurrence(occurrence)
        self.assertEqual(rec["component"], "Part")
        self.assertEqual(rec["component_id"], 42)
        self.assertEqual(rec["component_token"], "component-token")
        self.assertEqual(rec["source_component_id"], 42)
        self.assertEqual(rec["source_component_token"], "component-token")
        self.assertEqual(rec["occurrence_name"], "Part:1")
        self.assertEqual(rec["occurrence_token"], "occurrence-token")
        self.assertEqual(rec["bodies"], 2)

    def test_still_current_reextracts_only_occurrences_missing_ids(self):
        seen = {"schema": 27, "timeline": [{"entity": "Occurrence"}]}
        self.assertFalse(EXTRACT.still_current(seen))
        seen["timeline"][0].update(component_id=42, occurrence_token="occurrence-token")
        self.assertTrue(EXTRACT.still_current(seen))
        self.assertTrue(EXTRACT.still_current({"schema": 27, "timeline": []}))


if __name__ == "__main__":
    unittest.main()
