# Path A — the restricted-coin spend, built by the server

The server's own audit log for the run (one line per tool call, `MAZA_MCP_AUDIT=1`), with the
transaction id shown here as its commitment:

```json
{"args":{},"error":null,"ok":true,"to":"","tool":"get_status","ts":"2026-12-05T02:06:33Z"}
{"amount_sats":10000,"args":{"amount_maza":"0.0001","idempotency_key":"r12a-1796436388","to_address":"sha256 2a573cd37c57c410c8a695ad59e92b773c95adf4c676825fb02d8864ef4c39ef"},"error":null,"ok":true,"to":"sha256 2a573cd37c57c410c8a695ad59e92b773c95adf4c676825fb02d8864ef4c39ef","tool":"preview_send","ts":"2026-12-05T02:06:34Z"}
{"amount_sats":10000,"args":{"amount_maza":"0.0001","idempotency_key":"r12a-1796436388","preview_token":"<redacted:88 chars>","to_address":"sha256 2a573cd37c57c410c8a695ad59e92b773c95adf4c676825fb02d8864ef4c39ef"},"error":null,"ok":true,"to":"sha256 2a573cd37c57c410c8a695ad59e92b773c95adf4c676825fb02d8864ef4c39ef","tool":"send","ts":"2026-12-05T02:06:37Z","txid":"sha256 8320e93b4bddad8e89afd1362586037f456c91c348fca284a7101810926c367a"}
{"amount_sats":10000,"args":{"amount_maza":"0.0001","idempotency_key":"r12a-1796436388","to_address":"sha256 2a573cd37c57c410c8a695ad59e92b773c95adf4c676825fb02d8864ef4c39ef"},"error":null,"ok":true,"to":"sha256 2a573cd37c57c410c8a695ad59e92b773c95adf4c676825fb02d8864ef4c39ef","tool":"send","ts":"2026-12-05T02:06:37Z","txid":"sha256 8320e93b4bddad8e89afd1362586037f456c91c348fca284a7101810926c367a"}
```

- `preview_send` returned `allowed: true` with **no blocking reasons**, `coin_scope:
  "restricted to 1 address(es)"`, `spendable_sats: 9951022`, `needed_sats: 11659`.
- `send` returned `ok: true` — `fee_sats: 1002`, `change_sats: 9940020`, `inputs_used: 1`, and the
  transaction `sha256 sha256 e2238f38dcfe2c27ce132ba7e4e9f022345bb0cfe3a4ec8acca4667ae4594120`.
- The fourth line is the **replay**: the same idempotency key, answered from the ledger with the
  same transaction and no second payment.

The coin came from the single permitted address (9,951,022 sats), and `sendtoaddress` was never
called: the server built and signed the transaction itself.
