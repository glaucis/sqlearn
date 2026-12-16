---
type: question
tags: [phase-2, review, gram, duckdb, openblas, memory, benchmark, decisions]
summary: "Archived review list from Phase 2 (sqlearn_gram branch): rulings made by the agent, known limits, deferred findings and ideas, with Tomas's recorded answers confirming the rulings and approving the merge."
related: [docs/specs/archived/native-engine-phase-2.md, docs/plans/archived/2026-12-02-native-engine-phase-2.md, docs/adr/0087-sqlearn-chooses-how-by-itself-when-the-answer-is-the-same.md]
mdindex: [type=1f5087, tags=4fa06e, summary=3f2128, related=0582dd, qmd=a675b7]
qmd: {metadata: {type: question, tags: [phase-2, review, gram, duckdb, openblas, memory, benchmark, decisions], archived: true}}
---
# Phase 2: what to review

Answered by Tomas on 2026-12-03: every ruling in section 1 kept ("All
rulings good"); the one-column tie accepted (15: "same speed, but better
accuracy"); ADR 0064's bit-for-bit rule for the GPU kept (16: "I want bit for
bit if possible"); the merge ("Merge to main"). The answers are in the spec's
§7 and ADR 0087; the limits stay on #80 and #97.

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
8. **The validation's bounds, all on the plain scale since Task 8c**: means
   2 ULPs, the diagonal, off-diagonal and xty 16, yty 10 (worst measured 9.09,
   9.48 and 5.60). Before Task 8c xty briefly had 0.6 on the old scale; a C++
   test with a mirror-image target guards it against summing into the state.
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
15. **The benchmark's bar at one column.** Spec §4.5 asks for faster than
    DuckDB's SQL at every width. From 2 columns it is (1.7× rising to 64× at
    200; DuckDB's SQL did not finish within 60 s at 500, and ran out of memory
    over Parquet under 1 GB while sqlearn_gram took 1.0 s). At 1 column they
    are level, 1.0× at about a millisecond. Spec §7: the shortfall shown and
    ruled on by Tomas: accept, or ask for a small-width kernel (a plain loop,
    no BLAS call). The run was under load (5 to 9.5); a rerun on an idle
    machine is due.
16. **ADR 0064's bit-for-bit rule for the GPU stands** beside ADR 0087 (which
    covers threads, passes and kernels on the CPU). Changing it, for the Ozaki
    idea on #84, is his ruling.
17. **The benchmark's DuckDB cap has a floor of 60 s** (spec §4.5): ten times
    sqlearn_gram's time was 10 ms at one column, which measured the process,
    not the query.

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
7. **Every validation bound was measured with Accelerate**; the Linux runs
   (OpenBLAS, x64 47007987839 and arm64 47007991934) pass within them, on the
   runners' two processors only.
8. **The benchmark page keeps its first figures on the old error scale** as
   history, beside the run.
9. **The validation runner takes about 20 s**, up from 5 (the correlated
   dataset, 400,000 rows in exact fractions).
10. **Past 4,096 columns** the call is refused; the ways past it are on #97
    (column bands, fewer threads, methods without XᵀX) with ADR 0087's
    planner, to be built with G7.
11. **The working block is copied twice** (the values, then the centred copy):
    centring in place would save 64 MiB per thread at 4,096 columns (3.2 MB at
    200) and one pass over memory, but changes the memory estimate and its
    tests: a design change for him.
12. **Each slice takes a new block from the allocator** (18 MB per 2,048 rows
    at 500 columns): the cost of the allocation is unmeasured; a block cached
    per thread would remove it. To profile on the idle rerun.
13. **A prepared statement's unknown parameter is bound as DOUBLE**, so a text
    parameter is cast, not refused at bind.

## 3. Deferred minor findings

From the per-task reviews. The whole-branch review found none load-bearing;
the target's NULL-in-x and memory-limit tests, the corpus replay, and the two
messages and the comment below are fixed with the merge; the rest can wait
(recorded on #80).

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

1. **This list**: keep or change each ruling in section 1 (above all 15, the
   one-column bar, and 16, the GPU rule).
2. **The merge** of `phase-2-gram` into `main` (#80 closed with its summary,
   the plan and spec archived), once the whole-branch review's fixes are in
   and `just verify local` passes.
3. **An idle rerun of the benchmark**, with the Claude app closed.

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
