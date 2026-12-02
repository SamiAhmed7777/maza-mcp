"""Live: a REAL MazaCore daemon (mazad, testnet, offline) behind MazadBackend.

MazaCore's own JSON-RPC surface is the judge: the RPC backend, the guards,
the spend path (refused here - an offline testnet wallet holds nothing),
the allowlisted passthrough, diagnostics and a real wallet backup all run
against a genuine mazad. No mainnet money, no network: a private testnet
chain in a temp directory, started and stopped by this test.

Verified against MazaCore 0.16.3 (MazaCore:0.16.3, protocol 70015).

    MAZAMCP_TEST_MAZAD=/path/to/mazad python3 -m unittest tests.test_live_daemon
"""

import os
import shutil
import subprocess
import tempfile
import time
import unittest

from maza_mcp import addresses
from maza_mcp.config import Config
from maza_mcp.jsonrpc import JsonRpcClient
from maza_mcp.tools import MazaTools

MAZAD = os.environ.get("MAZAMCP_TEST_MAZAD", os.environ.get("MAZATRADE_TEST_MAZAD", ""))
USER = "maza-mcp-test"
PASSWORD = "test-password-only-testnet"
# a regtest genesis assert in the 0.16.3 scratch build made us move to testnet
KEY = "live-000011"


def _free_port():
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _call(tools, name, **arguments):
    return tools.handle(name, arguments)


def _expect_error(envelope, code, what):
    if envelope["ok"]:
        raise AssertionError("%s should have been refused (%s)" % (what, code))
    if envelope["error"]["code"] != code:
        raise AssertionError("%s: expected %s, got %s (%s)" % (what, code, envelope["error"]["code"],
                                                                envelope["error"]["message"]))


@unittest.skipUnless(MAZAD, "set MAZAMCP_TEST_MAZAD to a mazad binary to run the live daemon tests")
class LiveDaemonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="maza-mcp-live-")
        cls.port = _free_port()
        cls.log = open(os.path.join(cls.work, "mazad.log"), "w")
        cls.daemon = subprocess.Popen(
            [MAZAD, "-testnet", "-datadir=%s" % cls.work, "-txindex=1", "-server", "-listen=0", "-connect=0",
             "-dnsseed=0", "-rpcbind=127.0.0.1", "-rpcallowip=127.0.0.1", "-rpcport=%d" % cls.port,
             "-rpcuser=%s" % USER, "-rpcpassword=%s" % PASSWORD, "-fallbackfee=0.00001000"],
            stdout=cls.log, stderr=subprocess.STDOUT, cwd=cls.work)
        cls.client = JsonRpcClient("http://127.0.0.1:%d" % cls.port, user=USER, password=PASSWORD, timeout=30)
        cls._wait_ready()
        cls.state = tempfile.mkdtemp(prefix="maza-mcp-live-state-")
        cls.config = Config(mode="rpc", network="test", rpc_url="http://127.0.0.1:%d" % cls.port,
                            rpc_user=USER, rpc_password=PASSWORD, rpc_timeout=30.0,
                            allow_send=True, max_send_maza="20", max_daily_maza="40",
                            allow_admin=True, allow_broadcast=True, price_enabled=False,
                            state_dir=cls.state)
        cls.config.validate()

    @classmethod
    def _wait_ready(cls, attempts=200, delay=0.25):
        for _attempt in range(attempts):
            try:
                cls.client.call("getblockchaininfo")
                return
            except Exception:
                time.sleep(delay)
        try:
            cls.tearDownClass()
        finally:
            raise RuntimeError("mazad did not come up; log: %s" % os.path.join(cls.work, "mazad.log"))

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "daemon", None) is not None and cls.daemon.poll() is None:
            try:
                cls.client.call("stop")
            except Exception:
                cls.daemon.terminate()
            try:
                cls.daemon.wait(timeout=60)
            except subprocess.TimeoutExpired:
                cls.daemon.kill()
                cls.daemon.wait()
        if getattr(cls, "log", None) is not None:
            cls.log.close()
        for folder in (getattr(cls, "work", None), getattr(cls, "state", None)):
            if folder:
                shutil.rmtree(folder, ignore_errors=True)

    def setUp(self):
        self.tools = MazaTools(self.config)

    # ------------------------------------------------------------- the tests
    def test_status_and_chain_reads(self):
        status = _call(self.tools, "get_status")
        self.assertTrue(status["ok"], status)
        chain = status["result"]["chain"]
        self.assertEqual(chain["chain"], "test")
        self.assertEqual(chain["height"], 0)  # offline: genesis only
        self.assertFalse(chain["simulated"])
        self.assertEqual(chain["node"]["subversion"], "/MazaCore:0.16.3/")
        self.assertTrue(chain["wallet_loaded"])
        self.assertIn("spend", status["result"]["tools"])
        self.assertIn("rpc_read", status["result"]["tools"]["admin"])  # allow_admin is on
        caps = set(status["result"]["server"]["capabilities"])
        self.assertTrue({"read", "search", "proof", "wallet", "spend", "admin"} <= caps)
        self.assertEqual(status["result"]["limits"]["spent_today_maza"], "0.00000000")

        block = _call(self.tools, "get_block", height_or_hash=0)
        self.assertTrue(block["ok"], block)
        self.assertEqual(block["result"]["height"], 0)
        self.assertEqual(block["result"]["ntx"], 1)  # the genesis coinbase
        by_hash = _call(self.tools, "get_block", height_or_hash=block["result"]["hash"])
        self.assertTrue(by_hash["ok"] and by_hash["result"]["height"] == 0)
        _expect_error(_call(self.tools, "get_block", height_or_hash=999999), "not_found", "far block")

        # the genesis coinbase: its "proof" is the trivial one (txid == merkleroot)
        txid = block["result"]["txids"][0]
        root = block["result"]["merkleroot"]
        proof = _call(self.tools, "get_merkle_proof", height=0, txid=txid)
        self.assertTrue(proof["ok"] and proof["result"]["verified"] is True, proof)
        verified = _call(self.tools, "verify_merkle_proof", txid=txid, merkleroot=root,
                         merkle=proof["result"]["merkle"], pos=proof["result"]["pos"])
        self.assertTrue(verified["ok"] and verified["result"]["valid"] is True)

        search = _call(self.tools, "search", query="0")
        self.assertTrue(search["ok"] and search["result"]["type"] == "block", search)

    def test_wallet_guards_and_spend_refusals(self):
        info = _call(self.tools, "get_wallet_info")
        self.assertTrue(info["ok"], info)
        self.assertEqual(info["result"]["balance_sats"], 0)  # offline testnet: nothing to spend
        self.assertFalse(info["result"]["simulated"])
        self.assertTrue(any("WHOLE wallet" in warning for warning in info["result"]["warnings"]))

        new = _call(self.tools, "get_new_address", label="live-test")
        self.assertTrue(new["ok"])
        to = new["result"]["address"]
        self.assertTrue(new["result"]["in_wallet"])
        self.assertTrue(addresses.inspect(to)["valid"])
        self.assertEqual(addresses.inspect(to)["network"], "test")

        # the guards, in order, before anything reaches the node
        _expect_error(_call(self.tools, "send", to_address=to, amount_maza="20.00000001", idempotency_key=KEY + "2"),
                      "cap_exceeded", "per-tx cap")
        mainnet = addresses.demo_address("not-this-chain", "main")
        _expect_error(_call(self.tools, "send", to_address=mainnet, amount_maza="1", idempotency_key=KEY + "3"),
                      "wrong_network", "mainnet address on testnet")
        _expect_error(_call(self.tools, "send", to_address="not-an-address", amount_maza="1", idempotency_key=KEY + "4"),
                      "invalid_address", "garbage address")

        # preview: everything decided, nothing moved, and the balance verdict is honest
        preview = _call(self.tools, "preview_send", to_address=to, amount_maza="1", idempotency_key=KEY)
        self.assertTrue(preview["ok"], preview)
        self.assertFalse(preview["result"]["allowed"])
        self.assertEqual(preview["result"]["coin_scope"], "wallet")
        self.assertEqual(preview["result"]["blocking"][0]["code"], "insufficient_funds")
        self.assertEqual(preview["result"]["blocking"][0]["available_sats"], 0)

        # a real node refusal (mazad wallet error -6), mapped to its coded error
        _expect_error(_call(self.tools, "send", to_address=to, amount_maza="1", idempotency_key=KEY,
                            note="live testnet probe"), "insufficient_funds", "spend with an empty wallet")

        # the caps ledger untouched by refusals, and read back from a fresh server object
        reloaded = MazaTools(self.config)
        self.assertEqual(reloaded.handle("get_status", {})["result"]["limits"]["spent_today_maza"], "0.00000000")
        # 36 MAZA is over the per-transaction cap (20) and would also blow the daily cap; per-tx fires first
        _expect_error(_call(self.tools, "send", to_address=to, amount_maza="36", idempotency_key=KEY + "5"),
                      "cap_exceeded", "over the caps")

        # a malformed raw transaction is decoded locally and refused before relay (amount as a
        # string: this RPC client refuses floats in money positions, by design)
        raw = self.client.call("createrawtransaction", [], {to: "1.0"})
        _expect_error(_call(self.tools, "broadcast_tx", raw_tx_hex=raw), "invalid_tx", "input-less raw tx")

        # the audit trail: every call above, one JSON line each, free text redacted
        audit_path = os.path.join(self.state, "audit.jsonl")
        with open(audit_path) as handle:
            lines = [line for line in handle if line.strip()]
        sends = [line for line in lines if '"tool":"send"' in line]
        self.assertTrue(sends)
        self.assertTrue(any('"insufficient_funds"' in line for line in sends))  # the real node refusal
        self.assertTrue(any('"cap_exceeded"' in line for line in sends))  # and the local cap guard
        self.assertFalse(any("live testnet probe" in line for line in lines))  # the note text never lands
        self.assertTrue(any('"note":"<redacted:' in line for line in sends))  # its length marker does

    def test_admin_paths(self):
        diag = _call(self.tools, "node_diagnostics")
        self.assertTrue(diag["ok"], diag)
        self.assertIn("uptime_s", diag["result"])
        self.assertIn("relay_fee_per_kb_sats", diag["result"])

        read = _call(self.tools, "rpc_read", method="getblockchaininfo")
        self.assertTrue(read["ok"] and read["result"]["result"]["chain"] == "test")
        _expect_error(_call(self.tools, "rpc_read", method="dumpprivkey", params=[addresses.demo_address("k", "test")]),
                      "rpc_not_allowed", "dangerous RPC")
        _expect_error(_call(self.tools, "rpc_read", method="walletpassphrase", params=["x", 60]),
                      "rpc_not_allowed", "passphrase RPC")

        # backupwallet writes where mazad runs; the daemon's cwd is this test's temp dir
        backup = _call(self.tools, "wallet_backup", filename="maza-mcp-live.bak")
        self.assertTrue(backup["ok"], backup)
        path = os.path.join(self.work, "maza-mcp-live.bak")
        self.assertTrue(os.path.exists(path), backup["result"])
        with open(path, "rb") as handle:
            self.assertGreater(len(handle.read()), 1000)  # a real wallet file, not a stub
        os.remove(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
