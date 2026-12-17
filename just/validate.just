# validate: whether sqlearn's numbers are right. A test asks whether the code
# behaves as written; a validation runner computes each result with sqlearn and
# compares it with an exact value and with the reference libraries. A failed
# case blocks the merge (ADR 0016).
#
#   just validate local <area ...> [fast | deep | sweep]
#
# Its types are the areas of the library, one a runner (RUNNERS in
# validation/__main__.py; the old library's are in old_python/, never run),
# each Bazel's test //validation:validate_<area>_test:
#
#   gram    sqlearn_gram and sqlearn_gram_target against exact values
#   linalg  sqlearn_eigh, cholesky, solve and inv against mpmath at 50 digits
#   agg     the aggregates of sq.agg (count, distinct, max, maxabs, mean, min,
#           range) against exact values, numpy and DuckDB's avg beside them
#   dist    the 32 distribution functions within 4 ULPs of mpmath's committed
#           references (validation/sqlearn/dist/), the open list aside
#   preprocessing  the preprocessing steps (sq.scale.standard so far)
#           against exact values, scikit-learn and numpy
#
# fast reruns a runner when what it reads changed since it passed (Bazel's
# cache: the module, validation/, the lock's packages); deep and sweep rerun it
# whatever. It writes nothing into the tree: `just build local results` writes
# the committed results, from .venv. No option is read. Not on Windows, where
# no check runs.

# Validate the areas named: gram, linalg, dist, agg, preprocessing
[group('tasks')]
[positional-arguments]
validate *words:
    @{{ command }} validate "$@"

# Validate sqlearn_gram and sqlearn_gram_target against exact values
[private]
[metadata('bazel', 'systems=macos linux')]
_validate-gram depth="fast":
    {{ bazel_type }} validate gram {{ depth }}

# Validate sqlearn_eigh, cholesky, solve and inv against mpmath at 50 digits
[private]
[metadata('bazel', 'systems=macos linux')]
_validate-linalg depth="fast":
    {{ bazel_type }} validate linalg {{ depth }}

# Validate the 32 distribution functions within 4 ULPs of mpmath
[private]
[metadata('bazel', 'systems=macos linux')]
_validate-dist depth="fast":
    {{ bazel_type }} validate dist {{ depth }}

# Validate the aggregates of sq.agg against exact values
[private]
[metadata('bazel', 'systems=macos linux')]
_validate-agg depth="fast":
    {{ bazel_type }} validate agg {{ depth }}

# Validate the preprocessing steps against exact values and scikit-learn
[private]
[metadata('bazel', 'systems=macos linux')]
_validate-preprocessing depth="fast":
    {{ bazel_type }} validate preprocessing {{ depth }}
