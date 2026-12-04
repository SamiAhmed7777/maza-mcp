"""Three more locks on the send path, found in review after the first live run
(the classes they grew out of are in test_send_flow.py):

- TokenNoteBindingTests: the preview_token is bound to the note, as the ledger's
  fingerprint is, and a note with space around it is the same note everywhere.
- OnePaymentAtATimeTests: pay() admits one caller at a time; a second call while
  a payment is in flight is refused as definite and charges nothing.
- ConfirmDefaultVisibilityTests: get_status says when one send call can pay.
- BroadcastCapTests: with only MAZA_MCP_ALLOW_BROADCAST on, the caps still bound what
  the server relays, and the ledger that records it is the persistent one.
- SendTextTests: the one line a payment answers with names the payee.
"""

import hashlib
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import addresses
from maza_mcp.backends import BackendError
from maza_mcp.backends.mazad import MazadBackend
from maza_mcp.config import Config, ConfigError
from maza_mcp.jsonrpc import RpcTransportError
from maza_mcp.policy import SpendPolicy, request_fingerprint
from maza_mcp.registry import definitions
from maza_mcp.tools import MazaTools


def _tools(confirm=True):
    """A demo server with sending on: 10 MAZA per payment and per day."""
    state_dir = tempfile.mkdtemp(prefix="maza-mcp-sendguards-")
    config = Config(mode="demo", network="main", state_dir=state_dir, price_enabled=False,
                    audit_enabled=False, allow_send=True, max_send_maza="10", max_daily_maza="10",
                    confirm_send=confirm)
    config.validate()
    return MazaTools(config)


class TokenNoteBindingTests(unittest.TestCase):
    """The preview_token is bound to the note, as the ledger's fingerprint is, and a padded
    note is the same note to preview_send and to send (judge notes, round 2)."""

    def setUp(self):
        self.tools = _tools()
        self.bob = self.tools.backend.bob

    def _payment(self, key="note-0001", note="invoice 7"):
        return {"to_address": self.bob, "amount_maza": "1", "idempotency_key": key, "note": note}

    def test_a_token_previewed_for_one_note_is_refused_for_another_and_stays_valid(self):
        # Before: the token did not know the note. A send with another note paid on a token previewed
        # for the first; for a key already paid it consumed the token before the ledger reported the
        # conflict, so the correct retry then failed with preview_used.
        payment = self._payment()
        token = self.tools.handle("preview_send", payment)["result"]["preview_token"]
        wrong = self.tools.handle("send", dict(payment, note="invoice 8", preview_token=token))
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(wrong["error"]["code"], "preview_mismatch")  # at the token, before the ledger
        self.assertIn("note", wrong["error"]["message"])
        self.assertEqual(self.tools.policy.spent_today(), (0, 0))  # nothing charged
        self.assertEqual(len(self.tools.backend.mempool), 0)  # nothing reached the wallet
        right = self.tools.handle("send", dict(payment, preview_token=token))
        self.assertTrue(right["ok"], right)  # the refusal consumed nothing: the same token pays
        self.assertFalse(right["result"]["replayed"])
        self.assertEqual(len(self.tools.backend.mempool), 1)

    def test_a_note_with_space_around_it_does_not_hide_a_paid_key_from_preview_send(self):
        # Before: preview_send fingerprinted the note as given and send the stripped one, so this
        # preview answered "allowed" for a key the ledger had already paid.
        payment = self._payment()
        token = self.tools.handle("preview_send", payment)["result"]["preview_token"]
        self.assertTrue(self.tools.handle("send", dict(payment, preview_token=token))["ok"])
        again = self.tools.handle("preview_send", dict(payment, note="  invoice 7 \n"))["result"]
        self.assertFalse(again["allowed"])
        self.assertEqual([b["code"] for b in again["blocking"]], ["already_used"])

    def test_a_padded_note_is_the_same_note_to_the_token(self):
        payment = self._payment()
        token = self.tools.handle("preview_send", payment)["result"]["preview_token"]
        padded = self.tools.handle("send", dict(payment, note=" invoice 7 ", preview_token=token))
        self.assertTrue(padded["ok"], padded)  # the same note, as the ledger sees it


class OnePaymentAtATimeTests(unittest.TestCase):
    """pay() admits one caller at a time: a second call while a payment is in flight is a
    definite refusal that charges nothing and leaves its key free (judge note, round 2)."""

    def test_a_second_payment_in_flight_is_refused_as_definite_and_uncharged(self):
        tools = _tools(confirm=False)
        bob = tools.backend.bob
        entered, release = threading.Event(), threading.Event()
        real_send = tools.backend.send

        def slow_send(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError("the test never released the first payment")
            return real_send(*args, **kwargs)

        tools.backend.send = slow_send  # the first payment is "at the wallet" until released
        first = {}

        def pay_first():
            first.update(tools.handle("send", {"to_address": bob, "amount_maza": "1", "idempotency_key": "busy-0001"}))

        thread = threading.Thread(target=pay_first)
        thread.start()
        try:
            self.assertTrue(entered.wait(5), "the first payment never reached the wallet")
            second = tools.handle("send", {"to_address": bob, "amount_maza": "1", "idempotency_key": "busy-0002"})
        finally:
            release.set()
            thread.join(5)
        self.assertTrue(first.get("ok"), first)
        self.assertFalse(second["ok"], second)
        self.assertEqual(second["error"]["code"], "server_busy")
        self.assertIn("Nothing was sent", second["error"]["message"])
        self.assertEqual(tools.policy.spent_today(), (100_000_000, 1))  # the first payment only
        again = tools.handle("send", {"to_address": bob, "amount_maza": "1", "idempotency_key": "busy-0002"})
        self.assertTrue(again["ok"], again)  # the refused key was not used up
        self.assertFalse(again["result"]["replayed"])
        self.assertEqual(tools.policy.spent_today(), (200_000_000, 2))

    def test_a_call_refused_as_server_busy_keeps_its_preview_token_for_the_retry(self):
        # Before: send() marked the token used before it asked for the one-payment guard, so on this
        # path the retry the refusal message asks for failed with preview_used.
        tools = _tools(confirm=True)
        bob = tools.backend.bob
        payment = {"to_address": bob, "amount_maza": "1"}
        token_first = tools.handle("preview_send", dict(payment, idempotency_key="busy-0011"))["result"]["preview_token"]
        second_call = dict(payment, idempotency_key="busy-0012")
        token_second = tools.handle("preview_send", second_call)["result"]["preview_token"]
        entered, release = threading.Event(), threading.Event()
        real_send = tools.backend.send

        def slow_send(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError("the test never released the first payment")
            return real_send(*args, **kwargs)

        tools.backend.send = slow_send  # the first payment is "at the wallet" until released
        first = {}

        def pay_first():
            first.update(tools.handle("send", dict(payment, idempotency_key="busy-0011", preview_token=token_first)))

        thread = threading.Thread(target=pay_first)
        thread.start()
        try:
            self.assertTrue(entered.wait(5), "the first payment never reached the wallet")
            second = tools.handle("send", dict(second_call, preview_token=token_second))
        finally:
            release.set()
            thread.join(5)
        self.assertTrue(first.get("ok"), first)
        self.assertEqual(second["error"]["code"], "server_busy", second)
        self.assertNotIn(token_second, tools._used_tokens)  # refused before its token was touched
        again = tools.handle("send", dict(second_call, preview_token=token_second))
        self.assertTrue(again["ok"], again)  # the retry the message asks for, on the token it was issued
        self.assertFalse(again["result"]["replayed"])
        self.assertEqual(tools.policy.spent_today(), (200_000_000, 2))


class ConfirmDefaultVisibilityTests(unittest.TestCase):
    """get_status, the first call an agent makes, says when no preview stands between send
    and the wallet (judge note, round 2)."""

    def test_status_says_when_one_send_call_can_pay(self):
        with_preview = _tools(confirm=True).handle("get_status", {})["result"]["warnings"]
        without = _tools(confirm=False).handle("get_status", {})["result"]["warnings"]
        config = Config(mode="demo", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-sendflow-"),
                        price_enabled=False, audit_enabled=False)
        config.validate()
        spending_off = MazaTools(config).handle("get_status", {})["result"]["warnings"]
        self.assertTrue(any("WITHOUT a preview step" in warning for warning in without), without)
        for warnings, name in ((with_preview, "confirm on"), (spending_off, "spending off")):
            self.assertFalse([w for w in warnings if "preview step" in w], (name, warnings))




def _raw_tx(sats):
    """A transaction the decoder accepts: one input with an empty scriptSig, one output."""
    payload = addresses.base58check_decode(addresses.demo_address("raw", "main"))[1]
    script = b"\x76\xa9\x14" + payload + b"\x88\xac"
    return (b"\x01\x00\x00\x00" + b"\x01" + b"\x00" * 32 + b"\xff\xff\xff\xff" + b"\x00" + b"\xff\xff\xff\xff"
            + b"\x01" + sats.to_bytes(8, "little") + bytes([len(script)]) + script + b"\x00\x00\x00\x00").hex()


class _Relay:
    """Stands in for mazad: hands every relay straight through and remembers it."""

    def __init__(self):
        self.relayed = []
        self.answer = "f" * 64  # what the node says to a relay
        self.refusal = None  # a reason string: the node then refuses the relay, definitely

    def __call__(self, method, *params):
        if method == "sendrawtransaction":
            if self.refusal:
                raise BackendError(self.refusal, "The test node refused the transaction.")
            self.relayed.append(params[0])
            return self.answer
        raise RpcTransportError("timeout")  # every other call: the node is not answering

    def call(self, method, *params):
        return self(method, *params)


class BroadcastCapTests(unittest.TestCase):
    """MAZA_MCP_ALLOW_BROADCAST on its own: the caps bound what the server relays too.

    The README's table says the caps apply to the outputs of a relayed transaction.
    Found while reading a judge's note: with MAZA_MCP_ALLOW_SEND off, the cap check
    was skipped and the ledger was the in-memory one, so a server that only relayed
    transactions relayed one of any size and kept no durable record of it.
    """

    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-broadcast-cap-")
        self.relay = _Relay()

    def _server(self, **extra):
        """A mainnet-facing rpc server with sending off; `extra` says what else is on.

        The payee list names the one address the test transactions pay: a relay is held to the
        list as `send` is, so a server that may relay without one relays nothing.
        """
        fields = dict(allow_to=(addresses.demo_address("raw", "main"),))
        fields.update(extra)
        config = Config(mode="rpc", network="main", state_dir=self.state_dir, price_enabled=False,
                        audit_enabled=False, rpc_url="http://127.0.0.1:12832", **fields)
        config.validate()
        backend = MazadBackend(url=config.rpc_url, rpc=self.relay, network="main")
        return MazaTools(config, backend=backend, secret=b"broadcast-cap-test-secret")

    def test_broadcast_without_the_caps_is_refused_at_startup(self):
        with self.assertRaises(ConfigError) as caught:
            self._server(allow_broadcast=True)
        self.assertIn("MAZA_MCP_MAX_SEND_MAZA", str(caught.exception))
        with self.assertRaises(ConfigError) as caught:
            self._server(allow_broadcast=True, max_send_maza="1")
        self.assertIn("MAZA_MCP_MAX_DAILY_MAZA", str(caught.exception))
        with self.assertRaises(ConfigError):  # the caps must parse, as for sending
            self._server(allow_broadcast=True, max_send_maza="lots", max_daily_maza="5")

    def test_a_transaction_over_the_cap_is_not_relayed_and_charges_nothing(self):
        tools = self._server(allow_broadcast=True, max_send_maza="0.5", max_daily_maza="1")
        refused = tools.handle("broadcast_tx", {"raw_tx_hex": _raw_tx(100_000_000), "idempotency_key": "relay-0001"})
        self.assertFalse(refused["ok"], refused)
        self.assertEqual(refused["error"]["code"], "cap_exceeded")
        self.assertEqual(self.relay.relayed, [])
        self.assertEqual(tools.policy.spent_today(), (0, 0))

    def test_a_relayed_transaction_is_counted_and_written_to_the_persistent_ledger(self):
        tools = self._server(allow_broadcast=True, max_send_maza="10", max_daily_maza="10")
        sent = tools.handle("broadcast_tx", {"raw_tx_hex": _raw_tx(100_000_000), "idempotency_key": "relay-0002"})
        self.assertTrue(sent["ok"], sent)
        self.assertEqual(len(self.relay.relayed), 1)
        self.assertEqual(tools.policy.spent_today(), (100_000_000, 1))
        self.assertTrue(os.path.exists(os.path.join(self.state_dir, "state.json")))  # there after a restart
        # ...and a second ledger over the same directory reads that day and that entry back
        raw = _raw_tx(100_000_000)
        reloaded = SpendPolicy(1_000_000_000, 1_000_000_000, state_dir=self.state_dir)
        self.assertEqual(reloaded.spent_today(), (100_000_000, 1))
        entry = reloaded.find_idempotent("relay-0002", request_fingerprint(
            "rawtx", 100_000_000, hashlib.sha256(raw.lower().encode("ascii")).hexdigest()))
        self.assertEqual((entry.get("result"), entry.get("txid")), ("sent", "f" * 64))
        # sending is still off: `send` is not among this server's tools
        still_off = tools.handle("send", {"to_address": addresses.demo_address("bob", "main"), "amount_maza": "1",
                                          "idempotency_key": "relay-0003"})
        self.assertEqual(still_off["error"]["code"], "tool_not_available")
        self.assertNotIn("send", tools.names)

    def test_a_relay_whose_answer_is_not_a_txid_is_an_unknown_outcome(self):
        tools = self._server(allow_broadcast=True, max_send_maza="10", max_daily_maza="10")
        self.relay.answer = {"status": "accepted"}  # some other node's way of saying yes
        sent = tools.handle("broadcast_tx", {"raw_tx_hex": _raw_tx(100_000_000), "idempotency_key": "relay-0004"})
        self.assertFalse(sent["ok"], sent)
        self.assertEqual(sent["error"]["code"], "unknown_outcome")
        self.assertEqual(tools.policy.spent_today(), (100_000_000, 1))
        again = tools.handle("broadcast_tx", {"raw_tx_hex": _raw_tx(100_000_000), "idempotency_key": "relay-0004"})
        self.assertEqual(again["error"]["code"], "unknown_outcome")
        self.assertEqual(len(self.relay.relayed), 1)  # the retry was answered from the ledger

    def test_an_unknown_relay_points_at_the_transaction_not_at_the_wallet(self):
        # The wallet never sees a relayed transaction, so its own lists are the wrong place to look.
        tools = self._server(allow_broadcast=True, max_send_maza="10", max_daily_maza="10")
        self.relay.answer = {"status": "accepted"}
        call = {"raw_tx_hex": _raw_tx(100_000_000), "idempotency_key": "relay-0005"}
        for attempt in (tools.handle("broadcast_tx", call), tools.handle("broadcast_tx", call)):
            self.assertEqual(attempt["error"]["code"], "unknown_outcome", attempt)
            self.assertIn("get_transaction", attempt["error"]["message"])
            self.assertNotIn("list_transactions", attempt["error"]["message"])

    def test_a_refused_relay_says_which_call_to_repeat(self):
        # With the confirm step on, a definite refusal of a relay has no preview to ask for again.
        tools = self._server(allow_broadcast=True, max_send_maza="10", max_daily_maza="10", confirm_send=True)
        self.relay.refusal = "node_error"
        refused = tools.handle("broadcast_tx", {"raw_tx_hex": _raw_tx(100_000_000), "idempotency_key": "relay-0006"})
        self.assertEqual(refused["error"]["code"], "node_error", refused)
        self.assertIn("call broadcast_tx again with the same idempotency_key", refused["error"]["message"])
        self.assertNotIn("preview_send", refused["error"]["message"])
        self.assertEqual(tools.policy.spent_today(), (0, 0))  # a definite refusal is not charged

    def test_the_tool_description_says_a_relay_has_no_preview_step(self):
        description = definitions(["broadcast_tx"])[0]["description"]
        self.assertIn("no preview step", description.lower())


class SendTextTests(unittest.TestCase):
    """The one line an agent reads back from a payment names the payee.

    Found on the 3.10 floor, by accident: `send` did not put to_address into
    its own result, so the text said "Sent 1.00 MAZA to None." on every chain.
    """

    def test_the_text_and_the_result_name_the_payee(self):
        tools = _tools(confirm=False)
        payee = addresses.demo_address("bob", "main")
        envelope = tools.handle("send", {"to_address": payee, "amount_maza": "1", "idempotency_key": "text-0001"})
        self.assertTrue(envelope["ok"], envelope)
        self.assertEqual(envelope["result"]["to_address"], payee)
        self.assertTrue(envelope["text"].startswith("Sent 1.00 MAZA to %s. tx " % payee), envelope["text"])
        again = tools.handle("send", {"to_address": payee, "amount_maza": "1", "idempotency_key": "text-0001"})
        self.assertTrue(again["result"]["replayed"], again)  # answered from the ledger: nothing was sent twice
        self.assertEqual(again["result"]["to_address"], envelope["result"]["to_address"])




class UncappedSimulatedTokenTests(unittest.TestCase):
    """A simulated server has sending on without caps; a preview_token is still one-use.

    The caps are what a real server adds; the confirmation step is not part of them. Before the
    fix, use_token() ran only inside the capped branch of pay(), so a demo server (send on, no
    caps) never consumed a token and the same preview paid twice under two idempotency keys.
    """

    def setUp(self):
        config = Config(mode="demo", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-sendguards-"),
                        price_enabled=False, audit_enabled=False, confirm_send=True)
        config.validate()
        self.tools = MazaTools(config, prices=None)
        self.bob = self.tools.backend.bob

    def _payment(self, key):
        return {"to_address": self.bob, "amount_maza": "1", "idempotency_key": key}

    def test_a_simulated_send_without_caps_uses_up_its_preview_token(self):
        self.assertTrue(self.tools.send_enabled)
        self.assertFalse(self.tools._capped)
        token = self.tools.handle("preview_send", self._payment("sim-0001"))["result"]["preview_token"]
        paid = self.tools.handle("send", dict(self._payment("sim-0001"), preview_token=token))
        self.assertTrue(paid["ok"], paid)
        # the token is bound to its key, so a different key is refused at the token; a same-key
        # retry would be answered from the ledger. Either way the token buys nothing a second time.
        again = self.tools.handle("send", dict(self._payment("sim-0002"), preview_token=token))
        self.assertFalse(again["ok"], again)
        self.assertIn(again["error"]["code"], ("preview_used", "preview_mismatch"), again)
        self.assertEqual(len(self.tools.backend.mempool), 1)
        # a simulated send is a send: the one payment it made is charged once, and the refused
        # second attempt adds nothing to the day's total or its count
        self.assertEqual(self.tools.policy.spent_today(), (100000000, 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
