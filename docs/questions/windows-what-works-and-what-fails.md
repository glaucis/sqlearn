# Windows: what works, what fails, and why

Started on 2026-11-30 with
[issue #89](https://github.com/glaucis/sqlearn/issues/89), for Tomas to read
and review. The spec is `docs/specs/windows.md`, the plan
`docs/plans/2026-11-30-windows.md`. Each entry says what was seen, in which
run, what was done about it, and what is left to decide. An entry is added
when the problem is met, not at the end.

## 1. Decisions left for Tomas

None yet.

## 2. Known before the first run

Read from the code and from GitHub's and the tools' own pages on 2026-11-30,
before anything ran on Windows.

- **The runners carry MSVC.** `windows-2025` and `windows-11-arm` have Visual
  Studio Enterprise with the native MSVC tools, CMake and Ninja
  (runner-images' image pages). They do not have ccache.
- **The Visual Studio 2026 labels are deprecated from 2026-12-01**
  (runner-images issue #15373): the images under `windows-2025` and
  `windows-11-arm` carry Visual Studio 2027 since 2026-11-20. A comment on the
  issue reports clang-cl 20 failing with that STL ("expected Clang 22 or
  newer"): one more reason for MSVC, whose STL and compiler come together.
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
  `docs/specs/native-engine-phase-1.md`) is not wired in yet: it needs a
  `_CrtSetDbgFlag` call in each test program's start. Deferred within stage
  1, after the build is green.

## 4. Stage 2: DuckDB, the module and the Python tests

Nothing yet.

## 5. Stage 3: the wheels

Nothing yet.

## 6. Stage 4: Windows in the whole tier

Nothing yet.

## 7. The runs

| Run | Commit | Jobs | Result | Minutes | Note |
| --- | --- | --- | --- | --- | --- |
