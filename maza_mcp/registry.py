"""The tool registry: one entry per MCP tool, with its input schema.

A tool is registered with the :func:`tool` decorator on a plain function
``fn(server, arguments) -> dict``. The registry knows nothing about
transports (stdio, HTTP) or about the ``mcp`` package, so the same
definitions drive ``tools/list``, the CLI, the tests and the docs.

Categories decide WHO may call a tool, independently of its name:

    info      always on               get_status
    convert   always on               parse_amount, inspect_address, parse_uri, make_uri, convert, get_price
    read      needs READ capability   get_block, get_transaction, get_address
    search    needs SEARCH            search
    proof     needs PROOF             get_merkle_proof
    verify    always on (pure local)  verify_merkle_proof
    wallet    needs WALLET            get_wallet_info, get_new_address, list_transactions, list_utxos
    spend     needs SPEND + switched on by the operator   preview_send, send
    broadcast needs MAZA_MCP_ALLOW_BROADCAST (never on the simulated chain)  broadcast_tx
    limits    while a cap is in force                     set_spend_limits
    admin     needs MAZA_MCP_ALLOW_ADMIN                  node_diagnostics, wallet_backup, rpc_read
    demo      simulated backend only                      demo_mine

A tool that is switched off is not listed, so an agent cannot stumble into
it; calling a tool that is not listed, by name, answers ``tool_not_available``.
The one exception is the simulated chain, whose two spend tools are listed
with the switch off as well: its money is simulated, and switching sending on
there is the rehearsal that also makes the two caps mandatory.
"""

from typing import Callable, Dict, List

from .backends import ADMIN, PROOF, READ, SEARCH, SPEND, WALLET

CATEGORY_ORDER = ("info", "convert", "read", "search", "proof", "verify", "wallet", "spend", "broadcast", "limits",
                  "admin", "demo", "merchant")
CAPABILITIES = frozenset((READ, SEARCH, PROOF, WALLET, SPEND, ADMIN))


class ToolSpec:
    def __init__(self, name, category, title, description, schema, read_only, destructive, idempotent, open_world,
                 chain):
        self.name = name
        self.category = category
        self.title = title
        self.description = description
        self.schema = schema
        self.read_only = read_only
        self.destructive = destructive
        self.idempotent = idempotent
        self.open_world = open_world
        self.chain = chain  # reads chain or wallet data (so it is "simulated" on the demo backend)
        self.fn = None

    def definition(self):
        """The ``tools/list`` entry (JSON Schema for the arguments, MCP annotations for hosts)."""
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": self.idempotent,
                "openWorldHint": self.open_world,
            },
        }


SPECS: Dict[str, ToolSpec] = {}


def schema(properties, required=()):
    """An object schema that refuses unknown arguments (a typo'd or invented
    parameter must fail loudly, never be ignored)."""
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def tool(name, category, title, description, input_schema, read_only=True, destructive=False, idempotent=True,
         open_world=True, chain=True):
    if category not in CATEGORY_ORDER:
        raise ValueError("unknown tool category %r" % category)
    if name in SPECS:
        raise ValueError("tool %r is registered twice" % name)

    def register(fn: Callable):
        spec = ToolSpec(name, category, title, description, input_schema, read_only, destructive, idempotent,
                        open_world, chain)
        spec.fn = fn
        SPECS[name] = spec
        return fn

    return register


def capabilities(backend, config):
    """What the backend CONFIRMED it can do, and nothing when it could not say.

    The probe is remote data like any other: a failure (a node that is not up yet, a timeout) or an
    answer that is not a collection of the capability names this server knows confirms nothing. The
    registry then fails CLOSED - the tools that need a capability are not listed, because a guessed
    capability lists a tool an agent will call on a node that never said it could serve it. ``config``
    is accepted for the callers' sake and is no longer read: the configuration is not evidence.
    """
    try:
        reported = backend.capabilities()
    except Exception:
        return set()
    if isinstance(reported, (str, bytes)) or not isinstance(reported, (set, frozenset, list, tuple)):
        return set()
    confirmed = set()
    for name in reported:
        # One name this server does not know makes the WHOLE answer untrustworthy: a probe that
        # answered something malformed has not been understood, so it confirms nothing.
        if not isinstance(name, str) or name not in CAPABILITIES:
            return set()
        confirmed.add(name)
    return confirmed


def enabled_names(config, backend):
    """The tools this server exposes, in registry order."""
    caps = capabilities(backend, config)
    simulated = bool(getattr(backend, "simulated", False))
    names = []
    for spec in SPECS.values():
        category = spec.category
        on = (
            category in ("info", "convert", "verify")
            or (category == "merchant" and config.merchant_url and config.merchant_token)
            or (category == "read" and READ in caps)
            or (category == "search" and SEARCH in caps)
            or (category == "proof" and PROOF in caps)
            or (category == "wallet" and WALLET in caps)
            or (category == "spend" and SPEND in caps and (config.allow_send or simulated))
            or (category == "broadcast" and config.allow_broadcast and not simulated)
            or (category == "limits" and (config.allow_send or config.allow_broadcast))
            or (category == "admin" and config.allow_admin and ADMIN in caps)
            or (category == "demo" and simulated and hasattr(backend, "mine"))
        )
        if on:
            names.append(spec.name)
    return names


def definitions(names: List[str]):
    return [SPECS[name].definition() for name in names if name in SPECS]


__all__ = ["CATEGORY_ORDER", "SPECS", "ToolSpec", "capabilities", "definitions", "enabled_names", "schema", "tool"]
