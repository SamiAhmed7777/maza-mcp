"""Configuration from environment variables - one place, validated, no secrets out.

Every knob is an env var prefixed MAZA_MCP_. Invalid values fail startup
loudly (a typo in a limit must never silently mean "unlimited").

  Read paths
    MAZA_MCP_INDEXER_URL   https://host/indexer      lean indexer (read-only)
    MAZA_MCP_RPC_URL       http://127.0.0.1:12832    mazad JSON-RPC. No default: set
                                                      this, or MAZA_MCP_RPC_PORT=<n> for
                                                      http://127.0.0.1:<n>
    MAZA_MCP_RPC_USER / MAZA_MCP_RPC_PASSWORD
                           or MAZA_MCP_RPC_COOKIE=<path to mazad's .cookie>
    MAZA_MCP_RPC_TIMEOUT   seconds (default 15)
    MAZA_MCP_INDEXER_TIMEOUT seconds (default 10)

  Modes
    MAZA_MCP_MODE          auto (default) | demo | rpc | indexer
    MAZA_MCP_NETWORK       main (default) | test | regtest   (what the backends serve)

  Spend policy (all default OFF / 0 = refuse)
    MAZA_MCP_ALLOW_SEND    1 to enable `send`
    MAZA_MCP_MAX_SEND_MAZA per-transaction cap in MAZA (required while send or
                            broadcast is on; a value that is set is checked)
    MAZA_MCP_MAX_DAILY_MAZA rolling UTC-day cap in MAZA (the same two rules)
    MAZA_MCP_MAX_SEND_USD the same two limits in dollars - the unit a person
    MAZA_MCP_MAX_DAILY_USD thinks in (mainnet only; one unit per server). A
                            dollar limit is converted at the MAZA price each
                            time a payment is checked (limits.py), so it needs
                            MAZA_MCP_PRICE. `maza-mcp limit` and the
                            set_spend_limits tool change either pair later.
    MAZA_MCP_SPEND_FROM    comma-separated addresses whose UTXOs `send` may
                           consume (raw-tx path; never touches other accounts)
    MAZA_MCP_CHANGE_ADDRESS change goes here when SPEND_FROM is set (default:
                           back to the first input's address); it is checked
                           like the other two addresses, for validity and for
                           network
    MAZA_MCP_ALLOW_TO      comma-separated addresses the server may pay. REQUIRED
                           while MAZA_MCP_ALLOW_SEND=1 on a real chain: with no
                           list there is no default payee, so every payment is
                           refused `payee_allowlist_unset` before a preview
                           token, a build, a signature or a relay (the simulated
                           chain is not gated: its money is fake). Binds `send`
                           and `broadcast_tx`: a relay's every output, change
                           included, must name a listed address, and with no
                           list nothing is relayed (`broadcast_payee_not_allowed`
                           when one output is off the list)
    MAZA_MCP_CONFIRM_SEND  1 = `send` needs the preview_token that
                           preview_send returns for the SAME payment (valid
                           10 minutes, single use). Those ten minutes are
                           the token's own clock and nothing else's: the
                           price's staleness window is a separate fifteen
                           minutes (STALE_AFTER_S in price.py), and it
                           decides whether a quote may still be converted.
    MAZA_MCP_ALLOW_BROADCAST 1 to enable `broadcast_tx` of a raw signed tx
                           (the caps apply to the gross value of its outputs:
                           both are required, with or without MAZA_MCP_ALLOW_SEND)
    MAZA_MCP_ALLOW_ADMIN   1 to enable node diagnostics, the allowlisted RPC
                           passthrough and wallet backup
    MAZA_MCP_STATE_DIR     ledger/idempotency/audit store (default ~/.maza-mcp)
    MAZA_MCP_AUDIT         1 (default) to append one redacted line per tool
                           call to <state dir>/audit.jsonl

  Data sources
    MAZA_MCP_PRICE         1 (default) to enable the price tool
    MAZA_MCP_CMC_API_KEY   optional CoinMarketCap key (official API; the
                           key rides a header, never a URL)
    MAZA_MCP_EXPLORER_URL  optional block explorer base URL for links in
                           results; ONLY for an explorer whose pages are
                           <base>/tx/<txid>, <base>/address/<address> and
                           <base>/block/<hash>. Unset by default: this
                           server ships no explorer address it has not
                           verified.
"""

import os
from dataclasses import dataclass, field
from typing import Tuple

TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off", "")
DEFAULT_RPC_PORT = 12832
DEFAULT_STATE_DIR = os.path.join(os.path.expanduser("~"), ".maza-mcp")
DEFAULT_EXPLORER_URL = ""  # none shipped: no public MAZA explorer address has been verified


class ConfigError(ValueError):
    """Invalid configuration; the server refuses to start."""


def _bool(name, raw, default):
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in TRUE_WORDS:
        return True
    if value in FALSE_WORDS:
        return False
    raise ConfigError("%s must be 1/true/yes/on or 0/false/no/off, got %r" % (name, raw))


def debug_on(raw):
    """``MAZA_MCP_DEBUG``: on for the true words only. Anything else is off, and nothing raises:
    this is read while an unexpected failure is being reported."""
    return raw is not None and raw.strip().lower() in TRUE_WORDS


def _number(name, raw, default, minimum=0.0):
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError("%s must be a number of seconds, got %r" % (name, raw))
    if not (value > minimum) or value != value or value in (float("inf"),):
        raise ConfigError("%s must be > %s, got %r" % (name, minimum, raw))
    return value


def _is_port(text):
    """True for the text of a TCP port number: ASCII digits only, no leading zero, 1..65535."""
    if not text or text[0] not in "123456789":
        return False
    if any(character not in "0123456789" for character in text):
        return False
    return len(text) <= 5 and int(text) < 65536


@dataclass
class Config:
    mode: str = "auto"
    network: str = "main"
    rpc_url: str = ""
    rpc_user: str = ""
    rpc_password: str = ""
    rpc_cookie: str = ""
    rpc_timeout: float = 15.0
    indexer_url: str = ""
    indexer_timeout: float = 10.0
    allow_send: bool = False
    allow_broadcast: bool = False
    allow_admin: bool = False
    confirm_send: bool = False
    max_send_maza: str = ""
    max_daily_maza: str = ""
    # The same two limits in the unit a person thinks in. limits.py converts a
    # dollar limit at the MAZA price whenever a payment is checked.
    max_send_usd: str = ""
    max_daily_usd: str = ""
    spend_from: Tuple[str, ...] = ()
    change_address: str = ""
    # The only addresses value may leave towards: `send`'s payee, and every output of a
    # transaction relayed by `broadcast_tx` (change included). Empty = no permitted payee on
    # a real-money server (both tools refuse); the simulated chain is not gated. The caps
    # bound HOW MUCH leaves the wallet; this bounds WHERE it can go.
    allow_to: Tuple[str, ...] = ()
    state_dir: str = DEFAULT_STATE_DIR
    price_enabled: bool = True
    cmc_api_key: str = ""
    explorer_url: str = DEFAULT_EXPLORER_URL
    audit_enabled: bool = True
    merchant_url: str = ""
    merchant_token: str = field(default="", repr=False)

    @property
    def limits_currency(self):
        """The unit the limits are stated in: "usd" when a dollar limit is set, else "maza"."""
        return "usd" if (self.max_send_usd or self.max_daily_usd) else "maza"

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env

        def get(name, default=""):
            return env.get("MAZA_MCP_" + name, default)

        config = cls()
        config.mode = get("MODE", "auto").strip().lower() or "auto"
        if config.mode not in ("auto", "demo", "rpc", "indexer"):
            raise ConfigError("MAZA_MCP_MODE must be auto, demo, rpc or indexer, got %r" % config.mode)
        config.network = get("NETWORK", "main").strip().lower() or "main"
        if config.network not in ("main", "test", "regtest"):
            raise ConfigError("MAZA_MCP_NETWORK must be main, test or regtest, got %r" % config.network)
        # A port is written in ASCII digits with no leading zero. isdecimal() is not that test: it is
        # true for another script's decimal digits too (U+0662, an Arabic-Indic two, is "2" to int()),
        # so MAZA_MCP_RPC_PORT=<that two> was read as port 2. int() is not that test either: it also
        # takes a sign, whitespace around the digits and underscores between them, none of which is
        # part of a port number. A blank value is still "not set".
        port = get("RPC_PORT")
        if port.strip() and not _is_port(port):
            raise ConfigError("MAZA_MCP_RPC_PORT must be a TCP port number, got %r" % port)
        config.rpc_url = get("RPC_URL").strip() or ("http://127.0.0.1:%d" % int(port) if port.strip() else "")
        config.rpc_user = get("RPC_USER").strip()
        config.rpc_password = get("RPC_PASSWORD").strip()
        config.rpc_cookie = get("RPC_COOKIE").strip()
        config.rpc_timeout = _number("MAZA_MCP_RPC_TIMEOUT", get("RPC_TIMEOUT"), 15.0, minimum=0.0)
        config.indexer_url = get("INDEXER_URL").strip().rstrip("/")
        config.indexer_timeout = _number("MAZA_MCP_INDEXER_TIMEOUT", get("INDEXER_TIMEOUT"), 10.0, minimum=0.0)
        config.allow_send = _bool("MAZA_MCP_ALLOW_SEND", env.get("MAZA_MCP_ALLOW_SEND"), False)
        config.allow_broadcast = _bool("MAZA_MCP_ALLOW_BROADCAST", env.get("MAZA_MCP_ALLOW_BROADCAST"), False)
        config.allow_admin = _bool("MAZA_MCP_ALLOW_ADMIN", env.get("MAZA_MCP_ALLOW_ADMIN"), False)
        config.confirm_send = _bool("MAZA_MCP_CONFIRM_SEND", env.get("MAZA_MCP_CONFIRM_SEND"), False)
        config.max_send_maza = get("MAX_SEND_MAZA").strip()
        config.max_daily_maza = get("MAX_DAILY_MAZA").strip()
        config.max_send_usd = get("MAX_SEND_USD").strip()
        config.max_daily_usd = get("MAX_DAILY_USD").strip()
        config.spend_from = tuple(sorted({part.strip() for part in get("SPEND_FROM").split(",") if part.strip()}))
        config.change_address = get("CHANGE_ADDRESS").strip()
        config.allow_to = tuple(sorted({part.strip() for part in get("ALLOW_TO").split(",") if part.strip()}))
        config.state_dir = get("STATE_DIR").strip() or DEFAULT_STATE_DIR
        config.price_enabled = _bool("MAZA_MCP_PRICE", env.get("MAZA_MCP_PRICE"), True)
        config.cmc_api_key = get("CMC_API_KEY").strip()
        config.explorer_url = get("EXPLORER_URL").strip() or DEFAULT_EXPLORER_URL
        config.audit_enabled = _bool("MAZA_MCP_AUDIT", env.get("MAZA_MCP_AUDIT"), True)
        config.merchant_url = get("MERCHANT_URL").strip().rstrip("/")
        config.merchant_token = get("MERCHANT_TOKEN").strip()
        config.validate_merchant()
        return config

    def validate_merchant(self):
        if bool(self.merchant_url) != bool(self.merchant_token):
            raise ConfigError("Set both MAZA_MCP_MERCHANT_URL and MAZA_MCP_MERCHANT_TOKEN")
        if self.merchant_url:
            _check_url(self.merchant_url, "MAZA_MCP_MERCHANT_URL")
            if any(c in self.merchant_url for c in "?#") or any(c.isspace() for c in self.merchant_token):
                raise ConfigError("Invalid MazaPay endpoint or merchant token")

    def validate(self):
        """Raise ConfigError for a configuration that must not start."""
        if self.mode == "rpc" and not self.rpc_url:
            raise ConfigError("MAZA_MCP_RPC_URL is required in rpc mode (e.g. http://127.0.0.1:%d)" % DEFAULT_RPC_PORT)
        if self.mode == "indexer" and not self.indexer_url:
            raise ConfigError("MAZA_MCP_INDEXER_URL is required in indexer mode")
        if self.mode == "auto" and not (self.rpc_url or self.indexer_url):
            raise ConfigError("no endpoints configured: set MAZA_MCP_RPC_URL and/or MAZA_MCP_INDEXER_URL, "
                              "or MAZA_MCP_MODE=demo for the simulated chain")
        if self.allow_send and not self.rpc_url and self.mode != "demo":
            # demo + ALLOW_SEND is a rehearsal: the caps run against the simulated chain
            raise ConfigError("MAZA_MCP_ALLOW_SEND=1 needs a daemon: set MAZA_MCP_RPC_URL")
        if self.rpc_url:
            _check_url(self.rpc_url, "MAZA_MCP_RPC_URL")
        if self.indexer_url:
            _check_url(self.indexer_url, "MAZA_MCP_INDEXER_URL")
        if self.allow_send and self.mode == "indexer":
            raise ConfigError("the indexer is read-only; MAZA_MCP_ALLOW_SEND needs a daemon (rpc mode)")
        if self.allow_broadcast and self.mode == "indexer":
            raise ConfigError("the indexer is read-only; MAZA_MCP_ALLOW_BROADCAST needs a daemon (rpc mode)")
        if self.allow_broadcast and not self.rpc_url and self.mode != "demo":
            # The rule ALLOW_SEND has above: a relay needs a daemon. Without one the tool would
            # be listed and refuse every call with a text about the switch, which is on.
            raise ConfigError("MAZA_MCP_ALLOW_BROADCAST=1 needs a daemon: set MAZA_MCP_RPC_URL")
        from .limits import LimitsError, usd_units
        from .money import MoneyError, to_sats

        # A cap that is set has to be well formed whatever the switches say: the tools read both
        # when they start, and a typo would then surface as an unexpected failure instead of
        # configuration. Refusing it here names the variable, as the rest of this method does.
        for name, raw in (("MAZA_MCP_MAX_SEND_MAZA", self.max_send_maza),
                          ("MAZA_MCP_MAX_DAILY_MAZA", self.max_daily_maza)):
            if raw:
                try:
                    to_sats(raw, field=name)
                except MoneyError as exc:
                    raise ConfigError(str(exc))
        # The dollar limits are held to the same rule, in their own grammar; and a pair in dollars
        # only means something where MAZA has a price.
        for name, raw in (("MAZA_MCP_MAX_SEND_USD", self.max_send_usd),
                          ("MAZA_MCP_MAX_DAILY_USD", self.max_daily_usd)):
            if raw:
                try:
                    usd_units(raw, field=name)
                except LimitsError as exc:
                    raise ConfigError(exc.message)
        if self.max_send_usd or self.max_daily_usd:
            if self.max_send_maza or self.max_daily_maza:
                raise ConfigError("State the limits in one unit: MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA, "
                                  "or MAZA_MCP_MAX_SEND_USD and MAZA_MCP_MAX_DAILY_USD")
            if self.network != "main":
                raise ConfigError("MAZA_MCP_MAX_SEND_USD states a limit in dollars, and the %s network's coins have "
                                  "no market: state the limits in MAZA" % self.network)
            if not self.price_enabled:
                raise ConfigError("A dollar limit is converted at the MAZA price: leave MAZA_MCP_PRICE on, or state "
                                  "the limits in MAZA")
        if self.allow_send or self.allow_broadcast:
            # A relayed transaction was signed elsewhere, but its outputs are value this server puts
            # on the network, so they are capped like a payment: the two caps are required for
            # broadcasting too, with or without MAZA_MCP_ALLOW_SEND.
            switch = "MAZA_MCP_ALLOW_SEND" if self.allow_send else "MAZA_MCP_ALLOW_BROADCAST"
            if self.max_send_usd or self.max_daily_usd:
                # the same two rules, in the unit a person thinks in (converted by limits.py)
                if not self.max_send_usd:
                    raise ConfigError("%s=1 needs MAZA_MCP_MAX_SEND_USD (a per-transaction cap in USD)" % switch)
                if not self.max_daily_usd:
                    raise ConfigError("%s=1 needs MAZA_MCP_MAX_DAILY_USD (a UTC-day cap in USD)" % switch)
                if (usd_units(self.max_daily_usd, field="MAZA_MCP_MAX_DAILY_USD")
                        < usd_units(self.max_send_usd, field="MAZA_MCP_MAX_SEND_USD")):
                    raise ConfigError("MAZA_MCP_MAX_DAILY_USD must be >= MAZA_MCP_MAX_SEND_USD")
            else:
                if not self.max_send_maza:
                    raise ConfigError("%s=1 needs MAZA_MCP_MAX_SEND_MAZA (a per-transaction cap in MAZA)" % switch)
                if not self.max_daily_maza:
                    raise ConfigError("%s=1 needs MAZA_MCP_MAX_DAILY_MAZA (a UTC-day cap in MAZA)" % switch)
                if to_sats(self.max_daily_maza, field="MAZA_MCP_MAX_DAILY_MAZA") < to_sats(self.max_send_maza, field="MAZA_MCP_MAX_SEND_MAZA"):
                    raise ConfigError("MAZA_MCP_MAX_DAILY_MAZA must be >= MAZA_MCP_MAX_SEND_MAZA")
        if self.allow_admin and self.mode in ("indexer", "demo"):
            raise ConfigError("admin tools need a daemon (rpc mode); MAZA_MCP_ALLOW_ADMIN is meaningless in %s mode" % self.mode)
        # The rule is "a daemon", not "a mode name that is not indexer or demo": in auto mode with
        # only an indexer there is no daemon, and the indexer cannot answer a node RPC either.
        if self.allow_admin and not self.rpc_url:
            raise ConfigError("admin tools need a daemon (rpc mode); MAZA_MCP_ALLOW_ADMIN=1 but no "
                              "MAZA_MCP_RPC_URL is set (mode is %s)" % self.mode)
        if self.change_address and not self.spend_from:
            raise ConfigError("MAZA_MCP_CHANGE_ADDRESS needs MAZA_MCP_SPEND_FROM")
        if self.spend_from or self.allow_to:
            from .addresses import inspect

            for address in self.spend_from:
                report = inspect(address)
                if not report["valid"]:
                    raise ConfigError("MAZA_MCP_SPEND_FROM holds an invalid address: %s" % (report["reason"],))
                if report["network"] != self.network:
                    raise ConfigError("MAZA_MCP_SPEND_FROM address %s is for the %s network, the server is on %s"
                                      % (address, report["network"], self.network))
        for address in self.allow_to:
            report = inspect(address)
            if not report["valid"]:
                raise ConfigError("MAZA_MCP_ALLOW_TO holds an invalid address: %s" % (report["reason"],))
            if report["network"] != self.network:
                raise ConfigError("MAZA_MCP_ALLOW_TO address %s is for the %s network, the server is on %s"
                                  % (address, report["network"], self.network))
        if self.change_address:
            from .addresses import inspect

            report = inspect(self.change_address)
            if not report["valid"]:
                raise ConfigError("MAZA_MCP_CHANGE_ADDRESS holds an invalid address: %s" % (report["reason"],))
            if report["network"] != self.network:
                raise ConfigError("MAZA_MCP_CHANGE_ADDRESS address %s is for the %s network, the server is on %s"
                                  % (self.change_address, report["network"], self.network))
        if self.explorer_url:
            _check_url(self.explorer_url, "MAZA_MCP_EXPLORER_URL")

    def summary(self):
        """The configuration as a host may show it: it holds no secret (no user name, password,
        cookie path or API key) and an RPC URL is shown without its credentials. get_status and
        check do not use this - they build their own answers."""
        return {
            "mode": self.mode,
            "network": self.network,
            "rpc": {
                "url": _redact_url(self.rpc_url) or None,
                "auth": "cookie" if self.rpc_cookie else ("basic" if (self.rpc_user or self.rpc_password) else "none"),
                "timeout_s": self.rpc_timeout,
            },
            "indexer": {"url": self.indexer_url or None, "timeout_s": self.indexer_timeout},
            "spend": {
                "allow_send": self.allow_send,
                "allow_broadcast": self.allow_broadcast,
                "confirm_step": self.confirm_send,
                "max_send_maza": self.max_send_maza or None,
                "max_daily_maza": self.max_daily_maza or None,
                "limits_currency": self.limits_currency,
                "max_send_usd": self.max_send_usd or None,
                "max_daily_usd": self.max_daily_usd or None,
                "spend_from": list(self.spend_from),
                "allow_to": list(self.allow_to),
                "change_address": self.change_address or None,
            },
            "admin": self.allow_admin,
            "price": {"enabled": self.price_enabled, "cmc_key": bool(self.cmc_api_key)},
            "state_dir": self.state_dir,
            "explorer_url": self.explorer_url or None,
        }


def _check_url(url, name):
    from . import http

    try:
        http.check_url(url, what=name)
    except ValueError as exc:
        raise ConfigError(str(exc))


def _redact_url(url):
    parts = url.split("://", 1)
    if len(parts) != 2:
        return ""
    rest = parts[1].split("/", 1)
    host = rest[0].rsplit("@", 1)[-1]
    return parts[0] + "://" + host + ("/" + rest[1] if len(rest) > 1 else "")


def limits_maza(config):
    """(max_send_sats, max_daily_sats) - ints, 0 when unset."""
    from .money import to_sats

    return (to_sats(config.max_send_maza, field="max_send") if config.max_send_maza else 0,
            to_sats(config.max_daily_maza, field="max_daily") if config.max_daily_maza else 0)


__all__ = ["Config", "ConfigError", "DEFAULT_RPC_PORT", "DEFAULT_STATE_DIR", "DEFAULT_EXPLORER_URL", "debug_on"]
