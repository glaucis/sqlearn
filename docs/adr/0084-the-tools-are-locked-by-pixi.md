---
type: adr
tags: [pixi, tooling, lockfile, reproducibility, bazel, conda-forge, checksums, toolchain]
summary: "ADR deciding that build and analysis tools (CMake, Ninja, ccache, LLVM, linters) are locked by pixi from conda-forge with checksum verification, while uv, just and Bazel's release binary are pinned separately."
related: [docs/questions/archived/sqlearn-complete-setup.md, docs/questions/archived/tool-pinning.md, docs/adr/0085-clang-is-linuxs-only-compiler.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/specs/archived/bazel.md, tools/checksums.txt]
mdindex: [type=0fc814, tags=81fd0d, summary=ffe942, related=d7e91f, qmd=285c36]
qmd: {metadata: {type: adr, tags: [pixi, tooling, lockfile, reproducibility, bazel, conda-forge, checksums, toolchain], archived: false}}
---
# 0084: The tools are locked by pixi

Status: accepted (2026-12-01). Decided by Tomas on 2026-12-01 (#92, decision 6
of [the complete-setup brief](../questions/archived/sqlearn-complete-setup.md)),
after the research and the trial in
[how the tools are pinned](../questions/archived/tool-pinning.md). Amended on
2026-12-03 for Bazel (below). Amended at part 7 of the move to Bazel
(2026-12-07): CMake no longer builds sqlearn's own C++; the locked CMake, Ninja
and ccache stay, for DuckDB's step (`engine/bazel/duckdb/`, the small CMake
project Bazel starts) and OpenBLAS's build on Linux alone.

## Context

CMake, Ninja, ccache, LLVM and the linters came unpinned from Homebrew, and
mostly unpinned on Linux. A runner's own older CMake once came ahead of ours
(`ab16701`). On macOS, pixi's LLVM gave the results Homebrew's gives in every
check tried, and Apple clang's module was the same to the byte.

## Decision

- **pixi holds the tools**, from conda-forge, in one committed lockfile with
  each package's checksum. Installs use `--locked`. What conda-forge lacks
  (gitleaks, Mull) and pixi itself are fetched by SHA-256.
- **uv keeps Python and its packages** (0001), and `just` the commands (0008).
  Neither pixi's tasks nor its Python is used. uv and just start everything, so
  they stay outside pixi, at versions named in the repository.
- **The environment is never activated.** It holds conda's `ld`, `ar` and
  `ranlib`. Tools are taken by path, from a folder holding the chosen ones
  alone.
- **The shipped compilers**: Apple clang and MSVC stay. On Linux the locked
  Clang compiles everything, the wheel included
  ([ADR 0085](0085-clang-is-linuxs-only-compiler.md), which amends this point).
  On macOS LLVM is for analysis, sanitizers, fuzzing, coverage and mutation.
- **Our own check proves the tools on every run**, since pixi does not notice a
  replaced file: each installed tool against the SHA-256 its package records,
  each package against the lock. A mismatch stops the run with a `Fix:` line,
  and the tools' identities join what reruns a check.
- **What no lock holds** (Xcode, MSVC, the runners' images) is written down and
  compared, or recorded with the run.

## Consequences

- A tool changes in a commit or not at all. An update that GitHub makes to
  Xcode stops the runs until a commit accepts it.
- One new tool, and about 1 GB for each checkout's environment, 1.8 GB on Linux
  (a store, 0082).
- Linux was tried before anything was built: its LLVM needs no libc++ (ADR
  0085).
- Windows joins when its port resumes (#89): conda-forge lacks tools there.
  Until then `bash tools/fetch.sh` fetches Bazel's pinned release binary
  alone on Windows (`bazel-9.3.3-windows-x86_64.exe` or `-arm64.exe`, by the
  registry's processor, pinned in `tools/checksums.txt`; part 8 of the move
  to Bazel, #106): no pixi, gitleaks or buildifier, since no check runs
  there. MSVC, CMake and Ninja stay the image's Visual Studio's, and ccache
  `just runner tools`' pinned zip, as today.
- The lock proves the bytes are those first locked, not who built them: pixi
  checks no signature.
- How an update is proposed is decision 7 of the brief, open.

## Amended, 2026-12-03

Bazel joins the tools (9.3.3) as its own release binary, pinned by checksum in
`tools/checksums.txt` and fetched into `tools/.pixi-bin/`, as pixi and gitleaks
are, on every platform. conda-forge's package is a wrapper that needs a JDK and
reports another version (9.3.2); the release binary embeds its own JDK. The rule
sets Bazel itself fetches are pinned by `MODULE.bazel` and `MODULE.bazel.lock`,
which holds each one's checksum, and the Python it runs by rules_python's pinned
interpreters; they are not in the pixi lock. The agent's call, in
[the spec](../specs/archived/bazel.md) (§6.1), under
[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md).
