---
type: adr
tags: [dependencies, dependabot, renovate, pinning, vulnerability-check, bazel, supply-chain]
summary: "Decides that no bot (Dependabot, Renovate) opens update pull requests; all pins (tools, actions, uv.lock, submodules, downloads) move by hand, while the weekly vulnerability audit stays as an alarm."
related: [docs/questions/archived/sqlearn-complete-setup.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/architecture/setup.md, docs/specs/archived/bazel.md, engine/cmake/pins.cmake, tools/pixi.lock, tools/checksums.txt, tools/links.txt, tools/expected.toml, tools/images.txt, uv.lock, tests/checks/test_tools_fetch.py]
mdindex: [type=0fc814, tags=a709d6, summary=e98371, related=72d960, qmd=33238d]
qmd: {metadata: {type: adr, tags: [dependencies, dependabot, renovate, pinning, vulnerability-check, bazel, supply-chain], archived: false}}
---
# 0086: No bot opens update pull requests

Status: accepted (2026-12-02). Decided by Tomas on 2026-12-02: decision 7 of
[the complete-setup brief](../questions/archived/sqlearn-complete-setup.md)
(A4), the last of issue #92. Amended by
[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md) (2026-12-03): the
vulnerability check runs before work is called done, not at every commit
(below). Amended at part 7 of the move to Bazel (2026-12-07): the submodules'
lines are still `engine/cmake/pins.cmake`'s, held by
`//engine/bazel/tests:pins_test`; Mull and MathJax are pinned by their
repository rules (`engine/bazel/toolchain/mull.bzl`, `mathjax.bzl`), not by the
justfile, whose fetches of them are gone.

## Context

What the repository pins: the developer tools (`tools/pixi.lock`,
`tools/checksums.txt`, `tools/links.txt`, ADR 0084), Xcode's build
(`tools/expected.toml`), the manylinux images by digest (`tools/images.txt`),
the Python environment (`uv.lock`), each action by its
commit, DuckDB and the other submodules with their lines in
`engine/cmake/pins.cmake`, and the downloads the justfile pins (Mull, MathJax).

What a bot could take, read on 2026-12-02:

- **Dependabot**, GitHub's own, updates `uv.lock`, the actions' commit pins and
  submodules. It knows conda, but updates no lock file, so not `pixi.lock`.
- **Renovate** has a pixi manager that refreshes `pixi.lock` by running pixi,
  which its own documents flag as able to run outside code. It needs Mend's
  GitHub App, with write access to the repository.
- **Neither finishes a tool's move**: `checksums.txt`, `links.txt`, the versions
  `tests/checks/test_tools_fetch.py` names, and Mull for another LLVM are by
  hand, so a bot's pull request would fail until someone did them. A
  submodule's move fails the same way without its line in `pins.cmake`.

So a bot could finish the actions' pins and `uv.lock` alone.

## Decision

- **No bot opens update pull requests**: no Dependabot version updates, no
  Renovate, no `.github/dependabot.yml`.
- **Every pin moves by hand**, when a piece of work calls for it, in its own
  commit, through the same checks as any change: the tools by the steps in
  [the setup page](../architecture/setup.md) ("Moving a tool's version").
- **The alarm stays**: `check vulnerabilities` (`uv audit`) runs in `just
  check local all`, so before every commit, and weekly on GitHub.

## Consequences

- Nothing moves while no one is looking, and no stream of pull requests asks
  for review before 1.0.0.
- The pins grow old unless someone moves them: the actions' pins and the
  Python environment are not watched by a bot, and a fix in a new release is
  taken only when someone looks.
- The vulnerability check reads the Python dependencies alone: an action, a
  tool or a submodule with a known fault is not flagged by it.
- Turning a bot on later is a config file and a new ADR; Dependabot for the
  actions and `uv.lock` was the one offered (2026-12-02).

## Amended, 2026-12-03

Under [ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md)'s two tiers,
`just check local all` runs before work is called done, not at every commit: the
vulnerability check runs then, and weekly on GitHub, no longer before every
commit. [The spec](../specs/archived/bazel.md) keeps it a recipe outside Bazel,
since it needs the network (§6.8). No bot opens update pull requests, and every
pin moves by hand, as above. `MODULE.bazel`'s versions and `MODULE.bazel.lock`
are pins like the others and move by hand, in their own commits.
