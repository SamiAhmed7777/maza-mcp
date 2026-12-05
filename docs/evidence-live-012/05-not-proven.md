# What this bundle does NOT prove

It proves that the 0.1.2 bytes make one real mainnet payment under a cap, replay it without a
second payment, and refuse an over-cap amount before anything is built.

It does **not** prove:

1. **A dollar-denominated cap on these bytes.** The caps here were stated in coins, to be
   deterministic. The dollar pair and its conversion at a live price are in `docs/evidence-live/`.
2. **The restricted-coin path or the relay path on these bytes.** Those are in
   `docs/evidence-restricted/`, made by the 0.1.1 bytes; the whole difference between those bytes
   and these is the version constant, carried in
   `docs/evidence-candidate/05-diff-from-the-payment-bytes.md`.
3. **Another payee, another amount, or concurrency.** One payee (the operator's own fresh address),
   one amount, one caller, one session.
4. **A day-cap exhaustion.** The day cap was set to admit exactly this payment; the 0.5 MAZA probe
   was refused by the per-transaction cap first.
