"""Append-only audit trail for every tool call (one JSON object per line).

Nothing here can break a tool call: a failing disk is counted and
reported (``failures``), never raised into the caller's path.

The file is created readable by its owner alone (0o600, inside a 0o700
folder) and is tightened when it is found wider. The trail's folder is opened
one component at a time from the root, each with ``O_NOFOLLOW`` relative to the
one above it, and the file is then opened inside that descriptor: no link is
followed anywhere in the path, so a link standing in for the folder - or for a
folder above it - cannot carry the line somewhere the operator did not name.
Such a path is refused with a code (``audit_folder_symlink``,
``audit_folder_not_a_folder``, ``audit_trail_symlink``, ``audit_no_nofollow``),
and the refusal is counted and said once like any other failed write.

A record is appended whole: a write that takes only part of its line is asked
for the rest, and one that takes nothing is counted as a failure. A file whose
last line was cut in half by a crash is framed before the next record goes in,
so no record is lost to the one before it.

What is recorded: time, tool, the arguments with free-text fields
redacted (comment/label/message can hold personal data; a raw
transaction is hashed), the outcome code, and - for sends - txid, amount
in satoshis and destination. Redaction follows the structure: a sensitive key is
replaced wherever it sits, inside nested objects and lists, under a name that
only differs in case or spacing, and a value that is not JSON at all (bytes, a
set, an object) is noted by its type rather than written. The audit line never
contains secrets: no RPC credentials, no raw tx hex, no comment text. Arguments
that are not a JSON object are noted by their type alone.
"""

import errno
import hashlib
import json
import os
import stat
import sys
import threading
import time

REDACTED_KEYS = ("comment_text", "comment_to", "comment", "label", "message", "note", "preview_token")
HASHED_KEYS = ("raw_tx_hex",)

# A structure deeper than this, or one that holds itself, is noted rather than walked: the trail
# must not raise into a tool call, and a walk that cannot end would.
MAX_DEPTH = 8

# The one rule that keeps a name from becoming another file between the walk and the open. It is
# not on every platform; where it is absent the trail refuses rather than open without it.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", None) or None
_DIRECTORY = getattr(os, "O_DIRECTORY", None) or None


class AuditRefused(OSError):
    """A trail that cannot be written where it was asked for: ``code`` names the rule.

    An ``OSError`` so it takes the path every other failed write takes - counted in ``failures``,
    said once on stderr, never raised into a tool call.
    """

    def __init__(self, code, message, path=None, number=errno.ELOOP):
        super().__init__(number, message, path)
        self.code = code


def redact_arguments(arguments):
    """The arguments as the trail keeps them: a sensitive key replaced wherever it sits."""
    if arguments is None:
        return {}
    if not isinstance(arguments, dict):
        # the dispatcher refuses it; the trail notes what shape arrived and keeps none of it
        return {"<not an object>": type(arguments).__name__}
    return _redact(arguments, 0, ())


def _redact(value, depth, seen):
    """``value`` with every sensitive key, at any depth, replaced.

    ``seen`` holds the containers on the path to here: a structure that contains itself is noted
    instead of walked, and so is one deeper than ``MAX_DEPTH``. A value the trail does not know
    (bytes, a set, an object) is noted by its type - its text could be anything, and the ``default=str``
    that writes the line would put that text in it.
    """
    if isinstance(value, dict):
        if id(value) in seen:
            return "<circular>"
        if depth >= MAX_DEPTH:
            return "<too deep>"
        seen = seen + (id(value),)
        redacted = {}
        for key, item in value.items():
            name = key.strip().lower() if isinstance(key, str) else key
            if name in REDACTED_KEYS:
                redacted[key] = _withheld(item)
            elif name in HASHED_KEYS:
                redacted[key] = _hashed(item)
            else:
                redacted[key] = _redact(item, depth + 1, seen)
        return redacted
    if isinstance(value, (list, tuple)):
        if id(value) in seen:
            return "<circular>"
        if depth >= MAX_DEPTH:
            return "<too deep>"
        seen = seen + (id(value),)
        return [_redact(item, depth + 1, seen) for item in value]
    if value is None or isinstance(value, (str, int, float)):
        return value
    return {"<not json>": type(value).__name__}


def _withheld(value):
    """A free-text value: its length when it is text, a note when it is a structure, itself when
    it is a number, and its TYPE when it is anything else.

    A bytes object or an object of some class is not JSON: ``json.dump(..., default=str)`` would
    write its contents into the line, so nothing that is not a string, a number or a structure
    under a redacted key is ever passed on."""
    if isinstance(value, str):
        return "<redacted:%d chars>" % len(value)
    if isinstance(value, (dict, list, tuple)):
        return "<redacted:%s>" % type(value).__name__
    if value is None or isinstance(value, (int, float)):
        return value
    return {"<not json>": type(value).__name__}


def _hashed(value):
    """A raw transaction: its sha256 and length. One split across a list is hashed as the JSON it
    would be written as, so its pieces are not in the line either. Anything that is neither text
    nor a structure is type-recorded, never written."""
    if isinstance(value, str):
        return {"sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(), "chars": len(value)}
    if isinstance(value, (dict, list, tuple)):
        try:
            body = json.dumps(value, separators=(",", ":"), sort_keys=True, default=str)
        except (TypeError, ValueError):
            return {"<not json>": type(value).__name__}
        return {"sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(), "chars": len(body)}
    if value is None or isinstance(value, (int, float)):
        return value
    return {"<not json>": type(value).__name__}


def open_folder(folder, tighten=True):
    """The trail's folder, opened one component at a time from the root, following no link.

    ``O_NOFOLLOW`` on the trail's own name guards the last component only: a link standing in for
    the folder, or for a folder above it, would carry the line where the operator did not point it.
    So each component is opened with ``O_NOFOLLOW`` relative to the one above it, a missing one is
    made there, and the descriptor that comes back is the only way the folder - and the trail in it
    - is then reached. ``abspath`` first: the walk is over the path as written, never the path a
    link would resolve to.

    Only the folder itself is tightened to 0o700; the folders above it are the operator's.
    """
    if not _NOFOLLOW or not _DIRECTORY:
        raise AuditRefused("audit_no_nofollow",
                           "this platform cannot open the trail's folder without following a link",
                           folder, errno.EPERM)
    parts = [part for part in os.path.abspath(folder).split(os.sep) if part]
    handle = os.open(os.sep, os.O_RDONLY | _DIRECTORY)
    try:
        for index, name in enumerate(parts):
            child = _step(handle, name, folder, tighten and index == len(parts) - 1)
            os.close(handle)
            handle = child
        return handle
    except BaseException:
        os.close(handle)
        raise


def _step(parent, name, folder, tighten):
    """The folder ``name`` under ``parent``, made if it is missing, with no link followed."""
    for attempt in (1, 2):
        try:
            child = os.open(name, os.O_RDONLY | _DIRECTORY | _NOFOLLOW, dir_fd=parent)
            break
        except FileNotFoundError:
            if attempt == 2:
                raise
            try:
                os.mkdir(name, 0o700, dir_fd=parent)
            except FileExistsError:
                pass  # another writer made it between the open and the mkdir
        except OSError as exc:
            raise _folder_refusal(exc, folder, parent, name) from exc
    try:
        # a folder that was there already may be wider than the trail wants
        if tighten and stat.S_IMODE(os.fstat(child).st_mode) & 0o077:
            os.fchmod(child, 0o700)
    except OSError:
        os.close(child)
        raise
    return child


def _folder_refusal(exc, folder, parent=None, name=None):
    """What a failed step of the walk becomes: a link, or a name that is not a folder.

    Linux answers ``ENOTDIR`` when ``O_NOFOLLOW | O_DIRECTORY`` meets a link (``ELOOP`` is the
    documented answer for a plain open), so the name is looked at without following it to tell the
    two apart: the refusal says which one it was.
    """
    if exc.errno in (errno.ELOOP, errno.ENOTDIR) and parent is not None and name is not None:
        try:
            if stat.S_ISLNK(os.lstat(name, dir_fd=parent).st_mode):
                return AuditRefused("audit_folder_symlink",
                                    "a link stands where the trail's folder should be; refusing to write through it",
                                    folder)
        except (OSError, NotImplementedError, TypeError):
            pass  # no way to look without following here: the errno still decides below
    if exc.errno == errno.ENOTDIR:
        return AuditRefused("audit_folder_not_a_folder",
                            "a file stands where the trail's folder should be",
                            folder, errno.ENOTDIR)
    return exc


def _open_trail(folder_fd, name, path):
    """The trail's file inside ``folder_fd``: created if missing, appended to, never a link."""
    try:
        return os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND | _NOFOLLOW, 0o600, dir_fd=folder_fd)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise AuditRefused("audit_trail_symlink",
                               "the trail's path is a link; refusing to write through it", path) from exc
        raise


class AuditLog:
    def __init__(self, path=None, enabled=True, clock=time.time):
        self.path = path
        self.enabled = enabled
        self._clock = clock
        self._lock = threading.Lock()
        self.failures = 0
        self.last_error = None  # the code of the last refused or failed write
        self.records = []  # in-memory mirror (bounded), read by tests

    def record(self, tool, arguments, ok, error=None, **facts):
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._clock())),
            "tool": tool,
            "args": redact_arguments(arguments),
            "ok": bool(ok),
            "error": error,
        }
        for key in ("txid", "amount_sats", "to"):
            if facts.get(key) is not None:
                entry[key] = facts[key]
        line = json.dumps(entry, separators=(",", ":"), sort_keys=True, default=str)
        with self._lock:
            self.records.append(entry)
            del self.records[:-200]
            if not self.enabled or not self.path:
                return
            try:
                folder = os.path.dirname(self.path)
                name = os.path.basename(self.path)
                # the folder is walked to without following a link; a bare filename's own folder is
                # the working directory and is left as the operator has it
                folder_fd = open_folder(folder or os.curdir, tighten=bool(folder))
                try:
                    # O_NOFOLLOW: a symlink at the trail's path is refused, not written through, and
                    # the name is opened inside the folder's descriptor so no folder above it can be
                    # swapped for a link between the walk and this open
                    fd = _open_trail(folder_fd, name, self.path)
                    try:
                        if stat.S_IMODE(os.fstat(fd).st_mode) & 0o077:
                            os.fchmod(fd, 0o600)  # a trail restored from a backup can arrive wider
                        # Framing: a line a crash cut in half left the file without its newline, and the
                        # next record would be appended to that half-line. The file is framed first, so
                        # every record starts on its own line.
                        if self._needs_a_newline(folder_fd, name):
                            os.write(fd, b"\n")
                        body = (line + "\n").encode("utf-8")
                        written = 0  # the line goes in whole: one write may take only part of it
                        while written < len(body):
                            count = os.write(fd, body[written:])
                            if count <= 0:
                                raise OSError(errno.EIO, "the audit write made no progress", self.path)
                            written += count
                    finally:
                        os.close(fd)
                finally:
                    os.close(folder_fd)
            except OSError as exc:
                self._failed(exc)

    def _needs_a_newline(self, folder_fd, name):
        """Whether the file on disk ends without the newline its last record needs.

        Read through the folder's descriptor as well, so the check cannot be turned on a link either.
        """
        try:
            fd = os.open(name, os.O_RDONLY | _NOFOLLOW, dir_fd=folder_fd)
        except FileNotFoundError:
            return False
        try:
            if os.lseek(fd, 0, os.SEEK_END) == 0:
                return False
            os.lseek(fd, -1, os.SEEK_END)
            return os.read(fd, 1) != b"\n"
        finally:
            os.close(fd)

    def _failed(self, exc):
        code = getattr(exc, "code", None) or type(exc).__name__
        self.last_error = code
        if self.failures == 0:  # say it once; the count keeps the score
            sys.stderr.write("maza-mcp: audit log not writable (%s); tool calls continue\n" % code)
        self.failures += 1

    def tail(self, count=20):
        with self._lock:
            return list(self.records[-count:])
