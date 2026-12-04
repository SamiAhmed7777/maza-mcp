"""The simulated chain's own refusals and small facts that no payment test reached.

The seed (``DemoBackend._seed``), in satoshis: block 1 pays alice 1_250_000_000;
block 2 pays bob 300_000_000; block 3 pays carol 125_000_000 and returns the
rest of alice's coin, 1_250_000_000 - 125_000_000 - 10_000, to alice. Five
blocks follow the genesis block, so the chain's height is 5 and a transaction
in block ``h`` has ``6 - h`` confirmations. Fees follow ``fees.py``: the
fallback rate is 10_000 sat/kB, a payment with one input and two outputs is
10 + 148 + 2 * 34 bytes, and an output below (34 + 148) * 3000 // 1000 = 546
sat is dust.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import addresses  # noqa: E402
from maza_mcp.backends import BackendError  # noqa: E402
from maza_mcp.backends.demo import DemoBackend  # noqa: E402
from maza_mcp.money import COIN  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from limit_harness import payment  # noqa: E402
from tool_harness import capped  # noqa: E402

COINBASE_SATS = 50 * COIN
ALICE_SEED_SATS = 1_250_000_000
ALICE_CHANGE_SATS = 1_250_000_000 - 125_000_000 - 10_000
BOB_SEED_SATS = 300_000_000
ONE_IN_TWO_OUT_BYTES = 10 + 148 + 2 * 34
ONE_IN_TWO_OUT_FEE = ONE_IN_TWO_OUT_BYTES * 10_000 // 1000
DUST_SATS = (34 + 148) * 3000 // 1000
DAMAGED_REASON = "invalid base58check: bad checksum"
NOT_AN_ADDRESS = "Not a well-formed address: %s" % DAMAGED_REASON


def damaged(address):
    """The address with its last character replaced: a bad checksum, by construction."""
    return address[:-1] + ("q" if address[-1] != "q" else "p")


def refusal(fn):
    """(reason, message) of the BackendError fn() raises, read without assuming it does."""
    try:
        fn()
    except BackendError as exc:
        return exc.reason, exc.message
    except Exception as exc:  # the thing these tests rule out
        return "escaped", "%s: %s" % (type(exc).__name__, exc)
    return "answered", "no error"


class DemoRefusalTests(unittest.TestCase):
    def setUp(self):
        self.chain = DemoBackend()

    def state(self):
        """Everything a refused call must leave exactly as it was: the chain, the transaction
        registry, the coins, the mempool, the wallet history and the txid counter."""
        return (self.chain.height, len(self.chain.blocks), len(self.chain.txs), len(self.chain._utxos),
                len(self.chain.wallet), tuple(self.chain.mempool), len(self.chain.history),
                self.chain._tx_counter,
                self.chain.wallet_info()["balance_sats"], self.chain.wallet_info()["unconfirmed_balance_sats"])

    def test_a_payment_of_zero_a_negative_a_boolean_or_a_fraction_is_refused_before_any_coin_is_chosen(self):
        # a zero payment writes a nonsense output and a negative one is money the chain never had:
        # both are refused at the boundary, before coin selection, with nothing mutated
        for bad in (0, -1, -1_000_000, True, False, 1.5, "1000", None):
            before = self.state()
            refused = refusal(lambda: self.chain.send(self.chain.bob, bad))
            self.assertEqual(refused[0], "invalid_amount", repr(bad))
            self.assertEqual(self.state(), before, repr(bad))

    def test_a_payment_of_one_satoshi_is_still_a_payment(self):
        # the boundary refuses non-positive amounts, not small ones: a plain positive integer is
        # a payment (dust change folds into the fee, as it does for any small change)
        before = self.chain.wallet_info()["balance_sats"]
        sent = self.chain.send(self.chain.bob, 1)
        self.assertEqual(sent["amount_sats"], 1)
        self.assertLess(self.chain.wallet_info()["balance_sats"], before)

    def test_a_transaction_with_a_non_positive_output_is_refused_and_creates_nothing(self):
        # an output of zero or less is not a payment; a negative one would let a transaction pay
        # out more than it takes in, so the toy refuses it at the point every transaction is built
        unspent = (self.chain._coinbase_txid(5), 0)
        for value in (0, -1, -COINBASE_SATS, True, False, 1.5, "1000"):
            before = self.state()
            refused = refusal(lambda: self.chain._make_tx([unspent], [(self.chain.bob, value)]))
            self.assertEqual(refused[0], "invalid_amount", repr(value))
            self.assertEqual(self.state(), before, repr(value))

    def test_a_transaction_that_spends_one_outpoint_twice_is_refused_and_cannot_create_value(self):
        # the same coin counted twice would make the inputs total look twice as large, so a
        # transaction paying out more than the coin holds would pass the outputs-exceed-inputs
        # check: the duplicate outpoint is refused before any value is computed
        unspent = (self.chain._coinbase_txid(5), 0)
        for outputs in ([(self.chain.bob, COINBASE_SATS + 1)], [(self.chain.bob, 2 * COINBASE_SATS)],
                        [(self.chain.bob, COIN)]):
            before = self.state()
            refused = refusal(lambda: self.chain._make_tx([unspent, unspent], outputs))
            self.assertEqual(refused[0], "invalid_input", outputs)
            self.assertEqual(self.state(), before, outputs)

    def test_a_transaction_that_pays_out_more_than_it_takes_in_is_refused_by_the_toy_itself(self):
        unspent = (self.chain._coinbase_txid(5), 0)  # the newest coin; the first three paid the seed
        self.assertEqual(refusal(lambda: self.chain._make_tx([unspent], [(self.chain.bob, COINBASE_SATS + 1)])),
                         ("insufficient_funds", "demo: outputs exceed inputs"))
        # and a coin the chain does not know is not a payment at all: refused in the backend's own
        # vocabulary (it used to escape as a KeyError, which is not an answer an agent can read)
        self.assertEqual(refusal(lambda: self.chain._make_tx([("ff" * 32, 0)], [(self.chain.bob, COIN)])),
                         ("invalid_input", "demo: input %s/0 is not a coin this chain holds" % ("ff" * 32)))

    def test_an_address_with_a_damaged_checksum_is_refused_with_the_inspector_s_reason(self):
        self.assertFalse(addresses.inspect(damaged(self.chain.alice))["valid"])
        self.assertEqual(refusal(lambda: self.chain.address_info(damaged(self.chain.alice))),
                         ("invalid_address", NOT_AN_ADDRESS))

    def test_the_same_address_is_refused_by_send_before_any_coin_is_counted(self):
        before = (self.chain.height, len(self.chain.txs))
        self.assertEqual(refusal(lambda: self.chain.send(damaged(self.chain.bob), COIN)),
                         ("invalid_address", NOT_AN_ADDRESS))
        self.assertEqual((self.chain.height, len(self.chain.txs)), before)

    def test_the_demo_chain_does_not_relay_raw_transactions(self):
        self.assertEqual(refusal(lambda: self.chain.broadcast("00")),
                         ("unsupported", "The demo chain cannot relay a raw transaction; use send."))


class ReceivedTests(unittest.TestCase):
    """``received``: everything ever paid to an address, spent or not, with a confirmation floor."""

    def setUp(self):
        self.chain = DemoBackend()
        self.assertEqual(self.chain.height, 5)

    def test_received_counts_every_payment_to_the_address_spent_or_not(self):
        # alice's first coin was spent by the third seed transaction; it is still money she was paid
        self.assertEqual(self.chain.received(self.chain.alice), ALICE_SEED_SATS + ALICE_CHANGE_SATS)

    def test_received_honours_the_confirmation_floor(self):
        # the two payments to alice sit in blocks 1 and 3: 5 and 3 confirmations on a chain of height 5
        for minconf, expected in ((3, ALICE_SEED_SATS + ALICE_CHANGE_SATS), (4, ALICE_SEED_SATS), (6, 0)):
            with self.subTest(minconf=minconf):
                self.assertEqual(self.chain.received(self.chain.alice, minconf), expected)

    def test_an_unconfirmed_payment_counts_only_when_no_confirmations_are_asked_for(self):
        self.assertEqual(self.chain.received(self.chain.bob), BOB_SEED_SATS)
        self.chain.send(self.chain.bob, 1_000_000)
        self.assertEqual(self.chain.received(self.chain.bob, 0), BOB_SEED_SATS + 1_000_000)
        self.assertEqual(self.chain.received(self.chain.bob, 1), BOB_SEED_SATS)
        self.assertEqual(self.chain.received(self.chain.bob), BOB_SEED_SATS)


class SearchTests(unittest.TestCase):
    def test_sixty_four_hex_digits_that_name_nothing_on_the_chain_are_unknown_with_a_note(self):
        chain = DemoBackend()
        first_txid = sorted(chain.txs)[0]
        query = ("0" if first_txid[0] != "0" else "1") + first_txid[1:]
        # the premise, checked rather than assumed: the changed digits name nothing the chain holds
        self.assertEqual(len(query), 64)
        self.assertNotIn(query, chain.txs)
        self.assertTrue(all(block["hash"] != query for block in chain.blocks))
        self.assertEqual(chain.search(query), {"type": "unknown", "query": query, "note": "not on the demo chain"})


class DustFoldTests(unittest.TestCase):
    """Change below the dust limit is left out of the payment and so joins its fee."""

    def setUp(self):
        self.chain = DemoBackend()

    def paid(self, change):
        """Send from a 50 MAZA coin so that ``change`` satoshis would come back."""
        return self.chain.send(self.chain.bob, COINBASE_SATS - ONE_IN_TWO_OUT_FEE - change)

    def test_change_below_the_dust_limit_is_folded_into_the_fee(self):
        sent = self.paid(300)
        self.assertEqual((sent["change_sats"], sent["fee_sats"], sent["inputs_used"]),
                         (0, ONE_IN_TWO_OUT_FEE + 300, 1))

    def test_one_satoshi_below_the_dust_limit_is_already_folded(self):
        sent = self.paid(DUST_SATS - 1)
        self.assertEqual((sent["change_sats"], sent["fee_sats"]), (0, ONE_IN_TWO_OUT_FEE + DUST_SATS - 1))
        self.assertEqual(len(self.chain.txs[sent["txid"]]["vout"]), 1)

    def test_change_at_the_dust_limit_is_paid_back_and_the_fee_is_left_alone(self):
        sent = self.paid(DUST_SATS)
        self.assertEqual((sent["change_sats"], sent["fee_sats"]), (DUST_SATS, ONE_IN_TWO_OUT_FEE))
        self.assertEqual(sorted(out["value_sats"] for out in self.chain.txs[sent["txid"]]["vout"]),
                         sorted((COINBASE_SATS - ONE_IN_TWO_OUT_FEE - DUST_SATS, DUST_SATS)))

    def test_a_larger_change_is_paid_back_too(self):
        self.assertEqual(self.paid(DUST_SATS + 1)["change_sats"], DUST_SATS + 1)


class SimulatedPaymentNoteTests(unittest.TestCase):
    """What a simulated payment says about itself. Its note read "Broadcast to the network.
    Confirmations arrive as blocks are mined" on a chain nothing is broadcast to."""

    NOTE = ("SIMULATED: this is the toy chain. Nothing was broadcast and no real coin moved; "
            "blocks are mined only by demo_mine.")

    def test_a_simulated_payment_says_so_in_its_note_and_at_the_end_of_its_text(self):
        tools = capped()
        sent = payment(tools, "1", "demo-note-0001")
        self.assertEqual((sent["ok"], sent["simulated"], sent["result"]["simulated"]), (True, True, True))
        self.assertEqual(sent["result"]["note"], self.NOTE)
        self.assertTrue(sent["text"].startswith("Sent 1.00 MAZA to %s. tx " % tools.backend.bob), sent["text"])
        self.assertTrue(sent["text"].endswith(self.NOTE), sent["text"])
        self.assertNotIn("Broadcast to the network", sent["text"])

    def test_the_replay_of_a_simulated_payment_claims_no_broadcast_either(self):
        tools = capped()
        payment(tools, "1", "demo-note-0002")
        again = payment(tools, "1", "demo-note-0002")
        self.assertTrue(again["result"]["replayed"])
        self.assertEqual(again["result"]["note"], "Replayed from the ledger: nothing was sent again.")
        self.assertNotIn("Broadcast to the network", again["text"])
        self.assertIn("Nothing was sent again", again["text"])




class RefusedBuildLeavesTheChainAloneTests(unittest.TestCase):
    """A transaction the toy refuses leaves the chain exactly as it was, counter included: the
    counter names a transaction, so a refused build must not consume a name."""

    def setUp(self):
        self.chain = DemoBackend()

    def state(self):
        return (self.chain.height, len(self.chain.txs), len(self.chain.mempool),
                len(self.chain._utxos), self.chain._tx_counter, len(self.chain.wallet),
                tuple(sorted(self.chain.coinbase_txid)))

    def test_a_coin_the_chain_does_not_know_is_refused_before_the_counter_moves(self):
        before = self.state()
        refused = refusal(lambda: self.chain._make_tx([("ff" * 32, 0)], [(self.chain.bob, COIN)]))
        self.assertEqual(refused[0], "invalid_input")
        self.assertEqual(self.state(), before)

    def test_paying_out_more_than_the_inputs_hold_is_refused_before_the_counter_moves(self):
        unspent = (self.chain._coinbase_txid(5), 0)
        before = self.state()
        refused = refusal(lambda: self.chain._make_tx([unspent], [(self.chain.bob, COINBASE_SATS + 1)]))
        self.assertEqual(refused[0], "insufficient_funds")
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
