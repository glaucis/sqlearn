# fetch: the pinned downloads, for what is not in uv.lock, not a submodule and
# not Bazel's (MathJax and Mull are its repositories, @sq_mathjax and @sq_mull,
# fetched when a target needs them).
#
#   just fetch local <inventories | all> [deep]
#
#   inventories  Python's and DuckDB's docs indexes, for the links in the docs
#
# fast skips what is there; deep downloads it again. The inventories change
# with the sites they index and have no digest. No option is read.
#
# A piece that skips says so only when it is the piece the command named
# (SQ_PIECE): run before another recipe, its skip is not that recipe's.

# Fetch what is named: inventories
[group('tasks')]
[positional-arguments]
fetch *words:
    @{{ command }} fetch "$@"

# Download Python's and DuckDB's intersphinx inventories into docs/_inventories
[private]
_fetch-inventories depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ {{ depth }} = fast ] && [ -f docs/_inventories/python.inv ] && [ -f docs/_inventories/duckdb.inv ]; then
        if [ "${SQ_PIECE:-}" = fetch-inventories ]; then echo "both inventories are there" > "$SQ_REPORT"; fi
        exit 0
    fi
    mkdir -p docs/_inventories
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    fetch() {
        curl --fail --location --silent --show-error --output "$tmp/$1.inv" "$2"
        uv run --locked python -m sphinx.ext.intersphinx "$tmp/$1.inv" >/dev/null
        mv "$tmp/$1.inv" "docs/_inventories/$1.inv"
    }
    fetch python https://docs.python.org/3/objects.inv
    fetch duckdb https://duckdb.org/docs/2.0/clients/python/reference/objects.inv
