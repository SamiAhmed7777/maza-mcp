"""The stdio loop as the command line runs it, in this process.

``serve_stdio`` reads bytes from stdin until it closes and writes one JSON
object per line to stdout; every diagnostic goes to the sink it is given.
Here stdin and stdout are replaced by pipes the test holds, so nothing a test
feeds in reaches a terminal. (tests/test_server.py covers one message at a
time through ``handle``, and ``serve`` with the streams passed to it
explicitly; this module is the one-liner the CLI calls, and the version
check behind ``structuredContent``.)
"""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from tool_harness import make_tools  # noqa: E402
from maza_mcp.server import (INVALID_REQUEST, LATEST_PROTOCOL_VERSION, METHOD_NOT_FOUND, OUTPUT_SCHEMA,  # noqa: E402
                             PARSE_ERROR, SUPPORTED_VERSIONS, _supports_structured, serve_stdio)


class Pipe:
    """What the loop sees of a process's stdin or stdout: bytes behind a buffer."""

    def __init__(self, incoming=b""):
        self.buffer = io.BytesIO(incoming)


def rpc(request_id, method, **params):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params:
        message["params"] = params
    return json.dumps(message).encode("utf-8")


def initialize_params(version=LATEST_PROTOCOL_VERSION):
    """The three members an MCP initialize request requires; the schema refuses a request without them."""
    return {"protocolVersion": version, "capabilities": {},
            "clientInfo": {"name": "maza-mcp-tests", "version": "1.0"}}


class StructuredVersionTests(unittest.TestCase):
    def test_a_version_this_server_does_not_know_asks_for_no_structured_answers(self):
        for version in ("1999-01-01", "", "2025-03-26", "2026-07-28"):
            with self.subTest(version=version):
                self.assertIs(_supports_structured(version), False)
        for version in ("2025-06-18", LATEST_PROTOCOL_VERSION):
            with self.subTest(version=version):
                self.assertIs(_supports_structured(version), True)


class ServeStdioTests(unittest.TestCase):
    def run_loop(self, incoming):
        """(exit code, bytes written to stdout, what the log sink was told, what reached stderr)."""
        out, notes, stderr = Pipe(), [], io.StringIO()
        with mock.patch.object(sys, "stdin", Pipe(incoming)), mock.patch.object(sys, "stdout", out), \
                contextlib.redirect_stderr(stderr):
            code = serve_stdio(make_tools(), log=notes.append)
        return code, out.buffer.getvalue(), notes, stderr.getvalue()

    def test_serve_stdio_answers_each_request_once_and_stops_when_stdin_closes(self):
        incoming = b"\n".join([
            rpc(1, "initialize", **initialize_params("2025-06-18")),
            b"",  # a blank line is not a message
            b"not json",
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            rpc(2, "tools/list"),
            b"[]",
            rpc(3, "ping"),  # no newline after it: the end of input still answers it
        ])
        code, written, notes, stderr = self.run_loop(incoming)
        self.assertEqual(code, 0)
        answers = [json.loads(line) for line in written.splitlines()]
        self.assertTrue(all(answer["jsonrpc"] == "2.0" for answer in answers))
        self.assertEqual([answer["id"] for answer in answers], [1, None, 2, None, 3])
        self.assertEqual([answer.get("error", {}).get("code") for answer in answers],
                         [None, PARSE_ERROR, None, INVALID_REQUEST, None])
        self.assertEqual(answers[0]["result"]["protocolVersion"], "2025-06-18")
        listed = answers[2]["result"]["tools"]
        self.assertIn("get_status", [tool["name"] for tool in listed])
        for tool in listed:  # 2025-06-18 is the first version that defines structuredContent
            self.assertEqual(tool["outputSchema"], OUTPUT_SCHEMA)
        self.assertEqual(answers[3]["error"]["message"], "Empty batch.")
        self.assertEqual(answers[4]["result"], {})
        self.assertEqual(notes, ["maza-mcp: notification notifications/initialized"])
        self.assertEqual(stderr, "")

    def test_a_batch_is_refused_on_a_revision_that_does_not_support_it(self):
        batch = json.dumps([{"jsonrpc": "2.0", "id": 4, "method": "ping"},
                            {"jsonrpc": "2.0", "method": "notifications/cancelled"},
                            4]).encode("utf-8")
        code, written, notes, _stderr = self.run_loop(batch + b"\n")
        answers = [json.loads(line) for line in written.splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual(len(answers), 1, answers)          # ONE error object, not an array
        self.assertIsInstance(answers[0], dict)
        self.assertEqual((answers[0]["id"], answers[0]["error"]["code"]), (None, INVALID_REQUEST))
        self.assertEqual(answers[0]["error"]["message"],
                         "Batching is not supported by protocol version %s." % LATEST_PROTOCOL_VERSION)
        self.assertEqual(notes, [])                         # nothing inside it was dispatched

    def test_a_batch_is_one_array_on_a_revision_that_supports_it(self):
        incoming = b"\n".join([
            rpc(1, "initialize", **initialize_params("2025-03-26")),
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            json.dumps([{"jsonrpc": "2.0", "id": 4, "method": "ping"},
                        {"jsonrpc": "2.0", "method": "notifications/cancelled"},
                        4]).encode("utf-8"),
            b"[]",
        ])
        code, written, notes, _stderr = self.run_loop(incoming)
        answers = [json.loads(line) for line in written.splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual(len(answers), 3, answers)          # initialize, ONE array, the empty batch's error
        self.assertEqual(answers[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertIsInstance(answers[1], list)
        self.assertEqual([(item.get("id"), item.get("result"), item.get("error", {}).get("code")) for item in answers[1]],
                         [(4, {}, None), (None, None, INVALID_REQUEST)])
        self.assertEqual(answers[1][1]["error"]["message"], "Not a JSON-RPC object.")
        self.assertEqual(answers[2]["error"]["message"], "Empty batch.")
        self.assertEqual(notes, ["maza-mcp: notification notifications/initialized",
                                 "maza-mcp: notification notifications/cancelled"])


class SdkModernModeConformance(unittest.TestCase):
    """The exchange a current official SDK client performs in automatic/modern mode.

    No SDK package is installed and nothing touches the network: this drives
    ``serve_stdio`` through pipes exactly as ``mcp.client.stdio`` does, with the
    versions and the message order an SDK client sends - initialize carrying its
    OWN newest version, then ``notifications/initialized``, then requests - and
    checks that the server answers with a version both sides speak.
    """

    CLIENT_VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
    CLIENT_INFO = {"name": "sdk-conformance", "version": "2.0.0"}

    def session(self, lines):
        out = Pipe()
        with mock.patch.object(sys, "stdin", Pipe(b"\n".join(lines))), mock.patch.object(sys, "stdout", out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = serve_stdio(make_tools(), log=lambda line: None)
        return code, [json.loads(line) for line in out.buffer.getvalue().decode("utf-8").splitlines()]

    def initialize(self, version, request_id=1):
        return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": "initialize",
                           "params": {"protocolVersion": version, "capabilities": {},
                                      "clientInfo": self.CLIENT_INFO}}).encode("utf-8")

    def test_a_modern_sdk_client_negotiates_down_and_completes_a_session(self):
        code, answers = self.session([
            self.initialize(self.CLIENT_VERSIONS[0]),        # the SDK's newest: 2026-07-28
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            rpc(2, "tools/list"),
            rpc(3, "tools/call", name="get_status", arguments={}),
        ])
        self.assertEqual(code, 0)
        self.assertEqual([answer["id"] for answer in answers], [1, 2, 3])
        negotiated = answers[0]["result"]["protocolVersion"]
        self.assertIn(negotiated, self.CLIENT_VERSIONS)       # a version both sides know
        self.assertEqual(negotiated, LATEST_PROTOCOL_VERSION)  # the newest this server implements
        self.assertEqual(answers[0]["result"]["serverInfo"]["name"], "maza-mcp")
        self.assertIn("get_status", [tool["name"] for tool in answers[1]["result"]["tools"]])
        self.assertFalse(answers[2]["result"]["isError"])
        self.assertEqual(answers[2]["result"]["structuredContent"]["tool"], "get_status")

    def test_the_newest_version_the_server_offers_is_echoed_to_a_client_that_asks_for_it(self):
        code, answers = self.session([
            self.initialize(LATEST_PROTOCOL_VERSION),
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            rpc(2, "tools/list"),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(answers[0]["result"]["protocolVersion"], LATEST_PROTOCOL_VERSION)
        self.assertNotIn("_meta", answers[0]["result"])       # no counteroffer: the answer is the ask

    def test_an_unknown_version_gets_a_counteroffer_naming_every_version_it_implements(self):
        code, answers = self.session([self.initialize(self.CLIENT_VERSIONS[0])])
        self.assertEqual(code, 0)
        self.assertEqual(len(answers), 1, answers)
        self.assertNotIn("error", answers[0], answers[0])
        result = answers[0]["result"]
        self.assertEqual(result["protocolVersion"], LATEST_PROTOCOL_VERSION)
        meta = result.get("_meta", {})
        self.assertEqual(meta.get("maza-mcp/requestedProtocolVersion"), self.CLIENT_VERSIONS[0])
        self.assertEqual(meta.get("maza-mcp/supportedProtocolVersions"), list(SUPPORTED_VERSIONS))
        # the client takes the counteroffer and the session works at that version
        code, answers = self.session([
            self.initialize(self.CLIENT_VERSIONS[0]),
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            rpc(2, "tools/call", name="get_status", arguments={}),
        ])
        self.assertEqual(code, 0)
        self.assertNotIn("error", answers[1], answers[1])
        self.assertEqual(answers[1]["result"]["structuredContent"]["tool"], "get_status")

    def test_server_discover_is_not_offered_because_the_2026_lifecycle_is_not_implemented(self):
        # The stateless 2026-07-28 lifecycle (server/discover, per-request _meta, no initialize)
        # is not implemented here, so the server must not answer its discovery call.
        code, answers = self.session([
            self.initialize(LATEST_PROTOCOL_VERSION),
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            rpc(2, "server/discover"),
        ])
        self.assertEqual(code, 0)
        self.assertEqual((answers[1]["id"], answers[1]["error"]["code"]), (2, METHOD_NOT_FOUND))
        self.assertIn("server/discover", answers[1]["error"]["message"])

    def test_a_money_tool_before_the_handshake_is_refused_over_the_wire(self):
        code, answers = self.session([
            rpc(1, "tools/call", name="send", arguments={"to_address": "x", "amount_maza": "1"}),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(len(answers), 1, answers)
        self.assertEqual((answers[0]["id"], answers[0]["error"]["code"]), (1, INVALID_REQUEST))
        self.assertIn("before the session was initialized", answers[0]["error"]["message"])


if __name__ == "__main__":
    unittest.main()
