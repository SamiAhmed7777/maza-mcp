"""Merkle proof construction and verification for MAZA blocks.

Ported from the MAZA lean indexer (maza_indexer/proofs.py and verify.py),
whose semantics are Bitcoin Core's own (MerkleCompanion):

* Pairing is ``double_sha256(left + right)``; an odd node is paired with
  itself.
* Hashes cross this module's API in DISPLAY order (the daemon's spelling:
  reversed internal digest). The climbing is done in INTERNAL order.
* A branch of L levels proves a tree of width 2**L, so a position at or
  beyond that width is unprovable.

MAZA block identity is double-SHA256 of the serialized header for every
block in every PoW era (MazaCore primitives/block.cpp:18-21; DECISIONS.md
D2) - MinotaurX/Hive affect mining validity only, so no PoW oracle is
needed to verify membership.

Where ``merkleroot_hex`` came from is the caller's business, and it is the whole
difference between a proof and a restatement: this module only says whether the
arithmetic closes. A root supplied by the same service that supplied the branch
proves indexer-internal consistency, not membership - anchor the root in a source
you trust (a block header you checked yourself, a checkpoint) before calling the
result verification.
"""

import hashlib


def double_sha256(data):
    """Raw double SHA-256, INTERNAL byte order."""
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def _internal(display_hex):
    return bytes.fromhex(display_hex)[::-1]


def _display(internal):
    return internal[::-1].hex()


def merkle_branch(txids, target_index):
    """Sibling hashes for leaf ``target_index`` (display hex, leaf level up).

    ``txids`` is the block's tx list in display order. Returns
    ``(branch, position)`` where ``position`` is the leaf index the verifier
    climbs from - exactly what a proof carries.
    """
    if not txids:
        raise ValueError("empty tx list has no merkle branch")
    if not 0 <= target_index < len(txids):
        raise ValueError("target_index %d out of range" % target_index)
    level = [_internal(t) for t in txids]
    pos = target_index
    branch = []
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])  # odd node duplicates itself
        branch.append(level[pos ^ 1])
        pos //= 2
        level = [double_sha256(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return [_display(b) for b in branch], target_index


def merkle_root(txids):
    """The root a tx list hashes to, in display order hex."""
    if not txids:
        raise ValueError("empty tx list has no merkle root")
    level = [_internal(t) for t in txids]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [double_sha256(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return _display(level[0])


def is_hex64(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)


def verify_merkle_proof(txid_hex, merkleroot_hex, branch, pos):
    """True iff ``txid_hex`` climbs ``branch`` to ``merkleroot_hex`` at leaf
    position ``pos``. Pure arithmetic - no storage, no network. Malformed
    input is False here; the strict argument checks live in
    :func:`check_proof_arguments` so callers can tell "unprovable" from
    "malformed"."""
    try:
        check_proof_arguments(txid_hex, merkleroot_hex, branch, pos)
    except ValueError:
        return False
    current = _internal(txid_hex)
    for sibling_hex in branch:
        sibling = _internal(sibling_hex)
        if pos & 1:
            current = double_sha256(sibling + current)
        else:
            current = double_sha256(current + sibling)
        pos >>= 1
    return _display(current) == merkleroot_hex.lower()


def check_proof_arguments(txid_hex, merkleroot_hex, branch, pos):
    """Raise ValueError naming the first malformed proof argument."""
    if not is_hex64(txid_hex):
        raise ValueError("txid must be exactly 64 hex characters")
    if not is_hex64(merkleroot_hex):
        raise ValueError("merkleroot must be exactly 64 hex characters")
    if not isinstance(branch, list) or not all(is_hex64(x) for x in branch):
        raise ValueError("branch must be a list of 64-hex-character strings")
    if isinstance(pos, bool) or not isinstance(pos, int) or pos < 0:
        raise ValueError("pos must be an integer >= 0")
    if pos >= 2 ** len(branch):
        raise ValueError("pos must be < 2**len(branch) (%d)" % (2 ** len(branch)))
