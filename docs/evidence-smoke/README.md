# Live read-only smoke test of the maza-mcp 0.1.1 release bytes

This bundle records a LIVE run of the FINAL 0.1.1 bytes of `maza-mcp` against the real MAZA mainnet:
the tree was started from `<tree>` in `rpc` mode, spoke MCP over stdio, and read the live chain
through a loopback tap that refuses every JSON-RPC method that is not a read. **Nothing was spent and
nothing was relayed on this run.** This run only READS a transaction back; the payment itself is
evidenced separately, in `docs/evidence-live/`, which records one authorised 0.1 MAZA payment made by
these same bytes with the caps in force.

It answers one blocking finding and one polish note from the release review: the earlier live evidence
named the 0.1.0 predecessor bytes rather than the bytes that ship. This run is on the bytes that became
0.1.1 — the version that made the payment — and shows they start, speak the protocol, read the real
chain and report their own version as 0.1.1. (The payment on those bytes is evidenced in
`docs/evidence-live/`; this bundle is the read-only half of the picture.)

## The binding: the same production package moved the money

The payment recorded in `docs/evidence-live/` was made by these same 0.1.1 bytes. The server that ran
it reported `{"name": "maza-mcp", "version": "0.1.1", ...}` at `initialize`, and the production package
(`maza_mcp/` + `tests/`) was measured at 94 files, digest
`8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a`, immediately before the spend — the
same 94 files and the same digest that the 0.1.1 release shipped. The 0.1.2 release ships a different
production-package digest (`834d53ee…`) because its version constant is 0.1.2; that constant is the
only difference. The send path, the caps, the ledger, the allowlist and the price rules are therefore
the identical bytes that moved real money.

Commit `ff35c79` is the last commit on the branch and it is the 0.1.0 predecessor: the 0.1.1 work was
uncommitted in the working tree when the money moved and when this bundle was produced. A diff against
that commit is not a diff against the payment tree, and this bundle does not use it as one. The binding
that holds is the production-package digest, unchanged across the payment, in
`docs/evidence-live/06-tree-identity.md`.

## The commitments

* **txid** `sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33` — the transaction the earlier, authorised payment
  broadcast. This run read it back and found it mined (118 confirmations).
* **payee** `sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099` — the address that payment paid. It is the
  same commitment the payment bundle names, so the transaction read here is provably the one that was paid.
* **change address** `sha256 b641dcec7f537f5af069ea6af06d7173515278274fa4b920bd2adacfb3220c8c` — the payment's change output, back to
  the payer's own wallet.
* **input address** `sha256 a18e82ab4859f4cb429b4198971be848e02dc0dc55ca93442af574533b7ade6b` — an address whose coin the
  payment spent.

The preimages (the real address and txid) are held privately by the operator and are not in this bundle.
Nothing here names a host, a port, a credential or a filesystem path.

## The figures

| fact | value |
|---|---|
| server reported version | **0.1.1** (`serverInfo.version`, `--version`, `get_status`) |
| tools listed in this configuration | **17** |
| chain | `main`, height **4506178** at 2026-12-03T21:34:08Z |
| node | `/MazaCore:0.16.4/`, `ibd=false` |
| balance read (operator's wallet) | `11495.99864542` MAZA |
| the paid transaction | **118 confirmations**, block height 4506061 |
| JSON-RPC requests that reached the node | **14** (all reads) |
| spend / build / sign / relay calls | **0** |
| the package's offline suite, on these bytes | **1126 tests, `OK (skipped=4)`** — the count at the moment this bundle was made. The tree this release publishes has **1129** — three more: `tests/test_sdist_completeness.py` (3 tests), added after this bundle, which pins that the source distribution carries every file. The suite-transcript in the release packet states the current count for the current bytes. |

The 4 skips are the opt-in live tests (they need a daemon or indexer named in the environment); every
other test ran. The suite was run from this tree with `PYTHONPATH=<tree>:<tree>/tests`,
`PYTHONDONTWRITEBYTECODE=1`, `python3 -B -m unittest discover -s tests -p 'test_*.py'`.

| file | holds |
|---|---|
| `01-live-readonly.md` | the tunnel, the environment, the read calls and their responses |
| `02-version.md` | the version proof: serverInfo, `--version`, self-test, SDK example, the production-package binding |
| `03-interlock.md` | every JSON-RPC method that reached the node and how many times |
| `04-not-proven.md` | what this bundle does NOT prove |
| `manifest.txt` | every file above, its sha256 and size, and the bundle's own digest |
| `SHA256SUMS` | `sha256sum -c SHA256SUMS` passes for every file |

## Verifying it

```sh
sha256sum -c SHA256SUMS
```

`manifest.txt` states the bundle's own digest: the sha256 of its sorted `"<sha256>  <relpath>"` rows
over every bundle file except `manifest.txt` and `SHA256SUMS` (the same rule the tree manifest uses),
so a reader can recompute it from the files alone.
