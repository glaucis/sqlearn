---
type: task
tags: [bazel, python-tests, pytest, wheel, build-system, licences, migration, macos]
summary: "Implementation plan for part 3 of the move to Bazel: one py_test target per Python test file run from a copy of declared inputs, Bazel-built wheel with checks, licence facts, release version flag, and Python 3.13/3.14 full tier."
related: [docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/plans/archived/2026-12-03-bazel.md, docs/architecture/setup.md, docs/architecture/libraries.md, docs/architecture/stores.md, docs/architecture/testing.md, tests/conftest.py]
mdindex: [type=0ebb42, tags=74b311, summary=7721c1, related=ef6edb, qmd=6a54bf]
qmd: {metadata: {type: task, tags: [bazel, python-tests, pytest, wheel, build-system, licences, migration, macos], archived: true}}
---
# The move to Bazel, part 3: the Python tests, the wheel and its checks

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** on macOS, every Python test that survives the move runs under
Bazel's own Python, one target a test file, with today's tests passing and
skipping; an engine edit reruns only the tests that depend on the engine; and
Bazel builds the wheel from the module and checks it, beside the untouched
CMake build and `uv sync`.

**Architecture:** a macro of ours, `sq_pytest`, makes one `py_test` a test
file, run by a small pytest main of ours. Each target runs from a copy of the
files it declares (`sq_tree`), so the 52 files and nine validation modules
that find the repository by `Path(__file__).resolve()` find the declared files
alone, without one edit; a test that must read the working tree says so. A
skip nobody listed fails the target. The wheel is packed by a rule of ours
from part 2's site folder, checked by `validation/_wheel.py` without uv, and
the licence check reads what Bazel compiled and linked from a folder a rule
writes.

**Tech stack:** Bazel 9.3.3, rules_python 2.5.2 (its interpreters 3.12, 3.13
and 3.14, the hub `@sqlearn_pypi` read from `uv.lock`), pytest 9.2.0,
abi3audit, nanobind's stubgen and ruff from the lock, just and uv from the
machine.

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §5, §6.6, §6.7 and
§8's row 3; [the inventory](../../specs/archived/bazel-inventory.md), §1.5, §2,
§4 and §5; [the index plan](2026-12-03-bazel.md), "What each later part must
settle", part 3, and "Found by part 1's review", finding 2. The facts this plan
was written from were gathered on 2026-12-04 into
`.superpowers/sdd/part-3-facts.md` (scratch).

This plan has nine tasks.

## Global constraints

- Work on the branch `bazel-part-3` of this checkout, cut from the tip of
  `bazel-part-2` once part 2's task 8 is committed (part 2 is not merged into
  `main`; the merges wait for Tomas). The CMake build, its presets and
  `pyproject.toml` are not edited; `uv sync` keeps building the module, and
  the old commands stay the judge of the branch.
- A test file is not edited to make it pass under Bazel. A failure under
  Bazel is fixed in the macro, the main, a declared input or the
  environment; where a test file must change, the task names it and says why.
  Behaviour inside `validation/` changes only where a task names the module.
- No new Python package: every package a target takes is the lock's, through
  `@sqlearn_pypi`. If one turns out to be needed, stop and bring it to Tomas
  (ADR 0001: `uv add`, his call).
- Nothing a Bazel test runs reads or writes `.venv`, `.venvs`, `build/`,
  `engine/build/`, `dist/` or uv's cache, but where a task names the read;
  `HOME` is the test's own.
- A skip under Bazel is a failure unless the target lists it with its reason;
  a deselected test is listed with its reason. Both lists are shown to Tomas
  in the index plan.
- macOS arm64 alone. Every new `select` on the system fails elsewhere with a
  `Fix:` line saying Linux is part 4 (`sq_on_macos`).
- Nothing downloads after the fetch a task names: every new package and
  interpreter is pinned in `MODULE.bazel.lock`, builds run with
  `--lockfile_mode=error`, and the Python tests run with the network off.
- `--strip=never` stays global in `.bazelrc`.
- Every new store has its row on `docs/architecture/stores.md` in the commit
  that makes it (ADR 0082); none is expected: the copies live in Bazel's
  output base, already a store. Every package or interpreter Bazel now
  fetches is named in `docs/architecture/libraries.md`'s rules_python row in
  the commit that fetches it (`just check local libraries`).
- At a commit: the hook, and the tests of what the commit touches
  (`tools/bin/bazel test --test_tag_filters=-full //engine/... //tests/...`
  for a Bazel file, the `full` targets a task names run by their labels;
  `just test local python` for a file under `validation/` or `tests/`). No
  `just verify local` (the main session asks Tomas once, at the end), no push,
  no run on GitHub, no benchmark.
- British English in prose, American spelling in identifiers; no attribution
  line in a commit.

## Settled before this plan

Each is the agent's call, his to overrule, with what it rests on and what it
costs if it is wrong.

- **One target a test file, by a macro of ours with a pytest main of ours,
  not rules_python's `pytest_test`.** `pytest_test` needs `pytest-bazel`,
  `pytest-randomly` and `pytest-shard`, none of which is in `uv.lock`, and
  `pytest-randomly` reorders the tests: a new dependency and a change of
  behaviour. Our main is about 150 lines. If wrong: we keep that main, and
  sharding a slow file is ours to add.
- **A test runs from a copy of what it declares, `sq_tree`.** 52 test files
  and nine validation modules find the repository by
  `Path(__file__).resolve().parents[n]`; through Bazel's runfiles that
  resolves into the working tree, so every read would be undeclared and a
  changed file would not rerun the test. A copy of the declared files, real
  files in one folder, makes the same line find that folder, where an
  undeclared file is missing and the test fails naming it. No test file is
  edited. The copy is an output of Bazel, so it is read-only: a test that
  writes under the repository's root gets `writable = True`, and the main
  copies the copy into `TEST_TMPDIR` before it runs, its reason in a comment.
  If wrong: a copy a target (small, measured in task 9), and a test that
  reads outside the repository by an absolute path is not caught (review
  focus 1).
- **A test that must read the working tree says so: `tree = True`.** It runs
  from the source files, declares what it reads, and has
  `@sq_test_tools//:identity` among its inputs when it reads the installed
  tools (`tools/bin`, `tools/.pixi`). Only one whose reads cannot be named more
  narrowly than the repository, or that reads git's state of the checkout, is
  also tagged `external` and runs every time, as part 1's `pins_test` does.
  Each such target carries its reason in a comment.
- **A skip is a failure unless listed.** Under Bazel's reduced `PATH` and its
  own `HOME`, a test that finds no tool or no build skips quietly today's way;
  that would change the counts unseen. The main fails a target with an
  unlisted skip, and with a listed one that no longer skips. A test whose
  subject is CMake's build and cannot run under Bazel is deselected with its
  reason; the pass mark's count is today's less those, each shown to Tomas.
- **The root `tests/conftest.py` stays where it is, unedited, and is
  declared data of every target.** Its first hundred lines are the suite's
  setup (the locked tools on `PATH`, `SQ_TOOLS`, `SQ_PROVED`, the two autouse
  fixtures); the rest is the scratch engine of `_ctest`, deleted with it at
  part 7, which keeps the first part as the whole file. Moving it now would
  edit a file part 7 deletes and `test_tools_by_path.py`, which copies it, for
  no gain under Bazel: pytest loads it from the copy as `uv run pytest` loads
  it from the tree. It is a file of fate D read as data, not ported: the
  inventory's 15 deleted files still get no target. Likewise
  `tests/validation/conftest.py` (fate D) is
  declared for `test__bench.py` and `test__profile.py`, which use its
  `scratch` fixture; part 7 moves the fixture. If wrong: every target reruns
  when `tests/conftest.py` changes, which is rare.
- **The tests' tools: `@sq_test_tools`, a repository of its own.** It makes
  `just` and `uv`, found on the `PATH` Bazel's client sees (Homebrew's on this
  Mac: they are outside the lock, HANDOFF), and the checkout's `tools/bin`
  visible to the tests, and writes `identity`: the tools' identity with the
  versions of `just` and `uv`. Every Python test has it among its inputs. It
  is not added to the C++ toolchains' identity: a moved uv need not recompile
  the C++. **Part 1's finding 2 is fixed in the same task**: the tools'
  identity also names the packages installed under `tools/.pixi`
  (`conda-meta/*.json`), and fails with `Fix: bash tools/fetch.sh` when they
  are not the lock's, since a test now runs the installed tools by name. If
  wrong: one recompile of everything when the identity first changes (the
  step answered by ccache in seconds, measured in part 2).
- **The tests' environment, set by the main**: `PATH` is the tests' tools,
  then `/usr/bin:/bin:/usr/sbin:/sbin`; `HOME` is Bazel's `TEST_TMPDIR`;
  `GIT_CONFIG_GLOBAL` names `tests/bazel.gitconfig` (user `t`, email `t@t`,
  default branch `main`, no signing) and `GIT_CONFIG_NOSYSTEM=1`, where today
  a test's `git commit` reads Tomas's own configuration; `PYTHONPATH` carries
  the test's import path, so a child started as `sys.executable` sees what
  the test sees, as a `.venv` interpreter does; `PYTHONDONTWRITEBYTECODE=1`.
  `.bazelrc` runs tests with the network off
  (`test --sandbox_default_allow_network=false`, ADR 0006) and passes
  `DEVELOPER_DIR` through when it is set (`test --test_env=DEVELOPER_DIR`), as
  the tools' identity reads it. If wrong: a test that relied on a setting of
  his git configuration, or on a program of Homebrew's other than just and uv,
  fails, and the task names it.
- **Python 3.12 by change, 3.13 and 3.14 in the full tier, built in this part**
  (spec §6.7). One `python.toolchain` and one `pip.parse` into the same hub a
  version; a test on 3.13 is `<name>_py313`, tagged `full`; the git hooks'
  tests stay on 3.12 alone, as `just/test.just` runs them. The module stays
  one: built against 3.12's stable ABI (`cp312-abi3`), it serves every
  version, and task 8 proves the module and DuckDB's step land in the
  release's one folder whatever version a test asks for, before anything
  else of it is built.
- **The wheel is a rule of ours, `sq_wheel`, not rules_python's `py_wheel`.**
  `py_wheel` takes files, not part 2's site folder, sets `abi3` and the
  platform tag only by hand, and has no recipe for a binary wheel's checks.
  `sq_wheel` packs the site folder with a full `dist-info` (`METADATA`,
  `WHEEL`, `licenses/`, `RECORD`), the entries sorted and dated 1980-01-01, so
  the same inputs give the same bytes. `METADATA` is written once, by
  `sq_site`, from `pyproject.toml` and `README.md`, so `importlib.metadata`
  reads the same text in the site folder and in the installed wheel.
- **Stripping: the wheel strips nothing more.** The module's own link strips
  it (`-Wl,-x -Wl,-S`, as nanobind's does today, part 2's `sq_module`);
  scikit-build-core adds no strip today, and neither does `sq_wheel`.
  `--strip=never` stays global. A test holds the wheel's `_duckdb.abi3.so`
  to the module's bytes.
- **The wheel's smoke test without uv.** Today `_wheel.py` installs the wheel
  with `uv run --isolated --with <wheel>`, which needs uv's cache or the
  network. Under Bazel `_wheel.py --site-packages <folder>` makes a `venv` of
  the running interpreter, installs the wheel into it as an installer does
  (each member written where it belongs, each hash checked against `RECORD`),
  puts the lock's numpy beside it by a `.pth` file, and runs the same `SMOKE`
  from an empty folder with `-I`. uv's way stays for `just build local
  package` until part 7. If wrong: a fault only uv's installer would see is
  missed by Bazel's check; the old command still runs uv's until part 7, and
  task 6 sets the two wheels side by side.
- **The licence check reads Bazel's graph through a folder of facts.** A rule,
  `sq_licence_facts`, writes `compiled.txt` (every source and include folder
  of every compile behind the module, as `THIRD_PARTY.md`'s rows name places)
  and `link.txt` (every input of the module's link); `_licences.py` reads
  them where `compile_commands.json` and `build.ninja` are absent. The test
  `test_the_real_file_passes_against_the_wheels_build` runs unedited, with the
  folder in its copy at `build/bazel/`. The places are mapped when the rule
  runs, and a path it cannot place fails the build.
- **The release's version is a string flag, `//engine:version`**, default
  `0+unknown`, read by the build identity, the extension's describe file, the
  site's `METADATA` and the wheel's name. The release recipe (part 7) passes
  setuptools-scm's version; a commit changes no input. Task 6 measures that a
  flag given on the command line lands in the same output folders and does
  not rerun DuckDB's step; if it does not, it stops there and is brought to
  Tomas. `--stamp` and a workspace status command were not taken: they need
  setuptools-scm outside Bazel's Python before the build starts. This reaches
  past part 3's row (the stamp is the release recipe's, part 7): it is here
  because the wheel's name carries the version, and it is the first of this
  plan's rulings he may defer, the second commit of task 6 then dropped. No
  transition sets the flag: a transition that changes a Starlark setting
  builds in a folder of its own (the index plan's "A transition's output
  folder"), so DuckDB would be built twice; a stamped build is proved from
  the command line alone.
- **The stubs**: their comparison is
  `tests/engine/test_bindings.py::test_the_stubs_match_the_engines_module`,
  run by Bazel against Bazel's module with the lock's nanobind and ruff. The
  writer stays `just build local stubs` until part 7 puts Bazel's module into
  `.venv`.
- **What is ported**: the 52 test files of fates K and E (the inventory's
  §4); the files of fates D and R are listed as not ported, each with its
  fate. The R file `tests/engine/test_build.py` keeps running under the old
  commands; its rows on the module and the wheel get their Bazel homes in
  task 6. The three files of an ambiguous fate (`test__build_cache.py`,
  `test__layering.py`, `test__tests_report.py`) are ported, since their
  modules still exist.
- **`serial` becomes `exclusive`, the slow tier is full.** No test is marked
  `serial` today; the macro takes `exclusive`. A file with slow tests makes a
  second target, `<name>_slow`, running `-m slow`, tagged `full`; the first
  runs `-m "not slow"`, and the main fails it when that expression deselects
  a test and the target has no `_slow` twin, so a slow test is never dropped
  unseen.

## What this part asks of the machine and the network

- **Two fetches from the network.** Task 2: the lock's wheels the tests
  import for 3.12 (pytest, pyyaml, hypothesis, mpmath, pandas, abi3audit,
  ruff, nanobind and their dependencies). Task 8: rules_python's interpreters
  for 3.13 and 3.14, and the same wheels for each. Each pinned in
  `MODULE.bazel.lock`; the main session says so in the handoff.
- **Today's counts, taken with today's commands**: the 52 files under
  `uv run` on 3.12, about 4 minutes on every core (task 2); on 3.13 and 3.14,
  each `uv sync --locked` into `.venvs/py3.1x` first, which builds the module
  with CMake when that environment's build is missing (minutes each), then
  about 4 minutes of tests (task 8).
- **One recompile of everything** after task 1 changes the tools' identity:
  the C++ in a minute or two, DuckDB's step answered by ccache.
- **Several runs of `//tests/...`**, a few minutes each, cold then warm.
- No push, no run on GitHub, no benchmark. `just verify local` runs only at
  the end, by the main session, on Tomas's word.

## Review focus

1. **A test reads outside what it declares and passes from the cache after
   that file changed**: an absolute path outside the repository
   (`~/.cache/sqlearn`, `/opt/homebrew`), a tree-mode test's undeclared file,
   a validation module's `Path.cwd()`. Task 2's `tree_test` holds that a copy
   holds the declared files alone, as regular files; task 9 runs
   `//tests/...` afresh (`--nocache_test_results`) beside a cached run, and a
   test that passed cached and fails afresh is a missed input.
2. **A target passes having run nothing**: an unlisted skip, a stale listed
   skip, a file that collects no test, a test file no target names. Task 2's
   `pytest_main_test` breaks each; `sq_pytest_files` fails at loading on a
   file neither ported nor listed.
3. **Bazel's wheel is not today's wheel**: other members, tags or metadata,
   a binary stripped twice, a version that is not the flag's. Task 6's
   `wheel_test`, `wheel_members_test`, `metadata_test` and `installed_test`,
   and its comparison with `dist/*.whl`.
4. **An engine edit reruns a tooling test, or misses an importer**: a data
   filegroup that takes `engine/**`, an importer without the module among its
   deps. Task 9 sets the targets that ran after one engine edit beside
   `rdeps` of the edited file, and names every target that declares a file of
   `engine/`.
5. **Python 3.13 or 3.14 builds the module or DuckDB a second time.** Task
   8's folder measurement first, and its count of `SqDuckdbStep` and
   `CppLink` actions of the module across the three versions.

## The files

| Path | What it is |
|---|---|
| `engine/bazel/toolchain/identity.bzl` | the tools' identity, with what is installed (part 1's finding 2) |
| `engine/bazel/toolchain/installed.bzl`, `installed_test.bzl` | the comparison of the installed packages with the lock, and its unit tests |
| `engine/bazel/toolchain/test_tools.bzl` | `sq_test_tools`, the repository of the tests' tools and their identity |
| `engine/bazel/tree.bzl` | `sq_tree`, the copy a test runs from |
| `engine/bazel/pytest.bzl` | `sq_pytest` and `sq_pytest_files` |
| `engine/bazel/pytest_main.py` | the main every Python test target runs |
| `engine/bazel/tests/pytest/` | the tests of the main and the copy, with their fixtures |
| `tests/bazel.gitconfig` | the git configuration of the tests under Bazel |
| `BUILD.bazel`, `validation/BUILD.bazel`, `tools/BUILD.bazel` | the files every test target declares |
| `tests/BUILD.bazel`, `tests/{validation,checks,docs,githooks,engine}/BUILD.bazel` | one target a test file |
| `engine/bazel/metadata.py` | `METADATA` from `pyproject.toml` and `README.md`, for `sq_site` |
| `engine/bazel/wheel.bzl`, `engine/bazel/wheel.py` | `sq_wheel` and its packer |
| `engine/wheel/BUILD.bazel`, `engine/wheel/*_test.py`, `installed_checks.py` | the wheel and its tests |
| `engine/bazel/licences.bzl`, `engine/bazel/licence_facts.py` | `sq_licence_facts` and its mapper |
| `validation/_wheel.py`, `validation/_licences.py` | the smoke test without uv; the facts folder read |

---

### Task 1: The tests' tools, and what is installed, in the tools' identity

**Files:**

- Create: `engine/bazel/toolchain/installed.bzl`,
  `engine/bazel/toolchain/installed_test.bzl`,
  `engine/bazel/toolchain/test_tools.bzl`,
  `engine/bazel/tests/test_tools_test.sh`
- Modify: `engine/bazel/toolchain/identity.bzl`,
  `engine/bazel/toolchain/BUILD.bazel` (the unit tests),
  `engine/bazel/tests/BUILD.bazel`, `MODULE.bazel`,
  `docs/architecture/setup.md` (the section on Bazel: what the identity
  holds, and that just and uv join it for the tests)

**Interfaces:**

- Produces, in `installed.bzl`: `sq_installed_problems(locked, installed)`.
  `locked` is the list `_locked()` returns (`<url> <sha256>` lines);
  `installed` the names of the files of `tools/.pixi/envs/default/conda-meta`
  ending `.json`. A locked package is `<name>-<version>-<build>` from its
  URL's last part without `.conda` or `.tar.bz2`; an installed one the file's
  name without `.json`. Returns a list of strings, one a package missing or
  extra, the last line `Fix: bash tools/fetch.sh`; empty when the two sets are
  equal.
- Changes: `@sq_tools_identity`'s material gains one line a package
  installed (`installed <name>`, sorted); the rule fails with
  `sq_installed_problems`' lines when it returns any, and watches the folder
  `conda-meta` (`rctx.watch_tree`).
- Produces: `@sq_test_tools`, made by `sq_test_tools` (`local = True`,
  `environ = ["PATH", "DEVELOPER_DIR"]`), with:
  - `bin/just` and `bin/uv`, links to the programs `rctx.which` finds on the
    client's `PATH`, each failing when missing with `Fix: brew install just`
    (uv: `brew install uv`); the resolved program of each is watched;
  - `tools_bin`, a link to the checkout's `tools/bin`, failing with
    `Fix: bash tools/fetch.sh` when it is missing;
  - `versions`, the two lines `just --version` and `uv --version` print;
  - `identity`, the SHA-256 of `@sq_tools_identity//:identity` and `versions`;
  - the targets `:bin` (the two links), `:tools_bin`, `:versions`,
    `:identity`, visible to all.

- [x] **Step 1: Write the failing tests.**
  - `installed_test.bzl` (bazel_skylib's `unittest`):
    `same_packages_test` (no problem); `missing_package_test` (a locked
    `clang-21.1.0-h1234_0` not installed: one line naming it, then the `Fix:`
    line); `extra_package_test` (one installed, not locked);
    `rebuilt_package_test` (the same name and version, another build string:
    both named).
  - `test_tools_test` (an `sh_test` with `@sq_test_tools//:bin`,
    `:versions`, `:identity` and `:tools_bin` as data): `bin/just --version`
    and `bin/uv --version` print the two lines of `versions`; `identity` is
    64 hexadecimal digits and a line; `tools_bin` leads to a folder holding
    `cmake`, `ccache` and `gitleaks`.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/bazel/toolchain:all
  //engine/bazel/tests:test_tools_test` → fail to load: no `installed.bzl`,
  no `@sq_test_tools`.
- [x] **Step 3: Write `installed.bzl`, change `identity.bzl`, write
  `test_tools.bzl`, add `@sq_test_tools` to `MODULE.bazel`**, then
  `tools/bin/bazel mod deps --lockfile_mode=update` (no download: the rule is
  local).
- [x] **Step 4: Run** the tests of step 2 → pass. Then
  `uptime; /usr/bin/time -p tools/bin/bazel build //engine/...` → everything
  recompiles once, since the identity changed; write the time, the load and
  the step's ccache hits (`CCACHE_DIR=~/.cache/sqlearn/duckdb-ccache
  tools/bin/ccache --show-stats`) for task 9's "Measured".
- [x] **Step 5: Break on purpose**: make `sq_installed_problems` ignore an
  extra package → `extra_package_test` fails; point `test_tools.bzl`'s
  `versions` at `just --help` → `test_tools_test` fails. Put both back. Then
  the watch, which no unit test reaches (`tools/.pixi` is in `.bazelignore`):
  copy one file of `tools/.pixi/envs/default/conda-meta/` to
  `zz-planted-0-0.json` beside it → `tools/bin/bazel build
  //engine/src/core:all` fails with the extra package and
  `Fix: bash tools/fetch.sh`; delete it → the build passes, nothing
  recompiled.
- [x] **Step 6: Run** `tools/bin/bazel test //engine/...` → as many pass as
  before this task, plus the new ones.
- [x] **Step 7: Commit**: `build: the tests' tools and what is installed in
  the tools' identity (#106)`.

### Task 2: One target a test file, run from a copy of what it declares

**Files:**

- Create: `engine/bazel/tree.bzl`, `engine/bazel/pytest.bzl`,
  `engine/bazel/pytest_main.py`, `engine/bazel/tests/pytest/BUILD.bazel`,
  `engine/bazel/tests/pytest/pytest_main_test.py`,
  `engine/bazel/tests/pytest/tree_test.py`,
  `engine/bazel/tests/pytest/fixtures/` (one small test file a case below),
  `tests/bazel.gitconfig`, `tests/BUILD.bazel`,
  `tests/validation/BUILD.bazel`, `validation/BUILD.bazel`,
  `tools/BUILD.bazel`
- Modify: `BUILD.bazel` (`:pyproject`, a filegroup of `pyproject.toml`
  alone; `README.md` and the licence files exported),
  `engine/bazel/BUILD.bazel` (`pytest_main.py` exported),
  `engine/bazel/python/BUILD.bazel` (its visibility widened to
  `//tests:__subpackages__`), `engine/module/BUILD.bazel` (`:site_lib` is
  public already; `:_duckdb`'s outputs visible to `//tests:__subpackages__`
  and `//engine/wheel:__pkg__`), `.bazelrc` (the two `test` lines),
  `MODULE.bazel.lock`, `docs/architecture/libraries.md` (the rules_python
  row: the packages the tests take)

**Interfaces:**

- Consumes: `@sq_test_tools` (task 1); `//engine/module:site_lib` (part 2);
  `sq_on_macos` (`engine/bazel/python/package.bzl`).
- Produces: `sq_tree(name, srcs, placed = {})`, a rule whose one output is the
  folder `<name>`, holding each file of `srcs` copied (a regular file, never
  a link) at its place in the repository: a file of the main repository at
  its `short_path`; a file of a local repository at that repository's path in
  `MODULE.bazel` (`duckdb_python` → `engine/duckdb-python`, `cpptrace`,
  `catch2`, `rapidcheck` → `engine/third_party/<name>`), from one table
  `_LOCAL_REPOSITORIES`; `placed` maps a label to a place of its own. It
  fails at analysis on a file of another repository, and on two files given
  one place, each with a `Fix:` line.
- Produces: `SQ_SUITE`, the list of labels every copy holds: `//:pyproject`,
  `//validation:sources` (every `.py` of `validation/`, never `tests.json` or
  `environment.json`), `//tests:suite` (`tests/conftest.py`,
  `tests/_justfile.py`, `tests/public_api.py`, `tests/public_api.txt`,
  `tests/assumed/**`, `tests/bazel.gitconfig`), `//tools:locked`
  (`pixi.lock`, `pixi.toml`, `links.txt`, `expected.toml`, `checksums.txt`,
  `images.txt`, `fetch.sh`, `commitlint`, a script, not a folder; never
  `bin/` or `.pixi/`, which `.bazelignore` hides anyway).
  None of them names a file of `engine/`.
- Produces: `sq_pytest(name, src, data = [], deps = [], tree = False,
  external = False, imports_sqlearn = False, slow = False, exclusive = False,
  writable = False, allowed_skips = {}, deselect = {}, placed = {},
  size = "medium")`:
  - copy mode (the default): `<name>_tree`, an `sq_tree` of `src`, `SQ_SUITE`,
    `data` and `placed`; tree mode: no copy, `data` and `SQ_SUITE` as runfiles,
    and `@sq_test_tools//:identity` among them;
  - `<name>`, a `py_test` with `main = "//engine/bazel:pytest_main.py"`,
    `legacy_create_init = 0`, deps `//tests:requirements` (every hub package
    the suite imports: pytest, pyyaml, numpy, mpmath, hypothesis, pandas,
    abi3audit, nanobind, ruff, behind `sq_on_macos`) and, when
    `imports_sqlearn`, `//engine/module:site_lib`; data the copy (or the
    files), `@sq_test_tools//:bin`, `:tools_bin`, `:identity`; tags
    `external` when asked, `exclusive` when asked;
  - `<name>` runs the marks `not slow`; when `slow`, `<name>_slow`: the same
    with the marks `slow`, tagged `full`, `size = "large"`,
    `timeout = "long"`;
  - `allowed_skips` and `deselect` map a test's id (`<file>::<test>`, with its
    parameters) to a reason, and fail at loading when a reason is empty.
- Produces: `sq_pytest_files(files, not_ported, options = {})`: one
  `sq_pytest` a file of `files` (`glob(["test_*.py"])` in each package), named
  as the file without `.py`, with `options[file]` as its arguments; a file in
  `not_ported` (file → its fate and reason, as `"D: the scratch CMake engine
  of _ctest"`) gets no target; loading fails when a file is in neither, or
  when `not_ported` names a file that is not there.
- Produces: `engine/bazel/pytest_main.py`, run as
  `pytest_main.py --root <copy | tree> --file <place> --marks <expression>
  --tools <bin> --tools-bin <tools_bin> --gitconfig <file>
  [--slow-twin] [--writable] [--allowed-skip <id>] [--deselect <id>]`. It
  resolves the root (the copy's real path, or in tree mode the checkout the
  test file's real path lies in; with `--writable`, a copy of the copy made
  in `TEST_TMPDIR`),
  sets the environment of "Settled before this plan", `chdir`s into the root,
  sets `SQ_TOOLS` to the real path of `tools_bin`, and runs
  `pytest.main([<root>/<file>, "-c", <root>/pyproject.toml, "--rootdir",
  <root>, "-p", "no:cacheprovider", "-m", <marks>, "--junitxml",
  $XML_OUTPUT_FILE, --deselect ...], plugins=[guard])`. The guard fails the
  run, each with a `Fix:` line, on a skip not allowed, an allowed skip that
  did not skip, a `--deselect` or `--allowed-skip` id that names no collected
  test (pytest ignores an unknown `--deselect` silently), a test the marks
  `not slow` deselected when `--slow-twin` is not given, and a run that
  collected or ran no test (pytest's exit 5 is 1). xfails are not skips.

- [x] **Step 1: Today's counts, before anything changes.** On the branch's
  first commit, with today's commands (`uv run`, the module of `uv sync`):

  ```
  uv run --locked pytest -n auto -m "not slow" -p no:cacheprovider \
    --junitxml=.superpowers/sdd/part-3-baseline-312.xml <the 52 files>
  uv run --locked pytest -p no:xdist -m slow -p no:cacheprovider \
    --junitxml=.superpowers/sdd/part-3-baseline-312-slow.xml <the 52 files>
  ```

  (the slow tier alone, as `validation/_pytest_sets.py`'s third pass runs
  it: its larger-than-memory tests are not run beside others).

  The 52 files are the inventory's §4 rows of fates K and E (the list in
  `.superpowers/sdd/part-3-facts.md`, §2.1, and this plan's tasks 3 to 5).
  Write `.superpowers/sdd/part-3-counts.py` (scratch, never committed; run
  with `uv run --locked python`): given baseline JUnit files and the folder
  `tools/bin/bazel info bazel-testlogs`
  prints, it lists for each test file today's passed and skipped beside
  Bazel's passed, skipped and failed, and every test id in one and not the
  other, less the ids of a file of deselections it is given; it exits 1 on
  any difference. Expected today: no skip among the 52 files on this Mac
  (all 17 of `validation/tests.json`'s skips are in R files); if some, they
  are listed. Write the totals for task 9.
- [x] **Step 2: Write the failing tests** in `engine/bazel/tests/pytest/`:
  - `pytest_main_test` (a `py_test` that runs the main as a child on fixture
    files, each in a scratch copy with a `pyproject.toml` of one
    `[tool.pytest.ini_options]` line): a file of two passing tests → exit 0
    and a JUnit file with two passes; a test that skips, unlisted → exit 1,
    its id and `Fix:` in the output; the same, listed → 0; listed, and the
    test passes → 1, "no longer skips"; a file with no test → 1, "collected
    no test"; `--deselect` of one of two → 0, one pass; `--deselect` of an
    id the file does not hold → 1; a file with one test marked `slow`, run
    with the marks `not slow` and no `--slow-twin` → 1, naming it; the same
    with `--slow-twin` → 0; a test writing a file at the root of a scratch
    copy made read-only, as Bazel's are → 1 without `--writable`, 0 with
    it; inside the test,
    `HOME` is under `TEST_TMPDIR`, `git config user.email` says `t@t`, a child
    `sys.executable -c "import pytest"` succeeds, and `PATH` starts with the
    tools' folder.
  - `tree_test` (a `py_test` over `tree_test_subject`, an `sq_tree` of one file
    of this package, `//tools:locked`'s `pixi.lock` and
    `@duckdb_python//:external/duckdb/extension/loader/static_extension_autoregister.cpp`,
    an exported file of a local repository, placed by `_LOCAL_REPOSITORIES`):
    the copy holds exactly those three paths, the third at
    `engine/duckdb-python/external/duckdb/extension/loader/`; none is a link; a
    file's `Path.resolve().parents` reach the copy's folder before the checkout.
- [x] **Step 3: Run** `tools/bin/bazel test //engine/bazel/tests/pytest:all` →
  fail to load: no `pytest.bzl`.
- [x] **Step 4: Write `tree.bzl`, `pytest.bzl`, the main, the filegroups and
  the `.bazelrc` lines**, then `tools/bin/bazel mod deps
  --lockfile_mode=update`: this fetches the wheels `//tests:requirements`
  names, once.
- [x] **Step 5: Run** → both pass. Then `tools/bin/bazel build //engine/...`
  followed by `tools/bin/bazel test //engine/bazel/tests/pytest:all`: the
  second prints no "discarding analysis cache" line (the new `test` lines of
  `.bazelrc` must not split `build` from `test`; if they do, write them as
  `common` lines and ask again).
- [x] **Step 6: The two first targets.** In `tests/BUILD.bazel`:
  `sq_pytest_files(files = glob(["test_*.py"]), options =
  {"test_environment.py": {"imports_sqlearn": True, "slow": True}})`. In
  `tests/validation/BUILD.bazel`: `sq_pytest_files` with every file of fate D
  in `not_ported` with its fate, and the other 29 surviving files but
  `test__load.py` with "ported by task 3 of part 3". Run
  `tools/bin/bazel test //tests:all //tests/validation:test__load` → three
  targets pass (`test_environment`, `test_environment_slow`, `test__load`),
  and `part-3-counts.py` finds their ids and counts equal to today's.
- [x] **Step 7: Break on purpose and see each fail**, then put it back:
  - the main's guard made to pass every skip → `pytest_main_test` fails;
  - the guard's slow-twin check taken out → `pytest_main_test` fails;
  - `sq_tree` made to symlink in place of copying → `tree_test` fails;
  - `imports_sqlearn` taken off `test_environment.py` → its target fails on
    `import sqlearn`;
  - `tests/validation/test__scratch.py` added, holding one test, and named
    nowhere → loading `//tests/validation:all` fails naming it; deleted.
- [x] **Step 8: Run** `tools/bin/bazel test //engine/...` → as before, with
  the new tests.
- [x] **Step 9: Commit**: `test: one Bazel target a Python test file, run from
  a copy of what it declares (#106)`.

If a copy cannot keep `Path(__file__).resolve()` inside it (Bazel hands a
test its tree as a link the resolution follows back into the checkout), stop
and write what was found under "Waiting on Tomas" in the index plan: the way
on is one edit of the 52 files, each finding the root through one helper.

### Task 3: The tests of the tooling, `tests/validation/`

**Files:**

- Modify: `tests/validation/BUILD.bazel`; `validation/BUILD.bazel`,
  `BUILD.bazel`, `tools/BUILD.bazel` only for new filegroups
- Test: the 29 files below

**Interfaces:**

- Consumes: `sq_pytest_files`, `sq_pytest`'s arguments, `SQ_SUITE` (task 2).
- Produces: one target a file: `test___main__`, `test__bench`,
  `test__build_cache`, `test__cases`, `test__command`, `test__coverage`,
  `test__crash_report`, `test__fuzz`, `test__github_caches`, `test__hygiene`,
  `test__layering`, `test__libraries`, `test__licences`, `test__llvm`,
  `test__load` (task 2), `test__manylinux`, `test__mutate`, `test__places`,
  `test__profile`, `test__queue`, `test__remote`, `test__runner`,
  `test__stores`, `test__tests_report`, `test__tools`, `test__wheel`,
  `test__words`, `test_duckdb_builds`, `test_gram_benchmark`,
  `test_linalg_benchmark`, in `//tests/validation`.

How a file is ported, the same loop for every file of tasks 3 to 5. Take it
out of `not_ported`, run its target, and read each failure:

1. a file missing under the copy (`FileNotFoundError`, an assertion on a
   path) → declare the narrowest filegroup that holds it, never `glob(["**"])`
   and never a folder of `engine/` unless the test reads the engine's sources,
   which its comment then says;
2. a skip → give the test what it lacked (a tool through `@sq_test_tools`, a
   file, a placed file), or tree mode when it reads the installed tools, or a
   deselection with its reason when its subject is CMake's build;
3. a program not found → it comes through `@sq_test_tools` or `/usr/bin`; a
   new one there is named in the commit's message;
4. `import sqlearn` or `import duckdb` fails → `imports_sqlearn = True`;
5. a write under the root fails (`PermissionError`: the copy is read-only)
   → `writable = True`, its reason in a comment; a tree-mode test that
   writes into the checkout (git's index) and is refused by the sandbox →
   brought to the main session, never `no-sandbox` without its word;
6. anything else → mattpocock diagnosing-bugs; never an edit of the test.

Known before the run, from the facts file (each confirmed or corrected):

| File | What it reads that the copy lacks | Way |
|---|---|---|
| `test__bench.py`, `test__profile.py` | `tests/validation/conftest.py`'s `scratch` | declared |
| `test__crash_report.py` | the module's map in `build/<cache tag>/` | `placed`: `//engine/module:_duckdb.map` at `build/cpython-312/_duckdb.map`; `imports_sqlearn` |
| `test__layering.py` | `engine/build/llvm-dev`, CMake's configured build | deselect `test_the_real_engine_has_no_problems`: its subject goes at part 7; Bazel's `layering_check` holds the property (spec §6.4) |
| `test__licences.py` | `build/*/compile_commands.json` | deselect `test_the_real_file_passes_against_the_wheels_build` until task 7 |
| `test__tools.py` | `tools/.pixi`, every file (`test_the_real_tools_hold`) | tree mode |
| `test__manylinux.py` | the locked `ld.lld`, `clang`, `llvm-readelf` | tree mode |
| `test__build_cache.py` | `ccache` on `PATH` | the tools' folder |
| `test_gram_benchmark.py`, `test_linalg_benchmark.py`, `test_duckdb_builds.py` | the module | `imports_sqlearn` |
| `test__wheel.py`, `test___main__.py`, `test__command.py` | `justfile`, `just/*.just`, `just` | declared; `just` through `@sq_test_tools` |

- [x] **Step 1: Port the 29 files** by the loop above, folder by folder,
  committing nothing until all pass.
- [x] **Step 2: Run** `tools/bin/bazel test //tests/validation:all` → every
  target passes; `part-3-counts.py` over this folder → today's ids and counts,
  but the two deselections, which go into a file of deselections
  (`.superpowers/sdd/part-3-deselected.txt`) and, with their reasons, into the
  index plan's "Waiting on Tomas" at task 9.
- [x] **Step 3: No file of the engine**: `tools/bin/bazel query
  'kind("source file", deps(//tests/validation:all) except
  deps(//engine/module:_duckdb)) intersect //engine/...'` (the module's own
  sources taken out: an importer depends on them, as it should) lists
  `//engine/bazel:pytest_main.py` and only what a comment in the BUILD file
  names; write the list for task 9.
- [x] **Step 4: Break on purpose**: take `justfile` out of `test__wheel`'s
  data → it fails naming the file; take `placed` off `test__crash_report` →
  it fails on its unlisted skip, "no map here yet". Put both back.
- [x] **Step 5: Run** `just test local python` → passes: the old command still
  judges, and nothing it reads changed but the BUILD files.
- [x] **Step 6: Commit**: `test: the tooling's Python tests under Bazel
  (#106)`.

### Task 4: The checks', the docs' and the hooks' tests

**Files:**

- Create: `tests/checks/BUILD.bazel`, `tests/docs/BUILD.bazel`,
  `tests/githooks/BUILD.bazel`
- Modify: `BUILD.bazel`, `tools/BUILD.bazel` only for new filegroups
- Test: the 12 files below

**Interfaces:**

- Consumes: as task 3.
- Produces: `//tests/checks:test_justfile`, `:test_tools_by_path`,
  `:test_tools_fetch`, `:test_workflows`; `//tests/docs:test_commands`,
  `:test_conf`, `:test_links`, `:test_site`;
  `//tests/githooks:test_commit_msg`, `:test_pre_commit`,
  `:test_pre_commit_secrets`, `:test_pre_merge_commit`. Not ported, each with
  its fate: `checks/test_actions.py`, `test_pins_check.py` (R),
  `test_engine_groups.py`, `test_tasks.py` (D).

Known before the run: `test_tools_by_path.py` skips its `fetched` tests
without `tools/bin` in the root and copies `tests/conftest.py` (tree mode,
with `@sq_test_tools//:identity`); `test_pre_commit_secrets.py` needs `just`
and `gitleaks` on `PATH`, and the hook tests and `test__hygiene.py`'s
neighbour `test_commit_msg.py` need `commitlint` (the tools' folder);
`test_links.py` reads every Markdown file and every file a link names
(likely tree mode and `external`: its reads are the repository's);
`test_workflows.py` and `test_justfile.py` start `just` and git on the
repository's `justfile` and `.github/`.

- [x] **Step 1: Port the 12 files** by task 3's loop.
- [x] **Step 2: Run** `tools/bin/bazel test //tests/checks:all
  //tests/docs:all //tests/githooks:all` → pass; `part-3-counts.py` over the
  three folders → today's ids and counts. Each tree-mode and `external`
  target has its reason in a comment.
- [x] **Step 3: Break on purpose**: `tools_bin` left off the tests' `PATH`
  and `SQ_TOOLS` left unset in the main (the root `conftest.py` puts
  `SQ_TOOLS` first on `PATH` by itself, so both must go) →
  `test_pre_commit_secrets` fails on its unlisted skip, not a quiet pass;
  take `.githooks/pre-commit` out of `test_pre_commit`'s data →
  it fails naming the file. Put both back.
- [x] **Step 4: Run** `just test local python` → passes.
- [x] **Step 5: Commit**: `test: the checks', docs' and hooks' Python tests
  under Bazel (#106)`.

### Task 5: The engine's Python tests, and the stubs

**Files:**

- Create: `tests/engine/BUILD.bazel`
- Modify: `engine/src/bindings/BUILD.bazel` and any other package whose
  sources a test reads (an exported filegroup of its sources),
  `engine/bazel/third_party/duckdb_python.BUILD` (DuckDB's `src/include`,
  `scripts/null.txt` and `scripts/append_metadata.cmake`, for
  `test_extension.py`), `BUILD.bazel` (`src/sqlearn/_native.pyi` exported)
- Test: the 9 files below

**Interfaces:**

- Consumes: as task 3; `//engine/module:site_lib`.
- Produces: `//tests/engine:test_bindings`, `:test_bound_types`,
  `:test_crash_report`, `:test_extension`, `:test_gram_memory`,
  `:test_linalg_memory`, `:test_package`, `:test_raw_layer`,
  `:test_steady_memory` (and `:test_steady_memory_slow`). Not ported:
  `test_build.py`, `test_coverage.py`, `test_pins.py`, `test_presets.py`,
  `test_sanitizers.py`, `test_sqllogic.py`, `test_tidy.py` (R),
  `test_groups_manifest.py` (D).

Known before the run: every file but `test_bound_types.py` and
`test_raw_layer.py` imports sqlearn or duckdb (`imports_sqlearn`);
`test_bound_types.py` reads `engine/src/bindings`, and `test_raw_layer.py`
every source of `engine/src` (they depend on the engine's sources, as they
should: their comments say so); `test_extension.py` needs `cc` (`/usr/bin`),
the locked `cmake`, and DuckDB's `src/include`, `scripts/null.txt` and
`scripts/append_metadata.cmake` (from `@duckdb_python`, placed by
`_LOCAL_REPOSITORIES`); `test_bindings.py`'s stub test runs
`sys.executable -m nanobind.stubgen` and `-m ruff` with the copy as its
folder, and needs `src/sqlearn/_native.pyi` declared.

- [x] **Step 1: Port the 9 files** by task 3's loop. If the test's
  `sys.executable -m ruff` finds no ruff binary in Bazel's hub, the fix is
  in the main or
  `//tests:requirements` (the wheel's script folder on `PATH`), named in the
  commit, never in the test.
- [x] **Step 2: Run** `tools/bin/bazel test //tests/engine:all` → pass;
  `part-3-counts.py` → today's ids and counts.
- [x] **Step 3: The stubs, broken on purpose**: one character of a signature
  changed in `src/sqlearn/_native.pyi` → `//tests/engine:test_bindings`
  fails, "Fix: just build local stubs", and no other target of
  `//tests/...` reruns but those that declare the file and those with
  `imports_sqlearn` (the site holds `sqlearn/_native.pyi`, as the wheel
  does). Put it back.
- [x] **Step 4: Run** `tools/bin/bazel test //tests/...` → every target of
  tasks 2 to 5 passes; `part-3-counts.py` over all of them → today's ids and
  counts, less the deselections.
- [x] **Step 5: Run** `just test local python` → passes.
- [x] **Step 6: Commit**: `test: the engine's Python tests and the stubs'
  comparison under Bazel (#106)`.

### Task 6: The wheel, its checks, and the release's version

Two commits: the wheel and its checks, then the version.

**Files:**

- Create: `engine/bazel/metadata.py`, `engine/bazel/wheel.bzl`,
  `engine/bazel/wheel.py`, `engine/wheel/BUILD.bazel`,
  `engine/wheel/metadata_test.py`, `engine/wheel/wheel_members_test.py`,
  `engine/wheel/wheel_test.py`, `engine/wheel/installed_test.py`,
  `engine/wheel/installed_checks.py`
- Modify: `engine/bazel/site.bzl` (the full `METADATA`), `validation/_wheel.py`
  (`--site-packages`, `install`), `validation/BUILD.bazel` (`:lib`, a
  `py_library` of the same files as `:sources`, so a `py_test` imports
  `validation`), `engine/BUILD.bazel` (the flag and `:version_file`),
  `engine/bazel/identity.bzl`, `engine/bazel/duckdb/static_extensions.bzl`,
  `engine/extension/BUILD.bazel` (and its `describe_test`'s arguments),
  `engine/module/BUILD.bazel`, `engine/module/module_imports_test.py` (its
  version from an argument), `docs/specs/bazel.md` (§6.6: how the release
  is stamped)
- Test: `tests/validation/test__wheel.py`

**Interfaces:**

- Consumes: `//engine/module:site`, `:_duckdb.abi3.so` (part 2);
  `sq_pytest`'s main for nothing: the wheel's tests are plain `py_test`s with
  `sq_on_macos` deps.
- Produces: `engine/bazel/metadata.py`, run by `sq_site` as
  `metadata.py <pyproject.toml> <README.md> <version> <out>`: `METADATA`
  in today's fields and order (Metadata-Version 2.4, Name, Version, Summary,
  Author-Email, License-Expression, one License-File a file, one Classifier
  a line, Requires-Python, one Requires-Dist a dependency,
  Description-Content-Type `text/markdown`, a blank line, the README).
- Produces: `sq_wheel(name, site, licences, python_tag = "cp312", abi_tag =
  "abi3", platform_tag = "macosx_27_0_arm64")` in `wheel.bzl`, under
  `sq_release_transition`: one output, `sqlearn-<version>-<tags>.whl`, the
  version read from the site's `dist-info` name; it holds every file of the
  site folder, the site's `dist-info/METADATA`, `WHEEL` (Wheel-Version 1.0,
  `Generator: sqlearn (engine/bazel/wheel.py)`, Root-Is-Purelib false, the
  one Tag), `licenses/LICENSE`, `licenses/NOTICE`,
  `licenses/THIRD_PARTY.md`, and `RECORD` last (each file's
  `sha256=<urlsafe base64, no padding>` and size, `RECORD,,`); entries sorted,
  dated 1980-01-01 00:00:00, mode 0644 (0755 for the binary), deflated.
  `//engine/wheel:wheel`, macOS only.
- Produces, in `validation/_wheel.py`: `install(wheel: Path, into: Path,
  site_packages: Sequence[Path]) -> Path`, which makes a venv of
  `sys._base_executable` at `into` (`venv` without pip), writes each member
  of the wheel into its `site-packages` after checking it against `RECORD`
  (a member missing from `RECORD`, or a hash that differs, is refused with a
  `Fix:` line), writes `sq_dependencies.pth` naming `site_packages`, and
  returns the venv's Python; and `main(["--site-packages", <folder>, ...,
  wheel])`, whose smoke runs `SMOKE` with that Python, `-I`, from an empty
  folder, in place of uv. Without the option, `main` is today's.
- Produces: `//engine/wheel:wheel_test`, a `py_test` (`wheel_test.py`, deps
  `//validation:lib` and the hub's numpy and abi3audit) calling
  `validation._wheel.main(["--site-packages", <numpy's folder>, <wheel>])`,
  numpy's folder being `Path(numpy.__file__).parents[1]` of its own
  interpreter (the static findings, abi3audit, the smoke), tagged `full`;
  `:wheel_members_test` (the binary equals
  `//engine/module:_duckdb.abi3.so` byte for byte; the members are the site
  folder's files and the six of `dist-info`, nothing else);
  `:metadata_test` (the site's `METADATA` holds each field of
  `pyproject.toml`'s `[project]` and the README as its body);
  `:installed_test` (the wheel installed with `_wheel.install`, then
  `installed_checks.py` run by the venv's Python, `-I`), tagged `full`.
- Produces: `//engine:version`, a `string_flag`, default `0+unknown`;
  `SQ_UNSTAMPED_VERSION` stays as that default's one constant. The build
  identity, `sq_extension_describe` and `sq_site` read the flag's value in
  place of a `version` argument; `//engine:version_file`, a small rule,
  writes the value to a file, which `module_imports_test` and
  `//engine/extension:describe_test` take as their expected version.

The rows of `tests/engine/test_build.py` (fate R) that part 3 owns, and their
home here (the Python file stays until part 7 deletes its subject):

| Today's test | Its home under Bazel |
|---|---|
| `test_duckdb_is_sqlearns_build` | `installed_checks.py`: DuckDB 2.0.1 at `8d78114e90`, `duckdb/__init__.py` in sqlearn's `RECORD`, no distribution named duckdb |
| `test_the_official_extensions_are_compiled_in` | `installed_checks.py`: the four `STATICALLY_LINKED`, and a JSON, a Parquet and a time-zone query answer |
| `test_the_module_and_the_wheel_target_macos_27` | `module_shape_test` (`minos 27.0`, part 2) and `installed_checks.py` (the installed `WHEEL`'s tag ends `-macosx_27_0_arm64`) |
| `test_without_the_module_import_sqlearn_says_why_and_how_to_fix`, `test_a_module_that_is_not_sqlearns_build_is_refused` | `installed_checks.py`, the same two cases |
| `test_the_wheel_is_built_in_isolation` | no home: its subject, `uv build`'s isolation, goes at part 7; Bazel's wheel is an action's output from declared inputs; a line under "Properties retired" then |
| `test_the_module_needs_no_libstdcxx`, `test_the_module_keeps_its_library_to_itself` | part 4 (Linux) |
| the stamp's, the build pins', `test_only_clangs_module_holds_its_library` | no home: CMake's and uv's, gone at part 7 |

- [x] **Step 1: Write the failing tests of the first commit.**
  - In `tests/validation/test__wheel.py`:
    `test_a_wheel_is_installed_from_its_record_without_uv` (a small wheel
    made in the test, holding a stand-in `sqlearn` and `duckdb` that answer
    `SMOKE`, installed with `install`; `main(["--site-packages", ...])` says
    it is sound, and no `uv` is started: a `uv` on `PATH` that fails is not
    reached); `test_a_member_not_in_the_record_is_refused` and
    `test_a_member_whose_hash_differs_is_refused` (each `Fix:`);
    `test_the_installed_check_imports_nothing_of_the_checkout` (a `sqlearn/`
    in the current folder is not the one imported).
  - The four tests of `engine/wheel/`, as their interfaces say.
- [x] **Step 2: Run** `just test local python` (the four new ones fail:
  no `install`) and `tools/bin/bazel test //engine/wheel:all` (fails to
  load: no `wheel.bzl`).
- [x] **Step 3: Write `metadata.py`, the full `METADATA` in `sq_site`,
  `sq_wheel`, its packer, `install` and the option.**
- [x] **Step 4: Run both** → pass. Then `tools/bin/bazel test
  //engine/module:all //tests/...` → as before: the site's new `METADATA`
  changes nothing a test reads but its fields.
- [x] **Step 5: Bazel's wheel beside today's**, once: `unzip -l` and the
  `dist-info` texts of `bazel-bin/engine/wheel/*.whl` beside `dist/*.whl`
  (`just build local package` makes one when it is missing or stale). The
  same 74 members but the `dist-info` folder's name; `METADATA` equal but its
  Version; `WHEEL` equal but its Generator; every member of the site the
  same bytes but `_duckdb.abi3.so` (part 2's `-O3` finding) and
  `duckdb/_version.py` if its version line differs. Write each difference,
  explained, into the index plan's "Measured".
- [x] **Step 6: Break on purpose**: `sq_wheel` made to strip the binary
  (`strip -x` on its copy) → `wheel_members_test` fails; the platform tag
  `macosx_26_0_arm64` → `wheel_test` fails on the static findings; one byte
  of a member's hash in `RECORD` → `installed_test` fails, "Fix:"; one
  classifier dropped by `metadata.py` → `metadata_test` fails. Put each back.
- [x] **Step 7: Commit**: `build: the wheel packed by Bazel and checked
  without uv (#106)`.
- [x] **Step 8: Write the failing test of the second commit**:
  `module_imports_test` and `//engine/extension:describe_test` take
  `$(rootpath //engine:version_file)` as their expected version, in place of
  the constant `0+unknown`. Run `tools/bin/bazel test //engine/module:all
  //engine/extension:all` → fails to load: no `//engine:version_file`. No
  test target builds under a transition that sets the flag (see "Settled
  before this plan"): the stamped build is proved from the command line in
  step 10.
- [x] **Step 9: Write the flag, `:version_file` and the three readers.**
- [x] **Step 10: The flag's folder and its reruns, measured.** After a warm
  `tools/bin/bazel build //engine/wheel:wheel`:
  `tools/bin/bazel test --//engine:version=9.9.9 //engine/wheel:all
  //engine/module:module_imports_test //engine/extension:describe_test
  --execution_log_json_file=<scratch>/stamped.json` → the tests pass with
  `9.9.9` (the installed `sq.version()` starts `sqlearn 9.9.9`), the wheel
  is `sqlearn-9.9.9-cp312-abi3-macosx_27_0_arm64.whl`, the log has no
  `SqDuckdbStep`, and `tools/bin/bazel cquery --//engine:version=9.9.9
  //engine/module:site --output=files` puts the site in
  `darwin_arm64-fastbuild-release`. Write the actions that ran into
  "Measured". If the step ran, or the folder has `-ST-`, stop and bring it
  to Tomas. Then `tools/bin/bazel build //engine/wheel:wheel`, the flag
  gone, answers from the disk cache.
- [x] **Step 11: Break on purpose**: `sq_extension_describe` made to keep
  `SQ_UNSTAMPED_VERSION` → step 10's stamped `describe_test` fails; put it
  back. Then run `tools/bin/bazel test --test_tag_filters=-full
  //engine/... //tests/...` → pass, the unstamped version everywhere.
- [x] **Step 12: Commit**: `build: the release's version, one flag read by
  the identity, the extension and the wheel (#106)`.

### Task 7: The licence check, read from Bazel's graph

**Files:**

- Create: `engine/bazel/licences.bzl`, `engine/bazel/licence_facts.py`
- Modify: `engine/bazel/module.bzl` (the link's inputs as an output),
  `engine/module/BUILD.bazel` (`:licence_facts`), `validation/_licences.py`,
  `tests/validation/BUILD.bazel` (the deselection goes; the facts placed),
  `THIRD_PARTY.md` only if a place of Bazel's build has no row, which the
  commit then names
- Test: `tests/validation/test__licences.py`

**Interfaces:**

- Consumes: the module's deps (part 2), the step's
  `//engine/bazel/duckdb:report/compile_commands.json` (part 2's task 4; its
  visibility widened to `//engine/module:__pkg__` if it is not).
- Produces: `sq_module`'s second output group `link`: the file
  `<name>.link`, one input of its link a line, as the linker gets it
  (objects, archives, `-framework` and `-l` names; `-force_load` unwrapped).
- Produces: `sq_licence_facts(name, module, step_report)`, in
  `licences.bzl`, with an aspect over the module's deps that collects, from
  every C and C++ library, its `srcs` and the include folders of its
  `CcInfo`; its action runs `licence_facts.py` into the folder `<name>`:
  - `compiled.txt`: one place a line, sorted, every source and include folder
    of Bazel's compiles and of the step's report: a source of the main
    repository at its path; of a local repository at its place
    (`_LOCAL_REPOSITORIES`, task 2); a generated file or folder under
    `bazel-out/<configuration>/bin/` as `<build>/<rest>`; a package of the
    hub as `<the hub's folder>/site-packages/<rest>`, which the rows'
    `*/site-packages/...` patterns read; the SDK's and the compiler's
    folders as they are. An include folder that is Bazel's
    `_virtual_includes/<target>` is its package's folder. A path it cannot
    place fails the action, naming it, with a `Fix:` line;
  - `link.txt`: the module's link inputs, each output of Bazel written
    relative to the folder, so it lies inside the build, and anything else
    as the link names it.
  `//engine/module:licence_facts`.
- Changes, in `_licences.py`: `compiled(build, repo)` returns the lines of
  `compiled.txt` when the build holds it; `link_inputs(build)` the lines of
  `link.txt` when the build holds no `build.ninja`; `_builds(repo)` takes a
  `build/*/` holding either `compile_commands.json` or `compiled.txt`.
  Everything else is today's.

- [x] **Step 1: Write the failing tests** in `test__licences.py`:
  `test_a_facts_folder_is_read_as_a_build` (a scratch `build/bazel/` with
  `compiled.txt` naming a source of a row and `link.txt` of one archive inside
  it: no problem); `test_a_place_of_the_facts_in_no_row_fails`;
  `test_a_foreign_archive_in_the_facts_link_fails` (an absolute
  `/opt/homebrew/lib/libz.a` in `link.txt`, the same message as
  `build.ninja`'s case). And `licence_facts_test`, a `py_test` in
  `engine/module/` over the facts: `compiled.txt` names
  `engine/src/core/parse_version.cpp`, a file of
  `engine/duckdb-python/external/duckdb/src`, nanobind's `src`; holds no
  `bazel-out/` and no `external/`; `link.txt` holds no absolute path but
  under `/usr/lib`, `/System/` or Xcode.
- [x] **Step 2: Run** `just test local python` (the three fail) and
  `tools/bin/bazel test //engine/module:licence_facts_test` (fails to load).
- [x] **Step 3: Write the output group, the aspect, the rule, the mapper and
  `_licences.py`'s reads.**
- [x] **Step 4: The real check under Bazel**: in
  `tests/validation/BUILD.bazel`, `test__licences` loses its deselection and
  gains `placed = {"//engine/module:licence_facts": "build/bazel"}`, with the
  licence texts it reads declared (`THIRD_PARTY.md`, `NOTICE`, each row's
  licence file of `@duckdb_python` and `@cpptrace`). Run
  `tools/bin/bazel test //tests/validation:test__licences
  //engine/module:licence_facts_test` → pass. A row missing, or a place
  `THIRD_PARTY.md` does not cover, is a finding: brought to the main session,
  which writes the row only after the licence is read (the one edit of
  `THIRD_PARTY.md` this task may make), never a row to make it pass.
- [x] **Step 5: Break on purpose**: one row of `THIRD_PARTY.md` deleted in a
  scratch edit → `test__licences` fails under Bazel naming its files; the
  mapper made to keep `external/` paths → `licence_facts_test` fails; an
  absolute archive appended to `link.txt` by the mapper → the real check
  fails, "linked into _duckdb". Put each back.
- [x] **Step 6: Run** `just test local python` and `just build local package`
  → pass: the CMake build's licence check is today's.
- [x] **Step 7: Commit**: `build: the licence check reads what Bazel compiled
  and linked (#106)`.

### Task 8: Python 3.13 and 3.14, in the full tier

**Files:**

- Modify: `MODULE.bazel`, `MODULE.bazel.lock`, `engine/bazel/pytest.bzl`
  (`python_versions`), `engine/bazel/release.bzl` (only if step 2 needs it),
  `engine/bazel/python/package.bzl` (its comment: one hub, three versions),
  `tests/githooks/BUILD.bazel`, `docs/architecture/libraries.md` (the
  rules_python row: the interpreters 3.13 and 3.14 and their wheels, with
  their licences), `docs/architecture/setup.md`

**Interfaces:**

- Consumes: everything of tasks 2 to 5.
- Produces: `python.toolchain` for 3.13 and 3.14, 3.12 staying the default;
  one `pip.parse(hub_name = "sqlearn_pypi", python_version = <v>, uv_lock =
  "//:uv.lock")` a version.
- Changes: `sq_pytest(..., python_versions = ["3.12", "3.13", "3.14"])`: for
  each version but 3.12, `<name>_py313` and `<name>_py314` (and
  `<name>_slow_py31x`), each with `python_version` set and tagged `full`; the
  copy is shared, but for a target whose `placed` names a place with
  `{cache_tag}` in it (the map, `build/{cache_tag}/_duckdb.map`), which gets
  one copy a version (`<name>_py313_tree`), the map at that version's tag.
  `tests/githooks` passes `python_versions =
  ["3.12"]`, as `just/test.just` leaves them out on the others.

- [x] **Step 1: Write the failing test**: in `tests/BUILD.bazel`,
  `test_environment` with the three versions, and
  `//engine/bazel/tests:python_versions_test`, a `py_test` with
  `python_version = "3.13"` asserting `sys.version_info[:2] == (3, 13)` and
  that `importlib.metadata.version("numpy")` is the lock's for 3.13. Run →
  fails to load: no toolchain for 3.13.
- [x] **Step 2: Where the module lands, measured first.** Add the toolchains
  and the hubs, `tools/bin/bazel mod deps --lockfile_mode=update` (the
  fetch), then, nothing built, `tools/bin/bazel cquery
  'deps(//tests:test_environment_py313)' --output=files | grep
  engine/module/site` → one path, in `darwin_arm64-fastbuild-release`, no
  `-ST-`. If it has `-ST-` (the test's transition changes a Starlark
  setting, and the module and DuckDB's step lie under it):
  `sq_release_transition` also sets
  `@rules_python//python/config_settings:python_version` back to the value
  the command line leaves it (its default, read with `tools/bin/bazel cquery
  @rules_python//python/config_settings:python_version --output=build`, not
  the string `3.12`, which would differ from the top level's and make a
  folder of its own), a `sq_release_folder_test` is added over the site as
  `//tests:test_environment_py313` reaches it, and the query is asked again;
  if it still has `-ST-`, stop and bring it to Tomas. Write the table into
  the index plan's "Measured".
- [x] **Step 3: Write `python_versions`.**
- [x] **Step 4: Today's counts on 3.13 and 3.14.** For each version `v`:
  `UV_PROJECT_ENVIRONMENT=.venvs/py$v UV_PYTHON=$v uv sync --locked`, then
  the two runs of task 2's step 1 in the same environment
  (`UV_PROJECT_ENVIRONMENT=.venvs/py$v UV_PYTHON=$v uv run --locked pytest
  ...`, the JUnit files `part-3-baseline-$v.xml` and
  `part-3-baseline-$v-slow.xml`) over the 52 files less `tests/githooks/`.
  (`uv sync` builds the module with
  CMake when that environment's build is missing: minutes.)
- [x] **Step 5: Run** `tools/bin/bazel test //tests/... --test_tag_filters=full`
  → every `_py313` and `_py314` target passes; `part-3-counts.py` against
  each version's baseline → the same ids and counts, less the deselections.
  `tools/bin/bazel aquery 'mnemonic("SqDuckdbStep|CppLink",
  deps(//tests:test_environment + //tests:test_environment_py313 +
  //tests:test_environment_py314))' --output=summary` counts one
  `SqDuckdbStep` and one link of `_duckdb.abi3.so` across the three
  versions.
- [x] **Step 6: Break on purpose**: `python_version` dropped from
  `python_versions_test` → it fails on the version; the map of
  `test__crash_report_py313` placed at `cpython-312` in place of
  `{cache_tag}` → it fails on its unlisted skip, "no map here yet". Put both
  back.
- [x] **Step 7: Commit**: `test: the Python tests on 3.13 and 3.14 in the
  full tier (#106)`.

### Task 9: The pass mark, the measurements, and the pages

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Part 3, as built",
  "Measured", the tick, "Properties retired", "Waiting on Tomas", what parts
  4, 5 and 7 inherit), `docs/specs/bazel.md` (§6.7: the copy, tree mode, the
  skip rule; §6.6 if task 6 changed it), `docs/architecture/setup.md`
  (running the Python tests and building the wheel with Bazel),
  `docs/architecture/testing.md` (the Python tests under Bazel, beside the
  old commands), `docs/architecture/stores.md` (the repository cache's
  size, measured again with three interpreters and their wheels in it),
  `HANDOFF.md`

**Interfaces:**

- Consumes: every target of tasks 1 to 8.

- [x] **Step 1: Every surviving test passes, with today's counts.**
  `tools/bin/bazel test //tests/...` (every tier) → every target passes;
  `part-3-counts.py` against the three baselines → the same ids passed and
  skipped as today, but the deselections. Write the totals a version, and
  the lists of deselected tests, allowed skips, tree-mode and `external`
  targets, each with its reason, into "Measured" and "Waiting on Tomas".
- [x] **Step 2: An engine edit reruns only what depends on the engine.** The
  tests warm, change one character of the message "the matrix is 0 × 0" in
  `engine/src/linalg/matrix.cpp` (`gram/moments.cpp` has no message);
  `uptime`; `/usr/bin/time -p tools/bin/bazel test //tests/...
  --test_tag_filters=-full`. The targets that ran (not "(cached)") are
  exactly `tools/bin/bazel query 'kind(py_test, rdeps(//tests/...,
  //engine/src/linalg:matrix.cpp)) except
  attr(tags, full, //tests/...)'`, and that set is the targets with
  `imports_sqlearn` and those whose comment says they read the engine's
  sources; every other target answered from the cache. No `SqDuckdbStep`
  ran. Then the same after one line of `validation/_load.py`: only the
  targets that declare it ran. Take both edits out.
- [x] **Step 3: The daily loop beside today's**, both after the same edit of
  step 2, the load recorded: Bazel's run of step 2 against `just test local
  python` (which rebuilds the module with `uv sync`, then runs every test).
  If Bazel's is the slower, it is brought to Tomas (spec §2's anti-goal).
  Then `tools/bin/bazel test //tests/...` a second time, nothing changed.
- [x] **Step 4: A missed input, looked for.** `tools/bin/bazel test
  //tests/... --nocache_test_results` → every target passes as it did from
  the cache.
- [x] **Step 5: Bazel's wheel passes the wheel's checks**:
  `tools/bin/bazel test //engine/wheel:all //tests/validation:test__licences`
  → pass; the commands and their lines into "Measured".
- [x] **Step 6: The old commands still judge**: `just check local all`,
  `just test local python`, `just test local engine`, `just test local sql`,
  `tools/bin/bazel test //engine/...` → pass. Name each in the report.
- [x] **Step 7: Write the pages**: the index plan's "Part 3, as built" with
  every departure from this plan's text and its reason, the tick; under
  "Properties retired", `test_the_wheel_is_built_in_isolation`'s line for
  part 7; the new home of each inventory §5 property part 3 touched whose
  test was in a file of fate D (`:686`, a build with no test fails:
  `pytest_main_test`'s empty-file case; `:425`, the tooling tests' inputs:
  the copy and `tree_test`) or R (`test_build.py`'s rows: task 6's table);
  under "What each later part must settle": part 4 (the hub for
  Linux's two platforms, `sq_wheel`'s manylinux tags and the repair,
  `licence_facts.py`'s map on Linux, `test_build.py`'s two Linux rows), part
  5 (the Python coverage gate under Bazel), part 7 (`tests/conftest.py` cut
  to its first part, `scratch` moved out of `tests/validation/conftest.py`,
  the stubs' writer, the release recipe passing `--//engine:version`, uv's
  smoke path deleted, `validation/_tests_report.py` and `tests.json`); the
  setup and testing pages; `HANDOFF.md`.
- [x] **Step 8: Commit**: `docs: part 3 of the move to Bazel, measured
  (#106)`.

Then the main session: a fresh reviewer over the whole branch; Tomas asked
once for `just verify local` before the merge, with its cost (17 minutes);
the merge waits for his word, after part 2's; this plan archived in the
work's last commit.

If a surviving test cannot pass under Bazel with today's outcome by any
declared input, tree mode or a reasoned deselection, or the engine edit
reruns a target that does not depend on the engine and cannot be narrowed,
part 3's pass mark is missed: stop, and write what was found under "Waiting
on Tomas" in the index plan.
