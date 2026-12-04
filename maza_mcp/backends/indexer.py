"""The MAZA lean indexer over HTTPS - read-only chain data for ANY address.

API (maza-mobile-wallet/docs/maza-indexer/API.md; shapes captured live
from the indexer on 2026-11-28):

    GET /health                      {"ok", "height", "chain", "txs_indexed", "crawler_progress_age_s"}
    GET /api/v0/stats                {"height", "total_txs", "address_count"}
    GET /api/v0/block/{height}       {"height", "hash", "merkleroot", "ntx", "time", "difficulty",
                                      "txids", "txids_truncated"}
    GET /api/v0/tx/{txid}            {"txid", "height", "confirmations", "blockhash", "size", "hex",
                                      "vin": [{"txid", "vout", "addresses", "value_sats", "coinbase"}],
                                      "vout": [{"n", "addresses", "value_sats", "script_type"}]}
    GET /api/v0/address/{address}    {"address", "balance_sats", "tx_count", "truncated",
                                      "txs": [{"txid", "height", "time", "value_sats", "direction"}]}
    GET /api/v0/proof/{height}/{txid}{"height", "blockhash", "txid", "merkleroot", "merkle": [...], "pos"}
    GET /api/v0/search?q=...         {"type", "query"}
    anything unknown -> HTTP 404 with {"error": "..."}

Path segments are validated before they are ever concatenated (an
address is [A-Za-z0-9]{1,90}, a txid 64 hex digits, a height an integer),
so no caller-controlled string can reach the URL as syntax.

A proof's branch is climbed here, but against the merkle root in the indexer's OWN
block answer. The indexer supplies the branch and the root, so ``verified`` says only
that the branch is consistent with the root the same service reported for that block -
indexer-internal consistency, never independent verification. The answer names that
plainly: ``indexer_internal_consistency`` carries the same True/False/None and
``root_source`` is ``"indexer"``. To verify a proof independently, climb it against a
merkle root from a source you trust. A block answer with no usable root is refused
(``indexer_bad_response``) rather than checked against the root the proof payload
itself carries, and that payload root is never used as the anchor.

Satoshi values reported by the indexer are checked before any arithmetic touches
them: a value that is not a plain non-negative integer within the money supply is
malformed remote data and is refused with ``indexer_bad_response``. The height in
the health answer is checked the same way (a bool is not a height and neither is a
negative number), and a transaction answer whose own ``txid`` is not the one asked
for is refused rather than relabelled with the requested id.

The same rule covers the SHAPES and the identifiers of every answer: a block whose
body names another height, a proof for another block or transaction, a ``txids``
list holding something that is not a 64-hex id, a ``vin``/``vout``/history entry
that is not an object, or an ``addresses`` field that is not a list of strings is
refused with ``indexer_bad_response`` - never handed on, and never an AttributeError
escaping from a ``.get()`` on a string. The merkle root is an identifier too: a
block answer that carries no root, or one that is not 64 hex characters, is
refused rather than passed on, and so is a proof payload whose own root claim is
missing or malformed. Scalars a response echoes (a time, a difficulty, a count, a
boolean flag, a hex string, a search type) are checked for the shape they claim
when they are present.
"""

import math
import re
import time
from typing import Dict
from urllib.parse import quote

from .. import USER_AGENT, http, merkle
from ..addresses import inspect
from ..money import MAX_MONEY_SATS
from . import Backend, BackendError, NotFound, PROOF, READ, SEARCH

_ADDRESS_SEGMENT = re.compile(r"^[A-Za-z0-9]{1,90}$")
_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
TIP_CACHE_S = 30.0


def _sats(value, field):
    """A satoshi amount as the indexer reported it, or None when it reported none.

    A value that is present must be a plain non-negative integer no larger than the
    whole money supply. A bool (an int in Python, but not a number of satoshis), a
    float, a string, a negative or an out-of-supply value is malformed remote data
    and is refused here, before any arithmetic can see it.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise BackendError("indexer_bad_response", "%s is not a whole number of satoshis." % field)
    if value < 0:
        raise BackendError("indexer_bad_response", "%s is negative." % field)
    if value > MAX_MONEY_SATS:
        raise BackendError("indexer_bad_response", "%s is above the whole money supply." % field)
    return value


def _address_segment(address):
    if not isinstance(address, str) or not _ADDRESS_SEGMENT.fullmatch(address):
        raise BackendError("invalid_address", "Not a well-formed address string.")
    return address


def _txid_segment(txid):
    if not isinstance(txid, str) or not _HEX64.fullmatch(txid):
        raise BackendError("invalid_txid", "A transaction id is exactly 64 hex characters.")
    return txid.lower()


def _height_value(height):
    if isinstance(height, bool) or not isinstance(height, int) or height < 0:
        raise BackendError("invalid_height", "A block height is a non-negative integer.")
    return height


def _reported_height(height):
    """A block height as the indexer's health answer reported it: a plain non-negative integer.

    A bool is an int in Python but is not a height, and a negative number is not a height: either
    one would be served back as the tip and used in confirmation arithmetic (a confirmation count
    off a negative tip is nonsense), so it is refused as malformed remote data here - both when
    the health answer is read and when a cached tip is read again.
    """
    if isinstance(height, bool) or not isinstance(height, int) or height < 0:
        raise BackendError("indexer_bad_response",
                           "The indexer health answer has no usable height (%r)." % (height,))
    return height


def _identifier(value, field, allow_none=True):
    """A 64-hex identifier (a txid or a block hash) as the indexer reported it, or a refusal."""
    if value is None and allow_none:
        return None
    if not isinstance(value, str) or not _HEX64.fullmatch(value):
        raise BackendError("indexer_bad_response", "%s is not a 64-hex identifier (%r)." % (field, value))
    return value


def _identifiers(value, field):
    """A list of 64-hex identifiers (an empty list is fine), or a refusal."""
    if not isinstance(value, list):
        raise BackendError("indexer_bad_response", "%s is not a list of transaction ids." % field)
    for item in value:
        if not isinstance(item, str) or not _HEX64.fullmatch(item):
            raise BackendError("indexer_bad_response",
                               "%s holds %r, which is not a transaction id." % (field, item))
    return list(value)


def _objects(value, field):
    """The entries of a remote array: every one an object. None is an empty array; a string, a
    number or an object where an array belongs is malformed remote data, refused here rather than
    escaping later as an AttributeError from a ``.get()`` on a string."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise BackendError("indexer_bad_response", "%s is not a list." % field)
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise BackendError("indexer_bad_response", "%s entry %d is not an object (%s)."
                               % (field, index, type(item).__name__))
    return value


def _addresses(value, field):
    """The addresses of a remote entry: a list of strings. None is an empty list."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise BackendError("indexer_bad_response", "%s is not a list of address strings." % field)
    return list(value)


def _whole(value, field):
    """A whole non-negative number a remote entry reports (a height, an index, a count), or None.
    Never a bool, never a float, never a string."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BackendError("indexer_bad_response",
                           "%s is not a whole non-negative number (%r)." % (field, value))
    return value


def _text(value, field):
    """Text a remote entry reports, or None. A number where text belongs is malformed data."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise BackendError("indexer_bad_response", "%s is not text (%r)." % (field, value))
    return value


def _number(value, field):
    """A finite non-negative number (an int or a float, never a bool) a remote entry reports, or None."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise BackendError("indexer_bad_response",
                           "%s is not a whole or fractional non-negative number (%r)." % (field, value))
    return value


def _flag(value, field):
    """A JSON boolean a remote entry reports, or None. A string or a number is not a boolean:
    ``bool("false")`` is True, so a truthiness test would read a string as a claim."""
    if value is None:
        return None
    if not isinstance(value, bool):
        raise BackendError("indexer_bad_response", "%s is not a JSON boolean (%r)." % (field, value))
    return value


class IndexerBackend(Backend):
    name = "indexer"

    def __init__(self, base_url, timeout=10.0, network="main", fetch=None, clock=time.monotonic):
        http.check_url(base_url, what="indexer url")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.network = network
        self._fetch = fetch or http.fetch_json  # (url, timeout, headers) -> (ok, payload, status, reason)
        self._clock = clock
        self._tip = None  # (height, at)
        self._blocks: Dict[int, Dict] = {}

    def capabilities(self):
        return {READ, SEARCH, PROOF}

    # -- transport -------------------------------------------------------
    def _get(self, path, not_found=None):
        ok, payload, status, reason = self._fetch(self.base_url + path, self.timeout,
                                                  {"User-Agent": USER_AGENT, "Accept": "application/json"})
        if not ok:
            if status == 404 and not_found is not None:
                raise NotFound(not_found)
            code = "indexer_unreachable" if status is None else "indexer_http_%d" % status
            raise BackendError(code, "The indexer did not answer (%s)." % (reason or "no status"))
        if not isinstance(payload, dict):
            raise BackendError("indexer_bad_response", "The indexer answered something that is not a JSON object.")
        return payload

    def _indexed_height(self):
        if self._tip is not None and self._clock() - self._tip[1] < TIP_CACHE_S:
            # status() caches the height its own health answer carried, so the cached tip is
            # checked like a fresh one: a malformed height is never served back as the tip
            return _reported_height(self._tip[0])
        health = self._get("/health")
        height = _reported_height(health.get("height"))
        self._tip = (height, self._clock())
        return height

    def _cached_block(self, height):
        block = self._blocks.get(height)
        if block is None:
            block = self.block(height)
            if len(self._blocks) > 64:
                self._blocks.clear()
            self._blocks[height] = block
        return block

    # -- public surface ---------------------------------------------------
    def status(self):
        health = self._get("/health")
        height = _reported_height(health.get("height"))
        out = {
            "chain": _text(health.get("chain"), "the health answer's chain"),
            "simulated": False,
            "height": height,
            "headers": height,
            "tip_hash": None,
            "ok": _flag(health.get("ok"), "the health answer's ok"),
            "indexed_transactions": _whole(health.get("txs_indexed"), "the health answer's txs_indexed"),
            "crawler_progress_age_s": _number(health.get("crawler_progress_age_s"),
                                              "the health answer's crawler_progress_age_s"),
            "ibd": None,
            "progress": None,
            "warnings": [],
            "source": "indexer",
        }
        try:
            stats = self._get("/api/v0/stats")
            out["addresses_indexed"] = _whole(stats.get("address_count"), "the stats answer's address_count")
            total = _whole(stats.get("total_txs"), "the stats answer's total_txs")
            if total is not None:
                out["indexed_transactions"] = total
        except BackendError:
            pass
        if out["ok"] is False:
            out["warnings"].append("The indexer reports it is not healthy.")
        age = out["crawler_progress_age_s"]
        if isinstance(age, (int, float)) and age > 300:
            out["warnings"].append("The indexer crawler has not made progress for %d seconds." % int(age))
        if out["chain"] and out["chain"] != self.network:
            out["warnings"].append("The indexer serves the %s chain; this server is configured for %s."
                                   % (out["chain"], self.network))
        if self._tip is not None:
            self._tip = (height, self._clock())
        return out

    def _tip_text(self):
        """"at height N" for a message, or "at an unknown height" when the tip cannot be read."""
        try:
            return "at height %d" % self._indexed_height()
        except BackendError:
            return "at an unknown height"

    def block(self, ref):
        # the check comes before int(): a height is a plain non-negative integer, not a bool or a float
        if isinstance(ref, str):
            if not ref.isdecimal():
                raise BackendError(
                    "unsupported",
                    "The indexer serves blocks by HEIGHT only; pass a height, or configure MAZA_MCP_RPC_URL "
                    "to look blocks up by hash.")
            ref = int(ref)
        height = _height_value(ref)
        # the block is asked for on its own: the tip, and with it the confirmation count, is optional
        try:
            data = self._get("/api/v0/block/%d" % height, not_found="No block at height %d is indexed." % height)
        except NotFound:
            raise NotFound("No block at height %d is indexed (the indexer is %s)."
                           % (height, self._tip_text())) from None
        # The answer must describe the block that was asked for. A body that names another height
        # would be returned with this block's confirmations attached to it.
        reported_height = _whole(data.get("height"), "the block's height")
        if reported_height != height:
            raise BackendError(
                "indexer_bad_response",
                "The indexer answered block %r where block %d was asked for: the answer is not the "
                "block requested." % (data.get("height"), height))
        out = {
            "hash": _identifier(data.get("hash"), "the block's hash"), "height": reported_height,
            "time": _whole(data.get("time"), "the block's time"),
            "mediantime": None,
            "difficulty": _number(data.get("difficulty"), "the block's difficulty"),
            "ntx": _whole(data.get("ntx"), "the block's ntx"),
            "txids": _identifiers(data.get("txids"), "the block's txids"),
            "txids_truncated": bool(_flag(data.get("txids_truncated"), "the block's txids_truncated")),
            # a missing root is not "no root known": the answer claims to describe a block, and a
            # caller checking a proof against this block needs the root, so it is required
            "merkleroot": _identifier(data.get("merkleroot"), "the block's merkle root", allow_none=False),
            "previousblockhash": None, "nextblockhash": None, "confirmations": None, "size": None,
            "powtype": None, "source": "indexer",
        }
        try:
            out["confirmations"] = self._indexed_height() - height + 1
        except BackendError:
            pass
        return out

    def transaction(self, txid, resolve_inputs=True):
        txid = _txid_segment(txid)
        data = self._get("/api/v0/tx/%s" % txid, not_found="Transaction %s is not indexed." % txid)
        # The answer must describe the transaction that was asked for: a faulty or malicious
        # indexer can answer this path with another transaction's body, and returning that body's
        # own txid (or relabelling it with the requested one) would pass one transaction off as
        # another. A body that names no txid is labelled with the requested one; one that names
        # anything else is refused rather than trusted.
        reported = data.get("txid")
        if reported is not None and (not isinstance(reported, str) or reported.lower() != txid):
            raise BackendError(
                "indexer_bad_response",
                "The indexer answered transaction %s where %s was asked for: the answer is not the "
                "transaction requested." % (reported, txid))
        vin = []
        input_total = 0
        resolved = True
        for item in _objects(data.get("vin"), "vin"):
            if item.get("coinbase"):
                vin.append({"txid": None, "vout": None, "coinbase": True, "value_sats": None, "addresses": []})
                resolved = False
            else:
                # checked before it is added: a string would raise TypeError, a bool would count as 1
                value = _sats(item.get("value_sats"), "input %s value_sats" % (item.get("vout"),))
                vin.append({"txid": _identifier(item.get("txid"), "an input's txid"),
                            "vout": _whole(item.get("vout"), "an input's vout"), "coinbase": False,
                            "value_sats": value,
                            "addresses": _addresses(item.get("addresses"), "an input's addresses")})
                if value is None:
                    resolved = False
                else:
                    input_total += value
        vout = []
        output_total = 0
        outputs_known = True
        for entry in _objects(data.get("vout"), "vout"):
            n = _whole(entry.get("n"), "an output's n")
            value = _sats(entry.get("value_sats"), "output %s value_sats" % (n,))
            if value is None:
                outputs_known = False
            else:
                output_total += value
            vout.append({"n": n, "value_sats": value,
                         "script_type": _text(entry.get("script_type"), "an output's script_type"),
                         "addresses": _addresses(entry.get("addresses"), "an output's addresses")})
        height = _whole(data.get("height"), "the transaction's height")
        out = {
            "txid": txid, "height": height,
            "confirmations": _whole(data.get("confirmations"), "the transaction's confirmations"),
            "blockhash": _identifier(data.get("blockhash"), "the transaction's block hash"),
            "blocktime": None, "time": None, "size": _whole(data.get("size"), "the transaction's size"),
            "vsize": None, "locktime": None, "version": None, "vin": vin, "vout": vout,
            # No false zero: each total is unknown while any of its own values is, the fee
            # only while both totals are known (a coinbase input leaves the outputs known).
            "input_total_sats": input_total if resolved else None,
            "output_total_sats": output_total if outputs_known else None,
            "fee_sats": (input_total - output_total) if resolved and outputs_known else None,
            "hex": _text(data.get("hex"), "the transaction's hex"), "source": "indexer",
        }
        if isinstance(height, int):
            try:
                out["blocktime"] = self._cached_block(height)["time"]
            except BackendError:
                pass
        return out

    def address_info(self, address, limit=10):
        address = _address_segment(address)
        try:
            data = self._get("/api/v0/address/%s" % address,
                             not_found="The indexer has no history for this address.")
        except NotFound:
            data = {"address": address, "balance_sats": 0, "tx_count": 0, "truncated": False, "txs": []}
        report = inspect(address)
        rows = []
        for row in _objects(data.get("txs"), "the address history")[:limit]:
            rows.append({"txid": _identifier(row.get("txid"), "a history row's txid"),
                         "height": _whole(row.get("height"), "a history row's height"),
                         "time": _whole(row.get("time"), "a history row's time"),
                         "value_sats": _sats(row.get("value_sats"), "history row value_sats"),
                         "direction": _text(row.get("direction"), "a history row's direction"),
                         "confirmations": None})
        truncated = _flag(data.get("truncated"), "the address answer's truncated")
        return {
            "address": address, "network": report["network"], "kind": report["kind"],
            "in_wallet": None,  # the indexer knows nothing about any wallet
            "balance_sats": _sats(data.get("balance_sats"), "balance_sats"), "unconfirmed_balance_sats": None,
            "total_received_sats": None,
            "tx_count": _whole(data.get("tx_count"), "tx_count"),
            "truncated": bool(truncated) or len(data.get("txs") or []) > limit,
            "txs": rows, "indexed_height": None, "source": "indexer",
            "note": "Confirmed chain data only: the indexer does not see the mempool.",
        }

    def received(self, address, minconf=1):
        """Satoshis paid TO ``address`` in transactions at least ``minconf`` blocks deep.

        The indexer keeps the newest 100 rows of an address's history (its API document), so
        this total covers those rows: an address with a longer history has its older
        payments left out of it."""
        info = self.address_info(address, limit=1000)
        tip = self._indexed_height()
        total = 0
        for row in info["txs"]:
            if row["direction"] != "in" or not isinstance(row["height"], int):
                continue
            value = row["value_sats"]
            if value is None:          # no value reported for this row: it adds nothing
                continue
            if tip - row["height"] + 1 >= minconf:
                total += value
        return total

    def search(self, query):
        query = str(query).strip()
        if len(query) > 120:
            raise BackendError("invalid_query", "The query is too long (120 characters at most).")
        data = self._get("/api/v0/search?q=%s" % quote(query, safe=""))
        return {"type": _text(data.get("type"), "the search answer's type"),
                "query": _text(data.get("query"), "the search answer's query") or query, "source": "indexer"}

    def proof(self, height, txid):
        """The branch, plus how far it can honestly be checked from here.

        The indexer answers both the branch and the block whose merkle root anchors it, so the
        strongest statement available is indexer-internal consistency: ``verified`` is True or
        False for "the branch climbs the root the same service reported for this block", and the
        answer says so twice over - ``indexer_internal_consistency`` carries the same value and
        ``root_source`` is ``"indexer"``. Neither is independent verification; that needs a root
        from a source the caller trusts. ``merkleroot`` is the block root the branch was checked
        against and stays None when the block could not be read; the root the proof payload itself
        carries is only echoed as ``proof_merkleroot`` and is never used as the anchor - a proof
        checked against its own root proves nothing. A block answer with no usable root is refused.
        """
        height = _height_value(height)
        txid = _txid_segment(txid)
        data = self._get("/api/v0/proof/%d/%s" % (height, txid),
                         not_found="The indexer has no proof for this transaction in block %d." % height)
        # The proof must be for the block and the transaction that were asked for, and its branch
        # must be a list of hashes: a proof for another transaction, climbed against this block's
        # root, would report a consistency that says nothing about the transaction requested.
        reported_height = _whole(data.get("height"), "the proof's height")
        if reported_height != height:
            raise BackendError(
                "indexer_bad_response",
                "The indexer answered a proof for block %r where block %d was asked for: the answer is "
                "not the proof requested." % (data.get("height"), height))
        reported_txid = data.get("txid")
        if not isinstance(reported_txid, str) or reported_txid.lower() != txid:
            raise BackendError(
                "indexer_bad_response",
                "The indexer answered a proof for transaction %r where %s was asked for: the answer is "
                "not the proof requested." % (reported_txid, txid))
        branch = _identifiers(data.get("merkle"), "the proof's branch")
        pos = _whole(data.get("pos"), "the proof's position")
        out = {
            "height": reported_height,
            "blockhash": _identifier(data.get("blockhash"), "the proof's block hash"),
            "txid": txid,
            # the root the proof payload claims, echoed as what it is: a claim, not the block's root.
            # It is still an identifier, so a missing or malformed one is refused like any other.
            "proof_merkleroot": _identifier(data.get("merkleroot"), "the proof's merkle root",
                                            allow_none=False),
            "merkleroot": None,
            "merkle": branch, "pos": pos,
            "verified": None, "indexer_internal_consistency": None, "root_source": "indexer",
            "source": "indexer",
        }
        try:
            block = self._cached_block(height)
        except BackendError as exc:
            # A malformed block answer is not "the block could not be read": the indexer did answer,
            # and its answer cannot anchor anything. Refusing it is the honest report; only a block
            # that could not be fetched at all leaves the proof unanchored.
            if exc.reason == "indexer_bad_response":
                raise
            return out  # could not fetch the block to check against: nothing is anchored
        block_root = block.get("merkleroot")
        if not merkle.is_hex64(block_root):
            raise BackendError("indexer_bad_response",
                               "The indexer's block %d answer carries no usable merkle root, so the proof "
                               "cannot be checked against it." % height)
        out["merkleroot"] = block_root
        consistent = (merkle.verify_merkle_proof(txid, block_root, branch, pos)
                      if isinstance(pos, int) else False)
        out["verified"] = consistent
        out["indexer_internal_consistency"] = consistent
        return out
