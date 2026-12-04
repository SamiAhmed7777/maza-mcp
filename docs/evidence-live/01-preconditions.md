# The tree before the spend

Recomputed from the tree itself at 2026-12-03T23:49:11Z, immediately before the server was started.

| manifest | files | sha256 |
|---|---|---|
| full (every file of the tree, `.git` and `__pycache__` excluded) | 125 | `f314c35ea79d2f10aee253a138e37876627f39f4355d2c225a7ac827da2ffae6` |
| code-only (the tree minus `README.md` and every `docs/**/*.md`) | 106 | `dc458e568ee26254900858cdbbaf203604d1fdfe070764f83c2632350bda3b16` |
| production package (`maza_mcp/` + `tests/`) | 94 | `8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a` |

**How these three digests relate to the published tree.** The tree had 125 files at this moment.
The tree this release publishes has 135 files: after this payment, ten files were added — this
bundle's own ten files, in `docs/evidence-live/` — and no file was edited. So the FULL and
CODE-ONLY manifests of the published tree differ from the ones above, and that difference is
exactly this bundle's own files.

The **production package** does NOT differ: `maza_mcp/` and `tests/` are byte-identical, digest
`8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a` before the payment and after
the bundle was written. That is the digest that matters, because the production package is the
code that moves money, and it is what a reader must check to know that the payment was made by
the code that ships. `06-tree-identity.md` shows that diff.

The recipe is the release's own:

```sh
find . -type f -not -path './.git/*' -not -name '*.pyc' -not -path '*/__pycache__/*' \
  | LC_ALL=C sort | xargs -d '\n' sha256sum | sed 's|  \./|  |' | sha256sum
```

**Quietness.** Files under the tree modified in the three minutes before the check: **0**. The
newest file in the tree was `README.md`, last written well before the gate. The tree was not moving
when the money moved.
