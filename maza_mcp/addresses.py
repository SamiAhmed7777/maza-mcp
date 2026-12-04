"""Address inspection for MAZA, inherited from MazaCore's chain parameters.

Source of truth: MazaCore src/chainparams.cpp at tag 0.16.4 (commit 03e8f72,
lines 175-181, 305-311 and 410-416; the same parameters at v0.16.3). The
citation is reproducible from a MazaCore checkout:

    git show 0.16.4:src/chainparams.cpp | sed -n '175,181p;305,311p;410,416p'

and those lines carry exactly the values in NETWORKS below (tests/test_address_failures.py,
``AddressSourceCitationTests``, reads the citation out of this docstring and pins the values).

    main     base58Prefixes[PUBKEY_ADDRESS] = 50   (addresses start "M")
             base58Prefixes[SCRIPT_ADDRESS] = 9    bech32_hrp = "maza"
    test     88 / 188                               bech32_hrp = "tmaza"
    regtest  140 / 19                               bech32_hrp = "rmaza"

Base58Check uses a DOUBLE SHA-256 checksum (Bitcoin-family rule). Bech32 is decoded
structurally: BIP-173 for a witness version 0 program and BIP-350 (Bech32m) for
versions 1..16. The live mainnet node of 2026-12-02 (MazaCore 0.16.4, read-only check)
reports the softforks bip34, bip66 and bip65 and carries no segwit entry in
``getblockchaininfo``; this module therefore asserts no activation state, only that the
encodings are well formed.

This module is structural only: it says whether an address is WELL-FORMED
and which network it belongs to. It never says an address belongs to anyone.
The node's ``validateaddress`` adds wallet knowledge on top of it.
"""

import hashlib

PUBKEY_ADDRESS = "p2pkh"
SCRIPT_ADDRESS = "p2sh"
BECH32 = "bech32"

# network -> {"p2pkh": version byte, "p2sh": version byte, "hrp": bech32}
NETWORKS = {
    "main": {"p2pkh": 50, "p2sh": 9, "hrp": "maza"},
    "test": {"p2pkh": 88, "p2sh": 188, "hrp": "tmaza"},
    "regtest": {"p2pkh": 140, "p2sh": 19, "hrp": "rmaza"},
}

_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32_CONST = 1
_BECH32M_CONST = 0x2BC830A3  # BIP-350: the checksum for witness versions 1..16


def _double_sha256(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def base58check_decode(text):
    """-> (version_byte, payload_bytes); ValueError on bad checksum/chars."""
    if not isinstance(text, str) or not text:
        raise ValueError("empty address")
    num = 0
    for char in text:
        idx = _B58_ALPHABET.find(char)
        if idx < 0:
            raise ValueError("invalid base58 character")
        num = num * 58 + idx
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big")
    pad = 0
    for char in text:
        if char == "1":
            pad += 1
        else:
            break
    raw = b"\x00" * pad + raw
    if len(raw) < 5:
        raise ValueError("too short")
    body, checksum = raw[:-4], raw[-4:]
    if _double_sha256(body)[:4] != checksum:
        raise ValueError("bad checksum")
    return body[0], body[1:]


def base58check_encode(version, payload):
    """The inverse of base58check_decode (used by the demo backend and tests)."""
    raw = bytes([version]) + payload
    raw += _double_sha256(raw)[:4]
    num = int.from_bytes(raw, "big")
    out = []
    while num > 0:
        num, rem = divmod(num, 58)
        out.append(_B58_ALPHABET[rem])
    pad = 0
    for byte in raw:
        if byte == 0:
            pad += 1
        else:
            break
    return "1" * pad + "".join(reversed(out))


def _bech32_polymod(values):
    generator = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for value in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ value
        for i in range(5):
            chk ^= generator[i] if ((top >> i) & 1) else 0
    return chk


def _bech32_hrp_expand(hrp):
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data, frombits, tobits, pad=True):
    acc = 0
    bits = 0
    ret = []
    maxv = (1 << tobits) - 1
    max_acc = (1 << (frombits + tobits - 1)) - 1
    for value in data:
        if value < 0 or (value >> frombits):
            return None
        acc = ((acc << frombits) | value) & max_acc
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad:
        if bits:
            ret.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or ((acc << (tobits - bits)) & maxv):
        return None
    return ret


def bech32_decode(text, constant=_BECH32_CONST):
    """-> (hrp, data-without-checksum) or None. The checksum ``constant`` is 1 for Bech32
    (BIP-173, witness v0) and 0x2bc830a3 for Bech32m (BIP-350, witness v1..16)."""
    if len(text) > 90 or any(ord(char) < 33 or ord(char) > 126 for char in text):
        return None
    if text.lower() != text and text.upper() != text:
        return None
    text = text.lower()
    pos = text.rfind("1")
    if pos < 1 or pos + 7 > len(text):
        return None
    if not all(char in _BECH32_CHARSET for char in text[pos + 1:]):
        return None
    hrp = text[:pos]
    data = [_BECH32_CHARSET.find(char) for char in text[pos + 1:]]
    if _bech32_polymod(_bech32_hrp_expand(hrp) + data) != constant:
        return None
    return hrp, data[:-6]


def bech32_problem(text, constant=_BECH32_CONST):
    """The rule that refuses ``text`` as Bech32, named, or None when no rule does.

    ``bech32_decode`` answers only "decoded or not"; this names the rule, so a caller (and a
    test) can say WHY a string was refused instead of inferring it. The rules are BIP-173's,
    checked in the decoder's own order: printable range, mixed case, length, separator present,
    prefix non-empty, at least six checksum characters, alphabet, checksum. ``constant`` is the
    checksum the encoding must carry: 1 for Bech32 (witness version 0), 0x2bc830a3 for Bech32m
    (versions 1..16).
    """
    if not isinstance(text, str):
        return "not a string"
    if any(ord(char) < 33 or ord(char) > 126 for char in text):
        return "character outside the printable range"
    if len(text) > 90:
        return "string longer than 90 characters"
    if text.lower() != text and text.upper() != text:
        return "mixed case"
    text = text.lower()
    pos = text.rfind("1")
    if pos < 0:
        return "no separator character"
    if pos == 0:
        return "empty human-readable part"
    if pos + 7 > len(text):
        return "fewer than six checksum characters"
    if not all(char in _BECH32_CHARSET for char in text[pos + 1:]):
        return "character outside the bech32 alphabet"
    hrp = text[:pos]
    data = [_BECH32_CHARSET.find(char) for char in text[pos + 1:]]
    if _bech32_polymod(_bech32_hrp_expand(hrp) + data) != constant:
        return "checksum does not verify"
    return None


def decode_segwit_address(hrp, text):
    """-> (witness_version, program_bytes) or None.

    BIP-173 for witness version 0 and BIP-350 for versions 1..16: a v0 program is encoded with
    the Bech32 checksum and a v1+ program with Bech32m, and neither checksum is accepted for the
    other version. (A v1+ address carrying the legacy Bech32 checksum is the encoding BIP-350
    forbids: it is refused here, not read as a well-formed address.)"""
    decoded = bech32_decode(text, _BECH32_CONST)
    if decoded is not None:
        hrp_got, data = decoded
        if hrp_got == hrp and data and data[0] == 0:
            converted = _convertbits(data[1:], 5, 8, False)
            if converted is None or len(converted) not in (20, 32):
                return None
            return 0, converted
    decoded = bech32_decode(text, _BECH32M_CONST)
    if decoded is None:
        return None
    hrp_got, data = decoded
    if hrp_got != hrp or not data or data[0] == 0 or data[0] > 16:
        return None
    converted = _convertbits(data[1:], 5, 8, False)
    if converted is None or len(converted) < 2 or len(converted) > 40:
        return None
    return data[0], converted


def _foreign_bech32_prefix(address):
    """Why a string another chain publishes is not a MAZA address, or ``None``.

    Read only after base58check refused the string, so no MAZA address is ever taken for
    one. A Bech32 string is a prefix, a separator ``1`` that is not its first character, and
    at least six characters of the Bech32 alphabet after it (BIP-173); its checksum covers
    the prefix, so another chain's string fails for MAZA on that alone. The prefix has to be
    letters: a chain is named by a word (``bc``, ``tb``, ``ltc``), and the two alphabets share
    so many characters that a base58 string can otherwise look the part by chance.
    """
    folded = address.lower()
    separator = folded.rfind("1")
    if separator < 1 or len(folded) - separator - 1 < 6:
        return None
    if not all("a" <= char <= "z" for char in folded[:separator]):
        return None
    if not all(char in _BECH32_CHARSET for char in folded[separator + 1:]):
        return None
    return "bech32 prefix %r is not one of maza / tmaza / rmaza" % folded[:separator]


def inspect(address):
    """Structural report for an address string.

    -> {"address", "valid", "kind", "network", "witness_version", "reason"}
    ``network`` names the chain the address is encoded for (main / test /
    regtest). A valid address on the WRONG network is still ``valid`` but
    ``network`` differs - the caller decides whether that is acceptable.
    """
    report = {
        "address": address,
        "valid": False,
        "kind": None,
        "network": None,
        "witness_version": None,
        "reason": None,
    }
    if not isinstance(address, str) or not address:
        report["reason"] = "address is empty or not a string"
        return report
    if len(address) > 90:
        report["reason"] = "address is longer than 90 characters"
        return report
    if any(ord(char) < 33 or ord(char) > 126 for char in address):
        report["reason"] = "address contains whitespace or non-printable characters"
        return report
    if address.lower().startswith(("maza1", "tmaza1", "rmaza1")):
        for network, params in NETWORKS.items():
            decoded = decode_segwit_address(params["hrp"], address)
            if decoded is not None:
                report.update(valid=True, kind=BECH32, network=network, witness_version=decoded[0])
                return report
        report["reason"] = "not a valid bech32 address for maza / tmaza / rmaza"
        return report
    try:
        version, payload = base58check_decode(address)
    except ValueError as exc:
        report["reason"] = _foreign_bech32_prefix(address) or "invalid base58check: %s" % exc
        return report
    if len(payload) != 20:
        report["reason"] = "payload is %d bytes, expected 20" % len(payload)
        return report
    for network, params in NETWORKS.items():
        if version == params["p2pkh"]:
            report.update(valid=True, kind=PUBKEY_ADDRESS, network=network)
            return report
        if version == params["p2sh"]:
            report.update(valid=True, kind=SCRIPT_ADDRESS, network=network)
            return report
    report["reason"] = "unknown version byte %d (not a MAZA address)" % version
    return report


def demo_address(seed, network="main"):
    """A well-formed, deterministic address for the demo backend.

    Derived from sha256(seed): valid on ``network`` by construction and with
    no chance of colliding with a funded real address (the payload is a hash
    of a demo label, not a public-key hash anyone holds keys for).
    """
    payload = hashlib.sha256(b"maza-mcp-demo:" + seed.encode("utf-8")).digest()[:20]
    return base58check_encode(NETWORKS[network]["p2pkh"], payload)
