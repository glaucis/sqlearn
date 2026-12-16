---
type: architecture
tags: [python, versions, support-policy, bazel, duckdb, testing, abi3]
summary: "Describes sqlearn's Python version support policy (3.12-3.14), where the version matrix is declared across the repo, and how Bazel runs tests and builds a single abi3 wheel per version."
related: [docs/adr/0007-python-3-12-floor.md, pyproject.toml, engine/bazel/python/package.bzl, MODULE.bazel, validation/_bazel.py, engine/bazel/pytest.bzl]
mdindex: [type=4ca303, tags=ac62da, summary=a9cbb5, related=c002ab, qmd=993143]
qmd: {metadata: {type: architecture, tags: [python, versions, support-policy, bazel, duckdb, testing, abi3], archived: false}}
---
# Python versions

The support policy:

> sqlearn supports a Python version from the day Python releases it and
> DuckDB publishes wheels for it, until four years after its release or until
> DuckDB stops publishing wheels for it, whichever comes first. Today that is
> Python 3.12, 3.13 and 3.14; 3.15 joins when DuckDB publishes wheels for it.

## Why

- **Four years.** That is what the scientific-Python projects do, though SPEC 0
  says three.
- **3.12 as the floor.** It is what the enterprise long-term-support
  distributions ship ([ADR 0007](../adr/0007-python-3-12-floor.md)).
- **Daily work on the floor.** `.python-version` holds `3.12`, so `.venv` runs
  on the floor and what passes at commit time runs on every supported version.
  `just verify local deep` covers the newer ones.

## Where the versions are written

`requires-python = ">=3.12"` in `pyproject.toml` sets the floor. The matrix,
3.12, 3.13 and 3.14, is written in four places, and a version joins or leaves
all four in one commit: the classifiers in `pyproject.toml`;
`SQ_PYTHON_VERSIONS` in `engine/bazel/python/package.bzl`, the first its
default; the two lists of `MODULE.bazel`, Bazel's interpreters
(`python.toolchain`) and their packages read from `uv.lock` (`pip.parse`), each
comment naming the others; and `PYTHONS` in `validation/_bazel.py`, the versions
`python=` takes.

The Python tests run on Bazel's own interpreters, rules_python's, not on
`.venv`'s: each test file is a target on 3.12, run by change at every commit
(`just test local python`), and on each later version it has a twin,
`<name>_py313` and `<name>_py314` (with `<name>_slow_py313` and so on for its
slow tier), which the full tier's `dev` row runs (`engine/bazel/pytest.bzl`).
`just python=all test local python` adds every version's twins to the one Bazel
run, and `just python=3.14 test local python` one version's; the slow tier stays
the full tier's. `.venv` stays on 3.12 for the work done in it by hand
(`uv run`, `just build local results`). The Python coverage gate runs on 3.12
alone, on macOS, in its own full-tier row (`python-coverage`). On Windows only
3.12 runs: every twin is incompatible there.

The wheel is one stable-ABI build for every version (`cp312-abi3`), compiled
once by Bazel against 3.12's headers (`//engine/wheel`); the module it holds,
`_duckdb`, is the one every test reads, whatever version runs it.
