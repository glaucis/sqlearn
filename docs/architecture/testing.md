---
type: architecture
tags: [testing, bazel, ci, sanitizers, coverage, fuzzing, tiers, just]
summary: "Describes how sqlearn's tests and checks are written, built with Bazel and run in by-change and full tiers across macOS, Linux and Windows, including sanitizers, fuzzing, mutation, coverage, benchmarks and hooks."
related: [docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/specs/archived/bazel.md, docs/architecture/layout.md, docs/architecture/setup.md, docs/adr/0095-github-runs-bazel-on-each-push.md, docs/plans/archived/2026-12-03-bazel.md, docs/architecture/stores.md, docs/architecture/python-versions.md, docs/architecture/validation.md, docs/architecture/libraries.md]
mdindex: [type=4ca303, tags=06bdaa, summary=cf5bfb, related=065036, qmd=ff07bb]
qmd: {metadata: {type: architecture, tags: [testing, bazel, ci, sanitizers, coverage, fuzzing, tiers, just], archived: false}}
---
# Testing

How the tests are written and run. Bazel builds the C++ and runs every check and
test ([ADR 0090](../adr/0090-the-build-and-the-checks-move-to-bazel.md),
[the spec](../specs/archived/bazel.md)); `just` is how they are asked for. The
pytest settings are in `pyproject.toml`.

## Writing a test

- **One docstring per test**, one line saying what it checks and why. ruff
  holds every test to one; its form is otherwise free.
- **No annotations.** ruff's `ANN` rules apply to `src/` only.
- **No numpydoc validation.** `just check local docstrings` reads `src/`, not
  `tests/`.
- **pydoclint checks `src/` only.** `just check local docstrings` compares each
  docstring under `src/` with its signature: every argument written, a Returns
  section where the function returns. Types are written in the docstring,
  numpydoc's own style, so the check lets code DOC111 pass (no option drops it)
  and fails on any other. Its options are in `[tool.pydoclint]`.
- Warnings are errors (`filterwarnings = ["error"]`), so a deprecation is found
  the day it appears.
- **One target a test file.** Each folder's `BUILD.bazel` gives its test files
  to `sq_pytest_files` (`engine/bazel/pytest.bzl`), and a file of the folder
  that is neither given a target nor named as not ported fails the folder's
  loading. A target runs from a copy of what it declares, so a test that reads
  an undeclared file fails; a skip or a deselection its target does not list
  fails it; pytest's temporary folders and `HOME` are Bazel's `TEST_TMPDIR`,
  and so is `SQ_CACHE`, the cache root a `just` the test runs names and
  creates (never the machine's, which the sandbox makes read-only), and the
  network is off. A test that must read the checkout itself (git's
  state) is a `tree` and `external` target, so it runs every time; one that
  needs the checkout only for a tool by path (`tools/bin`, the hooks'
  commitlint) is `tree` alone and is cached. A target's `shard_count` runs its
  cases in that many Bazel shards, in parallel (`test__command` has 2); a shard
  runs the cases whose place in collection order is its index modulo the count.
- A test marked `slow` is the larger-than-memory tier: its file's target
  deselects it (`-m "not slow"`), and its twin `<name>_slow` runs it in the
  full tier. `--strict-markers` rejects a marker that is not declared. A test
  marked `serial` fails beside other tests; its target is `exclusive`, so Bazel
  runs it alone, and its docstring says why in one line. The marker is never a
  way to hide a bug: a test that fails beside others is first understood, and
  fixed when its cause is shared state.

Where a test goes is in [the layout](layout.md): `tests/` mirrors the root.

## Two tiers

Every check and test is a Bazel test target, in one of two tiers
([the spec](../specs/archived/bazel.md), §5):

- **By change** is every test not tagged `full`: `bazel test
  --test_tag_filters=-full //...`. Bazel runs a test again only when a file it
  declares changed, and answers the rest from its cache, its one memory of what
  passed. Its C++ runs in the `dev` flavour.
- **The full tier** is every row of `engine/bazel/full.sh` for the place, each
  test run afresh (`--nocache_test_results`), while every compile and link may
  still come from a cache, so DuckDB is not rebuilt: the tests tagged `full`
  (the thread, leak and type sanitizers, the SQL tests under sanitizers,
  `leaks`, fuzzing, mutation, both coverage gates, the wheel with its checks,
  the Python tests on 3.13 and 3.14, the slow tier) and every by-change test
  once more, in the `dev` row.

The limits of "by change", said once: every Python test that imports sqlearn
depends on the one binary, so any C++ change that alters it reruns them all; a
compiler, an SDK or a locked tool that moves reruns everything; a test that
reads a file it does not declare is not rerun when that file changes (on macOS
the sandbox does not catch a read by an absolute path). The net is the full
tier, and Linux's sandbox on GitHub.

### When each tier runs

This table is the rule; `CLAUDE.md`, the spec and the other pages link it.

| When | Command |
|---|---|
| A commit | the pre-commit hook ([setup](setup.md)): when `just loop` recorded a macOS pass of the staged content, the secrets scan alone; otherwise `just pre-commit` over the files committed (ADR 0094). And, unless `just loop` passed that content, the tests of what the commit touches: `just test local engine` for the C++, `just test local sql` for the extension, `just test local python` for the Python and the tooling, `just check local <type>` for a check's own files, the Bazel targets of a Bazel file; a commit touching a package no type of `just test local` selects (`//engine/module`, `//engine/sqllogic`, `//engine/bazel/duckdb`, `//engine/wheel`, the root's `//:`, `//validation`) runs `tools/bin/bazel test --test_tag_filters=-full <its package>/...` (`//:all` for the root's), or `just verify local`, whose row "by change, of no type" runs them. A docs-only commit needs the hook alone |
| A push | `just loop` first: the pre-push hook refuses a push unless each pushed tip's content passed it on macOS, Linux arm64 and Windows arm64, then runs `pins_test` (ADR 0094, [setup](setup.md)); on GitHub, `checks.yml` runs the checks that need no build on GitHub's Linux runner, and `push.yml` runs `bazel.yml` by change over `//...`, no wheel, on all five places at once (`macos-arm64`, `linux-x64`, `linux-arm64`, `windows-x64`, `windows-arm64`), then one cleaning; a newer push to a branch cancels its older run, never on `main` ([ADR 0095](../adr/0095-github-runs-bazel-on-each-push.md)) |
| A merge to `main` | the pre-merge-commit hook runs what the pre-commit hook runs |
| Work is done | `just check local all`, every test type the work touches, and the validation runner of an area whose numbers it touches (`just validate local <area>`, ADR 0016), each command that ran and passed named; `just verify local`, the whole by-change tier, under 45 s after one changed line of a C++ test file (the move's pass mark, raised by Tomas from 30 s on 2026-12-08; what it measured is in the [index plan](../plans/archived/2026-12-03-bazel.md)) |
| A full run, on Tomas's word | `just verify local deep`: every row of `full.sh` afresh. Asked for, with its cost, before a group or a phase merges, before a release, and after a change to flags, toolchains or tools |
| Each week | `weekly.yml`, each Monday (and by hand): the locked dependencies looked up in the public lists (`just check local vulnerabilities`), and `bazel.yml` in the full tier on all five places at once, warm (restored and saved as a by-change run is), macOS and Linux building the wheel, showing it to auditwheel and trying it in the manylinux image, Windows its full rows; then one cleaning (ADR 0095) |
| A release | `release.yml`, started by hand on a `vX.Y.0` tag: `bazel.yml` on `macos-arm64`, `linux-x64` and `linux-arm64` in the full tier, cold (no cache) and stamped with the tag's version, then the wheels and their maps on a GitHub Release; `just verify local deep` here first, on Tomas's word |

### The commands, each type

A command names its task, its place and its types: `just test local python
engine`. A type is one of three kinds, and each recipe's `[metadata]` says which
(the root `justfile`'s comment):

- **A Bazel type** (`bazel`): a selection of Bazel's test targets
  (`validation/_bazel.py`'s `SELECTIONS`). Every Bazel type a command names runs
  in one Bazel run: one `bazel query` sorts the labels into their types, one
  `bazel test` (`--keep_going`, `--skip_incompatible_explicit_targets`,
  `--test_output=errors`) runs them, and each type's row of the closing table is
  read back from the build events by label.
- **A row type** (`rows`): rows of `full.sh` (`_bazel.py`'s `ROWS`), each row
  one Bazel run in its own flavour, every row run even when one fails.
- **A plain type**: a recipe with no cache, which runs each time: the lockfile,
  secrets, commits, attribution, leftovers, files and vulnerabilities, and
  `build module`, `package`, `site`, `stubs`, `api`, `results` and `database`.

| Type | What runs |
|---|---|
| `check format`, `lint`, `spelling`, `docstrings` | each directory's test of its kind (`sq_checks()` in every `BUILD.bazel`, tags `check` and `check_<kind>`): ruff, rumdl, clang-format, gersemi and buildifier's formatting; ruff's and rumdl's rules; typos; numpydoc and pydoclint over `src/` |
| `check typing`, `devdata`, `workflows`, `libraries`, `links`, `stubs` | one test each: ty then mypy strict; the package never names the development data; actionlint and zizmor; every library has its verdict; `tests/docs:test_links` and `:test_commands`; the stubs against the built engine |
| `check analysis` | clang-tidy with the static analyser, one test a translation unit (`<group>_tidy_<stem>`, an aspect over Bazel's own compile line), and the layering (`//engine:layering_test`) |
| `check includes` | include-what-you-use, one test a unit (`<group>_includes_<stem>`), macOS alone |
| `check headers` | each header compiled twice in a unit of its own (`<group>_headers_twice_test`) |
| `check lockfile`, `secrets`, `commits`, `attribution`, `leftovers`, `files`, `vulnerabilities` | plain: `uv lock --check`, gitleaks, commitlint over the commits `origin/main` lacks, their attribution lines, the debugging logs, conflict markers and stray whitespace, `uv audit` (the network's) |
| `test python` | every test of `//tests/...` on Python 3.12, by change, less the coverage gate and the checks of its own files (`PYTHON_EXCLUDED`, each with its reason); `python=` adds other versions' twins |
| `test engine` | our C++ in the flavour (`CXX`: `//engine/...` less the extension, the module, the wheel, the SQL tests' program and DuckDB's own package, its tests back): each group's tests, the must-not-compile tests, the canaries and Bazel's own rules' tests, the checks and the full tier out |
| `test sql` | `//engine/extension/...`: each SQL test file of `engine/extension/test/sql/` on DuckDB's runner, built in `release` |
| `test sanitize` | rows `llvm-dev`, `tsan`, `lsan`, `tysan` and `sanitized-sql` on macOS; `tsan` and `lsan` on Linux |
| `test leaks` | the `release` row's `leaks_<group>` tests alone (`LEAKS`), macOS |
| `test fuzz` | the `fuzzing` row, macOS; a `seconds=` of its own runs each corpus merge instead (`MERGES`) |
| `test mutate` | the `mutate` row (Mull), macOS |
| `test coverage` | the `coverage` row (the C++ gate) and `python-coverage` (the Python gate), macOS |
| `validate gram`, `linalg` | `//validation:validate_<area>_test` ([validation](validation.md)) |
| `build engine` | what `test engine` tests, built and not run |
| `build docs` | `//:docs_test`: Sphinx's html then doctest builders, warnings as errors |
| `build module`, `package`, `site`, `stubs`, `api`, `results`, `database` | plain recipes over Bazel ([setup](setup.md)): the module into `build/module/`; the wheel's tests and the licence check, then the wheel into `dist/`; the site; the stubs; the public names; the committed validation results; clangd's database |

`just <task> local` with no type lists the task's types and runs nothing. A type
a system does not build says so in its row (`includes` and `leaks` are macOS's;
no check runs on Windows).

### The depths and the options

- **`fast`**, the default, takes a test's cached result when nothing it
  declares changed.
- **`deep`** runs every test named again, afresh (compiles still from the
  cache). `verify local deep` is the full tier: every `full.sh` row.
- **`sweep`** runs `fast`, then `deep`, and fails naming each test that passed
  from the cache and fails afresh: a missed rerun, an input the test reads and
  does not declare (`_bazel.py`'s `missed`), its `Fix:` line saying to declare
  it. `just verify local sweep` is up to an hour on every core.
- **`dry=yes`** asks Bazel which tests are out of date
  (`--check_tests_up_to_date`), lists them as "would run", and runs nothing.
  Bazel 9.3.3 answers 1 both for a test out of date and for a broken `BUILD`
  file, so the analysis is proved first (`bazel build --nobuild`); at `deep`
  or `sweep` every test would run afresh, so a test type asks Bazel nothing
  ("would run: every test of it, afresh"), and a build type is still asked.
- **`flavor=`** names a config of `.bazelrc` for the command's C++ (`dev` by
  default): `just flavor=tsan test local engine`. A command's Bazel types share
  its one flavour; the module, the SQL tests' program and DuckDB are
  built in `release` whatever it names. `preset=` is refused with
  `Fix: just flavor=<value> ...`.
- **`python=`** (`test python`): `3.12` by default, another version, a list
  (`3.12,3.14`) or `all`, adding each version's twins of the `dev` row to the
  one run.
- **`seconds=`** (`test fuzz`): 60 by default; another time merges into the
  corpus.

Every command ends with a table, one row a type: passed, failed or skipped, how
many tests ran and how many came from the cache, and the time
(`links  passed: 1 ran, 1 cached  11.9 s`); it is kept in `sqlearn-checks/logs/`
of git's common directory, the ten newest.

### `verify`

`just verify local` is the by-change tier: the lockfile first (a stale one stops
it there), then one `bazel query` and one
`bazel test --config=dev --test_tag_filters=-full,-push //...`, each type's row
read from the events and a row "by change, of no type" for the tests no type
selects (the module's, the SQL runner's, the root's),
with the plain checks and `build module` in threads beside it. The row types and
`build package` are left out, "the full tier's". `just verify local deep` runs
every `full.sh` row afresh, one table line a row, with the plain checks,
`build module` and `build package`. `verify` takes no type and no option, and
never runs `fmt`, `bench` or the types a hand asks for (`build site`, `stubs`,
`api`, `results`, `database`). Every piece runs even when one fails, so one
failure hides no other's findings. No command remembers a result but by Bazel:
a passed tree's tests come from the cache, so a second `verify` after a
fast-forward runs only the `external` tests, with `check commits` beside them
(measured 2026-12-10: a median 10.6 s at load 8 to 13; after `check commits`
linted in parallel, `85abcb1`, a median 12.2 s at load 33 to 38, Spotlight's
`mds_stores` the busiest process; after the review's fixes, `a22b40d`, a median
9.4 s at load 19 to 23: the 10 s mark met). The one record beside Bazel's caches
is `just loop`'s record of passes, read by the hooks alone, never to skip a test
(ADR 0094, below).

### The loop

`just loop` (`validation/_loop.py`, `just/loop.just`) is the day-to-day flow
before a push: the Mac's nine stages in order (format, fast checks, compile, C++
tests, clang-tidy, module, SQL and validations, Python tests, then the rest of
what `just verify local` runs), then the Linux arm64 machine's six (compile to
the Python tests), then the Windows arm64 machine's three (compile, the C++
tests, the Python tests, as GitHub's Windows), one machine at a time, stopping
at the first stage that fails. Each Bazel stage is one Bazel command, its
results from Bazel's caches as in `verify`. `just dry=yes loop` lists every
platform's stages and starts nothing. It never records the commit messages, the
attribution or the vulnerabilities, which stay `verify`'s.

When every stage of a platform passed, the loop records the working tree's
content (`git write-tree` of the working files, untracked ones too) as passed on
that platform in `sqlearn-checks/passes/` of git's common directory (the
[stores page](stores.md) has its row). The key is taken after the format stage
and again at the end, and again after the Linux machine, which reads the files
live; a difference records nothing and fails the loop. A submodule with working
changes refuses the loop. A machine down fails the loop, naming it, and there is
no override. The pre-commit hook trusts a macOS pass of the staged content, and
the pre-push hook requires each pushed tip to have passed on all three
([setup](setup.md), "The pre-commit hook" and "The pre-push hook"). Measured on
this Mac (2026-12-12, load 6 to 11): warm with nothing changed 92 s end to end
(macOS 22 s, Linux 28 s, Windows 41 s); after one live line of core's
`error.cpp` 267 s, Windows' Python tests 146 s of it; the index plan,
"Measured", part 6, has each figure.

A change to one page under `docs/architecture/` reruns that directory's format,
lint and spelling tests, `//:docs_test`, the tests that declare the page
(`//tests/docs:test_commands` reads every page there) and the `external` tests:
13 tests on macOS, no compile (measured 2026-12-06).

### The full tier's rows

`bash engine/bazel/full.sh --place macos | linux | windows` is the full tier's
one command, and `just verify local deep` and the row types call it. It runs one
`bazel test` a row, each with `--nocache_test_results`: the `dev` row over
`//...` with the empty tag filter, so every check runs there, afresh, once a
tier; every other row with `--test_tag_filters=-check`, since a check reads the
sources, not a flavour's program. Every row runs even when one fails, and a
closing table gives each row's result, time and load (`n/a` where Git's bash
has no `uptime`). `--dry` prints the commands, `--rows` the rows, `--row <name>`
runs one, `--cached` takes Bazel's cached results (`fast`'s), `--check` is
`dry=yes`'s. Outside `just` on macOS it exports the proved Xcode, so a bare
`full.sh` and `just` share Bazel's test cache.

| Place | Rows |
|---|---|
| macOS | `dev` (everything but the sanitized SQL tests and the Python gate: every check, the Python tests on 3.12, 3.13 and 3.14 and the slow twins), `release` (the release's tests, the `leaks` tests, the benchmark programs built, never run), `llvm-dev` (dev's leak check under the locked LLVM), `tsan`, `lsan`, `tysan`, `sanitized-sql`, `fuzzing`, `mutate`, `coverage` and `python-coverage` |
| Linux | `dev` (its leak check is `dev`'s own there), `release`, `tsan`, `lsan` |
| Windows | MSVC's `dev` (over `//...`), `debug` (our C++) and `release` (the release row's patterns and the Python tests) |

A sanitizer's row runs our C++ alone (`CXX`): the SQL tests, the module, the
wheel and the Python tests read the release module in every flavour, programs
the `dev` and `release` rows already ran. DuckDB's own package is left out of
them too (its tests in `engine/bazel/duckdb/tests` come back, building the
release DuckDB and its SQL runner whatever the flavour, once): under
`--config=llvm` its CMake step's tests,
before part 5 of the build loop, built a second sanitized DuckDB, about 7
minutes cold. `debug`
and `profile` have no row on macOS or Linux (their flags tests run by change),
nor `profile` on Windows. On Windows no check runs, so every row filters them,
`dev`'s too, and the Python tests run twice, in `dev` and in `release`, on the
one module linked in release. `//engine/bazel/tests:full_rows_test` holds the
rows to `.bazelrc`'s flavours. Measured on 2026-12-08, every row afresh: about
16 minutes on this Mac with the caches warm (`dev` 6, the Python gate 3), 67 on
GitHub's macOS runner, 16 to 21 on Linux.

## The targets

- **A group's tests**: `//engine/src/<group>:<group>_test`, its Catch2 program
  `:test_<group>` run through the launcher that puts the flavour's sanitizer
  options before the user's (`engine/bazel/sanitizer_env.sh`), and beside it
  the group's args, copies, tidy, includes and headers tests
  (`engine/bazel/group.bzl`). The must-not-compile cases are
  `engine/tests/must_not_compile/`, each with a control that compiles; the
  canaries `engine/tests/canary/`.
- **The Python tests**: `//tests/<folder>:<file>`, its slow tier
  `:<file>_slow`, its twins `:<file>_py313` and `:<file>_py314`
  ([the Python versions](python-versions.md)).
- **The checks**: tagged `check` and `check_<kind>`; each package's
  `sq_checks()`, called last in its `BUILD.bazel`, lists its checks in
  `:check_tests` (a check made after it fails the analysis), `//:check_tests`
  lists them all, and `//:checks_cover_test` fails when a file git lists is
  taken by no check and named by none.
- **The validation runners**: `//validation:validate_<area>_test`, tagged
  `check`, `check_validate` and `validate`.
- **The `external` tests** run every time and never enter a cache; they read
  git's state of the checkout or must never answer from a cache. On macOS:
  `//:checks_cover_test` (which also holds the hooks' executable bit in git's
  index, for all four files of `.githooks/`) and
  `//engine/bazel/tests:cmake_files_test`. On Linux, `sandbox_test` too. On
  Windows: `cmake_files_test` and the probe's `shell_test`. `pins_test` is
  `external` too but tagged `push`: the local by-change tier leaves out `full`
  and `push` (`LEFT_OUT` in `validation/_bazel.py`), so a commit does not run
  it; `.githooks/pre-push` runs it before a push (refusing the push when a pin
  has moved), GitHub's by-change runs, whose filter leaves out `full` alone,
  run it on every push, and the full tier runs it. The
  hooks' tests (`//tests/githooks`), `test_links`, `test_raw_layer`,
  `test_tools_by_path`, `test_no_linux_gcc` and `test__bazel` are cached: each
  reads declared files only, and reruns when one of them changes.
  `test__bazel_real`, the cases that ask the checkout's own Bazel, is cached
  too (`tree`, `no-sandbox`), declaring every Bazel file and `//:checked_paths`.
- **`//:checked_paths`** is a file of the checked files' paths, written at
  analysis (`sq_paths`, `engine/bazel/paths.bzl`). It changes only when a file
  is added, removed or renamed, never when one is edited, so a test that needs
  git's listing and not the contents reads it, and stays cached.

**What a bare `bazel build` builds.** `tools/bin/bazel build //engine/...` on
macOS builds the sanitized DuckDB too (DuckDB's libraries and its test
runner in the flavour `sanitize`, minutes cold), since the SQL tests' sanitized
twins name it; `just build local
engine` builds what `test local engine` tests, and never it. `bazel test`
builds no non-test target (`.bazelrc`'s `test --build_tests_only`), so a target
that must still be built under `bazel test` has a `build_test` (the fuzz
objects', the benchmark programs').

## On GitHub's places

`bazel.yml` runs Bazel on one place a run. It runs on each branch's push through
`push.yml`, never a tag's: once a place of `BAZEL` in `validation/_places.py`,
the five at once, by change over `//...` with no wheel, Windows gating as the
others do, then one cleaning after every place
([ADR 0095](../adr/0095-github-runs-bazel-on-each-push.md)). Each Monday
`weekly.yml` runs it in the full tier on the same five places at once, warm,
`wheel` on (read as false on Windows), then one cleaning. It is also started by
`just <task> <where> ...` (`validation/_remote.py`) and by hand
([setup](setup.md), "Bazel"). A run uploads its table, `bazel-<place>-tested`,
which `just` prints. A target incompatible with a place is skipped there and
counted so, and each place's list of them is checked
(`engine/bazel/skipped_on_macos.txt`, `skipped_on_linux.txt` and
`skipped_on_windows.txt`, a section a tier and row;
`just runner bazel skipped --place <place>` reads the place's).

**macOS** (`macos-arm64`, GitHub's `xcode-27`): by change, the full tier's macOS
rows with `-f tier=full`, and the wheel, with the Xcode `tools/expected.toml`
names for the runner (`DEVELOPER_DIR`, set by the prepare action's
`just runner tools`; `SDKROOT` beside `-isysroot` on both toolchains, so the
locked LLVM never reads the runner's default SDK). This Mac stays a place of
its own: the runner tests what is pushed, never in its stead.

**Linux** (`linux-x64`, `linux-arm64`): the same by-change tier, then the
wheel's tests and the licence check, then the wheel tried in the manylinux
image; with `-f tier=full`, the Linux rows. The macOS-only targets (Apple's
toolchain's, the `--config=llvm` tests, `debug_map_test`, `module_shape_test`)
are incompatible there, as the four Linux-only ones are on macOS. A test that
skips on one system alone lists it under that system in its target
(`skips_on`), so a skip on the other system still fails it.

**Windows** (`windows-x64` on `windows-2025`, `windows-arm64` on
`windows-11-arm`): MSVC, through our own rule-based toolchain (`@sq_msvc`,
`engine/bazel/toolchain/msvc.bzl`), its tag filter `-full,-check`: no check
runs on Windows. Every run begins with the analysis of `//...`, which names
each target with no Windows answer and fails the run on one. Each group's
program, the canaries MSVC has (`asan` in `dev`, `msvc_leak` in `debug`),
`conversion` and its control run in `dev` by change; the `[dies]` cases of
`crash_test` run in the full tier's `debug` and `release` rows. The module,
`_duckdb.pyd`, is linked in release whatever the flavour, and the Python tests
run on 3.12 alone: the tooling's files are incompatible there through
`SQ_WINDOWS_SKIPPED` in `engine/bazel/pytest.bzl`, and those whose subject
Windows does not build through `SQ_WINDOWS_NOT_BUILT`, each with its reason.
Windows is outside `everywhere` (`just verify windows` runs it) until its port
resumes (#89).

## On the Linux machine

Linux arm64 is also checked on this Mac, before anything is pushed: `linux-vm`
is a place of its own, a machine of Apple's `container` that stands for GitHub's
`linux-arm64` (ADR 0091). `just test linux-vm engine python sql` runs
`just test local engine python sql` in the machine on the checkout as it is,
committed or not, then stops it; `check`, `test`, `validate` and `build` run
there, `verify` does not. The machine's Bazel selects the tests as `just` does
on the Mac, leaving out the `full` and `push` tags (`LEFT_OUT` of
`validation/_bazel.py`), with Bazel's `linux-sandbox`, from its own caches; so
`pins_test`, tagged `push`, runs in GitHub's `linux-arm64` by-change run and not
in the machine. What it does changes nothing the Mac's own commands see. How to
run it, what the first run costs and its exit codes: [setup](setup.md), "The
Linux machine".

GitHub stays the clean check: the machine is a fast loop before a push, not
its stand-in. `bazel.yml`'s `linux-arm64` runs what is pushed, from a clean
runner. `linux-x64` and Windows x64 have no machine here; Windows arm64 has
one, below.

## On the Windows machine

Windows arm64 is also checked on this Mac, before anything is pushed:
`windows-vm` is a place of its own, the Parallels VM "Windows 11" reached over
SSH, standing for GitHub's `windows-arm64` (ADR 0092).
`just test windows-vm engine python sql` carries the checkout as it is,
committed or not, into the clone `D:\src\sqlearn`, runs
`just test local engine python sql` there, then suspends the machine again;
`check`, `test`, `validate` and `build` run there, `verify` does not. The
machine's Bazel selects the tests as `just` does on the Mac, not as GitHub's
Windows run does: it leaves out the `full` and `push` tags (`LEFT_OUT` of
`validation/_bazel.py`) and passes no `--config=ci`, where `bazel.yml` filters
`-full,-check` on Windows. So `pins_test`, tagged `push`, runs in GitHub's
by-change run and not in the machine, and `just check windows-vm` asks for the
checks GitHub's Windows run filters out: the Bazel ones are incompatible on
Windows (`sq_check_compatibility`) and are skipped there. The run does not
compare what it skipped with `engine/bazel/skipped_on_windows.txt`, as
`bazel.yml` does; the same targets are incompatible, so `test__tools.py` and
`test_linalg_benchmark.py` raise no collection errors.
`just test windows-vm engine python sql` passed on 2026-12-11 with 155 tests
passing and 425 skipped as incompatible, `sql` left out ("not on Windows").
Bazel builds DuckDB there with MSVC, in unity groups (ADR 0093):
`just test windows-vm engine python` took 20 min 12 s with every C++ action cold
(2026-12-12; 29 min 7 s before, DuckDB's CMake step about 23 minutes of it),
about 25 s warm, and 71 s in the machine after one live line of a DuckDB source
(its group's compile, the archive and the module's link, 46 s of it).
`just test windows-vm engine` after one changed line of `error.cpp` took 23 s. A
change to a Bazel file reruns the copy of `//tests/engine:test_raw_layer_tree`
there, about two minutes in Git's bash. Its caches live on the Dev Drive `D:`
and are trimmed at the end of each command.

To clean either machine: `just clean windows-vm` trims the Windows machine's
caches and, when it was stopped, compacts its disk images; `just clean
linux-vm` does the same for the Linux machine's volumes and old images. What
each store holds, its bound and its cleaner: [the stores](stores.md). How to
set the machine up: [setup](setup.md), "The Windows machine".

GitHub stays the clean check, as for the Linux machine.

## The proofs

**The SQL tests.** Each SQL function of the `sqlearn` extension has its
sqllogictest file in `engine/extension/test/sql/` (ADR 0065), run by DuckDB's
own runner, which exists only in its `unittest` program:
`//engine/sqllogic:unittest`, linked by Bazel from the DuckDB libraries Bazel
builds with sqlearn's extension, built in `release` whatever the flavour. Each
file is a test of its own, `//engine/extension:sql_<file>`
(`engine/bazel/sql_test.bzl`), so an edit to one file reruns that file alone; it
runs `unittest --require sqlearn test/sql/<file>`, and fails when the runner
fails, when it prints "No tests ran", and on a file without the line
`require sqlearn` (DuckDB's runner exits 0 for a file with no assertion, and for
one wholly skipped). The default of `autoinstall_known_extensions` is not
checked there: the runner presets it, so it is tested on the module
(`tests/engine/test_extension.py`).

**An extension the user installs.** sqlearn's DuckDB downloads none, but one
the user installs from a file works (ADR 0061).
`tests/engine/test_extension.py` builds one as a user would:
`tests/engine/data/answer.c`, one SQL function on DuckDB's C extension API
(which hands it DuckDB's functions at load, so it links nothing of DuckDB's),
compiled with `cc` (`cl` on Windows, from `@sq_msvc`'s environment) and given
DuckDB's metadata footer (`scripts/append_metadata.cmake`, run by CMake). It
installs and loads with `allow_unsigned_extensions`, and by default `INSTALL`
refuses it. Not tested: an extension DuckDB signed (its repository's files),
since getting one needs a download; a C++ extension, which links DuckDB's
symbols, hidden inside `_duckdb`.

**Fuzzing.** `just test local fuzz` runs the `fuzzing` row (macOS, the locked
LLVM, since Apple clang has no libFuzzer runtime; libFuzzer with
AddressSanitizer and UndefinedBehaviorSanitizer): each target's
`//engine/fuzz:fuzz_<target>_test` (the version parser's, the moments' of
`sqlearn_gram`, the linear algebra's core, the distribution functions', the
naming rule's and the column selectors') fuzzes a copy of its kept corpus in
`TEST_TMPDIR` for 60 seconds (`engine/bazel/fuzz.sh`); an input it writes (a
crash, a leak, out of memory or time) fails the test, named and kept in its
outputs, and nothing is written into the tree. With a `seconds=` of its own the
command runs each merge instead,
`tools/bin/bazel run //engine/fuzz:merge_<target> -- <seconds>`, which fuzzes
that long and merges the inputs that found new coverage into
`engine/fuzz/corpus/<target>/`; a failing input is kept there, named, and fails
it. Every run passes `-max_len=4096`, and the merge checks the corpus's cap
(`validation/_fuzz.py`): at most 500 files and 1 MiB a target, or it fails with
the fix, a merge into an empty directory that keeps only the inputs adding
coverage. The leak check is off in the fuzz run: libFuzzer's own thread is
reported as a leak at exit. The target's property is on the version, not the
text: a text that parses must parse again after `format`, to an equal version.
Each corpus is replayed by change in every flavour, without libFuzzer
(`replay_parse_version_test`, `replay_moments_test` where BLAS is built,
`replay_linalg_test` where LAPACK is, `replay_names_test` and
`replay_select_test` everywhere), the property one header for the target and the
replay (`engine/fuzz/moments_property.hpp`, `linalg_property.hpp`,
`names_property.hpp`, `select_property.hpp`), so a new corpus file or a change
to the parser reruns it. The 1 MiB string of digits seed is built inside the
replay, not kept as a file.

**The sanitizers.** `just test local sanitize` runs the sanitizer rows: on macOS
`llvm-dev` (AddressSanitizer and UndefinedBehaviorSanitizer under the locked
LLVM, with the leak check), `tsan` (ThreadSanitizer, Apple clang), `lsan`
(LeakSanitizer) and `tysan` (TypeSanitizer), the last two with the locked LLVM,
since Apple clang has neither on Apple silicon, and `sanitized-sql` (below); on
Linux `tsan` and `lsan`. The `dev` flavour itself carries AddressSanitizer and
UndefinedBehaviorSanitizer, so every by-change run of the C++ is under them.
Each row builds our C++ with its sanitizer on every target, the test libraries
included. A finding fails the program: `-fno-sanitize-recover=all`, and
`halt_on_error=1` in `TSAN_OPTIONS` and `TYSAN_OPTIONS` (TypeSanitizer goes on
otherwise). These options come before any the user exported
(`engine/bazel/sanitizer_env.sh`): the sanitizers read options left to right,
so the user's win. On macOS a leak check (`lsan`, and `dev` under the locked
LLVM) runs with `MallocNanoZone=0`, which Bazel sets in the test's own
environment (`engine/bazel/flags.bzl`): the blocks Accelerate's dispatch threads
hold are reached only from memory in malloc's nano zone, which the leak check
does not scan, so with it on every program that calls LAPACK fails with a leak
of libdispatch's. Under `tsan` the crash group runs with the Catch2 filter
`~[signals]`: ThreadSanitizer intercepts signals and delivers them late, so the
cases tagged `[signals]`, which test how the handler chains a signal, cannot be
trusted under it. Under `tysan` the crash group is left out (`skip_flavors`;
`//engine/bazel/tests:crash_out_of_tysan_test` pins that no other group is):
TypeSanitizer cannot see the kernel's writes of siginfo and ucontext, which
every crash case reads. cpptrace is built there without `-fsanitize=type`:
TypeSanitizer is experimental, and it finds strict aliasing broken inside
cpptrace's own `string_view`, third-party code; our code stays instrumented.
Each flavour has a canary per sanitizer it carries (`engine/tests/canary/`): a
program holding the one fault that sanitizer finds (a heap overflow, a signed
overflow, a data race, a leak, a type-punned store). Its test passes only when
the program failed and its output holds the sanitizer's report
(`expect_finding.sh`), so a sanitizer that is off, lets a finding pass, or a
crash of another kind fails it. The canaries break the rules on purpose, so
clang-tidy leaves them out.

**The SQL tests under the sanitizers.** On macOS the `sanitized-sql` row runs
each SQL file's twin, `//engine/extension:sql_<file>_sanitized`, on
`//engine/sqllogic:unittest_sanitized`: the runner of a second DuckDB, every
object of it under AddressSanitizer, its leak check on, and
UndefinedBehaviorSanitizer, DuckDB's own and its runner's too, compiled by
Bazel from DuckDB's sources in the flavour `sanitize` (reached by the
transition of `engine/bazel/sanitize.bzl` alone) with the locked LLVM. Its
canaries are
`sql_sanitized_canary_asan`, `_ubsan` and `_lsan`.

**TypeSanitizer's hook on macOS.** TypeSanitizer keeps the type last stored at
each address and forgets a block's types when an allocation function it hooks
hands the block out. On macOS its runtime (LLVM 23.1.6) hooks `malloc`,
`calloc`, `realloc`, `valloc` and `posix_memalign` but not `aligned_alloc`,
which libc++abi takes every exception's memory from. So a thrown object built
where a freed object of another type was is reported as an aliasing violation,
which it is not: `test_core` failed about 1 run in 6 that way (#87). The `tysan`
flavour therefore loads a small library into every program,
`engine/tests/tysan/aligned_alloc_hook.cpp` (`SQ_PROGRAM_DEPS`,
`engine/bazel/flags.bzl`), that hooks `aligned_alloc` as the runtime hooks the
others. It has to be a library: dyld ignores the interposing table of the
program itself. No other flavour and no wheel has it. Two tests run one program
that throws one exception type after another of the same size: with the hook
it must give no report; without it, TypeSanitizer must still fail it
(`expect_gap.sh`). The day LLVM hooks `aligned_alloc` itself, that test fails
and says to delete the hook. `//engine/bazel/tests:hook_loaded_test` holds that
every program of the flavour but the unhooked one loads it.

**The leak check of the release build.** `just test local leaks` runs the
`release` row's `leaks_<group>` tests (`engine/bazel/leaks.bzl`, macOS): each
group's release program alone, then under macOS's `leaks --atExit`, which
reports memory no pointer reaches when the program ends; a failing program (its
output shown) or any leak fails it. `crash` is left out (`skip_leaks`): its
forked children hang under `leaks` until their alarm ends them, so its leaks are
LeakSanitizer's (`lsan`). `//engine/bazel/tests:crash_out_of_leaks_test` pins
that it alone is out. No `MallocNanoZone=0` here: `leaks` reads every malloc
zone.

**nanobind's leak report.** nanobind reports, at exit, the instances of the
types it binds that are still alive, but duckdb-python's Release build silences
the report for the domain they share. `engine/src/bindings` binds one type of
its own, `Selector` (`selectors.cpp`), and counts its live instances in its
place: `tests/library/test_selectors.py` makes a hundred selectors, drops them
and checks the count is back where it was (`_native._live_selectors()`). A type
bound later gets a count and a test of its own the same way:
`tests/engine/test_bound_types.py` holds the types counted (`Selector` alone)
and fails, with a `Fix:` line, on any other type the bindings bind.

**The C++ coverage.** The `coverage` row runs `//engine:coverage_test`
(`engine/bazel/coverage.bzl`) in the `coverage` flavour (the locked LLVM, so its
`llvm-profdata` and `llvm-cov` read the profiles its clang writes; `-O0`,
source-based coverage on our targets): every group's test program and the
replays, into fresh profiles, then llvm-cov's report of `engine/src/`, lines,
regions, functions and branches, per file and in total
(`validation/_coverage.py`). It fails below 95 % of lines, the Python package's
floor; regions and branches are printed, not gated. The report reads
`engine/src/` alone, so tests, fuzz targets, benchmarks and third-party code are
never in it, and leaves out `engine/src/bindings/`, which is built only in the
module and runs from Python, uninstrumented. A `.cpp` of `engine/src/` that no
test program compiles fails it too, named with a `Fix:` line, since its lines
would be in no total. Below the floor, the fix is the missing tests; a line left
out needs a comment saying why no test can reach it. `bazel coverage` was tried
and not kept (the spec's §6.9).

**The crash handler's tests.** The `crash` group
(`engine/tests/crash/test_handler.cpp`) crashes forked children, each under
`alarm(20)`, so a child that hangs (a fault inside a handler with its signal
blocked hangs on macOS) dies by SIGALRM and fails its test rather than
stalling the run. The alarm guards the ordinary builds only: under
ThreadSanitizer a hung child outlived it, and Bazel's timeout is the guard for
every build. The handler writes one report a process, then unhooks: it puts
back the action that was there before, runs it with the kernel's siginfo, and
is not called again. A previous handler may handle the signal, so the report and
its line on standard error say the signal reached sqlearn's handler, not that
the process crashed. A test faults inside the report through
`sq::crash::detail::fault_in_report`, which only the development copy compiles
(`SQ_CRASH_TEST_HOOKS`, a test-only definition of `sq_group`), never the
module's. In the coverage flavour a child writes its profile before it dies,
since the coverage runtime writes at exit.

**Mutation testing.** The `mutate` row runs `//engine:mutate_test`
(`engine/bazel/mutate.bzl`): the `mutate` flavour compiles our sources with
Mull's plugin (Mull 0.39.1 from `@sq_mull`, its macOS arm64 release, the runner
and the plugin for LLVM 23, checked by their SHA-256), every mutant of
`engine/mull.yml`'s paths built into the objects, each off until mull-runner
turns it on; the test runs Mull on `test_core` and `test_raw`
(`validation/_mutate.py`) and judges the mutants of `src/core` and `src/raw`
(`--scope`). Both runs go into one report, so a mutant counts as killed when
either program kills it; mutants on lines no test reaches count. The programs
share one cache of results, made empty for the run and removed after it, so a
later program runs only what the earlier ones left alive, and nothing outlives
the run (`no-cache`). The compositor, the step contract, the built-in steps and
the selectors have their own test, `//engine:mutate_steps_test`, outside the row
and run by hand, about two hours
(`tools/bin/bazel test --config=llvm --config=mutate` with
`--test_tag_filters= --test_timeout=14400` on `//engine:mutate_steps_test`):
their tests link DuckDB, so in `mutate` their programs link the sanitized
DuckDB, the one the locked LLVM builds (`engine/bazel/duckdb/library.bzl`), with
its sanitizers' runtime (`SQ_MUTATE_DUCKDB_LINKOPTS`) and AddressSanitizer's
container-overflow check off (our mutated objects carry no sanitizer). The cheap
groups' programs run first and the compositor's last, about 40 seconds a run, in
two passes, its tests but the `[slow]` ones, then those on the mutants left
alive (`program::<Catch2 test spec>`). It runs and judges `src/select`,
`src/step`, `src/steps` and the compositor's `apply.cpp`, `diagnose.cpp`,
`inspect.cpp`, `learn.cpp` and `plan.cpp` (`--scope`, which narrows the
`includePaths` mull-runner reads); the rest of the compositor joins the scope as
its survivors are answered, by Task 14 of
[the plan](../plans/2026-12-18-native-engine-g3-part-4-contract.md) (546 of
1,973 survived over the whole compositor, a run of nearly three hours). The
bindings stay out: Mull runs programs, and the bindings are built only into the
module Python loads. A mutant run that takes too long is ended as timed out,
which counts as killed: that is how a mutant that loops for ever dies. Mull's
own limit is ten times a baseline run, under half a second for our programs, and
a stall on a busy machine exceeds it, so each run asks for a floor of ten
seconds (`--minimum-timeout`, `MINIMUM_TIMEOUT`). `engine/mull.yml` takes
`engine/src/` outside the bindings, and keeps a `survivors` list, each entry a
mutant (`<path under engine/>:<line>:<column>:<mutator>`) and its reason. The
test fails on a survivor the list does not name, on an entry whose mutant no
longer survives, so a line moved by an edit is named again, and on a report of
no mutant at all. A survivor is fixed with the test that kills it; it is kept
only when no test can tell it from the code (an equivalent mutant, or a leak
only LeakSanitizer sees). A test (`tests/validation/test__mutate.py`) fails if
`mull.yml` excludes more than the bindings. Mull re-reads each file's command
line and cannot parse a quoted definition with a space in it, so the build
identity reaches `core/version.cpp` as a header Bazel writes
(`engine/bazel/build_identity.hpp.in`, by `engine/bazel/identity.bzl`), not as
definitions. In `mutate` our objects name their sources by the checkout's path,
so a disk cache shared with another checkout makes the test fail naming that
path ([the stores](stores.md)).

`tests/engine/test_steady_memory.py` (`slow` alone: its target is
`:test_steady_memory_slow`, the full tier's) makes 100,000 calls of `count_rows`
and `build_identity` in a process of its own, in 10 rounds, reading its resident
set from `ps` twice after each: round 10's must be at most 5 % above round 2's
(a set that shrinks is no leak).

**The licence check.** `//tests/validation:test__licences`
(`validation/_licences.py`) checks `THIRD_PARTY.md` and `NOTICE` against Bazel's
facts of the module (`engine/bazel/licences.bzl`): every file compiled in lies
in a listed library, every licence is one ADR 0066 allows, each licence file has
the SHA-256 its row pins (a text a submodule bump changed is read again before
the row passes), and `_duckdb` links nothing from outside its build. `just test
local python` runs it by change, and `just build local package` runs it before
it copies the wheel. On Linux it also reads the linker's map: each static
library and object the compiler added to the link by itself lies in a row, as
libstdc++, libgcc and glibc's start files do (ADR 0066's amendment of
2026-12-01).

**The libraries check.** `just check local libraries`
(`validation/_libraries.py`, `//tests/validation:test__libraries`) reads the
five places a library is named (`THIRD_PARTY.md`'s tables, `.gitmodules`,
`tools/pixi.toml`, `MODULE.bazel`'s `bazel_dep`s and `pyproject.toml`'s
dependencies and groups) and fails, naming each, when a library has no row on
[the libraries page](libraries.md) or a row is left for one that is gone.

**The layering check.** A group's `deps` decide what a change to it reruns.
`//engine:layering_test` runs `validation/_layering.py` on Bazel's manifest of
the groups (`//engine:groups`, each group's name, folder, group dependencies
and files, `engine/bazel/layering.bzl`), with no list of allowed layers of its
own, and refuses, each with a `Fix:` line:

1. an include, in a group's files (`engine/src/<name>/`) or its tests
   (`engine/tests/<name>/`), of a group that is neither its own nor in its
   dependencies;
2. a dependency list that leaves out a group in the closure of those it names:
   it is not transitive;
3. a stale dependency, in no closure of the groups the group's own files
   include (its tests do not count), which makes a change rerun what it
   cannot affect;
4. a cycle of dependencies;
5. an include of a shared directory (`engine/src/bindings`) by a group;
6. an include, in a group's files or its tests, whose path starts with `..`:
   the fix is to include by the group's path from `engine/src`.

An include names a group when its path's first part is a group's name;
`"..."` and `<...>` count alike, and so does one in a comment. Bazel's own
`layering_check` feature refuses, besides, an include of a header no `deps`
entry declares.

## Benchmarks

`validation/_bench.py` gives each benchmark (an `engine/bench/` program, and a
page's script under `validation/benchmarks/`: `duckdb_builds`, `gram` and
`linalg`; the old Python's are in `old_python/validation/benchmarks/`) an
identity from Bazel's outputs (ruling 11 of part 7a's plan): a program's is its
own program's bytes in `release` (`bazel cquery --config=release`); a script's
is its bytes, each group of its `GROUPS`' closure with the bytes of its
`:<group>_module` archive in `release`, the module in `build/module/`, and the
Python it times (`src`, `validation` and the settings); the machine is in each.
`GROUPS` is held to Bazel's manifest of the groups (`//engine:groups`): a group
it has not (a typo) is refused on every platform, with a `Fix:` line; a group it
has whose archive Bazel does not build here leaves the script out, and
`just bench local <name>` says it is not built on this platform, naming the
group. A program Bazel does not build here (`bench_hardening` off macOS) is not
listed. `just dry=yes bench local all` lists the benchmarks whose identity has
no recorded run, with the time, cores and peak memory of the last run, and runs
nothing: it builds only the manifest, a file written at analysis. After the
benchmarks it lists one profile for each `bench_` program
(`profile bench_buffer  never run`, or `last 1.2 s`), due until a clean
`profile-<name>` record holds the identity of the program in `profile`.
`just bench local <name> deep` runs one after Tomas's go-ahead (ADR 0072): it
first builds what the benchmark measures with `bazel build --config=release`
(`python -m validation._bench labels release <name>`: a program, or a script's
manifest and archives, and the module by `just build local module` for a
script), and records the identity, the numbers and the load. Every program is
built in `release` and in `profile` by change, a `build_test` each
(`engine/bench/BUILD.bazel`, through the transitions of
`engine/bazel/release.bzl`), so a commit that breaks one fails; the full tier
runs them in its `dev` and `release` rows alone (tag `bench_build`), never again
with a sanitizer's or the locked LLVM's compiler. No check runs a benchmark. A
run is recorded as `loaded` when the machine was not idle just before it started
(the 1-minute load at or above a quarter of the cores, `validation/_load.py`),
or when the load after it, less the run's own share of it (its cores times
`1 - e^(-wall/60)`, as that is how much of it the average holds), is at or above
that: it is kept, but only a clean record clears "due" or gives the last
numbers, so the benchmark stays due. Only `python -m validation._bench run`,
called directly, refuses a program Bazel would rebuild (`--check_up_to_date` of
its `:<name>_in_<flavour>`) or has not built (with a `Fix:` line), since nothing
has built it. The records (`bench-<name>`, `profile-<name>`) are in
`sqlearn-checks/` of git's common directory, written and read by `_bench`
alone. The page is written by hand. The pages `explore-correlations`,
`explore-larger-than-memory` and `generators-on-many-threads` have no script, so
nothing lists them.

`just profile=yes bench local <name>` (after Tomas's go-ahead, ADR 0072) builds
the program with `bazel build --config=profile` and records it under samply
(`validation/_profile.py`:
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
deleted. The record `profile-<name>` (identity of the program in `profile`,
seconds, cores, `loaded`, both loads, the summary's path) clears the profile's
"due" when clean, as a benchmark's does. A failed samply, a program Bazel would
rebuild or has not built in `profile`, or a recording that cannot be summarised
saves no record and says why (with a `Fix:` line), and removes the directory.

`just bench local all` (`validation/_queue.py`) runs every due item on one
go-ahead from Tomas (ADR 0081, ADR 0072). It first builds in `release` what each
item measures, and in `profile` each program (Bazel's caches make it seconds
when nothing changed), then runs the queue, so an edit not yet built is never
taken for the last record's bytes; `due` alone (as under `dry=yes`) counts an
item as due when Bazel would rebuild its outputs (`--check_up_to_date`).
With nothing due it says `nothing is due`. A profile due and samply missing
stops it before anything is built or run (`Fix: brew install samply`). It waits
for an idle machine for at most 30 minutes (the 1-minute load below a quarter of
the cores, looked at every 30 s); never idle, it runs nothing, prints the load
and the threshold, and exits 3. The order is each name's benchmark and then its
profile when both are due; an item due alone runs alone. Before each later item
it waits for idle again for at most 5 minutes, since the previous item's own
threads linger in the 1-minute average; still busy, it stops, keeps what it
recorded and lists what is left (exit 1). A failed item (or one whose manifest
cannot be read) is reported and the queue goes on (exit 1 at the end). The
report has one line per item (`ran`, `failed (exit N)` or `not run`); a `ran`
line has its wall time and the load before and after, and a profile its
`compare.md` path.

## The validation runners

What the validation checks, its results, runners and data, how they run and when
they rerun: [Validation](validation.md).

## The hook tests

`tests/githooks/test_pre_commit.py`, `tests/githooks/test_pre_merge_commit.py`
and `tests/githooks/test_commit_msg.py` make real commits and merges in scratch
repositories that carry a copy of the hook; `tests/githooks/test_pre_push.py`
makes real pushes from one to a scratch remote, with a stand-in
`tools/bin/bazel` that notes its arguments
(`test //engine/bazel/tests:pins_test`) and passes or fails as it is told: a
failure refuses the push with Bazel's output, and a checkout without
`tools/bin/bazel` is refused with its `Fix:`. The pre-commit and
pre-merge-commit tests put a stand-in `just` first on `PATH`, which notes its
arguments and exits as it is told. The commit-message tests run the real
commitlint, lent the checkout's `tools/bin`. The four are cached targets, rerun
when a hook, the justfiles, commitlint's rules or the tools change (the
pre-commit and commit-message tests are `tree` targets, for `tools/bin` by
path); each hook's executable bit in git's index is checked by
`//:checks_cover_test`. `test_pre_commit_secrets.py` runs from a copy, with the
real `just` and gitleaks. They run on Python 3.12 alone, by change
(`just test local python`).

## Coverage

Coverage is reported, with missing lines shown and branches measured over
`sqlearn`. The floor, `fail_under = 95` in `pyproject.toml`, is enforced by
`//tests:coverage_test`, the `python-coverage` row of the full tier
(`just test local coverage`, macOS, Python 3.12): every file whose 3.12 target
runs from a copy, in one pytest under pytest-cov from their copies merged into
one root, then the slow tests of each file with a slow tier in a second pass
into the same data, with the floor judged after it (`engine/bazel/pytest.bzl`'s
`sq_pytest_coverage_test`). `just test local python` measures no coverage.
