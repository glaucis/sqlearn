---
type: task
tags: [build-loop, bazel, caching, ci, github-actions, duckdb, vm, hooks]
summary: "Index plan for the seven-part build-loop effort: one shared cache folder, cacheable tests, Linux arm64 and Windows arm64 VMs, DuckDB under Bazel, `just loop` with hooks, and GitHub by-change runs, with measured results per part."
related: [docs/specs/archived/build-loop.md, docs/workflows/16-proposed-day-to-day.drawio, docs/plans/archived/2026-12-10-build-loop-part-1-the-cache-folder.md, docs/plans/archived/2026-12-10-build-loop-part-2-the-never-cached-tests.md, docs/plans/archived/2026-12-10-build-loop-part-3-linux-arm64.md, docs/plans/archived/2026-12-11-build-loop-part-4-windows-arm64.md, docs/plans/archived/2026-12-11-build-loop-part-5-duckdb-in-bazel.md, docs/plans/archived/2026-12-12-build-loop-part-6-loop-and-hooks.md, docs/plans/archived/2026-12-12-build-loop-part-7-github.md, docs/architecture/stores.md, docs/architecture/setup.md, CLAUDE.md]
mdindex: [type=0ebb42, tags=c3319c, summary=5b4159, related=58c1eb, qmd=5fb24f]
qmd: {metadata: {type: task, tags: [build-loop, bazel, caching, ci, github-actions, duckdb, vm, hooks], archived: true}}
---

# The build loop and its caches: the index plan

> **For agentic workers:** this is an index. Each part has a plan of its own,
> carried out with superpowers:subagent-driven-development. A part's plan is
> written by the main session when the part before it is done, from what that
> part found. Tick a part here in the commit that finishes it.

**Goal:** a change costs what the change touches, not the project's size: one
cache folder for every checkout, DuckDB cached by Bazel, every check run once
per content, the loop on macOS, Linux arm64 and Windows arm64 before any push,
and GitHub by change on each push.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md),
approved by Tomas on 2026-12-10. Diagram of the decided flow:
[16-proposed-day-to-day.drawio](../../workflows/16-proposed-day-to-day.drawio).

## Global constraints

Every part's tasks hold these, from the spec and `CLAUDE.md`:

- Every task runs through `just`; Python through `uv` alone; British English in
  prose, American spelling in identifiers.
- Every cache and build folder has an owner, a bound and a cleaner on
  `docs/architecture/stores.md`, in the commit that creates or moves it (ADR
  0082).
- Nothing needs the network but the pinned fetches; every download (Apple's
  `container`, an Ubuntu image, a Windows tool) on Tomas's word first.
- Timings: one standing go-ahead for this plan's build and test commands,
  cold and warm, each place, the machine's load recorded (spec, "Three rules
  for the plan"). No other benchmark.
- "Kept only if faster" applies to tuning choices; a decided item stays unless
  slower both cold and warm, and is then brought to Tomas.
- Windows is held to exactly what GitHub's Windows runs today, its known gaps
  kept (#89 is their place).
- Pushes and GitHub runs only on Tomas's word, asked once with what they start.
- DuckDB keeps its own flags on each place; sqlearn's own code keeps none of
  `-march` (ADR 0062).
- The Mac has 16 GB and 8 cores: one VM at a time, 8 GB and 6 cores each.

## How the parts are run

- One part at a time, on a branch of this checkout named
  `build-loop-part-<n>`; the main session merges it into `main` when its pass
  mark is met and a fresh reviewer has passed it.
- Each task: the failing test first, the code, the tests of what it touches, a
  fresh reviewer, the commit, with `CLAUDE.md`'s checks.
- **A missed pass mark stops the part**: what was found goes under "Waiting on
  Tomas" below and in `HANDOFF.md`, and he is asked.
- Every number measured goes under "Measured", with its date and the load.

## The order, and why it differs from the spec's list

The cache folder first: every later part writes into it. The never-cached
tests second: the largest saving of all (about 40 s to 5 s a run) needs no VM.
The two VMs before DuckDB: DuckDB under Bazel must be proved on all three
local systems, which needs them. The loop and its hooks after the VMs it
drives. GitHub last: it waits on the budget's raise.

## The parts

| | Part | Plan | Pass mark | State |
| --- | --- | --- | --- | --- |
| [x] | 1 The cache folder: `sqlearn_cache` beside the main checkout, `SQ_CACHE`, Bazel, uv and pixi in it, the cleaner | [part 1](2026-12-10-build-loop-part-1-the-cache-folder.md) | every checkout and worktree uses one `sqlearn_cache`; a new worktree's `just test local engine` compiles nothing; `just verify local` warm no slower than before the move; nothing of sqlearn's left in `~/.cache/sqlearn` on the Mac; every folder of it on the stores page with its bound and cleaner | built and merged; the old `~/.cache/sqlearn` removed on Tomas's word (2026-12-10); `~/.cache/uv` and `~/Library/Caches/rattler` are every project's, and stay |
| [x] | 2 The never-cached tests made cacheable, `pins_test` to push time, `sandbox_test` on Linux alone; the slow tooling tests sharded | [part 2](2026-12-10-build-loop-part-2-the-never-cached-tests.md) | `just verify local` with nothing changed under 10 s, measured; each `external` test reruns when a file it reads changes and not otherwise (a planted edit each); the sharded files' wall time measured against today's | built and merged 2026-12-10: `just verify local` with nothing changed a median 9.4 s (load 19 to 23); every planted edit reran what reads it; the four slow tooling tests 56.5 s to 34.0 s; the sweep passed with no missed rerun (2026-12-10) |
| [x] | 3 Linux arm64 on the Mac: Apple's `container` tried and timed, Lima if it stumbles; Ubuntu 24.04 pinned; `just` drives it | [part 3](2026-12-10-build-loop-part-3-linux-arm64.md) | `just test linux-vm engine python sql` passes in the VM on the tree; an incremental rebuild in it timed; the machine stopped returns its memory | built, not merged (2026-12-11): `just test linux-vm engine python sql` passes in the machine, 27 s on a new image and 19 s warm (the first cold run, 541 s, failed two targets for want of `unzip`, `cc` and `cmake`, since in the image); one line of `error.cpp` 21 s; the VM's 2.8 to 4.4 GB back after each stop |
| [x] | 4 Windows arm64 in Parallels: a Dev Drive, headless, SSH, the trimming scripted | [part 4](2026-12-11-build-loop-part-4-windows-arm64.md) | GitHub's Windows selection passes in the VM, its known gaps as today; resumed, run and suspended by `just` | built on `build-loop-part-4` (not merged): pass mark met 2026-12-11, `just test windows-vm engine python sql` 155 passed, 29 min 7 s cold, 53.5 s warm under load 16.6 and 43 s under load 6.7; one line of `error.cpp` 23 s; resume 4.1 s; see "Measured", part 4 |
| [x] | 5 DuckDB built by Bazel: unity per folder, its own flags, ccache gone, the version-bump check | [part 5](2026-12-11-build-loop-part-5-duckdb-in-bazel.md) | the module passes the SQL tests, the Python tests and the validations on macOS, Linux arm64 and Windows arm64; an edit to a former input of DuckDB's step rebuilds nothing of DuckDB; cold and warm timed against the CMake step; the check fails on a planted difference; no ccache store left | built on `build-loop-part-5` (not merged): pass mark met 2026-12-12, the SQL, Python and engine tests on macOS and Linux arm64, engine and Python on Windows arm64 (decision 1); a comment edit in the pins, `flags.bzl` and `src/sqlearn` ran no DuckDB action; the module cold 228 s on the Mac against the step's 6.5 min, Windows 20 min 12 s against 29 min 7 s, warm 2.6 to 25 s; the version-bump check names each planted difference; ccache and its stores gone; ADR 0093; see "Measured", part 5 |
| [x] | 6 `just loop`, the record of passes, the pre-commit hook trusting it, the new pre-push hook | [part 6](2026-12-12-build-loop-part-6-loop-and-hooks.md) | the loop runs the stages of diagram 16 in order and stops at the first failure; a commit of passed content checks nothing again; a push is refused until macOS, Linux arm64 and Windows arm64 passed its content | built 2026-12-12 on `build-loop-part-6` (tasks 1 to 8, `037d9ac` to the closing commit, ADR 0094), **met, every line** ("Measured", part 6, the pass mark): a C++ test failure planted in stage 4 stopped the loop there in 14.4 s, no machine started, nothing recorded; the task's own commit, its content passed by `just loop` on all three, ran the secrets scan alone; a push of an unrecorded tip to a scratch remote was refused naming macOS, Linux arm64 and Windows arm64, and the closing commit's tip, recorded on all three, was accepted with `pins_test` run (task 8's report). Warm 92 s end to end, 267 s after one live line of core's `error.cpp` |
| [x] | 7 GitHub: `bazel.yml` on each push, five places by change; the full tier, the wheel and manylinux before a release and weekly; the cleaner's new rules; the prune gone | [part 7](2026-12-12-build-loop-part-7-github.md), written 2026-12-12 | a push runs the five places by change in parallel; warm, each place's time measured against 2026-12-08's; `main`'s entries kept past 7 days; a full-tier run after a by-change one stays warm | built 2026-12-12 on `build-loop-part-7` (`60b7fd5` to the closing commit, ADR 0095), pushed and run on GitHub on Tomas's word: five places by change in parallel on every push (Linux x64 6.8 to 7.0 minutes warm against 10 on 2026-12-08); the weekly full tier on five, warm, and a by-change push after it restoring its entries (744 of 838 tests cached on Linux); `main`'s entries kept for good by the cleaner's rule and its tests (the calendar has not yet shown 7 days); the first runs found three gaps of parts 1 to 6, fixed ("Measured", part 7) |

## Measured

- **The locked tools outside the checkout (part 1, task 4, 2026-12-10): not
  possible, so they stay.** pixi 0.85.0's `detached-environments` (docs:
  prefix-dev/pixi, `reference/pixi_configuration.md`) is a `config.toml`
  setting, boolean or a path; no variable or flag sets it (the binary's
  variables are `PIXI_CACHE_*_DIR`, `PIXI_NO_CONFIG`, `PIXI_HOME`, and the
  `--config-file` flag names a global config file, which would hold the
  setting). The environment goes to `<path>/NAME-HASH_OF_ORIGINAL_PATH/`, so
  each checkout and worktree still gets its own copy. Condition (a) fails:
  `fetch.sh` sets `PIXI_NO_CONFIG` and refuses a `config.toml`, and the
  setting needs a config file. Condition (b) fails: `llvm_root` and
  `@sq_locked_llvm` would see the compiler at another absolute path, so every
  C++ action, DuckDB's step included, would miss the cache and rebuild cold.
  Sharing is not gained either, the folder being per path. Nothing was
  installed or downloaded. Pixi's package cache is already shared
  (`<root>/pixi`), so a worktree's fetch links, not downloads.

- **The cache root's move (part 1, task 7, 2026-12-10, this Mac).**
  - Before, on `main`'s tree (`65c1bea`), 09:15: `just verify local` with
    nothing changed 29.5, 31.9 and 39.2 s, median 31.9 s, load 6.5 to 8.8 (the
    Claude app). The first run had failed on `pins_test`: two Finder
    `.DS_Store` files in `engine/third_party/openblas`, removed.
  - The root was filled by APFS clones (`cp -c -R`) of the old stores, so
    nothing compiled again: `bazel-disk` 24 s, `bazel-repo` 17 s, both ccaches;
    then uv's (4.7 GB) and pixi's (2.0 GB) caches, so nothing downloaded.
  - After, on `9b798f1`: 72.6, 43.6 and 41.2 s, median 43.6 s, at load 21 to 32
    (Spotlight indexing the new, visible root, and agents) against before's
    6.5 to 8.8: not comparable. Retaken at load 11 to 13, on the commit with
    the checks fixed: 32.3 s median, against 31.9 s: no slower. `just test
    local engine`: 2 ran, 470 cached, nothing recompiled.
  - A new worktree (`.claude/worktrees/loop-check`, load 4.4): `bash
    tools/fetch.sh` 2 s, the tools from pixi's cache, nothing downloaded;
    `just test local engine` 37 s, rc 0, 1,370 disk-cache hits, no compile (11
    ran sandboxed, the 7 `external` tests among them), its own output base in
    the shared root.
  - DuckDB's step reran once after the ccache's path moved, about 6.5 minutes,
    its ccache missing all 470 compiles (the new output base's absolute paths
    in the keys).
  - Spotlight: load 17 to 31 while it indexed about 32 GB of the root, which
    `~/.cache` had hidden from it.

- **Part 2, the never-cached tests (task 8, 2026-12-10, this Mac).**
  - Nothing changed, `just verify local` after a warm run: 10.59, 10.37 and
    11.94 s, median 10.59 s, load 8.8, 11.4 and 12.8 (the 15-minute averages
    12 to 13: the machine was busy throughout, so the numbers are heavy).
    **The 10 s mark is missed**, by 0.6 s. The time is not tests: Bazel's own
    run 7.2 s (analysis of 31,575 targets, 10,204 action-cache hits), and `check
    commits` 9.8 s, beside it, a Python hygiene check that is not a Bazel
    target. Two tests rerun every time, `//:checks_cover_test` and
    `//engine/bazel/tests:cmake_files_test`, 1.2 s and 0.3 s. Against the 41.6 s
    baseline it is a quarter.
  - After `check commits` linted its commits in parallel (`85abcb1`, one
    commitlint a commit, a thread pool the CPU count wide; the choice between
    caching it by head and accepting 11 s is gone with it): `check commits`
    5.9 to 6.3 s against 9.8 to 11.3 s; `just verify local` with nothing
    changed 11.5, 12.4 and 12.2 s, median 12.2 s, at load 33 to 38, Spotlight's
    `mds_stores` the busiest process again (149 % CPU). **The 10 s mark is not
    met under that load.**
  - On a22b40d, after the review's fixes, at load 19.7 to 23.5: 9.5, 9.4 and 9.3
    s end to end, a median 9.4 s (`check commits` 3.1 to 3.3 s, Bazel's run 5.4
    to 6.0 s): **the 10 s mark is met.**
  - `just verify local sweep` on `0785c8d`, on his word, 2026-12-10 19:49 to
    20:19: passed, 29 minutes (1,761 s) at load 3 to 17, every full-tier row
    green (dev 1,107 tests, release 528, llvm-dev 485, the sanitizers, fuzzing,
    mutation, both coverages), and no missed rerun named.
  - Planted edits, each undone (`verify local`, rerun tests besides
    `checks_cover_test`, `cmake_files_test` and `test_no_linux_gcc`, which
    always rerun or declare `//:checked_files`): a hook line in
    `.githooks/pre-commit`: `test_pre_commit`, `test_pre_commit_secrets`,
    `test_pre_merge_commit`, `test_pre_push` and also `test_commit_msg` and
    `test_tools_by_path` (they declare `//:githooks`), `test_commands`, the
    spelling of `.githooks`; 32.6 s. `commitlint.config.mjs`: `test_commit_msg`,
    `test_tools_by_path`, `test__hygiene`; 30.7 s. A Markdown file
    (`docs/agents/domain.md`): `test_links`, `//:docs_test`, the three
    format, lint and spelling tests of that folder; 33.8 s. A C++ comment
    (`engine/src/raw/demangle.cpp`): `test_raw_layer` reran, `test_links` did
    not; the folder's format, spelling, includes and tidy and `layering_test`
    too, no compile of DuckDB; 67.4 s. A new test file with its BUILD entry:
    `test__bazel_real` reran (`test_links`, `typing_test` too), its own target
    failed as an empty file does; 29.3 s. A BUILD comment in
    `tests/validation`: `test__bazel_real` reran, with that package's format,
    lint and spelling; 25.4 s. An edit touching none (`old_python/README.md`):
    only the two `external` tests ran; 8.8 s. The hooks' tests, `test_links`
    and `test__bazel_real` stayed cached on it.
  - The slow tooling tests (task 7, load 3 to 6): `test__command` 55 s,
    `test___main__` 3 s, `test__bench` 24 s, `test__profile` 13 s; the four
    labels 56.5 s before sharding, 34.0 s after.

- **Part 3, the Linux machine's probe (task 2, 2026-12-10, this Mac).** A
  throwaway machine of `container` 1.7.1, Ubuntu 24.04 by digest, `--cpus 6
  --memory 8g`, the checkout bind-mounted at its own path, six volumes over
  `tools/.pixi`, `tools/.pixi-bin`, `tools/bin`, `.venv`, `build` and at
  `/opt/sqlearn_cache`; every command run as a user of uid 501. Scripts and
  logs stayed outside the repository; the machine and its volumes are
  removed. **The decision: `container`, not Lima**: every question has an
  answer, and one changed line rebuilds and tests in under 10 s, against 5.5
  to 9.8 minutes for GitHub's `linux-arm64` by change.
  - Q1, the overlays: yes. `mount` in the machine shows each volume as its own
    ext4 inside the virtiofs mount. After the whole probe, `ls -la` of the five
    folders on the Mac, the `bazel-*` links, `.bazelrc.cache`'s SHA-256 and
    modification time, and `git status --ignored` were the same as before;
    only `tools/`' own modification time moved (`fetch.sh`'s passing work
    folder and lock). But `tools/bin` cannot be a volume: `fetch.sh` puts
    `bin/` in place with `mv`, refused on a mount point ("Device or resource
    busy"). Its content is the same on both systems (relative links and the
    wrapper script), so the machine can share the Mac's.
  - Q2, owners: virtiofs shows each shared file as owned by whoever looks it
    up, for about a second: after a `stat` as root, a `git` command as uid 501
    was refused ("detected dubious ownership"); a second later it passed. So
    every command runs as uid 501, never root, with `safe.directory` for the
    checkout in the machine's `/etc/gitconfig` as a guard. The volumes come
    owned by root with a `lost+found`: given to uid 501 at creation, the
    `lost+found` removed. A file the machine writes in the checkout shows on
    the Mac as `tomas staff`. `.venv` is ignored only by the `.gitignore` uv
    writes inside it, which the empty volume hides.
  - Q3, Bazel's `linux-sandbox`: not by default. `container` masks parts of
    `/proc`, so a new `/proc` in a user namespace is refused ("mount /proc":
    Operation not permitted) and Bazel registers no `linux-sandbox`. Created
    with `--masked-path NONE --read-only-path NONE` (experimental in 1.7.1),
    `//engine/bazel/tests:sandbox_test` passes (2 `linux-sandbox` processes).
  - Q4, the machine's own Bazel settings: with `SQ_CACHE=/opt/sqlearn_cache`,
    the wrapper's `bazel_cache_rc.sh` would rewrite the shared
    `.bazelrc.cache` with the machine's paths (shown on a copy: 296 bytes
    became 204, its time moved), which would restart the Mac's server. Both a
    startup `--bazelrc=<file>` and the machine's home `~/.bazelrc` are read
    after the workspace's `.bazelrc` and override its cache lines
    (`--announce_rc`; `bazel info output_base` gave
    `/opt/sqlearn_cache/bazel/...`), but the wrapper still writes first. What
    worked with no change of code: the machine's cache root at the Mac's own
    path, `/Users/tomas/coding/glaucis/sqlearn_cache`, a link to the volume at
    `/opt/sqlearn_cache`, with `SQ_CACHE` unset, so the wrapper's text is the
    Mac's byte for byte and it writes nothing; and the home `~/.bazelrc`'s one
    line, `common --experimental_convenience_symlinks=ignore`, so no
    `bazel-*` link is made or moved in the checkout.
  - Q5, the times: a cold `just test local engine` (load 3.6) 138.6 s end to
    end, Bazel 131.6 s, 2,945 processes, 1,097 of them sandboxed; 23 tests
    failed for want of `python3` in the image, and with it installed the rerun
    passed in 26.2 s (346 pass, 173 incompatible). One changed line of
    `engine/src/core/error.cpp` (load 6.6 to 6.8): 9.3 and 9.5 s, 11 tests
    ran; nothing changed 1.7 s; the first run after `container stop` and
    `start` 13.7 s (a new Bazel server; the start itself 0.8 s). Reading 319 MB
    in 19,879 files (`engine/duckdb-python`, `tar` to a pipe, warm): 2.9 to
    3.0 s from the shared folder, 0.18 to 0.22 s from the machine's disk.
  - Q6, memory: the VM's process held 2.7 GB idle, 3.4 to 4.3 GB during the
    build, 3.8 GB with Bazel's server up after it; the Mac's free memory
    (`memory_pressure`) went from 52 % to 34 %. After `container stop` the
    process was gone and free memory 58 % (5.6 GB unused, `top`).
  - What the image needs beyond Ubuntu's: git, curl, ca-certificates and
    python3 from apt; uv 0.13.13 and just 1.59.0, the versions `bazel.yml`
    names, from their GitHub releases with their checksums. The machine's root
    file system lasts across `stop` and `start` (uv's Python, 90 MB, lay in the
    home); the cache volume held `bazel` 0.9 GB, `bazel-disk` 1.1 GB,
    `bazel-repo` 1.4 GB, `pixi` 1.8 GB, and `tools/.pixi` 1.8 GB.

- **Part 3, the Linux machine measured (task 7, 2026-12-11, this Mac).** The
  machine as `just` makes it (`validation/_linux_vm.py`): image
  `sqlearn-linux:697159f2bba0` (built in task 3, kept), 6 cores, 8 GB. Before
  the cold run the machine and its four unlabelled volumes of 2026-12-10 were
  removed (`container rm`, `container volume delete`); the cache volume
  `sqlearn-linux-cache` was kept, warm from tasks 2 to 6.
  - Cold, from no machine (load 8.2 before, 8.7 after):
    `just test linux-vm engine python sql` 541.0 s end to end, exit 1. It made
    the four volumes (now labelled with the checkout), fetched the locked
    tools for linux-aarch64 (Bazel 9.3.3's Linux binary, pixi's environment)
    and uv's Python 3.12.16 (28.1 MiB, into the cache volume's `uv-python`),
    then one Bazel run of 518.6 s, DuckDB's CMake step built afresh in it:
    engine passed (7 ran, 339 cached, 173 incompatible), sql passed (11 ran),
    python failed 2 of 60. With an empty cache, the figure is the probe's
    (above): a cold `just test local engine` 138.6 s, and task 3's image
    build 509 s; not measured again, as the cache volume's name is fixed.
  - The two failures, both what the image lacks against GitHub's
    `ubuntu-24.04-arm` (which has them, and where `bazel.yml`'s
    `linux-arm64` was green at `6e27a64`), not a Linux difference:
    `//tests/checks:test_workflows`, three cases of
    `test_a_stamped_wheel_says_its_version_in_its_name_and_metadata` exit 127,
    `unzip` not found in `bazel.yml`'s step; `//tests/engine:test_extension`,
    two cases skipped "no cc or cmake to build the test extension", which its
    target does not allow. Fixed below.
  - Warm, at once after (load 7.4 to 6.1): 24.2 s end to end, Bazel 21.7 s;
    the same two failures, engine 2 ran, sql all cached.
  - One changed line of `engine/src/core/error.cpp` (line 31's string), then
    `just test linux-vm engine` (load 5.7 to 6.5): 21.3 s end to end, Bazel
    19.3 s, 11 tests ran, exit 0; the line put back, `git status` clean of it.
    The probe's 9.3 s was inside a running machine with its Bazel server up;
    every `just` run starts the machine and a new server.
  - Memory: the VM's process (`com.apple.Virtualization.VirtualMachine`) held
    2.8 to 4.4 GB during the warm run; every `container` process together
    peaked at 6.0 GB during the cold build. After each stop the process was
    gone; the Mac's free memory (`memory_pressure`) 71 % before the cold run,
    62 % after it, 46 % just after the warm run's stop and 61 % half a minute
    later.
  - The image's missing tools, on the controller's ruling: `unzip` and
    `build-essential` (gcc, g++, make, libc6-dev) from the pinned snapshot;
    `cmake` not added, the locked tools' serving `test_extension`. First in
    the verified apt step: that build failed after 1,629 s, its five
    5-minute tries all out of time (load 7.6 to 2.5): the snapshot service
    gave the build about 100 kB/s (the Mac's own `curl` 433 kB/s), and the
    packages are about 70 MB. Then in a step of their own after it, the
    update once and each install try given 15 minutes: built in 421 s on the
    first try (load 2.9 to 3.0), the two earlier steps cached; image
    `sqlearn-linux:3d9e6cad13af`.
  - On it (load 2.9 to 4.2): `just test linux-vm engine python sql` 27.2 s
    end to end, exit 0, Bazel 23.6 s; the machine made again for the new
    image ("made for another checkout", the message's words), its volumes
    kept; python 6 ran, 54 cached, `test_workflows` and `test_extension`
    passed; engine 2 ran, 344 cached; sql all cached. Warm at once after
    (load 3.7 to 3.8): 19.2 s, exit 0, Bazel 17.1 s, python and sql all
    cached. **The pass mark is met.** The VM held 0.9 to 4.0 GB during the
    first; after the stop its process was gone and free memory 41 % at once,
    53 % then 61 % within a minute (73 % before).
- **Part 4, the Windows machine's probe and first runs (task 2 and task 7's
  steps 1 to 3, 2026-12-11, this Mac).** The VM "Windows 11" as set up
  (`docs/architecture/setup.md`, "The Windows machine"), driven from a
  terminal session over SSH: `ssh -i ~/.config/sqlearn/windows_vm_key -o
  UserKnownHostsFile=~/.config/sqlearn/known_hosts -o IdentitiesOnly=yes
  tomas@10.211.55.5 "<command>"`. A session of the Claude app could not reach
  the VM ("No route to host", macOS's Local Network permission); a terminal
  session can.
  - Question 1, SSH. **Exit codes come back**: `exit 0`, `exit 3` and
    `cmd /c exit 42` gave 0, 3 and 42; an unknown program 1, with cmd's message.
    **Output streams**: four lines a second apart (`for /L ... ping -n 2`)
    arrived at 0.2, 1.3, 2.3 and 3.3 s. The shell is `cmd.exe`
    (`C:\WINDOWS\system32\cmd.exe`), in `C:\Users\tomas`.
    **Ctrl-C on the Mac ends ssh, not the command**: SIGINT to `ssh` (sent from
    Python; a background job of a script ignores SIGINT, so a first try proved
    nothing) ended it at once with 255, and `ping -n 120` ran on in Windows; so
    did a `just` recipe's whole tree (`just.exe`, `bash.exe`, `PING.EXE`).
    `taskkill /F /T /IM just.exe` ended that tree (four "SUCCESS" lines, code
    0) and gives 128 when none runs, as `_ended` expects; a program started
    without `just` is not ended by it. **SSH answers 4.1 s after `prlctl
    resume`** (the command 3.4 s, port 22 at 3.5 s) and **14.0 s after a cold
    `prlctl start`** (port 22 at 12.8 s); `prlctl stop` took 4.5 s. The
    address is `prlctl list -i`'s, `10.211.55.5` throughout. One `ssh` started
    while the machine resumed hung for 20 minutes (a probe's of this
    session, given no timeout); `_answers` gives such a probe 30 s.
  - Question 2, the carry. The clone was made by hand, empty, as
    `validation/_windows_vm.py` expects: `ssh ... "mkdir D:\src 2>nul & git
    init --quiet D:\src\sqlearn"`. The first push failed: git names the
    clone as `git-receive-pack 'D:/src/sqlearn'`, and `cmd.exe` passes the
    single quotes on as part of the path ("''D:/src/sqlearn'' does not appear
    to be a git repository"). Fixed in `b97afdd`: the push runs
    `--receive-pack='"C:/Program Files/Git/bin/bash.exe" -c "eval git
    receive-pack $0"'`, Git's bash taking the quotes off (`git ls-remote` with
    the same `--upload-pack` answered 0 first). The first carry sent the whole
    history and cloned the six submodules from their upstreams (shallow, as
    `.gitmodules` says); that first run took 353 s to its failure below,
    with the fetch and uv's Python 3.12.16 (20.4 MiB). Since: the snapshot
    0.14 to 0.23 s, the carry 4.4 s for one changed line or none (the push
    and the clone's four ssh commands), timed with the module's own
    `snapshot` and `carry`.
  - Question 3, what Windows needs. Task 1's installs were short of three,
    each found by a run and installed on Tomas's word: Visual Studio's C++
    CMake tools (`Microsoft.VisualStudio.Component.VC.CMake.Project`, 0.4
    minutes, 50 MB: cmake 4.3.1-msvc1, Ninja 1.13.2), for DuckDB's step
    (DuckDB stays a CMake build that Bazel starts until part 5); ccache
    4.14.3 for arm64 (1,317,256 bytes, the pin of `just/tools.just`, 3.4 MB
    unpacked, on the user's `Path`); and its AddressSanitizer
    (`Microsoft.VisualStudio.Component.VC.ASAN`, 0.6 minutes, 999 MB), whose
    `clang_rt.asan_static_runtime_thunk-aarch64.lib` five dev test programs
    link. After the last, `@sq_msvc` still named no ASan runtime folder (the
    programs failed 127): it records the folder when fetched and was fetched
    before; `tools\bin\bazel fetch --config=dev --force --repo=@sq_msvc` in
    the clone fixed it. The repository does not watch for the DLL, so a
    component added later needs that fetch again. `BAZEL_SH`, the home
    `.bazelrc` with `D:/sqb`, `SQ_CACHE` and Git's bash first on the `PATH`
    come from the run itself, as built.
  - Question 4, the Dev Drive: ReFS, 137,371,844,608 bytes, trusted, Defender
    in its performance mode. Bazel's output root `D:/sqb`, the clone and the
    caches all fit (2.5 GB after these runs); junctions work there: Bazel's
    runfiles are a tree of links (`shell_test`'s own check passed).
  - Question 5, the times, each `just test windows-vm engine` from a
    suspended machine, resumed and suspended again by the run, the Mac's
    load before. Cold (load 2.9, the repository cache and Bazel's server
    left by the first run): 179 s end to end, Bazel 155 s, 1,399 processes;
    141 passed, 5 failed to link and `shell_test` failed. DuckDB's step is
    not among what `test engine` builds. After the ASan component (load 5.1):
    23 s, the five linked and failed 127; after the re-fetch (load 6.8): 45
    s, Bazel 17.4 s, 146 passed, `shell_test` failed. **Warm** (load 6.6):
    **18 s** end to end, Bazel 2.3 s, 2 tests ran. **One live line of
    `engine/src/core/error.cpp`** (line 18's `find_last_of("/\\")` written
    `"\\/"`), then the run (load 5.9): **23 s** end to end, Bazel 7.6 s,
    `core_test` and `raw_test` rebuilt and passed, 147 actions from the
    cache; the line put back, `git status` clean. Each ended with the machine
    suspended.
  - Question 6, the memory. Parallels' `prl_vm_app` (`footprint`): 4.3 GB
    (resident) just after a resume, 8.3 GB just after a cold start, 8.3 to
    8.4 GB through every run (peak 8,385 MB in the cold one); suspended,
    no `prl_vm_app` runs, and the suspend image on the Mac is 3.1 GB. The
    disk images: 34 GB and 4.6 GB.
  - **The pass mark is not met**:
    `//engine/bazel/toolchain/probe/windows:shell_test` fails in the machine on
    two lines, "SQ_OUTPUT_BASE is not set" and "the repository cache is '', not
    D:/sqlearn_cache/bazel-repo": `bazel.yml` sets `SQ_OUTPUT_BASE` and
    `SQ_REPOSITORY_CACHE` from `bazel info` before the tests, and a run in the
    machine sets neither. Setting them would not be enough: the test requires
    the output base under `C:/sqb`, the runner's, where the machine's is
    `D:/sqb` by design (ADR 0092). Fixed in `77f4bb8` (below): the run sets
    both from `bazel info`, and the test takes the root from
    `SQ_BAZEL_OUTPUT_ROOT` where it is set.
  - `just clean windows-vm` (load 6.2): 53 s, exit 0; it trimmed nothing
    and said so in no line; compaction skipped and said why ("it was
    suspended, and only a stopped machine's are", with its `Fix:` line). Its
    trim, `uv run --locked python -m validation._stores --trim-root`, runs
    outside `just`, so it made `D:\src\sqlearn\.venv` (118 packages, 412 MB)
    with uv's cache at `C:\Users\tomas\AppData\Local\uv\cache` (408 MB, on
    `C:`, uv warning it could not hardlink), not under `D:\sqlearn_cache`
    (fixed in `9dc675f`, below).
    After it: the clone 1,837 MB, `D:\sqlearn_cache` 1,001 MB (Bazel's disk
    cache 559 MB, its repository cache 442 MB), `D:\sqb` 656 MB.
  - Also fixed, the closing clean of every `just` command there:
    `validation/_stores.py` read `st_blocks`, which Windows' stat lacks
    (`AttributeError`, a traceback after the first run); a file there now
    counts its bytes (`442c8c4`). Then printed: taskkill's "ERROR: The
    process "just.exe" not found." at every run's start, harmless (quiet
    since `e73697c`).
- **Part 4, the pass mark, after the review's fixes (task 7's step 1,
  2026-12-11, this Mac, from a session of the Claude app, which now reaches
  the VM).** The fixes first: `just` runs in the machine under
  `tools/bazel_info_env.sh`, which sets `SQ_OUTPUT_BASE` and
  `SQ_REPOSITORY_CACHE` from `bazel info` in the same ssh command, and
  `shell_test` holds the output base to `SQ_BAZEL_OUTPUT_ROOT`'s root
  (`77f4bb8`); uv's cache on `D:` for every command there (`9dc675f`), the
  stray one on `C:` (427 MB by then) removed by hand; taskkill quiet when
  nothing ran (`e73697c`); a junction counted as itself by the stores' sizes
  (`62a1e96`); Git for Windows named once (`bef18bc`).
  - **`just test windows-vm engine python sql` passes**, from a suspended
    machine, resumed and suspended again by the run. Cold (the Mac's load
    6.1 before, 12 to 19 during, Parallels' `prl_vm_app` at about 530 % CPU,
    Defender's `MsMpEng` the machine's busiest process): **29 min 7 s** end to
    end, Bazel 1,706 s (critical path 1,503 s), 288 processes; 155 passed,
    425 skipped as incompatible, none failed. `python` 8 ran, 53 skipped;
    `engine` 7 ran, 140 cached, 372 skipped; `sql` left out by `just` itself
    ("not on Windows"), as on GitHub. The cold part is the module's first
    build here: DuckDB's step (`:step_msvc`) compiled all 459 files with no
    ccache hit (about 23 minutes, from 19:17:38), and, beside it, the copy of
    `//tests/engine:test_extension_tree` (DuckDB's extension kit, one `cp` a
    file in Git's x64 bash under emulation) ran about 22 minutes.
    **Warm** (load 16.6 before, the cold run's tail): **53.5 s** end to end,
    Bazel 20.4 s, 2 tests ran (`shell_test` and `cmake_files_test`, both
    always rerun), 153 cached. **Warm again, fairer** (load 6.72 before, 9.25
    after, the machine otherwise idle): **43.1 s** end to end, the same 2
    tests ran, 155 passed.
  - The known gaps, as GitHub has them: `test__tools.py` and
    `test_linalg_benchmark.py` are among the targets skipped as incompatible
    on Windows, so their two collection errors do not arise in a by-change run;
    `//engine/bazel/toolchain/tests:wrapper_test` is skipped as incompatible
    too; the rest of `engine/bazel/skipped_on_windows.txt` as skipped.
  - `shell_test` passed: the output base under `D:/sqb`, the repository cache
    `D:/sqlearn_cache/bazel-repo`, the disk cache there, the runfiles links.
  - The stores on the Mac re-read after (`du`): the disk images 34 GB and
    4.7 GB, the suspend image 3.1 GB. In the machine: uv's Python 3.12.16 in
    `C:\Users\tomas\AppData\Roaming\uv\python` (65 MB), the clone's
    `.venv` 432 MB, ccache's folder `C:\Users\tomas\.local\ccache` 3.5 MB.

- **Part 5, DuckDB built by Bazel (tasks 2 to 9, 2026-12-11 to 2026-12-12,
  this Mac).** The load is `uptime`'s one-minute average before each run (8
  cores); none of these ran on an idle machine. The CMake step's figures are
  those it had: 14 minutes on GitHub's Linux x64, 7 on Linux arm64, 15 on
  macOS; about 23 minutes in the Windows machine (part 4); 6.5 minutes on the
  Mac without ccache; 14 to 30 minutes a place after a comment edit in one of
  its inputs.
  - **Cold, measured during the part** (no cache was cleared again for task
    9). macOS: `@duckdb_python//:duckdb_core` 158 s (385 actions, critical path
    45.9 s; load 4.5 before, 28 after, task 2); the four extensions, httplib and
    the loadable objects about 70 s (task 3); the whole module in a fresh
    output base with no disk cache 228 s (929 actions, critical path 51 s; load
    23.9 to 19.5, task 4), against the step's 6.5 minutes; the sanitized DuckDB
    with its SQL tests 6 min 27 s (539 actions, critical path 177 s; load 6.4
    to 15.5, task 5); the first `just verify local` after ccache left the lock,
    every C++ action rebuilt, 8 min 12 s (load 15.6 to 19, task 8). Linux arm64
    in the machine: `just test linux-vm engine python sql` 385.7 s with DuckDB
    compiled afresh (load 7.8; it failed after the compile in the Python tests,
    fixed by the one archive of src/ and its third-party code), 292.4 s after
    the fix (load 17.4), and 9 min 16 s with every C++ action cold after the
    tools changed (task 8), against part 3's 541.0 s with the step cold.
    Windows arm64 in the machine: `just test windows-vm engine python` 979.4 s
    with DuckDB compiled by MSVC (load 6.3; it failed in the Python tests on
    `lib.exe`'s line length, fixed by a parameter file), 170.6 s after the fix
    (load 3.9), and 20 min 12 s with every C++ action cold after the tools
    changed (task 8), against part 4's 29 min 7 s, the step about 23 minutes of
    it.
  - **Warm** (task 9, 2026-12-12). macOS: `just build local module` 2.5 s
    (load 4.1), then `just test local engine python sql` 2.6 s (load 8.5, every
    test cached but one engine test). Linux arm64: `just test linux-vm engine
    python sql` 20.6 s (load 10.2; python and sql all cached, engine 2 ran).
    Windows arm64: `just test windows-vm engine python` 25.2 s (load 4.0); in
    the machine, `just build local module` 8.7 s and `just test local engine
    python` 14.5 s.
  - **One live line of a DuckDB source** (task 9: `extern const int
    sq_task9_probe; const int sq_task9_probe = 9;` appended to
    `src/common/types/date.cpp`, then put back, the submodule clean after).
    macOS: `just build local module` 10.9 s (one group compiled, src/'s archive
    and the module linked; load 10.2), then `just test local engine python sql`
    31.1 s (python 15 ran, sql 7 ran; load 11.2). The same line as a comment
    compiles the group alone, to an identical object, so nothing is linked:
    10.0 s, then 10.6 s with every test cached. Linux arm64: `just test
    linux-vm engine python sql` 52.0 s (45 sandboxed actions, python 16 and
    sql 7 ran; load 9.7). Windows arm64: the carry checks the submodules out at
    their pins, discarding an edit there, so the line was measured in the
    machine's clone over SSH: `just build local module` 46.5 s (the group under
    MSVC, the archive, the module's link), then `just test local engine
    python` 24.4 s (python 4 ran; load 4.7 to 6.5); the clone's build after the
    line was put back 7.7 s, from the caches. Through `just test windows-vm
    engine python`, a definition added to that group's wrapper in
    `duckdb_targets.bzl` instead took 145.4 s (load 4.5), about two minutes of
    it the copy of `//tests/engine:test_raw_layer_tree`, which any change to a
    Bazel file reruns there.
  - **An edit to a former input of the step rebuilds nothing of DuckDB**
    (task 9): a comment line each in `engine/cmake/pins.cmake`,
    `engine/bazel/flags.bzl` and `src/sqlearn/__init__.py`, then Bazel's build
    of `just build local module` with an execution log (load 4.2): 3.1 s, 12
    actions, none a compile, archive or link of DuckDB's: the nine headers and
    describe files written from the pins (each byte-identical, so nothing
    after them reran), the site's copy of the Python package, the extension's
    describe file and the build identity's header; `just build local module`
    after it ran nothing (0 processes). The three put back, the module built
    again from the caches. Before, the same edit reran the step: 14 to 30
    minutes a place. `test_an_unrelated_edit_rebuilds_nothing_of_duckdb`
    guards it on every place (470 DuckDB compiles on macOS).
  - **Against the CMake step**: faster cold on the Mac (the module 228 s
    against 6.5 minutes under far more load); Windows' two runs differ in
    what they ran (20 min 12 s for `engine python` after a change of the
    tools, against 29 min 7 s for the first-ever `engine python sql`, which
    also copied DuckDB's extension kit), so no like-for-like figure; about
    the same on Linux arm64 (the cold figures differ in what else they
    rebuilt), the same warm, and minutes less after a
    line of DuckDB or an edit outside it. Not slower both cold and warm
    anywhere, so the index plan's stop did not apply.
  - **Shared between checkouts**: none of DuckDB's compiles under the locked
    LLVM (Linux, and the sanitized DuckDB on macOS) shares its action key
    between two checkouts (0 of 32 sampled, task 6): the LLVM's `clang++` is a
    wrapper the checkout's lock writes, and its links carry the checkout's
    run path. Apple clang's DuckDB on macOS names no checkout
    (`runner_paths_test`). Left for Tomas (ADR 0093).

- **Part 6, `just loop` on all three (task 5, 2026-12-12, this Mac).** The
  load is `uptime`'s one-minute average before and after each run (8 cores);
  none ran on an idle machine. Each run is the whole `just loop`: the Mac's nine
  stages, then the Linux machine's six (started and stopped), then Windows'
  three (resumed and suspended), each platform recorded for the same tree.
  - **The first real run found a bug** (load 13.0 to 10.0): the Mac (194.2 s)
    and Linux (175.2 s) passed and were recorded, and Windows failed at once,
    `_loop` importing `_linux_vm`, whose lock needs `fcntl`, which Windows
    lacks. The loop said `not passed: windows-arm64` with its `Fix:` line and
    kept the two records, as decision 2 asks. Fixed before the measured runs
    (the machines' modules imported only where the Mac drives them,
    `test_the_loop_imports_where_fcntl_is_missing`); the run after the fix
    passed on all three in 707 s (load 4.1 to 11.1; the Python tests rerun
    everywhere, `_loop.py` having changed).
  - **Warm, nothing changed** (load 10.5 to 11.5): **92 s** end to end; macOS
    22.3 s (every stage from the caches, the slowest the rest of the tier 4.8
    s), Linux arm64 28.3 s (its compile stage 13.5 s, a new Bazel server in a
    machine just started loading 292 packages), Windows arm64 41.0 s (resume
    and carry included, its three stages 21.6 s).
  - **One live line of `engine/src/core/error.cpp`** (line 18's
    `find_last_of("/\\")` written `"\\/"`, as in part 4; put back after,
    `git status` clean of it; load 10.1 to 6.4): **267 s** end to end; macOS
    39.9 s (compile 5.9 s, 10 engine tests ran, 2 Python tests); Linux arm64
    46.2 s (2 engine tests ran, 7 SQL tests, 2 Python tests); Windows arm64
    180.0 s, of it the Python tests 146.0 s, 5 ran (the module's tests, each 3
    to 9 s); the rest most likely their test trees copied one file a process in
    Git's bash, as part 4 and part 5 found, not measured here.
  - **The pass mark** (task 8, 2026-12-12): `just loop` with a failing
    `CHECK` planted in `engine/tests/core/test_version.cpp` stopped at stage 4,
    the C++ tests (`//engine/src/core:core_test` failed, exit 3): macOS failed
    in 14.4 s (format 1.5 s, fast checks 0.8 s, compile 5.6 s, C++ tests 6.2
    s), the five stages after it not run, Linux arm64 and Windows arm64 not
    started (the Linux machine left stopped, Windows suspended), nothing
    recorded; the file put back from a copy, `git status` clean (load 3.4 to
    6.1). A push of an earlier tip of the branch (`4ef9603`, no record) to a
    scratch bare remote was refused in 0.4 s, naming its commit, its tree and
    `macos, linux-arm64, windows-arm64`, nothing pushed (load 3.6). The commit
    of this task, after `just loop` passed its content on all three, and the
    push of that tip: task 8's report.

- **Part 7, GitHub on each push (2026-12-12, on Tomas's word "Do those GitHub
  runs if needed").** Each push of `build-loop-part-7` came after `just loop`
  passed its tip on all three (the pre-push hook). Times are each place's
  `bazel` job, start to end; the Mac's load does not bear on them.
  - **First push** (`ca24166`, run 48954670247): macOS passed in 51 minutes
    (it restored `main`'s entry of 2026-12-08); Linux x64 and arm64 failed on
    two test files whose `just` created the cache root beside the checkout in
    Bazel's read-only sandbox, and Windows x64 and arm64 on part 6's two tests
    missing from the skip list: gaps of parts 1 to 6, which had never run on
    GitHub. Fixed (`312d085`, `8f5b321`).
  - **Second push** (`8f5b321`, run 48961365933), every Python test rerun (the
    test runner changed): all five passed; Linux x64 7.0 minutes (10 warm on
    2026-12-08), Linux arm64 8.0, Windows x64 7.9, Windows arm64 11.1, macOS
    18.4; by-change entries 0.55 to 0.78 GB.
  - **The weekly run by hand** (run 48963181428): the vulnerabilities and the
    full tier passed on Linux arm64 (15.5 minutes), Linux x64 (20.5), Windows
    x64 (21.9) and Windows arm64 (28.6); macOS failed after 1 hour 50 minutes
    on its skip list alone (part 5's DuckDB edit test missing from three rows,
    `9ee10e7`); full-tier entries 0.66 to 1.24 GB, far under the 6 GB bound.
  - **By change after the full tier** (`91c083b`, run 48976240219, the fix
    wave's tooling changed): all five passed, each restoring the weekly's
    entry: Linux x64 94 tests ran, 744 cached (6.8 minutes); Linux arm64 the
    same (7.7); Windows x64 13 ran, 195 cached (6.8); Windows arm64 the same
    (16.1); macOS 93 ran, 929 cached (21.2). The run, start to end, 21.5
    minutes, the macOS job its slowest.
  - **The budget**: raised by Tomas to $5 a month on 2026-12-12 ("prevent
    further usage" on), so the repository's 50 GB setting applies past the
    free 10 GB.
  - Once, `just loop` failed with Windows down (SSH timed out in its Python
    tests, exit 125) and the pre-push hook refused the push; the loop run
    again passed (476 s).
  - **Warm, a docs commit** (`f7f26e0`, run 48979769863; a comment in
    `validation/_loop.py` reran the tooling's Python tests): all five passed;
    Linux x64 7.7 minutes (103 ran, 735 cached), Linux arm64 7.7, Windows x64
    7.4 (12 ran, 196 cached), Windows arm64 15.8, macOS 22.5 (102 ran, 920
    cached); the run 23 minutes. The spec's hope of 3 to 5 minutes a place warm
    is not met: most of each job is the runner's preparing, the restore and the
    save, not the tests.

The baseline, from the spec: `just verify local` with nothing
changed 41.6 s (2026-12-09, warm server); GitHub's Linux x64 by change 24
minutes after a merge, 10 warm (2026-12-08).

## Waiting on Tomas

- The Spotlight setting: the cache root added to its Privacy list (System
  Settings), his to set.
- Part 5's rulings (ADR 0093), the agent's and the controller's, his to
  overrule; the one most needing his word: the locked LLVM's per-checkout
  wrapper and run path, so no Linux or sanitized DuckDB compile is shared
  between two checkouts (0 of 32 action keys, task 6).
- Part 5's branch `build-loop-part-5` merged into `main` on his word.
