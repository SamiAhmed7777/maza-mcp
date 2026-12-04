# What reached the node, per call — and the gap in this run

## The tap, and what it enforces

Every request the tap receives is parsed for its JSON-RPC method name. A method on the read
allow-list (27 methods: chain, wallet, address, fee and transaction reads) is forwarded; the one
spend method (`sendtoaddress`) is forwarded only while its counter is below the tap's limit; anything
else is **refused before the socket is opened**, with a JSON-RPC `-32601` error. One line is written
per request: sequence, clock, method name, decision, HTTP status, JSON-RPC error code, request size,
and whether params were present. The body — which carries addresses — is never written, and neither
is any response body.

## The gap: the payment session did not go through the tap

The server's RPC URL pointed at a loopback port that an **earlier session's SSH tunnel already held**
(a forward started two days earlier and still running). The tap was on a different loopback port and
received none of the payment's requests. **No method-level record of the payment session exists, and
none is claimed.** What exists for that session is:

* the node's journal: **one** `CommitTransaction` and **one** `Relaying wtx` in the payment window,
  with the two outputs (10000000 sats to the payee, the change) and the fee;
* the wallet's balance falling by exactly the fee;
* the server's ledger: **one** settled idempotency entry and **one** transaction today;
* the audit trail (`MAZA_MCP_AUDIT=1`): the tool calls in order — `get_status`, `get_price`,
  `get_wallet_info`, `set_spend_limits`, `get_status`, `preview_send`, `send` (ok),
  `get_wallet_info`, `send` (replay), `set_spend_limits`, `preview_send`, `set_spend_limits`,
  `get_status`, `send` (refused `cap_exceeded`), `get_transaction`, `get_wallet_info`.

## The tap's own refusal self-test (before the run, a separate log)

Three requests were sent by hand: one read, and two methods that build or relay a transaction.

| seq | method | decision |
|---|---|---|
| 1 | `getblockcount` | forward |
| 2 | `sendrawtransaction` | refuse |
| 3 | `createrawtransaction` | refuse |

The read reached the node; the two build/relay methods were refused with `-32601` and never opened an
upstream socket.

## The post-payment control session, measured (through the tap, spend counter = 0)

27 requests. 25 were answered HTTP 200 with no JSON-RPC error; the rest were `getrawtransaction` x2 answered HTTP 500 / error -5. The first
three rows are the server's own startup probe (`wallet_available` -> `wallet_info`) before it answers
`initialize`; the last two are the driver's direct payee reads.

| method | calls |
|---|---|
| `listaddressgroupings` | 5 |
| `getwalletinfo` | 4 |
| `listaccounts` | 4 |
| `getrawtransaction` | 3 |
| `getblockchaininfo` | 2 |
| `getmempoolinfo` | 2 |
| `getnetworkinfo` | 2 |
| `uptime` | 2 |
| `estimatesmartfee` | 1 |
| `getblock` | 1 |
| `getreceivedbyaddress` | 1 |

Per step (a step's window is its request's send time to its answer's receipt time, matched against the
tap's own clock):

| # | tool | RPC methods that reached the node |
|---|---|---|
| 1 | `get_status` | `getblockchaininfo`, `getnetworkinfo`, `getmempoolinfo`, `uptime` |
| 2 | `get_wallet_info` | `getwalletinfo`, `listaccounts`, `listaddressgroupings` |
| 3 | `send` | **none** |
| 4 | `send` | **none** |
| 5 | `set_spend_limits` | **none** |
| 6 | `preview_send` | `getwalletinfo`, `listaccounts`, `listaddressgroupings`, `estimatesmartfee` |
| 7 | `set_spend_limits` | **none** |
| 8 | `get_status` | `getblockchaininfo`, `getnetworkinfo`, `getmempoolinfo`, `uptime` |
| 9 | `send` | **none** |
| 10 | `get_transaction` | `getrawtransaction`, `getrawtransaction`, `getrawtransaction`, `getblock` |
| 11 | `get_wallet_info` | `getwalletinfo`, `listaccounts`, `listaddressgroupings` |

Rows outside every tool-call window (the startup probe and the two direct payee reads): `getwalletinfo`, `listaccounts`, `listaddressgroupings`, `getreceivedbyaddress`, `listaddressgroupings`.

**The two controls:**

- **the replay** (`send`, key `r10-live-pay-0001`, no token): answered from the ledger,
  `replayed: true`, the same transaction id, **zero** node calls.
- **the cap refusal** (`send`, key `r10-live-cap-0002`, 0.5 MAZA): refused `cap_exceeded`, **zero**
  node calls. The tap's spend counter was **0** for this session, so a relay was impossible even if
  the policy had allowed it: `sendtoaddress` appears **0** times in this log, and
  `createrawtransaction` / `signrawtransaction` / `sendrawtransaction` appear **0** times.
