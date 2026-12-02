"""JSON-RPC 1.0 client for mazad (MazaCore 0.16.x, Bitcoin Core lineage).

Verified against the live daemon (read-only capture, MazaCore 0.16.4):

* ``POST /`` with ``Content-Type: application/json`` and HTTP Basic auth;
  the body is ``{"jsonrpc": "1.0", "id": 0, "method": ..., "params": [...]}``.
* A failed call answers HTTP 500 with the JSON-RPC error in the body
  (``getrawtransaction`` on a missing txid -> ``{"code": -5, "message":
  "No such mempool or blockchain transaction..."}``); the reply carries
  no ``jsonrpc`` field.
* With no wallet loaded, wallet calls fail with code -18.

Money rule: the daemon parses JSON numbers for amounts, so amounts are
injected into the request TEXT as fixed 8-decimal numbers (``1.50000000``)
via :class:`Amount` - never through a float that ``json.dumps`` might
render as ``1.4999999999999999``. The injection is a textual swap of a
marker token, so every text of the caller's in the request - a parameter,
a parameter name, and the RPC method itself - is refused when it contains
one of the markers this request uses (``__maza_amount_0__``) before a
request exists: the swap would rewrite it along with the amount. The
check is by containment, not equality: a text that merely ends with the
marker reproduces the quoted token exactly.
"""

import base64
import http.client
import json
import urllib.parse

from . import http
from .money import from_sats


class RpcError(Exception):
    """The daemon answered with a JSON-RPC error."""

    def __init__(self, code, message):
        super().__init__("rpc error %s: %s" % (code, message))
        self.code = code
        self.message = message


class RpcTransportError(Exception):
    """No JSON-RPC answer at all. ``reason`` is a fixed short code."""

    def __init__(self, reason):
        super().__init__("rpc transport error: %s" % reason)
        self.reason = reason


class RpcParamError(ValueError):
    """A parameter the request text cannot carry. Raised while the text is built: nothing is sent."""


class Amount(int):
    """An amount in satoshis that serializes as an 8-decimal JSON number."""


class JsonRpcClient:
    def __init__(self, url, user="", password="", cookie_path="", timeout=15.0, opener=None):
        http.check_url(url, what="rpc url")
        self.url = url.rstrip("/")
        self.user = user
        self.password = password
        self.cookie_path = cookie_path
        self.timeout = float(timeout)
        self.opener = opener or http.build_opener().open

    def _authorization(self):
        if self.cookie_path:
            # Read on every call: the daemon rewrites its cookie file at
            # each start, and a stale pair would simply fail auth.
            try:
                with open(self.cookie_path, "r", encoding="ascii") as handle:
                    pair = handle.read().strip()
            except OSError:
                raise RpcTransportError("cookie_unreadable")
            if ":" not in pair:
                raise RpcTransportError("cookie_unreadable")
        else:
            if not self.user and not self.password:
                return None
            pair = "%s:%s" % (self.user, self.password)
        return "Basic " + base64.b64encode(pair.encode("utf-8")).decode("ascii")

    @staticmethod
    def _request_text(method, params):
        """The request body as text, amounts rendered with 8 decimals.

        Amounts travel as marker tokens swapped into the text by name, so every text of the
        caller's in the request - a parameter, a parameter name, and the method itself - is
        checked against the markers this request uses, by containment rather than equality: a
        text that merely carries a marker would be rewritten with it. After the check, every
        occurrence of a marker token in the text is one this function put there.
        """
        amounts, texts = {}, []  # the markers, and every text of the caller's in the request

        def walk(value):
            if isinstance(value, Amount):
                key = "__maza_amount_%d__" % len(amounts)
                amounts[key] = from_sats(int(value))
                return key
            if isinstance(value, dict):
                texts.extend(name for name in value if isinstance(name, str))
                return {name: walk(item) for name, item in value.items()}
            if isinstance(value, (list, tuple)):
                return [walk(item) for item in value]
            if isinstance(value, float):
                raise TypeError("floats are not allowed in RPC params (use money.Amount or strings)")
            if isinstance(value, str):
                texts.append(value)
            return value

        text = json.dumps({"jsonrpc": "1.0", "id": 0, "method": method, "params": walk(list(params))},
                          allow_nan=False)
        if isinstance(method, str):
            texts.append(method)
        for key in sorted(amounts):
            # The method is a field of the request like any other: swapped by name it would ask the
            # daemon for a different method (a bare number) with no word to the caller.
            if isinstance(method, str) and key in method:
                raise RpcParamError("the method is spelled like an amount marker (%s), which the request "
                                    "text reserves for its own amounts" % key)
            if any(key in value for value in texts):
                # Markers are swapped into the request TEXT by name: a text of the caller's that
                # carries the marker would go out as a bare number, or as text that is not JSON.
                raise RpcParamError("a parameter is spelled like an amount marker (%s), which the request "
                                    "text reserves for its own amounts" % key)
        for key, amount in amounts.items():
            text = text.replace('"%s"' % key, amount)
        return text

    def call(self, method, *params):
        """-> the JSON-RPC ``result``. Raises RpcError / RpcTransportError."""
        body = self._request_text(method, params).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        auth = self._authorization()
        if auth:
            headers["Authorization"] = auth
        ok, status, raw, reason = http.fetch(
            self.url, self.timeout, headers=headers, data=body, method="POST", opener=self.opener,
            max_bytes=64 * 1024 * 1024)
        if status is None:
            raise RpcTransportError(reason or "unreachable")
        if raw is None:
            raise RpcTransportError(reason or "unreachable")
        try:
            reply = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise RpcTransportError("unauthorized" if status in (401, 403) else "bad_json")
        if not isinstance(reply, dict):
            raise RpcTransportError("bad_response")
        error = reply.get("error")
        if error is not None:
            if isinstance(error, dict):
                raise RpcError(error.get("code"), str(error.get("message", ""))[:300])
            raise RpcError(None, str(error)[:300])
        if "result" not in reply:
            raise RpcTransportError("bad_response")
        return reply["result"]

    def redacted_url(self):
        """The URL as safe to log: no userinfo, no query."""
        parts = urllib.parse.urlsplit(self.url)
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path or "/", "", ""))
