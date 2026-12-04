# Live mainnet payment evidence — maza-mcp, one 0.1 MAZA same-wallet transfer

This bundle records ONE real mainnet payment made by `maza-mcp` on the tree whose digests
`06-tree-identity.md` states, plus the two controls that must hold around it: a replay of the same
idempotency key (answered from the ledger) and a payment above the spend cap (refused before the node
was touched). It is REDACTED: every identifier is a sha256 commitment and the preimages are held
privately by the operator, not in this bundle.

**Which bytes made this payment.** The payment was made by the tree with the full manifest
`43b8c86b80068fa8a1cf52223dc98aaa8480d29c507c0710787e97ed32d1bf7a` over 105 files and the code-only
manifest `60db26f3c71eaeafb6c8c2436b0db315bd6dcab3c5f38b6e5b37a0b962b4ec4a` over 100 files. That tree
is NOT the tree this release publishes: after the payment, the release changed the version declared in
`pyproject.toml` and `maza_mcp/__init__.py` from 0.1.0 to 0.1.1, added the test module that pins it,
reconciled the documents with the payment record, and added this evidence directory. The published
tree's own identity is carried by the release commit's message, which names the manifest digest and
the file count of the exact bytes that were published; `docs/VERIFICATION.md` states the recipe that
reproduces it. No production code path changed between the tree that made the payment and the tree
that ships: the payment exercised the same send path, the same ledger and the same caps.

| file | holds |
|---|---|
| `01-preconditions.md` | the tree's identity before the spend: both manifests, the suite, the document check |
| `02-server-run.md` | how the server was run: the tunnel, the record-and-forward tap, the environment |
| `03-payment.md` | the spend caps, the payee proof, the preview, the payment, the replay, the cap refusal |
| `03b-postcheck.md` | the separate read-only check that found the transaction mined |
| `04-transcript.md` | the MCP requests and responses, with every identifier committed |
| `05-interlock.md` | which JSON-RPC methods reached the node, and how many times each |
| `06-tree-identity.md` | the tree's identity at the moment of the payment, computed in-process |
| `07-not-proven.md` | what this evidence does NOT prove |
| `manifest.txt` | every file above, its sha256 and size, and the bundle's own digest |
| `SHA256SUMS` | `sha256sum -c SHA256SUMS` passes for every file |

## The commitments

* `payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099` — the fresh receiving address of the operator's own wallet that was paid.
* `txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33` — the transaction the node broadcast.
* `preview_token sha256 3352ed59e316fd078b7990a7987a610aae15424f218034c1905b66da6cb394a5` — the confirmation token for the payment.
* `preview_token (cap probe) sha256 148f6465634251f2325ae50aeeed39b167fdf48af18127cb434bcf1bc9391c97` — the token used for the over-cap refusal probe.
* `address sha256 <hex>` — any other address that appears in a node answer (inputs, change); each is
  committed the same way.

The preimages (the real address, the real txid, the two tokens) are held privately by the operator and
are NOT in this bundle. Nothing here names a host, a port, a credential or a filesystem path.

## Verifying it

```sh
sha256sum -c SHA256SUMS          # every file, including manifest.txt
```

`manifest.txt` states the bundle's own digest: the sha256 of its sorted `"<sha256>  <relpath>"` rows over
every bundle file except `manifest.txt` and `SHA256SUMS` (the same rule the tree manifest uses), so a
reader can recompute it from the files alone.
