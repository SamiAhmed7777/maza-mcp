"""Live: a real MAZA indexer through IndexerBackend.

Read-only, mainnet data. Opt-in because it needs the network:

    MAZAMCP_TEST_INDEXER=https://your-indexer.example/indexer \
        python3 -m unittest tests.test_live_indexer

A merkle proof is fetched and verified locally, a block is read by height and
by hash, and a 404 shape is asserted. No wallet, no send: indexer mode has
no private state at all.

The indexer is someone else's service. A request it does not answer within the
bound is asked again a bounded number of times; a wrong answer is not.
"""

import os
import shutil
import tempfile
import time
import unittest

from maza_mcp.config import Config
from maza_mcp.tools import MazaTools

INDEXER = os.environ.get("MAZAMCP_TEST_INDEXER", "")


ATTEMPTS = 3        # requests in all, when the answer is that the indexer did not answer
PAUSE = 2.0


def _call(tools, name, **arguments):
    """One call. "indexer_unreachable" (no answer within the bound, or a dropped connection) is
    asked again, at most ATTEMPTS times in all. Any other answer, right or wrong, is returned."""
    for attempt in range(ATTEMPTS):
        envelope = tools.handle(name, arguments)
        if envelope["ok"] or envelope.get("error", {}).get("code") != "indexer_unreachable":
            return envelope
        if attempt < ATTEMPTS - 1:
            time.sleep(PAUSE)
    return envelope


def _expect_error(envelope, code, what):
    if envelope["ok"]:
        raise AssertionError("%s should have been refused (%s)" % (what, code))
    if envelope["error"]["code"] != code:
        raise AssertionError("%s: expected %s, got %s (%s)" % (what, code, envelope["error"]["code"],
                                                                envelope["error"]["message"]))


@unittest.skipUnless(INDEXER, "set MAZAMCP_TEST_INDEXER to a MAZA indexer base URL to run these tests")
class LiveIndexerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state_dir = tempfile.mkdtemp(prefix="maza-mcp-indexer-test-")  # removed with the class
        cls.config = Config(mode="indexer", indexer_url=INDEXER, indexer_timeout=20.0,
                            network="main", price_enabled=False, state_dir=cls.state_dir)
        cls.config.validate()
        cls.tools = MazaTools(cls.config)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.state_dir, ignore_errors=True)

    def _recent_block_with_an_address(self, height, look_back=12):
        """(height, block, transaction): the newest block at or below `height` whose first few
        transactions hold an output with an address. Fails if none of the last `look_back` does."""
        for candidate in range(height, height - look_back, -1):
            block = _call(self.tools, "get_block", height_or_hash=candidate)
            self.assertTrue(block["ok"], block)
            self.assertEqual(block["result"]["height"], candidate)
            for txid in block["result"]["txids"][:4]:
                tx = _call(self.tools, "get_transaction", txid=txid, resolve_inputs=True)
                if tx["ok"] and any(entry for out in tx["result"]["vout"] for entry in out["addresses"]):
                    return candidate, block, tx
        self.fail("no output with an address in the last %d blocks below height %d" % (look_back, height))

    def test_chain_reads_and_proofs(self):
        status = _call(self.tools, "get_status")
        self.assertTrue(status["ok"], status)
        chain = status["result"]["chain"]
        self.assertEqual(chain["chain"], "main")
        self.assertFalse(chain["simulated"])
        self.assertGreater(chain["height"], 2_000_000)  # mainnet passed 2.1M long before this test
        self.assertGreater(chain["indexed_transactions"], 3_000_000)  # the whole chain, indexed
        # absent while the indexer's stats call fails: said plainly, not raised as a KeyError
        self.assertIsNotNone(chain.get("addresses_indexed"), chain)
        self.assertGreater(chain["addresses_indexed"], 1_000_000)
        # indexer mode has no wallet: the wallet tools must say so, not pretend
        _expect_error(_call(self.tools, "get_wallet_info"), "tool_not_available",
                      "wallet tool with no wallet backend")

        # Which block is used does not matter to what this test shows, so it does not depend on
        # the tip: a block whose coinbase pays a bare public key carries no address at all.
        height, block, tx = self._recent_block_with_an_address(chain["height"] - 6)
        self.assertGreaterEqual(block["result"]["ntx"], 1)
        by_hash = _call(self.tools, "get_block", height_or_hash=block["result"]["hash"])
        # indexer-only mode serves blocks by HEIGHT; a hash is refused with the reason and the fix
        _expect_error(by_hash, "unsupported", "block by hash without a node")
        self.assertIn("MAZA_MCP_RPC_URL", by_hash["error"]["message"])
        _expect_error(_call(self.tools, "get_block", height_or_hash=999_999_999), "not_found", "far block")

        txid = tx["result"]["txid"]
        self.assertGreater(tx["result"]["output_total_sats"], 0)
        address = next((entry for out in tx["result"]["vout"] for entry in out["addresses"]), None)
        self.assertIsNotNone(address)
        self.assertEqual(address[0], "M")  # a mainnet address

        proof = _call(self.tools, "get_merkle_proof", height=height, txid=txid)
        # the indexer supplied the branch AND the block root: the answer names that source
        self.assertTrue(proof["ok"] and proof["result"]["verified"] is True, proof)
        self.assertIs(proof["result"]["indexer_internal_consistency"], True, proof)
        self.assertEqual(proof["result"]["root_source"], "indexer", proof)
        verified = _call(self.tools, "verify_merkle_proof", txid=txid, merkleroot=block["result"]["merkleroot"],
                         merkle=proof["result"]["merkle"], pos=proof["result"]["pos"])
        self.assertTrue(verified["ok"] and verified["result"]["valid"] is True)

        search = _call(self.tools, "search", query=str(height))
        self.assertTrue(search["ok"] and search["result"]["type"] == "block", search)


if __name__ == "__main__":
    unittest.main(verbosity=2)
