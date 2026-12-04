"""Spend limits stated in dollars, as the server applies them.

The user's requirement, in order: "The limit should be adjustable choices by
the user" ... "the user should be able to use their AI to adjust it" ... 
"the limit needs to be fully adjustable and it should be based on a dollar
value". So the tests here say:

- a dollar limit reaches the payment check as coins, at the price the server
  holds, re-read before each check (the price decides how many coins "$0.25" is);
- no price held, or one marked stale (older than 15 minutes) -> no payment
  (refused with a code, nothing charged), and the preview says the same before
  anything is sent;
- limits stated in coins are not converted at all, so an old price changes
  nothing on such a server;
- which servers list the tool that changes the limits, and what the configuration
  refuses.

Changing them, and the stored pair a change lives in, is test_limit_changes.py; the
stand-ins both files use are in limit_harness.py.

Every coin figure is worked out by hand from PRICE = 0.0025 USD per MAZA, i.e.
$0.25 = 100 MAZA, $0.50 = 200 MAZA. The price object is a stand-in that serves
what it is told and fetches nothing."""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import limits, price  # noqa: E402
from maza_mcp.config import Config, ConfigError  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402

from limit_harness import HALF, PRICE, Prices, QUARTER, coin_server, limits_path, payment, server  # noqa: E402


class DollarLimitTests(unittest.TestCase):
    """A dollar limit is coins, at the price in force when the payment is checked."""

    def setUp(self):
        self.prices = Prices()
        self.tools = server(prices=self.prices)
        self.path = limits_path(self.tools)

    def test_the_limit_reaches_the_policy_in_satoshis_at_the_held_price(self):
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (QUARTER, HALF))
        self.assertFalse(os.path.exists(self.path))  # nothing has been changed, so nothing is stored

    def test_the_status_shows_the_limit_in_dollars_and_in_coins(self):
        shown = self.tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual(shown["currency"], "usd")
        self.assertEqual((shown["max_send_usd"], shown["max_daily_usd"]), ("0.25", "0.50"))
        self.assertEqual((shown["max_send_maza"], shown["max_daily_maza"]), ("100.00000000", "200.00000000"))
        self.assertEqual((shown["limits_source"], shown["limits_adjustable"], shown["limits_error"]),
                         ("configured", True, None))
        self.assertEqual((shown["price"]["usd"], shown["price"]["stale"]), (PRICE, False))

    def test_a_payment_inside_the_limit_goes_through_and_one_outside_is_refused(self):
        inside = payment(self.tools, "90", "pay-0001")
        self.assertTrue(inside["ok"], inside)
        outside = payment(self.tools, "100.01", "pay-0002")
        self.assertEqual(outside["error"]["code"], "cap_exceeded")
        self.assertEqual(len(self.tools.backend.mempool), 1)

    def test_a_cap_refusal_is_said_in_dollars_too_with_the_price_it_was_converted_at(self):
        # A person thinks in dollars: a refusal names the dollar limit, what it is in coins, and the rate.
        outside = payment(self.tools, "100.01", "pay-0002")
        self.assertEqual(outside["error"]["code"], "cap_exceeded")
        self.assertEqual(outside["error"]["message"],
                         "This payment is above the per-transaction cap on this server. This server's limit is "
                         "0.25000000 USD (100.00 MAZA at %s USD per MAZA)." % PRICE)
        self.assertEqual((outside["error"]["details"]["max_send_usd"], outside["error"]["details"]["at_price_usd"]),
                         ("0.25000000", PRICE))
        for key in ("pay-0003", "pay-0004"):
            self.assertTrue(payment(self.tools, "90", key)["ok"])
        daily = payment(self.tools, "30", "pay-0005")
        self.assertEqual(daily["error"]["message"],
                         "This payment is above what is left of today's cap on this server. The day's limit is "
                         "0.50000000 USD (200.00 MAZA at %s USD per MAZA)." % PRICE)
        self.assertEqual(daily["error"]["details"]["max_daily_usd"], "0.50000000")
        # A server stated in coins is told in coins, as before.
        self.assertEqual(payment(coin_server(), "10.01", "pay-0001")["error"]["message"],
                         "This payment is above the per-transaction cap on this server.")

    def test_the_status_values_what_was_spent_today_in_dollars_and_rounds_it_up(self):
        # 1 MAZA and 3.00000001 MAZA are $0.01000000025 at PRICE: said as 0.01000001, and what is left is
        # the difference - neither figure flatters what was spent.
        self.assertTrue(payment(self.tools, "1", "pay-0001")["ok"])
        self.assertTrue(payment(self.tools, "3.00000001", "pay-0002")["ok"])
        shown = self.tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual((shown["spent_today_maza"], shown["spent_today_usd"], shown["remaining_today_usd"],
                          shown["remaining_today_maza"]), ("4.00000001", "0.01000001", "0.48999999", "195.99999999"))

    def test_the_price_decides_how_many_coins_the_dollar_limit_is(self):
        # Before: limits were coins and a price moved nothing. $0.25 is 100 MAZA at $0.0025 and
        # 200 MAZA at $0.00125 - read again before each check, not once when the server started.
        self.assertEqual(payment(self.tools, "150", "pay-0001")["error"]["code"], "cap_exceeded")
        self.prices.quote["price"]["usd"] = "0.00125"
        self.assertTrue(payment(self.tools, "150", "pay-0002")["ok"])
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (HALF, 400 * COIN))

    def test_the_day_is_valued_at_the_price_in_force_at_the_check(self):
        # Stated behaviour, pinned by name: what was spent today is compared as coins, so a price
        # that falls leaves more room than was used at the time it was spent.
        self.assertTrue(payment(self.tools, "90", "pay-0001")["ok"])
        self.assertTrue(payment(self.tools, "90", "pay-0002")["ok"])
        self.assertEqual(payment(self.tools, "30", "pay-0003")["error"]["code"], "daily_cap_exceeded")
        self.prices.quote["price"]["usd"] = "0.00125"  # the day's limit is now 400 MAZA; 180 are spent
        self.assertTrue(payment(self.tools, "90", "pay-0004")["ok"])  # 270 of 400 MAZA: 95.75 confirmed coins remain
        self.assertEqual(payment(self.tools, "131", "pay-0005")["error"]["code"], "daily_cap_exceeded")  # 270 + 131 > 400



class NoPriceTests(unittest.TestCase):
    """No price held, or one too old to be converted at: a dollar limit cannot be checked, so
    nothing is sent - and nothing charged."""

    def setUp(self):
        self.tools = server(prices=Prices(None))

    def test_a_payment_is_refused_with_the_code_and_nothing_is_charged(self):
        # Before: no such path. Guessing a rate would be the one thing a limit must not do.
        refused = payment(self.tools, "1")
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        self.assertIn("price", refused["error"]["message"])
        self.assertEqual(self.tools.policy.spent_today(), (0, 0))
        self.assertEqual(len(self.tools.backend.mempool), 0)

    def test_the_preview_says_the_same_before_anything_could_be_sent(self):
        preview = self.tools.handle("preview_send", {"to_address": self.tools.backend.bob, "amount_maza": "1",
                                                     "idempotency_key": "pay-0001"})
        self.assertFalse(preview["result"]["allowed"], preview)
        self.assertEqual([item["code"] for item in preview["result"]["blocking"]], ["limits_unpriced"])

    def test_while_the_price_is_lost_the_policy_itself_holds_no_caps(self):
        # Defence in depth: the payment is refused because the limits cannot be applied; and should anything
        # consult the policy without that check, there are no caps there to be checked against either.
        prices = Prices()
        tools = server(prices=prices)
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats), (QUARTER, HALF))
        prices.quote["price"], prices.quote["reason"] = None, "feed down"
        self.assertEqual(payment(tools, "1")["error"]["code"], "limits_unpriced")
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats), (0, 0))

    def test_the_status_names_the_reason_and_no_converted_coins(self):
        shown = self.tools.handle("get_status", {})["result"]
        self.assertEqual(shown["limits"]["limits_error"]["code"], "limits_unpriced")
        self.assertIsNone(shown["limits"]["max_send_maza"])
        self.assertIsNone(shown["limits"]["price"])
        self.assertTrue(any("limits" in line for line in shown["warnings"]), shown["warnings"])

    def test_once_a_price_is_held_the_same_payment_goes_through(self):
        self.prices = self.tools.prices
        self.assertEqual(payment(self.tools, "50", "pay-0001")["error"]["code"], "limits_unpriced")
        self.prices.quote = Prices().quote
        self.assertTrue(payment(self.tools, "50", "pay-0001")["ok"])  # the refusal used no key

    def test_a_price_too_small_to_be_stated_is_no_price(self):
        # A feed figure that rounds to "0.00000000" is not a rate to divide by. Nothing is sent, and the
        # reason says which of the two it was: too small, not missing.
        tiny = server(prices=Prices("0.00000000"))
        refused = payment(tiny, "1")
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        self.assertIn("too small to state in 8 decimal places", refused["error"]["message"])
        self.assertEqual((tiny.policy.spent_today(), len(tiny.backend.mempool)), ((0, 0), 0))

    def test_a_price_that_is_not_a_plain_amount_is_no_price(self):
        # The price module states a price in plain 8-place text. Should anything else arrive, it is not a rate.
        odd = server(prices=Prices("feed down"))
        refused = payment(odd, "1")
        self.assertEqual(refused["error"]["code"], "limits_invalid_price")
        self.assertEqual((odd.policy.spent_today(), len(odd.backend.mempool)), ((0, 0), 0))

    def test_a_configuration_that_skipped_validation_sends_nothing(self):
        # Validation refuses a dollar pair with the feed off, and one on a test network. A caller that builds its
        # configuration without validating still gets a server that sends nothing, and the reason.
        for extra, reason in (({"price_enabled": False}, "price feeds are off on this server (MAZA_MCP_PRICE)"),
                              ({"network": "test"}, "no market for the test network")):
            with self.subTest(extra=extra):
                fields = dict(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-limit-tool-"),
                              price_enabled=True, audit_enabled=False, allow_send=True,
                              max_send_usd="1", max_daily_usd="2")
                config = Config(**dict(fields, **extra))  # built, and deliberately not validated
                tools = MazaTools(config, prices=Prices())
                refused = payment(tools, "1")
                self.assertIn("error", refused, refused)
                self.assertEqual(refused["error"]["code"], "limits_unpriced")
                self.assertIn(reason, refused["error"]["message"])
                self.assertEqual((tools.policy.spent_today(), len(tools.backend.mempool)), ((0, 0), 0))

    # -- a price marked stale is no price for a limit ------------------------------------------
    # The operator's decision: fifteen minutes, then refuse. Until it, a stale price was still converted
    # at, for as long as it was held (a day), and the status said so in a warning.

    def test_a_price_marked_stale_refuses_the_payment_and_charges_nothing(self):
        # Before: converted at, with a warning. The last trade may be long behind the market, so a dollar
        # limit built on it would misstate what a payment costs.
        old = server(prices=Prices(age=901, stale=True))
        refused = payment(old, "1")
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        self.assertEqual(refused["error"]["message"],
                         "No MAZA price is held that a dollar limit can be converted at (the price held is "
                         "901 s old, and only a price younger than 900 s is converted at. The other choice is "
                         "a FRESH quote: get_price asks the feeds now (the venue is retried every 60 s and the "
                         "dollar rates every 600 s, and a round that answers replaces this one), so ask again "
                         "once a fresh quote is held. A dollar limit has a second way round that needs no price "
                         "at all: state it in coins with MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA (or "
                         "set_spend_limits with max_send_maza and max_daily_maza). There is no pinned price to "
                         "convert at: this server holds no override, and a stale quote is never converted at.), "
                         "so the limits cannot be applied. Nothing was sent.")
        self.assertEqual((old.policy.spent_today(), len(old.backend.mempool)), ((0, 0), 0))

    def test_a_stale_price_blocks_the_preview_too(self):
        old = server(prices=Prices(age=3600, stale=True))
        preview = old.handle("preview_send", {"to_address": old.backend.bob, "amount_maza": "1",
                                              "idempotency_key": "pay-0001"})
        self.assertEqual(preview["result"]["allowed"], False, preview)
        self.assertEqual([item["code"] for item in preview["result"]["blocking"]], ["limits_unpriced"])

    def test_while_the_price_goes_stale_the_policy_holds_no_caps_and_the_status_says_why(self):
        # Defence in depth, as for a lost price; and the status still SHOWS the price, with its age.
        prices = Prices()
        tools = server(prices=prices)
        self.assertEqual(payment(tools, "1", "pay-0001")["ok"], True)
        prices.quote["price"].update({"age_s": 3600, "stale": True})
        refused = payment(tools, "1", "pay-0002")
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats), (0, 0))
        self.assertEqual(tools.policy.spent_today()[1], 1)  # the first payment only
        shown = tools.handle("get_status", {})
        self.assertEqual(shown["ok"], True, shown)
        shown_limits = shown["result"]["limits"]
        self.assertIsNotNone(shown_limits["limits_error"], shown_limits)
        self.assertEqual(shown_limits["limits_error"]["code"], "limits_unpriced")
        self.assertEqual(shown_limits["max_send_maza"], None)
        self.assertEqual((shown_limits["price"]["usd"], shown_limits["price"]["stale"]), (PRICE, True))
        self.assertTrue(any("limits_unpriced" in line and "3600 s old" in line for line in shown["result"]["warnings"]),
                        shown["result"]["warnings"])
        self.assertEqual(any("converted at it" in line for line in shown["result"]["warnings"]), False,
                         shown["result"]["warnings"])  # the sentence that used to say the limits were

    def test_fifteen_minutes_is_the_line_and_the_age_is_what_is_read(self):
        # The operator's decision, in seconds; 899 s is converted at and 900 s is not. The age is
        # checked as well as the mark, so a quote that reaches this rule marked fresh at the line
        # (a caller-assembled quote, or one from before the unrounded comparison) is still refused.
        self.assertEqual(price.STALE_AFTER_S, 900)
        self.assertEqual(payment(server(prices=Prices(age=899, stale=False)), "1")["ok"], True)
        at_the_line = payment(server(prices=Prices(age=900, stale=False)), "1")
        self.assertEqual(at_the_line["ok"], False, at_the_line)
        self.assertEqual(at_the_line["error"]["code"], "limits_unpriced")
        past = payment(server(prices=Prices(age=901, stale=True)), "1")
        self.assertEqual(past["ok"], False, past)
        self.assertEqual(past["error"]["code"], "limits_unpriced")

    def test_once_a_fresh_price_is_held_the_same_payment_goes_through(self):
        prices = Prices(age=3600, stale=True)
        tools = server(prices=prices)
        refused = payment(tools, "50", "pay-0001")
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        prices.quote = Prices().quote
        self.assertEqual(payment(tools, "50", "pay-0001")["ok"], True)  # the refusal used no key

    def test_a_quote_without_its_staleness_mark_is_not_converted_at(self):
        # Only the price module's own quote is converted at: one without its mark is not read as fresh.
        prices = Prices()
        del prices.quote["price"]["stale"]
        refused = payment(server(prices=prices), "1")
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "limits_unpriced")
        self.assertIn("no staleness mark", refused["error"]["message"])
        self.assertEqual(refused["error"]["message"].count("900 s"), 0)  # not the age reason


class CoinLimitTests(unittest.TestCase):
    """Limits stated in MAZA coins are not converted at all, so the rule for an old price - fifteen
    minutes, then refuse - has nothing to bite on there: a payment goes through and the status is content."""

    def test_a_stale_price_changes_nothing_on_a_server_limited_in_coins(self):
        tools = MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-coin-limit-"),
                                 price_enabled=True, allow_send=True, max_send_maza="10", max_daily_maza="20"),
                          prices=Prices(age=3600, stale=True))
        tools.config.validate()
        sent = payment(tools, "1", "pay-0001")
        self.assertEqual((sent["ok"], sent["result"]["limits_after"]["remaining_today_maza"]), (True, "19.00000000"))
        shown = tools.handle("get_status", {})
        self.assertEqual(shown["ok"], True, shown)
        shown_limits = shown["result"]["limits"]
        self.assertIsNone(shown_limits["limits_error"])
        self.assertEqual((shown_limits["max_send_maza"], shown_limits["max_daily_maza"], shown_limits["price"]),
                         ("10", "20", None))
        self.assertEqual([line for line in shown["result"]["warnings"] if "price" in line.lower()], [])
class WhereTheToolExistsTests(unittest.TestCase):
    """The tool is offered where limits apply, in the unit that server speaks."""

    def test_it_is_listed_for_a_capped_server_in_either_unit_and_not_for_an_uncapped_one(self):
        self.assertIn("set_spend_limits", server().names)
        self.assertIn("set_spend_limits", coin_server().names)
        plain = MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-limit-tool-"),
                                 price_enabled=False, audit_enabled=False))
        self.assertNotIn("set_spend_limits", plain.names)
        self.assertEqual(plain.handle("set_spend_limits", {"max_send_usd": "5"})["error"]["code"],
                         "tool_not_available")

    def uncapped(self):
        """Both spending switches off: the one server that has no limits at all."""
        return MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-limit-tool-"),
                                price_enabled=False, audit_enabled=False))

    def test_an_uncapped_server_reports_no_limits_problem(self):
        # Measured: no limits, no error. With the early return of refresh_limits() removed, every
        # such server (every read-only deployment) reported limits_invalid_amount here.
        shown = self.uncapped().handle("get_status", {})["result"]["limits"]
        self.assertIsNone(shown["limits_error"])
        self.assertEqual((shown["max_send_maza"], shown["max_daily_maza"], shown["limits_adjustable"]),
                         (None, None, False))

    def test_an_uncapped_server_ignores_a_limits_file(self):
        # Caps off means no limits at all: a file in the state dir (written by the command line,
        # say) caps nothing here, and the status says nothing about it. Measured with a 1 MAZA
        # pair in the file: the status as without one, a preview allowed, a payment of 5 MAZA paid.
        plain = self.uncapped()
        limits.write(limits_path(plain), "maza", "1", "2", now=1)
        self.assertEqual((plain.policy.max_send_sats, plain.policy.max_daily_sats), (0, 0))
        shown = plain.handle("get_status", {})["result"]["limits"]
        self.assertIsNone(shown["limits_error"])
        self.assertEqual((shown["max_send_maza"], shown["max_daily_maza"], shown["limits_source"]),
                         (None, None, "configured"))
        asked = {"to_address": plain.backend.bob, "amount_maza": "5", "idempotency_key": "pay-0001"}
        preview = plain.handle("preview_send", asked)
        self.assertEqual((preview["ok"], preview["result"]["allowed"], preview["result"]["blocking"]),
                         (True, True, []), preview)
        paid = payment(plain, "5", "pay-0002")
        self.assertTrue(paid["ok"], paid)
        self.assertEqual((plain.policy.max_send_sats, plain.policy.max_daily_sats), (0, 0))

    def test_its_definition_names_whose_call_it_is_and_tells_an_agent_not_to_raise_on_its_own(self):
        from maza_mcp.registry import CATEGORY_ORDER, SPECS
        spec = SPECS["set_spend_limits"]
        self.assertEqual(spec.category, "limits")
        self.assertLess(CATEGORY_ORDER.index("broadcast"), CATEGORY_ORDER.index("limits"))
        self.assertLess(CATEGORY_ORDER.index("limits"), CATEGORY_ORDER.index("admin"))
        self.assertFalse(spec.read_only)
        self.assertFalse(spec.chain)
        for phrase in ("when the person", "on your own", "no ceiling", "dollar"):
            self.assertIn(phrase, spec.description)
        self.assertEqual(spec.schema["required"], [])
        self.assertEqual(sorted(spec.schema["properties"]),
                         ["max_daily_maza", "max_daily_usd", "max_send_maza", "max_send_usd"])
        self.assertFalse(spec.schema["additionalProperties"])

    def test_a_coin_denominated_server_reads_as_it_did_and_adjusts_in_coins(self):
        # Before: limits in coins, read from the environment when the server started.
        tools = coin_server()
        shown = tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual((shown["currency"], shown["max_send_maza"], shown["max_daily_maza"], shown["max_send_usd"]),
                         ("maza", "10", "20", None))
        self.assertIsNone(shown["price"])
        done = tools.handle("set_spend_limits", {"max_send_maza": "50", "max_daily_maza": "60"})
        self.assertTrue(done["ok"], done)
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats), (50 * COIN, 60 * COIN))
        self.assertIsNone(done["result"]["in_coins"])
        self.assertEqual(done["text"], "Spend limits changed: per payment 10.00 MAZA -> 50.00 MAZA, "
                                    "per day 20.00 MAZA -> 60.00 MAZA.")
        refused = tools.handle("set_spend_limits", {"max_send_usd": "5"})
        self.assertEqual(refused["error"]["code"], "invalid_argument")
        self.assertIn("max_send_maza", refused["error"]["message"])



class ConfigurationTests(unittest.TestCase):
    """What a mainnet server accepts as its limits, and what it refuses at startup."""

    def config(self, **values):
        base = dict(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-limit-tool-"), allow_send=True,
                    max_send_usd="50", max_daily_usd="200")
        base.update(values)
        return Config(**base)

    def refused(self, **values):
        with self.assertRaises(ConfigError) as caught:
            self.config(**values).validate()
        return str(caught.exception)

    def test_dollar_limits_are_accepted_with_the_price_feed_on_mainnet(self):
        config = self.config()
        config.validate()
        self.assertEqual(config.limits_currency, "usd")

    def test_a_test_network_cannot_state_limits_in_dollars(self):
        self.assertIn("no market", self.refused(network="test"))

    def test_dollar_limits_need_the_price_feed(self):
        self.assertIn("MAZA_MCP_PRICE", self.refused(price_enabled=False))

    def test_one_unit_only(self):
        self.assertIn("one unit", self.refused(max_send_maza="10"))

    def test_both_dollar_limits_are_required_when_sending_is_on(self):
        self.assertIn("MAZA_MCP_MAX_DAILY_USD", self.refused(max_daily_usd=""))
        self.assertIn("MAZA_MCP_MAX_SEND_USD", self.refused(max_send_usd="", max_daily_usd="200"))

    def test_the_day_must_cover_the_payment(self):
        self.assertIn("MAZA_MCP_MAX_DAILY_USD must be >= MAZA_MCP_MAX_SEND_USD", self.refused(max_daily_usd="10"))

    def test_a_mistyped_dollar_limit_is_refused_by_name(self):
        for bad in ("abc", "1e3", "-1", "0", "1,5"):
            with self.subTest(value=bad):
                self.assertIn("MAZA_MCP_MAX_SEND_USD", self.refused(max_send_usd=bad))

    def test_a_limit_set_while_sending_is_off_is_still_checked(self):
        # Before: the same rule for the coin limits. A typo must not wait for the day send is switched on.
        self.assertIn("MAZA_MCP_MAX_DAILY_USD", self.refused(allow_send=False, max_daily_usd="abc"))

    def test_the_summary_names_the_unit_and_the_dollar_limits(self):
        summary = self.config().summary()
        self.assertEqual((summary["spend"]["limits_currency"], summary["spend"]["max_send_usd"],
                          summary["spend"]["max_daily_usd"]), ("usd", "50", "200"))

    def test_the_environment_reads_the_dollar_limits(self):
        config = Config.from_env({"MAZA_MCP_MODE": "demo", "MAZA_MCP_ALLOW_SEND": "1", "MAZA_MCP_MAX_SEND_USD": " 50 ",
                                  "MAZA_MCP_MAX_DAILY_USD": "200", "MAZA_MCP_STATE_DIR": tempfile.mkdtemp(prefix="maza-mcp-")})
        config.validate()
        self.assertEqual((config.max_send_usd, config.max_daily_usd, config.limits_currency), ("50", "200", "usd"))


if __name__ == "__main__":
    unittest.main()
