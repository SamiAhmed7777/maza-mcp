"""The maza: payment URI: the same contract as MazaCore's desktop wallet.

The rules are MazaCore's own (tag 0.16.4, the files identical at v0.16.3,
``src/qt/guiutil.cpp`` lines
146-206 for parsing and 221-243 for formatting, ``src/qt/bitcoinunits.cpp``
lines 144-181 for the amount). Two places are deliberately stricter and are
locked here by name: a ``maza://`` prefix loses exactly its own seven
characters, and an amount is digits only.
"""

import sys
import unittest

sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from maza_mcp import addresses, money, uri  # noqa: E402

# A well-formed main-net address; its content does not matter to the URI rules.
ADDRESS = addresses.base58check_encode(50, bytes(range(20)))
MAX = money.MAX_MONEY_SATS


class FormatTests(unittest.TestCase):
    def test_without_an_amount_it_is_just_scheme_and_address(self):
        self.assertEqual(uri.format_uri(ADDRESS), "maza:" + ADDRESS)
        self.assertEqual(uri.format_uri(ADDRESS, 0), "maza:" + ADDRESS)
        self.assertEqual(uri.format_uri(ADDRESS, None), "maza:" + ADDRESS)

    def test_the_amount_has_eight_decimals_and_no_separator(self):
        self.assertEqual(uri.format_uri(ADDRESS, 50_000_000), "maza:%s?amount=0.50000000" % ADDRESS)
        self.assertEqual(uri.format_uri(ADDRESS, 1), "maza:%s?amount=0.00000001" % ADDRESS)
        self.assertEqual(uri.format_uri(ADDRESS, MAX), "maza:%s?amount=2400000000.00000000" % ADDRESS)

    def test_a_negative_or_above_supply_amount_is_refused_not_formatted(self):
        # parse_uri refuses both of these, so format_uri must never build them: a
        # payment request that the wallets reject is not a payment request.
        for bad in (-1, -100_000_000, -MAX):
            with self.assertRaises(uri.UriError, msg=repr(bad)) as caught:
                uri.format_uri(ADDRESS, bad)
            self.assertIn("must be a positive", str(caught.exception), repr(bad))
        for bad in (MAX + 1, MAX * 2):
            with self.assertRaises(uri.UriError, msg=repr(bad)) as caught:
                uri.format_uri(ADDRESS, bad)
            self.assertIn("exceeds the maximum money supply", str(caught.exception), repr(bad))

    def test_an_amount_that_is_not_a_whole_number_of_satoshis_is_refused(self):
        # Anything that is not an int is refused as a UriError, not passed through to
        # from_sats (whose MoneyError would leave the caller with two error types).
        for bad in (1.5, 50_000_000.0, "1", True):
            try:
                text = uri.format_uri(ADDRESS, bad)
            except ValueError as caught:
                self.assertIsInstance(caught, uri.UriError, "%r raised %r, not UriError" % (bad, caught))
                self.assertIn("whole number of satoshis", str(caught), repr(bad))
            else:
                self.fail("%r was formatted as %r instead of refused" % (bad, text))

    def test_label_then_message_and_everything_reserved_is_escaped(self):
        self.assertEqual(uri.format_uri(ADDRESS, None, "Coffee & tea"), "maza:%s?label=Coffee%%20%%26%%20tea" % ADDRESS)
        self.assertEqual(uri.format_uri(ADDRESS, 150_000_000, "Lunch", "Thank you!"),
                         "maza:%s?amount=1.50000000&label=Lunch&message=Thank%%20you%%21" % ADDRESS)
        self.assertEqual(uri.format_uri(ADDRESS, None, "a/b?c=d&e"),
                         "maza:%s?label=a%%2Fb%%3Fc%%3Dd%%26e" % ADDRESS)

    def test_what_is_formatted_parses_back_to_the_same_request(self):
        for sats, label, message in ((None, None, None), (50_000_000, None, None), (150_000_000, "Coffee & tea", "Thank you!"),
                                     (MAX, "100%", "a/b?c=d")):
            parsed = uri.parse_uri(uri.format_uri(ADDRESS, sats, label, message))
            self.assertEqual(parsed["address"], ADDRESS)
            self.assertEqual(parsed["amount_sats"], sats)
            self.assertEqual((parsed["label"], parsed["message"]), (label, message))


class SchemeAndAddressTests(unittest.TestCase):
    def test_the_scheme_is_case_insensitive_and_the_address_is_never_case_folded(self):
        mixed = addresses.base58check_encode(50, bytes(range(20)))  # starts with "M" and mixed-case after it
        for scheme in ("maza", "MAZA", "Maza"):
            parsed = uri.parse_uri("%s:%s" % (scheme, mixed))
            self.assertEqual(parsed["address"], mixed)
            self.assertEqual(parsed["uri"], "%s:%s" % (scheme, mixed))

    def test_a_double_slash_prefix_costs_exactly_its_own_seven_characters(self):
        # upstream replaces 11 characters with 7, which cuts four off the address
        self.assertEqual(uri.parse_uri("maza://" + ADDRESS)["address"], ADDRESS)
        self.assertEqual(uri.parse_uri("MAZA://" + ADDRESS)["address"], ADDRESS)

    def test_one_trailing_slash_is_trimmed_and_only_one(self):
        self.assertEqual(uri.parse_uri("maza:%s/" % ADDRESS)["address"], ADDRESS)
        self.assertEqual(uri.parse_uri("maza:%s//" % ADDRESS)["address"], ADDRESS + "/")
        self.assertEqual(uri.parse_uri("maza://%s/" % ADDRESS)["address"], ADDRESS)

    def test_space_around_the_whole_uri_is_ignored(self):
        self.assertEqual(uri.parse_uri("  maza:%s  \n" % ADDRESS)["address"], ADDRESS)

    def test_another_scheme_an_empty_text_or_a_missing_address_is_refused(self):
        for text, fragment in (("bitcoin:%s" % ADDRESS, "scheme"), ("", "empty"), ("   ", "empty"),
                               ("maza:", "no address"), ("maza:?amount=1", "no address"), ("maza://", "no address"),
                               (" Maz:%s" % ADDRESS, "scheme")):
            with self.assertRaises(uri.UriError, msg=text) as caught:
                uri.parse_uri(text)
            self.assertIn(fragment, str(caught.exception), text)

    def test_a_uri_without_a_query_has_no_amount_label_or_message(self):
        parsed = uri.parse_uri("maza:" + ADDRESS)
        self.assertEqual(parsed, {"uri": "maza:" + ADDRESS, "address": ADDRESS, "amount_sats": None,
                                  "label": None, "message": None, "ignored_keys": []})


class AmountTests(unittest.TestCase):
    def parse_amount(self, text):
        return uri.parse_uri("maza:%s?amount=%s" % (ADDRESS, text))["amount_sats"]

    def test_the_desktop_wallet_s_amount_rules(self):
        self.assertEqual(self.parse_amount(".5"), 50_000_000)        # a bare fraction is 0.5
        self.assertEqual(self.parse_amount("5."), 500_000_000)
        self.assertEqual(self.parse_amount("1"), 100_000_000)
        self.assertEqual(self.parse_amount("1.00000000"), 100_000_000)
        self.assertEqual(self.parse_amount("0.00000001"), 1)
        self.assertEqual(self.parse_amount("1%20000.5"), 100_050_000_000)  # spaces are ignored
        self.assertEqual(self.parse_amount("1%E2%80%89000"), 100_000_000_000)  # so is a thin space

    def test_an_amount_is_digits_only_the_first_deliberate_tightening(self):
        # upstream hands the digit string to QString::toLongLong, which accepts a sign
        for text in ("+1", "-1", "1,5", "1_000", "1e3", "1.2.3", "abc", "1.123456789", "%3B1"):
            with self.assertRaises(uri.UriError, msg=text):
                self.parse_amount(text)

    def test_no_more_than_the_money_supply(self):
        self.assertEqual(self.parse_amount("2400000000"), MAX)
        with self.assertRaises(uri.UriError) as caught:
            self.parse_amount("2400000000.00000001")
        self.assertIn("exceeds the maximum money supply", str(caught.exception))
        with self.assertRaises(uri.UriError):  # 19 digits: past the 63-bit guard
            self.parse_amount("1000000000000000000")

    def test_an_empty_amount_is_no_amount(self):
        self.assertIsNone(self.parse_amount(""))
        self.assertEqual(uri.parse_uri("maza:%s?amount" % ADDRESS)["amount_sats"], None)

    def test_the_helper_follows_the_same_rules(self):
        self.assertEqual(uri.uri_amount_to_sats(".5"), 50_000_000)
        self.assertEqual(uri.uri_amount_to_sats("1 000"), 100_000_000_000)
        # the digit string may be 18 characters once the fraction is padded to 8: ten before the point
        self.assertEqual(uri.uri_amount_to_sats("9999999999.99999999"), 10**18 - 1)
        self.assertEqual(uri.uri_amount_to_sats("1000000000"), 10**17)
        self.assertIsNone(uri.uri_amount_to_sats("1" * 11))
        self.assertIsNone(uri.uri_amount_to_sats("+1"))
        self.assertIsNone(uri.uri_amount_to_sats(""), "the desktop wallet's parser refuses an empty amount")


class ParameterTests(unittest.TestCase):
    def parse_query(self, query):
        return uri.parse_uri("maza:%s?%s" % (ADDRESS, query))

    def test_parameters_are_percent_decoded_and_a_plus_stays_a_plus(self):
        parsed = self.parse_query("label=Coffee%20%26%20tea&message=a+b&amount=1")
        self.assertEqual((parsed["label"], parsed["message"], parsed["amount_sats"]), ("Coffee & tea", "a+b", 100_000_000))
        self.assertEqual(self.parse_query("label=100%25")["label"], "100%")

    def test_a_broken_escape_or_invalid_utf8_rejects_the_whole_uri(self):
        for query in ("label=%zz", "label=a%2", "label=%ff", "label=%c3%28", "%zz=1"):
            with self.assertRaises(uri.UriError, msg=query) as caught:
                self.parse_query(query)
            self.assertIn("malformed percent-encoding", str(caught.exception), query)

    def test_a_later_duplicate_overwrites_an_earlier_one(self):
        first = self.parse_query("label=a&label=b&message=m&message=n")
        self.assertEqual((first["label"], first["message"]), ("b", "n"))

    def test_an_unknown_plain_parameter_is_ignored_and_reported(self):
        parsed = self.parse_query("foo=bar&amount=2&baz=1")
        self.assertEqual(parsed["ignored_keys"], ["foo", "baz"])
        self.assertEqual(parsed["amount_sats"], 200_000_000)

    def test_an_unknown_required_parameter_rejects_the_whole_uri(self):
        with self.assertRaises(uri.UriError) as caught:
            self.parse_query("req-foo=1")
        self.assertIn("required parameter 'req-foo' is not supported", str(caught.exception))
        parsed = self.parse_query("req-label=x&req-amount=3&req-message=y")
        self.assertEqual((parsed["label"], parsed["amount_sats"], parsed["message"]), ("x", 300_000_000, "y"))

    def test_the_key_is_percent_decoded_too_and_empty_items_are_skipped(self):
        parsed = self.parse_query("&&%61mount=4&&label=a&")
        self.assertEqual((parsed["amount_sats"], parsed["label"]), (400_000_000, "a"))
        self.assertEqual(self.parse_query("label")["label"], "")


class StrictPercentDecodeTests(unittest.TestCase):
    def test_it_decodes_exactly_or_refuses(self):
        self.assertEqual(uri.strict_percent_decode("%41%42"), "AB")
        self.assertEqual(uri.strict_percent_decode("a+b%20c"), "a+b c")
        self.assertEqual(uri.strict_percent_decode("%e2%82%ac"), "€")
        for raw in ("%4", "%", "%zz", "%ff", "abc%", "%2G"):
            self.assertIsNone(uri.strict_percent_decode(raw), raw)


if __name__ == "__main__":
    unittest.main()
