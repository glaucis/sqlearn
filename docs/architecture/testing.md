---
type: architecture
tags: [testing, pytest, coverage, hooks, tiers, checks]
summary: "Explains how tests are written, split into fast and slow tiers, how each check finds what changed and keeps its records, selecting by group (the manifest, the fingerprints, the Python sets, the audit, the benchmarks due), the validation runners' records, the hook tests, and coverage reporting."
related: [docs/architecture/layout.md, docs/architecture/validation.md, docs/specs/selection-by-group.md, pyproject.toml, validation/_checks.py, validation/_ctest.py, validation/_groups.py, validation/_pytest_sets.py, validation/_record.py, validation/_audit.py, validation/_bench.py, validation/tests.json, engine/cmake/groups.cmake, engine/.clang-format, ".gersemirc"]
mdindex: [type=4ca303]
---
# Testing

How the tests are written and run. The settings are in `pyproject.toml`.

## Writing a test

- **One docstring per test**, one line saying what it checks and why. ruff
  holds every test to one; its form is otherwise free.
- **No annotations.** ruff's `ANN` rules apply to `src/` only.
- **No numpydoc validation.** `just check-docstrings` reads `src/`, not
  `tests/`.
- **pydoclint checks `src/` only.** `just check-docstring-args` (part of
  `just check` and `just docstrings`) compares each docstring under `src/` with
  its signature: every argument written, a Returns section where the function
  returns. Types are written in the docstring, numpydoc's own style, so the
  recipe lets code DOC111 pass (no option drops it) and fails on any other. Its
  options are in `[tool.pydoclint]`.
- Warnings are errors (`filterwarnings = ["error"]`), so a deprecation is found
  the day it appears.

Where a test goes is in [the layout](layout.md): `tests/` mirrors the root.

## Two tiers

A test marked `slow` is the larger-than-memory tier. A plain `pytest` run
deselects it (`-m "not slow"`), and `--strict-markers` rejects a marker that is
not declared.

| Recipe | What it runs |
|---|---|
| `just test` | the tests, when what they read changed since a passed run: a parallel pass, the `serial` ones alone, the slow tier alone, then the hook tests in parallel; without coverage |
| `just test-all` | every test, the slow ones included, with coverage and the floor, on one core |
| `just test-python-versions` | the tests, slow ones included, in three passes on each Python in the matrix; the floor's run adds the hook tests, coverage and the floor's gate |
| `just test-hooks` | the hook tests alone |

`just test` is every agent's to run before a commit; `just done` is the check
before work is done, and `just verify` is the release tier.

| When | Recipe |
|---|---|
| A commit | the pre-commit hook: `just pre-commit` over the files committed |
| A push | none: a push runs no suite |
| A merge to `main` | the pre-merge-commit hook runs what the pre-commit hook runs; `just done` on `main` runs nothing for a tree that passed |
| Work is done | `just done`: `check-lockfile` (first: a stale lock exits at once, even for a passed tree), `check-no-devdata`, then each check on what changed (`format`, `lint`, `links`, `docstrings`, `types`, `tidy`, `test`, `sql`, `validate`, `docs`), then the tree is remembered |
| A release | `just verify` on this Mac: the same two, each check with `just full` (`validate` as `validate-all`), `audit-groups`, `check-licences` and `test-python-versions` (`verify-checks`: `test` is the C++ groups' tests there, `just test-engine-changed dev --all`, since the Python tests run once, in the floor's run of `test-python-versions`, with the hook tests and coverage), then the C++ tools in full (`sanitize`, `leaks-engine`, `fuzz 60`, `coverage-engine`: `verify-engine`) and `mutate-engine` (`verify-mutate`), by hand before `1.0.0`. The release workflow, `.github/workflows/release-tier.yml`, started by hand from the Actions tab, runs those three parts as macOS jobs, `just verify-linux` on Linux x86_64 and arm64, CodeQL, and builds each platform's wheel and linker map; given a `vX.Y.0` tag, it attaches them to a GitHub Release. Its jobs restore the build cache by its exact hash (`just cache-hash`) and save it last, a failed job's too (`.github/actions/save-cache`; [the stores](stores.md), "The build caches"); `tests/checks/test_workflows.py` holds the key's form, the paths and the save rule |

`just verify` writes no record of the `test` task or of the Python sets (its
`test` is the C++ groups' tests, and the Python tests run in
`test-python-versions`), so the first `just done` after a verify and a commit
runs the `test` task against the records of the last `just test`, not the
verify's.

`just done` remembers each tree that passed in `sqlearn-passed`, in the git
common directory (the 50 newest, shared by worktrees), with the place it passed
in: `just place`, a hash of the Python, the platform and the machine, as each
task's digest starts with. The same tree after an OS update, on a new Python or
on another machine runs again. Only a tree with nothing uncommitted counts, so a
fast-forward or a `--no-ff` merge of a passed tree runs nothing,
`check-lockfile` aside: it runs first even for a passed tree, since finding the
tree reads `just place`, which runs uv. Markdown is an input like any file
(`format`, `lint` and `docs` read it): edited and not committed, it leaves no
checkable tree, and `just done` runs; each task still skips what its records
show passed, so that costs seconds. `just done` runs every check even when one
fails, as a task runs every step, so one failure hides no other's findings; it
exits with the first failure's code, and nothing is remembered.

`just checkable-tree` ignores only the files the checks write:
`validation/**/*.results.json`, `validation/tests.json` and
`validation/environment.json`. They are outputs of `validate` and `test`, not
inputs, so a run that rewrites them leaves the tree it checked still HEAD's.

### When `just test` runs

`just test` runs the tests when anything they read changed since a passed run,
and nothing otherwise; `just full test` runs them whatever the record says.
What they read, and how a change is found, is in
"How each check finds what changed", below.

### The passes

`just test` runs four passes: every fast test on all cores (`-n auto`), the
tests marked `serial` alone without xdist (`-p no:xdist`), the slow tier
alone, and the hook tests in parallel. A test marked `@pytest.mark.serial`
fails beside other tests; its docstring says why, in one line (a wall-clock
ratio, a memory probe). The marker is never a way to hide a bug: a test that
fails in parallel is first understood, and fixed when its cause is shared
state (a fixed path becomes `tmp_path`, a learned store is cleared). Only the
serial pass may select nothing (pytest's exit 5): today no test is marked, so
the serial pass always collects nothing, and it is kept for a test that must
run alone; an empty fast, slow or hook pass is a broken marker or path, so it
fails.

### The worker count

`-n auto` starts one worker per core (8 on the M-series machine measured).
One full parallel run of the fast suite peaked at 4.6 GB resident summed over
the pytest process and its workers, on a machine with 16 GB: under half of
physical memory, so the count stays `auto`. It was measured by sampling `ps
-axo rss,command` every second for the processes running from the project's
`.venv` and taking the largest sum, because macOS's `/usr/bin/time -l`
reports the parent's peak only. Rerun the measurement when the suite grows
a large fixture; cap `-n` at a fixed number if the peak passes half of
memory.

### `validation/tests.json`

The `validation._tests_report` plugin, loaded by every pass of the sets and by
the floor's run of `just test-python-versions` (`--suite --report`), writes
`validation/tests.json` and merges rather than rewrites. A file collected in
the run has its entries rebuilt from its collected tests: a test that ran
takes its new outcome, a test collected but deselected (`-k`, `-m`)
keeps its old one, and a test no longer in its file is dropped. The entries
of a file not collected stay unless the file is gone. Under xdist the
controller writes, from the reports and from the lists the workers sent, so a
parallel run writes the same bytes as a serial one.

## How each check finds what changed

Each check is a task in `validation/_checks.py` (`TASKS`), run by
`just <task>`. Before it runs, the task takes a digest of its inputs and
settings; when it passes, it records that digest. The next run skips what a
passed run already checked.

| Task | Its inputs | Runs on |
|---|---|---|
| `format` | every `*.py`, `*.pyi`, `*.md`, `*.cpp`, `*.hpp`, `CMakeLists.txt` and `*.cmake` file (none of the submodules') | each changed file: `ruff format --check`, `rumdl fmt --check`, `clang-format --dry-run -Werror` (C++), `gersemi --check` (CMake) |
| `lint` | every file | each changed file: `ruff check` (Python), `typos` (every file), `rumdl check` (Markdown) |
| `links` | every `*.md` file and `tests/docs/test_links.py` | the whole tree: `pytest tests/docs/test_links.py`, every relative link and `related:` path names a file |
| `docstrings` | the Python files under `src/` | each changed file: `numpydoc lint`, `just check-docstring-args` |
| `types` | every `*.py` and `*.pyi` file | the whole program: `ty check`, then `mypy` |
| `test` | the C++ groups' own identities, then each Python set's (see "Selecting by group", below) | the C++ groups whose program changed, then each Python set whose identity has no passed record |
| `sql` | `engine/extension/test/` whole (the `.test`, `.test_slow` and `.test_coverage` files and any data file beside them), the extension's CMake files and config, `engine/sqllogic/`, `validation/_ctest.py`, the module's shared fingerprint and `core`'s; the compiler's and the SDK's versions | the extension's SQL tests: `just test-sql` (below) |
| `tidy` | our C++ (`engine/src/`, `engine/tests/`, `engine/bench/`, `engine/extension/`), `engine/cmake/`, the CMake files and presets, `engine/.clang-tidy`, `engine/src/raw/.clang-tidy`, `engine/iwyu.imp`, `validation/_tidy.py`, `validation/_layering.py`, `validation/_groups.py`, the submodules' commits | the whole engine: `just tidy-engine` (clang-tidy with the static analyser), the layering check (`validation/_layering.py`, below), `just iwyu-engine` (include-what-you-use), `just headers-alone` (each header under `engine/src/` compiled alone with Homebrew LLVM, the bindings' too, against the include directories and definitions the wheel gives them) |
| `docs` | `docs/`, `src/`, the module's shared fingerprint and every group's | the whole site: `just build-docs` |
| `validate` | each runner's imported modules, `uv.lock`, its groups' fingerprints and the shared part | each changed runner, by its own records (below) |

Every task also reads the settings: `pyproject.toml`, `uv.lock`,
`.python-version` and the `justfile`, and each tool's own configuration file at
any depth (`pyproject.toml`, `ruff.toml`, `.ruff.toml`, `typos.toml`,
`_typos.toml`, `.typos.toml`, `rumdl.toml`, `.rumdl.toml`, `mypy.ini`,
`.mypy.ini`, `ty.toml`), so one added reruns every file it governs. `format`
also reads `engine/.clang-format` and `.gersemirc`. `docs`, `types` and
`docstrings` read what the built module comes from through its fingerprints
(next section), not through the text of `engine/`: the doctests run on the
module and ty and mypy read its stubs, so a change that alters the module reruns
them, and a comment or a CMake comment does not. `docs`, `types` and
`docstrings` take the module's whole identity (the shared part and every group);
`sql` takes the shared part and `core`'s. This is `Task.module` in
`validation/_checks.py`. A check records no pass when the module's fingerprints
moved while it ran. A check that cannot find a program it runs, or reads a
corrupt output, names it with a `Fix:` line, not a traceback. A tool from
Homebrew, not `uv.lock` (clang-format, clang-tidy, include-what-you-use, and the
SDK), counts by its version: an upgrade reruns all of the tasks that use it.

- **Per file** (`format`, `lint`, `links`, `docstrings`): a file is checked
  again unless a kept record passed it, with the same digest, under today's
  settings. A change to the settings checks every file. `lint` also counts which
  Python files exist, since ruff's import sorting depends on it: a Python file
  added or removed reruns every `lint` step on every file, the Markdown and the
  spelling included.
- **Whole** (`links`, `types`, `tidy`, `docs`): the task runs all of it when its
  digest matches no kept record, and nothing otherwise. Its record also keeps
  each input file's digest, which only `just affected` reads.
- **By group** (`test`, `validate`): each C++ group, Python set and runner has
  its own identity and record, and only those whose identity has no passed
  record run (see "Selecting by group").
- Every step runs even when one before it fails, so one tool's failure hides
  no other's findings. A run that fails records nothing, so the next run
  checks the same again.

**What a digest covers.** Each file's path, its executable bit and its bytes,
for the tracked files and the untracked ones git does not ignore. A deleted
file drops out, which changes the digest; a new one adds to it. The place a
task runs in leads every digest: the Python version, the platform and the
machine, so another Python reruns every task. The checks' own outputs
(`validation/tests.json`, `validation/environment.json`,
`validation/**/*.results.json`) are never inputs. The digest is taken before
the run and only that one is recorded, and only when the inputs are the same
after the run: a file edited while a check runs is checked again.

**The records** live in `sqlearn-checks/` in git's common directory (`git
rev-parse --git-common-dir`), one JSON file per task holding its 20 newest.
Every worktree shares them. Two worktrees recording at once can lose a record,
which costs a rerun, never a skip; a file that cannot be read counts as
absent. Deleting the directory makes the next run of each task check
everything.

**`just affected`** (`validation/_affected.py`) prints, for each check,
whether `just done` would run it (`runs` or `unchanged`), then each reason
indented, and runs no check and writes no record. The reasons: `never passed
here` (no record of the task), `its settings, tools or the C++ module
changed` (no record under today's settings), or one `<path>: added`,
`changed` or `removed` per file. A per-file task names the files it would
check; a whole task names the files that differ from its newest record under
today's settings, or says `its inputs changed` when none does (a record from
before whole tasks kept their files, or a submodule's commit moved). `test`
is one line per C++ label and per Python set (`test: core`, `test: tooling`),
from their own records: it builds the `dev` preset to know each program's
bytes, but runs no test. `validate` is not covered, and the instant checks
(`check-lockfile`, `check-no-devdata`), which always run, are not listed.
`sql: runs` can overreport: `just test-sql`'s own records for sqllogic decide
afterwards whether its tests run. What the checks print on the way goes to
standard error, so standard output holds only the verdicts. Like `just done`,
it runs `just compiler-stamp` first, as `just test` and `just full` do.

**`just full <task>`** runs one task all through, whatever its records say,
and records the pass. `just full validate` is `just validate-all`. `just
verify` runs every task this way.

**`just sweep`** (`validation/_sweep.py`) catches a missed rerun: it takes
`just affected`'s verdicts first, then runs `just full <task>` for every task of
the table, in its order, every one even when another fails (minutes to an hour;
no benchmark). `validate`, with no runner today, and the instant checks, which
always run, are not part of it. A task the verdicts called unchanged that fails
in full is a missed rerun: the sweep names it and exits 1, its `Fix:` line
saying to run `just affected`, find the input the check reads but does not
declare, and add it. `test` is compared unit by unit: when it fails in full,
the sweep asks the C++ labels' and the Python sets' records again, and each
`test: <label>` or `test: <set>` the verdicts called unchanged that is now due
failed in full (a failed unit is forgotten from the records), so it is named
as a missed rerun, `test: <unit>`, with the same `Fix:` line. When no unit is
named but the verdicts called every unit unchanged, `test` is the missed rerun;
with no `test: ...` verdict, `test` counts as running. When only checks the
verdicts said would run fail, the sweep exits with the first one's code and
names no missed rerun. Like `just done`, it runs `just compiler-stamp` first.
A pass is saved as `sweep.json` (`{"tree": ..., "date": ...}`, written to a
temporary file and moved into place) in `sqlearn-checks/`. Its tree is read
before the checks run: `just checkable-tree`'s, or HEAD's when the tree is
uncommitted, which the sweep says. Its cadence is `CADENCE_DAYS`, 7 days
(Tomas, 2026-11-28). When the last sweep is older, or none passed, `just done`
prints `just sweep-stale`'s warning, ending `Fix: run just sweep`, before
anything else, even before the shortcut of an already passed tree. The warning
changes neither what runs nor the exit code.

**`validate`** is not in the table of `validation/_checks.py`: it keeps a
record for each runner (the validation runners, below).

**The C++ groups.** The `test` task's first step, `just test-engine-changed
dev` (`validation/_ctest.py`), builds the `dev` preset (Ninja rebuilds only
what changed) and runs, with `ctest -L ^<group>$`, each group whose identity
no kept record passed, printing `<group>: unchanged since a passed run` for
the rest. Each CTest label is one unit: a group's (its program `test_<group>`)
or `must_not_compile`, which every must-not-compile test carries.

A group's identity is the hash of:

- its program's bytes. Ninja relinks a program only when one of its objects
  changed, and `sq_stable_link` (`engine/cmake/groups.cmake`) sets
  `ZERO_AR_DATE` for the link on macOS, so a relink of the same objects gives
  the same bytes (Apple's linker otherwise writes each object's modification
  time into the debug map). A test program links its group and the groups
  it `DEPENDS` on as static archives (`sq_add_group`), so it holds only the
  objects it uses: an edit reruns only the programs whose bytes change, and
  an edit of a `core` object `raw` does not use leaves `test_raw` alone. The
  module still holds every group's objects (`sq_add_to_module`);
- the bytes of each shared library the program loads outside the system's
  (`/usr/lib/`, `/System/`, `/lib/`): the sanitizers' runtime, another libc++,
  a library of the build, found with `otool` on macOS, an `@rpath/` name
  through the run paths of the whole chain that loaded it as dyld searches
  them (its own, then each loader's, back to the program's), and `ldd`
  elsewhere;
- the files the tests read at run time: `sq_add_group`'s `DATA` (CTest's
  `REQUIRED_FILES`, through `sq_test_data`), each named, since a directory
  is refused with a `Fix:` line (its bytes would be none of its files');
- its CTest entry (command, properties);
- the place: the checks' place; the compiler as it is now (the path the build
  was configured with, its `--version`, the bytes of the real compiler behind
  it, through `xcrun` for `/usr/bin/c++`, and on macOS of the linker); and the
  variables that change what a test checks, `ASAN_`, `UBSAN_`, `LSAN_`, `TSAN_`,
  `TYSAN_`, `MSAN_`, `RC_` and `CATCH_` ones. A compiler updated in place since
  the build was configured (an Xcode or Command Line Tools update,
  `brew upgrade llvm`) also configures the build afresh, since CMake would not
  look again.

A must-not-compile test has no program: its identity is the compile commands
of the target it builds (from `compile_commands.json`) and the bytes of every
file the compiler reads for them, as its own `-M` lists them (the source and
each header, however found), and of any response file. Ninja keeps no
dependency record of a compile that fails, so the compiler's list is used.

The records are `ctest-<preset>.json` in `sqlearn-checks/`, under the same
rules as the tasks'. A run records the groups that passed in it or were found
unchanged, never a group that failed; a group that fails also takes its
identity out of every kept record, `--all` included, so a failure just seen is
never skipped next time. A build that fails runs and records nothing. A test
with no label is refused with a `Fix:` line, since no group would run it, and
so is a test with no `TIMEOUT`: every test gets 300 s (`sq_test_timeout`,
`engine/cmake/groups.cmake`), so a hang fails in minutes. The
step runs even when the `test` task is unchanged since a passed run, before it
prints so: what its records name and no input of the task does (the compiler,
the environment) still reruns a group. `just full test` passes `--all`, which
runs every group.

**The SQL tests.** Each SQL function of the `sqlearn` extension has its
sqllogictest file in `engine/extension/test/sql/` (ADR 0065), run by DuckDB's
own runner, which exists only in its `unittest` program. The `sqllogic` preset
(`engine/sqllogic/`) builds DuckDB's own tree, not duckdb-python, with
`BUILD_UNITTESTS`, `core_functions` and the extension linked in, and the
extension's `LOAD_TESTS`; our warnings reach our sources alone. The first build
takes minutes; later ones rebuild what changed. Its one CTest test, `sqllogic`
with the label `sql`, runs every `.test`, `.test_slow` and `.test_coverage` file
there, at any depth, and none of DuckDB's suite; `--require sqlearn` fails a
file whose `require sqlearn` would otherwise skip it, and a pattern matching no
file fails. `just test-sql` runs it through `validation._ctest`, which reruns
the label when the `unittest` program, the library it loads or one of those
files (each a required file, `engine/cmake/sql_tests.cmake`) changed since it
passed; a file a test reads at run time must be added to the test's required
files too. The default of `autoinstall_known_extensions` is not checked there:
the runner presets it, so it is tested on the wheel
(`tests/engine/test_extension.py`). The `sql` task runs `just test-sql` when its
inputs changed, so `just done` reaches it after any change to the extension;
`just test` does not build it.

**An extension the user installs.** sqlearn's DuckDB downloads none, but one
the user installs from a file works (ADR 0061).
`tests/engine/test_extension.py` builds one as a user would:
`tests/engine/data/answer.c`, one SQL function on DuckDB's C extension API
(which hands it DuckDB's functions at load, so it links nothing of DuckDB's),
compiled with `cc` and given DuckDB's metadata footer
(`scripts/append_metadata.cmake`). It installs and loads with
`allow_unsigned_extensions`, and by default `INSTALL` refuses it. Not tested:
an extension DuckDB signed (its repository's files), since getting one needs
a download; a C++ extension, which links DuckDB's symbols, hidden inside
`_duckdb`.

**Fuzzing.** `just fuzz [seconds]` (60 by default) builds the `fuzzing`
preset (Homebrew LLVM, since Apple clang has no libFuzzer runtime; libFuzzer
with AddressSanitizer and UndefinedBehaviorSanitizer) and runs each target
(`engine/fuzz/`; today the version parser's) for that long on a scratch copy of
its corpus, then merges the inputs that found new coverage into
`engine/fuzz/corpus/<target>/` (`-merge=1`). The scratch copy leaves out any
`crash-*`, `leak-*`, `oom-*` or `timeout-*` file kept there, and libFuzzer
writes a failing input under a scratch prefix (`-artifact_prefix`), so the
recipe sees this run's failures alone. A failure copies its input into the
corpus directory, names it and fails the recipe; the replay then runs it in
every `dev` run. The leak check is off in the fuzz
run: libFuzzer's own thread is reported as a leak at exit. The target's
property is on the version, not the text: a text that parses must parse again
after `format`, to an equal version. Every `dev` run replays the corpus
(`replay_parse_version`, label `core`, built in every preset without
libFuzzer), with each corpus file an argument and a required file of the test,
so a new file or a change to the parser reruns the `core` group. The target's
source compiles in every preset, so clang-tidy checks it. The 1 MiB string of
digits seed is built inside the replay, not kept as a file. The corpus has a
cap (`validation/_fuzz.py`): libFuzzer makes no input longer than 4,096 bytes
(`-max_len`, on the run and the merge), and after its merge each target's
corpus may hold at most 500 files and 1 MiB, or the recipe fails with the
fix, a merge into an empty directory that keeps only the inputs adding
coverage. The repository keeps every corpus file in its history, each `dev`
run replays them all, and the replay takes each on its command line.

**The sanitizers.** `just sanitize` runs `validation._ctest` with `--all` on
each sanitizer preset: `dev` (AddressSanitizer and UndefinedBehaviorSanitizer,
Apple clang), `tsan` (ThreadSanitizer, Apple clang), `lsan` (LeakSanitizer) and
`tysan` (TypeSanitizer), the last two with Homebrew LLVM, since Apple clang has
neither on Apple silicon. Each builds our groups alone (`SQ_ENGINE_ONLY`) with
its sanitizer on every target, the test libraries included, and runs every
group's tests under it; every preset runs, a failing one included. A finding
fails the program: `-fno-sanitize-recover=all`, and `halt_on_error=1` in
`TSAN_OPTIONS` and `TYSAN_OPTIONS` (TypeSanitizer goes on otherwise). Most
sanitizers stop it at the fault; LeakSanitizer looks at exit and fails it then.
Under `tsan` the crash group runs with the Catch2 filter `~[signals]`:
ThreadSanitizer intercepts signals and delivers them late, so the cases tagged
`[signals]`, which test how the handler chains a signal (delivery, masks,
`SA_NODEFER`, `SA_RESETHAND`, re-entry), cannot be trusted under it; the rest of
the group runs. Under `tysan` the crash group is left out: TypeSanitizer
cannot see the kernel's writes of siginfo and ucontext, and every crash case
reads them, so its findings there are the tool's limit, not our code's
(`tests/engine/test_sanitizers.py` pins that no other group is left out). The
group still runs under `dev`, `tsan`, `lsan`, `llvm-dev` and the ordinary
presets. Under `tysan` cpptrace is also built without `-fsanitize=type`
(`engine/cmake/cpptrace.cmake`): TypeSanitizer is experimental, and it finds
strict aliasing broken inside cpptrace's own `string_view`, third-party code;
our code stays instrumented. `llvm-dev` also turns on AddressSanitizer's leak
check (`ASAN_OPTIONS=detect_leaks=1`), which Apple's runtime refuses. These
options come before any the user exported (CTest's `ENVIRONMENT_MODIFICATION`,
`string_prepend`): the sanitizers read options left to right, so the user's win,
and a group's identity hashes both the test's property and the user's variable.
Each preset has a canary per sanitizer it carries (`engine/tests/canary/`, label
`canary`): a program holding the one fault that sanitizer finds (a heap
overflow, a signed overflow, a data race, a leak, a type-punned store). Its test
passes only when the program failed and its output holds the sanitizer's report
(`expect_finding.cmake`), so a sanitizer that is off, lets a finding pass, or a
crash of another kind fails it. The canaries break the rules on purpose, so
clang-tidy leaves them out.

**TypeSanitizer's hook on macOS.** TypeSanitizer keeps the type last stored at
each address and forgets a block's types when an allocation function it hooks
hands the block out. On macOS its runtime (Homebrew LLVM 23.1.6) hooks `malloc`,
`calloc`, `realloc`, `valloc` and `posix_memalign` but not `aligned_alloc`,
which libc++abi takes every exception's memory from. So a thrown object built
where a freed object of another type was is reported as an aliasing violation,
which it is not: `test_core` failed about 1 run in 6 that way (#87). On macOS
the `tysan` flavour therefore builds a small library,
`engine/tests/tysan/aligned_alloc_hook.cpp`, that hooks `aligned_alloc` as the
runtime hooks the others (the real `aligned_alloc`, then
`__tysan_set_type_unknown`), and `sq_target_flavor` links it into every program
of the flavour (`SQ_TYSAN_HOOK`, `engine/cmake/hardening.cmake`). It has to be
a library: dyld ignores the interposing table of the program itself. No other
flavour and no wheel has it. Two tests under the label `tysan_hook` run one
program that throws one exception type after another of the same size:
`tysan_hook.exceptions` passes when the program, with the hook, gives no
report; `tysan_hook.needed` passes only while the same program without the hook
is still failed by TypeSanitizer (`expect_gap.cmake`). The day LLVM hooks
`aligned_alloc` itself, `tysan_hook.needed` fails and says to delete the hook.
Only the `tysan` flavour compiles `engine/tests/tysan/`, so clang-tidy, which
reads other builds, leaves it out.

**The leak check of the release build.** `just leaks-engine` builds the
`release` preset (Apple clang) and runs each group's test program alone, then
under macOS's `leaks --atExit`, which reports memory no pointer reaches when
the program ends; a failing program (its output shown), any leak, or a build
that lists no `test_*` program fails it. `test_crash` is left
out: its forked children hang under `leaks` until their alarm ends them, so
its leaks are LeakSanitizer's (`lsan`). A test pins that it alone is out.
`just verify` runs it after `just sanitize`.

**nanobind's leak report.** nanobind reports, at exit, the instances of the
types it binds that are still alive. `engine/src/bindings` binds no type of
its own yet (no `nb::class_`, `nb::enum_` or `nb::exception`), so there is
nothing of sqlearn's for it to report, and duckdb-python's Release build
silences the report for the domain they share.
`tests/engine/test_bound_types.py` fails once a type is bound, with a `Fix:`
line: add a leak check for it then.

**The C++ coverage.** `just coverage-engine` builds the `coverage` preset
(Homebrew LLVM, so its `llvm-profdata` and `llvm-cov` read the profiles its
clang writes; `-O0`, `-fprofile-instr-generate -fcoverage-mapping` on our
targets), runs every CTest test of it into a fresh profile directory, and
prints llvm-cov's report of `engine/src/`: lines, regions, functions and
branches, per file and in total (`validation/_coverage.py`). It fails below
95 % of lines, the Python package's floor; regions and branches are printed,
not gated. The report reads `engine/src/` alone, so tests, fuzz targets,
benchmarks and third-party code are never in it, and leaves out
`engine/src/bindings/`, which is built only in the wheel and runs from
Python, uninstrumented. A `.cpp` of `engine/src/` that no test program
compiles fails it too, named with a `Fix:` line, since its lines would be in
no total. Below the floor, the fix is the missing tests; a line left out
needs a comment saying why no test can reach it.

**The crash handler's tests.** The `crash` group
(`engine/tests/crash/test_handler.cpp`) crashes forked children, each under
`alarm(20)`, so a child that hangs (a fault inside a handler with its signal
blocked hangs on macOS) dies by SIGALRM and fails its test rather than
stalling the run. The alarm guards the ordinary builds only: under
ThreadSanitizer a hung child outlived it, and CTest's timeout is the guard for
every build. The handler writes one report a process, then unhooks: it
puts back the action that was there before, runs it with the kernel's
siginfo, and is not called again. A previous handler may handle the signal,
so the report and its line on standard error say the signal reached
sqlearn's handler, not that the process crashed. A test faults inside the
report through `sq::crash::detail::fault_in_report`, which only a preset's
build compiles (`SQ_CRASH_TEST_HOOKS`), never the wheel's. In the coverage
flavour (`SQ_COVERAGE`) a child writes its profile before it dies, since the
coverage runtime writes at exit.

**Mutation testing.** `just mutate-engine` fetches Mull 0.39.1 (its macOS
arm64 release: the runner and the plugin for LLVM 23, checked by their
SHA-256, into `engine/build/mull/`; `just fetch local mull` alone), builds the
`mutate` preset (Homebrew LLVM with Mull's plugin, `-O0`, no ccache, since
the plugin reads `engine/mull.yml` while it compiles) and runs Mull on
`test_core` and `test_raw` (`validation/_mutate.py`). Both runs go into one
report, so a mutant counts as killed when either program kills it; mutants on
lines no test reaches count, and nothing is cached. A mutant run that takes
too long is ended as timed out, which counts as killed: that is how a mutant
that loops for ever dies. Mull's own limit is ten times a baseline run, under
half a second for our programs, and a stall on a busy machine exceeds it, so a
mutant that can only survive was timed out on GitHub and its `mull.yml` entry
called stale. Each run therefore asks for a floor of ten seconds
(`--minimum-timeout`, `MINIMUM_TIMEOUT`); only the mutants that loop wait that
long, about half a minute a run in all. `engine/mull.yml` takes
`engine/src/` outside the bindings, and keeps a `survivors` list, each entry
a mutant (`<path under engine/>:<line>:<column>:<mutator>`) and its reason.
The recipe fails on a survivor the list does not name, and on an entry whose
mutant no longer survives, so a line moved by an edit is named again. A
survivor is fixed with the test that kills it; it is kept only when no test
can tell it from the code (an equivalent mutant, or a leak only
LeakSanitizer sees). Nothing else is left out, and a test
(`tests/validation/test__mutate.py`) fails if `mull.yml` excludes more than
the bindings. Mull re-reads each file's command line and cannot parse a
quoted definition with a space in it, so the build identity reaches
`core/version.cpp` as a header CMake writes into the build directory
(`engine/cmake/build_identity.hpp.in`), not as definitions.

`tests/engine/test_steady_memory.py` (`slow`) makes 100,000 calls of
`count_rows` and `build_identity` in a process of its own, in 10 rounds,
reading its resident set from `ps` twice after each: round 10's must be at
most 5 % above round 2's (a set that shrinks is no leak). It runs in the slow
tier, so `just full test` and `just test-all` run it, and `just verify` with
`test-python-versions`' floor run.

**The licence check.** `just check-licences` (`validation/_licences.py`)
checks `THIRD_PARTY.md` and `NOTICE` against the wheel's last build: every
file compiled in lies in a listed library, every licence is one ADR 0066
allows, each licence file has the SHA-256 its row pins (a text a submodule
bump changed is read again before the row passes), and `_duckdb` links
nothing from outside its build. `just test` runs
it as a test, and `just verify` runs it on its own.

## Selecting by group

A check reruns only what a change affects. The grain is the C++ **group**, an
`sq_add_group(...)` in `engine/cmake/` (`core`, `raw`, `crash`, and each group
the port adds). The spec is `docs/specs/selection-by-group.md`.

### The manifest and the claims

`sq_add_group` takes, besides its sources and `DEPENDS`, three lists of claims:
`PYTHON_TESTS` (test directories or files), `VALIDATION` (runner names) and
`BENCH` (benchmark names). The build writes them to `<build>/sq_groups.json`,
the manifest, with each group's sources and links. A Python test, a runner or a
benchmark that no group claims depends on every group: unknown means affected.
Today only `core`, `raw` and `crash` exist, and the module loads `core` and
installs `crash`'s handler at import, so every Python test and runner still
depends on them all. The saving now is comments, docs and CMake text, and it
grows with each group the port adds. `just audit-groups` (below) checks the
claims.

### The layering check

A group's `DEPENDS` decides what a change to it reruns, and the link does not
keep it honest: each group is a static archive linking its `DEPENDS`, so
linking is transitive. The `tidy` task runs `validation/_layering.py` after
`just tidy-engine`, on the `llvm-dev` build's manifest, which `tidy-engine`
configures. It reads the manifest and the files, with no list of allowed
layers of its own, and refuses, each with a `Fix:` line:

1. an include, in a group's files (`engine/src/<name>/`) or its tests
   (`engine/tests/<name>/`), of a group that is neither its own nor in its
   `DEPENDS`;
2. a `DEPENDS` that leaves out a group in the closure of those it names:
   `DEPENDS` is not transitive;
3. a stale `DEPENDS` entry, in no closure of the groups the group's own files
   include (its tests do not count), which makes a change rerun what it
   cannot affect;
4. a cycle of `DEPENDS`;
5. an include of a shared directory (`engine/src/bindings`) by a group;
6. an include, in a group's files or its tests, whose path starts with `..`:
   the fix is to include by the group's path from `engine/src`.

An include names a group when its path's first part is a group's name;
`"..."` and `<...>` count alike, and so does one in a comment. A group's files
are those `git ls-files -co --exclude-standard` lists, so a git-ignored file is
not checked (every file, where the root is not a repository). Run it alone
with `uv run --locked python -m validation._layering`.

### The fingerprints

`validation/_groups.py` computes, from the manifest and the build's
`compile_commands.json`:

- **One fingerprint per group**: its sources and every file its compile
  entries read in the tree outside the submodules (a header of
  `engine/include`, a generated one such as `build_identity.hpp`), each **with
  its comments removed but its line numbers kept**, then its compile entries
  with the checkout's place taken out, then the fingerprints of the groups it
  depends on (closed over `DEPENDS` and the headers it reads). Comments are
  stripped with clang's raw token dump (`-Xclang -dump-raw-tokens`; clang has
  no `-fpreprocessed`). A line reaches users (a `PreconditionError` names its
  file and line), so a comment edited within its line changes nothing, and a
  comment that adds or removes a line reruns its group.
- **The shared part**: every compile entry outside the groups (DuckDB's,
  cpptrace's, nanobind's, the bindings', the extension's), the generated files
  of the build directory, the submodules' pins (read from the checked-out
  HEADs), the build tables of `pyproject.toml`, the compiler, the module's link
  line (leaving out the group objects, which are in their own fingerprints), and
  the closure of the groups the bindings read. A change here reruns everything
  that uses the module. sqlearn's own version is cut to its release wherever it
  appears, so a commit does not change it (a dependency's version is left
  whole). When `-M` cannot list a source's headers, Ninja's deps record is used;
  when neither can be read, or `compile_commands.json` is missing, everything
  reruns, with a line saying why.

A CMake comment reaches no fingerprint, because CMake files matter only
through the compile entries, the link graph and the generated files they
produce.

### The Python sets

`python -m validation._pytest_sets --suite [--coverage] [--report] [--ignore PATH]...`
(`suite`) is the other use of the same three passes: every test under `tests` at
once, recorded nowhere. Only with `--report` does it load the tests' report
plugin; `test-python-versions` does so on the floor alone.

The `test` task runs the C++ groups first, then the Python tests in **sets**
(`validation/_pytest_sets.py`), each with its own identity and record:

- **tooling**: `tests/checks`, `tests/githooks`, `tests/validation`,
  `tests/engine`, `tests/docs` and `tests/test_environment.py`.
  It reads `src/sqlearn`, all of `engine/` as text (comments included: some
  tests scan the C++ and the CMake files line by line, so a comment reruns it,
  about a minute), `.clangd`, `THIRD_PARTY.md`, `NOTICE` and the module's whole
  fingerprint. The list (`TOOLING_INPUTS`) is kept by hand; a test scans the
  tooling tests, and the validation modules they hand the repository to, for
  every repository path they join as a literal, and fails on one the list and
  the settings leave out.
- **`group:<name>`**: the tests a group claims, depending on that group's
  fingerprint, the shared part, `src/` and every file under `tests/src/`, the
  other sets' tests included, since one test module may import another's.
- **unclaimed**: the tests no group claims, depending on every group.

`tests/src/` is empty today: the old Python library's tests are in
`old_python/tests/src/`, never run. A test of the package through `sq.` goes
there again as the C++ brings the API back.

A pass that collects nothing is not a failure, unless all three collect
nothing. `-n auto` and the slow tier work as in "The passes".

### The other checks

`Task.module` names the fingerprints a check reads: `docs`, `types` and
`docstrings` the whole module's, `sql` the shared part and `core`'s. `tidy`,
`format` and `lint` read source text, comments included (`NOLINT` is a comment).

### What reruns for a change

| Change | Reruns |
|---|---|
| a comment in `engine/cmake/warnings.cmake` | the tooling set, `tidy` and `sql`, which read `engine/cmake/` as text, `format` on every file (`engine/cmake/` is its configuration), and `lint` on that file (typos checks every file); no C++ group's tests, no library or unclaimed Python set, no runner, no docs |
| a comment edited within its line in `engine/src/core/error.cpp` | the tooling set, `tidy`, `format` and `lint` on that file, which read the text; no C++ group's tests (the programs' bytes are the same), no library or unclaimed Python set, no runner, no docs, no `sql` |
| a comment line added to a `core` source | the tests of `core` and of each group whose program links that object (`raw`, for `error.cpp`), every Python set and runner (all use `core`), `docs`, `types`, `docstrings` and `sql` (the module's fingerprint moved), `tidy`, and `format` and `lint` on that file |
| a compile flag, a pin, a build table, the compiler | everything that uses the module |

### The audit

`just audit-groups` (run by `just verify` after `validate-all`) builds a wheel
whose C++ is instrumented with source-based coverage (`SQLEARN_AUDIT_COVERAGE`;
DuckDB is not instrumented; the build has its own uv cache key), runs each
declared test set and runner on it, and fails when one ran code of a group
outside its declared groups and their links, naming the group to add. Code that
runs when the module loads belongs to the shared part. It is the check that a
claim is not too small; its first real run awaits Tomas's go-ahead.

### Benchmarks

`validation/_bench.py` gives each benchmark (an `engine/bench/` program, and a
page's script under `validation/benchmarks/`, none today: the old Python's are
in `old_python/validation/benchmarks/`) an identity of its claimed groups, its
own files and the shared part. `just benchmarks-due` lists the benchmarks whose
identity has no recorded run, with the time, cores and peak memory of the last
run, and runs nothing. After the benchmarks it lists one profile for each
`bench_` program (`profile bench_buffer  never run`, or `last 1.2 s`), due until
a clean `profile-<name>` record holds the identity of the program's profile
build (`engine/build/profile/bench`: the same parts as the benchmark's, with
that binary's bytes). `just bench <name>` runs one after Tomas's go-ahead (ADR
0072): it builds the release preset first (only for a `bench_` program), and
records the identity, the numbers and the load. A run is
recorded as `loaded` when the machine was not idle just before it started (the
1-minute load at or above a quarter of the cores, `validation/_load.py`), or
when the load after it, less the run's own share of it (its cores times
`1 - e^(-wall/60)`, as that is how much of it the average holds), is at or
above that: it is kept, but only a clean record clears
"due" or gives the last numbers, so the benchmark stays due. Only
`python -m validation._bench run`, called directly, refuses a program older than
its sources (with a `Fix:` line), since nothing has rebuilt it. The page is
written by hand. The pages `explore-correlations`, `explore-larger-than-memory`
and `generators-on-many-threads` have no script, so nothing lists them.

`just profile <name>` (after Tomas's go-ahead, ADR 0072) builds the `profile`
preset and records one program under samply (`validation/_profile.py`:
`samply record --save-only --unstable-presymbolicate`; `brew install samply`,
which `just doctor` lists as optional). The recording is in
`build/profiles/<name>/<YYYYMMDD-HHMMSS>/`: `profile.json.gz` with its
`.syms.json` sidecar of names, `summary.json` (the wall time, the load before
and after, each owner's share by self time, the top 30 functions by self and by
total time, each with its owner: sqlearn, DuckDB, standard library, benchmark
program (the program's own image: its harness and lambdas), Python or system)
and `compare.md` (the same against the newest clean profile of the program whose
summary still exists; a function whose self share moved more than 2 points, or
that is new in the top 30, or left it having fallen more than 2 points, is
listed; a previous summary that does not read is skipped). The five newest
directories are kept, and the newest clean one beyond them; only directories of
that name form (`-2`, `-3` after it when two runs share a second) are ever
deleted. The record `profile-<name>`
(identity of the profile build's binary, seconds, cores, `loaded`, both loads,
the summary's path) clears the profile's "due" when clean, as a benchmark's
does. A failed samply, a stale profile build, or a recording that cannot be
summarised saves no record and says why (with a `Fix:` line), and removes the
directory.

`just bench-queue` (`validation/_queue.py`) runs every due item on one go-ahead
from Tomas (ADR 0081, ADR 0072). It builds the `release` preset when a due
benchmark is a `bench_` program and the `profile` preset when a profile is due
(`python -m validation._queue presets` names them), then runs the queue. With
nothing due it says `nothing is due`. A profile due and samply missing stops it
before anything is built or run (`Fix: brew install samply`, from `presets`
already). It waits for an idle machine for at most 30 minutes (the 1-minute load
below a quarter of the cores, looked at every 30 s); never idle, it runs
nothing, prints the load and the threshold, and exits 3. The order is each
name's benchmark and then its profile when both are due; an item due alone runs
alone. Before each later item it waits for idle again for at most 5 minutes,
since the previous item's own threads linger in the 1-minute average; still
busy, it stops, keeps what it recorded and lists what is left (exit 1). A failed
item (or one whose manifest cannot be read) is reported and the queue goes on
(exit 1 at the end). The report has one line per item (`ran`, `failed (exit N)`
or `not run`); a `ran` line has its wall time and the load before and after, and
a profile its `compare.md` path.

## The validation runners

What the validation checks, its results, runners and data:
[Validation](validation.md). Here, how a runner is selected.

`just validate` (`python -m validation`) reruns a runner only when a file it
depends on changed since it last passed. Each runner runs in its own process,
writes its `*.results.json` as before, and then saves a record: the SHA-256 of
every module it imported from the repository (outside `.venv`, and leaving out
the selection modules, `validation/_record.SELECTION`) and of
`uv.lock`, with the environment (`environment.json`'s
fields: library versions, Python, the OS and its release, the machine, BLAS) and
the key `groups`: the fingerprints of the groups the runner claims, or of all
when no group claims it, and the shared part (an old record keyed `engine`
reruns once), the count of each result and whether every sqlearn case passed.
The hashes are taken before the runner is imported: a file it loaded that
changed while it ran, or was not there before, saves no passed record, printing
`not recorded` and the files, so results of the old code are never recorded as
the new code's. A record file that cannot be read or parsed counts as absent.
The next run skips a runner, printing `unchanged since a passed run` and leaving
its results file alone, when the newest record with the same environment and
every file it names present with the same hash passed. A run with a failing case
reruns every time, and it cancels any earlier pass of the same inputs.
When the groups cannot be read (no build, or no manifest), every runner runs and
none is recorded; a check run then records nothing either.
`environment.json` is written when any runner ran. A runner records no pass if
its groups' fingerprints moved while it ran: `main` takes the fingerprints once
after its runners and forgets the passes of a moved group. The code is
`validation/_record.py`. A change to a comment or to anything the module is not
built from (a C++ test, a fuzz input, a benchmark, `engine/sqllogic/`,
`mull.yml`, a tool's settings, the presets, a CMake comment) keeps every record.

The records live in `sqlearn-validation/` in git's common directory (`git
rev-parse --git-common-dir`), one JSON file per runner holding its 20 newest.
Every worktree shares them: a record stands only while its hashes match, so
one worktree's passed run spares another the hour, and a new worktree starts
with them. Deleting the directory makes the next run rerun everything.

`just validate-all` (`--all`) reruns every runner whatever its record says. At a
release, run it, so the release's results come from one full run. ADR 0016
holds either way: a failing case fails the run and blocks the merge.

## The hook tests

`tests/githooks/test_pre_commit.py`, `tests/githooks/test_pre_merge_commit.py`
and `tests/githooks/test_commit_msg.py` make real commits and merges in scratch
repositories that carry a copy of the hook. The pre-commit and pre-merge-commit
tests put a stand-in `just` first on `PATH`, which notes its arguments and
exits as it is told. The commit-message tests run the real
commitlint and are skipped, with a reason, where it is not installed.
`just test` runs them as its last pass, and so does `just done`; `just
verify` runs them in the floor's suite (`test-python-versions`, Python 3.12);
`just test-hooks` runs them alone.

## Coverage

Coverage is reported, with missing lines shown and branches measured over
`sqlearn`. The floor, `fail_under = 95` in `pyproject.toml`, is enforced by the
full run, `just test-all`, and by the floor's run of `just test-python-versions`
(`python -m validation._pytest_sets --suite --coverage --report`): its three
passes share one coverage file, the first two with `--cov-fail-under=0`, so the
gate judges the three together; when the last pass finds no test,
`coverage report` applies it. `just test` measures no coverage.
