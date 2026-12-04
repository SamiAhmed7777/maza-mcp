# maza-mcp design record

Written 2026-11-28, after the build, updated the same night after the
mainnet run, again on 2026-11-29 and 30 after the spend limits became
adjustable and were stated in dollars, and on 2026-12-01 after the test
suite was kept off the network. This is the *why*; the README is the
*what*. Everything below is implemented in this repository unless marked
otherwise.

## 0. Where this sits

MAZA is a coin Sami revived after its original developers abandoned it —
a revived chain, not a greenfield product. That history drives three choices:

1. **Assume nothing about the operator.** The server must work for someone who
   has a full node, for someone who only has an indexer URL, and for someone
   with neither. Hence three backends behind one interface.
2. **Assume the coin's tooling is thin.** There is no rich SDK, no official
   explorer API we could default to, no institutional trust. So the server
   does its own verification (merkle math, address checksums, fee floors) and
   refuses rather than guesses (`price: null` fail-closed, `explorer_url` empty
   by default).
3. **Assume the agent is competent but the *channel* may be hostile.** An
   agent's prompt can be injected. Money moves because a local policy said
   yes — and what that policy allows is the operator's: spending off unless
   switched on, the payee list read from the environment, limits stated by
   the operator in dollars. The limits can be changed through the agent
   when the operator asks; what a prompt cannot do is switch sending on,
   add a payee, or move money while spending is off.

## 1. Layering (stdlib only, bottom-up)

| Layer | Files | Role |
|---|---|---|
| money | `money.py` | parse/format MAZA amounts; integer sats, 8 decimals, `COIN=1e8`, strict ASCII-digit regex; a float is read through its shortest decimal text and a float never reaches an RPC request |
| addresses | `addresses.py` | version-byte checks (main 50/9, test 88/188, regtest 140/19), base58check inspect, bech32 `maza`/`tmaza`/`rmaza`, script types, dust |
| uri | `uri.py` | BIP-21-shaped `maza:` URIs, encode/decode |
| merkle | `merkle.py` | double-SHA256 merkle root/branch/verify, matches MazaCore (verified against live indexer data and a reference written in the test) |
| http | `http.py` | stdlib fetch helper: JSON, status, timeouts, size caps |
| price | `price.py` | Freiexchange summary + CMC detail, mainnet only, fail-closed `null` |
| jsonrpc | `jsonrpc.py` | mazad JSON-RPC 2.0 client; `Amount` type — money must be an integer-satoshi carrier on the wire |
| config | `config.py` | env parsing, validation, fail-fast on contradictory config (a cap that is set is checked whatever the switches say) |
| audit | `audit.py` | JSONL per call while on (the default; `MAZA_MCP_AUDIT=0` turns it off), `REDACTED_KEYS`/`HASHED_KEYS`, `0700`/`0600` |
| policy | `policy.py` | two-phase RESERVE→SETTLE spend policy, caps ledger (UTC day), idempotency; the ledger is replaced whole or not at all - a temporary file in the same directory, fsynced before the rename, and the state directory fsynced after it. That orders the write; it does not promise survival of a power cut on every filesystem, and a flush that fails is refused as a write that failed |
| limits | `limits.py` | the spend limits as stated (dollars or coins): the amount grammar, the conversion at the price held now (rounded down to a satoshi; a limit the floor takes to zero is refused `amount_below_one_satoshi`), the value of coins rounded up, the stored pair (`limits.json`, owner-only) and the rules for trusting that file |
| schema | `schema.py` | JSON Schema fragments for tool inputs/outputs |
| fees | `fees.py` | estimatesmartfee + fallback 10000 sat/kB, floor/cap logic |
| registry | `registry.py` | tool-name → category table (spend/read/admin/…) |
| rawtx | `rawtx.py` | local decode of raw transactions (no node needed) |
| backends | `backends/{demo,indexer,mazad,__init__}.py` | one interface, three implementations, Composite routing |
| tools | `tools.py` | the MCP tool surface, result envelope, guard application |
| server | `server.py` | hand-spoken MCP over stdio: NDJSON JSON-RPC 2.0 |
| cli | `__main__.py` | serve/check/list/call/limit/selftest, exit codes 0/1/2/3; `check` fails while the ledger is unreadable or the limits in force cannot be applied |
| selftest | `selftest.py` | offline proof of the whole surface, incl. a deliberately failing backend and a dollar limit held against a stand-in price |

**Why no SDK at the server layer?** The official `mcp` SDK would make the
server easier to write and harder to audit — the protocol over stdio is
NDJSON JSON-RPC 2.0, ~200 lines spoken by hand. The client side uses the SDK
when it is importable: `tests/test_e2e_sdk_client.py` drives this server with
the real `mcp` Python client, so compatibility with actual hosts is tested,
not assumed, and falls back to the documented wire client where the package is
absent (nothing is skipped for it). `examples/sdk_client.py` is the same story
for a bespoke agent: the official SDK when importable, otherwise the
documented newline-delimited JSON-RPC 2.0 on stdio written out with the
standard library — the same messages the SDK sends — and it exits 0 either
way. `MAZA_MCP_EXAMPLE_FORCE_STDLIB=1` forces the no-SDK path. The example
needs no third-party package (Python 3.10 and nothing else); a pre-publish
record reading `SDK310_EXIT=1` is only the 3.10-floor-without-SDK case and is
not a must-pass step (the step is informational and does not gate the
release). Zero runtime dependencies remains true.

## 2. Backend contract

Every backend answers the same calls with the same normalized shapes
(`*_sats` integers, `height` ints, ISO-8601 UTC timestamps); where an answer
names the backend it came from, it says so in `source`:

- **`mazad`** — the node. Wallet tools, sends, diagnostics, backupwallet,
  allowlisted RPC. Errors are translated to *reasons*, not raw codes
  (`-6` → `insufficient_funds`, `-5` → `invalid_address`, `-13` →
  `wallet_locked`, `-8 "out of range"` → `not_found` with a sentence an agent
  can act on: "No block at that height yet (the chain is at a lower height)").
- **`indexer`** — read-only HTTP. Blocks by *height* (hash needs a node —
  refused with `unsupported` naming `MAZA_MCP_RPC_URL` so the agent learns the
  fix, not just the failure), transactions with resolved inputs, address
  history/balances, proofs. No private state exists in this mode at all.
- **`demo`** — deterministic offline chain (six blocks, coinbase→treasury→
  alice→bob→carol, fixed fee). Full guard rehearsal: same envelope, same
  audit (on unless `MAZA_MCP_AUDIT=0`), same caps logic. `ALLOW_SEND=1` in
  demo mode is a *dress rehearsal*, documented as such in every result
  (`"simulated": true`).
- **`Composite`** — routing: reads go to the indexer first and fall back
  to the node only when the indexer has not indexed the item yet (a
  transaction by hash, a block by height or hash, a merkle proof); an
  address's history and search are the indexer's alone; wallet, fees,
  spend and broadcast are the node's. `status` → both: the indexer's lag
  is reported (`indexer.behind_node_blocks`, a warning once it is more
  than 12 blocks) and an indexer outage degrades gracefully (status
  still answers, `indexer.error` set).

## 3. The money path

```
amount on the wire (string, 8 decimals, ASCII)
   → parse_amount / to_sats        (money.py, ValueError on anything else)
   → preview_send                  (address, network, payee pin; the key is required
                                    here as it is in send, because without it this
                                    tool cannot say whether send would go through; a
                                    key the ledger has SETTLED is answered "already
                                    used", with its txid, before the caps are read;
                                    else caps, balance, fee; issues the preview_token
                                    when CONFIRM_SEND is on)
   → send(key, token?)             (a key the ledger has SETTLED is answered from the
                                    ledger first, token or not: a replay, no new money)
   → pay() takes its guard        (one payment at a time: a second call while a payment is
                                    in flight is refused as server_busy, uncharged, its key
                                    and its preview_token left as they were; the guard is held
                                    for the one wallet call, bounded by MAZA_MCP_RPC_TIMEOUT)
   → refresh_limits               (the pair in force: the stored one if the state dir
                                    holds a trusted limits.json, else the configured pair; in
                                    dollars, converted at the price held now and rounded down,
                                    a limit that floors to zero refused `amount_below_one_satoshi`;
                                    no price held: refused `limits_unpriced`)
   → consume_preview_token        (with CONFIRM_SEND=1: HMAC over to/amount/key/note,
                                   10-minute TTL, single use, remembered by hash
                                   before anything is sent)
   → policy.check + policy.reserve (caps apply to NEW money only; a pending entry is
                                    persisted before anything leaves the wallet - the file
                                    flushed to the disk and the directory flushed after the
                                    rename, or the send is refused `state_unwritable`)
   → Amount(400_000_000)           (jsonrpc.py — integer carrier, never float)
   → mazad sendtoaddress           (node does the rest; with SPEND_FROM, a raw
                                    transaction built from those addresses' coins)
   → policy.settle                 (sent = charged, failed = not charged,
                                    unknown = charged: under-spend over double-spend)
   → {txid, amount_sats, fee_sats, replayed: false}
```

Decisions worth defending:

- **Idempotency keys are mandatory on `send`.** An agent retrying a timed-out
  call must not double-pay. The key scopes the reservation; repeat sends
  return `{"replayed": true, "txid": …}` — whether or not the retry carries
  the token the first send consumed, and even on a day whose cap the payment
  filled. A key the ledger has settled is answered from the ledger and never
  re-checked as new money; a refusal there would read as "it did not go
  through" and push the agent to a new key, which is how a second real
  payment happens. The live daemon test asserts the
  node's real `insufficient_funds` refusal *and* the local `cap_exceeded`
  guard land in the audit log.
- **The caps in force now apply, and the token paid for the last check.**
  A preview says what would happen under the caps and the price held at
  that moment; the send is checked against the caps and the price in force
  when it runs, so a cap moved or lowered in between refuses the payment
  under the new number. With `MAZA_MCP_CONFIRM_SEND=1` the preview token it
  carried is spent by then, so the refusal names the next call: preview
  again, send with the new token. The token is spent before the cap is
  checked, never after: a send refused on the caps leaves no trace in the
  ledger, and the same key can be used again. With the confirm step off
  (its default) there is no token to spend: one `send` is checked once,
  against the caps in force as it runs.
- **Limits are process-local and stated by the operator.** `MAX_SEND_*` /
  `MAX_DAILY_*` are checked before any RPC leaves, in dollars or in coins (one
  unit per server). A dollar limit is converted at the MAZA price held at
  the moment of the check, rounded down to a satoshi, so the coins it allows
  are worth at most the dollars; with no price held a payment is refused
  `limits_unpriced` rather than converted at a guess. The rounding is bounded
  below: a positive dollar limit that converts to fewer than one satoshi at the
  price held is refused `amount_below_one_satoshi`, never handed on as a cap of
  zero - read as "no cap" a zero opens the wallet, read as "no spending" it
  forbids the payments the operator meant to allow, so no accepted limit reaches
  the policy as a zero. That refusal happens where a pair becomes caps, at the
  price in force, because that is the only place the price is known: a stored
  pair can therefore be written by `maza-mcp limit` (which holds no price) and
  refused at the next payment, which is why the command says the pair is
  re-read rather than applied. The agent *can* change them,
  by design, when the operator asks: `set_spend_limits` (or `maza-mcp limit`)
  writes the new pair to `<state dir>/limits.json` and the next payment is
  checked against it, with one audit line per change while the log is on
  (the default; `MAZA_MCP_AUDIT=0` turns it off). So a limit guards
  against a wrong amount; it is not a wall against a fooled agent. An
  attacker who owns the machine already has the wallet.
- **The payee list is required to spend real coins, and it holds both ways value leaves.** `MAZA_MCP_ALLOW_TO`
  lists the addresses the server may pay. With `MAZA_MCP_ALLOW_SEND=1` on a real chain and no list the
  server starts and refuses every payment with `payee_allowlist_unset`, before the preview token,
  the ledger or the backend is reached: there is no default payee, because "pay anywhere" is the
  hole a fooled agent needs. A listed address is paid; anything else is refused with
  `payee_not_allowed` before a preview token exists — with `MAZA_MCP_CONFIRM_SEND=1`; with it off,
  before the send is attempted. The list is read from the environment at start-up and
  no tool writes it, so with limits adjustable through the agent it is the
  control that stays the operator's. The simulated chain is not gated: its money is fake and every
  result says `simulated: true`, so a rehearsal runs without a list.
- **A relayed transaction is held to the same list.** `broadcast_tx` relays a transaction that was
  already signed elsewhere, so it carries no signing power of its own; whether it exists at all is
  decided by its own switch, `MAZA_MCP_ALLOW_BROADCAST` (off by default). But its outputs are value
  this server puts on the network, towards addresses this server can read and check, so
  `checked_broadcast_payees` runs on the decoded bytes before the caps, the ledger and the node:
  with no list nothing is relayed (`payee_allowlist_unset`), an output whose address is off the
  list — change included — refuses the whole transaction (`broadcast_payee_not_allowed`), and so
  does an output carrying value whose script names no address the server can check, because it
  cannot show that payee is on the list. A relay is capped like a payment (the gross value of its
  outputs), and `MAZA_MCP_ALLOW_BROADCAST=1` needs the two caps. `get_status` says what the list
  covers whenever a relay is on, and warns when one is on with no list. There is no preview step
  for a relay: `preview_send` issues a token for `send` only, and only with
  `MAZA_MCP_CONFIRM_SEND=1`.
- **A failure is "unknown" only from the point of no return.** `send` settles
  `unknown` (and charges the cap) when the node goes silent from the moment
  the transaction is handed to it. Anything that fails before that — the
  wallet probe, coin selection, signing — is a definite failure, recorded as
  `failed:<reason>`, not charged, and the key may be retried. A host that
  starts the server before the node is up gets a server that reports
  `node_unreachable`, not a process that exits: the constructor's capability
  probe uses the registry's guarded fallback.

## 4. Threat notes (honest list)

- A stdio server inherits the host's process privileges. The mitigations are
  the limits (which the agent can change when the operator asks), the payee
  allowlist (which no tool changes), the two-phase send (on with
  `MAZA_MCP_CONFIRM_SEND=1`, off by default — request binding and an extra
  explicit call, not an approval by a person: the same agent can make both
  calls) and the audit log (on unless `MAZA_MCP_AUDIT=0`) — *containment and
  evidence*, not prevention of host compromise.
- The indexer is trusted for *reads* and is not trusted for *proofs*, but the
  two claims are different and the boundary is worth stating exactly: a proof
  is re-verified locally (a tampered-branch test asserts `verified: false`),
  which proves that the branch closes to the root it names — not that the root
  belongs to the canonical chain. The root comes from a header, and a header
  supplied by the same service proves that service is self-consistent. What
  makes a membership claim about the chain is the caller's anchor: a header it
  checked against its own node, or a checkpoint it trusts. `verify_merkle_proof`
  and `get_merkle_proof` say which root they checked; neither decides which
  chain is canonical, and no PoW oracle is involved in the arithmetic (a
  block's identity is the double-SHA256 of its header in every era).
- Prices are advisory for display and decisive for dollar limits, which are
  converted at the price held now, rounded down - and a limit that floors to
  zero satoshis at that price is refused `amount_below_one_satoshi` rather
  than applied as a cap of zero. `get_price` returns `null`
  on failure rather than a stale or made-up number (fail-closed), and a
  payment on a dollar-limited server is refused `limits_unpriced` while no
  price is held and while the price held is marked stale — older than 15
  minutes, the operator's decision: fifteen minutes, then refuse. The
  operator's instruction, verbatim: "15 minutes, then refuse but explain the
  meaning of the other choice". So the refusal names the other choice and how
  to take it: a fresh quote from `get_price` (the venue is retried every 60
  seconds and the dollar rates every 600, and a round that answers replaces
  the stale quote), or — for a dollar limit — the limit restated in coins with
  `MAZA_MCP_MAX_SEND_MAZA` and `MAZA_MCP_MAX_DAILY_MAZA` (`set_spend_limits`
  with `max_send_maza`/`max_daily_maza`), which needs no price at all. There
  is no pinned price to convert at. A quote
  is looked at for as long as it is held (a day), with its age, and nothing
  is converted at it while it is stale: not by the limits, not by `convert`;
  a quote that carries no staleness mark is not read as fresh. Limits stated
  in coins are not converted, so an old price changes nothing on such a
  server. Each source is read again once its own interval has passed (the
  venue every 60 seconds, the dollar rates every 600), and one refresh round
  runs at a time. A quote is as old as its oldest input, so after both feeds
  fall quiet a fresh one needs the venue and a dollar rate to have answered
  again.
- `rpc_read` is allowlist-only (`getblockchaininfo`, `getnetworkinfo`, …);
  `dumpprivkey` and friends are structurally refused (asserted in tests and
  live). Params are scalars only — no nested objects (asserted).
- Audit log redacts `label`, `note`/`comment*`, `message`, `preview_token`;
  hashes `raw_tx_hex`. The state dir is `0700`, the log `0600`. A relay's
  line carries the same three facts a payment's does — the txid, the gross
  amount in satoshis and the destinations — so the trail accounts for both
  ways value leaves.

## 5. What "verified" means here

Counts as of 2026-12-04 (UTC), from the test loader on this tree.

- Mainnet, real money: four self-payments of 0.1 MAZA each, fee only, each to a
  fresh address of the operator's own wallet — one on 2026-11-29, and three on
  2026-12-03, the last of them made by this tree. The first was made through an agent
  host that had four tools (`get_status`, `preview_send`, `send`,
  `get_transaction`), a per-transaction cap and a per-day cap both set to
  0.1 MAZA (the limits were stated in coins then), and the payee pinned to
  one fresh address of the same wallet. A second payment that day was refused
  by the daily cap. The retry bug that run
  exposed is fixed, and the fix was re-checked against that same ledger: a
  retry now replays the recorded txid and spends nothing. The same transcript
  showed `preview_send` refusing the `note` that `send` takes, and reading the
  caps before the ledger; both are fixed (`RetryAfterSuccessTests`). A
  second review of that path found the preview token blind to the note, a
  note with space around it read differently by `preview_send` and `send`,
  and a confirm default that `get_status` did not announce; each is fixed
  and tested (`TokenNoteBindingTests`, `ConfirmDefaultVisibilityTests`), and
  `pay()` now admits one caller at a time (`OnePaymentAtATimeTests`). The
  dollar limits added since have run offline and on the demo chain; real money
  has now moved under them once, on an earlier tree than this one (0.1 MAZA
  with a cap of 0.00023651 USD in force, the replay answered from the ledger,
  and an over-cap amount refused before anything was built, signed or
  relayed). Two further fee-only mainnet transactions on 2026-12-04 exercised
  the restricted-coin spend path and the relay, costing 2,003 satoshis between
  them; their record is `docs/evidence-restricted/`.
- Live, read-only and testnet: RPC capture against a MazaCore **0.16.4**
  mainnet node (24 methods, credentials read in-process, never printed);
  testnet **0.16.3** daemon spawned by `tests/test_live_daemon.py` (3/3);
  public indexer through `tests/test_live_indexer.py` (1/1, merkle proof
  re-verified locally).
- Offline: 1125 tests in 53 modules — `test_sdist_completeness.py` 3 (the source distribution carries every file the release ships: each evidence bundle has its own manifest rule, every non-markdown file under docs/ is named by a rule, and the built sdist is checked against the tree file by file), `test_release_version.py` 4 (the release version is declared once: the packaging
  metadata and the package agree, the number is well formed, the user agent and the
  command line carry the same one, so a tag cannot describe bytes that disagree
  about their own version), `test_allowlist_required.py` 15 (a real-money server
  with no payee list refuses `send` with `payee_allowlist_unset` and reaches no backend, the
  preview blocks and mints no token, a listed payee is paid and an unlisted one is not, the
  simulated chain is not gated, no spending example leaves the list unset, and a relay is held
  to the list: no list refuses it, an unlisted or unnamed output refuses the whole transaction
  before the node is asked, a listed one is relayed, and the status warns when a relay has no
  list),
  `test_backends.py` 32 (fake transports, shape and
  error-translation locks, the admin passthrough and the backup file name
  refused before the node is asked), `test_send_flow.py` 26 (confirmation, payee pin,
  token persistence, retries, node down), `test_send_guards.py` 15 (token
  bound to the note, one payment at a time and the kept token, the
  confirm-default warning, the caps and the ledger on broadcast, the relay's own wording and its
  ledger after a fresh load, the payee named in the receipt and on a replay),
  `test_policy.py` 38 (the daily cap and the UTC-day boundary: each payment
  passes until the day is full, one exactly up to what is left passes, the cap
  resets at midnight UTC, and a restart keeps what was spent today; what counts
  as spent — a payment refused before broadcast is not charged, an outcome
  nobody knows is; over the per-transaction cap the preview tells both stories;
  nothing sent without caps; an unreadable ledger stopping all sending, at
  start until the server restarts; the ledger file — larger than four mebibytes
  refused without being parsed, exactly that size read, a foreign shape
  refused, one from before tokens existed loaded, a write that fails halfway
  leaving no temporary file, a ledger that cannot be written refusing the send
  with nothing sent, a token that cannot be recorded refusing it, and sending
  resuming by itself once the ledger is writable again; the state directory
  created for its owner alone; what `check()` requires of an amount — a
  positive whole number of satoshis, no more than the money supply, refused
  before any cap is consulted, and an unreadable ledger reported before a bad
  amount; and the life of a key — settling a key that was never reserved
  charges the amount given, a key reused for a different payment a conflict and
  never a replay, expiry one step past its day with the record deleted, used
  tokens remembered across a restart, a key bound to destination, amount and
  note, the ledger's day the UTC calendar day, and a damaged token stamp
  dropped at the next prune),
  `test_fixtures.py` 18 (the indexer's answers frozen on disk as anonymized
  captures: health, stats, block, transaction, address, proof, search and a
  missing record, each held to the keys it was captured with, and every
  64-hex id and every address in them a placeholder; the committed raw hex
  decoding to placeholders only and being what the masks leave behind; the
  scrub keeping the shape and the amounts and dropping the rest; nothing
  written for less than one whole transaction; an output with no script at
  all copied rather than refused; other hex blanked while short strings and
  numbers stay; and no capture reaching disk without the masks — a captured
  transaction scrubbed before it is written, and the committed fixtures
  being exactly what the writer hands back),
  `test_e2e_sdk_client.py` 3 (the protocol session, through the official SDK
  client where it is installed and the documented wire client where it is
  not, and `examples/sdk_client.py` run twice: with no third-party package at
  all and forced to the documented wire), `test_config.py` 17
  (a cap that is set is refused by name as configuration whatever the
  switches say — a sign, a separator, an exponent, a ninth decimal, an
  underscore — zero refused by name, well-formed caps passing with the
  switches off, a switch still needing both caps and the day still
  covering one payment; every switch reading the same words, an empty
  value counting as off, and the two timeouts read as numbers; the
  summary naming no secret and showing a URL without its credentials; and
  a table of 44 rows, read from the environment, that between them
  reach each of the 33 refusal statements of `config.py`, 14 of which no
  other test runs),
  `test_validation.py` 7 (a pattern matches the whole argument: a trailing
  newline is part of no key, file name or path segment; a daemon figure
  round-trips exactly below 2^26 MAZA), the five files of the limits work —
  `test_limits.py` 57 (the dollar amount grammar, the one the convert tool
  already reads; a conversion written out as integer arithmetic and rounded
  down at the satoshi; the value of coins rounded up; the pair's rules; and
  the stored file: owner-only, one file left behind, a pipe, a link or a
  directory in its place not trusted and a pipe not even opened, an
  oversized file not opened, a file that grew after it was inspected not
  parsed), `test_limits_file.py` 16 (the stored file as a file system may
   really treat it: a write that takes part of its body is asked for the
   rest, and one that takes nothing is a failure that leaves the old pair;
   a link or a pipe put in the path after the inspection is not followed
   and does not wait; a file replaced after it was opened is read as it was
   opened and judged by its own mode; the open without following a link and
   the read of no more than the cap plus one byte; the descriptor closed
   when the pair is returned, and when a read fails after the open),
  `test_limit_tool.py` 37 (a dollar limit through the dispatcher:
  it reaches the policy in satoshis at the held price; the status shows it
  in both units; a payment inside it goes through and one outside is
  refused, in dollars too, with the price it was converted at; the preview
  agrees; with no price held the policy holds no caps and sends are
  refused, and the same holds for a price marked stale until a fresh one
  is held (the preview refuses too, and the status names the age); a
  quote without its staleness mark is not converted at; a stale price
  changes nothing on a server limited in coins; the tool is listed for a
  capped server in either unit and not for an uncapped one; and what the
  configuration refuses),
  `test_limit_changes.py` 25 (changing the limits through the tool: a
  change takes effect at the next payment with no restart - a dollar pair
  converted there, and refused there if it buys no satoshi; one amount alone
  keeps the other; a day below the payment is refused and nothing changes;
  a change and a payment do not interleave; every change is in the audit
  trail while it is on (its default); a changed limit survives a restart; a
  file written by the command line is picked up; and a file that cannot be
  trusted refuses payments until it is written again),
  `test_limit_cli.py` 32 (the `limit` command:
  it shows the stored pair with its unit, changes both amounts and says
  what changed from what, leaves the file as it was on a refusal, `check`
  fails while the limits in force cannot be applied, a server already
  running re-reads the new pair at its next payment and the note printed
  says so rather than promising it will be applied (a dollar pair is
  converted there, and one that buys no satoshi refused there, so a coin
  pair is not hedged with a conversion that never happens), and a `check` run
  inside the process asks for no network and leaves no thread behind)
  and `test_demo_chain.py` 3 (a payment larger than the largest single coin is
  paid from several coins, one beyond the whole balance is still refused by
  name, and the edge that needs a second coin), and the five pure-module files:
  `test_uri.py` 24 (the `maza:` contract: both documented tightenings, the
  seven-character prefix, strict percent-decoding, duplicate parameters accepted
  in order with the later value winning, unknown and
  required parameters, the amount rules and their bound),
  `test_addresses.py` 20 (the chain parameters, the three BIP-173 vectors,
  each network and prefix, refused shapes, and why the two decoders are
  tried in their order), `test_money.py` 14 (the plain-decimal grammar, the
  supply limit, zero by permission, canonical and human forms, daemon
  figures), `test_fees.py` 13 (the node's constants, the cut toward zero,
  the tiny-size rule, each branch with its reason, the cap, dust) and
  `test_rawtx.py` 15 (a transaction assembled byte by byte in the test, each
  script class the decoder names, witnesses, the total as the gross value of
  the outputs, the supply limit — one output over it, and outputs that together
  exceed it — each early end named by what is missing, absurd counts, trailing
  bytes, and a marker without its flag not a witness transaction), and
  `test_merkle.py` 12 (a
  three-leaf root written out by hand, a second implementation of the tree,
  the last leaf paired with itself, the byte order at both ends, positions
  beyond the tree's width, malformed arguments, the tool's bound of 32
  sibling hashes), `test_audit.py` 34 (free text replaced by its length, a
  raw transaction by its hash, what a send line names, a relay line naming
  the transaction, the gross amount and the destinations too, the owner-only
  file,
  its tightening when found wider, a failing disk counted rather than
  raised, the bounded mirror, a line a disk takes in parts appended whole
  and a write that takes nothing counted a failure, and — through the
  dispatcher — a call, a
  refused call and a malformed call each leaving their line) and
  `test_registry.py` 15 (the tool sets a node, a wallet, the three switches
  and the demo chain expose, derived from the registry's own table; a failed
  probe; the destructive annotations; unknown arguments refused),
  `test_read_tools.py` 32 (the read side through the dispatcher: a block by
  height and by an upper-case hash, a seeded payment with its input, output
  and fee figures, an address outside the wallet, what `inspect` and
  `search` answer, a URI round trip, conversion at a quoted rate rounded
  down to a satoshi, a stale price shown with its age and not converted, a
  quote without its staleness mark not converted, the definitions that say
  so, no price off mainnet, the wallet's unspent outputs
  under each filter, history newest first, the toy chain mined, a digit
  that `int()` cannot read refused as an argument error, and a guard
  that no attribute of a backend takes the name of a method of the
  interface), `test_price.py` 22 (the price display's parsing and
  fetching half, offline, through a scripted fetch: the venue's pairs
  ranked by volume with a bad row dropped, the keyless dollar rates inside
  one time budget with a missing currency named, a configured key riding a
  header, a price that is finite, positive and bounded, the wire form
  with eight decimals rounded half up, and the stale refusal naming the other
  choice — a fresh quote from `get_price`, the two coin switches, and no
  pinned price — the same at both staleness gates) and `test_price_cache.py` 24 (its
  cache, through a fake clock: each source read again after its own
  interval, a clock that steps backwards, a stale and a dropped quote, a
  failed venue read keeping the old pairs and an empty one dropping them,
  the CoinMarketCap quote when the venue is down, one refresh round at a
  time, the fail-closed answer naming its reasons, and through the tools a
  real quote that went stale pricing no conversion and limiting no payment
  until both feeds have answered again), `test_selftest.py` 7
  (`maza-mcp selftest` runs inside this suite: it passes, its thirteen checks
  run in order, and a failing check is reported by name while the others still
  run; a run removes the directories its checks made, even when a check fails;
  the protocol check drives a failed call as a result and not as a protocol
  error; and the check fails when a call comes back any other way),
  `test_server.py` 48 (the
  protocol server on its own: one answer per request with the request's
  id, a request without a method refused instead of dropped, a
  notification and a client's own response left unanswered, the version
  negotiation, the output schema declared from the version that defines
  it, a refusal as a result and a malformed call as a protocol error, an
  unknown tool named with what does exist, a crash reported without its
  detail, the stdio loop line by line, the command line's exit codes
  0, 1, 2 and 3, a cap typo reported as configuration with the switch off
  and on, and `check` failing while the ledger is unreadable) and
  `test_schema.py` 21 (the validator: each of its seven
  types against the others' values, a boolean refused as a number, an
  integral float read as an integer, each bound, an undeclared and a
  missing argument named, errors collected, and the shipped tool schemas
  inside what the validator reads and closed to undeclared arguments).
  Three files talk to a server on loopback and assert on the bytes that
  arrived: `test_http.py` 37 (the fetcher: the request carries the
  headers, method and body it was given; a redirect is reported like any
  other status and is not followed; an error status hands back its body
  so an RPC error can be read; the body cap; a body that keeps coming
  ends at the deadline; a worker that cannot finish is not waited for and one
  that fails outright is named as the client's failure at once; no
  listener is unreachable; a body cut short of its declared length, a
  chunked body that ends mid-stream and a body that stalls are not
  answers; a HEAD answer and a 204 have no body whatever their
  Content-Length says; a Content-Length that is not a number does not
  break the fetch; and what a URL may contain — https anywhere, plain
  http on loopback alone, credentials, a foreign scheme or no host
  refused), `test_jsonrpc.py` 19 (the wire form: the request as JSON-RPC
  2.0 with its id; an amount written as eight-decimal text and a float
  parameter refused before any request is made; an RPC error raised with
  its code and message, cut to three hundred characters; no wallet is
  −18; a reply that is not an answer, an unauthorized answer named for
  401 and 403 alone, no answer, an oversized answer; the authorization
  header sent with credentials and left out without them; the cookie file
  read on every call; the logged URL keeping scheme, host and path and
  dropping the query; a parameter text or name spelled like an amount
  marker refused before any request is made; a URL this server will not
  fetch refused by the constructor) and `test_indexer.py` 77 (the indexer
  backend against its
  documented API: `received` summing incoming coins and counting a
  payment once it has its confirmations, the whole history read, an
  address with no history, the indexed height read once inside the cache
  window; `search` encoding its query, the unknown answer passed on, a
  query past 120 characters refused without a request; capabilities that
  offer reads, search and proofs and no wallet; a degraded indexer —
  stats that fail, an unhealthy one, a stalled crawler, another chain, a
  health answer without a height where the tip is needed, confirmations
  counted from the indexed height or left unknown, a missing block not
  found even when the tip cannot be read; a transaction whose input or
  output has no value read leaving that total and the fee unknown rather
  than counted as zero; and a height that is not a plain non-negative
  integer or not decimal digits refused before any request).
  Four stand a scripted node in for the daemon, for the backend that spends:
  `test_mazad_wallet.py` 12 (the wallet path asking for the payment with
  address, amount, note and no fee subtraction; the fee reported as what was
  paid whichever sign the node gives, left unknown when it names none, and left
  unknown without an exception once a payment it has accepted cannot be read
  back; a note over 100 characters stopping before the wire; a missing wallet,
  silence before anything is built and silence at the point of sending each
  named for what it is; the node's own refusals keeping their meaning and not
  retried; and a crash while the payment was being sent reported as an unknown
  outcome and charged to the day; and a note the request text cannot carry
  refused before the wire as a definite refusal that names the parameter —
  through the dispatcher too: not an unknown outcome, nothing charged, the same
  key free to be used again and another note under it a conflict),
  `test_mazad_restricted.py` 43 (the raw transactions the node model builds
  measure what the daemon measured — a raw input 41 bytes, a signed one 148; the
  restricted path's selection — confirmed coins of the named addresses in order,
  largest first, dust change refused before anything is signed, too little
  refused with what there is and what was needed — its build, signature and
  relay as three calls in that order, the inputs and outputs exactly the picked
  outpoints and the two amounts, the fee read off the measured size of the
  signed transaction, an incomplete signature, a non-transaction, an answer no
  longer than the raw transaction, a signature of some other transaction and a
  fee larger than the coins each stopping before the wire, six builds that do
  not settle refused when the last is under-funded, silence at the relay an
  unknown outcome; what the signature check does not see — a byte after the
  transaction — named by a test), `test_mazad_chain.py` 25
  (status with what is odd about the node said in its warnings; a block
  by height or by hash and a reference that is neither refused before
  the node is asked; a block the node does not have not found; a
  transaction with its input resolved and its fee worked out, a coinbase
  input named, an input the node cannot resolve leaving both totals
  unknown, a received payment that names no fee; silence reported as
  silence and not as a missing transaction; a transaction id that is not
  64 hex characters refused before the node is asked; search by address,
  by 64 hex characters, by height or as unknown text; and a proof built
  from the block the node returns) and `test_mazad_reads.py` 25 (unspent
  outputs sorted largest first and capped, a new address with its label,
  the transaction list keeping the sign of each amount and reporting the
  fee as what was paid, a raw transaction relayed as given, diagnostics
  with and without a fee estimate, a credentials failure or a locked
  wallet at the wallet probe keeping the node's own words, and the admin
  passthrough's bounds; a skip given with one address honoured inside that
  address's own rows, an address behind a full node window called
  truncated, an unreadable cookie file named as such with the node not
  asked, and a request the wire cannot carry refused as a definite
  refusal).
  Thirteen modules came later, from the line-by-line coverage readings and from
  the fixes they led to: `test_tool_refusals.py` 33 (the refusals and warnings
  the tools answer with, branch by branch, each sentence read as it comes back
  from the tool: what a preview lists as blocking — an address that is not one,
  one of another network, one off the operator's list, a wallet that cannot
  fund it — and what it only warns about — a fee larger than the payment, a
  fallback rate, a stale estimate, a large payment; the second lock's refusals,
  driven through the listing; what the status and the wallet report warn of, an
  unreadable ledger, failed audit writes, a locked wallet with a small keypool,
  a scope naming an address without a balance; `inspect_address` reporting the
  node's failure; a URI for another network; a price of zero; a conversion
  refused on a stale price, with its age; the proof notes;
  block references; dollar text; the two refusals of `broadcast_tx` before
  anything is relayed; a key reused for another payment on a confirming server;
  and a preview without a key, which is refused whatever the confirm step says, because
  send insists on a key),
  `test_tool_plumbing.py` 33 (what `handle()` does with what a tool hands back:
  no arguments, arguments that are not an object, a tool that raises plainly,
  the tool layer's own error codes kept, a summary that cannot be made, an
  answer that cannot be sent — reported as run, and the retry replaying it —
  and a payment the wallet took whose answer cannot be represented; the
  spendable balance, a restricted scope's counts and the fee estimate when the
  node cannot answer; a token dated in the future; the server's bounded memory
  of used tokens; the explorer link; a relayed transaction, its outputs
  labelled on this network, its decoding on a replay; the admin tools and
  `demo_mine` off the toy chain; and the one-line text of `get_status` and
  `get_address`: sending named as simulated where it is, the caps stated where
  sending is on, send off on a real chain, no figure quoted where the limits
  cannot be applied, each figure in its own place, the balance the result
  carries; and a payment on a real chain saying it was broadcast while its
  replay says nothing moved), `test_backend_routing.py` 36 (what `build()`
  assembles from a configuration; where a server with both a node and an
  indexer sends each call, both put on the server's network, and what happens
  when the indexer cannot answer — reported, and the node not asked behind its
  back; the status with the indexer's view added and another indexer more than
  a dozen blocks behind called out; a capability a backend leaves out named
  with how to get it; the base backend offering nothing; the error classes;
  and, over a scripted node, a payment preview: adding an indexer changes
  nothing in it, the estimate is the node's own quote and the fee is counted in
  the need, a node with no estimate of its own shown paying the fallback rate,
  and a wallet that covers the payment but not the fee refused before anything
  moves), `test_cli_exits.py` 14 (which code `maza-mcp` leaves with, and what
  it says: two for every command that loads a refused configuration; zero when
  the client goes away, for `list` in both forms, and for an interrupt; one for
  a tool that answers no and for a failed self-test; three for an unexpected
  failure, with the traceback shown under debug alone and only the true words
  turning debug on), `test_address_failures.py` 27 (the refusals of the address
  module, each driven by a string an outside source publishes: BIP-173's valid
  strings, its invalid ones and its invalid segwit addresses; the Bech32 rules
  at MazaCore 0.16.4; the conversions between bytes and five-bit words; a
  Bech32-shaped address that fails refused in one sentence — a wrong checksum,
  a mixed case, a program that breaks a segwit rule; another chain's prefix
  named by that prefix, and where the shape is not met no chain named and the
  string still read as base58), `test_demo_chain_edges.py` 20 (the toy chain's
  own refusals and small facts: a transaction paying out more than it takes in;
  an address with a damaged checksum refused with the inspector's reason and by
  send before any coin is counted; no raw transaction relayed; `received`
  counting every payment and honouring its confirmation floor; an id that names
  nothing on the chain unknown with a note; change below the dust limit folded
  into the fee and change at the limit paid back; and a simulated payment
  saying so in its note, its replay claiming no broadcast either),
  `test_mazad_errors.py` 16 (how a node's refusal is named for an agent: the
  codes are MazaCore's; `-5` with "Invalid" a bad address and `-8` with "out of
  range" a height the chain has not reached, each rule reading the node's text
  and so wider than the fact it stands for — pinned as it is; a long node text
  cut to 120 characters; the wallet faults named; rejected credentials and a
  silent node two different things; an unknown code keeping its number and the
  first 160 characters of its text; a refusal already in this vocabulary passed
  through as it is; and a transaction the node does not have said to be
  missing, not a bad address, once both of the node's lookups were made),
  `test_policy_housekeeping.py` 20 (what the ledger does around a reservation:
  keys whose day has passed forgotten by the next reservation and a key still
  inside its day kept; a write whose cleanup fails too reported by its first
  cause, the ledger writable again once the fault is gone; a reservation that
  could not be written not remembered, the reservations already in the ledger
  surviving a later one that cannot be written, an older failure of the same
  key still letting it be retried, and the same key paying once the ledger
  takes writes again; and the ordering the rename relies on - the file
  fsynced before the rename and the state DIRECTORY fsynced after it (the
  tests observe that ordering; they do not, and cannot, prove a crash
  outcome on every filesystem), and a directory flush that fails refused as a
  write that failed, with
  the key not remembered and sends refused until a write succeeds),
  `test_limits_writes.py` 13 (the stored limits replaced
  whole or not at all: a failure reported at the close a coded refusal that
  keeps the old file; a write and a close that both fail one coded refusal; a
  cleanup that cannot remove its temporary file still one; a permissions change
  and a rename that fail each leaving the old file; the temporary file made
  beside the file it replaces; the time stamped the one given or the clock's),
  `test_selftest_reporting.py` 12 (how the self-test reports: the verbose
  lines, quiet printing nothing and returning the same failures, an interrupt
  stopping the run, how the helpers `_raises`, `_expect_ok` and `_expect_error`
  turn a wrong answer into a failure, and a check that fails through a helper
  reported with the helper's words — over a stand-in of three checks, the real
  checks not run), `test_server_stdio.py` 9 (the stdio loop as the command line
  runs it, in this process: a version this server does not know asks for no
  structured answers; a version the server does not know gets a counteroffer
  naming every version it implements; one answer per request until stdin closes; a
  batch answered as one JSON-RPC array on the revisions that have batching and refused
  on the later ones), `test_fee_edges.py` 3
  (`get_fee` on a negative rate, MazaCore's second minimum-fee rule, cut toward
  zero as C++ divides) and `test_tool_catches.py` 2 (two escapes the dispatcher
  catches that no real tool produces: a `MoneyError` or a `UriError` let out by
  a tool answered as a coded refusal, proved with a stand-in tool).
  Each rule was shown to be enforced by its test: with the rule broken on
  a scratch copy the test went red (655 mutations across the 23 source
  files that carry those rules, none survived), and each mutant's death was
  read back to be a failed assertion in the test named for it and not a
  crash. Expected
  values in those files come from outside the code under test: the upstream
  source at tag 0.16.4 (commit 03e8f72, the version the mainnet node
  reports; the cited files are identical at v0.16.3), the three `bc1`
  vectors BIP-173 publishes, reference encoders written in the tests, the
  seed the toy chain's docstring states with its figures worked out by hand,
  the table `registry.py` states in its docstring, the indexer's own API
  document, and the daemon's byte layout measured on a scratch node and
  its error codes read from the upstream source at that tag; and, for the
  limits, the conversion written out as integer arithmetic in the test, a
  stand-in price feed, and the environment table extended to the new
  refusals. The suite passes on CPython 3.10 and 3.14.
- Merkle math cross-checked against live indexer `merkleroot`s (mainnet) and
  the daemon's own block roots (testnet), and offline against a reference
  implementation in `tests/test_merkle.py`, so a change in the byte order
  cannot pass the offline suite.
- Verified on the live mainnet node, and named here so that what it covers is
  read exactly: the restricted spend path (`listunspent` → `createrawtransaction` →
  `signrawtransaction` → `sendrawtransaction`) has now run against the live chain on
  the 0.1.1 bytes (this release's 0.1.2 bytes run read-only; see
  `docs/evidence-candidate/`), building and signing its own transaction from one named address's
  coin — `sendtoaddress` was never called on that path — and its record is in
  `docs/evidence-restricted/`. A scratch daemon still cannot mine, so it holds no
  coins to spend; the payments above went through the wallet path and the
  restricted one went through the raw path, and both are recorded. The
  check on a signed transaction decodes both transactions and compares them
  field by field: version, locktime, every input's outpoint and sequence
  number (which must be exactly the outpoints the build selected), and every
  output's value and script, in the built order. A substituted or reordered
  input or output, a locktime the build did not write, or a byte after the
  transaction is refused as `send_aborted` before the relay is called; the
  tests that name each shape are `test_a_byte_after_the_transaction_is_refused_
  before_the_wire` and its neighbours in `tests/test_mazad_restricted.py`. A
  relay through `pay()` has been exercised offline only. The dollar limits have moved
  real money once: the third payment above was made with a cap of 0.00023651 USD
  in force, its replay was answered from the ledger with no second payment, and
  an over-cap amount was refused before anything was built, signed or relayed.
  The first two payments were made under limits stated in coins, and the
  conversion itself has run against a stand-in price and on the demo chain.

## 6. Deliberately not built (yet)

- **Multi-sig / PSBT flows** — needs wallet-side design first.
- **A ceiling on the limits** — none, by the operator's decision: a limit is
  stated in the unit a person thinks in, and `set_spend_limits` takes any
  well-formed amount. What bounds a fooled agent is therefore not the limit
  but sending being off, the payee list and the wallet's balance.
- **SegWit-native send paths** — SegWit *verification* (addresses, script
  types) is supported; spending is p2pkh-first, which matches what the revived
  chain's usage actually looks like.
- **A default public explorer URL** — none of the candidates could be
  verified stable enough to hardcode; `MAZA_MCP_EXPLORER_URL` is there when
  one exists.
- **Notifications/subscription semantics** — MCP tools are request/response;
  chain-watching belongs in the host, polling `get_status`.
