---
type: adr
tags: [change-detection, data-key, hashing, duckdb, metadata, session, inputs, native-engine]
summary: "Accepted decision for issue #115: sqlearn knows that an input's data changed by asking the cheapest question first (a count of writing commits for DuckDB tables, views and relations, the file system's facts for local files) and hashing only when in doubt, never giving a stale answer; each kind's sign, why it is exact, its doubts, costs, residual windows and what was left untried."
related: [docs/specs/archived/change-detection.md, docs/questions/archived/change-detection-metadata.md, docs/adr/0100-g2-the-session-and-inputs.md, docs/adr/0076-the-learning-store-and-its-keys.md, docs/plans/archived/2026-12-16-change-detection.md, engine/src/session/writes.hpp, engine/src/session/signs.hpp, engine/src/session/sources.hpp, engine/src/session/facts.hpp, engine/src/session/reading.cpp, engine/src/session/keys.cpp, engine/src/bindings/inputs.cpp]
qmd: {metadata: {type: adr, tags: [change-detection, data-key, hashing, duckdb, metadata, session, inputs, native-engine], archived: false}}
mdindex: [qmd=4dfe7d]
---
# 0101: Knowing that data changed

Status: accepted (2026-12-17). It records what parts 1 to 5 of
[#115](https://github.com/glaucis/sqlearn/issues/115) built on the spec Tomas
approved on 2026-12-16 ("Approve", after going through every case one at a
time): [change-detection.md](../specs/archived/change-detection.md). The
research and the trial it rests on (T1 to T14):
[change-detection-metadata.md](../questions/archived/change-detection-metadata.md).
Amends [ADR 0100](0100-g2-the-session-and-inputs.md) (its data key: a sign
first, the hash only in doubt) and corrects
[ADR 0076](0076-the-learning-store-and-its-keys.md)'s table (Polars and Arrow
are not immutable; a DuckDB table is not known by its name and row count). The
agent's calls are listed at the end, his to overrule.

## Context

The learning store (ADR 0076, G5's) must answer on every `learn`, `train` or
search call: is this the same data as last time? A wrong "yes" is a stale
answer, the one failure that matters. G2 (ADR 0100) answered it with a content
hash for everything but local files: always right, but one full read of the
data on every call. Tomas, 2026-12-15, on the issue: "Before we implement any
hash. We could try to find any other different meta data we can retrieve and
see if data has changed."; 2026-12-16: "if user dataset is like 100GB ... it
will be slow?"; and on testing, "we will need to test all these cases fro a1
to e1 in all possible scenarios and most extreme edge cases. most bizarre and
unique".

Where the evidence is. A test is cited by its file and name: C++ under
`engine/tests/session/` by its `TEST_CASE` text, Python under `tests/library/`
as `file::test`. A trial finding is T1 to T14 of the research page, "The
trial". Every Python change test reads through `_changes.py`'s `assert_key`,
which checks the key against an oracle (`_fresh_key`, a full read that
bypasses the memory) and counts the full reads; `reads=0` means a key given
with no read of the data.

## Decision

### The rule

**The cheapest question first, the hash only when in doubt, never a stale
answer.** For each kind of input a sign that costs no read of the data decides
where one exists; the content hash of ADR 0100 decides whenever the sign is
missing, moved or in doubt. The content key's form is unchanged:
`("content", scheme, rows, hash, schema)`. A local file's key gains every fact
its file system keeps, its bytes' hash when it was learned too fresh, and a
Parquet file's footer (B1).

When the sign moved, the data is hashed to check, never learned again blind
(Tomas, 2026-12-16, choosing approach A over a sign alone: "agreed. first.";
and "if counter ... has not changed... we know what to do"; "if it changed...
we check hash... if hash is same again we have values ... if hash changed -
recalculate all"). A write to `customers` sends `sales`, in the same database,
to the hash once, with its key unchanged (`test_sources.cpp`, "a write to
another table of its database hashes it once, with the same key").

### The memory of signs

The session keeps a **memory of signs**, process-wide, in two parts: one of
tables, views and relations (a sign and a content key), one of local files
(their facts, and what was learned with them: a bytes hash, a Parquet footer).
On a read: the sign is read **before** the data; equal to the remembered one,
the remembered key is given and nothing is read; otherwise the content is
hashed, and the sign and key remembered unless in doubt. Reading the sign
first makes a write between sign and data cost a needless hash later, never a
stale key.

- Each part holds at most 4096 entries, the least recently used forgotten first
  (`test_signs.cpp`, "the 4097th source forgets the least recently used").
- A glob or a relation's file list over the bound remembers none of its files
  not fresh, so it does not push every entry out on every read (`test_keys.cpp`,
  "a glob past the memory's bound remembers none of its old files" and "a file
  of a list over the memory's bound is not remembered").
- `_reset_session` empties both
  (`test_change_tables.py::test_a_session_reset_forgets_what_it_recalled`;
  `test_signs.cpp`, "forget_all empties it").
- The oracle bypasses it, neither recalling nor remembering, and leaves its
  entries as they were (`test_signs.cpp`, "under a bypass the memory neither
  recalls nor remembers, and keeps its entries";
  `test_inputs.py::test_the_fresh_key_equals_the_read_key`).
- It holds signs and keys, never data and no reference to a user's object.
  After a restart it is empty, so the first read of each table, view and
  relation hashes; a local file not fresh is keyed by its facts with no read
  (B1).

### Group A: data inside DuckDB

**The write count.** A count of writing commits per attached database, kept by
a commit hook sqlearn installs on each connection of a database instance
(`engine/src/session/writes.*`). Every write, of every kind and from every
connection, must commit, and every commit passes the hook. Its form is the
trial's corrected one (T1): a transaction that changed nothing is freed before
`TransactionCommit` runs, so the hook counts the meta-transaction's
`ModifiedDatabase()` there, and the writes each statement's end notes while
the per-database transactions still live (the temporary database's); a
rollback forgets what was noted. The count only goes up.

- Shown to move, by one for each commit, for `INSERT`, `UPDATE` (of no row
  too), `DELETE`, `TRUNCATE`, `ALTER TABLE RENAME` and `ADD COLUMN`, `DROP`
  then `CREATE`, `CREATE OR REPLACE VIEW`, `CREATE INDEX`, `COPY FROM`,
  `MERGE`, the C++ and C API appenders, the C API's `duckdb_query`, an
  explicit transaction, a second connection, writes to an attached file,
  `IMPORT DATABASE`, `COPY FROM DATABASE`, and `nextval` in a `SELECT`
  (`test_writes.cpp`, "each committed write moves its database's write
  count"); and through duckdb-python's paths (T1).
- Shown not to move for `CHECKPOINT`, a `SELECT`, a rollback, `SET`,
  `SET VARIABLE`, a failed write, a write to another database, and a write not
  yet committed (`test_writes.cpp`, "no read, setting, variable, rollback,
  failed or uncommitted write moves it").
- A temporary table's write moves its own connection's temporary database
  alone (`test_writes.cpp`, "a temporary table's write moves its own
  connection's temp alone"; T2). sqlearn's copy of a stream writes to its
  private `__sqlearn_feed` alone (T2), so it hashes no user's table again
  (`test_inputs_arrow.py::test_a_stream_copied_leaves_a_table_recalled`).

**The identity** of a database is (an id sqlearn gives each database instance
when it installs the hook, from a process-wide counter; the attachment's
`oid`), never an address or a name (T3): DuckDB gives every attachment an `oid`
from one counter per instance that only goes up, an address was reused in 19
of 20 rounds, and five instances shared one `oid` for `memory`
(`test_writes.cpp`, "an attachment never shares its identity, an address
may"). A new attachment's count starts from zero.

**The sign's common parts.** Every sign of group A, and E1's, also holds:

- an instance-wide **settings generation**, moved by every statement that may
  set or reset a setting or a variable: `SET`, `RESET`, `USE`, `PRAGMA`, `CALL`,
  `LOAD`, `EXECUTE` and any other type not on the list of those that cannot
  (`writes.cpp`, `may_set`), so a setting changed and changed back during one
  read is seen (`test_sources.cpp`, "a setting changed during a read and changed
  back is never recalled stale" and "a global setting changed and changed back
  during one read is never recalled");
- DuckDB's own settings version, which moves for an option set without a
  statement (`test_sources.cpp`, "an option set without a statement and set
  back during one read is never recalled");
- every setting of the connection (all of `duckdb_settings()`, 168 rows, none
  moving by itself, T10) and every variable, typed (all of
  `duckdb_variables()`), read again after the hash and remembered only when
  unchanged (`test_sources.cpp`, "a setting the key reads is in a table's
  sign", "settings read twice tell a change between them" and "a variable's
  part tells NULL from the text 'NULL'"). Variables because DuckDB folds
  `getvariable` into a plain constant at bind (T8). Tomas, 2026-12-16: "Add the
  variables"
  ([the trial's questions](../questions/archived/change-detection-trial.md),
  question 2).

**What a name means.** The name is resolved on every read from the bound plan
(never the optimized one, which folds `now()` into a constant, T8), to
(database, schema, table), so `USE` or a temporary table over a real one
reaches another entry (T4; `test_sources.cpp`, "USE resolves to another entry"
and "a temporary table over a real one is another entry").

- A **plain table** (a bare scan: column references over a table scan, of a
  table with no generated column) counts its own database alone, is hashed by
  its resolved, fully qualified name, and is filed by its identity and a digest
  of the settings and variables, so connections with equal settings share one
  entry and two with different ones keep two (`test_sources.cpp`, "a plain
  table's sign counts its own database alone", "a write to another database
  leaves a table recalled", "two connections reading one table share its
  entry", "two connections with different TimeZone keep two entries of a plain
  table").
- A **view**, a **table with a generated column**, and a **relation** count
  every database attached to the connection, its temporary one included, and
  are filed by their text, the connection's temporary database and the
  settings-and-variables digest: a name inside them can be bound again through
  the search path, and the binder's `read_databases` names the databases of
  views and macros on the way (T7). (`test_sources.cpp`, "a table whose
  generated column calls a macro elsewhere counts every database", "a variable
  a table's generated column reads hashes the table".)

**The allowed list.** A view or relation is trusted by its sign only when every
plan node and expression is on a list of what is allowed, and each function is
`CONSISTENT` and made in DuckDB's system transaction, as DuckDB's own are (and
an extension's: see "Residual windows"); a lambda's body is walked as any
expression. Anything else is a doubt by name: `random()`, `now()`, `nextval`, a
Python function, a parameter (`?`), a table function other than DuckDB's file
readers over local files, a frame (`test_sources.cpp`, "what the allowed list
holds is no doubt", "anything outside the allowed list is a doubt, by name", "a
lambda's body is walked as any expression";
`test_change_tables.py::test_a_python_function_inside_a_lambda_is_hashed_on_every_read`).

**Doubt.** In each of these the key is hashed and nothing is remembered
(`sources.hpp`, `sign_of`):

- a transaction the user left open on the connection (T6: its snapshot may be
  older than the count, and its own writes are not counted; `test_sources.cpp`,
  "a read inside an open transaction is hashed and nothing is remembered");
- a database attached from a remote path (`test_sources.cpp`, "a database
  file at a remote path is told from a local one"), or whose catalogue is not
  DuckDB's own (SQLite, PostgreSQL, a lake; in the code, not tried, T14).
  Tomas, 2026-12-16: "i would say hash all remote... simple and safe";
- on Windows alone, a file attached read-only (T5 lifted it on macOS and Linux;
  `test_change_tables.py::test_a_file_attached_read_only_is_keyed_by_its_content`
  asserts a hash on every read there);
- a name resolved from a Python variable (below, E1; for a view
  `test_change_relations.py::test_a_view_whose_name_falls_to_a_python_variable_is_hashed`);
- the write count not installed on the instance (`test_sources.cpp`, "without
  the write count every read hashes");
- a database detached since the bind, or no longer attached under the name the
  hash read it by (`test_sources.cpp`, "a file detached and another attached
  under its name is hashed");
- for a view, relation or other query (not a table named alone), any database
  it reads that holds a table macro, which leaves no node in the bound plan
  (T8): every view or relation reading that database is a doubt for as long as
  the macro exists (`test_sources.cpp`, "a view holding random(), now(),
  nextval or a Python function is hashed on every read", its view `vt` over a
  table macro);
- in the code (`resolve`), with no test of their own: a table read `AT` a
  version; text that is not exactly one `SELECT` statement; a table function
  over a query; a lambda whose body sqlearn cannot reach; a window with no
  function; text DuckDB refuses to bind; a database replaced while the text
  was bound.

With E1's file-reader doubts (below), this is the whole of `resolve`'s and
`sign_of`'s list as of part 6.

Another machine writing a DuckDB file over a shared folder is not a doubt.
Tomas, 2026-12-16: "if i hold connection, no one els can connect to same
duckdb database. it is one only" (question 1; T5 showed the lock holding on one
machine and not between two; filed as
[#117](https://github.com/glaucis/sqlearn/issues/117)).

| # | Input | Sign | Shown by |
|---|---|---|---|
| A1 | A table of an in-memory database | Its database's write count, with the common parts | `test_sources.cpp`: "a table nobody wrote to is keyed with no read", "a write to the table itself hashes it, with the new key"; `test_inputs.py::test_a_table_read_twice_is_hashed_once`; `test_change_tables.py`: `test_a_rename_chain_never_gives_a_stale_key`, `test_a_table_dropped_and_made_again_with_its_row_count_gets_a_new_key`, `test_a_value_changed_and_changed_back_gets_its_first_key_again`, `test_a_rolled_back_write_keeps_the_key`, `test_a_write_from_another_connection_a_cursor_an_appender_or_a_thread_gets_a_new_key`; `test_change_sequences.py::TestGeneratedChangesNeverGiveAStaleKey` |
| A2 | A table of a database file | The same. A file attached again is a new attachment: hashed once, then keyed with no read | `test_sources.cpp`: "a file attached again is hashed once, then keyed with no read", "a file written by another instance between two attachments is hashed", "a copy of the same database moved over the path while attached is hashed", "a file detached and another attached under its name is hashed"; `test_change_tables.py::test_the_same_file_attached_twice_has_one_key` |
| A3 | A temporary table | Its connection's temporary database's count; each connection's has its own identity | `test_sources.cpp`: "a temporary table over a real one is another entry", "a write to a temporary table after its key is remembered hashes it"; `test_change_tables.py::test_a_temporary_table_over_a_real_one_is_keyed_while_it_exists` |
| A4 | A view | Bound again on every read; every attached database's count, with the common parts; trusted only within the allowed list | `test_sources.cpp`: "a view nobody wrote under is keyed with no read", "a view redefined in another database is hashed" (and its macro section), "a view holding random(), now(), nextval or a Python function is hashed on every read", "a setting or a variable changed under a view hashes it", "two connections with different TimeZone keep two entries"; `test_change_tables.py`: `test_a_view_redefined_gets_a_new_key`, `test_a_view_over_a_view_gets_a_new_key_when_the_inner_view_changes`, `test_a_setting_changed_under_a_view_gets_a_new_key`, `test_a_variable_changed_under_a_view_gets_a_new_key`, `test_a_table_and_a_view_over_it_share_a_key` |

Why it is exact: no write reaches a DuckDB table without a commit, every commit
passes the hook (T1), the count never goes back, the identity is never reused
(T3), and what changes an answer without a write (a setting, a variable, a name
bound again, a function that moves by itself) is either in the sign or a
doubt.

*A2's first design withdrawn* (part 3, before merge): a file attached again in
one process recalled its key by the file's facts, its `.wal`'s and its
checkpoint number. The facts are read at the path, while DuckDB reads the file
it has open: a copy renamed over the path while attached left a stale key. So
a file attached again is hashed once (spec §4.2, A2's note).

### Group B: files

**B1, a local file or glob** (`engine/src/session/facts.*`, `keys.cpp`). Each
match is keyed by every fact its file system keeps that stays the same while
its data does, read without its bytes: the real path, the size, the
modification, change and birth times (in nanoseconds; the birth time where the
system keeps one), a 128-bit identity (inode, or Windows' `FILE_ID_INFO`, as
ReFS's ids are 128-bit) and the device. The last-read time stays out. Tomas,
2026-12-16: "we can keep also more meta data like file size in bytes and
etc... why not?". The list of matches is part of a glob's key.

- The facts on each place: `test_facts.cpp`, "the facts of an unchanged file are
  equal", "a rewrite of the same size moves the change time even with the
  modification time put back", "a replace by rename gives another identity", "a
  birth time is given on every place, where its file system keeps one"; T13.
  `test_keys.cpp`, "a file's key is its facts, sorted by path".
  `test_change_files.py`:
  `test_a_file_touched_without_change_keeps_its_content`,
  `test_a_file_replaced_by_rename_gets_a_new_key`,
  `test_a_file_deleted_and_made_anew_gets_a_new_key`,
  `test_a_file_rewritten_at_the_same_size_with_its_time_put_back_gets_a_new_key`,
  `test_a_glob_gaining_or_losing_a_file_gets_a_new_key`.
- **Too fresh** (git's racy rule): a file whose modification or change time is
  within 10 seconds of the moment sqlearn looks, or after it, could be written
  again in one clock tick with every fact unchanged (T13: on Windows 2000
  same-size rewrites shared 25 to 32 modification times). Its bytes are streamed
  through DuckDB's own SHA-256 and the hash kept in its key beside the facts,
  for as long as the facts stay the same; once no longer fresh it is hashed once
  more, then given from the memory with no read (`test_keys.cpp`, "a fresh file
  is hashed until it is not fresh, then known by its facts", "a file rewritten
  in its tick after a fresh read is hashed again once not fresh";
  `test_change_files.py::test_a_file_rewritten_within_one_clock_tick_gets_a_new_key`,
  `test_a_file_written_just_now_is_keyed_by_its_bytes`). The facts are read
  again after the bytes; a file changed during its read is not remembered
  (`test_keys.cpp`, "a file changed during its read is not remembered").
- After a restart a file not fresh then is keyed by its facts alone, with no
  read (spec §4.3's note), so a key saved with a bytes hash differs and the
  pipeline learns once more. Its warning names the hash taken when saved: "its
  bytes were hashed when saved and are not now", and says "its bytes differ"
  only when both keys hold hashes that differ
  (`test_inputs.py::test_a_file_whose_bytes_were_hashed_only_once_never_says_they_differ`,
  `test_a_file_whose_bytes_alone_changed_since_saved_says_so`).
- **A Parquet file** adds its footer, read from the file's end alone, as its row
  count and the SHA-256 of the footer's text (each row group's rows and bytes;
  per column offset, path, minimum, maximum and null count), read only when the
  key is computed and recalled with it (T12; `test_keys.cpp`, "a Parquet file's
  key holds its row count and its footer's digest", "a Parquet footer is one
  read at the file's end", "a Parquet footer differing in one statistic has
  another digest", "a recalled Parquet key reads no footer").
- A file not fresh reads no byte (`test_keys.cpp`, "a glob of 10,000 files none
  fresh reads no byte").
- A regular file whose facts, bytes or footer cannot be read, or a match gone
  after the glob, makes the whole input content-hashed (`test_keys.cpp`, "a
  fresh file whose bytes cannot be read keys the whole input by its content", "a
  .parquet file whose footer cannot be read keys the whole input by its
  content", "a match gone after the glob keys the rest of the glob by its
  content"). A glob skips a match that is not a regular file (a folder, a
  FIFO, a device); a path naming one alone is refused, as before
  (`test_change_files.py::test_a_path_that_is_not_a_regular_file_is_refused`;
  `test_facts.cpp`, "a folder is a UserError naming it").

**B2, a remote file: hashed on every read, as G2 built** (`test_strings.cpp`,
"a remote file is keyed by its content"). Tomas, 2026-12-16, after the
approval: "i would say hash all remote... simple and safe. and users will
usually download datasets... so that way it will become local and that we have
covered pretty well."

**B3, an Arrow dataset: hashed, as G2 built.** Tomas, 2026-12-16: "Keep them
hashed" (question 3). A filtered dataset lists the same files and keeps its
filter in pyarrow's private `_scan_options` (T11)
(`test_change_datasets.py::test_an_arrow_dataset_is_hashed_on_every_read`,
`test_a_filtered_arrow_dataset_is_keyed_by_the_rows_it_gives`).

### Group C: frames in Python's memory

C1 to C5 (a pandas DataFrame or Series, a numpy array, a Polars DataFrame, an
Arrow Table or RecordBatch, a dict or list of columns) keep the content hash.
Tomas, for each: "hash". No sign exists: an in-place write keeps the object, its
address and its shape, an address is reused by a new frame, and Polars and Arrow
share memory without a copy (context: the research, §3 to §5). Shown:
`test_inputs.py::test_an_edited_frame_gets_a_new_key` (C1),
`test_a_numpy_array_written_gets_a_new_key` (C2),
`test_inputs_arrow.py::test_a_polars_frame_changed_in_place_gets_a_new_key` (C3,
so "immutable" in ADR 0076 is false). C4 and C5 take the same hash; their own
tests show them read
(`test_inputs_arrow.py::test_an_arrow_table_is_read_in_place`,
`test_inputs.py::test_a_dict_of_columns_is_read`), none changes one in place. A
frame under a view or relation is a doubt
(`test_change_relations.py::test_a_relation_over_a_frame_is_hashed_every_read`,
`test_a_relation_joining_a_frame_gets_a_new_key_when_the_frame_changes`).

### Groups D and E

**D1, a stream: as G2 built** (ADR 0100): read once, copied once into
`__sqlearn_feed` and hashed during the copy
(`test_inputs.py::test_an_arrow_stream_capsule_reads_the_same_rows_twice`).

**D2, a Polars LazyFrame: as G2 built**, run once a read into sqlearn's copy
and hashed (`test_inputs_arrow.py::test_a_polars_lazy_frame_is_read`,
`test_a_polars_lazy_frame_is_run_once`).

**E1, a DuckDB relation** (`key_relation`, `inputs.cpp`'s `key_relation_of`).
Its text from `sql_query()` (T9) is bound again on the session's connection,
where duckdb-python reads it (so a relation of a cursor whose transaction is
open is keyed by what is committed), and signed and filed as a view is. DuckDB's
own file readers (`read_parquet`, `parquet_scan`, `read_csv`, `read_json`,
`read_ndjson`, their `_auto` forms, a path in `FROM`) are allowed when every
file of their bound list is local, each adding its B1 key; so a view over local
files gains the same. A file too fresh, a remote file, another reader, or a list
sqlearn cannot read is a doubt. A name the catalogue does not hold falls to the
replacement scans: sqlearn places a watch of its own first among the
connection's scans, which asks the others in DuckDB's order and trusts the
answer only when it is a name of duckdb-python's source registry or one of
DuckDB's file readers over a path; a name resolved from a Python variable is a
doubt. A relation in doubt is hashed as before.

- `test_sources.cpp`: "a relation over an unchanged table and file is keyed
  with no read", "a relation over a glob that gains a file is hashed", "a
  relation over a file too fresh, or another reader, is in doubt", "a
  relation's name follows a temporary table made after it", "the same text
  with other variables is another entry", "a name resolved outside the catalog
  and DuckDB's file readers is in doubt".
- `test_change_relations.py`:
  `test_a_relation_over_an_unchanged_table_and_file_is_keyed_with_no_read`,
  `test_a_relation_over_a_changed_table_gets_a_new_key`,
  `test_a_relation_of_a_cursor_over_a_changed_table_gets_a_new_key`,
  `test_a_relation_with_a_variable_changed_gets_a_new_key`,
  `test_a_relation_of_a_cursor_in_an_open_transaction_is_keyed_by_what_is_committed`,
  `test_a_relation_whose_name_falls_to_a_python_variable_is_hashed`,
  `test_a_relation_over_a_registered_relation_is_still_recalled`.
- A relation whose text names a pandas frame through a Python variable keeps the
  frame duckdb-python resolved when it was made (a shallow copy, pinned with the
  relation), so under pandas' copy-on-write an in-place edit or a rebinding of
  the variable leaves the rows it returns, and its key, unchanged. The key
  follows what the relation returns, not the variable
  (`test_change_relations.py::test_a_relation_over_a_frame_named_by_its_variable_keys_the_rows_it_returns`;
  the same for a registered frame in
  `test_a_relation_over_a_frame_edited_in_place_reads_and_keys_its_old_rows`).

### What stays hashed

Remote files (B2), tables of another kind of database or of a remote
attachment, frames (C1 to C5), streams (D1), LazyFrames (D2), Arrow datasets
(B3), a view or relation reading through a table function other than DuckDB's
own file readers (an extension's among them), and anything in doubt. A local
path or glob passed itself is keyed by its facts whatever format or extension
reads it (B1). A relation with `params=`: its `sql_query()` holds the `?`
(seen on 2026-12-17), and a parameter is a doubt (`test_sources.cpp`,
"anything outside the allowed list is a doubt, by name", its
`SELECT ?::INTEGER FROM t`), so it is hashed as before.

### Later parts, each measured before it is built

The spec's §7, each its own short spec, measured on Tomas's go-ahead (ADR
0072):

- the hash taken during the learning pass, so the first `learn` has no extra
  read (it serves a remote file too, today read twice on a first call);
- only the columns the pipeline reads hashed;
- a write count per table (DuckDB's private internals: its own trial);
- the hash of raw memory in C++ for numpy, pandas, Polars and Arrow;
- a Polars LazyFrame over files known by its files;
- a remote file known by its server's version tag, for the stores whose
  documentation promises it, tested against a real store first.

## Consequences

**Costs, as found** (none measured; no benchmark ran, ADR 0072):

- Every statement on a hooked connection is planned from a copy of its parse
  tree: the settings generation needs `OnFinalizePrepare`, which DuckDB calls
  only for a state that answers `CanRequestRebind()` (`writes.cpp`). One deep
  copy each, a cost on a huge `INSERT … VALUES`; DuckDB's own tests never run a
  plan made that way.
- A sign holds every setting (168, about 6 KB of text; 6 KB × 4096 entries is
  about 25 MB, before the map's own overhead; unmeasured), and
  `duckdb_settings()` is queried once or twice a read.
- A miss binds the query twice (the sign, then the hash), and once more after
  the hash when it reads files; each sign read sniffs the CSVs a query reads and
  reads every file's facts; footers are read again on every read past 4096
  files.
- Any statement that may set something (`SET`, `USE`, `EXECUTE`, `CALL`,
  `LOAD`, ...) sends every source to the hash once, its key unchanged
  (`test_sources.cpp`, "an unrelated setting hashes a table once, with the same
  key").
- A database holding a table macro puts every view and relation reading it
  in doubt, hashed on every read, for as long as the macro exists.
- A write to any attached database sends every view, relation and table with a
  generated column of the connection to the hash once.
- `nextval` in a `SELECT` moves its database's count, a needless hash of its
  tables (`test_writes.cpp`, the row "nextval in a SELECT, a sequence's
  write"); the trial's form of the hook saw no move (T1), and the spec's
  sentence saying so is corrected (§4.2, 2026-12-17).
- A key saved holding a fresh file's bytes hash relearns once after a restart
  (above, B1); G5 and G11 may hash the bytes once instead (spec §4.3's note).

**Residual windows** (found by reasoning in the reviews, not tried; older than
or outside this work):

- A setting or variable changed from C++ without a statement
  (`ClientConfig::SetUserVariable`, for one) and changed back within one hash;
  for an option set through `DBConfig::SetOption` DuckDB's settings version
  catches it (above).
- Between another connection's commit becoming visible and its hook adding
  one, a read may recall the key from before that commit; that `COMMIT` has
  not yet returned (`reading.cpp`, `key_signed`).
- Another machine writing a DuckDB file over a shared folder (T5, #117).
- Clock skew: the clock jumping forward by more than 10 seconds within one
  tick; a network file server's clock behind the machine's.
- Writes through `mmap`, which may leave the modification time unmoved.
- FAT, exFAT and perhaps SMB keep no change time, so a modification time put
  back may not be seen there.
- Windows' `SetFileInformationByHandle` can put every time back, the change
  time included.
- A file a relation's glob gains and loses again within one hash: the list is
  taken before and after the hash, and neither holds it.
- A file reader's answer is trusted by its function's name, whichever
  replacement scan gave it.
- A function of an extension the user `LOAD`s is made in DuckDB's system
  transaction, so it counts as DuckDB's own; one that is `CONSISTENT` and
  answers differently without a write would give a stale key (`sources.cpp`,
  `built_in`).
- A cast is bound as the built-in `__cast` whatever cast it runs, so a cast a
  user registers through the C API is not told apart (a possible stale key).
  duckdb-python's API registers no cast (`create_function` makes scalar
  functions), so it is not reachable from Python as far as known; an
  extension's cast is the case above.
- A local file content-hashed because its facts cannot be read has the origin
  `None`, so the saved-key warning cannot name it.
- The stable key of a file has ten fields (path, size, the three times, the
  identity's two halves, the device, the bytes hash, the footer); G11's file
  format must hold the footer as its row count and digest.

**Untried** (listed, not claimed):

- Part 2's shared-folder test
  (`test_change_files.py::test_a_file_on_a_shared_folder_gets_a_new_key`) never
  ran: it skips without `SQ_SHARED_FOLDER`, and the Linux machine's `.venv`
  has no pytest (installing it is a download, his word).
- A pyarrow-backed frame under a relation (it takes `CreateArrowScan`, not the
  shallow copy).
- A glob mixing a file hashed only when saved and one hashed only today, for
  the warning's wording.
- A relation with `params=` read end to end through `sq.`: only its text's
  doubt is tested (above).
- Windows' lock on a file attached read-only (doubted, so hashed there; not
  tried). `IMPORT DATABASE` and `COPY FROM DATABASE`, untried by the trial
  (T1), are shown to move the count (above).
- A table of SQLite or PostgreSQL attached through an extension (none
  installed: nothing is downloaded); an extension's own writes; a second DuckDB
  instance in the same process and the lock (T14).

## The agent's calls, his to overrule

The spec left these to the builder; each commit message carries its reason.

- **Part 3:** the memory bounded at 4096 entries, the least recently used
  dropped; the oracle bypasses the memory instead of emptying it; a function
  trusted only when DuckDB's own (made by its system transaction) and
  consistent, since `internal` is true for a Python function too; a view filed
  by its text, settings and variables, so two connections keep two entries;
  every setting and every variable in a table's sign, read again after the
  hash (a `TIMESTAMPTZ` inside a struct keys differently after
  `SET TimeZone`), and DuckDB's settings version; a plain table hashed by its
  qualified name and counting its own database, a view or a table with a
  generated column counting every attached database; the settings generation,
  with its cost (every statement planned from a copy); any attached database
  not DuckDB's own or remote, and on Windows one attached read-only, putting
  every view of the connection in doubt; a file attached again hashed once (A2
  withdrawn); `set_config` on a busy connection skipping the count (its reads
  always hash); `nextval` moving the count; the sanitized session test of
  medium size. Not stale, costs only: an unordered view keeps one key while
  unwritten (#116); sqlearn's stream copy rehashes every view. Older than
  #115, his to decide: G2's content key follows `TimeZone` for a `TIMESTAMPTZ`
  inside a nested value; `read("g")` under `search_path = 'o.main,memory.main'`
  refuses a table DuckDB resolves.
- **Part 4:** a file learned too fresh keeps its bytes hash for as long as its
  facts stay the same (the spec binds over the plan's "drop it"); after a
  restart a file not fresh is keyed by its facts alone; the 10-second margin
  on every place; the identity of 128 bits; a path that is not a regular file
  refused, a regular file whose facts or bytes cannot be read, or a match
  vanishing after the glob, hashing the whole input (before, a vanished match
  was skipped); the bytes streamed in 1 MiB chunks through DuckDB's SHA-256,
  never `read_blob`; the footer as its row count and digest, read in one query
  only when the key is computed; a file never seen fresh remembered too; a glob
  over 4096 files remembering none of them; a file whose name holds `\` always
  content-hashed on POSIX (DuckDB's glob never lists it); a remembered file
  marked fresh unless said otherwise (the safe side); the file key gaining
  every fact, so a pipeline saved before part 4 sees its files as changed once.
- **Part 5:** a relation filed as a view is; local files read through DuckDB's
  own readers trusted by their facts, a view over them too; `sql_query()` as
  the text, so a relation with `params=` keeps its hash; the relation bound on
  the session's connection, not its own (duckdb-python reads it there); a name
  resolved from a Python variable a doubt, found by the watch placed first
  among the connection's replacement scans.
- **Part 6:** the saved-key warning names a hash taken only once (above, B1).
