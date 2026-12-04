# What was run, and on what

**The bytes.** The tree this release ships, at `maza_mcp.__version__ == "0.1.2"`. The server
reported that version in `initialize` (`serverInfo.version`) and in `get_status`
(`result.server.version`), and the tree's own `tests/test_release_version.py` pins the number to
`pyproject.toml`, so the version read here is the version in the bytes.

**The node.** A MazaCore 0.16.4 node on the operator's mainnet (`/MazaCore:0.16.4/`, protocol
70015, 8 connections), reached over an SSH tunnel to its loopback JSON-RPC port. The RPC
credentials were read on the node, in-process, and passed straight into the tap's environment:
never printed, never written to a file, never on a command line, and not in this bundle.

**The tap.** A recording proxy sat between the server and the tunnel on a loopback port of its
own. It parsed the JSON-RPC method name of every request, forwarded the reads, and refused
everything else before opening a socket to the node. Its spend allow-list was empty and its
spend budget was zero, so no spend method could pass even if one had been asked for.

**The session.** One MCP session over stdio: `initialize`, `notifications/initialized`,
`tools/list`, then `tools/call` for `get_status`, `get_wallet_info` and `get_block` at height
4506161. Nothing else was called, and nothing was signed, relayed or spent.
