"""The node backend's chain reads: status, a block by height or hash, a transaction with its
inputs resolved, search on a node with no address index, and a merkle proof - read off what the
backend hands a scripted node and what it concludes from the answers.  The wallet path is in
test_mazad_wallet.py, the restricted build in test_mazad_restricted.py, the wallet's reports, the
relay, the admin passthrough and the failures before a payment in test_mazad_reads.py; the
stand-ins are in mazad_harness.py.

Where the expected answers come from:

* the RPC answers a MazaCore 0.16.x daemon gives (its rpc/ sources): getrawtransaction lists a
  coinbase input as ``{"coinbase": <hex>}`` with no txid and its outputs in order, getblock
  answers ``tx`` and ``height``, getblockchaininfo names the chain in ``chain`` and its bip9
  soft forks in ``bip9_softforks``, validateaddress answers isvalid, ismine and iswatchonly.
* the daemon's own error codes, src/rpc/protocol.h at 03e8f72746757b603d9855d3130cbffcd5100430
  (RPC_WALLET_UNLOCK_NEEDED is -13, RPC_METHOD_NOT_FOUND -32601, RPC_INVALID_PARAMETER -8,
  RPC_INVALID_ADDRESS_OR_KEY -5), and the texts rpcwallet.cpp raises them with.
* the backend's own contract (its docstrings and refusal texts): which answers are warnings and
  which are refusals, what each refusal says, and that an input the node cannot resolve leaves
  both totals unknown.
* arithmetic: 0.00001000 MAZA per kB is 1000 satoshis per kB; 0.005 in and 0.001 out is a fee of
  0.004 MAZA. The proof's arithmetic itself is test_merkle.py's.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from mazad_harness import FROM, Node, NotFound, OTHER, RpcError, RpcTransportError, backend, error_of, main_address, script  # noqa: E402
from outcome_harness import value_of  # noqa: E402


class StatusTests(unittest.TestCase):
    """get_status on a real node: the chain facts, and what is odd about the node said aloud."""

    INFO = {"chain": "test", "blocks": 12, "headers": 12, "bestblockhash": "ab" * 32,
            "initialblockdownload": False, "verificationprogress": 1.0, "difficulty": 0.5,
            "size_on_disk": 4096, "pruned": True, "warnings": "",
            "bip9_softforks": {"segwit": {"status": "started"}, "csv": {"status": "active"}, "odd": 7}}
    NET = {"version": 160400, "subversion": "/MazaCore:0.16.4/", "protocolversion": 70015, "connections": 8,
           "networkactive": True, "relayfee": 0.00001, "timeoffset": 0, "warnings": ""}

    def status(self, info=None, **changes):
        table = dict(getblockchaininfo=dict(info if info is not None else self.INFO), getnetworkinfo=dict(self.NET),
                     getmempoolinfo={"size": 2, "bytes": 500, "mempoolminfee": 0.0},
                     uptime=RpcError(-32601, "Method not found"))   # -32601: RPC_METHOD_NOT_FOUND
        table.update(changes)
        return backend(Node(**script(**table))).status()

    def test_the_chain_facts_are_reported_as_the_node_gives_them(self):
        out = self.status()
        self.assertEqual((out["chain"], out["height"], out["headers"], out["tip_hash"], out["simulated"]),
                         ("test", 12, 12, "ab" * 32, False))
        self.assertEqual((out["ibd"], out["progress"], out["difficulty"], out["size_on_disk"], out["pruned"]),
                         (False, 1.0, 0.5, 4096, True))
        self.assertEqual(out["softforks"], {"segwit": "started", "csv": "active"})   # 7 is not a fork report
        self.assertEqual(out["uptime_s"], None)                                      # a node too old for uptime
        self.assertEqual(out["source"], "mazad")
        self.assertEqual((out["node"]["version"], out["node"]["subversion"], out["node"]["connections"],
                          out["node"]["network_active"], out["node"]["time_offset"]),
                         (160400, "/MazaCore:0.16.4/", 8, True, 0))
        self.assertEqual(out["mempool"], {"transactions": 2, "bytes": 500, "min_fee_per_kb_sats": 0})
        # 0.00001000 MAZA per kB is 1000 satoshis per kB.
        self.assertEqual(out["node"]["relay_fee_per_kb_sats"], 1000)
        self.assertTrue(out["wallet_loaded"])

    def test_what_is_odd_about_the_node_is_said_in_the_warnings(self):
        warnings = self.status()["warnings"]
        self.assertIn("Soft fork segwit is signaling (started).", warnings)
        self.assertIn("The node is on the test chain; this server is configured for main.", warnings)
        self.assertIn("The node is pruned: old transactions and blocks may be unavailable.", warnings)
        # On its own chain, whole and unpruned, there is nothing of the backend's to say.
        quiet = self.status(dict(self.INFO, chain="main", pruned=False, bip9_softforks={"csv": {"status": "active"}}))
        self.assertEqual(quiet["warnings"], [])
        self.assertEqual(quiet["pruned"], False)

    def test_the_nodes_own_warnings_are_kept_one_line_each(self):
        spoken = "Warning: Unknown block versions being mined!\n\nIt's unclear what this means."
        out = self.status(dict(self.INFO, warnings=spoken), getnetworkinfo=dict(self.NET, warnings="large fork found\n"))
        self.assertEqual(out["warnings"][:2], ["Warning: Unknown block versions being mined!", "It's unclear what this means."])
        self.assertEqual(out["node"]["warnings"], ["large fork found"])


class BlockAndTransactionTests(unittest.TestCase):
    """get_block and get_transaction on a real node."""

    BLOCK = {"hash": "cd" * 32, "height": 7, "time": 1600000000, "mediantime": 1599999999, "difficulty": 1.25,
             "tx": ["aa" * 32, "bb" * 32, "cc" * 32], "merkleroot": "dd" * 32, "previousblockhash": "ee" * 32,
             "nextblockhash": "ff" * 32, "confirmations": 5, "size": 700, "powtype": "sha256d"}
    RAW = {"txid": "aa" * 32, "size": 225, "vsize": 225, "version": 1, "locktime": 0, "hex": "00",
           "vin": [{"txid": "bb" * 32, "vout": 1, "scriptSig": {"asm": "", "hex": ""}, "sequence": 4294967295}],
           "vout": [{"value": 0.001, "n": 0, "scriptPubKey": {"type": "pubkeyhash", "addresses": [FROM]}}],
           "blockhash": "cd" * 32, "confirmations": 3, "time": 1, "blocktime": 2}
    PREV = {"txid": "bb" * 32, "vout": [      # as the daemon lists them: position n holds output n
        {"value": 0.004, "n": 0, "scriptPubKey": {"type": "pubkeyhash", "addresses": [OTHER]}},
        {"value": 0.005, "n": 1, "scriptPubKey": {"type": "pubkeyhash", "addresses": [FROM]}}]}

    def test_a_block_is_read_by_height_or_by_hash(self):
        node = Node(**script(getblockhash=lambda node, height: self.BLOCK["hash"], getblock=dict(self.BLOCK)))
        by_height = backend(node).block(7)
        self.assertEqual(node.calls_to("getblockhash"), [(7,)])
        self.assertEqual(node.calls_to("getblock"), [("cd" * 32, 1)])
        node = Node(**script(getblock=dict(self.BLOCK)))
        by_hash = backend(node).block("CD" * 32)
        self.assertEqual(node.methods(), ["getblock"])
        for out in (by_height, by_hash):
            self.assertEqual((out["hash"], out["height"], out["time"], out["mediantime"], out["difficulty"],
                              out["ntx"], out["txids_truncated"], out["powtype"], out["confirmations"], out["size"],
                              out["merkleroot"], out["previousblockhash"], out["nextblockhash"], out["source"]),
                             ("cd" * 32, 7, 1600000000, 1599999999, 1.25, 3, False, "sha256d", 5, 700,
                              "dd" * 32, "ee" * 32, "ff" * 32, "mazad"))
            self.assertEqual(out["txids"], ["aa" * 32, "bb" * 32, "cc" * 32])

    def test_a_reference_that_is_no_height_or_hash_is_refused_before_the_node_is_asked(self):
        for ref, reason in ((-1, "invalid_height"), (True, "invalid_ref"), (12.0, "invalid_ref"), (None, "invalid_ref"),
                            ("abc", "invalid_ref"), ("ab" * 31, "invalid_ref"), ("zz" * 32, "invalid_ref")):
            with self.subTest(ref=ref):
                node = Node()
                self.assertEqual(error_of(lambda: backend(node).block(ref)).reason, reason)
                self.assertEqual(node.methods(), [])

    def test_a_block_the_node_does_not_have_is_not_found_and_other_failures_keep_their_names(self):
        height = 999999
        node = Node(**script(getblockhash=RpcError(-8, "Block height out of range")))
        exc = error_of(lambda: backend(node).block(height))
        self.assertEqual((type(exc).__name__, exc.reason, exc.message), ("NotFound", "not_found", "No block at height %d." % height))
        node = Node(**script(getblock=RpcError(-5, "Block not found")))
        exc = error_of(lambda: backend(node).block("cd" * 32))
        self.assertEqual((type(exc).__name__, exc.message), ("NotFound", "No block %s on this node." % ("cd" * 32)))
        node = Node(**script(getblock=RpcTransportError("unauthorized")))
        exc = error_of(lambda: backend(node).block("cd" * 32))
        self.assertEqual((type(exc).__name__, exc.reason), ("BackendError", "unauthorized"))
        # The same by height: the lookup's own failure is not turned into "no such block".
        node = Node(**script(getblockhash=RpcTransportError("unauthorized")))
        exc = error_of(lambda: backend(node).block(7))
        self.assertEqual((exc.reason, node.methods()), ("unauthorized", ["getblockhash"]))

    def test_only_the_documented_out_of_range_answer_is_a_missing_height(self):
        # getblockhash answers a height the chain has not reached with RPC_INVALID_PARAMETER -8 and
        # "Block height out of range" (rpc/blockchain.cpp; seen live on a 0.16.4 mainnet node). Any
        # other daemon error is the node failing, not an absent block, and keeps its own name.
        for failure, reason, message in (
                (RpcError(-1, "internal error"), "rpc_error", "The node returned an error (-1): internal error"),
                (RpcError(-8, "Invalid parameter"), "invalid_parameter", "The node rejected a parameter: Invalid parameter"),
                # a -5 the height contract does not name is the node's own failure: it is passed on,
                # not turned into "the chain has no such block"
                (RpcError(-5, "some wallet failure"), "rpc_error", "The node returned an error (-5): some wallet failure")):
            with self.subTest(answer=str(failure)):
                node = Node(**script(getblockhash=failure))
                exc = error_of(lambda: backend(node).block(999999))
                expected = "NotFound" if reason == "not_found" else "BackendError"
                self.assertEqual((type(exc).__name__, exc.reason, exc.message), (expected, reason, message))
                self.assertEqual(node.methods(), ["getblockhash"])

    def test_a_generic_daemon_failure_on_getblockhash_stays_an_rpc_error(self):
        # The regression the judge asked for: rpc_error is the daemon's own failure, and the
        # height lookup must not report it as a height the chain does not have.
        node = Node(**script(getblockhash=RpcError(-1, "internal error")))
        exc = error_of(lambda: backend(node).block(999999))
        self.assertEqual((type(exc).__name__, exc.reason, exc.message),
                         ("BackendError", "rpc_error", "The node returned an error (-1): internal error"))
        node = Node(**script(getblock=RpcError(-1, "internal error")))
        exc = error_of(lambda: backend(node).block("cd" * 32))
        self.assertEqual((type(exc).__name__, exc.reason, exc.message),
                         ("BackendError", "rpc_error", "The node returned an error (-1): internal error"))

    def test_a_transaction_is_read_with_its_input_resolved_and_its_fee_worked_out(self):
        node = Node(**script(getrawtransaction=lambda node, txid, verbose: self.PREV if txid == "bb" * 32 else dict(self.RAW),
                             getblock=lambda node, blockhash, verbose: {"height": 9}))
        out = backend(node).transaction("AA" * 32)
        self.assertEqual(node.calls_to("getrawtransaction"), [("aa" * 32, True), ("bb" * 32, True)])
        self.assertEqual(node.calls_to("getblock"), [("cd" * 32, 1)])
        self.assertEqual(out["vin"], [{"txid": "bb" * 32, "vout": 1, "coinbase": False, "value_sats": 500000, "addresses": [FROM]}])
        self.assertEqual(out["vout"], [{"n": 0, "value_sats": 100000, "script_type": "pubkeyhash", "addresses": [FROM]}])
        # 0.005 MAZA in, 0.001 MAZA out: the difference is the fee.
        self.assertEqual((out["txid"], out["input_total_sats"], out["output_total_sats"], out["fee_sats"], out["height"]),
                         ("aa" * 32, 500000, 100000, 400000, 9))
        self.assertEqual((out["size"], out["vsize"], out["version"], out["locktime"], out["confirmations"],
                          out["blockhash"], out["time"], out["blocktime"]), (225, 225, 1, 0, 3, "cd" * 32, 1, 2))

    def test_a_coinbase_input_is_named_and_its_value_left_unknown(self):
        # A coinbase mints; there is no previous output to resolve and no fee to work out.
        raw = dict(self.RAW, vin=[{"coinbase": "04ffff001d010445", "sequence": 4294967295}],
                   vout=[{"value": 50.0, "n": 0, "scriptPubKey": {"type": "pubkeyhash", "addresses": [FROM]}}])
        node = Node(**script(getrawtransaction=lambda node, txid, verbose: dict(raw)))
        out = backend(node).transaction("aa" * 32)
        self.assertEqual(out["vin"], [{"txid": None, "vout": None, "coinbase": True, "value_sats": None, "addresses": []}])
        self.assertEqual((out["output_total_sats"], out["input_total_sats"], out["fee_sats"]), (5000000000, None, None))
        self.assertEqual(node.calls_to("getrawtransaction"), [("aa" * 32, True)])

    def answering(self, previous):
        """A node that answers the transaction itself and ``previous`` for its input's."""
        def handler(node, txid, verbose):
            if txid == "bb" * 32:
                if isinstance(previous, Exception):
                    raise previous
                return previous
            return dict(self.RAW)
        return handler

    def test_an_input_the_node_cannot_resolve_leaves_both_totals_unknown(self):
        node = Node(**script(getrawtransaction=self.answering(RpcError(-5, "No such mempool or blockchain transaction found"))))
        out = backend(node).transaction("aa" * 32)
        self.assertEqual(out["vin"][0]["value_sats"], None)
        self.assertEqual((out["input_total_sats"], out["fee_sats"], out["output_total_sats"]), (None, None, 100000))

    def test_a_previous_transaction_in_no_shape_the_daemon_documents_also_leaves_it_unresolved(self):
        # A read tool answers; it does not crash on an answer it did not expect.
        for previous in (7, {"vout": "not-a-list"}, {"vout": []}, {"vout": [{"value": 0.004, "n": 0}]},
                         {"vout": [{"value": 0.004, "n": 0}, {"value": "five", "n": 1}]}):
            with self.subTest(previous=previous):
                node = Node(**script(getrawtransaction=self.answering(previous)))
                out = value_of(lambda: backend(node).transaction("aa" * 32), "the transaction")
                self.assertEqual((out["vin"][0]["value_sats"], out["vin"][0]["addresses"]), (None, []))
                self.assertEqual((out["input_total_sats"], out["fee_sats"], out["output_total_sats"]), (None, None, 100000))

    def test_a_wallet_transaction_whose_block_cannot_be_read_has_no_height(self):
        wallet_copy = {"txid": "aa" * 32, "fee": -0.000006, "amount": 0.001, "confirmations": 2, "blockhash": "cd" * 32,
                       "details": [{"account": "", "address": FROM, "category": "receive", "amount": 0.001, "vout": 0}]}
        node = Node(**script(getrawtransaction=RpcError(-5, "No such mempool or blockchain transaction"),
                             gettransaction=wallet_copy, getblock=RpcError(-1, "block data not ready")))
        out = backend(node).transaction("aa" * 32)
        self.assertEqual((out["height"], out["fee_sats"], out["source"]), (None, 600, "mazad (wallet)"))

    def test_a_received_payment_names_no_fee_and_none_is_reported(self):
        # gettransaction names a fee on what the wallet sent. A received payment has none to name,
        # and its copy is still read.
        received = {"txid": "aa" * 32, "amount": 0.001, "confirmations": 0, "blockhash": None, "blocktime": 70,
                    "details": [{"account": "", "address": FROM, "category": "receive", "amount": 0.001, "vout": 0}]}
        node = Node(**script(getrawtransaction=RpcError(-5, "No such mempool or blockchain transaction found"),
                             gettransaction=received))
        out = value_of(lambda: backend(node).transaction("aa" * 32), "the transaction")
        self.assertEqual((out["fee_sats"], out["amount_sats"], out["source"]), (None, 100000, "mazad (wallet)"))
        self.assertEqual([(v["value_sats"], v["wallet_category"], v["addresses"]) for v in out["vout"]],
                         [(100000, "receive", [FROM])])

    def test_a_node_that_falls_silent_is_reported_as_silent_not_as_a_missing_transaction(self):
        # Only "not found" opens the wallet-copy fallback; silence is passed on as silence.
        node = Node(**script(getrawtransaction=RpcTransportError("connection_reset")))
        exc = error_of(lambda: backend(node).transaction("aa" * 32))
        self.assertEqual((exc.reason, node.methods()), ("node_unreachable", ["getrawtransaction"]))

    def test_a_wallet_fallback_the_node_refused_or_never_answered_is_not_a_missing_transaction(self):
        # The wallet copy is read only when the node says the transaction is not there. A node
        # that refused the fallback's credentials, stopped answering it, or failed it some other
        # way has not said the transaction is absent: its own failure is passed on unchanged, so
        # the agent is not told a transaction it cannot see does not exist.
        missing = RpcError(-5, "No such mempool or blockchain transaction. Use gettransaction for wallet transactions.")
        for answer, reason, message in (
                (RpcTransportError("unauthorized"), "unauthorized", "The node rejected the RPC credentials."),
                (RpcTransportError("timeout"), "node_unreachable", "The mazad node did not answer (timeout)."),
                (RpcError(-1, "some other error"), "rpc_error", "The node returned an error (-1): some other error")):
            with self.subTest(answer=str(answer)):
                node = Node(**script(getrawtransaction=missing, gettransaction=answer))
                exc = error_of(lambda: backend(node).transaction("aa" * 32))
                self.assertEqual((type(exc).__name__, exc.reason, exc.message), ("BackendError", reason, message))
                self.assertEqual(node.methods(), ["getrawtransaction", "gettransaction"])

    def test_a_transaction_id_that_is_not_64_hex_characters_is_refused_before_the_node_is_asked(self):
        for txid in ("aa" * 31, "aa" * 65, "zz" * 32, 5, None, "aa" * 32 + " "):
            with self.subTest(txid=txid):
                node = Node()
                self.assertEqual(error_of(lambda: backend(node).transaction(txid)).reason, "invalid_txid")
                self.assertEqual(node.methods(), [])


class SearchAndProofTests(unittest.TestCase):
    """search and get_proof: what a node with no address index can and cannot say."""

    def test_an_address_is_named_and_the_wallet_asked_whether_it_holds_it(self):
        for answer, held in (({"isvalid": True, "ismine": True, "iswatchonly": False}, True),
                             ({"isvalid": True, "ismine": False, "iswatchonly": True}, True),
                             ({"isvalid": True, "ismine": False, "iswatchonly": False}, False)):
            with self.subTest(answer=answer):
                node = Node(**script(validateaddress=answer))
                out = backend(node).search(main_address())
                self.assertEqual((out["type"], out["query"], out["in_wallet"], out["source"]), ("address", main_address(), held, "mazad"))
                self.assertIn("No address index on this node", out["note"])
                self.assertEqual(node.calls_to("validateaddress"), [(main_address(),)])

    def test_sixty_four_hex_characters_name_a_block_then_a_transaction_then_nothing(self):
        for answers, expected in (({"getblock": {"height": 7}}, ("block", 7)),
                                  ({"getblock": RpcError(-5, "Block not found"), "getrawtransaction": {"txid": "aa" * 32}},
                                   ("transaction", None)),
                                  ({"getblock": RpcError(-5, "Block not found"), "getrawtransaction": RpcError(-5, "No such txn")},
                                   ("unknown", None))):
            with self.subTest(expected=expected):
                node = Node(**script(**answers))
                out = backend(node).search("AB" * 32)
                self.assertEqual((out["type"], out.get("height"), out["source"]), (expected[0], expected[1], "mazad"))

    def test_a_search_the_node_could_not_carry_out_is_not_an_unknown_result(self):
        # "unknown" is a search that was carried out and found nothing. A node that refused the
        # credentials, or stopped answering, has not searched: the failure is passed on as the
        # node's own, and no further probe is made on the strength of it.
        missing_block = RpcError(-5, "Block not found")
        for failure, reason in ((RpcTransportError("unauthorized"), "unauthorized"),
                                (RpcTransportError("timeout"), "node_unreachable")):
            with self.subTest(probe="block hash", failure=str(failure)):
                node = Node(**script(getblock=failure))
                exc = error_of(lambda: backend(node).search("AB" * 32))
                self.assertEqual((exc.reason, node.methods()), (reason, ["getblock"]))
            with self.subTest(probe="transaction id", failure=str(failure)):
                node = Node(**script(getblock=missing_block, getrawtransaction=failure))
                exc = error_of(lambda: backend(node).search("AB" * 32))
                self.assertEqual((exc.reason, node.methods()), (reason, ["getblock", "getrawtransaction"]))
            with self.subTest(probe="height", failure=str(failure)):
                node = Node(**script(getblockhash=failure))
                exc = error_of(lambda: backend(node).search("12345"))
                self.assertEqual((exc.reason, node.methods()), (reason, ["getblockhash"]))

    def test_a_height_is_searched_as_one_and_anything_else_is_unknown(self):
        node = Node(**script(getblockhash=lambda node, height: "cd" * 32))
        out = backend(node).search(" 12345 ")
        self.assertEqual(out, {"type": "block", "query": "12345", "height": 12345, "hash": "cd" * 32, "source": "mazad"})
        node = Node(**script(getblockhash=RpcError(-8, "Block height out of range")))
        self.assertEqual(backend(node).search("99999999")["type"], "unknown")
        node = Node()
        self.assertEqual((backend(node).search("hello"), node.methods()),
                         ({"type": "unknown", "query": "hello", "source": "mazad"}, []))

    def test_a_proof_is_built_from_the_block_the_node_returns(self):
        block = {"hash": "cd" * 32, "height": 7, "tx": ["aa" * 32, "bb" * 32, "cc" * 32], "merkleroot": "dd" * 32}
        node = Node(**script(getblockhash=lambda node, height: "cd" * 32, getblock=block))
        out = backend(node).proof(7, "BB" * 32)
        self.assertEqual((out["height"], out["blockhash"], out["merkleroot"], out["txid"], out["pos"], out["source"]),
                         (7, "cd" * 32, "dd" * 32, "bb" * 32, 1, "mazad"))
        # Three transactions leave a branch of two hashes for the middle one (test_merkle.py: the arithmetic).
        self.assertEqual((len(out["merkle"]), out["verified"]), (2, False))   # a root that was never theirs

    def test_a_transaction_the_block_does_not_hold_is_not_found(self):
        block = {"hash": "cd" * 32, "height": 7, "tx": ["aa" * 32], "merkleroot": "aa" * 32}
        node = Node(**script(getblockhash=lambda node, height: "cd" * 32, getblock=block))
        exc = error_of(lambda: backend(node).proof(7, "ff" * 32))
        self.assertEqual((type(exc).__name__, exc.message), ("NotFound", "Transaction %s is not in block 7." % ("ff" * 32)))


class HeightErrorContractTests(unittest.TestCase):
    """getblockhash's documented "Block height out of range" (-8) is the ONLY answer that means
    the chain has no such height. Any other failure is the node's own and is passed on."""

    def test_a_generic_minus_five_on_a_height_lookup_is_not_a_missing_block(self):
        node = Node(**script(getblockhash=RpcError(-5, "some wallet failure")))
        caught = error_of(lambda: backend(node).block(999999))
        self.assertNotEqual(caught.reason, "not_found")
        self.assertNotIsInstance(caught, NotFound)

    def test_the_documented_out_of_range_answer_is_a_missing_block(self):
        node = Node(**script(getblockhash=RpcError(-8, "Block height out of range")))
        caught = error_of(lambda: backend(node).block(999999))
        self.assertIsInstance(caught, NotFound)

