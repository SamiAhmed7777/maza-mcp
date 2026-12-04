# Examples, and the first-run checklist

Four files:

| file | what it is |
|---|---|
| `agent-host.cashier.json` | a **template** for an agent host that may spend, within dollar limits, only to addresses you list. It does not run as shipped: its values are spelled `REPLACE_WITH_...` on purpose. |
| `claude-desktop.readonly.json` | a read-only server: no spending is possible. Safe to paste as-is once the node URL and credentials are set. |
| `sdk_client.py` | drives the server over the wire, with the official SDK when it is installed and with the documented newline-delimited JSON-RPC when it is not. Runs on the simulated chain by default: no network, no money. |
| `training.md` | what an agent host should be told about the tools. |

## First run, in order

1. **Install.** `pip install .` (or `pip install -e .` from a checkout). `maza-mcp --version`
   prints `maza-mcp 0.1.2`.
2. **Prove it without a node or money.** `maza-mcp selftest` runs the whole tool surface against
   the simulated chain and ends `all checks passed`. Nothing leaves the machine.
3. **Point it at your node.** Copy the `env` block you need, then set:
   - `MAZA_MCP_RPC_URL` — your node's JSON-RPC URL (`http://127.0.0.1:12832` on a default local node)
   - `MAZA_MCP_RPC_USER` / `MAZA_MCP_RPC_PASSWORD` — from your node's `maza.conf`
   Leave `MAZA_MCP_MODE=rpc` and `MAZA_MCP_NETWORK=main` for a mainnet node.
4. **Choose a state directory** (`MAZA_MCP_STATE_DIR`): the ledger that makes a replay spend
   nothing, and the audit log, live there. It must be writable by the server.
5. **If the agent may spend** (only the cashier template does):
   - `MAZA_MCP_SPEND_FROM` — the address(es) it may spend from. Empty means it may spend from any
     address the wallet holds.
   - `MAZA_MCP_ALLOW_TO` — the payee list. **This is the one bound no tool and no agent can widen.**
     While it is empty the server refuses every send with `payee_allowlist_unset`.
   - `MAZA_MCP_MAX_SEND_USD` / `MAZA_MCP_MAX_DAILY_USD` — dollar limits. They are converted at the
     price the feeds report, and refused when the price is older than 15 minutes.
   - `MAZA_MCP_CONFIRM_SEND=1` — every send must be previewed first.
6. **Start it** with the host's own launcher (Claude Desktop, your agent host, or `maza-mcp serve`),
   then call `get_status`: it reports the network, the backend, the capabilities, and the limits in
   force. If the limits are wrong, nothing else will be.

## The two refusals you should expect to see

- **`payee_allowlist_unset`** — you switched spending on and left `MAZA_MCP_ALLOW_TO` empty. That is
  the design: a cashier that can pay anyone is a cashier that can be talked into paying anyone.
- **`limits_unpriced`** — you set a dollar limit and no usable price is held. Set the limits in coins
  instead (`MAZA_MCP_MAX_SEND_MAZA` / `MAZA_MCP_MAX_DAILY_MAZA`), which needs no price at all.

## Check your own setup without spending

`maza-mcp selftest` (simulated chain), then `get_status`, `get_wallet_info` and `preview_send` — a
preview builds and prices the payment without relaying it. `tools/verify_offline.py` runs the checks
that need no node, no network and no writable temporary directory.
