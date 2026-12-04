"""The indexer backend's read paths that the suite left unexercised before this module existed.

Measured with the line tracer on the suite before this file was added (2026-11-29): 29
statement lines of maza_mcp/backends/indexer.py did not run offline, among them the
whole of received() and search(), a coinbase input, an indexer whose stats, block or
health answers fail, an address with no history, and a proof whose block cannot be
read. Each test below is named after one of those.

Expected values come from the module docstring's stated contract (the API shapes; "a
height an integer"; path segments validated before they are concatenated) and from the
indexer's own API document (a search that matches nothing answers type "unknown"; the
history of one address holds its newest 100 rows), from arithmetic written out here
(confirmations = indexed height - row height + 1), and from percent-encoding spelled
out as literal text (RFC 3986: "/" is %2F, "?" %3F, "=" %3D, "&" %26, a space %20).
Nothing is read back from the backend's own output. The payloads are invented values in
the captured shapes, as in test_backends.py.
"""

import os
import sys
import unittest
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from test_backends import ADDRESS, BLOCK_HEIGHT, PREV_TXID, TX_A, TX_B, TX_C  # noqa: E402
from maza_mcp import merkle  # noqa: E402
from maza_mcp.addresses import inspect  # noqa: E402
from maza_mcp.backends import PROOF, READ, SEARCH, BackendError  # noqa: E402
from maza_mcp.backends.indexer import TIP_CACHE_S, IndexerBackend  # noqa: E402
from maza_mcp.money import MAX_MONEY_SATS  # noqa: E402
from outcome_harness import refusal_of, value_of  # noqa: E402

TIP = 100
BASE = "https://indexer.example"
HEALTH = {"ok": True, "height": TIP, "chain": "main", "txs_indexed": 3_000_000, "crawler_progress_age_s": 3.0}
STATS = {"height": TIP, "total_txs": 3_000_000, "address_count": 4_000_000}
BLOCK = {"height": BLOCK_HEIGHT, "hash": "f4" * 32, "merkleroot": "ab" * 32, "ntx": 1, "time": 1700000000,
         "difficulty": 1234.5, "txids": [TX_A], "txids_truncated": False}
ADDRESS_PATH = "/api/v0/address/%s" % ADDRESS


def path_of(url):
    parts = urlsplit(url)
    return parts.path + (("?" + parts.query) if parts.query else "")


def answering(payloads, failing=()):
    """fetch(url, timeout, headers) -> (ok, payload, status, reason): the listed paths answered with 200,
    the failing ones with 500, every other path with 404 (the indexer's answer for anything unknown)."""
    def fetch(url, timeout, headers):
        key = path_of(url)
        if key in failing:
            return False, {"error": "database is locked"}, 500, "Internal Server Error"
        if key in payloads:
            return True, payloads[key], 200, "OK"
        return False, {"error": "not found"}, 404, "Not Found"
    return fetch


def recording(fetch):
    seen = []

    def wrapped(url, timeout, headers):
        seen.append(url)
        return fetch(url, timeout, headers)
    return wrapped, seen


def backend(fetch, clock=None):
    return IndexerBackend(BASE, timeout=5.0, network="main", fetch=fetch, clock=clock or (lambda: 1000.0))


def row(txid, height, value_sats, direction):
    return {"txid": txid, "height": height, "time": 1700000000, "value_sats": value_sats, "direction": direction}


def history(rows):
    return {"/health": HEALTH, ADDRESS_PATH: {"address": ADDRESS, "balance_sats": 1, "tx_count": len(rows),
                                              "truncated": False, "txs": rows}}


# confirmations = indexed height - row height + 1, so with the index at 100 the three incoming
# rows below carry 3, 2 and 1 confirmations
IN_3 = row(TX_A, 98, 5_000_000, "in")
IN_2 = row(TX_B, 99, 2_500_000, "in")
IN_1 = row(TX_C, TIP, 1_000_000, "in")
OUTGOING = row(TX_A, 97, 7_000_000, "out")
NO_HEIGHT = row(TX_B, None, 9_000_000, "in")
NO_VALUE = row(TX_C, 96, None, "in")


class ReceivedTests(unittest.TestCase):
    def setUp(self):
        self.fetch, self.seen = recording(answering(history([IN_3, IN_2, IN_1, OUTGOING, NO_HEIGHT, NO_VALUE])))
        self.indexer = backend(self.fetch)

    def test_received_sums_incoming_coins_and_leaves_outgoing_ones_out(self):
        self.assertEqual(self.indexer.received(ADDRESS), 5_000_000 + 2_500_000 + 1_000_000 + 0)

    def test_a_payment_is_counted_once_it_has_minconf_confirmations(self):
        for minconf, expected in ((1, 8_500_000), (2, 7_500_000), (3, 5_000_000), (4, 0)):
            self.assertEqual(self.indexer.received(ADDRESS, minconf=minconf), expected, minconf)

    def test_a_row_without_a_height_or_without_a_value_adds_nothing(self):
        sparse = backend(answering(history([NO_HEIGHT, NO_VALUE])))
        self.assertEqual(sparse.received(ADDRESS), 0)

    def test_an_address_the_indexer_has_no_history_for_has_received_nothing(self):
        self.assertEqual(backend(answering({"/health": HEALTH})).received(ADDRESS), 0)

    def test_the_indexed_height_is_read_once_inside_the_cache_window(self):
        self.indexer.received(ADDRESS)
        self.indexer.received(ADDRESS)
        paths = [path_of(url) for url in self.seen]
        self.assertEqual((paths.count("/health"), paths.count(ADDRESS_PATH)), (1, 2))

    def test_the_indexed_height_is_read_again_once_the_cache_window_has_passed(self):
        now = [1000.0]
        self.indexer = backend(self.fetch, clock=lambda: now[0])
        self.indexer.received(ADDRESS)
        now[0] += TIP_CACHE_S
        self.indexer.received(ADDRESS)
        self.assertEqual([path_of(url) for url in self.seen].count("/health"), 2)

    def test_received_reads_the_whole_history_the_indexer_keeps(self):
        # twelve incoming payments of 1,000 satoshis in blocks 60 to 71 (30 to 41 confirmations deep
        # at an index height of 100): the total asks for the full history, not a first page
        rows = [row(TX_A, 60 + index, 1_000, "in") for index in range(12)]
        self.assertEqual(backend(answering(history(rows))).received(ADDRESS), 12 * 1_000)

    def test_history_rows_carry_no_confirmation_count_of_their_own(self):
        # the indexer's history rows hold txid, height, time, value_sats and direction: confirmations
        # are left to the caller, who knows the tip
        info = self.indexer.address_info(ADDRESS)
        self.assertEqual(len(info["txs"]), 6)
        self.assertEqual([entry["confirmations"] for entry in info["txs"]], [None] * 6)
        self.assertEqual((info["txs"][0]["txid"], info["txs"][0]["direction"], info["truncated"]), (TX_A, "in", False))

    def test_a_malformed_address_is_refused_before_any_request(self):
        seen_fetch, seen = recording(answering(history([IN_3])))
        with self.assertRaises(BackendError) as refused:
            backend(seen_fetch).received("M" + "F" * 33 + "/..")
        self.assertEqual((refused.exception.reason, seen), ("invalid_address", []))


class SearchTests(unittest.TestCase):
    def search_with(self, payloads, query):
        fetch, seen = recording(answering(payloads))
        try:
            return backend(fetch).search(query), seen
        except BackendError as exc:
            return exc, seen

    def test_search_strips_the_query_and_returns_the_indexers_answer(self):
        answer, seen = self.search_with({"/api/v0/search?q=6": {"type": "block", "query": "6"}}, "  6  ")
        self.assertEqual(answer, {"type": "block", "query": "6", "source": "indexer"})
        self.assertEqual([path_of(url) for url in seen], ["/api/v0/search?q=6"])

    def test_a_query_that_matches_nothing_is_the_unknown_the_indexer_reports(self):
        answer, _ = self.search_with({"/api/v0/search?q=zzz": {"type": "unknown", "query": "zzz"}}, "zzz")
        self.assertEqual(answer, {"type": "unknown", "query": "zzz", "source": "indexer"})

    def test_search_encodes_the_query_so_it_cannot_be_url_syntax(self):
        answer, seen = self.search_with({"/api/v0/search?q=a%2Fb%3Fc%3Dd%26e%20f": {"type": "unknown"}}, "a/b?c=d&e f")
        self.assertEqual(path_of(seen[0]), "/api/v0/search?q=a%2Fb%3Fc%3Dd%26e%20f")
        self.assertEqual(answer, {"type": "unknown", "query": "a/b?c=d&e f", "source": "indexer"})

    def test_a_query_longer_than_120_characters_is_refused_without_a_request(self):
        failure, seen = self.search_with({}, "x" * 121)
        self.assertEqual((failure.reason, seen), ("invalid_query", []))

    def test_a_query_of_exactly_120_characters_is_searched(self):
        answer, seen = self.search_with({}, "x" * 120)
        self.assertEqual([path_of(url) for url in seen], ["/api/v0/search?q=" + "x" * 120])
        self.assertEqual(answer.reason, "indexer_http_404")   # nothing answered it: the status is named

    def test_a_query_that_is_not_text_is_searched_as_its_text(self):
        answer, seen = self.search_with({"/api/v0/search?q=42": {"type": "block"}}, 42)
        self.assertEqual((path_of(seen[0]), answer), ("/api/v0/search?q=42",
                                                      {"type": "block", "query": "42", "source": "indexer"}))


class CapabilitiesTests(unittest.TestCase):
    def test_the_indexer_offers_reads_search_and_proofs_and_no_wallet(self):
        offered = backend(answering({})).capabilities()
        self.assertEqual(offered, {READ, SEARCH, PROOF})
        self.assertEqual(offered & {"wallet", "spend", "admin"}, set())


class DegradedIndexerTests(unittest.TestCase):
    def test_stats_that_fail_leave_the_health_figures_and_no_address_count(self):
        indexer = backend(answering({"/health": HEALTH, "/api/v0/stats": STATS}, failing={"/api/v0/stats"}))
        status = value_of(indexer.status, "the status")
        self.assertEqual((status["indexed_transactions"], status["height"], status["source"]), (3_000_000, TIP, "indexer"))
        self.assertNotIn("addresses_indexed", status)
        self.assertEqual(status["warnings"], [])

    def test_stats_that_answer_carry_their_totals(self):
        status = backend(answering({"/health": HEALTH, "/api/v0/stats": STATS})).status()
        self.assertEqual((status["indexed_transactions"], status["addresses_indexed"]), (3_000_000, 4_000_000))

    def test_an_indexer_that_reports_itself_unhealthy_is_flagged(self):
        status = backend(answering({"/health": dict(HEALTH, ok=False)})).status()
        self.assertEqual(status["ok"], False)
        self.assertEqual(status["warnings"], ["The indexer reports it is not healthy."])

    def test_a_crawler_stalled_for_more_than_five_minutes_is_flagged(self):
        stalled = backend(answering({"/health": dict(HEALTH, crawler_progress_age_s=301.7)})).status()
        self.assertEqual(stalled["warnings"], ["The indexer crawler has not made progress for 301 seconds."])
        for age in (300, 0, 12.5, None):
            fresh = backend(answering({"/health": dict(HEALTH, crawler_progress_age_s=age)})).status()
            self.assertEqual(fresh["warnings"], [], age)
        # a string where an age belongs is malformed remote data: it is refused, not read as "fresh"
        # (this used to be accepted silently, which is the leniency the merkle-root defect names)
        refused = refusal_of(lambda: backend(answering(
            {"/health": dict(HEALTH, crawler_progress_age_s="301")})).status(), BackendError)
        self.assertEqual(refused.reason, "indexer_bad_response")

    def test_an_indexer_on_another_chain_is_flagged_with_both_names(self):
        status = backend(answering({"/health": dict(HEALTH, chain="test")})).status()
        self.assertEqual(status["warnings"], ["The indexer serves the test chain; this server is configured for main."])

    def test_a_health_answer_without_a_height_is_a_bad_response_where_the_tip_is_needed(self):
        # measured before the fix: block() read the tip first, so a malformed health answer failed the block too
        payloads = {"/health": {"ok": True}, ADDRESS_PATH: history([IN_3])[ADDRESS_PATH]}
        served = backend(answering(dict(payloads, **{"/api/v0/block/6": BLOCK}))).block(6)
        self.assertEqual((served["hash"], served["confirmations"]), (BLOCK["hash"], None))
        with self.assertRaises(BackendError) as broken:
            backend(answering(payloads)).received(ADDRESS)
        self.assertEqual(broken.exception.reason, "indexer_bad_response")

    def test_confirmations_count_from_the_indexed_height_including_the_block_itself(self):
        # 100 - 6 + 1: the block that holds the transaction counts as its first confirmation
        fetch, _ = recording(answering({"/health": HEALTH, "/api/v0/block/6": BLOCK}))
        self.assertEqual(backend(fetch).block(6)["confirmations"], TIP - 6 + 1)

    def test_confirmations_stay_unknown_when_the_tip_cannot_be_read(self):
        fetch = answering({"/api/v0/block/6": BLOCK}, failing={"/health"})
        block = value_of(lambda: backend(fetch).block(6), "the block")
        self.assertEqual((block["hash"], block["height"], block["confirmations"]), (BLOCK["hash"], 6, None))

    def test_a_status_answer_refreshes_the_known_tip(self):
        # a tip that is already known is refreshed by a status answer, so the next reader inside
        # the cache window is spared another health request
        now = [1000.0]
        fetch, seen = recording(answering({"/health": dict(HEALTH, height=120),
                                           "/api/v0/stats": {"address_count": 5, "total_txs": 10}}))
        indexer = backend(fetch, clock=lambda: now[0])
        self.assertEqual(indexer._indexed_height(), 120)
        now[0] += TIP_CACHE_S + 1
        self.assertEqual(indexer.status()["height"], 120)
        now[0] += 1
        self.assertEqual(indexer._indexed_height(), 120)
        self.assertEqual([path_of(url) for url in seen], ["/health", "/health", "/api/v0/stats"])

    def test_blocktime_stays_unknown_when_the_block_cannot_be_read(self):
        transaction = {"txid": TX_A, "height": 6, "confirmations": 95, "blockhash": BLOCK["hash"], "size": 100, "hex": "00",
                       "vin": [], "vout": [{"n": 0, "addresses": [ADDRESS], "value_sats": 1_000, "script_type": "p2pkh"}]}
        indexer = backend(answering({"/api/v0/tx/%s" % TX_A: transaction}))
        result = value_of(lambda: indexer.transaction(TX_A), "the transaction")
        self.assertEqual((result["txid"], result["blocktime"], result["output_total_sats"]), (TX_A, None, 1_000))

    def test_a_coinbase_input_names_no_previous_output_and_no_fee(self):
        transaction = {"txid": TX_A, "height": None, "vin": [{"coinbase": True, "value_sats": None}],
                       "vout": [{"n": 0, "addresses": [ADDRESS], "value_sats": 50_000_000, "script_type": "p2pkh"}]}
        result = backend(answering({"/api/v0/tx/%s" % TX_A: transaction})).transaction(TX_A)
        self.assertEqual(result["vin"], [{"txid": None, "vout": None, "coinbase": True, "value_sats": None, "addresses": []}])
        self.assertEqual((result["input_total_sats"], result["output_total_sats"], result["fee_sats"]), (None, 50_000_000, None))

    def test_an_input_whose_value_is_not_an_integer_is_refused(self):
        # changed with the value_sats validation: a string is malformed remote data, so the answer is
        # refused with the module's own error code instead of a silently unknown fee
        transaction = {"txid": TX_B, "height": None,
                       "vin": [{"txid": PREV_TXID, "vout": 0, "addresses": [ADDRESS], "value_sats": "500"}],
                       "vout": [{"n": 0, "addresses": [ADDRESS], "value_sats": 500, "script_type": "p2pkh"}]}
        refused = refusal_of(lambda: backend(answering({"/api/v0/tx/%s" % TX_B: transaction})).transaction(TX_B),
                             BackendError)
        self.assertEqual(refused.reason, "indexer_bad_response")

    def test_an_output_without_a_value_leaves_its_total_and_the_fee_unknown(self):
        # No false zero: an output without a value leaves the output total and the fee unknown.
        whole = {"txid": TX_A,
                 "vin": [{"txid": PREV_TXID, "vout": 0, "addresses": [ADDRESS], "value_sats": 900}],
                 "vout": [{"n": 0, "addresses": [ADDRESS], "value_sats": 800, "script_type": "p2pkh"}]}
        result = backend(answering({"/api/v0/tx/%s" % TX_A: whole})).transaction(TX_A)
        self.assertEqual((result["input_total_sats"], result["output_total_sats"], result["fee_sats"]),
                         (900, 800, 100))
        partial = dict(whole, txid=TX_B, vout=[{"n": 0, "addresses": [ADDRESS], "script_type": "p2pkh"}])
        result = backend(answering({"/api/v0/tx/%s" % TX_B: partial})).transaction(TX_B)
        self.assertEqual((result["input_total_sats"], result["output_total_sats"], result["fee_sats"]),
                         (900, None, None))

    def test_an_address_with_no_history_has_a_clean_zero_balance(self):
        info = value_of(lambda: backend(answering({"/health": HEALTH})).address_info(ADDRESS), "the address")
        report = inspect(ADDRESS)
        self.assertEqual((info["balance_sats"], info["tx_count"], info["truncated"], info["txs"]), (0, 0, False, []))
        self.assertEqual((info["network"], info["kind"], info["in_wallet"]), (report["network"], report["kind"], None))

    def test_a_proof_whose_block_cannot_be_read_is_left_unverified(self):
        # changed with the anchoring fix: with no block answer nothing is anchored, so the proof's own
        # root is no longer echoed as the block's merkleroot (it is kept as proof_merkleroot only)
        proof = {"height": 6, "blockhash": BLOCK["hash"], "txid": TX_A, "merkleroot": BLOCK["merkleroot"],
                 "merkle": [], "pos": 0}
        fetch = answering({"/api/v0/proof/6/%s" % TX_A: proof}, failing={"/api/v0/block/6"})
        result = backend(fetch).proof(6, TX_A)
        self.assertEqual((result["verified"], result.get("indexer_internal_consistency"), result["merkleroot"],
                          result.get("proof_merkleroot"), result["source"]),
                         (None, None, None, BLOCK["merkleroot"], "indexer"))

    def test_a_block_at_a_missing_height_names_the_indexed_height(self):
        fetch, _ = recording(answering({"/health": HEALTH}))
        with self.assertRaises(BackendError) as missing:
            backend(fetch).block(77)
        self.assertEqual((missing.exception.reason, missing.exception.message), (
            "not_found", "No block at height 77 is indexed (the indexer is at height 100)."))

    def test_a_block_at_a_missing_height_is_not_found_even_when_the_tip_cannot_be_read(self):
        fetch, _ = recording(answering({}, failing={"/health"}))
        with self.assertRaises(BackendError) as missing:
            backend(fetch).block(77)
        self.assertEqual((missing.exception.reason, missing.exception.message), (
            "not_found", "No block at height 77 is indexed (the indexer is at an unknown height)."))

    def test_the_block_cache_is_bounded_and_serves_a_repeated_height_from_memory(self):
        blocks = {"/api/v0/block/%d" % height: dict(BLOCK, height=height) for height in range(200)}
        fetch, seen = recording(answering(dict(blocks, **{"/health": HEALTH})))
        indexer = backend(fetch)
        for height in range(200):
            indexer._cached_block(height)
        paths = [path_of(url) for url in seen]
        self.assertEqual((sum(1 for path in paths if path.startswith("/api/v0/block/")), paths.count("/health")), (200, 1))
        self.assertLessEqual(len(indexer._blocks), 65)
        indexer._cached_block(199)
        self.assertEqual(len(seen), 201)


class ProofHonestyTests(unittest.TestCase):
    """A root the indexer itself supplied proves internal consistency, never verification.

    The indexer answers the proof AND the block the root comes from, so the check below can only
    say "this branch matches the root in the indexer's own block answer". The answer must name that
    (``root_source``, ``indexer_internal_consistency``) instead of leaving ``verified`` to be read as
    independent proof, and it must never check the branch against the root the proof payload carries
    - that would make every self-consistent payload pass by construction.
    """

    def setUp(self):
        self.ids = [TX_A, TX_B, TX_C]
        self.root = merkle.merkle_root(self.ids)
        self.branch, self.pos = merkle.merkle_branch(self.ids, 2)
        self.proof_path = "/api/v0/proof/%d/%s" % (BLOCK_HEIGHT, TX_C)
        self.block_path = "/api/v0/block/%d" % BLOCK_HEIGHT

    def proof_answer(self, block, proof_root=None, branch=None, pos=None):
        payloads = {self.block_path: block,
                    self.proof_path: {"height": BLOCK_HEIGHT, "blockhash": block.get("hash"), "txid": TX_C,
                                      "merkleroot": self.root if proof_root is None else proof_root,
                                      "merkle": self.branch if branch is None else branch,
                                      "pos": self.pos if pos is None else pos}}
        return backend(answering(payloads)).proof(BLOCK_HEIGHT, TX_C)

    def test_a_consistent_branch_is_labelled_indexer_internal_consistency(self):
        result = value_of(lambda: self.proof_answer(dict(BLOCK, merkleroot=self.root)), "the proof")
        # `verified` here means "climbs the root the same service reported", and the answer says so:
        # the root's source is named and the same result is reported under an honest field name
        self.assertIs(result["verified"], True)
        self.assertIs(result.get("indexer_internal_consistency"), True)
        self.assertEqual(result.get("root_source"), "indexer")
        self.assertEqual(result["merkleroot"], self.root)

    def test_a_branch_that_does_not_climb_to_the_blocks_root_is_inconsistent(self):
        result = self.proof_answer(dict(BLOCK, merkleroot=self.root), branch=["ee" + "0" * 62])
        self.assertIs(result["verified"], False)
        self.assertIs(result.get("indexer_internal_consistency"), False)
        self.assertEqual(result.get("root_source"), "indexer")

    def test_a_self_consistent_proof_is_checked_against_the_blocks_root_not_its_own(self):
        # the proof names a root its own branch climbs to; the block names another one
        result = self.proof_answer(dict(BLOCK, merkleroot=self.root), proof_root=merkle.merkle_root([TX_C]),
                                   branch=[], pos=0)
        self.assertEqual(result["merkleroot"], self.root)         # the block's root, not the proof's
        self.assertEqual(result.get("proof_merkleroot"), merkle.merkle_root([TX_C]))  # the claim, echoed
        self.assertIs(result["verified"], False)
        self.assertIs(result.get("indexer_internal_consistency"), False)

    def test_a_block_without_a_usable_root_is_refused_rather_than_checked_against_the_proofs_root(self):
        # a block answer with no merkleroot, or one that is not a 64-hex root, cannot anchor anything:
        # falling back to the proof's own root would make the check circular
        without_root = {key: value for key, value in BLOCK.items() if key != "merkleroot"}
        for block in (without_root, dict(without_root, merkleroot=None), dict(without_root, merkleroot="ab" * 2),
                      dict(without_root, merkleroot=1234)):
            indexer = backend(answering({self.block_path: block,
                                         self.proof_path: {"height": BLOCK_HEIGHT, "blockhash": BLOCK["hash"],
                                                           "txid": TX_C, "merkleroot": self.root,
                                                           "merkle": self.branch, "pos": self.pos}}))
            refused = refusal_of(lambda: indexer.proof(BLOCK_HEIGHT, TX_C), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", block.get("merkleroot"))


class MalformedValueTests(unittest.TestCase):
    """A satoshi value the indexer reports is data, not a number to trust: it is checked before
    any arithmetic sees it, and a bad one is refused instead of escaping as a TypeError or being
    counted as 1 because a bool is an int in Python."""

    def transaction_with(self, vin, vout):
        transaction = {"txid": TX_A, "height": None, "vin": vin, "vout": vout}
        return backend(answering({"/api/v0/tx/%s" % TX_A: transaction}))

    def refused_value(self, vin, vout):
        return refusal_of(lambda: self.transaction_with(vin, vout).transaction(TX_A), BackendError)

    def test_an_output_value_that_is_text_is_refused_not_raised_as_a_type_error(self):
        refused = self.refused_value([], [{"n": 0, "addresses": [ADDRESS], "value_sats": "500", "script_type": "p2pkh"}])
        self.assertEqual(refused.reason, "indexer_bad_response")

    def test_a_boolean_output_value_is_not_counted_as_one_satoshi(self):
        refused = self.refused_value([], [{"n": 0, "addresses": [ADDRESS], "value_sats": True, "script_type": "p2pkh"}])
        self.assertEqual(refused.reason, "indexer_bad_response")

    def test_a_boolean_input_value_is_not_counted_as_one_satoshi(self):
        refused = self.refused_value([{"txid": PREV_TXID, "vout": 0, "addresses": [ADDRESS], "value_sats": False}],
                                     [{"n": 0, "addresses": [ADDRESS], "value_sats": 500, "script_type": "p2pkh"}])
        self.assertEqual(refused.reason, "indexer_bad_response")

    def test_a_negative_value_is_refused(self):
        for vin, vout in (([], [{"n": 0, "addresses": [], "value_sats": -1, "script_type": "p2pkh"}]),
                          ([{"txid": PREV_TXID, "vout": 0, "addresses": [], "value_sats": -500}],
                           [{"n": 0, "addresses": [], "value_sats": 400, "script_type": "p2pkh"}])):
            self.assertEqual(self.refused_value(vin, vout).reason, "indexer_bad_response", (vin, vout))

    def test_a_value_above_the_money_supply_is_refused(self):
        for value in (MAX_MONEY_SATS + 1, 2 ** 70):
            self.assertEqual(self.refused_value([], [{"n": 0, "addresses": [], "value_sats": value}]).reason,
                             "indexer_bad_response", value)

    def test_a_fractional_value_is_refused(self):
        self.assertEqual(self.refused_value([], [{"n": 0, "addresses": [], "value_sats": 1.5}]).reason,
                         "indexer_bad_response")

    def test_a_value_at_the_money_supply_and_zero_are_both_whole_satoshis(self):
        result = value_of(lambda: self.transaction_with(
            [], [{"n": 0, "addresses": [], "value_sats": MAX_MONEY_SATS, "script_type": "p2pkh"},
                 {"n": 1, "addresses": [], "value_sats": 0, "script_type": "p2pkh"}]).transaction(TX_A), "the transaction")
        self.assertEqual(result["output_total_sats"], MAX_MONEY_SATS)

    def test_a_boolean_history_value_is_not_counted_as_one_satoshi(self):
        rows = [row(TX_A, 99, True, "in"), row(TX_B, 99, 1_000, "in")]
        refused = refusal_of(lambda: backend(answering(history(rows))).received(ADDRESS), BackendError)
        self.assertEqual(refused.reason, "indexer_bad_response")

    def test_a_history_value_that_is_text_is_refused_not_raised_as_a_type_error(self):
        rows = [row(TX_A, 99, "500", "in")]
        refused = refusal_of(lambda: backend(answering(history(rows))).received(ADDRESS), BackendError)
        self.assertEqual(refused.reason, "indexer_bad_response")


class TransactionIdentityTests(unittest.TestCase):
    """The answer must describe the transaction that was asked for.

    The indexer is a remote service: a faulty or malicious one can answer the path for one txid
    with the body of another. Returning the body's own txid in preference to the requested one
    (or relabelling a foreign body with the requested txid) would hand the caller a different
    transaction under the name of the one it asked for, so a body that names another transaction
    is refused. A body that names none is labelled with the requested txid, and the same txid in
    another case is the same transaction.
    """

    ABSENT = object()
    BODY = {"height": None, "vin": [],
            "vout": [{"n": 0, "addresses": [ADDRESS], "value_sats": 1_000, "script_type": "p2pkh"}]}

    def answer_naming(self, reported):
        body = dict(self.BODY)
        if reported is not self.ABSENT:
            body["txid"] = reported
        return backend(answering({"/api/v0/tx/%s" % TX_A: body}))

    def test_an_answer_that_names_another_transaction_is_refused_not_relabelled(self):
        for reported in (TX_B, TX_B.upper(), "", 1234, {"txid": TX_B}, ["txid"]):
            refused = refusal_of(lambda: self.answer_naming(reported).transaction(TX_A), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(reported))

    def test_an_answer_that_names_the_requested_transaction_in_another_case_is_the_same_transaction(self):
        result = value_of(lambda: self.answer_naming(TX_A.upper()).transaction(TX_A), "the transaction")
        self.assertEqual(result["txid"], TX_A)

    def test_an_answer_that_names_no_transaction_is_labelled_with_the_one_asked_for(self):
        result = value_of(lambda: self.answer_naming(self.ABSENT).transaction(TX_A), "the transaction")
        self.assertEqual(result["txid"], TX_A)


class ResponseIdentityTests(unittest.TestCase):
    """The indexer's answers are remote data. The shapes, and the identifiers inside them, are
    checked before anything is made of them: a body that names another block or another proof is
    refused, and a malformed array entry is ``indexer_bad_response`` - never an AttributeError
    escaping from a ``.get()`` on a string, and never a foreign body passed off as the one asked for.
    """

    BLOCK_PATH = "/api/v0/block/%d" % BLOCK_HEIGHT
    PROOF_PATH = "/api/v0/proof/%d/%s" % (BLOCK_HEIGHT, TX_C)
    PROOF = {"height": BLOCK_HEIGHT, "blockhash": BLOCK["hash"], "txid": TX_C,
             "merkleroot": BLOCK["merkleroot"], "merkle": [], "pos": 0}

    def refused(self, payloads, call, expected=BackendError):
        return refusal_of(lambda: call(backend(answering(payloads))), expected)

    def test_a_block_answer_that_names_another_height_is_refused(self):
        for reported in (BLOCK_HEIGHT + 1, 0, str(BLOCK_HEIGHT), True, None):
            with self.subTest(reported=reported):
                refused = self.refused({self.BLOCK_PATH: dict(BLOCK, height=reported)},
                                       lambda indexer: indexer.block(BLOCK_HEIGHT))
                self.assertEqual(refused.reason, "indexer_bad_response", repr(reported))

    def test_a_block_answer_whose_txids_are_not_identifiers_is_refused(self):
        for txids in ("not-a-list", [TX_A, "zz"], [TX_A, 7], {"a": 1}):
            with self.subTest(txids=txids):
                refused = self.refused({self.BLOCK_PATH: dict(BLOCK, txids=txids)},
                                       lambda indexer: indexer.block(BLOCK_HEIGHT))
                self.assertEqual(refused.reason, "indexer_bad_response", repr(txids))

    def test_a_block_answer_whose_hash_is_not_an_identifier_is_refused(self):
        for value in ("zz", 7, "ab" * 2):
            with self.subTest(value=value):
                refused = self.refused({self.BLOCK_PATH: dict(BLOCK, hash=value)},
                                       lambda indexer: indexer.block(BLOCK_HEIGHT))
                self.assertEqual(refused.reason, "indexer_bad_response", repr(value))

    def test_a_proof_answered_for_another_transaction_or_height_is_refused(self):
        for change in ({"txid": TX_B}, {"height": BLOCK_HEIGHT + 1}, {"txid": 7}, {"txid": None}):
            with self.subTest(change=change):
                refused = self.refused({self.PROOF_PATH: dict(self.PROOF, **change)},
                                       lambda indexer: indexer.proof(BLOCK_HEIGHT, TX_C))
                self.assertEqual(refused.reason, "indexer_bad_response", repr(change))

    def test_a_proof_branch_that_is_not_a_list_of_hashes_is_refused(self):
        for branch in ("abc", [TX_A, "zz"], [7]):
            with self.subTest(branch=branch):
                refused = self.refused({self.PROOF_PATH: dict(self.PROOF, merkle=branch)},
                                       lambda indexer: indexer.proof(BLOCK_HEIGHT, TX_C))
                self.assertEqual(refused.reason, "indexer_bad_response", repr(branch))

    def test_a_transaction_answer_whose_inputs_or_outputs_are_not_objects_is_refused(self):
        for vin, vout in ((["junk"], []), ([], ["junk"]), ([7], []), ({"a": 1}, [])):
            with self.subTest(vin=vin, vout=vout):
                body = {"txid": TX_A, "height": None, "vin": vin, "vout": vout}
                refused = self.refused({"/api/v0/tx/%s" % TX_A: body},
                                       lambda indexer: indexer.transaction(TX_A))
                self.assertEqual(refused.reason, "indexer_bad_response", (vin, vout))

    def test_an_input_or_output_whose_addresses_are_not_a_list_of_strings_is_refused(self):
        bodies = (
            {"txid": TX_A, "height": None,
             "vin": [{"txid": PREV_TXID, "vout": 0, "addresses": "abc", "value_sats": 5}],
             "vout": [{"n": 0, "addresses": [ADDRESS], "value_sats": 5, "script_type": "p2pkh"}]},
            {"txid": TX_A, "height": None, "vin": [],
             "vout": [{"n": 0, "addresses": [ADDRESS, 7], "value_sats": 5, "script_type": "p2pkh"}]},
            {"txid": TX_A, "height": None, "vin": [],
             "vout": [{"n": "0", "addresses": [ADDRESS], "value_sats": 5, "script_type": "p2pkh"}]},
        )
        for body in bodies:
            with self.subTest(body=body):
                refused = self.refused({"/api/v0/tx/%s" % TX_A: body},
                                       lambda indexer: indexer.transaction(TX_A))
                self.assertEqual(refused.reason, "indexer_bad_response", body)

    def test_a_history_that_is_not_a_list_of_rows_is_refused(self):
        for txs in ("abc", [7], [{"txid": TX_A, "height": 6, "value_sats": 5, "direction": "in"}, "junk"]):
            with self.subTest(txs=txs):
                payload = {"address": ADDRESS, "balance_sats": 5, "tx_count": 1, "truncated": False, "txs": txs}
                refused = self.refused({ADDRESS_PATH: payload},
                                       lambda indexer: indexer.address_info(ADDRESS))
                self.assertEqual(refused.reason, "indexer_bad_response", repr(txs))

    def test_a_history_row_whose_txid_is_not_an_identifier_is_refused(self):
        payload = {"address": ADDRESS, "balance_sats": 5, "tx_count": 1, "truncated": False,
                   "txs": [{"txid": "zz", "height": 6, "value_sats": 5, "direction": "in"}]}
        refused = self.refused({ADDRESS_PATH: payload}, lambda indexer: indexer.address_info(ADDRESS))
        self.assertEqual(refused.reason, "indexer_bad_response")


class HealthHeightTests(unittest.TestCase):
    """The height in the indexer's health answer is data like any other satoshi value: a plain
    non-negative integer. A bool is an int in Python but not a height, and a negative number is
    not a height either; either one would flow into the tip cache and into confirmation
    arithmetic, so it is refused where the tip is read instead of being served back as the tip.
    """

    def test_a_health_height_that_is_a_bool_or_negative_is_refused_where_the_tip_is_needed(self):
        for bad in (True, False, -1, -100):
            payloads = dict(history([IN_3]), **{"/health": dict(HEALTH, height=bad)})
            refused = refusal_of(lambda: backend(answering(payloads)).received(ADDRESS), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(bad))

    def test_a_malformed_health_height_is_refused_by_status_and_never_cached(self):
        # status() used to serve the raw health height and cache it; it is checked before it is
        # served, so a malformed one is refused and nothing is kept for the cache window
        for bad in (True, -1):
            now = [1000.0]
            indexer = backend(answering({"/health": dict(HEALTH, height=bad), "/api/v0/stats": STATS}),
                              clock=lambda: now[0])
            refused = refusal_of(indexer.status, BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(bad))
            self.assertIsNone(indexer._tip)


class HeightTests(unittest.TestCase):
    def test_a_height_that_is_not_a_plain_non_negative_integer_is_refused_before_any_request(self):
        # measured before the fix: True and 1.5 were cut to 1 and block 1 was looked up; None raised TypeError
        for bad in (True, 1.5, -1, None, [6]):
            fetch, seen = recording(answering({"/health": HEALTH, "/api/v0/block/6": BLOCK}))
            with self.assertRaises(BackendError) as refused:
                backend(fetch).block(bad)
            self.assertEqual(refused.exception.reason, "invalid_height", repr(bad))
            self.assertEqual(seen, [], repr(bad))

    def test_text_that_is_not_decimal_digits_is_unsupported_before_any_request(self):
        # "unsupported" is what lets a composite server fall back to a node that serves block hashes
        for text in ("", "6.0", "\u00b2", " 6", "M" + "F" * 33):
            fetch, seen = recording(answering({"/health": HEALTH, "/api/v0/block/6": BLOCK}))
            with self.assertRaises(BackendError) as refused:
                backend(fetch).block(text)
            self.assertEqual(refused.exception.reason, "unsupported", repr(text))
            self.assertEqual(seen, [], repr(text))

    def test_a_height_written_as_decimal_digits_is_a_height(self):
        fetch, seen = recording(answering({"/health": HEALTH, "/api/v0/block/6": BLOCK}))
        self.assertEqual(value_of(lambda: backend(fetch).block("6"), "the block")["hash"], BLOCK["hash"])
        self.assertEqual([path_of(url) for url in seen], ["/api/v0/block/6", "/health"])

    def test_a_proof_height_and_transaction_are_checked_before_any_request(self):
        for height, txid in ((True, TX_A), (-1, TX_A), (6, "no-hex"), (6, TX_A[:-2])):
            fetch, seen = recording(answering({"/health": HEALTH}))
            with self.assertRaises(BackendError) as refused:
                backend(fetch).proof(height, txid)
            self.assertEqual(refused.exception.reason in ("invalid_height", "invalid_txid"), True, (height, txid))
            self.assertEqual(seen, [])




class StatusShapeTests(unittest.TestCase):
    """status() serves the tip, and address_info() a balance: both are checked like every other
    figure the indexer reports, so a malformed one is refused instead of being passed on."""

    def test_status_refuses_a_health_height_that_is_not_a_height(self):
        for bad in (True, -1, "100", 1.5):
            indexer = backend(answering({"/health": dict(HEALTH, height=bad), "/api/v0/stats": STATS}))
            refused = refusal_of(indexer.status, BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(bad))

    def test_an_address_balance_that_is_not_satoshis_is_refused(self):
        for bad in ("500", True, -1, 1.5):
            payloads = {ADDRESS_PATH: {"address": ADDRESS, "balance_sats": bad, "tx_count": 0, "txs": []}}
            refused = refusal_of(lambda: backend(answering(payloads)).address_info(ADDRESS), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(bad))

    def test_a_whole_balance_is_served_unchanged(self):
        payloads = {ADDRESS_PATH: {"address": ADDRESS, "balance_sats": 1234, "tx_count": 0, "txs": []}}
        info = value_of(lambda: backend(answering(payloads)).address_info(ADDRESS), "address info")
        self.assertEqual(info["balance_sats"], 1234)


class MerkleRootFieldTests(unittest.TestCase):
    """A merkle root is a 64-hex identifier in every answer that carries one.

    The module validates every other identifier it hands on (a block hash, a txid, the ids of a
    ``txids`` list) and states that a malformed remote value is refused. The merkle root is the
    root a proof is checked against, so it is held to the same rule: a block answer that carries
    no root, or a root that is not 64 hex characters, is refused with ``indexer_bad_response``
    rather than passed on (or quietly turned into ``None``) for a caller to trust.
    """

    BLOCK_PATH = "/api/v0/block/%d" % BLOCK_HEIGHT
    PROOF_PATH = "/api/v0/proof/%d/%s" % (BLOCK_HEIGHT, TX_C)

    def block(self, **changes):
        payloads = {self.BLOCK_PATH: dict(BLOCK, **changes)}
        return backend(answering(payloads)).block(BLOCK_HEIGHT)

    def test_a_well_formed_block_root_is_served_unchanged(self):
        out = value_of(lambda: self.block(), "the block")
        self.assertEqual(out["merkleroot"], BLOCK["merkleroot"])

    def test_a_block_answer_with_no_merkle_root_is_refused(self):
        without_root = {key: value for key, value in BLOCK.items() if key != "merkleroot"}
        refused = refusal_of(lambda: backend(answering({self.BLOCK_PATH: without_root})).block(BLOCK_HEIGHT),
                             BackendError)
        self.assertEqual(refused.reason, "indexer_bad_response")
        self.assertIn("merkle root", refused.message)

    def test_a_block_answer_whose_merkle_root_is_malformed_is_refused(self):
        for value in (None, "", "ab" * 2, "zz" * 32, 1234, BLOCK["merkleroot"] + "00", [BLOCK["merkleroot"]]):
            refused = refusal_of(lambda value=value: self.block(merkleroot=value), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(value))
            self.assertIn("merkle root", refused.message)

    def test_a_proof_answer_with_no_merkle_root_of_its_own_is_refused(self):
        # the proof payload's root is only echoed (never the anchor), but it is still an identifier
        # the answer hands on: a missing or malformed one is refused like any other
        proof = {"height": BLOCK_HEIGHT, "blockhash": BLOCK["hash"], "txid": TX_C,
                 "merkle": [], "pos": 0}
        payloads = {self.BLOCK_PATH: BLOCK, self.PROOF_PATH: proof}
        refused = refusal_of(lambda: backend(answering(payloads)).proof(BLOCK_HEIGHT, TX_C), BackendError)
        self.assertEqual(refused.reason, "indexer_bad_response")
        self.assertIn("merkle root", refused.message)

    def test_a_proof_answer_whose_merkle_root_is_malformed_is_refused(self):
        for value in (None, "", "ab" * 2, "zz" * 32, 1234):
            proof = {"height": BLOCK_HEIGHT, "blockhash": BLOCK["hash"], "txid": TX_C, "merkleroot": value,
                     "merkle": [], "pos": 0}
            payloads = {self.BLOCK_PATH: BLOCK, self.PROOF_PATH: proof}
            refused = refusal_of(lambda: backend(answering(payloads)).proof(BLOCK_HEIGHT, TX_C), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(value))

    def test_the_other_scalars_of_a_block_answer_are_checked_when_present(self):
        # time and difficulty are echoed into the answer; a string or a bool where a number belongs
        # is malformed remote data, not a number
        for field, value in (("time", "soon"), ("time", True), ("time", -1),
                             ("difficulty", "hard"), ("difficulty", True), ("difficulty", -0.5)):
            refused = refusal_of(lambda field=field, value=value: self.block(**{field: value}), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", (field, value))

    def test_txids_truncated_must_be_a_json_boolean_when_present(self):
        # bool("false") is True: a string would claim a truncated list that is complete
        for value in ("false", 0, 1, "no"):
            refused = refusal_of(lambda value=value: self.block(txids_truncated=value), BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(value))

    def test_a_transaction_hex_that_is_not_text_is_refused(self):
        tx_path = "/api/v0/tx/%s" % TX_A
        for value in (1234, ["00"], {"hex": "00"}):
            payloads = {tx_path: {"txid": TX_A, "height": 6, "vin": [], "vout": [], "hex": value}}
            refused = refusal_of(lambda payloads=payloads: backend(answering(payloads)).transaction(TX_A),
                                 BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", repr(value))

    def test_a_search_answer_names_its_type_and_query_as_text(self):
        for payload in ({"type": 7, "query": "abc"}, {"type": "block", "query": 7}):
            refused = refusal_of(lambda payload=payload: backend(answering({"/api/v0/search?q=abc": payload})).search("abc"),
                                 BackendError)
            self.assertEqual(refused.reason, "indexer_bad_response", payload)


if __name__ == "__main__":
    unittest.main()
