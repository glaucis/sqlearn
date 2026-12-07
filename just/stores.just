# clean: what removes caches and build folders. Every store, with its owner and
# its bound, is on docs/architecture/stores.md (ADR 0082).
#
#   just [dry=yes] clean local <type ...>
#
#   stale   the build folders and environments not used for 14 days, another
#           Python's wheel build, uv's older built copies of sqlearn, and
#           the checks' copies (sq-check-*) left in the temporary folder for
#           a day
#   builds  every build folder and tool cache: the next build is a cold one,
#           minutes for DuckDB
#   caches  the GitHub Actions caches no rule keeps; needs gh, signed in
#
# No type remembers anything and the depth makes no difference. dry=yes shows
# what stale would remove and removes nothing. caches acts on GitHub, for every
# system; the rest act here. No option else is read.
#
# uv keeps one built copy of sqlearn for every commit built. A `verify` that
# passes leaves the newest alone; until then at most ten stay, the failed ones
# being those that are being fixed.

# Remove what is named: stale, builds, caches
[group('tasks')]
[positional-arguments]
clean *words:
    @{{ command }} clean "$@"

# Each folder removed is rebuilt by its recipe, and a recipe that uses one marks
# it (.sq-last-used). It runs no uv cache command that takes the cache's lock:
# the uv run around it holds that lock, and it would wait for itself (#93).
# Remove the folders not used for 14 days, uv's older copies of sqlearn, the checks' day-old copies
[private]
_clean-stale depth="fast":
    @uv run --locked python -m validation._stores --clean-stale

# Remove every build folder and tool cache
[private]
_clean-builds depth="fast":
    rm -rf build engine/build dist docs/_build docs/_static/mathjax
    rm -rf .venvs .ruff_cache .mypy_cache .rumdl_cache .coverage .coverage.* htmlcov

# What a newer one replaced, another ref's, a retired kind
# (docs/specs/archived/github-actions.md §6.5). It prints the caches no rule
# knows, and fails above 8 GB left.
# Delete the GitHub Actions caches no rule keeps
[private]
_clean-caches depth="fast":
    @uv run --no-project python -m validation._github_caches

# Print every cache and build folder with its size, its age and its cleaner
[group('plain')]
stores:
    @uv run --locked python -m validation._stores
