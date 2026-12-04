# The live read-only run

## How the server was run

The server is the CURRENT tree (`<tree>`, the 0.1.1 bytes), started as
`python3 -B -m maza_mcp serve` with `PYTHONPATH` pointing at that tree. No installed copy exists on the
host (`maza-mcp` is not on `PATH`), so nothing could be imported from anywhere but this tree.

It reached the node's JSON-RPC over an **SSH tunnel** to the node's loopback RPC port, and then through
a **loopback interlock tap** (a thread in the driver process) that forwarded only methods on a read
allow-list and refused everything else before the socket (see `03-interlock.md`). `MAZA_MCP_RPC_URL` was
`http://127.0.0.1:<tap>`: a loopback literal, which the package's own URL policy permits for plain http.

The RPC user and password were read **on the node** from its own config file by the driver over ssh and
passed straight into the server process's environment. They were never printed, never written to a file,
never placed on a command line, and are not in this bundle or in the private transcript.

## Environment (names and the values that matter; no credentials, no addresses)

```
MAZA_MCP_MODE=rpc
MAZA_MCP_RPC_URL=http://127.0.0.1:<tap>     # -> ssh -L to the node's loopback RPC port
MAZA_MCP_NETWORK=main
MAZA_MCP_AUDIT=0                            # no ledger or audit file is written by a read-only check
MAZA_MCP_PRICE=0                            # no outbound price fetch; the run stays on the loopback
MAZA_MCP_STATE_DIR=<private scratch dir>
```

**`MAZA_MCP_ALLOW_SEND`, `MAZA_MCP_ALLOW_BROADCAST`, `MAZA_MCP_ALLOW_ADMIN`, `MAZA_MCP_ALLOW_TO` and
`MAZA_MCP_CONFIRM_SEND` were NOT set.** The driver asserts their absence before it starts the server, so
the server could not spend, could not relay a raw transaction, and had no admin surface. `get_status`
confirms it: the tool list it reports has no `send`, no `preview_send`, no `broadcast_tx`, no
`node_diagnostics` and no `rpc_read`.

## The commands, as run (ports, host and paths replaced; nothing else changed)

```sh
# 1. a loopback tunnel to the node's own JSON-RPC port, kept for the session
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:<tunnel>:127.0.0.1:<node-rpc-port> <node>

# 2. the driver opens the loopback interlock tap in front of the tunnel and points the server at it

# 3. the RPC credentials: read ON the node from its own config over ssh, in-process, into the server
#    process's environment only (nothing printed, written or exported; no shell variable held them)

# 4. the driver starts the tree's server as a child process and speaks stdio MCP to it
python3 -B drive_smoke.py
```

The client spoke the documented wire shape directly: newline-delimited JSON-RPC 2.0 on stdio,
`initialize` (`protocolVersion 2025-06-18`), `notifications/initialized`, `tools/list`, then `tools/call`
for each read. The tunnel, the tap and the server process were closed at the end of the run
(2026-12-03T21:33:51Z -> 2026-12-03T21:34:08Z UTC).

## The request and response shapes

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"<driver>","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_status","arguments":{}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"get_wallet_info","arguments":{}}}
{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"get_transaction","arguments":{"txid":"<txid>"}}}
```

Every `tools/call` answers with
`{"jsonrpc":"2.0","id":N,"result":{"content":[{"type":"text","text":"<envelope JSON>"}],"structuredContent":{...},"isError":false}}`;
`structuredContent` is the envelope
`{"ok":true,"tool":"<name>","simulated":false,"sats_per_maza":100000000,"result":{...},"text":"<one line>"}`.

`get_balance` is not a tool of this package: the wallet-balance tool is **`get_wallet_info`**, and that
is the tool called for the operator's balance. (Recorded plainly rather than renaming the tool.)

## `tools/list`

**17 tools** in this configuration:

```
get_status
get_block
get_transaction
get_address
search
get_merkle_proof
verify_merkle_proof
parse_amount
inspect_address
parse_uri
make_uri
convert
get_price
get_wallet_info
get_new_address
list_transactions
list_utxos
```

The same 17 names appear under `get_status` -> `result.tools`, grouped `info` 1, `convert` 6,
`read` 3, `search` 1, `proof` 1, `verify` 1, `wallet` 4. The spend, broadcast and admin categories are
absent because their switches are off, which is exactly what this configuration is meant to show.

## `initialize` -> `serverInfo`

```json
{
  "name": "maza-mcp",
  "version": "0.1.1",
  "title": "Maza MCP"
}
```

## `get_status`

```json
{
  "server": {
    "name": "maza-mcp",
    "version": "0.1.1",
    "mode": "rpc",
    "network": "main",
    "backends": [
      "mazad"
    ],
    "capabilities": [
      "admin",
      "proof",
      "read",
      "search",
      "spend",
      "wallet"
    ],
    "state_dir": null
  },
  "chain": {
    "chain": "main",
    "height": 4506178,
    "headers": 4506178,
    "ibd": false,
    "progress": 0.9999997534798524,
    "pruned": false,
    "difficulty": 69338274.41389138,
    "simulated": false,
    "source": "mazad",
    "wallet_loaded": true
  },
  "node": {
    "version": 160400,
    "subversion": "/MazaCore:0.16.4/",
    "protocol_version": 70015,
    "connections": 8,
    "network_active": true,
    "relay_fee_per_kb_sats": 1000,
    "time_offset": 0,
    "warnings": []
  },
  "mempool": {
    "transactions": 0,
    "bytes": 0,
    "min_fee_per_kb_sats": 1000
  },
  "uptime_s": 130204
}
```

## `get_wallet_info` (the operator's wallet)

```json
{
  "balance_sats": 1149599864542,
  "balance_maza": "11495.99864542",
  "unconfirmed_balance_sats": 0,
  "unconfirmed_balance_maza": "0.00000000",
  "immature_balance_sats": 0,
  "tx_count": 15,
  "encrypted": false,
  "unlocked": true,
  "multi_account": true,
  "keypool_size": 1000,
  "wallet_loaded": true,
  "simulated": false,
  "source": "mazad",
  "addresses": "24 address rows (each a sha256 commitment if named)"
}
```

Balance **1149599864542 sats = 11495.99864542 MAZA**, unconfirmed 0, immature 0. The wallet is
unencrypted and unlocked on the node; it holds several accounts (`multi_account: true`). No account name
and no address is reproduced here.

## `get_transaction` (the transaction the earlier authorised payment broadcast)

```json
{
  "txid": "sha256:031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33",
  "confirmations": 118,
  "height": 4506061,
  "blocktime": "2026-12-03T19:45:00Z",
  "size": 372,
  "version": 1,
  "locktime": 4506060,
  "output_total_sats": 19998342,
  "input_total_sats": null,
  "fee_sats": null,
  "vin": [
    {
      "value_sats": null,
      "addresses": []
    },
    {
      "value_sats": 10000000,
      "addresses": [
        "sha256:a18e82ab4859f4cb429b4198971be848e02dc0dc55ca93442af574533b7ade6b"
      ]
    }
  ],
  "vout": [
    {
      "n": 0,
      "value_sats": 10000000,
      "script_type": "pubkeyhash",
      "addresses": [
        "sha256:eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099"
      ]
    },
    {
      "n": 1,
      "value_sats": 9998342,
      "script_type": "pubkeyhash",
      "addresses": [
        "sha256:b641dcec7f537f5af069ea6af06d7173515278274fa4b920bd2adacfb3220c8c"
      ]
    }
  ]
}
```

* **Status: mined, 118 confirmations**, in block height **4506061** (block time 2026-12-03T19:45:00Z).
* The payment output is `vout[0]`: **10000000 sats = 0.10000000 MAZA** to `sha256:eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099` —
  the payee commitment the payment bundle already names.
* `vout[1]` is the change, **9998342 sats**, back to `sha256:b641dcec7f537f5af069ea6af06d7173515278274fa4b920bd2adacfb3220c8c`.
* Output total **19998342 sats**; the payment record states an input of **20000000 sats** and a fee
  of **1658 sats**, which sums exactly (20000000 = 19998342 + 1658).
* `fee_sats` is `null` in the answer itself: one of the two inputs is a coin whose previous output this
  node cannot resolve without a transaction index, so the tool leaves both totals unknown rather than
  guessing (the tap recorded that lookup as HTTP 500, JSON-RPC -5 — see `03-interlock.md`).

## Per step: which JSON-RPC methods each MCP call caused

| MCP step | methods that reached the node |
|---|---|
| `get_status` | `getblockchaininfo`, `getnetworkinfo`, `getmempoolinfo`, `uptime` |
| `get_wallet_info (balance)` | `getwalletinfo`, `listaccounts`, `listaddressgroupings` |
| `get_transaction (the paid tx)` | `getrawtransaction`, `getrawtransaction`, `getrawtransaction`, `getblock` |

The first three requests (seq 1-3) are the server's own startup probe (`wallet_available` ->
`wallet_info`) before it answers `initialize`; they are reads and belong to no tool call.
