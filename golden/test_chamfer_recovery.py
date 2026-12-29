import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("timeline_chamfer_recovery_test", os.path.join(REPO, "timeline_to_solidcraft.py"))
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class ChamferRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.commands = [{"command": "solid.chamfer", "params": {"edges": [[1.0, 1.0, 1.0]], "distance": 1}}]
        self.error = ("step 1 (solid.chamfer): invalid parameters for `solid.chamfer`: "
                      "[1.0, 1.0, 1.0] lies on edges of 2 bodies, A and B: "
                      "name the one to chamfer with `body`")

    def step(self, name="A", count=1):
        return {"x": {"body_count": count, "bodies": [{"name": name}]}}

    def multi_step(self, faces=None, same_box=False):
        box_a = [[0.0, 0.0, 0.0], [20.0, 20.0, 20.0]] if same_box else [[0.0, 0.0, 0.0], [2.0, 2.0, 2.0]]
        box_b = [[0.0, 0.0, 0.0], [20.0, 20.0, 20.0]] if same_box else [[10.0, 10.0, 10.0], [12.0, 12.0, 12.0]]
        return {
            "edge_count": 2,
            "edge_sets": [{"edge_points": [[1.0, 1.0, 1.0], [11.0, 11.0, 11.0]],
                            "distance": {"expression": "1 mm", "value_mm": 1}}],
            "x": {"body_count": 2,
                  "bodies": [{"name": "A", "bbox_mm": box_a}, {"name": "B", "bbox_mm": box_b}],
                  "faces": faces or []},
        }

    def test_recovers_unique_exact_name_despite_volume_drift(self):
        ctx = {"built": [{"name": "A", "volume_mm3": 120}, {"name": "B"}],
               "names": {}, "groups": {}}
        recovered = MOD._recover_chamfer_body("cli", self.commands, self.error, self.step(), ctx)
        self.assertIsNotNone(recovered)
        index, command = recovered
        self.assertEqual(index, 0)
        self.assertEqual(command["params"]["body"], "A")
        self.assertNotIn("body", self.commands[0]["params"])

    def test_recovers_previously_mapped_name(self):
        ctx = {"built": [{"name": "SolidA"}, {"name": "B"}],
               "names": {"FusionA": "SolidA"}, "groups": {}}
        recovered = MOD._recover_chamfer_body("cli", self.commands, self.error, self.step("FusionA"), ctx)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered[1]["params"]["body"], "SolidA")

    def test_duplicate_exact_names_are_refused(self):
        ctx = {"built": [{"name": "A"}, {"name": "A"}], "names": {}, "groups": {}}
        self.assertIsNone(MOD._recover_chamfer_body("cli", self.commands, self.error, self.step(), ctx))

    def test_conflicting_exact_and_mapped_names_are_refused(self):
        ctx = {"built": [{"name": "A"}, {"name": "B"}],
               "names": {"A": "B"}, "groups": {}}
        self.assertIsNone(MOD._recover_chamfer_body("cli", self.commands, self.error, self.step(), ctx))

    def test_unrelated_chamfer_error_is_refused(self):
        ctx = {"built": [{"name": "A"}], "names": {}, "groups": {}}
        error = "step 1 (solid.chamfer): SMLib chamfer: operation: the blend failed (status 1001)"
        self.assertIsNone(MOD._recover_chamfer_body("cli", self.commands, error, self.step(), ctx))

    def test_grouped_target_is_refused(self):
        ctx = {"built": [{"name": "A"}, {"name": "B"}],
               "names": {"A": "A"}, "groups": {"A": ["A", "B"]}}
        self.assertIsNone(MOD._recover_chamfer_body("cli", self.commands, self.error, self.step(), ctx))

    def test_splits_chamfer_by_recorded_body(self):
        ctx = {"built": [{"name": "A"}, {"name": "B"}], "names": {}, "groups": {}}
        out = []
        detail = MOD.emit_chamfer(self.multi_step(), out, ctx)
        self.assertEqual(len(out), 2)
        self.assertEqual([c["params"]["body"] for c in out], ["A", "B"])
        self.assertEqual(out[0]["params"]["edges"], [[1.0, 1.0, 1.0]])
        self.assertEqual(out[1]["params"]["edges"], [[11.0, 11.0, 11.0]])
        self.assertEqual(detail["body_split_commands"], 1)
        self.assertEqual(detail["edge_sets"], 1)

    def test_face_boxes_disambiguate_overlapping_body_boxes(self):
        faces = [
            {"body": "A", "bbox_mm": [[0.0, 0.0, 0.0], [2.0, 2.0, 2.0]]},
            {"body": "B", "bbox_mm": [[10.0, 10.0, 10.0], [12.0, 12.0, 12.0]]},
        ]
        ctx = {"built": [{"name": "A"}, {"name": "B"}], "names": {}, "groups": {}}
        out = []
        MOD.emit_chamfer(self.multi_step(faces=faces, same_box=True), out, ctx)
        self.assertEqual([c["params"]["body"] for c in out], ["A", "B"])

    def test_ambiguous_split_is_not_guessed(self):
        ctx = {"built": [{"name": "A"}, {"name": "B"}], "names": {}, "groups": {}}
        out = []
        MOD.emit_chamfer(self.multi_step(same_box=True), out, ctx)
        self.assertEqual(len(out), 1)
        self.assertNotIn("body", out[0]["params"])


if __name__ == "__main__":
    unittest.main()
