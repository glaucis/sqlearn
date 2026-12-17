---
type: task
tags: [change-detection, duckdb, write-count, signs, cache, views, implementation-plan]
summary: "Implementation plan for part 3 of change detection: keying DuckDB tables and views via a per-database write count, a bounded memory of signs, and bound-plan sign resolution, falling back to content hashing in doubt."
related: [docs/plans/archived/2026-12-16-change-detection.md, docs/specs/archived/change-detection.md, docs/questions/archived/change-detection-metadata.md, engine/src/session/reading.cpp, engine/src/session/session.hpp, engine/src/bindings/session.cpp]
mdindex: [type=0ebb42, tags=058886, summary=20de63, related=cad77e, qmd=58b65b]
qmd: {metadata: {type: task, tags: [change-detection, duckdb, write-count, signs, cache, views, implementation-plan], archived: false}}
---
# Knowing that data changed, part 3: group A, tables and views

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A DuckDB table or view nobody wrote to since its last key is keyed
with no read of its data (the spec's A1 to A4), and in any doubt the content
hash decides, never giving a stale answer.

**Architecture:** Three pieces in `engine/src/session`: the write count (a
commit hook on every connection of a database, the form the trial showed,
T1), the memory of signs (sign → the key last computed, process-wide, under
a lock), and the sign of a name (the table or view DuckDB resolves it to,
read from the bound plan with an explicit stack, T4 and T7). `key_named`
reads the sign before the data; an equal sign gives the remembered key; else
today's `content_key`, remembered unless in doubt.

**Tech Stack:** C++23 against DuckDB 2.0's public C++ API
(`ExtensionCallback`, `ClientContextState`, `MetaTransaction`, `Planner`,
`StatementProperties`), Catch2, RapidCheck, nanobind, pytest.

**Spec:**
[docs/specs/archived/change-detection.md](../../specs/archived/change-detection.md)
§4.1, §4.2, §4.5 (E1 uses Task 5's sign), §8; the trial's T1 to T8 and their
code in [the research](../../questions/archived/change-detection-metadata.md)'s
appendix, "The trial's code", the starting point for Tasks 1 and 4.

## Global Constraints

The [index plan](2026-12-16-change-detection.md)'s, all of them, and:

- Part 2's tests pass unchanged after every task; only their counts of full
  reads go down, and each lowered count is asserted.
- The hook never reads a per-database transaction in `TransactionCommit`:
  DuckDB has freed those that changed nothing (the trial's T1). It counts
  `MetaTransaction::ModifiedDatabase()` there, and notes the others at
  `StatementEnd`.
- A database's identity is (`instance_id`, the attachment's `oid`), the
  instance id sqlearn's own, from a process-wide counter (T3). No address and
  no name is ever part of a sign.
- Doubt (the spec's §4.2), each hashed and **nothing remembered**: a read
  with `!context.transaction.IsAutoCommit()`; a database whose catalog is not
  DuckDB's own (`!catalog.IsDuckCatalog()`, SQLite, PostgreSQL, a lake); the
  hook not installed on the database; a read-only file attachment **on
  Windows** (T5: not tried there).
- A view is trusted by signs only when its bound plan holds nothing outside
  the allowed list (Task 4); its sign holds the connection's settings and
  variables, all of them (Tomas, 2026-12-16: "Add the variables").
- The memory holds signs and keys only: no data, no reference to a user's
  object. Bound: 4096 entries, the least recently used forgotten first.

## Review Focus

1. A table read after a write to **another** table of its database: hashed
   once (the count moved), the same key, and the next read reads nothing.
2. `CREATE OR REPLACE VIEW v` in database `o` over a table in `memory`: the
   view's next read is hashed (`o`'s count moved, T7's post-review case).
3. A session reset (`_reset_session`) or a second process: the memory is
   empty and the first read hashes.
4. The same name read on two connections of one database with different
   `TimeZone` settings: two memory entries, never one shared.
5. The memory full (4097 distinct tables read): the oldest entry is
   forgotten and its next read hashes, with the right key.

---

### Task 1: The write count

**Files:**

- Create: `engine/src/session/writes.hpp`, `engine/src/session/writes.cpp`
  (add to `//engine/src/session:session` and its `sq_tidy_tests`)
- Create: `engine/tests/session/test_writes.cpp` (add to `:test_session` and
  its tidy tests)

**Interfaces:**

- Produces, in `namespace sq::session`:
  - `struct DatabaseId { std::uint64_t instance; std::uint64_t oid; auto
    operator<=>(const DatabaseId &) const = default; };`
  - `void install_write_count(duckdb::DatabaseInstance &db);` registers the
    hook (an `ExtensionCallback` adding a `ClientContextState` to each new
    connection, then to each of `ConnectionManager::GetConnectionList()`);
    a second call adds nothing.
  - `std::optional<WriteCount> write_count(duckdb::ClientContext &context,
    const duckdb::AttachedDatabase &db);` with `struct WriteCount {
    DatabaseId id; std::uint64_t count; };`; `std::nullopt` when the hook is
    not installed on the context's instance. Reads the count only, never the
    data.

- [x] **Step 1:** Port the trial's cases as named tests:
  `TEST_CASE("each committed write moves its database's write count",
  "[writes]")` (the trial's 15 write rows and Task 3's post-review rows,
  one `SECTION` each, each asserting a move of exactly 1, `DROP` then
  `CREATE` 2), `"no read, setting, variable, rollback, failed or
  uncommitted write moves it"` (each asserting 0),
  `"a temporary table's write moves its own connection's temp alone"`,
  `"an attachment never shares its identity, an address may"` (20 rounds;
  5 instances, distinct `instance`), `"install twice counts once"`.
- [x] **Step 2:** Stubs returning `std::nullopt`; run
  `tools/bin/bazel test //engine/tests/session:session_test`; expected: each
  case fails on its assertion.
- [x] **Step 3:** Implement from the trial's `trial_writes.cpp`, counting by
  `DatabaseId`; walks need no stack here. Run the same; expected: passes.
- [x] **Step 4:** `tools/bin/bazel test
  //engine/tests/session:session_test_sanitized` (macOS, the full tier's
  target, run by hand here because the trial's first hook read freed
  memory); expected: passes. (First passed in the final fix wave, after the
  build under the locked Clang was fixed: 98 cases, no sanitizer report.)
  Commit `feat: count each database's writing commits (#115)`.

### Task 2: The memory of signs

**Files:**

- Create: `engine/src/session/signs.hpp`, `engine/src/session/signs.cpp`
- Create: `engine/tests/session/test_signs.cpp`

**Interfaces:**

- Produces, in `namespace sq::session`:
  - `struct Sign { std::vector<std::string> parts; auto operator<=>(const
    Sign &) const = default; };` the sign as comparable text parts, each part
    one fact (`"db:<instance>:<oid>:<count>"`, `"setting:<name>=<value>"`,
    ...), sorted.
  - `class SignMemory` with `std::optional<ContentKey> recall(const
    std::string &source, const Sign &sign);` (the key when `source`'s
    remembered sign equals `sign`), `void remember(const std::string
    &source, Sign sign, ContentKey key);`, `void forget_all();`,
    `std::size_t size() const;`, a `std::mutex` inside, bound 4096 (LRU).
  - `SignMemory &signs();` the process's one memory.
- Produces, on the module: `_forget_signs()`, and `_fresh_key` (part 2)
  now calls `forget_all` around its read so it is the full hash.

- [x] **Step 1:** Tests: `"an equal sign recalls the remembered key"`, `"any
  differing part forgets nothing and recalls nothing"`, `"a source
  remembered again replaces its entry"`, `"the 4097th source forgets the
  least recently used"` (Review Focus 5), `"forget_all empties it"`, and an
  `rc::prop`: over random remember and recall sequences the memory never
  recalls a key for a sign it was not given with.
- [x] **Step 2:** Stubs; run; expected: fail on assertions. Implement;
  run; expected: passes. Commit `feat: a memory of signs, bounded (#115)`.

### Task 3: The sign of a table, and `key_named` using it

**Files:**

- Create: `engine/src/session/sources.hpp`, `engine/src/session/sources.cpp`
- Modify: `engine/src/session/reading.cpp` (`key_named`),
  `engine/src/session/session.hpp`
- Modify: `engine/src/bindings/session.cpp` (install the count on the
  session's own connection and on a user's connection when
  `set_config(connection=...)` takes it)
- Test: `engine/tests/session/test_sources.cpp`, part 2's Python tests

**Interfaces:**

- Produces, in `namespace sq::session`:
  - `struct Resolved { std::vector<TableRef> tables; std::vector<DatabaseId>
    read_databases; std::vector<std::string> doubts; };` with `TableRef {
    DatabaseId db; std::string schema; std::string table; }`: what a query
    reads, from `Planner::CreatePlan`'s bound plan (never the optimized
    one, T8) walked with an explicit stack, and `Planner::properties.
    read_databases`; `doubts` names each node or function outside the
    allowed list (Task 4 fills the list; here every non-table leaf is a
    doubt).
  - `Resolved resolve(duckdb::ClientContext &context, std::string_view sql);`
  - `std::optional<Sign> sign_of(duckdb::ClientContext &context, const
    Resolved &resolved);` `std::nullopt` in doubt: any `doubts`, an open
    transaction, a catalog not DuckDB's, a count not installed, a read-only
    file attachment on Windows (`#ifdef _WIN32`).
- `key_named` for `Named::table`: resolve, sign, recall; else
  `content_key`, then remember unless `sign_of` gave `std::nullopt`. The
  sign is read before `content_key` runs. A file table's storage read for
  the changed-in-place warning (#50) stays as it is.

- [x] **Step 1:** C++ tests: `"a table nobody wrote to is keyed with no
  read"` (`full_reads()` unchanged on the second read), `"a write to another
  table of its database hashes it once, with the same key"` (Review
  Focus 1), `"a read inside an open transaction is hashed and nothing is
  remembered"` (the trial's T6 sums; after `COMMIT` the next key is the new
  data's), `"a temporary table over a real one is another entry"`, `"USE
  resolves to another entry"`, `"a file detached and another attached under
  its name is hashed"`.
- [x] **Step 2:** Run; expected: fail on assertions (today every read hashes).
- [x] **Step 3:** Implement. Run the C++ tests and `just test local python`;
  expected: passes, part 2's counts lowered where a sign now saves the read
  (change each count with the reason in the commit).
- [x] **Step 4:** Commit `feat: a table nobody wrote to is keyed with no
  read (#115)`.

### Task 4: Views, the allowed list, settings and variables

**Files:**

- Modify: `engine/src/session/sources.cpp`, `engine/src/session/signs.cpp`
- Test: `engine/tests/session/test_sources.cpp`, part 2's view tests

**Interfaces:**

- The allowed list (`sources.cpp`, one `constexpr` table): plan nodes
  `LOGICAL_GET` over a table, `PROJECTION`, `FILTER`, joins,
  `AGGREGATE_AND_GROUP_BY`, `ORDER_BY`, `LIMIT`, `DISTINCT`, set operations,
  `WINDOW`, `CTE_REF`, `MATERIALIZED_CTE`; functions: DuckDB's built-in
  scalar and aggregate functions whose `FunctionStability` is
  `CONSISTENT`. Anything else is a doubt by name.
- The sign of a view adds `"setting:<name>=<value>"` for every row of
  `duckdb_settings()` and `"variable:<name>=<value>"` for every row of
  `duckdb_variables()`, and `"db:..."` for every database of
  `read_databases` (the view's own and a macro's, T7).

- [x] **Step 1:** Tests: `"a view nobody wrote under is keyed with no
  read"`, `"a view redefined in another database is hashed"` (Review
  Focus 2), `"a view holding random(), now(), nextval or a Python function
  is hashed on every read"`, `"a setting or a variable changed under a view
  hashes it"` (T8's `from_year`), `"two connections with different
  TimeZone keep two entries"` (Review Focus 4).
- [x] **Step 2:** Run; expected: fail. Implement. Run C++ and Python;
  expected: passes. Commit `feat: a view keyed by its sources, settings and
  variables (#115)`.

### Task 5: A database file attached again (A2)

*Steps below withdrawn on 2026-12-17, built on the branch and withdrawn
before merge: the facts at the path and the file DuckDB has open can differ (a
rename over the path while attached). Built instead: a file attached again is
hashed once (the spec's A2 note).*

- [x] **Built instead:** tests `"a file attached again is hashed once, then
  keyed with no read"`, `"a file written by another instance between two
  attachments is hashed"`, `"a copy of the same database moved over the path
  while attached is hashed"`, `"an in-memory database attached again is
  hashed"`. Commits `ea0aefe0` (withdrawn) and `a6a7464d`.

**Files:**

- Modify: `engine/src/session/sources.cpp`, `engine/src/session/reading.cpp`
- Test: `engine/tests/session/test_sources.cpp`

**Interfaces:**

- A file table's sign also holds the database file's and its `.wal`'s facts
  (part 4's `file_facts`; until part 4, path, size and modification time) and
  `SingleFileBlockManager::GetCheckpointIteration()`, so an entry made in
  one attachment can be recalled in the next only when they are all equal
  and the file was not "too fresh" (§4.3's rule) when remembered.

- [ ] **Step 1 (withdrawn, not to be done as written):** Tests:
      `"a file attached again unchanged is keyed with no read"`,
      `"a file written by another process between two attachments is hashed"` (a
      `subprocess`-free C++ test: a second `duckdb::DuckDB` on the file while
      the first has detached it),
      `"a file written within the same second it was remembered is hashed"`.
- [ ] **Step 2 (withdrawn, not to be done as written):** Run; fail;
  implement; pass. Commit `feat: a database file attached again is known by
  its facts (#115)`.

### Task 6: The five places

- [x] **Step 1:** `just check local all`, `just test local engine python`,
  `just verify local`, `just loop`; skip lists as part 2's Task 7 says.
  Under MSVC, `writes.cpp` and `sources.cpp` call DuckDB core only (the
  bindings rule in the index plan's constraints).
- [x] **Step 2:** A fresh reviewer of the whole part against this plan's
  Review Focus; its fixes tested red then green. Tick this plan, set the
  index plan's state, `HANDOFF.md`; commit. A push on Tomas's word.
- The final review's fix wave ran (2026-12-17, ruling 14): the build under
  the locked Clang, a session reset forgetting the signs, each lowered count
  asserted, a plain table filed by its connection's settings, no lock on a
  commit that wrote nothing, and these documents.
- Checks at the fix wave's tip (2026-12-17): `just check local all`,
  `just verify local`, `//engine/tests/session:session_test_sanitized` (99
  cases, no report) and `just loop` on macOS, Linux arm64 and Windows arm64,
  all passed. Not pushed, not merged.
