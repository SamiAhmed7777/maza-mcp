"""How a node's refusal is named for an agent: ``mazad.translate``.

The codes are MazaCore's (rpc/protocol.h, and the wallet's own list at
rpc/protocol.h:77-87 at 03e8f727, the version the mainnet node reports); the
node's texts quoted here are its own; the reasons are this server's
vocabulary. ``-5`` with "Invalid" in the node's text is named a bad address
(wallet/rpcwallet.cpp:314, "Invalid Maza address"), and ``-8`` with "out of
range" a height the chain has not reached (rpc/blockchain.cpp:752, "Block
height out of range").

Both rules read the node's text, not the RPC that produced it, so each is
wider than the fact it stands for: gettransaction also says "Invalid or
non-wallet transaction id" (-5), and createrawtransaction says "locktime out
of range" (-8). Neither wider case reaches an agent from this server. The one
path to the first is ``transaction()``, which answers with its own sentence
(``TransactionLookupTests`` reads that answer through the tool layer); the
second belongs to an option this server never passes. ``AddressAndRecordTests``
and ``ParameterTests`` pin the rules as they are, breadth included.
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from maza_mcp.backends import BackendError  # noqa: E402
from maza_mcp.backends.mazad import translate  # noqa: E402
from maza_mcp.jsonrpc import RpcError, RpcTransportError  # noqa: E402
from tool_harness import answered, rpc_server, verdict  # noqa: E402

WALLET_LOCKED = ("wallet_locked", "The wallet is encrypted and locked. Unlock it on the node, or use a "
                                 "low-balance hot wallet without a passphrase for agent spending.")
MISSING_TRANSACTION = "Invalid or non-wallet transaction id"  # wallet/rpcwallet.cpp, gettransaction
TXID = "aa" * 32
NOT_ON_THIS_NODE = "Transaction %s is not on this node (and the node has no wallet copy)." % TXID


def named(error):
    """(reason, message) of what translate() makes of a node error."""
    out = translate(error)
    return out.reason, out.message


class AddressAndRecordTests(unittest.TestCase):
    def test_an_invalid_address_is_named_as_such_with_the_node_s_text(self):
        self.assertEqual(named(RpcError(-5, "Invalid Maza address")),
                         ("invalid_address", "The node rejected the address: Invalid Maza address"))

    def test_the_node_s_case_does_not_decide_whether_an_address_is_invalid(self):
        self.assertEqual(named(RpcError(-5, "INVALID MAZA ADDRESS"))[0], "invalid_address")

    def test_a_long_node_text_is_cut_to_120_characters(self):
        text = "Invalid Maza address " + "x" * 200
        reason, message = named(RpcError(-5, text))
        self.assertEqual((reason, len(message)), ("invalid_address", len("The node rejected the address: ") + 120))

    def test_a_missing_wallet_transaction_is_named_absent_not_a_bad_address(self):
        # gettransaction's -5 carries "Invalid" too; its text names a missing record, so the -5 rule
        # reads it as absent rather than calling a transaction id a bad address
        self.assertEqual(named(RpcError(-5, MISSING_TRANSACTION)), ("not_found", "Not found on this node."))

    def test_a_minus_five_without_the_word_is_a_missing_record(self):
        self.assertEqual(named(RpcError(-5, "Block not found")), ("not_found", "Not found on this node."))
        self.assertEqual(named(RpcError(-5, "No such mempool or blockchain transaction. Use gettransaction for "
                                            "wallet transactions.")), ("not_found", "Not found on this node."))


class ParameterTests(unittest.TestCase):
    def test_a_height_the_chain_has_not_reached_says_so(self):
        self.assertEqual(named(RpcError(-8, "Block height out of range")),
                         ("not_found", "No block at that height yet (the chain is at a lower height)."))

    def test_any_other_invalid_parameter_keeps_the_node_s_text(self):
        self.assertEqual(named(RpcError(-8, "Invalid conf_target")),
                         ("invalid_parameter", "The node rejected a parameter: Invalid conf_target"))

    def test_an_option_error_that_says_out_of_range_is_not_read_as_a_height(self):
        # the breadth, pinned: createrawtransaction's locktime option says "out of range" too, and a
        # locktime is not a block: only the documented "Block height out of range" is an absence
        self.assertEqual(named(RpcError(-8, "Invalid parameter, locktime out of range")),
                         ("invalid_parameter", "The node rejected a parameter: Invalid parameter, locktime out of range"))


class WalletFaultTests(unittest.TestCase):
    def test_the_wallet_faults_are_named(self):
        cases = (
            (RpcError(-6, "Insufficient funds"), ("insufficient_funds", "Insufficient funds.")),
            (RpcError(-13, "Error: Please enter the wallet passphrase with walletpassphrase first."),
             WALLET_LOCKED),
            (RpcError(-18, "Requested wallet does not exist or is not loaded"),
             ("no_wallet", "No wallet is loaded on this node.")),
            (RpcError(-19, "Wallet file not specified (must request wallet RPC through /wallet/<filename> "
                           "uri-path)."), ("no_wallet", "Several wallets are loaded; this server needs exactly one.")),
            (RpcError(-12, "Error: Keypool ran out, please call keypoolrefill first"),
             ("keypool_empty", "The wallet's keypool ran out; run keypoolrefill on the node.")),
        )
        for error, expected in cases:
            with self.subTest(code=error.code):
                self.assertEqual(named(error), expected)


class NoAnswerTests(unittest.TestCase):
    def test_rejected_credentials_and_a_silent_node_are_two_different_things(self):
        self.assertEqual(named(RpcTransportError("unauthorized")),
                         ("unauthorized", "The node rejected the RPC credentials."))
        self.assertEqual(named(RpcTransportError("timeout")),
                         ("node_unreachable", "The mazad node did not answer (timeout)."))

    def test_an_unknown_code_keeps_its_number_and_the_first_160_characters_of_its_text(self):
        self.assertEqual(named(RpcError(-1, "Some other error")),
                         ("rpc_error", "The node returned an error (-1): Some other error"))
        self.assertEqual(named(RpcError(-28, "y" * 300)),
                         ("rpc_error", "The node returned an error (-28): " + "y" * 160))

    def test_a_refusal_already_in_our_vocabulary_passes_through_as_it_is(self):
        error = BackendError("send_aborted", "kept as it is")
        self.assertIs(translate(error), error)


class NodeWithoutIt:
    """A node that has the transaction neither on the chain nor in its wallet, saying so in
    MazaCore's own words (rawtransaction.cpp for the first, rpcwallet.cpp for the second)."""

    def __init__(self, seen):
        self.seen = seen

    def call(self, method, *params):
        self.seen.append(method)
        if method == "getrawtransaction":
            raise RpcError(-5, "No such mempool or blockchain transaction. Use gettransaction for wallet transactions.")
        if method == "gettransaction":
            raise RpcError(-5, MISSING_TRANSACTION)
        raise RpcError(-32601, "Method not found")


class TransactionLookupTests(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-mazad-errors-"), NodeWithoutIt(self.seen),
                                allow_send=False)

    def test_a_transaction_the_node_does_not_have_is_said_to_be_missing_not_to_be_a_bad_address(self):
        out = answered(self.tools, "get_transaction", {"txid": TXID})
        self.assertEqual(verdict(out), (False, "not_found", NOT_ON_THIS_NODE))

    def test_both_of_the_node_s_lookups_were_made_before_it_said_so(self):
        answered(self.tools, "get_transaction", {"txid": TXID})
        self.assertEqual(self.seen.count("getrawtransaction") >= 1 and self.seen.count("gettransaction") >= 1, True)




class UnnamedErrorTests(unittest.TestCase):
    """An error the node documents for one thing is not read as another: only -8 "Block height
    out of range" means a block height is absent, and an error this module does not know keeps
    its own code instead of being reported as "not found"."""

    def test_a_generic_minus_five_is_not_reported_as_absent(self):
        for text in ("some wallet failure", "Miscellaneous error", "Invalid parameter"):
            reason, _message = named(RpcError(-5, text))
            self.assertNotEqual(reason, "not_found", text)

    def test_a_locktime_out_of_range_is_not_an_absent_block(self):
        self.assertEqual(named(RpcError(-8, "Invalid parameter, locktime out of range"))[0], "invalid_parameter")


if __name__ == "__main__":
    unittest.main()
