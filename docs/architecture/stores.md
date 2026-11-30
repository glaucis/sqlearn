---
type: architecture
tags: [caches, build-folders, cleaning, github-actions, stores]
summary: "Every cache and build folder of sqlearn, on GitHub and on the Mac, with where it is, what creates it, its key, its bound and what removes it."
related: [docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/specs/archived/actions-and-caches.md, docs/architecture/setup.md]
---
# The stores

What issue #90 found on the way here, what works and what fails and why,
with every run and its times, is in
[the caches: what works, what fails, and why](../questions/caches-what-works-and-what-fails.md).

Every cache and build folder ("store") has an owner, a bound and a rule that
removes it ([ADR 0082](../adr/0082-every-store-has-an-owner-and-a-cleaner.md)).
A new store joins this page in the commit that creates it. `just stores` prints
the Mac's rows with their sizes and ages, a row's age being its folder's own
modification time; `just dry=yes clean local stale` prints the folders
`just clean local stale` would remove, and `just verify local` shows that
warning. Staleness is another time: a folder of `engine/build/` or `.venvs/` is
stale when its newest direct child, its `.sq-last-used` marker among them, is
more than 14 days old. The marker is touched by what builds or uses the folder:
`build local engine`, `test local fuzz`, `check local headers` (`llvm-dev`),
`fetch local mull` (`mull`), `test local python` of a version past 3.12, a
sweep's audit, the C++ test runner
(`validation/_ctest.py`) and the tidy task (`validation/_tidy.py`: the
`llvm-dev` and `release` presets it configures, and its own `tidy`).

## GitHub

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| Build caches | Actions cache | restored by the setup action, saved by the `save-cache` action | `build-<os>-<arch>-<job>-<hash>`, and the same with `-partial` | one hash per platform and job (today's), and its partial cache until the full one exists | the `clean-caches` job of the release tier (`just clean local caches`) deletes any other hash of a slot, a partial beside a full cache, every cache of another ref and any `build-` key not of today's form; GitHub, after 365 days unused, and past the 50 GB limit (below) |
| DuckDB's layer | Actions cache | `cache-save`, by a passed `proof` on `main` that found none (the Linux wheels, theirs) | `duckdb-<place or manylinux-x64, manylinux-arm64>-<hash>` | one a toolchain | the cleaning (`just clean local caches`) |
| sqlearn's layer | Actions cache | `cache-save`, by each passed run of a whole machine on `main` | `sqlearn-<place>-<slot>-<run>-<attempt>` | one a place and slot: the newest | the cleaning |
| CodeQL's caches | Actions cache | `codeql-action` | the commit | none | not created (`trap-caching: false`); an old one is deleted by the `clean-caches` job |
| uv's caches | Actions cache | `setup-uv` | `uv.lock` | one per `uv.lock` | not created (`enable-cache: false`); an old one is deleted by the `clean-caches` job |
| Artifacts | the run | the `wheels` job | the run | three a run | 7 days (`retention-days`) |
| The site's Pages artifact | the run | `site.yml` (`upload-pages-artifact`) | the run | one a run | that action's or GitHub's retention (`retention-days` not set) |
| Runs and logs | the run | each run | the run | none | GitHub: 90 days |

A slot is a key's platform and job. Its "today's" hash is that of its most
recently accessed cache, the greater id on a tie. The `clean-caches` job prints
the storage left and fails when more than 8 GB is left (`LIMIT_GB`,
`validation/_github_caches.py`). The repository's settings keep a cache 365 days
unused and allow 50 GB: Tomas set both on 2026-11-29. Whether a public
repository's cache outlives 90 days is not established (one of GitHub's pages,
read that day, gives 90 days as the most a public repository can set; the API
took 365; issue #90). With the organisation's Actions budget at $0, the cache
turns read-only once storage passes 10 GB: runs still restore, and save nothing.
GitHub evicts the least recently used caches only past the 50 GB limit.

### The two layers

What replaces the build caches below (docs/specs/github-actions.md, §6.5). Both
are ccache's: no build folder is kept. DuckDB's layer is ccache's second store,
read-only once restored; `<hash>` is `just runner cache-hash`. ccache copies
each hit of it into the first store, so `just runner stores trim` drops the
copies before the first is saved. The slots are the machines' names
(`validation/_places.py`), `wheel` and `site`. A failed run saves nothing, a
branch saves nothing, and neither does a run of one piece.

### The build caches

A build cache holds ccache's directory and the build folders (`build/`,
`engine/build/`). Its hash, `just runner cache-hash`, is `git hash-object` over
what the build tools cannot see change: the compiler stamp
(`engine/.compiler-stamp`), LLVM's `clang++ --version` (`SQ_LLVM_ROOT`, else
Homebrew's `llvm`, else the words `no llvm`), `.gitmodules`, each submodule's
state, commit and path from `git submodule status --recursive` (not the
`describe` name git prints after them, which upstream's tags and branches change
at clone time), and the `[tool.scikit-build]` tables of `pyproject.toml` without
their comment and blank lines, and the text of `engine/CMakePresets.json`. The
rest of `pyproject.toml` is left out. The build tools see most of the rest, not
all: a changed default of an `option()` in `engine/CMakeLists.txt` stays in a
restored `CMakeCache.txt`, as a removed define does (so it was before this
work). The text is gathered first and hashed only when every part succeeded, and
the setup action's step fails, writing nothing, unless the recipe passed and
printed 40 hex: an empty hash would make a key that prefix-matches every hash's
cache of the job. The setup action restores the cache of its own hash, else that
hash's `-partial` one, and nothing of another hash (`actions/cache/restore`: the
key, and the key with `-partial` as the one restore key); it says which (`full`,
`partial` or `none`). The `save-cache` action, each restoring job's last step
with `if: always()`, saves only on `main`: the full cache after a passed job
that did not restore it, the partial one after a failed job that restored
nothing; a cancelled job saves the partial one as a failed one does. Restore and
save name the same paths in the same order, since `actions/cache` versions a
cache by its path list.

The SQL tests' program (the `sqllogic` preset) is built for the wheel's
macOS deployment target (`CMAKE_OSX_DEPLOYMENT_TARGET`, `27.0`, as in
`pyproject.toml`), so that it tests what ships. The spec expected ccache to
then serve the two builds the files they compile alike; it did not: a cold
`macos-checks` (run 46300063853) had 13 ccache hits in 1,642 compiles. That
sharing is left to issue #91, which holds the number.

A full cache is saved once for its key and never refreshed: a job that
restored it saves nothing. So whatever makes a restored folder rebuild much
must be in the key, or every later run pays that rebuild. That is why the key
holds the build-settings tables and `engine/CMakePresets.json` as well as the
compilers and the pins: in run 46295199223, `macos-checks` restored its full
cache, rebuilt DuckDB's test program for 14.3 minutes after a preset gained a
cache variable, and saved nothing. sqlearn's own sources are not in the key,
so they compile again each run from the cached state. That is small today,
and it is a cost that grows with the engine; this work does not fix it
(#94).

The Linux wheels are built cold: their legs of the `wheels` job neither restore
nor save a cache (the setup action's `cache` input is off there), and
cibuildwheel's container has no ccache. In run 46295206013 the `manylinux_2_28`
image's ccache, 3.7.7 from EPEL 8, failed with the image's GCC 14
(`cc1plus: error: to generate dependencies you must specify either '-M' or '-MM'`),
and [the spec](../specs/archived/actions-and-caches.md) (§4.5) drops that piece
when it does not pay. A newer ccache in the image would need a pinned download,
which this work does not do (#96). ccache's statistics print in the save
action's step, in the job's log and its summary, for a job that keeps a cache.
They are that run's alone: the counters travel inside the cache, so the setup
action zeroes them right after the restore (`ccache --zero-stats`).

Why the build settings stay in the hash (read in scikit-build-core 1.1.2, the
locked version: `scikit_build_core/cmake.py`, `builder/builder.py`,
`build/wheel.py` and `build/common_wheel_helpers.py`, and its configuration
docs for `build-dir` and `cmake.fresh`). Every wheel build configures again:
`configure_wheel` calls `Builder.configure`, which writes `CMakeInit.txt`
afresh and runs `cmake -S -B -C CMakeInit.txt -D<key>=<value>…` with every
`cmake.define` of the settings and their overrides, on a folder that already
has a `CMakeCache.txt` too. So a define that is added or changed reaches
CMake, which regenerates `build.ninja`, and ninja reruns a command whose line
changed; ccache keys on the command as well. The cache is cleared only when
the recorded source folder or scikit-build-core's own path differs
(`.skbuild-info.json`), or with `cmake.fresh`. A define that is removed,
though, is never passed again, and CMake keeps its old value in
`CMakeCache.txt`: a restored folder would build with a setting the
configuration no longer has, where a cold one would not. Hence the tables'
text is in the hash.

The Windows jobs (`windows-engine`, being brought up: `docs/specs/windows.md`)
keep a cache each, `build-Windows-X64-windows-engine-<hash>` and
`build-Windows-ARM64-windows-engine-<hash>`, with the same paths and rules.
MSVC's objects are cached because the debug information is inside each object
(`/Z7`, `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT=Embedded`), and ccache knows `cl`
by its content. ccache is ccache's official zip for the runner's processor,
pinned by its SHA-256 (`just runner tools`), in the runner's tool cache,
which the job leaves behind. Sizes on 2026-11-30: `windows-engine` x64 278 MB,
arm64 271 MB; warm, ccache serves every compile (629 of 629, run 46338377901).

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
- A slot whose job is gone keeps its last cache until GitHub's retention (two
  empty `build-Linux-…-wheels-…-partial` caches are there now; #95).
- The Linux release wheels build cold every run: the image's ccache 3.7.7
  fails with its GCC 14 (#96).
- A cold `macos-checks` is still about an hour; sharing one DuckDB build
  between jobs is issue #91.

## The Mac

| Store | Where | Created by | Key | Bound | Removed by |
| --- | --- | --- | --- | --- | --- |
| `build/` | the checkout | `uv sync`, a sweep's audit | one folder a Python and a flavour | this Python's two folders and the audit's | `clean local stale` (another Python's), `clean local builds` |
| `engine/build/` | the checkout | `build local engine`, the presets; `fetch local mull` (`mull/`, Mull's pinned download); the tidy task (`tidy/`, its compile database) | one folder a preset | one folder a preset, `mull/` and `tidy/` | `clean local stale` (14 days unused), `clean local builds` |
| `.venvs/` | the checkout | `test local python`, a sweep's audit | one a Python, one for coverage | one a Python, one for coverage | `clean local stale` (14 days unused), `clean local builds` |
| `.venv/` | the checkout | `uv sync` | none | one | nothing; `uv sync` remakes it |
| ccache | shared, `ccache --get-config cache_dir` | every build | the command | 5 GiB | ccache, at its limit |
| uv's sqlearn wheels | shared, in `uv cache dir` (`sdists-v11/editable/`, the bucket of this uv version: after a uv upgrade this row reads 0 and "the rest" takes it; it counts every project's editable builds) | `uv sync`, one a commit | the commit | ten a checkout, the newest alone after a green `verify` | every command, `verify local` when it passes, `clean local stale` |
| uv's cache, the rest | shared, `uv cache dir`, less the sqlearn wheels | every project | uv's | none | nothing; Tomas runs `uv cache prune` |
| the checks' records | `sqlearn-checks` in git's common directory (`sqlearn-passed` and `sqlearn-validation` sit beside it) | each check | each check's | each keeps its newest few | the checks |

The Mac's table names each store as `stores()` in `validation/_stores.py`
does: its first column is that name.

uv keeps one built copy of sqlearn for every commit built, under
`sdists-v11/editable/<a folder for each project path>/<a folder for each copy>/`,
and removes none: 630 of them, 8.2 GB, on 2026-11-30 (#93). `trim`
(`validation/_stores.py`) removes the oldest: a passed `verify` leaves the
newest alone, since the builds before it are of no more use; between two green
runs at most ten stay, the failed ones being those that are being fixed. The
cache is every project's, so only a real folder that holds a wheel of sqlearn
goes, and never the one uv's own record (`revision.rev`) names. No `uv cache`
command is run that changes the cache or waits for its lock: the first real
cleaning, on 2026-11-29, ran `uv cache clean sqlearn` inside a `uv run`, which
holds that lock, and failed after 300 seconds; run on its own it did not reach
the builds. It only asks uv where the cache is (`uv cache dir`).
