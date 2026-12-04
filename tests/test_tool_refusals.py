"""The refusals and warnings the tools answer with, branch by branch.

Found by a line-by-line coverage reading after the dollar limits were built (a thread-aware
tracer): the main flows were tested, most refusal and warning branches of tools.py were not, and
two of the sentences were not true any more. Each test here drives one branch and asserts the
sentence the agent reads, as it comes back from the tool.

- PreviewBlockingTests: what preview_send lists as blocking, and why.
- PreviewWarningTests: what it warns about.
- DisabledSpendingTests: the send_disabled refusals, which no consistent server reaches: they
  are the second lock, so they are driven through the listing and the flag directly.
- StatusWarningTests: what get_status warns about (the unreadable ledger, the audit log).
- WalletWarningTests: get_wallet_info's warnings.
- AnswerTextTests: smaller answers: inspect_address's node error, parse_uri's network warning,
  convert's non-positive rate and its stale price, the merkle notes, block references, dollar
  formatting.
- UriWarningTests: a URI whose address is malformed.
- RelayRefusalTests: the two refusals of broadcast_tx before anything is relayed.
- AddressKindTests: get_address's answer when the data source names no kind.
- ConfirmStepTests: a key reused for another payment on a server that confirms.
"""

import os
import io
import contextlib
import sys
import tempfile
import unittest
from decimal import Decimal
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from maza_mcp import addresses  # noqa: E402
from maza_mcp.money import COIN, MAX_MONEY_SATS, from_sats_trimmed  # noqa: E402
from maza_mcp.tools import ToolError, _block_ref, _fmt_usd, broadcast_tx  # noqa: E402
from limit_harness import Prices  # noqa: E402
from tool_harness import (Relay, answered, capped, make_tools, outcome, refuse,  # noqa: E402
                          raw_tx, rpc_server, verdict)

LEDGER_WARNING = ("The spend ledger is unreadable: sends are refused until the state file is fixed "
                  "or moved aside and the server is restarted.")
BOB = addresses.demo_address("bob", "main")
ALICE = addresses.demo_address("alice", "main")
OTHER_NETWORK = addresses.demo_address("bob", "test")


def blocking(envelope):
    return [item["code"] for item in envelope["result"]["blocking"]]


def reason(envelope, code):
    return [item for item in envelope["result"]["blocking"] if item["code"] == code][0]


def preview(tools, amount="1", to=BOB, key="preview-0001"):
    return tools.handle("preview_send", {"to_address": to, "amount_maza": amount, "idempotency_key": key})


class PreviewBlockingTests(unittest.TestCase):
    def test_an_address_that_is_not_one_is_blocking_and_gives_the_address_modules_reason(self):
        out = preview(capped(), to="not an address")
        self.assertEqual(blocking(out), ["invalid_address"])
        # the reason is the address module's own; this module keeps no second wording of it
        self.assertEqual(reason(out, "invalid_address")["message"],
                         "Not a valid MAZA address (%s)." % addresses.inspect("not an address")["reason"])
        self.assertEqual((out["result"]["allowed"], "preview_token" in out["result"]), (False, False))

    def test_an_address_of_another_network_is_blocking(self):
        out = preview(capped(), to=OTHER_NETWORK)
        self.assertEqual(blocking(out), ["wrong_network"])
        self.assertEqual(reason(out, "wrong_network")["message"],
                         "This is a test-network address; this server works on main.")

    def test_an_address_off_the_operators_list_is_blocking(self):
        out = preview(capped(allow_to=[ALICE]))
        self.assertEqual(blocking(out), ["payee_not_allowed"])
        self.assertIn("MAZA_MCP_ALLOW_TO", reason(out, "payee_not_allowed")["message"])

    def test_an_allowed_payment_carries_no_blocking_reason(self):
        out = preview(capped())
        self.assertEqual((out["ok"], out["result"]["blocking"], out["result"]["allowed"]), (True, [], True))

    def test_a_payment_the_wallet_cannot_fund_is_blocking_with_what_it_has(self):
        tools = capped(max_send_maza="5000", max_daily_maza="5000")  # the caps are not what stops this one
        out = preview(tools, amount="2000")
        self.assertEqual(blocking(out), ["insufficient_funds"])
        why, result = reason(out, "insufficient_funds"), out["result"]
        self.assertEqual(why["available_sats"], result["spendable_sats"])
        self.assertLess(why["available_sats"], 2000 * COIN)
        # both numbers in the short form, as the preview reports the amount itself
        self.assertEqual(why["message"], "Not enough spendable balance in scope: have %s MAZA, need %s MAZA plus "
                                         "the fee." % (result["spendable_maza_short"], result["amount_maza_short"]))
        self.assertEqual(result["amount_maza_short"], from_sats_trimmed(2000 * COIN))


class PreviewWarningTests(unittest.TestCase):
    def test_a_fee_larger_than_the_payment_is_a_warning_and_the_preview_still_passes(self):
        out = preview(capped(), amount="0.00000001")
        fee = out["result"]["estimate"]["fee_sats"]
        self.assertGreater(fee, 1)
        self.assertIn("The estimated fee (%s MAZA) is larger than the payment." % from_sats_trimmed(fee),
                      out["result"]["warnings"])
        self.assertEqual(out["result"]["blocking"], [])

    def test_a_fallback_rate_a_stale_estimate_and_a_large_payment_are_each_a_warning(self):
        tools = capped()
        tools.backend.fee_estimate = lambda sats: {"fee_sats": 3740, "fee_reason": "fallback", "stale": True}
        out = preview(tools, amount="1000")
        self.assertIn("The node had no fee estimate: the wallet's fallback rate is in force.", out["result"]["warnings"])
        self.assertIn("The fee estimate is older than 30 minutes.", out["result"]["warnings"])
        self.assertIn("This payment is 1,000 MAZA or more: read the amount to the person who asked before sending.",
                      out["result"]["warnings"])

    def test_an_amount_below_the_thousand_is_not_called_large(self):
        warnings = preview(capped(), amount="999.99")["result"]["warnings"]
        self.assertEqual([text for text in warnings if "1,000 MAZA" in text], [])


class DisabledSpendingTests(unittest.TestCase):
    """The two send_disabled refusals are a second lock. MazaTools.send_enabled is true whenever the
    tool is listed (a demo server may send its toy coins; an rpc server lists send only when
    MAZA_MCP_ALLOW_SEND is on), so no consistent server reaches them: they are driven here through
    the listing and the flag, which is what a future wiring mistake would look like."""

    def test_send_refuses_when_it_is_listed_on_a_server_that_cannot_spend(self):
        state = tempfile.mkdtemp(prefix="maza-mcp-tool-refusals-")
        relay = Relay()
        tools = rpc_server(state, relay)  # sending is off here, so `send` is not listed
        self.assertEqual((tools.send_enabled, "send" in tools.names), (False, False))
        with mock.patch.object(tools, "names", list(tools.names) + ["send"]):
            refused = tools.handle("send", {"to_address": BOB, "amount_maza": "1", "idempotency_key": "send-0001"})
        self.assertEqual((refused["ok"], refused["error"]["code"]), (False, "send_disabled"))
        # Both pairs are named: since the dollar limits exist, the coins are not the only way in.
        self.assertEqual(refused["error"]["message"],
                         "Spending is switched off on this server. The operator must set MAZA_MCP_ALLOW_SEND=1 "
                         "together with the spend limits, in one unit: in dollars (MAZA_MCP_MAX_SEND_USD and "
                         "MAZA_MCP_MAX_DAILY_USD; mainnet only, with the price on) or in coins "
                         "(MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA). preview_send still shows whether "
                         "a payment would pass.")
        self.assertEqual(relay.relayed, [])

    def test_the_preview_lists_it_too_and_hands_out_no_token(self):
        tools = capped()
        with mock.patch.object(tools, "send_enabled", False):
            out = preview(tools)
        self.assertEqual(blocking(out), ["send_disabled"])
        self.assertEqual(out["result"]["blocking"][0]["message"], "Spending is switched off on this server "
                                                                 "(MAZA_MCP_ALLOW_SEND).")
        self.assertEqual((out["result"]["allowed"], "preview_token" in out["result"]), (False, False))


class StatusWarningTests(unittest.TestCase):
    def test_status_warns_that_an_unreadable_ledger_needs_a_restart_and_send_is_refused(self):
        # MEASURED before this test (publish/probe_ledger_recovery.py): a running server does not
        # re-read a ledger it could not load. The warning used to end "until it is fixed".
        state = tempfile.mkdtemp(prefix="maza-mcp-tool-refusals-")
        os.mkdir(os.path.join(state, "state.json"))  # the ledger's path is a directory: it cannot be read
        tools = make_tools(state_dir=state, allow_send=True, max_send_maza="10", max_daily_maza="10")
        status = tools.handle("get_status", {})
        self.assertTrue(status["ok"], status)
        self.assertIn(LEDGER_WARNING, status["result"]["warnings"])
        refused = tools.handle("send", {"to_address": BOB, "amount_maza": "1", "idempotency_key": "send-0002"})
        # The refusal send meets is the ledger lookup's own; it is pinned as it reads. (It does not
        # say that a restart is needed: get_status's warning above does. Listed for the operator.)
        self.assertEqual(refused["error"]["code"], "state_unreadable")
        self.assertEqual(refused["error"]["message"],
                         "The spend ledger could not be read (%s)." % tools.policy.health()["load_error"])
        self.assertEqual(len(tools.backend.mempool), 0)

    def test_a_readable_ledger_brings_no_such_warning(self):
        warnings = capped().handle("get_status", {})["result"]["warnings"]
        self.assertEqual([text for text in warnings if "spend ledger is unreadable" in text], [])

    def test_status_counts_the_audit_writes_that_failed_and_says_calls_go_on(self):
        state = tempfile.mkdtemp(prefix="maza-mcp-tool-refusals-")
        os.mkdir(os.path.join(state, "audit.jsonl"))  # the log's path is a directory: nothing can be appended
        tools = make_tools(state_dir=state, audit_enabled=True)
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            first = tools.handle("get_status", {})  # one recorded call, one failed write
            failed = tools.audit.failures
            warnings = tools.handle("get_status", {})["result"]["warnings"]
        self.assertTrue(first["ok"], first)  # a failed audit write does not fail the call
        self.assertEqual(failed, 1)  # the second call's own write fails after it has read the count
        self.assertEqual(tools.audit.failures, 2)
        self.assertEqual(said.getvalue().count("audit log not writable"), 1)  # said once, then counted
        self.assertIn("The audit log could not be written 1 time(s); tool calls continue.", warnings)


class WalletWarningTests(unittest.TestCase):
    LOCKED = ("The wallet is encrypted and locked: send will fail until it is unlocked on the node "
              "(walletpassphrase). Do not send the passphrase through this server.")

    def test_a_locked_wallet_with_several_accounts_and_a_small_keypool_is_warned_about(self):
        tools = capped()
        tools.backend.wallet_info = lambda: {"balance_sats": 5, "encrypted": True, "unlocked": False,
                                             "multi_account": True, "keypool_size": 4, "addresses": []}
        info = tools.handle("get_wallet_info", {})
        self.assertTrue(info["ok"], info)
        self.assertEqual(info["result"]["warnings"], [
            self.LOCKED,
            "The wallet holds several accounts. Without MAZA_MCP_SPEND_FROM, send may take coins from any of them.",
            "The keypool is small (4): run keypoolrefill on the node before requesting more addresses.",
            "send may spend the WHOLE wallet balance (no MAZA_MCP_SPEND_FROM)."])

    def test_an_unlocked_wallet_with_one_account_and_a_full_keypool_brings_no_warning(self):
        tools = capped()
        tools.backend.wallet_info = lambda: {"balance_sats": 5, "encrypted": True, "unlocked": True,
                                             "multi_account": False, "keypool_size": 100, "addresses": []}
        self.assertEqual(tools.handle("get_wallet_info", {})["result"]["warnings"],
                         ["send may spend the WHOLE wallet balance (no MAZA_MCP_SPEND_FROM)."])

    def test_a_spend_scope_naming_an_address_without_balance_is_warned_about(self):
        tools = capped(spend_from=[ALICE])
        tools.backend.wallet_info = lambda: {"balance_sats": 5, "addresses": []}
        self.assertEqual(tools.handle("get_wallet_info", {})["result"]["warnings"],
                         ["MAZA_MCP_SPEND_FROM names addresses with no balance in this wallet: %s" % ALICE])


class AnswerTextTests(unittest.TestCase):
    def test_inspect_address_reports_the_nodes_failure_instead_of_failing(self):
        tools = make_tools()
        tools.backend.node_validate = refuse
        out = tools.handle("inspect_address", {"address": BOB})
        self.assertTrue(out["ok"], out)
        self.assertEqual((out["result"]["valid"], out["result"]["node"]), (True, {"error": "node_unreachable"}))

    def test_a_uri_for_another_network_parses_and_warns(self):
        out = make_tools().handle("parse_uri", {"uri": "maza:%s?amount=5" % OTHER_NETWORK})
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"]["on_this_network"], False)
        self.assertEqual(out["result"]["amount_sats"], 5 * COIN)
        self.assertEqual(out["result"]["warnings"], ["The address in this URI is for the test network; "
                                                     "this server works on main."])

    def test_a_price_of_zero_refuses_a_conversion(self):
        tools = make_tools(prices=Prices(usd="0"))
        refused = tools.handle("convert", {"to": "usd", "amount_maza": "1"})
        self.assertEqual((refused["ok"], refused["error"]["code"]), (False, "price_unavailable"))
        self.assertEqual(refused["error"]["message"],
                         "The price source returned a non-positive rate; no conversion is possible.")

    def test_a_stale_price_refuses_a_conversion_with_its_age(self):
        # The operator's decision: fifteen minutes, then refuse. Before: a stale price was converted at.
        tools = make_tools(prices=Prices(age=901, stale=True))
        refused = tools.handle("convert", {"to": "maza", "usd": "1"})
        self.assertEqual(refused["ok"], False, refused)
        self.assertEqual(refused["error"]["code"], "price_unavailable")
        self.assertEqual(refused["error"]["message"],
                         "No conversion is made: the price held is 901 s old, and only a price younger than "
                         "900 s is converted at. The other choice is a FRESH quote: get_price asks the feeds now "
                         "(the venue is retried every 60 s and the dollar rates every 600 s, and a round that "
                         "answers replaces this one), so ask again once a fresh quote is held. A dollar limit has "
                         "a second way round that needs no price at all: state it in coins with "
                         "MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA (or set_spend_limits with "
                         "max_send_maza and max_daily_maza). There is no pinned price to convert at: this server "
                         "holds no override, and a stale quote is never converted at. Never guess a rate.")
    def test_a_proof_that_does_not_climb_says_so_and_one_that_could_not_be_checked_says_that(self):
        tools = make_tools()
        args = {"height": 2, "txid": "ab" * 32}
        tools.backend.proof = lambda height, txid: {"verified": False, "branch": [], "pos": 0}
        out = tools.handle("get_merkle_proof", args)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"]["note"], "VERIFICATION FAILED: this branch does not climb to the block's "
                                                "merkle root. Do not treat the transaction as confirmed by this proof.")
        tools.backend.proof = lambda height, txid: {"verified": None, "branch": [], "pos": 0}
        out = tools.handle("get_merkle_proof", args)
        self.assertEqual(out["result"]["note"], "Could not be checked here (the block was not available). Call "
                                                "verify_merkle_proof with a merkleroot you trust.")

    def test_a_position_beyond_the_branch_is_refused_with_the_rule(self):
        refused = make_tools().handle("verify_merkle_proof", {"txid": "ab" * 32, "merkleroot": "cd" * 32,
                                                              "merkle": [], "pos": 1})
        self.assertEqual((refused["error"]["code"], refused["error"]["message"]),
                         ("invalid_argument", "pos must be < 2**len(branch) (1)"))

    def test_a_block_reference_that_is_a_boolean_or_a_negative_height_is_refused(self):
        tools = make_tools()
        for bad in (True, -1):
            refused = tools.handle("get_block", {"height_or_hash": bad})
            self.assertEqual((refused["ok"], refused["error"]["code"]), (False, "invalid_argument"), bad)
        # and the rule itself, where the tools share it
        for bad, message in ((True, "height_or_hash must be a block height (integer) or a 64-hex block hash."),
                             (-1, "A block height is a non-negative integer.")):
            with self.assertRaises(ToolError) as caught:
                _block_ref(bad)
            self.assertEqual((caught.exception.code, caught.exception.message), ("invalid_argument", message))

    def test_dollar_text_uses_cents_from_one_dollar_and_eight_places_below(self):
        self.assertEqual(_fmt_usd(Decimal("12")), "12.00")
        self.assertEqual(_fmt_usd(Decimal("1")), "1.00")  # the boundary takes cents
        self.assertEqual(_fmt_usd(Decimal("1E+15")), "1000000000000000.00")  # no exponent, no lost digits
        self.assertEqual(_fmt_usd(Decimal("1.005")), "1.01")  # half up, on the exact decimal
        self.assertEqual(_fmt_usd(Decimal("0.004")), "0.00400000")
        self.assertEqual(_fmt_usd(Decimal("0")), "0.00")
        for not_a_number in ("NaN", "Infinity", "-Infinity"):  # no text at all, rather than a wrong one
            self.assertEqual(outcome(lambda value=not_a_number: _fmt_usd(Decimal(value))), None)


class UriWarningTests(unittest.TestCase):
    def test_a_uri_whose_address_is_malformed_warns_with_the_address_modules_reason(self):
        tools = capped()
        out = answered(tools, "parse_uri", {"uri": "maza:notanaddress?amount=5"})
        self.assertEqual((out.get("escaped"), out.get("ok")), (None, True))
        result = out["result"]
        self.assertEqual((result.get("address_valid"), result.get("address"), result.get("amount_sats")),
                         (False, "notanaddress", 5 * COIN))
        reason = addresses.inspect("notanaddress")["reason"]
        self.assertEqual(result.get("warnings"),
                         ["The address in this URI is not a well-formed MAZA address (%s)." % reason])


class RelayRefusalTests(unittest.TestCase):
    def setUp(self):
        self.relay = Relay()
        self.tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-refusals-"), self.relay, allow_broadcast=True,
                                max_send_maza="10", max_daily_maza="10")  # a server that may broadcast is capped

    def test_a_malformed_raw_transaction_is_refused_before_anything_is_relayed(self):
        out = answered(self.tools, "broadcast_tx", {"raw_tx_hex": "zz" * 40})
        self.assertEqual(verdict(out)[:2], (False, "invalid_tx"))
        self.assertEqual(self.relay.relayed, [])

    def test_a_transaction_that_carries_no_value_is_refused(self):
        out = answered(self.tools, "broadcast_tx", {"raw_tx_hex": raw_tx(0)})
        self.assertEqual(verdict(out), (False, "invalid_tx", "The transaction carries no value."))
        self.assertEqual(self.relay.relayed, [])
        self.assertEqual(self.tools.policy.spent_today()[1], 0)  # the day is not charged for it

    def test_a_transaction_above_the_money_supply_is_refused_by_the_decoder(self):
        # Measured: the decoder's own words, before any cap is consulted.
        out = answered(self.tools, "broadcast_tx", {"raw_tx_hex": raw_tx(MAX_MONEY_SATS + 1)})
        self.assertEqual(verdict(out), (False, "invalid_tx", "output 0 claims more than the whole money supply"))
        self.assertEqual(self.relay.relayed, [])
        self.assertEqual(self.tools.policy.spent_today()[1], 0)


class AddressKindTests(unittest.TestCase):
    def test_an_answer_that_names_no_kind_gets_the_checked_one(self):
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-refusals-"), Relay())
        tools.backend.address_info = lambda address, limit: {"balance_sats": 0, "tx_count": 0, "transactions": []}
        out = answered(tools, "get_address", {"address": ALICE})
        self.assertEqual((out.get("escaped"), out.get("ok")), (None, True))
        result = out["result"]
        self.assertEqual((result.get("kind"), result.get("network"), result.get("explorer_url")),
                         ("p2pkh", "main", None))


class ConfirmStepTests(unittest.TestCase):
    def test_a_key_reused_for_another_payment_is_a_conflict_and_never_a_second_payment(self):
        tools = capped(confirm_send=True)
        args = {"to_address": BOB, "amount_maza": "1", "idempotency_key": "dup-0001"}
        first = tools.handle("preview_send", args)["result"]
        self.assertTrue(first.get("allowed") and "preview_token" in first, first)  # a preview with a key issues a token
        token = first["preview_token"]
        self.assertTrue(tools.handle("send", dict(args, preview_token=token))["ok"])
        other = dict(args, amount_maza="2")
        # The ledger answers in the preview: the conflict is listed as blocking, and no token is issued.
        preview = tools.handle("preview_send", other)["result"]
        self.assertEqual([reason["code"] for reason in preview["blocking"]], ["idempotency_conflict"])
        self.assertNotIn("preview_token", preview)
        # So send has no token to accept: it asks for one, or refuses the first payment's as not this payment's.
        self.assertEqual(verdict(answered(tools, "send", other))[:2], (False, "confirmation_required"))
        self.assertEqual(verdict(answered(tools, "send", dict(other, preview_token=token)))[:2], (False, "preview_mismatch"))
        self.assertEqual((len(tools.backend.mempool), tools.policy.spent_today()[1]), (1, 1))

    def test_a_preview_without_a_key_is_refused_whether_or_not_confirmation_is_asked_for(self):
        # `allowed` promises that send would go through. send requires an idempotency_key, always,
        # in its schema, so a preview that does not name the key cannot make that promise. It is
        # refused at the door, the same way send would refuse it, and the same way whether or not
        # this server asks for a confirmation.
        for confirm in (True, False):
            tools = capped(confirm_send=confirm)
            preview = answered(tools, "preview_send", {"to_address": BOB, "amount_maza": "1"})
            # A refusal, not a crash: the answer names the argument that is missing.
            self.assertEqual((preview.get("escaped"), preview.get("ok")), (None, False), confirm)
            self.assertEqual(preview["error"]["code"], "invalid_argument", confirm)
            self.assertIn("idempotency_key", preview["error"]["message"], confirm)
        # The tool says so in its own description, so an agent that reads it is not left guessing.
        from maza_mcp.registry import SPECS
        description = SPECS["preview_send"].definition()["description"]
        self.assertIn("idempotency_key is required", description)
        # With the key, the same payment is previewed with a token that send accepts.
        tools = capped(confirm_send=True)
        payment = {"to_address": BOB, "amount_maza": "1", "idempotency_key": "keyless-0001"}
        with_key = tools.handle("preview_send", payment)["result"]
        self.assertEqual((with_key["allowed"], "preview_token" in with_key), (True, True))
        self.assertTrue(tools.handle("send", dict(payment, preview_token=with_key["preview_token"]))["ok"])
        # Without the confirm step the key is still required: send requires it either way.
        plain = answered(capped(), "preview_send", {"to_address": BOB, "amount_maza": "1"})
        self.assertEqual((plain.get("escaped"), plain.get("ok")), (None, False))
        self.assertEqual(plain["error"]["code"], "invalid_argument")


class BroadcastCapabilityTests(unittest.TestCase):
    """A backend that cannot broadcast is refused, not left to raise."""

    class _IndexerOnly:
        """A backend with read tools and no way to broadcast."""

        def capabilities(self):
            return {"read", "search", "proof"}

    def test_a_backend_that_cannot_broadcast_is_refused(self):
        tools = capped(allow_broadcast=True)
        tools.broadcast_enabled = True  # the operator's switch is on
        tools.backend = self._IndexerOnly()
        # the tool itself is asked: the dispatcher exposes it on the switch, not on the backend
        with self.assertRaises(ToolError) as caught:
            broadcast_tx(tools, {"raw_tx_hex": raw_tx(1000)})
        self.assertEqual(caught.exception.code, "broadcast_unsupported")


class PaymentOutcomeTests(unittest.TestCase):
    """What the tools answer when the payment went out and the ledger could not record it."""

    def test_a_failure_after_the_payment_was_submitted_is_an_unknown_outcome(self):
        # the payment engine returned a transaction id; the ledger broke while the charge was being
        # recorded. The answer must never say that nothing was sent.
        tools = capped()
        with mock.patch.object(tools.policy, "settle", side_effect=RuntimeError("the ledger is broken")):
            out = answered(tools, "send", {"to_address": BOB, "amount_maza": "1",
                                           "idempotency_key": "send-0001"})
        self.assertEqual(out.get("escaped"), None)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["code"], "unknown_outcome")
        self.assertNotIn("No payment was submitted", out["error"]["message"])
        self.assertIn("unknown", out["error"]["message"].lower())


if __name__ == "__main__":
    unittest.main()
