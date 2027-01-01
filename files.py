"""Read a text file into the chat, or write one. Kept deliberately safe: only inside
the person's home folder, only text files, never over a private-looking file, and a
write always returns to the caller for a yes before it touches the disk. Keyless and
fully local — nothing here goes to a network.
"""
from __future__ import annotations

import re
from pathlib import Path

HOME = Path.home().resolve()

# The text kinds Hika will read and write. No executables, archives or binaries.
KINDS = {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".log", ".json", ".py",
         ".js", ".ts", ".html", ".htm", ".xml", ".yaml", ".yml", ".ini", ".cfg",
         ".conf", ".toml", ".tex", ".sh"}

# Paths that almost always hold secrets — left alone even to read.
SECRET = re.compile(
    r"(?:^|/)\.(?:ssh|gnupg|aws|mozilla|password-store)(?:/|$)"
    r"|(?:^|/)\.config/(?:gcloud|Claude)(?:/|$)"
    r"|(?:^|/)\.env(?:$|\.(?!example))"
    r"|/id_(?:rsa|dsa|ed25519)|\.pem$|(?:^|/)[^/]*(?:secret|credential|password)[^/]*$",
    re.I)

SHOW_LIMIT = 8_000          # characters shown in one chat bubble
WRITE_LIMIT = 100_000       # most we'll write at once


class FileError(Exception):
    """A problem worth showing to the person, in plain words."""


def _short(real: Path) -> str:
    try:
        return "~/" + str(real.relative_to(HOME))
    except ValueError:
        return str(real)


def _checked(path) -> Path:
    """Resolve a path and refuse anything outside home or anything private-looking."""
    if not isinstance(path, str) or not path.strip():
        raise FileError("Tell me the file path.")
    # A bare name means the home folder, not wherever the app was started from.
    real = (HOME / Path(path.strip()).expanduser()).resolve()    # follows .. and symlinks
    if real != HOME and HOME not in real.parents:
        raise FileError("I can only touch files inside your home folder.")
    if SECRET.search(real.as_posix()):
        raise FileError("That looks like a private file, so I'll leave it alone.")
    return real


def _texty(real: Path, verb: str) -> None:
    if real.suffix.lower() not in KINDS:
        raise FileError(f"I can only {verb} text files, not {real.suffix or 'that kind of file'}.")


def show(path) -> tuple[str, str]:
    """(label, text) for reading a file into the chat. Raises FileError on any problem."""
    real = _checked(path)
    _texty(real, "read")
    if not real.is_file():
        raise FileError(f"There's no file at {path}.")
    try:
        text = real.read_text("utf-8", errors="replace")
    except OSError as e:
        raise FileError(f"I couldn't read it ({e.__class__.__name__}).")
    if not text.strip():
        raise FileError("That file is empty.")
    if len(text) > SHOW_LIMIT:
        text = text[:SHOW_LIMIT].rstrip() + "\n\n… (showing the first part only)"
    return _short(real), text


def plan(path, content) -> dict:
    """Describe a write without doing it: where it goes, and whether it replaces a file.
    Raises FileError if the path or the content is no good."""
    real = _checked(path)
    _texty(real, "write")
    if not isinstance(content, str) or not content.strip():
        raise FileError("There's nothing to save.")
    if len(content) > WRITE_LIMIT:
        raise FileError("That's too large to save this way.")
    if real.is_dir():
        raise FileError("That path is a folder, not a file.")
    if not real.parent.is_dir():
        raise FileError(f"There's no folder at {_short(real.parent)} to save into.")
    return {"path": str(real), "label": _short(real),
            "exists": real.is_file(), "lines": content.count("\n") + 1}


def _umask() -> int:
    """What a new file's mode leaves out, read without changing it for other threads."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("Umask:"):
                return int(line.split()[1], 8)
    except OSError:
        pass                                            # not Linux
    return 0o022


def write(path, content) -> str:
    """Write the file, replacing any that's there. Call only after plan() and a yes."""
    info = plan(path, content)                          # re-check at the moment of writing
    real = Path(info["path"])
    tmp = real.with_name(f".{real.name}.saving")
    try:
        # A replaced file keeps who may read or run it; a new one gets the usual mode.
        mode = real.stat().st_mode & 0o777 if info["exists"] else 0o666 & ~_umask()
        tmp.unlink(missing_ok=True)
        tmp.touch(0o600)                                # private until it has its final mode
        tmp.write_text(content, "utf-8")
        tmp.chmod(mode)
        tmp.replace(real)                               # atomic swap — never a half file
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise FileError(f"I couldn't save it ({e.__class__.__name__}).")
    n = info["lines"]
    return f"Saved {n} line{'' if n == 1 else 's'} to {info['label']}."


# Prose kinds keep the whole reply; code kinds get just the matching code block.
PROSE = {"md", "markdown", "txt", "rst", "log"}
LANGS = {
    "csv": {"csv"}, "tsv": {"tsv"},
    "py": {"python", "py", "python3"}, "js": {"javascript", "js", "node"},
    "ts": {"typescript", "ts"}, "sh": {"bash", "sh", "shell", "zsh", "console"},
    "html": {"html"}, "htm": {"html"}, "xml": {"xml"}, "json": {"json"},
    "yaml": {"yaml", "yml"}, "yml": {"yaml", "yml"}, "toml": {"toml"}, "sql": {"sql"},
    "ini": {"ini"}, "cfg": {"ini", "cfg"}, "conf": {"conf", "ini"}, "tex": {"latex", "tex"},
}


def _blocks(text: str) -> list[tuple[str, str]]:
    """Every fenced ``` block as (language tag in lower case, code)."""
    return [(m.group(1).strip().lower(), re.sub(r"\A(?:[ \t]*\n)+", "", m.group(2)).rstrip())   # the first line keeps its indent
            for m in re.finditer(r"```([^\n`]*)\n(.*?)```", text, re.S)]


def content_for(reply, ext) -> str:
    """The text to save from a reply, given the target's extension. Prose files keep the
    whole reply; code files get the one fenced block that matches the extension. When
    several blocks could fit, or none do, it raises FileError so the app can ask instead
    of guessing — saving the wrong block, or prose, would write a broken file."""
    reply = reply.strip() if isinstance(reply, str) else ""
    ext = (ext or "").lower().lstrip(".")
    if ext in PROSE:
        if not reply:
            raise FileError("There's nothing to save.")
        return reply
    blocks = _blocks(reply)
    if ext in ("csv", "tsv") and not blocks and reply:
        return reply                                    # a bare table, with nothing around it
    wanted = LANGS.get(ext)
    # A block fits when its tag matches the extension, or it has no tag at all.
    picks = [code for lang, code in blocks
             if (lang in wanted if wanted else True) or not lang]
    if len(picks) == 1:
        return picks[0]
    if not blocks:
        raise FileError(f"That reply has no code block to save as .{ext}. "
                        "Ask for the code, then save it.")
    if not picks:
        raise FileError(f"I don't see a .{ext} code block in that reply. "
                        "Ask again for just that code.")
    raise FileError(f"That reply has {len(picks)} code blocks. Put the one you want "
                    "in a single block, or ask again for just that code.")
