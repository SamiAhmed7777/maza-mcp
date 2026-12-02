"""``get_fee`` on a negative rate: MazaCore's second minimum-fee rule.

``CFeeRate::GetFee`` (policy/feerate.cpp:23-38 at 03e8f727, the version the
mainnet node reports) computes ``nSatoshisPerK * nSize / 1000`` - C++ drops
the fraction, toward zero - and then, only when that is 0 for a non-empty
size, lifts a positive rate to 1 and a negative one to -1. The positive side
is ``test_fees.py``'s; this module holds the negative side, which no payment
takes. The port is kept step for step with the node so that a rate is never
read differently here.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp.fees import get_fee  # noqa: E402


def c_quotient(product):
    """What C++ makes of ``product / 1000``: the fraction dropped, toward zero."""
    sign = -1 if product < 0 else 1
    return sign * (abs(product) // 1000)


class NegativeRateTests(unittest.TestCase):
    def test_a_negative_rate_is_cut_toward_zero_as_c_divides(self):
        cases = ((-10_000, 226), (-5, 999), (-1, 1000), (-3, 0))
        self.assertEqual([get_fee(rate, size) for rate, size in cases],
                         [-2260, -4, -1, 0])
        for rate, size in cases:
            with self.subTest(rate=rate, size=size):
                self.assertEqual(get_fee(rate, size), c_quotient(rate * size))

    def test_a_tiny_size_at_a_negative_rate_costs_minus_one_satoshi(self):
        # 0 after the division, for a size that is not 0: the node's own answer is -1, not 0
        for rate, size in ((-1, 1), (-1, 999), (-999, 1)):
            with self.subTest(rate=rate, size=size):
                self.assertEqual(c_quotient(rate * size), 0)
                self.assertEqual(get_fee(rate, size), -1)

    def test_an_empty_size_costs_nothing_whatever_the_rate(self):
        for rate in (-10_000, -1, 0, 10_000):
            with self.subTest(rate=rate):
                self.assertEqual(get_fee(rate, 0), 0)


if __name__ == "__main__":
    unittest.main()
