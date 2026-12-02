"""The stand-ins the two server-level limit test modules share: a price object that serves
what it is told and fetches nothing, a demo server with its limits in dollars or in coins, a
payment, and the path of the stored pair. Not a test module: unittest's discovery collects
files named test_*.py only.

``test_limit_tool.py`` holds a dollar limit as the server applies it, a server with no price,
where the tool that changes the limits is listed, and what the configuration refuses;
``test_limit_changes.py`` the changes that tool makes and the stored pair they live in. The
two were one file of 36,995 characters, past the 30,000 a review packet holds per file."""

import copy
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import limits  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402


PRICE = "0.0025"  # USD per MAZA: 100 MAZA to the quarter
QUARTER, HALF, FIVE, TWENTY, TEN_CENTS = (100 * COIN, 200 * COIN, 2000 * COIN, 8000 * COIN, 40 * COIN)


class Prices:
    """Stands in for price.PriceCache on the request path: serves what it is told."""

    def __init__(self, usd=PRICE, age=5, stale=False, reason=None):
        self.quote = {"price": None if usd is None else {
            "usd": usd, "source": "freixlite", "pair": "MAZA/BTC", "last": "1.00000000", "quote": "BTC",
            "quote_usd": usd, "updated_at": 1_730_000_000, "age_s": age, "stale": stale},
            "reason": reason or ("no source answered" if usd is None else ""),
            "attempts": ["freixlite:ok", "coinmarketcap:ok"]}
        self.served = 0

    def serve(self):
        self.served += 1
        return copy.deepcopy(self.quote)

    def snapshot(self):
        return self.serve()


def server(send="0.25", daily="0.50", prices=None, audit=False, **extra):
    """A mainnet-shaped demo server with sending on and its limits in dollars."""
    state_dir = tempfile.mkdtemp(prefix="maza-mcp-limit-tool-")
    config = Config(mode="demo", state_dir=state_dir, price_enabled=True, audit_enabled=audit,
                    allow_send=True, max_send_usd=send, max_daily_usd=daily, **extra)
    config.validate()
    return MazaTools(config, prices=prices if prices is not None else Prices())


def coin_server(send="10", daily="20", prices=None, **extra):
    """The same server with its limits stated in coins."""
    state_dir = tempfile.mkdtemp(prefix="maza-mcp-limit-tool-")
    config = Config(mode="demo", state_dir=state_dir, price_enabled=False, audit_enabled=False,
                    allow_send=True, max_send_maza=send, max_daily_maza=daily, **extra)
    config.validate()
    return MazaTools(config, prices=prices)


def payment(tools, amount, key="pay-0001"):
    return tools.handle("send", {"to_address": tools.backend.bob, "amount_maza": amount, "idempotency_key": key})


def limits_path(tools):
    return os.path.join(tools.config.state_dir, limits.LIMITS_FILENAME)

