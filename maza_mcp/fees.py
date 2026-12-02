"""Fee arithmetic - MazaCore's own GetMinimumFee chain, step for step.

Source: MazaCore at tag 0.16.4 (commit 03e8f72, the version the mainnet node
reports; the files cited here are identical at v0.16.3, the pin of
maza-mobile-wallet/DECISIONS.md **D4**):

    payTxFee 0 (wallet.h:47) -> estimateSmartFee when the node has data ->
    fallbackFee 10000 sat/kB (wallet.h:49) when it has none -> floor
    GetRequiredFee = max(minTxFee 1000, minRelay 1000 sat/kB)
    (wallet/fees.cpp:16-19, validation.h:53, wallet.h:53) -> cap maxTxFee
    0.1 MAZA (validation.h:55).

One branch is NOT mirrored: the mempool-minimum step
(wallet/fees.cpp:59-63). It is the node's own on the ``sendtoaddress``
path. On the MAZA_MCP_SPEND_FROM path a transaction below it is refused
by the node's relay (a definite failure) instead of being sent.

CFeeRate::GetFee is ``nSatoshisPerK * nSize / 1000`` - truncating, never
rounded up (policy/feerate.cpp:23-38). Dust: an output below
``dustRelayFee.GetFee(34 + 148)`` = 546 sat is dust at the default
3000 sat/kB (policy.cpp GetDustThreshold); a change output that small is
folded into the fee, as the wallet does.

Everything is integer satoshis.
"""

from .money import COIN

FALLBACK_FEE_PER_KB = 10000  # wallet.h:49 DEFAULT_FALLBACK_FEE
MIN_RELAY_FEE_PER_KB = 1000  # validation.h:53 DEFAULT_MIN_RELAY_TX_FEE
MIN_TX_FEE_PER_KB = 1000     # wallet.h:53 DEFAULT_TRANSACTION_MINFEE
MAX_TX_FEE_SATS = COIN // 10  # validation.h:55 DEFAULT_TRANSACTION_MAXFEE = 0.1 COIN
DUST_RELAY_FEE_PER_KB = 3000  # policy.h:46 DUST_RELAY_FEE

INPUT_SIZE = 148  # a P2PKH input's worst-case serialized size (Core's own figure)
OUTPUT_SIZE = 34  # a P2PKH output
BASE_SIZE = 10  # version + input count + output count + locktime


def get_fee(rate_per_kb, size):
    """CFeeRate::GetFee: rate * size / 1000, cut toward zero as C++ divides;
    1 sat for a tiny non-zero size at a positive rate."""
    size = int(size)
    product = int(rate_per_kb) * size
    fee = product // 1000 if product >= 0 else -((-product) // 1000)
    if fee == 0 and size != 0:
        if rate_per_kb > 0:
            fee = 1
        elif rate_per_kb < 0:
            fee = -1
    return fee


DUST_LIMIT_SATS = get_fee(DUST_RELAY_FEE_PER_KB, OUTPUT_SIZE + INPUT_SIZE)  # 546


def _size(size):
    """A serialized size in bytes: a positive integer, or ValueError.

    Checked before any arithmetic so that a negative size cannot produce a
    negative fee: a size is never negative and a zero-byte transaction is not
    a transaction.
    """
    if isinstance(size, bool) or not isinstance(size, int):
        raise ValueError("size must be a positive integer number of bytes, got %r" % (size,))
    if size <= 0:
        raise ValueError("size must be a positive integer number of bytes, got %d" % size)
    return size


def _count(value, what):
    """An input or output count: a non-negative integer, or ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s must be a non-negative integer, got %r" % (what, value))
    if value < 0:
        raise ValueError("%s must be a non-negative integer, got %d" % (what, value))
    return value


def estimate_size(n_inputs, n_outputs):
    """Core's coin-selection estimate for a P2PKH transaction.

    Both counts must be non-negative integers; a negative count raises
    :class:`ValueError` rather than shrinking the estimate below a real
    transaction's size.
    """
    return BASE_SIZE + INPUT_SIZE * _count(n_inputs, "n_inputs") + OUTPUT_SIZE * _count(n_outputs, "n_outputs")


def minimum_fee(size, estimate_per_kb=None):
    """GetMinimumFee's cold-start chain -> (fee_sats, reason).

    ``size`` must be a positive integer number of bytes; anything else raises
    :class:`ValueError`. ``estimate_per_kb`` is what ``estimatesmartfee``
    returned (None or a non-positive number means "no data"). ``reason`` is
    Core's own FeeReason name for the branch that decided: estimate / fallback
    / required / maxtxfee.
    """
    size = _size(size)
    if estimate_per_kb and estimate_per_kb > 0:
        rate, reason = int(estimate_per_kb), "estimate"
    else:
        rate, reason = FALLBACK_FEE_PER_KB, "fallback"
    fee = get_fee(rate, size)
    required = max(get_fee(MIN_TX_FEE_PER_KB, size), get_fee(MIN_RELAY_FEE_PER_KB, size))
    if required > fee:
        fee, reason = required, "required"
    if fee > MAX_TX_FEE_SATS:
        fee, reason = MAX_TX_FEE_SATS, "maxtxfee"
    return fee, reason
