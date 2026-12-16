---
type: question
tags: [change-detection, duckdb, pandas, polars, arrow, hashing, caching, metadata]
summary: "Research for issue #115 into when sqlearn can detect that an input's data changed from metadata alone instead of hashing everything, per input kind (DuckDB tables, pandas/numpy, Polars, Arrow, remote and local files, streams), with experiments and a proposed rule."
related: [engine/duckdb-python/src/include/duckdb_python/engine/connection.hpp, engine/src/session/keys.cpp]
mdindex: [type=1f5087, tags=54b034, summary=60c17c, related=61acea, qmd=23dfd3]
qmd: {metadata: {type: question, tags: [change-detection, duckdb, pandas, polars, arrow, hashing, caching, metadata], archived: false}}
---
# Knowing when an input's data changed, without hashing all of it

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

- That the `TransactionCommit` hook sees every commit in practice
  (duckdb-python's default connection, cursors, appenders, the C API), and a
  database identity that is never reused. C++ only; not run.
- A per-table refinement of the commit count (undo buffer walk, private).
- httpfs's exact HEAD handling and how it fills `version_tag`, from its source.
- Whether a cheap check can tell that a Polars or Arrow buffer is owned by
  Polars or Arrow and not borrowed from numpy or pandas (no such public API was
  found).
- Windows' change time, and each file system's real resolution.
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
