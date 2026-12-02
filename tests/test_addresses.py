"""Address inspection: what makes a string a well-formed MAZA address.

Expected values come from three places a reader can check:

* MazaCore's chain parameters at tag 0.16.4 (``src/chainparams.cpp`` lines
  175-181, 305-311 and 410-416): version bytes 50 / 9 on main, 88 / 188 on
  test and 140 / 19 on regtest; Bech32 prefixes ``maza``, ``tmaza``,
  ``rmaza``.
* the three ``bc1...`` addresses BIP-173 itself publishes for its witness
  programs (decoded here with the module's decoder against the ``bc``
  prefix, which no MAZA address uses).
* a ten-line reference Base58Check encoder written out below, so that the
  module is compared with something other than itself.

The module is structural: it says whether an address is well-formed and
which chain it is encoded for. It says nothing about who controls it.
"""

import hashlib
import random
import sys
import unittest

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from maza_mcp import addresses  # noqa: E402

# The witness programs BIP-173 uses in its own test vectors.
PROGRAM_20 = bytes.fromhex("751e76e8199196d454941c45d1b3a323f1433bd6")
PROGRAM_32 = bytes.fromhex("1863143c14c5166804bd19203356da136c985678cd4d27a1b8c6329604903262")

# Published by BIP-173, verbatim.
BIP173_BC_V0_20 = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"
BIP173_BC_V0_32 = "bc1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3qccfmv3"
BIP173_BC_V0_20_UPPER = "BC1QW508D6QEJXTDG4Y5R3ZARVARY0C5XW7KV8F3T4"

# The same programs, encoded by the BIP-173 reference encoder (segwit_addr.py)
# for the three MAZA prefixes. An encoder is not part of this package, so the
# strings are given as they were produced.
MAZA_V0_20 = "maza1qw508d6qejxtdg4y5r3zarvary0c5xw7kz8c4up"
MAZA_V0_32 = "maza1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3qv4tgt6"
MAZA_V1_20 = "maza1pw508d6qejxtdg4y5r3zarvary0c5xw7kfe0732"
TMAZA_V0_20 = "tmaza1qw508d6qejxtdg4y5r3zarvary0c5xw7k6u22km"
TMAZA_V0_32 = "tmaza1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3qn5ltv3"
RMAZA_V0_20 = "rmaza1qw508d6qejxtdg4y5r3zarvary0c5xw7kypxf6n"

REFERENCE_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def reference_base58check(version, payload):
    """Base58Check as Bitcoin defines it: version, payload, first 4 bytes of a
    double SHA-256, then the number in base 58 (no leading zero here: every
    MAZA version byte is non-zero)."""
    body = bytes([version]) + payload
    checksum = hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4]
    number = int.from_bytes(body + checksum, "big")
    text = ""
    while number:
        number, digit = divmod(number, 58)
        text = REFERENCE_ALPHABET[digit] + text
    return text


class ReferenceEncoderTests(unittest.TestCase):
    def test_the_module_encodes_what_the_reference_encoder_encodes(self):
        for version in (50, 9, 88, 188, 140, 19):
            for payload in (bytes(range(20)), bytes(20), b"\xff" * 20, hashlib.sha256(b"x").digest()):
                self.assertEqual(addresses.base58check_encode(version, payload), reference_base58check(version, payload))

    def test_the_network_table_is_mazacore_s_chain_parameters(self):
        self.assertEqual(addresses.NETWORKS["main"], {"p2pkh": 50, "p2sh": 9, "hrp": "maza"})
        self.assertEqual(addresses.NETWORKS["test"], {"p2pkh": 88, "p2sh": 188, "hrp": "tmaza"})
        self.assertEqual(addresses.NETWORKS["regtest"], {"p2pkh": 140, "p2sh": 19, "hrp": "rmaza"})


class Bech32Tests(unittest.TestCase):
    def test_the_three_addresses_bip173_publishes_decode(self):
        for text, program in ((BIP173_BC_V0_20, PROGRAM_20), (BIP173_BC_V0_32, PROGRAM_32), (BIP173_BC_V0_20_UPPER, PROGRAM_20)):
            version, decoded = addresses.decode_segwit_address("bc", text)  # the program comes back as a list of byte values
            self.assertEqual((version, bytes(decoded)), (0, program), text)

    def test_each_prefix_names_its_own_network(self):
        table = [
            (MAZA_V0_20, "main", 0), (MAZA_V0_32, "main", 0), (MAZA_V1_20, "main", 1),
            (MAZA_V0_20.upper(), "main", 0),
            (TMAZA_V0_20, "test", 0), (TMAZA_V0_32, "test", 0), (RMAZA_V0_20, "regtest", 0),
        ]
        for text, network, version in table:
            report = addresses.inspect(text)
            self.assertTrue(report["valid"], text)
            self.assertEqual((report["kind"], report["network"], report["witness_version"]), ("bech32", network, version), text)

    @staticmethod
    def _program_of(version, length):
        """Encode (version, a program of ``length`` zero bytes) with the
        BIP-173 reference checksum so that only the length can be at fault."""
        charset = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"

        def polymod(values):
            generator = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
            check = 1
            for value in values:
                top = check >> 25
                check = (check & 0x1FFFFFF) << 5 ^ value
                for i in range(5):
                    check ^= generator[i] if ((top >> i) & 1) else 0
            return check

        data = [version]
        acc = bits = 0
        for byte in bytes(length):
            acc = (acc << 8) | byte
            bits += 8
            while bits >= 5:
                bits -= 5
                data.append((acc >> bits) & 31)
        if bits:
            data.append((acc << (5 - bits)) & 31)
        hrp = "maza"
        expanded = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
        check = polymod(expanded + data + [0] * 6) ^ 1
        checksum = [(check >> 5 * (5 - i)) & 31 for i in range(6)]
        return hrp + "1" + "".join(charset[d] for d in data + checksum)

    def test_every_length_the_rule_allows_and_one_on_each_side(self):
        for version, length, accepted in ((0, 20, True), (0, 32, True), (0, 19, False), (0, 33, False), (0, 40, False),
                                          (1, 20, True), (1, 32, True), (1, 40, True), (1, 41, False), (16, 2, True), (17, 2, False)):
            decoded = addresses.decode_segwit_address("maza", self._program_of(version, length))
            self.assertEqual(decoded is not None, accepted, (version, length))

    def test_a_mixed_case_or_bad_checksum_or_foreign_prefix_is_refused(self):
        # one lower-case letter in an otherwise upper-case address: the checksum still
        # verifies once the text is folded, so only the single-case rule can refuse it
        upper = MAZA_V0_20.upper()
        self.assertIsNotNone(addresses.bech32_decode(upper))
        self.assertIsNone(addresses.bech32_decode(upper[:10] + upper[10].lower() + upper[11:]))
        self.assertIsNone(addresses.bech32_decode(MAZA_V0_20[:6] + "A" + MAZA_V0_20[7:]))
        self.assertIsNone(addresses.bech32_decode(MAZA_V0_20[:-1] + ("q" if MAZA_V0_20[-1] != "q" else "p")))
        self.assertIsNone(addresses.decode_segwit_address("maza", BIP173_BC_V0_20))


class InspectTests(unittest.TestCase):
    PAYLOAD = bytes(range(20))

    def test_base58_addresses_are_valid_on_their_own_network(self):
        main_p2pkh = reference_base58check(50, self.PAYLOAD)
        report = addresses.inspect(main_p2pkh)
        self.assertEqual((report["valid"], report["kind"], report["network"], report["reason"]), (True, "p2pkh", "main", None))
        self.assertEqual(report["address"], main_p2pkh)
        for version, kind, network in ((9, "p2sh", "main"), (88, "p2pkh", "test"), (188, "p2sh", "test"),
                                       (140, "p2pkh", "regtest"), (19, "p2sh", "regtest")):
            report = addresses.inspect(reference_base58check(version, self.PAYLOAD))
            self.assertEqual((report["valid"], report["kind"], report["network"]), (True, kind, network))

    def test_a_valid_address_of_another_coin_is_refused_as_not_maza(self):
        # the well-known Bitcoin example address (version byte 0)
        report = addresses.inspect("1BgGZ9tcN4rm9KBzDn7KprQz87SZ26SAMH")
        self.assertFalse(report["valid"])
        self.assertEqual(report["reason"], "unknown version byte 0 (not a MAZA address)")

    def test_a_corrupted_checksum_is_refused(self):
        good = reference_base58check(50, self.PAYLOAD)
        report = addresses.inspect(good[:-1] + ("1" if good[-1] != "1" else "2"))
        self.assertFalse(report["valid"])
        self.assertIn("bad checksum", report["reason"])

    def test_empty_non_string_whitespace_and_payload_shapes_are_refused(self):
        for value, fragment in (("", "empty"), (None, "empty"), (42, "empty"),
                                (MAZA_V0_20[:10] + " " + MAZA_V0_20[10:], "whitespace"),
                                (MAZA_V0_20 + "\n", "whitespace")):
            report = addresses.inspect(value)
            self.assertFalse(report["valid"], value)
            self.assertIn(fragment, report["reason"])
        # a 21-byte payload passes the checksum and is still not an address
        long_payload = reference_base58check(50, bytes(21))
        report = addresses.inspect(long_payload)
        self.assertFalse(report["valid"])
        self.assertEqual(report["reason"], "payload is 21 bytes, expected 20")

    def test_an_address_over_90_characters_is_refused_and_the_length_is_named(self):
        report = addresses.inspect("M" + "a" * 90)
        self.assertFalse(report["valid"])
        self.assertIn("longer than 90", report["reason"])

    def test_a_base58_address_never_starts_the_way_a_bech32_one_does(self):
        """``inspect`` tries Bech32 first for anything that starts like one.
        That order is safe: every main-net pay-to-public-key-hash address
        starts with ``M`` and a digit or a capital letter, and no base58 form
        on any of the three networks starts with m, t or r."""
        rng = random.Random(1)
        for _ in range(300):
            p2pkh = addresses.base58check_encode(50, rng.randbytes(20))
            self.assertTrue(p2pkh[0] == "M" and p2pkh[1] in "123456789ABCDEFGHJKLMNPQRSTUVWXYZ", p2pkh)
            for version in (9, 88, 188, 140, 19):
                self.assertNotIn(addresses.base58check_encode(version, rng.randbytes(20))[0].lower(), "mtr")

    def test_demo_addresses_are_well_formed_deterministic_and_not_real_keys(self):
        for network in ("main", "test", "regtest"):
            first = addresses.demo_address("unit-test", network)
            self.assertEqual(first, addresses.demo_address("unit-test", network))
            report = addresses.inspect(first)
            self.assertEqual((report["valid"], report["kind"], report["network"]), (True, "p2pkh", network))
            self.assertNotEqual(first, addresses.demo_address("unit-test-2", network))
        # the payload is a hash of the label, so it is the same 20 bytes the
        # module's docstring describes, whichever network encodes it
        self.assertEqual(
            addresses.base58check_decode(addresses.demo_address("unit-test", "main"))[1],
            hashlib.sha256(b"maza-mcp-demo:unit-test").digest()[:20])


if __name__ == "__main__":
    unittest.main()
