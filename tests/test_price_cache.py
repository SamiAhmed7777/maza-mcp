"""The cache half of the price display module, offline: PriceCache and the request path an
MCP tool calls.  A scripted fetch, a fake clock and a fake monotonic timer stand in for the
two upstreams.  The expected values are worked out here by hand from what price.py states it
does (a quote is stale after 900 seconds and dropped after a day; the venue is read again
after 60 seconds and CoinMarketCap after 600, each on its own; one refresh round at a time,
which nobody waits for) - none is produced by calling the module.  The parsing and fetching
half is test_price.py; the stand-ins both files use are in price_harness.py."""
import os
import sys
import tempfile
import time
import unittest
from decimal import Decimal
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import price  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.price import Pair, PriceCache  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402
from price_harness import DOWN, MAZA, REFUSED, T, Clock, Gate, Scripted, ok, row, web  # noqa: E402
from outcome_harness import value_of  # noqa: E402

class StampTests(unittest.TestCase):
    def test_a_stamp_is_overdue_after_its_ttl_or_when_it_is_from_the_future(self):
        self.assertFalse(PriceCache._overdue(100.0, 41.0, 60))         # 59 seconds old
        self.assertTrue(PriceCache._overdue(100.0, 40.0, 60))          # 60 seconds old
        self.assertTrue(PriceCache._overdue(100.0, 101.0, 60))         # the clock stepped backwards

    def test_a_value_is_held_for_a_day_and_never_from_the_future(self):
        self.assertFalse(PriceCache._held(100.0, 0))
        self.assertFalse(PriceCache._held(100.0, 101.0))
        self.assertTrue(PriceCache._held(100_000.0, 100_000.0 - 86_400))
        self.assertFalse(PriceCache._held(100_000.0, 100_000.0 - 86_401))

    def test_the_result_shape_and_its_stale_flag(self):
        pair = Pair("MAZA_BTC", "MAZA", "BTC", Decimal("0.0005"), Decimal("1000"))
        self.assertEqual(price._result(Decimal("10"), "freixlite", pair, Decimal("20000"), 1000, 1150, ["a", "b"]), {
            "price": {"usd": "10.00000000", "source": "freixlite", "pair": "MAZA_BTC", "last": "0.00050000",
                      "quote": "BTC", "quote_usd": "20000.00000000", "updated_at": 1000, "age_s": 150, "stale": False},
            "attempts": ["a", "b"]})
        late = price._result(None, "freixlite", pair, None, 1000, 1901, [])["price"]
        self.assertEqual((late["usd"], late["quote_usd"], late["age_s"], late["stale"]), (None, None, 901, True))
        self.assertEqual(price._result(Decimal("1"), "x", None, None, 0, 50, [])["price"], {
            "usd": "1.00000000", "source": "x", "pair": None, "last": None, "quote": None,
            "quote_usd": None, "updated_at": None, "age_s": 0, "stale": False})

    def test_the_stale_boundary_is_nine_hundred_seconds_unrounded(self):
        # 899 s is converted at; 900 s is not. The age is compared before it is truncated for
        # display: a quote 900.9 s old used to report age 900 and read as fresh.
        pair = Pair("MAZA_BTC", "MAZA", "BTC", Decimal("0.0005"), Decimal("1000"))

        def marked(age):
            return price._result(Decimal("10"), "x", pair, Decimal("20000"), 1000, 1000 + age, [])["price"]

        for age, stale in ((0, False), (899, False), (899.9, False), (900, True), (900.9, True), (901, True)):
            with self.subTest(age=age):
                quote = marked(age)
                self.assertEqual(quote["stale"], stale, quote)
                self.assertEqual(quote["age_s"], int(age), quote)


class LadderTests(unittest.TestCase):
    """The ladder through PriceCache.snapshot(), both upstreams scripted."""

    def cache(self, exchange, cmc, by_id=None):
        self.fetch = Scripted(exchange, cmc, by_id)
        self.clock = Clock()
        return PriceCache(fetch=self.fetch, clock=self.clock.time, mono=self.clock.mono)

    def counts(self):
        return len(self.fetch.venue_calls()), len(self.fetch.cmc_calls())

    def held(self, cache):
        """The ladder as it stands, read without starting a refresh."""
        with cache._lock:
            return cache._build_locked()

    def test_the_venue_price_through_the_dollar_leg_of_the_best_trading_pair(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC"), row("LTC", "0.01", "500", "MAZA_LTC")]),
                           None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        # 0.0005 BTC per MAZA at 20000 dollars per BTC is 10 dollars
        self.assertEqual(cache.snapshot(), {
            "price": {"usd": "10.00000000", "source": "freixlite", "pair": "MAZA_BTC", "last": "0.00050000",
                      "quote": "BTC", "quote_usd": "20000.00000000", "updated_at": T, "age_s": 0, "stale": False},
            "attempts": ["freixlite:ok", "coinmarketcap:ok"]})
        self.assertEqual(self.counts(), (1, 3))

    def test_a_pair_without_a_live_dollar_price_is_skipped_for_one_that_can_be_priced(self):
        cache = self.cache(ok([row("DOGE", "2", "9000", "MAZA_DOGE"), row("BTC", "0.0005", "1000", "MAZA_BTC")]),
                           None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000")})
        snapshot = cache.snapshot()
        self.assertEqual((snapshot["price"]["pair"], snapshot["price"]["usd"], snapshot["attempts"]),
                         ("MAZA_BTC", "10.00000000", ["freixlite:ok", "coinmarketcap:partial"]))

    def test_with_no_dollar_leg_the_best_pair_is_quoted_in_its_own_currency(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), REFUSED)
        self.assertEqual(cache.snapshot(), {
            "price": {"usd": None, "source": "freixlite", "pair": "MAZA_BTC", "last": "0.00050000",
                      "quote": "BTC", "quote_usd": None, "updated_at": T, "age_s": 0, "stale": False},
            "attempts": ["freixlite:ok", "coinmarketcap:http_503"]})

    def test_a_product_above_the_cap_is_skipped_like_a_missing_leg(self):
        cache = self.cache(ok([row("BTC", "1e10", "1000", "MAZA_BTC"), row("LTC", "0.01", "500", "MAZA_LTC")]),
                           None, {164: web("MAZA", "0.05"), 1: web("BTC", "1e6"), 2: web("LTC", "100")})
        shown = cache.snapshot()["price"]
        self.assertEqual((shown["pair"], shown["usd"], shown["quote_usd"]), ("MAZA_LTC", "1.00000000", "100.00000000"))

    def test_when_the_venue_is_down_coinmarketcap_s_own_quote_is_used(self):
        cache = self.cache(DOWN, None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        self.assertEqual(cache.snapshot(), {
            "price": {"usd": "0.05000000", "source": "coinmarketcap", "pair": None, "last": None, "quote": None,
                      "quote_usd": None, "updated_at": T, "age_s": 0, "stale": False},
            "attempts": ["freixlite:unreachable", "coinmarketcap:ok"]})

    def test_a_venue_answer_with_no_trading_pair_is_named_and_falls_through(self):
        cache = self.cache(ok([row("BTC", "1", "5", "DOGE_BTC", base="DOGE")]), None, {164: web("MAZA", "0.05")})
        snapshot = cache.snapshot()
        self.assertEqual((snapshot["price"]["source"], snapshot["attempts"]),
                         ("coinmarketcap", ["freixlite:no_trading_pair", "coinmarketcap:partial"]))

    def test_a_failed_venue_read_keeps_the_old_pairs_with_their_age_and_an_empty_one_drops_them(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), None,
                           {164: web("MAZA", "7"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        self.assertEqual(cache.snapshot()["price"]["usd"], "10.00000000")
        self.clock.now = T + 61
        cache._fetch.exchange = DOWN                       # the venue stops answering
        held = cache.snapshot()
        self.assertEqual((held["price"]["usd"], held["price"]["age_s"], held["attempts"]),
                         ("10.00000000", 61, ["freixlite:unreachable", "coinmarketcap:ok"]))
        self.clock.now = T + 122
        cache._fetch.exchange = ok([row("BTC", "1", "5", "DOGE_BTC", base="DOGE")])   # it answers, with no MAZA pair
        dropped = cache.snapshot()
        self.assertEqual((dropped["price"]["source"], dropped["price"]["usd"], dropped["attempts"]),
                         ("coinmarketcap", "7.00000000", ["freixlite:no_trading_pair", "coinmarketcap:ok"]))

    def test_a_dollar_rate_older_than_a_day_is_not_used_even_for_a_fresh_pair(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC"), row("LTC", "0.01", "500", "MAZA_LTC")]),
                           None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        cache.snapshot()
        with cache._lock:
            cache._cmc_at["BTC"] = T - 86_401              # that one rate is a day and a second old
        shown = self.held(cache)["price"]
        self.assertEqual((shown["pair"], shown["usd"], shown["quote_usd"]), ("MAZA_LTC", "1.00000000", "100.00000000"))

    def test_a_partial_rates_answer_ages_the_rate_that_did_not_come(self):
        cache = self.cache(ok([row("LTC", "0.01", "9000", "MAZA_LTC"), row("BTC", "0.0005", "1000", "MAZA_BTC")]),
                           None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        self.assertEqual(cache.snapshot()["price"]["age_s"], 0)
        self.clock.now = T + 600
        cache._fetch.by_id[2] = (False, None, 500, "http_500")       # the LTC rate does not come this time
        after = cache.snapshot()
        self.assertEqual((after["price"]["age_s"], after["price"]["updated_at"], after["attempts"]),
                         (600, T, ["freixlite:ok", "coinmarketcap:partial"]))

    def test_with_nothing_usable_there_is_no_number_and_both_reasons_are_named(self):
        cache = self.cache(DOWN, REFUSED)
        self.assertEqual(cache.snapshot(), {
            "price": None, "reason": "freixlite:unreachable; coinmarketcap:http_503",
            "attempts": ["freixlite:unreachable", "coinmarketcap:http_503"]})

    def test_each_source_is_read_again_only_after_its_own_ttl(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]),
                           None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000"), 2: web("LTC", "100")})
        cache.snapshot()
        self.assertEqual(self.counts(), (1, 3))
        cache.snapshot()                                   # the same second: what is held
        self.clock.now = T + 59
        cache.snapshot()
        self.assertEqual(self.counts(), (1, 3))
        self.clock.now = T + 60                            # 60 seconds: the venue only
        after = cache.snapshot()["price"]
        self.assertEqual((self.counts(), after["age_s"], after["updated_at"]), ((2, 3), 60, T))
        self.clock.now = T + 599                           # 539 seconds after the venue was read, 599 after the rates
        cache.snapshot()
        self.assertEqual(self.counts(), (3, 3))
        self.clock.now = T + 600                           # the rates only: the venue was read a second ago
        after = cache.snapshot()["price"]
        self.assertEqual((self.counts(), after["age_s"], after["updated_at"]), ((3, 6), 1, T + 599))
        self.clock.now = T + 658                           # neither is due
        cache.snapshot()
        self.assertEqual(self.counts(), (3, 6))
        self.clock.now = T + 659                           # 60 seconds after the venue was last read
        cache.snapshot()
        self.assertEqual(self.counts(), (4, 6))

    def test_a_quote_goes_stale_after_a_quarter_of_an_hour_and_drops_out_after_a_day(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), None,
                           {164: web("MAZA", "0.05"), 1: web("BTC", "20000")})
        cache.snapshot()
        self.clock.now = T + 899
        self.assertFalse(self.held(cache)["price"]["stale"])
        self.clock.now = T + 900  # the line itself is stale: 899 s is converted at, 900 s is not
        at_the_line = self.held(cache)["price"]
        self.assertEqual((at_the_line["stale"], at_the_line["age_s"], at_the_line["usd"]),
                         (True, 900, "10.00000000"))
        self.clock.now = T + 901
        late = self.held(cache)["price"]
        self.assertEqual((late["stale"], late["age_s"], late["usd"]), (True, 901, "10.00000000"))
        self.clock.now = T + 86_400
        self.assertEqual(self.held(cache)["price"]["source"], "freixlite")
        self.clock.now = T + 86_401
        self.assertEqual(self.held(cache), {"price": None, "reason": "freixlite:ok; coinmarketcap:partial",
                                            "attempts": ["freixlite:ok", "coinmarketcap:partial"]})

    def test_a_clock_that_steps_backwards_fetches_again_and_drops_a_quote_from_the_future(self):
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), None,
                           {164: web("MAZA", "0.05"), 1: web("BTC", "20000")})
        cache.snapshot()                                   # read at T
        self.clock.now = T - 40
        self.assertIsNone(self.held(cache)["price"])       # the stamps are 40 seconds in the future: not held
        again = cache.snapshot()                           # and an attempt from the future is overdue
        self.assertEqual((self.counts(), again["price"]["usd"], again["price"]["updated_at"]),
                         ((2, 6), "10.00000000", T - 40))

    def test_a_source_that_raises_is_reported_as_unreachable_and_does_not_starve_the_other(self):
        cache = self.cache(OSError, None, {164: web("MAZA", "0.05"), 1: web("BTC", "20000")})
        snapshot = value_of(cache.snapshot, "the snapshot")
        self.assertEqual((snapshot["price"]["source"], snapshot["attempts"]),
                         ("coinmarketcap", ["freixlite:unreachable", "coinmarketcap:partial"]))
        cache = self.cache(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), OSError)
        snapshot = value_of(cache.snapshot, "the snapshot")
        self.assertEqual((snapshot["price"]["usd"], snapshot["price"]["pair"], snapshot["attempts"]),
                         (None, "MAZA_BTC", ["freixlite:ok", "coinmarketcap:unreachable"]))

    def test_a_cache_whose_upstreams_raise_is_not_wedged(self):
        cache = self.cache(OSError, OSError)
        first = value_of(cache.snapshot, "the snapshot")
        self.assertEqual(first, {"price": None, "reason": "freixlite:unreachable; coinmarketcap:unreachable",
                                 "attempts": ["freixlite:unreachable", "coinmarketcap:unreachable"]})
        self.assertFalse(cache._refreshing)
        self.assertEqual(len(self.fetch.calls), 2)
        self.clock.now = T + 61
        self.assertEqual(cache.snapshot(), first)          # the venue is tried again, the rates once per 600 seconds
        self.assertEqual(len(self.fetch.calls), 3)
        self.clock.now = T + 600
        self.assertEqual(cache.snapshot(), first)          # both are tried again
        self.assertEqual(len(self.fetch.calls), 5)


class SingleFlightTests(unittest.TestCase):
    def cache(self, gate=None):
        fetch = Scripted(ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), None,
                         {164: web("MAZA", "0.05"), 1: web("BTC", "20000")}, gate=gate)
        clock = Clock()
        return PriceCache(fetch=fetch, clock=clock.time, mono=clock.mono), fetch, clock

    def test_serve_answers_what_is_held_and_starts_one_round_at_a_time(self):
        gate = Gate()
        cache, fetch, clock = self.cache(gate)
        nothing = {"price": None, "reason": "freixlite:not_fetched; coinmarketcap:not_fetched",
                   "attempts": ["freixlite:not_fetched", "coinmarketcap:not_fetched"]}
        self.assertEqual(cache.serve(), nothing)           # answered at once
        self.assertTrue(gate.entered.wait(5))
        cache.serve()                                      # a second caller starts no second round
        self.assertEqual(len(fetch.calls), 1)              # the venue request, held at the gate
        clock.now = T - 40                                 # the wall clock steps back while the round runs
        cache.serve()                                      # its stamps are in the future: due again, and still one round
        self.assertEqual(len(fetch.calls), 1)
        gate.release.set()
        limit = time.time() + 5
        while cache._refreshing and time.time() < limit:
            time.sleep(0.01)
        self.assertFalse(cache._refreshing)
        clock.now = T + 1
        served = cache.serve()
        self.assertEqual((served["price"]["usd"], len(fetch.calls)), ("10.00000000", 4))   # the venue, then three rates

    def test_when_no_thread_can_be_started_the_right_to_refresh_is_given_back(self):
        cache, fetch, _clock = self.cache()
        with mock.patch.object(price.threading, "Thread") as thread:
            thread.return_value.start.side_effect = RuntimeError("no threads here")
            self.assertIsNone(cache.serve()["price"])
        self.assertFalse(cache._refreshing)
        self.assertEqual(fetch.calls, [])
        self.assertEqual(cache.snapshot()["price"]["usd"], "10.00000000")   # the caller's own round


class QuoteForNetworkTests(unittest.TestCase):
    def test_no_cache_no_price_and_no_market_off_mainnet(self):
        self.assertEqual(price.quote_for_network(None, "main"),
                         {"price": None, "reason": "price feeds disabled on this server", "attempts": []})
        cache = PriceCache(fetch=Scripted(DOWN, DOWN))
        self.assertEqual(price.quote_for_network(cache, "test"),
                         {"price": None, "reason": "no market for the test network", "attempts": []})
        self.assertEqual(price.quote_for_network(cache, "regtest")["reason"], "no market for the regtest network")
        self.assertEqual(cache._exchange_reason, "not_fetched")             # nothing was fetched

    def test_through_the_tools_a_real_cache_prices_and_converts(self):
        cache = PriceCache(fetch=Scripted(DOWN, (False, None, 404, "http_404"), {164: web("MAZA", "10")}),
                           clock=Clock().time, mono=Clock().mono)
        tools = MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-price-"),
                                 price_enabled=True, audit_enabled=False), prices=cache)
        shown = tools.handle("get_price", {})["result"]
        self.assertEqual((shown["price"]["usd"], shown["price"]["source"]), ("10.00000000", "coinmarketcap"))
        out = tools.handle("convert", {"to": "usd", "amount_maza": "2"})["result"]
        self.assertEqual((out["usd"], out["amount_sats"], out["rate_usd_per_maza"]),
                         ("20.00", 2 * MAZA, "10.00000000"))
        back = tools.handle("convert", {"to": "maza", "usd": "20"})["result"]
        self.assertEqual((back["amount_sats"], back["rounded"]), (2 * MAZA, "down_to_satoshi"))

    def test_through_the_tools_a_quote_that_went_stale_prices_nothing_and_limits_nothing(self):
        # A real cache on the real line: its own mark, read where a payment is checked. The operator's
        # decision: fifteen minutes, then refuse. Before: the stale quote was still converted at.
        clock = Clock()
        venue, rates = ok([row("BTC", "0.0005", "1000", "MAZA_BTC")]), web("BTC", "20000")
        cache = PriceCache(fetch=Scripted(venue, rates), clock=clock.time, mono=clock.mono)
        tools = MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-price-"),
                                 price_enabled=True, audit_enabled=False, allow_send=True,
                                 max_send_usd="0.25", max_daily_usd="0.50"), prices=cache)
        paid = tools.handle("send", {"to_address": tools.backend.bob, "amount_maza": "0.02",
                                     "idempotency_key": "pay-0001"})
        self.assertEqual(paid["ok"], True, paid)  # $10 per MAZA: 0.02 MAZA is inside the $0.25 limit
        clock.now += price.STALE_AFTER_S + 1  # both feeds fall quiet
        cache._fetch.exchange, cache._fetch.cmc = DOWN, DOWN
        held = cache.snapshot()  # its own round: both sources unreachable, the old quote is what is held
        self.assertEqual((held["price"]["usd"], held["price"]["age_s"], held["price"]["stale"]),
                         ("10.00000000", 901, True))
        refused = tools.handle("send", {"to_address": tools.backend.bob, "amount_maza": "0.02",
                                        "idempotency_key": "pay-0002"})
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        self.assertIn("901 s old", refused["error"]["message"])
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats, tools.policy.spent_today()[1]),
                         (0, 0, 1))
        shown = tools.handle("get_price", {})["result"]["price"]  # still shown, with its age
        self.assertEqual((shown["usd"], shown["age_s"], shown["stale"]), ("10.00000000", 901, True))
        conversion = tools.handle("convert", {"to": "usd", "amount_maza": "1"})
        self.assertEqual(conversion["ok"], False, conversion)
        self.assertEqual(conversion["error"]["code"], "price_unavailable")
        cache._fetch.exchange, cache._fetch.cmc = venue, rates  # the feeds answer again
        clock.now += price.CMC_TTL_S + 1  # past BOTH retry intervals: a quote is as old as its oldest input
        fresh = cache.snapshot()
        self.assertEqual((fresh["price"]["age_s"], fresh["price"]["stale"]), (0, False))
        again = tools.handle("send", {"to_address": tools.backend.bob, "amount_maza": "0.02",
                                      "idempotency_key": "pay-0002"})
        self.assertEqual(again["ok"], True, again)
