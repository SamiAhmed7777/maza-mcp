"""The spend policy: per-transaction and UTC-day caps, an idempotency
store, and the ledger both are read from.

Principles (docs/DESIGN.md, "Safety"):

* Caps are integers in satoshis and live in ONE file, written atomically
  (temp file + rename, mode 0600). "Atomically" is crash durability, not only
  visibility: the new body is flushed to the disk before the rename, and the
  DIRECTORY the rename changed is flushed after it. Without that second flush
  a crash or a power loss can forget the rename itself and leave the old
  ledger - or none - in its place, which would lose a reservation or a
  settlement this process reported as written. A ledger whose directory
  cannot be flushed is therefore not a written ledger: the same
  ``state_unwritable`` refusal, and sends stay refused until a write succeeds.
* Nothing is spent without the policy saying yes. A corrupt or unreadable
  state file fails CLOSED for sends (``state_unreadable``) - the caps
  cannot be evaluated, so no payment goes out - while reads still work.
  A ledger this process could not read is not re-read by it: fix the file,
  then restart the server.
* An idempotency key replays the RECORDED result instead of sending
  again; the same key with different parameters is a conflict, never a
  second payment. Keys expire after 24 h.
* The UTC day is the ledger's day (it is what the file records), so the
  reset moment is explicit rather than a timezone surprise.
* A consumed preview token is remembered by its sha256 (never the token),
  so a restart cannot revive it inside its TTL. If that cannot be written,
  the send is refused: single-use is a promise, not a best effort.
"""

import hashlib
import json
import os
import tempfile
import threading
import time

from .money import MAX_MONEY_SATS, from_sats

STATE_VERSION = 1
IDEMPOTENCY_TTL_S = 24 * 3600
TOKEN_RETENTION_S = 3600  # a consumed token is remembered for longer than it can be valid: tools.PREVIEW_TOKEN_TTL_S is 600 s, and tools.py asserts the relation
STATE_FILENAME = "state.json"


class PolicyError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def _a_number(value, high=None):
    """A whole number the ledger may hold: an int (never a bool), not negative, not above high."""
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    if value < 0:
        return False
    return high is None or value <= high


def _a_stamp(value):
    """A timestamp the ledger may hold: a number (never a bool), finite, not negative."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if value != value or value in (float("inf"), float("-inf")):
        return False
    return value >= 0


def _day_records_are_sound(days):
    """The day records of a state file, or the name of the first one that cannot be trusted."""
    for day, record in days.items():
        if not isinstance(day, str) or not isinstance(record, dict):
            return day
        try:
            time.strptime(day, "%Y-%m-%d")
        except ValueError:
            return day
        if not _a_number(record.get("sent_sats"), MAX_MONEY_SATS):
            return day
        if not _a_number(record.get("txs"), MAX_MONEY_SATS):
            return day
    return None


def _entry_records_are_sound(entries):
    """The idempotency records of a state file, or the name of the first one that cannot be trusted."""
    for key, entry in entries.items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            return key
        if not _a_stamp(entry.get("ts")):
            return key
        if not _a_number(entry.get("amount_sats"), MAX_MONEY_SATS):
            return key
        if not isinstance(entry.get("result"), str):
            return key
        for field in ("fingerprint", "to", "txid"):
            if entry.get(field) is not None and not isinstance(entry[field], str):
                return key
    return None


def _sync_directory(directory):
    """Flush ``directory`` to the disk, so a rename made in it survives a crash.

    The rename that publishes the ledger is a change to the directory, not to a file: until the
    directory itself is flushed, a crash or a power loss can forget the rename and leave the old
    file - or no file - in its place, and a reservation the process reported as written is gone.
    Raises the ``OSError`` that stopped it; a close that fails too does not replace that first
    cause, and a platform where a directory cannot be flushed at all (``os.open`` or ``os.fsync``
    refusing) is a failure like any other: a ledger that cannot be made durable is not written.
    """
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    failure = None
    try:
        os.fsync(descriptor)
    except OSError as exc:
        failure = exc
    try:
        os.close(descriptor)
    except OSError as exc:
        if failure is None:
            failure = exc
    if failure is not None:
        raise failure


def request_fingerprint(to_address, sats, note):
    """What an idempotency key is bound to: destination, amount, note."""
    material = json.dumps([to_address, from_sats(sats), note or ""], separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def utc_day(ts):
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def _empty_state():
    return {"version": STATE_VERSION, "days": {}, "idempotency": {}, "tokens": {}}


class SpendPolicy:
    def __init__(self, max_send_sats=0, max_daily_sats=0, state_dir=None, clock=time.time, persist=True):
        self.max_send_sats = int(max_send_sats)
        self.max_daily_sats = int(max_daily_sats)
        self.state_dir = state_dir
        self._clock = clock
        self._persist = persist
        self._lock = threading.Lock()
        self._path = os.path.join(state_dir, STATE_FILENAME) if state_dir else None
        self._state = _empty_state()
        self.load_error = None
        self.write_error = None
        self._load()

    # -- storage ---------------------------------------------------------
    def _load(self):
        if not self._path:
            return
        try:
            with open(self._path, "r", encoding="utf-8") as handle:
                text = handle.read(4 * 1024 * 1024 + 1)
        except FileNotFoundError:
            return
        except OSError as exc:
            self.load_error = "unreadable (%s)" % type(exc).__name__
            return
        if len(text) > 4 * 1024 * 1024:
            self.load_error = "state file larger than 4 MiB"
            return
        try:
            state = json.loads(text)
        except ValueError:
            self.load_error = "corrupt (not JSON)"
            return
        if (not isinstance(state, dict) or state.get("version") != STATE_VERSION
                or not isinstance(state.get("days"), dict) or not isinstance(state.get("idempotency"), dict)):
            self.load_error = "corrupt (unexpected shape)"
            return
        # "tokens" was added after the first release: absent is fine (nothing
        # to remember yet), present-but-wrong is corruption and fails closed.
        if "tokens" not in state:
            state["tokens"] = {}
        elif not isinstance(state["tokens"], dict):
            self.load_error = "corrupt (unexpected shape)"
            return
        # The nested records decide what is left of the cap. A day whose total is negative, or a
        # total that is not a number, must not be trusted with real money: anything of that kind
        # fails closed, the same way a shape the ledger does not expect does.
        if _day_records_are_sound(state["days"]) is not None:
            self.load_error = "corrupt (a day's total is not a number)"
            return
        if _entry_records_are_sound(state["idempotency"]) is not None:
            self.load_error = "corrupt (an entry is not a number)"
            return
        self._state = state

    def _save_locked(self):
        if not self._persist or not self._path:
            return
        try:
            os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".state-", dir=self.state_dir)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(self._state, handle, separators=(",", ":"), sort_keys=True)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp, 0o600)
                os.replace(tmp, self._path)
                # The rename is a change to the directory: until the directory is flushed, a crash can
                # forget it and leave the old ledger - or none - in place. A flush that fails here is a
                # write that failed: the file is in place, but the ledger is not known to have survived,
                # so nothing is reported as written and sends stay refused until a write succeeds. The
                # file may already hold the new body; a caller that rolls its change back writes the
                # ledger again when it can, and until then the refusal stands - a reservation that never
                # paid is charged to its day rather than freed, which is the conservative direction.
                _sync_directory(self.state_dir)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            if self.write_error:
                self.write_error = None
        except OSError as exc:
            self.write_error = "unwritable (%s)" % type(exc).__name__

    # -- reads -----------------------------------------------------------
    def _prune_locked(self, now):
        cutoff = now - IDEMPOTENCY_TTL_S
        for key, entry in list(self._state["idempotency"].items()):
            if isinstance(entry, dict) and entry.get("ts", 0) < cutoff:
                del self._state["idempotency"][key]
        self._prune_tokens_locked(now)

    def _prune_tokens_locked(self, now):
        # A stamp that is not an int came from a damaged state file and is dropped rather than
        # guessed at. That cannot admit a second payment: a token is bound to one key, and a key
        # the ledger has settled is answered from the ledger whatever the token says.
        tokens = self._state.get("tokens")
        if isinstance(tokens, dict):
            for digest, stamp in list(tokens.items()):
                if not isinstance(stamp, int) or stamp < now - TOKEN_RETENTION_S:
                    del tokens[digest]

    # -- preview tokens: single-use across restarts ----------------------------
    def mark_token_used(self, digest, stamp):
        """Remember a consumed preview token by hash BEFORE the send runs.
        Fails closed when the ledger cannot be written."""
        now = self._clock()
        with self._lock:
            tokens = self._state.setdefault("tokens", {})
            tokens[digest] = int(stamp)
            self._prune_tokens_locked(now)
            self._save_locked()
            error = self.write_error
        if error:
            raise PolicyError("state_unwritable",
                              "The spend ledger could not be written (%s), so this preview_token could not be "
                              "marked used; nothing was sent." % error)

    def token_used(self, digest):
        with self._lock:
            return digest in (self._state.get("tokens") or {})

    def spent_today(self):
        with self._lock:
            return self._spent_locked(self._clock())

    def _spent_locked(self, now):
        day = self._state["days"].get(utc_day(now)) or {}
        spent = int(day.get("sent_sats", 0))
        txs = int(day.get("txs", 0))
        # A reservation that was never settled may still have left the wallet: the payment went out
        # and the ledger never recorded the charge (a write that failed, a crash between the two).
        # It is charged to the day it was made in, so that a charge the file lost cannot make the
        # cap look larger than it is.
        for entry in self._state["idempotency"].values():
            if not isinstance(entry, dict) or entry.get("result") != "pending":
                continue
            if utc_day(entry.get("ts") or 0) != utc_day(now):
                continue
            spent += int(entry.get("amount_sats") or 0)
        return spent, txs

    def preview(self, sats):
        now = self._clock()
        with self._lock:
            spent, txs = self._spent_locked(now)
        remaining = max(0, self.max_daily_sats - spent)
        return {
            "amount_maza": from_sats(sats),
            "max_send_maza": from_sats(self.max_send_sats) if self.max_send_sats else None,
            "max_daily_maza": from_sats(self.max_daily_sats) if self.max_daily_sats else None,
            "spent_today_maza": from_sats(spent),
            "remaining_today_maza": from_sats(remaining) if self.max_daily_sats else None,
            "txs_today": txs,
            "within_per_tx_cap": bool(self.max_send_sats) and sats <= self.max_send_sats,
            "within_daily_cap": bool(self.max_daily_sats) and sats <= remaining,
            "state_file_ok": self.load_error is None,
        }

    def check(self, sats):
        """Raise PolicyError unless ``sats`` may be sent right now."""
        if self.load_error:
            raise PolicyError("state_unreadable", "The spend ledger could not be read (%s); sends are refused until "
                               "the state file is fixed or moved aside and the server is restarted."
                               % self.load_error)
        if self.write_error:
            # The cap cannot be trusted while the ledger cannot be written: the charge of a payment
            # may be in memory and gone from the file. One write is tried, so a ledger that became
            # writable again takes the server back by itself; while it fails, sends stay refused.
            with self._lock:
                self._save_locked()
            if self.write_error:
                raise PolicyError("state_unwritable", "The spend ledger could not be written (%s); sends stay "
                                  "refused until the state directory is writable again." % self.write_error)
        if isinstance(sats, bool) or not isinstance(sats, int) or sats <= 0:
            raise PolicyError("invalid_amount", "amount must be a positive integer number of satoshis")
        if sats > MAX_MONEY_SATS:
            raise PolicyError("invalid_amount", "amount exceeds the maximum money supply")
        if not self.max_send_sats or not self.max_daily_sats:
            raise PolicyError("send_disabled", "Spending is not configured on this server (no caps set).")
        now = self._clock()
        with self._lock:
            spent, _txs = self._spent_locked(now)
        if sats > self.max_send_sats:
            raise PolicyError("cap_exceeded", "This payment is above the per-transaction cap on this server.",
                              amount_maza=from_sats(sats), max_send_maza=from_sats(self.max_send_sats))
        if sats > self.max_daily_sats - spent:
            raise PolicyError("daily_cap_exceeded", "This payment is above what is left of today's cap on this server.",
                              amount_maza=from_sats(sats), spent_today_maza=from_sats(spent),
                              max_daily_maza=from_sats(self.max_daily_sats),
                              remaining_today_maza=from_sats(max(0, self.max_daily_sats - spent)))

    # -- two-phase send: reserve BEFORE the wallet is touched -----------------
    def reserve(self, key, fingerprint, to_address, sats):
        """Persist a ``pending`` entry BEFORE anything leaves the wallet, so a
        crash or a timeout mid-send can never turn a retry into a second
        payment. Fails closed: if the entry cannot be written, nothing is
        sent, and the reservation is forgotten again so that the key does not
        read, later, as an attempt whose outcome is unknown."""
        now = self._clock()
        with self._lock:
            previous = self._state["idempotency"].get(key)
            self._state["idempotency"][key] = {
                "ts": now, "fingerprint": fingerprint, "txid": None, "to": to_address,
                "amount_sats": int(sats), "result": "pending"}
            self._prune_locked(now)
            self._save_locked()
            error = self.write_error
            if error:
                # Nothing was sent, so there is nothing to remember: the entry goes back to what it was.
                if previous is None:
                    self._state["idempotency"].pop(key, None)
                else:
                    self._state["idempotency"][key] = previous
        if error:
            raise PolicyError("state_unwritable",
                              "The spend ledger could not be written (%s); nothing was sent. Sends stay refused "
                              "until the state directory is writable again." % error)

    def settle(self, key, txid, outcome, count, sats=0):
        """Close a reservation: remember the outcome and, when ``count`` is
        true, charge the amount to today's cap. An outcome nobody knows
        (``unknown``) is charged too: better to under-spend than to
        double-spend."""
        now = self._clock()
        with self._lock:
            entry = self._state["idempotency"].get(key)
            if not isinstance(entry, dict):
                entry = {"ts": now, "fingerprint": None, "to": None, "amount_sats": int(sats)}
                self._state["idempotency"][key] = entry
            entry.update(ts=now, txid=txid, result=outcome)
            if count:
                day = self._state["days"].setdefault(utc_day(now), {"sent_sats": 0, "txs": 0})
                day["sent_sats"] = int(day.get("sent_sats", 0)) + int(entry.get("amount_sats") or sats)
                day["txs"] = int(day.get("txs", 0)) + 1
            self._save_locked()

    # -- idempotency -----------------------------------------------------
    def find_idempotent(self, key, fingerprint):
        """The recorded result for ``key``, or None. Raises on key reuse
        with different parameters."""
        if self.load_error:
            raise PolicyError("state_unreadable", "The spend ledger could not be read (%s)." % self.load_error)
        now = self._clock()
        with self._lock:
            entry = self._state["idempotency"].get(key)
            if not isinstance(entry, dict):
                return None
            if entry.get("ts", 0) < now - IDEMPOTENCY_TTL_S:
                del self._state["idempotency"][key]
                self._save_locked()
                return None
            if entry.get("fingerprint") != fingerprint:
                raise PolicyError("idempotency_conflict",
                                  "idempotency_key was already used for a different payment; use a new key.")
            return dict(entry)

    def health(self):
        return {
            "state_file": self._path,
            "load_error": self.load_error,
            "write_error": self.write_error,
            "persisted": bool(self._persist and self._path and self.write_error is None),
        }
