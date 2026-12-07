# The parts of the checks: what a type or the commit hook runs, and no one types.
# The hook runs them on an export of the index, which has no .git, so they
# remember nothing and look at every file.

# How a check runs only when what it reads changed (tests set it on a scratch repository)
bare_checks := "uv run --no-project python -m validation._checks"
checks := "uv run --locked python -m validation._checks"

# Lint the Python and check its formatting
[private]
_lint-python:
    uv run --locked ruff check
    uv run --locked ruff format --check

# Lint the Markdown
[private]
_lint-markdown:
    uv run --locked rumdl check .

# Type-check with ty alone
[private]
_types:
    uv run --locked ty check

# Check the spelling of every file
[private]
_spelling:
    uv run --locked typos

# Locking reads sqlearn's version from its build backend, which is installed first.
# Check the lockfile
[private]
_lockfile: _tools-build
    uv lock --check

# buildifier's formatting alone, as the Bazel check's format step runs it, so a
# commit of a Bazel file is clean by the hook alone (ruling 12 of part 7a):
# over git's Bazel files in a checkout, every one of the export's (the hook's,
# which has no .git). Its lint is the Bazel check's.
# Check the Bazel files' formatting
[private]
_bazel-format:
    #!/usr/bin/env bash
    set -euo pipefail
    list=(find . -type f '(' -name BUILD.bazel -o -name '*.bzl' -o -name MODULE.bazel -o -name REPO.bazel ')' -print0)
    if [ -e .git ]; then
        list=(git ls-files -z -- ':(glob)**/BUILD.bazel' ':(glob)**/*.bzl' ':(glob)**/MODULE.bazel' ':(glob)**/REPO.bazel')
    fi
    if ! "${list[@]}" | xargs -0 -r buildifier --mode=check --lint=off; then
        echo "Fix: just fmt local bazel, then stage what it changed"
        exit 1
    fi

# Compare each docstring under src/, or in the files named, with its signature
# (pydoclint); DOC111, types written in the docstring, is numpydoc's own style
# and is not a finding
# Compare each docstring with its function's signature
[private]
[positional-arguments]
_docstring-args *files:
    #!/usr/bin/env bash
    set -uo pipefail
    [ $# -gt 0 ] || set -- src
    out=$(uv run --locked pydoclint "$@" 2>&1)
    rc=$?
    # 0 = clean, 1 = findings; anything else is pydoclint itself failing
    if [ $rc -gt 1 ]; then printf '%s\n' "$out"; exit $rc; fi
    # every line naming a DOC code other than DOC111 is a finding, printed under its file
    bad=$(printf '%s\n' "$out" | awk '/^src\// {f=$0} /DOC[0-9]+/ && !/DOC111/ {print f ": " $0}')
    if [ -n "$bad" ]; then printf '%s\n' "$bad"; exit 1; fi
    # a failure with no DOC line at all is an error, not a pass
    if [ $rc -eq 1 ] && ! grep -q 'DOC111' <<<"$out"; then printf '%s\n' "$out"; exit 1; fi

# The bindings' headers too; they build alone in the wheel's build as well.
# Build every header under engine/src alone, on the llvm-dev preset
[private]
_headers-alone:
    cd engine && cmake --preset llvm-dev
    cd engine && cmake --build --preset llvm-dev --target sq_headers_alone sq_headers_alone_bindings
    touch engine/build/llvm-dev/.sq-last-used

# Search the package for the development data's name
[private]
_devdata:
    #!/usr/bin/env bash
    set -euo pipefail
    rc=0
    found=$(grep -rn --include='*.py' devdata src/sqlearn) || rc=$?
    # 1 = no line found, the pass; 2 = grep itself failed, which is not a pass
    if [ $rc -gt 1 ]; then exit $rc; fi
    if [ $rc -eq 0 ]; then
        printf '%s\n' "$found"
        echo "src/ names devdata/, which never ships (ADR 0053): move what uses it out of src/."
        exit 1
    fi

# gitleaks over the directory when it has no .git (the hook's export), else over
# an export of this checkout's index: what a commit would hold.
# Search the files of the index for secrets
[private]
_secrets:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ ! -e .git ]; then
        gitleaks dir . --no-banner --no-color --redact --verbose --log-level warn
        exit
    fi
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    git checkout-index -a --prefix="$tmp/tree/"
    gitleaks dir "$tmp/tree" --no-banner --no-color --redact --verbose --log-level warn
