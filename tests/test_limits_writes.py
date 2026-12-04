"""The stored limits are replaced whole or not at all - also when the failure
arrives late, at the close, and when the cleanup fails too.

``write`` promises a ``LimitsError`` (``limits_unwritable``) and the old file
untouched whenever the file cannot be written. A file system may report a
failed write only when the descriptor is closed (NFS does), so the failure
can arrive at ``os.close``: the first cause is the one the operator is told,
and nothing escapes as a raw ``OSError``. The temporary file is made beside
the file it replaces, so the rename that publishes it is one step.
"""

import contextlib
import errno
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import limits  # noqa: E402

NO_SPACE = "No space left on device"
UNWRITABLE = "The limits file could not be written (OSError): "


class WriteCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-mcp-limits-writes-")
        self.path = os.path.join(self.dir, limits.LIMITS_FILENAME)
        self.opened, self.closed, self.mkstemp_calls = [], [], []
        self.identities = {}  # what each descriptor the write opened is: its device and its inode
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.addCleanup(self.close_leftovers)

    def close_leftovers(self):
        for handle in self.opened:
            if self.same_file(handle):  # a number another thread has taken since is not ours to close
                try:
                    os.close(handle)
                except OSError:
                    pass

    def same_file(self, handle):
        """Is the number `handle` still the file the write opened? Judged by what it points at: the
        number alone proves nothing, since a thread of another test may take a released number."""
        try:
            stat = os.fstat(handle)
        except OSError:
            return False
        return (stat.st_dev, stat.st_ino) == self.identities.get(handle)

    def recording_mkstemp(self):
        real_mkstemp = tempfile.mkstemp

        def recording(*args, **kwargs):
            handle, temporary = real_mkstemp(*args, **kwargs)
            self.opened.append(handle)
            self.identities[handle] = (os.fstat(handle).st_dev, os.fstat(handle).st_ino)
            self.mkstemp_calls.append((args, kwargs))
            return handle, temporary

        return recording

    def recording_close(self):
        real_close = os.close
        mine = threading.get_ident()

        def recording(handle):
            if threading.get_ident() == mine and handle in self.opened:
                self.closed.append(handle)
            return real_close(handle)

        return recording

    def store_pair(self):
        """The bytes of a stored pair the next write must leave alone when it fails."""
        limits.write(self.path, "usd", "5", "20", now=1)
        with open(self.path, "rb") as handle:
            return handle.read()

    def assert_only_the_old_file_is_left(self, before):
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def refusal(self, fn):
        """(code, message) of the LimitsError fn() raises; "escaped" for anything else that comes out."""
        try:
            fn()
        except limits.LimitsError as exc:
            return exc.code, exc.message
        except Exception as exc:  # the thing these tests rule out
            return "escaped", "%s: %s" % (type(exc).__name__, exc)
        return "answered", "no error"

    def still_open(self, handles):
        """The descriptors among `handles` the process still holds - the files the write opened, by
        what they are; a number taken by another thread since is not a leak of ours."""
        return [handle for handle in handles if self.same_file(handle)]


class LateFailureTests(WriteCase):
    def test_a_failure_reported_at_the_close_is_a_coded_refusal_and_keeps_the_old_file(self):
        before = self.store_pair()
        real_close, failed = os.close, []
        mine = threading.get_ident()

        def closing_with_an_error(handle):
            # another thread closing a descriptor of its own may hold a number this test opened
            if threading.get_ident() == mine and handle in self.opened and not failed:
                failed.append(handle)
                real_close(handle)  # the kernel lets go of the descriptor even when close() reports an error
                raise OSError(errno.EIO, "Input/output error")
            return real_close(handle)

        with mock.patch("tempfile.mkstemp", self.recording_mkstemp()), \
                mock.patch("os.close", closing_with_an_error):
            self.assertEqual(self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2)),
                             ("limits_unwritable", UNWRITABLE + "Input/output error"))
        self.assertEqual(failed, self.opened)  # the fault was reached, with the one descriptor the write opened
        self.assertEqual((len(self.opened), self.still_open(self.opened)), (1, []))  # and it is closed
        self.assert_only_the_old_file_is_left(before)

    def test_a_write_that_fails_and_a_close_that_fails_too_are_one_coded_refusal(self):
        before = self.store_pair()
        real_close = os.close
        mine = threading.get_ident()

        def closing_with_an_error(handle):
            if threading.get_ident() == mine and handle in self.opened:
                real_close(handle)
                self.closed.append(handle)
                raise OSError(errno.EIO, "Input/output error")
            return real_close(handle)

        with mock.patch("tempfile.mkstemp", self.recording_mkstemp()), \
                mock.patch("os.write", side_effect=OSError(errno.ENOSPC, NO_SPACE)), \
                mock.patch("os.close", closing_with_an_error):
            # the first cause is told; the cleanup's own failure is not
            self.assertEqual(self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2)),
                             ("limits_unwritable", UNWRITABLE + NO_SPACE))
        self.assertEqual((len(self.opened), self.still_open(self.opened)), (1, []))
        self.assert_only_the_old_file_is_left(before)

    def test_a_cleanup_that_cannot_remove_its_temporary_file_is_still_a_coded_refusal(self):
        before = self.store_pair()
        real_unlink = os.unlink

        def unlink_refusing_temporary_files(path, *args, **kwargs):
            if os.path.basename(str(path)).startswith(".limits-"):
                raise OSError(errno.EBUSY, "Device or resource busy")
            return real_unlink(path, *args, **kwargs)

        with mock.patch("tempfile.mkstemp", self.recording_mkstemp()), \
                mock.patch("os.close", self.recording_close()), \
                mock.patch("os.write", side_effect=OSError(errno.ENOSPC, NO_SPACE)), \
                mock.patch("os.unlink", unlink_refusing_temporary_files):
            self.assertEqual(self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2)),
                             ("limits_unwritable", UNWRITABLE + NO_SPACE))
        self.assertEqual((len(self.opened), set(self.closed)), (1, set(self.opened)))
        # the first cause is the one told; the file the cleanup could not remove stays beside the old one
        left = os.listdir(self.dir)
        self.assertEqual(([name for name in left if not name.startswith(".limits-")], len(left)),
                         ([limits.LIMITS_FILENAME], 2))
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), before)


class EarlierFailureTests(WriteCase):
    def test_a_permissions_change_that_fails_leaves_no_temporary_file_and_the_old_file(self):
        before = self.store_pair()
        with mock.patch("tempfile.mkstemp", self.recording_mkstemp()), \
                mock.patch("os.close", self.recording_close()), \
                mock.patch("os.chmod", side_effect=OSError(errno.EPERM, "Operation not permitted")):
            # an EPERM raised as OSError is a PermissionError by the time the failure is reported
            self.assertEqual(self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2)),
                             ("limits_unwritable",
                              "The limits file could not be written (PermissionError): Operation not permitted"))
        self.assertEqual((len(self.opened), set(self.closed)), (1, set(self.opened)))
        self.assert_only_the_old_file_is_left(before)

    def test_a_rename_that_fails_leaves_the_old_file_as_it_was(self):
        before = self.store_pair()
        with mock.patch("tempfile.mkstemp", self.recording_mkstemp()), \
                mock.patch("os.close", self.recording_close()), \
                mock.patch("os.replace", side_effect=OSError(errno.EXDEV, "Invalid cross-device link")):
            self.assertEqual(self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2)),
                             ("limits_unwritable", UNWRITABLE + "Invalid cross-device link"))
        self.assertEqual((len(self.opened), set(self.closed)), (1, set(self.opened)))
        self.assert_only_the_old_file_is_left(before)


class WhereAndWhenTests(WriteCase):
    def test_the_temporary_file_is_made_beside_the_file_it_replaces(self):
        with mock.patch("tempfile.mkstemp", self.recording_mkstemp()), \
                mock.patch("os.close", self.recording_close()):
            limits.write(self.path, "usd", "5", "20", now=1)
        self.assertEqual(len(self.mkstemp_calls), 1)
        _args, options = self.mkstemp_calls[0]
        self.assertEqual(options.get("dir"), self.dir)
        self.assertTrue(options.get("prefix", "").startswith(".limits-"))
        self.assertEqual((len(self.opened), set(self.closed), self.still_open(self.opened)), (1, set(self.opened), []))

    def test_the_time_stamped_is_the_one_given_or_the_clock_s(self):
        stored = limits.write(self.path, "maza", "1", "2", now=1_700_000_123)
        self.assertEqual(stored["updated"], 1_700_000_123)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["updated"], 1_700_000_123)
        before = int(time.time())
        stored = limits.write(self.path, "maza", "1", "3")
        after = int(time.time())
        self.assertTrue(before <= stored["updated"] <= after)


class DurabilityTests(WriteCase):
    """A pair reported as applied is on the disk: the new file is flushed before the rename, and the
    directory the rename changed is flushed after it."""

    def recorded(self, action):
        """The file system calls ``action`` makes, in order, as (name, first argument) pairs.

        Only the calling thread's calls are recorded. A host thread that opens descriptors of its own
        goes through the same patched ``os`` module; its opens and closes are not this write's, and a
        record that takes them cannot say what the write did (the descriptor-churn run of the chain)."""
        events, real = [], {name: getattr(os, name) for name in ("write", "fsync", "close", "replace", "open")}
        mine = threading.get_ident()

        def recording(name):
            def call(*args, **kwargs):
                if threading.get_ident() == mine:
                    first = args[0] if args and isinstance(args[0], (int, str)) else None
                    events.append((name, first))
                return real[name](*args, **kwargs)

            return call

        with contextlib.ExitStack() as stack:
            for name in real:
                stack.enter_context(mock.patch("os." + name, recording(name)))
            action()
        return events

    def test_the_new_file_is_flushed_before_the_rename_and_the_directory_after_it(self):
        limits.write(self.path, "usd", "5", "20", now=1)  # the pair the next write replaces
        events = self.recorded(lambda: limits.write(self.path, "usd", "6", "20", now=2))
        names = [name for name, _ in events]
        self.assertEqual(names[0], "open")  # the temporary file is made first
        written = max(index for index, name in enumerate(names) if name == "write")
        written_descriptor = events[written][1]
        tail = events[written + 1:]
        # write, flush the file, close it, rename, flush the directory: nothing is renamed before the
        # bytes are on the disk, and nothing is reported as applied before the rename is
        self.assertEqual([name for name, _ in tail], ["fsync", "close", "replace", "open", "fsync", "close"])
        self.assertEqual(tail[0][1], written_descriptor)  # the new file is flushed...
        self.assertEqual(tail[1][1], written_descriptor)  # ...and closed, before it is renamed
        self.assertEqual(tail[3][1], self.dir)  # the directory the rename changed, opened by name...
        self.assertEqual(tail[4][1], tail[5][1])  # ...flushed and closed through its own descriptor
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])
        self.assertEqual(limits.read(self.path)[0]["max_send"], "6.00000000")

    def test_a_thread_opening_descriptors_beside_the_write_does_not_enter_the_record(self):
        """The record is the write's own calls. A thread of the host that opens and closes descriptors
        of its own shares this process's ``os`` module; its opens and closes are not the write's, and
        a trace that takes them fails on an order the write never produced (the descriptor-churn run
        in the verification chain found exactly that)."""
        limits.write(self.path, "usd", "5", "20", now=1)  # the pair the next writes replace
        stop = threading.Event()

        def churn():
            while not stop.is_set():
                handle = os.open(os.devnull, os.O_RDONLY)
                os.close(handle)

        thread = threading.Thread(target=churn, name="descriptor-churn", daemon=True)
        switch = sys.getswitchinterval()
        thread.start()
        sys.setswitchinterval(0.0001)  # let the thread interleave with the write, as a host's would
        try:
            time.sleep(0.02)
            for _ in range(20):
                events = self.recorded(lambda: limits.write(self.path, "usd", "6", "20", now=2))
                names = [name for name, _ in events]
                self.assertEqual(names[0], "open")
                written = max(index for index, name in enumerate(names) if name == "write")
                self.assertEqual([name for name, _ in events[written + 1:]],
                                 ["fsync", "close", "replace", "open", "fsync", "close"])
        finally:
            sys.setswitchinterval(switch)
            stop.set()
            thread.join(5)
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])

    def test_a_flush_of_the_new_file_that_fails_is_a_refusal_and_the_old_file_stays(self):
        before = self.store_pair()
        with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "Input/output error")):
            code, message = self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2))
        self.assertEqual(code, "limits_unwritable")
        self.assertIn("could not be flushed to the disk", message)  # the refusal says which step failed
        self.assertIn("Input/output error", message)
        self.assert_only_the_old_file_is_left(before)

    def test_a_directory_that_cannot_be_flushed_is_a_refusal_that_says_the_file_was_renamed(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        real_open, real_fsync = os.open, os.fsync
        directories = []

        def opening(file, *args, **kwargs):
            descriptor = real_open(file, *args, **kwargs)
            if str(file) == self.dir:
                directories.append(descriptor)
            return descriptor

        def refusing_the_directory(descriptor):
            if descriptor in directories:
                raise OSError(errno.EIO, "Input/output error")
            return real_fsync(descriptor)

        with mock.patch("os.open", opening), mock.patch("os.fsync", refusing_the_directory):
            code, message = self.refusal(lambda: limits.write(self.path, "usd", "6", "20", now=2))
        self.assertEqual(len(directories), 1)  # the directory was opened for its own flush
        self.assertEqual(code, "limits_unwritable")
        self.assertIn("renamed into place", message)  # the refusal says the rename happened...
        self.assertIn("not known to have survived a crash", message)  # ...and what that leaves unknown
        self.assertIn("Input/output error", message)
        # The directory's descriptor was closed on the way out. The number alone proves nothing: a
        # thread of the host may have taken it for a file of its own since (the descriptor-churn run
        # does exactly that), so it is judged by what it points at, as the write's own descriptors are.
        try:
            stat = os.fstat(directories[0])
        except OSError:
            pass  # closed, and no thread has taken the number
        else:
            handle = os.open(self.dir, os.O_RDONLY)
            try:
                held = os.fstat(handle)
            finally:
                os.close(handle)
            self.assertNotEqual((stat.st_dev, stat.st_ino), (held.st_dev, held.st_ino),
                                "the directory's descriptor is still held")
        # the rename did happen, so the new pair is the file: it is on disk, but was not reported as applied
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["max_send"], "6.00000000")
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])




class ShortWriteTests(WriteCase):
    def test_a_write_that_takes_only_part_of_its_bytes_is_completed(self):
        # os.write may take seven bytes of a hundred: the rest is asked for, and the pair that lands
        # is the whole new one - not a file cut short and renamed over the valid one
        limits.write(self.path, "usd", "50.00000000", "200.00000000")
        real = os.write
        calls = {"n": 0}

        def partial(descriptor, data):
            calls["n"] += 1
            return real(descriptor, data[:7]) if calls["n"] == 1 else real(descriptor, data)

        with mock.patch("os.write", side_effect=partial):
            limits.write(self.path, "usd", "9.00000000", "9.00000000")
        stored, error = limits.read(self.path)
        self.assertIsNone(error)
        self.assertEqual((stored["max_send"], stored["max_daily"]), ("9.00000000", "9.00000000"))
        self.assertEqual(sorted(os.listdir(self.dir)), [limits.LIMITS_FILENAME])

    def test_a_write_that_takes_nothing_is_refused_and_leaves_the_old_pair(self):
        before = self.store_pair()
        with mock.patch("os.write", side_effect=lambda descriptor, data: 0):
            refused = self.refusal(lambda: limits.write(self.path, "usd", "9.00000000", "9.00000000"))
        self.assertEqual(refused[0], "limits_unwritable")
        self.assert_only_the_old_file_is_left(before)


if __name__ == "__main__":
    unittest.main()
