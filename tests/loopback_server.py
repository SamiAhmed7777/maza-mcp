"""A real HTTP server on 127.0.0.1 for the offline tests of maza_mcp.http and maza_mcp.jsonrpc.

Not a test module: its name does not match test_*.py. The operating system picks the port (the
listening socket is bound to port 0 and stays open until stop_server), so no test probes a port
to decide whether a listener is its own, and two copies of the suite can run at once. Requests
cross a real socket to the real urllib client, so a test asserts the bytes that were sent.
"""
import http.server
import threading
import time


def drip(handler, count=20, pause=0.1):
    """Answer with ``count`` bytes, one every ``pause`` seconds: a body that never idles long."""
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(count))
    handler.end_headers()
    try:
        for _ in range(count):
            handler.wfile.write(b"x")
            handler.wfile.flush()
            time.sleep(pause)
    except OSError:
        pass  # the client stopped reading at its deadline: that is the case under test


def slow(handler, delay=0.6):
    time.sleep(delay)
    handler.reply(200, b'{"result": "late", "error": null, "id": 0}')


OK = b'{"result": 123, "error": null, "id": 0}'

DEFAULT_ROUTES = {
    "/": (200, OK),  # a JSON-RPC client posts to the path of its URL
    "/ok": (200, OK),
    "/wallet-error": (500, b'{"result": null, "error": {"code": -18, "message": "Requested wallet does '
                                                                      b'not exist or is not loaded."}}'),
    "/redirect": (302, b"/ok"),
    "/loop": (302, b"/loop"),
    "/rpc-error": (500, b'{"result": null, "error": {"code": -5, "message": "No such mempool or '
                                                                   b'blockchain transaction"}}'),
    "/error-text": (500, b'{"result": null, "error": "boom"}'),
    "/empty": (200, b"{}"),
    "/list": (200, b"[]"),
    "/html": (200, b"<html>not json</html>"),
    "/unauthorized": (401, b"<html>login</html>"),
    "/forbidden": (403, b"<html>no</html>"),
    "/server-html": (500, b"<html>crash</html>"),
    "/big": (200, b"y" * 200),
    "/slow": slow,
}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "LoopbackTest/1"
    sys_version = ""

    def log_message(self, format, *args):
        pass

    def reply(self, status, body, content_type="application/json", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass  # the client stopped waiting: its deadline, not this server's concern

    def _serve(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        # the headers object stays what the socket delivered (an HTTPMessage reads names case-insensitively)
        self.server.seen.append({"method": self.command, "path": self.path, "headers": self.headers,
                                 "body": body})
        route = self.server.routes.get(self.path.split("?", 1)[0])
        if route is None:
            self.reply(404, b'{"not": "here"}')
        elif isinstance(route, tuple):
            status, payload = route
            if 300 <= status < 400:
                self.reply(status, b"", headers={"Location": payload.decode("ascii")})
            elif status in (401, 403):
                self.reply(status, payload, content_type="text/html")
            else:
                self.reply(status, payload)
        else:
            route(self)

    do_GET = _serve
    do_POST = _serve
    do_HEAD = _serve


def start_server(routes=None):
    """A running server with a per-test route table; ``server.seen`` lists every request."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.seen = []
    server.routes = dict(DEFAULT_ROUTES)
    server.routes.update(routes or {})
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True,
                     name="loopback-test-server").start()
    return server


def stop_server(server):
    server.shutdown()
    server.server_close()


def url(server, path=""):
    return "http://127.0.0.1:%d%s" % (server.server_address[1], path)


def closed_port():
    """A loopback port with nothing listening: bound, read, released."""
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return "http://127.0.0.1:%d/" % port
