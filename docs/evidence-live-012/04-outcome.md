# The outcome, in numbers

| | before | after |
|---|---|---|
| the wallet's balance | **11495.99860882 MAZA** | **11495.99859222 MAZA** |
| the wallet's transaction count | **18** | **19** |

**The difference is 1660 satoshis** — the fee of one transaction and nothing else.
The 0.1 MAZA went to a fresh address of the same wallet, so it did not leave the operator's
control; the transaction count moved by exactly one.

| fact | value |
|---|---|
| amount moved | 0.1 MAZA (10,000,000 sats) to a fresh address of the operator's own wallet |
| fee | 1660 sats |
| mined | yes — one confirmation when read back |
| txid | `sha256 d40b7439f3961226b03f4d62c2be81fa9cae394d46c2402d6f41d1aa39a3ec9e` |
| the replay | same idempotency key → same transaction, `replayed: true`, nothing spent |
| the over-cap probe | 0.5 MAZA → `cap_exceeded` at the preview, `within_per_tx_cap: false` |
| the server's own ledger | `txs_today: 1`, `spent_today_maza: 0.10000000`, `remaining_today_maza: 0.00000251` |
