# The version proof

Five checks say 0.1.1 on these bytes, and these are the bytes that made the payment.

## 1. `initialize` -> `serverInfo`

```json
{
  "name": "maza-mcp",
  "version": "0.1.1",
  "title": "Maza MCP"
}
```

## 2. `get_status` -> `result.server`

```json
{
  "name": "maza-mcp",
  "version": "0.1.1",
  "mode": "rpc",
  "network": "main",
  "backends": [
    "mazad"
  ],
  "capabilities": [
    "admin",
    "proof",
    "read",
    "search",
    "spend",
    "wallet"
  ],
  "state_dir": null
}
```

## 3. `maza-mcp --version`, run from the tree

```
$ cd <tree> && python3 -B -m maza_mcp --version
maza-mcp 0.1.1
exit=0
```

## 4. The package's own self-test (demo mode: simulated chain, no network, no money)

```
$ MAZA_MCP_MODE=demo python3 -B -m maza_mcp selftest
maza-mcp selftest: all checks passed (0.1.1, Python 3.14)
exit=0
```

It ends `all checks passed (0.1.1, Python 3.14)` — the version it prints is the version in the code.

## The SDK example, demo mode (no money, no network)

```
$ MAZA_MCP_EXAMPLE_FORCE_STDLIB=1 python3 -B examples/sdk_client.py
MAZA_MCP_EXAMPLE_FORCE_STDLIB is set; driving the server with the documented newline-delimited JSON-RPC
connected to maza-mcp
chain: main (simulated: True )
preview allowed: True
sent: sha256:f9ca4778877bdcea8793f75ae3bb1f616af589c440ff686406ade5e871ac5744
replay (same txid, no double spend): True
exit=0
```

Exit code **0**. It drives the server over the documented newline-delimited JSON-RPC wire shape
(`MAZA_MCP_EXAMPLE_FORCE_STDLIB=1`), runs the guarded spend flow against the SIMULATED chain —
`preview_send` -> `send` -> the same idempotency key replayed with no second payment — and prints
`replay (same txid, no double spend): True`. The transaction id it prints belongs to the in-memory demo
chain and does not exist on mainnet; it is replaced by its sha256 commitment above, under this bundle's
rule that every identifier is a commitment.

## 5. The binding: this tree is the tree that moved the money

The payment recorded in `docs/evidence-live/` was made by a server that reported itself as 0.1.1, and
the production package (`maza_mcp/` + `tests/`) was measured at 94 files, digest
`8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a`, immediately before that spend.
This tree's production package is the same 94 files with the same digest, so the send path, the caps,
the ledger, the allowlist and the price rules are the identical bytes that moved real money.

The last commit on the branch, `ff35c79`, is the 0.1.0 predecessor; the 0.1.1 work was uncommitted when
the payment was made. A diff against that commit therefore shows the version string and the two new
release tests, and it is not a diff against the payment tree — this bundle does not rest on it. The
binding that does hold is the production-package digest in `docs/evidence-live/06-tree-identity.md`,
unchanged across the payment.
