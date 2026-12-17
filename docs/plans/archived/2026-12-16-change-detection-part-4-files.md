---
type: task
tags: [change-detection, local-files, file-facts, cache-keys, parquet, implementation-plan, cross-platform]
summary: "Implementation plan (part 4 of change detection) for keying local files by all stable file-system facts, hashing 'too fresh' files, adding Parquet footer data, and keeping remote files and Arrow datasets hashed."
related: [docs/plans/archived/2026-12-16-change-detection.md, docs/specs/archived/change-detection.md, docs/questions/archived/change-detection-metadata.md, engine/src/session/session.hpp, engine/src/session/keys.cpp, engine/src/bindings/inputs.cpp, engine/tests/session/test_keys.cpp]
mdindex: [type=0ebb42, tags=39f5c1, summary=25cc16, related=a5243f, qmd=7f1b0e]
qmd: {metadata: {type: task, tags: [change-detection, local-files, file-facts, cache-keys, parquet, implementation-plan, cross-platform], archived: false}}
---
# Knowing that data changed, part 4: group B, local files

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local file or glob is keyed by every fact its file system keeps
that stays the same while the data does, and a file "too fresh" to trust its
facts carries a hash of its bytes, so no rewrite gives a stale key (the
spec's B1); remote files and Arrow datasets stay hashed.

**Architecture:** One function reads a file's facts on each place (POSIX
`stat` and `statx` on Linux, `stat` with `st_birthtimespec` on macOS,
`GetFileInformationByHandleEx` on Windows). The file key's entries grow
from (path, size, mtime) to every fact; a file whose modification or change
time lies within 10 seconds of the read gets its bytes' SHA-256 beside them,
and the memory of signs (part 3) drops the hash once the file is no longer
fresh. Parquet files add their footer's row count and statistics.
*Superseded 2026-12-17 (rulings P4-1, P4-7, P4-11, P4-12):* a file learned
fresh keeps its bytes' hash for as long as its facts stay the same (the memory
does not drop it), the bytes are hashed by streaming them through DuckDB's
own SHA-256, not `read_blob` and `sha256`, and the footer is kept as its row
count and digest.

**Tech Stack:** C++23, POSIX and Win32 file APIs, DuckDB's `read_blob`,
`sha256`, `parquet_file_metadata` and `parquet_metadata`, Catch2, pytest.

**Spec:**
[docs/specs/archived/change-detection.md](../../specs/archived/change-detection.md)
§4.3 (B1, the "too fresh" rule; B2 and B3 stay hashed); the trial's T12 and T13
in [the research](../../questions/archived/change-detection-metadata.md).

## Global Constraints

The [index plan](2026-12-16-change-detection.md)'s, all of them, and:

- The facts, per the spec's table: real path, size, modification time (ns),
  change time (Windows' `FILE_BASIC_INFO.ChangeTime`), birth time where the
  system has one (Linux through `statx`; none on NTFS for a file made anew,
  T13, so it is never the only fact relied on), identity number and device
  (Windows' file index and volume serial). Never the last-read time.
- The margin of the "too fresh" rule is 10 seconds on every place (the
  spec's default, far above every step the trial saw: 26 µs to 1.8 ms).
- The facts are read before the file's bytes and again after; when they
  differ, nothing is remembered.
- A remote file (`Named::remote_file`) and an Arrow dataset keep G2's
  content hash (Tomas, 2026-12-16: "hash all remote... simple and safe";
  "Keep them hashed").
- The stable key's form changes (more fields a match); saved files need not
  load across the change (ADR 0070), and `warn_changed_since_saved` reads
  the first three fields as today.

## Review Focus

1. A file rewritten at the same size within one clock tick (Windows: 1975 of
   2000 rewrites shared a time, T13): a new key, through the bytes' hash.
2. A file's modification time put back after a same-size rewrite: a new key
   (the change time moved on all five file systems, T13).
3. A file deleted and made anew on ext4, which hands back its inode: a new
   key, from its times.
4. A glob over 10,000 files: one `stat` each and no byte read when none is
   fresh, shown by `full_reads()` and a byte-read counter.
5. A file that vanishes between the glob and its `stat`: DuckDB's refusal,
   as today, never a crash.

---

### Task 1: A file's facts on each place

**Files:**

- Create: `engine/src/session/facts.hpp`, `engine/src/session/facts.cpp`, in
  a `cc_library` `//engine/src/session:facts` of its own (it needs
  `//engine/src/core:core_module` alone, no DuckDB), which `:session`
  depends on
- Create: `engine/tests/session/test_facts.cpp`, a `cc_test` of `:facts`
  alone, so it builds and runs on Windows too, where no DuckDB-linked test
  program is built

**Interfaces:**

- Produces, in `namespace sq::session`:
  - `struct FileFacts { std::string path; std::uint64_t size; std::int64_t
    mtime_ns; std::int64_t ctime_ns; std::optional<std::int64_t> birth_ns;
    std::uint64_t identity; std::uint64_t device; auto operator<=>(const
    FileFacts &) const = default; };` Windows times converted from 100 ns
    ticks since 1601 to ns since 1970.
  - `FileFacts file_facts(const std::filesystem::path &path);` throws
    `core::UserError` when the file cannot be read, naming it.

- [x] **Step 1:** Tests, each on a temporary file: `"a rewrite of the same
  size moves the change time even with the modification time put back"`,
  `"a replace by rename gives another identity"`, `"the facts of an
  unchanged file are equal"`, `"a missing file is a UserError naming it"`,
  `"a birth time is given on macOS and Linux"` (skipped where `statx`
  lacks it, with the file system named).
- [x] **Step 2:** Stub; `tools/bin/bazel test //engine/tests/session:all`;
  fail on assertions. Implement; pass. Then `just loop`, which runs it on
  the Linux machine and the Windows VM, before the commit `feat: read a
  file's facts on each place (#115)`.

### Task 2: The file key holds every fact

**Files:**

- Modify: `engine/src/session/session.hpp` (`FileStat` gains the facts),
  `engine/src/session/keys.cpp` (`file_key`),
  `engine/src/bindings/inputs.cpp` (`text_key`, the stable key)
- Test: `engine/tests/session/test_keys.cpp`, part 2's
  `tests/library/test_change_files.py`

**Interfaces:**

- `FileStat` becomes `{ FileFacts facts; std::optional<std::string> bytes;
  }`; the Python key `("file", ((path, size, mtime_ns, ctime_ns, birth_ns,
  identity, device, bytes), ...))`, `None` for a missing birth time or bytes.

- [x] **Step 1:** Remove the `xfail` mark from part 2's
      `test_a_file_rewritten_at_the_same_size_with_its_time_put_back_gets_a_new_key`;
      run `just test local python`; expected: it fails (today's key).
- [x] **Step 2:** Implement; run; expected: passes, with every other test of
  `test_inputs.py` (the file key's tests updated to the new form, each
  change named in the commit). Commit `feat: a file is keyed by every fact
  its file system keeps (#115)`.

### Task 3: The "too fresh" rule

**Files:**

- Modify: `engine/src/session/keys.cpp`, `engine/src/session/signs.cpp`
- Test: `engine/tests/session/test_keys.cpp`, `test_change_files.py`

**Interfaces:**

- Produces `std::uint64_t byte_reads() noexcept;` beside `full_reads()`,
  and `_byte_reads()` on the module.
- A match whose `mtime_ns` or `ctime_ns` lies within 10 s of the clock when
  it was read gets `bytes` = DuckDB's `sha256(content)` of
  `read_blob('<path>')`; its facts are read before and after, and differ →
  nothing remembered. The memory of signs files each match by its path:
  remembered fresh with equal facts → hash the bytes once more; equal bytes
  and no longer fresh → remember without `bytes`, so the next read hashes
  nothing.
- *Superseded 2026-12-17 (rulings P4-1 and P4-7):* the entry keeps `bytes`
  for as long as the facts stay the same, and the bytes are streamed through
  DuckDB's core SHA-256 wrapper, never `sha256(read_blob(...))`.

- [x] **Step 1:** Remove the second `xfail` of part 2 (the same tick) and
  add `"a fresh file is hashed until it is not fresh, then known by its
  facts"` (clock injected: `file_key` takes a `now` for tests), `"a file
  changed during its read is not remembered"`, Review Focus 4 (a glob of
  10,000 small files, no fresh one: `byte_reads()` unchanged).
- [x] **Step 2:** Run; expected: fail. Implement; pass. Commit `feat: a
  file too fresh to trust is known by its bytes (#115)`.

### Task 4: Parquet's footer

**Files:**

- Modify: `engine/src/session/keys.cpp`
- Test: `engine/tests/session/test_keys.cpp`

- [x] **Step 1:** Test `"a Parquet file's key holds its row count and
  statistics from the footer alone"`: the key's extra part equals
  `parquet_file_metadata`'s `num_rows` and `parquet_metadata`'s per-column
  `stats_min`, `stats_max`, `stats_null_count`, and DuckDB's file-system log
  (`enable_logging('FileSystem')`) shows one read of at most 262,144 bytes
  at the file's end (T12).
- [x] **Step 2:** Run; fail; implement (only for a path DuckDB reads as
  Parquet); pass. Commit `feat: a Parquet file's key holds its footer
  (#115)`.

### Task 5: The five places

- [x] **Step 1:** `just check local all`, `just test local engine python`,
  `just verify local`, `just loop`, the Linux machine running part 2's
  shared-folder test on the checkout's virtiofs share.
- [x] **Step 2:** A fresh reviewer against the Review Focus; fixes red then
  green. Tick this plan, the index plan, `HANDOFF.md`; commit. A push on
  Tomas's word.
- Done 2026-12-17: `just check local all`, `just verify local` and
  `just loop` passed on macOS, Linux arm64 and Windows arm64 at
  `88a86c4b`. Part 2's shared-folder test did not run: the Linux machine's
  `.venv` has no pytest and installing it is a download, waiting on Tomas.
  The final review's fix wave ran (rulings P4-11 to P4-13); one finding is
  parked for part 6 (the saved-key warning says "its bytes differ" when only
  the saved key held a bytes hash). Not pushed, not merged.
