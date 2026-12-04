# The session, as requests and responses (identifiers committed)

Every request is the JSON-RPC object the client wrote to the server's stdin; every response is
what the server wrote back. Arguments and answers are shown with identifiers replaced by their
sha256 commitments, and the raw transaction hex is omitted (it encodes the payee and the change
address). Text that is the server's own wording is unchanged.

## 1. `node rpc getblockchaininfo`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "getblockchaininfo", "params": []}
```

Answer (trimmed): `{"chain": "main", "blocks": 4506059, "bestblockhash": "0000000000000026a5944f23404f274c14005e6b09106985d0281cddead849f6", "initialblockdownload": false}`

## 2. `node rpc getwalletinfo`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "getwalletinfo", "params": []}
```

Answer (trimmed): `{"walletname": "wallet.dat", "walletversion": 159900, "balance": 11495.998662, "unconfirmed_balance": 0.0, "immature_balance": 0.0, "txcount": 14, "keypoololdest": 1794710180, "keypoolsize": 999, "keypoolsize_hd_internal": 1000, "paytxfee": 0.0, "hdmasterkeyid": "<omitted: wallet-identifying>"}`

## 3. `node rpc getnewaddress`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "getnewaddress", "params": [""]}
```

Answer (trimmed): `"<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>"`

## 4. `node rpc validateaddress`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "validateaddress", "params": ["<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>"]}
```

Answer (trimmed): `{"isvalid": true, "address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", "scriptPubKey": "<omitted: wallet-identifying>", "ismine": true, "iswatchonly": false, "isscript": false, "iswitness": false, "pubkey": "<omitted: wallet-identifying>", "iscompressed": true, "account": "", "timestamp": 1794710179, "hdkeypath": "<omitted: wallet-identifying>", "hdmasterkeyid": "<omitted: wallet-identifying>"}`

## 5. `node rpc getaddressesbyaccount`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "getaddressesbyaccount", "params": [""]}
```

Answer (trimmed): `"<the wallet's own address list: 102 entries; the payee is one of them>"`

## 6. `node rpc listaddressgroupings`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "listaddressgroupings", "params": []}
```

Answer (trimmed): `"<17 groupings, 22 addresses; every address is committed>"`

## 7. `node rpc getreceivedbyaddress`

A direct node call through the tap (used to obtain and prove the payee):

```json
{"jsonrpc": "1.0", "id": 0, "method": "getreceivedbyaddress", "params": ["<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", 0]}
```

Answer (trimmed): `0.0`

## 8. `get_status`

Request:

```json
{"method": "tools/call", "params": {"name": "get_status", "arguments": {}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "server": {
  "name": "maza-mcp",
  "version": "0.1.0",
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
  "state_dir": "<private path>"
 },
 "chain": {
  "chain": "main",
  "simulated": false,
  "height": 4506059,
  "headers": 4506059,
  "tip_hash": "0000000000000026a5944f23404f274c14005e6b09106985d0281cddead849f6",
  "ibd": false,
  "progress": 0.9999998046368488,
  "difficulty": 60012140.50387732,
  "size_on_disk": 3439907274,
  "pruned": false,
  "softforks": {
   "csv": "active",
   "segwit": "active",
   "minotaurx_and_hive_1_2": "active"
  },
  "warnings": [],
  "source": "mazad",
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
   "transactions": 2,
   "bytes": 860,
   "min_fee_per_kb_sats": 1000
  },
  "uptime_s": 123627,
  "wallet_loaded": true
 },
 "chain_error": null,
 "limits": {
  "send_enabled": true,
  "send_simulated": false,
  "broadcast_enabled": false,
  "confirm_required": true,
  "simulated": false,
  "coin_scope": "wallet",
  "spend_from": [],
  "allow_to": [
   "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>"
  ],
  "currency": "usd",
  "limits_source": "configured",
  "limits_adjusted_at": null,
  "limits_adjustable": true,
  "limits_error": null,
  "max_send_maza": "0.15000126",
  "max_daily_maza": "0.15000126",
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651",
  "spent_today_maza": "0.00000000",
  "remaining_today_maza": "0.15000126",
  "spent_today_usd": "0.00000000",
  "remaining_today_usd": "0.00023651",
  "txs_today": 0,
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "price": {
   "usd": "0.00157672",
   "source": "freixlite",
   "pair": "MAZA_LTC",
   "last": "0.00003967",
   "quote": "LTC",
   "quote_usd": "39.74582778",
   "updated_at": 1796327063,
   "age_s": 3,
   "stale": false
  },
  "price_reason": null,
  "ledger": {
   "state_file": "<private path>",
   "load_error": null,
   "write_error": null,
   "persisted": true
  }
 },
 "tools": {
  "info": [
   "get_status"
  ],
  "convert": [
   "parse_amount",
   "inspect_address",
   "parse_uri",
   "make_uri",
   "convert",
   "get_price"
  ],
  "read": [
   "get_block",
   "get_transaction",
   "get_address"
  ],
  "search": [
   "search"
  ],
  "proof": [
   "get_merkle_proof"
  ],
  "verify": [
   "verify_merkle_proof"
  ],
  "wallet": [
   "get_wallet_info",
   "get_new_address",
   "list_transactions",
   "list_utxos"
  ],
  "spend": [
   "preview_send",
   "send"
  ],
  "limits": [
   "set_spend_limits"
  ]
 },
 "warnings": [
  "Spending is enabled with the WHOLE wallet balance in scope. Set MAZA_MCP_SPEND_FROM to restrict send to named addresses."
 ],
 "money": {
  "unit": "MAZA",
  "sats_per_maza": 100000000,
  "max_supply_maza": "2400000000",
  "arguments": "amount_maza: decimal string, at most 8 places",
  "results": "*_sats are integers; *_maza are decimal strings"
 }
}
```

## 9. `get_price`

Request:

```json
{"method": "tools/call", "params": {"name": "get_price", "arguments": {}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "price": {
  "usd": "0.00157672",
  "source": "freixlite",
  "pair": "MAZA_LTC",
  "last": "0.00003967",
  "quote": "LTC",
  "quote_usd": "39.74582778",
  "updated_at": 1796327063,
  "age_s": 3,
  "stale": false
 },
 "attempts": [
  "freixlite:ok",
  "coinmarketcap:ok"
 ],
 "note": "Indicative. No fee and no payment amount comes from this price. When the limits are stated in dollars they are converted at it each time a payment is checked (get_status > limits shows the price in force). A price older than 15 minutes is not converted at: the limits cannot be applied until a fresh one is held."
}
```

## 10. `get_wallet_info`

Request:

```json
{"method": "tools/call", "params": {"name": "get_wallet_info", "arguments": {}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "wallet_loaded": true,
 "wallet_name": "wallet.dat",
 "simulated": false,
 "balance_sats": 1149599866200,
 "unconfirmed_balance_sats": 0,
 "immature_balance_sats": 0,
 "tx_count": 14,
 "keypool_size": 999,
 "encrypted": false,
 "unlocked": true,
 "multi_account": true,
 "utxo_count": null,
 "source": "mazad",
 "balance_maza": "11495.99866200",
 "unconfirmed_balance_maza": "0.00000000",
 "warnings": [
  "The wallet holds several accounts. Without MAZA_MCP_SPEND_FROM, send may take coins from any of them.",
  "send may spend the WHOLE wallet balance (no MAZA_MCP_SPEND_FROM)."
 ],
 "note": "Balances here are this node's wallet only. For any other address use get_address.",
 "addresses": "<22 address rows; the payee's row is committed separately>",
 "accounts": "<13 accounts; their names and balances are the operator's and are withheld>"
}
```

## 11. `set_spend_limits`

Request:

```json
{"method": "tools/call", "params": {"name": "set_spend_limits", "arguments": {"max_send_usd": "0.00023651", "max_daily_usd": "0.00023651"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "currency": "usd",
 "before": {
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651"
 },
 "after": {
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651"
 },
 "in_coins": {
  "max_send_maza": "0.15000126",
  "max_daily_maza": "0.15000126",
  "at_price_usd": "0.00157672",
  "price_source": "freixlite",
  "price_age_s": 5,
  "price_stale": false
 },
 "raised": false,
 "changed_at": 1796327068,
 "takes_effect": "now: the next payment is checked against these limits",
 "limits_error": null,
 "text": "Spend limits changed: per payment $0.00023651 -> $0.00023651, per day $0.00023651 -> $0.00023651. That is 0.15000126 MAZA / 0.15000126 MAZA at $0.00157672 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.00023651 -> $0.00023651, per day $0.00023651 -> $0.00023651. That is 0.15000126 MAZA / 0.15000126 MAZA at $0.00157672 per MAZA."
}
```

## 12. `get_status`

Request:

```json
{"method": "tools/call", "params": {"name": "get_status", "arguments": {}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "server": {
  "name": "maza-mcp",
  "version": "0.1.0",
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
  "state_dir": "<private path>"
 },
 "chain": {
  "chain": "main",
  "simulated": false,
  "height": 4506059,
  "headers": 4506059,
  "tip_hash": "0000000000000026a5944f23404f274c14005e6b09106985d0281cddead849f6",
  "ibd": false,
  "progress": 0.9999997906823409,
  "difficulty": 60012140.50387732,
  "size_on_disk": 3439907274,
  "pruned": false,
  "softforks": {
   "csv": "active",
   "segwit": "active",
   "minotaurx_and_hive_1_2": "active"
  },
  "warnings": [],
  "source": "mazad",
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
   "transactions": 2,
   "bytes": 860,
   "min_fee_per_kb_sats": 1000
  },
  "uptime_s": 123633,
  "wallet_loaded": true
 },
 "chain_error": null,
 "limits": {
  "send_enabled": true,
  "send_simulated": false,
  "broadcast_enabled": false,
  "confirm_required": true,
  "simulated": false,
  "coin_scope": "wallet",
  "spend_from": [],
  "allow_to": [
   "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>"
  ],
  "currency": "usd",
  "limits_source": "stored",
  "limits_adjusted_at": 1796327068,
  "limits_adjustable": true,
  "limits_error": null,
  "max_send_maza": "0.15000126",
  "max_daily_maza": "0.15000126",
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651",
  "spent_today_maza": "0.00000000",
  "remaining_today_maza": "0.15000126",
  "spent_today_usd": "0.00000000",
  "remaining_today_usd": "0.00023651",
  "txs_today": 0,
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "price": {
   "usd": "0.00157672",
   "source": "freixlite",
   "pair": "MAZA_LTC",
   "last": "0.00003967",
   "quote": "LTC",
   "quote_usd": "39.74582778",
   "updated_at": 1796327063,
   "age_s": 8,
   "stale": false
  },
  "price_reason": null,
  "ledger": {
   "state_file": "<private path>",
   "load_error": null,
   "write_error": null,
   "persisted": true
  }
 },
 "tools": {
  "info": [
   "get_status"
  ],
  "convert": [
   "parse_amount",
   "inspect_address",
   "parse_uri",
   "make_uri",
   "convert",
   "get_price"
  ],
  "read": [
   "get_block",
   "get_transaction",
   "get_address"
  ],
  "search": [
   "search"
  ],
  "proof": [
   "get_merkle_proof"
  ],
  "verify": [
   "verify_merkle_proof"
  ],
  "wallet": [
   "get_wallet_info",
   "get_new_address",
   "list_transactions",
   "list_utxos"
  ],
  "spend": [
   "preview_send",
   "send"
  ],
  "limits": [
   "set_spend_limits"
  ]
 },
 "warnings": [
  "Spending is enabled with the WHOLE wallet balance in scope. Set MAZA_MCP_SPEND_FROM to restrict send to named addresses."
 ],
 "money": {
  "unit": "MAZA",
  "sats_per_maza": 100000000,
  "max_supply_maza": "2400000000",
  "arguments": "amount_maza: decimal string, at most 8 places",
  "results": "*_sats are integers; *_maza are decimal strings"
 }
}
```

## 13. `preview_send`

Request:

```json
{"method": "tools/call", "params": {"name": "preview_send", "arguments": {"to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", "amount_maza": "0.1", "idempotency_key": "r9-live-pay-0001", "note": "r9 same-wallet evidence"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "allowed": true,
 "blocking": [],
 "warnings": [],
 "to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>",
 "amount_sats": 10000000,
 "amount_maza": "0.10000000",
 "amount_maza_short": "0.10",
 "estimate": {
  "sat_per_kb": 4435,
  "target_blocks": 6,
  "typical_size_bytes": 374,
  "fee_sats": 1658,
  "fee_reason": "estimate",
  "max_fee_sats": 10000000,
  "stale": false,
  "fee_maza_short": "0.00001658"
 },
 "needed_sats": 10001658,
 "spendable_sats": 1149599866200,
 "spendable_maza_short": "11495.998662",
 "coin_scope": "wallet",
 "limits": {
  "amount_maza": "0.10000000",
  "max_send_maza": "0.15000126",
  "max_daily_maza": "0.15000126",
  "spent_today_maza": "0.00000000",
  "remaining_today_maza": "0.15000126",
  "txs_today": 0,
  "within_per_tx_cap": true,
  "within_daily_cap": true,
  "state_file_ok": true
 },
 "already_used": null,
 "simulated": false,
 "confirm_required": true,
 "next": "Call send with the same to_address, amount_maza, idempotency_key and note. Pass the preview_token.",
 "preview_token": "<token sha256 3352ed59e316fd078b7990a7987a610aae15424f218034c1905b66da6cb394a5>"
}
```

## 14. `send`

Request:

```json
{"method": "tools/call", "params": {"name": "send", "arguments": {"to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", "amount_maza": "0.1", "idempotency_key": "r9-live-pay-0001", "note": "r9 same-wallet evidence", "preview_token": "<token sha256 3352ed59e316fd078b7990a7987a610aae15424f218034c1905b66da6cb394a5>"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "txid": "<txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33>",
 "amount_sats": 10000000,
 "fee_sats": 1658,
 "inputs_used": null,
 "change_sats": null,
 "confirmations": 0,
 "coin_scope": "wallet-default",
 "source": "mazad",
 "simulated": false,
 "replayed": false,
 "limits_after": {
  "spent_today_maza": "0.10000000",
  "txs_today": 1,
  "remaining_today_maza": "0.05000126",
  "spent_today_usd": "0.00015768",
  "remaining_today_usd": "0.00007883"
 },
 "fee_maza_short": "0.00001658",
 "explorer_url": null,
 "amount_maza_short": "0.10",
 "to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>",
 "note": "Broadcast to the network. Confirmations arrive as blocks are mined; watch with get_transaction or get_address."
}
```

## 15. `get_wallet_info`

Request:

```json
{"method": "tools/call", "params": {"name": "get_wallet_info", "arguments": {}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "wallet_loaded": true,
 "wallet_name": "wallet.dat",
 "simulated": false,
 "balance_sats": 1149599864542,
 "unconfirmed_balance_sats": 0,
 "immature_balance_sats": 0,
 "tx_count": 15,
 "keypool_size": 1000,
 "encrypted": false,
 "unlocked": true,
 "multi_account": true,
 "utxo_count": null,
 "source": "mazad",
 "balance_maza": "11495.99864542",
 "unconfirmed_balance_maza": "0.00000000",
 "warnings": [
  "The wallet holds several accounts. Without MAZA_MCP_SPEND_FROM, send may take coins from any of them.",
  "send may spend the WHOLE wallet balance (no MAZA_MCP_SPEND_FROM)."
 ],
 "note": "Balances here are this node's wallet only. For any other address use get_address.",
 "addresses": "<24 address rows; the payee's row is committed separately>",
 "accounts": "<13 accounts; their names and balances are the operator's and are withheld>"
}
```

## 16. `send`

Request:

```json
{"method": "tools/call", "params": {"name": "send", "arguments": {"to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", "amount_maza": "0.1", "idempotency_key": "r9-live-pay-0001", "note": "r9 same-wallet evidence"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "replayed": true,
 "txid": "<txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33>",
 "amount_sats": 10000000,
 "amount_maza": "0.10000000",
 "to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>",
 "simulated": false,
 "amount_maza_short": "0.10",
 "note": "Replayed from the ledger: nothing was sent again."
}
```

## 17. `set_spend_limits`

Request:

```json
{"method": "tools/call", "params": {"name": "set_spend_limits", "arguments": {"max_send_usd": "0.02", "max_daily_usd": "0.02"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "currency": "usd",
 "before": {
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651"
 },
 "after": {
  "max_send_usd": "0.02000000",
  "max_daily_usd": "0.02000000"
 },
 "in_coins": {
  "max_send_maza": "12.68456035",
  "max_daily_maza": "12.68456035",
  "at_price_usd": "0.00157672",
  "price_source": "freixlite",
  "price_age_s": 14,
  "price_stale": false
 },
 "raised": true,
 "changed_at": 1796327077,
 "takes_effect": "now: the next payment is checked against these limits",
 "limits_error": null,
 "text": "Spend limits changed: per payment $0.00023651 -> $0.02, per day $0.00023651 -> $0.02. That is 12.68456035 MAZA / 12.68456035 MAZA at $0.00157672 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.00023651 -> $0.02, per day $0.00023651 -> $0.02. That is 12.68456035 MAZA / 12.68456035 MAZA at $0.00157672 per MAZA."
}
```

## 18. `preview_send`

Request:

```json
{"method": "tools/call", "params": {"name": "preview_send", "arguments": {"to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", "amount_maza": "0.5", "idempotency_key": "r9-live-cap-0002", "note": "r9 cap probe"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "allowed": true,
 "blocking": [],
 "warnings": [],
 "to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>",
 "amount_sats": 50000000,
 "amount_maza": "0.50000000",
 "amount_maza_short": "0.50",
 "estimate": {
  "sat_per_kb": 4435,
  "target_blocks": 6,
  "typical_size_bytes": 374,
  "fee_sats": 1658,
  "fee_reason": "estimate",
  "max_fee_sats": 10000000,
  "stale": false,
  "fee_maza_short": "0.00001658"
 },
 "needed_sats": 50001658,
 "spendable_sats": 1149599864542,
 "spendable_maza_short": "11495.99864542",
 "coin_scope": "wallet",
 "limits": {
  "amount_maza": "0.50000000",
  "max_send_maza": "12.68456035",
  "max_daily_maza": "12.68456035",
  "spent_today_maza": "0.10000000",
  "remaining_today_maza": "12.58456035",
  "txs_today": 1,
  "within_per_tx_cap": true,
  "within_daily_cap": true,
  "state_file_ok": true
 },
 "already_used": null,
 "simulated": false,
 "confirm_required": true,
 "next": "Call send with the same to_address, amount_maza, idempotency_key and note. Pass the preview_token.",
 "preview_token": "<token sha256 148f6465634251f2325ae50aeeed39b167fdf48af18127cb434bcf1bc9391c97>"
}
```

## 19. `set_spend_limits`

Request:

```json
{"method": "tools/call", "params": {"name": "set_spend_limits", "arguments": {"max_send_usd": "0.00023651", "max_daily_usd": "0.00023651"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "currency": "usd",
 "before": {
  "max_send_usd": "0.02000000",
  "max_daily_usd": "0.02000000"
 },
 "after": {
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651"
 },
 "in_coins": {
  "max_send_maza": "0.15000126",
  "max_daily_maza": "0.15000126",
  "at_price_usd": "0.00157672",
  "price_source": "freixlite",
  "price_age_s": 18,
  "price_stale": false
 },
 "raised": false,
 "changed_at": 1796327081,
 "takes_effect": "now: the next payment is checked against these limits",
 "limits_error": null,
 "text": "Spend limits changed: per payment $0.02 -> $0.00023651, per day $0.02 -> $0.00023651. That is 0.15000126 MAZA / 0.15000126 MAZA at $0.00157672 per MAZA.",
 "text_hint": "Tell the person who asked: Spend limits changed: per payment $0.02 -> $0.00023651, per day $0.02 -> $0.00023651. That is 0.15000126 MAZA / 0.15000126 MAZA at $0.00157672 per MAZA."
}
```

## 20. `get_status`

Request:

```json
{"method": "tools/call", "params": {"name": "get_status", "arguments": {}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "server": {
  "name": "maza-mcp",
  "version": "0.1.0",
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
  "state_dir": "<private path>"
 },
 "chain": {
  "chain": "main",
  "simulated": false,
  "height": 4506060,
  "headers": 4506060,
  "tip_hash": "2f55a5395adac357659bebc456192688614d0008360c05e283d68f12f78e363a",
  "ibd": false,
  "progress": 0.9999999674394845,
  "difficulty": 60012140.50387732,
  "size_on_disk": 3439908742,
  "pruned": false,
  "softforks": {
   "csv": "active",
   "segwit": "active",
   "minotaurx_and_hive_1_2": "active"
  },
  "warnings": [],
  "source": "mazad",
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
   "transactions": 1,
   "bytes": 372,
   "min_fee_per_kb_sats": 1000
  },
  "uptime_s": 123645,
  "wallet_loaded": true
 },
 "chain_error": null,
 "limits": {
  "send_enabled": true,
  "send_simulated": false,
  "broadcast_enabled": false,
  "confirm_required": true,
  "simulated": false,
  "coin_scope": "wallet",
  "spend_from": [],
  "allow_to": [
   "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>"
  ],
  "currency": "usd",
  "limits_source": "stored",
  "limits_adjusted_at": 1796327081,
  "limits_adjustable": true,
  "limits_error": null,
  "max_send_maza": "0.15000126",
  "max_daily_maza": "0.15000126",
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651",
  "spent_today_maza": "0.10000000",
  "remaining_today_maza": "0.05000126",
  "spent_today_usd": "0.00015768",
  "remaining_today_usd": "0.00007883",
  "txs_today": 1,
  "daily_cap_resets": "00:00 UTC",
  "idempotency_ttl_s": 86400,
  "price": {
   "usd": "0.00157672",
   "source": "freixlite",
   "pair": "MAZA_LTC",
   "last": "0.00003967",
   "quote": "LTC",
   "quote_usd": "39.74582778",
   "updated_at": 1796327063,
   "age_s": 21,
   "stale": false
  },
  "price_reason": null,
  "ledger": {
   "state_file": "<private path>",
   "load_error": null,
   "write_error": null,
   "persisted": true
  }
 },
 "tools": {
  "info": [
   "get_status"
  ],
  "convert": [
   "parse_amount",
   "inspect_address",
   "parse_uri",
   "make_uri",
   "convert",
   "get_price"
  ],
  "read": [
   "get_block",
   "get_transaction",
   "get_address"
  ],
  "search": [
   "search"
  ],
  "proof": [
   "get_merkle_proof"
  ],
  "verify": [
   "verify_merkle_proof"
  ],
  "wallet": [
   "get_wallet_info",
   "get_new_address",
   "list_transactions",
   "list_utxos"
  ],
  "spend": [
   "preview_send",
   "send"
  ],
  "limits": [
   "set_spend_limits"
  ]
 },
 "warnings": [
  "Spending is enabled with the WHOLE wallet balance in scope. Set MAZA_MCP_SPEND_FROM to restrict send to named addresses."
 ],
 "money": {
  "unit": "MAZA",
  "sats_per_maza": 100000000,
  "max_supply_maza": "2400000000",
  "arguments": "amount_maza: decimal string, at most 8 places",
  "results": "*_sats are integers; *_maza are decimal strings"
 }
}
```

## 21. `send`

Request:

```json
{"method": "tools/call", "params": {"name": "send", "arguments": {"to_address": "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>", "amount_maza": "0.5", "idempotency_key": "r9-live-cap-0002", "note": "r9 cap probe", "preview_token": "<token sha256 148f6465634251f2325ae50aeeed39b167fdf48af18127cb434bcf1bc9391c97>"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "code": "cap_exceeded",
 "message": "This payment is above the per-transaction cap on this server. This server's limit is 0.00023651 USD (0.15000126 MAZA at 0.00157672 USD per MAZA).",
 "details": {
  "amount_maza": "0.50000000",
  "max_send_maza": "0.15000126",
  "limits_currency": "usd",
  "max_send_usd": "0.00023651",
  "max_daily_usd": "0.00023651",
  "at_price_usd": "0.00157672"
 }
}
```

## 22. `get_transaction`

Request:

```json
{"method": "tools/call", "params": {"name": "get_transaction", "arguments": {"txid": "<txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33>"}}}
```

Response (`structuredContent`, the server's envelope):

```json
{
 "txid": "<txid sha256 031b40dc6be4a24e7c16e9c6f3a58a4c27570927c7c3f07fdbf58a60fb612a33>",
 "height": null,
 "confirmations": null,
 "blockhash": null,
 "blocktime": null,
 "time": null,
 "size": 372,
 "vsize": 372,
 "locktime": 4506060,
 "version": 1,
 "vout": [
  {
   "n": 0,
   "value_sats": 10000000,
   "script_type": "pubkeyhash",
   "addresses": [
    "<payee sha256 eb4e8f52a8d7ebe6720c26ca14ea95d69e47cd84572cd43bf2206e7e3785c099>"
   ]
  },
  {
   "n": 1,
   "value_sats": 9998342,
   "script_type": "pubkeyhash",
   "addresses": [
    "<address sha256 b641dcec7f537f5af069ea6af06d7173515278274fa4b920bd2adacfb3220c8c>"
   ]
  }
 ],
 "input_total_sats": 20000000,
 "output_total_sats": 19998342,
 "fee_sats": 1658,
 "source": "mazad",
 "explorer_url": null,
 "vin": "<2 inputs, committed in the transaction figures>"
}
```
