# The two spend paths that were left, run by the 0.1.2 bytes

Earlier evidence proved the restricted-coin spend path and the relay path on the **0.1.1** bytes.
This bundle proves both on the **0.1.2** bytes — the tree this release ships — so no path this
release claims now rests on a version argument.

| path | what the server did | cost |
|---|---|---|
| **A — restricted-coin spend** | given ONE address of the wallet as its only coin source, it built the transaction itself (`listunspent` → `createrawtransaction` → `signrawtransaction` → `sendrawtransaction`) and broadcast it; `sendtoaddress` was never called; the same idempotency key then replayed to the **same** transaction | fee **1,002 sats** |
| **B — relay (`broadcast_tx`)** | a transaction signed **outside** the server was handed to it as bytes; a first one whose payee was deliberately off the allow-list was **refused** (`broadcast_payee_not_allowed`); the second was relayed | fee **1,002 sats** |

Both pay a fresh address of the operator's own wallet and return the change to the same wallet, so
the only thing that left is the fee: **2,004 satoshis** for the two.

`02-path-a.md` and `03-path-b.md` are the records; `04-outcome.md` is the arithmetic;
`05-not-proven.md` says what this does not prove. Identifiers are sha256 commitments.
