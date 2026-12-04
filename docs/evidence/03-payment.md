# The payment, the replay and the cap refusal

All figures are the server's own answers, read from the MCP responses in `04-transcript.md`.

## The spend limits — the package's own tool, a USD pair

`set_spend_limits` was called with:

```
max_send_usd  = 0.00023651
max_daily_usd = 0.00023651
```

The tool answered with the pair converted at the price the server held at that moment
(`0.00157672` USD per MAZA, source `freixlite`, age 3s, fresh):

```
max_send_maza  = 0.15000126   (15000126 sats)
max_daily_maza = 0.15000126  (15000126 sats)
```

**Why this pair.** One 0.1 MAZA payment is 10000000 sats, which fits both caps. Two of them
(20000000 sats) do not fit the day's 15000126, so a second 0.1 MAZA payment with a different key
is refused by the day cap. Any single payment above 0.15000126 MAZA is refused by the per-payment cap
— that is the refusal probed below. The operator's own operating pair ($100 per payment / $500 per day)
is for his live use and was deliberately not used here: this is a test pair of about 0.00024 USD.

The server requires a pair at startup (`MAZA_MCP_ALLOW_SEND=1` is refused without one), so the
environment carried the same 0.00023651 pair; the pair then written by `set_spend_limits` is the one
quoted above, and `get_status` confirmed it in force (`limits_error: null`) before the preview.

## The payee — a fresh address of the SAME wallet

`getnewaddress` on the node's own wallet, then four checks on the node's own answers:

| check | answer |
|---|---|
| `validateaddress.isvalid` / `.ismine` / `.iswatchonly` | true / **true** / **false** |
| present in `getaddressesbyaccount ""` (the wallet's own address list) | **true** |
| `getreceivedbyaddress <payee> 0` before the payment | **0.00000000** (never used) |
| in `listaddressgroupings` after the payment, holding the 0.1 MAZA | **true**, 10000000 sats |

`payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099` (preimage held privately by the operator).

## 1. Preview — 0.1 MAZA, key `r9-live-pay-0001`

- `allowed: true`, `blocking: []`, `warnings: []`, `confirm_required: true`
- `amount_sats: 10000000`; `estimate.fee_sats: 1658` (`estimate`, 4435 sat/kB, 6 blocks)
- `needed_sats: 10001658`; `spendable_sats: 1149599866200`; `coin_scope: wallet`
- limits block: `within_per_tx_cap: true`, `within_daily_cap: true`, `state_file_ok: true`
- a `preview_token` was issued: `preview_token sha256 3352ed59e316fd078b7990a7987a610aae15424f218034c1905b66da6cb394a5`

## 2. Send — same key, same amount, note and token

- outcome **sent**: `replayed: false`, `source: "mazad"`, `coin_scope: "wallet-default"`, `simulated: false`
- `txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33` (preimage held privately by the operator)
- `amount_sats: 10000000` = 0.1 MAZA; `fee_sats: 1658` = 0.00001658 MAZA
- ledger after: `spent_today_maza 0.10000000`, `txs_today 1`, `remaining_today_maza 0.05000126`
  (`remaining_today_usd 0.00007883`)

**The balance.**

| | sats | MAZA |
|---|---|---|
| before (`getwalletinfo.balance`) | 1149599866200 | 11495.99866200 |
| after (`getwalletinfo.balance`) | 1149599864542 | 11495.99864542 |
| **change** | **1658** | **0.00001658** |
| fee the node charged (`send` result and the transaction) | 1658 | 0.00001658 |

The balance fell by **exactly the fee** (`1658` sats, and `unconfirmed_balance` was 0 before and
after on this daemon), so only the fee was lost: the 0.1 MAZA left the wallet and arrived at the fresh
address inside the same wallet.

The node's own transaction agrees (`get_transaction`): two inputs of 10000000 sats each
(20000000 in), outputs of **10000000 sats to the payee** and 9998342 sats change to another
address of the same wallet, and `fee_sats 1658`. The change output is a different address from the
payee, and the wallet's balance fell by exactly the fee — which can only be true if that change came back
to this wallet. The payee's balance in the wallet's own address list is 10000000 sats.

## 3. The replay — the same key again, no token

`send` with `r9-live-pay-0001` again answered from the ledger: `ok: true`, `replayed: **true**`, the same
`txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33`, note `Replayed from the ledger: nothing was sent again.` The node received
**zero** RPC requests for this call (`05-interlock.md`).

## 4. The cap — a different key for a payment above the cap

Key `r9-live-cap-0002`, amount **0.5 MAZA** (50000000 sats), against the 0.00023651 USD pair in force
(0.15000126 MAZA). Refused, before anything was built, signed or relayed:

```
code:    cap_exceeded
message: This payment is above the per-transaction cap on this server. This server's limit is 0.00023651 USD (0.15000126 MAZA at 0.00157672 USD per MAZA).
details: amount_maza 0.50000000, max_send_maza 0.15000126,
         limits_currency usd, max_send_usd 0.00023651, max_daily_usd 0.00023651,
         at_price_usd 0.00157672
```

The node received **zero** RPC requests for this step: the refusal is the policy's own, computed from
the ledger and the caps, before the backend is touched.

**How the token for that over-cap call was obtained (stated plainly).** A server with confirmation on
issues a preview token only for a payment it would allow, so the over-cap payment could not be previewed
under the test pair. The sequence was: preview and send the 0.1 MAZA payment under the test pair; then
raise the pair temporarily to 0.02 / 0.02 USD, preview the 0.5 MAZA payment (token 2, allowed under the
raised pair), **restore the test pair**, confirm from `get_status` that the pair in force was the test
pair again (`max_send_maza 0.15000126`, `max_send_usd 0.00023651`), then send the 0.5 MAZA payment with
token 2 — refused with `cap_exceeded` on the restored pair. The raised pair was in force for about
3.1 seconds (2026-12-03T19:44:37Z → 2026-12-03T19:44:41Z) and **no payment was attempted under it**.
The refusal is therefore the send path's own cap check on the pair the user set — "the caps in force NOW
apply to this payment, not those in force at the preview".
