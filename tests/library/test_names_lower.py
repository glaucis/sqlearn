"""The naming rule's lowercase, Python 3.12's `str.lower()`, through a private hook.

Under Bazel it runs on 3.12 alone (tests/library/BUILD.bazel): the engine's
table is Unicode 15.0.0, 3.12's, and 3.13 and 3.14 carry later versions,
whose lowercase may differ. Run by hand under those, it skips.
"""

import sys
import unicodedata

import _duckdb
import pytest

from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

UNICODE_15 = unicodedata.unidata_version == "15.0.0"


@pytest.mark.skipif(not UNICODE_15, reason="the table is Unicode 15.0.0, Python 3.12's")
def test_lower_is_python_lower():
    """Every code point but the surrogates lowers as Python 3.12's `str.lower()`."""
    wrong = [
        hex(c)
        for c in range(sys.maxunicode + 1)
        if not 0xD800 <= c <= 0xDFFF and engine._lower(chr(c)) != chr(c).lower()
    ]
    assert wrong == []


# Capital alpha and sigma, Latin capital A and a modifier letter small h
# (case-ignorable and cased), dotted capital I, sharp s.
ALPHA, SIGMA, A, H, DOTTED_I, SHARP_S = (
    chr(c) for c in (0x391, 0x3A3, 0x41, 0x2B0, 0x130, 0xDF)
)


@pytest.mark.skipif(not UNICODE_15, reason="the table is Unicode 15.0.0, Python 3.12's")
@pytest.mark.parametrize(
    "text",
    [
        ALPHA + SIGMA,
        ALPHA + SIGMA + ALPHA,
        SIGMA,
        ALPHA + SIGMA + ".",
        ALPHA + "'" + SIGMA,
        SIGMA + SIGMA,
        ALPHA + "'" + SIGMA + "'",
        ALPHA + "'" + SIGMA + "'" + ALPHA,
        "_" + SIGMA,
        ALPHA + SIGMA + "_2",
        H + SIGMA,
        A + H + "'" + SIGMA,
        A + SIGMA + H,
        DOTTED_I + "STANBUL",
        SHARP_S,
    ],
)
def test_lower_is_python_lower_on_strings(text):
    """Capital sigma's final form, and the full mappings, follow Python's rule."""
    assert engine._lower(text) == text.lower()
