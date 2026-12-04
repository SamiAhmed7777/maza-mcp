"""The node backend's wallet path, read off what it hands to a scripted node.

``MazadBackend.send`` moves real money: the wallet's own ``sendtoaddress`` by default and, when
MAZA_MCP_SPEND_FROM is configured, a transaction the backend builds and signs itself - that
path's tests are in test_mazad_restricted.py. Before this module no offline test ran the wallet
path; the live daemon test checks refusals on a wallet that holds nothing. Here the node is a
script. The node's status, blocks, transactions, search and proof are in test_mazad_chain.py;
its unspent outputs, new addresses, transaction list, relay, diagnostics and admin passthrough in
test_mazad_reads.py; the stand-ins these files use are in mazad_harness.py. Two classes here also
go through the tool layer: the net kept under a payment that ends in a crash, and a note the
request text cannot carry. Every call is recorded, so a test reads the methods the backend
called, in order, with their exact arguments - and what the backend concluded from the answers it
had scripted.

Where the expected answers come from:

* the RPC surface, read on a real MazaCore 0.16.3 daemon
  (no funds, nothing signed, nothing broadcast): ``sendtoaddress "address" amount ( "comment"
  "comment_to" subtractfeefromamount ...)``.
* the backend's own contract (its docstrings): nothing goes on the wire before the build is
  sound; a failure that provably precedes the broadcast is definite and says that nothing was
  sent; silence after the point of no return is an unknown outcome and does not claim that
  nothing was sent.
"""


import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from mazad_harness import JsonRpcClient, Node, PAYEE, RpcError, SILENCE, backend, error_of, main_address, script  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.jsonrpc import RpcParamError  # noqa: E402
from mazad_harness import BackendError  # noqa: E402
from maza_mcp.policy import request_fingerprint  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402
from outcome_harness import refusal_of  # noqa: E402


class WalletPathTests(unittest.TestCase):
    """The default path: the node's own sendtoaddress, its fee read back from the wallet."""

    def test_the_node_is_asked_for_the_payment_with_address_amount_note_and_no_fee_subtraction(self):
        node = Node(**script(sendtoaddress=lambda node, *params: "cd" * 32,
                             gettransaction=lambda node, txid: {"fee": -0.00000605}))
        result = backend(node).send(PAYEE, 100000, "lunch", None)
        params = node.calls_to("sendtoaddress")[0]
        self.assertEqual((params[0], int(params[1]), params[2], params[3], params[4]),
                         (PAYEE, 100000, "lunch", "", False))
        self.assertIn('"params": ["%s", 0.00100000, "lunch", "", false]' % PAYEE,
                      JsonRpcClient._request_text("sendtoaddress", params))
        self.assertEqual((result["txid"], result["amount_sats"], result["fee_sats"]), ("cd" * 32, 100000, 605))
        self.assertEqual((result["inputs_used"], result["change_sats"], result["confirmations"],
                          result["coin_scope"]), (None, None, 0, "wallet-default"))

    def test_the_fee_is_left_unknown_when_the_node_does_not_name_one(self):
        answers = ({"amount": -0.001}, {"fee": None}, RpcError(-5, "Invalid or non-wallet transaction id"))
        for answer in answers:
            with self.subTest(answer=answer):
                node = Node(**script(sendtoaddress=lambda node, *params: "cd" * 32, gettransaction=answer))
                self.assertIsNone(backend(node).send(PAYEE, 100000, "", None)["fee_sats"])

    def test_the_fee_is_reported_as_what_was_paid_whichever_sign_the_node_gives(self):
        for given, paid in ((-0.00000605, 605), (0.00000605, 605), (0.0, 0)):
            with self.subTest(given=given):
                node = Node(**script(sendtoaddress=lambda node, *params: "cd" * 32, gettransaction={"fee": given}))
                self.assertEqual(backend(node).send(PAYEE, 100000, "", None)["fee_sats"], paid)

    def test_a_fee_the_node_cannot_report_readably_is_left_unknown_once_the_payment_is_accepted(self):
        # The node has taken the payment by now; reading its fee back is for the report only.
        for answer in ({"fee": "abc"}, ["not", "a", "dict"], 7):
            with self.subTest(answer=answer):
                node = Node(**script(sendtoaddress=lambda node, *params: "cd" * 32, gettransaction=answer))
                try:
                    result = backend(node).send(PAYEE, 100000, "", None)
                except Exception as exc:  # noqa: BLE001 - the claim under test is that nothing escapes
                    self.fail("an accepted payment was failed by its own fee read-back: %s" % (exc,))
                self.assertEqual((result["txid"], result["fee_sats"]), ("cd" * 32, None))
                self.assertEqual(len(node.calls_to("sendtoaddress")), 1)

    def test_nothing_is_asked_of_the_node_beyond_the_wallet_probe_when_no_wallet_is_loaded(self):
        node = Node(getwalletinfo=RpcError(-18, "wallet not found"))
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "", None))
        self.assertEqual(exc.reason, "no_wallet")
        self.assertEqual(node.methods(), ["getwalletinfo"])

    def test_a_node_that_stayed_silent_before_anything_was_built_is_named_so(self):
        node = Node(getwalletinfo=SILENCE)
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "", None))
        self.assertEqual(exc.reason, "node_unreachable_before_send")
        self.assertIn("nothing was sent", exc.message)
        self.assertNotIn("sendtoaddress", node.methods())

    def test_a_note_longer_than_100_characters_stops_before_the_wire(self):
        node = Node(**script())
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "n" * 101, None))
        self.assertEqual(exc.reason, "invalid_note")
        self.assertNotIn("sendtoaddress", node.methods())
        node = Node(**script(sendtoaddress=lambda node, *params: "cd" * 32))
        backend(node).send(PAYEE, 100000, "  " + "n" * 99 + "  ", None)     # trimmed: 99 characters
        self.assertEqual(node.calls_to("sendtoaddress")[0][2], "n" * 99)

    def test_silence_at_the_point_of_sending_is_an_unknown_outcome(self):
        node = Node(**script(sendtoaddress=SILENCE))
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "", None))
        self.assertEqual(exc.reason, "node_unreachable")
        self.assertNotIn("nothing was sent", exc.message)

    def test_the_nodes_own_refusals_keep_their_meaning_and_are_not_retried(self):
        rows = ((-6, "Insufficient funds", "insufficient_funds"),
                (-13, "Error: Please enter the wallet passphrase with walletpassphrase first.", "wallet_locked"),
                (-5, "Invalid Maza address", "invalid_address"),
                (-8, "Invalid parameter", "invalid_parameter"),
                (-1, "some other error", "rpc_error"))
        for code, message, reason in rows:
            with self.subTest(code=code):
                node = Node(**script(sendtoaddress=RpcError(code, message)))
                self.assertEqual(error_of(lambda: backend(node).send(PAYEE, 100000, "", None)).reason, reason)
                self.assertEqual(len(node.calls_to("sendtoaddress")), 1)


class CrashAfterAcceptanceTests(unittest.TestCase):
    """Through the dispatcher: the tool layer's own net for a payment that ends in anything but a
    BackendError. A line tracer showed on 2026-11-29 that no test ran these lines."""

    def test_a_crash_while_the_payment_was_being_sent_is_unknown_and_charged(self):
        class Crashing:
            def capabilities(self):
                # A test double says what it can do: the registry no longer guesses a capability
                # from the configuration, so a bare object exposes nothing.
                return {"spend"}

            def send(self, *args, **kwargs):
                raise RuntimeError("the node's answer could not be read")

        config = Config(mode="rpc", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-crash-"),
                        price_enabled=False, audit_enabled=False, allow_send=True, max_send_maza="10",
                        max_daily_maza="10", confirm_send=False, rpc_url="http://127.0.0.1:1",
                        allow_to=(main_address(),))
        config.validate()
        tools = MazaTools(config, backend=Crashing())
        payee = main_address()  # the tool layer checks the address before anything; the node never sees it here
        payment = {"to_address": payee, "amount_maza": "1", "idempotency_key": "crash-0001"}
        unknown = tools.handle("send", payment)
        self.assertEqual((unknown["ok"], unknown["error"]["code"]), (False, "unknown_outcome"))
        self.assertIn("RuntimeError happened while the payment was being submitted", unknown["error"]["message"])
        self.assertIn("list_transactions", unknown["error"]["message"])
        self.assertNotIn("Nothing was sent", unknown["error"]["message"])
        self.assertEqual(tools.policy.spent_today(), (100000000, 1))  # charged: better under-spend than double-spend
        entry = tools.policy.find_idempotent("crash-0001", request_fingerprint(payee, 100000000, ""))
        self.assertEqual(entry["result"], "unknown")
        again = tools.handle("send", payment)  # the same key never pays twice
        self.assertEqual(again["error"]["code"], "unknown_outcome")


class ReservedNoteTests(unittest.TestCase):
    """A note spelled like one of the request text's amount markers. The transport refuses to build
    the request; that refusal must be a definite one - through the backend, and through the
    dispatcher, where nothing may turn it into an unknown outcome or charge the cap."""

    REFUSAL = ("a parameter is spelled like an amount marker (__maza_amount_0__), "
               "which the request text reserves for its own amounts")

    def refusing(self, node, address, amount, note, *rest):
        # what the real transport raises while the text is built (tests/test_jsonrpc.py), in its place
        raise RpcParamError(self.REFUSAL)

    def test_through_the_backend_it_is_a_definite_refusal_that_names_the_parameter(self):
        node = Node(**script(sendtoaddress=self.refusing))
        exc = refusal_of(lambda: backend(node).send(PAYEE, 100000, "__maza_amount_0__", None), BackendError)
        self.assertEqual(exc.reason, "invalid_params")
        self.assertEqual(exc.message, "The request to the node could not be built, so the node was not asked (%s)."
                                      % self.REFUSAL)

    def test_through_the_dispatcher_it_is_not_an_unknown_outcome_and_nothing_is_charged(self):
        config = Config(mode="rpc", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-note-"),
                        price_enabled=False, audit_enabled=False, allow_send=True, max_send_maza="10",
                        max_daily_maza="10", confirm_send=False, rpc_url="http://127.0.0.1:1",
                        allow_to=(main_address(),))
        config.validate()
        tools = MazaTools(config, backend=backend(Node(**script(sendtoaddress=self.refusing))))
        payment = {"to_address": main_address(), "amount_maza": "1", "idempotency_key": "note-0001",
                   "note": "__maza_amount_0__"}
        for attempt in range(2):  # the same request may be tried again: nothing was ever sent for it
            refused = tools.handle("send", payment)
            self.assertEqual((refused["ok"], refused["error"]["code"]), (False, "invalid_params"), refused)
            self.assertIn("Nothing was sent", refused["error"]["message"])
            self.assertIn("This idempotency_key can be used again", refused["error"]["message"])
            self.assertNotIn("unknown", refused["error"]["message"])
            self.assertEqual(tools.policy.spent_today(), (0, 0))
        changed = tools.handle("send", dict(payment, note="rent"))  # the same key is for one payment
        self.assertEqual((changed["ok"], changed["error"]["code"]), (False, "idempotency_conflict"), changed)
