---
type: question
tags: [change-detection, duckdb, hashing, caching, pandas, polars, arrow, metadata]
summary: "Research for issue #115 on whether metadata can replace full data hashing to detect input changes across DuckDB tables, pandas/numpy, Polars, Arrow, remote and local files and streams, with experiment results and a proposed rule."
related: [docs/plans/archived/2026-12-16-change-detection-part-1-trial.md, docs/questions/archived/change-detection-trial.md, engine/src/session/keys.cpp, engine/src/bindings/inputs.cpp, engine/bazel/sanitize.bzl, engine/duckdb-python/src/include/duckdb_python/engine/connection.hpp, engine/duckdb-python/src/engine/connection.cpp]
mdindex: [type=1f5087, tags=7d543c, summary=78537e, related=e63229, qmd=5a439c]
qmd: {metadata: {type: question, tags: [change-detection, duckdb, hashing, caching, pandas, polars, arrow, metadata], archived: false}}
---
# Knowing when an input's data changed, without hashing all of it

Archived 2026-12-17: the work is built; its answer is in the spec and ADR 0101.

Research for issue #115, 2026-12-15. DuckDB v2.0.1 (`8d78114e`, the submodule
`engine/duckdb-python/external/duckdb`), duckdb-python as pinned, pandas 3.1.0,
numpy 2.5.4, Polars 2.2.0, pyarrow 26.0.1, all from the repository's `.venv`.
Every experiment (the appendix below; they were run from
`/private/tmp/claude-501/s/769488011619/scratchpad/research/` (`e1_duckdb.py` to
`e8_arrow.py`), run with `.venv/bin/python -I`. Nothing was timed. A claim not
checked against source or by experiment is marked **unverified**.

## Summary

Metadata can replace the hash in fewer places than #115 hoped, and two of the
signs in use today can give a stale answer.
**DuckDB tables (in-memory and file)**: DuckDB keeps no per-table version, and
nothing in SQL closes the gap. But every commit, on every connection, passes
through one function, `TransactionContext::Commit`, which calls a public
extension hook (`ClientContextState::TransactionCommit`). sqlearn can count the
writing commits per attached database there. That count never goes back, so it
is an exact sign for each database. It is coarse, since any write to the
database changes it, so the hash stays as the fallback when it moves.
**Today's database-file key is not exact**: DuckDB reuses freed block ids lowest
first. In an experiment, a table updated and checkpointed twice came back to the
same block list with different data. That is the same kind of stale answer as
the second `UPDATE`. **pandas and numpy**: nothing exact short of reading the
data. Hashing their buffers in C++ is the way forward. Pointers alone are not
enough for object columns, and DuckDB's `hash()` treats `0.0` and `-0.0` as
equal, so today's hash misses that change. **Polars and Arrow**: buffer
addresses are not exact. Freed addresses come back (9 of 20 `replace_column`
calls in one experiment landed on the learned address). Polars and pyarrow share
numpy's and pandas' memory without copying. And a pyarrow buffer can be written
through Python's buffer protocol. ADR 0076's premise ("Arrow is immutable") is
false. **Remote files**: DuckDB's file system gives a version tag (the HTTP
ETag) from one HEAD request. That is exact on S3, but not on every HTTP server
(nginx builds its ETag from mtime in seconds and size). **Local files**: the
present key plus inode and ctime, and git's racy rule: a file modified within
the resolution before the stat is hashed. **Streams**: nothing better than the
hash taken while copying.

| Kind | Best sign | Exact? | API | Hash still needed? |
|---|---|---|---|---|
| 1. Table of an in-memory database; view | sqlearn's own count of writing commits per attached database, kept by a `TransactionCommit` hook on every connection; a view resolved to its base tables by binding it | Exact per database, never goes back; coarse (any table's write moves it); ambiguous, and detectable, when the reading transaction has uncommitted writes of its own | Public extension C++ API (`ExtensionCallback`, `ClientContextState`, `MetaTransaction`), not the stable C API | Yes, when the count moved (per-table refinement only through private internals) |
| 2. Table of a database file | The same commit count, plus the file's checkpoint iteration and stat for identity across attachments | Exact per database while attached (DuckDB's file lock keeps other processes out); **today's block key is not exact** (block ids reused, shown) | As 1; `SingleFileBlockManager::GetCheckpointIteration()` public C++ | Yes, when the count moved |
| 3. pandas, numpy | None from metadata; a byte hash of the buffers (xxh3-128) in C++ | Hash: exact up to collision, and stricter than today's (`-0.0`, NaN payloads); object columns must hash contents, not pointers | numpy buffer protocol (public); pandas `_mgr` blocks (private) or per-column `.array` (public) | Yes, always |
| 4. Polars DataFrame / LazyFrame | None exact; a byte hash over the Arrow C stream's buffers | Addresses not exact (reuse, shared numpy/pandas memory, writable exports) | `__arrow_c_stream__` (public) | Yes, always |
| 5. Arrow Table / RecordBatch / C stream | Same as 4; a Dataset over files: each file's key (kind 7 or 6) | Addresses not exact (same reasons) | Arrow C data interface (public) | Yes, except a Dataset over files |
| 6. Remote files | ETag (DuckDB's `version_tag`) from one HEAD, with size and last_modified | Exact on S3 (ETag changes with content); not guaranteed on plain HTTP (weak ETags, nginx's mtime-size ETag); Last-Modified one-second | DuckDB `FileSystem::OpenFile` + `GetVersionTag` (public C++) | Yes: no ETag, a weak ETag, or a Last-Modified within the racy window |
| 7. Local files, globs | Real path, size, mtime (ns), plus inode, device and ctime; racy rule | Exact except the racy case, which is detectable | POSIX `stat` / Windows file info, also DuckDB's `FileMetadata` | Only for racy files (and file systems with no ctime) |
| 8. Streams | The hash taken during the copy | Exact (the copy is what is learned) | as today | Already taken, at no extra read |

## 1. A table of an in-memory DuckDB database, and a view

**No per-table version exists.** `DataTable`
(`src/include/duckdb/storage/data_table.hpp`) holds
`atomic<DataTableVersion> version` (line 335). That is the table's generation
for ALTER/DROP (`MAIN_TABLE`/`ALTERED`/`DROPPED`, line 57), not a change
counter. `RowGroupCollection` keeps `total_rows`, `next_row_id` and
`allocation_size` (lines 247–262), none of which sees an UPDATE. `RowGroup` has
`has_changes` (row_group.hpp:338). It is a flag for the checkpointer
(row_group.cpp:94, 459, 1936), not a version.

**Commit ids are stamped on the data but do not last.** Inserts and deletes
carry the committing transaction's id in `ChunkVectorInfo` (`chunk_info.hpp`,
`constant_insert_id`, `constant_delete_id`, `mask_delete_id`). Updates carry
`UpdateInfo::version_number`, set in `CommitState::CommitEntry`
(`src/transaction/commit_state.cpp:393`). These are cleaned up once no running
transaction needs them (`ChunkVectorInfo::Cleanup(VisibilityBound)`,
chunk_info.hpp:71; the update chain's cleanup), so the trace of an old update
goes away. A "largest commit id in the table" sign can therefore drop and come
back to the same value (ABA). It is not exact, and walking it means private
storage internals. **Unverified** in detail; read from the headers only.

**Database-wide counters, and why most fail.**

- `DuckTransactionManager::last_commit` (duck_transaction_manager.hpp:138) is
  set on *every* commit, read-only ones included
  (`duck_transaction_manager.cpp:394`, `421`: every transaction draws a commit
  timestamp from the same counter as starts). It moves on every query, so it is
  useless as a sign.
- `StorageManager::wal_size` (`storage_manager.hpp:188`): for an in-memory
  database, each commit adds its undo buffer's estimated size
  (`duck_transaction_manager.cpp:386–390`). That size is positive for any
  change (`undo_buffer.cpp:118`). But the counter is reset to 0 by every
  checkpoint (`in_memory_checkpoint.cpp:50`; WAL truncation for files,
  `write_ahead_log.cpp:35–88`). The checkpoint counter that would disambiguate,
  `next_checkpoint_id`, has no getter: only `NextCheckpointId()`, which
  increments it (duck_transaction_manager.hpp:61). So `wal_size` can return to
  a value seen before. Not exact. `pragma_database_size()` reports `wal_size`
  as a human-readable string and reports 0 for in-memory databases
  (`storage_manager.cpp:956–967`; e1: `'0 bytes'` throughout).
- duckdb-python's `SourceRegistry::CatalogVersion()`
  (`engine/duckdb-python/src/include/duckdb_python/engine/connection.hpp:126–140`)
  counts every non-`SELECT` statement submitted through duckdb-python's client,
  on any connection of the database (it is an `ObjectCache` entry shared by the
  database), plus Python registrations. Its purpose is rebinding names. It
  misses writes made through the C++ API (sqlearn's own `duckdb::Connection`,
  extensions, appenders called from C++). It is incremented *before* the
  statement runs (`src/engine/connection.cpp:352`, `363`, `447`, `455`), so a
  reader that runs between the count and the commit stores the new count with
  the old data. Not exact.

**The exact sign: count the writing commits.** Every commit goes through
`TransactionContext::Commit` (`src/transaction/transaction_context.cpp:62–89`).
The other `Commit()` calls in `src/` (`con.Commit()` in `database.cpp`,
`wal_replay.cpp`, the C API) all reach it through a `Connection`. After a
successful commit it calls `TransactionCommit(MetaTransaction&, ClientContext&)`
on each `ClientContextState` registered on that connection (line 81–83). sqlearn
can:

1. register an `ExtensionCallback`
   (`src/include/duckdb/planner/extension_callback.hpp`; registry via
   `DBConfig::GetCallbackManager()`, config.hpp:390) whose `OnConnectionOpened`
   adds sqlearn's state to each new connection, then add the same state to every
   existing connection (`ConnectionManager::GetConnectionList()`).
   `AddConnection` calls the callback under the same lock `GetConnectionList`
   takes (`src/main/connection_manager.cpp:12–41`), so no connection is missed,
   provided the state is added idempotently;
2. in `TransactionCommit`, add one to a per-database counter for each database
   whose transaction in the `MetaTransaction` was made read-write.
   `MetaTransaction::ModifiedDatabase()` (meta_transaction.hpp:77) names the
   one non-temporary database written, but leaves out the temporary and system
   databases (`meta_transaction.cpp:270–273`). For temporary tables, check each
   per-database transaction's read-only flag instead.

Properties: the count only goes up, it is cheap (one atomic per database), and
it sees INSERT, UPDATE, DELETE, ALTER, DROP/CREATE, COPY, MERGE and appenders
alike, since all of them commit. Its race is the safe one: the hook runs after
the commit is visible, so if sqlearn **reads the count before it reads the
data**, a commit in between makes it learn new data under an old count. That
gives one needless re-learn later, never a stale answer. Two ambiguities, both
detectable: (a) sqlearn reads through a connection whose open transaction has
uncommitted writes of its own (they are visible to it, not counted, and a
ROLLBACK undoes them). Then the transaction is read-write for that database:
hash. (b) The hook was not installed when the data was last learned: hash. The
database's identity needs a value that is never reused. `duckdb_databases()`'s
`database_oid` was not reused across three ATTACH/DETACH rounds (experiment
inline, 22612, 22616, 22620), but that is not shown to be guaranteed
(**unverified**). **Unverified by experiment**: the hook needs C++, so this
rests on reading the source; a spike should prove it, including that the
duckdb-python default connection and cursors pass through it.

**Per table.** The count is per database, so a write to table `u` makes `t`
look changed (a re-hash, never a stale answer). A per-table refinement needs to
know which tables a commit touched. In the hook, that means walking the
`DuckTransaction`'s undo buffer (`AppendInfo`, `DeleteInfo`, `UpdateInfo` carry
their tables): private internals, and the cost grows with the rows written, not
the table. A plan walk in `OnFinalizePrepare` would miss appenders, which write
without a statement. Both are left as a later spike (**unverified**).

**What SQL gives for an in-memory table** (e1): `pragma_storage_info('t')` gives
segments with no blocks (`block_id` NULL, `persistent` false). `has_updates`
counted 14 segments after the first UPDATE and still 14 after a second UPDATE
of the same row. That is the same gap as the file case. After `CHECKPOINT` the
in-memory table showed 12 "persistent" segments at block `-1`.
`duckdb_tables()` gives `estimated_size` (the row count), `column_count`,
`index_count` and `sql` (`duckdb_tables.cpp:61, 147–164`): none sees an
UPDATE.

**A view.** `duckdb_dependencies()` was empty for `CREATE VIEW v AS SELECT ...
FROM t JOIN u` (e1): DuckDB does not record a view's tables. Bind the view's
query (`SELECT * FROM v`) in C++ and collect the base tables its plan scans, at
any depth of nested views. If every source is a table, the view's sign is the
signs of those tables' databases. Any other source (a table function, a file, a
Python object) takes that source's kind, or the hash. **Unverified**: the plan
walk was not written.

## 2. Tables of a database file

**Today's key is not exact, beyond the known gap.** `GetFreeBlockIdInternal`
takes the smallest free block id (`single_file_block_manager.cpp:913–922`,
`*free_list.begin()`). e1, on a 300,000-row table:

| Step | Blocks (persistent) | Edited row groups | WAL bytes |
|---|---|---|---|
| f0 after CHECKPOINT | [-1, 0] | none | 0 |
| f1 UPDATE | [-1, 0] | [0] | 174 |
| f2 second UPDATE, same row group | [-1, 0] | [0] | **310** |
| f3 CHECKPOINT | [-1, 0, 2] | none | 0 |
| f4 UPDATE + CHECKPOINT | [-1, 0, 3] | none | 0 |
| f5 UPDATE + CHECKPOINT | **[-1, 0, 2]** | none | 0 |

Learned at f3 and changed twice, the table shows f3's key again at f5 with
different values: a stale answer. The second UPDATE (f2) leaves the key as it
was, which is the known gap. The WAL size does see it (174 → 310 bytes).

**Signs considered.** The WAL size grows with every committed write
(`SetWALSize(writer->GetFileSize())`, `write_ahead_log.cpp:63, 88, 575`). The
file's checkpoint iteration (`header.iteration = ++iteration_count`,
`single_file_block_manager.cpp:1350`; public `GetCheckpointIteration()`,
`single_file_block_manager.hpp:138–140`) grows with every checkpoint. The pair
(iteration, WAL size) is nearly exact, with two weak points. During a concurrent
checkpoint, DuckDB 2.0 writes new commits to a second WAL
(`storage_manager.cpp:269–272`), so the size's meaning is unclear: treat an
active checkpoint (`DuckTransactionManager::GetActiveCheckpoint()`) as
ambiguous. And a checkpoint that skips the WAL write
(`duck_transaction_manager.cpp:341–344`) changes the iteration only. The
commit count of §1 is simpler and covers both. While a file is attached,
DuckDB's file lock keeps other processes from writing it (**unverified**:
DuckDB's documented single-writer rule, not traced in source), so every change
passes through this process's hook.

**Proposal.** Per attached file database: the commit count (exact, per
database). For identity across ATTACH/DETACH and for G11's stable key: the real
path, device, inode, size, mtime (ns) and ctime of the file and of its `.wal`,
plus the header's checkpoint iteration. When the count moved, hash the table, or
read a per-table sign if the spike of §1 finds one. Drop the block-list key:
it is not exact.

## 3. pandas DataFrames and Series, numpy arrays

**No metadata sign. A write into the same buffer leaves no trace.** e2/e3:

- numpy `a[0] = 9`: the data pointer is the same, and numpy keeps no counter.
- pandas 3.1 with no other reference to the block: `df.loc[0,'a'] = 99` and
  `df.iloc[1,0] = 98` write in place (block pointer unchanged); `df['a'] *= 2`
  makes a new buffer.
- `df['a'].to_numpy()` and `df.values` are read-only views in pandas 3.1, but
  `v.setflags(write=True)` is allowed, and the write then reaches the frame.
  It is silent and needs no private API.
- Constructors copy numpy input by default in pandas 3.1 (`Series(arr)`,
  `DataFrame({'a': arr})`, `DataFrame(2d)` all saw no later write to `arr`), but
  `DataFrame({'a': arr}, copy=False)` shares, and a write to `arr` changes the
  frame with no pointer change.
- **Copy-on-Write as a sign.** If sqlearn keeps a shallow copy
  (`df.copy(deep=False)`), pandas' reference tracking makes the user's next
  write through pandas copy the block first, so the pointer changes (e2: true).
  But it is not exact (a write through a shared numpy array, through
  `setflags`, or through `_mgr` blocks keeps the pointer: e2). It keeps the
  user's data alive, which is G2's anti-goal. And it turns every first write
  after `learn` into a copy of the whole block, which changes how the user's
  code performs. Rejected.
- **Object columns**: mutating a list held in an `object` column changed what
  the frame shows with no buffer changed (e3). A hash of the pointer array would
  be stale. Hash the objects' contents.
- The default `str` dtype is Arrow-backed (`ArrowStringArray`, storage
  `pyarrow`). A `loc` write replaced its buffers (e3). It cannot be trusted by
  address for the reasons in §5.

**The cheapest exact hash.** One read of each column's bytes in C++, XXH3-128
(or XXH3-64; 128 bits makes a collision negligible). Per column, it reads:

- numeric, bool, datetime and timedelta blocks: the referenced bytes, following
  strides (pandas' 2-D blocks are (columns × rows), each column contiguous;
  numpy views may not be);
- masked (`Int64`, `boolean`): data and mask;
- categorical: codes, plus the categories once;
- Arrow-backed (`str`, `*[pyarrow]`): validity, offsets and only the referenced
  slice of the data buffer, per chunk, respecting the array offset;
- `object` and Python-backed `StringDtype("python")`: each element's contents
  (a `str` by its UTF-8 bytes from `PyUnicode_AsUTF8AndSize`, which caches the
  bytes on the object; a number by its value). Any other object: no cheap exact
  hash, so fall back to DuckDB's conversion and today's hash;
- plus the dtypes, shape, column names and the index (by the same rules).

Hashing bytes is stricter than today's `bit_xor(hash(t, rn))`. DuckDB's `hash()`
gives `0.0` and `-0.0` the same value, and all NaNs the same value
(experiment: `hash(0.0)=hash(-0.0)` true), so a change from `0.0` to `-0.0` is
missed today. Bytes differing under a null slot only cause a re-learn, never a
stale answer. It reads every byte once, at memory speed, against DuckDB's
row-by-row pipeline today. The cost is not measured (ADR 0072). Reaching the
blocks: `df._mgr.blocks` is private; the per-column `Series.array` and the
numpy buffer protocol are public, so start with those.

## 4. Polars DataFrames and LazyFrames

`Series._get_buffer_info()` does not exist in Polars 2.2.0 (AttributeError, e4).
The buffers were read through the public Arrow C stream (`pa.table(df)`, zero
copy, e5). The addresses repeat between exports.

Polars' own in-place methods never wrote an existing buffer (e5/e6): `df[0,'a']
= 9`, `df[1,'s'] = 'Q'`, `replace_column`, `insert_column`, `extend`,
`vstack(in_place=True)`, `drop_in_place`, `Series.scatter` (even as sole owner),
`Series.append`, `Series.extend` and `Series.__setitem__` all changed the
addresses. `Series.set` returns a new Series. `rechunk(in_place=True)` of one
chunk changes nothing. Yet the addresses are **not exact**:

- **Address reuse (ABA)**: 20 `replace_column` calls with new values put the
  column back at the learned address and length 9 times (e7). The same
  happened for 4 of 20 new pyarrow tables and 1 of 20 numpy arrays. To make
  addresses an identity, the learned buffers must be kept alive, which keeps the
  user's data alive after they replace it.
- **Shared memory**: `pl.Series(np_array)`, `pl.from_numpy` (1-D and
  Fortran-order 2-D) and `pl.from_pandas` share the source's buffer. A later
  numpy or pandas write changed the Polars frame with no address change (e5,
  e6). Polars' `to_numpy()` view refuses `setflags(write=True)`, but an Arrow
  export of a Polars buffer is writable through `memoryview` (§5).

A **LazyFrame** is a plan holding its in-memory sources as they were at
`.lazy()`: a Polars-API write to the frame afterwards did not change the
LazyFrame (its `serialize()` was unchanged). But `serialize()` embeds the data
(9,262 bytes for 1,000 rows), so its cost grows with the data. A scan plan names
its files (`scan_parquet` path in the JSON plan; `explain()` shows `Parquet SCAN
[p.parquet]`). An exact sign would need the plan's sources walked: files by
kind 7, frames hashed, and any Python UDF (`map_elements`) treated as
untrustworthy. This is private and not built. Evaluating the plan is a full read
anyway, so hash the stream as it is read (kind 8's way).

## 5. Arrow

Not immutable (e8):

- `pa.array(np_array)` and `pa.table({'a': np_array})` share numpy's buffer; a
  write to the array shows in the table.
- `pa.Table.from_pandas(df)` shared the frame's block: `df.loc[0,'a'] = 42`
  showed in the Arrow table.
- A buffer pyarrow allocated itself is writable through
  `memoryview(buf).cast('B')` (readonly False) and through `np.frombuffer(buf)`
  (writeable True). The write showed in the table (`-7.0`).
  `Buffer.is_mutable` was True for both.
- `to_numpy(zero_copy_only=True)` gives a read-only view that refuses
  `setflags(write=True)`. `pa.py_buffer(bytearray)` wraps a writable source.
- Address reuse, as in §4.

So address + length + offset is not an exact identity. Hash the buffers as in §3
(validity, offsets, the referenced data slice, per chunk). A `pyarrow.dataset`
over files: each fragment's file by kind 7 (local) or 6 (remote), plus the
dataset's schema and partitioning; the file list from the dataset itself.
**Unverified**: no dataset experiment was run.

## 6. Remote files

`read_blob` and `read_text` push the projection down
(`src/function/table/read_file.cpp:104–121`). Without `content`, the file is not
read: `requires_file_open` is set only for the content column. But for a remote
file, `size` or `last_modified` opens a handle
(`src/function/table/direct_file_reader.cpp:70–76`, "Remote metadata is obtained
from the opened handle"). With httpfs, opening sends a HEAD request (the
documented behaviour, and httpfs PR #45 skips it when an S3 glob already gave
the values; httpfs's source is not in the repository, so **unverified** against
source). The columns are `size` and `last_modified` (TIMESTAMP_TZ). No ETag
column. In C++, DuckDB's `FileMetadata` carries `version_tag` ("e.g., HTTP
ETag", `src/include/duckdb/common/file_system.hpp:96–98`), and
`FileSystem::GetVersionTag(FileHandle&)` (line 232) is public C++.

DuckDB's own rule for its external file cache
(`src/storage/external_file_cache/external_file_cache.cpp:197–228`): if there is
a version tag, trust it alone. Otherwise compare last_modified, and trust it
only if more than 10 seconds old ("some file systems use a low resolution
clock"). With neither, trust the size within the server's Cache-Control
freshness (lines 244–252).

How exact each part is:

- S3: "The ETag reflects changes only to the contents of an object, not its
  metadata" (AWS S3 API reference, Object). It is an MD5 for single-part SSE-S3
  or plain uploads, and something else for multipart, SSE-KMS and SSE-C. Any new
  content gives a new ETag, barring a hash collision. S3 has been strongly
  read-after-write consistent since 2020 (**unverified** here). Exact.
- Plain HTTP: an ETag may be weak (`W/`, semantic equivalence only). nginx's is
  `hex(mtime)-hex(size)` with mtime in seconds (several secondary sources). So a
  same-size rewrite within a second keeps it. Last-Modified has one-second
  resolution (an HTTP-date). Not exact: apply the racy rule to the server's
  Last-Modified (only trust it if it is older than the moment of the request by
  more than a margin, as DuckDB's 10 s), and hash otherwise.
- A server with neither ETag nor Last-Modified: hash (download).

## 7. Local files and globs

Today: real path, size, mtime in ns (`engine/src/session/keys.cpp:111–138`).

**git** (Documentation/technical/racy-git.txt): compares mtime, ctime, uid, gid,
inode, size and mode (dev only under `USE_STDEV`, nanoseconds only under
`USE_NSEC`). An entry whose mtime is the same as or newer than the index file's
own timestamp is "racily clean": its content is compared, and on the next index
write its cached size is set to 0 so it never matches by stat again.

**DuckDB** keeps device, inode, size and mtime (µs) as a local file's version
tag (`local_file_system.cpp:242–256, 2118–2124`). DuckDB's cache trusts mtime
only when it is over 10 s old (§6).

**File system resolutions** (from documentation, **unverified** here): APFS
nanoseconds; ext4 nanoseconds in large inodes, but stamped from the kernel's
coarse clock (one tick, about 1–10 ms); NTFS 100 ns, its last-write time
sometimes updated lazily; FAT 2 s; HFS+ 1 s; network file systems vary.

**Extra signs.** The inode changes when an editor saves by writing a new file
and renaming it. ctime cannot be set by the user (`touch -d`, `cp -p`,
`rsync -t` and tar set mtime, and the kernel sets ctime to now), so it catches a
rewrite whose mtime was put back. On Windows, `st_ctime` is the creation time,
not a change time (NTFS has a ChangeTime in `FILE_BASIC_INFO`; **unverified**
whether sqlearn can read it simply). Bazel keeps (ctime, inode, size) for a
file's digest cache, choosing ctime because mtime can be set (**unverified**,
from memory of `FileContentsProxy`).

**Rule.** Key = (real path, device, inode, size, mtime ns, ctime ns). Take the
stat before reading. At learn time, record the stat time. If the file's mtime or
ctime falls within the file system's resolution (or a fixed margin, DuckDB's
10 s, for unknown file systems) of the stat time, the key is racy: mark it, and
the next comparison hashes the file instead of trusting the stat (git's
smudging). Stat again after the read; if anything changed during the read, do
not store the key.

## 8. Streams from another process

A stream (an Arrow reader, a capsule) can be read once only. G2 copies it, and
the hash taken during the copy costs no extra read. The copy is what is learned,
so the hash is exact for it. There is nothing to gain; confirmed.

## What this means for sqlearn

Proposed rule for the ADR: **a key is a sign that cannot stay the same when the
data changes. Metadata gives it where a sign exists that only moves forward or
is tied to the content. Whenever the sign is missing, moved, or ambiguous in a
way sqlearn can detect, the content hash decides. A sign that can come back to
an earlier value (a pointer, a block id, a size that resets) is never a key.**
Per kind:

1. DuckDB tables, in memory or in a file, and views over them: sqlearn's commit
   count per attached database (hook on every connection). Unchanged: reuse.
   Changed, or the reading transaction holds its own writes, or the hook was
   not yet installed: hash the table. Replace today's block-list key, which is
   not exact.
2. pandas, numpy, Polars, Arrow in memory: always the hash, moved from DuckDB's
   `hash(t, rn)` to a byte hash of the buffers in C++ (contents for object
   columns). This also fixes the `-0.0` blind spot.
3. Remote files: ETag where strong (and on S3), else Last-Modified under the
   racy rule, else the hash.
4. Local files: the present key plus inode, device and ctime, with git's racy
   rule.
5. Streams: the copy's hash, as built.

Correct ADR 0076's statement that Arrow and Polars are immutable (shown false
above). Correct G2 spec §4.3's database-file key (block ids are reused).

**Still unknown** (each a spike before the ADR fixes it):

- ~~That the `TransactionCommit` hook sees every commit in practice, and a
  database identity that is never reused~~: shown by the trial (T1 to T3),
  with a correction to how the hook reads the transactions.
- A per-table refinement of the commit count (undo buffer walk, private).
- httpfs's exact HEAD handling and how it fills `version_tag`, from its source.
- Whether a cheap check can tell that a Polars or Arrow buffer is owned by
  Polars or Arrow and not borrowed from numpy or pandas (no such public API was
  found).
- ~~Windows' change time, and each file system's real resolution~~: shown
  by the trial (T13).
- The hash's cost against the metadata: only on Tomas's go-ahead (ADR 0072).

## Remote stores: what the documentation promises

Read from each provider's official documentation on 2026-12-16 by a research
agent, on Tomas's word ("spawn agent to research official documentation and
then we will be sure"). Nothing here was tested against a real store. The
question: when an object's content is replaced, is its version tag (ETag)
guaranteed to differ? Tomas then ruled that remote files stay hashed ("hash
all remote... simple and safe"); this is kept for the later part.

| Store | The sign to use | Exact? | Source |
|---|---|---|---|
| Amazon S3, general purpose buckets | ETag and size; the version id in a versioned bucket | By construction, not by promise: the tag is an MD5 of the content (of the parts' MD5s for a multipart upload), so only a collision keeps it | `docs.aws.amazon.com/AmazonS3/latest/API/API_Object.html` |
| Amazon S3, directory buckets | ETag | Promised: unique to the object | `docs.aws.amazon.com/AmazonS3/latest/userguide/s3-express-differences.html` |
| Google Cloud Storage | The generation number (the ETag also moves) | Promised | `docs.cloud.google.com/storage/docs/metadata` |
| Azure Blob Storage | ETag | Promised: renewed on every write | `learn.microsoft.com/en-us/azure/storage/blobs/concurrency-manage` |
| Cloudflare R2 | ETag and size | Made as S3's; not promised in words | `developers.cloudflare.com/r2/objects/upload-objects/` |
| MinIO and other S3-like servers | ETag, size and Last-Modified | Not guaranteed: convention only | not found officially |
| Any HTTP server | A strong ETag | Promised by RFC 9110 §8.8 only if the server follows it; a weak tag (`W/`) and Last-Modified (one second) are not exact | `rfc-editor.org/rfc/rfc9110.html` |

- **S3's own words** for the tag: "The ETag reflects changes only to the
  contents of an object, not its metadata." For objects encrypted with a
  customer's key (SSE-KMS, SSE-C) the documentation says only that the tag is
  not an MD5 of the data; how it is made was not found.
- **S3 answers with the newest state**: a HEAD after a successful overwrite
  returns the new object's metadata (its consistency model, the user guide's
  welcome page).
- **DuckDB's `httpfs`** (its repository's `main`, which may be ahead of the
  pinned release): a HEAD on open, a two-byte ranged GET where HEAD is
  refused; it reads the length, Last-Modified and ETag; the HEAD is skipped
  when a listing already gave them. `enable_http_metadata_cache` is off by
  default (the cache then lasts one query); on, a cached answer can stand in
  for a fresh HEAD. It treats only a strong ETag as a condition for reads.
- **What could keep a tag with other content**: an MD5 collision built on
  purpose (S3, R2, MinIO); a weak tag, or a server or CDN building its tag
  from time and size; a cached answer; HEAD and GET answering with different
  tags behind a CDN or compression; an S3-like server that is not strongly
  consistent.

## The trial (part 1, 2026-12-16)

Run on 2026-12-16 on the throwaway branch `trial-115` (deleted after part 1; its
code is in the appendix, "The trial's code"), following
[part 1's plan](../../plans/archived/2026-12-16-change-detection-part-1-trial.md).
A point is **shown** only by an experiment's output, **refuted** by a
counter-example, and **unverified** otherwise. The outputs are pasted as they
ran, trimmed of temporary folder names. What rests on reading DuckDB's source,
not on an output, is marked "from the source". After the review, a few cases it
found untried were run the same day from the branch's module (the "added after
the review" blocks). Places: the Mac (macOS 27.2, APFS), the Linux machine
(Ubuntu 24.04 arm64: its own disk, `/tmp` on `/dev/vdb`, called "ext4" below
though no output printed its file system, and the checkout shared from the Mac
over virtiofs) and the Windows VM (Windows 11 arm64: the Dev Drive `D:`, ReFS,
and `C:`, NTFS). DuckDB 2.0.1 throughout.

**The commit hook did not fail any path a user can reach.** Group A's design
stands, with the corrections below.

### T1. The commit hook sees every write, and only writes: shown (macOS)

The hook as the plan wrote it read freed memory. `TransactionContext::Commit`
calls `MetaTransaction::Commit` before the hook, and
`DuckTransactionManager::RemoveTransaction` frees each per-database
transaction that changed nothing. So in `TransactionCommit`,
`TryGetTransaction(db)->IsReadOnly()` read a freed object (the order is from
the source: `TransactionContext::Commit`, `MetaTransaction::Commit`,
`DuckTransactionManager::RemoveTransaction`). What the faulty hook printed, from
the session's log (no output file kept it):

```text
[trial-1] start=0 after CREATE+INSERT=2 after SELECT=3 commits seen=6
[trial-1] SELECT * FROM t: count 3 -> 4, commits 7 -> 9
[trial-1] SELECT 1: count 4 -> 4, commits 10 -> 12
```

Under lldb, a breakpoint on `duckdb::Transaction::SetReadWrite` stopped twice,
both times in `MetaTransaction::ModifyDatabase` from the `CREATE` and the
`INSERT` (`test_trial_writes.cpp:39` and `:40`), never for a `SELECT`, while
the hook printed `read_only=0` for every `SELECT`'s transactions. Written
transactions are kept alive, so writes were counted right, by luck.

The form that works, and that part 3 builds:

- `TransactionCommit` counts `MetaTransaction::ModifiedDatabase()`, which lives
  through the commit. DuckDB lets one transaction write to one attached
  database only (`MetaTransaction::ModifyDatabase`, from the source), so it
  names the one, but it leaves out the temporary database.
- `StatementEnd`, called while the per-database transactions still live,
  notes each one that is no longer read-only (the temporary database's
  writes); the commit adds what was noted, a rollback forgets it.

That form passed `//engine/tests/session:session_test_sanitized` (the session's
tests under AddressSanitizer and UndefinedBehaviorSanitizer,
`engine/bazel/sanitize.bzl`): 48 cases, the trial's Task 1 and 2 cases among
them; the cases added later (T2 to T6) did not run sanitized. Each row is a
fresh in-memory database holding `t`, the count of `memory` before and after:

```text
INSERT: memory 2 -> 3  ok
UPDATE: memory 2 -> 3  ok
UPDATE of no row: memory 2 -> 3  ok
DELETE: memory 2 -> 3  ok
TRUNCATE: memory 2 -> 3  ok
ALTER TABLE RENAME: memory 2 -> 3  ok
DROP then CREATE same name: memory 2 -> 4  ok
CREATE OR REPLACE VIEW: memory 2 -> 3  ok
COPY FROM: memory 2 -> 3  ok
MERGE: memory 2 -> 3  ok
C++ Appender: memory 2 -> 3  ok
C API duckdb_query: memory 2 -> 3  ok
C API appender: memory 2 -> 3  ok
BEGIN ... COMMIT: memory 2 -> 3  ok
second Connection: memory 2 -> 3  ok
CHECKPOINT (changes no data): memory 2 -> 2  ok
SELECT: memory 2 -> 2  ok
BEGIN, INSERT, ROLLBACK: memory 2 -> 2  ok
SET: memory 2 -> 2  ok
SET VARIABLE: memory 2 -> 2  ok
failed INSERT (constraint): memory 2 -> 2  ok
opened after install, uncommitted: 1 -> 1 (open) -> 2 (committed)
main count: 1 -> 1 (CREATE TEMP TABLE) -> 1 (CHECKPOINT, in memory)
```

Through duckdb-python (the module's own build, `engine._trial_*`):

```text
con.execute INSERT: memory 1 -> 2  ok
con.cursor().execute: memory 1 -> 2  ok
executemany: memory 1 -> 4  ok
con.append(DataFrame): memory 1 -> 2  ok
register then CREATE TABLE AS: memory 1 -> 2  ok
con.sql INSERT: memory 1 -> 2  ok
a write from a second thread: memory 1 -> 2  ok
con.register alone: memory 1 -> 1  ok
SELECT through con.sql: memory 1 -> 1  ok
duckdb.sql on the default connection: memory 0 -> 1  ok
```

- `CHECKPOINT` moves nothing: it changes no data, so this is right (the plan
  expected a move).
- An `UPDATE` that matches no row moves the count: a needless move, allowed.
- A write still uncommitted, read from another connection, moves nothing until
  its `COMMIT`; a rolled-back write and a failed one never move it.

Added after the review (through duckdb-python, the branch's module):

```text
CREATE INDEX: memory 2 -> 3
ALTER TABLE ADD COLUMN: memory 2 -> 3
nextval in a SELECT: memory 2 -> 2
INSERT into an attached file: f 2 -> 3
UPDATE of an attached file: f 2 -> 3
CHECKPOINT of an attached file with nothing new: f 2 -> 2
SELECT from an attached file: f 2 -> 2
```

`nextval` in a plain `SELECT` advances a sequence and moves no count. No
table's data changes, and a view or relation calling `nextval` is in doubt
anyway (A4), so no stale answer follows; part 3's tests pin it. Not tried:
`IMPORT DATABASE`, `COPY FROM DATABASE`, `CHECKPOINT` of a file holding
uncommitted WAL, and writes through an extension's own functions.

### T2. Each database counts its own writes: shown (macOS)

```text
a/b/memory/temp: start 1/1/1/temp 0/other's temp 0
after INSERT INTO a.t: 2/1/1/temp 0/other's temp 0
after INSERT INTO b.t: 2/2/1/temp 0/other's temp 0
after INSERT INTO memory.t: 2/2/2/temp 0/other's temp 0
after two temp writes on con: 2/2/2/temp 2/other's temp 0
temp oid: con 21482, other 21485
```

A temporary table's writes move its own connection's `temp` alone; a write
to a temporary table and a real one in one transaction, rolled back, moves
neither. sqlearn's copy of a stream writes to `__sqlearn_feed` alone:

```text
before {'memory': 1, 'temp': 0}
after a stream's copy {'__sqlearn_feed': 1, 'memory': 1, 'temp': 0}
after the source is dropped {'__sqlearn_feed': 2, 'memory': 1, 'temp': 0}
user databases moved: none
```

### T3. A database's identity: shown (macOS), with the instance's id added

From the source: DuckDB hands each attachment, the temporary databases
included, an `oid` from one counter per database instance
(`DatabaseManager::next_oid`, an atomic only incremented, from 20000;
`DatabaseManager::AttachDatabase` and `ClientData`'s temporary database). The
output shows twenty different `oid`s over twenty `DETACH` and `ATTACH` rounds
under one name, rising each time; that none comes back later rests on the
source. The
address is no identity: reused in 19 of 20 rounds. And the `oid` alone is not
enough across instances: five instances in a row sat at one address and gave
`memory` the same `oid`.

```text
round 0: instance 22 oid 21488 address 0x7c8f7f0318 count 1
round 1: instance 22 oid 21499 address 0x7c8f7f0318 count 1
...
round 19: instance 22 oid 21679 address 0x7c8f7f0318 count 1
20 rounds: 20 distinct oids, 1 distinct addresses (19 reuses)
instance 28 at 0x7c8e48c018: memory's oid 20746
instance 29 at 0x7c8e48c018: memory's oid 20746
...
5 instances: 5 trial ids, 1 addresses, 1 distinct memory oids
```

The identity is therefore (an id sqlearn gives each database instance on
installing the hook, from a process-wide counter; the attachment's `oid`). A
new attachment's count starts from zero.

### T4. Which table a name means: shown (macOS)

The bound plan names the table a one-part name resolved to, as
`database.schema.table`:

```text
t before USE (bound): ['readdb:memory oid 20746 version 7', 'table:memory.main.t']
t after USE o.sch (bound): ['readdb:o oid 22612 version 4', 'table:o.sch.t']
t with a temporary t over it (bound): ['readdb:temp oid 22606 version 3', 'table:temp.main.t']
```

A two-part name `main.t` also resolved to the temporary `t` when one existed
(T9's relations), so the memory must be filed by what binding resolved, never
by the text.

### T5. The lock on a file: shown on one machine, refuted between two

Within one machine, on macOS (APFS) and in the Linux machine (ext4 and
virtiofs alike), a second process:

```text
attached read-write here; another process writing: refused: IOException IO Error: Could not set lock on file ...
attached read-write here; another process reading: refused: IOException IO Error: Could not set lock on file ...
attached read-only here; another process writing: refused: IOException IO Error: Could not set lock on file ...
attached read-only here; another process reading: allowed
nothing attached here; another process writing: allowed
```

So a file attached **read-only** is as safe from other writers on the same
machine as one attached read-write, on macOS and Linux: the spec's doubt for
a read-only file can be lifted there. Windows was not tried, so it keeps the
doubt.

Between two machines the lock holds nothing. With the Mac holding a file of
the shared folder, the Linux machine wrote it over virtiofs freely, whether the
Mac had attached it read-write or read-only. While attached, the Mac's DuckDB
kept serving its own view; attached again, it read the other machine's row:

```text
Mac attached rw, the Linux machine writes over virtiofs: allowed
Mac attached rw, the Linux machine reads over virtiofs: allowed
Mac attached ro, the Linux machine writes over virtiofs: allowed
Mac attached ro, the Linux machine reads over virtiofs: allowed
the Linux machine inserted 1000000 and checkpointed
Mac sees before: [(1000, 499500)]
Mac sees after the Linux machine's write: [(1000, 499500)]
Mac sees after DETACH and ATTACH again: [(1001, 1499500)]
```

From the Mac's side the file is on its own disk: nothing in its path or file
system says that the Linux machine shares the folder (virtiofs, the one setup
tried; SMB and NFS were not tried, and a file the Mac itself opens over SMB or
NFS has a file system type it can read). Two machines writing one DuckDB file is
outside what DuckDB itself supports; that a table larger than DuckDB's memory
would then read some blocks again from disk is reasoning, not shown. That the
file's facts would catch the change at the next attach was not run (they would
differ by size and times, as T13 shows for any rewrite). The question for Tomas:
[the trial's questions](change-detection-trial.md), question 1.

### T6. A transaction left open: the stale answer shown, and how to see it (macOS)

```text
IsAutoCommit outside 1, inside BEGIN 0; count through A 3 (B's 3); A sums 1 -> 1, B sums 101
A's own uncommitted write: A sums 6, count 3, IsAutoCommit 0
after COMMIT: count 4, sum 106, IsAutoCommit 1
```

Connection A's snapshot is older than B's commit: the count read through A is
the new one, the data A reads the old one, so a hash taken through A and kept
under that count would be stale once A ends. A's own uncommitted write changes
what A reads and moves no count. `ClientContext::transaction.IsAutoCommit()`
is false in both cases and true outside: the spec's doubt rule can be applied
exactly.

### T7. A view's sources: shown, with the views' own databases from the binder (macOS)

The bound plan reaches every table through views, across databases; the views
themselves leave no node. Their databases are in what the binder records,
`StatementProperties::read_databases` (each with the catalog's `oid` and
version). In the first run below the view `o.w` and its table `o.u` shared
`o`, which could not tell the two apart; the case added after the review
puts the view in `o` over a table in `memory`, and the macro in `m`:

```text
a view (bound): ['readdb:memory oid 20746 version 6', 'table:memory.main.t']
a view over a view over two databases (bound): ['readdb:o oid 22612 version 2', 'readdb:memory oid 20746 version 6', 'table:o.main.u', 'table:memory.main.t']
table, Parquet and a frame (bound): ['readdb:memory oid 20746 version 6', 'other:get:pandas_scan', 'other:get:parquet_scan .../p.parquet', 'table:memory.main.t']
read_csv (bound): ['other:get:read_csv .../c.csv']
a CTE (bound): ['readdb:memory oid 20746 version 6', 'other:CTE_SCAN', 'table:memory.main.t']
a temporary table over a real one (bound): ['readdb:temp oid 22606 version 1', 'table:temp.main.t']
```

Added after the review:

```text
a view in o over a table in memory: ['readdb:memory oid 20746 version 1', 'readdb:o oid 22612 version 1', 'table:memory.main.t']
a macro in m over a table in memory: ['readdb:m oid 22616 version 1', 'readdb:memory oid 20746 version 1', 'fn:+', 'const:1', 'table:memory.main.t']
```

So the binder names the view's own database and the macro's, where no table
of theirs is read: a view or macro redefined moves a count the sign holds.

The catalog's version moves with the schema, not the data, so it is no sign
for data (as the research found):

```text
start: ['readdb:memory oid 20746 version 1']
after INSERT: ['readdb:memory oid 20746 version 1']
after UPDATE: ['readdb:memory oid 20746 version 1']
after CREATE TABLE other: ['readdb:memory oid 20746 version 2']
after CREATE OR REPLACE VIEW: ['readdb:memory oid 20746 version 3']
```

### T8. What binding hides: a variable leaves no trace (macOS); refutes A4 as written

| In the view | The bound plan | After DuckDB's optimizer |
|---|---|---|
| `random()` | `fn:random` | `fn:random` |
| `now()` | `fn:now` | a constant (the time) |
| `nextval('s')` | `fn:nextval` | `fn:nextval` |
| `getvariable('k')` | **a constant, `const:42`** | the same |
| a scalar macro | its body, `fn:+`, `const:1`: no trace of the macro | the same |
| a table macro | its body's table: no trace of the macro | the same |
| a Python function (`create_function`) | `fn:py_twice` | the same |
| `current_setting('TimeZone')` | `fn:current_setting` | a constant |

```text
a view holding getvariable (bound): ['readdb:memory oid 20746 version 7', 'fn:+', 'const:42', 'table:memory.main.t']
the same view after SET VARIABLE k = 7 reads [(8,)]
a view holding getvariable, after the change (bound): ['readdb:memory oid 20746 version 7', 'fn:+', 'const:7', 'table:memory.main.t']
```

So the bound plan, not the optimized one, is the one to read. But the spec's
A4 refuses `getvariable` through a list of what is allowed, and in the bound
plan a variable is only a constant, which any list must allow; and
`SET VARIABLE` moves no count (T1) and is no setting. As written, a view
holding a variable, its value then changed, would be trusted: a stale
answer. So A4 cannot follow its rule as written. The question for Tomas:
[the trial's questions](change-detection-trial.md), question 2. A macro
cannot change without a write to its database, which the binder records
(T7, the macro in `m`). Added after the review: `current_schema()`,
`current_database()` and `version()` stay functions in the bound plan
(`fn:current_schema`, `fn:current_database`, `fn:version`); `getenv` does not
exist in this build. Not tried: what registering a Python function again
under the same name does to a view that calls it.

### T9. A relation's text: shown (macOS)

`sql_query()` gives each relation's query as text, and binding that text gives
its sources as for a view:

```text
con.sql(...): sql_query() = 'SELECT a FROM main.t WHERE a > 0'
con.table('t').filter(...): sql_query() = 'SELECT * FROM "main"."t" WHERE (a > 0\n)'
a relation of a cursor: sql_query() = 'SELECT * FROM main.t'
a relation of a cursor through its text (bound): ['readdb:temp oid 22606 version 3', 'table:temp.main.t']
```

The text is bound again by name: here a temporary `t` existed, and `main.t`
meant it (T4).

### T10. The settings: shown (macOS)

`duckdb_settings()` gives 168 rows, and none moved by itself between two reads
with nothing set.

### T11. An Arrow dataset: its filter is private; refutes B3 (macOS)

```text
type FileSystemDataset
.files ['year=2024/p0.parquet', 'year=2024/p1.parquet', 'year=2025/p0.parquet', 'year=2025/p1.parquet']
.schema a: int64; year: int32
.partitioning <pyarrow._dataset.HivePartitioning object at ...>; schema year: int32
.partition_expression of each fragment ['(year == 2024)', '(year == 2024)', '(year == 2025)', '(year == 2025)']
filtered: type FileSystemDataset, .files ['year=2024/p0.parquet', 'year=2024/p1.parquet', 'year=2025/p0.parquet', 'year=2025/p1.parquet']
filtered's attributes about filters: ['filter', 'partition_expression']
filtered._scan_options: {'filter': <pyarrow.compute.Expression (year == 2025)>}
DuckDB reads the dataset: (8, 80984); the filtered one: (4, 40502)
DuckDB reading the same files itself: (8, 80984)
over a table in memory: type InMemoryDataset, has .files: False
```

The file list, the schema and the partitioning are public, and DuckDB reads
exactly the listed files. But a filtered dataset (pyarrow 26.0.1's
`Dataset.filter`) lists the same files, and its filter is held only in the
private `_scan_options`; DuckDB honours it (4 of 8 rows). So sqlearn cannot
tell, through public attributes, whether a dataset carries a filter, and the
spec forbids private internals where it matters. B3 therefore stays hashed
unless Tomas rules otherwise:
[the trial's questions](change-detection-trial.md), question 3.

### T12. Parquet's row count and statistics from the footer alone: shown (macOS)

From DuckDB's own file-system log (`enable_logging('FileSystem')`), not timed,
on a 286 MB file of 20 row groups:

```text
parquet_file_metadata: [(20000000, 20)]
  1 reads logged, 262144 bytes (0.092% of the file)
parquet_metadata (statistics): [(0, 20, '0', '9013247', 0), (1, 20, '0.0', '7511037.5', 0), (2, 20, 'text 0', 'text 9999999', 0)]
  1 reads logged, 262144 bytes (0.092% of the file)
a full read (for comparison): [(199999990000000, 20000000)]
  21 reads logged, 80301751 bytes (28.036% of the file)
```

### T13. A file's facts on each place: shown, with two corrections

Per place: 2000 rewrites of one size in a tight loop; the modification time
set back; the contents rewritten and the modification time put back; a
replace by rename; a delete and a new file; 200 files made and deleted at
one path.

| | macOS, APFS | Linux, ext4 | Linux, virtiofs | Windows, ReFS (`D:`) | Windows, NTFS (`C:`) |
|---|---|---|---|---|---|
| distinct modification times in 2000 same-size rewrites | 2000 | 2000 | 2000 | **25** | **32** |
| smallest step seen | 33 µs | 26 µs | 167 µs | 1.8 ms | 1.7 ms |
| the change time moves when the modification time is set back | yes | yes | yes | yes (`FILE_BASIC_INFO.ChangeTime`) | yes |
| rewritten and its modification time put back: the change time moves | yes | yes | yes | yes | yes |
| replace by rename: a new identity number | yes | yes | yes | yes | yes |
| identity numbers reused in 200 files at one path | 0 | **199** | 0 | 0 | 0 |
| birth time of a file deleted and made anew | new | not tried (Python 3.12 shows none; `statx` has one) | not tried (as ext4) | new | **the old one** |

- **Windows' times are coarse**: of 2000 same-size rewrites, 1975 (ReFS) and
  1968 (NTFS) shared their predecessor's modification and change times, so a
  rewrite within the same tick leaves every fact the same. The "too fresh"
  rule covers it; its 10-second margin is far above the steps seen.
- **ext4 reuses an identity number at once** (199 of 200; a file deleted and
  made anew got the old number back). The number still catches a swap by
  rename; a new file is caught by its times.
- **NTFS keeps the old birth time** for a file deleted and made anew under the
  same name within seconds (Windows' file-name tunnelling): there the birth
  time shows nothing, and the identity number and times decide.
- Linux has a birth time on ext4 and virtiofs (`stat -c %W`, through `statx`,
  gave one on each), which Python 3.12's `os.stat` does not give; whether it
  is new for a file deleted and made anew there was not tried. Part 4 reads it
  from C++ and its tests try it.

### T14. Not tried

- A table of SQLite or PostgreSQL attached through an extension: not
  installed (nothing is downloaded). The spec hashes it on every read.
- A macro defined in another database than the tables it reads (T8).
- The commit hook on Linux and Windows: the trial's C++ ran on macOS alone
  (the locked Clang on Linux refused the trial's plan walk with
  `-Wlifetime-safety-invalidation`, a known trap; Windows builds no
  DuckDB-linked test program). Part 3's tests run on the five places.
- The lock on Windows, and between two machines over SMB or NFS.
- Whether a second DuckDB instance in the same process is kept out by the
  lock (POSIX locks belong to a process).

## Appendix: the experiments

Run on 2026-12-15 on the Mac, from a scratch folder, with the checkout's
`.venv`; kept here as they ran, never run by the checks.

### e1_duckdb.py

```python
import duckdb, os, tempfile

con = duckdb.connect()
con.execute("CREATE TABLE t AS SELECT range AS a, range*2 AS b FROM range(300000)")
con.execute("CREATE TABLE u AS SELECT 1 AS x")
con.execute("CREATE VIEW v AS SELECT a FROM t JOIN u ON true")
print("deps:", con.execute("SELECT * FROM duckdb_dependencies()").fetchall())


def st(name):
    return con.execute(
        f"SELECT count(*), count(*) FILTER (WHERE has_updates), count(*) FILTER (WHERE persistent), list(DISTINCT block_id) FROM pragma_storage_info('{name}')"
    ).fetchall()


def dbsize():
    return con.execute(
        "SELECT database_name, wal_size FROM pragma_database_size()"
    ).fetchall()


def tables():
    return con.execute(
        "SELECT table_name, estimated_size FROM duckdb_tables()"
    ).fetchall()


print("t0", st("t"), dbsize(), tables())
con.execute("UPDATE t SET b = 7 WHERE a = 5")
print("t1 after update", st("t"), dbsize())
con.execute("UPDATE t SET b = 8 WHERE a = 5")
print("t2 after 2nd update", st("t"), dbsize())
con.execute("SELECT * FROM t LIMIT 5").fetchall()
print("t3 after read", dbsize())
con.execute("UPDATE u SET x = 2")
print("t4 after update of u", dbsize())
con.execute("CHECKPOINT")
print("t5 after checkpoint", st("t"), dbsize())
# file db
d = tempfile.mkdtemp(dir=".")
f = os.path.join(d, "x.duckdb")
c2 = duckdb.connect(f)
c2.execute("CREATE TABLE t AS SELECT range AS a FROM range(300000)")
c2.execute("CHECKPOINT")


def st2():
    return (
        c2.execute(
            "SELECT list(DISTINCT block_id ORDER BY block_id) FILTER (WHERE persistent), list(DISTINCT row_group_id) FILTER (WHERE has_updates), count(*) FILTER (WHERE NOT persistent) FROM pragma_storage_info('t')"
        ).fetchall(),
        c2.execute("SELECT wal_size FROM pragma_database_size()").fetchall(),
        os.path.getsize(f + ".wal") if os.path.exists(f + ".wal") else None,
    )


print("f0", st2())
c2.execute("UPDATE t SET a = -1 WHERE a = 5")
print("f1", st2())
c2.execute("UPDATE t SET a = -2 WHERE a = 6")
print("f2 second update same rg", st2())
c2.execute("CHECKPOINT")
print("f3 ckpt", st2())
c2.execute("UPDATE t SET a = -3 WHERE a = 7")
c2.execute("CHECKPOINT")
print("f4 upd+ckpt", st2())
c2.execute("UPDATE t SET a = -4 WHERE a = 8")
c2.execute("CHECKPOINT")
print("f5 upd+ckpt (block reuse?)", st2())
c2.execute("UPDATE t SET a = -5 WHERE a = 9")
c2.execute("CHECKPOINT")
print("f6 upd+ckpt", st2())
```

### e2_pandas.py

```python
import numpy as np, pandas as pd, gc

print("pandas", pd.__version__, "numpy", np.__version__)


def ptrs(df):
    return [
        (
            b.values.__array_interface__["data"][0]
            if hasattr(b.values, "__array_interface__")
            else id(b.values)
        )
        for b in df._mgr.blocks
    ]


def colptr(df):
    out = []
    for c in df.columns:
        a = df[c].array
        try:
            out.append(np.asarray(a).__array_interface__["data"][0])
        except Exception as e:
            out.append(repr(e))
    return out


# numpy
a = np.arange(10.0)
p0 = a.__array_interface__["data"]
a[0] = 9
print("numpy in-place write, same ptr:", a.__array_interface__["data"] == p0)
# pandas without references
df = pd.DataFrame({"a": np.arange(5.0), "b": np.arange(5.0)})
p = ptrs(df)
df.loc[0, "a"] = 99.0
print("pandas loc write, no refs, same block ptr:", ptrs(df) == p)
p = ptrs(df)
df.iloc[1, 0] = 98.0
print("pandas iloc write, no refs, same ptr:", ptrs(df) == p)
p = ptrs(df)
df["a"] *= 2
print("pandas col *= , same ptr:", ptrs(df) == p)
# pandas with a held shallow reference (CoW)
df = pd.DataFrame({"a": np.arange(5.0), "b": np.arange(5.0)})
held = df.copy(deep=False)
p = ptrs(df)
df.loc[0, "a"] = 99.0
print(
    "pandas loc write WITH held shallow ref, same ptr:",
    ptrs(df) == p,
    "held unchanged:",
    held.loc[0, "a"],
)
p = ptrs(df)
df.loc[1, "a"] = 77.0
print("second write after copy (held still referencing old), same ptr:", ptrs(df) == p)
# to_numpy writeable?
df = pd.DataFrame({"a": np.arange(5.0)})
v = df["a"].to_numpy()
print("to_numpy writeable:", v.flags.writeable)
v2 = df.values
print("values writeable:", v2.flags.writeable)
# constructor from numpy: copy?
arr = np.arange(5.0)
s = pd.Series(arr)
arr[0] = 42
print("Series(arr) shares arr (sees write):", s[0] == 42)
arr = np.arange(5.0)
d = pd.DataFrame({"a": arr})
arr[0] = 42
print("DataFrame({'a':arr}) shares arr:", d["a"][0] == 42)
arr = np.arange(10.0).reshape(5, 2)
d = pd.DataFrame(arr)
arr[0, 0] = 42
print("DataFrame(2d arr) shares arr:", d.iloc[0, 0] == 42)
arr = np.arange(5.0)
d = pd.DataFrame({"a": arr}, copy=False)
arr[0] = 42
print("DataFrame(copy=False) shares arr:", d["a"][0] == 42)
# held ref + write through user's own numpy array that backs frame
arr = np.arange(5.0)
d = pd.DataFrame({"a": arr}, copy=False)
held = d.copy(deep=False)
p = ptrs(d)
arr[1] = 43
print(
    "write via backing numpy, held ref: ptr same:",
    ptrs(d) == p,
    "value seen:",
    d["a"][1],
)
# private write via _mgr
d = pd.DataFrame({"a": np.arange(5.0)})
held = d.copy(deep=False)
p = ptrs(d)
d._mgr.blocks[0].values[0, 0] = -1
print(
    "write via _mgr blocks with held ref, ptr same:",
    ptrs(d) == p,
    "held sees it:",
    held["a"][0],
)
# string column
d = pd.DataFrame({"s": ["x", "y", "z"]})
print("string dtype:", d["s"].dtype, type(d["s"].array))
p = colptr(d)
d.loc[0, "s"] = "w"
print("string col write ptr:", p, colptr(d))
# Arrow-backed
d = pd.DataFrame({"a": pd.array([1, 2, 3], dtype="int64[pyarrow]")})
print(type(d["a"].array))
```

### e3_pandas2.py

```python
import numpy as np, pandas as pd, pyarrow as pa

d = pd.DataFrame({"a": np.arange(5.0)})
v = d["a"].to_numpy()
try:
    v.setflags(write=True)
    v[0] = -5
    print("setflags(write=True) allowed; frame sees:", d["a"][0])
except Exception as e:
    print("setflags refused:", e)
# string column arrow buffers
d = pd.DataFrame({"s": ["x", "y", "z"]})


def bufs(d, c):
    ca = d[c].array._pa_array
    return [
        (chunk.buffers()[i].address if chunk.buffers()[i] is not None else None)
        for chunk in ca.chunks
        for i in range(len(chunk.buffers()))
    ]


b0 = bufs(d, "s")
d.loc[0, "s"] = "w"
print("arrow-backed str write: buffers same:", bufs(d, "s") == b0)
print(
    "str storage:", d["s"].dtype.storage if hasattr(d["s"].dtype, "storage") else None
)
# object dtype
d = pd.DataFrame({"o": pd.Series([[1], [2]], dtype=object)})
lst = d["o"][0]
lst.append(5)
print("object column mutated element seen:", d["o"][0])
```

### e4_polars.py

```python
import polars as pl, numpy as np, pyarrow as pa

print("polars", pl.__version__)


def sig(df):
    out = []
    for s in df.get_columns():
        try:
            info = s._get_buffer_info()
        except Exception as e:
            info = repr(e)
        out.append((s.name, s.n_chunks(), info))
    return out


def capsule_sig(df):
    # via pyarrow from the C stream (zero-copy)
    t = pa.table(df)
    return [
        (
            c,
            [
                b.address if b is not None else None
                for ch in t[c].chunks
                for b in ch.buffers()
            ],
        )
        for c in t.column_names
    ]


df = pl.DataFrame({"a": [1, 2, 3], "b": [1.0, 2.0, 3.0], "s": ["x", "y", "z"]})
s0, c0 = sig(df), capsule_sig(df)
print("stream sig repeatable:", capsule_sig(df) == c0)
df[0, "a"] = 9
print("__setitem__ cell: buffer sig same:", sig(df) == s0, capsule_sig(df) == c0)
s0, c0 = sig(df), capsule_sig(df)
df.replace_column(0, pl.Series("a", [4, 5, 6]))
print("replace_column: same:", sig(df) == s0)
s0 = sig(df)
df.insert_column(1, pl.Series("z", [0, 0, 0]))
print("insert_column: same:", sig(df) == s0)
s0 = sig(df)
df.extend(pl.DataFrame({"a": [7], "z": [0], "b": [4.0], "s": ["q"]}))
print("extend: same:", sig(df) == s0, sig(df)[0])
s0 = sig(df)
df.vstack(pl.DataFrame({"a": [8], "z": [0], "b": [5.0], "s": ["r"]}), in_place=True)
print("vstack in_place: same:", sig(df) == s0)
s0 = sig(df)
df.rechunk()
print("rechunk() returns new; original same:", sig(df) == s0)
s0 = sig(df)
df["b"] = pl.Series([9.0] * len(df))
print("setitem column:", sig(df) == s0)
# numpy view writable?
df = pl.DataFrame({"a": np.arange(5.0)})
v = df["a"].to_numpy()
print("to_numpy writeable:", v.flags.writeable)
try:
    v.setflags(write=True)
    v[0] = -1
    print("setflags write ok; polars sees:", df["a"][0])
except Exception as e:
    print("setflags refused:", e)
# from numpy zero copy?
arr = np.arange(5.0)
df2 = pl.from_numpy(arr, schema=["a"])
arr[0] = 42
print("from_numpy shares buffer:", df2["a"][0])
arr = np.arange(5.0)
s = pl.Series("a", arr)
arr[0] = 42
print("Series(np) shares buffer:", s[0])
# Series in-place methods
s = pl.Series("a", [1, 2, 3])
b0 = s._get_buffer_info()
s.scatter(0, 10)
print("scatter: buffer same:", s._get_buffer_info() == b0, s.to_list())
s = pl.Series("a", [1.0, 2.0, 3.0])
b0 = s._get_buffer_info()
s.set(pl.Series([True, False, False]), 5.0)
print("set:", s._get_buffer_info() == b0)
s = pl.Series("a", [1, 2, 3])
b0 = s._get_buffer_info()
s.append(pl.Series("a", [4]))
print("append:", s._get_buffer_info() == b0, s.n_chunks())
s = pl.Series("a", [1, 2, 3])
b0 = s._get_buffer_info()
s.extend(pl.Series("a", [4]))
print("extend series:", s._get_buffer_info() == b0, s.n_chunks())
# scatter on a series with sole ownership: does it write in place?
s = pl.Series("a", np.arange(1000))
b0 = s._get_buffer_info()
s.scatter([0], [7])
print("scatter sole owner big:", s._get_buffer_info() == b0)
s = pl.Series("a", np.arange(1000))
other = s.clone()
b0 = s._get_buffer_info()
s.scatter([0], [7])
print("scatter with shared buffer:", s._get_buffer_info() == b0, other[0])
```

### e5_polars.py

```python
import polars as pl, numpy as np, pyarrow as pa


def sig(obj):
    t = pa.table(obj) if isinstance(obj, pl.DataFrame) else pa.chunked_array(obj)
    if isinstance(t, pa.Table):
        return [
            (
                c,
                str(t.schema.field(c).type),
                [
                    (b.address, b.size) if b is not None else None
                    for ch in t[c].chunks
                    for b in ch.buffers()
                ],
            )
            for c in t.column_names
        ]
    return [
        (
            str(t.type),
            [
                (b.address, b.size) if b is not None else None
                for ch in t.chunks
                for b in ch.buffers()
            ],
        )
    ]


df = pl.DataFrame({"a": [1, 2, 3], "b": [1.0, 2.0, 3.0], "s": ["x", "y", "z"]})
print(sig(df))
s0 = sig(df)
print("repeat equal:", sig(df) == s0)
df[0, "a"] = 9
print("df[0,'a']=9 -> sig changed:", sig(df) != s0)
s0 = sig(df)
df[1, "s"] = "Q"
print("df[1,'s']='Q' -> changed:", sig(df) != s0)
s0 = sig(df)
df.replace_column(0, pl.Series("a", [4, 5, 6]))
print("replace_column -> changed:", sig(df) != s0)
s0 = sig(df)
df.insert_column(1, pl.Series("z", [0, 0, 0]))
print("insert_column -> changed:", sig(df) != s0)
s0 = sig(df)
df.extend(pl.DataFrame({"a": [7], "z": [0], "b": [4.0], "s": ["q"]}))
print("extend -> changed:", sig(df) != s0)
s0 = sig(df)
df.vstack(pl.DataFrame({"a": [8], "z": [0], "b": [5.0], "s": ["r"]}), in_place=True)
print("vstack in_place -> changed:", sig(df) != s0)
s0 = sig(df)
df.drop_in_place("z")
print("drop_in_place -> changed:", sig(df) != s0)
s0 = sig(df)
df.columns = ["A", "b", "s"]
print("rename via columns= -> changed:", sig(df) != s0)
# numpy interplay
arr = np.arange(5.0)
df2 = pl.from_numpy(arr, schema=["a"])
arr[0] = 42
print("from_numpy then write arr -> polars sees:", df2["a"][0])
arr = np.arange(5.0)
s = pl.Series("a", arr)
arr[0] = 42
print("Series(np) then write arr -> polars sees:", s[0])
df = pl.DataFrame({"a": np.arange(5.0)})
v = df["a"].to_numpy()
print("to_numpy writeable:", v.flags.writeable)
try:
    v.setflags(write=True)
    v[0] = -1
    print(
        "setflags(write=True) ok; polars sees:",
        df["a"][0],
        "sig ptr:",
        sig(df)[0][2][1][0] == v.__array_interface__["data"][0],
    )
except Exception as e:
    print("setflags refused:", e)
# Series in-place
for name, fn in [
    ("scatter", lambda s: s.scatter([0], [7])),
    ("set", lambda s: s.set(pl.Series([True] + [False] * 999), 7)),
    ("append", lambda s: s.append(pl.Series("a", [4]))),
    ("extend", lambda s: s.extend(pl.Series("a", [4]))),
    ("rechunk(in_place=True)", lambda s: s.rechunk(in_place=True)),
]:
    s = pl.Series("a", np.arange(1000))
    s0 = sig(s)
    fn(s)
    print(f"Series.{name} -> changed:", sig(s) != s0)
s = pl.Series("a", np.arange(1000))
s0 = sig(s)
s[3] = 5
print("Series __setitem__ -> changed:", sig(s) != s0)
```

### e6_polars.py

```python
import polars as pl, numpy as np, pyarrow as pa


def addr(s):
    ca = pa.chunked_array(s)
    return [
        (b.address, b.size) if b is not None else None
        for ch in ca.chunks
        for b in ch.buffers()
    ]


s = pl.Series("a", np.arange(1000))
a0 = addr(s)
r = s.set(pl.Series([True] + [False] * 999), 7)
print("set: s[0]=", s[0], "returned is s:", r is s, "addr same:", addr(s) == a0)
s = pl.Series("a", np.arange(1000))
a0 = addr(s)
s.scatter([0], [7])
print("scatter sole owner: s[0]=", s[0], "addr same:", addr(s) == a0)
# scatter on numpy-backed (shared with numpy) series
arr = np.arange(1000)
s = pl.Series("a", arr)
a0 = addr(s)
s.scatter([1], [7])
print("scatter on np-backed: arr[1]=", arr[1], "addr same:", addr(s) == a0)
# is from_numpy pointer equal to arr pointer?
arr = np.arange(5.0)
s = pl.Series("a", arr)
print(
    "polars buffer == numpy buffer:",
    addr(s)[1][0] == arr.__array_interface__["data"][0],
)
# DataFrame from numpy 2d
arr = np.arange(10.0).reshape(5, 2)
df = pl.from_numpy(arr)
arr[0, 0] = -9
print("from_numpy 2d shares:", df[0, 0])
arr = np.asfortranarray(np.arange(10.0).reshape(5, 2))
df = pl.from_numpy(arr)
arr[0, 0] = -9
print("from_numpy 2d F-order shares:", df[0, 0])
# from pandas
import pandas as pd

pdf = pd.DataFrame({"a": np.arange(5.0)})
df = pl.from_pandas(pdf)
pdf.loc[0, "a"] = -3
print("from_pandas then pandas write seen by polars:", df["a"][0])
# from arrow
t = pa.table({"a": np.arange(5.0)})
df = pl.from_arrow(t)
print(
    "from_arrow zero-copy:",
    addr(df["a"])[1][0] == t["a"].chunks[0].buffers()[1].address,
)
```

### e7_aba.py

```python
import polars as pl, numpy as np, pyarrow as pa, gc


def addr(df):
    t = pa.table(df)
    return [
        (b.address, b.size) if b is not None else None
        for c in t.column_names
        for ch in t[c].chunks
        for b in ch.buffers()
    ]


df = pl.DataFrame({"a": np.arange(100000)})
learned = addr(df)
hits = 0
for i in range(20):
    df.replace_column(0, pl.Series("a", np.arange(100000) + i + 1))
    gc.collect()
    if addr(df) == learned:
        hits += 1
print(
    "polars replace_column: key equal to the learned one, data different, times:",
    hits,
    "of 20",
)
# pyarrow table rebuilt under the same name
t = pa.table({"a": np.arange(100000)})
learned = [b.address for b in t["a"].chunks[0].buffers() if b]
hits = 0
for i in range(20):
    t = pa.table({"a": np.arange(100000) + i + 1})
    gc.collect()
    if [b.address for b in t["a"].chunks[0].buffers() if b] == learned:
        hits += 1
print("pyarrow new table, same address as the learned one:", hits, "of 20")
a = np.arange(100000.0)
learned = a.__array_interface__["data"][0]
hits = 0
for i in range(20):
    a = np.arange(100000.0) + i
    if a.__array_interface__["data"][0] == learned:
        hits += 1
print("numpy new array same address:", hits, "of 20")
```

### e8_arrow.py

```python
import pyarrow as pa, numpy as np, pandas as pd

print("pyarrow", pa.__version__)
arr = np.arange(5.0)
a = pa.array(arr)
arr[0] = 42
print("pa.array(numpy) shares buffer (sees write):", a[0].as_py())
arr = np.arange(5.0)
t = pa.table({"a": arr})
arr[0] = 42
print("pa.table({'a':numpy}) shares:", t["a"][0].as_py())
pdf = pd.DataFrame({"a": np.arange(5.0)})
t = pa.Table.from_pandas(pdf)
pdf.loc[0, "a"] = 42
print("Table.from_pandas then pandas loc write seen by arrow:", t["a"][0].as_py())
t = pa.table({"a": np.arange(5.0)})
v = t["a"].chunks[0].to_numpy(zero_copy_only=True)
print("to_numpy zero copy writeable:", v.flags.writeable)
try:
    v.setflags(write=True)
    v[0] = -1
    print("setflags write ok; arrow sees:", t["a"][0].as_py())
except Exception as e:
    print("setflags refused:", e)
raw = bytearray(np.arange(5.0).tobytes())
buf = pa.py_buffer(raw)
a = pa.Array.from_buffers(pa.float64(), 5, [None, buf])
raw[0:8] = np.float64(77).tobytes()
print("py_buffer(bytearray) write seen:", a[0].as_py())
mv = memoryview(t["a"].chunks[0].buffers()[1])
print("memoryview of arrow buffer readonly:", mv.readonly)
print(
    "buffer is_mutable:",
    t["a"].chunks[0].buffers()[1].is_mutable,
    "| numpy-backed:",
    pa.array(np.arange(3.0)).buffers()[1].is_mutable,
)
```

### The trial's code

From the branch `trial-115` at `1aeb1bae`, deleted after part 1. The C++
lived in the session library and its test program, the bindings in
`engine/src/bindings/inputs.cpp` (`_trial_install`, `_trial_writes`,
`_trial_sources`).

#### engine/src/session/trial_writes.cpp

```cpp
/// @file
/// TRIAL ONLY (#115, part 1, branch trial-115, never merged): the write count.
#include "session/trial_writes.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/main/attached_database.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/client_context_state.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/connection_manager.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/database_manager.hpp"
#include "duckdb/main/extension_callback_manager.hpp"
#include "duckdb/planner/extension_callback.hpp"
#include "duckdb/transaction/meta_transaction.hpp"
#include "duckdb/transaction/transaction_context.hpp"
#include "duckdb/transaction/transaction.hpp"

#include <atomic>
#include <cstdint>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <string_view>

namespace sq::session::trial {

namespace {

constexpr const char *state_key = "sqlearn_trial_writes";

/// The trial's own id of a database instance, never reused in the process.
std::atomic<std::uint64_t> next_instance{1};

/// The counts of one database instance, shared by its connections' states.
struct Counts {
    std::mutex lock;
    std::map<std::uint64_t, std::uint64_t> writes; // by the database's oid
    std::uint64_t instance = next_instance++;
    std::atomic<std::uint64_t> commits{0};
};

/// The hook on one connection.
class WriteState : public duckdb::ClientContextState {
  public:
    explicit WriteState(std::shared_ptr<Counts> counts) : counts_(std::move(counts)) {}

    // A transaction that changed nothing is freed during the commit, before
    // TransactionCommit runs (DuckTransactionManager::RemoveTransaction), so
    // the per-database transactions are read while they live: at each
    // statement's end. The meta-transaction lives through the commit.
    void StatementEnd(duckdb::ClientContext &context,
                      duckdb::optional_ptr<duckdb::ErrorData> /*error*/) override {
        note(context);
    }

    void TransactionCommit(duckdb::MetaTransaction &transaction,
                           duckdb::ClientContext & /*context*/) override {
        ++counts_->commits;
        const std::scoped_lock guard(counts_->lock);
        if (auto modified = transaction.ModifiedDatabase()) {
            pending_.insert(modified->oid);
        }
        for (const auto oid : pending_) {
            ++counts_->writes[oid];
        }
        pending_.clear();
    }

    void TransactionRollback(duckdb::MetaTransaction & /*transaction*/,
                             duckdb::ClientContext & /*context*/) override {
        pending_.clear();
    }

    void TransactionRollback(duckdb::MetaTransaction & /*transaction*/,
                             duckdb::ClientContext & /*context*/,
                             duckdb::optional_ptr<duckdb::ErrorData> /*error*/) override {
        pending_.clear();
    }

  private:
    void note(duckdb::ClientContext &context) {
        if (!context.transaction.HasActiveTransaction()) {
            return;
        }
        auto &meta = duckdb::MetaTransaction::Get(context);
        for (auto &db : meta.OpenedTransactions()) {
            auto opened = meta.TryGetTransaction(db.get());
            if (opened && !opened->IsReadOnly()) {
                pending_.insert(db.get().oid);
            }
        }
    }

    std::shared_ptr<Counts> counts_;
    std::set<std::uint64_t> pending_; // oids
};

/// The callback that puts the hook on each new connection.
class WriteCallback : public duckdb::ExtensionCallback {
  public:
    std::shared_ptr<Counts> counts = std::make_shared<Counts>();

    void add(duckdb::ClientContext &context) const {
        if (!context.registered_state->Get<WriteState>(state_key)) {
            context.registered_state->Insert(state_key,
                                             duckdb::make_shared_ptr<WriteState>(counts));
        }
    }

    void OnConnectionOpened(duckdb::ClientContext &context) override { add(context); }
};

WriteCallback *find(duckdb::DatabaseInstance &db) {
    for (auto &callback : duckdb::ExtensionCallback::Iterate(db)) {
        if (auto *ours = dynamic_cast<WriteCallback *>(callback.get())) {
            return ours;
        }
    }
    return nullptr;
}

} // namespace

void install(duckdb::DatabaseInstance &db) {
    if (find(db) != nullptr) {
        return;
    }
    auto callback = duckdb::make_shared_ptr<WriteCallback>();
    duckdb::ExtensionCallback::Register(duckdb::DBConfig::GetConfig(db), callback);
    for (auto &context : db.GetConnectionManager().GetConnectionList()) {
        callback->add(*context);
    }
}

std::uint64_t writes(duckdb::ClientContext &context, std::string_view database) {
    auto *ours = find(*context.db);
    if (ours == nullptr) {
        return 0;
    }
    duckdb::optional_ptr<duckdb::AttachedDatabase> attached;
    context.RunFunctionInTransaction([&] {
        attached = duckdb::DatabaseManager::Get(context).GetDatabase(
            context, duckdb::Identifier(std::string(database)));
    });
    if (!attached) {
        return 0;
    }
    const std::scoped_lock guard(ours->counts->lock);
    const auto found = ours->counts->writes.find(attached->oid);
    return found == ours->counts->writes.end() ? 0 : found->second;
}

Identity identity(duckdb::ClientContext &context, std::string_view database) {
    auto *ours = find(*context.db);
    duckdb::optional_ptr<duckdb::AttachedDatabase> attached;
    context.RunFunctionInTransaction([&] {
        attached = duckdb::DatabaseManager::Get(context).GetDatabase(
            context, duckdb::Identifier(std::string(database)));
    });
    if (ours == nullptr || !attached) {
        return {};
    }
    return {ours->counts->instance, attached->oid, attached.get()};
}

std::uint64_t commits_seen(duckdb::DatabaseInstance &db) {
    auto *ours = find(db);
    return ours == nullptr ? 0 : ours->counts->commits.load();
}

} // namespace sq::session::trial
```

#### engine/src/session/trial_sources.cpp

```cpp
/// @file
/// TRIAL ONLY (#115, part 1, branch trial-115, never merged): a plan's sources.
#include "session/trial_sources.hpp"

#include "duckdb/catalog/catalog.hpp"
#include "duckdb/catalog/catalog_entry/schema_catalog_entry.hpp"
#include "duckdb/catalog/catalog_entry/table_catalog_entry.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/logical_operator_type.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/planner/expression.hpp"
#include "duckdb/planner/expression/bound_aggregate_expression.hpp"
#include "duckdb/planner/expression/bound_constant_expression.hpp"
#include "duckdb/planner/expression/bound_function_expression.hpp"
#include "duckdb/planner/expression_iterator.hpp"
#include "duckdb/planner/logical_operator.hpp"
#include "duckdb/planner/operator/logical_get.hpp"
#include "duckdb/planner/planner.hpp"

#include <string>
#include <string_view>
#include <vector>

namespace sq::session::trial {

namespace {

void expressions(duckdb::LogicalOperator &op, std::vector<std::string> &out) {
    std::vector<duckdb::Expression *> stack;
    for (auto &e : op.expressions) {
        stack.push_back(e.get());
    }
    while (!stack.empty()) {
        auto *e = stack.back();
        stack.pop_back();
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wswitch-enum"
        switch (e->GetExpressionClass()) {
        case duckdb::ExpressionClass::BOUND_FUNCTION:
            out.push_back("fn:" + e->Cast<duckdb::BoundFunctionExpression>().Function().GetName().GetIdentifierName());
            break;
        case duckdb::ExpressionClass::BOUND_AGGREGATE:
            out.push_back("fn:" + e->Cast<duckdb::BoundAggregateExpression>().Function().GetName().GetIdentifierName());
            break;
        case duckdb::ExpressionClass::BOUND_CONSTANT:
            out.push_back("const:" + e->Cast<duckdb::BoundConstantExpression>().GetValue().ToString());
            break;
        default: // NOLINT
            break;
        }
#pragma clang diagnostic pop
        duckdb::ExpressionIterator::EnumerateChildren(
            *e, [&](duckdb::Expression &child) { stack.push_back(&child); });
    }
}

std::string leaf(duckdb::LogicalOperator &op) {
    if (op.type == duckdb::LogicalOperatorType::LOGICAL_GET) {
        auto &get = op.Cast<duckdb::LogicalGet>();
        if (auto table = get.GetTable()) {
            return "table:" + table->ParentCatalog().GetName().GetIdentifierName() + "." +
                   table->schema.name.GetIdentifierName() + "." + table->name.GetIdentifierName();
        }
        std::string what = "other:get:" + get.function.GetName().GetIdentifierName();
        for (auto &p : get.parameters) {
            what += " " + p.ToString();
        }
        return what;
    }
    return "other:" + duckdb::LogicalOperatorToString(op.type);
}

} // namespace

std::vector<std::string> sources(duckdb::ClientContext &context, std::string_view sql,
                                 bool optimized) {
    const std::string text(sql);
    duckdb::unique_ptr<duckdb::LogicalOperator> plan;
    std::vector<std::string> out;
    if (optimized) {
        plan = context.ExtractPlan(text);
    } else {
        duckdb::Parser parser(context);
        parser.ParseQuery(text);
        context.RunFunctionInTransaction([&] {
            duckdb::Planner planner(context);
            planner.CreatePlan(std::move(parser.statements[0]));
            plan = std::move(planner.plan);
            for (auto &[name, identity] : planner.properties.read_databases) {
                out.push_back("readdb:" + name.GetIdentifierName() + " oid " +
                              std::to_string(identity.catalog_oid) + " version " +
                              (identity.catalog_version.IsValid()
                                   ? std::to_string(identity.catalog_version.GetIndex())
                                   : std::string("none")));
            }
        });
    }
    std::vector<duckdb::LogicalOperator *> stack{plan.get()};
    while (!stack.empty()) {
        auto *op = stack.back();
        stack.pop_back();
        expressions(*op, out);
        if (op->children.empty()) {
            out.push_back(leaf(*op));
        }
        for (auto &child : op->children) {
            stack.push_back(child.get());
        }
    }
    return out;
}

} // namespace sq::session::trial
```

#### engine/tests/session/test_trial_writes.cpp

```cpp
/// @file
/// TRIAL ONLY (#115, part 1, branch trial-115, never merged): does DuckDB's
/// commit hook see the writes? Each case prints its evidence.
#include "session/trial_writes.hpp"

#include "duckdb.h"
#include "duckdb/main/appender.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/transaction/transaction_context.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
#include <set>
#include <vector>
#include <iostream>
#include <string>

namespace {

namespace trial = sq::session::trial;

std::uint64_t count(duckdb::Connection &con, const std::string &db = "memory") {
    return trial::writes(*con.context, db);
}

void run(duckdb::Connection &con, const std::string &sql) {
    auto result = con.Query(sql);
    INFO(sql);
    REQUIRE_FALSE(result->HasError());
}

} // namespace

TEST_CASE("trial: the hook counts committed writes and not reads", "[trial]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    trial::install(*db.instance);
    trial::install(*db.instance); // a second install adds nothing
    const auto start = count(con);
    run(con, "CREATE TABLE t (a INTEGER)");
    run(con, "INSERT INTO t VALUES (1)");
    const auto after_writes = count(con);
    run(con, "SELECT * FROM t");
    const auto after_select = count(con);
    std::cout << "[trial-1] start=" << start << " after CREATE+INSERT=" << after_writes
              << " after SELECT=" << after_select
              << " commits seen=" << trial::commits_seen(*db.instance) << '\n';
    for (const char *sql : {"SELECT * FROM t", "SELECT 1", "SELECT * FROM t", "SELECT count(*) FROM t"}) {
        const auto before = count(con);
        const auto seen = trial::commits_seen(*db.instance);
        run(con, sql);
        std::cout << "[trial-1] " << sql << ": count " << before << " -> " << count(con)
                  << ", commits " << seen << " -> " << trial::commits_seen(*db.instance) << '\n';
    }
    CHECK(after_writes == start + 2);
    CHECK(after_select == after_writes);
}

TEST_CASE("trial: temporary tables and rollbacks", "[trial]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    trial::install(*db.instance);
    run(con, "CREATE TABLE t (a INTEGER)");
    const auto memory0 = count(con);
    const auto temp0 = count(con, "temp");
    run(con, "CREATE TEMP TABLE x (a INTEGER)");
    run(con, "INSERT INTO x VALUES (1)");
    const auto memory1 = count(con);
    const auto temp1 = count(con, "temp");
    run(con, "SELECT * FROM x");
    const auto temp2 = count(con, "temp");
    run(con, "BEGIN");
    run(con, "INSERT INTO t VALUES (1)");
    run(con, "INSERT INTO x VALUES (2)");
    run(con, "ROLLBACK");
    const auto memory3 = count(con);
    const auto temp3 = count(con, "temp");
    std::cout << "[trial-1b] memory " << memory0 << " -> " << memory1 << " (temp writes) -> "
              << memory3 << " (rolled back); temp " << temp0 << " -> " << temp1
              << " (CREATE TEMP + INSERT) -> " << temp2 << " (SELECT) -> " << temp3
              << " (rolled back)\n";
    CHECK(temp1 == temp0 + 2);
    CHECK(temp2 == temp1);
    CHECK(temp3 == temp2);
    CHECK(memory3 == memory1);
}

// ---- Task 2: every way to write is seen, and only writes ----------------

namespace {

struct Row {
    const char *what;
    bool moves; // expected: the memory database's count goes up
    std::function<void(duckdb::DuckDB &, duckdb::Connection &)> act;
};

void sql(duckdb::Connection &con, const char *text) { run(con, text); }

} // namespace

TEST_CASE("trial: every way to write moves the count, and nothing else does", "[trial]") {
    const auto csv = std::filesystem::temp_directory_path() / "sqlearn_trial_115.csv";
    {
        std::ofstream out(csv);
        out << "a\n7\n8\n";
    }
    const std::string copy_from = "COPY t FROM '" + csv.string() + "' (HEADER)";
    const std::vector<Row> rows = {
        {"INSERT", true, [](auto &, auto &c) { sql(c, "INSERT INTO t VALUES (2)"); }},
        {"UPDATE", true, [](auto &, auto &c) { sql(c, "UPDATE t SET a = 5"); }},
        {"UPDATE of no row", true, [](auto &, auto &c) { sql(c, "UPDATE t SET a = 5 WHERE false"); }},
        {"DELETE", true, [](auto &, auto &c) { sql(c, "DELETE FROM t"); }},
        {"TRUNCATE", true, [](auto &, auto &c) { sql(c, "TRUNCATE t"); }},
        {"ALTER TABLE RENAME", true, [](auto &, auto &c) { sql(c, "ALTER TABLE t RENAME TO u"); }},
        {"DROP then CREATE same name", true,
         [](auto &, auto &c) {
             sql(c, "DROP TABLE t");
             sql(c, "CREATE TABLE t (a INTEGER)");
         }},
        {"CREATE OR REPLACE VIEW", true,
         [](auto &, auto &c) { sql(c, "CREATE OR REPLACE VIEW v AS SELECT 2 AS a"); }},
        {"COPY FROM", true, [&](auto &, auto &c) { sql(c, copy_from.c_str()); }},
        {"MERGE", true,
         [](auto &, auto &c) {
             sql(c, "MERGE INTO t USING (SELECT 1 AS a) s ON t.a = s.a "
                    "WHEN MATCHED THEN UPDATE SET a = 9 WHEN NOT MATCHED THEN INSERT VALUES (s.a)");
         }},
        {"C++ Appender", true,
         [](auto &, auto &c) {
             duckdb::Appender appender(c, "t");
             appender.AppendRow(3);
             appender.Close();
         }},
        {"C API duckdb_query", true,
         [](auto &, auto &c) {
             auto *handle = reinterpret_cast<duckdb_connection>(&c);
             duckdb_result result;
             REQUIRE(duckdb_query(handle, "INSERT INTO t VALUES (4)", &result) == DuckDBSuccess);
             duckdb_destroy_result(&result);
         }},
        {"C API appender", true,
         [](auto &, auto &c) {
             auto *handle = reinterpret_cast<duckdb_connection>(&c);
             duckdb_appender appender = nullptr;
             REQUIRE(duckdb_appender_create(handle, nullptr, "t", &appender) == DuckDBSuccess);
             REQUIRE(duckdb_appender_begin_row(appender) == DuckDBSuccess);
             REQUIRE(duckdb_append_int32(appender, 6) == DuckDBSuccess);
             REQUIRE(duckdb_appender_end_row(appender) == DuckDBSuccess);
             REQUIRE(duckdb_appender_destroy(&appender) == DuckDBSuccess);
         }},
        {"BEGIN ... COMMIT", true,
         [](auto &, auto &c) {
             sql(c, "BEGIN");
             sql(c, "INSERT INTO t VALUES (2)");
             sql(c, "INSERT INTO t VALUES (3)");
             sql(c, "COMMIT");
         }},
        {"second Connection", true,
         [](auto &db, auto &) {
             duckdb::Connection other(db);
             sql(other, "INSERT INTO t VALUES (2)");
         }},
        {"CHECKPOINT (changes no data)", false, [](auto &, auto &c) { sql(c, "CHECKPOINT"); }},
        {"SELECT", false, [](auto &, auto &c) { sql(c, "SELECT * FROM t"); }},
        {"BEGIN, INSERT, ROLLBACK", false,
         [](auto &, auto &c) {
             sql(c, "BEGIN");
             sql(c, "INSERT INTO t VALUES (2)");
             sql(c, "ROLLBACK");
         }},
        {"SET", false, [](auto &, auto &c) { sql(c, "SET threads = 2"); }},
        {"SET VARIABLE", false, [](auto &, auto &c) { sql(c, "SET VARIABLE k = 1"); }},
        {"failed INSERT (constraint)", false,
         [](auto &, auto &c) {
             sql(c, "CREATE TEMP TABLE dummy (a INTEGER)"); // temp only
             auto result = c.Query("INSERT INTO t VALUES ('not a number')");
             REQUIRE(result->HasError());
         }},
    };
    for (const auto &row : rows) {
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        trial::install(*db.instance);
        run(con, "CREATE TABLE t (a INTEGER)");
        run(con, "INSERT INTO t VALUES (1)");
        const auto before = count(con);
        row.act(db, con);
        const auto after = count(con);
        std::cout << "[trial-2] " << row.what << ": memory " << before << " -> " << after
                  << (row.moves == (after > before) ? "  ok" : "  UNEXPECTED") << '\n';
        INFO(row.what);
        CHECK(row.moves == (after > before));
    }
    std::filesystem::remove(csv);
}

TEST_CASE("trial: a connection opened after install, and a write not yet committed", "[trial]") {
    duckdb::DuckDB db(nullptr);
    trial::install(*db.instance);
    duckdb::Connection later(db); // opened after install
    run(later, "CREATE TABLE t (a INTEGER)");
    const auto before = count(later);
    run(later, "BEGIN");
    run(later, "INSERT INTO t VALUES (1)");
    duckdb::Connection reader(db);
    const auto during = count(reader);
    run(later, "COMMIT");
    const auto after = count(reader);
    std::cout << "[trial-2] opened after install, uncommitted: " << before << " -> " << during
              << " (open) -> " << after << " (committed)\n";
    CHECK(during == before);
    CHECK(after == before + 1);
}

TEST_CASE("trial: what CHECKPOINT and a temporary table do to the main count", "[trial]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    trial::install(*db.instance);
    run(con, "CREATE TABLE t (a INTEGER)");
    const auto m0 = count(con);
    run(con, "CREATE TEMP TABLE x (a INTEGER)");
    const auto m1 = count(con);
    run(con, "CHECKPOINT");
    const auto m2 = count(con);
    std::cout << "[trial-2] main count: " << m0 << " -> " << m1 << " (CREATE TEMP TABLE) -> " << m2
              << " (CHECKPOINT, in memory)\n";
}

// ---- Task 3: which database, and an identity never reused ---------------

namespace {

std::string scratch(const std::string &name) {
    const auto path = std::filesystem::temp_directory_path() / ("sqlearn_trial_115_" + name);
    std::filesystem::remove(path);
    std::filesystem::remove(path.string() + ".wal");
    return path.string();
}

} // namespace

TEST_CASE("trial: a write moves its own database's count alone", "[trial]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    duckdb::Connection other(db);
    trial::install(*db.instance);
    const auto a = scratch("a.duckdb");
    const auto b = scratch("b.duckdb");
    run(con, "ATTACH '" + a + "' AS a");
    run(con, "ATTACH '" + b + "' AS b");
    run(con, "CREATE TABLE a.t (x INTEGER)");
    run(con, "CREATE TABLE b.t (x INTEGER)");
    run(con, "CREATE TABLE memory.t (x INTEGER)");
    auto all = [&] {
        return std::to_string(count(con, "a")) + "/" + std::to_string(count(con, "b")) + "/" +
               std::to_string(count(con, "memory")) + "/temp " + std::to_string(count(con, "temp")) +
               "/other's temp " + std::to_string(count(other, "temp"));
    };
    std::cout << "[trial-3] a/b/memory/temp: start " << all() << '\n';
    run(con, "INSERT INTO a.t VALUES (1)");
    std::cout << "[trial-3] after INSERT INTO a.t: " << all() << '\n';
    run(con, "INSERT INTO b.t VALUES (1)");
    std::cout << "[trial-3] after INSERT INTO b.t: " << all() << '\n';
    run(con, "INSERT INTO memory.t VALUES (1)");
    std::cout << "[trial-3] after INSERT INTO memory.t: " << all() << '\n';
    run(con, "CREATE TEMP TABLE x (x INTEGER)");
    run(con, "INSERT INTO x VALUES (1)");
    std::cout << "[trial-3] after two temp writes on con: " << all() << '\n';
    const auto mine = trial::identity(*con.context, "temp");
    const auto theirs = trial::identity(*other.context, "temp");
    std::cout << "[trial-3] temp oid: con " << mine.oid << ", other " << theirs.oid << '\n';
    CHECK(count(con, "a") == 2);
    CHECK(count(con, "b") == 2);
    CHECK(count(con, "temp") == 2);
    CHECK(count(other, "temp") == 0);
    CHECK(mine.oid != theirs.oid);
    run(con, "DETACH a");
    run(con, "DETACH b");
}

TEST_CASE("trial: DETACH and ATTACH under one name, twenty rounds", "[trial]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    trial::install(*db.instance);
    std::set<std::uint64_t> oids;
    std::set<const void *> addresses;
    int address_reused = 0;
    for (int round = 0; round < 20; ++round) {
        const auto file = scratch("round" + std::to_string(round % 2) + ".duckdb");
        run(con, "ATTACH '" + file + "' AS d");
        run(con, "CREATE TABLE d.t (x INTEGER)");
        const auto id = trial::identity(*con.context, "d");
        const auto written = count(con, "d");
        if (!addresses.insert(id.address).second) {
            ++address_reused;
        }
        oids.insert(id.oid);
        std::cout << "[trial-3] round " << round << ": instance " << id.instance << " oid "
                  << id.oid << " address " << id.address << " count " << written << '\n';
        CHECK(written == 1); // a new attachment starts from zero
        run(con, "DETACH d");
    }
    std::cout << "[trial-3] 20 rounds: " << oids.size() << " distinct oids, "
              << addresses.size() << " distinct addresses (" << address_reused
              << " reuses)\n";
    CHECK(oids.size() == 20);
}

TEST_CASE("trial: two instances in one process, and an instance's address", "[trial]") {
    std::set<std::uint64_t> instances;
    std::set<const void *> addresses;
    std::set<std::uint64_t> memory_oids;
    for (int i = 0; i < 5; ++i) {
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        trial::install(*db.instance);
        const auto id = trial::identity(*con.context, "memory");
        instances.insert(id.instance);
        addresses.insert(db.instance.get());
        memory_oids.insert(id.oid);
        std::cout << "[trial-3] instance " << id.instance << " at " << db.instance.get()
                  << ": memory's oid " << id.oid << '\n';
    }
    std::cout << "[trial-3] 5 instances: " << instances.size() << " trial ids, "
              << addresses.size() << " addresses, " << memory_oids.size()
              << " distinct memory oids\n";
    CHECK(instances.size() == 5);
}

// ---- Task 4 Step 2: the open transaction ----------------------------------

namespace {

std::int64_t sum(duckdb::Connection &con) {
    auto result = con.Query("SELECT sum(a)::BIGINT FROM t");
    REQUIRE_FALSE(result->HasError());
    auto chunk = result->Fetch();
    REQUIRE(chunk);
    return chunk->GetValue(0, 0).GetValue<std::int64_t>();
}

} // namespace

TEST_CASE("trial: a snapshot older than the count gives the stale answer", "[trial]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection a(db);
    duckdb::Connection b(db);
    trial::install(*db.instance);
    run(a, "CREATE TABLE t (a INTEGER)");
    run(a, "INSERT INTO t VALUES (1)");
    const bool auto_outside = a.context->transaction.IsAutoCommit();
    run(a, "BEGIN");
    const auto a_sees_before = sum(a); // A's snapshot starts here
    const bool auto_inside = a.context->transaction.IsAutoCommit();
    run(b, "INSERT INTO t VALUES (100)");
    const auto count_now = count(b);
    // A sign read through A now (the count) is new; the data A reads is old.
    const auto a_count = count(a);
    const auto a_sees_after = sum(a);
    const auto b_sees = sum(b);
    std::cout << "[trial-4] IsAutoCommit outside " << auto_outside << ", inside BEGIN "
              << auto_inside << "; count through A " << a_count << " (B's " << count_now
              << "); A sums " << a_sees_before << " -> " << a_sees_after << ", B sums " << b_sees
              << '\n';
    // Remembering A's hash under the new count would be stale once A ends.
    run(a, "INSERT INTO t VALUES (5)"); // its own uncommitted write
    const auto a_own = sum(a);
    const auto a_count_own = count(a);
    std::cout << "[trial-4] A's own uncommitted write: A sums " << a_own << ", count "
              << a_count_own << ", IsAutoCommit " << a.context->transaction.IsAutoCommit() << '\n';
    run(a, "COMMIT");
    std::cout << "[trial-4] after COMMIT: count " << count(a) << ", sum " << sum(a)
              << ", IsAutoCommit " << a.context->transaction.IsAutoCommit() << '\n';
    CHECK(auto_outside);
    CHECK_FALSE(auto_inside);
    CHECK(a_count == count_now);
    CHECK(a_sees_after == a_sees_before); // the stale view, shown
    CHECK(b_sees != a_sees_after);
}
```

#### trial/writes.py

```python
"""TRIAL ONLY (#115, part 1, Task 2 Step 2): writes through duckdb-python."""

import threading

import _duckdb
import duckdb
import pandas as pd
from sqlearn import _native

engine = _native.load(_duckdb.__file__)


def fresh():
    con = duckdb.connect()
    engine._trial_install(con)
    con.execute("CREATE TABLE t (a INTEGER)")
    return con


def check(what, con, act, moves=True, db="memory"):
    before = engine._trial_writes(con, db)
    act(con)
    after = engine._trial_writes(con, db)
    ok = moves == (after > before)
    print(
        f"[trial-2py] {what}: {db} {before} -> {after}  {'ok' if ok else 'UNEXPECTED'}"
    )
    return ok


def default_connection(_con):
    # duckdb.sql runs on the module's default connection: its own database.
    duckdb.sql("CREATE OR REPLACE TABLE dflt (a INTEGER)")


def second_thread(con):
    def write():
        con.cursor().execute("INSERT INTO t VALUES (9)")

    th = threading.Thread(target=write)
    th.start()
    th.join()


def register_then_ctas(con):
    con.register("frame", pd.DataFrame({"a": [1, 2]}))
    con.execute("CREATE TABLE from_frame AS SELECT * FROM frame")


results = [
    check(
        "con.execute INSERT", fresh(), lambda c: c.execute("INSERT INTO t VALUES (1)")
    ),
    check(
        "con.cursor().execute",
        fresh(),
        lambda c: c.cursor().execute("INSERT INTO t VALUES (1)"),
    ),
    check(
        "executemany",
        fresh(),
        lambda c: c.executemany("INSERT INTO t VALUES (?)", [[1], [2], [3]]),
    ),
    check(
        "con.append(DataFrame)",
        fresh(),
        lambda c: c.append("t", pd.DataFrame({"a": [1]})),
    ),
    check("register then CREATE TABLE AS", fresh(), register_then_ctas),
    check("con.sql INSERT", fresh(), lambda c: c.sql("INSERT INTO t VALUES (1)")),
    check("a write from a second thread", fresh(), second_thread),
    check(
        "con.register alone",
        fresh(),
        lambda c: c.register("f", pd.DataFrame({"a": [1]})),
        False,
    ),
    check(
        "SELECT through con.sql",
        fresh(),
        lambda c: c.sql("SELECT * FROM t").fetchall(),
        False,
    ),
]

# The default connection: install on it, write through duckdb.sql.
default = duckdb.default_connection()
engine._trial_install(default)
results.append(
    check("duckdb.sql on the default connection", default, default_connection)
)

print("[trial-2py]", "all as expected" if all(results) else "SOME UNEXPECTED")
```

#### trial/databases.py

```python
"""TRIAL ONLY (#115, part 1, Task 3 Step 1): sqlearn's own copy of a stream."""

import _duckdb
import pyarrow as pa
from sqlearn import _native

engine = _native.load(_duckdb.__file__)

con = engine._connection()
engine._trial_install(con)
con.execute("CREATE TABLE t AS SELECT 1 AS a")


def counts():
    names = [
        r[0]
        for r in con.execute("SELECT database_name FROM duckdb_databases()").fetchall()
    ]
    return {n: engine._trial_writes(con, n) for n in names if n != "system"}


before = counts()
table = pa.table({"a": [1, 2, 3]})
source = engine.read(
    pa.RecordBatchReader.from_batches(table.schema, table.to_batches())
)
after_copy = counts()
del source
after_drop = counts()
print(f"[trial-3py] before {before}")
print(f"[trial-3py] after a stream's copy {after_copy}")
print(f"[trial-3py] after the source is dropped {after_drop}")
user = {k for k in before if k != "__sqlearn_feed"}
moved = [k for k in user if after_drop.get(k, 0) != before[k]]
print(f"[trial-3py] user databases moved: {moved or 'none'}")
```

#### trial/lock.py

```python
"""TRIAL ONLY (#115, part 1, Task 4 Step 1): DuckDB's lock on an attached file.

Run as: python -I trial/lock.py [folder]   (the folder holds the test file)
"""

import json
import os
import platform
import subprocess
import sys
import tempfile

import duckdb

folder = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
path = os.path.join(folder, "sqlearn_trial_lock.duckdb")
for p in (path, path + ".wal"):
    if os.path.exists(p):
        os.remove(p)

CHILD = """
import json, sys
sys.path[:0] = json.loads(sys.argv[3])
import duckdb
path, mode = sys.argv[1], sys.argv[2]
try:
    con = duckdb.connect(path, read_only=(mode == "read"))
    if mode == "write":
        con.execute("INSERT INTO t VALUES (99)")
    else:
        con.execute("SELECT count(*) FROM t").fetchall()
    print("allowed")
except Exception as e:
    print("refused:", type(e).__name__, str(e).splitlines()[0][:120])
"""


def other_process(mode):
    done = subprocess.run(
        [sys.executable, "-I", "-c", CHILD, path, mode, json.dumps(sys.path)],
        capture_output=True,
        text=True,
        check=False,
    )
    return (done.stdout or done.stderr).strip()


where = f"{platform.system()} {platform.machine()}, folder {folder}"
setup = duckdb.connect(path)
setup.execute("CREATE TABLE t (a INTEGER)")
setup.close()

con = duckdb.connect()
con.execute(f"ATTACH '{path}' AS f")
print(f"[trial-4] {where}")
print(
    f"[trial-4] attached read-write here; another process writing: {other_process('write')}"
)
print(
    f"[trial-4] attached read-write here; another process reading: {other_process('read')}"
)
con.execute("DETACH f")

con.execute(f"ATTACH '{path}' AS f (READ_ONLY)")
print(
    f"[trial-4] attached read-only here; another process writing: {other_process('write')}"
)
print(
    f"[trial-4] attached read-only here; another process reading: {other_process('read')}"
)
con.execute("DETACH f")

print(
    f"[trial-4] nothing attached here; another process writing: {other_process('write')}"
)
```

#### trial/sources.py

```python
"""TRIAL ONLY (#115, part 1, Task 5 and Task 3 Step 3): what a query reads.

Each case prints the bound plan's lines and the optimized plan's.
"""

import os
import tempfile

import _duckdb
import duckdb
import pandas as pd
from sqlearn import _native

engine = _native.load(_duckdb.__file__)
folder = tempfile.mkdtemp()


def show(con, label, sql):
    for optimized in (False, True):
        try:
            lines = engine._trial_sources(con, sql, optimized)
        except Exception as e:  # noqa: BLE001
            lines = [f"ERROR {type(e).__name__}: {str(e).splitlines()[0][:100]}"]
        tag = "optimized" if optimized else "bound"
        print(f"[trial-5] {label} ({tag}): {lines}")


con = duckdb.connect()
other_db = os.path.join(folder, "o.duckdb")
con.execute(f"ATTACH '{other_db}' AS o")
con.execute("CREATE TABLE t AS SELECT 1 AS a, 2 AS b")
con.execute("CREATE TABLE o.u AS SELECT 1 AS a")
con.execute("CREATE VIEW v AS SELECT * FROM t")
con.execute("CREATE VIEW o.w AS SELECT a FROM o.u")
con.execute("CREATE VIEW vv AS SELECT v.a FROM v JOIN o.w ON v.a = o.w.a")
parquet = os.path.join(folder, "p.parquet")
csv = os.path.join(folder, "c.csv")
con.execute(f"COPY t TO '{parquet}'")
con.execute(f"COPY t TO '{csv}'")
frame = pd.DataFrame({"a": [1, 2]})  # read by its Python name
con.execute("CREATE SEQUENCE s")
con.execute("SET VARIABLE k = 42")
con.execute("CREATE MACRO plus_one(x) AS x + 1")
con.execute("CREATE MACRO tm() AS TABLE SELECT * FROM t")
con.create_function("py_twice", lambda x: x * 2, [int], int)

print("[trial-5] --- Step 2: sources")
show(con, "a table", "SELECT * FROM t")
show(con, "a view", "SELECT * FROM v")
show(con, "a view over a view over two databases", "SELECT * FROM vv")
show(
    con,
    "table, Parquet and a frame",
    f"SELECT * FROM t JOIN '{parquet}' p USING (a) JOIN frame USING (a)",
)
show(con, "read_csv", f"SELECT * FROM read_csv('{csv}')")
show(con, "a CTE", "WITH c AS (SELECT * FROM t) SELECT * FROM c")
show(con, "a subquery", "SELECT * FROM (SELECT a FROM t WHERE a > 0)")
con.execute("CREATE TEMP TABLE t AS SELECT 9 AS a")
show(con, "a temporary table over a real one", "SELECT * FROM t")
con.execute("DROP TABLE temp.t")

print("[trial-5] --- Step 3: what binding hides")
show(con, "random()", "SELECT random() FROM t")
show(con, "now()", "SELECT now() FROM t")
show(con, "nextval('s')", "SELECT nextval('s') FROM t")
show(con, "getvariable('k')", "SELECT a + getvariable('k') FROM t")
show(con, "a scalar macro", "SELECT plus_one(a) FROM t")
show(con, "a table macro", "SELECT * FROM tm()")
show(con, "a Python function", "SELECT py_twice(a) FROM t")
show(con, "current_setting", "SELECT current_setting('TimeZone') FROM t")
con.execute("CREATE VIEW vk AS SELECT a + getvariable('k') AS x FROM t")
show(con, "a view holding getvariable", "SELECT * FROM vk")
con.execute("SET VARIABLE k = 7")
print(
    "[trial-5] the same view after SET VARIABLE k = 7 reads",
    con.execute("SELECT * FROM vk").fetchall(),
)
show(con, "a view holding getvariable, after the change", "SELECT * FROM vk")

print("[trial-5] --- Task 3 Step 3: USE and a one-part name")
con.execute("CREATE SCHEMA o.sch")
con.execute("CREATE TABLE o.sch.t AS SELECT 3 AS a")
show(con, "t before USE", "SELECT * FROM t")
con.execute("USE o.sch")
show(con, "t after USE o.sch", "SELECT * FROM t")
con.execute("CREATE TEMP TABLE t AS SELECT 9 AS a")
show(con, "t with a temporary t over it", "SELECT * FROM t")
con.execute("USE memory")

print("[trial-5] --- Step 4: relations")
rels = {
    "con.sql(...)": con.sql("SELECT a FROM main.t WHERE a > 0"),
    "con.table('t').filter(...)": con.table("main.t").filter("a > 0"),
    "a relation of a cursor": con.cursor().sql("SELECT * FROM main.t"),
}
for label, rel in rels.items():
    text = rel.sql_query()
    print(f"[trial-5] {label}: sql_query() = {text!r}")
    show(con, f"{label} through its text", text)

print("[trial-5] --- Step 5: duckdb_settings()")
first = con.execute(
    "SELECT name, value FROM duckdb_settings() ORDER BY name"
).fetchall()
second = con.execute(
    "SELECT name, value FROM duckdb_settings() ORDER BY name"
).fetchall()
moved = [a for a, b in zip(first, second) if a != b]
print(
    f"[trial-5] duckdb_settings(): {len(first)} rows; moved by themselves between two reads: {moved or 'none'}"
)

print("[trial-5] --- read_databases' catalog version: data or schema?")
c2 = duckdb.connect()
c2.execute("CREATE TABLE t AS SELECT 1 AS a")


def version():
    return [
        x
        for x in engine._trial_sources(c2, "SELECT * FROM t", False)
        if x.startswith("readdb:")
    ]


print("[trial-5] start:", version())
c2.execute("INSERT INTO t VALUES (2)")
print("[trial-5] after INSERT:", version())
c2.execute("UPDATE t SET a = 5")
print("[trial-5] after UPDATE:", version())
c2.execute("CREATE TABLE other (x INTEGER)")
print("[trial-5] after CREATE TABLE other:", version())
c2.execute("CREATE OR REPLACE VIEW vx AS SELECT 1")
print("[trial-5] after CREATE OR REPLACE VIEW:", version())
```

#### trial/dataset.py

```python
"""TRIAL ONLY (#115, part 1, Task 7 Step 1): an Arrow dataset's description."""

import os
import tempfile

import duckdb
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

print(f"[trial-7] pyarrow {pa.__version__}, duckdb {duckdb.__version__}")
root = tempfile.mkdtemp()
for year in (2024, 2025):
    folder = os.path.join(root, f"year={year}")
    os.makedirs(folder)
    for part in range(2):
        pq.write_table(
            pa.table({"a": [year * 10 + part, part]}),
            os.path.join(folder, f"p{part}.parquet"),
        )

files = ds.dataset(root, format="parquet", partitioning="hive")
print(f"[trial-7] type {type(files).__name__}")
print(f"[trial-7] .files {[os.path.relpath(f, root) for f in files.files]}")
print(f"[trial-7] .schema {files.schema}".replace("\n", "; "))
print(
    f"[trial-7] .partitioning {files.partitioning!r}; schema {files.partitioning.schema}".replace(
        "\n", "; "
    )
)
print(
    f"[trial-7] .format {files.format!r}; .filesystem {type(files.filesystem).__name__}"
)
print(
    f"[trial-7] .partition_expression of each fragment {[str(f.partition_expression) for f in files.get_fragments()]}"
)

filtered = files.filter(ds.field("year") == 2025)
print(
    f"[trial-7] filtered: type {type(filtered).__name__}, .files {[os.path.relpath(f, root) for f in filtered.files]}"
)
filters = [
    a for a in dir(filtered) if "filter" in a.lower() or "expression" in a.lower()
]
print(f"[trial-7] filtered's attributes about filters: {filters}")
print(
    f"[trial-7] filtered._scan_options: {getattr(filtered, '_scan_options', 'absent')}"
)

con = duckdb.connect()
whole = con.sql("SELECT count(*), sum(a) FROM files").fetchall()[0]
only = con.sql("SELECT count(*), sum(a) FROM filtered").fetchall()[0]
print(f"[trial-7] DuckDB reads the dataset: {whole}; the filtered one: {only}")
direct = con.sql(
    f"SELECT count(*), sum(a) FROM read_parquet('{root}/*/*.parquet')"
).fetchall()[0]
print(f"[trial-7] DuckDB reading the same files itself: {direct}")

memory = ds.dataset(pa.table({"a": [1, 2]}))
print(
    f"[trial-7] over a table in memory: type {type(memory).__name__}, has .files: {hasattr(memory, 'files')}"
)
```

#### trial/parquet_meta.py

```python
"""TRIAL ONLY (#115, part 1, Task 7 Step 3): Parquet's metadata, no data page read.

The bytes read come from DuckDB's file-system log, not timed.
"""

import os
import tempfile

import duckdb

path = os.path.join(tempfile.mkdtemp(), "large.parquet")
con = duckdb.connect()
con.execute(
    f"COPY (SELECT i AS a, i * 2.5 AS b, 'text ' || i AS c FROM range(20000000) t(i)) "
    f"TO '{path}' (ROW_GROUP_SIZE 1000000)"
)
size = os.path.getsize(path)
print(f"[trial-7] file {size} bytes")


def logged(sql):
    c = duckdb.connect()
    c.execute("CALL enable_logging('FileSystem')")
    rows = c.execute(sql).fetchall()
    log = c.execute(
        "SELECT message FROM duckdb_logs WHERE type = 'FileSystem'"
    ).fetchall()
    c.execute("CALL disable_logging()")
    return rows, [m[0] for m in log]


for label, sql in (
    (
        "parquet_file_metadata",
        f"SELECT num_rows, num_row_groups FROM parquet_file_metadata('{path}')",
    ),
    (
        "parquet_metadata (statistics)",
        f"SELECT column_id, count(*), min(stats_min), max(stats_max), sum(stats_null_count) "
        f"FROM parquet_metadata('{path}') GROUP BY column_id ORDER BY column_id",
    ),
    ("a full read (for comparison)", f"SELECT sum(a), count(c) FROM '{path}'"),
):
    rows, log = logged(sql)
    reads = [m for m in log if '"op":"READ"' in m.replace(" ", "")]
    total = 0
    for m in reads:
        if '"bytes":"' in m:
            total += int(m.split('"bytes":"')[1].split('"')[0])
    print(f"[trial-7] {label}: {rows}")
    print(
        f"[trial-7]   {len(reads)} reads logged, {total} bytes ({100 * total / size:.3f}% of the file)"
    )
    if reads:
        print(f"[trial-7]   first log line: {reads[0][:160]}")
```

#### trial/facts.py

```python
"""TRIAL ONLY (#115, part 1, Task 7 Step 2): a file's facts on each place.

The standard library alone (ctypes on Windows), so it runs anywhere:
    python trial/facts.py [folder]
"""

import ctypes
import os
import platform
import sys
import tempfile
import time

folder = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
path = os.path.join(folder, "sqlearn_trial_facts.bin")
WINDOWS = sys.platform == "win32"


def change_time(p):
    """Windows' ChangeTime from FILE_BASIC_INFO (100 ns ticks); st_ctime_ns elsewhere."""
    if not WINDOWS:
        return os.stat(p).st_ctime_ns
    from ctypes import wintypes

    class BasicInfo(ctypes.Structure):
        _fields_ = [
            ("CreationTime", ctypes.c_int64),
            ("LastAccessTime", ctypes.c_int64),
            ("LastWriteTime", ctypes.c_int64),
            ("ChangeTime", ctypes.c_int64),
            ("FileAttributes", wintypes.DWORD),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    handle = k32.CreateFileW(
        p, 0x80, 7, None, 3, 0x02000000, None
    )  # FILE_READ_ATTRIBUTES
    info = BasicInfo()
    ok = k32.GetFileInformationByHandleEx(
        handle, 0, ctypes.byref(info), ctypes.sizeof(info)
    )
    k32.CloseHandle(handle)
    if not ok:
        raise OSError(ctypes.get_last_error())
    return info.ChangeTime  # 100 ns ticks since 1601


def facts(p):
    st = os.stat(p)
    return {
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "ctime": change_time(p),
        "birth_ns": getattr(st, "st_birthtime_ns", None)
        or (int(st.st_birthtime * 1e9) if hasattr(st, "st_birthtime") else None),
        "ino": st.st_ino,
        "dev": st.st_dev,
    }


def write(p, data):
    with open(p, "wb") as f:
        f.write(data)


print(
    f"[trial-7f] {platform.system()} {platform.release()} {platform.machine()}, Python {platform.python_version()}, folder {folder}"
)
write(path, b"a" * 4096)
print(f"[trial-7f] one file: {facts(path)}")

# 1. Rewrites of the same size in a tight loop: the smallest step of the modification time.
mtimes, ctimes = [], []
for i in range(2000):
    write(path, bytes([i % 256]) * 4096)
    st = os.stat(path)
    mtimes.append(st.st_mtime_ns)
    ctimes.append(change_time(path))
steps = sorted({b - a for a, b in zip(mtimes, mtimes[1:]) if b != a})
same = sum(1 for a, b in zip(mtimes, mtimes[1:]) if a == b)
csteps = sorted({b - a for a, b in zip(ctimes, ctimes[1:]) if b != a})
csame = sum(1 for a, b in zip(ctimes, ctimes[1:]) if a == b)
print(
    f"[trial-7f] 2000 rewrites of one size: mtime unchanged between {same} consecutive pairs; smallest step {steps[0] if steps else None} ns; distinct mtimes {len(set(mtimes))}"
)
print(
    f"[trial-7f]   change time unchanged between {csame} pairs; smallest step {csteps[0] if csteps else None} (ns, or 100 ns ticks on Windows)"
)
print(
    f"[trial-7f]   mtime resolution seen: last digits of 5 mtimes {[m % 1_000_000_000 for m in mtimes[:5]]}"
)

# 2. The modification time set back (touch -d, cp -p): does the change time move?
before = facts(path)
time.sleep(0.05)
old = 946684800  # 2000-01-01
os.utime(path, (old, old))
after = facts(path)
print(
    f"[trial-7f] mtime set back: mtime {before['mtime_ns']} -> {after['mtime_ns']}; change time {before['ctime']} -> {after['ctime']} ({'moved' if after['ctime'] != before['ctime'] else 'DID NOT MOVE'})"
)

# 2b. Contents changed, then the mtime put back to what it was: what is left to see it?
write(path, b"z" * 4096)
saved = os.stat(path)
c0 = change_time(path)
time.sleep(0.05)
write(path, b"y" * 4096)
os.utime(path, ns=(saved.st_atime_ns, saved.st_mtime_ns))
print(
    f"[trial-7f] rewritten, mtime put back: size same {os.path.getsize(path) == saved.st_size}, mtime same {os.stat(path).st_mtime_ns == saved.st_mtime_ns}, change time {'moved' if change_time(path) != c0 else 'DID NOT MOVE'}"
)

# 3. Replaced by rename: does the identity number change?
before = facts(path)
tmp = path + ".tmp"
write(tmp, b"r" * 4096)
os.replace(tmp, path)
after = facts(path)
print(
    f"[trial-7f] replaced by rename: ino {before['ino']} -> {after['ino']} ({'changed' if after['ino'] != before['ino'] else 'SAME'}); size same {after['size'] == before['size']}"
)

# 4. Deleted and made anew: the creation time, and is the identity number reused?
before = facts(path)
os.remove(path)
time.sleep(0.05)
write(path, b"n" * 4096)
after = facts(path)
print(
    f"[trial-7f] deleted and made anew: birth {before['birth_ns']} -> {after['birth_ns']}; ino {before['ino']} -> {after['ino']} ({'REUSED' if after['ino'] == before['ino'] else 'new'})"
)

reused = 0
seen = set()
for i in range(200):
    write(path, b"x")
    ino = os.stat(path).st_ino
    reused += ino in seen
    seen.add(ino)
    os.remove(path)
print(
    f"[trial-7f] 200 files made and deleted at one path: {len(seen)} distinct identity numbers, {reused} reuses"
)
```

#### The cases added after the review (run from a scratch folder)

```python
"""TRIAL ONLY (#115): the cases the review found untried."""

import os, tempfile
import _duckdb, duckdb
from sqlearn import _native

engine = _native.load(_duckdb.__file__)
folder = tempfile.mkdtemp()


def src(con, sql):
    return engine._trial_sources(con, sql, False)


con = duckdb.connect()
con.execute(f"ATTACH '{os.path.join(folder, 'o.duckdb')}' AS o")
con.execute(f"ATTACH '{os.path.join(folder, 'm.duckdb')}' AS m")
con.execute("CREATE TABLE t AS SELECT 1 AS a")
con.execute("CREATE VIEW o.w AS SELECT a FROM memory.t")
print("[trial-x] a view in o over a table in memory:", src(con, "SELECT * FROM o.w"))
con.execute("CREATE MACRO m.plus_one(x) AS x + 1")
print(
    "[trial-x] a macro in m over a table in memory:",
    src(con, "SELECT m.plus_one(a) FROM t"),
)
for f in ("current_schema()", "current_database()", "version()"):
    print(f"[trial-x] {f}:", src(con, f"SELECT {f}, a FROM t"))


def moves(label, sql, db="memory", setup=None):
    c = duckdb.connect()
    engine._trial_install(c)
    c.execute(f"ATTACH '{os.path.join(tempfile.mkdtemp(), 'f.duckdb')}' AS f")
    c.execute("CREATE TABLE t (a INTEGER, b INTEGER)")
    c.execute("CREATE TABLE f.t (a INTEGER)")
    c.execute("CREATE SEQUENCE s")
    c.execute("INSERT INTO f.t VALUES (1)")
    before = engine._trial_writes(c, db)
    c.execute(sql)
    after = engine._trial_writes(c, db)
    print(f"[trial-x] {label}: {db} {before} -> {after}")


moves("CREATE INDEX", "CREATE INDEX i ON t (a)")
moves("ALTER TABLE ADD COLUMN", "ALTER TABLE t ADD COLUMN c INTEGER")
moves("nextval in a SELECT", "SELECT nextval('s')")
moves("INSERT into an attached file", "INSERT INTO f.t VALUES (2)", "f")
moves("UPDATE of an attached file", "UPDATE f.t SET a = 3", "f")
moves("CHECKPOINT of an attached file with nothing new", "CHECKPOINT f", "f")
moves("SELECT from an attached file", "SELECT * FROM f.t", "f")
```
