"""Tests for the keyless lookups added this round: world clock (local, no
network) and crypto prices (CoinGecko, faked so no network call is made)."""
import json
import re
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import facts
import quick


class WorldClockTest(unittest.TestCase):
    def test_time_in_a_named_city(self):
        noon_utc = datetime(2026, 12, 30, 12, 0, tzinfo=ZoneInfo("UTC"))
        said = quick.answer("time in tokyo", noon_utc)        # UTC+9 -> 9pm
        self.assertIn("Tokyo", said)
        self.assertIn("9:00 PM", said)

    def test_a_country_works_too(self):
        self.assertIn("India", quick.answer("what's the time in india"))

    def test_an_unknown_place_is_left_for_chat(self):
        self.assertEqual(quick.answer("time in atlantis"), "")

    def test_plain_local_time_still_answers(self):
        self.assertIn("It's", quick.answer("what time is it"))


class CryptoTest(unittest.TestCase):
    def setUp(self):
        self._orig = facts._get
        prices = {"bitcoin": 42000.5, "ethereum": 2500.0, "dogecoin": 0.0812}

        def fake(url, seconds=6):
            coin = re.search(r"ids=([a-z0-9-]+)", url)[1]
            vs = re.search(r"vs_currencies=([a-z]+)", url)[1]
            return json.dumps({coin: {vs: prices.get(coin, 1.0)}}).encode()

        facts._get = fake

    def tearDown(self):
        facts._get = self._orig

    def test_bitcoin_price_in_dollars(self):
        said = facts._crypto("price of bitcoin", None)
        self.assertIn("$42,000.50", said)
        self.assertIn("CoinGecko", said)

    def test_a_sub_dollar_coin_keeps_its_digits(self):
        self.assertIn("0.0812", facts._crypto("dogecoin", None))

    def test_a_chosen_currency(self):
        self.assertIn("\u20b9", facts._crypto("ethereum in inr", None))   # rupee sign

    def test_a_non_coin_is_not_answered(self):
        self.assertIsNone(facts._crypto("price of gold", None))

    def test_reachable_through_the_answer_dispatch(self):
        out = facts.answer("price of bitcoin")
        self.assertIsInstance(out, dict)
        self.assertIn("42,000.50", out["say"])


if __name__ == "__main__":
    unittest.main()
