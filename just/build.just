# build: what produces output.
#
#   just [options] build local <type ...> [fast | deep]
#
#   engine   our own C++ and its test programs, no DuckDB: engine/build/<preset>/
#   module   the Python module, DuckDB with our C++: build/<tag>/, the environment
#   package  the wheel, then its checks and its licences: dist/
#   docs     the documentation site, its examples run as tests: docs/_build/
#   site     the same site laid out for GitHub Pages: the folder out= names
#   stubs    the type stubs, from the built engine: src/sqlearn/_native.pyi
#   api      the list of public names: tests/public_api.txt
#
# A wheel is never built without being checked. stubs and api write files that
# are committed, and site repeats docs, so `verify` leaves the three out: a
# proof changes none of your files, and `check local stubs` and the API's test
# say when one is out of date.
#
# docs and package remember a pass (package is built again when dist/ holds no
# wheel); the rest decide for themselves what to build again
# (Ninja, uv). deep builds from source: for the module that is DuckDB, minutes
# (ccache still answers for a file it compiled before); the wheel's build folder
# is the module's, which a `verify` at deep has built from nothing before it.
# Options: flavor= (engine: dev by default, a CMake preset until Bazel builds
# it), out= (site: _site by default).
# package and site are not proven on Windows (#89); every system has the rest.

# Build what is named: engine, module, package, docs, site, stubs, api
[group('tasks')]
[positional-arguments]
build *words: _compiler-stamp
    @{{ command }} build "$@"

# Build sqlearn's C++ and its test programs, in one flavour
[private]
[metadata('options=flavor')]
_build-engine depth="fast":
    @just --justfile '{{ justfile() }}' _engine-build "$SQ_FLAVOR" {{ if depth == "fast" { "" } else { "--clean-first" } }}

# uv builds it unasked the first time a command needs it, minutes with no word of
# explanation: this is the same build, asked for.
# Build the Python module, DuckDB with sqlearn's C++
[private]
_build-module depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ {{ depth }} = fast ]; then
        exec uv sync --locked
    fi
    # Its build folder first: with it there, Ninja would find DuckDB built.
    tag=$(uv run --no-project python -c 'import sys; print(sys.implementation.cache_tag)')
    rm -rf "build/${tag:?}"
    uv sync --locked --reinstall-package sqlearn

# In a clean environment of its own, from the git checkout whose submodules
# sq_check_pins() reads: --no-config leaves out [tool.uv]'s
# no-build-isolation-package. Then on Linux its tag and its trial, in the manylinux
# image (validation/_manylinux.py), and its checks (validation/_wheel.py): its tags,
# the one module inside, that it imports; and every library compiled in listed
# and allowed (validation/_licences.py). dist/ holds this wheel alone.
# Build the wheel, then check it and its licences
[private]
[metadata('memory')]
_build-package depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    # A skip must leave the wheel that passed: with none there, or another, it
    # is built. No environment is needed, so none is built for the answer.
    depth={{ depth }}
    if [ "$(git hash-object dist/*.whl 2>/dev/null)" != "$(cat dist/.checked 2>/dev/null)" ]; then depth=deep; fi
    ls dist/*.whl > /dev/null 2>&1 || depth=deep
    {{ bare_checks }} package "$depth"

# Build the documentation site and run its examples
[private]
[metadata('memory')]
_build-docs depth="fast":
    {{ checks }} docs {{ depth }}

# The dev site under dev/, and the root's redirect to it (docs/_redirect).
# Lay the site out for GitHub Pages
[private]
[metadata('by-hand', 'options=out')]
_build-site depth="fast": _site-pages _site-lay

# nanobind's stubgen, signatures only (a docstring stays on its function),
# formatted as ruff formats the package.
# Write the type stubs from the built engine
[private]
[metadata('by-hand')]
_build-stubs depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    uv run --locked python -m nanobind.stubgen -q -D -m sqlearn._native -o "$tmp/raw.pyi"
    uv run --locked ruff format --stdin-filename src/sqlearn/_native.pyi < "$tmp/raw.pyi" > "$tmp/_native.pyi"
    mv "$tmp/_native.pyi" src/sqlearn/_native.pyi

# Commit it with the reason the API changed (ADR 0003, 0067).
# Write the list of public names, one a line
[private]
[metadata('by-hand')]
_build-api depth="fast":
    uv run --locked python tests/public_api.py

# Ninja builds what changed; `flags` is --clean-first for everything.
# Configure and build a preset of the engine
[private]
[positional-arguments]
_engine-build preset *flags:
    #!/usr/bin/env bash
    set -euo pipefail
    preset="$1"
    shift
    if [[ ! "$preset" =~ ^[a-z][a-z0-9-]*$ ]]; then
        echo "flavor=$preset is not a preset of engine/CMakePresets.json." >&2
        echo "Fix: just flavor=dev ..." >&2
        exit 2
    fi
    cd engine
    cmake --preset "$preset"
    cmake --build --preset "$preset" --parallel "$@"
    touch "build/$preset/.sq-last-used"

# Every page is read again (--fresh-env): an incremental build repeats no warning
# of a page it did not reread.
# Build the site, then run its examples, warnings as errors
[private]
_site-pages: _fetch-mathjax
    uv run --locked sphinx-build -W --keep-going --fresh-env -b html docs docs/_build/html
    uv run --locked sphinx-build -W --keep-going --fresh-env -b doctest docs docs/_build/doctest

# Build the wheel, then run both its checks
[private]
_package-run:
    #!/usr/bin/env bash
    set -euo pipefail
    rm -f dist/*.whl dist/.checked
    # The image it is tried in first: without it the build would be for nothing.
    if [ "$(uname -s)" = Linux ]; then
        uv run --locked --only-group test python -m validation._manylinux --ready
    fi
    uv build --wheel --no-config
    first=0
    # On Linux it is tagged and tried in the manylinux image (ADR 0085), and what
    # passed takes its place in dist/. uname, as a test can fake it.
    if [ "$(uname -s)" = Linux ]; then
        uv run --locked --only-group test python -m validation._manylinux dist/*.whl || first=$?
    fi
    uv run --locked --only-group test python -m validation._wheel dist/*.whl || { code=$?; [ "$first" -ne 0 ] || first=$code; }
    if [ "{{ os() }}" = windows ]; then
        echo "licences: not checked on Windows yet (#89)"
    else
        uv run --locked --only-group test python -m validation._licences || { code=$?; [ "$first" -ne 0 ] || first=$code; }
    fi
    if [ "$first" -eq 0 ]; then git hash-object dist/*.whl > dist/.checked; fi
    exit "$first"

# The folder is emptied first, so only one the site made, or a new or an empty
# one inside the checkout, is taken (.sq-site marks it).
# Copy the built pages to the folder out= names
[private]
_site-lay:
    #!/usr/bin/env bash
    set -euo pipefail
    ok=1
    case "/$SQ_OUT/" in */../*|*/./*|//*) ok=0 ;; esac
    [ -n "$SQ_OUT" ] && [ ! -L "$SQ_OUT" ] || ok=0
    if [ "$ok" -eq 1 ] && [ -e "$SQ_OUT" ] && [ "$SQ_OUT" != _site ] && [ ! -e "$SQ_OUT/.sq-site" ]; then
        [ -d "$SQ_OUT" ] && [ -z "$(ls -A "$SQ_OUT")" ] || ok=0
    fi
    if [ "$ok" -eq 0 ] || [ -n "$(git ls-files -- "$SQ_OUT" | head -n 1)" ]; then
        echo "out=$SQ_OUT is not a folder the site may empty." >&2
        echo "Fix: just out=_site build local site, or a folder that is not there yet" >&2
        exit 2
    fi
    rm -rf "${SQ_OUT:?}"
    mkdir -p "$SQ_OUT/dev"
    touch "$SQ_OUT/.sq-site"
    cp -R docs/_build/html/. "$SQ_OUT/dev/"
    cp docs/_redirect/index.html "$SQ_OUT/index.html"
