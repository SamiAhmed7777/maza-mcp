# How the server was run

- The server is the 0.1.1 shipping tree (manifests in `01-preconditions.md` and `06-tree-identity.md`),
  started as `python3 -B -m maza_mcp serve` (stdio MCP) with `PYTHONPATH` pointing at that tree. No
  installed copy was used and nothing was imported from anywhere else.
- It reached the node's JSON-RPC over an **SSH tunnel** to the node's loopback RPC port. In front of
  that tunnel a **loopback record-and-forward tap** was running, which logs the JSON-RPC METHOD NAME of
  every request it forwards and refuses, before opening a socket, every method that is not on a read
  allow-list or is the one spend method.
- **The gap.** The server's `MAZA_MCP_RPC_URL` was set to a loopback port that an **earlier session's
  SSH tunnel already held** (a forward started two days before, still running). The tap was listening
  on a different loopback port. The payment's RPC traffic therefore took the old tunnel and was not
  recorded method by method; the tap saw only its own self-test and the post-payment control session.
  `05-interlock.md` states this in full and gives the record that does exist.
- The RPC user and password were read **on the node**, from its own config file, by the driver process
  over ssh, in-process, and passed straight into the server process's environment. They were never
  printed, never written to a file, never placed on a command line, and are not in this bundle or in
  the private transcript.

## Environment (names and the values that matter; no credentials, no addresses)

```
MAZA_MCP_MODE=rpc
MAZA_MCP_RPC_URL=http://<loopback>:<port>     # the tunnel's loopback end
MAZA_MCP_NETWORK=main
MAZA_MCP_ALLOW_SEND=1
MAZA_MCP_CONFIRM_SEND=1                       # a preview_token is required for every new payment
MAZA_MCP_AUDIT=1
MAZA_MCP_ALLOW_TO=<payee>                     # the one address this server may pay
MAZA_MCP_MAX_SEND_USD=0.00000001              # bootstrap pair: worth 628 sats, far below 0.1 MAZA
MAZA_MCP_MAX_DAILY_USD=0.00000001
MAZA_MCP_STATE_DIR=<private state dir>        # ledger, idempotency records, audit trail
```

`MAZA_MCP_ALLOW_BROADCAST` and `MAZA_MCP_ALLOW_ADMIN` were not set. `MAZA_MCP_SPEND_FROM` was not set,
so the payment used the wallet-default path: one `sendtoaddress`, which the node builds, signs and
relays inside that one call.

The server refuses to start with `MAZA_MCP_ALLOW_SEND=1` and no cap, and the product rule is that no
launcher presets one. The environment therefore carried a **bootstrap pair whose dollars are worth
628 satoshis** — four orders of magnitude below the authorised payment — and the pair in force for
the payment was written by the package's own `set_spend_limits` afterwards (`03-payment.md`).

## The commands, as run (host, ports and paths replaced; nothing else changed)

```sh
# 1. a loopback tunnel to the node's own JSON-RPC port, kept for the session
ssh -N -o ExitOnForwardFailure=yes -L <loopback>:<tunnel> <loopback>:<node-rpc> <node>

# 2. a record-and-forward tap in front of the tunnel (its own process, its own log)
python3 -B rpc_tap.py <tap> <tunnel> <private>/tap.log

# 3. the RPC credentials: read ON the node from its own config over ssh, in-process, into the server
#    process's environment only (the command text names the file, never the value)

# 4. the driver starts the tree's server as a child process and speaks stdio MCP to it
python3 -B drive.py
```

The client spoke the documented wire shape directly: newline-delimited JSON-RPC 2.0 on stdio,
`initialize` (`protocolVersion 2025-06-18`), `notifications/initialized`, `tools/list` (20 tools
listed), then `tools/call` for each step. The server reported itself as `{"name": "maza-mcp", "version": "0.1.1", "title": "Maza MCP"}`. The tunnel, the tap
and the server process were closed at the end of the run.
