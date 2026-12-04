# Preconditions, checked before any money moved

## The tree's identity, computed from the tree itself

The rule: for every file under the tree except `.git`, `__pycache__` and `*.pyc`, hash the file; write
`"<sha256>  <relpath>"`; sort the rows by path; sha256 the concatenated text. The CODE-ONLY manifest is
the same over the tree minus `README.md` and `docs/*.md`.

| manifest | digest | files |
|---|---|---|
| code-only | `60db26f3c71eaeafb6c8c2436b0db315bd6dcab3c5f38b6e5b37a0b962b4ec4a` | 100 |
| full (documents included) | `43b8c86b80068fa8a1cf52223dc98aaa8480d29c507c0710787e97ed32d1bf7a` | 105 |

Computed: once at the start of the run, again in-process **2026-12-03T19:44:34Z, one second before the `send` that
paid**, again immediately after it, and again at the end of the session. All four computations are
identical, and the digest equals the value the run was authorised against — no drift, no document-only
difference to explain.

Filesystem litter check: no `__pycache__` directory and no `*.pyc` file exists anywhere in the tree
(`litter: []` in the run record), before or after the run. The run used `python3 -B` and
`PYTHONDONTWRITEBYTECODE=1` throughout, so nothing was written into the tree.

## The test suite, on these bytes

```
cd <tree> && PYTHONPATH=<tree>:<tree>/tests PYTHONDONTWRITEBYTECODE=1 \
  python3 -B -m unittest discover -s tests -p 'test_*.py'
```

Run twice on the identical tree (the manifests above are the same before and after, so the second run is
evidence about the same bytes):

| when | its own report |
|---|---|
| before the payment (start of this session) | `Ran 1122 tests in 13.382s / OK (skipped=4)` |
| after the payment, 2026-12-03T19:46:18Z → 2026-12-03T19:46:35Z | `Ran 1122 tests in 15.412s / OK (skipped=4)` |

Both runs reported 1122 tests, OK, 4 skipped — the count the run was authorised against, and the
count of the tree at the time. The tree this release publishes has 1129 tests: seven more, added
after that run — `tests/test_release_version.py` (4) and `tests/test_sdist_completeness.py` (3).
The release packet's suite transcript states the current count for the current bytes. The
production package — the code that moves money — is unchanged between them, apart from those
two added test modules; `docs/evidence-live/` states the digest that binds it.

## The document check

```
python3 -B <judge tooling>/publish/doc_claims.py <tree>
```

exit 0, last line: `VERDICT: every stated figure matches the tree` (run 2026-12-03T19:45:18Z, after the
payment; it is a read-only check and the tree's manifests were recomputed unchanged afterwards).

## What was NOT part of this gate, stated plainly

The suite and the manifest check ran before the spend. The document check was run **after** the payment,
not before it: it reads documents, moves nothing, and the tree it read is the tree whose manifests are
recorded here as identical before and after. It is disclosed rather than presented as a pre-spend gate.
