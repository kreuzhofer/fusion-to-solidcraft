import importlib.util
import pathlib
import subprocess
import unittest
from unittest import mock


MODULE_PATH = pathlib.Path(__file__).resolve().parents[1] / "timeline_to_solidcraft.py"
SPEC = importlib.util.spec_from_file_location("timeline_to_solidcraft_under_test", MODULE_PATH)
TRANSLATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSLATOR)


class FakeProcess:
    def __init__(self, pid=123):
        self.pid = pid
        self.wait_timeouts = []
        self.kill_calls = 0

    def wait(self, timeout):
        self.wait_timeouts.append(timeout)

    def kill(self):
        self.kill_calls += 1


class SessionCleanupTests(unittest.TestCase):
    def make_session(self):
        session = object.__new__(TRANSLATOR.Session)
        session.cli = "solidcraft-cli.exe"
        session.proc = FakeProcess()
        session._closed = False
        return session

    def test_windows_close_kills_process_tree_once(self):
        session = self.make_session()
        with mock.patch.object(TRANSLATOR.os, "name", "nt"), mock.patch.object(
                TRANSLATOR.subprocess, "run",
                return_value=subprocess.CompletedProcess(["taskkill"], 0)) as run:
            session.close()
            session.close()
        run.assert_called_once_with(
            ["taskkill", "/PID", "123", "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        self.assertEqual(session.proc.wait_timeouts, [10])
        self.assertEqual(session.proc.kill_calls, 0)

    def test_windows_close_falls_back_when_tree_kill_fails(self):
        session = self.make_session()
        with mock.patch.object(TRANSLATOR.os, "name", "nt"), mock.patch.object(
                TRANSLATOR.subprocess, "run",
                return_value=subprocess.CompletedProcess(["taskkill"], 1)):
            session.close()
        self.assertEqual(session.proc.kill_calls, 1)
        self.assertEqual(session.proc.wait_timeouts, [10])

    def test_posix_close_kills_process_group(self):
        session = self.make_session()
        with mock.patch.object(TRANSLATOR.os, "name", "posix"), mock.patch.object(
                TRANSLATOR.os, "killpg", create=True) as killpg, mock.patch.object(
                TRANSLATOR.signal, "SIGKILL", 9, create=True):
            session.close()
        killpg.assert_called_once_with(123, 9)
        self.assertEqual(session.proc.wait_timeouts, [10])
        self.assertEqual(session.proc.kill_calls, 0)

    def test_close_all_sessions_closes_and_clears_registry(self):
        first, second = self.make_session(), self.make_session()
        with mock.patch.dict(TRANSLATOR.lockstep_sessions, {1: first, 2: second}, clear=True), \
                mock.patch.object(first, "close") as close_first, \
                mock.patch.object(second, "close") as close_second:
            TRANSLATOR.close_all_sessions()
        close_first.assert_called_once_with()
        close_second.assert_called_once_with()
        self.assertEqual(TRANSLATOR.lockstep_sessions, {})


if __name__ == "__main__":
    unittest.main()
