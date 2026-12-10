---
type: architecture
tags: [caches, build-folders, cleaning, github-actions, stores]
summary: "Every cache and build folder of sqlearn, on GitHub and on the Mac, with where it is, what creates it, its key, its bound and what removes it."
related: [docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/specs/archived/actions-and-caches.md, docs/architecture/setup.md]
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
but the benchmarks' and profiles' and `logs/`. `clean local stale` removes them
once, and their rows are gone from the table.

## GitHub

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| Build caches of the workflows before | Actions cache | no longer | `build-<os>-<arch>-<job>-<hash>`, and the same with `-partial` | none: nothing writes them | the cleaning: on `main` once `main` holds a Bazel entry of its place (below), at once of another ref or of a place the table does not have; GitHub, after 365 days unused, and past the 50 GB limit (below) |
| DuckDB's layer of the old workflows | Actions cache | no longer: a passed `proof` on `main` that found none, until part 7b's task 13 (#106) | `duckdb-<place>-<hash>` | none: nothing writes them | the cleaning (`clean.yml`, `just clean local caches`): on `main` once `main` holds a Bazel entry of its place, at once of another ref or of no place, as the wheels' container's (`duckdb-manylinux-*`) |
| sqlearn's layer of the old workflows | Actions cache | no longer: each passed run of a whole machine on `main`, until part 7b's task 13 (#106) | `sqlearn-<place>-<slot>-<run>-<attempt>` | none: nothing writes them | the cleaning, as DuckDB's layer |
| Bazel's caches | Actions cache | `bazel.yml`'s job `bazel`, however the run ended, when it added a file (`just runner bazel changed`, `validation/_bazel_runs.py`) | `bazel-<place>-<run>-<attempt>`, a place macOS's, Linux's or Windows' (`bazel-macos-arm64-…`, part 7b's task 11, on `xcode-27`; `bazel-windows-x64-…`, `bazel-windows-arm64-…`, part 8; on Windows `~` is the user's profile, `USERPROFILE`, for `actions/cache` and Bazel alike, which `//engine/bazel/toolchain/probe/windows:shell_test` holds), restored as the newest that begins `bazel-<place>-`, on this ref, else `main`'s (and by `site.yml`, Linux x64's, read alone: it saves none) (`main`'s first run on each place after the merge is cold, DuckDB's step about 14 min on x64 and 7 on arm64; a branch's entries, about 1.5 GB, go after 7 days unread); its three paths `~/.cache/sqlearn/bazel-disk-cache`, `~/.cache/sqlearn/bazel-repository-cache/content_addressable` (the downloads, never `contents/`) and `~/.cache/sqlearn/duckdb-ccache` | one a place and ref: the newest saved; about 2 GB an entry as GitHub counts it, past which it is brought to Tomas before the next save (measured 2026-12-05 after a whole run: 805 MB on x64, 733 MB on arm64, restored in 7 to 10 s; after a full-tier run, `-f tier=full`: 0.99 GB on x64, 0.91 GB on arm64; on Windows, measured 2026-12-06 by part 8b with DuckDB's step: 0.86 GB on x64 and 0.85 GB on arm64 after a by-change run, 0.97 and 0.96 GB after a full-tier run, measured again on `0b8bdcc`'s full-tier runs, 0.97 and 0.96 GB; DuckDB's step's ccache 0.4 GiB of them; on macOS, measured 2026-12-08 by part 7b's task 11: 0.57 GB after the cold by-change run 47964469628 (DuckDB's step about 15 min cold), 0.57 GB after the warm one 47973620092; 1.19 GB after the full-tier run 47992085150; 0.67 GB after a by-change run that follows a full one, 48003267752); after a whole by-change run that passed (the default patterns `//...`, and the wheel where the place builds one: Windows builds none), the disk cache loses each entry the run did not read or write (`just runner bazel prune`), so a by-change run after a full one drops the full rows' files (0.79 GB on x64, 0.75 GB on arm64, measured 2026-12-05; before Tomas, the index plan's "Waiting on Tomas"); a run of fewer targets, and a full-tier run, prune nothing, as each would drop the other targets' results; `changed` names the files it counts | the cleaning, which `bazel.yml` calls last: the older of a place and ref, one of a place the table does not have, and one not read for 7 days wherever it is |
| Bazel's output root on a Windows runner | the runner, `C:/sqb` (`startup --output_user_root` of `engine/bazel/windows_runner.bazelrc`, which `bazel.yml` copies to the runner's home `.bazelrc`; short for MSVC's 260-character paths), Bazel's install base among it, as `--output_user_root` puts it there; DuckDB's step's build folder in the output base itself, `_duckdb` (`engine/bazel/duckdb/step.bzl`), made afresh at each run of the step and removed when it passes | every command of `tools/bin/bazel` in `bazel.yml`'s Windows jobs (part 8) | the checkout's path, a folder of it under the root, as on the Mac | one a job | the runner, thrown away when the job ends; a developer's Windows machine (none today) would need the same home file, and would clean it with `tools/bin/bazel clean --expunge` |
| The locked tools' packages | Actions cache | `prepare`, from `766c670` to its removal on 2026-12-02 | `tools-<place>-<hash>` | none | not created: each job fetches the tools afresh, in 3 to 10 s; unpacking the cache took longer than that (run 46779747772, #92); an old one is deleted by the cleaning |
| The manylinux image | the runner's Docker | a Linux wheel's job (`validation/_manylinux.py`, pulled by the digest in `tools/images.txt`) | the digest | one | it goes with the runner |
| CodeQL's caches | Actions cache | `codeql-action` | the commit | none | not created (`trap-caching: false`); an old one is deleted by the cleaning |
| uv's caches | Actions cache | `setup-uv` | `uv.lock` | one per `uv.lock` | not created (`enable-cache: false`); an old one is deleted by the cleaning |
| Artifacts | the run | `bazel.yml` (the build events and test logs, `bazel-<place>-<run>`; the table `just` prints, `bazel-<place>-tested`; the wheel and the module's map, with a version the release's map and build line, `wheel-<place>-<run>`; the module lock, `lock-<place>`) | the run | three or four a job | 7 days (`retention-days`) |
| The site's Pages artifact | the run | `site.yml` (`upload-pages-artifact`) | the run | one a run | that action's or GitHub's retention (`retention-days` not set) |
| Runs and logs | the run | each run | the run | none | GitHub: 90 days |

The cleaning keeps and deletes as the table says, a tie going to the greater id.
It prints the storage left and fails when more than 8 GB is left (`LIMIT_GB`,
`validation/_github_caches.py`). The repository's settings keep a cache 365 days
unused and allow 50 GB: Tomas set both on 2026-11-29, and the API still gave
both on 2026-12-08 (`gh api repos/glaucis/sqlearn/actions/cache/storage-limit`,
`max_cache_size_gb`; `…/retention-limit`, `max_cache_retention_days`). Without
these settings GitHub's defaults are 10 GB and 7 days unused. Whether a public
repository's cache outlives 90 days is not established (one of GitHub's pages,
read that day, gives 90 days as the most a public repository can set; the API
took 365; issue #90).

The cache's own 10 GB is free on every plan; storage past it is charged
monthly, by the month's peak, which GitHub allows only on a paid plan (the
organisation is on Team) and within the Actions budget. The organisation's
Actions budget is $0 with further use prevented (re-read 2026-12-08, `gh api
organizations/glaucis/settings/billing/budgets`), so the cache turns read-only
once storage passes 10 GB: runs still restore, and save nothing, until the next
billing cycle. Under the 50 GB limit GitHub evicts nothing for size; past it, it
evicts the least recently used caches. Raising the budget would make the 50 GB
usable, at a cost; nothing here asks for it.

A run restores caches saved on its own ref or on the default branch, `main`; a
run started by a pull request also its base branch's. Never a sibling's, nor
the branch a branch was made from: a branch of a branch starts from `main`'s
entry, and compiles what differs from `main` (GitHub's dependency-caching page,
"Restrictions for accessing a cache", read 2026-12-08). `bazel.yml` runs by hand
alone, so the pull request's rule does not reach it.

Right after part 7's merge `main` holds no Bazel entry of any place: `site.yml`,
which reads Linux x64's and saves none, builds DuckDB's step cold until a
`bazel.yml` run on `main` saves one, and the old workflows' layers on `main`
stay until `main` holds a Bazel entry of their place. Windows is staged (#89),
so its `build-Windows-*` layers on `main` go at the first Windows `bazel.yml`
run on `main`, or after GitHub's 365 days unused.

Bazel's caches depart from the rule of the two layers below, that a branch saves
nothing: `bazel.yml` is proven on a branch (part 4 of
[the move to Bazel](../specs/archived/bazel.md)), so each place's newest entry
on each ref stays. A clean started from `main` while that runs, whose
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
entry a run (above) holds DuckDB's ccache since. The cleaning deletes them as
kinds no rule keeps: at once on another ref or of a place the table does not
have, and on `main` once `main` holds a Bazel entry of their place, which the
first run of the merged code on `main` saves; until then the old workflows still
on `main` read them.

A release's wheels are compiled with no cache (spec §6.6): `release.yml` calls
`bazel.yml` with `cold`, which restores and saves no entry, turns Bazel's disk
cache off in the runner's home `.bazelrc` and tells each of DuckDB's ccache
stores to compile through (`disable = true` in its `ccache.conf`).

On Windows, DuckDB's step (`:step_msvc`) compiles through ccache: its objects
carry no debug information (`CMAKE_MSVC_DEBUG_INFORMATION_FORMAT` empty in the
step's project, `engine/bazel/duckdb/CMakeLists.txt`), and ccache knows `cl`
by its content (`CCACHE_COMPILERCHECK=content`). ccache is ccache's official
zip for the runner's processor, pinned by its SHA-256 (`just runner tools`), in
the runner's tool cache, which the job leaves behind; its store is DuckDB's
ccache (the Mac's table, below), saved in Bazel's entry.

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
| uv's sqlearn wheels | shared, in `uv cache dir` (`sdists-v11/editable/`, the bucket of this uv version: after a uv upgrade this row reads 0 and "the rest" takes it; it counts every project's editable builds) | `uv sync`, one a commit | the commit | ten a checkout, the newest alone after a green `verify` | every command, `verify local` when it passes, `clean local stale` |
| uv's cache, the rest | shared, `uv cache dir`, less the sqlearn wheels | every project; the DuckDB builds benchmark's official wheel (its `--isolated` environment is a temporary folder uv removes itself) | uv's | none | nothing; Tomas runs `uv cache prune` |
| `tools/.pixi/` | the checkout | `bash tools/fetch.sh`: the locked tools ([ADR 0084](../adr/0084-the-tools-are-locked-by-pixi.md)), and `tools/bin/`, the links to the chosen ones | `tools/pixi.lock` | one, about 1 GB | nothing (pixi replaces what the lock changed; `bash tools/fetch.sh` remakes it) |
| `tools/.pixi-bin/` | the checkout | `bash tools/fetch.sh`: pixi, gitleaks, Bazel and buildifier | `tools/checksums.txt` | one of each, 148 MB | nothing (`bash tools/fetch.sh` replaces them) |
| pixi's cache | shared, pixi's own folder (`RATTLER_CACHE_DIR`, `PIXI_CACHE_DIR`, else the system's cache folder, `rattler/cache`) | `bash tools/fetch.sh`, and any project of pixi's | the package | none | nothing; Tomas runs `tools/.pixi-bin/pixi clean cache` |
| Bazel's output base | shared, under `~/.cache/sqlearn/bazel` (`.bazelrc`'s `startup --output_user_root`): `<MD5 of the checkout's real path>/`, one a checkout; the install base beside it is shared and is the next row, not counted in this one | every command of `tools/bin/bazel`, every Bazel type of `just` among them | the checkout's path | one a checkout (this one's 5.7 GB on 2026-12-05, after part 5's full tier: every flavour's folder, the sanitized DuckDB's 615 MB among them; 7.2 GB on 2026-12-08) | nothing: no `just` command removes it, as a cold one rebuilds DuckDB; by hand, `tools/bin/bazel clean --expunge` |
| Bazel's install base | shared, `~/.cache/sqlearn/bazel/install/` | the first command of each Bazel version: Bazel unpacks itself there, its embedded JDK included | the Bazel version | one a version, about 180 MB; an old version's stays when the pin moves | nothing; by hand, an old version's folder goes with `rm -rf` (`clean --expunge` keeps it) |
| Bazel's disk cache | shared, `~/.cache/sqlearn/bazel-disk-cache` (`.bazelrc`'s `--disk_cache`) | every build of `tools/bin/bazel`; in `mutate` our objects name their sources by the checkout's absolute path (Mull's mutant ids), which no action's key holds, so one from another checkout makes `//engine:mutate_test` fail naming that path, never pass (`validation/_mutate.py`; Fix: `--disk_cache=` on that command) | the action | 10 GiB, and 14 days unused (`--experimental_disk_cache_gc_max_size`, `_max_age`); 8.7 GB on 2026-12-05 after part 5's full tier on this Mac, every flavour in it; 10.4 GiB on 2026-12-08, a little past the bound, as the server is seldom idle 5 minutes on a working day | Bazel itself, when its server has been idle 5 minutes (`--experimental_disk_cache_gc_idle_delay`, its default); seen to run on 2026-12-08 in a scratch cache, a 1 MB bound and a 20 s delay: 8.5 MB went to 493 bytes 20 s after the last build, the newest entries kept (the index plan's "Part 1's finding 3, seen") |
| Bazel's repository cache | shared, `~/.cache/sqlearn/bazel-repository-cache` (`.bazelrc`'s `--repository_cache`): the downloads (`content_addressable/`) and the repo contents cache (`contents/`) | `tools/bin/bazel fetch //...`, and any command that fetches | the download's SHA-256 | none of Bazel's own for the downloads: in practice what `MODULE.bazel.lock` and `uv.lock` name for this machine, the rule sets, rules_python's three interpreters (3.12, 3.13, 3.14) and the wheels of the one hub `sqlearn_pypi` for those three versions, and on macOS Mull 0.39.1's two archives for the flavour `mutate` (`@sq_mull`, `engine/bazel/toolchain/mull.bzl`: the runner's 5.6 MB and the plugin's 5.0 MB, at the file's pins; never in `contents/`, as the plugin is led to this checkout's LLVM and its repository is made again in each output base), and MathJax 4.1.3's two npm tarballs for the docs (`@sq_mathjax`, `engine/bazel/toolchain/mathjax.bzl`, for `//:docs_test`: MathJax's 5.3 MB and its font's 13.9 MB, keyed by their sha512 integrities at the file's pins; never in `contents/`, its repository, 74 MB unpacked, made again in each output base): about 1,672 MB on 2026-12-04, of which `contents/` 1,329 MB and the downloads 343 MB; `bazel fetch --all`, which filled 13 GB with every platform's repositories, is never run | `contents/`: Bazel, entries unused for 14 days (`--repo_contents_cache_gc_max_age`, its default); the rest nothing yet: by hand, `rm -rf` the folder (`clean --expunge` keeps it), and the next fetch fills it again |
| DuckDB's ccache | shared, `~/.cache/sqlearn/duckdb-ccache` (`engine/bazel/toolchain/repos.bzl`, `@sq_build_tools`): DuckDB's step's alone, apart from ccache's own folder, which nothing of ours uses; on a Windows runner the same path under the user's profile (`USERPROFILE`, `C:/Users/runneradmin`), which `bazel.yml`'s Actions entry saves as `~` | DuckDB's step under Bazel (`//engine/bazel/duckdb:step`, part 2 of [the move to Bazel](../specs/archived/bazel.md); on Windows `:step_msvc`, part 8b's task 8, through `just runner tools`' ccache): every rerun of the step compiles through it | the compile, with the compiler's `--version` (`engine/cmake/ccache.cmake`); MSVC's `cl` by its content | 2 GiB (`max_size` in the store's own `ccache.conf`, written by `engine/bazel/duckdb/step.sh` at each run); on Windows, measured 2026-12-06 by the step's own `ccache -s` (its "Cache size" line, after DuckDB's 459 compiles, compressed), 0.24 GiB on x64 and 0.26 GiB on arm64, the same cold (runs 47665513653, 47665516459) and warm (47669401026, 47669404400); 0.4 GiB on both (17.5 % and 17.9 % of 2 GiB) as restored on 2026-12-06 by part 8b's task 10 (runs 47693325531, 47693328704; `bazel.yml`'s step "DuckDB's ccache, its size"), the objects of task 9's planted `/W4` beside the right ones | ccache, at its limit; on a Windows runner the runner, thrown away, and the Actions entry's cleaning |
| the sanitized DuckDB's ccache | shared, `~/.cache/sqlearn/duckdb-sanitize-ccache` (`engine/bazel/toolchain/repos.bzl`, `@sq_build_tools`): the sanitized DuckDB's step's alone, apart from the release's so neither step evicts the other's objects | the sanitized DuckDB's step under Bazel (`//engine/bazel/duckdb:step_sanitized`, macOS alone, part 5 of [the move to Bazel](../specs/archived/bazel.md)), built for the SQL tests' sanitized twins (`//engine/extension:sql_sanitized`, the full tier) | the compile, with the lock's packages of the locked LLVM (`engine/cmake/ccache.cmake`) | 2 GiB (`max_size` in the store's own `ccache.conf`, written by `engine/bazel/duckdb/step.sh` at each run); measured 2026-12-05: 128 MB after its first cold build (compressed), 426 MB after part 5's builds | ccache, at its limit |
| `compile_commands.json` | the checkout's root (git ignores it) | `just build local database`, by hand (`tools/bin/bazel run //engine/bazel:compile_commands`, part 6 of [the move to Bazel](../specs/archived/bazel.md)): clangd's compile database from Bazel's own compile lines, one entry a unit of the clang-tidy tests, its `directory` the checkout's output base's execution root | the units' lines in the flavour the command names (`dev` by default) | one file, about 160 KB for 53 entries (2026-12-06) | nothing: the next run rewrites it; by hand, `rm`; `.clangd` reads it (`CompilationDatabase: .`, part 7) |
| `.cache/` | the checkout's root (git ignores it) | clangd, its background index, when it reads the root's `compile_commands.json` (`.cache/clangd/index/`, beside the database it reads) | one shard a file indexed | one shard a file of the database and the headers they read | nothing: clangd replaces a file's shard when it indexes the file again, and leaves a deleted file's; by hand, `rm -rf .cache` |
| the benchmarks' records and the logs | `sqlearn-checks` in git's common directory | `bench local` (`bench-<name>.json`, `profile-<name>.json`, `validation/_bench.py`), and every command's closing table (`logs/`, `validation/_command.py`) | the benchmark's or profile's name; the command's time | each benchmark's and profile's newest records (`KEPT`), the ten newest logs (`LOGS`) | the benchmarks and the commands; `clean local stale`, any other entry (an old check's record) |
| `sq-check-*` | shared, the system's temporary folder (`tempfile.gettempdir()`, `TMPDIR` on macOS) | a Bazel check (`engine/bazel/check_main.py`'s `copy_root`) whose own scratch folder has a settings file above it (`.git`, `pyproject.toml` and the others of its `UPWARD`): its read-only copy of the files it checks, `sq-check-<random>/root/` | one a check | one a check while it runs; a check stopped before its end leaves its copy | the check, at its end; `clean local stale`, a copy made more than 24 hours ago (its own folder's time: `root`'s is the copied folder's), one it cannot remove left for the next time (`validation/_stores.py`, ruling 14 of part 7a) |

The Mac's table names each store as `stores()` in `validation/_stores.py`
does: its first column is that name.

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
