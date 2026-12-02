"""Offline tests of maza_mcp.jsonrpc against a real HTTP server on 127.0.0.1 (loopback_server.py).

Before this file existed no offline test entered JsonRpcClient: the backend tests put a fake RPC
object in its place, and the real client ran only in the live daemon test, which is skipped
without a daemon. The expected values are worked out here by hand from the wire format the live
daemon capture recorded in jsonrpc.py's docstring (an observation of the daemon, not this module's
output) and from what JSON-RPC 1.0 means: POST / with Content-Type application/json and HTTP Basic
auth; the body {"jsonrpc": "1.0", "id": 0, "method": ..., "params": [...]}; a failed call answers
HTTP 500 with the error in the body; with no wallet loaded the code is -18. An amount reaches the
wire as fixed 8-decimal text, never through a float. What is asserted about a request is what the
server received.
"""
import base64
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import http  # noqa: E402
from maza_mcp.jsonrpc import Amount, JsonRpcClient, RpcError, RpcParamError, RpcTransportError  # noqa: E402
from loopback_server import closed_port, start_server, stop_server, url  # noqa: E402
from outcome_harness import refusal_of, value_of  # noqa: E402

def basic(pair):
    return "Basic " + base64.b64encode(pair.encode("utf-8")).decode("ascii")


class WireTests(unittest.TestCase):
    def setUp(self):
        self.server = start_server()
        self.client = JsonRpcClient(url(self.server), user="rpc-user", password="rpc-pass", timeout=2)

    def tearDown(self):
        stop_server(self.server)

    def test_the_request_on_the_wire_is_the_documented_one(self):
        self.assertEqual(value_of(lambda: self.client.call("getblockcount"), "the call"), 123)
        request = self.server.seen[0]
        self.assertEqual((request["method"], request["path"]), ("POST", "/"))
        self.assertEqual(request["body"], b'{"jsonrpc": "1.0", "id": 0, "method": "getblockcount", "params": []}')
        self.assertEqual(request["headers"].get("Content-Type"), "application/json")
        self.assertEqual(request["headers"].get("Authorization"), basic("rpc-user:rpc-pass"))

    def test_an_amount_is_written_as_eight_decimal_text_never_through_a_float(self):
        one_and_a_half = 150000000  # satoshis, as the send path passes them
        text = JsonRpcClient._request_text("sendtoaddress", ["payee-address", Amount(one_and_a_half)])
        self.assertEqual(text, '{"jsonrpc": "1.0", "id": 0, "method": "sendtoaddress", '
                               '"params": ["payee-address", 1.50000000]}')
        nested = JsonRpcClient._request_text("fundrawtransaction", [{"fee": Amount(1), "list": [Amount(0)]},
                                                                    Amount(21000000 * 100000000)])
        self.assertEqual(nested, '{"jsonrpc": "1.0", "id": 0, "method": "fundrawtransaction", '
                                 '"params": [{"fee": 0.00000001, "list": [0.00000000]}, 21000000.00000000]}')
        self.client.call("sendtoaddress", "payee-address", Amount(one_and_a_half))
        self.assertEqual(self.server.seen[0]["body"], text.encode("utf-8"))

    def test_a_float_parameter_is_refused_before_any_request_is_made(self):
        for where in ([1.5], ["payee-address", 0.1], [{"fee": 2.5}], [[3.5]]):
            with self.assertRaises(TypeError, msg=where):
                self.client.call("sendtoaddress", *where)
        self.assertEqual(self.server.seen, [])

    def test_a_text_that_would_be_rewritten_as_an_amount_is_refused_before_any_request_is_made(self):
        # The request text carries amounts through markers. A text of the caller's equal to one
        # would be rewritten along with it, into a bare number or into text that is not JSON.
        for where in (["payee-address", Amount(150000000), "__maza_amount_0__"],
                      [{"__maza_amount_0__": Amount(1)}], [[Amount(1), "__maza_amount_0__"]]):
            refusal = refusal_of(lambda: self.client.call("sendtoaddress", *where), RpcParamError)
            self.assertIn("spelled like an amount marker (__maza_amount_0__)", str(refusal))
        self.assertEqual(self.server.seen, [])
        # No amount in the request, so no marker to meet: the same text goes to the wire as it is.
        self.assertEqual(JsonRpcClient._request_text("setlabel", ["payee-address", "__maza_amount_0__"]),
                         '{"jsonrpc": "1.0", "id": 0, "method": "setlabel", "params": '
                         '["payee-address", "__maza_amount_0__"]}')

    def test_a_method_named_like_an_amount_marker_is_refused_before_any_request_is_made(self):
        # The request text carries amounts through markers swapped in by name, so the method is a
        # field of the caller's like any other: spelled like a marker it is swapped too, and the
        # daemon is asked a different method (here the number 0.00000001) with no word to the caller.
        refusal = refusal_of(lambda: self.client.call("__maza_amount_0__", Amount(1)), RpcParamError)
        self.assertIn("spelled like an amount marker (__maza_amount_0__)", str(refusal))
        self.assertIn("method", str(refusal))
        self.assertEqual(self.server.seen, [])
        # No amount in the request, so no marker to meet: the same method goes to the wire as it is.
        self.assertEqual(JsonRpcClient._request_text("__maza_amount_0__", ["x"]),
                         '{"jsonrpc": "1.0", "id": 0, "method": "__maza_amount_0__", "params": ["x"]}')

    def test_a_parameter_that_only_contains_a_marker_is_refused_too(self):
        # The swap searches the text for the marker's quoted token, and a text ending with a quote
        # then the marker reproduces that token exactly: the swap then cuts the string in two and
        # the body is no longer JSON (["payee-address", 1.00000000, "x 1.00000000]). Refused.
        refusal = refusal_of(lambda: self.client.call("sendtoaddress", "payee-address", Amount(1),
                                                      'x "__maza_amount_0__'), RpcParamError)
        self.assertIn("spelled like an amount marker (__maza_amount_0__)", str(refusal))
        self.assertEqual(self.server.seen, [])

    def test_an_rpc_error_is_raised_with_its_code_and_its_message(self):
        self.client.url = url(self.server, "/rpc-error")
        with self.assertRaises(RpcError) as raised:
            self.client.call("getrawtransaction", "missing-txid")
        self.assertEqual((raised.exception.code, raised.exception.message),
                         (-5, "No such mempool or blockchain transaction"))
        self.assertIn("-5", str(raised.exception))

    def test_an_error_that_is_not_an_object_is_raised_with_no_code(self):
        self.client.url = url(self.server, "/error-text")
        with self.assertRaises(RpcError) as raised:
            self.client.call("getblock", "x")
        self.assertEqual((raised.exception.code, raised.exception.message), (None, "boom"))

    def test_an_error_message_is_cut_to_three_hundred_characters(self):
        long_message = "m" * 900  # the route table belongs to this test's server: replace the answer
        self.client.url = url(self.server, "/rpc-error")
        self.server.routes["/rpc-error"] = (500, ('{"result": null, "error": {"code": -1, "message": "%s"}}'
                                                  % long_message).encode("ascii"))
        with self.assertRaises(RpcError) as raised:
            self.client.call("getblock", "x")
        self.assertEqual((raised.exception.code, len(raised.exception.message)), (-1, 300))

    def test_no_wallet_is_minus_eighteen(self):
        self.client.url = url(self.server, "/wallet-error")
        with self.assertRaises(RpcError) as raised:
            self.client.call("getbalance")
        self.assertEqual(raised.exception.code, -18)


class AnswerTests(unittest.TestCase):
    def setUp(self):
        self.server = start_server()
        self.client = JsonRpcClient(url(self.server), timeout=2)

    def tearDown(self):
        stop_server(self.server)

    def call_on(self, path):
        self.client.url = url(self.server, path)
        return self.client.call("getblockcount")

    def test_a_reply_that_is_not_an_answer_is_a_transport_error(self):
        for path in ("/empty", "/list"):
            raised = refusal_of(lambda: self.call_on(path), RpcTransportError)
            self.assertEqual(raised.reason, "bad_response", path)

    def test_an_unreadable_reply_names_unauthorized_only_for_401_and_403(self):
        for path, reason in (("/unauthorized", "unauthorized"), ("/forbidden", "unauthorized"),
                             ("/html", "bad_json"), ("/server-html", "bad_json")):
            with self.assertRaises(RpcTransportError, msg=path) as raised:
                self.call_on(path)
            self.assertEqual(raised.exception.reason, reason)

    def test_no_answer_is_a_transport_error_with_its_reason(self):
        self.client.url = closed_port()
        with self.assertRaises(RpcTransportError) as raised:
            self.client.call("getblockcount")
        self.assertEqual(raised.exception.reason, "unreachable")
        self.client.url = url(self.server, "/slow")
        self.client.timeout = 0.3
        with self.assertRaises(RpcTransportError) as raised:
            self.client.call("getblockcount")
        self.assertEqual(raised.exception.reason, "timeout")

    def test_a_daemon_answer_is_capped_at_sixty_four_mebibytes(self):
        with mock.patch.object(http, "fetch", wraps=http.fetch) as fetch:
            self.call_on("/ok")
        self.assertEqual(fetch.call_args.kwargs.get("max_bytes"), 64 * 1024 * 1024)
        self.assertEqual(fetch.call_args.kwargs.get("method"), "POST")

    def test_a_body_the_cap_refuses_is_a_transport_error_with_its_reason(self):
        real = http.fetch

        def capped(*args, **kwargs):
            kwargs["max_bytes"] = 50  # the answer on this route is 200 bytes
            return real(*args, **kwargs)
        self.client.url = url(self.server, "/big")
        with mock.patch.object(http, "fetch", capped):
            with self.assertRaises(RpcTransportError) as raised:
                self.client.call("getblockcount")
        self.assertEqual(raised.exception.reason, "too_large")


class CredentialsTests(unittest.TestCase):
    def setUp(self):
        self.server = start_server()
        self.client = JsonRpcClient(url(self.server), timeout=2)

    def tearDown(self):
        stop_server(self.server)

    def sent_authorization(self):
        self.server.seen.clear()
        self.client.call("getblockcount")
        return self.server.seen[0]["headers"].get("Authorization")

    def test_with_no_credentials_no_authorization_header_is_sent(self):
        self.assertIsNone(self.sent_authorization())

    def test_the_cookie_file_is_read_on_every_call(self):
        with tempfile.TemporaryDirectory() as folder:
            cookie = os.path.join(folder, ".cookie")
            self.client.cookie_path = cookie
            with self.assertRaises(RpcTransportError) as raised:
                self.client.call("getblockcount")
            self.assertEqual(raised.exception.reason, "cookie_unreadable")
            with open(cookie, "w", encoding="ascii") as handle:
                handle.write("first-user:first-pass")
            self.assertEqual(self.sent_authorization(), basic("first-user:first-pass"))
            # the daemon rewrites its cookie file at each start: a stale pair must not be reused
            with open(cookie, "w", encoding="ascii") as handle:
                handle.write("second-user:second-pass")
            self.assertEqual(self.sent_authorization(), basic("second-user:second-pass"))
            with open(cookie, "w", encoding="ascii") as handle:
                handle.write("no-separator")
            with self.assertRaises(RpcTransportError) as raised:
                self.client.call("getblockcount")
            self.assertEqual(raised.exception.reason, "cookie_unreadable")

    def test_the_url_as_logged_keeps_scheme_host_and_path_and_drops_the_query(self):
        self.assertEqual(JsonRpcClient("https://127.0.0.1:8332/?x=1", timeout=2).redacted_url(),
                         "https://127.0.0.1:8332/")
        self.assertEqual(JsonRpcClient("https://127.0.0.1:8332/wallet?x=1", timeout=2).redacted_url(),
                         "https://127.0.0.1:8332/wallet")

    def test_the_constructor_refuses_a_url_this_server_will_not_fetch(self):
        with self.assertRaises(ValueError) as refused:
            JsonRpcClient("http://example.com:8332/", user="u")
        self.assertIn("rpc url", str(refused.exception))
        self.assertEqual(JsonRpcClient("https://example.com:8332/", user="u").redacted_url(),
                         "https://example.com:8332/")


if __name__ == "__main__":
    unittest.main(verbosity=2)
