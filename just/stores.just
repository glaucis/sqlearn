# Print the Mac's stores (caches and build folders) with their sizes, ages and cleaners (docs/architecture/stores.md)
[group('maintain')]
stores:
    @uv run --locked python -m validation._stores

# Remove the stale folders (another Python's wheel build under build/; an engine/build folder or an environment in .venvs/ unused for more than 14 days), then print the folder, count and size of uv's cached sqlearn builds, which it does not remove: no recipe does (#93), and it runs no uv cache command that changes the cache or waits for its lock, since one would wait for the lock this uv run holds (it only asks uv cache dir where the cache is); each folder removed is rebuilt by its recipe (docs/architecture/stores.md)
[group('maintain')]
clean-stale:
    @uv run --locked python -m validation._stores --clean-stale

# Print the stale folders and the fix when there are any; removes nothing
[group('maintain')]
stores-stale:
    @uv run --locked python -m validation._stores --stale

# Remove the build folders, build output, the matrix environments and tool caches (the next build is a cold one: minutes for DuckDB)
[group('maintain')]
clean:
    rm -rf build engine/build dist docs/_build docs/_static/mathjax
    rm -rf .venvs .ruff_cache .mypy_cache .rumdl_cache .coverage .coverage.* htmlcov

# Delete the GitHub Actions caches no rule keeps (an earlier hash, a partial beside a full one, another ref's, a retired kind), print the unowned ones, and fail above 8 GB left (docs/specs/archived/actions-and-caches.md §4.2); needs `gh`
[group('release')]
clean-github-caches:
    @uv run --no-project python -m validation._github_caches
