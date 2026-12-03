# validate: whether sqlearn's numbers are right. A test asks whether the code
# behaves as written; a validation runner computes each result with sqlearn and
# compares it with an exact value and with the reference libraries, writing
# every case to a results file. A failed case blocks the merge (ADR 0016).
#
#   just validate local <area ...> [fast | deep | sweep]
#
# Its types are the areas of the library, one a runner (RUNNERS in
# validation/__main__.py; the old library's are in old_python/, never run):
#
#   gram    sqlearn_gram and sqlearn_gram_target against exact values
#   linalg  sqlearn_eigh, cholesky, solve and inv against mpmath at 50 digits
#
# fast reruns a runner when a file it imported or a C++ group it uses changed
# since it passed; deep and sweep rerun it whatever its records say. No option
# is read.

# Validate the areas named: gram, linalg
[group('tasks')]
[positional-arguments]
validate *words: _compiler-stamp
    @{{ command }} validate "$@"

# Where sqlearn_gram is not built (Windows, until #89), its cases are skipped
# and DuckDB's measured.
# Validate sqlearn_gram and sqlearn_gram_target against exact values
[private]
_validate-gram depth="fast":
    uv run --locked python -m validation {{ if depth == "fast" { "" } else { "--all" } }} validation.sqlearn.gram.validate_gram

# Where the linear algebra is not built (where LAPACK is not, until Linux's
# OpenBLAS has its LAPACK and Windows its port, #89), its cases are skipped.
# Validate sqlearn_eigh, cholesky, solve and inv against mpmath at 50 digits
[private]
_validate-linalg depth="fast":
    uv run --locked python -m validation {{ if depth == "fast" { "" } else { "--all" } }} validation.sqlearn.linalg.validate_linalg
