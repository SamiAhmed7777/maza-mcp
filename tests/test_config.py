"""Configuration rules that no other test module locks: what the command line reads first.

The expected answers follow from what config.py promises an operator: a value that is set has to
be well formed, the error names the environment variable and carries the offending text, and the
command line can then report it as a configuration error. The forms of a malformed amount are the
ones the grammar of tests/test_money.py refuses: a sign, a separator, an exponent, a ninth decimal,
an underscore. At the end, a table with one row per refusal an operator can meet at startup.
"""

import json
import os
import sys
import tempfile
import unittest

from maza_mcp.addresses import demo_address
from maza_mcp.config import Config, ConfigError, _redact_url

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from outcome_harness import value_of  # noqa: E402

WELL_FORMED = {"max_send_maza": "0.1", "max_daily_maza": "0.2"}
MALFORMED = ("abc", "-1", "1,5", "1e2", "0.123456789", "1_0")


def toy_chain(**fields):
    fields.setdefault("price_enabled", False)
    return Config(mode="demo", state_dir=tempfile.mkdtemp(prefix="maza-mcp-config-"), **fields)


def node(**fields):
    """A server that talks to a daemon by its RPC URL; credentials are not needed to validate."""
    fields.setdefault("price_enabled", False)
    return Config(mode="rpc", rpc_url="http://127.0.0.1:1",
                  state_dir=tempfile.mkdtemp(prefix="maza-mcp-config-"), **fields)


def caps(**changes):
    return dict(WELL_FORMED, **changes)


class CapSyntaxTests(unittest.TestCase):
    def test_a_malformed_cap_is_a_configuration_error_whatever_the_switches_say(self):
        for field in ("max_send_maza", "max_daily_maza"):
            for text in MALFORMED:
                for switched in (False, True):
                    for make in (toy_chain, node):
                        server = make(allow_send=switched, **caps(**{field: text}))
                        with self.assertRaises(ConfigError) as refused:
                            server.validate()
                        message = str(refused.exception)
                        self.assertTrue(message.startswith("MAZA_MCP_" + field.upper() + " must be"),
                                        (make.__name__, switched, message))
                        self.assertIn("got %r" % text, message)

    def test_well_formed_caps_pass_with_the_switches_off_and_zero_is_refused_by_name(self):
        for make in (toy_chain, node):
            make(**WELL_FORMED).validate()                                   # no exception
            make(max_send_maza=" 0.1 ", max_daily_maza="0.2").validate()     # surrounding space tolerated
        for make in (toy_chain, node):
            with self.assertRaises(ConfigError) as zero:
                make(max_send_maza="0", max_daily_maza="0.2").validate()
            self.assertEqual(str(zero.exception), "MAZA_MCP_MAX_SEND_MAZA must be greater than zero")

    def test_a_switch_still_needs_both_caps_and_the_day_still_covers_one_payment(self):
        for make, switch in ((toy_chain, {"allow_send": True}), (node, {"allow_broadcast": True})):
            with self.assertRaises(ConfigError) as missing:
                make(max_send_maza="0.1", **switch).validate()
            self.assertIn("needs MAZA_MCP_MAX_DAILY_MAZA", str(missing.exception))
            with self.assertRaises(ConfigError) as small:
                make(max_send_maza="0.2", max_daily_maza="0.1", **switch).validate()
            self.assertEqual(str(small.exception), "MAZA_MCP_MAX_DAILY_MAZA must be >= MAZA_MCP_MAX_SEND_MAZA")
            make(**WELL_FORMED, **switch).validate()                        # both caps, the day the larger: passes


NODE = {"MAZA_MCP_MODE": "rpc", "MAZA_MCP_RPC_URL": "http://127.0.0.1:1"}
READ_ONLY = {"MAZA_MCP_MODE": "indexer", "MAZA_MCP_INDEXER_URL": "https://your-indexer.example/indexer"}
BOTH_CAPS = {"MAZA_MCP_MAX_SEND_MAZA": "0.1", "MAZA_MCP_MAX_DAILY_MAZA": "0.2"}
USD_CAPS = {"MAZA_MCP_MAX_SEND_USD": "10", "MAZA_MCP_MAX_DAILY_USD": "50"}
OTHER_NETWORK = demo_address("payee", "test")

# (what the operator wrote, the environment, the text the refusal must carry in full)
EXACT = (
    ("a mode that is not one of the four", {"MAZA_MCP_MODE": "Turbo"},
     "MAZA_MCP_MODE must be auto, demo, rpc or indexer, got 'turbo'"),
    ("a network that is not one of the three", {"MAZA_MCP_NETWORK": "sigmaverse"},
     "MAZA_MCP_NETWORK must be main, test or regtest, got 'sigmaverse'"),
    ("a port that is not a number", {"MAZA_MCP_RPC_PORT": "port"},
     "MAZA_MCP_RPC_PORT must be a TCP port number, got 'port'"),
    ("a port outside the TCP range", {"MAZA_MCP_RPC_PORT": "70000"},
     "MAZA_MCP_RPC_PORT must be a TCP port number, got '70000'"),
    ("a port written with a digit character that int() cannot read", {"MAZA_MCP_RPC_PORT": "\u00b2"},
     "MAZA_MCP_RPC_PORT must be a TCP port number, got '\u00b2'"),
    ("a timeout that is not a number", {"MAZA_MCP_RPC_TIMEOUT": "soon"},
     "MAZA_MCP_RPC_TIMEOUT must be a number of seconds, got 'soon'"),
    ("a timeout below zero", {"MAZA_MCP_INDEXER_TIMEOUT": "-1"},
     "MAZA_MCP_INDEXER_TIMEOUT must be > 0.0, got '-1'"),
    ("a switch that is neither a yes nor a no", {"MAZA_MCP_ALLOW_SEND": "perhaps"},
     "MAZA_MCP_ALLOW_SEND must be 1/true/yes/on or 0/false/no/off, got 'perhaps'"),
    ("a second switch that is neither a yes nor a no", {"MAZA_MCP_ALLOW_BROADCAST": "2"},
     "MAZA_MCP_ALLOW_BROADCAST must be 1/true/yes/on or 0/false/no/off, got '2'"),
    ("rpc mode without an RPC URL", {"MAZA_MCP_MODE": "rpc"},
     "MAZA_MCP_RPC_URL is required in rpc mode (e.g. http://127.0.0.1:12832)"),
    ("indexer mode without an indexer", {"MAZA_MCP_MODE": "indexer"},
     "MAZA_MCP_INDEXER_URL is required in indexer mode"),
    ("no endpoint at all", {"MAZA_MCP_MODE": "auto"},
     "no endpoints configured: set MAZA_MCP_RPC_URL and/or MAZA_MCP_INDEXER_URL, "
     "or MAZA_MCP_MODE=demo for the simulated chain"),
    ("sending switched on while the mode is pinned to the indexer (a daemon is configured too)",
     dict(READ_ONLY, MAZA_MCP_RPC_URL="http://127.0.0.1:1", MAZA_MCP_ALLOW_SEND="1", **BOTH_CAPS),
     "the indexer is read-only; MAZA_MCP_ALLOW_SEND needs a daemon (rpc mode)"),
    ("broadcasting switched on with only an indexer",
     dict(READ_ONLY, MAZA_MCP_ALLOW_BROADCAST="1", **BOTH_CAPS),
     "the indexer is read-only; MAZA_MCP_ALLOW_BROADCAST needs a daemon (rpc mode)"),
    ("sending switched on without a daemon",
     {"MAZA_MCP_MODE": "auto", "MAZA_MCP_INDEXER_URL": "https://your-indexer.example/indexer",
      "MAZA_MCP_ALLOW_SEND": "1"},
     "MAZA_MCP_ALLOW_SEND=1 needs a daemon: set MAZA_MCP_RPC_URL"),
    ("broadcasting switched on without a daemon",
     {"MAZA_MCP_MODE": "auto", "MAZA_MCP_INDEXER_URL": "https://your-indexer.example/indexer",
      "MAZA_MCP_ALLOW_BROADCAST": "1"},
     "MAZA_MCP_ALLOW_BROADCAST=1 needs a daemon: set MAZA_MCP_RPC_URL"),
    ("sending switched on without the per-payment cap", {"MAZA_MCP_MODE": "demo", "MAZA_MCP_ALLOW_SEND": "1"},
     "MAZA_MCP_ALLOW_SEND=1 needs MAZA_MCP_MAX_SEND_MAZA (a per-transaction cap in MAZA)"),
    ("broadcasting on the toy chain without the per-payment cap",
     {"MAZA_MCP_MODE": "demo", "MAZA_MCP_ALLOW_BROADCAST": "1"},
     "MAZA_MCP_ALLOW_BROADCAST=1 needs MAZA_MCP_MAX_SEND_MAZA (a per-transaction cap in MAZA)"),
    ("sending switched on without the daily cap",
     {"MAZA_MCP_MODE": "demo", "MAZA_MCP_ALLOW_SEND": "1", "MAZA_MCP_MAX_SEND_MAZA": "0.1"},
     "MAZA_MCP_ALLOW_SEND=1 needs MAZA_MCP_MAX_DAILY_MAZA (a UTC-day cap in MAZA)"),
    ("a day smaller than one payment",
     {"MAZA_MCP_MODE": "demo", "MAZA_MCP_ALLOW_SEND": "1",
      "MAZA_MCP_MAX_SEND_MAZA": "0.2", "MAZA_MCP_MAX_DAILY_MAZA": "0.1"},
     "MAZA_MCP_MAX_DAILY_MAZA must be >= MAZA_MCP_MAX_SEND_MAZA"),
    ("a cap in exponent form, the switches off", dict(NODE, MAZA_MCP_MAX_SEND_MAZA="1e2"),
     'MAZA_MCP_MAX_SEND_MAZA must be a plain decimal with at most 8 decimal places (e.g. "12.5"), '
     "got '1e2'"),
    ("a cap of zero, the switches off", dict(NODE, MAZA_MCP_MAX_DAILY_MAZA="0"),
     "MAZA_MCP_MAX_DAILY_MAZA must be greater than zero"),
    ("a dollar cap in exponent form, the switches off", dict(NODE, MAZA_MCP_MAX_SEND_USD="1e2"),
     'MAZA_MCP_MAX_SEND_USD must be a plain decimal dollar amount, e.g. "12.5" (at most 8 decimal places, no sign, '
     "no exponent)."),
    ("the limits stated in both units", dict(NODE, MAZA_MCP_MAX_SEND_MAZA="1", **USD_CAPS),
     "State the limits in one unit: MAZA_MCP_MAX_SEND_MAZA and MAZA_MCP_MAX_DAILY_MAZA, or MAZA_MCP_MAX_SEND_USD "
     "and MAZA_MCP_MAX_DAILY_USD"),
    ("dollar limits on the test network", dict(NODE, MAZA_MCP_NETWORK="test", **USD_CAPS),
     "MAZA_MCP_MAX_SEND_USD states a limit in dollars, and the test network's coins have no market: state the limits "
     "in MAZA"),
    ("dollar limits with the price switched off", dict(NODE, MAZA_MCP_PRICE="0", **USD_CAPS),
     "A dollar limit is converted at the MAZA price: leave MAZA_MCP_PRICE on, or state the limits in MAZA"),
    ("sending switched on without the per-payment dollar cap",
     dict(NODE, MAZA_MCP_ALLOW_SEND="1", MAZA_MCP_MAX_DAILY_USD="50"),
     "MAZA_MCP_ALLOW_SEND=1 needs MAZA_MCP_MAX_SEND_USD (a per-transaction cap in USD)"),
    ("broadcasting switched on without the per-payment dollar cap",
     dict(NODE, MAZA_MCP_ALLOW_BROADCAST="1", MAZA_MCP_MAX_DAILY_USD="50"),
     "MAZA_MCP_ALLOW_BROADCAST=1 needs MAZA_MCP_MAX_SEND_USD (a per-transaction cap in USD)"),
    ("sending switched on without the daily dollar cap",
     dict(NODE, MAZA_MCP_ALLOW_SEND="1", MAZA_MCP_MAX_SEND_USD="10"),
     "MAZA_MCP_ALLOW_SEND=1 needs MAZA_MCP_MAX_DAILY_USD (a UTC-day cap in USD)"),
    ("a dollar day smaller than one payment",
     dict(NODE, MAZA_MCP_ALLOW_SEND="1", MAZA_MCP_MAX_SEND_USD="10", MAZA_MCP_MAX_DAILY_USD="5"),
     "MAZA_MCP_MAX_DAILY_USD must be >= MAZA_MCP_MAX_SEND_USD"),
    ("admin tools on the toy chain", {"MAZA_MCP_MODE": "demo", "MAZA_MCP_ALLOW_ADMIN": "1"},
     "admin tools need a daemon (rpc mode); MAZA_MCP_ALLOW_ADMIN is meaningless in demo mode"),
    ("admin tools with only an indexer", dict(READ_ONLY, MAZA_MCP_ALLOW_ADMIN="1"),
     "admin tools need a daemon (rpc mode); MAZA_MCP_ALLOW_ADMIN is meaningless in indexer mode"),
    # auto mode picks the indexer when no daemon is configured, and the indexer cannot run the admin
    # tools either: the rule is "a daemon", not "a mode name that is not indexer or demo".
    ("admin tools in auto mode with only an indexer",
     {"MAZA_MCP_MODE": "auto", "MAZA_MCP_INDEXER_URL": "https://your-indexer.example/indexer",
      "MAZA_MCP_ALLOW_ADMIN": "1"},
     "admin tools need a daemon (rpc mode); MAZA_MCP_ALLOW_ADMIN=1 but no MAZA_MCP_RPC_URL is set "
     "(mode is auto)"),
    ("a change address without a spend-from",
     dict(NODE, MAZA_MCP_CHANGE_ADDRESS=demo_address("change")),
     "MAZA_MCP_CHANGE_ADDRESS needs MAZA_MCP_SPEND_FROM"),
    ("an address of another network in the spend-from list", dict(NODE, MAZA_MCP_SPEND_FROM=OTHER_NETWORK),
     "MAZA_MCP_SPEND_FROM address %s is for the test network, the server is on main" % OTHER_NETWORK),
    ("an address of another network in the payee list", dict(NODE, MAZA_MCP_ALLOW_TO=OTHER_NETWORK),
     "MAZA_MCP_ALLOW_TO address %s is for the test network, the server is on main" % OTHER_NETWORK),
    ("an address of another network as the change address",
     dict(NODE, MAZA_MCP_SPEND_FROM=demo_address("spend"), MAZA_MCP_CHANGE_ADDRESS=OTHER_NETWORK),
     "MAZA_MCP_CHANGE_ADDRESS address %s is for the test network, the server is on main" % OTHER_NETWORK),
    ("an RPC URL of another scheme", {"MAZA_MCP_MODE": "rpc", "MAZA_MCP_RPC_URL": "ftp://127.0.0.1:1"},
     "MAZA_MCP_RPC_URL must be http(s)://host[:port]/path"),
    ("a clear-text RPC URL to another machine",
     {"MAZA_MCP_MODE": "rpc", "MAZA_MCP_RPC_URL": "http://node.example:12832"},
     "MAZA_MCP_RPC_URL is plain http to a non-loopback host; use https, or an SSH tunnel to "
     "127.0.0.1 (the RPC password would travel in the clear)"),
    ("credentials inside the RPC URL",
     {"MAZA_MCP_MODE": "rpc", "MAZA_MCP_RPC_URL": "http://name:***@127.0.0.1:1"},
     "credentials in the MAZA_MCP_RPC_URL are not allowed (use the env vars or the cookie file)"),
    ("an indexer URL of another scheme",
     {"MAZA_MCP_MODE": "indexer", "MAZA_MCP_INDEXER_URL": "ftp://indexer.example"},
     "MAZA_MCP_INDEXER_URL must be http(s)://host[:port]/path"),
    ("an explorer URL of another scheme", dict(NODE, MAZA_MCP_EXPLORER_URL="ftp://explorer.example"),
     "MAZA_MCP_EXPLORER_URL must be http(s)://host[:port]/path"),
)

# (what the operator wrote, the environment, the opening of the refusal; a reason follows it)
STARTS_WITH = (
    ("an address that is not one in the spend-from list",
     dict(NODE, MAZA_MCP_SPEND_FROM="not-an-address"),
     "MAZA_MCP_SPEND_FROM holds an invalid address: "),
    ("an address that is not one in the payee list", dict(NODE, MAZA_MCP_ALLOW_TO="not-an-address"),
     "MAZA_MCP_ALLOW_TO holds an invalid address: "),
    ("an address that is not one as the change address",
     dict(NODE, MAZA_MCP_SPEND_FROM=demo_address("spend"), MAZA_MCP_CHANGE_ADDRESS="not-an-address"),
     "MAZA_MCP_CHANGE_ADDRESS holds an invalid address: "),
)


def refusal(environment):
    """The text the configuration is refused with, read from the environment as the command line
    reads it; an empty string when it is accepted. Anything else a startup can raise is named as
    such, so a row of the table fails on its message and not on an escaping exception."""
    try:
        Config.from_env(environment).validate()
    except ConfigError as exc:
        return str(exc)
    except Exception as exc:  # a crash is not a refusal: the row's comparison says so
        return "startup raised %s: %s" % (type(exc).__name__, exc)
    return ""


SECRETS = {"MAZA_MCP_RPC_USER": "config-test-user", "MAZA_MCP_RPC_PASSWORD": "config-test-passphrase",
           "MAZA_MCP_RPC_COOKIE": "/config-test/state/.cookie", "MAZA_MCP_CMC_API_KEY": "config-test-key"}
URLS_WITHOUT_CREDENTIALS = (
    ("http://config-test-user:config-test-passphrase@127.0.0.1:12832/wallet", "http://127.0.0.1:12832/wallet"),
    ("http://config-test-user:config-test-passphrase@127.0.0.1:12832", "http://127.0.0.1:12832"),
    ("http://[::1]:12832/wallet", "http://[::1]:12832/wallet"),
    ("http://host/wa@llet", "http://host/wa@llet"),
    ("http://127.0.0.1:12832", "http://127.0.0.1:12832"),
    ("127.0.0.1:12832", ""),
)


class SummaryTests(unittest.TestCase):
    """Config.summary() is the view a host may show. Its promise is the module's ("no secrets
    out"), read as: no value that authenticates anything appears in it, whichever form the
    configuration takes. The authentication kind names what is set; where more than one form is
    set the module states no preference, so only the absence of secrets is asserted there.
    Measured before this class was written: no test ran summary()."""

    def summary(self, environment):
        config = Config.from_env(environment)
        config.validate()
        return config.summary()

    def test_the_summary_carries_no_secret_whichever_form_the_configuration_takes(self):
        forms = [["MAZA_MCP_RPC_COOKIE"], ["MAZA_MCP_RPC_USER", "MAZA_MCP_RPC_PASSWORD"],
                 ["MAZA_MCP_CMC_API_KEY"], sorted(SECRETS), []]
        for names in forms:
            with self.subTest(set=", ".join(names) or "nothing"):
                summary = self.summary(dict(NODE, **{name: SECRETS[name] for name in names}))
                text = json.dumps(summary, sort_keys=True)
                for name, value in SECRETS.items():
                    self.assertNotIn(value, text, name)
                self.assertEqual(summary["rpc"]["url"], NODE["MAZA_MCP_RPC_URL"])

    def test_the_summary_names_the_authentication_that_is_set(self):
        for names, kind in ((["MAZA_MCP_RPC_COOKIE"], "cookie"),
                            (["MAZA_MCP_RPC_USER", "MAZA_MCP_RPC_PASSWORD"], "basic"), ([], "none")):
            with self.subTest(kind=kind):
                summary = self.summary(dict(NODE, **{name: SECRETS[name] for name in names}))
                self.assertEqual(summary["rpc"]["auth"], kind)

    def test_a_url_built_with_credentials_is_shown_without_them(self):
        url, shown = URLS_WITHOUT_CREDENTIALS[0]
        summary = Config(mode="rpc", rpc_url=url).summary()
        self.assertEqual(summary["rpc"]["url"], shown)
        self.assertNotIn(SECRETS["MAZA_MCP_RPC_PASSWORD"], json.dumps(summary, sort_keys=True))

    def test_credentials_are_stripped_and_the_rest_of_the_url_is_kept(self):
        for url, shown in URLS_WITHOUT_CREDENTIALS:
            with self.subTest(url=url):
                self.assertEqual(_redact_url(url), shown)


class RefusalTableTests(unittest.TestCase):
    """One row per refusal statement of config.py, each read from the environment."""

    def test_each_refusal_carries_its_variable_and_the_offending_text(self):
        for what, environment, expected in EXACT:
            with self.subTest(what=what):
                self.assertEqual(refusal(environment), expected)

    def test_a_pair_in_dollars_is_accepted_on_main_with_the_price_on(self):
        # The other side of the seven dollar rows: the same two limits stated in dollars are a
        # configuration, with sending on or off. (Test-network coins have no market: see the rows.)
        for extra in ({}, {"MAZA_MCP_ALLOW_SEND": "1"}, {"MAZA_MCP_ALLOW_BROADCAST": "1"}):
            with self.subTest(switch=sorted(extra)):
                self.assertEqual(refusal(dict(NODE, **USD_CAPS, **extra)), "")

    def test_an_invalid_address_is_refused_with_its_reason(self):
        for what, environment, opening in STARTS_WITH:
            with self.subTest(what=what):
                message = refusal(environment)
                self.assertTrue(message.startswith(opening), message)
                self.assertGreater(len(message), len(opening))


class PortTests(unittest.TestCase):
    """MAZA_MCP_RPC_PORT is a TCP port number as an operator writes one: ASCII digits, no leading
    zero, 1..65535. The value is read from the environment as the command line reads it, so a
    refusal is the message it prints and an accepted value is the URL it builds.

    The cases are the ones the message did not mean: another script's decimal digits (U+0662 is
    "2" to isdecimal() and to int(), so the old check read it as port 2), a leading zero, and the
    sign, whitespace and underscore that int() also reads."""

    def test_a_port_in_another_scripts_digits_is_refused(self):
        for text in ("\u0662", "\u0661\u0662", "1\u0662"):
            with self.subTest(text=text):
                self.assertEqual(refusal({"MAZA_MCP_RPC_PORT": text}),
                                 "MAZA_MCP_RPC_PORT must be a TCP port number, got %r" % text)

    def test_a_port_outside_the_tcp_range_or_with_a_leading_zero_is_refused(self):
        for text in ("0", "65536", "70000", "080", "007"):
            with self.subTest(text=text):
                self.assertEqual(refusal({"MAZA_MCP_RPC_PORT": text}),
                                 "MAZA_MCP_RPC_PORT must be a TCP port number, got %r" % text)

    def test_a_port_with_a_sign_whitespace_or_an_underscore_is_refused(self):
        for text in ("+80", "-80", " 80", "80 ", "80\n", "8_0"):
            with self.subTest(text=text):
                self.assertEqual(refusal({"MAZA_MCP_RPC_PORT": text}),
                                 "MAZA_MCP_RPC_PORT must be a TCP port number, got %r" % text)

    def test_a_plain_port_number_is_accepted_and_builds_the_loopback_url(self):
        for text, number in (("1", 1), ("80", 80), ("12832", 12832), ("65535", 65535)):
            with self.subTest(text=text):
                self.assertEqual(refusal({"MAZA_MCP_RPC_PORT": text}), "")
                config = Config.from_env({"MAZA_MCP_RPC_PORT": text})
                self.assertEqual(config.rpc_url, "http://127.0.0.1:%d" % number)

    def test_a_blank_port_is_still_not_set(self):
        for text in ("", "   "):
            with self.subTest(text=text):
                self.assertEqual(Config.from_env({"MAZA_MCP_RPC_PORT": text}).rpc_url, "")


class EnvironmentWordsTests(unittest.TestCase):
    """What the environment's words and numbers are read as, switch by switch.  The words are the
    ones the refusal text itself promises: 1/true/yes/on, and 0/false/no/off."""

    SWITCHES = (("ALLOW_SEND", "allow_send", False), ("ALLOW_BROADCAST", "allow_broadcast", False),
                ("ALLOW_ADMIN", "allow_admin", False), ("CONFIRM_SEND", "confirm_send", False),
                ("PRICE", "price_enabled", True), ("AUDIT", "audit_enabled", True))

    def test_every_switch_reads_the_same_words_and_an_empty_value_is_a_no(self):
        for suffix, attribute, default in self.SWITCHES:
            name = "MAZA_MCP_" + suffix
            with self.subTest(switch=suffix, word="unset"):
                self.assertIs(getattr(Config.from_env({}), attribute), default)
            for word in ("1", "true", "yes", "on", "TRUE", " Yes "):
                with self.subTest(switch=suffix, word=word):
                    config = value_of(lambda: Config.from_env({name: word}), "the switch's word %r" % word)
                    self.assertIs(getattr(config, attribute), True)
            for word in ("0", "false", "no", "off", "OFF", "", " No "):
                with self.subTest(switch=suffix, word=word):
                    config = value_of(lambda: Config.from_env({name: word}), "the switch's word %r" % word)
                    self.assertIs(getattr(config, attribute), False)

    def test_the_two_timeouts_are_read_as_numbers_and_default_when_left_blank(self):
        seconds = Config.from_env({"MAZA_MCP_RPC_TIMEOUT": "2.5", "MAZA_MCP_INDEXER_TIMEOUT": " 3 "})
        self.assertEqual((seconds.rpc_timeout, seconds.indexer_timeout), (2.5, 3.0))
        for blank in ("", "   "):
            with self.subTest(blank=blank):
                config = Config.from_env({"MAZA_MCP_RPC_TIMEOUT": blank, "MAZA_MCP_INDEXER_TIMEOUT": blank})
                self.assertEqual((config.rpc_timeout, config.indexer_timeout), (15.0, 10.0))


if __name__ == "__main__":
    unittest.main()
