"""A server that can spend real MAZA refuses to pay until the operator has named the payees.

The rule this module pins: value leaves this server only towards an address the operator listed in
MAZA_MCP_ALLOW_TO. With no list there is no default payee, so `send` is refused before anything is
built, signed or relayed - not "allowed anywhere" as it was. The refusal names the switch, the
preview says the same before a token could be minted, and get_status warns at the top.

Two boundaries are stated rather than left to be guessed:

* the simulated chain is not gated. Its money is fake and every result says `simulated: true`, so a
  rehearsal (MAZA_MCP_ALLOW_SEND=1 on the demo backend) runs without a list; the gate is about real
  coins. The last test states it so a change of mind is a failing test, not a quiet widening.
* reading is not paying. `inspect_address` and `get_address` work with no list, as they always did.

The examples are graded here too: an example a host can load must not leave the list unset while
switching spending on, and the cashier's own description must state the safe setup rather than
describe paying any address as intentional.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import addresses  # noqa: E402
from maza_mcp.backends import READ, SPEND, WALLET, Backend  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.tools import MazaTools, get_status  # noqa: E402

EXAMPLES = os.path.join(ROOT, "examples")
TRUE_WORDS = ("1", "true", "yes", "on")


def relay_tx(*outputs):
    """A one-input transaction paying each ``(value_sats, address_or_None)`` in order.

    An address of None writes an output this decoder cannot name: a P2WPKH script. The bytes are
    assembled here from the layout the chain shares with Bitcoin, so what the test expects does not
    come from the code under test.
    """
    data = (1).to_bytes(4, "little") + b"\x01" + bytes(32) + b"\xff\xff\xff\xff" + b"\x00" + b"\xff\xff\xff\xff"
    data += bytes([len(outputs)])
    for value, address in outputs:
        if address is None:
            script = b"\x00\x14" + bytes(range(20))
        else:
            payload = addresses.base58check_decode(address)[1]
            script = b"\x76\xa9\x14" + payload + b"\x88\xac"
        data += value.to_bytes(8, "little") + bytes([len(script)]) + script
    return (data + b"\x00\x00\x00\x00").hex()


class StubWallet(Backend):
    """A daemon-shaped backend that records every call it is asked to make.

    Nothing here reaches a node: `calls` is the whole story of what the server tried to do, so a
    refusal that happened before any work leaves it empty.
    """

    name = "stub-wallet"
    simulated = False

    def __init__(self, balance_sats=100 * 100000000):
        self.calls = []
        self.balance_sats = balance_sats

    def capabilities(self):
        return {READ, WALLET, SPEND}

    def send(self, address, sats, note, spend_from):
        self.calls.append(("send", address, sats))
        return {"txid": "ab" * 32, "fee_sats": 1000, "amount_sats": sats, "simulated": False}

    def wallet_info(self):
        self.calls.append(("wallet_info",))
        return {"balance_sats": self.balance_sats, "addresses": [], "encrypted": False, "unlocked": True}

    def utxos(self, minconf=1, addresses=None, limit=50):
        self.calls.append(("utxos", tuple(addresses or ())))
        return []

    def fee_estimate(self, sats):
        self.calls.append(("fee_estimate", sats))
        return {"fee_sats": 1000}


class StubRelay(StubWallet):
    """The same daemon-shaped backend, with a relay: `broadcast` remembers what it was given.

    Nothing here reaches a node, so `calls` and `relayed` are the whole story of what the server
    tried to do: a refusal that happened before the relay leaves both empty.
    """

    name = "stub-relay"
    simulated = False

    def __init__(self, balance_sats=100 * 100000000):
        super().__init__(balance_sats=balance_sats)
        self.relayed = []

    def broadcast(self, raw_tx_hex):
        self.calls.append(("broadcast", raw_tx_hex))
        self.relayed.append(raw_tx_hex)
        return {"txid": "cd" * 32}


def real_server(**extra):
    """A server on a real (non-simulated) backend with sending on and the caps stated."""
    fields = dict(mode="rpc", network="main", rpc_url="http://127.0.0.1:12832", price_enabled=False,
                  audit_enabled=False, state_dir=tempfile.mkdtemp(prefix="maza-mcp-allowlist-"),
                  allow_send=True, max_send_maza="10", max_daily_maza="10", confirm_send=True)
    fields.update(extra)
    config = Config(**fields)
    config.validate()
    return config


class NoAllowlistTests(unittest.TestCase):
    """No MAZA_MCP_ALLOW_TO on a server that can spend real coins: every payment is refused."""

    def setUp(self):
        self.config = real_server()
        self.backend = StubWallet()
        self.tools = MazaTools(self.config, backend=self.backend, secret=b"allowlist-required")
        self.bob = addresses.demo_address("bob", "main")

    def test_send_is_refused_with_its_own_code_and_no_backend_call(self):
        out = self.tools.handle("send", {"to_address": self.bob, "amount_maza": "1",
                                         "idempotency_key": "no-list-0001"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "payee_allowlist_unset")
        self.assertIn("MAZA_MCP_ALLOW_TO", out["error"]["message"])
        self.assertEqual(self.backend.calls, [])            # nothing built, signed or relayed
        self.assertEqual(self.tools.policy.spent_today(), (0, 0))  # nothing reserved or charged

    def test_the_refusal_comes_before_the_preview_token_is_asked_for(self):
        # confirm_send is on and no token is supplied: were the order different, the answer would be
        # confirmation_required. The payee rule is checked first, so the agent learns the real reason.
        out = self.tools.handle("send", {"to_address": self.bob, "amount_maza": "1",
                                         "idempotency_key": "no-list-0002"})
        self.assertEqual(out["error"]["code"], "payee_allowlist_unset", out)
        self.assertEqual(self.backend.calls, [])

    def test_preview_refuses_and_mints_no_token(self):
        out = self.tools.handle("preview_send", {"to_address": self.bob, "amount_maza": "1",
                                                 "idempotency_key": "no-list-0003"})
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["result"]["allowed"])
        self.assertEqual([entry["code"] for entry in out["result"]["blocking"]], ["payee_allowlist_unset"])
        self.assertNotIn("preview_token", out["result"])
        # a preview reads the balance and the fee to show them; what it must not do is offer a payment
        self.assertEqual([call for call in self.backend.calls if call[0] == "send"], [])

    def test_status_warns_that_the_list_is_missing(self):
        warnings = get_status(self.tools, {})["warnings"]
        self.assertEqual(len([line for line in warnings if "MAZA_MCP_ALLOW_TO" in line]), 1, warnings)


class WithAllowlistTests(unittest.TestCase):
    """The same server with the operator's list: a listed payee is paid, an unlisted one is not."""

    def setUp(self):
        self.bob = addresses.demo_address("bob", "main")
        self.mallory = addresses.demo_address("mallory", "main")
        self.config = real_server(allow_to=(self.bob,), confirm_send=False)
        self.backend = StubWallet()
        self.tools = MazaTools(self.config, backend=self.backend, secret=b"allowlist-present")

    def test_a_listed_payee_is_paid(self):
        out = self.tools.handle("send", {"to_address": self.bob, "amount_maza": "1",
                                         "idempotency_key": "with-list-0001"})
        self.assertTrue(out["ok"], out)
        self.assertEqual([call[0] for call in self.backend.calls], ["send"])

    def test_an_unlisted_payee_is_refused_before_any_backend_call(self):
        out = self.tools.handle("send", {"to_address": self.mallory, "amount_maza": "1",
                                         "idempotency_key": "with-list-0002"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "payee_not_allowed")
        self.assertEqual(self.backend.calls, [])


class BroadcastAllowlistTests(unittest.TestCase):
    """A relayed transaction's outputs are held to the same list `send` is held to.

    A raw transaction was signed elsewhere, but it is value this server puts on the network, and
    its outputs can pay any address the signer chose. The list is the one bound no tool can change,
    so a relay that could pay anywhere would be the hole the list exists to close: with no list the
    relay is refused, and a transaction paying an address off the list is refused, both before the
    node is asked.
    """

    def setUp(self):
        self.bob = addresses.demo_address("bob", "main")
        self.mallory = addresses.demo_address("mallory", "main")

    def _server(self, **extra):
        fields = dict(allow_send=False, allow_broadcast=True, max_send_maza="10", max_daily_maza="10",
                      confirm_send=False)
        fields.update(extra)
        config = real_server(**fields)
        backend = StubRelay()
        return MazaTools(config, backend=backend, secret=b"broadcast-allowlist"), backend

    def test_a_relay_is_refused_when_no_payee_list_is_configured(self):
        tools, backend = self._server()
        out = tools.handle("broadcast_tx", {"raw_tx_hex": relay_tx((10_000_000, self.bob)),
                                           "idempotency_key": "relay-list-0001"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "payee_allowlist_unset")
        self.assertIn("MAZA_MCP_ALLOW_TO", out["error"]["message"])
        self.assertEqual(backend.relayed, [])                    # nothing reached the node
        self.assertEqual(tools.policy.spent_today(), (0, 0))     # nothing was charged

    def test_a_relay_paying_an_unlisted_address_is_refused_before_the_node_is_asked(self):
        tools, backend = self._server(allow_to=(self.bob,))
        out = tools.handle("broadcast_tx", {"raw_tx_hex": relay_tx((10_000_000, self.mallory)),
                                           "idempotency_key": "relay-list-0002"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "broadcast_payee_not_allowed")
        self.assertIn("MAZA_MCP_ALLOW_TO", out["error"]["message"])
        self.assertEqual(backend.relayed, [])
        self.assertEqual(tools.policy.spent_today(), (0, 0))

    def test_one_unlisted_output_refuses_the_whole_transaction(self):
        # change included: a transaction paying a listed address and an unlisted one is not relayed
        tools, backend = self._server(allow_to=(self.bob,))
        out = tools.handle("broadcast_tx", {"raw_tx_hex": relay_tx((10_000_000, self.bob), (5_000_000, self.mallory)),
                                           "idempotency_key": "relay-list-0003"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "broadcast_payee_not_allowed")
        self.assertEqual(backend.relayed, [])

    def test_an_output_whose_payee_the_server_cannot_name_is_refused(self):
        # a P2WPKH output decodes to no address: the server cannot show that its payee is listed,
        # so it does not relay it. Otherwise "the list holds an agent that has been fooled" is false.
        tools, backend = self._server(allow_to=(self.bob,))
        out = tools.handle("broadcast_tx", {"raw_tx_hex": relay_tx((10_000_000, None)),
                                           "idempotency_key": "relay-list-0004"})
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "broadcast_payee_not_allowed")
        self.assertIn("no address", out["error"]["message"])
        self.assertEqual(backend.relayed, [])

    def test_a_relay_whose_outputs_are_all_listed_goes_through(self):
        tools, backend = self._server(allow_to=(self.bob,))
        out = tools.handle("broadcast_tx", {"raw_tx_hex": relay_tx((10_000_000, self.bob)),
                                           "idempotency_key": "relay-list-0005"})
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(backend.relayed), 1)
        self.assertEqual(out["result"]["txid"], "cd" * 32)

    def test_status_warns_that_a_relay_has_no_list_to_check_against(self):
        tools, _ = self._server()
        warnings = get_status(tools, {})["warnings"]
        self.assertEqual(len([line for line in warnings if "MAZA_MCP_ALLOW_TO" in line]), 1, warnings)


class SimulatedChainTests(unittest.TestCase):
    """The demo chain's money is not real: a rehearsal runs without a list, and says it is simulated."""

    def test_the_simulated_chain_sends_without_a_list(self):
        config = Config(mode="demo", network="main", price_enabled=False, audit_enabled=False,
                        state_dir=tempfile.mkdtemp(prefix="maza-mcp-allowlist-demo-"),
                        allow_send=True, max_send_maza="10", max_daily_maza="10", confirm_send=False)
        config.validate()
        tools = MazaTools(config, secret=b"allowlist-simulated")
        out = tools.handle("send", {"to_address": tools.backend.bob, "amount_maza": "1",
                                    "idempotency_key": "sim-0001"})
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["result"].get("simulated"), out)


class ExampleTests(unittest.TestCase):
    """Every example a host can load states the payee list when it switches spending on."""

    def _examples(self):
        for name in sorted(os.listdir(EXAMPLES)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(EXAMPLES, name), encoding="utf-8") as handle:
                yield name, json.load(handle)

    def test_a_spending_example_never_leaves_the_payee_list_unset(self):
        for name, document in self._examples():
            for server_name, server in document.get("mcpServers", {}).items():
                env = server.get("env") or {}
                if str(env.get("MAZA_MCP_ALLOW_SEND", "")).strip().lower() not in TRUE_WORDS:
                    continue
                allow_to = str(env.get("MAZA_MCP_ALLOW_TO", "")).strip()
                self.assertTrue(allow_to, "%s/%s switches spending on with no MAZA_MCP_ALLOW_TO"
                                % (name, server_name))

    def test_the_cashier_example_states_the_safe_setup(self):
        with open(os.path.join(EXAMPLES, "agent-host.cashier.json"), encoding="utf-8") as handle:
            document = json.load(handle)
        comment = document["_comment"]
        self.assertNotIn("UNSET", comment)              # no "left unset on purpose" any more
        self.assertNotIn("ANY address", comment)        # and no unrestricted destination as the design
        self.assertIn("MAZA_MCP_ALLOW_TO", comment)     # the comment names the switch that bounds it
        self.assertIn("refuses", comment)               # and says what happens without it


if __name__ == "__main__":
    unittest.main()
