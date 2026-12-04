"""The node backend's restricted path, read off what it hands to a scripted node.

When MAZA_MCP_SPEND_FROM is configured, ``MazadBackend.send`` does not use the wallet's own
``sendtoaddress``: listunspent -> createrawtransaction -> signrawtransaction -> sendrawtransaction
over the named addresses' coins. The wallet path's tests are in test_mazad_wallet.py; the
stand-ins are in mazad_harness.py. Before these tests no offline test ran this path. Here the
node is a script. Every call is recorded, so a test reads the methods the backend called, in
order, with their exact arguments - and what the backend concluded from the answers it had
scripted.

Where the expected answers come from:

* the RPC surface and the byte layout of a transaction, read on a real MazaCore 0.16.3 daemon
  (no funds, nothing signed, nothing broadcast): ``listunspent ( minconf maxconf ["addresses",...]
  ...)``; ``createrawtransaction`` takes ``[{"txid", "vout"}]`` and ``{address: amount}`` and
  answers version | input count | inputs | output count | outputs | locktime - an input with an
  empty scriptSig is 41 bytes, a P2PKH output 34, a count below 253 one byte - so raw payments
  measure 85, 119, 160 and 194 bytes for 1-in/1-out, 1-in/2-out, 2-in/2-out and 2-in/3-out;
  amounts decode back unchanged; ``signrawtransaction`` answers ``hex``, ``complete`` and
  ``errors``.
* MazaCore 0.16.4's own code for what signing changes: ``UpdateTransaction`` writes a scriptSig
  and a script witness into one input and nothing else (script/sign.cpp), and the answer to
  signrawtransaction is that same transaction encoded (rpc/rawtransaction.cpp).
* the chain's fee and dust arithmetic, written out below as its source has it (wallet.h's
  DEFAULT_FALLBACK_FEE of 0.00010000 per kB, policy.h's DUST_RELAY_FEE of 0.00030000 per kB,
  CFeeRate::GetFee's integer cut, the 10 / 148 / 34 bytes of a P2PKH payment). Spelled as
  arithmetic here rather than read from fees.py, so a change there has to be a change here.
* the backend's own contract (its docstrings): nothing goes on the wire before the build is
  sound; a failure that provably precedes the broadcast is definite and says that nothing was
  sent; silence after the point of no return is an unknown outcome and does not claim that
  nothing was sent.
"""


import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from mazad_harness import Amount, CHANGE, FROM, INPUT, JsonRpcClient, NO_ESTIMATE, Node, OTHER, OUTPUT_BYTES, PAYEE, RAW_INPUT, RpcError, SCRIPT_SIG, SILENCE, backend, coin, distinct_outputs, error_of, estimated_size, fee_for, fees, output_record, outputs_of, outputs_section, raw_tx, script, signed_tx, signer, varint  # noqa: E402
from outcome_harness import value_of  # noqa: E402


class ModelTests(unittest.TestCase):
    """The transactions the scripted node builds are the ones the daemon measured."""

    def test_the_raw_transactions_the_node_model_builds_measure_what_the_daemon_measured(self):
        measured = {(1, 1): 85, (1, 2): 119, (2, 2): 160, (2, 3): 194, (130, 1): 5374, (1, 130): 4471}
        for shape, size in measured.items():
            with self.subTest(shape=shape):
                self.assertEqual(len(raw_tx(*shape)) // 2, size)

    def test_a_signed_input_is_the_148_bytes_the_fee_module_prices(self):
        self.assertEqual(len(signed_tx(1, 1)) // 2 - len(raw_tx(1, 1)) // 2, INPUT - RAW_INPUT)
        self.assertEqual(len(signed_tx(3, 2)) // 2, fees.estimate_size(3, 2))
        self.assertEqual(len(signed_tx(1, 2, 800)) // 2, estimated_size(1, 2) + 800)  # a script length above 252


class RestrictedSelectionTests(unittest.TestCase):
    """Which coins the restricted path may pick up, and how it asks for them."""

    def send(self, node, sats=100000, sources=(FROM,)):
        return backend(node).send(PAYEE, sats, "", list(sources))

    def test_listunspent_is_asked_once_for_confirmed_coins_of_the_named_addresses_in_order(self):
        node = Node(**script(listunspent=lambda node, *params: []))
        exc = error_of(lambda: self.send(node, sources=(FROM, OTHER, FROM)))
        self.assertEqual(exc.reason, "no_spendable_coins")
        self.assertEqual(node.calls_to("listunspent"), [(1, 9999999, [FROM, OTHER])])

    def test_coins_outside_the_named_addresses_are_left_alone_even_when_the_node_lists_them(self):
        node = Node(**script(listunspent=lambda node, *params: [
            coin(900000, address=OTHER, txid="ee"), coin(200000)]))
        result = self.send(node)
        self.assertEqual(node.calls_to("createrawtransaction")[0][0], [{"txid": "aa" * 32, "vout": 0}])
        self.assertEqual(result["coin_scope"], "restricted:1 address(es)")

    def test_coins_that_are_not_spendable_or_not_solvable_are_left_out(self):
        node = Node(**script(listunspent=lambda node, *params: [
            coin(900000, txid="ee", spendable=False), coin(900000, txid="dd", solvable=False), coin(200000)]))
        result = self.send(node)
        self.assertEqual(node.calls_to("createrawtransaction")[0][0], [{"txid": "aa" * 32, "vout": 0}])
        self.assertEqual(result["inputs_used"], 1)

    def test_coins_are_taken_largest_first_until_the_payment_and_its_fee_are_covered(self):
        coins = [coin(50000, txid="bb"), coin(120000, txid="aa"), coin(30000, txid="cc")]
        node = Node(**script(listunspent=lambda node, *params: coins, estimatesmartfee=NO_ESTIMATE))
        result = self.send(node)                      # 120000 covers 100000 + 2260 + 546
        self.assertEqual(node.calls_to("createrawtransaction")[0][0], [{"txid": "aa" * 32, "vout": 0}])
        self.assertEqual((result["inputs_used"], result["fee_sats"], result["change_sats"]), (1, 2260, 17740))
        node = Node(**script(listunspent=lambda node, *params: coins, estimatesmartfee=NO_ESTIMATE))
        result = self.send(node, sats=150000)         # the largest alone is short: the two largest are taken
        self.assertEqual([row["txid"] for row in node.calls_to("createrawtransaction")[0][0]],
                         ["aa" * 32, "bb" * 32])
        self.assertEqual((result["inputs_used"], result["fee_sats"], result["change_sats"]), (2, 3740, 16260))

    def test_equal_coins_are_taken_by_transaction_id_then_output_number(self):
        coins = [coin(80000, txid="dd"), coin(80000, txid="cc", vout=1), coin(80000, txid="cc", vout=0)]
        node = Node(**script(listunspent=lambda node, *params: coins, estimatesmartfee=NO_ESTIMATE))
        self.send(node, sats=150000)
        self.assertEqual([(row["txid"][:2], row["vout"]) for row in node.calls_to("createrawtransaction")[0][0]],
                         [("cc", 0), ("cc", 1)])

    def test_no_spendable_coin_is_a_definite_refusal_and_nothing_is_built(self):
        node = Node(**script(listunspent=lambda node, *params: []))
        exc = error_of(lambda: self.send(node))
        self.assertEqual(exc.reason, "no_spendable_coins")
        self.assertNotIn("createrawtransaction", node.methods())

    def test_too_little_is_refused_with_what_there_is_and_what_was_needed(self):
        node = Node(**script(listunspent=lambda node, *params: [coin(50000)]))
        exc = error_of(lambda: self.send(node))
        self.assertEqual(exc.reason, "insufficient_funds")
        self.assertEqual(exc.details, {"available_sats": 50000, "needed_sats": 100000})
        self.assertIn("have 0.00050000 MAZA, need 0.00100000 MAZA", exc.message)
        self.assertNotIn("createrawtransaction", node.methods())

    def test_a_payment_that_cannot_leave_a_dust_change_is_refused_before_anything_is_signed(self):
        # One input and two outputs cost 22600 at the node's estimate, so 123146 is the least that
        # pays 100000 and leaves the 546 dust limit. Below it nothing is created or signed.
        for coins in (123000, 123145):
            with self.subTest(coins=coins):
                node = Node(**script(listunspent=lambda node, *params: [coin(coins)]))
                exc = error_of(lambda: self.send(node))
                self.assertEqual((exc.reason, exc.details.get("available_sats")), ("insufficient_funds", coins))
                self.assertIn("plus the fee and 546 satoshis of room for change", exc.message)
                self.assertEqual(node.calls_to("createrawtransaction") + node.calls_to("signrawtransaction"), [])
        node = Node(**script(listunspent=lambda node, *params: [coin(123146)]))
        result = self.send(node)
        self.assertEqual((result["inputs_used"], result["change_sats"], result["fee_sats"]), (1, 546, 22600))


class RestrictedBuildTests(unittest.TestCase):
    """The build, the signature, the fee read off the measured size, and the wire."""

    def send(self, node, sats=100000, sources=(FROM,), **fields):
        return backend(node, **fields).send(PAYEE, sats, "", list(sources))

    def refused(self, node, sats=100000, **fields):
        return error_of(lambda: backend(node, **fields).send(PAYEE, sats, "", [FROM]))

    def test_the_build_the_signature_and_the_relay_are_three_calls_in_that_order(self):
        node = Node(**script())
        result = value_of(lambda: self.send(node), "the payment")
        tail = node.methods()[node.methods().index("listunspent"):]
        self.assertEqual(tail[:5], ["listunspent", "estimatesmartfee", "createrawtransaction",
                                    "signrawtransaction", "sendrawtransaction"])
        self.assertEqual(len(node.calls_to("createrawtransaction")), 1)
        self.assertEqual(node.calls_to("sendrawtransaction"), [(signed_tx(1, 2),)])
        self.assertEqual((result["txid"], result["amount_sats"]), ("cd" * 32, 100000))

    def test_inputs_and_outputs_are_exactly_the_picked_outpoints_and_the_two_amounts(self):
        node = Node(**script())
        self.send(node)
        inputs, outputs = node.calls_to("createrawtransaction")[0]
        self.assertEqual(inputs, [{"txid": "aa" * 32, "vout": 0}])
        self.assertEqual({name: int(value) for name, value in outputs.items()}, {PAYEE: 100000, FROM: 77400})
        self.assertTrue(all(isinstance(value, Amount) for value in outputs.values()))
        self.assertIn('{"%s": 0.00100000, "%s": 0.00077400}' % (PAYEE, FROM),
                      JsonRpcClient._request_text("createrawtransaction", [inputs, outputs]))

    def test_change_goes_to_the_first_picked_coin_unless_a_change_address_is_configured(self):
        node = Node(**script())
        self.send(node)
        self.assertEqual(sorted(outputs_of(node)[0]), sorted([PAYEE, FROM]))
        node = Node(**script())
        self.send(node, change_address=CHANGE)
        self.assertEqual(sorted(outputs_of(node)[0]), sorted([PAYEE, CHANGE]))

    def test_the_fee_is_read_off_the_measured_size_of_the_signed_transaction(self):
        node = Node(**script(signrawtransaction=signer(lambda inputs, outputs, attempt: 300)))
        result = self.send(node)
        self.assertEqual([outputs[FROM] for outputs in outputs_of(node)], [77400, 70000])
        self.assertEqual((result["change_sats"], result["fee_sats"], result["fee_reason"]),
                         (70000, 30000, "estimate"))
        self.assertEqual(node.calls_to("sendrawtransaction"), [(signed_tx(1, 2, 300 - estimated_size(1, 2)),)])

    def test_without_an_estimate_the_fallback_fee_is_used_and_named(self):
        node = Node(**script(estimatesmartfee=NO_ESTIMATE))
        result = self.send(node)
        self.assertEqual((result["fee_sats"], result["fee_reason"]), (fee_for(226), "fallback"))

    def test_an_estimate_the_node_could_not_deliver_falls_back_to_the_same_fee(self):
        for answer in (SILENCE, RpcError(-1, "boom")):
            with self.subTest(answer=type(answer).__name__):
                node = Node(**script(estimatesmartfee=answer))
                result = self.send(node)
                self.assertEqual((result["fee_sats"], result["fee_reason"]), (fee_for(226), "fallback"))

    def test_change_that_would_go_back_to_the_payee_is_paid_in_one_output(self):
        node = Node(**script())
        result = self.send(node, change_address=PAYEE)
        self.assertEqual([{name: int(value) for name, value in outputs.items()} for outputs in outputs_of(node)],
                         [{PAYEE: 177400}, {PAYEE: 180800}])
        self.assertEqual((result["change_sats"], result["fee_sats"]), (80800, 19200))

    def test_a_change_that_cannot_pay_for_its_own_output_drops_out_and_joins_the_fee(self):
        # With a change output the signed transaction is 995 bytes and leaves 500 - below the 546
        # dust limit; without it 961 bytes and 3900. The two builds alternate; the last of the six
        # carries one output, and the result reports the remainder as fee.
        node = Node(**script(signrawtransaction=signer(lambda inputs, outputs, attempt: 995 if outputs == 2 else 961)))
        result = self.send(node)
        self.assertEqual([len(outputs) for outputs in outputs_of(node)], [2, 1, 2, 1, 2, 1])
        self.assertEqual({name: int(value) for name, value in outputs_of(node)[-1].items()}, {PAYEE: 100000})
        self.assertEqual((result["change_sats"], result["fee_sats"]), (0, 100000))
        self.assertEqual(node.calls_to("sendrawtransaction"), [(signed_tx(1, 1, 961 - estimated_size(1, 1)),)])

    def test_a_signature_the_node_could_not_complete_stops_before_the_wire(self):
        node = Node(**script(signrawtransaction=lambda node, raw: {"hex": signed_tx(1, 2), "complete": False}))
        exc = self.refused(node)
        self.assertEqual(exc.reason, "sign_failed")
        self.assertNotIn("sendrawtransaction", node.methods())

    def test_a_signed_answer_that_is_not_a_transaction_stops_before_the_wire(self):
        # The right length and the right outputs, but not hex: only a character check refuses it.
        non_hex = signed_tx(1, 2).replace("ab" * SCRIPT_SIG, "zz" * SCRIPT_SIG)
        self.assertNotIn("ab", non_hex)
        answers = ({"hex": "", "complete": True}, {"hex": "ab", "complete": True}, {"hex": "abcd", "complete": True},
                   {"complete": True}, {"hex": 4294967295, "complete": True}, {"hex": None, "complete": True},
                   {"hex": non_hex, "complete": True}, {"hex": signed_tx(1, 2) + "a", "complete": True})
        for answer in answers:
            with self.subTest(answer=str(answer)[:40]):
                node = Node(**script(signrawtransaction=answer))
                exc = self.refused(node)
                self.assertEqual(exc.reason, "send_aborted")
                self.assertIn("nothing was sent", exc.message)
                self.assertNotIn("sendrawtransaction", node.methods())

    def test_an_answer_no_longer_than_the_raw_transaction_is_no_signature(self):
        # Signing only adds bytes. The raw transaction itself, or anything shorter - even one
        # that still carries every output - is not a signature of it.
        raw = raw_tx(1, 2)
        without_its_input = raw[:8] + "00" + raw[92:]   # input count 0; version, outputs, locktime kept
        self.assertEqual(len(without_its_input), len(raw) - 2 * RAW_INPUT)
        for answer in (raw, without_its_input, "ab" * 8):
            with self.subTest(answer=answer[:12], length=len(answer)):
                node = Node(**script(signrawtransaction=lambda node, built: {"hex": answer, "complete": True}))
                exc = self.refused(node)
                self.assertEqual((exc.reason, "sendrawtransaction" in node.methods()), ("send_aborted", False))
                self.assertIn("something other than the payment that was built", exc.message)

    def test_a_byte_after_the_transaction_is_refused_before_the_wire(self):
        # A stray byte after the locktime is trailing data: the transaction the node answered with
        # is not the one that was built, and the relay never sees it. (Before the strict check the
        # check only looked for the output bytes and this went out as signed.)
        stray = signed_tx(1, 2) + "ab"
        node = Node(**script(signrawtransaction=lambda node, raw: {"hex": stray, "complete": True}))
        exc = self.refused(node)
        self.assertEqual(exc.reason, "send_aborted")
        self.assertIn("something other than the payment that was built", exc.message)
        self.assertNotIn("sendrawtransaction", node.methods())

    def test_a_signature_of_some_other_transaction_stops_before_the_wire(self):
        # Well formed, hex, the right length - and its outputs pay somebody else.
        elsewhere = signed_tx(1, 2, payload=varint(2) + output_record(0x07) * 2)
        self.assertEqual(len(elsewhere), len(signed_tx(1, 2)))
        node = Node(**script(signrawtransaction=lambda node, raw: {"hex": elsewhere, "complete": True}))
        exc = self.refused(node)
        self.assertEqual(exc.reason, "send_aborted")
        self.assertIn("something other than the payment that was built", exc.message)
        self.assertNotIn("sendrawtransaction", node.methods())

    def test_a_fee_larger_than_the_coins_is_refused_before_the_wire(self):
        node = Node(**script(signrawtransaction=signer(lambda inputs, outputs, attempt: 2500)))
        exc = self.refused(node)
        self.assertEqual((exc.reason, exc.message), ("insufficient_funds", "The fee exceeds what the selected coins can pay."))
        self.assertNotIn("sendrawtransaction", node.methods())

    def test_six_builds_that_do_not_settle_are_refused_when_the_last_is_under_funded(self):
        sizes = [300, 400, 500, 600, 700, 800]
        node = Node(**script(signrawtransaction=signer(lambda inputs, outputs, attempt: sizes[attempt - 1])))
        exc = self.refused(node)
        self.assertEqual(exc.reason, "insufficient_funds")
        self.assertIn("Could not fit the payment and its fee", exc.message)
        self.assertEqual(len(node.calls_to("createrawtransaction")), 6)
        self.assertNotIn("sendrawtransaction", node.methods())

    def test_silence_during_the_build_means_nothing_was_sent(self):
        for method in ("listunspent", "createrawtransaction", "signrawtransaction"):
            with self.subTest(method=method):
                node = Node(**script(**{method: SILENCE}))
                exc = self.refused(node)
                self.assertEqual(exc.reason, "node_unreachable_before_send")
                self.assertIn("nothing was sent", exc.message)
                self.assertNotIn("sendrawtransaction", node.methods())

    def test_any_other_failure_during_the_build_is_a_definite_refusal_naming_its_type(self):
        rows = (({"createrawtransaction": RuntimeError("boom")}, "send_aborted", "RuntimeError"),
                ({"listunspent": None}, "send_aborted", "TypeError"),
                ({"createrawtransaction": 12345,
                  "signrawtransaction": lambda node, raw: {"hex": signed_tx(1, 2), "complete": True}},
                 "send_aborted", "did not come back as a transaction"),
                ({"signrawtransaction": RpcError(-8, "bad")}, "invalid_parameter", None))
        for changes, reason, named in rows:
            with self.subTest(changes=sorted(changes), named=named):
                node = Node(**script(**changes))
                exc = self.refused(node)
                self.assertEqual(exc.reason, reason)
                if named:
                    self.assertIn("nothing was sent", exc.message)
                    self.assertIn(named, exc.message)
                self.assertNotIn("sendrawtransaction", node.methods())

    def test_silence_at_the_relay_is_an_unknown_outcome(self):
        node = Node(**script(sendrawtransaction=SILENCE))
        exc = self.refused(node)
        self.assertEqual(exc.reason, "node_unreachable")
        self.assertNotIn("nothing was sent", exc.message)
        self.assertEqual(len(node.calls_to("sendrawtransaction")), 1)

    def test_a_relay_the_node_refused_keeps_the_nodes_words(self):
        node = Node(**script(sendrawtransaction=RpcError(-26, "mempool min fee not met")))
        exc = self.refused(node)
        self.assertEqual(exc.reason, "rpc_error")
        self.assertIn("-26", exc.message)
        self.assertIn("mempool min fee not met", exc.message)

    def test_the_result_names_what_was_used_and_what_was_paid(self):
        node = Node(**script(listunspent=lambda node, *params: [
            coin(200000, txid="aa"), coin(400000, address=OTHER, txid="bb")], estimatesmartfee=NO_ESTIMATE))
        result = self.send(node, sats=500000, sources=(OTHER, FROM))
        self.assertEqual(result, {"txid": "cd" * 32, "amount_sats": 500000,
                                  "fee_sats": fee_for(estimated_size(2, 2)), "inputs_used": 2, "change_sats": 96260,
                                  "fee_reason": "fallback", "confirmations": 0,
                                  "coin_scope": "restricted:2 address(es)", "source": "mazad"})


class SignedTransactionIdentityTests(unittest.TestCase):
    """The transaction the node signed is the payment that was built: only the scriptSigs and the
    witnesses may differ, because that is all signing writes (script/sign.cpp UpdateTransaction).

    A test for the built output bytes anywhere inside the answer passes for a transaction whose
    real outputs pay somebody else, as long as those bytes also appear in a scriptSig, in a
    witness item, or after the locktime. So these answers are compared field by field instead."""

    BUILT_OUTPUTS = outputs_section(2)                  # the two records the build writes
    ELSEWHERE = varint(2) + output_record(0x07) * 2     # the same size, somebody else's

    def send(self, node, sats=100000, sources=(FROM,)):
        return backend(node).send(PAYEE, sats, "", list(sources))

    def refused(self, answer):
        """The refusal of a node whose signrawtransaction answers with ``answer``."""
        node = Node(**script(signrawtransaction=lambda node, raw: {"hex": answer, "complete": True}))
        exc = error_of(lambda: self.send(node))
        self.assertEqual((exc.reason, "sendrawtransaction" in node.methods()), ("send_aborted", False))
        self.assertIn("nothing was sent", exc.message)
        return exc

    def test_the_output_bytes_carried_in_a_script_sig_do_not_make_another_payment_signed(self):
        # The built outputs, byte for byte, inside the scriptSig - where a substring test found
        # them - while the transaction's real outputs pay somebody else.
        answer = signed_tx(1, 2, script_sig=self.BUILT_OUTPUTS, payload=self.ELSEWHERE)
        self.assertIn(self.BUILT_OUTPUTS.hex(), answer)
        self.refused(answer)

    def test_the_output_bytes_carried_in_a_witness_do_not_make_another_payment_signed(self):
        answer = signed_tx(1, 2, payload=self.ELSEWHERE, witness=[[self.BUILT_OUTPUTS]])
        self.assertIn(self.BUILT_OUTPUTS.hex(), answer)
        self.refused(answer)

    def test_the_output_bytes_carried_after_the_transaction_do_not_make_another_payment_signed(self):
        answer = signed_tx(1, 2, payload=self.ELSEWHERE, trailing=self.BUILT_OUTPUTS)
        self.assertIn(self.BUILT_OUTPUTS.hex(), answer)
        self.refused(answer)

    def test_an_input_from_a_wallet_the_build_did_not_select_is_refused(self):
        # The built outputs, untouched, and a second input spending another wallet's coin.
        answer = signed_tx([{"txid": "aa" * 32, "vout": 0}, {"txid": "ee" * 32, "vout": 1}], 2)
        self.assertIn(self.BUILT_OUTPUTS.hex(), answer)
        self.refused(answer)

    def test_a_substituted_outpoint_is_refused(self):
        # One input, but at an output number the build did not select.
        answer = signed_tx([{"txid": "aa" * 32, "vout": 7}], 2)
        self.assertIn(self.BUILT_OUTPUTS.hex(), answer)
        self.refused(answer)

    def test_a_build_that_spends_a_coin_the_build_did_not_select_is_refused(self):
        # The node's own createrawtransaction answers with another wallet's outpoint and signs
        # exactly what it built: only the selected outpoints can refuse it.
        def create(node, inputs, outputs):
            substituted = [{"txid": "ee" * 32, "vout": 3}]
            node.inputs_built, node.inputs_list, node.outputs_built = len(inputs), substituted, len(outputs)
            return raw_tx(substituted, len(outputs))

        node = Node(**script(createrawtransaction=create))
        exc = error_of(lambda: self.send(node))
        self.assertEqual((exc.reason, "sendrawtransaction" in node.methods()), ("send_aborted", False))
        self.assertIn("nothing was sent", exc.message)

    def test_inputs_the_build_selected_in_another_order_are_refused(self):
        def sign(node, raw):
            return {"hex": signed_tx(list(reversed(node.inputs_list)), node.outputs_built), "complete": True}

        node = Node(**script(listunspent=lambda node, *params: [coin(200000, txid="aa"), coin(200000, txid="bb")],
                             signrawtransaction=sign))
        exc = error_of(lambda: self.send(node, sats=300000))
        self.assertEqual([row["txid"][:2] for row in node.calls_to("createrawtransaction")[0][0]], ["aa", "bb"])
        self.assertEqual((exc.reason, "sendrawtransaction" in node.methods()), ("send_aborted", False))
        self.assertIn("nothing was sent", exc.message)

    def test_outputs_in_another_order_are_refused(self):
        records = distinct_outputs(2)      # 0x10... then 0x11..., so a swap is visible

        def create(node, inputs, outputs):
            node.inputs_built, node.inputs_list, node.outputs_built = len(inputs), [dict(row) for row in inputs], len(outputs)
            return raw_tx(inputs, len(outputs), records=records)

        def sign(node, raw):
            swapped = records[OUTPUT_BYTES:] + records[:OUTPUT_BYTES]
            return {"hex": signed_tx(node.inputs_list, node.outputs_built, payload=varint(2) + swapped),
                    "complete": True}

        node = Node(**script(createrawtransaction=create, signrawtransaction=sign))
        exc = error_of(lambda: self.send(node))
        self.assertEqual((exc.reason, "sendrawtransaction" in node.methods()), ("send_aborted", False))
        self.assertIn("nothing was sent", exc.message)

    def test_outputs_substituted_for_records_of_the_same_size_are_refused(self):
        # Same size, different bytes: a comparison that measured only lengths would pass this.
        exc = self.refused(signed_tx(1, 2, payload=varint(2) + distinct_outputs(2)))
        self.assertEqual(exc.reason, "send_aborted")
        self.assertIn("nothing was sent", exc.message)

    def test_a_sequence_number_the_build_did_not_write_is_refused(self):
        exc = self.refused(signed_tx(1, 2, sequence=b"\x01\x00\x00\x00"))
        self.assertEqual(exc.reason, "send_aborted")
        self.assertIn("nothing was sent", exc.message)

    def test_a_locktime_the_build_did_not_write_is_refused(self):
        exc = self.refused(signed_tx(1, 2, locktime=0))
        self.assertEqual(exc.reason, "send_aborted")
        self.assertIn("nothing was sent", exc.message)

    def test_a_compact_size_written_where_a_single_byte_would_do_is_refused(self):
        # The input count in three bytes instead of one: the daemon's own ReadCompactSize refuses
        # a non-canonical size, so the check refuses the transaction too.
        canonical = signed_tx(1, 2)
        self.assertEqual(canonical[8:10], "01")
        self.refused(canonical[:8] + "fd0100" + canonical[10:])

    def test_a_witness_added_by_signing_is_the_one_change_that_is_allowed(self):
        # A SegWit signature: a marker, a flag and a witness per input, with the scriptSigs,
        # the outpoints and the outputs the build wrote.
        answer = signed_tx(1, 2, witness=[[b"\x30" * 71, b"\x21" + bytes(33)]])
        node = Node(**script(signrawtransaction=lambda node, raw: {"hex": answer, "complete": True}))
        result = self.send(node)
        self.assertEqual(node.calls_to("sendrawtransaction"), [(answer,)])
        self.assertEqual((result["txid"], result["amount_sats"]), ("cd" * 32, 100000))
