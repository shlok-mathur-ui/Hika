"""Tests for the terminal: running approved commands and streaming their output.

Every command here is harmless — echo, pwd, cd, false, a short sleep — and runs in a
throwaway temp folder, never anything that touches the person's real files.
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import actions
import terminal


class Running(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        Path(self.dir, "sub").mkdir()
        self.tid = terminal.open_session()
        terminal._sessions[self.tid]["cwd"] = Path(self.dir)

    def go(self, command):
        lines = []
        code = terminal.run(self.tid, command, lines.append)
        return code, lines

    def test_echo_streams(self):
        code, lines = self.go("echo hello")
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["hello"])

    def test_cd_persists_between_commands(self):
        self.go("cd sub")
        self.assertTrue(terminal.folder(self.tid).endswith("/sub"))
        _, lines = self.go("pwd")
        self.assertTrue(lines[0].endswith("/sub"))

    def test_exit_code_passes_through(self):
        code, _ = self.go("false")
        self.assertEqual(code, 1)

    def test_stderr_is_included(self):
        code, lines = self.go("ls /definitely-not-here-xyz")
        self.assertTrue(any("not-here-xyz" in ln for ln in lines))

    def test_empty_command_refused(self):
        with self.assertRaises(terminal.TerminalError):
            terminal.run(self.tid, "   ", lambda _: None)

    def test_missing_folder_falls_back_home(self):
        terminal._sessions[self.tid]["cwd"] = Path(self.dir, "gone")
        code, lines = self.go("pwd")
        self.assertEqual(code, 0)                       # still ran, in HOME
        self.assertTrue(lines)

    def test_output_is_capped(self):
        with mock.patch.object(terminal, "OUTPUT_CAP", 50):
            _, lines = self.go("for i in $(seq 1 500); do echo a-line-of-text; done")
        self.assertTrue(any("cut off" in ln for ln in lines))
        self.assertLess(len(lines), 500)

    def test_runaway_command_is_stopped(self):
        with mock.patch.object(terminal, "TIMEOUT", 1):
            start = time.time()
            code, lines = self.go("sleep 30")
        self.assertEqual(code, 124)
        self.assertLess(time.time() - start, 15)
        self.assertTrue(any("stopped after" in ln for ln in lines))


class Approval(unittest.TestCase):
    def test_token_runs_once(self):
        tok = terminal.stage("t_x", "echo hi")
        tid, cmd = terminal.take(tok)
        self.assertEqual((tid, cmd), ("t_x", "echo hi"))
        with self.assertRaises(terminal.TerminalError):
            terminal.take(tok)

    def test_bad_token_refused(self):
        with self.assertRaises(terminal.TerminalError):
            terminal.take("nope")
        with self.assertRaises(terminal.TerminalError):
            terminal.take(None)

    def test_trust_toggles(self):
        terminal.trust(False)
        self.assertFalse(terminal.trusted())
        terminal.trust(True)
        self.assertTrue(terminal.trusted())
        terminal.trust(False)

    def test_home_folder_reads_nicely(self):
        tid = terminal.open_session()
        self.assertEqual(terminal.folder(tid), "~")


class Understanding(unittest.TestCase):
    def shell(self, text):
        out = actions.understand(text, "chat")
        return (out or {}).get("shell", {}).get("command")

    def test_backticked_command(self):
        self.assertEqual(self.shell("run `git status`"), "git status")

    def test_in_the_terminal(self):
        self.assertEqual(self.shell("run ls -la in the terminal"), "ls -la")

    def test_terminal_prefix(self):
        self.assertEqual(self.shell("terminal: pwd"), "pwd")

    def test_the_command_form(self):
        self.assertEqual(self.shell("run the command npm test"), "npm test")

    def test_plain_run_still_opens_an_app(self):
        # No backtick and no "terminal" — this must NOT become a shell command.
        self.assertIsNone(self.shell("run firefox"))

    def test_permission_off_is_refused(self):
        with mock.patch.object(actions, "permissions", return_value={"shell": "off"}):
            with self.assertRaises(actions.ActionError):
                actions.need("shell")


if __name__ == "__main__":
    unittest.main()
