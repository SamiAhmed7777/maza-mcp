# Verification record

What has been verified on this tree, what found each defect, and what is still
unverified. The README states the result; this file keeps the history that
explains it. Figures here are the ones measured on the tree at the release
round named beside them; the tests themselves are the authority.

## The one real payment and the defects around it

On mainnet, the same day as the one real mainnet payment above: an AI agent host (Claude Code, every built-in
tool denied) with only `get_status`, `preview_send`, `send` and
`get_transaction`, and with the caps (stated in coins at the time) and the payee
pinned to exactly one payment. It made that one real payment; a second was refused by the daily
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

The node backend itself — the code that made the payment above — got its
first offline tests afterwards, against a scripted node: a scratch daemon
cannot mine here, and no real money was authorised beyond that one payment.
They found six defects in it, each fixed and locked by a test that went red
first. The wallet path reported the fee with the daemon's minus sign. A
restricted payment that could not leave a non-dust change was signed six
times before being refused. The signed transaction went to the relay with
no check of its shape. A fee the node could not report readably escaped
as an exception after the payment had been accepted. A block reference
that was not hex went to the node. Odd node answers crashed the read tools
instead of leaving a total unknown. One limit is stated rather than
hidden: the check on a signed transaction sees that it is hex, longer
than the transaction that was built, and carries that transaction's
outputs byte for byte — it does not parse the inputs. And the restricted
path has still to make its first payment on a real daemon.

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
stand-in price. No real money has moved under a dollar limit yet — the
payment above was made while limits were stated in coins.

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

## The descriptor-churn run

The verification chain runs `tests/test_limits_writes.py` 60 times with a
thread beside it that opens and closes one descriptor continuously (the
`fd-race` step). Its first run failed 60 of 60: the module's trace of the
write's own system calls also took the other thread's opens and closes, and two
tests judged a descriptor by its number, which that thread can take for its own
file. The write sequence itself was right in every run — the temporary file is
flushed, closed, renamed, and the directory flushed after it. The tests were
not thread-scoped. They now record only the calling thread's calls and judge a
descriptor by what it points at; a regression test
(`test_a_thread_opening_descriptors_beside_the_write_does_not_enter_the_record`)
runs the durability trace beside a churning thread. The check now ends 60 of 60
OK, and the chain exits nonzero if any step other than the tree sweep does not.
