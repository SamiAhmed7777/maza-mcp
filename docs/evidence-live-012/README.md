# The payment made by the 0.1.2 bytes — one 0.1 MAZA same-wallet transfer

This bundle closes the last gap the release review named: that every payment on record had been
made by the 0.1.1 bytes. Here the **0.1.2 bytes themselves** — the tree this release ships — make
one real mainnet payment, replay it, and refuse an over-cap amount.

| | |
|---|---|
| the bytes | this release's tree, `serverInfo.version` **0.1.2** |
| the payment | **0.1 MAZA** to a **fresh address of the operator's own wallet** |
| what it cost | the fee only: **1660 satoshis** |
| the wallet | **11495.99860882 MAZA** before, **11495.99859222 MAZA** after |
| the wallet's transaction count | **18 → 19** — one transaction, and nothing else |
| mined | **yes**, one confirmation when read back |
| the replay | the same idempotency key returned the same transaction and **spent nothing** |
| the over-cap probe | **0.5 MAZA refused at the preview** with the cap's own `cap_exceeded` |
| node calls | **24**, of which **exactly one** was a spend (`sendtoaddress`, seq 15) |

The caps in force were stated in coins for this run — 0.10000251 MAZA per payment and per day —
which admits the 0.1 MAZA payment and refuses the 0.5 MAZA probe. The dollar-denominated pair, and
its conversion at a live price, are exercised in `docs/evidence-live/`.

`02-transcript.md` is the session, request by request; `03-interlock.md` is the tap's per-method
record; `04-outcome.md` is the arithmetic; `05-not-proven.md` says what this does not prove.
Identifiers are sha256 commitments, as everywhere else in this release.
