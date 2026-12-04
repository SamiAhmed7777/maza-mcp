"""Backends: where the server's facts come from.

One interface, three implementations:

* :class:`DemoBackend` - an in-memory toy chain with a wallet. Every
  tool works with no network and no money. Marked ``simulated``.
* :class:`IndexerBackend` - the MAZA lean indexer over HTTPS (read-only:
  chain, addresses, transactions, merkle proofs, search).
* :class:`MazadBackend` - a mazad node over JSON-RPC (chain, wallet,
  spending, diagnostics).
* :class:`Composite` - routes each capability to whichever backend has
  it (reads prefer the indexer, wallet and spend go to the daemon).

Backends return NORMALIZED shapes: snake_case keys, money as integer
satoshis, ``None`` for "unknown", and they raise :class:`BackendError`
with a fixed ``reason`` code - never a raw exception from a transport.
"""

from typing import Set

READ = "read"
SEARCH = "search"
PROOF = "proof"
WALLET = "wallet"
SPEND = "spend"
ADMIN = "admin"


class BackendError(Exception):
    """A backend could not answer. ``reason`` is a fixed short code;
    ``message`` is safe to show an agent or a user; ``details`` carries
    structured facts (amounts, limits)."""

    def __init__(self, reason, message, **details):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.details = details


class Unsupported(BackendError):
    """The configured backends cannot do this at all."""

    def __init__(self, message, missing=None):
        super().__init__("unsupported", message)
        self.missing = list(missing or [])


class NotFound(BackendError):
    def __init__(self, message, **details):
        super().__init__("not_found", message, **details)


class Backend:
    name = "base"
    simulated = False
    network = "main"

    def capabilities(self) -> Set[str]:
        return set()

    def supports(self, capability):
        return capability in self.capabilities()

    # Every optional operation defaults to a loud "not here".
    def _unsupported(self, what, missing):
        raise Unsupported(
            "%s is not available through the %s backend. %s" % (what, self.name, missing), missing=[what])

    def status(self):
        self._unsupported("chain status", "Configure MAZA_MCP_RPC_URL or MAZA_MCP_INDEXER_URL.")

    def address_info(self, address, limit=10):
        self._unsupported("address lookups", "Configure MAZA_MCP_INDEXER_URL (any address) or MAZA_MCP_RPC_URL (wallet addresses).")

    def transaction(self, txid, resolve_inputs=True):
        self._unsupported("transaction lookups", "Configure MAZA_MCP_RPC_URL (a node with txindex) or MAZA_MCP_INDEXER_URL.")

    def block(self, ref):
        self._unsupported("block lookups", "Configure MAZA_MCP_RPC_URL or MAZA_MCP_INDEXER_URL.")

    def search(self, query):
        self._unsupported("search", "Configure MAZA_MCP_INDEXER_URL.")

    def proof(self, height, txid):
        self._unsupported("merkle proofs", "Configure MAZA_MCP_RPC_URL or MAZA_MCP_INDEXER_URL.")

    def node_validate(self, address):
        self._unsupported("node address validation", "Configure MAZA_MCP_RPC_URL.")

    def wallet_info(self):
        self._unsupported("wallet access", "Configure MAZA_MCP_RPC_URL pointing at a mazad with a loaded wallet.")

    def new_address(self, label=""):
        self._unsupported("wallet address generation", "Configure MAZA_MCP_RPC_URL pointing at a mazad with a loaded wallet.")

    def utxos(self, minconf=1, addresses=None, limit=100):
        self._unsupported("UTXO listing", "Configure MAZA_MCP_RPC_URL pointing at a mazad with a loaded wallet.")

    def transactions(self, count=10, skip=0, address=None):
        self._unsupported("wallet history", "Configure MAZA_MCP_RPC_URL pointing at a mazad with a loaded wallet.")

    def received(self, address, minconf=1):
        self._unsupported("received-by-address totals", "Configure MAZA_MCP_RPC_URL.")

    def fee_estimate(self, sats=0):
        self._unsupported("the fee estimate", "Configure MAZA_MCP_RPC_URL: a mazad quotes the fee rate; the indexer has none.")

    def send(self, to_address, sats, comment_text="", source_addresses=None):
        self._unsupported("spending", "Spending needs a mazad wallet (MAZA_MCP_RPC_URL) and MAZA_MCP_ALLOW_SEND=1 with caps.")

    def broadcast(self, raw_tx_hex):
        self._unsupported("broadcasting", "Broadcasting needs a mazad (MAZA_MCP_RPC_URL) and MAZA_MCP_ALLOW_BROADCAST=1.")

    def diagnostics(self):
        self._unsupported("node diagnostics", "Diagnostics need a mazad (MAZA_MCP_RPC_URL) and MAZA_MCP_ALLOW_ADMIN=1.")

    def backup(self, path):
        self._unsupported("wallet backup", "Backup needs a mazad (MAZA_MCP_RPC_URL) and MAZA_MCP_ALLOW_ADMIN=1.")

    def rpc_allowlisted(self, method, params):
        self._unsupported("the RPC passthrough", "It needs a mazad (MAZA_MCP_RPC_URL) and MAZA_MCP_ALLOW_ADMIN=1.")

    # -- helpers shared by the concrete backends --------------------------
    @staticmethod
    def _require_network(address_report, network, address):
        """The cross-network guard (DECISIONS.md D18): an address encoded
        for another network can never be paid from this one."""
        if address_report.get("valid") and address_report.get("network") != network:
            raise BackendError(
                "wrong_network",
                "This address is a %s-network address; this server works on %s. Refusing to mix networks."
                % (address_report.get("network"), network),
                address_network=address_report.get("network"), server_network=network)


def build(config):
    """The backend graph for a validated Config."""
    from ..config import ConfigError

    if config.mode == "demo":
        from .demo import DemoBackend

        return DemoBackend(config.network)
    node = None
    indexer = None
    if config.mode in ("auto", "rpc") and config.rpc_url:
        from .mazad import MazadBackend

        node = MazadBackend(
            url=config.rpc_url, user=config.rpc_user, password=config.rpc_password,
            cookie_path=config.rpc_cookie, timeout=config.rpc_timeout, network=config.network,
            change_address=config.change_address)
    if config.mode in ("auto", "indexer") and config.indexer_url:
        from .indexer import IndexerBackend

        indexer = IndexerBackend(config.indexer_url, timeout=config.indexer_timeout, network=config.network)
    if node is None and indexer is None:
        raise ConfigError("no endpoints configured: set MAZA_MCP_RPC_URL and/or MAZA_MCP_INDEXER_URL, "
                          "or MAZA_MCP_MODE=demo for the simulated chain")
    if node is None:
        return indexer
    if indexer is None:
        return node
    return Composite(node, indexer)


class Composite(Backend):
    """Reads from the indexer when there is one, wallet and spend from the
    daemon, status merged so an indexer that lags the node is visible."""

    def __init__(self, node, indexer):
        # Two backends on two networks are two different chains: merging them would serve one
        # chain's heights, addresses and coins as the other's, so the pair is refused instead of
        # one network being written over the other.
        if node.network != indexer.network:
            raise BackendError(
                "network_mismatch",
                "The node backend is on the %s network and the indexer on %s. Refusing to mix networks: "
                "configure both for one chain." % (node.network, indexer.network),
                node_network=node.network, indexer_network=indexer.network)
        self.node = node
        self.indexer = indexer
        self.name = "%s+%s" % (node.name, indexer.name)
        self.simulated = False
        self.network = node.network

    def capabilities(self):
        return self.node.capabilities() | self.indexer.capabilities()

    def status(self):
        merged = self.node.status()
        try:
            index = self.indexer.status()
            merged["indexer"] = {
                "height": index.get("height"),
                "indexed_transactions": index.get("indexed_transactions"),
                "chain": index.get("chain"),
                "behind_node_blocks": (merged.get("height") or 0) - (index.get("height") or 0)
                if merged.get("height") is not None and index.get("height") is not None else None,
            }
            merged["warnings"] = list(merged.get("warnings") or [])
            behind = merged["indexer"]["behind_node_blocks"]
            if behind and behind > 12:
                merged["warnings"].append(
                    "The indexer is %d blocks behind the node: address history and search may miss recent "
                    "transactions (the node's own view is current)." % behind)
        except BackendError as exc:
            merged["indexer"] = {"error": exc.reason}
        return merged

    # Reads prefer the indexer: it has every address, the node only its own.
    def address_info(self, address, limit=10):
        return self.indexer.address_info(address, limit=limit)

    def transaction(self, txid, resolve_inputs=True):
        try:
            return self.indexer.transaction(txid, resolve_inputs=resolve_inputs)
        except NotFound:
            # the indexer lags the node, or the node keeps a wallet copy without txindex
            return self.node.transaction(txid, resolve_inputs=resolve_inputs)

    def block(self, ref):
        try:
            return self.indexer.block(ref)
        except BackendError as exc:
            if exc.reason not in ("not_found", "unsupported"):
                raise
            return self.node.block(ref)

    def search(self, query):
        return self.indexer.search(query)

    def proof(self, height, txid):
        try:
            return self.indexer.proof(height, txid)
        except NotFound:
            return self.node.proof(height, txid)

    def node_validate(self, address):
        return self.node.node_validate(address)

    def received(self, address, minconf=1):
        return self.indexer.received(address, minconf=minconf)

    def wallet_info(self):
        return self.node.wallet_info()

    def new_address(self, label=""):
        return self.node.new_address(label)

    def utxos(self, minconf=1, addresses=None, limit=100):
        return self.node.utxos(minconf=minconf, addresses=addresses, limit=limit)

    def transactions(self, count=10, skip=0, address=None):
        return self.node.transactions(count=count, skip=skip, address=address)

    # The node quotes fee rates; the indexer has no fee estimate of its own.
    def fee_estimate(self, sats=0):
        return self.node.fee_estimate(sats)

    def send(self, to_address, sats, comment_text="", source_addresses=None):
        return self.node.send(to_address, sats, comment_text, source_addresses)

    def broadcast(self, raw_tx_hex):
        return self.node.broadcast(raw_tx_hex)

    def diagnostics(self):
        return self.node.diagnostics()

    def backup(self, path):
        return self.node.backup(path)

    def rpc_allowlisted(self, method, params):
        return self.node.rpc_allowlisted(method, params)


__all__ = ["Backend", "BackendError", "Unsupported", "NotFound", "Composite", "build",
           "READ", "SEARCH", "PROOF", "WALLET", "SPEND", "ADMIN"]
