"""Write mpmath's exact values of the 32 distribution functions on their grid.

The references of ``validate_dist`` (spec §4.4 of
``docs/specs/native-engine-phase-3b.md``, as amended): each function of
``sqlearn_<d>_<k>``, d one of ``norm`` (x, mean, sd), ``t`` (x, df),
``chi2`` (x, df) and ``f`` (x, dfn, dfd), k one of ``pdf``, ``logpdf``,
``cdf``, ``logcdf``, ``sf``, ``logsf``, ``ppf`` (p) and ``isf`` (p), at
every point of `grid`, its exact value at exactly the doubles given,
rounded to the point's precision: the nearest double, or for the float
points the nearest float (round half to even, subnormals and overflow to
infinity as IEEE 754 has them). Written into ``dist.references.json.gz``
beside this file (JSON, gzipped; one row a group, `lay_out`) by ``just
build local results`` (``python -m validation --write`` runs `write`
first), only for the groups the file does not hold at this grid version:
the file holds the grid's version, the digest of its points
(`grid_digest`) and of its values, which the gate checks against this
module before it measures anything. ``python -m
validation.sqlearn.dist.references --force`` computes every group again
(about 25 minutes on 7 of the Mac's cores).

The expressions, in mpmath, at a working precision of ``prec`` bits (the
z, w, y, u below formed in mpmath from the doubles given, never in doubles):

- the normal: z = (x - mean) / sd; the tail beyond |z| is erfc(|z|/√2) /
  2 (cdf for z < 0, sf above; past |z|/√2 = 1e50 erfc's asymptotic series,
  where mpmath's own fails), the other tail 1 minus it; logpdf = -z²/2 - log sd -
  log(2π)/2.
- t with n = df: the far tail at |x| is I_w(n/2, 1/2) / 2 with w = n / (n +
  x²) and 1 - w = x² / (n + x²); cdf is it for x < 0, sf for x > 0, and both
  1/2 at x = 0; logpdf = lnΓ((n+1)/2) - lnΓ(n/2) - log(nπ)/2 - (n+1)/2 ·
  log1p(x²/n).
- chi² with k = df: a = k/2, z = x/2; below the mean (z < a) cdf = P(a, z)
  = z^a e^(-z) ₁F₁(1; a+1; z) / Γ(a+1) (``hyp1f1``, formed in logs), at and
  above it sf = Q(a, z) = ``gammainc(a, z, inf, regularized=True)``; the
  other tail 1 minus it. mpmath's ``gammainc`` for P finds no convergence
  near the median of a large a, and for Q below the median it runs for
  minutes; logpdf = (a - 1) log x - z - a log 2 - lnΓ(a).
- F with d₁ = dfn, d₂ = dfd, a = d₁/2, b = d₂/2: w = d₁x / (d₁x + d₂), 1 - w
  = d₂ / (d₁x + d₂); cdf = I_w(a, b), sf = I_(1-w)(b, a); logpdf = ((a -
  1) log x + (a log(d₁/d₂) - ln B(a, b))) - (a + b) log1p(d₁x/d₂), in that
  order: at d₁ = 2 the first two terms are 0 exactly and the density's log
  near x = 0 is -(1 + b) log1p(2x/d₂) (the density's own formula left it
  to the rounding, and both precisions agreed on 0 for -2e-300; summed in
  another order, -2e-97 was lost beside the constant's 7.6).
- I_x(a, b), the regularised incomplete beta, is Lentz's continued fraction
  (Numerical Recipes' ``betacf``) times x^a (1-x)^b / (a B(a, b)), formed in
  logs, on the side where it converges fast (x < (a+1)/(a+b+2), else the
  other tail I_(1-x)(b, a)); the other tail is 1 minus it (its log
  log1p(-I)), where it is not small: out of its side the fraction
  converges slowly or to a wrong value. mpmath's ``betainc``
  (hypergeometric series) times out at d₁ = d₂ = 1e10.
- pdf = exp(logpdf); logcdf = log(cdf) where cdf ≤ 1/2, else log1p(-sf);
  logsf the same way round: a log near 0 is never the log of a tail rounded
  to 1.
- ppf(p) is the root x of logcdf(x) = log p for p ≤ 1/2, of logsf(x) =
  log1p(-p) above; isf(q) of logsf(x) = log q for q ≤ 1/2, of logcdf(x) =
  log1p(-q) above. Each by ``mp.findroot`` (Anderson's bracketing method)
  in u, where x = u for the normal, sinh u for t and e^u for chi² and F,
  in which a tail's log is about linear, from a bracket found by doubling
  steps from u = 0 (for chi², from Wilson and Hilferty's approximation);
  the median (p = 1/2) of the normal and of t is the mean (0 for t)
  exactly, and of F with dfn = dfd, 1.

Each value is computed at ``prec`` and at ``prec + 64`` bits, ``prec``
starting at 160 (for F's forward points, 160 plus log2 of the larger
degrees of freedom, `_extra_bits`) and doubled until both round to the same double and the
same float for every function of the point (`Bundle`): its rounding is then
certain to the bar's needs. A point whose exact value lies past the
largest double rounds to infinity, as the function must answer it.

The grid (`grid`): x from the support's edge (the smallest double) through
the bulk into both tails, down to probabilities of 1e-300 and their logs
past that; degrees of freedom from 1e-3 to 1e10, whole and not; Boost's own
switch points (t's x² = n, the normal's |z|/√2 = 0.5); the selectors' F at
(k - 1, n - k) with n up to 1e9; the points part 2's Task 1 found past the
bar, and the extremes' grid points where Boost 1.93.0 fails (degrees of
freedom of 1e300 and the largest double; their references are exact all
the same), but those of `BEYOND`, past this writer's reach. One exact tie
is a known limit of the method: where the exact value lies exactly halfway
between two doubles (logsf of chi² with 2 degrees of freedom at the
smallest double, -2^-1075), both precisions' errors fall on one side, and
the reference is the neighbour of the correctly rounded one, 1 ULP off.
Then float32 points of their own: x (or p) a float, the parameters
doubles, their exact value rounded to float. Development data
(ADR 0053): made here, never shipped.
"""

import gzip
import hashlib
import json
import math
import os
import struct
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GRID_VERSION = 1
"""Raised when the grid's rules change, not its points: a new version, a
new file. A change to a point or to how a value is computed needs no new
version: `grid_digest` holds the points and `method_digest`, so either makes
the file stale, refused by the gate until ``just build local results``
writes it again."""

REFERENCES = Path(__file__).with_name("dist.references.json.gz")
"""The committed file: JSON, gzipped (the repository takes no file over
1 MB, ``just check local files``; 1.6 MB as text, 0.5 MB gzipped)."""

FLOAT_HEADER = (
    Path(__file__).parents[3]
    / "engine"
    / "tests"
    / "dist"
    / "dist_tests"
    / "f32_references.hpp"
)
"""The float points again, as a C++ header for the dist group's float32
kernels' test (``engine/tests/dist/test_f32.cpp``): written beside the file
by `write`, from it (`float_header`); ``tests/engine/test_dist_references.py``
checks that it is the file's."""

FAMILIES: dict[str, tuple[str, ...]] = {
    "norm": ("mean", "sd"),
    "t": ("df",),
    "chi2": ("df",),
    "f": ("dfn", "dfd"),
}
"""Each family's parameters, in the SQL functions' order after x (or p)."""

FORWARD = ("pdf", "logpdf", "cdf", "logcdf", "sf", "logsf")
"""The kinds of x."""

INVERSE = ("ppf", "isf")
"""The kinds of p."""

KINDS = FORWARD + INVERSE

LEAST = 5e-324
"""The smallest double, the support's edge of chi² and F above 0."""

MOST = sys.float_info.max

PRECISIONS = ("double", "float")


@dataclass(frozen=True)
class Group:
    """One input of a family: x (or p) and the parameters, in one precision.

    A forward group gives the six kinds of x, an inverse group ppf and isf
    at p.
    """

    precision: str
    family: str
    inverse: bool
    first: float
    params: tuple[float, ...]

    def functions(self) -> tuple[str, ...]:
        """Return the SQL names of the group's functions."""
        kinds = INVERSE if self.inverse else FORWARD
        return tuple(f"sqlearn_{self.family}_{k}" for k in kinds)

    @property
    def args(self) -> tuple[float, ...]:
        """Return the arguments, in the SQL functions' order."""
        return (self.first, *self.params)


def as_float32(v: float) -> float:
    """Return the float nearest the double `v` (struct's rounding, IEEE's)."""
    try:
        return struct.unpack("<f", struct.pack("<f", v))[0]
    except OverflowError:
        return math.copysign(math.inf, v)


# The grids. Each a tuple of doubles, written out so the grid's points are
# Python's alone (no mpmath, no sqlearn): the gate rebuilds them to check the
# file's digest, on Windows too.

DFS = (
    *(1e-3, 0.01, 0.1, 0.3, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 7.5),
    *(10.0, 15.0, 30.0, 100.0, 333.3, 1e3, 1e4, 12345.6, 1e5, 1e6, 1e7),
    *(1e8, 1e9, 1e10),
)
"""t's and chi²'s degrees of freedom: 1e-3 to 1e10, whole and not."""

NORM_PARAMS = (
    (0.0, 1.0),
    (5.0, 2.0),
    (-3.5, 0.25),
    (1e5, 1e-3),
    (-1e10, 1e5),
    (0.0, 1e-300),
    (0.0, 1e300),
)
"""The normal's (mean, sd)."""

NORM_Z = (
    *(0.0, 1e-300, 1e-10, 1e-3, 0.1, 0.5, 0.6744897501960817, 0.7071, 0.7072),
    *(1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 5.6568, 6.0, 8.0, 10.0, 15.0, 20.0),
    *(26.0, 30.0, 37.0, 37.5, 38.5, 40.0, 50.0, 100.0, 1e3, 1e5, 1e10),
    *(1e100, 1e150, 1e154, 1e200, 1e300),
)
"""z = (x - mean) / sd, each on both sides: the bulk, erfc's switches
(|z|/√2 = 0.5 and 4), the double's tail ends (cdf 1e-300 near z = 37,
the smallest double past 38.5) and past."""

T_X = (
    *(1e-300, 1e-100, 1e-10, 1e-3, 0.1, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 7.0),
    *(10.0, 20.0, 30.0, 38.0, 40.0, 50.0, 100.0, 1e3, 1e5, 1e10, 1e20, 1e50),
    *(1e100, 1e150, 1e200, 1e300, MOST),
)
"""t's |x|, each on both sides, and 0."""

T_SWITCH = (0.99, 1.0, 1.01)
"""Multiples of √n: Boost's incomplete beta changes its argument at x² = n."""

CHI2_X = (
    *(LEAST, 1e-300, 1e-200, 1e-100, 1e-50, 1e-20, 1e-10, 1e-5, 1e-3, 0.01),
    *(0.1, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 20.0, 50.0, 100.0, 300.0, 700.0),
    *(1500.0, 1e4, 1e5, 1e6, 1e8, 1e10, 1e12, 1e15, 1e20, 1e100, 1e300),
)
"""chi²'s x on every df."""

CHI2_SPREAD = (-40, -20, -10, -5, -3, -2, -1, -0.5, 0, 0.5, 1, 2, 3, 5, 10, 20, 40)
"""chi²'s x = df (1 + s √(2/df)) above 0: s standard deviations from the
mean."""

CHI2_SCALE = (1e-3, 0.1, 0.5, 0.9, 1.1, 2.0, 10.0)
"""chi²'s x = df times each."""

F_DFS = (1e-3, 0.5, 1.0, 2.0, 5.5, 10.0, 30.0, 1e3, 1e5, 1e7, 1e10)
"""F's dfn and dfd, every pair."""

F_INVERSE_DFS = (1e-3, 1.0, 2.0, 5.5, 30.0, 1e3, 1e5, 1e10)
"""F's dfn and dfd for ppf and isf, every pair."""

SELECTOR_K = (2, 3, 5, 11, 51)
SELECTOR_N = (10, 30, 100, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9)
"""The selectors' F at (k - 1, n - k): k groups (or features), n rows."""

F_X = (
    *(LEAST, 1e-300, 1e-100, 1e-30, 1e-10, 1e-5, 1e-3, 0.01, 0.1, 0.3, 0.5),
    *(0.8, 0.9, 0.99, 1.0, 1.01, 1.1, 1.5, 2.0, 3.0, 4.0, 5.0, 10.0, 30.0),
    *(100.0, 1e3, 1e5, 1e10, 1e30, 1e100, 1e300),
)
"""F's x on every pair."""

PS = (
    *(LEAST, 1e-300, 1e-200, 1e-100, 1e-50, 1e-20, 1e-10, 1e-5, 1e-3, 0.01),
    *(0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.975, 0.99, 0.999),
    *(1 - 1e-5, 1 - 1e-10, 1 - 2**-40, 1 - 2**-53),
)
"""ppf's and isf's p: both tails, to 1e-300 and the smallest double, and
up to the largest double below 1."""

FLOAT_PS = (
    *(1e-45, 1e-40, 1e-30, 1e-20, 1e-10, 1e-5, 1e-3, 0.01, 0.05, 0.1, 0.25),
    *(0.5, 0.75, 0.9, 0.95, 0.99, 0.999, 1 - 2**-20, 1 - 2**-24),
)
"""The float points' p, each rounded to a float."""

FLOAT_EXTRA_X = (1e-45, 1e-40, 1e-38, 3e38, 3.4028234663852886e38)
"""x of the float points beyond those of the double grids: float's own
edges."""

FLOAT_DFS = (1e-3, 0.5, 1.0, 2.5, 10.0, 1e3, 1e6, 1e10)
FLOAT_F_DFS = (1e-3, 1.0, 5.5, 1e3, 1e10)

# Points named by part 2's Task 1 as past the bar ("Open list for Task 3").
TASK_1_POINTS: tuple[tuple[str, float, tuple[float, ...]], ...] = (
    ("f", 0.9011539625970385, (1e3, 1e3)),
    ("f", 0.007003914636513693, (1e9, 10.0)),
    ("chi2", 999926441.0465885, (1e9,)),
    ("chi2", 88.08364359156484, (1198.3150198079354,)),
    ("chi2", 20.33248226257436, (709.9803351004412,)),
    ("chi2", 9.665682347678546, (500.0,)),
    ("chi2", 313.4221517335596, (1963.1002604767464,)),
    ("chi2", 434.3659999524565, (2289.81839412269,)),
    ("chi2", 9998.122944082967, (1e4,)),
    ("chi2", 462.7097242725658, (2001.0,)),
    ("chi2", 588913.8392949575, (589671.5660585676,)),
    ("chi2", 26.70607864644633, (29.852720693429657,)),
    ("chi2", 18.19943466836602, (24.977278158014254,)),
    ("chi2", 28.756103565308038, (29.187367436715807,)),
    ("chi2", 0.0711166608310321, (0.27614682725998474,)),
)
"""(family, x, params): the six kinds of each, the point's logcdf the one
Task 1 measured."""

# The extremes' grid points where Boost 1.93.0 failed (engine/tests/dist's
# former known limits of test_f.cpp and test_chi2.cpp, now answered by
# sqlearn's own code), each a forward or inverse group.
_F_LIMIT_DFDS = (1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, MOST)
BEYOND: frozenset[tuple[str, bool, float, tuple[float, ...]]] = frozenset(
    {
        ("f", False, LEAST, (1e300, 1e-300)),
        ("f", False, LEAST, (MOST, 1e-300)),
        ("f", False, 1e-300, (1e300, 1e-300)),
        ("f", False, 1e-300, (MOST, 1e-300)),
        ("f", False, 1e-300, (MOST, 1e-10)),
        ("f", False, 1e-300, (MOST, 1e10)),
        ("chi2", False, MOST, (MOST,)),
        ("f", True, 1e-300, (1.0, 1e-300)),
        ("f", True, 1e-300, (1e10, 1e-300)),
        ("f", True, 1e-300, (1e-300, 1e10)),
        ("f", True, LEAST, (1e-300, 1e10)),
    }
)
"""(family, inverse, x or p, params) of Boost's known limits whose exact
values this writer cannot reach (its continued fraction runs past
`GROUP_SECONDS`, or a tail's complement is lost, with one df of 1e300 or
more and the other 1e-300, or chi² at the largest df and x), measured
2026-12-13; mpmath's ``betainc`` answers 1 for both tails there. Far outside
the spec's degrees of freedom (1e-3 to 1e10); kept off the grid, and so off
the open list; the C++ tests check that sqlearn answers them (test_f.cpp's
``former_limits``), never NaN."""

EXTREME_FORWARD: tuple[tuple[str, float, tuple[float, ...]], ...] = (
    ("f", 1.0, (1e10, 1e300)),
    ("f", 1.0, (1e10, MOST)),
    ("f", 1.0, (1e300, 1e10)),
    ("f", 1.0, (MOST, 1e10)),
    *(
        ("f", x, (dfn, dfd))
        for x in (LEAST, 1e-300)
        for dfn in (1e300, MOST)
        for dfd in _F_LIMIT_DFDS
    ),
    ("chi2", 1e10, (MOST,)),
    ("chi2", 1e300, (MOST,)),
    ("chi2", MOST, (MOST,)),
)
EXTREME_INVERSE: tuple[tuple[str, float, tuple[float, ...]], ...] = (
    ("f", 1e-300, (1.0, 1e-300)),
    ("f", 1e-300, (1e10, 1e-300)),
    ("f", LEAST, (1e10, 1e-300)),
    ("f", 1e-300, (1e-300, 1e10)),
    ("f", LEAST, (1e-300, 1e10)),
    ("chi2", LEAST, (1e10,)),
)


def _norm_groups() -> Iterator[tuple[str, float, tuple[float, ...]]]:
    for mean, sd in NORM_PARAMS:
        for z in NORM_Z:
            for side in (-1.0, 1.0):
                x = mean + side * z * sd
                if math.isfinite(x):
                    yield "norm", x, (mean, sd)


def _t_groups() -> Iterator[tuple[str, float, tuple[float, ...]]]:
    for df in DFS:
        xs = {0.0, *T_X, *(s * math.sqrt(df) for s in T_SWITCH)}
        for x in sorted(xs):
            for side in (-1.0, 1.0) if x else (1.0,):
                yield "t", side * x, (df,)


def _chi2_xs(df: float) -> set[float]:
    xs = set(CHI2_X)
    xs |= {df * (1 + s * math.sqrt(2 / df)) for s in CHI2_SPREAD}
    xs |= {df * s for s in CHI2_SCALE}
    return {x for x in xs if 0 < x < math.inf}


def _f_pairs(dfs: tuple[float, ...]) -> list[tuple[float, float]]:
    pairs = [(a, b) for a in dfs for b in dfs]
    pairs += [(k - 1.0, float(n - k)) for k in SELECTOR_K for n in SELECTOR_N if n > k]
    return sorted(set(pairs))


def _forward_double() -> Iterator[tuple[str, float, tuple[float, ...]]]:
    yield from _norm_groups()
    yield from _t_groups()
    for df in DFS:
        for x in sorted(_chi2_xs(df)):
            yield "chi2", x, (df,)
    for pair in _f_pairs(F_DFS):
        for x in F_X:
            yield "f", x, pair
    yield from TASK_1_POINTS
    yield from (e for e in EXTREME_FORWARD if (e[0], False, *e[1:]) not in BEYOND)


def _inverse_double() -> Iterator[tuple[str, float, tuple[float, ...]]]:
    for mean, sd in NORM_PARAMS:
        for p in PS:
            yield "norm", p, (mean, sd)
    for df in DFS:
        for p in PS:
            yield "t", p, (df,)
            yield "chi2", p, (df,)
    for pair in _f_pairs(F_INVERSE_DFS):
        for p in PS:
            yield "f", p, pair
    yield from (e for e in EXTREME_INVERSE if (e[0], True, *e[1:]) not in BEYOND)


def _forward_float() -> Iterator[tuple[str, float, tuple[float, ...]]]:
    for mean, sd in NORM_PARAMS[:3]:
        for z in NORM_Z:
            for side in (-1.0, 1.0):
                yield "norm", mean + side * z * sd, (mean, sd)
    for df in FLOAT_DFS:
        for x in (0.0, *T_X, *FLOAT_EXTRA_X):
            for side in (-1.0, 1.0):
                yield "t", side * x, (df,)
        for x in (*_chi2_xs(df), *FLOAT_EXTRA_X):
            yield "chi2", x, (df,)
    for pair in _f_pairs(FLOAT_F_DFS):
        if pair[0] in FLOAT_F_DFS:
            for x in (*F_X, *FLOAT_EXTRA_X):
                yield "f", x, pair


def _inverse_float() -> Iterator[tuple[str, float, tuple[float, ...]]]:
    for mean, sd in NORM_PARAMS[:3]:
        for p in FLOAT_PS:
            yield "norm", p, (mean, sd)
    for df in FLOAT_DFS:
        for p in FLOAT_PS:
            yield "t", p, (df,)
            yield "chi2", p, (df,)
    for pair in _f_pairs(FLOAT_F_DFS):
        if pair[0] in FLOAT_F_DFS:
            for p in FLOAT_PS:
                yield "f", p, pair


def _valid_float(family: str, x: float, inverse: bool) -> bool:
    if not math.isfinite(x):
        return False
    if inverse:
        return 0 < x < 1
    return x > 0 if family in ("chi2", "f") else True


def grid() -> list[Group]:
    """Return every group of the grid, each once, in a fixed order."""
    out: dict[Group, None] = {}
    for inverse, groups in ((False, _forward_double()), (True, _inverse_double())):
        for family, first, params in groups:
            out[Group("double", family, inverse, first, params)] = None
    for inverse, groups in ((False, _forward_float()), (True, _inverse_float())):
        for family, first, params in groups:
            x = as_float32(first)
            if _valid_float(family, x, inverse):
                out[Group("float", family, inverse, x, params)] = None
    return list(out)


def _line(g: Group) -> str:
    kind = "inverse" if g.inverse else "forward"
    return " ".join([g.precision, g.family, kind, *(a.hex() for a in g.args)])


METHOD = (
    "rounded",
    "to_double",
    "to_float",
    "_log_ibeta_cf",
    "_log1mexp",
    "_ibeta_logs",
    "_tails",
    "_log_erfc",
    "_norm",
    "_t",
    "_chi2",
    "_f",
    "_forward_values",
    "_x_of",
    "_root",
    "_first_guess",
    "_inverse_values",
    "_extra_bits",
    "compute",
    "START_BITS",
    "MOST_BITS",
    "MAX_TERMS",
)
"""What computes a value: the functions whose source, and the constants
whose values, `method_digest` reads."""


def method_digest() -> str:
    """Return the digest of how the values are computed: the source of each
    function of `METHOD` (line ends as LF, as a Windows checkout may give
    CRLF) and the constants' values. An edit to an expression changes it, and
    with it `grid_digest`."""
    import inspect

    module = sys.modules[__name__]
    parts = []
    for name in METHOD:
        thing = getattr(module, name)
        text = inspect.getsource(thing) if callable(thing) else repr(thing)
        parts.append(f"{name}\n{text.replace(chr(13) + chr(10), chr(10))}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def grid_digest(groups: list[Group]) -> str:
    """Return the digest of the grid's points, its version and the method
    that computes its values (`method_digest`)."""
    text = f"{GRID_VERSION}\n{method_digest()}\n" + "\n".join(_line(g) for g in groups)
    return hashlib.sha256(text.encode()).hexdigest()


def values_digest(rows: list[Any]) -> str:
    """Return the digest of the file's values, as `write` lays them."""
    text = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


# ---- mpmath, imported where the values are computed: the gate needs none.


def _mp() -> Any:
    import mpmath

    return mpmath


def rounded(v: Any, bits: int, emin: int, emax: int) -> float:
    """Return the mpf `v` rounded to `bits` bits, half to even, subnormals
    below 2^emin, infinity past the largest finite value."""
    mp = _mp()
    if mp.isinf(v):
        return math.inf if v > 0 else -math.inf
    if v == 0:
        return 0.0
    _, e = mp.frexp(v)
    lead = int(e) - 1
    if lead > emax:
        return math.copysign(math.inf, float(mp.sign(v)))
    q = max(lead, emin) - (bits - 1)
    n = int(mp.nint(mp.ldexp(v, -q)))
    if abs(n) >= 2**bits and max(lead, emin) + 1 > emax:
        return math.copysign(math.inf, n)
    return math.ldexp(float(n), q) if abs(n) < 2**53 else float(mp.ldexp(n, q))


def to_double(v: Any) -> float:
    """Return the double nearest `v`."""
    return rounded(v, 53, -1022, 1023)


def to_float(v: Any) -> float:
    """Return the float nearest `v`, as a double (exactly)."""
    return rounded(v, 24, -126, 127)


MAX_TERMS = 2_000_000


def _log_ibeta_cf(a: Any, b: Any, x: Any, y: Any) -> Any:
    """Return log I_x(a, b) by Lentz's continued fraction; y = 1 - x.

    Converges fast where x < (a+1)/(a+b+2); raises ArithmeticError past
    MAX_TERMS terms.
    """
    mp = _mp()
    eps = mp.ldexp(1, -mp.mp.prec - 2)
    tiny = mp.ldexp(1, -8 * mp.mp.prec)
    log_front = (
        a * mp.log(x)
        + b * mp.log(y)
        - (mp.loggamma(a) + mp.loggamma(b) - mp.loggamma(a + b))
        - mp.log(a)
    )
    qab, qap, qam = a + b, a + 1, a - 1
    c = mp.mpf(1)
    d = 1 - qab * x / qap
    d = 1 / (tiny if abs(d) < tiny else d)
    h = d
    for m in range(1, MAX_TERMS):
        m2 = 2 * m
        for aa in (
            m * (b - m) * x / ((qam + m2) * (a + m2)),
            -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2)),
        ):
            d = 1 + aa * d
            d = 1 / (tiny if abs(d) < tiny else d)
            c = 1 + aa / c
            c = tiny if abs(c) < tiny else c
            h *= d * c
        if abs(d * c - 1) < eps:
            return log_front + mp.log(h)
    raise ArithmeticError("the continued fraction did not converge")


def _log1mexp(log_v: Any) -> Any:
    """Return log(1 - e^log_v)."""
    mp = _mp()
    return mp.log1p(-mp.exp(log_v))


def _ibeta_logs(a: Any, b: Any, x: Any, y: Any) -> tuple[Any, Any]:
    """Return (log I_x(a, b), log I_y(b, a)), y = 1 - x: both tails' logs."""
    mp = _mp()
    if x == 0:
        return mp.ninf, mp.mpf(0)
    if y == 0:
        return mp.mpf(0), mp.ninf
    lower_side = x < (a + 1) / (a + b + 2)
    first = (a, b, x, y) if lower_side else (b, a, y, x)
    log_first = _log_ibeta_cf(*first)
    log_second = _log1mexp(log_first)
    return (log_first, log_second) if lower_side else (log_second, log_first)


def _tails(log_cdf: Any, log_sf: Any) -> dict[str, Any]:
    """Return cdf, logcdf, sf and logsf from both tails' logs, each log the
    direct one where its tail is at most 1/2 and log1p of the other's
    complement above."""
    mp = _mp()
    cdf, sf = mp.exp(log_cdf), mp.exp(log_sf)
    return {
        "cdf": cdf,
        "logcdf": log_cdf if cdf <= 0.5 else mp.log1p(-sf),
        "sf": sf,
        "logsf": log_sf if sf <= 0.5 else mp.log1p(-cdf),
    }


def _log_erfc(t: Any) -> Any:
    """Return log erfc(t), t ≥ 0: mpmath's erfc, or past t = 1e50 (where
    mpmath's erfc overflows a float of its own) its asymptotic series,
    -t² - log(t√π) + log Σ (-1)ⁿ (2n-1)!! / (2t²)ⁿ, to the working
    precision."""
    mp = _mp()
    if t < mp.mpf(10) ** 50:
        return mp.log(mp.erfc(t))
    total, term, n = mp.mpf(1), mp.mpf(1), 1
    least = mp.ldexp(1, -mp.mp.prec - 8)
    while abs(term) > least:
        term *= -(2 * n - 1) / (2 * t * t)
        total += term
        n += 1
    return -t * t - mp.log(t) - mp.log(mp.pi) / 2 + mp.log(total)


def _norm(x: Any, mean: Any, sd: Any) -> dict[str, Any]:
    mp = _mp()
    z = (x - mean) / sd
    log_small = _log_erfc(abs(z) / mp.sqrt(2)) - mp.log(2)
    log_large = _log1mexp(log_small)
    out = _tails(log_small, log_large) if z < 0 else _tails(log_large, log_small)
    out["logpdf"] = -(z * z) / 2 - mp.log(sd) - mp.log(2 * mp.pi) / 2
    return out


def _t(x: Any, nu: Any) -> dict[str, Any]:
    mp = _mp()
    x2 = x * x
    if x == 0:
        half = mp.log(mp.mpf(0.5))
        out = _tails(half, half)
    else:
        log_far, _ = _ibeta_logs(nu / 2, mp.mpf(0.5), nu / (nu + x2), x2 / (nu + x2))
        log_far -= mp.log(2)
        log_near = _log1mexp(log_far)
        out = _tails(log_far, log_near) if x < 0 else _tails(log_near, log_far)
    out["logpdf"] = (
        mp.loggamma((nu + 1) / 2)
        - mp.loggamma(nu / 2)
        - mp.log(nu * mp.pi) / 2
        - (nu + 1) / 2 * mp.log1p(x2 / nu)
    )
    return out


def _chi2(x: Any, k: Any) -> dict[str, Any]:
    mp = _mp()
    a, z = k / 2, x / 2
    if z < a:
        log_lower = (
            a * mp.log(z)
            - z
            - mp.loggamma(a + 1)
            + mp.log(mp.hyp1f1(1, a + 1, z, maxterms=10**8))
        )
        out = _tails(log_lower, _log1mexp(log_lower))
    else:
        log_upper = mp.log(mp.gammainc(a, z, mp.inf, regularized=True))
        out = _tails(_log1mexp(log_upper), log_upper)
    out["logpdf"] = (a - 1) * mp.log(x) - z - a * mp.log(2) - mp.loggamma(a)
    return out


def _f(x: Any, d1: Any, d2: Any) -> dict[str, Any]:
    mp = _mp()
    s = d1 * x + d2
    log_cdf, log_sf = _ibeta_logs(d1 / 2, d2 / 2, d1 * x / s, d2 / s)
    out = _tails(log_cdf, log_sf)
    a, b = d1 / 2, d2 / 2
    constant = a * mp.log(d1 / d2) - (
        mp.loggamma(a) + mp.loggamma(b) - mp.loggamma(a + b)
    )
    out["logpdf"] = ((a - 1) * mp.log(x) + constant) - (a + b) * mp.log1p(
        d1 * x / d2
    )
    return out


FORWARDS: dict[str, Callable[..., dict[str, Any]]] = {
    "norm": _norm,
    "t": _t,
    "chi2": _chi2,
    "f": _f,
}


def _forward_values(g: Group) -> dict[str, Any]:
    mp = _mp()
    out = FORWARDS[g.family](*(mp.mpf(a) for a in g.args))
    out["pdf"] = mp.exp(out["logpdf"])
    return {f"sqlearn_{g.family}_{k}": out[k] for k in FORWARD}


def _x_of(family: str, u: Any) -> Any:
    mp = _mp()
    if family == "norm":
        return u
    if family == "t":
        return mp.sinh(u)
    return mp.exp(u)


def _root(g: Group, kind: str, start: Any) -> Any:
    """Return u of the root of g's kind at p, `start` a u to begin from."""
    mp = _mp()
    p = mp.mpf(g.first)
    params = [mp.mpf(a) for a in g.params]
    upper = kind == "isf"
    if p > 0.5:
        upper, p = not upper, 1 - p
    target = mp.log(p)
    log_kind = "logsf" if upper else "logcdf"
    rises = not upper

    def h(u: Any) -> Any:
        return FORWARDS[g.family](_x_of(g.family, u), *params)[log_kind] - target

    lo = hi = start
    f0 = h(start)
    if f0 == 0:
        return start
    # Below the root (h < 0 where the log rises) step up, else down.
    up = (f0 < 0) == rises
    step = (
        mp.mpf(1)
        if start == 0
        else max(abs(start) * mp.mpf(2) ** -20, mp.mpf(2) ** -40)
    )
    for _ in range(4000):
        other = (hi if up else lo) + (step if up else -step)
        fo = h(other)
        if (fo < 0) == (f0 < 0) and fo != 0:
            if up:
                lo = hi = other
            else:
                hi = lo = other
            step *= 2
            continue
        if up:
            hi = other
        else:
            lo = other
        break
    else:
        raise ArithmeticError("no bracket for the root")
    if lo == hi:
        raise ArithmeticError("no bracket for the root")
    return mp.findroot(h, (lo, hi), solver="anderson", verify=False, maxsteps=400)


def _first_guess(g: Group, kind: str) -> Any:
    """Return a u to begin the root's search from: for chi², log of
    Wilson and Hilferty's x = k (1 - 2/(9k) + z sqrt(2/(9k)))^3, z the
    normal's quantile (a near median of a large k is otherwise found in
    minutes); 0 for the others, and where the cube's base is not a number
    above 0 (z infinite where p or 1 - p rounds to 0 or 1)."""
    mp = _mp()
    if g.family != "chi2":
        return mp.mpf(0)
    k = mp.mpf(g.params[0])
    lower = mp.mpf(g.first) if kind == "ppf" else 1 - mp.mpf(g.first)
    z = mp.sqrt(2) * mp.erfinv(2 * lower - 1)
    base = 1 - 2 / (9 * k) + z * mp.sqrt(2 / (9 * k))
    if not mp.isfinite(base) or base <= 0:
        return mp.mpf(0)
    return mp.log(k) + 3 * mp.log(base)


def _inverse_values(
    g: Group, starts: dict[str, Any] | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return each inverse's x, and the u it was found at."""
    mp = _mp()
    xs, us = {}, {}
    for kind in INVERSE:
        name = f"sqlearn_{g.family}_{kind}"
        if g.first == 0.5 and g.family in ("norm", "t"):
            xs[name] = mp.mpf(g.params[0]) if g.family == "norm" else mp.mpf(0)
            us[name] = mp.mpf(0)
            continue
        if g.first == 0.5 and g.family == "f" and g.params[0] == g.params[1]:
            xs[name], us[name] = mp.mpf(1), mp.mpf(0)
            continue
        if g.family == "norm":
            # Solved in z; x = mean + sd z.
            z_group = Group(g.precision, "norm", True, g.first, (0.0, 1.0))
            u = _root(z_group, kind, starts[name] if starts else mp.mpf(0))
            xs[name] = mp.mpf(g.params[0]) + mp.mpf(g.params[1]) * u
        else:
            u = _root(g, kind, starts[name] if starts else _first_guess(g, kind))
            xs[name] = _x_of(g.family, u)
        us[name] = u
    return xs, us


@dataclass(frozen=True)
class Bundle:
    """A group's references: each function's double and float, and the bits
    they were certain at."""

    group: Group
    doubles: dict[str, float]
    floats: dict[str, float]
    bits: int


START_BITS = 160
MOST_BITS = 8192


def _extra_bits(g: Group) -> int:
    """Return the bits g starts with above `START_BITS`: for F's forward
    groups, log2 of the larger degrees of freedom. Its terms then cancel
    within the working precision, and 1 - w (or w) keeps its digits where it
    is about 1/df beside 1; below that both precisions can agree on a value
    the cancellation made (both tails 1/2 at x = 1 with dfd = 1e300 rounded
    to a lower tail of 0). Not the inverses': their roots lie where the
    fraction's own side keeps the digits, and more bits only move the
    bracket's search, which at (5e-324; 1e10, 1e-300) then strays where
    log1p(-I) of an I rounded past 1 is complex."""
    if g.family != "f" or g.inverse:
        return 0
    return max(0, math.ceil(math.log2(max(g.params))))


def compute(g: Group) -> Bundle:
    """Return g's references, at bits enough that two precisions agree."""
    mp = _mp()
    bits = START_BITS + _extra_bits(g)
    starts = None
    while bits <= MOST_BITS:
        seen = []
        for extra in (0, 64):
            with mp.workprec(bits + extra):
                if g.inverse:
                    values, starts = _inverse_values(g, starts)
                else:
                    values = _forward_values(g)
                seen.append(
                    (
                        {n: to_double(v) for n, v in values.items()},
                        {n: to_float(v) for n, v in values.items()},
                    )
                )
        if seen[0] == seen[1]:
            return Bundle(g, seen[1][0], seen[1][1], bits)
        bits *= 2
    raise ArithmeticError(f"{_line(g)}: no two precisions agree up to {MOST_BITS} bits")


GROUP_SECONDS = 120
"""The longest one group may take: past it the writer names the group
rather than hang (the slowest measured take about 5 s)."""


def _timed_out(*_: object) -> None:
    raise TimeoutError(f"over {GROUP_SECONDS} s")


def _compute_or_why(g: Group) -> Bundle | str:
    """Return g's references, or why there are none (a worker's own).

    The bound is SIGALRM's, which only Unix has: the writer runs on macOS
    and Linux, never on Windows (the gate, which only reads the file, runs
    everywhere).
    """
    import signal

    signal.signal(signal.SIGALRM, _timed_out)
    signal.alarm(GROUP_SECONDS)
    try:
        return compute(g)
    except (ArithmeticError, TimeoutError, TypeError, ValueError) as exc:
        return f"{_line(g)} {g.args}: {type(exc).__name__}: {exc}"
    finally:
        signal.alarm(0)


def _number(v: float) -> float | str:
    """Write a double for JSON: inf as a string, everything else as itself
    (Python's repr, which reads back to the same double)."""
    return v if math.isfinite(v) else ("inf" if v > 0 else "-inf")


Row = list[Any]
"""One group in the file: its precision, family, ``"forward"`` or
``"inverse"``, its arguments, and its functions' values in its own precision,
in `Group.functions`' order."""


def lay_out(bundles: list[Bundle]) -> list[Row]:
    """Return the file's rows, one a group, in the grid's order."""
    out: list[Row] = []
    for b in bundles:
        g = b.group
        values = b.doubles if g.precision == "double" else b.floats
        out.append(
            [
                g.precision,
                g.family,
                "inverse" if g.inverse else "forward",
                [_number(a) for a in g.args],
                [_number(values[name]) for name in g.functions()],
            ]
        )
    return out


def read(path: Path = REFERENCES) -> dict[str, Any]:
    """Return the committed file's contents."""
    return json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))


def points(
    data: dict[str, Any],
) -> dict[str, dict[str, list[tuple[tuple[float, ...], float]]]]:
    """Return the file's points by precision and function: each its
    arguments and its exact value rounded to that precision."""
    out: dict[str, dict[str, list[tuple[tuple[float, ...], float]]]] = {
        p: {} for p in PRECISIONS
    }
    for precision, family, kind, args, values in data["rows"]:
        kinds = INVERSE if kind == "inverse" else FORWARD
        at = tuple(float(a) for a in args)
        for k, v in zip(kinds, values, strict=True):
            out[precision].setdefault(f"sqlearn_{family}_{k}", []).append(
                (at, float(v))
            )
    return out


Known = dict[tuple[str, str, bool, tuple[float, ...]], list[float]]


def _known(path: Path) -> Known:
    """Return the file's values by group, when it is of this grid version
    and computed by this method (`method_digest`): a group the grid keeps
    keeps its values, and only new groups are computed. Empty otherwise: a
    changed method computes every group again."""
    if not path.is_file():
        return {}
    data = read(path)
    if (data.get("grid_version"), data.get("method_digest")) != (
        GRID_VERSION,
        method_digest(),
    ):
        return {}
    return {
        (precision, family, kind == "inverse", tuple(float(a) for a in args)): [
            float(v) for v in values
        ]
        for precision, family, kind, args, values in read(path)["rows"]
    }


def _kept(g: Group, known: Known) -> Bundle | None:
    """Return g's bundle from `known`, or None when it is not there."""
    values = known.get((g.precision, g.family, g.inverse, g.args))
    if values is None:
        return None
    by_name = dict(zip(g.functions(), values, strict=True))
    return Bundle(g, by_name, by_name, 0)


def _hex(v: float, suffix: str) -> str:
    """Return v as an exact C++ literal: hexadecimal, its mantissa's trailing
    zeros dropped, `suffix` after (``f`` for a float); an infinity by name."""
    if math.isinf(v):
        return ("-" if v < 0 else "") + ("f32_inf" if suffix else "f64_inf")
    text = v.hex()
    mantissa, exponent = text.split("p")
    mantissa = mantissa.rstrip("0")
    return f"{mantissa}p{exponent}{suffix}"


def float_header(data: dict[str, Any]) -> str:
    """Return the C++ header of the file's float points: per family, the
    forward points (x, the parameters, the six forward kinds' values) and
    the inverse ones (p, the parameters, ppf's and isf's), each value mpmath's
    exact one rounded to float, as the file holds it."""
    by: dict[tuple[str, str], list[str]] = {}
    for precision, family, kind, args, values in data["rows"]:
        if precision != "float":
            continue
        first, *params = (float(a) for a in args)
        params += [0.0] * (2 - len(params))
        line = (
            f"    {{{_hex(first, 'f')}, {_hex(params[0], '')}, {_hex(params[1], '')}, "
            f"{{{', '.join(_hex(float(v), 'f') for v in values)}}}}},"
        )
        by.setdefault((family, kind), []).append(line)
    out = [
        "/// @file",
        "/// mpmath's float32 references of the 32 distribution functions: the float",
        "/// points of validation/sqlearn/dist/dist.references.json.gz, each value the",
        "/// exact one rounded to float (references.py's docstring holds how), for the",
        "/// float32 kernels' test (test_f32.cpp). Written by references.py's `write`",
        "/// (`just build local results`) from that file, never by hand;",
        "/// tests/engine/test_dist_references.py checks that it is the file's.",
        "#pragma once",
        "",
        "#include <array>",
        "#include <cstddef>",
        "#include <limits>",
        "",
        "namespace sq::dist::testing {",
        "",
        "/// Infinity, a float and a double.",
        "inline constexpr float f32_inf = std::numeric_limits<float>::infinity();",
        "inline constexpr double f64_inf = std::numeric_limits<double>::infinity();",
        "",
        "/// A float point of a family and its exact values, rounded to float.",
        "/// @tparam Count How many kinds it gives: 6 forward, or 2 (ppf, isf).",
        "template <std::size_t Count> struct F32Point {",
        "    float first;                     ///< x, or p for ppf and isf.",
        "    double parameter;                ///< mean, df or dfn.",
        "    double second;                   ///< sd or dfd; 0 for t and chi².",
        "    std::array<float, Count> values; ///< In Kind's order.",
        "};",
        "",
        "// clang-format off",
    ]
    for family in FAMILIES:
        for kind, count in (("forward", len(FORWARD)), ("inverse", len(INVERSE))):
            lines = by.get((family, kind), [])
            out += [
                "",
                f"/// {family}'s {kind} float points.",
                f"inline constexpr std::array<F32Point<{count}>, {len(lines)}> "
                f"{family}_f32_{kind} = {{{{",
                *lines,
                "}};",
            ]
    out += ["// clang-format on", "", "} // namespace sq::dist::testing", ""]
    return "\n".join(out)


def write_float_header(data: dict[str, Any], path: Path = FLOAT_HEADER) -> None:
    """Write `float_header` of `data` to `path`, unless it holds it already."""
    text = float_header(data)
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8", newline="\n")


def up_to_date(path: Path = REFERENCES) -> bool:
    """Tell whether the file holds this grid at this version."""
    if not path.is_file():
        return False
    data = read(path)
    return data.get("grid_version") == GRID_VERSION and data.get(
        "grid_digest"
    ) == grid_digest(grid())


PARENT_POLL_SECONDS = 0.5
"""How often a worker asks whether the writer that started it still lives."""


def _watch_parent(parent: int) -> None:
    """Start a worker's watch on `parent`, the writer (the pool's initializer).

    A writer killed outright (SIGKILL, a closed terminal) cleans nothing up:
    its workers, orphaned, would compute every queued group to the end. A
    daemon thread ends the worker as soon as its parent is no longer
    `parent` (the orphan is adopted by another process).
    """
    import threading
    import time

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(PARENT_POLL_SECONDS)
        os._exit(1)

    threading.Thread(target=watch, name="watch-parent", daemon=True).start()


def _compute_all(todo: list[Group], total: int) -> list[Bundle | str]:
    """Compute `todo` on every core but one, ending the workers whatever happens.

    Ctrl-C, or any exception, terminates the workers and joins them before
    it goes on up, so no queued group runs after the writer stops; a writer
    killed outright leaves its workers to `_watch_parent`.
    """
    import multiprocessing

    workers = max(1, (os.cpu_count() or 2) - 1)
    got: list[Bundle | str] = []
    # Spawned, on every platform: a worker is then the writer's own child,
    # which `_watch_parent` relies on. Python 3.14's default on Linux,
    # forkserver, makes the forkserver every worker's parent, and each
    # worker would end itself at once.
    pool = multiprocessing.get_context("spawn").Pool(
        workers, initializer=_watch_parent, initargs=(os.getpid(),)
    )
    try:
        for i, one in enumerate(pool.imap(_compute_or_why, todo, chunksize=4)):
            got.append(one)
            if (i + 1) % 2000 == 0:
                print(f"{i + 1} of {total} groups", flush=True)  # noqa: T201
        pool.close()
    finally:
        # After close() every result is in: terminate() ends idle workers.
        pool.terminate()
        pool.join()
    return got


def write(path: Path = REFERENCES, *, force: bool = False) -> int:
    """Compute every reference and write the file, unless it is up to date.

    Return 0, or 1 naming each group with no reference (two precisions
    that never agree, or a group past `GROUP_SECONDS`): the file is then
    written without them and marked incomplete, which the gate refuses and
    the next write completes. A Unix program: its bound on a group is
    SIGALRM's (`_compute_or_why`). Stopped by Ctrl-C or killed, it leaves
    no worker running (`_compute_all`).
    """
    if not force and up_to_date(path):
        print(f"{path.name}: up to date (grid version {GRID_VERSION})", flush=True)  # noqa: T201
        if path == REFERENCES:
            write_float_header(read(path))
        return 0
    groups = grid()
    known = {} if force else _known(path)
    kept = {g: b for g in groups if (b := _kept(g, known)) is not None}
    todo = [g for g in groups if g not in kept]
    print(f"{len(kept)} groups kept, {len(todo)} to compute", flush=True)  # noqa: T201
    got = _compute_all(todo, len(groups))
    whys = [one for one in got if isinstance(one, str)]
    done = {b.group: b for b in got if isinstance(b, Bundle)}
    bundles = [kept.get(g) or done[g] for g in groups if g in kept or g in done]
    rows = lay_out(bundles)
    old_bits = read(path).get("most_bits", 0) if kept else 0
    data = {
        "grid_version": GRID_VERSION,
        # A file missing groups says so: the gate refuses it, and the next
        # write computes the missing groups alone.
        "grid_digest": f"incomplete: {len(whys)} groups missing"
        if whys
        else grid_digest(groups),
        "method_digest": method_digest(),
        "values_digest": values_digest(rows),
        "mpmath": _mp().__version__,
        "most_bits": max([b.bits for b in bundles] + [old_bits]),
        "rows": rows,
    }
    text = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
    # mtime 0: the same values give the same bytes.
    path.write_bytes(gzip.compress(text.encode("utf-8"), compresslevel=9, mtime=0))
    if path == REFERENCES:
        write_float_header(data)
    count = sum(len(row[4]) for row in rows)
    print(f"{path.name}: {count} values of {len(bundles)} groups written", flush=True)  # noqa: T201
    if whys:
        print(  # noqa: T201
            f"{len(whys)} groups have no reference:\n"
            + "\n".join(whys)
            + "\nFix: change how references.py computes them, or take them "
            "off the grid with a reason",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(write(force="--force" in sys.argv[1:]))
