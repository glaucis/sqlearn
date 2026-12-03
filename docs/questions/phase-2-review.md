---
type: question
tags: [native-engine, phase-2, gram, review, rulings]
summary: "Everything Phase 2's build decided or found that Tomas has not yet ruled on: the agent's rulings to confirm or overrule, known limits and costs, deferred minor findings, and the runs waiting on his word."
related: [docs/specs/native-engine-phase-2.md, docs/plans/2026-12-02-native-engine-phase-2.md, docs/adr/0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md]
---
# Phase 2: what to review

Written 2026-12-03, branch `phase-2-gram` (pushed). Tomas asked for every issue
the build met to be written down for his review. Each item says what was
decided or found, why, what it costs, and where it lives. Nothing here blocks
the remaining tasks except section 4.

How to answer: for each item in sections 1 and 2, "keep", "change to …", or a
question. Answered items move into the spec, an ADR or the docs, and this file
to `archived/` when it is empty.

## 1. Rulings the agent made (confirm or overrule)

1. **Moving windows are refused.** `OVER (ORDER BY … ROWS BETWEEN …)` stops
   with `Why:`/`Fix:`. DuckDB computes moving frames with a segment tree that
   holds a state per 16 rows (memory growing with the rows), or with a custom
   callback that would compute each frame itself (a new algorithm). `OVER ()`,
   `OVER (PARTITION BY …)` and `DISTINCT` windows work. Change: build the
   per-frame algorithm later. (`gram_function.cpp`, `gram_window`.)
2. **The state's memory design** (Task 2, three review rounds). Update lends
   each state its moments from the query's arena (counted against
   `memory_limit`, freed with the query, errors included); a merge target gets
   moments of its own from DuckDB's buffer allocator, freed by a destructor
   that cannot throw. The pure-arena design was unsafe for whole-partition
   windows (a thread's arena may die before the result is finished).
3. **DuckDB's own leak is accepted.** After an out-of-memory error while
   spilling, DuckDB's grouped aggregation can fail to destroy states and leak
   them (`aggregate_hashtable.cpp`, its own comment). Every DuckDB aggregate
   with a destructor shares it; fixing it means editing DuckDB.
4. **Results are LISTs, not fixed-size ARRAYs.** DuckDB allocates an ARRAY
   result for 2,048 rows at once: 655 MB at 200 columns, 275 GB at 4,096.
5. **The memory check at bind counts one thread** (spec §4.1). DuckDB knows at
   bind neither the rows nor how many threads will work, so counting every
   configured thread refused queries that would run (a 3-row table at 4,096
   columns on 16 threads). It now catches only calls that cannot fit at all;
   choosing threads and passes is the planner's (ADR 0087, #97). It leaves out
   the merged state (allocated after the blocks are freed) and the result
   (DuckDB does not count it), both measured.
6. **The BLAS libraries' own memory is accepted** (spec §4.3). OpenBLAS keeps a
   work buffer per calling thread for the process's life, outside
   `memory_limit`: about 2 MiB resident a thread at 500 columns, 9 MiB at
   4,096. Accelerate likely has its own, unmeasured. Avoiding it means patching
   the library.
7. **More than 512 threads is refused at bind**, on every platform. OpenBLAS
   crashes past 1,024 calling threads. The check reads the setting at bind, so
   a statement prepared before `SET threads` is raised, or several connections
   at once, are not counted.
8. **The xty bound is 0.6 ULPs** (it was 0.15). On the strongly correlated
   data the old kernel already measured 0.209; the new one 0.296, from its
   last addition moving. A C++ test with a mirror-image target guards it.
9. **Centring is (x − shift) − block mean** (Task 8c, beyond its plan).
   Centring on one number near 1e9 still left an 11 % error in a precision
   test. One more subtraction per value: at most 2 % of the arithmetic at 50
   columns, not measured.
10. **The memory test runs DuckDB on 2 threads.** At 8 threads under its
    48 MB limit, DuckDB's own Parquet reading runs out of memory, with or
    without `sqlearn_gram`. It checks DuckDB's accounting and that memory
    returns after each query, not the process's peak (which varied by 10 to
    17 MB run to run). Memory kept until the query ends and under about 8 MB
    goes unseen.
11. **The benchmark reports DuckDB's SQL and numpy as anomalies, not
    refusals**, past the validation's line, and refuses them only past a plain
    sum's worst case (n + 1 ULPs). Refusing at the line would stop every run.
12. **A task was added: the extension's SQL tests under the sanitizers.**
    They had never run there; the first run found a real use-after-scope
    (`fab0ac4`). It costs 1.5 GB and about 11 minutes cold, macOS only.
13. **The Linux SQL tests link an empty `atomic` stand-in.** DuckDB's test
    program asks for `libatomic` under Clang on Linux; nothing it builds needs
    it. If a DuckDB test ever does, the link fails naming the symbol, and the
    fix is libatomic in the lock. Test program only, never the wheel.
14. **OpenBLAS comes from a submodule built by its own CMake**, v0.3.34,
    static, no threads, `DYNAMIC_ARCH` on, its common code for `PRESCOTT`
    (x64) and `ARMV8` (arm64). conda-forge's package is shared only, threaded,
    and needs libgfortran.

## 2. Known limits and costs

1. **The widest call needs about 470 MB per working thread** at 4,096
   columns (the bind check's figure): DuckDB's arena rounds the 128 MiB state
   up to 256 MiB, and the working block, with the per-block sums' p × p
   matrix, adds about 200 MB.
2. **A `DISTINCT` window chunk at 200 columns holds about 655 MB**: counted,
   bounded by the chunk, but large.
3. **A merge into an empty state copies p² numbers.**
4. **A cold Linux build takes 6 to 7 minutes longer** (OpenBLAS), built in both
   the SQL-test and the module builds, its inner build not under the outer
   one's job limit.
5. **The sanitized SQL tests run on macOS only.** On Linux each run would also
   build a sanitized DuckDB.
6. **The OpenBLAS archive's contents are checked by hand only.** The licence
   check sees its headers' folder, not what is inside `libopenblas.a`.
7. **Every validation bound was measured with Accelerate.** Linux (OpenBLAS)
   has not been validated: section 4.
8. **The benchmark page quotes figures on the old error scale**; the first
   run replaces them.
9. **The validation runner takes about 20 s**, up from 5 (the correlated
   dataset, 400,000 rows in exact fractions).
10. **Past 4,096 columns** the call is refused; the ways past it are on #97
    (column bands, fewer threads, methods without XᵀX) with ADR 0087's
    planner, to be built with G7.

## 3. Deferred minor findings

From the per-task reviews; the whole-branch review at the end triages them.

- **Tests:** a 1e9 merge hand case and `add_block`/`merge` at 4,096 columns
  (`test_moments.cpp`); a refused merge checks the count, not the memory;
  untested `sqlearn_gram` with a prepared parameter or a typed-NULL constant;
  no memory-limit case or NULL-in-x case for `sqlearn_gram_target`; no replay
  of the moments fuzz corpus in the ordinary tests; the fuzzer's tame mode
  never reaches more than one full block; `columns_of` draws only round
  offsets; `wide` never goes through a merge between threads (needs more than
  122,880 rows); one plain bound per kind leaves large headroom where errors
  are tiny (uncorrelated off-diagonal 0.003 against 16).
- **Messages:** `guarded()` names `sqlearn_gram` for the target variant; the
  overflow `Fix:` suggests `sqlearn_gram` for the target; an internal error
  invalidates the whole database, and the comment should say only bugs reach
  it.
- **Code:** `ACCELERATE_NEW_LAPACK` set per file rather than on `sq_raw`; the
  merge adds the whole p × p, zero lower triangle included; a target-part
  index not tied to the result type's order; `list_aggregate(…,
  'sqlearn_gram')` uses an uncounted default arena; the bench queue's group
  parser misses `sq_add_group (` and matches commented-out calls; `_bench.due`
  may now raise in `_memory.py` and the queue, callers' handling unchecked.
- **Docs and names:** the sanitize preset's name says UBSan "on ours" though
  DuckDB is instrumented too; the exact constants in the SQL tests have no
  committed generator; `stores.md` gives no size for the 1.5 GB sanitize
  folder; "anomaly" here means by design, not reported upstream as
  `validation.md` says; long comment lines in `just/runner.just` and
  `sqlearn_gram.test`.

## 4. Waiting on Tomas's word

1. **The Linux validation run** (`just validate linux all`, one GitHub run per
   architecture, about 20 to 30 minutes each on the free runners).
2. **The benchmark** (`just bench local gram`): about 10 minutes, every core
   busy, about 6 GB of memory and up to 10 GB of temporary disk, best with the
   Claude app closed.
3. Then Task 9 (an ADR for the function's form, ADR 0058 archived, the docs)
   and the whole-branch review.

## 5. Ideas raised in discussion (not built)

Filed on the issues, to read with this list:

- **The Ozaki scheme**: float64 matrix multiply from low-precision slices, to
  run the Gram on Apple's GPU, which has no float64. Unmeasured; needs a
  ruling on ADR 0064 (bit for bit) if adopted. On
  [#84](https://github.com/glaucis/sqlearn/issues/84).
- **An exact kernel for integer columns** (128-bit whole numbers, every entry
  within 0.5 ULP) and **a double-double state** (the ~9 ULPs left on mean-1e9
  data, perhaps to about 1, for one more p × p per state). On
  [#97](https://github.com/glaucis/sqlearn/issues/97), beside the column bands,
  incremental PCA, TSQR and the planner (ADR 0087).
- **Fresh synthetic datasets in validation**: a sweep mode drawing new seeds
  beside the fixed-seed gate, each failing seed kept as a fixed case. On
  [#98](https://github.com/glaucis/sqlearn/issues/98).
