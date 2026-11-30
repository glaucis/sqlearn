# run: the two of `just runner` that read the places' table
# (validation/_places.py). They need Python alone (--no-project): a runner has
# built nothing yet.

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
