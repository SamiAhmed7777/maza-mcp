"""The plumbing under the tools: what handle() does with what a tool hands back, and the smaller
helpers the payment path leans on. Found by the same line-by-line coverage reading as
test_tool_refusals.py.

- HandleTests: handle() itself - no arguments, the exceptions a tool may raise, the two
  internal_error branches.
- UnsendableAnswerTests: a payment the wallet took whose answer cannot be represented as JSON.
  Before, that was reported as "No payment was submitted by this call".
- BalanceAndFeeTests: spendable_balance and fee_estimate when the node cannot answer, and what a
  restricted scope counts.
- TokenTests: a preview token dated in the future; the server's memory of used tokens.
- ExplorerTests: the explorer link.
- RelayTests: a relayed transaction, its outputs labelled on this network, and the decoding a
  replay from the ledger carries.
- AdminToolTests: the admin tools hand back the node's answer; demo_mine off the toy chain.
- SummaryTextTests: the one-line text of get_status and get_address. A review of 2026-11-29 found
  get_status saying "send off" on the simulated chain while send was listed, and get_address saying
  "unknown MAZA" although its result carried the balance.
"""

import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from maza_mcp import addresses, rawtx, tools as tools_module  # noqa: E402
from maza_mcp.backends.demo import DemoBackend  # noqa: E402
from maza_mcp.money import COIN, from_sats_trimmed  # noqa: E402
from maza_mcp.registry import schema  # noqa: E402
from maza_mcp.tools import PREVIEW_TOKEN_MEMORY, ToolError  # noqa: E402
from tool_harness import (Relay, answered, capped, make_tools, outcome, refuse, rpc_server,  # noqa: E402
                          raw_tx, verdict)
from limit_harness import Prices, payment, server as limit_server  # noqa: E402
from mazad_harness import Node, main_address, script  # noqa: E402

ALICE = addresses.demo_address("alice", "main")


class _Spec:
    """The least a tool needs to be callable through handle(): a function, a schema, two flags."""

    def __init__(self, fn, read_only=True):
        self.fn, self.read_only, self.chain = staticmethod(fn), read_only, False
        self.schema = schema({})


def call_probe(tools, fn, read_only=True, arguments=None, name="probe"):
    """handle() on a tool that exists for the length of the call only."""
    with mock.patch.dict(tools_module.SPECS, {name: _Spec(fn, read_only)}), \
            mock.patch.object(tools, "names", list(tools.names) + [name]):
        return answered(tools, name, arguments)


class HandleTests(unittest.TestCase):
    def setUp(self):
        self.tools = capped()

    def test_no_arguments_means_an_empty_object(self):
        self.assertTrue(self.tools.handle("get_status", None)["ok"])

    def test_arguments_that_are_not_an_object_are_refused_before_the_tool_runs(self):
        seen = []
        out = call_probe(self.tools, lambda t, args: seen.append(args) or {"answer": 1}, arguments=[1, 2])
        self.assertEqual(verdict(out), (False, "invalid_arguments", "arguments must be a JSON object."))
        self.assertEqual(seen, [])  # the tool never ran

    def test_a_tool_that_raises_plainly_is_an_internal_error_and_nothing_was_paid(self):
        def boom(t, args):
            raise RuntimeError("boom")
        out = call_probe(self.tools, boom)
        self.assertIsNone(out.get("escaped"))  # nothing came through handle()
        self.assertEqual(verdict(out), (False, "internal_error",
                                        "probe failed unexpectedly (RuntimeError). No payment was submitted by this call."))
        self.assertEqual(out["text"], "probe failed: internal_error - probe failed unexpectedly (RuntimeError). "
                                      "No payment was submitted by this call.")

    def test_a_non_read_only_tool_that_raises_after_a_side_effect_never_claims_no_payment(self):
        # A tool that can move money may have moved it before it raised, and nothing here can prove
        # it did not. Measured before the fix: both of these were answered "No payment was submitted
        # by this call", which is exactly the sentence that invites a duplicate retry.
        for name, look in (("probe", "list_transactions"), ("broadcast_tx", "get_transaction")):
            with self.subTest(name):
                did = []

                def pays_then_raises(t, args, did=did):
                    did.append("submitted")
                    raise RuntimeError("boom after the side effect")

                out = call_probe(self.tools, pays_then_raises, read_only=False, name=name)
                self.assertEqual(did, ["submitted"])  # the premise: the stand-in's work happened
                self.assertEqual(out.get("escaped"), None)
                self.assertFalse(out["ok"], out)
                self.assertEqual(out["error"]["code"], "unknown_outcome")
                message = out["error"]["message"]
                self.assertNotIn("No payment was submitted", message)
                self.assertNotIn("No payment was submitted", out["text"])
                self.assertIn("unknown", message.lower())
                self.assertIn(look, message)  # where to look: the wallet's list, or the transaction
                self.assertIn("before doing anything else", message)

    def test_the_tools_own_error_types_keep_their_codes(self):
        self.assertEqual(self.tools.handle("parse_amount", {"amount_maza": "abc"})["error"]["code"],
                         "invalid_argument")
        self.assertEqual(self.tools.handle("parse_uri", {"uri": "bitcoin:abc"})["error"]["code"], "invalid_uri")

        def bad_tx(t, args):
            raise rawtx.RawTxError("raw_tx_hex is not hexadecimal")
        out = call_probe(self.tools, bad_tx)
        self.assertEqual(verdict(out), (False, "invalid_tx", "raw_tx_hex is not hexadecimal"))

    def test_a_policy_refusal_and_a_node_failure_keep_their_own_codes(self):
        out = self.tools.handle("send", {"to_address": self.tools.backend.bob, "amount_maza": "11",
                                         "idempotency_key": "over-0001"})  # the cap is 10 MAZA
        self.assertEqual(verdict(out)[:2], (False, "cap_exceeded"))
        self.assertEqual(len(self.tools.backend.mempool), 0)
        self.tools.backend.wallet_info = refuse
        self.assertEqual(verdict(self.tools.handle("get_wallet_info", {}))[:2], (False, "node_unreachable"))

    def test_a_summary_that_cannot_be_made_never_breaks_the_answer(self):
        out = call_probe(self.tools, lambda t, args: {"answer": 1})  # no summary is written for a probe
        self.assertEqual((out.get("ok"), out.get("result"), out.get("text")), (True, {"answer": 1}, "probe ok."))

    def test_a_summary_that_raises_is_replaced_by_a_plain_ok_line(self):
        # demo_mine's summary reads the last height; a result with none makes it raise
        out = call_probe(self.tools, lambda t, args: {"mined": 0, "heights": []}, read_only=False, name="demo_mine")
        self.assertEqual((out.get("escaped"), out.get("ok"), out.get("text")), (None, True, "demo_mine ok."))

    def test_an_answer_that_cannot_be_sent_is_an_internal_error_that_says_the_tool_ran(self):
        for value, kind in (({"x": {1, 2}}, "TypeError"), ({"x": float("nan")}, "ValueError")):
            out = call_probe(self.tools, lambda t, args, value=value: value)
            # a tool that cannot move money adds no advice about one
            self.assertEqual(verdict(out), (False, "internal_error",
                                            "probe ran, but its answer could not be represented as JSON (%s)." % kind))

    def test_a_tool_that_can_move_money_adds_where_to_look(self):
        for name, look in (("probe", "list_transactions"), ("broadcast_tx", "get_transaction")):
            out = call_probe(self.tools, lambda t, args: {"x": {1}}, read_only=False, name=name)
            self.assertEqual(verdict(out)[1:], ("internal_error",
                                                "%s ran, but its answer could not be represented as JSON (TypeError). "
                                                "If this was a payment, the node may hold it already: read %s before "
                                                "trying it again." % (name, look)))


class UnsendableAnswerTests(unittest.TestCase):
    def setUp(self):
        self.tools = capped()
        self.args = {"to_address": self.tools.backend.bob, "amount_maza": "1", "idempotency_key": "send-0001"}

    def test_a_payment_whose_answer_cannot_be_sent_is_reported_as_run_and_the_retry_replays_it(self):
        real = self.tools.backend.send

        def sends_but_hands_back_a_set(to, sats, note, source_addresses):
            return dict(real(to, sats, note, source_addresses), broken={1, 2})
        self.tools.backend.send = sends_but_hands_back_a_set
        out = answered(self.tools, "send", dict(self.args))
        # The wallet TOOK the payment; the answer must not say it did not.
        self.assertEqual(verdict(out), (False, "internal_error",
                                        "send ran, but its answer could not be represented as JSON (TypeError). If "
                                        "this was a payment, the node may hold it already: read list_transactions "
                                        "before trying it again."))
        self.assertEqual(len(self.tools.backend.mempool), 1)
        self.assertEqual(self.tools.policy.spent_today()[1], 1)
        # Told to look before trying again, the agent retries with the same key: the ledger answers.
        self.tools.backend.send = real
        again = answered(self.tools, "send", dict(self.args))
        self.assertIsNone(again.get("escaped"), again)
        self.assertEqual((again.get("ok"), again["result"]["replayed"], len(self.tools.backend.mempool)), (True, True, 1))
        self.assertEqual(self.tools.policy.spent_today()[1], 1)


class BalanceAndFeeTests(unittest.TestCase):
    def test_a_restricted_scope_counts_what_is_spendable_and_solvable(self):
        tools = capped(spend_from=[ALICE])
        tools.backend.utxos = lambda **kwargs: [
            {"amount_sats": 5, "spendable": True, "solvable": True},
            {"amount_sats": 7, "spendable": False, "solvable": True},
            {"amount_sats": 11, "spendable": True, "solvable": False},
            {"amount_sats": 13}]  # a row that says nothing about either is both
        scope, total, warning = tools.spendable_balance()
        self.assertEqual((scope, total, warning), ("restricted to 1 address(es)", 5 + 13, None))

    def test_a_scope_the_node_cannot_read_is_a_warning_and_the_preview_goes_on_the_caps(self):
        tools = capped(spend_from=[ALICE])
        tools.backend.utxos = refuse
        self.assertEqual(tools.spendable_balance(),
                         ("restricted", None, "Could not read the permitted addresses' coins (node_unreachable)."))
        out = tools.handle("preview_send", {"to_address": tools.backend.bob, "amount_maza": "1",
                                            "idempotency_key": "preview-0001"})
        self.assertIn("Could not read the permitted addresses' coins (node_unreachable).", out["result"]["warnings"])
        self.assertEqual(out["result"]["blocking"], [])

    def test_a_locked_wallet_is_a_warning_and_a_wallet_that_cannot_be_read_is_too(self):
        tools = capped()
        tools.backend.wallet_info = lambda: {"balance_sats": 5, "encrypted": True, "unlocked": False}
        self.assertEqual(tools.spendable_balance(), ("wallet", 5, "The wallet is encrypted and locked: send will "
                                                                "fail until it is unlocked on the node."))
        tools.backend.wallet_info = refuse
        self.assertEqual(tools.spendable_balance(), ("wallet", None, "Could not read the wallet balance (node_unreachable)."))
        tools.backend.wallet_info = lambda: {"balance_sats": 5, "encrypted": True, "unlocked": True}
        self.assertEqual(tools.spendable_balance(), ("wallet", 5, None))  # unlocked: nothing to say

    def test_the_fee_estimate_is_none_when_the_backend_has_none_or_it_fails(self):
        tools = capped()
        with mock.patch.object(DemoBackend, "fee_estimate", None):
            self.assertEqual(outcome(lambda: tools.fee_estimate(COIN)), None)
        tools.backend.fee_estimate = refuse
        self.assertEqual(outcome(lambda: tools.fee_estimate(COIN)), None)
        tools.backend.fee_estimate = lambda sats: {"fee_sats": 1000, "fee_reason": "estimated"}
        self.assertEqual(tools.fee_estimate(COIN), {"fee_sats": 1000, "fee_reason": "estimated",
                                                    "fee_maza_short": from_sats_trimmed(1000)})


class TokenTests(unittest.TestCase):
    def test_a_token_dated_in_the_future_is_refused(self):
        tools = capped()
        now = time.time()
        tools.clock = lambda: now + 3600  # a server whose clock the token is an hour ahead of
        token = tools.preview_token(tools.backend.bob, COIN, "token-0001", "")
        tools.clock = lambda: now
        with self.assertRaises(ToolError) as caught:
            tools.consume_preview_token(token, tools.backend.bob, COIN, "token-0001", "")
        self.assertEqual((caught.exception.code, caught.exception.message),
                         ("preview_mismatch", "This preview_token is dated in the future."))

    def test_the_server_keeps_a_bounded_memory_of_used_tokens(self):
        # The bound is on memory only: the ledger keeps every used token's hash for as long as it
        # could still be valid, so the one that fell out here is still refused.
        self.assertEqual(PREVIEW_TOKEN_MEMORY, 1000)
        tools = capped()
        bob, key_of = tools.backend.bob, (lambda index: "token-%04d" % index)
        with mock.patch.object(tools_module, "PREVIEW_TOKEN_MEMORY", 3):  # the same rule, a shorter walk
            tokens = [tools.preview_token(bob, COIN, key_of(index), "") for index in range(4)]
            for index, token in enumerate(tokens):
                tools.consume_preview_token(token, bob, COIN, key_of(index), "")
            self.assertEqual(list(tools._used_tokens), tokens[1:])  # the oldest went, the other three stayed
        with self.assertRaises(ToolError) as caught:
            tools.consume_preview_token(tokens[0], bob, COIN, key_of(0), "")
        self.assertEqual(caught.exception.code, "preview_used")


class ExplorerTests(unittest.TestCase):
    def test_the_link_is_built_from_the_configured_base_and_is_absent_without_one(self):
        tools = make_tools(explorer_url="https://explorer.example/")
        self.assertEqual(tools.explorer("tx", "ab" * 32), "https://explorer.example/tx/" + "ab" * 32)
        self.assertIsNone(tools.explorer("tx", ""))
        bare = make_tools(explorer_url="")
        self.assertIsNone(bare.explorer("tx", "ab" * 32))
        inspected = bare.handle("inspect_address", {"address": ALICE})
        self.assertEqual((inspected["result"]["valid"], inspected["result"]["explorer_url"]), (True, None))
        linked = make_tools(explorer_url="https://explorer.example").handle("get_address", {"address": ALICE})
        self.assertEqual(linked["result"]["explorer_url"], "https://explorer.example/address/" + ALICE)


class RelayTests(unittest.TestCase):
    """A mainnet-shaped rpc server whose node is a stand-in that relays what it is given."""

    def setUp(self):
        self.relay = Relay()
        self.tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-tool-plumbing-"), self.relay,
                                allow_broadcast=True, max_send_maza="10", max_daily_maza="10",
                                allow_to=(addresses.demo_address("raw", "main"),))

    def test_a_relayed_transaction_replayed_from_the_ledger_carries_its_decoding(self):
        args = {"raw_tx_hex": raw_tx(100_000_000), "idempotency_key": "relay-0001"}
        first = self.tools.handle("broadcast_tx", args)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["result"]["transaction"]["output_total_sats"], 100_000_000)
        again = self.tools.handle("broadcast_tx", args)
        self.assertTrue(again["ok"], again)
        self.assertEqual(again["result"]["replayed"], True)
        # the replay answers with the same decoding the first call did
        self.assertEqual(again["result"]["transaction"], first["result"]["transaction"])
        self.assertEqual((len(self.relay.relayed), self.tools.policy.spent_today()[1]), (1, 1))

    def test_a_relayed_transaction_labels_its_outputs_on_this_network(self):
        # The decoder's network argument only names the outputs: the same script bytes are rendered
        # with this server's address version, so the agent is not handed another network's address.
        first = answered(self.tools, "broadcast_tx", {"raw_tx_hex": raw_tx(COIN), "idempotency_key": "relay-0003"})
        self.assertEqual((first.get("escaped"), first.get("ok")), (None, True))
        outputs = first["result"]["transaction"]["outputs"]
        self.assertEqual(len(outputs), 1)
        self.assertEqual((outputs[0].get("script_type"), outputs[0].get("address"), outputs[0].get("value_sats")),
                         ("p2pkh", addresses.demo_address("raw", "main"), COIN))

    def test_an_answer_that_cannot_be_sent_after_a_relay_points_at_the_transaction(self):
        real = self.tools.backend.broadcast
        self.tools.backend.broadcast = lambda raw: dict(real(raw), broken={1})
        out = answered(self.tools, "broadcast_tx", {"raw_tx_hex": raw_tx(100_000_000), "idempotency_key": "relay-0002"})
        self.assertEqual(verdict(out), (False, "internal_error",
                                        "broadcast_tx ran, but its answer could not be represented as JSON (TypeError). "
                                        "If this was a payment, the node may hold it already: read get_transaction "
                                        "before trying it again."))
        self.assertEqual(len(self.relay.relayed), 1)
        self.tools.backend.broadcast = real
        again = answered(self.tools, "broadcast_tx", {"raw_tx_hex": raw_tx(100_000_000), "idempotency_key": "relay-0002"})
        self.assertEqual((again.get("escaped"), again.get("ok"), again["result"].get("replayed"), len(self.relay.relayed)),
                         (None, True, True, 1))

    def test_broadcast_when_it_is_listed_on_a_server_that_may_not(self):
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-tool-plumbing-"), Relay())
        self.assertEqual(("broadcast_tx" in tools.names, tools.broadcast_enabled), (False, False))
        with mock.patch.object(tools, "names", list(tools.names) + ["broadcast_tx"]):
            refused = tools.handle("broadcast_tx", {"raw_tx_hex": raw_tx(COIN)})
        self.assertEqual((refused["error"]["code"], refused["error"]["message"]),
                         ("broadcast_disabled", "Broadcasting raw transactions is switched off on this server "
                                                "(MAZA_MCP_ALLOW_BROADCAST)."))


class AdminToolTests(unittest.TestCase):
    def test_the_admin_tools_hand_back_the_nodes_answer(self):
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-tool-plumbing-"), Relay(), allow_admin=True)
        self.assertTrue({"node_diagnostics", "wallet_backup"} <= set(tools.names), tools.names)
        tools.backend.diagnostics = lambda: {"peer_count": 2, "uptime_s": 7, "relay_fee_per_kb_sats": 1000,
                                             "wallet_loaded": True}
        tools.backend.backup = lambda filename: {"filename": filename}
        diagnostics = tools.handle("node_diagnostics", {})
        self.assertEqual((diagnostics["result"].get("uptime_s"), diagnostics.get("text")),
                         (7, "Node: 2 peer(s), uptime 7 s, relay fee 1000 sat/kB, wallet loaded."))
        out = tools.handle("wallet_backup", {"filename": "wallet.dat"})
        self.assertEqual((out["result"], out["text"]), ({"filename": "wallet.dat"}, "Backup written on the node as wallet.dat."))

    def test_without_the_switch_they_are_not_listed(self):
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-tool-plumbing-"), Relay())
        self.assertTrue({"node_diagnostics", "wallet_backup"}.isdisjoint(tools.names), tools.names)

    def test_demo_mine_is_refused_off_the_toy_chain(self):
        # Listed only on the simulated chain; a listing mistake must still be refused.
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-tool-plumbing-"), Relay())
        self.assertNotIn("demo_mine", tools.names)
        with mock.patch.object(tools, "names", list(tools.names) + ["demo_mine"]):
            refused = tools.handle("demo_mine", {})
        self.assertEqual((refused["error"]["code"], refused["error"]["message"]),
                         ("tool_not_available", "demo_mine exists only on the simulated chain."))


class SummaryTextTests(unittest.TestCase):
    SIMULATED = "Limits: send on for this SIMULATED chain only (no real coins move)"

    def real_chain_sending_off(self):
        """A server whose chain is not simulated and whose sending switch is off."""
        with mock.patch.object(DemoBackend, "simulated", False):
            tools = make_tools()
        self.assertEqual((tools.limits()["send_enabled"], tools.limits()["send_simulated"]), (False, False))
        self.assertNotIn("send", tools.names)
        return tools

    def test_get_status_text_names_sending_as_simulated_where_it_is(self):
        tools = make_tools()  # no switch is on: send is listed, as a simulation
        self.assertIn("send", tools.names)
        limits = tools.limits()
        self.assertEqual((limits["send_enabled"], limits["send_simulated"]), (False, True))
        text = answered(tools, "get_status", {})["text"]
        self.assertTrue(text.endswith(self.SIMULATED), text)

    def test_get_status_text_states_the_caps_where_sending_is_on(self):
        tools = capped()
        limits = answered(tools, "get_status", {})["result"]["limits"]
        self.assertEqual((limits["send_enabled"], limits["send_simulated"]), (True, False))
        text = answered(tools, "get_status", {})["text"]
        self.assertEqual(text.split("Limits: ")[-1], "send up to %s MAZA per tx, %s MAZA left today" % (
            limits["max_send_maza"], limits["remaining_today_maza"]))

    def test_get_status_text_says_send_off_on_a_real_chain_with_sending_switched_off(self):
        text = answered(self.real_chain_sending_off(), "get_status", {})["text"]
        self.assertTrue(text.endswith("Limits: send off"), text)

    def test_a_chain_that_cannot_be_read_keeps_the_same_limits_clause(self):
        tools = make_tools()
        tools.backend.status = refuse
        down = answered(tools, "get_status", {})
        self.assertEqual(down["result"]["chain_error"]["code"], "node_unreachable")
        self.assertTrue(down["text"].startswith("No chain answer (node_unreachable"), down["text"])
        self.assertTrue(down["text"].endswith(self.SIMULATED), down["text"])
        tools = self.real_chain_sending_off()
        tools.backend.status = refuse
        down = answered(tools, "get_status", {})
        self.assertEqual(down["result"]["chain_error"]["code"], "node_unreachable")
        self.assertTrue(down["text"].endswith("Limits: send off"), down["text"])

    def test_get_address_text_carries_the_balance_the_result_carries(self):
        tools = make_tools()
        out = answered(tools, "get_address", {"address": tools.backend.bob})
        balance = out["result"]["balance_sats"]
        self.assertIsInstance(balance, int)
        self.assertGreater(balance, 0)  # the premise: bob is funded on the toy chain
        self.assertIn(": %s MAZA, " % from_sats_trimmed(balance), out["text"])
        self.assertNotIn("unknown", out["text"])

    def test_where_the_limits_cannot_be_applied_the_text_quotes_no_figure(self):
        tools = limit_server(prices=Prices(None))  # limits stated in dollars, no price held
        status = answered(tools, "get_status", {})
        self.assertEqual(status["result"]["limits"]["limits_error"]["code"], "limits_unpriced")
        self.assertIsNone(status["result"]["limits"]["max_send_maza"])
        self.assertTrue(status["text"].endswith("Limits: send on, but its limits cannot be applied right now "
                                                "(limits_unpriced): sends are refused until they can be"), status["text"])
        self.assertEqual(payment(tools, "1")["error"]["code"], "limits_unpriced")  # the clause is true

    def test_the_limits_clause_quotes_each_figure_in_its_own_place(self):
        # The clause is one function of the limits. These are the states no server above produced:
        # two different figures (the caps above were equal), and a limit with no reason recorded.
        two = {"send_enabled": True, "send_simulated": False, "max_send_maza": 2.5, "remaining_today_maza": 7.0}
        self.assertEqual(tools_module._limits_text(two), "send up to 2.5 MAZA per tx, 7.0 MAZA left today")
        unreadable = "send on, but its limits cannot be applied right now (%s): sends are refused until they can be"
        self.assertEqual(tools_module._limits_text(dict(two, remaining_today_maza=None)), unreadable % "unknown reason")
        self.assertEqual(tools_module._limits_text(dict(two, max_send_maza=None, limits_error={"code": "x"})),
                         unreadable % "x")

    def test_a_payment_on_a_real_chain_says_it_was_broadcast_and_its_replay_says_nothing_moved(self):
        node = Node(**script(sendtoaddress=lambda node_, *params: "cd" * 32))
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-tool-plumbing-"), node,
                           allow_send=True, max_send_maza="10", max_daily_maza="10",
                           allow_to=(main_address(),))
        paid = {"to_address": main_address(), "amount_maza": "1", "idempotency_key": "real-note-0001"}
        # The key is required here as it is in send: without it this tool cannot say whether send
        # would go through, so it refuses rather than promise.
        keyless = answered(tools, "preview_send", {"to_address": main_address(), "amount_maza": "1"})
        self.assertEqual((keyless.get("escaped"), keyless.get("ok")), (None, False))
        self.assertEqual(keyless["error"]["code"], "invalid_argument")
        self.assertIn("idempotency_key", keyless["error"]["message"])
        preview = answered(tools, "preview_send", {"to_address": main_address(), "amount_maza": "1",
                                                   "idempotency_key": "real-note-0002"})
        self.assertEqual((tools.config.confirm_send, preview["result"]["allowed"], preview["result"].get("preview_token")),
                         (False, True, None))  # no token is issued here: this server does not ask for one
        self.assertEqual(preview["result"]["blocking"], [])
        sent = answered(tools, "send", paid)
        self.assertEqual((sent["ok"], sent["result"]["simulated"], sent["result"]["replayed"]), (True, False, False))
        self.assertEqual(sent["result"]["note"], "Broadcast to the network. Confirmations arrive as blocks are "
                                                "mined; watch with get_transaction or get_address.")
        self.assertTrue(sent["text"].startswith("Sent 1.00 MAZA to %s. tx " % main_address()), sent["text"])
        self.assertTrue(sent["text"].endswith(sent["result"]["note"]), sent["text"])
        self.assertEqual(len(node.calls_to("sendtoaddress")), 1)  # the sentence is true: the node was asked to pay
        again = answered(tools, "send", paid)
        self.assertEqual((again["ok"], again["result"]["replayed"]), (True, True))
        self.assertEqual(again["result"]["note"], "Replayed from the ledger: nothing was sent again.")
        self.assertEqual(len(node.calls_to("sendtoaddress")), 1)  # and the replay asked nothing


if __name__ == "__main__":
    unittest.main()
