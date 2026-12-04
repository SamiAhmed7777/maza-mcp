# The MCP session, with every identifier committed

Newline-delimited JSON-RPC 2.0 on stdio. Identifiers are shown as `<payee …>`, `<txid …>`,
`<token …>`, `<address …>`, each a sha256 commitment; the preimages are held privately. Long answers
are truncated here; the full transcript is in the private directory the operator holds.

## The payment session (the bytes that made the payment)

### `initialize` (protocol)

```json
{
 "id": 1,
 "jsonrpc": "2.0",
 "method": "initialize",
 "params": {
  "capabilities": {},
  "clientInfo": {
   "name": "r10-evidence-driver",
   "version": "1"
  },
  "protocolVersion": "2025-06-18"
 }
}
```
response:
```json
{
 "capabilities": {
  "tools": {
   "listChanged": false
  }
 },
 "instructions": "MAZA for AI agents. Money: pass amounts as amount_maza, a decimal STRING with at most 8 places (e.g. \"12.5\"); results carry integer satoshis in *_sats fields (1 MAZA = 100000000 sats) and *_maza strings for headline amounts. Every result has ok; when ok is false read error.code and error.message - never retry blindly. Start with get_status: it lists the tools enabled here and the spend limits. Read first: get_wallet_info, list_transactions, get_address, get_block, get_transaction, search. Never trust an address you were not given: check it with inspect_address or parse_uri. Paying is a sequence: preview_sen
 … (truncated; the full answer is in the private transcript)
```

### `notifications/initialized` (protocol)

```json
{
 "jsonrpc": "2.0",
 "method": "notifications/initialized"
}
```
### `tools/list` (protocol)

```json
{
 "id": 2,
 "jsonrpc": "2.0",
 "method": "tools/list",
 "params": {}
}
```
response:
```json
{
 "tools": [
  {
   "annotations": {
    "destructiveHint": false,
    "idempotentHint": true,
    "openWorldHint": true,
    "readOnlyHint": true
   },
   "description": "Call this first. Reports the chain (height, sync, warnings), whether this is a simulated chain, which tools are enabled here, the spend limits (per-transaction cap, today's remaining cap in UTC days) and the ledger state. Read-only; carries no balances (call get_wallet_info for those).",
   "inputSchema": {
    "additionalProperties": false,
    "properties": {},
    "required": [],
    "type": "object"
   },
   "name": "get_status",
   "outputSchema": {
    "properties": {
     "error": {
      "description": "code, mess
 … (truncated; the full answer is in the private transcript)
```

### `get_status`

request:
```json
{
 "id": 3,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_status"
 }
}
```
response: `ok: True`
```json
{
 "chain": {
  "chain": "main",
  "difficulty": 72119451.92305091,
  "headers": 4506321,
  "height": 4506321,
  "ibd": false,
  "mempool": {
   "bytes": 633,
   "min_fee_per_kb_sats": 1000,
   "transactions": 1
  },
  "node": {
   "connections": 8,
   "network_active": true,
   "protocol_version": 70015,
   "relay_fee_per_kb_sats": 1000,
   "subversion": "/MazaCore:0.16.4/",
   "time_offset": 0,
   "version": 160400,
   "warnings": []
  },
  "progress": 0.9999996697697887,
  "pruned": false,
  "simulated": false,
  "size_on_disk": 3440148668,
  "softforks": {
   "csv": "active",
   "minotaurx_and_hive_1_2": "active",
   "segwit": "active"
  },
  "source": "mazad",
  "tip_hash": "<hex64 159b5975615950aa>",
  "uptime_s": 138341,
  "wallet_loaded": true,
  "warnings": []
 },
 "chain_error": null,
 "limits": {
  "allow_to": [
   "<address ffdbf1dc1206045c>"
  ],
  "broadcast_enabled": false,
  "coin_scope": "wallet",
  "confirm_required": true,
  "currency": "usd",
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "ledger": {
   "load_error": null,
   "persisted": true,
   "state_file": "<private>/.hermes/archive/maza-mcp-live/r10-payment-private/state/state.json",
   "write_error": null
  },
  "limits_adjustable": true,
  "limits_adjusted_at": null,
  "limits_error": null,
  "limits_source": "configured",
  "max_daily_maza": "0.00000628",
  "max_daily_usd": "0.00
 … (truncated; the full answer is in the private transcript)
```

### `get_price`

request:
```json
{
 "id": 4,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_price"
 }
}
```
response: `ok: True`
```json
{
 "attempts": [
  "freixlite:ok",
  "coinmarketcap:ok"
 ],
 "note": "Indicative. No fee and no payment amount comes from this price. When the limits are stated in dollars they are converted at it each time a payment is checked (get_status > limits shows the price in force). A price older than 15 minutes is not converted at: the limits cannot be applied until a fresh one is held.",
 "price": {
  "age_s": 1,
  "last": "0.00003962",
  "pair": "MAZA_LTC",
  "quote": "LTC",
  "quote_usd": "40.15808336",
  "source": "freixlite",
  "stale": false,
  "updated_at": 1796341777,
  "usd": "0.00159106"
 }
}
```

### `get_wallet_info`

request:
```json
{
 "id": 5,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_wallet_info"
 }
}
```
response: `ok: True`
```json
{
 "accounts": {
  "": -109795846486,
  "imp_test": 0,
  "maza-mcp-demo": 10000000,
  "mazapay-bridge": 1144999932328,
  "mazapay-check": 0,
  "mazapay:checkout-page": 0,
  "mazapay:e2e-live-2026-11-15": 81366000000,
  "mazapay:order": 0,
  "mazapay:uri-flip-verify": 0,
  "mobile-play": 33009778700,
  "r10-live-evidence": 0,
  "r8-live-evidence": 10000000,
  "roundtrip-test": 0,
  "xcheck": 0
 },
 "addresses": [
  {
   "account": "mazapay-bridge",
   "address": "<address b01c6c419222eae5>",
   "balance_sats": 1000000000000
  },
  {
   "account": "mazapay:e2e-live-2026-11-15",
   "address": "<address 7af08f529ca91c29>",
   "balance_sats": 81366000000
  },
  {
   "account": null,
   "address": "<address 43dc9498ff834f0e>",
   "balance_sats": 63633930068
  },
  {
   "account": null,
   "address": "<address 4f814424cf978952>",
   "balance_sats": 4579936132
  },
  {
   "account": "",
   "address": "<address 069384981be0ea76>",
   "balance_sats": 149990000
  },
  {
   "account": "",
   "address": "<address e751c35b040f3f5c>",
   "balance_sats": 50000000
  },
  {
   "account": "",
   "address": "<address 8d1eae1909fbfe77>",
   "balance_sats": 30000000
  },
  {
   "account": "",
   "address": "<address e8aa93ddcc434e91>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address": "<address c7862dc899250f26>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address"
 … (truncated; the full answer is in the private transcript)
```

### `set_spend_limits`

request:
```json
{
 "id": 6,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "max_daily_usd": "0.00015911",
   "max_send_usd": "0.00015911"
  },
  "name": "set_spend_limits"
 }
}
```
response: `ok: True`
```json
{
 "after": {
  "max_daily_usd": "0.00015911",
  "max_send_usd": "0.00015911"
 },
 "before": {
  "max_daily_usd": "0.00000001",
  "max_send_usd": "0.00000001"
 },
 "changed_at": 1796341781,
 "currency": "usd",
 "in_coins": {
  "at_price_usd": "0.00159106",
  "max_daily_maza": "0.10000251",
  "max_send_maza": "0.10000251",
  "price_age_s": 3,
  "price_source": "freixlite",
  "price_stale": false
 },
 "limits_error": null,
 "raised": true,
 "takes_effect": "now: the next payment is checked against these limits",
 "text": "Spend limits changed: per payment $0.00000001 -> $0.00015911, per day $0.00000001 -> $0.00015911. That is 0.10000251 MAZA / 0.10000251 MAZA at $0.00159106 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.00000001 -> $0.00015911, per day $0.00000001 -> $0.00015911. That is 0.10000251 MAZA / 0.10000251 MAZA at $0.00159106 per MAZA."
}
```

### `get_status`

request:
```json
{
 "id": 7,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_status"
 }
}
```
response: `ok: True`
```json
{
 "chain": {
  "chain": "main",
  "difficulty": 72119451.92305091,
  "headers": 4506321,
  "height": 4506321,
  "ibd": false,
  "mempool": {
   "bytes": 633,
   "min_fee_per_kb_sats": 1000,
   "transactions": 1
  },
  "node": {
   "connections": 8,
   "network_active": true,
   "protocol_version": 70015,
   "relay_fee_per_kb_sats": 1000,
   "subversion": "/MazaCore:0.16.4/",
   "time_offset": 0,
   "version": 160400,
   "warnings": []
  },
  "progress": 0.9999996627930964,
  "pruned": false,
  "simulated": false,
  "size_on_disk": 3440148668,
  "softforks": {
   "csv": "active",
   "minotaurx_and_hive_1_2": "active",
   "segwit": "active"
  },
  "source": "mazad",
  "tip_hash": "<hex64 159b5975615950aa>",
  "uptime_s": 138345,
  "wallet_loaded": true,
  "warnings": []
 },
 "chain_error": null,
 "limits": {
  "allow_to": [
   "<address ffdbf1dc1206045c>"
  ],
  "broadcast_enabled": false,
  "coin_scope": "wallet",
  "confirm_required": true,
  "currency": "usd",
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "ledger": {
   "load_error": null,
   "persisted": true,
   "state_file": "<private>/.hermes/archive/maza-mcp-live/r10-payment-private/state/state.json",
   "write_error": null
  },
  "limits_adjustable": true,
  "limits_adjusted_at": 1796341781,
  "limits_error": null,
  "limits_source": "stored",
  "max_daily_maza": "0.10000251",
  "max_daily_usd": "0.
 … (truncated; the full answer is in the private transcript)
```

### `preview_send`

request:
```json
{
 "id": 8,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.1",
   "idempotency_key": "r10-live-pay-0001",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "preview_send"
 }
}
```
response: `ok: True`
```json
{
 "allowed": true,
 "already_used": null,
 "amount_maza": "0.10000000",
 "amount_maza_short": "0.10",
 "amount_sats": 10000000,
 "blocking": [],
 "coin_scope": "wallet",
 "confirm_required": true,
 "estimate": {
  "fee_maza_short": "0.00001657",
  "fee_reason": "estimate",
  "fee_sats": 1657,
  "max_fee_sats": 10000000,
  "sat_per_kb": 4433,
  "stale": false,
  "target_blocks": 6,
  "typical_size_bytes": 374
 },
 "limits": {
  "amount_maza": "0.10000000",
  "max_daily_maza": "0.10000251",
  "max_send_maza": "0.10000251",
  "remaining_today_maza": "0.10000251",
  "spent_today_maza": "0.00000000",
  "state_file_ok": true,
  "txs_today": 0,
  "within_daily_cap": true,
  "within_per_tx_cap": true
 },
 "needed_sats": 10001657,
 "next": "Call send with the same to_address, amount_maza, idempotency_key and note. Pass the preview_token.",
 "preview_token": "<token dbec80dab611358c>",
 "simulated": false,
 "spendable_maza_short": "11495.99864542",
 "spendable_sats": 1149599864542,
 "to_address": "<address ffdbf1dc1206045c>",
 "warnings": []
}
```

### `send`

request:
```json
{
 "id": 9,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.1",
   "idempotency_key": "r10-live-pay-0001",
   "preview_token": "<token dbec80dab611358c>",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "send"
 }
}
```
response: `ok: True`
```json
{
 "amount_maza_short": "0.10",
 "amount_sats": 10000000,
 "change_sats": null,
 "coin_scope": "wallet-default",
 "confirmations": 0,
 "explorer_url": null,
 "fee_maza_short": "0.00001657",
 "fee_sats": 1657,
 "inputs_used": null,
 "limits_after": {
  "remaining_today_maza": "0.00000251",
  "remaining_today_usd": "0.00000000",
  "spent_today_maza": "0.10000000",
  "spent_today_usd": "0.00015911",
  "txs_today": 1
 },
 "note": "Broadcast to the network. Confirmations arrive as blocks are mined; watch with get_transaction or get_address.",
 "replayed": false,
 "simulated": false,
 "source": "mazad",
 "to_address": "<address ffdbf1dc1206045c>",
 "txid": "<txid 4dc69f8186dac97d>"
}
```

### `get_wallet_info`

request:
```json
{
 "id": 10,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_wallet_info"
 }
}
```
response: `ok: True`
```json
{
 "accounts": {
  "": -109805848143,
  "imp_test": 0,
  "maza-mcp-demo": 10000000,
  "mazapay-bridge": 1144999932328,
  "mazapay-check": 0,
  "mazapay:checkout-page": 0,
  "mazapay:e2e-live-2026-11-15": 81366000000,
  "mazapay:order": 0,
  "mazapay:uri-flip-verify": 0,
  "mobile-play": 33009778700,
  "r10-live-evidence": 0,
  "r8-live-evidence": 10000000,
  "roundtrip-test": 0,
  "xcheck": 0
 },
 "addresses": [
  {
   "account": "mazapay-bridge",
   "address": "<address b01c6c419222eae5>",
   "balance_sats": 1000000000000
  },
  {
   "account": "mazapay:e2e-live-2026-11-15",
   "address": "<address 7af08f529ca91c29>",
   "balance_sats": 81366000000
  },
  {
   "account": null,
   "address": "<address 43dc9498ff834f0e>",
   "balance_sats": 63633930068
  },
  {
   "account": null,
   "address": "<address 4f814424cf978952>",
   "balance_sats": 4579936132
  },
  {
   "account": "",
   "address": "<address 069384981be0ea76>",
   "balance_sats": 149990000
  },
  {
   "account": "",
   "address": "<address e751c35b040f3f5c>",
   "balance_sats": 50000000
  },
  {
   "account": "",
   "address": "<address 8d1eae1909fbfe77>",
   "balance_sats": 30000000
  },
  {
   "account": "",
   "address": "<address e8aa93ddcc434e91>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address": "<address c7862dc899250f26>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address"
 … (truncated; the full answer is in the private transcript)
```

### `send`

request:
```json
{
 "id": 11,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.1",
   "idempotency_key": "r10-live-pay-0001",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "send"
 }
}
```
response: `ok: True`
```json
{
 "amount_maza": "0.10000000",
 "amount_maza_short": "0.10",
 "amount_sats": 10000000,
 "note": "Replayed from the ledger: nothing was sent again.",
 "replayed": true,
 "simulated": false,
 "to_address": "<address ffdbf1dc1206045c>",
 "txid": "<txid 4dc69f8186dac97d>"
}
```

### `set_spend_limits`

request:
```json
{
 "id": 12,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "max_daily_usd": "0.02",
   "max_send_usd": "0.02"
  },
  "name": "set_spend_limits"
 }
}
```
response: `ok: True`
```json
{
 "after": {
  "max_daily_usd": "0.02000000",
  "max_send_usd": "0.02000000"
 },
 "before": {
  "max_daily_usd": "0.00015911",
  "max_send_usd": "0.00015911"
 },
 "changed_at": 1796341788,
 "currency": "usd",
 "in_coins": {
  "at_price_usd": "0.00159106",
  "max_daily_maza": "12.57023619",
  "max_send_maza": "12.57023619",
  "price_age_s": 10,
  "price_source": "freixlite",
  "price_stale": false
 },
 "limits_error": null,
 "raised": true,
 "takes_effect": "now: the next payment is checked against these limits",
 "text": "Spend limits changed: per payment $0.00015911 -> $0.02, per day $0.00015911 -> $0.02. That is 12.57023619 MAZA / 12.57023619 MAZA at $0.00159106 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.00015911 -> $0.02, per day $0.00015911 -> $0.02. That is 12.57023619 MAZA / 12.57023619 MAZA at $0.00159106 per MAZA."
}
```

### `preview_send`

request:
```json
{
 "id": 13,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.5",
   "idempotency_key": "r10-live-cap-0002",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "preview_send"
 }
}
```
response: `ok: True`
```json
{
 "allowed": true,
 "already_used": null,
 "amount_maza": "0.50000000",
 "amount_maza_short": "0.50",
 "amount_sats": 50000000,
 "blocking": [],
 "coin_scope": "wallet",
 "confirm_required": true,
 "estimate": {
  "fee_maza_short": "0.00001657",
  "fee_reason": "estimate",
  "fee_sats": 1657,
  "max_fee_sats": 10000000,
  "sat_per_kb": 4433,
  "stale": false,
  "target_blocks": 6,
  "typical_size_bytes": 374
 },
 "limits": {
  "amount_maza": "0.50000000",
  "max_daily_maza": "12.57023619",
  "max_send_maza": "12.57023619",
  "remaining_today_maza": "12.47023619",
  "spent_today_maza": "0.10000000",
  "state_file_ok": true,
  "txs_today": 1,
  "within_daily_cap": true,
  "within_per_tx_cap": true
 },
 "needed_sats": 50001657,
 "next": "Call send with the same to_address, amount_maza, idempotency_key and note. Pass the preview_token.",
 "preview_token": "<token 2e5b71572920c03d>",
 "simulated": false,
 "spendable_maza_short": "11495.99862885",
 "spendable_sats": 1149599862885,
 "to_address": "<address ffdbf1dc1206045c>",
 "warnings": []
}
```

### `set_spend_limits`

request:
```json
{
 "id": 14,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "max_daily_usd": "0.00015911",
   "max_send_usd": "0.00015911"
  },
  "name": "set_spend_limits"
 }
}
```
response: `ok: True`
```json
{
 "after": {
  "max_daily_usd": "0.00015911",
  "max_send_usd": "0.00015911"
 },
 "before": {
  "max_daily_usd": "0.02000000",
  "max_send_usd": "0.02000000"
 },
 "changed_at": 1796341789,
 "currency": "usd",
 "in_coins": {
  "at_price_usd": "0.00159106",
  "max_daily_maza": "0.10000251",
  "max_send_maza": "0.10000251",
  "price_age_s": 12,
  "price_source": "freixlite",
  "price_stale": false
 },
 "limits_error": null,
 "raised": false,
 "takes_effect": "now: the next payment is checked against these limits",
 "text": "Spend limits changed: per payment $0.02 -> $0.00015911, per day $0.02 -> $0.00015911. That is 0.10000251 MAZA / 0.10000251 MAZA at $0.00159106 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.02 -> $0.00015911, per day $0.02 -> $0.00015911. That is 0.10000251 MAZA / 0.10000251 MAZA at $0.00159106 per MAZA."
}
```

### `get_status`

request:
```json
{
 "id": 15,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_status"
 }
}
```
response: `ok: True`
```json
{
 "chain": {
  "chain": "main",
  "difficulty": 72119451.92305091,
  "headers": 4506321,
  "height": 4506321,
  "ibd": false,
  "mempool": {
   "bytes": 1006,
   "min_fee_per_kb_sats": 1000,
   "transactions": 2
  },
  "node": {
   "connections": 8,
   "network_active": true,
   "protocol_version": 70015,
   "relay_fee_per_kb_sats": 1000,
   "subversion": "/MazaCore:0.16.4/",
   "time_offset": 0,
   "version": 160400,
   "warnings": []
  },
  "progress": 0.9999996418630203,
  "pruned": false,
  "simulated": false,
  "size_on_disk": 3440148668,
  "softforks": {
   "csv": "active",
   "minotaurx_and_hive_1_2": "active",
   "segwit": "active"
  },
  "source": "mazad",
  "tip_hash": "<hex64 159b5975615950aa>",
  "uptime_s": 138353,
  "wallet_loaded": true,
  "warnings": []
 },
 "chain_error": null,
 "limits": {
  "allow_to": [
   "<address ffdbf1dc1206045c>"
  ],
  "broadcast_enabled": false,
  "coin_scope": "wallet",
  "confirm_required": true,
  "currency": "usd",
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "ledger": {
   "load_error": null,
   "persisted": true,
   "state_file": "<private>/.hermes/archive/maza-mcp-live/r10-payment-private/state/state.json",
   "write_error": null
  },
  "limits_adjustable": true,
  "limits_adjusted_at": 1796341789,
  "limits_error": null,
  "limits_source": "stored",
  "max_daily_maza": "0.10000251",
  "max_daily_usd": "0
 … (truncated; the full answer is in the private transcript)
```

### `send`

request:
```json
{
 "id": 16,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.5",
   "idempotency_key": "r10-live-cap-0002",
   "preview_token": "<token 2e5b71572920c03d>",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "send"
 }
}
```
response: `ok: False`
```json
{
 "code": "cap_exceeded",
 "details": {
  "amount_maza": "0.50000000",
  "at_price_usd": "0.00159106",
  "limits_currency": "usd",
  "max_daily_usd": "0.00015911",
  "max_send_maza": "0.10000251",
  "max_send_usd": "0.00015911"
 },
 "message": "This payment is above the per-transaction cap on this server. This server's limit is 0.00015911 USD (0.10000251 MAZA at 0.00159106 USD per MAZA)."
}
```

### `get_transaction`

request:
```json
{
 "id": 17,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "txid": "<txid 4dc69f8186dac97d>"
  },
  "name": "get_transaction"
 }
}
```
response: `ok: True`
```json
{
 "blockhash": null,
 "blocktime": null,
 "confirmations": null,
 "explorer_url": null,
 "fee_sats": 1657,
 "height": null,
 "hex": "0100000002b65a2cac7711eeda080c6c24c17a5e8cb0102b6257d699b103026a4c748617bd000000006b483045022100e7ba6cc3772e9312c8326104636e78d7cea0815d3d66342005281630394b5f3802207d9e5d9325ec77b15268d678444a2afb57cb5014e344adc3a28b15cf57045c790121035aaf27a90a8dad1996d580242d3bd784c1a8950604058ac0487955530aeaf097feffffffb65a2cac7711eeda080c6c24c17a5e8cb0102b6257d699b103026a4c748617bd010000006a473044022060d369e0c7006fcd7097b0f26df22ee1c81dc9f8c96af37fc7e9804f0fb499f3022007c8617310e69d483f93dc249c40d66684554adbbfe68c53615b9e40461e4e130121028e0c3919ab742605d4f7b267c242d4443446d7de73555b158c1c1d654744add6feffffff028d899800000000001976a914682b65560b87b78b200499477f00d6629e1277c388ac80969800000000001976a914b97ffebd27652dd3cc46107241e2923280b925b588acc7c24400",
 "input_total_sats": 19998342,
 "locktime": 4506311,
 "output_total_sats": 19996685,
 "size": 373,
 "source": "mazad",
 "time": null,
 "txid": "<txid 4dc69f8186dac97d>",
 "version": 1,
 "vin": [
  {
   "addresses": [
    "<address eb4e8f52a8d7ebe6>"
   ],
   "coinbase": false,
   "txid": "<hex64 031b40dc6be4a24e>",
   "value_sats": 10000000,
   "vout": 0
  },
  {
   "addresses": [
    "<address b641dcec7f537f5a>"
   ],
   "coinbase": false,
   "txid": "<hex64 031b40dc6be4a24e>",
   "value_sats": 9998342,
   "vou
 … (truncated; the full answer is in the private transcript)
```

### `get_wallet_info`

request:
```json
{
 "id": 18,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_wallet_info"
 }
}
```
response: `ok: True`
```json
{
 "accounts": {
  "": -109805848143,
  "imp_test": 0,
  "maza-mcp-demo": 10000000,
  "mazapay-bridge": 1144999932328,
  "mazapay-check": 0,
  "mazapay:checkout-page": 0,
  "mazapay:e2e-live-2026-11-15": 81366000000,
  "mazapay:order": 0,
  "mazapay:uri-flip-verify": 0,
  "mobile-play": 33009778700,
  "r10-live-evidence": 0,
  "r8-live-evidence": 10000000,
  "roundtrip-test": 0,
  "xcheck": 0
 },
 "addresses": [
  {
   "account": "mazapay-bridge",
   "address": "<address b01c6c419222eae5>",
   "balance_sats": 1000000000000
  },
  {
   "account": "mazapay:e2e-live-2026-11-15",
   "address": "<address 7af08f529ca91c29>",
   "balance_sats": 81366000000
  },
  {
   "account": null,
   "address": "<address 43dc9498ff834f0e>",
   "balance_sats": 63633930068
  },
  {
   "account": null,
   "address": "<address 4f814424cf978952>",
   "balance_sats": 4579936132
  },
  {
   "account": "",
   "address": "<address 069384981be0ea76>",
   "balance_sats": 149990000
  },
  {
   "account": "",
   "address": "<address e751c35b040f3f5c>",
   "balance_sats": 50000000
  },
  {
   "account": "",
   "address": "<address 8d1eae1909fbfe77>",
   "balance_sats": 30000000
  },
  {
   "account": "",
   "address": "<address e8aa93ddcc434e91>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address": "<address c7862dc899250f26>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address"
 … (truncated; the full answer is in the private transcript)
```


## The post-payment control session (the replay and the cap refusal, through the tap)

This session issued no new payment: its tap allowed **zero** spend calls.

## Control session

### `initialize` (protocol)

```json
{
 "id": 1,
 "jsonrpc": "2.0",
 "method": "initialize",
 "params": {
  "capabilities": {},
  "clientInfo": {
   "name": "r10-control",
   "version": "1"
  },
  "protocolVersion": "2025-06-18"
 }
}
```
response:
```json
{
 "capabilities": {
  "tools": {
   "listChanged": false
  }
 },
 "instructions": "MAZA for AI agents. Money: pass amounts as amount_maza, a decimal STRING with at most 8 places (e.g. \"12.5\"); results carry integer satoshis in *_sats fields (1 MAZA = 100000000 sats) and *_maza strings for headline amounts. Every result has ok; when ok is false read error.code and error.message - never retry blindly. Start with get_status: it lists the tools enabled here and the spend limits. Read first: get_wallet_info, list_transactions, get_address, get_block, get_transaction, search. Never trust an address you were not given: check it with inspect_address or parse_uri. Paying is a sequence: preview_sen
 … (truncated; the full answer is in the private transcript)
```

### `notifications/initialized` (protocol)

```json
{
 "jsonrpc": "2.0",
 "method": "notifications/initialized"
}
```
### `tools/list` (protocol)

```json
{
 "id": 2,
 "jsonrpc": "2.0",
 "method": "tools/list",
 "params": {}
}
```
response:
```json
{
 "tools": [
  {
   "annotations": {
    "destructiveHint": false,
    "idempotentHint": true,
    "openWorldHint": true,
    "readOnlyHint": true
   },
   "description": "Call this first. Reports the chain (height, sync, warnings), whether this is a simulated chain, which tools are enabled here, the spend limits (per-transaction cap, today's remaining cap in UTC days) and the ledger state. Read-only; carries no balances (call get_wallet_info for those).",
   "inputSchema": {
    "additionalProperties": false,
    "properties": {},
    "required": [],
    "type": "object"
   },
   "name": "get_status",
   "outputSchema": {
    "properties": {
     "error": {
      "description": "code, mess
 … (truncated; the full answer is in the private transcript)
```

### `get_status`

request:
```json
{
 "id": 3,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_status"
 }
}
```
response: `ok: True`
```json
{
 "chain": {
  "chain": "main",
  "difficulty": 72119451.92305091,
  "headers": 4506322,
  "height": 4506322,
  "ibd": false,
  "mempool": {
   "bytes": 1195,
   "min_fee_per_kb_sats": 1000,
   "transactions": 5
  },
  "node": {
   "connections": 8,
   "network_active": true,
   "protocol_version": 70015,
   "relay_fee_per_kb_sats": 1000,
   "subversion": "/MazaCore:0.16.4/",
   "time_offset": 0,
   "version": 160400,
   "warnings": []
  },
  "progress": 0.9999997395368369,
  "pruned": false,
  "simulated": false,
  "size_on_disk": 3440150304,
  "softforks": {
   "csv": "active",
   "minotaurx_and_hive_1_2": "active",
   "segwit": "active"
  },
  "source": "mazad",
  "tip_hash": "<hex64 f1a918c8cd3631a5>",
  "uptime_s": 138488,
  "wallet_loaded": true,
  "warnings": []
 },
 "chain_error": null,
 "limits": {
  "allow_to": [
   "<address ffdbf1dc1206045c>"
  ],
  "broadcast_enabled": false,
  "coin_scope": "wallet",
  "confirm_required": true,
  "currency": "usd",
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "ledger": {
   "load_error": null,
   "persisted": true,
   "state_file": "<private>/.hermes/archive/maza-mcp-live/r10-payment-private/state/state.json",
   "write_error": null
  },
  "limits_adjustable": true,
  "limits_adjusted_at": 1796341789,
  "limits_error": null,
  "limits_source": "stored",
  "max_daily_maza": "0.09994095",
  "max_daily_usd": "0
 … (truncated; the full answer is in the private transcript)
```

### `get_wallet_info`

request:
```json
{
 "id": 4,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_wallet_info"
 }
}
```
response: `ok: True`
```json
{
 "accounts": {
  "": -109795848143,
  "imp_test": 0,
  "maza-mcp-demo": 10000000,
  "mazapay-bridge": 1144999932328,
  "mazapay-check": 0,
  "mazapay:checkout-page": 0,
  "mazapay:e2e-live-2026-11-15": 81366000000,
  "mazapay:order": 0,
  "mazapay:uri-flip-verify": 0,
  "mobile-play": 33009778700,
  "r10-live-evidence": 0,
  "r8-live-evidence": 10000000,
  "roundtrip-test": 0,
  "xcheck": 0
 },
 "addresses": [
  {
   "account": "mazapay-bridge",
   "address": "<address b01c6c419222eae5>",
   "balance_sats": 1000000000000
  },
  {
   "account": "mazapay:e2e-live-2026-11-15",
   "address": "<address 7af08f529ca91c29>",
   "balance_sats": 81366000000
  },
  {
   "account": null,
   "address": "<address 43dc9498ff834f0e>",
   "balance_sats": 63633930068
  },
  {
   "account": null,
   "address": "<address 4f814424cf978952>",
   "balance_sats": 4579936132
  },
  {
   "account": "",
   "address": "<address 069384981be0ea76>",
   "balance_sats": 149990000
  },
  {
   "account": "",
   "address": "<address e751c35b040f3f5c>",
   "balance_sats": 50000000
  },
  {
   "account": "",
   "address": "<address 8d1eae1909fbfe77>",
   "balance_sats": 30000000
  },
  {
   "account": "",
   "address": "<address e8aa93ddcc434e91>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address": "<address c7862dc899250f26>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address"
 … (truncated; the full answer is in the private transcript)
```

### `send`

request:
```json
{
 "id": 5,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.1",
   "idempotency_key": "r10-live-pay-0001",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "send"
 }
}
```
response: `ok: True`
```json
{
 "amount_maza": "0.10000000",
 "amount_maza_short": "0.10",
 "amount_sats": 10000000,
 "note": "Replayed from the ledger: nothing was sent again.",
 "replayed": true,
 "simulated": false,
 "to_address": "<address ffdbf1dc1206045c>",
 "txid": "<txid 4dc69f8186dac97d>"
}
```

### `send`

request:
```json
{
 "id": 6,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.5",
   "idempotency_key": "r10-live-cap-0002",
   "preview_token": "<token 2e5b71572920c03d>",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "send"
 }
}
```
response: `ok: False`
```json
{
 "code": "preview_mismatch",
 "details": {},
 "message": "This preview_token does not belong to this payment: to_address, amount_maza, idempotency_key and note must be exactly the ones that were previewed. Run preview_send again with these arguments."
}
```

### `set_spend_limits`

request:
```json
{
 "id": 7,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "max_daily_usd": "0.02",
   "max_send_usd": "0.02"
  },
  "name": "set_spend_limits"
 }
}
```
response: `ok: True`
```json
{
 "after": {
  "max_daily_usd": "0.02000000",
  "max_send_usd": "0.02000000"
 },
 "before": {
  "max_daily_usd": "0.00015911",
  "max_send_usd": "0.00015911"
 },
 "changed_at": 1796341928,
 "currency": "usd",
 "in_coins": {
  "at_price_usd": "0.00159204",
  "max_daily_maza": "12.56249842",
  "max_send_maza": "12.56249842",
  "price_age_s": 3,
  "price_source": "freixlite",
  "price_stale": false
 },
 "limits_error": null,
 "raised": true,
 "takes_effect": "now: the next payment is checked against these limits",
 "text": "Spend limits changed: per payment $0.00015911 -> $0.02, per day $0.00015911 -> $0.02. That is 12.56249842 MAZA / 12.56249842 MAZA at $0.00159204 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.00015911 -> $0.02, per day $0.00015911 -> $0.02. That is 12.56249842 MAZA / 12.56249842 MAZA at $0.00159204 per MAZA."
}
```

### `preview_send`

request:
```json
{
 "id": 8,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.5",
   "idempotency_key": "r10-live-cap-0002",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "preview_send"
 }
}
```
response: `ok: True`
```json
{
 "allowed": true,
 "already_used": null,
 "amount_maza": "0.50000000",
 "amount_maza_short": "0.50",
 "amount_sats": 50000000,
 "blocking": [],
 "coin_scope": "wallet",
 "confirm_required": true,
 "estimate": {
  "fee_maza_short": "0.00001657",
  "fee_reason": "estimate",
  "fee_sats": 1657,
  "max_fee_sats": 10000000,
  "sat_per_kb": 4433,
  "stale": false,
  "target_blocks": 6,
  "typical_size_bytes": 374
 },
 "limits": {
  "amount_maza": "0.50000000",
  "max_daily_maza": "12.56249842",
  "max_send_maza": "12.56249842",
  "remaining_today_maza": "12.46249842",
  "spent_today_maza": "0.10000000",
  "state_file_ok": true,
  "txs_today": 1,
  "within_daily_cap": true,
  "within_per_tx_cap": true
 },
 "needed_sats": 50001657,
 "next": "Call send with the same to_address, amount_maza, idempotency_key and note. Pass the preview_token.",
 "preview_token": "<token 72e346b61b56958c>",
 "simulated": false,
 "spendable_maza_short": "11495.99862885",
 "spendable_sats": 1149599862885,
 "to_address": "<address ffdbf1dc1206045c>",
 "warnings": []
}
```

### `set_spend_limits`

request:
```json
{
 "id": 9,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "max_daily_usd": "0.00015911",
   "max_send_usd": "0.00015911"
  },
  "name": "set_spend_limits"
 }
}
```
response: `ok: True`
```json
{
 "after": {
  "max_daily_usd": "0.00015911",
  "max_send_usd": "0.00015911"
 },
 "before": {
  "max_daily_usd": "0.02000000",
  "max_send_usd": "0.02000000"
 },
 "changed_at": 1796341930,
 "currency": "usd",
 "in_coins": {
  "at_price_usd": "0.00159204",
  "max_daily_maza": "0.09994095",
  "max_send_maza": "0.09994095",
  "price_age_s": 5,
  "price_source": "freixlite",
  "price_stale": false
 },
 "limits_error": null,
 "raised": false,
 "takes_effect": "now: the next payment is checked against these limits",
 "text": "Spend limits changed: per payment $0.02 -> $0.00015911, per day $0.02 -> $0.00015911. That is 0.09994095 MAZA / 0.09994095 MAZA at $0.00159204 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.02 -> $0.00015911, per day $0.02 -> $0.00015911. That is 0.09994095 MAZA / 0.09994095 MAZA at $0.00159204 per MAZA."
}
```

### `get_status`

request:
```json
{
 "id": 10,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_status"
 }
}
```
response: `ok: True`
```json
{
 "chain": {
  "chain": "main",
  "difficulty": 72119451.92305091,
  "headers": 4506322,
  "height": 4506322,
  "ibd": false,
  "mempool": {
   "bytes": 1195,
   "min_fee_per_kb_sats": 1000,
   "transactions": 5
  },
  "node": {
   "connections": 8,
   "network_active": true,
   "protocol_version": 70015,
   "relay_fee_per_kb_sats": 1000,
   "subversion": "/MazaCore:0.16.4/",
   "time_offset": 0,
   "version": 160400,
   "warnings": []
  },
  "progress": 0.9999997255834571,
  "pruned": false,
  "simulated": false,
  "size_on_disk": 3440150304,
  "softforks": {
   "csv": "active",
   "minotaurx_and_hive_1_2": "active",
   "segwit": "active"
  },
  "source": "mazad",
  "tip_hash": "<hex64 f1a918c8cd3631a5>",
  "uptime_s": 138494,
  "wallet_loaded": true,
  "warnings": []
 },
 "chain_error": null,
 "limits": {
  "allow_to": [
   "<address ffdbf1dc1206045c>"
  ],
  "broadcast_enabled": false,
  "coin_scope": "wallet",
  "confirm_required": true,
  "currency": "usd",
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "ledger": {
   "load_error": null,
   "persisted": true,
   "state_file": "<private>/.hermes/archive/maza-mcp-live/r10-payment-private/state/state.json",
   "write_error": null
  },
  "limits_adjustable": true,
  "limits_adjusted_at": 1796341930,
  "limits_error": null,
  "limits_source": "stored",
  "max_daily_maza": "0.09994095",
  "max_daily_usd": "0
 … (truncated; the full answer is in the private transcript)
```

### `send`

request:
```json
{
 "id": 11,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "amount_maza": "0.5",
   "idempotency_key": "r10-live-cap-0002",
   "preview_token": "<token 72e346b61b56958c>",
   "to_address": "<address ffdbf1dc1206045c>"
  },
  "name": "send"
 }
}
```
response: `ok: False`
```json
{
 "code": "cap_exceeded",
 "details": {
  "amount_maza": "0.50000000",
  "at_price_usd": "0.00159204",
  "limits_currency": "usd",
  "max_daily_usd": "0.00015911",
  "max_send_maza": "0.09994095",
  "max_send_usd": "0.00015911"
 },
 "message": "This payment is above the per-transaction cap on this server. This server's limit is 0.00015911 USD (0.09994095 MAZA at 0.00159204 USD per MAZA)."
}
```

### `get_transaction`

request:
```json
{
 "id": 12,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {
   "txid": "<txid 4dc69f8186dac97d>"
  },
  "name": "get_transaction"
 }
}
```
response: `ok: True`
```json
{
 "blockhash": "<hex64 f1a918c8cd3631a5>",
 "blocktime": 1796341812,
 "confirmations": 1,
 "explorer_url": null,
 "fee_sats": null,
 "height": 4506322,
 "hex": "0100000002b65a2cac7711eeda080c6c24c17a5e8cb0102b6257d699b103026a4c748617bd000000006b483045022100e7ba6cc3772e9312c8326104636e78d7cea0815d3d66342005281630394b5f3802207d9e5d9325ec77b15268d678444a2afb57cb5014e344adc3a28b15cf57045c790121035aaf27a90a8dad1996d580242d3bd784c1a8950604058ac0487955530aeaf097feffffffb65a2cac7711eeda080c6c24c17a5e8cb0102b6257d699b103026a4c748617bd010000006a473044022060d369e0c7006fcd7097b0f26df22ee1c81dc9f8c96af37fc7e9804f0fb499f3022007c8617310e69d483f93dc249c40d66684554adbbfe68c53615b9e40461e4e130121028e0c3919ab742605d4f7b267c242d4443446d7de73555b158c1c1d654744add6feffffff028d899800000000001976a914682b65560b87b78b200499477f00d6629e1277c388ac80969800000000001976a914b97ffebd27652dd3cc46107241e2923280b925b588acc7c24400",
 "input_total_sats": null,
 "locktime": 4506311,
 "output_total_sats": 19996685,
 "size": 373,
 "source": "mazad",
 "time": 1796341812,
 "txid": "<txid 4dc69f8186dac97d>",
 "version": 1,
 "vin": [
  {
   "addresses": [],
   "coinbase": false,
   "txid": "<hex64 031b40dc6be4a24e>",
   "value_sats": null,
   "vout": 0
  },
  {
   "addresses": [],
   "coinbase": false,
   "txid": "<hex64 031b40dc6be4a24e>",
   "value_sats": null,
   "vout": 1
  }
 ],
 "vout": [
  {
   "addresses": [
    
 … (truncated; the full answer is in the private transcript)
```

### `get_wallet_info`

request:
```json
{
 "id": 13,
 "jsonrpc": "2.0",
 "method": "tools/call",
 "params": {
  "arguments": {},
  "name": "get_wallet_info"
 }
}
```
response: `ok: True`
```json
{
 "accounts": {
  "": -109795848143,
  "imp_test": 0,
  "maza-mcp-demo": 10000000,
  "mazapay-bridge": 1144999932328,
  "mazapay-check": 0,
  "mazapay:checkout-page": 0,
  "mazapay:e2e-live-2026-11-15": 81366000000,
  "mazapay:order": 0,
  "mazapay:uri-flip-verify": 0,
  "mobile-play": 33009778700,
  "r10-live-evidence": 0,
  "r8-live-evidence": 10000000,
  "roundtrip-test": 0,
  "xcheck": 0
 },
 "addresses": [
  {
   "account": "mazapay-bridge",
   "address": "<address b01c6c419222eae5>",
   "balance_sats": 1000000000000
  },
  {
   "account": "mazapay:e2e-live-2026-11-15",
   "address": "<address 7af08f529ca91c29>",
   "balance_sats": 81366000000
  },
  {
   "account": null,
   "address": "<address 43dc9498ff834f0e>",
   "balance_sats": 63633930068
  },
  {
   "account": null,
   "address": "<address 4f814424cf978952>",
   "balance_sats": 4579936132
  },
  {
   "account": "",
   "address": "<address 069384981be0ea76>",
   "balance_sats": 149990000
  },
  {
   "account": "",
   "address": "<address e751c35b040f3f5c>",
   "balance_sats": 50000000
  },
  {
   "account": "",
   "address": "<address 8d1eae1909fbfe77>",
   "balance_sats": 30000000
  },
  {
   "account": "",
   "address": "<address e8aa93ddcc434e91>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address": "<address c7862dc899250f26>",
   "balance_sats": 10000000
  },
  {
   "account": "",
   "address"
 … (truncated; the full answer is in the private transcript)
```
