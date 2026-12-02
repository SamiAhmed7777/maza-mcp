"""Fees: MazaCore's own GetMinimumFee chain, in integer satoshis.

The constants and the order of the branches are MazaCore's (tag 0.16.4, the
files identical at v0.16.3;
``src/wallet/wallet.h`` lines 47, 49 and 53; ``src/validation.h`` lines 53
and 55; ``src/policy/feerate.cpp`` lines 23-38; ``src/wallet/fees.cpp``
lines 16-19 and 52-77; ``src/policy/policy.cpp`` line 31 for the dust
figure). The branch that reads the mempool minimum is the node's own and is
not mirrored here.
"""

import sys
import unittest

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from maza_mcp import fees  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402


class ConstantsTests(unittest.TestCase):
    def test_the_constants_are_the_node_s_defaults(self):
        self.assertEqual(fees.FALLBACK_FEE_PER_KB, 10000)  # wallet.h:49 DEFAULT_FALLBACK_FEE
        self.assertEqual(fees.MIN_RELAY_FEE_PER_KB, 1000)  # validation.h:53 DEFAULT_MIN_RELAY_TX_FEE
        self.assertEqual(fees.MIN_TX_FEE_PER_KB, 1000)     # wallet.h:53 DEFAULT_TRANSACTION_MINFEE
        self.assertEqual(fees.MAX_TX_FEE_SATS, COIN // 10)  # validation.h:55 DEFAULT_TRANSACTION_MAXFEE
        self.assertEqual(fees.DUST_RELAY_FEE_PER_KB, 3000)  # policy.h:46 DUST_RELAY_TX_FEE

    def test_dust_is_546_satoshis_the_figure_the_node_s_own_comment_quotes(self):
        # "546 satoshis at the default rate of 3000 sat/kB" (policy.cpp:31)
        self.assertEqual(fees.DUST_LIMIT_SATS, 546)
        self.assertEqual(fees.get_fee(fees.DUST_RELAY_FEE_PER_KB, fees.OUTPUT_SIZE + fees.INPUT_SIZE), 546)


class GetFeeTests(unittest.TestCase):
    def test_rate_times_size_over_a_thousand_is_cut_not_rounded(self):
        # 2680 * 226 / 1000 = 605.68 -> 605 (the fee a 1-in/2-out payment cost on main net)
        self.assertEqual(fees.get_fee(2680, 226), 605)
        self.assertEqual(fees.get_fee(2680.9, 226), 605)  # the rate is a whole number of sat/kB
        self.assertEqual(fees.get_fee(1000, 999), 999)
        self.assertEqual(fees.get_fee(999, 1000), 999)

    def test_a_tiny_transaction_at_a_positive_rate_still_pays_one_satoshi(self):
        self.assertEqual(fees.get_fee(1000, 1), 1)
        self.assertEqual(fees.get_fee(1, 1), 1)
        self.assertEqual(fees.get_fee(-1000, 5), -5)
        # a negative rate is cut toward zero as C++ does, not rounded down
        self.assertEqual(fees.get_fee(-1500, 1), -1)
        self.assertEqual(fees.get_fee(-2500, 3), -7)
        self.assertEqual(fees.get_fee(0, 226), 0)
        self.assertEqual(fees.get_fee(5000, 0), 0)


class DomainValidationTests(unittest.TestCase):
    def test_a_size_that_is_not_a_positive_integer_is_refused_before_the_arithmetic(self):
        for size in (0, -1, -226, 1.5, "226", True, None):
            with self.assertRaises(ValueError, msg=repr(size)) as caught:
                fees.minimum_fee(size)
            self.assertIn("positive integer", str(caught.exception), repr(size))

    def test_a_count_that_is_not_a_non_negative_integer_is_refused(self):
        for n_inputs, n_outputs in ((-1, 1), (1, -1), (-1, -1), (1.5, 2), (2, "2"), (True, 1), (1, None)):
            with self.assertRaises(ValueError, msg=repr((n_inputs, n_outputs))) as caught:
                fees.estimate_size(n_inputs, n_outputs)
            self.assertIn("non-negative integer", str(caught.exception), repr((n_inputs, n_outputs)))

    def test_zero_counts_are_still_in_range(self):
        # a count of 0 is arithmetic the node itself can ask for; it is the negative side that is refused
        self.assertEqual(fees.estimate_size(0, 2), 78)
        self.assertEqual(fees.minimum_fee(1), (10, "fallback"))


class EstimateSizeTests(unittest.TestCase):
    def test_a_one_in_two_out_payment_is_226_bytes(self):
        # 10 + 148 + 2 * 34: the size D4 of the Maza wallet decisions quotes
        self.assertEqual(fees.estimate_size(1, 2), 226)
        self.assertEqual(fees.estimate_size(2, 2), 374)
        self.assertEqual(fees.estimate_size(1, 1), 192)


class MinimumFeeTests(unittest.TestCase):
    def test_an_estimate_decides_when_the_node_has_one(self):
        self.assertEqual(fees.minimum_fee(226, 2680.4), (605, "estimate"))
        self.assertEqual(fees.minimum_fee(226, 2680), (605, "estimate"))

    def test_without_an_estimate_the_fallback_rate_decides(self):
        for estimate in (None, 0, -1, 0.0):
            self.assertEqual(fees.minimum_fee(226, estimate), (2260, "fallback"), repr(estimate))

    def test_the_fee_never_falls_below_the_required_floor(self):
        # 226 bytes at 1000 sat/kB is 226: an estimate under that is raised
        for estimate in (1, 500, 999.9):
            self.assertEqual(fees.minimum_fee(226, estimate), (226, "required"), repr(estimate))
        self.assertEqual(fees.minimum_fee(99, None), (990, "fallback"))

    def test_the_fee_is_capped_at_a_tenth_of_a_maza(self):
        self.assertEqual(fees.minimum_fee(1_000_000, None), (10_000_000, "fallback"))
        self.assertEqual(fees.minimum_fee(1_000_001, None), (10_000_000, "maxtxfee"))
        self.assertEqual(fees.minimum_fee(10**9, 10**9), (10_000_000, "maxtxfee"))

    def test_the_reason_is_the_node_s_own_branch_name(self):
        for estimate, reason in ((2680, "estimate"), (None, "fallback"), (1, "required")):
            self.assertEqual(fees.minimum_fee(226, estimate)[1], reason)


if __name__ == "__main__":
    unittest.main()
