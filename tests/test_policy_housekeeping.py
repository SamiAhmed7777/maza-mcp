"""What the ledger does around a reservation that no payment test had reached.

* A SETTLED key expires: one whose 24 hours have passed is forgotten by the
  NEXT reservation (``reserve`` calls ``_prune_locked``) and by the next
  lookup, so a retry with such a key is a new payment - which is what "Keys
  expire after 24 h" (the module's own words) promises. A PENDING record is
  not settled, so it never expires: a payment that was reserved and whose
  settlement was lost may have left the wallet, and forgetting the key would
  let a retry pay a second time. It is reconciled by ``settle`` (or refused,
  which is what the tools answer for it), never silently dropped.
* When a write fails and its own cleanup fails too, the operator is told the
  first cause and nothing escapes the ledger as a raw error.
* A reservation that could not be written is forgotten again. Nothing was
  sent, so the key must not stay in the ledger's memory as a ``pending``
  attempt: ``tools.py`` answers a pending entry as ``unknown_outcome`` and
  sends the agent looking for a payment that never existed.
* The ledger's file is flushed to the disk and renamed into place, and the
  DIRECTORY the rename changed is flushed after it: a rename the disk has not
  been told about can be forgotten by a crash, which would lose the
  reservation the process reported as written. A directory flush that fails
  is a write that failed - the same refusal, nothing sent, sends refused until
  a write succeeds.

The clock is the test's, so a day passes in one step and no test waits.
"""

import errno
import datetime
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from maza_mcp import addresses  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402
from maza_mcp.policy import (IDEMPOTENCY_TTL_S, STATE_FILENAME, PolicyError, SpendPolicy,  # noqa: E402
                             request_fingerprint)
from limit_harness import payment  # noqa: E402
from tool_harness import capped, verdict  # noqa: E402

START = 1_700_000_000
PAYEE = addresses.demo_address("alice", "main")
NO_SPACE = OSError(errno.ENOSPC, "No space left on device")
FAILED = "failed:node_unreachable_before_send"  # how tools.py records a definite failure


def pending_entry(policy, key):
    """The ledger's entry for ``key``, failing by assertion (never by TypeError) when it was forgotten."""
    entry = policy.find_idempotent(key, "fingerprint-of-" + key)
    if entry is None:
        raise AssertionError("the ledger forgot the pending key %r" % key)
    return entry


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-mcp-policy-housekeeping-")
        self.now = [START]
        self.policy = SpendPolicy(max_send_sats=COIN, max_daily_sats=10 * COIN, state_dir=self.dir,
                                  clock=lambda: self.now[0])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def reserve(self, key):
        self.policy.reserve(key, "fingerprint-of-" + key, PAYEE, COIN)

    def stored_keys(self):
        with open(os.path.join(self.dir, STATE_FILENAME), encoding="utf-8") as handle:
            return sorted(json.load(handle)["idempotency"])


class PruningOnReserveTests(LedgerCase):
    def test_a_reservation_does_not_forget_a_pending_key_whose_day_has_passed(self):
        # A reservation whose settlement was lost may have paid: after its TTL it is still there,
        # and a retry with its key is answered from it rather than paying a second time.
        self.reserve("order-1")
        self.assertEqual(self.stored_keys(), ["order-1"])
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.reserve("order-2")
        self.assertEqual(sorted(self.policy._state["idempotency"]), ["order-1", "order-2"])
        self.assertEqual(self.stored_keys(), ["order-1", "order-2"])
        entry = self.policy.find_idempotent("order-1", "fingerprint-of-order-1")
        self.assertEqual(entry["result"], "pending")

    def test_a_pending_key_is_kept_by_a_reservation_however_old_it_is(self):
        self.reserve("order-1")
        self.now[0] = START + 3600
        self.reserve("order-2")
        self.now[0] = START + IDEMPOTENCY_TTL_S  # exactly 24 h after order-1
        self.reserve("order-3")
        self.assertEqual(self.stored_keys(), ["order-1", "order-2", "order-3"])
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], "pending")
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.reserve("order-4")
        # one step past the TTL changes nothing for a pending record: only a settled one expires
        self.assertEqual(self.stored_keys(), ["order-1", "order-2", "order-3", "order-4"])

    def test_a_settled_key_is_still_forgotten_after_its_ttl(self):
        # the TTL the module promises still applies to a key whose outcome is known
        self.reserve("order-1")
        self.policy.settle("order-1", "tx-order-1", "sent", count=True)
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.assertIsNone(self.policy.find_idempotent("order-1", "fingerprint-of-order-1"))
        self.assertEqual(self.stored_keys(), [])


class PendingReconciliationTests(LedgerCase):
    """A record that is pending is never silently forgotten: it is reconciled or it refuses."""

    def test_a_pending_record_survives_its_ttl_and_a_restart(self):
        self.reserve("order-1")
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], "pending")
        self.assertEqual(self.stored_keys(), ["order-1"])
        restarted = SpendPolicy(max_send_sats=COIN, max_daily_sats=10 * COIN, state_dir=self.dir,
                                clock=lambda: self.now[0])
        self.assertIsNone(restarted.load_error)
        self.assertEqual(pending_entry(restarted, "order-1")["result"], "pending")
        self.assertEqual(self.stored_keys(), ["order-1"])

    def test_a_pending_record_crossing_the_utc_day_boundary_is_still_pending(self):
        # reserved at 23:59, read at 00:01 the next day and again a day later: never forgotten, and
        # charged to the day it was made in rather than to a day that had no part in it
        late = datetime.datetime(2026, 11, 28, 23, 59, 0, tzinfo=datetime.timezone.utc).timestamp()
        self.now[0] = late
        self.reserve("order-1")
        self.now[0] = late + 120
        self.assertEqual(self.policy.spent_today(), (0, 0))
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], "pending")
        self.now[0] = late + IDEMPOTENCY_TTL_S + 1
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], "pending")
        self.assertEqual(self.stored_keys(), ["order-1"])

    def test_a_reservation_cannot_overwrite_a_pending_record(self):
        # the same key again is an attempt whose outcome nobody knows, never a second payment
        self.reserve("order-1")
        with self.assertRaises(PolicyError) as refused:
            self.reserve("order-1")
        self.assertEqual(refused.exception.code, "unknown_outcome")
        self.assertEqual(self.stored_keys(), ["order-1"])
        self.assertEqual(self.policy._state["idempotency"]["order-1"]["result"], "pending")

    def test_settling_reconciles_the_pending_record(self):
        self.reserve("order-1")
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.policy.settle("order-1", "tx-order-1", "sent", count=True)
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], "sent")
        self.assertEqual(self.policy.spent_today(), (COIN, 1))


class AtomicAdmissionTests(LedgerCase):
    """The cap check and the reservation are one step: a caller that passed check() cannot reserve
    past the cap afterwards, and concurrent callers are admitted one at a time."""

    def policy_for(self, per_tx, daily):
        return SpendPolicy(max_send_sats=per_tx, max_daily_sats=daily, state_dir=self.dir,
                           clock=lambda: self.now[0])

    def test_a_second_payment_cannot_pass_the_cap_after_the_first_was_admitted(self):
        # Two callers both pass check() (the race: each reads the day before either reserves), and
        # then the first reserves. The second must be refused at admission, not after the money left.
        policy = self.policy_for(6 * COIN, 10 * COIN)
        policy.check(6 * COIN)
        policy.check(6 * COIN)
        policy.reserve("k1", "fp-k1", PAYEE, 6 * COIN)
        with self.assertRaises(PolicyError) as refused:
            policy.reserve("k2", "fp-k2", PAYEE, 6 * COIN)
        self.assertEqual(refused.exception.code, "daily_cap_exceeded")
        self.assertEqual(policy.spent_today(), (6 * COIN, 0))
        self.assertEqual(sorted(policy._state["idempotency"]), ["k1"])
        self.assertEqual(self.stored_keys(), ["k1"])

    def test_the_per_transaction_cap_is_part_of_the_admission(self):
        policy = self.policy_for(COIN, 10 * COIN)
        with self.assertRaises(PolicyError) as refused:
            policy.reserve("k1", "fp-k1", PAYEE, COIN + 1)
        self.assertEqual(refused.exception.code, "cap_exceeded")
        self.assertEqual(self.policy_keys(policy), [])
        self.assertEqual(os.listdir(self.dir), [])  # nothing was written either

    @staticmethod
    def policy_keys(policy):
        return sorted(policy._state["idempotency"])

    def test_concurrent_reservations_admit_exactly_one(self):
        policy = self.policy_for(6 * COIN, 10 * COIN)
        barrier = threading.Barrier(8)
        admitted, refused = [], []

        def attempt(index):
            barrier.wait()
            try:
                policy.reserve("k%d" % index, "fp%d" % index, PAYEE, 6 * COIN)
                admitted.append(index)
            except PolicyError as exc:
                refused.append(exc.code)

        threads = [threading.Thread(target=attempt, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(len(admitted), 1, "admitted %r of 8 concurrent reservations" % (sorted(admitted),))
        self.assertEqual(sorted(refused), ["daily_cap_exceeded"] * 7)
        self.assertEqual(policy.spent_today(), (6 * COIN, 0))
        self.assertEqual(len(policy._state["idempotency"]), 1)



class FailedCleanupTests(LedgerCase):
    def test_a_write_whose_cleanup_fails_too_is_reported_by_its_first_cause(self):
        self.assertEqual(os.listdir(self.dir), [])
        blocked = PermissionError(errno.EPERM, "Operation not permitted")
        with mock.patch("os.replace", side_effect=blocked), \
                mock.patch("os.unlink", side_effect=OSError(errno.EBUSY, "Device or resource busy")):
            with self.assertRaises(PolicyError) as refused:
                self.reserve("order-1")
        self.assertEqual(refused.exception.code, "state_unwritable")
        self.assertEqual(refused.exception.message,
                         "The spend ledger could not be written (unwritable (PermissionError)); nothing was "
                         "sent. Sends stay refused until the state directory is writable again.")
        self.assertEqual(self.policy.health()["write_error"], "unwritable (PermissionError)")
        left = os.listdir(self.dir)
        # the cleanup could not remove what the write had made: that one file is left behind, named as such
        self.assertEqual((len(left), left[0].startswith(".state-")), (1, True))

    def test_the_ledger_is_writable_again_once_the_fault_is_gone(self):
        with mock.patch("os.replace", side_effect=PermissionError(errno.EPERM, "Operation not permitted")):
            with self.assertRaises(PolicyError):
                self.reserve("order-1")
        self.assertIsNotNone(self.policy.health()["write_error"])
        self.reserve("order-2")
        self.assertIsNone(self.policy.health()["write_error"])
        self.assertEqual(self.stored_keys(), ["order-2"])


class DirectoryFlushTests(LedgerCase):
    """The rename that publishes the ledger is a change to the DIRECTORY, not to a file.

    A file flushed to the disk and renamed into place is not durable until the directory the
    rename changed is flushed too: a crash between the rename and that flush can leave the old
    name, or no name, where the new one was, and the reservation the process reported as written
    is gone. So a write is complete only when both flushes succeed, and a directory flush that
    fails is refused exactly like a write that failed: nothing sent, the key not remembered as an
    attempt of unknown outcome, and sends refused until a write succeeds again.
    """

    def test_the_rename_is_flushed_to_the_state_directory_as_well_as_to_the_file(self):
        flushed = []
        real = os.fsync

        def watching(descriptor):
            flushed.append("directory" if stat.S_ISDIR(os.fstat(descriptor).st_mode) else "file")
            return real(descriptor)

        with mock.patch("os.fsync", side_effect=watching):
            self.reserve("order-1")
        self.assertEqual(flushed, ["file", "directory"],
                         "the file is flushed before the rename and the directory after it, got %r" % (flushed,))

    def test_a_directory_flush_that_fails_is_a_write_that_failed(self):
        blocked = OSError(errno.EIO, "Input/output error")
        real = os.fsync

        def failing_on_the_directory(descriptor):
            if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise blocked
            return real(descriptor)

        with mock.patch("os.fsync", side_effect=failing_on_the_directory):
            with self.assertRaises(PolicyError) as refused:
                self.reserve("order-1")
            self.assertEqual(refused.exception.code, "state_unwritable")
            self.assertEqual(refused.exception.message,
                             "The spend ledger could not be written (unwritable (OSError)); nothing was sent. "
                             "Sends stay refused until the state directory is writable again.")
            self.assertEqual(self.policy.health()["write_error"], "unwritable (OSError)")
            # nothing was sent, so the key must not read later as an attempt whose outcome is unknown
            self.assertIsNone(self.policy.find_idempotent("order-1", "fingerprint-of-order-1"))
            # check() tries one write before it refuses; that write meets the same failing flush
            with self.assertRaises(PolicyError) as again:
                self.policy.check(COIN)
            self.assertEqual(again.exception.code, "state_unwritable")
        # the disk takes the flush again: the next write clears the refusal by itself
        self.reserve("order-2")
        self.assertIsNone(self.policy.health()["write_error"])
        self.assertEqual(self.stored_keys(), ["order-2"])


class ForgottenReservationTests(LedgerCase):
    def test_a_reservation_that_could_not_be_written_is_not_remembered(self):
        with mock.patch("os.replace", side_effect=NO_SPACE):
            with self.assertRaises(PolicyError):
                self.reserve("order-1")
        self.assertIsNone(self.policy.find_idempotent("order-1", "fingerprint-of-order-1"))
        self.assertEqual(self.policy._state["idempotency"], {})

    def test_the_reservations_already_in_the_ledger_survive_a_later_one_that_cannot_be_written(self):
        self.reserve("order-1")
        with mock.patch("os.replace", side_effect=NO_SPACE):
            with self.assertRaises(PolicyError):
                self.reserve("order-2")
        self.assertEqual(self.stored_keys(), ["order-1"])
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], "pending")

    def test_an_older_definite_failure_of_the_same_key_still_lets_it_be_retried(self):
        self.reserve("order-1")
        self.policy.settle("order-1", None, FAILED, 0)
        with mock.patch("os.replace", side_effect=NO_SPACE):
            with self.assertRaises(PolicyError):
                self.reserve("order-1")
        self.assertEqual(pending_entry(self.policy, "order-1")["result"], FAILED)


class RetryThroughTheToolsTests(unittest.TestCase):
    """The same case as the agent meets it: a payment, a ledger that cannot be written, and the
    same key again once it can."""

    def test_the_same_key_pays_once_the_ledger_takes_writes_again(self):
        tools = capped()
        bob = tools.backend.bob
        key = "order-0001"  # the tool layer takes keys of 8 characters or more
        before = tools.backend.received(bob, 0)
        with mock.patch("os.replace", side_effect=NO_SPACE):
            self.assertEqual(verdict(payment(tools, "1", key))[:2], (False, "state_unwritable"))
        self.assertEqual(tools.backend.received(bob, 0), before)
        again = payment(tools, "1", key)
        self.assertEqual(verdict(again)[:2], (True, None), again)
        self.assertEqual(tools.backend.received(bob, 0), before + COIN)
        # the key now does what an idempotency key is for: a third call replays, it does not pay
        third = tools.handle("send", {"to_address": bob, "amount_maza": "1", "idempotency_key": key})
        self.assertIs(third["result"]["replayed"], True)
        self.assertEqual(tools.backend.received(bob, 0), before + COIN)


class LostSettlementTests(unittest.TestCase):
    """A reservation whose settlement was lost, met again a day later by a restarted server.

    The state file is written by hand: the shape IS the case - a reservation on disk with no
    settlement beside it, older than the key TTL. The ledger cannot say whether that payment left
    the wallet, so the key must not become a new payment.
    """

    def test_a_pending_payment_still_refuses_its_key_a_day_later(self):
        state_dir = tempfile.mkdtemp(prefix="maza-mcp-lost-settlement-")
        bob = addresses.demo_address("bob", "main")
        key = "order-0001"
        state = {"version": 1, "days": {}, "tokens": {},
                 "idempotency": {key: {"ts": time.time() - IDEMPOTENCY_TTL_S - 3600,
                                       "fingerprint": request_fingerprint(bob, COIN, ""),
                                       "txid": None, "to": bob, "amount_sats": COIN, "result": "pending"}}}
        with open(os.path.join(state_dir, STATE_FILENAME), "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        later = capped(state_dir=state_dir)
        self.assertIsNone(later.policy.load_error)
        before = later.backend.received(bob, 0)
        out = later.handle("send", {"to_address": bob, "amount_maza": "1", "idempotency_key": key})
        self.assertEqual(verdict(out)[:2], (False, "unknown_outcome"), out)
        self.assertEqual(later.backend.received(bob, 0), before)  # nothing was paid a second time
        with open(os.path.join(state_dir, STATE_FILENAME), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["idempotency"][key]["result"], "pending")
        shutil.rmtree(state_dir, ignore_errors=True)


class DurableRollbackTests(LedgerCase):
    def test_a_reservation_rolled_back_after_a_failed_directory_flush_is_not_left_on_the_disk(self):
        blocked = OSError(errno.EIO, "Input/output error")
        real = os.fsync
        calls = {"dir": 0}

        def failing_once(descriptor):
            if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                calls["dir"] += 1
                if calls["dir"] == 1:
                    raise blocked
            return real(descriptor)

        with mock.patch("os.fsync", side_effect=failing_once):
            with self.assertRaises(PolicyError) as refused:
                self.reserve("order-1")
        self.assertEqual(refused.exception.code, "state_unwritable")
        # the rollback is written, not only remembered: a fresh process reads a file without it
        fresh = SpendPolicy(max_send_sats=COIN, max_daily_sats=10 * COIN, state_dir=self.dir,
                            clock=lambda: self.now[0])
        self.assertIsNone(fresh.find_idempotent("order-1", "fingerprint-of-order-1"))
        self.assertEqual(self.stored_keys(), [])


if __name__ == "__main__":
    unittest.main()

