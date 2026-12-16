---
type: task
tags: [libraries, review, benchmarks, duckdb, hardening, libc++, phase-1]
summary: "Implementation plan for Phase 1 step 4: a libraries review page with an enforcing check, a benchmark of sqlearn's DuckDB build against the official one, and a measurement of the hardened standard library's cost for Tomas to rule on."
related: [docs/architecture/libraries.md, validation/_libraries.py, tests/validation/test__libraries.py, just/check.just, docs/architecture/index.md, docs/architecture/testing.md, validation/_licences.py, validation/_bench.py, validation/benchmarks/duckdb_builds.py, docs/benchmarks/duckdb-builds.md]
mdindex: [type=0ebb42, tags=4e61cb, related=2ef946, qmd=8c275c, summary=a74013]
qmd: {metadata: {type: task, tags: [libraries, review, benchmarks, duckdb, hardening, libc++, phase-1], archived: true}}
---
# Phase 1 step 4: the review and the measurements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish Phase 1 (#79): every library sqlearn and its tools use
reviewed and recorded as kept or replaced, sqlearn's DuckDB build measured
against the official one, and the hardened standard library's cost measured
for Tomas to rule on.

**Architecture:** The review is one page, `docs/architecture/libraries.md`,
with a check that it names every library the repository pulls in, so it cannot
fall out of date. The two measurements are benchmarks of the existing queue
(`just bench`, `validation/_bench.py`): a page script that runs the same SQL in
both DuckDB builds, and a nanobench program that compiles one set of
operations under each hardening mode, one translation unit per mode. They are
built and tested here; each runs only on Tomas's go-ahead (ADR 0072, 0081).

**Tech Stack:** Python 3.12 (uv), pytest, C++23 with nanobench, CMake under
`just`.

**Spec:** `docs/specs/native-engine-phase-1.md` §3.7 step 4, with §3.2 (the
tools), §3.9 (builds, flags, the benchmark gate) and ADR 0065 (the hardened
library).

## Global Constraints

- The review: "the libraries sqlearn and its tools use, each kept or replaced
  with its reason, small swaps done in Phase 1 and larger ones made issues (the
  agent's call)" (spec §3.7).
- "our build benchmarked against the official one on sqlearn's benchmarks; the
  hardened standard library's cost measured, for Tomas to rule on (ADR 0065)"
  (spec §3.7).
- Hardened libc++: "`extensive` in tests, `fast` in release (cost measured, ADR
  0065)" (spec §3.9). On Linux, `_GLIBCXX_ASSERTIONS` in every flavour awaits
  the same ruling (HANDOFF).
- No check runs a benchmark; each runs on Tomas's go-ahead, with the load
  recorded, on an idle machine (ADR 0072, 0081). The tests here run the
  scripts' pieces, never a timed run.
- sqlearn ships, generates and fetches no datasets (ADR 0053): a benchmark makes
  its rows in SQL (`range()`), in development alone.
- The official `duckdb` runs in an environment of its own, never in sqlearn's
  (the start-up check refuses it, ADR 0061; `docs/architecture/crash-reports.md`
  uses one the same way).
- Runtime licences as ADR 0066; a library swapped in joins `THIRD_PARTY.md` in
  the same commit.
- British English in prose, American spelling in identifiers (ADR 0010).
- Done (spec §5): "the review is recorded, the benchmarks published, and Tomas
  has ruled on the hardened library"; #79 closed after it.

## Review Focus

- A library added later (a submodule, a lock entry, a dependency-group package)
  with no row on the review page: the check must fail and name it.
- A row for a library that is gone: the check must fail and name it, as the
  third-party check does.
- The official `duckdb` not at sqlearn's DuckDB version (2.0.1): the comparison
  must refuse, saying both versions, since it would measure releases, not
  builds.
- The two builds answering a query differently: the script must fail before
  timing, since a faster wrong answer is no gain.
- The compiler removing the hardening checks it can prove away, so a mode
  measures nothing: the program must keep its inputs opaque
  (`ankerl::nanobench::doNotOptimizeAway`, indices read at run time), and a test
  must prove each mode's translation unit traps an out-of-bounds index
  (`extensive` and `fast` do, `none` does not run the case).

---

### Task 1: The libraries' review page and its check

**Files:**
- Create: `docs/architecture/libraries.md`
- Create: `validation/_libraries.py`
- Test: `tests/validation/test__libraries.py`
- Modify: `just/check.just` (a `libraries` type), `docs/architecture/index.md`
  (the page in its toctree), `docs/architecture/testing.md` (the check named)

**Interfaces:**
- Produces: `validation._libraries.used(root: Path) -> set[str]`, the names
  the repository pulls in; `validation._libraries.reviewed(root: Path) ->
  set[str]`, the page's rows; `validation._libraries.cli(argv) -> int`, 0 when
  the two sets are equal, else 1 with each missing and each extra name on its
  own line and a `Fix:` line.

`used` reads four sources, nothing else: the rows of `THIRD_PARTY.md`'s two
tables (first column), the `path` basenames of `.gitmodules`, the dependency
names of `tools/pixi.toml` (every `[*dependencies]` table), and the package
names of `pyproject.toml`'s `[project].dependencies` and every
`[dependency-groups]` list (the name before any version or marker). The page
holds one table per source, first column the name exactly as that source spells
it, then **Kept or replaced**, **Why**, and **Issue** (a dash when none).

- [ ] **Step 1: Write the failing tests**

```python
def test_a_library_with_no_row_is_named(tmp_path):
    ...
    # a fixture tree whose pyproject has a test group with "rich>=1"; the page
    # lacks it → cli returns 1 and its output holds "rich" and "Fix:"


def test_a_row_for_a_library_gone_is_named(tmp_path):
    ...
    # the page has a row "left-pad" no source names → 1, "left-pad" named


def test_markers_and_versions_are_not_part_of_the_name(tmp_path):
    ...
    # "catboost>=1.2.10; sys_platform != 'win32'" → "catboost"


def test_the_repository_page_names_every_library():
    assert _libraries.used(ROOT) == _libraries.reviewed(ROOT)
```

- [ ] **Step 2: Run them and see each fail for its reason**

Run: `uv run --locked pytest tests/validation/test__libraries.py -v`
Expected: FAIL, `ModuleNotFoundError: validation._libraries`.

- [ ] **Step 3: Implement `used`, `reviewed` and `cli`** with `tomllib` for the
      TOML files and the third-party check's table reader
      (`validation/_licences.py`) for the Markdown, reused, not copied.

- [ ] **Step 4: Write the page.** One verdict for each row, from the library's
      use here (CodeGraph and `grep` outside `old_python/`), its maintenance
      (last release, open security advisories) and its licence. Known before the
      review starts, from `grep` on 2026-12-02: `catboost`, `lightgbm`,
      `pyarrow`, `optuna`, `polars` and `scikit-learn` in the `test` group are
      imported by nothing outside `old_python/` (never run, ADR 0073), and
      `scikit-learn` and `sphinx-gallery` in `docs` are to be checked against
      the site's build. RapidCheck has no tagged release (`2c3c436`). A small
      swap (a package removed from a group, one tool for another with the same
      interface) is done in this task, its `uv.lock` or `tools/pixi.lock` change
      in its own commit (ADR 0086); a larger one becomes an issue (github-pm
      skill), its number in the row.

- [ ] **Step 5: Wire the check** as `just check local libraries`, in `all`, its
  inputs the four sources and the page (`validation/_groups.py`'s table, as the
  `licences` check has them).

- [ ] **Step 6: Run the tests and the check**

Run: `uv run --locked pytest tests/validation/test__libraries.py -v`, then
`just check local libraries`
Expected: PASS; then break the page (delete one row) and see the check fail
naming it, and restore it.

- [ ] **Step 7: Commit** each swap on its own (`build: drop <package>, imported
  by nothing outside old_python`), then `docs: review the libraries sqlearn uses
  (#79)` with the page, the check and its tests.

### Task 2: sqlearn's DuckDB against the official one

**Files:**
- Create: `validation/benchmarks/duckdb_builds.py`
- Create: `docs/benchmarks/duckdb-builds.md` (in `docs/benchmarks/index.md`'s
  toctree)
- Test: `tests/validation/test_duckdb_builds.py`
- Modify: `just/bench.just` (the type `duckdb_builds` in the list and its
  recipe, as `bench_buffer`'s), `docs/architecture/stores.md` (the official
  build's environment, if it is a folder of its own: owner, bound, cleaner,
  ADR 0082)

**Interfaces:**
- Consumes: the bench runner's script contract (`validation/_bench.py`: module
  constants `PAGE` and `GROUPS`, run by `run(root, name)`).
- Produces: `PAGE = "docs/benchmarks/duckdb-builds.md"`, `GROUPS = None`;
  `QUERIES: dict[str, str]`, each a name and its SQL;
  `answers(python: list[str]) -> dict[str, list[tuple]]`, each query's rows from
  the interpreter that `python` starts; `main() -> int`, the run itself.

The workload is the SQL sqlearn's steps send DuckDB (the agent's call, stated
on the page; Tomas may change it): over `range(10_000_000)` turned into eight
`DOUBLE` columns and one `VARCHAR` category of 1,000 values, by `hash`, so both
builds see the same rows: (1) per-column `avg`, `stddev_samp`, `min`, `max`,
`count(*)` (a scaler's learn); (2) `quantile_cont` at 0.25, 0.5 and 0.75 (a
robust scaler's); (3) `GROUP BY` the category with `count(*)` (an encoder's
categories); (4) a projection of `(x - mean) / sd` and `CASE` on the category
into a new table (an apply); (5) writing that table to Parquet in a temporary
folder and reading it back with a sum (a pipeline saved and read). Each runs
five times after one warm-up in each build, alternating builds, the median kept.
sqlearn's build runs under `uv run --locked python -I`; the official one under
`uv run --isolated --no-project --with duckdb==2.0.1 python -I`, so nothing of
sqlearn's is on its path. The first run fetches the official wheel from PyPI:
ask before it (a download).

- [ ] **Step 1: Write the failing tests**

```python
def test_both_builds_give_the_same_answers():
    ...
    # answers() for each build over range(1_000) in place of 10 million:
    # equal row for row, floats within 4 ULPs


def test_another_duckdb_version_is_refused(monkeypatch):
    ...
    # the official interpreter reports "2.0.0" → main() returns 1, the output
    # holds "2.0.1", "2.0.0" and "Fix:"


def test_the_script_names_its_page_and_every_group():
    assert duckdb_builds.PAGE == "docs/benchmarks/duckdb-builds.md"
    assert duckdb_builds.GROUPS is None
```

- [ ] **Step 2: Run them and see each fail for its reason**

Run: `uv run --locked pytest tests/validation/test_duckdb_builds.py -v`
Expected: FAIL, the module missing.

- [ ] **Step 3: Implement `QUERIES`, `answers` and `main`**, a row count
  argument for the tests' small run; the times printed as the page's table
  (query, sqlearn's median, the official median, the ratio), the load as the
  runner records it.

- [ ] **Step 4: Write the page** without numbers: what is compared, why it is
  fair (DuckDB's release unchanged, `crash-reports.md`), the workload, and an
  empty table the run fills.

- [ ] **Step 5: Run the tests and see the queue list it**

Run: `uv run --locked pytest tests/validation/test_duckdb_builds.py -v`, then
`just dry=yes bench local all`
Expected: PASS; the queue lists
`duckdb_builds (docs/benchmarks/duckdb-builds.md) never run`.

- [ ] **Step 6: Commit** `test: benchmark sqlearn's DuckDB against the
  official one (#79)`.

### Task 3: The hardened library's cost

**Files:**
- Create: `engine/bench/bench_hardening.cpp`, `engine/bench/hardening_ops.hpp`,
  `engine/bench/hardening_none.cpp`, `engine/bench/hardening_fast.cpp`,
  `engine/bench/hardening_extensive.cpp`
- Create: `docs/benchmarks/hardened-library.md`
- Test: `engine/tests/test_hardening_modes.cpp` (Catch2)
- Modify: `engine/bench/CMakeLists.txt`, `engine/CMakeLists.txt` (`BENCH
  hardening` beside `BENCH buffer`), `just/bench.just` (the type
  `bench_hardening`)

**Interfaces:**
- Produces: in each `hardening_<mode>.cpp`, under `namespace sq::bench::<mode>`,
  the operations of `hardening_ops.hpp`: `double sum_indexed(const
  std::vector<double>&)`, `double sum_span(std::span<const double>)`, `double
  at_positions(std::span<const double>, std::span<const std::size_t>)`,
  `std::size_t view_slices(std::string_view, std::size_t)`, `double
  optional_values(std::span<const std::optional<double>>)`.

Each `.cpp` defines `_LIBCPP_HARDENING_MODE` itself before any header (none,
fast, extensive), and on libstdc++ defines `_GLIBCXX_ASSERTIONS` for fast and
extensive alone; the targets set no hardening of their own
(`set_source_files_properties` drops `SQ_HARDENING` for these files). The
header holds the bodies once, so the three modes compile the same code. Mode
per translation unit is safe: `engine/cmake/hardening.cmake`'s own comment
(libc++'s ABI tags). `bench_hardening` times each operation under each mode
with nanobench, one million elements, the positions read at run time, and
prints one table: operation, none, fast, extensive, the two ratios.

- [ ] **Step 1: Write the failing test**

```cpp
TEST_CASE("a hardened mode stops an index past the end") {
    // fast and extensive: at_positions with a position equal to the size
    // ends the process (a death test through a child process, as
    // engine/tests/crash/test_handler.cpp does); none is not run on it.
}
TEST_CASE("every mode gives the same sums") {
    // the five operations under none, fast and extensive: equal results on
    // the same inputs
}
```

- [ ] **Step 2: Run it and see it fail for its reason**

Run: `just test local engine`
Expected: FAIL, the `sq::bench::fast` functions undeclared.

- [ ] **Step 3: Implement the header, the three translation units and
  `bench_hardening`**, the CMake as `bench_buffer`'s.

- [ ] **Step 4: Write the page**: what each mode checks (libc++'s Hardening
  documentation, libstdc++'s `_GLIBCXX_ASSERTIONS`), today's choice (spec §3.9),
  the question for Tomas, and an empty table. Linux has no machine here (ADR
  0083) and `bench` runs locally alone (the justfile's grammar), so the page
  says libstdc++'s cost is unmeasured and why; measuring it on a shared runner,
  whose numbers are noisy, is Tomas's to ask for.

- [ ] **Step 5: Run the tests and see the queue list it**

Run: `just test local engine && just dry=yes bench local all`
Expected: PASS; `bench_hardening` listed as never run.

- [ ] **Step 6: Commit** `test: measure the hardened standard library's cost
  (#79)`.

### Task 4: The runs, the ruling and the close

Only after Tomas's go-ahead, asked once with the two benchmarks, about how long
each takes (Task 2's: minutes; Task 3's: seconds) and how heavy (every core for
Task 2).

- [ ] **Step 1: Run** `just bench local duckdb_builds bench_hardening` on an
  idle machine; fill both pages from the output; a loaded run is marked so and
  not published.
- [ ] **Step 2: Ask Tomas to rule** on the hardened library from the page's
  table: libc++ `fast` in release and `extensive` in tests, and
  `_GLIBCXX_ASSERTIONS` in every Linux flavour. His words go into ADR 0065's
  amendment, dated, and into spec §3.9 if they change it.
- [ ] **Step 3: Close the step**: `just fmt local all`, `just check local all`,
  `just test local python engine sql`, `just verify local`; this plan moved to
  `docs/plans/archived/`; `HANDOFF.md` updated; the summary and every number on
  #79, then #79 closed (github-pm skill).
- [ ] **Step 4: Commit** `docs: phase 1 step 4 measured and ruled (#79)`.
