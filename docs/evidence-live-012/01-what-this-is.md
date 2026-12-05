# What was run, and on what

**The bytes.** The tree this release ships, at `maza_mcp.__version__ == "0.1.2"`. The server
reported that version in `initialize` (`serverInfo.version`) and in `get_status`. It is the same
tree the release packet carries, not a copy: the server was started from it with
`PYTHONPATH` pointing at it, and nothing was installed.

**The node.** A MazaCore 0.16.4 node on the operator's mainnet, reached over an SSH tunnel to its
loopback JSON-RPC port. The RPC credentials were read on the node, in-process, and passed to the
tap's environment: never printed, never written to a file, never on a command line.

**The tap.** A recording proxy sat between the server and the tunnel. It parsed the JSON-RPC
method of every request, forwarded reads, and allowed exactly ONE spend call (`max_spend=1`), so
the node could not see a second `sendtoaddress` in this run even if the server had asked for one.

**The caps.** Stated in coins, 0.10000251 MAZA per payment and per day — deliberately a hair above
0.1 MAZA so it admits the payment and refuses the 0.5 MAZA probe, with no dependence on a price
feed.

**The payee.** A fresh address from the node's own wallet (`getnewaddress`), listed as the only
permitted destination (`MAZA_MCP_ALLOW_TO`), so the payment is the operator's own money moving to
the operator's own address and the only loss is the fee.
