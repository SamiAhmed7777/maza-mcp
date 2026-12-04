"""Locks for merkle.py. The references live in THIS file, not in the module under test:

* a three-leaf root written out as plain hashlib calls that spell out the byte order;
* a second, recursive implementation of the same tree;
* one fact of Bitcoin-style blocks: a block with one transaction carries that
  transaction's id as its merkle root.

Which byte order the chain uses is not proven by this suite. The opt-in live tests compare
a proof against the merkleroot the indexer and the daemon report (tests/test_live_indexer.py,
tests/test_live_daemon.py); they are skipped unless their environment variable names a
service, and no run of them is attached to this packet. What is proven here, without a
network, is that the module keeps the order it has, so a later simplification cannot flip
it unnoticed.
"""
import hashlib
import os
import sys
import tempfile
import unittest

from maza_mcp import merkle
from maza_mcp.config import Config
from maza_mcp.tools import MazaTools

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from outcome_harness import value_of  # noqa: E402


def _sha(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def leaf(n):
    """A transaction id in the daemon's spelling: 64 hex characters."""
    return hashlib.sha256(b"maza-mcp merkle test leaf %d" % n).hexdigest()


def reference_root(ids):
    """Recursive reference: hashes arrive in display order and climb in internal order."""

    def climb(level):
        if len(level) == 1:
            return level[0]
        if len(level) % 2:
            level = level + [level[-1]]
        return climb([_sha(level[i] + level[i + 1]) for i in range(0, len(level), 2)])

    return climb([bytes.fromhex(x)[::-1] for x in ids])[::-1].hex()


def reference_branch(ids, pos):
    out, level = [], [bytes.fromhex(x)[::-1] for x in ids]
    while len(level) > 1:
        if len(level) % 2:
            level = level + [level[-1]]
        out.append(level[pos ^ 1])
        pos //= 2
        level = [_sha(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return [s[::-1].hex() for s in out]


class ExplicitTreeTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = leaf(1), leaf(2), leaf(3)

    def test_a_block_with_one_transaction_has_that_id_as_its_root(self):
        self.assertEqual(merkle.merkle_root([self.a]), self.a)
        self.assertEqual(merkle.merkle_branch([self.a], 0), ([], 0))
        self.assertTrue(merkle.verify_merkle_proof(self.a, self.a, [], 0))

    def test_an_odd_level_pairs_its_last_node_with_itself(self):
        # spelled out: display order is the reverse of the digest; pairing is
        # double_sha256(left + right); the lone third node meets itself
        a, b, c = (bytes.fromhex(x)[::-1] for x in (self.a, self.b, self.c))
        expected = _sha(_sha(a + b) + _sha(c + c))[::-1].hex()
        self.assertEqual(value_of(lambda: merkle.merkle_root([self.a, self.b, self.c]), "the root"), expected)

    def test_the_last_leafs_branch_starts_with_its_own_id(self):
        # in a three-transaction block the last one is paired with a copy of
        # itself, so the first sibling hash of its proof is that copy
        root = merkle.merkle_root([self.a, self.b, self.c])
        branch, pos = merkle.merkle_branch([self.a, self.b, self.c], 2)
        a, b = bytes.fromhex(self.a)[::-1], bytes.fromhex(self.b)[::-1]
        self.assertEqual(branch, [self.c, _sha(a + b)[::-1].hex()])
        self.assertEqual(pos, 2)
        self.assertTrue(merkle.verify_merkle_proof(self.c, root, branch, 2))
        self.assertFalse(merkle.verify_merkle_proof(self.c, root, branch, 0))
        self.assertFalse(merkle.verify_merkle_proof(self.c, root, branch, 1))

    def test_upper_case_spellings_verify_as_the_same_proof(self):
        root = merkle.merkle_root([self.a, self.b, self.c])
        branch, _pos = merkle.merkle_branch([self.a, self.b, self.c], 2)
        upper = [s.upper() for s in branch]
        self.assertTrue(merkle.verify_merkle_proof(self.c.upper(), root.upper(), upper, 2))


class ReferenceTests(unittest.TestCase):
    def test_roots_and_branches_match_a_second_implementation(self):
        for count in list(range(1, 34)) + [40, 64, 65, 100]:
            ids = [leaf(i) for i in range(count)]
            root = merkle.merkle_root(ids)
            self.assertEqual(root, reference_root(ids), count)
            for pos in range(count):
                branch, returned = value_of(lambda: merkle.merkle_branch(ids, pos), "the branch")
                self.assertEqual((branch, returned), (reference_branch(ids, pos), pos), (count, pos))
                self.assertTrue(merkle.verify_merkle_proof(ids[pos], root, branch, pos), (count, pos))

    def test_a_proof_fails_for_another_leaf_or_a_shifted_position(self):
        for count in (2, 3, 5, 8):
            ids = [leaf(i) for i in range(count)]
            root = merkle.merkle_root(ids)
            for pos in range(count):
                branch, _ = merkle.merkle_branch(ids, pos)
                for other in range(count):
                    if other != pos:
                        self.assertFalse(merkle.verify_merkle_proof(ids[other], root, branch, pos), (count, pos, other))
                if (pos ^ 1) < count:
                    self.assertFalse(merkle.verify_merkle_proof(ids[pos], root, branch, pos ^ 1), (count, pos))

    def test_the_climb_uses_the_internal_order(self):
        # the two readable mistakes: climbing the display spellings, or leaving the
        # digest unreversed at the end. Both give a different root.
        a, b = leaf(1), leaf(2)
        root = merkle.merkle_root([a, b])
        self.assertNotEqual(root, _sha(bytes.fromhex(a) + bytes.fromhex(b))[::-1].hex())
        self.assertNotEqual(root, _sha(bytes.fromhex(a)[::-1] + bytes.fromhex(b)[::-1]).hex())
        self.assertEqual(root, reference_root([a, b]))


class ArgumentTests(unittest.TestCase):
    def setUp(self):
        self.ids = [leaf(i) for i in range(3)]
        self.root = merkle.merkle_root(self.ids)
        self.branch, _ = merkle.merkle_branch(self.ids, 2)

    def test_a_position_at_or_beyond_the_tree_width_is_unprovable(self):
        # a branch of two levels covers a tree of width four: 0, 1, 2, 3
        self.assertFalse(merkle.verify_merkle_proof(leaf(1), self.root, self.branch, 3))
        with self.assertRaises(ValueError) as caught:
            merkle.check_proof_arguments(leaf(1), self.root, self.branch, 4)
        self.assertIn("pos must be < 2**len(branch) (4)", str(caught.exception))
        self.assertFalse(merkle.verify_merkle_proof(leaf(1), self.root, self.branch, 4))

    def test_malformed_arguments_are_named_and_verify_answers_false(self):
        good = [self.ids[0], self.root, self.branch, 0]
        cases = [
            (0, "abc", "txid must be exactly 64 hex characters"),
            (0, "0" * 63, "txid must be exactly 64 hex characters"),
            (1, "z" * 64, "merkleroot must be exactly 64 hex characters"),
            (2, self.branch[:1] + ["0" * 62], "branch must be a list of 64-hex-character strings"),
            (2, self.branch[0], "branch must be a list of 64-hex-character strings"),
            (3, True, "pos must be an integer >= 0"),
            (3, -1, "pos must be an integer >= 0"),
            (3, "0", "pos must be an integer >= 0"),
        ]
        for index, value, message in cases:
            arguments = list(good)
            arguments[index] = value
            with self.assertRaises(ValueError, msg=repr(value)) as caught:
                merkle.check_proof_arguments(*arguments)
            self.assertIn(message, str(caught.exception))
            self.assertFalse(merkle.verify_merkle_proof(*arguments), repr(value))

    def test_an_empty_list_has_no_root_or_branch(self):
        with self.assertRaises(ValueError):
            merkle.merkle_root([])
        with self.assertRaises(ValueError):
            merkle.merkle_branch([], 0)
        for index in (-1, 2):
            with self.assertRaises(ValueError):
                merkle.merkle_branch(self.ids[:2], index)


class ToolTests(unittest.TestCase):
    """The verify_merkle_proof tool: the schema bounds the branch at 32 sibling hashes."""

    def setUp(self):
        config = Config(mode="demo", network="main", state_dir=tempfile.mkdtemp(prefix="maza-mcp-merkle-"),
                        price_enabled=False, audit_enabled=False)
        config.validate()
        self.tools = MazaTools(config, secret=b"merkle-test-secret")
        self.ids = [leaf(i) for i in range(3)]
        self.root = merkle.merkle_root(self.ids)

    def test_the_tool_answers_valid_for_a_good_proof_and_names_a_bad_one(self):
        branch, pos = merkle.merkle_branch(self.ids, 2)
        good = self.tools.handle("verify_merkle_proof", {
            "txid": self.ids[2], "merkleroot": self.root, "merkle": branch, "pos": pos})
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["result"]["valid"], True)
        self.assertEqual(good["result"]["branch_length"], 2)
        bad = self.tools.handle("verify_merkle_proof", {
            "txid": self.ids[0], "merkleroot": self.root, "merkle": branch, "pos": pos})
        self.assertTrue(bad["ok"], bad)
        self.assertEqual(bad["result"]["valid"], False)
        malformed = self.tools.handle("verify_merkle_proof", {
            "txid": "abc", "merkleroot": self.root, "merkle": branch, "pos": pos})
        self.assertFalse(malformed["ok"], malformed)
        # the schema speaks first at the tool layer; the module's own wording is
        # covered by ArgumentTests
        self.assertIn("arguments.txid must be at least 64 characters (got 3)", malformed["error"]["message"])

    def test_the_tool_accepts_32_sibling_hashes_and_refuses_33(self):
        # 33 arbitrary sibling hashes: well-formed for the module, over the schema's bound
        base = {"txid": self.ids[0], "merkleroot": self.root, "pos": 5}
        thirty_two = self.tools.handle("verify_merkle_proof", dict(base, merkle=[leaf(100 + i) for i in range(32)]))
        self.assertTrue(thirty_two["ok"], thirty_two)
        self.assertEqual(thirty_two["result"]["branch_length"], 32)
        self.assertEqual(thirty_two["result"]["valid"], False)
        thirty_three = self.tools.handle("verify_merkle_proof", dict(base, merkle=[leaf(100 + i) for i in range(33)]))
        self.assertFalse(thirty_three["ok"], thirty_three)
        self.assertIn("at most 32 items (got 33)", thirty_three["error"]["message"])


if __name__ == "__main__":
    unittest.main()
