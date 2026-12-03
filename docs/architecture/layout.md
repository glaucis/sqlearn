---
type: architecture
tags: [repository-layout, directory-structure, project-structure, tests-mirror, docs-site]
summary: "Describes what lives where in the sqlearn repository, why the layout is shaped that way, and what arrives in later phases."
related: [docs/specs/foundation.md, docs/adr/0025-results-stored-as-data-in-mirrored-folders.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/0062-apple-silicon-first.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0066-permissive-licences-never-copyleft.md]
mdindex: [type=4ca303, tags=144f3e, summary=477b2a]
---
# The repository's layout

What is where, and why. [The foundation spec](../specs/foundation.md) holds
the full tree and the reasons.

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
  validation/            the checks' tooling, with its committed
                         records; no validation runner yet (the old
                         ones are in old_python/, ADR 0073); never
                         installed
  engine/                sqlearn's C++ (ADR 0060) and its DuckDB build
                         (ADR 0061): one CMake project, its presets
                         in CMakePresets.json
    src/                 our groups: core/, raw/ (the one layer for
                         raw memory, ADR 0065), crash/, gram/,
                         linalg/ (macOS alone for now), and bindings/
                         (nanobind, built only in the wheel)
    tests/               each group's Catch2 program, the
                         must-not-compile tests, the canaries
    extension/           the sqlearn DuckDB extension, its SQL tests
                         in test/sql/
    fuzz/  bench/        the fuzz targets with their corpus; the
                         nanobench benchmarks
    sqllogic/            DuckDB's unittest build, for the SQL tests
    cmake/               our CMake helpers: pins, warnings, groups
    duckdb-python/       submodule: DuckDB's Python package at v2.0.1,
                         DuckDB itself in external/duckdb; never edited
    third_party/         submodules: Catch2, RapidCheck, nanobench,
                         cpptrace, each at a tag
    build/               the presets' builds, ignored by git
  src/sqlearn/           the package: today the bindings, version()
                         and errors
  old_python/            the frozen Python library, its tests,
                         runners, devdata/, examples and API docs,
                         each under its old path: reference only,
                         never run (ADR 0073)
  tests/                 mirrors the root, dot folders without their dot
  pyproject.toml         the package, and every tool's configuration
  uv.lock                the lockfile
  justfile               the recipes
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
  .clangd                clangd reads llvm-dev's compile database
  codegraph.json         CodeGraph leaves the submodules out
  CITATION.cff           how to cite, from the first release
  CLAUDE.md              the agents' instructions
```

`.github/workflows/` arrives with the native engine's Phase 1; the
repository is public (ADR 0062).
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
package, the site, the generated pages, the matrix environments and the tool
caches.

## Tests mirror the root

The tests of anything sit at its path under `tests/`. `src/` stays in the
mirror, so the package's tests are in `tests/src/sqlearn/`. A hidden folder
loses its dot, since pytest skips hidden folders by default: the tests of
`.githooks/` sit in `tests/githooks/`. `tests/test_environment.py` stays at the
top of `tests/`, outside the mirror, because it tests the environment as a
whole, not a file of the tree. Tests need no `__init__.py`, since pytest
imports them in `importlib` mode. A `conftest.py` holds only shared fixtures:
`tests/conftest.py` and `tests/validation/conftest.py` build scratch projects
for the checks' tests.

## What arrives later

- `validation/`'s runners and results with each C++ group (ADR 0073),
  mirroring the package
  ([ADR 0025](../adr/0025-results-stored-as-data-in-mirrored-folders.md)); its
  pages with 3.8. `benchmarks/` with 3.9, mirrored the same way.
- `CHANGELOG.md` and `CITATION.cff` with the first release.
- `.github/`: the workflows, started by hand, with the native engine's
  Phase 1, step 3.
- In `engine/src/`, a group for each part of the library as the port moves
  it to C++ (ADR 0070), with its tests and benchmarks.
- `examples/`, the guide, the lessons and the API reference, again, as the
  rebuild brings the API back.
