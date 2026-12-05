# PATH B — the relay path, run by the 0.1.2 bytes

A transaction signed OUTSIDE the server is handed to `broadcast_tx`. First one whose
payee is deliberately off the allow-list is offered and must be refused before the node
is asked; then the real one is relayed. Identifiers are sha256 commitments.

## get_status  (1.974s)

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

```json
{
  "id": 10,
  "jsonrpc": "2.0",
  "result": {
    "content": [
      {
        "text": "{\"ok\":true,\"tool\":\"get_status\",\"simulated\":false,\"sats_per_maza\":100000000,\"result\":{\"server\":{\"name\":\"maza-mcp\",\"version\":\"0.1.2\",\"mode\":\"rpc\",\"network\":\"main\",\"backends\":[\"mazad\"],\"capabilities\":[\"admin\",\"proof\",\"read\",\"search\",\"spend\",\"wallet\"],\"state_dir\":null},\"chain\":{\"chain\":\"main\",\"simulated\":false,\"height\":4507867,\"headers\":4507867,\"tip_hash\":\"sha256 f9244ff61871acc3282afdf48f71aeca98cfb215067f982a75871326b145697d\",\"ibd\":false,\"progress\":0.999999651335231,\"difficulty\":71893997.9865949,\"size_on_disk\":3442438027,\"pruned\":false,\"softforks\":{\"csv\":\"active\",\"segwit\":\"active\",\"minotaurx_and_hive_1_2\":\"active\"},\"warnings\":[],\"source\":\"mazad\",\"node\":{\"version\":160400,\"subversion\":\"/MazaCore:0.16.4/\",\"protocol_version\":70015,\"connections\":8,\"network_active\":true,\"relay_fee_per_kb_sats\":1000,\"time_offset\":0,\"warnings\":[]},\"mempool\":{\"transactions\":3,\"bytes\":677,\"min_fee_per_kb_sats\":1000},\"uptime_s\":77982,\"wallet_loaded\":true},\"chain_error\":null,\"limits\":{\"send_enabled\":false,\"send_simulated\":false,\"broadcast_enabled\":true,\"confirm_required\":false,\"simulated\":false,\"coin_scope\":null,\"spend_from\":[],\"allow_to\":[\"sha256 541871afba34d8bed017722eaad2d8a608b036617e3095453f717a8f6ff032e3\",\"sha256 4f814424cf97895210ec98f8e7f475e93c9a6b7fba86fa0aa1cb606a32cd46b4\"],\"currency\":\"maza\",\"limits_source\":\"configured\",\"limits_adjusted_at\":null,\"limits_adjustable\":true,\"limits_error\":null,\"max_send_maza\":\"2000\",\"max_daily_maza\":\"5000\",\"max_send_usd\":null,\"max_daily_usd\":null,\"spent_today_maza\":\"0.19949018\",\"remaining_today_maza\":\"4999.80050982\",\"spent_today_usd\":null,\"remaining_today_usd\":null,\"txs_today\":2,\"daily_cap_resets\":\"00:00 UTC\",\"idempotency_ttl_s\":86400,\"price\":null,\"price_reason\":null,\"ledger\":{\"state_file\":\"/root/.hermes/cache/scratch/mcp-demo/paths-012/state-b/state.json\",\"load_error\":null,\"write_error\":null,\"persisted\":true}},\"tools\":{\"info\":[\"get_status\"],\"convert\":[\"parse_amount\",\"inspect_address\",\"parse_uri\",\"make_uri\",\"convert\",\"get_price\"],\"read\":[\"get_block\",\"get_transaction\",\"get_address\"],\"search\":[\"search\"],\"proof\":[\"get_merkle_proof\"],\"verify\":[\"verify_merkle_proof\"],\"wallet\":[\"get_wallet_info\",\"get_new_address\",\"list_transactions\",\"list_utxos\"],\"broadcast\":[\"broadcast_tx\"],\"limits\":[\"set_spend_limits\"]},\"warnings\":[\"Payees are pinned (MAZA_MCP_ALLOW_TO) and broadcasting is on (MAZA_MCP_ALLOW_BROADCAST): a broadcast_tx's outputs are checked against the list too, change included, and its gross value still counts against the caps.\"],\"money\":{\"unit\":\"MAZA\",\"sats_per_maza\":100000000,\"max_supply_maza\":\"2400000000\",\"arguments\":\"amount_maza: decimal string, at most 8 places\",\"results\":\"*_sats are integers; *_maza are decimal strings\"}},\"text\":\"Chain main at height 4507867, 19 tool(s) enabled. Limits: send off\"}",
        "type": "text"
      }
    ],
    "isError": false
  }
}
```

## broadcast_tx  (0.001s)

```json
{
  "id": 11,
  "jsonrpc": "2.0",
  "method": "tools/call",
  "params": {
    "arguments": {
      "raw_tx_hex": "01000000019e85057e3a32f419fb6c7d17ca1775bbe3dac3d7a3c538b93349b7195f66bcd3010000006a473044022012559a78c6210ab366361be870fccdcc2b6fdccb6ac062f6bcfb7707256afb9b0220190de64ece9657a950b173581d25a2f90030891200aaca23496b62870db7ab8c0121039821acaf1fc9ade214a696e50c7b6154149ace45e4482ef7c93dc0cfcad4c9f2ffffffff0210270000000000001976a91484cf4b8b80898121f463d8d2a6e254657c478c0b88ac8a1cfc10010000001976a914f0ab98921068819db6475849039c2b920922a54488ac00000000"
    },
    "name": "broadcast_tx"
  }
}
```

```json
{
  "id": 11,
  "jsonrpc": "2.0",
  "result": {
    "content": [
      {
        "text": "{\"ok\":false,\"tool\":\"broadcast_tx\",\"simulated\":false,\"sats_per_maza\":100000000,\"error\":{\"code\":\"broadcast_payee_not_allowed\",\"message\":\"The operator listed which addresses this server may pay (MAZA_MCP_ALLOW_TO), and this transaction pays at least one address that is not one of them (change included). Nothing was relayed. Ask the operator to add the address first.\",\"details\":{\"unlisted_payees\":1}},\"text\":\"broadcast_tx failed: broadcast_payee_not_allowed - The operator listed which addresses this server may pay (MAZA_MCP_ALLOW_TO), and this transaction pays at least one address that is not one of them (change included). Nothing was relayed. Ask the operator to add the address first.\"}",
        "type": "text"
      }
    ],
    "isError": true
  }
}
```

## broadcast_tx  (0.616s)

```json
{
  "id": 12,
  "jsonrpc": "2.0",
  "method": "tools/call",
  "params": {
    "arguments": {
      "raw_tx_hex": "01000000019e85057e3a32f419fb6c7d17ca1775bbe3dac3d7a3c538b93349b7195f66bcd3010000006a47304402203331ce3ea67271af5d843dee7a93b9223c094b7cf6ddac867eced17b42b3af5b022074227b9893f5964060515566ddd79f3b0e0d290786d4e3a5d1c2f39af60fa1720121039821acaf1fc9ade214a696e50c7b6154149ace45e4482ef7c93dc0cfcad4c9f2ffffffff0210270000000000001976a914eff92ce568d1ed4c887ecbb7b3997899511409c488ac8a1cfc10010000001976a914f0ab98921068819db6475849039c2b920922a54488ac00000000"
    },
    "name": "broadcast_tx"
  }
}
```

```json
{
  "id": 12,
  "jsonrpc": "2.0",
  "result": {
    "content": [
      {
        "text": "{\"ok\":true,\"tool\":\"broadcast_tx\",\"simulated\":false,\"sats_per_maza\":100000000,\"result\":{\"txid\":\"sha256 f3bb36828c410f9824c2f56dd69666c193f890fca13d516f520287b0289f9015\",\"simulated\":false,\"replayed\":false,\"transaction\":{\"version\":1,\"locktime\":0,\"has_witness\":false,\"n_inputs\":1,\"size\":225,\"outputs\":[{\"n\":0,\"value_sats\":10000,\"script_type\":\"p2pkh\",\"address\":\"sha256 541871afba34d8bed017722eaad2d8a608b036617e3095453f717a8f6ff032e3\",\"amount_maza_short\":\"0.0001\"},{\"n\":1,\"value_sats\":4579925130,\"script_type\":\"p2pkh\",\"address\":\"sha256 4f814424cf97895210ec98f8e7f475e93c9a6b7fba86fa0aa1cb606a32cd46b4\",\"amount_maza_short\":\"45.7992513\"}],\"output_total_sats\":4579935130,\"output_total_maza_short\":\"45.7993513\",\"capped_on\":\"output_total_sats (gross, change included)\"},\"limits_after\":{\"spent_today_maza\":\"45.99884148\",\"txs_today\":3,\"remaining_today_maza\":\"4954.00115852\"},\"explorer_url\":null,\"amount_sats\":4579935130,\"amount_maza_short\":\"45.7993513\",\"to_addresses\":[\"sha256 541871afba34d8bed017722eaad2d8a608b036617e3095453f717a8f6ff032e3\",\"sha256 4f814424cf97895210ec98f8e7f475e93c9a6b7fba86fa0aa1cb606a32cd46b4\"]},\"text\":\"Broadcast a signed transaction with 45.7993513 MAZA in outputs. tx sha256 f3bb36828c410f9824c2f56dd69666c193f890fca13d516f520287b0289f9015, unconfirmed.\"}",
        "type": "text"
      }
    ],
    "isError": false
  }
}
```
