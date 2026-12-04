# The candidate bytes (0.1.2), live against the mainnet node — read-only

This bundle closes the one gap the release review named in the earlier live evidence: that the
payment and the smoke run were made by the 0.1.1 bytes, not by the exact bytes of this release.

Here the CANDIDATE itself — `maza_mcp.__version__ == "0.1.2"`, the tree in this release — starts,
speaks MCP, reads the real mainnet chain and the real wallet, and spends nothing. It is a
READ-ONLY run: the server was started with no spend surface at all, and a recording tap between
the server and the node refused every spend method before the socket was opened.

| | |
|---|---|
| the bytes | this release's tree, version **0.1.2** |
| the node | MazaCore **0.16.4** (`/MazaCore:0.16.4/`), mainnet, reached over an SSH tunnel to its loopback RPC port |
| chain height read | **4507521**, `ibd: false` |
| the wallet read | **11495.99860882 MAZA** confirmed, **18** transactions, **28** funded addresses |
| node calls made | **13**, every one a read: getblock, getblockchaininfo, getblockhash, getmempoolinfo, getnetworkinfo, getwalletinfo, listaccounts, listaddressgroupings, uptime |
| spend calls made | **0** — the tap allows none, and the server had no spend tool enabled |

The session is `02-transcript.md`, request by request; the tap's per-method record is
`03-interlock.md`; `04-not-proven.md` says exactly what this does not prove.

Identifiers are redacted to sha256 commitments, as everywhere else in this release: the preimages
are held privately by the operator because they would disclose his wallet.
