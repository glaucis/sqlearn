---
type: task
tags: [native-engine, session, inputs, cpp, nanobind, duckdb, content-hash, config]
summary: "Index plan for G2 of the native engine's Phase 4: rebuilding the old Python config, memory and input modules in C++ with thin nanobind bindings, split into two parts, with global constraints and review focus."
related: [docs/specs/archived/native-engine-g2-session-and-inputs.md, docs/plans/archived/2026-12-15-native-engine-g2-part-1.md, docs/plans/archived/2026-12-15-native-engine-g2-part-2.md, engine/src/bindings/guard.hpp, engine/bazel/flags.bzl, tests/public_api.txt, engine/bazel/skipped_on_windows.txt, docs/architecture/stores.md, docs/agents/background-work.md, GLOSSARY.md]
mdindex: [type=0ebb42, tags=442674, summary=f766b7, related=7b8cc4, qmd=d3458e]
qmd: {metadata: {type: task, tags: [native-engine, session, inputs, cpp, nanobind, duckdb, content-hash, config], archived: true}}
---
# Native engine, Phase 4, G2: the session and inputs — index plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** G2's three old Python modules (`_config.py`, `_memory.py`,
`_inputs.py`) rebuilt in C++ with thin nanobind bindings: `sq.set_config` and
`sq.get_config` as before, every input DuckDB's Python reads accepted and read
in place, a stream alone copied, every change of data seen by a content hash
but for local files and tables of a database file.

**Architecture:** Three layers, as G1 drew them. A DuckDB-free group,
`engine/src/memory` (`sq_group`, every place, Windows included), holds the
budget's arithmetic, physical memory and the messages. A DuckDB-linked
library, `engine/src/session` (built as `engine/src/expr` is), holds what runs
on a `duckdb::Connection`: the size parser (DuckDB's own), the memory limit,
the estimate's query, the string rule and the keys (the content hash, the
files' stats, a file table's storage). The bindings (`engine/src/bindings`,
where G1's bridge lives, the one library that sees duckdb-python and Python)
hold what touches Python objects: the session's connection and `out`, the
registration of a handed-in object through duckdb-python's source registry,
the stream's copy, and `Source`.

**Tech Stack:** C++23 (ADR 0097), DuckDB 2.0's and duckdb-python's C++
(pinned submodules), nanobind, Catch2 and RapidCheck, pytest, Bazel under
`just`; Polars and pyarrow in the `test` group only.

**Spec:**
[docs/specs/native-engine-g2-session-and-inputs.md](../../specs/archived/native-engine-g2-session-and-inputs.md)

## The parts

- [x] **Part 1, the session and the budget** (Tasks 1 to 5):
  [2026-12-15-native-engine-g2-part-1.md](2026-12-15-native-engine-g2-part-1.md):
  G2's ADR, the memory group, the session library's size parser and memory
  limit, `sq.set_config` and `sq.get_config` on a C++ session, the estimate
  and the check, the bridge's depth from the session.
- [x] **Part 2, the inputs and their keys** (Tasks 6 to 11):
  [2026-12-15-native-engine-g2-part-2.md](2026-12-15-native-engine-g2-part-2.md):
  the content hash and the exact keys, the string rule, in-memory objects read
  in place, streams copied, relations and the refusals, the stable key and
  origin, then the docs and the old Python's deletion.

Part 2 starts when Part 1's tasks are merged into the branch; each part's
tasks run in order. Work on a branch `g2-session` from `main`.

Three calls of the plan's, against the spec's letter, for Tomas to overrule:

- **The Python-touching C++ lives in the bindings** (spec §4.1 says "a library
  that may depend on duckdb-python's headers"): that library exists already,
  `engine/src/bindings`, where G1's bridge is; a second one would need its
  own module wiring for nothing. The rules (budget, keys, string rule) stay in
  `memory` and `session`, tested in C++.
- **Windows runs the memory group's C++ tests and every Python test, not the
  session library's C++ tests**: no DuckDB-linked test program is built on
  Windows (as G1's `expr`). The session's code runs on Windows through the
  Python tests.
- **No fuzz target for the size parser and the string rule** (spec §4.5):
  both hand their text to DuckDB (`DBConfig::ParseMemoryLimit`, the catalogue
  and `FROM '<string>'`), fuzzed upstream, and no DuckDB-linked fuzz target
  exists (G1's same call). RapidCheck properties over random text cover them
  instead (Tasks 2 and 7): no crash, only a `SqlearnError`.

## Global Constraints

- C++23 (ADR 0097). Flags only in `engine/bazel/flags.bzl`.
- The safety rules (ADR 0065): RAII, no raw `new`/`delete`, warnings as
  errors, clang-tidy, sanitizers, no crash reaching the user; every binding
  body inside `sq::bindings::guarded` (`engine/src/bindings/guard.hpp`).
- The public API unchanged ("Keep api."): `sq.set_config(*, out=,
  connection=, memory=)`, `sq.get_config()`, `Config` with the old fields,
  defaults, docstrings and doctests of `old_python/src/sqlearn/_config.py`;
  public names recorded in `tests/public_api.txt` in the commit that adds
  them. `read`, `Source` and the memory functions stay private.
- A user's mistake raises `SqlearnError` through `sq::core::UserError`; every
  message the old Python had keeps its text, byte for byte, where the case
  still exists. Warnings through `sq::bindings::warn`, placed at the user's
  first frame outside sqlearn.
- **Inputs:** whatever DuckDB's Python reads, recognised by duckdb-python's
  own replacement scan; read in place; only a stream copied, into the one
  private in-memory database sqlearn attaches (spec §4.2). Never a list of
  kinds of sqlearn's own.
- **Keys:** a local file or glob by real path, size and modification time; a
  table of a database file by file, name, rows, columns and storage blocks;
  everything else by the content hash (rows, DuckDB's `hash` of each row with
  its row number combined by `bit_xor`, names and types in order) (spec
  §4.3). Every key stable in any process for one DuckDB version.
- The session's Python objects never dropped while holding a C++ lock a
  thread holding the GIL may wait for; safe at interpreter finalisation on
  3.12 (G1's notes).
- Nothing reaches the network but a URL the user passed (ADR 0006, 0061); no
  test needs the network.
- Behaviour inside the library tested in C++; behaviour seen through `sq.`
  in Python (ADR 0070); private seams (`sqlearn._native.read`) where no public
  call exists yet. Tests named in `GLOSSARY.md` terms.
- The old Python is read, never run or imported (ADR 0073); each old module
  and its old tests deleted in the task that replaces them.
- A test a place skips joins `engine/bazel/skipped_on_windows.txt` (and
  Linux's list) in the same commit, every section that runs it; a new cache
  or build folder joins `docs/architecture/stores.md` (ADR 0082).
- No limit of sqlearn's own (ADR 0098); no benchmark without Tomas's go-ahead
  (ADR 0072). Never `--no-verify`, never `git stash`. Background work ends
  with its task (`docs/agents/background-work.md`, in every brief). British
  English in prose, American spelling in identifiers.
- At each commit: `just fmt local all`, the tests of what it touches
  (`just test local engine`, `just test local python`), every failure named.
  At the end of each part: `just check local all`, `just verify local`,
  `just loop`.

## Review Focus

- **A pandas frame changed in place between two reads** (`df.loc[0, "a"] =
  9`, `df["a"] *= 2`, a row reordered): the key differs. Owned by Task 8.
- **A Polars frame changed by `replace_column`, `insert_column` or
  `extend`**, and a numpy array written in place: the key differs. Owned by
  Task 8.
- **An `UPDATE` of an in-memory table that keeps its row count**, and a view
  over a table that changed: the key differs. Owned by Task 6.
- **A stream read twice** (a `pyarrow.RecordBatchReader`, an
  `arrow_array_stream` capsule): the same rows both times, and the user's
  catalogue shows no new table. Owned by Task 9.
- **A string naming both a table and a file** (a table `data.csv` beside a
  file `data.csv`), and a name with a quote or a space: the table wins; the
  name reaches DuckDB unchanged. Owned by Task 7.
