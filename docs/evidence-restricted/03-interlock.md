# What reached the node, method by method

A **tap** sat between the server and the tunnel, on a loopback port of its own. It parsed the method name of every
JSON-RPC request, forwarded the reads, and refused anything that was not on its list
**before opening a socket**. One line was written per request: sequence, clock, method,
decision, upstream status, JSON-RPC error code, request size, whether params were
present. No request body, no response body, no address and no transaction id was ever
written down — the log is the whole record and it is safe to ship.

**The tap's own limits for this run.** The spend methods `sendtoaddress` and
`sendrawtransaction` were allowed through **twice** — once for path A and once for path
B — and the tap's counter refused every request past that. The build methods
`createrawtransaction` and `signrawtransaction` were forwarded and recorded, and did
**not** count against that limit, because they put nothing on the wire.

**The counts, from the tap's own log:**

| method | forwarded | refused | what it means |
|---|---|---|---|
| `sendrawtransaction` | **2** | 0 | path A's restricted send, and path B's relay |
| `sendtoaddress` | **0** | 0 | the wallet's own send path was never used |
| `createrawtransaction` | 2 | 0 | path A built its own transaction; path B's was built outside |
| `signrawtransaction` | 2 | 0 | path A's was signed by the node; path B's was signed outside |
| `listunspent` | 2 | 0 | once per path, each scoped to its own address list |
| `estimatesmartfee` | 2 | 0 | the node's fee estimate, once per path |
| `getwalletinfo`, `listaccounts`, `listaddressgroupings`, `getblockchaininfo`, `getnetworkinfo`, `getmempoolinfo`, `uptime` | 7 per session | 0 | the server's own startup and status reads |

**The off-list probe cost the node nothing.** The probe transaction — signed, ready to
go, its payee deliberately absent from the list — was refused by the server with
`broadcast_payee_not_allowed`, and the tap recorded **no** `sendrawtransaction` for it.
The server's refusal happened before the ledger, before the node, and before anything was
relayed.

**The replays cost the node nothing either.** Path A's idempotency key was replayed and
answered `replayed: true` from the ledger; path B's key likewise. Neither replay reached
the node: the tap shows **two** `sendrawtransaction` calls for the whole session, and
there were three sends attempted (path A, path B, and the off-list probe).

## The tap's log, in full

```
tap up: listen=<loopback> upstream=http://127.0.0.1:<loopback> spend_methods=sendrawtransaction,sendtoaddress max_spend=2
seq=1 ts=2026-12-04T06:27:40Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=2 ts=2026-12-04T06:27:41Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=3 ts=2026-12-04T06:27:41Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=4 ts=2026-12-04T06:27:42Z method=getblockchaininfo decision=forward status=200 rpc_error= bytes=72 params=False
seq=5 ts=2026-12-04T06:27:42Z method=getnetworkinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=6 ts=2026-12-04T06:27:43Z method=getmempoolinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=7 ts=2026-12-04T06:27:43Z method=uptime decision=forward status=200 rpc_error= bytes=61 params=False
seq=8 ts=2026-12-04T06:27:44Z method=listunspent decision=forward status=200 rpc_error= bytes=116 params=True
seq=9 ts=2026-12-04T06:27:44Z method=estimatesmartfee decision=forward status=200 rpc_error= bytes=72 params=True
seq=10 ts=2026-12-04T06:27:45Z method=listunspent decision=forward status=200 rpc_error= bytes=116 params=True
seq=11 ts=2026-12-04T06:27:45Z method=estimatesmartfee decision=forward status=200 rpc_error= bytes=72 params=True
seq=12 ts=2026-12-04T06:27:46Z method=createrawtransaction decision=forward-build status=200 rpc_error= bytes=266 params=True
seq=13 ts=2026-12-04T06:27:46Z method=signrawtransaction decision=forward-build status=200 rpc_error= bytes=313 params=True
seq=14 ts=2026-12-04T06:27:47Z method=createrawtransaction decision=forward-build status=200 rpc_error= bytes=266 params=True
seq=15 ts=2026-12-04T06:27:47Z method=signrawtransaction decision=forward-build status=200 rpc_error= bytes=313 params=True
seq=16 ts=2026-12-04T06:27:48Z method=sendrawtransaction decision=forward-spend status=200 rpc_error= bytes=525 params=True
seq=17 ts=2026-12-04T06:27:52Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=18 ts=2026-12-04T06:27:52Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=19 ts=2026-12-04T06:27:53Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=20 ts=2026-12-04T06:27:53Z method=getblockchaininfo decision=forward status=200 rpc_error= bytes=72 params=False
seq=21 ts=2026-12-04T06:27:54Z method=getnetworkinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=22 ts=2026-12-04T06:27:54Z method=getmempoolinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=23 ts=2026-12-04T06:27:55Z method=uptime decision=forward status=200 rpc_error= bytes=61 params=False
seq=24 ts=2026-12-04T06:27:57Z method=sendrawtransaction decision=forward-spend status=200 rpc_error= bytes=525 params=True
```
