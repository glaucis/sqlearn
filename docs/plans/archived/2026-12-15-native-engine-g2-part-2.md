---
type: task
tags: [native-engine, inputs, keys, duckdb, nanobind, content-hash, implementation-plan]
summary: "Implementation plan for G2 Part 2 of the native engine: turning every DuckDB-readable input into a Source with data keys (content hash, file stats, file-table storage), the string-classification rule, in-place reads, stream copies, and deleting the old Python."
related: [docs/plans/archived/2026-12-15-native-engine-g2.md, docs/specs/archived/native-engine-g2-session-and-inputs.md, docs/questions/archived/change-detection-metadata.md, docs/architecture/engine-inventory.md, docs/specs/native-engine.md, engine/src/session/keys.cpp, engine/src/session/strings.cpp, engine/src/bindings/inputs.cpp, tests/library/test_inputs.py, engine/bazel/skipped_on_windows.txt]
mdindex: [type=0ebb42, tags=d35a87, qmd=477747, summary=5aef88, related=1d57a4]
qmd: {metadata: {type: task, tags: [native-engine, inputs, keys, duckdb, nanobind, content-hash, implementation-plan], archived: true}}
---
# Native engine, G2, Part 2: the inputs and their keys — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every input DuckDB's Python reads turned into a `Source` (relation,
key, schema, stable key, origin), read in place, a stream copied once, every
change seen; then the docs and the old Python's deletion.

**Architecture:** See the index plan
([2026-12-15-native-engine-g2.md](2026-12-15-native-engine-g2.md)). Keys and
the string rule in `engine/src/session` (C++ tests); recognising, registering
and copying Python objects in `engine/src/bindings/inputs.cpp` (Python
tests through the private `sqlearn._native.read`).

**Tech Stack:** C++23, DuckDB 2.0's and duckdb-python's C++, nanobind,
Catch2, RapidCheck, pytest, Polars and pyarrow (tests only).

**Spec:**
[docs/specs/native-engine-g2-session-and-inputs.md](../../specs/archived/native-engine-g2-session-and-inputs.md)

## Global Constraints

The index plan's, all of them.

## Review Focus

The index plan's; Tasks 6 to 9 own its five lines.

---

### Task 6: The keys: content hash, files, tables of a database file

**Files:**
- Create: `engine/src/session/keys.cpp`, `engine/tests/session/test_keys.cpp`
- Modify: `engine/src/session/session.hpp`

**Interfaces:**
- Produces, in `sq::session`:
  - `using Schema = std::vector<std::pair<std::string, std::string>>;`
    (names and DuckDB's type text, in order)
  - `struct ContentKey { std::int64_t rows; std::uint64_t hash; Schema
    schema; };`
    `ContentKey content_key(duckdb::Connection &con, std::string_view
    from_sql);` — one query: `SELECT count(*), coalesce(bit_xor(hash(t,
    rn)), 0) FROM (SELECT *, row_number() OVER () AS rn FROM <from>) AS t`
    (the old `_fingerprint`), the schema from the same bind.
  - `struct FileStat { std::string path; std::uint64_t size; std::int64_t
    mtime_ns; };`
    `std::vector<FileStat> file_key(duckdb::Connection &con,
    std::string_view pattern);` — the matches from DuckDB's `glob(pattern)`
    in sorted order, each `std::filesystem` real path, size and
    modification time; none matched is `core::UserError` with the old "No
    file matches" message.
  - `struct Storage` with `std::vector<std::int64_t> blocks`,
    `std::vector<std::int64_t> edited_groups` and `std::int64_t unwritten`;
    `struct FileTable` with `std::string file`, `qualified` and `sql_name`;
    `std::optional<FileTable> file_table(duckdb::Connection &con,
    std::string_view name);` and `Storage storage(duckdb::Connection &con,
    std::string_view sql_name);` —
    the old `_file_table` and `_storage_blocks`, their rules unchanged (a
    temporary table shadows; an in-memory database has none).
  - `std::optional<std::string> notice_edit(const FileTable &table,
    std::int64_t rows, const Schema &schema, const Storage &storage);` —
    the old `_notice_edit`'s rule over a process-wide memory, returning the
    warning's text when one is due.

- [x] **Step 1: Write the failing tests**: `"a changed value, a moved row or
  a renamed column changes the content key"`; `"an UPDATE keeping the row
  count changes the content key"` (in-memory table, then a view over it);
  `"equal data on two connections has one content key"`; `"a file's key is
  its real path, size and time"` and `"a glob matching nothing is named"`;
  the old file-table cases (`test_a_table_updated_in_place_gets_a_new_key`,
  `test_an_unchanged_table_keeps_its_key`, the two checkpoint cases,
  `test_an_edit_before_a_checkpoint_gets_a_new_key`) as C++ cases over a
  database file in a temporary folder.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/tests/session:all` →
  fails.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: the data keys: content, files and file tables
  (#82)`.

### Task 7: The string rule

**Files:**
- Create: `engine/src/session/strings.cpp`,
  `engine/tests/session/test_strings.cpp`
- Modify: `engine/src/session/session.hpp`

**Interfaces:**
- Produces, in `sq::session`:
  - `enum class Named { table, file, remote_file };`
  - `Named classify(duckdb::Connection &con, std::string_view text, bool
    is_path);` — a `pathlib.Path` (`is_path`) is a file; else a table or
    view of that name on the connection (qualified names as the old
    `_file_table` resolves them, a temporary table included) is a table;
    else a file, `remote_file` when the text has a scheme (`<letters>://`)
    other than `file://`.
  - `std::string from_sql(Named kind, std::string_view text);` — a table's
    name quoted by DuckDB's `KeywordHelper`; a file as the string literal
    `FROM '<text>'` DuckDB reads (quotes doubled).

- [x] **Step 1: Write the failing tests**: `"a table wins over a file of the
  same name"` (table `"data.csv"` and a file `data.csv` in the working
  folder); `"a name with a quote or a space reaches DuckDB unchanged"`;
  `"a path is a file even when a table has its name"`; `"a URL is a remote
  file"` (`https://x/y.parquet`, `s3://b/k.csv`; classified, never read);
  `"a file DuckDB reads by its content"` (a `.tsv` and a `.parquet` without
  its suffix, read through `FROM '…'`); a RapidCheck property `"any text is
  classified or refused, never a crash"`.
- [x] **Step 2: Run** → fails. **Step 3: Implement.** **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `feat: a string is a table if one exists, else what
  DuckDB reads (#82)`.

### Task 8: In-memory objects, read in place

**Files:**
- Create: `engine/src/bindings/inputs.hpp`, `engine/src/bindings/inputs.cpp`
  (in `bindings`' `srcs`, registered in `module.cpp`); modify
  `src/sqlearn/_native.pyi`
- Modify: `pyproject.toml` (`polars`, `pyarrow` in the `test` group, at
  their newest releases), `uv.lock` (`uv lock`, its own commit, ADR 0086)
- Create: `tests/library/test_inputs.py`, `tests/library/conftest.py` if the
  session-reset fixture is not already shared
- Modify: `engine/bazel/skipped_on_windows.txt` only if Polars or pyarrow has
  no Windows arm64 wheel, naming the test and the reason

**Interfaces:**
- Consumes: Task 3's session, Tasks 6 and 7.
- Produces, in `sq::bindings`:
  - `class Source` (a nanobind class): `relation` (a `duckdb.DuckDBPyRelation`
    on the session's connection), `key` (a tuple), `schema` (list of `(name,
    DuckDBPyType)`), `stable` (tuple or None), `origin` (tuple or None),
    `stable_key()`. Dropping it unregisters its name from duckdb-python's
    `SourceRegistry` (`Unregister`, the returned table destroyed outside any
    lock, under the GIL).
  - `_native.read(data, *, learning: bool = False) -> Source`.
  - Registration: the object's `TableRef` made by duckdb-python's own
    replacement scan (`PythonReplacementScan::TryReplacementObject` or the
    entry `RegisterPythonObject` uses), registered under
    `SourceRegistry::NextName()`; the relation is `connection.table(name)`.
    If the registry cannot serve so, port the old pending-release queue to
    C++ and say why in the report (spec §6).
  - Keys: `("frame", rows, hash, schema)` for every in-memory object
    (`content_key`); the key and stable key equal.

- [x] **Step 1: Write the failing tests**, one per kind, each asserting the
  rows and schema read, that no table appeared in `duckdb_tables()`
  (read in place), and that equal data gives equal keys:
  `test_a_pandas_frame_is_read_in_place`, `..._series_...`,
  `test_a_polars_frame_is_read_in_place`, `test_a_polars_lazy_frame_is_read`,
  `test_an_arrow_table_is_read_in_place`, `test_an_arrow_dataset_is_read`,
  `test_an_object_with_arrow_c_stream_is_read`,
  `test_a_numpy_array_is_read` (1-D, 2-D), `test_a_dict_of_columns_is_read`;
  then the changes: `test_an_edited_frame_gets_a_new_key`,
  `test_reordered_rows_get_a_new_key`,
  `test_renamed_or_swapped_columns_get_a_new_key` (old names),
  `test_a_polars_frame_changed_in_place_gets_a_new_key` (`replace_column`,
  `insert_column`, `extend`), `test_a_numpy_array_written_gets_a_new_key`;
  and `test_a_dropped_source_releases_its_frame` (old name: a `weakref` to
  the frame is dead after `del source; gc.collect()`),
  `test_anything_else_is_duckdbs_own_refusal` (an `object()`: a
  `SqlearnError` carrying DuckDB's reason and a `Fix:` line).
- [x] **Step 2: Run** `just test local python` → fails.
- [x] **Step 3: Implement**; add the dependencies; delete from
  `old_python/tests/src/sqlearn/test__inputs.py` each old test now rewritten.
- [x] **Step 4: Run** `just build local module`, `just test local python` →
  PASS.
- [x] **Step 5: Commit** `feat: every in-memory input DuckDB reads, read in
  place and hashed (#82)`.

### Task 9: Streams, copied once

**Files:**
- Modify: `engine/src/bindings/inputs.cpp`, `tests/library/test_inputs.py`

**Interfaces:**
- Consumes: Task 8.
- Produces: a stream (what duckdb-python's `ClassifyArrowObject` names a
  message reader, a capsule, a `RecordBatchReader` or a `Scanner`; the
  exact list in the task's report) is copied on its first read into a table
  of `__sqlearn_feed`, one private in-memory database attached to the
  session's connection on first need (`ATTACH ':memory:' AS
  __sqlearn_feed`), hashed after the copy, the table dropped when its
  `Source` is dropped (queued if the connection is busy, dropped at the next
  `read`, as the old `_drop_later`).

- [x] **Step 1: Write the failing tests**:
  `test_a_record_batch_reader_reads_the_same_rows_twice`,
  `test_an_arrow_stream_capsule_reads_the_same_rows_twice`,
  `test_a_stream_leaves_no_table_in_the_users_catalogue` (the user's
  database's `duckdb_tables()` unchanged),
  `test_a_stream_works_on_a_read_only_database`,
  `test_a_dropped_stream_drops_its_copy`.
- [x] **Step 2: Run** → fails. **Step 3: Implement.** **Step 4: Run** →
  PASS.
- [x] **Step 5: Commit** `feat: a stream is copied once into sqlearn's
  private database (#82)`.

### Task 10: Strings, relations and the refusals

**Files:**
- Modify: `engine/src/bindings/inputs.cpp`, `tests/library/test_inputs.py`

**Interfaces:**
- Consumes: Tasks 6 to 9.
- Produces, in `_native.read`:
  - a string or `pathlib.Path` through `classify`: a table of a database
    file keyed `("table", file, qualified, rows, schema, storage)` with
    `notice_edit`'s warning when `learning`; a local file keyed
    `("file", stats)`; any other table, view or a remote file by
    `content_key`;
  - a relation of the session's database (its connection or a cursor) read
    through a registered view and keyed by `content_key`; another database
    or a closed connection refused as DuckDB refuses it, with the old `Fix:`
    line;
  - a connection busy with the user's `execute()` result refused with
    duckdb-python's `VerifyNoOpenResult` / `NameRefusal` and the old
    message's `Why:` and `Fix:`.

- [x] **Step 1: Write the failing tests**, the remaining old
  `test__inputs.py` cases by their old names where the case still exists
  (globs, Parquet and JSON, a missing table, a busy connection of each kind,
  a replacement-scan relation, a relation DuckDB cannot read, a read-only
  database, qualified and temporary names,
  `test_a_read_not_for_learning_neither_warns_nor_forgets`), and the changes
  ruled in ADR 0100:
  `test_a_relation_of_a_cursor_is_accepted`,
  `test_a_relation_of_another_database_is_refused`,
  `test_equal_tables_on_two_connections_share_a_key` (replacing the old
  `..._learn_their_own_values`: equal content is one key now),
  `test_an_in_memory_table_has_a_stable_key` (replacing the old "has no
  stable key").
- [x] **Step 2: Run** → fails. **Step 3: Implement.** **Step 4: Run** →
  PASS.
- [x] **Step 5: Commit** `feat: strings, relations and the refusals of an
  input (#82)`.

### Task 10b: Two stale-answer gaps in the keys, closed

Added 2026-12-15 from the research for #115
(`docs/questions/archived/change-detection-metadata.md`), the controller's
ruling: the spec's anti-goal (never a stale answer) outranks its metadata key.

**Files:**
- Modify: `engine/src/session/keys.cpp`, `engine/src/session/session.hpp`,
  `engine/tests/session/test_keys.cpp`, `engine/src/bindings/inputs.cpp`,
  `tests/library/test_inputs.py`; ADR 0100 (its key table)

**Interfaces:**
- Changes: a table of a database file is keyed by `content_key`, as every
  other table; `storage` and `notice_edit` stay, for the changed-in-place
  warning alone. `content_key`'s hash also covers each float column's sign
  (for example `hash(t, rn, signbit(c1), signbit(c2), …)` over the FLOAT and
  DOUBLE columns, nested types included where DuckDB's `hash` folds them), so
  `0.0` and `-0.0` differ.

- [x] **Step 1: Write the failing tests**: `"a reused block list with other
  data is a new key"` (the research's experiment e1: update, checkpoint,
  update, checkpoint until the block list repeats, assert the keys differ);
  `"0.0 and -0.0 are different content"` (a DOUBLE and a FLOAT column, and in
  a list); in Python, `test_a_frame_whose_zero_turns_negative_gets_a_new_key`.
- [x] **Step 2: Run** → fails. **Step 3: Implement.** **Step 4: Run** → PASS.
- [x] **Step 5: Commit** `fix: no stale key from reused blocks or a signed
  zero (#82)`.

### Task 11: The origin, the saved-source warning, and the close

**Files:**
- Modify: `engine/src/bindings/inputs.cpp` (`origin`,
  `warn_changed_since_saved`), `tests/library/test_inputs.py`
- Modify: `docs/architecture/engine-inventory.md` (G2 built, its rows
  done), `docs/specs/native-engine.md` if §3.1's connection text changed,
  `GLOSSARY.md` (`data key`, `content hash`, `stream`, if new),
  the site's API pages for `set_config` and `get_config`, `HANDOFF.md`,
  #82's comment
- Delete: `old_python/src/sqlearn/_inputs.py`,
  `old_python/tests/src/sqlearn/test__inputs.py`
- Move: the spec to `docs/specs/archived/`, these three plans to
  `docs/plans/archived/` (`git mv`), links fixed

**Interfaces:**
- Produces: `Source.origin` as the old (`("file", real folder, pattern)`,
  `("table", real file, "schema.table")`, else None);
  `_native.warn_changed_since_saved(origin, now, file, saved)` with the old
  text and its reasons (`_why_changed`), for G11.

- [x] **Step 1: Write the failing tests**
      `test_an_input_names_where_it_comes_from` and the old doctest of
      `warn_changed_since_saved` as a test.
- [x] **Step 2: Run** → fails. **Step 3: Implement.** **Step 4: Run** →
  PASS.
- [x] **Step 5: The close**: delete the old module and tests, update the
  docs, `just fmt local all`, `just check local all`,
  `just check local links`, `just verify local`, `just loop`; every command
  named with its result in the report.
- [x] **Step 6: Commit** `feat: an input's origin and the saved-source
  warning; G2 built (#82)`, then `docs: G2's spec and plans archived (#82)`.
