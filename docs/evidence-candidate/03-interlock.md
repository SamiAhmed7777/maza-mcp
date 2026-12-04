# What reached the node, per call

Every request the tap received is one line below: sequence, clock, method, decision, upstream HTTP
status, JSON-RPC error code, request size, and whether params were present. The body — which
carries addresses — is never written, and neither is any response body.

```
tap up: listen=12843 upstream=http://127.0.0.1:12841 spend_methods=(none) max_spend=0
seq=1 ts=2026-12-04T20:14:39Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=2 ts=2026-12-04T20:14:39Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=3 ts=2026-12-04T20:14:40Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=4 ts=2026-12-04T20:14:41Z method=getblockchaininfo decision=forward status=200 rpc_error= bytes=72 params=False
seq=5 ts=2026-12-04T20:14:41Z method=getnetworkinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=6 ts=2026-12-04T20:14:42Z method=getmempoolinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=7 ts=2026-12-04T20:14:42Z method=uptime decision=forward status=200 rpc_error= bytes=61 params=False
seq=8 ts=2026-12-04T20:14:42Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=9 ts=2026-12-04T20:14:43Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=10 ts=2026-12-04T20:14:43Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=11 ts=2026-12-04T20:14:44Z method=getblockhash decision=forward status=200 rpc_error= bytes=74 params=True
seq=12 ts=2026-12-04T20:14:45Z method=getblock decision=forward status=200 rpc_error= bytes=132 params=True
```

**13 requests, 9 distinct methods, all of them reads:** getblock, getblockchaininfo, getblockhash, getmempoolinfo, getnetworkinfo, getwalletinfo, listaccounts, listaddressgroupings, uptime.

**Spend methods: zero.** `sendtoaddress`, `sendrawtransaction`, `createrawtransaction` and
`signrawtransaction` do not appear, because the tap's spend allow-list was empty (`max_spend=0`)
and the server had no spend tool enabled — `get_status` reports `send_enabled: false`,
`broadcast_enabled: false`, and the tool list carries no `send`, `preview_send` or `broadcast_tx`.
