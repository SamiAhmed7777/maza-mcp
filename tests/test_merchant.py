import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from maza_mcp.config import Config, ConfigError
from maza_mcp.tools import MazaTools
from maza_mcp.server import McpStdioServer


class MerchantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Config(mode="demo", state_dir=tmp.name, price_enabled=False)
        self.args = dict(usd_amount="250.00", note="Plumbing services", idempotency_key="job-42")

    def test_default_disabled(self):
        self.assertNotIn("create_invoice", MazaTools(self.config).names)
        with self.assertRaises(ConfigError):
            Config.from_env({"MAZA_MCP_MERCHANT_URL": "https://example.invalid"})

    def test_malformed_receipt_and_wrong_mode(self):
        self.config.merchant_url = "https://example.invalid"
        self.config.merchant_token = "fixture-only"
        tools = MazaTools(self.config)
        self.assertNotIn("fixture-only", repr(self.config))
        for raw in (b"{}", b'{"chain_mode":"rpc"}', b"not json"):
            with patch("maza_mcp.http.fetch", return_value=(True, 200, raw, "")):
                result = tools.handle("create_invoice", self.args)
                self.assertEqual(result["error"]["code"], "invoice_unavailable")
                self.assertNotIn("fixture-only", json.dumps(result))
        for bad in ("0.00", "1.001", "2e4", "-1"):
            self.assertFalse(tools.handle("create_invoice", dict(self.args, usd_amount=bad))["ok"])

    @unittest.skipUnless(os.getenv("MAZA_INVOICE_TEST") == "1", "requires pinned mock MazaPay")
    def test_checkout(self):
        import test_paylinks as fixture
        from mazapay import config
        case = fixture.TestPaymentLinks
        case.setUpClass()
        self.addCleanup(case.tearDownClass)
        buyer = case()
        buyer.setUp()
        self.config.merchant_url = "http://127.0.0.1:%s" % case.port
        self.config.merchant_token = config.MERCHANT_TOKEN = "invoice-only"
        tools = MazaTools(self.config)
        server = McpStdioServer(tools)
        server.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                       "params": {"capabilities": {}, "protocolVersion": "2025-06-18",
                                  "clientInfo": {"name": "fixture", "version": "1"}}})
        server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        def call(name, args):
            reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": args}})
            env = json.loads(reply["result"]["content"][0]["text"])
            self.assertTrue(env["simulated"] and env["ok"], env)
            return env["result"]
        link = call("create_invoice", self.args)
        self.assertEqual(link, call("create_invoice", self.args))
        self.assertEqual(link["usd_amount"], "250.00")
        self.assertEqual(link["status"], "open")
        lid = link["invoice_id"]
        self.assertTrue(link["payment_url"].endswith("/pay/" + lid))
        self.assertEqual(tools.handle("create_invoice", dict(self.args, usd_amount="260"))["error"]["code"],
                         "invoice_conflict")
        args = {"invoice_id": lid}
        self.assertTrue(call("wait_for_invoice", dict(args, seconds=1))["timed_out"])
        _, order = buyer._req("POST", "/pay/" + lid + "/checkout", {}, None)
        self.assertEqual(call("get_invoice", args)["status"], "awaiting")
        def confirm():
            buyer._req("POST", "/orders/" + order["id"] + "/simulate_payment", {})
            buyer._req("POST", "/watch", {})
        timer = threading.Timer(.2, confirm)
        timer.start()
        self.addCleanup(timer.join)
        paid = call("wait_for_invoice", dict(args, seconds=8))
        self.assertTrue(paid["paid"])
        self.assertFalse(paid["timed_out"])
        self.assertEqual(paid["confirmations"], 6)
        self.assertEqual(call("get_invoice", args)["status"], "paid")
