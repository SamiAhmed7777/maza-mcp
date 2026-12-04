# The difference between the bytes that spent and the bytes that ship

The payment and the two spend demonstrations were made by the **0.1.1** bytes. This release ships
**0.1.2**. This file carries the whole of the difference inside the code tree, so a reader does not
have to take the claim on trust.

**The baseline is public, so this is checkable end to end without this packet.** `v0.1.1` is a
published tag of the same repository:

    git clone --depth 1 --branch v0.1.1 https://github.com/SamiAhmed7777/maza-mcp.git /tmp/v011
    diff -r /tmp/v011/maza_mcp <this tree>/maza_mcp ; diff -r /tmp/v011/tests <this tree>/tests

Those two `diff -r` commands print nothing except the version line in
`maza_mcp/__init__.py`; that is the whole difference, and it is reproducible from the public tag
and this tree alone.

The diff below is the output of

    git diff v0.1.1 -- maza_mcp/ tests/

taken in the release tree, with the published `v0.1.1` tag as the baseline. Its `--numstat` is:

```
1	1	maza_mcp/__init__.py
```

and the diff in full:

```diff
diff --git a/maza_mcp/__init__.py b/maza_mcp/__init__.py
index 61b2b9e..3f8314c 100644
--- a/maza_mcp/__init__.py
+++ b/maza_mcp/__init__.py
@@ -5,6 +5,6 @@ decimal strings cross the wire. See docs/DESIGN.md for the architecture and
 the safety model, docs/BENEFITS.md for what the server is good for.
 """
 
-__version__ = "0.1.1"
+__version__ = "0.1.2"
 SERVER_NAME = "maza-mcp"
 USER_AGENT = "maza-mcp/" + __version__ + " (Model Context Protocol server for MazaCoin)"
```

**What this shows.** Exactly one file changed, `maza_mcp/__init__.py`, by one line in and one line
out: the version constant. `tests/` did not change at all. So the send path, the caps, the ledger,
the payee allowlist, the price rules and every test that pins them are byte-identical between the
bytes that moved money and the bytes this release ships.

**What it does not show.** That a payment was made by 0.1.2 — none was, and
`04-not-proven.md` says so. It shows that the code that made the payment is the code that ships,
apart from the number it calls itself, and it lets a reader check that from this tree alone.

The production-package digests either side of the change, for reference:

| package (`maza_mcp/` + `tests/`) | files | sha256 |
|---|---|---|
| the bytes that made the payment (0.1.1) | 94 | `8469cdec95443e77304923461a36920d4e71194125be4763ab9d698c677aa61a` |
| the bytes this release ships (0.1.2) | 94 | `834d53eecd3549db60b153a23ebc5d44afb443e5ca0e9328005df2fad7da8349` |
