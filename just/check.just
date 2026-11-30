# Lint and check the formatting of the Python
[group('check')]
lint-python:
    uv run --locked ruff check
    uv run --locked ruff format --check

# Type-check with ty
[group('check')]
check-types:
    uv run --locked ty check

# Type-check src/ with mypy, strict
[group('check')]
check-types-mypy:
    uv run --locked mypy

# Lint the Markdown
[group('check')]
lint-markdown:
    uv run --locked rumdl check .

# Check the spelling
[group('check')]
check-spelling:
    uv run --locked typos

# Check that uv.lock matches pyproject.toml
[group('check')]
check-lockfile: build-tools
    uv lock --check

# Validate the docstrings under src/ with numpydoc
[group('check')]
check-docstrings:
    uv run --locked numpydoc lint $(git ls-files 'src/*.py')

# Compare each docstring under src/, or in the files named, with its signature (pydoclint); DOC111, types written in the docstring, is numpydoc's own style and is not a finding
[group('check')]
[positional-arguments]
check-docstring-args *files:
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

# Run clang-tidy, with the Clang static analyser, over our C++ (engine/.clang-tidy, every finding an error), from one compile database of the llvm-dev, release and wheel builds (validation/_tidy.py)
[group('check')]
tidy-engine:
    uv run --locked python -m validation._tidy tidy

# Run include-what-you-use over our C++ and headers, from the same compile database as tidy-engine, with engine/iwyu.imp's mappings
[group('check')]
iwyu-engine:
    uv run --locked python -m validation._tidy iwyu

# Build every header under engine/src alone (engine/cmake/headers_alone.cmake) on the llvm-dev preset, the bindings' headers included (they build alone in the wheel's build too)
[group('check')]
headers-alone:
    cd engine && cmake --preset llvm-dev
    cd engine && cmake --build --preset llvm-dev --target sq_headers_alone sq_headers_alone_bindings
    touch engine/build/llvm-dev/.sq-last-used

# Check that src/sqlearn/_native.pyi is what `just stubs` writes from the built engine
[group('check')]
check-stubs:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    uv run --locked python -m nanobind.stubgen -q -D -m sqlearn._native -o "$tmp/raw.pyi"
    uv run --locked ruff format --stdin-filename src/sqlearn/_native.pyi < "$tmp/raw.pyi" > "$tmp/_native.pyi"
    if ! diff -u src/sqlearn/_native.pyi "$tmp/_native.pyi"; then
        echo "src/sqlearn/_native.pyi differs from the engine's stubs."
        echo "Fix: just stubs"
        exit 1
    fi

# Refuse "devdata" in any module of the package (ADR 0053), on every commit
[group('check')]
check-no-devdata:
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

# Run the checks that run on every commit
[group('check')]
check: lint-python check-types lint-markdown check-spelling check-docstring-args check-no-devdata

# Refuse a secret (a key, a token, a password) in the files a commit holds: gitleaks over the directory when it has no .git (the hook's export of the index), else over an export of this checkout's index
[group('check')]
check-secrets:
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

# Check THIRD_PARTY.md and NOTICE against the wheel's last build: every library compiled in listed, every licence one ADR 0066 allows, numpy's too (validation/_licences.py); `just test` runs it as a test, since the hook's export has no build
[group('check')]
check-licences:
    uv run --locked python -m validation._licences

# Run what the pre-commit hook runs
[group('check')]
pre-commit: check check-lockfile check-secrets
