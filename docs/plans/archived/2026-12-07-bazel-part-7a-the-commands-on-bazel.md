---
type: plan
tags: [bazel, build-system, cut-over, justfile, checks, tiers, uv]
summary: "Plan of part 7a of the move to Bazel, the first quarter of the cut-over: every type of just's one grammar run by Bazel (checks by their tags, the tests by change and the full tier's rows), checks.yml on Bazel, verify's three depths and dry= on Bazel's caches, the module put into .venv by one command while uv sync compiles nothing, the bench queue's identity from Bazel, buildifier in fmt and the hook, clangd on Bazel's database, and a last task measuring the pass mark's two timings before anything is deleted. It holds the constraints, rulings and files the four plans of part 7 share."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7b-the-workflows-on-bazel.md, docs/plans/archived/2026-12-07-bazel-part-7c-the-deletions.md, docs/plans/archived/2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md, docs/specs/archived/justfile.md, docs/adr/0008-just-task-runner.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/architecture/testing.md, docs/architecture/stores.md, docs/architecture/setup.md]
---
# The move to Bazel, part 7a: the commands on Bazel

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Part 7's goal:** the cut-over (spec §8, row 7). `just` runs everything
through Bazel; `uv sync` compiles nothing and one command puts Bazel's module
into `.venv`; the CMake build of our code and every tool and test of fate D or
R are deleted, each property re-homed or retired; the old workflows run on
Bazel; the docs, the ADRs and `CLAUDE.md` state the new rules. The pass mark:
"no CMake file of ours left but DuckDB's step's project and OpenBLAS's build;
`uv sync` compiles nothing, one command puts Bazel's module into `.venv`;
`just verify local` under 30 s after one changed line of a C++ test file,
under 3 minutes after one of a group's source, both measured; every property
of the inventory's §5 has its test or its line under 'Properties retired'".
**The 30 s is now 45 s**: Tomas, 2026-12-08, relayed by the coordinating
session, on task 9's miss (41.2 s median, rerun 40.1 s): "Raise the mark to 45
s". The checkpoint was measured against 30 s and missed; under 45 s it is met.

Twenty-two tasks are past one plan's size, so part 7 is four plans, run one
after the other on the one branch `bazel-part-7`, in one nested session, the
tasks numbered across all four:

- **this one, 7a** (tasks 1 to 9): the commands on Bazel, `checks.yml` with
  them, the module in `.venv`, and last the checkpoint that measures the pass
  mark's two timings before anything is deleted;
- [**7b**](2026-12-07-bazel-part-7b-the-workflows-on-bazel.md) (tasks 10 to
  13): the workflows on Bazel, macOS among GitHub's places;
- [**7c**](2026-12-07-bazel-part-7c-the-deletions.md) (tasks 14 to 18): the
  properties' homes, then the deletions;
- [**7d**](2026-12-07-bazel-part-7d-the-docs-and-the-pass-mark.md) (tasks 19
  to 22): the docs, the ADRs, the measurements, the pass mark and the merge.

**7a's goal:** every task and type of `just <task> <where> <what ...> [fast |
deep | sweep]` with `<where>` `local` runs Bazel (or, for the types that stay
outside it, spec §6.12, the commands they run today); `checks.yml` calls them;
`verify` is one by-change Bazel run with the plain checks beside it, `deep`
the full tier's rows, `sweep` both compared; `uv sync` compiles nothing and
`just build local module` puts Bazel's module into `.venv`; and, once every
other task of 7a is in, the two timings of the pass mark are measured (task
9), so a miss stops the part before 7c deletes anything.

**Architecture:** one module of ours, `validation/_bazel.py`, turns a
command's Bazel types into one `bazel query` (each type a query expression on
tags or packages), one `bazel test` (or `build`) over the labels it names,
and the closing table from Bazel's build events; `_command.py` keeps the
grammar, the words' reading and the table, and loses its memory. The full
tier's types are rows of `engine/bazel/full.sh`, part 5's script, which
learns to run one row and to take cached results. The module reaches `.venv`
as an editable install made by a build backend of our own in the checkout
(pure Python, nothing compiled), whose `.pth` names `src/` and `build/module/`,
the folder `just build local module` fills from Bazel's site folder.

**Tech stack:** Bazel 9.3.3 (`query`, `test`, `--target_pattern_file`,
`--skip_incompatible_explicit_targets`, `--check_tests_up_to_date`,
`--build_event_json_file`, `--nocache_test_results`), just 1.59, uv 0.13
(PEP 517 and 660 through an in-tree backend, `backend-path`), setuptools-scm
10.3.4 (already locked), buildifier 10.2.0 (already pinned), the locked LLVM's
clangd.

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §5 (the two tiers,
"Until the cut-over"), §6.6 (the module, the wheel and the environment: "At part
7 uv stops building sqlearn"), §6.7, §6.8, §6.9, §6.10 (the commands), §6.11,
§6.12 (what stays outside Bazel), §7, §8's row 7, §9 ("How the module reaches
`.venv`, at part 7"); [the inventory](../../specs/archived/bazel-inventory.md),
§2 (every piece and its fate), §3, §4, §5 (the properties), §6, §7 (the docs
that name commands); [the index plan](2026-12-03-bazel.md), "What each later
part must settle" (every item that names part 7), "Found by part 1's review"
(finding 3), "Properties retired", "Waiting on Tomas"; the justfile's spec
[`docs/specs/justfile.md`](../../specs/archived/justfile.md) (the grammar, §5).

The sections below up to "The files" are shared: 7b, 7c and 7d refer to them
and do not repeat them.

## Global constraints

- Work on the branch `bazel-part-7` of this checkout, cut from `main` at
  `0bfa0b8` or later (part 8 merged). One controller in the checkout
  (`HANDOFF.md`'s trap: two controllers once wrote the same files). No
  worktree: the hook needs the built module.
- **Nothing is deleted before its replacement is proven, and `main` stays
  green at every commit.** The order is the plans' order: 7a puts every
  command on Bazel beside the old code, which stays in the tree and keeps its
  own tests passing; 7b moves the workflows, each proven by a run on GitHub
  before the old one goes; 7c deletes, and each deletion step names first the
  replacement's proof (a command run in 7a, a run of 7b, a row of task 14's
  table) and runs it on the commit before the `git rm`. Within one task a
  path may be replaced and its old form removed in the same commit only when
  the task's own test proves the new path first (task 3 does this for `uv
  sync`). Every commit on the branch passes the checks of what it touches
  (below); a commit that touches a Bazel file, `.bazelrc`, a toolchain or a
  workflow also runs both Linux places by change before its task is called
  done (**[GitHub]**), and both Windows places when it adds or deletes a test
  target or touches a select Windows reads.
- **The skip lists move with the targets.** A task that adds or deletes a
  test target edits `engine/bazel/skipped_on_linux.txt` and
  `engine/bazel/skipped_on_windows.txt` (and, from task 11,
  `skipped_on_macos.txt`) in the same commit, each line its section's, as
  parts 5 and 8 wrote them; the runs above prove them (`just runner bazel
  skipped` fails on a line missing or left over).
- **The checks at a commit**, for the weeks of part 7: the hook, `just fmt
  local all`, then the tests of what the commit touches. Until task 1 lands
  those are the old commands of `CLAUDE.md`; from task 1 on, `just check local
  all` and `just test local <types>` are Bazel's, and `tools/bin/bazel test
  --test_tag_filters=-full //...` on this Mac must pass, as many tests as
  before plus the new ones. Each commit's report names every command that ran
  and every failure.
- **Tomas's pre-authorisation, his word of 2026-12-04** ("I want you to manage
  all of it ... if you need permissions on GitHub like actions or change adr.
  Just do it"), as the coordinating session relays it: the pushes of
  `bazel-part-7`; the runs of `bazel.yml`, `checks.yml`, `site.yml` (by
  `workflow_dispatch`) and `scan.yml` on the branch that the tasks name;
  deleting this branch's and the merged branches' GitHub cache entries (task
  13), and `main`'s old CMake layers after the merge (task 22); ADR edits;
  `just verify local` at the part's end; the merge into `main` once the pass
  mark is met and a whole-branch review is clean. **Not** authorised: a tag, a
  release, a run of `release.yml`, a push to `main` but the merge, a
  benchmark (ADR 0072, no `just bench` but its `dry=yes`), `just verify local
  deep` (an hour; the full tier's rows run by `full.sh --place macos` where a
  task says, as parts 5, 6 and 8 ran them), any agent or session on a Fable
  model.
- **The stop rule.** A missed pass mark stops the part: the main session
  writes under "Waiting on Tomas" in the index plan and in `HANDOFF.md` what
  was measured, where the time went, what was tried and the ways on, and asks
  him. A timing missed at task 9's checkpoint stops the part there, before 7c
  deletes anything; the branch keeps what it built. After three failed fixes
  of one problem, stop and rethink (`CLAUDE.md`); then it is the stop rule's.
- **Nothing new without Tomas**: no new Python package, no new rule set, no
  new tool, no new GitHub action. The in-tree build backend (task 3) is code
  of ours, not a package; it is still listed under "Waiting on Tomas" (ruling
  3). A new store gets its row on `docs/architecture/stores.md` in the commit
  that makes it (ADR 0082): `build/module/` (task 3); a store that goes loses
  its row in the commit that stops making it.
- No benchmark (ADR 0072). The two timings of the pass mark (tasks 9 and 21)
  are measurements of the commands, not benchmarks: they run no benchmark
  program, need no idle machine, and record the load beside each number
  (ruling 1).
- Linux and Windows are built and tested on GitHub alone (ADR 0083); nothing
  here runs them on the Mac. macOS on GitHub (task 11) is a runner for the
  release's wheel and `just <task> macos`, never a place this Mac stops
  testing.
- Every `select` on the place comes from `engine/bazel/platforms.bzl`;
  `one_home_test` holds what is written once. Builds keep
  `--lockfile_mode=error`.
- Commit messages `type: ... (#106)`, the subject and each body line at most
  72 characters; no attribution line. British English in prose, American
  spelling in identifiers (`flavor`, not `flavour`, in names).
- A comment or doc that cites a file this part deletes is rewritten to stand
  without it in the commit that deletes the file (tasks 15 and 17 grep for
  them).
- Every run's id, its commit, result and minutes go into "Part 7a, as built"
  to "Part 7d, as built" in the index plan as each plan ends, with the
  departures from the plan and their reasons, as parts 5, 6 and 8 wrote
  theirs.

## Settled before this plan (for 7a, 7b, 7c and 7d)

Each is the agent's call, his to overrule, with what it rests on and what it
costs if it is wrong. Task 22 copies this list under "Waiting on Tomas". He
should read first rulings 1 to 8, 24 (the Linux wheel's AVX2 floor; its
premise corrected in 7c, below) and 27 (Windows stays outside `everywhere`).

1. **The pass mark, read.**
   - *No CMake file of ours* is: `git ls-files` outside the submodules lists,
     of `CMakeLists.txt`, `*.cmake` and `CMakePresets.json`, exactly
     `engine/bazel/duckdb/CMakeLists.txt` (DuckDB's step's project) and the
     three files it includes, `engine/cmake/pins.cmake`,
     `engine/cmake/ccache.cmake` and `engine/cmake/tools.cmake`, each left as
     it is (they are the step's project's now). *OpenBLAS's build* is
     OpenBLAS's own CMake in its submodule, which `engine/bazel/blas/step.sh`
     drives; `engine/cmake/blas.cmake` is ours and goes (task 17). The
     template `engine/cmake/build_identity.hpp.in` is no CMake file; it moves
     to `engine/bazel/build_identity.hpp.in`, so `engine/cmake/` holds the
     step's three alone. A test holds the list (task 17,
     `//engine/bazel/tests:cmake_files_test`).
   - *`uv sync` compiles nothing*: with an empty `UV_CACHE_DIR` (so uv must
     build sqlearn, not reuse a cached build), `uv sync --locked` into a
     scratch environment ends with the backend's build run (a marker the
     backend writes when `SQ_BACKEND_MARK` names a file) and no compiler,
     CMake, Ninja or ccache started: each of those names on `PATH` a
     stand-in that fails when called (task 3). *One command* is `just build
     local module`.
   - *The two timings*: `just verify local` (by change, task 6's form) on this
     Mac, Bazel's server and disk cache warm, after a passing run on the same
     tree; one line changed in `engine/tests/core/test_parse_version.cpp`
     (a new assertion that holds), then one line of
     `engine/src/core/parse_version.cpp` whose object changes (a character
     added to a refusal's text no test matches whole; the build events show
     `//engine/module:_duckdb`'s link executed). Each three times with a
     fresh line, the median the number, every run's wall time and the load
     (`uptime`) before and after it recorded. Core is the group every other
     depends on, so the second is the widest one-line change of a group. Rests
     on: spec §8's row 7; ADR 0072 (this runs no benchmark program). Costs: a
     run under load counts as it ran; a miss under load is rerun once with the
     load written, then it is the stop rule's.
   - *Every property*: the index plan's table "Inventory §5, line by line"
     (task 14), each row a Bazel label `bazel query` finds, or a line under
     "Properties retired".
2. **One Bazel run a command.** A command's Bazel types (below) become one union
   of query expressions, one `bazel query` naming the labels, and one
   `bazel test` over them (`--target_pattern_file`), in one flavour, with
   `--keep_going` and `--skip_incompatible_explicit_targets`; the full tier's
   types are `full.sh` rows, one Bazel run a row, as `full.sh` runs them today.
   A selection that names no test fails, as a build with no test failed
   (inventory §5; Bazel's exit 4, "no test targets", is a failure). Rests on:
   spec §6.10; part 6's tags; each Bazel run pays its analysis once (seconds),
   so one run a type would put most of the 30 s budget (then; 45 s since
   2026-12-08) into repeated analyses. Costs: a type's rows in the closing table
   are read back from the events by label (`_bazel.rows`), not by running it
   alone.
3. **The module reaches `.venv` as an editable install of our own backend.**
   `[build-system]` names `build-backend = "sqlearn_backend"` with
   `backend-path = ["engine/backend"]` and
   `requires = ["setuptools-scm==10.3.4"]` (already in the lock); the backend
   writes, for `build_editable`, a wheel holding `sqlearn.pth` (two lines: the
   checkout's `src` and `build/module`) and the dist-info with setuptools-scm's
   version; it gives the metadata alone for both kinds
   (`prepare_metadata_for_build_editable` and
   `prepare_metadata_for_build_wheel`, which `uv lock` asks for) and refuses
   `build_wheel` and `build_sdist` with a `Fix:` line naming `just build local
   package`. `just build local module` builds `//engine/module:site` and
   copies its binary, `duckdb/`, `adbc_driver_duckdb/`, `_duckdb-stubs/` and
   the module's map into `build/module/`, never the site's `sqlearn/` or its
   `sqlearn-*.dist-info` (two dists of one name would be found). Copies, not
   links: Bazel's output folders move with the last command's configuration
   and are pruned. Rests on: spec §6.6 ("How it gets there ... is part 7's to
   choose"); `uv sync` keeps an install it made itself, where a hand-placed
   dist-info would be removed as extraneous by the next exact sync; `import
   sqlearn` stays the source tree's, as today's editable install has it.
   Costs: a `.venv` whose `build/module/` is older than the C++ in hand imports
   the old binary until `just build local module` runs (`verify` runs it; the
   hook's cures name it); uv still keeps one tiny editable build a commit (the
   "uv's sqlearn wheels" store keeps its trim).
4. **The types and what each runs.** The grammar keeps every task and type
   but three new by-hand types, `build results` (ruling 10), `build database`
   (ruling 13) and `fmt bazel` (ruling 12). Bazel's types, each a query
   expression (`_bazel.SELECTIONS`):
   - `check`: `format`, `lint`, `spelling`, `typing`, `docstrings`,
     `analysis`, `includes`, `devdata`, `workflows` by their tags
     `check_<type>` (part 6); `headers`, `links`, `libraries` and `stubs` by
     four new tags, `check_headers` (each group's `_headers_twice_test` and
     its cover test), `check_links` (`//tests/docs:test_links`,
     `:test_commands`), `check_libraries` (the target that runs the real
     page, `//tests/validation:test__libraries`) and `check_stubs`
     (`//tests/engine:test_bindings`);
   - `test`: `python` (the 3.12 targets of `//tests/...` that are not
     `full`), `engine` (full.sh's `CXX` patterns in the command's flavour, the
     checks out), `sql` (`//engine/extension/...` but `:sql_sanitized`);
     `sanitize`, `leaks`, `fuzz`, `mutate`, `coverage` and `python=3.13`,
     `3.14` or `all` are rows (ruling 7);
   - `validate`: `gram`, `linalg` (`//validation:validate_<area>_test`);
   - `build`: `engine` (`bazel build` of `CXX` in the flavour, so the
     sanitized DuckDB a bare `bazel build //engine/...` would build on macOS
     is never built by it: part 5's final review, the testing page saying
     so), `docs` (`//:docs_test`), `package` (the wheel's tests, then the
     wheel copied into `dist/`).
   Two guards hold the table whole: every test tagged `check` lies in the
   union of the check types' selections, so a new check kind cannot be left
   out of `just check local all`; and `test python`'s selection with the two
   twins' (`_py313`, `_py314`) equals `tests(//tests/...)` less a named list
   of exclusions (`//tests:coverage_test`, the check-tagged ones, each with
   its reason). The types that stay outside Bazel run what they run today:
   `check lockfile`, `secrets`, `commits`, `attribution`, `leftovers`,
   `files`, `vulnerabilities`; `build module`, `site`, `stubs`, `api`,
   `results`, `database`; every `fmt`, `fetch`, `bench`, `clean`. Rests on:
   spec §6.8, §6.12; inventory §2. Costs: four tags added to targets parts 3
   to 6 made.
5. **The depths.** `fast` uses Bazel's caches; `deep` adds
   `--nocache_test_results` (compiles and links still from the cache, spec
   §5); `sweep` runs `fast`, then `deep`, and fails naming each test that
   passed from the cache and failed afresh ("a missed rerun: an input it
   reads and does not declare"), spec §6.10. `dry=yes` is `bazel test
   --check_tests_up_to_date` over the same labels: the tests it would run are
   read from the build events (those with no up-to-date result), Bazel's
   non-zero exit there being its answer, not a failure; nothing runs.
   `verify`'s memory of the passed tree, `_memory`'s reasons and `_sweep`'s
   record go (inventory §2.3). Rests on: spec §6.10. Costs: `dry=yes` of a
   plain check says "runs" (it has no cache).
6. **`preset=` becomes `flavor=`**, whose values are `.bazelrc`'s configs
   (`dev` by default); `preset=` is refused with `Fix: just flavor=<name>
   ...`. The LLVM-only flavours take `--config=llvm` first on macOS, as
   `full.sh` does (`SQ_NEEDS_LLVM`). Rests on: spec §6.10 ("`preset=`
   becomes the flavour's name"); American spelling in identifiers. Costs: a
   typed `preset=` fails once with its fix.
7. **The full tier's types are `full.sh`'s rows**, which `just verify local
   deep` and `bazel.yml`'s `tier=full` already run: `test sanitize` is the
   rows `llvm-dev`, `tsan`, `lsan`, `tysan` and `sanitized-sql` on macOS
   (`tsan`, `lsan` on Linux); `leaks` the `leaks_*` tests of the `release`
   row; `fuzz` the `fuzzing` row; `mutate`, `coverage` their rows, and
   `python-coverage` with `coverage`; `python=3.13`, `3.14` the twins
   `_py313`, `_py314` of the `dev` row. `full.sh` gains `--row <name>` (one
   row) and `--cached` (no `--nocache_test_results`, for `fast`); `seconds=`
   other than 60 runs the merge targets, `bazel run
   //engine/fuzz:merge_<target> -- <seconds>`, which write the corpus, as
   `_fuzz-run` did; the targets come from a query of `merge_` run targets
   that filters out what is no merge run (`merge_linalg_program`, a program
   the merge runs). Rests on: part 5's rows, held by `full_rows_test`. Costs:
   a type that is part of a row (`leaks`) names its tests by query inside the
   row's flavour.
8. **`verify`.** `fast`: the by-change tier (`tests(//...)` less `full`) in
   one Bazel run, `build module`, and the plain checks (`lockfile`,
   `secrets`, `commits`, `attribution`, `leftovers`, `files`,
   `vulnerabilities`) started beside Bazel and waited for; a type whose every
   target is `full` (`build package`, `test sanitize` ...) runs at `deep`
   alone, as spec §5 puts the wheel and the proofs in the full tier. `deep`:
   every `full.sh` row of the place, afresh, and the plain checks.
   `sweep`: as ruling 5. The by-hand types (`build site`, `stubs`, `api`,
   `results`, `database`) stay out (a proof changes no committed file). Rests
   on: spec §5, §6.10; inventory §5's "a failing piece hides no other". Costs:
   `vulnerabilities` asks the network inside `verify`, as today.
9. **`just` hands Bazel the proved Xcode.** Every Bazel command `just` starts
   has `DEVELOPER_DIR` set to the Xcode `tools/expected.toml` names, as
   `validation/_tools.py` proves it, so a bare `xcode-select` to another Xcode
   changes nothing Bazel builds through `just`; the toolchains' repository
   rules already read `DEVELOPER_DIR` before `xcode-select`. Rests on: the
   index plan's part 7 item. Costs: a bare `tools/bin/bazel` typed outside
   `just` still takes `xcode-select`'s (the setup page says so).
10. **`validate` is Bazel's gate; the committed results come from `.venv`.**
    `just validate local <area>` runs `//validation:validate_<area>_test` (by
    change, `deep` afresh), which writes nothing. The results files committed
    under `validation/` are written by the new by-hand type `just build local
    results`, which runs the runners in `.venv` (`uv run --locked python -m
    validation --write <runner ...>`; `.venv` holds Bazel's release module
    after task 3, and Accelerate's numpy), as `just validate local` wrote them
    before. `//validation:results` stays for inspecting a Bazel run. Rests on:
    Tomas's open question on Bazel's numpy (OpenBLAS's wheel; linalg gives one
    case fewer under it); part 6b's comment in `validation/BUILD.bazel`.
    Costs: two runs of a runner when results are refreshed; when he rules on
    numpy, `:results` may become the writer.
11. **The bench queue's identity comes from Bazel.** A group's identity is the
    SHA-256 of its `:<group>_module` archive in `release` (`bazel cquery
    --output=files`), a C++ benchmark's that of its program in `release` or
    `profile`, a page script's its bytes with the groups its `GROUPS` names
    and the module in `build/module/`; `GROUPS` is held to Bazel's manifest of
    the groups (`//engine:groups`), not to CMake's `sq_add_group`. The records
    (`bench-<name>`, `profile-<name>`) and the closing tables' logs stay in
    `sqlearn-checks/` of git's common directory; their reader and writer move
    from `_checks` into `_bench`. The benchmark programs get a by-change
    `build_test` in `release` and in `profile` (part 5's final review), so a
    commit that breaks one fails: since a by-change run is `dev`, each
    `build_test` reaches its flavour by a transition on `platform_suffix`, as
    `sq_release_transition` (`engine/bazel/release.bzl`) does for `release`,
    a `profile` one beside it; the programs' first build in each folder, and
    the seconds they add to a warm by-change run, are measured in task 7 and
    written. Rests on: inventory §2.3 and §6; spec §6.12. Costs: a record
    written before the cut-over is of another identity, so every benchmark is
    due once after it (none runs without his word); our groups compiled once
    more in `profile`'s folder (a cold minute or so, then the cache).
12. **buildifier in `fmt` and in the hook.** `just fmt local all` (and a new
    type `fmt bazel`) runs `tools/bin/buildifier` over git's Bazel files
    (`BUILD.bazel`, `*.bzl`, `MODULE.bazel`, `REPO.bazel`); `just
    pre-commit` gains `_bazel-format` (`buildifier --mode=check --lint=off`
    over the export's Bazel files), so a commit of a Bazel file is
    bisect-clean by the hook alone (part 8's finding). Rests on: part 6's
    final review; buildifier 10.2.0 is already pinned. Costs: about a second
    a commit.
13. **clangd reads Bazel's database**: `.clangd`'s `CompilationDatabase: .`,
    the root's `compile_commands.json` written by the new by-hand type `just
    build local database` (`bazel run //engine/bazel:compile_commands`);
    its second fragment (the bindings, the extension and the benchmarks from
    `engine/build/tidy`) goes, since Bazel's database holds every unit of
    ours. Rests on: part 6's database and its answer to spec §9. Costs: on
    macOS's default toolchain alone (part 6's ruling).
14. **`check_main.copy_root`'s fallback folder is bounded**: `just clean local
    stale` removes `sq-check-*` folders in the system's temporary folder older
    than a day, with a row on the stores page. Rests on: ADR 0082; part 6's
    final review. Costs: a check running for a day loses its copy (none
    does).
15. **GitHub's commands go through `bazel.yml`** (7b): `just <task> linux |
    windows | macos | everywhere ...` dispatches `bazel.yml` once a place,
    sending the type names (`test:python test:engine`), never a list of
    labels: the runner resolves them with `_bazel.SELECTIONS` on its own
    checkout (`just runner bazel select <types>`), so a target only Linux
    has is not lost to the Mac's query; `verify` by change sends `//...`.
    `fast` is `tier=change`, `deep` and `sweep` `tier=full`. `run.yml`,
    `verify.yml`, `wheels.yml` and the `cache-restore` and `cache-save`
    actions go in task 13, after the release's rewrite. Rests on: spec §6.11;
    part 4's `bazel.yml`. Costs: `just test linux python engine` runs two
    types' selections in the place's by-change tier, not today's stages.
16. **macOS joins `bazel.yml`** as `macos-arm64` (`xcode-27`, Xcode held to
    27B52 as `just runner tools` holds it): by change, the full tier's macOS
    rows, the wheel. The release's macOS wheel needs a runner (`release.yml`
    builds every wheel on the tag's own runners, compiled from source), and
    `just <task> macos` exists today. Rests on: today's `wheels.yml` and
    `run.yml`; ADR 0083 allows macOS on GitHub (it forbids only Linux and
    Windows on the Mac). Costs: a cold DuckDB step on the runner (not yet
    measured there); macOS runners' minutes, free on a public repository.
17. **`checks.yml` runs on `ubuntu-24.04`** (task 2, right after task 1 puts
    the checks on Bazel), where Bazel's checks are proven (parts 4 and 6), not
    on `xcode-27`: the same types as today, through `just check local`, by
    change from a cold Bazel (nothing restored, nothing saved, as today);
    `includes` was never among them. Rests on: part 6's Linux runs. Costs: the
    push's second look moves from macOS to Linux; its minutes are measured in
    task 2.
18. **`scan.yml`**: CodeQL traces a Bazel build of our groups in `release`
    with local execution and no cache (`--spawn_strategy=local
    --noremote_accept_cached --disk_cache= --nouse_action_cache`), after
    `tools/bin/bazel shutdown` and with `--batch`, so no server started
    outside the trace runs the compiles and every compile is seen, as
    `ccache` off saw it under CMake. On Linux OpenBLAS's step compiles under
    the trace too (the groups' BLAS needs it): its sources are read by
    CodeQL and its alerts are OpenBLAS's, filtered by path as the scan
    filters the submodules today. Rests on: CodeQL's tracing needs the
    compiler run in its traced process tree. Costs: a cold build of our
    groups and OpenBLAS on each scan (minutes, no DuckDB).
19. **`release.yml`** keeps its tag checks; its verification is `bazel.yml`
    `tier=full`, cold (a new input `cold`: nothing restored or saved, DuckDB's
    ccache off), on `macos-arm64`, `linux-x64` and `linux-arm64`; its wheels
    are theirs, stamped with `--//engine:version=$(just release version)` (a
    new recipe printing setuptools-scm's version). Windows is not among them
    (ruling 27; #89's stage 3, its wheel, stays paused), so a release does not
    wait on Windows. Rests on: spec §6.6 (the release recipe passes the
    version at part 7). Costs: `release.yml` itself cannot be run without a
    tag; its pieces are proven by runs on the branch (task 13), and the whole
    first runs at the first release.
20. **What goes with the old workflows**, all in task 13, after the
    release's rewrite: `run.yml`, `verify.yml` (which `release.yml` calls
    until then) and `wheels.yml`; `validation/_runner.py` and `just runner
    run`, `matrix`, `row`, which cannot go sooner (`wheels.yml` calls `just
    runner row`); `validation/_build_cache.py` with `just runner cache-hash`
    and `just runner stores` (the two ccache layers of the old jobs; DuckDB's
    ccache lives in Bazel's entry); `just runner msvc` and the `prepare`
    action's MSVC step (`@sq_msvc` runs `vcvarsall.bat` itself), once a
    Windows run proves them unneeded (task 12); `bazel.yml`'s `today` job
    (Linux and Windows) and `just runner bazel today`. Rests on: the index
    plan's "Part 7, from part 4" and "from part 8". Costs: none kept for
    comparison after the merge.
21. **The eight `external` tests stay `external`**: narrowing the six of
    `//tests/...` to declared filegroups is part 4's item "if he wants the
    pass mark as written", and his word is not given. If task 9's timing
    misses by their cost, narrowing them is among the ways on brought to him.
    Rests on: the index plan's "Waiting on Tomas". Costs: about their run time
    in every `verify`.
22. **The crash report reads `build/module/_duckdb.map`**, copied with the
    module (ruling 3); `owner_of_object` reads Bazel's object paths, so the
    deselected real-crash test returns, its map placed at `build/module/` in
    its copy: one path for every Python, so part 5b's `{cache_tag}` place is
    not needed and is not built. Rests on: the index plan's "Part 7, from part
    5b". Costs: a report written by an older `.venv` module needs `--map`.
23. **Comments and docs citing deleted CMake files** are rewritten to stand
    alone, or to name what holds the fact now (`flags.bzl`'s rows instead of
    `warnings.cmake`'s lines); history (archived plans and specs, the
    inventory) is left as written. Rests on: `CLAUDE.md`'s archiving rule
    (an archived file is not edited). Costs: a few dozen comments.
24. **The Linux wheel after the merge is Bazel's**, compiled without DuckDB's
    `-march=x86-64-v3` (ADR 0062's safe CPU build), his open question on the
    AVX2 floor unanswered: the CMake wheel that had the floor goes with CMake.
    Rests on: ADR 0062 as written. Costs: if he wants the floor, `flags.bzl`
    gains it later; no wheel is released meanwhile. **Correction (7c): the
    premise is false.** Bazel's Linux wheel keeps DuckDB's own
    `-march=x86-64-v3` (`engine/bazel/duckdb/step_flags_test.py`); only our
    code lacks `-march`, so the AVX2 floor does not go with CMake (the index
    plan, ruling 24).
25. **The selection's plans and spec are archived as superseded** (task 20):
    `docs/plans/2026-11-27-selection-by-group.md`,
    `docs/plans/2026-11-28-selection-strengthened.md`,
    `docs/specs/selection-by-group.md`; `docs/specs/justfile.md` keeps its
    grammar, its status line saying which sections the cut-over replaced.
    `docs/plans/2026-12-04-bazel-audit-by-change.md` stays: it runs after part
    7 is ticked, on his word (`HANDOFF.md`'s next up). Rests on: the index
    plan's part 7 item. Costs: none.
26. **What part 7 leaves as it is**, each his open question: `wheel_test` and
    `installed_test` stay `full`; the validation runners stay by change; the
    eight `external` tests (ruling 21); clang-tidy's line on macOS stays the
    flavour's; Mull's survivors keyed by line; Bazel's numpy;
    `CPPTRACE_STATIC_DEFINE` written twice (the overlay cannot load the main
    repository's constant; each copy names the other); `.claude/settings.json`
    and `.mdindex/config.json` spelled by the hook's typos, which reads the
    whole export at every commit, though no Bazel test reads them. Rests on:
    the index plan's "Waiting on Tomas". Costs: as each item there says.
27. **Windows stays staged, outside `everywhere`**, as `validation/_places.py`
    has it today (`staged=True`): `just verify everywhere` dispatches
    `macos-arm64`, `linux-x64` and `linux-arm64`; `just verify windows` runs
    the two Windows places when asked. Part 8 made Windows' two stages green
    under Bazel, but #89's stages 3 and 4 are paused, so neither the release
    nor `everywhere` waits on it. Rests on: today's `_places`; #89's pause.
    Costs: a Windows break is seen only when Windows is named (task 22's
    final runs name it).

## Not in this part

- **#89's stages 3 and 4** (the Windows wheel, the checks on Windows,
  clang-tidy for the five Windows sources, Windows' `profile` row): paused.
- **The audit of what still runs twice**
  (`docs/plans/2026-12-04-bazel-audit-by-change.md`): after part 7, on his
  word.
- **The review of the tooling's size** (`HANDOFF.md`): after part 7; task 21
  counts the lines again for it.
- **Tomas's open questions** of ruling 26 and of "Waiting on Tomas" (numpy's
  wheel, shellcheck, `#pragma once`, the AVX2 floor, the skip lists' size,
  the eight `external` tests): written down again, not decided.
- **Phase 3b, Phase 4**: after the move.

Pieces built early by an earlier part for this one, reviewed in task 1 under
Tomas's rule of 2026-12-04 (kept unless the review finds a flaw):
`engine/bazel/full.sh` (part 5, which `just verify local deep` calls); the
duplicates of `test_build.py`'s two refusal cases in
`tests/engine/test_package.py` (part 5b); the version flag `//engine:version`
and its readers (part 3); `@sq_mull` and `@sq_mathjax` beside the recipes they
replace (parts 5b and 6b); `//validation:results` (part 6b);
`//engine/bazel:compile_commands` (part 6b); `@sq_test_tools` (part 3).

## What this part asks of the machine and the network

- **This Mac**: every task's checks, the by-change tier of `//...` warm many
  times; `bash engine/bazel/full.sh --place macos` three times, in tasks 5,
  17 (`--cached`) and 22, about 17 to 19 minutes each afresh; `just verify
  local` once at the end (task 22, about its by-change time); the timings of
  tasks 9 and 21. No benchmark. `uv lock` once without scikit-build-core (task
  3), from uv's cache, else the index.
- **GitHub**: about 20 to 30 dispatches of `bazel.yml` (Linux places for
  every commit that touches a shared Bazel file; Windows for the tasks that
  add or delete test targets and for 7b's MSVC step; `macos-arm64` about 4 to
  8, the first cold); one or two runs each of `checks.yml`'s new form (every
  push starts one), `site.yml` and `scan.yml` by `workflow_dispatch`; about
  30 pushes of the branch. Roughly 40 to 70 runner-hours, free (a public
  repository). The Actions cache watched against 8 GB; `macos-arm64` adds one
  entry a ref.

## Review focus

1. **A selection that silently selects nothing, or too little**: a tag
   misspelt in `_bazel.SELECTIONS`, a query that drops the incompatible
   targets' type, a type's labels reaching Bazel empty and the command
   passing, a new check kind outside every type. Task 1's cases: every type's
   query names at least one test on this Mac; an empty selection fails with
   its `Fix:` line; Bazel's exit 4 is a failure; ruling 4's two guards.
2. **A `.venv` that imports the wrong binary, or two `sqlearn`s**: the site's
   `sqlearn-*.dist-info` copied into `build/module/`, an editable `.pth` in
   the wrong order, a stale `build/module/` after a C++ change. Task 3's
   cases: `importlib.metadata` finds one `sqlearn`; `sqlearn.__file__` is
   under `src/`; `_duckdb.__file__` under `build/module/`; its bytes equal
   Bazel's site's.
3. **`uv sync` building after all, or not building at all**: a cache key or
   a `[tool.uv]` setting that still names `engine/`, a build backend that
   imports something heavy, scikit-build-core left in a group, or a case
   that passes because uv reused a cached build and never ran the backend.
   Task 3's stand-ins on `PATH`, an empty `UV_CACHE_DIR`, the backend's mark.
4. **`deep` answered from the cache, or `fast` never cached**: a flag lost
   between `_command` and Bazel, `full.sh --cached` ignored, `sweep`'s
   comparison reading the wrong events file. Task 5's and task 6's cases read
   the events' `cachedLocally` and `executed` counts.
5. **The timings measured on the wrong thing**: a changed line that leaves
   the object identical (Bazel then serves the link from its cache), a
   measurement after a failed run, the server cold, or a measurement taken
   before a later task added work to `verify`. Ruling 1's protocol; task 9
   runs last in 7a and its events show the module's link executed.

## The files

| Path | What it is |
|---|---|
| `validation/_bazel.py` (new), `tests/validation/test__bazel.py` (new) | the selections, the guards, the one Bazel run, the rows from the events (tasks 1, 5, 6) |
| `validation/_command.py`, `tests/validation/test__command.py` | the grammar on Bazel; memory, tree, sweep records out (tasks 1, 4, 5, 6) |
| `validation/_words.py`, `tests/validation/test__words.py` | `flavor=` (task 1) |
| `.github/workflows/checks.yml` | the push's checks on Bazel, on Linux (task 2) |
| `justfile`, `just/check.just`, `just/test.just`, `just/build.just`, `just/validate.just`, `just/verify.just`, `just/parts.just`, `just/setup.just`, `just/fmt.just`, `just/general.just`, `just/stores.just`, `just/release.just` | the recipes on Bazel (tasks 1 to 8, 13) |
| `engine/bazel/full.sh`, `engine/bazel/tests/full_rows_test.py` | `--row`, `--cached` (task 5) |
| `engine/bazel/group.bzl`, `tests/docs/BUILD.bazel`, `tests/engine/BUILD.bazel`, `tests/validation/BUILD.bazel`, `engine/bazel/pytest.bzl` | the four new tags (task 1) |
| `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt`, `skipped_on_macos.txt` (new, task 11) | the skip lists, with every task that adds or deletes a test target (3, 7, 11, 14 to 17) |
| `pyproject.toml`, `uv.lock`, `engine/backend/sqlearn_backend.py` (new), `engine/backend/BUILD.bazel` (new), `tests/engine/test_backend.py` (new) | `uv sync` compiles nothing; the editable install (task 3) |
| `validation/_module.py` (new), `tests/validation/test__module.py` (new) | `build/module/` from Bazel's site (task 3) |
| `validation/_crash_report.py`, `tests/validation/test__crash_report.py` | the map at `build/module/` (task 3); Bazel's objects and the deselection (task 16) |
| `validation/__main__.py`, `tests/validation/test___main__.py` | `--write`, the records out (task 4) |
| `validation/_wheel.py`, `tests/validation/test__wheel.py` | uv's smoke path out (task 4) |
| `BUILD.bazel` (`//:site`), `docs/` | the site as a run target (task 4) |
| `validation/_bench.py`, `_queue.py`, `_profile.py`, their tests, `engine/bench/BUILD.bazel`, `engine/bazel/release.bzl` | the queue on Bazel; the programs' `build_test`s (task 7) |
| `.githooks/pre-commit`, `tests/githooks/test_pre_commit.py`, `.clangd`, `validation/_stores.py`, `tests/validation/test__stores.py` | buildifier in the hook, clangd, the copy folder's cleaner (task 8) |
| `.github/workflows/*.yml`, `.github/actions/prepare/`, `validation/_remote.py`, `_places.py`, `_github_caches.py`, `_bazel_runs.py`, `tests/checks/test_actions.py`, `test_workflows.py` | the workflows (7b) |
| `engine/CMakeLists.txt`, `engine/CMakePresets.json`, `engine/cmake/`, the other CMake files, `validation/_*.py` of fate D, `tests/` of fate D and R | the deletions (7c) |
| `docs/architecture/*.md`, `docs/adr/*.md`, `docs/specs/*.md`, `CLAUDE.md`, `README.md`, `docs/agents/traps.md` | the docs (7d) |
| `docs/plans/2026-12-03-bazel.md` | "Part 7a, as built" ... "Part 7d, as built", the tables, "Measured", "Waiting on Tomas" (each plan's last task) |

---

### Task 1: The checks and the by-change tests by one Bazel run

What was built early for part 7 is read; `just check local <type>` and `just
test local python | engine | sql` run Bazel; the four new tags and the two
guards; `flavor=`; the proved Xcode handed to Bazel.

**Files:**

- Create: `validation/_bazel.py`, `tests/validation/test__bazel.py`
- Modify: `validation/_command.py`, `validation/_words.py`, `validation/
  _tools.py` (`developer_dir`), `justfile` (`flavor=` for `preset=`),
  `just/check.just`, `just/test.just`, `engine/bazel/group.bzl`
  (`check_headers` on `:<g>_headers_twice_test` and
  `:<g>_headers_twice_cover_test`), `engine/bazel/pytest.bzl` (an option
  `tags` for `sq_pytest_files`, if it has none), `tests/docs/BUILD.bazel`,
  `tests/engine/BUILD.bazel`, `tests/validation/BUILD.bazel` (the tags; the
  new test's target), `tests/validation/test__command.py`,
  `tests/validation/test__words.py`
- Test: `//tests/validation:test__bazel`, `//tests/validation:test__command`,
  `//tests/validation:test__words`

**Interfaces:**

- Produces, in `validation/_bazel.py`:
  - `@dataclass(frozen=True) class Selection`: `query: str` (a Bazel query
    expression over `//...`), `flavor: str | None = None` (`None`: the
    command's `flavor=`), `build_only: bool = False` (`bazel build`, not
    `test`).
  - `SELECTIONS: dict[tuple[str, str], Selection]`, keyed `(task, type)`,
    ruling 4's Bazel types but the rows of ruling 7.
  - `PYTHON_EXCLUDED: dict[str, str]`, each label `test python` leaves out
    with its reason (ruling 4's second guard).
  - `class NoTests(Exception)`: a selection that names no test.
  - `labels(root: Path, chosen: Sequence[Selection]) -> list[str]`: one
    `tools/bin/bazel query --output=label '<q1> + <q2> ...'`, sorted; raises
    `NoTests` (`Fix:` naming the type) on an empty answer.
  - `environment() -> dict[str, str]`: `os.environ` with `DEVELOPER_DIR` the
    proved Xcode on macOS (`_tools.developer_dir()`).
  - `test(root: Path, chosen: Sequence[Selection], *, flavor: str, depth:
    str, dry: bool, events: Path) -> int`: Bazel's exit code, 4 turned into
    1; with `dry`, 0 whatever `--check_tests_up_to_date` answered (ruling 5).
  - `@dataclass(frozen=True) class Row`: `type: str`, `passed: int`,
    `failed: int`, `cached: int`, `skipped: int` (incompatible),
    `would_run: int` (`dry=`), which `_command`'s closing table prints, one a
    type.
  - `rows(events: Path, kinds: Mapping[str, Sequence[str]]) -> list[Row]`:
    `kinds` each type's labels; the counts read from the build events with
    `_bazel_runs`' reader.
- Produces, in `validation/_tools.py`: `developer_dir() -> str | None`, the
  Xcode `_xcode_problems` accepts (`None` off macOS).
- Consumes: `validation/_bazel_runs.py`'s events reader (`bazel.yml`'s).

- [x] **Step 1: Read what was built early for part 7** (the list under "Not
  in this part"): for each, whether it is used as built, and the flaws found,
  each fixed in the task that owns the file. Write the list in the task's
  report.
- [x] **Step 2: Write the failing tests.** In `test__bazel.py`, against a
  stand-in `bazel` on `PATH` (a script recording its arguments and answering
  a fixed query): every key of `SELECTIONS` is a `(task, type)` whose recipe
  `_<task>-<type>` exists in the justfile and carries
  `[metadata('bazel')]`, and every such recipe has a key; `labels` sends one
  query joining the chosen expressions with `+`; an empty answer raises
  `NoTests` whose text has `Fix:`; `test` passes `--config=<flavor>`,
  `--keep_going`, `--skip_incompatible_explicit_targets`,
  `--target_pattern_file=`, `--build_event_json_file=`, and
  `--nocache_test_results` at `deep` alone, `--check_tests_up_to_date` with
  `dry` alone; an exit 4 comes back 1; with `dry` a non-zero exit comes back
  0 and `rows` counts `would_run` from the events; `environment()` on macOS
  holds `DEVELOPER_DIR` equal to `developer_dir()`. Cases running the real
  Bazel (`tree`, `external`, like `test__command`): every key's query names
  at least one test on this Mac (`includes`: macOS's); **the guards**: the
  query `attr(tags, "\bcheck\b", tests(//...))` less the union of the check
  types' selections is empty, and `test python`'s selection plus the twins'
  query equals `tests(//tests/...)` less `PYTHON_EXCLUDED`. In
  `test__words.py`: `flavor=tsan` is read; `preset=tsan` is refused with
  `Fix: just flavor=tsan`.
- [x] **Step 3: Run them** → `tools/bin/bazel test
  //tests/validation:test__bazel //tests/validation:test__words` fails (no
  module, no option).
- [x] **Step 4: Write** `_bazel.py`, `developer_dir`, the four tags, the
  recipes: each Bazel type's recipe `_<task>-<type>` gets
  `[metadata('bazel')]` and a body that runs its own selection alone
  (`{{ bazel_type }} <task> <type> {{ depth }}`, for `just _check-format`
  typed by hand); `_command` runs every chosen Bazel type of a command in one
  `_bazel.test` and the others as today, each still printed in the closing
  table. `check headers`' and `stubs`' old bodies (CMake's `sq_headers_alone`,
  `.venv`'s stubgen) go; `check links`, `libraries`, `analysis`, `includes`
  stop calling `validation._checks`.
- [x] **Step 5: Planted faults**, each undone: `check_format` written
  `check_formats` in `SELECTIONS` → the real-Bazel case fails naming the
  type; a recipe with `[metadata('bazel')]` and no key → the first case
  fails; a test tagged `check` and `check_newkind` in a scratch `BUILD.bazel`
  → the first guard fails naming it; a format fault in
  `engine/src/core/error.cpp` → `just check local format lint` fails on
  `format` naming the file and passes `lint` in the same table; a failing
  `CHECK` in `engine/tests/core` → `just test local engine python` fails on
  `engine` while `python`'s row still shows its tests passed (one failing
  piece hides no other, within one command).
- [x] **Step 6: Run** the three tests → pass; `just check local all` → every
  type passes, its table naming each; `just test local python engine sql` →
  pass; `tools/bin/bazel test --test_tag_filters=-full //...` → as many as
  before plus the new. The tag change in `group.bzl` touches shared files:
  both Linux places by change (**[GitHub]**), green.
- [x] **Step 7: Commit**: `build: just's checks and by-change tests run by
  Bazel (#106)`.

### Task 2: `checks.yml` on Bazel

Ruling 17, as soon as the checks are Bazel's: every push of this branch from
now on runs the new commands on GitHub.

**Files:**

- Modify: `.github/workflows/checks.yml` (`ubuntu-24.04`; the `prepare`
  action as `bazel.yml`'s Linux job uses it, with Bazel's tools; `just check
  local format lint spelling links lockfile secrets devdata docstrings
  commits attribution workflows leftovers files`, by change, no `deep`: a
  cold Bazel runs everything once; nothing restored or saved),
  `tests/checks/test_workflows.py` (the run step names commands the
  justfile has; `checks.yml`'s runner)
- Test: `//tests/checks:test_workflows`

- [x] **Step 1: Write the failing test**: `checks.yml` runs on
  `ubuntu-24.04` and its one check step names exactly today's types →
  fails (`xcode-27`).
- [x] **Step 2: Write** it → the test passes.
- [x] **Step 3: Run [GitHub]**: the push starts `checks.yml` → green; its
  minutes and the count of Bazel tests it ran written (beside part 6's Linux
  check counts); a planted spelling fault on a scratch commit (`test: break
  ... on purpose (#106)`, then `git revert`) → red naming the file, then
  green again.
- [x] **Step 4: Commit**: `ci: the push's checks run Bazel on Linux (#106)`.

### Task 3: The module into `.venv`, and `uv sync` compiling nothing

**Files:**

- Create: `engine/backend/sqlearn_backend.py` (with `sq_checks()` in
  `engine/backend/BUILD.bazel`), `tests/engine/test_backend.py`,
  `validation/_module.py`, `tests/validation/test__module.py`
- Modify: `pyproject.toml` (`[build-system]`: `requires =
  ["setuptools-scm==10.3.4"]`, `build-backend = "sqlearn_backend"`,
  `backend-path = ["engine/backend"]`, its comment rewritten for the
  backend; the `build` group exactly those requires, and `[tool.uv]`'s
  `no-build-isolation-package = ["sqlearn"]` kept, so locking and syncing
  read the backend's one requirement from `.venv`, offline; every
  `[tool.scikit-build*]` table, `[[tool.dynamic-metadata]]` (scikit-build-
  core's provider: the backend reads setuptools-scm itself) and the
  `SQLEARN_AUDIT_COVERAGE` key out; `cache-keys` `pyproject.toml`, git's
  commit and tags, and `engine/backend/**` alone), `uv.lock` (in the same
  commit as `pyproject.toml`'s change: the lock must match it at every
  commit, and ADR 0086's "by hand, in their own commits" is met by a commit
  that changes nothing else), `just/build.just` (`_build-module`),
  `just/test.just` (`_audit-groups` out, with the override it built),
  `just/setup.just` (`setup`: the offline fetch of part 1, `tools/bin/bazel
  fetch //...` as the setup page names it, then `uv sync --locked`, then
  `just build local module`; every task's dependency on `_compiler-stamp`
  goes, the recipe itself staying for `just runner cache-hash` until task 13
  deletes both), `validation/_crash_report.py` (the map at
  `build/module/_duckdb.map`), `docs/architecture/stores.md`
  (`build/module/`'s row), `tests/engine/BUILD.bazel` and
  `tests/validation/BUILD.bazel` (the new tests' targets),
  `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt` (their lines,
  if a new target is not built there)
- Test: `//tests/engine:test_backend`, `//tests/validation:test__module`,
  `//tests/validation:test__crash_report`

**Interfaces:**

- Produces: `sqlearn_backend`'s PEP 517 and 660 hooks: `build_editable(
  wheel_directory, config_settings=None, metadata_directory=None) -> str`,
  `get_requires_for_build_editable(config_settings=None) -> list[str]`
  (`[]`), `get_requires_for_build_wheel(...) -> list[str]` (`[]`),
  `prepare_metadata_for_build_editable(metadata_directory,
  config_settings=None) -> str`, `prepare_metadata_for_build_wheel(...) ->
  str` (the same dist-info); `build_wheel` and `build_sdist` raise
  `RuntimeError` whose text ends `Fix: just build local package (the wheel is
  Bazel's)`. The editable wheel holds `sqlearn.pth` (`<checkout>/src`,
  `<checkout>/build/module`, in that order) and `sqlearn-<version>.dist-info`
  (`METADATA` from `[project]`, the version setuptools-scm's). When
  `SQ_BACKEND_MARK` names a file, `build_editable` writes it (the test's
  proof that the backend ran).
- Produces: `validation._module.place(site: Path, map_file: Path, dest: Path)
  -> list[Path]` (copies the site's members but `sqlearn/` and
  `sqlearn-*.dist-info`, and the map, into `dest`, replacing what was there,
  only when a file's bytes changed; returns what it copied) and `python -m
  validation._module <site> <map> <dest>`, which `_build-module` calls with
  `bazel cquery --output=files` of `//engine/module:site` and
  `//engine/module:_duckdb.map`.
- Consumes: `//engine/module:site`, `:_duckdb.map` (parts 2 and 3).

- [x] **Step 1: Write the failing tests.** In `test_backend.py`: the editable
  wheel `build_editable` writes holds exactly `sqlearn.pth` and the dist-info;
  the `.pth`'s two lines in order; both `prepare_metadata_*` hooks write the
  same `METADATA`; `build_wheel` and `build_sdist` refuse with `Fix:`; the
  `build` group equals `[build-system].requires` (the property `test_build.py`
  held). A `slow`, `tree` case: with an empty `UV_CACHE_DIR`,
  `SQ_BACKEND_MARK` set and `UV_PROJECT_ENVIRONMENT` a scratch folder, `uv
  sync --locked` with `cc`, `c++`, `clang`, `clang++`, `cmake`, `ninja` and
  `ccache` on `PATH` each a stand-in that writes a file and fails → passes,
  the mark written (the backend ran) and no stand-in's file. In
  `test__module.py`: `place` copies the binary and the three packages, never
  `sqlearn/` or a `sqlearn-*.dist-info`, copies nothing when nothing changed,
  and replaces a changed file. In `test__crash_report.py`: with no map
  passed, the reader takes `build/module/_duckdb.map` and its "no map"
  message names `just build local module`.
- [x] **Step 2: Run them** → fail (no backend, no module, the old path).
- [x] **Step 3: Write** the backend, `_module`, the recipes and the
  `pyproject.toml` changes; then `uv lock` (scikit-build-core, and the build
  group's nanobind and numpy, leave the lock; nanobind and numpy stay where
  `lint`, `test` and the runtime name them).
- [x] **Step 4: Run** the tests → pass. Then, on this checkout: `just
  _lockfile` and `uv lock --check` → pass (the backend's metadata read
  offline from `.venv`); `rm -rf build/module && uv sync --locked` → no build
  line in its output; `just build local module` → `build/module/` filled;
  `uv run --locked python -c 'import sqlearn, _duckdb, importlib.metadata as
  m; print(sqlearn.__file__, _duckdb.__file__, m.version("sqlearn"))'` →
  `src/`, `build/module/`, git's version; `[d.name for d in m.distributions()
  if d.name == "sqlearn"]` has one; the hook's `ty check` passes on the tree
  (a commit of the task's files); `just test local python` → pass.
- [x] **Step 5: Planted faults**, each undone: the site's dist-info copied too
  → `test__module`'s case fails; `engine/**` back among `cache-keys` with
  scikit-build-core's backend → the stand-ins' case fails, a stand-in having
  run; the backend's `build_editable` made to return early without writing
  the mark → the case fails (it cannot pass by not building).
- [x] **Step 6: Commit**: `build: uv sync compiles nothing; just build local
  module (#106)`, `pyproject.toml` and `uv.lock` in it together. The `build/`
  folders CMake wrote stay until task 18 removes them;
  `engine/.compiler-stamp` and its `.gitignore` line until task 13.

### Task 4: `validate`, the other `build` types and the results

**Files:**

- Modify: `just/validate.just` (`_validate-<area>` Bazel types),
  `just/build.just` (`_build-engine`: `bazel build` of full.sh's `CXX` in the
  flavour; `_build-docs`: `//:docs_test`; `_build-package`: the wheel's tests,
  then the wheel copied into `dist/` with `dist/.checked` as today;
  `_build-site`: `bazel run //:site -- --out <out>` then the redirect;
  `_build-stubs`: unchanged, on `.venv`'s Bazel module; new by-hand
  `_build-results` and `_build-database`), `BUILD.bazel` (`//:site`, a
  `py_binary` running Sphinx's html builder from the docs test's copy into
  `--out`, MathJax placed), `validation/__main__.py` (`--write` runs the
  named runners and writes their results and `environment.json` into the
  tree; the records and `_groups` out of it), `validation/_wheel.py` (uv's
  smoke path out; `--site-packages`, part 3's installer, the one way),
  `tests/validation/test___main__.py`, `tests/validation/test__wheel.py`,
  `tests/checks/test_justfile.py`
- Test: `//tests/validation:test___main__`, `//tests/validation:test__wheel`,
  `//tests/checks:test_justfile`

**Interfaces:**

- Produces: `python -m validation --write <runner ...>` (exit 1 on a failed
  case, as the runners' gate); `//:site` (`bazel run //:site -- --out
  <folder>`, the folder `_site-lay`'s rules check first, kept); recipes
  `_build-results` and `_build-database`, each `[metadata('by-hand')]`.
- Consumes: `//validation:validate_<area>_test` (part 6b), `//:docs_test`,
  `//engine/wheel:wheel` (part 3).

- [x] **Step 1: Write the failing tests.** `test___main__.py`: `--write gram`
  in the scratch repository writes `gram.results.json` and
  `environment.json` and no record; a failed case exits 1. `test__wheel.py`:
  no uv smoke path is left (the old case deleted, its property "checked
  installed" held by `--site-packages`' cases). `test_justfile.py`: `build
  results`, `database`, `site`, `stubs`, `api` are by-hand; `verify` leaves
  out exactly those (the property "a proof changes no committed file").
- [x] **Step 2: Run them** → fail.
- [x] **Step 3: Write** the recipes, `//:site`, `--write`.
- [x] **Step 4: Run** them → pass; `just validate local gram linalg` →
  Bazel's two targets pass; `just build local results` → the committed
  results unchanged but for the environment's version line (git's, as
  before), any other change a finding written in the report, not committed;
  `just build local docs package` → pass, `dist/` holds the wheel; `just
  out=/tmp/site build local site` refused (outside the checkout, as today),
  `just build local site` → `_site/dev/index.html`; `just build local
  database` → the root's `compile_commands.json`.
- [x] **Step 5: Planted fault**, undone: a doctest broken in a page → `just
  build local docs` fails naming it.
- [x] **Step 6: Commit**: `build: validate, build and the results on Bazel
  (#106)`.

### Task 5: The full tier's types as `full.sh`'s rows

**Files:**

- Modify: `engine/bazel/full.sh` (`--row <name>`; `--cached`; its header's
  "Until part 7" lines), `engine/bazel/tests/full_rows_test.py`,
  `validation/_bazel.py` (`ROWS: dict[tuple[str, str], tuple[str, ...]]`),
  `validation/_command.py`, `just/test.just` (`_test-sanitize`, `leaks`,
  `fuzz`, `mutate`, `coverage` as rows; `_test-python`'s `python=`),
  `just/verify.just`
- Test: `//engine/bazel/tests:full_rows_test`, `//tests/validation:test__bazel`

**Interfaces:**

- Produces: `bash engine/bazel/full.sh --place <p> --row <name> [--cached]
  [--events <folder>] [-- <bazel option> ...]` (a row of another place, or
  none, refused with `Fix:`); `_bazel.ROWS` per ruling 7, with `macos` and
  `linux` values; `_bazel.rows_test(root: Path, rows: Sequence[str], *,
  place: str, depth: str, events: Path) -> int`.
- Consumes: `full.sh`'s `ROWS` (part 5, widened by part 8).

- [x] **Step 1: Write the failing tests.** `full_rows_test.py`: `--row tsan
  --dry` prints the `tsan` row alone; `--cached --dry` prints no
  `--nocache_test_results`; `--row` of a Windows row with `--place macos`
  refused. `test__bazel.py`: `ROWS` names only rows `full.sh --rows` prints
  for that place; `test sanitize` on Linux is `tsan lsan`; `python=all` runs
  the 3.12 targets by change and the two twins' query in the `dev` row;
  `seconds=30 test local fuzz` runs `bazel run //engine/fuzz:merge_<t> --
  30` for each merge run target the query finds, `merge_linalg_program`
  filtered out (ruling 7).
- [x] **Step 2: Run them** → fail.
- [x] **Step 3: Write** them.
- [x] **Step 4: Run** → pass; `just test local sanitize` (cached) → the rows'
  table, most from the cache; `just test local leaks deep` → `leaks_*` run
  afresh; `bash engine/bazel/full.sh --place macos` → passes (its time and
  load into the report).
- [x] **Step 5: Commit**: `build: the full tier's types by full.sh's rows
  (#106)`.

### Task 6: `verify` on Bazel

**Files:**

- Modify: `validation/_command.py` (`_verify`: ruling 8; `sweep` and `dry=`:
  ruling 5; the closing table from `_bazel.rows`; `_memory`, `_sweep`,
  `_tree`, `_checks` no longer imported), `just/verify.just` (its comment),
  `justfile` (its comment: the grammar, `flavor=`), `tests/validation/
  test__command.py` (the cases on dry reasons, sweep's record and the tree
  memory deleted with their subject; the cases below added)
- Test: `//tests/validation:test__command`, `//tests/checks:test_justfile`

**Interfaces:**

- Consumes: `_bazel.test`, `_bazel.rows`, `_bazel.ROWS`, `_bazel.rows_test`.
- Produces: `just verify local [fast | deep | sweep]`, `just dry=yes verify
  local`, as rulings 5 and 8.

- [x] **Step 1: Write the failing tests** (`test__command.py`, a stand-in
  Bazel writing events): `verify` makes one `bazel test` with
  `--test_tag_filters=-full` over `tests(//...)`, runs `build module` and the
  seven plain checks, each started before Bazel ends, and prints every
  type's row; a failing plain check and a failing Bazel test both shown, the
  first failure's code the command's; `verify deep` runs every `full.sh` row
  of the place; `verify sweep` fails naming a test cached in the first run
  and failed afresh; `dry=yes verify local` passes
  `--check_tests_up_to_date`, exits 0 when Bazel answers non-zero, lists the
  tests the events say would run, and runs no plain check; no `bench` type
  ever runs (inventory §5's "no check runs a benchmark").
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Write** it.
- [x] **Step 4: Run** → pass; on this Mac `just verify local` → pass; again
  → pass, nothing executed but the `external` tests and the plain checks;
  `just dry=yes verify local` → lists the `external` tests alone.
- [x] **Step 5: Commit**: `build: verify's depths and dry= on Bazel (#106)`.

### Task 7: The bench queue on Bazel's identity

No benchmark runs in this task: every case uses stand-ins, and the real
queue is asked only for `dry=yes`.

**Files:**

- Modify: `validation/_bench.py` (identity: ruling 11; the records' reader
  and writer moved in from `_checks`: `records_dir(root) -> Path`,
  `load_record`, `save_record`; the Python digest moved in from
  `_pytest_sets`), `validation/_queue.py` (`flavors <name>` for `presets`),
  `validation/_profile.py` (the records from `_bench`; the profile program
  from Bazel's `profile` flavour), `just/bench.just` (`_measure`: `bazel
  build --config=<flavour>` of the programs, never `_engine-build`),
  `engine/bazel/release.bzl` (a `profile` transition beside
  `sq_release_transition`, if none fits), `engine/bench/BUILD.bazel` (a
  `build_test` of every benchmark program in `release` and in `profile`,
  each reaching its flavour through the transition, by change),
  `engine/bazel/skipped_on_linux.txt`, `skipped_on_windows.txt` (the new
  `build_test`s' lines where they are not built: Windows builds no
  benchmark, part 8's ruling 10), `tests/validation/test__bench.py`,
  `test__queue.py`, `test__profile.py`, `tests/validation/BUILD.bazel` (the
  two queue deselections of part 3 lifted, their tests reading Bazel's
  manifest)
- Test: `//tests/validation:test__bench`, `:test__queue`, `:test__profile`,
  `//engine/bench:all`

**Interfaces:**

- Consumes: `//engine:groups` (the manifest, `engine/bazel/layering.bzl`),
  `//engine/src/<g>:<g>_module`, `//engine/bench:bench_*`.
- Produces: `_bench.identity(root: Path, name: str) -> str`, from Bazel's
  outputs; `_bench.records_dir`, `load_record`, `save_record` (`_profile`
  their one other reader).

- [x] **Step 1: Write the failing tests**: a group's identity changes when
  its archive's bytes do and not when another group's do; a script whose
  `GROUPS` names a group Bazel's manifest has not is refused with `Fix:`; a
  record written by `save_record` is read back by `load_record` from
  `sqlearn-checks/`; `due` runs nothing (inventory §5); the two queue tests
  part 3 deselected pass on Bazel's manifest.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Write** it; `engine/bench`'s `build_test`s and the
  transition.
- [x] **Step 4: Run** → pass; `just dry=yes bench local all` → lists every
  benchmark as due (the identities are new), runs none; `tools/bin/bazel test
  --test_tag_filters=-full //...` (in `dev`) builds the `build_test`s in
  `release`'s and `profile`'s folders: the cold time of that first build and
  the seconds the `build_test`s add to a warm by-change run with nothing
  changed are measured and written (ruling 11's cost).
- [x] **Step 5: Planted fault**, undone: a compile error in
  `engine/bench/bench_buffer.cpp` → `tools/bin/bazel test
  --test_tag_filters=-full //...` fails (it did not before: part 5's final
  review).
- [x] **Step 6: Runs [GitHub]**: both Linux and both Windows places by
  change → green, the skip lists exact.
- [x] **Step 7: Commit**: `build: the bench queue reads Bazel's identity
  (#106)`.

### Task 8: buildifier, the hook, clangd, and the copy folder's cleaner

**Files:**

- Modify: `just/fmt.just` (`_fmt-bazel`, and `all` with it; `_fmt-engine`'s
  gersemi over the CMake files git still lists), `just/parts.just`
  (`_bazel-format`), `just/verify.just` (`pre-commit` gains it),
  `.githooks/pre-commit` (its cures name `just build local module` and `just
  fmt local bazel`), `tests/githooks/test_pre_commit.py`, `.clangd` (ruling
  13), `validation/_stores.py` (the `sq-check-*` row and its cleaning),
  `tests/validation/test__stores.py`, `docs/architecture/stores.md` (its row)
- Test: `//tests/githooks:test_pre_commit`, `//tests/validation:test__stores`,
  `//tests/checks:test_justfile`

- [x] **Step 1: Write the failing tests**: a commit staging a `BUILD.bazel`
  that buildifier would change is refused by the hook, naming `just fmt local
  bazel`; `just fmt local bazel` formats a misformatted `.bzl` in a scratch
  repository; `stale` lists a `sq-check-*` folder of yesterday and not one of
  this hour.
- [x] **Step 2: Run** → fail.
- [x] **Step 3: Write** them; `.clangd` on the root's database.
- [x] **Step 4: Run** → pass; `just fmt local all` → no change on the tree;
  `just build local database`, then clangd (the locked one) on
  `engine/src/core/error.cpp` and one file of `engine/src/bindings/`
  (`clangd --check=<file>`) → no error but part 6's known tweak notes.
- [x] **Step 5: Commit**: `build: buildifier in fmt and the hook; clangd on
  Bazel's database (#106)`.

### Task 9: The checkpoint: the two timings

Last in 7a, so `verify` is measured with everything 7a put into it (the
module's copy, the plain checks, the benchmark programs' `build_test`s, the
hook's new step not being part of it).

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Measured", "Part 7, the
  checkpoint")

- [x] **Step 1: The baseline**: `just verify local` on the clean tree →
  passes; again → passes, its wall time and load written (the warm no-op).
- [x] **Step 2: The two timings** (ruling 1's protocol): the three runs
  after one line of `engine/tests/core/test_parse_version.cpp`, then the
  three after one line of `engine/src/core/parse_version.cpp`, each line
  reverted after it and a `just verify local` run to bring the cache back.
  Record every wall time, the load before and after, the tests executed and
  cached, and from one run of each a Bazel profile (`--profile`, read with
  `bazel analyze-profile`): the analysis, the critical path, the `external`
  tests', the `build_test`s' and the plain checks' times.
- [x] **Step 3: The verdict.** Write the table under "Measured". **If either
  median misses (30 s, 3 minutes; the 30 s became 45 s on 2026-12-08, Tomas:
  "Raise the mark to 45 s", with the miss kept in the record and the
  checkpoint met under 45 s: median 41.2 s, rerun 40.1 s), stop** (the stop
  rule), with where the
  time went and the ways on: narrowing the six `external` tests of
  `//tests/...` (ruling 21), the validation runners `full` (his open
  question), the benchmark programs' `build_test`s `full`, `vulnerabilities`
  out of `verify`, a measure of the Bazel server's own overhead.
- [x] **Step 4: Commit**: `docs: part 7's checkpoint, the two timings
  (#106)`.

Then the main session writes "Part 7a, as built" (each departure with its
reason, the runs, the checkpoint's numbers) into the index plan, and, if the
checkpoint was met, starts
[7b](2026-12-07-bazel-part-7b-the-workflows-on-bazel.md) on the same branch.
