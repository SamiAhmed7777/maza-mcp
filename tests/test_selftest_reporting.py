"""How the self-test reports: what it prints, what it returns, and what a check says when one of
its own expectations fails.

``tests/test_selftest.py`` proves the shipped self-test passes and names a failing check. This
module covers the rest of its reporting: the ``--verbose`` lines (one per check that passed, a
traceback per check that failed), the four ways the helpers ``_raises``, ``_expect_ok`` and
``_expect_error`` turn a wrong answer into a failure, and what an interrupt does.

Each check list here is a stand-in of three functions; the real checks are not run.
"""

import contextlib
import io
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import selftest  # noqa: E402
from maza_mcp.money import to_sats  # noqa: E402

LIMIT_MESSAGE = "This server's limit is 0.25000000 USD (100.00 MAZA at 0.0025 USD per MAZA)."
LIMIT_ERROR = {"code": "cap_exceeded", "message": LIMIT_MESSAGE}
LEDGER_MESSAGE = "The spend ledger could not be read (limits_corrupt)."
LEDGER_ERROR = {"code": "state_unreadable", "message": LEDGER_MESSAGE}


def raising(error):
    def call():
        raise error
    return call


def broken():
    raise AssertionError("cap above the money supply: expected a refusal")


class ReportingTests(unittest.TestCase):
    """The three ways a check can end, run through ``run()`` with its real printing."""

    CHECKS = [("money", lambda: None), ("uri", broken), ("protocol", lambda: None)]
    FAILURES = ["uri: AssertionError: cap above the money supply: expected a refusal"]

    def run_checks(self, checks, verbose):
        saved = list(selftest.CHECKS)
        out, err = io.StringIO(), io.StringIO()
        try:
            selftest.CHECKS[:] = checks
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                failures = selftest.run(verbose=verbose)
        finally:
            selftest.CHECKS[:] = saved
        return failures, out.getvalue(), err.getvalue()

    def test_verbose_names_each_check_that_passed_and_shows_each_failure(self):
        failures, out, err = self.run_checks(self.CHECKS, verbose=True)
        self.assertEqual(failures, self.FAILURES)
        self.assertEqual(out, "ok   money\nok   protocol\n")
        self.assertTrue(err.startswith("Traceback (most recent call last):\n"), err)
        last_line = err.rstrip("\n").rsplit("\n", 1)[-1]
        self.assertEqual(last_line, "AssertionError: cap above the money supply: expected a refusal")
        # the traceback shows the line that raised
        self.assertIn('raise AssertionError("cap above the money supply: expected a refusal")', err)

    def test_quiet_prints_nothing_and_returns_the_same_failures(self):
        self.assertEqual(self.run_checks(self.CHECKS, verbose=False), (self.FAILURES, "", ""))

    def test_an_interrupt_stops_the_run_instead_of_being_reported_as_a_failed_check(self):
        ran = []
        saved = list(selftest.CHECKS)
        try:
            for stop in (KeyboardInterrupt, SystemExit):
                with self.subTest(stop.__name__):
                    selftest.CHECKS[:] = [("first", raising(stop())), ("second", lambda: ran.append(True))]
                    with self.assertRaises(stop):
                        selftest.run()
        finally:
            selftest.CHECKS[:] = saved
        self.assertEqual(ran, [])  # the second check did not run


class HelperTests(unittest.TestCase):
    """The helpers a check states its expectations with. Their words are what an operator reads
    under ``FAIL:`` when a check fails, so each is pinned as written."""

    def test_raises_returns_the_code_of_the_error_it_was_asked_to_expect(self):
        class Coded(Exception):
            code = "node_unreachable"

        class Reasoned(Exception):
            reason = "indexer_unreachable"

        self.assertEqual(selftest._raises(Coded, raising(Coded("silent"))), "node_unreachable")
        self.assertEqual(selftest._raises(Reasoned, raising(Reasoned("no answer"))), "indexer_unreachable")
        self.assertEqual(selftest._raises(ValueError, raising(ValueError("bad number"))), "bad number")

    def test_raises_fails_the_check_when_nothing_was_raised(self):
        with self.assertRaises(AssertionError) as failed:
            selftest._raises(ValueError, to_sats, "12")
        self.assertEqual(str(failed.exception), "ValueError was not raised")

    def test_an_error_of_another_type_is_not_mistaken_for_the_expected_one(self):
        with self.assertRaises(TypeError):
            selftest._raises(ValueError, raising(TypeError("wrong type")))

    def test_expect_ok_fails_naming_what_failed_and_what_it_said(self):
        with self.assertRaises(AssertionError) as failed:
            selftest._expect_ok({"ok": False, "error": LIMIT_ERROR}, "a $0.50 payment")
        self.assertEqual(str(failed.exception), "a $0.50 payment failed: %s" % LIMIT_ERROR)
        self.assertIsNone(selftest._expect_ok({"ok": True}, "anything"))

    def test_expect_error_fails_when_the_call_was_not_refused(self):
        with self.assertRaises(AssertionError) as failed:
            selftest._expect_error({"ok": True}, "cap_exceeded", "a $0.50 payment")
        self.assertEqual(str(failed.exception), "a $0.50 payment should have been refused (cap_exceeded)")

    def test_expect_error_fails_naming_the_code_it_got(self):
        with self.assertRaises(AssertionError) as failed:
            selftest._expect_error({"ok": False, "error": LEDGER_ERROR}, "cap_exceeded", "a $0.50 payment")
        self.assertEqual(str(failed.exception),
                         "a $0.50 payment: expected cap_exceeded, got state_unreadable (%s)" % LEDGER_MESSAGE)
        self.assertIsNone(selftest._expect_error({"ok": False, "error": LEDGER_ERROR}, "state_unreadable", "anything"))

    def test_a_check_that_fails_through_a_helper_is_reported_with_the_helper_s_words(self):
        def expecting_a_refusal():
            selftest._expect_error({"ok": True}, "cap_exceeded", "a $0.50 payment")

        saved = list(selftest.CHECKS)
        try:
            selftest.CHECKS[:] = [("dollar limits", expecting_a_refusal)]
            failures = selftest.run()
        finally:
            selftest.CHECKS[:] = saved
        expected = "dollar limits: AssertionError: a $0.50 payment should have been refused (cap_exceeded)"
        self.assertEqual(failures, [expected])


class OptimisedInterpreterTests(unittest.TestCase):
    """``python -O`` removes every ``assert`` from the bytecode. The self-test ships with the package
    and is the operator's proof that the rules guarding money hold, so under such an interpreter it
    must never report success: it says why and fails. Its checks must also still be there to fail,
    which is what the second test proves on a check whose answer is deliberately wrong."""

    @staticmethod
    def run_python(*arguments):
        """The interpreter this suite runs on, with no bytecode written and no extra package."""
        return subprocess.run([sys.executable] + list(arguments), cwd=ROOT,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                              capture_output=True, text=True, timeout=300)

    def test_under_optimised_python_the_command_refuses_to_report_success(self):
        done = self.run_python("-O", "-B", "-m", "maza_mcp", "selftest")
        self.assertNotIn("all checks passed", done.stdout)
        self.assertEqual(done.returncode, 1, (done.stdout, done.stderr))
        self.assertIn("assertions are disabled", done.stderr)
        self.assertIn("refuses to report success", done.stderr)

    def test_a_check_still_fails_under_optimised_python(self):
        done = self.run_python("-O", "-B", "-c", (
            "from maza_mcp import selftest\n"
            "selftest.MAX_MONEY_SATS = 1  # a supply cap the money module disagrees with\n"
            "try:\n"
            "    selftest.check_money()\n"
            "except AssertionError as exc:\n"
            "    print('FAILED AS IT MUST:', exc)\n"
            "else:\n"
            "    print('NO CHECK RAN')\n"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("FAILED AS IT MUST:", done.stdout)
        self.assertNotIn("NO CHECK RAN", done.stdout)


if __name__ == "__main__":
    unittest.main()
