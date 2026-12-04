# The payment, the replay and the cap refusal

All figures are the server's own answers (the MCP responses in `04-transcript.md`) and the node's own
answers, read after the fact.

## The spend caps — the package's own tool, a USD pair

`set_spend_limits` was called with

```
max_send_usd  = 0.00015911
max_daily_usd = 0.00015911
```

which the tool converted, at the price it held at that moment (**0.00159106 USD per MAZA**, source
`freixlite`, age 5s, fresh), to

```
max_send_maza  = 0.10000251   (10000251 sats)
max_daily_maza = 0.10000251   (10000251 sats)
```

**Why this pair.** It is the dollar value of 0.1 MAZA at the observed price, rounded up at 1e-8 USD, so
it admits one 0.1 MAZA payment (10000000 sats) and leaves at most a few hundred satoshis of the day's
allowance — far below a second 0.1 MAZA payment, which the day cap refuses. 0.5 MAZA (50000000 sats)
is above the per-payment cap, and that is the refusal probed below. The operator's own operating pair
($100 per payment / $500 per day) is for his live use and was deliberately not used here: this is a
test pair of about 0.00016 USD.

The pair in force was confirmed by `get_status` before the preview (`limits_error: null`,
`limits_source: stored`), and the run's guard refused to continue unless the pair admitted at least
0.1 MAZA and less than 0.2 MAZA.

## The payee — a fresh address of the SAME wallet

`getnewaddress` on the node's own wallet, then four checks on the node's own answers:

| check | answer |
|---|---|
| `validateaddress.isvalid` / `.ismine` / `.iswatchonly` | true / **true** / **false** |
| present in `getaddressesbyaccount ""` (the wallet's own address list) | **true** |
| `getreceivedbyaddress <payee> 0` before the payment | **0.0** (never used) |
| after the payment: the payee's balance in `listaddressgroupings` | **0.1**, the 10000000-sat output |

`payee sha256 ffdbf1dc1206045c3005a6f76c99f369e07782d2fe6e42d2a2936528094ead22` (preimage held privately by the operator).

## 1. Preview — 0.1 MAZA, key `r10-live-pay-0001`

- `allowed: true`, `blocking: []`, `confirm_required: true`
- `amount_sats: 10000000`; `estimate.fee_sats: 1657` (`estimate`, 4433 sat/kB, 6 blocks)
- `needed_sats: 10001657`; `spendable_sats: 1149599864542`; `coin_scope: wallet`
- a `preview_token` was issued: `preview_token sha256 dbec80dab611358c6aaf190a577350b0ed891ada8840299505afbb21e97aaf1d`

## 2. Send — same key, same amount, token

- outcome **sent**: `replayed: false`, `source: "mazad"`, `coin_scope: "wallet-default"`,
  `simulated: false`
- `txid sha256 4dc69f8186dac97dabf267cddaba567195433e8a2cd91d9f9c691dc30b63c5be` (preimage held privately by the operator)
- `amount_sats: 10000000` = 0.1 MAZA; `fee_sats: 1657`
- ledger after: `spent_today_maza 0.10000000`, `txs_today 1`, `remaining_today_maza 0.00000251`

**The balance.**

| | sats | MAZA |
|---|---|---|
| before (`get_wallet_info.balance_sats`) | 1149599864542 | 11495.99864542 |
| after (`get_wallet_info.balance_sats`) | 1149599862885 | 11495.99862885 |
| **change** | **1657** | **0.00001657** |
| fee the node charged (`send` result) | 1657 | 0.00001657 |
| unconfirmed balance, before / after | 0 / 0 | 0 / 0 |

The balance fell by **exactly the fee** (1657 sats), so only the fee was lost: the 0.1 MAZA left
the wallet and arrived at the fresh address inside the same wallet.

The node's own transaction agrees (`get_transaction`): two inputs of 10000000 and 9998342 sats
(19998342 in), outputs of **10000000 sats to the payee** and 9996685 sats change to another address
of the same wallet, and `fee_sats 1657`. The change output is a different address from the payee, and
the wallet's balance fell by exactly the fee — which can only be true if the change came back to this
wallet.

The node's journal independently shows **one** `CommitTransaction` and **one** `Relaying wtx` in the
payment window, for a transaction whose sha256 is the `txid` commitment above.

A read-only check on the node after this bundle was written found the transaction **mined**
(13 confirmations at 2026-12-03T23:58Z), and the wallet's transaction count at **16** —
one more than before the payment.

## 3. The replay — the same key again, no token

`send` with `r10-live-pay-0001` again answered from the ledger: `ok: true`, `replayed: **true**`, the
same `txid sha256 4dc69f8186dac97dabf267cddaba567195433e8a2cd91d9f9c691dc30b63c5be`, note `Replayed from the ledger: nothing was sent again.`

Measured again in the post-payment control session, through the tap: the replay made **zero** node
calls (`05-interlock.md`).

## 4. The cap — a different key for a payment above the cap

Key `r10-live-cap-0002`, amount **0.5 MAZA** (50000000 sats), against the pair in force.

In the **payment session** (token obtained from a preview under a temporarily raised pair, then the
test pair restored and confirmed by `get_status`): refused

```
code:    cap_exceeded
message: This payment is above the per-transaction cap on this server. This server's limit is 0.00015911 USD (0.10000251 MAZA at 0.00159106 USD per MAZA).
details: amount_maza 0.50000000, max_send_maza 0.10000251, limits_currency usd,
         max_send_usd 0.00015911, max_daily_usd 0.00015911, at_price_usd 0.00159106
```

In the **control session**, the same token was carried first: it had been consumed by the payment
session's refused send, so that attempt was refused `preview_mismatch` — a token that no longer
belongs to a preview. A fresh preview was taken (pair raised, then restored and confirmed again), and
the attempt was refused

```
code:    cap_exceeded
message: This payment is above the per-transaction cap on this server. This server's limit is 0.00015911 USD (0.09994095 MAZA at 0.00159204 USD per MAZA).
details: amount_maza 0.50000000, max_send_maza 0.09994095, limits_currency usd,
         max_send_usd 0.00015911, max_daily_usd 0.00015911, at_price_usd 0.00159204
```

Both refusals are the cap's own: the amount (50000000 sats) is above the per-payment cap in force at
that moment, and the figure each refusal names is the cap converted at the price held then.

The node received **zero** RPC requests for that step (measured on the tap), and the tap's own spend
counter was set to **zero** for the control session, so a relay was impossible by construction: no
build, no sign, no relay.

**How the token for that over-cap call was obtained (stated plainly).** A server with confirmation on
issues a preview token only for a payment it would allow, so the over-cap payment could not be
previewed under the test pair. The sequence was: raise the pair temporarily to 0.02 / 0.02 USD,
preview the 0.5 MAZA payment, **restore the test pair**, confirm from `get_status` that the pair in
force was the test pair again (`max_send_usd 0.00015911`), then send the 0.5 MAZA payment — refused with
`cap_exceeded` on the restored pair. **No payment was attempted under the raised pair** in either
session, and in the control session the tap could not have relayed one.

## 5. The ledger after everything

```
days: 2026-12-03  sent_sats 10000000  txs 1
idempotency: r10-live-pay-0001 -> result "sent", amount_sats 10000000
```

One entry, one transaction, one day total. No second payment exists in the ledger or in the wallet.
