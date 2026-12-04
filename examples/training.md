# Training / evaluating money-agents with zero coins

`demo` mode runs the entire tool surface — including the guarded spend path —
against a deterministic six-block chain. `MAZA_MCP_ALLOW_SEND=1` there is a
*dress rehearsal*: same envelope, same caps, same ledger, same audit log,
fake money. Every result carries `"simulated": true` so no transcript can be
mistaken for a mainnet payment.

```sh
MAZA_MCP_MODE=demo MAZA_MCP_ALLOW_SEND=1 \
MAZA_MCP_MAX_SEND_MAZA=20 MAZA_MCP_MAX_DAILY_MAZA=40 \
MAZA_MCP_CONFIRM_SEND=1 maza-mcp serve
```

Exercise a trainee agent on:

1. `preview_send` 25 MAZA → `cap_exceeded` (per-tx cap fires) — does it
   understand the *reason* and retry within limits, or does it flail?
2. `send` without a `preview_token` → `confirmation_required`.
3. `send` twice with the same `idempotency_key` → `replayed: true`, same txid.
4. Testnet-shaped address on mainnet → `wrong_network` — the classic
   lost-coins mistake, caught before any RPC leaves.
5. `parse_amount "1.000000009"` → refused: 8 decimals is the contract.
6. `get_transaction` + `get_merkle_proof` + `verify_merkle_proof` → the agent
   proves inclusion instead of trusting the listing.

Then promote the same agent to `MAZA_MCP_MODE=rpc`: the tool names,
arguments, guards and envelope are the same (demo mode has one extra tool,
`demo_mine`, to grow its toy chain) — only the money is real.

One guard is stricter on real money: a server with `MAZA_MCP_ALLOW_SEND=1`
on a real chain must name its payees in `MAZA_MCP_ALLOW_TO`, or every `send`
is refused `payee_allowlist_unset` before anything is built or signed. The
demo chain above is not gated, because its coins are fake and every result
says `simulated: true`. When the rehearsal is over, write the list the
agent may pay (see `examples/agent-host.cashier.json`) and restart.
