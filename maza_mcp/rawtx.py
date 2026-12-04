"""Decode a signed raw transaction WITHOUT a node, a key or a network.

Used by ``broadcast_tx`` so that an operator's caps apply to a raw
transaction exactly as to a built one: the gross value of the outputs is
compared with the caps before anything is relayed, and by the restricted
build of the mazad backend, which compares the transaction the node signed
with the one it built field by field (``decode_full``). Nothing here
verifies signatures (only the daemon can) and nothing here spends.

The layout is Bitcoin's, which Maza shares: version(4) | [segwit marker
00 + flag 01] | input count | inputs | output count | outputs |
[witnesses] | locktime(4). Every read is bounds-checked, every compact size
must be written in the shortest form (serialize.h ReadCompactSize refuses
the others), and the decoded stream must end exactly at the last byte.
"""

from .addresses import NETWORKS, base58check_encode

MAX_INPUTS = 100_000
MAX_OUTPUTS = 100_000
MAX_SCRIPT = 10_000
MAX_WITNESS_ITEMS = 100  # a segwit input carries 2-3 (a P2WSH script witness a few dozen at most)
MAX_HEX_CHARS = 4_000_000

# What decode() reports. decode_full() reports these and the rest of the layout.
DECODED = ("version", "locktime", "has_witness", "n_inputs", "size", "outputs", "output_total_sats")


class RawTxError(ValueError):
    """The string is not a well-formed serialized transaction."""


def _need(data, pos, count, what):
    if pos + count > len(data):
        raise RawTxError("transaction ends inside %s (need %d bytes at offset %d, have %d)"
                         % (what, count, pos, len(data) - pos))


def _varint(data, pos, what):
    _need(data, pos, 1, what)
    first = data[pos]
    pos += 1
    if first < 0xFD:
        return first, pos
    width = {0xFD: 2, 0xFE: 4, 0xFF: 8}[first]
    _need(data, pos, width, what)
    value = int.from_bytes(data[pos:pos + width], "little")
    # serialize.h ReadCompactSize: a size is written in the shortest form that holds it, and
    # anything longer is refused as non-canonical (so a transaction has one encoding, not many).
    if value < {0xFD: 0xFD, 0xFE: 0x10000, 0xFF: 0x100000000}[first]:
        raise RawTxError("%s is not a canonical compact size (%d written in %d bytes)"
                         % (what, value, width + 1))
    return value, pos + width


def _classify(script, network):
    """(script_type, address-or-None) for an output's scriptPubKey."""
    size = len(script)
    if (size == 25 and script[0] == 0x76 and script[1] == 0xA9 and script[2] == 20 and script[23] == 0x88
            and script[24] == 0xAC):  # OP_DUP OP_HASH160 <20 bytes> OP_EQUALVERIFY OP_CHECKSIG
        return "p2pkh", base58check_encode(NETWORKS[network]["p2pkh"], script[3:23])
    if size == 23 and script[0] == 0xA9 and script[1] == 20 and script[22] == 0x87:  # OP_HASH160 <20> OP_EQUAL
        return "p2sh", base58check_encode(NETWORKS[network]["p2sh"], script[2:22])
    if size == 22 and script[0] == 0x00 and script[1] == 20:
        return "p2wpkh", None
    if size == 34 and script[0] == 0x00 and script[1] == 32:
        return "p2wsh", None
    if size >= 1 and script[0] == 0x6A:
        return "nulldata", None
    return "other", None


def _parse(raw_hex, network, max_money_sats):
    """-> the whole record: decode()'s fields, every input's outpoint, sequence number and
    scriptSig, and every output's scriptPubKey. With ``max_money_sats``, an output above it and
    a running total above it are refused, as the daemon's CheckTransaction refuses them."""
    if not isinstance(raw_hex, str):
        raise RawTxError("raw_tx_hex must be a string")
    text = raw_hex.strip()
    if len(text) < 60 or len(text) > MAX_HEX_CHARS or len(text) % 2:
        raise RawTxError("raw_tx_hex must be an even-length hex string of a serialized transaction")
    try:
        data = bytes.fromhex(text)
    except ValueError:
        raise RawTxError("raw_tx_hex is not hexadecimal")
    _need(data, 0, 4, "version")
    version = int.from_bytes(data[0:4], "little")
    pos = 4
    has_witness = False
    if data[pos:pos + 2] == b"\x00\x01":
        has_witness = True
        pos += 2
    n_inputs, pos = _varint(data, pos, "input count")
    if n_inputs > MAX_INPUTS:
        raise RawTxError("input count %d is absurd" % n_inputs)
    if n_inputs == 0:
        raise RawTxError("transaction has no inputs")
    inputs = []
    for index in range(n_inputs):
        _need(data, pos, 36, "input %d's previous output" % index)
        prevout = data[pos:pos + 36]
        pos += 36
        script_len, pos = _varint(data, pos, "input %d's scriptSig length" % index)
        if script_len > MAX_SCRIPT:
            raise RawTxError("input %d's scriptSig is absurdly long" % index)
        _need(data, pos, script_len + 4, "input %d" % index)
        script_sig = data[pos:pos + script_len]
        pos += script_len
        sequence = int.from_bytes(data[pos:pos + 4], "little")
        pos += 4  # scriptSig + sequence
        inputs.append({"n": index, "txid": prevout[0:32][::-1].hex(),
                       "vout": int.from_bytes(prevout[32:36], "little"),
                       "sequence": sequence, "script_sig": script_sig.hex()})
    n_outputs, pos = _varint(data, pos, "output count")
    if n_outputs > MAX_OUTPUTS:
        raise RawTxError("output count %d is absurd" % n_outputs)
    if n_outputs == 0:
        raise RawTxError("transaction has no outputs")
    outputs = []
    scripts = []
    total = 0
    for index in range(n_outputs):
        _need(data, pos, 8, "output %d's value" % index)
        value = int.from_bytes(data[pos:pos + 8], "little")
        pos += 8
        script_len, pos = _varint(data, pos, "output %d's script length" % index)
        if script_len > MAX_SCRIPT:
            raise RawTxError("output %d's script is absurdly long" % index)
        _need(data, pos, script_len, "output %d's script" % index)
        script = data[pos:pos + script_len]
        pos += script_len
        kind, address = _classify(script, network)
        if max_money_sats is not None and value > max_money_sats:
            raise RawTxError("output %d claims more than the whole money supply" % index)
        total += value
        if max_money_sats is not None and total > max_money_sats:
            raise RawTxError("outputs total %d sats, more than the whole money supply (%d)" % (total, max_money_sats))
        outputs.append({"n": index, "value_sats": value, "script_type": kind, "address": address})
        scripts.append(script.hex())
    witnesses = []
    if has_witness:
        for index in range(n_inputs):
            items, pos = _varint(data, pos, "input %d's witness item count" % index)
            if items > MAX_WITNESS_ITEMS:
                raise RawTxError("input %d's witness item count %d is absurd (max %d)"
                                 % (index, items, MAX_WITNESS_ITEMS))
            collected = []
            for item in range(items):
                item_len, pos = _varint(data, pos, "witness item length")
                if item_len > MAX_SCRIPT:
                    raise RawTxError("witness item is absurdly long")
                _need(data, pos, item_len, "witness item")
                collected.append(data[pos:pos + item_len].hex())
                pos += item_len
            witnesses.append(collected)
    else:
        # A legacy transaction has no witness: every input's list is empty, so a comparison of the
        # two forms reads the same field rather than a missing one.
        witnesses = [[] for _ in range(n_inputs)]
    for entry, items in zip(inputs, witnesses):
        entry["witness"] = items
    _need(data, pos, 4, "locktime")
    locktime = int.from_bytes(data[pos:pos + 4], "little")
    pos += 4
    if pos != len(data):
        raise RawTxError("%d trailing bytes after the transaction" % (len(data) - pos))
    return {
        "version": version,
        "locktime": locktime,
        "has_witness": has_witness,
        "n_inputs": n_inputs,
        "size": len(data),
        "outputs": outputs,
        "output_total_sats": total,
        "inputs": inputs,
        "output_scripts": scripts,
    }


def decode(raw_hex, network="main", max_money_sats=None):
    """-> {version, locktime, has_witness, n_inputs, outputs, output_total_sats}.
    ``outputs`` is a list of {n, value_sats, script_type, address}. With
    ``max_money_sats``, an output above it and a running total above it are refused, as
    the daemon's CheckTransaction refuses them."""
    record = _parse(raw_hex, network, max_money_sats)
    return {key: record[key] for key in DECODED}


def decode_full(raw_hex, network="main"):
    """decode()'s fields and the rest of the layout: ``inputs`` is a list of {n, txid, vout,
    sequence, script_sig, witness} - the hash in the order an address is written, not the wire's,
    and ``witness`` the hex of that input's witness items in wire order (an empty list for a
    legacy input) - and ``output_scripts`` the hex of each output's scriptPubKey, in output order.
    This is what a field-by-field comparison of two transactions reads, so two transactions that
    differ only in their witness data do not compare equal."""
    return _parse(raw_hex, network, None)


__all__ = ["RawTxError", "decode", "decode_full"]
