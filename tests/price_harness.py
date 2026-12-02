"""The stand-ins the two price test modules share: a scripted fetch adapter, a fake wall
clock with a fake monotonic timer, and a gate that holds a fetch call until the test opens
it.  Not a test module: unittest's discovery collects files named test_*.py only."""
import threading

from maza_mcp import price

T = 1_000_000            # the fake wall clock; every stamp below is relative to it
MAZA = 100_000_000
DOWN = (False, None, 0, "unreachable")          # a fetch answer for an unreachable upstream
REFUSED = (False, None, 503, "http_503")
MISSED = (False, None, 404, "http_404")       # a keyless currency the script does not cover


def ok(payload):
    return (True, payload, 200, "")


def row(quote, last, volume, name=None, base="MAZA"):
    """One venue row (FreiExchange's /v2/summary shape)."""
    data = {"base_currency": base, "quote_currency": quote, "last_price": last, "base_volume": volume}
    if name is not None:
        data["trading_pairs"] = name
    return data


def web(symbol, usd):
    """A CoinMarketCap keyless detail answer for one currency."""
    return ok({"data": {"symbol": symbol, "statistics": {"price": usd}}})


class Clock:
    """A wall clock and a monotonic timer the test moves by hand."""

    def __init__(self, now=float(T), tick=100.0):
        self.now, self.tick = now, tick

    def time(self):
        return self.now

    def mono(self):
        return self.tick


class Gate:
    """Holds fetch calls at a door until the test opens it."""

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def hold(self):
        self.entered.set()
        self.release.wait(5)


class Scripted:
    """A fetch adapter. ``exchange`` and ``cmc`` are the answers of the two upstreams - a
    (ok, payload, status, reason) tuple, or an exception class to raise - and ``by_id``
    replaces the CoinMarketCap answer of one currency. Every call is recorded."""

    def __init__(self, exchange, cmc, by_id=None, gate=None):
        self.exchange, self.cmc, self.by_id, self.gate = exchange, cmc, dict(by_id or {}), gate
        self.calls = []

    def __call__(self, url, timeout, headers):
        self.calls.append((url, timeout, dict(headers)))
        if self.gate:
            self.gate.hold()
        if url.startswith(price.EXCHANGE_SUMMARY_URL):
            return self._answer(self.exchange)
        if url.startswith(price.CMC_OFFICIAL_URL):
            return self._answer(self.cmc)
        if url.startswith(price.CMC_WEB_URL):
            answer = self.by_id.get(int(url.rsplit("id=", 1)[1]), self.cmc)
            return self._answer(answer if answer is not None else MISSED)
        raise AssertionError("a request to an unexpected address: %r" % url)

    @staticmethod
    def _answer(answer):
        if isinstance(answer, type) and issubclass(answer, Exception):
            raise answer("upstream gone")
        return answer

    def venue_calls(self):
        return [call for call in self.calls if call[0].startswith(price.EXCHANGE_SUMMARY_URL)]

    def cmc_calls(self):
        return [call for call in self.calls if call[0].startswith(price.CMC_WEB_URL)]
