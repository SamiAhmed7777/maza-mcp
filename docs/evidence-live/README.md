# Live mainnet payment evidence — one 0.1 MAZA same-wallet transfer, maza-mcp 0.1.1

This bundle records ONE real mainnet payment made by the `maza-mcp` 0.1.1 shipping bytes, the two
controls around it (a replay of the same idempotency key, and a payment above the spend cap), and the
proof that the bytes that made the payment are the bytes that ship. It is REDACTED: every identifier
is a sha256 commitment, and the preimages are held privately by the operator and are NOT in this
bundle.

## Read this first: one gap in this run, stated plainly

The payment was made through the node's loopback JSON-RPC, but **not through the recording tap**: the
server's RPC URL was set to a loopback port that an earlier session's SSH tunnel already held, so the
payment's own RPC requests went to the node over that tunnel and were not recorded method by method.
The tap was running on a different loopback port and saw none of the payment's traffic.

What is therefore measured, and what is not:

* the **payment's single relay** is corroborated by the node's own journal (exactly one
  `CommitTransaction` and one `Relaying wtx` in the payment window), by the wallet's balance falling by
  exactly the fee, and by the server's ledger (one settled entry, one transaction today);
* the **method-level record** in `05-interlock.md` is measured on the tap for the tap's own refusal
  self-test and for the **post-payment control session** (the replay and the cap refusal, re-issued
  through the tap with the spend method capped at ZERO);
* the payment session's own per-method counts do **not** exist and are not asserted anywhere here.

## The commitments

| what | commitment |
|---|---|
| payee (a fresh address of the operator's own wallet) | `payee sha256 ffdbf1dc1206045c3005a6f76c99f369e07782d2fe6e42d2a2936528094ead22` |
| the transaction the node broadcast | `txid sha256 4dc69f8186dac97dabf267cddaba567195433e8a2cd91d9f9c691dc30b63c5be` |
| the confirmation token of the payment | `preview_token sha256 dbec80dab611358c6aaf190a577350b0ed891ada8840299505afbb21e97aaf1d` |
| the confirmation token of the over-cap probe (first attempt, refused as a mismatch) | `preview_token sha256 2e5b71572920c03d23589e89fd2283bef8e0e0f60404b8c501833c414d5cac9f` |
| the confirmation token of the over-cap probe (second attempt, refused on the cap) | `preview_token sha256 72e346b61b56958ca0680b89b00517836c485b61c300f2a2cb9eb917019e96c2` |

The preimages are held privately by the operator and are not in this bundle. Nothing here names a
host, an address, a transaction id, a credential or a filesystem path.

## Files

| file | holds |
|---|---|
| `01-preconditions.md` | the tree's three manifests and its quietness, recomputed before the spend |
| `02-server-run.md` | how the server was run: the tree, the tunnel, the tap, the environment |
| `03-payment.md` | the caps, the payee proof, the preview, the payment, the balance, the replay, the cap refusal |
| `04-transcript.md` | the MCP requests and responses, every identifier committed |
| `05-interlock.md` | what the tap recorded, per step, and the gap stated above |
| `06-tree-identity.md` | the production-package manifest before and after the bundle, and the empty diff |
| `07-not-proven.md` | what this evidence does NOT prove |
| `manifest.txt` | every file above, its sha256 and size, and the bundle's own digest |
| `SHA256SUMS` | `sha256sum -c SHA256SUMS` passes for every file |

## Verifying it

```sh
sha256sum -c SHA256SUMS
```

`manifest.txt` states the bundle's own digest: the sha256 of its sorted `"<sha256>  <relpath>"` rows
over every bundle file except `manifest.txt` and `SHA256SUMS` (the same rule the tree manifest uses),
so a reader can recompute it from the files alone.
