# verify: everything. Every check, every test, every area validated, every build.
#
#   just verify local           each piece runs only if what it reads changed
#   just verify local deep      nothing skipped, every Python: the release proof
#   just verify local sweep     the same, and it proves the skipping: a piece
#                               that fast would have skipped and that fails is
#                               a hole, and fails the sweep; the audit of the
#                               groups' claims ends it
#
# It takes a place and a depth, and no type. It runs `check`, `test`, `validate`
# and `build`, each with all its types but those a hand asks for; never `fmt`,
# since a proof changes no file, nor `bench` (ADR 0072). The full tier's types
# (test sanitize, leaks, fuzz, mutate, coverage) are rows of
# engine/bazel/full.sh, fast taking Bazel's cached results, deep rerunning
# every test. A committed tree that
# passed is remembered with its place (Python, platform, machine, tools), so fast runs
# nothing again there; deep and sweep always run.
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
pre-commit: _prove _lint-python _types _lint-markdown _spelling _docstring-args _devdata _lockfile _secrets
