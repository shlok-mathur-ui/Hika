"""Git help, built on the terminal: a few fixed looks at a repo (status, diff, log,
branches, remotes) run on their own. Everything else is shown and waits for a yes.

A look is only ever one of the exact commands in LOOKS, never something worked out from
what was typed: `git log && rm x` starts like a look too. And a repo's own settings can
name programs that git starts while it only looks, so a look also asks first unless
every setting in the repo is known to be harmless.
"""
from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

# "dirty" keeps git out of the submodules, which have settings of their own.
LOOKS = {"status": "git status --ignore-submodules=dirty",
         "diff": "git diff --ignore-submodules=dirty",
         "staged": "git diff --staged --ignore-submodules=dirty",
         "log": "git log --oneline -20",
         "branch": "git branch --show-current",
         "branches": "git branch -a",
         "remotes": "git remote -v"}
LAST = re.compile(r"git log --oneline -[1-9]\d{0,3}")

# Settings that can't start a program. Any other (filters, text converters, fsmonitor,
# includes, ...) may, now or in some later git. Sign-in helpers only start on a push,
# pull or fetch, which always ask.
HARMLESS = re.compile(
    r"core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf|eol)"
    r"|remote\..+\.(?:url|pushurl|fetch|tagopt|gh-resolved)|branch\..+\.(?:remote|merge|rebase|pushremote|vscode-merge-base)"
    r"|user\.(?:name|email)|credential\..+|pull\.(?:rebase|ff)|push\.(?:default|autosetupremote)|color\..+", re.I)


def inside(folder) -> bool:
    """True when folder is in a git work tree — it, or a parent, holds a .git."""
    folder = Path(folder)
    return any((spot / ".git").exists() for spot in (folder, *folder.parents))


def _ask_git(folder, *args) -> str | None:
    """What one of this module's own harmless git questions answers, or None."""
    try:
        done = subprocess.run(["git", *args], cwd=folder, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace", timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def harmless(folder) -> bool:
    """True when nothing in the repo's own settings can start a program. Listing them
    starts none."""
    names = _ask_git(folder, "config", "--local", "--list", "--name-only", "-z")
    return names is not None and all(HARMLESS.fullmatch(n) for n in names.split("\0") if n)


def may_look(command: str, folder) -> bool:
    """True when this exact command may run without a yes, in this folder."""
    return (command in LOOKS.values() or bool(LAST.fullmatch(command))) and harmless(folder)


def commit(message: str) -> str:
    """The commit command, with the message kept as plain words the shell can't act on."""
    return f"git commit -m {shlex.quote(message)}"


def push_target(folder) -> str:
    """Where a push would go, such as origin/main, or "" when that isn't set up."""
    return (_ask_git(folder, "rev-parse", "--abbrev-ref", "@{push}") or "").strip()
