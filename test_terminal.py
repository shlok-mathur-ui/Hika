"""Tests for the terminal: running approved commands and streaming their output.

Every command here is harmless — echo, pwd, cd, false, a short sleep — and runs in a
throwaway temp folder, never anything that touches the person's real files.
"""
import tempfile
import threading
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


    def test_cd_sticks_after_exit_or_an_unfinished_line(self):
        code, _ = self.go("cd sub; exit 3")
        self.assertEqual((code, terminal.folder(self.tid).endswith("/sub")), (3, True))
        _, lines = self.go("printf hi; cd ..")
        self.assertEqual((lines, terminal.folder(self.tid).endswith("/sub")), (["hi"], False))

    def test_output_cannot_choose_the_folder(self):
        self.go("printf '\\036_cwd:/etc\\n'")
        self.assertEqual(terminal._sessions[self.tid]["cwd"], Path(self.dir))

    def test_it_ends_with_the_command_and_takes_the_rest_along(self):
        start = time.time()
        code, lines = self.go("(sleep 3; touch late) & echo started")
        self.assertEqual((code, lines), (0, ["started"]))
        self.assertLess(time.time() - start, 2.5)
        time.sleep(max(0, 3.5 - (time.time() - start)))
        self.assertFalse(Path(self.dir, "late").exists())

    def test_it_never_waits_for_typing(self):
        self.assertEqual(self.go("read x; echo got $x")[1], ["got"])

    def test_a_line_without_end_comes_in_pieces(self):
        with mock.patch.object(terminal, "OUTPUT_CAP", 20_000):
            _, lines = self.go("head -c 5000000 /dev/zero | tr '\\0' a")
        self.assertLessEqual(max(map(len, lines)), terminal.LINE)
        self.assertIn("cut off", lines[-1])

    def test_stop_ends_it(self):
        threading.Timer(0.5, terminal.stop).start()
        start = time.time()
        code, lines = self.go("trap '' TERM; sleep 30; sleep 30")
        self.assertEqual((code, lines), (130, ["[stopped]"]))
        self.assertLess(time.time() - start, 5)
        self.assertEqual(self.go("echo again"), (0, ["again"]))

    def test_a_closed_page_ends_it(self):
        def gone():
            raise BrokenPipeError
        start = time.time()
        with self.assertRaises(BrokenPipeError):
            terminal.run(self.tid, "sleep 30", print, gone)
        self.assertLess(time.time() - start, 5)
        self.assertFalse(terminal.busy())

    def test_one_at_a_time(self):
        seen = []
        def second(_):
            try:
                terminal.run(self.tid, "echo two", seen.append)
            except terminal.TerminalError as e:
                seen.append(str(e))
        terminal.run(self.tid, "echo one", second)
        self.assertEqual(len(seen), 1)
        self.assertIn("still running", seen[0])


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

    def test_an_old_approval_is_refused(self):
        tok = terminal.stage("t_x", "echo hi")
        with mock.patch.object(terminal, "APPROVAL", -1), self.assertRaisesRegex(terminal.TerminalError, "expired"):
            terminal.take(tok)

    def test_an_approval_is_only_for_the_folder_shown(self):
        tid, other = terminal.open_session(), tempfile.mkdtemp()
        tok = terminal.stage(tid, "rm *")
        terminal._sessions[tid]["cwd"] = Path(other)
        with self.assertRaisesRegex(terminal.TerminalError, "folder has changed"):
            terminal.take(tok)

    def test_allowing_covers_one_command_in_one_folder(self):
        tid = terminal.open_session()
        self.addCleanup(terminal._allowed.clear)
        terminal.allow(tid, "ls")
        self.assertTrue(terminal.allowed(tid, "ls"))
        self.assertFalse(terminal.allowed(tid, "ls; rm x"))
        terminal._sessions[tid]["cwd"] = Path(tempfile.mkdtemp())
        self.assertFalse(terminal.allowed(tid, "ls"))

    def test_disguised_commands_are_refused(self):
        for sneaky in ("echo \u202ehi", "echo\u200b hi", "echo \x1b[8mhi", "echo hi\rls", "echo \0"):
            with self.assertRaisesRegex(terminal.TerminalError, "hidden"):
                terminal.stage("t_x", sneaky)
        self.assertTrue(terminal.stage("t_x", "echo 'नमस्ते é'\nls"))

    def test_shell_can_never_be_simply_allowed(self):
        with self.assertRaises(actions.ActionError):
            actions.set_permission("shell", "allow")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(actions, "SETTINGS", Path(d, "s.json")):
            actions.SETTINGS.write_text('{"permissions": {"shell": "allow"}}')
            self.assertEqual(actions.permissions()["shell"], "ask")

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
