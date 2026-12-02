"""A small JSON-Schema validator for the subset tool schemas use.

Supported keywords: ``type`` (string or list of strings), ``properties``,
``required``, ``additionalProperties``, ``items``, ``enum``, ``minLength``,
``maxLength``, ``minimum``, ``maximum``, ``exclusiveMinimum``,
``pattern``, ``minItems``, ``maxItems``. ``description``, ``title`` and
``default`` are documentation and are ignored here. ``pattern`` has to match
the WHOLE string: the patterns in the tool definitions are anchored, and a value
that merely starts like a valid one is not a valid one (a Python ``$`` also
matches just before a final newline, so ``search`` was not enough).

It exists so the server has no third-party dependency and still rejects
malformed arguments BEFORE a handler (or a daemon) sees them. An
integral float (``10.0``) is accepted where an integer is required - LLM
clients sometimes emit it - and converted to ``int``, whether ``integer`` is the
declared type or one member of a type list. A float that is not finite (NaN,
Infinity, -Infinity) is refused: it cannot be an amount, a price or a count, and
JSON cannot carry it honestly. Every member of a type list is checked, so an
unknown name fails the same way whatever the value is. ``enum`` compares the way
JSON Schema compares: equal to a member, numbers by mathematical value (``1``
equals ``1.0``), a boolean never equal to a number, arrays and objects by
content.
"""

import math
import re
from typing import Any, Dict, List

TYPES = ("string", "integer", "number", "boolean", "object", "array", "null")


def _is_type(value, name):
    if name == "string":
        return isinstance(value, str)
    if name == "integer":
        if isinstance(value, bool):
            return False
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "null":
        return value is None
    raise ValueError("unknown schema type %r" % name)


def _accepts(declared, name):
    """Whether the declared type, or one member of a declared type list, is ``name``."""
    if isinstance(declared, list):
        return name in declared
    return declared == name


def _equals(one, other):
    """JSON Schema equality: same kind of value, numbers by mathematical value.

    A boolean is never a number here, though Python's ``==`` says ``True == 1``.
    Arrays compare element by element and objects by the same keys and values.
    """
    if isinstance(one, bool) or isinstance(other, bool):
        return isinstance(one, bool) and isinstance(other, bool) and one == other
    if isinstance(one, (int, float)) and isinstance(other, (int, float)):
        return one == other
    if isinstance(one, str) or isinstance(other, str):
        return isinstance(one, str) and isinstance(other, str) and one == other
    if one is None or other is None:
        return one is None and other is None
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(_equals(a, b) for a, b in zip(one, other))
    if isinstance(one, dict) and isinstance(other, dict):
        return set(one) == set(other) and all(_equals(one[key], other[key]) for key in one)
    return False


def validate(instance, schema, path="arguments"):
    """-> (normalized_instance, errors). ``normalized`` has integral floats
    turned into ints where the schema accepts ``integer``, alone or as one
    member of a type list; ``errors`` is a list of short human-readable
    messages (empty when valid)."""
    errors: List[str] = []
    normalized = _validate(instance, schema or {}, path, errors)
    return normalized, errors


def _validate(value, schema, path, errors):
    declared = schema.get("type")
    if isinstance(declared, list):
        # every member is read, so an unknown one raises whatever the value is
        matches = [_is_type(value, name) for name in declared]
        if not any(matches):
            errors.append("%s must be one of: %s (got %s)" % (path, "/".join(declared), _shown(value)))
            return value
    elif declared is not None:
        if not _is_type(value, declared):
            errors.append("%s must be a%s %s (got %s)" % (path, "n" if declared[0] in "aeiou" else "", declared, _shown(value)))
            return value
    if isinstance(value, float) and not math.isfinite(value):
        errors.append("%s must be a finite number (got %s)" % (path, _shown(value)))
        return value
    if "enum" in schema and not any(_equals(value, member) for member in schema["enum"]):
        errors.append("%s must be one of %s (got %s)" % (path, schema["enum"], _shown(value)))
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append("%s must be at least %d characters (got %d)" % (path, schema["minLength"], len(value)))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append("%s must be at most %d characters (got %d)" % (path, schema["maxLength"], len(value)))
        pattern = schema.get("pattern")
        if pattern and not re.fullmatch(pattern, value):
            errors.append("%s does not match the required pattern" % path)
    if isinstance(value, float) and value.is_integer() and _accepts(declared, "integer"):
        value = int(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s must be >= %s (got %s)" % (path, schema["minimum"], _shown(value)))
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append("%s must be > %s (got %s)" % (path, schema["exclusiveMinimum"], _shown(value)))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s must be <= %s (got %s)" % (path, schema["maximum"], _shown(value)))
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        out: Dict[str, Any] = {}
        for name, item in value.items():
            if name in properties:
                out[name] = _validate(item, properties[name], "%s.%s" % (path, name), errors)
            else:
                extra = schema.get("additionalProperties", True)
                if extra is False:
                    errors.append("%s is not a known argument (allowed: %s)" % ("%s.%s" % (path, name), ", ".join(sorted(properties))))
                out[name] = item
        for name in schema.get("required") or []:
            if name not in value:
                errors.append("%s.%s is required" % (path, name))
        return out
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            value = [_validate(item, items, "%s[%d]" % (path, index), errors) for index, item in enumerate(value)]
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append("%s must have at least %s (got %d)" % (path, _count(schema["minItems"], "item"), len(value)))
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append("%s must have at most %s (got %d)" % (path, _count(schema["maxItems"], "item"), len(value)))
        return value
    return value


def _count(number, word):
    return "%d %s" % (number, word if number == 1 else word + "s")


def _shown(value):
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):
        return "a nested %s" % ("object" if isinstance(value, dict) else "array")
    if isinstance(value, str):
        return repr(value[:40])
    return repr(value)


__all__ = ["validate", "TYPES"]
