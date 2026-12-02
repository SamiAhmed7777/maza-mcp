"""Money: amounts are integer satoshis inside and plain decimal text outside."""

import sys
import unittest
from decimal import Decimal

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from maza_mcp import money  # noqa: E402


class ConstantsTests(unittest.TestCase):
    def test_one_maza_is_one_hundred_million_satoshis_and_the_supply_is_2_4_billion(self):
        self.assertEqual(money.COIN, 100_000_000)
        self.assertEqual(money.DECIMALS, 8)
        self.assertEqual(money.MAX_MONEY_SATS, 2_400_000_000 * 100_000_000)
        self.assertEqual(money.MAX_SUPPLY_MAZA, "2400000000")


class ToSatsTests(unittest.TestCase):
    def test_plain_decimal_text_int_and_float_are_read_exactly(self):
        self.assertEqual(money.to_sats("1.5"), 150_000_000)
        self.assertEqual(money.to_sats("0.1"), 10_000_000)
        self.assertEqual(money.to_sats("0.00000001"), 1)
        self.assertEqual(money.to_sats("12"), 1_200_000_000)
        self.assertEqual(money.to_sats(3), 300_000_000)
        self.assertEqual(money.to_sats(0.1), 10_000_000)  # repr(0.1) is "0.1"
        self.assertEqual(money.to_sats(12.0), 1_200_000_000)
        self.assertEqual(money.to_sats(Decimal("1.5")), 150_000_000)
        self.assertEqual(money.to_sats(money.MAX_SUPPLY_MAZA), money.MAX_MONEY_SATS)

    def test_the_largest_amount_passes_and_one_sat_more_is_refused(self):
        self.assertEqual(money.to_sats("2400000000"), money.MAX_MONEY_SATS)
        with self.assertRaises(money.MoneyError) as caught:
            money.to_sats("2400000000.00000001")
        self.assertIn("exceeds the maximum money supply", str(caught.exception))

    def test_everything_that_is_not_a_plain_positive_decimal_is_refused(self):
        for value in ("1,5", "1_000", "+1", "-1", "-3", "1e3", ".5", "1.", "0.000000001", "10000000000",
                      "1\x00", "１２", "1.5 MAZA", [], {}, 1e16, -0.5):
            with self.assertRaises(money.MoneyError, msg=repr(value)):
                money.to_sats(value)

    def test_booleans_none_and_non_finite_numbers_are_refused_by_name(self):
        for value in (True, False, None):
            with self.assertRaises(money.MoneyError) as caught:
                money.to_sats(value)
            self.assertIn(type(value).__name__, str(caught.exception))
        for value in (float("nan"), float("inf"), float("-inf"), Decimal("NaN")):
            with self.assertRaises(money.MoneyError) as caught:
                money.to_sats(value)
            self.assertIn("finite", str(caught.exception))

    def test_zero_needs_the_caller_s_permission(self):
        for value in ("0", "0.0", "0.00000000", 0, 0.0):
            with self.assertRaises(money.MoneyError) as caught:
                money.to_sats(value)
            self.assertIn("greater than zero", str(caught.exception))
        self.assertEqual(money.to_sats("0", allow_zero=True), 0)

    def test_the_error_names_the_field(self):
        with self.assertRaises(money.MoneyError) as caught:
            money.to_sats("x", field="max_send_maza")
        self.assertTrue(str(caught.exception).startswith("max_send_maza"), str(caught.exception))


class FromSatsTests(unittest.TestCase):
    def test_the_wire_form_has_exactly_eight_decimals(self):
        self.assertEqual(money.from_sats(0), "0.00000000")
        self.assertEqual(money.from_sats(1), "0.00000001")
        self.assertEqual(money.from_sats(150_000_000), "1.50000000")
        self.assertEqual(money.from_sats(money.MAX_MONEY_SATS), "2400000000.00000000")
        self.assertEqual(money.from_sats(-5), "-0.00000005")

    def test_the_human_form_keeps_at_least_two_decimals(self):
        self.assertEqual(money.from_sats_trimmed(0), "0.00")
        self.assertEqual(money.from_sats_trimmed(10_000_000), "0.10")
        self.assertEqual(money.from_sats_trimmed(150_000_000), "1.50")
        self.assertEqual(money.from_sats_trimmed(123_456_789), "1.23456789")

    def test_only_integers_can_be_formatted(self):
        for value in (1.0, "1", True, None):
            with self.assertRaises(money.MoneyError):
                money.from_sats(value)

    def test_text_round_trips_through_satoshis(self):
        # the canonical form carries eight decimals whatever the caller wrote
        self.assertEqual(money.from_sats(money.to_sats("0.1")), "0.10000000")
        for text in ("0.00000001", "0.1", "12.5", "1234.56789012", "2400000000.00000000"):
            self.assertEqual(money.to_sats(money.from_sats(money.to_sats(text))), money.to_sats(text))


class CoinsToSatsTests(unittest.TestCase):
    """A figure the daemon reports is a JSON number printed with 8 decimals."""

    def test_it_is_read_back_to_satoshis(self):
        self.assertEqual(money.coins_to_sats("48.9999"), 4_899_990_000)
        self.assertEqual(money.coins_to_sats(0.1), 10_000_000)
        self.assertEqual(money.coins_to_sats(1), 100_000_000)
        self.assertEqual(money.coins_to_sats(1e-4), 10_000)
        # a fee the daemon reports as a negative figure stays negative
        self.assertEqual(money.coins_to_sats(-0.00000605), -605)

    def test_it_has_no_upper_bound_because_the_node_is_trusted_for_its_own_figures(self):
        self.assertEqual(money.coins_to_sats(3_000_000_000), 3_000_000_000 * 100_000_000)

    def test_missing_and_non_finite_figures_are_refused(self):
        for value in (True, None, "nan", float("inf"), float("nan"), "abc"):
            with self.assertRaises(money.MoneyError):
                money.coins_to_sats(value)


if __name__ == "__main__":
    unittest.main()
