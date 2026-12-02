"""The stand-ins the mazad backend test modules share: a node that answers from a script and
records every call, the transactions it builds in bytes as a real daemon measures them, the
chain's fee arithmetic written out, and the error helpers.  Not a test module: unittest's
discovery collects files named test_*.py only.

``test_mazad_wallet.py`` holds the wallet path, ``test_mazad_restricted.py`` the restricted
build, ``test_mazad_chain.py`` the chain reads, ``test_mazad_reads.py`` the wallet's reports, the
relay and the admin paths."""

from maza_mcp import fees
from maza_mcp.backends import BackendError, NotFound
from maza_mcp.backends.mazad import MazadBackend
from maza_mcp.jsonrpc import Amount, JsonRpcClient, RpcError, RpcTransportError

COIN = 100000000
FALLBACK_PER_KB = 10000        # 0.00010000 MAZA per kB: what a node with no estimate is asked for
RELAY_PER_KB = 1000            # 0.00001000 MAZA per kB: below it a transaction is not relayed
DUST_RELAY_PER_KB = 3000       # 0.00030000 MAZA per kB: the dust threshold is 3x the relay fee
HEADER, INPUT, OUTPUT = 10, 148, 34   # version + counts + locktime, a signed P2PKH input, a P2PKH output
DUST = DUST_RELAY_PER_KB * (OUTPUT + INPUT) // 1000          # 546
ESTIMATED_PER_KB = 100000      # the scripted node's estimate: 0.00100000 MAZA per kB

# The transactions the scripted node builds, in bytes, as the daemon measures them.
OUTPOINT, SEQUENCE = 36, 4          # transaction hash + output number; the sequence number
SCRIPT_SIG = 1 + 71 + 1 + 1 + 33    # push, a DER signature, its sighash byte, push, a compressed public key
RAW_INPUT = OUTPOINT + 1 + SEQUENCE                    # 41: an empty scriptSig is its length byte alone
SIGNED_INPUT = OUTPOINT + 1 + SCRIPT_SIG + SEQUENCE    # 148
OUTPUT_BYTES = 8 + 1 + 25           # value, script length, a P2PKH script

PAYEE, FROM, OTHER, CHANGE = "payee-address-b", "payee-address-a", "payee-address-c", "change-address"

# getnettotals exactly as a MazaCore 0.16.4 node answers it: a read-only capture from a live
# mainnet node (2026-12-01), with nothing added and nothing renamed. ``maza-cli help getnettotals``
# names these four fields and no others: totalbytesrecv, totalbytessent, timemillis ("Current UNIX
# time in milliseconds") and uploadtarget. There is no per-peer timeoffset here - timeoffset is a
# getpeerinfo field (seconds) and getnetworkinfo reports the node's own (seconds) - so a mapping
# that reads any other key reports nulls against this answer.
GETNETTOTALS = {
    "totalbytesrecv": 32301437, "totalbytessent": 15781862, "timemillis": 1796170247561,
    "uploadtarget": {"timeframe": 86400, "target": 0, "target_reached": False,
                     "serve_historical_blocks": True, "bytes_left_in_cycle": 0, "time_left_in_cycle": 0},
}
WALLET = {"walletname": "wallet", "balance": 1.5, "unconfirmed_balance": 0.0, "immature_balance": 0.0,
          "txcount": 3, "keypoolsize": 90}
NO_ESTIMATE = {"errors": ["Insufficient data or no feerate found"], "blocks": 0}
SILENCE = RpcTransportError("connection_reset")


def chain_fee(per_kb, size):
    """CFeeRate::GetFee: rate * size / 1000, the fraction cut off."""
    return per_kb * size // 1000


def fee_for(size, per_kb=None):
    """What a ``size``-byte transaction pays: the estimate's rate, else the fallback's; and at
    least the relay minimum."""
    fee = chain_fee(per_kb if per_kb else FALLBACK_PER_KB, size)
    return max(fee, chain_fee(RELAY_PER_KB, size))


def estimated_size(inputs, outputs):
    return HEADER + INPUT * inputs + OUTPUT * outputs


DEFAULT_TXID = "aa" * 32            # the coin the scripted node lists
SEQUENCE_BYTES = b"\xff" * 4        # SEQUENCE_FINAL, what createrawtransaction writes
OUTPUT_FILL = 0x04                  # every byte of the outputs the build writes


def varint(count):
    """The transaction format's compact size: one byte below 253, else 253 and two little-endian bytes."""
    return bytes([count]) if count < 253 else b"\xfd" + count.to_bytes(2, "little")


def outpoints(inputs):
    """The previous outputs a build spends, as the wire writes them: the transaction hash
    little-endian, then the output number. ``inputs`` is a count (that many of the default coin)
    or the list of {"txid", "vout"} rows the backend handed to createrawtransaction."""
    rows = [{"txid": DEFAULT_TXID, "vout": 0}] * inputs if isinstance(inputs, int) else list(inputs)
    return [bytes.fromhex(row["txid"])[::-1] + int(row["vout"]).to_bytes(4, "little") for row in rows]


def output_record(fill=OUTPUT_FILL):
    """One P2PKH-sized output record, every byte ``fill``: an 8-byte value, the 25-byte script's
    length, the 25-byte script."""
    return bytes([fill]) * 8 + b"\x19" + bytes([fill]) * 25


def outputs_section(outputs, fill=OUTPUT_FILL):
    """``outputs`` records behind their count: what the build writes between its inputs and its
    locktime."""
    return varint(outputs) + output_record(fill) * outputs


def distinct_outputs(count, first=0x10):
    """``count`` P2PKH-sized records, each filled differently, so that a reordered or substituted
    output is visible in the bytes."""
    return b"".join(output_record(first + index) for index in range(count))


def raw_tx(inputs, outputs, records=None):
    """What createrawtransaction answers for ``inputs`` outpoints and ``outputs`` P2PKH outputs:
    version | input count | inputs with an empty scriptSig | output count | outputs | locktime.
    ``records`` replaces the output bytes with records of the same size."""
    prevouts = outpoints(inputs)
    section = outputs_section(outputs) if records is None else varint(outputs) + records
    body = (b"\x01" * 4 + varint(len(prevouts))
            + b"".join(prevout + b"\x00" + SEQUENCE_BYTES for prevout in prevouts)
            + section + b"\x05" * 4)
    return body.hex()


def signed_tx(inputs, outputs, extra=0, script_sig=None, payload=None, witness=None, trailing=b"",
              sequence=SEQUENCE_BYTES, locktime=0x05050505):
    """The same transaction after signing: each input carries a ``SCRIPT_SIG``-byte scriptSig plus
    ``extra`` bytes. The outputs are where they were.

    The keyword arguments are the shapes an answer can take that is NOT a signature of the built
    payment: ``script_sig`` replaces the signature bytes, ``payload`` replaces the whole output
    section (its count and its records), ``witness`` adds a marker, a flag and one item list per
    input, ``trailing`` appends bytes after the locktime, and ``sequence``/``locktime`` rewrite
    fields that signing leaves alone."""
    plain = (script_sig is None and payload is None and witness is None and not trailing
             and sequence == SEQUENCE_BYTES and locktime == 0x05050505)
    prevouts = outpoints(inputs)
    if script_sig is None:
        script_sig = b"\xab" * (SCRIPT_SIG + extra - (2 if SCRIPT_SIG + extra >= 253 else 0))
    body = b"\x01" * 4 + (b"\x00\x01" if witness is not None else b"")
    body += varint(len(prevouts)) + b"".join(
        prevout + varint(len(script_sig)) + script_sig + sequence for prevout in prevouts)
    body += outputs_section(outputs) if payload is None else payload
    if witness is not None:
        body += b"".join(varint(len(items)) + b"".join(varint(len(item)) + item for item in items)
                         for items in witness)
    body += locktime.to_bytes(4, "little") + trailing
    if plain:
        assert len(body) == estimated_size(len(prevouts), outputs) + len(prevouts) * extra
    return body.hex()


def coin(sats, address=FROM, txid="aa", **changes):
    """A listunspent row. The node reports amounts as JSON numbers in MAZA."""
    row = {"txid": txid * 32, "vout": 0, "address": address, "account": "", "scriptPubKey": "",
           "amount": sats / COIN, "confirmations": 6, "spendable": True, "solvable": True, "safe": True}
    row.update(changes)
    return row


def signer(sizes):
    """A signrawtransaction handler whose signed transaction is ``sizes(inputs, outputs, attempt)``
    bytes long (attempt counts from 1)."""

    def sign(node, raw):
        inputs = node.inputs_built
        extra = sizes(inputs, node.outputs_built, len(node.calls_to("signrawtransaction"))) - estimated_size(
            inputs, node.outputs_built)
        assert extra >= 0, "a signature shorter than the transaction it signs"
        return {"hex": signed_tx(node.inputs_list, node.outputs_built, extra), "complete": True}
    return sign


def as_estimated(inputs, outputs, attempt):
    """A node that signs to exactly the estimated size."""
    return estimated_size(inputs, outputs)


def create_raw(node, inputs, outputs):
    node.inputs_built = len(inputs)
    node.inputs_list = [dict(row) for row in inputs]
    node.outputs_built = len(outputs)
    return raw_tx(inputs, len(outputs))


class Node:
    """A mazad that answers from a script: ``{method: answer}``, where an answer is a value, a
    callable ``handler(node, *params)`` or an exception to raise. A method without an entry
    answers with the daemon's own 'method not found' error. Records every call."""

    def __init__(self, **script):
        self.script = script
        self.calls = []
        self.outputs_built = 0
        self.inputs_built = 0
        self.inputs_list = []

    def call(self, method, *params):
        self.calls.append((method, params))
        if method not in self.script:
            raise RpcError(-32601, "Method not found")
        answer = self.script[method]
        if isinstance(answer, Exception):
            raise answer
        return answer(self, *params) if callable(answer) else answer

    def methods(self):
        return [method for method, _ in self.calls]

    def calls_to(self, method):
        return [params for name, params in self.calls if name == method]


def script(**changes):
    """A loaded wallet, the node's fee estimate, one 0.00200000 coin at FROM, a signer that signs
    to the estimated size, and a relay that answers with a transaction id."""
    table = {
        "getwalletinfo": WALLET, "listaccounts": {"": 1.5}, "listaddressgroupings": [],
        "listunspent": lambda node, *params: [coin(200000)],
        "estimatesmartfee": {"feerate": ESTIMATED_PER_KB / COIN, "blocks": 6},
        "createrawtransaction": create_raw,
        "signrawtransaction": signer(as_estimated),
        "sendrawtransaction": lambda node, raw: "cd" * 32,
    }
    table.update(changes)
    return table


def diagnostics_script(**changes):
    """Everything diagnostics() asks for, with sixty peers, and the node's answers in the shapes
    the daemon gives them (see GETNETTOTALS)."""
    peer = {"addr": "peer", "inbound": False, "version": 70015, "subver": "/MazaCore:0.16.4/",
            "startingheight": 10, "synced_blocks": 9, "synced_headers": 10, "pingtime": 0.25, "banscore": 0,
            "conntime": 5, "bytessent": 7, "bytesrecv": 8, "whitelisted": True}
    table = script(getpeerinfo=[dict(peer, addr="peer-%d" % number) for number in range(60)],
                   getnettotals=dict(GETNETTOTALS),
                   getnetworkinfo={"relayfee": 0.00001, "timeoffset": 0}, getmempoolinfo={"mempoolminfee": 0.00001},
                   uptime=12)
    table.update(changes)
    return table


def backend(node, **fields):
    return MazadBackend(url="http://127.0.0.1:1", rpc=node, network="main", **fields)


def outputs_of(node):
    """The output maps handed to createrawtransaction, one per build attempt."""
    return [dict(outputs) for _, outputs in node.calls_to("createrawtransaction")]


def main_address():
    """A valid main-network P2PKH address, built by the module's encoder (test_addresses.py checks
    that encoder against a reference one) so that no address is typed into this tree. Version
    byte 50 is the main network's P2PKH prefix (chainparams.cpp)."""
    from maza_mcp import addresses

    return addresses.base58check_encode(50, bytes(range(20)))


def error_of(callable_):
    try:
        callable_()
    except BackendError as exc:
        return exc
    raise AssertionError("the call was not refused")
