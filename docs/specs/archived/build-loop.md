---
type: spec
tags: [bazel, caching, build-loop, duckdb, ci, github-actions, vm, testing]
summary: "Approved and archived spec redesigning the local and GitHub caches and the day-to-day build/test loop: a shared sqlearn_cache folder, DuckDB built by Bazel without ccache, Linux and Windows VMs in the loop, and GitHub runs on each push."
related: [docs/plans/archived/2026-12-10-build-loop.md, docs/architecture/stores.md, docs/architecture/testing.md, docs/workflows/16-proposed-day-to-day.drawio, validation/_github_caches.py, engine/bazel/flags.bzl, engine/bazel/windows_runner.bazelrc, engine/bazel/skipped_on_windows.txt, HANDOFF.md]
mdindex: [type=d4f02e, tags=25e14d, summary=af43d9, related=f71877, qmd=47f2d0]
qmd: {metadata: {type: spec, tags: [bazel, caching, build-loop, duckdb, ci, github-actions, vm, testing], archived: true}}
---

# The build loop and its caches

Status: approved by Tomas (2026-12-10: "Yes, approved"), every question settled
and a fresh builder's check answered; its plan is the index plan
[2026-12-10-build-loop.md](../../plans/archived/2026-12-10-build-loop.md), seven
parts. Started 2026-12-08: each question settled in the discussion is written in
"Decided", the agent's own calls in "The agent's calls".

Archived 2026-12-12: all seven parts are built (ADRs 0091 to 0095), the last,
GitHub on each push, run on GitHub; the Actions budget is now $5 a month. What
it describes lives on in the ADRs, `docs/architecture/testing.md` and
`docs/architecture/stores.md`.

Status note, 2026-12-12: part 5, DuckDB built by Bazel, is built (ADR 0093);
the tables below that say "now" are 2026-12-08's, when DuckDB's CMake step and
its ccache still ran.

## Why

Tomas, 2026-12-08: the caches are to be redesigned as a whole, for speed; he
is "happy to pay if it speeds up". GitHub's repository settings already allow
50 GB and 365 days (his, 2026-11-29), but sqlearn's own code still behaves as
if 10 GB and 7 days were the limits.

## The caches as they are (read 2026-12-08)

| Where | Store | Bound now | What the bound costs |
| --- | --- | --- | --- |
| GitHub, the repository | Actions cache | 50 GB, 365 days unread (the settings, `max_cache_size_gb`, `max_cache_retention_days`) | nothing |
| GitHub, the organisation | Actions budget | $0, further use prevented (raised to $5 a month on 2026-12-12) | at $0 the cache turned read-only past the free 10 GB; at $5 the 50 GB applies |
| GitHub, `validation/_github_caches.py` | the cleaning | `UNREAD` 7 days, wherever the entry is, `main`'s too | a week without a `main` run makes the next one cold: DuckDB's step 14 to 30 minutes a place |
| GitHub, `validation/_github_caches.py` | the cleaning | `LIMIT_GB` 8 | the run fails above 8 GB |
| GitHub, `validation/_github_caches.py` | the cleaning | one entry a place and ref, the newest | none found yet |
| GitHub, `bazel.yml` | the prune after a by-change run | on | a full-tier run after it recompiles the full rows (0.99 GB entry to 0.79 GB) |
| GitHub, the rule of GitHub's | which entries a run restores | its own ref and `main` (a pull request's run also its base branch's) | a branch of a branch starts from `main`'s entry |
| the Mac, `.bazelrc` | Bazel's disk cache | 10 GB, 14 days unused | full now (10 GB): flavours (dev, sanitizers, coverage, mutation) push each other out; 121 GiB of the disk free |
| the Mac, `.bazelrc` | Bazel's repository cache | none set | unmeasured |
| both, `engine/bazel/duckdb/step.sh` | DuckDB's ccache | 2 GiB | uses 0.4 GiB |
| GitHub, `bazel.yml` | artifacts (test logs) | 7 days | not a cache |

On GitHub now: 3.2 GB, one `main` entry a place, 0.55 to 0.79 GB each. Every
store, its owner, bound and cleaner: [stores.md](../../architecture/stores.md).

## Where the Mac's caches are (measured 2026-12-08)

| Group | Folder | Size |
| --- | --- | --- |
| sqlearn's, one folder | `~/.cache/sqlearn/bazel` (Bazel's output bases) | 6.9 GB |
| | `~/.cache/sqlearn/bazel-disk-cache` | 10 GB, at its bound |
| | `~/.cache/sqlearn/bazel-repository-cache` | 3.9 GB |
| | `~/.cache/sqlearn/duckdb-ccache` | 181 MB |
| | `~/.cache/sqlearn/duckdb-sanitize-ccache` | 426 MB |
| the checkout | `tools/.pixi`, `tools/.pixi-bin`, `.venv`, `build`, the linters' | 1.8 GB |
| shared with other projects | uv's cache (`~/.cache/uv`) | 4.7 GB |
| | pixi's (`~/Library/Caches/rattler`) | 2.0 GB |

Tomas, 2026-12-08: things have become slower, not faster, after changes said
to speed them up. So every change here is timed on the commands he uses,
before and after, and kept only if it is faster.

## One set of settings, two places

The same settings reach both places; GitHub's run adds its own steps around
them.

- **Read by both**: `.bazelrc`'s three stores under `~/.cache/sqlearn/` (the
  output root, the disk cache, the repository cache) and the disk cache's
  bound (10 GB, 14 days); DuckDB's step's ccache bound (2 GiB, `step.sh`).
  A change to these changes both places.
- **GitHub alone**: `bazel.yml` restores the disk cache, the downloads and
  DuckDB's ccache from one Actions cache entry before the run, and saves them
  after it; the prune after a by-change run; the cleaning
  (`validation/_github_caches.py`); a cold run turns the disk cache and
  ccache off in the runner's home `.bazelrc`; Windows adds
  `engine/bazel/windows_runner.bazelrc`. `scan.yml` builds with no cache.
- **In effect, the disk cache's bound is the Mac's alone**: Bazel cleans it
  only after its server has been idle 5 minutes, and a runner's job ends
  first. On GitHub the prune and the 50 GB setting bound it instead.

## Decided

- **A local cache folder of sqlearn's own** (Tomas, 2026-12-08: "so we will
  create local cache folder... this is decided"): the shared caches move into
  one folder outside the checkout, so every checkout and worktree shares it.
  His proposal for its place: `sqlearn_cache` beside the checkout
  (`~/coding/glaucis/sqlearn_cache`). Which caches go in it: below.

- **Where each cache goes** (Tomas, 2026-12-09: "Yes, decided", on the
  agent's table of 2026-12-08):

| Cache | Now | New place | Why |
| --- | --- | --- | --- |
| Bazel's output bases and install base | `~/.cache/sqlearn/bazel/` | `sqlearn_cache/bazel/` | shared by every checkout and worktree |
| Bazel's disk cache | `~/.cache/sqlearn/bazel-disk-cache/` | `sqlearn_cache/bazel-disk/` | the same |
| Bazel's repository cache | `~/.cache/sqlearn/bazel-repository-cache/` | `sqlearn_cache/bazel-repo/` | the same |
| DuckDB's two ccaches | `~/.cache/sqlearn/duckdb-*ccache/` | gone (decided above) | Bazel's disk cache holds DuckDB file by file |
| uv's cache | `~/.cache/uv/`, every project's | `sqlearn_cache/uv/` | sqlearn's own; one download more |
| pixi's cache | `~/Library/Caches/rattler/`, every project's | `sqlearn_cache/pixi/` | the same |
| the locked tools, `tools/.pixi/`, `tools/.pixi-bin/` | each checkout, 1.1 GB | stay | pixi 0.85.0 places an environment outside its project only by a `config.toml` setting, which `fetch.sh` refuses, under a folder named by the project's path, so no worktree shares it; and a move would change the compiler's absolute paths and rebuild every C++ action cold (measured under "Measured" in the index plan, 2026-12-10); a worktree fetches 1.1 GB, from pixi's shared cache |
| `.venv/` | the checkout | stays | it installs this checkout's sources; uv fills it from its cache |
| the linters' caches | the checkout | stay | they describe this checkout's files; about 60 MB |
| `.cache/clangd/`, `compile_commands.json` | the checkout | stay | clangd reads them beside the project |
| `build/`, `dist/` | the checkout | stay | outputs, not caches |
| the benchmarks' records and logs | `.git/sqlearn-checks/` | stays | records, already shared by worktrees |
| `sq-check-*` | the system's temporary folder | stays | lives only while a check runs |

Five folders in all are left under `sqlearn_cache/`: Bazel's three, uv's
and pixi's. Each tool keeps a subfolder of
its own: none reads another's format.

- **DuckDB is built by Bazel's own rules, and ccache goes** (Tomas,
  2026-12-09: "add to that plan... later we will implement"). Today Bazel
  starts DuckDB's CMake build as one step, so any change to one of its inputs
  reruns all of it, and ccache exists to reuse the compiles inside it.
  Instead, BUILD files of sqlearn's list DuckDB's sources, headers and its own
  flags (kept apart from ours in `engine/bazel/flags.bzl`), and Bazel caches
  DuckDB file by file as it does `engine/src`. One long recompile is accepted
  (Tomas: "recompiling all now will take time, but later we will benefit").
  The work:
  1. BUILD files for DuckDB on macOS, Linux and Windows (MSVC's flags
     differ), its sources found by pattern so a new or moved file needs no
     edit.
  2. What DuckDB's CMake does besides compiling, made in Bazel: the files it
     generates (the version header, the list of built-in extensions), which
     extensions go in, and the Python module's build (`duckdb-python`).
  3. A check, run at each DuckDB version bump, that compares the BUILD files
     with DuckDB's CMake file lists and names each difference.
  4. The same DuckDB proved: the SQL tests and DuckDB's own tests pass on all
     five places.
  5. Timed before and after: a cold build (CMake's grouped "unity" build may
     be faster cold), and the rebuild after a change to one of DuckDB's
     inputs.
  Both ccache stores, `duckdb-ccache` and `duckdb-sanitize-ccache`, go with
  it, and DuckDB's step's 14 to 30 minutes after a comment edit with them.
  What DuckDB's CMake does at the pin (read 2026-12-10, DuckDB `v2.0.1`,
  `8d78114e90`; duckdb-python `de8eed7758`; nothing changed or built):
  - Size: 1,652 sources in `src/`, 232 in the four in-tree extensions
    (core_functions 120, parquet 47, json 35, icu 30), about 190 of
    `third_party/` (zstd, re2, mbedtls, brotli...; jemalloc's 66 C files on
    Linux alone), 41 of duckdb-python, 11 of nanobind. CMake compiles `src/`
    as 167 unity files (`ub_<folder>.cpp`, one a folder).
  - No network fetch: all four extensions are in-tree; icu's data is checked
    in. No code generator runs: the versions are defines from the pin's tag
    and commit (`DUCKDB_MAJOR/MINOR/PATCH_VERSION`, `DUCKDB_VERSION` and
    `DUCKDB_SOURCE_ID` on `pragma_version.cpp`, `EXT_VERSION_<NAME>` on each
    extension's main file); the extension describe files and the static
    loader are made in Bazel already (`static_extensions.bzl`).
  - Flags: `-O3 -DNDEBUG -std=c++17 -ffunction-sections -fdata-sections
    -fPIC`, `-DDUCKDB_BUILD_LIBRARY`, `-DDUCKDB -DDUCKDB_MAIN_LIBRARY` on
    `src/`; `-fvisibility=hidden` on the extensions, mbedtls, re2 and
    nanobind; `-w` on third-party code; per place, `-mcpu=apple-m1`
    (macOS), `-march=x86-64-v3 -mtune=generic` (Linux x64),
    `-march=armv8-a -mtune=generic` (Linux arm64), none on MSVC, which
    takes `/Gy /Gw /bigobj /utf-8 /O2 /Ob2 /MT` and its warning switches;
    jemalloc and `-DDUCKDB_ENABLE_JEMALLOC` on Linux alone; the sanitized
    DuckDB adds `-fsanitize=address,undefined` to every compile, a `select`
    on the flavour.
  - The hard parts: sources chosen by platform (the allocator, jemalloc);
    files included as text that must not be compiled alone
    (`utf8proc_data.cpp`, `snappy-stubs-internal.cc`), so `third_party/`
    takes explicit lists, not a glob; parquet's sources living in
    `third_party/`; per-folder and per-file defines, so about 15 to 20
    `cc_library` targets; the test runner's absolute paths
    (`DUCKDB_ROOT_DIRECTORY`), made relative or it caches per checkout;
    Windows' path length, Bazel's output root kept short.
  - Estimate: medium to large. At a version bump the likeliest to move:
    new platform-chosen sources, the third-party and parquet lists, new
    per-folder defines, `architecture_flags.cmake`; the check of item 3
    names each.
  - **Unity per folder** (Tomas, 2026-12-10: "b"): a small Bazel rule writes
    one wrapper a group, as CMake's `add_library_unity` groups them
    (`ub_<folder>.cpp`, 167 for `src/`), and Bazel compiles those, each its
    own cache entry. The reasons: DuckDB's files change only at a version
    bump, which recompiles everything either way, so compiling a file each
    (about 1,650 compiles) would gain nothing and cost every cold build 2 to
    5 times the CPU; and these are the units DuckDB itself builds and tests.
    The version-bump check covers the grouping too. Our own C++ stays a
    compile a file.
  - **What proves it, and where** (Tomas, 2026-12-11, "all recommended"):
    item 4's proof is the index plan's pass mark (the SQL tests, the Python
    tests and the validations); DuckDB's own test suite is not run. On
    Windows arm64 the engine and Python tests alone, as GitHub's Windows runs
    today; the SQL runner under MSVC stays #89's. ccache leaves the locked
    tools and the Windows runner's pin too, every C++ action rebuilt once.
- **Local first** (Tomas, 2026-12-08): the Mac's caches are designed and
  built before GitHub's. The agent's reason: the local caches are where the
  waiting happens most often, they cost no money, and GitHub's entry is the
  same Bazel disk cache, so what is learnt here carries over.
- The organisation's Actions budget is raised so that storage past 10 GB is
  usable, at about $0.07 a GB-month by the month's peak (GitHub's example:
  $2.80 a month at 50 GB). Tomas's step, in GitHub's billing settings, not
  the agent's. (2026-12-08: "happy to pay if it speeds up"; the amount: about
  $5 a month, below.)
- **The day-to-day flow** (Tomas, 2026-12-10: "Yes, decided", on
  [16-proposed-day-to-day.drawio](../../workflows/16-proposed-day-to-day.drawio)).
  Local, by change only, no full tier and no release; designed for the code a
  year from now, so the cost of a change follows the size of the change, not
  of the project. Each check runs once per content: what passed on the same
  files is never run again. Each stage stops at its first failure; a fix
  starts again at stage 1, and what passed comes from the cache.
  1. The code changed.
  2. Fast checks on the changed files, run directly, not by Bazel (about 1 s;
     Bazel's start costs more than these tools): the formatters write (ruff,
     rumdl, clang-format, gersemi, buildifier), then ruff, ty, pydoclint,
     rumdl and typos check.
  3. Bazel compiles what changed; the compiler's warnings and the C++ doc
     comments (`-Wdocumentation`) are checked in the same step.
  4. The C++ tests of the groups the change touched.
  5. clang-tidy and include-what-you-use on the changed C++ files, cached by
     file (slow, and failing less often, so after the tests).
  6. The module linked and copied into `build/module/`.
  7. The SQL tests and the validation of the areas touched, only when the C++
     changed.
  8. The Python tests of what changed, on Python 3.12. The tests tagged
     `external` declare what they read, and run only when it changed: the
     hooks' tests when a hook, commitlint's rules or the tools change; the
     links test when Markdown changes; `pins_test` moves to the pre-push
     hook; `sandbox_test` runs on Linux alone.
  9. The pass recorded: the content hash of the files checked
     (`git write-tree`), in `.git/sqlearn-checks/`.
  10. `git commit`: the pre-commit hook hashes what is staged; the same as a
      recorded pass, nothing is checked again; a difference, only the
      difference is checked. The commit-msg hook runs commitlint.
  11. `git push`: a new pre-push hook checks that every commit has a recorded
      pass, and `pins_test`.
  12. GitHub checks it all again on a clean machine, on purpose.
  Not skipped by a record, as they do not depend on the files alone: the
  vulnerabilities (the Monday job's) and the commit message.
  Settled for part 6 (Tomas, 2026-12-12, "all recommended"): the pre-push
  hook requires each pushed ref's tip, not every commit, to have passed on
  macOS, Linux arm64 and Windows arm64; a machine that cannot run fails the
  loop and the push stays refused, with no override; every `just loop` runs
  all three, with no Mac-only variant.
- **Linux arm64 is built and tested on the Mac too** (Tomas, 2026-12-10: "we
  will do locally also linux arm64"). In a Linux VM, compiled natively in it,
  not cross-compiled, with Bazel's caches on the VM's own disk, driven by one
  `just` command from the Mac. It catches what differs between Linux and macOS
  (libstdc++ and glibc, ELF linking, OpenBLAS, Bazel's Linux sandbox, the
  manylinux wheel) in minutes, not a GitHub run. Linux x64 and Windows stay on
  GitHub: x64 under Rosetta lacks AVX2, which DuckDB's x64 build needs, and
  Rosetta is limited from macOS 28; a Claude cloud session (Ubuntu 24.04,
  x86_64) serves for debugging an x64-only failure. The tool: Apple's
  `container` (container machines, Apache-2.0, macOS 26 or later) tried first,
  timed on a cold and an incremental build, Lima if it stumbles. This amends ADR
  0083 ("the Mac builds and tests macOS only"): a new ADR records it when it is
  built. Where it runs (Tomas, 2026-12-10: "when mac all passes, next is same
  loop but for linux arm64", and "yes update diagram 16"): after the Mac loop
  passes, the same loop on Linux arm64, on the stages that can differ between
  the two (compile, the C++ tests, clang-tidy and the include check, the module,
  the SQL tests, the validation, the library's Python tests); not the fast
  checks, the tooling's tests, the docs or the other checks, whose answer is the
  same on any machine. The VM reads the checkout through the shared home folder,
  so nothing is copied or pushed. A failure on either goes back to stage 1. The
  recorded pass is for both: the commit and push hooks trust it as one. Diagram:
  [16-proposed-day-to-day.drawio](../../workflows/16-proposed-day-to-day.drawio).
  The VMs run one at a time (Tomas, 2026-12-10, "awesome!"): the Mac has
  16 GB and 8 cores, so after the Mac loop the loop starts the Linux
  machine, runs its stages, and stops it (its memory goes back; Apple's
  `container` returns freed memory only on a restart); then resumes Windows
  from suspend (`prlctl resume`), runs its stages, and suspends it
  (`prlctl suspend`: its memory to disk, its Bazel server kept warm). Each VM
  is given 8 GB and 6 cores, as it runs alone. One VM loop at a time: a
  second waits on a lock. Branches: each machine's cache serves every branch
  and worktree, as Bazel keys by content; the Linux VM builds the checkout
  the loop runs from, through the home folder at the same path; Windows,
  on its own clone, checks out a snapshot of the working files as a git
  object (`git stash create`), so it builds exactly the uncommitted files,
  with no branch or index of the Mac's touched. The recorded pass is keyed
  by content: the same files on another branch have passed already.

- **Windows arm64 in Parallels** (Tomas, 2026-12-10: "lets leave defender on...
  and make that dev folder", then "fine"; in every loop, below). Windows 11 for
  ARM in Parallels, on a second virtual disk formatted as a Dev Drive (ReFS,
  `D:`), where Defender stays on in its performance mode; the checkout cloned to
  `D:\src\sqlearn` and the caches in `D:\sqlearn_cache\`, the Mac's layout.
  Parallels shares the checkout alone with Windows, and only to carry the code
  across: Bazel never works on a shared folder (slow, and no junctions). Windows
  x64 stays on GitHub until Windows' own x64 emulation is shown to run our AVX2
  build.
- **Each machine keeps its own caches** (2026-12-10): the Mac, the Linux VM
  and the Windows VM each have the `sqlearn_cache` layout on their own disk.
  Bazel's cache keys hold the compiler and the platform, so a shared folder
  would give almost no hits, and Bazel over a shared folder is slow. A cache
  server on the Mac (`bazel-remote`) is the way to one cache, if three ever
  become a burden.

- **Six bounds and rules** (the agent's proposals, Tomas, 2026-12-10: "Yes,
  all six"):
  1. The Mac's disk cache: 40 GB and 30 days unused (from 10 GB and 14
     days). All of `sqlearn_cache` stays under about 60 GB, and `just` cleans
     it itself against each folder's bound, at most once a day, so nothing
     waits on Bazel's 5 idle minutes. Each machine's VM the same, sized to
     its disk.
  2. GitHub's cleaning (`validation/_github_caches.py`): `main`'s entries
     never go for age; a branch's after 30 days unread (from 7); `LIMIT_GB`
     45 (from 8).
  3. The prune after a by-change run (`bazel.yml`) goes, so a full-tier run
     after it stays warm.
  4. The organisation's Actions budget raised to about $5 a month (the whole
     50 GB costs about $2.80): Tomas's step, in GitHub's billing settings.
  5. The slow tooling tests (`test__command`, `test___main__`,
     `test__bench`, `test__profile`) are sharded to run in parallel pieces,
     not rewritten a function a file.
  6. No paid remote cache for now; it stays an option for later.

- **Windows arm64 in every loop, after Linux** (Tomas, 2026-12-10: "windows
  in every loop... that would eliminate lots of issues later"). This
  replaces an earlier "on demand": the loop is macOS, then Linux arm64, then
  Windows arm64, each stage of a failure going back to stage 1. Windows runs
  the same platform-dependent stages as Linux; its VM is resumed for them and
  suspended after, so it costs time, not memory.
- **GitHub on each push, by change, all five places in parallel** (Tomas,
  2026-12-10: "yes, github on each push"). `bazel.yml` runs on every push,
  not by hand alone: macOS arm64, Linux arm64 and x64, Windows arm64 and x64,
  each its own job, at the same time, the push taking as long as its slowest
  place. By change only: what the push changed is built and tested, the rest
  from the cache; no full tier, no wheel. The arm64 places confirm the local
  pass on clean machines; the x64 places are the new information (the CPU
  flags, OpenBLAS's x64 kernels, `long double`). The full tier, the wheel,
  auditwheel and the manylinux image run before a release and on a weekly
  schedule. Where the time went on 2026-12-08 (Linux x64): after the merge 24
  minutes, 16.4 of them DuckDB's step cold; warm 10 minutes, 4.3 the tests,
  1.5 the wheel, 1.2 the runner's preparing. Expected after this work: about
  3 to 5 minutes a place warm, to be measured.

- **Commit freely, push only when all three pass** (Tomas, 2026-12-10: "we
  do not push till all vm locally do not pass all... we can commit"). The
  recorded pass names the systems that passed. The pre-commit hook needs
  macOS's pass alone, so work can be committed while a VM stage still
  fails; the pre-push hook refuses until the pushed commits' content passed
  on macOS, Linux arm64 and Windows arm64, with no override. A machine with
  no VMs (a Claude cloud session) leaves the push to the Mac.
- **DuckDB keeps its own flags** (Tomas, 2026-12-10: "if we can keep duckdb
  own flags and etc - lets use them. as it is tested by duckdb devs"): the
  BUILD files carry the flags its CMake sets on each place, Linux x64's
  `-march=x86-64-v3 -mtune=generic` among them. This answers `HANDOFF.md`'s
  question on the Linux wheel's AVX2 floor for DuckDB; sqlearn's own code
  keeps no `-march`, as ADR 0062's safe build has it.

- **Three rules for the plan** (the agent's proposals after the builder's
  check, Tomas, 2026-12-10: "Yes, all three"):
  1. Windows, in the loop and on GitHub, is held to exactly what GitHub's
     Windows runs today, with its known gaps (no wheel, the two collection
     errors, `wrapper_test`'s race, `engine/bazel/skipped_on_windows.txt`);
     closing them stays #89's own work.
  2. One standing go-ahead to time this plan's build and test commands,
     cold and warm, on each place, the machine's load recorded (ADR 0072's
     rule, met once for the plan). "Kept only if faster" applies to tuning
     choices; a decided item (DuckDB in Bazel, the VMs in the loop) stays
     unless it is slower both cold and warm.
  3. This work comes before Phase 3b (#81): it speeds up all that follows.

## The agent's calls (2026-12-10)

Settled by the agent, after a fresh reviewer read this design as its
builder; Tomas may overrule any:

- **The Linux VM follows GitHub's Linux**: Ubuntu 24.04 LTS arm64 now, its
  image pinned in the repository, moved in the same commit as `bazel.yml`'s
  runners. glibc, the kernel's user-namespace setting (the `sysctl` that
  `bazel.yml` runs) and the system tools come from it; the compiler,
  libstdc++, Python and Bazel come from the locks.
- **The cache folder's path**: one fixed path a machine, named by one
  variable, `SQ_CACHE`, that `just` reads and hands to Bazel (a generated
  file `.bazelrc` imports with `try-import`), uv (`UV_CACHE_DIR`) and pixi
  (`RATTLER_CACHE_DIR`). Its default on the Mac is the folder beside the main
  checkout, found from `git rev-parse --git-common-dir`, so every worktree
  gets the same; never written as one person's path. In the Linux VM it lies
  outside the shared home folder, on the VM's own disk (`/opt/sqlearn_cache`;
  corrected 2026-12-11: as built in part 3, a volume of the machine mounted at
  the Mac's cache root path, so the Bazel wrapper writes the same
  `.bazelrc.cache`);
  on Windows `D:\sqlearn_cache`; on GitHub's runners `~/.cache/sqlearn`, as
  today.
- **The loop is a command of its own**, `just loop`, which the hooks call;
  `just verify local` keeps its meaning (by change, on the Mac), so the
  testing page's table and `CLAUDE.md`'s rules move only where the hooks
  change.
- **The VMs' setup**: scripted by `just` where it can be, every download
  (Apple's `container`, the Ubuntu image) on Tomas's word first; the Dev
  Drive and Parallels' settings are his steps in their apps, from a written
  list. Parallels 27.1 is installed with `prlctl`, and a Windows 11 VM.
- **The bounds left open above** (the repository cache, the output bases,
  the install base, uv's and pixi's): set by the builder within the 60 GB
  of the six rules, each written on `docs/architecture/stores.md` (ADR
  0082); why the Mac fetches Java runtimes and Windows Python interpreters is
  found in the folder's part.
- **The budget**: $0 with further use prevented (read 2026-12-10), raised by
  Tomas to $5 a month on 2026-12-12 (ADR 0095). The
  GitHub part waits for Tomas's raise; the local parts do not.

## Discussed, not yet decided

**Which clean themselves** (read 2026-12-09):

| Cache | Cleans itself? | How |
| --- | --- | --- |
| Bazel's disk cache | yes, as `.bazelrc` sets | past 10 GB, and unused 14 days, once the server has been idle 5 minutes (Bazel's own default: never) |
| Bazel's repository cache, unpacked (`contents/`, 2.9 GB) | yes, Bazel's default | unused 14 days, once the server has been idle 5 minutes |
| Bazel's repository cache, the downloads (1.0 GB) | no | |
| Bazel's output bases | no | a deleted checkout's stays; `just clean local stale` |
| Bazel's install base | no | an old version's 180 MB stays |
| uv's, pixi's | no | `uv cache prune`, `pixi clean cache`, by hand |

Bazel's own cleaning needs 5 idle minutes of a server that quits after 3 idle
hours, so on a working day it seldom runs. The move is where each store
without a bound gets one, and a cleaner (ADR 0082).

**What the repository cache holds** (2026-12-09): its biggest unpacked
entries are two Java runtimes (385 MB, 303 MB) and two Windows Python
interpreters (143 MB, 141 MB) on the Mac, which never runs them: why they are
fetched here is to be found.

**How fine Bazel's steps are, and where the time goes** (measured
2026-12-09; Tomas asked how far Bazel can go, down to a test a function):

- `just verify local` with nothing changed: 41.6 s, of which Bazel's own
  analysis about 0.1 s (a warm server). The time is the 20 tests tagged
  `external`, which never cache because they read files they do not declare
  (git's history, the real checkout): `//tests/githooks:test_commit_msg`
  24.7 s, `//tests/docs:test_links` 20.8 s,
  `//tests/validation:test__bazel` 16.9 s,
  `//tests/githooks:test_pre_commit` 10.3 s,
  `//tests/checks:test_tools_by_path` 9.7 s. Each declaring what it reads
  would bring a run with nothing changed to about 5 s.
- Bazel reruns a test when a file it depends on changes: a file, never a
  function. Tests split a function a file (Tomas's layout from other
  projects, `tests/src/io/load_data/test_a.py`, `test_b.py`, `test_c.py`, one
  target each): an edit of `test_b.py` reruns `test_b` alone, an edit of
  `load_data.py` reruns all three. Finer than the file needs one function a
  source file, or a tool that tracks which lines a test runs, outside
  Bazel's model and less reliable.
- The slow tests are the tooling's, not the library's (each one's last run):
  `test__command` 215 s, `test___main__` 148 s, `test__runner` 75 s,
  `test__bench` 40 to 67 s, `test__profile` 50 s; the library's C++ tests take
  seconds. Measured again 2026-12-10 (part 2, task 7, this Mac, load 3 to 6):
  `test__command` 55 s, `test___main__` 3 s, `test__bench` 24 s, `test__profile`
  13 s; the four labels took 56.5 s before sharding and 34.0 s after
  (`test__command` in two shards). `test__runner` no longer exists. Split a
  function or class a file, or sharded, they run in parallel on every core, and
  an edit of one piece reruns that piece.
- How it is split today: Python, 603 targets, one a test file, on Python
  3.12 by change; their 3.13 and 3.14 copies are tagged `full` and run only
  in the full tier (corrected 2026-12-09: an earlier line here said every
  change ran all three); C++, a compile a file, clang-tidy and the
  include checks a file, one test binary a group; lint, the format check and
  spelling, one test a kind a folder (ruff takes milliseconds, so a file each
  gains little); typing and the docstrings, one target for the repository;
  `just fmt` outside Bazel, which never writes into the source tree (0.2 to
  0.9 s).
- Levers, the largest first: the 20 `external` tests made cacheable (about 40 s
  to 5 s, every run); the big tooling tests split or sharded; a paid remote
  cache for GitHub (every branch shares one, a branch of a branch too, the Mac
  shares GitHub's macOS results, and the save, restore, prune and cleaning go;
  build results sent to an outside service: Tomas's call).
- Found on the way: the run failed on `//engine/bazel/tests:pins_test`, two
  Finder `.DS_Store` files in `engine/third_party/openblas`; deleting them and
  a global ignore of `.DS_Store` fixes it.

## Open questions

1. Locally, which waits hurt most today, and when do they happen? Answered
   by the discussion: the 20 never-cached tests, the slow tooling tests, and
   Linux and Windows found only on GitHub; the flow above is the answer.
