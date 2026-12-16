---
type: task
tags: [bazel, linux, github-actions, ci, toolchain, manylinux, caching, wheel]
summary: "Implementation plan for part 4 of the move to Bazel: building and testing on Linux x64 and arm64 via a new bazel.yml workflow, with OpenBLAS, DuckDB's step, the module, tests and manylinux wheel, plus caching and pass-mark decisions flagged for Tomas."
related: [docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/specs/archived/github-actions.md, docs/architecture/stores.md, docs/questions/archived/tool-pinning.md, docs/architecture/libraries.md, docs/architecture/setup.md, docs/architecture/testing.md, validation/_github_caches.py, validation/_manylinux.py, validation/_bazel_runs.py]
mdindex: [type=0ebb42, tags=4e3bd1, summary=4e973c, related=fe48b0, qmd=10b793]
qmd: {metadata: {type: task, tags: [bazel, linux, github-actions, ci, toolchain, manylinux, caching, wheel], archived: true}}
---
# The move to Bazel, part 4: Linux x64 and arm64 on GitHub

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** on GitHub's `ubuntu-24.04` and `ubuntu-24.04-arm` runners, Bazel
builds OpenBLAS, DuckDB's step, the module and the manylinux wheel with the
locked Clang, and runs the by-change tier (the groups' tests in `dev`, the SQL
tests, the Python tests) and the wheel's checks; both places green, and a
second run with nothing changed runs no test but the `external` ones.

**Architecture:** first, on this Mac, what parts 2 and 3 left for this part:
one home for each thing written twice, a toolchain whose every failure says
how to fix it, copies run from a folder with no link above it. Then one
workflow of its own, `bazel.yml`, beside the old ones, started by hand on the
branch: it fetches the locked tools, restores Bazel's disk cache, the
repository cache's downloads and DuckDB's ccache, runs Bazel, tries the wheel
in the manylinux image outside Bazel, and saves what changed. Each Linux
branch of a `select` that part 2 and part 3 left failing with "Linux is part
4" gets its Linux value, one layer a task: the toolchain, OpenBLAS and the
step, the module, the Python tests, the wheel.

**Tech stack:** Bazel 9.3.3 (`linux-x86_64`, `linux-arm64` release binaries,
`tools/checksums.txt`), rules_cc, rules_python 2.5.2 (its 3.12 for Linux, the
hub `@sqlearn_pypi` read from `uv.lock`), the lock's LLVM 23.1.6, libstdc++
16.2.0 and glibc 2.28 (ADR 0085), OpenBLAS 0.3.34 from its submodule, CMake,
Ninja and ccache from the lock, GitHub Actions (`actions/cache` at its pinned
commit, `gh`), Docker and the manylinux_2_28 images of `tools/images.txt`.

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §5, §6.2, §6.5,
§6.6, §6.7, §6.11 and §8's row 4;
[the inventory](../../specs/archived/bazel-inventory.md), §1.4, §1.5 (5 and 6),
§1.6, §1.7, §5 and §8.8; [the index plan](2026-12-03-bazel.md), "What each later
part must settle", part 4 and every item parts 2 and 3 handed to it, and "Found
by part 1's review", finding 2. ADR 0083: Linux is developed and proven on
GitHub alone. The facts of GitHub Actions this plan leans on are those of
`docs/specs/archived/github-actions.md` ("Established"): a run by hand needs its
workflow file on the default branch.

This plan has nine tasks: three on this Mac alone, then six that each end in
runs on GitHub.

## Global constraints

- Work on the branch `bazel-part-4` of this checkout, cut from `main` once
  part 3's merge is on it (part 2's is; the main session merges part 3 first;
  if it has not, cut from `bazel-part-3`'s tip and say so in the task's
  report). The CMake build, its presets, `pyproject.toml` and the old
  workflows' behaviour are not changed; `validation/` and `tests/` change only
  where a task names the file.
- A test file is not edited to make it pass on Linux. A failure is fixed in
  the macro, the main, a declared input, a toolchain or the environment, or
  listed (an allowed skip, a deselection) with its reason; where a test file
  must change, the task names it and says why.
- No new Python package, no new locked tool, and no action that the old
  workflows do not already use, each at the commit they pin
  (`actions/checkout`, `actions/upload-artifact`, `actions/cache/restore`,
  `actions/cache/save`, `astral-sh/setup-uv`, `extractions/setup-just`). If
  one turns out to be needed (patchelf, an action), stop and bring it to
  Tomas (ADR 0001, 0084, 0086). No bot or scheduled trigger moves a pin
  (ADR 0086): `bazel.yml` has `workflow_dispatch` alone.
- A test that runs on Linux alone cannot fail on this Mac (it is
  incompatible here). It is seen failing first in the first Linux run where
  its subject is still missing, or, where the task writes the subject before
  the first run, by its break on purpose on GitHub; the task says which.
- macOS stays green: at every commit that touches a Bazel file,
  `tools/bin/bazel test --test_tag_filters=-full //engine/... //tests/...` on
  this Mac passes, as many as before plus the new ones; the old commands stay
  the judge (`just test local python`, `just test local engine`).
- Linux is built and tested on GitHub alone (ADR 0083): nothing here runs a
  Linux container or a Linux virtual machine. A step that needs a run says so
  with **[GitHub]**.
- Pushes of `bazel-part-4`, the one commit of `bazel.yml`'s name on `main`
  (task 4, step 6) and runs of `bazel.yml` and `wheels.yml` on that branch
  start only after Tomas's word, asked once by the main session before
  task 4's first push ("What this part asks"). Nothing else is pushed to
  `main`; no tag, no release, no `verify.yml`, no `run.yml`, no benchmark. A
  scratch commit pushed for a break on purpose has a commitlint subject
  (`test: break ... on purpose (#106)`) and is undone by `git revert`.
- Every new `select` on the system names macOS arm64, Linux x86-64 and Linux
  aarch64, and fails elsewhere with a `Fix:` line that says Windows waits for
  #89 (`no_match_error`), from the one home task 1 makes.
- Nothing downloads after the fetch a task names: builds run with
  `--lockfile_mode=error`, the tests with the network off.
- Every new store has its row on `docs/architecture/stores.md` in the commit
  that makes it (ADR 0082); every new GitHub cache key its row there and its
  rule in `validation/_github_caches.py`.
- At a commit: the hook, the tests of what the commit touches, `just fmt local
  all` before it. No `just verify local` (the main session asks Tomas once, at
  the end).
- Commit messages `type: ... (#106)`, the subject and each body line at most
  72 characters, no attribution line. British English in prose, American
  spelling in identifiers.

## Settled before this plan

Each is the agent's call, his to overrule, with what it rests on and what it
costs if it is wrong. The first three are the ones he should read first.

- **The pass mark is changed, not read: a second run with nothing changed
  runs no test but the six `external` ones.** Spec §8's row 4 and the index
  plan's row say "runs no test"; this plan meets a weaker mark, and says so.
  Six targets
  of the by-change tier are tagged `external` and run every time by design,
  since what they read is git's state of the checkout, or no narrower than
  the repository: `//tests/engine:test_raw_layer`,
  `//tests/checks:test_tools_by_path`, `//tests/docs:test_links`, and
  `//tests/githooks:test_commit_msg`, `:test_pre_commit`,
  `:test_pre_merge_commit` (twelve with the 3.13 and 3.14 twins of the full
  tier, which part 4 does not run). Narrowing them to copy mode means reading
  declared filegroups in place of `git ls-files`, `git grep` and git's index,
  an edit of their six test files (`tests/engine/test_raw_layer.py`,
  `tests/checks/test_tools_by_path.py`, `tests/docs/test_links.py`,
  `tests/githooks/test_commit_msg.py`, `test_pre_commit.py`,
  `test_pre_merge_commit.py`) that this plan's rule forbids ("Global
  constraints") and that belongs with the rewrite of their subjects at part 7.
  So the mark this plan meets reads: on each place, the
  second run's tests are those six and no other, every other target "(cached)",
  and no action but theirs executed (`validation/_bazel_runs.py ran`, task 4).
  Rests on: part 3's measure on this Mac (the second run reran exactly the 12
  `external` targets of every tier). Costs: the six on every run, about a
  minute on a runner (measured in task 9). The alternative, the mark as
  written: the six files rewritten to read declared filegroups and the
  `external` tag dropped, a task of its own before task 9 (this plan does not
  hold it). Until he rules, task 9 meets the weaker mark and the index plan's
  row says "met, as changed" with this bullet linked, never "met". **Flagged
  for Tomas.**
- **Bazel's Linux wheel is tagged `manylinux_2_28_<arch>` by `sq_wheel`
  itself, and auditwheel does not repair it.** Today `_manylinux.py` runs
  `auditwheel repair` in the image because it needs patchelf, which the lock
  has not; the module links glibc's libraries alone (libstdc++ and libgcc are
  inside it, ADR 0085), so the repair grafts nothing and only retags. Under
  Bazel: `wheel_test` on Linux adds `_manylinux.elf_findings` and
  `tag_findings` (the locked `llvm-readelf`, offline) to `_wheel.py`'s checks;
  outside Bazel, a step of the workflow tries the wheel in the pinned image on
  CPython 3.12, 3.13 and 3.14 and runs `auditwheel show` there, which needs no
  patchelf, through a new `_manylinux.py --tried <wheel>` mode (no repair, the
  wheel untouched). An unrepaired wheel is valid manylinux only if
  it links nothing outside the policy's libraries and no symbol version above
  2.28, so two reads must agree and either fails closed: `elf_findings` (ours,
  stricter than the policy: glibc's libraries alone, no symbol above 2.28, no
  `RPATH`/`RUNPATH`, no OpenBLAS export, and "no library to read" is a
  finding) and `auditwheel show` in the image, whose exit must be 0 and whose
  output must name exactly `manylinux_2_28_<arch>` as the wheel's platform
  and list no external library to graft; an output `--tried` cannot parse, a
  missing line, another tag or a non-zero exit is a failure, never a pass.
  Rests on: spec §6.6 (the wheel built with today's tags) and
  `_manylinux.py`'s own reads. Costs: what only auditwheel's repair would
  find is caught by `auditwheel show` and the trial, not by the repair; if he
  wants the repair kept, patchelf joins the lock (his call, ADR 0084) and the
  repair becomes an action. **Flagged for Tomas.**
- **Each run ends with `clean.yml`, and the clean keeps the newest Bazel
  entry of each place on each ref.** Bazel's entry is one key a run
  (`bazel-<place>-<run>-<attempt>`, restored by the prefix `bazel-<place>-`),
  a few GB; the organisation's budget at $0 makes the cache read-only past
  10 GB (`docs/architecture/stores.md`), so entries left behind would stop
  every later save and the second run would be cold. Only `clean.yml` may
  delete a cache; `bazel.yml` calls it last, as `verify.yml` does, and
  `validation/_github_caches.plan` learns the key: on any ref, the newest
  `bazel-<place>-` of each place stays, the rest go, and any unread for 7
  days goes. Its other rules stand:
  every other cache of a ref other than `main` goes. This departs from the
  rule Tomas approved for the old caches (spec `actions-and-caches`, §6.5;
  `docs/architecture/stores.md`: "a branch saves nothing"): a branch now
  saves Bazel's entry, since part 4 is proven on a branch. Costs: each run
  deletes every non-`main` cache but Bazel's newest, which today is none; and
  a clean started from `main` meanwhile (its `_github_caches.py` has no Bazel
  rule) deletes the branch's entries, so the next run is cold: no
  `verify.yml` or `clean.yml` on `main` while part 4 runs. **Flagged for
  Tomas, in the ask before task 4.**
- **The 10 GB budget, counted.** `main`'s caches held 1.6 GB in 13 entries
  on 2026-12-04 (`gh api repos/glaucis/sqlearn/actions/cache/usage`). A run
  saves its new entry before its clean deletes the old one, and both places
  run at once, so the peak is `main`'s 1.6 GB plus four Bazel entries; under
  10 GB that is about 2 GB an entry as GitHub counts it (compressed), and the
  clean's own bound (`LIMIT_GB`, 8 GB left after it) then holds too. So: an
  entry past 2 GB is brought to Tomas before the next save, the run's summary
  prints the save's size and the repository's usage before the save, and a
  step after the save lists the key (`gh cache list --key <key>`, the job
  given `actions: read`) and fails when GitHub dropped it, so a read-only
  cache is seen, never a silently cold next run. The disk cache's own bound
  (`.bazelrc`, 10 GiB) is not the runner's: `prune` is.
- **Part 1's finding 2 is done: part 3's task 1 did it** (`bc4e6ce`). The
  tools' identity names every package installed under `tools/.pixi`
  (`conda-meta/*.json`) and fails with `Fix: bash tools/fetch.sh` when they
  are not the lock's (`engine/bazel/toolchain/installed.bzl`, its four unit
  tests, the watch on `conda-meta`). It is untried on Linux: task 4's first
  run is its first there, and its `installed_tests` run in that run's
  patterns.
- **conda's Clang keeps its settings file on Linux, and a test reads what it
  adds.** The file is what gives the locked Clang the lock's glibc 2.28
  sysroot and its linker, as the CMake build has it today (ADR 0085;
  `docs/questions/archived/tool-pinning.md`: off only with
  `--no-default-config --sysroot=/` and more). `--no-default-config` would make
  Bazel's build the first to differ from today's wheel. So
  `//engine/bazel/toolchain/probe:conda_config_test` (Linux alone) runs the
  wrapped `clang++ -###` on a compile and a link, with and without
  `--no-default-config`, and fails on any argument the file adds outside a
  short named list (`--sysroot=<the lock's sysroot>`, the linker's path, the
  sysroot's folders as `-internal-*isystem`), and on any `-O`, `-f`, `-D`,
  `-W`, `-m` or `-std` the file adds. Rests on: spec §6.2 (no flag from
  anywhere but `flags.bzl`), which a settings file would breach unseen.
  Costs: a rebuilt conda package that adds a flag fails the test, as it
  should.
- **The Linux binaries' checksums**: part 1 pinned Bazel's published SHA-256
  for `bazel-9.3.3-linux-x86_64` and `-linux-arm64` without fetching them.
  Before the first push, task 4 compares the two lines of
  `tools/checksums.txt` with the digests GitHub's API gives for those assets
  (`gh release view 9.3.3 -R bazelbuild/bazel --json assets`), which
  downloads nothing; the runner's `bash tools/fetch.sh` then checks them at
  the first fetch. A mismatch stops the task: a pin is never taken from a
  runner's download.
- **`nm` and `git` are declared tools.** `engine/bazel/tests/cpptrace_test.sh`,
  `engine/module/module_shape_test.sh` and
  `engine/bazel/toolchain/probe/long_link/debug_map_test.sh` take the locked
  `llvm-nm` (`@sq_locked_llvm//:nm`, with the tools' identity), which reads
  Mach-O and ELF alike; `engine/bazel/tests/pins_test.sh` takes git as
  `@sq_test_tools//:git`, found on the client's `PATH` as just and uv are, its
  `git --version` among the tests' tools' versions. Costs: a runner image's
  new git reruns the Python tests and `pins_test` once.
- **A `trap` in the toolchain's wrapper**: the wrapper becomes a file of its
  own, `engine/bazel/toolchain/wrapper.sh`, which `repos.bzl` reads and fills
  (`@TOOL@`) in place of a string in Starlark, so a test can run it; on
  `EXIT HUP INT TERM` it removes its params copies; it still `exec`s the tool
  when it made none.
- **`Fix:` lines on the toolchain's failures**: every `fail(` of
  `engine/bazel/toolchain/*.bzl` ends with a `Fix:` line naming what to do on
  the system it failed on (the locked LLVM's say `bash tools/fetch.sh`, not
  Xcode's), held by `toolchain_failures_test`, which reads the files.
- **The hub's Linux platforms**: `pip.parse` reads `uv.lock` for the host
  platform, so on a runner the hub is Linux's, with no change to
  `MODULE.bazel`. `sq_on_macos` becomes `sq_on_our_platforms` (macOS arm64,
  Linux x86-64 and aarch64). If `--lockfile_mode=error` refuses on Linux
  (an extension's facts kept per platform), the workflow's `lock` input runs
  `tools/bin/bazel mod deps --lockfile_mode=update` there and uploads the
  lock; the agent commits it after reading the diff, which must add Linux's
  facts and change nothing of macOS's.
- **`sq_wheel`'s Linux tags, its licence map and `test_build.py`'s Linux
  rows**: the tag above; `licence_facts.py` places the lock's sysroot and
  runtime under `tools/.pixi` and puts the module's map in the facts folder
  on Linux, where `_licences._static_problems` reads it;
  `test_the_module_needs_no_libstdcxx` and
  `test_the_module_keeps_its_library_to_itself` become
  `//engine/module:module_linux_test` (the locked `llvm-readelf -d` and
  `llvm-nm -D --defined-only`).
- **The parked licence minors are fixed on macOS first** (task 3): an
  absolute argument of a compile not consumed by a flag of
  `FOLDER_FLAGS`/`FILE_FLAGS` and not under `SYSTEM` is refused (the glued
  and long forms `-cxx-isystem`, `--include-directory`, `-Xclang -include`,
  `-iframeworkwithsysroot`, `-isystem-after` then fail closed); the step's
  include folder `.`, and a local repository's folder with no declared file,
  are refused; `SYSTEM`'s and `SYSTEM_LINK`'s Xcode entry becomes the pattern
  `/Applications/Xcode[^/]*\.app/` in `licence_facts.py` and
  `validation/_licences.py`; the aspect test's compile options gain
  `-isysroot`.
- **The cure for upward-search leaks: every copy runs from a copy of itself
  in a folder whose ancestors hold none of the checkout's files.** The main
  copies the copy (read-only where `writable` is not given, as now) into
  `TEST_TMPDIR`, if a test that walks every ancestor of the run's root finds
  no `justfile`, `.git`, `.python-version`, `pyproject.toml` or `uv.lock`
  above it; where `TEST_TMPDIR` lies under Bazel's execution root and fails
  that test, the copy goes into `tempfile.mkdtemp()` (the sandbox's own
  `/tmp`, private on Linux). Then the placeholder `justfile` goes;
  `GIT_CEILING_DIRECTORIES` and `UV_PYTHON` stay, cheap. Costs: one copy a
  run (measured in task 9; part 3's copies are small).
- **`bazel.yml`'s name goes on `main` first.** GitHub starts a run by hand
  only of a workflow file the default branch has
  (`docs/specs/archived/github-actions.md`, "Established"), so
  `gh workflow run bazel.yml --ref bazel-part-4` fails while `main` has no
  `bazel.yml`. One commit on `main`, `ci: bazel.yml's name, started by hand
  on a branch (#106)`, adds a stub of that name: `workflow_dispatch` with the
  same inputs, `permissions: contents: read`, one job that prints
  `Fix: start it with --ref bazel-part-4` and fails. A run with
  `--ref bazel-part-4` runs the branch's file, never the stub; at part 4's
  merge the branch's file replaces it (an add/add conflict, resolved for the
  branch's). Pushing `main`
  starts `checks.yml` and `site.yml`, which rebuilds and deploys the site from
  `main` unchanged. The alternative, if he will not have `main` pushed: a
  `push` trigger on `bazel-part-4` alone, every push then starting both
  places with the patterns of a committed file, and a run repeated with
  `gh run rerun`. **Flagged for Tomas, in the ask.**
- **How runs are started and watched.** The main session asks Tomas once,
  before task 4's first push: "the stub `bazel.yml` on `main` and its push
  (`checks.yml` and a redeploy of the unchanged site); about 30 to 45
  dispatches of `bazel.yml` on `bazel-part-4`, each of both places, so 60 to
  90 runs, each ending in `clean.yml`; two runs of `wheels.yml` (one a
  place, task 8); about 15 pushes of the branch, each starting `checks.yml`
  on macOS; 25 to 45 runner-hours, free on a public repository; the clean
  rule and the cache budget below". Then:
  `git push origin bazel-part-4`;
  `gh workflow run bazel.yml --ref bazel-part-4 -f place=linux-x64
  -f patterns='<patterns>'` (and `linux-arm64`); the run's id from
  `gh run list --workflow bazel.yml --branch bazel-part-4 --limit 4 --json
  databaseId,status,headSha,displayTitle` (never from `gh workflow run`'s
  answer: the 404 of the HANDOFF's trap); `gh run watch <id> --exit-status
  --interval 60` in the background; `gh run view <id> --log-failed`; `gh run
  download <id> -n bazel-<place>-<run>` for the build events and the test
  logs. Both places are started together. A run that fails is read before
  another starts. Cold, a run takes 60 to 90 minutes (DuckDB's step about 30
  to 45 on the runner's four cores, OpenBLAS about 15); warm, 10 to 20.
- **How DuckDB's step is cached on the runner**: whole, by Bazel's disk
  cache, an action like any other; under it the step's ccache store
  (`~/.cache/sqlearn/duckdb-ccache`, its 2 GiB) is saved in the same entry,
  so a rerun of the step after a change of its project or its flags is
  minutes, not 40. OpenBLAS's step has no ccache: its outputs are cached
  whole, and a moved pin or tool rebuilds it, about 15 minutes. The entry
  holds three paths: the disk cache, the repository cache's downloads
  (`content_addressable/`, never the unpacked `contents/`) and DuckDB's
  ccache store. **It is saved however the run ended**, since Bazel's disk
  cache holds no failed action's outputs, so a failed run cannot spoil it
  and the next starts where it stopped; **pruned only after a run that
  passed**, of every disk-cache file the run did not touch (Bazel refreshes
  an entry's time when it reads it, its own clean-up's rule; checked in task
  4); and **not saved when the run added nothing**.
- **The step's action key loses the machine's cores**: `step.sh` counts them
  itself (`getconf _NPROCESSORS_ONLN`) in place of `--cores`, so two machines
  of other sizes share the step's entry. The expanded ccache path stays on
  its command line: it is `/home/runner/...` on every runner, and no cache is
  shared between two users.
- **uv's version is pinned in `bazel.yml`**: `@sq_test_tools`' identity holds
  `uv --version`, and `setup-uv` takes the newest release unless told, so a
  new uv between two runs would rerun every Python test. `prepare` gains an
  input `uv-version`, empty by default (the old workflows unchanged);
  `bazel.yml` gives the version of task 4's first run. HANDOFF's open
  question on tightening uv stays his.
- **The sandbox must be Linux's own, seen to be on**: `.bazelrc` gives
  `build:linux --spawn_strategy=linux-sandbox,local` (the step's `no-sandbox`
  needs `local`) and `//engine/bazel/tests:sandbox_test` (Linux alone) fails
  unless the test ran in a network namespace of its own (`/proc/net/dev`,
  which follows the reader's namespace where a bind-mounted `/sys` may not,
  names `lo` alone), so a silent fall back to `local` fails a run. If the
  first run shows the sandbox refused by Ubuntu 24.04's AppArmor rule on
  unprivileged user namespaces, `bazel.yml` gains one step, `sudo sysctl -w
  kernel.apparmor_restrict_unprivileged_userns=0`, on that throwaway runner
  alone, and the main session tells Tomas (a security setting of the runner, not
  of any machine of his).
- **Today's Linux, measured once on the runner**: `bazel.yml`'s job `today`
  (input `today`) runs today's commands on the same runner (`uv sync
  --locked`, which builds the module with CMake, its ccache layers restored
  from `main` by the old `cache-restore`; then the ported test files under
  `uv run pytest`, as `just test local python` runs them) and uploads the
  JUnit files and `build/cpython-312/{build.ninja,compile_commands.json,
  _duckdb.map}`. They are the Linux link line, the step's compile lines and
  today's counts that tasks 5 to 8 compare with. No parity run of CTest on
  Linux: the CMake files are the same on both systems, and task 5 lists each
  `add_test` under `if(APPLE)` or a Linux condition instead.
- **Python 3.13 and 3.14 on Linux are the full tier's, part 5's.** Part 4
  runs the by-change tier and the wheel's checks; the twins are not built on
  Linux.
- **The old workflows are not changed** but `prepare`'s optional input. The
  workflows move to Bazel at part 7; `bazel.yml` is the trial beside them,
  and `tests/checks/test_actions.py` (fate R) is rewritten then.

## What this part asks of the machine and the network

- **This Mac**: tasks 1 to 3, and each later task's macOS checks; several
  warm runs of `//engine/... //tests/...`, a few minutes each. No cold build
  of DuckDB.
- **GitHub**: one push of `main` (the stub `bazel.yml`, which also starts
  `checks.yml` and `site.yml`); about 30 to 45 dispatches of `bazel.yml`,
  each of both places (60 to 90 runs), each ending in `clean.yml`; one
  `today` job a place (task 4); one `wheels.yml` run a place (task 8); about
  15 pushes of the branch, each starting `checks.yml`. 25 to 45 runner-hours
  in all (four cold runs of 60 to 90 minutes a place, the rest 10 to 30),
  free: the repository is public. On Tomas's word, asked once before task
  4's first push.
- **The network, from the runners alone**: the locked tools and Bazel
  (`bash tools/fetch.sh`), rules_python's 3.12 for Linux and the lock's
  wheels for Linux (pinned by `uv.lock`), the manylinux images (by digest),
  the lock's wheels for the image's trial. From this Mac: one read of GitHub's
  API for Bazel's release digests, no download.
- **GitHub's cache**: one entry a place on the branch, at most 2 GB each
  ("The 10 GB budget, counted"), measured in task 4 and task 9; past 2 GB an
  entry is brought to Tomas before the next save.
- No benchmark. `just verify local` runs only at the end, by the main session,
  on Tomas's word.

## Review focus

1. **A Linux run passes having run less than it says**: the sandbox fallen
   back to `local`, a pattern that matches nothing, a target skipped as
   incompatible where it should build. `sandbox_test` (task 4); the build
   events read by `validation/_bazel_runs.py tested`, which lists each test
   and how it ended, set beside the macOS list in task 9; `bazel.yml` fails
   when a pattern names no test.
2. **The second run is cold for a reason outside the tree**: a newer uv, git
   or image between two runs, a key of the step's that holds the machine, a
   save that GitHub dropped past 10 GB. Task 4's two-run probe on a small set,
   with `_bazel_runs.py ran` naming every test that ran, the save's size
   and the repository's usage in the summary, and the step that fails when
   GitHub dropped the save; task 9's two runs.
3. **The Linux module is not today's**: libstdc++ needed from the system, its
   symbols or OpenBLAS's exported, another link. Task 6's
   `module_linux_test` and `module_link_test`'s Linux list, set beside the
   `today` job's `build.ninja`.
4. **The Linux wheel ships without a check today's has**: no repair, so
   auditwheel's own audit must still run. Task 8's `wheel_test` on Linux
   (the ELF and tag findings), the image's trial and `auditwheel show`, and
   its members beside today's wheel from `wheels.yml`.
5. **A skip on Linux passes unlisted, or a macOS-only skip stays listed on
   macOS**: `skips_on` (task 7), and the counts against the `today` JUnit,
   test id by test id.

## The files

| Path | What it is |
|---|---|
| `engine/bazel/platforms/BUILD.bazel`, `engine/bazel/platforms.bzl` | the one home of the platforms' settings, the "with the step" select, the shared allowances and defines |
| `engine/bazel/toolchain/wrapper.sh` | the toolchains' wrapper, a file, with its `trap` |
| `engine/bazel/toolchain/tests/` | the wrapper's test, the failures' test |
| `engine/bazel/toolchain/probe/conda_config_test.sh` | what conda's settings file adds, Linux alone |
| `engine/bazel/tests/sandbox_test.sh` | the sandbox is Linux's own, Linux alone |
| `engine/bazel/blas/step.bzl`, `step.sh`, `BUILD.bazel` | OpenBLAS's step and the BLAS target on Linux |
| `engine/bazel/duckdb/step.bzl`, `step.sh`, `BUILD.bazel`, `step_records.py` | DuckDB's step on Linux |
| `engine/bazel/module.bzl`, `engine/module/BUILD.bazel`, `module_linux_test.sh` | the module's Linux link and its tests |
| `engine/bazel/pytest.bzl`, `engine/bazel/pytest_main.py` | `skips_on`; the copy run from a folder with no link above it |
| `engine/bazel/wheel.bzl`, `engine/wheel/` | the manylinux tag, the Linux checks |
| `engine/bazel/licence_facts.py`, `engine/bazel/licences.bzl`, `validation/_licences.py` | the minors; the Linux places and the map |
| `validation/_bazel_runs.py`, `tests/validation/test__bazel_runs.py` | what a run tested and ran, the store's pruning, whether it changed, the ported files |
| `validation/_github_caches.py`, `validation/_manylinux.py` | Bazel's key; `--tried` |
| `.github/workflows/bazel.yml`, `.github/actions/prepare/action.yml` | the workflow; uv's version |
| `just/run.just`, `just/runner.just` | `just runner bazel <what>` |
| `.bazelrc` | `--config=ci`; Linux's sandbox |

---

### Task 1: One home each for what part 2 wrote twice, and the platforms

Part 2's whole-branch review left this for part 4's first task. macOS alone;
nothing changes in what is built.

**Files:**

- Create: `engine/bazel/platforms/BUILD.bazel`, `engine/bazel/platforms.bzl`,
  `engine/bazel/tests/one_home_test.py`
- Modify: `engine/bazel/duckdb/BUILD.bazel`,
  `engine/bazel/toolchain/probe/BUILD.bazel`, `engine/bazel/module.bzl`,
  `engine/extension/BUILD.bazel`, `engine/module/BUILD.bazel`,
  `engine/sqllogic/BUILD.bazel`, `engine/bazel/group.bzl`,
  `engine/src/bindings/BUILD.bazel`, `engine/bazel/python/package.bzl`,
  `engine/bazel/blas/BUILD.bazel` (its Accelerate and its message), every
  BUILD file that loads `sq_on_macos` (`git grep -l sq_on_macos`), the four
  rules that find the C++ toolchain by hand (`git grep -n find_cc_toolchain
  engine/bazel`: `duckdb/step.bzl`, `identity.bzl`, `licences.bzl`,
  `module.bzl`), `engine/BUILD.bazel` (`:bazel_files`),
  `engine/bazel/tests/BUILD.bazel`

**Interfaces:**

- Produces, in `//engine/bazel/platforms`: `config_setting`s `macos_arm64`,
  `linux_x86_64`, `linux_aarch64` (on `@platforms//os` and `@platforms//cpu`,
  the names `flags.bzl`'s keys use), and `apple_on_macos`, `llvm_on_macos`
  (moved here from `engine/bazel/duckdb/BUILD.bazel` and
  `engine/bazel/toolchain/probe/BUILD.bazel`; every reader points here).
- Produces, in `engine/bazel/platforms.bzl`:
  - `SQ_PLATFORMS`, the platforms Bazel builds on: in this task
    `["//engine/bazel/platforms:macos_arm64"]`; tasks 5 and 6 add Linux's two.
  - `sq_on_our_platforms(labels)`: `labels` on each of `SQ_PLATFORMS`, a
    `Fix:` line elsewhere; it replaces `sq_on_macos`, which goes.
  - `sq_with_the_step(what)`: the one "with the step" select of the module,
    the extension and the step (`[]` where Apple's clang builds,
    `@platforms//:incompatible` under `llvm_on_macos`), its message naming
    `what` once, from one text.
  - `SQ_ACCELERATE_LINK`, `SQ_FORCE_LOAD_ALLOWED` (the allowances
    `engine/module/BUILD.bazel` and `engine/sqllogic/BUILD.bazel` repeat) and
    `SQ_CPPTRACE_DEFINES` (`["CPPTRACE_STATIC_DEFINE"]`, which
    `engine/bazel/group.bzl` and `engine/src/bindings/BUILD.bazel` repeat).
  - `sq_cc_toolchain(ctx)`: the C++ toolchain, its feature configuration and
    the paths of its C and C++ compilers, as the four rules find them today;
    each calls it.

- [ ] **Step 1: Write the failing test**: `//engine/bazel/tests:one_home_test`,
  a `py_test` whose data are every `BUILD.bazel` and `.bzl` under `engine/`
  (a filegroup, `//engine:bazel_files`, new, visible to that package):
  `config_setting(` with `name = "llvm_on_macos"` and with `name =
  "apple_on_macos"` appear once, in `engine/bazel/platforms/BUILD.bazel`;
  `"CPPTRACE_STATIC_DEFINE"` and `"Accelerate"` as string literals once each,
  in `platforms.bzl` (comments not counted: the test reads string literals
  with Python's `tokenize`, comments skipped); `find_cc_toolchain(` once, in
  `platforms.bzl`; `sq_on_macos` nowhere; the text `Linux is part 4` in
  `platforms.bzl` alone, in one constant every Linux `no_match_error` reads
  until tasks 5 and 6 remove it.
- [ ] **Step 2: Run** `tools/bin/bazel test //engine/bazel/tests:one_home_test`
  → fails, naming each duplicate.
- [ ] **Step 3: Write the package and `platforms.bzl`, and point every reader
  at them.**
- [ ] **Step 4: Run** `tools/bin/bazel test //engine/bazel/tests:one_home_test`
  → passes; then `tools/bin/bazel test --test_tag_filters=-full //engine/...
  //tests/...`, with `--config=llvm` and with `--config=release` → as many
  pass as before this task. `tools/bin/bazel aquery
  'mnemonic("SqDuckdbStep", //engine/...)' --output=summary` → one action, as
  before.
- [ ] **Step 5: Break on purpose**: a second `config_setting(name =
  "llvm_on_macos", ...)` put back in `engine/bazel/duckdb/BUILD.bazel` →
  `one_home_test` fails naming it; `sq_with_the_step`'s Apple key taken out →
  `bazel build //engine/module:_duckdb` fails with its one message. Put both
  back.
- [ ] **Step 6: Commit**: `refactor: one home for the platforms and what part 2
  wrote twice (#106)`.

### Task 2: The toolchain and the step, ready for another system

macOS alone, but for `conda_config_test`, written here and seen failing in
task 4's first run. Two commits: the toolchain, then the step.

**Files:**

- Create: `engine/bazel/toolchain/wrapper.sh`,
  `engine/bazel/toolchain/tests/BUILD.bazel`,
  `engine/bazel/toolchain/tests/wrapper_test.sh`,
  `engine/bazel/toolchain/tests/toolchain_failures_test.py`,
  `engine/bazel/toolchain/probe/conda_config_test.sh`
- Modify: `engine/bazel/toolchain/repos.bzl`, `identity.bzl`,
  `test_tools.bzl`, `llvm.bzl`, `engine/bazel/toolchain/probe/BUILD.bazel`,
  `engine/bazel/tests/cpptrace_test.sh`, `engine/bazel/tests/pins_test.sh`,
  `engine/bazel/tests/BUILD.bazel`, `engine/module/module_shape_test.sh`,
  `engine/module/BUILD.bazel`,
  `engine/bazel/toolchain/probe/long_link/debug_map_test.sh` and its BUILD
  file, `engine/bazel/duckdb/step.bzl`, `step.sh`, `step_records.py`,
  `step_paths_cases_test.py`, `engine/bazel/duckdb/CMakeLists.txt` (the pins
  check), `docs/architecture/setup.md` (the tools Bazel's tests run)

**Interfaces:**

- Produces: `engine/bazel/toolchain/wrapper.sh`, the wrapper as today's
  `_WRAPPER` text with `@TOOL@` in place of `{tool}`, and `trap 'cleanup'
  EXIT HUP INT TERM` removing its params copies; `repos.bzl` reads it with
  `rctx.read(Label("//engine/bazel/toolchain:wrapper.sh"))` and watches it.
- Produces: `@sq_locked_llvm//:nm`, a filegroup of `bin/llvm-nm` (a link to
  the locked one) and the tools' identity; `@sq_locked_llvm//:readelf`, the
  same for `llvm-readelf` (task 6 uses it). The three scripts take `nm` as
  their first argument (`$(rootpath @sq_locked_llvm//:nm)`) and call it with
  options both formats take (`module_shape_test.sh`: `-g -U` in place of
  `-gU`).
- Produces: `@sq_test_tools//:git`, a link to the git `rctx.which` finds,
  failing with `Fix: install git` when missing; `versions` gains its
  `git --version` line. `pins_test.sh` takes it as its git.
- Produces: `//engine/bazel/toolchain/probe:conda_config_test`, an `sh_test`,
  `target_compatible_with = ["@platforms//os:linux"]`, whose arguments are the
  wrapped `clang++` and the lock's sysroot; it prints both `-###` lines and
  fails, naming each, on an added argument outside `ALLOWED` (written in the
  script: `--sysroot=*`, the `-fuse-ld=`/`--ld-path=` form the file uses,
  `-internal-isystem`/`-internal-externc-isystem` under the sysroot) or on an
  added `-O*`, `-f*`, `-D*`, `-W*`, `-m*` or `-std=*`.
- Changes: `step.sh` takes no `--cores` and counts the cores itself
  (`getconf _NPROCESSORS_ONLN`). `CORES` stays in `@sq_build_tools` for
  `_every_core`, the action's `resource_set`, which is not part of its key.
- Changes, in `step_records.py`'s path reader: an argument that starts with
  `-` and is not a known flag, but holds `/` after its first `=` or after
  the flag's name, is read as a path, and fails unless allowed (the glued
  forms `@file`, `-B/x`, `-working-directory/x`, `-cxx-isystem/x`,
  `-Wl,@/x`, `NAME=/x`); the named tools are matched as whole paths, never
  as words (`-I/usr/include`, `-I/usr/bin/git` fail); a path through the
  execution root is allowed only under `external/`, `bazel-out/` and the two
  declared `engine/` folders, never the whole output base.
- Changes: the step's CMake project checks the pins of its two submodules
  alone (duckdb-python and its nested DuckDB), not the seven
  `sq_check_pins()` reads.

- [ ] **Step 1: Write the failing tests of the first commit.**
  - `wrapper_test` (an `sh_test` with `wrapper.sh` as data): it renders the
    wrapper with a stand-in tool (a script that sleeps 30 s) into a scratch
    folder, runs it with `@<file>` naming a params file that holds the word
    `__BAZEL_EXECUTION_ROOT__`, `TMPDIR` a scratch folder, sends `TERM`
    after one second, and asserts the scratch `TMPDIR` holds no
    `sq_params.*`; a second case with a tool that exits 3 asserts exit 3 and
    no copy left.
  - `toolchain_failures_test` (a `py_test`, its data
    `engine/bazel/toolchain/*.bzl`): every `fail(` call's text holds
    `\nFix: `; the locked LLVM's `_run` failures do not say `xcode-select`.
  - `cpptrace_test`, `module_shape_test`, `debug_map_test` given
    `$(rootpath @sq_locked_llvm//:nm)`; `pins_test` given
    `$(rootpath @sq_test_tools//:git)`.
- [ ] **Step 2: Run** `tools/bin/bazel test //engine/bazel/toolchain/...
  //engine/bazel/tests:all //engine/module:module_shape_test` → the new
  tests fail (no `wrapper.sh`, no `@sq_locked_llvm//:nm`, the failures named
  without `Fix:`).
- [ ] **Step 3: Write `wrapper.sh` and the reads, the `Fix:` lines, the two
  tool targets and `conda_config_test`**, then `tools/bin/bazel mod deps
  --lockfile_mode=update` only if the lock asks (no download: the rules are
  local).
- [ ] **Step 4: Run** the tests of step 2 → pass. `tools/bin/bazel test
  --test_tag_filters=-full //engine/... //tests/...` → as before plus the new
  ones (the wrapper's file changed every toolchain's tools, so this
  recompiles once; DuckDB's step's cache key holds the toolchain: write
  whether it reran, and its time, for task 9).
- [ ] **Step 5: Break on purpose**: the `trap` line taken out →
  `wrapper_test` fails, naming the copy left; one `Fix:` line taken out of
  `repos.bzl` → `toolchain_failures_test` fails naming its line. Put both
  back.
- [ ] **Step 6: Commit**: `build: a toolchain whose failures say how to fix
  them (#106)`.
- [ ] **Step 7: Write the failing tests of the second commit**, in
  `step_paths_cases_test.py`: each glued form above with an absolute path
  outside the allowed folders fails; `-I/usr/include` and `-I/usr/bin/git`
  fail; a path through the execution root to `engine/build/x.h` fails; one
  under `external/duckdb_python/` passes. And `step_folder_test`'s neighbour,
  `step_key_test` (an analysis test of the step's action): its arguments
  hold no `--cores`.
- [ ] **Step 8: Run** `tools/bin/bazel test //engine/bazel/duckdb:all` → the
  new cases fail.
- [ ] **Step 9: Change the reader, `step.sh`, `@sq_build_tools` and the
  project's pins check.**
- [ ] **Step 10: Run** `tools/bin/bazel test //engine/bazel/duckdb:all` →
  pass (the step reruns once, ccache warm: write its time). Then the pins
  check, with a scratch comment line in the step's project so the step
  reruns: OpenBLAS's submodule one commit off its pin (`git -C
  engine/third_party/openblas checkout HEAD~1`) → `tools/bin/bazel build
  //engine/bazel/duckdb:step` passes; DuckDB's nested submodule one commit
  off instead → it fails naming it. Put the pins back (`git submodule update
  --recursive`) and the comment out.
  Break on purpose: `--cores` put back on the step's command line →
  `step_key_test` fails naming it; the default rule for an unknown glued flag
  taken out of the reader → the glued cases of `step_paths_cases_test` fail.
  Put both back.
- [ ] **Step 11: Commit**: `build: DuckDB's step keyed on its inputs alone
  (#106)`.

### Task 3: The tests' leaks closed, and the licence check's minors

macOS alone. Two commits: the tests, then the licences.

**Files:**

- Modify: `engine/bazel/pytest_main.py`, `engine/bazel/tree.bzl` (the
  placeholder `justfile` goes), `engine/bazel/tests/pytest/pytest_main_test.py`,
  `engine/bazel/tests/pytest/fixtures/` (one fixture a case below),
  `engine/wheel/BUILD.bazel` and whatever task 3's step 5 finds,
  `engine/bazel/licence_facts.py`, `engine/bazel/licences.bzl`,
  `engine/bazel/licence_facts_cases_test.py`, the aspect's test,
  `validation/_licences.py`, `tests/validation/test__licences.py`

**Interfaces:**

- Changes, in the main: a copy-mode target runs from `run_root(copy,
  scratch, writable) -> Path`, a copy of the copy in `TEST_TMPDIR` or, when
  that folder has one of `UPWARD = ("justfile", ".git", ".python-version",
  "pyproject.toml", "uv.lock")` in an ancestor, in `tempfile.mkdtemp()`;
  read-only unless `--writable`. The guard on the test's Python also fails,
  with a `Fix:` line, when `sys.prefix` does not lie under the test's
  runfiles or Bazel's output base (part 3's task 3 minor).
- Changes, in `licence_facts.py`: `flagged(arguments)` refuses an absolute
  argument that no flag of `FOLDER_FLAGS` or `FILE_FLAGS` consumed and that
  is not under `SYSTEM`; the step's include folder `.` and a local
  repository's folder with no declared file raise `UndeclaredFolderError`;
  `SYSTEM`'s Xcode entry is the regular expression
  `^/Applications/Xcode[^/]*\.app/`, the same in `validation/_licences.py`'s
  `SYSTEM` and `SYSTEM_LINK`.

- [ ] **Step 1: Write the failing tests of the first commit**, in
  `pytest_main_test.py`, each on a fixture:
  `test_no_checkout_file_lies_above_the_root` (inside the test, every
  ancestor of the root holds none of `UPWARD`, and `just --summary` from the
  root fails with "No justfile found", not the checkout's recipes);
  `test_a_read_only_copy_stays_read_only` (a write at the root fails without
  `--writable`); `test_a_python_outside_bazels_outputs_is_refused` (a
  stand-in `pyvenv.cfg` whose prefix is `/usr`).
- [ ] **Step 2: Run** `tools/bin/bazel test
  //engine/bazel/tests/pytest:pytest_main_test` → the three fail (the first
  finds the checkout's `justfile` through the execution root, or the
  placeholder).
- [ ] **Step 3: Write `run_root` and the guard; take the placeholder out of
  `tree.bzl`.**
- [ ] **Step 4: Run** `tools/bin/bazel test --test_tag_filters=-full
  //engine/... //tests/...` → as before; write which folder the copies went
  to (`TEST_TMPDIR` or `mkdtemp`) and a copy's time for task 9.
- [ ] **Step 5: The wheel's two tests that reran** (part 3's task 9, step 5):
  with the server warm, `tools/bin/bazel test //engine/wheel:all` twice,
  then the second with `--explain=<scratch>/explain.txt
  --verbose_explanations`. Per mattpocock diagnosing-bugs: the command that
  fails on this exact fault is the second run's summary not showing both
  `(cached)`. Find the input that changes (a file the tests write into their
  own runfiles, a time, a `local` tag, the tests' tools' identity), fix it
  in the BUILD file or the rule, and record the cause. If it is not found
  after three tries, stop and bring it to the main session.
- [ ] **Step 6: Break on purpose**: `run_root` made to return the copy
  itself → `test_no_checkout_file_lies_above_the_root` fails; the
  `sys.prefix` guard taken out → its test fails. Put both back.
- [ ] **Step 7: Run** `just test local python` → passes. Commit: `test: copies
  run where no checkout file lies above them (#106)`.
- [ ] **Step 8: Write the failing tests of the second commit**, in
  `licence_facts_cases_test.py`: `-cxx-isystem/abs/x`,
  `--include-directory=/abs/x`, `-Xclang -include -Xclang /abs/x.h`,
  `-iframeworkwithsysroot/abs`, `-isystem-after/abs` each raise
  `UnplacedError`; a step folder `.` raises `UndeclaredFolderError`;
  `/Applications/XcodeEvil/x.h` is not excused and
  `/Applications/Xcode_27.2.app/Contents/x.h` is. In `test__licences.py`:
  `test_an_xcode_like_folder_is_not_the_sdk` (the same two paths through
  `_licences.SYSTEM_LINK`). The aspect test's `_COPTS` gain
  `-isysroot <sdk>`.
- [ ] **Step 9: Run** `tools/bin/bazel test //engine/bazel:all
  //engine/module:licence_facts_test` and `just test local python` → the new
  cases fail.
- [ ] **Step 10: Write the reads.** Run the tests of step 9 → pass; then
  `tools/bin/bazel test //tests/validation:test__licences` → the real check
  still passes on Bazel's facts, and `just build local package` → the CMake
  build's check passes. Break on purpose: `flagged`'s refusal of an
  unconsumed absolute argument taken out → the five glued cases fail; the
  Xcode pattern loosened back to a prefix → the `XcodeEvil` case and
  `test_an_xcode_like_folder_is_not_the_sdk` fail. Put both back.
- [ ] **Step 11: Commit**: `fix: the licence check refuses what it cannot
  place (#106)`.

### Task 4: The Bazel workflow, its caches, and the first Linux runs

The first task with runs. Before its first push the main session asks Tomas
once ("Settled before this plan", how runs are started), and waits for his
word.

**Files:**

- Create: `.github/workflows/bazel.yml`, `validation/_bazel_runs.py`,
  `tests/validation/test__bazel_runs.py`, `engine/bazel/tests/sandbox_test.sh`
- Modify: `.github/actions/prepare/action.yml` (the input `uv-version`),
  `just/run.just` (`_runner-bazel`), `just/runner.just` (its header lists
  `bazel`), `.bazelrc` (`ci`, Linux's sandbox), `validation/_github_caches.py`,
  `tests/validation/test__github_caches.py`, `tests/validation/BUILD.bazel`
  (the new file's target), `engine/bazel/tests/BUILD.bazel`,
  `docs/architecture/stores.md` (the entry `bazel-<place>-`, its paths, its
  bound and its cleaner; the Artifacts row gains `bazel.yml`'s),
  `tests/checks/test_workflows.py` only for new cases

**Interfaces:**

- Produces: `.github/workflows/bazel.yml`, `workflow_dispatch` alone, inputs
  `place` (`linux-x64` or `linux-arm64`; any other is refused with a `Fix:`
  line), `patterns` (default `//engine/... //tests/...`), `wheel` (boolean,
  default true), `today` (boolean, default false), `lock` (boolean, default
  false); `permissions: contents: read`; every input reaches a `run:` through
  `env:`, never inline (zizmor). Jobs:
  - `bazel` (`runs-on` from `validation/_places.py`'s table, 150 minutes):
    checkout (`persist-credentials: false`, `fetch-depth: 0`); `prepare`
    with `uv-version`; `actions/cache/restore` of the three paths under the
    key `bazel-<place>-<run_id>-<run_attempt>`, restore key
    `bazel-<place>-`; `just runner bazel list <file>`; when `lock`,
    `tools/bin/bazel mod deps --lockfile_mode=update` and the lock uploaded
    as `lock-<place>`; `tools/bin/bazel test --config=ci
    --test_tag_filters=-full --build_event_json_file=$RUNNER_TEMP/bep.json
    $PATTERNS`; when `wheel`, the wheel's command (task 8), with its own
    `--build_event_json_file=$RUNNER_TEMP/bep-wheel.json`; `just runner
    bazel tested` over each build-event file into the step summary; the
    build events and the test logs (each `test.xml` and `test.log` copied
    out of `tools/bin/bazel info bazel-testlogs` with `cp -RL`, so the
    artifact holds files, not a link into the output base) uploaded as
    `bazel-<place>-<run_id>` (retention 7 days) whatever the outcome; on success
    `just runner bazel prune <marker>`; `just runner bazel changed <file>`
    setting `changed=true|false`; the repository's cache usage printed; then
    `actions/cache/save` when it is true, whatever the outcome, and a step that
    fails unless `gh cache list --key <key>` finds the entry. The job has
    `permissions: {contents: read, actions: read}` and `GH_TOKEN`. Every
    artifact of the workflow has `retention-days: 7`.
  - `today`, when `today`: `prepare`; the old `cache-restore` with slot
    `proof` and `fills: false`; `uv sync --locked`; `just runner bazel
    today $RUNNER_TEMP/today` (the ported files under `uv run --locked
    pytest`, the fast tier `-n auto -m "not slow"` then the slow tier `-p
    no:xdist -m slow`, each with `-p no:cacheprovider --junitxml`); the JUnit
    files, `build/cpython-312/{build.ninja,compile_commands.json,
    _duckdb.map}` and the module `uv sync` built uploaded as
    `today-<place>`.
  - `clean`: `needs: [bazel, today]`, `if: always()`, `permissions:
    {contents: read, actions: write}`, `uses: ./.github/workflows/clean.yml`.
- Produces, in `validation/_bazel_runs.py` (standard library alone, run as
  `python -m validation._bazel_runs <what> ...`):
  - `tested(bep: Path) -> list[Outcome]`, one a test target: its label, its
    status, and `cached` (its every attempt `cachedLocally` or
    `executionInfo.cachedRemotely`); `tested` prints one line each and a
    count of passed, failed, cached and run, and exits 1 when no test was
    named.
  - `ran(bep: Path, allowed: Sequence[str]) -> list[str]`, the labels of the
    tests that ran, not from a cache; `ran <bep> --only <label>...` exits 1,
    naming each, when one outside the labels given ran.
  - `listing(store: Path) -> dict[str, int]`, each file's path under the
    store and size; `list <file>` writes it for the three paths;
    `changed <file>` prints `changed=true` when a file is in the store and
    not in the listing, else `changed=false`, as a `$GITHUB_OUTPUT` line.
  - `prune(store: Path, since: float) -> tuple[int, int]`: deletes each file
    of Bazel's disk cache whose time is older than `since` (the marker
    `list` touched), and empty folders, returning files and bytes; never
    under the other two paths.
  - `ported(root: Path) -> list[str]`: the test files of
    `tools/bin/bazel query 'kind(py_test, //tests/...)'`, each label
    `//tests/<package>:<name>` as `tests/<package>/<name>.py` with `_slow`,
    `_py313` and `_py314` taken off, unique and sorted; `today` runs them.
- Produces: `just runner bazel <list|changed|prune|tested|ran|today> ...` in
  `just/run.just`, each one line, `uv run --no-project python -m
  validation._bazel_runs "$@"`.
- Changes, in `validation/_github_caches.py`: `BAZEL =
  re.compile(r"^bazel-(?P<place>linux-(?:arm64|x64))-\d+-\d+$")`; `plan` keeps
  the newest created of each place on each ref, and deletes the rest; a
  place the table does not have goes; and an entry not read for 7 days goes
  wherever it is (`plan` gains `now`, given by `run`), so a merged branch's
  entries do not stay for good.
- Produces, in `.bazelrc`: `common:ci --color=no --curses=no
  --show_progress_rate_limit=60`, `test:ci --test_output=errors`, and
  `build:linux --spawn_strategy=linux-sandbox,local`.
- Produces: `//engine/bazel/tests:sandbox_test` (an `sh_test`,
  `target_compatible_with = ["@platforms//os:linux"]`): fails unless
  `/proc/net/dev` names `lo` alone, printing the interfaces it found.

- [ ] **Step 1: Bazel's Linux checksums, read before anything is pushed**:
  `gh release view 9.3.3 -R bazelbuild/bazel --json assets --jq '.assets[] |
  select(.name | test("^bazel-9.3.3-linux-(x86_64|arm64)$")) | [.name,
  .digest] | @tsv'` → each `sha256:` digest equals its line of
  `tools/checksums.txt`. If `gh` gives no `digest` field, the same through
  `gh api repos/bazelbuild/bazel/releases/tags/9.3.3 --jq '.assets[] |
  [.name, .digest] | @tsv'`. If either differs, or GitHub has no digest for
  an asset, stop and bring it to the main session (a pin is never taken from
  a download).
- [ ] **Step 2: Write the failing tests**, in `test__bazel_runs.py`, on small
  build-event files written by the test:
  `test_a_test_from_the_disk_cache_is_cached`
  (`executionInfo.cachedRemotely: true`), `test_a_test_run_here_ran`,
  `test_a_run_that_names_no_test_fails`,
  `test_ran_names_a_test_outside_the_list`;
  `test_prune_keeps_what_the_run_touched` and
  `test_prune_never_touches_the_other_stores`;
  `test_a_store_with_a_new_file_changed`,
  `test_a_store_that_only_lost_files_did_not`;
  `test_ported_files_from_labels` (a stand-in `bazel` printing
  `//tests/validation:test__load`, `//tests/engine:test_steady_memory_slow`,
  `//tests:test_environment_py313`). In `test__github_caches.py`:
  `test_the_newest_bazel_entry_of_a_place_and_ref_stays`,
  `test_older_bazel_entries_go`, `test_a_bazel_entry_of_an_unknown_place_goes`,
  `test_a_bazel_entry_unread_for_a_week_goes`.
- [ ] **Step 3: Run** `just test local python` → the new tests fail (no
  module, no rule).
- [ ] **Step 4: Write the module, the rule, the recipes, the workflow, the
  `.bazelrc` lines, `sandbox_test` and `prepare`'s input.** Then
  `just check local workflows` (actionlint, zizmor) → passes; `tools/bin/bazel
  test --test_tag_filters=-full //engine/... //tests/...` on this Mac → as
  before (`sandbox_test` incompatible here).
- [ ] **Step 5: Run** `just test local python` → passes. Break on purpose:
  `tested` made to ignore `executionInfo.cachedRemotely` →
  `test_a_test_from_the_disk_cache_is_cached` fails; `plan` made to keep the
  oldest Bazel entry → `test_the_newest_bazel_entry_of_a_place_and_ref_stays`
  fails. Put both back. Commit: `ci: one workflow of Bazel's on Linux, with
  its caches (#106)`.
- [ ] **Step 6 [GitHub]: The first runs**, on Tomas's word, which the main
  session has asked for and received before this step is dispatched. First
  the stub of "`bazel.yml`'s name goes on `main` first", committed on `main`
  by the main session (`git switch main`, the stub, the hook, the commit,
  `git push origin main`, `git switch bazel-part-4`), then
  `gh workflow list` shows `bazel.yml`. Then
  `git push -u origin bazel-part-4`, then for each place
  `gh workflow run bazel.yml --ref bazel-part-4 -f place=<place> -f today=true
  -f wheel=false -f patterns='//engine/bazel/toolchain/...
  //engine/bazel/tests:sandbox_test //engine/src/core/...'`. Expected, in
  this order, each read with `gh run view <id> --log-failed` and fixed before
  the next run:
  - `prepare` fetches Bazel (`tools/fetch.sh` checks the two checksums);
  - if `--lockfile_mode=error` refuses, one run with `-f lock=true` on
    `linux-x64`, the lock downloaded (`gh run download <id> -n lock-<place>`)
    and diffed: only Linux's facts added, nothing of macOS's changed; then
    committed and pushed (`build: the module lock's Linux facts (#106)`),
    and the same again on `linux-arm64` from that commit, so one lock holds
    both; on this Mac `tools/bin/bazel mod deps` then passes with
    `--lockfile_mode=error`;
  - `sandbox_test` passes; if the sandbox is refused (`clone`, user
    namespaces), the `sysctl` step of "Settled before this plan" is added and
    the main session tells Tomas;
  - `conda_config_test` fails first if the settings file adds an argument the
    script does not allow: each added argument is read, and allowed by name
    only when it is the sysroot's, the linker's or the sysroot's headers'; any
    other is brought to the main session;
  - `core`'s tests pass in `dev` (AddressSanitizer and UBSan on Linux), and
    the `installed_tests` of the tools' identity.
  Write `uv --version` of the first run into `bazel.yml`'s `uv-version`.
- [ ] **Step 7 [GitHub]: The two-run probe**: with nothing changed, the same
  dispatch twice more for each place, the first after the save of the last
  green one. The second run's summary (`just runner bazel tested`) shows
  every test `(cached)`, none ran, and its `changed` step `false`, so nothing
  is saved. Write each run's minutes, the entry's size (the save's log) and
  the restore's time for task 9. If the tests reran, find why before task 5
  (an identity that moved: `gh run download` both runs' build events and set
  the test actions' digests side by side); if the disk cache does not serve
  test results at all, stop and bring it to Tomas: the pass mark would need
  Bazel's output base cached, several times larger.
- [ ] **Step 8: Break on purpose [GitHub]**, each a scratch commit pushed
  and dispatched with step 6's patterns: `build:linux
  --spawn_strategy=local` in `.bazelrc` → `sandbox_test` fails, naming the
  runner's own network interfaces; `prune` given the time the tests ended in
  place of the marker's, so it deletes what the run read → step 7's second
  run reruns its tests;
  `conda_config_test`'s allowed list emptied → it fails naming the
  sysroot's argument. Each undone by `git revert`, never a force push.
- [ ] **Step 9: Commit** the run's fixes: `ci: the first Linux runs, the
  toolchain and core (#106)`.

### Task 5: OpenBLAS, the hub and DuckDB's step on Linux

**Files:**

- Create: `engine/bazel/blas/step.bzl`, `engine/bazel/blas/step.sh`
- Modify: `engine/bazel/blas/BUILD.bazel`,
  `engine/bazel/third_party/openblas.BUILD` (its sources and the step),
  `MODULE.bazel` (the comment on `@openblas`), `engine/bazel/platforms.bzl`
  (`SQ_PLATFORMS` gains Linux's two), `engine/bazel/python/package.bzl`,
  `engine/bazel/duckdb/step.bzl`, `step.sh`, `BUILD.bazel`,
  `step_records.py`, its tests' expected lines, `engine/bazel/flags.bzl`
  only if the compile lines differ from today's (named in the commit),
  `docs/architecture/libraries.md` (OpenBLAS built by Bazel's step; the hub's
  Linux wheels), `docs/architecture/stores.md` if a store moves

**Interfaces:**

- Produces: `sq_openblas_step(name, outs)` in `engine/bazel/blas/step.bzl`,
  under `sq_release_transition`, `no-sandbox`, on every core: it runs the
  locked CMake and Ninja over `@openblas`'s sources with exactly
  `engine/cmake/blas.cmake`'s arguments (`TARGET` `PRESCOTT` on x86-64,
  `ARMV8` on aarch64, `DYNAMIC_ARCH`, `USE_THREAD=0`, `USE_LOCKING`,
  `NUM_THREADS=256`, `NOFORTRAN`, `C_LAPACK`, no LAPACKE, Release, PIC, the
  pin as `-DSQ_OPENBLAS_COMMIT`), by the toolchain's C compiler with no
  launcher, into a build folder made afresh, building `openblas_static` then
  installing; outputs `lib/libopenblas.a` and the installed headers under
  `include/openblas/` (each named).
- Changes: `//engine/bazel/blas:blas` on Linux depends on
  `//engine/bazel/blas:openblas` (a `cc_library` of the archive and the
  headers as a system include, `linkopts = ["-lm"]`); on macOS Accelerate,
  as today.
- Changes: `sq_on_our_platforms` covers Linux x86-64 and aarch64; the hub is
  read for the host, as on macOS.
- Changes: DuckDB's step on Linux: the locked Clang through the toolchain,
  no `--sdk`, no `--deployment-target`, no `DEVELOPER_DIR`; the archives the
  module links read from `_MODULE` plus `sq_on_our_platforms`' Linux extra
  (expected from the inventory's §1.4: `lib/libjemalloc_extension.a`; the
  step's own list check names it); the step's records tests hold Linux's
  lines (the `today` job's `compile_commands.json`: `-O3 -DNDEBUG`,
  `-std=c++17`, `-fPIC`, no `-mcpu=apple-m1`).

- [ ] **Step 1: The tests first.** `blas_link_test` (an analysis test of
  `//engine/src/raw:test_raw`'s link in the command's own configuration, no
  platform transition: this Mac cannot analyse a Linux target, whose
  toolchain runs on Linux alone): on macOS `-framework Accelerate` and no
  `libopenblas.a`; on Linux `libopenblas.a` and `-lm`, and no `Accelerate`.
  Its macOS arm passes from the start; its Linux arm is seen failing in step
  6's break. Then the `add_test` list: `git grep -n -B3 'add_test\|sq_add_group'
  engine/CMakeLists.txt engine/cmake` read for an `if(APPLE)` or Linux
  condition around a test; each one found is written into the commit's body
  with its Bazel twin or why it has none.
- [ ] **Step 2: Run** on this Mac `tools/bin/bazel test --test_tag_filters=-full
  //engine/... //tests/...` → passes as before, `blas_link_test` among
  them (the Linux branches are not built here).
- [ ] **Step 3: Write OpenBLAS's step, the BLAS target, the hub's platforms
  and the step's Linux branch.** On this Mac → as before.
- [ ] **Step 4 [GitHub]: Run** both places with `-f wheel=false -f
  patterns='//engine/bazel/... //engine/src/...'`. Expected: OpenBLAS's step
  once (about 15 minutes), DuckDB's step once (30 to 45 minutes, cold), the
  groups' tests in `dev` pass, `raw`'s BLAS and LAPACK tests on OpenBLAS,
  `gram` and `linalg`'s tests too, and the step's records tests. Each failure
  is read and fixed in order; a compile line of DuckDB's that differs from
  the `today` job's (`gh run download <id> -n today-<place>`) is fixed in the
  step's project, never by an edit of the submodule.
- [ ] **Step 5 [GitHub]: The step warm**: the same dispatch, nothing changed →
  no `SqDuckdbStep` or `SqOpenblasStep` ran (`just runner bazel tested`, and
  the log's `INFO: <n> processes: ...` line counts no `local` process, the
  steps' strategy); then one line of the step's project changed in
  a scratch commit → the step reruns with ccache hits for nearly every
  object (the step's log prints ccache's statistics): write the minutes;
  revert the scratch commit.
- [ ] **Step 6: Break on purpose [GitHub]**: the Linux branch of
  `//engine/bazel/blas:blas` pointed at an empty `cc_library` →
  `blas_link_test` fails on Linux naming `libopenblas.a`; OpenBLAS's
  `TARGET` dropped from the step → `raw`'s test that reads OpenBLAS's core
  name fails, or, if no test reads it, the commit says so and
  `step_records`' Linux case for OpenBLAS is added so that it does. Both in
  one scratch commit and one dispatch; put back by `git revert`.
- [ ] **Step 7: Commit**: `build: OpenBLAS and DuckDB's step on Linux (#106)`.

### Task 6: The extension, the module and the SQL tests on Linux

**Files:**

- Create: `engine/module/module_linux_test.sh`
- Modify: `engine/bazel/module.bzl` (`_linux_options`),
  `engine/module/BUILD.bazel`, `engine/extension/BUILD.bazel`,
  `engine/sqllogic/BUILD.bazel`, `engine/bazel/duckdb/static_extensions.bzl`
  (jemalloc in the loader on Linux), `engine/bazel/platforms.bzl`
  (`sq_with_the_step` on Linux), `engine/bazel/flags.bzl` (the extension's
  `-fdata-sections` on Linux, if today's line has it)

**Interfaces:**

- Produces: `_linux_options(map)` in `module.bzl`: today's options of the
  `_duckdb` link on Linux, read from the `today` job's `build.ninja`, each
  with its reason, in its order, but CMake's `-O3 -DNDEBUG` (his ruling, as on
  macOS): `-static-libstdc++`, `-static-libgcc`,
  `-Wl,--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a`,
  `-Wl,--exclude-libs,libopenblas.a`, `-Wl,-Map=<map>`, and nanobind's own
  (as `build.ninja` names them). The toolchain's `-shared` stays on Linux.
  `SQ_MODULE_LINK_ALLOWED` gains them for Linux alone.
- Produces: `//engine/module:module_linux_test` (an `sh_test`, Linux alone,
  arguments the module, `@sq_locked_llvm//:readelf` and `:nm`):
  `test_build.py`'s two Linux rows, as they are: `NEEDED` holds `libc.so*`
  and no `libstdc++`, `libgcc_s` or `libc++`; no `tools/.pixi` in the
  dynamic section; the defined dynamic symbols hold `PyInit__duckdb` and none
  matching `__cxa_|__gxx_|_Unwind_|_ZNSt6locale|_ZNSt8ios_baseC|_ZSt4cout`,
  and none of OpenBLAS's (`cblas_`, `dgemm_`, `openblas_`).
- Changes: `module_imports_test` and the SQL tests' targets build on Linux;
  `sql_test.sh` unchanged.

- [ ] **Step 1: Write the failing tests**: `module_linux_test`; the Linux
  rows of `module_link_test` (an allow-list case a Linux option above, and
  `-Wl,-bundle` refused there).
- [ ] **Step 2: Run** on this Mac `tools/bin/bazel test
  --test_tag_filters=-full //engine/...` → `module_linux_test` is
  incompatible, the others pass as before (the Linux rows are not analysed
  here).
- [ ] **Step 3: Write `_linux_options`, the Linux branches of the module, the
  extension, the runner and the loader.** On this Mac → as before.
- [ ] **Step 4 [GitHub]: Run** both places with `-f wheel=false -f
  patterns='//engine/...'`. Expected: the extension, the module, the runner;
  `module_linux_test`, `module_link_test`, `module_imports_test` and the seven
  SQL files pass. Bazel's module beside the `today` job's (`gh run download
  <id> -n today-<place>`): its size, `llvm-readelf -d` and the defined
  dynamic symbols; each difference written for task 9.
- [ ] **Step 5: Break on purpose [GitHub]**: `-static-libstdc++` dropped →
  `module_linux_test` fails naming `libstdc++.so.6`; the OpenBLAS exclusion
  dropped → it fails naming a `cblas_` symbol; `-Wl,-z,lazy`, an option the
  Linux allow-list does not hold, added to `_linux_options` →
  `module_link_test` fails naming it. `module_linux_test` and the Linux rows
  of `module_link_test` are Linux's alone, so these breaks are where each is
  seen failing. Put all three back with one `git revert`.
- [ ] **Step 6: Commit**: `build: the module and the SQL tests on Linux
  (#106)`.

### Task 7: The Python tests on Linux

**Files:**

- Modify: `engine/bazel/pytest.bzl` (`skips_on`), the BUILD files of
  `tests/` whose targets skip on Linux, `engine/bazel/tests/pytest/` (a case
  of `skips_on`), `engine/bazel/pytest_main.py` only for what Linux's sandbox
  shows

**Interfaces:**

- Produces: `sq_pytest(..., skips_on = {})` and `sq_pytest_files`' options
  pass it: `{"linux": {id: reason}, "macos": {id: reason}}`, each turned into
  `--allowed-skip` arguments through a `select` on `@platforms//os` made by
  one pure function, `sq_skip_arguments(skips_on)`; an empty reason fails at
  loading, and so does an id listed under both `linux` and `macos`, or under
  one of them and `allowed_skips`.

- [ ] **Step 1: Write the failing test**: `pytest_main_test` gains no case
  (the main is unchanged); `skips_on_test`, a skylib `unittest` of
  `sq_skip_arguments` (this Mac cannot analyse a Linux target, so the select
  itself is tested as data): `{"linux": {"x.py::t": "r"}}` gives
  `--allowed-skip x.py::t` under `@platforms//os:linux` and nothing under
  `@platforms//os:macos`; and the refusals above, each by a call the test
  expects to fail (`unittest.fail` paths, as `tree_refused_test` does).
  Known before the run, each to be confirmed: `test_tools_by_path.py`'s three
  `mac` tests and `test_xcode...` (line 354), `test__crash_report.py`'s two
  darwin-only tests (lines 202 and 235) skip on Linux.
- [ ] **Step 2: Run** `tools/bin/bazel test //engine/bazel/tests/pytest:all`
  → `skips_on_test` fails at loading (no `sq_skip_arguments`).
- [ ] **Step 3: Write `skips_on`.** On this Mac → `//tests/...` as before.
- [ ] **Step 4 [GitHub]: Run** both places with `-f wheel=false` and the
  default patterns. Every unlisted skip fails its target, naming it: list
  each under `skips_on["linux"]` with today's reason (the test's own
  `skipif` reason), never a skip that today's Linux run does not have.
  Then, with the `today` job's JUnit files (`gh run download <id> -n
  today-<place>`) and the run's test logs (`gh run download <id> -n
  bazel-<place>-<id>`), for each place `uv run --locked python
  .superpowers/sdd/part-3-counts.py --baseline <today's fast JUnit>
  --baseline <today's slow JUnit> --testlogs <the downloaded test logs>
  --deselected .superpowers/sdd/part-3-deselected.txt` (scratch, part 3's,
  never committed) → exit 0: the same ids passed and skipped as today on
  each place, less the five; a difference is read, never listed away.
- [ ] **Step 5 [GitHub]: Linux's sandbox, read** (part 3's items): in the
  same run, `tree_test` passes (a copy's files are regular files under
  linux-sandbox); a test's `tempfile` lands in the sandbox's own `/tmp`
  (`TMPDIR` unset: write whether a test wrote outside `TEST_TMPDIR` by
  `find /tmp -newer <marker>` in a step after the tests, whose output is
  listed in the summary). Each finding written for task 9.
- [ ] **Step 6: Break on purpose [GitHub]**: one `skips_on["linux"]` entry
  taken out → its target fails on Linux, naming the skip not allowed; an
  entry added for a test that runs on Linux → its target fails, "no longer
  skips". Put both back.
- [ ] **Step 7: Commit**: `test: the Python tests on Linux, each skip listed
  (#106)`.

### Task 8: The Linux wheel, its checks and its licences

**Files:**

- Modify: `engine/wheel/BUILD.bazel`, `engine/wheel/wheel_test.py`,
  `engine/wheel/installed_checks.py`, `engine/bazel/wheel.bzl` (only if the
  tag's form needs it), `validation/_manylinux.py` (`--tried`),
  `tests/validation/test__manylinux.py` (new cases),
  `engine/bazel/licence_facts.py`, `engine/bazel/licences.bzl`,
  `engine/module/BUILD.bazel` (the facts' map on Linux),
  `.github/workflows/bazel.yml` (the wheel's steps), `THIRD_PARTY.md` only as
  part 3's task 7 allowed (a row read before it is written, by the main
  session)

**Interfaces:**

- Changes: `//engine/wheel:wheel`'s `platform_tag` is
  `macosx_27_0_arm64`, `manylinux_2_28_x86_64` or `manylinux_2_28_aarch64`
  by platform.
- Changes: `wheel_test` on Linux also runs `_manylinux.elf_findings(wheel)`
  and `_manylinux.tag_findings(wheel, arch)` with the locked `llvm-readelf`
  (`@sq_locked_llvm//:readelf` in the test's data, and `SQ_LLVM_ROOT` set to
  the folder above its `bin/`, since `_llvm.root()` reads that and not
  `PATH`), each finding a failure.
- Changes: `installed_checks.py`'s `PLATFORM` is read from the installed
  `WHEEL` against the platform it runs on, and `OFFICIAL` gains `jemalloc`
  on Linux, if task 5 found it statically linked.
- Produces, in `validation/_manylinux.py`: `main(["--tried", <wheel>])`: the
  wheel must already be tagged `manylinux_2_28_<arch>`; its ELF and tag
  findings, then `auditwheel show` in the image, failing closed (exit 0,
  exactly `manylinux_2_28_<arch>` named as the wheel's platform, no
  external library listed; anything else, or output it cannot parse, a
  failure), then `tried(wheel, image)`; the wheel is never changed.
  Today's `main([wheel])` is unchanged.
- Changes, in `bazel.yml` when `wheel`: `tools/bin/bazel test --config=ci
  //engine/wheel:all //tests/validation:test__licences`; the wheel copied out
  of `bazel-bin` into `$RUNNER_TEMP/wheel/`; `uv run --locked --only-group test
  python -m validation._manylinux --tried "$RUNNER_TEMP"/wheel/*.whl`; the
  wheel and the module's map uploaded as `wheel-<place>-<run_id>`.
- Changes: `sq_licence_facts` on Linux places the lock's sysroot and runtime
  (`tools/.pixi/envs/default/...`) as `THIRD_PARTY.md`'s rows name them
  (`*/libstdc++.a`, `*/crti.o`), and copies the module's map into the facts
  folder as `_duckdb.map`, which `_licences._static_problems` reads.

- [ ] **Step 1: Write the failing tests**: in `test__manylinux.py`,
  `test_a_tried_wheel_is_not_repaired` (the stand-in docker of the file's
  `scene` sees `auditwheel show` and the trial, never `auditwheel repair`;
  the wheel's bytes unchanged), `test_tried_refuses_a_linux_tag` (a
  `linux_x86_64` wheel → `Fix:`),
  `test_tried_refuses_what_show_does_not_name` (a stand-in `auditwheel
  show` that names `manylinux_2_34_x86_64`, one that names an external
  `libgomp.so.1`, one that exits 1, and one that prints nothing: each
  refused). In
  `engine/wheel/wheel_test.py`, its Linux arm calls the two findings; step
  5's break proves it on the real wheel.
- [ ] **Step 2: Run** `just test local python` → the three fail (no
  `--tried`).
- [ ] **Step 3: Write `--tried`, the tag, the Linux checks, the facts' map
  and places, and the workflow's steps.** Run `just test local python` and,
  on this Mac, `tools/bin/bazel test //engine/wheel:all
  //tests/validation:test__licences` → pass, macOS unchanged.
- [ ] **Step 4 [GitHub]: Run** both places with the default inputs
  (`wheel=true`). Expected: `//engine/wheel:all` and `test__licences` pass,
  the trial passes on 3.12, 3.13 and 3.14, `auditwheel show` names
  `manylinux_2_28_<arch>`. A place of the facts in no row is brought to the
  main session, which writes the row only after reading the licence. Then
  `gh workflow run wheels.yml --ref bazel-part-4 -f place=<place>` once a
  place, and the two wheels set side by side
  (`gh run download` of `release-<place>` and `wheel-<place>-<run>`):
  `unzip -l`, the `dist-info` texts, `cmp` on every member; each difference
  explained for task 9, as part 3 did on macOS.
- [ ] **Step 5: Break on purpose [GitHub]**: the platform tag
  `manylinux_2_34_x86_64` → `wheel_test` fails on the tag findings; the
  map left out of the facts → `test__licences` fails, "missing, so what the
  linker took by itself cannot be checked"; `--tried` made to skip
  `auditwheel show`'s tag check, then on this Mac
  `test_tried_refuses_what_show_does_not_name` fails. Put all back.
- [ ] **Step 6: Commit**: `build: the manylinux wheel by Bazel, tried in the
  image (#106)`.

### Task 9: The pass mark, the measurements, and the pages

**Files:**

- Modify: `docs/plans/2026-12-03-bazel.md` ("Part 4, as built", "Measured",
  the tick, "Waiting on Tomas", what parts 5 and 7 inherit),
  `docs/specs/bazel.md` (§6.6: the Linux wheel's tag and its trial; §6.11:
  the runner's caches; §8's row 4 is not edited: the changed mark waits on
  his ruling, written under "Waiting on Tomas"),
  `docs/architecture/stores.md` (the entry's size, measured),
  `docs/architecture/setup.md` (running Bazel on Linux: `bazel.yml`),
  `docs/architecture/testing.md` (the Linux tier under Bazel), `HANDOFF.md`
  (by the main session)

**Interfaces:**

- Consumes: every target and the workflow of tasks 1 to 8.

- [ ] **Step 1 [GitHub]: Both green.** On the branch's last code commit, one
  dispatch a place with the default inputs. Both pass: the by-change tier of
  `//engine/... //tests/...`, `//engine/wheel:all`, `test__licences`, the
  image's trial. Write each run's minutes, its count of tests passed and
  cached (`just runner bazel tested`), and the entry's size.
- [ ] **Step 2 [GitHub]: A second run with nothing changed runs no test but
  the `external` ones.** The same dispatch again on each place, after the
  first's save. Its build events downloaded (`gh run download <id> -n
  bazel-<place>-<id> -D <scratch>`), then on this Mac, for `bep.json` and
  `bep-wheel.json` each, `uv run --no-project python -m validation._bazel_runs
  ran <scratch>/bep.json --only //tests/engine:test_raw_layer
  //tests/checks:test_tools_by_path //tests/docs:test_links
  //tests/githooks:test_commit_msg //tests/githooks:test_pre_commit
  //tests/githooks:test_pre_merge_commit` → exit 0 (the wheel's file with
  the same list, so `wheel_test` and `installed_test` rerunning fails it);
  the log's `INFO: <n> processes: ...` line counts no more `linux-sandbox`
  and `local` processes than the six tests' own, so no `SqDuckdbStep`,
  `SqOpenblasStep`, `CppCompile` or `CppLink` ran; `changed=false`. Write
  the minutes, the restore's and the six tests' time. If a test outside the six
  ran, the mark is missed: stop, and write what was found under "Waiting on
  Tomas".
- [ ] **Step 3: The lists beside macOS's**: the Linux `tested` lists set
  beside this Mac's `tools/bin/bazel test --test_tag_filters=-full
  //engine/... //tests/...`: every target that runs on macOS runs on Linux
  but those incompatible by design (Apple's toolchain's, the `--config=llvm`
  tests, `debug_map_test`), and every Linux-only one is named. Write both
  lists' differences, each with its reason.
- [ ] **Step 4: The old commands still judge**: `just check local all`,
  `just test local python`, `just test local engine`, `just test local sql`,
  `tools/bin/bazel test --test_tag_filters=-full //engine/... //tests/...` on
  this Mac → pass. Name each in the report.
- [ ] **Step 5: Write the pages**: "Part 4, as built" with each departure from
  this plan and its reason, and the tick; "Measured" (the runs, their ids,
  minutes, the caches' sizes, the step cold and warm on each runner, the
  module and the wheel beside today's, the copies' folder and time, task 3's
  cause of the wheel tests' rerun); under "Waiting on Tomas": the pass mark's
  reading, the wheel without auditwheel's repair, the clean in every run,
  the sandbox's `sysctl` if it was needed, uv's pinned version, the Linux
  `skips_on` list; under "What each later part must settle": part 5 (3.13 and
  3.14 and the release flavour on Linux, tsan and lsan there, the full
  tier's command on the runner), part 7 (the old workflows onto `bazel.yml`,
  `_remote.py` and `just test linux` on Bazel, the `today` job deleted with
  CMake, the six `external` tests narrowed if he wants the mark as written,
  `test_actions.py` rewritten).
- [ ] **Step 6: Commit**: `docs: part 4 of the move to Bazel, measured
  (#106)`.

Then the main session: a fresh reviewer over the whole branch; Tomas asked
once for `just verify local` before the merge, with its cost (17 minutes);
the merge waits for his word; this plan archived in the work's last
commit; the branch's GitHub caches left to `clean.yml`, whose week-unread
rule removes them.

If a place cannot be made green by a declared input, a toolchain's Linux
branch or a listed skip, or the second run reruns a test outside the six and
no input explains it, part 4's pass mark is missed: stop, and write what was
found under "Waiting on Tomas" in the index plan.
