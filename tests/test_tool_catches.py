"""Two escapes the dispatcher catches that no real tool produces.

Every tool turns a bad amount or a malformed URI into its own coded refusal.
Should one let a ``MoneyError`` or a ``UriError`` out all the same, the
dispatcher answers with a code instead of a stack trace. A stand-in tool,
registered for the length of one test, proves it.
"""

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from tool_harness import make_tools, verdict  # noqa: E402
from maza_mcp import registry  # noqa: E402
from maza_mcp.money import MoneyError  # noqa: E402
from maza_mcp.uri import UriError  # noqa: E402


def stand_in(name, error):
    """A tool that does nothing but let ``error`` out."""
    spec = registry.ToolSpec(name, "convert", name, "A stand-in tool, registered for one test.",
                             registry.schema({}), read_only=True, destructive=False, idempotent=True,
                             open_world=False, chain=False)

    def fn(tools, args):
        raise error

    spec.fn = fn
    return spec


class EscapedErrorTests(unittest.TestCase):
    def answer(self, name, error):
        tools = make_tools()
        with mock.patch.dict(registry.SPECS, {name: stand_in(name, error)}), \
                mock.patch.object(tools, "names", tools.names + [name]):
            out = tools.handle(name, {})
        return out, verdict(out)

    def test_a_money_error_that_escapes_a_tool_is_answered_as_an_invalid_argument(self):
        out, (ok, code, message) = self.answer("gap_money", MoneyError("amount must be greater than zero"))
        self.assertEqual((ok, code, message), (False, "invalid_argument", "amount must be greater than zero"))
        self.assertEqual(out["error"]["details"], {})
        self.assertEqual(out["tool"], "gap_money")

    def test_a_uri_error_that_escapes_a_tool_is_answered_as_an_invalid_uri(self):
        _out, (ok, code, message) = self.answer("gap_uri", UriError("maza: URI has no address"))
        self.assertEqual((ok, code, message), (False, "invalid_uri", "maza: URI has no address"))


if __name__ == "__main__":
    unittest.main()
