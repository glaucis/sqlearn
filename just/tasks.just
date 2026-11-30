# Rerun each validation runner whose imported files changed since a passed run
[group('test')]
validate:
    uv run --locked python -m validation

# Rerun every validation runner, recorded or not (at a release)
[group('test')]
validate-all:
    uv run --locked python -m validation --all

# How a task runs only when its inputs changed (the tasks' tests set it on a scratch repository)
checks := "uv run --locked python -m validation._checks"

# Check the formatting of the Python, Markdown, C++ and CMake files changed since a passed run
[group('check')]
format:
    {{ checks }} format

# Lint the Python, the spelling and the Markdown of the files changed since a passed run
[group('check')]
lint:
    {{ checks }} lint

# Check that every relative link and related: path in the tracked Markdown names a file (tests/docs/test_links.py), when a Markdown file changed since a passed run
[group('check')]
links:
    {{ checks }} links

# Validate the docstrings of the files under src/ changed since a passed run (numpydoc, pydoclint)
[group('check')]
docstrings:
    {{ checks }} docstrings

# Type-check with ty, then mypy strict, when a Python file changed since a passed run
[group('check')]
types:
    {{ checks }} types

# Run the tests that changed since a passed run: the C++ groups whose program changed (dev), then each Python test set whose identity changed (validation/_pytest_sets.py: the tooling tests, each group's, the unclaimed ones), its fast tests in parallel, the serial ones, the slow tier; tests.json is merged. Like done, it writes the compiler stamp first, so a compiler update rebuilds the module before anything is checked
[group('test')]
test: compiler-stamp
    {{ checks }} test

# Run the sqlearn extension's SQL tests (just test-sql) when the extension, our C++, the runner's build, DuckDB's pin or the compiler changed since a passed run
[group('test')]
sql:
    {{ checks }} sql

# Run clang-tidy, include-what-you-use and the headers-alone build when our C++, its settings or the submodules changed since a passed run, or one of the tools was upgraded
[group('check')]
tidy:
    {{ checks }} tidy

# Build the site and run its doctests when docs/, src/ or examples/ changed since a passed run
[group('docs')]
docs:
    {{ checks }} docs

# Run one check all through, whatever its record says, and record its pass (validation/_checks.py); `validate` runs every runner (validate-all), its records being its own. Like done, it writes the compiler stamp first, so a compiler update rebuilds the module before anything is checked
[group('check')]
full task: compiler-stamp
    #!/usr/bin/env bash
    set -euo pipefail
    if [ "{{ task }}" = validate ]; then
        exec "{{ just_executable() }}" --justfile "{{ justfile() }}" validate-all
    fi
    {{ checks }} "{{ task }}" --all

# Print, for each check, whether `just done` would run it and why; runs no check. Like done, it writes the compiler stamp first, so a compiler update rebuilds the module before anything is read
[group('check')]
affected: compiler-stamp
    uv run --locked python -m validation._affected

# Run every check of just done in full and compare with what the selection chose; minutes to an hour, no benchmark. A check the selection called unchanged that fails is a missed rerun (exit 1); a pass is remembered with its date (validation/_sweep.py). Like done, it writes the compiler stamp first, so a compiler update rebuilds the module before anything is checked
[group('check')]
sweep: compiler-stamp
    uv run --locked python -m validation._sweep

# Print a warning when the last passed sweep is older than its cadence (CADENCE_DAYS in validation/_sweep.py) or missing; runs nothing
[group('check')]
sweep-stale:
    @uv run --locked python -m validation._sweep --stale
