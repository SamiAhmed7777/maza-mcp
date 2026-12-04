"""The parsing and fetching half of the price display module, offline.  A scripted fetch
stands in for the two upstreams.  The expected values are worked out here by hand from what
price.py states it does (a value above 1e15 is dropped; amounts are 8 decimals rounded half
up; the keyless dollar rates share one time budget; a configured key rides a header) - none
is produced by calling the module.  The cache built on this half is test_price_cache.py;
the stand-ins both files use are in price_harness.py.  Before these files existed no test
entered the parsing or fetching half of price.py: the price tests in test_read_tools.py
inject a fixed rate above it."""
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import maza_mcp  # noqa: E402
from maza_mcp import price  # noqa: E402
from maza_mcp.price import Pair  # noqa: E402
from price_harness import MAZA, REFUSED, Clock, Scripted, ok, row, web  # noqa: E402

class NumberTests(unittest.TestCase):
    def test_a_price_is_finite_strictly_positive_and_bounded(self):
        self.assertEqual(price._positive("0.5"), Decimal("0.5"))
        self.assertEqual(price._positive(3), Decimal("3"))
        self.assertEqual(price._positive(0.1), Decimal("0.1"))             # a float, through its shortest text
        self.assertEqual(price._positive("1e15"), Decimal("1e15"))         # equal to the cap is inside it
        for value in (None, True, False, "", "abc", "NaN", "sNaN", "Infinity", "-Infinity", float("nan"),
                      0, "0", "-1", "1e16", [], {}):
            self.assertIsNone(price._positive(value), value)

    def test_a_volume_is_finite_not_negative_and_bounded(self):
        self.assertEqual(price._non_negative(0), Decimal("0"))
        self.assertEqual(price._non_negative("12.5"), Decimal("12.5"))
        for value in (None, True, False, "abc", "NaN", "-0.5", "1e16", [1]):
            self.assertIsNone(price._non_negative(value), value)

    def test_the_wire_form_has_eight_decimals_rounded_half_up(self):
        self.assertEqual(price.text(Decimal("0.5")), "0.50000000")
        self.assertEqual(price.text(Decimal("0.123456785")), "0.12345679")
        self.assertEqual(price.text(Decimal("0.000000005")), "0.00000001")
        self.assertEqual(price.text(Decimal("0.000000004")), "0.00000000")
        self.assertEqual(price.text(Decimal("1234.567891235")), "1234.56789124")
        self.assertEqual(price.text(Decimal("1e15")), "1000000000000000.00000000")


class ParsePairsTests(unittest.TestCase):
    def test_trading_pairs_come_by_volume_then_name_and_a_bad_row_is_dropped(self):
        payload = [
            row("BTC", "0.0005", "1000", "MAZA_BTC"),
            row("LTC", 0.01, 1000, "MAZA_LTC"),
            row("USD", "0.05", "5000", 5),                      # a name that is not text: named from its currencies
            row("DOGE", "1", "0", "MAZA_DOGE"),                 # no volume: a stale quote
            row("Xyz", "1", "10", "MAZA_XYZ"),                  # the quote currency is upper-cased
            {"base_currency": "MAZA", "quote_currency": "EUR", "base_volume": "9"},       # no last price
            {"base_currency": "MAZA", "quote_currency": "EUR", "last_price": "2"},        # no volume
            row("EUR", "-2", "9", "MAZA_EUR"),                  # a negative price
            row("EUR", True, "9", "MAZA_EUR"),                  # a boolean price
            row("EUR", "2", "9", "MAZA_EUR", base="DOGE"),      # another market's base
            "junk", None, 5,
            {"base_currency": "MAZA", "quote_currency": 7, "last_price": "2", "base_volume": "9"},
        ]
        self.assertEqual(price.parse_pairs(payload), [
            Pair("MAZA_USD", "MAZA", "USD", Decimal("0.05"), Decimal("5000")),
            Pair("MAZA_BTC", "MAZA", "BTC", Decimal("0.0005"), Decimal("1000")),
            Pair("MAZA_LTC", "MAZA", "LTC", Decimal("0.01"), Decimal("1000")),
            Pair("MAZA_XYZ", "MAZA", "XYZ", Decimal("1"), Decimal("10")),
        ])

    def test_a_payload_that_is_not_a_list_or_another_base_gives_nothing(self):
        for payload in (None, {}, "MAZA_BTC", 5):
            self.assertEqual(price.parse_pairs(payload), [])
        self.assertEqual(price.parse_pairs([row("BTC", "1", "5")], base="DOGE"), [])


class ParseCoinmarketcapTests(unittest.TestCase):
    def test_the_official_shape_is_read_by_symbol_and_a_bad_entry_is_skipped(self):
        payload = {"data": {
            "164": {"symbol": "maza", "quote": {"USD": {"price": 0.05}}},
            "1": {"symbol": "BTC", "quote": {"USD": {"price": "20000"}}},
            "2": {"symbol": "LTC", "quote": {"USD": {"price": 0}}},        # not positive
            "999": {"symbol": "PEPE", "quote": {"EUR": {"price": 1}}},     # no dollar quote
            "998": "junk",
            "997": {"symbol": 5, "quote": {"USD": {"price": 1}}},          # a symbol that is not text
            "996": {"symbol": "X", "quote": "junk"},
            "995": {"symbol": "Y", "quote": {"USD": "junk"}},
        }}
        self.assertEqual(price.parse_cmc_official(payload), {"MAZA": Decimal("0.05"), "BTC": Decimal("20000")})

    def test_a_payload_of_another_shape_gives_nothing(self):
        for payload in (None, [], {}, {"data": []}, {"data": "x"}, {"status": {"error": 1}}):
            self.assertEqual(price.parse_cmc_official(payload), {})
            self.assertEqual(price.parse_cmc_web(payload), {})

    def test_the_keyless_shape_holds_one_currency_and_a_price_that_is_positive(self):
        good = {"data": {"symbol": "maza", "statistics": {"price": "0.05"}}}
        self.assertEqual(price.parse_cmc_web(good), {"MAZA": Decimal("0.05")})
        for bad in ({"data": {"symbol": "MAZA", "statistics": {"price": "-1"}}},
                    {"data": {"symbol": "MAZA", "statistics": {"price": "0"}}},
                    {"data": {"symbol": "MAZA"}}, {"data": {"statistics": {"price": "1"}}},
                    {"data": {"symbol": "MAZA", "statistics": "0.05"}}):
            self.assertEqual(price.parse_cmc_web(bad), {})


class CmcQuotesTests(unittest.TestCase):
    KEY = "k-12345678-xyz"
    official = ok({"data": {"164": {"symbol": "MAZA", "quote": {"USD": {"price": 0.05}}}}})

    def test_a_configured_key_rides_a_header_and_never_the_address_and_costs_one_request(self):
        fetch = Scripted(None, self.official)
        quotes, mode, reason = price.cmc_quotes(fetch, self.KEY)
        self.assertEqual((quotes, mode, reason), ({"MAZA": Decimal("0.05")}, "official", ""))
        self.assertEqual(fetch.calls, [(price.CMC_OFFICIAL_URL + "?id=164,1,2&convert=USD", 4,
                                        {"X-CMC_PRO_API_KEY": self.KEY})])
        self.assertNotIn(self.KEY, fetch.calls[0][0])

    def test_with_a_key_an_empty_or_failed_answer_is_named(self):
        empty = Scripted(None, ok({"data": {}}))
        self.assertEqual(price.cmc_quotes(empty, self.KEY), ({}, "official", "no_quote"))
        failed = Scripted(None, (False, None, 500, "http_500"))
        self.assertEqual(price.cmc_quotes(failed, self.KEY), ({}, "official", "http_500"))
        blank = Scripted(None, (False, None, 0, ""))
        self.assertEqual(price.cmc_quotes(blank, self.KEY), ({}, "official", "no_quote"))
        self.assertEqual((len(empty.calls), len(failed.calls), len(blank.calls)), (1, 1, 1))

    def test_without_a_key_three_keyless_requests_are_made_in_id_order(self):
        fetch = Scripted(None, None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        self.assertEqual(price.cmc_quotes(fetch, "", 4, Clock().mono), (
            {"MAZA": Decimal("0.05"), "BTC": Decimal("20000"), "LTC": Decimal("100")}, "web", ""))
        self.assertEqual(fetch.calls, [(price.CMC_WEB_URL + "?id=164", 4, {}),
                                       (price.CMC_WEB_URL + "?id=1", 4, {}),
                                       (price.CMC_WEB_URL + "?id=2", 4, {})])
        keyless = Scripted(None, self.official)
        self.assertEqual(price.cmc_quotes(keyless, mono=Clock().mono)[1], "web")     # no key given at all

    def test_without_a_key_a_missing_currency_is_partial_and_no_answer_is_named(self):
        fetch = Scripted(None, None, {164: web("MAZA", "0.05"), 1: (False, None, 500, "http_500"), 2: web("LTC", "100")})
        self.assertEqual(price.cmc_quotes(fetch, "", 4, Clock().mono),
                         ({"MAZA": Decimal("0.05"), "LTC": Decimal("100")}, "web", "partial"))
        fetch = Scripted(None, REFUSED)
        self.assertEqual(price.cmc_quotes(fetch, "", 4, Clock().mono), ({}, "web", "http_503"))
        fetch = Scripted(None, ok({"data": {}}))
        self.assertEqual(price.cmc_quotes(fetch, "", 4, Clock().mono), ({}, "web", "no_quote"))

    def test_the_three_requests_share_one_budget_of_two_timeouts(self):
        class Steps:
            """mono(): the first value fixes the deadline, each later value ends one request."""

            def __init__(self, steps):
                self.steps = list(steps)

            def __call__(self):
                return self.steps.pop(0) if self.steps else 100.0

        # request 1 takes 4 seconds and request 2 takes 4: the budget of 8 is spent, the third is not made
        fetch = Scripted(None, web("BTC", "20000"))
        self.assertEqual(price.cmc_quotes(fetch, "", 4, Steps([100.0, 100.0, 104.0, 108.0])),
                         ({"BTC": Decimal("20000")}, "web", "partial"))
        self.assertEqual([call[1] for call in fetch.calls], [4, 4])
        # request 1 takes 3 and request 2 takes 4: one second is left for the third
        fetch = Scripted(None, web("BTC", "20000"))
        price.cmc_quotes(fetch, "", 4, Steps([100.0, 100.0, 103.0, 107.0]))
        self.assertEqual([call[1] for call in fetch.calls], [4, 4, 1.0])


class FetchAdapterTests(unittest.TestCase):
    def test_the_default_adapter_adds_a_user_agent_and_passes_the_rest_through(self):
        seen = {}

        def fake(url, timeout, headers=None, opener=None):
            seen.update(url=url, timeout=timeout, headers=headers, opener=opener)
            return ok({"answer": 1})

        with mock.patch.object(price.http, "fetch_json", fake):
            self.assertEqual(price._fetch_json("https://example.invalid/x", 2.5, {"A": "b"}), ok({"answer": 1}))
        self.assertEqual(seen, {"url": "https://example.invalid/x", "timeout": 2.5, "opener": None,
                                "headers": {"A": "b", "User-Agent": maza_mcp.USER_AGENT
                                            + " (price display; github.com/SamiAhmed7777/maza-mcp)"}})


class NoDollarLegTests(unittest.TestCase):
    """A fresh quote with no dollar value is not convertible: a MAZA/BTC pair whose BTC/USD leg
    is missing is held for display only, and a dollar limit must refuse rather than guess."""

    def test_a_fresh_quote_with_no_dollar_value_is_refused(self):
        for quote in ({"usd": None, "stale": False, "age_s": 0},
                      {"usd": "0.00000000", "stale": False, "age_s": 0}):
            reason = price.conversion_refusal(quote)
            self.assertIsInstance(reason, str, quote)
            self.assertTrue(reason, quote)

    def test_a_fresh_quote_with_a_dollar_value_is_convertible(self):
        self.assertIsNone(price.conversion_refusal({"usd": "0.00012345", "stale": False, "age_s": 0}))


class StaleBoundaryTests(unittest.TestCase):
    """The one rule the spend limits and convert() both ask: 899 s is converted at, 900 s is not.

    The age is checked here as well as in the staleness mark, so a quote that reaches this rule
    marked fresh cannot be converted past the line.
    """

    def test_a_quote_899_seconds_old_is_converted_at(self):
        self.assertIsNone(price.conversion_refusal({"usd": "0.00012345", "stale": False, "age_s": 899}))

    def test_a_quote_900_seconds_old_is_refused_even_when_it_is_marked_fresh(self):
        for age in (900, 900.9, 3600):
            with self.subTest(age=age):
                reason = price.conversion_refusal({"usd": "0.00012345", "stale": False, "age_s": age})
                self.assertIsInstance(reason, str, "age %r was converted at" % (age,))
                self.assertIn("900", reason)


class StaleRefusalExplainsTheOtherChoiceTests(unittest.TestCase):
    """The operator's instruction, verbatim: "15 minutes, then refuse but explain the meaning of
    the other choice".

    A refusal that only says "too old" leaves the reader with nothing to do. The message names both
    ways forward and how to take each: a fresh quote (get_price fetches one, and the feeds are
    retried on their own intervals), and a dollar limit restated in coins with the exact switches,
    which needs no price at all. It also says what is NOT a way forward: there is no pinned or
    overridden price a stale quote could be converted at.
    """

    def _stale(self, age=901):
        return price.conversion_refusal({"usd": "0.00012345", "stale": True, "age_s": age})

    def test_the_refusal_names_a_fresh_quote_and_how_to_get_one(self):
        reason = self._stale()
        self.assertIn("901 s old", reason)
        self.assertIn("900", reason)
        self.assertIn("get_price", reason)
        self.assertIn("fresh", reason)

    def test_the_refusal_names_the_coin_switches_that_need_no_price(self):
        reason = self._stale()
        self.assertIn("MAZA_MCP_MAX_SEND_MAZA", reason)
        self.assertIn("MAZA_MCP_MAX_DAILY_MAZA", reason)

    def test_the_refusal_says_a_pinned_price_is_not_a_way_round_it(self):
        reason = self._stale()
        self.assertIn("pinned", reason)

    def test_the_age_check_carries_the_same_alternatives_as_the_stale_mark(self):
        # the second gate: a quote marked fresh whose own age is past the line
        reason = price.conversion_refusal({"usd": "0.00012345", "stale": False, "age_s": 1200})
        self.assertEqual(reason, self._stale(1200))

