# run: those of `just runner` that are Python, the places' table
# (validation/_places.py) and the cache's stores. They need Python alone
# (--no-project): a runner has built nothing yet.

# Write a place's environment into the job's (validation/_places.py)
[private]
[positional-arguments]
_runner-env place:
    @uv run --no-project python -m validation._runner env "$1"

# Run a command or a machine's stages, as the workflow's environment says
[private]
[positional-arguments]
_runner-run rows:
    @uv run --no-project python -m validation._runner run "$1"

# Write the machines and the wheels of the places named, an assembly's matrix
[private]
[positional-arguments]
_runner-matrix places:
    @uv run --no-project python -m validation._runner matrix "$1"

# Write the row of a job that is no command, the wheel's
[private]
[positional-arguments]
_runner-row rows:
    @uv run --no-project python -m validation._runner row "$1"

# Tell ccache its two stores, or trim sqlearn's (validation/_build_cache.py)
[private]
[positional-arguments]
_runner-stores what:
    @uv run --no-project python -m validation._build_cache "$1"

# A run of bazel.yml: the labels of the types it was given (select), its
# tests and its table from the build events, the cache entry's three paths
# listed, changed or pruned, today's tests (validation/_bazel_runs.py)
[private]
[positional-arguments]
_runner-bazel *args:
    @uv run --no-project python -m validation._bazel_runs "$@"
