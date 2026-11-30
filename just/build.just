# Build the wheel, sqlearn with its DuckDB inside, into dist/, from the git checkout whose submodules sq_check_pins() reads, in a clean environment of its own (--no-config leaves out [tool.uv]'s no-build-isolation-package); the sdist is left to step 3's release work
[group('build')]
build-package:
    uv build --wheel --no-config

# Check a release wheel: its cp312-abi3 tag for macOS 27 arm64, manylinux_2_28 or Windows x64 and arm64, one _duckdb module, abi3audit, and sq.version() and DuckDB's extensions in an environment of its own (validation/_wheel.py)
[group('build')]
check-wheel wheel:
    uv run --locked --only-group test python -m validation._wheel {{ wheel }}

# Configure and build sqlearn's C++ groups and their test programs with a preset (dev, debug, release, profile, llvm-dev) into engine/build/<preset>
[group('build')]
build-engine preset="dev":
    cd engine && cmake --preset {{ preset }}
    cd engine && cmake --build --preset {{ preset }} --parallel
    touch engine/build/{{ preset }}/.sq-last-used

# Write src/sqlearn/_native.pyi from the built engine, with nanobind's stubgen (signatures only: a docstring stays on its function), formatted as ruff formats the package
[group('build')]
stubs:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    uv run --locked python -m nanobind.stubgen -q -D -m sqlearn._native -o "$tmp/raw.pyi"
    uv run --locked ruff format --stdin-filename src/sqlearn/_native.pyi < "$tmp/raw.pyi" > "$tmp/_native.pyi"
    mv "$tmp/_native.pyi" src/sqlearn/_native.pyi

# Write tests/public_api.txt, the public API one name a line; commit it with the reason the API changed (ADR 0003, 0067)
[group('build')]
api-snapshot:
    uv run --locked python tests/public_api.py

# Build the site, then run the doctests, warnings as errors; every page is read again (--fresh-env), since an incremental build repeats no warning of a page it did not reread
[group('docs')]
build-docs: _fetch-mathjax
    uv run --locked sphinx-build -W --keep-going --fresh-env -b html docs docs/_build/html
    uv run --locked sphinx-build -W --keep-going --fresh-env -b doctest docs docs/_build/doctest

# Build the site for GitHub Pages into `out`: the dev site (build-docs, its doctests included) under dev/, and the root's redirect to it (docs/_redirect); the site workflow publishes it
[group('docs')]
build-site out: build-docs
    rm -rf {{ out }}
    mkdir -p {{ out }}/dev
    cp -R docs/_build/html/. {{ out }}/dev/
    cp docs/_redirect/index.html {{ out }}/index.html
