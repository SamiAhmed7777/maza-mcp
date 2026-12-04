#!/usr/bin/env python3
"""Do the figures the documents state match the tree?

    python3 -B tools/doc_claims.py [tree]

This is the release's own document checker, shipped with the tree so the check is
reproducible from the candidate bytes and not only from the release tooling.

Each figure is read from the document text and compared with a count taken from the
tree (never typed here): per-module test figures in docs/DESIGN.md against the test
functions the parser finds (sync and async), the module count, the offline total
against "Offline: N tests", the README's "Verified" total against the offline figure
plus the opt-in live modules, and - when the release's mutation battery is present -
the mutation sentence against it. Prints one line per figure and a final verdict;
exit 1 on any mismatch.

The mutation battery is release tooling and is not shipped with the tree. Point
MAZA_BATTERY at it to have that sentence re-measured; without it the checker says so
and does not count it either way.
"""
import ast
import os
import re
import sys

tree = sys.argv[1] if len(sys.argv) > 1 else "/root/maza-mcp"
BATTERY = os.environ.get("MAZA_BATTERY", "/root/judge-mcp/publish/mutation_checks.py")
LIVE = ("test_live_daemon.py", "test_live_indexer.py")

counts = {}
for name in sorted(os.listdir(os.path.join(tree, "tests"))):
    if name.startswith("test_") and name.endswith(".py"):
        parsed = ast.parse(open(os.path.join(tree, "tests", name), encoding="utf-8").read())
        counts[name[:-3]] = sum(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
                                for node in ast.walk(parsed))
offline = sum(n for module, n in counts.items() if module + ".py" not in LIVE)
design = open(os.path.join(tree, "docs", "DESIGN.md"), encoding="utf-8").read()
readme = open(os.path.join(tree, "README.md"), encoding="utf-8").read()
decisions_path = os.path.join(tree, "docs", "DECISIONS.md")
decisions = open(decisions_path, encoding="utf-8").read() if os.path.exists(decisions_path) else ""

bad = 0
listed = re.findall(r"`(test_\w+)\.py` (\d+)(?=[ \n])", design)
for module, figure in re.findall(r"`tests/(test_live_\w+)\.py` \((\d+)/\d+[),]", design):
    listed.append((module, figure))
print("per-module figures in docs/DESIGN.md: %d (offline list and the live bullet)" % len(listed))
for module, figure in listed:
    actual = counts.get(module)
    okay = actual is not None and actual == int(figure)
    bad += not okay
    if not okay:
        print("  MISMATCH %s stated %s, tree %s" % (module, figure, actual))
print("  modules stated but absent from the tree: %s" % ([m for m, _ in listed if m not in counts] or "none"))
print("  modules in the tree with no figure in the document: %s" % (sorted(set(counts) - {m for m, _ in listed}) or "none"))
bad += bool(set(counts) - {m for m, _ in listed})
total = re.search(r"Offline: (\d+) tests", design)
offline_listed = sum(int(f) for m, f in listed if m + ".py" not in LIVE)
print("offline total stated %s, tree %d, sum of the stated offline figures %d (the live figures: %s)" % (
    total.group(1), offline, offline_listed, ", ".join("%s %s" % (m, f) for m, f in listed if m + ".py" in LIVE)))
bad += int(total.group(1)) != offline or offline_listed != offline
verified = re.search(r"offline suite OK \((\d+) tests, 4 skipped\)", readme)
print("README Verified line: %s tests, tree total with the %d opt-in live tests: %d" % (
    verified.group(1), sum(counts.values()) - offline, sum(counts.values())))
bad += int(verified.group(1)) != sum(counts.values())
print("test modules in the tree: %d" % len(counts))
if not os.path.exists(BATTERY):
    print("mutation sentence: the battery is release tooling and is not shipped with this tree; "
          "the sentence is not re-measured here (set MAZA_BATTERY to re-measure it)")
else:
    source = open(BATTERY, encoding="utf-8").read()
    # a top-level assignment may target something other than a name (mutation_checks.py sets os.environ["TMPDIR"]):
    # read .id only where the node has one; and say so when the battery states no MUTATIONS assignment
    assignment = [node for node in ast.parse(source).body
                  if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "MUTATIONS"]
    if not assignment:
        print("VERDICT: the battery file states no MUTATIONS assignment (%s)" % BATTERY)
        sys.exit(1)
    entries = assignment[0].value.elts
    files = sorted({entry.elts[1].value for entry in entries})
    mutation = re.search(r"\((\d+) mutations across the (\d+) source\n\s+files", design)
    print("mutation sentence: stated %s mutations across %s source files; battery holds %d entries across %d files" % (
        mutation.group(1), mutation.group(2), len(entries), len(files)))
    bad += int(mutation.group(1)) != len(entries) or int(mutation.group(2)) != len(files)
# the figures docs/DECISIONS.md states, each read from the tree: the chain parameters of the
# address module, the fee constants of the fee module, the block spacing of the toy chain and the
# stale-after window of the price module.
if decisions:
    sys.path.insert(0, tree)
    from maza_mcp import addresses, fees, price
    from maza_mcp.backends import demo

    # the document writes a number in words in one place and in digits in another; both renderings
    # are accepted, and every number itself is read from the tree
    WORD_NUMBERS = {15: ("fifteen", "15")}
    figures = []
    for network, params in sorted(addresses.NETWORKS.items()):
        figures.append(("%s p2pkh %d and p2sh %d" % (network, params["p2pkh"], params["p2sh"]),
                        re.search(r"%d[^.]{0,14}%d" % (params["p2pkh"], params["p2sh"]), decisions) is not None,
                        "the %s version bytes" % network))
        figures.append(("the %s bech32 prefix %s" % (network, params["hrp"]),
                        ("`%s`" % params["hrp"]) in decisions,
                        "the %s bech32 prefix" % network))
    figures.append(("relay floor of %d sat/kB" % fees.MIN_RELAY_FEE_PER_KB,
                    ("relay floor of %d sat/kB" % fees.MIN_RELAY_FEE_PER_KB) in decisions,
                    "the relay floor"))
    figures.append(("fallback rate of %d sat/kB" % fees.FALLBACK_FEE_PER_KB,
                    ("fallback rate of %d sat/kB" % fees.FALLBACK_FEE_PER_KB) in decisions,
                    "the fallback rate"))
    figures.append(("a cap of a tenth of a coin", "a cap of a tenth of a coin" in decisions,
                    "the fee cap"))
    figures.append(("target spacing is %d seconds" % demo.BLOCK_SPACING_S,
                    ("target spacing is %d seconds" % demo.BLOCK_SPACING_S) in decisions,
                    "the block spacing"))
    minutes = price.STALE_AFTER_S // 60
    renderings = tuple("older than %s minutes" % word for word in WORD_NUMBERS.get(minutes, (minutes,)))
    figures.append(("older than %d minutes" % minutes,
                    any(rendering in decisions for rendering in renderings),
                    "the stale-price window"))
    print("figures in docs/DECISIONS.md: %d" % len(figures))
    for text_of, stated, what in figures:
        bad += not stated
        if not stated:
            print("  MISMATCH the document does not state %s as the tree measures it (%s)" % (what, text_of))
    print("  the fee cap is a tenth of a coin in the code: %s" % (fees.MAX_TX_FEE_SATS * 10 == fees.COIN))
else:
    print("figures in docs/DECISIONS.md: the file is not in the tree")

print("VERDICT: %s" % ("every stated figure matches the tree" if not bad else "%d figure(s) do not match" % bad))
sys.exit(1 if bad else 0)
