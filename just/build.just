# build: what produces output.
#
#   just [options] build local <type ...> [fast | deep]
#
#   engine    our own C++ and its test programs, no DuckDB, by Bazel in a flavour
#   module    the Python module, DuckDB with our C++, Bazel's: build/module/, .venv's
#   package   the wheel, by Bazel after its tests and its licences: dist/
#   docs      the documentation site, its examples run as tests: //:docs_test
#   site      the same site laid out for GitHub Pages: the folder out= names
#   stubs     the type stubs, from the built engine: src/sqlearn/_native.pyi
#   api       the list of public names: tests/public_api.txt
#   results   the validation's results, from .venv: validation/**/*.results.json
#   database  clangd's compile database, Bazel's: compile_commands.json
#
# A wheel is never built without being checked. stubs, api and results write
# files that are committed, site and database files of yours, so `verify`
# leaves the five out: a proof changes none of your files, and `check local
# stubs`, the API's test and `validate local <area>` say when one is out of
# date.
#
# Bazel decides what to build or test again (its caches remember); deep reruns
# the tests of docs and package, and empties build/module/ once the module is
# built (Bazel's caches still answer). package is the full tier's: `verify`
# builds it at deep alone.
# Options: flavor= (engine: dev by default, a config of .bazelrc), out= (site:
# _site by default).
# package, site and database are not built on Windows (#89), nor docs and the
# results, whose checks do not run there; every system has the rest.

# Build what is named: engine, module, package, docs, site, stubs, api, results, database
[group('tasks')]
[positional-arguments]
build *words:
    @{{ command }} build "$@"

# What `test local engine` tests (validation/_bazel.py's CXX, full.sh's), built
# and not run, so never the sanitized DuckDB a bare `bazel build //engine/...`
# builds on macOS.
# Build sqlearn's C++ and its test programs, in one flavour
[private]
[metadata('bazel', 'options=flavor')]
_build-engine depth="fast":
    {{ bazel_type }} build engine {{ depth }}

# uv sync installs sqlearn editable and compiles nothing (engine/backend/): its
# path file names src/, then build/module/, which this fills from Bazel's site
# (//engine/module:site, the module always in release) and the module's map,
# which the crash report reads there (validation/_module.py). A file whose
# bytes did not change is not copied again; deep empties the folder once the
# module is built, so a failed build leaves .venv the module it had.
# Bazel is handed the proved Xcode, as every Bazel command of just is.
# Build the Python module, DuckDB with sqlearn's C++, and put it into .venv
[private]
_build-module depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    bazel="${SQ_BAZEL:-tools/bin/bazel}"
    developer=$(uv run --no-project python -c 'from validation import _tools; print(_tools.developer_dir() or "")')
    if [ -n "$developer" ]; then export DEVELOPER_DIR="$developer"; fi
    "$bazel" build //engine/module:site //engine/module:_duckdb.map
    files=$("$bazel" cquery --output=files '//engine/module:site + //engine/module:_duckdb.map')
    root=$("$bazel" info execution_root)
    site=$(grep '/site$' <<<"$files")
    map=$(grep '/_duckdb\.map$' <<<"$files")
    if [ {{ depth }} != fast ]; then rm -rf build/module; fi
    uv run --no-project python -m validation._module "$root/$site" "$root/$map" build/module

# The wheel's tests (engine/wheel/BUILD.bazel: what it holds, its METADATA,
# validation/_wheel.py's check installed without uv, on Linux its ELF and its
# tag) and the licence check of Bazel's graph (validation/_licences.py); then
# the wheel Bazel packed, unstamped (0+unknown: only the release stamps its
# version), into dist/, and on Linux tried in the manylinux image
# (validation/_manylinux.py), asked for first. dist/ holds this wheel alone,
# and dist/.checked its hash once all of it passed.
# Build the wheel, then check it and its licences
[private]
[metadata('full', 'systems=macos linux')]
_build-package depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    bazel="${SQ_BAZEL:-tools/bin/bazel}"
    developer=$(uv run --no-project python -c 'from validation import _tools; print(_tools.developer_dir() or "")')
    if [ -n "$developer" ]; then export DEVELOPER_DIR="$developer"; fi
    rm -f dist/*.whl dist/.checked
    # uname, as a test can fake it.
    linux=$([ "$(uname -s)" = Linux ] && echo 1 || echo 0)
    if [ "$linux" = 1 ]; then
        uv run --locked --only-group test python -m validation._manylinux --ready
    fi
    "$bazel" test --test_output=errors {{ if depth == "fast" { "" } else { "--nocache_test_results" } }} //engine/wheel:all //tests/validation:test__licences
    wheel=$("$bazel" cquery --output=files //engine/wheel:wheel)
    root=$("$bazel" info execution_root)
    mkdir -p dist
    cp "$root/$wheel" dist/
    chmod u+w dist/*.whl
    if [ "$linux" = 1 ]; then
        uv run --locked --only-group test python -m validation._manylinux --tried dist/*.whl
    fi
    git hash-object dist/*.whl > dist/.checked

# //:docs_test: Sphinx's html builder, then its doctest builder, warnings as
# errors, every page read again, from a copy of docs/ and src/ on Bazel's
# module, MathJax placed.
# Build the documentation site and run its examples
[private]
[metadata('bazel', 'systems=macos linux')]
_build-docs depth="fast":
    {{ bazel_type }} build docs {{ depth }}

# The dev site under dev/, written by //:site (Sphinx's html builder from
# //:docs_test's copy, warnings as errors, MathJax placed: the doctests are
# build docs'), and the root's redirect to it (docs/_redirect).
# Lay the site out for GitHub Pages
[private]
[metadata('by-hand', 'options=out', 'systems=macos linux')]
_build-site depth="fast": _site-lay
    #!/usr/bin/env bash
    set -euo pipefail
    bazel="${SQ_BAZEL:-tools/bin/bazel}"
    developer=$(uv run --no-project python -c 'from validation import _tools; print(_tools.developer_dir() or "")')
    if [ -n "$developer" ]; then export DEVELOPER_DIR="$developer"; fi
    "$bazel" run //:site -- --out "$PWD/$SQ_OUT/dev"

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

# Every runner of validation/__main__.py's RUNNERS in .venv, on the module just
# placed there and Accelerate's numpy on macOS, as the committed results always
# were (`validate local <area>` is Bazel's gate, which writes nothing). Fails
# on a failed case; the files are written all the same: commit them only when
# it passed.
# Write the validation's results and environment.json into the tree
[private]
[metadata('by-hand', 'systems=macos linux')]
_build-results depth="fast": (_build-module depth)
    uv run --locked python -m validation --write

# clangd's database (.clangd), at the checkout's root: one entry a unit of the
# clang-tidy tests, from Bazel's own compile lines, on macOS's default
# toolchain (//engine/bazel:compile_commands).
# Write clangd's compile database
[private]
[metadata('by-hand', 'systems=macos')]
_build-database depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    bazel="${SQ_BAZEL:-tools/bin/bazel}"
    developer=$(uv run --no-project python -c 'from validation import _tools; print(_tools.developer_dir() or "")')
    if [ -n "$developer" ]; then export DEVELOPER_DIR="$developer"; fi
    "$bazel" run //engine/bazel:compile_commands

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

# The folder is emptied first, so only one the site made, or a new or an empty
# one inside the checkout, is taken (.sq-site marks it); dev/ is left empty for
# //:site's pages.
# Check, empty and mark the folder out= names, and put the redirect in it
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
    cp docs/_redirect/index.html "$SQ_OUT/index.html"
