"""The MCP stdio server - newline-delimited JSON-RPC 2.0, standard library only.

Why no SDK: the official Python SDK changed its whole server API between
1.x and 2.x (FastMCP became MCPServer), while the wire protocol's core -
``initialize`` / ``tools/list`` / ``tools/call`` over stdio - stayed put.
Speaking it directly keeps ``maza-mcp`` free of third-party packages on
every machine an agent runs on, and the end-to-end test drives this
server through the official SDK's own client to prove interoperability.

The contract kept here (modelcontextprotocol.io, Transports / Server):

* stdout carries ONLY protocol messages, one JSON object per line. Every
  diagnostic goes to stderr.
* A request (has ``id``) gets exactly one response with the same ``id``.
  A notification gets none.
* A message that is not a well-formed JSON-RPC 2.0 request - no method,
  a method that is not a string, a ``jsonrpc`` marker that is not
  ``"2.0"``, an ``id`` that is not a string/number/null, ``params`` that
  are present and not an object (an explicit ``null`` included) - is
  refused with a coded error BEFORE dispatch, so no tool (and nothing that
  can spend money) is reached. An ABSENT ``params`` member is the one form
  that means "no parameters" and is read as {}. A notification with
  ``params`` that are not an object gets no answer (a notification never
  does): it is dropped, and the drop is logged.
* JSON, and only JSON, is accepted: ``NaN`` and ``Infinity`` are tokens
  Python's ``json`` module takes and RFC 8259 does not have. They are
  refused at the parser (a PARSE_ERROR, like any other unreadable line),
  because a non-finite number in an answer cannot be written back
  (``allow_nan=False``) and one such line from a client must not end the
  session. The writer is guarded as well: an answer that cannot be encoded
  is replaced by a coded error, never an exception out of the loop.
* ``initialize`` negotiates the protocol version: the client's version
  when it is one this server knows, otherwise the newest it supports. An
  unknown version gets a counteroffer, and the answer names every version
  this server does implement so the client can choose one instead of
  guessing. The version answered is always one this server actually
  speaks - the list below is the whole of what it implements, and
  ``2026-07-28`` (a stateless lifecycle with ``server/discover`` and no
  ``initialize``) is deliberately NOT in it. The request is checked against
  the MCP schema before anything is negotiated: a missing or malformed
  ``protocolVersion``, ``capabilities`` or ``clientInfo`` is INVALID_PARAMS
  and leaves the lifecycle exactly where it was, so a complete request may
  still follow it.
* The lifecycle is enforced: ``initialize``, then
  ``notifications/initialized``, then requests. A request that arrives
  before its turn is refused with -32600 and reaches no tool; ``ping`` is
  the one request the specification allows at any point.
* Batching follows the negotiated revision. JSON-RPC batching was part of
  the protocol up to 2025-03-26 and removed in 2025-06-18: a batch is
  answered with ONE JSON-RPC response array on a revision that has it, and
  refused with a single error object on the revisions that do not.
* ``tools/call`` answers a successful call with the tool's result as text
  AND, on protocol versions that define it, as ``structuredContent``.
  A failed call is a RESULT with ``isError: true`` (the envelope's
  ``error.code`` says why). Unknown tools and malformed arguments are
  PROTOCOL errors (-32602), as the specification provides.
"""

import json
import math
import sys
import threading

from . import SERVER_NAME, __version__
from .schema import validate

SUPPORTED_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
LATEST_PROTOCOL_VERSION = SUPPORTED_VERSIONS[-1]
STRUCTURED_SINCE = "2025-06-18"  # the version that introduced structuredContent / outputSchema
BATCHING_VERSIONS = ("2024-11-05", "2025-03-26")  # JSON-RPC batching was removed in 2025-06-18

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

# The initialize request MCP defines, as far as this server is concerned: three required
# members, checked with the same validator the tool arguments go through. A request the
# schema refuses negotiates nothing (see ``_initialize``).
INITIALIZE_PARAMS_SCHEMA = {
    "type": "object",
    "properties": {
        "protocolVersion": {"type": "string", "minLength": 1},
        "capabilities": {"type": "object"},
        "clientInfo": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "version": {"type": "string", "minLength": 1},
                "title": {"type": "string"},
            },
            "required": ["name", "version"],
        },
    },
    "required": ["protocolVersion", "capabilities", "clientInfo"],
}

# Every tool answers with this shape: the facts under result, or a coded error.
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "tool": {"type": "string"},
        "simulated": {"type": "boolean"},
        "sats_per_maza": {"type": "integer"},
        "text": {"type": "string", "description": "The same answer in one readable line."},
        "result": {"type": "object", "description": "The tool's facts (present when ok is true)."},
        "error": {"type": "object", "description": "code, message and details (present when ok is false)."},
    },
    "required": ["ok", "tool"],
}


def _supports_structured(version):
    # By position in the supported list, not by comparing date strings: the
    # list is the one place the ordering is declared.
    try:
        return SUPPORTED_VERSIONS.index(version) >= SUPPORTED_VERSIONS.index(STRUCTURED_SINCE)
    except ValueError:
        return False


def _reject_constant(name):
    """``json.loads`` takes ``NaN``, ``Infinity`` and ``-Infinity``; RFC 8259 does not have them.

    They are refused while the line is read, so no message can carry one: a non-finite
    float in a response cannot be written back (``allow_nan=False``) and would end the
    session in the middle of the loop.
    """
    raise ValueError("%s is not a JSON value (RFC 8259 has no such constant)" % name)


def _echoable(request_id):
    """The id as it may be echoed back: a string, a number or null; anything else becomes null."""
    if request_id is None or isinstance(request_id, str):
        return request_id
    if isinstance(request_id, bool):
        return None  # JSON-RPC's "number" is not a boolean
    if isinstance(request_id, int):
        return request_id
    if isinstance(request_id, float):
        # NaN and Infinity are not numbers JSON can carry: echoing one kills the writer
        return request_id if math.isfinite(request_id) else None
    return None


class McpStdioServer:
    """Transport-independent message handling plus the stdio loop."""

    def __init__(self, tools, log=None):
        self.tools = tools
        self.log = log or (lambda line: None)  # stderr sink, never stdout
        self.protocol_version = LATEST_PROTOCOL_VERSION
        self.initialize_answered = False  # initialize has been negotiated
        self.initialized = False          # notifications/initialized has arrived: requests are allowed
        self._lock = threading.Lock()

    # -- one message ------------------------------------------------------
    def handle(self, message):
        """-> the response dict for a request, None for a notification."""
        if not isinstance(message, dict):
            return self._error(None, INVALID_REQUEST, "Not a JSON-RPC object.")
        method = message.get("method")
        if not isinstance(method, str) or not method:
            if "result" in message or "error" in message:
                return None  # a response to a request this server never makes: ignore
            # Anything else is not a request this server can answer, and JSON-RPC says an invalid
            # request is answered with an error whose id is null - including one that carries no id
            # at all, which is not a notification (a notification has a method).
            return self._error(_echoable(message["id"]) if "id" in message else None,
                               INVALID_REQUEST, "Not a JSON-RPC request: no method.")
        if message.get("jsonrpc") != "2.0":
            return self._error(_echoable(message.get("id")), INVALID_REQUEST,
                               'Not a JSON-RPC 2.0 message: "jsonrpc" must be "2.0".')
        request_id = message.get("id")
        if "id" in message and _echoable(request_id) is not request_id:
            return self._error(None, INVALID_REQUEST,
                               "Not a JSON-RPC request: id must be a string, a number or null.")
        params = message["params"] if "params" in message else {}
        if not isinstance(params, dict):
            # JSON-RPC 2.0: ``params`` MAY be omitted, but when it is present it must be a
            # structured value - this server's contract is an object. An explicit ``null`` is a
            # present member of the wrong type, not "no parameters": folding it into {} let a
            # malformed request (and a malformed tools/call) look valid and reach the dispatcher.
            if "id" not in message:
                # A notification has no answer to carry the refusal, so it is dropped and the
                # drop is logged: notifications/initialized with [1] must not open the session.
                self.log("maza-mcp: notification %s refused: params must be an object." % method)
                return None
            return self._error(request_id, INVALID_PARAMS, "params must be an object.")
        if "id" not in message:
            self._notification(method)
            return None
        try:
            result = self._dispatch(method, params)
        except _RpcError as exc:
            return self._error(request_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # never let a bug kill the session or leak a traceback
            return self._error(request_id, INTERNAL_ERROR, "%s failed (%s)." % (method, type(exc).__name__))
        if result is None:
            return self._error(request_id, METHOD_NOT_FOUND, "Unknown method: %r" % method)
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _dispatch(self, method, params):
        if method == "initialize":
            return self._initialize(params)
        if method == "ping":
            return {}  # the one request the specification allows before the handshake
        if not self.initialized:
            # the lifecycle is enforced, not assumed: nothing below here runs early
            stage = "initialize" if not self.initialize_answered else "notifications/initialized"
            self.log("maza-mcp: %s before %s" % (method, stage))
            raise _RpcError(INVALID_REQUEST,
                            "Request %r arrived before the session was initialized: send initialize, "
                            "then notifications/initialized, then requests." % method,
                            {"lifecycle": stage})
        if method == "tools/list":
            definitions = self.tools.definitions()
            if _supports_structured(self.protocol_version):
                for definition in definitions:  # declaring it makes structuredContent mandatory on success
                    definition["outputSchema"] = OUTPUT_SCHEMA
            return {"tools": definitions}
        if method == "tools/call":
            return self._call_tool(params)
        if method == "resources/list":
            return {"resources": []}
        if method == "resources/templates/list":
            return {"resourceTemplates": []}
        if method == "prompts/list":
            return {"prompts": []}
        if method == "logging/setLevel":
            return {}
        return None

    def _notification(self, method):
        if method == "notifications/initialized":
            if not self.initialize_answered:
                # nothing was negotiated: this does not open a session
                self.log("maza-mcp: notifications/initialized before initialize")
                return
            self.initialized = True
        # cancelled, progress, roots/list_changed: nothing to do for a tools-only server
        self.log("maza-mcp: notification %s" % method)

    def _initialize(self, params):
        if self.initialize_answered:
            raise _RpcError(INVALID_REQUEST, "initialize was already answered: this session is initialized.")
        _, errors = validate(params, INITIALIZE_PARAMS_SCHEMA, path="params")
        if errors:
            # Nothing is negotiated for a request the schema refuses: the session is still
            # waiting for its initialize, so the client may send a complete one instead.
            self.log("maza-mcp: initialize refused: %s" % "; ".join(errors[:5]))
            raise _RpcError(INVALID_PARAMS, "Invalid initialize request: %s" % "; ".join(errors[:5]),
                            {"errors": errors})
        requested = params.get("protocolVersion")
        known = requested in SUPPORTED_VERSIONS
        self.protocol_version = requested if known else LATEST_PROTOCOL_VERSION
        self.initialize_answered = True
        structured = _supports_structured(self.protocol_version)
        server_info = {"name": SERVER_NAME, "version": __version__}
        if structured:
            server_info["title"] = "Maza MCP"
        result = {
            "protocolVersion": self.protocol_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": server_info,
            "instructions": self.tools.instructions(),
        }
        if not known:
            # A counteroffer: the client asked for a revision this server does not implement, so
            # the answer names the newest one it does, and lists the rest so the client can choose.
            self.log("maza-mcp: client asked for protocol version %r; answering %s"
                     % (requested, self.protocol_version))
            result["_meta"] = {"maza-mcp/requestedProtocolVersion": requested,
                               "maza-mcp/supportedProtocolVersions": list(SUPPORTED_VERSIONS)}
        return result

    def _call_tool(self, params):
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise _RpcError(INVALID_PARAMS, "tools/call needs a tool name.")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise _RpcError(INVALID_PARAMS, "arguments must be a JSON object.")
        definitions = {definition["name"] for definition in self.tools.definitions()}
        if name not in definitions:
            raise _RpcError(INVALID_PARAMS, "Unknown tool: %r. This server exposes: %s"
                            % (name, ", ".join(sorted(definitions))), {"tool": name})
        envelope = self.tools.handle(name, arguments)
        if not envelope["ok"] and envelope["error"]["code"] == "invalid_argument":
            # malformed arguments are a protocol error by specification; policy refusals are results
            raise _RpcError(INVALID_PARAMS, envelope["error"]["message"],
                            dict(envelope["error"], tool=name))
        result = {"content": [{"type": "text", "text": json.dumps(envelope, separators=(",", ":"), allow_nan=False)}],
                  "isError": not envelope["ok"]}
        if _supports_structured(self.protocol_version):
            result["structuredContent"] = envelope
        return result

    @staticmethod
    def _error(request_id, code, message, data=None):
        error = {"code": code, "message": str(message)[:500]}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    # -- the stdio loop ------------------------------------------------------
    def serve(self, stdin=None, stdout=None):
        """Run until stdin closes. Returns a process exit code."""
        stdin = stdin if stdin is not None else sys.stdin.buffer
        stdout = stdout if stdout is not None else sys.stdout.buffer
        with self._lock:  # one server per process: stdout must have exactly one writer
            for raw in stdin:
                line = raw.strip()
                if not line:
                    continue  # keep-alives / blank lines are not messages
                try:
                    message = json.loads(line.decode("utf-8"), parse_constant=_reject_constant)
                except (ValueError, UnicodeDecodeError) as exc:
                    self._write(stdout, self._error(None, PARSE_ERROR, "Parse error: %s" % exc))
                    continue
                if isinstance(message, list):
                    if not message:  # an empty batch is an invalid request (JSON-RPC 2.0)
                        self._write(stdout, self._error(None, INVALID_REQUEST, "Empty batch."))
                        continue
                    if self.protocol_version not in BATCHING_VERSIONS:
                        # batching left the protocol in 2025-06-18: one error object, never an array
                        self._write(stdout, self._error(
                            None, INVALID_REQUEST,
                            "Batching is not supported by protocol version %s." % self.protocol_version))
                        continue
                    answers = [answer for answer in (self.handle(item) for item in message) if answer is not None]
                    if answers:  # ONE array for the batch, and none at all when it held only notifications
                        self._write(stdout, answers)
                    continue
                response = self.handle(message)
                if response is not None:
                    self._write(stdout, response)
        return 0

    def _write(self, stdout, response):
        try:
            text = json.dumps(response, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            # Whatever a path put in an answer (a non-finite float, an object JSON cannot
            # carry), the session must not die for it: answer with a coded error instead.
            self.log("maza-mcp: an answer could not be encoded as JSON (%s)" % type(exc).__name__)
            text = json.dumps(self._error(None, INTERNAL_ERROR, "The answer could not be encoded as JSON."),
                              separators=(",", ":"))
        stdout.write((text + "\n").encode("utf-8"))
        stdout.flush()


class _RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def serve_stdio(tools, log=None):
    """The one-liner the CLI uses."""
    return McpStdioServer(tools, log=log).serve()


__all__ = ["BATCHING_VERSIONS", "LATEST_PROTOCOL_VERSION", "McpStdioServer", "OUTPUT_SCHEMA", "SUPPORTED_VERSIONS",
           "serve_stdio"]
