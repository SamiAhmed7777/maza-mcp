"""Bounded HTTP for this server's outbound calls (daemon, indexer, feeds).

The rules, inherited from the walletbench price module (DECISIONS.md D19):

* A fetch is bounded END TO END by ``timeout``: it runs on a worker the
  caller waits for at most that long, and the worker's own body read
  stops at a deadline of its own. A socket timeout alone bounds only the
  idle gaps, so an upstream dripping one byte at a time could hold a
  plain ``read()`` for as long as it liked.
* A redirect is never followed: urllib would replay the request headers
  (an RPC password, the CoinMarketCap key) to whatever host and scheme
  the redirect names. A 3xx is reported like any other status.
* The body is capped (``max_bytes``): a body that reaches the cap is a
  transport failure (``too_large``), a complete one of that very size
  included, since nothing is read on to tell the two apart. So is a body
  that ends before the length its header promised: it is reported as
  ``unreachable`` with no status, because a partial answer is no answer.
* ``reason`` is always a fixed short code (``timeout`` / ``unreachable``
  / ``too_large`` / ``client_failed`` / ``http_<status>``) - never a
  body, never a header. An error inside the fetch itself (an opener
  that raises something the client does not list) is ``client_failed``
  at once: it does not wait out the caller's deadline as a timeout.
* HTTPS is required for public hosts: a plain-http URL is refused unless the host is
  loopback (a daemon or indexer on 127.0.0.1). "Loopback" is decided by the
  ADDRESSES the name resolves to, never by its spelling: the name is resolved and
  every address it resolves to must be a loopback address. A name that resolves to a
  public address - or to both a loopback and a public one - is refused, and so is a
  name that does not resolve at all (a name whose addresses are unknown is not
  trusted). A remote daemon is reached through an SSH tunnel or TLS, never over clear
  HTTP with the RPC password in the clear. :func:`fetch` applies the rule itself,
  before a request exists, so a caller that never asks :func:`check_url` still cannot
  put a header or a body on the wire.
"""

import http.client
import ipaddress
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_BODY_BYTES = 2 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def build_opener():
    return urllib.request.build_opener(_NoRedirect)


_default_open = build_opener().open


def _resolved_addresses(host):
    """Every address ``host`` resolves to, or None when it does not resolve.

    A literal address resolves to itself without asking a name service. A scoped IPv6
    literal (``fe80::1%eth0``) keeps its zone stripped before it is parsed; anything that
    is not an address after that makes the whole answer unknown, never "trusted".
    """
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return None
    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0].split("%", 1)[0]))
        except (ValueError, IndexError):
            return None
    return addresses or None


def is_loopback(host):
    """True only when the name resolves and EVERY address it resolves to is loopback.

    The judgement is on the addresses, not on the spelling: ``localhost`` is trusted because
    it resolves to 127.0.0.1/::1, a name that is not spelled ``localhost`` is trusted when it
    resolves only to loopback addresses, and a name that resolves to a public address (or to a
    loopback and a public one at once) is not loopback. A name that does not resolve is not
    loopback either: the caller is refused rather than trusted on its spelling.
    """
    host = (host or "").strip()
    if not host:
        return False
    addresses = _resolved_addresses(host)
    return bool(addresses) and all(address.is_loopback for address in addresses)


def check_url(url, what="url"):
    """Raise ValueError for a URL this server will not fetch."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("%s must be http(s)://host[:port]/path" % what)
    if parts.scheme == "http" and not is_loopback(parts.hostname):
        raise ValueError("%s is plain http to a non-loopback host; use https, or an SSH "
                         "tunnel to 127.0.0.1 (the RPC password would travel in the clear)" % what)
    if parts.username or parts.password:
        raise ValueError("credentials in the %s are not allowed (use the env vars or the cookie file)" % what)


def _promised_length(response, status, method):
    """The body length the Content-Length header declares, when it means anything; else None.

    A HEAD answer and a 204 or a 304 carry no body whatever the header says.
    """
    if method == "HEAD" or status < 200 or status in (204, 304):
        return None
    try:
        return int(response.headers.get("Content-Length"))
    except (AttributeError, TypeError, ValueError):
        return None


def _pull(request, timeout, max_bytes, box, opener):
    """Worker body: every outcome lands in ``box``.

    The request and its body are read by ``_answer``. Whatever it raises that it does not
    name itself is reported here as ``client_failed``: without this the box would stay
    empty, and the caller would wait out its whole timeout to report a slow upstream.
    """
    try:
        _answer(request, timeout, max_bytes, box, opener)
    except Exception:
        box.update(ok=False, status=None, raw=None, reason="client_failed")


def _answer(request, timeout, max_bytes, box, opener):
    """One request and its body; each outcome it names lands in ``box``.

    An HTTP error status still returns the body (bounded): a Core 0.16
    daemon answers RPC errors with HTTP 500 + a JSON-RPC body, which the
    caller must be able to read.
    """
    response = None
    try:
        response = opener(request, timeout=timeout)
        status = response.status
    except urllib.error.HTTPError as exc:
        response = exc  # the error carries the response's file object
        status = exc.code
    except urllib.error.URLError as exc:
        box.update(ok=False, status=None, raw=None, reason=(
            "timeout" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "unreachable"))
        return
    except (TimeoutError, socket.timeout):
        box.update(ok=False, status=None, raw=None, reason="timeout")
        return
    except (OSError, http.client.HTTPException, ValueError):
        box.update(ok=False, status=None, raw=None, reason="unreachable")
        return
    promised = _promised_length(response, status, request.get_method())
    try:
        raw = bytearray()
        deadline = time.monotonic() + timeout
        # read1 takes what ONE socket read brought. read(n) would wait for
        # all n bytes, and the idle timer restarts at every byte - so a
        # socket timeout alone bounds nothing.
        while len(raw) < max_bytes:
            if time.monotonic() >= deadline:
                box.update(ok=False, status=status, raw=None, reason="timeout")
                return
            chunk = response.read1(min(65536, max_bytes - len(raw)))
            if not chunk:
                break
            raw += chunk
        if len(raw) >= max_bytes:
            box.update(ok=False, status=status, raw=None, reason="too_large")
            return
        if promised is not None and len(raw) < promised:
            # The connection ended before the body did: read1 hands the short body back without a
            # word. A partial answer is no answer, so it carries no status and no bytes.
            box.update(ok=False, status=None, raw=None, reason="unreachable")
            return
        box.update(ok=200 <= status < 300, status=status, raw=bytes(raw),
                   reason="" if 200 <= status < 300 else "http_%d" % status)
    except (TimeoutError, socket.timeout):
        box.update(ok=False, status=status, raw=None, reason="timeout")
    except (OSError, http.client.HTTPException, ValueError):
        box.update(ok=False, status=status, raw=None, reason="unreachable")
    finally:
        try:
            response.close()
        except Exception:  # closing must never mask the outcome
            pass


def fetch(url, timeout, headers=None, data=None, method=None, opener=None, max_bytes=MAX_BODY_BYTES):
    """HTTP request -> ``(ok, status, body_bytes_or_None, reason)``.

    ``ok`` is True only for a 2xx with a complete body. ``status`` is the
    HTTP status when one was received (None otherwise). On an HTTP error
    status the body is still returned when it could be read, so a
    JSON-RPC error body is available to the caller. ``reason`` is "" on
    success, else a fixed short code.

    The URL policy is enforced here, at the boundary where the bytes would
    leave: :func:`check_url` raises ValueError for a URL this server will
    not fetch (plain http off loopback, credentials in the URL, a foreign
    scheme), and it runs before a request object exists or a worker starts.
    A caller that never asks cannot send a header or a body past it.
    """
    check_url(url, what="fetch url")
    request_headers = {"Accept": "application/json"}
    request_headers.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    box = {}
    worker = threading.Thread(target=_pull, args=(request, timeout, max_bytes, box, opener or _default_open),
                              name="maza-mcp-fetch", daemon=True)
    worker.start()
    worker.join(timeout)
    if "ok" not in box:
        # Still working at the deadline. Not waited for: a daemon, it ends
        # on its own socket timeout.
        return False, None, None, "timeout"
    return box["ok"], box["status"], box["raw"], box["reason"]


def fetch_json(url, timeout, headers=None, opener=None):
    """GET ``url`` -> ``(ok, decoded_json_or_None, status, reason)``."""
    ok, status, raw, reason = fetch(url, timeout, headers=headers, opener=opener)
    if not ok:
        return False, None, status, reason or "http_%s" % status
    try:
        return True, json.loads(raw.decode("utf-8")), status, ""
    except (ValueError, UnicodeDecodeError):
        return False, None, status, "bad_json"
