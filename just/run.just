# run: those of `just runner` that are Python, the places' table
# (validation/_places.py) and a run of bazel.yml (validation/_bazel_runs.py).
# They need Python alone (--no-project): a runner has built nothing yet.

# Write a place's environment into the job's (validation/_places.py)
[private]
[positional-arguments]
_runner-env place:
    @uv run --no-project python -m validation._places env "$1"

# A run of bazel.yml: the labels of the types it was given (select), its
# tests and its table from the build events, the cache entry's two paths
# listed or changed, the disk cache trimmed (validation/_bazel_runs.py)
[private]
[positional-arguments]
_runner-bazel *args:
    @uv run --no-project python -m validation._bazel_runs "$@"
