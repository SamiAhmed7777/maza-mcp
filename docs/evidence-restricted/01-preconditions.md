# What this bundle is, and what it was run on

**What it is.** The record of the two mainnet paths that the release's earlier evidence
named as *not yet exercised against a live mainnet node*: the restricted-coin spend path
and the relay path (`broadcast_tx`). Both were exercised on the live mainnet node, by the
shipping bytes, in one session. Both moved real mainnet MAZA and both cost the operator
only the fee.

**The bytes.** The server was the shipping tree at its shipping version
(`serverInfo.version` reported `0.1.1`, and the tree's own release-version test pins that
number). The manifest in the release packet binds those bytes; this bundle does not repeat
it.

**The node.** A MazaCore 0.16.4 node on the operator's mainnet, reached over an SSH tunnel
to its loopback JSON-RPC port. The RPC credentials were read **on the node**, in-process,
and passed straight into the server process's environment: never printed, never written
to a file, never on a command line, and not in this bundle.

**The wallet.** The operator's own node wallet. Its balance before this run was
**11495.99862885 MAZA**, and after it **11495.99860882 MAZA**. The difference is **2003 satoshis** — which is
exactly the two fees below and nothing else.

**The spend.** Both transactions pay a **fresh address of the operator's own wallet**, and
both return the remainder to the operator's own wallet. So the money that moved was the
operator's own money, and what the run cost was the fee: **2003 satoshis** in total.

**The caps.** Path A ran under a per-transaction cap of 0.001 MAZA and a daily cap of
0.01 MAZA, both in MAZA, both far below the operator's own operating pair. Path B ran
under a cap of 1 MAZA per transaction because the caps on a relay are applied to the
**gross** value of the transaction's outputs, change included — that is the server's own
rule, and it is why a relay's cap looks large next to the amount that moved.

