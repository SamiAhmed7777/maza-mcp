# What this evidence does NOT prove

Stated by the run's author, plainly:

1. **It does not prove the payment session's RPC method sequence.** The payment's requests did not pass
   through the tap (see `05-interlock.md`), so the method-level record for the payment is absent. The
   single relay is corroborated by the node's journal, the balance delta and the ledger — not by a tap.
2. **It proves one 0.1 MAZA same-wallet transfer, one replay and one cap refusal on these bytes.** It
   says nothing about a payment to any other payee, a payment of any other amount, or a second payment
   of any size.
3. **It does not exercise the restricted-coin path** (`MAZA_MCP_SPEND_FROM` was unset, so the payment
   took the wallet-default `sendtoaddress` path). `listunspent` / `createrawtransaction` /
   `signrawtransaction` / `sendrawtransaction` were never called.
4. **It does not exercise `broadcast_tx`** (the switch was off) or the admin tools.
5. **It does not prove anything about concurrent callers.** One client, one call at a time.
6. **It does not prove the hosted wallet's multi-account behaviour.** The payee is one address of the
   default account of one node wallet; the caps, the payee wall and the ledger are this server's, not
   the node's.
7. **It does not prove the price feed is reliable.** One price was observed and used; the caps are in
   dollars and are converted at each check, so the same dollar pair admits a different coin amount when
   the price moves. The day's remaining allowance after the payment (0.00000251 MAZA) is what refuses
   a second 0.1 MAZA payment at this price.
8. **It does not prove the transaction stays confirmed.** It was in the mempool when the session read it;
   a separate read-only check afterwards found it mined (13 confirmations at 2026-12-03T23:58Z),
   which is reported here but is not part of the recorded session.
