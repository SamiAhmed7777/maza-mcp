# Afterwards — it was mined (a separate read-only check)

The recorded session above ended when the transaction was still unconfirmed. A separate **read-only**
check made afterwards, with its own short tunnel and its own process (two node requests:
`gettransaction` and `getblockchaininfo`, outside the recorded session and not in the
`05-interlock.md` table), found:

- `gettransaction` — **6 confirmations** (block hash withheld; it is not an identifier of the wallet),
  `amount 0.0` (the 0.1 MAZA left the wallet and came back to it, so the net effect on the wallet is
  zero), `fee -0.00001658` (paid, not received), and the transaction's own time equal to the send time.
- `getblockchaininfo` — height 4506066, so the transaction is in a block.

The wallet's balance at that point was still 11495.99864542 MAZA: the 0.1 MAZA is back in the same wallet
and only the 1658-satoshi fee is gone.
