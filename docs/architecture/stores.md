---
type: architecture
tags: [caches, stores, bazel, github-actions, cleanup, disk-cache, ci, vm]
summary: "Catalogue of every cache and build store (GitHub Actions, the Mac, the Linux container machine, the Windows VM) with owner, key, bound and the rule that cleans it, plus measurements and the cleaning mechanics."
related: [docs/questions/archived/caches-what-works-and-what-fails.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/specs/archived/bazel.md, docs/adr/0095-github-runs-bazel-on-each-push.md, docs/plans/archived/2026-12-10-build-loop.md, docs/specs/archived/build-loop.md, docs/adr/0105-the-clean-after-a-merge.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md, docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md, docs/architecture/setup.md, docs/specs/archived/github-actions.md]
mdindex: [type=4ca303, tags=a15d24, summary=a92f86, related=7b22f1, qmd=c7954c]
qmd: {metadata: {type: architecture, tags: [caches, stores, bazel, github-actions, cleanup, disk-cache, ci, vm], archived: false}}
---
# The stores

What issue #90 found on the way here, what works and what fails and why,
with every run and its times, is in
[the caches: what works, what fails, and why](../questions/archived/caches-what-works-and-what-fails.md).

Every cache and build folder ("store") has an owner, a bound and a rule that
removes it ([ADR 0082](../adr/0082-every-store-has-an-owner-and-a-cleaner.md)).
A new store joins this page in the commit that creates it. `just stores` prints
the Mac's rows with their sizes and ages, a row's age being its folder's own
modification time; `just dry=yes clean local stale` prints the folders
`just clean local stale` would remove, and `just verify local` shows that
warning. Stale are a check's copy left for a day (`sq-check-*`, below), uv's
older built copies of sqlearn, and, whatever their age, what CMake's build, the
old selection and the old commands left, which nothing makes since part 7 of
[the move to Bazel](../specs/archived/bazel.md) (`RETIRED` and `RETIRED_RECORDS`
in `validation/_stores.py`): in the checkout `build/cpython-*/`,
`build/coverage-*/` and `build/audit-self/` (the wheel builds, the coverage and
the audit), `engine/build/` (CMake's presets, `sqllogic/`, `sqllogic-sanitize/`,
Mull's download `mull/` and tidy's database `tidy/`), `engine/.compiler-stamp`,
`.venvs/` (the other Pythons' environments), `docs/_build/` (Sphinx's, now
Bazel's `//:docs_test`'s) and `docs/_static/mathjax/` with its fetch's work
`docs/_static/.mathjax.*` (now `@sq_mathjax`); in git's common directory
`sqlearn-passed`, `sqlearn-validation/` and every record of `sqlearn-checks/`
but the benchmarks' and profiles', `logs/` and `passes/`. `clean local stale`
removes them once, and their rows are gone from the table.

## GitHub

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| Build caches of the workflows before | Actions cache | no longer | `build-<os>-<arch>-<job>-<hash>`, and the same with `-partial` | none: nothing writes them | the cleaning: on `main` once `main` holds a Bazel entry of its place (below), at once of another ref or of a place the table does not have; GitHub, after 365 days unused, and past the 50 GB limit (below) |
| DuckDB's layer of the old workflows | Actions cache | no longer: a passed `proof` on `main` that found none, until part 7b's task 13 (#106) | `duckdb-<place>-<hash>` | none: nothing writes them | the cleaning (`clean.yml`, `just clean local caches`): on `main` once `main` holds a Bazel entry of its place, at once of another ref or of no place, as the wheels' container's (`duckdb-manylinux-*`) |
| sqlearn's layer of the old workflows | Actions cache | no longer: each passed run of a whole machine on `main`, until part 7b's task 13 (#106) | `sqlearn-<place>-<slot>-<run>-<attempt>` | none: nothing writes them | the cleaning, as DuckDB's layer |
| Bazel's caches | Actions cache | `bazel.yml`'s job `bazel`, however the run ended but cancelled (a cancelled run's outputs are half made), when it added a file (`just runner bazel changed`, `validation/_bazel_runs.py`) | `bazel-<place>-<run>-<attempt>`, a place macOS's, Linux's or Windows' (`bazel-macos-arm64-…`, part 7b's task 11, on `xcode-27`; `bazel-windows-x64-…`, `bazel-windows-arm64-…`, part 8; on Windows the cache root is `SQ_CACHE` in Windows' spelling of the user's profile, `C:/Users/…/.cache/sqlearn`, which Bazel and `actions/cache` read, and which `//engine/bazel/toolchain/probe/windows:shell_test` holds), restored as the newest that begins `bazel-<place>-`, on this ref, else `main`'s (and by `site.yml`, Linux x64's, read alone: it saves none) (`main`'s first run on each place after the merge is cold, DuckDB compiled afresh in Bazel's unity groups, as it was in DuckDB's CMake step's 14 minutes on x64 and 7 on arm64 before part 5 of the build loop; a branch's entries go after 30 days unread, or at once when the branch is deleted; `main`'s never go for age); its two paths, in the cache root (below; on a runner the root is the home's `.cache/sqlearn`, `SQ_CACHE` set by a step of `bazel.yml` and `site.yml`; every other workflow gets the default root, `sqlearn_cache` beside the checkout): `bazel-disk` and `bazel-repo/content_addressable` (the downloads, never `contents/`) (the names changed with the cache root, so each place's first run after the merge was cold; DuckDB's step's ccache, `duckdb-ccache`, the third path until part 5 of [the build loop](../plans/archived/2026-12-10-build-loop.md) built DuckDB in Bazel, left it, which changes the entry's version, so each place's first run after that restores nothing and is cold too, DuckDB compiled afresh) | one a place and ref: the newest saved; its disk cache at most `DISK_BOUND_GB`, 12 GB on the runner's disk (6 GB until 2026-12-16, when a runner image's gradual rollout made Windows arm64 need two compilers' objects at once), before every save (`just runner bazel trim`, below), so five of `main`'s entries stay under the cleaning's 90 GB with room for the branches' (measured 2026-12-05 after a whole run: 805 MB on x64, 733 MB on arm64, restored in 7 to 10 s; after a full-tier run, `-f tier=full`: 0.99 GB on x64, 0.91 GB on arm64; on Windows, measured 2026-12-06 by part 8b with DuckDB's step: 0.86 GB on x64 and 0.85 GB on arm64 after a by-change run, 0.97 and 0.96 GB after a full-tier run, measured again on `0b8bdcc`'s full-tier runs, 0.97 and 0.96 GB; DuckDB's step's ccache 0.4 GiB of them; on macOS, measured 2026-12-08 by part 7b's task 11: 0.57 GB after the cold by-change run 47964469628 (DuckDB's step about 15 min cold), 0.57 GB after the warm one 47973620092; 1.19 GB after the full-tier run 47992085150; 0.67 GB after a by-change run that follows a full one, 48003267752); before every save, in every tier, whatever the types, the flavour or the outcome but cancelled, and never on a cold run, the disk cache loses its least recently used entries (oldest time first: Bazel refreshes an entry's time when it reads it, and the restore keeps the times saved; not yet proven on GitHub are Windows' tar keeping the times on restore and Bazel refreshing a file's time under build without the bytes, [ADR 0095](../adr/0095-github-runs-bazel-on-each-push.md), "Not yet proven") until it fits `DISK_BOUND_GB` (`just runner bazel trim`, `validation/_bazel_runs.py`), skipping a file Bazel's own collection deleted first; the downloads are never trimmed, bounded instead by the lock: what `MODULE.bazel.lock` and `uv.lock` name for the place, about 1.1 GB, growing only when a pin moves, replaced with the entry each run (ADR 0082); the trim keeps both tiers' files below the bound (part 7's first runs: full-tier entries 0.66 to 1.24 GB, weekly run 48963181428; by-change ones 0.55 to 0.78 GB, push run 48961365933); below the bound a by-change run keeps the full rows' files and a full-tier run the by-change tier's, where the old prune of what a run did not read dropped them (0.79 GB on x64, 0.75 GB on arm64 after a by-change run that followed a full one, measured 2026-12-05); `changed` names the files it counts | the cleaning, which `bazel.yml` calls last (input `clean`, true by default), or, when a workflow calls `bazel.yml` once a place with `clean: false` (`push.yml`, `weekly.yml`, `release.yml`), that workflow once after every place: the older of a place and ref, one of a place the table does not have, one of a branch not read for 30 days, and one of a branch the repository no longer has, whatever its age (the branches read with `gh`; when they cannot be read the cleaning says so and deletes nothing by this rule); `main`'s entries go only when a newer one of the place replaces them |
| Bazel's output root on a Windows runner | the runner, `C:/sqb` (`startup --output_user_root` of `engine/bazel/windows_runner.bazelrc`, which `bazel.yml` copies to the runner's home `.bazelrc`; short for MSVC's 260-character paths), Bazel's install base among it, as `--output_user_root` puts it there | every command of `tools/bin/bazel` in `bazel.yml`'s Windows jobs (part 8) | the checkout's path, a folder of it under the root, as on the Mac | one a job | the runner, thrown away when the job ends; the Windows machine on the Mac has the same home file with its root on `D:/sqb`, cleaned as "The Windows machine" below says |
| The locked tools' packages | Actions cache | `prepare`, from `766c670` to its removal on 2026-12-02 | `tools-<place>-<hash>` | none | not created: each job fetches the tools afresh, in 3 to 10 s; unpacking the cache took longer than that (run 46779747772, #92); an old one is deleted by the cleaning |
| The manylinux image | the runner's Docker | a Linux wheel's job (`validation/_manylinux.py`, pulled by the digest in `tools/images.txt`) | the digest | one | it goes with the runner |
| CodeQL's caches | Actions cache | `codeql-action` | the commit | none | not created (`trap-caching: false`); an old one is deleted by the cleaning |
| uv's caches | Actions cache | `setup-uv` | `uv.lock` | one per `uv.lock` | not created (`enable-cache: false`); an old one is deleted by the cleaning |
| Artifacts | the run | `bazel.yml` (the build events and test logs, `bazel-<place>-<run>`; the table `just` prints, `bazel-<place>-tested`; the wheel and the module's map, with a version the release's map and build line, `wheel-<place>-<run>`; the module lock, `lock-<place>`) | the run | three or four a job | 7 days (`retention-days`) |
| The site's Pages artifact | the run | `site.yml` (`upload-pages-artifact`) | the run | one a run | that action's or GitHub's retention (`retention-days` not set) |
| Runs and logs | the run | each run | the run | none | GitHub: 90 days |

The cleaning keeps and deletes as the table says, a tie going to the greater id.
It prints the storage left and fails when more than 90 GB is left (`LIMIT_GB`,
`validation/_github_caches.py`). The repository's settings keep a cache 365 days
unused and allow 100 GB: Tomas set both on 2026-11-29 (50 GB then, 100 GB since
2026-12-16), and the API gave both on 2026-12-16
(`gh api repos/glaucis/sqlearn/actions/cache/storage-limit`,
`max_cache_size_gb`; `…/retention-limit`, `max_cache_retention_days`). Without
these settings GitHub's defaults are 10 GB and 7 days unused. Whether a public
repository's cache outlives 90 days is not established (one of GitHub's pages,
read that day, gives 90 days as the most a public repository can set; the API
took 365; issue #90).

The cache's own 10 GB is free on every plan; storage past it is charged monthly,
by the month's peak, which GitHub allows only on a paid plan (the organisation
is on Team) and within the Actions budget. Tomas raised the organisation's
Actions budget from $0 to $5 a month on 2026-12-12, with "prevent further usage"
on and its alerts on, and to 15 dollars on 2026-12-16, so the repository's 100
GB setting applies past the free 10 GB (a full 100 GB costs about 6.30 dollars a
month, within the budget; about 12 GB was held on 2026-12-16; five of `main`'s
entries at their 12 GB bound pass the free 10 GB; [ADR
0095](../adr/0095-github-runs-bazel-on-each-push.md)). Past the budget's cap the
cache turns read-only until the next billing cycle: runs still restore, a save
is refused, and `bazel.yml`'s step "The saved entry is there" fails the run,
loudly, never saving nothing in silence. Under the 100 GB limit GitHub evicts
nothing for size; past it, it evicts the least recently used caches.

A run restores caches saved on its own ref or on the default branch, `main`; a
run started by a pull request also its base branch's. Never a sibling's, nor the
branch a branch was made from: a branch of a branch starts from `main`'s entry,
and compiles what differs from `main` (GitHub's dependency-caching page,
"Restrictions for accessing a cache", read 2026-12-08). `bazel.yml` runs on each
branch's push (`push.yml`), each week (`weekly.yml`), by `just` and by hand,
never for a pull request, so the pull request's rule does not reach it.

Right after the merge of the move to Bazel's part 7 (`6e27a64`, 2026-12-08),
`main` held no Bazel entry of any place: `site.yml`, which reads Linux x64's and
saves none, built DuckDB cold until a `bazel.yml` run on `main` saved one, and
the old workflows' layers on `main` stay until `main` holds a Bazel entry of
their place. Windows is staged (#89), so its `build-Windows-*` layers on `main`
go at the first Windows `bazel.yml` run on `main`, or after GitHub's 365 days
unused.

Bazel's caches depart from the rule of the two layers below, that a branch saves
nothing: `bazel.yml` runs on every branch's push and is proven on a branch (part
4 of [the move to Bazel](../specs/archived/bazel.md)), so each place's newest
entry on each ref stays. A clean started from `main` while that runs, whose
`validation/_github_caches.py` has no Bazel rule, deletes the branch's entries,
and the next run is cold. Each run prints the repository's usage before its
save, and fails when GitHub does not list the entry it saved.

### OpenBLAS's build

On Linux OpenBLAS is built from the submodule, and is no store of its own:
OpenBLAS's step (`//engine/bazel/blas:step`) builds in a folder of Bazel's
output base made afresh at each run (`_sq_openblas_step/`, beside the release
configuration's `bin/`) and removes it when the step passes. Its outputs, the
archive and the headers, are kept by Bazel's caches (the output base and the
disk cache, rows below), with no ccache of their own. The Mac builds none: its
BLAS is Accelerate.

### The two layers

The old workflows' ccache layers, DuckDB's (`duckdb-<place>-<hash>`, read-only
once restored) and sqlearn's (`sqlearn-<place>-<slot>-…`, the newest of a place
and slot), were saved on `main` alone
([the actions' spec](../specs/archived/github-actions.md), §6.5). Part 7b's task
13 (#106) deleted every workflow and action that wrote or read them: Bazel's one
entry a run (above) holds Bazel's caches since. The cleaning deletes them as
kinds no rule keeps: at once on another ref or of a place the table does not
have, and on `main` once `main` holds a Bazel entry of their place, which the
first run of the merged code on `main` saves; until then the old workflows still
on `main` read them.

A release's wheels are compiled with no cache (spec §6.6): `release.yml` calls
`bazel.yml` with `cold`, which restores and saves no entry and turns Bazel's
disk cache off in the runner's home `.bazelrc`.

No ccache is a store since part 5 of
[the build loop](../plans/archived/2026-12-10-build-loop.md): Bazel builds
DuckDB on every place, so its objects are in Bazel's caches as sqlearn's are.
DuckDB's CMake step compiled through a ccache of its own (`duckdb-ccache`, and
on macOS the sanitized DuckDB's `duckdb-sanitize-ccache`), which the Actions
entry held and, on Windows, `just runner tools` installed; the daily clean
removes the two folders from a cache root that still has them, whatever their
age, once (`RETIRED_STORES`, `validation/_stores.py`).

### The two layers, measured

On 2026-11-30, on `a2a7097`: run `46518629817` filled them, cold, and run
`46531698627` read them, an hour later. "Before" is the workflows before, warm
(run `46306507204`, below). Minutes, on runners whose speed varies twofold:

| Machine | Before, warm | Cold | Warm |
| --- | --- | --- | --- |
| `macos-arm64`, `proof` | 22.9 | 44.3 | 20.1 |
| `macos-arm64`, `slow` | 4.7 and 5.6, on two machines | 42.7 | 18.4 |
| `linux-x64`, `proof` | 7.0 | 24.3 | 6.7 |
| `linux-arm64`, `proof` | 6.9 | 22.3 | 5.0 |
| the `linux-x64` wheel | 16.3 | 17.6 | 3.9 |
| the `linux-arm64` wheel | 16.7 | 17.7 | 3.9 |
| the `macos-arm64` wheel | 3.9 | 5.5 | 6.6 |
| the whole run | 23 to 26 | 63 | 27 |

Warm, every compile of the four machines came from the cache (5,755 of 5,755),
521 of the Linux wheels' 572 and 468 of the macOS wheel's 522. The module took
33 to 52 seconds to build, with no build folder kept, and the SQL tests, whose
program is DuckDB's second build, 1 minute where they took 13. The whole run
waits for every machine before its wheels. Storage is 1.3 GB, 0.5 of it the old
Windows caches, from 2.67.

### What it came to

Measured on 2026-11-29. The last whole run, `46306507204` on `b858a25`, warm
with every job green, took 23 minutes from start to end (run 11, before: 43).
Minutes per job, warm, before (run 11) and after:

| Job | Before | After |
| --- | --- | --- |
| `macos-checks` | 41 | 22.9 |
| `macos-engine` | 7 | 4.7 |
| `macos-mutate` | 6 | 5.6 |
| `linux`, x64 | 5 | 7.0 |
| `linux`, arm64 | 6 | 6.9 |
| `wheels`, macOS | 4 | 3.9 |
| `wheels`, Linux x64 | 20 | 16.3 |
| `wheels`, Linux arm64 | 16 | 16.7 |
| `codeql` | 5 | 5.9 |

The aim, a warm `macos-checks` at or under 28 minutes, is met; the Python
tests went from 29 minutes in five runs to 11.5. Cold, on the final key (run
`46300063853`), `macos-checks` took 65.1 minutes, the other jobs 16 to 25, and
`codeql`, which builds without the cache, 4.9.
Runner speed varies about twofold between runs. The storage went from 6.88 GB
in 26 caches to 2.3 GB in 9 after a whole run (the cleaning job printed
`storage left: 2.3 GB of 8 GB`). The rest of the numbers are on
[issue #90](https://github.com/glaucis/sqlearn/issues/90).

Not solved:

- sqlearn's own sources are not in the key, so each run compiles what changed
  since the cache was saved, which grows with the engine (#94).
## The Mac

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| `build/module/` | the checkout | `build local module`: Bazel's module, its packages and its map, copied from `//engine/module:site` by `validation/_module.py`, a file only when its bytes changed; `.venv`'s `sqlearn.pth` names it, and the crash report reads its map | what Bazel's site holds | one, about 80 MB | `clean local builds`; `build local module deep` empties it first |
| `build/profiles/` | the checkout | `profile=yes bench local <program>` (`validation/_profile.py`): one folder a program, one recording a run, `<YYYYMMDD-HHMMSS>/` | the program and the run's time | the five newest recordings a program (`KEEP`), and the newest clean one | the profile, at each run (`_prune`); `clean local builds` |
| `dist/` | the checkout (git ignores it) | `build local package`: the wheel Bazel packed (`//engine/wheel:wheel`), copied once its tests and the licence check passed, and `.checked`, its git hash | none: emptied of wheels at each run | one wheel | `build local package`, at each run; `clean local builds` |
| the linters' caches | the checkout's root (git ignores them): `.ruff_cache/`, `.rumdl_cache/`, `.mypy_cache/`, `.coverage` (and `.coverage.*`) and `htmlcov/` | `fmt local python` (ruff's) and `fmt local markdown` (rumdl's), and `just pre-commit` typed in the checkout (the hook's runs in an export of the index, whose caches go with it); mypy's and coverage's by a run by hand in the checkout alone, since the checks run from copies under Bazel | the tool's | the tools' own: none of ours | `clean local builds` |
| `.venv/` | the checkout | `uv sync`, which installs sqlearn editable and compiles nothing (`engine/backend/`) | none | one | nothing; `uv sync` remakes it |
| The cache root | shared by every checkout and worktree of the machine: `sqlearn_cache`, a folder beside the main checkout (`SQ_CACHE` names another; `tools/cache_root.sh` finds it, the justfile and `tools/bin/bazel` pass it on, [the build loop's spec](../specs/archived/build-loop.md)); `just` creates it, even for `just --list`; it is not hidden as `~/.cache` was, so Spotlight indexes it ([setup](setup.md)) | every command of `just` and of `tools/bin/bazel` | the machine | 30 GB (10^9 bytes) on the Mac, 25 GB on the Linux machine and on the Windows VM, one total a machine (Tomas, 2026-12-15: "make it 30+25+25"), for the whole root, every folder of it counted, output bases among them (`TOTAL`, chosen by `sys.platform` from `TOTAL_BY_PLATFORM`, `validation/_stores.py`): past it, after the clean, a warning in the command's output with a `Fix:` line, and nothing more removed | the daily clean, `trim_root`, which `validation/_command.py` runs at the end of a command when `.trimmed` is a day old (`due`), stamping it even when it warns; it removes nothing used within the last hour |
| `.trimmed` | the cache root | the daily clean | none | one file | nothing; its time is the last clean |
| `bazel/` | the cache root (`.bazelrc.cache`'s `startup --output_user_root`): `<MD5 of the workspace's real path>/`, one output base a checkout or worktree, and `install/`, the install bases, one a Bazel version, about 180 MB | every command of `tools/bin/bazel`, every Bazel type of `just` among them | the workspace's path; the Bazel version | one output base a checkout (5.7 to 7.2 GB measured on 2026-12-05 and 2026-12-08); no byte bound | the daily clean removes an output base whose workspace is gone (its `DO_NOT_BUILD_HERE` file names it) and an install base of a version other than the pinned one (`.bazelversion`, read from its `build-label.txt`) unless an output base's `install` link names it while that output base's server runs (the pid in its `server/server.pid.txt` answers a signal 0; on Windows a recorded pid always counts as running), or its folder was created within the last hour (its birth time, else its status-change time), so a client that has just unpacked it keeps it until its server starts; access and modification times do not count, as the judgment reads the files and Bazel dates them ten years ahead; nothing else: a cold one rebuilds DuckDB; by hand, `tools/bin/bazel clean --expunge` |
| `bazel-disk/` | the cache root (`.bazelrc.cache`'s `--disk_cache`) | every build of `tools/bin/bazel`; in `mutate` our objects name their sources by the checkout's absolute path (Mull's mutant ids), which no action's key holds, so one from another checkout makes `//engine:mutate_test` fail naming that path, never pass (`validation/_mutate.py`; Fix: `--disk_cache=` on that command) | the action | 12 GiB on the Mac, 10 GiB on Linux and Windows (2^30 bytes; `.bazelrc`'s `common:macos`, `common:linux` and `common:windows` lines of `--experimental_disk_cache_gc_max_size`, `12G` and `10G`, Bazel's `G` being 2^30, and `BOUNDS`' `12 * 2**30` and `10 * 2**30`; one bound a machine, (Tomas, 2026-12-15: "make it 30+25+25")) and 7 days unused (`_max_age`; 30 until 2026-12-15, Tomas: "change that from 30 days to 7 days") | Bazel itself, when its server has been idle 5 minutes, and the daily clean of `ac/` and `cas/`, oldest file first; after a merge into `main` that passed the loop, `just clean merged` empties it whole, the output base kept ([ADR 0105](../adr/0105-the-clean-after-a-merge.md)) |
| `bazel-repo/` | the cache root (`.bazelrc.cache`'s `--repository_cache`): the downloads (`content_addressable/`) and the repo contents cache (`contents/`) | `tools/bin/bazel fetch //...`, and any command that fetches | the download's SHA-256 | 4 GB (10^9 bytes; 10 GB until 2026-12-15) of `content_addressable/` (`BOUNDS`), on every machine; `contents/` is Bazel's: entries unused for 14 days (`--repo_contents_cache_gc_max_age`, its default); in practice what `MODULE.bazel.lock` and `uv.lock` name for this machine, the rule sets, rules_python's three interpreters and the wheels of `sqlearn_pypi`, Mull's two archives (`@sq_mull`) and MathJax's two npm tarballs (`@sq_mathjax`); about 1,672 MB on 2026-12-04; `bazel fetch --all`, which filled 13 GB, is never run | the daily clean of `content_addressable/`, oldest file first; Bazel, `contents/` |
| uv's sqlearn wheels | shared, in `uv cache dir` (`<root>/uv`) (`sdists-v11/editable/`, the bucket of this uv version: after a uv upgrade this row reads 0 and "the rest" takes it; it counts every project's editable builds) | `uv sync`, one a commit | the commit | ten a checkout, the newest alone after a green `verify` | every command, `verify local` when it passes, `clean local stale` |
| uv's cache, the rest | the cache root, `uv/` (`UV_CACHE_DIR`, set by the justfile and `tools/fetch.sh`), less the sqlearn wheels | every project run through `just`; the DuckDB builds benchmark's official wheel | uv's | 3 GB on the Mac, 2 GB on Linux and Windows (10^9 bytes, `BOUNDS`; 10 GB until 2026-12-15) | the daily clean, whole entries: an unpacked wheel under `archive-v0/` or a build under `builds-v0/` goes whole or stays; uv's other folders are left alone |
| `tools/.pixi/` | the checkout | `bash tools/fetch.sh`: the locked tools ([ADR 0084](../adr/0084-the-tools-are-locked-by-pixi.md)), and `tools/bin/`, the links to the chosen ones | `tools/pixi.lock` | one, about 1 GB | nothing (pixi replaces what the lock changed; `bash tools/fetch.sh` remakes it) |
| `tools/.pixi-bin/` | the checkout | `bash tools/fetch.sh`: pixi, gitleaks, Bazel and buildifier | `tools/checksums.txt` | one of each, 148 MB | nothing (`bash tools/fetch.sh` replaces them) |
| pixi's cache | the cache root, `pixi/` (`RATTLER_CACHE_DIR` and `PIXI_CACHE_DIR`, set by `tools/fetch.sh`); a new worktree's `bash tools/fetch.sh` fills its own `tools/.pixi` from it, nothing downloaded | `bash tools/fetch.sh` | the package | 2.5 GB on the Mac, 2 GB on Linux and Windows (10^9 bytes, `BOUNDS`; 4 GB until 2026-12-15) | the daily clean, whole `pkgs/` entries with their `.lock` file |
| `.bazelrc.cache` | each checkout's root (git ignores it, with `.bazelrc.cache.*`) | `tools/bin/bazel`, before every command, by `tools/bazel_cache_rc.sh <checkout>`: `startup --output_user_root`, `--disk_cache` and `--repository_cache` (and `--repo_env=SQ_CACHE` until part 5 of [the build loop](../plans/archived/2026-12-10-build-loop.md) took DuckDB's ccache away, the one repository rule that read it), which `.bazelrc` reads by `try-import`; rewritten only when its text changes, so Bazel's server stays | the root's path | one file | nothing: never edited by hand; Windows, which has no wrapper yet, has `bazel.yml`'s jobs call the script |
| `compile_commands.json` | the checkout's root (git ignores it) | `just build local database`, by hand (`tools/bin/bazel run //engine/bazel:compile_commands`, part 6 of [the move to Bazel](../specs/archived/bazel.md)): clangd's compile database from Bazel's own compile lines, one entry a unit of the clang-tidy tests, its `directory` the checkout's output base's execution root | the units' lines in the flavour the command names (`dev` by default) | one file, about 160 KB for 53 entries (2026-12-06) | nothing: the next run rewrites it; by hand, `rm`; `.clangd` reads it (`CompilationDatabase: .`, part 7) |
| `.cache/` | the checkout's root (git ignores it) | clangd, its background index, when it reads the root's `compile_commands.json` (`.cache/clangd/index/`, beside the database it reads) | one shard a file indexed | one shard a file of the database and the headers they read | nothing: clangd replaces a file's shard when it indexes the file again, and leaves a deleted file's; by hand, `rm -rf .cache` |
| the benchmarks' records and the logs | `sqlearn-checks` in git's common directory | `bench local` (`bench-<name>.json`, `profile-<name>.json`, `validation/_bench.py`), and every command's closing table (`logs/`, `validation/_command.py`) | the benchmark's or profile's name; the command's time | each benchmark's and profile's newest records (`KEPT`), the ten newest logs (`LOGS`) | the benchmarks and the commands; `clean local stale`, any other entry (an old check's record) |
| the record of passes | `sqlearn-checks/passes/` in git's common directory, shared by every worktree (the row above does not count it) | `just loop` (`validation/_passes.py`'s `record`): one `<tree>.json` a tree that passed, naming the platforms it passed on (`macos`, `linux-arm64`, `windows-arm64`), written under the folder's `.lock` and moved into place | the tree's name (`git write-tree` of the working files, or a commit's tree) | the 500 newest records (`KEEP`), none older than 90 days (`DAYS`), by when each was last written | the loop; the daily clean and `clean local stale` (`trim_passes`, `validation/_stores.py`) |
| `sq-check-*` | shared, the system's temporary folder (`tempfile.gettempdir()`, `TMPDIR` on macOS) | a Bazel check (`engine/bazel/check_main.py`'s `copy_root`) whose own scratch folder has a settings file above it (`.git`, `pyproject.toml` and the others of its `UPWARD`): its read-only copy of the files it checks, `sq-check-<random>/root/` | one a check | one a check while it runs; a check stopped before its end leaves its copy | the check, at its end; `clean local stale`, a copy made more than 24 hours ago (its own folder's time: `root`'s is the copied folder's), one it cannot remove left for the next time (`validation/_stores.py`, ruling 14 of part 7a) |

The Mac's table names each store as `stores()` in `validation/_stores.py`
does: its first column is that name.

The cache root and its folders (the rows from "The cache root" to "pixi's
cache", less `tools/.pixi/` and `tools/.pixi-bin/`, which are each checkout's)
are built: part 1 of
[the build loop](../plans/archived/2026-12-10-build-loop.md). The old
`~/.cache/sqlearn` (the old Bazel stores and ccaches) was removed on Tomas's
word (2026-12-10); `~/.cache/uv` and `~/Library/Caches/rattler` are every
project's, and stay: uv run outside `just` still reads `~/.cache/uv`.

The whole root, every folder of it, is measured after the daily clean; past its
machine's total (`TOTAL`: 30 GB on the Mac, 25 GB on the Linux machine and the
Windows VM) the command's output carries a warning whose `Fix:` line says to
remove the worktrees you no longer use, whose output bases the next daily clean
then removes, or to lower a bound in `BOUNDS`, and that the clean checks again
in a day. The stamp is written all the same. The bounds, the build loop's spec's
until 2026-12-15, now one set a machine (Tomas, 2026-12-15: "make it 30+25+25"),
fit the totals with an output base: the Mac's (12 GiB, 4, 3 and 2.5 GB, 29.4 GB
with a 7 GB output base) in 30 GB; the Linux machine's and the Windows VM's (10
GiB, 4, 2 and 2 GB, 24.7 GB with a 6 GB output base) in 25 GB, where a 7 GB
output base would pass it by 0.7 GB and the warning come daily until a
checkout's base is removed. The clean never removes a file used in the last
hour, but for the retired ccaches above.

Bazel's sizes are in its own units: `12G` and `10G` in `.bazelrc` are 12 and 10
× 2^30 bytes, as its `ByteSizeConverter` reads `K`, `M`, `G` and `T`
(multipliers 1024, 1024², 1024³ and 1024⁴, read from the pinned 9.3.3's server
jar). `BOUNDS` holds the disk cache to the same 12 GiB (Mac) or 10 GiB; its
other bounds, and `TOTAL`, are in GB of 10^9 bytes.

uv keeps one built copy of sqlearn for every commit built, under
`sdists-v11/editable/<a folder for each project path>/<a folder for each copy>/`,
and removes none: 630 of them, 8.2 GB, on 2026-11-30 (#93). `trim`
(`validation/_stores.py`) removes the oldest: a passed `verify` leaves the
newest alone, since the builds before it are of no more use; between two green
runs at most ten stay, the failed ones being those that are being fixed. The
cache is every project's, so only a real folder that holds a wheel of sqlearn
goes, and never the one uv's own record (`revision.rev`) names. A command's trim
takes only its own checkout's copies, known by the wheel: the build backend's
editable wheel (part 7), a few kilobytes, whose `sqlearn.pth` names the
checkout's `src` first; before it, scikit-build-core's, about 13 MB, whose
`_editable` module names `src/sqlearn/`. No `uv cache` command is run that
changes the cache or waits for its lock: the first real cleaning, on 2026-11-29,
ran `uv cache clean sqlearn` inside a `uv run`, which holds that lock, and
failed after 300 seconds; run on its own it did not reach the builds. It only
asks uv where the cache is (`uv cache dir`).

## The Linux machine

Linux arm64 is built and tested on this Mac in a machine of Apple's `container`
([ADR 0091](../adr/0091-linux-arm64-is-built-on-the-mac-too.md), part 3 of
[the build loop](../plans/archived/2026-12-10-build-loop.md);
`just test linux-vm ...`, `validation/_linux_vm.py`). Its stores are the
machine's own disks, never the Mac's folders, so nothing it writes reaches the
Mac's tools, Bazel or caches. A volume is a sparse ext4 disk image the size of
its bound, in
`~/Library/Application Support/com.apple.container/volumes/<name>/volume.img`;
the file grows to the most the volume held and does not shrink when files are
deleted inside it, so a volume's bound is also the most it can take on the Mac.
Each checkout (the main one and every worktree) has its own set of four overlay
volumes, named by a hash of its path, and carries its path as the label
`checkout`.

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| `sqlearn-linux-cache` | a volume of `container`, mounted in the machine at the Mac's cache root path (`<main checkout>/../sqlearn_cache`, or `SQ_CACHE`), so `tools/bazel_cache_rc.sh` writes the same `.bazelrc.cache` bytes; the machine's Bazel output bases, disk cache, repository cache, uv's and pixi's caches and uv's Python (below) | the first start of the machine (`volume_args`), one volume for every checkout | the same as the Mac's rows | 60 GB, the volume's size (`CACHE_BOUND`), the spec's; the root's own bounds hold inside it (the Linux row of `BOUNDS_BY_PLATFORM`, and `TOTAL` of 25 × 10^9 bytes since 2026-12-15, (Tomas, 2026-12-15: "make it 30+25+25"), well under the volume's 64.4 × 10^9) | the daily clean, run inside the machine at the end of each `just` command against the root the command finds, which is this volume (`_command._trim_root`, part 1's, the same rows as the Mac's cache root); the Mac cannot read it. Removed whole by hand: `container volume delete sqlearn-linux-cache` with the machine stopped; `just clean merged` empties its disk cache inside and then trims the volume from a one-off root container with `CAP_SYS_ADMIN` (`trim_args`), giving the freed blocks back to the Mac (39.1 to 18.0 GB in its trial, ADR 0105) |
| `sqlearn-linux-<hash>-pixi` | a volume, mounted at the checkout's `tools/.pixi` (the locked tools for Linux arm64) | the first start, then `bash tools/fetch.sh` in the machine | `tools/pixi.lock` | 8 GB (`OVERLAYS`); about 1.7 GB measured on 2026-12-10 | the Mac's daily clean removes the volume of a checkout that no longer exists, whose `checkout` label names a path that is gone (`_linux_vm.clean`, called by `_command._trim_root` once a day, each `container` call time-bounded, the machine's lock taken without waiting: a run holding it skips the clean); a checkout under `/Volumes/<disk>` whose disk is not mounted is away, not gone, and keeps its volumes; a volume made before the label has none and stays: `container volume delete <name>` by hand. A volume a machine mounts is refused by `container` itself (checked on 1.7.1, 2026-12-11) and left for the next day |
| `sqlearn-linux-<hash>-pixi-bin` | a volume, mounted at `tools/.pixi-bin` (the tools' own binaries, Linux's) | as above | `tools/checksums.txt` | 2 GB (`OVERLAYS`); 208 MB measured on 2026-12-10 | as above |
| `sqlearn-linux-<hash>-venv` | a volume, mounted at `.venv` (the machine's environment: Linux's wheels) | `uv sync` in the machine | `uv.lock` | 4 GB (`OVERLAYS`) | as above |
| `sqlearn-linux-<hash>-build` | a volume, mounted at `build` (`build/module/` for Linux, profiles) | `just build local module` in the machine | what Bazel's site holds | 4 GB (`OVERLAYS`) | as above |
| uv's Python | the cache volume, `uv-python/` in the cache root (`UV_PYTHON_INSTALL_DIR`, set for every command in the machine, `_exec`); about 90 MB | `uv sync` in the machine | the Python version | inside the cache volume's 60 GB, which the cache root's total warning covers; not one of the daily clean's bounds | by hand: `rm -rf <cache root>/uv-python` in the machine; uv fetches it again |
| the image `sqlearn-linux:<tag>` | `container`'s image store (the content store and snapshots under the data folder below), 88 MB built; Ubuntu 24.04's base image beside it, 96 MB unpacked | the first run after `tools/linux-vm/Containerfile` or `image.txt` changes (`build_args`); the tag is a hash of both | the tag | one current tag per checkout (a hash of its Containerfile and pins), plus the one the machine was made from | the Mac's daily clean removes every tag of `sqlearn-linux` but this checkout's current one and the one the machine was made from (`_linux_vm.clean`; `container image delete` does not refuse an image a machine was made from, checked on 1.7.1, 2026-12-11, so the clean keeps it itself); another checkout's older image goes at the clean of a checkout whose own tag differs, and is built again when that checkout next runs. The base image stays; by hand, `container image delete docker.io/library/ubuntu@sha256:...` |
| the machine's root file system | `containers/sqlearn-linux/` in the data folder below: the machine's own writable layer, about 2 GB on 2026-12-10, kept across stops (a stop returns the machine's 8 GB of memory, not its disk) | the first run (`create_args`) | the machine's name | none of ours: the checkout, the caches and uv's Python are on shared folders or volumes, so it holds what `apt` and `/tmp` hold | the machine, made again when the checkout or the image changes (`_ready`: `container rm`); by hand, `container rm sqlearn-linux` |
| `container`'s data folder and kernel | `~/Library/Application Support/com.apple.container/`: `volumes/`, `containers/`, `content/`, `snapshots/`, and `kernels/` with the kernel `vmlinux-6.18.56-208-debug` (29 MB); 10 GB on 2026-12-10 | Apple's `container` (`container system start --enable-kernel-install`, [setup](setup.md)) | the tool's | the sum of the rows above, the kernel 29 MB | the rows above; nothing else is removed, and the service stays up, started once by Tomas |
| `~/Library/Caches/sqlearn-linux.lock` | the user's caches, no checkout's | a run in the machine (`lock_path`): the lock every checkout and cache root share, there being one machine | the machine's name | one empty file | nothing; by hand, `rm` it with no run in progress |

An earlier version of the machine's code left an empty `.linux-vm.lock` in the
cache root; it was removed on 2026-12-11, and nothing makes it now.

The machine shares the checkout, so its commands' closing tables go to the same
`sqlearn-checks/logs/` in git's common directory as the Mac's (the row "the
benchmarks' records and the logs" above): the ten newest are kept between both,
not ten each.

`just clean linux-vm` runs the Mac's part of this clean now (`_linux_vm.clean`,
the volumes and images above), whatever the day; `dry=yes` says what it would
remove.

## The Windows machine

Windows arm64 is built and tested on this Mac in the Parallels VM "Windows 11"
([ADR 0092](../adr/0092-windows-arm64-is-built-on-the-mac-too.md), part 4 of
[the build loop](../plans/archived/2026-12-10-build-loop.md);
`just test windows-vm ...`, `validation/_windows_vm.py`; its set-up in
[setup](setup.md), "The Windows machine"). Its stores are on its own disks:
nothing of the Mac is shared with it, and the working files cross by a push over
SSH. The Dev Drive `D:` (ReFS, 128 GB, `hdd1`) holds the clone, the cache root
and Bazel's output root, so their sum is bounded by it, whatever each row's own
bound.

Its caches are cleaned inside it, never by waking it for the Mac's daily clean:

- **At the end of every `just` command in it**, while it is awake, the daily
  clean (part 1's `trim_root`, when `.trimmed` is a day old) runs against the
  cache root the command finds, `D:\sqlearn_cache`, and judges Bazel's output
  bases in `D:/sqb`, which every command there is told by
  `SQ_BAZEL_OUTPUT_ROOT` (`_windows_vm._line`). An output base's `install` is
  a Windows junction, not a symbolic link: the clean follows it
  (`Path.is_junction`), so an install base a running server uses stays.
- **On demand, `just clean windows-vm`**: the machine is woken (resumed, or
  started when stopped), a `just.exe` an earlier run left running is ended with
  its tree, as before a run's carry, then
  `uv run --locked python -m validation._stores --trim-root` runs in its clone
  (the same clean, due or not), and it is put back as it was found (suspended,
  shut down, or left running). It runs the clone's code as last carried: a clone
  older than the clean lacks `--trim-root`, and the failure's `Fix:` line says
  to run a command there first. Then a machine that was found stopped, and shut
  down again, has its disks compacted (below); any other is not, said with a
  `Fix:` line.
- **The Mac's daily clean compacts its disks when due**: once a week
  (`.windows-compacted`), and only when the machine is stopped, with
  Parallels' own `prl_disk_tool compact --hdd <disk>` for each disk
  `prlctl list -i` names, never its `--force` (which drops a suspended
  machine's state). A suspended or running machine is never woken, shut down
  nor compacted: the clean says so once, with a `Fix:` line, and tries again a
  week later. Nothing runs while a run holds the machines' lock, nor where
  Parallels is not installed. It says so as it starts: a compaction may take
  minutes and holds the end of the command that found it due; it runs in a
  session of its own, so a Ctrl-C leaves it to finish rather than stopping it
  halfway, says so, and ends the command with 130; a disk past its hour is left
  to finish, and no other disk starts beside it.
- **Nothing wakes or compacts the machine while a compaction still runs**: a
  compaction left to finish (a Ctrl-C, a disk past its hour, a SIGTERM)
  outlives the machines' lock, so a run, `just clean windows-vm` and the daily
  compaction first ask `ps` whether a `prl_disk_tool compact` names one of the
  machine's disks, and refuse with a `Fix:` line while one does
  (`_windows_vm.compacting`).

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| the disk `hdd0` | `~/Parallels/Windows 11.pvm/harddisk.hdd`, an expanding image: Windows on `C:`, Visual Studio's Build Tools (with its C++ CMake tools, 50 MB, and its AddressSanitizer, 999 MB, added by part 4's first runs), Git for Windows, uv, just (ccache, 3.5 MB in `C:\Users\tomas\.local\ccache`, was removed with its `Path` entry on 2026-12-12, part 5 of the build loop), the user's profile (uv's own Python 3.12.16 among it, in uv's default place `C:\Users\tomas\AppData\Roaming\uv\python`, 65 MB, seen 2026-12-11; uv's cache is not here but in the cache root, `UV_CACHE_DIR` set for every command, `_windows_vm._line`: a first trim's 427 MB at `C:\Users\tomas\AppData\Local\uv\cache`, made before that, was removed on 2026-12-11) | Parallels, at the VM's making (before sqlearn) | the VM | 256 GB, the disk's size; 34 GB on the Mac on 2026-12-11 (`du`); the image grows to the most written | the compaction (above), weekly when the machine is stopped, or `just clean windows-vm` run with it stopped; Parallels also compacts it while it runs (`online-compact=on`, as `prlctl list -i` says) [unverified: how much that gives back, not measured]; `just clean merged` restarts the VM, retrims `C:` and compacts it (ADR 0105) |
| the disk `hdd1`, the Dev Drive `D:` | `~/Parallels/Windows 11.pvm/harddisk1.hdd`, an expanding image, 4.7 GB on 2026-12-11 after part 4's first runs (`du`) | `prlctl set --device-add hdd --type expand --size 131072 --online-compact on` ([setup](setup.md)) | the VM | 128 GB (137,371,844,608 bytes formatted), the disk's size; it holds the three rows below | as `hdd0`'s; `just clean merged` empties `D:\sqlearn_cache\bazel-disk`, restarts the VM (ReFS frees deleted blocks only then), retrims and compacts it (53.7 to 35.8 GB in its trial, ADR 0105) |
| `D:\sqlearn_cache` | the machine's cache root (`SQ_CACHE`, set for every command, `_windows_vm.CACHE_ROOT`): Bazel's disk and repository caches, uv's and pixi's caches, as the Mac's | every `just` command in the machine | the same as the Mac's rows | the Windows row of `BOUNDS_BY_PLATFORM` and `TOTAL`, 25 GB with its warning, as the Linux machine's: with the clone and `D:/sqb` it fits the 128 GB disk | the daily clean inside it at a command's end, and `just clean windows-vm` (above) |
| `D:/sqb` | Bazel's output root in the machine (`startup --output_user_root`, the home `.bazelrc` below): one output base for the one clone, and `install/`, the install bases, one a Bazel version | every Bazel command in the machine | the clone's path; the Bazel version | one output base (the Mac's measure 5.7 to 7.2 GB) and the pinned version's install base; no byte bound | the daily clean inside it and `just clean windows-vm`: an output base whose workspace is gone, an install base of another version that no running server uses (on Windows a recorded pid always counts as running, so one used by an output base with a server pid recorded stays); by hand, `tools/bin/bazel clean --expunge` in the clone |
| the clone `D:\src\sqlearn` | the machine's own clone of the repository, its submodules checked out at their pins, and its `.venv` (Windows' wheels, made by `uv sync` or by the trim's `uv run`; 432 MB on 2026-12-11) | Tomas's set-up; each run's carry (`git push` into `refs/sqlearn/run`, then a forced checkout, the submodules updated and `git clean -ffd`) | the commit carried | one clone (1.8 GB with its `.venv` on 2026-12-11); each run's snapshot commit replaces the last in the one ref, the older ones unreachable; `.venv` one environment, remade by `uv sync` to `uv.lock` | each carry removes untracked files (not ignored ones: Bazel's links, `.venv`); git's own `gc` prunes unreachable snapshots after its two weeks; by hand, remove and clone again |
| the home `.bazelrc` | `%USERPROFILE%\.bazelrc` in the machine | each run, replaced whole by `engine/bazel/windows_runner.bazelrc` with `startup --output_user_root=D:/sqb` when its text differs (`_windows_vm.home_bazelrc`): sqlearn owns the file | the runner file's text | one file | nothing; never edited by hand, its next run writes it back |
| Parallels' suspend image | inside `~/Parallels/Windows 11.pvm/`: `{<uuid>}.mem`, the saved memory of the suspended machine (3.1 GB on 2026-12-11), with its configuration's saved state and `suspended.png` | `prlctl suspend` at the end of every run and clean that woke it | none | the machine's memory, 8 GB | Parallels, at the next resume or start |
| the snapshots in the Mac's object store | the Mac checkout's git objects: each run's commit of the working tree, through a temporary index, reachable from no ref | `_windows_vm.snapshot`, at a run whose tree differs from `HEAD` | the tree | the changed files' objects a run | git's own `gc`, after its two weeks (`gc.pruneExpire`) |
| the key and the known hosts | `~/.config/sqlearn/windows_vm_key` (ed25519) and `windows_vm_key.pub`; `~/.config/sqlearn/known_hosts`, the machine's host key; never `~/.ssh` | the set-up (the key), the first ssh of `just`'s (the host key, `StrictHostKeyChecking=accept-new`, under `HostKeyAlias=sqlearn-windows-vm`) | the name `sqlearn-windows-vm`, not the address (the set-up's proof left one line under `10.211.55.5`) | three small files, one host line under the name | nothing; by hand, the name's line of `known_hosts` when the machine's host key changes |
| `.windows-compacted` | the Mac's cache root | the Mac's daily clean when the compaction was due, compacted or not; `just clean windows-vm` when it compacted | none | one file | nothing; its time is the last compaction or the last week it was skipped |
| the set-up's leftovers | none now: `C:\ProgramData\sqlearn-setup\`, `C:\Program Files\uv`, `C:\Program Files\just` and Visual Studio's `dd_*.log` files in `%TEMP%` were deleted on 2026-12-11 ([setup](setup.md)), the two folders also taken off the machine's `Path`; checked after (`Test-Path` false, `%TEMP%` 43 MB) | the set-up's two agents and Visual Studio's installer ([setup](setup.md)) | none | 0 | done by hand; nothing to clean |

The machines' lock, `~/Library/Caches/sqlearn-linux.lock`, is the Linux
machine's row: a Windows run and clean hold the same one.

