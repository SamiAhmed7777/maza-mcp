"""Offline self-test of the rules that guard money. ``maza-mcp selftest``.

No network, no node, no real coins: everything runs on the demo backend
and on plain functions. It is the quick proof, on any machine, that the
arithmetic, the address checks, the merkle maths, the caps, the
idempotency ledger and the protocol layer behave. The full test-suite in
``tests/`` covers more; this one ships with the package.

The checks state what must hold with ``_require`` and never with a bare
``assert``: an ``assert`` is removed from the bytecode by ``python -O``,
which would leave a run that reports success having checked nothing. And a
run under an interpreter whose assertions are disabled (``__debug__`` false,
as ``python -O`` makes it) refuses to report success: ``run`` returns one
failure saying so, and the command exits non-zero.
"""

import io
import json
import os
import shutil
import tempfile
import threading

from . import addresses, fees, merkle, rawtx, uri
from .backends import BackendError
from .backends.demo import DemoBackend
from .config import Config, ConfigError
from .money import MAX_MONEY_SATS, MoneyError, from_sats, to_sats
from .server import LATEST_PROTOCOL_VERSION, McpStdioServer
from .tools import MazaTools


class _FailingBackend(DemoBackend):
    """A wallet that goes silent exactly when a payment is submitted."""

    simulated = False  # it stands in for a real node in the unknown-outcome check
    name = "faking-node"

    def __init__(self, network="main"):
        super().__init__(network)
        self.send_calls = 0

    def send(self, to_address, sats, comment_text="", source_addresses=None):
        self.send_calls += 1
        raise BackendError("node_unreachable", "The mazad node did not answer (timeout).")


def _raises(exc_type, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_type as exc:
        return getattr(exc, "code", None) or getattr(exc, "reason", None) or str(exc)
    raise AssertionError("%s was not raised" % exc_type.__name__)


_scratch = []  # the directories the checks made; run() removes them when it is done


def _scratch_dir():
    """A fresh state directory for a check, noted so that the run can remove it."""
    path = tempfile.mkdtemp(prefix="maza-mcp-selftest-")
    _scratch.append(path)
    return path


def _remove_scratch():
    while _scratch:
        shutil.rmtree(_scratch.pop(), ignore_errors=True)


def _config(**overrides):
    fields = dict(mode="demo", network="main", state_dir=_scratch_dir(),
                  price_enabled=False, audit_enabled=False)
    fields.update(overrides)
    config = Config(**fields)
    config.validate()
    return config


def _call(tools, name, **arguments):
    return tools.handle(name, arguments)


def _require(condition, message):
    """State what must hold. Not an ``assert``: ``python -O`` deletes those, checks and all."""
    if not condition:
        raise AssertionError(message)


def _expect_ok(envelope, what):
    if not envelope["ok"]:
        raise AssertionError("%s failed: %s" % (what, envelope["error"]))


def _expect_error(envelope, code, what):
    if envelope["ok"]:
        raise AssertionError("%s should have been refused (%s)" % (what, code))
    if envelope["error"]["code"] != code:
        raise AssertionError("%s: expected %s, got %s (%s)" % (what, code, envelope["error"]["code"],
                                                                envelope["error"]["message"]))


# ------------------------------------------------------------------ the checks
def check_money():
    _require(to_sats("12.5") == 1_250_000_000, "to_sats('12.5') must be 1.25000000 MAZA")
    _require(to_sats("0.00000001") == 1, "to_sats('0.00000001') must be one satoshi")
    _require(to_sats(7) == 700_000_000, "to_sats(7) must be 7.00000000 MAZA")
    _require(to_sats("2400000000") == MAX_MONEY_SATS, "to_sats('2400000000') must be the whole supply")
    _require(from_sats(1_250_000_000) == "12.50000000", "from_sats(1_250_000_000) must read '12.50000000'")
    for bad in ("1e3", "1,5", "0.123456789", "-1", "0", "", "  ", "2400000000.00000001", "0x10", "1.2.3",
                True, None, float("nan"), float("inf"), "１２"):
        _raises(MoneyError, to_sats, bad)


def check_addresses():
    demo = DemoBackend()
    for address in (demo.treasury, demo.alice, demo.bob):
        report = addresses.inspect(address)
        _require(report["valid"] and report["network"] == "main" and report["kind"] == "p2pkh",
                 "a demo address is not a valid main-network p2pkh: %r" % (report,))
    _require(addresses.inspect(addresses.demo_address("x", "test"))["network"] == "test",
             "a demo address made for test is not read as test")
    _require(not addresses.inspect("1BoatSLRHtKNngkdXEeobR76b53LETtpyT")["valid"],  # a Bitcoin address
             "a Bitcoin address is read as a valid MAZA address")
    _require(not addresses.inspect(demo.alice[:-1] + ("2" if demo.alice[-1] != "2" else "3"))["valid"],
             "an address with its last character changed is read as valid")


def check_uri():
    demo = DemoBackend()
    parsed = uri.parse_uri("MAZA://%s/?amount=12.5&label=Invoice%%2077&message=Thanks&x=1" % demo.alice)
    _require(parsed["address"] == demo.alice and parsed["amount_sats"] == 1_250_000_000,
             "the parsed URI lost its address or its amount")
    _require(parsed["label"] == "Invoice 77" and parsed["ignored_keys"] == ["x"],
             "the parsed URI lost its label or its ignored keys")
    text = uri.format_uri(demo.alice, 1_250_000_000, "a&b", "c d")
    _require(uri.parse_uri(text)["label"] == "a&b" and uri.parse_uri(text)["amount_sats"] == 1_250_000_000,
             "a URI made and parsed again lost its label or its amount")
    _raises(uri.UriError, uri.parse_uri, "maza:%s?amount=1e3" % demo.alice)  # a bad amount voids the URI
    _raises(uri.UriError, uri.parse_uri, "maza:%s?req-foo=1" % demo.alice)
    _raises(uri.UriError, uri.parse_uri, "bitcoin:%s" % demo.alice)


def check_merkle_and_fees():
    demo = DemoBackend()
    block = demo.block(2)
    index = 0
    branch, pos = merkle.merkle_branch(block["txids"], index)
    _require(merkle.verify_merkle_proof(block["txids"][index], block["merkleroot"], branch, pos),
             "the branch of a transaction in the demo block does not verify")
    _require(not merkle.verify_merkle_proof(block["txids"][index], "0" * 64, branch, pos),
             "a branch verifies against the wrong root")
    _require(fees.get_fee(10000, 226) == 2260 and fees.DUST_LIMIT_SATS == 546,
             "get_fee(10000, 226) must be 2260 sat and the dust limit 546")
    _require(fees.minimum_fee(226, None) == (2260, "fallback"),
             "without a rate the fee must be the fallback of 2260 sat")
    _require(fees.minimum_fee(226, 1) == (226, "required"),
             "with a rate of 1 the fee must be the node's minimum of 226 sat")


def check_rawtx():
    payload = addresses.base58check_decode(addresses.demo_address("raw"))[1]
    script = b"\x76\xa9\x14" + payload + b"\x88\xac"
    raw = (b"\x01\x00\x00\x00" + b"\x01" + b"\x00" * 32 + b"\xff\xff\xff\xff" + b"\x00" + b"\xff\xff\xff\xff"
           + b"\x01" + (100_000_000).to_bytes(8, "little") + bytes([len(script)]) + script + b"\x00\x00\x00\x00")
    decoded = rawtx.decode(raw.hex())
    _require(decoded["output_total_sats"] == 100_000_000 and decoded["outputs"][0]["address"] == addresses.demo_address("raw"),
             "the decoded transaction lost its output total or its address")
    _require(decoded["outputs"][0]["script_type"] == "p2pkh" and decoded["n_inputs"] == 1 and not decoded["has_witness"],
             "the decoded transaction is not one plain p2pkh input to one p2pkh output")
    _raises(rawtx.RawTxError, rawtx.decode, (raw[:-4]).hex())  # truncated
    _raises(rawtx.RawTxError, rawtx.decode, raw.hex() + "00")  # trailing byte
    _raises(rawtx.RawTxError, rawtx.decode, "zz" + raw.hex()[2:])
    _raises(rawtx.RawTxError, rawtx.decode, raw.hex(), "main", 1)  # more than the supply


def check_read_tools():
    tools = MazaTools(_config())
    status = _call(tools, "get_status")
    _expect_ok(status, "get_status")
    _require(status["simulated"] is True and status["result"]["chain"]["height"] == 5,
             "the demo chain must say it is simulated and stand at five blocks")
    _require("send" in status["result"]["tools"]["spend"] and "rpc_read" not in status["result"]["tools"].get("admin", []),
             "the tool list must carry send and must not carry the admin tool")
    wallet = _call(tools, "get_wallet_info")
    _expect_ok(wallet, "get_wallet_info")
    # the demo seed leaves treasury + alice (the wallet) with 6 x 50 MAZA minus what left it:
    # 3 to bob, 1.25 to carol, and three fees of 10000 sat
    _require(wallet["result"]["balance_sats"] == 6 * 50 * 100_000_000 - 300_000_000 - 125_000_000 - 3 * 10_000,
             "the demo wallet's balance is %r sat, not the six 50 MAZA coins less what left it"
             % (wallet["result"]["balance_sats"],))
    block = _call(tools, "get_block", height_or_hash="2")
    _require(block["ok"] and block["result"]["height"] == 2, "block 2 was not read back")
    txid = block["result"]["txids"][-1]
    proof = _call(tools, "get_merkle_proof", height=2, txid=txid)
    _require(proof["ok"] and proof["result"]["verified"] is True,
             "the merkle proof of a transaction in block 2 does not verify")
    verified = _call(tools, "verify_merkle_proof", txid=txid, merkleroot=block["result"]["merkleroot"],
                     merkle=proof["result"]["merkle"], pos=proof["result"]["pos"])
    _require(verified["ok"] and verified["result"]["valid"] is True, "the proof does not verify through the tool")
    _require(not _call(tools, "verify_merkle_proof", txid=txid, merkleroot="0" * 64,
                       merkle=proof["result"]["merkle"], pos=proof["result"]["pos"])["result"]["valid"],
             "a proof verifies against the wrong root")
    amount = _call(tools, "parse_amount", amount_maza="12.5")
    _require(amount["ok"] and amount["result"]["amount_sats"] == 1_250_000_000,
             "parse_amount('12.5') is not 1.25000000 MAZA")
    _expect_error(_call(tools, "parse_amount", amount_maza="1e3"), "invalid_argument", "parse_amount exponent")
    _expect_error(_call(tools, "parse_amount", amount_maza="1", amount="2"), "invalid_argument", "unknown argument")
    _expect_error(_call(tools, "get_block", height_or_hash="abc"), "invalid_argument", "bad block ref")
    _expect_error(_call(tools, "get_block", height_or_hash=99), "not_found", "unknown block")
    _expect_error(_call(tools, "no_such_tool"), "tool_not_available", "unknown tool")
    _expect_error(_call(tools, "rpc_read", method="getblockchaininfo"), "tool_not_available", "admin tool is off")
    made = _call(tools, "make_uri", address=tools.backend.bob, amount_maza="3", label="thanks")
    _require(made["ok"] and made["result"]["round_trip_ok"] and made["result"]["uri"].startswith("maza:"),
             "the URI made for bob did not round-trip")
    parsed = _call(tools, "parse_uri", uri=made["result"]["uri"])
    _require(parsed["ok"] and parsed["result"]["amount_sats"] == 300_000_000 and parsed["result"]["on_this_network"],
             "the URI made for bob did not parse back to 3 MAZA on this network")


def check_send_and_ledger():
    config = _config(allow_send=True, max_send_maza="10", max_daily_maza="15")
    tools = MazaTools(config)
    bob = tools.backend.bob
    _require("send" in tools.names and "preview_send" in tools.names,
             "a wallet allowed to send must offer send and preview_send")
    preview = _call(tools, "preview_send", to_address=bob, amount_maza="5", idempotency_key="order-0001")
    _require(preview["ok"] and preview["result"]["allowed"] is True and preview["result"]["spendable_sats"] > 5 * 100_000_000,
             "the preview of a 5 MAZA payment on a 10 MAZA cap is not allowed with the coins to cover it")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="5"), "invalid_argument", "send without key")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="10.00000001", idempotency_key="order-0002"),
                  "cap_exceeded", "over the per-transaction cap")
    _expect_error(_call(tools, "send", to_address=addresses.demo_address("x", "test"), amount_maza="1",
                        idempotency_key="order-0003"), "wrong_network", "test-network address")
    _expect_error(_call(tools, "send", to_address="Mnotanaddress", amount_maza="1", idempotency_key="order-0004"),
                  "invalid_address", "malformed address")
    first = _call(tools, "send", to_address=bob, amount_maza="5", idempotency_key="order-0001", note="invoice 77")
    _expect_ok(first, "send 5")
    txid = first["result"]["txid"]
    _require(first["simulated"] is True and first["result"]["replayed"] is False and len(txid) == 64,
             "a first send must be simulated, not replayed, and carry a 64-character txid")
    again = _call(tools, "send", to_address=bob, amount_maza="5", idempotency_key="order-0001", note="invoice 77")
    _require(again["ok"] and again["result"]["replayed"] is True and again["result"]["txid"] == txid,
             "the same key must replay the same txid")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="5", idempotency_key="order-0001", note="other"),
                  "idempotency_conflict", "same key, different note")
    _expect_ok(_call(tools, "send", to_address=bob, amount_maza="10", idempotency_key="order-0005"), "send 10")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="0.00000001", idempotency_key="order-0006"),
                  "daily_cap_exceeded", "over the daily cap")
    _require(len(tools.backend.mempool) == 2, "a replayed or refused send must never create a transaction")
    status = _call(tools, "get_status")
    _require(status["result"]["limits"]["spent_today_maza"] == "15.00000000",
             "the day's spend must read 15.00000000 MAZA, not %r" % (status["result"]["limits"]["spent_today_maza"],))
    # the ledger survives a restart
    reloaded = MazaTools(config)
    _expect_error(_call(reloaded, "send", to_address=bob, amount_maza="1", idempotency_key="order-0007"),
                  "daily_cap_exceeded", "daily cap after restart")
    # ...and an unreadable ledger fails CLOSED
    with open(os.path.join(config.state_dir, "state.json"), "w") as handle:
        handle.write("{not json")
    broken = MazaTools(config)
    _expect_error(_call(broken, "send", to_address=bob, amount_maza="1", idempotency_key="order-0008"),
                  "state_unreadable", "corrupt ledger")
    # a wallet that may only spend addresses it does not hold
    restricted = MazaTools(_config(allow_send=True, max_send_maza="10", max_daily_maza="10",
                                   spend_from=(tools.backend.bob,)))
    _expect_error(_call(restricted, "send", to_address=bob, amount_maza="1", idempotency_key="order-0009"),
                  "source_not_in_wallet", "permitted address is not in the wallet")


def check_unknown_outcome():
    backend = _FailingBackend()
    # a real-money server names its payees: the rule is checked in check_allowlist_required
    config = _config(allow_send=True, max_send_maza="10", max_daily_maza="10", allow_to=(backend.bob,))
    tools = MazaTools(config, backend=backend)
    key = {"to_address": backend.bob, "amount_maza": "1", "idempotency_key": "order-1000"}
    _expect_error(_call(tools, "send", **key), "unknown_outcome", "node went silent")
    _expect_error(_call(tools, "send", **key), "unknown_outcome", "retry after silence")
    _require(backend.send_calls == 1, "a retry after an unknown outcome must not reach the wallet again")
    _require(tools.policy.spent_today()[0] == 100_000_000, "an unknown outcome is charged to the cap")


def check_allowlist_required():
    """A server that can spend real coins pays only a payee the operator listed.

    The demo chain's money is fake, so a rehearsal is not gated; this check stands in a wallet that
    says it is real (simulated false) and shows the two halves of the rule: with no list nothing is
    offered and the backend is never reached, and with a list a payment goes through.
    """
    class RealWallet(DemoBackend):
        simulated = False  # it stands in for a node holding real coins
        name = "real-wallet"

        def __init__(self, network="main"):
            super().__init__(network)
            self.send_calls = 0

        def send(self, to_address, sats, comment_text="", source_addresses=None):
            self.send_calls += 1
            return super().send(to_address, sats, comment_text, source_addresses)

    bare = RealWallet()
    open_tools = MazaTools(_config(allow_send=True, max_send_maza="10", max_daily_maza="10"), backend=bare)
    _expect_error(_call(open_tools, "send", to_address=bare.bob, amount_maza="1", idempotency_key="list-0001"),
                  "payee_allowlist_unset", "no payee list on real money")
    _require(bare.send_calls == 0, "a payment with no payee list must not reach the wallet")
    preview = _call(open_tools, "preview_send", to_address=bare.bob, amount_maza="1", idempotency_key="list-0002")
    _require(preview["ok"] and preview["result"]["allowed"] is False
             and "preview_token" not in preview["result"],
             "the preview of a payment with no payee list must be blocked and mint no token")

    listed = RealWallet()
    pinned = MazaTools(_config(allow_send=True, max_send_maza="10", max_daily_maza="10",
                               allow_to=(listed.bob,)), backend=listed)
    _expect_ok(_call(pinned, "send", to_address=listed.bob, amount_maza="1", idempotency_key="list-0003"),
               "a listed payee")
    _require(listed.send_calls == 1, "a listed payee must be paid")


def check_confirm_step():
    config = _config(allow_send=True, max_send_maza="10", max_daily_maza="10", confirm_send=True)
    tools = MazaTools(config)
    bob = tools.backend.bob
    _require("preview_token" in {d["name"]: d for d in tools.definitions()}["send"]["inputSchema"]["properties"],
             "with the confirm step on, send must take a preview token")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="1", idempotency_key="order-2000"),
                  "confirmation_required", "no token")
    preview = _call(tools, "preview_send", to_address=bob, amount_maza="1", idempotency_key="order-2000")
    token = preview["result"]["preview_token"]
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="2", idempotency_key="order-2000", preview_token=token),
                  "preview_mismatch", "token for another amount")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="1", idempotency_key="order-2000", note="other",
                        preview_token=token), "preview_mismatch", "token for another note")
    _expect_ok(_call(tools, "send", to_address=bob, amount_maza="1", idempotency_key="order-2000", preview_token=token),
               "send with token")
    # a retry of a SETTLED key replays without any token (the send consumed it)
    replay = _call(tools, "send", to_address=bob, amount_maza="1", idempotency_key="order-2000")
    _expect_ok(replay, "settled retry without token")
    _require(replay["result"]["replayed"] and replay["result"]["txid"], "retry must replay, not re-confirm")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="1", idempotency_key="order-2001", preview_token=token),
                  "preview_mismatch", "token for another key")
    expired = tools.preview_token(bob, 100_000_000, "order-2002")
    tools.clock = lambda: real_clock() + 100000
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="1", idempotency_key="order-2002", preview_token=expired),
                  "preview_expired", "expired token")


def check_one_payment_at_a_time():
    # Confirmation is on, so each payment carries the preview token the confirm step requires:
    # the refused call must keep its token for the retry its message asks for.
    config = _config(allow_send=True, max_send_maza="10", max_daily_maza="10", confirm_send=True)
    tools = MazaTools(config)
    bob = tools.backend.bob
    payment = {"to_address": bob, "amount_maza": "1"}
    tokens = {}
    for key in ("order-3000", "order-3001"):
        preview = _call(tools, "preview_send", **dict(payment, idempotency_key=key))
        _expect_ok(preview, "the preview of %s" % key)
        tokens[key] = preview["result"]["preview_token"]
    entered, release = threading.Event(), threading.Event()
    real_send = tools.backend.send

    def slow_send(*args, **kwargs):
        entered.set()
        _require(release.wait(5), "the self-test never released the first payment")
        return real_send(*args, **kwargs)

    tools.backend.send = slow_send  # the first payment stays "at the wallet" until released
    first = {}

    def pay_first():
        first.update(_call(tools, "send", **dict(payment, idempotency_key="order-3000", preview_token=tokens["order-3000"])))

    thread = threading.Thread(target=pay_first)
    thread.start()
    _require(entered.wait(5), "the first payment never reached the wallet")
    try:
        _expect_error(_call(tools, "send", **dict(payment, idempotency_key="order-3001", preview_token=tokens["order-3001"])),
                      "server_busy", "a second payment while one is in flight")
    finally:
        release.set()
        thread.join(5)
    _expect_ok(first, "the first payment, after the second was refused")
    _require(tools.policy.spent_today() == (100_000_000, 1), "a refused second payment must not be charged")
    _expect_ok(_call(tools, "send", **dict(payment, idempotency_key="order-3001", preview_token=tokens["order-3001"])),
               "the refused payment, retried on the token it was refused with")
    with_preview = _call(MazaTools(_config(allow_send=True, max_send_maza="10", max_daily_maza="10",
                                          confirm_send=True)), "get_status")["result"]["warnings"]
    without = _call(MazaTools(_config(allow_send=True, max_send_maza="10", max_daily_maza="10")),
                    "get_status")["result"]["warnings"]
    _require(not [w for w in with_preview if "preview step" in w],
             "a wallet with the confirm step on still warns of no preview step: %r" % (with_preview,))
    _require(any("WITHOUT a preview step" in w for w in without),
             "a wallet without the confirm step does not warn that a payment goes out WITHOUT a preview step: %r"
             % (without,))


real_clock = __import__("time").time


def check_protocol():
    tools = MazaTools(_config())
    server = McpStdioServer(tools)

    def roundtrip(message):
        response = server.handle(message)
        return json.loads(json.dumps(response, default=str)) if response is not None else None

    init = roundtrip({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    _require(init["result"]["protocolVersion"] == "2025-06-18" and "tools" in init["result"]["capabilities"],
             "the initialize answer lost the agreed version or the tools capability")
    _require(roundtrip({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None,
             "a notification must be answered with nothing")
    old = McpStdioServer(tools).handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                        "params": {"protocolVersion": "1999-01-01", "capabilities": {},
                                                   "clientInfo": {"name": "t", "version": "0"}}})
    _require(old["result"]["protocolVersion"] == LATEST_PROTOCOL_VERSION, "an unknown version gets the server's newest")
    listing = roundtrip({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {tool["name"] for tool in listing["result"]["tools"]}
    _require({"get_status", "send", "preview_send", "verify_merkle_proof"} <= names and "rpc_read" not in names,
             "the tool list is missing a tool or carries the admin tool")
    _require(all(tool["inputSchema"]["type"] == "object" and "annotations" in tool for tool in listing["result"]["tools"]),
             "a listed tool has no object input schema or no annotations")
    called = roundtrip({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "parse_amount", "arguments": {"amount_maza": "1.5"}}})
    _require(called["result"]["isError"] is False, "a successful call must not be flagged as an error")
    _require(json.loads(called["result"]["content"][0]["text"])["result"]["amount_sats"] == 150_000_000,
             "the text content of a call does not carry its answer")
    _require(called["result"]["structuredContent"]["ok"] is True,
             "the structured content of a successful call must say ok")
    # A refused tool call is a result with isError true, not a protocol error. An agent host
    # reads the envelope for the refusal; it must never have to fish it out of a thrown error.
    failed = roundtrip({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                        "params": {"name": "get_transaction", "arguments": {"txid": "ab" * 32}}})
    _require("error" not in failed and failed["result"]["isError"] is True,
             "a refused call must be a result flagged as an error, not a protocol error: %r" % (failed,))
    _require(failed["result"]["structuredContent"]["ok"] is False, "the envelope of a refusal must say not ok")
    _require(failed["result"]["structuredContent"]["error"]["code"] == "not_found",
             "the envelope of a refusal must carry the code it was refused with")
    refused = roundtrip({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                         "params": {"name": "send", "arguments": {"to_address": "x"}}})
    _require(refused["error"]["code"] == -32602, "a call without its arguments must be refused as invalid params")
    unknown = roundtrip({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "dumpprivkey"}})
    _require(unknown["error"]["code"] == -32602 and "dumpprivkey" not in unknown["error"]["message"].split("exposes")[-1],
             "an unknown tool must be refused as invalid params, naming no private-key tool")
    _require(roundtrip({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})["result"] == {"resources": []},
             "the resource list must be empty")
    _require(roundtrip({"jsonrpc": "2.0", "id": 7, "method": "no/such"})["error"]["code"] == -32601,
             "an unknown method must be refused as method not found")
    # the stdio loop itself: bytes in, bytes out
    tools2 = MazaTools(_config())
    server2 = McpStdioServer(tools2)
    stdin = io.BytesIO(b"\n".join([
        b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18",'
        b'"capabilities":{},"clientInfo":{"name":"t","version":"0"}}}',
        b"not json",
        b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
        b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_status","arguments":{}}}',
        b'[]',
    ]) + b"\n")
    stdout = io.BytesIO()
    code = server2.serve(stdin=stdin, stdout=stdout)
    lines = [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]
    _require(code == 0 and len(lines) == 4, "the stdio loop did not answer each request once: %r" % (lines,))
    _require(lines[0]["id"] == 1 and lines[1]["error"]["code"] == -32700 and lines[2]["id"] == 2,
             "the stdio loop lost an answer or answered out of order")
    _require(lines[2]["result"]["structuredContent"]["simulated"] is True and lines[3]["error"]["code"] == -32600,
             "the stdio loop's last answers are not a simulated result then an invalid request")


def check_config_guards():
    _raises(ConfigError, _config, allow_send=True)  # caps are mandatory
    _raises(ConfigError, _config, allow_send=True, max_send_maza="10", max_daily_maza="5")  # daily < per-tx
    _raises(ConfigError, _config, allow_send=True, max_send_maza="lots", max_daily_maza="5")  # not a number
    _raises(ConfigError, _config, max_daily_maza="lots")  # a cap that is set is checked whatever the switches say
    _raises(ConfigError, _config, allow_broadcast=True)  # a relay is capped like a payment: the caps are mandatory
    _raises(ConfigError, _config, allow_broadcast=True, max_send_maza="10", max_daily_maza="5")  # daily < per-tx
    _config(allow_broadcast=True, max_send_maza="10", max_daily_maza="10")  # broadcasting on its own is a valid setup
    _raises(ConfigError, _config, mode="rpc", rpc_url="http://example.com:12832")  # plain http off-loopback
    _raises(ConfigError, _config, mode="rpc", rpc_url="http://u:p@127.0.0.1:12832")  # creds in the URL
    _raises(ConfigError, _config, spend_from=(addresses.demo_address("x", "test"),))  # other network
    _raises(ConfigError, _config, mode="indexer")  # indexer mode needs a URL
    _raises(ConfigError, Config.from_env, {"MAZA_MCP_MODE": "sloppy"})
    _raises(ConfigError, Config.from_env, {"MAZA_MCP_ALLOW_BROADCAST": "maybe"})
    port_only = Config.from_env({"MAZA_MCP_RPC_PORT": "12833", "MAZA_MCP_MODE": "rpc"})
    _require(port_only.rpc_url == "http://127.0.0.1:12833", "a port alone must make the loopback URL")


def check_dollar_limits():
    """A limit stated in dollars is coins at the held price, floored at the satoshi; a pair that cannot
    be converted applies to nothing. Every number here is worked out by hand."""
    from . import limits

    coin = 100_000_000
    _require(limits.usd_units("10") == 1_000_000_000, "a count of 1e-8 USD: usd_units('10') must be 1000000000")
    # $10 at $0.0003 per MAZA is 10 / 0.0003 = 33333.3333... MAZA, cut at the satoshi
    _require(limits.usd_to_sats(limits.usd_units("10"), "0.0003") == 3_333_333_333_333,
             "$10 at $0.0003 per MAZA must be 33333.3333... MAZA, cut at the satoshi")
    # what was spent is said upwards: 150 MAZA at a quarter per 100 MAZA is exactly $0.375
    _require(limits.usd_value_up(150 * coin, "0.0025") == 37_500_000, "150 MAZA at a quarter per 100 MAZA is $0.375")
    _require(limits.usd_value_up(1, "0.0025") == 1, "one satoshi is a fraction of a cent: a cent-unit, not zero")
    _require(limits.pair("usd", "5", "20", "0.0025") == (2000 * coin, 8000 * coin),
             "$5 and $20 at $0.0025 per MAZA must be 2000 and 8000 MAZA")
    for bad in ("0", "-1", "1e3", "0.123456789", "", True, None):
        _raises(limits.LimitsError, limits.usd_units, bad)
    _require(_raises(limits.LimitsError, limits.pair, "usd", "5", "4", "0.0025") == "daily_below_payment",
             "a daily limit below the payment must be refused as daily_below_payment")
    _require(_raises(limits.LimitsError, limits.pair, "usd", "5", "20", None) == "unpriced",
             "a pair with no price must be refused as unpriced")
    # The stored file: nothing, then what was written, then - once others could write it - nothing.
    path = os.path.join(_scratch_dir(), limits.LIMITS_FILENAME)
    _require(limits.read(path) == (None, None), "a limits file that is not there must read as nothing")
    limits.write(path, "usd", "5", "20", now=7)
    stored, error = limits.read(path)
    _require(error is None and (stored["max_send"], stored["max_daily"], stored["updated"]) == ("5.00000000", "20.00000000", 7),
             "the stored limits did not read back as they were written")
    os.chmod(path, 0o644)
    stored, error = limits.read(path)
    _require(stored is None and error.code == "limits_unsafe",
             "a limits file others can write must be refused as limits_unsafe")
    # Through the server, on the demo chain: a quarter per payment and fifty cents a day.
    tools = MazaTools(_config(price_enabled=True, allow_send=True, max_send_usd="0.25", max_daily_usd="0.50"),
                      prices=_FixedPrice())
    bob = tools.backend.bob
    _expect_ok(_call(tools, "send", to_address=bob, amount_maza="50", idempotency_key="order-0001"), "a $0.125 payment")
    _expect_error(_call(tools, "send", to_address=bob, amount_maza="200", idempotency_key="order-0002"),
                  "cap_exceeded", "a $0.50 payment on a $0.25 limit")
    _expect_ok(_call(tools, "set_spend_limits", max_send_usd="1", max_daily_usd="2"), "raising the limits to $1 and $2")
    _expect_ok(_call(tools, "send", to_address=bob, amount_maza="150", idempotency_key="order-0003"),
               "a $0.375 payment once the limit is $1")
    # The same server on a price too old to convert at: refused, and the price still shown.
    old = MazaTools(_config(price_enabled=True, allow_send=True, max_send_usd="0.25", max_daily_usd="0.50"),
                    prices=_StalePrice())
    _expect_error(_call(old, "send", to_address=old.backend.bob, amount_maza="50", idempotency_key="order-0001"),
                  "limits_unpriced", "a payment on a price marked stale")
    shown = _call(old, "get_price")
    _expect_ok(shown, "a stale price is still shown")
    _require(shown["result"]["price"]["age_s"] == 3600 and shown["result"]["price"]["stale"] is True,
             "a stale price must still be shown, an hour old and marked stale: %r" % (shown,))


class _FixedPrice:
    """Stands in for the price cache: one price, held."""

    def serve(self):
        return {"price": {"usd": "0.0025", "source": "selftest", "age_s": 0, "stale": False}, "reason": "", "attempts": []}

    def snapshot(self):
        # get_price asks the price module's cache through snapshot(); the send path asks serve()
        return self.serve()


class _StalePrice(_FixedPrice):
    """The same price, an hour old and marked stale: shown, and converted at nothing."""

    def serve(self):
        quote = _FixedPrice.serve(self)
        quote["price"].update({"age_s": 3600, "stale": True})
        return quote


CHECKS = [
    ("money", check_money), ("addresses", check_addresses), ("uri", check_uri),
    ("merkle and fees", check_merkle_and_fees), ("raw transaction decoding", check_rawtx),
    ("read tools", check_read_tools), ("send, caps and ledger", check_send_and_ledger),
    ("unknown outcome", check_unknown_outcome), ("confirm step", check_confirm_step),
    ("payee list required", check_allowlist_required),
    ("one payment at a time", check_one_payment_at_a_time),
    ("protocol", check_protocol), ("configuration guards", check_config_guards),
    ("dollar limits", check_dollar_limits),
]


_ASSERTIONS_DISABLED = (
    "assertions are disabled in this interpreter (__debug__ is false, as python -O makes it): "
    "the self-test refuses to report success, so run it again without -O")


def run(verbose=False):
    """-> the list of failure strings (empty when everything passed)."""
    if not __debug__:
        return [_ASSERTIONS_DISABLED]
    failures = []
    try:
        for name, check in CHECKS:
            try:
                check()
                if verbose:
                    print("ok   %s" % name)
            except Exception as exc:  # a self-test reports, it never hides
                import traceback

                failures.append("%s: %s: %s" % (name, type(exc).__name__, exc))
                if verbose:
                    traceback.print_exc()
    finally:
        _remove_scratch()  # also when an interrupt stops the run: the machine is left as it was
    return failures


__all__ = ["run"]
