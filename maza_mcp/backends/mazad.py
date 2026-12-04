"""mazad over JSON-RPC (MazaCore 0.16.x) - chain, wallet, spending, diagnostics.

Shapes verified live against a MazaCore 0.16.4 node on 2026-11-28 with a
read-only capture (24 methods; credentials read in-process, never
printed). What matters for the mapping:

* Amounts arrive as JSON floats printed with 8 decimals; they become
  integer satoshis through ``money.coins_to_sats``.
* ``getrawtransaction <txid> true`` needs txindex for transactions
  outside the wallet; a wallet transaction still answers
  ``gettransaction``. A missing transaction is RPC error -5 over HTTP
  500 (protocol.h: RPC_INVALID_ADDRESS_OR_KEY).
* ``validateaddress`` is the only authority on "is this mine".
* No address index: balances and history exist for the wallet's own
  addresses only (that is what the indexer backend is for).
* ``estimatesmartfee 6`` returns ``{"feerate": <MAZA/kB>, "blocks": 6}``
  or ``{"errors": [...], "blocks": 6}`` with no feerate when it has no
  data (rpc/mining.cpp), which is where the D4 fallback fee takes over.

Spending has two paths. The default path is the wallet's own
``sendtoaddress``. When MAZA_MCP_SPEND_FROM is configured, ``send`` goes
through listunspent -> createrawtransaction -> signrawtransaction ->
sendrawtransaction and may consume ONLY the named addresses' coins, so an
agent attached to a shared node can never spend another account's
balance; the fee is the daemon's own GetMinimumFee chain (fees.py) on
the measured size of the signed transaction.
"""

import re

from .. import fees, rawtx
from ..jsonrpc import Amount, JsonRpcClient, RpcError, RpcParamError, RpcTransportError
from ..money import coins_to_sats, from_sats
from . import ADMIN, PROOF, READ, SEARCH, SPEND, WALLET, Backend, BackendError, NotFound

# Methods the admin passthrough may run: informational only. Nothing here
# touches a key, a signature, a passphrase or a payment.
READ_ONLY_RPC = frozenset([
    "decodescript", "estimatefee", "estimatesmartfee", "getaddednodeinfo", "getbalance",
    "getbestblockhash", "getblock", "getblockchaininfo", "getblockcount", "getblockhash",
    "getblockheader", "getconnectioncount", "getdifficulty", "getmempoolinfo", "getmininginfo",
    "getnettotals", "getnetworkhashps", "getnetworkinfo", "getrawtransaction", "getreceivedbyaddress",
    "gettransaction", "getunconfirmedbalance", "getwalletinfo", "listaccounts", "listaddressgroupings",
    "listlockunspent", "listreceivedbyaccount", "listreceivedbyaddress", "listtransactions", "listunspent",
    "uptime", "validateaddress", "verifymessage",
])
MAX_PASSTHROUGH_PARAMS = 8
MAX_PASSTHROUGH_STRING = 200
_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_PREVOUT_LOOKUPS = 25
HISTORY_ROWS = 200       # listtransactions answers with the wallet's newest rows: no more than this many

# The reasons that mean "this node does not have the record asked for", as opposed to "this node
# would not answer". Only these let a lookup fall through to its next place or end as absent;
# anything else (unauthorized, node_unreachable, rpc_error, ...) is the node's own failure and is
# passed on, so a record an agent cannot see is never reported as one that does not exist.
# translate() names a -5 whose text says "Invalid" a bad address - which is also how the wallet
# names a missing transaction id ("Invalid or non-wallet transaction id", rpcwallet.cpp) - and a
# node with no wallet has no wallet copy to hold.
_NOT_ON_NODE = frozenset(["not_found", "invalid_address", "no_wallet"])


def _sats(value, field="amount"):
    return coins_to_sats(value, field=field)


def _sats_or_none(value, field="amount"):
    return None if value is None else _sats(value, field)


def _fee_sats(value):
    """A fee as a positive number of satoshis, or None when the node names none. The wallet reports
    the fee of a sent transaction with a minus sign, as it reports its amount (gettransaction,
    listtransactions). The fee is what was paid, so its sign is dropped; amounts keep theirs."""
    return None if value is None else abs(_sats(value, "fee"))


# A signed transaction is the payment that was built when it differs from it in nothing but the
# scriptSigs and the witnesses: signing writes those and nothing else (script/sign.cpp
# UpdateTransaction, rpc/rawtransaction.cpp SignTransaction). Both sides are decoded and compared
# field by field, because the built outputs' bytes can also be found inside a scriptSig, inside a
# witness item, or after the locktime of a transaction whose real outputs pay somebody else.


def _outpoints(decoded):
    """(transaction id, output number) for each input of a decoded transaction, in order."""
    return [(row["txid"], row["vout"]) for row in decoded["inputs"]]


def _selected(inputs):
    """The same pairs for the outpoints the build handed to createrawtransaction."""
    return [(str(row["txid"]).lower(), int(row["vout"])) for row in inputs]


def _is_the_payment(built, signed, selected):
    """True when ``signed`` is ``built`` with only its scriptSigs and its witnesses changed.

    Version, locktime, every input's outpoint and sequence number, and every output's value and
    script must be the ones the build wrote, in the same order: a reordered or substituted input
    or output is a different payment. The outpoints must also be exactly the selected ones, so a
    signed transaction that spends a coin from a wallet the operator did not name is refused even
    when the node's own build carried that coin."""
    if (built["version"], built["locktime"]) != (signed["version"], signed["locktime"]):
        return False
    if built["n_inputs"] != signed["n_inputs"] or len(built["outputs"]) != len(signed["outputs"]):
        return False
    if _outpoints(built) != selected or _outpoints(signed) != selected:
        return False
    if [(row["txid"], row["vout"], row["sequence"]) for row in built["inputs"]] != \
            [(row["txid"], row["vout"], row["sequence"]) for row in signed["inputs"]]:
        return False
    return all((want["value_sats"], built["output_scripts"][want["n"]]) ==
               (got["value_sats"], signed["output_scripts"][got["n"]])
               for want, got in zip(built["outputs"], signed["outputs"]))


def _signed_transaction(signed_hex, raw_hex, inputs):
    """The transaction the node signed, once it is shown to be that transaction: hex, of even
    length, that decodes to a transaction whose version, locktime, outpoints, sequence numbers and
    outputs are the built ones, in the built order, and that ends at its locktime. Anything else -
    another output, another input, a reordered field, a non-canonical compact size, bytes after
    the transaction - is refused here, where nothing has reached the relay."""
    if (not isinstance(raw_hex, str) or not isinstance(signed_hex, str) or not signed_hex
            or len(signed_hex) % 2 or signed_hex.strip("0123456789abcdefABCDEF")):
        raise BackendError("send_aborted",
                           "The node's signature did not come back as a transaction; nothing was sent.")
    try:
        built = rawtx.decode_full(raw_hex)
        signed = rawtx.decode_full(signed_hex)
    except rawtx.RawTxError:
        # Truncated, padded, no inputs, no outputs, a compact size that is not canonical: not a
        # well-formed transaction, so not the payment.
        raise BackendError("send_aborted",
                           "The node signed something other than the payment that was built; nothing was sent.")
    if len(signed_hex) <= len(raw_hex) or not _is_the_payment(built, signed, _selected(inputs)):
        raise BackendError("send_aborted",
                           "The node signed something other than the payment that was built; nothing was sent.")
    return signed_hex


def translate(exc):
    """A failure of the node's RPC layer (RpcError / RpcTransportError / RpcParamError) -> BackendError
    with a fixed reason."""
    if isinstance(exc, RpcTransportError):
        if exc.reason == "unauthorized":
            return BackendError("unauthorized", "The node rejected the RPC credentials.")
        if exc.reason == "cookie_unreadable":
            # Read before any request is built: a local failure, and the node was never asked.
            return BackendError("node_unreachable",
                                "The node's cookie file could not be read, so the node was not asked.")
        return BackendError("node_unreachable", "The mazad node did not answer (%s)." % exc.reason)
    if isinstance(exc, RpcParamError):
        # Refused while the request text was built: the node was never asked, so nothing was sent.
        return BackendError("invalid_params",
                            "The request to the node could not be built, so the node was not asked (%s)." % exc)
    if isinstance(exc, BackendError):
        return exc
    code = exc.code
    message = (exc.message or "").strip()
    lowered = message.lower()
    # RPC_INVALID_ADDRESS_OR_KEY (-5) is the node's class for "this address or key is not here".
    # It is NOT one thing: the wallet's "Invalid or non-wallet transaction id" and a block hash
    # the node does not hold are absences, a bad address is a bad address, and anything else the
    # node raises under that code is the node's own failure - reported as itself, never as
    # "not found", so a lookup this server could not complete is not read as one that found
    # nothing.
    if code == -5:
        if "block not found" in lowered:
            return BackendError("not_found", "Not found on this node.", rpc_code=code)
        if "invalid or non-wallet transaction" in lowered or "no such mempool" in lowered or "no such txn" in lowered:
            return BackendError("not_found", "Not found on this node.", rpc_code=code)
        if "invalid" in lowered and "address" in lowered:
            return BackendError("invalid_address", "The node rejected the address: %s" % message[:120], rpc_code=code)
        return BackendError("rpc_error", "The node returned an error (-5): %s" % message[:160], rpc_code=code)
    if code == -8 and "block height out of range" in lowered:
        # getblockhash on a height the chain has not reached: "not_found" says what an agent
        # needs (same wording the indexer backend uses) where "invalid parameter" says how it failed.
        # Only this text: createrawtransaction's locktime says "out of range" too, and a locktime
        # is not a block.
        return BackendError("not_found", "No block at that height yet (the chain is at a lower height).",
                            rpc_code=code)
    table = {
        -6: ("insufficient_funds", "Insufficient funds."),
        -13: ("wallet_locked", "The wallet is encrypted and locked. Unlock it on the node, or use a "
                               "low-balance hot wallet without a passphrase for agent spending."),
        -18: ("no_wallet", "No wallet is loaded on this node."),
        -19: ("no_wallet", "Several wallets are loaded; this server needs exactly one."),
        -12: ("keypool_empty", "The wallet's keypool ran out; run keypoolrefill on the node."),
        -8: ("invalid_parameter", "The node rejected a parameter: %s" % message[:120]),
    }
    reason, text = table.get(code, ("rpc_error", "The node returned an error (%s): %s" % (code, message[:160])))
    return BackendError(reason, text, rpc_code=code)


class MazadBackend(Backend):
    name = "mazad"

    def __init__(self, url, user="", password="", cookie_path="", timeout=15.0, network="main", rpc=None,
                 change_address=""):
        self.client = rpc or JsonRpcClient(url, user=user, password=password, cookie_path=cookie_path, timeout=timeout)
        self.network = network
        self.change_address = change_address
        self._wallet_loaded = None  # None = not probed yet

    # -- transport -------------------------------------------------------
    def rpc(self, method, *params):
        try:
            return self.client.call(method, *params)
        except (RpcError, RpcParamError, RpcTransportError) as exc:
            raise translate(exc)

    def capabilities(self):
        """The caps this backend serves, and NOTHING it could not confirm.

        READ, SEARCH, PROOF and ADMIN are what a mazad backend IS: its methods are here and its URL
        is configured, so those tools are declared without a probe. WALLET and SPEND are not: they
        exist only if the node holds a wallet, and only the node can say so. A probe that cannot
        answer - a node that is down, a timeout - has confirmed nothing, so the wallet and spend
        tools are NOT claimed (fail closed); the registry then does not list them. The operator
        restarts once the node answers.
        """
        caps = {READ, SEARCH, PROOF, ADMIN}
        try:
            if self.wallet_available():
                caps |= {WALLET, SPEND}
        except BackendError:
            # The probe was inconclusive: no wallet capability is claimed, and no exception escapes
            # into the registry (which would hide the caps this backend does serve).
            pass
        return caps

    def wallet_available(self):
        if self._wallet_loaded is None:
            try:
                self.wallet_info()
                self._wallet_loaded = True
            except BackendError as exc:
                if exc.reason == "no_wallet":
                    self._wallet_loaded = False
                else:
                    raise
        return self._wallet_loaded

    # -- chain -----------------------------------------------------------
    def status(self):
        info = self.rpc("getblockchaininfo")
        softforks = {name: fork.get("status") for name, fork in (info.get("bip9_softforks") or {}).items()
                     if isinstance(fork, dict)}
        warnings = [line for line in str(info.get("warnings") or "").split("\n") if line.strip()]
        for name, state in softforks.items():
            if state == "started":
                warnings.append("Soft fork %s is signaling (started)." % name)
        out = {
            "chain": info.get("chain"), "simulated": False,
            "height": info.get("blocks"), "headers": info.get("headers"), "tip_hash": info.get("bestblockhash"),
            "ibd": bool(info.get("initialblockdownload")), "progress": info.get("verificationprogress"),
            "difficulty": info.get("difficulty"), "size_on_disk": info.get("size_on_disk"),
            "pruned": bool(info.get("pruned")), "softforks": softforks, "warnings": warnings,
            "source": "mazad",
        }
        net = self.rpc("getnetworkinfo")
        out["node"] = {
            "version": net.get("version"), "subversion": net.get("subversion"),
            "protocol_version": net.get("protocolversion"), "connections": net.get("connections"),
            "network_active": net.get("networkactive"),
            "relay_fee_per_kb_sats": _sats_or_none(net.get("relayfee"), "relayfee"),
            "time_offset": net.get("timeoffset"),
            "warnings": [line for line in str(net.get("warnings") or "").split("\n") if line.strip()],
        }
        mempool = self.rpc("getmempoolinfo")
        out["mempool"] = {
            "transactions": mempool.get("size"), "bytes": mempool.get("bytes"),
            "min_fee_per_kb_sats": _sats_or_none(mempool.get("mempoolminfee"), "mempoolminfee"),
        }
        try:
            out["uptime_s"] = self.rpc("uptime")
        except BackendError:
            out["uptime_s"] = None
        out["wallet_loaded"] = self.wallet_available()
        if out["chain"] and out["chain"] != self.network:
            warnings.append("The node is on the %s chain; this server is configured for %s."
                            % (out["chain"], self.network))
        if info.get("pruned"):
            warnings.append("The node is pruned: old transactions and blocks may be unavailable.")
        return out

    def block(self, ref):
        if isinstance(ref, int) and not isinstance(ref, bool):
            if ref < 0:
                raise BackendError("invalid_height", "A block height is a non-negative integer.")
            try:
                block_hash = self.rpc("getblockhash", ref)
            except BackendError as exc:
                # Only the documented out-of-range answer means the chain has no such height:
                # getblockhash raises RPC_INVALID_PARAMETER (-8) with "Block height out of range"
                # (rpc/blockchain.cpp), which translate() names "not_found" and marks with its code.
                # Every other failure - the node refusing, going silent, or failing some other way
                # (rpc_error, or a -5 that is not the height contract) - is the node's own and is
                # passed on unchanged, so a height this server could not read is never reported as
                # one the chain does not have.
                if exc.reason != "not_found" or exc.details.get("rpc_code") != -8:
                    raise
                raise NotFound("No block at height %d." % ref)
        elif isinstance(ref, str) and len(ref) == 64 and all(c in "0123456789abcdefABCDEF" for c in ref):
            block_hash = ref.lower()
        else:
            raise BackendError("invalid_ref", "Pass a block height (integer) or a 64-hex block hash.")
        try:
            block = self.rpc("getblock", block_hash, 1)
        except BackendError as exc:
            if exc.reason == "not_found":
                raise NotFound("No block %s on this node." % ref)
            raise
        txids = list(block.get("tx") or [])
        return {
            "hash": block.get("hash"), "height": block.get("height"), "time": block.get("time"),
            "mediantime": block.get("mediantime"), "difficulty": block.get("difficulty"),
            "ntx": len(txids), "txids": txids, "txids_truncated": False, "merkleroot": block.get("merkleroot"),
            "previousblockhash": block.get("previousblockhash"), "nextblockhash": block.get("nextblockhash"),
            "confirmations": block.get("confirmations"), "size": block.get("size"),
            "powtype": block.get("powtype"), "source": "mazad",
        }

    def transaction(self, txid, resolve_inputs=True):
        if not isinstance(txid, str) or len(txid) != 64 or any(c not in "0123456789abcdefABCDEF" for c in txid):
            raise BackendError("invalid_txid", "A transaction id is exactly 64 hex characters.")
        txid = txid.lower()
        try:
            tx = self.rpc("getrawtransaction", txid, True)
        except BackendError as exc:
            if exc.reason != "not_found":
                raise
            # A wallet transaction answers gettransaction even without txindex. Only "not here"
            # ends as absent; a node that refused or stopped answering is passed on as itself.
            try:
                wallet_tx = self.rpc("gettransaction", txid)
            except BackendError as exc:
                if exc.reason not in _NOT_ON_NODE:
                    raise
                raise NotFound("Transaction %s is not on this node (and the node has no wallet copy)." % txid)
            return self._wallet_transaction(wallet_tx, txid)
        out = self._normalize_tx(tx, txid, resolve_inputs=resolve_inputs)
        if tx.get("blockhash"):
            try:
                header = self.rpc("getblock", tx["blockhash"], 1)
                out["height"] = header.get("height")
            except BackendError:
                pass
        return out

    def _normalize_tx(self, tx, txid, resolve_inputs=True):
        vin = []
        input_total = 0
        resolved = True
        lookups = 0
        for item in tx.get("vin") or []:
            if "coinbase" in item:
                vin.append({"txid": None, "vout": None, "coinbase": True, "value_sats": None, "addresses": []})
                resolved = False
                continue
            entry = {"txid": item.get("txid"), "vout": item.get("vout"), "coinbase": False,
                     "value_sats": None, "addresses": []}
            if resolve_inputs and lookups < _PREVOUT_LOOKUPS:
                lookups += 1
                try:
                    prev = self.rpc("getrawtransaction", entry["txid"], True)
                    prevout = (prev.get("vout") or [])[entry["vout"]]
                    entry["value_sats"] = _sats(prevout.get("value"), "vout.value")
                    entry["addresses"] = list((prevout.get("scriptPubKey") or {}).get("addresses") or [])
                except (BackendError, AttributeError, IndexError, TypeError, ValueError):
                    # Not answered, or answered in no shape the daemon documents: either way the
                    # input is left unresolved and both totals stay unknown.
                    pass
            if entry["value_sats"] is None:
                resolved = False
            else:
                input_total += entry["value_sats"]
            vin.append(entry)
        vout = []
        output_total = 0
        for item in tx.get("vout") or []:
            value = _sats(item.get("value"), "vout.value")
            output_total += value
            vout.append({"n": item.get("n"), "value_sats": value,
                         "script_type": (item.get("scriptPubKey") or {}).get("type"),
                         "addresses": list((item.get("scriptPubKey") or {}).get("addresses") or [])})
        out = {
            "txid": tx.get("txid") or txid, "height": None, "confirmations": tx.get("confirmations"),
            "blockhash": tx.get("blockhash"), "blocktime": tx.get("blocktime"), "time": tx.get("time"),
            "size": tx.get("size"), "vsize": tx.get("vsize"), "locktime": tx.get("locktime"),
            "version": tx.get("version"), "vin": vin, "vout": vout, "input_total_sats": input_total if resolved else None,
            "output_total_sats": output_total, "fee_sats": (input_total - output_total) if resolved else None,
            "hex": tx.get("hex"), "source": "mazad",
        }
        return out

    def _wallet_transaction(self, tx, txid):
        """gettransaction's view of a wallet transaction (no raw inputs)."""
        detail = tx.get("details") or []
        out = {
            "txid": txid, "height": None, "confirmations": tx.get("confirmations"),
            "blockhash": tx.get("blockhash"), "blocktime": tx.get("blocktime"), "time": tx.get("time"),
            "size": None, "vsize": None, "locktime": None, "version": None,
            "vin": [], "vout": [{"n": d.get("vout"), "value_sats": _sats_or_none(d.get("amount")),
                                 "script_type": None, "addresses": [d["address"]] if d.get("address") else [],
                                 "wallet_category": d.get("category")} for d in detail],
            "input_total_sats": None, "output_total_sats": None,
            "fee_sats": _fee_sats(tx.get("fee")),
            "amount_sats": _sats_or_none(tx.get("amount")), "hex": tx.get("hex"), "source": "mazad (wallet)",
        }
        if tx.get("blockhash"):
            try:
                out["height"] = self.rpc("getblock", tx["blockhash"], 1).get("height")
            except BackendError:
                pass
        return out

    def search(self, query):
        query = str(query).strip()
        from ..addresses import inspect

        if inspect(query)["valid"]:
            info = self.node_validate(query)
            return {"type": "address", "query": query, "in_wallet": bool(info.get("ismine") or info.get("iswatchonly")),
                    "source": "mazad",
                    "note": "No address index on this node: set MAZA_MCP_INDEXER_URL for balances and history."}
        if len(query) == 64 and all(c in "0123456789abcdefABCDEF" for c in query):
            # Each probe moves on only when the node says it does not have the record; a node
            # that refused or stopped answering has not searched, so its failure is passed on
            # rather than reported as an unknown query.
            try:
                return {"type": "block", "query": query, "height": self.rpc("getblock", query.lower(), 1).get("height"),
                        "source": "mazad"}
            except BackendError as exc:
                if exc.reason not in _NOT_ON_NODE:
                    raise
            try:
                self.rpc("getrawtransaction", query.lower(), True)
                return {"type": "transaction", "query": query, "source": "mazad"}
            except BackendError as exc:
                if exc.reason not in _NOT_ON_NODE:
                    raise
                return {"type": "unknown", "query": query, "source": "mazad"}
        if query.isdecimal() and len(query) <= 8:
            try:
                return {"type": "block", "query": query, "height": int(query),
                        "hash": self.rpc("getblockhash", int(query)), "source": "mazad"}
            except BackendError as exc:
                if exc.reason not in _NOT_ON_NODE:
                    raise
        return {"type": "unknown", "query": query, "source": "mazad"}

    def proof(self, height, txid):
        block = self.block(height)
        txid = str(txid).lower()
        try:
            index = block["txids"].index(txid)
        except ValueError:
            raise NotFound("Transaction %s is not in block %s." % (txid, height))
        from .. import merkle

        branch, pos = merkle.merkle_branch(block["txids"], index)
        return {"height": block["height"], "blockhash": block["hash"], "merkleroot": block["merkleroot"],
                "txid": txid, "merkle": branch, "pos": pos,
                "verified": merkle.verify_merkle_proof(txid, block["merkleroot"], branch, pos), "source": "mazad"}

    def node_validate(self, address):
        result = self.rpc("validateaddress", str(address)[:100])
        return {key: result.get(key) for key in ("isvalid", "ismine", "iswatchonly", "isscript", "account", "iswitness")}

    # -- addresses (wallet-owned only) -------------------------------------
    def address_info(self, address, limit=10):
        result = self.rpc("validateaddress", str(address)[:100])
        if not result.get("isvalid"):
            return {"address": address, "valid": False, "in_wallet": False, "balance_sats": None,
                    "unconfirmed_balance_sats": None, "total_received_sats": None, "tx_count": None,
                    "truncated": False, "txs": [], "source": "mazad",
                    "note": "The node reports this address as invalid."}
        if not (result.get("ismine") or result.get("iswatchonly")):
            return {"address": address, "valid": True, "in_wallet": False, "balance_sats": None,
                    "unconfirmed_balance_sats": None, "total_received_sats": None, "tx_count": None,
                    "truncated": False, "txs": [], "source": "mazad",
                    "note": "No address index on this node: balances and history for addresses outside the "
                            "wallet need MAZA_MCP_INDEXER_URL."}
        unspent = self.rpc("listunspent", 0, 9999999, [address])
        confirmed = sum(_sats(u["amount"]) for u in unspent if u.get("confirmations", 0) >= 1)
        unconfirmed = sum(_sats(u["amount"]) for u in unspent if u.get("confirmations", 1) == 0)
        total_received = _sats(self.rpc("getreceivedbyaddress", address, 0), "getreceivedbyaddress")
        account = result.get("account") or ""
        rows = self.rpc("listtransactions", account or "*", HISTORY_ROWS, 0, True)
        txs = []
        for row in rows:
            if row.get("address") != address:
                continue
            category = row.get("category")
            txs.append({
                "txid": row.get("txid"), "height": None, "blockhash": row.get("blockhash"),
                "time": row.get("blocktime") or row.get("time"), "value_sats": abs(_sats(row["amount"])),
                "direction": "out" if category == "send" else "in", "category": category,
                "confirmations": row.get("confirmations"),
            })
            if len(txs) >= limit:
                break
        return {
            "address": address, "valid": True, "in_wallet": True, "watch_only": bool(result.get("iswatchonly")),
            "account": account or None, "balance_sats": confirmed, "unconfirmed_balance_sats": unconfirmed,
            "total_received_sats": total_received, "tx_count": None,
            # The node lists the wallet's newest rows only: a full window may hold older rows of
            # this address behind other addresses' transactions, so the list is then no complete one.
            "truncated": len(txs) >= limit or len(rows) >= HISTORY_ROWS,
            "txs": txs, "source": "mazad",
        }

    def received(self, address, minconf=1):
        return _sats(self.rpc("getreceivedbyaddress", address, int(minconf)), "getreceivedbyaddress")

    # -- wallet -------------------------------------------------------------
    def wallet_info(self):
        info = self.rpc("getwalletinfo")
        accounts = self.rpc("listaccounts")
        named = {name: _sats(value, "listaccounts") for name, value in accounts.items()}
        addresses = []
        for group in self.rpc("listaddressgroupings"):
            for row in group:
                if isinstance(row, list) and row and isinstance(row[0], str):
                    addresses.append({"address": row[0], "balance_sats": _sats(row[1], "listaddressgroupings"),
                                      "account": (row[2] if len(row) > 2 else None)})
        encrypted = "unlocked_until" in info
        unlocked = (not encrypted) or info.get("unlocked_until", 0) > 0
        return {
            "wallet_loaded": True, "wallet_name": info.get("walletname"), "simulated": False,
            "balance_sats": _sats(info["balance"], "balance"),
            "unconfirmed_balance_sats": _sats(info["unconfirmed_balance"], "unconfirmed_balance"),
            "immature_balance_sats": _sats(info["immature_balance"], "immature_balance"),
            "tx_count": info.get("txcount"), "keypool_size": info.get("keypoolsize"),
            "encrypted": encrypted, "unlocked": unlocked,
            "accounts": dict(sorted(named.items(), key=lambda kv: -kv[1])),
            "multi_account": sum(1 for name in named if name) > 1 or ("" in named and len(named) > 1),
            "addresses": sorted(addresses, key=lambda a: -a["balance_sats"])[:50],
            "utxo_count": None, "source": "mazad",
        }

    def new_address(self, label=""):
        if not self.wallet_available():
            raise BackendError("no_wallet", "No wallet is loaded on this node.")
        label = (label or "").strip()
        if len(label) > 60 or any(ord(c) < 32 for c in label):
            raise BackendError("invalid_label", "label must be at most 60 printable characters.")
        return self.rpc("getnewaddress", label)

    def utxos(self, minconf=1, addresses=None, limit=100):
        unspent = self.rpc("listunspent", int(minconf), 9999999, list(addresses or []))
        rows = []
        for u in unspent:
            rows.append({"txid": u["txid"], "vout": u["vout"], "address": u.get("address"),
                         "amount_sats": _sats(u["amount"]), "confirmations": u.get("confirmations"),
                         "spendable": bool(u.get("spendable")), "solvable": bool(u.get("solvable")),
                         "safe": bool(u.get("safe")), "account": u.get("account")})
        rows.sort(key=lambda row: (-row["amount_sats"], row["txid"], row["vout"]))
        return rows[:limit]

    def transactions(self, count=10, skip=0, address=None):
        fetch = 1000 if address else min(1000, count + skip)
        rows = self.rpc("listtransactions", "*", fetch, 0 if address else skip, True)
        out = []
        for row in rows:
            if address and row.get("address") != address:
                continue
            if address and skip > 0:
                # The node pages the wallet's rows as a whole, not one address's: skip inside them.
                skip -= 1
                continue
            category = row.get("category")
            out.append({
                "txid": row.get("txid"), "address": row.get("address"), "account": row.get("account"),
                "category": category, "amount_sats": _sats(row["amount"]),
                "fee_sats": _fee_sats(row.get("fee")), "confirmations": row.get("confirmations"),
                "blockhash": row.get("blockhash"), "blocktime": row.get("blocktime"), "time": row.get("time"),
                "vout": row.get("vout"), "label": row.get("label") or row.get("account"),
            })
            if len(out) >= count:
                break
        return out

    # -- spending -----------------------------------------------------------
    def _fee_rate_per_kb(self):
        """estimatesmartfee(6) in sat/kB, or None when the node has no data."""
        try:
            result = self.rpc("estimatesmartfee", 6)
        except BackendError:
            return None
        feerate = result.get("feerate") if isinstance(result, dict) else None
        if feerate is None or feerate <= 0:
            return None
        return _sats(feerate, "feerate")

    def fee_estimate(self, sats=0):
        """What a typical 2-in/2-out payment would pay, on the daemon's own fee chain."""
        rate = self._fee_rate_per_kb()
        size = fees.estimate_size(2, 2)
        fee, reason = fees.minimum_fee(size, rate)
        return {"sat_per_kb": rate if rate else fees.FALLBACK_FEE_PER_KB, "target_blocks": 6,
                "typical_size_bytes": size, "fee_sats": fee, "fee_reason": reason,
                "max_fee_sats": fees.MAX_TX_FEE_SATS, "stale": False}

    def _before_send(self, exc):
        """A failure that provably precedes the broadcast is definite, not unknown: a read
        that could not reach the node shows that nothing was handed to it."""
        if exc.reason == "node_unreachable":
            return BackendError("node_unreachable_before_send",
                                "The node did not answer before the transaction was built, so nothing was sent (%s)."
                                % exc.message)
        return exc

    def send(self, to_address, sats, comment_text="", source_addresses=None):
        try:
            loaded = self.wallet_available()
        except BackendError as exc:
            raise self._before_send(exc)
        if not loaded:
            raise BackendError("no_wallet", "No wallet is loaded on this node.")
        comment_text = (comment_text or "").strip()
        if len(comment_text) > 100:
            raise BackendError("invalid_note", "note must be at most 100 characters.")
        if not source_addresses:
            txid = self.rpc("sendtoaddress", to_address, Amount(sats), comment_text, "", False)
            fee = None
            try:
                # Past the point of no return: the fee is read back for the report, and nothing
                # about reading it may turn a payment the node accepted into a failure.
                wallet_tx = self.rpc("gettransaction", txid)
                fee = _fee_sats(wallet_tx.get("fee"))
            except Exception:  # noqa: BLE001 - deliberately broad, see the comment above
                pass
            return {"txid": txid, "amount_sats": sats, "fee_sats": fee, "inputs_used": None, "change_sats": None,
                    "confirmations": 0, "coin_scope": "wallet-default", "source": "mazad"}
        return self._send_restricted(to_address, sats, source_addresses)

    def _send_restricted(self, to_address, sats, source_addresses):
        payment = self._build_payment(to_address, sats, source_addresses)
        # The point of no return. Everything before it is a definite failure;
        # from here on, silence means "unknown", and the caller treats it so.
        txid = self.rpc("sendrawtransaction", payment["hex"])
        return {"txid": txid, "amount_sats": sats, "fee_sats": payment["fee_paid"],
                "inputs_used": len(payment["picked"]), "change_sats": payment["change"],
                "fee_reason": payment["fee_reason"], "confirmations": 0,
                "coin_scope": "restricted:%d address(es)" % len(payment["allowed"]), "source": "mazad"}

    def _build_payment(self, to_address, sats, source_addresses):
        """Everything up to a SIGNED transaction - nothing goes on the wire.

        Nothing has been broadcast when this returns or raises, so every
        failure here becomes a BackendError with a definite reason and the
        caller settles it as failed without charging the cap. That includes
        the node going away mid-build: a transaction that was never handed to
        sendrawtransaction was never sent."""
        try:
            return self._build_signed(to_address, sats, source_addresses)
        except BackendError as exc:
            if exc.reason == "node_unreachable":
                raise BackendError("node_unreachable_before_send",
                                   "The node stopped answering before the transaction was built, so nothing was "
                                   "sent (%s)." % exc.message)
            raise
        except Exception as exc:
            raise BackendError("send_aborted",
                               "The payment could not be built (%s); nothing was sent." % type(exc).__name__)

    def _build_signed(self, to_address, sats, source_addresses):
        wanted = list(dict.fromkeys(source_addresses))
        allowed = set(wanted)
        unspent = self.rpc("listunspent", 1, 9999999, wanted)
        candidates = sorted(
            (u for u in unspent
             if u.get("spendable") and u.get("solvable") and u.get("address") in allowed),
            key=lambda u: (-_sats(u["amount"]), u["txid"], u["vout"]))
        available = sum(_sats(u["amount"]) for u in candidates)
        if not candidates:
            raise BackendError("no_spendable_coins",
                               "None of the MAZA_MCP_SPEND_FROM addresses has confirmed, spendable coins.")
        estimate = self._fee_rate_per_kb()
        picked = []
        total = 0
        for candidate in candidates:
            picked.append(candidate)
            total += _sats(candidate["amount"])
            fee, _reason = fees.minimum_fee(fees.estimate_size(len(picked), 2), estimate)
            if total >= sats + fee + fees.DUST_LIMIT_SATS:
                break
        else:
            fee, _reason = fees.minimum_fee(fees.estimate_size(len(picked), 2), estimate)
        if total < sats + fee + fees.DUST_LIMIT_SATS:
            # Coins that cannot leave a change output of at least the dust limit are refused here,
            # before anything is signed: a change below it cannot be paid out.
            raise BackendError(
                "insufficient_funds",
                "Not enough confirmed, spendable coins in the permitted addresses: have %s MAZA, need %s MAZA "
                "plus the fee and %d satoshis of room for change."
                % (from_sats(available), from_sats(sats), fees.DUST_LIMIT_SATS),
                available_sats=available, needed_sats=sats)
        change_address = self.change_address or picked[0]["address"]
        inputs = [{"txid": u["txid"], "vout": u["vout"]} for u in picked]
        change = total - sats - fee
        used_change = None  # the change output that is REALLY in the last signed transaction
        reason = None
        # The fee is charged on the MEASURED size of the signed transaction, so the change is
        # built, measured and rebuilt until the change the transaction carries is the change its
        # own measured size pays for (the break below). A node that signs to the estimated size
        # settles at the first build. A change that cannot pay for its own output (below the dust
        # limit with one, above it without) makes the two builds alternate; after six the last
        # carries a single output and the remainder is reported as fee. A node whose answers keep
        # moving can still leave the last build under-funded: the check after the loop refuses it.
        for _attempt in range(6):
            used_change = change if change >= fees.DUST_LIMIT_SATS else 0
            if used_change and change_address != to_address:
                outputs = {to_address: Amount(sats), change_address: Amount(used_change)}
            else:
                # no change output: dust change folds into the fee, as the wallet does
                outputs = {to_address: Amount(sats + used_change)}
            raw = self.rpc("createrawtransaction", inputs, outputs)
            signed = self.rpc("signrawtransaction", raw)
            if not signed.get("complete"):
                raise BackendError("sign_failed", "The node could not sign the transaction (keys missing or locked).")
            signed_hex = _signed_transaction(signed.get("hex"), raw, inputs)
            size = len(signed_hex) // 2
            exact_fee, reason = fees.minimum_fee(size, estimate)
            implied = total - sats - exact_fee
            if implied < 0:
                raise BackendError("insufficient_funds", "The fee exceeds what the selected coins can pay.")
            new_change = implied if implied >= fees.DUST_LIMIT_SATS else 0
            if new_change == used_change:
                break
            change = implied
        fee_paid = total - sats - used_change
        if fee_paid < exact_fee:
            # only reachable at the attempt cap; never broadcast an under-funded transaction
            raise BackendError("insufficient_funds", "Could not fit the payment and its fee into the selected coins.")
        return {"hex": signed_hex, "picked": picked, "change": used_change, "fee_paid": fee_paid,
                "fee_reason": reason, "allowed": allowed}

    def broadcast(self, raw_tx_hex):
        if not isinstance(raw_tx_hex, str) or len(raw_tx_hex) < 2 or len(raw_tx_hex) % 2:
            raise BackendError("invalid_tx", "raw_tx_hex must be an even-length hex string.")
        try:
            bytes.fromhex(raw_tx_hex)
        except ValueError:
            raise BackendError("invalid_tx", "raw_tx_hex is not hex.")
        txid = self.rpc("sendrawtransaction", raw_tx_hex)
        # The node answers a relay with the txid alone. pay() reads the id off a dict and treats a
        # missing one as an unknown outcome, so an answer of any other shape is passed on as that.
        # The 64-hex test below is a shape test only (a transaction id has no checksum): the id is
        # believed because the node answered with it.
        if not isinstance(txid, str) or len(txid) != 64 or txid.strip("0123456789abcdefABCDEF"):
            return {}
        return {"txid": txid.lower()}

    # -- admin --------------------------------------------------------------
    def diagnostics(self):
        """The node's own health report, each fact read off the answer that carries it.

        ``getnettotals`` answers exactly ``totalbytesrecv``, ``totalbytessent``, ``timemillis`` and
        ``uploadtarget`` (``maza-cli help getnettotals``; the same shape a 0.16.4 node gives), so:

        * ``bytes_sent`` / ``bytes_received`` are those two byte counters, as the node counted them
          since it started.
        * ``time_millis`` is the node's clock at the moment it answered: whole milliseconds since
          the Unix epoch (UTC) - a wall-clock reading, not an offset from anything. A daemon's
          offset from its peers is ``getnetworkinfo``'s ``timeoffset``, in seconds (positive when
          the node's clock is ahead of the median of its peers'), and that is ``time_offset_s``.

        A field the node's answer does not carry is ``None`` (unknown), never a zero.
        """
        peers = self.rpc("getpeerinfo")
        rows = []
        for peer in peers[:50]:
            # bytessent/bytesrecv are getpeerinfo's own per-peer byte counters.
            rows.append({key: peer.get(key) for key in (
                "addr", "inbound", "version", "subver", "startingheight", "synced_blocks", "synced_headers",
                "pingtime", "banscore", "conntime", "bytessent", "bytesrecv")})
        totals = self.rpc("getnettotals")
        try:
            fee = self.rpc("estimatesmartfee", 6)
        except BackendError:
            fee = None
        net = self.rpc("getnetworkinfo")
        return {
            "peers": rows, "peer_count": len(peers),
            "net_totals": {"bytes_sent": totals.get("totalbytessent"),
                           "bytes_received": totals.get("totalbytesrecv"),
                           "time_millis": totals.get("timemillis")},
            "fee_estimate": ({"sat_per_kb": _sats(fee["feerate"]), "target_blocks": fee.get("blocks")}
                             if isinstance(fee, dict) and fee.get("feerate") is not None else None),
            "time_offset_s": net.get("timeoffset"),
            "relay_fee_per_kb_sats": _sats_or_none(net.get("relayfee"), "relayfee"),
            "mempool_min_fee_per_kb_sats": _sats_or_none(self.rpc("getmempoolinfo").get("mempoolminfee"), "mempoolminfee"),
            "uptime_s": self.rpc("uptime"), "wallet_loaded": self.wallet_available(), "source": "mazad",
        }

    def backup(self, filename):
        if not isinstance(filename, str) or not _FILENAME.fullmatch(filename):
            raise BackendError("invalid_filename",
                               "filename must be a bare file name (letters, digits, dot, dash, underscore; no path).")
        self.rpc("backupwallet", filename)
        return {"filename": filename,
                "note": "Written by mazad on the node host, relative to the daemon's working directory "
                        "(commonly its data directory). Copy it somewhere safe."}

    def rpc_allowlisted(self, method, params):
        if method not in READ_ONLY_RPC:
            raise BackendError("rpc_not_allowed",
                               "%r is not on the read-only allowlist (%d informational methods; nothing that touches "
                               "keys, signatures or spending)." % (method, len(READ_ONLY_RPC)))
        if not isinstance(params, list) or len(params) > MAX_PASSTHROUGH_PARAMS:
            raise BackendError("invalid_params", "params must be a list of at most %d scalars." % MAX_PASSTHROUGH_PARAMS)
        for param in params:
            if param is None or isinstance(param, (bool, int)):
                if isinstance(param, int) and not isinstance(param, bool) and abs(param) > 2 ** 53:
                    raise BackendError("invalid_params", "integer params must fit in 53 bits.")
                continue
            if isinstance(param, str) and len(param) <= MAX_PASSTHROUGH_STRING:
                continue
            raise BackendError("invalid_params",
                               "params must be short strings, integers, booleans or null (no floats, no nesting).")
        return self.rpc(method, *params)

