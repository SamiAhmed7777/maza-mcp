# What reached the node, per call

Every request the tap received is one line: sequence, clock, method, decision, upstream status,
JSON-RPC error, request size, and whether params were present. Bodies are never written.

```
tap up: listen=12844 upstream=http://127.0.0.1:12841 spend_methods=sendtoaddress max_spend=1
seq=1 ts=2026-12-04T22:59:30Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=2 ts=2026-12-04T22:59:31Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=3 ts=2026-12-04T22:59:31Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=4 ts=2026-12-04T22:59:32Z method=getblockchaininfo decision=forward status=200 rpc_error= bytes=72 params=False
seq=5 ts=2026-12-04T22:59:33Z method=getnetworkinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=6 ts=2026-12-04T22:59:33Z method=getmempoolinfo decision=forward status=200 rpc_error= bytes=69 params=False
seq=7 ts=2026-12-04T22:59:34Z method=uptime decision=forward status=200 rpc_error= bytes=61 params=False
seq=8 ts=2026-12-04T22:59:34Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=9 ts=2026-12-04T22:59:35Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=10 ts=2026-12-04T22:59:35Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=11 ts=2026-12-04T22:59:36Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=12 ts=2026-12-04T22:59:36Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=13 ts=2026-12-04T22:59:37Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=14 ts=2026-12-04T22:59:37Z method=estimatesmartfee decision=forward status=200 rpc_error= bytes=72 params=True
seq=15 ts=2026-12-04T22:59:38Z method=sendtoaddress decision=forward-spend status=200 rpc_error= bytes=131 params=True
seq=16 ts=2026-12-04T22:59:38Z method=gettransaction decision=forward status=200 rpc_error= bytes=135 params=True
seq=17 ts=2026-12-04T22:59:39Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=18 ts=2026-12-04T22:59:39Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=19 ts=2026-12-04T22:59:39Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=20 ts=2026-12-04T22:59:40Z method=estimatesmartfee decision=forward status=200 rpc_error= bytes=72 params=True
seq=21 ts=2026-12-04T22:59:42Z method=getwalletinfo decision=forward status=200 rpc_error= bytes=68 params=False
seq=22 ts=2026-12-04T22:59:43Z method=listaccounts decision=forward status=200 rpc_error= bytes=67 params=False
seq=23 ts=2026-12-04T22:59:43Z method=listaddressgroupings decision=forward status=200 rpc_error= bytes=75 params=False
seq=24 ts=2026-12-04T22:59:44Z method=listtransactions decision=forward status=200 rpc_error= bytes=86 params=True
```

**24 requests. Exactly one of them was a spend:**

```
tap up: listen=12844 upstream=http://127.0.0.1:12841 spend_methods=sendtoaddress max_spend=1
```

That single `forward-spend` is the payment. Everything else is a read: `getwalletinfo`,
`listaccounts`, `listaddressgroupings`, `getblockchaininfo`, `getnetworkinfo`, `getmempoolinfo`,
`uptime`, `estimatesmartfee`, `gettransaction`, `listtransactions`.

**The replay produced no second `sendtoaddress`** — the ledger answered it — and **the 0.5 MAZA
probe never reached the node at all**: it was refused at the preview, before anything was built.
