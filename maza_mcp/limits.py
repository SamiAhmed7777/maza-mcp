"""Spend limits in dollars or in coins, and the file a changed limit lives in.

A limit in coins says nothing to a person: what they mean is "I do not want to
spend more than this many dollars". So a mainnet server takes its limits in
USD (``MAZA_MCP_MAX_SEND_USD``, ``MAZA_MCP_MAX_DAILY_USD``) and converts them
whenever a payment is checked, at the MAZA price the server holds::

    satoshis = floor(dollars * 1e8 / price_usd_per_maza)

rounded DOWN to the satoshi, so the coins a limit allows are worth at most the
dollars. A test network has no market; its limits stay in MAZA
(``MAZA_MCP_MAX_SEND_MAZA``, ``MAZA_MCP_MAX_DAILY_MAZA``).

* No price, no payment: a dollar pair without a price is refused (``unpriced``)
  and replaced by no guess. A price the cache marks stale (older than fifteen
  minutes) is refused the same way, one layer up: the tools ask
  ``price.conversion_refusal`` before they build a pair.
* A limit of zero is refused by the grammar, and a dollar limit whose conversion
  floors to zero satoshis is refused by the conversion
  (``amount_below_one_satoshi``): a positive limit must buy at least one satoshi.
  A cap of zero is not a limit - read as "no cap" it opens the wallet, and read
  as "no spending" it forbids the payments the operator meant to allow - so no
  accepted limit reaches the policy as a zero, whichever way it is read there.
  The refusal happens where a pair becomes caps, at the price in force, because
  that is the only place the price is known: a stored file holds text, and text
  alone cannot say how many satoshis it is worth.
* Both limits are compared as satoshis. Today's spending is therefore valued
  at the price in force at the check; the tools layer says so where it reports
  the numbers.

THE STORED FILE. A limit changed while the server runs lives in
``<state dir>/limits.json`` and is read again before each check, so a restart
and a running server both find it. It is trusted only when it is what
:func:`write` leaves: a regular file (not a link) owned by this user, readable
and writable by this user alone, at most ``MAX_FILE_BYTES``, holding a JSON
object of exactly version, currency, max_send, max_daily and updated; both
amounts in the plain-decimal grammar and the day at least the payment.
Anything else is reported with a code and changes nothing: the caller refuses
to send until the file is written again or moved aside.

"Whole or not at all" is the ordering this code asks for, not a durability promise every
platform keeps. The body is written in full to a temporary file in the same directory, that
file is fsynced before it is renamed over the old one, and the directory the rename changed is
fsynced after it. Within one filesystem the rename is atomic, so a reader sees the pair that
was there or the pair that is now there, never a half-written file. What a POWER LOSS leaves
depends on the filesystem: on a POSIX filesystem that honours fsync the ordering puts the new
bytes on the disk before the name, but this code cannot guarantee that outcome on filesystems
that do not honour fsync (some network and copy-on-write filesystems), nor where rename is not
atomic - and it does not claim to. A flush that fails, of the file or of the directory, is
reported as a write that failed rather than as a change that survived.

The no-link rule holds where ``os.O_NOFOLLOW`` exists, which is POSIX. On a
platform without it the file is not opened at all: a name that could be a link
by the time it is opened cannot be trusted, so the pair is refused
(``limits_unsafe``) rather than read without that rule.
"""

import errno
import json
import os
import re
import stat
import tempfile
import time
from decimal import Decimal, localcontext

from .money import MAX_MONEY_SATS, MoneyError, from_sats, to_sats

# The shape convert() already reads for a dollar amount: no sign, no exponent, at most 8 places.
USD_RE = re.compile(r"^\d{1,12}(?:\.\d{1,8})?$")
LIMITS_FILENAME = "limits.json"
LIMITS_VERSION = 1
MAX_FILE_BYTES = 4096
CURRENCIES = ("usd", "maza")
FIELDS = ("version", "currency", "max_send", "max_daily", "updated")

_PLACES = 100_000_000
# 1e-8 of a unit. A quotient of two amounts the grammar admits is either a whole number or at least
# 1e-20 away from one (its divisor has at most 20 digits), and at 60 digits the largest quotient is
# read to within 1e-32: int() is the exact floor. tests/test_limits.py checks that with integers.
_PRECISION = 60
# The one rule that keeps a name from becoming another file between the inspection and the open.
# It is not on every platform, and a platform that spells it zero has no rule either: where it is
# absent read() refuses rather than open without it.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", None) or None


class LimitsError(ValueError):
    """A limit that cannot be used: ``code`` names the rule, ``message`` says it in words."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def fields(currency):
    """The names a pair is given in ``currency``: ("max_send_usd", "max_daily_usd") or the MAZA ones."""
    if currency not in CURRENCIES:
        raise LimitsError("unknown_currency", "Limits are stated in %s, not %r." % (" or ".join(CURRENCIES), currency))
    return ("max_send_" + currency, "max_daily_" + currency)


def to_units(text, currency, field):
    """A count of 1e-8 of the unit, or a LimitsError naming ``field``."""
    if currency == "usd":
        if not isinstance(text, str) or not USD_RE.match(text):
            raise LimitsError("invalid_amount", "%s must be a plain decimal dollar amount, e.g. \"12.5\" "
                                                 "(at most 8 decimal places, no sign, no exponent)." % field)
        units = int(Decimal(text).scaleb(8))  # the pattern admits only what Decimal reads
    else:
        try:
            units = to_sats(text, field=field)
        except MoneyError as exc:
            raise LimitsError("invalid_amount", str(exc)) from None
    if units <= 0:
        raise LimitsError("invalid_amount", "%s must be greater than zero." % field)
    return units


def usd_units(text, field="usd"):
    """A dollar amount as an integer counting 1e-8 USD (the scale satoshis give MAZA)."""
    return to_units(text, "usd", field)


def usd_text(units):
    """A count of 1e-8 USD as the 8-place decimal string results carry."""
    if isinstance(units, bool) or not isinstance(units, int):
        raise LimitsError("invalid_amount", "A dollar amount is a count of 1e-8 USD units (an integer), got %s."
                          % type(units).__name__)
    whole, part = divmod(units, _PLACES)
    return "%d.%08d" % (whole, part)


def usd_short(units):
    """A count of 1e-8 USD for prose: at least two decimals, at most the eight it has."""
    whole, frac = usd_text(units).split(".")
    frac = frac.rstrip("0")
    if len(frac) < 2:
        frac = (frac + "00")[:2]
    return "%s.%s" % (whole, frac)


def _price(price_text):
    """The price as a positive Decimal, or a LimitsError a caller reports as ``invalid_price``."""
    if (not isinstance(price_text, str) or not USD_RE.match(price_text)
            or Decimal(price_text) <= 0):
        raise LimitsError("invalid_price", "The MAZA price must be a plain decimal dollar amount greater than zero.")
    return Decimal(price_text)


def usd_to_sats(units, price_text):
    """``floor(dollars * 1e8 / price)`` in satoshis, ``units`` being dollars as a count of 1e-8 USD:
    the quotient is already a count of satoshis and ``int()`` drops its fraction. At most
    ``MAX_MONEY_SATS``.

    This is the conversion and only the conversion: it answers what the dollars are worth, and a
    small enough amount is worth zero satoshis. A LIMIT is not converted with it alone - see
    :func:`_limit_sats`, which refuses a limit the floor takes to zero.
    """
    if isinstance(units, bool) or not isinstance(units, int):
        raise LimitsError("invalid_amount", "A dollar amount is a count of 1e-8 USD units (an integer), got %s."
                          % type(units).__name__)
    price = _price(price_text)
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        dollars = Decimal(units)
        sats = int((dollars / price))  # 1e-8 USD over USD-per-MAZA is already satoshis; int() drops the fraction
        return MAX_MONEY_SATS if sats > MAX_MONEY_SATS else sats


def _limit_sats(units, price_text, field):
    """The satoshis a dollar LIMIT allows: the floor of the conversion, and never zero.

    The floor is what keeps a limit worth at most the dollars, but a limit small enough against a
    price high enough floors to zero - and a cap of zero is not a limit: read as "no cap" it opens
    the wallet, read as "no spending" it forbids every payment the operator meant to allow. Either
    way the limit in force is not the one that was written, so a positive limit that converts to
    zero satoshis is refused here, at the one point where a dollar amount becomes a cap.
    """
    sats = usd_to_sats(units, price_text)
    if sats <= 0:
        raise LimitsError("amount_below_one_satoshi",
                          "%s is %s USD, which buys no satoshi at the price held (%s USD per MAZA): it converts "
                          "to 0 satoshis, and a limit of zero is not a limit. Raise the limit, or state the "
                          "limits in MAZA." % (field, usd_text(units), price_text))
    return sats


def usd_value_up(sats, price_text):
    """What ``sats`` coins are worth, as a count of 1e-8 USD rounded UP: a figure that says what was
    spent, or what is left, must not understate the first nor overstate the second."""
    if isinstance(sats, bool) or not isinstance(sats, int) or sats < 0:
        raise LimitsError("invalid_amount", "A coin amount is a count of satoshis (zero or more), got %r." % (sats,))
    price = _price(price_text)
    price_units = int(price.scaleb(8))  # the price as a count of 1e-8 USD: exact, the grammar allows 8 places
    # satoshis * price units = (sats / 1e8 MAZA) * (price units / 1e8 USD) = the value as a count of 1e-8 USD
    return -((-sats * price_units) // _PLACES)  # ceiling division, on integers


def pair(currency, max_send, max_daily, price_text=None):
    """(max_send_sats, max_daily_sats) of a proposed pair, after every rule a pair must satisfy.

    A dollar pair is converted at ``price_text`` and each cap must buy at least one satoshi
    (:func:`_limit_sats`): a limit the floor takes to zero is refused, never handed on as a cap
    of zero.
    """
    send_field, daily_field = fields(currency)
    send = to_units(max_send, currency, send_field)
    daily = to_units(max_daily, currency, daily_field)
    if currency == "usd":
        if price_text is None:
            raise LimitsError("unpriced", "No MAZA price is held, so the dollar limits cannot be converted to coins.")
        sats = (_limit_sats(send, price_text, send_field), _limit_sats(daily, price_text, daily_field))
    else:
        sats = (send, daily)
    if daily < send:
        # Each limit is shown in ITS OWN unit: a MAZA pair is a satoshi count, and usd_text() (which
        # prints a count of 1e-8 USD) made the message read as dollars. The field name alone did not
        # say what the number was.
        shown = (lambda units: "%s USD" % usd_text(units)) if currency == "usd" else \
                (lambda units: "%s MAZA" % from_sats(units))
        raise LimitsError("daily_below_payment", "The day's limit must be at least the payment's limit: %s (%s) is "
                                                 "below %s (%s)." % (daily_field, shown(daily), send_field, shown(send)))
    return sats


def _canonical(value, currency, field):
    """The stored text of ``value``: the grammar's reading, written back in 8 places."""
    if not isinstance(value, str):
        raise LimitsError("invalid_amount", "%s must be a plain decimal amount written as text." % field)
    units = to_units(value, currency, field)
    return usd_text(units) if currency == "usd" else from_sats(units)


def _close(descriptor):
    """Close ``descriptor``; the ``OSError`` the close reports, or None.

    ``close`` gives the descriptor up even when it reports an error (POSIX), so a failure here is
    handed back and never raised: a close that failed is one fact, and it must not replace the
    answer - a pair that was read, or a refusal - the descriptor was used to reach.
    """
    try:
        os.close(descriptor)
    except OSError as exc:
        return exc
    return None


def _sync_directory(directory):
    """Flush ``directory`` to the disk, so the rename made in it survives a crash. Raises the
    ``OSError`` that stopped it; a close that fails too does not replace that first cause."""
    descriptor = os.open(directory or ".", os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    failure = None
    try:
        os.fsync(descriptor)
    except OSError as exc:
        failure = exc
    close_failure = _close(descriptor)
    if failure is None:
        failure = close_failure
    if failure is not None:
        raise failure


def _write_refusal(step, exc, directory):
    """The message of a write that stopped at ``step``: what was being done, and the cause."""
    cause = "%s: %s" % (type(exc).__name__, exc.strerror or exc)
    if step == "flushed":
        return ("The limits file could not be flushed to the disk (%s), so the change was not applied."
                % cause)
    if step == "published":
        return ("The limits file was renamed into place, but the directory (%s) could not be flushed to "
                "the disk (%s), so the new limits are not known to have survived a crash and were not "
                "applied." % (directory or ".", cause))
    return "The limits file could not be written (%s): %s" % (type(exc).__name__, exc.strerror or exc)


def write(path, currency, max_send, max_daily, now=None):
    """Store a pair where the server will read it, whole or not at all.

    "Whole or not at all" is the ordering this code asks for: the body is written in full to a
    temporary name in the same directory (so the rename stays inside one filesystem), fsynced,
    closed, renamed over the old file, and the directory the rename changed is fsynced after it.
    Within one filesystem the rename is atomic, so a reader sees the old pair or the new one,
    never a half-written file. That is NOT a promise that the new pair survives a power cut on
    every platform: fsync is only as good as the filesystem that honours it, and a power loss
    before the disk reports the write is outside what this code can establish. It does not claim
    more than it asks for.

    Every step of that sequence is asked for and checked: a write that takes
    only part of the body is asked for the rest, and one that takes nothing is
    a failure. Any failure - the write, the flush of the new file, the close,
    the rename, the flush of the directory - is a ``LimitsError``
    (``limits_unwritable``) that names the step, and the pair is not reported
    as applied. The old file is untouched unless the failure is the directory's
    flush, which comes after the rename: then the new pair is in place but is
    not known to have survived a crash, and the refusal says so. The temporary
    file is removed, unless removing it fails too: that failure is not allowed
    to hide the one being reported.
    """
    send_field, daily_field = fields(currency)
    send_text = _canonical(max_send, currency, send_field)
    daily_text = _canonical(max_daily, currency, daily_field)
    send, daily = to_units(send_text, currency, send_field), to_units(daily_text, currency, daily_field)
    if daily < send:
        raise LimitsError("daily_below_payment", "The day's limit must be at least the payment's limit: %s (%s) is "
                                                 "below %s (%s)." % (daily_field, daily_text, send_field, send_text))
    stored = {"version": LIMITS_VERSION, "currency": currency, "max_send": send_text, "max_daily": daily_text,
              "updated": int(time.time() if now is None else now)}
    body = json.dumps(stored, sort_keys=True, separators=(",", ":")).encode("utf-8")
    directory = os.path.dirname(path)
    handle, temporary, step = None, None, "written"
    try:
        handle, temporary = tempfile.mkstemp(prefix=".limits-", dir=directory)
        written = 0
        while written < len(body):
            # one write may take only part of the body: the rest is asked for, and a write that takes
            # nothing is a failure - a file cut short must not be renamed over the valid one
            count = os.write(handle, body[written:])
            if count <= 0:
                raise OSError(errno.EIO, "the write made no progress", temporary)
            written += count
        # os.write goes straight to the descriptor, so nothing is left in a buffer to flush: fsync is
        # the flush that matters, and it comes before the rename - a name given to bytes the disk has
        # not been handed is a pair that a crash takes away.
        try:
            os.fsync(handle)
        except OSError:
            step = "flushed"  # the bytes reached the file, but not the disk
            raise
        # close() gives the descriptor up even when it reports an error, so it is forgotten before
        # the call: closing it a second time would only put EBADF on top of the failure being handled.
        descriptor, handle = handle, None
        os.close(descriptor)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        # the rename is a change to the directory, not to a file: until the directory itself is
        # flushed, a crash can forget it and leave the old name - or no name - in its place
        step = "published"
        _sync_directory(directory)
    except OSError as exc:
        if handle is not None:
            try:
                os.close(handle)
            except OSError:
                pass
        if temporary is not None and os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise LimitsError("limits_unwritable", _write_refusal(step, exc, directory)) from None
    return dict(stored)


def _corrupt(path, why):
    return None, LimitsError("limits_corrupt", "The stored limits (%s) are not what this server wrote: %s" % (path, why))


def _distrust(path, info):
    """A LimitsError for a file whose ``info`` (what a stat call reports for the limits file at
    ``path``) is anything but a regular file this user alone may read and write, of at most
    ``MAX_FILE_BYTES``; None when nothing is wrong with it."""
    if not stat.S_ISREG(info.st_mode):
        return LimitsError("limits_unsafe", "The limits file (%s) is not a regular file." % path)
    if os.name == "posix":
        if info.st_uid != os.getuid():
            return LimitsError("limits_unsafe", "The limits file (%s) is owned by another user." % path)
        if stat.S_IMODE(info.st_mode) & 0o077:
            return LimitsError("limits_unsafe", "The limits file (%s) is readable or writable by other users "
                                                 "(mode %o)." % (path, stat.S_IMODE(info.st_mode)))
    if info.st_size > MAX_FILE_BYTES:
        return LimitsError("limits_oversized", "The limits file (%s) is larger than %d bytes." % (path, MAX_FILE_BYTES))
    return None


def _unclosed(path, stored, error, failure):
    """The answer :func:`_read` reached, with a close that failed reported as what it is: a failure of
    the close. A refusal in hand stays a refusal, saying both things; a pair that was read is returned
    beside a refusal of its own, so the caller never spends on a descriptor the process may hold."""
    said = "The limits file (%s) could not be closed (%s): %s" % (path, type(failure).__name__,
                                                                  failure.strerror or failure)
    if error is not None:
        return None, LimitsError(error.code, error.message + " " + said + ".")
    return stored, LimitsError("limits_unsafe", said + ".")


def read(path):
    """(stored pair or None, LimitsError or None). A missing file is (None, None).

    Every check comes before the one it protects: a file that is not this user's
    own is not opened, one that is too large is not parsed, one that is not the
    expected shape is not converted. The name can name another file by the time
    it is opened, so the file is opened without following a link and without
    waiting on anything, and the descriptor is shown to be the file that was
    inspected (same device, same inode) before it is looked at again and read
    through that descriptor: what was inspected is what is read. Opening without
    following a link needs ``os.O_NOFOLLOW``; on a platform without it the file
    is not opened at all, and the pair is refused (``limits_unsafe``).

    The descriptor is closed before anything is made of what it held, and a
    close that reports an error is reported as that: the pair that was read is
    still returned, beside a refusal saying the close failed, and a refusal
    already in hand keeps its code and message with the close failure added to
    it. Nothing escapes as a bare ``OSError``, and no answer is replaced by one.
    """
    stored, error, failure = _read(path)
    if failure is None:
        return stored, error
    return _unclosed(path, stored, error, failure)


def _read(path):
    """(stored pair or None, LimitsError or None, the ``OSError`` the close reported or None)."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None, None, None
    except OSError as exc:
        return None, LimitsError("limits_unsafe", "The limits file (%s) could not be inspected (%s)."
                                 % (path, type(exc).__name__)), None
    error = _distrust(path, info)
    if error is not None:
        return None, error, None
    if _NOFOLLOW is None:
        # The name could be a link by the time it is opened, and this platform has no rule against
        # following one: reading it anyway would be a promise the module cannot keep.
        return None, LimitsError("limits_unsafe", "The limits file (%s) is not read on a platform without "
                                 "os.O_NOFOLLOW: a name that could be a link by the time it is opened cannot be "
                                 "trusted, so the file is refused rather than read without that rule." % path), None
    try:
        descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        return None, LimitsError("limits_unsafe", "The limits file (%s) could not be read (%s)."
                                 % (path, type(exc).__name__)), None
    raw, error = None, None
    try:
        opened = os.fstat(descriptor)
        # The name was inspected before it was opened; between the two it can name another file.
        # A descriptor that is not the file that was inspected is not that file, whatever its own
        # mode says: the checks below are about the inspected one, so the identity is compared here,
        # before anything is made of the bytes.
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            error = LimitsError("limits_unsafe", "The limits file (%s) changed between the inspection "
                                                 "and the open, so it is not read." % path)
        else:
            error = _distrust(path, opened)
            if error is None:
                with open(descriptor, "rb", closefd=False) as handle:
                    raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        error = LimitsError("limits_unsafe", "The limits file (%s) could not be read (%s)."
                            % (path, type(exc).__name__))
    failure = _close(descriptor)
    if error is not None:
        return None, error, failure
    stored, error = _parse(path, raw)
    return stored, error, failure


def _parse(path, raw):
    """(stored pair or None, LimitsError or None) of the bytes read from the file at ``path``."""
    if len(raw) > MAX_FILE_BYTES:
        return None, LimitsError("limits_oversized", "The limits file (%s) is larger than %d bytes." % (path, MAX_FILE_BYTES))
    try:
        stored = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _corrupt(path, "not JSON")
    if not isinstance(stored, dict) or sorted(stored) != sorted(FIELDS):
        return _corrupt(path, "the keys are not exactly %s" % ", ".join(FIELDS))
    if stored["version"] != LIMITS_VERSION or not isinstance(stored["version"], int) or isinstance(stored["version"], bool):
        return _corrupt(path, "unknown version %r" % (stored["version"],))
    if stored["currency"] not in CURRENCIES:
        return _corrupt(path, "unknown unit %r" % (stored["currency"],))
    send_field, daily_field = fields(stored["currency"])
    try:
        send_text = _canonical(stored["max_send"], stored["currency"], send_field)
        daily_text = _canonical(stored["max_daily"], stored["currency"], daily_field)
    except LimitsError as exc:
        return _corrupt(path, exc.message)
    if send_text != stored["max_send"] or daily_text != stored["max_daily"]:
        return _corrupt(path, "the amounts are not written in the 8-place form this server writes")
    if isinstance(stored["updated"], bool) or not isinstance(stored["updated"], int) or stored["updated"] < 0:
        return _corrupt(path, "updated is not a timestamp")
    # The stored text alone cannot say what a dollar buys: the conversion needs the price held NOW,
    # and that belongs to the payment layer (pair() at the held price), not to the read of the file.
    # So the file's own rules are checked here - the grammar, and the day at least the payment, both
    # in the file's own unit - and no price is made up to convert at.
    try:
        send_units = to_units(send_text, stored["currency"], send_field)
        daily_units = to_units(daily_text, stored["currency"], daily_field)
    except LimitsError as exc:
        return _corrupt(path, exc.message)
    if daily_units < send_units:
        return _corrupt(path, "the day's limit is below the payment's limit")
    return stored, None
