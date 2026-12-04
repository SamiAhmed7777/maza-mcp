"""An in-memory toy chain with a wallet - the backend that needs nothing.

Every tool works against it with no network, no node and no money, so an
agent can learn the server's shape safely and a sandboxed assistant can
exercise the whole surface. It is ``simulated``: every result the server
returns from it is stamped DEMO so nobody mistakes it for chain data.

The toy keeps the real rules where they cost nothing to keep: satoshis
are integers, fees follow the D4 chain (fees.py), change below 546 sat
is folded into the fee, an odd merkle node pairs with itself, and
confirmations count from the block that holds a transaction. It also
keeps the rule that a transaction cannot create value: a payment amount
and every output are positive whole numbers of satoshis, no outpoint is
spent twice, and the outputs never exceed the inputs. Six blocks
and three payments are pre-seeded:

    blocks 0-5  coinbase 50 MAZA -> treasury (a wallet address, "demo-treasury")
    block 1     treasury -> alice 12.5      (alice is a wallet address)
    block 2     treasury -> bob 3           (bob is external)
    block 3     alice    -> carol 1.25      (carol is external)
    every payment pays a 0.0001 MAZA fee (10000 sat), chosen for readability
"""

from typing import Dict, List

from .. import fees, merkle
from ..addresses import demo_address, inspect
from ..money import COIN, from_sats
from . import Backend, BackendError, NotFound, PROOF, READ, SEARCH, SPEND, WALLET

BASE_TIME = 1700000000  # 2023-11-14T22:13:20Z
BLOCK_SPACING_S = 120  # DECISIONS.md D5: target spacing, "Maza: 2 minutes"
COINBASE_SATS = 50 * COIN
SEED_FEE_SATS = 10000


def _positive_sats(value, what):
    """``value`` as a positive whole number of satoshis.

    A bool is an int in Python but is not an amount of money, and a float, a string, zero or a
    negative number is not a payment: a zero or negative output is nonsense and a negative one
    would let a transaction pay out more than it takes in. Every such value is refused at the
    boundary, before coin selection or any transaction is built.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise BackendError("invalid_amount",
                           "%s must be a positive whole number of satoshis, got %r." % (what, value))
    return value


class DemoBackend(Backend):
    name = "demo"
    simulated = True

    def __init__(self, network="main"):
        self.network = network
        self.blocks: List[Dict] = []
        self.txs: Dict[str, Dict] = {}
        self._utxos: Dict[tuple, Dict] = {}
        self.mempool: List[str] = []
        self.wallet: Dict[str, Dict] = {}
        self.history: List[Dict] = []  # chronological, confirmations computed on read
        self.coinbase_txid: Dict[int, str] = {}  # block height -> coinbase txid
        self._address_counter = 0
        self._tx_counter = 0
        self.treasury = demo_address("treasury", network)
        self.alice = demo_address("alice", network)
        self.bob = demo_address("bob", network)
        self.carol = demo_address("carol", network)
        self.wallet[self.treasury] = {"label": "demo-treasury", "created": BASE_TIME}
        self.wallet[self.alice] = {"label": "alice", "created": BASE_TIME}
        self._seed()

    # -- chain construction ----------------------------------------------
    @property
    def height(self):
        return len(self.blocks) - 1

    def _block_time(self, height):
        return BASE_TIME + BLOCK_SPACING_S * height

    def _confirmations(self, block_height):
        return None if block_height is None else self.height - block_height + 1

    def _coinbase_txid(self, height):
        """The coinbase of a mined block (the toy has no maturity rule)."""
        return self.coinbase_txid[height]

    def _make_tx(self, inputs, outputs, kind="send"):
        """Build an UNCONFIRMED tx. ``inputs`` is a list of (prev_txid, vout)
        or None for a coinbase; ``outputs`` a list of (address, sats).

        The toy refuses a transaction that could create value: every output is a positive
        whole number of satoshis, no outpoint is spent twice (counting one coin twice would
        make the inputs look worth twice as much, so the outputs could exceed what is really
        there), and the outputs may not exceed the inputs."""
        # checked before the counter moves or any coin is looked up, so a refused transaction
        # leaves the chain exactly as it was
        checked = [_positive_sats(sats, "demo: output %d" % n)
                   for n, (_address, sats) in enumerate(outputs)]
        spent = []
        if inputs is not None:
            seen = set()
            for prev_txid, vout in inputs:
                if (prev_txid, vout) in seen:
                    raise BackendError("invalid_input", "demo: input %s/%d is spent twice" % (prev_txid, vout))
                seen.add((prev_txid, vout))
                # A coin the chain does not hold is not an input: refused here, before the counter
                # moves, with the module's own reason (a KeyError would escape the backend contract).
                if (prev_txid, vout) not in self._utxos:
                    raise BackendError("invalid_input", "demo: input %s/%d is not a coin this chain holds"
                                       % (prev_txid, vout))
                spent.append(self._utxos[(prev_txid, vout)])
        input_total = COINBASE_SATS if inputs is None else sum(row["value_sats"] for row in spent)
        output_total = sum(checked)
        if output_total > input_total:
            raise BackendError("insufficient_funds", "demo: outputs exceed inputs")
        # Everything is validated: only now does a transaction take a name and a body.
        self._tx_counter += 1
        label = "%s:%d:%s" % (kind, self._tx_counter, ",".join("%s/%d" % (a, s) for a, s in outputs)[:80])
        internal = merkle.double_sha256(("maza-mcp-demo:tx:" + label).encode("utf-8"))
        txid = internal[::-1].hex()
        vin = []
        if inputs is None:
            vin.append({"txid": None, "vout": None, "coinbase": True, "value_sats": None, "addresses": []})
        else:
            for (prev_txid, vout), coin in zip(inputs, spent):
                vin.append({"txid": prev_txid, "vout": vout, "coinbase": False, "value_sats": coin["value_sats"],
                            "addresses": [coin["address"]]})
        vout = [{"n": n, "value_sats": sats, "script_type": "p2pkh", "addresses": [address]}
                for n, ((address, _sats), sats) in enumerate(zip(outputs, checked))]
        return {
            "txid": txid, "height": None, "confirmations": None, "blockhash": None, "blocktime": None,
            "time": self._block_time(self.height) + 30,
            "size": fees.estimate_size(len(vin), len(vout)),
            "vsize": fees.estimate_size(len(vin), len(vout)),
            "locktime": 0, "version": 1, "vin": vin, "vout": vout,
            "input_total_sats": input_total, "output_total_sats": output_total,
            "fee_sats": input_total - output_total, "hex": None, "source": "demo",
        }

    def _queue(self, tx):
        """Put a built tx in the mempool: spend its inputs, credit its
        outputs as unconfirmed."""
        for item in tx["vin"]:
            if not item["coinbase"]:
                self._utxos.pop((item["txid"], item["vout"]), None)
        self._credit(tx)
        self.mempool.append(tx["txid"])
        self._record_wallet_rows(tx)

    def _credit(self, tx):
        """Register a tx and its (still unconfirmed) outputs."""
        for out in tx["vout"]:
            self._utxos[(tx["txid"], out["n"])] = {"address": out["addresses"][0],
                                                  "value_sats": out["value_sats"], "height": None}
        self.txs[tx["txid"]] = tx

    def _include(self, tx, height, blockhash):
        tx.update(height=height, confirmations=self.height - height + 1, blockhash=blockhash,
                  blocktime=self._block_time(height), time=self._block_time(height))
        for out in tx["vout"]:
            self._utxos[(tx["txid"], out["n"])]["height"] = height

    def _mine(self):
        height = len(self.blocks)
        blockhash = merkle.double_sha256(("maza-mcp-demo:block:%d" % height).encode("utf-8"))[::-1].hex()
        coinbase = self._make_tx(None, [(self.treasury, COINBASE_SATS)], kind="coinbase")
        self._credit(coinbase)
        self.coinbase_txid[height] = coinbase["txid"]
        included = [coinbase] + [self.txs[txid] for txid in self.mempool]
        txids = [tx["txid"] for tx in included]
        block = {
            "hash": blockhash, "height": height, "time": self._block_time(height),
            "mediantime": self._block_time(height), "ntx": len(included), "txids": txids,
            "merkleroot": merkle.merkle_root(txids),
            "previousblockhash": self.blocks[-1]["hash"] if self.blocks else None,
            "nextblockhash": None, "difficulty": 1.0, "powtype": "demo",
            "size": sum(tx["size"] for tx in included), "source": "demo",
        }
        if self.blocks:
            self.blocks[-1]["nextblockhash"] = blockhash
        self.blocks.append(block)
        for tx in included:
            self._include(tx, height, blockhash)
            if tx["vin"][0]["coinbase"]:
                self._record_wallet_rows(tx)
        self.mempool = []
        return block

    def _record_wallet_rows(self, tx):
        """listtransactions-shaped rows for the wallet's own inputs and
        outputs (confirmations are recomputed on read)."""
        coinbase = tx["vin"][0]["coinbase"]
        for out in tx["vout"]:
            for address in out["addresses"]:
                if address in self.wallet:
                    self.history.append({
                        "txid": tx["txid"], "address": address, "account": self.wallet[address]["label"],
                        "category": "generate" if coinbase else "receive",
                        "amount_sats": out["value_sats"], "fee_sats": None, "vout": out["n"],
                    })
        if not coinbase:
            sent = {}
            for item in tx["vin"]:
                for address in item["addresses"]:
                    if address in self.wallet:
                        sent[address] = sent.get(address, 0) + item["value_sats"]
            for address, amount in sent.items():
                change_back = sum(out["value_sats"] for out in tx["vout"] for a in out["addresses"] if a == address)
                self.history.append({
                    "txid": tx["txid"], "address": address, "account": self.wallet[address]["label"],
                    "category": "send", "amount_sats": -(amount - change_back), "fee_sats": tx["fee_sats"], "vout": -1,
                })

    def _seed(self):
        self._mine()  # 0: coinbase -> treasury
        a = self._make_tx([(self._coinbase_txid(0), 0)],
                          [(self.alice, 1_250_000_000), (self.treasury, COINBASE_SATS - 1_250_000_000 - SEED_FEE_SATS)])
        self._queue(a)
        self._mine()  # 1
        b = self._make_tx([(self._coinbase_txid(1), 0)],
                          [(self.bob, 300_000_000), (self.treasury, COINBASE_SATS - 300_000_000 - SEED_FEE_SATS)])
        self._queue(b)
        self._mine()  # 2
        c = self._make_tx([(a["txid"], 0)],
                          [(self.carol, 125_000_000), (self.alice, 1_250_000_000 - 125_000_000 - SEED_FEE_SATS)])
        self._queue(c)
        self._mine()  # 3
        self._mine()  # 4
        self._mine()  # 5

    # -- public surface ---------------------------------------------------
    def capabilities(self):
        return {READ, SEARCH, PROOF, WALLET, SPEND}

    def mine(self, count=1):
        """Confirm the mempool (demo helper for tests and demos; not a tool)."""
        return [self._mine() for _ in range(count)]

    def status(self):
        tip = self.blocks[-1]
        return {
            "chain": self.network, "simulated": True,
            "height": self.height, "headers": self.height, "tip_hash": tip["hash"], "tip_time": tip["time"],
            "ibd": False, "progress": 1.0, "difficulty": tip["difficulty"], "softforks": {},
            "warnings": ["DEMO: an in-memory toy chain, not the MAZA blockchain."],
            "source": "demo",
        }

    def block(self, ref):
        found = None
        if isinstance(ref, int) and not isinstance(ref, bool):
            if 0 <= ref < len(self.blocks):
                found = self.blocks[ref]
        elif isinstance(ref, str) and len(ref) == 64:
            found = next((b for b in self.blocks if b["hash"] == ref.lower()), None)
        if found is None:
            raise NotFound("No block %r on the demo chain (heights 0..%d)." % (ref, self.height))
        out = dict(found)
        out["confirmations"] = self.height - out["height"] + 1
        return out

    def transaction(self, txid, resolve_inputs=True):
        tx = self.txs.get(str(txid).lower())
        if tx is None:
            raise NotFound("Transaction %s is not on the demo chain." % txid)
        out = dict(tx)
        out["confirmations"] = self._confirmations(tx["height"])
        return out

    def proof(self, height, txid):
        block = self.block(height)
        try:
            index = block["txids"].index(txid.lower())
        except ValueError:
            raise NotFound("Transaction %s is not in block %s." % (txid, height))
        branch, pos = merkle.merkle_branch(block["txids"], index)
        return {"height": block["height"], "blockhash": block["hash"], "merkleroot": block["merkleroot"],
                "txid": txid.lower(), "merkle": branch, "pos": pos,
                "verified": merkle.verify_merkle_proof(txid.lower(), block["merkleroot"], branch, pos)}

    def _address_rows(self, address):
        rows = []
        for tx in self.txs.values():
            for out in tx["vout"]:
                if address in out["addresses"]:
                    rows.append({"txid": tx["txid"], "height": tx["height"], "time": tx["blocktime"] or tx["time"],
                                 "value_sats": out["value_sats"], "direction": "in",
                                 "confirmations": self._confirmations(tx["height"]) or 0})
            for item in tx["vin"]:
                if address in item["addresses"]:
                    rows.append({"txid": tx["txid"], "height": tx["height"], "time": tx["blocktime"] or tx["time"],
                                 "value_sats": item["value_sats"], "direction": "out",
                                 "confirmations": self._confirmations(tx["height"]) or 0})
        rows.sort(key=lambda row: (-1 if row["height"] is None else row["height"], row["txid"]))
        return rows

    def address_info(self, address, limit=10):
        report = inspect(address)
        if not report["valid"]:
            raise BackendError("invalid_address", "Not a well-formed address: %s" % report["reason"])
        self._require_network(report, self.network, address)
        balance = sum(u["value_sats"] for u in self._utxos.values()
                      if u["address"] == address and u["height"] is not None)
        unconfirmed = sum(u["value_sats"] for u in self._utxos.values()
                          if u["address"] == address and u["height"] is None)
        rows = self._address_rows(address)
        return {
            "address": address, "network": report["network"], "kind": report["kind"],
            "in_wallet": address in self.wallet,
            "balance_sats": balance, "unconfirmed_balance_sats": unconfirmed,
            "total_received_sats": sum(r["value_sats"] for r in rows if r["direction"] == "in" and r["height"] is not None),
            "tx_count": len({r["txid"] for r in rows}),
            "truncated": len(rows) > limit,
            "txs": rows[:limit], "indexed_height": self.height, "source": "demo",
        }

    def received(self, address, minconf=1):
        """Everything ever paid to ``address`` (spent or not) with at least
        ``minconf`` confirmations."""
        total = 0
        for tx in self.txs.values():
            if (self._confirmations(tx["height"]) or 0) < minconf:
                continue
            for out in tx["vout"]:
                if address in out["addresses"]:
                    total += out["value_sats"]
        return total

    def search(self, query):
        query = str(query).strip()
        if inspect(query)["valid"]:
            info = self.address_info(query, limit=1)
            return {"type": "address", "query": query, "balance_sats": info["balance_sats"],
                    "tx_count": info["tx_count"]}
        if len(query) == 64 and all(c in "0123456789abcdefABCDEF" for c in query):
            if query.lower() in self.txs:
                return {"type": "transaction", "query": query, "height": self.txs[query.lower()]["height"]}
            for block in self.blocks:
                if block["hash"] == query.lower():
                    return {"type": "block", "query": query, "height": block["height"]}
            return {"type": "unknown", "query": query, "note": "not on the demo chain"}
        if query.isdecimal() and len(query) <= 7 and int(query) <= self.height:
            return {"type": "block", "query": query, "height": int(query)}
        return {"type": "unknown", "query": query}

    def wallet_info(self):
        by_address = {}
        for utxo in self._utxos.values():
            if utxo["address"] in self.wallet:
                entry = by_address.setdefault(utxo["address"], {"confirmed_sats": 0, "unconfirmed_sats": 0})
                entry["confirmed_sats" if utxo["height"] is not None else "unconfirmed_sats"] += utxo["value_sats"]
        return {
            "wallet_loaded": True, "wallet_name": "demo-wallet", "simulated": True,
            "balance_sats": sum(e["confirmed_sats"] for e in by_address.values()),
            "unconfirmed_balance_sats": sum(e["unconfirmed_sats"] for e in by_address.values()),
            "immature_balance_sats": 0,
            "tx_count": len(self.history),
            "addresses": [{"address": address, "label": self.wallet[address]["label"],
                           **by_address.get(address, {"confirmed_sats": 0, "unconfirmed_sats": 0})}
                          for address in self.wallet],
            "accounts": {}, "multi_account": False, "encrypted": False, "unlocked": True,
            "utxo_count": sum(1 for u in self._utxos.values() if u["address"] in self.wallet),
            "source": "demo",
        }

    def new_address(self, label=""):
        self._address_counter += 1
        address = demo_address("wallet-%d" % self._address_counter, self.network)
        self.wallet[address] = {"label": label or "maza-mcp", "created": self._block_time(self.height)}
        return address

    def utxos(self, minconf=1, addresses=None, limit=100):
        wanted = set(addresses) if addresses else None
        rows = []
        for (txid, n), utxo in self._utxos.items():
            if utxo["address"] not in self.wallet:
                continue
            if wanted is not None and utxo["address"] not in wanted:
                continue
            confirmations = self._confirmations(utxo["height"]) or 0
            if confirmations < minconf:
                continue
            rows.append({"txid": txid, "vout": n, "address": utxo["address"], "amount_sats": utxo["value_sats"],
                         "confirmations": confirmations, "spendable": True, "solvable": True,
                         "safe": confirmations >= 1, "account": self.wallet[utxo["address"]]["label"]})
        rows.sort(key=lambda row: (-row["amount_sats"], row["txid"], row["vout"]))
        return rows[:limit]

    def transactions(self, count=10, skip=0, address=None):
        rows = [row for row in reversed(self.history) if address is None or row["address"] == address]
        out = []
        for row in rows[skip:skip + count]:
            tx = self.txs[row["txid"]]
            out.append({
                **row, "label": row["account"],
                "confirmations": self._confirmations(tx["height"]) or 0,
                "blockhash": tx["blockhash"], "blocktime": tx["blocktime"], "time": tx["time"],
            })
        return out

    def fee_estimate(self, sats=0):
        """The toy chain's fee: the wallet's fallback rate on a typical 2-in/2-out payment."""
        size = fees.estimate_size(2, 2)
        fee, reason = fees.minimum_fee(size)
        return {"sat_per_kb": fees.FALLBACK_FEE_PER_KB, "target_blocks": None, "typical_size_bytes": size,
                "fee_sats": fee, "fee_reason": reason, "max_fee_sats": fees.MAX_TX_FEE_SATS, "stale": False,
                "simulated": True}

    def send(self, to_address, sats, comment_text="", source_addresses=None):
        # the amount is checked before a payee is inspected, before any coin is chosen and before
        # any transaction is built: a zero, a negative, a boolean or a non-integer amount is not
        # a payment, and a negative one would inflate the wallet through oversized change
        sats = _positive_sats(sats, "A payment")
        report = inspect(to_address)
        if not report["valid"]:
            raise BackendError("invalid_address", "Not a well-formed address: %s" % report["reason"])
        self._require_network(report, self.network, to_address)
        allowed = set(source_addresses) if source_addresses else set(self.wallet)
        unknown = sorted(allowed - set(self.wallet))
        if unknown:
            raise BackendError("source_not_in_wallet",
                               "MAZA_MCP_SPEND_FROM names addresses this wallet does not hold: %s" % ", ".join(unknown))
        candidates = sorted(
            ((key, utxo) for key, utxo in self._utxos.items()
             if utxo["address"] in allowed and utxo["height"] is not None),
            key=lambda pair: (-pair[1]["value_sats"], pair[0][0], pair[0][1]))
        available = sum(utxo["value_sats"] for _key, utxo in candidates)
        need = "Not enough confirmed funds in the permitted addresses: have %s MAZA, need at least %s MAZA."
        picked = []
        total = 0
        for key, utxo in candidates:
            picked.append(key)
            total += utxo["value_sats"]
            fee, _reason = fees.minimum_fee(fees.estimate_size(len(picked), 2))
            change = total - sats - fee
            if change < 0:
                # Not covered yet: these coins cannot pay the payment and its fee, so the next one is
                # needed. (A negative change once fell into the dust branch below, where it lowered the
                # fee by the shortfall - and a payment larger than the largest coin then failed, or was
                # "paid" with no fee at all.)
                continue
            outputs = [(to_address, sats)]
            if change >= fees.DUST_LIMIT_SATS:
                outputs.append((self._utxos[picked[0]]["address"], change))
            else:
                # Dust change folds into the fee, as the wallet does: it is left out of the outputs.
                change = 0
            tx = self._make_tx(picked, outputs)
            self._queue(tx)
            return {
                "txid": tx["txid"], "amount_sats": sats, "fee_sats": tx["fee_sats"], "inputs_used": len(picked),
                "change_sats": change, "confirmations": 0, "simulated": True,
                "coin_scope": ("restricted:%d address(es)" % len(allowed)) if source_addresses else "wallet-default",
                "source": "demo",
            }
        raise BackendError("insufficient_funds", need % (from_sats(available), from_sats(sats)),
                           available_sats=available, needed_sats=sats)

    def node_validate(self, address):
        report = inspect(address)
        return {"isvalid": report["valid"], "ismine": address in self.wallet, "iswatchonly": False,
                "account": self.wallet.get(address, {}).get("label"), "simulated": True}

    def broadcast(self, raw_tx_hex):
        raise BackendError("unsupported", "The demo chain cannot relay a raw transaction; use send.")
