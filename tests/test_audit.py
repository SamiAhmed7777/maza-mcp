"""The audit trail: what a line holds, what it withholds, and that it cannot break a call.

Expected values come from the module's stated contract (its docstring and the README's
privacy row): free-text fields are replaced by their length, a raw transaction by its
hash, the file is readable by its owner alone, and a failing disk is counted rather than
raised into the caller's path. The same contract covers the folder: a link standing in for
the folder - or for a folder above it - is refused with a code instead of written through,
and a sensitive key is replaced at any depth of the arguments, not only at the top.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

from maza_mcp.audit import HASHED_KEYS, REDACTED_KEYS, AuditLog, redact_arguments
from maza_mcp.config import Config
from maza_mcp.tools import MazaTools
from maza_mcp import addresses

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from outcome_harness import value_of  # noqa: E402

FREE_TEXT_KEYS = ("comment_text", "comment_to", "comment", "label", "message", "note", "preview_token")


def _path(folder=None):
    return os.path.join(folder or tempfile.mkdtemp(prefix="maza-mcp-audit-"), "state", "audit.jsonl")


def _lines(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle.read().splitlines()]


class RedactionTests(unittest.TestCase):
    def test_free_text_becomes_its_length(self):
        self.assertEqual(REDACTED_KEYS, FREE_TEXT_KEYS)
        for key in FREE_TEXT_KEYS:
            self.assertEqual(redact_arguments({key: "hello"})[key], "<redacted:5 chars>", key)

    def test_a_raw_transaction_becomes_its_hash_and_its_length(self):
        self.assertEqual(HASHED_KEYS, ("raw_tx_hex",))
        out = redact_arguments({"raw_tx_hex": "deadbeef"})
        self.assertEqual(out["raw_tx_hex"], {"sha256": hashlib.sha256(b"deadbeef").hexdigest(), "chars": 8})
        self.assertNotIn("deadbeef", json.dumps(out))

    def test_the_key_decides_and_only_text_is_withheld(self):
        # an amount, a destination and a transaction id are the record's purpose: they stay
        kept = {"to_address": "payee-address", "amount_maza": "1", "txid": "ab" * 32, "filename": "wallet.bak"}
        self.assertEqual(redact_arguments(kept), kept)
        self.assertEqual(redact_arguments(None), {})
        self.assertEqual(redact_arguments({}), {})
        # a number under a free-text name is not text: it passes as it is
        self.assertEqual(redact_arguments({"note": 7, "raw_tx_hex": 7}), {"note": 7, "raw_tx_hex": 7})

    def test_arguments_that_are_not_an_object_leave_a_note_not_their_content(self):
        self.assertEqual(redact_arguments(None), {})
        self.assertEqual(redact_arguments(["a", "password-like", "text"]), {"<not an object>": "list"})
        self.assertEqual(redact_arguments("some text"), {"<not an object>": "str"})


class LineTests(unittest.TestCase):
    def test_a_line_holds_time_tool_arguments_and_outcome(self):
        stamp = 1700000000
        log = AuditLog(path=_path(), clock=lambda: stamp)
        log.record("get_status", {}, True)
        log.record("send", {"amount_maza": "1", "note": "for lunch"}, False, error="cap_exceeded")
        first, second = _lines(log.path)
        self.assertEqual(sorted(first), ["args", "error", "ok", "tool", "ts"])
        self.assertEqual(first["ts"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp)))
        self.assertEqual((first["tool"], first["ok"], first["error"]), ("get_status", True, None))
        self.assertEqual((second["tool"], second["ok"], second["error"]), ("send", False, "cap_exceeded"))
        self.assertEqual(second["args"], {"amount_maza": "1", "note": "<redacted:9 chars>"})

    def test_a_send_line_names_the_transaction_the_amount_and_the_payee(self):
        log = AuditLog(path=_path())
        log.record("send", {}, True, txid="ab" * 32, amount_sats=10000000, to="payee-address")
        log.record("get_status", {}, True)
        sent, read = _lines(log.path)
        self.assertEqual((sent["txid"], sent["amount_sats"], sent["to"]), ("ab" * 32, 10000000, "payee-address"))
        for key in ("txid", "amount_sats", "to"):
            self.assertNotIn(key, read)

    def test_lines_are_appended_not_rewritten(self):
        path = _path()
        AuditLog(path=path).record("get_status", {}, True)
        AuditLog(path=path).record("get_status", {}, True)
        self.assertEqual(len(_lines(path)), 2)


class RelayLineTests(unittest.TestCase):
    """A relayed transaction is value leaving, so its line names what a payment's line names.

    The trail's contract says a send's line carries the txid, the amount in satoshis and the
    destination. `broadcast_tx` is the other way value leaves, and its line carried only the txid:
    an audit trail that cannot say how much a relay moved or where to is not the same trail.
    """

    def test_a_relay_line_names_the_transaction_the_amount_and_the_destination(self):
        from tool_harness import Relay, raw_tx, rpc_server
        payee = addresses.demo_address("raw", "main")
        tools = rpc_server(tempfile.mkdtemp(prefix="maza-mcp-audit-relay-"), Relay(), allow_broadcast=True,
                           max_send_maza="10", max_daily_maza="10", allow_to=(payee,))
        out = tools.handle("broadcast_tx", {"raw_tx_hex": raw_tx(100_000_000), "idempotency_key": "relay-line-0001"})
        self.assertTrue(out["ok"], out)
        line = tools.audit.records[-1]
        self.assertEqual((line.get("tool"), line.get("txid"), line.get("amount_sats"), line.get("to")),
                         ("broadcast_tx", "f" * 64, 100_000_000, payee))


class FileTests(unittest.TestCase):
    def test_the_file_is_readable_by_its_owner_alone_in_a_private_folder(self):
        path = _path()
        AuditLog(path=path).record("get_status", {}, True)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)

    def test_a_file_that_already_exists_is_tightened_to_its_owner_and_kept(self):
        # a trail restored from a backup can arrive wider than this module makes it
        folder = tempfile.mkdtemp(prefix="maza-mcp-audit-")
        path = os.path.join(folder, "audit.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"ts": "an older line"}\n')
        os.chmod(path, 0o644)
        AuditLog(path=path).record("get_status", {}, True)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(len(_lines(path)), 2)


class FailureTests(unittest.TestCase):
    def test_a_failing_disk_is_counted_and_said_once_and_the_call_goes_on(self):
        folder = tempfile.mkdtemp(prefix="maza-mcp-audit-")
        blocker = os.path.join(folder, "blocker")
        with open(blocker, "w"):
            pass
        log = AuditLog(path=os.path.join(blocker, "audit.jsonl"))  # a folder where a file is
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            value_of(lambda: log.record("get_status", {}, True), "the audit's first write")
            value_of(lambda: log.record("get_status", {}, True), "the audit's second write")
        self.assertEqual(log.failures, 2)
        self.assertEqual(said.getvalue().count("audit log not writable"), 1)
        self.assertIn("tool calls continue", said.getvalue())
        self.assertEqual([entry["tool"] for entry in log.records], ["get_status", "get_status"])

    def test_a_disabled_log_keeps_its_mirror_and_writes_nothing(self):
        path = _path()
        log = AuditLog(path=path, enabled=False)
        log.record("get_status", {}, True)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(log.tail(), log.records)

    def test_the_mirror_is_bounded_and_tail_returns_the_last_lines(self):
        log = AuditLog(path=_path())
        for index in range(205):
            log.record("t%d" % index, {}, True)
        self.assertEqual(len(log.records), 200)
        self.assertEqual([entry["tool"] for entry in log.tail(3)], ["t202", "t203", "t204"])


class WiringTests(unittest.TestCase):
    """The README's promise that every call is audited, through the dispatcher as a host calls it."""

    def _tools(self):
        state = tempfile.mkdtemp(prefix="maza-mcp-audit-")
        config = Config(mode="demo", state_dir=state, audit_enabled=True, price_enabled=False)
        config.validate()
        return MazaTools(config), os.path.join(state, "audit.jsonl")

    def test_a_call_leaves_a_line_and_its_free_text_is_withheld(self):
        tools, path = self._tools()
        address = tools.handle("get_new_address", {})["result"]["address"]
        out = tools.handle("make_uri", {"address": address, "amount_maza": "1", "label": "for lunch"})
        self.assertTrue(out["ok"], out)
        self.assertEqual([entry["tool"] for entry in _lines(path)], ["get_new_address", "make_uri"])
        made = _lines(path)[1]
        self.assertEqual((made["ok"], made["error"]), (True, None))
        self.assertEqual(made["args"], {"address": address, "amount_maza": "1", "label": "<redacted:9 chars>"})

    def test_a_refused_call_is_audited_with_its_code(self):
        tools, path = self._tools()
        refused = tools.handle("get_status", {"not_an_argument": 1})
        self.assertEqual(refused["error"]["code"], "invalid_argument")
        missing = tools.handle("no_such_tool", {})
        self.assertEqual(missing["error"]["code"], "tool_not_available")
        first, second = _lines(path)
        self.assertEqual((first["tool"], first["ok"], first["error"]), ("get_status", False, "invalid_argument"))
        self.assertEqual((second["tool"], second["ok"], second["error"]), ("no_such_tool", False, "tool_not_available"))

    def test_arguments_that_are_not_an_object_are_refused_and_audited(self):
        # a host that embeds the class skips the server's own check for this
        tools, path = self._tools()
        try:
            out = tools.handle("get_status", ["not", "an", "object"])
        except Exception as exc:  # this test's claim is "refused, not crashed": name a crash instead of raising it
            self.fail("a non-object argument crashed the audit trail instead of being refused: %r" % (exc,))
        self.assertEqual(out["error"]["code"], "invalid_arguments")
        line, = _lines(path)
        self.assertEqual((line["tool"], line["ok"], line["error"], line["args"]),
                         ("get_status", False, "invalid_arguments", {"<not an object>": "list"}))


class PartialWriteTests(unittest.TestCase):
    """The line goes in whole, whatever a single write takes: the same forced failures the limits
    file is written under - one write may take only part of a body, and one may take nothing."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="maza-mcp-audit-parts-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "audit.jsonl")

    def test_a_write_that_takes_the_line_in_parts_appends_it_whole(self):
        taken, real_write = [], os.write

        def seven_bytes_at_a_time(handle, body):
            taken.append(len(body))
            return real_write(handle, body[:7])

        with mock.patch("os.write", seven_bytes_at_a_time):
            AuditLog(self.path).record("send", {"to": "payee-" * 30}, True, txid="ab" * 32)
        with open(self.path, "rb") as handle:
            written = handle.read()
        self.assertGreater(len(taken), 1)
        self.assertEqual((written.count(b"\n"), written.endswith(b"\n")), (1, True))
        line, = _lines(self.path)
        self.assertEqual((line["tool"], line["ok"], line["txid"]), ("send", True, "ab" * 32))

    def test_a_write_that_takes_nothing_is_counted_and_leaves_nothing_half_written(self):
        log = AuditLog(self.path)
        with mock.patch("os.write", lambda handle, body: 0), contextlib.redirect_stderr(io.StringIO()) as err:
            log.record("send", {"to": "payee-" * 30}, True)
        self.assertEqual((log.failures, os.path.getsize(self.path), len(log.records)), (1, 0, 1))
        self.assertIn("audit log not writable (OSError)", err.getvalue())


class TrailSafetyTests(unittest.TestCase):
    """The trail is written where it was asked for, and nowhere else."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="maza-mcp-audit-")
        self.path = os.path.join(self.folder, "trail.jsonl")

    def test_a_trail_that_is_a_symlink_is_not_written_through(self):
        target = os.path.join(self.folder, "target.jsonl")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("")
        os.symlink(target, self.path)
        log = AuditLog(path=self.path, enabled=True)
        log.record("get_status", {}, True)
        self.assertEqual(log.failures, 1)
        self.assertEqual(os.path.getsize(target), 0)

    def test_a_folder_that_was_there_already_is_tightened(self):
        folder = os.path.join(self.folder, "wide")
        os.makedirs(folder, mode=0o755)
        os.chmod(folder, 0o755)
        log = AuditLog(path=os.path.join(folder, "trail.jsonl"), enabled=True)
        log.record("get_status", {}, True)
        self.assertEqual(log.failures, 0)
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)

    def test_a_line_a_crash_cut_in_half_does_not_swallow_the_next_record(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write('{"ts": "2026-12-01T00:00:00Z", "tool": "send"')  # cut in half
        log = AuditLog(path=self.path, enabled=True)
        log.record("get_status", {}, True)
        self.assertEqual(log.failures, 0)
        with open(self.path, encoding="utf-8") as handle:
            lines = handle.read().split("\n")
        self.assertEqual(lines[0], '{"ts": "2026-12-01T00:00:00Z", "tool": "send"')
        self.assertTrue(lines[1].startswith("{"))
        self.assertIn('"tool":"get_status"', lines[1])


class ParentDirectoryTests(unittest.TestCase):
    """The trail lands inside the folder it was asked for, and nowhere a link points.

    ``O_NOFOLLOW`` on the trail's own name guards the last component only: a link standing in for
    the folder, or for a folder above it, would carry the line somewhere the operator did not name.
    The refusal is a code, the target folder stays empty, and the record is still in the mirror so
    the trail remains usable.
    """

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="maza-mcp-audit-parent-")
        self.addCleanup(shutil.rmtree, self.folder, True)

    def _write(self, log):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            value_of(lambda: log.record("get_status", {}, True), "the audit's write")
        return said.getvalue()

    def test_a_folder_that_is_a_symlink_is_refused_and_its_target_is_untouched(self):
        real = os.path.join(self.folder, "real")
        os.makedirs(real, mode=0o700)
        link = os.path.join(self.folder, "state")
        os.symlink(real, link)
        log = AuditLog(path=os.path.join(link, "audit.jsonl"), enabled=True)
        said = self._write(log)
        self.assertEqual(log.failures, 1)
        self.assertIn("audit log not writable (audit_folder_symlink)", said)
        self.assertIn("tool calls continue", said)
        self.assertFalse(os.path.exists(os.path.join(real, "audit.jsonl")))
        self.assertEqual(os.listdir(real), [])
        # the trail stays usable: the call is in the mirror even though the line was refused
        self.assertEqual([entry["tool"] for entry in log.tail()], ["get_status"])

    def test_a_symlink_above_the_trails_folder_is_refused_before_anything_is_created(self):
        real = os.path.join(self.folder, "real")
        os.makedirs(real, mode=0o700)
        link = os.path.join(self.folder, "alias")
        os.symlink(real, link)
        # the trail's own folder does not exist yet: it must not be made through the link either
        log = AuditLog(path=os.path.join(link, "state", "audit.jsonl"), enabled=True)
        said = self._write(log)
        self.assertEqual(log.failures, 1)
        self.assertIn("audit_folder_symlink", said)
        self.assertEqual(os.listdir(real), [])

    def test_a_real_folder_chain_is_created_private_and_written(self):
        path = os.path.join(self.folder, "a", "b", "audit.jsonl")
        log = AuditLog(path=path, enabled=True)
        self.assertEqual(self._write(log), "")
        self.assertEqual(log.failures, 0)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        line, = _lines(path)
        self.assertEqual((line["tool"], line["ok"]), ("get_status", True))


class NestedRedactionTests(unittest.TestCase):
    """A secret is withheld wherever it sits: the key decides at every depth, and a structure the
    trail does not know is noted by its type rather than copied."""

    def test_a_free_text_value_nested_in_objects_and_lists_is_withheld(self):
        secret, comment, label = "4111 1111 1111 1111", "pay the landlord", "rent"
        out = redact_arguments({
            "params": {"note": secret},
            "batch": [{"comment": comment}, {"label": label}],
            "wrapped": [[{"message": comment}]],
        })
        text = value_of(lambda: json.dumps(out), "the redacted arguments as JSON")
        for leaked in (secret, comment, label):
            self.assertNotIn(leaked, text)
        self.assertEqual(out["params"]["note"], "<redacted:%d chars>" % len(secret))
        self.assertEqual(out["batch"][0]["comment"], "<redacted:%d chars>" % len(comment))
        self.assertEqual(out["wrapped"][0][0]["message"], "<redacted:%d chars>" % len(comment))

    def test_a_container_under_a_sensitive_key_is_withheld_whole(self):
        out = redact_arguments({"note": {"text": "hidden text"}, "message": ["hidden list"]})
        text = value_of(lambda: json.dumps(out), "the redacted arguments as JSON")
        self.assertNotIn("hidden", text)
        self.assertEqual(out["note"], "<redacted:dict>")
        self.assertEqual(out["message"], "<redacted:list>")

    def test_a_key_that_only_looks_different_is_still_withheld(self):
        out = redact_arguments({"Note": "hidden one", " note ": "hidden two", "MESSAGE": "hidden three"})
        self.assertNotIn("hidden", value_of(lambda: json.dumps(out), "the redacted arguments as JSON"))

    def test_a_raw_transaction_nested_or_split_into_a_list_is_hashed(self):
        raw = "deadbeef" * 8
        out = redact_arguments({"tx": {"raw_tx_hex": raw}, "parts": {"raw_tx_hex": [raw[:16], raw[16:]]}})
        text = value_of(lambda: json.dumps(out), "the redacted arguments as JSON")
        self.assertNotIn(raw, text)
        self.assertNotIn(raw[:16], text)
        self.assertEqual(out["tx"]["raw_tx_hex"]["sha256"], hashlib.sha256(raw.encode("utf-8")).hexdigest())
        self.assertEqual(out["tx"]["raw_tx_hex"]["chars"], len(raw))
        self.assertIn("sha256", out["parts"]["raw_tx_hex"])

    def test_a_value_that_is_not_json_is_noted_by_its_type(self):
        class Opaque:
            def __repr__(self):
                return "secret-in-repr"

            def __str__(self):
                return "secret-in-repr"

        out = redact_arguments({"blob": b"secret-in-bytes", "opaque": Opaque(), "tags": {"secret-in-set"}})
        text = value_of(lambda: json.dumps(out), "the redacted arguments as JSON")
        self.assertNotIn("secret-in", text)
        self.assertEqual(out["blob"], {"<not json>": "bytes"})
        self.assertEqual(out["opaque"], {"<not json>": "Opaque"})

    def test_a_cycle_or_a_very_deep_structure_neither_raises_nor_leaks(self):
        loop = {"note": "hidden"}
        loop["self"] = loop
        deep = {"note": "hidden"}
        cursor = deep
        for _ in range(50):
            cursor["next"] = {"note": "hidden"}
            cursor = cursor["next"]
        out = value_of(lambda: redact_arguments({"a": loop, "b": deep}), "the redacted arguments")
        text = value_of(lambda: json.dumps(out), "the redacted arguments as JSON")
        self.assertNotIn("hidden", text)

    def test_a_nested_secret_cannot_reach_the_audit_file(self):
        path = _path()
        secret, comment, label = "4111 1111 1111 1111", "for the landlord", "hidden label"
        raw = "deadbeef" * 8
        log = AuditLog(path=path)
        value_of(lambda: log.record("send", {
            "params": {"note": secret, "comment_text": comment},
            "tx": [{"raw_tx_hex": raw}],
            "deep": {"a": {"b": {"label": label}}},
        }, True), "the audit's write")
        self.assertEqual(log.failures, 0)
        with open(path, encoding="utf-8") as handle:
            written = handle.read()
        for leaked in (secret, "4111", "landlord", label, raw, raw[:16]):
            self.assertNotIn(leaked, written)
        self.assertIn("<redacted:", written)
        line, = _lines(path)
        self.assertEqual(line["tool"], "send")




class SensitiveValueTests(unittest.TestCase):
    """Every value under a redacted or hashed key is replaced or type-recorded: a bytes object or
    a custom object under note/comment/raw_tx_hex must not reach the written line."""

    def test_a_bytes_value_under_a_free_text_key_is_not_written(self):
        out = redact_arguments({"note": b"a secret note", "comment": b"another"})
        self.assertNotIn("secret", repr(out))
        self.assertEqual(out["note"], {"<not json>": "bytes"})
        self.assertEqual(out["comment"], {"<not json>": "bytes"})

    def test_a_bytes_value_under_the_raw_transaction_key_is_not_written(self):
        out = redact_arguments({"raw_tx_hex": b"\xde\xad\xbe\xef"})
        self.assertNotIn("deadbeef", repr(out))
        self.assertEqual(out["raw_tx_hex"], {"<not json>": "bytes"})

    def test_a_custom_object_under_a_sensitive_key_is_type_recorded(self):
        class Wallet:
            def __str__(self):
                return "private key material"
        out = redact_arguments({"note": Wallet(), "raw_tx_hex": Wallet()})
        self.assertNotIn("private key", json.dumps(out, default=str))
        self.assertEqual(out["note"], {"<not json>": "Wallet"})
        self.assertEqual(out["raw_tx_hex"], {"<not json>": "Wallet"})


if __name__ == "__main__":
    unittest.main()
