"""Money helpers: decimal strings in, integer satoshis inside.

Rules that hold everywhere in this package:

* 1 MAZA = 100,000,000 satoshis (COIN), as in MazaCore (src/amount.h).
* JSON floats are never trusted with money. Tool arguments are parsed with
  :func:`to_sats`, which accepts a decimal STRING (preferred), an int or a
  float, and rejects NaN, infinities, negatives, exponents, thousands
  separators and more than 8 decimal places.
* Amounts leave the server as 8-decimal strings (``from_sats``), never floats.
* The consensus money range is enforced: 0 < amount <= MAX_MONEY
  (MazaCore src/amount.h:27, ``MAX_MONEY = 2400000000 * COIN``).
"""

import math
import re
from decimal import Decimal, InvalidOperation

COIN = 100_000_000
DECIMALS = 8
MAX_MONEY_SATS = 2_400_000_000 * COIN

# Plain decimal only: ASCII digits, optional fraction of 1..8 digits. No sign, no
# exponent, no commas, no whitespace inside (the caller strips the ends), and no
# look-alike Unicode digits (re.ASCII: "\d" would otherwise match "１２").
_DECIMAL_RE = re.compile(r"^[0-9]{1,10}(?:\.([0-9]{1,8}))?$")

MAX_SUPPLY_MAZA = "2400000000"


class MoneyError(ValueError):
    """A value that cannot be an amount of MAZA."""


def to_sats(value, field="amount", allow_zero=False):
    """Parse an amount of MAZA into integer satoshis.

    ``value`` is a decimal string ("12.5"), an int (whole MAZA) or a float
    (accepted for convenience, converted through its shortest repr - JSON
    clients often send numbers). Booleans, None, NaN, inf, negatives, zero
    (unless ``allow_zero``), exponents and more than 8 decimals raise
    :class:`MoneyError`.
    """
    if isinstance(value, bool) or value is None:
        raise MoneyError("%s must be a decimal number of MAZA, got %r" % (field, type(value).__name__))
    if isinstance(value, float):
        if not math.isfinite(value):
            raise MoneyError("%s must be a finite number" % field)
        text = repr(value)
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise MoneyError("%s must be a finite number" % field)
        text = format(value, "f")
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise MoneyError("%s must be a decimal number of MAZA, got %s" % (field, type(value).__name__))
    if not _DECIMAL_RE.match(text):
        raise MoneyError(
            "%s must be a plain decimal with at most 8 decimal places (e.g. \"12.5\"), got %r" % (field, text[:40])
        )
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise MoneyError("%s is not a decimal number: %r" % (field, text[:40]))
    sats = int(number.scaleb(DECIMALS))
    if sats < 0:
        raise MoneyError("%s must not be negative" % field)
    if sats == 0 and not allow_zero:
        raise MoneyError("%s must be greater than zero" % field)
    if sats > MAX_MONEY_SATS:
        raise MoneyError("%s exceeds the maximum money supply (%s MAZA)" % (field, MAX_SUPPLY_MAZA))
    return sats


def coins_to_sats(value, field="amount"):
    """Convert a daemon-reported coin amount (a JSON float such as 48.9999)
    to integer satoshis.

    MazaCore prints amounts with exactly 8 decimals; Python's shortest float
    repr recovers that decimal for every amount below 67,108,864 MAZA (2**26).
    Above it a double's step is wider than a satoshi, so the JSON number
    itself no longer carries satoshi precision and the result can differ by up
    to one double step: 48 satoshis (0.00000048 MAZA) at the top of the money
    range, as measured. The decimal is scaled to satoshis; non-finite values
    are refused.
    """
    if isinstance(value, bool) or value is None:
        raise MoneyError("%s missing" % field)
    try:
        number = Decimal(repr(float(value)))
    except (TypeError, ValueError, InvalidOperation):
        raise MoneyError("%s is not a number: %r" % (field, value))
    if not number.is_finite():
        raise MoneyError("%s is not finite" % field)
    return int(number.quantize(Decimal(1).scaleb(-DECIMALS)).scaleb(DECIMALS).to_integral_value())


def from_sats(sats):
    """Canonical wire form: a decimal string with exactly 8 decimal places."""
    if isinstance(sats, bool) or not isinstance(sats, int):
        raise MoneyError("sats must be an int, got %s" % type(sats).__name__)
    sign = "-" if sats < 0 else ""
    whole, frac = divmod(abs(int(sats)), COIN)
    return "%s%d.%08d" % (sign, whole, frac)


def from_sats_trimmed(sats):
    """Human form for prose: trailing zeros removed, at least two decimals."""
    text = from_sats(sats)
    whole, frac = text.split(".")
    frac = frac.rstrip("0")
    if len(frac) < 2:
        frac = (frac + "00")[:2]
    return "%s.%s" % (whole, frac)
