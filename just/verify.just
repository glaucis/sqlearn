# Print the tree of HEAD when only the checks' own outputs differ from it, and nothing otherwise
[group('check')]
checkable-tree:
    #!/usr/bin/env bash
    set -euo pipefail
    # the checks' own outputs are never inputs (OUTPUTS in validation/_checks.py); any other change, Markdown included, is one
    skip=(':(exclude,glob)validation/**/*.results.json' ':(exclude)validation/tests.json' ':(exclude)validation/environment.json')
    if git diff --quiet HEAD -- . "${skip[@]}" &&
        [ -z "$(git ls-files --others --exclude-standard -- . "${skip[@]}")" ]; then
        git rev-parse 'HEAD^{tree}'
    fi

# Print the place the checks run in (Python, platform, machine), hashed: a tree passed in one place is checked again in another
[group('check')]
place:
    @{{ checks }} --place

# Remember a tree the checks passed on in a place, when both are still the checkable tree and today's place
[group('check')]
remember-tree tree place:
    #!/usr/bin/env bash
    set -euo pipefail
    j=(just --justfile '{{ justfile() }}')
    before="{{ tree }}"
    where="{{ place }}"
    file="$(git rev-parse --git-common-dir)/sqlearn-passed"
    if [ -z "$before" ] || [ "$before" != "$("${j[@]}" checkable-tree)" ]; then
        printf '\nNot remembered: a file other than an output of the checks differed from the last commit, or the commit changed, while the checks ran. Commit, then run this again.\n'
        exit 0
    fi
    if [ -z "$where" ] || [ "$where" != "$("${j[@]}" place)" ]; then
        printf '\nNot remembered: the place the checks run in (Python, platform, machine) changed while they ran. Run them again.\n'
        exit 0
    fi
    if ! grep -qx "$before $where" "$file" 2>/dev/null; then
        printf '%s %s\n' "$before" "$where" >> "$file"
        tail -n 50 "$file" > "$file.new" && mv "$file.new" "$file"
    fi
    printf '\nChecked tree %s: remembered.\n' "$before"

# Run every check on what changed since it passed (the instant ones, then each task), unless this tree already passed in this place; every one runs, a failing one included, and the first failure's code is the exit; then remember the tree and the place
[group('check')]
done:
    #!/usr/bin/env bash
    set -euo pipefail
    j=(just --justfile '{{ justfile() }}')
    # A compiler update rebuilds the module at the first uv run (its stamp is a cache key).
    "${j[@]}" compiler-stamp
    # Before anything uv runs: a stale lock would fail there with uv's error, not this check's.
    code=0
    "${j[@]}" check-lockfile || code=$?
    if [ "$code" -ne 0 ]; then exit "$code"; fi
    # The sweep's cadence: a warning only, which changes neither what runs nor the exit.
    "${j[@]}" sweep-stale || true
    # The stale build folders: a warning only, too.
    "${j[@]}" stores-stale || true
    tree="$("${j[@]}" checkable-tree)"
    place="$("${j[@]}" place)"
    if [ -n "$tree" ] && grep -qx "$tree $place" "$(git rev-parse --git-common-dir)/sqlearn-passed" 2>/dev/null; then
        echo "Tree $tree already passed: nothing to run."
        exit 0
    fi
    # every check runs whatever the others' exit, as each task's steps do, so one failure hides no other's findings
    first=0
    for check in check-no-devdata format lint links docstrings types tidy test sql validate docs; do
        code=0
        "${j[@]}" "$check" || code=$?
        if [ "$first" -eq 0 ]; then first=$code; fi
    done
    if [ "$first" -ne 0 ]; then exit "$first"; fi
    "${j[@]}" remember-tree "$tree" "$place"

# Run every check all through, whatever the records say (the steady-memory test in the floor's slow pass), then the audit of the groups' claims, the licence check, the Python tests on every Python (the floor's run with coverage and the hook tests), the sanitizers, the leak check of the release build, a minute of fuzzing, the C++ coverage gate and mutation testing: the release tier on this Mac, by hand before 1.0.0. Its three parts (verify-checks, verify-engine, verify-mutate) are the release workflow's macOS jobs; only verify remembers the tree
[group('check')]
verify:
    #!/usr/bin/env bash
    set -euo pipefail
    j=(just --justfile '{{ justfile() }}')
    # A compiler update rebuilds the module at the first uv run (its stamp is a cache key).
    "${j[@]}" compiler-stamp
    # Before anything uv runs: a stale lock would fail there with uv's error, not this check's.
    "${j[@]}" check-lockfile
    tree="$("${j[@]}" checkable-tree)"
    place="$("${j[@]}" place)"
    "${j[@]}" _verify-checks
    "${j[@]}" verify-engine verify-mutate
    "${j[@]}" remember-tree "$tree" "$place"

# The release tier's checks: the lockfile, every task in full (the C++ groups' tests for `test`), the audit of the groups' claims, the licence check, and the Python tests once on each Python, the floor's run with coverage and the hook tests (the release workflow's macos-checks job)
[group('check')]
verify-checks: compiler-stamp check-lockfile _verify-checks

# verify-checks after the lockfile check, which verify makes before it reads the tree
[private]
_verify-checks:
    #!/usr/bin/env bash
    set -euo pipefail
    j=(just --justfile '{{ justfile() }}')
    "${j[@]}" check-no-devdata
    for task in format lint links docstrings types tidy test sql validate docs; do
        # The Python tests run once, on the floor, in test-python-versions.
        if [ "$task" = test ]; then
            "${j[@]}" test-engine-changed dev --all
        else
            "${j[@]}" full "$task"
        fi
    done
    # After validate-all (full validate): the groups' claims, by coverage.
    "${j[@]}" audit-groups check-licences
    "${j[@]}" test-python-versions

# The release tier's C++ tools: the sanitizers, the leak check of the release build, a minute of fuzzing, the C++ coverage gate (the release workflow's macos-engine job)
[group('check')]
verify-engine:
    #!/usr/bin/env bash
    set -euo pipefail
    j=(just --justfile '{{ justfile() }}')
    "${j[@]}" sanitize leaks-engine
    "${j[@]}" fuzz 60
    "${j[@]}" coverage-engine

# The release tier's mutation testing (the release workflow's macos-mutate job)
[group('check')]
verify-mutate:
    just --justfile '{{ justfile() }}' mutate-engine

# The release tier on Linux (the release workflow's linux job): the C++ tests on the release build (GCC), then under AddressSanitizer and UndefinedBehaviorSanitizer (dev), ThreadSanitizer and LeakSanitizer (LLVM); then every Python test, the slow tier included, on one Python; every part runs, a failing one included, and the first failure's code is the exit. TypeSanitizer and Mull stay on macOS (#87; Mull's plugin is fetched for macOS)
[group('check')]
verify-linux: compiler-stamp check-lockfile
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    run just --justfile '{{ justfile() }}' test-engine release
    for preset in dev tsan lsan; do
        run uv run --locked python -m validation._ctest "$preset" --all
    done
    run uv run --locked pytest -m ""
    exit "$first"

# Build and test sqlearn's C++ groups with MSVC on a Windows runner (docs/specs/windows.md §4.3): the release, debug and dev presets, each one even when another fails, exiting with the first failure's code; each build goes on past a failed file (ninja -k 0), so one run names every file MSVC refuses
[group('release')]
verify-windows-engine: compiler-stamp
    #!/usr/bin/env bash
    set -euo pipefail
    head -n 1 engine/.compiler-stamp
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    for preset in release debug dev; do
        echo "::group::$preset"
        run cmake -S engine --preset "$preset"
        run cmake --build engine/build/"$preset" --parallel -- -k 0
        run ctest --test-dir engine/build/"$preset" --output-on-failure
        echo "::endgroup::"
    done
    exit "$first"

# Build and test sqlearn on a Windows runner (docs/specs/windows.md §4.3, §4.8): sqlearn's C++ groups with MSVC (verify-windows-engine), then the Python tests against the module uv built with MSVC, every one even when another fails, exiting with the first failure's code
[group('release')]
verify-windows: compiler-stamp check-lockfile
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    run just --justfile '{{ justfile() }}' verify-windows-engine
    run uv run --locked pytest -m ""
    exit "$first"
