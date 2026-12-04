# What this bundle does NOT prove

Stated plainly, because the point of the bundle is that nothing here is implied.

- **One amount to one payee.** Both transactions moved 0.0001 MAZA to a fresh address of
  the operator's own wallet. That does not prove a payment of another size, to another
  payee, from another account, or with a different coin selection.
- **The restricted path was run with ONE permitted address.** It proves the path builds
  and signs from a named address and refuses the rest of the wallet. It does not prove the
  behaviour of a multi-address permitted set, of a permitted address with several coins,
  or of the coin-selection order across them.
- **The relay was run with the payee on the list.** The refusal case was proven too (the
  off-list probe), but only one shape of it: a single off-list output.
- **One fee estimate, one node version.** The fees here (999 and 1,004 sats) came from the
  node's estimate at that moment. The code's own fee arithmetic is exercised far more
  widely by the offline suite; this bundle shows what one mainnet moment looked like.
- **No concurrency, no restart, no multi-day cap.** The daily caps here were not
  exhausted. The ledger's day-boundary behaviour is covered by the offline suite, not by
  this run.
- **No second coin source, no wallet backup, no admin surface.** Those tools were not
  enabled here.
- **The hosted wallet's per-account behaviour is untouched by this bundle.** It is a
  separate feature that is not in this release.
