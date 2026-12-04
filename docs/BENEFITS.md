# What a Maza MCP server buys you

The premise: MAZA is machine-money that until now only humans could operate
through wallets and explorers. An MCP server is one socket AI agents use for
tools. Connect the two and an agent that speaks MCP — a coding assistant, a
trading bot, a support agent, a cron job — can quote, take and check a MAZA
payment without anyone writing wallet code again. Concretely:

## 1. For the coin: adoption without a single new wallet app

- **An MCP-capable agent host becomes a MAZA client by configuration.** A
  host that can launch a stdio server (Claude Desktop, a custom agent, another
  Hermes) already knows how to call MCP tools, so pointing it at this server is
  a config block, not an SDK per language. What this tree proves is the server
  side of that: the stdio transport and the official-SDK session are tested
  here, and the host's own configuration key and launch shape are the host's.
  Not tested here: any particular host's client.
- **A revived coin's hardest problem is being easy to *use*.** MAZA's original
  tooling died with its developers. This server is one maintained integration
  instead of N abandoned ones.
- **Network effect on demand, not just supply.** If agents can quote, take
  and verify MAZA payments, merchants have a reason to accept it, miners have
  transaction volume, the chain gets healthier. The revival flywheel.

## 2. For AI agents: real-world grounding

- **Agents can act on money, not just talk about it** — with a *bounded*,
  auditable surface instead of scraping some exchange's HTML (the audit log
  is on by default; `MAZA_MCP_AUDIT=0` turns it off).
- **Grounding, built in.** `get_price` (fail-closed), `get_status` (chain
  height, lag, node subversion), `get_address`/`get_transaction` — an agent
  stops guessing "MAZA is roughly…" and starts reading the chain. Less
  hallucination by construction: the tool returns numbers with sources.
- **Coded errors it can branch on.** `insufficient_funds`, `cap_exceeded`,
  `confirmation_required`, `not_found`, `wallet_locked` — the agent gets an
  actionable *reason* per failure, not a stack trace. Errors are for machines;
  `text` in every envelope is for humans reading along.
- **Idempotent sends.** The `idempotency_key` `send` requires means a retry
  *with the same key* after a timeout cannot double-pay — the one thing that
  makes money-handling by retry-prone software sane. An outcome the node never
  confirmed is reported as `unknown_outcome` and never silently retried. The
  `preview_token` is the confirm step's, issued only with
  `MAZA_MCP_CONFIRM_SEND=1`, and belongs to one payee, amount, key and note.
- **It can *check* what it's told.** `verify_merkle_proof` takes raw branch
  data and re-does the math. An agent that reads "tx X is in block Y" can
  *prove it* locally instead of trusting the page that said so. Agents with
  verification habits are agents worth assigning money to.

## 3. For whoever holds the keys: safety an agent can't argue with

- **Off by default.** `ALLOW_SEND=0`: a read-only deployment answers every
  chain question and *cannot* spend, no matter what the prompt (or an injected
  instruction hidden in a web page) says. Read-only agents are still useful —
  they're just not dangerous.
- **Local limits, stated in dollars.** Per-transaction and per-UTC-day limits
  are enforced *before* an RPC leaves the process, in the unit a person
  thinks in: a dollar limit is converted at the current MAZA price, rounded
  down. A limit that would buy no satoshi at that price is refused rather
  than read as a cap of zero. The agent can change them when you ask it to
  (and each change is one line in the audit log while it is on, the default),
  so a limit is not the wall against a fooled agent. With spending off, or
  the payee list set, "send it all" gets `send_disabled` or
  `payee_not_allowed` whatever the prompt says.
- **Two-phase sends** (preview → confirm), when you switch them on with
  `MAZA_MCP_CONFIRM_SEND=1` (off by default: one `send` then pays on its own
  checks), bind a payment to the exact request that was previewed: a `send`
  whose payee, amount, key or note differs from the preview is refused
  `preview_mismatch`, and `send` becomes a second, explicit call. They are
  request binding, not an approval by a person — the same agent can make both
  calls, so they do not stop an agent that is willing to. What stops that
  agent is the switch (`ALLOW_SEND=0`), the payee list, and the balance. The
  audit log (`0700` dir, `0600` JSONL, redacted fields, one line per call while
  `MAZA_MCP_AUDIT` is on, its default) is the evidence trail either way.
- **Two address lists.** `MAZA_MCP_SPEND_FROM` (+ a fixed change address)
  bounds *which coins* may be spent; `MAZA_MCP_ALLOW_TO` bounds *where*
  value may go. The payee list is required while `MAZA_MCP_ALLOW_SEND=1` on
  a real chain: with it empty every payment is refused
  `payee_allowlist_unset` before anything is built or signed, because there is
  no default payee. With the payee list set, and
  `MAZA_MCP_ALLOW_BROADCAST` left off (its default), `send` pays only
  destinations the human chose, not the model. `broadcast_tx` relays a
  transaction signed elsewhere and is off by default; when it is on it is held
  to the same list: with no list nothing is relayed, and every output's
  address — change included — must be on it (`broadcast_payee_not_allowed`
  otherwise), so the pin covers both ways value leaves.
- **Structural refusals.** No private keys ever leave (`dumpprivkey` is
  allowlist-blocked), no arbitrary RPC passthrough, no wallet decryption.
  These aren't prompts asking the model to be careful — they're code paths
  that don't exist.

## 4. For merchants and payment flows

- **BIP-21-shaped URIs end-to-end.** `make_uri` builds an invoice
  (`maza:addr?amount=12.5&message=…`) and `parse_uri` reads one back, so an
  agent can generate, exchange and reconcile invoices in chat, email or QR.
  The shape is BIP-21's, with the `maza:` scheme and the family's own parameter
  rules (`docs/DECISIONS.md` D14); that this server's own parser round-trips it
  is tested here. Whether a given wallet app accepts it is not tested by this
  tree — check it against that wallet before relying on it.
- **Fresh address per invoice** (`get_new_address`) with labels, so an agent
  running a storefront can hand out non-reused addresses and match payments to
  orders from the audit trail (on by default; `MAZA_MCP_AUDIT=0` turns it
  off).
- **Amount hygiene.** Integer-satoshi parsing, 8-decimal strings, dust
  thresholds, fee estimates with a real floor — the mistakes that make
  merchants lose coins (float rounding, dust spam, under-paying fees) are
  structurally prevented.
- **Payment verification without an explorer.** A merchant's agent gets
  confirmations and a merkle proof through the same socket; no dependency on
  a third-party website's uptime.

## 5. For custody, ops and multi-server fleets

- **One binary-shaped integration per machine.** stdlib-only Python; copy the
  tree, set env vars, run. Same surface on a laptop, a VPS, or next to the
  node itself. (Maza's stated end-state — Maza runs its own servers — fits a
  server that deploys with zero dependencies.)
- **Node health as a tool.** `node_diagnostics` (version, subversion,
  connections, mempool, IB status) lets a monitoring agent *and a human* ask
  the same question; `get_status` reports indexer lag and mode honestly.
- **`wallet_backup` with an audit trail.** Backup on demand, file written by
  the daemon, presence and size checked, recorded in the audit log while it
  is on (its default).
- **Modes as deployment tiers.** demo → indexer → rpc: train, read, then
  spend once sending is switched on. The same tool names throughout (demo
  mode adds only `demo_mine`, to grow its toy chain), so a fleet can promote
  an agent from watch-only to cashier by changing env vars, not code.

## 6. For auditors, researchers and the paranoid

- **Every call leaves a line** while `MAZA_MCP_AUDIT` is on, which is the
  default; `MAZA_MCP_AUDIT=0` turns it off. Redacted JSONL: who called what,
  what the guards said, what left the process. Reconstruct any spend decision
  later.
- **Third-party-verifiable history.** Merkle proofs + local verification means
  a transaction's inclusion is a mathematical claim, not a screenshot.
- **Anonymized shape fixtures** (`tests/fixtures/`) pin the indexer's API
  contract; if the indexer changes, the test suite says so before production
  does.
- **Honest failure modes documented and tested:** indexer down (status still
  answers, degraded), price down (`null`), node behind (lag warning), wrong
  network (refusal), unknown height (a sentence, not a code).

## 7. For builders on Sami's ecosystem specifically

- **The mobile wallet, the indexer and the payment bridge stop duplicating
  parsing.** Address validation, money formatting, URI encode/decode, merkle
  math: the exact routines each product re-implements today live in one
  small, stdlib-only package (`maza_mcp.addresses/money/uri/merkle`), checked
  against the upstream source at tag 0.16.4 — the addresses also against the
  vectors BIP-173 publishes, and the merkle math also against live indexer
  and daemon roots.
- **A rehearsal environment for agent products.** Demo mode + `ALLOW_SEND=1`
  runs the *entire* spend path — preview and token too with
  `MAZA_MCP_CONFIRM_SEND=1` — caps, ledger, audit (on by default), on a fake
  chain. Train/evaluate money-agents without coins, then flip
  `MAZA_MCP_MODE`.
- **One socket for the next product too.** A shop, a faucet, a tipping bot or
  payroll can point at this server instead of shipping wallet logic, as long as
  its host can speak MCP over stdio.

## 8. For users (including non-technical ones)

- **Do it in chat.** "How much is in the wallet?", "Send 2 MAZA to this
  address for the hosting bill", "Did that payment confirm?" — answered in
  language, backed by the chain, inside the guardrails a human set.
- **The agent handles the ceremony.** Address checksums, network prefixes
  (mainnet, testnet or regtest, told apart by the version bytes and the
  bech32 prefixes the chain gives each), fee math, wait-for-confirmation:
  the parts of crypto that scare people away become the machine's problem.
- **Accessibility by construction.** Anyone who can use a chat interface can
  use a currency — no fine mouse control, no wallet UI, no seed-phrase
  ceremony at the point of payment.

## The one-line version

**A wallet an MCP agent can use, with controls its owner sets** — the agent
gets *capability* (read, prove, price, pay) and the human keeps *control* (the
switches, caps, allowlists, the optional two-phase send with
`MAZA_MCP_CONFIRM_SEND=1` — request binding, not human approval — and the audit
log unless `MAZA_MCP_AUDIT=0`), and the coin gets *users* it could not reach
one hand-rolled integration at a time.
