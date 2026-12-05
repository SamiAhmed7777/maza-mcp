# What this bundle does NOT prove

It proves, and only proves, that the 0.1.2 bytes start, speak MCP, read the real mainnet chain and
the real wallet, and make no spend call.

It does **not** prove:

1. **A payment made in THIS run.** Nothing was spent here. The 0.1.2 bytes later made one real
   fee-only payment of their own — 0.1 MAZA, fee 1,660 sats — recorded in
   `docs/evidence-live-012/`; this bundle is only the read-only half of the picture.
2. **The spend path, at all, in this run.** No spend tool was enabled and the tap would have
   refused one. The spend path's live record is `docs/evidence-live/` and
   `docs/evidence-restricted/`.
3. **A fresh state directory.** The run used a scratch state directory, so the ledger and audit
   log were exercised as "no previous state", not as a long-running deployment.
4. **Concurrency, the day cap, or a second payee.** One session, one caller, no money.
