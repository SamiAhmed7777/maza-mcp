"""The tool registry: which tools a server exposes.

The expected sets are read from the table registry.py states in its docstring - the
category of each registered tool - not typed out again here. The categories that can
move money or reach past the node's read interface are named literally, so that a tool
cannot join them unnoticed.
"""
import tempfile
import unittest

from maza_mcp import registry
from maza_mcp.backends import ADMIN, PROOF, READ, SEARCH, SPEND, WALLET
from maza_mcp.backends.demo import DemoBackend
from maza_mcp.config import Config
from maza_mcp.registry import SPECS, definitions, enabled_names

import maza_mcp.tools  # noqa: F401 - importing the tools registers them

READ_SIDE = ("info", "convert", "verify", "read", "search", "proof")
WALLET_SIDE = READ_SIDE + ("wallet",)
NODE_WITHOUT_WALLET = (READ, SEARCH, PROOF, ADMIN)
NODE_WITH_WALLET = NODE_WITHOUT_WALLET + (WALLET, SPEND)
CAPS = {"max_send_maza": "1", "max_daily_maza": "1"}


def tools_in(*categories):
    """The names the table gives these categories, in registry order."""
    return [spec.name for spec in SPECS.values() if spec.category in categories]


def config(**overrides):
    values = dict(state_dir=tempfile.mkdtemp(prefix="maza-mcp-registry-"), price_enabled=False,
                  audit_enabled=False, mode="rpc", rpc_url="http://127.0.0.1:12832")
    values.update(overrides)
    made = Config(**values)
    made.validate()
    return made


class Node:
    """Stands in for a node backend: says what it can do."""

    simulated = False

    def __init__(self, *capabilities):
        self.caps = set(capabilities)

    def capabilities(self):
        return set(self.caps)


class Unreachable(Node):
    def capabilities(self):
        raise ConnectionError("the probe did not answer")


class TableTests(unittest.TestCase):
    def test_the_sensitive_categories_hold_the_tools_the_table_names(self):
        by_category = lambda category: [spec.name for spec in SPECS.values() if spec.category == category]  # noqa: E731
        self.assertEqual(by_category("spend"), ["preview_send", "send"])
        self.assertEqual(by_category("broadcast"), ["broadcast_tx"])
        self.assertEqual(by_category("admin"), ["node_diagnostics", "wallet_backup", "rpc_read"])
        self.assertEqual(by_category("limits"), ["set_spend_limits"])
        self.assertEqual(by_category("demo"), ["demo_mine"])
        self.assertEqual(len(SPECS), 28)
        self.assertEqual(sorted(spec.category for spec in SPECS.values()),
                         sorted(["info"] * 1 + ["convert"] * 6 + ["verify"] * 1 + ["read"] * 3 + ["search"] * 1
                                + ["proof"] * 1 + ["wallet"] * 4 + ["spend"] * 2 + ["broadcast"] * 1
                                + ["admin"] * 3 + ["demo"] * 1 + ["limits"] * 1 + ["merchant"] * 3))

    def test_only_a_send_and_a_relay_are_declared_destructive(self):
        destructive = [spec.name for spec in SPECS.values() if spec.destructive]
        self.assertEqual(destructive, ["send", "broadcast_tx"])
        writing = [spec.name for spec in SPECS.values() if not spec.read_only]
        # set_spend_limits writes the limits file and destroys nothing: not destructive, like the others here
        self.assertEqual(writing, ["set_spend_limits", "get_new_address", "send", "broadcast_tx",
                                   "wallet_backup", "demo_mine", "create_invoice"])
        self.assertFalse(SPECS["preview_send"].destructive)
        self.assertTrue(SPECS["preview_send"].read_only)
        for name in ("rpc_read", "node_diagnostics"):
            self.assertTrue(SPECS[name].read_only and not SPECS[name].destructive, name)

    def test_every_definition_refuses_an_unknown_argument_and_names_its_required_ones(self):
        for spec in SPECS.values():
            definition = spec.definition()
            self.assertEqual(sorted(definition), ["annotations", "description", "inputSchema", "name", "title"], spec.name)
            schema = definition["inputSchema"]
            self.assertEqual(schema["type"], "object", spec.name)
            self.assertIs(schema["additionalProperties"], False, spec.name)
            self.assertTrue(set(schema["required"]) <= set(schema["properties"]), spec.name)
            self.assertEqual(sorted(definition["annotations"]),
                             ["destructiveHint", "idempotentHint", "openWorldHint", "readOnlyHint"])

    def test_definitions_skip_a_name_it_does_not_know(self):
        self.assertEqual([entry["name"] for entry in definitions(["send", "no_such_tool", "get_status"])],
                         ["send", "get_status"])
        self.assertEqual(definitions([]), [])

    def test_a_second_registration_or_an_unknown_category_is_refused(self):
        before = len(SPECS)
        with self.assertRaises(ValueError) as twice:
            registry.tool("send", "spend", "title", "description", {})
        self.assertIn("registered twice", str(twice.exception))
        with self.assertRaises(ValueError) as category:
            registry.tool("brand_new", "no_such_category", "title", "description", {})
        self.assertIn("unknown tool category", str(category.exception))
        self.assertEqual(len(SPECS), before)


class NodeServerTests(unittest.TestCase):
    def test_a_node_without_a_wallet_serves_the_read_side(self):
        names = enabled_names(config(), Node(*NODE_WITHOUT_WALLET))
        self.assertEqual(names, tools_in(*READ_SIDE))
        self.assertEqual(len(names), 13)

    def test_a_wallet_adds_its_tools_and_the_send_tools_wait_for_the_switch(self):
        off = enabled_names(config(), Node(*NODE_WITH_WALLET))
        self.assertEqual(off, tools_in(*WALLET_SIDE))
        self.assertEqual(len(off), 17)
        on = enabled_names(config(allow_send=True, **CAPS), Node(*NODE_WITH_WALLET))
        self.assertEqual(on, tools_in(*WALLET_SIDE, "spend", "limits"))  # caps in force: the limits can be changed
        self.assertEqual(len(on), 20)

    def test_a_wallet_without_the_spend_capability_lists_no_send_tool(self):
        # a node whose wallet is locked or absent for spending: the switch is not enough
        names = enabled_names(config(allow_send=True, **CAPS), Node(*NODE_WITHOUT_WALLET, WALLET))
        self.assertNotIn("send", names)
        self.assertEqual(names, tools_in(*WALLET_SIDE, "limits"))  # caps are in force all the same

    def test_the_relay_and_the_admin_tools_need_their_own_switches(self):
        relay = enabled_names(config(allow_broadcast=True, **CAPS), Node(*NODE_WITH_WALLET))
        self.assertEqual(relay, tools_in(*WALLET_SIDE, "broadcast", "limits"))
        admin = enabled_names(config(allow_admin=True), Node(*NODE_WITH_WALLET))
        self.assertEqual(admin, tools_in(*WALLET_SIDE, "admin"))
        everything = enabled_names(config(allow_send=True, allow_broadcast=True, allow_admin=True, **CAPS),
                                   Node(*NODE_WITH_WALLET))
        self.assertEqual(everything, tools_in(*WALLET_SIDE, "spend", "broadcast", "admin", "limits"))
        self.assertEqual(len(everything), 24)

    def test_admin_tools_need_the_capability_as_well_as_the_switch(self):
        names = enabled_names(config(allow_admin=True), Node(READ, SEARCH, PROOF, WALLET, SPEND))
        self.assertEqual(names, tools_in(*WALLET_SIDE))


class DemoServerTests(unittest.TestCase):
    def test_the_demo_chain_lists_the_spend_tools_whatever_the_switch_and_its_helper(self):
        # its money is simulated: the rehearsal does not depend on the switch
        off = enabled_names(config(mode="demo", rpc_url=""), DemoBackend())
        self.assertEqual(off, tools_in(*WALLET_SIDE, "spend", "demo"))
        self.assertEqual(len(off), 20)
        on = enabled_names(config(mode="demo", rpc_url="", allow_send=True, **CAPS), DemoBackend())
        # with caps stated the limits tool is listed too: it is the rehearsal of a capped server
        self.assertEqual(on, tools_in(*WALLET_SIDE, "spend", "demo", "limits"))

    def test_the_relay_is_not_listed_on_the_demo_chain(self):
        names = enabled_names(config(mode="demo", rpc_url="", allow_broadcast=True, **CAPS), DemoBackend())
        self.assertNotIn("broadcast_tx", names)
        self.assertEqual(names, tools_in(*WALLET_SIDE, "spend", "demo", "limits"))


class ProbeFailureTests(unittest.TestCase):
    """The registry fails CLOSED: a capability the probe could not confirm is not exposed.

    A node that cannot be reached (or answers nonsense) has not said it can read, hold a wallet or
    spend. Listing those tools anyway would be a guess made on the operator's behalf, and a tool
    listed is a tool an agent will try. What is left is what needs no backend: the always-on tools
    and the local limits tool, which writes a file and asks no node.
    """

    ALWAYS_ON = ("info", "convert", "verify")

    def test_when_the_probe_fails_no_capability_is_guessed_and_nothing_is_raised(self):
        node = Unreachable()
        self.assertEqual(enabled_names(config(), node), tools_in(*self.ALWAYS_ON))
        indexer = config(mode="indexer", rpc_url="", indexer_url="https://idx.example/indexer")
        self.assertEqual(enabled_names(indexer, node), tools_in(*self.ALWAYS_ON))
        bare = config(mode="demo", rpc_url="")
        self.assertEqual(enabled_names(bare, node), tools_in(*self.ALWAYS_ON))

    def test_a_switched_on_send_or_admin_tool_is_not_listed_on_a_failed_probe(self):
        names = enabled_names(config(allow_send=True, allow_admin=True, **CAPS), Unreachable())
        self.assertEqual(names, tools_in(*self.ALWAYS_ON, "limits"))
        for name in ("send", "preview_send", "get_wallet_info", "list_transactions", "rpc_read",
                     "node_diagnostics", "get_block", "search"):
            self.assertNotIn(name, names, "%s was listed on a probe that could not answer" % name)

    def test_a_backend_that_answers_nonsense_is_not_trusted_either(self):
        class Nonsense(Node):
            def capabilities(self):
                return ["read", 7, None]

        names = enabled_names(config(allow_send=True, **CAPS), Nonsense())
        self.assertEqual(names, tools_in(*self.ALWAYS_ON, "limits"))
        self.assertNotIn("send", names)


if __name__ == "__main__":
    unittest.main()
