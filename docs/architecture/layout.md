---
type: architecture
tags: [repository-layout, directory-structure, bazel, cpp-engine, tests, docs, duckdb]
summary: "Describes the repository's directory tree for sqlearn, what each folder holds and why, how tests mirror the root, what never enters the repo, and what arrives later in the C++ rebuild."
related: [docs/specs/archived/foundation.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0025-results-stored-as-data-in-mirrored-folders.md, docs/architecture/testing.md]
mdindex: [type=4ca303, tags=937afb, summary=352c78, related=94987f, qmd=7bc916]
qmd: {metadata: {type: architecture, tags: [repository-layout, directory-structure, bazel, cpp-engine, tests, docs, duckdb], archived: false}}
---
# The repository's layout

What is where, and why. [The foundation spec](../specs/archived/foundation.md)
holds the full tree and the reasons.

## The tree

```text
sqlearn/
  .claude/               Claude Code settings; project agents and skills
                         when they are created
  .githooks/             the git hooks, installed by `just setup`
  docs/                  the Sphinx source root: the whole site
    adr/                 decision records (site: adr/)
    architecture/        how the system is built; the site's
                         Development section
    specs/  plans/       specs and plans; in git, not on the site
    questions/  agents/  open questions and agent configuration;
                         in git, not on the site
    validation/          the validation pages, 3.8, rendered from data
    benchmarks/          the benchmark pages, 3.9, rendered from data
  validation/            the commands' tooling (validation/_bazel.py
                         turns a command's types into one Bazel run),
                         the validation runners of gram and linalg
                         (validation/sqlearn/) and their committed
                         results; never installed
  engine/                sqlearn's C++ (ADR 0060) and its DuckDB build
                         (ADR 0061), built by Bazel: each folder's
                         BUILD.bazel, the root's MODULE.bazel
    src/                 our groups: core/, raw/ (the one layer for
                         raw memory, ADR 0065), crash/, gram/,
                         linalg/ (macOS and Linux); memory/ (the
                         memory budget's rules, no DuckDB, every
                         place; its test is tests/memory/); expr/ (the
                         expressions, DuckDB's own trees, no group:
                         it needs DuckDB); feed/ (the hand-overs: a
                         query's rows as a model's matrix, a model's
                         predictions kept in a table, no group
                         either; and a model's settings, which need
                         no DuckDB, on every place); query/ (what
                         the session's estimate and feed/ share
                         about a bound query: whose failure it is, a
                         column by name; compose/ takes the first
                         line of DuckDB's message from it); session/
                         (sizes and the
                         memory limit as DuckDB reads them, no group
                         either); step/ (the step contract and the
                         learned values, no group either); compose/
                         (the compositor: a chain of steps as one
                         statement of DuckDB's trees, no group
                         either); steps/ (the built-in steps, such as
                         the standard scaler, no group either); and
                         bindings/ (nanobind, built only in the
                         module)
    tests/               each group's Catch2 program, expr/'s,
                         feed/'s, session/'s, step/'s, compose/'s
                         and steps/'s (linked with DuckDB, not on
                         Windows; feed/'s settings and session/'s
                         file facts are programs of their own, on
                         every place), the must-not-compile tests,
                         the canaries
    extension/           the sqlearn DuckDB extension, its SQL tests
                         in test/sql/
    fuzz/  bench/        the fuzz targets with their corpus; the
                         nanobench benchmarks
    sqllogic/            DuckDB's unittest program, for the SQL tests
    module/  wheel/      the module _duckdb and the wheel, with their
                         tests
    backend/             the build backend uv sync installs sqlearn
                         with: an editable install that compiles
                         nothing
    bazel/               our Bazel rules, the toolchains, the flags,
                         DuckDB's libraries (duckdb/), OpenBLAS's step
                         (blas/) and full.sh, the full tier
    cmake/               the pins (pins.cmake), which the build's
                         identity, the pins test and OpenBLAS read
    duckdb-python/       submodule: DuckDB's Python package at v2.0.1,
                         DuckDB itself in external/duckdb; never edited
    third_party/         submodules: Catch2, RapidCheck, nanobench,
                         cpptrace, each at a tag; OpenBLAS at
                         v0.3.34, built on Linux alone
  build/                 module/: the module copied for .venv by
                         just build local module; profiles/: the
                         benchmarks' profiles; ignored by git
  src/sqlearn/           the package: today the bindings, version()
                         and errors
  old_python/            the frozen Python library, its tests,
                         runners, devdata/, examples and API docs,
                         each under its old path: reference only,
                         never run (ADR 0073)
  tests/                 mirrors the root, dot folders without their dot
  pyproject.toml         the package, and every tool's configuration
  uv.lock                the lockfile
  justfile  just/        the recipes, one file a task
  MODULE.bazel           Bazel's dependencies; .bazelrc its flavours
  tools/                 the locked tools (pixi.lock), fetched into
                         tools/.pixi, linked from tools/bin
  commitlint.config.mjs  the commit conventions
  .python-version        3.12, the floor
  .editorconfig          for the files no formatter owns
  .gitattributes         LF line endings everywhere
  .gitignore             what git never sees
  README.md              what sqlearn is, in one screen
  CHANGELOG.md           from the first release, generated from commits
  LICENSE                Apache-2.0
  NOTICE                 the notices of the code compiled in (ADR 0066)
  THIRD_PARTY.md         each library compiled in, its version and licence
  .clangd                clangd reads Bazel's compile database at the root
  codegraph.json         CodeGraph leaves the submodules out
  CITATION.cff           how to cite, from the first release
  CLAUDE.md              the agents' instructions
```

`.github/workflows/` holds the workflows, each started by hand or by a push
(`bazel.yml` runs Bazel on GitHub's runners); the repository is public (ADR
0062).
The validation runners, `benchmarks/` at the root, and the first release's
files arrive with their parts.

## Why

- **`src/`.** The package cannot be imported from the checkout by accident, so
  the tests run against what users install.
- **`docs/` holds everything the site shows.** One site, one build, one
  deploy.
- **`validation/` and `benchmarks/` at the root.** They are code a user
  reads, found without opening `docs/`.
- **`old_python/` at the root.** sqlearn is rebuilt from scratch in C++, and
  the Python library it replaces is kept beside it as reference, outside
  `src/`, `tests/` and every tool's reach; each piece is deleted when what
  replaces it lands
  ([ADR 0073](../adr/0073-the-old-python-moves-to-old-python.md)).

## What never enters the repository

Outputs (executed notebooks, the gallery's figures,
rendered HTML, all made by the build, with lessons stored as text), and the
built site in the history. `.gitignore` lists what the build writes: the
package, the site, the generated pages, the module's copy, Bazel's links and
the tool caches.

## Tests mirror the root

The tests of anything sit at its path under `tests/`. `src/` stays in the
mirror, so the package's tests are in `tests/src/sqlearn/`. A hidden folder
loses its dot, since pytest skips hidden folders by default: the tests of
`.githooks/` sit in `tests/githooks/`. `tests/test_environment.py` stays at the
top of `tests/`, outside the mirror, because it tests the environment as a
whole, not a file of the tree. Tests need no `__init__.py`, since pytest
imports them in `importlib` mode. A `conftest.py` holds only shared fixtures:
`tests/conftest.py` builds scratch projects for the checks' tests. Each test
file is a Bazel target of its folder's `BUILD.bazel`
([testing](testing.md)).

## What arrives later

- `validation/`'s runners and results with each C++ group (ADR 0073),
  mirroring the package
  ([ADR 0025](../adr/0025-results-stored-as-data-in-mirrored-folders.md)); its
  pages with 3.8. `benchmarks/` with 3.9, mirrored the same way.
- `CHANGELOG.md` and `CITATION.cff` with the first release.
- In `engine/src/`, a group for each part of the library as the port moves
  it to C++ (ADR 0070), with its tests and benchmarks.
- `examples/`, the guide, the lessons and the API reference, again, as the
  rebuild brings the API back.
