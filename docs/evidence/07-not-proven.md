# What this evidence does not prove

Stated by the author of the run, plainly:

- It proves **one** 0.1 MAZA transfer on mainnet, from this wallet to a fresh address of the **same**
  wallet, by these exact bytes. It proves nothing about a payment to anyone else.
- It proves the send path for **this amount** (0.1 MAZA, one `sendtoaddress`). It proves nothing about
  larger amounts, about the restricted-coin path (`MAZA_MCP_SPEND_FROM` -> build/sign/`sendrawtransaction`,
  which was not configured here), or about `broadcast_tx` (not enabled here).
- It proves **one** replay of one idempotency key, and **one** cap refusal for one over-cap amount. It
  does not prove behaviour under concurrent callers, under a restart mid-payment, or under a ledger that
  cannot be written.
- It does not prove a **second independent payment**. The operator authorised exactly one, and exactly
  one was made.
- It says nothing about the **hosted wallet's multi-account behaviour**. The wallet is multi-account
  (`multi_account: true`, and its account names are withheld from this bundle), and the payment used
  wallet-default coin selection with `MAZA_MCP_SPEND_FROM` unset — so the node was free to draw on any
  account's coins. What this bundle proves is that one payment of 0.1 MAZA reached a fresh address of
  this wallet; it proves nothing about how a payment is attributed across accounts.
- The payee is the operator's own address, so the transfer is only "money moved" in the sense that the
  node built, signed and broadcast a real mainnet transaction and the wallet paid its fee. Nothing was
  gained by a third party, and no counterparty confirmed receipt.
- The confirmation depth of the transaction is not part of this bundle: it was read while the
  transaction was still unconfirmed (`confirmations: null`), which is expected at that moment.
- The spend caps were a **test pair** (about 0.00024 USD), not the operator's operating pair. The
  refusal proves the cap mechanism, not the operator's live limits.
