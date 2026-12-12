# verify: everything. Every check, every test, every area validated, every build.
#
#   just verify local           the by-change tier: every test but the full
#                               tier's, in one Bazel run, Bazel's cached
#                               results taken, with the plain checks and
#                               build module beside it
#   just verify local deep      the full tier: every row of
#                               engine/bazel/full.sh --place <this place>,
#                               every test afresh, with the plain checks,
#                               build module and build package beside it
#   just verify local sweep     fast, then deep, and it fails naming each test
#                               that passed from the cache and fails afresh: a
#                               missed rerun, an input it does not declare
#   just dry=yes verify local   asks Bazel which tests are out of date
#                               (--check_tests_up_to_date), lists them, and runs
#                               nothing; at deep, every test would run. The
#                               analysis is proved first (--nobuild): Bazel
#                               answers 1 to a test out of date and to a
#                               broken BUILD file alike
#
# It takes a place and a depth, and no type, nor any option: each one given is
# said to change nothing. It runs `check`, `test`, `validate` and `build`, every
# type but those a hand asks for (they write a committed file, or one of
# yours); never `fmt`, since a proof changes no file, nor `bench` (ADR 0072).
# The by-change tier is every test less those tagged full, so the tests of no
# type (the module's, DuckDB's own package's, the SQL runner's, the root's, the
# runners') run too, in a row of their own. A type whose every target is the
# full tier's (test sanitize, leaks, fuzz, mutate, coverage: full.sh's rows;
# build package) runs at deep alone. The plain checks (lockfile, secrets,
# commits, attribution, leftovers, files, vulnerabilities) have no cache and
# run each time; vulnerabilities asks the network. The lockfile is checked
# first, and a stale one stops it there; one that passed is check lockfile's
# row, not run again. Nothing is remembered but by Bazel.
#
# pre-commit is the hook's: the quick checks, on the files going into a commit.

# Run everything, at a depth
[group('tasks')]
[positional-arguments]
verify *words:
    @{{ command }} verify "$@"

# A command proves the tools itself; the hook's checks are no command. Windows
# keeps its own tools (ADR 0084).
# Prove the tools, unless the command did
[private]
_prove:
    @[ "{{ os() }}" = windows ] || uv run --no-project python -m validation._tools

# What the commit hook runs: the quick checks, on the files going into the commit
[group('plain')]
pre-commit: _prove _lint-python _types _lint-markdown _spelling _docstring-args _devdata _lockfile _bazel-format _secrets
