---
type: task
tags: [change-detection, trial, spike, duckdb, commit-hook, implementation-plan]
summary: "Part 1 plan for issue #115: a throwaway trial on a branch never merged that shows or refutes each unproven point of the change-detection spec (the commit hook, database identity, the file lock, a view's sources, httpfs's tag, datasets, file facts per platform) and writes the findings down."
related: [docs/plans/2026-12-16-change-detection.md, docs/specs/change-detection.md, docs/questions/change-detection-metadata.md, engine/src/session/session.hpp, engine/src/bindings/inputs.cpp, engine/tests/session/BUILD.bazel]
qmd: {metadata: {type: task, tags: [change-detection, trial, spike, duckdb, commit-hook, implementation-plan], archived: false}}
mdindex: [qmd=c74840]
---
# Knowing that data changed, part 1: the trial

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each unproven point of the spec shown or refuted by an experiment,
and the findings written into the research page and the spec.

**Architecture:** A throwaway: code on the branch `trial-115`, in its own
worktree, **never merged and deleted at the end**. Only the findings (two
documents) land on `main`. The trial code is not test-driven, not reviewed
as product code and never joins a check; each experiment's output is the
evidence, pasted into the findings.

**Tech Stack:** C++23 against DuckDB 2.0's public extension API, a nanobind
binding for the Python paths, Catch2 in the session test program, Python
scripts run with `.venv/bin/python -I`.

**Spec:** [docs/specs/change-detection.md](../specs/change-detection.md)
(§4.2, §4.3, §5 part 1)

## Global Constraints

The [index plan](2026-12-16-change-detection.md)'s, all of them. The trial's
own:

- Nothing of the branch `trial-115` is merged; `main` gets documents only.
- Nothing is timed: a trial shows whether, never how fast.
- Task 6 installs DuckDB's `httpfs` extension, a download: **ask Tomas first,
  with its size and source**; without his word the task records "not tried"
  and B2 stays hashed.
- A point counts as **shown** only by an experiment's output, as **refuted**
  by a counter-example, and stays **unverified** otherwise; reading DuckDB's
  source shows nothing by itself.

## Review Focus

A trial has no users. Its one risk is a point called shown that was not:
the findings' reviewer checks each "shown" against its pasted output.

---

### Task 1: The branch, and a write count that can be read

**Files (on `trial-115` only):**
- Create: `engine/src/session/trial_writes.hpp`, `trial_writes.cpp`; add
  both to `engine/src/session/BUILD.bazel`'s `session` library
- Modify: `engine/src/bindings/inputs.cpp` (two functions on the module)
- Create: `engine/tests/session/test_trial_writes.cpp`, added to the
  session test program's sources

**Interfaces:**
- Produces, in `namespace sq::session::trial`:
  - `void install(duckdb::DatabaseInstance &db);` — registers an
    `ExtensionCallback` (`DBConfig::GetCallbackManager().Register(...)`)
    whose `OnConnectionOpened` adds a `ClientContextState` to the new
    connection, then adds the same state to every connection of
    `ConnectionManager::GetConnectionList()`; calling it twice adds nothing.
  - `std::uint64_t writes(duckdb::DatabaseInstance &db, std::string_view
    database);` — the count of commits that wrote to the attached database
    of that name; `temp` for the calling connection's temporary database.
  - The state's `TransactionCommit(MetaTransaction &, ClientContext &)` adds
    one for each attached database whose transaction in the meta-transaction
    is not read-only (`MetaTransaction::TryGetTransaction(db)` and
    `Transaction::IsReadOnly()`, since `ModifiedDatabase()` leaves the
    temporary database out).
- Produces, on the Python module beside `read`: `_trial_install(con)` and
  `_trial_writes(con, database: str) -> int`.

- [ ] **Step 1:** Make the worktree and branch `trial-115` from `main`
  (superpowers:using-git-worktrees); `bash tools/fetch.sh` in it.
- [ ] **Step 2:** Write the hook, the two functions and the bindings.
- [ ] **Step 3:** In `test_trial_writes.cpp`, one case: `install`, `CREATE
  TABLE t`, `INSERT`, and `writes(db, "memory")` went up by two; a `SELECT`
  leaves it. Run `tools/bin/bazel test //engine/tests/session:all`; expected:
  passes. If the hook is never called, stop: that refutes the design (Task
  8's rule).
- [ ] **Step 4:** `just build local module`, then in Python
  `_trial_install(con)`, a write through `con.execute`, and `_trial_writes`
  went up. Commit on `trial-115`.

### Task 2: Every way to write is seen, and only writes

**Files:** `engine/tests/session/test_trial_writes.cpp`; a script
`trial/writes.py` on the branch.

- [ ] **Step 1:** C++ cases, each asserting the count's move. **Up by at
  least one:** `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `ALTER TABLE …
  RENAME`, `DROP` and `CREATE` under the same name, `CREATE OR REPLACE
  VIEW`, `COPY … FROM`, `MERGE`, `duckdb::Appender`, the C API
  (`duckdb_query`, `duckdb_appender_*`), an explicit `BEGIN … COMMIT`, a
  write from a second `Connection`, a connection opened **after**
  `install`, `CHECKPOINT`. **Not at all:** a `SELECT`, a `BEGIN … ROLLBACK`
  holding a write, a write still uncommitted (read the count before
  `COMMIT`), a `SET`, a `SET VARIABLE`.
- [ ] **Step 2:** `trial/writes.py`: the same through duckdb-python's
  default connection (`duckdb.sql`), `con.cursor()`, `con.execute`,
  `executemany`, `con.append`, `con.register` then `CREATE TABLE AS`, and a
  write from a second thread.
- [ ] **Step 3:** Record each path as shown or refuted, with the output.
  Note what `CHECKPOINT` and a `CREATE TEMP TABLE` do to the count of the
  main database (a needless move is allowed; write it down).

### Task 3: Which database, and an identity never reused

**Files:** `test_trial_writes.cpp`, `trial/databases.py`.

- [ ] **Step 1:** Two attached files and the in-memory database: a write to
  one moves that one's count alone. A temporary table's write moves `temp`
  alone, and only for its connection. A write to sqlearn's private database
  (`__sqlearn_feed`, a stream copied through `read`) moves no other count.
- [ ] **Step 2:** `DETACH` a file and `ATTACH` another under the same name,
  twenty rounds: find a value that is never the same for two attachments
  (`duckdb_databases()`'s `database_oid`, read where DuckDB hands it out in
  its source to learn whether reuse is impossible or only unseen; else an
  id the trial mints itself on first sight of an `AttachedDatabase`). An
  address must not be it: show an address reused, if one is.
- [ ] **Step 3:** `USE` another schema and database: the name `t` resolves
  to another table; record how the resolved table (database, schema, name)
  is read for a one-part name, a temporary table over it included.

### Task 4: The lock, and the open transaction

**Files:** `trial/lock.py`, `trial/transactions.py`.

- [ ] **Step 1:** A file attached read-write here: a second process
  (`subprocess`, the same `.venv`) that opens it to write is refused; one
  that opens it read-only is refused or not (record). Then attached
  read-only here: can a second process write it? On macOS, in the Linux
  machine (`just test linux-vm`'s machine, by hand over its share) and on a
  shared folder (virtiofs).
- [ ] **Step 2:** The stale answer the spec's doubt rule prevents, built on
  purpose: connection A holds `BEGIN` with a snapshot; B commits a write; a
  key taken through A is the old data's under the new count. Show that
  `context.transaction.IsAutoCommit()` is false there and true outside, and
  that a transaction holding its own uncommitted write reads the same way.

### Task 5: What a view and a relation read

**Files:** `engine/src/session/trial_sources.cpp` (+ header, binding
`_trial_sources(con, sql: str) -> list[str]`), `trial/sources.py`.

**Interfaces:**
- Produces `std::vector<std::string> sources(duckdb::Connection &con,
  std::string_view sql);` — binds `sql` (no execution) and walks the logical
  plan with an explicit stack, giving one line a leaf: a table as
  `table:<database>.<schema>.<name>`, anything else as `other:<what>`.

- [ ] **Step 1:** Write `sources` and its binding.
- [ ] **Step 2:** Run it on: a table; a view; a view over a view over two
  tables of two attached databases; a join of a table, a Parquet file and a
  pandas frame by its Python name; `read_csv(...)`; a CTE; a subquery; a
  temporary table over a real one.
- [ ] **Step 3:** What binding hides. For each, record whether anything in
  the bound plan still shows it: `random()`, `now()`, `nextval('s')`,
  `getvariable('k')`, a scalar macro, a table macro, a Python function made
  by `con.create_function` (and what re-registering it commits to), a
  setting read by `current_setting`.
- [ ] **Step 4:** A relation: `con.sql(...)`, `con.table("t").filter(...)`,
  a relation of a cursor: the text `sql_query()` gives, and `sources` of it.
- [ ] **Step 5:** `duckdb_settings()`: its row count, whether any value
  moves by itself between two reads with nothing set.

### Task 6: A remote file's facts (needs Tomas's word for `httpfs`)

**Files:** `trial/remote.py` (a local server on `127.0.0.1`, Python's
`http.server` with a handler that sets `ETag`, `Last-Modified` and `Date` as
each case needs and counts the requests it gets).

- [ ] **Step 1:** Ask Tomas: `INSTALL httpfs` downloads the extension from
  DuckDB's server (give the size the server reports). Without his word, or
  if sqlearn's build refuses the extension (#114), record "not tried" and
  skip to Task 7.
- [ ] **Step 2:** Through DuckDB's file system in C++ (`FileSystem::OpenFile`
  on the URL, `GetVersionTag`, `GetLastModifiedTime`, `GetFileSize`), a
  binding `_trial_remote(con, url) -> (tag, modified, size)`: what each of
  a strong tag, a weak tag (`W/`), none, and no `Last-Modified` gives; how
  many requests the server saw, and that none carried the body.
- [ ] **Step 3:** The cache: change the server's content and tag between
  two calls, with `enable_http_metadata_cache` on and off, and with any
  other cache setting `duckdb_settings()` lists for HTTP: does the second
  call reach the server? Find the way to ask past every cache, or record
  that none exists.

### Task 7: Datasets, and a file's facts on each place

**Files:** `trial/dataset.py`, `trial/facts.py` (or a small C++ program
where Python cannot read a fact).

- [ ] **Step 1:** `pyarrow.dataset`: from a folder of Parquet files, the
  file list (`.files`), the schema, the partitioning, a filter
  (`.filter(...)`): which attributes give them, and how a dataset over
  tables in memory is told from one over files. Does DuckDB read the same
  files the list names?
- [ ] **Step 2:** `trial/facts.py`, run on macOS, in the Linux machine (its
  own disk and the virtiofs share) and in the Windows VM: for one file,
  each fact of the spec's §4.3 table as the system gives it (on Windows the
  file index and `FILE_BASIC_INFO`'s `ChangeTime`); then the experiments: a
  rewrite of the same size in a tight loop (the smallest step of the
  modification time seen), `touch` to an old time (does the change time
  move?), replace by rename (does the identity number?), delete and make
  anew (the creation time).
- [ ] **Step 3:** `parquet_file_metadata` and `parquet_metadata` on a large
  file: the row count and the column statistics, read with no data page
  (the bytes read, from DuckDB's profiling output, not timed).
- [ ] **Step 4:** Stop the Linux machine and suspend the Windows VM if this
  task started them by hand (`HANDOFF.md`, traps).

### Task 8: The findings, and the end of the branch

**Files (on `main`):**
- Modify: `docs/questions/change-detection-metadata.md` (a section "The
  trial", one entry a point: shown, refuted or unverified, with the output
  that says so and the place it ran on; the scripts in the appendix)
- Modify: `docs/specs/change-detection.md` (each rule the trial refuted
  changed to "stays hashed", with the reason; each "to be shown by the
  trial" replaced by what it showed)
- Modify: `docs/plans/2026-12-16-change-detection.md` (part 1's state),
  `HANDOFF.md`

- [ ] **Step 1:** Write the findings. **If the commit hook failed any path
  of Task 2 that a user can reach, write that first and stop: group A
  stays hashed and the design goes back to Tomas.**
- [ ] **Step 2:** A fresh reviewer checks every "shown" against its pasted
  output and every changed rule of the spec against the finding (the
  brief: the two documents, this plan, `docs/agents/background-work.md`'s
  rules, read-only).
- [ ] **Step 3:** `just fmt local all`, `just check local links`,
  `just check local all`; commit the documents on `main` with this plan's
  ticks.
- [ ] **Step 4:** Remove the worktree and delete `trial-115`; check that
  nothing of the trial still runs (`docs/agents/background-work.md`).
- [ ] **Step 5:** Write the plans of parts 2 to 6 from the findings
  (superpowers:writing-plans), or go back to Tomas if Step 1 said so.
