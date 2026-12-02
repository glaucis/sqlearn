# check: what reads files and changes none. It reports, and fails.
#
#   just check local <type ...> [fast | deep | sweep]
#
# A type is what is checked, not the tool that checks it, since a check like
# spelling covers every language at once:
#
#   format           every file is already formatted (ruff, rumdl, clang-format, gersemi)
#   lint             the lint rules of the Python and the Markdown (ruff, rumdl)
#   spelling         the spelling, in every file (typos)
#   typing           the Python type annotations (ty, then mypy strict)
#   docstrings       each docstring against its function (numpydoc, pydoclint)
#   analysis         the C++, for bugs and bad patterns (clang-tidy, the static analyser)
#   includes         each C++ file includes what it uses (include-what-you-use)
#   headers          every C++ header builds by itself
#   links            every link in the Markdown names a file
#   libraries        every library pulled in has a verdict on docs/architecture/libraries.md
#   lockfile         uv.lock matches pyproject.toml
#   secrets          no key, token or password is in the files of a commit (gitleaks)
#   devdata          the package never names the development data
#   stubs            the type stubs match the built engine
#   commits          each new commit's message has the project's form (commitlint)
#   attribution      no new commit carries an attribution line
#   workflows        GitHub's workflow files (actionlint, zizmor)
#   leftovers        no debugging session's log line was left in
#   files            no conflict marker, large file, .DS_Store or stray whitespace
#   vulnerabilities  every locked dependency against the public lists (uv audit)
#
# The first ten remember what passed (validation/_checks.py): fast skips them
# while what they read is byte for byte that of their last pass, and the first
# five of those with files of their own look at the changed files alone. The
# rest take a moment and run each time. No option is read. analysis, includes
# and headers build, and need LLVM and include-what-you-use; every system has
# the rest. commits and attribution read the commits origin/main does not have.
# vulnerabilities asks the network, and is the only type that does.

# Check what is named: format, lint, spelling, typing, docstrings, ... (just check local lists them)
[group('tasks')]
[positional-arguments]
check *words: _compiler-stamp
    @{{ command }} check "$@"

# Check that every file is formatted
[private]
[metadata('memory')]
_check-format depth="fast":
    {{ checks }} format {{ depth }}

# ruff's rules on the Python, rumdl's on the Markdown.
# Lint the Python and the Markdown
[private]
[metadata('memory')]
_check-lint depth="fast":
    {{ checks }} lint {{ depth }}

# Check the spelling, in every file
[private]
[metadata('memory')]
_check-spelling depth="fast":
    {{ checks }} spelling {{ depth }}

# ty is fast and answers first; mypy, strict, is the second opinion on src/.
# Check the Python type annotations
[private]
[metadata('memory')]
_check-typing depth="fast":
    {{ checks }} typing {{ depth }}

# numpydoc reads a docstring's sections; pydoclint compares it with the
# function's signature (_docstring-args).
# Check each docstring against its function
[private]
[metadata('memory')]
_check-docstrings depth="fast":
    {{ checks }} docstrings {{ depth }}

# clang-tidy with Clang's static analyser (engine/.clang-tidy, every finding an
# error), from one compile database of the llvm-dev, release and wheel builds
# (validation/_tidy.py), then the layering of the groups.
# Analyse the C++, for bugs and bad patterns
[private]
[metadata('memory')]
[metadata('systems=macos linux')]
_check-analysis depth="fast":
    {{ checks }} analysis {{ depth }}

# The same compile database as the analysis, with engine/iwyu.imp's mappings.
# Check that each C++ file includes what it uses
[private]
[metadata('memory')]
[metadata('systems=macos')]
_check-includes depth="fast":
    {{ checks }} includes {{ depth }}

# Build every C++ header by itself
[private]
[metadata('memory')]
[metadata('systems=macos linux')]
_check-headers depth="fast":
    {{ checks }} headers {{ depth }}

# Every relative link and every related: path (tests/docs/test_links.py).
# Check that every link in the Markdown names a file
[private]
[metadata('memory')]
_check-links depth="fast":
    {{ checks }} links {{ depth }}

# The libraries the repository pulls in against the page that reviews them.
# Check that every library pulled in has a verdict
[private]
[metadata('memory')]
_check-libraries depth="fast":
    {{ checks }} libraries {{ depth }}

# Check that uv.lock matches pyproject.toml
[private]
_check-lockfile depth="fast":
    @just --justfile '{{ justfile() }}' _lockfile

# Refuse a secret in the files a commit holds
[private]
_check-secrets depth="fast":
    @just --justfile '{{ justfile() }}' _secrets

# Refuse the development data's name in the package (ADR 0053)
[private]
_check-devdata depth="fast":
    @just --justfile '{{ justfile() }}' _devdata

# The stubs are written by `just build local stubs` and committed; this writes
# them afresh beside and compares.
# Check that the type stubs match the built engine
[private]
_check-stubs depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    uv run --locked python -m nanobind.stubgen -q -D -m sqlearn._native -o "$tmp/raw.pyi"
    uv run --locked ruff format --stdin-filename src/sqlearn/_native.pyi < "$tmp/raw.pyi" > "$tmp/_native.pyi"
    if ! diff -u src/sqlearn/_native.pyi "$tmp/_native.pyi"; then
        echo "src/sqlearn/_native.pyi differs from the engine's stubs."
        echo "Fix: just build local stubs"
        exit 1
    fi

# Check the form of each new commit's message
[private]
_check-commits depth="fast":
    uv run --no-project python -m validation._hygiene commits

# Check that no new commit carries an attribution line
[private]
_check-attribution depth="fast":
    uv run --no-project python -m validation._hygiene attribution

# Check GitHub's workflow files, for mistakes and weaknesses
[private]
_check-workflows depth="fast":
    uv run --no-project python -m validation._hygiene workflows

# Check that no debugging session's log line was left in
[private]
_check-leftovers depth="fast":
    uv run --no-project python -m validation._hygiene leftovers

# Check for conflict markers, large files and stray whitespace
[private]
_check-files depth="fast":
    uv run --no-project python -m validation._hygiene files

# What it finds changes with the outside world, not with a commit, so GitHub
# runs it weekly. uv calls the command a preview: its output may change.
# Look every locked dependency up in the public lists
[private]
_check-vulnerabilities depth="fast":
    uv audit --locked --preview-features audit-command
