"""Offline backend tests: the Indexer and Mazad backends against fake transports.

These lock the NORMALIZED shapes and the error-code translation without any
network. The fake payloads are shape-identical to the live captures taken on
2026-11-28 (MazaCore 0.16.3/0.16.4, the lean indexer); the values are made up.
The merkle data is real math: branches are built with this package's own
merkle module, so proof verification is exercised end to end.
"""

import os
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

from maza_mcp import merkle
from maza_mcp.backends import Backend, BackendError, Composite, NotFound, Unsupported
from maza_mcp.config import Config
from maza_mcp.backends.indexer import IndexerBackend
from maza_mcp.backends.mazad import READ_ONLY_RPC, MazadBackend
from maza_mcp.jsonrpc import Amount, RpcError, RpcTransportError
from maza_mcp.tools import MazaTools

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from outcome_harness import refusal_of, value_of  # noqa: E402

# ---------------------------------------------------------------- shared data
BLOCK_HEIGHT = 6
TX_A = "61a1" + "0" * 60
TX_B = "b2b2" + "0" * 60
TX_C = "c3c3" + "0" * 60
TXIDS = [TX_A, TX_B, TX_C]
ROOT = merkle.merkle_root(TXIDS)
BRANCH_C, _POS_C = merkle.merkle_branch(TXIDS, 2)
BLOCK_HASH = "f4" * 32
ADDRESS = "M" + "F" * 33
PREV_TXID = "99" + "0" * 62


def _indexer_payloads():
    """Shape-identical to the live indexer answers (values invented)."""
    return {
        "/health": {"ok": True, "height": 100, "chain": "main", "txs_indexed": 3_000_000,
                    "crawler_progress_age_s": 3.0},
        "/api/v0/stats": {"height": 100, "total_txs": 3_000_000, "address_count": 4_000_000},
        "/api/v0/block/%d" % BLOCK_HEIGHT: {
            "height": BLOCK_HEIGHT, "hash": BLOCK_HASH, "merkleroot": ROOT, "ntx": 3,
            "time": 1700000000, "difficulty": 1234.5, "txids": TXIDS, "txids_truncated": False},
        "/api/v0/tx/%s" % TX_B: {
            "txid": TX_B, "height": BLOCK_HEIGHT, "confirmations": 95, "blockhash": BLOCK_HASH,
            "size": 222, "hex": "00" * 111,
            "vin": [{"txid": PREV_TXID, "vout": 1, "addresses": [ADDRESS], "value_sats": 500_000_000,
                     "coinbase": False}],
            "vout": [{"n": 0, "addresses": ["M" + "E" * 33], "value_sats": 400_000_000, "script_type": "p2pkh"}]},
        "/api/v0/address/%s" % ADDRESS: {
            "address": ADDRESS, "balance_sats": 12_500_000, "tx_count": 2, "truncated": False,
            "txs": [{"txid": TX_B, "height": BLOCK_HEIGHT, "time": 1700000000, "value_sats": 400_000_000,
                     "direction": "out"}]},
        "/api/v0/proof/%d/%s" % (BLOCK_HEIGHT, TX_C): {
            "height": BLOCK_HEIGHT, "blockhash": BLOCK_HASH, "txid": TX_C, "merkleroot": ROOT,
            "merkle": BRANCH_C, "pos": 2},
        "/api/v0/search?q=6": {"type": "block", "query": "6"},
        "/api/v0/search?q=%s" % TX_C: {"type": "tx", "query": TX_C},
    }


def _fake_indexer_fetch(payloads, base=""):
    """fetch(url, timeout, headers) -> (ok, payload, status, reason).

    Keys are the request path AFTER the base's own path (so the fake works
    for both "https://indexer.example" and "https://indexer.example/indexer").
    """
    base_path = urlsplit(base).path.rstrip("/") if base else ""

    def fetch(url, timeout, headers):
        parts = urlsplit(url)
        key = parts.path + (("?" + parts.query) if parts.query else "")
        if base_path and key.startswith(base_path):
            key = key[len(base_path):]
        if key not in payloads:
            return False, {"error": "not found"}, 404, "Not Found"
        return True, payloads[key], 200, "OK"

    return fetch


def _failing_fetch(url, timeout, headers):
    return False, None, None, "connection refused"


def _junk_fetch(url, timeout, headers):
    return True, [1, 2, 3], 200, "OK"


class FakeRpc:
    """A mazad-shaped JSON-RPC endpoint: canned answers, real error codes."""

    def __init__(self):
        self.calls = []
        self.fail_with = None  # (code, message) raised on the next call

    def call(self, method, *params):
        self.calls.append((method, params))
        if self.fail_with:
            code, message = self.fail_with
            self.fail_with = None
            raise RpcError(code, message)
        handler = getattr(self, "_rpc_" + method, None)
        if handler is None:
            raise RpcError(-32601, "Method not found")
        return handler(*params)

    # -- chain
    def _rpc_getblockchaininfo(self):
        return {"chain": "main", "blocks": 100, "headers": 100, "bestblockhash": BLOCK_HASH,
                "initialblockdownload": False, "verificationprogress": 1.0, "difficulty": 1234.5,
                "size_on_disk": 1234, "pruned": False, "warnings": "", "bip9_softforks": {}}

    def _rpc_getnetworkinfo(self):
        return {"version": 160300, "subversion": "/MazaCore:0.16.3/", "protocolversion": 70015,
                "connections": 8, "networkactive": True, "relayfee": 0.00001, "timeoffset": 0, "warnings": ""}

    def _rpc_getmempoolinfo(self):
        return {"size": 3, "bytes": 900, "mempoolminfee": 0.00001}

    def _rpc_uptime(self):
        return 4321

    def _rpc_getblockhash(self, height):
        if height == 999999:
            raise RpcError(-8, "Block height out of range")
        return BLOCK_HASH

    def _rpc_getblock(self, block_hash, verbosity=1):
        return {"hash": BLOCK_HASH, "height": BLOCK_HEIGHT, "time": 1700000000, "mediantime": 1700000000,
                "difficulty": 1234.5, "tx": TXIDS, "merkleroot": ROOT, "previousblockhash": None,
                "nextblockhash": None, "confirmations": 95, "size": 700, "powtype": "minotaurx"}

    def _rpc_getrawtransaction(self, txid, verbose=False):
        if txid == PREV_TXID:
            return {"txid": PREV_TXID, "vout": [
                {"n": 0, "value": 1.0, "scriptPubKey": {"type": "p2pkh", "addresses": [ADDRESS]}},
                {"n": 1, "value": 5.0, "scriptPubKey": {"type": "p2pkh", "addresses": [ADDRESS]}}]}
        return {"txid": TX_B, "blockhash": BLOCK_HASH, "confirmations": 95, "size": 222, "vsize": 222,
                "locktime": 0, "version": 1, "blocktime": 1700000000, "time": 1700000000, "hex": "00" * 111,
                "vin": [{"txid": PREV_TXID, "vout": 1}],
                "vout": [{"n": 0, "value": 4.0, "scriptPubKey": {"type": "p2pkh", "addresses": ["M" + "E" * 33]}}]}

    # -- wallet
    def _rpc_getwalletinfo(self):
        return {"walletname": "wallet.dat", "balance": 12.5, "unconfirmed_balance": 0.0, "immature_balance": 0.0,
                "txcount": 7, "keypoolsize": 1000}

    def _rpc_listaccounts(self):
        return {"": 12.5}

    def _rpc_listaddressgroupings(self):
        return [[[ADDRESS, 12.5]]]

    def _rpc_listunspent(self, minconf, maxconf, addresses):
        return [{"txid": PREV_TXID, "vout": 1, "address": ADDRESS, "account": "", "amount": 5.0,
                 "confirmations": 95, "spendable": True, "solvable": True, "safe": True}]

    def _rpc_getreceivedbyaddress(self, address, minconf):
        return 12.5

    def _rpc_listtransactions(self, account, count, skip, include_watchonly):
        return [{"txid": TX_B, "address": ADDRESS, "account": "", "category": "receive", "amount": 5.0,
                 "confirmations": 95, "blockhash": BLOCK_HASH, "blocktime": 1700000000, "time": 1700000000,
                 "vout": 0}]

    def _rpc_getnewaddress(self, label):
        return ADDRESS

    def _rpc_validateaddress(self, address):
        return {"isvalid": True, "ismine": True, "iswatchonly": False, "isscript": False, "account": ""}

    def _rpc_estimatesmartfee(self, blocks):
        return {"feerate": 0.00001, "blocks": 6}

    def _rpc_sendtoaddress(self, address, amount, comment, comment_to, subtractfeefromamount):
        assert isinstance(amount, Amount), "money on the wire must be an integer-satoshi Amount"
        return TX_B

    def _rpc_gettransaction(self, txid):
        return {"amount": -1.0, "fee": -0.0001, "confirmations": 0, "txid": txid, "details": []}

    def _rpc_backupwallet(self, filename):
        return None


def _mazad(rpc=None):
    return MazadBackend(url="http://127.0.0.1:12832", rpc=rpc or FakeRpc(), network="main")


def _indexer(fetch=None):
    return IndexerBackend("https://indexer.example/indexer", timeout=5.0, network="main",
                          fetch=fetch or _fake_indexer_fetch(_indexer_payloads(), base="https://indexer.example/indexer"))


class MazadBackendTests(unittest.TestCase):
    def test_status_shape(self):
        out = _mazad().status()
        self.assertEqual(out["chain"], "main")
        self.assertEqual(out["height"], 100)
        self.assertEqual(out["node"]["subversion"], "/MazaCore:0.16.3/")
        self.assertEqual(out["mempool"]["min_fee_per_kb_sats"], 1000)
        self.assertEqual(out["uptime_s"], 4321)
        self.assertTrue(out["wallet_loaded"])
        self.assertEqual(out["source"], "mazad")

    def test_block_by_height_and_hash_and_notfound(self):
        backend = _mazad()
        block = backend.block(BLOCK_HEIGHT)
        self.assertEqual(block["hash"], BLOCK_HASH)
        self.assertEqual(block["ntx"], 3)
        self.assertEqual(block["merkleroot"], ROOT)
        by_hash = backend.block(BLOCK_HASH)
        self.assertEqual(by_hash["height"], BLOCK_HEIGHT)
        try:
            backend.block(999999)
            self.fail("expected NotFound")
        except NotFound:
            pass

    def test_transaction_resolves_inputs_and_fee(self):
        tx = _mazad().transaction(TX_B)
        self.assertEqual(tx["txid"], TX_B)
        self.assertEqual(tx["height"], BLOCK_HEIGHT)
        self.assertEqual(tx["input_total_sats"], 500_000_000)
        self.assertEqual(tx["output_total_sats"], 400_000_000)
        self.assertEqual(tx["fee_sats"], 100_000_000)
        self.assertEqual(tx["vin"][0]["addresses"], [ADDRESS])

    def test_error_translation(self):
        cases = [
            ((-5, "Invalid MAZA address"), "invalid_address"),
            ((-8, "Block height out of range"), "not_found"),
            ((-8, "Some other parameter complaint"), "invalid_parameter"),
            ((-6, "Insufficient funds"), "insufficient_funds"),
            ((-18, "Requested wallet does not exist"), "no_wallet"),
            ((-13, "Error: Please enter the wallet passphrase with walletpassphrase first."),
             "wallet_locked"),
            ((-999, "Whatever"), "rpc_error"),
        ]
        for (code, message), reason in cases:
            rpc = FakeRpc()
            rpc.fail_with = (code, message)
            with self.assertRaises(BackendError) as caught:
                _mazad(rpc).wallet_info()
            self.assertEqual(caught.exception.reason, reason, (code, message))

    def test_transport_error(self):
        class Broken(FakeRpc):
            def call(self, method, *params):
                raise RpcTransportError("timeout")

        with self.assertRaises(BackendError) as caught:
            _mazad(Broken()).status()
        self.assertEqual(caught.exception.reason, "node_unreachable")

    def test_wallet_info_shape(self):
        info = _mazad().wallet_info()
        self.assertEqual(info["balance_sats"], 1_250_000_000)
        self.assertFalse(info["encrypted"])
        self.assertTrue(info["unlocked"])
        self.assertFalse(info["multi_account"])
        self.assertEqual(info["addresses"][0]["address"], ADDRESS)
        self.assertEqual(info["addresses"][0]["balance_sats"], 1_250_000_000)

    def test_send_happy_path_and_floats_never_sent(self):
        rpc = FakeRpc()
        out = _mazad(rpc).send(ADDRESS, 400_000_000, "note text")
        self.assertEqual(out["txid"], TX_B)
        self.assertEqual(out["amount_sats"], 400_000_000)
        self.assertEqual(out["fee_sats"], 10_000)
        sent = [call for call in rpc.calls if call[0] == "sendtoaddress"]
        self.assertEqual(len(sent), 1)
        self.assertIsInstance(sent[0][1][1], Amount)  # money as integer satoshis on the wire
        self.assertEqual(sent[0][1][2], "note text")

    def test_node_gone_on_the_read_before_the_broadcast_is_a_definite_non_send(self):
        """Found with a node that was down at startup: the wallet probe that precedes the
        broadcast is a READ, so an outage there proves nothing was handed to the node.
        Both send paths must say so; the bare node_unreachable is what the tool layer
        has to treat as an unknown outcome."""

        class Gone(FakeRpc):
            def call(self, method, *params):
                self.calls.append((method, params))
                raise RpcTransportError("connection refused")

        for source in (None, [ADDRESS]):
            rpc = Gone()
            with self.assertRaises(BackendError) as caught:
                _mazad(rpc).send(ADDRESS, 400_000_000, "", source_addresses=source)
            self.assertEqual(caught.exception.reason, "node_unreachable_before_send", source)
            self.assertEqual([call[0] for call in rpc.calls], ["getwalletinfo"])  # the probe, and nothing else

    def test_node_gone_during_the_broadcast_itself_stays_unknown(self):
        """The reclassification stops at the point of no return."""

        class GoneAtBroadcast(FakeRpc):
            def call(self, method, *params):
                if method == "sendtoaddress":
                    self.calls.append((method, params))
                    raise RpcTransportError("connection refused")
                return FakeRpc.call(self, method, *params)

        with self.assertRaises(BackendError) as caught:
            _mazad(GoneAtBroadcast()).send(ADDRESS, 400_000_000)
        self.assertEqual(caught.exception.reason, "node_unreachable")

    def test_proof_is_real_merkle_math(self):
        proof = _mazad().proof(BLOCK_HEIGHT, TX_C)
        self.assertTrue(proof["verified"])
        self.assertEqual(proof["merkle"], BRANCH_C)
        self.assertEqual(proof["pos"], 2)

    def test_search(self):
        backend = _mazad()
        self.assertEqual(backend.search("6")["type"], "block")
        self.assertEqual(backend.search(BLOCK_HASH)["type"], "block")
        self.assertEqual(backend.search("zzz")["type"], "unknown")

    def test_search_treats_a_digit_character_that_int_cannot_read_as_unknown_text(self):
        # U+00B2 passes an isdigit() test and is no decimal digit; measured before the fix this
        # raised ValueError. U+0662 is a decimal digit: the node is asked for the block at height 2.
        backend = _mazad()
        self.assertEqual(value_of(lambda: backend.search("\u00b2"), "the search"), {"type": "unknown", "query": "\u00b2", "source": "mazad"})
        self.assertEqual(backend.search("\u0662")["height"], 2)

    def test_rpc_allowlist_guards(self):
        backend = _mazad()
        self.assertIn("chain", backend.rpc_allowlisted("getblockchaininfo", []))
        with self.assertRaises(BackendError) as caught:
            backend.rpc_allowlisted("dumpprivkey", [ADDRESS])
        self.assertEqual(caught.exception.reason, "rpc_not_allowed")
        with self.assertRaises(BackendError) as caught:
            backend.rpc_allowlisted("getblock", [{"nested": "object"}])
        self.assertEqual(caught.exception.reason, "invalid_params")
        with self.assertRaises(BackendError) as caught:
            backend.rpc_allowlisted("getbalance", [1.5])
        self.assertEqual(caught.exception.reason, "invalid_params")


class AdminPathTests(unittest.TestCase):
    """The admin tools, off by default (MAZA_MCP_ALLOW_ADMIN): the RPC passthrough and the backup.

    rpc_read's description promises that a method outside the allowlist "is refused before the
    node is contacted". The stand-in node remembers each call it receives, so every refusal
    below also asserts that nothing arrived. The earlier guard test checked the reason only.
    """

    NOT_ON_THE_LIST = ("walletpassphrase", "dumpprivkey", "sendtoaddress", "getnewaddress", "backupwallet",
                       "signmessage", "importprivkey", "lockunspent", "stop", "GETBLOCKCHAININFO",
                       "getblockchaininfo ", "")

    def test_a_refused_method_never_reaches_the_node(self):
        for method in self.NOT_ON_THE_LIST:
            rpc = FakeRpc()
            with self.assertRaises(BackendError) as caught:
                _mazad(rpc).rpc_allowlisted(method, [])
            self.assertEqual(caught.exception.reason, "rpc_not_allowed", method)
            self.assertEqual(rpc.calls, [], method)

    def test_the_allowlist_is_the_reviewed_set_of_informational_names(self):
        # Adding a name is a reviewed change: it has to be added here too. And a name has to look
        # like what the set holds, reads only: get-, list-, estimate-, decode-, validate-, verify-.
        self.assertEqual(sorted(READ_ONLY_RPC), [
        "decodescript", "estimatefee", "estimatesmartfee", "getaddednodeinfo", "getbalance",
        "getbestblockhash", "getblock", "getblockchaininfo", "getblockcount", "getblockhash",
        "getblockheader", "getconnectioncount", "getdifficulty", "getmempoolinfo", "getmininginfo",
        "getnettotals", "getnetworkhashps", "getnetworkinfo", "getrawtransaction", "getreceivedbyaddress",
        "gettransaction", "getunconfirmedbalance", "getwalletinfo", "listaccounts", "listaddressgroupings",
        "listlockunspent", "listreceivedbyaccount", "listreceivedbyaddress", "listtransactions", "listunspent",
        "uptime", "validateaddress", "verifymessage"])
        self.assertEqual([m for m in READ_ONLY_RPC
                          if not m.startswith(("get", "list", "estimate", "decode", "validate", "verify"))
                          and m != "uptime"], [])

    def test_wallet_backup_refuses_anything_but_a_bare_file_name(self):
        for name in ("../wallet.bak", "/etc/wallet.bak", "sub/wallet.bak", "C:\\wallet.bak", ".hidden",
                     "with space", "", "x" * 81, "wallet.bak\n", None, 7):  # the last: a newline
            rpc = FakeRpc()
            with self.assertRaises(BackendError) as caught:
                _mazad(rpc).backup(name)
            self.assertEqual(caught.exception.reason, "invalid_filename", name)
            self.assertEqual(rpc.calls, [], name)
        rpc = FakeRpc()
        answer = _mazad(rpc).backup("wallet-2026-11-29.bak")
        self.assertEqual(rpc.calls, [("backupwallet", ("wallet-2026-11-29.bak",))])
        self.assertEqual(answer["filename"], "wallet-2026-11-29.bak")

    def test_through_the_tool_envelope_a_refusal_is_an_error_and_nothing_is_sent(self):
        state_dir = tempfile.mkdtemp(prefix="maza-mcp-admin-")
        config = Config(mode="rpc", network="main", state_dir=state_dir, price_enabled=False,
                        audit_enabled=False, rpc_url="http://127.0.0.1:12832", allow_admin=True)
        config.validate()
        rpc = FakeRpc()
        tools = MazaTools(config, backend=MazadBackend(url=config.rpc_url, rpc=rpc, network="main"),
                          secret=b"admin-path-test-secret")
        self.assertTrue({"node_diagnostics", "wallet_backup", "rpc_read"} <= set(tools.names))
        rpc.calls.clear()  # the wallet reads made at start-up are not part of this test
        refused = tools.handle("rpc_read", {"method": "walletpassphrase", "params": ["hunter2"]})
        self.assertFalse(refused["ok"], refused)
        self.assertEqual(refused["error"]["code"], "rpc_not_allowed")
        named = tools.handle("wallet_backup", {"filename": "../wallet.bak"})
        self.assertFalse(named["ok"], named)  # the schema's pattern stops it; the backend would too
        sneaky = tools.handle("wallet_backup", {"filename": "wallet.bak\n"})
        self.assertFalse(sneaky["ok"], sneaky)  # before: accepted, and the node was asked to write it
        self.assertEqual(rpc.calls, [])
        read = tools.handle("rpc_read", {"method": "getblockchaininfo"})
        self.assertTrue(read["ok"], read)
        self.assertEqual(rpc.calls, [("getblockchaininfo", ())])


class IndexerBackendTests(unittest.TestCase):
    def test_status_merges_stats_and_warns_on_chain_mismatch(self):
        payloads = _indexer_payloads()
        payloads["/health"] = dict(payloads["/health"], chain="test")  # server expects main
        backend = IndexerBackend("https://indexer.example", timeout=5.0, network="main",
                                 fetch=_fake_indexer_fetch(payloads))
        out = backend.status()
        self.assertEqual(out["height"], 100)
        self.assertEqual(out["indexed_transactions"], 3_000_000)
        self.assertEqual(out["addresses_indexed"], 4_000_000)
        self.assertTrue(any("test" in warning for warning in out["warnings"]))

    def test_block_transaction_address_shapes(self):
        backend = _indexer()
        block = backend.block(BLOCK_HEIGHT)
        self.assertEqual(block["hash"], BLOCK_HASH)
        self.assertEqual(block["confirmations"], 95)
        tx = backend.transaction(TX_B)
        self.assertEqual(tx["input_total_sats"], 500_000_000)
        self.assertEqual(tx["fee_sats"], 100_000_000)
        self.assertEqual(tx["blocktime"], 1700000000)
        address = backend.address_info(ADDRESS, limit=10)
        self.assertEqual(address["balance_sats"], 12_500_000)
        self.assertEqual(address["tx_count"], 2)
        self.assertEqual(address["txs"][0]["direction"], "out")

    def test_proof_is_checked_against_the_indexers_own_block_root(self):
        # the indexer supplies the branch AND the root: the answer names that source instead of
        # leaving `verified` to be read as independent proof
        proof = _indexer().proof(BLOCK_HEIGHT, TX_C)
        self.assertEqual(proof["merkle"], BRANCH_C)
        self.assertIs(proof["verified"], True)
        self.assertIs(proof["indexer_internal_consistency"], True)
        self.assertEqual(proof["root_source"], "indexer")
        self.assertEqual(proof["merkleroot"], ROOT)

    def test_a_tampered_proof_is_flagged(self):
        payloads = _indexer_payloads()
        payloads["/api/v0/proof/%d/%s" % (BLOCK_HEIGHT, TX_C)] = {
            "height": BLOCK_HEIGHT, "blockhash": BLOCK_HASH, "txid": TX_C, "merkleroot": ROOT,
            "merkle": ["ee" + "0" * 62], "pos": 2}  # not the real branch
        proof = IndexerBackend("https://indexer.example", timeout=5.0, network="main",
                               fetch=_fake_indexer_fetch(payloads)).proof(BLOCK_HEIGHT, TX_C)
        self.assertIs(proof["verified"], False)
        self.assertIs(proof["indexer_internal_consistency"], False)

    def test_404_is_not_found(self):
        with self.assertRaises(NotFound):
            _indexer().block(77)

    def test_transport_and_shape_failures(self):
        with self.assertRaises(BackendError) as caught:
            IndexerBackend("https://indexer.example", timeout=5.0, network="main",
                           fetch=_failing_fetch).status()
        self.assertEqual(caught.exception.reason, "indexer_unreachable")
        with self.assertRaises(BackendError) as caught:
            IndexerBackend("https://indexer.example", timeout=5.0, network="main",
                           fetch=_junk_fetch).status()
        self.assertEqual(caught.exception.reason, "indexer_bad_response")

    def test_block_by_hash_is_refused_with_the_reason(self):
        with self.assertRaises(BackendError) as caught:
            _indexer().block(BLOCK_HASH)
        self.assertEqual(caught.exception.reason, "unsupported")
        self.assertIn("MAZA_MCP_RPC_URL", caught.exception.message)

    def test_path_segments_are_validated(self):
        backend = _indexer()
        with self.assertRaises(BackendError):
            backend.transaction("not hex at all")
        with self.assertRaises(BackendError):
            backend.address_info("spaces and slashes/are not allowed")


class CompositeTests(unittest.TestCase):
    def test_routing_and_fallback(self):
        node = _mazad()
        indexer = _indexer()
        both = Composite(node, indexer)

        # hash lookups: the indexer says unsupported, the composite falls back to the node
        block = both.block(BLOCK_HASH)
        self.assertEqual(block["source"], "mazad")
        # height lookups prefer the indexer
        self.assertEqual(both.block(BLOCK_HEIGHT)["source"], "indexer")
        # address lookups are indexer-only (the node has no address index)
        self.assertEqual(both.address_info(ADDRESS)["source"], "indexer")
        # wallet and spend go to the node
        self.assertEqual(both.wallet_info()["source"], "mazad")
        # status merges both, with the indexer's lag visible
        merged = both.status()
        self.assertEqual(merged["indexer"]["height"], 100)
        self.assertEqual(merged["indexer"]["behind_node_blocks"], 0)

    def test_indexer_lag_is_warned(self):
        payloads = _indexer_payloads()
        payloads["/health"] = dict(payloads["/health"], height=80)  # 20 blocks behind the node
        both = Composite(_mazad(), IndexerBackend("https://indexer.example", timeout=5.0, network="main",
                                                  fetch=_fake_indexer_fetch(payloads)))
        merged = both.status()
        self.assertEqual(merged["indexer"]["behind_node_blocks"], 20)
        self.assertTrue(any("20 blocks behind" in warning for warning in merged["warnings"]))

    def test_indexer_outage_falls_back_silently_for_status(self):
        both = Composite(_mazad(), IndexerBackend("https://indexer.example", timeout=5.0, network="main",
                                                  fetch=_failing_fetch))
        merged = both.status()
        self.assertEqual(merged["source"], "mazad")
        self.assertEqual(merged["indexer"]["error"], "indexer_unreachable")


class BaseBackendTests(unittest.TestCase):
    """The base class's optional operations answer in its own words, never with an AttributeError.

    Each optional operation is defined on Backend and refuses through _unsupported, so a backend
    that does not implement one is answered with the class's "unsupported" reason instead of a
    lookup failure. fee_estimate was the one member missing from that family: on the indexer, which
    has no fee estimate of its own, the call raised AttributeError - an error an agent reads as a
    crash, and one the tool layer could only survive by guarding the lookup with getattr.
    """

    def test_the_base_class_answers_a_fee_estimate_with_its_own_refusal(self):
        exc = refusal_of(lambda: Backend().fee_estimate(1000), Unsupported)
        self.assertEqual(exc.reason, "unsupported")
        self.assertEqual(exc.missing, ["the fee estimate"])
        self.assertEqual(exc.message,
                         "the fee estimate is not available through the base backend. "
                         "Configure MAZA_MCP_RPC_URL: a mazad quotes the fee rate; the indexer has none.")

    def test_a_backend_without_a_fee_estimate_of_its_own_never_leaks_attribute_error(self):
        indexer = _indexer()
        self.assertNotIn("fee_estimate", type(indexer).__dict__)  # the indexer implements none of its own
        exc = refusal_of(lambda: indexer.fee_estimate(1000), Unsupported)
        self.assertEqual(exc.reason, "unsupported")
        self.assertEqual(exc.missing, ["the fee estimate"])
        self.assertIn("through the indexer backend", exc.message)




class CompositeNetworkTests(unittest.TestCase):
    def test_two_backends_on_different_networks_are_refused_not_merged(self):
        node = _mazad()
        node.network = "main"
        indexer = IndexerBackend("https://indexer.example", timeout=5.0, network="test",
                                 fetch=_fake_indexer_fetch(_indexer_payloads()))
        with self.assertRaises(BackendError) as refused:
            Composite(node, indexer)
        self.assertEqual(refused.exception.reason, "network_mismatch")

    def test_a_transaction_lookup_passes_the_callers_resolve_inputs_on(self):
        class Indexer:
            name = "indexer"
            network = "main"
            def capabilities(self):
                return set()
            def transaction(self, txid, resolve_inputs=True):
                return {"txid": txid, "resolve_inputs": resolve_inputs}
        both = Composite(_mazad(), Indexer())
        self.assertFalse(both.transaction("ab" * 32, resolve_inputs=False)["resolve_inputs"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
