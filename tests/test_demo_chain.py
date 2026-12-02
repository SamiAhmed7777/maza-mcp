"""The simulated chain's own payments: what its coin selection can pay.

Found while testing the dollar limits (2026-11-30): a simulated payment larger
than the chain's largest single coin failed with "demo: outputs exceed inputs",
although the wallet held several times that amount. The selection loop took the
coins largest first and, while they were still short, computed a NEGATIVE change
and folded it into the fee as if it were dust - which made its own "do these
coins cover it" test pass. So a rehearsal of a 100 MAZA payment was impossible
on a chain that holds about 283 MAZA.

Measured on a fresh chain (a probe, not this module): the confirmed in-wallet
coins are worth 50, 50, 50, 50, 46.9999, 37.4999 and 11.2499 MAZA.
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp.backends import BackendError  # noqa: E402
from maza_mcp.config import Config  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402
from outcome_harness import value_of  # noqa: E402


def confirmed_wallet_coins(chain):
    """(value_sats) of the confirmed coins the wallet may spend, largest first."""
    owners = set(chain.wallet)
    return sorted((u["value_sats"] for u in chain._utxos.values()
                   if u["height"] is not None and u["address"] in owners), reverse=True)


class DemoCoinSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tools = MazaTools(Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-demo-chain-"),
                                      price_enabled=False, audit_enabled=False))
        self.chain = self.tools.backend

    def test_a_payment_larger_than_the_largest_coin_is_paid_from_several_coins(self):
        coins = confirmed_wallet_coins(self.chain)
        self.assertGreaterEqual(len(coins), 3)  # the chain this test reasons about
        amount = coins[0] + 10 * COIN  # more than any one coin holds
        sent = value_of(lambda: self.chain.send(self.chain.bob, amount), "the payment")
        self.assertEqual(sent["amount_sats"], amount)
        self.assertGreaterEqual(sent["inputs_used"], 2)
        self.assertLess(sent["fee_sats"], COIN)  # a fee; not the shortfall folded in
        tx = self.chain.transaction(sent["txid"])  # the chain's own read of what it queued
        self.assertEqual(len(tx["vin"]), sent["inputs_used"])
        self.assertEqual(sum(item["value_sats"] for item in tx["vin"]),
                         sum(item["value_sats"] for item in tx["vout"]) + tx["fee_sats"])
        self.assertGreaterEqual(sum(item["value_sats"] for item in tx["vin"]), amount)

    def test_a_payment_beyond_the_whole_balance_is_still_refused_by_name(self):
        coins = confirmed_wallet_coins(self.chain)
        with self.assertRaises(BackendError) as caught:
            self.chain.send(self.chain.bob, sum(coins))
        self.assertEqual(caught.exception.reason, "insufficient_funds")
        self.assertEqual(self.chain.mempool, [])

    def test_the_largest_coin_plus_its_fee_is_the_edge_that_needs_a_second_coin(self):
        coins = confirmed_wallet_coins(self.chain)
        # the first coin alone cannot pay itself plus a fee, so this needs two coins and must succeed
        sent = self.chain.send(self.chain.bob, coins[0])
        self.assertGreaterEqual(sent["inputs_used"], 2)
        self.assertGreaterEqual(sent["fee_sats"], 1)


if __name__ == "__main__":
    unittest.main()
