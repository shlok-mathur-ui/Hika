import unittest

import anime


def msgs(*pairs):
    return [{"role": r, "content": c} for r, c in pairs]


class DetectTests(unittest.TestCase):
    def test_scripts(self):
        self.assertEqual(anime.detect("\u3053\u3093\u306b\u3061\u306f"), "Japanese")  # konnichiwa
        self.assertEqual(anime.detect("\uc548\ub155\ud558\uc138\uc694"), "Korean")
        self.assertEqual(anime.detect("\u043f\u0440\u0438\u0432\u0435\u0442"), "Russian")
        self.assertEqual(anime.detect("\u0928\u092e\u0938\u094d\u0924\u0947"), "Hindi")
        self.assertEqual(anime.detect("\u4f60\u597d\u4e16\u754c"), "Chinese")

    def test_english(self):
        self.assertEqual(anime.detect("hello there, how are you"), "English")

    def test_romaji_japanese(self):
        self.assertEqual(anime.detect("yowai mo"), "Japanese")
        self.assertEqual(anime.detect("sugoi desu ne"), "Japanese")


class ShiftTests(unittest.TestCase):
    def test_fires_on_english_to_japanese(self):
        self.assertIn("Japanese", anime.shift(msgs(("user", "hello"), ("user", "yowai mo"))))

    def test_first_message_non_english(self):
        self.assertIn("Japanese", anime.shift(msgs(("user", "\u3053\u3093\u306b\u3061\u306f"))))

    def test_quiet_in_english(self):
        self.assertIsNone(anime.shift(msgs(("user", "hello"), ("user", "how are you"))))

    def test_quiet_when_language_repeats(self):
        self.assertIsNone(anime.shift(msgs(("user", "\u3053\u3093\u306b\u3061\u306f"), ("user", "\u3042\u308a\u304c\u3068\u3046"))))

    def test_fires_switching_between_languages(self):
        self.assertIn("Korean", anime.shift(msgs(("user", "\u3053\u3093\u306b\u3061\u306f"), ("user", "\uc548\ub155"))))

    def test_quiet_when_no_user_messages(self):
        self.assertIsNone(anime.shift([]))


if __name__ == "__main__":
    unittest.main()
