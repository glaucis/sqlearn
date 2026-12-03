"""Validate sqlearn_eigh, sqlearn_cholesky, sqlearn_solve and sqlearn_inv.

The canonical values (ADR 0016) are mpmath's, at 50 digits
(`_cases.DIGITS`), on the same doubles the functions are given:
``mpmath.eigsy`` (the eigenvalues and vectors), ``mpmath.cholesky`` (L, with
no tolerance: its default refuses any pivot below ε, every one of a matrix
scaled by 1e-150), ``mpmath.lu_solve`` (x) and ``mpmath.inverse`` (A⁻¹, and
from it the true rcond, 1 / (‖A‖₁ ‖A⁻¹‖₁)). Each matrix is exactly symmetric,
its lower triangle the upper's, as the functions require.

Each case is the worst of one kind on one matrix; ``entry`` names it,
``entries`` how many were measured, and ``ulps`` holds the measure in the
units ``ulps_of`` names (ε is 2⁻⁵², the distance from 1 to the next double).
The measures are those LAPACK's error analysis bounds, not entry by entry
(spec §4.4 of ``docs/specs/native-engine-phase-3a.md``):

- eigh's ``eigenvalues``: |λ̂ₖ - λₖ| in units of ε ‖A‖₂, ‖A‖₂ the largest
  |λ|: a backward stable method moves each eigenvalue by about that, however
  near zero it is (an eigenvalue of 0 comes out as ±ε ‖A‖₂).
- eigh's ``residual``: ‖A v̂ₖ - λ̂ₖ v̂ₖ‖₂ in ε ‖A‖₂; ``orthogonality``:
  |v̂ⱼ · v̂ₖ - δⱼₖ| in ε, entry by entry over every pair, the largest
  entry of V̂ V̂ᵀ - I (not a norm of it, which would be up to p times
  larger).
- eigh's ``vectors``: the largest |v̂ₖᵢ - vₖᵢ| in units of ε ‖A‖₂ / gapₖ, the
  gap the distance to the nearest other eigenvalue, only where it is above
  1e-6 ‖A‖₂ (``SEPARATED``): an eigenvector of a cluster is not determined,
  only the space they span. The reference's sign is set by the functions' own
  rule (the entry of largest |·| positive, the first on a tie). Where the
  reference's two largest |entries| are nearer each other than twice the
  bound in those units, the rule cannot be read from doubles (the
  duplicated column's null vector, (1, 0, ..., 0, -1) / √2, is such a tie
  exactly): the closer of ±v̂ is measured, and the note counts them.
- cholesky's ``residual``: |(L̂ L̂ᵀ - A)ᵢⱼ| in ε ‖A‖₂; ``factor``: |L̂ᵢⱼ - Lᵢⱼ|
  in ε κ₂(A) ‖L‖₂, κ₂ = λ_max / λ_min, ‖L‖₂ = √‖A‖₂.
- solve's ``forward``: ‖x̂ - x‖∞ / ‖x‖∞ in units of ε / r_E, r_E the true
  rcond (1 / (‖E‖₁ ‖E⁻¹‖₁), at 50 digits) of the matrix dgesvx factors,
  E = R A C: its row and column scales computed and chosen as LAPACK's
  ``dgeequ`` and ``dlaqge`` do (`equilibration`), ones where it scales none;
  ``residual``: ‖A x̂ - b‖∞ in ε ‖A‖∞ ‖x̂‖∞; ``rcond``: the rcond solve
  returns (dgesvx's estimate of E's) against r_E, max(r̂ / r_E, r_E / r̂).
  b is a matrix of three random rows (``RIGHT_HAND_SIDES``), and its first
  row is solved alone too, as a vector.
- inv's ``forward``: max |X̂ᵢⱼ - Xᵢⱼ| / max |Xᵢⱼ| in ε / r, r A's true rcond,
  1 / (‖A‖₁ ‖A⁻¹‖₁) at 50 digits; ``residual``: max |(A X̂ - I)ᵢⱼ| in
  ε ‖A‖∞ ‖X̂‖∞; ``rcond``: dgecon's estimate (returned) against r,
  max(r̂ / r, r / r̂).
- Neither forward error is measured in the rcond a function returns: an
  rcond too small would widen the unit, ε / rcond, and hide an error. Each
  returned rcond is judged on its own (the ``rcond`` kinds), so one too
  small or too large fails there.
- ``singular`` (cholesky, solve, inv, on ``gram-duplicate``): refused, 0;
  solve or inv answered, its rcond in units of ε, against a bound of 1 (spec
  §4.1: refused, or answered with an rcond at most ε); cholesky answered is
  recorded, not judged, and its residual judged (`_singular_cases`).
- A refusal of a matrix the reference answers is a failed case for each of
  that function's kinds, its note the refusal's first line, never a crash.
- ``refusal`` (eigh and cholesky): a matrix of order 5 whose entry [3][1] is
  one ULP above [1][3], so its lower triangle differs. Refused with ``Why:``
  and ``Fix:``, 0; answered, 1, against a bound of 0. LAPACK reads one
  triangle: were the check gone, which one it reads would decide the answer.

Every residual and every product of orthogonality is computed in float64
with each entry correctly rounded: each product split into two doubles
exactly (Dekker's two-product), each sum ``math.fsum``; so a measure is the
error of the answer, not of its measurement. The same way, without mpmath,
the large matrices are measured by residual and orthogonality alone, their
‖A‖₂ from sqlearn's own eigenvalues.

The datasets are made here from `_cases.SEED` (ADR 0053: sqlearn ships and
fetches none): ``spd-5``, ``spd-20``, ``spd-50`` and ``spd-100`` (M Mᵀ / p +
I, M normal); ``gram`` (XᵀX of 8 centred columns of 1,000 rows near 1,000
sharing a factor) and ``gram-duplicate`` (the same with column 0 again: rank
8, eigenvalue 0: eigh's kinds, and the ``singular`` kinds of the others);
``hilbert-6`` to ``hilbert-12`` (condition about 1e7 to 1e16 in doubles);
``clustered`` (order 12, four eigenvalues within 1 ± 1e-10, so no vector of
theirs is compared directly) and ``repeated`` (order 12, the eigenvalue 3
four times), both Q diag(λ) Qᵀ in doubles; ``scaled-1e+150`` and
``scaled-1e-150`` (an SPD of order 20 times each, where a square would
overflow or underflow); ``scaled-columns`` (order 10, N + 4I, N normal, its
columns times 1 to 1e12: not symmetric, so solve and inv alone, the case
solve's equilibration is for; its norm-wise residuals are near 0 in their
units, as ‖A‖∞ is the largest column's); ``spd-200`` and ``spd-1000``,
residual and orthogonality alone.

Time, the trade-off: mpmath's eigsy at 50 digits takes about 10 s at order
100 and 1.3 s at 50 (inverse 2 s and LU 1 s at 100), so the mpmath orders
stop at 100, as the spec says. At order 1,000 the correctly rounded residuals
and products of all 1,000 eigenvectors would take minutes: every 20th
(``SAMPLED``) and the last are measured, 51, each against all 1,000 for
orthogonality (8 s); at 200 every one is (1 s). The runner's cases take
about 27 s here.

Where the functions are not built (where LAPACK is not: Linux until its
OpenBLAS has LAPACK, Windows until its port resumes, #89), the cases are
recorded as skipped, saying so.
"""

import math
import sys
from collections.abc import Callable
from dataclasses import dataclass

import duckdb
import mpmath
import numpy as np

from validation import _cases

EIGH = "sqlearn_eigh"
CHOLESKY = "sqlearn_cholesky"
SOLVE = "sqlearn_solve"
INV = "sqlearn_inv"
STEPS = (EIGH, CHOLESKY, SOLVE, INV)

EPS = 2.0**-52
"""ε, the distance from 1 to the next double: the unit of every measure."""

# Set from the first measurement (ADR 0016), 2026-12-03, on this Mac
# (Accelerate, single-threaded inside the call), each about twice the most
# measured (in brackets), rounded up. A run repeats to the bit: no threads
# divide the work. Loosening a bound needs a written reason here, never a
# quiet edit. Linux's (OpenBLAS's LAPACK, Task 5, 2026-12-03, runs 47101704371
# on x64 and 47101709030 on arm64) are the same, but one, below.
# - eigh's eigenvalues [4.11, spd-20's largest]: 9.
# - eigh's residual [6.65, spd-1000's vectors[980]; 4.44 the worst at the
#   orders mpmath measures]: 14. It grows with the order (the bound LAPACK
#   proves is about p ε ‖A‖₂); measured up to 1,000.
# - eigh's orthogonality [10.3, spd-200's v[108] · v[108]; 9.24 at 1,000]: 21.
# - eigh's vectors [1.49, hilbert-6's vectors[5]]: 3.
# - cholesky's residual [1.66, spd-50's [24][24]]: 4.
# - cholesky's factor [0.280, spd-50's]: 0.6.
# - solve's forward [0.173, spd-5's]: 0.4; the true error is far inside
#   ε / rcond, the bound rcond gives, as it is a worst case.
# - solve's residual [0.410, spd-100's]: 0.9.
# - inv's forward [0.142, spd-100's]: 0.3.
# - inv's residual [0.268, hilbert-8's, here; 0.808 on Linux x64, hilbert-12's
#   [0][8], from one runner's processor (run 47101704371: OpenBLAS picks its
#   kernels by the processor, so another runner may measure otherwise);
#   arm64's own is below 0.6, the bound it passed under in run 47101709030,
#   its exact value not kept, as the runner prints failures alone]: 1.7,
#   about twice x64's. Loosened for rounding alone: OpenBLAS's own dgetrf and
#   its x64 kernels round otherwise than Accelerate, and 0.81 ε ‖A‖∞ ‖X̂‖∞ is
#   far inside the n ε that LAPACK's analysis of inv's residual allows at
#   order 12.
# - inv's rcond [1.144, spd-20's: dgecon's estimate 14 % above the true
#   rcond, as its estimate of ‖A⁻¹‖₁ is a lower bound]: 2.3.
# - refusal: 0, a matrix whose triangles differ is refused or the case fails.
# Added in Task 7's first fix round, measured 2026-12-03:
# - solve's rcond [1.144, spd-20's, where nothing is equilibrated, the same as
#   inv's; 1.12 on scaled-columns, whose columns dgesvx scales]: 2.3.
# - solve's and inv's singular [0: both refuse gram-duplicate]: 1, an answer
#   allowed only with an rcond at most ε (spec §4.1); the rule's, not
#   measured, as no answer was.
# - cholesky's singular [answered, L[p][p] about √ε √‖A‖₂]: recorded, not
#   judged (``_singular_cases``); its residual on it, 0.189, is judged by
#   cholesky's residual bound.
# Since the same round solve's and inv's forward errors are in units of the
# true rcond (r_E, r), never the returned one; the worsts and bounds did not
# move (solve's 0.173, inv's 0.135, from 0.142 against the returned rcond).
BOUNDS: dict[tuple[str, str], float] = {
    (EIGH, "eigenvalues"): 9,
    (EIGH, "residual"): 14,
    (EIGH, "orthogonality"): 21,
    (EIGH, "vectors"): 3,
    (EIGH, "refusal"): 0,
    (CHOLESKY, "residual"): 4,
    (CHOLESKY, "factor"): 0.6,
    (CHOLESKY, "refusal"): 0,
    (CHOLESKY, "singular"): 0,
    (SOLVE, "forward"): 0.4,
    (SOLVE, "residual"): 0.9,
    (SOLVE, "rcond"): 2.3,
    (SOLVE, "singular"): 1,
    (INV, "singular"): 1,
    (INV, "forward"): 0.3,
    (INV, "residual"): 1.7,
    (INV, "rcond"): 2.3,
}
"""Each kind's bound, in the units the module's docstring names."""

FORMULAS: dict[tuple[str, str], str] = {
    (EIGH, "eigenvalues"): "|λ̂_k - λ_k| / (ε ‖A‖₂)",
    (EIGH, "residual"): "‖A v̂_k - λ̂_k v̂_k‖₂ / (ε ‖A‖₂)",
    (EIGH, "orthogonality"): "|v̂_j · v̂_k - δ_jk| / ε",
    (EIGH, "vectors"): "max_i |v̂_ki - v_ki| / (ε ‖A‖₂ / gap_k), gap_k > 1e-6 ‖A‖₂",
    (EIGH, "refusal"): "a matrix not exactly symmetric is refused (1 if answered)",
    (CHOLESKY, "residual"): "|(L̂ L̂ᵀ - A)_ij| / (ε ‖A‖₂)",
    (CHOLESKY, "factor"): "|L̂_ij - L_ij| / (ε κ₂(A) ‖L‖₂)",
    (CHOLESKY, "refusal"): "a matrix not exactly symmetric is refused (1 if answered)",
    (
        CHOLESKY,
        "singular",
    ): "a singular matrix is refused (0) or answered (1, recorded)",
    (SOLVE, "forward"): "(‖x̂ - x‖∞ / ‖x‖∞) / (ε / r_E), r_E the equilibrated matrix's",
    (SOLVE, "residual"): "‖A x̂ - b‖∞ / (ε ‖A‖∞ ‖x̂‖∞)",
    (SOLVE, "rcond"): "max(r̂ / r_E, r_E / r̂), r_E = 1 / (‖E‖₁ ‖E⁻¹‖₁), E = R A C",
    (SOLVE, "singular"): "a singular matrix is refused (0) or answered, rcond / ε",
    (INV, "singular"): "a singular matrix is refused (0) or answered, rcond / ε",
    (INV, "forward"): "(max_ij |X̂_ij - X_ij| / max_ij |X_ij|) / (ε / r)",
    (INV, "residual"): "max_ij |(A X̂ - I)_ij| / (ε ‖A‖∞ ‖X̂‖∞)",
    (INV, "rcond"): "max(r̂ / r, r / r̂), r = 1 / (‖A‖₁ ‖A⁻¹‖₁)",
}

UNITS: dict[str, str] = {
    "eigenvalues": "ε ‖A‖₂",
    "residual": "ε ‖A‖₂",
    "orthogonality": "ε",
    "vectors": "ε ‖A‖₂ / gap",
    "refusal": "answers",
    "factor": "ε κ₂(A) ‖L‖₂",
    "forward": "ε / rcond, the true one",
    "rcond": "ratio",
    "singular": "answers",
}

KINDS: dict[str, tuple[str, ...]] = {
    EIGH: ("eigenvalues", "residual", "orthogonality", "vectors"),
    CHOLESKY: ("residual", "factor"),
    SOLVE: ("forward", "residual", "rcond"),
    INV: ("forward", "residual", "rcond"),
}
"""The kinds measured against mpmath, on matrices of orders up to 100."""

SINGULAR_KINDS: dict[str, tuple[str, ...]] = {
    CHOLESKY: ("singular",),
    SOLVE: ("singular",),
    INV: ("singular",),
}
"""The kinds of a singular matrix beside eigh's: refused, or answered."""

UNSYMMETRIC = "not symmetric: eigh and cholesky refuse it, as the refusal cases check"

LARGE_KINDS: tuple[str, ...] = ("residual", "orthogonality")
"""The kinds measured on the large matrices, eigh's alone, with no mpmath."""

SEPARATED = 1e-6
"""An eigenvector is compared directly only where its eigenvalue's gap to the
nearest other is above this times ‖A‖₂."""

SAMPLED = 20
"""On an order of 1,000, every SAMPLED-th eigenvector (and the last) is
measured: the residuals and orthogonality of all 1,000 take minutes."""

RIGHT_HAND_SIDES = 3
"""solve's matrix b has this many rows; its first row is also solved alone."""

NOT_BUILT = (
    "the linear algebra is not built here: LAPACK is built on macOS "
    "(Accelerate) and Linux (OpenBLAS), not on Windows until its port "
    "resumes (#89)"
)


@dataclass(frozen=True)
class Matrix:
    """A dataset: one matrix of doubles, exactly symmetric unless it says."""

    name: str
    note: str
    a: np.ndarray
    singular: bool = False
    large: bool = False
    symmetric: bool = True

    @property
    def order(self) -> int:
        """Return p, the matrix's order."""
        return self.a.shape[0]


def _mirrored(a: np.ndarray) -> np.ndarray:
    """Return `a` with its lower triangle the upper's: exactly symmetric."""
    upper = np.triu(a)
    return upper + np.triu(a, 1).T


def _spd(rng: np.random.Generator, p: int) -> np.ndarray:
    m = rng.normal(0.0, 1.0, (p, p))
    return _mirrored(m @ m.T / p + np.eye(p))


def _with_eigenvalues(rng: np.random.Generator, values: list[float]) -> np.ndarray:
    """Return Q diag(values) Qᵀ for a random orthogonal Q, in doubles."""
    q, _ = np.linalg.qr(rng.normal(0.0, 1.0, (len(values), len(values))))
    return _mirrored((q * np.asarray(values)) @ q.T)


def _gram(rng: np.random.Generator, duplicate: bool) -> np.ndarray:
    n, p = 1_000, 8
    factor = rng.normal(0.0, 1.0, (n, 1))
    x = 1_000.0 + 100.0 * (0.6 * factor + 0.8 * rng.normal(0.0, 1.0, (n, p)))
    if duplicate:
        x = np.column_stack([x, x[:, 0]])
    centred = x - x.mean(axis=0)
    return _mirrored(centred.T @ centred)


def matrices() -> list[Matrix]:
    """Return the datasets, made from `_cases.SEED`."""
    rng = np.random.default_rng(_cases.SEED)
    out = [
        Matrix(f"spd-{p}", f"random SPD, M Mᵀ / p + I, order {p}", _spd(rng, p))
        for p in (5, 20, 50, 100)
    ]
    out.append(
        Matrix(
            "gram",
            "XᵀX of 8 centred columns of 1,000 rows near 1,000 sharing a factor",
            _gram(rng, duplicate=False),
        )
    )
    out.append(
        Matrix(
            "gram-duplicate",
            "XᵀX of 9 centred columns, the last column 0 again: rank 8",
            _gram(rng, duplicate=True),
            singular=True,
        )
    )
    for p in range(6, 13):
        h = np.array([[1.0 / (i + j + 1) for j in range(p)] for i in range(p)])
        out.append(Matrix(f"hilbert-{p}", f"Hilbert of order {p}, 1 / (i + j + 1)", h))
    cluster = [1.0 - 1e-10, 1.0, 1.0 + 1e-10, 1.0 + 2e-10]
    out.append(
        Matrix(
            "clustered",
            "order 12, four eigenvalues within 1 ± 1e-10, the rest 2 to 9",
            _with_eigenvalues(rng, [*cluster, *range(2, 10)]),
        )
    )
    out.append(
        Matrix(
            "repeated",
            "order 12, eigenvalue 3 four times, the rest 1, 2 and 4 to 9",
            _with_eigenvalues(rng, [1.0, 2.0, 3.0, 3.0, 3.0, 3.0, *range(4, 10)]),
        )
    )
    base = _spd(rng, 20)
    for scale in (1e150, 1e-150):
        out.append(
            Matrix(
                f"scaled-{scale:.0e}",
                f"random SPD of order 20 times {scale:.0e}",
                _mirrored(base * scale),
            )
        )
    out += [
        Matrix(
            f"spd-{p}",
            f"random SPD, M Mᵀ / p + I, order {p}: residual and orthogonality "
            "alone, in float64 with math.fsum",
            _spd(rng, p),
            large=True,
        )
        for p in (200, 1_000)
    ]
    # its own generator, so the matrices before it stay as they were (the
    # comment above BOUNDS)
    general = np.random.default_rng([_cases.SEED, 1]).normal(
        0.0, 1.0, (10, 10)
    ) + 4.0 * np.eye(10)
    out.append(
        Matrix(
            "scaled-columns",
            "order 10, N + 4I times diag(1, ..., 1e12): its columns scaled 1 to "
            "1e12, what solve's equilibration is for; solve and inv alone",
            general * np.logspace(0, 12, 10),
            symmetric=False,
        )
    )
    return out


def asymmetric() -> np.ndarray:
    """Return an SPD matrix of order 5 whose lower triangle differs from its
    upper one in one entry, by one ULP: what eigh and cholesky refuse."""
    rng = np.random.default_rng(_cases.SEED)
    a = _spd(rng, 5)
    a[3, 1] = math.nextafter(a[3, 1], math.inf)
    return a


# Exact arithmetic on doubles: each product split into two doubles exactly
# (Dekker's two-product), every sum taken by math.fsum, correctly rounded.

_SPLITTER = 134_217_729.0  # 2^27 + 1


def _split(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    c = _SPLITTER * a
    hi = c - (c - a)
    return hi, a - hi


def _two_product(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return p, e with p + e exactly a · b, elementwise (no overflow, no
    underflow past the products' ULPs)."""
    p = a * b
    ah, al = _split(a)
    bh, bl = _split(b)
    e = ((ah * bh - p) + ah * bl + al * bh) + al * bl
    return p, e


def products(
    left: np.ndarray,
    right: np.ndarray,
    minus: tuple[np.ndarray, np.ndarray] | None = None,
) -> np.ndarray:
    """Return left @ right - (hi + lo of `minus`), each entry correctly rounded.

    `minus` is an exact value as two doubles per entry, of the product's shape.
    """
    rows = left.shape[0]
    columns = right.shape[1]
    out = np.empty((rows, columns))
    for i in range(rows):
        hi, lo = _two_product(left[i][:, None], right)
        his = hi.T.tolist()
        los = lo.T.tolist()
        if minus is None:
            for j in range(columns):
                out[i, j] = math.fsum(his[j] + los[j])
        else:
            mh = (-minus[0][i]).tolist()
            ml = (-minus[1][i]).tolist()
            for j in range(columns):
                out[i, j] = math.fsum([*his[j], *los[j], mh[j], ml[j]])
    return out


# The answers.


def built() -> bool:
    """Tell whether this DuckDB has the linear algebra."""
    row = (
        duckdb.connect()
        .execute(
            "SELECT count(*) FROM duckdb_functions() WHERE function_name = ?", [EIGH]
        )
        .fetchone()
    )
    return bool(row and row[0])


def _one(con: duckdb.DuckDBPyConnection, sql: str, *args: object) -> dict | list:
    row = con.execute(sql, list(args)).fetchone()
    assert row is not None
    return row[0]


def eigh(
    con: duckdb.DuckDBPyConnection, a: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Return sqlearn's eigenvalues and its vectors, one a row."""
    got = _one(con, f"SELECT {EIGH}(?::DOUBLE[][])", a.tolist())
    assert isinstance(got, dict)
    return np.array(got["values"]), np.array(got["vectors"])


def cholesky(con: duckdb.DuckDBPyConnection, a: np.ndarray) -> np.ndarray:
    """Return sqlearn's L."""
    return np.array(_one(con, f"SELECT {CHOLESKY}(?::DOUBLE[][])", a.tolist()))


def solve(
    con: duckdb.DuckDBPyConnection, a: np.ndarray, b: np.ndarray
) -> tuple[np.ndarray, float]:
    """Return sqlearn's x (b's shape) and rcond."""
    kind = "DOUBLE[]" if b.ndim == 1 else "DOUBLE[][]"
    got = _one(con, f"SELECT {SOLVE}(?::DOUBLE[][], ?::{kind})", a.tolist(), b.tolist())
    assert isinstance(got, dict)
    return np.array(got["x"]), float(got["rcond"])


def inv(con: duckdb.DuckDBPyConnection, a: np.ndarray) -> tuple[np.ndarray, float]:
    """Return sqlearn's inverse and rcond."""
    got = _one(con, f"SELECT {INV}(?::DOUBLE[][])", a.tolist())
    assert isinstance(got, dict)
    return np.array(got["inv"]), float(got["rcond"])


def attempt(call: Callable[[], object]) -> tuple[object, str | None]:
    """Return `call`'s answer and None, or None and the refusal's first line
    (marked when it lacks ``Why:`` or ``Fix:``)."""
    try:
        return call(), None
    except duckdb.Error as exc:
        text = str(exc)
        mark = "" if "Why:" in text and "Fix:" in text else " (no Why:/Fix:)"
        return None, _cases.first_line(exc) + mark


# The references, at 50 digits.


@dataclass(frozen=True)
class Reference:
    """mpmath's answers on the same doubles, at `_cases.DIGITS` digits."""

    values: list[mpmath.mpf] | None  # where A is symmetric
    vectors: list[list[mpmath.mpf]] | None  # vectors[k], sign by the rule
    norm2: mpmath.mpf | None  # ‖A‖₂, the largest |eigenvalue|
    lower: list[list[mpmath.mpf]] | None  # L, where A is positive definite
    inverse: list[list[mpmath.mpf]] | None
    rcond: mpmath.mpf | None  # 1 / (‖A‖₁ ‖A⁻¹‖₁)
    rcond_equilibrated: mpmath.mpf | None  # the same of R A C, as dgesvx's


def _signed(v: list[mpmath.mpf]) -> list[mpmath.mpf]:
    """Apply the sign rule: the entry of largest |·| positive, the first on a
    tie."""
    largest = max(range(len(v)), key=lambda i: (abs(v[i]), -i))
    return [-x for x in v] if v[largest] < 0 else v


def equilibration(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the row and column scales R and C that dgesvx applies, as LAPACK
    computes them (``dgeequ``) and decides on them (``dlaqge``), in doubles:
    ones where it scales none.

    dgeequ: rᵢ = 1 / maxⱼ |aᵢⱼ|, then cⱼ = 1 / maxᵢ rᵢ |aᵢⱼ|, each clamped to
    [smlnum, 1 / smlnum] (smlnum the smallest normal double); rowcnd and
    colcnd the ratios of the smallest to the largest. dlaqge scales the rows
    when rowcnd < 0.1 or the largest |aᵢⱼ| is outside [small, 1 / small]
    (small = smlnum / 2⁻⁵²), and the columns when colcnd < 0.1, with the c
    dgeequ computed, rows scaled or not.
    """
    smlnum = sys.float_info.min
    bignum = 1.0 / smlnum
    small = smlnum / EPS
    rows = np.abs(a).max(axis=1)
    r = 1.0 / np.minimum(np.maximum(rows, smlnum), bignum)
    rowcnd = max(rows.min(), smlnum) / min(rows.max(), bignum)
    columns = (np.abs(a) * r[:, None]).max(axis=0)
    c = 1.0 / np.minimum(np.maximum(columns, smlnum), bignum)
    colcnd = max(columns.min(), smlnum) / min(columns.max(), bignum)
    amax = rows.max()
    thresh = 0.1
    scale_rows = rowcnd < thresh or amax < small or amax > 1.0 / small
    scale_columns = colcnd < thresh
    ones = np.ones(len(a))
    return (r if scale_rows else ones), (c if scale_columns else ones)


def _one_norm(m: mpmath.matrix, p: int) -> mpmath.mpf:
    return max(sum(abs(m[i, j]) for i in range(p)) for j in range(p))


def reference(m: Matrix) -> Reference:
    """Return mpmath's decompositions of the matrix."""
    p = m.order
    with mpmath.workdps(_cases.DIGITS):
        a = mpmath.matrix(m.a.tolist())
        sorted_values = vectors = norm2 = None
        if m.symmetric:
            values, q = mpmath.eigsy(a)
            order = sorted(range(p), key=lambda k: values[k])
            sorted_values = [values[k] for k in order]
            vectors = [_signed([q[i, k] for i in range(p)]) for k in order]
            norm2 = max(abs(v) for v in sorted_values)
        if m.singular:
            return Reference(sorted_values, vectors, norm2, None, None, None, None)
        lower = mpmath.cholesky(a, tol=0) if m.symmetric else None
        inverse = mpmath.inverse(a)
        r, c = equilibration(m.a)
        scaled = mpmath.matrix(p)
        scaled_inverse = mpmath.matrix(p)
        for i in range(p):
            for j in range(p):
                scaled[i, j] = mpmath.mpf(r[i]) * a[i, j] * mpmath.mpf(c[j])
                # (R A C)⁻¹ = C⁻¹ A⁻¹ R⁻¹
                scaled_inverse[i, j] = inverse[i, j] / (mpmath.mpf(c[i]) * r[j])
        return Reference(
            sorted_values,
            vectors,
            norm2,
            None
            if lower is None
            else [[lower[i, j] for j in range(p)] for i in range(p)],
            [[inverse[i, j] for j in range(p)] for i in range(p)],
            1 / (_one_norm(a, p) * _one_norm(inverse, p)),
            1 / (_one_norm(scaled, p) * _one_norm(scaled_inverse, p)),
        )


def lu_solutions(m: Matrix, b: np.ndarray) -> list[list[mpmath.mpf]]:
    """Return mpmath's x for each row of b, by LU at 50 digits."""
    with mpmath.workdps(_cases.DIGITS):
        a = mpmath.matrix(m.a.tolist())
        out = []
        for row in b:
            x = mpmath.lu_solve(a, mpmath.matrix(row.tolist()))
            out.append([x[i] for i in range(m.order)])
        return out


# The measures: each returns (worst, entry, entries).

Worst = tuple[float, str, int]


def _float(x: mpmath.mpf) -> float:
    return float(x)


def eigh_residuals(
    a: np.ndarray, values: np.ndarray, vectors: np.ndarray, norm2: float, ks: list[int]
) -> Worst:
    """Return the worst ‖A v̂_k - λ̂_k v̂_k‖₂ / (ε ‖A‖₂) over vectors `ks`."""
    v = vectors[ks]  # rows
    lam = values[ks][:, None]
    hi, lo = _two_product(np.broadcast_to(lam, v.shape), v)
    # (A V̂ᵀ)ᵀ = V̂ Aᵀ = V̂ A, A symmetric: row k is A v̂_k
    r = products(v, a, (hi, lo))
    norms = [math.hypot(*row) for row in r.tolist()]
    k = int(np.argmax(norms))
    return norms[k] / (EPS * norm2), f"vectors[{ks[k]}]", len(ks)


def eigh_orthogonality(vectors: np.ndarray, ks: list[int]) -> Worst:
    """Return the worst |v̂_j · v̂_k - δ_jk| / ε, j in `ks`, k any."""
    p = vectors.shape[0]
    eye = np.zeros((len(ks), p))
    for row, k in enumerate(ks):
        eye[row, k] = 1.0
    g = np.abs(products(vectors[ks], vectors.T, (eye, np.zeros_like(eye))))
    row, k = np.unravel_index(int(np.argmax(g)), g.shape)
    return float(g[row, k]) / EPS, f"v[{ks[row]}] · v[{k}]", g.size


def eigh_values(values: np.ndarray, ref: Reference) -> Worst:
    """Return the worst |λ̂_k - λ_k| / (ε ‖A‖₂)."""
    assert ref.values is not None and ref.norm2 is not None
    with mpmath.workdps(_cases.DIGITS):
        d = [
            _float(abs(mpmath.mpf(v) - r))
            for v, r in zip(values, ref.values, strict=True)
        ]
        unit = EPS * _float(ref.norm2)
    k = int(np.argmax(d))
    return d[k] / unit, f"values[{k}]", len(d)


def eigh_vectors(vectors: np.ndarray, ref: Reference) -> tuple[Worst | None, int]:
    """Return the worst separated eigenvector's distance (None when none is)
    and how many of them were a tie under the sign rule.

    Where the reference's two largest |entries| are nearer each other than
    twice the vector's bound (``2 · BOUNDS · ε ‖A‖₂ / gap``), the rule's
    choice cannot be read from doubles: a computed vector within its bound
    may pick either. There the closer of ±v is measured, and counted.
    """
    assert ref.values is not None and ref.vectors is not None
    assert ref.norm2 is not None
    p = len(ref.values)
    worst: Worst | None = None
    count = 0
    ties = 0
    with mpmath.workdps(_cases.DIGITS):
        for k in range(p):
            gap = min(
                (abs(ref.values[j] - ref.values[k]) for j in range(p) if j != k),
                default=ref.norm2,
            )
            if gap <= SEPARATED * ref.norm2:
                continue
            count += 1
            unit = EPS * _float(ref.norm2 / gap)
            exact = ref.vectors[k]
            first, second = sorted((abs(r) for r in exact), reverse=True)[:2]
            got = vectors[k].tolist()
            signs = [1.0]
            if _float(first - second) <= 2 * BOUNDS[EIGH, "vectors"] * unit:
                ties += 1
                signs = [1.0, -1.0]
            d = min(
                max(
                    _float(abs(sign * mpmath.mpf(x) - r))
                    for x, r in zip(got, exact, strict=True)
                )
                for sign in signs
            )
            measure = d / unit
            if worst is None or measure > worst[0]:
                worst = (measure, f"vectors[{k}]", 0)
    if worst is None:
        return None, ties
    return (worst[0], worst[1], count), ties


def cholesky_residual(a: np.ndarray, lower: np.ndarray, norm2: float) -> Worst:
    """Return the worst |(L̂ L̂ᵀ - A)_ij| / (ε ‖A‖₂)."""
    r = np.abs(products(lower, lower.T, (a, np.zeros_like(a))))
    i, j = np.unravel_index(int(np.argmax(r)), r.shape)
    return float(r[i, j]) / (EPS * norm2), f"[{i}][{j}]", r.size


def cholesky_factor(lower: np.ndarray, ref: Reference) -> Worst:
    """Return the worst |L̂_ij - L_ij| / (ε κ₂(A) ‖L‖₂)."""
    assert ref.lower is not None
    assert ref.values is not None and ref.norm2 is not None
    with mpmath.workdps(_cases.DIGITS):
        kappa = ref.norm2 / min(abs(v) for v in ref.values)
        unit = EPS * _float(kappa * mpmath.sqrt(ref.norm2))
        d = [
            [_float(abs(mpmath.mpf(x) - r)) for x, r in zip(row, rrow, strict=True)]
            for row, rrow in zip(lower.tolist(), ref.lower, strict=True)
        ]
    arr = np.array(d)
    i, j = np.unravel_index(int(np.argmax(arr)), arr.shape)
    return float(arr[i, j]) / unit, f"[{i}][{j}]", arr.size


def solve_forward(
    xs: list[np.ndarray], exact: list[list[mpmath.mpf]], ref: Reference
) -> Worst:
    """Return the worst (‖x̂ - x‖∞ / ‖x‖∞) / (ε / r_E) over the solutions, r_E
    the equilibrated matrix's true rcond: never the one solve returns."""
    assert ref.rcond_equilibrated is not None
    rcond = _float(ref.rcond_equilibrated)
    worst: Worst = (-1.0, "", len(xs))
    with mpmath.workdps(_cases.DIGITS):
        for n, (x, e) in enumerate(zip(xs, exact, strict=True)):
            d = max(abs(mpmath.mpf(v) - r) for v, r in zip(x.tolist(), e, strict=True))
            size = max(abs(r) for r in e)
            measure = _float(d / size) / (EPS / rcond)
            if measure > worst[0]:
                worst = (measure, f"x[{n}]", len(xs))
    return worst


def solve_residual(a: np.ndarray, b: np.ndarray, xs: list[np.ndarray]) -> Worst:
    """Return the worst ‖A x̂ - b‖∞ / (ε ‖A‖∞ ‖x̂‖∞) over the solutions."""
    norm_a = float(np.abs(a).sum(axis=1).max())
    worst: Worst = (-1.0, "", len(xs))
    for n, (x, row) in enumerate(zip(xs, b, strict=True)):
        r = products(a, x[:, None], (row[:, None], np.zeros((len(row), 1))))
        measure = float(np.abs(r).max()) / (EPS * norm_a * float(np.abs(x).max()))
        if measure > worst[0]:
            worst = (measure, f"x[{n}]", len(xs))
    return worst


def solve_rcond(rconds: list[float], ref: Reference) -> Worst:
    """Return the worst max(r̂ / r_E, r_E / r̂) of solve's returned rconds."""
    assert ref.rcond_equilibrated is not None
    true = _float(ref.rcond_equilibrated)
    ratios = [max(r / true, true / r) for r in rconds]
    k = int(np.argmax(ratios))
    return ratios[k], f"rcond[{k}]", len(ratios)


def inv_forward(x: np.ndarray, ref: Reference) -> Worst:
    """Return (max |X̂ - X| / max |X|) / (ε / r), r A's true rcond."""
    assert ref.inverse is not None
    assert ref.rcond is not None
    rcond = _float(ref.rcond)
    with mpmath.workdps(_cases.DIGITS):
        d = np.array(
            [
                [_float(abs(mpmath.mpf(v) - r)) for v, r in zip(row, rrow, strict=True)]
                for row, rrow in zip(x.tolist(), ref.inverse, strict=True)
            ]
        )
        size = _float(max(abs(r) for row in ref.inverse for r in row))
    i, j = np.unravel_index(int(np.argmax(d)), d.shape)
    return float(d[i, j]) / size / (EPS / rcond), f"inv[{i}][{j}]", d.size


def inv_residual(a: np.ndarray, x: np.ndarray) -> Worst:
    """Return max |(A X̂ - I)_ij| / (ε ‖A‖∞ ‖X̂‖∞)."""
    eye = np.eye(a.shape[0])
    r = np.abs(products(a, x, (eye, np.zeros_like(eye))))
    unit = EPS * float(np.abs(a).sum(axis=1).max()) * float(np.abs(x).sum(axis=1).max())
    i, j = np.unravel_index(int(np.argmax(r)), r.shape)
    return float(r[i, j]) / unit, f"[{i}][{j}]", r.size


def inv_rcond(rcond: float, ref: Reference) -> Worst:
    """Return max(r̂ / r, r / r̂) of dgecon's estimate against the true rcond."""
    assert ref.rcond is not None
    true = _float(ref.rcond)
    return max(rcond / true, true / rcond), "rcond", 1


# The cases.


def _case(step: str, kind: str, m: Matrix, worst: Worst, note: str) -> dict:
    measure, entry, entries = worst
    bound = BOUNDS[step, kind]
    return {
        "step": step,
        "formula": FORMULAS[step, kind],
        "dataset": m.name,
        "rows": m.order,
        "type": "DOUBLE[][]",
        "reference": "sqlearn",
        "bound_ulps": bound,
        "note": note,
        "kind": kind,
        "entry": entry,
        "entries": entries,
        "ulps": measure,
        "ulps_of": UNITS[kind],
        "result": _cases.judge("sqlearn", measure, bound),
    }


def _skipped(step: str, kind: str, m: Matrix, note: str) -> dict:
    out = _cases.skipped(
        step=step,
        formula=FORMULAS[step, kind],
        dataset=m.name,
        rows=m.order,
        type="DOUBLE[][]",
        reference="sqlearn",
        note=note,
        bound=BOUNDS[step, kind],
    )
    out |= {"kind": kind, "ulps_of": UNITS[kind]}
    return out


def _large_cases(con: duckdb.DuckDBPyConnection, m: Matrix) -> list[dict]:
    values, vectors = eigh(con, m.a)
    p = m.order
    ks = list(range(p)) if p <= 200 else [*range(0, p, SAMPLED), p - 1]
    norm2 = float(np.abs(values).max())
    note = f"{m.note}; ‖A‖₂ from sqlearn's own eigenvalues" + (
        "" if len(ks) == p else f"; {len(ks)} of the {p} eigenvectors measured"
    )
    return [
        _case(
            EIGH, "residual", m, eigh_residuals(m.a, values, vectors, norm2, ks), note
        ),
        _case(EIGH, "orthogonality", m, eigh_orthogonality(vectors, ks), note),
    ]


def _refused(step: str, m: Matrix, why: str) -> list[dict]:
    """Return a failed case per kind of `step`: a matrix with an answer was
    refused."""
    note = f"{m.note}; refused, though the reference answers: {why}"
    return [
        _case(step, kind, m, (math.inf, "the call", 1), note) for kind in KINDS[step]
    ]


def _eigh_cases(
    con: duckdb.DuckDBPyConnection, m: Matrix, ref: Reference
) -> list[dict]:
    got, why = attempt(lambda: eigh(con, m.a))
    if why is not None:
        return _refused(EIGH, m, why)
    assert isinstance(got, tuple)
    values, vectors = got
    assert ref.norm2 is not None
    norm2 = _float(ref.norm2)
    ks = list(range(m.order))
    out = [
        _case(EIGH, "eigenvalues", m, eigh_values(values, ref), m.note),
        _case(
            EIGH, "residual", m, eigh_residuals(m.a, values, vectors, norm2, ks), m.note
        ),
        _case(EIGH, "orthogonality", m, eigh_orthogonality(vectors, ks), m.note),
    ]
    separated, ties = eigh_vectors(vectors, ref)
    if separated is None:
        out.append(
            _skipped(EIGH, "vectors", m, f"{m.note}; no eigenvalue is separated")
        )
    else:
        tied = f"; {ties} a tie under the sign rule, either sign taken" if ties else ""
        out.append(_case(EIGH, "vectors", m, separated, m.note + tied))
    return out


def _refusal(step: str, m: Matrix, why: str) -> dict:
    """Return the case of `step` refusing the singular matrix: passed (0) in
    sqlearn's form alone, failed (inf) without ``Why:`` or ``Fix:``."""
    proper = "(no Why:/Fix:)" not in why
    measure = 0.0 if proper else math.inf
    return _case(
        step, "singular", m, (measure, "the call", 1), f"{m.note}; refused: {why}"
    )


def _singular_cases(
    con: duckdb.DuckDBPyConnection, m: Matrix, ref: Reference
) -> list[dict]:
    """Return cholesky's, solve's and inv's cases of a singular matrix.

    Each is refused in sqlearn's form (0), or answered. Cholesky answered is
    recorded, not judged (its last pivot rounded positive: dpotrf refuses
    only a pivot that is not, and an exactly singular semi-definite matrix's
    last pivot is 0 only in exact arithmetic), and its residual measured
    against its bound.
    solve's and inv's answer is judged by its rcond in units of ε, against a
    bound of 1: an answer only with an rcond at most ε (spec §4.1).
    """
    out = []
    got, why = attempt(lambda: cholesky(con, m.a))
    if why is not None:
        out.append(_refusal(CHOLESKY, m, why))
    else:
        assert isinstance(got, np.ndarray)
        assert ref.norm2 is not None
        last = float(got[-1, -1]) / math.sqrt(_float(ref.norm2))
        note = (
            f"{m.note}; answered, not refused: its last pivot rounded positive, "
            f"L[p][p] = {last:.3g} √‖A‖₂ (about √ε), as LAPACK's dpotrf may on a "
            "singular positive semi-definite matrix; recorded, not judged"
        )
        answered = _case(CHOLESKY, "singular", m, (1.0, "the call", 1), note)
        answered |= {"result": "recorded", "bound_ulps": None}
        out.append(answered)
        out.append(
            _case(
                CHOLESKY,
                "residual",
                m,
                cholesky_residual(m.a, got, _float(ref.norm2)),
                note,
            )
        )
    b = np.ones(m.order)
    for step, call in (
        (SOLVE, lambda: solve(con, m.a, b)),
        (INV, lambda: inv(con, m.a)),
    ):
        got, why = attempt(call)
        if why is not None:
            out.append(_refusal(step, m, why))
        else:
            assert isinstance(got, tuple)
            rcond = got[1]
            out.append(
                _case(
                    step,
                    "singular",
                    m,
                    (rcond / EPS, "rcond", 1),
                    f"{m.note}; answered, rcond {rcond:.3g}",
                )
            )
    return out


def _solve_inv_cases(
    con: duckdb.DuckDBPyConnection, m: Matrix, ref: Reference
) -> list[dict]:
    out = []
    rng = np.random.default_rng([_cases.SEED, m.order])
    b = rng.normal(0.0, 1.0, (RIGHT_HAND_SIDES, m.order))
    both, why = attempt(lambda: (solve(con, m.a, b), solve(con, m.a, b[0])))
    if why is not None:
        out += _refused(SOLVE, m, why)
    else:
        assert isinstance(both, tuple)
        (rows, rcond), (alone, rcond_alone) = both
        xs = [alone, *rows]
        exact = lu_solutions(m, b)
        exact = [exact[0], *exact]
        rhs = np.vstack([b[0], b])
        note = f"{m.note}; b one vector and a matrix of {RIGHT_HAND_SIDES} rows"
        out.append(_case(SOLVE, "forward", m, solve_forward(xs, exact, ref), note))
        out.append(_case(SOLVE, "residual", m, solve_residual(m.a, rhs, xs), note))
        out.append(
            _case(SOLVE, "rcond", m, solve_rcond([rcond_alone, rcond], ref), note)
        )
    got, why = attempt(lambda: inv(con, m.a))
    if why is not None:
        return out + _refused(INV, m, why)
    assert isinstance(got, tuple)
    x, rcond = got
    out.append(_case(INV, "forward", m, inv_forward(x, ref), m.note))
    out.append(_case(INV, "residual", m, inv_residual(m.a, x), m.note))
    out.append(_case(INV, "rcond", m, inv_rcond(rcond, ref), m.note))
    return out


def matrix_cases(con: duckdb.DuckDBPyConnection, m: Matrix, have: bool) -> list[dict]:
    """Return every case of one matrix: each step and kind."""
    if m.large:
        if not have:
            return [_skipped(EIGH, kind, m, NOT_BUILT) for kind in LARGE_KINDS]
        return _large_cases(con, m)
    kinds = SINGULAR_KINDS if m.singular else KINDS
    if not have:
        return [_skipped(EIGH, kind, m, NOT_BUILT) for kind in KINDS[EIGH]] + [
            _skipped(step, kind, m, NOT_BUILT)
            for step in (CHOLESKY, SOLVE, INV)
            for kind in kinds[step]
        ]
    ref = reference(m)
    if not m.symmetric:
        out = [
            _skipped(step, kind, m, f"{m.note}; {UNSYMMETRIC}")
            for step in (EIGH, CHOLESKY)
            for kind in KINDS[step]
        ]
        return out + _solve_inv_cases(con, m, ref)
    out = _eigh_cases(con, m, ref)
    if m.singular:
        return out + _singular_cases(con, m, ref)
    got, why = attempt(lambda: cholesky(con, m.a))
    if why is not None:
        out += _refused(CHOLESKY, m, why)
    else:
        assert isinstance(got, np.ndarray)
        assert ref.norm2 is not None
        norm2 = _float(ref.norm2)
        out.append(
            _case(CHOLESKY, "residual", m, cholesky_residual(m.a, got, norm2), m.note)
        )
        out.append(_case(CHOLESKY, "factor", m, cholesky_factor(got, ref), m.note))
    return out + _solve_inv_cases(con, m, ref)


def refusal_cases(con: duckdb.DuckDBPyConnection, have: bool) -> list[dict]:
    """Return the cases of a matrix whose lower triangle differs: refused."""
    a = asymmetric()
    m = Matrix("asymmetric", "SPD of order 5, a[3][1] one ULP above a[1][3]", a)
    out = []
    for step, call in ((EIGH, eigh), (CHOLESKY, cholesky)):
        if not have:
            out.append(_skipped(step, "refusal", m, NOT_BUILT))
            continue
        _, why = attempt(lambda call=call: call(con, a))
        proper = why is not None and "(no Why:/Fix:)" not in why
        note = m.note + (f"; refused: {why}" if why else "; answered, not refused")
        out.append(_case(step, "refusal", m, (0.0 if proper else 1.0, "a", 1), note))
    return out


def cases() -> list[dict]:
    """Return the cases of the four functions."""
    have = built()
    con = duckdb.connect()
    out = []
    for m in matrices():
        out += matrix_cases(con, m, have)
    out += refusal_cases(con, have)
    con.close()
    return out
