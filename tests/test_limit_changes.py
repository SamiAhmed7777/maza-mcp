"""Spend limits as the tool that works with the server changes them, and the stored pair a
change lives in.

The user's requirement, in order: "The limit should be adjustable choices by
the user" ... "the user should be able to use their AI to adjust it" ... 
"the limit needs to be fully adjustable and it should be based on a dollar
value". So the tests here say:

- the AI that works with the server may raise or lower the limits to ANY amount
  (there is no ceiling), one amount or both, and the next payment is checked
  against the new pair without a restart;
- a pair the conversion refuses - a dollar limit that buys no satoshi - is
  refused BEFORE it is stored, so the pair in force stays the one that was there;
- a changed limit survives a restart, every change is in the audit trail, and
  a stored file that cannot be trusted refuses payments instead of being
  guessed at - until the tool writes it again.

A dollar limit as the server applies it is test_limit_tool.py; the stand-ins both
files use are in limit_harness.py.

Every coin figure is worked out by hand from PRICE = 0.0025 USD per MAZA, i.e.
$0.25 = 100 MAZA, $0.50 = 200 MAZA. The price object is a stand-in that serves
what it is told and fetches nothing."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import limits  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402

from limit_harness import FIVE, HALF, PRICE, Prices, QUARTER, TEN_CENTS, TWENTY, coin_server, limits_path, payment, server  # noqa: E402


class AdjustableTests(unittest.TestCase):
    """The AI that works with the server moves the limits, to any amount, when the person asks."""

    def setUp(self):
        self.tools = server()
        self.path = limits_path(self.tools)

    def change(self, **amounts):
        return self.tools.handle("set_spend_limits", amounts)

    def test_lowering_takes_effect_on_the_next_payment(self):
        # Before: limits were read from the environment when the server started, and that was that.
        done = self.change(max_send_usd="0.10")
        self.assertTrue(done["ok"], done)
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (TEN_CENTS, HALF))
        self.assertEqual(payment(self.tools, "50", "pay-0001")["error"]["code"], "cap_exceeded")
        self.assertTrue(payment(self.tools, "30", "pay-0002")["ok"])

    def test_raising_past_what_was_configured_is_allowed_and_shown_in_coins(self):
        # "the limit needs to be fully adjustable": there is no ceiling above the configured pair.
        done = self.change(max_send_usd="5", max_daily_usd="20")
        self.assertTrue(done["ok"], done)
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (FIVE, TWENTY))
        self.assertEqual(done["result"]["in_coins"], {"max_send_maza": "2000.00000000", "max_daily_maza": "8000.00000000",
                                                     "at_price_usd": PRICE, "price_source": "freixlite",
                                                     "price_age_s": 5, "price_stale": False})
        self.assertTrue(payment(self.tools, "150", "pay-0001")["ok"])

    def test_the_result_says_what_changed_from_what_and_whose_call_it_is(self):
        done = self.change(max_send_usd="5", max_daily_usd="20")  # the day must still cover the payment
        self.assertEqual(done["result"]["before"], {"max_send_usd": "0.25000000", "max_daily_usd": "0.50000000"})
        self.assertEqual(done["result"]["after"], {"max_send_usd": "5.00000000", "max_daily_usd": "20.00000000"})
        self.assertTrue(done["result"]["raised"])
        self.assertEqual(done["result"]["text_hint"][:12], "Tell the per")
        self.assertIn("$5.00", done["text"])  # said in dollars, with the sign
        self.assertIn("2000.00 MAZA", done["text"])
        lowered = self.change(max_send_usd="1")
        self.assertFalse(lowered["result"]["raised"])
        self.assertIn("$1.00", lowered["text"])

    def test_one_amount_alone_leaves_the_other_as_it_was(self):
        self.assertTrue(self.change(max_daily_usd="1")["ok"])
        shown = self.tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual((shown["max_send_usd"], shown["max_daily_usd"]), ("0.25000000", "1.00000000"))
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (QUARTER, 400 * COIN))
        # One amount moved is still a raise or a lowering, and the result says which.
        self.assertTrue(self.change(max_daily_usd="2")["result"]["raised"])
        self.assertFalse(self.change(max_daily_usd="1")["result"]["raised"])

    def test_a_change_stored_while_the_price_is_lost_is_reported_and_sends_stay_refused(self):
        # The pair is written first, then applied. If no price is held by then, the change is stored, the result
        # says it is not in force yet, and payments stay refused until a price is held again.
        prices = Prices()
        self.tools = server(prices=prices)
        prices.quote["price"], prices.quote["reason"] = None, "feed down"
        done = self.change(max_send_usd="5", max_daily_usd="20")
        self.assertTrue(done["ok"], done)
        self.assertEqual(done["result"]["limits_error"]["code"], "limits_unpriced")
        self.assertEqual(done["result"]["after"], {"max_send_usd": "5.00000000", "max_daily_usd": "20.00000000"})
        self.assertIsNone(done["result"]["in_coins"])
        self.assertIn("cannot be applied yet (limits_unpriced)", done["text"])
        self.assertEqual(payment(self.tools, "1")["error"]["code"], "limits_unpriced")
        prices.quote["price"], prices.quote["reason"] = Prices().quote["price"], ""
        self.assertTrue(payment(self.tools, "1")["ok"])  # the price is back: the stored pair is what applies
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (FIVE, TWENTY))

    def test_the_summary_after_a_payment_reports_the_day_limit_in_force(self):
        # Before: "remaining today" came from the pair the server started with - a stale figure after a
        # change, and None on a server whose limits are in dollars, as if it had no day limit.
        self.assertTrue(self.change(max_send_usd="5", max_daily_usd="20")["ok"])
        done = payment(self.tools, "40", "pay-0001")  # $0.10 at PRICE
        self.assertTrue(done["ok"], done)
        after = done["result"]["limits_after"]
        self.assertEqual(after["remaining_today_maza"], "7960.00000000")  # 8000 MAZA is $20, less the 40 paid
        self.assertEqual((after["spent_today_usd"], after["remaining_today_usd"]), ("0.10000000", "19.90000000"))
        # A server stated in coins: the stored pair, not the configured one.
        coins = coin_server()  # configured 10 / 20 MAZA
        self.assertTrue(coins.handle("set_spend_limits", {"max_send_maza": "50", "max_daily_maza": "100"})["ok"])
        done = payment(coins, "10", "pay-0001")
        self.assertTrue(done["ok"], done)
        self.assertEqual(done["result"]["limits_after"]["remaining_today_maza"], "90.00000000")
        self.assertNotIn("remaining_today_usd", done["result"]["limits_after"])
        # A server with no day limit says so.
        free = MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-limit-tool-"),
                                price_enabled=False, audit_enabled=False))
        done = payment(free, "1", "pay-0001")
        self.assertTrue(done["ok"], done)
        self.assertIsNone(done["result"]["limits_after"]["remaining_today_maza"])

    def test_a_day_below_the_payment_is_refused_and_nothing_changes(self):
        self.assertTrue(self.change(max_send_usd="5", max_daily_usd="20")["ok"])
        refused = self.change(max_daily_usd="1")
        self.assertEqual(refused["error"]["code"], "daily_below_payment")
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (FIVE, TWENTY))
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["max_daily"], "20.00000000")

    def stored_bytes(self):
        with open(self.path, "rb") as handle:
            return handle.read()

    def test_a_dollar_pair_that_buys_no_satoshi_is_refused_before_it_is_stored(self):
        # A pair the server will not apply is refused AT the conversion, before the file is touched.
        # Storing it first overwrote the pair in force with one that was then reported as "cannot be
        # applied yet", so the operator was left with no limit in force at all - not the one they set.
        self.assertTrue(self.change(max_send_usd="5", max_daily_usd="20")["ok"])
        before = self.stored_bytes()
        # $0.00000001 at $2 per MAZA is 5e-9 MAZA: the floor of the conversion is 0 satoshis.
        self.tools.prices.quote["price"]["usd"] = "2"
        refused = self.change(max_send_usd="0.00000001")
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "amount_below_one_satoshi")
        # the operator is told which field, which amount, and at which price
        for part in ("max_send_usd", "0.00000001", "2 USD per MAZA"):
            self.assertIn(part, refused["error"]["message"])
        # the pair in force is still the one that was there: the file was not written
        self.assertEqual(self.stored_bytes(), before)
        stored, error = limits.read(self.path)
        self.assertIsNone(error)
        self.assertEqual((stored["max_send"], stored["max_daily"]), ("5.00000000", "20.00000000"))
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (FIVE, TWENTY))
        # and a limit IS in force: $5 is 2.5 MAZA at the price held now, and 1 MAZA is paid
        paid = payment(self.tools, "1", "pay-0001")
        self.assertTrue(paid["ok"], paid)

    def test_the_refusal_names_the_day_field_when_it_is_the_one_that_buys_no_satoshi(self):
        self.assertTrue(self.change(max_send_usd="5", max_daily_usd="20")["ok"])
        before = self.stored_bytes()
        # $0.00000002 at $2 is exactly one satoshi; a day of $0.00000001 beside it is zero
        self.tools.prices.quote["price"]["usd"] = "2"
        refused = self.change(max_send_usd="0.00000002", max_daily_usd="0.00000001")
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "amount_below_one_satoshi")
        self.assertIn("max_daily_usd", refused["error"]["message"])
        self.assertEqual(self.stored_bytes(), before)
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (FIVE, TWENTY))

    def test_an_amount_the_grammar_refuses_is_an_argument_error_and_nothing_changes(self):
        for bad in ("abc", "1e3", "-1", "0", "", "1,5", True, None, [5]):
            with self.subTest(value=bad):
                refused = self.change(max_send_usd=bad)
                self.assertEqual(refused["error"]["code"], "invalid_argument", bad)
                self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (QUARTER, HALF))
                self.assertFalse(os.path.exists(self.path))

    def test_a_number_from_a_json_client_is_read_like_its_text(self):
        self.assertTrue(self.change(max_send_usd=0.4)["ok"])  # the day is $0.50: a payment limit above it is refused
        self.assertEqual(self.tools.policy.max_send_sats, 160 * COIN)
        self.assertTrue(self.change(max_send_usd=0.5)["ok"])
        self.assertEqual(self.tools.policy.max_send_sats, 200 * COIN)

    def test_the_other_units_arguments_are_refused_with_a_pointer_to_these(self):
        refused = self.change(max_send_maza="5")
        self.assertEqual(refused["error"]["code"], "invalid_argument")
        self.assertIn("max_send_usd", refused["error"]["message"])

    def test_no_amount_at_all_is_an_argument_error(self):
        refused = self.change()
        self.assertIn("error", refused, refused)
        self.assertEqual(refused["error"]["code"], "invalid_argument")

    def test_the_change_is_felt_without_a_restart_and_stored_owner_only(self):
        self.change(max_send_usd="0.40")
        stored, error = limits.read(self.path)
        self.assertIsNone(error)
        self.assertEqual((stored["currency"], stored["max_send"]), ("usd", "0.40000000"))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_a_change_and_a_payment_never_interleave(self):
        # Before: no such path. The pair is swapped under the payment lock: a limit set while a
        # payment is being prepared waits for another call rather than landing inside it.
        self.tools._pay_lock.acquire()
        try:
            busy = self.change(max_send_usd="5")
            self.assertIn("error", busy, busy)
            self.assertTrue(self.tools._pay_lock.locked(), "the refused change let go of the payment lock")
        finally:
            if self.tools._pay_lock.locked():
                self.tools._pay_lock.release()
        self.assertEqual(busy["error"]["code"], "server_busy")
        self.assertEqual(self.tools.policy.max_send_sats, QUARTER)
        self.assertTrue(self.change(max_send_usd="0.40")["ok"])

    def test_every_change_is_in_the_audit_trail_with_its_amounts(self):
        tools = server(audit=True)
        tools.handle("set_spend_limits", {"max_send_usd": "0.40"})
        tools.handle("set_spend_limits", {"max_send_usd": "abc"})
        lines = [entry for entry in tools.audit.tail(10) if entry["tool"] == "set_spend_limits"]
        self.assertEqual([(entry["ok"], entry["args"]) for entry in lines],
                         [(True, {"max_send_usd": "0.40"}), (False, {"max_send_usd": "abc"})])



class StoredLimitTests(unittest.TestCase):
    """What a restart, a command line or a broken file means for the limits in force."""

    def setUp(self):
        self.tools = server()
        self.path = limits_path(self.tools)

    def test_a_changed_limit_survives_a_restart(self):
        self.tools.handle("set_spend_limits", {"max_send_usd": "5", "max_daily_usd": "20"})
        again = MazaTools(self.tools.config, prices=Prices())
        self.assertEqual((again.policy.max_send_sats, again.policy.max_daily_sats), (FIVE, TWENTY))
        shown = again.handle("get_status", {})["result"]["limits"]
        self.assertEqual((shown["limits_source"], shown["max_send_usd"], shown["max_daily_usd"]),
                         ("stored", "5.00000000", "20.00000000"))
        self.assertIsInstance(shown["limits_adjusted_at"], int)

    def test_a_file_in_the_command_lines_own_format_is_picked_up_and_entered_in_the_audit_trail(self):
        # This test writes the file with limits.write (the format the command line writes); the
        # real command line is exercised by RealCommandLineTests below and by
        # test_limit_cli.RealProcessTests. What is pinned here is the SERVER side: the running
        # server reads the file before its next check and records that the pair in force changed.
        tools = server(audit=True)
        limits.write(limits_path(tools), "usd", "5", "20", now=1_730_000_777)
        shown = tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual((tools.policy.max_send_sats, shown["limits_source"], shown["limits_adjusted_at"]),
                         (FIVE, "stored", 1_730_000_777))
        changed = [entry for entry in tools.audit.tail(10) if entry["tool"] == "limits_changed"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["args"], {"currency": "usd", "max_send": "5.00000000", "max_daily": "20.00000000"})
        tools.handle("get_status", {})  # the same file is not a second change
        self.assertEqual(len([entry for entry in tools.audit.tail(10) if entry["tool"] == "limits_changed"]), 1)

    def test_a_file_in_the_command_lines_own_format_is_read_before_the_next_payment(self):
        # No status call in between: the payment itself reads the file first. Measured: the
        # configured pair allows 100 MAZA, the file's pair 2000 MAZA, and 150 MAZA is paid.
        tools = server(audit=True)
        limits.write(limits_path(tools), "usd", "5", "20", now=1_730_000_777)
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats), (QUARTER, HALF))
        paid = payment(tools, "150", "pay-0001")
        self.assertTrue(paid["ok"], paid)
        self.assertEqual([entry["tool"] for entry in tools.audit.tail(10)], ["limits_changed", "send"])

    def test_the_real_command_line_writes_a_file_the_running_server_picks_up_and_audits(self):
        # The end-to-end path the two tests above used to claim in their names: a separate
        # process runs `python -m maza_mcp limit`, and this process's server then pays under the
        # new pair and records the change in its audit trail.
        tools = server(audit=True)
        state = os.path.dirname(limits_path(tools))
        environment = {key: value for key, value in os.environ.items() if not key.startswith("MAZA_MCP_")}
        environment.update({"PYTHONPATH": ROOT, "PYTHONDONTWRITEBYTECODE": "1"})
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "maza_mcp", "limit", "--state-dir", state,
             "--send-usd", "5", "--daily-usd", "20"],
            cwd=ROOT, env=environment, capture_output=True, text=True, timeout=120)
        self.assertEqual((completed.returncode, completed.stderr), (0, ""), completed.stdout)
        self.assertIn("Spend limits changed", completed.stdout)
        stored, error = limits.read(limits_path(tools))
        self.assertIsNone(error)
        self.assertEqual((stored["currency"], stored["max_send"], stored["max_daily"]), ("usd", "5.00000000", "20.00000000"))
        self.assertEqual(os.stat(limits_path(tools)).st_mode & 0o777, 0o600)
        self.assertEqual((tools.policy.max_send_sats, tools.policy.max_daily_sats), (QUARTER, HALF))
        paid = payment(tools, "150", "pay-0001")
        self.assertTrue(paid["ok"], paid)
        self.assertEqual([entry["tool"] for entry in tools.audit.tail(10)], ["limits_changed", "send"])

    def test_moving_the_file_aside_returns_to_the_configured_limits(self):
        self.tools.handle("set_spend_limits", {"max_send_usd": "0.40"})
        os.unlink(self.path)
        shown = self.tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual((self.tools.policy.max_send_sats, shown["limits_source"]), (QUARTER, "configured"))

    def test_a_file_that_cannot_be_trusted_refuses_payments_until_it_is_written_again(self):
        self.tools.handle("set_spend_limits", {"max_send_usd": "0.40"})
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{someone edited this")
        os.chmod(self.path, 0o600)  # owner-only again: what is wrong now is the content, and only the content
        refused = payment(self.tools, "1", "pay-0001")
        self.assertEqual(refused["error"]["code"], "limits_corrupt")
        self.assertEqual(self.tools.policy.spent_today(), (0, 0))
        # and the policy holds no caps while the file cannot be trusted (they were 160 / 200 MAZA a moment ago)
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (0, 0))
        self.assertEqual(payment(self.tools, "1", "pay-0002")["error"]["code"], "limits_corrupt")  # a retry changes nothing
        shown = self.tools.handle("get_status", {})["result"]
        self.assertEqual(shown["limits"]["limits_error"]["code"], "limits_corrupt")
        self.assertTrue(any("limits" in line for line in shown["warnings"]), shown["warnings"])
        repaired = self.tools.handle("set_spend_limits", {"max_send_usd": "0.5", "max_daily_usd": "2"})
        self.assertTrue(repaired["ok"], repaired)
        self.assertTrue(payment(self.tools, "150", "pay-0003")["ok"])

    def test_a_file_wider_than_owner_only_is_not_trusted(self):
        self.tools.handle("set_spend_limits", {"max_send_usd": "0.40"})
        os.chmod(self.path, 0o644)
        self.assertEqual(payment(self.tools, "1", "pay-0001")["error"]["code"], "limits_unsafe")
        os.chmod(self.path, 0o600)
        self.assertTrue(payment(self.tools, "1", "pay-0001")["ok"])

    def test_a_file_in_the_other_unit_is_not_trusted(self):
        limits.write(self.path, "maza", "5", "20", now=1)
        refused = payment(self.tools, "1", "pay-0001")
        self.assertIn("error", refused, refused)  # a payment went through where a refusal was expected
        self.assertEqual(refused["error"]["code"], "limits_corrupt")
        self.assertIn("states its amounts in maza", refused["error"]["message"])
        self.assertEqual((self.tools.policy.max_send_sats, self.tools.policy.max_daily_sats), (0, 0))

    def test_a_tool_change_makes_no_second_audit_line(self):
        tools = server(audit=True)
        tools.handle("set_spend_limits", {"max_send_usd": "0.40"})
        self.assertEqual([entry["tool"] for entry in tools.audit.tail(10)], ["set_spend_limits"])


if __name__ == "__main__":
    unittest.main()
