"""Tests for the git helpers. Real git runs only in temporary repos with a temporary home,
so the person's own projects, name and sign-in are never touched."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import actions
import app
import git
import terminal


class Repo(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.home = Path(held.name).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.trap = self.home / "pwned"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1"}
        for patch in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(actions, "need")):
            patch.start()
            self.addCleanup(patch.stop)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "T")
        self.git("config", "user.email", "t@example.com")
        (self.repo / "a.txt").write_text("1\n")
        (self.repo / ".gitattributes").write_text("*.txt diff=x filter=x\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "one")
        (self.repo / "a.txt").write_text("2\n")
        self.cwd = self.repo

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True, check=True).stdout

    def ask(self, text):
        """What the page gets for this text."""
        events = []
        handler = app.Handler.__new__(app.Handler)
        handler._event = lambda **k: events.append(k)
        with mock.patch.object(terminal, "_cwd", lambda termid: self.cwd):
            handler._act({"text": text})
        return events[-1]


class Looks(Repo):
    def test_looks_run_on_their_own(self):
        for text, start in {"git status": "git status", "what's changed": "git status", "git diff": "git diff",
                            "staged changes": "git diff --staged", "last 5 commits": "git log --oneline -5",
                            "what branch am i on": "git branch --show-current", "show remotes": "git remote -v"}.items():
            shell = self.ask(text)["shell"]
            self.assertTrue(shell["trusted"], text)
            self.assertTrue(shell["command"].startswith(start), text)

    def test_every_look_works_in_git(self):
        for command in git.LOOKS.values():
            subprocess.run(command.split(), cwd=self.repo, capture_output=True, check=True)

    def test_what_is_typed_never_runs_on_its_own(self):
        for text in ("git log && touch pwned", "git show $(touch pwned)", "git diff --output=pwned", "git status; touch pwned",
                     "git log | sh", "git branch new", "git show HEAD", "git -c core.pager=x log", "git reset --hard", "git clean -fd"):
            shell = self.ask(text)["shell"]
            self.assertEqual((shell["command"], shell["trusted"]), (text, False))

    def test_a_repo_whose_settings_start_programs_asks_first(self):
        for key in ("core.fsmonitor", "diff.external", "diff.x.textconv", "diff.x.command", "filter.x.clean",
                    "filter.x.process", "include.path", "core.pager", "gpg.program", "extensions.worktreeConfig"):
            self.git("config", key, f"touch {self.trap}; cat" if "ext" != key[:3] else "true")
            for text in ("git status", "git diff", "git log"):
                self.assertFalse(self.ask(text)["shell"]["trusted"], (key, text))
            subprocess.run(["git", "config", "--unset", key], cwd=self.repo, check=True)
            self.assertFalse(self.trap.exists(), key)

    def test_a_usual_clone_still_looks_freely(self):
        for key in ("remote.origin.url", "branch.main.merge", "credential.https://x.com.helper"):
            self.git("config", key, "x")
        self.assertTrue(git.harmless(self.repo))

    def test_settings_that_cannot_be_read_ask(self):
        with mock.patch.object(git.subprocess, "run", side_effect=OSError):
            self.assertFalse(git.harmless(self.repo))


class Changes(Repo):
    def test_changes_ask_and_are_never_allowed_for_good(self):
        self.addCleanup(terminal._allowed.clear)
        for text, command in {"push": "git push", "pull": "git pull", "git fetch": "git fetch", "stash my changes": "git stash",
                              "stage everything": "git add -A && git status --short", "git add .": "git add .",
                              "git checkout -- .": "git checkout -- .", "switch to branch Fix/A": "git switch Fix/A",
                              "new branch feature/login": "git switch -c feature/login"}.items():
            shell = self.ask(text)["shell"]
            self.assertEqual((shell["command"], shell["trusted"], shell["once"]), (command, False, True), text)
            with mock.patch.object(terminal, "_cwd", lambda termid: self.repo):
                terminal.allow(terminal.current(), command)
                self.assertFalse(terminal.allowed(terminal.current(), command))

    def test_a_commit_message_is_only_words(self):
        message = f"it's $(touch {self.trap}) `touch {self.trap}` \"q\""
        command = self.ask(f'commit "{message}"')["shell"]["command"]
        self.git("add", "-A")
        subprocess.run(["bash", "-c", command], cwd=self.repo, capture_output=True, check=True)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), message)
        self.assertFalse(self.trap.exists())

    def test_commit_without_a_message_asks_for_one(self):
        self.assertIn("message", self.ask("commit")["say"])

    def test_a_branch_cannot_be_an_option(self):
        self.assertNotIn("shell", self.ask("switch to branch --discard-changes"))

    def test_push_says_where_it_goes(self):
        subprocess.run(["git", "init", "-q", "--bare", str(self.home / "far")], check=True)
        self.git("remote", "add", "origin", str(self.home / "far"))
        self.git("push", "-qu", "origin", "main")
        self.assertIn("origin/main", self.ask("push")["say"])


class Words(Repo):
    def test_outside_a_repo_plain_words_are_chat(self):
        self.cwd = self.home
        for text in ("what's changed", "push", "pull", "status", "show my changes"):
            self.assertEqual(self.ask(text), {"chat": True}, text)
        self.assertIn("isn't a git repository", self.ask("git status")["say"])

    def test_not_git(self):
        for text in ("switch to firefox", "commit to the gym", "show history", "remotes", "git is confusing",
                     "git merge or rebase?", "git status\ntouch x", "what's the weather", "add milk to my list"):
            with mock.patch("subprocess.Popen", side_effect=OSError), mock.patch.object(actions, "_do", return_value={}), \
                 mock.patch.object(actions.facts, "answer", return_value=None):
                self.assertNotIn("git", actions.understand(text) or {}, text)

    def test_git_off_with_the_terminal(self):
        with mock.patch.object(actions, "need", side_effect=actions.ActionError("It's off.")):
            self.assertEqual(self.ask("git status"), {"say": "It's off."})


if __name__ == "__main__":
    unittest.main()
