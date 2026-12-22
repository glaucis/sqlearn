---
type: adr
tags: [python, versioning, support-policy, duckdb, ci, packaging]
summary: "Decision to set Python 3.12 as the minimum supported version, test on 3.12-3.14, and adopt a four-year support policy tied to Python release and DuckDB wheel availability."
mdindex: [type=0fc814, tags=b54619, summary=d5c40a, qmd=d71b37]
qmd: {metadata: {type: adr, tags: [python, versioning, support-policy, duckdb, ci, packaging], archived: false}}
---
# 0007: Python 3.12 as the floor

Status: accepted (decided 2026-10-01 in the earlier attempt; carried over
2026-11-03)

Amended 2026-12-22 (Tomas: "Build docs on 3.13"): the docs build on Python
3.13, not the floor. Sphinx 9.1.1, the last release for 3.12, caps docutils
below 0.23, and docutils 0.22 has two advisories fixed in 0.23.1
(GHSA-c3cf-rq9c-2hg9, GHSA-v94f-35v7-v735); Sphinx 9.2 allows it and needs
3.13. So `pyproject.toml`'s docs group holds its packages on 3.13 alone, and
the checks that run Sphinx or numpydoc (`//:docs_test`, `//:site`, the
docstrings check and the checks' own test) run there (`SQ_DOCS_PYTHON`,
`engine/bazel/python/package.bzl`). sqlearn itself, its tests and `.venv` stay
on 3.12; `docs/conf.py` imports Sphinx only where the build calls it, and ty
ignores its imports of Sphinx on 3.12.

## Context

The supported Python versions decide who can install sqlearn and what language
features it can use.

## Decision

`requires-python = ">=3.12"`, and `.python-version` holds `3.12`, so daily
work runs on the floor. The test matrix is 3.12, 3.13 and 3.14.

Support policy:

> sqlearn supports a Python version from the day Python releases it and
> DuckDB publishes wheels for it, until four years after its release or until
> DuckDB stops publishing wheels for it, whichever comes first.

## Consequences

- Four years is what the scientific-Python projects do, though SPEC 0 says
  three; 3.12 is what the enterprise long-term-support distributions ship.
- Because daily work runs on the floor, what passes at commit time runs on
  every supported version; `just verify` runs the newer ones.
- A version joins or leaves the matrix in the `justfile` and the
  `pyproject.toml` classifiers in one commit.
