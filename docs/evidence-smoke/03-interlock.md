# The interlock: every JSON-RPC method that reached the node

Every request the server sent travelled through a loopback record-and-forward tap. The tap logged the
**method name** (never the body, never an address) and the HTTP status, and it is also the interlock: it
forwarded only methods on this allow-list —

```
decoderawtransaction
estimatesmartfee
getaddressesbyaccount
getbalance
getbestblockhash
getblock
getblockchaininfo
getblockcount
getblockhash
getdifficulty
getinfo
getmempoolinfo
getnetworkhashps
getnetworkinfo
getrawtransaction
getreceivedbyaddress
gettransaction
gettxout
getwalletinfo
listaccounts
listaddressgroupings
listtransactions
listunspent
uptime
validateaddress
```

— and refused everything else before the socket, answering a JSON-RPC `-32601` error and recording
`blocked_by_interlock`. So a build, a sign, a relay or a wallet unlock could not reach the node on this
run even if the server had tried. (None did: the blocked count is zero.)

**14 requests, 13 HTTP 200, 1 HTTP 500.** The one 500 is a JSON-RPC `-5` ("No such mempool or
blockchain transaction") from `getrawtransaction` on a previous output this node cannot resolve without
a transaction index; the tool treats that as "input unresolved" and says so. It is a read.

| seq | time (UTC) | method | http | rpc_error |
|---|---|---|---|---|
| 1 | 2026-12-03T21:33:58Z | `getwalletinfo` | 200 | - |
| 2 | 2026-12-03T21:33:58Z | `listaccounts` | 200 | - |
| 3 | 2026-12-03T21:33:59Z | `listaddressgroupings` | 200 | - |
| 4 | 2026-12-03T21:34:00Z | `getblockchaininfo` | 200 | - |
| 5 | 2026-12-03T21:34:00Z | `getnetworkinfo` | 200 | - |
| 6 | 2026-12-03T21:34:01Z | `getmempoolinfo` | 200 | - |
| 7 | 2026-12-03T21:34:02Z | `uptime` | 200 | - |
| 8 | 2026-12-03T21:34:03Z | `getwalletinfo` | 200 | - |
| 9 | 2026-12-03T21:34:04Z | `listaccounts` | 200 | - |
| 10 | 2026-12-03T21:34:05Z | `listaddressgroupings` | 200 | - |
| 11 | 2026-12-03T21:34:05Z | `getrawtransaction` | 200 | - |
| 12 | 2026-12-03T21:34:07Z | `getrawtransaction` | 500 | -5 |
| 13 | 2026-12-03T21:34:07Z | `getrawtransaction` | 200 | - |
| 14 | 2026-12-03T21:34:08Z | `getblock` | 200 | - |

## Totals

| method | calls |
|---|---|
| `getblock` | 1 |
| `getblockchaininfo` | 1 |
| `getmempoolinfo` | 1 |
| `getnetworkinfo` | 1 |
| `getrawtransaction` | 3 |
| `getwalletinfo` | 2 |
| `listaccounts` | 2 |
| `listaddressgroupings` | 2 |
| `uptime` | 1 |

## The zero statement

| method | calls on this run |
|---|---|
| `sendtoaddress` | **0** |
| `createrawtransaction` | **0** |
| `signrawtransaction` | **0** |
| `sendrawtransaction` | **0** |
| `walletpassphrase` / `walletlock` | **0** |
| `move` / `settxfee` / `sendfrom` / `sendmany` | **0** |
| methods refused by the interlock | **0** (nothing tried) |

No broadcast of any kind happened. The transaction named in this bundle was broadcast earlier, under the
operator's authorised payment; this run read it back and nothing else. The payment itself is recorded
in `docs/evidence-live/`.
