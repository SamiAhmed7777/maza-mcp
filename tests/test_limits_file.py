"""The stored limits file, read and written as a file system may really behave.

``os.write`` may take only part of what it is given, and a path may name a
different file from one call to the next. ``write`` promises the file whole
or not at all; ``read`` promises that the file it inspects is the file it
reads and that a link is never followed. Each failure is forced here in
place, because a real disk seldom produces it: a write that takes seven bytes
at a time, a write that takes nothing, a link or a pipe put in the path after
the inspection, a file replaced after it was opened, and a descriptor whose
own mode is wider than the name said.
"""

import errno
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import limits  # noqa: E402
from outcome_harness import value_of  # noqa: E402


def pair_text(**changes):
    """A stored pair as the file holds it: valid in every rule, except for what ``changes`` says."""
    stored = {"version": limits.LIMITS_VERSION, "currency": "usd", "max_send": "50.00000000",
              "max_daily": "200.00000000", "updated": 1}
    stored.update(changes)
    return json.dumps(stored, sort_keys=True, separators=(",", ":"))


class FileCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-mcp-limits-file-")
        self.path = os.path.join(self.dir, limits.LIMITS_FILENAME)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def write_pair_elsewhere(self, name, **changes):
        """A second valid file beside the stored one, this user's and owner-only: nothing keeps it
        out of the limits but the fact that this server did not put it there."""
        elsewhere = os.path.join(self.dir, name)
        with open(elsewhere, "w", encoding="utf-8") as handle:
            handle.write(pair_text(**changes))
        os.chmod(elsewhere, 0o600)
        return elsewhere


class WriteTests(FileCase):
    """The body reaches the temporary file in full before anything is renamed over the old file."""

    def test_a_write_that_takes_part_of_the_body_is_asked_for_the_rest(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        real_write = os.write
        taken = []

        def seven_bytes_at_a_time(handle, data):
            count = real_write(handle, bytes(data[:7]))
            taken.append(count)
            return count

        with mock.patch("os.write", seven_bytes_at_a_time):
            limits.write(self.path, "usd", "5", "20", now=2)
        self.assertGreater(len(taken), 1)  # the body did arrive in parts
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])
        stored, error = limits.read(self.path)
        self.assertEqual((stored and stored["max_send"], error), ("5.00000000", None))

    def test_a_write_that_takes_nothing_is_a_failure_and_the_old_pair_stays(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        with open(self.path, "rb") as handle:
            before = handle.read()
        with mock.patch("os.write", return_value=0), self.assertRaises(limits.LimitsError) as refused:
            limits.write(self.path, "usd", "5", "20", now=2)
        self.assertEqual(refused.exception.code, "limits_unwritable")
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])  # no truncated file was left


class ReadTests(FileCase):
    """What is inspected is what is read; a link is not followed; nothing is waited for."""

    @unittest.skipUnless(os.name == "posix", "links are a POSIX fact")
    def test_a_link_put_in_place_after_the_inspection_is_not_followed(self):
        # The file behind the link is a regular file, this user's, owner-only: everything read() asks
        # of a file. Only the no-follow rule can keep its limits out.
        elsewhere = self.write_pair_elsewhere("elsewhere.json", max_send="9.00000000", max_daily="9.00000000")
        limits.write(self.path, "usd", "50", "200", now=1)
        real_lstat = os.lstat
        swaps = []

        def then_a_link(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            if str(path) == self.path and not swaps:
                swaps.append(path)
                os.unlink(path)
                os.symlink(elsewhere, path)
            return info

        with mock.patch("os.lstat", then_a_link):
            stored, error = limits.read(self.path)
        self.assertEqual(len(swaps), 1)  # the swap did happen, after the inspection
        self.assertEqual((stored, error and error.code), (None, "limits_unsafe"))

    def test_a_file_replaced_after_it_was_opened_is_read_as_it_was_opened(self):
        # Before: the valid pair. A new valid file takes the name between the open and the read:
        # the answer is the pair of the file that was opened, whole, never a mix of the two.
        limits.write(self.path, "usd", "50", "200", now=1)
        elsewhere = self.write_pair_elsewhere("later.json", max_send="9.00000000", max_daily="9.00000000")
        real_open = os.open
        swaps, opened = [], []

        def then_another_file(file, flags, *args, **kwargs):
            descriptor = real_open(file, flags, *args, **kwargs)
            if str(file) == self.path and not swaps:
                swaps.append(file)
                os.replace(elsewhere, self.path)  # the name now belongs to another file
            opened.append(descriptor)
            return descriptor

        with mock.patch("os.open", then_another_file):
            stored, error = limits.read(self.path)
        self.assertEqual(len(swaps), 1)  # the replacement did happen, after the open
        self.assertEqual((stored and stored["max_send"], error), ("50.00000000", None))
        self.assertEqual(limits.read(self.path)[0]["max_send"], "9.00000000")  # the next check finds the new file
        with self.assertRaises(OSError):  # the descriptor was closed on the way out
            os.fstat(opened[0])

    @unittest.skipUnless(os.name == "posix", "modes are a POSIX fact")
    def test_the_opened_file_is_judged_by_its_own_mode_not_by_the_name(self):
        # The name says owner-only; the file that was opened says others may write it.
        limits.write(self.path, "usd", "50", "200", now=1)
        real_fstat = os.fstat
        looked = []

        def wider_than_it_is(descriptor):
            info = real_fstat(descriptor)
            looked.append(descriptor)
            return os.stat_result((0o100664,) + info[1:])  # every fact as it is, but the mode

        with mock.patch("os.fstat", wider_than_it_is):
            stored, error = limits.read(self.path)
        self.assertEqual(len(looked), 1)  # the opened file was looked at
        self.assertEqual((stored, error and error.code), (None, "limits_unsafe"))
        with self.assertRaises(OSError):  # and its descriptor was closed on the way out
            os.fstat(looked[0])

    @unittest.skipUnless(os.name == "posix", "pipes are a POSIX fact")
    def test_a_pipe_put_in_place_after_the_inspection_does_not_wait(self):
        # Opened for what it is, a pipe waits for a writer: on the payment path that would be a hang.
        limits.write(self.path, "usd", "50", "200", now=1)
        real_lstat, real_open = os.lstat, os.open
        swaps, opened = [], []

        def then_a_pipe(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            if str(path) == self.path and not swaps:
                swaps.append(path)
                os.unlink(path)
                os.mkfifo(path, 0o600)
            return info

        answer = []

        def read():
            answer.append(limits.read(self.path))

        def recording_open(file, *args, **kwargs):
            opened.append(real_open(file, *args, **kwargs))
            return opened[-1]

        with mock.patch("os.lstat", then_a_pipe), mock.patch("os.open", recording_open):
            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            reader.join(5)
        self.assertEqual(len(swaps), 1)  # the swap did happen, after the inspection
        self.assertFalse(reader.is_alive(), "read() is still waiting on the pipe")
        stored, error = answer[0]
        self.assertEqual((stored, error and error.code), (None, "limits_unsafe"))
        self.assertEqual(len(opened), 1)  # the pipe was opened, for what it is
        with self.assertRaises(OSError):  # and its descriptor was closed on the way out
            os.fstat(opened[0])

    def test_no_more_than_the_cap_plus_one_byte_is_read(self):
        # Both inspections are lied to (the file is far larger than they say): the reading itself is bounded.
        limits.write(self.path, "usd", "50", "200", now=1)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(" " * (limits.MAX_FILE_BYTES * 50))
        real_lstat, real_fstat, real_open, asked = os.lstat, os.fstat, open, []

        def smaller_than_it_is(target):
            info = (real_fstat if isinstance(target, int) else real_lstat)(target)
            return os.stat_result(info[:6] + (10,) + info[7:])  # every fact as it is, but the size

        class Recorder:
            def __init__(self, handle):
                self.handle = handle

            def read(self, *args):
                asked.append(args)
                return self.handle.read(*args)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()
                return False

        def recording_open(file, *args, **kwargs):
            return Recorder(real_open(file, *args, **kwargs))

        with mock.patch("os.lstat", smaller_than_it_is), mock.patch("os.fstat", smaller_than_it_is), \
                mock.patch("builtins.open", recording_open):
            stored, error = limits.read(self.path)
        self.assertEqual((stored, error and error.code, asked), (None, "limits_oversized", [(limits.MAX_FILE_BYTES + 1,)]))

    def test_the_descriptor_is_closed_when_the_pair_is_returned(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        real_open, opened = os.open, []

        def recording_open(file, flags, *args, **kwargs):
            opened.append(real_open(file, flags, *args, **kwargs))
            return opened[-1]

        with mock.patch("os.open", recording_open):
            stored, error = limits.read(self.path)
        self.assertEqual((len(opened), stored is not None, error), (1, True, None))
        with self.assertRaises(OSError):  # closed on the way out
            os.fstat(opened[0])

    def test_a_read_that_fails_after_the_open_is_a_refusal_and_the_descriptor_is_closed(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        real_open, real_wrap, opened, asked = os.open, open, [], []

        def recording_open(file, flags, *args, **kwargs):
            opened.append(real_open(file, flags, *args, **kwargs))
            return opened[-1]

        def read_that_fails(size, *args, **kwargs):
            asked.append(size)
            raise OSError(errno.EIO, "the device did not answer")

        def wrapping(descriptor, *args, **kwargs):
            # A sound handle on the open descriptor: only the read through it fails.
            handle = real_wrap(descriptor, *args, **kwargs)
            handle.read = read_that_fails
            return handle

        with mock.patch("os.open", recording_open), mock.patch("builtins.open", wrapping):
            stored, error = value_of(lambda: limits.read(self.path), "a stored file whose read fails")
        self.assertEqual((stored, error and error.code), (None, "limits_unsafe"))
        self.assertIn("could not be read", error.message)
        self.assertEqual(len(opened), 1)  # the file was opened, and judged, before the read
        self.assertEqual(asked, [limits.MAX_FILE_BYTES + 1])  # the read itself was reached, and failed
        with self.assertRaises(OSError):  # closed on the way out
            os.fstat(opened[0])

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "this platform has no O_NOFOLLOW")
    def test_the_file_is_opened_without_following_a_link(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        real_open = os.open
        flag_sets = []

        def recording_open(file, flags, *args, **kwargs):
            flag_sets.append(flags)
            return real_open(file, flags, *args, **kwargs)

        with mock.patch("os.open", recording_open):
            stored, error = limits.read(self.path)
        self.assertEqual((len(flag_sets), stored is not None, error), (1, True, None))
        self.assertTrue(flag_sets[0] & os.O_NOFOLLOW)
        self.assertEqual(bool(flag_sets[0] & getattr(os, "O_NONBLOCK", 0)), hasattr(os, "O_NONBLOCK"))

    def test_a_platform_without_o_nofollow_is_refused_rather_than_read_unprotected(self):
        # os.O_NOFOLLOW is not everywhere. Without it the name could be a link by the time it is
        # opened, and a silent fallback would read as "no rule": the file is not opened at all.
        limits.write(self.path, "usd", "50", "200", now=1)
        real_open, opened = os.open, []

        def recording_open(file, *args, **kwargs):
            opened.append(file)
            return real_open(file, *args, **kwargs)

        with mock.patch.object(limits, "_NOFOLLOW", None, create=True), mock.patch("os.open", recording_open):
            stored, error = limits.read(self.path)
        self.assertEqual((stored, error and error.code), (None, "limits_unsafe"))
        self.assertIn("O_NOFOLLOW", error.message)
        self.assertEqual(opened, [])  # nothing was opened: the guarantee could not be made


class CloseFailureTests(FileCase):
    """A close that fails is a failure of the close: it never replaces the answer read() reached."""

    def reading_with_a_close_that_fails(self):
        """What read() answers when the close of the descriptor it opened reports EIO."""
        real_open, real_close, opened = os.open, os.close, []

        def recording_open(file, flags, *args, **kwargs):
            opened.append(real_open(file, flags, *args, **kwargs))
            return opened[-1]

        def closing_with_an_error(descriptor):
            real_close(descriptor)  # the kernel gives the descriptor up even when close() reports an error
            if opened and descriptor == opened[0]:
                raise OSError(errno.EIO, "Input/output error")
            return None

        with mock.patch("os.open", recording_open), mock.patch("os.close", closing_with_an_error):
            answer = value_of(lambda: limits.read(self.path), "a stored file whose descriptor cannot be closed")
        self.assertEqual(len(opened), 1)  # the file was opened, and its close is the one that failed
        with self.assertRaises(OSError):  # and it was given up all the same
            os.fstat(opened[0])
        return answer

    def test_a_pair_that_was_read_is_still_reported_when_the_close_fails(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        stored, error = self.reading_with_a_close_that_fails()
        self.assertEqual(stored and stored["max_send"], "50.00000000")  # the read result is still reported
        self.assertEqual(error and error.code, "limits_unsafe")
        self.assertIn("could not be closed", error.message)  # named as the close, not as the read
        self.assertIn("Input/output error", error.message)

    def test_a_refusal_stays_a_refusal_when_the_close_fails_too(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")  # refused after it was read, so the descriptor was opened
        os.chmod(self.path, 0o600)
        stored, error = self.reading_with_a_close_that_fails()
        self.assertIsNone(stored)
        self.assertEqual(error and error.code, "limits_corrupt")  # the refusal keeps its code...
        self.assertIn("not JSON", error.message)  # ...and its own words
        self.assertIn("could not be closed", error.message)


class StoredTinyLimitTests(FileCase):
    """A dollar pair stored before the zero-satoshi rule is read, and still cannot become a cap of zero.

    The file holds text, and the conversion needs a price that the file does not hold: so the
    rule cannot be applied when the file is written or read. It is applied wherever a stored
    pair becomes a cap - at the price in force - and that is the only place it has to hold.
    """

    def test_a_stored_pair_that_floors_to_zero_is_read_but_never_becomes_a_cap(self):
        # written before the rule existed, and still written by a server that has no price:
        # $0.00000001 is a positive amount in the grammar, so the file is well formed
        stored_written = limits.write(self.path, "usd", "0.00000001", "0.00000001", now=1)
        self.assertEqual(stored_written["max_send"], "0.00000001")
        stored, error = limits.read(self.path)
        self.assertIsNone(error)  # the file is still what this server wrote: it is not corrupt
        self.assertEqual(stored and stored["max_send"], "0.00000001")
        # at $2 per MAZA the pair is 0 satoshis, and a cap of zero is not the limit that was stored
        self.assertEqual(1 * 10**8 // (2 * 10**8), 0)
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair(stored["currency"], stored["max_send"], stored["max_daily"], "2")
        self.assertEqual(refused.exception.code, "amount_below_one_satoshi")

    def test_a_stored_pair_is_applied_unchanged_while_it_buys_a_satoshi(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        stored, error = limits.read(self.path)
        self.assertIsNone(error)
        self.assertEqual(limits.pair(stored["currency"], stored["max_send"], stored["max_daily"], "0.0025"),
                         (2000 * 100_000_000, 8000 * 100_000_000))




class IdentityRaceTests(FileCase):
    def test_a_name_that_points_at_another_file_by_the_time_it_is_opened_is_refused(self):
        limits.write(self.path, "usd", "50.00000000", "200.00000000")
        other = os.path.join(self.dir, "other.json")
        limits.write(other, "usd", "9.00000000", "9.00000000")
        real_open = os.open

        def swapping(path, flags, *args, **kwargs):
            if os.fspath(path) == self.path:
                os.replace(other, self.path)  # same name, a different file
            return real_open(path, flags, *args, **kwargs)

        with mock.patch("os.open", side_effect=swapping):
            stored, error = limits.read(self.path)
        self.assertIsNone(stored)
        self.assertEqual(error.code, "limits_unsafe")
        self.assertIn("changed", error.message)


if __name__ == "__main__":
    unittest.main()
