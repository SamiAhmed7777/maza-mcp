"""The spend policy on its own: the daily cap, the UTC-day boundary, what counts as spent,
and the ledger file both caps are read from.

In DailyCapTests every payment stays inside the per-transaction cap, so only
the day's total can stop it: check() raises on the FIRST rule a payment breaks,
and the per-transaction cap comes first, so a test that merely sends "too much"
proves the per-transaction cap and nothing about the daily cap.

The later classes cover the ledger file itself (what it refuses to trust), a
write that fails (nothing is sent), what check() requires of an amount, and
the life of a ledger entry.
"""

import datetime
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp.money import COIN, MAX_MONEY_SATS  # noqa: E402
from maza_mcp.policy import IDEMPOTENCY_TTL_S, PolicyError, SpendPolicy, request_fingerprint, utc_day  # noqa: E402

UTC = datetime.timezone.utc


class _Clock:
    def __init__(self, stamp):
        self.now = stamp

    def __call__(self):
        return self.now


NOON = datetime.datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC).timestamp()
JUST_BEFORE_MIDNIGHT = datetime.datetime(2026, 11, 28, 23, 59, 0, tzinfo=UTC).timestamp()


def _policy(state_dir, clock, per_tx, daily):
    policy = SpendPolicy(max_send_sats=int(per_tx * COIN), max_daily_sats=int(daily * COIN),
                         state_dir=state_dir, clock=clock)
    if policy.load_error or policy.write_error:
        raise AssertionError("fresh ledger is not clean: %r %r" % (policy.load_error, policy.write_error))
    return policy


def _caps(state_dir, clock, coins=10):
    """A policy with both caps at ``coins`` MAZA, over whatever ledger is in ``state_dir``:
    unlike _policy() it does not require the ledger to be clean."""
    return SpendPolicy(max_send_sats=int(coins * COIN), max_daily_sats=int(coins * COIN),
                       state_dir=state_dir, clock=clock)


def _refusal(action):
    try:
        action()
    except PolicyError as exc:
        return exc.code
    return None


def _refusal_message(action):
    try:
        action()
    except PolicyError as exc:
        return exc.code, exc.message
    return None, None


def _paid(policy, key, maza, outcome="sent", count=True):
    policy.reserve(key, "fp-" + key, "M-demo", int(maza * COIN))
    policy.settle(key, "tx-" + key, outcome, count)


class DailyCapTests(unittest.TestCase):
    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-policy-")
        self.clock = _Clock(NOON)

    def test_the_demo_shape_one_payment_of_a_one_payment_day(self):
        # 0.1 MAZA per transaction and per day: the first 0.1 is the whole day.
        policy = _policy(self.state_dir, self.clock, per_tx=0.1, daily=0.1)
        policy.check(int(0.1 * COIN))
        _paid(policy, "demo-0001", 0.1)
        self.assertEqual(_refusal(lambda: policy.check(int(0.1 * COIN))), "daily_cap_exceeded")
        self.assertEqual(_refusal(lambda: policy.check(1)), "daily_cap_exceeded")  # even one satoshi
        self.assertEqual(policy.spent_today(), (int(0.1 * COIN), 1))
        preview = policy.preview(int(0.1 * COIN))
        self.assertTrue(preview["within_per_tx_cap"])  # the amount itself is fine
        self.assertFalse(preview["within_daily_cap"])  # the day is over
        self.assertEqual(preview["remaining_today_maza"], "0.00000000")

    def test_each_payment_passes_until_the_day_is_full(self):
        policy = _policy(self.state_dir, self.clock, per_tx=1, daily=3)
        for index in (1, 2, 3):
            policy.check(COIN)
            _paid(policy, "k%d" % index, 1)
        self.assertEqual(policy.spent_today(), (3 * COIN, 3))
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "daily_cap_exceeded")

    def test_a_payment_exactly_up_to_what_is_left_passes(self):
        policy = _policy(self.state_dir, self.clock, per_tx=3, daily=3)  # per-tx cap wide enough not to interfere
        _paid(policy, "k1", 1)
        _paid(policy, "k2", 1)
        policy.check(COIN)  # the last 1 of 3
        self.assertEqual(_refusal(lambda: policy.check(COIN + 1)), "daily_cap_exceeded")

    def test_a_payment_refused_before_broadcast_is_not_charged(self):
        policy = _policy(self.state_dir, self.clock, per_tx=1, daily=2)
        policy.reserve("k1", "fp-k1", "M-demo", COIN)
        policy.settle("k1", None, "failed", False)  # the node refused: nothing left the wallet
        self.assertEqual(policy.spent_today(), (0, 0))
        policy.check(COIN)

    def test_an_outcome_nobody_knows_is_charged(self):
        # better to under-spend than to double-spend
        policy = _policy(self.state_dir, self.clock, per_tx=1, daily=2)
        _paid(policy, "k1", 1, outcome="unknown")
        self.assertEqual(policy.spent_today(), (COIN, 1))

    def test_the_cap_resets_at_midnight_utc(self):
        self.clock.now = JUST_BEFORE_MIDNIGHT
        policy = _policy(self.state_dir, self.clock, per_tx=1, daily=1)
        _paid(policy, "k1", 1)
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "daily_cap_exceeded")
        self.clock.now = JUST_BEFORE_MIDNIGHT + 120  # two minutes later it is the next UTC day
        self.assertEqual(policy.spent_today(), (0, 0))
        policy.check(COIN)

    def test_a_restart_keeps_what_was_spent_today(self):
        policy = _policy(self.state_dir, self.clock, per_tx=2, daily=2)  # the payment fits the per-tx cap
        _paid(policy, "k1", 2)
        restarted = _policy(self.state_dir, self.clock, per_tx=1, daily=2)  # same directory, new process
        self.assertEqual(restarted.spent_today(), (2 * COIN, 1))
        self.assertEqual(_refusal(lambda: restarted.check(COIN)), "daily_cap_exceeded")

    def test_over_the_per_transaction_cap_the_preview_tells_both_stories(self):
        policy = _policy(self.state_dir, self.clock, per_tx=1, daily=2)
        self.assertEqual(_refusal(lambda: policy.check(COIN + 1)), "cap_exceeded")  # first rule, as designed
        over_one = policy.preview(COIN + 1)
        self.assertFalse(over_one["within_per_tx_cap"])
        self.assertTrue(over_one["within_daily_cap"])  # the day could still afford it; the single payment cannot
        over_both = policy.preview(2 * COIN + 1)
        self.assertFalse(over_both["within_per_tx_cap"])
        self.assertFalse(over_both["within_daily_cap"])

    def test_nothing_may_be_sent_without_caps(self):
        policy = SpendPolicy(max_send_sats=0, max_daily_sats=0, state_dir=self.state_dir, clock=self.clock)
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "send_disabled")

    def test_an_unreadable_ledger_stops_all_sending(self):
        with open(os.path.join(self.state_dir, "state.json"), "w") as handle:
            handle.write("{not json")
        policy = SpendPolicy(max_send_sats=COIN, max_daily_sats=COIN, state_dir=self.state_dir, clock=self.clock)
        self.assertEqual(policy.load_error, "corrupt (not JSON)")
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "state_unreadable")


    def test_a_reservation_that_was_never_settled_still_counts_against_todays_cap(self):
        # the payment may have left the wallet and the ledger never recorded it: the day is charged
        # for it, so a lost write cannot make the cap look larger than it is
        policy = _policy(self.state_dir, self.clock, per_tx=0.1, daily=0.1)
        policy.reserve("demo-0001", "fp-demo-0001", "M-demo", int(0.1 * COIN))
        self.assertEqual(policy.spent_today(), (int(0.1 * COIN), 0))
        self.assertEqual(_refusal(lambda: policy.check(1)), "daily_cap_exceeded")

    def test_a_reservation_of_another_day_does_not_count_against_todays_cap(self):
        policy = _policy(self.state_dir, self.clock, per_tx=1, daily=1)
        self.clock.now = datetime.datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC).timestamp()
        policy.reserve("yesterday", "fp-yesterday", "M-demo", COIN)
        self.clock.now = datetime.datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC).timestamp()
        self.assertEqual(policy.spent_today(), (0, 0))
        policy.check(COIN)


class LedgerFileTests(unittest.TestCase):
    """What the policy refuses to trust. A ledger it cannot read whole and parse into the
    expected shape fails CLOSED: sends are refused and the caps are not guessed at."""

    LIMIT = 4 * 1024 * 1024  # the largest state file the policy will read

    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-policy-file-")
        self.clock = _Clock(NOON)
        self.path = os.path.join(self.state_dir, "state.json")

    def _write(self, text):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _refuses_to_send(self, policy):
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "state_unreadable")
        self.assertEqual(_refusal(lambda: policy.find_idempotent("k1", "fp")), "state_unreadable")
        self.assertFalse(policy.preview(COIN)["state_file_ok"])

    def test_a_state_file_larger_than_four_mebibytes_is_refused_without_being_parsed(self):
        # one step outside the bound: well-formed JSON, one byte too big to be read whole
        self._write("{" + " " * (self.LIMIT + 1) + "}")
        policy = _caps(self.state_dir, self.clock)
        self.assertEqual(policy.load_error, "state file larger than 4 MiB")
        self._refuses_to_send(policy)

    def test_a_state_file_of_exactly_four_mebibytes_is_read(self):
        # one step inside the bound
        head, tail = '{"days":{},"idempotency":{},"tokens":{},"version":1,"padding":"', '"}'
        self._write(head + "x" * (self.LIMIT - len(head) - len(tail)) + tail)
        self.assertEqual(os.path.getsize(self.path), self.LIMIT)
        policy = _caps(self.state_dir, self.clock)
        self.assertIsNone(policy.load_error)
        policy.check(COIN)

    def test_a_state_file_of_an_unexpected_shape_is_refused(self):
        shapes = {
            "an empty object": "{}",
            "a list": "[]",
            "another version": '{"version": 2, "days": {}, "idempotency": {}, "tokens": {}}',
            "days is not a mapping": '{"version": 1, "days": [], "idempotency": {}, "tokens": {}}',
            "idempotency is not a mapping": '{"version": 1, "days": {}, "idempotency": "none", "tokens": {}}',
            "tokens is not a mapping": '{"version": 1, "days": {}, "idempotency": {}, "tokens": []}',
        }
        for name, text in shapes.items():
            with self.subTest(name):
                self._write(text)
                policy = _caps(self.state_dir, self.clock)
                self.assertEqual(policy.load_error, "corrupt (unexpected shape)")
                self._refuses_to_send(policy)

    def test_a_state_file_from_before_tokens_existed_loads(self):
        # "tokens" was added after the first release: a file without it is the old shape, not damage
        old = {"version": 1, "idempotency": {}, "days": {"2026-11-28": {"sent_sats": 3 * COIN, "txs": 2}}}
        self._write(json.dumps(old))
        policy = _caps(self.state_dir, self.clock)
        self.assertIsNone(policy.load_error)
        self.assertEqual(policy.spent_today(), (3 * COIN, 2))
        policy.mark_token_used("digest-old", int(NOON))
        self.assertTrue(policy.token_used("digest-old"))
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["tokens"], {"digest-old": int(NOON)})


    def test_a_day_with_a_negative_total_is_refused(self):
        # a damaged ledger must not be able to raise what is left of the day's cap
        self._write('{"version": 1, "days": {"2026-11-28": {"sent_sats": -5000, "txs": 0}}, '
                    '"idempotency": {}, "tokens": {}}')
        policy = _caps(self.state_dir, self.clock)
        self.assertEqual(policy.load_error, "corrupt (a day's total is not a number)")
        self._refuses_to_send(policy)

    def test_a_day_with_a_total_that_is_not_a_number_is_refused(self):
        for name, total in (("a string", '"5000"'), ("a boolean", "true"), ("a float", "1.5"), ("null", "null")):
            with self.subTest(name):
                self._write('{"version": 1, "days": {"2026-11-28": {"sent_sats": %s, "txs": 0}}, '
                            '"idempotency": {}, "tokens": {}}' % total)
                policy = _caps(self.state_dir, self.clock)
                self.assertEqual(policy.load_error, "corrupt (a day's total is not a number)")
                self._refuses_to_send(policy)

    def test_a_day_with_a_total_that_is_not_a_number_raises_no_exception(self):
        # the refusal is a refusal, not a TypeError from int() on the way to it
        self._write('{"version": 1, "days": {"2026-11-28": {"sent_sats": "5000", "txs": 0}}, '
                    '"idempotency": {}, "tokens": {}}')
        policy = _caps(self.state_dir, self.clock)
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "state_unreadable")
        self.assertEqual(policy.spent_today(), (0, 0))

    def test_an_idempotency_entry_with_a_bad_amount_is_refused(self):
        for name, entry in (("a negative amount", '{"ts": 1, "amount_sats": -5, "result": "pending"}'),
                            ("an amount that is not a number", '{"ts": 1, "amount_sats": "5", "result": "pending"}'),
                            ("a stamp that is not a number", '{"ts": "1", "amount_sats": 5, "result": "pending"}'),
                            ("a result that is not a string", '{"ts": 1, "amount_sats": 5, "result": 7}')):
            with self.subTest(name):
                self._write('{"version": 1, "days": {}, "idempotency": {"k1": %s}, "tokens": {}}' % entry)
                policy = _caps(self.state_dir, self.clock)
                self.assertEqual(policy.load_error, "corrupt (an entry is not a number)")
                self._refuses_to_send(policy)


class LedgerWriteTests(unittest.TestCase):
    """A ledger that cannot be written refuses the send BEFORE anything leaves the wallet and
    says so. Nothing half-written is left behind."""

    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-policy-write-")
        self.clock = _Clock(NOON)
        self.path = os.path.join(self.state_dir, "state.json")

    def _blocked(self):
        os.makedirs(self.path)  # the state file's place is taken by a directory: every save fails for real
        return _caps(self.state_dir, self.clock)

    def test_a_ledger_that_cannot_be_written_refuses_the_send_with_nothing_sent(self):
        policy = self._blocked()
        self.assertEqual(policy.load_error, "unreadable (IsADirectoryError)")
        code, message = _refusal_message(lambda: policy.reserve("k1", "fp-k1", "M-demo", COIN))
        self.assertEqual(code, "state_unwritable")
        self.assertIn("nothing was sent", message)
        self.assertIn("unwritable (IsADirectoryError)", message)
        self.assertEqual(policy.write_error, "unwritable (IsADirectoryError)")
        self.assertFalse(policy.health()["persisted"])
        self.assertEqual(policy.health(), {"state_file": self.path,
                                           "load_error": "unreadable (IsADirectoryError)",
                                           "write_error": "unwritable (IsADirectoryError)",
                                           "persisted": False})
        self.assertEqual(sorted(os.listdir(self.state_dir)), ["state.json"])

    def test_a_token_that_cannot_be_recorded_refuses_the_send(self):
        policy = self._blocked()
        code, message = _refusal_message(lambda: policy.mark_token_used("digest", int(NOON)))
        self.assertEqual(code, "state_unwritable")
        self.assertIn("nothing was sent", message)

    def test_a_write_that_fails_halfway_leaves_no_temp_file_behind(self):
        policy = _caps(self.state_dir, self.clock)
        policy.reserve("k1", "fp-k1", "M-demo", COIN)  # a healthy ledger first
        with mock.patch("json.dump", side_effect=OSError("No space left on device")):
            code, _ = _refusal_message(lambda: policy.reserve("k2", "fp-k2", "M-demo", COIN))
        self.assertEqual(code, "state_unwritable")
        self.assertEqual(policy.write_error, "unwritable (OSError)")
        self.assertEqual(os.listdir(self.state_dir), ["state.json"])

    def test_sends_resume_by_themselves_once_the_ledger_is_writable_again(self):
        policy = self._blocked()
        self.assertEqual(_refusal(lambda: policy.reserve("k1", "fp-k1", "M-demo", COIN)), "state_unwritable")
        os.rmdir(self.path)
        code = _refusal(lambda: policy.reserve("k2", "fp-k2", "M-demo", COIN))
        self.assertIsNone(code, "a ledger that is writable again still refuses: %s" % code)
        self.assertIsNone(policy.write_error)
        self.assertTrue(policy.health()["persisted"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_the_state_directory_is_created_for_its_owner_only(self):
        fresh = os.path.join(self.state_dir, "wallet-host", "state")  # does not exist yet
        policy = _caps(fresh, self.clock)
        self.assertIsNone(policy.load_error)
        policy.reserve("k1", "fp-k1", "M-demo", COIN)
        self.assertTrue(os.path.isdir(fresh), "the state directory was not created")
        self.assertEqual(stat.S_IMODE(os.stat(fresh).st_mode), 0o700)
        path = os.path.join(fresh, "state.json")
        self.assertTrue(os.path.exists(path), "the reservation was not written")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_a_ledger_unreadable_at_start_stays_refused_until_the_server_restarts(self):
        # The running policy never re-reads a ledger it could not load, even once the file is
        # fixed; a restart loads it. The refusal tells the operator so.
        policy = self._blocked()
        code, message = _refusal_message(lambda: policy.check(COIN))
        self.assertEqual(code, "state_unreadable")
        self.assertIn("restarted", message)
        os.rmdir(self.path)
        self.assertEqual(_refusal(lambda: policy.check(COIN)), "state_unreadable")
        _caps(self.state_dir, self.clock).check(COIN)


    def test_a_settlement_that_cannot_be_written_refuses_the_next_send(self):
        # the charge is in memory and gone from the file: the cap cannot be trusted, so sends stop
        policy = _caps(self.state_dir, self.clock)
        policy.reserve("k1", "fp-k1", "M-demo", COIN)
        with mock.patch("json.dump", side_effect=OSError("No space left on device")):
            policy.settle("k1", "tx-k1", "sent", count=True)
            self.assertEqual(policy.write_error, "unwritable (OSError)")
            # while the ledger cannot be written the cap cannot be trusted: sends stop
            code, message = _refusal_message(lambda: policy.check(COIN))
            self.assertEqual(code, "state_unwritable")
            self.assertIn("sends stay refused", message)
        # once the ledger takes writes again the charge is written and the send goes through
        policy.check(COIN)  # the retry writes the charge and clears the error
        self.assertIsNone(policy.write_error)

    def test_a_settlement_that_cannot_be_written_is_still_remembered_after_a_restart(self):
        # the charge the file did not take is charged to the day by the reservation that is in it
        policy = _caps(self.state_dir, self.clock)
        policy.reserve("k1", "fp-k1", "M-demo", COIN)
        with mock.patch("json.dump", side_effect=OSError("No space left on device")):
            policy.settle("k1", "tx-k1", "sent", count=True)
        restarted = _caps(self.state_dir, self.clock, coins=1)
        self.assertIsNone(restarted.load_error)
        self.assertEqual(restarted.spent_today(), (COIN, 0))
        self.assertEqual(_refusal(lambda: restarted.check(COIN)), "daily_cap_exceeded")


class AmountTests(unittest.TestCase):
    """check() reads its own argument before it consults the caps, whatever the callers validate."""

    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-policy-amount-")
        self.clock = _Clock(NOON)

    def test_an_amount_that_is_not_a_positive_integer_is_refused(self):
        policy = _caps(self.state_dir, self.clock)
        for bad in (True, 1.5, 0, -1, "1", None):
            with self.subTest(repr=bad):
                code, message = _refusal_message(lambda bad=bad: policy.check(bad))
                self.assertEqual(code, "invalid_amount")
                self.assertIn("positive integer number of satoshis", message)

    def test_more_than_the_money_supply_is_refused_before_any_cap_is_consulted(self):
        policy = _caps(self.state_dir, self.clock)  # a cap of 10 MAZA
        code, message = _refusal_message(lambda: policy.check(MAX_MONEY_SATS + 1))  # one step outside
        self.assertEqual(code, "invalid_amount")
        self.assertIn("exceeds the maximum money supply", message)
        # one step inside: a valid amount, which the 10 MAZA cap then refuses by its own rule
        self.assertEqual(_refusal(lambda: policy.check(MAX_MONEY_SATS)), "cap_exceeded")

    def test_an_unreadable_ledger_is_reported_before_a_bad_amount(self):
        with open(os.path.join(self.state_dir, "state.json"), "w") as handle:
            handle.write("{not json")
        policy = _caps(self.state_dir, self.clock)
        self.assertEqual(_refusal(lambda: policy.check(0)), "state_unreadable")


class LedgerEntryTests(unittest.TestCase):
    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-policy-entry-")
        self.clock = _Clock(NOON)
        self.path = os.path.join(self.state_dir, "state.json")

    def _stored(self):
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_settling_a_key_that_was_never_reserved_charges_the_amount_given(self):
        policy = _caps(self.state_dir, self.clock)
        policy.settle("walk-in", "tx-walk-in", "sent", True, sats=2 * COIN)
        self.assertEqual(policy.spent_today(), (2 * COIN, 1))
        self.assertEqual((policy.find_idempotent("walk-in", None) or {}).get("txid"), "tx-walk-in")

    def test_a_key_reused_for_a_different_payment_is_a_conflict_never_a_replay(self):
        policy = _caps(self.state_dir, self.clock)
        policy.reserve("k1", "fp-lunch", "M-demo", COIN)
        policy.settle("k1", "tx-k1", "sent", True)
        try:
            replay = policy.find_idempotent("k1", "fp-lunch")  # the same payment replays
        except PolicyError as exc:  # a refusal here is a wrong answer, reported as one
            replay = {"unexpected refusal": exc.code}
        self.assertEqual((replay or {}).get("txid"), "tx-k1")
        code, message = _refusal_message(lambda: policy.find_idempotent("k1", "fp-rent"))
        self.assertEqual(code, "idempotency_conflict")
        self.assertIn("different payment", message)

    def test_a_key_expires_one_step_past_its_ttl_and_its_record_is_deleted(self):
        policy = _caps(self.state_dir, self.clock)
        policy.reserve("k-old", "fp", "M-demo", COIN)
        # the reservation is on disk, as pending, before the wallet is touched
        self.assertTrue(os.path.exists(self.path), "the reservation was not written")
        self.assertEqual(self._stored()["idempotency"].get("k-old", {}).get("result"), "pending")
        policy.settle("k-old", "tx-old", "sent", True)
        self.clock.now = NOON + IDEMPOTENCY_TTL_S  # one step inside: still answered from the record
        self.assertEqual((policy.find_idempotent("k-old", "fp") or {}).get("txid"), "tx-old")
        self.clock.now = NOON + IDEMPOTENCY_TTL_S + 1  # one step outside
        self.assertIsNone(policy.find_idempotent("k-old", "fp"))
        self.assertEqual(self._stored()["idempotency"], {})
        restarted = _caps(self.state_dir, self.clock)
        self.assertIsNone(restarted.find_idempotent("k-old", "fp"))

    def test_a_restart_remembers_the_tokens_marked_used(self):
        policy = _caps(self.state_dir, self.clock)
        policy.mark_token_used("digest", int(NOON))
        restarted = _caps(self.state_dir, self.clock)
        self.assertTrue(restarted.token_used("digest"))
        self.assertFalse(restarted.token_used("another-digest"))

    def test_a_key_is_bound_to_the_destination_the_amount_and_the_note(self):
        base = request_fingerprint("M-destination", COIN, None)
        self.assertEqual(base, request_fingerprint("M-destination", COIN, ""))  # no note and an empty note are alike
        self.assertNotEqual(base, request_fingerprint("M-elsewhere", COIN, None))
        self.assertNotEqual(base, request_fingerprint("M-destination", 2 * COIN, None))
        self.assertNotEqual(base, request_fingerprint("M-destination", COIN, "for lunch"))

    def test_the_ledgers_day_is_the_utc_calendar_day(self):
        self.assertEqual(utc_day(0), "1970-01-01")  # the epoch is the first minute of a UTC day
        self.assertEqual(utc_day(JUST_BEFORE_MIDNIGHT), "2026-11-28")
        self.assertEqual(utc_day(JUST_BEFORE_MIDNIGHT + 120), "2026-11-29")

    def test_a_damaged_token_stamp_is_dropped_at_the_next_prune(self):
        state = {"version": 1, "days": {}, "idempotency": {},
                 "tokens": {"damaged": "yesterday", "expired": int(NOON) - 3601, "fresh": int(NOON) - 5}}
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        policy = _caps(self.state_dir, self.clock)
        policy.mark_token_used("new", int(NOON))
        self.assertEqual(self._stored()["tokens"], {"fresh": int(NOON) - 5, "new": int(NOON)})
        self.assertFalse(policy.token_used("damaged"))
        self.assertTrue(policy.token_used("fresh"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
