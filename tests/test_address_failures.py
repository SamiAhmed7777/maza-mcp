"""The refusals of the address module, each driven by a string an outside source publishes.

``tests/test_addresses.py`` proves that well-formed addresses are recognised. This module proves
the other half: that malformed strings are refused, and by which rule.

* The Bech32 strings are BIP-173's own test vectors, quoted verbatim from its appendix
  "Test vectors": the seven strings it lists as valid, the twelve that "are not valid Bech32"
  (with the reason it gives each) and its ten invalid segwit addresses.
* The Bech32 rules are MazaCore's, at tag 0.16.4 (``src/bech32.cpp`` lines 160-178): a
  character outside 33..126 refuses the string; lower- and upper-case letters mixed refuse it;
  the string is at most 90 characters long; the separator ``1`` must be present and must not be
  the first character; at least six characters must follow it; a character outside the alphabet
  after the separator refuses it.
* ``inspect`` answers a Bech32-shaped address that fails in one sentence, whatever the defect.

Nothing here says who controls an address: the module is structural only.
"""

import hashlib
import sys
import unittest

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])
HERE = __file__.rsplit("/tests/", 1)[0] + "/tests"
sys.path.insert(0, HERE)

from maza_mcp import addresses  # noqa: E402
import test_addresses  # noqa: E402  (the module: an imported TestCase class would run its tests again here)
from test_addresses import BIP173_BC_V0_20, MAZA_V0_20, PROGRAM_20, REFERENCE_ALPHABET  # noqa: E402

# BIP-173's Bech32 character set, as the BIP spells it.
CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def vectors(reason):
    """The BIP-173 invalid vectors that carry this reason, exactly as the BIP words it."""
    rows = [text for text, why in BIP173_INVALID if why == reason]
    assert rows, reason  # the premise of every rule test: the BIP publishes such a string
    return rows


def premises(text, separator=None):
    """The single-fault premise: range, case and length hold, and the separator's position
    satisfies `separator(pos)` (by default: after the first character, six or more after it)."""
    assert all(33 <= ord(char) <= 126 for char in text), text
    assert text.lower() == text or text.upper() == text, text
    assert len(text) <= 90, text
    assert (separator or (lambda pos: 0 < pos and pos + 7 <= len(text)))(text.rfind("1")), text


# EXTRACTED from bitcoin/bips bip-0173.mediawiki, appendix 'Test vectors' (see the module docstring).
BIP173_VALID = [  # the BIP's own list, in its order
    'A12UEL5L',  # 8 characters
    'a12uel5l',  # 8 characters
    'an83characterlonghumanreadablepartthatcontainsthenumber1andtheexcludedcharactersbio1tt5tgs',  # 90 characters
    'abcdef1qpzry9x8gf2tvdw0s3jn54khce6mua7lmqqqxw',  # 45 characters
    '11qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqc8247j',  # 90 characters
    'split1checkupstagehandshakeupstreamerranterredcaperred2y9e3w',  # 60 characters
    '?1ezyfcl',  # 8 characters
]
BIP173_INVALID = [  # (the string, the reason the BIP gives)
    (chr(0x20) + '1nwldj5', 'HRP character out of range'),
    (chr(0x7F) + '1axkwrx', 'HRP character out of range'),
    (chr(0x80) + '1eym55h', 'HRP character out of range'),
    ('an84characterslonghumanreadablepartthatcontainsthenumber1andtheexcludedcharactersbio1569pvx',
     'overall max length exceeded'),
    ('pzry9x0s0muk', 'No separator character'),
    ('1pzry9x0s0muk', 'Empty HRP'),
    ('x1b4n0q5v', 'Invalid data character'),
    ('li1dgmt3', 'Too short checksum'),
    ('de1lg7wt' + chr(0xFF), 'Invalid character in checksum'),
    ('A1G7SGD8', 'checksum calculated with uppercase form of HRP'),
    ('10a06t8', 'empty HRP'),
    ('1qzzfhee', 'empty HRP'),
]
BIP173_INVALID_SEGWIT = [  # (the address, the reason the BIP gives)
    ('tc1qw508d6qejxtdg4y5r3zarvary0c5xw7kg3g4ty', 'Invalid human-readable part'),
    ('bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t5', 'Invalid checksum'),
    ('BC13W508D6QEJXTDG4Y5R3ZARVARY0C5XW7KN40WF2', 'Invalid witness version'),
    ('bc1rw5uspcuh', 'Invalid program length'),
    ('bc10w508d6qejxtdg4y5r3zarvary0c5xw7kw508d6qejxtdg4y5r3zarvary0c5xw7kw5rljs90', 'Invalid program length'),
    ('BC1QR508D6QEJXTDG4Y5R3ZARVARYV98GJ9P', 'Invalid program length for witness version 0 (per BIP141)'),
    ('tb1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3q0sL5k7', 'Mixed case'),
    ('bc1zw508d6qejxtdg4y5r3zarvaryvqyzf3du', 'zero padding of more than 4 bits'),
    ('tb1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3pjxtptv', 'Non-zero padding in 8-to-5 conversion'),
    ('bc1gmk9yu', 'Empty data section'),
]


class Bech32ValidVectorsTests(unittest.TestCase):

    def test_the_strings_bip173_lists_as_valid_decode_into_their_own_parts(self):
        for text in BIP173_VALID:
            decoded = addresses.bech32_decode(text)
            self.assertIsNotNone(decoded, text)
            separator = text.rfind("1")
            hrp, data = decoded
            self.assertEqual((hrp, "".join(CHARSET[value] for value in data)),
                             (text[:separator].lower(), text[separator + 1:-6].lower()), text)


class Bech32InvalidVectorsTests(unittest.TestCase):
    """One test per rule of MazaCore's ``bech32.cpp``, each on the vectors the BIP gives it."""

    def refused(self, text):
        with self.subTest(text=text):
            self.assertTrue(only_one_rule_can_refuse(text))
            self.assertIsNone(addresses.bech32_decode(text), text)

    def test_every_string_bip173_lists_as_invalid_is_refused(self):
        for text, reason in BIP173_INVALID:
            with self.subTest(reason):
                self.assertIsNone(addresses.bech32_decode(text), text)

    def test_a_character_outside_the_printable_range_is_refused(self):  # line 163
        for text in vectors("HRP character out of range") + vectors("Invalid character in checksum"):
            with self.subTest(text=text):
                self.assertIsNone(addresses.bech32_decode(text), text)

    def test_a_string_over_90_characters_is_refused_and_one_of_90_is_not(self):  # line 169
        (too_long,) = vectors("overall max length exceeded")
        longest = max(BIP173_VALID, key=len)
        self.assertEqual((len(too_long), len(longest)), (91, 90))
        self.assertIsNone(addresses.bech32_decode(too_long))
        self.assertIsNotNone(addresses.bech32_decode(longest))

    def test_a_string_with_no_separator_is_refused(self):  # line 169
        for text in vectors("No separator character"):
            premises(text, lambda pos: pos == -1)
            self.assertIsNone(addresses.bech32_decode(text), text)

    def test_a_separator_in_first_position_is_refused(self):  # line 169
        for text in vectors("Empty HRP") + vectors("empty HRP"):
            with self.subTest(text=text):
                premises(text, lambda pos: pos == 0)
                self.assertIsNone(addresses.bech32_decode(text), text)

    def test_a_checksum_under_six_characters_is_refused(self):  # line 169
        for text in vectors("Too short checksum"):
            premises(text, lambda pos: 0 < pos and pos + 7 > len(text))
            self.assertIsNone(addresses.bech32_decode(text), text)

    def test_a_character_outside_the_alphabet_is_refused(self):  # lines 175-177
        for text in vectors("Invalid data character"):
            premises(text)
            self.assertIsNone(addresses.bech32_decode(text), text)

    def test_a_checksum_computed_for_the_wrong_case_is_refused(self):  # the checksum itself
        for text in vectors("checksum calculated with uppercase form of HRP"):
            premises(text)
            self.assertIsNone(addresses.bech32_decode(text), text)


class SegwitRuleTests(unittest.TestCase):
    """``decode_segwit_address`` after the prefix, on BIP-173's own invalid segwit addresses. Each
    address is given the prefix it carries, so only the rules after the prefix can refuse it."""

    def test_bip173_s_invalid_segwit_addresses_decode_to_nothing(self):
        for text, reason in BIP173_INVALID_SEGWIT:
            if reason == "Invalid human-readable part":
                continue  # refused only for the prefix it is asked about: the next test
            with self.subTest(reason):
                if reason not in ("Invalid checksum", "Mixed case"):
                    self.assertIsNotNone(addresses.bech32_decode(text), text)  # the checksum holds
                self.assertIsNone(addresses.decode_segwit_address(text[:text.rfind("1")].lower(), text), text)

    def test_an_address_is_refused_for_a_prefix_that_is_not_its_own(self):
        (foreign,) = [text for text, reason in BIP173_INVALID_SEGWIT if reason == "Invalid human-readable part"]
        cut = lambda text: text[text.rfind("1") + 1:-6]  # the program's words, without prefix or checksum
        self.assertEqual(cut(foreign), cut(BIP173_BC_V0_20))  # the same 20-byte program the BIP publishes for bc1...
        self.assertEqual(addresses.decode_segwit_address("bc", foreign), None)
        self.assertEqual(addresses.decode_segwit_address("tc", foreign), (0, list(PROGRAM_20)))


class ConvertBitsTests(unittest.TestCase):
    """``_convertbits``, the regrouping every segwit address goes through, on words written out in
    binary: a word that does not fit its width, and what becomes of bits left over."""

    def test_a_word_that_does_not_fit_its_width_is_refused(self):  # line 108
        self.assertIsNone(addresses._convertbits([0b100000], 5, 8, False))
        self.assertIsNone(addresses._convertbits([-1], 5, 8, False))

    def test_eight_bits_into_five_bit_words_are_padded_with_zeros(self):  # lines 115-116
        self.assertEqual(addresses._convertbits([0b11111111], 8, 5, True), [0b11111, 0b11100])
        self.assertIsNone(addresses._convertbits([0b11111111], 8, 5, False))  # the three bits left over are set
        self.assertEqual(addresses._convertbits([0b11111000], 8, 5, False), [0b11111])  # left over: three zeros

    def test_five_bit_words_into_bytes_keep_whole_bytes_only(self):  # line 118
        # fifteen bits: one byte, then seven bits are left over (too many to be padding)
        self.assertEqual(addresses._convertbits([0, 0, 0], 5, 8, False), None)
        self.assertEqual(addresses._convertbits([0, 0, 0], 5, 8, True), [0, 0])
        # twenty-five bits: three bytes, then one bit; kept when it is padding, refused when set
        self.assertEqual(addresses._convertbits([0, 0, 0, 0, 0], 5, 8, False), [0, 0, 0])
        self.assertIsNone(addresses._convertbits([0, 0, 0, 0, 1], 5, 8, False))
        self.assertEqual(addresses._convertbits([0, 0, 0, 0, 1], 5, 8, True), [0, 0, 0, 0b10000000])


class Base58CheckEdgeTests(unittest.TestCase):

    def test_an_empty_or_non_string_address_is_refused_as_empty(self):  # lines 43-44
        for text in ("", None, b"", 5):
            with self.subTest(repr=text), self.assertRaises(ValueError) as refused:
                addresses.base58check_decode(text)
            self.assertEqual(str(refused.exception), "empty address")

    def test_each_leading_zero_byte_is_written_as_a_leading_one(self):  # lines 77-82
        for zeroes, expected in ((0, ""), (1, "1"), (2, "11")):
            with self.subTest(zeroes=zeroes):
                payload = bytes(zeroes) + bytes(range(1, 21 - zeroes))
                body = bytes([0]) + payload
                checksum = hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4]
                number = int.from_bytes(body + checksum, "big")
                digits = ""
                while number:
                    number, digit = divmod(number, 58)
                    digits = REFERENCE_ALPHABET[digit] + digits
                text = addresses.base58check_encode(0, payload)
                self.assertEqual(text, "1" * (1 + zeroes) + digits)  # the version byte is zero too
                self.assertEqual(addresses.base58check_decode(text), (0, payload))


class InspectRefusalTests(unittest.TestCase):
    REASON = "not a valid bech32 address for maza / tmaza / rmaza"

    def refused(self, text):
        report = addresses.inspect(text)
        self.assertEqual(sorted(report), ["address", "kind", "network", "reason", "valid", "witness_version"])
        self.assertEqual(report["address"], text)
        return (report["valid"], report["kind"], report["network"], report["witness_version"], report["reason"])

    def test_a_bech32_shaped_address_with_a_wrong_checksum_is_refused_in_one_sentence(self):  # line 190
        corrupted = MAZA_V0_20[:-1] + ("q" if MAZA_V0_20[-1] != "q" else "p")
        self.assertIsNone(addresses.bech32_decode(corrupted))  # the premise
        self.assertIsNone(addresses.decode_segwit_address("maza", corrupted))
        self.assertEqual(self.refused(corrupted), (False, None, None, None, self.REASON))

    def test_a_bech32_shaped_address_in_mixed_case_is_refused_in_one_sentence(self):
        upper = MAZA_V0_20.upper()
        mixed = upper[:10] + upper[10].lower() + upper[11:]
        self.assertIsNone(addresses.bech32_decode(mixed))  # the premise
        self.assertEqual(self.refused(mixed), (False, None, None, None, self.REASON))

    def test_a_bech32_shaped_address_whose_program_breaks_a_segwit_rule_is_refused_in_one_sentence(self):
        for version, length in ((0, 19), (0, 33), (17, 2)):  # not a 20- or 32-byte v0 program; a version over 16
            with self.subTest((version, length)):
                text = test_addresses.Bech32Tests._program_of(version, length)
                # the shared helper writes v0 with Bech32 and v1..16 with Bech32m; a version over 16
                # is written Bech32m too, so the premise is that its checksum holds under that constant
                constant = addresses._BECH32_CONST if version == 0 else addresses._BECH32M_CONST
                self.assertIsNotNone(addresses.bech32_decode(text, constant))  # the checksum holds
                self.assertEqual(self.refused(text), (False, None, None, None, self.REASON))

    def test_a_bech32_shaped_string_with_another_chain_s_prefix_is_named_by_that_prefix(self):
        # A Bech32 checksum covers the prefix, so this is not a valid address of any chain: it is
        # the shape an outside source publishes for another coin. It was read as base58 and
        # reported as "invalid base58check: bad checksum" (a review of 2026-11-29).
        for foreign in ("xmaza1" + MAZA_V0_20[5:], ("XMAZA1" + MAZA_V0_20[5:]).upper()):
            with self.subTest(foreign[:6]):
                report = addresses.inspect(foreign)
                self.assertEqual((report["valid"], report["kind"], report["network"]), (False, None, None))
                self.assertEqual(report["reason"], "bech32 prefix 'xmaza' is not one of maza / tmaza / rmaza")

    def test_where_the_bech32_shape_is_not_met_no_chain_is_named(self):
        # The rule names a chain only for the shape BIP-173 describes; everywhere else the base58
        # reason stands, so a string is not guessed into being another chain's address.
        silent = ("1" + "q" * 8,      # the separator is the first character: there is no prefix
                  "bc1qqq",           # fewer than six characters after the separator
                  "b7c1qqqqqqqq",     # a prefix that is not letters
                  "bc1oqqqqqqqq",     # a character after the separator outside the Bech32 alphabet
                  "ltc1qqq1qqqqqq")   # a second separator inside what would be the data
        for text in silent:
            with self.subTest(text):
                report = addresses.inspect(text)
                self.assertEqual((report["valid"], report["kind"]), (False, None))
                self.assertTrue(report["reason"].startswith("invalid base58check"), report["reason"])

    def test_a_string_that_is_not_bech32_shaped_is_still_read_as_base58(self):
        broken = "M" + "a" * 33  # no separator: not the shape of the rule above
        self.assertTrue(addresses.inspect(broken)["reason"].startswith("invalid base58check"))
        # and a MAZA address - base58 or bech32 - is never taken for a foreign one
        self.assertTrue(addresses.inspect(addresses.base58check_encode(50, PROGRAM_20))["valid"])
        self.assertTrue(addresses.inspect(MAZA_V0_20)["valid"])


# The BIP-173 rule each invalid vector breaks, named as this module names it. The decoder checks
# them in this order: printable range, mixed case, length, separator present, prefix non-empty,
# at least six checksum characters, alphabet, checksum. A vector the BIP labels by where the
# defect sits in the checksum (0xFF) is refused here by the earlier printable-range rule.
RULE_OF_BIP_REASON = {
    "HRP character out of range": "character outside the printable range",
    "overall max length exceeded": "string longer than 90 characters",
    "No separator character": "no separator character",
    "Empty HRP": "empty human-readable part",
    "empty HRP": "empty human-readable part",
    "Invalid data character": "character outside the bech32 alphabet",
    "Too short checksum": "fewer than six checksum characters",
    "Invalid character in checksum": "character outside the printable range",
    "checksum calculated with uppercase form of HRP": "checksum does not verify",
}


class Bech32RuleDiagnosisTests(unittest.TestCase):
    """The rule that refuses each BIP-173 vector, asserted DIRECTLY.

    Refusing a string is half the claim; the other half is that the module refuses it for the
    reason the BIP gives. ``bech32_problem`` names that rule, and every vector is checked
    against the rule its own label states - so a decoder that refused everything for one
    accidental reason could not pass this class.
    """

    def problem(self, text):
        problem = getattr(addresses, "bech32_problem", None)
        if problem is None:
            raise AssertionError("the module exposes no bech32_problem(): the rule that refuses a "
                                 "string cannot be asserted directly")
        return problem(text)

    def test_every_invalid_vector_is_refused_by_the_rule_the_bip_names(self):
        for text, reason in BIP173_INVALID:
            with self.subTest(reason):
                self.assertEqual(self.problem(text), RULE_OF_BIP_REASON[reason], repr(text))
                self.assertIsNone(addresses.bech32_decode(text), text)  # and the decoder agrees

    def test_every_valid_vector_breaks_no_rule(self):
        for text in BIP173_VALID:
            with self.subTest(text=text):
                self.assertIsNone(self.problem(text))
                self.assertIsNotNone(addresses.bech32_decode(text))

    def test_the_checksum_rule_is_the_polymod_and_not_a_rejection_of_everything(self):
        # one character changed in the checksum: the only rule broken is the checksum itself
        corrupted = MAZA_V0_20[:-1] + ("q" if MAZA_V0_20[-1] != "q" else "p")
        self.assertEqual(self.problem(corrupted), "checksum does not verify")
        self.assertIsNone(self.problem(MAZA_V0_20))


class AddressSourceCitationTests(unittest.TestCase):
    """The parameters are cited from a source a reader can fetch and check.

    ``addresses.py`` names MazaCore's ``src/chainparams.cpp`` at tag 0.16.4, commit 03e8f72, lines
    175-181, 305-311 and 410-416. Those lines (read at the tag: ``git show
    0.16.4:src/chainparams.cpp``) carry exactly the values asserted below, so the citation is
    reproducible without trusting this tree: the test reads the citation out of the module and
    pins the values the cited lines state.
    """

    def source(self):
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(addresses.__file__))),
                            "maza_mcp", "addresses.py")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_the_module_cites_the_tag_commit_and_lines_it_is_checked_against(self):
        text = self.source()
        for needle in ("0.16.4", "03e8f72", "175-181", "305-311", "410-416"):
            self.assertIn(needle, text)

    def test_the_cited_lines_state_the_parameters_the_table_holds(self):
        # verbatim from `git show 0.16.4:src/chainparams.cpp`, at the cited line numbers
        cited = {
            "main": {"p2pkh": 50, "p2sh": 9, "hrp": "maza"},
            "test": {"p2pkh": 88, "p2sh": 188, "hrp": "tmaza"},
            "regtest": {"p2pkh": 140, "p2sh": 19, "hrp": "rmaza"},
        }
        self.assertEqual(addresses.NETWORKS, cited)
        # and the decoder maps each version byte to exactly that network, one at a time
        for network, params in cited.items():
            for kind, version in (("p2pkh", params["p2pkh"]), ("p2sh", params["p2sh"])):
                address = addresses.base58check_encode(version, PROGRAM_20)
                report = addresses.inspect(address)
                self.assertEqual((report["valid"], report["kind"], report["network"]),
                                 (True, kind, network), (network, kind))


if __name__ == "__main__":
    unittest.main()
