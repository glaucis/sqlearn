---
type: note
tags: [windows, msvc, ci, arm64, duckdb, bazel, crash-handler, ccache]
summary: "Running log of Windows (x64 and arm64) porting for sqlearn: what built and failed on MSVC across CI runs, fixes made, and open decisions for Tomas, through stages 1-3 and the Bazel rebuild."
related: [docs/specs/windows.md, docs/plans/2026-11-30-windows.md, docs/specs/archived/native-engine-phase-1.md, docs/plans/archived/2026-12-03-bazel.md, validation/_crash_report.py, validation/_wheel.py, tests/conftest.py]
mdindex: [type=edb465, tags=13b720, summary=f4e5b8, related=48561d, qmd=4258da]
qmd: {metadata: {type: note, tags: [windows, msvc, ci, arm64, duckdb, bazel, crash-handler, ccache], archived: false}}
---
# Windows: what works, what fails, and why

Started on 2026-11-30 with
[issue #89](https://github.com/glaucis/sqlearn/issues/89), for Tomas to read
and review. The spec is `docs/specs/windows.md`, the plan
`docs/plans/2026-11-30-windows.md`. Each entry says what was seen, in which
run, what was done about it, and what is left to decide. An entry is added
when the problem is met, not at the end.

## 1. Decisions left for Tomas

- Answered 2026-11-30, Tomas: "Yes. And would like debugs also on windows.
  Things might happen." Read as yes to the debug heap's leak report (§3.6),
  and as asking for what a Windows failure needs to be debugged afterwards:
  crash dumps, programs and symbols kept by a failed job (spec §4.10). The
  other two points of that message, the emulated bash on arm64 (§3.2) and
  the crash handler untested under AddressSanitizer (§3.4), are taken as
  accepted; **to confirm**.

- Answered 2026-11-30, Tomas: "No, keep them", to deleting the four
  Windows caches built with DuckDB's debug information (§4.7, 6.4 GB). They
  stay; how the Windows runs go on beside them is the next question (§4.7).

## 2. Known before the first run

Read from the code and from GitHub's and the tools' own pages on 2026-11-30,
before anything ran on Windows.

- **The runners carry MSVC.** `windows-2025` and `windows-11-arm` have Visual
  Studio Enterprise with the native MSVC tools, CMake and Ninja
  (runner-images' image pages). They do not have ccache.
- **Visual Studio 2027 is not on the runners.** An announcement on
  runner-images (issue #15373) was read on 2026-11-30 as saying the images
  had moved to Visual Studio 2027; run 1 showed otherwise: `windows-2025`
  has Visual Studio 18.12.1 (2026) with MSVC 19.52.37029, and runner-images'
  README names no 2027 label (read the same day). The jobs use the plain
  `windows-2025` and `windows-11-arm`, which follow GitHub's newest image. A
  comment on that issue reports clang-cl 20 failing with the STL ("expected
  Clang 22 or newer"): one more reason for MSVC, whose STL and compiler come
  together.
- **ccache's Windows arm64 build** is on its GitHub release
  (`ccache-4.14.3-windows-aarch64.zip`), though ccache.dev's download page
  lists only the x86_64 one: each runner gets its own processor's ccache, no
  emulation. Both zips are pinned by the SHA-256 GitHub's release lists.
- **ccache's compiler check:** `engine/cmake/ccache.cmake` asks the compiler
  for `--version`, which `cl.exe` refuses.
- **The crash group is POSIX** throughout: signals, `sigaltstack`,
  `dl_iterate_phdr` or dyld, `write(2)`, and its tests `fork`.
- **`raw::demangle`** reads `<cxxabi.h>`, which MSVC lacks; MSVC's
  `typeid(...).name()` is already readable but starts `class `.
- **cpptrace** is configured for libdl symbols, which Windows lacks.
- **The flags** in `engine/cmake/warnings.cmake` and `hardening.cmake` are
  GCC's and Clang's alone.
- **`just check-platform`** reads `uname -m`, which an x64 Git bash on an
  arm64 runner would report as `x86_64`.

## 3. Stage 1: sqlearn's own C++ on Windows

### 3.1 What MSVC's flags cannot give (2026-11-30, from the flags written)

These are gaps against the Clang and GCC builds, written into
`engine/cmake/warnings.cmake` and `hardening.cmake`; none is a failure.

- **No warning for an old-style cast, a float promoted to double, or an
  implicit fallthrough.** MSVC has nothing like `-Wold-style-cast` or
  `-Wdouble-promotion`; its fallthrough warning (C26819) runs only under
  `/analyze`. The must-not-compile case `fallthrough` is left out on MSVC.
  The same code is checked by Clang on the Mac, so the rule still holds for
  the code that ships; only a Windows-only line could slip past.
- **No `-ftrivial-auto-var-init`.** MSVC's only form of it is undocumented
  (`/d1initAll`); release and profile leave uninitialised locals as they are
  on Windows. The debug flavour's `/RTC1` catches a read of one at run time.
- **Sanitizers:** AddressSanitizer alone; no UndefinedBehaviorSanitizer,
  ThreadSanitizer, LeakSanitizer or TypeSanitizer. Whether this MSVC links
  AddressSanitizer for arm64 is checked at configure time; if not, `dev`
  builds without it, with a warning (to be seen on the first run).
- **The STL's hardening** is turned on by `_MSVC_STL_HARDENING=1`. Nothing yet
  shows that this MSVC's STL reads it.
- **Branch protection on arm64** (`-mbranch-protection=standard` elsewhere):
  no MSVC flag was set, as none was found documented for it. To look at.
- **The leak report of the debug heap** (spec §3.2 of
  `docs/specs/archived/native-engine-phase-1.md`) is not wired in yet: it needs
  a `_CrtSetDbgFlag` call in each test program's start. Deferred within stage 1,
  after the build is green.

### 3.2 Run 1: the setup works on x64; Git's bash is emulated on arm64

Run 46334192127, on `f666e53`, before any Windows code was written.

- **On `windows-2025` the whole setup worked:** `check-platform` passed,
  ccache 4.14.3 came from its pinned zip, `vcvarsall.bat` set 48 variables,
  the cache's hash was computed from `cl`'s banner, and CMake found
  "MSVC 19.52.37029.0" through `CC=cl`. `bash` is Git's
  (`C:\Program Files\Git\bin\bash.EXE`), not WSL's. The build then failed
  where it had to, on the POSIX code (`unistd.h`, `cxxabi.h`), 2 minutes in.
- **On `windows-11-arm`, `check-platform` refused the machine:** "This
  machine is Windows AMD64, but the Windows ARM64 runner is Windows ARM64".
  Git for Windows' bash there is an x64 program that Windows emulates, and
  an emulated x64 process sees `PROCESSOR_ARCHITECTURE=AMD64` and no
  `PROCESSOR_ARCHITEW6432` (that one is set only for 32-bit x86 programs).
  Fixed in `053fe09`: the check reads the machine's processor from the
  registry (`reg query …\Session Manager\Environment`), says when the shell
  is emulated, and `ci-msvc-env` refuses a `cl` whose banner does not name
  the runner's processor. The shell being emulated is accepted: it only
  starts the tools. **For Tomas:** whether that is enough, or the jobs should
  find a native arm64 bash.

### 3.3 Run 2: the arm64 check passes; MSVC's string_view iterators

Run 46335434047, on `412a51d`, the first with the Windows code.

- `check-platform` passed on arm64 with the registry's ARM64 ("the shell
  runs emulated, as AMD64"), and `cl` there compiles for ARM64 natively.
- Both runners stopped at the same file:
  `core/parse_version.cpp` handed `std::from_chars` a `string_view`'s
  iterators, which libc++ makes plain pointers and MSVC's STL makes classes
  (`error C2665`). The standard asks for pointers; the code passed the Mac and
  Linux by luck. Fixed in the next commit with `std::to_address`, which is
  right on every compiler. A finding about portability, not about Windows.
- Ninja stopped at the first failed file, so a run showed one error at a time.
  `just verify-windows-engine` now builds with `ninja -k 0`, so one run names
  every file MSVC refuses.

### 3.4 Run 3: the handler works; GCC and Clang spellings in the tests

Run 46335977014, on `2dbda94`, with `ninja -k 0`.

- **The Windows crash handler works.** In the debug build every child wrote
  its report (an access violation, a stack overflow, an abort) and the
  parent's checks passed. AddressSanitizer's canary passed in `dev`, so MSVC
  links AddressSanitizer on both x64 and arm64.
- **MSVC's AddressSanitizer takes a crash before any filter**
  ("ERROR: AddressSanitizer: access-violation", exit code 1), so under it the
  cases that crash on purpose test its runtime, not sqlearn's handler. They
  are tagged `[dies]` and left out of `dev` on MSVC, as the TypeSanitizer
  build leaves the crash group's tests out. The same cases run in `debug` and
  `release`. **For Tomas:** the crash handler is untested under
  AddressSanitizer on Windows; it is tested without it.
- **The tests used GCC and Clang spellings** MSVC refuses: `__has_feature`
  (MSVC says `__SANITIZE_ADDRESS__`), `[[gnu::noinline]]`
  (`__declspec(noinline)`), `#pragma GCC diagnostic`, and `__builtin_trap` in
  the fuzz target (`std::abort` on MSVC). Each now has its MSVC form.
- **C4702, unreachable code,** fires on the `return` after a Catch2 `FAIL`
  that other compilers need. It is off in the test programs on MSVC alone.
- **Two of the test's own mistakes:** `_CrtSetReportMode` is a macro in the
  release runtime, so `::_CrtSetReportMode` does not compile there; and
  `"/state"` is not an absolute path on Windows (no drive), so the
  report-directory test now builds its absolute path on the system it runs
  on.

### 3.5 Run 4: two slips in the new tests; why ccache hit so little

Run 46336844337, on `355d67f`.

- `test_raw` did not link: the new Windows check compared two
  `std::string_view`s, which Catch2 here cannot print (the same limit is in
  HANDOFF's traps for the Mac); it compares `std::string`s now. In the release
  runtime `_CrtSetReportMode` is a macro of nothing, so the loop variable it
  takes was unused (C4189).
- **ccache hit 15 and 30 of 628 compiles.** That is #90's rule, not MSVC: a
  cache is saved once a key, and run 2 saved a partial one after stopping at
  its first error, which runs 3 and 4 restored. Whether ccache serves MSVC's
  objects is shown by the first warm run after a green one (§3.6, to come).

### 3.6 Runs 5 and 6: stage 1 is green, and ccache serves MSVC whole

- **Run 46337537636 (`cb7185b`), cold: green on both runners.** Every test of
  the three presets passed: `release`, `debug` and `dev` with
  AddressSanitizer (its canary passed on x64 and arm64). 7.2 minutes on x64,
  6.0 on arm64. The full cache was saved.
- **Run 46338377901 (the same commit), warm: green, 1.9 minutes on x64 and
  3.1 on arm64.** ccache hit 629 of 629 cacheable compiles on each runner
  (100%), 3 uncacheable (CMake's own compiler checks). So `/Z7` and the
  `content` compiler check do what they are for: MSVC's objects are cached
  as Clang's and GCC's are.
- **The caches:** `build-Windows-X64-windows-engine-…` 278 MB,
  `build-Windows-ARM64-windows-engine-…` 271 MB.
- Not done in stage 1: the debug heap's leak report (§3.1), which needs a
  hook in each test program and would print the C runtime's and Catch2's
  globals freed at exit as leaks unless filtered. **For Tomas:** whether it
  is wanted, given that LeakSanitizer and `leaks` cover the same code on the
  Mac and Linux.

### 3.7 The leak check's first form listed the test libraries' blocks

Run 46341343574 (`7180954`). The first leak check compared the debug heap
between the test run's start and end: every program "leaked" 36 to 60
blocks, and the canary 15 where it leaks 1. Those are Catch2's and
RapidCheck's own blocks, made once during the run and freed at exit. The
check now arms the C runtime's check at exit (`_CRTDBG_LEAK_CHECK_DF`), which
runs after the static objects are destroyed, and fails the program from the
runtime's report hook when its list is not empty. The crash dumps' folder was
set on both runners (`D:\a\_temp\dumps`, `C:\a\_temp\dumps`).

## 4. Stage 2: DuckDB, the module and the Python tests

### 4.1 Run 1: Visual Studio's generator, a DuckDB deprecation, no arm64 builds

Run 46338800539 (`063183d`), cold.

- **x64:** DuckDB, duckdb-python and sqlearn built with MSVC for 26 minutes,
  then sqlearn's bindings failed: DuckDB's headers call `std::atomic_load`
  and `std::atomic_store` on `shared_ptr`, which MSVC's STL deprecates under
  C++20 (STL4029, warning C4996), reported inside `<memory>`, where the
  system-header rule does not reach; our warnings are errors. It is
  DuckDB's use, so the deprecation is silenced for the bindings alone
  (`_SILENCE_CXX20_OLD_SHARED_PTR_ATOMIC_SUPPORT_DEPRECATION_WARNING`).
- **scikit-build-core built with Visual Studio's generator** ("Building for:
  Visual Studio 18 2026"), not Ninja: its default on Windows. ccache runs
  only through a compiler launcher, which that generator ignores, so the
  build was not cached. The Windows jobs set `CMAKE_GENERATOR=Ninja`.
- **arm64:** `uv sync` failed before any build: `typos` has no build for
  Windows on arm64, so uv tried to build it from source. Five locked
  packages have none (read from `uv.lock`): `catboost`, `lightgbm` and
  `pyarrow`, used only by the old Python, and `rumdl` and `typos`, lint
  tools. Each now has a marker leaving it out on Windows arm64, rather than
  being dropped: trimming the old Python's dependencies is HANDOFF's own
  item. **For Tomas:** the Windows arm64 environment has no `rumdl` or
  `typos`, so `just check` cannot run there; nothing asks it to.
- DuckDB's own sources raise MSVC warnings of their own (C4146, C4573,
  C4804, C4805); they build with DuckDB's flags, not ours, so they are only
  printed.

### 4.2 Run 2: the static runtime, a cache of the other generator, the leak check

Runs 46342324560 (`windows-engine`) and 46342328143 (`windows`), on
`64ac230`.

- **arm64 built DuckDB and sqlearn with Ninja, then the module did not link**
  (25 minutes): duckdb-python and DuckDB set `CMAKE_MSVC_RUNTIME_LIBRARY` to
  the static C runtime (`MultiThreaded`, their CMakeLists.txt), sqlearn's
  targets had CMake's DLL runtime, and one module cannot hold both (LNK2038,
  then LNK2005 for the STL's symbols). sqlearn now links the static runtime
  in every build on MSVC, debug or release, as DuckDB's official Windows
  build does, so the module needs no runtime DLL beside it. The presets'
  programs match the wheel.
- **x64 restored the partial cache that the Visual Studio generator's run
  saved, and Ninja found no `build.ninja`** in it. The generator is now in
  the cache's hash when the environment names one (`CMAKE_GENERATOR`), and
  only then, so no other job's cache went cold.
- **The leak canary passed where it must fail:** the runtime's own check at
  exit (`_CRTDBG_LEAK_CHECK_DF`) never ran in the DLL runtime, which skips
  its clean-up when the process ends. The check now registers its own exit
  handler from an object built before any other (`#pragma init_seg(lib)`), so
  it runs after every static object is gone, and calls `_CrtDumpMemoryLeaks`
  itself.

### 4.3 Run 3: the module builds with MSVC; one test, one tooling import

Runs 46345320126 (`windows-engine`) and 46345323329 (`windows`), on
`0f74d4d`, cold.

- **The module built with MSVC on both runners**: DuckDB, duckdb-python and
  sqlearn, with Ninja and the static C runtime ("Built sqlearn", 31 minutes
  on x64, 29 on arm64). The leak canary now fails as it must, and no test
  program leaks.
- **One C++ case failed everywhere:** the loaded images' test looked for
  `msvcp140.dll`, MSVC's C++ library, which the static runtime no longer
  loads. It looks for `kernel32.dll` now.
- **pytest stopped at collection:** `validation/_crash_report.py` opens
  `dladdr` from `ctypes.CDLL(None)` when it is imported, and Windows has
  neither, so three tooling test modules could not import it. The reader now
  takes no `dladdr` on Windows and names an image from its file there. No
  Python test ran yet on Windows.
- ccache hit almost nothing (1 of 1,156): the generator joined the key, so
  this run was cold by design.

### 4.4 Run 4: the Python tests run; sqlearn passes, the tooling's tests do not

Run 46350001931 (`ece4d7e`), warm: 9 minutes on x64, 16 on arm64; ccache
served 1,151 of 1,156 compiles.

- **Every C++ test passed**, the leak check's canary included.
- **pytest: 545 passed, 198 failed, 49 errors, 74 skipped.** Every test of
  what `sq.` does and of the build that makes it passed: the bindings, the
  bound types, the package, the build, the crash report's reader. Two of the
  library's own tests failed for their test harness, not for sqlearn:
  - `test_steady_memory` read the resident set with `ps`, which Windows lacks;
    it reads the working set through `GetProcessMemoryInfo` there now.
  - `test_extension`'s user extension was compiled with `cc`, which on the
    runner is MinGW's x64 gcc: on arm64 DuckDB refused its DLL ("%1 is not a
    valid Win32 application"); on x64 it loaded. It is compiled with MSVC's
    `cl` on Windows now, as a Windows user would build one.
- **The rest were the tests of the Mac's and Linux's tooling:** the checks,
  the docs build, the git hooks, the runners' machinery, the Clang presets,
  sanitizers, SQL tests and clang-tidy. They assume a POSIX shell and tools:
  a test `PATH` of `/usr/bin` and `/bin` with no Git `cygpath` (which `just`
  needs for a shebang recipe on Windows), `ps`, `os.stat().st_blocks`,
  clang's `-dump-raw-tokens`, `/` in CMake paths (`Invalid character escape
  '\a'`), files read as the locale's code page instead of UTF-8. No Windows
  job runs that tooling, and every one of those tests runs on the Mac and
  Linux, so they are skipped on Windows, by whole files and directories,
  from `tests/conftest.py` (`WINDOWS_SKIPPED`), each skip with its reason
  (spec §4.8). The recipes the Windows jobs do run (`check-platform`,
  `ci-tools-windows`, `ci-msvc-env`, `cache-hash`, `verify-windows*`) are
  proven by the jobs that run them. **For Tomas:** that split, or making the
  tooling run on Windows too, which would be its own piece of work.

### 4.5 Run 5: three slips in the two ported tests

Run 46352459624 (`bec231a`), warm: 5 minutes on x64, 10 on arm64.

- **pytest: 47 passed, 3 failed, 816 skipped.** The skips are the tooling's
  tests (§4.4); the 47 that ran are every test of what `sq.` does and of the
  build that makes it.
- **The user extension did not compile with `cl`:** DuckDB's own
  `DUCKDB_EXTENSION_ENTRYPOINT` macro writes `__declspec(dllexport)` twice
  under MSVC (warning C4141), which the test's `/WX` made an error. It is
  DuckDB's header, so the test turns that one warning off (`/wd4141`).
  Two tests build that extension, so two failed.
- **The steady-memory probe failed in its child:** the ported call to
  `K32GetProcessMemoryInfo` had no declared argument types, so ctypes passed
  the process's pseudo-handle (-1) as a 32-bit int. It declares them now.
  pytest showed only `CalledProcessError`, without the child's error; the
  test now asserts the exit code with the child's standard error as the
  message, so a failure says why.
- Fixed in `5c9b84d`; the rerun is run 46353914815.

### 4.6 Run 6: arm64 green; x64's working set settles slowly

Run 46353914815 (`5c9b84d`), warm.

- **`windows (windows-11-arm)` passed:** every C++ test, and pytest 50
  passed, 816 skipped (the tooling's tests). Stage 2 is green on arm64.
- **On x64 one test failed, `test_steady_memory`:** the working set grew
  5.27% from round 2 to round 10, past the 5% the test allows. Its shape is
  a set settling, not a leak: after round 2 it grew by 1,376 KiB, 528, about
  600, then 4 to 128, then 40 in all over the last rounds; a leak in a call
  grows it by the same amount every round. Windows' working set (pages
  touched) settles over about five rounds where `ps`'s resident set on the
  Mac and Linux settles after one. The test now measures from round 6 on
  Windows, after 5 settling rounds, still over eight rounds and still within
  5%; the Mac and Linux keep round 2. **For Tomas:** that change of baseline
  on Windows; the stricter alternative is a test of the slope over more
  rounds.

### 4.7 Run 7: stage 2 is green; its caches were 2 GB each

- **Run 46355408635 (`145437a`), warm: green on both runners**, 7 minutes on
  x64 and 9 on arm64; ccache 1,154 and 1,151 of 1,156 compiles; pytest 50
  passed, 816 skipped (the tooling's tests). **Stage 2 is green.**
- **The `windows` caches were 2.0 GB each** (`build-Windows-X64-windows-…`
  2,075 MB, `…-ARM64-…` 2,055 MB), five times Linux's 400 MB. The cause is
  mine: `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT=Embedded` for every
  configuration gave DuckDB's whole Release build full debug information in
  each object, where on Linux and macOS DuckDB's Release has none. The cache
  storage went to 6.71 GB; the first Windows wheels run (46354250534) would
  have saved two more of the same, past the cleaning job's 8 GB limit and the
  10 GB at which the $0 budget makes the cache read-only. It was cancelled;
  as a cancelled job does, it saved its partial caches (1,551 MB and 739 MB),
  so storage is about 9 GB.
- **Fixed:** debug information in each object for every target's debug
  configurations, and for sqlearn's own targets in every configuration (the
  release's line tables and `.pdb`); DuckDB's Release build takes none.
- **The four bloated caches must go** (`windows` and `windows-wheels`, both
  processors, 6.4 GB): their key does not change with this fix, a full cache
  is never saved again under its key, so every run would restore 2 GB and
  rebuild DuckDB from them. **For Tomas:** deleting them by hand (the
  cleaning job deletes only an older key's caches).

### 4.8 The Mac's checks refused the Windows-only sources

`just done` on the Mac, 2026-11-30, after the pause: the group fingerprints
(`validation/_groups.py`) and clang-tidy and include-what-you-use
(`validation/_tidy.py`) require a compile entry for every C++ source, and
no Mac build compiles `handler_windows.cpp`, the stack walk,
`test_handler_windows.cpp` or `engine/tests/msvc/`. `just check` and `just
test` do not run those checks, so every commit since stage 1 passed them.
Fixed: a source named `*_windows.cpp`, or under `engine/tests/msvc/`, is
Windows' (`_groups.WINDOWS_ONLY`); off Windows its text is still hashed into
its group, it needs no compile entry, and clang-tidy leaves it out (it could
not read `windows.h`). The stack walk is now `raw/stack_walk_windows.cpp`.
**For Tomas:** the Windows sources get no clang-tidy anywhere, since no
Windows job runs it; MSVC's warnings and `/analyze` are the nearest there.

## 5. Stage 3: the wheels

### 5.1 The job (`f96ebfe`)

- A staged job, `windows-wheels`, beside the `wheels` matrix rather than in
  it: `wheels` is part of `all`, and Windows joins `all` only at stage 4
  (spec §4.2). It builds each wheel on the runner as macOS does (`just
  build-package`, MSVC and Ninja), checks it (`just check-wheel`), and keeps
  it with the module's map (`just release-assets`) as the artifact
  `release-<runner>`, which the release job already collects by that
  pattern. A failed run keeps its dumps and symbols, as the other Windows
  jobs do.
- `validation/_wheel.py` takes `win_amd64` and `win_arm64` with the cp312
  abi3 tag, and refuses a 32-bit `win32` wheel and any tag but abi3.
- Its first run, cold, is run 46354250534.

## 6. Stage 4: Windows in the whole tier

Nothing yet.

## 7. The runs

| Run | Commit | Jobs | Result | Minutes | Note |
| --- | --- | --- | --- | --- | --- |
| 46334192127 | `f666e53` | `windows-engine` | failed, as expected | 2 (x64), 1 (arm64) | x64: setup works, POSIX code fails to compile; arm64: `check-platform` refused the emulated bash's AMD64 |
| 46335434047 | `412a51d` | `windows-engine` | failed | 3 (x64), 3 (arm64) | both: `std::from_chars` given `string_view` iterators |
| 46335977014 | `2dbda94` | `windows-engine` | failed | 5 (x64), 6 (arm64) | most of the C++ builds; GCC spellings in tests; crash cases under ASan; the handler works in debug |
| 46336844337 | `355d67f` | `windows-engine` | failed | 5 (x64), 6 (arm64) | `test_raw` link (Catch2 and `string_view`); C4189 in release |
| 46337537636 | `cb7185b` | `windows-engine` | **passed** | 7.2 (x64), 6.0 (arm64) | cold; every test of release, debug, dev |
| 46338377901 | `cb7185b` | `windows-engine` | **passed** | 1.9 (x64), 3.1 (arm64) | warm; ccache 629 of 629 hits on each |
| 46338800539 | `063183d` | `windows` | failed | 27 (x64), 2 (arm64) | x64: bindings vs DuckDB's deprecated atomics, VS generator; arm64: no `typos` build |
| 46341343574 | `7180954` | `windows-engine` | failed | 4 (x64), 5 (arm64) | the first leak check listed Catch2's and RapidCheck's blocks |
| 46342324560 | `64ac230` | `windows-engine` | failed | 2 (x64), 4 (arm64) | the leak canary passed: the runtime's exit check never ran |
| 46342328143 | `64ac230` | `windows` | failed | 3 (x64), 25 (arm64) | arm64: static vs DLL C runtime in one module; x64: a Visual Studio build folder restored |
| 46345320126 | `0f74d4d` | `windows-engine` | failed | 6 (x64), 8 (arm64) | `test_raw` looked for `msvcp140.dll`; the leak check works |
| 46345323329 | `0f74d4d` | `windows` | failed | 41 (x64), 31 (arm64) | the module built; pytest stopped at collection (`dladdr`) |
| 46350001931 | `ece4d7e` | `windows` | failed | 9 (x64), 16 (arm64) | warm; C++ green; pytest 545 passed, 198 failed, 49 errors (the tooling's tests) |
| 46352459624 | `bec231a` | `windows` | failed | 5 (x64), 10 (arm64) | pytest 47 passed, 3 failed (the ported tests), 816 skipped |
| 46353914815 | `5c9b84d` | `windows` | arm64 **passed**, x64 failed | 5 (x64), 11 (arm64) | x64: the working set settles past 5% (`test_steady_memory`) |
| 46355408635 | `145437a` | `windows` | **passed** | 7 (x64), 9 (arm64) | stage 2 green; caches 2 GB each (DuckDB's Release with debug information) |
| 46354250534 | `f96ebfe` | `windows-wheels` | cancelled | 27 | cancelled before it saved two more 2 GB caches; saved partial ones (1.5 and 0.7 GB) |

## 8. Under Bazel (part 8 of the move, 2026-12-06)

Stages 1 and 2 again, built by Bazel with a toolchain of ours over the image's
MSVC, beside the CMake jobs above, before part 7 deletes them. Every run and
ruling is in [the move's plan](../plans/archived/2026-12-03-bazel.md), "Part 8a,
as built" and "Part 8b, as built"; here each problem met, with its run, as §3
and §4 are written.

### 8.1 Bazel on the runner: the processor, the paths, the shell

- **Git's bash says `x86_64` on `windows-11-arm`** (§3.2 again):
  `tools/fetch.sh` reads the processor from the registry, so the arm64 runner
  gets Bazel's arm64 binary, and the toolchain checks `vcvarsall.bat`'s
  processor against the registry's (runs 47624290758, 47624293339: the probe
  green).
- **The output root `C:/sqb`**: the default root under the user's profile
  eats about 75 of MSVC's 260 characters; the runner's home `.bazelrc`
  shortens it (`engine/bazel/windows_runner.bazelrc`).
- **A shell script is no Windows program**: a Starlark test rule whose
  program was a `.sh` failed with error 193 ("not a valid Win32 application",
  47640111650); every test now runs through `sanitizer_env.sh` under Git's
  bash, named by `BAZEL_SH`.

### 8.2 The MSVC toolchain

- **rules_cc's legacy features speak GCC**: with `no_legacy_features` there
  was no `strip` action (47630441490), and `/Zs` writes no file, so the
  header's parse became a compile of the header alone (47631340636); a link
  of archives alone fails LNK1561 (47631782883). Green at 47632214568 and
  47632217458.
- **The action key and the runner's `PATH`**: the toolchain's environment is
  `vcvarsall.bat`'s own additions alone; the key's `PATH` still holds Git's
  folders, Bazel's own from `BAZEL_SH` (47635651919), accepted as stable.
- **A relink must give the same bytes**: `/Brepro` on the compile, the
  archive and the link, and `relink_test` failed without it (the planted
  fault, 47636134500).

### 8.3 Stage 1: the flags, the canaries, the `.pdb`

- **Today's lines read from today's presets on the runner** (47638261902,
  47638264887): MSVC 14.52, `-std:c++23`, no `/GR`; Bazel's four flavours are
  written from them.
- **A link from the disk cache came without its `.pdb`**: the `asan` canary's
  report named no file and `crash_test`'s stack no function (47651223628,
  47651226443); the links now declare their `.pdb` and every command fetches
  it beside a cached program (47653703551, 47653706124 green). The by-change
  tier cannot see this: a cached result travels with its cached link.
- **A Windows test's log is sometimes cut** at its end (Git's bash, the
  console's last write): the result is read from the exit code, never from
  the log.
- Stage 1 green by change and in the full tier on both places on `1d15798`
  (47652082872, 47652085494), then a second full round there failed for the
  `.pdb` never fetched (47653060942, 47653067016); green in both tiers since
  `fdc4ce3` (47653703551, 47653706124), every CTest test of 46355408635
  beside its twin.

### 8.4 Stage 2: DuckDB's step under MSVC

- **ccache refuses to run without `USERPROFILE`** (47660765041).
- **Object paths past 260 characters**: C1083 at 88 of 479 compiles, a path of
  268 (47661454390); the step's folder moved to the output base's `_duckdb`,
  then `CMAKE_OBJECT_PATH_MAX 240`, the longest path 238 (47669401026).
- **Cold, the step takes 30.1 minutes on x64 and 22.6 on arm64**
  (47665513653, 47665516459; §4.3 measured 26 to 31 under CMake); warm 66 and
  97 s, 459 of 459 ccache hits; with nothing changed, not run.
- **Git's bash turns an MSVC flag into a path**: `/W4` became `C:/Program
  Files/Git/W4` (the planted fault, 47677046692); `MSYS2_ARG_CONV_EXCL` keeps
  the step's flags as written.

### 8.5 Stage 2: the module and the Python tests

- **System headers warned as ours**: nanobind's C4864 under `/WX` until the
  toolchain gave system folders as `/external:I` (47674946503).
- **LNK4217 on every module link**: the registration loader lacked
  `DUCKDB_STATIC_BUILD`, which CMake gives inside `_duckdb` (47683465198 after
  the fix: none).
- **git through a link exits 0xC0000135**: a program run through a link looks
  for its DLLs beside the link, so each test tool's own folder goes on `PATH`
  (47688926407).
- **The tests' git reads no system configuration**: a CRLF checkout read every
  submodule file as edited (`pins_test`); it reads with `core.autocrlf=true`
  on Windows.
- **DuckDB's `INSTALL` with no `USERPROFILE`**: `test_extension` failed with
  "Failed to get length for normalized path" (47687054870); the test gets its
  own.
- **Windows keeps no folder read-only**: `pytest_main_test`'s two read-only
  cases are skipped there, a loss.
- **Today's Python tests on today's tree stop at collection errors** in two
  files of `WINDOWS_SKIPPED` (`test__tools.py`'s `os.geteuid`,
  `test_linalg_benchmark.py`'s import; 47691803570), written, not fixed.
- **The reference count**: run 46355408635's last line is 50 passed and 821
  skipped (§4.7 says 816).
- Stage 2 green in both tiers on both places since `50ae735` (47702036468,
  47702039546, 47702051408, 47702054621), and again on `0b8bdcc`
  (47706575546, 47706581596, 47706578651, 47706584647), and after the
  whole-branch review on `03cdbdd` (47714568893, 47714576209, 47714572777,
  47714579608).
- **A child pytest climbs to the execroot's config** on Windows, where tests
  run unsandboxed: `pytest_main_test`'s fixture listed the execroot while a
  `local-spawn-runner.*` file vanished (47712746632); the child now has a
  config of its own (`03cdbdd`).

### 8.6 What stays paused

Stage 3 (the wheels, their checks, `just crash-report` on MSVC's map) and
stage 4 (Windows in the whole tier, the checks on Windows, clang-tidy for the
five Windows sources) wait for #89, now to be built on Bazel.
