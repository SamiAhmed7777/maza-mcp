# What was run, and on what

**The bytes.** The tree this release ships, `maza_mcp.__version__ == "0.1.2"` — the server reported
that version in `initialize` on both runs, and the server was started from this tree with
`PYTHONPATH` pointing at it.

**The node.** A MazaCore 0.16.4 node on the operator's mainnet, reached over an SSH tunnel to its
loopback JSON-RPC port. The RPC credentials were read on the node, in-process, and passed straight
into the server's environment: never printed, never written to a file, never on a command line.

**Path A's scope.** The server was given `MAZA_MCP_SPEND_FROM` = one address of the wallet and
`MAZA_MCP_ALLOW_TO` = one fresh address of the same wallet, with caps of 0.001 MAZA per payment and
0.01 MAZA per day. It selected the coin itself from that one address: `coin_scope` came back
`restricted to 1 address(es)`.

**Path B's cap.** A relay's cap applies to the **gross** value of the transaction's outputs, change
included, so the pair for that run was 2,000 MAZA per payment and 5,000 MAZA per day — the server's
own rule, and the reason a relay's cap looks large next to the amount that moved (0.0001 MAZA).

**Both are fee-only.** The payee is a fresh address of the operator's own wallet and the change
returns to the same wallet, so what the run cost is the fee.
