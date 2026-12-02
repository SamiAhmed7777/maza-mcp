"""The argument validator: what it accepts, what it refuses, and that every shipped tool schema
stays inside what it reads.

Expected answers are written from the rule each keyword names and from the message formats
schema.py declares; nothing is read back from the module under test.
"""

import unittest

from maza_mcp import registry
from maza_mcp import schema as validator
import maza_mcp.tools  # noqa: F401  (importing the tools registers every tool schema)

TYPES = ("string", "integer", "number", "boolean", "object", "array", "null")
# the keywords schema.py's docstring lists: the ones it reads, and the three it ignores as documentation
READ_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum", "minLength",
                 "maxLength", "minimum", "maximum", "exclusiveMinimum", "pattern", "minItems", "maxItems",
                 "description", "title", "default"}
EXAMPLES = {"string": "ab", "integer": 7, "number": 1.5, "boolean": True, "object": {}, "array": [], "null": None}
OBJECT = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"], "additionalProperties": False}


def keywords(node, under_properties=False):
    """Every keyword of a schema. The names under ``properties`` are argument names, not keywords."""
    found = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if not under_properties:
                found.add(key)
            found |= keywords(value, under_properties=(key == "properties"))
    elif isinstance(node, list):
        for item in node:
            found |= keywords(item)
    return found


def types(node):
    """Every type name a schema declares, including the members of a type list.

    A name that is not a string is kept as its repr, so an audit sees it instead of losing it.
    """
    found = set()
    if isinstance(node, dict):
        declared = node.get("type")
        if isinstance(declared, str):
            found.add(declared)
        elif isinstance(declared, list):
            for name in declared:
                found.add(name if isinstance(name, str) else repr(name))
        for value in node.values():
            found |= types(value)
    elif isinstance(node, list):
        for item in node:
            found |= types(item)
    return found


class AuditHelperTests(unittest.TestCase):
    def test_the_audit_helper_reads_the_members_of_a_type_list(self):
        self.assertEqual(types({"type": ["string", "strig"]}), {"string", "strig"})
        self.assertEqual(types({"type": ["string", "integer", "null"]}), {"string", "integer", "null"})
        self.assertEqual(types({"type": "integer"}), {"integer"})


class TypeTests(unittest.TestCase):
    def test_each_type_accepts_its_own_values_and_refuses_the_others(self):
        self.assertEqual(tuple(EXAMPLES), TYPES)
        for name, value in EXAMPLES.items():
            self.assertEqual(validator.validate(value, {"type": name}), (value, []))
            for other, other_value in EXAMPLES.items():
                if other != name and not (name == "number" and other == "integer"):
                    self.assertEqual(len(validator.validate(other_value, {"type": name})[1]), 1, (name, other))

    def test_a_boolean_is_neither_an_integer_nor_a_number(self):
        self.assertEqual(validator.validate(True, {"type": "integer"}), (True, ["arguments must be an integer (got True)"]))
        self.assertEqual(validator.validate(False, {"type": "number", "minimum": 5})[1], ["arguments must be a number (got False)"])

    def test_an_integral_float_is_read_as_an_integer_and_no_other_number_is(self):
        self.assertEqual(validator.validate(10.0, {"type": "integer"}), (10, []))
        self.assertIs(type(validator.validate(10.0, {"type": "integer"})[0]), int)
        self.assertEqual(validator.validate(10.5, {"type": "integer"})[1], ["arguments must be an integer (got 10.5)"])
        self.assertEqual(validator.validate("10", {"type": "integer"})[1], ["arguments must be an integer (got '10')"])

    def test_a_list_of_types_accepts_any_of_them_and_names_them_all(self):
        either = {"type": ["integer", "null"]}
        self.assertEqual(validator.validate(None, either), (None, []))
        self.assertEqual(validator.validate(3, either), (3, []))
        self.assertEqual(validator.validate("x", either)[1], ["arguments must be one of: integer/null (got 'x')"])

    def test_a_whole_float_is_read_as_an_integer_inside_a_type_list_too(self):
        # ``integer`` being one accepted member is enough: the handler must get an int.
        for declared in (["integer", "null"], ["null", "integer"], ["integer", "number"]):
            normalized, errors = validator.validate(10.0, {"type": declared})
            self.assertEqual(errors, [], declared)
            self.assertIs(type(normalized), int, declared)
            self.assertEqual(normalized, 10, declared)
        self.assertEqual(validator.validate(10.5, {"type": ["integer", "null"]})[1],
                         ["arguments must be one of: integer/null (got 10.5)"])
        nested, errors = validator.validate({"a": 10.0}, {"type": "object", "properties": {"a": {"type": ["integer", "null"]}}})
        self.assertEqual(errors, [])
        self.assertIs(type(nested["a"]), int)

    def test_a_type_the_validator_does_not_know_is_an_error_not_a_pass(self):
        with self.assertRaises(ValueError):
            validator.validate(1, {"type": "strig"})

    def test_a_type_list_is_checked_member_by_member_so_an_unknown_one_always_fails(self):
        # Not whichever member happens to match first, and not whichever value is passed.
        for declared in (["string", "strig"], ["strig", "string"]):
            for value in ("x", 5, None):
                with self.assertRaises(ValueError, msg=(declared, value)):
                    validator.validate(value, {"type": declared})


class NumberFinitenessTests(unittest.TestCase):
    def test_nan_and_both_infinities_are_refused_before_a_handler(self):
        for bad, shown in ((float("nan"), "nan"), (float("inf"), "inf"), (float("-inf"), "-inf")):
            for declared in ({"type": "number"}, {"type": ["number", "null"]},
                             {"type": "number", "minimum": 0}, {"type": "number", "maximum": 10}):
                normalized, errors = validator.validate(bad, declared)
                self.assertEqual(errors, ["arguments must be a finite number (got %s)" % shown], declared)
                self.assertEqual(repr(normalized), shown, declared)

    def test_a_finite_number_is_still_accepted(self):
        self.assertEqual(validator.validate(1.5, {"type": "number", "minimum": 1}), (1.5, []))
        self.assertEqual(validator.validate(float(10 ** 300), {"type": "number"}), (float(10 ** 300), []))


class RuleTests(unittest.TestCase):
    def test_the_bounds_apply_to_text_lists_and_numbers(self):
        text = {"type": "string", "minLength": 2, "maxLength": 3}
        self.assertEqual(validator.validate("ab", text), ("ab", []))
        self.assertEqual(validator.validate("a", text)[1], ["arguments must be at least 2 characters (got 1)"])
        self.assertEqual(validator.validate("abcd", text)[1], ["arguments must be at most 3 characters (got 4)"])
        self.assertEqual(validator.validate([], {"type": "array", "minItems": 2})[1], ["arguments must have at least 2 items (got 0)"])
        self.assertEqual(validator.validate([1, 2], {"type": "array", "maxItems": 1})[1], ["arguments must have at most 1 item (got 2)"])
        self.assertEqual(validator.validate(0, {"type": "number", "minimum": 1})[1], ["arguments must be >= 1 (got 0)"])
        self.assertEqual(validator.validate(1, {"type": "number", "exclusiveMinimum": 1})[1], ["arguments must be > 1 (got 1)"])
        self.assertEqual(validator.validate(2, {"type": "number", "maximum": 1})[1], ["arguments must be <= 1 (got 2)"])
        self.assertEqual(validator.validate("eur", {"type": "string", "enum": ["usd", "maza"]})[1],
                         ["arguments must be one of ['usd', 'maza'] (got 'eur')"])

    def test_a_list_bound_is_worded_for_one_item_and_for_several(self):
        self.assertEqual(validator.validate([], {"type": "array", "minItems": 1})[1], ["arguments must have at least 1 item (got 0)"])
        self.assertEqual(validator.validate([1], {"type": "array", "maxItems": 0})[1], ["arguments must have at most 0 items (got 1)"])

    def test_an_object_names_its_unknown_arguments_and_its_missing_ones(self):
        self.assertEqual(validator.validate({"zzz": 1}, OBJECT)[1],
                         ["arguments.zzz is not a known argument (allowed: a)", "arguments.a is required"])
        self.assertEqual(validator.validate({"a": 1, "zzz": 2}, OBJECT), ({"a": 1, "zzz": 2}, ["arguments.zzz is not a known argument (allowed: a)"]))
        open_object = {"type": "object", "properties": {"a": {"type": "integer"}}}
        self.assertEqual(validator.validate({"a": 1, "zzz": 2}, open_object), ({"a": 1, "zzz": 2}, []))

    def test_errors_are_collected_and_the_value_is_still_returned(self):
        value = {"a": "x", "b": "y"}
        schema = {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "boolean"}}}
        self.assertEqual(validator.validate(value, schema), (value, ["arguments.a must be an integer (got 'x')",
                                                                   "arguments.b must be a boolean (got 'y')"]))
        self.assertEqual(validator.validate([1, "x"], {"type": "array", "items": {"type": "integer"}})[1],
                         ["arguments[1] must be an integer (got 'x')"])

    def test_a_nested_value_is_named_by_its_path(self):
        schema = {"type": "object", "properties": {"a": {"type": "object", "properties": {"b": {"type": "integer"}}}}}
        self.assertEqual(validator.validate({"a": {"b": "x"}}, schema)[1], ["arguments.a.b must be an integer (got 'x')"])


class EnumEqualityTests(unittest.TestCase):
    """JSON Schema's ``enum``: equal to a member, numbers by mathematical value, a boolean is not a number."""

    def test_numbers_match_by_mathematical_value(self):
        self.assertEqual(validator.validate(1.0, {"type": "number", "enum": [1, 2]}), (1.0, []))
        self.assertEqual(validator.validate(2, {"type": "integer", "enum": [1.0, 2.0]}), (2, []))

    def test_a_boolean_never_equals_a_number(self):
        self.assertEqual(validator.validate(True, {"enum": [1]})[1], ["arguments must be one of [1] (got True)"])
        self.assertEqual(validator.validate(1, {"enum": [True]})[1], ["arguments must be one of [True] (got 1)"])
        self.assertEqual(validator.validate(False, {"enum": [0]})[1], ["arguments must be one of [0] (got False)"])
        self.assertEqual(validator.validate(True, {"enum": [True]}), (True, []))
        self.assertEqual(validator.validate(False, {"enum": [False]}), (False, []))

    def test_arrays_and_objects_compare_by_content(self):
        self.assertEqual(validator.validate([1, 2], {"enum": [[1, 2]]}), ([1, 2], []))
        self.assertEqual(validator.validate({"a": 1}, {"enum": [{"a": 1}]}), ({"a": 1}, []))
        self.assertEqual(validator.validate([True, 2], {"enum": [[1, 2]]})[1],
                         ["arguments must be one of [[1, 2]] (got a nested array)"])
        self.assertEqual(validator.validate({"a": 1}, {"enum": [{"a": 2}]})[1],
                         ["arguments must be one of [{'a': 2}] (got a nested object)"])
        self.assertEqual(validator.validate([1], {"enum": [[1, 2]]})[1],
                         ["arguments must be one of [[1, 2]] (got a nested array)"])

    def test_null_and_text_match_their_own_kind_only(self):
        self.assertEqual(validator.validate(None, {"enum": [None]}), (None, []))
        self.assertEqual(validator.validate("usd", {"enum": ["usd"]}), ("usd", []))
        self.assertEqual(validator.validate(None, {"enum": ["usd"]})[1], ["arguments must be one of ['usd'] (got null)"])
        self.assertEqual(validator.validate("1", {"enum": [1]})[1], ["arguments must be one of [1] (got '1')"])


class ShippedSchemasTests(unittest.TestCase):
    def test_every_shipped_tool_schema_uses_only_what_the_validator_reads(self):
        self.assertEqual(len(registry.SPECS), 25)
        for name, spec in registry.SPECS.items():
            self.assertFalse(keywords(spec.schema) - READ_KEYWORDS, name)
            self.assertFalse(types(spec.schema) - set(TYPES), name)

    def test_every_tool_refuses_arguments_it_does_not_declare(self):
        for name, spec in registry.SPECS.items():
            self.assertEqual((spec.schema.get("type"), spec.schema.get("additionalProperties")), ("object", False), name)


if __name__ == "__main__":
    unittest.main()
