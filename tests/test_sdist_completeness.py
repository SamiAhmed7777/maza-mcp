"""The source distribution must carry every file the release ships.

A release that publishes its evidence in the repository but drops it from the sdist is
a release whose evidence is missing from the artifact a user installs. The evidence
bundles each carry two files that are NOT markdown: `SHA256SUMS` and `manifest.txt`. A
`recursive-include docs *.md` rule does not pick those up, so they need their own rule
per bundle directory — and a bundle directory added later is exactly how they get
forgotten. This module pins that.

These tests check the MANIFEST.IN rules and, when the packaging tools are available,
build the sdist and check that every file of the tree is in it.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

MANIFEST = os.path.join(ROOT, "MANIFEST.in")
# the evidence bundles that ship, each with the two non-markdown files a manifest needs
BUNDLES = ("docs/evidence", "docs/evidence-smoke")


def _manifest_text():
    with open(MANIFEST, "r", encoding="utf-8") as handle:
        return handle.read()


def _tree_files():
    """Every file of the tree that would ship, relative paths, sorted."""
    out = []
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d != ".git"]
        for f in fn:
            if f.endswith(".pyc") or "__pycache__" in dp:
                continue
            rel = os.path.relpath(os.path.join(dp, f), ROOT)
            out.append(rel.replace(os.sep, "/"))
    return sorted(out)


class SourceDistributionCompleteness(unittest.TestCase):
    def test_every_evidence_bundle_has_a_manifest_rule(self):
        text = _manifest_text()
        for bundle in BUNDLES:
            rule = "recursive-include %s SHA256SUMS manifest.txt" % bundle
            if rule not in text:
                raise AssertionError(
                    "MANIFEST.in has no rule %r, so %s/SHA256SUMS and %s/manifest.txt would "
                    "be left out of the source distribution while the bundle's other files "
                    "are included" % (rule, bundle, bundle))

    def test_the_manifest_rules_cover_every_non_markdown_file_under_docs(self):
        # any file under docs/ that is not *.md must be named by some rule, or it is
        # silently dropped from the sdist
        text = _manifest_text()
        rules = re.findall(r"^recursive-include\s+(\S+)\s+(.*)$", text, re.MULTILINE)
        for rel in _tree_files():
            if not rel.startswith("docs/"):
                continue
            if rel.endswith(".md"):
                continue
            covered = False
            for prefix, patterns in rules:
                if not rel.startswith(prefix.rstrip("/") + "/"):
                    continue
                for pattern in patterns.split():
                    if pattern == "*" or rel.endswith(pattern):
                        covered = True
                        break
                if covered:
                    break
            if not covered:
                raise AssertionError(
                    "%s is under docs/ but no MANIFEST.in rule includes it, so it would be "
                    "missing from the source distribution" % (rel,))

    def test_the_built_sdist_carries_every_file_of_the_tree(self):
        uv = shutil.which("uv")
        if uv is None:
            raise unittest.SkipTest("uv is not available; the sdist cannot be built here")
        tmp = tempfile.mkdtemp(prefix="sdist-completeness-")
        try:
            copy = os.path.join(tmp, "maza-mcp")
            shutil.copytree(ROOT, copy,
                            ignore=shutil.ignore_patterns(".git", "__pycache__", "*.egg-info"))
            built = subprocess.run(
                [uv, "build", "--sdist", "--out-dir", os.path.join(tmp, "dist")],
                cwd=copy, capture_output=True, text=True, timeout=600)
            if built.returncode != 0:
                raise AssertionError("uv build failed: %s" % built.stderr[-800:])
            archives = [n for n in os.listdir(os.path.join(tmp, "dist")) if n.endswith(".tar.gz")]
            if not archives:
                raise AssertionError("uv build produced no sdist")
            listing = subprocess.run(
                ["tar", "tzf", os.path.join(tmp, "dist", archives[0])],
                capture_output=True, text=True, timeout=300).stdout.split("\n")
            in_sdist = set()
            for entry in listing:
                entry = entry.strip()
                if not entry:
                    continue
                parts = entry.split("/")
                if len(parts) < 2:
                    continue
                in_sdist.add("/".join(parts[1:]))
            missing = []
            for rel in _tree_files():
                if rel in in_sdist:
                    continue
                # .gitignore is a repository file and is not shipped in the sdist
                if rel == ".gitignore":
                    continue
                missing.append(rel)
            if missing:
                raise AssertionError(
                    "%d file(s) of the tree are missing from the source distribution: %s"
                    % (len(missing), ", ".join(sorted(missing)[:12])))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
