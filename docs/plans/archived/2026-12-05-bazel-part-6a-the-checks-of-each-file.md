---
type: plan
tags: [bazel, build-system, checks, clang-tidy, include-what-you-use, lint, format, spelling, typing]
summary: "Plan of part 6a of the move to Bazel, the first half of the checks as targets: what parts 1 to 5 left, the locked check tools as labels, the by-change tier over //..., the per-directory format, lint and spelling tests, the one-test checks (docstrings, typing, devdata, workflows, libraries), clang-tidy and include-what-you-use a translation unit, and the headers and the layering. It holds the constraints, rulings and files both halves share; part 6b follows it on the same branch."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-05-bazel-part-6b-the-database-the-docs-and-the-runners.md, docs/plans/archived/2026-12-05-bazel-part-5a-the-flavours-and-the-sanitizers.md, docs/plans/archived/2026-12-05-bazel-part-5b-the-tools-and-the-full-tier.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/adr/0086-no-bot-opens-update-pull-requests.md, docs/architecture/libraries.md, docs/architecture/stores.md, docs/architecture/testing.md]
---
# The move to Bazel, part 6a: the checks of each file

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Part 6's goal:** every check of spec §6.8 that Bazel runs is a test target,
by change at each commit and again in the full tier, beside the untouched old
commands; clangd's compile database comes from Bazel; each validation runner
is a target. The pass mark (spec §8's row 6): each check fails on a planted
fault and passes on the tree, and a docs-only change runs the docs' checks
alone. (The index plan's row 6 gives the first half alone; the spec's row is
the mark.) Ten tasks are past one plan's size, so part 6 is two plans, run one
after the other on the one branch `bazel-part-6`, in one nested session:
**this one, 6a** (tasks 1 to 5 and a checkpoint), then
[**6b**](2026-12-05-bazel-part-6b-the-database-the-docs-and-the-runners.md)
(tasks 6 to 10). The tasks keep one numbering across both.

**6a's goal:** what parts 1 to 5 left to part 6, done; the locked check tools
reachable as labels; the by-change tier over `//...`; format, lint and
spelling as one test a kind a directory; docstrings, typing, devdata, the
workflows and the libraries as targets; clang-tidy and include-what-you-use
as one test a translation unit, the group headers' `_virtual_includes` paths
mapped back; the headers alone and the layering held where Bazel's own
features do not hold them.

**Architecture:** one macro, `sq_checks()`, called in every BUILD file, makes
the per-directory tests of its package from a glob of its files; each test
runs one main, `engine/bazel/check_main.py`, from a copy of what it declares
(`sq_tree`, as the Python tests run), with its tool from the pixi lock or
`uv.lock`'s hub and its settings declared, so a settings change reruns the
kind. The C++ checks read each translation unit's compile line from Bazel's
own `CppCompile` action through an aspect (`engine/bazel/actions.bzl`'s
pattern), rewritten by one module, `engine/bazel/compile_lines.py`, that 6b's
clangd database shares. One test, `//:checks_cover_test`, holds that every
file git lists is taken by a check or named as left out.

**Tech stack:** Bazel 9.3.3, rules_cc 0.2.29, rules_python 2.5.2, the locked
LLVM 23.1.6 (`clang-tidy`, `clang-format`), include-what-you-use 0.27,
actionlint 1.7.12 and zizmor 1.33.1 (`tools/pixi.lock`); ruff, rumdl, typos,
ty, mypy, numpydoc, pydoclint and gersemi from `uv.lock` through
`@sqlearn_pypi`; buildifier (new, task 2).

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §5, §6.4, §6.7,
§6.8, §6.12, §8's row 6 and §9;
[the inventory](../../specs/archived/bazel-inventory.md), §1.9, §2.1, §3
(`_checks`, `_tidy`, `_layering`, `_libraries`, `_hygiene`), §4 (`test_tidy.py`,
`test__tidy.py`, `test__layering.py`), §5 and §8.5;
[the index plan](2026-12-03-bazel.md), "What each later part must settle" (part
6, "Part 6, from part 5a", "Part 6, from part 5b", and part 5b's minor on
`repos.bzl`), the rule on work built early, "Waiting on Tomas" (Linux's skip
list's size).

The sections below up to "The files" are shared: 6b refers to them and does
not repeat them.

## Global constraints

- Work on the branch `bazel-part-6` of this checkout, cut from `main` at
  `2349fb8` or later (part 5 merged). One controller in the checkout
  (`HANDOFF.md`'s trap). The CMake build, its presets, `pyproject.toml`'s
  build sections, `just/`'s recipes, the git hooks and the old workflows are
  not changed; `just check local <type>` and `just validate local <area>`
  stay the judge until part 7 cuts `just` over. `validation/` and `tests/`
  change only where a task names the file; a module the old commands use
  (`_libraries.py`, `_layering.py`, `__main__.py`) gains what Bazel needs
  beside what they need, never in its place.
- A test file of fate R or D (`tests/engine/test_tidy.py`,
  `tests/validation/test__tidy.py`) is not edited: the old commands still run
  it. Each of its properties (inventory §5) gets a Bazel home in this part,
  named beside the property in the index plan; the files are deleted with
  CMake at part 7. Their `not_ported` reasons (`tests/engine/BUILD.bazel`:
  "rewritten at part 6"; `tests/validation/BUILD.bazel`: "Bazel's clang-tidy
  (part 6) replaces") are corrected to say part 6 gave the properties their
  homes and part 7 deletes the files.
- No check runs a benchmark (ADR 0072), and no benchmark is run.
- A new rule set, tool, package or action needs Tomas: buildifier (task 2)
  and MathJax's fetch by Bazel (task 7) are the two this part may bring, each
  the agent's call, taken only on the condition its task states, and listed
  under "Waiting on Tomas". Nothing else new: no new Python package (every
  Python tool is `uv.lock`'s, through the hub), no rule set for linting
  (aspect_rules_lint, bazel_clang_tidy, bazel_iwyu, rules_mypy) and none for
  the compile database (hedron's, wolfd's, kiron1's), no new action (ADR
  0001, 0084, 0086).
- Every new store (clangd's database and its index, task 6; MathJax in the
  repository cache, task 7) has its row on `docs/architecture/stores.md` in
  the commit that makes it (ADR 0082).
- Linux is built and tested on GitHub alone (ADR 0083). A step that needs a
  run says so with **[GitHub]**. Tomas has authorised, for this part, the
  pushes of `bazel-part-6` and the runs of `bazel.yml` on it that the tasks
  need, ADR edits, `just verify local` at the end, and the merge into `main`
  once the pass mark is met and a whole-branch review is clean (`HANDOFF.md`,
  his word of 2026-12-04): nothing here asks before a push. No push to `main`
  but the merge; no tag, no release, no `verify.yml`, no `run.yml`. A scratch
  commit for a break on purpose has a commitlint subject (`test: break ... on
  purpose (#106)`) and is undone by `git revert`, checked exact.
- Runs are started and watched as part 4's were: the run's id from `gh run
  list --workflow bazel.yml --branch bazel-part-6`, never from `gh workflow
  run`'s answer; `gh run watch <id> --exit-status --interval 60` in the
  background; a failed run read before another starts; both places started
  together.
- macOS stays green: at every commit that touches a Bazel file,
  `tools/bin/bazel test --test_tag_filters=-full //...` on this Mac passes
  (`//engine/... //tests/...` until task 1 widens the patterns), as many as
  before plus the new ones; the old commands stay the judge
  (`just check local all`, `just test local python`, `just test local
  engine`).
- Every new `select` on the place comes from `engine/bazel/platforms.bzl`
  (`sq_by_place`), whose message ends "Windows waits for #89";
  `one_home_test` holds what is written once.
- Nothing downloads after the fetch a task names: builds with
  `--lockfile_mode=error`, tests with the network off. A new repository
  updates `MODULE.bazel.lock` (`tools/bin/bazel mod deps
  --lockfile_mode=update`), its diff read (that repository's entries alone),
  in the commit that adds it.
- A check never writes into the checkout: it runs from a copy in
  `TEST_TMPDIR`, under `GIT_CEILING_DIRECTORIES`, with its tools' caches
  (`RUFF_CACHE_DIR`, mypy's, ty's, rumdl's) in `TEST_TMPDIR` too. What writes
  the tree is a `bazel run` target (6b's runners' results, clangd's
  database), never a test.
- At a commit: the hook, the tests of what the commit touches, `just fmt local
  all` before it. No `just verify local` until the end (the main session's).
- Commit messages `type: ... (#106)`, the subject and each body line at most
  72 characters, no attribution line. British English in prose, American
  spelling in identifiers.

## Settled before this plan (for 6a and 6b)

Each is the agent's call, his to overrule, with what it rests on and what it
costs if it is wrong. The first five are the ones he should read first.

- **The pass mark, read for each check.** Spec §8's row 6: "each check fails
  on a planted fault and passes on the tree; a docs-only change runs the
  docs' checks alone". A check, and its planted fault:
  - format: a Python file, a Markdown line, a C++ file, a CMake file and a
    Bazel file each put out of form fails its directory's format test,
    naming the file;
  - lint: an unused import (ruff), a Markdown line past 80 columns (rumdl), a
    buildifier warning fail their directory's lint test;
  - spelling: a misspelt word in a page fails its directory's spelling test;
  - docstrings: a parameter missing from a docstring under `src/` fails its
    directory's docstrings test;
  - typing: a wrong annotation under `src/` fails `//:typing_test`;
  - devdata: the word in `src/sqlearn` fails `//:devdata_test`;
  - workflows: an action not pinned to a commit fails `//:workflows_test`;
  - libraries: a dependency of `pyproject.toml` with no row, and a
    `bazel_dep` with no row, fail the libraries check;
  - links and the commands the docs name: a broken link fails
    `//tests/docs:test_links` (part 3's target);
  - the stubs: an edited line of `src/sqlearn/_native.pyi` fails
    `//tests/engine:test_bindings` (part 3's target);
  - clang-tidy: a raw `new` planted in a group's source, and pointer
    arithmetic planted in a header of another group than `raw`, fail their
    translation units' tidy tests with the check's name; the two standing
    cases of `engine/tests/must_not_pass_tidy/` are tests that pass only when
    clang-tidy fails them with their one check;
  - include-what-you-use: an include planted and not used fails its unit's
    test (macOS);
  - the headers alone: a header planted without an include it needs, and one
    without its `#pragma once`, each fail the build of `//...`;
  - the layering: an include of a group not depended on fails the build
    (`layering_check`), and a dependency no source includes fails
    `//engine:layering_test`;
  - the docs (6b): a doctest's expected output changed fails `//:docs_test`;
  - the validation runners (6b): a reference value changed so a case fails
    fails its runner's target;
  - the cover test: a file planted where no check's glob takes it fails
    `//:checks_cover_test`, naming it.
  A docs-only change (one word of a page under `docs/architecture/`) runs, in
  a by-change run after a passed one, exactly: that directory's format, lint
  and spelling tests, `//:docs_test`, the tests that declare that page as
  data (the commands' test, and the stores', libraries' or links' tests when
  the page is theirs), and the `external` tests, which run every time (part
  4's ruling, "Waiting on Tomas"). Read from the run's build events, as part 4
  read its second run. Rests on: spec §8; part 5's planted faults, the same
  pattern. Costs: a planted fault is weak evidence where one stands for a
  kind (task 10 names each).
- **The grain** (spec §6.8, §9: "no coarser than a directory"): one test a check
  kind a directory for format, lint, spelling and docstrings, named
  `<kind>_<dir>` in the package that owns the directory (`//:format_docs_adr`,
  `//engine/src/core:format` for the package's own folder), tagged `check` and
  `check_<kind>`, so part 7's `just check local format` is
  `--test_tag_filters=check_format`; one test a translation unit for clang-tidy
  and include-what-you-use (`<target>_tidy_<file>`, `<target>_iwyu_<file>`),
  made where the unit's target is made (`sq_group`, and the bench, fuzz,
  extension and bindings BUILD files); one test each for typing, devdata, the
  workflows and the docs; one a runner. Each check kind's tests of a directory
  run its tools in one process, the tools of each kind in order, every one run
  whatever another gave (as `_checks.run` does today). Rests on: about 130
  directories of our files (1,169 files less `old_python/` and the submodules,
  2026-12-05): a test a file would be about 3,500 targets for format, lint and
  spelling alone; a test a package, 44, would rerun a whole `docs/` on one word.
  Costs: about 450 targets for the three kinds, about 106 for the C++ units (53
  units, each a tidy and, on macOS, an include test), each with its copy; the
  by-change tier's no-op time and its first cold run are measured in task 2 and
  again in task 10.
- **Each check runs from a copy of what it declares, with a locked tool.**
  The per-directory and one-test checks run `engine/bazel/check_main.py`
  from an `sq_tree` copy of their files and their settings (`pyproject.toml`
  for ruff, rumdl, typos, ty, mypy, numpydoc and pydoclint; `.clang-format`
  at every depth; `.gersemirc`; `engine/.clang-tidy` and
  `engine/src/raw/.clang-tidy`; `engine/iwyu.imp`), copied into
  `TEST_TMPDIR` as part 4's cure has it, so no tool walks up to the
  checkout's settings through the execution root. Tools: clang-format and
  clang-tidy from `@sq_locked_llvm`; include-what-you-use (with its shipped
  mapping `python3.8.imp`), actionlint and zizmor from `@sq_build_tools`,
  each a link to `tools/.pixi/envs/default/bin`, watched as the others are;
  the Python tools from the hub, their scripts on `PATH` as the pytest main
  puts them (`PYTHONUSERBASE`, part 3). A tool's version moves the tools'
  identity or `uv.lock`, so every test of its kind reruns. The main refuses
  a run given no file ("nothing was checked"), part 1's rule. Rests on: spec
  §6.7's copy and §6.8; part 3's main. Costs: one copy a test (small: one
  directory's files and three or four settings files).
- **Every file is checked or named: `//:checks_cover_test`.** Each
  `sq_checks()` writes its package's list of what each kind takes, and the
  cover test compares their union with `git ls-files --cached --others
  --exclude-standard`, both ways: a file git lists that no check takes fails
  (a new package without `sq_checks()`, a directory left out), and so does a
  file a glob takes that git ignores (`docs/_static/mathjax/`,
  `__pycache__/`, a tool's cache), unless the macro's `exclude` names it with
  a reason. The same test holds the C++ units (task 4): every source of
  `_tidy.SOURCES`' pathspecs has its tidy test, and no tidy test names a
  submodule's file: the home of `_tidy`'s "no source skipped unseen" and of
  `test__checks.py::test_the_cxx_checks_read_our_cxx_and_not_the_submodules`.
  It reads git's state of the checkout, so it is `external` and `no-cache`:
  **a ninth `external` test**, which a second run with nothing changed runs
  (part 4's mark as changed, "Waiting on Tomas"). Costs: about 1 s a run.
- **Bazel's own files are formatted and linted** (spec §6.8, a check none has
  today): by buildifier, which no lock holds. **A new tool, flagged for
  Tomas**: buildtools' release binaries (Apache-2.0) for the three places,
  pinned by SHA-256 in `tools/checksums.txt` and fetched by
  `tools/fetch.sh`, as Bazel's and gitleaks' are (spec §6.1); conda-forge
  has buildifier 10.2.0 for `linux-64` alone, so the pixi lock cannot hold
  it. Its row joins `docs/architecture/libraries.md`'s "Pinned programs"
  and the tools' proof (`validation/_tools.py`) (ADRs 0084, 0086). Its lint
  runs with an explicit `--warnings` list, chosen in task 2 and written
  with each left-out warning's reason, not its default set, which on about
  94 Bazel files would bring docstring warnings by the hundred. Costs: one
  more pinned program; every Bazel file formatted once (a commit of its
  own, `style: Bazel's files formatted by buildifier (#106)`).
- **ruff's first-party modules are named in `pyproject.toml`**
  (`[tool.ruff.lint.isort] known-first-party`, the top-level modules and
  folders of ours: `sqlearn`, `validation`, `tests` and the others the tree
  shows today): ruff's import sorting classifies a module as ours by finding
  it in the tree (`_checks`' `layout`), which a directory's copy cannot show,
  so a lint test of one directory would sort another way than the whole
  tree. With the list, a directory's lint depends on its files and the
  settings alone. Held by a case: `ruff check` of the whole tree gives the
  same findings with and without the list (none). Costs: a new top-level
  module of ours must be added to the list, or its imports sort as
  third-party (a lint failure that says so, not a silent pass).
- **clang-tidy and include-what-you-use run inside their tests**, not as
  build actions: spec §5 asks every check to run again in the full tier, and
  a build action's result is answered from the cache. Each test rebuilds the
  unit's execution root in `TEST_TMPDIR` from its compile action's inputs
  (each input linked at its exec path from its runfile) and runs the locked
  tool there with the action's own arguments. Costs: the tests' runfiles
  carry each unit's headers and DuckDB's, about the compile's own inputs.
- **The compile line clang-tidy reads is Bazel's, of the configuration the
  unit is built in**: the groups, their tests and the fuzz targets' objects
  in `dev`, with the place's default compiler
  (Xcode's clang on macOS, the locked Clang on Linux); the benchmark
  programs, the bindings and the extension through the release transition
  (`engine/bazel/release.bzl`), as the module builds them. Today's tidy reads
  `llvm-dev` (the locked LLVM's line) for the groups, and the wheel's build
  (Xcode's clang) for the bindings and the extension. The locked LLVM's line
  for the groups on macOS would need a transition that sets the compiler, a
  Starlark setting, so a folder of its own (`-ST-<hash>`) and a second compile
  of every group (part 5a's measure, about 40 s cold): not taken. **Flagged
  for Tomas.** Rests on: today's tidy already reads Xcode's lines for the
  bindings and the extension with no finding of its own. Costs: a finding
  only the locked LLVM's flags would show on macOS is missed there; Linux,
  whose one compiler is the locked Clang, still reads it.
- **The group headers' `_virtual_includes` paths are mapped back** (the index
  plan's part 6 items from 5a and 5b), as `_coverage.equivalences` does:
  `engine/bazel/compile_lines.py` puts `-Iengine/src` before each
  `-I<bazel-out>/engine/src/<group>/_virtual_includes/<group>`, so a group's
  header is read at its source path (its folder's `.clang-tidy` is the one
  found, a finding names the file a reader opens, `HeaderFilterRegex`
  matches), the virtual folder kept after it for the one header Bazel
  generates (core's `build_identity.hpp`); it drops the layering check's
  arguments (`-fmodule-name=`, `-fmodule-map-file=`, and the strict
  declared-use flag of `layering_check`), whose module maps name the virtual
  paths and are the build's check, not tidy's. Like `VIRTUAL`, it assumes a
  group's include prefix is its folder's name (`sq_group`'s
  `strip_include_prefix = "/engine/src"`); a `_virtual_includes` folder it
  cannot place is refused with a `Fix:` line, as `_coverage.unplaced` does.
  `-Iengine/src` on every compile is still not taken (part 5a's reasons).
  Rests on: part 5b's mapping, proven to the line. Costs: tidy's line differs
  from the build's by those arguments, which a test of the module holds.
- **The headers alone and the layering stay Bazel's features** (spec §6.4,
  §6.8): `parse_headers` with `--process_headers_in_dependencies` and
  `layering_check`, part 1's, in the build of every by-change run, so a
  failure fails the run. Two of today's rules have no twin there, and task 5
  gives each one: a header included twice in one unit, today's guard check
  (`engine/cmake/headers_alone.cmake`: "twice, so a missing guard fails"),
  which a header's parse alone does not catch; and `_layering.py`'s
  stale-dependency and `..` rules, kept in `_layering.py` and fed by a
  manifest each `sq_group` writes, run by `//engine:layering_test`.
  Bazel refuses a cycle itself.
- **include-what-you-use is macOS's alone, as today**: its tests are
  incompatible on Linux, so each is a line of `skipped_on_linux.txt`'s
  `[change]` and `[dev]` sections (part 4's scheme), about 106 lines (53
  units in two sections), with `bench_hardening`'s tidy test, which is
  macOS's alone as its program is. This
  joins his open question on the list's size (part 5a's ruling: "Keep it,
  or let the check take a pattern"); task 5 does not change the scheme.
- **The by-change tier is `//...`**: the checks live in the packages that
  own their files, the root and `//validation` among them, so `bazel.yml`'s
  default patterns, the skip check's "default patterns", `full.sh`'s
  `EVERY` and `full_rows_test` move from `//engine/... //tests/...` to
  `//...`, less what they leave out today. `.bazelignore` keeps
  `old_python/`, the submodules and the build folders out.
- **What stays outside Bazel, as spec §6.8 and §6.12 say**: lockfile,
  secrets, commits, attribution, leftovers and files (they read git, the
  index or uv: recipes and the hook's), vulnerabilities (the network),
  `just fmt` (it writes files), the git hooks themselves. Part 6 does not
  touch them.
- **clangd's database is ours** (6b, task 6): `bazel run
  //engine/bazel:compile_commands` writes `compile_commands.json` at the
  checkout's root (git ignores it already), from the same aspect and the same
  mapping as clang-tidy's, no new rule set. `.clangd` keeps pointing at
  CMake's database until part 7: `tests/engine/test_presets.py` (fate R,
  run by the old commands) holds it there.
- **MathJax under Bazel** (6b, task 7): the docs test needs
  `docs/_static/mathjax/`, which `just fetch local mathjax` downloads today;
  a repository rule fetches the same two npm tarballs at
  `just/fetch.just`'s pins (`integrity`, sha512), held equal by
  `mathjax_pins_test`, as Mull's were in part 5. **Flagged for Tomas**: the
  same files, fetched by a new path.
- **The runners' results are written by a run command** (6b, task 8, spec
  §6.8): `//validation:validate_<area>_test` runs the runner once, writes its
  results and the environment into `TEST_UNDECLARED_OUTPUTS_DIR`, and fails
  on a failed case (ADR 0016); `bazel run //validation:results -- <area>`
  copies the last passed run's files into the tree, refusing a run that
  failed or is missing, with its `Fix:` line. `validation/__main__.py` gains
  `--out <folder>` (no record kept) beside the records the old command keeps
  until part 7.

## Not in this part

Each item the index plan hands to part 6 is a task step, or here with where it
goes:

- **`just check` and `just validate` on Bazel, the hook's commands, and
  `checks.yml`**: part 7, which cuts `just` over; this part builds the
  targets and the tags part 7 will call.
- **`.clangd` pointed at Bazel's database**: part 7, with
  `tests/engine/test_presets.py` (above).
- **`validation/_checks.py`, `_tidy.py`, `_record.py`, and the tests of fate
  D or R** (`test__checks.py`, `test__tidy.py`, `test_tidy.py`): deleted at
  part 7; the properties they pin get their homes here.
- **The stubs' writer (`just build local stubs`) on Bazel's module**: part 7,
  as the index plan has it; the stubs' comparison is part 3's target, reviewed
  in task 1.
- **gersemi's CMake files**: most go at part 7 with CMake; the format check
  of CMake files keeps running on what is left (DuckDB's step's project).
- **`fetch inventories`** (intersphinx's files, the network, unpinned):
  stays a recipe (inventory §2.3).
- **Windows' checks**: part 8 (#89).
- **The review of the tooling's size**: after the move (`HANDOFF.md`).

Pieces built early by an earlier part whose subject is part 6's, reviewed in
task 1 under Tomas's rule of 2026-12-04 (each kept as it is unless the review
finds a flaw): `//tests/docs:test_links` and `:test_commands` (the links
check, part 3); `//tests/validation:test__libraries`' two real-file tests (the
libraries check, part 3); `//tests/engine:test_bindings`' stubs comparison
(part 3); `//tests/validation:test__licences`' real check (parts 3 and 4); and
part 1's `parse_headers` and `layering_check` features (the headers alone and
the layering). The index plan's lists of pieces built early name none for
part 6 (parts 4 and 5a: none; part 5: `full.sh`, part 7's).

## What this part asks of the machine and the network

- **This Mac**: every task's checks; the first cold run of all new tests
  (the copies, clang-tidy and include-what-you-use over about 53 units each,
  the docs' Sphinx build, the runners: minutes); warm by-change runs of
  `//...` several times a task. No benchmark.
- **The network, from this Mac**: buildifier's three release binaries
  (task 2), and MathJax's two npm tarballs (task 7), each once, into the
  lock's environment or Bazel's repository cache. From the runners: the
  same, once each place.
- **GitHub**: about 8 to 12 dispatches of `bazel.yml`, each of both places,
  each ending in `clean.yml`; about 10 pushes of the branch, each starting
  `checks.yml`; 10 to 20 runner-hours, free (a public repository). The
  entry's size watched against the 2 GB bound.

## Review focus

1. **A check that passed having checked nothing**: an empty file list, a
   directory no glob takes, a tool that found no settings and checked with
   its defaults, a translation unit with no tidy test. The main's refusal of
   no file, `//:checks_cover_test`, and a case that each tool read the
   declared settings (a setting changed in the copy changes its verdict).
2. **A check that read what it does not declare**: a tool walking up to the
   checkout's `pyproject.toml` or `.clang-tidy` through the execution root, a
   tool from Homebrew's `PATH`. Copies in `TEST_TMPDIR`, the main's `PATH`,
   and a case each.
3. **clang-tidy on a line that is not the build's**: the mapping drifting
   from the build, a header analysed at a path no `.clang-tidy` governs, the
   raw layer's relaxation lost. The module's cases, the raw case, the two
   standing cases.
4. **A check that writes the tree**: every check runs from its copy; only
   `bazel run` targets write, and only what they name.
5. **A Linux run that lost a check**: the skip check's lists, read after
   each run.

## The files

| Path | What it is |
|---|---|
| `engine/bazel/checks.bzl` | `sq_checks()`, `sq_check()`: the per-directory and one-test checks, their tags, each package's list for the cover test |
| `engine/bazel/check_main.py`, `engine/bazel/tests/checks/` | the checks' main (tools, copy, refusals) and its cases |
| `engine/bazel/compile_lines.py`, its cases | a unit's compile line for clang-tidy, include-what-you-use and clangd: the `_virtual_includes` mapping, the layering arguments dropped, the refusal |
| `engine/bazel/tidy.bzl` | the aspect reading a unit's `CppCompile`, `sq_tidy_test`, `sq_iwyu_test` |
| `engine/bazel/group.bzl`, `engine/bench/BUILD.bazel`, `engine/fuzz/BUILD.bazel`, `engine/extension/BUILD.bazel`, `engine/src/bindings/BUILD.bazel`, `engine/tests/must_not_pass_tidy/BUILD.bazel` | the units' tidy and include tests; the groups' manifest; the twice-included headers |
| every `BUILD.bazel` of ours (44) | its `sq_checks()` call |
| `BUILD.bazel` (root) | `typing_test`, `devdata_test`, `workflows_test`, `checks_cover_test`; 6b's `docs_test` |
| `engine/bazel/toolchain/repos.bzl` | clang-tidy and clang-format in `@sq_locked_llvm`; include-what-you-use, its mappings, actionlint and zizmor in `@sq_build_tools` |
| `engine/bazel/tests/BUILD.bazel`, `one_home_test.py` | part 1's raw selects onto `sq_by_place`, and the guard that keeps them there |
| `validation/_libraries.py`, `validation/_layering.py` | Bazel's rule sets as a source; a manifest from Bazel |
| `pyproject.toml` | ruff's `known-first-party` |
| `tools/checksums.txt`, `tools/fetch.sh`, `tests/checks/test_tools_fetch.py`, `validation/_tools.py`, `docs/architecture/libraries.md` | buildifier, a pinned release binary |
| `.github/workflows/bazel.yml`, `engine/bazel/full.sh`, `engine/bazel/skipped_on_linux.txt`, `engine/bazel/tests/full_rows_test.py`, `tests/checks/test_workflows.py` | the patterns `//...`; the new skips |
| 6b: `engine/bazel/BUILD.bazel` (`:compile_commands`), `engine/bazel/toolchain/mathjax.bzl`, `MODULE.bazel`, `validation/BUILD.bazel`, `validation/__main__.py`, `docs/architecture/{setup,stores,testing}.md` | the database, MathJax, the docs test, the runners, the pages |

---

### Task 1: What parts 1 to 5 left, the tools as labels, the patterns

Nothing new is checked yet. Each item is checked against the code first, and
one found done already is written as done, with its commit, in the task's
report. Three commits.

**Files:**

- Modify: the four files with a raw `"@platforms//os:<x>":` select key on
  `2349fb8`: `engine/bazel/tests/BUILD.bazel` (`_EXTENSIVE`, `_FAST`, and the
  selects near lines 216 and 264), `engine/bazel/toolchain/BUILD.bazel` (the
  toolchain's `args`, near line 366), `engine/bazel/toolchain/probe/allowed.bzl`
  (`_by_place`, near line 96), `engine/src/raw/BUILD.bazel` (`test_deps` and
  `tests`, near lines 56 and 67); `engine/bazel/tests/one_home_test.py` (the
  guard), `engine/bazel/toolchain/repos.bzl` (the tools; the comment naming
  `step_records.SYSTEM_TOOLS`, part 5b's minor),
  `engine/bazel/toolchain/BUILD.bazel` if a label needs exporting,
  `.github/workflows/bazel.yml`, `engine/bazel/full.sh`,
  `engine/bazel/tests/full_rows_test.py`, `tests/checks/test_workflows.py` (its
  default patterns' case), `docs/architecture/testing.md` (the patterns, one
  line)

**Interfaces:**

- Changes: every `select` keyed on the place in an `engine/` Bazel file goes
  through `sq_by_place`; `one_home_test` fails a `select` whose key is
  `@platforms//os:<x>` outside `engine/bazel/platforms.bzl` (a
  `target_compatible_with` list stays allowed: it is no select), unless an
  allow-list in the test names the file and select with its reason. The
  toolchain's select is the one that may need it: `sq_by_place` fails on a
  place it does not know, and a toolchain's `args` are read when Bazel
  resolves toolchains for any platform, so an unknown place must find no
  toolchain of ours (`no_other_toolchain_test`), not a `sq_by_place`
  failure. Step 4 converts it only if that test and a resolution on an
  unknown platform still give "no toolchain"; else it stays raw, on the
  allow-list with that reason.
- Produces: `@sq_locked_llvm//:clang-tidy` and `:clang-format` (links to the
  locked ones); `@sq_build_tools//:include-what-you-use`, `:iwyu_mappings`
  (the shipped `share/include-what-you-use/*.imp`), `:actionlint`,
  `:zizmor`, each failing with `Fix: bash tools/fetch.sh` when missing, each
  watched so a moved lock remakes it.
- Changes: the default patterns are `//...` in `bazel.yml`, the skip check's
  default-patterns test, `full.sh`'s `EVERY` (less what it leaves out
  today), and `full_rows_test`.

- [x] **Step 1: The early pieces, reviewed** (Tomas's rule of 2026-12-04).
  For each of `//tests/docs:test_links`, `:test_commands`,
  `//tests/validation:test__libraries`, `//tests/engine:test_bindings`,
  `//tests/validation:test__licences`, and part 1's `parse_headers` and
  `layering_check`: what it declares against what it reads (a file read and
  not declared is a flaw: it would not rerun); whether it fails on its fault
  (break each once: a broken link, a library with no row, a stub line
  edited, a licence row's digest changed); whether it is in the by-change
  tier. Write each verdict in the task's report; a flaw found is fixed in
  this task's first commit, or named for the task that owns its subject (the
  libraries' sixth source is task 3's; the headers' guard and the stale
  dependency are task 5's).
- [x] **Step 2: Write the failing tests of the first commit**: in
  `one_home_test`, the raw-select guard (fails today, naming the
  seven selects of the four files).
- [x] **Step 3: Run** `tools/bin/bazel test //engine/bazel/tests:one_home_test`
  → fails naming the seven.
- [x] **Step 4: Write** the selects through `sq_by_place`, each Linux branch
  what the default branch gave, on both Linux places: `-D_GLIBCXX_ASSERTIONS`
  for `_EXTENSIVE` and `_FAST`, `-ffunction-sections` near line 216 (its
  Linux key), nothing near line 264 (macOS's `-fstack-clash-protection`),
  nothing for the raw group's and the toolchain's Linux branches; the
  toolchain's as the interface above says. Each target's analysed lines are
  the same before and after (`tools/bin/bazel aquery` on one compile of each
  file, both systems' flags tests passing).
- [x] **Step 5: Run** step 3's command → passes; `tools/bin/bazel test
  --test_tag_filters=-full //engine/... //tests/...` → as many pass as
  before. Break on purpose: one raw select put back → the guard fails naming
  it. Put it back.
- [x] **Step 6: Commit**: `refactor: part 1's place selects onto sq_by_place
  (#106)`.
- [x] **Step 7: Write the failing tests of the second commit**: in
  `engine/bazel/toolchain/tests/` (or `test_tools_test.sh`'s pattern), each
  new label runs and prints its version, the lock's (clang-tidy 23.1.6,
  include-what-you-use 0.27, actionlint 1.7.12, zizmor 1.33.1), and its real
  path lies under `tools/.pixi/envs/default/`.
- [x] **Step 8: Run** `tools/bin/bazel test //engine/bazel/toolchain/...` →
  the new cases fail (no label).
- [x] **Step 9: Write** the links in `repos.bzl`, and the comment found by
  its text `step_records.SYSTEM_TOOLS` (now one list a step:
  `DUCKDB_SYSTEM_TOOLS`, `OPENBLAS_SYSTEM_TOOLS`).
- [x] **Step 10: Run** step 8's command → pass; `MODULE.bazel.lock`
  unchanged (`git diff --exit-code MODULE.bazel.lock`: the repositories are
  local). Commit: `build: the locked check tools as labels (#106)`.
- [x] **Step 11: Write the failing tests of the third commit**:
  `full_rows_test` and `test_workflows.py`'s default-patterns case expect
  `//...`.
- [x] **Step 12: Run** `tools/bin/bazel test
  //engine/bazel/tests:full_rows_test //tests/checks:test_workflows` → fail.
- [x] **Step 13: Write** the patterns. Then `tools/bin/bazel query 'tests(//...)
  except tests(//engine/... + //tests/...)'` → empty (nothing new yet), and
  `tools/bin/bazel test --test_tag_filters=-full //...` → the same tests
  pass as with the old patterns.
- [x] **Step 14: Commit**: `ci: the by-change tier over //... (#106)`.
- [x] **Step 15 [GitHub]**: dispatch both places by change → green, the skip
  check run on `//...` with today's `[change]` list unchanged (nothing new is
  incompatible yet), `changed` as part 5 left it. Write the run ids.

### Task 2: Format, lint and spelling, one test a kind a directory

**Files:**

- Create: `engine/bazel/checks.bzl`, `engine/bazel/check_main.py`,
  `engine/bazel/tests/checks/BUILD.bazel`,
  `engine/bazel/tests/checks/check_main_test.py`,
  `engine/bazel/tests/checks/checks_test.bzl`
  (the macro's analysis cases), `engine/bazel/checks_cover.py` (the cover
  test's body)
- Modify: every `BUILD.bazel` of ours (the `sq_checks()` call; under
  `engine/`, beside `sq_bazel_files()`), the root `BUILD.bazel`
  (`checks_cover_test`), `pyproject.toml` (`known-first-party`),
  `tools/checksums.txt`, `tools/fetch.sh`, `tests/checks/test_tools_fetch.py`
  (buildifier's cases), `validation/_tools.py` and its test,
  `docs/architecture/libraries.md` (buildifier's row), `.bazelignore` or a
  new `REPO.bazel` (`ignore_directories`),
  `engine/bazel/toolchain/repos.bzl` (`@sq_build_tools//:buildifier`)

**Interfaces:**

- Produces: `sq_checks(exclude = {})`: for each directory of the package's
  files (a glob of the package, `exclude` a dictionary of pattern to reason),
  `format_<dir>`, `lint_<dir>` and `spelling_<dir>` where it holds files of
  the kind (the package's own folder: `format`, `lint`, `spelling`), each a
  `py_test` of `check_main.py` from an `sq_tree` copy, tagged `check` and
  `check_<kind>`; and `:checked_files`, the package's list of each kind's
  files, for the cover test.
- Produces: `check_main.py --kind <kind> --file <path> ...` (and
  `--settings <path> ...`): format runs `ruff format --check --force-exclude` on
  the Python, `rumdl fmt --check` on the Markdown, the locked
  `clang-format --dry-run -Werror` on the C++, `gersemi --check` on the CMake
  files, `buildifier -mode=check` on the Bazel files; lint runs
  `ruff check --force-exclude`, `rumdl check`,
  `buildifier -lint=warn -mode=check --warnings=<the list>`; spelling runs
  `typos --force-exclude`. Every step runs whatever another gave; exit 1 if one
  failed, each tool's output kept; exit 1 with "nothing was checked" when given
  no file.
- Produces: `//:checks_cover_test` (`external`, `no-cache`): the union of
  every `:checked_files` against git's listing, both ways; a file listed and
  not taken, or taken and ignored by git, fails, naming it with its `Fix:`
  line.

- [x] **Step 1: buildifier.** Its release binaries for `darwin-arm64`,
  `linux-amd64` and `linux-arm64` at one buildtools version, each SHA-256
  read from the release and written into `tools/checksums.txt`;
  `tools/fetch.sh` fetches, checks and links it into `tools/bin` as it does
  gitleaks; `@sq_build_tools//:buildifier` links it. First the failing cases
  in `tests/checks/test_tools_fetch.py` (a binary whose checksum differs is
  refused; the place's binary is the one taken) and in `_tools.py`'s test,
  seen failing; then the fetch, its libraries row, `just doctor` naming it,
  `bash tools/fetch.sh` then `just check local libraries` passing. Commit:
  `build: buildifier, a pinned release binary (#106)`.
- [x] **Step 2: Write the failing tests**: in `check_main_test.py`, for each
  tool, a file written in `TEST_TMPDIR` out of form fails its kind naming
  it, and the same file in form passes; no file fails "nothing was checked";
  a setting changed in the copy (`line-length`) changes ruff's verdict (the
  settings are the copy's, not the checkout's); a step that fails does not
  stop the next. In `checks_test.bzl`: a package with files in two
  directories gets two tests of a kind, a directory with no Python file no
  format step for it, each tagged. The cover test's cases on a scratch git
  tree: an untaken file fails, a taken ignored file fails, a file excluded
  with a reason passes.
- [x] **Step 3: Run** `tools/bin/bazel test //engine/bazel/tests/checks:all` →
  every case fails (no main, no macro).
- [x] **Step 4: Write** the main, the macro, the cover test, and
  `known-first-party`. Check the list's case first: `ruff check .` from the
  checkout with and without it → the same findings (none).
- [x] **Step 5: Run** step 3's command → pass. Then call `sq_checks()` in
  every BUILD file, and run `tools/bin/bazel test --test_tag_filters=check
  //...` → every test passes on the tree (each failure on the tree is read
  first: a real finding today's `just check local format lint spelling` also
  gives is a fault of the tree, fixed in its own commit; one today's checks
  do not give is a fault of the copy or the settings, fixed here). Bazel's
  files formatted once by buildifier, in a commit of its
  own (`style: Bazel's files formatted by buildifier (#106)`), the lint's
  warnings each fixed or turned off by name in a settings file with its
  reason. Then `//:checks_cover_test` → passes, each `exclude` with its
  reason. And the root's glob: the folders git ignores that change under a
  run or exist on one machine alone (`.git/`, the `bazel-*` links,
  `.codegraph/`, `.mdindex/`, `.ruff_cache/` and the other tools' caches,
  `__pycache__/`, `docs/_static/mathjax/`, `docs/_build/`) are kept out of
  Bazel's sight in `.bazelignore` or `REPO.bazel`'s `ignore_directories`
  (the step says which and why), so no glob walks them; then
  `tools/bin/bazel query 'labels(srcs, //:checked_files)'` against `git
  ls-files --cached --others --exclude-standard` → the spelling glob takes
  nothing outside git's listing, on this Mac and in the checkpoint's Linux
  run.
- [x] **Step 6: Measure**: the number of new targets; the first cold run of
      `--test_tag_filters=check //...` (time, load); a second run with nothing
      changed (time, every check cached);
      `tools/bin/bazel test --test_tag_filters=-full //...` with nothing
      changed, against a baseline taken first in the same session on `main`'s
      tree (part 5's 27 s was measured under load), its load written beside it,
      so the analysis cost of the new targets is seen. Past 5 s more than before
      for the warm no-op run, the grain is brought to the main session before
      task 3.
- [x] **Step 7: Break on purpose**: two spaces put into a Python file's
      indentation under `validation/` → `//validation:format` fails naming it; a
      line of 90 columns in a page under `docs/adr/` → `//:lint_docs_adr` fails;
      a word misspelt on purpose in `README.md` → `//:spelling` fails; a C++
      brace moved in `engine/src/core/` → `//engine/src/core:format` fails; a
      CMake call re-indented → its directory's format fails; a Bazel file's list
      unsorted → its format or lint fails ; a new file
      `docs/x/y.md` in a new folder → `//:checks_cover_test` passes (the root's
      glob takes it) and a file in a new package with no `sq_checks()` → fails
      naming it. Put each back.
- [x] **Step 8: Run** `just check local format lint spelling` → passes (the
  old judge, unchanged by `known-first-party`). Commit: `test: format, lint
  and spelling a directory under Bazel (#106)`.

### Task 3: Docstrings, typing, devdata, the workflows and the libraries

**Files:**

- Modify: `engine/bazel/checks.bzl` (`docstrings_<dir>` under `src/`),
  `engine/bazel/check_main.py` (the kinds `docstrings`, `typing`, `devdata`,
  `workflows`), `engine/bazel/tests/checks/` (their cases), the root
  `BUILD.bazel` (`typing_test`, `devdata_test`, `workflows_test`),
  `validation/_libraries.py` (Bazel's rule sets, a sixth source),
  `tests/validation/test__libraries.py` only for new cases, the root
  `BUILD.bazel`'s `:libraries` (`MODULE.bazel` declared)

**Interfaces:**

- Produces: `docstrings_<dir>` for each directory of `src/` holding Python:
  `numpydoc lint` and pydoclint with today's filter (DOC111 is no finding; a
  pydoclint failure with no DOC line is one), from the copy, without the module:
  both parse the files with `ast` and import nothing, so today's `module=None`
  for the type was over-cautious (written in the task's report and the index
  plan).
- Produces: `//:typing_test`: ty over `src`, `tests` and `docs`
  (`[tool.ty.src]`), then mypy strict over `src` alone (`[tool.mypy] files`),
  with the stubs; it declares the Python files those import (`validation/` among
  them) as well, since ty and mypy follow imports, in an environment with the
  module and every package of `uv.lock` the Python imports (the pytest main's
  environment, `imports_sqlearn`), its caches in `TEST_TMPDIR`; one test, by
  change.
- Produces: `//:devdata_test`: the word `devdata` in no `.py` file of
  `src/sqlearn` (ADR 0053), today's `_devdata`'s message and exit codes.
- Produces: `//:workflows_test`: the locked actionlint, then zizmor
  `--offline` at today's level, over `.github/`, `_hygiene.workflows`'
  arguments.
- Changes: `_libraries.used` reads a sixth source, the `bazel_dep` names of
  `MODULE.bazel`, against the page's table "Bazel's rule sets"; the old
  `just check local libraries` reads it too.

- [x] **Step 1: Write the failing tests**: cases of each kind in
  `check_main_test.py` (a docstring missing a parameter fails, DOC111 alone
  passes; `x: int = "a"` fails typing; the word fails devdata; an action at
  a tag fails the workflows); in `test__libraries.py`, a `bazel_dep` with no
  row fails and a row with no `bazel_dep` fails; the analysis case that
  `typing_test` declares every Python file of `src`, `tests` and `docs` and
  of what they import.
- [x] **Step 2: Run** `tools/bin/bazel test //engine/bazel/tests/checks:all
  //tests/validation:test__libraries` → the new cases fail.
- [x] **Step 3: Write** the kinds, the targets, the sixth source.
- [x] **Step 4: Run** step 2's command → pass; `tools/bin/bazel test
  --test_tag_filters=check //...` → pass on the tree; each answer equal to
  today's `just check local docstrings typing devdata workflows libraries`
  on the same tree (none). Write the typing test's time cold and warm.
- [x] **Step 5: Break on purpose**: a parameter dropped from a docstring of
  `src/sqlearn/errors.py` → its docstrings test fails; a wrong return
  annotation there → `//:typing_test` fails, naming ty's or mypy's finding;
  `devdata` in a comment of `src/sqlearn/__init__.py` → `//:devdata_test`
  fails; one `uses:` of a workflow put at a tag → `//:workflows_test` fails;
  `rules_testing`'s row removed from the page → the libraries check fails
  naming it. Put each back.
- [x] **Step 6: Commit**: `test: docstrings, typing, devdata and workflows
  as targets (#106)`; and, in its own commit, `feat: the libraries check
  reads Bazel's rule sets (#106)`.

### Task 4: clang-tidy, a test a translation unit

**Files:**

- Create: `engine/bazel/tidy.bzl` (the aspect, `sq_tidy_test`),
  `engine/bazel/compile_lines.py`, `engine/bazel/compile_lines_cases_test.py`,
  `engine/bazel/tidy_test.sh` (or `.py`: the test's body),
  `engine/tests/must_not_pass_tidy/BUILD.bazel`
- Modify: `engine/bazel/group.bzl` (a tidy test for each source and test
  source of a group), `engine/bench/BUILD.bazel`, `engine/fuzz/BUILD.bazel`,
  `engine/extension/BUILD.bazel`, `engine/src/bindings/BUILD.bazel` (theirs,
  through the release transition where the unit is built there),
  `engine/bazel/checks_cover.py` and the root `BUILD.bazel` (the units),
  `tests/engine/BUILD.bazel` and `tests/validation/BUILD.bazel` (the two
  `not_ported` reasons)

**Interfaces:**

- Produces: `sq_tidy_test(name, target, src, expect = None)`: reads, through
  an aspect on `target` (configured as the unit is built), the `CppCompile`
  action whose source is `src`; writes its arguments through
  `compile_lines.py`; holds the action's inputs and the two `.clang-tidy`
  files as runfiles; at run, rebuilds the execution root in `TEST_TMPDIR`
  and runs the locked clang-tidy on `src` with those arguments
  (`--warnings-as-errors` as `engine/.clang-tidy` has it). With `expect`, it
  passes only when clang-tidy fails and names exactly the checks of
  `expect`. Tagged `check` and `check_analysis`.
- Produces: `compile_lines.py rewrite`: the mapping and the drops of "Settled
  before this plan"; refuses a `_virtual_includes` folder it cannot place,
  with `Fix:`.
- Produces: a tidy test for each of our C++ sources of `_tidy.SOURCES`'
  pathspecs (the groups' sources and tests, the bench, the fuzz targets, the
  extension's, the bindings'), never for `must_not_compile/`, `canary/`,
  `tysan/`, `engine/tests/msvc/` or `engine/src/raw/stack_walk_windows.cpp`; the
  two cases of `must_not_pass_tidy/` with `expect` (`raw_new.cpp`:
  `cppcoreguidelines-owning-memory`; `pointer_arithmetic.cpp`:
  `cppcoreguidelines-pro-bounds-pointer-arithmetic`).
- Changes: `//:checks_cover_test` holds the units: every source of those
  pathspecs (less the three folders, the two cases, and the files of another
  platform, by name as `_tidy` leaves them out through
  `_groups.other_platform`: `engine/src/raw/stack_walk_windows.cpp` and
  `engine/tests/msvc/*.cpp`) has one tidy test; none names a file of a
  submodule.

- [x] **Step 1: Write the failing tests**: `compile_lines_cases_test.py` (a
  line with core's virtual folder gets `-Iengine/src` before it; the
  layering arguments go; an unknown virtual folder is refused; a line with
  none passes unchanged but for the drops); `tidy_cover` cases (a source with
  no tidy test, a test of a submodule's file); the two standing cases and a
  case `raw_relaxed_test` that clang-tidy's enabled checks for a source of
  `engine/src/raw/` are core's less exactly the pointer-bounds family and
  `reinterpret_cast` (today's
  `test_the_raw_layer_relaxes_only_its_pointer_checks`, read from the
  copy's two files).
- [x] **Step 2: Run** `tools/bin/bazel test
  //engine/bazel:compile_lines_cases_test //engine/tests/must_not_pass_tidy:all
  //:checks_cover_test` → fail.
- [x] **Step 3: Write** the module, the aspect, the rule, the macros' calls.
- [x] **Step 4: Run** `tools/bin/bazel test --test_tag_filters=check_analysis
  //...` → every unit passes on the tree, as today's `just check local
  analysis` (none); step 2's command → pass. Write the count of units, the
  cold time, and the warm time after one changed line of
  `engine/src/core/error.cpp` (core's units alone rerun: read from the build
  events).
- [x] **Step 5: Break on purpose**: a raw `new` in
  `engine/src/core/error.cpp` → its tidy test fails naming
  `cppcoreguidelines-owning-memory`, at that file's path; pointer arithmetic
  in a header of `engine/src/gram/` → a gram unit's tidy test fails naming
  the header at `engine/src/gram/...` (not a `_virtual_includes` path); the
  same pointer arithmetic in a header of `engine/src/raw/` → passes (the
  relaxation found through the mapping); the mapping's `-Iengine/src` taken
  out → that raw case fails (so the mapping is what holds it); `raw_new.cpp`
  fixed → its standing case fails. Put each back. Set beside `just check
  local analysis` with the first two faults planted: the same findings.
- [x] **Step 6: Commit**: `test: clang-tidy a translation unit under Bazel
  (#106)`.

### Task 5: include-what-you-use, the headers and the layering

**Files:**

- Modify: `engine/bazel/tidy.bzl` (`sq_iwyu_test`), the BUILD files of task
  4 (each unit's include test), `engine/bazel/group.bzl` (each header
  included twice in a unit of its own, compiled by change; the group's
  manifest), `engine/BUILD.bazel` (`:groups`, `:layering_test`),
  `validation/_layering.py` (`--manifest`), `tests/validation/test__layering.py`
  only for new cases, `tests/validation/BUILD.bazel` (the deselection of
  `test_the_real_engine_has_no_problems`: lifted if it can read Bazel's
  manifest, else its reason corrected), `engine/bazel/skipped_on_linux.txt`

**Interfaces:**

- Produces: `sq_iwyu_test(name, target, src)`: the same aspect, mapping and
  execution root as `sq_tidy_test`, running the locked include-what-you-use
  with today's arguments (`--error`, `--no_fwd_decls`, `engine/iwyu.imp` and
  the shipped `python3.8.imp`, `--check_also` for the headers of
  `engine/src`, mapped), macOS alone (`target_compatible_with`), tagged
  `check` and `check_includes`; one for each unit that has a tidy test.
- Produces: for each header of a group, a unit including it twice (today's
  `sq_headers_alone_sources`), built by `bazel test`'s build (a
  `build_test` beside the group), so a header without its guard fails the
  by-change run; the bindings' headers too.
- Produces: `//engine:layering_test`: `_layering.py --manifest <file>`
  on a manifest of each `sq_group`'s name, folder and group dependencies,
  written by the macro and gathered in `//engine:groups`; it holds the
  stale-dependency rule and the `..` rule; a group folder under
  `engine/src` that no manifest names fails it.

- [x] **Step 1: Write the failing tests**: an include test of one unit, and
  the cover test's case that every unit with a tidy test has an include test
  on macOS; `test__layering.py`'s cases for `--manifest` (a stale dependency
  refused from a Bazel manifest; a group folder with no entry refused); an
  analysis case that each header of core has its twice-including unit.
- [x] **Step 2: Run** `tools/bin/bazel test
  --test_tag_filters=check_includes //engine/... //:checks_cover_test
  //tests/validation:test__layering //engine:layering_test` → fail.
- [x] **Step 3: Write** them, and each include test's line in
  `skipped_on_linux.txt`'s `[change]` and `[dev]` sections with its reason
  ("include-what-you-use runs on macOS alone, as today's `systems=macos`").
- [x] **Step 4: Run** step 2's command → pass on the tree, as today's `just
  check local includes headers analysis` (the layering is analysis's second
  step); write the units' count and the cold time.
- [x] **Step 5: Break on purpose**: an include of `<vector>` added to
  `engine/src/core/error.cpp` and not used → its include test fails naming
  it; `#pragma once` taken out of `engine/src/core/expects.hpp` →
  `tools/bin/bazel test //...` fails in its twice-including unit (and
  `parse_headers` alone is seen to pass it: the reason for the unit); an
  include it needs taken out of a header → its parse fails; an include of
  `gram/` added to a source of `raw` → the build fails on `layering_check`;
  `//engine/src/crash` added to `gram`'s dependencies, which no source of
  gram includes → `//engine:layering_test` fails naming the stale
  dependency. Put each back.
- [x] **Step 6: Commit**: `test: include-what-you-use a unit, and the
  headers' guards (#106)`; and `test: the layering's stale dependencies from
  Bazel's groups (#106)`.

### The checkpoint: 6a on Linux, the old commands, the pages

- [x] **[GitHub]**: dispatch both places by change on the branch's last
  commit → green: format, lint, spelling, docstrings, typing, devdata, the
  workflows, the libraries, clang-tidy and the layering run on Linux;
  include-what-you-use skipped as listed; the skip check passes. A check
  failing on Linux alone is read before anything is changed (a real fault
  is a finding for "Waiting on Tomas"; a skip needed goes into the list with
  its reason, never silently). Write the run ids, each place's time and the
  entry's size.
- [x] **The old commands still judge**: `just check local all`, `just test
  local python`, `just test local engine`, and `tools/bin/bazel test
  --test_tag_filters=-full //...` → pass. Name each in the report.
- [x] **The index plan**: "Part 6a, as built" (each task, its commits, what it
      settled, each departure from this plan with its reason), the counts and
      times measured under "Measured", the rulings taken (buildifier, a pinned
      release binary under Apache-2.0; the grain's measure) under "Waiting on
      Tomas". Commit: `docs: part 6a of the move to Bazel, checkpoint (#106)`.

Then 6b, on the same branch, in the same session.

If a check cannot pass on the tree, or a planted fault passes, and no declared
input, setting or listed skip explains it, part 6's pass mark is missed:
stop, and write what was found under "Waiting on Tomas" in the index plan.
