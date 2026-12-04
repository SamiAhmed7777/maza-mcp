"""Provenance check: which file the router import resolves to, and its sha256.

    python -m maza_mcp.backends

A test module that says ``from maza_mcp import backends`` exercises whatever that import
resolves to, so a reader comparing a packet's digest with a tree needs a way to print the file
and its bytes from inside the tree. Run from the tree root (or with the tree on PYTHONPATH),
this prints the absolute path and the sha256 of ``maza_mcp/backends/__init__.py`` - the digest
the packet's index carries. It imports nothing else and opens no socket.
"""

import hashlib
import os


def main():
    import maza_mcp.backends as backends

    path = os.path.abspath(backends.__file__)
    with open(path, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    print("import maza_mcp.backends -> %s" % path)
    print("sha256 %s" % digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
