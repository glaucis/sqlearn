---
type: question
tags: [tooling, pixi, toolchain, llvm, clang, reproducibility, linux, macos]
summary: "Research and trial report on how to pin and lock the developer toolchain (CMake, LLVM, Mull, etc.), comparing pixi, mise, Nix and others, with macOS and Linux trials that led to pixi and Clang-only on Linux."
related: [docs/questions/archived/sqlearn-complete-setup.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/adr/0085-clang-is-linuxs-only-compiler.md, docs/plans/archived/2026-12-01-locked-tools.md]
mdindex: [type=1f5087, tags=0838aa, summary=72c478, related=6777f3, qmd=fc7a0b]
qmd: {metadata: {type: question, tags: [tooling, pixi, toolchain, llvm, clang, reproducibility, linux, macos], archived: true}}
---
# How the developer tools are pinned

Decision 6 of [the complete-setup brief](sqlearn-complete-setup.md)
(A4), #92. Ruled by Tomas on 2026-12-01: pixi,
[ADR 0084](../../adr/0084-the-tools-are-locked-by-pixi.md). Tomas asked for
"best way not cutting corners" and for the official sources to be read. Five
researchers read them on 2026-12-01; nothing was installed. **Checked** marks
what was looked at again; the rest is theirs.

The tools: CMake, Ninja, ccache, just, uv, gitleaks, actionlint, zizmor,
commitlint, include-what-you-use (IWYU), LLVM with its runtimes, Mull.

## What was found

- **Mull ties mutation testing to Homebrew** (checked, `otool -L`): its plugin
  names `/opt/homebrew/opt/llvm/lib/libLLVM.23.1.dylib` and `libclang-cpp`. Ways
  out, untried: rewrite the paths and sign again, build Mull, or keep
  Homebrew's LLVM for `mutate` alone. It has no LLVM 23 plugin for Linux.
- **LLVM's own release** has a macOS build for 23.1.1 to 23.1.5, none for 23.1.0
  and 23.1.6 (checked). No shared libLLVM, so no Mull; IWYU would be compiled.
  Which sanitizers it holds is unknown.
- **conda-forge** (pixi): every tool but gitleaks and Mull on macOS and Linux;
  every sanitizer is in its LLVM there, by the package lists; IWYU takes the
  same LLVM. No libc++ on Linux arm64 (checked, open issue). On macOS 27 its
  linker's `-pthread` report is open (checked; reported with LLVM 21). Its
  clang's settings and linker could leak into Apple clang's builds; the variant
  without them is `clang-no-conda-cfg`. Windows arm64 lacks ccache, actionlint
  and IWYU. Policy forbids deleting a package.
- **pixi**: one lock, each package's checksum, for every system. It rewrites a
  stale lock without `--locked`, does not check installed files at each use,
  and does not verify who built a package. Renovate reads it, perhaps without
  refreshing the lock on the hosted service; Dependabot does not.
- **mise**: locks single programs well; its conda source gives each tool its own
  copy of LLVM and has no Windows arm64.
- **Nix**: no native Windows; on macOS its tests exclude the sanitizers; LLVM
  23.1.5; its installer changes the system.
  **Guix, Spack, Devbox, Flox, proto, asdf, Homebrew bundles, vcpkg and Conan**
  lack a place, tools or a lock.
- **An own list** (URL and SHA-256, as `linux_ccache.sh` and Mull's fetch do):
  no new tool, full paths; LLVM and IWYU are its gap, and updates need a script.
- **apt.llvm.org** seems to keep the newest build alone, so it cannot be locked.
- **An LLVM of our own** fits every place and Mull; upstream's macOS package
  took 3 h 21 min to build, and the upkeep is ours.

## Whatever is chosen

Tools are called by full path; each run compares the tools it used with the lock
and stops on a mismatch, their identities among what reruns a check (no manager
read proves this by itself); and what no lock holds (Xcode, MSVC, the runner's
image) is written down and compared.

## What a trial must show, on macOS first

1. conda's clang without its settings, with Apple's linker: every sanitizer,
   libFuzzer, coverage, clang-tidy and IWYU, and `find_package(Threads)`.
2. Apple clang's build the same inside and outside the environment.
3. Mull's plugin with rewritten paths under that clang.
4. On Linux arm64, where libc++ comes from.

## The trial on macOS, 2026-12-01

pixi 0.85.0 and conda-forge's LLVM 23.1.6 (`clang-no-conda-cfg`), never
activated, in a throwaway copy of the repository; macOS 27.2, 8 cores.
Homebrew's LLVM 23.1.6 ran the same first.

| What | Result |
| --- | --- |
| `llvm-dev`, `lsan`, `tysan`, `fuzzing`, `coverage`, `tsan` (with LLVM) | all pass, the same tests as Homebrew's, canaries included; with conda's linker and with Apple's |
| ASan, UBSan, TSan, LSan, TySan, RTSan, libFuzzer on planted faults | each reports its fault, and a clean program passes (libFuzzer: the fault alone) |
| clang-tidy, IWYU | no finding, and each finds a planted fault, as Homebrew's do |
| the C++ coverage gate | 568 of 594 lines, the same as Homebrew's |
| fuzzing, 60 seconds | 26 million runs, no failure (Homebrew's too) |
| Mull, its plugin's two paths rewritten and signed again | 216 mutants, 206 killed, 10 kept survivors, the same as Homebrew's |
| DuckDB and the SQL tests, conda's clang and linker | built and pass; `Found Threads: TRUE` |
| the module by Apple clang: without pixi, with its CMake and Ninja alone, inside its environment | one SHA-256 in all three builds |
| a wrong checksum in the lock; a manifest that left the lock | refused |
| install without a network, from the cache | works |
| an installed tool replaced by another | **not noticed** by `pixi run` nor `pixi install --locked`; `pixi reinstall` repairs it. `conda-meta/` holds each file's SHA-256 |

What it needs in the repository: libc++ is in `lib/`, not `lib/c++/`
(`toolchain-llvm.cmake`; `_mutate.py` names that folder too, and passed without
the change); Mull's fetch rewrites two paths. Inside the environment `ld`, `ar`
and `ranlib` are conda's: never activate it, take tools by path. The first build
without pixi differed in size by 32 bytes from the other three; the copy was
taken from another place, and its text was the same.

Not tried: Linux, Windows, the Python coverage, the whole `just verify`, a
runner, gitleaks by checksum, an update by a bot. pixi's own archive has no
GitHub attestation; its SHA-256 matched GitHub's. The environment is 0.95 GB.

## The trial on Linux, 2026-12-01

Task 1 of [the plan](../../plans/archived/2026-12-01-locked-tools.md), on the
branch `pixi-probe`, which never merges: runs 46602924632, 46603989983 and
46604735316. A variant passes when `llvm-dev`, `lsan` and `tsan` (with LLVM)
build and pass, and ASan, UBSan, TSan, LSan, TySan and RTSan each report a
planted fault and pass a clean program. The checks of the push passed too.

| LLVM | libc++ | x64 | arm64 |
| --- | --- | --- | --- |
| apt.llvm.org's, as today | its own | passes | passes |
| pixi's | conda-forge's | passes | **fails: there is none** |
| pixi's, conda's settings off, the system's glibc and linker | apt.llvm.org's | passes | passes |
| the same | LLVM's own 23.1.6 archive, by SHA-256 | passes | passes |
| LLVM's own archive, whole | its own | passes | passes |
| LLVM's own archive, the parts thought needed | its own | the presets do not configure | the same |

- The archive is 1.1 GB to download (20 seconds with the libc++ unpacked from
  it) and 12 GB unpacked whole, a minute; libc++'s part is 22 MB unpacked.
- On Linux conda's clang reads a settings file (glibc 2.28, its own linker) even
  with `clang-no-conda-cfg`. Off: `--no-default-config --sysroot=/`, and
  `--ld-path=/usr/bin/ld` and `-stdlib=libc++` at the link alone, since an
  unused flag is an error here.
- pixi's libFuzzer archive is libstdc++'s, so a fuzzer links on libstdc++ there
  and works so; with libc++ it does not link. Fuzzing exists on macOS alone
  today.
- `commitlint` by a link fails: its script reads `CONDA_PREFIX` and looks for
  `node`. Called as `bin/node lib/node_modules/@commitlint/cli/cli.js` it works,
  so `tools/bin/commitlint` is a script and not a link. iwyu_tool.py runs on the
  `python3` it finds. The others work by a link.
- The slim version (0.9 GB) failed at configure for one left-out folder,
  `share/libc++` (its module sources), and was not tried again. The environment
  is 1.7 to 1.8 GB on Linux.
- Not tried on Linux: clang-tidy on our sources, the Python tests, the whole
  `verify`.

## Linux with GCC alone, 2026-12-01

Tomas asked why Linux is not GCC's. It builds the wheel, the engine's tests,
`dev` and `tsan` already; LLVM compiles `lsan` there and nothing else. Tried on
`pixi-probe` (runs 46608995258 and 46613347642) with no LLVM on the machine, GCC
14.2.0, and the line of `hardening.cmake` that refuses `lsan` to GCC changed:

| | x64 | arm64 |
| --- | --- | --- |
| `dev`, `tsan`, `lsan` build and pass, their canaries caught | yes | yes |
| ASan, UBSan, TSan, LSan on planted faults, and a clean program | yes | yes |
| `preset=release test local engine` | passes | passes |
| `test local python`, no clang at all | 145 of 1,321 fail | the same count |
| `test local python`, pixi's clang as a text tool | 2 fail | 3 fail |

- The 145: 2 are the probe's own workflow file, which those tests refuse. The
  other 143 are gone, or 142 on arm64, with pixi's clang there to lex and to
  format: `_groups.stripped` reads the C++ without its comments through clang.
  It links nothing, so it needs no libc++.
- arm64's third: a test that configures the `lsan` preset, which names LLVM's
  toolchain file, where conda has no libc++. It goes when the preset drops it on
  Linux.
- A cold module build on the runner took 14 to 22 minutes: no cache was used.
- GCC 14, on Ubuntu and in manylinux_2_28, lacks `<flat_map>` and `<mdspan>`; it
  has `<expected>`, `<print>`, `<generator>` and deducing `this`.
- gcc-toolset-16's `gcc-c++` is offered in manylinux_2_28 on arm64; x64's list
  was cut before it. gcc-toolset-14's sanitizer libraries are offered there too.
- GCC itself is apt's, not locked; the wheels' GCC comes with the image.

## Linux with Clang alone, 2026-12-01

Tomas asked why two compilers, and for that line fixed and Clang for everything.
Never tried before: pixi's Clang 23.1.6 on GCC's standard library (libstdc++
16.2, conda's, with its glibc 2.28), `-stdlib=libc++` gone, `-pthread` at the
link (runs 46633872316 and 46639022191). On x64 and arm64 alike:

| What | Result |
| --- | --- |
| `llvm-dev`, `dev`, `release`, `tsan`, `lsan`, `fuzzing`, `coverage` | build and pass, each canary caught |
| `tysan`, which Linux does not run today | 2 tests fail on x64, 1 on arm64; not looked into |
| DuckDB and the module; `test local engine sanitize` | build and pass |
| `test local python` | 5 of 1,321 fail, below |
| the wheel, libstdc++ linked into it | needs glibc 2.26 at most and no libstdc++; a query, an exception and `import sqlearn` work in manylinux_2_28 and 2_34 |
| `<flat_map>`, `<mdspan>` | there (GCC 14 has neither) |

The five (`CXX` was found innocent in Task 5: the trial's script exported
`CMAKE_TOOLCHAIN_FILE`, which took the place of the compiler that the test
updates): two refuse the probe's own workflow file; one lists the canaries a GCC
`dev` has (Clang's has one more); one follows a compiler updated in place, and
`CXX` was set; one refuses libstdc++ and other files under `tools/.pixi` in the
link, as no licence row names them. With Ubuntu's own libstdc++ and glibc the
same passes, but the wheel needs glibc 2.38: it does not load in those images.

**The licence.** libstdc++ is GPL with the GCC Runtime Library Exception, and
ADR 0066 allows permissive licences alone. The wheel built today (run
46531698627, x64) already holds a part of it: its linker map names
`libstdc++_nonshared.a` of manylinux's GCC, which `validation/_licences.py` lets
pass as the compiler's runtime. Ruled by Tomas on 2026-12-01: allowed by name
(ADR 0066), and Clang is Linux's only compiler
([ADR 0085](../../adr/0085-clang-is-linuxs-only-compiler.md)).

Not measured: the speed of a wheel built by Clang against GCC's. Ruled by Tomas
on 2026-12-01: it is not. Not run: DuckDB's own test suite, the wheel inside
cibuildwheel.
