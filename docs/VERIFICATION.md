# Verification record

What has been verified on this tree, what found each defect, and what is still
unverified. The README states the result; this file keeps the history that
explains it. Figures here are the ones measured on the tree at the release
round named beside them; the tests themselves are the authority.

## The four real payments, and the two fee-only transactions after them

Four real mainnet payments have been made, all 0.1 MAZA and fee only, each to
a fresh address of the operator's own wallet: one on 2026-11-29, and three on
2026-12-03. The last of them was made by the 0.1.1 bytes this release publishes, and
0.1.2 differs from those bytes inside `maza_mcp/` and `tests/` by one line — the version
constant — so the send path that ran is the send path that ships
(`git diff v0.1.1 v0.1.2 -- maza_mcp/ tests/`, carried in full in `docs/evidence-candidate/05-diff-from-the-payment-bytes.md`). Its redacted
record is in
`docs/evidence-live/`. After those four, two further mainnet transactions were
made on 2026-12-04 to exercise the restricted-coin spend path and the relay
(`broadcast_tx`): both were fee-only, 0.0001 MAZA to a fresh address of the
operator's own wallet with the change returned to the same wallet, and together
they cost 2,003 satoshis. Their record is `docs/evidence-restricted/`. That is
six transactions, plus a seventh made by the 0.1.2 bytes this release ships (0.1 MAZA, fee 1,660
sats, replay without a second payment, over-cap probe refused at the preview) — seven in total, and
no further transaction is authorised. What
follows records the defects the first payment's transcript and later readings
found; each was fixed at the root after a test went red.

The third payment was the first made under a dollar limit — a cap of 0.00023651
USD per payment and per day, which admits one 0.1 MAZA payment and refuses a
second. Its idempotency key was replayed and answered from the ledger with no
second payment, and a second key for 0.5 MAZA was refused with the cap's own
code before anything was built, signed or relayed. The node saw `sendtoaddress`
once for the payment and nothing at all for the replay or the refusal. Its
redacted record is in `docs/evidence/` — `(cd docs/evidence && sha256sum -c
SHA256SUMS)` verifies it — and it proves one transfer of one amount to one
address of the operator's own wallet.

The candidate bytes have also been run against the mainnet node — read-only in
`docs/evidence-candidate/`, and in one real fee-only payment in `docs/evidence-live-012/` (0.1 MAZA,
fee 1,660 sats, replay without a second payment, over-cap probe refused at the preview). The
read-only record is
`docs/evidence-candidate/`: version 0.1.2 reported by the server, chain height 4507521 with
`ibd: false`, the wallet read at 11495.99860882 MAZA across 18 transactions, 13 node calls and
every one of them a read — the tap allowed no spend method and the server had no spend tool
enabled. It proves the shipping bytes work against mainnet; it spends nothing.

The fourth payment was made by the 0.1.1 bytes, under a dollar pair of 0.00015911 USD per
payment and per day, converted
at 0.00159106 USD per MAZA to 0.10000251 MAZA. Its idempotency key was replayed
and answered from the ledger with no second payment, and a second key for 0.5
MAZA was refused with the cap's own code. Its record is `docs/evidence-live/` —
`(cd docs/evidence-live && sha256sum -c SHA256SUMS)` verifies it.

### How this tree's identity is computed

Every file under the tree except `.git`, `__pycache__` and `*.pyc` is hashed; each row is
written as `"<sha256>  <relpath>"`; the rows are sorted by path; and the sha256 of the
concatenated text is the tree's manifest. The code-only manifest is the same over the tree
minus `README.md` and `docs/*.md`:

    find . -type f -not -path './.git/*' -not -name '*.pyc' -not -path '*/__pycache__/*' \
      | LC_ALL=C sort | xargs -d '\n' sha256sum | sed 's|  \./|  |' | sha256sum

The digest and file count of the exact bytes that were published are named in the release
commit's message, so a reader can recompute them and check they match. `docs/evidence/`
uses the same rule for the bundle it carries, and states its own digest the same way.

## The defects around the first payment

On mainnet, the same day as the first real mainnet payment recorded above: an AI agent host (Claude Code, every built-in
tool denied) with only `get_status`, `preview_send`, `send` and
`get_transaction`, and with the caps (stated in coins at the time) and the payee
pinned to exactly one payment. It made that one payment; a second that day was refused by the daily
cap. Its retry was refused instead of replayed — a bug the offline tests
had missed. It is fixed and regression-tested (`RetryAfterSuccessTests`),
and the fix was then verified against that same real ledger: a retry now
returns the recorded txid and spends nothing. The same transcript showed
`preview_send` refusing the `note` that `send` takes, and reading the caps
before the ledger; both are fixed and tested in that class.

A review of that transcript then found three more weaknesses in the same
path, each fixed and tested: the `preview_token` did not know the `note`, so
a `send` with another note could pay on it; `preview_send` read a note with
space around it as a different note from `send`; and `get_status` did not say
that no preview step was in force. `pay()` also admits one caller at a time
now: a second call while a payment is in flight is refused as `server_busy`,
charges nothing and keeps its preview token, so the retry its message asks
for goes through (`TokenNoteBindingTests`, `OnePaymentAtATimeTests`,
`ConfirmDefaultVisibilityTests`). A second review of that guard then found
that the token was marked used before the guard was taken; it is now marked
used inside it. A later reading of the broadcast path found two more: a
server with only `MAZA_MCP_ALLOW_BROADCAST` on skipped the caps, and a
successful relay was reported as `unknown_outcome` with its txid hidden.
Both are fixed and locked by `BroadcastCapTests`. Running the CLI on the
3.10 floor then showed that the one line a payment answers with named no
payee ("Sent … to None."): `send` now returns the address it paid
(`SendTextTests`). A sixth reading of the relay path asked for its own
wording: where to look for a relay whose outcome is unknown (the
transaction, by its id, since the wallet did not send it), which call to
repeat after a definite refusal, and that `broadcast_tx` has no preview
step. The tool says each of these now.

Two more defects were found the same evening by testing the configuration
that matters most — sending on, node not reachable — against a closed port,
and are fixed and regression-tested. The server process used to exit at
startup instead of starting and reporting the outage
(`NodeDownAtStartupTests`). And a `send` that failed on the wallet read
*before* the broadcast was charged to the day's cap as an unknown outcome;
that failure is now settled as definite and uncharged, while an outage during
the broadcast itself still counts as unknown and charged.

The node backend itself — the code that made the first payment — got its
first offline tests afterwards, against a scripted node: a scratch daemon
cannot mine here, and no real money was authorised beyond the payments
recorded at the top of this file.
They found six defects in it, each fixed and locked by a test that went red
first. The wallet path reported the fee with the daemon's minus sign. A
restricted payment that could not leave a non-dust change was signed six
times before being refused. The signed transaction went to the relay with
no check of its shape. A fee the node could not report readably escaped
as an exception after the payment had been accepted. A block reference
that was not hex went to the node. Odd node answers crashed the read tools
instead of leaving a total unknown. The check on a signed transaction decodes both transactions and compares
them field by field — version, locktime, every input's outpoint and
sequence number, every output's value and script, in the built order — and
refuses anything else as `send_aborted` before the relay is called,
including a byte after the transaction. The restricted path has since made its
first payment on a real daemon, by the 0.1.1 bytes: it built, signed and
broadcast a transaction from one named address's coin on the live mainnet node,
with `sendtoaddress` never called, and the record is in
`docs/evidence-restricted/` (its own `01-preconditions.md` records
`serverInfo.version` 0.1.1).

The limits then became adjustable and were stated in dollars, and that work
was checked the same way. Its tests found two defects, each fixed at the
root after a test went red. On the demo chain a payment larger than the
largest single coin failed with `demo: outputs exceed inputs` although the
wallet held several times that amount: the coin selection folded a change
that had gone negative into the fee (`test_demo_chain.py`). And the summary
an agent reads after a payment showed what was left of the day in coins as
stale or missing on a server with dollar limits (`test_limit_changes.py`).
Mutation testing then measured the new rules: the battery grew from 237
to 323 mutants across 21 source files, each killed by the test named
for it and each for that reason; four mutants that tests written before the
feature already killed were dropped from it rather than kept. The
coverage-gap work that followed took the battery to 625 mutants across 23
source files, and the fixes of the final review to 641: sixteen mutants for
as many new statements, none survived, and each death was read back to be a
failed assertion in the test named for it. A further review found a dollar
limit converted at a price held for up to a day; the operator decided on
fifteen minutes, then refuse, and that rule with its two callers took the
battery to 653: twelve mutants on its new statements, and two older
ones re-pointed at the line the fix extended, none survived. A later review
found the address that receives a payment's change was never checked, while
the two other operator addresses were; that check, and the two mutants on it,
took the battery to 655, none survived. The self-test
gained a further check (thirteen in all): a dollar limit held against a
stand-in price. Real money has now moved under a dollar limit — the third payment above was
made with the caps stated in dollars, and the cap refused an over-cap payment.

One more defect was found by a crash, not by a test. One run of the suite
on the 3.10 floor ended in a segmentation fault; three re-runs of the same
package passed. The cause was in the tests: a `check` command run inside the
test process started a price round on a background thread, which asked the
public feeds; the thread outlived its test, and a later test's restore of the
process environment met it inside libc. The command line's test gateway now
answers the price feeds `unreachable`, so a round takes its real course
without a socket, and a test states that a `check` run inside the process
asks for no network and leaves no thread (`test_limit_cli.py`). The product
needed no change: run as a real process the command line exits and its
threads end with it, and nothing in the package writes the environment. The
pre-publish check that ran the crashed suite had reported it at exit 0; it
now exits 1, naming any step that must pass and did not.

The last defect of the round was found by the judge, reading the shipped
examples rather than the code: the cashier example switched real mainnet
spending on and left `MAZA_MCP_ALLOW_TO` unset, and its own description said
paying any address was intentional. The product rule is now the opposite, and
it is a rule of the tool layer, not of the example: a server that can spend
real coins has no default payee, so with no list `send` is refused
`payee_allowlist_unset` before the preview token, the ledger or the backend is
reached, and `preview_send` reports the same block and mints no token. The
simulated chain is not gated (its money is fake and every result says so).
`broadcast_tx`, which relays bytes signed elsewhere, was left outside the list
at that point, and a later judge's reading found that hole: a server with a
list and a relay could pay any address. It is closed on the decoded bytes,
before the caps, the ledger and the node: with no list the relay is refused
`payee_allowlist_unset`, an output whose address is off the list (change
included) refuses the whole transaction with `broadcast_payee_not_allowed`, and
so does an output carrying value whose script names no address the server can
check. `get_status` warns when broadcasting is on without a list, and a relay's
audit line now carries the txid, the gross amount and the destinations, as a
payment's line does. The cashier example now names its payees and states the
safe setup, the
self-test carries the rule as its own check (`payee list required`), and
`tests/test_allowlist_required.py` pins the refusal, the zero backend calls,
the boundary with the simulated chain, the relay's outputs and the examples
themselves.

## The descriptor-churn run

The verification chain runs `tests/test_limits_writes.py` 60 times with a
thread beside it that opens and closes one descriptor continuously (the
`fd-race` step). Its first run failed 60 of 60: the module's trace of the
write's own system calls also took the other thread's opens and closes, and two
tests judged a descriptor by its number, which that thread can take for its own
file. The write sequence itself was right in every run — the temporary file is
flushed, closed, renamed, and the directory flushed after it (the ordering the
system calls show; durability across a power cut is not something a test can
establish). The tests were
not thread-scoped. They now record only the calling thread's calls and judge a
descriptor by what it points at; a regression test
(`test_a_thread_opening_descriptors_beside_the_write_does_not_enter_the_record`)
runs the durability trace beside a churning thread. The check now ends 60 of 60
OK, and the chain exits nonzero if any step other than the tree sweep does not.

## The SDK example without the SDK

The judge's last reading of the shipped examples found `examples/sdk_client.py`
exiting 1 in a clean environment: it imported the official `mcp` SDK and
stopped when the package was absent. The example now needs nothing beyond
Python 3.10. It uses the official SDK when that package is importable, and
otherwise speaks the documented newline-delimited JSON-RPC 2.0 on stdio with
the standard library — the same messages the SDK sends — and it exits 0
either way. `MAZA_MCP_EXAMPLE_FORCE_STDLIB=1` forces the no-SDK path, and two
tests in `tests/test_e2e_sdk_client.py` run it with no third-party package at
all (`python -S`) and forced to the documented wire. The pre-publish record's
`SDK310_EXIT` figure is only the 3.10-floor-without-SDK case and not a
must-pass step: it is informational (`SDK310_OPTIONAL=1`) and does not gate
the release.
