# What this bundle does NOT prove

It proves that the 0.1.2 bytes can spend from a restricted coin source and relay a transaction
signed elsewhere, on mainnet, for the fee only.

It does **not** prove:

1. **A dollar-denominated cap on these two paths.** The caps here were stated in coins, to be
   deterministic and to survive a moving price. The dollar pair is exercised on the send path in
   `docs/evidence-live/`.
2. **Another payee, another amount, or a set of permitted addresses.** One payee per path, one
   amount, one permitted address for path A.
3. **Concurrency or day-cap exhaustion.** One caller, one session per path.
4. **That a relay pays a stranger safely.** Both payees are the operator's own addresses; the
   payee allowlist is what bounds a real one, and its refusal is what path B's first offer shows.
