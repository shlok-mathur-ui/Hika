"""Keyless task routing: a message is tagged code / translate / math / rewrite (or
plain chat), and the right coaching is added to the system prompt. Patterns only."""
import unittest

import app
import routing


class ClassifyTests(unittest.TestCase):

    def test_code_requests(self):
        for text in ("write me a python script to rename files",
                     "fix this code:\n```\nprint(x)\n```",
                     "what's a regex for an email address",
                     "my function throws a traceback, help",
                     "refactor this code to be faster",
                     "give me a bash one-liner"):
            self.assertEqual(routing.classify(text), "code", text)

    def test_translate_requests(self):
        for text in ("translate good morning into french",
                     "how do you say thank you in japanese",
                     "what is this in spanish: hello friend"):
            self.assertEqual(routing.classify(text), "translate", text)

    def test_math_requests(self):
        for text in ("calculate the area of a circle radius 3",
                     "what's 18 * 47", "solve for x: 2x + 5 = 11"):
            self.assertEqual(routing.classify(text), "math", text)

    def test_rewrite_requests(self):
        for text in ("rewrite this to sound friendlier",
                     "proofread my paragraph", "make this shorter",
                     "fix the grammar in this sentence"):
            self.assertEqual(routing.classify(text), "rewrite", text)

    def test_plain_chat_is_not_tagged(self):
        for text in ("how are you today", "tell me a joke about cats",
                     "what should I cook tonight", "i had a long day",
                     "who won the world cup in 2018", ""):
            self.assertEqual(routing.classify(text), "", text)

    def test_code_wins_when_several_could_fit(self):
        # "rewrite ... function" leans code because it names code.
        self.assertEqual(routing.classify("rewrite this python function to be shorter"), "code")

    def test_bad_input_is_safe(self):
        for bad in (None, 123, ["hi"]):
            self.assertEqual(routing.classify(bad), "")

    def test_every_kind_has_guidance(self):
        for kind, _ in routing._KINDS:
            self.assertIn(kind, routing.GUIDANCE)
        self.assertEqual(routing.guidance("hello there"), "")


class PromptInjectionTests(unittest.TestCase):
    """The guidance reaches the model through the system prompt, not the user's text."""

    def system_for(self, text):
        return app.clean_messages([{"role": "user", "content": text}])[0]["content"]

    def test_a_code_request_adds_code_coaching(self):
        system = self.system_for("write a python function to reverse a string")
        self.assertIn("fenced", system)
        self.assertIn(app.PERSONALITY, system)          # persona is still there
        self.assertTrue(system.strip().endswith("English."))   # language line stays last

    def test_plain_chat_adds_nothing_extra(self):
        system = self.system_for("how was your day")
        self.assertNotIn("fenced", system)

    def test_the_last_message_decides(self):
        chat = [{"role": "user", "content": "let's talk about music"},
                {"role": "assistant", "content": "sure"},
                {"role": "user", "content": "now translate hello into german"}]
        system = app.clean_messages(chat)[0]["content"]
        self.assertIn("Translate faithfully", system)


if __name__ == "__main__":
    unittest.main()
