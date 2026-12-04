"""The protocol server on its own: one message in, one answer out, and the stdio loop.

What is expected below is JSON-RPC 2.0 and the transport contract server.py states in
its docstring (one response per request, with the request's id; none for a
notification; text and structured content on protocol versions that define it).
Figures are written from those, not read back from the module under test.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from maza_mcp import __version__
from maza_mcp import __main__ as cli
from maza_mcp.config import Config
from maza_mcp.server import (INTERNAL_ERROR, INVALID_PARAMS, INVALID_REQUEST, LATEST_PROTOCOL_VERSION,
                             METHOD_NOT_FOUND, OUTPUT_SCHEMA, PARSE_ERROR, SUPPORTED_VERSIONS, McpStdioServer)
from maza_mcp.tools import MazaTools

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from outcome_harness import value_of  # noqa: E402

SUPPORTED = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def demo_tools(**switches):
    fields = dict(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-server-"),
                  price_enabled=False, audit_enabled=False)
    fields.update(switches)
    return MazaTools(Config(**fields))


def opened(tools=None, version=LATEST_PROTOCOL_VERSION):
    """A server that has completed the handshake: initialize, then notifications/initialized."""
    server = McpStdioServer(tools if tools is not None else demo_tools())
    server.handle(rpc(0, "initialize", **initialize_params(version)))
    server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return server


def rpc(request_id, method, **params):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def initialize_params(version=LATEST_PROTOCOL_VERSION):
    """The three members an MCP initialize request requires; the schema refuses a request without them."""
    return {"protocolVersion": version, "capabilities": {},
            "clientInfo": {"name": "maza-mcp-tests", "version": "1.0"}}


def initialize_line(request_id, version=LATEST_PROTOCOL_VERSION):
    """The same request as one line of the stdio transport."""
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": "initialize",
                       "params": initialize_params(version)}).encode("utf-8")


class Exploding:
    """A tool set whose one tool fails: the server must say so and nothing more."""

    def definitions(self):
        return [{"name": "boom"}]

    def instructions(self):
        return ""

    def handle(self, name, arguments):
        raise RuntimeError("private detail: a path and a key")


class MessageTests(unittest.TestCase):
    def setUp(self):
        self.server = opened()

    def test_a_request_without_a_method_is_refused_and_keeps_its_id(self):
        answer = self.server.handle({"jsonrpc": "2.0", "id": 7})
        self.assertIsNotNone(answer, "a request without a method was dropped")
        self.assertEqual((answer["id"], answer["error"]["code"]), (7, INVALID_REQUEST))

    def test_an_answer_the_client_sends_is_ignored(self):
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "id": 1, "result": {}}))
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}))

    def test_a_message_that_is_not_an_object_is_refused(self):
        for message in ("hello", [1, 2], 42, None):
            answer = self.server.handle(message)
            self.assertEqual((answer["id"], answer["error"]["code"]), (None, INVALID_REQUEST))

    def test_a_notification_gets_no_answer_and_a_request_one_with_its_own_id(self):
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "ping"}))
        self.assertEqual(self.server.handle(rpc(41, "ping")), {"jsonrpc": "2.0", "id": 41, "result": {}})
        # an explicit null id is still a request: it is answered, with that id
        self.assertEqual(self.server.handle({"jsonrpc": "2.0", "id": None, "method": "ping"}),
                         {"jsonrpc": "2.0", "id": None, "result": {}})

    def test_params_that_are_not_an_object_are_refused(self):
        answer = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1]})
        self.assertEqual((answer["error"]["code"], answer["error"]["message"]), (INVALID_PARAMS, "params must be an object."))

    def test_an_explicit_null_params_is_refused_while_an_omitted_one_is_not(self):
        # JSON-RPC 2.0: params MAY be omitted, but when present it must be a structured value; this
        # server's contract is an object. An explicit null is a malformed member, not "no parameters":
        # folding it into {} let a malformed request (and a malformed tools/call) look valid.
        omitted = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(omitted["result"], {})
        fresh = McpStdioServer(demo_tools())  # a session that has negotiated nothing yet
        for method in ("ping", "initialize", "tools/call"):
            with self.subTest(method=method):
                answer = fresh.handle({"jsonrpc": "2.0", "id": 2, "method": method, "params": None})
                self.assertIn("error", answer, answer)
                self.assertEqual((answer["error"]["code"], answer["error"]["message"]),
                                 (INVALID_PARAMS, "params must be an object."))
        self.assertFalse(fresh.initialize_answered, "a refused initialize negotiated something")

    def test_a_notification_with_null_params_opens_nothing(self):
        server = McpStdioServer(demo_tools())
        server.handle(rpc(1, "initialize", **initialize_params("2025-06-18")))
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized",
                                         "params": None}))
        self.assertFalse(server.initialized)

    def test_the_protocol_version_is_the_client_s_when_known_otherwise_the_newest(self):
        self.assertEqual(SUPPORTED_VERSIONS, SUPPORTED)
        for version in SUPPORTED:
            answer = McpStdioServer(demo_tools()).handle(rpc(1, "initialize", **initialize_params(version)))
            self.assertEqual(answer["result"]["protocolVersion"], version)
        unknown = McpStdioServer(demo_tools()).handle(rpc(1, "initialize", **initialize_params("1999-01-01")))
        self.assertEqual(unknown["result"]["protocolVersion"], LATEST_PROTOCOL_VERSION)
        self.assertEqual(unknown["result"]["serverInfo"], {"name": "maza-mcp", "version": __version__, "title": "Maza MCP"})
        self.assertEqual(unknown["result"]["capabilities"], {"tools": {"listChanged": False}})

    def test_initialize_never_answers_a_version_this_server_does_not_implement(self):
        # The handshake answer must name a version the server actually speaks: a client that
        # reads it and then uses the features of that revision must not be lied to.
        # (A version that is not a non-empty string is INVALID_PARAMS: InitializeValidationTests.)
        self.assertNotIn("2026-07-28", SUPPORTED_VERSIONS)
        for asked in ("2026-07-28", "1999-01-01"):
            with self.subTest(asked=asked):
                answer = McpStdioServer(demo_tools()).handle(rpc(1, "initialize", **initialize_params(asked)))
                self.assertNotIn("error", answer, answer)
                self.assertIn(answer["result"]["protocolVersion"], SUPPORTED_VERSIONS)
                self.assertNotEqual(answer["result"]["protocolVersion"], "2026-07-28")

    def test_an_unknown_version_gets_a_counteroffer_the_client_can_choose_from(self):
        answer = McpStdioServer(demo_tools()).handle(rpc(1, "initialize", **initialize_params("2026-07-28")))
        self.assertNotIn("error", answer, answer)
        result = answer["result"]
        self.assertEqual(result["protocolVersion"], LATEST_PROTOCOL_VERSION)
        self.assertEqual(result.get("_meta", {}), {"maza-mcp/requestedProtocolVersion": "2026-07-28",
                                                   "maza-mcp/supportedProtocolVersions": list(SUPPORTED)})
        # and a client that takes the counteroffer gets a working session at that version
        server = McpStdioServer(demo_tools())
        server.handle(rpc(1, "initialize", **initialize_params("2026-07-28")))
        server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        listed = server.handle(rpc(2, "tools/list"))
        self.assertNotIn("error", listed, listed)
        self.assertEqual(len(listed["result"]["tools"]), 20)

    def test_the_tool_list_declares_its_output_schema_from_the_version_that_defines_it(self):
        before, since = "2025-03-26", "2025-06-18"
        older = opened(version=before)
        self.assertEqual([tool.get("outputSchema") for tool in older.handle(rpc(2, "tools/list"))["result"]["tools"]], [None] * 20)
        newer = opened(version=since)
        listed = newer.handle(rpc(2, "tools/list"))["result"]["tools"]
        self.assertEqual(len(listed), 20)
        self.assertTrue(all(tool["outputSchema"] == OUTPUT_SCHEMA for tool in listed))
        called = newer.handle(rpc(3, "tools/call", name="get_status", arguments={}))
        self.assertEqual(called["result"]["structuredContent"]["tool"], "get_status")
        older_call = older.handle(rpc(3, "tools/call", name="get_status", arguments={}))
        self.assertNotIn("structuredContent", older_call["result"])

    def test_a_call_answers_with_its_text_and_its_structured_content(self):
        result = self.server.handle(rpc(3, "tools/call", name="parse_amount", arguments={"amount_maza": "1.5"}))["result"]
        self.assertEqual(sorted(result), ["content", "isError", "structuredContent"])
        self.assertFalse(result["isError"])
        self.assertEqual(result["content"], [{"type": "text", "text": json.dumps(result["structuredContent"], separators=(",", ":"))}])
        self.assertEqual((result["structuredContent"]["ok"], result["structuredContent"]["simulated"],
                          result["structuredContent"]["result"]["amount_sats"]), (True, True, 150_000_000))

    def test_a_refused_call_is_a_result_and_a_malformed_one_a_protocol_error(self):
        missing = self.server.handle(rpc(4, "tools/call", name="get_block", arguments={"height_or_hash": 99}))
        self.assertNotIn("error", missing)                                 # a refusal is a result, not a protocol error
        self.assertTrue(missing["result"]["isError"])
        self.assertEqual(missing["result"]["structuredContent"]["error"]["code"], "not_found")
        malformed = self.server.handle(rpc(4, "tools/call", name="get_block", arguments={"height_or_hash": "abc"}))
        self.assertEqual((malformed["error"]["code"], malformed["error"]["data"]["tool"]), (INVALID_PARAMS, "get_block"))

    def test_an_unknown_tool_is_a_protocol_error_that_lists_what_exists(self):
        answer = self.server.handle(rpc(5, "tools/call", name="dumpprivkey"))
        self.assertEqual((answer["id"], answer["error"]["code"]), (5, INVALID_PARAMS))
        listed = answer["error"]["message"].split("exposes: ")[1].split(", ")
        self.assertEqual(len(listed), 20)
        self.assertIn("get_status", listed)
        self.assertEqual(answer["error"]["data"]["tool"], "dumpprivkey")
        for empty in ({"name": ""}, {"name": 5}, {}):
            self.assertEqual(self.server.handle(rpc(5, "tools/call", **empty))["error"]["code"], INVALID_PARAMS)
        self.assertEqual(self.server.handle(rpc(5, "tools/call", name="get_status", arguments=[1]))["error"]["code"],
                         INVALID_PARAMS)

    def test_a_crash_inside_a_tool_is_an_internal_error_that_tells_no_more(self):
        answer = opened(Exploding()).handle(rpc(9, "tools/call", name="boom", arguments={}))
        self.assertEqual((answer["error"]["code"], answer["error"]["message"]),
                         (INTERNAL_ERROR, "tools/call failed (RuntimeError)."))
        self.assertNotIn("private detail", json.dumps(answer))

    def test_the_methods_a_client_polls_answer_and_an_unknown_method_is_named(self):
        self.assertEqual(self.server.handle(rpc(1, "resources/list"))["result"], {"resources": []})
        self.assertEqual(self.server.handle(rpc(1, "resources/templates/list"))["result"], {"resourceTemplates": []})
        self.assertEqual(self.server.handle(rpc(1, "prompts/list"))["result"], {"prompts": []})
        self.assertEqual(self.server.handle(rpc(1, "logging/setLevel", level="debug"))["result"], {})
        answer = self.server.handle(rpc(1, "no/such"))
        self.assertEqual((answer["error"]["code"], answer["error"]["message"]), (METHOD_NOT_FOUND, "Unknown method: 'no/such'"))
        # the 2026-07-28 stateless discovery call is NOT offered: this server implements the
        # initialize-based lifecycle up to 2025-11-25 and says so rather than half-answering.
        discover = self.server.handle(rpc(2, "server/discover"))
        self.assertEqual((discover["error"]["code"], discover["error"]["message"]),
                         (METHOD_NOT_FOUND, "Unknown method: 'server/discover'"))


class Spy:
    """A tool set that records every call: a refusal must arrive before any tool is reached."""

    def __init__(self):
        self.calls = []

    def definitions(self):
        return [{"name": "send"}]

    def instructions(self):
        return ""

    def handle(self, name, arguments):
        self.calls.append((name, arguments))
        return {"ok": True, "tool": name}


class LifecycleTests(unittest.TestCase):
    """initialize, then notifications/initialized, then requests - in that order."""

    def test_a_request_before_initialize_is_refused_and_noted(self):
        notes = []
        server = McpStdioServer(demo_tools(), log=notes.append)
        answer = server.handle(rpc(1, "tools/list"))
        self.assertEqual(answer.get("error", {}).get("code"), INVALID_REQUEST)
        self.assertIn("before the session was initialized", answer["error"]["message"])
        self.assertEqual(notes, ["maza-mcp: tools/list before initialize"])

    def test_no_tool_runs_before_the_lifecycle_allows_it(self):
        spy = Spy()
        server = McpStdioServer(spy)
        for method, params in (("tools/call", {"name": "send", "arguments": {"to_address": "x", "amount_maza": "1"}}),
                               ("tools/call", {"name": "send", "arguments": {"to_address": "x", "amount_maza": "1e9"}}),
                               ("tools/list", {})):
            with self.subTest(method=method):
                answer = server.handle(rpc(1, method, **params))
                self.assertEqual(answer.get("error", {}).get("code"), INVALID_REQUEST, answer)
        self.assertEqual(spy.calls, [])  # nothing that can spend money was reached

    def test_a_request_between_initialize_and_initialized_is_refused(self):
        server = McpStdioServer(demo_tools())
        self.assertIn("result", server.handle(rpc(1, "initialize", **initialize_params("2025-06-18"))))
        answer = server.handle(rpc(2, "tools/call", name="get_status", arguments={}))
        self.assertEqual(answer.get("error", {}).get("code"), INVALID_REQUEST)
        self.assertIn("notifications/initialized", answer["error"]["message"])
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertIn("result", server.handle(rpc(3, "tools/call", name="get_status", arguments={})))

    def test_a_second_initialize_is_refused_and_the_first_negotiation_stands(self):
        server = McpStdioServer(demo_tools())
        server.handle(rpc(1, "initialize", **initialize_params("2025-06-18")))
        second = server.handle(rpc(2, "initialize", **initialize_params("2025-03-26")))
        self.assertEqual(second.get("error", {}).get("code"), INVALID_REQUEST)
        self.assertEqual(server.protocol_version, "2025-06-18")

    def test_ping_is_allowed_before_initialize(self):
        # the specification lets a client ping before the handshake; nothing else
        server = McpStdioServer(demo_tools())
        self.assertEqual(server.handle(rpc(1, "ping")), {"jsonrpc": "2.0", "id": 1, "result": {}})

    def test_initialized_before_initialize_does_not_open_the_session(self):
        server = McpStdioServer(demo_tools())
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(server.handle(rpc(1, "tools/list")).get("error", {}).get("code"), INVALID_REQUEST)

    def test_a_notification_whose_params_are_not_an_object_is_not_processed(self):
        # A notification has no answer, so its params used to go unchecked: notifications/initialized
        # carrying [1] opened the session. It is validated like any other message now.
        notes = []
        server = McpStdioServer(demo_tools(), log=notes.append)
        server.handle(rpc(1, "initialize", **initialize_params("2025-06-18")))
        for params in ([1], "initialized", 5, [{"name": "x"}], True):
            with self.subTest(params=params):
                notes.clear()
                self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized",
                                                 "params": params}))
                self.assertIs(server.initialized, False)  # the session did not open
                self.assertTrue(any("params must be an object" in note for note in notes), notes)
                answer = server.handle(rpc(2, "tools/list"))
                self.assertEqual((answer.get("error") or {}).get("code"), INVALID_REQUEST, answer)

    def test_a_notification_with_object_params_is_processed_as_before(self):
        server = McpStdioServer(demo_tools(), log=lambda line: None)
        server.handle(rpc(1, "initialize", **initialize_params("2025-06-18")))
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}))
        self.assertIs(server.initialized, True)
        self.assertIn("result", server.handle(rpc(2, "tools/list")))
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                         "params": {"requestId": 2, "reason": "done"}}))

    def test_a_notification_with_non_object_params_opens_nothing_over_the_wire(self):
        lines = [
            initialize_line(1, "2025-06-18"),
            b'{"jsonrpc":"2.0","method":"notifications/initialized","params":[1]}',
            b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}',
            b'{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}',
            b'{"jsonrpc":"2.0","id":3,"method":"tools/list"}',
        ]
        stdout = io.BytesIO()
        code = value_of(lambda: McpStdioServer(demo_tools()).serve(
            stdin=io.BytesIO(b"\n".join(lines) + b"\n"), stdout=stdout), "the stdio loop")
        answers = [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([answer["id"] for answer in answers], [1, 2, 3], answers)  # notifications answer nothing
        self.assertEqual([(answer.get("error") or {}).get("code") for answer in answers],
                         [None, INVALID_REQUEST, None])
        self.assertIn("get_status", [tool["name"] for tool in answers[2]["result"]["tools"]])


class InitializeValidationTests(unittest.TestCase):
    """``initialize`` is checked against the MCP request schema before anything is negotiated.

    The supported request carries three required members: ``protocolVersion`` (a string),
    ``capabilities`` (an object) and ``clientInfo`` (an object with a string ``name`` and
    ``version``). A request missing one, or carrying one of the wrong type, is INVALID_PARAMS
    and the lifecycle does not move: no version is negotiated and a later, complete
    ``initialize`` is still the first one this session sees.
    """

    COMPLETE = {"protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "probe", "version": "1.0"}}

    def ask(self, params, server=None):
        server = server or McpStdioServer(demo_tools())
        answer = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params})
        return server, answer

    def test_a_missing_required_field_is_invalid_params_and_negotiates_nothing(self):
        for missing in ("protocolVersion", "capabilities", "clientInfo"):
            with self.subTest(missing=missing):
                params = {key: value for key, value in self.COMPLETE.items() if key != missing}
                server, answer = self.ask(params)
                error = answer.get("error") or {}
                self.assertEqual((answer.get("id"), error.get("code")), (1, INVALID_PARAMS), answer)
                self.assertIn(missing, error.get("message", ""))
                # the lifecycle is exactly where it was
                self.assertIs(server.initialize_answered, False)
                self.assertIs(server.initialized, False)
                self.assertEqual(server.protocol_version, LATEST_PROTOCOL_VERSION)
                # and a complete request still arrives as the first one
                complete = server.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize",
                                          "params": dict(self.COMPLETE)})
                self.assertEqual(complete.get("result", {}).get("protocolVersion"), "2025-06-18", complete)

    def test_an_empty_initialize_is_refused_and_names_every_missing_field(self):
        server, answer = self.ask({})
        self.assertEqual((answer.get("error") or {}).get("code"), INVALID_PARAMS, answer)
        message = answer["error"]["message"]
        for name in ("protocolVersion", "capabilities", "clientInfo"):
            self.assertIn(name, message)
        self.assertIs(server.initialize_answered, False)
        # and one that carries no params at all is the same refusal
        bare = server.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize"})
        self.assertEqual((bare.get("error") or {}).get("code"), INVALID_PARAMS, bare)
        self.assertIs(server.initialize_answered, False)

    def test_a_malformed_field_is_invalid_params_and_negotiates_nothing(self):
        for field, value in (("protocolVersion", 7), ("protocolVersion", None), ("protocolVersion", ["2025-06-18"]),
                             ("protocolVersion", ""), ("capabilities", "tools"), ("capabilities", []),
                             ("capabilities", None), ("clientInfo", "probe"),
                             ("clientInfo", {"name": "probe"}), ("clientInfo", {"name": 5, "version": "1"}),
                             ("clientInfo", {"name": "probe", "version": 1})):
            with self.subTest(field=field, value=value):
                server, answer = self.ask(dict(self.COMPLETE, **{field: value}))
                error = answer.get("error") or {}
                self.assertEqual((answer.get("id"), error.get("code")), (1, INVALID_PARAMS), answer)
                self.assertIn(field, error.get("message", ""))
                self.assertIs(server.initialize_answered, False)
                self.assertEqual(server.protocol_version, LATEST_PROTOCOL_VERSION)

    def test_an_incomplete_initialize_over_the_wire_does_not_open_the_session(self):
        stdout = io.BytesIO()
        lines = [
            b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}',
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}',
            b'{"jsonrpc":"2.0","id":3,"method":"initialize","params":{"protocolVersion":"2025-06-18",'
            b'"capabilities":{},"clientInfo":{"name":"probe","version":"1.0"}}}',
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            b'{"jsonrpc":"2.0","id":4,"method":"tools/list"}',
        ]
        code = value_of(lambda: McpStdioServer(demo_tools()).serve(
            stdin=io.BytesIO(b"\n".join(lines) + b"\n"), stdout=stdout), "the stdio loop")
        answers = [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([answer["id"] for answer in answers], [1, 2, 3, 4], answers)
        self.assertEqual([(answer.get("error") or {}).get("code") for answer in answers],
                         [INVALID_PARAMS, INVALID_REQUEST, None, None])
        self.assertIn("notifications/initialized", answers[1]["error"]["message"])  # still uninitialized
        self.assertEqual(answers[2]["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("get_status", [tool["name"] for tool in answers[3]["result"]["tools"]])


class EnvelopeTests(unittest.TestCase):
    """A message that is not a well-formed JSON-RPC 2.0 envelope is refused, with a code."""

    def setUp(self):
        self.server = opened()

    def test_a_method_that_is_not_a_string_is_refused_and_keeps_its_id(self):
        for method in (5, None, ["tools/list"], {"name": "x"}, True):
            with self.subTest(method=method):
                answer = self.server.handle({"jsonrpc": "2.0", "id": 3, "method": method})
                self.assertEqual((answer.get("id"), answer.get("error", {}).get("code")), (3, INVALID_REQUEST))

    def test_a_message_without_the_jsonrpc_marker_is_refused(self):
        answer = self.server.handle({"id": 4, "method": "ping"})
        self.assertEqual((answer.get("id"), answer.get("error", {}).get("code")), (4, INVALID_REQUEST))
        self.assertIn('"jsonrpc" must be "2.0"', answer["error"]["message"])
        self.assertEqual(self.server.handle({"jsonrpc": "1.0", "id": 5, "method": "ping"}).get("error", {}).get("code"),
                         INVALID_REQUEST)

    def test_an_id_that_is_not_a_string_a_number_or_null_is_refused(self):
        for bad_id in ({"x": 1}, [1], True):
            with self.subTest(id=bad_id):
                answer = self.server.handle({"jsonrpc": "2.0", "id": bad_id, "method": "ping"})
                self.assertEqual((answer.get("id"), answer.get("error", {}).get("code")), (None, INVALID_REQUEST))

    def test_params_that_are_not_an_object_are_refused_before_any_tool(self):
        spy = Spy()
        server = opened(spy)
        answer = server.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": [{"name": "send"}]})
        self.assertEqual((answer.get("id"), answer.get("error", {}).get("code")), (6, INVALID_PARAMS))
        self.assertEqual(spy.calls, [])


class StdioLoopTests(unittest.TestCase):
    def run_lines(self, lines, server=None):
        stdout = io.BytesIO()
        code = (server or McpStdioServer(demo_tools())).serve(stdin=io.BytesIO(b"\n".join(lines) + b"\n"), stdout=stdout)
        return code, [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]

    def test_the_loop_answers_each_line_skips_blank_lines_and_reports_what_it_cannot_read(self):
        lines = [
            b"",
            initialize_line(1, "2025-06-18"),
            b"not json",
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            b'[{"jsonrpc":"2.0","id":2,"method":"ping"},{"jsonrpc":"2.0","id":3,"method":"ping"}]',
            b"[]",
            b'{"jsonrpc":"2.0","id":4}',
        ]
        code, answers = self.run_lines(lines)
        self.assertEqual(code, 0)
        self.assertNotIn(None, answers, answers)  # nothing is written for a notification: no answer is null
        self.assertEqual([answer["id"] for answer in answers], [1, None, None, None, 4])
        self.assertEqual([answer.get("error", {}).get("code") for answer in answers],
                         [None, PARSE_ERROR, INVALID_REQUEST, INVALID_REQUEST, INVALID_REQUEST])
        self.assertTrue(answers[1]["error"]["message"].startswith("Parse error: "))
        # 2025-06-18 is a revision without JSON-RPC batching: one error object, not an array
        self.assertEqual(answers[2]["error"]["message"], "Batching is not supported by protocol version 2025-06-18.")
        self.assertEqual(answers[3]["error"]["message"], "Empty batch.")
        self.assertEqual(answers[4]["error"]["message"], "Not a JSON-RPC request: no method.")
        self.assertTrue(all(answer["jsonrpc"] == "2.0" for answer in answers))

    def test_a_batch_is_one_json_rpc_array_on_a_revision_that_supports_it(self):
        lines = [
            initialize_line(1, "2025-03-26"),
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            b'[{"jsonrpc":"2.0","id":2,"method":"ping"},{"jsonrpc":"2.0","method":"notifications/cancelled"},'
            b'{"jsonrpc":"2.0","id":3,"method":"tools/list"}]',
            b'[{"jsonrpc":"2.0","method":"notifications/cancelled"}]',
        ]
        code, answers = self.run_lines(lines)
        self.assertEqual(code, 0)
        self.assertEqual(len(answers), 2, answers)      # the all-notification batch answers nothing at all
        self.assertIsInstance(answers[1], list)          # ONE array, not one line per item
        self.assertEqual([answer["id"] for answer in answers[1]], [2, 3])
        listed = answers[1][1]["result"]["tools"]
        self.assertIn("get_status", [tool["name"] for tool in listed])
        self.assertEqual([tool.get("outputSchema") for tool in listed], [None] * len(listed))  # 2025-03-26 has none


class NonFiniteNumberTests(unittest.TestCase):
    """A JSON constant JSON itself does not have (``NaN``, ``Infinity``, ``-Infinity``).

    Python's ``json.loads`` accepts them, and the response writer refuses them
    (``allow_nan=False``). An id carrying one therefore used to reach the writer and raise
    there - outside the loop's error boundary - so ONE line from a client ended the
    session. Each case below drives the whole loop (``serve``) and then asks a further,
    ordinary question, which proves the server is still alive to answer it.
    """

    def serve_lines(self, lines, server=None):
        stdout = io.BytesIO()
        code = value_of(lambda: (server or McpStdioServer(demo_tools())).serve(
            stdin=io.BytesIO(b"\n".join(lines) + b"\n"), stdout=stdout), "the stdio loop")
        return code, [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]

    def test_a_non_finite_id_is_refused_and_the_server_answers_the_next_request(self):
        for line in (b'{"jsonrpc":"2.0","id":NaN,"method":"ping"}',
                     b'{"jsonrpc":"2.0","id":Infinity,"method":"ping"}',
                     b'{"jsonrpc":"2.0","id":-Infinity,"method":"ping"}'):
            with self.subTest(line=line):
                code, answers = self.serve_lines([line, b'{"jsonrpc":"2.0","id":2,"method":"ping"}'])
                self.assertEqual(code, 0)
                self.assertEqual(len(answers), 2, answers)  # one answer each: nothing was dropped
                error = answers[0].get("error") or {}
                self.assertEqual((answers[0].get("id"), error.get("code")), (None, PARSE_ERROR), answers[0])
                self.assertEqual(answers[1], {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_a_non_finite_number_anywhere_in_a_message_is_refused_and_the_server_survives(self):
        for line in (b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":NaN}}',
                     b'{"jsonrpc":"2.0","method":"notifications/initialized","params":{"x":Infinity}}',
                     b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_block",'
                     b'"arguments":{"height_or_hash":-Infinity}}}'):
            with self.subTest(line=line):
                code, answers = self.serve_lines([line, b'{"jsonrpc":"2.0","id":2,"method":"ping"}'])
                self.assertEqual(code, 0)
                self.assertEqual(len(answers), 2, answers)
                error = answers[0].get("error") or {}
                self.assertEqual((answers[0].get("id"), error.get("code")), (None, PARSE_ERROR), answers[0])
                self.assertEqual(answers[1], {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_a_non_finite_id_never_reaches_a_response_even_when_handle_is_called_directly(self):
        # the loop is not the only caller of handle(): a transport may hand it a dict already built
        server = opened()
        for bad_id in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(id=bad_id):
                answer = server.handle({"jsonrpc": "2.0", "id": bad_id, "method": "ping"})
                error = answer.get("error") or {}
                self.assertEqual((answer.get("id"), error.get("code")), (None, INVALID_REQUEST), answer)
                json.dumps(answer, allow_nan=False)  # and it can be written out

    def test_a_response_json_cannot_carry_is_an_internal_error_not_a_dead_session(self):
        # last line of defence: whatever a future path puts in a response, the writer does not raise
        stdout = io.BytesIO()
        server = McpStdioServer(demo_tools())
        value_of(lambda: server._write(stdout, {"jsonrpc": "2.0", "id": 1, "result": {"x": float("nan")}}),
                 "the response writer")
        written = json.loads(stdout.getvalue().decode("utf-8"))
        self.assertEqual((written["id"], written["error"]["code"]), (None, INTERNAL_ERROR), written)


class CommandLineTests(unittest.TestCase):
    def run_cli(self, arguments, environment):
        """Run the command line in this process; ``environment`` replaces every MAZA_MCP_* variable."""
        kept = {key: value for key, value in os.environ.items() if not key.startswith("MAZA_MCP_")}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, dict(kept, **environment), clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(arguments)
        return code, out.getvalue(), err.getvalue()

    def demo(self):
        return {"MAZA_MCP_MODE": "demo", "MAZA_MCP_STATE_DIR": tempfile.mkdtemp(prefix="maza-mcp-cli-")}

    def test_no_command_means_serve_and_version_prints_the_name(self):
        self.assertEqual(cli.build_parser().parse_args([]).command, "serve")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stopped:
            cli.main(["--version"])
        self.assertEqual((stopped.exception.code, out.getvalue()), (0, "maza-mcp %s\n" % __version__))

    def test_check_without_configuration_exits_two_and_says_why(self):
        code, out, err = self.run_cli(["check"], {})
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("maza-mcp: configuration error: "))

    def test_list_and_call_work_on_the_toy_chain(self):
        code, out, err = self.run_cli(["list", "--names"], self.demo())
        self.assertEqual((code, err), (0, ""))
        names = out.split()
        self.assertEqual(len(names), 20)
        self.assertIn("get_status", names)
        self.assertIn("preview_send", names)
        code, out, err = self.run_cli(["call", "get_block", "--arg", "height_or_hash=2"], self.demo())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["result"]["height"], 2)            # 2 arrives as a JSON number
        code, out, err = self.run_cli(["call", "get_block", "--arg", "height_or_hash=abc"], self.demo())
        self.assertEqual(code, 1)                                           # ok=false leaves with 1
        self.assertEqual(json.loads(out)["error"]["code"], "invalid_argument")

    def test_a_malformed_call_argument_exits_two_before_any_tool_runs(self):
        code, out, err = self.run_cli(["call", "get_status", "--json", "{"], self.demo())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--json is not valid JSON", err)
        code, out, err = self.run_cli(["call", "get_status", "--json", "[1]"], self.demo())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--json must be a JSON object", err)
        code, out, err = self.run_cli(["call", "get_status", "--arg", "name"], self.demo())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--arg expects name=value", err)

    def test_a_malformed_cap_exits_two_whatever_the_switches_say(self):
        # the caps are the two values an operator is most likely to mistype before mainnet
        for variable in ("MAZA_MCP_MAX_SEND_MAZA", "MAZA_MCP_MAX_DAILY_MAZA"):
            for switched in ({}, {"MAZA_MCP_ALLOW_SEND": "1"}):
                code, out, err = self.run_cli(["check"], dict(self.demo(), **dict({variable: "abc"}, **switched)))
                self.assertEqual((code, out), (2, ""), (variable, switched))
                self.assertTrue(err.startswith("maza-mcp: configuration error: %s must be" % variable), err)

    def test_check_fails_while_the_ledger_cannot_be_read(self):
        # The ledger's path is a directory, so the ledger ALONE cannot be read: there is no limits
        # file and the directory takes writes. (A state dir that is itself a file also makes the
        # limits file unreadable, and that alone makes `check` exit 1.)
        capped = {"MAZA_MCP_ALLOW_SEND": "1", "MAZA_MCP_MAX_SEND_MAZA": "0.1", "MAZA_MCP_MAX_DAILY_MAZA": "0.1"}
        state = tempfile.mkdtemp(prefix="maza-mcp-cli-")
        os.mkdir(os.path.join(state, "state.json"))
        code, out, err = self.run_cli(["check", "--quiet"], dict(self.demo(), MAZA_MCP_STATE_DIR=state, **capped))
        self.assertEqual(code, 1)                                            # sends are refused: not OK
        self.assertTrue(out.startswith("DEGRADED mode=demo "), out)
        self.assertIn("error=ledger_unreadable", out)
        self.assertIn("warning: The spend ledger is unreadable: sends are refused until the state file is fixed "
                      "or moved aside and the server is restarted.", err)
        code, out, err = self.run_cli(["check"], dict(self.demo(), MAZA_MCP_STATE_DIR=state, **capped))
        self.assertEqual(code, 1)
        shown = json.loads(out)["result"]["limits"]
        self.assertEqual((shown["ledger"]["load_error"], shown["limits_error"]),
                         ("unreadable (IsADirectoryError)", None))  # the ledger, and nothing else
        code, out, err = self.run_cli(["check", "--quiet"], dict(self.demo(), **capped))
        self.assertEqual((code, out.split()[0]), (0, "OK"))                   # a capped server with a readable ledger

    def test_selftest_passes_and_names_the_version(self):
        code, out, err = self.run_cli(["selftest"], {})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "maza-mcp selftest: all checks passed (%s, Python %d.%d)\n"
                         % (__version__, sys.version_info[0], sys.version_info[1]))

    def test_an_unexpected_failure_exits_three_without_a_traceback_unless_debug_is_set(self):
        with mock.patch.object(cli, "_tools", side_effect=RuntimeError("boom detail")):
            code, out, err = value_of(lambda: self.run_cli(["list"], self.demo()), "the command line")
            self.assertEqual((code, out, err), (3, "", "maza-mcp: unexpected failure (RuntimeError): boom detail\n"))
            with self.assertRaises(RuntimeError):
                self.run_cli(["list"], dict(self.demo(), MAZA_MCP_DEBUG="1"))


class MalformedRequestTests(unittest.TestCase):
    def test_a_message_with_neither_a_method_nor_an_id_is_an_invalid_request(self):
        server = opened()
        answer = server.handle({"jsonrpc": "2.0"})
        self.assertIsNotNone(answer, "a malformed request was dropped without an answer")
        self.assertEqual((answer["id"], answer["error"]["code"]), (None, INVALID_REQUEST))


if __name__ == "__main__":
    unittest.main()
