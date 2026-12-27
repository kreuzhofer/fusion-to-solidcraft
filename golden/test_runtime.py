import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock


MODULE_PATH = pathlib.Path(__file__).resolve().parents[1] / "timeline_to_solidcraft.py"
SPEC = importlib.util.spec_from_file_location("timeline_to_solidcraft_runtime_test", MODULE_PATH)
TRANSLATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSLATOR)
NIGHTLOOP_PATH = pathlib.Path(__file__).resolve().parents[1] / "fusion" / "nightloop.py"
NIGHTLOOP_SPEC = importlib.util.spec_from_file_location("nightloop_runtime_test", NIGHTLOOP_PATH)
NIGHTLOOP = importlib.util.module_from_spec(NIGHTLOOP_SPEC)
NIGHTLOOP_SPEC.loader.exec_module(NIGHTLOOP)
MIGRATE_PATH = pathlib.Path(__file__).resolve().parents[1] / "migrate.py"
MIGRATE_SPEC = importlib.util.spec_from_file_location("migrate_runtime_test", MIGRATE_PATH)
MIGRATE = importlib.util.module_from_spec(MIGRATE_SPEC)
MIGRATE_SPEC.loader.exec_module(MIGRATE)
GOLDEN_PATH = pathlib.Path(__file__).resolve().with_name("run_golden.py")
GOLDEN_SPEC = importlib.util.spec_from_file_location("golden_runtime_test", GOLDEN_PATH)
GOLDEN = importlib.util.module_from_spec(GOLDEN_SPEC)
GOLDEN_SPEC.loader.exec_module(GOLDEN)


class RuntimeTests(unittest.TestCase):
    def test_fillet_body_uses_only_unambiguous_built_body(self):
        step = {"x": {"bodies": [{"name": "FusionBody"}]}}
        self.assertEqual(TRANSLATOR._fillet_body(step, {"names": {}, "built": [{"name": "SolidBody"}]}), "SolidBody")
        self.assertIsNone(TRANSLATOR._fillet_body(step, {"names": {}, "built": [{"name": "A"}, {"name": "B"}]}))

    def test_choose_edge_ref_is_conservative(self):
        point = [0.5, 0.0, 0.0]
        edges = [
            {"index": 4, "mid": [0.0, 0.0, 0.0], "start": [-1.0, 0.0, 0.0], "end": [1.0, 0.0, 0.0], "length": 2.0},
            {"index": 7, "mid": [0.5, 0.0, 0.0], "start": [0.5, -1.0, 0.0], "end": [0.5, 1.0, 0.0], "length": 2.0},
        ]
        self.assertEqual(TRANSLATOR._choose_edge_ref(point, edges, "Body"), {"body": "Body", "index": 7})
        tied = [dict(edges[0], mid=[0.5, 0.0, 0.0]), dict(edges[1])]
        self.assertIsNone(TRANSLATOR._choose_edge_ref(point, tied, "Body"))
        context = [[0.5, 0.5, 0.0], [0.5, -0.5, 0.0], [0.5, 0.25, 0.0]]
        self.assertEqual(TRANSLATOR._choose_edge_ref(point, tied, "Body", context),
                         {"body": "Body", "index": 7})

    def test_recover_fillet_pick_updates_only_ambiguous_command(self):
        commands = [{"command": "solid.fillet", "params": {"body": "Body", "edges": [[0.5, 0.0, 0.0]], "radius": 1}}]
        error = "step 1 (solid.fillet): invalid parameters: [0.5, 0.0, 0.0] is equally near 2 edges"
        edges = [
            {"index": 4, "mid": [0.0, 0.0, 0.0], "start": [-1.0, 0.0, 0.0], "end": [1.0, 0.0, 0.0], "length": 2.0},
            {"index": 7, "mid": [0.5, 0.0, 0.0], "start": [0.5, -1.0, 0.0], "end": [0.5, 1.0, 0.0], "length": 2.0},
        ]
        with mock.patch.object(TRANSLATOR, "_cli_json", return_value=([{"body": "Body", "edges": edges}], None)) as query:
            recovered = TRANSLATOR._recover_fillet_pick("cli", commands, error, {}, {})
        self.assertIsNotNone(recovered)
        index, command = recovered
        self.assertEqual(index, 0)
        self.assertEqual(command["params"]["edges"], [{"body": "Body", "index": 7}])
        self.assertEqual(commands[0]["params"]["edges"], [[0.5, 0.0, 0.0]])
        self.assertEqual(query.call_args.args[2][-1]["command"], "model.edges")

