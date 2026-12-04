"""Price discovery for MAZA - the D19 ladder, ported for an on-demand caller.

Source of truth: the product family's own price module
(``walletbench/price.py``, design decision D19: "have Maza price
discovery come from freixlite and coinmarketcap info if needed"). Nothing
here is inherited from chain code - every number is the product family's
own engineering choice. This port keeps its ladder and states its one
difference from it in the last bullet:

* SCOPE: this module holds and refreshes a quote and nothing else - it
  spends, signs, sets fees and confirms nothing. Two things read it:
  agents, for display (``get_price``, ``convert``); and the spend limits
  when they are stated in dollars, which are converted at the held quote
  each time a payment is checked (``limits.py``). With no quote held, or
  with one marked stale, such a server makes no payment
  (``limits_unpriced``). A limit is converted; a payment's amount is
  whatever the caller asked for.
* PRIMARY: FreiXLite's MAZA markets read through FreiExchange's public
  API (``/v2/summary``); among the venue's MAZA pairs the largest 24h base
  volume wins and a zero-volume pair never wins while any MAZA pair
  trades. USD LEG: ``usd = last x CoinMarketCap's USD for the quote
  currency`` (CMC ids MAZA 164, BTC 1, LTC 2). FALLBACK: when the venue
  is unreachable or has no trading MAZA pair, CoinMarketCap's own MAZA
  quote (its keyless web feed, or the official API when a key is set).
* FAIL CLOSED: no source -> ``price: null``. A non-mainnet network is
  never priced (testnet coins have no market).
* Values are bounded (``PARSE_VALUE_CAP``), a product that still exceeds
  the cap is skipped like a missing dollar leg, amounts are 8-decimal
  strings, never floats.
* A wallet/agent request is answered from what is held; at most one
  refresh round runs at a time (FreiXLite bans abusive polling), and a
  request never waits behind another caller's round.
* A stamp from the future is unmeasurable: such a quote is dropped,
  never shown as fresh.
* Each source is read again once its own interval has passed (the venue
  every 60 seconds, the dollar rates every 600), not because the other one
  was due. An attempt counts even when it fails, so a dead source is not
  asked again on every call.
* A STALE QUOTE IS LOOKED AT, NOT CONVERTED AT: a quote ``STALE_AFTER_S``
  (fifteen minutes) old or older stays on display, with its age and
  ``stale`` true, for as long as it is held; nothing is converted with it.
  The age is compared unrounded, so 899.9 s is fresh and 900 s is not.
  :func:`conversion_refusal` is the one rule - the spend limits and the
  ``convert`` tool each ask it, and refuse while it gives a reason (the
  operator's decision of 2026-11-30). The refusal explains the other choice
  as the operator asked ("15 minutes, then refuse but explain the meaning of
  the other choice"): a fresh quote from ``get_price``, or a dollar limit
  restated in coins with the two ``MAZA_MCP_MAX_*_MAZA`` switches, which
  needs no price; there is no pinned price. A limit stated in MAZA coins is
  not converted at all, so a stale quote does not touch it.
* ONE DIFFERENCE from the reference: a venue round that answers but holds
  no MAZA pair drops the pairs held before it at once and the call falls
  to CoinMarketCap's own quote; the reference keeps the old pairs until
  they age out. A venue round that FAILS keeps them, as the reference does.
"""

import threading
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from . import http

BASE_SYMBOL = "MAZA"
CMC_IDS: Dict[str, int] = {"MAZA": 164, "BTC": 1, "LTC": 2}
EXCHANGE_SUMMARY_URL = "https://api.freiexchange.com/v2/summary"
CMC_OFFICIAL_URL = "https://pro-api.coinmarketcap.com/v2/cryptocurrency/quotes/latest"
CMC_WEB_URL = "https://api.coinmarketcap.com/data-api/v3/cryptocurrency/detail"

EXCHANGE_TTL_S = 60
CMC_TTL_S = 600
STALE_AFTER_S = 900
MAX_AGE_S = 24 * 3600
FETCH_TIMEOUT_S = 4
PARSE_VALUE_CAP = Decimal("1e15")


class Pair(NamedTuple):
    name: str
    base: str
    quote: str
    last: Decimal
    base_volume: Decimal


def _positive(value) -> Optional[Decimal]:
    """Decimal from a JSON number or numeric string; None unless finite and
    strictly positive. Booleans and NaN/inf never become money."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and 0 < number <= PARSE_VALUE_CAP else None


def _non_negative(value) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and 0 <= number <= PARSE_VALUE_CAP else None


def text(value: Decimal) -> str:
    """Wire form: 8 decimal places, HALF_UP, a decimal string."""
    return format(value.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP), "f")


def parse_pairs(payload, base=BASE_SYMBOL) -> List[Pair]:
    """Trading markets for ``base``, best 24h volume first. Only rows with a
    strictly positive 24h base volume count: a zero-volume row is a stale
    quote, a malformed row is not trusted. Ties break by name."""
    if not isinstance(payload, list):
        return []
    pairs: List[Pair] = []
    for row in payload:
        if not isinstance(row, dict) or row.get("base_currency") != base:
            continue
        quote = row.get("quote_currency")
        if not isinstance(quote, str) or not quote:
            continue
        quote = quote.upper()
        last = _positive(row.get("last_price"))
        volume = _non_negative(row.get("base_volume"))
        if last is None or volume is None or volume <= 0:
            continue
        name = row.get("trading_pairs")
        if not isinstance(name, str) or not name:
            name = "%s_%s" % (base, quote)
        pairs.append(Pair(name, base, quote, last, volume))
    pairs.sort(key=lambda pair: (-pair.base_volume, pair.name))
    return pairs


def parse_cmc_official(payload) -> Dict[str, Decimal]:
    """{symbol: usd} from the official quotes/latest response."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return {}
    quotes: Dict[str, Decimal] = {}
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        quote = entry.get("quote")
        usd = quote.get("USD") if isinstance(quote, dict) else None
        price = _positive(usd.get("price")) if isinstance(usd, dict) else None
        symbol = entry.get("symbol")
        if isinstance(symbol, str) and price is not None:
            quotes[symbol.upper()] = price
    return quotes


def parse_cmc_web(payload) -> Dict[str, Decimal]:
    """{symbol: usd} from ONE data-api detail response (the keyless feed
    CoinMarketCap's own site reads)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return {}
    stats = data.get("statistics")
    price = _positive(stats.get("price")) if isinstance(stats, dict) else None
    symbol = data.get("symbol")
    if isinstance(symbol, str) and price is not None:
        return {symbol.upper(): price}
    return {}


def cmc_quotes(fetch: Callable, api_key: str = "", timeout: float = FETCH_TIMEOUT_S,
               mono: Callable[[], float] = time.monotonic) -> Tuple[Dict[str, Decimal], str, str]:
    """USD quotes -> ({symbol: usd}, mode, reason). mode is "official" when a
    key is configured (it rides the X-CMC_PRO_API_KEY header, never a URL)
    or "web". ``reason`` names what failed, if any ("partial" when only
    some symbols answered)."""
    ids = ",".join(str(cmc_id) for cmc_id in CMC_IDS.values())
    if api_key:
        ok, payload, _status, why = fetch("%s?id=%s&convert=USD" % (CMC_OFFICIAL_URL, ids), timeout,
                                          {"X-CMC_PRO_API_KEY": api_key})
        quotes = parse_cmc_official(payload) if ok else {}
        if quotes:
            return quotes, "official", ""
        return {}, "official", why or "no_quote"
    quotes: Dict[str, Decimal] = {}
    reason = ""
    answered = set()
    # Three small requests share ONE bounded budget so a dead upstream can
    # never hold a caller for three full timeouts.
    deadline = mono() + 2 * timeout
    for symbol, cmc_id in CMC_IDS.items():
        left = deadline - mono()
        if left <= 0:
            reason = reason or "timeout"
            break
        ok, payload, _status, why = fetch("%s?id=%d" % (CMC_WEB_URL, cmc_id), min(timeout, left), {})
        if not ok:
            reason = why
            continue
        got = parse_cmc_web(payload)
        if not got:
            reason = "no_quote"
            continue
        quotes.update(got)
        answered.update(got)
    if quotes:
        gap = [symbol for symbol in CMC_IDS if symbol not in answered]
        return quotes, "web", "partial" if gap else ""
    return {}, "web", reason or "no_quote"


def _fetch_json(url, timeout, headers):
    """Default fetch adapter: (ok, payload, status, reason)."""
    return http.fetch_json(url, timeout, headers={**headers, "User-Agent": _user_agent()})


_USER_AGENT = None


def _user_agent():
    global _USER_AGENT
    if _USER_AGENT is None:
        from . import USER_AGENT

        _USER_AGENT = USER_AGENT + " (price display; github.com/SamiAhmed7777/maza-mcp)"
    return _USER_AGENT


def _result(usd, source, pair, quote_usd, at, now, attempts) -> Dict[str, Any]:
    # The age is compared UNROUNDED and at the line itself: a quote 900.9 s old truncated to 900
    # used to read as fresh, and a quote exactly 900 s old used to be converted at. The displayed
    # age is the whole seconds below it, for a reader; the decision is the raw age.
    raw_age = max(0.0, now - at) if at else 0.0
    return {
        "price": {
            "usd": text(usd) if usd is not None else None,
            "source": source,
            "pair": pair.name if pair else None,
            "last": text(pair.last) if pair else None,
            "quote": pair.quote if pair else None,
            "quote_usd": text(quote_usd) if quote_usd is not None else None,
            "updated_at": int(at) if at else None,
            "age_s": int(raw_age),
            "stale": raw_age >= STALE_AFTER_S,
        },
        "attempts": attempts,
    }


class PriceCache:
    """Snapshot cache with single-flight refresh (the request path of that ladder).

    ``serve()`` answers from what is held and starts at most ONE
    background round when a TTL has expired; it never waits. ``snapshot()``
    refreshes first (a round it starts itself, bounded by the fetch
    timeouts) and then answers - the call an on-demand MCP tool makes.
    The lock guards bookkeeping only, never a network call.
    """

    def __init__(self, fetch=None, cmc_api_key="", clock=time.time, mono=time.monotonic):
        self._fetch = fetch or _fetch_json
        self._api_key = cmc_api_key or ""
        self._clock = clock
        self._mono = mono
        self._lock = threading.Lock()
        self._refreshing = False
        self._exchange_at = 0.0
        self._exchange_try = 0.0
        self._pairs: List[Pair] = []
        self._exchange_reason = "not_fetched"
        self._cmc_at: Dict[str, float] = {}
        self._cmc_try = 0.0
        self._cmc: Dict[str, Decimal] = {}
        self._cmc_reason = "not_fetched"

    @staticmethod
    def _overdue(now, stamp, ttl):
        """True ``ttl`` seconds after the last attempt. A stamp from the
        FUTURE counts too (the clock stepped backwards)."""
        elapsed = now - stamp
        return elapsed < 0 or elapsed >= ttl

    @staticmethod
    def _held(now, at):
        """A value younger than MAX_AGE_S. A stamp from the future is NOT
        held: an old quote must never read as brand new."""
        return bool(at) and 0 <= now - at <= MAX_AGE_S

    def _due_locked(self, now):
        return (self._overdue(now, self._exchange_try, EXCHANGE_TTL_S)
                or self._overdue(now, self._cmc_try, CMC_TTL_S))

    def _elect(self):
        with self._lock:
            if self._refreshing or not self._due_locked(self._clock()):
                return False
            self._refreshing = True
            return True

    def _exchange_round(self):
        return self._fetch(EXCHANGE_SUMMARY_URL, FETCH_TIMEOUT_S, {})

    def _cmc_round(self):
        return cmc_quotes(self._fetch, self._api_key, FETCH_TIMEOUT_S, self._mono)

    def _round(self):
        """One refresh round, for a caller that won the election. Each
        source is read again only when ITS OWN TTL has run out: the venue
        once a minute, the dollar rates once every CMC_TTL_S. The attempt
        stamps move first (under the lock, from the last ATTEMPT: a dead
        upstream is retried once per TTL, not on every request); the
        fetches run with NO lock held, so a slow upstream never blocks a
        reader; what came back is swapped in under the lock. One source
        failing must not starve the other."""
        with self._lock:
            now = self._clock()
            exchange_due = self._overdue(now, self._exchange_try, EXCHANGE_TTL_S)
            cmc_due = self._overdue(now, self._cmc_try, CMC_TTL_S)
            if exchange_due:
                self._exchange_try = now
            if cmc_due:
                self._cmc_try = now
        exchange = None
        cmc = None
        if exchange_due:
            try:
                exchange = self._exchange_round()
            except Exception:  # a broken adapter must not wedge the cache
                exchange = (False, None, None, "unreachable")
        if cmc_due:
            try:
                cmc = self._cmc_round()
            except Exception:
                cmc = ({}, "web", "unreachable")
        with self._lock:
            self._refreshing = False
            if exchange is not None:
                ok, payload, _status, reason = exchange
                if ok:
                    self._pairs = parse_pairs(payload)
                    self._exchange_at = now if self._pairs else 0.0
                    self._exchange_reason = "" if self._pairs else "no_trading_pair"
                else:
                    self._exchange_reason = reason or "unreachable"
            if cmc is not None:
                quotes, _mode, reason = cmc
                if quotes:
                    # Each rate remembers when IT was fetched; a rate older
                    # than MAX_AGE_S is never used again.
                    for symbol, rate in quotes.items():
                        self._cmc[symbol] = rate
                        self._cmc_at[symbol] = now
                    self._cmc_reason = reason
                else:
                    self._cmc_reason = reason or "no_quote"
        return exchange, cmc

    def _build_locked(self):
        now = self._clock()
        attempts = [
            "freixlite:" + (self._exchange_reason or "ok"),
            "coinmarketcap:" + (self._cmc_reason or "ok"),
        ]
        if self._held(now, self._exchange_at):
            # 1 + 2: the venue's price through the dollar leg. A pair whose
            # quote currency has no LIVE dollar price is skipped in favour
            # of a trading pair that can be priced.
            for pair in self._pairs:
                leg_at = self._cmc_at.get(pair.quote, 0.0)
                if not self._held(now, leg_at):
                    continue
                converted = pair.last * self._cmc[pair.quote]
                if converted > PARSE_VALUE_CAP:
                    continue
                # The age is that of the oldest input: the pair, and THAT
                # rate's own fetch time.
                return _result(converted, "freixlite", pair, self._cmc[pair.quote],
                               min(self._exchange_at, leg_at), now, attempts)
            # No dollar leg at all: quote the best trading pair in its own
            # currency rather than inventing a conversion.
            return _result(None, "freixlite", self._pairs[0], None, self._exchange_at, now, attempts)
        # 3: nothing usable from the venue - CoinMarketCap's own quote.
        maza_at = self._cmc_at.get(BASE_SYMBOL, 0.0)
        if self._held(now, maza_at):
            return _result(self._cmc[BASE_SYMBOL], "coinmarketcap", None, None, maza_at, now, attempts)
        # 4: no source. Never a number.
        return {"price": None, "reason": "; ".join(attempts), "attempts": attempts}

    def snapshot(self):
        """The on-demand call: refresh first when a TTL has expired (waiting
        only for a round it starts itself), then answer."""
        if self._elect():
            self._round()
        with self._lock:
            return self._build_locked()

    def serve(self):
        """The request path: what is held, right now. Starts ONE background
        round when a TTL has expired and does not wait for it."""
        with self._lock:
            answer = self._build_locked()
            start = False
            if not self._refreshing and self._due_locked(self._clock()):
                self._refreshing = True
                start = True
        if start:
            try:
                threading.Thread(target=self._round, name="maza-price-refresh", daemon=True).start()
            except Exception:
                with self._lock:  # release the election or no round could ever run
                    self._refreshing = False
        return answer


def quote_for_network(cache: Optional[PriceCache], network: str) -> Dict[str, Any]:
    """A price for ``network`` or a fail-closed answer. Testnet and unknown
    networks return no price at all: their coins have no market."""
    if cache is None:
        return {"price": None, "reason": "price feeds disabled on this server", "attempts": []}
    if network != "main":
        return {"price": None, "reason": "no market for the %s network" % network, "attempts": []}
    return cache.snapshot()


def _stale_reason(age) -> str:
    """Why a quote at or past the line is not converted at, and what the other choice is.

    The operator's instruction, verbatim: "15 minutes, then refuse but explain the meaning of the
    other choice". A refusal that only says "too old" leaves the reader with nothing to do, so this
    one names both ways forward and how to take each, and says what is NOT one: this server holds no
    pinned or overridden price, and a stale quote is never converted at. Both gates below return
    this same sentence, and both callers (the dollar limits and ``convert``) pass it on unchanged.
    """
    return ("the price held is %s s old, and only a price younger than %s s is converted at. The "
            "other choice is a FRESH quote: get_price asks the feeds now (the venue is retried every "
            "%d s and the dollar rates every %d s, and a round that answers replaces this one), so ask "
            "again once a fresh quote is held. A dollar limit has a second way round that needs no "
            "price at all: state it in coins with MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA "
            "(or set_spend_limits with max_send_maza and max_daily_maza). There is no pinned price to "
            "convert at: this server holds no override, and a stale quote is never converted at."
            % (age, STALE_AFTER_S, EXCHANGE_TTL_S, CMC_TTL_S))


def conversion_refusal(price: Dict[str, Any]) -> Optional[str]:
    """Why a held quote may not be converted at, or ``None`` when it may.

    A quote may be LOOKED at for as long as it is held; nothing is converted
    with a STALE one. Its last trade may be long behind the market, and a
    dollar limit or a conversion built on it would misstate what a payment
    costs. ``STALE_AFTER_S`` is the line (the operator's decision: fifteen
    minutes, then refuse). Two callers: the spend limits when they are stated
    in dollars (``tools.MazaTools.refresh_limits``) and the ``convert`` tool -
    each refuses and passes this reason on. ``get_price`` is not a caller: it
    shows the quote with its age.

    ``price`` is the ``price`` object of what :meth:`PriceCache.snapshot`
    returned. A quote marked stale gives its reason; so does one that carries
    no staleness mark at all, which is not read as fresh; and so does one whose
    own ``age_s`` is at or past the line even when its mark says fresh, so the
    rule holds for a quote assembled by a caller as well as one from the cache.
    """
    mark = price.get("stale")
    if mark is not False:
        if mark is not True:
            return "the price held carries no staleness mark, so it is not read as fresh"
        return _stale_reason(price.get("age_s"))
    age = price.get("age_s")
    if not isinstance(age, bool) and isinstance(age, (int, float)) and age >= STALE_AFTER_S:
        return _stale_reason(age)
    # A fresh quote can still carry no dollar value: the venue's MAZA/BTC pair with no live BTC/USD
    # leg is quoted for display only (price.py answers usd=None there). Nothing is converted at it -
    # a dollar limit built on a missing leg would be a guess - so it is refused with its own reason.
    usd = price.get("usd")
    if usd is None:
        return ("the price held has no dollar value (the quote had no live dollar leg), so nothing is "
                "converted at it")
    if str(usd) == "0.00000000":
        return "the price held is zero, so nothing is converted at it"
    return None
