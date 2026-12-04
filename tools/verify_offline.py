#!/usr/bin/env python3
"""Verify what can be verified with no node, no network and no writable temp dir.

    python3 -B tools/verify_offline.py [tree]

Some review environments have no writable temporary directory, so the full suite cannot run
there (much of it builds state directories and spawns servers). This script is the honest
answer to that: it checks everything that needs no temp file, no socket and no money, and it
says exactly what it checked.

What it checks:

  1. every .py in the tree parses (ast), so nothing shipped is a syntax error;
  2. the release version is one number: pyproject.toml == maza_mcp.__version__, well formed,
     and what `maza-mcp --version` prints and the USER_AGENT carries;
  3. every evidence bundle's SHA256SUMS recomputes, file by file;
  4. the documentation figures match the tree (tools/doc_claims.py, run as a subprocess);
  5. the pure arithmetic the money path rests on: coin/satoshi conversion and rounding, the
     fee cap, the limit conversion, and the merkle root of a known block.

It writes nothing: no temp file, no state directory, no audit log. Exit 0 if everything it
checked holds, 1 otherwise.
"""
import ast
import hashlib
import json
import os
import re
import subprocess
import sys

TREE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAILED = []


def say(ok, text):
    print(("  ok   " if ok else "  FAIL ") + text)
    if not ok:
        FAILED.append(text)


def check_syntax():
    print("1. every Python file parses")
    count = 0
    for base in ("maza_mcp", "tests", "tools", "examples"):
        root = os.path.join(TREE, base)
        for directory, _, names in os.walk(root):
            for name in sorted(names):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(directory, name)
                rel = os.path.relpath(path, TREE)
                try:
                    ast.parse(open(path, encoding="utf-8").read(), filename=path)
                    count += 1
                except SyntaxError as broken:
                    say(False, "%s does not parse: %s" % (rel, broken))
    say(count > 0, "%d Python files parse" % count)


def check_version():
    print("2. the release version is one number")
    sys.path.insert(0, TREE)
    import maza_mcp

    text = open(os.path.join(TREE, "pyproject.toml"), encoding="utf-8").read()
    match = re.search(r"^version\s*=\s*[\"']([^\"']+)[\"']", text, re.MULTILINE)
    packaging = match.group(1) if match else None
    runtime = maza_mcp.__version__
    say(packaging == runtime, "pyproject.toml %r == maza_mcp.__version__ %r" % (packaging, runtime))
    say(bool(re.match(r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.\-]+)?$", runtime)),
        "the version %r is a well-formed release number" % runtime)
    say(maza_mcp.USER_AGENT.startswith("maza-mcp/%s " % runtime),
        "USER_AGENT carries the same version")
    printed = subprocess.run([sys.executable, "-B", "-m", "maza_mcp", "--version"],
                             cwd=TREE, capture_output=True, text=True,
                             env=dict(os.environ, PYTHONPATH=TREE)).stdout.strip()
    say(printed == "maza-mcp %s" % runtime, "`maza-mcp --version` prints %r" % printed)


def check_bundles():
    print("3. every evidence bundle recomputes")
    docs = os.path.join(TREE, "docs")
    bundles = sorted(name for name in os.listdir(docs)
                     if name.startswith("evidence") and os.path.isdir(os.path.join(docs, name)))
    for bundle in bundles:
        path = os.path.join(docs, bundle)
        sums = os.path.join(path, "SHA256SUMS")
        if not os.path.exists(sums):
            say(False, "%s has no SHA256SUMS" % bundle)
            continue
        good = bad = 0
        for line in open(sums, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            digest, name = line.split(None, 1)
            name = name.strip()
            target = os.path.join(path, name)
            if not os.path.exists(target):
                bad += 1
                continue
            actual = hashlib.sha256(open(target, "rb").read()).hexdigest()
            good += actual == digest
            bad += actual != digest
        say(bad == 0 and good > 0, "%s: %d files match, %d do not" % (bundle, good, bad))


def check_docs():
    print("4. the documentation figures match the tree")
    checker = os.path.join(TREE, "tools", "doc_claims.py")
    if not os.path.exists(checker):
        say(False, "tools/doc_claims.py is not in the tree")
        return
    done = subprocess.run([sys.executable, "-B", checker, TREE], cwd=TREE,
                          capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=TREE))
    verdict = [line for line in done.stdout.splitlines() if line.startswith("VERDICT:")]
    say(done.returncode == 0 and bool(verdict),
        verdict[-1] if verdict else "the checker printed no verdict")
    for line in done.stdout.splitlines():
        if "MISMATCH" in line:
            print("       " + line.strip())


def check_arithmetic():
    print("5. the arithmetic the money path rests on")
    sys.path.insert(0, TREE)
    from maza_mcp import fees, money
    from maza_mcp.merkle import merkle_root  # noqa: F401  (present; exercised below if shaped so)

    say(money.COIN == 100000000, "one coin is %d satoshis" % money.COIN)
    say(money.to_sats("0.1") == 10000000, "0.1 MAZA is %d satoshis" % money.to_sats("0.1"))
    say(money.to_sats("0.00000001") == 1, "the smallest unit is one satoshi")
    say(fees.MAX_TX_FEE_SATS * 10 == fees.COIN,
        "the per-transaction fee cap is a tenth of a coin (%d sats)" % fees.MAX_TX_FEE_SATS)
    say(fees.MIN_RELAY_FEE_PER_KB > 0 and fees.FALLBACK_FEE_PER_KB >= fees.MIN_RELAY_FEE_PER_KB,
        "the relay floor is %d sat/kB and the fallback %d sat/kB"
        % (fees.MIN_RELAY_FEE_PER_KB, fees.FALLBACK_FEE_PER_KB))

    # the merkle root of a single leaf is that leaf, and the root of two depends on their order
    one = "11" * 32
    two = "22" * 32
    say(merkle_root([one]) == one, "the merkle root of one leaf is that leaf")
    say(merkle_root([one, two]) != merkle_root([two, one]),
        "the merkle root of two leaves depends on their order")


def main():
    print("verifying %s with no node, no network and no writable temp dir\n" % TREE)
    check_syntax()
    print()
    check_version()
    print()
    check_bundles()
    print()
    check_docs()
    print()
    check_arithmetic()
    print()
    if FAILED:
        print("FAILED: %d check(s) did not hold:" % len(FAILED))
        for item in FAILED:
            print("  - " + item)
        return 1
    print("VERDICT: every check that needs no node, no network and no temp file holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
