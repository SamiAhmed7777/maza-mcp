#!/usr/bin/env python3
"""Regenerate the anonymized indexer fixtures in this directory.

A maintainer's script (the test suite loads its masking functions, and
never runs main()):

    python3 tests/fixtures/indexer/_generate.py https://your-indexer.example/indexer
    python3 tests/fixtures/indexer/_generate.py --scrub-existing

The first form needs network access. Captures live answers for /health,
/api/v0/stats, a recent block, its first transaction, its proof, an
address, a search by height and a 404, then MASKS them: every address
becomes M<33 x's derivative>, every 64-hex value becomes a same-length
placeholder, and so is everything a raw transaction's hex carries inside
its bytes (output programs, previous-output ids, signatures). Numbers
(heights, amounts, counts) stay as the chain reported them: they are
public chain facts, not private data. The fixtures freeze the API's SHAPE
so the backend's expectations can be checked offline; they are not a
chain snapshot.

The second form needs no network: it applies the same masks to the
fixtures already on disk and names each file that changed.
"""

import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

PLACEHOLDER_ID = b"\xab" * 32  # the id _mask writes for every 64-hex value
PLACEHOLDER_20 = bytes(range(20))
PLACEHOLDER_32 = bytes(range(32))
MIN_HEX_BYTES = 20
MAX_COUNT = 100_000
MAX_SCRIPT = 10_000
MAX_WITNESS_ITEM = 100_000


class ScrubError(ValueError):
    """The string is not exactly one serialized transaction; nothing is kept of it."""


def _get(base, path, timeout=45):
    request = urllib.request.Request(base.rstrip("/") + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def _mask(value):
    """Mask one string: addresses and 64-hex ids never survive into a fixture."""
    if isinstance(value, str):
        if len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower()):
            return "ab" * 32
        if 26 <= len(value) <= 90 and not value.lower().startswith("0x") and value[:1].isalpha() \
                and all(c.isalnum() for c in value):
            return "M" + "F" * 33
        return value
    if isinstance(value, list):
        return [_mask(item) for item in value]
    if isinstance(value, dict):
        return {key: _mask(item) for key, item in value.items()}
    return value


def _take(data, pos, count, what):
    """(start, end) of the next ``count`` bytes, or ScrubError if they are not all there."""
    if pos + count > len(data):
        raise ScrubError("transaction ends inside %s" % what)
    return pos, pos + count


def _count(data, pos, what):
    start, pos = _take(data, pos, 1, what)
    first = data[start]
    if first < 0xFD:
        return first, pos
    start, pos = _take(data, pos, {0xFD: 2, 0xFE: 4, 0xFF: 8}[first], what)
    return int.from_bytes(data[start:pos], "little"), pos


def _blank_program(script):
    """An output script with its program replaced by a placeholder of the same size.
    P2PKH, P2SH, P2WPKH and P2WSH keep their shape; any other script keeps its first
    byte (OP_RETURN stays nulldata) and loses the rest."""
    size = len(script)
    if size == 25 and script[:3] == b"\x76\xa9\x14" and script[23:] == b"\x88\xac":
        return b"\x76\xa9\x14" + PLACEHOLDER_20 + b"\x88\xac"
    if size == 23 and script[:2] == b"\xa9\x14" and script[22:] == b"\x87":
        return b"\xa9\x14" + PLACEHOLDER_20 + b"\x87"
    if size == 22 and script[:2] == b"\x00\x14":
        return b"\x00\x14" + PLACEHOLDER_20
    if size == 34 and script[:2] == b"\x00\x20":
        return b"\x00\x20" + PLACEHOLDER_32
    return script[:1] + bytes(size - 1) if size else script  # an empty script stays empty


def scrub_tx_hex(raw_hex):
    """A copy of one serialized transaction with every identifying byte replaced.

    Kept byte for byte, so the copy has the same length: the version, the counts,
    each input's output index and sequence, each output's value, every length and
    the locktime. Replaced in place: an input's previous-output id by PLACEHOLDER_ID
    (a coinbase's null id stays null), every scriptSig and witness item by zero
    bytes, and every output program by _blank_program. Raises ScrubError unless the
    string is exactly one transaction of the layout Maza shares with Bitcoin:
    version(4) | [marker 00 + flag 01] | input count | inputs | output count |
    outputs | [witnesses] | locktime(4).
    """
    try:
        data = bytearray(bytes.fromhex(raw_hex))
    except (TypeError, ValueError):
        raise ScrubError("not a hex string")
    _start, pos = _take(data, 0, 4, "version")
    has_witness = data[pos:pos + 2] == b"\x00\x01"
    pos += 2 if has_witness else 0
    n_inputs, pos = _count(data, pos, "input count")
    if not 0 < n_inputs <= MAX_COUNT:
        raise ScrubError("input count %d" % n_inputs)
    for index in range(n_inputs):
        start, pos = _take(data, pos, 32, "input %d's previous output id" % index)
        if any(data[start:pos]):
            data[start:pos] = PLACEHOLDER_ID
        _start, pos = _take(data, pos, 4, "input %d's output index" % index)
        length, pos = _count(data, pos, "input %d's scriptSig length" % index)
        if length > MAX_SCRIPT:
            raise ScrubError("input %d's scriptSig is absurdly long" % index)
        start, pos = _take(data, pos, length, "input %d's scriptSig" % index)
        data[start:pos] = bytes(length)
        _start, pos = _take(data, pos, 4, "input %d's sequence" % index)
    n_outputs, pos = _count(data, pos, "output count")
    if not 0 < n_outputs <= MAX_COUNT:
        raise ScrubError("output count %d" % n_outputs)
    for index in range(n_outputs):
        _start, pos = _take(data, pos, 8, "output %d's value" % index)
        length, pos = _count(data, pos, "output %d's script length" % index)
        if length > MAX_SCRIPT:
            raise ScrubError("output %d's script is absurdly long" % index)
        start, pos = _take(data, pos, length, "output %d's script" % index)
        data[start:pos] = _blank_program(bytes(data[start:pos]))
    if has_witness:
        for index in range(n_inputs):
            items, pos = _count(data, pos, "witness %d's item count" % index)
            if items > MAX_COUNT:
                raise ScrubError("witness %d has an absurd item count" % index)
            for _ in range(items):
                length, pos = _count(data, pos, "witness %d's item length" % index)
                if length > MAX_WITNESS_ITEM:
                    raise ScrubError("witness %d has an absurdly long item" % index)
                start, pos = _take(data, pos, length, "witness %d's item" % index)
                data[start:pos] = bytes(length)
    _start, pos = _take(data, pos, 4, "locktime")
    if pos != len(data):
        raise ScrubError("%d bytes follow the transaction" % (len(data) - pos))
    return bytes(data).hex()


def _is_hex(value):
    """Bytes written in hex: MIN_HEX_BYTES or more, with a letter among them (a run of
    digits alone is a number, and is left as it is)."""
    return (isinstance(value, str) and len(value) >= 2 * MIN_HEX_BYTES and len(value) % 2 == 0
            and any(c in "abcdef" for c in value.lower())
            and all(c in "0123456789abcdef" for c in value.lower()))


def _drop_hex(value):
    """_mask's output with the bytes the text scan cannot see removed: a hex string (see
    _is_hex) is either one transaction (scrub_tx_hex's copy of it) or a run of bytes with
    no meaning left (zeroed, same length). A 64-hex id is _mask's placeholder already."""
    if isinstance(value, str) and _is_hex(value):
        if value == "ab" * 32:
            return value
        try:
            return scrub_tx_hex(value)
        except ScrubError:
            return "00" * (len(value) // 2)
    if isinstance(value, list):
        return [_drop_hex(item) for item in value]
    if isinstance(value, dict):
        return {key: _drop_hex(item) for key, item in value.items()}
    return value


def anonymize(payload):
    """What a fixture may hold: _mask (addresses, then ids), then the hex."""
    return _drop_hex(_mask(payload))


def main(base):
    status, health = _get(base, "/health")
    height = health["height"] - 6
    _status, stats = _get(base, "/api/v0/stats")
    _status, block = _get(base, "/api/v0/block/%d" % height)
    txid = block["txids"][0]
    _status, tx = _get(base, "/api/v0/tx/%s" % txid)
    _status, proof = _get(base, "/api/v0/proof/%d/%s" % (height, txid))
    address = next((entry for out in tx.get("vout") or [] for entry in out.get("addresses") or []), None)
    try:
        _status, address_info = _get(base, "/api/v0/address/%s" % address) if address else (200, {})
    except Exception as exc:  # a busy pool address can time out: an older, quieter tx is tried
        print("address lookup slow (%s); trying an older block's tx" % type(exc).__name__)
        _status, old_block = _get(base, "/api/v0/block/%d" % (height - 5000))
        old_txid = old_block["txids"][0]
        _status, old_tx = _get(base, "/api/v0/tx/%s" % old_txid)
        address = next((entry for out in old_tx.get("vout") or [] for entry in out.get("addresses") or []), None)
        _status, address_info = _get(base, "/api/v0/address/%s" % address) if address else (200, {})
    _status, search = _get(base, "/api/v0/search?q=%d" % height)
    try:
        _get(base, "/api/v0/tx/" + "ab" * 32)
        not_found = {"error": "expected 404 here"}
    except urllib.error.HTTPError as exc:
        not_found = {"http_status": exc.code, "body": exc.read().decode("utf-8", "replace")[:200]}

    for name in write({"health": health, "stats": stats, "block": block, "tx": tx, "proof": proof,
                       "address": address_info, "search_block": search, "tx_404": not_found}):
        print("wrote", name + ".json")


def masked_text(payload):
    """A capture as a fixture keeps it: the masks applied, as one stable JSON text."""
    return json.dumps(anonymize(payload), indent=1, sort_keys=True)


def write(payloads, directory=HERE):
    """Mask every capture and write it to ``directory``; -> the names written.

    No capture is exempt: what a fixture may keep is decided by the masks alone, not by
    which file it lands in.
    """
    written = []
    for name, payload in payloads.items():
        with open(os.path.join(directory, name + ".json"), "w", encoding="utf-8") as handle:
            handle.write(masked_text(payload))
        written.append(name)
    return written


def rescrub():
    """Apply the masks to the fixtures on disk; name each file that changed."""
    for name in sorted(os.listdir(HERE)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(HERE, name)
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        after = masked_text(json.loads(before))
        if after != before:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(after)
            print("rescrubbed", name)


if __name__ == "__main__":
    if sys.argv[1:] == ["--scrub-existing"]:
        rescrub()
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else "https://your-indexer.example/indexer")
