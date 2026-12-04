"""`maza-mcp limit`: the limits changed from a shell, with no AI in the loop.

The user's requirement: "The limit should be adjustable choices by the user" ...
"a person can raise or lower the limits on a running server" ... "the limit needs
to be fully adjustable and it should be based on a dollar value". The tests here
say:

- `maza-mcp limit` shows the pair in force for a server's state dir: the stored
  pair with its unit and the time it was changed, or that nothing is stored;
- `maza-mcp limit --send-usd 5 --daily-usd 20` (or the same two in --maza) changes
  it, one amount or both. No node and no price are needed to state a pair, and a
  server that is already running re-reads it at its next payment. A pair in
  dollars is converted there, at the price the server holds then, so a limit
  that buys no satoshi is refused there (`amount_below_one_satoshi`) - which is
  why the command says the pair is re-read, never that it is applied;
- a refused amount, a pair in two units, a day below the payment, or a file stated
  in the other unit exits 2 and leaves the file exactly as it was;
- a file that cannot be trusted is reported (exit 1) and is replaced by a change
  that states both amounts;
- `maza-mcp check` fails while the limits in force cannot be applied, as it does
  for a ledger that cannot be read: such a server refuses every payment.
- a check run in this process asks no price feed over the network and leaves
  no background thread behind it.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import __main__ as cli  # noqa: E402
from maza_mcp import limits  # noqa: E402
from maza_mcp import price  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402

USD_CAPS = {"MAZA_MCP_MAX_SEND_USD": "0.25", "MAZA_MCP_MAX_DAILY_USD": "0.50"}


def unreachable_feed(url, timeout, headers):
    """What a price feed answers inside this module: nothing (``unreachable``)."""
    return False, None, None, "unreachable"


def run_cli(arguments, environment=None):
    """Run the command line in this process. ``environment`` is added to a copy of this
    process's environment without any MAZA_MCP_* variable. A usage error makes argparse
    exit with SystemExit: that is the exit code.

    The price feeds are not asked. A command that builds a server with limits stated in
    dollars starts a background price round; run for real, that round went to the public
    feeds from inside a unit test and its thread outlived the test. Here a round takes
    its real course against a transport that answers nothing."""
    kept = {key: value for key, value in os.environ.items() if not key.startswith("MAZA_MCP_")}
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, dict(kept, **(environment or {})), clear=True), \
            mock.patch.object(price, "_fetch_json", unreachable_feed), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(arguments))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def state_dir():
    return tempfile.mkdtemp(prefix="maza-mcp-limit-cli-")


def stored(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def bytes_of(path):
    with open(path, "rb") as handle:
        return handle.read()


class ShowTests(unittest.TestCase):
    def setUp(self):
        self.dir = state_dir()
        self.path = os.path.join(self.dir, limits.LIMITS_FILENAME)

    def test_it_shows_the_stored_pair_with_its_unit_and_when_it_was_changed(self):
        limits.write(self.path, "usd", "5", "20", now=1_790_000_000)
        code, out, err = run_cli(["limit", "--state-dir", self.dir])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("per payment $5.00", out)
        self.assertIn("per day $20.00", out)
        self.assertIn("USD", out)
        self.assertIn(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1_790_000_000)), out)

    def test_a_pair_in_coins_is_shown_in_coins(self):
        limits.write(self.path, "maza", "5", "20", now=1)
        code, out, err = run_cli(["limit", "--state-dir", self.dir])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("per payment 5.00 MAZA", out)
        self.assertIn("per day 20.00 MAZA", out)
        self.assertNotIn("$", out)

    def test_with_no_file_it_says_so_and_names_the_pair_the_server_started_with(self):
        code, out, err = run_cli(["limit", "--state-dir", self.dir])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("no limits file in %s" % self.dir, out)
        self.assertIn("MAZA_MCP_MAX_SEND_USD", out)
        self.assertIn("MAZA_MCP_MAX_SEND_MAZA", out)

    def test_the_state_dir_comes_from_the_option_or_from_the_environment(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        code, out, err = run_cli(["limit"], {"MAZA_MCP_STATE_DIR": self.dir})
        self.assertEqual(code, 0, err)
        self.assertIn("per payment $5.00", out)

    def test_without_a_state_dir_it_exits_two_and_says_how_to_give_one(self):
        code, out, err = run_cli(["limit"])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--state-dir", err)

    def test_a_file_that_cannot_be_trusted_is_reported_and_the_exit_code_is_one(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        os.chmod(self.path, 0o644)
        code, out, err = run_cli(["limit", "--state-dir", self.dir])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("cannot be trusted", err)
        self.assertIn("refuses sends", err)


class ChangeTests(unittest.TestCase):
    def setUp(self):
        self.dir = state_dir()
        self.path = os.path.join(self.dir, limits.LIMITS_FILENAME)

    def change(self, *arguments, **options):
        environment = options.pop("environment", None)
        assert not options, options
        return run_cli(["limit", "--state-dir", self.dir] + list(arguments), environment)

    def test_it_changes_both_amounts_and_says_what_changed_from_what(self):
        code, out, err = self.change("--send-usd", "5", "--daily-usd", "20", environment=USD_CAPS)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0],
                         "Spend limits changed: per payment $0.25 -> $5.00, per day $0.50 -> $20.00.")
        self.assertIn("no restart", out)
        pair = stored(self.path)
        self.assertEqual((pair["currency"], pair["max_send"], pair["max_daily"]), ("usd", "5.00000000", "20.00000000"))

    def test_with_no_pair_known_before_it_says_so(self):
        code, out, err = self.change("--send-usd", "5", "--daily-usd", "20")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0],
                         "Spend limits changed: per payment (none before) -> $5.00, per day (none before) -> $20.00.")

    def test_a_dollar_change_does_not_promise_a_pair_the_server_may_refuse(self):
        # The refusal (amount_below_one_satoshi) happens where a pair becomes caps, at the price in
        # force: this command holds no price, so it cannot know whether the pair it writes will be
        # applied. It must say it re-reads the pair, not that it applies it.
        code, out, err = self.change("--send-usd", "5", "--daily-usd", "20")
        self.assertEqual((code, err), (0, ""))
        note = out.splitlines()[-1]
        self.assertIn("re-reads them at its next payment", note)
        self.assertNotIn("applies them", note)
        self.assertIn("converts the pair when it next checks a payment", note)
        self.assertIn("amount_below_one_satoshi", note)
        self.assertIn("that payment is refused, not paid under the new pair", note)

    def test_a_coin_change_is_not_hedged_with_a_conversion_that_never_happens(self):
        code, out, err = self.change("--send-maza", "5", "--daily-maza", "20")
        self.assertEqual((code, err), (0, ""))
        note = out.splitlines()[-1]
        self.assertIn("re-reads them at its next payment", note)
        self.assertNotIn("converts", note)

    def test_one_amount_alone_keeps_the_other_as_it_was(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        code, out, err = self.change("--daily-usd", "30")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0],
                         "Spend limits changed: per payment $5.00 -> $5.00, per day $20.00 -> $30.00.")
        pair = stored(self.path)
        self.assertEqual((pair["max_send"], pair["max_daily"]), ("5.00000000", "30.00000000"))

    def test_one_amount_alone_with_no_file_takes_the_other_from_the_environment(self):
        code, out, err = self.change("--daily-usd", "30", environment=USD_CAPS)
        self.assertEqual((code, err), (0, ""))
        pair = stored(self.path)
        self.assertEqual((pair["max_send"], pair["max_daily"]), ("0.25000000", "30.00000000"))

    def test_one_amount_alone_with_no_pair_known_exits_two_and_writes_nothing(self):
        code, out, err = self.change("--daily-usd", "20")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("state both amounts", err)
        self.assertFalse(os.path.exists(self.path))

    def test_the_two_units_are_not_mixed(self):
        code, out, err = self.change("--send-usd", "5", "--daily-maza", "20")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("one unit", err)
        self.assertFalse(os.path.exists(self.path))

    def test_an_amount_the_grammar_refuses_leaves_the_file_as_it_was(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        before = bytes_of(self.path)
        for bad in ("1e3", "-1", "0", "abc", "1,5"):
            with self.subTest(value=bad):
                code, out, err = self.change("--send-usd", bad)
                self.assertEqual((code, out), (2, ""), bad)
                self.assertTrue(err.startswith("maza-mcp: --send-usd must be"), err)
                self.assertEqual(bytes_of(self.path), before)

    def test_an_amount_in_coins_the_grammar_refuses_names_the_option(self):
        code, out, err = self.change("--send-maza", "1e2", "--daily-maza", "20")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("maza-mcp: --send-maza must be"), err)
        self.assertFalse(os.path.exists(self.path))

    def test_a_day_below_the_payment_is_refused_and_nothing_is_written(self):
        code, out, err = self.change("--send-usd", "10", "--daily-usd", "5")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("day's limit must be at least the payment's limit", err)
        self.assertIn("--daily-usd", err)
        self.assertFalse(os.path.exists(self.path))

    def test_a_file_stated_in_the_other_unit_is_not_replaced_by_this_unit(self):
        limits.write(self.path, "maza", "5", "20", now=1)
        before = bytes_of(self.path)
        code, out, err = self.change("--send-usd", "5", "--daily-usd", "20")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("stated in MAZA", err)
        self.assertIn("--send-maza", err)
        self.assertEqual(bytes_of(self.path), before)

    def test_the_new_file_is_owner_only_and_says_when_it_was_changed(self):
        before = int(time.time())
        code, out, err = self.change("--send-maza", "5", "--daily-maza", "20")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        pair = stored(self.path)
        self.assertEqual((pair["currency"], pair["max_send"], pair["max_daily"]), ("maza", "5.00000000", "20.00000000"))
        self.assertLessEqual(before, pair["updated"])
        self.assertLessEqual(pair["updated"], int(time.time()))
        self.assertEqual(out.splitlines()[0],
                         "Spend limits changed: per payment (none before) -> 5.00 MAZA, per day (none before) -> 20.00 MAZA.")

    def test_one_amount_alone_is_not_enough_to_replace_a_file_that_cannot_be_trusted(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        os.chmod(self.path, 0o644)
        code, out, err = self.change("--send-usd", "7")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("state both amounts", err)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o644)

    def test_one_amount_alone_does_not_replace_a_file_that_cannot_be_trusted_however_the_other_is_known(self):
        # The environment states the other amount. What is in force is still not known - the file
        # cannot be trusted - so the file is replaced only by a change that says both amounts.
        limits.write(self.path, "usd", "5", "20", now=1)
        os.chmod(self.path, 0o644)
        code, out, err = self.change("--send-usd", "7", environment=USD_CAPS)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("state both amounts", err)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o644)

    def test_a_change_with_both_amounts_replaces_a_file_that_cannot_be_trusted(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        os.chmod(self.path, 0o644)
        code, out, err = self.change("--send-usd", "7", "--daily-usd", "21")
        self.assertEqual((code, err), (0, ""))
        pair = stored(self.path)
        self.assertEqual((pair["max_send"], pair["max_daily"]), ("7.00000000", "21.00000000"))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(out.splitlines()[0],
                         "Spend limits changed: per payment (none before) -> $7.00, per day (none before) -> $21.00.")

    def test_a_state_dir_that_cannot_hold_the_file_exits_two_and_names_the_reason(self):
        blocked = os.path.join(state_dir(), "not-a-directory")
        with open(blocked, "w", encoding="utf-8") as handle:
            handle.write("a file where the state dir should be")
        code, out, err = run_cli(["limit", "--state-dir", blocked, "--send-usd", "5", "--daily-usd", "20"],
                                 environment=USD_CAPS)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("could not be written", err)
        # the operator has to be told WHICH path could not be written: a bare errno does not say
        self.assertIn(blocked, err)

    def test_an_unknown_option_is_a_usage_error(self):
        code, out, err = self.change("--send", "5")
        self.assertEqual((code, out), (2, ""))
        self.assertFalse(os.path.exists(self.path))


class RunningServerTests(unittest.TestCase):
    def test_a_server_that_is_already_running_applies_the_new_pair_at_its_next_payment(self):
        # Stated behaviour, pinned by name: the change needs no restart. The server here was
        # started with a 1 MAZA limit and is not told about the change in any way.
        state = state_dir()
        config = Config(mode="demo", state_dir=state, allow_send=True, max_send_maza="1", max_daily_maza="2",
                        price_enabled=False, audit_enabled=False)
        tools = MazaTools(config)

        def preview(amount):
            # The key is required, as it is in send: the preview says whether send would go through.
            return tools.handle("preview_send", {"to_address": tools.backend.bob, "amount_maza": amount,
                                                 "idempotency_key": "limit-cli-0001"})

        # The preview answers; it does not raise: ok=true with allowed=false and the reason.
        refused = preview("3")["result"]
        self.assertEqual((refused["allowed"], refused["limits"]["within_per_tx_cap"]), (False, False))
        code, out, err = run_cli(["limit", "--state-dir", state, "--send-maza", "5", "--daily-maza", "20"])
        self.assertEqual((code, err), (0, ""))
        after = preview("3")
        self.assertTrue(after["result"]["allowed"], after)
        self.assertTrue(after["result"]["limits"]["within_per_tx_cap"])
        shown = tools.handle("get_status", {})["result"]["limits"]
        self.assertEqual((shown["max_send_maza"], shown["max_daily_maza"]), ("5.00000000", "20.00000000"))
        self.assertNotEqual(shown["limits_source"], "configured")


class CheckTests(unittest.TestCase):
    def test_check_fails_while_the_limits_in_force_cannot_be_applied(self):
        # Before: no such path. A server whose limits are stated in dollars refuses a file stated
        # in coins; it refuses every payment from then on, which is not a server that is OK.
        state = state_dir()
        limits.write(os.path.join(state, limits.LIMITS_FILENAME), "maza", "5", "20", now=1)
        environment = {"MAZA_MCP_MODE": "demo", "MAZA_MCP_STATE_DIR": state, "MAZA_MCP_ALLOW_SEND": "1", **USD_CAPS}
        code, out, err = run_cli(["check", "--quiet"], environment)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("DEGRADED mode=demo "), out)
        self.assertIn("error=limits_corrupt", out)
        self.assertTrue(any(line.startswith("warning: ") and "limits" in line for line in err.splitlines()), err)
        code, out, err = run_cli(["check"], environment)
        self.assertEqual(code, 1)

    def test_a_check_run_in_this_process_reaches_for_no_network_and_leaves_no_thread(self):
        # Before: the check started a price round on a background thread, and that round asked
        # the public feeds over HTTPS - from a unit test. The thread outlived the test. While it
        # read the environment for TLS, a later test rewrote it, and the two met inside libc: a
        # segmentation fault of the whole suite, once.
        state = state_dir()
        limits.write(os.path.join(state, limits.LIMITS_FILENAME), "maza", "5", "20", now=1)
        environment = {"MAZA_MCP_MODE": "demo", "MAZA_MCP_STATE_DIR": state,
                       "MAZA_MCP_ALLOW_SEND": "1", **USD_CAPS}
        before = set(threading.enumerate())
        with mock.patch(
                "socket.getaddrinfo", side_effect=OSError(6, "no name resolves in this test")) as resolve:
            code, out, err = run_cli(["check", "--quiet"], environment)
            for thread in set(threading.enumerate()) - before:
                thread.join(5)
        self.assertEqual((code, out.startswith("DEGRADED mode=demo ")), (1, True))
        self.assertTrue(any(line.startswith("warning: ") and "limits" in line for line in err.splitlines()), err)
        self.assertEqual(resolve.call_args_list, [])
        self.assertEqual([thread.name for thread in set(threading.enumerate()) - before if thread.is_alive()], [])


class RealProcessTests(unittest.TestCase):
    """The command line as a person runs it: a separate process, `python -m maza_mcp limit`.

    Everything else in this module calls ``cli.main`` in this process, which cannot prove the
    package's entry point (``__main__``), argument parsing, exit codes or file permissions work
    from a shell. These tests start the real command line and read what it left behind.
    """

    def run_process(self, arguments, environment=None):
        env = {key: value for key, value in os.environ.items() if not key.startswith("MAZA_MCP_")}
        env.update({"PYTHONPATH": ROOT, "PYTHONDONTWRITEBYTECODE": "1"})
        env.update(environment or {})
        return subprocess.run([sys.executable, "-B", "-m", "maza_mcp"] + list(arguments),
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)

    def test_the_real_command_line_writes_the_pair_and_exits_zero(self):
        directory = state_dir()
        path = os.path.join(directory, limits.LIMITS_FILENAME)
        done = self.run_process(["limit", "--state-dir", directory, "--send-usd", "5", "--daily-usd", "20"])
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("Spend limits changed", done.stdout)
        self.assertEqual(stored(path), {"version": 1, "currency": "usd", "max_send": "5.00000000",
                                        "max_daily": "20.00000000", "updated": stored(path)["updated"]})
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_the_real_command_line_shows_the_stored_pair(self):
        directory = state_dir()
        limits.write(os.path.join(directory, limits.LIMITS_FILENAME), "usd", "5", "20", now=1_790_000_000)
        done = self.run_process(["limit", "--state-dir", directory])
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("per payment $5.00", done.stdout)
        self.assertIn("per day $20.00", done.stdout)

    def test_the_real_command_line_refuses_a_day_below_the_payment_and_writes_nothing(self):
        directory = state_dir()
        done = self.run_process(["limit", "--state-dir", directory, "--send-usd", "20", "--daily-usd", "5"])
        self.assertEqual(done.returncode, 2)
        self.assertIn("at least the payment", done.stderr)
        self.assertEqual(os.listdir(directory), [])

    def test_the_real_command_line_without_a_state_dir_exits_two(self):
        done = self.run_process(["limit"])
        self.assertEqual(done.returncode, 2)
        self.assertIn("--state-dir", done.stderr)

    def test_the_real_command_line_takes_the_state_dir_from_the_environment(self):
        directory = state_dir()
        done = self.run_process(["limit", "--send-maza", "5", "--daily-maza", "20"],
                                environment={"MAZA_MCP_STATE_DIR": directory})
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(stored(os.path.join(directory, limits.LIMITS_FILENAME))["currency"], "maza")


if __name__ == "__main__":
    unittest.main()
