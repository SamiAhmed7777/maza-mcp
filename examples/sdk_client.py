"""Drive maza-mcp from Python with the official mcp SDK client.

Any MCP host does this for you; this file shows the two lines of plumbing
for a bespoke agent. Run:  python examples/sdk_client.py

The session demonstrates the guarded spend flow end to end in DEMO mode:
preview (reserves, returns a token) -> send (consumes the token) -> repeat
send with the same idempotency key (a replay, not a second payment).
"""

import asyncio
import os
import sys

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError as exc:  # the SDK is optional here; the server itself needs no package
    raise SystemExit("examples/sdk_client.py needs the official MCP SDK:  python -m pip install mcp") from exc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _attr(model, snake, camel):
    """SDK versions disagree on field casing; read whichever exists."""
    return getattr(model, snake, None) or getattr(model, camel)


async def main() -> int:
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "maza_mcp", "serve"],
        env={**{k: v for k, v in os.environ.items() if not k.startswith("MAZA_MCP")},
             "MAZA_MCP_MODE": "demo", "MAZA_MCP_PRICE": "0",
             "MAZA_MCP_CONFIRM_SEND": "1"}, cwd=ROOT)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            print("connected to", _attr(_attr(info, "server_info", "serverInfo"), "name", "name"))

            status = await session.call_tool("get_status", {})
            print("chain:", _attr(status, "structuredContent", "structured_content")["result"]["chain"])

            # the payee is the demo wallet's own address, read back over the wire:
            # this example carries no address of its own
            wallet = await session.call_tool("get_wallet_info", {})
            addresses = _attr(wallet, "structuredContent", "structured_content")["result"]["addresses"]
            payee = next((entry["address"] for entry in addresses if entry.get("label") == "alice"),
                         addresses[-1]["address"])

            preview = await session.call_tool("preview_send", {
                "to_address": payee,
                "amount_maza": "1.25",
                "idempotency_key": "example-0001"})
            result = _attr(preview, "structuredContent", "structured_content")["result"]
            print("preview allowed:", result["allowed"])

            sent = await session.call_tool("send", {
                "to_address": payee,
                "amount_maza": "1.25",
                "idempotency_key": "example-0001",
                "preview_token": result["preview_token"]})
            print("sent:", _attr(sent, "structuredContent", "structured_content")["result"]["txid"])

            # a retry after a timeout sends the SAME key and NO new token:
            # the reservation answers "replayed" with the original txid
            again = await session.call_tool("send", {
                "to_address": payee,
                "amount_maza": "1.25",
                "idempotency_key": "example-0001"})
            print("replay (same txid, no double spend):",
                  _attr(again, "structuredContent", "structured_content")["result"]["replayed"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
