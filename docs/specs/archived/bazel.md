---
type: spec
tags: [bazel, build-system, caching, toolchains, ci, testing, migration, duckdb]
summary: "Archived design spec for moving sqlearn's build, tests and checks from CMake and ad-hoc tooling to Bazel with by-change and full tiers, covering toolchains, flavours, DuckDB's step, wheel, Python tests, checks and the eight-part migration."
related: [docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/questions/archived/before-phase-4.md, docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel-inventory.md, docs/architecture/testing.md, engine/bazel/flags.bzl, engine/bazel/pytest.bzl, engine/bazel/release.bzl, engine/bazel/sanitize.bzl, engine/bazel/windows_runner.bazelrc, engine/bazel/toolchain/msvc.bzl]
mdindex: [type=d4f02e, tags=c7bc49, summary=c7ec48, related=a3fa09, qmd=9baec1]
qmd: {metadata: {type: spec, tags: [bazel, build-system, caching, toolchains, ci, testing, migration, duckdb], archived: true}}
---
# The move to Bazel

Status: the direction is Tomas's (2026-12-03, below); the design in this file
is the agent's, written on his word to go on without waiting ("I will approve
... if you can just do it"), and every choice marked "the agent's call" is
open to his correction. ADR
[0090](../../adr/0090-the-build-and-the-checks-move-to-bazel.md) records the
ruling. Issue [#106](https://github.com/glaucis/sqlearn/issues/106). The plans:
`docs/plans/archived/2026-12-03-bazel.md` and one plan a part. **Built**: parts
1 to 8, the cut-over (part 7) built 2026-12-07 to 2026-12-08 and merged
2026-12-08, every pass mark met; archived as built. What each part built is
the index plan's.

## 1. Why

After three changed lines of one C++ test, `just verify local` took 17.4
minutes on 2026-12-03. The C++ tests of the engine took 9 s of it. The release
proofs took 47 %, the Python tests run twice 43 % (2,032 of the 2,209 test the
tooling), and seven pieces saying "unchanged" 8 %. The per-commit rule cost 5.6
to 6.7 minutes after an engine edit, and 3.7 minutes for a docs-only commit.
The measurements are in
[the question](../../questions/archived/before-phase-4.md).

Tomas, 2026-12-03:

- "i suggest lets move it all to bazel... i had enough of all of this... bazel
  will be beneficial in long term"; and, of the three ways put to him, "C":
  everything to Bazel now, before Phase 3b and Phase 4.
- "all I want all is just based on changes to maximum. Why we have to check or
  test and etc same over and over again."
- "all full runs we would do only when it is requested by me."

## 2. Goals, non-goals, anti-goals

**Goals**

1. Every build step, check and test is a target of Bazel with its inputs
   declared. It runs again only when one of them changed.
2. Two tiers: **by change** at every commit, **full** only on Tomas's word.
3. One build of everything: the C++ groups, sqlearn's extension, the bindings,
   the one binary, the wheel; DuckDB compiled once for the module and the SQL
   tests' program (#91).
4. The selection of our own and its tests are deleted, and so is the CMake
   build of our code.
5. The product keeps every flag and property the ADRs ask for, each proved by
   a test (the list is in [the inventory](bazel-inventory.md), §5).
6. macOS arm64 and Linux x64 and arm64 do all they do today.

**Non-goals**

- A cache server. A cache on disk here and one kept by GitHub's runners are
  enough.
- Bazel files for DuckDB's own 18,000 files. DuckDB stays a CMake build that
  Bazel starts.
- Compilers that Bazel downloads. The tools stay locked by pixi (ADR 0084).
- Python tests picked more finely than the one binary allows.
- Any new check.

**Anti-goals**

- Two build systems after the move ends.
- A selection of our own growing again beside Bazel's.
- A daily loop slower than today's for the same change.
- A check dropped without a word because it was hard to move.

## 3. Constraints

- `just` stays the one way in (ADR 0008): a recipe becomes a short call of
  Bazel.
- uv stays the Python packaging (ADR 0001). Nothing needs the network after
  `just setup` (ADR 0006).
- The safety rules hold from the first Bazel build: warnings as errors, the
  hardened standard library, no `-ffast-math`, no FMA contraction, the
  sanitizers, no crash reaching the user (ADRs 0063, 0065, 0071).
- One package, one binary (ADR 0060, 0061). Runtime licences as ADR 0066 has
  them.
- Every store has an owner, a bound and a cleaner (ADR 0082).
- No benchmark is run by a check (ADR 0072). Pushes and runs on GitHub start
  on Tomas's word.
- `main` stays green through the move: the CMake build works until the part
  that deletes it.

## 4. The approaches

Three were put to Tomas on 2026-12-03, with the measurements:

| | Approach | Trade-off |
|---|---|---|
| A | The tiers on today's tools; Bazel parked | relief in a day; the selection of our own keeps growing |
| B | The tiers first, a proof of Bazel on the parts nobody tried, the whole move only if it passes | relief in a day; four days lost if the proof fails |
| C | Everything to Bazel now | no relief until the move ends; an untried part may be found in the middle |

He chose **C**. The agent had recommended B. To keep what B guarded against,
the parts nobody tried go first, each with a pass mark, and a missed mark is
brought to him at once (§8).

## 5. The two tiers

| Tier | When | What |
|---|---|---|
| By change | every commit (the tests it touches); `just verify local` when work is done | every target whose inputs changed, of the kinds below marked "change" |
| Full | on Tomas's word; `just verify local deep` | every target of both kinds; every test and check runs again; compiles and links are taken from the cache |

A target is "full" when a C++ change always touches it and it costs minutes:
the thread, leak and type sanitizers, the SQL tests under sanitizers, `leaks`,
fuzzing, mutation, both coverage gates, the wheel with its checks, the Python
tests on 3.13 and 3.14, the slow tier. Everything else is "change". The
address and undefined-behaviour sanitizers stay in "change": they are the
`dev` flavour the C++ tests run in.

**How a target is marked for a tier**, the agent's call: a test is in the
full tier when it carries the tag `full`; every other test is by change. No
other tier tag exists. (The tag `change` that part 1 put on eighteen tests
was taken off by part 2's first task.)

"Full" means every test and every check runs again, none answered from the
cache; compiles and links are still taken from the cache, so DuckDB is not
rebuilt. So each check of §6.8 is a test target, which fails and reruns in a
full run, not a bare build action. A cold proof, every cache emptied first, is
done by hand before a release; since part 7, `release.yml` runs the full tier
cold itself (`bazel.yml` with no cache). The agent's call.

**Flavours in the by-change run**, the agent's call: the C++ groups' tests run
in `dev` at each commit, as `just test local engine` does today; the same tests
in `release` belong to the full tier. The module, the SQL tests' program, the
wheel and DuckDB's step are always built in `release`, whatever flavour the
command names (§6.3).

When each tier runs, the full one included, is one table:
[the testing page's](../../architecture/testing.md#when-each-tier-runs).

**The limits of "by change"**, said once so nothing more is promised:

- Every Python test that imports sqlearn depends on the one binary, so any
  C++ change reruns them all.
- A compiler, an SDK or a locked tool that moves reruns everything.
- A test that reads a file it does not declare is not rerun when that file
  changes. On macOS the sandbox does not catch a read by an absolute path. The
  net is the full run, and Linux's sandbox on GitHub.

**Since the cut-over** (part 7, 2026-12-07) the commands are Bazel's and the
old ones are gone; the rule for the weeks before it, the old commands under a
lighter rule, ended then.

## 6. The design

Each choice here is the agent's call unless a ruling is named.

### 6.1 Bazel itself

Bazel 9.3.3, the current long-term release: its own release binary, pinned by
checksum in `tools/checksums.txt`, as pixi and gitleaks are; conda-forge's
package is a wrapper that needs a JDK and reports another version. No
bazelisk. `MODULE.bazel.lock` is
committed, and builds run with `--lockfile_mode=error`, which pins and does
not fetch. So `just setup` fetches what the build needs (`bazel fetch //...`,
or `bazel vendor` if fetch does not cover the registry's files, whichever part
1 proves), and part 1 proves a build with the network off for Bazel
(`--repository_disable_download`). A build then needs no network, as none does
today after the tools and the packages are fetched (ADR 0006 binds what ships;
the developer's tools have always been fetched once).

Bazel's rule sets are pins like any other: `MODULE.bazel` names each version,
`MODULE.bazel.lock` holds each one's checksum, and they move by hand in a
commit of their own (ADRs 0084 and 0086, each amended for it). So are the
Python interpreters of rules_python (§6.7).

On Windows (part 8, 2026-12-06; the index plan's "Part 8a, as built") Bazel is
its two release binaries, `bazel-9.3.3-windows-x86_64.exe` and
`-arm64.exe`, pinned in `tools/checksums.txt` and fetched by `tools/fetch.sh`
by the processor the registry names (Git's bash says `x86_64` on the arm64
runner); `fetch.sh` installs Bazel alone there, since `tools/pixi.lock` has no
Windows platform (ADR 0084). `bazel.yml` writes the runner's home `.bazelrc`
(`engine/bazel/windows_runner.bazelrc`: the output root `C:/sqb`, symlinks
on) and names Git's bash in `BAZEL_SH`; no sandbox runs there.

### 6.2 Toolchains

Two C++ toolchains on macOS and Linux, both of compilers already on the machine:
Apple clang, and the locked LLVM under `tools/.pixi`; on Windows a third, MSVC's
(part 8, `engine/bazel/toolchain/msvc.bzl`). They are written with rules_cc's
rule-based toolchain rules and carry **no flag of their own**: no optimisation,
warning, hardening, language-standard or sanitizer flag reaches a compile of
ours from anywhere but `flags.bzl` (§6.3). A toolchain carries only (a) what
finds the SDK and the standard library; (b) Bazel's own arguments for inputs,
outputs and include paths (`-c`, `-o`, `-MD`, `-MF`, `-I`, `-iquote`,
`-isystem`); and (c) the settings that make a build's bytes repeatable, each
written down by name in the toolchain: `-frandom-seed`, `-ffile-prefix-map` or
`-fdebug-prefix-map`, `-no-canonical-prefixes`, and on macOS `-oso_prefix` and
`ZERO_AR_DATE=1`. Without (c) a relink of the same objects changes a program's
bytes, and a test reruns for nothing. Each toolchain defines the features
`parse_headers` and `layering_check` itself, and a repository rule makes each
compiler outside the workspace visible to it. apple_support's and rules_cc's
default toolchains add flags (`-fstack-protector`, `_FORTIFY_SOURCE=1`, `-O2`,
`-std=c++17`) and hand them to DuckDB's step too, which is the largest row of
the prototype's list of differences. On Linux the one toolchain is the locked
Clang with the lock's glibc 2.28.

Bazel does not track a tool outside the workspace. So the tools' identity (the
lock's part for this machine, Xcode's build) is made an input of each
toolchain by a repository rule: a tool that moves reruns everything, as today.

As built in part 8 (2026-12-06): a third toolchain, MSVC's on Windows
(`@sq_msvc`, `engine/bazel/toolchain/msvc.bzl`), written with the same
rule-based rules and with no flag of its own. It runs `vcvarsall.bat` once for
the machine's own processor (never a cross build), from a minimal environment,
and gives every action `cl`, `link` and `lib` by path, with `INCLUDE`, `LIB`,
`LIBPATH` and the `PATH` entries `vcvarsall.bat` added, nothing of the
runner's. Its (b) is MSVC's spelling of Bazel's arguments (`/c`, `/Fo`, `/I`,
`/external:I` with `/external:W0` for third-party and system folders, `/D`,
`/showIncludes`, `/OUT:`, `/WHOLEARCHIVE:`), every legacy feature of GCC's
syntax off; its (c) is `/Brepro` on the compile, the archive and the link
(a relink gives the same bytes, `relink_test`). It offers `parse_headers` as
a compile of the header alone (`/TP /c`) and no `layering_check` (Clang's
module maps; macOS and Linux hold the layering). The image's Visual Studio
(MSVC, CMake, Ninja) and `just runner tools`' ccache are unlocked, their
versions in the tools' identity, so a new image reruns everything. Every
program's link declares its `.pdb`, fetched beside a cached program as macOS's
`.dSYM` is; the module's own link (`module.bzl`) does not yet, since nothing
reads its `.pdb` before stage 3 of #89.

### 6.3 Flags and flavours

`engine/bazel/flags.bzl` is the one place the flags are written, taken over
from `warnings.cmake` and `hardening.cmake` line by line (the inventory, §1.3).
A flavour is the output folder's suffix, `--platform_suffix`, with one
`--config` each in `.bazelrc` that sets it and nothing else: `dev` (the
default), `release`, `debug`, `profile`, `tsan`, `lsan`, `tysan`, `fuzzing`,
`coverage`, `mutate`. `//engine:flavor_<name>` reads it
(`config_setting(values = {"platform_suffix": ...})`), and nothing else sets
it. Each flavour has its own output folder, so a switch recompiles nothing.
It is not a Starlark build setting, as this section first said, because of
the transition below: measured with Bazel 9.3.3 (the index plan's "A
transition's output folder"), a transition that sets the suffix alone lands in
the folder `--config=release` builds in, from `dev` and from `--config=llvm`
alike, while one that also changes a Starlark setting lands in a folder of its
own (`…-release-ST-<hash>`), where everything under it, DuckDB among it, would
be compiled a second time. The exec configuration's suffix is `exec`, which no
flavour fills in yet: a target of ours built as a tool fails until it does.

Third-party code (Catch2, RapidCheck, cpptrace; later DuckDB) gets what CMake
gives it today, not the toolchain's flags alone: its build type's defaults
(as CMake's Release in `release`, `-O3 -DNDEBUG`, debug-style in `dev`), its
own language standard, the hardening define in every flavour, and in the
sanitizer flavours the flavour's sanitizer flags, as `sq_flavor_everywhere`
does (`engine/cmake/hardening.cmake`), since a half-sanitized program gives
false reports. `flags.bzl` writes them as `SQ_THIRD_PARTY_COPTS`.

The module, the SQL tests' program, the wheel and DuckDB's step are built in
`release` whatever flavour the command names, by a configuration transition,
so one command builds both and DuckDB is compiled once, not once a flavour.
Part 2 writes the transition (`engine/bazel/release.bzl`): it sets
`--platform_suffix` to `release` and touches nothing else, and
`//engine/bazel/tests:release_folder_test` holds that what it builds lands in
the release's own folder. Part 1 needs none.

Analysis tests of the compile actions hold the flags to the list: the home
for what `tests/engine/test_presets.py` pins today. The list is the plan's
must and must-not lists, taken from the CMake files, and part 1 sets one
compile line a group beside CMake's once, each difference explained.

### 6.4 Our C++

One macro, `sq_group`, as in the prototype. As built in part 1, a group gets
its static library; its tested form (the library with the group's test-only
defines, against the other groups' tested forms; an alias of the library for
`core`, which has nothing to compile differently); its copy for the module
(every object kept); its test program, which links tested forms alone; and,
for a source that alone may see a generated header (`version.cpp` and the
build identity), a private library of its own beside each copy. Part 2 reduces
the copies to two: the development copy, with the test-only defines, which
tests, replays and benchmarks link, and the module's. The five groups,
their tests, the must-not-compile cases with their controls, the canaries, the
corpus replays, the fuzz targets (compiled in every flavour so they cannot
rot), the benchmark programs. A group's dependencies are Bazel's `deps`, and
`layering_check` with strict dependencies replaces the layering check of our
own. The headers-alone check is the toolchain's `parse_headers`.

### 6.5 DuckDB, once

One step builds DuckDB, duckdb-python's objects, nanobind and DuckDB's test
runner from the submodules with CMake and Ninja from the lock, and hands Bazel
the archives, the headers and the runner's parts. It takes Python's headers,
numpy's headers and nanobind from Bazel's Python (§6.7) and the `uv.lock`
packages, as declared inputs, never from `.venv`. It is cached whole: it runs
again when a pin, a flag it is given or its small CMake project changes, and
ccache under it keeps such a rerun to minutes.

**sqlearn's extension and bindings are not in that step.** Bazel compiles them
file by file against the step's headers and links them with the step's
archives, twice: into the module, and into the SQL tests' program. An edit of
a `sqlearn_*` function then compiles one file and links.

Whether the step is rules_foreign_cc's `cmake()` or a rule of our own is part
2's to prove. rules_foreign_cc deletes its build folder at each run, hands it
the toolchain's flags, and has no supported way to ccache; a rule of ours (run
CMake and Ninja, declare the outputs) avoids all three and is small.

As built in part 2 (2026-12-04), two points of the text above changed:

- **The headers come from the submodules, not from the step.** The step
  hands Bazel the archives, the runner's parts and CMake's own records;
  DuckDB's and duckdb-python's headers are source files, which Bazel reads
  from `@duckdb_python` (`:duckdb_headers`, `:binding_headers`). So a
  compile of the extension or the bindings waits for no CMake build.
- **The step runs outside Bazel's sandbox** (`no-sandbox`), and it is a rule
  of our own. ccache writes to a store outside the action's folders. Two
  more reasons are the agent's reasoning, given in the part's plan under
  "Settled before this plan" and not measured: a sandbox of DuckDB's 18,000
  source files would have a new path at each run, on which ccache would
  miss; and on macOS a sandbox does not stop a read by an absolute path
  anyway. Tests of the step's own records hold what a
  sandbox would not: each compile's flags, and every path a compile names
  against an allow-list. The rest of the build stays in the sandbox: on the
  edit loop it cost less than the runs' own spread (the index plan's
  "Measured").

The sanitized DuckDB of today's `sqllogic-sanitize` is the same step in
another configuration, in the full tier, on macOS alone as today.

As built in part 5 (2026-12-05): `//engine/bazel/duckdb:step_sanitized` is
the same rule and project, reached by a transition (`engine/bazel/sanitize.bzl`)
that sets the flavour `sanitize` and the locked LLVM, so it builds in a folder
of its own (`darwin_arm64-fastbuild-sanitize-ST-<hash>`, 615 MB). Every object,
DuckDB's included, takes dev's `-fsanitize=address,undefined
-fno-sanitize-recover=all` through `CMAKE_C_FLAGS` and `CMAKE_CXX_FLAGS`, at
Release's levels, as CMake's preset gives them (`step_sanitized_flags_test`).
Its ccache is a store of its own, `~/.cache/sqlearn/duckdb-sanitize-ccache`
(2 GiB), its compiler checked by the lock's packages. Bazel links the SQL
tests' runner there (`:unittest_sanitized`), and the seven files run under it
as `sql_<file>_sanitized`, with three canaries, in the full tier alone
(`//engine/extension:sql_sanitized`). Cold, about 10 minutes on this Mac under
load; warm, 24 s with every ccache hit. It builds the whole project, as the
release step does, not only what the runner links.

### 6.6 The module, the wheel, and the environment

The one binary is a target of Bazel: every group's objects, the bindings, the
extension, the step's archives, with today's link options (the Linux map, the
static libstdc++, nanobind's symbol list on macOS). The wheel is built from it
with the tags of today (`cp312-abi3`, `macosx_27_0_arm64`,
`manylinux_2_28`). Its checks stay ours (`_wheel.py`, `_manylinux.py`), and
`_licences.py` reads the module's inputs from Bazel's graph where it read
`compile_commands.json` and `build.ninja`.

**The Linux wheel is tagged by its build and never repaired** (part 4):
`sq_wheel` names it `manylinux_2_28_<arch>` itself, since the module links
glibc's libraries alone (libstdc++ and libgcc are inside it, ADR 0085) and
auditwheel's repair would graft nothing and only retag, with patchelf, which the
lock has not. Two reads must agree, either failing closed: `wheel_test` reads
the module's ELF with the locked `llvm-readelf` (glibc's libraries alone, no
symbol version above 2.28, no `RPATH` or `RUNPATH`, no OpenBLAS export) and the
wheel's tag; then `validation/_manylinux.py --tried` shows the wheel to
`auditwheel show` in the pinned manylinux image, the wheel mounted read-only,
whose exit must be 0, which must list no library to graft, and which must name
one `manylinux_2_<n>_<arch>` of the wheel's processor with n at most 28
(auditwheel names the most compatible tag the symbols allow: the module's newest
is `GLIBC_2.25`, so it says `manylinux_2_26`), and installs and imports it there
on CPython 3.12, 3.13 and 3.14. A `linux_*` tag, a newer glibc's, another
processor's, a legacy alias or `musllinux` is refused.

The version: an unstamped build says a fixed development version, `0+unknown`,
so a commit changes no input. Only the release wheel is stamped with
setuptools-scm's version, given on the command line as the string flag
`//engine:version` (`tools/bin/bazel build --//engine:version=<version>
//engine/wheel:wheel`); the release passes it through `bazel.yml`'s input
`version`, which writes it into the runner's `.bazelrc` (part 7). The build
identity, the extension's describe file and the site's `METADATA` read the
flag, and the wheel's name takes the site's version. No transition sets it:
a flag given on the command line keeps the release folder
(`darwin_arm64-fastbuild-release`), and a stamped build reruns the few
actions that read the version (the identity, `version.cpp`, the describe
file, the module's link, the site, the wheel), never DuckDB's step
(measured, `docs/plans/2026-12-03-bazel.md`).

**Until the cut-over (part 7) `uv sync` built the module with CMake**, and
the old commands were the judge of `main`; parts 3 to 6 built the module, the
wheel and the Python tests under Bazel beside that, in Bazel's own Python
(§6.7), not into `.venv`.

**Since part 7 uv builds nothing of sqlearn.** `uv sync` installs the
dependencies and sqlearn as an editable install of our own build backend
(`engine/backend/sqlearn_backend.py`, PEP 517 and 660), whose wheel holds the
dist-info and `sqlearn.pth`, naming the checkout's `src` and `build/module`;
it compiles nothing, and refuses `build_wheel` and `build_sdist` with a `Fix:`
naming `just build local package`. One command, `just build local module`,
builds Bazel's site (`//engine/module:site`, in `release`) and copies its
binary, `duckdb/`, `adbc_driver_duckdb/`, `_duckdb-stubs/` and the module's
map into `build/module/`, never the site's `sqlearn/`; the hook, the editor
and `uv run python` find it there. Copies, not links, since Bazel's output
folders move with the last command's configuration.

### 6.7 The Python tests

One target a test file, run by pytest, with the files it reads declared.
Bazel uses rules_python's own interpreters, pinned by checksum in
`MODULE.bazel.lock`: 3.12 by change, 3.13 and 3.14 in the full tier.
rules_python reads `uv.lock` directly, so the packages are the lock's.
`.venv` stays for the editor, the hook and `uv run`. A test that imports
sqlearn depends on the module; a test of the tooling depends on the tooling's
files alone. `serial` becomes Bazel's `exclusive`; the slow tier and the other
Pythons are full. A test that starts `just`, `uv` or git declares the files it
reads, and the versions of `just` and `uv` join the tools' identity, so such a
test is cached like any other.

The 15 test files the inventory marks as deleted are not ported; the 9 marked
rewritten are rewritten in the part that owns their subject. Each property of
the inventory's §5 is given a new home or retired: the builder may retire one
whose subject is gone, with a line in the index plan under "Properties
retired" saying which and why, shown to Tomas at the cut-over.

A test that finds the repository by an absolute path (46 of 68 files do) is
given what it reads as declared data. Where a test must read the working tree
itself (the hook tests, the links, the workflow files), it says so, and its
inputs name those files.

As built in part 3 (`engine/bazel/pytest.bzl`, `pytest_main.py`,
`tree.bzl`): one `py_test` a test file, made by `sq_pytest_files`, run by a
pytest main of ours, never rules_python's `pytest_test`. **The copy**: a target
runs from a folder Bazel makes of the files it declares, real files at their
places, so a test's `Path(__file__).resolve().parents[n]` finds that folder
and an undeclared file is missing there; a test that writes under the root is
`writable`, run from a copy of the copy in `TEST_TMPDIR`. **Tree mode**: a test
whose reads are the installed tools runs from the checkout itself (`tree`),
its inputs declared and the tests' tools' identity among them; one whose reads
are git's state of the checkout, or no narrower than the repository, is also
`external` and runs every time. **The skip rule**: a skip the target does not
list fails it, and so do a listed one that no longer skips, a deselection
that names no test, a test the marks deselected with no slow twin, and a run
that ran none. pytest's temporary folders, a child pytest's among them,
`HOME` and the main's own scratch files are in the test's own `TEST_TMPDIR`;
a test's `tempfile` still uses the system's temporary folder, which the
darwin sandbox lets it write. The lists of each (deselections, tree mode,
`external`) are in the index plan's "Measured", part 3.

### 6.8 The checks

Each check below that Bazel runs is a test target, not a bare build action,
so it fails, and reruns in a full run (§5).

| Check | Becomes |
|---|---|
| clang-tidy with the analyser | a test a translation unit, by the locked clang-tidy; our sources alone, none skipped; by change, and a finding fails it (ADR 0065) |
| include-what-you-use | a test a translation unit, macOS alone as today |
| headers alone, the layering | toolchain features (§6.4) |
| format, lint, spelling, docstrings | tests no coarser than a directory, each tool from the lock; Bazel's own files are formatted and linted too |
| typing (ty, mypy) | one test over the Python and the stubs |
| links, libraries, workflows, the stubs' comparison, devdata | one test each |
| the docs and their doctests | one test on `docs/`, `src/` and the module |
| the validation runners | one target a runner; the results files are copied into the tree by a run command, since a test writes nothing there |
| lockfile, secrets, commits, attribution, leftovers, files | stay recipes and hooks: they read git, the index or uv |
| vulnerabilities | stays a recipe: it needs the network |

What part 6 built (2026-12-06; the index plan's "Part 6a, as built" and "Part
6b, as built"):

- **One test a kind a directory** for format, lint, spelling and docstrings
  (`sq_checks()` in every package, `<kind>_<dir>`), tagged `check` and
  `check_<kind>`, each from a copy of its folder's files and the settings its
  tools read, the tools from the lock or `uv.lock`'s hub; Bazel's own files
  formatted and linted by buildifier, a pinned release binary.
  `//:checks_cover_test` holds that every file git lists is taken by a check
  or left out by name, and that every C++ source of ours has its clang-tidy
  test.
- **clang-tidy and include-what-you-use one test a translation unit**, run
  inside the test (so a full run runs them again) on the unit's own compile
  line, read from Bazel's compile action by an aspect and mapped to the
  headers' source paths; include-what-you-use on macOS alone.
- **The headers alone and the layering**: `parse_headers` and
  `layering_check`, with two tests of our own where they hold no twin: each
  header compiled twice in one unit (the guard), and
  `//engine:layering_test` (a stale dependency, `..`, every folder a group).
- **One test each** for typing, devdata, the workflows and the docs
  (`//:docs_test`, MathJax by a repository rule at the recipe's pins); the
  links, the libraries and the stubs are part 3's tests.
- **One target a runner** (`//validation:validate_<area>_test`), its results
  copied into the tree by `bazel run //validation:results -- <area>`.
- **clangd's database** by `bazel run //engine/bazel:compile_commands`, from
  the same aspect and mapping as clang-tidy's.
- The by-change tier is `//...`; in the full tier every check runs once, in
  each place's `dev` row.

### 6.9 The full tier's proofs

The sanitizers are configurations. `leaks`, fuzzing, mutation and the C++
coverage gate keep their drivers (`_fuzz.py`, `_mutate.py`, `_coverage.py`,
each smaller), which run programs Bazel built in the flavour for it. Bazel's
own `bazel coverage` on macOS, rules_fuzzing on macOS and Mull under Bazel are
each unproven, so part 5 tries each first and keeps the driver where the trial
fails.

What each trial decided (part 5, 2026-12-05; the index plan's "Part 5b, as
built"):

- **`bazel coverage`: not kept, for either gate.** On the C++ it counted
  1131/1412 lines where the driver counts 1454/1518 (every header 0 lines, the
  crash handler's forked children unmeasured, llvm-cov's own counts apart) and
  put the coverage feature on the module's release objects; on the Python it
  found no coverage at all. The drivers stay: `//engine:coverage_test` runs
  `_coverage.py` over Bazel's programs in the `coverage` flavour, the headers'
  `_virtual_includes` paths mapped back to `engine/src/`; and
  `//tests:coverage_test` runs the Python tests once more under pytest-cov.
  Both equal today's gates to the line.
- **rules_fuzzing: not kept.** It links and runs the corpus on macOS, but
  brings Python packages from outside `uv.lock` and puts flags of its own on
  our objects. The driver stays: a `fuzz_<target>` program in the `fuzzing`
  flavour, a full-tier test that fuzzes a copy of the corpus, and a `bazel
  run` target that merges into it under `_fuzz.py`'s cap.
- **Mull under Bazel: kept.** The `mutate` flavour compiles with Mull's
  plugin, fetched by a repository rule at `just/fetch.just`'s pins, and
  `engine/mull.yml` as declared inputs; `//engine:mutate_test` runs
  `_mutate.py`, whose verdict equals CMake's on the same tree (528 mutants,
  the same 39 survivors).
- **`leaks`** runs as one full-tier test a group on the release programs
  (`leaks_<group>`), in Bazel's sandbox.

### 6.10 The commands

The grammar stays: `just <task> <where> <what ...> [fast | deep]`.

- `fast` is by change; `deep` is full: every test and check runs again, none
  answered from the cache, while compiles and links are taken from it (§5). A
  cold proof, every cache emptied first, is done by hand before a release.
- `sweep` stays, as Tomas agreed it in the justfile spec (§5.3), with Bazel's
  cache in the place of our records: it runs everything by change, then
  everything afresh, and a test that passed from the cache and fails afresh
  is a missed rerun, named with the fix (an input it reads and does not
  declare). It is the proof for the third limit of §5.
- `dry=yes` stays, by Bazel's own check of what is up to date.
- The closing table stays, read from Bazel's record of the build.
- `preset=` becomes the flavour's name.
- The tools are proved before each command, as today.

### 6.11 Stores and GitHub

New stores, each with its row on the stores page before it is first used:
Bazel's output base, its disk cache (bounded by Bazel's own size and age
limits), its vendored or fetched repositories, DuckDB's ccache. Gone at the
cut-over: `engine/build/<preset>/`, `build/<tag>/`, `sqlearn-checks/` but the
benchmarks' records and the logs, `sqlearn-passed`, `sqlearn-validation/`.

On GitHub a run keeps Bazel's disk cache between runs, so a run there is by
change too, where every run is whole today. The workflows keep calling `just`.

On the runner (part 4, `bazel.yml`), one Actions cache entry a run holds three
paths: the disk cache, the repository cache's downloads (`content_addressable/`)
and DuckDB's ccache store. It is keyed `bazel-<place>-<run>-<attempt>` and
restored as the newest of the place on this ref, else the default
branch's; saved however the run ended
when the run added or grew a file, since the disk cache holds no failed
action's outputs; pruned of every file the run did not read only after a run
of the default patterns that passed, with the wheel where the place builds
one (Windows builds none), since a narrower run would drop every other
target's results; and cleaned at the end of every run by `clean.yml`, which
keeps each place's newest entry on each ref and removes one unread for 7
days. An entry past 2 GB is brought to Tomas before the next save; measured,
a Linux entry 0.7 to 1.1 GB (1.08 GB after a full run), a Windows one
0.85 to 0.98 GB, once 1.46 GB
(part 8b's task 9, ccache holding a planted fault's objects;
`docs/plans/2026-12-03-bazel.md`, "Measured").

### 6.12 What stays outside Bazel

The git hooks; `fmt`, which writes files; the benchmark queue with its records
of runs on an idle machine (Bazel builds the programs and never runs them as
tests); `just setup`, `doctor`, `stores`, `upgrade`, `release`, the commands
that start runs on GitHub; the crash report reader.

## 7. What is deleted, changed and kept

Counted on 2026-12-03 ([the inventory](bazel-inventory.md), §3 and §4):

| | `validation/` | `tests/` |
|---|---|---|
| Deleted | 4,899 lines, 10 modules | 4,826 lines, 15 files |
| Rewritten for Bazel | | 3,329 lines, 9 files |
| Changed | 7,632 lines, 19 modules | 7,147 lines, 17 files |
| Kept as they are | 2,268 lines, 10 modules | 9,778 lines, 38 files |

Also deleted: `engine/CMakeLists.txt`, `engine/cmake/`, the presets, the CMake
files of the tests, the fuzzers and the benchmarks, scikit-build-core as the
wheel's builder. Kept: a small CMake project for DuckDB's step, and OpenBLAS's
own build on Linux.

So of `validation/` and `tests/` together (39,879 lines) about a quarter is
deleted (9,725 lines) and 8 % rewritten (3,329). The review of what is left
follows the move (`HANDOFF.md`).

## 8. The parts

One plan a part, written when the part before it is done. A part merges with
`main` green. The first four are the ones nobody tried. **A missed pass mark
stops the part and is brought to Tomas** with what was found and the ways on.

| Part | What | Pass mark |
|---|---|---|
| 0 | The rule for the weeks of the move (§5), ADR 0090, this spec | done with this commit |
| 1 | Bazel in the lock; the two toolchains with our flags alone; the five groups, their tests, the must-not-compile cases, the canaries and the replays in `dev` and `release`, on macOS, beside CMake | the same tests pass as CTest runs; the flags' test passes; `bazel test //engine/...` run a second time with nothing changed, the server warm, answers in under 5 s |
| 2 | DuckDB's step; the extension and the bindings by Bazel; the module; the SQL tests' program and a target a `.test` file | one source of a `sqlearn_*` function edited: it is built and that function's SQL test file run in under 30 s, DuckDB's step untouched; DuckDB's step cold, with an empty ccache, in under 20 minutes on this Mac (today's cold build is 17, #91), and with a warm ccache in under 5; the module imports and the seven SQL files pass |
| 3 | The Python tests as targets, in Bazel's own Python beside `uv sync`'s CMake build; the module and the wheel by Bazel, with the wheel's checks; the stubs | every Python test that survives the move passes under Bazel with the same counts of passed and skipped as today; an engine edit reruns only the tests that depend on the engine; the wheel Bazel builds passes the wheel's checks |
| 4 | Linux x64 and arm64 on GitHub: the locked Clang, OpenBLAS, the manylinux wheel, the disk cache | both green; a second run with nothing changed runs no test |
| 5 | The full tier: every sanitizer flavour, the sanitized SQL tests, `leaks`, fuzzing, mutation, both coverage gates, the benchmark programs | each proof passes on today's tree and fails on a planted fault of its kind; the full tier's command passes |
| 6 | The checks as targets (§6.8) and the runners | each check fails on a planted fault and passes on the tree; a docs-only change runs the docs' checks alone |
| 7 | The cut-over: `just` on Bazel, the hooks, the workflows, the module into `.venv`, the deletions of §7, the docs, `CLAUDE.md`, the stores page | no CMake file of ours is left but the project of DuckDB's step and OpenBLAS's own build; `uv sync` compiles nothing, and one command puts Bazel's module into `.venv`; after one changed line of a C++ test file `just verify local` takes under 45 s (30 s until Tomas raised it on 2026-12-08: "Raise the mark to 45 s"), and after one changed line of a group's source under 3 minutes, both measured; every property of the inventory's §5 has its test or its line under "Properties retired" |
| 8 | Windows: where Bazel comes from there (§6.1); DuckDB's step under MSVC, since the Python tests stage needs the module | the two stages green today (the engine's tests, the Python tests) are green under Bazel; or, if Bazel with MSVC does not carry them, brought to Tomas before part 7 deletes their CMake |

A correction to part 2's row, measured on 2026-12-04: "today's cold build is
17" is the wheel's cold build on GitHub's macOS runner (#91, run 46259918209),
not this Mac's. On this Mac, under load, the step's cold build took 3.8
minutes, compiling what the wheel's build compiles of DuckDB, the same way
(the index plan's "Measured"). The pass mark stands as written.

Part 8's order: its trial runs before part 7, since part 7 deletes the CMake
build Windows uses today. #89's pause holds for everything beyond those two
stages.

## 9. Left to the builder

- The versions of the rule sets, the newest when part 1 starts, pinned.
- rules_foreign_cc or a rule of our own for DuckDB's step (§6.5).
- How the module reaches `.venv`, at part 7 (§6.6).
  Answered by part 7: an editable install of our own backend, whose
  `sqlearn.pth` names `build/module/`, where `just build local module`
  copies Bazel's site (§6.6).
- The grain of the per-file checks, no coarser than a directory (§6.8).
  Answered by part 6: one test a kind a directory, and one a translation
  unit for clang-tidy and include-what-you-use (§6.8).
- Whether `bazel coverage`, rules_fuzzing and Mull under Bazel replace their
  drivers (§6.9).
- The sandbox on macOS: on, or local execution, by a measurement on the
  largest actions.
- Where clangd's `compile_commands.json` comes from.
  Answered by part 6: from Bazel's own compile actions, by a run target of
  ours with the clang-tidy tests' aspect, no rule set (§6.8); `.clangd`
  reads it from part 7.

## 10. What would make this wrong

- DuckDB's step cannot be kept from rebuilding at each small change, or
  cannot hand its parts to Bazel's link. Part 2 finds out first.
- Our flags cannot be made the only ones on our code. Part 1 finds out first.
- Bazel's own time on macOS (its analysis, its sandbox) makes the daily loop
  slower than today's. Parts 1 and 2 measure it.
- Windows with MSVC cannot be carried. Part 8's trial finds out before
  anything is deleted.
