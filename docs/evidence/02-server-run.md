# How the server was run

- The server is the tree whose manifests are in `01-preconditions.md` and `06-tree-identity.md`, started
  as `python3 -B -m maza_mcp serve` (stdio MCP) with `PYTHONPATH` pointing at that tree. No installed
  copy was used and nothing was imported from anywhere else.
- It reached the node's JSON-RPC over an **SSH tunnel** to the node's loopback RPC port, and then
  through a **loopback record-and-forward tap** that logged the JSON-RPC method name of every request
  (see `05-interlock.md`). `MAZA_MCP_RPC_URL` was `http://127.0.0.1:<tap port>`: a loopback literal,
  which the package's own URL policy (`http.check_url`) permits for plain http.
- The RPC user and password were read **on the node** from its own config file by the driver process
  over ssh, and passed straight into the server process's environment. They were never printed, never
  written to a file, never placed on a command line and are not in this bundle or in the private
  transcript.
- The payee was obtained from the node's **own wallet** before the server started
  (`getnewaddress`), because the server's payee wall (`MAZA_MCP_ALLOW_TO`) is fixed at startup and the
  payee had to be on it. The proof that the address belongs to the same wallet is in `03-payment.md`.

## Environment (names and the values that matter; no credentials, no addresses)

```
MAZA_MCP_MODE=rpc
MAZA_MCP_RPC_URL=http://127.0.0.1:<tap>       # -> ssh -L to the node's loopback RPC port
MAZA_MCP_NETWORK=main
MAZA_MCP_ALLOW_SEND=1
MAZA_MCP_CONFIRM_SEND=1                       # preview token required for every new payment
MAZA_MCP_AUDIT=1
MAZA_MCP_ALLOW_TO=<payee>                     # the one address this server may pay
MAZA_MCP_MAX_SEND_USD=0.00023651                 # bootstrap pair, identical to the pair then set by tool
MAZA_MCP_MAX_DAILY_USD=0.00023651
MAZA_MCP_STATE_DIR=<private state dir>        # ledger, idempotency records, audit trail
```

`MAZA_MCP_ALLOW_BROADCAST` and `MAZA_MCP_ALLOW_ADMIN` were not set. `MAZA_MCP_SPEND_FROM` was not set,
so the payment used the wallet-default path: one `sendtoaddress` (see `05-interlock.md`).

## The commands, as run (ports, host and paths replaced; nothing else changed)

```sh
# 1. a loopback tunnel to the node's own JSON-RPC port, kept for the session
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:<tunnel>:127.0.0.1:<node-rpc> <node>

# 2. the driver opens a loopback record-and-forward tap in front of the tunnel (a thread in the same
#    process): it logs the JSON-RPC METHOD NAME of every request, never the body, which carries
#    addresses. The server's MAZA_MCP_RPC_URL points at the tap, not at the tunnel.

# 3. the RPC credentials: read ON the node from its own config over ssh, in-process, into the server
#    process's environment only (the command text names the file, never the value; nothing printed,
#    written or exported; no shell variable ever held them)

# 4. the driver starts the tree's server as a child process and speaks stdio MCP to it
python3 -B drive.py
```

The client spoke the documented wire shape directly: newline-delimited JSON-RPC 2.0 on stdio,
`initialize` (`protocolVersion 2025-06-18`), `notifications/initialized`, `tools/list` (20 tools
listed), then `tools/call` for each step. The tunnel, the tap and the server process were closed at the
end of the run.

The server reported itself as `maza-mcp 0.1.0`; `get_status` answered
`mode=rpc`, `network=main`, chain `main`, height `4506059`, `ibd=false`.
