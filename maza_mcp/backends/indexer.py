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
"""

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
        out = {
            "chain": health.get("chain"),
            "simulated": False,
            "height": health.get("height"),
            "headers": health.get("height"),
            "tip_hash": None,
            "ok": health.get("ok"),
            "indexed_transactions": health.get("txs_indexed"),
            "crawler_progress_age_s": health.get("crawler_progress_age_s"),
            "ibd": None,
            "progress": None,
            "warnings": [],
            "source": "indexer",
        }
        try:
            stats = self._get("/api/v0/stats")
            out["addresses_indexed"] = stats.get("address_count")
            out["indexed_transactions"] = stats.get("total_txs", out["indexed_transactions"])
        except BackendError:
            pass
        if health.get("ok") is False:
            out["warnings"].append("The indexer reports it is not healthy.")
        age = health.get("crawler_progress_age_s")
        if isinstance(age, (int, float)) and age > 300:
            out["warnings"].append("The indexer crawler has not made progress for %d seconds." % int(age))
        if out["chain"] and out["chain"] != self.network:
            out["warnings"].append("The indexer serves the %s chain; this server is configured for %s."
                                   % (out["chain"], self.network))
        if self._tip is not None:
            self._tip = (health.get("height"), self._clock())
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
        out = {
            "hash": data.get("hash"), "height": data.get("height"), "time": data.get("time"), "mediantime": None,
            "difficulty": data.get("difficulty"), "ntx": data.get("ntx"), "txids": list(data.get("txids") or []),
            "txids_truncated": bool(data.get("txids_truncated")), "merkleroot": data.get("merkleroot"),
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
        for item in data.get("vin") or []:
            if item.get("coinbase"):
                vin.append({"txid": None, "vout": None, "coinbase": True, "value_sats": None, "addresses": []})
                resolved = False
            else:
                # checked before it is added: a string would raise TypeError, a bool would count as 1
                value = _sats(item.get("value_sats"), "input %s value_sats" % (item.get("vout"),))
                vin.append({"txid": item.get("txid"), "vout": item.get("vout"), "coinbase": False,
                            "value_sats": value, "addresses": list(item.get("addresses") or [])})
                if value is None:
                    resolved = False
                else:
                    input_total += value
        vout = []
        output_total = 0
        outputs_known = True
        for entry in data.get("vout") or []:
            value = _sats(entry.get("value_sats"), "output %s value_sats" % (entry.get("n"),))
            if value is None:
                outputs_known = False
            else:
                output_total += value
            vout.append({"n": entry.get("n"), "value_sats": value, "script_type": entry.get("script_type"),
                         "addresses": list(entry.get("addresses") or [])})
        height = data.get("height")
        out = {
            "txid": txid, "height": height, "confirmations": data.get("confirmations"),
            "blockhash": data.get("blockhash"), "blocktime": None, "time": None, "size": data.get("size"),
            "vsize": None, "locktime": None, "version": None, "vin": vin, "vout": vout,
            # No false zero: each total is unknown while any of its own values is, the fee
            # only while both totals are known (a coinbase input leaves the outputs known).
            "input_total_sats": input_total if resolved else None,
            "output_total_sats": output_total if outputs_known else None,
            "fee_sats": (input_total - output_total) if resolved and outputs_known else None,
            "hex": data.get("hex"), "source": "indexer",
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
        for row in (data.get("txs") or [])[:limit]:
            rows.append({"txid": row.get("txid"), "height": row.get("height"), "time": row.get("time"),
                         "value_sats": _sats(row.get("value_sats"), "history row value_sats"),
                         "direction": row.get("direction"),
                         "confirmations": None})
        return {
            "address": address, "network": report["network"], "kind": report["kind"],
            "in_wallet": None,  # the indexer knows nothing about any wallet
            "balance_sats": data.get("balance_sats"), "unconfirmed_balance_sats": None,
            "total_received_sats": None,
            "tx_count": data.get("tx_count"), "truncated": bool(data.get("truncated")) or len(data.get("txs") or []) > limit,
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
        return {"type": data.get("type"), "query": data.get("query", query), "source": "indexer"}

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
        branch = list(data.get("merkle") or [])
        pos = data.get("pos")
        out = {
            "height": height, "blockhash": data.get("blockhash"), "txid": txid,
            # the root the proof payload claims, echoed as what it is: a claim, not the block's root
            "proof_merkleroot": data.get("merkleroot"), "merkleroot": None,
            "merkle": branch, "pos": pos,
            "verified": None, "indexer_internal_consistency": None, "root_source": "indexer",
            "source": "indexer",
        }
        try:
            block_root = self._cached_block(height).get("merkleroot")
        except BackendError:
            return out  # could not fetch the block to check against: nothing is anchored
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
