---
type: adr
tags: [ci, github-actions, linux, windows, macos, platforms, build]
summary: "Decision that the Mac builds and tests only macOS, while Linux and Windows on x86_64 and arm64 are developed and proven solely on GitHub's free runners via hand-started workflows, dropping Docker and Parallels from the plan."
related: [docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md, docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md, docs/adr/0095-github-runs-bazel-on-each-push.md, docs/adr/0062-apple-silicon-first.md, docs/architecture/stores.md]
mdindex: [type=0fc814, tags=b03b16, summary=673222, related=229af6, qmd=65c5df]
qmd: {metadata: {type: adr, tags: [ci, github-actions, linux, windows, macos, platforms, build], archived: false}}
---
# 0083: Linux and Windows on GitHub alone

Status: accepted (2026-11-29). Decided by Tomas on 2026-11-29 ("on mac we
test all just for mac build... all the rest can be done on actions"). Amended
by [ADR 0091](0091-linux-arm64-is-built-on-the-mac-too.md) (2026-12-11): Linux
arm64 is also built and tested on the Mac, in a machine of Apple's
`container`; GitHub's runner stays the place that proves it. Amended by
[ADR 0092](0092-windows-arm64-is-built-on-the-mac-too.md) (2026-12-11): Windows
arm64 is also built and tested on the Mac, in the Parallels VM "Windows 11"
driven over SSH; GitHub's runner stays the place that proves it. Superseded
in its "workflows started by hand" alone by
[ADR 0095](0095-github-runs-bazel-on-each-push.md) (2026-12-12): `bazel.yml`
runs on every branch push, on the five places at once, and the full tier each
week.

## Context

[ADR 0062](0062-apple-silicon-first.md) names the platforms: macOS arm64,
and Linux and Windows on x86_64 and arm64. Tomas's Mac runs macOS arm64. The
plan until now had Linux arm64 in a Docker container on that Mac and Windows
arm64 in Parallels, with x64 proven on GitHub only, since the Mac cannot run
x64 at speed.

The repository is public, so GitHub's standard runners cost nothing and have
no cap on minutes, Linux and Windows on both processors among them (GitHub's
runner and billing pages, read 2026-11-29). Linux was brought up on those
runners alone in Phase 1's step 3.

## Decision

- **Tomas's Mac builds and tests macOS only.**
- **Linux and Windows, x86_64 and arm64, are developed and proven on
  GitHub's runners**, by workflows started by hand, one job where one is
  enough.
- **Docker and Parallels leave the plan.** They stay a fallback for a bug
  that needs a debugger.

## Consequences

- A round of Linux or Windows work is a push and a wait, minutes and not
  seconds, and there is no debugger on Windows.
- A fast job matters more than it did: one that builds and tests sqlearn's
  own C++ groups without DuckDB on each runner
  ([issue #89](https://github.com/glaucis/sqlearn/issues/89)'s first task,
  the agent's proposal).
- Each platform adds build caches to the repository's storage, which
  [the stores page](../architecture/stores.md) bounds and cleans.
- Tomas has nothing to install on the Mac for Windows.
