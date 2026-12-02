"""What a caller sends is checked as a whole string.

A Python regular expression that ends in ``$`` also matches just before a final
newline, so ``match`` and ``search`` let "x\\n" through a pattern that says
"only these characters". Each check on caller-supplied text is therefore a
whole-string match. Found while locking the admin path (test_backends.py):
wallet_backup accepted a file name ending in a newline and asked the node to
write it; the idempotency key and the indexer's path segments had the same gap.
"""

import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import money, schema
from maza_mcp.backends import BackendError
from maza_mcp.backends.indexer import _address_segment, _txid_segment
from maza_mcp.config import Config
from maza_mcp.registry import SPECS
from maza_mcp.tools import MazaTools

KEY_PATTERN = SPECS["preview_send"].definition()["inputSchema"]["properties"]["idempotency_key"]["pattern"]


def _patterns(node, path=""):
    """Every (path, pattern) in a schema, at any depth."""
    if isinstance(node, dict):
        if isinstance(node.get("pattern"), str):
            yield path, node["pattern"]
        for name, item in node.items():
            yield from _patterns(item, "%s/%s" % (path, name))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _patterns(item, "%s/%d" % (path, index))


class WholeStringPatternTests(unittest.TestCase):
    """``pattern`` in a tool schema has to match the whole argument."""

    def test_the_validator_applies_a_pattern_to_the_whole_string(self):
        self.assertEqual(schema.validate("order-3000", {"pattern": KEY_PATTERN})[1], [])
        for value in ("order-3000\n", "\norder-3000", "order-3000\nx", " order-3000", "order-3000 "):
            _, errors = schema.validate(value, {"pattern": KEY_PATTERN})
            self.assertTrue(errors, repr(value))

    def test_every_pattern_in_the_tool_definitions_is_anchored_at_both_ends(self):
        # So a whole-string match is what each pattern's author wrote.
        unanchored = [(name, path) for name, spec in sorted(SPECS.items())
                      for path, pattern in _patterns(spec.definition()["inputSchema"])
                      if not (pattern.startswith("^") and pattern.endswith("$"))]
        self.assertEqual(unanchored, [])

    def test_an_idempotency_key_with_a_trailing_newline_is_refused_before_any_handler(self):
        state_dir = tempfile.mkdtemp(prefix="maza-mcp-newline-")
        config = Config(mode="demo", network="main", state_dir=state_dir, price_enabled=False,
                        audit_enabled=False, allow_send=True, max_send_maza="10", max_daily_maza="10",
                        confirm_send=False)
        config.validate()
        tools = MazaTools(config)
        payment = {"to_address": tools.backend.bob, "amount_maza": "1"}
        refused = tools.handle("preview_send", dict(payment, idempotency_key="newline-0001\n"))
        self.assertFalse(refused["ok"], refused)
        self.assertEqual(refused["error"]["code"], "invalid_argument")
        self.assertIn("idempotency_key", refused["error"]["message"])
        self.assertEqual(len(tools.backend.mempool), 0)
        right = tools.handle("preview_send", dict(payment, idempotency_key="newline-0001"))
        self.assertTrue(right["ok"], right)


class IndexerSegmentTests(unittest.TestCase):
    """The strings the indexer backend builds a URL path from."""

    def test_path_segments_refuse_a_trailing_newline(self):
        self.assertEqual(_txid_segment("ab" * 32), "ab" * 32)
        with self.assertRaises(BackendError) as caught:
            _txid_segment("ab" * 32 + "\n")
        self.assertEqual(caught.exception.reason, "invalid_txid")
        address = "M" + "F" * 33
        self.assertEqual(_address_segment(address), address)
        with self.assertRaises(BackendError) as caught:
            _address_segment(address + "\n")
        self.assertEqual(caught.exception.reason, "invalid_address")


class DeliberateWhitespaceTests(unittest.TestCase):
    """Amounts are different on purpose: space around a number is not part of it."""

    def test_an_amount_may_have_space_around_it_and_nothing_else(self):
        self.assertEqual(money.to_sats(" 1.5\n"), 150_000_000)
        with self.assertRaises(money.MoneyError):
            money.to_sats("1.5\nx")
        with self.assertRaises(money.MoneyError):
            money.to_sats("1\n.5")


class DaemonAmountTests(unittest.TestCase):
    """A figure the daemon reports as a JSON number comes back as the satoshis it was printed from."""

    EXACT_BELOW_SATS = 67_108_864 * 100_000_000  # 2**26 MAZA: above it a double's step is wider than a satoshi
    WIDEST_STEP_SATS = 48  # measured: one double step at the top of the money range

    def test_a_daemon_figure_round_trips_exactly_below_two_to_the_twenty_sixth_maza(self):
        rng = random.Random(2026)
        values = (list(range(1, 300)) + [10 ** k for k in range(16)] + [self.EXACT_BELOW_SATS - 1, self.EXACT_BELOW_SATS - 7]
                  + [rng.randrange(1, self.EXACT_BELOW_SATS) for _ in range(3000)])
        for sats in values:
            self.assertEqual(money.coins_to_sats(float(money.from_sats(sats))), sats, sats)

    def test_above_that_bound_a_figure_is_within_one_double_step_of_the_truth(self):
        rng = random.Random(2026)
        for _ in range(3000):
            sats = rng.randrange(self.EXACT_BELOW_SATS, money.MAX_MONEY_SATS + 1)
            self.assertLessEqual(abs(money.coins_to_sats(float(money.from_sats(sats))) - sats), self.WIDEST_STEP_SATS, sats)


if __name__ == "__main__":
    unittest.main()
