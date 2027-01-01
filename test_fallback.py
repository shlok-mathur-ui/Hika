"""The smooth engine fallback: a dead key, a used-up quota or a stalled model never
dead-ends the person — Hika slides to the next engine and keeps answering."""
import unittest
from unittest import mock

import app
import keys


class ChainTests(unittest.TestCase):
    """engine_chain: which engines to try, in order, best first."""

    def order(self, wanted, chosen, local):
        with mock.patch.object(keys, "chosen", return_value=chosen), \
             mock.patch.object(app, "local_model", return_value=local):
            return app.engine_chain(wanted)

    def test_key_then_local_then_free(self):
        chain = self.order("auto", ("claude", "claude-opus-5-6"), "tiny")
        self.assertEqual(chain, [("claude", "claude-opus-5-6"),
                                 ("local", "tiny"), ("online", app.ONLINE_MODEL)])

    def test_no_key_uses_local_then_free(self):
        self.assertEqual(self.order("auto", ("", ""), "tiny"),
                         [("local", "tiny"), ("online", app.ONLINE_MODEL)])

    def test_no_key_no_local_is_just_free(self):
        self.assertEqual(self.order("auto", ("", ""), ""),
                         [("online", app.ONLINE_MODEL)])

    def test_online_goes_before_local_when_asked(self):
        self.assertEqual(self.order("online", ("", ""), "tiny"),
                         [("online", app.ONLINE_MODEL), ("local", "tiny")])

    def test_online_still_uses_the_persons_own_key_first(self):
        """Settings names their app as the one that answers, so it must be."""
        self.assertEqual(self.order("online", ("claude", "x"), "tiny"),
                         [("claude", "x"), ("online", app.ONLINE_MODEL), ("local", "tiny")])

    def test_local_stays_private(self):
        self.assertEqual(self.order("local", ("claude", "x"), "tiny"), [("local", "tiny")])

    def test_local_with_no_model_refuses_rather_than_go_online(self):
        with self.assertRaisesRegex(app.ChatError, "No local model"):
            self.order("local", ("claude", "x"), "")

    def test_no_duplicates(self):
        # A key'd app that is somehow also the free engine must not appear twice.
        chain = self.order("auto", ("online", app.ONLINE_MODEL), "")
        self.assertEqual(len(chain), len(set(chain)))


class ResilientTests(unittest.TestCase):
    """ask_resilient: slide on failure before the first word, never mid-reply."""

    def run_chain(self, chain, fake):
        notes = []
        with mock.patch.object(app, "ask_ai", fake):
            text = "".join(app.ask_resilient(
                chain, [], lambda e, m, switched: notes.append((e, switched))))
        return text, notes

    def test_dead_key_slides_to_the_next_engine(self):
        def fake(engine, model, messages):
            if engine == "claude":
                raise keys.AppError("Your Claude account has no credit left.")
            yield "off"
            yield "line"
        text, notes = self.run_chain([("claude", "x"), ("local", "tiny")], fake)
        self.assertEqual(text, "offline")
        self.assertEqual(notes, [("local", True)])        # fired once, marked switched

    def test_first_engine_answers_with_no_switch_note(self):
        def fake(engine, model, messages):
            yield "hi"
        text, notes = self.run_chain([("local", "tiny"), ("online", app.ONLINE_MODEL)], fake)
        self.assertEqual((text, notes), ("hi", [("local", False)]))

    def test_an_empty_reply_counts_as_a_failure_and_slides(self):
        def fake(engine, model, messages):
            if engine == "local":
                return
                yield                                     # never reached; makes it a generator
            yield "from the free one"
        text, notes = self.run_chain([("local", "tiny"), ("online", app.ONLINE_MODEL)], fake)
        self.assertEqual((text, notes), ("from the free one", [("online", True)]))

    def test_a_failure_after_words_have_started_is_not_restarted(self):
        def fake(engine, model, messages):
            yield "half an "
            raise app.ChatError("the connection dropped")
        with mock.patch.object(app, "ask_ai", fake):
            got = []
            with self.assertRaisesRegex(app.ChatError, "connection dropped"):
                for t in app.ask_resilient([("local", "tiny"), ("online", "openai")], []):
                    got.append(t)
        self.assertEqual(got, ["half an "])               # what streamed is kept, not re-rolled

    def test_when_every_engine_fails_the_last_problem_is_raised(self):
        def fake(engine, model, messages):
            raise keys.AppError(f"{engine} is down")
            yield
        with mock.patch.object(app, "ask_ai", fake):
            with self.assertRaisesRegex(keys.AppError, "online is down"):
                list(app.ask_resilient([("local", "tiny"), ("online", "openai")], []))


class SummarizeNoticeTests(unittest.TestCase):
    """Be honest when a file from this computer is summarized by the online service."""

    def summary(self, kind, chain):
        h = app.Handler.__new__(app.Handler)                 # skip the socket __init__
        with mock.patch.object(app.digest, "gather", return_value="file body"), \
             mock.patch.object(app, "engine_chain", return_value=chain), \
             mock.patch.object(app, "ask_ai", lambda e, m, msgs: iter(["a summary"])):
            return h._summarize({"source": "/x.txt", "kind": kind, "label": "x.txt"}, {}, {})["say"]

    def test_local_file_summarized_online_is_announced(self):
        say = self.summary("file", [("online", app.ONLINE_MODEL)])
        self.assertTrue(say.startswith("(This file's text was sent to the free online service"))
        self.assertIn("a summary", say)

    def test_local_file_summarized_on_device_is_not_announced(self):
        say = self.summary("file", [("local", "tiny")])
        self.assertEqual(say, "a summary")

    def test_a_web_page_needs_no_such_notice(self):
        say = self.summary("url", [("online", app.ONLINE_MODEL)])
        self.assertEqual(say, "a summary")


if __name__ == "__main__":
    unittest.main()
