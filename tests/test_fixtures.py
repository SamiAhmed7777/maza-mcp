"""The indexer API contract, frozen on disk.

tests/fixtures/indexer/*.json are ANONYMIZED captures of the live indexer:
addresses and 64-hex ids are replaced with placeholders, and so is what a
raw transaction's hex carries inside its bytes (output programs,
previous-output ids, signatures). Heights and amounts are public chain
facts and stay. If the indexer ever changes a key, this test fails BEFORE
the backend has to guess at runtime. Regenerate with
tests/fixtures/indexer/_generate.py.
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from maza_mcp import addresses, rawtx  # noqa: E402

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "indexer")
PLACEHOLDER_P2PKH = addresses.base58check_encode(addresses.NETWORKS["main"]["p2pkh"], bytes(range(20)))
PLACEHOLDER_P2SH = addresses.base58check_encode(addresses.NETWORKS["main"]["p2sh"], bytes(range(20)))
MINER_ADDRESS = bytes(range(200, 220))


def _load(name):
    with open(os.path.join(HERE, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)


def _generator():
    """The maintainer's script, loaded from where it ships next to the fixtures."""
    path = os.path.join(HERE, "_generate.py")
    if not os.path.exists(path):
        raise RuntimeError("%s is missing: it ships next to the fixtures" % path)
    spec = importlib.util.spec_from_file_location("indexer_fixtures_generate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _strings(value, path=""):
    """Every string in a loaded document, with the path it sits at."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, "%s[%d]" % (path, index))
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, "%s.%s" % (path, key))


def _hex_blobs():
    """Every string in every fixture that could carry bytes: hex, 20 bytes or more."""
    for name in sorted(os.listdir(HERE)):
        if name.endswith(".json"):
            with open(os.path.join(HERE, name), encoding="utf-8") as handle:
                document = json.load(handle)
            for path, value in _strings(document):
                if len(value) >= 40 and len(value) % 2 == 0 and all(c in "0123456789abcdef" for c in value.lower()):
                    yield name, path, value


def _output(value, script):
    return value.to_bytes(8, "little") + bytes([len(script)]) + script


def _input(previous_id, index, script_sig, sequence=0xFFFFFFFE):
    return previous_id + index.to_bytes(4, "little") + bytes([len(script_sig)]) + script_sig + sequence.to_bytes(4, "little")


def _a_transaction(programs):
    """Version 2, a witness transaction with two inputs (the second a coinbase), one output
    per program, a two-item witness on the first input and none on the second, locktime 7.
    Assembled byte by byte: the expected scrub below is built from this layout."""
    return (b"\x02\x00\x00\x00" + b"\x00\x01" + b"\x02"
            + _input(bytes(range(1, 33)), 3, b"\x48\x30\x02\x01\xab\xcd")
            + _input(bytes(32), 0xFFFFFFFF, b"\x04maze", sequence=0xFFFFFFFF)
            + bytes([len(programs)])
            + b"".join(_output(1000 * (index + 1), script) for index, script in enumerate(programs))
            + b"\x02\x04\x01\x02\xab\xcd\x21" + bytes(range(80, 113)) + b"\x00"
            + b"\x07\x00\x00\x00")


class IndexerFixtureShapeTests(unittest.TestCase):
    def test_health(self):
        health = _load("health")
        for key in ("ok", "height", "chain", "txs_indexed", "crawler_progress_age_s"):
            self.assertIn(key, health)
        self.assertIsInstance(health["height"], int)
        self.assertEqual(health["chain"], "main")

    def test_stats(self):
        stats = _load("stats")
        for key in ("height", "total_txs", "address_count"):
            self.assertIn(key, stats)

    def test_block(self):
        block = _load("block")
        for key in ("height", "hash", "merkleroot", "ntx", "time", "difficulty", "txids", "txids_truncated"):
            self.assertIn(key, block)
        self.assertEqual(len(block["hash"]), 64)
        self.assertEqual(block["ntx"], len(block["txids"]))

    def test_tx(self):
        tx = _load("tx")
        for key in ("txid", "height", "confirmations", "blockhash", "size", "vin", "vout"):
            self.assertIn(key, tx)
        for item in tx["vin"]:
            self.assertIn("value_sats", item)
            self.assertIn("coinbase", item)
        for out in tx["vout"]:
            self.assertIn("value_sats", out)
            self.assertIn("script_type", out)

    def test_address(self):
        address = _load("address")
        for key in ("address", "balance_sats", "tx_count", "truncated", "txs"):
            self.assertIn(key, address)
        for row in address["txs"]:
            self.assertIn("direction", row)
            self.assertIn("value_sats", row)

    def test_proof(self):
        proof = _load("proof")
        for key in ("height", "blockhash", "txid", "merkleroot", "merkle", "pos"):
            self.assertIn(key, proof)
        self.assertIsInstance(proof["merkle"], list)
        self.assertIsInstance(proof["pos"], int)

    def test_search(self):
        search = _load("search_block")
        self.assertIn("type", search)
        self.assertEqual(search["type"], "block")

    def test_not_found(self):
        missing = _load("tx_404")
        self.assertEqual(missing["http_status"], 404)

    def test_anonymized(self):
        import re

        for name in os.listdir(HERE):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(HERE, name), encoding="utf-8") as handle:
                text = handle.read()
            for value in re.findall(r"\b[0-9a-f]{64}\b", text):
                self.assertEqual(value, "ab" * 32, "%s carries an unmasked id" % name)
            for value in re.findall(r"\bM[A-Za-z0-9]{33}\b", text):
                self.assertEqual(value, "M" + "F" * 33, "%s carries an unmasked address" % name)


class RawHexTests(unittest.TestCase):
    """A raw transaction's hex carries addresses and ids of its own, inside the
    bytes, where the text scan above cannot see them. The fixtures hold
    placeholders only, and _generate.py is what puts them there."""

    @classmethod
    def setUpClass(cls):
        cls.generator = _generator()

    def test_committed_hex_decodes_to_placeholders_only(self):
        seen = 0
        for name, path, value in _hex_blobs():
            try:
                decoded = rawtx.decode(value)
            except rawtx.RawTxError:
                continue  # not a transaction
            seen += 1
            for output in decoded["outputs"]:
                self.assertIn(output["address"], (None, PLACEHOLDER_P2PKH, PLACEHOLDER_P2SH),
                              "%s at %s, output %d" % (name, path, output["n"]))
        self.assertGreater(seen, 0)  # the scan reached a transaction

    def test_committed_hex_is_what_the_masks_leave_behind(self):
        for name, path, value in _hex_blobs():
            with self.subTest(fixture=name, at=path):
                carries_letters = any(c in "abcdef" for c in value)  # a run of digits alone is a number
                try:
                    rawtx.decode(value)
                except rawtx.RawTxError:  # not a transaction: blank, or an id's placeholder
                    self.assertTrue(not carries_letters or value in ("ab" * 32, "0" * len(value)),
                                    "%s keeps bytes the masks did not write" % name)
                else:
                    self.assertEqual(self.generator.scrub_tx_hex(value), value,
                                     "%s keeps bytes the masks did not write" % name)

    def test_scrub_keeps_the_shape_and_the_amounts_and_drops_the_rest(self):
        generator = self.generator
        hash_a, hash_b, hash_c = MINER_ADDRESS, bytes(range(120, 140)), bytes(range(60, 92))
        programs = [b"\x76\xa9\x14" + hash_a + b"\x88\xac", b"\xa9\x14" + hash_b + b"\x87",
                    b"\x00\x14" + hash_a, b"\x00\x20" + hash_c, b"\x6a\x05hello", b"\x51\x52\x53"]
        blank = [b"\x76\xa9\x14" + bytes(range(20)) + b"\x88\xac", b"\xa9\x14" + bytes(range(20)) + b"\x87",
                 b"\x00\x14" + bytes(range(20)), b"\x00\x20" + bytes(range(32)), b"\x6a" + bytes(6), b"\x51" + bytes(2)]
        original = _a_transaction(programs)
        scrubbed = bytes.fromhex(generator.scrub_tx_hex(original.hex()))
        expected = (b"\x02\x00\x00\x00" + b"\x00\x01" + b"\x02"
                    + _input(b"\xab" * 32, 3, bytes(6))
                    + _input(bytes(32), 0xFFFFFFFF, bytes(5), sequence=0xFFFFFFFF)  # "\x04maze", blanked
                    + b"\x06" + b"".join(_output(1000 * (index + 1), script) for index, script in enumerate(blank))
                    + b"\x02\x04" + bytes(4) + b"\x21" + bytes(33) + b"\x00" + b"\x07\x00\x00\x00")  # witness, blanked
        self.assertEqual(scrubbed, expected)  # byte for byte, from the layout above
        self.assertEqual(len(scrubbed), len(original))
        before, after = rawtx.decode(original.hex()), rawtx.decode(scrubbed.hex())
        self.assertEqual([out["address"] for out in after["outputs"]],
                         [PLACEHOLDER_P2PKH, PLACEHOLDER_P2SH, None, None, None, None])
        self.assertNotEqual(before["outputs"][0]["address"], after["outputs"][0]["address"])  # an address was lost
        self.assertEqual([(out["n"], out["value_sats"], out["script_type"]) for out in before["outputs"]],
                         [(out["n"], out["value_sats"], out["script_type"]) for out in after["outputs"]])
        for key in ("version", "locktime", "has_witness", "n_inputs", "output_total_sats"):
            self.assertEqual(before[key], after[key], key)
        self.assertEqual(generator.scrub_tx_hex(scrubbed.hex()), scrubbed.hex())  # its own fixed point

    def test_nothing_is_written_for_less_than_one_whole_transaction(self):
        generator = self.generator
        whole = generator.scrub_tx_hex(_a_transaction([b"\x51\x52\x53"]).hex())
        no_inputs = (b"\x02\x00\x00\x00" + b"\x00" + b"\x02" + _output(1000, b"\x51") * 2
                     + b"\x07\x00\x00\x00").hex()  # input count 0, then 2 (not 01: that reads as the witness marker)
        no_outputs = (b"\x02\x00\x00\x00" + b"\x01" + _input(bytes(32), 0, b"") + b"\x00" + b"\x07\x00\x00\x00").hex()
        broken = (whole[:-2], whole + "00", whole[2:], "zz" * 60, "", whole[:-1], None, 7,
                  (b"\x02\x00\x00\x00\x00\x02" + bytes(40)).hex(),  # a marker without its flag
                  no_inputs, no_outputs)
        for index, text in enumerate(broken):
            with self.subTest(case=index, length=len(text) if isinstance(text, str) else type(text).__name__):
                with self.assertRaises(generator.ScrubError):
                    generator.scrub_tx_hex(text)

    def test_an_output_with_no_script_at_all_is_copied_not_refused(self):
        # A crafted transaction may carry an output with an empty script: it is still one
        # whole transaction, and there is nothing in the script to replace.
        generator = self.generator
        with_one_byte = bytes.fromhex(generator.scrub_tx_hex(_a_transaction([b"\x51"]).hex()))
        try:
            with_none = bytes.fromhex(generator.scrub_tx_hex(_a_transaction([b""]).hex()))
        except Exception as exc:
            self.fail("an output with no script is still one whole transaction: %s: %s" % (type(exc).__name__, exc))
        self.assertEqual(len(with_none), len(with_one_byte) - 1)  # the script byte, not the length byte
        self.assertEqual(rawtx.decode(with_none.hex())["outputs"], [{"n": 0, "value_sats": 1000, "script_type": "other", "address": None}])

    def test_other_hex_is_blanked_and_short_strings_and_numbers_are_left(self):
        generator = self.generator
        script_hex = "76a914" + "11" * 20 + "88ac"  # a 25-byte output script: bytes, not a transaction
        transaction_hex = _a_transaction([b"\x51\x52\x53"]).hex()
        document = {"hex": script_hex, "id": "cd" * 32, "short": "abcd", "height": 2152859,
                    "total": "1234567890123456789012345678901234567890", "address": "M" + "k" * 33,
                    "tx": {"hex": transaction_hex}}
        masked = generator.anonymize(document)
        self.assertEqual(masked, {"hex": "00" * 25, "id": "ab" * 32, "short": "abcd", "height": 2152859,
                                  "total": "1234567890123456789012345678901234567890", "address": "M" + "F" * 33,
                                  "tx": {"hex": generator.scrub_tx_hex(transaction_hex)}})
        self.assertEqual(generator.anonymize(masked), masked)  # masking again changes nothing


class WriteTests(unittest.TestCase):
    """The generation path: one function writes every capture, and masks each one on the way.
    main() used to mask four of its eight captures and write health, stats, the search and the
    404 as they came (a review of 2026-11-29)."""

    LIVE_ID = "cd" * 32
    NAMES = ("health", "stats", "block", "tx", "proof", "address", "search_block", "tx_404")

    def writer(self):
        write = getattr(_generator(), "write", None)
        self.assertIsNotNone(write, "the generator has no write()")
        return write

    def read(self, directory, filename):
        with open(os.path.join(directory, filename), encoding="utf-8") as handle:
            return handle.read()

    def test_no_capture_reaches_disk_without_the_masks(self):
        payloads = {name: {"id": self.LIVE_ID} for name in self.NAMES}
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(sorted(self.writer()(payloads, directory)), sorted(self.NAMES))
            for name in self.NAMES:
                self.assertEqual(json.loads(self.read(directory, name + ".json")), {"id": "ab" * 32}, name)

    def test_a_captured_transaction_is_scrubbed_before_it_is_written(self):
        live = _a_transaction([bytes.fromhex("76a914") + MINER_ADDRESS + bytes.fromhex("88ac")])
        with tempfile.TemporaryDirectory() as directory:
            self.writer()({"tx": {"hex": live.hex()}}, directory)
            written = json.loads(self.read(directory, "tx.json"))["hex"]
        self.assertEqual(len(written), len(live.hex()))
        self.assertEqual([output["address"] for output in rawtx.decode(written)["outputs"]], [PLACEHOLDER_P2PKH])

    def test_the_committed_fixtures_are_what_the_writer_hands_back(self):
        names = sorted(name for name in os.listdir(HERE) if name.endswith(".json"))
        committed = {name: self.read(HERE, name) for name in names}
        with tempfile.TemporaryDirectory() as directory:
            self.writer()({name[:-len(".json")]: json.loads(text) for name, text in committed.items()}, directory)
            for name in names:
                self.assertEqual(self.read(directory, name), committed[name], name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
