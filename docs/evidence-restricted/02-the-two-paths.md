# The two paths, and what each one did

## PATH A -- the restricted-coin spend path

The server was configured with **one** address of the operator's wallet as the only
permitted source of coins (`MAZA_MCP_SPEND_FROM`), and with that same address as the
change address. The payee list named one address: a fresh address of the same wallet.

What the server did, in the order the interlock recorded it:

1. `listunspent` — scoped to the permitted address, not to the wallet.
2. `estimatesmartfee` — the node's own fee estimate.
3. `createrawtransaction` — it **built** the transaction.
4. `signrawtransaction` — the node signed it.
5. `sendrawtransaction` — it **broadcast** it.

So the restricted path is not the wallet's own `sendtoaddress` path wearing another name:
the server constructed and signed a raw transaction from one named address's coin and
relayed that. `sendtoaddress` was **never called** — the interlock shows zero of them.

The payment the server reported:

| what | value |
|---|---|
| the amount moved | **10,000 sats** (0.0001 MAZA) |
| the coin scope it reported | **restricted to 1 address(es)** |
| the spendable balance it reported | **9,996,685 sats** — the one permitted coin, not the wallet's 11,495.99 MAZA |
| the fee it paid | **999 sats** |
| the change it returned | **9,985,686 sats**, to the permitted address |
| the transaction | `sha256:1d1a1a1786ab18a32b655df831c0c778cf306c01d13fbb7d8eba1e5c9b2938cc` |

The transaction as the chain holds it: **one input**, two outputs — 10,000 sats to the
fresh payee and 9,985,686 sats back to the permitted address. The payee's balance after
the run was **0.0001 MAZA**, which is the amount that moved.

## PATH B -- the relay path (`broadcast_tx`)

A transaction was built and signed **by the node's wallet, outside the server** — which is
exactly what `broadcast_tx` is for (a multisig treasury, an offline signer, a batch
payout) — and the **signed bytes** were handed to the server as a hex string. The server
decoded them itself, applied its rules, and relayed them.

The server's rules, in the order it applied them:

1. **The decoded outputs were checked against the payee list, change included.** A first
   probe, with a transaction whose payee was deliberately **not** on the list, was refused
   with the code `broadcast_payee_not_allowed` — and the interlock shows the node was
   **never asked**: no `sendrawtransaction` reached it for that probe.
2. **The caps were applied to the gross value of the outputs** (9,998,996 sats), not to the
   10,000 sats that actually left the wallet.
3. Only then was the transaction relayed: `sendrawtransaction`, once.

| what | value |
|---|---|
| the amount moved | **10,000 sats** (0.0001 MAZA) |
| the gross value the caps were applied to | **9,998,996 sats** (change included) |
| the fee | **1,004 sats** |
| the change it returned | **9,988,996 sats**, to the operator's own wallet |
| the transaction | `sha256:e23b422049e104109e75b1409883702cdccbc97c16f4c7b6fa1d96c603dc4473` |

The transaction as the chain holds it: **one input**, two outputs — 10,000 sats to the
fresh payee and 9,988,996 sats back. The payee's balance after the run was **0.0001 MAZA**.

