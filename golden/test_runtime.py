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
    def test_run_cli_records_duration_and_command(self):
        ctx = TRANSLATOR.begin_runtime()
        try:
            with mock.patch.object(TRANSLATOR.subprocess, "run",
                                   return_value=subprocess.CompletedProcess(["cli"], 0)):
                result = TRANSLATOR.run_cli(["cli", "eval", "script.json"], timeout=12)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(len(ctx["calls"]), 1)
            call = ctx["calls"][0]
            self.assertEqual(call["command"], "solidcraft-cli eval")
            self.assertEqual(call["timeout_seconds"], 12)
            self.assertFalse(call["cancelled"])
            self.assertGreaterEqual(call["seconds"], 0)
        finally:
            TRANSLATOR.end_runtime(ctx)

    def test_regular_timeout_is_not_design_cancellation(self):
        ctx = TRANSLATOR.begin_runtime()
        try:
            with mock.patch.object(TRANSLATOR.subprocess, "run",
                                   side_effect=subprocess.TimeoutExpired(["cli"], 1)):
                with self.assertRaises(subprocess.TimeoutExpired):
                    TRANSLATOR.run_cli(["cli", "eval"], timeout=1)
            self.assertFalse(ctx["interrupted"])
            self.assertEqual(ctx["calls"][0]["error"], "timeout")
        finally:
            TRANSLATOR.end_runtime(ctx)

    def test_zero_cancel_time_interrupts_before_cli(self):
        ctx = TRANSLATOR.begin_runtime(cancel_seconds=0)
        try:
            with mock.patch.object(TRANSLATOR.subprocess, "run") as run:
                with self.assertRaises(TRANSLATOR.DesignCancelled):
                    TRANSLATOR.run_cli(["cli", "eval"], timeout=10)
            run.assert_not_called()
            self.assertTrue(ctx["interrupted"])
        finally:
            TRANSLATOR.end_runtime(ctx)

    def test_cancel_deadline_timeout_is_cancellation(self):
        ctx = TRANSLATOR.begin_runtime()
        try:
            ctx["deadline"] = TRANSLATOR.time.monotonic() + 0.001
            with mock.patch.object(TRANSLATOR.subprocess, "run",
                                   side_effect=subprocess.TimeoutExpired(["cli"], 0.001)):
                with self.assertRaises(TRANSLATOR.DesignCancelled):
                    TRANSLATOR.run_cli(["cli", "eval"], timeout=10)
            self.assertTrue(ctx["interrupted"])
        finally:
            TRANSLATOR.end_runtime(ctx)

    def test_time_limit_uses_only_known_duration(self):
        long = {"runtime": {"design_seconds": 120, "interrupted": False}}
        self.assertTrue(TRANSLATOR.omit_for_time_limit(long, 60))
        self.assertFalse(TRANSLATOR.omit_for_time_limit(long, 120))
        self.assertFalse(TRANSLATOR.omit_for_time_limit({}, 60))
        self.assertFalse(TRANSLATOR.omit_for_time_limit(long, None))
        interrupted = {"runtime": {"design_seconds": 30, "interrupted": True}}
        self.assertFalse(TRANSLATOR.omit_for_time_limit(interrupted, 60))

    def test_finalize_runtime_marks_interruption(self):
        ctx = TRANSLATOR.begin_runtime()
        try:
            ctx["calls"] = [{"command": "solidcraft-cli eval", "seconds": 1.25,
                             "timeout_seconds": 10, "error": None, "cancelled": False}]
            report = {"fidelity": "exact", "direct_import": True, "sc_file": "old.sc",
                      "geometry_sc": {"file": "old.geometry.sc"}, "verify": {"ok": True}}
            TRANSLATOR.finalize_runtime(report, ctx)
            self.assertEqual(report["status"], "completed")
            self.assertEqual(report["runtime"]["cli_seconds"], 1.25)
            self.assertEqual(report["cli_statistics"]["calls"], 1)
            self.assertEqual(report["fidelity"], "exact")
            TRANSLATOR.finalize_runtime(report, ctx, interrupted=True)
            self.assertEqual(report["status"], "interrupted")
            self.assertNotIn("fidelity", report)
            self.assertNotIn("direct_import", report)
            self.assertIsNone(report["sc_file"])
            self.assertNotIn("geometry_sc", report)
            self.assertFalse(report["verify"]["ok"])
            self.assertEqual(report["verify"]["error"], "cancelled")
            self.assertTrue(report["runtime"]["interrupted"])
        finally:
            TRANSLATOR.end_runtime(ctx)

    def test_aggregate_runtime_includes_reused_and_omitted(self):
        reports = [
            {"runtime": {"design_seconds": 10, "cli_seconds": 2, "interrupted": False},
             "cli_calls": [{"command": "solidcraft-cli eval", "seconds": 2}]},
            {"runtime": {"design_seconds": 20, "cli_seconds": 3, "interrupted": True},
             "cli_calls": [{"command": "solidcraft-cli run", "seconds": 3}]},
        ]
        stats = TRANSLATOR.aggregate_runtime(reports, [{"stem": "omitted"}])
        self.assertEqual(stats["designs"], 2)
        self.assertEqual(stats["with_runtime"], 2)
        self.assertEqual(stats["cli_calls"], 2)
        self.assertEqual(stats["cli_seconds"], 5)
        self.assertEqual(stats["interrupted"], 1)
        self.assertEqual(stats["omitted"], 1)

    def test_nightloop_propagates_runtime_options(self):
        self.assertEqual(NIGHTLOOP.runtime_args(60, 30, 120),
                         ["--time-limit", "60", "--cancel-time", "30", "--verify-timeout", "120"])
        self.assertEqual(NIGHTLOOP.runtime_args(None, 1), ["--cancel-time", "1"])
        self.assertEqual(NIGHTLOOP.runtime_args(None, None), [])
        self.assertEqual(NIGHTLOOP.runtime_args(60, 30, 120, True, True),
                         ["--time-limit", "60", "--cancel-time", "30", "--verify-timeout", "120",
                          "--no-retry", "--constraints"])
        with mock.patch.object(NIGHTLOOP, "step", return_value=(0, [])) as step, \
                mock.patch.object(NIGHTLOOP, "say"):
            NIGHTLOOP.translate_and_plan(4, 1, 60, 30, 120, True, True)
        translator_cmd = step.call_args_list[0].args[1]
        next_cmd = step.call_args_list[1].args[1]
        for flag, value in (("--time-limit", "60"), ("--cancel-time", "30"),
                            ("--verify-timeout", "120")):
            self.assertIn(flag, translator_cmd)
            self.assertEqual(translator_cmd[translator_cmd.index(flag) + 1], value)
        self.assertNotIn("--verify-timeout", next_cmd)
        self.assertIn("--no-retry", translator_cmd)
        self.assertIn("--constraints", translator_cmd)
        self.assertNotIn("--no-retry", next_cmd)
        self.assertNotIn("--constraints", next_cmd)

    def test_golden_runner_propagates_all_time_options(self):
        args = SimpleNamespace(time_limit_seconds=60, cancel_time_seconds=30, verify_timeout=120)
        cmd = GOLDEN.translator_command(args, "input.timeline.json", "output.json", "Case")
        for flag, value in (("--time-limit", "60"), ("--cancel-time", "30"),
                            ("--verify-timeout", "120")):
            self.assertIn(flag, cmd)
            self.assertEqual(cmd[cmd.index(flag) + 1], value)

    def test_time_options_require_integer_cli_values(self):
        cases = [
            (MODULE_PATH, "--time-limit"), (MODULE_PATH, "--cancel-time"),
            (MODULE_PATH, "--verify-timeout"), (NIGHTLOOP_PATH, "--time-limit"),
            (NIGHTLOOP_PATH, "--cancel-time"), (NIGHTLOOP_PATH, "--verify-timeout"),
            (MODULE_PATH.parent / "next_pass.py", "--time-limit"),
            (MODULE_PATH.parent / "next_pass.py", "--cancel-time"),
            (MIGRATE_PATH, "--timeout"), (GOLDEN_PATH, "--time-limit"),
            (GOLDEN_PATH, "--cancel-time"), (GOLDEN_PATH, "--verify-timeout"),
        ]
        for script, flag in cases:
            with self.subTest(script=script.name, flag=flag):
                result = subprocess.run([sys.executable, str(script), flag, "1.5"],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid int value", result.stderr)

    def test_migrate_timeout_propagates(self):
        measured = {"total": {"volume_mm3": 1.0}, "body_count": 1}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(MIGRATE, "measure", return_value=(measured, None)) as measure, \
                mock.patch.object(MIGRATE, "run_cli", return_value=(0, "", "")) as run, \
                mock.patch.object(MIGRATE.os.path, "exists", return_value=True), \
                mock.patch.object(MIGRATE.os, "makedirs"):
            rec = MIGRATE.check("cli", "part.step", None, td, "part", True, True, timeout=17)
        self.assertEqual(rec["status"], "ok")
        self.assertTrue(all(c.kwargs["timeout"] == 17 for c in measure.call_args_list))
        self.assertTrue(all(c.kwargs["timeout"] == 17 for c in run.call_args_list))

    def test_next_pass_excludes_only_known_long_designs(self):
        with tempfile.TemporaryDirectory() as td:
            timelines = os.path.join(td, "timelines")
            work = os.path.join(td, "work")
            os.makedirs(timelines)
            wanted = os.path.join(td, "state-wanted.json")
            report = os.path.join(td, "rebuild-report.json")
            with open(wanted, "w", encoding="utf-8") as fh:
                json.dump({"long": [1], "short": [1]}, fh)
            with open(report, "w", encoding="utf-8") as fh:
                json.dump({"designs": [
                    {"stem": "long", "runtime": {"design_seconds": 120}},
                    {"stem": "short", "runtime": {"design_seconds": 30}},
                ]}, fh)
            for key in ("long", "short"):
                with open(os.path.join(timelines, key + ".timeline.json"), "w", encoding="utf-8") as fh:
                    json.dump({"timeline": []}, fh)
            cmd = [sys.executable, str(MODULE_PATH.parent / "next_pass.py"),
                   "--wanted", wanted, "--timelines", timelines, "--work", work,
                   "--report", report, "--time-limit", "60", "--dry-run"]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("omitted by runtime limit: 1 designs", result.stdout)
            self.assertIn("short", result.stdout)
            self.assertNotIn("long", result.stdout)


if __name__ == "__main__":
    unittest.main()
