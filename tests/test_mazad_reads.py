"""The node backend's wallet reports, relay, diagnostics, admin RPC passthrough, and the failures
before a payment - read off what it hands a scripted node.  The wallet path is in
test_mazad_wallet.py, the restricted build in test_mazad_restricted.py and the chain reads in
test_mazad_chain.py; the stand-ins are in mazad_harness.py.

Where the expected answers come from:

* the daemon's own error codes, src/rpc/protocol.h at 03e8f72746757b603d9855d3130cbffcd5100430
  (RPC_WALLET_UNLOCK_NEEDED is -13, RPC_METHOD_NOT_FOUND -32601, ...), and the texts
  rpcwallet.cpp raises them with.
* the backend's own contract (its docstrings and refusal texts): which failures before a payment
  are definite, what each is called, and what the passthrough accepts.
* IEEE 754 for the one integer fact: a double holds integers exactly up to 2 ** 53.
"""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from maza_mcp.backends.mazad import MAX_PASSTHROUGH_PARAMS  # noqa: E402
from maza_mcp.jsonrpc import JsonRpcClient, RpcParamError  # noqa: E402
from outcome_harness import refusal_of, value_of  # noqa: E402
from mazad_harness import BackendError, ESTIMATED_PER_KB, FROM, GETNETTOTALS, NO_ESTIMATE, Node, NotFound, OTHER, PAYEE, RpcError, RpcTransportError, backend, coin, diagnostics_script, error_of, script  # noqa: E402


class WalletReadTests(unittest.TestCase):
    """The wallet reads behind the tools: utxos, a new address, transactions, an address."""

    def test_utxos_are_sorted_largest_first_and_capped(self):
        rows = [coin(30000, txid="bb", vout=2), coin(120000, txid="cc", vout=1, confirmations=0, safe=False),
                coin(120000, txid="aa", vout=7)]
        node = Node(listunspent=lambda node, *params: rows)
        result = backend(node).utxos(minconf=6, addresses=[FROM], limit=2)
        self.assertEqual(node.calls_to("listunspent"), [(6, 9999999, [FROM])])
        self.assertEqual([(row["txid"][:2], row["vout"]) for row in result], [("aa", 7), ("cc", 1)])
        self.assertEqual(result[1], {"txid": "cc" * 32, "vout": 1, "address": FROM, "amount_sats": 120000,
                                     "confirmations": 0, "spendable": True, "solvable": True, "safe": False,
                                     "account": ""})

    def test_a_new_address_carries_its_label_or_is_refused_for_it(self):
        node = Node(**script(getnewaddress=lambda node, label: "new-" + label))
        self.assertEqual(backend(node).new_address(" tips "), "new-tips")
        self.assertEqual(node.calls_to("getnewaddress"), [("tips",)])
        for label in ("n" * 61, "tab\there"):
            with self.subTest(label=label):
                node = Node(**script(getnewaddress=lambda node, label: "new"))
                self.assertEqual(error_of(lambda: backend(node).new_address(label)).reason, "invalid_label")
                self.assertNotIn("getnewaddress", node.methods())
        node = Node(**script(getnewaddress=lambda node, label: "new"))
        self.assertEqual(backend(node).new_address(), "new")
        node = Node(getwalletinfo=RpcError(-18, "wallet not found"))
        self.assertEqual(error_of(lambda: backend(node).new_address("x")).reason, "no_wallet")

    def test_transactions_keep_the_amounts_sign_and_report_the_fee_as_what_was_paid(self):
        rows = [{"txid": "aa" * 32, "address": FROM, "account": "", "category": "send", "amount": -0.5, "fee": -0.0001,
                 "confirmations": 2, "blockhash": "bb" * 32, "blocktime": 7, "time": 6, "vout": 0, "label": "tips"},
                {"txid": "cc" * 32, "address": OTHER, "account": "tips2", "category": "receive", "amount": 0.25,
                 "confirmations": 1, "blocktime": 9, "time": 8, "vout": 1},
                {"txid": "dd" * 32, "address": FROM, "category": "receive", "amount": 0.125}]
        node = Node(listtransactions=lambda node, *params: rows)
        result = backend(node).transactions(count=2, skip=5)
        self.assertEqual(node.calls_to("listtransactions"), [("*", 7, 5, True)])
        self.assertEqual([(row["amount_sats"], row["fee_sats"], row["label"]) for row in result],
                         [(-50000000, 10000, "tips"), (25000000, None, "tips2")])
        self.assertEqual((result[0]["category"], result[0]["blocktime"], result[0]["txid"]), ("send", 7, "aa" * 32))
        result = backend(node).transactions(count=5, address=FROM)
        self.assertEqual(node.calls_to("listtransactions")[-1], ("*", 1000, 0, True))
        self.assertEqual([row["txid"][:2] for row in result], ["aa", "dd"])
        self.assertIsNone(result[1]["label"])

    def test_skip_applies_inside_one_address_rows_where_the_node_cannot_apply_it(self):
        # The node pages the wallet's rows as a whole. With an address filter the client reads the
        # newest 1000 rows, so it skips inside that address's own: a page is not page one again.
        history = [{"txid": digit * 32, "address": FROM, "category": "receive", "amount": 0.125}
                   for digit in "1234"]
        history.insert(1, {"txid": "ff" * 32, "address": OTHER, "category": "receive", "amount": 1.0})
        node = Node(listtransactions=lambda node, *params: history)
        result = backend(node).transactions(count=2, skip=1, address=FROM)
        self.assertEqual(node.calls_to("listtransactions"), [("*", 1000, 0, True)])
        self.assertEqual([row["txid"][:2] for row in result], ["22", "33"])
        self.assertEqual(backend(node).transactions(count=5, skip=4, address=FROM), [])

    def test_an_address_outside_the_wallet_is_answered_without_asking_for_its_coins(self):
        node = Node(validateaddress={"isvalid": True, "ismine": False, "iswatchonly": False})
        result = backend(node).address_info(OTHER)
        self.assertEqual((result["valid"], result["in_wallet"], result["balance_sats"]), (True, False, None))
        self.assertIn("MAZA_MCP_INDEXER_URL", result["note"])
        self.assertEqual(node.methods(), ["validateaddress"])
        node = Node(validateaddress={"isvalid": False})
        result = backend(node).address_info("not-an-address")
        self.assertEqual((result["valid"], result["note"]), (False, "The node reports this address as invalid."))
        self.assertEqual(node.calls_to("validateaddress"), [("not-an-address",)])

    def test_address_information_separates_confirmed_from_unconfirmed_coins(self):
        rows = [coin(50000000), coin(25000000, txid="bb", confirmations=0), coin(10000000, txid="cc", confirmations=1)]
        history = [{"txid": "ee" * 32, "address": FROM, "category": "receive", "amount": 0.5, "confirmations": 9,
                    "blockhash": "ff" * 32, "blocktime": 50, "time": 49},
                   {"txid": "dd" * 32, "address": OTHER, "category": "receive", "amount": 9.0},
                   {"txid": "ee" * 32, "address": FROM, "category": "send", "amount": -0.1, "confirmations": 3,
                    "time": 60}]
        node = Node(validateaddress={"isvalid": True, "ismine": True, "iswatchonly": False, "account": "tips"},
                    listunspent=lambda node, *params: rows, getreceivedbyaddress=lambda node, *params: 0.9,
                    listtransactions=lambda node, *params: history)
        result = backend(node).address_info(FROM, limit=2)
        self.assertEqual(node.calls_to("listunspent"), [(0, 9999999, [FROM])])
        self.assertEqual(node.calls_to("getreceivedbyaddress"), [(FROM, 0)])
        self.assertEqual(node.calls_to("listtransactions"), [("tips", 200, 0, True)])
        self.assertEqual((result["balance_sats"], result["unconfirmed_balance_sats"], result["total_received_sats"]),
                         (60000000, 25000000, 90000000))
        self.assertEqual((result["account"], result["tx_count"], result["truncated"]), ("tips", None, True))
        self.assertEqual([(row["value_sats"], row["direction"], row["time"]) for row in result["txs"]],
                         [(50000000, "in", 50), (10000000, "out", 60)])

    def test_an_address_is_called_truncated_while_the_node_may_hold_older_rows_of_it(self):
        # listtransactions hands back the wallet's newest 200 rows. A full window may hide this
        # address's older rows behind other addresses' transactions: a short list is then no
        # complete one.
        def window(size):
            rows = [{"txid": "%064x" % number, "address": OTHER, "category": "receive", "amount": 1.0}
                    for number in range(size)]
            rows[7]["address"] = FROM
            return backend(Node(validateaddress={"isvalid": True, "ismine": True},
                                listunspent=lambda node, *params: [],
                                getreceivedbyaddress=lambda node, *params: 0,
                                listtransactions=lambda node, *params: rows))

        short = window(199).address_info(FROM, limit=10)
        full = window(200).address_info(FROM, limit=10)
        self.assertEqual(([row["txid"][:2] for row in short["txs"]], short["truncated"]), (["00"], False))
        self.assertEqual(([row["txid"][:2] for row in full["txs"]], full["truncated"]), (["00"], True))

    def test_received_is_what_the_node_counts_with_that_many_confirmations(self):
        node = Node(getreceivedbyaddress=lambda node, *params: 0.25)
        self.assertEqual(backend(node).received(FROM, 6), 25000000)
        self.assertEqual(node.calls_to("getreceivedbyaddress"), [(FROM, 6)])

    def test_an_unreadable_cookie_file_is_named_as_such_and_the_node_was_not_asked(self):
        # The real transport reads the cookie before any request is built, so the failure is a
        # local one that comes before any coin can move: the text names the file, no request is
        # built, and the reason code stays node_unreachable - which the send path turns into a
        # definite "nothing was sent" when it happens before the broadcast (mazad.py, _before_send).
        asked = []
        with tempfile.TemporaryDirectory(prefix="maza-mcp-read-test-") as folder:
            transport = JsonRpcClient("http://127.0.0.1:1/", cookie_path=folder,
                                      opener=lambda request, timeout: asked.append(request))
            exc = error_of(lambda: backend(transport).transactions())
        self.assertEqual(exc.reason, "node_unreachable")
        self.assertEqual(exc.message, "The node's cookie file could not be read, so the node was not asked.")
        self.assertEqual(asked, [])

    def test_a_parameter_the_request_text_cannot_carry_is_a_definite_refusal(self):
        # Refused while the request was being built, so the node was not asked: a refusal with a
        # reason of its own, never a node that "did not answer" (which the send path reads as an
        # outcome nobody knows).
        text = ("a parameter is spelled like an amount marker (__maza_amount_0__), which the request text "
                "reserves for its own amounts")
        exc = refusal_of(lambda: backend(Node(**script(listtransactions=RpcParamError(text)))).transactions(),
                         BackendError)
        self.assertEqual((exc.reason, exc.message),
                         ("invalid_params", "The request to the node could not be built, so the node was "
                                           "not asked (%s)." % text))

    def test_a_wallet_only_transaction_is_shown_from_the_wallets_point_of_view(self):
        answer = {"amount": 0.4999, "fee": -0.0001, "confirmations": 4, "blockhash": "bb" * 32, "blocktime": 70,
                  "time": 69, "hex": "ab" * 100,
                  "details": [{"address": FROM, "category": "receive", "amount": 0.5, "vout": 0},
                              {"address": OTHER, "category": "send", "amount": -0.0001, "vout": 1}]}
        missing = RpcError(-5, "No such mempool or blockchain transaction")
        node = Node(getrawtransaction=missing, gettransaction=answer, getblock={"height": 123})
        result = backend(node).transaction("ef" * 32)
        self.assertEqual(node.methods(), ["getrawtransaction", "gettransaction", "getblock"])
        self.assertEqual(node.calls_to("gettransaction"), [("ef" * 32,)])
        self.assertEqual((result["source"], result["height"], result["fee_sats"], result["amount_sats"]),
                         ("mazad (wallet)", 123, 10000, 49990000))
        # As the wallet sees it: each detail signed by its direction, which the row names.
        self.assertEqual([(row["n"], row["value_sats"], row["wallet_category"], row["addresses"]) for row in result["vout"]],
                         [(0, 50000000, "receive", [FROM]), (1, -10000, "send", [OTHER])])
        self.assertEqual((result["input_total_sats"], result["output_total_sats"], result["vin"]), (None, None, []))
        node = Node(getrawtransaction=missing, gettransaction=RpcError(-5, "Invalid or non-wallet transaction id"))
        with self.assertRaises(NotFound):
            backend(node).transaction("ef" * 32)

    def test_a_transaction_id_that_is_not_64_hex_characters_is_refused_before_any_request(self):
        for bad in ("ef" * 31, "zz" * 32, 12345, None):
            with self.subTest(value=str(bad)[:12]):
                node = Node(getrawtransaction=lambda node, *params: {"txid": "ef" * 32, "vin": [], "vout": []})
                self.assertEqual(error_of(lambda: backend(node).transaction(bad)).reason, "invalid_txid")
                self.assertEqual(node.methods(), [])

    def test_a_transaction_id_in_capitals_is_asked_for_in_lower_case(self):
        node = Node(getrawtransaction=lambda node, *params: {"txid": "ef" * 32, "vin": [], "vout": []})
        result = backend(node).transaction("EF" * 32)
        self.assertEqual(node.calls_to("getrawtransaction"), [("ef" * 32, True)])
        self.assertEqual(result["txid"], "ef" * 32)


class RelayAndDiagnosticsTests(unittest.TestCase):
    """A raw transaction handed over as it is, and the node's diagnostics."""

    def test_a_raw_transaction_is_checked_and_relayed_as_given(self):
        node = Node(sendrawtransaction=lambda node, raw: "AB" * 32)
        self.assertEqual(backend(node).broadcast("ab" * 120), {"txid": "ab" * 32})
        self.assertEqual(node.calls_to("sendrawtransaction"), [("ab" * 120,)])
        for bad in ("abc", "zz" * 60, "", 4294967295):
            with self.subTest(value=str(bad)[:12]):
                node = Node(sendrawtransaction=lambda node, raw: "ab" * 32)
                self.assertEqual(error_of(lambda: backend(node).broadcast(bad)).reason, "invalid_tx")
                self.assertEqual(node.methods(), [])

    def test_an_answer_that_is_not_a_transaction_id_is_passed_on_as_such(self):
        for answer in (None, {"txid": "ab" * 32}, "", "ab" * 31):
            with self.subTest(answer=str(answer)[:24]):
                node = Node(sendrawtransaction=lambda node, raw: answer)
                self.assertEqual(backend(node).broadcast("ab" * 120), {})

    def test_diagnostics_report_peers_totals_fees_and_the_wallet(self):
        node = Node(**diagnostics_script())
        result = backend(node).diagnostics()
        self.assertEqual((result["peer_count"], len(result["peers"])), (60, 50))
        self.assertEqual(sorted(result["peers"][0]),
                         ["addr", "banscore", "bytesrecv", "bytessent", "conntime", "inbound", "pingtime",
                          "startingheight", "subver", "synced_blocks", "synced_headers", "version"])
        self.assertEqual((result["peers"][0]["subver"], result["peers"][49]["addr"]), ("/MazaCore:0.16.4/", "peer-49"))
        self.assertEqual(result["net_totals"], {"bytes_sent": 15781862, "bytes_received": 32301437,
                                                "time_millis": 1796170247561})
        self.assertEqual(result["fee_estimate"], {"sat_per_kb": ESTIMATED_PER_KB, "target_blocks": 6})
        self.assertEqual((result["relay_fee_per_kb_sats"], result["mempool_min_fee_per_kb_sats"],
                          result.get("time_offset_s"), result["uptime_s"], result["wallet_loaded"]),
                         (1000, 1000, 0, 12, True))

    def test_the_network_totals_come_from_the_fields_getnettotals_actually_answers_with(self):
        # The fixture is a sanitized copy of a live MazaCore 0.16.4 getnettotals answer, whose only
        # fields are totalbytesrecv, totalbytessent, timemillis and uploadtarget (maza-cli help
        # getnettotals). Nothing here is aliased to what the backend happens to read, so a mapping
        # off any other key reports nulls - which is what a live node would get.
        node = Node(**diagnostics_script(getnettotals=dict(GETNETTOTALS)))
        result = backend(node).diagnostics()
        self.assertEqual(node.calls_to("getnettotals"), [()])
        self.assertEqual(result["net_totals"], {"bytes_sent": GETNETTOTALS["totalbytessent"],
                                                "bytes_received": GETNETTOTALS["totalbytesrecv"],
                                                "time_millis": GETNETTOTALS["timemillis"]})
        for key, value in result["net_totals"].items():
            self.assertIsInstance(value, int, "%s was not read off the daemon's answer (%r)" % (key, value))

    def test_diagnostics_without_a_fee_estimate_say_so(self):
        node = Node(**diagnostics_script(estimatesmartfee=NO_ESTIMATE))
        self.assertIsNone(backend(node).diagnostics()["fee_estimate"])


class BeforeSendTests(unittest.TestCase):
    """Which failures before a payment are definite, and what each is called."""

    def test_a_credentials_failure_at_the_wallet_probe_keeps_its_own_name(self):
        node = Node(**script(getwalletinfo=RpcTransportError("unauthorized")))
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "", None))
        self.assertEqual((exc.reason, exc.message), ("unauthorized", "The node rejected the RPC credentials."))
        self.assertEqual(node.methods(), ["getwalletinfo"])

    def test_a_locked_wallet_at_the_probe_is_named_for_what_the_node_said(self):
        # -13 is RPC_WALLET_UNLOCK_NEEDED in the daemon's own rpc/protocol.h; the text is what
        # rpcwallet.cpp raises with it.
        locked = RpcError(-13, "Error: Please enter the wallet passphrase with walletpassphrase first.")
        node = Node(**script(getwalletinfo=locked))
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "", None))
        self.assertEqual(exc.reason, "wallet_locked")
        self.assertIn("Unlock it on the node", exc.message)
        self.assertEqual(node.methods(), ["getwalletinfo"])
        # And a refusal the client raised under that name is passed on word for word.
        node = Node(**script(getwalletinfo=BackendError("wallet_locked", "as the client said")))
        exc = error_of(lambda: backend(node).send(PAYEE, 100000, "", None))
        self.assertEqual((exc.reason, exc.message, node.methods()), ("wallet_locked", "as the client said", ["getwalletinfo"]))


class PassthroughTests(unittest.TestCase):
    """The read-only RPC passthrough's own two guards on the parameters."""

    def refused(self, params):
        node = Node(**script(getblockchaininfo={"chain": "main"}))
        exc = error_of(lambda: backend(node).rpc_allowlisted("getblockchaininfo", params))
        return exc.reason, node.methods()

    def test_the_parameters_are_a_short_list_and_nothing_else(self):
        for params in ("abc", {"height": 1}, None, 7, [0] * (MAX_PASSTHROUGH_PARAMS + 1)):
            with self.subTest(params=params):
                self.assertEqual(self.refused(params), ("invalid_params", []))
        node = Node(**script(getblock=lambda node, *params: {"heard": list(params)}))
        passed = value_of(lambda: backend(node).rpc_allowlisted("getblock", [0] * MAX_PASSTHROUGH_PARAMS), "the passthrough")
        self.assertEqual(passed["heard"], [0] * MAX_PASSTHROUGH_PARAMS)

    def test_an_integer_parameter_must_be_one_a_browser_would_not_round(self):
        exact = 2 ** 53      # the largest integer an IEEE 754 double holds exactly: 9007199254740992
        node = Node(**script(getblock=lambda node, *params: {"heard": list(params)}))
        passed = value_of(lambda: backend(node).rpc_allowlisted("getblock", [exact, -exact, True, False, None, "7"]),
                          "the passthrough")
        self.assertEqual(passed["heard"], [exact, -exact, True, False, None, "7"])
        for value in (exact + 1, -exact - 1, 2 ** 63):
            with self.subTest(value=value):
                self.assertEqual(self.refused([value]), ("invalid_params", []))


class DiagnosticsFeeTests(unittest.TestCase):
    def test_without_a_fee_estimate_the_diagnostics_say_so_and_with_one_name_it(self):
        node = Node(**diagnostics_script(estimatesmartfee=RpcError(-32601, "Method not found")))
        self.assertIsNone(backend(node).diagnostics()["fee_estimate"])
        node = Node(**diagnostics_script(estimatesmartfee={"feerate": 0.001, "blocks": 6}))
        # 0.00100000 MAZA per kB is 100000 satoshis per kB.
        self.assertEqual(backend(node).diagnostics()["fee_estimate"], {"sat_per_kb": 100000, "target_blocks": 6})


class BackupTests(unittest.TestCase):
    """backup() writes the node's own wallet backup to the named file and reports its size."""

    def test_a_backup_is_requested_by_its_bare_filename(self):
        node = Node(**script(backupwallet=lambda *params: None))
        out = backend(node).backup("wallet.bak")
        self.assertEqual(node.calls_to("backupwallet"), [("wallet.bak",)])
        self.assertEqual(out["filename"], "wallet.bak")
        self.assertIn("node host", out["note"])

    def test_a_backup_name_with_a_path_is_refused_before_the_node_is_asked(self):
        node = Node(**script(backupwallet=lambda *params: None))
        refused = error_of(lambda: backend(node).backup("../../etc/wallet.bak"))
        self.assertEqual(refused.reason, "invalid_filename")
        self.assertEqual(node.calls_to("backupwallet"), [])

