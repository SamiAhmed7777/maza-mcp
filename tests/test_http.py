"""Offline tests of maza_mcp.http against a real HTTP server on 127.0.0.1 (loopback_server.py).

Before this file existed no offline test entered http.fetch: the backend tests inject a fake
transport below it, and the real client ran only in the live tests, which are skipped without a
daemon or the network. The expected values are worked out here by hand from the contract the
module's docstring states and from the HTTP wire format itself (a fetch is bounded end to end; a
redirect is not followed; the body is capped; the reason is a fixed short code; plain http is
refused off loopback; credentials in a URL are refused). What is asserted about a request is what
the server received.
"""
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import http  # noqa: E402
from loopback_server import closed_port, drip, start_server, stop_server, url  # noqa: E402

OK_BODY = b'{"result": 123, "error": null, "id": 0}'
RPC_ERROR_BODY = (b'{"result": null, "error": {"code": -5, "message": "No such mempool or '
                  b'blockchain transaction"}}')


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.server = start_server()

    def tearDown(self):
        stop_server(self.server)

    def paths(self):
        return [request["path"] for request in self.server.seen]

    def test_a_2xx_with_its_whole_body_is_ok(self):
        self.assertEqual(http.fetch(url(self.server, "/ok"), 2), (True, 200, OK_BODY, ""))

    def test_a_redirect_is_reported_like_any_other_status_and_is_not_followed(self):
        self.assertEqual(http.fetch(url(self.server, "/redirect"), 2), (False, 302, b"", "http_302"))
        self.assertEqual(self.paths(), ["/redirect"])
        self.server.seen.clear()
        self.assertEqual(http.fetch(url(self.server, "/loop"), 2), (False, 302, b"", "http_302"))
        self.assertEqual(self.paths(), ["/loop"])

    def test_an_error_status_hands_back_its_body_so_an_rpc_error_can_be_read(self):
        self.assertEqual(http.fetch(url(self.server, "/rpc-error"), 2), (False, 500, RPC_ERROR_BODY, "http_500"))

    def test_a_body_at_or_over_the_cap_is_too_large_and_its_bytes_are_not_returned(self):
        self.assertEqual(http.fetch(url(self.server, "/big"), 2, max_bytes=100), (False, 200, None, "too_large"))
        self.assertEqual(http.fetch(url(self.server, "/big"), 2, max_bytes=200), (False, 200, None, "too_large"))
        self.assertEqual(http.fetch(url(self.server, "/big"), 2, max_bytes=201), (True, 200, b"y" * 200, ""))

    def test_a_body_that_keeps_coming_ends_at_the_deadline(self):
        # the body would take 4 seconds at 40 bytes every 0.1 s, never idling long enough for a
        # socket timeout: only the end-to-end deadline ends this call
        self.server.routes["/drip-long"] = lambda handler: drip(handler, count=40, pause=0.1)
        started = time.monotonic()
        ok, status, raw, reason = http.fetch(url(self.server, "/drip-long"), 0.5)
        elapsed = time.monotonic() - started
        self.assertEqual((ok, raw, reason), (False, None, "timeout"))
        self.assertIn(status, (None, 200))
        self.assertLess(elapsed, 2.0)
        self.assertGreater(elapsed, 0.4)

    def test_the_worker_stops_reading_at_its_own_deadline(self):
        # a worker ends at its own deadline although the body keeps coming (here for 4 seconds):
        # it does not live with the body until the body ends
        for thread in threading.enumerate():
            if thread.name == "maza-mcp-fetch":
                thread.join(5)  # left by an earlier test; it ends at its own deadline
        self.server.routes["/drip-long"] = lambda handler: drip(handler, count=40, pause=0.1)
        started = time.monotonic()
        http.fetch(url(self.server, "/drip-long"), 0.3)
        workers = [thread for thread in threading.enumerate() if thread.name == "maza-mcp-fetch"]
        for worker in workers:
            worker.join(3.0)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertLess(time.monotonic() - started, 2.0)  # long before the body's own end at 4 s

    def test_a_worker_that_cannot_finish_is_not_waited_for(self):
        # an opener that hangs until released: no socket and no clock are involved, so the caller's
        # return time is the deadline and nothing else
        entered, release = threading.Event(), threading.Event()

        def stuck(request, timeout):
            entered.set()
            release.wait(5)
            raise OSError("released by the test")
        started = time.monotonic()
        answer = http.fetch(url(self.server, "/ok"), 0.2, opener=stuck)
        elapsed = time.monotonic() - started
        self.assertEqual(answer, (False, None, None, "timeout"))
        self.assertTrue(entered.is_set())
        self.assertLess(elapsed, 1.5)
        workers = [thread for thread in threading.enumerate() if thread.name == "maza-mcp-fetch"]
        self.assertEqual(len(workers), 1)
        self.assertTrue(workers[0].daemon)
        self.assertTrue(workers[0].is_alive())
        release.set()
        workers[0].join(5)
        self.assertFalse(workers[0].is_alive())

    def test_an_error_inside_the_fetch_itself_is_named_and_is_not_waited_for(self):
        # an opener that raises something the client does not list: the caller is told at once,
        # not left until its deadline to hear of a slow upstream
        def broken(request, timeout):
            raise RuntimeError("the opener broke")
        started = time.monotonic()
        answer = http.fetch(url(self.server, "/ok"), 3.0, opener=broken)
        self.assertEqual(answer, (False, None, None, "client_failed"))
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(self.server.seen, [])

    def test_no_listener_is_unreachable(self):
        self.assertEqual(http.fetch(closed_port(), 2), (False, None, None, "unreachable"))

    def test_a_body_cut_short_of_its_declared_length_is_not_an_answer(self):
        # the connection ends after 10 of the 100 bytes the header promises: read1 hands the short
        # body back without a word, so only the declared length can tell
        def cut(handler):
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", "100")
            handler.end_headers()
            handler.wfile.write(b"x" * 10)
            handler.wfile.flush()
            handler.close_connection = True
        self.server.routes["/cut"] = cut
        self.assertEqual(http.fetch(url(self.server, "/cut"), 2), (False, None, None, "unreachable"))

    def test_a_chunked_body_that_ends_mid_stream_is_not_an_answer(self):
        def chunked_cut(handler):
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Transfer-Encoding", "chunked")
            handler.end_headers()
            handler.wfile.write(b"5\r\nxxxxx\r\n")  # one chunk of five bytes, then the connection ends
            handler.wfile.flush()
            handler.close_connection = True
        self.server.routes["/chunked-cut"] = chunked_cut
        self.assertEqual(http.fetch(url(self.server, "/chunked-cut"), 2), (False, 200, None, "unreachable"))

    def test_a_body_that_stalls_is_a_timeout_and_keeps_its_status(self):
        self.server.routes["/stall"] = lambda handler: drip(handler, count=30, pause=0.5)
        real = http._default_open

        def impatient(request, timeout):
            return real(request, timeout=timeout / 3)  # the socket gives up well before the caller does
        self.assertEqual(http.fetch(url(self.server, "/stall"), 0.9, opener=impatient), (False, 200, None, "timeout"))

    def test_a_response_that_will_not_close_still_hands_back_its_body(self):
        class Stub:
            status = 200
            headers = {"Content-Type": "application/json"}
            chunks = [b'{"a": 1}', b""]

            def read1(self, count):
                return self.chunks.pop(0)

            def close(self):
                raise OSError("the descriptor is already gone")
        self.assertEqual(http.fetch(url(self.server, "/unused"), 2, opener=lambda request, timeout: Stub()),
                         (True, 200, b'{"a": 1}', ""))

    def test_a_head_answer_has_no_body_whatever_its_content_length_says(self):
        self.assertEqual(http.fetch(url(self.server, "/ok"), 2, method="HEAD"), (True, 200, b"", ""))

    def test_a_204_has_no_body_whatever_its_content_length_says(self):
        def says_five(handler):
            handler.send_response(204)
            handler.send_header("Content-Length", "5")
            handler.end_headers()
        self.server.routes["/says-five"] = says_five
        self.assertEqual(http.fetch(url(self.server, "/says-five"), 2), (True, 204, b"", ""))

    def test_a_content_length_that_is_not_a_number_does_not_break_the_fetch(self):
        def odd_length(handler):
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", "about ten")
            handler.end_headers()
            handler.wfile.write(b"0123456789")
            handler.wfile.flush()
            handler.close_connection = True
        self.server.routes["/odd-length"] = odd_length
        self.assertEqual(http.fetch(url(self.server, "/odd-length"), 2), (True, 200, b"0123456789", ""))

    def test_the_request_carries_the_headers_method_and_body_it_was_given(self):
        body = b'{"jsonrpc": "1.0", "id": 0, "method": "getblockcount", "params": []}'
        http.fetch(url(self.server, "/ok"), 2, headers={"X-CMC_PRO_API_KEY": "key-for-the-test"},
                   data=body, method="POST")
        request = self.server.seen[0]
        self.assertEqual((request["method"], request["path"], request["body"]), ("POST", "/ok", body))
        self.assertEqual(request["headers"].get("Accept"), "application/json")
        self.assertEqual(request["headers"].get("X-CMC_PRO_API_KEY"), "key-for-the-test")
        # a method given without a body: urllib would send a GET if the method were dropped
        self.server.seen.clear()
        http.fetch(url(self.server, "/ok"), 2, method="POST")
        self.assertEqual((self.server.seen[0]["method"], self.server.seen[0]["body"]), ("POST", b""))

    def test_the_default_opener_refuses_to_redirect(self):
        handlers = [handler for handler in http.build_opener().handlers if isinstance(handler, http._NoRedirect)]
        self.assertEqual(len(handlers), 1)
        self.assertIsNone(handlers[0].redirect_request(None, None, 302, "Found", {}, "http://127.0.0.1/x"))


class FetchJsonTests(unittest.TestCase):
    def setUp(self):
        self.server = start_server()

    def tearDown(self):
        stop_server(self.server)

    def test_a_json_body_is_decoded(self):
        self.assertEqual(http.fetch_json(url(self.server, "/ok"), 2), (True, {"result": 123, "error": None, "id": 0}, 200, ""))

    def test_a_body_that_is_not_json_is_bad_json(self):
        self.assertEqual(http.fetch_json(url(self.server, "/html"), 2), (False, None, 200, "bad_json"))

    def test_an_error_status_or_no_listener_is_reported_with_its_reason(self):
        self.assertEqual(http.fetch_json(url(self.server, "/rpc-error"), 2), (False, None, 500, "http_500"))
        self.assertEqual(http.fetch_json(closed_port(), 2), (False, None, None, "unreachable"))


class FetchUrlPolicyTests(unittest.TestCase):
    """The URL policy is enforced where the bytes would leave, not only where a caller remembers to ask.

    ``check_url`` states the rule (plain http only on loopback, no credentials in the URL); a fetch
    of a URL it refuses must not reach the transport at all, so no caller can put a password or a
    body on a cleartext wire by calling fetch directly. The opener here is a recorder rather than a
    socket: what it is handed is what a real transport would have sent.
    """

    def recorder(self):
        sent = []

        def open_it(request, timeout):
            sent.append(request)
            raise OSError("the test never lets a request leave")
        return sent, open_it

    def test_a_plain_http_fetch_to_a_non_loopback_host_is_refused_before_the_transport_sees_it(self):
        sent, open_it = self.recorder()
        refused = None
        try:
            http.fetch("http://example.com:8332/", 2, headers={"Authorization": "Basic dXNlcjpwYXNz"},
                       data=b'{"jsonrpc": "1.0", "id": 0, "method": "getbalance", "params": []}',
                       method="POST", opener=open_it)
        except ValueError as exc:
            refused = exc
        if refused is None:
            carried = sent[0].headers.get("Authorization") if sent else None
            raise AssertionError("a plain-http fetch to a non-loopback host was not refused: the transport "
                                 "was handed the request with Authorization %r" % (carried,))
        self.assertIn("plain http", str(refused))
        self.assertIn("fetch url", str(refused))
        self.assertEqual(sent, [])  # nothing was handed to the transport

    def test_fetch_json_enforces_the_same_policy(self):
        sent, open_it = self.recorder()
        refused = None
        try:
            http.fetch_json("http://example.com/api", 2, headers={"X-CMC_PRO_API_KEY": "key-for-the-test"},
                            opener=open_it)
        except ValueError as exc:
            refused = exc
        if refused is None:
            raise AssertionError("fetch_json sent a plain-http GET to a non-loopback host: %r" % (sent,))
        self.assertIn("plain http", str(refused))
        self.assertEqual(sent, [])

    def test_a_url_with_credentials_is_refused_at_the_boundary_too(self):
        sent, open_it = self.recorder()
        refused = None
        try:
            http.fetch("http://rpc-user:rpc-pass@127.0.0.1:8332/", 2, opener=open_it)
        except ValueError as exc:
            refused = exc
        if refused is None:
            raise AssertionError("a fetch of a URL with credentials in it was not refused: %r" % (sent,))
        self.assertIn("credentials", str(refused))
        self.assertEqual(sent, [])

    def test_https_to_a_public_host_and_plain_http_on_loopback_still_reach_the_transport(self):
        for target in ("https://example.com/indexer", "http://127.0.0.1:8332/"):
            sent, open_it = self.recorder()
            self.assertEqual(http.fetch(target, 2, opener=open_it), (False, None, None, "unreachable"), target)
            self.assertEqual(len(sent), 1, target)


def allowed(url, what="rpc url"):
    """check_url accepts ``url``; a refusal fails the test by assertion (never an escaping ERROR)."""
    try:
        http.check_url(url, what=what)
    except ValueError as exc:
        raise AssertionError("%s was refused where it is allowed: %s" % (url, exc)) from exc


def refused(url, what="rpc url"):
    """The ValueError check_url raises for ``url``; acceptance fails the test by assertion."""
    try:
        http.check_url(url, what=what)
    except ValueError as exc:
        return exc
    raise AssertionError("%s was accepted where a refusal was expected" % url)


class UrlTests(unittest.TestCase):
    def test_https_is_accepted_and_plain_http_only_on_loopback(self):
        allowed("https://example.com/indexer")
        for host in ("127.0.0.1", "localhost", "[::1]", "127.0.0.2"):
            allowed("http://%s:8332/" % host)
        failure = refused("http://example.com:8332/")
        self.assertIn("plain http", str(failure))
        self.assertIn("rpc url", str(failure))

    def test_credentials_a_foreign_scheme_or_no_host_are_refused(self):
        for bad in ("http://user:***@127.0.0.1:8332/", "ftp://127.0.0.1/", "http:///path",
                    "example.com:8332", ""):
            with self.assertRaises(ValueError, msg=bad):
                http.check_url(bad, what="rpc url")

    def test_is_loopback_judges_the_addresses_a_name_resolves_to(self):
        # 127.0.0.0/8 is loopback, not only 127.0.0.1; a name is loopback only when EVERY address
        # it resolves to is. (Before: the spelling was judged, so 127.0.0.2 was "not loopback" and
        # any name that looked like localhost was trusted without asking what it resolved to.)
        for host in ("127.0.0.1", "127.0.0.2", "LOCALHOST", "localhost", "::1"):
            self.assertTrue(http.is_loopback(host), host)
        for host in ("example.com", "localhost.example.com", "127.0.0.1.example.com",
                     "xlocalhost", "", None):
            self.assertFalse(http.is_loopback(host), host)


class LoopbackResolutionTests(unittest.TestCase):
    """Plain http is allowed only when the name resolves, and resolves ONLY to loopback addresses.

    A hostname is a claim, not an address: "localhost" is trusted because it resolves to
    127.0.0.1/::1, and a name that resolves to a public address - or to a loopback and a public
    address at once - is refused. A name that does not resolve is refused too, never trusted.
    """

    def resolving(self, *addresses):
        def fake(host, port, *args, **kwargs):
            family = socket.AF_INET6 if ":" in addresses[0] else socket.AF_INET
            return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, 0))
                    for address in addresses]
        return mock.patch("maza_mcp.http.socket.getaddrinfo", side_effect=fake)

    def failing_resolution(self):
        return mock.patch("maza_mcp.http.socket.getaddrinfo",
                          side_effect=socket.gaierror(-2, "Name or service not known"))

    def test_localhost_is_allowed_because_it_resolves_to_loopback(self):
        self.assertTrue(http.is_loopback("localhost"))
        allowed("http://localhost:8332/")  # no exception

    def test_the_loopback_literal_is_allowed(self):
        self.assertTrue(http.is_loopback("127.0.0.1"))
        allowed("http://127.0.0.1:8332/")

    def test_a_name_that_resolves_only_to_loopback_is_allowed_though_it_is_not_spelled_localhost(self):
        # the positive proof that the ADDRESSES decide: this name is not in any trusted list
        with self.resolving("127.0.0.1"):
            self.assertTrue(http.is_loopback("daemon.internal.test"))
            allowed("http://daemon.internal.test:8332/")

    def test_localhost_resolving_to_a_public_address_is_refused(self):
        # the hostile-resolution case: the spelling says localhost, the address says otherwise
        with self.resolving("93.184.216.34"):
            self.assertFalse(http.is_loopback("localhost"))
            self.assertIn("plain http", str(refused("http://localhost:8332/")))

    def test_a_name_that_resolves_to_a_public_address_is_refused(self):
        with self.resolving("93.184.216.34"):
            self.assertFalse(http.is_loopback("indexer.test"))
            self.assertIn("plain http", str(refused("http://indexer.test:8332/")))

    def test_a_name_that_resolves_to_loopback_and_public_is_refused(self):
        with self.resolving("127.0.0.1", "93.184.216.34"):
            self.assertFalse(http.is_loopback("split.test"))
            refused("http://split.test:8332/")

    def test_a_name_that_does_not_resolve_is_refused(self):
        with self.failing_resolution():
            self.assertFalse(http.is_loopback("nowhere.test"))
            self.assertIn("plain http", str(refused("http://nowhere.test:8332/")))
        # and a real name that does not resolve on this host (RFC 6761 reserves .invalid)
        self.assertFalse(http.is_loopback("no-such-host.invalid"))

    def test_a_public_https_target_needs_no_loopback_resolution(self):
        allowed("https://example.com/indexer")  # https is accepted whatever it resolves to

    def test_a_fetch_to_a_name_resolving_public_is_refused_before_the_transport(self):
        sent = []

        def open_it(request, timeout):
            sent.append(request)
            raise OSError("the test never lets a request leave")

        with self.resolving("93.184.216.34"):
            try:
                http.fetch("http://indexer.test:8332/", 2, headers={"Authorization": "Basic dXNlcjpwYXNz"},
                           opener=open_it)
            except ValueError as exc:
                self.assertIn("plain http", str(exc))
            else:
                raise AssertionError("the fetch was not refused: the transport saw %r" % (sent,))
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
