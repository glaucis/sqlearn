---
type: architecture
tags: [python-versions, support-policy, wheel, testing, matrix]
summary: "Describes sqlearn's Python version support policy, where versions are declared, and how the test matrix and wheel build directories work."
related: [docs/adr/0007-python-3-12-floor.md, pyproject.toml, justfile, validation/_groups.py]
mdindex: [type=4ca303, tags=a9947c, summary=34f01e, related=422b04]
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
  The matrix at `just verify` covers the newer ones.

## Where the versions are written

`requires-python = ">=3.12"` in `pyproject.toml` sets the floor. The matrix,
3.12, 3.13 and 3.14, lives in two places: the `matrix` variable of the
`justfile` and the classifiers in `pyproject.toml`. A version joins or leaves
both in one commit.

`just test-python-versions` runs the tests, the slow tier included, on each
version in an environment of its own, `.venvs/py<version>`, and `.venv` stays
on 3.12. uv fetches an interpreter it lacks on first use. Each version's run
goes in three passes (`python -m validation._pytest_sets --suite`: the fast
tests in parallel, the serial ones, the slow tier). The first version of the
matrix, the floor, is the release tier's one run of the whole suite: it adds
the hook tests (`tests/githooks`, which run under that environment as under
`.venv`), measures coverage and applies its gate (`fail_under`) and writes the
outcomes to `validation/tests.json`; the others leave the hook tests out and
measure and write nothing.

The wheel is one stable-ABI build for every version (`wheel.py-api`), so uv
builds it once and installs that same wheel into the other environments: on a
clean machine `build/cpython-313` and `build/cpython-314` never exist, only the
directory of the Python that built (`build/cpython-312`). A test that reads
the wheel's build, such as the groups' manifest `sq_groups.json`, asks
`validation._groups.installed_build` for it, which reads the directory from
the editable hook scikit-build-core installs with the package; it never
assumes `build/<this Python's tag>`. A `build/cpython-313` left by an earlier
build on this Mac hides such a mistake: three tests passed here and failed on
GitHub's runner that way (2026-11-29).
