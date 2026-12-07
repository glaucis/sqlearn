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
# Bazel runs thirteen of them, each its tests by a tag (check_<type>,
# validation/_bazel.py): format, lint, spelling, typing, docstrings, analysis,
# includes, headers, links, libraries, devdata, stubs and workflows. A command
# runs every one it names in one Bazel run; fast takes Bazel's cached results,
# deep runs every test again. The rest take a moment and run each time. No
# option is read. includes exists on macOS alone (include-what-you-use);
# analysis and headers compile, on macOS and Linux. commits and attribution
# read the commits origin/main does not have. vulnerabilities asks the
# network, and is the only type that does.

# Check what is named: format, lint, spelling, typing, docstrings, ... (just check local lists them)
[group('tasks')]
[positional-arguments]
check *words: _compiler-stamp
    @{{ command }} check "$@"

# Each Bazel type's body runs its tests alone (just _check-format, typed by
# hand); a command runs them all in one Bazel run instead.
# Check that every file is formatted
[private]
[metadata('bazel')]
_check-format depth="fast":
    {{ bazel_type }} check format {{ depth }}

# ruff's rules on the Python, rumdl's on the Markdown, buildifier's on Bazel's
# files.
# Lint the Python and the Markdown
[private]
[metadata('bazel')]
_check-lint depth="fast":
    {{ bazel_type }} check lint {{ depth }}

# Check the spelling, in every file
[private]
[metadata('bazel')]
_check-spelling depth="fast":
    {{ bazel_type }} check spelling {{ depth }}

# ty is fast and answers first; mypy, strict, is the second opinion on src/.
# Check the Python type annotations
[private]
[metadata('bazel')]
_check-typing depth="fast":
    {{ bazel_type }} check typing {{ depth }}

# numpydoc reads a docstring's sections; pydoclint compares it with the
# function's signature.
# Check each docstring against its function
[private]
[metadata('bazel')]
_check-docstrings depth="fast":
    {{ bazel_type }} check docstrings {{ depth }}

# clang-tidy with Clang's static analyser (engine/.clang-tidy, every finding an
# error), one test a translation unit over Bazel's own compile line, then the
# layering of the groups.
# Analyse the C++, for bugs and bad patterns
[private]
[metadata('bazel')]
[metadata('systems=macos linux')]
_check-analysis depth="fast":
    {{ bazel_type }} check analysis {{ depth }}

# One test a translation unit, with engine/iwyu.imp's mappings.
# Check that each C++ file includes what it uses
[private]
[metadata('bazel')]
[metadata('systems=macos')]
_check-includes depth="fast":
    {{ bazel_type }} check includes {{ depth }}

# Each header compiled alone, twice in a unit of its own, so a header without
# its guard fails (engine/bazel/headers_twice.bzl).
# Build every C++ header by itself
[private]
[metadata('bazel')]
[metadata('systems=macos linux')]
_check-headers depth="fast":
    {{ bazel_type }} check headers {{ depth }}

# Every relative link and every related: path (tests/docs/test_links.py), and
# the commands the docs name (tests/docs/test_commands.py).
# Check that every link in the Markdown names a file
[private]
[metadata('bazel')]
_check-links depth="fast":
    {{ bazel_type }} check links {{ depth }}

# The libraries the repository pulls in against the page that reviews them.
# Check that every library pulled in has a verdict
[private]
[metadata('bazel')]
_check-libraries depth="fast":
    {{ bazel_type }} check libraries {{ depth }}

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
[metadata('bazel')]
_check-devdata depth="fast":
    {{ bazel_type }} check devdata {{ depth }}

# The stubs are written by `just build local stubs` and committed; nanobind's
# stubgen over Bazel's module writes them afresh beside and compares
# (tests/engine/test_bindings.py).
# Check that the type stubs match the built engine
[private]
[metadata('bazel')]
_check-stubs depth="fast":
    {{ bazel_type }} check stubs {{ depth }}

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
[metadata('bazel')]
_check-workflows depth="fast":
    {{ bazel_type }} check workflows {{ depth }}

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
