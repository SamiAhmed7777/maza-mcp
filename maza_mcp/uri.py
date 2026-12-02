"""The canonical MAZA payment URI (``maza:``) - a Python mirror of D14.

The contract is MazaCoin's own desktop-wallet code (MazaCore src/qt/
guiutil.cpp, ``parseBitcoinURI`` lines 146-206 and ``formatBitcoinURI``
lines 221-243), as pinned for the Maza product family by
maza-mobile-wallet/DECISIONS.md **D14** (and mirrored server-side in
walletbench/api.py). This module follows the same rules so that a URI an
agent builds here is the one the desktop and mobile wallets scan:

Parse side
    * scheme ``maza``, case-insensitive; the address part is never
      case-folded.
    * address = everything before the first ``?`` with ONE trailing ``/``
      trimmed.
    * parameters are percent-decoded strictly (bad UTF-8 or a broken
      ``%``-escape rejects the URI) and in order; later duplicates
      overwrite; a literal ``+`` stays a ``+``.
    * ``label`` and ``message`` are carried; ``amount`` follows
      BitcoinUnits::parse (spaces ignored, one ``.``, <= 8 fractional
      digits, digits-only, digit string 1..18 chars; empty = absent).
    * unknown plain parameters are ignored (and reported); an unknown
      ``req-<name>`` rejects the whole URI (``req-label``, ``req-message``
      and ``req-amount`` are the known ones).

Build side (formatBitcoinURI)
    ``maza:<address>``, then ``?amount=<8 decimals, no separators>`` when
    the amount is non-zero, then ``label``, then ``message``; label and
    message are percent-encoded with everything outside the RFC 3986
    unreserved set escaped.

TWO DOCUMENTED DIVERGENCES, both the same as D14's and both stricter:
    1. ``maza://``: MazaCore's normalizer replaces 11 characters against a
       7-character prefix (``uri.replace(0, 11, "maza:")``, guiutil.cpp:215),
       which slices the first four characters off the address. Exactly the
       7-character prefix is stripped here.
    2. Signed amounts: BitcoinUnits hands the digit string to
       ``QString::toLongLong``, which accepts a leading sign. Digits only.

This module never blesses an ADDRESS - the caller validates it
structurally (addresses.inspect) and, for sends, with the node.
"""

from urllib.parse import quote

from .money import MAX_MONEY_SATS, MoneyError

SCHEME = "maza"
_IGNORED_IN_AMOUNT = (" ", "\u2009", "\u202f")  # space, thin space, narrow no-break space


class UriError(ValueError):
    """A string that is not a valid maza: payment URI."""


def _hexval(byte):
    if 48 <= byte <= 57:  # 0-9
        return byte - 48
    if 97 <= byte <= 102:  # a-f
        return byte - 97 + 10
    if 65 <= byte <= 70:  # A-F
        return byte - 65 + 10
    return -1


def strict_percent_decode(raw):
    """Percent-decode ``raw`` exactly; None when malformed.

    A ``%`` must be followed by two hex digits, and the decoded bytes
    must be valid UTF-8. A ``+`` is literal (it is not a space): Qt and
    the walletbench mirror both leave it alone.
    """
    data = raw.encode("utf-8")
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        byte = data[i]
        if byte == 37:  # '%'
            if i + 2 >= n:
                return None
            high, low = _hexval(data[i + 1]), _hexval(data[i + 2])
            if high < 0 or low < 0:
                return None
            out.append(high * 16 + low)
            i += 3
        else:
            out.append(byte)
            i += 1
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return None


def uri_amount_to_sats(value):
    """BitcoinUnits::parse(BTC) rules -> satoshis, or None when invalid.

    An empty value is refused, as the desktop wallet refuses it (it treats
    an empty ``amount=`` as no amount). A value made only of ignored spaces
    is 0, there as here.
    """
    if not value:
        return None
    cleaned = "".join(char for char in value if char not in _IGNORED_IN_AMOUNT)
    if cleaned.count(".") > 1:
        return None
    dot = cleaned.find(".")
    whole, frac = (cleaned, "") if dot < 0 else (cleaned[:dot], cleaned[dot + 1:])
    if len(frac) > 8:
        return None
    digits = whole + frac.ljust(8, "0")
    if not digits or len(digits) > 18:
        return None
    if not all("0" <= char <= "9" for char in digits):
        return None
    return int(digits)


def format_uri(address, amount_sats=None, label=None, message=None):
    """formatBitcoinURI: the string the desktop wallet would emit.

    ``amount_sats`` is a whole number of satoshis in (0, MAX_MONEY]; 0 is the
    absence of an amount, as it is on the parse side. A negative, above-supply
    or non-integer amount raises :class:`UriError`: this side never emits a
    payment request that :func:`parse_uri` itself would reject.
    """
    text = "%s:%s" % (SCHEME, address)
    count = 0
    if amount_sats is not None:
        if isinstance(amount_sats, bool) or not isinstance(amount_sats, int):
            raise UriError("amount must be a whole number of satoshis, got %r" % (amount_sats,))
        if amount_sats < 0:
            raise UriError("amount must be a positive number of satoshis, got %d" % amount_sats)
        if amount_sats > MAX_MONEY_SATS:
            raise UriError("amount %d satoshis exceeds the maximum money supply" % amount_sats)
    if amount_sats:
        from .money import from_sats

        text += "?amount=" + from_sats(amount_sats)
        count += 1
    if label:
        text += "%slabel=%s" % ("?" if count == 0 else "&", quote(label, safe=""))
        count += 1
    if message:
        text += "%smessage=%s" % ("?" if count == 0 else "&", quote(message, safe=""))
    return text


def parse_uri(text):
    """Parse a maza: URI (see the module docstring for the contract).

    -> {"uri", "address", "amount_sats", "label", "message", "ignored_keys"}
    ``amount_sats`` is None when the URI carries no (or an empty) amount.
    Raises :class:`UriError` for anything the wallets reject.
    """
    if not isinstance(text, str) or not text.strip():
        raise UriError("URI is empty")
    uri = text.strip()
    lower = uri.lower()
    if lower.startswith("maza://"):
        rest = uri[7:]  # the 7-character prefix, never upstream's 11
    elif lower.startswith("maza:"):
        rest = uri[5:]
    else:
        raise UriError("URI scheme must be %s: (or %s://), got %r" % (SCHEME, SCHEME, uri.split(":", 1)[0][:20]))
    question = rest.find("?")
    path = rest if question < 0 else rest[:question]
    query = None if question < 0 else rest[question + 1:]
    if path.endswith("/"):
        path = path[:-1]  # one trailing '/' trimmed (guiutil.cpp:154)
    if not path:
        raise UriError("URI has no address")
    result = {
        "uri": uri,
        "address": path,
        "amount_sats": None,
        "label": None,
        "message": None,
        "ignored_keys": [],
    }
    if query is None:
        return result
    for item in query.split("&"):
        if not item:
            continue
        eq = item.find("=")
        raw_key = item if eq < 0 else item[:eq]
        raw_value = "" if eq < 0 else item[eq + 1:]
        key = strict_percent_decode(raw_key)
        value = strict_percent_decode(raw_value)
        if key is None or value is None:
            raise UriError("malformed percent-encoding in %r" % item[:40])
        required = key.startswith("req-")
        if required:
            key = key[4:]
        if key == "amount":
            if value:
                sats = uri_amount_to_sats(value)
                if sats is None:
                    raise UriError("amount %r is not a plain decimal with at most 8 places" % value[:40])
                if sats > MAX_MONEY_SATS:
                    raise UriError("amount exceeds the maximum money supply")
                result["amount_sats"] = sats
        elif key in ("label", "message"):
            result[key] = value  # later duplicates overwrite
        elif required:
            raise UriError("required parameter %r is not supported" % ("req-" + key))
        else:
            result["ignored_keys"].append(key)
    return result


__all__ = ["UriError", "SCHEME", "format_uri", "parse_uri", "strict_percent_decode", "uri_amount_to_sats", "MoneyError"]
