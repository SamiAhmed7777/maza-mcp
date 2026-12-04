"""The shipped self-test (``maza-mcp selftest``) is part of this suite.

The self-test is the operator's smoke test: money, addresses, URIs, merkle maths,
raw transactions, the read tools, the send path with its ledger, the unknown-outcome
rule, the confirm step, one payment at a time, the protocol and the configuration
guards. Until this module existed only a separate command ran it, so a contributor
running the test suite could break it without seeing it.

It also has to be a good citizen on the machine it runs on: its checks work in
scratch directories, and a run removes them.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from maza_mcp import selftest  # noqa: E402

NAMED_CHECKS = [
    "money", "addresses", "uri", "merkle and fees", "raw transaction decoding", "read tools",
    "send, caps and ledger", "unknown outcome", "confirm step", "payee list required",
    "one payment at a time", "protocol", "configuration guards", "dollar limits",
]


class SelftestTests(unittest.TestCase):
    def test_the_shipped_self_test_passes(self):
        self.assertEqual(selftest.run(), [])

    def test_it_runs_the_named_checks_in_order(self):
        self.assertEqual([name for name, _check in selftest.CHECKS], NAMED_CHECKS)
        for _name, check in selftest.CHECKS:
            self.assertTrue(callable(check))

    def test_a_failing_check_is_reported_by_name_and_the_others_still_run(self):
        saved = list(selftest.CHECKS)
        ran = []

        def broken():
            raise RuntimeError("deliberate failure")

        def counted():
            ran.append(True)

        try:
            selftest.CHECKS[:] = [("first", broken), ("second", counted), ("third", counted)]
            failures = selftest.run()
        finally:
            selftest.CHECKS[:] = saved
        self.assertEqual(failures, ["first: RuntimeError: deliberate failure"])
        self.assertEqual(len(ran), 2)


def recording_mkdtemp(made):
    """``tempfile.mkdtemp`` wrapped so that every scratch directory of the self-test is noted."""
    real_mkdtemp = tempfile.mkdtemp

    def recording(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        if os.path.basename(path).startswith("maza-mcp-selftest-"):
            made.append(path)
        return path

    return recording


class ScratchDirectoryTests(unittest.TestCase):
    def test_a_run_removes_the_directories_its_checks_made(self):
        made = []
        with mock.patch.object(tempfile, "mkdtemp", recording_mkdtemp(made)):
            self.assertEqual(selftest.run(), [])
        self.assertTrue(made, "no scratch directory was seen being made, so this proved nothing")
        self.assertEqual([path for path in made if os.path.exists(path)], [])

    def test_the_directories_go_even_when_a_check_fails(self):
        made = []

        def failing():
            selftest._config()  # makes a state directory, as the real checks do
            raise RuntimeError("deliberate failure")

        saved = list(selftest.CHECKS)
        try:
            selftest.CHECKS[:] = [("first", failing), ("second", lambda: selftest._config())]
            with mock.patch.object(tempfile, "mkdtemp", recording_mkdtemp(made)):
                failures = selftest.run()
        finally:
            selftest.CHECKS[:] = saved
        self.assertEqual(failures, ["first: RuntimeError: deliberate failure"])
        self.assertEqual((len(made), [path for path in made if os.path.exists(path)]), (2, []))


class ProtocolCheckTests(unittest.TestCase):
    def test_the_protocol_check_drives_a_failed_call_as_a_result_not_as_an_error(self):
        # An agent host depends on this: a refused tool call is a JSON-RPC success whose result has
        # isError true. The self-test is the proof that ships with the package, so it exercises it.
        seen, real_handle = [], selftest.McpStdioServer.handle

        def recording(server, message):
            response = real_handle(server, message)
            if (isinstance(response, dict) and isinstance(response.get("result"), dict)
                    and "isError" in response["result"]):
                seen.append(response["result"]["isError"])
            return response

        with mock.patch.object(selftest.McpStdioServer, "handle", recording):
            selftest.check_protocol()
        self.assertEqual((False in seen, True in seen), (True, True))

    def test_the_check_fails_when_a_call_comes_back_any_other_way(self):
        # Each assertion of the check has a test behind it: a successful call flagged as an error,
        # a refusal not flagged, a refusal that arrives as a protocol error, an envelope that
        # disagrees with its flag - each must fail the check that is meant to prove the opposite.
        real_handle = selftest.McpStdioServer.handle

        def rewritten(edit):
            def handle(server, message):
                response = real_handle(server, message)
                result = response.get("result") if isinstance(response, dict) else None
                if isinstance(result, dict) and "isError" in result:
                    edit(response, result)
                return response
            return handle

        def flag(is_error):
            return lambda response, result: result.__setitem__("isError", is_error)

        def protocol_error(response, result):
            if result["isError"]:
                del response["result"]
                response["error"] = {"code": -32000, "message": "refused"}

        def envelope(ok):
            def edit(response, result):
                if result["isError"] is ok:
                    result["structuredContent"]["ok"] = ok
            return edit

        broken = (rewritten(flag(True)),      # a successful call flagged as an error
                  rewritten(flag(False)),     # a refusal not flagged
                  rewritten(protocol_error),  # a refusal that arrives as a protocol error
                  rewritten(envelope(True)),  # a refusal whose envelope says ok
                  rewritten(envelope(False)))  # a success whose envelope says not ok
        for handle in broken:
            with self.subTest(id(handle)), mock.patch.object(selftest.McpStdioServer, "handle", handle):
                with self.assertRaises(AssertionError):
                    selftest.check_protocol()


if __name__ == "__main__":
    unittest.main()
