"""The release version: one number, stated in one place, and it must be the one the
packaging metadata says.

A release candidate that calls itself 0.1.1 while its own `pyproject.toml` and its own
`maza_mcp.__version__` say 0.1.0 is a release that lies about itself: a user who installs it
and asks `maza-mcp --version` gets a different answer from the one the distribution metadata
carries, and a tag that says 0.1.1 does not describe the bytes it points at. That is a real
defect, not a matter of taste.

These tests pin it:

  · the version in `pyproject.toml` and the version in `maza_mcp.__version__` are the SAME
    string, so the two can never drift apart;
  · the version is a well-formed release number;
  · the version the package reports at runtime is the version the built distribution
    carries, which is what a user actually installs.

The first test FAILS on any tree whose two declarations differ, which is the defect this
module exists to prevent.
"""

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import maza_mcp  # noqa: E402


def _packaging_version():
    """The version declared in pyproject.toml, read without a build backend."""
    path = os.path.join(ROOT, "pyproject.toml")
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r"^version\s*=\s*[\"']([^\"']+)[\"']", text, re.MULTILINE)
    if match is None:
        raise AssertionError("pyproject.toml declares no version = \"...\" line")
    return match.group(1)


class ReleaseVersion(unittest.TestCase):
    def test_the_packaging_metadata_and_the_package_agree(self):
        packaging = _packaging_version()
        runtime = maza_mcp.__version__
        if packaging != runtime:
            raise AssertionError(
                "pyproject.toml says version %r but maza_mcp.__version__ says %r; a release "
                "must declare one version in one place, or an installed copy reports a "
                "different number from the one its metadata carries"
                % (packaging, runtime))

    def test_the_version_is_a_well_formed_release_number(self):
        version = maza_mcp.__version__
        if not re.match(r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.\-]+)?$", version):
            raise AssertionError(
                "the release version %r is not of the form MAJOR.MINOR.PATCH" % (version,))

    def test_the_user_agent_carries_the_same_version(self):
        expected = "maza-mcp/%s " % maza_mcp.__version__
        if not maza_mcp.USER_AGENT.startswith(expected):
            raise AssertionError(
                "USER_AGENT is %r but the version is %r, so the user agent would name a "
                "different release than the package reports" % (maza_mcp.USER_AGENT, expected))

    def test_the_command_line_prints_the_same_version(self):
        # the real command line, not a module attribute: `--version` prints
        # "maza-mcp <version>", and that string is what a user reads to learn
        # which release they installed.
        import contextlib
        import io
        from maza_mcp import __main__ as cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                cli.main(["--version"])
            except SystemExit as stopped:
                if stopped.code not in (0, None):
                    raise AssertionError(
                        "maza-mcp --version exited %r, expected 0" % (stopped.code,))
            else:
                raise AssertionError("maza-mcp --version did not exit; it should print and stop")
        printed = out.getvalue().strip()
        expected = "%s %s" % (maza_mcp.SERVER_NAME, maza_mcp.__version__)
        if printed != expected:
            raise AssertionError(
                "maza-mcp --version printed %r but the package reports %r, so the command "
                "line would tell a user a different release from the one they installed"
                % (printed, expected))


if __name__ == "__main__":
    unittest.main()
