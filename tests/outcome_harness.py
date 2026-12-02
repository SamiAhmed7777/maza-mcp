"""How a test reads what the code under test did.

A test that calls the code directly, or wraps a call in ``assertRaises`` for one exception, reports
what the code did instead as an ERROR: the exception the code raised escapes the test body. An error
says the test compared nothing, so under mutation testing such a death says less than a red assertion
does. These two hand back what the test asked for and, when the code does something else, fail the
test by assertion, naming what came instead."""

import unittest


def value_of(action, what="the call"):
    """What ``action()`` returns. An exception that escapes it fails the test by assertion, naming the
    exception and ``what`` was asked for."""
    try:
        return action()
    except unittest.SkipTest:
        raise
    except Exception as exc:
        raise AssertionError("%s raised %s instead of answering: %s" % (what, type(exc).__name__, exc)) from exc


def refusal_of(action, expected):
    """The ``expected`` exception ``action()`` raises. Another exception fails the test by assertion
    (``assertRaises`` lets it escape), and so does none."""
    try:
        action()
    except unittest.SkipTest:
        raise
    except expected as exc:
        return exc
    except Exception as exc:
        raise AssertionError("a %s was raised where %s was expected: %s" % (
            type(exc).__name__, getattr(expected, "__name__", expected), exc)) from exc
    raise AssertionError("nothing was raised where %s was expected" % getattr(expected, "__name__", expected))
