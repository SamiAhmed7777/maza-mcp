"""Command line for maza-mcp.

    maza-mcp                      serve MCP over stdio (what an agent host starts)
    maza-mcp serve                the same
    maza-mcp check                validate the configuration, probe the backends, print a status summary
    maza-mcp list                 print the enabled tools (JSON)
    maza-mcp call TOOL [--json '{...}'] [--arg name=value ...]
                                  one tool call from a shell or a cron job; prints the envelope
    maza-mcp limit [--state-dir DIR]
                                  show the spend limits in force for a server's state dir
    maza-mcp limit --state-dir DIR --send-usd 5 --daily-usd 20
                                  change them (or --send-maza / --daily-maza on a server stated in
                                  coins): a running server re-reads the pair at its next payment, and
                                  a pair in dollars is converted there, at the price the server holds
                                  then
    maza-mcp selftest             offline self-test of the money and safety rules (demo chain, no network)
    maza-mcp --version

Configuration is read from MAZA_MCP_* environment variables (see config.py).
Exit codes: 0 ok, 1 the tool answered ok=false or the check failed, 2 bad configuration, 3 unexpected failure.
"""

import argparse
import json
import os
import sys
import time

from . import SERVER_NAME, __version__
from .audit import AuditLog
from .config import Config, ConfigError, debug_on
from .money import from_sats_trimmed


def _stderr(line):
    sys.stderr.write(line.rstrip("\n") + "\n")
    sys.stderr.flush()


def _load_config():
    config = Config.from_env()
    config.validate()
    return config


def _tools(config, audit=None):
    from .tools import MazaTools

    return MazaTools(config, audit=audit)


def cmd_serve(args):
    from .server import serve_stdio

    try:
        config = _load_config()
    except ConfigError as exc:
        _stderr("maza-mcp: configuration error: %s" % exc)
        return 2
    log = _stderr if args.verbose else None
    try:
        return serve_stdio(_tools(config), log=log)
    except BrokenPipeError:  # the client went away
        return 0
    except KeyboardInterrupt:
        return 0


def cmd_check(args):
    try:
        config = _load_config()
        tools = _tools(config, audit=AuditLog(enabled=False))  # a check leaves no trace
    except ConfigError as exc:
        _stderr("maza-mcp: configuration error: %s" % exc)
        return 2
    envelope = tools.handle("get_status", {})
    status = envelope.get("result") or {}
    chain_error = (status.get("chain_error") or {}).get("code")
    # A spend ledger that cannot be read refuses every send, and the status says so among its
    # warnings: a server in that state is not OK to run, so the check fails with it.
    ledger = (status.get("limits") or {}).get("ledger") or {}
    ledger_error = "ledger_unreadable" if ledger.get("load_error") else "ledger_unwritable" if ledger.get("write_error") else None
    # Limits that cannot be applied (no price for a dollar pair, a limits file that cannot be
    # trusted) refuse every send just the same: the status says so in limits_error.
    limits_error = ((status.get("limits") or {}).get("limits_error") or {}).get("code")
    okay = envelope["ok"] and not chain_error and not ledger_error and not limits_error
    if args.quiet:
        print("%s mode=%s network=%s chain=%s height=%s tools=%d%s" % (
            "OK" if okay else "DEGRADED", config.mode, config.network, (status.get("chain") or {}).get("chain"),
            (status.get("chain") or {}).get("height"), sum(len(v) for v in status.get("tools", {}).values()),
            "" if okay else " error=%s" % (chain_error or ledger_error or limits_error)))
        for warning in status.get("warnings") or []:
            _stderr("warning: %s" % warning)
        return 0 if okay else 1
    print(json.dumps(envelope, indent=2))
    return 0 if okay else 1


def cmd_list(args):
    try:
        config = _load_config()
    except ConfigError as exc:
        _stderr("maza-mcp: configuration error: %s" % exc)
        return 2
    definitions = _tools(config, audit=AuditLog(enabled=False)).definitions()
    if args.names:
        for definition in definitions:
            print(definition["name"])
    else:
        print(json.dumps(definitions, indent=2))
    return 0


def _parse_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def cmd_call(args):
    try:
        config = _load_config()
    except ConfigError as exc:
        _stderr("maza-mcp: configuration error: %s" % exc)
        return 2
    arguments = {}
    if args.json:
        try:
            arguments = json.loads(args.json)
        except ValueError as exc:
            _stderr("maza-mcp: --json is not valid JSON: %s" % exc)
            return 2
        if not isinstance(arguments, dict):
            _stderr("maza-mcp: --json must be a JSON object")
            return 2
    for item in args.arg or []:
        if "=" not in item:
            _stderr("maza-mcp: --arg expects name=value, got %r" % item)
            return 2
        name, value = item.split("=", 1)
        arguments[name.strip()] = _parse_value(value)
    envelope = _tools(config).handle(args.tool, arguments)
    print(json.dumps(envelope, indent=2))
    return 0 if envelope["ok"] else 1


def cmd_selftest(args):
    from .selftest import run

    failures = run(verbose=args.verbose)
    if failures:
        for failure in failures:
            _stderr("FAIL: %s" % failure)
        _stderr("maza-mcp selftest: %d FAILURE(S)" % len(failures))
        return 1
    print("maza-mcp selftest: all checks passed (%s, Python %d.%d)" % (__version__, *sys.version_info[:2]))
    return 0


def _refuse(text):
    _stderr("maza-mcp: " + text)
    return 2


def _amount_for_prose(currency, text):
    """A stored or configured amount as a person reads it: "$5.00" or "5 MAZA"."""
    from . import limits

    units = limits.to_units(text, currency, "limit")
    if currency == "usd":
        return "$" + limits.usd_short(units)
    return "%s MAZA" % from_sats_trimmed(units)


def _show_limits(directory, path, pair, error):
    from . import limits

    if error is not None:
        _stderr("maza-mcp: the limits file in %s cannot be trusted (%s: %s) A server on this state dir refuses "
                "sends until the pair is written again: maza-mcp limit --state-dir %s --send-usd A --daily-usd B"
                % (directory, error.code, error.message, directory))
        return 1
    if pair is None:
        print("no limits file in %s: the limits are the pair the server started with (MAZA_MCP_MAX_SEND_USD and "
              "MAZA_MCP_MAX_DAILY_USD, or MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA)" % directory)
        return 0
    currency = "USD" if pair["currency"] == "usd" else "MAZA"
    print("limits in force for %s: per payment %s, per day %s (stated in %s, changed %s)" % (
        directory, _amount_for_prose(pair["currency"], pair["max_send"]),
        _amount_for_prose(pair["currency"], pair["max_daily"]), currency,
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(pair["updated"]))))
    return 0


def cmd_limit(args):
    """`maza-mcp limit`: show the pair stored for a state dir, or write one.

    Nothing here talks to a node or a price feed: stating a pair must work while
    both are down. Every rule is checked before the file is touched, so a refused
    command leaves the file exactly as it was.
    """
    from . import limits

    directory = (args.state_dir or os.environ.get("MAZA_MCP_STATE_DIR", "")).strip()
    if not directory:
        return _refuse("state the server's state dir with --state-dir DIR (or MAZA_MCP_STATE_DIR)")
    directory = directory.rstrip("/\\")
    path = os.path.join(directory, limits.LIMITS_FILENAME)
    given = {"usd": [], "maza": []}
    for currency in ("usd", "maza"):
        for name in ("send", "daily"):
            if getattr(args, "%s_%s" % (name, currency)) is not None:
                given[currency].append(name)
    pair, error = limits.read(path)
    if not given["usd"] and not given["maza"]:
        return _show_limits(directory, path, pair, error)
    if given["usd"] and given["maza"]:
        return _refuse("state the limits in one unit: --send-usd and --daily-usd, or --send-maza and --daily-maza")
    currency = "usd" if given["usd"] else "maza"
    if error is not None and len(given[currency]) < 2:
        return _refuse("the limits file in %s cannot be trusted (%s: %s), so the amount you left out is not known: "
                       "state both amounts" % (directory, error.code, error.message))
    if pair is not None and pair["currency"] != currency:
        return _refuse("the limits file in %s is stated in %s: use --send-%s and --daily-%s. A server keeps the unit "
                       "it started with; to state the limits in %s, change its configuration and remove the file"
                       % (directory, "USD" if pair["currency"] == "usd" else "MAZA", pair["currency"],
                          pair["currency"], "USD" if currency == "usd" else "MAZA"))
    # An amount that is not stated stays as it was: the stored pair, else the pair the server
    # started with (read from this shell's environment, where the launcher's usually is).
    known = pair or {"max_send": os.environ.get("MAZA_MCP_MAX_SEND_%s" % currency.upper(), "").strip(),
                     "max_daily": os.environ.get("MAZA_MCP_MAX_DAILY_%s" % currency.upper(), "").strip()}
    before, amounts = {}, {}
    for name in ("send", "daily"):
        stated = getattr(args, "%s_%s" % (name, currency))
        if stated is not None:
            before[name], amounts[name] = known["max_" + name] or None, stated.strip()
        elif known["max_" + name]:
            before[name], amounts[name] = known["max_" + name], known["max_" + name]
        else:
            return _refuse("the %s limit is not stated and no earlier %s limit is known here: state both amounts "
                           "(--send-%s and --daily-%s)" % (name, name, currency, currency))
    try:
        units = {name: limits.to_units(amounts[name], currency, "--%s-%s" % (name, currency))
                 for name in ("send", "daily")}
    except limits.LimitsError as exc:
        return _refuse(exc.message)
    if units["daily"] < units["send"]:
        return _refuse("the day's limit must be at least the payment's limit: --daily-%s (%s) is below --send-%s (%s)."
                       % (currency, amounts["daily"].strip(), currency, amounts["send"].strip()))
    try:
        written = limits.write(path, currency, amounts["send"], amounts["daily"])
    except limits.LimitsError as exc:  # every rule is checked again on the canonical text
        # the write's own message names the failing step and its cause; the path is added here,
        # where it is known, so an operator can see WHICH file could not be written
        return _refuse("%s (the limits file is %s)" % (exc.message, path))
    print("Spend limits changed: per payment %s -> %s, per day %s -> %s." % (
        "(none before)" if before["send"] is None else _amount_for_prose(currency, before["send"]),
        _amount_for_prose(currency, written["max_send"]),
        "(none before)" if before["daily"] is None else _amount_for_prose(currency, before["daily"]),
        _amount_for_prose(currency, written["max_daily"])))
    note = ("(stated in %s; a running server re-reads them at its next payment, with no restart"
            % ("USD" if currency == "usd" else "MAZA"))
    if currency == "usd":
        # The price is the server's, not this command's: a dollar pair is converted where a payment is
        # checked, and a limit the floor takes to zero there is refused there. Saying "applied" would
        # promise a pair the server may refuse, so the note says what is known here and what is not.
        note += (". This command holds no price: the server converts the pair when it next checks a payment, at "
                 "the price it holds then, and a limit that buys no satoshi at that price is refused there "
                 "(amount_below_one_satoshi) - that payment is refused, not paid under the new pair")
    print(note + ".)")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="maza-mcp", description="Maza (MAZA) for AI agents over the Model "
                                     "Context Protocol. Configuration comes from MAZA_MCP_* environment variables.")
    parser.add_argument("--version", action="version", version="%s %s" % (SERVER_NAME, __version__))
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="serve MCP over stdio (default)")
    serve.add_argument("--verbose", action="store_true", help="log each request to stderr")
    serve.set_defaults(fn=cmd_serve)
    check = sub.add_parser("check", help="validate the configuration and probe the backends")
    check.add_argument("--quiet", action="store_true", help="one line")
    check.set_defaults(fn=cmd_check)
    listing = sub.add_parser("list", help="print the enabled tools")
    listing.add_argument("--names", action="store_true", help="names only")
    listing.set_defaults(fn=cmd_list)
    call = sub.add_parser("call", help="call one tool and print the envelope")
    call.add_argument("tool")
    call.add_argument("--json", help="arguments as a JSON object")
    call.add_argument("--arg", action="append", help="name=value (JSON-typed when it parses)")
    call.set_defaults(fn=cmd_call)
    selftest = sub.add_parser("selftest", help="offline self-test of the money and safety rules")
    selftest.add_argument("--verbose", action="store_true")
    selftest.set_defaults(fn=cmd_selftest)
    limit = sub.add_parser("limit", help="show or change the spend limits in force for a server's state dir")
    limit.add_argument("--state-dir", help="the server's state dir (default: MAZA_MCP_STATE_DIR)")
    limit.add_argument("--send-usd", help="the most one payment may carry, in dollars")
    limit.add_argument("--daily-usd", help="the most one UTC day may carry, in dollars")
    limit.add_argument("--send-maza", help="the most one payment may carry, in MAZA (a server stated in coins)")
    limit.add_argument("--daily-maza", help="the most one UTC day may carry, in MAZA")
    limit.set_defaults(fn=cmd_limit, send_usd=None, daily_usd=None, send_maza=None, daily_maza=None)
    parser.set_defaults(fn=cmd_serve, verbose=False, command="serve")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except ConfigError as exc:
        _stderr("maza-mcp: configuration error: %s" % exc)
        return 2
    except KeyboardInterrupt:
        return 0
    except Exception as exc:  # the CLI never dumps a traceback on a user
        if debug_on(os.environ.get("MAZA_MCP_DEBUG")):
            raise
        _stderr("maza-mcp: unexpected failure (%s): %s" % (type(exc).__name__, exc))
        return 3


if __name__ == "__main__":
    sys.exit(main())
