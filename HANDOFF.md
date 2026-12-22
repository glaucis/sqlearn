# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions; finished work lives in the archived plans and specs it names.

Updated: 2026-12-21 · Branch: `main`, G3 Part 4 and the step contract's work
(#126) merged at `180395fb` (his "No. You merge") and pushed (2026-12-21, his
"Loop and push"), the pushed tip `43192163`, green on the five places (the Push
run 50731814714, Checks 50731814549, Site 50731814695), only this file's docs
commit after it not pushed; G4's Part 1 merged at `bdf50441`, not pushed; its
Part 2 merged at `5f5c504a`, not pushed; the branches `g4-hand-overs`,
`g4-part-2` and `g3-part-4` kept until he says to delete them; the branches
`g3-part-1` to `g3-part-3` and `change-detection-part-2` to `-part-6` kept until
he says to delete them

Verify with: `just check local all` and the test types the work touches at a
commit; `just verify local` (the by-change tier, under a minute) before work is
called done; `just loop` before a push; `just verify local deep` only on
Tomas's word (ADR 0090, the testing page's table "When each tier runs")

## In progress

**Start here (2026-12-21):** `main` holds G4 Parts 1 and 2, merged on this Mac,
**not pushed** (GitHub's `main` is at `43192163`). Two things wait on Tomas's
word, and nothing else is running: the push (`just loop` first: docs changed
since the last pass), and G4 Part 3 (training in pieces and the close: its plan
is not written). Ask him which, and do only that
(`docs/agents/working-with-tomas.md`, "A yes covers what was asked"). His
rulings to overrule are under "Waiting on the user". The session folders
`.superpowers/sdd/2026-12-21-native-engine-g4-part-*` (git-ignored) hold the
parts' ledgers and the trial's throwaway code (`trial.diff`), for Part 3.

**Phase 4's G4 (#82), the hand-overs: Part 1 built and merged into `main` at
`bdf50441`** (2026-12-21, his "Merge just on Mac"), **not pushed**, so Linux x64
and Windows x64 have not run it; `just loop` passed on the three machines at
`909f9c11`, only docs after it. Spec `docs/specs/native-engine-g4-hand-overs.md`
(his "Yes"), index plan `docs/plans/2026-12-21-native-engine-g4.md`, Part 1
`docs/plans/2026-12-21-native-engine-g4-part-1.md` (its trial's findings too).

- **Built**: the numpy matrix filled by C++ (`engine/src/feed`), its size check,
  one refusal and one column lookup for the hand-over's queries
  (`engine/src/query`), the private `_native._hand_over`
  (`engine/src/bindings/feed.cpp`), `sq.Model`, and no required package at all
  (ADR 0104, incomplete until Part 3; ADR 0057 archived).
- **Fixed on the way, wrong on GitHub's `main` until the push**: any sqlearn
  warning failed the user's call in IPython, the interactive Python, `python -c`
  and stdin (`e761b668`).
- **Part 2, the other forms and predicting: built, merged into `main` at
  `5f5c504a`, not pushed** (2026-12-21, his "yes merge to main";
  `docs/plans/2026-12-21-native-engine-g4-part-2.md`). Every task reviewed, the
  part reviewed whole, its fixes re-reviewed; `just loop` passed on the three
  machines at `1b0a6cc3`, only docs after it. Built: `feed::Reader` (batches),
  `feed::Predictions` (the answers' table, `engine/src/feed`), the pandas,
  Polars and Arrow forms with their categories (`frames.cpp`), the read held
  open while a model runs (`reading.cpp`), what a model returns
  (`answers.cpp`), `_native._predict_into` and `_native._predict`
  (`predict.cpp`), all in `engine/src/bindings`. Linux x64, Windows x64 and the
  full tier have not run it.
- **For Part 3**: `megabytes` times 1,000,000 must saturate; spec §4.8's
  property reworded (scikit-learn's linear models equal the whole within 1e-12,
  not bit for bit: BLAS rounds a row by its neighbours); ADR 0104 takes the
  refusal of a repeated name, `sq.Model`'s departures (read-only attributes, a
  class refused, copies as scikit-learn's `clone`), Part 2's departures and
  rulings (below) and the known cases (a LIST of ENUM target arrives as codes;
  nested predictions widen by DuckDB's rule; the windows below).
- **For G5**: the target is resolved on the input, never on a step's columns,
  which DuckDB may have renamed (`A` becomes `A_1`); the prepared query carries
  the target and a BIGINT row number itself, since `front` names columns of the
  one relation read; a text column that is no longer text at predict is handed
  over as it is, its list ignored: refuse or handle it.

**Phase 4's G3 (#82), steps, the compositor and the planner: built, Parts 1
to 4 and the step contract's work (#126); Parts 1 to 3 merged into `main` and
pushed (2026-12-18), Part 4 built on `g3-part-4` (2026-12-18 to 2026-12-21),
merged into `main` at `180395fb` after `just loop` passed on macOS, Linux
arm64 and Windows arm64 (2026-12-21), and pushed the same day.** His
words: "yes lets do g3", "yes i approve", "Subagent-driven"; for Part 3, "run
it all with subagents in new branch. after that merge all to main and push
all"; for Part 4's merge, "No. You merge" (2026-12-18).

- Spec `docs/specs/archived/native-engine-g3-steps.md`, index plan
  `docs/plans/archived/2026-12-17-native-engine-g3.md`, the part plans
  `docs/plans/archived/2026-12-17-native-engine-g3-part-1.md` to `-part-3.md`,
  `docs/plans/archived/2026-12-18-native-engine-g3-part-4.md` and the contract
  plan `docs/plans/archived/2026-12-18-native-engine-g3-part-4-contract.md`
  (all ticked). ADRs 0102 (the API's names) and 0103 (G3's
  decisions: the departures, 130 rulings each with its cost, the known
  cases, nine questions); ADRs 0074, 0075, 0078, 0098 and 0099 amended; the
  glossary's ten terms; the inventory's G3 rows done, `_step.py` and
  `_compose.py` deleted from `old_python/` (with `test__step.py`,
  `test__compose.py` and Part 3's leftover `test__plan.py`).
- **Part 1** (2026-12-17): ADR 0102, the C++ step contract
  (`engine/src/step`), the compositor on DuckDB's own trees
  (`engine/src/compose`), `sq.Step`, `out=` and `sq.out`, `sq.scale.standard`
  validated (worst 1 ULP). Filed: #118, #119.
- **Part 2** (2026-12-17): the exact quantiles by one sort, the mode, nested
  aggregates in levels, the scaler's `center`, `spread` and `feature_range`,
  hidden learned values, `sq.impute` without the indicator. Filed: #121, #122.
- **Part 3** (2026-12-17 to 2026-12-18): the declarations and the inspection
  of undeclared steps, the planner's runs on a graph of columns, a chain
  learned in runs with its passes reported, the private chain runner,
  `sq.encode.onehot`, the imputer's indicator, the chain impute → scale →
  one-hot validated against scikit-learn's `Pipeline`. Filed: #124.
- **Part 4** (2026-12-18 to 2026-12-21, on `g3-part-4`): the diagnosis
  (`engine/src/compose/diagnose.*`: the failing step named with why and fix,
  a built-in step's failure as sqlearn's bug, the data failing while read
  named as the data's, running out of memory explained with the median's
  hint only for an exact median); the refusals made consistent (selectors'
  names must match, DuckDB's case rule); Part 3's tests (the planner's
  property); and the step contract under every input (#126, its own plan of
  14 tasks): a user's step detected in levels and frozen at learn, its
  declarations checked against what it makes, re-entry refused, a failed
  learn changing no step, one step object once a chain, created columns
  keeping their learned names, an aggregate in `to_apply` refused, a chain
  too deep to bind refused at learn (the stack's bounds measured on every
  place), a real Ctrl-C stopping a learn or a write, a fuzzer of users'
  steps with five metamorphic properties, and Mull over the compositor and
  the steps (2,046 mutants, 1,874 killed, 172 kept with reasons). The final
  review's differential fuzzer (16,000 chains) found no crash, no
  `InternalError` and no silent wrong answer; its one Important (the later
  of two refusing steps named) fixed by checking built-in steps' data
  refusals in the chain's order, re-reviewed clean. Every task reviewed,
  its fix rounds re-reviewed; Windows arm64 green after each.
- **Filed in Part 4**: #127 (learning over many columns quadratic in DuckDB's
  binder), #128 (a column of the data named as a step's output read in its
  place), #129 (`isinstance` or `is None` on a static step's learned value),
  #130 (a Ctrl-C during a learn or a write: fixed in Part 4, closed),
  #131 (a long chain of dependent static steps super-linear in DuckDB's
  optimizer), #132 (about 1,000 steps pass `max_expression_depth`), #133 (a
  `KeyboardInterrupt` raised by hand inside a Python function DuckDB runs),
  #134 (a step nondeterministic only on its real values frozen, not
  refused), #135 (`test_contract_lies` exited −1 once on Windows arm64, not
  reproduced), #136 (the mutate, lsan and coverage rows fail to build
  `raw/lapack.cpp` and `blas.cpp` under the locked LLVM with SDK 27.3), #137
  (nested DuckDB macros crash a 1 MiB thread at the default depth), #138
  (Mull's 172 kept survivors), #139 (a later run's step meeting an earlier
  run's refused values named first). #126, #128 and #130 are closed.
- **Checks on `g3-part-4` at the close** (Task 7): `just build local module`,
  `just check local all`, `just validate local preprocessing` and
  `just verify local` passed (2026-12-21); the first `just verify local` failed
  on `//:docs_test`, the public `sqlearn.Selector` (since `5e2e791c`) absent
  from the reference, fixed by documenting it on the `sq.cols` page. `just loop`
  is the controller's, before the merge; #135 must pass in it.

**#115, knowing that data changed without a hash: all six parts built,
merged, pushed and green; the issue closed (2026-12-17)** (Tomas,
2026-12-16: "Approve", after going through every case one at a time). The rule:
the cheapest question first, the hash only when in doubt, never a stale answer.
DuckDB tables by a count of writing commits (a commit hook), local files by the
file system's facts; remote files and tables of another kind of database stay
hashed (his "hash all remote... simple and safe", after the approval); frames in
memory, streams and LazyFrames keep the hash (his "hash" for each). Spec
`docs/specs/archived/change-detection.md`, index plan
`docs/plans/archived/2026-12-16-change-detection.md`, part 1
`docs/plans/archived/2026-12-16-change-detection-part-1-trial.md`.

- **Part 1, the trial, done** (2026-12-16, in this session itself, on a
  plain branch `trial-115` in the main checkout, his "why you just do not
  make a simple branch?"; the branch deleted after): findings in the
  research page, "The trial" (T1 to T14, the code in its appendix), the
  spec amended. The commit hook saw every write a user can make, and
  nothing else, so group A stands; the plan's form of the hook read freed
  memory (a transaction that changed nothing is freed before
  `TransactionCommit` runs) and was corrected. Refuted: DuckDB's lock
  between two machines (a shared folder), A4 as written (`getvariable`
  folds into a constant), B3 (a dataset's filter is private).
- **The trial's questions, all answered 2026-12-16**
  (`docs/questions/archived/change-detection-trial.md`, in the spec since):
  question 1, "if
  i hold connection, no one els can connect to same duckdb database. it is
  one only" (DuckDB's lock trusted, the other machine over a shared folder
  filed as an idea, #117); question 2, "Add the variables" (a view's and a
  relation's memory holds the connection's variables beside its settings);
  question 3, "Keep them hashed" (Arrow datasets keep G2's hash).
- **Part 2, the tests proving today's hash, built and merged into `main`**
  (2026-12-16, `0fe5bea9`, his "Merge locally"; **not pushed**; the branch
  `change-detection-part-2` kept until he says to delete it;
  `docs/plans/archived/2026-12-16-change-detection-part-2-tests.md`):
  subagent-driven (his "Subagent-driven"), every task reviewed, the branch
  reviewed whole and its fix wave re-reviewed; `just loop` passed on all
  three. A counter of full reads and an oracle; tests for tables, views,
  the C++ and C APIs, files, relations, datasets and generated sequences;
  two file cases today's key gets wrong are strict expected failures
  (part 4 fixes them). Waits on him: the push.
- **Part 3, group A (tables and views), built and merged into `main`**
  (`ee4b4d01`, his "Merge locally"; **not pushed**) (2026-12-16 to 2026-12-17,
  his "yes subagents";
  `docs/plans/archived/2026-12-16-change-detection-part-3-tables.md`, 21 commits
  after `12fcba1c`, this one included). A DuckDB table or view nobody wrote to
  since its last key is keyed with no read. In `engine/src/session`: the write
  count (`writes.*`, a commit hook per database, plus an instance-wide settings
  generation moved by every statement that may set something), the memory of
  signs (`signs.*`, 4096 entries, least recently used dropped; the oracle
  `_fresh_key` bypasses it, `_forget_signs` and `_reset_session` empty it), the
  sign of a name from its bound plan (`sources.*`: an allowed list of plan nodes
  and DuckDB's own consistent functions, lambda bodies walked, every setting,
  every variable, DuckDB's settings version, the doubts), and `reading.cpp`'s
  `key_by_sign`. A plain table counts its own database and is hashed by its
  fully qualified name; a view, or a table with a generated column, counts every
  attached database. Subagent-driven: every task reviewed, 9 fix rounds in all
  (each a stale-answer hole the reviewers reproduced and closed), the branch
  reviewed whole, its fix wave re-reviewed clean. Checks at `e877b1d2`:
  `just check local all`, `just verify local`, `session_test_sanitized` (99
  cases, no report; its size now medium), `just loop` on all three.
  **A2 withdrawn**: a database file attached again is hashed once (the
  cross-attachment recall gave a stale key when a copy was renamed over the path
  while attached; spec §4.2's note). Waits on him: the push; the rulings below.
- **Part 4, group B (local files), built and merged into `main`** (`a4e00f86`,
  his "Merge locally"; **not pushed**) (2026-12-17, his "Start part 4",
  subagents as part 3;
  `docs/plans/archived/2026-12-16-change-detection-part-4-files.md`, 18 commits
  after `11638f2a`, this one included). A local file or glob is keyed by every
  fact its file system keeps (`engine/src/session/facts.*`: real path, size,
  modification, change and birth times, a 128-bit identity, the device; Win32's
  `FILE_ID_INFO` and `FILE_BASIC_INFO` on Windows); a file "too fresh" (changed
  within 10 s of the read) also by the SHA-256 of its bytes, streamed through
  DuckDB's own SHA-256; a Parquet file by its footer's row count and digest,
  read only when the key is computed; a memory of files (beside part 3's memory
  of signs, 4096 entries each) gives a file whose facts are unchanged and no
  longer fresh with no read. A regular file whose facts or bytes cannot be read
  makes the whole input content-hashed; a path that is not a regular file is
  refused, as before. Every task reviewed, 7 fix rounds, the branch reviewed
  whole, its fix wave re-reviewed (no stale path found). Checks at `88a86c4b`:
  `just check local all`, `just verify local`, `just loop` on all three.
  **Not run: part 2's shared-folder test** (the Linux machine's `.venv` has no
  pytest; installing it is a download, his word). Parked for part 6: the
  saved-key warning says "its bytes differ" when only the saved key held a bytes
  hash (a restart after learning a fresh file). Waits on him: the push, the
  pytest download, the rulings below.
- **Part 5, E1 (relations), built and merged into `main`** (`3b3b7614`, his
  "Merge locally"; **not pushed**) (2026-12-17, his "Start part 5";
  `docs/plans/archived/2026-12-16-change-detection-part-5-relations.md`). A
  DuckDB relation over tables, views and local files nobody changed is keyed
  with no read (`key_relation` beside `key_named`): its text from
  `sql_query()` is bound on the session's connection (where duckdb-python
  reads it), filed as a view is, signed by every attached database's count,
  the settings, variables and their generation and version; DuckDB's own
  file readers (`read_parquet`, `read_csv`, `read_json`, a path in `FROM`)
  are allowed when every file is local, each by its part 4 facts and
  footer, so a view over local files gains the same. A frame, a Python
  function, `map`, a table function outside that list, a remote file, a file
  too fresh, or a name resolved from a Python variable (a watch of
  sqlearn's own placed first among the connection's replacement scans) makes
  it a doubt, hashed as before. The review found that last case stale, for
  views too (part 3's code, already merged on `main`): fixed here. Checks:
  `just check local all` and `just loop` on all three at `a32c2b94`. Waits
  on him: the push.
- **Part 6, the documents, built and merged into `main`** (`6787ccf1`, his
  "Merge locally"; **not pushed**) (2026-12-17, his "Start part 6";
  `docs/plans/archived/2026-12-16-change-detection-part-6-documents.md`). ADR
  0101 (how sqlearn knows that data changed: each kind's sign, why it is exact,
  its doubts and the test that shows it, the costs, the residual windows, what
  is untried); ADRs 0076 and 0100 amended to point at it; the glossary
  (**Data key**, **Stable key** rewritten; **Sign**, **Write count**,
  **Memory of signs**, **Too fresh** added); the inventory; the spec, the index
  plan, part 6's plan and the research archived; `CLAUDE.md` saying #115 is
  built. A Task 0 first fixed the parked warning (it names a bytes hash taken
  only when saved, or only now) and explained the frame observation
  (duckdb-python keeps a copy of the frame a relation resolved, and pandas 3.1's
  copy-on-write sends `df.loc` to a new buffer, so the key follows what the
  relation returns; a test pins it). Every task reviewed; the ADR's 122 cited
  tests and 14 quotes checked. Checks: `just loop` on all three at `6b61e385`;
  `just check local all` at `15fff0d0` (docs and a comment since).
  **With it, #115's six parts are built.** Pushed 2026-12-17 (his "Loop and
  push"; `62855f14` green on the five places). #115 commented on and closed
  2026-12-17 (his "Post and close"; the comment is the draft below).
- **The comment on #115** (posted 2026-12-17, the issue closed): "Built in six
  parts and merged into `main`: the trial (part 1), the tests proving today's
  hash (2), DuckDB tables, views and temporary tables by a write count kept by a
  commit hook (3), local files by every fact their file system keeps, a
  too-fresh file by its bytes, a Parquet file by its footer (4), relations over
  those (5), and ADR 0101 with the documents (6). The rule: the cheapest
  question first, the hash only in doubt, never a stale answer; frames, streams,
  LazyFrames, Arrow datasets, remote files and other databases' tables stay
  hashed. ADR 0101 lists each kind's sign, its doubts, the costs, the residual
  windows and what is untried; the spec's later parts (the hash during the
  learning pass, only the columns read, a count per table, raw memory hashed in
  C++, a LazyFrame over files, a remote file by its server's tag) each wait on a
  measurement and his go-ahead."
- **Part 2's deferred minors** (the final review's triage: none blocks):
  the put-back strict xfail has no `raises=AssertionError`; a `finally`
  whose `_reset_session` raises leaves a connection open; when both threads
  of the C++ thread test fail only the writer's error is shown; the
  state machine's rules on a missing table waste steps; the C++ property
  leaves `CREATE`, `BEGIN` and `ROLLBACK` results unchecked; the shared-folder
  test (`SQ_SHARED_FOLDER`) never ran (part 4's Task 5 could not: the Linux
  machine's `.venv` has no pytest; by hand, after `uv pip install pytest` in
  the machine on his word: `container exec --user 501 --workdir <checkout>
  -e SQ_SHARED_FOLDER=<checkout> sqlearn-linux .venv/bin/python -I -m pytest
  tests/library/test_change_files.py -k shared`).
- **The calls in the plans of parts 3 to 6, his to overrule** (the spec
  left them to the builder): the memory of signs bounded at 4096 entries,
  the least recently used dropped; the "too fresh" margin 10 seconds on
  every place; a fresh file's bytes hashed by DuckDB's SHA-256; the file
  key gains every fact, so a pipeline saved before part 4 sees its files as
  changed once.
- **The parts:** six in this work (1 the trial; 2 the tests, written first,
  proving today's hash; 3 group A, the write count; 4 group B, files; 5
  relations; 6 the ADR 0101 and the documents), and six later ones, each
  its own short spec, measured before it is built, on his go-ahead: the
  hash taken during the learning pass; only the columns read hashed; a
  count per table; the hash of raw memory for numpy, pandas, Polars and
  Arrow; a LazyFrame over files; a remote file by its server's tag (the official
  documentation's findings are in the research page). Twelve at most.
- **Waits on him, older:** the small measurement of the hash's
  cost, offered and not answered (about 1 GB, under a minute, all cores, about 2
  GB of memory).
- **What he decided, case by case:** when the write count moved, hash the
  table to check, not learn again ("agreed. first."); every fact the file
  system keeps but the last-read time ("we can keep also more meta data");
  "hash" for pandas, numpy, Polars, Arrow, dicts and lists; a stream and a
  LazyFrame as built; the tests cover every case in "most extreme edge
  cases", his rename case (`a` to `d`, then `c` to `a`) among them. The
  rules are also a comment on #115.
- **How he wanted it explained:** one case at a time, a small example
  first, plain words ("lest go one at a time. please."); "commit hook" and
  "hash" had to be explained from the start. Keep to that.
- The agent's calls in the spec, his to overrule: a view bound again on
  every read and trusted only by a list of what is allowed; a table of
  another kind of database (SQLite, PostgreSQL) always hashed; a database
  file attached read-only hashed on Windows alone (the trial lifted it on
  macOS and Linux; Windows untried); a "too fresh" file keeping its bytes'
  hash in its key.

**Phase 4's first group, G1 (#82), expressions and names: built, merged into
`main` and pushed (2026-12-15, his "Merge all to main").**
Tomas, 2026-12-14: "Yes do phase 4", "Keep api. We can change it any time.",
"A then" (DuckDB's own expression trees), "Yes I approve" (the spec),
"Subagent"; 2026-12-15: "Yes do it part 2".

- Spec archived
  (`docs/specs/archived/native-engine-g1-expressions-and-names.md`), plans
  archived (`docs/plans/archived/2026-12-14-native-engine-g1*.md`), ADRs 0098
  (no limits of sqlearn's own, DuckDB's depth) and 0099 (G1's decisions, the
  known differences and the departures from the old Python, his to overrule).
- **What waits on him:** the rulings and departures under "Waiting on the
  user"; G2 built since (ADR 0100), G3 next (one spec).

**Phase 3b (#81), the distribution functions: merged into `main` at `2bbc762`
(Tomas, 2026-12-14: "Merge locally"), pushed since.** The normal, t, chi² and F
as 64 functions, `sqlearn_<d>_<kind>` with scipy's names, eight kinds (`pdf`,
`logpdf`, `cdf`, `logcdf`, `sf`, `logsf`, `ppf`, `isf`), DOUBLE and FLOAT
overloads; NaN refused unless `SET sqlearn_nan = 'propagate'`; every answer
within 4 ULPs of mpmath's (open lists empty, two corners ruled by him);
sqlearn's own code, Boost.Math only for starting guesses and the float32
kernels; the first `sqlearn_*` functions on Windows; fuzzed; the benchmark
written, not run. Spec `docs/specs/native-engine-phase-3b.md` (amended, §8),
plans `docs/plans/2026-12-13-native-engine-phase-3b.md` (part 1, the index) and
`docs/plans/2026-12-13-native-engine-phase-3b-part-2.md`, ADR 0096. Every task
subagent-driven, each reviewed and its fixes re-reviewed. What waits, in order:

0. **The final review's fix wave is done** (2026-12-14): the replays walk their
   corpus folder (Windows' command line), the references' writer leaves no
   worker, `dist.results.json` written from today's gate, the normal's `logpdf`
   within 4 ULPs at its zeros in triple-double (his "No, fix it"), `sqlearn_nan`
   in any case, the binding pinned, the comments current. Report:
   the commits `853f9eb` to `bf67620` (the build's working notes are deleted;
   the rulings are in ADR 0096 and below).
1. **The push of `main`**: done on his word (2026-12-14). The first push,
   `be9c0473` (run 49239646969), was green on Linux x64, Linux arm64 and macOS
   and red on both Windows places on the skip list alone (222 tests passed on
   each, none failed): Phase 3b's new tests were incompatible there and not
   listed. Fixed in `8b9cc0e6` (`engine/bazel/skipped_on_windows.txt`,
   `[change]`, and `[dev]` and `[release]` with the Python twins; the full
   tier's rows proven only by the next weekly run) and pushed on his word: all
   five places green (run 49340674422). Found with it: the Python gate
   (`validate_dist_test`, tagged `check`) is incompatible on Windows by design,
   so Windows' accuracy rests on the C++ references
   (`//engine/tests/dist:reference_test`, passed on both Windows places), not
   "the gate on every place" as written under "Just finished".
2. **The re-review of the fix wave**: done, clean (2026-12-14).
3. **The merge**: done, `2bbc762`.
4. **The benchmark run** (`docs/benchmarks/distributions.md`, spec §4.5): put
   aside for now (Tomas, 2026-12-14: "Can we leave benchmark aside for now?");
   on his go-ahead: up to about 10 to 11 hours at 10 million rows (`ROWS`) under
   load, about a tenth at 1 million; it decides each float32 kernel's fate and
   shows the shortfall against scipy (the trial: sqlearn on one thread about 10
   times slower per value; against Boost, measured by the builders, t 4 to 5×,
   chi² 5 to 50×, F 8 to 30× forward and 12 to 37× in its inverses). The spec
   and both plans stay unarchived until it runs.

The build loop and its caches is done (spec `docs/specs/archived/build-loop.md`,
ADRs 0091 to 0095).

How work runs now, in one paragraph: `just loop` runs the day-to-day stages on
the Mac (nine), then the Linux arm64 machine (six), then the Windows arm64 VM
(three), stopping at the first failure, and records each platform that passed
the working tree's content (`.git/sqlearn-checks/passes/`); the pre-commit hook
trusts a macOS pass of the staged tree (running the secrets scan alone), the
pre-push hook refuses a push until each pushed tip passed on all three (ADR
0094). On GitHub every branch push runs `bazel.yml` by change on the five
places (`push.yml`), each Monday the full tier on the five (`weekly.yml`), and
the release three places cold; the Actions cleaner keeps `main`'s entries for
good, a branch's 30 days or until it is deleted, within 45 GB; each place's
entry is trimmed to 6 GB (ADR 0095). The Actions budget is $5 a month since
2026-12-12 (his change), so the repository's 50 GB cache setting applies. DuckDB
is built by Bazel in its unity groups (ADR 0093); `uv sync` compiles nothing and
`just build local module` puts Bazel's module into `build/module/`.

The machines as left: the Windows VM (Parallels, Windows 11 26H2 arm64, 6 cores,
8 GB, `10.211.55.5`, SSH with `~/.config/sqlearn/windows_vm_key`, the Dev Drive
`D:`, the clone `D:\src\sqlearn`) suspended; the Linux machine `sqlearn-linux`
(Apple's `container`, Ubuntu 24.04 arm64) stopped, its volumes kept. Every step,
version and size: `docs/architecture/setup.md`, "The Windows machine" and the
Linux machine's section. Once, the Windows VM stopped answering over SSH in the
middle of a loop (exit 125); the loop run again passed.

**Phase 3a (the linear algebra) is merged, all but its benchmark run**, which
he put off (2026-12-03: "no do not run benchmarks for now"): `sqlearn_eigh`,
`sqlearn_cholesky`, `sqlearn_solve` and `sqlearn_inv` on LAPACK, spec
`docs/specs/native-engine-phase-3a.md`, plan
`docs/plans/2026-12-03-native-engine-phase-3a.md` (every task done but Task 8's
run; both stay unarchived until it runs), ADR 0089.

- [verified] **The weekly run on Bazel**: by hand on 2026-12-08 (48137163398)
  and 2026-12-12 (49000026533, the full tier on five places); no Monday run by
  schedule on record yet.
- [assumed] **A check reruns when a Clang package is rebuilt**: never tried
  with one conda-forge really built again (the tests fake it), nor under MSVC.
- [assumed] **`just test linux ...` may take a 404** asking GitHub about a
  run it has just started; the run goes on. Look at `gh run list` before saying
  a run started or failed. Such a run needs the branch pushed, which also
  starts `push.yml`, so the ref runs `bazel.yml` twice at once.

## Waiting on the user

- **The push of `main`** (G4 Parts 1 and 2). (since 2026-12-21)
- **G4 Part 1's rulings, his to overrule** (the spec's §7 has five more):
  predicting or handing over a name that fits two columns, ignoring case, is
  refused; a user's type alias of a number is refused in a numpy matrix, as
  `sq.cols.numeric()` leaves it out; `shuffle` and `seed` checked with every
  form; an object's own `__sklearn_clone__` copies it; a change of a query's
  columns at the very moment of a hand-over can still go unseen when two columns
  share a name, or come to share one then (`engine/src/query/query.hpp`). (since
  2026-12-21)
- **Part 3's plan** (G4): not without his word. (since 2026-12-21)
- **G4 Part 2's rulings, his to overrule** (each a departure from the old Python
  or a choice the spec left open): an ENUM reaches pandas as an unordered
  category, as text does (LightGBM, as known and not tried, takes only those by
  itself); the columns handed back beside the predictions are read in the one
  run that reads the features (two runs of one query may number rows
  differently: up to every row wrong in a test); the row number must be a
  BIGINT; a value numpy masks is a missing prediction; a later batch of another
  type never rounds the earlier answers but past 2^53, and a time with a zone
  beside one without is refused; a model whose own other connection is busy, and
  that lets DuckDB's bare refusal out, is refused by us, DuckDB's error as its
  cause. Reading predictions back in order sorts them in DuckDB, past the budget
  on many rows (369 MB at 60 million rows under 256 MB); predicting itself stays
  flat. (since 2026-12-21)
- **#141 and #142**, filed by Part 2's reviews: a daemon thread inside DuckDB
  when Python 3.12 ends crashes the process on Linux arm64 (plain DuckDB too);
  very deep lists a model returns crash it, DuckDB's reader too. (since
  2026-12-21)
- **#140**: a learn, an apply or a hand-over hangs when the user's own code, run
  during it, waits on a thread that calls sqlearn; it needs a decision on the
  run lock. (since 2026-12-21)
- **G3's rulings and questions, his to overrule** (2026-12-21): every
  ruling of Parts 1 to 4 and #126, each with its reason and cost, is in ADR
  0103's "The rulings, by theme" (130), its departures from the old Python
  in "Departures from the old Python", what stays silent, slow or unsolved in
  "Known cases" (#127 to #139), and **nine questions** in "Questions for
  Tomas": the dict imputer's constant column in `.learned`; bound the
  inspections' memory at 4096; #122, the quantiles' gather; #124, a
  measurement on his go-ahead; Mull's whole run (below); doubt's breadth;
  #134; #129; the first line of DuckDB's error in an `InternalError`. Until
  he answers, today's behaviour stands. (since 2026-12-17)
- **The whole `mutate_steps_test` takes about 8½ hours under load** (2,046
  mutants; its timeout 12 hours; not a row of the full tier, run by hand):
  shard it, narrow its default scope to what a change touches, or keep it
  whole? His call (ADR 0103's question 5). (since 2026-12-21)
- **Deferred from #126's review**: `engine/tests/compose/test_inspect.cpp`
  split at its seams (it grew with the contract's work); a plan note or an
  issue when G4 starts. (since 2026-12-21)

- **#115 part 6: the agent's rulings, his to overrule** (2026-12-17). A Task 0
  of code came first in a documents part, because parts 3 to 5 parked the
  warning's fix and the frame observation there. #115 is commented on and closed
  only after the push, on his word, so the draft waits under "In progress". ADR
  0076's file, relation and fingerprint lines were corrected too, beyond the two
  rows the plan named, since they had become false. The glossary gained **Sign**
  and **Too fresh** beside the plan's two terms, as ADR 0101 defines them.
  Untried, as ADR 0101 lists: part 2's shared-folder test (the Linux machine's
  `.venv` has no pytest: installing it is a download, his word), pyarrow-backed
  frames under a relation, another kind of database, an Arrow table, dict or
  list changed in place, and five doubts in `resolve` with no test of their own.
  (since 2026-12-17)
- **#115 part 5: the agent's rulings, his to overrule**
  (2026-12-17; the commit messages carry each one's reason). A relation is
  filed as a view is (its text, settings and variables, the temporary
  database), so two connections keep two entries. Local files read through
  DuckDB's own readers are trusted by their facts, a view over them too; a
  file too fresh, remote, or a list out of reach is a doubt. `sql_query()`
  is the text, so a relation with `params=` keeps its hash. The relation is
  bound on the session's connection, not its own (the implementer's
  deviation, confirmed: duckdb-python reads it there). A name resolved from
  a Python variable is a doubt, found by a watch placed first among the
  connection's replacement scans that asks the others in DuckDB's order. One
  review seat covered the task and the branch (one task). (since 2026-12-17)
- **#115 part 4: the pytest download, and the agent's rulings, his to
  overrule** (2026-12-17; the commit messages carry each one's
  reason). A file learned "too fresh" keeps its bytes' hash in its key for
  as long as its facts stay the same (the spec binds over the plan's "drop
  it"); after a restart a file not fresh is keyed by its facts alone, so a
  key saved with a bytes hash relearns once (spec §4.3's note; G5 and G11
  may hash the bytes once instead). A file's identity is 128 bits (ReFS's
  ids). A path that is not a regular file (a named pipe, a device) is
  refused, as before; a regular file whose facts or bytes cannot be read
  makes the whole input content-hashed, a match vanishing after the glob
  too (before part 4 it was skipped). The bytes are streamed in 1 MiB chunks
  through DuckDB's own SHA-256, never `read_blob`, which holds the whole
  file in memory. A Parquet footer is its row count and the SHA-256 of its
  text, read in one query only when the key is computed. A file never seen
  fresh is remembered too, so a later read reads no footer; a glob over more
  than 4096 files remembers none of them (no churn) and reads each footer on
  every read. A file whose name holds `\` is always content-hashed on POSIX
  (DuckDB's glob never lists it). The memory holds two parts, signs and
  files, 4096 entries each. A remembered file is marked fresh unless said
  otherwise (Linux's clang-tidy; the safe side). The key's form changed
  twice on the branch (unpushed). (since 2026-12-17)
- **#115 part 3: the agent's rulings, his to overrule** (2026-12-17; the commit
  messages carry each one's reason). The oracle bypasses the memory instead of
  emptying it. A function is trusted only when DuckDB's own (made by its system
  transaction) and consistent: `internal` is true for a Python function too. A
  view is filed by its text, settings and variables, so two connections keep two
  entries. A table's sign holds every setting (a `TIMESTAMPTZ` inside a struct
  keys differently after `SET TimeZone`), read again after the hash; variables
  too (a generated column reads them); DuckDB's settings version. A plain table
  is hashed by its qualified name and counts its own database; a view or a table
  with a generated column counts every attached database (a name whose meaning
  shifts during the read). A settings generation, moved by every statement that
  may set something (`SET`, `USE`, `EXECUTE`, `CALL`, `LOAD`, `set_config`'s
  memory `SET`): it needs DuckDB's `CanRequestRebind()`, so **every statement on
  a hooked connection is planned from a copy of its parse tree** (one deep copy
  each, a cost on a huge `INSERT … VALUES`; DuckDB's own tests never run a plan
  made that way). Every sign holds all 168 settings (about 6 KB, up to about 50
  MB at 4096 entries), and each read queries `duckdb_settings()` once or twice,
  unmeasured. Any attached database not DuckDB's own or remote, and on Windows
  one attached read-only, puts every view (and generated-column table) of the
  connection in doubt. A file attached again hashes once (A2 withdrawn).
  `set_config` on a busy connection skips the count (its reads always hash).
  `nextval` in a `SELECT` moves the count. The sanitized session test is size
  medium. Residual: a setting changed from C++ without a statement and set back
  within one hash. Not stale, costs only: an unordered view keeps one key while
  unwritten (#116); sqlearn's stream copy rehashes every view. Older than #115,
  his to decide: G2's content key itself follows `TimeZone` for a `TIMESTAMPTZ`
  inside a nested value; `read("g")` under `search_path = 'o.main,memory.main'`
  refuses a table DuckDB resolves. (since 2026-12-17)

- **G2's departures and rulings, his to overrule**: ADR 0100's "Departures
  from the old Python" (the message form, DuckDB's size parser and its
  differences, `connection=` a `TypeError`, keys by content whatever the
  kind or connection, LazyFrames copied, a stream refused in an open
  transaction, `__sqlearn_feed` visible instance-wide, one Windows skip list
  for both places) and the build's rulings: the Xcode 27.3 build accepted
  beside 27.2 (`dc1e0e2e`, the runner stays on 27.2 until GitHub's image has
  27.3: then move its line and drop 27B52); the locked LLVM's macOS module map
  taking the SDK's `usr/include` as textual (`4cbacfd0`); a table of a
  database file read whole for its key (the block ids are reused, so storage
  is no key) until #115; the hash covering float zeros' sign, nested values
  and the 128-bit and interval types by their text, and text by its bytes
  (`encode`), since DuckDB's `hash()` collides there (scheme 2); a JOIN
  without `ORDER BY` re-learning each read (his "do what is best for now",
  #116); a second targeted fix wave after the final review (stale answers
  and a crash left by the first). (since 2026-12-16)
- **For the later groups, from G2's build** (the nested constant's cost,
  cubic in its depth, was taken by G3 Part 2: 250 levels 0.12 s, ADR 0103):
  `session.cpp`'s `set_config(connection=…)`
  casts a type name unchecked (an `InternalError` for a lone surrogate, not a
  crash); G4's `memory_check` runs its queries holding the GIL (release it,
  as `hash_object` does); stream copies never ran on Windows (no pyarrow on
  Windows arm64, one skip list for both places). The bridge's `to_python` is
  no longer recursive (G2's fix wave), so the note below on its recursion is
  out of date. (since 2026-12-16)
- **The search tools, his to overrule** (2026-12-16): DuckDB stays out of
  CodeGraph (a separate index of it would need a copy of its source kept in
  step with the submodule, or a `.codegraph/` inside it); CodeGraph's
  UserPromptSubmit hook (`codegraph prompt-hook`) left off, as since
  2026-12-08; the qmd and CodeGraph sections of `~/.claude/CLAUDE.md` not
  restored, each project's `CLAUDE.md` saying how. The SessionStart hook
  tags docs changed by hand at each session's start, a model call each.
  (since 2026-12-16)
- **Ideas filed 2026-12-17**: #121 (an opt-in, on a step, a pipeline or
  the session, that repairs refused data such as infinity as missing and
  warns, so a pipeline runs through; his idea, for later); #122 (the
  quantiles' gather, quadratic in the quantiles a stage asks, inherited);
  #123 (faster paths chosen by data type, accuracy first: quantiles by
  counting values where few are distinct, the standard deviation of
  integers in one pass, exact integer sums; after G3, each measured on his
  go-ahead; his "accuracy is priority, then speed");
  #120 (users extend sqlearn's own steps with
  `to_learn`/`to_apply`, `super()` giving the C++ step's expressions; today
  refused by ADR 0102's guard; its own spec after G3, before G6). (since
  2026-12-17)
- **Idea filed 2026-12-16**: #117 (a DuckDB file another machine writes over
  a shared folder, the trial's T5). (since 2026-12-16)
- **Ideas filed 2026-12-15, for his review later**: #114 (DuckDB's own signed
  extensions installed in our build), #115 (metadata before hashing; the
  research in `docs/questions/archived/change-detection-metadata.md`, the
  testing plan and the platform notes on the issue), #116 (sqlearn independent
  of row order, an order-free key). (since 2026-12-15)

- **`just clean windows-vm` refuses on a compaction that is not running**
  (2026-12-15, three times): "prl_disk_tool still compacts …harddisk.hdd"
  with no `prl_disk_tool` process; `_windows_vm.compacting` matches any `ps`
  line holding `prl_disk_tool`, ` compact` and the image, so likely one the
  clean starts itself (or a shell whose text names them). Compacted by hand
  instead (`prl_disk_tool compact --hdd`, the VM stopped): C: 47 to 43 GB;
  D: waits for its trim to the new 25 GB bound. Diagnose and fix? (since
  2026-12-15)
- **The weekly full tier's cost on macOS** (2 h 8 min against 32 to 52 min
  elsewhere, 2026-12-15): `docs/questions/weekly-full-tier-cost.md`, his
  "will decide later". (since 2026-12-15)
- **G1's rulings and changes, his to overrule** (the ledgers', now here; ADR
  0099 lists the departures): `engine/src/expr` left out of the coverage gate,
  as the bindings (the locked LLVM builds no DuckDB); a warning raised from C++
  placed at the user's first frame outside sqlearn (`warn_explicit`), not where
  the plan's literal call put it; `from_python` refuses anything but a
  `duckdb.Expression` as a bug, callers converting users' values; a user's node
  no Python builder makes crosses as `duckdb.SQLExpression` text (the spec's
  "never text" read as about sqlearn's own nodes); the old-text differences
  `-K(5)` → `-5` (an alias-less column's name too) and `list_value(1)` → `[1]`,
  unavoidable with a parsed bridge; final sigma implemented beside the table;
  the bridge's depth held at DuckDB's default 1000 until G2; only the depth
  limit a user's error. Changes against the old Python found by the reviews:
  `sq.cols(1)` (a name not a str) is now a `TypeError`; selectors no longer
  pickle (joblib and multiprocessing need it; G11's to decide);
  `InternalError`'s docstring keeps an extra paragraph; the old `is_text` is
  gone from Python (later groups call the C++). (since 2026-12-15)
- **G1 Part 2's rulings, his to overrule**: ADR 0099 numbered so (0098 was
  taken); fuzzing run by change (replays) and 30-second smoke runs, the long
  runs left to the weekly tier or his word; `column_names` refuses a lone
  surrogate, as the selectors; `mean` answers infinity on an overflowing sum
  (DuckDB 2.0's `favg`; NaN when the data holds infinities of both signs),
  pinned by the validation and its docstring corrected, where the old
  docstring and the archived ADR 0033 said NaN (ADR 0078 corrected); a user
  aggregate's `build` returning a non-expression refused; `numeric_only` a
  strict bool and `name` a str; aggregates' attributes read-only;
  unpickling runs the checks; the archived spec keeps an "As built" §8;
  `~PyValue` takes the GIL itself (so G3 can drop aggregates on any thread).
  Old behaviours kept and pinned: a user aggregate does not unpickle or
  deep-copy (`KeyError`), and one named like a built-in unpickles as the
  built-in (G11's to decide); equality by name and params only. (since
  2026-12-15)
- **For the later groups** (G1's fix wave's review): never drop an
  `agg::Aggregate` while holding a C++ lock a thread holding the GIL may wait
  for (deadlock), and mind finalisation on 3.12 (`PyGILState_Ensure` from a
  non-main thread); the bridge's `to_python` is recursive, bounded by DuckDB's
  1000 levels (999 nested calls passed on Windows' 1 MB stack). (since
  2026-12-15)
- **The Mac never compiles our C++ with the locked LLVM**: its stages use
  Apple clang, the locked LLVM only for clang-tidy without `-Werror`, so a
  warning only the locked Clang has (`-Wlifetime-safety-invalidation`) shows
  first on Linux (G1's `042ccecd`). Add a Mac stage compiling `engine/src`
  with the locked LLVM? (since 2026-12-15)
- **Phase 3b's rulings, the controller's and the builders', his to overrule**
  (ADR 0096;
  `.superpowers/sdd/2026-12-13-native-engine-phase-3b-part-2/rulings.md` has
  each with its cost): named SQL arguments (`df := 3`) kept, scipy-like, a later
  removal an API change; a string literal as the value argument now refused at
  bind as ambiguous between the DOUBLE and FLOAT overloads; the float32 kernels
  of t, chi² and F run Boost in double at 36 bits ("only the work a float32
  answer needs"), handing hard regions to the float64 function, the benchmark
  deciding each; TypeSanitizer exempted for the dist group, `replay_dist` and
  `reference_test` (the tool's false positive on a global `constexpr std::array`
  read, and its crash in Boost.Multiprecision's static initialisation), so no
  TySan coverage of `engine/src/dist` until the tool models it; mpmath's
  references by Lentz's continued fraction in mpmath's arithmetic, as
  `mp.betainc` times out (168 sampled points equal at 0 ULPs), committed gzipped
  under the 1 MB file check; the C++ references keeping an open list of their
  own (the grids differ; both empty); MSVC's C4996 from DuckDB's headers avoided
  by `guard.hpp` and C4714 in Boost silenced under `_MSC_VER` in `policy.hpp`;
  `sqlearn_nan` read once a chunk, not at bind; the module/wheel check chosen
  for Boost.Multiprecision's absence. (since 2026-12-14)
- **Part 7's rulings** (merged at `e427680`, his to overrule; the plan's
  builder's calls are in ADR 0095): callers grant `actions: write` to each
  place's `bazel.yml` call even with `clean: false` (GitHub checks a called
  workflow's permissions before it runs); the trim runs before every save but
  a cancelled or cold run's; `release.yml` cleans after its release, so a
  failed cleaning cannot block it; a refused cache save still fails the run,
  loudly; the 6 GB bound kept (entries measured 0.55 to 1.24 GB); the
  downloads store carried in each entry given a stated bound, not a trim of
  its own. Open from the build: the warm by-change run is about 7 to 8 minutes
  on Linux and Windows x64 against the spec's hope of 3 to 5, most of it the
  runner's preparing, the restore and the save; and the slowest place, macOS
  (about 22 minutes by change, 2 hours 25 minutes in the full tier). Worth a
  look? (since 2026-12-12)
- **Part 6's rulings and questions** (merged at `51de88a`, his to overrule):
  The plan's builder's calls, now in ADR 0094, stay his to overrule. The
  agent's rulings while building, also his to overrule: the first key taken
  right after the format stage; a key that changed during the run exits 1 with
  `Fix: just loop`; a machine runs only its platform's stages and never records
  (the Linux machine shares the Mac's `.git`); a Linux failure stops the loop
  before Windows; each machine re-keyed before its record, Windows carrying the
  key's own snapshot; the pre-commit hook never blocked by the record itself (an
  unreadable one falls through to today's checks), and no `tools/bin/bazel`
  check in it; a trusted commit still runs the secrets scan (the loop's scan
  reads the index while the record keys the working files, untracked ones too);
  an unreadable record refuses a push; the hooks run
  `.venv/bin/python -I validation/_passes.py` (`-I -m` cannot import
  `validation`). Open questions from the build: stage 2 narrows its files only
  from a passed committed ancestor, so a pass of uncommitted work never narrows
  it and the fast checks read every file each loop (also ADR 0094's limits):
  narrow from the newest recorded tree too? Windows' Python tests took 146 s
  after a C++ line and 343 s after a docs change, only 5 tests running: the test
  trees' copy (part 4's finding) again? Smaller ones, deferred by the reviews:
  the HEAD line printed twice on a full pass; the hook running the working
  tree's `_passes.py`, not the staged one; a fresh clone without the machines
  failing only after the Mac's stages. (since 2026-12-12)
- **ADR 0093's rulings, the agent's and the controller's, his to overrule**
  (part 5): a unity group's sources in alphabetical order, not CMake's listed
  order; the groups exactly CMake's, its two folders compiled file by file
  included; src/ and its third-party code in one archive (GNU ld); Windows
  proving engine and Python alone; ccache removed; duckdb-python's seven
  numpy objects reading numpy's C headers, so a numpy bump recompiles them
  (the one package of the lock besides nanobind's that reaches DuckDB's
  compiles); the version-bump check's
  scope and its gaps (nanobind, the version numbers, include folders,
  warnings and visibility, per-source properties, place conditions outside
  src/). The one that most needs his word: **the locked LLVM's per-checkout
  wrapper and run path**, so no Linux or sanitized DuckDB compile is shared
  between two checkouts (0 of 32 action keys, task 6): a property of the
  toolchain from before part 5, left as it is; a new worktree compiles
  Linux's DuckDB once (6 to 9 minutes in the machine). (since 2026-12-12)
- **`just test windows-vm` carries no uncommitted edit inside a submodule**:
  the snapshot it sends records the submodule's HEAD, so a DuckDB source
  edited and not committed in `engine/duckdb-python` is not what the VM
  tests; commit it in the submodule first, or say so with the run (the index
  plan, "Measured", part 5). Fix the snapshot, or keep it? (since
  2026-12-12)
- **The first `bazel.yml` run on each place after part 5's merge restores
  nothing**: its Actions entry's path list changed (DuckDB's step's ccache
  left it), so each place compiles everything once, DuckDB included
  (`docs/architecture/stores.md`, the Actions row). (since 2026-12-12)
- **Part 4, from the probe**: `just clean windows-vm`'s trim makes a full
  `.venv` in the clone (432 MB), bounded by `uv.lock`; uv's cache is on `D:`
  since `9dc675f`. The Windows machine copies test trees one file a process in
  Git's bash: the first run copied DuckDB's extension kit for `test_extension`
  for about 22 minutes, and any change to a Bazel file reruns the copy of
  `//tests/engine:test_raw_layer_tree`, about two minutes (part 5's
  measurement): worth a look? (since 2026-12-11)
- **Issue #107** (`@sq_msvc` misses a Visual Studio component installed
  later; part 4's follow-up), filed 2026-12-11, `ready-for-agent`: when to take
  it. (since 2026-12-11)
- **ADR 0092's rulings, the agent's, his to overrule** (part 4): SSH and no
  shared folder; the push to the VM skips the pre-push hook; the key in
  `~/.config/sqlearn` (his settings deny `~/.ssh` to agents); Parallels' Shared
  Profile left on; the VM's home `.bazelrc` owned by sqlearn; a run ends any
  `just.exe` left in the VM (a run before its carry, a clean before its
  trim); compaction only when the VM is stopped, never a suspended one; one
  machine at a time in one direction only (a Linux run does not suspend a
  Windows VM left running). (since 2026-12-11)
- **ADR 0091's choices, the agent's, his to overrule** (part 3): the machine
  runs with `--masked-path NONE --read-only-path NONE` (Bazel's sandbox mounts
  `/proc`); `safe.directory '*'` in it (virtiofs flips owners); the image's
  first apt fetch with TLS peer checking off (apt's signatures still checked,
  ca-certificates reinstalled over checked TLS); `unzip` and `build-essential`
  in the image, as GitHub's runner has; the cache volume at the Mac's cache root
  path instead of the spec's `/opt/sqlearn_cache`; `just build linux-vm` only
  for `engine`, `module` and `docs`. (since 2026-12-11)
- **Spotlight and the cache root**: add `sqlearn_cache` to System Settings,
  Spotlight, Search Privacy; indexing about 32 GB drove the load to 17 to 31
  on 2026-12-10. (since 2026-12-10)
- **The move to Bazel's rulings and findings, built, his to overrule**: every
  part's, one line each, in the archived index plan
  `docs/plans/archived/2026-12-03-bazel.md`, "Waiting on Tomas". The ones that
  most need his word:
  - **The 45 s mark's floor**: task 21 met it at a median 37.7 s, one run
    49.9 s under load; the floor is `//tests/githooks:test_commit_msg` (27 to
    38 s, always rerun). Split or shard it, and narrow the `external` tests to
    their declared inputs?
  - **Bazel's numpy is OpenBLAS's wheel** where `.venv` has Accelerate's
    (rules_python takes the lowest macOS tag), so `validate_linalg_test` gives
    one case fewer than `just validate local linalg`: patch rules_python, a
    numpy repository of our own, or keep it?
  - **CodeQL's open alerts**: OpenBLAS (7), the locked libstdc++'s
    `charconv.h` (1), and cpptrace's `elf.cpp` lines 94 and 289 (2, open on
    his word); the old `release-tier.yml:codeql` results still sit beside the
    new. Filter by SARIF, or dismiss?
  - **`release.yml` has never run on GitHub**: not now (2026-12-08: "we do not
    have release yet !"); before the first release, `gh workflow run
    release.yml --ref <branch> -f tag=v0.0.0`, which stops at `check-ref` and
    releases nothing.
  - **`just verify local` now runs at the end of work**, his word only for
    `deep`; "by hand before `1.0.0`" is gone: keep it so?
  - **Smaller**: shellcheck is not locked, so actionlint runs without it;
    `validation/gram.results.json` changes on every `just build local results`
    (pin the runner's threads?); the shared disk cache runs past its 10 GiB
    bound until Bazel's 5 idle minutes; the Windows Bazel checksums come from
    GitHub's digests, not a local `shasum`; no clang-tidy unit for the five
    Windows sources (try the image's?); `wrapper_test`'s TERM race on Windows
    (47700385230), undiagnosed; Windows' two Python collection errors
    (`test__tools.py`, `test_linalg_benchmark.py`) no longer happen, their
    targets skipped as incompatible there (found by part 4); the docs tagger
    flips `docs/architecture/testing.md`'s `type` and wrote into a test
    fixture. (since 2026-12-04 to 2026-12-08)
- **`sqlearn_eigh` now sorts the eigenpairs LAPACK leaves unsorted**
  (`f924519`, ADR 0089's clause in `92ff4c9`), sort chosen over refusal;
  untried on OpenBLAS beyond the green Linux runs. (since 2026-12-07)
- **Phase 3a's benchmark run** (`just bench local linalg deep` and
  `just bench local bench_linalg deep`, about 20 to 25 minutes, 1 to 8 cores,
  about 1.5 GB, up to 4 GB of temporary disk, the machine idle): not for now.
  It decides Accelerate's threads for one large matrix and the cost of
  `dgesvx`; `docs/benchmarks/linalg.md` stays "not yet run" until then.
  (since 2026-12-03)
- **Phase 3a's rulings** (ADR 0089, the agent's): a NULL `b` gives NULL;
  `inv` refuses an inverse with a subnormal entry, so macOS and Linux agree;
  `cholesky` answers a rank-deficient matrix that rounding left positive
  definite, as LAPACK and numpy do: a pivot threshold instead? (since
  2026-12-03)
- **Reference LAPACK's licence name**: recorded as `BSD-3-Clause`; SPDX's exact
  name is `BSD-3-Clause-Open-MPI`, which ADR 0066's allowed list (`ALLOWED_FOR`
  in `validation/_licences.py`) would need amending to take. (since 2026-12-03)
- **The benchmarks still due** (ADR 0081): `bench_buffer` and its profile have
  never run (seconds each); `duckdb_builds`, `bench_hardening` and its profile
  are published but marked loaded (2.1 against the idle bound of 2.0, the
  Claude app's own load); the gram benchmark ran under load 5 to 9.5. Run
  `just bench local all` some time with the app closed? (since 2026-11-29)
- **The disk**: three caches that are not sqlearn's build caches could go,
  about 5 GB: Homebrew's downloads (`brew cleanup`, 2.5 GB), rattler (the
  locked tools' download cache, 2 GB; only a later `bash tools/fetch.sh`
  downloads again), pre-commit (554 MB, another project's). And 924 Actions
  artifacts (old run logs), left to GitHub's 90 days. (since 2026-12-08)
- **Small, this Mac and the pins**: `~/.local/bin/clangd` still leads to
  Homebrew's, not the locked one (relink?); uv is held to 0.13 or later and
  just to none (tighten?); pixi 0.85.0 from Homebrew, installed by no command
  of ours (his?); bazelisk and Docker still of use? (ADR 0083 took Docker
  out); `.DS_Store` into `.gitignore`?; an LLVM issue for TypeSanitizer's
  missing `aligned_alloc` hook on macOS (#87 is closed with a hook of ours);
  this file past the handoff skill's 20,000 characters, as he allowed: write
  that into `CLAUDE.md`? (since 2026-11-29 to 2026-12-01)

## Next up


The order recommended. Each task: tests seen failing first, deliberate
breakages, a fresh reviewer before the commit, and the checks of `CLAUDE.md`.
Pushes and GitHub runs only on Tomas's word, asked once with what they start
and cost (the runners are free: the repository is public).

1. **Look at `main`'s cache entries after a week**: the first Monday run by
   schedule ran on 2026-12-15 (49442021989) and failed on Phase 3b's gaps,
   fixed and green by hand since (49565781267); the cleaner keeps `main`'s
   entries past 7 days (ADR 0095): check them after next Monday's run.
2. **G4, the hand-overs** (#82; `_model.py`, `_feed.py`): Part 3, training in
   pieces and the close, its plan first ("In progress"). Phase 3b's follow-ups
   filed earlier: #104 (the review's later items), #105 (a check that `mull.yml`
   parses).
3. **The audit of what still runs twice**
   (`docs/plans/2026-12-04-bazel-audit-by-change.md`; its §4.5, DuckDB's
   step, is moot since part 5 removed the step), and **the review of the
   tooling's size**, piece by piece, what each saves and costs (71,776 lines of
   tooling against 5,231 of C++ in `engine/src`; the archived index plan,
   "Part 7, the tooling counted"). Between phases, on his word.
4. **Phase 4 (#82), G5 to G12, one spec each**, in the inventory's order
   after G4. C++23 stays, `std::mdspan` and `std::flat_map` allowed (ADR
   0097, 2026-12-14). The seams for the later specs are on #82, #99 and
   #100; #120 (users extending sqlearn's own steps) its own spec before G6.

Ideas filed 2026-12-13: #108 (`precision=` medium, high, strict, later ultra,
and `device=`), #109 (sqlearn measured against every alternative library on the
same generated data, up to 100 billion rows), #110 (hardware counters per C++
function), #111 (a whole pipeline on the GPU, Apple first, NVIDIA later, then
AMD). Later, in no order: #89 Windows (stage 3, then 4, paused; stages 1 and 2
are under Bazel since part 8; `docs/plans/2026-11-30-windows.md`; the comment on
#89 saying so is not written); #91 (a cold run compiles DuckDB twice); the long
shell bodies into script files; the tools moved out of `validation/` (Tomas,
2026-11-30, "A then C"); a sandbox around a sweep's checks (the archived ADR
0080: not to be started until he says so); the first GPU kernel (#84) needs
Metal on the runner. Ideas filed 2026-12-03: #99 (exact and fast aggregates of
sqlearn's own, `sqlearn_sum`, `sqlearn_avg`, on the CPU and GPU; his ruling:
"if gpu does not support that data type = auto fallback to cpu"; benchmarks
first, on his go-ahead); #100 (a whole pipeline in two passes, learn then
apply); #101 (NVIDIA as an optional add-on, `sqlearn[cuda]`); #102 (validation
in two layers, exact references in C++ first). DuckDB stays built from source
("then lets compile it"), by Bazel since part 5 (ADR 0093).

## Dead ends and traps

- **A test's size is its whole target's time limit on GitHub's slower
  runners** (2026-12-17, the push of #115, run 50018411565): `session_test`
  (small, 60 s) took 45 s on Linux arm64 and timed out on Linux x64 and macOS;
  `test_change_sequences` (medium, 300 s) took 174 s on Linux arm64 and timed
  out on macOS and both Windows places. `just loop` never shows it (the Mac and
  the VMs are faster). Fixed in `62855f14` (the session test medium; 50
  generated sequences by change, the 200 in the full tier's
  `test_change_sequences_slow`). Size a new test from its slowest place,
  with room.

- **The Python test runner is strict about skips both ways**
  (`engine/bazel/pytest_main.py`, 2026-12-16): a skip its target does not
  list fails, a listed skip that runs fails, an xfail is not a skip, and
  one id may not be listed under both `linux` and `macos` (then it belongs
  in `allowed_skips`). A test that skips on some places alone is written so
  it does not skip (part 2's clock-tick test calls `pytest.xfail`
  imperatively instead).
- **Linux kernels before multigrain timestamps stamp files from a coarse
  clock**: our Linux machine (6.18) gave 2000 distinct mtimes in 2000
  rewrites, GitHub's runners may not; no test assumes distinct times.

- **A `TransactionCommit` hook must not read the per-database transactions**
  (2026-12-16, #115's trial): `MetaTransaction::Commit` has freed each one
  that changed nothing before the hook runs, so `IsReadOnly()` there reads
  freed memory and every read looked like a write. Read
  `ModifiedDatabase()` in the hook and the transactions at `StatementEnd`.
- **zsh does not split a string variable into words**: `S="ssh -i k host";
  $S cmd` runs a program named the whole string (2026-12-16: it made the
  Windows VM look down, and it was reset for nothing). Use an array,
  `S=(ssh -i k host)`.

Earlier ones: `docs/agents/traps.md`. How to answer Tomas:
`docs/agents/working-with-tomas.md`: one plain answer with its reason, then one
question; no lists of options when he needs an answer; say plainly what is built
and what is only planned. Do not reopen what he has ruled.

- **GitHub rolls a new runner image out gradually** (2026-12-16, Windows
  arm64: 20261207.238.1 and 20261213.244.1 alternating): each image's
  compiler needs its own DuckDB objects, and at the old 6 GB trim bound both
  sets did not fit (`trimmed 4500 files, 4.20 GB`), so every switch
  recompiled DuckDB, 25 to 30 minutes. The bounds are doubled since (12 GB a
  place, 90 GB the cleaning, 100 GB the repository's setting). Read a place's
  `trimmed … files` line first when it slows.
- **The Windows VM resumed with its network stuck** (2026-12-16): at the
  lock screen with no address, SSH refused (exit 125); a replug of its
  adapter did not help, `prlctl reset "Windows 11"` did, SSH in 50 s. No
  sign-in exists or is needed. A run that woke the VM now resets it once
  by itself (`windows-vm-reset`, `docs/architecture/setup.md`).
- **A VM started or reset by hand stays running** (2026-12-16): a run
  suspends only a VM it woke itself, so after a manual `prlctl reset` or
  `start` no later run suspends it (it held about 8 GB of the Mac's memory
  for hours). After a manual start or reset, `prlctl suspend "Windows 11"`
  when done.
- **The skip lists are checked on GitHub alone** (again, 2026-12-16): G2's
  13 new include-what-you-use checks were missing from Linux's list, so
  `push.yml` failed on both Linux places though `just loop` passed; and a
  deep-expression test overflowed Windows x64's 1 MB main stack (DuckDB's
  Python prints by recursion), which the Windows arm64 VM did not. Read every
  place's result after a push, not the loop's alone. A third time, 2026-12-21:
  G3 Part 4's two new units. A new C++ unit joins `skipped_on_linux.txt` under
  `[change]` and `[dev]` (its `_includes_` test), and `test__bazel_runs`' count
  moves with it.
- **Two Windows threads of one stack size do not have the same stack left**
  (2026-12-21): each starts at an offset of its own (about 2 KiB apart in the
  VM), so a test that finds a limit on one thread and uses it on another fails
  near a level's edge (`test_contract_chains` on Windows x64). Probe and use it
  on one thread.
- **MSVC does not link duckdb-python's out-of-line functions**
  (`DuckDBPyConnection::Connect` unresolved, 2026-12-15; cause unproven):
  the bindings call only DuckDB core, header-inline members,
  `ConnectionLockGuard`, `DuckDBPySeam::RegisterSource` and Python-level
  calls through nanobind.
- **DuckDB's `hash()` is no content key on its own** (2026-12-16): it is
  equal for `0.0` and `-0.0`, symmetric in an interval's parts and a
  128-bit value's halves, equal for an empty and a NULL list, and follows a
  NOCASE collation; G2's key adds the text (`encode`) where it collides.
- **A subagent's background loop outlives it** (2026-12-15): Task 6's
  implementer left an `until grep …; do sleep 10; done` on a log line that
  never came, running 17½ hours after its report; ending a subagent ends none
  of its background work. The rules: `docs/agents/background-work.md`, in
  every brief; check for leftovers after each task and at the end.
- **A root lookup on the shared folder breaks git in the Linux machine** for
  about a second (virtiofs flips the files' owner): every command there runs as
  uid 501; root only in the one-off volume step, which mounts no share.
  (2026-12-11)
- **Ubuntu's snapshot service is slow** (about 100 kB/s to the machine, 500s
  and a 25-minute hang seen): an image build can take up to an hour; its apt
  steps retry. (2026-12-11)
- **`container image delete` does not refuse the image a machine was made
  from** (1.7.1; `volume delete` of a mounted volume does): the clean keeps the
  machine's image itself, and deletes none when it cannot learn it.
  (2026-12-11)
- **A subagent's `git stash` touches the stash every session shares**: tell
  implementers never to use it. (2026-12-11)
- **`_bazel.py` ignores `SQ_TOOLS`**: it uses `SQ_BAZEL` or the checkout's
  `tools/bin/bazel`, and crashes with a traceback when that is missing (a
  worktree before `bash tools/fetch.sh`); ADR 0065 says no crash reaches the
  user. (2026-12-10)
- **A loop variable named `path` in zsh overwrites `PATH`**: name it
  otherwise. (2026-12-10)
- **A cloned `tools/.pixi` is refused by `just`'s guard** (its paths name the
  other checkout): run `bash tools/fetch.sh` in the worktree, 2 s from pixi's
  shared cache. (2026-12-10)
- **`pins_test` fails on Finder's `.DS_Store` files in a submodule**
  (`engine/third_party/openblas`, 2026-12-10): remove them.
- **Another checkout must run `just clean local stale` once after pulling part
  7**: its `engine/build`, `.venvs`, `docs/_static/mathjax` and old records
  otherwise stay, untracked. (2026-12-08)
- **Windows' full tier finds what by change does not** (two tests past their
  60 s timeouts and a collection race, in part 7): run `just verify windows
  deep` when a change touches what Windows runs. (2026-12-08)
- **The site's Sphinx makes no heading anchors**: a link to
  `testing.md#when-each-tier-runs` failed `//:docs_test` on Linux (`0ef417c`);
  name the section in text. Run `just build local docs` before pushing a docs
  change with links. (2026-12-08)
- **Windows' tar reads `D:\...` as `host:path`** (`41c57ce`): `cd` into the
  folder first. (2026-12-08)
- **The locked LLVM's clang adds `xcode-select`'s SDK after our
  `-isysroot`** when `xcode-select` and `DEVELOPER_DIR` differ: `SDKROOT` is
  set on both toolchains for it. (2026-12-08)
- **A line dead-stripped from the module measures nothing of its
  dependents**: the module links with `-Wl,-dead_strip`, so a changed line of
  `parse_version.cpp` left `_duckdb.abi3.so` byte-identical. Check the map
  (`build/module/_duckdb.map`) before timing a change, and the module's digest
  after. (2026-12-07)
- **Bazel 9.3.3's `--check_tests_up_to_date` exits 1 for a test out of date
  and for a broken BUILD file alike**: run `bazel build --nobuild` over the
  same labels first (`28d200f`). It also has no `analyze-profile`: read
  `command.profile.gz` as a Chrome trace. (2026-12-07)
- **The hook checks the index, not the tree**: stage the work before proving a
  hook on it (`43bd01f`, never pushed). (2026-12-07)
- **A `continue-on-error` hides a failure on one place**: read every place's
  log, and make a step a gate as soon as it can be. (2026-12-07)
- **Each place keeps one Actions entry a ref**: since part 7 of the build loop
  no prune, a 6 GB trim, least recently used first, so both tiers' files stay;
  a failed `bazel.yml` run still saves its entry (safe: the disk cache holds
  only successful actions), a cancelled one saves nothing (ADR 0095).
  (2026-12-07, 2026-12-12)
- **A test that runs `just` passes on the Mac and fails on a fresh runner**
  when it writes where the Mac already has the folder: Bazel's sandbox makes
  the checkout's parent read-only (part 7's first push; `312d085` gives each
  test its own `SQ_CACHE`). And a skip list is checked on GitHub's runners
  alone: a new test skipped on a place must join that place's list in the
  same commit (`8f5b321`, `9ee10e7`). (2026-12-12)
- **Windows' actions run unsandboxed**, so a tool looks above its folder up to
  the execroot: give such a tool its own config (`03cdbdd`). Git's bash turns
  `/W4`-style arguments into paths: `MSYS2_ARG_CONV_EXCL` (`b8c7f73`). A
  cached MSVC link comes without its `.pdb` unless it declares one and
  `.bazelrc`'s `--remote_download_regex` fetches it. (2026-12-07)
- **A session linked to Remote Control cannot be archived** ("still has live
  work"): turn its Remote Control off first. (2026-12-08)

## Just finished

- **The docs build on Python 3.13** (2026-12-22, his "Build docs on 3.13";
  ADR 0007 amended): docutils 0.23.2 (two advisories in 0.22.4), Sphinx 9.2.0,
  myst-parser 5.2.1; the docs group on 3.13 alone, `SQ_DOCS_PYTHON` for
  `//:docs_test`, `//:site`, the docstrings check and the checks' test;
  `docs/conf.py` imports Sphinx where it is used; `uv audit` clean.

- **The clean after a merge, built, merged and run** (2026-12-21 to
  2026-12-22; ADR 0105, plan
  `docs/plans/archived/2026-12-21-clean-after-merge.md`): `just clean merged`
  merged into `main` at `48bd7572` (his "Yes, merge"), not pushed; the branch
  `clean-after-merge` kept until he says. Its first real run after `just loop`
  passed on the three (no DuckDB rebuilt), exit 0, 1.7 GB freed, the caches
  emptied by hand the day before (59.6 GB). Three minors deferred: the Windows
  put-back state after its first shut-down, the table's fixed Parallels path,
  `just.exe` killed in a VM found running; and two seen in the run: the
  retrim's PowerShell prints its progress as CLIXML, and the VM's `uv run`
  synced its `.venv` (a 43.7 MiB download).
- **Slimming the machines** (2026-12-22, his "Yes, apply them";
  `docs/questions/archived/slimming-the-machines.md`, plan archived): uv and
  pixi both kept (Bazel reads `uv.lock` alone; only pixi gives the locked
  Clang 23). Six proposals applied: the image builder deleted, the Linux pixi
  cache emptied, 21 Store apps and Copilot removed, restore points off, the
  update cache emptied and its peer downloads off, `D:` consolidated; about
  26 GB freed (`D:` 35.8 to 17.5 GB, `C:` 44.4 to 40.3). The Mac now has
  151 GiB free.

- **G3 Part 4 and #126, merged into `main` at `180395fb`** (2026-12-18 to
  2026-12-21; under "In progress" above): Tasks 1 to 7 of Part 4's plan and
  the contract plan's 14 tasks, ADR 0103, the final review (16,000
  differential chains, no wrong answer or crash) and its fix wave, G3's close.
  Checks on the branch: `just check local all`, `just validate local
  preprocessing`, `just verify local`, `just loop` (macOS 46.6 s, Linux arm64
  541.1 s, Windows arm64 308.2 s; #135's target passed). Pushed 2026-12-21:
  the first push, `f1a08792` (run 50727629663),
  was green on macOS and Windows arm64 and red on both Linux places (two
  include checks missing from the skip list, `e52aab16`, `43192163`) and on
  Windows x64 (`test_contract_chains`, a test's flaw, not the bound's,
  `d377073a`); the second, `43192163`, after `just loop` passed on all three
  (macOS 35.9 s, Linux arm64 75.9 s, Windows arm64 208.3 s), green on the five
  places (run 50731814714). #128 and #130 closed.

- **G3 Part 3, merged into `main` and pushed** (2026-12-18, his "merge all to
  main and push all"): on the branch, `just check local all`,
  `just validate local preprocessing`, `just verify local` and `just loop`
  (macOS, Linux arm64, Windows arm64) passed before the merge; after the push
  the Checks, Site and Push runs (50207692622, the five places) were green. Part
  4's plan written in full
  (`docs/plans/archived/2026-12-18-native-engine-g3-part-4.md`, his "Yes. Write
  plan."), from the code as Part 3 built it.

- **G3 Part 2, merged into `main`** (2026-12-17, `77f517e5`, his "merge all
  to main ... do NOT push"): after the merge, on `main`, `just check local
  all`, `just validate local preprocessing`, `just verify local` and `just
  loop` passed (macOS, Linux arm64, Windows arm64; the machines stopped and
  suspended after). Not pushed. Part 3's plan written
  (`docs/plans/archived/2026-12-17-native-engine-g3-part-3.md`, 9 tasks: the
  declarations and the inspection, the planner's runs, learning in runs with
  the passes reported, `sq.encode.onehot`, the imputer's indicator, the
  whole chain validated, the compositor's and the bindings' carried items,
  the close).

- **#115's trial (part 1)** (2026-12-16, on `trial-115`, deleted): every
  unproven point of the spec shown or refuted on the Mac, the Linux machine
  (ext4 and virtiofs) and the Windows VM (ReFS and NTFS); the findings in
  `docs/questions/archived/change-detection-metadata.md`, "The trial", the spec
  amended, three questions in
  `docs/questions/archived/change-detection-trial.md`. Reviewed by a fresh
  reviewer against the raw outputs (no Critical; its six Important and five
  Minor findings fixed, three by running the case). The Linux machine's service
  was started by hand and stopped after; the Windows VM woken, reset once for
  nothing (the zsh trap below), and suspended again.

- **The slow GitHub places, measured** (2026-12-16, his "do this task
  here"): macOS's 15 to 21 minutes were mostly runfiles trees made for
  every cached test and a log search walking them; the copy of the test
  logs now searches `testlogs/` alone (11.7 s to 0.2 s locally, 2.8
  minutes on the runner) and `build:ci --nobuild_runfile_links` makes a
  tree only for a test that runs. Windows arm64's 45 minutes were the image
  rollout (trap below), fixed by doubling the bounds. `sq_tree`'s copy,
  one `cp` a file, took about 9 minutes for `test_extension_tree` (1,746
  files) on Windows arm64 and 2 on x64 (run 49801158307): the copy is one
  Python process now (`engine/bazel/tree_copy.py`), and each place's Bazel
  profile is kept with its run's artifact (`profile-build.json.gz`,
  `profile-test.json.gz`) for the next look at setup, restore and save.

- **The agents' search tools at full use** (2026-12-16, his "make the best
  setup"; pushed): mdindex fixed and extended in `claude_setup`
  (`361724d` to `2af697b`, installed, its three hooks back): retries on
  dropped connections, a `qmd:` line (type, tags, `archived`) qmd can
  filter on, `sync --adopt`, the collection, folder contexts and embed per
  project, `archived_paths`, `related_exclude`, the related list bounded in
  the prompt. Here: `docs/agents/finding-things.md` and `CLAUDE.md`'s
  pointer, `.mdindex/config.json` (18 contexts, `old_python/` as history),
  the bench `docs/agents/qmd-bench.json`, `codegraph.json` without
  `old_python/` (DuckDB tried in the same graph and left out: it crowded
  sqlearn's own code out of plain questions), every doc re-tagged
  (`554e3646`). Then history left out of qmd (his "take it out"): the
  collection holds live docs alone (`archived/` folders and `old_python/`
  are for links, grep and `git log`), so no filter is needed. Measured: the
  answer in the top three for 50% of plain questions before, 57% after, and
  86% of structured ones (MRR 0.43 to 0.85).

- **The Windows VM recovers by itself** (2026-12-16, his "Yes fix it here
  after g2"): a run that woke the VM and gets no ssh answer within 60 s
  resets it once and waits up to 180 s more; one already running is never
  reset; the refusal's `Fix:` names the reset. The adapter's power
  management is "Unsupported" in Windows, so that guess is ruled out.

- **G2, the session and inputs, built and merged into `main`** (2026-12-15 to
  2026-12-16, on `g2-session`; ADR 0100; #82): Part 1 the memory group, sizes
  by DuckDB's parser, `sq.set_config` and `sq.get_config` on a C++ session, the
  estimate and check before a hand-over, the bridge's depth from the session;
  Part 2 the data keys, the string rule, in-memory inputs read in place through
  duckdb-python's registry, streams and LazyFrames copied once into
  `__sqlearn_feed`, relations and the refusals, the origin and the
  saved-source warning, the old Python deleted; spec and plans archived.
  Subagent-driven, every task reviewed, the branch reviewed whole, two fix
  waves re-reviewed; `just loop` passed on all three. Found on the way: MSVC
  does not link duckdb-python's out-of-line statics (`Connect`), so the
  bindings call only DuckDB core, header-inline members, `ConnectionLockGuard`,
  `DuckDBPySeam::RegisterSource` and Python-level calls; the research for #115
  (two stale gaps closed: reused block ids, DuckDB's hash collisions).

- **Background work ends with its task** (2026-12-15, `ebd1b0fe`, Tomas: "i
  start it when i need to use car"): `docs/agents/background-work.md` and a
  line in `CLAUDE.md`; an orphaned loop of 17½ hours stopped.

- **The caches bounded per machine, and the disk cleaned** (2026-12-15,
  Tomas: "make it 30+25+25"): `53758a89`, the Mac's cache root 30 GB (Bazel's
  disk cache 12 GiB), the Linux machine's and the Windows VM's 25 GB each
  (10 GiB); unused entries go after 7 days (`89e1efaf`). Cleaned on his word:
  Homebrew's downloads, the old rattler cache, the general uv cache,
  pre-commit's cache, an old Ubuntu image, the merged `g1-expressions` branch
  (here and on GitHub), the Mac's root trimmed 58 to 28 GB; free space 55 to
  about 109 GB. Docker's folder (an update in progress) left alone.

- **Bazel's server quits after 10 idle minutes** (2026-12-15, Tomas: "i start it
  when i need to use car"): `startup --max_idle_secs=600` in
  `.bazelrc`, not Bazel's 3 hours; ten so the disk cache's clean-up (after 5
  idle minutes) still runs. The VMs already start for a run and stop
  (Linux) or suspend (Windows) after it.

- **The weekly run's three failures, fixed** (2026-12-15, the scheduled
  Monday run 49442021989 on `8b9cc0e6`, all Phase 3b's): Python 3.14's
  forkserver on Linux made `_watch_parent` end every references worker (the
  writer now spawns them; `4f552a9b`, the test also run with forkserver
  forced); MSVC's C4723 on `refine.hpp`'s Newton step (`a13402c4`);
  `leaks_dist` listed beside `leaks_core` on the three places (`0a584b3b`).
  Proving them took four weekly runs by hand, each finding the next thing
  only the full tier sees: G1's groups out of TypeSanitizer, as `dist`
  (`6b79c6a4`), their rows in macOS's skip list (`cb4f10bd`, `6b4fb794`),
  `pins_cases_test` medium, Bazel's server stopped before the cache save
  (`05ff335f`). The full tier is green on all five places at `05ff335f`
  (weekly run 49565781267, 1 h 41 min).

- **G1, expressions and names, built** (2026-12-14 to 2026-12-15, on
  `g1-expressions`, `9f1c5676` to this commit; ADRs 0098 and 0099; #82):
  Part 1 the expression trees (`engine/src/expr`), the user errors and
  warnings, the bridge to DuckDB's Python expressions, the helpers and
  markers, the naming rule, the selectors and `sq.cols`; Part 2 the group
  methods' column reading, `sq.fn`, `sq.agg` (built-ins and user-built), the
  aggregates' validation (`just validate local agg`), the fuzzers of the
  naming rule and the selectors, the reference pages, the old G1 Python
  deleted. Subagent-driven: every task reviewed, each part reviewed whole and
  its fix wave re-reviewed; `just loop` passed on all three. Found on the way:
  a nanobind string caster missing from one binding file broke every query
  (`docs/agents/traps.md`); Linux's locked Clang refuses what Apple clang
  passes (`-Wlifetime-safety-invalidation`).

- **C++26, settled** (2026-12-14, ADR 0097, the question archived): his rule
  "If all compilers support 26 then yes"; MSVC 19.52 has no `/std:c++26`
  (only the experimental `/std:c++latest`), so C++23 stays until all three
  compilers have it; `std::mdspan` and `std::flat_map` allowed now (Apple
  clang 21 and MSVC tested; the Linux lock's libstdc++ 16.2.0). Apple clang's
  `-std=c++26` itself works; reflection and contracts do not.

- **Phase 3b, the distribution functions, built** (2026-12-13 to 2026-12-14,
  on `phase-3b-dist`, `d0c5bad` to `e820708` and this docs commit; ADR 0096):
  part 1 (Boost.Math and the normal in a `dist` group; t, chi² and F; the 28
  first SQL functions, Windows included; the exact references at 50 digits,
  #102's layer 1, with Boost.Multiprecision and Boost.Config test-only), then
  part 2 after his amendments (`logcdf`, the eighth kind; NaN refused with
  `sqlearn_nan`; the mpmath references, 76,228 values, and the 4-ULP gate with
  its Python twin on every place; the normal, t, chi² and F each brought to the
  bar in sqlearn's own code, the open lists from 9,319 and 696 entries to
  none; his two ruled corners; the FLOAT overloads and float32 kernels; the
  fuzzing, which found F's NaN near the mean at degrees of freedom past 1e100;
  the benchmark written). Every task reviewed, its fixes re-reviewed.

- **The weekly run on `main`, by hand** (2026-12-12, on his word, run
  49000026533): green on every job: the vulnerabilities, the full tier on
  Linux x64 (19.8 minutes), Linux arm64 (16.2), Windows x64 (15.3), Windows
  arm64 (28.2) and macOS (2 hours 25 minutes, its skip list fixed by
  `9ee10e7` now passing). The cleaning left `main`'s five entries alone (0.66
  to 1.24 GB), the deleted branch's gone.

- **Part 7 of the build loop, GitHub on each push** (2026-12-12, merged at
  `e427680`, plan archived, ADR 0095): `push.yml` on the five places on every
  branch push, the weekly full tier on the five, one cleaning a caller, the
  cleaner's new rules, the prune become a 6 GB trim; run on GitHub (warm Linux
  x64 about 7 to 8 minutes against 10; a by-change run after the full tier
  warm); three gaps of parts 1 to 6 found and fixed. With it the build loop is
  done: spec and index plan archived. Subagent-driven; every task reviewed, the
  branch reviewed whole, its fix wave re-reviewed.

- **Part 6 of the build loop, `just loop` and the hooks** (2026-12-12, on
  `build-loop-part-6`, merged at `51de88a`, plan archived, ADR
  0094): the record of passes, the Mac's stages, the key and its record, the
  machines' entries, the loop driving Linux then Windows, the pre-commit hook
  trusting a macOS pass, the pre-push hook checking each pushed tip on all
  three, the docs. Subagent-driven; every task reviewed (fix rounds on tasks 2
  and 6), the branch reviewed whole and its fix wave re-reviewed clean. The
  first real run found `_loop` importing `fcntl` on Windows, fixed with a test.

- **Part 5 of the build loop, DuckDB built by Bazel** (2026-12-11 to 2026-12-12,
  merged at `9de02e5`, plan archived, ADR 0093): DuckDB, its four extensions,
  duckdb-python, nanobind and the SQL runner compiled by Bazel in CMake's unity
  groups with DuckDB's own flags; the CMake step, ccache and its stores gone;
  the version-bump check. A comment edit in the pins, `flags.bzl` or the Python
  packages rebuilds nothing of DuckDB; warm 2.6 s (Mac), 21 s (Linux), 25 s
  (Windows). Every task reviewed, the branch reviewed in four slices, its fixes
  re-reviewed.

- **Part 4 of the build loop, Windows arm64 in Parallels** (2026-12-11, merged
  at `f3edcf0`, plan archived): `just <task> windows-vm <types>` over SSH (the
  snapshot pushed into `refs/sqlearn/run`, Bazel on the Dev Drive `D:`, the VM
  suspended after), `just clean windows-vm` and `just clean linux-vm`, the
  weekly compaction of a stopped VM, ADR 0092. Pass mark met: `just test
  windows-vm engine python sql`, 155 passed, 0 failed, 43 s warm. The setup,
  the probe and the first runs were done partly by a terminal session he ran;
  audited, its leftovers cleaned on his word. Subagent-driven; every task
  reviewed, the whole branch reviewed and its fixes re-reviewed.

- **Part 3 of the build loop, Linux arm64 on the Mac** (2026-12-10 to
  2026-12-11, merged at `a463de8`, plan archived `5d708bd`): Apple's `container`
  1.7.1 (Lima not needed), the machine `sqlearn-linux` (Ubuntu 24.04 by digest,
  6 cores, 8 GB) sharing the checkout at its own path with four overlay volumes
  and a cache volume at the Mac's cache root path; `just <task> linux-vm
  <types>` (the lock `~/Library/Caches/sqlearn-linux.lock`, the machine stopped
  whatever ends the run, exit 125 for a dead machine, 130 and 128+n for
  signals, `dry=yes` starts nothing, `fetch.sh` before every command, `build`
  only for `engine`, `module`, `docs`); the daily clean of its volumes and old
  images; ADR 0091. Pass mark met: `just test linux-vm engine python sql` 27 s,
  19 s warm; one line of `error.cpp` 21 s; up to 6 GB while building, none once
  stopped. Downloaded and installed on his word ("can you do all for me?"):
  `container`'s package (he ran the install), its kernel, Ubuntu's image, its
  packages, uv and just, the locked tools for linux-aarch64.
- **Part 2 of the build loop, the never-cached tests** (2026-12-10, merged at
  `91c384c`, plan archived): the external tests declare what they read
  (`//:checked_paths`, the hooks' mode check in `checks_cover_test`,
  `test__bazel` split), `pins_test` at push time (`.githooks/pre-push`, tag
  `push`), `test__command` in 2 shards, the commit messages linted in parallel.
  `just verify local` with nothing changed a median 9.4 s (from 41.6 s); the
  sweep passed in 29 minutes with no missed rerun (`d61065b`).
- **Part 1 of the build loop, the cache folder** (2026-12-10, `a2ba035` to
  this merge): `sqlearn_cache` beside the main checkout (`SQ_CACHE`), with
  Bazel's three stores, uv's and pixi's caches and DuckDB's ccaches; the Bazel
  wrapper and `.bazelrc.cache`; the workflows' `SQ_CACHE`; the daily clean to
  its bounds; the tools kept in each checkout (pixi allows no other place). Each
  task reviewed, then the whole branch, its fixes re-reviewed. `just verify
  local` 32.3 s against 31.9 s before (under more load); a new worktree's
  engine tests 37 s with no compile. The old `~/.cache/sqlearn` removed on his
  word.
- **The docs after the move** (2026-12-08): four specs (`foundation`,
  `justfile`, `native-engine-phase-1`, `library-exploration`) and three
  questions (`justfile-restructuring-guide`, `sqlearn-complete-setup`,
  `caches-what-works-and-what-fails`) archived, each with a line saying why,
  their links fixed; this file cut to what is open, its older traps moved to
  `docs/agents/traps.md`.
- **The clean-up after the move** (2026-12-08, on his word): here,
  `just clean local stale`, `uv cache prune` (20.6 GiB), the Bazel
  prototype's output base `~/Library/Caches/bazel` (2.8 GB) and the old CMake
  build's ccache `~/Library/Caches/ccache` (4.4 GB) removed, 94 to 121 GiB
  free; the stores of the stores page kept. On GitHub, `bazel-part-7`'s five
  cache entries (3.4 GB) deleted, and `main`'s 13 old layers by `bazel.yml`'s
  cleaning at the merge. Every branch but `main` deleted, here and on GitHub:
  the merged ones once each was proved an ancestor of `main`, then the four
  unmerged (`locked-linux`, `pixi-probe`, `tools-in-records`,
  `claude/bazel-prototype-266e9b`), whose work landed by other commits or, for
  the prototype, whose report is in `docs/questions/archived/` (Tomas: "ok,
  clean up"). The part sessions archived.
- **The move to Bazel (#106, ADR 0090), done** (2026-12-03 to 2026-12-08,
  parts 0 to 8, merged at `6e27a64`, #106 closed). Part 7, the cut-over, on
  his word of 2026-12-05 by a nested session with Opus subagents, 22 tasks,
  each reviewed and fixed; task 9's checkpoint missed 30 s (41.2 s) and
  stopped the part until he raised the mark to 45 s (2026-12-08). The pass
  mark, met every line: no CMake file of ours but DuckDB's step's project and
  OpenBLAS's build; `uv sync` compiles nothing; `just build local module`
  puts Bazel's module into `.venv`; `just verify local` a median 37.7 s
  against 45 s after one line of a C++ test file, 98.8 s against 3 minutes
  after one live line of core's `error.cpp` (17.4 minutes before the move);
  every inventory §5 property a label or a line under "Properties retired".
  The whole branch reviewed in four slices (0 Critical, 1 Important, uv's
  wheels never trimmed; 13 items fixed, the re-review clean). No `sqlearn_*`
  function's answer changed in part 7; part 8 found and fixed eigh's unsorted
  eigenvalues (above). Everything else, part by part: the archived index
  plan.
