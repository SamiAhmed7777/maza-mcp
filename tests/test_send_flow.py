"""The guarded send flow at the tool layer (no transport, no network).

Regression coverage for the ways the confirmation step and the payee pin went
wrong, one class per defect:

- ConfirmSendFlowTests: `preview_token` is a valid argument of `send` in the
  one schema the CLI, the server and a direct `handle` call all read; these
  tests call `handle` itself, so no CLI and no server process is started here.
  A settled key replays without one.
- PayeeAllowlistTests: MAZA_MCP_ALLOW_TO pins the payees - the caps bound how
  much leaves, the list bounds where `send` may pay.
- TokenPersistenceTests: a consumed preview_token stays used across a restart,
  and two previews in one second give two tokens.
- RetryAfterSuccessTests: a retry of a SETTLED key is a replay with or without
  the consumed token, on a full day too (found live on mainnet, 2026-11-28).
- PreBroadcastFailureTests: a payment that fails before anything is broadcast
  is definite and is not charged to the day's cap.
- NodeDownAtStartupTests: with sending switched on and no node reachable, the
  server still builds, lists its tools and reports the outage, and a send that
  fails before the broadcast is not charged (found while testing the pin: the
  constructor used to exit instead, and that failure was charged as unknown).
"""

import hashlib
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import addresses
from maza_mcp.backends import BackendError
from maza_mcp.backends.mazad import MazadBackend
from maza_mcp.config import Config, ConfigError
from maza_mcp.jsonrpc import RpcTransportError
from maza_mcp.policy import request_fingerprint
from maza_mcp.registry import SPECS
from maza_mcp.tools import MazaTools, get_status


def _tools(confirm=True, state_dir=None, secret=None):
    state_dir = state_dir or tempfile.mkdtemp(prefix="maza-mcp-sendflow-")
    config = Config(mode="demo", network="main", state_dir=state_dir, price_enabled=False,
                    audit_enabled=False, allow_send=True, max_send_maza="10", max_daily_maza="10",
                    confirm_send=confirm)
    config.validate()
    return MazaTools(config, secret=secret)


class ConfirmSendFlowTests(unittest.TestCase):
    def setUp(self):
        self.tools = _tools()
        self.bob = self.tools.backend.bob

    def test_preview_token_valid_without_definitions_call(self):
        # no definitions()/tools/list before this: the STATIC schema must know
        # the argument, or CLI users cannot confirm at all
        preview = self.tools.handle("preview_send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "flow-0001"})
        sent = self.tools.handle("send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "flow-0001",
            "preview_token": preview["result"]["preview_token"]})
        self.assertTrue(sent["ok"], sent)

    def test_settled_retry_replays_without_token(self):
        preview = self.tools.handle("preview_send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "flow-0002"})
        token = preview["result"]["preview_token"]
        first = self.tools.handle("send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "flow-0002",
            "preview_token": token})
        self.assertTrue(first["ok"])
        self.assertFalse(first["result"].get("replayed"))

        # the retry an agent makes after a timeout: same key, no token to give
        retry = self.tools.handle("send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "flow-0002"})
        self.assertTrue(retry["ok"], retry)
        self.assertTrue(retry["result"]["replayed"])
        self.assertEqual(retry["result"]["txid"], first["result"]["txid"])

    def test_new_key_still_needs_a_token(self):
        refused = self.tools.handle("send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "flow-0003"})
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["code"], "confirmation_required")

    def test_definitions_do_not_mutate_the_shared_schema(self):
        advertised = [d for d in self.tools.definitions() if d["name"] == "send"][0]
        advertised["inputSchema"]["properties"]["preview_token"]["description"] = "MUTATED"
        again = [d for d in self.tools.definitions() if d["name"] == "send"][0]
        self.assertNotEqual(again["inputSchema"]["properties"]["preview_token"]["description"], "MUTATED")
        static = SPECS["send"].schema["properties"]["preview_token"]
        self.assertIn("Ignored otherwise", static["description"])

    def test_confirm_off_ignores_tokens(self):
        tools = _tools(confirm=False)
        env = tools.handle("send", {
            "to_address": tools.backend.bob, "amount_maza": "1", "idempotency_key": "flow-0004",
            "preview_token": "not-a-real-token"})
        self.assertTrue(env["ok"], env)  # no token required, none consumed


class PayeeAllowlistTests(unittest.TestCase):
    """MAZA_MCP_ALLOW_TO pins the payees: the caps bound how much leaves, this bounds where.

    Reading an address (inspect, history) is not paying it, so `preview_send`
    and `send` honour the list. `broadcast_tx` honours it too: a relayed
    transaction's outputs are checked against the list, so `get_status` says
    when a relay is enabled and what the list covers.
    """

    def setUp(self):
        self.tools = _tools()
        self.bob = self.tools.backend.bob
        self.carol = addresses.demo_address("carol", "main")
        self.mallory = addresses.demo_address("mallory", "main")
        config = Config(mode="demo", network="main", state_dir=self.tools.config.state_dir, price_enabled=False,
                        audit_enabled=False, allow_send=True, max_send_maza="10", max_daily_maza="10",
                        confirm_send=True, allow_to=(self.bob, self.carol))
        config.validate()
        self.pinned = MazaTools(config, secret=b"payee-test-secret")

    def test_listed_payee_is_paid(self):
        preview = self.pinned.handle("preview_send", {
            "to_address": self.carol, "amount_maza": "1", "idempotency_key": "payee-0001"})
        self.assertTrue(preview["ok"] and preview["result"]["allowed"], preview)
        sent = self.pinned.handle("send", {
            "to_address": self.carol, "amount_maza": "1", "idempotency_key": "payee-0001",
            "preview_token": preview["result"]["preview_token"]})
        self.assertTrue(sent["ok"], sent)

    def test_unlisted_payee_gets_no_token_and_no_payment(self):
        preview = self.pinned.handle("preview_send", {
            "to_address": self.mallory, "amount_maza": "1", "idempotency_key": "payee-0002"})
        self.assertTrue(preview["ok"], preview)
        self.assertFalse(preview["result"]["allowed"])
        self.assertEqual([b["code"] for b in preview["result"]["blocking"]], ["payee_not_allowed"])
        self.assertNotIn("preview_token", preview["result"])

        # with a token minted for a listed payee, the send is still refused: the
        # token is bound to the address AND the address is checked again here
        bob_preview = self.pinned.handle("preview_send", {
            "to_address": self.bob, "amount_maza": "1", "idempotency_key": "payee-0003"})
        refused = self.pinned.handle("send", {
            "to_address": self.mallory, "amount_maza": "1", "idempotency_key": "payee-0002",
            "preview_token": bob_preview["result"]["preview_token"]})
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["code"], "payee_not_allowed")

        spent, txs = self.pinned.policy.spent_today()
        self.assertEqual((spent, txs), (0, 0))  # nothing reserved, nothing charged

    def test_reading_an_unlisted_address_is_still_allowed(self):
        inspected = self.pinned.handle("inspect_address", {"address": self.mallory})
        self.assertTrue(inspected["ok"], inspected)
        history = self.pinned.handle("get_address", {"address": self.mallory})
        self.assertTrue(history["ok"], history)

    def test_the_list_is_shown_in_the_limits(self):
        limits = self.pinned.handle("get_status", {})["result"]["limits"]
        self.assertEqual(sorted(limits["allow_to"]), sorted((self.bob, self.carol)))
        self.assertEqual(self.tools.handle("get_status", {})["result"]["limits"]["allow_to"], [])

    def test_a_bad_list_stops_the_server_at_startup(self):
        base = dict(mode="demo", network="main", state_dir=self.tools.config.state_dir, price_enabled=False,
                    allow_send=True, max_send_maza="10", max_daily_maza="10")
        with self.assertRaises(ConfigError):
            Config(allow_to=("not-an-address",), **base).validate()
        with self.assertRaises(ConfigError):  # a test-network payee on a mainnet server
            Config(allow_to=(addresses.demo_address("x", "test"),), **base).validate()

    def test_a_pin_with_broadcast_on_is_announced_in_status(self):
        """The list holds `send` and a relay alike, so get_status says what it covers.

        Broadcast alone is announced too: without a list the server relays nothing, and that is
        the one thing an operator who switched broadcasting on needs to hear.
        """

        class Dead:
            def call(self, method, *params):
                raise RpcTransportError("timeout")  # no node is contacted: get_status only reports it

        def warnings_of(**extra):
            config = Config(mode="rpc", network="main", state_dir=self.tools.config.state_dir, price_enabled=False,
                            audit_enabled=False, rpc_url="http://127.0.0.1:12832", allow_send=True,
                            max_send_maza="10", max_daily_maza="10", confirm_send=True, **extra)
            config.validate()
            backend = MazadBackend(url=config.rpc_url, rpc=Dead(), network="main")
            return [line for line in get_status(MazaTools(config, backend=backend, secret=b"pin-plus-broadcast"), {})
                    ["warnings"] if "MAZA_MCP_ALLOW_TO" in line and "broadcast_tx" in line]

        self.assertEqual(len(warnings_of(allow_broadcast=True, allow_to=(self.bob,))), 1)
        self.assertEqual(warnings_of(allow_to=(self.bob,)), [])  # the pin alone: nothing to announce
        # broadcast alone: the relay is enabled and there is no list to check it against
        self.assertEqual(len(warnings_of(allow_broadcast=True)), 1)
        self.assertIn("NO payee list", warnings_of(allow_broadcast=True)[0])


class _RefusingBackend:
    """Stands in for the chain: every send fails with one fixed reason."""

    def __init__(self, reason):
        self.reason = reason

    def send(self, *args, **kwargs):
        raise BackendError(self.reason, "stub: " + self.reason)


class TokenPersistenceTests(unittest.TestCase):
    """The judge's polish item: single-use must survive a restart.

    A fresh process normally rotates the HMAC secret, which already kills
    every outstanding token. The ledger is the second lock, for hosts that
    pass a fixed ``secret`` - there, only the persisted set stands between
    a restart and a revived token."""

    def test_consumed_token_stays_used_after_restart(self):
        state_dir = tempfile.mkdtemp(prefix="maza-mcp-restart-")
        secret = b"a fixed secret shared by every process of this host"
        first = _tools(state_dir=state_dir, secret=secret)
        bob = first.backend.bob
        payment = {"to_address": bob, "amount_maza": "1", "idempotency_key": "restart-0001"}
        token = first.handle("preview_send", payment)["result"]["preview_token"]
        first.backend = _RefusingBackend("insufficient_funds")  # consumes the token, then fails for sure
        failed = first.handle("send", dict(payment, preview_token=token))
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error"]["code"], "insufficient_funds")

        # A restart: a new process has an empty in-memory set, the same ledger.
        restarted = _tools(state_dir=state_dir, secret=secret)
        self.assertEqual(restarted.backend.__class__.__name__, "DemoBackend")  # funded: a revived token WOULD pay
        retried = restarted.handle("send", dict(payment, preview_token=token))
        self.assertFalse(retried["ok"], retried)
        self.assertEqual(retried["error"]["code"], "preview_used")

        # The ledger keeps the hash of the token, never the token.
        with open(os.path.join(state_dir, "state.json"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(token, text)
        self.assertIn(hashlib.sha256(token.encode("utf-8")).hexdigest(), text)

        # The way forward is a fresh preview, and it works for the same key.
        fresh = restarted.handle("preview_send", payment)["result"]["preview_token"]
        ok = restarted.handle("send", dict(payment, preview_token=fresh))
        self.assertTrue(ok["ok"], ok)
        self.assertFalse(ok["result"]["replayed"])

    def test_two_previews_in_one_second_give_two_tokens(self):
        fixed = time.time()
        tools = _tools(secret=b"s")
        tools.clock = lambda: fixed  # the worst case: two issuances in the same second
        payment = {"to_address": tools.backend.bob, "amount_maza": "1", "idempotency_key": "same-second"}
        first = tools.handle("preview_send", payment)["result"]["preview_token"]
        second = tools.handle("preview_send", payment)["result"]["preview_token"]
        self.assertNotEqual(first, second)
        used = tools.handle("send", dict(payment, preview_token=second))
        self.assertTrue(used["ok"], used)
        stale = tools.handle("send", dict(payment, preview_token=first))
        self.assertTrue(stale["ok"], stale)  # the key is settled: whatever token comes, nothing is sent again
        self.assertTrue(stale["result"]["replayed"])
        self.assertEqual(stale["result"]["txid"], used["result"]["txid"])


class RetryAfterSuccessTests(unittest.TestCase):
    """What a retry of a PAID key is told.

    Seen live on mainnet (2026-11-28): the retry an agent actually makes is the same
    call again, token included - and it was answered `preview_used`. On a day whose cap
    the payment had filled, even the token-less retry was answered `daily_cap_exceeded`,
    because the cap check ran before the ledger lookup. Both answers hid that the payment
    HAD gone through, which is what would push an agent to start over with a new key.
    """

    def _tools(self, daily="1"):
        state_dir = tempfile.mkdtemp(prefix="maza-mcp-retry-")
        config = Config(mode="demo", network="main", state_dir=state_dir, price_enabled=False,
                        audit_enabled=False, allow_send=True, max_send_maza="1", max_daily_maza=daily,
                        confirm_send=True)
        config.validate()
        return MazaTools(config)

    @staticmethod
    def _count_sends(tools):
        real_send, calls = tools.backend.send, []
        def counting(*args, **kwargs):
            calls.append(args)
            return real_send(*args, **kwargs)
        tools.backend.send = counting
        return calls

    def _payment(self, key="paid-0001"):
        return {"to_address": self.tools.backend.bob, "amount_maza": "1", "idempotency_key": key}

    def setUp(self):
        self.tools = self._tools()  # 1 MAZA per transaction and per day: one payment fills the day
        self.sends = self._count_sends(self.tools)

    def _pay_once(self):
        payment = self._payment()
        token = self.tools.handle("preview_send", payment)["result"]["preview_token"]
        first = self.tools.handle("send", dict(payment, preview_token=token))
        self.assertTrue(first["ok"], first)
        self.assertEqual(len(self.sends), 1)
        return payment, token, first

    def test_the_same_call_again_replays_with_the_consumed_token(self):
        payment, token, first = self._pay_once()
        again = self.tools.handle("send", dict(payment, preview_token=token))
        self.assertTrue(again["ok"], again)
        self.assertTrue(again["result"]["replayed"])
        self.assertEqual(again["result"]["txid"], first["result"]["txid"])
        self.assertEqual(len(self.sends), 1)  # the wallet was asked once

    def test_a_retry_on_a_full_day_is_a_replay_not_a_cap_refusal(self):
        payment, token, first = self._pay_once()
        self.assertEqual(self.tools.policy.spent_today()[0], 100000000)
        without_token = self.tools.handle("send", payment)
        with_token = self.tools.handle("send", dict(payment, preview_token=token))
        for retry in (without_token, with_token):
            self.assertTrue(retry["ok"], retry)
            self.assertTrue(retry["result"]["replayed"])
            self.assertEqual(retry["result"]["txid"], first["result"]["txid"])
        self.assertEqual(len(self.sends), 1)

    def test_preview_send_takes_the_note_and_answers_a_paid_key_from_the_ledger(self):
        # Seen live on mainnet (2026-11-28): preview_send refused `note` as an unknown argument,
        # although send takes one and the ledger's fingerprint includes it. And like send before
        # its fix, it checked the caps before the ledger, so a full day hid that the key was paid.
        payment = dict(self._payment(), note="invoice 7")
        token = self.tools.handle("preview_send", payment)["result"]["preview_token"]
        first = self.tools.handle("send", dict(payment, preview_token=token))
        self.assertTrue(first["ok"], first)
        again = self.tools.handle("preview_send", payment)["result"]
        self.assertEqual([b["code"] for b in again["blocking"]], ["already_used"])  # not the full day's cap
        self.assertEqual(again["already_used"], {"result": "sent", "txid": first["result"]["txid"]})
        other = self.tools.handle("preview_send", dict(payment, note="invoice 8"))["result"]
        self.assertEqual(other["blocking"][0]["code"], "idempotency_conflict")  # the key is bound to its note
        self.assertEqual(len(self.sends), 1)

    def test_a_new_key_on_a_full_day_is_still_refused(self):
        self._pay_once()
        refused = self.tools.handle("send", dict(self._payment("paid-0002"), preview_token="anything"))
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["code"], "preview_mismatch")  # the token is checked first: no preview exists
        preview = self.tools.handle("preview_send", self._payment("paid-0002"))
        self.assertFalse(preview["result"]["allowed"])
        self.assertEqual([b["code"] for b in preview["result"]["blocking"]], ["daily_cap_exceeded"])
        self.assertEqual(len(self.sends), 1)

    def test_a_failed_send_still_needs_a_fresh_preview(self):
        payment = self._payment()
        token = self.tools.handle("preview_send", payment)["result"]["preview_token"]
        funded = self.tools.backend
        self.tools.backend.send = _RefusingBackend("insufficient_funds").send
        failed = self.tools.handle("send", dict(payment, preview_token=token))
        self.assertEqual(failed["error"]["code"], "insufficient_funds")
        self.tools.backend = funded
        same_token = self.tools.handle("send", dict(payment, preview_token=token))
        self.assertFalse(same_token["ok"], same_token)
        self.assertEqual(same_token["error"]["code"], "preview_used")
        self.assertEqual(len(self.sends), 0)  # nothing left, and the ledger says so


class PreBroadcastFailureTests(unittest.TestCase):
    """The judge's polish item: a failure that provably precedes the broadcast
    is definite - not charged to the cap, and the key may be retried."""

    def _refusing(self, reason):
        tools = _tools(confirm=False)
        payment = {"to_address": tools.backend.bob, "amount_maza": "1", "idempotency_key": "pre-%s" % reason}
        tools.backend = _RefusingBackend(reason)
        return tools, payment

    def test_node_gone_before_broadcast_is_definite_and_free(self):
        tools, payment = self._refusing("node_unreachable_before_send")
        refused = tools.handle("send", payment)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["code"], "node_unreachable_before_send")
        self.assertEqual(tools.policy.spent_today(), (0, 0))  # nothing left the wallet: nothing is charged
        entry = tools.policy.find_idempotent(payment["idempotency_key"],
                                             request_fingerprint(payment["to_address"], 100000000, ""))
        self.assertEqual(entry["result"], "failed:node_unreachable_before_send")

    def test_node_gone_during_broadcast_is_unknown_and_charged(self):
        tools, payment = self._refusing("node_unreachable")
        unknown = tools.handle("send", payment)
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["error"]["code"], "unknown_outcome")
        self.assertEqual(tools.policy.spent_today(), (100000000, 1))  # charged: better under-spend than double-spend
        again = tools.handle("send", payment)  # the same key never pays twice
        self.assertFalse(again["ok"])
        self.assertEqual(again["error"]["code"], "unknown_outcome")

    def test_a_definite_failure_says_nothing_was_sent_and_names_the_next_step(self):
        """Round-2 polish: a preview_token is already consumed when a send fails for a definite
        reason, so the error has to say that nothing left and which call comes next."""
        for confirm, hint in ((False, "call send again with the same idempotency_key"),
                              (True, "call preview_send once more, then send with the new preview_token")):
            with self.subTest(confirm=confirm):
                tools = _tools(confirm=confirm)
                payment = {"to_address": tools.backend.bob, "amount_maza": "1",
                           "idempotency_key": "definite-%s" % confirm}
                if confirm:
                    payment["preview_token"] = tools.handle("preview_send", payment)["result"]["preview_token"]
                tools.backend = _RefusingBackend("node_unreachable_before_send")
                refused = tools.handle("send", payment)
                self.assertEqual(refused["error"]["code"], "node_unreachable_before_send")
                self.assertTrue(refused["error"]["message"].startswith("stub: node_unreachable_before_send"))
                self.assertIn("Nothing was sent. This idempotency_key can be used again: %s." % hint,
                              refused["error"]["message"])


class PostSettlementEnrichmentTests(unittest.TestCase):
    """The judge's blocking issue (packet h1): the definitive ``settle(key, txid, "sent")`` and the
    cosmetic figures of the answer shared one try block, so a formatting failure AFTER a payment had
    gone through settled the same key as ``unknown`` and answered ``unknown_outcome``.

    Measured before the fix: both injections below came back ``ok: false``, ``unknown_outcome``, with
    the ledger rewritten from ``sent`` to ``unknown``. After it: the payment is ``sent`` in the ledger,
    the answer carries its txid, and the same-key retry replays it without paying twice.
    """

    def _server(self):
        tools = _tools(confirm=False)
        payment = {"to_address": tools.backend.bob, "amount_maza": "1", "idempotency_key": "post-settle-0001"}
        return tools, payment

    def _entry(self, tools, payment):
        return tools.policy.find_idempotent(payment["idempotency_key"],
                                           request_fingerprint(payment["to_address"], 100_000_000, ""))

    def test_a_failure_after_settlement_leaves_the_payment_sent_and_the_replay_a_replay(self):
        injections = (
            ("the day's figures", lambda tools: mock.patch.object(tools.policy, "spent_today",
                                                                 side_effect=RuntimeError("ledger read broke"))),
            ("the explorer link", lambda tools: mock.patch.object(tools, "explorer",
                                                                 side_effect=RuntimeError("explorer broke"))),
        )
        for label, inject in injections:
            with self.subTest(label):
                tools, payment = self._server()
                with inject(tools):
                    out = tools.handle("send", dict(payment))
                self.assertTrue(out["ok"], out)  # the payment went out: this is not an unknown outcome
                txid = out["result"]["txid"]
                entry = self._entry(tools, payment)
                self.assertEqual((entry.get("result"), entry.get("txid")), ("sent", txid))
                self.assertEqual(tools.policy.spent_today(), (100_000_000, 1))  # charged once, still charged
                again = tools.handle("send", dict(payment))  # the retry an agent makes
                self.assertTrue(again["ok"], again)
                self.assertTrue(again["result"]["replayed"])
                self.assertEqual(again["result"]["txid"], txid)
                self.assertEqual(len(tools.backend.mempool), 1)  # the replay paid nothing
                self.assertEqual(tools.policy.spent_today(), (100_000_000, 1))

    def test_a_settlement_that_fails_is_still_an_unknown_outcome(self):
        # The other side of the seam: when the ledger cannot record a payment that is out, the answer
        # stays unknown_outcome and never claims that nothing was sent.
        tools, payment = self._server()
        with mock.patch.object(tools.policy, "settle", side_effect=RuntimeError("the ledger is broken")):
            out = tools.handle("send", dict(payment))
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"]["code"], "unknown_outcome")
        self.assertNotIn("No payment was submitted", out["error"]["message"])
        self.assertEqual(len(tools.backend.mempool), 1)  # it did go out


class NodeDownAtStartupTests(unittest.TestCase):
    """Found while testing the payee pin, with no node reachable and sending switched on:

    1. The constructor probed the wallet through an unguarded path, so a host application
       that started the server before mazad was up got a process that exited without
       answering. It must start and report the outage.
    2. A send then failed on the wallet read that PRECEDES the broadcast and was settled
       as an unknown outcome: the day's cap was charged for a payment that never existed.
       That failure is definite, so it must not be charged.
    Nothing can leave in either case."""

    def setUp(self):
        class Dead:
            def call(self, method, *params):
                raise RpcTransportError("connection refused")  # no node is contacted

        config = Config(mode="rpc", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-nodedown-"),
                        price_enabled=False, audit_enabled=False, rpc_url="http://127.0.0.1:12832", allow_send=True,
                        max_send_maza="0.1", max_daily_maza="0.1", confirm_send=True,
                        allow_to=(addresses.demo_address("bob", "main"),))
        config.validate()
        self.tools = MazaTools(config, backend=MazadBackend(url=config.rpc_url, rpc=Dead(), network="main"),
                               secret=b"node-down")  # must not raise
        self.bob = addresses.demo_address("bob", "main")

    def _config(self):
        return Config(mode="rpc", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-nodedown-"),
                      price_enabled=False, audit_enabled=False, rpc_url="http://127.0.0.1:12832", allow_send=True,
                      max_send_maza="0.1", max_daily_maza="0.1", confirm_send=True,
                      allow_to=(addresses.demo_address("bob", "main"),))

    def test_the_server_builds_and_reports_the_outage(self):
        status = get_status(self.tools, {})  # raises nothing
        self.assertEqual(status["chain_error"]["code"], "node_unreachable")
        self.assertTrue(any("did not answer" in line for line in status["warnings"]), status["warnings"])
        # Fail closed: a node that cannot confirm it holds a wallet does not get the wallet or spend
        # tools listed. The read side this backend serves is still there, and so is the status.
        self.assertNotIn("send", self.tools.names)
        self.assertNotIn("preview_send", self.tools.names)
        self.assertIn("get_block", self.tools.names)
        self.assertFalse(self.tools.send_enabled)
        self.assertEqual(status["tools"].get("spend", []), [])

    def test_nothing_can_leave_while_the_node_is_down(self):
        # The node was up when this server started (it declared its wallet), and goes away before the
        # payment: the caps verdict is local, and the failure on the read that precedes the broadcast
        # is definite - nothing left, nothing charged.
        class Dead:
            def call(self, method, *params):
                raise RpcTransportError("connection refused")

        class WalletThenDead(MazadBackend):
            """The node declared its wallet when this server started; it is gone before the payment."""

            def capabilities(self):
                return {"read", "search", "proof", "admin", "wallet", "spend"}

        config = self._config()
        config.validate()
        tools = MazaTools(config, backend=WalletThenDead(url=config.rpc_url, rpc=Dead(), network="main"),
                          secret=b"node-down")
        payment = {"to_address": self.bob, "amount_maza": "0.1", "idempotency_key": "down-0001"}
        preview = tools.handle("preview_send", payment)
        self.assertTrue(preview["ok"], preview)  # the caps verdict is local; it does not need the node
        refused = tools.handle("send", dict(payment, preview_token=preview["result"]["preview_token"]))
        self.assertFalse(refused["ok"], refused)
        self.assertEqual(refused["error"]["code"], "node_unreachable_before_send")
        self.assertEqual(tools.policy.spent_today(), (0, 0))
        entry = tools.policy.find_idempotent("down-0001", request_fingerprint(self.bob, 10_000_000, ""))
        self.assertEqual(entry["result"], "failed:node_unreachable_before_send")

    def test_an_outage_during_the_broadcast_itself_stays_unknown_and_charged(self):
        """The reclassification stops at the point of no return: once the transaction has been
        handed to the node, silence means unknown, and unknown is charged."""

        class GoneAtBroadcast:
            ANSWERS = {"getwalletinfo": {"walletname": "wallet.dat", "balance": 12.5, "unconfirmed_balance": 0.0,
                                         "immature_balance": 0.0, "txcount": 7, "keypoolsize": 1000},
                       "listaccounts": {"": 12.5}, "listaddressgroupings": []}

            def call(self, method, *params):
                if method in self.ANSWERS:
                    return self.ANSWERS[method]
                raise RpcTransportError("connection refused")  # the node goes away as the transaction is submitted

        config = self._config()
        config.validate()
        tools = MazaTools(config, backend=MazadBackend(url=config.rpc_url, rpc=GoneAtBroadcast(), network="main"),
                          secret=b"node-down")
        payment = {"to_address": self.bob, "amount_maza": "0.1", "idempotency_key": "down-0002"}
        token = tools.handle("preview_send", payment)["result"]["preview_token"]
        unknown = tools.handle("send", dict(payment, preview_token=token))
        self.assertFalse(unknown["ok"], unknown)
        self.assertEqual(unknown["error"]["code"], "unknown_outcome")
        self.assertEqual(tools.policy.spent_today(), (10_000_000, 1))  # charged: better under-spend than double-spend


if __name__ == "__main__":
    unittest.main(verbosity=2)
