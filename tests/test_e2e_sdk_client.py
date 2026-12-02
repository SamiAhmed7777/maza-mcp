"""End-to-end: this stdio server through the OFFICIAL mcp Python SDK client.

The server speaks the protocol by hand (no SDK), so its compatibility with
real hosts must be proven with a real client. This test starts
``python -m maza_mcp serve`` as a subprocess (the way an agent host would),
drives it with ``mcp.client.stdio.stdio_client`` + ``ClientSession`` and
checks the protocol handshake, tool listing and every tool result the SDK
hands back. Demo mode: no network, no money.
"""

import json
import os
import sys
import tempfile
import unittest

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:  # the official SDK is an optional TEST dependency; the server itself needs none
    ClientSession = StdioServerParameters = stdio_client = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _spawn_args(state_dir):
    # scrub the parent shell's MAZA_MCP_* so the test inherits no half-live
    # configuration (an exported MAZA_MCP_ALLOW_ADMIN from an rpc-mode battery
    # would make the demo-mode server refuse to start, by design)
    clean = {key: value for key, value in os.environ.items()
             if not key.startswith("MAZA_MCP") and not key.startswith("MAZAMCP")}
    return StdioServerParameters(
        command=sys.executable, args=["-m", "maza_mcp", "serve"],
        env={**clean, "MAZA_MCP_MODE": "demo", "MAZA_MCP_NETWORK": "main",
             "MAZA_MCP_STATE_DIR": state_dir, "MAZA_MCP_PRICE": "0", "MAZA_MCP_AUDIT": "0"},
        cwd=ROOT)


def _field(model, *names):
    """Read the first present attribute name (field aliases differ across SDK versions)."""
    data = model.model_dump(exclude_none=True) if hasattr(model, "model_dump") else dict(model)
    for name in names:
        if name in data:
            return data[name]
    raise KeyError(names)


@unittest.skipUnless(ClientSession, "the official 'mcp' SDK is not installed (pip install mcp); the server needs no SDK")
class SdkClientE2E(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state_dir = tempfile.mkdtemp(prefix="maza-mcp-e2e-sdk-")

    async def test_full_session(self):
        async with stdio_client(_spawn_args(self.state_dir)) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                self.assertEqual(_field(init, "serverInfo", "server_info")["name"], "maza-mcp")
                self.assertIsNotNone(_field(init, "capabilities", "caps")["tools"])
                tools = await session.list_tools()
                names = {tool.name for tool in tools.tools}
                self.assertIn("get_status", names)
                self.assertIn("verify_merkle_proof", names)
                self.assertIn("send", names)
                self.assertNotIn("rpc_read", names)  # admin tools stay off unless enabled
                for tool in tools.tools:
                    schema = _field(tool, "inputSchema", "input_schema")
                    self.assertEqual(schema["type"], "object")
                    self.assertIn("properties", schema)
                    self.assertTrue(tool.description)  # every tool carries guidance

                status = await session.call_tool("get_status", {})
                envelope = _field(status, "structuredContent", "structured_content")
                self.assertFalse(_field(status, "isError", "is_error"))
                self.assertEqual(envelope["tool"], "get_status")
                self.assertEqual(envelope["sats_per_maza"], 100000000)
                self.assertTrue(envelope["ok"] and envelope["simulated"])
                self.assertEqual(envelope["result"]["chain"]["height"], 5)
                text = status.content[0].text
                self.assertEqual(json.loads(text), envelope)  # the text IS the envelope

                amount = await session.call_tool("parse_amount", {"amount_maza": "12.5"})
                self.assertEqual(_field(amount, "structuredContent", "structured_content")["result"]["amount_sats"],
                         1250000000)

                first_wallet_address = (await session.call_tool("get_wallet_info", {}))
                first_wallet_address = _field(first_wallet_address, "structuredContent",
                                               "structured_content")["result"]["addresses"][0]["address"]
                uri = await session.call_tool("make_uri", {"address": first_wallet_address, "amount_maza": "3",
                                                           "label": "e2e"})
                self.assertTrue(_field(uri, "structuredContent", "structured_content")["ok"])
                self.assertTrue(_field(uri, "structuredContent", "structured_content")["result"]["round_trip_ok"])

                # the safety contract over the wire: a send without a key is a protocol error
                with self.assertRaises(Exception):
                    await session.call_tool("send", {"to_address": first_wallet_address, "amount_maza": "1"})

                # a refusal a wallet can act on: a coded tool error comes back as an isError RESULT
                missing = await session.call_tool("get_block", {"height_or_hash": 999999})
                self.assertTrue(_field(missing, "isError", "is_error"))
                self.assertEqual(_field(missing, "structuredContent", "structured_content")["error"]["code"],
                         "not_found")

                wallet = await session.call_tool("get_wallet_info", {})
                to = _field(wallet, "structuredContent", "structured_content")["result"]["addresses"][0]["address"]
                sent = await session.call_tool("send", {"to_address": to, "amount_maza": "2",
                                                        "idempotency_key": "sdk-e2e-0001"})
                sent_env = _field(sent, "structuredContent", "structured_content")
                self.assertFalse(_field(sent, "isError", "is_error"))
                txid = sent_env["result"]["txid"]
                self.assertEqual(len(txid), 64)
                replayed = await session.call_tool("send", {"to_address": to, "amount_maza": "2",
                                                            "idempotency_key": "sdk-e2e-0001"})
                replay_env = _field(replayed, "structuredContent", "structured_content")
                self.assertTrue(replay_env["ok"])
                self.assertTrue(replay_env["result"]["replayed"])
                self.assertEqual(replay_env["result"]["txid"], txid)

                # unknown tools are protocol errors, as the specification provides
                with self.assertRaises(Exception):
                    await session.call_tool("dumpprivkey", {})

                # a malformed amount is, too
                with self.assertRaises(Exception):
                    await session.call_tool("parse_amount", {"amount_maza": "1e3"})

                if hasattr(session, "ping"):  # the keepalive request, in SDKs that expose it
                    self.assertTrue(await session.ping())


if __name__ == "__main__":
    unittest.main(verbosity=2)
