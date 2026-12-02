"""What the ledger does around a reservation that no payment test had reached.

* A reservation prunes too: keys whose 24 hours have passed are forgotten by
  the NEXT reservation (``reserve`` calls ``_prune_locked``), not only when
  they are looked up. A retry with such a key is then a new payment - which
  is what "Keys expire after 24 h" (the module's own words) promises.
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
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from maza_mcp import addresses  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402
from maza_mcp.policy import IDEMPOTENCY_TTL_S, STATE_FILENAME, PolicyError, SpendPolicy  # noqa: E402
from limit_harness import payment  # noqa: E402
from tool_harness import capped, verdict  # noqa: E402

START = 1_700_000_000
PAYEE = addresses.demo_address("alice", "main")
NO_SPACE = OSError(errno.ENOSPC, "No space left on device")
FAILED = "failed:node_unreachable_before_send"  # how tools.py records a definite failure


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
    def test_a_reservation_forgets_the_keys_whose_day_has_passed(self):
        self.reserve("order-1")
        self.assertEqual(self.stored_keys(), ["order-1"])
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.reserve("order-2")
        self.assertEqual(sorted(self.policy._state["idempotency"]), ["order-2"])
        self.assertEqual(self.stored_keys(), ["order-2"])
        # a retry with the old key is no longer a replay of the old payment
        self.assertIsNone(self.policy.find_idempotent("order-1", "fingerprint-of-order-1"))

    def test_a_key_still_inside_its_day_is_kept_by_a_reservation(self):
        self.reserve("order-1")
        self.now[0] = START + 3600
        self.reserve("order-2")
        self.now[0] = START + IDEMPOTENCY_TTL_S  # exactly 24 h after order-1: not yet past it
        self.reserve("order-3")
        self.assertEqual(self.stored_keys(), ["order-1", "order-2", "order-3"])
        self.assertEqual(self.policy.find_idempotent("order-1", "fingerprint-of-order-1")["result"], "pending")
        self.now[0] = START + IDEMPOTENCY_TTL_S + 1
        self.reserve("order-4")
        self.assertEqual(self.stored_keys(), ["order-2", "order-3", "order-4"])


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
        self.assertEqual(self.policy.find_idempotent("order-1", "fingerprint-of-order-1")["result"], "pending")

    def test_an_older_definite_failure_of_the_same_key_still_lets_it_be_retried(self):
        self.reserve("order-1")
        self.policy.settle("order-1", None, FAILED, 0)
        with mock.patch("os.replace", side_effect=NO_SPACE):
            with self.assertRaises(PolicyError):
                self.reserve("order-1")
        self.assertEqual(self.policy.find_idempotent("order-1", "fingerprint-of-order-1")["result"], FAILED)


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


if __name__ == "__main__":
    unittest.main()
