# The outcome, in numbers

| | before | after |
|---|---|---|
| the wallet's balance | **11495.99862885 MAZA** | **11495.99860882 MAZA** |

**The difference: 2003 satoshis** — and that is the two fees and nothing else:
999 sats for path A's restricted send, 1,004 sats for path B's relay.

| path | amount moved | fee | change returned | inputs | outputs | mined |
|---|---|---|---|---|---|---|
| A -- restricted spend | 10,000 sats | 999 sats | 9,985,686 sats | 1 | 2 | yes, 1 confirmation at the first read |
| B -- relay | 10,000 sats | 1,004 sats | 9,988,996 sats | 1 | 2 | yes, 1 confirmation at the first read |

**Both payees are fresh addresses of the operator's own wallet**, and both received
0.0001 MAZA. **Both change outputs went back to the operator's own wallet.** So the run
moved the operator's own money to the operator's own addresses, and the entire cost was
**2003 satoshis** — about 0.00000002 MAZA.

The wallet's transaction count went from **16 to 18**: one transaction per path, and
nothing else.
