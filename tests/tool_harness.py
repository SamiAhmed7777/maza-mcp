"""Servers on demand for the two test modules that read the tools' refusals and the plumbing under
them (test_tool_refusals.py, test_tool_plumbing.py): a demo server built from Config fields, the
same server with sending on, a node that cannot answer, a mainnet-shaped rpc server whose node is
a stand-in, and three readers that turn an escaped exception into a value. Not a test module:
unittest's discovery collects files named test_*.py only.
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import addresses  # noqa: E402
from maza_mcp.backends import BackendError  # noqa: E402
from maza_mcp.backends.mazad import MazadBackend  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402


def make_tools(network="main", prices=None, **switches):
    """A demo server; `switches` are Config fields (state_dir, allow_send, allow_to, ...)."""
    fields = dict(mode="demo", network=network, state_dir=tempfile.mkdtemp(prefix="maza-mcp-tool-harness-"),
                  price_enabled=prices is not None, audit_enabled=False)
    fields.update(switches)
    config = Config(**fields)
    config.validate()
    return MazaTools(config, prices=prices)


def capped(**switches):
    """The same server with sending on: 10 MAZA per payment and per day, unless `switches` say."""
    fields = dict(allow_send=True, max_send_maza="10", max_daily_maza="10")
    fields.update(switches)
    return make_tools(**fields)


def refuse(*args, **kwargs):
    """A backend call whose node cannot answer."""
    raise BackendError("node_unreachable", "The test node is not answering.")


def answered(tools, name, args):
    """What handle() answers, or {"escaped": ...} when an exception came through it instead, so a
    test reads a wrong answer instead of crashing on it."""
    try:
        return tools.handle(name, args)
    except Exception as exc:  # the thing these tests rule out
        return {"ok": None, "escaped": "%s: %s" % (type(exc).__name__, exc)}


def outcome(fn):
    """What fn() hands back, or the name of the exception that came out instead."""
    try:
        return fn()
    except Exception as exc:
        return "escaped %s" % type(exc).__name__


def verdict(out):
    """(ok, code, message) read without assuming the envelope has an error or not."""
    error = out.get("error") or {}
    return out.get("ok"), error.get("code"), error.get("message")


def raw_tx(sats):
    """A transaction the decoder accepts: one input with an empty scriptSig, one output."""
    payload = addresses.base58check_decode(addresses.demo_address("raw", "main"))[1]
    script = b"\x76\xa9\x14" + payload + b"\x88\xac"
    return (b"\x01\x00\x00\x00" + b"\x01" + b"\x00" * 32 + b"\xff\xff\xff\xff" + b"\x00" + b"\xff\xff\xff\xff"
            + b"\x01" + sats.to_bytes(8, "little") + bytes([len(script)]) + script + b"\x00\x00\x00\x00").hex()


class Relay:
    """Stands in for mazad: hands every relay straight through and remembers it."""

    def __init__(self):
        self.relayed = []
        self.answer = "f" * 64  # what the node says to a relay

    def __call__(self, method, *params):
        if method == "sendrawtransaction":
            self.relayed.append(params[0])
            return self.answer
        raise BackendError("node_unreachable", "The test node answers relays only.")

    def call(self, method, *params):
        return self(method, *params)


def rpc_server(state_dir, rpc, **extra):
    """A mainnet-facing rpc server whose node is `rpc`; `extra` says what is switched on."""
    config = Config(mode="rpc", network="main", state_dir=state_dir, price_enabled=False,
                    audit_enabled=False, rpc_url="http://127.0.0.1:12832", **extra)
    config.validate()
    backend = MazadBackend(url=config.rpc_url, rpc=rpc, network="main")
    return MazaTools(config, backend=backend, secret=b"tool-harness-test-secret")
