"""Spend limits stated in dollars: the grammar, the conversion, the stored file.

A limit in coins means nothing next to its dollar value, so a mainnet server
takes its limits in USD and converts them at the MAZA price it holds. Every
expected number in here is worked out from the definition written in the
module's docstring -

    satoshis = floor(dollars / price_per_maza * 1e8), rounded DOWN at the satoshi

- by hand or by integer arithmetic spelled out in the test, never by calling
the module. The price objects are strings, as the price module hands them over.
"""

import decimal
import errno
import json
import os
import random
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from maza_mcp import limits  # noqa: E402
from maza_mcp.money import MAX_MONEY_SATS, COIN  # noqa: E402
from outcome_harness import refusal_of, value_of  # noqa: E402

COIN_USD = "0.0025"  # 100 MAZA for a quarter


class DollarGrammarTests(unittest.TestCase):
    """A dollar amount is a plain decimal: no sign, no exponent, at most 8 places."""

    def test_plain_amounts_are_read_as_millionths_of_a_cent(self):
        # one unit = 1e-8 USD, the same scale satoshis give MAZA
        self.assertEqual(limits.usd_units("50"), 5_000_000_000)
        self.assertEqual(limits.usd_units("50.5"), 5_050_000_000)
        self.assertEqual(limits.usd_units("0.00000001"), 1)
        self.assertEqual(limits.usd_units("999999999999.99999999"), 99_999_999_999_999_999_999)
        self.assertEqual(limits.usd_units("050"), 5_000_000_000)  # leading zeros are not a different number

    def test_anything_that_is_not_a_plain_amount_is_refused(self):
        # Before: no such grammar existed. The test names the forms a person or an
        # agent might send; each is refused with the field's name in the message.
        for bad in ("", "0", "-1", "+1", "1e3", "1,5", " 5", "5 ", "abc", "1.", ".5", "1.123456789",
                    "1000000000000", 5, 5.5, None, True, [50]):
            with self.subTest(value=bad):
                with self.assertRaises(limits.LimitsError) as refused:
                    limits.usd_units(bad, field="max_send_usd")
                self.assertEqual(refused.exception.code, "invalid_amount")
                self.assertIn("max_send_usd", refused.exception.message)

    def test_the_grammar_is_the_one_the_convert_tool_already_reads(self):
        # convert takes a dollar amount through the same shape; two grammars for
        # "a dollar amount" would be one too many
        from maza_mcp import tools
        self.assertEqual(limits.USD_RE.pattern, tools._USD_RE.pattern)

    def test_an_amount_round_trips_through_its_text(self):
        for units in (1, 5_050_000_000, 99_999_999_999_999_999_999):
            self.assertEqual(value_of(lambda: limits.usd_units(limits.usd_text(units)), "the amount in units"), units)
        self.assertEqual(limits.usd_text(5_050_000_000), "50.50000000")
        self.assertEqual(limits.usd_text(1), "0.00000001")


class ConversionTests(unittest.TestCase):
    """dollars -> satoshis, rounded down, from a price the price module held."""

    def test_a_whole_number_of_coins_converts_exactly(self):
        # $50 at $0.0025 per MAZA: 50 / 0.0025 = 20000 MAZA
        self.assertEqual(limits.usd_to_sats(5_000_000_000, COIN_USD), 20_000 * COIN)

    def test_a_fraction_of_a_satoshi_is_rounded_down(self):
        # $10 at $0.0003: 10 / 0.0003 = 33333.333... MAZA, and the floor is at the SATOSHI:
        # 1e9 dollar-units * 1e8 sats per MAZA / 30000 price-units = 3333333333333.33 -> 3333333333333
        self.assertEqual((10**9 * 10**8) // 30000, 3_333_333_333_333)
        self.assertEqual(limits.usd_to_sats(1_000_000_000, "0.0003"), 3_333_333_333_333)

    def test_a_coin_worth_a_hundredth_of_a_cent_takes_a_huge_dollar_limit_far(self):
        # $100 at $0.00001234 (1234 price-units): 100 / 0.00001234 = 8103727.714... MAZA, floored at
        # the satoshi: 1e10 dollar-units * 1e8 / 1234 = 810372771474878.6 -> 810372771474878
        expected = (100 * 10**8 * 10**8) // 1234
        self.assertEqual(expected, 810_372_771_474_878)
        self.assertEqual(limits.usd_to_sats(10_000_000_000, "0.00001234"), expected)

    def test_the_result_is_never_more_than_the_money_that_can_exist(self):
        # $1e12 at $0.00000001 asks for 1e20 MAZA; the most that can exist is MAX_MONEY_SATS
        self.assertEqual(limits.usd_to_sats(100_000_000_000_000_000_000, "0.00000001"), MAX_MONEY_SATS)

    def test_the_answer_is_the_floor_and_no_satoshi_more(self):
        # The definition, checked straight against Decimal: n sats cost at most the
        # dollars, and one satoshi more would cost more than the dollars.
        prices = ("0.0025", "0.0003", "0.00001234", "0.12345678", "0.00000001", "1", "999999.99999999", "3.14159265")
        amounts = ("0.01", "1", "50", "50.5", "1234.5678", "0.00000001", "999999.99999999")
        with decimal.localcontext() as ctx:
            ctx.prec = 80
            for price in prices:
                for amount in amounts:
                    dollars = decimal.Decimal(amount)
                    rate = decimal.Decimal(price)
                    got = limits.usd_to_sats(limits.usd_units(amount), price)
                    with self.subTest(amount=amount, price=price):
                        self.assertLessEqual(decimal.Decimal(got) * rate / COIN, dollars)
                        if got < MAX_MONEY_SATS:
                            self.assertGreater(decimal.Decimal(got + 1) * rate / COIN, dollars)

    def test_the_answer_is_the_exact_fraction_including_the_largest_amounts(self):
        # The module divides with 60-digit decimals and takes int() for the floor. This is the same quotient
        # in integer arithmetic, where nothing is rounded: units * 10**8 // price_units.
        random.seed(7)
        top = 9999_9999_9999_9999_9999  # twelve digits and eight places: the most the grammar states
        cases = [(units, price_units) for units in (1, 9, top) for price_units in (1, 3, 25_000, 10**8, top)]
        cases += [(random.randint(1, top), random.randint(1, top)) for _ in range(300)]
        for units, price_units in cases:
            price = "%d.%08d" % divmod(price_units, 10**8)
            with self.subTest(units=units, price_units=price_units):
                self.assertEqual(limits.usd_to_sats(units, price), min(MAX_MONEY_SATS, units * 10**8 // price_units))

    def test_a_price_that_is_not_a_positive_amount_is_refused(self):
        for bad in ("0", "-0.0025", "abc", "1e-8", "", None, 0.0025):
            with self.subTest(price=bad):
                refused = refusal_of(lambda: limits.usd_to_sats(5_000_000_000, bad), limits.LimitsError)
                self.assertEqual(refused.code, "invalid_price")

    def test_an_amount_that_is_not_a_unit_count_is_refused(self):
        for bad in ("5", 5.5, None, True):
            with self.subTest(units=bad):
                with self.assertRaises(limits.LimitsError) as refused:
                    limits.usd_to_sats(bad, COIN_USD)
                self.assertEqual(refused.exception.code, "invalid_amount")


class PairTests(unittest.TestCase):
    """Both limits of one server, as the policy wants them: two numbers in satoshis."""

    def test_a_dollar_pair_is_converted_at_the_price(self):
        self.assertEqual(limits.pair("usd", "50", "200", COIN_USD), (20_000 * COIN, 80_000 * COIN))

    def test_a_coin_pair_needs_no_price(self):
        self.assertEqual(limits.pair("maza", "5", "20"), (5 * COIN, 20 * COIN))
        self.assertEqual(limits.pair("maza", "5", "20", COIN_USD), (5 * COIN, 20 * COIN))

    def test_a_dollar_pair_without_a_price_is_refused(self):
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("usd", "50", "200", None)
        self.assertEqual(refused.exception.code, "unpriced")

    def test_a_day_below_its_payment_is_refused(self):
        for currency, price in (("usd", COIN_USD), ("maza", None)):
            with self.subTest(currency=currency):
                with self.assertRaises(limits.LimitsError) as refused:
                    limits.pair(currency, "5", "4", price)
                self.assertEqual(refused.exception.code, "daily_below_payment")
                self.assertIn("max_daily", refused.exception.message)

    def test_a_maza_day_below_its_payment_is_stated_in_maza_not_in_dollars(self):
        # the message formats the two limits: a MAZA pair was formatted with usd_text(), which
        # prints a satoshi count as if the numbers were dollars. from_sats() and the unit name say
        # what the limit actually is.
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("maza", "2", "1")
        self.assertEqual(refused.exception.code, "daily_below_payment")
        self.assertIn("1.00000000 MAZA", refused.exception.message)
        self.assertIn("2.00000000 MAZA", refused.exception.message)
        self.assertNotIn("USD", refused.exception.message)
        # the dollar branch says dollars, and still names both fields
        with self.assertRaises(limits.LimitsError) as dollars:
            limits.pair("usd", "5", "4", COIN_USD)
        self.assertIn("4.00000000 USD", dollars.exception.message)
        self.assertIn("5.00000000 USD", dollars.exception.message)

    def test_an_amount_the_grammar_refuses_names_its_field(self):
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("usd", "abc", "200", COIN_USD)
        self.assertEqual((refused.exception.code, "max_send_usd" in refused.exception.message), ("invalid_amount", True))
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("usd", "50", "abc", COIN_USD)
        self.assertEqual((refused.exception.code, "max_daily_usd" in refused.exception.message), ("invalid_amount", True))
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("maza", "1e3", "20")
        self.assertEqual(refused.exception.code, "invalid_amount")

    def test_a_coin_amount_is_read_by_the_money_modules_own_grammar(self):
        # the same bound the rest of the server lives by: nothing above the money supply
        from maza_mcp.money import MAX_SUPPLY_MAZA, from_sats
        with self.assertRaises(limits.LimitsError):
            limits.pair("maza", from_sats(MAX_MONEY_SATS + 1), from_sats(MAX_MONEY_SATS))
        self.assertEqual(limits.pair("maza", from_sats(MAX_MONEY_SATS), from_sats(MAX_MONEY_SATS)),
                         (MAX_MONEY_SATS, MAX_MONEY_SATS))
        # the supply the money module names, written as an amount, is exactly that bound
        self.assertEqual(limits.pair("maza", MAX_SUPPLY_MAZA, MAX_SUPPLY_MAZA), (MAX_MONEY_SATS, MAX_MONEY_SATS))

    def test_an_unknown_unit_is_refused(self):
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("eur", "50", "200", COIN_USD)
        self.assertEqual(refused.exception.code, "unknown_currency")


class ZeroSatoshiLimitTests(unittest.TestCase):
    """A positive dollar limit must buy at least one satoshi: a cap of zero is not a limit.

    The conversion floors at the satoshi, so a small enough limit against a high enough price
    asks for a fraction of a satoshi and the floor is 0. Handed on, that 0 is not the
    restrictive pair the operator wrote - it is a cap of zero, which is not a limit at all -
    so the pair must be refused rather than converted. Every case here is stated from the
    integer floor (units * 1e8 // price-units), never from the module's own answer.
    """

    def test_a_dollar_pair_that_floors_to_zero_satoshis_is_refused(self):
        # $0.00000001 at $2 per MAZA is 5e-9 MAZA: zero satoshis, not a limit
        self.assertEqual(1 * 10**8 // (2 * 10**8), 0)
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("usd", "0.00000001", "0.00000001", "2")
        self.assertEqual(refused.exception.code, "amount_below_one_satoshi")
        self.assertIn("max_send_usd", refused.exception.message)
        self.assertIn("0.00000001", refused.exception.message)
        self.assertIn("satoshi", refused.exception.message)

    def test_a_payment_limit_that_floors_to_zero_is_refused_beside_a_large_day(self):
        # the day's limit is real and the payment's is not: the pair is still refused, because
        # a per-payment cap of zero is not the restrictive pair that was asked for
        self.assertEqual(1 * 10**8 // (2 * 10**8), 0)
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("usd", "0.00000001", "500", "2")
        self.assertEqual(refused.exception.code, "amount_below_one_satoshi")
        self.assertIn("max_send_usd", refused.exception.message)

    def test_the_refusal_names_the_field_that_floors_to_zero(self):
        # $0.00000002 at $2 is exactly one satoshi; a day of $0.00000001 beside it is zero
        with self.assertRaises(limits.LimitsError) as refused:
            limits.pair("usd", "0.00000002", "0.00000001", "2")
        self.assertEqual(refused.exception.code, "amount_below_one_satoshi")
        self.assertIn("max_daily_usd", refused.exception.message)

    def test_exactly_one_satoshi_is_the_smallest_dollar_limit_accepted(self):
        # 2e-8 USD at $2 per MAZA is 1e-8 MAZA: one satoshi, and a real limit
        self.assertEqual(2 * 10**8 // (2 * 10**8), 1)
        self.assertEqual(limits.pair("usd", "0.00000002", "0.00000002", "2"), (1, 1))

    def test_a_tiny_limit_is_still_a_limit_while_it_buys_a_satoshi(self):
        # the refusal is about the converted value, never about how small the amount looks:
        # $0.00000001 at $0.00000001 per MAZA is one whole MAZA
        self.assertEqual(limits.pair("usd", "0.00000001", "0.00000001", "0.00000001"),
                         (100_000_000, 100_000_000))

    def test_a_coin_pair_of_one_satoshi_is_unaffected(self):
        # a limit stated in coins is already in satoshis: one satoshi is a real limit there
        self.assertEqual(limits.pair("maza", "0.00000001", "0.00000001"), (1, 1))

    def test_every_accepted_dollar_pair_is_a_real_limit(self):
        # The invariant, over the amounts and prices a mainnet server can hold: a pair is either
        # refused by name, or BOTH of its caps buy at least one satoshi. The expected floor is
        # integer arithmetic spelled out here, not the module's answer.
        prices = ("0.00000001", "0.00001234", "0.0025", "0.12345678", "1", "2", "3.14159265",
                  "999999.99999999")
        amounts = ("0.00000001", "0.00000002", "0.00000003", "0.01", "1", "50", "1234.5678",
                   "999999.99999999")
        daily = "999999.99999999"
        daily_units = int(decimal.Decimal(daily).scaleb(8))
        for price in prices:
            price_units = int(decimal.Decimal(price).scaleb(8))
            daily_expected = min(MAX_MONEY_SATS, daily_units * 10**8 // price_units)
            for amount in amounts:
                units = int(decimal.Decimal(amount).scaleb(8))
                expected = min(MAX_MONEY_SATS, units * 10**8 // price_units)
                with self.subTest(amount=amount, price=price):
                    if expected == 0 or daily_expected == 0:
                        with self.assertRaises(limits.LimitsError) as refused:
                            limits.pair("usd", amount, daily, price)
                        self.assertEqual(refused.exception.code, "amount_below_one_satoshi")
                    else:
                        got = limits.pair("usd", amount, daily, price)
                        self.assertEqual(got, (expected, daily_expected))
                        self.assertTrue(got[0] >= 1 and got[1] >= 1,
                                        "an accepted cap must buy at least one satoshi: %r at price %s"
                                        % (got, price))


class _Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-mcp-limits-")
        self.path = os.path.join(self.dir, limits.LIMITS_FILENAME)

    def stored(self, **changes):
        stored = {"version": 1, "currency": "usd", "max_send": "5.00000000", "max_daily": "20.00000000", "updated": 1_730_000_000}
        stored.update(changes)
        return stored

    def put(self, payload):
        with open(self.path, "w", encoding="utf-8") as handle:
            if isinstance(payload, str):
                handle.write(payload)
            else:
                json.dump(payload, handle)
        os.chmod(self.path, 0o600)


class StoredFileTests(_Store):
    """What a restart reads back: trusted only when it is exactly what write() leaves."""

    def test_without_a_file_there_is_nothing_stored_and_no_error(self):
        self.assertEqual(limits.read(self.path), (None, None))
        self.assertEqual(limits.read(os.path.join(self.dir, "no-such-dir", limits.LIMITS_FILENAME)), (None, None))

    def test_what_is_written_reads_back_unchanged(self):
        stored = limits.write(self.path, "usd", "50", "200.5", now=1_730_000_123)
        self.assertEqual(stored, {"version": 1, "currency": "usd", "max_send": "50.00000000",
                                  "max_daily": "200.50000000", "updated": 1_730_000_123})
        self.assertEqual(limits.read(self.path), (stored, None))
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), stored)

    def test_a_coin_pair_is_stored_in_coins(self):
        stored = limits.write(self.path, "maza", "5", "20", now=7)
        self.assertEqual((stored["currency"], stored["max_send"], stored["max_daily"]), ("maza", "5.00000000", "20.00000000"))

    def test_the_file_is_owner_only(self):
        # Before: no such file. Limits that someone else could edit would be no limits.
        limits.write(self.path, "usd", "50", "200", now=1)
        info = os.lstat(self.path)
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
        self.assertLessEqual(info.st_size, limits.MAX_FILE_BYTES)

    @unittest.skipUnless(os.name == "posix", "owner and mode are POSIX facts")
    def test_the_file_is_owned_by_this_user(self):
        limits.write(self.path, "usd", "50", "200", now=1)
        self.assertEqual(os.lstat(self.path).st_uid, os.getuid())

    def test_the_write_leaves_exactly_one_file_behind(self):
        # written whole through a temporary file that is renamed into place: a reader
        # sees the old limits or the new ones, and a crash leaves no half-written file
        limits.write(self.path, "usd", "50", "200", now=1)
        limits.write(self.path, "usd", "1", "10", now=2)
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])
        self.assertEqual(limits.read(self.path)[0]["max_send"], "1.00000000")

    def test_a_directory_that_cannot_hold_the_file_is_refused_and_the_old_file_stays(self):
        # Before: no such file. The limit in force must not vanish on a failed write.
        limits.write(self.path, "usd", "50", "200", now=1)
        blocked = os.path.join(self.path, limits.LIMITS_FILENAME)  # a path THROUGH a regular file
        with self.assertRaises(limits.LimitsError) as refused:
            limits.write(blocked, "usd", "1", "10", now=2)
        self.assertEqual(refused.exception.code, "limits_unwritable")
        self.assertEqual(limits.read(self.path)[0]["max_send"], "50.00000000")
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])

    def test_a_pair_the_rules_refuse_is_never_written(self):
        for currency, send, daily in (("usd", "5", "4"), ("usd", "abc", "20"), ("maza", "0", "20")):
            with self.subTest(send=send, daily=daily):
                with self.assertRaises(limits.LimitsError):
                    limits.write(self.path, currency, send, daily, now=1)
                self.assertFalse(os.path.exists(self.path))

    def test_a_file_that_is_not_json_is_reported(self):
        self.put("{not json")
        stored, error = limits.read(self.path)
        self.assertIsNone(stored)
        self.assertEqual(error and error.code, "limits_corrupt")

    def test_a_file_of_the_wrong_shape_is_reported(self):
        wrong = [self.stored(version=2), self.stored(extra="x"), self.stored(currency="eur"), self.stored(updated="yesterday"),
                 {"version": 1, "currency": "usd", "max_send": "5.00000000"}, [self.stored()],
                 self.stored(max_send=5), self.stored(max_send="abc"), self.stored(max_send="5"), self.stored(max_daily="4.00000000")]
        for payload in wrong:
            with self.subTest(payload=payload):
                self.put(json.dumps(payload))
                stored, error = value_of(lambda: limits.read(self.path), "the stored limits")
                self.assertIsNone(stored)
                self.assertEqual(error and error.code, "limits_corrupt")

    def test_a_file_larger_than_the_cap_is_reported_without_being_parsed(self):
        self.put(" " * (limits.MAX_FILE_BYTES + 1))
        opened, real_open = [], open

        def recording_open(file, *args, **kwargs):
            opened.append(file)
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", recording_open):
            stored, error = limits.read(self.path)
        self.assertEqual((stored, error and error.code, opened), (None, "limits_oversized", []))

    def test_a_directory_in_place_of_the_file_is_not_a_file(self):
        os.mkdir(self.path)
        stored, error = limits.read(self.path)
        self.assertIsNone(stored)
        self.assertEqual(error and error.code, "limits_unsafe")

    @unittest.skipUnless(os.name == "posix", "modes and links are POSIX facts")
    def test_a_link_in_place_of_the_file_is_not_trusted(self):
        real = os.path.join(self.dir, "elsewhere.json")
        with open(real, "w", encoding="utf-8") as handle:
            json.dump(self.stored(), handle)
        os.symlink(real, self.path)
        stored, error = limits.read(self.path)
        self.assertIsNone(stored)
        self.assertEqual(error and error.code, "limits_unsafe")

    @unittest.skipUnless(os.name == "posix", "modes are a POSIX fact")
    def test_a_pipe_in_place_of_the_file_is_not_opened(self):
        # A link's own mode (0o777) and a directory's failed open refuse them by other rules; a
        # pipe with an owner-only mode is the one thing that is neither, and opening it would wait
        # for a writer - on the payment path. It is refused before anything is opened.
        os.mkfifo(self.path)
        opened, real_open = [], os.open  # the descriptor opener is the first open read() makes

        def recording_open(file, *args, **kwargs):
            opened.append(file)
            return real_open(file, *args, **kwargs)

        with mock.patch("os.open", recording_open):
            stored, error = limits.read(self.path)
        self.assertEqual((stored, error and error.code, opened), (None, "limits_unsafe", []))
        self.assertIn("not a regular file", error.message)
        os.unlink(self.path)

    def test_a_file_others_could_have_written_is_not_trusted(self):
        self.put(self.stored())
        os.chmod(self.path, 0o664)
        stored, error = limits.read(self.path)
        self.assertIsNone(stored)
        self.assertEqual(error and error.code, "limits_unsafe")

    def test_a_file_readable_by_the_group_alone_or_by_others_alone_is_not_trusted(self):
        # Each class of other users on its own: the group (read, then write) and everyone else (read, then write).
        self.put(self.stored())
        for mode in (0o640, 0o620, 0o604, 0o602):
            os.chmod(self.path, mode)
            stored, error = limits.read(self.path)
            self.assertEqual((stored, error and error.code), (None, "limits_unsafe"), oct(mode))
        os.chmod(self.path, 0o600)

    def test_a_write_that_fails_closes_its_handle_and_leaves_the_old_file_as_it_was(self):
        limits.write(self.path, "usd", "5", "20", now=1)
        with open(self.path, "rb") as handle:
            before = handle.read()
        opened, closed = [], []
        real_mkstemp, real_close = tempfile.mkstemp, os.close

        def recording_mkstemp(*args, **kwargs):
            handle, temporary = real_mkstemp(*args, **kwargs)
            opened.append(handle)
            return handle, temporary

        def recording_close(handle):
            # Another thread may close a descriptor of its own meanwhile: this write's are the ones recorded.
            if handle in opened:
                closed.append(handle)
            return real_close(handle)

        with mock.patch("tempfile.mkstemp", recording_mkstemp), mock.patch("os.close", recording_close), \
                mock.patch("os.write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(limits.LimitsError) as refused:
                limits.write(self.path, "usd", "6", "20", now=2)
        self.assertEqual(refused.exception.code, "limits_unwritable")
        self.assertIn("No space left on device", refused.exception.message)
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual((len(opened), set(closed)), (1, set(opened)))  # the one descriptor opened was closed
        self.assertEqual(os.listdir(self.dir), [limits.LIMITS_FILENAME])  # and no half-written file was left

    def test_a_file_that_cannot_be_opened_is_reported_as_unsafe(self):
        self.put(self.stored())
        real_open = os.open  # the descriptor opener is the first open read() makes

        def refusing_open(file, *args, **kwargs):
            if str(file) == self.path:
                raise IsADirectoryError(errno.EISDIR, "Is a directory")
            return real_open(file, *args, **kwargs)

        with mock.patch("os.open", refusing_open):
            stored, error = limits.read(self.path)
        self.assertEqual((stored, error and error.code), (None, "limits_unsafe"))
        self.assertIn("IsADirectoryError", error.message)

    def test_a_file_that_grew_after_it_was_inspected_is_reported_without_being_parsed(self):
        self.put("x" * 5000)  # not JSON: parsed, it would be reported as corrupt instead
        real_lstat, real_fstat = os.lstat, os.fstat

        def smaller_than_it_is(path):
            info = real_lstat(path)
            return os.stat_result(info[:6] + (10,) + info[7:])  # every fact as it is, but the size

        def smaller_than_it_is_by_descriptor(descriptor):
            info = real_fstat(descriptor)
            return os.stat_result(info[:6] + (10,) + info[7:])  # the opened file is lied about too

        with mock.patch("os.lstat", smaller_than_it_is), mock.patch("os.fstat", smaller_than_it_is_by_descriptor):
            stored, error = limits.read(self.path)
        self.assertEqual((stored, error and error.code), (None, "limits_oversized"))

    @unittest.skipUnless(os.name == "posix" and os.geteuid() == 0, "only root can hand a file to another user")
    def test_a_file_owned_by_someone_else_is_not_trusted(self):
        self.put(self.stored())
        os.chown(self.path, 1, 1)
        try:
            stored, error = limits.read(self.path)
        finally:
            os.chown(self.path, os.getuid(), os.getgid())
        self.assertIsNone(stored)
        self.assertEqual(error and error.code, "limits_unsafe")




class DollarValueTests(unittest.TestCase):
    """usd_value_up: the dollar value of a coin amount, rounded UP, on integers."""

    def test_the_value_of_coins_is_the_coins_times_the_price(self):
        # 150 MAZA at 0.0025 USD: 150 * 10**8 satoshis * 250_000 price units, over 10**8 = 37_500_000 units
        self.assertEqual(limits.usd_value_up(150 * COIN, "0.0025"), 150 * 250_000)
        self.assertEqual(limits.usd_text(limits.usd_value_up(150 * COIN, "0.0025")), "0.37500000")

    def test_a_fraction_of_the_smallest_dollar_unit_rounds_up_never_down(self):
        # one satoshi at 0.0025 USD is 0.0025 of a 1e-8 USD unit: a whole unit, not zero
        self.assertEqual(limits.usd_value_up(1, "0.0025"), 1)
        # one MAZA and one satoshi at 0.0025 USD is 250_000 units and 0.0025 more: 250_001
        self.assertEqual(limits.usd_value_up(COIN + 1, "0.0025"), 250_001)
        self.assertEqual(limits.usd_value_up(0, "0.0025"), 0)

    def test_an_amount_that_is_not_a_satoshi_count_is_refused(self):
        for bad in (-1, True, "1", 1.5):
            with self.subTest(bad=bad):
                with self.assertRaises(limits.LimitsError) as caught:
                    limits.usd_value_up(bad, "0.0025")
                self.assertEqual(caught.exception.code, "invalid_amount")

    def test_a_price_the_grammar_refuses_is_refused_by_name(self):
        for bad in ("abc", "0", "-1", None, 0.0025):
            with self.subTest(bad=bad):
                refused = refusal_of(lambda: limits.usd_value_up(COIN, bad), limits.LimitsError)
                self.assertEqual(refused.code, "invalid_price")


class DollarProseTests(unittest.TestCase):
    """``usd_short``: the figure a person reads - at least cents, and no zero at the end that says nothing."""

    def test_prose_shows_cents_and_no_more_than_the_figure_has(self):
        for units, text in ((500_000_000, "5.00"), (550_000_000, "5.50"), (100_000_000, "1.00"), (37_500_000, "0.375"), (250_000, "0.0025"),
                            (10, "0.0000001"), (120_500_000, "1.205"), (0, "0.00")):
            self.assertEqual(limits.usd_short(units), text, units)

    def test_prose_drops_a_trailing_zero_and_keeps_every_other_figure(self):
        # 0.00000010 and 0.0000001 are one number: the zero at the end says nothing, the rest does.
        self.assertEqual(limits.usd_short(500_100_000), "5.001")
        self.assertEqual(limits.usd_short(500_000_010), "5.0000001")

    def test_prose_is_refused_for_what_is_not_a_unit_count(self):
        for bad in (True, 1.5, "5", None):
            with self.assertRaises(limits.LimitsError):
                limits.usd_short(bad)


class StoredDollarLimitTests(unittest.TestCase):
    """A stored dollar pair is validated as text and as order, not converted at a made-up price.

    The file alone cannot say what a dollar buys: the conversion needs the price held NOW, and
    that belongs to the payment layer (pair() at the held price), not to the read of the file.
    """

    def _write(self, max_send, max_daily):
        folder = tempfile.mkdtemp(prefix="maza-mcp-limits-stored-")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "limits.json")
        body = json.dumps({"version": 1, "currency": "usd", "max_send": max_send,
                           "max_daily": max_daily, "updated": 1700000000}, sort_keys=True, separators=(",", ":"))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.chmod(path, 0o600)
        return path

    def test_a_stored_dollar_pair_that_buys_no_satoshi_at_a_high_price_is_still_read(self):
        path = self._write("0.00000001", "0.00000002")
        stored, error = limits.read(path)
        self.assertIsNone(error)
        self.assertEqual((stored["max_send"], stored["max_daily"]), ("0.00000001", "0.00000002"))
        refused = refusal_of(lambda: limits.pair("usd", "0.00000001", "0.00000002", "2"), limits.LimitsError)
        self.assertEqual(refused.code, "amount_below_one_satoshi")

    def test_reading_the_stored_file_does_not_convert_it_at_a_price(self):
        # the file alone cannot say what a dollar buys: the read must not convert at a price it
        # made up, so pair() (which needs one) is not called while the file is parsed
        path = self._write("50.00000000", "200.00000000")
        with mock.patch.object(limits, "pair", side_effect=limits.LimitsError("unpriced", "no price is held")):
            stored, error = limits.read(path)
        self.assertIsNone(error, error and error.message)
        self.assertEqual(stored["max_send"], "50.00000000")

    def test_a_stored_pair_whose_day_is_below_its_payment_is_corrupt(self):
        path = self._write("5.00000000", "1.00000000")
        stored, error = limits.read(path)
        self.assertIsNone(stored)
        self.assertEqual(error.code, "limits_corrupt")


if __name__ == "__main__":
    unittest.main()
