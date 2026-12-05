# The outcome, in numbers

| | path A | path B |
|---|---|---|
| amount moved | 0.0001 MAZA (10,000 sats) | 0.0001 MAZA (10,000 sats) |
| fee | **1,002 sats** | **1,002 sats** |
| change returned to the wallet | 9,940,020 sats | 4,579,925,130 sats |
| inputs / outputs | 1 / 2 | 1 / 2 |
| transaction | `sha256 8320e93b4bddad8e89afd1362586037f456c91c348fca284a7101810926c367a` | `sha256 f3bb36828c410f9824c2f56dd69666c193f890fca13d516f520287b0289f9015` |
| replayed without a second payment | yes, same transaction | n/a (a relay is one-shot) |

Path B's own run: the wallet moved **11495.99853214 → 11495.99852212 MAZA** and
**25 → 26** transactions, a difference of **1002 satoshis**
— the fee, and nothing else. Its first offer, paying an address deliberately off the allow-list,
was refused with `broadcast_payee_not_allowed` before the node was asked.
