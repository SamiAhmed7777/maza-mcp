# The binding: the code that made the payment is the code that ships

This bundle is DOCUMENTATION: it lands in `docs/evidence-live/` and touches neither `maza_mcp/` nor
`tests/`. So the production package that made the payment must be byte-identical to the production
package after the bundle was written.

| | files | sha256 |
|---|---|---|
| production package (`maza_mcp/` + `tests/`) **before** the payment | 94 | `8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a` |
| production package (`maza_mcp/` + `tests/`) **after** the bundle was written | 94 | `8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a` |
| per-file diff of `maza_mcp/` and `tests/` against the tree that made the payment | — | **empty** (0 changed lines) |

**That is the binding.** The money path that ran is the money path that shipped 0.1.1: the same 94
files, the same digest, no line changed. It is NOT the digest of 0.1.2, and this file does not claim
it is: 0.1.2's production package is
`834d53eecd3549db60b153a23ebc5d44afb443e5ca0e9328005df2fad7da8349`, and the only difference between
the two is the version constant (see the note at the end of this file). The published tree's FULL and CODE-ONLY manifests are larger than the
ones above — the release reconciled its documents after this bundle was written, and every evidence
bundle carries two non-markdown files — but that movement is documentation only. The row that binds
the payment to the shipped code is the production-package row, and it has not moved.

| manifest | before the payment | after the bundle was written |
|---|---|---|
| code-only (`README.md` and `docs/**/*.md` excluded) | 106 files `dc458e568ee26254900858cdbbaf203604d1fdfe070764f83c2632350bda3b16` | 108 files — the movement is itemised below |
| full (every file) | 125 files | 135 files |

The **code-only** manifest moved only in documentation and build metadata. Diffing the two row sets:
**1 row(s) removed, 3 row(s) added**; added `docs/evidence-live/SHA256SUMS`, `docs/evidence-live/manifest.txt`; modified `MANIFEST.in`; no row
removed without being re-added. Rows under `maza_mcp/` or `tests/` in that diff: **none**.
`MANIFEST.in` was edited with the operator's authorisation so the sdist carries this bundle's
`SHA256SUMS` and `manifest.txt`; the sdist-completeness test passes on that edit.

The **full** manifest grew from 125 files to 135 — exactly this bundle's ten files (eight documents,
`manifest.txt`, `SHA256SUMS`). `MANIFEST.in` was edited in place, not added. Its digest is not restated
here because this file is itself one of the files it would cover, and a digest cannot contain its own
hash.

## After this bundle was written: the 0.1.2 version bump

This bundle was written when the shipping version was 0.1.1, and the rows above bind the payment to
the 0.1.1 production package. The release that carries this bundle as 0.1.2 changes exactly one line
inside `maza_mcp/` — the version constant — and nothing at all in `tests/`:
`git diff v0.1.1 v0.1.2 -- maza_mcp/ tests/` prints `1 1 maza_mcp/__init__.py` and no other row. So
the production package that made the payment is the production package that ships, except for the
number it calls itself.
