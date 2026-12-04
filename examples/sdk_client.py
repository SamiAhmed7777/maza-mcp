"""Drive maza-mcp from Python - the same demo session, over either client.

Any MCP host does this for you; this file shows what a bespoke agent has to do.
Run:  python examples/sdk_client.py

Two clients, one session:

* the OFFICIAL MCP SDK (``pip install mcp``), when it is importable - three
  lines of plumbing around ``stdio_client`` + ``ClientSession``;
* the DOCUMENTED WIRE SHAPE, when it is not - newline-delimited JSON-RPC 2.0 on
  stdio, written out here with the standard library only. This is exactly what
  the SDK sends; nothing about the server needs the package.

The message at the top says which one ran. Set
``MAZA_MCP_EXAMPLE_FORCE_STDLIB=1`` to exercise the stdlib path even when the SDK
is installed. Either way the script exits 0 when the session completes.

The session demonstrates the guarded spend flow end to end in DEMO mode:
preview (reserves, returns a token) -> send (consumes the token) -> repeat
send with the same idempotency key (a replay, not a second payment).

This is a demonstration of the envelope and the guards, NOT a mainnet
verification: the demo chain's money is fake, every result says
`simulated: true`, and no real coin moves. It also sets no
MAZA_MCP_ALLOW_SEND - the demo chain spends without it because nothing here
is real. A server that spends real coins is the other case: it needs
MAZA_MCP_ALLOW_TO, the list of addresses it may pay, and refuses every send
until that list names them (see examples/agent-host.cashier.json).
"""

import asyncio
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from maza_mcp import __version__  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"  # one this server speaks; it counteroffers otherwise


def _environment():
    """The server's environment: the demo chain, no price feed, no inherited MAZA_MCP_*."""
    kept = {key: value for key, value in os.environ.items() if not key.startswith("MAZA_MCP")}
    kept.update({"MAZA_MCP_MODE": "demo", "MAZA_MCP_PRICE": "0", "MAZA_MCP_CONFIRM_SEND": "1"})
    return kept


def _attr(model, snake, camel):
    """SDK versions disagree on field casing; read whichever exists."""
    return getattr(model, snake, None) or getattr(model, camel)


class StdlibClient:
    """The documented transport: one JSON-RPC 2.0 object per line on the server's stdin/stdout."""

    def __init__(self):
        self.process = None
        self._id = 0

    async def __aenter__(self):
        self.process = subprocess.Popen(
            [sys.executable, "-B", "-m", "maza_mcp", "serve"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=ROOT, env=_environment())
        answer = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "maza-mcp-example", "version": __version__}})
        self.name = answer["serverInfo"]["name"]
        # the lifecycle: a request before this notification is refused by design
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def _send(self, message):
        self.process.stdin.write((json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def _request(self, method, params):
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        line = self.process.stdout.readline()
        if not line:
            raise SystemExit("the server closed its stdout before answering %s" % method)
        answer = json.loads(line.decode("utf-8"))
        if "error" in answer:
            raise SystemExit("%s was refused: %s" % (method, answer["error"]["message"]))
        return answer["result"]

    async def call_tool(self, name, arguments):
        """The envelope, as the SDK's structuredContent carries it."""
        return self._request("tools/call", {"name": name, "arguments": arguments})["structuredContent"]

    async def __aexit__(self, *exc_info):
        try:
            self.process.stdin.close()
        finally:
            self.process.wait(timeout=10)


class OfficialSdkClient:
    """The same session through the official SDK's own client."""

    def __init__(self, ClientSession, StdioServerParameters, stdio_client):
        self.ClientSession, self.StdioServerParameters, self.stdio_client = (
            ClientSession, StdioServerParameters, stdio_client)

    async def __aenter__(self):
        params = self.StdioServerParameters(
            command=sys.executable, args=["-m", "maza_mcp", "serve"], env=_environment(), cwd=ROOT)
        self._stdio = self.stdio_client(params)
        read, write = await self._stdio.__aenter__()
        self._session_ctx = self.ClientSession(read, write)
        self.session = await self._session_ctx.__aenter__()
        info = await self.session.initialize()
        self.name = _attr(_attr(info, "server_info", "serverInfo"), "name", "name")
        return self

    async def call_tool(self, name, arguments):
        answer = await self.session.call_tool(name, arguments)
        return _attr(answer, "structuredContent", "structured_content")

    async def __aexit__(self, *exc_info):
        await self._session_ctx.__aexit__(*exc_info)
        await self._stdio.__aexit__(*exc_info)


def client():
    """The official SDK when it is installed, else the stdlib wire client (never an error)."""
    if not os.environ.get("MAZA_MCP_EXAMPLE_FORCE_STDLIB"):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            print("the official MCP SDK is not installed (pip install mcp); driving the server "
                  "with the documented newline-delimited JSON-RPC instead")
        else:
            print("driving the server with the official MCP SDK client")
            return OfficialSdkClient(ClientSession, StdioServerParameters, stdio_client)
    else:
        print("MAZA_MCP_EXAMPLE_FORCE_STDLIB is set; driving the server with the documented "
              "newline-delimited JSON-RPC")
    return StdlibClient()


async def main() -> int:
    async with client() as session:
        print("connected to", session.name)

        status = await session.call_tool("get_status", {})
        print("chain:", status["result"]["chain"]["chain"], "(simulated:", status["simulated"], ")")

        # the payee is the demo wallet's own address, read back over the wire:
        # this example carries no address of its own
        wallet = await session.call_tool("get_wallet_info", {})
        addresses = wallet["result"]["addresses"]
        payee = next((entry["address"] for entry in addresses if entry.get("label") == "alice"),
                     addresses[-1]["address"])

        preview = await session.call_tool("preview_send", {
            "to_address": payee,
            "amount_maza": "1.25",
            "idempotency_key": "example-0001"})
        result = preview["result"]
        print("preview allowed:", result["allowed"])

        sent = await session.call_tool("send", {
            "to_address": payee,
            "amount_maza": "1.25",
            "idempotency_key": "example-0001",
            "preview_token": result["preview_token"]})
        print("sent:", sent["result"]["txid"])

        # a retry after a timeout sends the SAME key and NO new token:
        # the reservation answers "replayed" with the original txid
        again = await session.call_tool("send", {
            "to_address": payee,
            "amount_maza": "1.25",
            "idempotency_key": "example-0001"})
        print("replay (same txid, no double spend):", again["result"]["replayed"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
