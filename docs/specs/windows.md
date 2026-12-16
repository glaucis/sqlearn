---
type: spec
tags: [windows, msvc, ci, build-cache, ccache, crash-handler, wheels, github-actions]
summary: "Spec for building, testing and packaging sqlearn on Windows (x64 and arm64) with MSVC on GitHub runners, covering CI jobs, ccache caching, the Windows crash handler, MSVC flavours, wheels and debugging support, delivered in stages."
related: [docs/plans/2026-11-30-windows.md, docs/questions/windows-what-works-and-what-fails.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/native-engine-phase-1.md, docs/architecture/stores.md, engine/tests/msvc/leak_check.cpp]
mdindex: [type=d4f02e, tags=8d6034, summary=a58d09, related=747080, qmd=fb2ce9]
qmd: {metadata: {type: spec, tags: [windows, msvc, ci, build-cache, ccache, crash-handler, wheels, github-actions], archived: false}}
---
# Windows: sqlearn built, tested and packaged with MSVC on GitHub

Status: approved by Tomas on 2026-11-30, in stages ("Do it in stages ... then
basically just follow a plan"), from the talk of that day.
[Issue #89](https://github.com/glaucis/sqlearn/issues/89). The plan is
`docs/plans/2026-11-30-windows.md`; what goes wrong on the way is written down
in `docs/questions/windows-what-works-and-what-fails.md`. Where this spec makes
a call of its own, it says "(spec's call)".

**Amended on 2026-12-03 by
[ADR 0090](../adr/0090-the-build-and-the-checks-move-to-bazel.md)**: the build
moves to Bazel. Part 8 of [the Bazel spec](archived/bazel.md) (§8) tries the two
stages green today (the engine's tests, the Python tests) under Bazel before
part 7 deletes the CMake build they use, and brings it to Tomas if Bazel with
MSVC cannot carry them. What this spec decides on CMake, its presets and ccache
(§4.4, §4.6, §4.7) is redone for Bazel then. The pause of #89 holds for
everything beyond those two stages.

## 1. Why

ADR 0062 names Windows x86_64 and arm64 among sqlearn's platforms, and the
release tier builds macOS and Linux only. Tomas, 2026-11-30: Linux and Windows
are built and tested on GitHub's runners, the Mac builds macOS alone (ADR
0083); "can we have it all done and have cache and etc with msvc?"; "use latest
2027 images if you can"; "try to make all with cache and etc. will be handy
later"; and any issue or problem found is written into a file under
`docs/questions/` for him to review later.

## 2. What done means

1. sqlearn's own C++ groups (`core`, `raw`, `crash`) build with MSVC and their
   Catch2 tests pass on Windows x64 and arm64, in the release flavour and in
   the flavours MSVC can give (§4.6).
2. DuckDB, duckdb-python and sqlearn build into the `_duckdb` module with
   MSVC, and the Python tests that test sqlearn (§4.8) pass on both.
3. A Windows wheel for each processor (`cp312-abi3-win_amd64`,
   `cp312-abi3-win_arm64`) is built, checked by `just check-wheel` and kept
   with its linker map, as the macOS and Linux wheels are.
4. Each Windows job restores and saves its build cache (ccache's directory
   and the build folders) as the other jobs do, cleaned by `clean-caches`.
5. Windows joins the release tier's `all` and the release job, so a release
   needs Windows green.
6. The docs that describe platforms say so: `docs/architecture/stores.md`,
   `setup.md`, `testing.md`, the crash reports page, ADR 0069's Windows line.

## 3. Approaches

Three were weighed on 2026-11-30:

- **A. In stages (chosen by Tomas).** One spec and one plan, worked in order:
  the engine's groups alone first (a round is minutes), then DuckDB and the
  module, then the wheels, then joining `all`. Each stage finds MSVC's
  differences while the rounds are short.
- **B. All at once.** Fewer steps, but every MSVC error in sqlearn's code
  would come behind a cold DuckDB build of 15 minutes or more.
- **C. Two pieces of work**, the port and then the packaging, each with its
  own design: cleaner to review, slower overall.

## 4. Decisions

### 4.1 The compiler and the images

- **MSVC** (`cl.exe`), as spec §3.8 of
  `docs/specs/archived/native-engine-phase-1.md` says: Python and DuckDB's
  official Windows builds use it. clang-cl stays the fallback should MSVC's
  C++23 gaps block (Tomas chose MSVC, 2026-11-30).
- **The runners:** `windows-2025` (x64) and `windows-11-arm` (arm64), which
  follow GitHub's newest Windows image. Tomas asked for the Visual Studio
  2027 images if they can be had; none exists yet: run 1 found Visual Studio
  18.12.1 (2026) and runner-images names no 2027 label (2026-11-30). The plain
  names take the newer one when GitHub ships it.
- **MSVC's environment** is set by Microsoft's `vcvarsall.bat` in each job,
  for the processor of the runner (native on both): a step that exports the
  variables it sets into the job's environment, so `just`, CMake and uv's
  build all find `cl.exe`. No third-party action (spec's call).
- GitHub updates Visual Studio under us. The build cache's key holds the
  compiler's version (§4.4), so an update makes the next run cold once.

### 4.2 Where the jobs live

Each Windows job is in `.github/workflows/release-tier.yml`, on `main`,
started by hand. While a stage is red its jobs are choices of the `jobs`
input but not part of `all` (ADR 0083's note on #89): only `main` saves
caches, and a long branch would build cold every round. They join `all` and
the release job's `needs` at stage 4. Each round is a push to `main` and a
run of those jobs alone (Tomas's go-ahead, 2026-11-30).

### 4.3 The jobs

- **`windows-engine`**, a matrix of the two runners: sqlearn's groups alone
  (`SQ_ENGINE_ONLY`), each Windows flavour built and its CTest run. Minutes
  a round. Stage 1.
- **`windows`**, a matrix of the two runners: the module built by `uv sync`
  (DuckDB inside), then the Python tests. Stage 2. The Linux job is its
  model.
- **The wheels**: two rows added to the `wheels` matrix, built on the runner
  as macOS's is (`just build-package`, then `just check-wheel` and `just
  release-assets`), not in cibuildwheel (spec's call: the cache then works
  as on macOS, and Windows needs no container or repair step; the module
  links the C runtime statically, as DuckDB's own Windows build does, so it
  needs no runtime DLL). Stage 3.

### 4.4 The cache

- **ccache with MSVC.** ccache supports MSVC at its top level
  (ccache.dev's support page, read 2026-11-30). Its GitHub release has a
  Windows build for each processor, `windows-x86_64` and `windows-aarch64`
  (ccache.dev's download page lists only the first). If it fails on a runner,
  the fallback is no cache there, written down in the findings.
- **Pinned:** ccache's official zip, a pinned version and its SHA-256, kept
  under the runner's tool directory; choco is not used (spec's call: choco
  gives no pin by hash).
- **Debug information inside each object** (`/Z7`, CMake's
  `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT=Embedded`, policy CMP0141): ccache
  cannot cache `/Zi`, whose shared `.pdb` every object writes into.
- **The compiler check:** `engine/cmake/ccache.cmake` runs ccache with
  `CCACHE_COMPILERCHECK=%compiler% --version`, which `cl.exe` does not take.
  On MSVC it checks by content (`cl.exe` is the real compiler, no shim).
- **The key:** `just compiler-stamp` gains MSVC's version (`cl` with no
  argument prints it to standard error), so `just cache-hash` changes with
  it. The key's form stays `build-<os>-<arch>-<job>-<hash>`; the cleaning
  job knows the new slots (`windows-engine`, `windows`, `wheels`).
- **Stores:** each new slot is listed on `docs/architecture/stores.md` with
  its size once measured (ADR 0082).

### 4.5 The crash handler on Windows

Windows has no POSIX signals (ADR 0069's last line). The Windows handler
keeps ADR 0069's shape: report once, then hand the fault on to what was there
before, and never stop the process going where it would have gone.

- **The mechanism:** `SetUnhandledExceptionFilter`, chaining to the filter it
  replaced. It runs only for an exception nothing handled, so a C++
  exception, or an SEH exception DuckDB or Python catch, is never reported
  as a crash (spec's call; a vectored handler sees every first-chance
  exception and would need to guess). `abort()` does not raise an SEH
  exception under MSVC's runtime: the CRT's `signal(SIGABRT, …)` is chained
  for it, as POSIX chains `SIGABRT`.
- **A stack overflow:** `SetThreadStackGuarantee` on the installing thread
  gives the filter room to run, the Windows form of the spare signal stack.
- **What it calls in the filter:** `CreateFileW`, `WriteFile`,
  `CloseHandle`, `GetCurrentProcessId`, `GetSystemTimeAsFileTime`, and the
  stack walk; nothing allocates.
- **The stack:** cpptrace's safe trace where it supports Windows; otherwise
  `RtlCaptureStackBackTrace` or a walk of the exception's `CONTEXT` with
  `RtlVirtualUnwind`, each address with its module, as on the other systems.
  The plan settles which, by what cpptrace gives.
- **The report directory:** `%LOCALAPPDATA%\sqlearn\CrashReports` (spec's
  call), from `report_directory`, which gains a Windows case.
- **The raw layer's Windows side:** `FdWriter` writes to a native handle
  (`WriteFile`) where POSIX writes to a descriptor; `loaded_images` takes the
  modules from the loader once at install (`EnumProcessModules`,
  `GetModuleInformation`, `GetModuleFileNameW`); `context_pc` reads the
  `CONTEXT`'s `Rip` or `Pc`; `demangle` takes MSVC's type names, which come
  readable already, without their `class ` or `struct ` prefix.
- **cpptrace:** its symbols through dbghelp on Windows (the system's), never
  libdwarf (ADR 0066); libdl does not exist there.
- **The tests** fork a child on POSIX. On Windows a test runs the test program
  again as a child process, with a Catch2 filter and an argument naming the
  case, and reads its exit code and its report (spec's call). The POSIX-only
  cases (signal masks, `SA_NODEFER`, `SA_RESETHAND`) stay POSIX-only, tagged.

### 4.6 The flavours on MSVC

The engine's flags (`warnings.cmake`, `hardening.cmake`) are GCC's and
Clang's. MSVC gets its own lines, as close as MSVC comes, each gap written in
the findings:

- **Warnings:** `/W4 /WX /permissive-` with the warnings that match
  `-Wconversion`, `-Wsign-conversion`, `-Wshadow`, `-Wimplicit-fallthrough`,
  `-Wswitch-enum` and `-Wnon-virtual-dtor` raised to level 4 or made errors;
  `/utf-8`; `/Zc:__cplusplus`.
- **Floating point:** `/fp:precise` and no `/fp:contract`, so no FMA
  contraction (ADR 0071); never `/fp:fast` (ADR 0063).
- **Release:** `/O2`, `/Z7`, `/guard:cf`, `/GS`, `/sdl` where it does not
  break DuckDB's headers, the MSVC STL's hardening where this MSVC has it;
  branch protection's arm64 counterpart where MSVC has one.
- **dev:** `/fsanitize=address` where MSVC supports it on the processor (it
  has no UndefinedBehaviorSanitizer, nor ThreadSanitizer, LeakSanitizer or
  TypeSanitizer), with the STL's debug checks.
- **debug:** `/Od /Z7`, MSVC's debug runtime and its leak report at exit (spec
  §3.2's "the MSVC debug heap's leak report on Windows").
- The sanitizer, fuzzing, coverage and mutation presets stay Clang's: on
  Windows they refuse with a `Fix:` line, as on Apple clang today.

### 4.7 The recipes

The justfile's shell is bash. On the Windows runners `just` runs under Git
for Windows' bash; any recipe a Windows job calls works there, or gains a
Windows branch. `just check-platform` learns `Windows` (and must see the
processor through Windows itself, not an emulated `uname`), `just
compiler-stamp` MSVC, and a `just ci-tools-windows` installs what the runner
lacks (ccache). `just verify-windows` is the Windows job's recipe, as
`verify-linux` is Linux's.

### 4.8 The Python tests on Windows

The tests of what `sq.` does, and of the build that makes it, run on Windows.
Tests of tooling no Windows job runs (the Mac's recipes, the hooks) may be
skipped there with a reason, each skip listed in the findings; none is
skipped to hide a failure of sqlearn (spec's call).

### 4.9 Crash reports from a Windows build

The wheel's module is linked with `/MAP`, and `just crash-report` reads a
Windows report with that map, as it reads the others (stage 3).

### 4.10 Debugging a Windows failure

Tomas, 2026-11-30: "would like debugs also on windows. Things might happen".
Since no one debugs at a Windows desk (ADR 0083), a failure on a runner
leaves what debugging it needs (spec's calls for the how):

- **Crash dumps:** Windows Error Reporting writes a minidump of any program
  that crashes on the runner (its `LocalDumps` key, set by `just
  ci-tools-windows`, into the runner's scratch space).
- **Kept when a job fails:** the dumps, the test programs, the module, and
  their `.pdb` symbols and maps, as an artifact of the run
  (`debug-<job>-<runner>`, 7 days). A dump opens with the matching `.pdb` in
  WinDbg or Visual Studio on any Windows machine.
- **The debug flavour's leak report:** in MSVC's `debug` preset every test
  program arms the debug heap's own check at exit, which lists every block
  still allocated after the static objects are gone, and fails the program
  when it lists one (`engine/tests/msvc/leak_check.cpp`), with a canary that
  must fail on a known leak. Tomas said yes to it on
  2026-11-30.

## 5. Not in scope

- Developing on Windows locally: no Parallels, no Windows recipes for a desk
  (ADR 0083).
- clang-tidy, coverage, fuzzing and mutation testing on Windows: they run on
  macOS, and the code is the same.
- A scheduled run: nothing runs by itself before `1.0.0`.

## 6. The findings

Every problem met on the way, fixed or not, is written into
`docs/questions/windows-what-works-and-what-fails.md` as it happens: what was
seen, in which run, what was done, and what is left for Tomas to decide.
