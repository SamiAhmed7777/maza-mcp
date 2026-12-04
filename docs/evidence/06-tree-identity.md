# The tree's identity at the moment of the payment

The rule: for every file under the tree (this run: `<tree>`, the operator's working tree) except `.git`,
`__pycache__` and `*.pyc`, hash the file; write `"<sha256>  <relpath>"`; sort the rows by path; sha256 the
concatenated text. The CODE-ONLY manifest is the same over the tree minus `README.md` and `docs/*.md`.

| computed | code-only | files | full | files |
|---|---|---|---|---|
| at the start of the run | `60db26f3c71eaeafb6c8c2436b0db315bd6dcab3c5f38b6e5b37a0b962b4ec4a` | 100 | `43b8c86b80068fa8a1cf52223dc98aaa8480d29c507c0710787e97ed32d1bf7a` | 105 |
| in-process, 1 s before the `send` (2026-12-03T19:44:34Z) | `60db26f3c71eaeafb6c8c2436b0db315bd6dcab3c5f38b6e5b37a0b962b4ec4a` | 100 | `43b8c86b80068fa8a1cf52223dc98aaa8480d29c507c0710787e97ed32d1bf7a` | 105 |
| immediately after the `send` | `60db26f3c71eaeafb6c8c2436b0db315bd6dcab3c5f38b6e5b37a0b962b4ec4a` | 100 | `43b8c86b80068fa8a1cf52223dc98aaa8480d29c507c0710787e97ed32d1bf7a` | 105 |
| at the end of the session | `60db26f3c71eaeafb6c8c2436b0db315bd6dcab3c5f38b6e5b37a0b962b4ec4a` | 100 | `43b8c86b80068fa8a1cf52223dc98aaa8480d29c507c0710787e97ed32d1bf7a` | 105 |

The code that made the payment is therefore the code whose digest is above, and the documents did not
move either: full and code-only are both identical across the four computations.

Filesystem litter: `none` — no `__pycache__`, no `*.pyc`. The run used `python3 -B` and
`PYTHONDONTWRITEBYTECODE=1`, and nothing in the tree was edited.

The working tree carries uncommitted changes relative to its `HEAD` (`e008352`), so the manifest above —
not a commit id — is this tree's identity. A reader who has the tree can recompute both digests with the
rule stated at the top of this file and compare them with the two values above.
