# Decisions this server inherits

The MAZA product family keeps one decision log, and this server follows six of
its decisions. The full text of each is in that log, which is public:
https://github.com/SamiAhmed7777/maza-mobile-wallet (file DECISIONS.md). The
docstrings in this package cite "DECISIONS.md D<n>"; those are its numbers.
What follows is the short of each decision and where this package carries it
out. The code is the authority here: a line below that the code does not do is
a defect in this file, and the half that grades this file says so.

## D2 - trust model (light client)

On-device SPV is ruled out by the chain's own code; the family adopted
Electrum-style server merkle proofs. The finding used here: a block's identity
is the double-SHA256 of its serialized header in every proof-of-work era, so a
membership claim needs no PoW oracle.

What that does and does not settle: a locally re-computed branch proves the
transaction closes to the root the proof names. It does not prove that the root,
or the header carrying it, belongs to the canonical chain — a service that
supplies both the branch and the root proves only its own consistency. The
anchor is the caller's: a header it checked against its own node, or a
checkpoint it trusts. This package states which root it checked and leaves the
canonical-chain question to that anchor.

Carried out in `maza_mcp/merkle.py`.

## D4 - fees

The fee is what the chain's own minimum-fee chain says: no flat paytxfee, a
relay floor of 1000 sat/kB, a fallback rate of 10000 sat/kB when the node has
no estimate, and a cap of a tenth of a coin on what one transaction may pay.

Carried out in `maza_mcp/fees.py`.

## D5 - block timing

The target spacing is 120 seconds ("Maza: 2 minutes"), kept for user-interface
copy; the same number paces this package's simulated chain.

Carried out in `maza_mcp/backends/demo.py`.

## D14 - the maza: payment URI

The scheme is `maza:`; the address is everything before the first `?`; the
parameters are percent-decoded in order and later duplicates overwrite; the
amount follows the wallet's own units; label and message are carried.

Carried out in `maza_mcp/uri.py`.

## D18 - network parameters and the cross-network guard

The addresses of a network are its own: mainnet p2pkh 50 and p2sh 9, testnet
88 and 188, with the bech32 prefixes `maza` and `tmaza`. An address encoded
for one network can never be paid from another. This package also carries the
regtest pair, 140 and 19 with the prefix `rmaza`, from the same chain
parameters.

Carried out in `maza_mcp/addresses.py`, `maza_mcp/backends/__init__.py` and
`maza_mcp/config.py`.

## D19 - the price display

The price of MAZA is read on demand from the two public feeds the family
named, FreiExchange's summary and the CoinMarketCap quotes, with the key
riding a header; nothing is fetched at start-up and a fetch is bounded end to
end. The family kept this to a display price. This package extends it in one
place: a limit stated in dollars is converted at the held price, and a quote
older than fifteen minutes is refused for that conversion.

Carried out in `maza_mcp/price.py`, `maza_mcp/http.py` and
`maza_mcp/limits.py`.
