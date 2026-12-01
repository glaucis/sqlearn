---
type: question
tags: [tools, pinning, llvm, pixi, supply-chain]
summary: "How the developer tools are pinned (decision 6 of the complete-setup brief): what five researchers found on 2026-12-01 about pixi, mise, Nix, an own list and LLVM, and what a trial must show."
related: [docs/questions/sqlearn-complete-setup.md, docs/architecture/setup.md, HANDOFF.md]
---
# How the developer tools are pinned

Decision 6 of [the complete-setup brief](sqlearn-complete-setup.md) (A4), #92.
Open. Tomas asked for "best way not cutting corners" and for the official
sources to be read. Five researchers read them on 2026-12-01; nothing was
installed. **Checked** marks what was looked at again; the rest is theirs.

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
