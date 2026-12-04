"""Decoding a raw transaction without a node, so that caps can be applied to
a transaction the server did not build.

Every transaction here is assembled byte by byte in the test from the layout
Maza shares with Bitcoin, so the expected values come from the construction
and not from the decoder under test:

    version(4) | [marker 00 + flag 01] | input count | inputs |
    output count | outputs | [witnesses] | locktime(4)
"""

import sys
import unittest

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from maza_mcp import addresses, rawtx  # noqa: E402
from maza_mcp.money import MAX_MONEY_SATS  # noqa: E402

HASH20 = bytes(range(20))
P2PKH_SCRIPT = b"\x76\xa9\x14" + HASH20 + b"\x88\xac"
P2SH_SCRIPT = b"\xa9\x14" + bytes(range(20, 40)) + b"\x87"
P2WPKH_SCRIPT = b"\x00\x14" + HASH20
P2WSH_SCRIPT = b"\x00\x20" + bytes(32)
OP_RETURN_SCRIPT = b"\x6a\x04data"
P2PKH_ADDRESS = addresses.base58check_encode(50, HASH20)
P2SH_ADDRESS = addresses.base58check_encode(9, bytes(range(20, 40)))


def varint(count):
    if count < 0xFD:
        return bytes([count])
    if count <= 0xFFFF:
        return b"\xfd" + count.to_bytes(2, "little")
    if count <= 0xFFFFFFFF:
        return b"\xfe" + count.to_bytes(4, "little")
    return b"\xff" + count.to_bytes(8, "little")


def an_input(script_sig=b""):
    return bytes(32) + (0xFFFFFFFF).to_bytes(4, "little") + varint(len(script_sig)) + script_sig + (0xFFFFFFFF).to_bytes(4, "little")


def an_output(value, script):
    return value.to_bytes(8, "little") + varint(len(script)) + script


def a_transaction(outputs, inputs=1, witnesses=None, locktime=0, version=1):
    data = version.to_bytes(4, "little")
    if witnesses is not None:
        data += b"\x00\x01"
    data += varint(inputs) + an_input() * inputs
    data += varint(len(outputs)) + b"".join(an_output(value, script) for value, script in outputs)
    if witnesses is not None:
        for items in witnesses:
            data += varint(len(items)) + b"".join(varint(len(item)) + item for item in items)
    return data + locktime.to_bytes(4, "little")


PAYMENT = a_transaction([(10_000_000, P2PKH_SCRIPT), (5_000_000, P2SH_SCRIPT)])
SEGWIT_PAYMENT = a_transaction([(10_000_000, P2WPKH_SCRIPT)], witnesses=[[b"\x30" * 71, b"\x21" + bytes(33)]])


def decoded(data, **limits):
    """rawtx.decode for a transaction the decoder is expected to accept. A refusal fails the test
    by assertion, naming the refusal, instead of erroring it."""
    try:
        return rawtx.decode(data, **limits)
    except rawtx.RawTxError as exc:
        raise AssertionError("the decoder refused a transaction in range: %s" % exc) from exc


class DecodeTests(unittest.TestCase):
    def test_a_one_in_two_out_payment(self):
        decoded = rawtx.decode(PAYMENT.hex())
        self.assertEqual(rawtx.decode("  %s\n" % PAYMENT.hex()), decoded)  # space around the text is ignored
        self.assertEqual((decoded["version"], decoded["locktime"], decoded["has_witness"]), (1, 0, False))
        self.assertEqual((decoded["n_inputs"], decoded["size"]), (1, len(PAYMENT)))
        self.assertEqual(decoded["output_total_sats"], 15_000_000)
        self.assertEqual(decoded["outputs"], [
            {"n": 0, "value_sats": 10_000_000, "script_type": "p2pkh", "address": P2PKH_ADDRESS},
            {"n": 1, "value_sats": 5_000_000, "script_type": "p2sh", "address": P2SH_ADDRESS},
        ])

    def test_each_script_class_the_decoder_names(self):
        decoded = rawtx.decode(a_transaction([(1, P2PKH_SCRIPT), (2, P2SH_SCRIPT), (3, P2WPKH_SCRIPT), (4, P2WSH_SCRIPT),
                                              (5, OP_RETURN_SCRIPT), (6, b"\x51")]).hex())
        self.assertEqual([(o["script_type"], o["address"]) for o in decoded["outputs"]],
                         [("p2pkh", P2PKH_ADDRESS), ("p2sh", P2SH_ADDRESS), ("p2wpkh", None), ("p2wsh", None), ("nulldata", None), ("other", None)])
        self.assertEqual([o["value_sats"] for o in decoded["outputs"]], [1, 2, 3, 4, 5, 6])

    def test_a_transaction_with_witnesses(self):
        decoded = rawtx.decode(SEGWIT_PAYMENT.hex())
        self.assertEqual((decoded["has_witness"], decoded["n_inputs"], decoded["size"]), (True, 1, len(SEGWIT_PAYMENT)))
        self.assertEqual(decoded["outputs"][0]["script_type"], "p2wpkh")
        two_inputs = a_transaction([(1, P2PKH_SCRIPT)], inputs=2, witnesses=[[b"\x30" * 71], []], locktime=500_000, version=2)
        decoded = rawtx.decode(two_inputs.hex())
        self.assertEqual((decoded["has_witness"], decoded["n_inputs"], decoded["locktime"], decoded["version"], decoded["size"]),
                         (True, 2, 500_000, 2, len(two_inputs)))

    def test_the_total_is_the_gross_value_of_the_outputs(self):
        # the figure the operator's caps are compared with
        decoded = rawtx.decode(a_transaction([(MAX_MONEY_SATS // 3, P2PKH_SCRIPT), (MAX_MONEY_SATS // 3, P2SH_SCRIPT)]).hex())
        self.assertEqual(decoded["output_total_sats"], 2 * (MAX_MONEY_SATS // 3))

    def test_an_output_above_the_supply_is_refused_when_the_limit_is_given(self):
        too_much = a_transaction([(MAX_MONEY_SATS + 1, P2PKH_SCRIPT)]).hex()
        with self.assertRaises(rawtx.RawTxError) as caught:
            rawtx.decode(too_much, max_money_sats=MAX_MONEY_SATS)
        self.assertIn("claims more than the whole money supply", str(caught.exception))
        self.assertEqual(decoded(too_much)["output_total_sats"], MAX_MONEY_SATS + 1)  # without a limit the caller decides
        self.assertEqual(decoded(a_transaction([(MAX_MONEY_SATS, P2PKH_SCRIPT)]).hex(), max_money_sats=MAX_MONEY_SATS)["output_total_sats"], MAX_MONEY_SATS)

    def test_outputs_that_together_exceed_the_supply_are_refused_too(self):
        # CheckTransaction keeps a running total of the outputs and refuses it above MAX_MONEY
        # (bad-txns-txouttotal-toolarge), after refusing each output on its own.
        over = MAX_MONEY_SATS // 2 + 1
        two_outputs = a_transaction([(over, P2PKH_SCRIPT), (over, P2SH_SCRIPT)]).hex()
        with self.assertRaises(rawtx.RawTxError) as caught:
            rawtx.decode(two_outputs, max_money_sats=MAX_MONEY_SATS)
        self.assertEqual(str(caught.exception),
                         "outputs total %d sats, more than the whole money supply (%d)" % (2 * over, MAX_MONEY_SATS))
        self.assertEqual(decoded(two_outputs)["output_total_sats"], 2 * over)  # without a limit the caller decides
        whole = MAX_MONEY_SATS // 2
        at_the_supply = a_transaction([(whole, P2PKH_SCRIPT), (whole, P2SH_SCRIPT)]).hex()
        self.assertEqual(decoded(at_the_supply, max_money_sats=MAX_MONEY_SATS)["output_total_sats"],
                         2 * whole)  # the supply itself is in range: MoneyRange is <= MAX_MONEY
        one_over = a_transaction([(whole, P2PKH_SCRIPT), (whole + 1, P2SH_SCRIPT)]).hex()
        with self.assertRaises(rawtx.RawTxError):  # one satoshi over the supply is over it
            rawtx.decode(one_over, max_money_sats=MAX_MONEY_SATS)


class RefusalTests(unittest.TestCase):
    def test_no_inputs_or_no_outputs(self):
        # zero inputs with ONE output would begin with 00 01, the witness marker itself: two outputs make it unambiguous
        for data, fragment in ((a_transaction([], inputs=1), "no outputs"), (a_transaction([(1, P2PKH_SCRIPT), (2, P2SH_SCRIPT)], inputs=0), "no inputs")):
            with self.assertRaises(rawtx.RawTxError) as caught:
                rawtx.decode(data.hex())
            self.assertIn(fragment, str(caught.exception))

    def test_absurd_counts_and_lengths_are_refused_before_anything_is_walked(self):
        cases = [
            (b"\x01\x00\x00\x00" + b"\xff" + (2**40).to_bytes(8, "little") + bytes(20), "input count"),
            (b"\x01\x00\x00\x00\x01" + an_input() + b"\xff" + (2**40).to_bytes(8, "little"), "output count"),
            (b"\x01\x00\x00\x00\x01" + bytes(32) + bytes(4) + b"\xfd" + (20_001).to_bytes(2, "little"), "scriptSig is absurdly long"),
            (b"\x01\x00\x00\x00\x01" + an_input() + b"\x01" + bytes(8) + b"\xfd" + (20_001).to_bytes(2, "little"), "script is absurdly long"),
            (b"\x01\x00\x00\x00\x00\x01\x01" + an_input() + b"\x01" + an_output(1, P2PKH_SCRIPT) + b"\x01" + b"\xfd" + (20_001).to_bytes(2, "little") + bytes(4), "witness item is absurdly long"),
        ]
        for data, fragment in cases:
            with self.assertRaises(rawtx.RawTxError, msg=fragment) as caught:
                rawtx.decode(data.hex())
            self.assertIn(fragment, str(caught.exception))

    def test_a_witness_item_count_is_capped_at_one_hundred_per_input(self):
        # The cap is pinned as a number here so that the test fails, not errors, if the
        # decoder has no cap at all: the maximum is accepted, one more is refused.
        at_the_cap = a_transaction([(1, P2PKH_SCRIPT)], witnesses=[[b""] * 100])
        self.assertEqual(rawtx.decode(at_the_cap.hex())["has_witness"], True)
        over_the_cap = a_transaction([(1, P2PKH_SCRIPT)], witnesses=[[b""] * 101])
        with self.assertRaises(rawtx.RawTxError) as caught:
            rawtx.decode(over_the_cap.hex())
        self.assertIn("witness item count", str(caught.exception))
        self.assertIn("101", str(caught.exception))

    # PAYMENT field by field, as the decoder reports each one's name.
    PAYMENT_LAYOUT = [
        ("version", 4), ("input count", 1), ("input 0's previous output", 36), ("input 0's scriptSig length", 1),
        ("input 0", 4),                      # the scriptSig is empty here: the sequence is what is left
        ("output count", 1),
        ("output 0's value", 8), ("output 0's script length", 1), ("output 0's script", 25),
        ("output 1's value", 8), ("output 1's script length", 1), ("output 1's script", 23),
        ("locktime", 4),
    ]

    def test_a_transaction_that_ends_early_names_what_is_missing(self):
        total = len(PAYMENT)
        self.assertEqual(sum(size for _, size in self.PAYMENT_LAYOUT), total)  # the layout IS the transaction
        start = 0
        for name, size in self.PAYMENT_LAYOUT:
            cut = 2 * (total - start - (size - 1))  # hex characters: everything after this field, and its last byte
            start += size
            if total * 2 - cut < 60:
                continue  # too little left to be a transaction at all: refused by the length rule
            with self.assertRaises(rawtx.RawTxError, msg=name) as caught:
                rawtx.decode(PAYMENT.hex()[:-cut])
            self.assertIn("transaction ends inside " + name, str(caught.exception))

    def test_trailing_bytes_odd_length_non_hex_too_short_and_non_string(self):
        with self.assertRaises(rawtx.RawTxError) as caught:
            rawtx.decode(PAYMENT.hex() + "00")
        self.assertIn("trailing bytes", str(caught.exception))
        for text in (PAYMENT.hex()[:-1], "z" * 100, "00" * 29, ""):
            with self.assertRaises(rawtx.RawTxError, msg=text[:20]):
                rawtx.decode(text)
        with self.assertRaises(rawtx.RawTxError) as caught:
            rawtx.decode(42)
        self.assertIn("must be a string", str(caught.exception))

    def test_a_marker_without_its_flag_is_not_a_witness_transaction(self):
        # 00 is the input count of an empty legacy transaction; only 00 01 means witness
        # (BIP-144 defines that one flag). A complete witness transaction whose flag
        # is 02 therefore reads as "no inputs", not as a transaction.
        wrong_flag = SEGWIT_PAYMENT[:5] + b"\x02" + SEGWIT_PAYMENT[6:]
        self.assertEqual(rawtx.decode(SEGWIT_PAYMENT.hex())["has_witness"], True)
        with self.assertRaises(rawtx.RawTxError) as caught:
            rawtx.decode(wrong_flag.hex())
        self.assertIn("no inputs", str(caught.exception))


class DecodeFullTests(unittest.TestCase):
    """decode_full is what a field-by-field comparison of two transactions reads, so it carries the
    whole layout - the witness items per input included. Without them two SegWit transactions that
    differ only in their signatures compare identically."""

    def test_the_witness_items_of_every_input_are_reported(self):
        witnesses = [[b"\x30" * 71, b"\x21" + bytes(range(33))], [b"\x01" * 8]]
        full = rawtx.decode_full(a_transaction([(1, P2PKH_SCRIPT)], inputs=2, witnesses=witnesses).hex())
        self.assertTrue(full["has_witness"])
        self.assertEqual([item.get("witness") for item in full["inputs"]],
                         [["30" * 71, (b"\x21" + bytes(range(33))).hex()], ["01" * 8]])

    def test_two_transactions_that_differ_only_in_their_witness_decode_differently(self):
        first = a_transaction([(1, P2WPKH_SCRIPT)], witnesses=[[b"\x30" * 71, b"\x21" + bytes(33)]])
        second = a_transaction([(1, P2WPKH_SCRIPT)], witnesses=[[b"\x30" * 71, b"\x21" + bytes([1]) * 33]])
        self.assertNotEqual(rawtx.decode_full(first.hex()), rawtx.decode_full(second.hex()))

    def test_a_legacy_transaction_reports_no_witness_items(self):
        full = rawtx.decode_full(PAYMENT.hex())
        self.assertFalse(full["has_witness"])
        self.assertEqual([item.get("witness") for item in full["inputs"]], [[]])


if __name__ == "__main__":
    unittest.main()
