# What this bundle does NOT prove

It is a READ-ONLY check against mainnet plus a simulated-chain self-test, both on the 0.1.1 bytes that
made the payment.
It proves, and only proves, these things:

* the final bytes start from the shipping tree and speak MCP (`initialize`, `tools/list`, `tools/call`);
* they read the real mainnet chain through the node's JSON-RPC (height, sync state, wallet balance, a
  mined transaction) and report the data the node returned;
* they report their own version as 0.1.1 in `serverInfo`, in `get_status`, and in `--version`;
* the send path they carry is byte-identical to the tree that made the authorised payment: the
  production package is 94 files, digest
  `8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a`, both before that payment and
  here (`docs/evidence-live/06-tree-identity.md`).

It does **not** prove:

1. **A payment made DURING this run.** Nothing was spent or relayed on this read-only check; that is
   the point of it. A separate run, on these same bytes, did make one authorised 0.1 MAZA payment with
   the caps in force — its record is in `docs/evidence-live/`, and it is a different run with its own
   interlock and its own figures. This bundle proves the read-only check only.
2. **The restricted-coin path against mainnet, in THIS run.** `MAZA_MCP_SPEND_FROM` (coin selection
   limited to named addresses) was not exercised by this read-only check; the mainnet payment used the
   wallet-default path. It has since been exercised on the live chain by these same bytes — that run is
   a different one, with its own interlock and its own figures, and its record is in
   `docs/evidence-restricted/`. This bundle proves the read-only check only.
3. **The broadcast path against mainnet, in THIS run.** `broadcast_tx` / `sendrawtransaction` was not
   exercised by this read-only check; it was switched off here and the interlock would have refused it.
   It has since been exercised on the live chain by these same bytes, and its record is in
   `docs/evidence-restricted/`.
4. **The signing path, in THIS run.** No transaction was built or signed by this read-only check
   against mainnet; the self-test exercises build and sign on the simulated chain only. The build and
   sign of the restricted path on the live chain is in `docs/evidence-restricted/`.
5. **The refusal paths against mainnet** (over-cap refusal, payee-wall refusal, replay) — those were
   proven by the payment bundles (`docs/evidence/` and `docs/evidence-live/`), and are covered on these
   bytes by the offline suite; this read-only run did not exercise them.
6. **Anything about the ledger or the spend caps in a live process**: with sending off, no ledger
   reservation was taken and no cap was applied at admission.

The code-identity argument is the bridge between this read-only run and the payment bundle: the
production package differs from the tree that moved the money by one version string, and `02-version.md`
shows that diff. A reader who does not accept that argument should treat this bundle as a liveness and
protocol check of the final bytes against the real chain, and nothing more — the payment itself is
evidenced by `docs/evidence-live/`.
