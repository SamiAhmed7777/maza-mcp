"""The command line's exits: which code `maza-mcp` leaves with, and what it says, when a
configuration is refused, a tool answers no, the self-test fails, a person interrupts it, or
something unexpected breaks.

The module's docstring states the contract: "Exit codes: 0 ok, 1 the tool answered ok=false or the
check failed, 2 bad configuration, 3 unexpected failure." The tests run main() in this process
with every MAZA_MCP_* variable cleared first and a throwaway state dir, so nothing here touches a
person's own ledger. What a command prints is compared with what the configuration, the tools and
the self-test say themselves. (tests/test_server.py already covers `check` without a
configuration and --version.)
"""

import contextlib
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import __main__ as cli  # noqa: E402
from maza_mcp import __version__  # noqa: E402
from maza_mcp import selftest, server  # noqa: E402
from maza_mcp.config import Config, ConfigError  # noqa: E402
from maza_mcp.tools import MazaTools  # noqa: E402


def environment(**fields):
    """This process's environment without any MAZA_MCP_* variable, plus `fields`."""
    kept = {key: value for key, value in os.environ.items() if not key.startswith("MAZA_MCP_")}
    kept.update(fields)
    return kept


def throwaway():
    return tempfile.mkdtemp(prefix="maza-mcp-cli-exits-")


def demo():
    return {"MAZA_MCP_MODE": "demo", "MAZA_MCP_STATE_DIR": throwaway()}


def unconfigured():
    return {"MAZA_MCP_STATE_DIR": throwaway()}


def run_cli(arguments, fields):
    """(exit code, stdout, stderr) from main() run in this process with exactly `fields` added to
    the environment."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, environment(**fields), clear=True), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(arguments))
    return code, out.getvalue(), err.getvalue()


def reported(arguments, fields):
    """run_cli for a command that is expected to report its failure in one line. A failure that
    escapes instead (debug switched on) fails the test by assertion; it must not error it."""
    try:
        return run_cli(arguments, fields)
    except RuntimeError as exc:
        raise AssertionError("the failure escaped as a traceback (MAZA_MCP_DEBUG=%r): %r"
                             % (fields.get("MAZA_MCP_DEBUG"), exc)) from exc


def refusal_text():
    """What the configuration itself says when nothing is configured (the command line repeats it)."""
    with mock.patch.dict(os.environ, environment(**unconfigured()), clear=True):
        try:
            config = Config.from_env()
            config.validate()
        except ConfigError as exc:
            return str(exc)
    return None


def configured():
    """A validated demo configuration, read from the environment the way the command line does."""
    with mock.patch.dict(os.environ, environment(**demo()), clear=True):
        config = Config.from_env()
        config.validate()
        return config


class RefusedConfigurationTests(unittest.TestCase):
    COMMANDS = (["serve"], ["check"], ["list"], ["call", "get_status"])

    def test_every_command_that_loads_a_configuration_exits_two_and_says_why(self):
        text = refusal_text()
        self.assertIsInstance(text, str)  # the premise: with nothing configured, the validator refuses
        for arguments in self.COMMANDS:
            with self.subTest(" ".join(arguments)), mock.patch.object(server, "serve_stdio") as serve:
                self.assertEqual(run_cli(arguments, unconfigured()),
                                 (2, "", "maza-mcp: configuration error: %s\n" % text))
                serve.assert_not_called()


class ServeTests(unittest.TestCase):

    def test_a_server_that_ends_because_the_client_went_away_leaves_with_zero(self):
        for ending in (BrokenPipeError(), KeyboardInterrupt()):
            with self.subTest(type(ending).__name__), \
                    mock.patch.object(server, "serve_stdio", side_effect=ending):
                self.assertEqual(run_cli(["serve"], demo()), (0, "", ""))

    def test_the_server_is_started_with_the_tools_and_logs_only_when_asked(self):
        for arguments, logged in ((["serve"], False), (["serve", "--verbose"], True), ([], False)):
            with self.subTest(arguments), mock.patch.object(server, "serve_stdio", return_value=7) as serve:
                self.assertEqual(run_cli(arguments, demo()), (7, "", ""))
                tools, keywords = serve.call_args[0][0], serve.call_args[1]
                self.assertIsInstance(tools, MazaTools)
                self.assertEqual(sorted(keywords), ["log"])
                self.assertEqual(keywords["log"] is cli._stderr, logged)


class ListTests(unittest.TestCase):

    def test_list_prints_the_tools_own_definitions_as_json(self):
        code, out, err = run_cli(["list"], demo())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), MazaTools(configured()).definitions())

    def test_list_names_prints_one_name_a_line(self):
        code, out, err = run_cli(["list", "--names"], demo())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [definition["name"] for definition in
                                            MazaTools(configured()).definitions()])


class CallTests(unittest.TestCase):

    def test_a_tool_that_answers_no_exits_one_and_still_prints_the_envelope(self):
        arguments = {"uri": "hello"}
        envelope = MazaTools(configured()).handle("parse_uri", arguments)
        self.assertEqual(envelope["ok"], False)  # the premise: this call is refused
        code, out, err = run_cli(["call", "parse_uri", "--json", json.dumps(arguments)], demo())
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(json.loads(out), envelope)


class SelfTestTests(unittest.TestCase):

    def test_a_failed_self_test_reports_each_failure_and_exits_one(self):
        failures = ["cap above the money supply: expected a refusal", "second check: raised ValueError"]
        with mock.patch.object(selftest, "run", return_value=failures) as run:
            code, out, err = run_cli(["selftest", "--verbose"], {})
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "FAIL: cap above the money supply: expected a refusal\n"
                              "FAIL: second check: raised ValueError\nmaza-mcp selftest: 2 FAILURE(S)\n")
        run.assert_called_once_with(verbose=True)

    def test_a_passing_self_test_says_so_and_exits_zero(self):
        with mock.patch.object(selftest, "run", return_value=[]) as run:
            code, out, err = run_cli(["selftest"], {})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "maza-mcp selftest: all checks passed (%s, Python %d.%d)\n"
                         % (__version__, *sys.version_info[:2]))
        run.assert_called_once_with(verbose=False)


def breaking():
    """A command that fails unexpectedly, as the patch for a test."""
    return mock.patch.object(cli, "cmd_list", side_effect=RuntimeError("boom"))


class FailureTests(unittest.TestCase):

    def test_an_unexpected_failure_is_reported_in_one_line_and_exits_three(self):
        with breaking():
            self.assertEqual(reported(["list"], demo()), (3, "", "maza-mcp: unexpected failure (RuntimeError): boom\n"))

    def test_with_debug_set_the_traceback_is_shown(self):
        with breaking():
            with self.assertRaises(RuntimeError):
                run_cli(["list"], dict(demo(), MAZA_MCP_DEBUG="1"))

    def test_only_the_true_words_turn_debug_on(self):
        # The README gives the default of this variable as 0. So 0, and every other word that is
        # not a true word, must keep the one-line report and exit code 3 instead of a traceback.
        report = (3, "", "maza-mcp: unexpected failure (RuntimeError): boom\n")
        for word in ("0", "no", "false", "off", "maybe", " "):
            with self.subTest(MAZA_MCP_DEBUG=word), breaking():
                self.assertEqual(reported(["list"], dict(demo(), MAZA_MCP_DEBUG=word)), report)
        for word in ("1", "true", "yes", "on", " TRUE "):
            with self.subTest(MAZA_MCP_DEBUG=word), breaking():
                with self.assertRaises(RuntimeError):
                    run_cli(["list"], dict(demo(), MAZA_MCP_DEBUG=word))

    def test_a_person_interrupting_the_command_leaves_with_zero(self):
        with mock.patch.object(cli, "cmd_list", side_effect=KeyboardInterrupt):
            self.assertEqual(run_cli(["list"], demo()), (0, "", ""))

    def test_a_configuration_refusal_raised_inside_a_command_exits_two(self):
        with mock.patch.object(cli, "cmd_list", side_effect=ConfigError("MAZA_MCP_ALLOW_TO names an invalid address")):
            self.assertEqual(run_cli(["list"], demo()), (2, "", "maza-mcp: configuration error: "
                                                           "MAZA_MCP_ALLOW_TO names an invalid address\n"))


class RunAsProgramTests(unittest.TestCase):
    """`python -m maza_mcp` turns main()'s code into the exit code of the process."""

    def run_module(self, arguments, fields):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, environment(**fields), clear=True), \
                mock.patch.object(sys, "argv", ["maza-mcp"] + list(arguments)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.dict(sys.modules), self.assertRaises(SystemExit) as stopped:
            # A real `python -m maza_mcp` process starts without the module already imported.
            sys.modules.pop("maza_mcp.__main__", None)
            runpy.run_module("maza_mcp.__main__", run_name="__main__")
        return stopped.exception.code, out.getvalue(), err.getvalue()

    def test_the_command_s_exit_code_becomes_the_process_s(self):
        code, out, err = self.run_module(["list", "--names"], demo())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [definition["name"] for definition in
                                            MazaTools(configured()).definitions()])
        code, out, err = self.run_module(["list"], unconfigured())
        self.assertEqual((code, out, err), (2, "", "maza-mcp: configuration error: %s\n" % refusal_text()))


if __name__ == "__main__":
    unittest.main()
