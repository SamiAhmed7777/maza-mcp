# What reached the node, per call

Every JSON-RPC request the server sent travelled through a loopback record-and-forward tap that logged
the **method name** (never the body, never an address) and the HTTP status. This is the record of the
whole run: 41 requests, all HTTP 200, no JSON-RPC error. Seq 1-7 are the driver's direct payee
calls on the node's own wallet; seq 8-10 are the server's own startup probe
(`wallet_available` -> `wallet_info`, three reads) that runs before it answers `initialize`.

| method | calls |
|---|---|
| `getwalletinfo` | 6 |
| `listaddressgroupings` | 6 |
| `listaccounts` | 5 |
| `getblockchaininfo` | 4 |
| `getmempoolinfo` | 3 |
| `getnetworkinfo` | 3 |
| `getrawtransaction` | 3 |
| `uptime` | 3 |
| `estimatesmartfee` | 2 |
| `getaddressesbyaccount` | 1 |
| `getnewaddress` | 1 |
| `getreceivedbyaddress` | 1 |
| `gettransaction` | 1 |
| `sendtoaddress` | 1 |
| `validateaddress` | 1 |

**Build / sign / relay.** The payment used the wallet-default path, so the node builds, signs and relays
inside one call: `createrawtransaction` 0, `signrawtransaction` 0, `sendrawtransaction` 0,
`sendtoaddress` **1** — the single call that carried the payment (seq 26). The
`gettransaction` after it (1) read the fee back. Nothing else on this run can move value.

**Per step** (a step's window is its request's send time to its answer's receipt time, recorded as a
sequence range on the tap):

| step | tool | RPC methods that reached the node |
|---|---|---|
| pre:chain | `node rpc getblockchaininfo` | `getblockchaininfo` |
| pre:wallet | `node rpc getwalletinfo` | `getwalletinfo` |
| pre:new_address | `node rpc getnewaddress` | `getnewaddress` |
| pre:address_info | `node rpc validateaddress` | `validateaddress` |
| pre:owned_addresses | `node rpc getaddressesbyaccount` | `getaddressesbyaccount` |
| pre:groupings | `node rpc listaddressgroupings` | `listaddressgroupings` |
| pre:received | `node rpc getreceivedbyaddress` | `getreceivedbyaddress` |
| get_status | `get_status` | `getblockchaininfo`, `getmempoolinfo`, `getnetworkinfo`, `uptime` |
| get_price | `get_price` | **none** |
| get_wallet_info(before) | `get_wallet_info` | `getwalletinfo`, `listaccounts`, `listaddressgroupings` |
| set_spend_limits(test pair) | `set_spend_limits` | **none** |
| get_status(pair check) | `get_status` | `getblockchaininfo`, `getmempoolinfo`, `getnetworkinfo`, `uptime` |
| preview_send(0.1) | `preview_send` | `estimatesmartfee`, `getwalletinfo`, `listaccounts`, `listaddressgroupings` |
| send(0.1) | `send` | `gettransaction`, `sendtoaddress` |
| get_wallet_info(after) | `get_wallet_info` | `getwalletinfo`, `listaccounts`, `listaddressgroupings` |
| send(0.1) replay | `send` | **none** |
| set_spend_limits(raised, for the probe token) | `set_spend_limits` | **none** |
| preview_send(0.5, under raised pair) | `preview_send` | `estimatesmartfee`, `getwalletinfo`, `listaccounts`, `listaddressgroupings` |
| set_spend_limits(restored) | `set_spend_limits` | **none** |
| get_status(restored pair) | `get_status` | `getblockchaininfo`, `getmempoolinfo`, `getnetworkinfo`, `uptime` |
| send(0.5) cap probe | `send` | **none** |
| get_transaction | `get_transaction` | `getrawtransaction` x3 |

The three steps that matter for the money:

- **the payment** (`r9-live-pay-0001`, `send`): `sendtoaddress`, `gettransaction` — **one relay**.
- **the replay** (`r9-live-pay-0001` again): **none** — answered from the ledger, zero node calls.
- **the cap refusal** (`r9-live-cap-0002`, `send`): **none** — the refusal was computed from the ledger
  and the caps; no build, no sign, no relay, and not even a read reached the node.

This table is the recorded session only. `03b-postcheck.md` reports two further read-only requests made
later, in a separate process, and they are not counted here.

## The raw record (method names only)

```
seq  time(UTC)            method                http  rpc_error
  1  2026-12-03T19:44:14Z  getblockchaininfo      200  -
  2  2026-12-03T19:44:14Z  getwalletinfo          200  -
  3  2026-12-03T19:44:15Z  getnewaddress          200  -
  4  2026-12-03T19:44:16Z  validateaddress        200  -
  5  2026-12-03T19:44:17Z  getaddressesbyaccount  200  -
  6  2026-12-03T19:44:17Z  listaddressgroupings   200  -
  7  2026-12-03T19:44:18Z  getreceivedbyaddress   200  -
  8  2026-12-03T19:44:21Z  getwalletinfo          200  -
  9  2026-12-03T19:44:22Z  listaccounts           200  -
 10  2026-12-03T19:44:23Z  listaddressgroupings   200  -
 11  2026-12-03T19:44:23Z  getblockchaininfo      200  -
 12  2026-12-03T19:44:24Z  getnetworkinfo         200  -
 13  2026-12-03T19:44:25Z  getmempoolinfo         200  -
 14  2026-12-03T19:44:26Z  uptime                 200  -
 15  2026-12-03T19:44:26Z  getwalletinfo          200  -
 16  2026-12-03T19:44:27Z  listaccounts           200  -
 17  2026-12-03T19:44:28Z  listaddressgroupings   200  -
 18  2026-12-03T19:44:29Z  getblockchaininfo      200  -
 19  2026-12-03T19:44:30Z  getnetworkinfo         200  -
 20  2026-12-03T19:44:30Z  getmempoolinfo         200  -
 21  2026-12-03T19:44:31Z  uptime                 200  -
 22  2026-12-03T19:44:32Z  getwalletinfo          200  -
 23  2026-12-03T19:44:32Z  listaccounts           200  -
 24  2026-12-03T19:44:33Z  listaddressgroupings   200  -
 25  2026-12-03T19:44:34Z  estimatesmartfee       200  -
 26  2026-12-03T19:44:35Z  sendtoaddress          200  -
 27  2026-12-03T19:44:35Z  gettransaction         200  -
 28  2026-12-03T19:44:36Z  getwalletinfo          200  -
 29  2026-12-03T19:44:37Z  listaccounts           200  -
 30  2026-12-03T19:44:37Z  listaddressgroupings   200  -
 31  2026-12-03T19:44:38Z  getwalletinfo          200  -
 32  2026-12-03T19:44:39Z  listaccounts           200  -
 33  2026-12-03T19:44:40Z  listaddressgroupings   200  -
 34  2026-12-03T19:44:41Z  estimatesmartfee       200  -
 35  2026-12-03T19:44:41Z  getblockchaininfo      200  -
 36  2026-12-03T19:44:42Z  getnetworkinfo         200  -
 37  2026-12-03T19:44:43Z  getmempoolinfo         200  -
 38  2026-12-03T19:44:44Z  uptime                 200  -
 39  2026-12-03T19:44:44Z  getrawtransaction      200  -
 40  2026-12-03T19:44:45Z  getrawtransaction      200  -
 41  2026-12-03T19:44:46Z  getrawtransaction      200  -
```
