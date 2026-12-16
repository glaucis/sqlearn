---
type: task
tags: [native-engine, memory-budget, session, cpp, implementation-plan, duckdb, config]
summary: "Part 1 implementation plan for native engine G2: ADR 0100, the C++ memory budget rules, the session with set_config/get_config, the pre-hand-over estimate and check, and the bridge reading the session's expression depth."
related: [docs/plans/archived/2026-12-15-native-engine-g2.md, docs/specs/archived/native-engine-g2-session-and-inputs.md, docs/adr/0100-g2-the-session-and-inputs.md, docs/adr/index.md, docs/adr/0076-the-learning-store-and-its-keys.md, docs/adr/0029-relations-from-another-connection-are-refused.md, docs/architecture/layout.md, engine/src/memory/BUILD.bazel, engine/src/memory/memory.hpp, engine/src/memory/memory.cpp, engine/src/memory/physical.cpp, engine/tests/memory/BUILD.bazel]
mdindex: [type=0ebb42, tags=3ba961, summary=23c5db, related=296fa7, qmd=f93967]
qmd: {metadata: {type: task, tags: [native-engine, memory-budget, session, cpp, implementation-plan, duckdb, config], archived: true}}
---
# Native engine, G2, Part 1: the session and the budget — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** G2's ADR, the memory budget in C++, `sq.set_config` and
`sq.get_config` on a C++ session, the estimate and check before a hand-over,
and G1's bridge reading the session's expression depth.

**Architecture:** See the index plan
([2026-12-15-native-engine-g2.md](2026-12-15-native-engine-g2.md)): rules in
the DuckDB-free group `engine/src/memory`, what runs on a connection in the
DuckDB-linked `engine/src/session`, what touches Python in
`engine/src/bindings`.

**Tech Stack:** C++23, DuckDB 2.0's and duckdb-python's C++, nanobind,
Catch2, RapidCheck, pytest, Bazel under `just`.

**Spec:**
[docs/specs/native-engine-g2-session-and-inputs.md](../../specs/archived/native-engine-g2-session-and-inputs.md)

## Global Constraints

The index plan's, all of them.

## Review Focus

The index plan's; Part 2 owns its lines. Part 1's own: a `memory` of `True`,
`0`, `-1`, `"0GB"`, `"8 XB"` or `1.5` is the old `SqlearnError` (Task 2); a
user's connection with no `memory_limit` (DuckDB's `-1`) is read as
unlimited, not as a negative number (Task 4).

---

### Task 1: G2's ADR, and the memory group

**Files:**
- Create: `docs/adr/0100-g2-the-session-and-inputs.md`; modify
  `docs/adr/index.md`, the status lines of
  `docs/adr/0076-the-learning-store-and-its-keys.md` and
  `docs/adr/0029-relations-from-another-connection-are-refused.md`
  ("amended by ADR 0100", the part amended named)
- Create: `engine/src/memory/BUILD.bazel` (an `sq_group` as
  `engine/src/names/BUILD.bazel`), `engine/src/memory/memory.hpp`,
  `engine/src/memory/memory.cpp`, `engine/src/memory/physical.cpp`
- Create: `engine/tests/memory/BUILD.bazel`,
  `engine/tests/memory/test_memory.cpp`
- Modify: `docs/architecture/layout.md` (the new folders)

**Interfaces:**
- Produces, in `namespace sq::memory` (`memory/memory.hpp`), every size a
  `std::uint64_t` of bytes:
  - `std::uint64_t physical();` — `sysctl("hw.memsize")` on macOS,
    `GlobalMemoryStatusEx` on Windows, on Linux `physical_linux(machine,
    read("/sys/fs/cgroup/memory.max"))`.
  - `std::uint64_t physical_linux(std::uint64_t machine,
    std::optional<std::string_view> cgroup_max);` — the smaller of the two;
    `"max"`, `"0"`, unreadable or not digits is no limit.
  - `std::uint64_t budget(std::optional<std::uint64_t> configured,
    std::uint64_t physical);` — `configured`, else `physical * 8 / 10`.
  - `inline constexpr std::uint64_t unlimited = 1ULL << 60;`
  - `std::uint64_t allowance(std::uint64_t budget, std::uint64_t limit);` —
    `budget - min(limit, budget / 2)`.
  - `bool over_half(std::uint64_t limit, std::uint64_t budget);` — `limit >
    budget / 2 * 1.01` (the old 1% slack).
  - `std::string over_half_warning(std::uint64_t limit, std::uint64_t
    budget);` — the old `_warn_over_half` text, "no memory_limit" when
    `limit >= unlimited`.
  - `std::uint64_t estimate(std::uint64_t rows, std::size_t numbers,
    std::span<const double> text_averages, bool masked);` — the old rule:
    `(8 * numbers + Σ(64 + avg)) * 2 + (masked ? numbers + texts : 0)`
    per row, rounded up.
  - `void check(std::uint64_t size, std::uint64_t room, std::uint64_t budget,
    bool user_connection);` — throws `core::UserError` with the old
    `check` message and fixes (the fourth fix only for a user's connection);
    `room` may be below zero in the old code: pass `max(room, 0)`.
  - `std::string megabytes(std::uint64_t size);` — `"1,234 MB"`, powers of
    1000, as `_megabytes`.

- [x] **Step 1: Write ADR 0100** from the spec's §1, §3, §4 and §5: Tomas's
  rule "everything DuckDB supports, in and out" (binding G3's output kinds),
  approach A, the session, the input and string rules, the stream's copy into
  the one private database, the data key's rule; it amends ADR 0076's data
  part (Polars and Arrow hashed, a table's key by content or storage) and ADR
  0029 (a cursor's relation accepted). The three plan calls of the index plan
  under "Consequences", as his to overrule. Commit `docs: ADR 0100, G2's
  session and inputs (#82)`.
- [x] **Step 2: Write the failing tests** in `test_memory.cpp`:
  `"the budget is 80% of physical memory unless one is set"`
  (`budget(std::nullopt, 10'000) == 8'000`, `budget(4'000, 10'000) ==
  4'000`); `"a container's limit is the smaller"` (`physical_linux(16e9,
  "8000000000") == 8e9`, `"max"` and `"0"` give `16e9`);
  `"DuckDB's share counts as at most half"` (`allowance(4e9, 1e9) == 3e9`,
  `allowance(4e9, unlimited) == 2e9`); `"a text value counts 64 bytes and
  its length"` (`estimate(1, 1, {{4.0}}, false) == 152`, the old doctest's
  value); `"a fetch over the allowance is refused"` (the message begins
  `"the data to hand to the model is about 2 MB and the memory it may use is
  1 MB"`); `"physical memory is above zero on this place"`.
- [x] **Step 3: Run** `tools/bin/bazel test //engine/tests/memory:all` → fails
  to build (no `memory/memory.hpp`).
- [x] **Step 4: Implement** the group, its tests' BUILD and `sq_checks()`.
- [x] **Step 5: Run** `just test local engine` → PASS, Windows' group too on
  the next `just loop`.
- [x] **Step 6: Commit** `feat: the memory budget's rules in C++ (#82)`.

### Task 2: The session library: sizes and the memory limit

**Files:**
- Create: `engine/src/session/BUILD.bazel` (a `cc_library` as
  `engine/src/expr/BUILD.bazel`), `engine/src/session/session.hpp`,
  `engine/src/session/sizes.cpp`
- Create: `engine/tests/session/BUILD.bazel` (a program and its sanitized
  twin as `engine/tests/expr/BUILD.bazel`),
  `engine/tests/session/test_sizes.cpp`
- Modify: `engine/bazel/skipped_on_windows.txt` (both programs, every
  section that lists `expr_test`, the same reason);
  `engine/src/bindings/BUILD.bazel` (deps `//engine/src/session`,
  `//engine/src/memory`)

**Interfaces:**
- Consumes: Task 1's `sq::memory`.
- Produces, in `namespace sq::session` (`session/session.hpp`):
  - `std::uint64_t parse_size(std::string_view text);` — DuckDB's
    `DBConfig::ParseMemoryLimit`; a result of 0, a negative or DuckDB's
    refusal is `core::UserError` with the old `_split` message (`"'<text>' is
    not a size; a memory size is a number of bytes or a number with a unit
    DuckDB reads." ...`).
  - `std::uint64_t memory_limit(duckdb::ClientContext &context);` — the
    setting's value in bytes, `memory::unlimited` when DuckDB has none.
  - `void set_memory_limit(duckdb::Connection &con, std::uint64_t bytes);`

- [x] **Step 1: Write the failing tests**: `"a size DuckDB reads is its
  bytes"` (`"8GB" → 8'000'000'000`, `"1 KiB" → 1024`, `"512MiB"`); `"what
  is not a size is refused"` over `"0GB"`, `"8 XB"`, `""`, `"-1GB"`, each a
  `UserError` whose `message()` is the old text; `"a connection's limit
  reads back as set"` (`set_memory_limit(con, 1'000'000'000)` then
  `memory_limit(*con.context) == 1'000'000'000` within DuckDB's rounding,
  never below); a RapidCheck property `"any text is a size or a refusal"`.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/session:all` →
  fails to build.
- [x] **Step 3: Implement** the library, its BUILD files (release build and
  the sanitized twin as `expr`'s), the skip-list rows. List for Tomas, in
  the task's report, every text DuckDB's parser takes that the old `_UNITS`
  table refused, or the reverse (spec §4.1).
- [x] **Step 4: Run** `tools/bin/bazel test //engine/tests/session:all` and
  `just build local module` → PASS.
- [x] **Step 5: Commit** `feat: sizes and memory limits read by DuckDB (#82)`.

### Task 3: `sq.set_config` and `sq.get_config` on a C++ session

**Files:**
- Create: `engine/src/bindings/session.hpp`, `engine/src/bindings/session.cpp`
  (added to `bindings`' `srcs`, registered in `module.cpp`)
- Create: `src/sqlearn/_config.py` (the frozen `Config` dataclass and the two
  functions, each one call into `_native`), modify `src/sqlearn/__init__.py`,
  `src/sqlearn/_native.pyi`, `tests/public_api.txt`
- Create: `tests/library/test_config.py`
- Delete: `old_python/src/sqlearn/_config.py`,
  `old_python/tests/src/sqlearn/test__config.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces, in `namespace sq::bindings` (`bindings/session.hpp`):
  - `class Session` (one per process, `Session &session();`), under one
    `std::mutex`: `nb::object out() const;`, `std::optional<std::uint64_t>
    memory() const;`, `std::shared_ptr<duckdb::DuckDBPyConnection>
    user_connection() const;` (null when none),
    `std::shared_ptr<duckdb::DuckDBPyConnection> connection();` (the user's,
    else sqlearn's own, made by `DuckDBPyConnection::Connect(":memory:",
    false, {})` on first use, its limit `budget / 2`), `void set(...)` taking
    each field as present or not, `void reset();`. A Python object held is
    released outside the mutex (G1's GIL note).
  - `_native.set_config(out, connection, memory)` with a private sentinel for
    "left out", `_native.get_config() -> tuple[out, connection, memory]`,
    `_native._reset_session()`.
- `sqlearn.set_config`, `sqlearn.get_config`, `sqlearn.Config` as the old
  module's, docstrings and doctests kept.

- [x] **Step 1: Write the failing tests**, the old `test__config.py` rewritten
  for the new seam (each old test kept, by its old name):
  `test_connection_is_opened_once_and_reused`,
  `test_set_config_connection_is_used`,
  `test_set_config_out_keeps_the_connection`, `test_memory_is_kept_in_bytes`,
  `test_memory_that_is_not_a_size_is_refused` (`True`, `0`, `-1`, `1.5`,
  `"0GB"`, `"lots"`), `test_a_passed_connection_is_never_changed` (its
  settings and `duckdb_tables()` unchanged after `set_config`),
  `test_the_shared_connection_takes_half_the_budget`,
  `test_the_shared_connection_follows_a_new_budget`; and
  `test_config_from_another_thread_is_seen` (a thread's `set_config` seen by
  the main thread). A pytest fixture calls `_native._reset_session()` after
  each test.
- [x] **Step 2: Run** `just test local python` → the new tests fail (no
  `sq.set_config`).
- [x] **Step 3: Implement** the session, the bindings, `_config.py`; add the
  three public names to `public_api.txt`.
- [x] **Step 4: Run** `just build local module`, `just test local python` →
  PASS, the doctests of `_config.py` included.
- [x] **Step 5: Commit** `feat: sq.set_config and sq.get_config on the
  engine's session (#82)`.

### Task 4: The estimate and the check before a hand-over

**Files:**
- Create: `engine/src/session/estimate.cpp`,
  `engine/tests/session/test_estimate.cpp`
- Modify: `engine/src/session/session.hpp`,
  `engine/src/bindings/session.cpp` (private bindings for the tests)
- Create: `tests/library/test_memory.py`
- Delete: `old_python/src/sqlearn/_memory.py`,
  `old_python/tests/src/sqlearn/test__memory.py`

**Interfaces:**
- Consumes: Tasks 1 to 3.
- Produces, in `sq::session`:
  - `std::uint64_t estimate(duckdb::Connection &con, std::string_view
    from_sql, std::span<const std::string> columns, std::string_view feed);`
    — one aggregate query over `from_sql` (`count(*)` and, for each column
    whose type is a list, struct, map, union, varchar, blob, bit, bignum or
    variant, `coalesce(avg(strlen(CAST(col AS VARCHAR))), 0)`), then
    `memory::estimate`, masked for `"numpy"` and `"stream"`; 0 for no
    columns.
  - `void check(duckdb::Connection &con, std::string_view from_sql,
    std::span<const std::string> columns, std::string_view feed,
    std::uint64_t budget, bool user_connection);`
- Produces, in `sq::bindings`: `void warn_over_half_once(std::uint64_t limit,
  std::uint64_t budget);` (once per process, reset by `_reset_session`),
  called when the allowance is read on a user's connection; private
  `_native._memory_allowance()` and `_native._memory_check(relation,
  columns, feed)` for the Python tests, until G4 calls them.

- [x] **Step 1: Write the failing tests**: in C++, `"a fetch of numbers needs
  only the count"` and `"a text column counts its average length"` (`SELECT
  1.0 AS a, 'abcd' AS s`, pandas → 152); in Python, the old
  `test__memory.py`'s cases rewritten, by their old names, and
  `test_a_connection_with_no_limit_counts_as_half` (`SET memory_limit =
  '-1'`), `test_the_over_half_warning_is_given_once`.
- [x] **Step 2: Run** both suites → fail.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** `tools/bin/bazel test //engine/tests/session:all`,
  `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: the estimate and the check before a
  hand-over, in C++ (#82)`.

### Task 5: The bridge's depth from the session

**Files:**
- Modify: `engine/src/bindings/expressions.cpp` (the depth's source; the
  message at line ~974 names the session's limit, not "DuckDB's default of
  1000")
- Modify: `tests/library/test_bridge.py`

**Interfaces:**
- Consumes: Task 3's `session().connection()`.
- Produces: the bridge's parse reads `max_expression_depth` from the session
  connection's client context (ADR 0098).

- [x] **Step 1: Write the failing test**
  `test_the_bridge_follows_the_connections_expression_depth`: with
  `sq.set_config(connection=con)` and `con.execute("SET
  max_expression_depth = 2000")`, an expression nested 1,500 deep crosses;
  with the default it is the `SqlearnError` naming `max_expression_depth`.
- [x] **Step 2: Run** `just test local python` → the first half fails.
- [x] **Step 3: Implement** (the GIL rule: read the setting before taking
  any lock the bridge holds).
- [x] **Step 4: Run** `just test local python` → PASS; at the part's end,
  `just check local all`, `just verify local`, `just loop`.
- [x] **Step 5: Commit** `feat: the bridge reads the session's expression
  depth (#82)`.
