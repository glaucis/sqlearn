---
type: task
tags: [change-detection, testing, content-hash, duckdb, catch2, hypothesis, rapidcheck]
summary: "Implementation plan for part 2 of the change-detection work: add a full-read counter and key oracle, then write tests for every case of spec §4.6 that pass on today's content hash and file key, with two strict expected failures for part 4."
related: [docs/specs/archived/change-detection.md, docs/plans/archived/2026-12-16-change-detection.md, docs/questions/archived/change-detection-metadata.md, tests/library/test_inputs.py, engine/tests/session/test_keys.cpp, engine/src/session/session.hpp, engine/src/session/keys.cpp, engine/src/bindings/inputs.cpp, GLOSSARY.md, HANDOFF.md, engine/bazel/skipped_on_windows.txt]
mdindex: [type=0ebb42, tags=42ec9d, summary=2accee, related=1f2329, qmd=cc9a9d]
qmd: {metadata: {type: task, tags: [change-detection, testing, content-hash, duckdb, catch2, hypothesis, rapidcheck], archived: false}}
---
# Knowing that data changed, part 2: the tests, proving today's hash

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every case of the spec's §4.6 is a test that passes today, on G2's
content hash and file key, before any sign replaces either; each test also
counts the full reads, so parts 3 to 5 show where a sign saved one.

**Architecture:** One seam counts the full reads (each content hash), and one
oracle gives the key a fresh session computes. The tests read through the
public reading seam (`engine.read`, as `tests/library/test_inputs.py` does)
and assert, after every change, that the key equals the oracle's and that it
changed exactly when the data did. Two cases today's file key gets wrong are
written now and marked as expected failures, fixed by part 4.

**Tech Stack:** C++23, Catch2, RapidCheck (`engine/tests/session`), nanobind,
pytest, Hypothesis (`tests/library`), Bazel under `just`.

**Spec:**
[docs/specs/archived/change-detection.md](../../specs/archived/change-detection.md)
§4.6 and §8 ("the test seam that counts reads"); the trial's findings in
[the research](../../questions/archived/change-detection-metadata.md), "The
trial".

## Global Constraints

The [index plan](2026-12-16-change-detection.md)'s, all of them, and:

- No production behaviour changes in this part: only the read counter and the
  oracle's seam are added. Every new test passes on today's code, except the
  two marked `xfail(strict=True)` in Task 4.
- Tests are named in `GLOSSARY.md`'s terms (data key, content hash, stable
  key), in the style of `test_inputs.py` (`test_a_..._gets_a_new_key`).
- No test reads the network: remote files stay as G2's tests cover them; a
  table of SQLite or PostgreSQL needs an extension not installed, so it is
  named under "Not covered" in the report, never downloaded.
- Each new test names the one change to the source that would make it fail
  (the testing skill's `existing-code.md`, "Proving red by naming the
  break"), written in the commit's body.

## Review Focus

1. A key read twice with no change between the reads: the same key and, today,
   two full reads (the count part 3 lowers).
2. A change and its undoing (A, B, A): three keys, the first and last equal,
   the middle one different.
3. A change inside a transaction the user left open, read through that
   connection: the key equals what that connection sees, not the committed
   data.
4. The same data under two names (a table and a view over it): one key.
5. An empty table, and a table with one row: keys that differ, and differ
   from each other's after one insert.

---

### Task 1: The read counter and the oracle

**Files:**

- Modify: `engine/src/session/session.hpp`, `engine/src/session/keys.cpp`
- Modify: `engine/src/bindings/inputs.cpp` (two functions on the module)
- Test: `engine/tests/session/test_keys.cpp`, `tests/library/test_inputs.py`

**Interfaces:**

- Produces, in `namespace sq::session`:
  - `std::uint64_t full_reads() noexcept;` the number of content hashes
    computed in this process (`content_key` calls that ran their query), an
    atomic counter never reset.
- Produces, on the module: `_full_reads() -> int`, and
  `_fresh_key(data: object) -> tuple` (the key `read(data)` gives with the
  memory of signs not consulted; until part 3 the same path as `read`).
- Produces, in `tests/library/conftest.py` (create it if absent): fixtures
  `reads` (a callable returning `engine._full_reads()` since the test began)
  and `oracle` (`engine._fresh_key`).

- [x] **Step 1:** In `test_keys.cpp`, `TEST_CASE("every content hash is one
  full read", "[keys]")`: `full_reads()` before, two `content_key` calls on
  one table, `full_reads()` after is the first plus 2; a refused query (the
  existing "a query DuckDB refuses is named" input) adds 0.
- [x] **Step 2:** Add `full_reads` returning 0; run `tools/bin/bazel test
  //engine/tests/session:session_test`; expected: the new case fails on its
  assertion.
- [x] **Step 3:** Count in `content_key` after its hashing query succeeds.
  Run the same command; expected: passes.
- [x] **Step 4:** In `test_inputs.py`,
      `test_each_read_of_a_table_is_one_full_read` (`reads()` is 2 after reading
      a table twice) and `test_the_fresh_key_equals_the_read_key` (for a table,
      a frame and a file). Bind `_full_reads` and `_fresh_key`;
      `just build local module`; `just test local python`; expected: passes.
- [x] **Step 5:** `just check local all`; commit
  `test: count content hashes, and an oracle for the data key (#115)`.

### Task 2: Group A, the tables and views

**Files:**

- Create: `tests/library/test_change_tables.py`
- Test: the same

**Interfaces:**

- Consumes: Task 1's `reads`, `oracle`.
- Produces: `tests/library/_changes.py` with `assert_key(data, *, changed:
  bool, before: tuple | None)`: reads `data`, asserts its key equals
  `oracle(data)`, and equals `before` exactly when `changed` is false;
  returns the key.

Every test below reads before and after the change with `assert_key`, and
asserts `reads()` equals the number of reads it made (today each read hashes).

- [x] **Step 1:** Write the cases of the spec's §4.6 for A1 to A4, one test
  each, in the session's connection and on a user connection passed by
  `sq.set_config(connection=...)`:
  - `test_a_rename_chain_never_gives_a_stale_key` (Tomas's case: `a`, `b`,
    `c`; learn from `a`; `a` renamed `d`, then `c` renamed `a`; in one
    transaction and in two; `read("d")` equals the first key; the old `c`
    filled with `a`'s exact values gives the first key again, which is
    right: same content, same key);
  - `test_a_table_dropped_and_made_again_with_its_row_count_gets_a_new_key`;
  - `test_a_value_changed_and_changed_back_gets_its_first_key_again`
    (A, B, A);
  - `test_a_rolled_back_write_keeps_the_key`;
  - `test_a_read_inside_an_open_transaction_keys_what_it_sees` and
    `test_a_read_through_an_older_snapshot_then_after_it_ends` (the
    trial's T6, A's sums 1 then 101 by the end);
  - `test_a_write_from_another_connection_a_cursor_an_appender_or_a_thread_gets_a_new_key`
    (parametrised: `con.cursor()`, `con.append`, a second `duckdb.connect` to
    the same file, a `threading.Thread`);
  - `test_use_another_schema_keys_the_table_it_resolves_to`;
  - `test_a_file_detached_and_another_attached_under_its_name_gets_a_new_key`;
  - `test_the_same_file_attached_twice_has_one_key` and
    `test_a_file_attached_read_only_is_keyed_by_its_content`;
  - `test_a_temporary_table_over_a_real_one_is_keyed_while_it_exists`;
  - `test_a_view_redefined_gets_a_new_key`, `test_a_view_over_a_view`,
    `test_a_view_reading_a_file_a_frame_a_table_function_or_random`
    (`random()`: two reads, two different keys);
  - `test_a_setting_changed_under_a_view_gets_a_new_key` (`TimeZone` with a
    `now()::DATE`-free timestamp cast, and `search_path` moving the name);
  - `test_a_variable_changed_under_a_view_gets_a_new_key` (the trial's T8,
    Tomas's "Add the variables": `getvariable('from_year')` 2024 then 2020);
  - `test_a_table_and_a_view_over_it_share_a_key` (Review Focus 4);
  - `test_an_empty_table_and_one_row_have_different_keys` (Review Focus 5).
- [x] **Step 2:** Run `just test local python`; expected: all pass (today
  every read hashes). A failure is a bug in today's key: follow the testing
  skill's `failing-test.md`, fix it before the next step, and name it in the
  report.
- [x] **Step 3:** `just check local all`; commit
  `test: every change to a DuckDB table or view gives a new key (#115)`,
  with each test's named break in the body.

### Task 3: Group A in C++, and the C API

**Files:**

- Modify: `engine/tests/session/test_keys.cpp`

- [x] **Step 1:** Three cases through `content_key` on a `duckdb::Connection`,
  the paths Python does not reach: `TEST_CASE("a write through the C++
  appender gives a new content key")`, `"... through the C API's
  duckdb_query and appender ..."` (a `duckdb_connection` is a
  `Connection *`, as the trial did) and `"... from a thread during a
  read ..."` (a second thread inserts while the first hashes; the key equals
  one of the two contents' keys, never a third).
- [x] **Step 2:** `tools/bin/bazel test //engine/tests/session:session_test`;
  expected: passes. Commit `test: writes through the C++ and C APIs give a
  new key (#115)`.

### Task 4: Group B, local files

**Files:**

- Create: `tests/library/test_change_files.py`

- [x] **Step 1:** One test each, for a file and for a glob:
  `test_a_file_touched_without_change_keeps_its_content` (the key may move;
  the oracle's equals it), `test_a_file_replaced_by_rename_gets_a_new_key`,
  `test_a_file_deleted_and_made_anew_gets_a_new_key`,
  `test_a_glob_gaining_or_losing_a_file_gets_a_new_key`,
  `test_a_file_on_a_shared_folder_gets_a_new_key` (skipped unless the test
  folder is on virtiofs, `os.statvfs` type or `/proc/mounts`; it runs in the
  Linux machine on the checkout's share).
- [x] **Step 2:** Two cases today's key gets wrong, marked
  `@pytest.mark.xfail(strict=True, reason="part 4: the change time")`:
  `test_a_file_rewritten_at_the_same_size_with_its_time_put_back_gets_a_new_key`
  (write, keep `os.stat`'s `st_mtime_ns`, rewrite the same size,
  `os.utime(ns=...)` back) and
  `test_a_file_rewritten_within_one_clock_tick_gets_a_new_key` (two
  same-size writes with the same `st_mtime_ns`, found by writing in a loop
  until two consecutive writes share it, at most 2000 tries, as the trial
  did; skipped where none share it in 2000, which macOS and Linux showed).
- [x] **Step 3:** `just test local python`; expected: all pass, the two
  marked ones as expected failures. Commit
  `test: local files changed in each way the trial found (#115)`.

### Task 5: Relations, and what stays hashed

**Files:**

- Create: `tests/library/test_change_relations.py`

- [x] **Step 1:** `test_a_relation_over_a_changed_table_gets_a_new_key`,
  `test_a_relation_of_a_cursor_over_a_changed_table_gets_a_new_key`,
  `test_a_relation_with_a_variable_changed_gets_a_new_key`,
  `test_a_relation_joining_a_frame_gets_a_new_key_when_the_frame_changes`,
  and `test_an_arrow_dataset_is_hashed_on_every_read` (Tomas: "Keep them
  hashed": two reads, two full reads; a filtered dataset over the same
  files keyed by its 4 rows, not the 8).
- [x] **Step 2:** `just test local python`; expected: passes. Commit
  `test: relations and datasets against the content hash (#115)`.

### Task 6: Generated sequences

**Files:**

- Create: `tests/library/test_change_sequences.py`
- Modify: `engine/tests/session/test_keys.cpp`

- [x] **Step 1:** A Hypothesis `RuleBasedStateMachine` over one connection
  with tables `a`, `b` and a view `v` over `a`: rules insert, update, delete,
  rename (between `a`, `b` and a spare name), drop and create, begin, commit,
  rollback, `SET VARIABLE`, `SET TimeZone`, `CREATE OR REPLACE VIEW`; the
  invariant after every rule: for each of `a`, `b`, `v` that exists,
  `read(name).key == oracle(name)`, and equals the key a model (the rows
  fetched with `ORDER BY` rowid) gave last exactly when the model's rows are
  the same. `@settings(database=None, max_examples=200)`, as
  `test_bridge.py` sets `database=None`; no profile exists in the project
  yet, and the longer weekly run is left to part 3's RapidCheck property.
  Failing examples found are kept as fixed cases (`@example`).
- [x] **Step 2:** In `test_keys.cpp`, an `rc::prop` over random sequences of
  `INSERT`, `UPDATE`, `DELETE` and rollbacks: the content key equals the key
  of a second database holding the same rows, built from scratch.
- [x] **Step 3:** `just test local python engine`; expected: passes. Commit
  `test: generated changes never give a stale key (#115)`.

### Task 7: The five places

- [x] **Step 1:** `just verify local`, then `just loop`; a new test that
  cannot run on a place joins that place's skip list in the same commit
  (`engine/bazel/skipped_on_windows.txt`, the Linux list; HANDOFF's trap:
  the lists are checked on GitHub alone).
- [x] **Step 2:** Tick this plan, set part 2's state in the index plan, move
  its line in `HANDOFF.md` to "Just finished"; commit `docs: part 2 of
  #115 done (#115)`. A push and GitHub's run on Tomas's word.
