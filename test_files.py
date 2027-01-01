"""Reading a text file into the chat and saving one — safe by construction: home only,
text only, no private files, and a write only after a yes. Tests never touch real paths;
HOME is a throwaway temp folder."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import actions
import app
import files


class SafetyAndIO(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name).resolve()
        p = mock.patch.object(files, "HOME", self.home)
        p.start()
        self.addCleanup(p.stop)

    def at(self, name):
        return str(self.home / name)

    # ---- reading ----
    def test_show_reads_text(self):
        (self.home / "a.txt").write_text("hello\nthere", "utf-8")
        label, text = files.show(self.at("a.txt"))
        self.assertEqual(text, "hello\nthere")
        self.assertEqual(label, "~/a.txt")

    def test_show_truncates_a_huge_file(self):
        (self.home / "big.md").write_text("x" * (files.SHOW_LIMIT + 500), "utf-8")
        _, text = files.show(self.at("big.md"))
        self.assertLess(len(text), files.SHOW_LIMIT + 60)
        self.assertIn("first part", text)

    def test_missing_and_empty_files(self):
        with self.assertRaisesRegex(files.FileError, "no file"):
            files.show(self.at("nope.txt"))
        (self.home / "blank.txt").write_text("   \n", "utf-8")
        with self.assertRaisesRegex(files.FileError, "empty"):
            files.show(self.at("blank.txt"))

    # ---- the guards ----
    def test_outside_home_is_refused(self):
        for p in ("/etc/hosts", "/tmp/x.txt", self.at("../escape.txt")):
            with self.assertRaisesRegex(files.FileError, "home folder"):
                files.show(p)

    def test_private_looking_files_are_left_alone(self):
        for p in (".ssh/id_rsa", ".env", "my-secret.txt", "aws-credentials.json", ".gnupg/x.txt"):
            with self.assertRaisesRegex(files.FileError, "private file"):
                files.show(self.at(p))

    def test_non_text_kinds_are_refused(self):
        (self.home / "pic.png").write_bytes(b"\x89PNG")
        with self.assertRaisesRegex(files.FileError, "text files"):
            files.show(self.at("pic.png"))

    def test_env_example_is_allowed_to_be_read(self):
        (self.home / "settings.conf").write_text("a=1", "utf-8")
        self.assertEqual(files.show(self.at("settings.conf"))[1], "a=1")

    # ---- planning a write ----
    def test_plan_describes_new_and_existing(self):
        new = files.plan(self.at("out.py"), "one\ntwo")
        self.assertEqual((new["exists"], new["lines"], new["label"]), (False, 2, "~/out.py"))
        (self.home / "out.py").write_text("old", "utf-8")
        self.assertTrue(files.plan(self.at("out.py"), "new")["exists"])

    def test_plan_refuses_empty_oversized_folder_and_missing_dir(self):
        with self.assertRaisesRegex(files.FileError, "nothing to save"):
            files.plan(self.at("x.txt"), "   ")
        with self.assertRaisesRegex(files.FileError, "too large"):
            files.plan(self.at("x.txt"), "x" * (files.WRITE_LIMIT + 1))
        (self.home / "stuff.txt").mkdir()               # a directory that looks like a text file
        with self.assertRaisesRegex(files.FileError, "folder, not a file"):
            files.plan(self.at("stuff.txt"), "x")
        with self.assertRaisesRegex(files.FileError, "no folder"):
            files.plan(self.at("missing/x.txt"), "x")

    # ---- writing ----
    def test_write_creates_then_replaces_atomically(self):
        msg = files.write(self.at("note.md"), "first\nsecond\nthird")
        self.assertIn("Saved 3 lines to ~/note.md", msg)
        self.assertEqual((self.home / "note.md").read_text("utf-8"), "first\nsecond\nthird")
        files.write(self.at("note.md"), "only one")
        self.assertEqual((self.home / "note.md").read_text("utf-8"), "only one")
        leftovers = [p.name for p in self.home.iterdir() if ".saving" in p.name]
        self.assertEqual(leftovers, [])                 # no half-written temp file left behind

    def test_replacing_keeps_who_may_read_or_run_the_file(self):
        for name, mode in (("diary.txt", 0o600), ("run.sh", 0o755)):
            (self.home / name).write_text("old", "utf-8")
            (self.home / name).chmod(mode)
            files.write(self.at(name), "new")
            self.assertEqual((self.home / name).stat().st_mode & 0o777, mode)
            self.assertEqual((self.home / name).read_text("utf-8"), "new")

    def test_a_new_file_gets_the_usual_mode(self):
        (self.home / "made.txt").write_text("x", "utf-8")
        files.write(self.at("saved.txt"), "x")
        self.assertEqual((self.home / "saved.txt").stat().st_mode, (self.home / "made.txt").stat().st_mode)

    def test_a_bare_name_means_the_home_folder(self):
        self.assertEqual(files.plan("notes.txt", "x")["path"], self.at("notes.txt"))

    def test_write_obeys_the_same_guards(self):
        with self.assertRaisesRegex(files.FileError, "home folder"):
            files.write("/tmp/evil.sh", "rm -rf")
        with self.assertRaisesRegex(files.FileError, "private file"):
            files.write(self.at(".env"), "TOKEN=x")

    # ---- choosing what to save from a reply, by the target's extension ----
    def test_code_target_pulls_the_matching_block(self):
        reply = "Sure:\n```python\nprint('hi')\n```\nRun it with python."
        self.assertEqual(files.content_for(reply, ".py"), "print('hi')")

    def test_an_untagged_lone_block_counts_as_the_code(self):
        self.assertEqual(files.content_for("here:\n```\nx = 1\n```", ".py"), "x = 1")

    def test_prose_target_keeps_the_whole_reply(self):
        reply = "# Title\n\nSome notes:\n```python\nprint(1)\n```\nThe end."
        self.assertEqual(files.content_for(reply, ".md"), reply)
        self.assertEqual(files.content_for("just plain notes", ".txt"), "just plain notes")

    def test_command_beside_script_takes_only_the_matching_block(self):
        # A shell command beside the script: the .py save takes the python block, not both.
        reply = "Install it:\n```sh\npip install x\n```\nThen:\n```python\nimport x\n```"
        self.assertEqual(files.content_for(reply, ".py"), "import x")
        self.assertEqual(files.content_for(reply, ".sh"), "pip install x")

    def test_two_matching_blocks_ask_rather_than_guess(self):
        reply = "Option A:\n```python\na()\n```\nor B:\n```python\nb()\n```"
        with self.assertRaisesRegex(files.FileError, "code blocks"):
            files.content_for(reply, ".py")

    def test_no_code_block_for_a_code_target(self):
        with self.assertRaisesRegex(files.FileError, "no code block"):
            files.content_for("I can't do that, sorry.", ".py")

    def test_wrong_language_only_is_declined(self):
        reply = "```python\nprint(1)\n```"
        with self.assertRaisesRegex(files.FileError, "don't see a .js"):
            files.content_for(reply, ".js")

    def test_offer_then_press_writes_the_file(self):
        done = actions.offer_write(self.at("app.py"), "print(1)\n")
        self.assertTrue(done["confirm"])
        result = actions.press(done["choices"][0]["id"])
        self.assertIn("Saved", result["say"])
        self.assertEqual((self.home / "app.py").read_text("utf-8"), "print(1)\n")


class SavedExactly(unittest.TestCase):
    def test_the_first_line_keeps_its_indent(self):
        self.assertEqual(files.content_for("```python\n\n    a = 1\n    b = 2\n```", ".py"), "    a = 1\n    b = 2")

    def test_a_table_is_saved_without_the_words_around_it(self):
        self.assertEqual(files.content_for("Here you go:\n```csv\na,b\n1,2\n```", ".csv"), "a,b\n1,2")
        self.assertEqual(files.content_for("a,b\n1,2", ".csv"), "a,b\n1,2")


class Routing(unittest.TestCase):
    """The plain-rule router tags a file request; it never invents content."""

    def test_save_the_last_reply(self):
        for text in ("save that as notes.md", "save this to ~/out.py",
                     "please save your code as script.js", "save it into app.py"):
            self.assertEqual(actions._file(text), {"file": {"op": "write", "path": text.split()[-1], "from": "prior"}}, text)

    def test_read_a_file(self):
        for text in ("read ~/x.py", "show me config.json", "what's in app.py", "show report.md here"):
            got = actions._file(text)
            self.assertEqual(got["file"]["op"], "read", text)

    def test_plain_talk_is_not_a_file_request(self):
        for text in ("save the date", "show me a joke", "save that as a memory", "read me a story"):
            self.assertIsNone(actions._file(text), text)


class AppWiring(unittest.TestCase):
    def handler(self):
        return app.Handler.__new__(app.Handler)

    def test_read_shows_the_file_verbatim_not_as_markdown(self):
        # A file that itself contains ``` must come back raw, not wrapped in more ```.
        body = "# notes\n```\ncode\n```"
        with mock.patch.object(app.files, "show", return_value=("~/x.md", body)):
            out = self.handler()._file({"op": "read", "path": "~/x.md"}, {}, {})
        self.assertEqual(out["say"], "~/x.md")          # only the label is spoken/captioned
        self.assertEqual(out["filetext"], body)         # the file, untouched
        self.assertTrue(out["quiet"])

    def test_save_uses_the_prior_reply_and_saves_only_its_code(self):
        seen = {}
        def fake_offer(path, content):
            seen.update(path=path, content=content)
            return {"say": "ok", "confirm": True, "choices": []}
        with mock.patch.object(app.actions, "offer_write", fake_offer):
            self.handler()._file({"op": "write", "path": "x.py"},
                                 {"prior": "Here:\n```py\nprint(2)\n```"}, {})
        self.assertEqual(seen, {"path": "x.py", "content": "print(2)"})

    def test_reading_stops_when_files_are_switched_off(self):
        off = actions.permissions() | {"files": "off"}
        with mock.patch.object(actions, "permissions", return_value=off), \
             mock.patch.object(files, "show") as show:
            out = self.handler()._file({"op": "read", "path": "~/x.txt"}, {}, {})
        show.assert_not_called()
        self.assertIn("turned off in Settings", out["say"])

    def test_a_file_problem_is_shown_plainly(self):
        with mock.patch.object(app.files, "show", side_effect=files.FileError("no such thing")):
            out = self.handler()._file({"op": "read", "path": "x.txt"}, {}, {})
        self.assertEqual(out, {"say": "no such thing"})


if __name__ == "__main__":
    unittest.main()
