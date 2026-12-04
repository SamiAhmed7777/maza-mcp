# What this bundle does NOT prove

It proves, and only proves, that the 0.1.2 bytes start, speak MCP, read the real mainnet chain and
the real wallet, and make no spend call.

It does **not** prove:

1. **A payment made by the 0.1.2 bytes.** Nothing was spent here. The payments this release records
   were made by the 0.1.1 bytes; the only difference between those bytes and these is the version
   constant, and `git diff v0.1.1 v0.1.2 -- maza_mcp/ tests/` shows exactly that one line.
2. **The spend path, at all, in this run.** No spend tool was enabled and the tap would have
   refused one. The spend path's live record is `docs/evidence-live/` and
   `docs/evidence-restricted/`.
3. **A fresh state directory.** The run used a scratch state directory, so the ledger and audit
   log were exercised as "no previous state", not as a long-running deployment.
4. **Concurrency, the day cap, or a second payee.** One session, one caller, no money.
