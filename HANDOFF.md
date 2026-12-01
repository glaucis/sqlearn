# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-12-01 · Branch: `main` · Last pushed: `972d9f3` · Checks: passing
(`just verify local`; on GitHub Linux x64 and arm64 on
`972d9f3`, the Linux wheels on `68f44e5`)

Verify with: `just verify local` (`just verify local deep` is the release tier)

## Start here

**The work in hand: the locked tools** (issue #92, ADRs 0084 and 0085, the plan
`docs/plans/2026-12-01-locked-tools.md`). Tasks 1 to 5 and 7 of ten are done.
Task 6 is done too, by its own plan
(`docs/plans/archived/2026-12-01-linux-wheel-by-clang.md`): Clang builds the
Linux release. Next are Tasks 8, 9 and 10.

### What this is, and why

The developer tools (CMake, Ninja, ccache, LLVM, the linters) came unpinned from
Homebrew, and mostly unpinned on Linux. A runner's older CMake once came ahead
of ours without a word (`ab16701`). Tomas asked for "best way not cutting
corners". Five researchers read the official sources, and pixi was tried on
macOS and on both Linux processors: everything found, with what was not tried,
is `docs/questions/tool-pinning.md`.

### What was decided on 2026-12-01, all by Tomas

1. **One pinned DuckDB for now**, a list later (ADR 0061).
2. **The comparisons with other libraries run on every system** (ADR 0016).
3. **pixi locks the tools**, with a check of our own (ADR 0084).
4. **Clang is Linux's only compiler**, the wheel included, on libstdc++ (ADR
   0085). Built and run since Task 6. The wheels'
   speed is not compared: he ruled the benchmark out, later the same day.
5. **libstdc++, libgcc and glibc's start files are allowed by name** in what
   ships (ADR 0066's amendment). `libmvec_nonshared.a` has no such permission:
   refused.

How it went, so that it is not repeated: an agent looked five ways for a libc++
that Linux needed only because of one line of ours (`-stdlib=libc++`), and gave
Tomas lists of options where he needed an answer. He asked the right question
twice (why GCC, why two compilers). The C++23 rule's condition ("once Apple
clang has reflection and contracts") was an agent's and was told to him as his
ruling (`docs/questions/cpp-26.md`). He wants one plain answer with its reason,
then one question.

### What is built

- **Task 1, done:** Linux tried on GitHub, seven runs of `pixi-probe`, a branch
  that never merges.
- **Task 2, `f9cc209`:** `tools/pixi.toml`, `tools/pixi.lock`,
  `tools/checksums.txt` and `tools/fetch.sh`. `bash tools/fetch.sh` puts pixi
  and gitleaks in `tools/.pixi-bin`, the environment in `tools/.pixi`, the
  chosen tools' links in `tools/bin`; `deep` installs afresh from an empty
  cache.
- **Task 3, `cba9deb`:** the proof, `python -m validation._tools [deep]`: every
  file and link of every tool against the lock, 0.35 s when nothing changed, 1.2
  s in full. `tools/links.txt` says where the links lead that pixi's record
  cannot prove (`clang` is one); `python -m validation._tools links <place>`
  prints them when a version moves.
- **The licences, `b3f0515` and `f56b9b5`:** the check reads the linker's map on
  Linux, since the compiler adds its runtime without `build.ninja` naming it.
- **Task 4, `4edb6f3`**, and **Task 5, `44c7c3e`:** "In progress", with what
  they showed.

Both Tasks 2 and 3 passed their own tests and were then found wanting by a fresh
reviewer: eleven faults in the fetch, four blocking ones in the proof (`clang`
could be led to an empty file and still be "locked"). A review before each
commit is not optional here. The last fixes of each had no further review.

### What is left of the plan, each task explained

The plan has the files, the tests by name and the steps. Each task: tests seen
failing first, deliberate breakages, a fresh review before the commit, then
`just verify local`.

- **Task 8, the runners.** *Why:* each Linux and macOS job fetches all its tools
  afresh (about a minute). *What:* what is fetched is bounded and cached; the
  fetches themselves came forward (Tasks 4 and 5), and apt's GCC and LLVM are
  gone. Windows is left alone (#89). *Needs:* a push and a whole run (63 minutes
  cold); its minutes and cache sizes go on #92.
- **Task 9, Xcode and the images written down.** *Why:* no lock holds Xcode, and
  it builds what ships on macOS. *What:* `tools/expected.toml` lists the
  accepted builds (this Mac's is `27B52`; the runner's is read from a log of
  Task 8), another stops the run with a `Fix:` line; the runner image's version
  is printed and not compared. *Cost, told to Tomas:* when GitHub updates Xcode,
  runs stop until a commit accepts it. *Needs:* nothing.
- **Task 10, the docs and the end.** Every page that still says Homebrew's LLVM
  (`testing.md`, `.clangd`, the presets' display names, `hardening.cmake`,
  `setup.md`'s clangd); how a tool's version is moved, step by step
  (`pixi.toml`, `pixi lock`, `checksums.txt`, `links.txt` for each place,
  `fetch.sh`, the proof); the plan and `docs/questions/tool-pinning.md`
  archived, #92's comment. *Needs:* Tomas's word for `just verify local deep`
  (an hour or more), and for any uninstall from Homebrew, which nothing here
  needs.

### What comes after the plan

1. **The brief's last decision, update pull requests by a bot** (with Tomas).
   What the research found: Renovate reads pixi's lock, perhaps without
   refreshing it on the hosted service; Dependabot does not; neither writes
   `checksums.txt` or `links.txt`. It and the plan close #92.
2. **Phase 1 step 4**, the last piece before the rewrite ("Next up").
3. **The rewrite's first group**, its plan first, and with it the comparisons on
   every system.

### How things work

1. The justfile's manual is the root `justfile`'s comment; what its build
   decided on its own is `docs/specs/justfile.md` §7.2.
2. The tools: `docs/architecture/setup.md` ("A new laptop"). GitHub's side: its
   "Where work runs" and `docs/architecture/stores.md` ("The two layers"). What
   runs where is one table, `validation/_places.py`.
3. `just test linux x64 engine`, `just build linux package` and
   `just verify everywhere` start runs of the branch checked out. They refuse
   work that is not pushed, and each run needs Tomas's go-ahead. A whole run is
   63 minutes cold and 27 warm.
4. A push to any branch starts the checks (4 minutes), and one to `main` the
   site too (3 minutes warm): push documents with the next change, on his word.

Tomas did not read the specs back ("i will not read, i trust in you"): where a
quote does not sound like what he meant, that is a misunderstanding to raise
with him, not a ruling to follow. He was told once, wrongly, that no sweep had
passed here: one did, on 2026-11-28 (`sqlearn-checks/sweep.json`); none since
the justfile rewrite.

Before work on the builds, the caches, the C++ tools, DuckDB's behaviour, git
worktrees or subagents, read that part of `docs/agents/traps.md`.

## In progress

- [verified] **The Linux wheel by Clang is built** (branch `linux-wheel`)
  (`7a55eff`, `657d2b9`, `54aead7`; they land together): the wheel's job is the
  same steps on every place; cibuildwheel, its container, `SQ_LINUX_GCC`,
  `SQ_TOOLCHAIN`, `validation/linux_ccache.sh` and the `duckdb-manylinux-*`
  layers go; `validation/_manylinux.py` refuses a wheel that needs more than
  glibc 2.28, tags it by the image's auditwheel and tries it on three Pythons,
  with no network. 134 deliberate breakages: 11 were not caught at first, all
  are now. A fresh review of it, which read auditwheel, the pinned images and
  the lock, found nothing that must fail the first run and eight things to mend:
  a folder to look in (RUNPATH) and a needed version that no symbol has passed;
  the image was pulled once, after the build; a failed run kept nothing. All
  fixed, 25 more breakages caught; the fixes had no second review.
- [verified] **The first real run was green** (46761090785 arm64, 46761086217
  x64, 14 and 23 minutes cold): Clang 23.1.6, glibc 2.25 at most, glibc's
  libraries alone, tried on 3.12 to 3.14 without the network, every outside
  piece in a row (arm64's map too), and both maps match the shipped module.
  x64's map opens `libmvec_nonshared.a` and takes nothing of it. GCC's rows and
  cases are gone.
- [verified] **Found in the maps:** the wheel holds all it uses of libstdc++,
  which holds Ryu (Boost's licence) and the first STL's code: now in `NOTICE`.
  Both are permissive; the STL's notice is no licence OSI names, inside a
  library that is allowed by name (ADR 0066).
- [verified] **Task 7's first run on Linux** (46761096827): two tests of 2,026
  failed, by their own setup (GCC under the name `clang++`, to which ccache
  gives an option of Clang's). Mended, seen red here with GCC as `c++`; green on
  both since (46768249154, 46768253341, on `972d9f3`): Python, engine and
  sanitizers.
- [verified] **Found by it, mended:** `validation/_wheel.py` took a check that
  died without a word, as a module that crashes on import does, for a pass.
- [verified] **Task 7 is done** (`542eaf5`, `84c117d`): every record's place
  holds the locked tools (`_tools.in_use`); a pass with other tools, another
  LLVM or one replaced meanwhile is recorded nowhere (`_tools.trusted`, looked
  at after the run); benchmarks take the machine alone. After it
  `just verify local` reran everything and a second pass skipped all that can be
  skipped.
- [verified] **What Task 7 found.** (1) The locked `clang` is a starter of a 72
  MB library, so a package built again under the same version was seen by
  neither ccache nor the C++ records, and old objects were reused: its packages
  are now in the compile launcher and, on Linux, in the stamp and the cache's
  key. (2) Older: a version's uncommitted date (`.d20261201`, from the checks'
  own outputs) moved the module's fingerprint, so eight types reran after each
  `verify`. (3) A fresh review found nine faults, two serious; fixed but one
  that only costs time (any package beside Clang, as openssl, recompiles its
  builds). 41 deliberate breakages are caught. The fixes had no second review.
- [assumed] **Task 7, not run:** with a Clang that conda-forge really built
  again, nor under MSVC.
- [verified] **Task 5 is done** (`44c7c3e`): on Linux the engine's CMake takes
  the locked Clang by itself (`sq_choose_compiler`, `engine/cmake/tools.cmake`),
  on libstdc++; the module holds its library and shows none of it; the recipes,
  the hooks, `doctor` and `setup` fetch and prove the tools there as on macOS.
  Python, engine and sanitize pass on x64 and arm64 (runs 46704484593,
  46704489410), the push checks on macOS (46704480860, 3 minutes). The branch
  `locked-linux` holds the same tree in four commits.
- [verified] **What Task 5 found.** (1) `CXX` was innocent: the trial exported
  `CMAKE_TOOLCHAIN_FILE`, so the test updated a compiler not in use: no hole.
  (2) CMake compiled the library's module sources (`std.cc`) beside ours under
  Clang, on the Mac too, and Linux's test selection could not be read: scanning
  is off under Clang. (3) A download failed once with 618 and had no retry. (4)
  A fresh review found eleven faults, one of which would have failed the weekly
  check each Monday; all fixed, 33 deliberate breakages caught. The fixes had no
  second review.
- [assumed] **Not run since Task 5:** the weekly check and the scan. The wheels'
  speed is not compared, by Tomas's ruling.
- [verified] **A small old fault, left:** `just test linux ...` asks GitHub
  about a run it has just started and takes a 404 as the answer; the run goes
  on.
- [verified] **Task 4 is done** (`4edb6f3`), macOS takes its tools from the
  lock: every recipe puts `tools/bin` first on the `PATH` and passes it on as
  `SQ_TOOLS`; a command that uses tools proves them once (`SQ_PROVED` names the
  tools and the lock) and refuses to start otherwise; LLVM, the hooks, `doctor`,
  `setup`, the macOS runner and Mull's plugin take theirs from it; a build
  folder made with other tools, or that found another Ninja or ccache, refuses
  (`engine/cmake/tools.cmake`). A fresh review found five serious holes, fixed;
  the fixes had no second review. Nothing of it has run on GitHub.
  `tests/conftest.py` sets `SQ_TOOLS` to no folder, so that a test's fake tools
  win.
- [verified] **What Task 4 showed:** the module by Homebrew's CMake and Ninja
  and by the locked ones is the same byte for byte (SHA-256 `9cb60a0c…`), before
  the review's fixes; after them its 533 compile commands are the same. Known
  and left: `clean` and `stores` ask for no proof, so without tools they may ask
  Homebrew's ccache; "Homebrew LLVM" in pages and preset names (Task 10).
- [verified] **Left by Task 4 on this Mac:** the build folders made before it
  are moved to the session's scratch folder, not deleted (they remembered
  Homebrew's ccache, Ninja, archiver and, for LLVM's, its libc++); Homebrew's
  own tools stay installed, and nothing uses them but git and the clangd below.
- [verified] **Known of the locked tools:** both Linux environments were proved
  on the Mac, but for eleven names each that differ in case alone; the proof
  holds programs of `bin/` to be runnable, not those of `libexec` and `sbin`; it
  is no defence against whoever can write to the checkout; the arm64 wheel's map
  was never looked into; "Homebrew LLVM" still stands in the presets' display
  names and in passing in some pages (Task 10).

Nothing else is half done. What is known and left:

- [verified] **The actions, never run:** Windows in the new workflows, the
  release, and the weekly check (Mondays by itself). Nor has the bound on the
  cache layers (`d6206e0`) run for the wheels, which need it most: watch that
  their layers stop growing (8.8, 3.2 and 3.3 MB on 2026-11-30).
- [verified] **Known of the actions:** a release's wheels are compiled from
  source alone, and the module its tests run on is not; Linux's `sweep` is
  `deep`, the audit being macOS's; a place's wheel waits for every place.
- [verified] **The review's minors, deferred:** a race that can delete a new
  DuckDB layer (one cold run); `Machine.minutes` read by nothing;
  `just validate linux all` refuses with no words; `python=3.12` is not told
  from the default; no pause between two looks at a run; a force-push to `main`
  is checked by nothing; options beside `build ... package` are dropped. The
  review's fixes (`b8979bd`) have had no second review, but every one but the
  release's has run since.
- [verified] **The justfile's review** (`a72f372`, `215dc91`), left of its 33
  points: `dry=yes` reads the last build, so after a compiler or CMake change it
  can say "would be skipped" where the run would not; a skipped `package` keeps
  the version of the commit it was built at. Its fixes have had no second
  review.
- [assumed] **#89, Windows: paused by Tomas after stage 2 of four.** Stages 1
  and 2 were green under the old workflow; stage 3 (the wheels, `f96ebfe`) is
  written and not run green; stage 4 is untouched. It starts now by `just verify
  windows` and `just build windows package`; stage 4 is also taking `staged` off
  in `validation/_places.py`. Spec `docs/specs/windows.md`, plan
  `docs/plans/2026-11-30-windows.md`, runs and problems in
  `docs/questions/windows-what-works-and-what-fails.md`.
- [assumed] **Phase 1 step 3's minor review findings**, left: the wheel's
  check neither installs the official `duckdb` beside it nor cuts the network.
  The whole list is in `git show 2b2580d:HANDOFF.md`.

## Waiting on the user

- **One decision of the brief** (`docs/questions/sqlearn-complete-setup.md`,
  A4), put with an example, the options and their costs: update pull requests by
  a bot. The other three, Bazel, DuckDB's version and the tools' pinning, are
  ruled (below). It and the locked tools close #92. (since 2026-11-30)
- **clangd:** `setup.md` tells him to link `~/.local/bin/clangd` to Homebrew's,
  a file of his machine: link it to the locked one instead? (since 2026-12-01)
- **uv is held to 0.13 or later, not to one version**, and just to none on the
  Mac: both start everything else, so they are outside the lock. Tighten them?
  (since 2026-12-01)
- **The tooling is eleven times the engine it serves**: about 12,600 lines in
  `validation/` and 17,900 of Python tests, against 2,800 of C++. Offered to
  him: a review, piece by piece, of what each saves and costs, before more is
  built. (since 2026-12-01)
- **The old build folders** Task 4 moved to the session's scratch folder: delete
  them? A fresh build replaced each. (since 2026-12-01)
- **This file's size:** he allowed it past the skill's 20,000 characters. Write
  that into `CLAUDE.md`? (since 2026-12-01)
- **The branches `pixi-probe` and `locked-linux`** (here and on GitHub),
  `linux-wheel` and `tools-in-records` (here alone): delete them? Nothing needs
  them. (since 2026-12-01)
- **`std::mdspan` and `std::flat_map`:** the rule against them came of GCC 14,
  which is gone. May the C++ use them? (since 2026-12-01)
- **C++26**: the C++23 rule's condition was the agent's, not his, and four
  options are before him (`docs/questions/cpp-26.md`). (since 2026-12-01)
- **pixi 0.85.0 came from Homebrew** on 2026-12-01 at 06:17, and no command of
  the session's installed it: his, or not? pixi's cache here is ten months old,
  so it was more likely an update. Nothing of ours uses it. (since 2026-12-01)
- **The old workflow's scan results** (`release-tier.yml:codeql`) are still on
  GitHub beside the new ones: an alert fixed later stays open there until they
  are deleted. Two CodeQL alerts stay open on his word (2026-11-30): cpptrace's
  `elf.cpp`, lines 94 and 289, an overflow its 16-bit fields rule out. (since
  2026-12-01)
- **Delete the merged branches?** `actions-redesign` and `justfile-rewrite`,
  here and on GitHub; both still hold `.idea/` in their history, which is
  untracked and in the Trash. (since 2026-12-01)
- **The justfile spec's §7.2**, what the build decided on its own; all but
  `vulnerabilities` (ruled) is proposed. (since 2026-11-30)
- **Whether bazelisk and Docker still have a use** on this Mac: the Bazel
  prototype's worktree is removed, and ADR 0083 took Docker out of the plan.
  (since 2026-11-30)
- **`.DS_Store` in `.gitignore`?** It is ignored in this clone only
  (`.git/info/exclude`). (since 2026-11-30)
- **Six tests read `build/<this Python's tag>`** and skip without it on 3.13
  and 3.14 (`tests/engine/test_presets.py`, `test_sanitizers.py`,
  `tests/validation/test__crash_report.py`): switch them to
  `validation._groups.installed_build`? It may bring new failures. (since
  2026-11-29)
- **An LLVM issue for TypeSanitizer's missing `aligned_alloc` hook on macOS**
  (#87): first find which LLVM release has it. (since 2026-11-29)
- **A ruling, with step 4's measurement** (ADR 0065): Linux's libstdc++
  builds define `_GLIBCXX_ASSERTIONS` in every flavour, release included, the
  agent's call of 2026-11-28.
- **The first benchmarks, `just bench local all`** (ADR 0081): `bench_buffer`
  and its profile, seconds each, on an idle machine. Awaits your go-ahead.
- **Only if storage is ever wanted past 10 GB:** the organisation's Actions
  budget above $0. Storage is 1.2 GB.

## Next up

- **A sandbox of our own around a sweep's checks** (ADR 0080, its section of
  2026-12-01): ruled, **not to be started until Tomas says so**. A trial first.
- **A sweep**, the first since the justfile rewrite (`just verify local sweep`):
  its audit takes up to an hour on every core, so on his word.
- **#91**, half done: a cold run still compiles DuckDB twice; a warm one
  neither.
- **The module's fingerprint, taken once a command**: it costs 6 to 13 seconds
  and every type that reads it pays it, so a `verify` that skips everything
  takes over a minute.
- **The long shell bodies into script files**, linted and tested (the justfile
  spec, §8, point 2).
- **Move the tools out of `validation/`** (Tomas, 2026-11-30, "A then C"):
  the folder holds the validation runners' framework and about 25 tooling
  scripts under one word. The justfile work put its
  modules there too (the justfile spec, §8).
- **#89, Windows**, stage 3, then stage 4.
- **Phase 1 step 4: the review and the measurements** (spec §3.7 of
  `docs/specs/native-engine-phase-1.md`), the last piece of the preparation
  before the rewrite: the libraries kept or replaced; sqlearn's DuckDB build
  against the official one; the hardened standard library's cost. The last
  two are benchmarks, each on Tomas's go-ahead (ADR 0072).
- **Then the rewrite's first group**, its plan first. With its first
  validation runner: `validate` joins the selection's own checks, and every
  system's machines in `validation/_places.py` (ADR 0016), and #86's item 13.
- **The first GPU kernel** (#84) needs a CMake rule that compiles Metal on
  macOS alone, and the Metal toolchain on GitHub's macOS runner, which is
  not checked.
- Trim the old Python's dependencies when nothing active uses them (numpy
  leaves the runtime once XᵀX and `eigh` are C++, ADR 0063, with an ADR
  replacing 0057). The published validation pages (ADR 0016) are still to
  build. Free-threaded Python: `docs/questions/free-threaded-python.md`. #75
  is fixed in the C++, not in Python. After the rebuild: the rest of
  exploration, then the application.

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`.

- Background work writes to `tasks/*.output`: a command that reads "the newest"
  finds its own output and feeds on it, up to 5 GB. Name the file. (2026-11-30)
- A test seen passing with its code broken proves nothing: look at why before
  going on. It found an unstable cache hash once, and three weak tests.
  (2026-11-30)
- `No sweep has passed here.` is printed by scratch repositories too: the record
  is `sqlearn-checks/sweep.json` in git's common directory. (2026-12-01)
- **CMake remembers the tools it once found** (Ninja, ccache, the archiver, the
  linker flags): "every test passed" on old folders was a mixture of Homebrew's
  and the locked tools. Look into `build.ninja`, not at the exit code.
  (2026-12-01)
- **uv hands back the wheel it built before**: three "equal" builds were one. An
  empty `UV_CACHE_DIR` each, `CCACHE_DISABLE=1` and
  `SETUPTOOLS_SCM_PRETEND_VERSION`, in one folder, for a byte comparison.
  (2026-12-01)
- **conda's clang**: on Linux it reads a settings file even with
  `clang-no-conda-cfg`; its libFuzzer is libstdc++'s; release links want
  `-pthread`; an activated environment puts conda's `ld`, `ar` and `ranlib`
  first: never activate it. (2026-12-01)
- **pixi's record of a link to another package's file holds the SHA-256 of
  nothing**, and it writes the folder's path into files: a copied checkout runs
  the first one's tools. (2026-12-01)
- **A `uv run` in a recipe rebuilds the module** when an engine file changed, so
  a broken configure shows as the failure of something else (`fmt`).
  (2026-12-01)
- **A mutation run rewrites the files it mutates**: run nothing else on them
  meanwhile, and give a reviewer a frozen copy. `pytest -n -x` ends with 2, not
  1, when a test failed. (2026-12-01)
- **`just build local all` builds the site into `_site/`**, which git does not
  ignore and `verify` leaves out: the spelling and files checks then fail on it,
  and a `git add -A` takes it. (2026-12-01)
- **`just test linux ...` refuses while `validation/tests.json` is refreshed and
  not committed**, though it is the checks' own output: look that the run has
  started before saying so. (2026-12-01)
- **A commit after a failed check in one shell line is made all the same**
  unless they are joined by `&&`: a broken script was pushed to `pixi-probe` so.
  (2026-12-01)
- The pre-commit hook needs the built module (`ty`): a worktree without it
  cannot commit. A throwaway branch is committed from this checkout.
  (2026-11-30)

## Just finished

- **The locked tools, Task 5**: Clang alone on Linux (`44c7c3e`). `main` pushed
  on Tomas's word: the checks (46709263422) and the site (46709263373) pass.
  (2026-12-01)
- **The locked tools, Tasks 1 to 3**: the trials, the lock and its fetch
  (`f9cc209`), the proof (`cba9deb`). (2026-12-01)
- **Ruled by Tomas:** the five decisions under "Start here", with their ADRs;
  and before them Bazel, weighed again: a sandbox of our own, not started for
  now (ADR 0080, `docs/questions/archived/bazel-weighed-again.md`). (2026-12-01)
- **The licences of what the Linux wheel holds from outside the build**: listed,
  in `NOTICE`, and checked by the linker's map (`b3f0515`, `f56b9b5`). Not run
  on a runner yet. (2026-12-01)
- **Corrected:** the spec promised `std::mdspan` and `std::flat_map` on every
  compiler; GCC 14 has neither (`214d57d`). (2026-12-01)
- **The scan's first run** by `scan.yml` (46582974648, on `fdd140d`, 4.8
  minutes): green, the same two alerts and nothing new. (2026-12-01)
- **#93, #94, #95 and #96** closed, and #92's building done: merged, run and
  measured; the wheels' layers are bounded. On the way: a runner's own CMake
  ahead of ours (`ab16701`), and C++ tests that built DuckDB first (`8c888a6`).
  (2026-12-01)
- **The actions, #92, Tasks 1 to 10** of the plan: `edc2cfb` to the branch's
  head. Found on the way: the cache's hash changed on every call where
  `SQ_LLVM_ROOT` names an LLVM that is not there, the Linux wheels' runner
  (`f751105`). (2026-11-30)
- **The justfile rewrite, #92**: `4e31b6a` to `ea415bd`. Fixed on the way:
  tornado's open redirect (`757bf1f`); two failures left by #89, six mutants at
  old lines (`09da7e0`) and the Windows sources in the Mac's coverage gate
  (`46b9294`); the review's findings (`a72f372`); a wheel build moving the
  module's fingerprint (`215dc91`). (2026-11-30)
