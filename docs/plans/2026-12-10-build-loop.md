---
type: plan
tags: [build-loop, caches, bazel, vms, duckdb, github-actions, index-plan]
summary: "Index plan of the build loop and its caches: seven parts in order, each with its plan, its pass mark and its state, the measurements taken along the way, and what waits on Tomas."
related: [docs/specs/build-loop.md, docs/workflows/16-proposed-day-to-day.drawio, docs/architecture/stores.md, HANDOFF.md]
---

# The build loop and its caches: the index plan

> **For agentic workers:** this is an index. Each part has a plan of its own,
> carried out with superpowers:subagent-driven-development. A part's plan is
> written by the main session when the part before it is done, from what that
> part found. Tick a part here in the commit that finishes it.

**Goal:** a change costs what the change touches, not the project's size: one
cache folder for every checkout, DuckDB cached by Bazel, every check run once
per content, the loop on macOS, Linux arm64 and Windows arm64 before any push,
and GitHub by change on each push.

**Spec:** [the build loop and its caches](../specs/build-loop.md), approved by
Tomas on 2026-12-10. Diagram of the decided flow:
[16-proposed-day-to-day.drawio](../workflows/16-proposed-day-to-day.drawio).

## Global constraints

Every part's tasks hold these, from the spec and `CLAUDE.md`:

- Every task runs through `just`; Python through `uv` alone; British English in
  prose, American spelling in identifiers.
- Every cache and build folder has an owner, a bound and a cleaner on
  `docs/architecture/stores.md`, in the commit that creates or moves it (ADR
  0082).
- Nothing needs the network but the pinned fetches; every download (Apple's
  `container`, an Ubuntu image, a Windows tool) on Tomas's word first.
- Timings: one standing go-ahead for this plan's build and test commands,
  cold and warm, each place, the machine's load recorded (spec, "Three rules
  for the plan"). No other benchmark.
- "Kept only if faster" applies to tuning choices; a decided item stays unless
  slower both cold and warm, and is then brought to Tomas.
- Windows is held to exactly what GitHub's Windows runs today, its known gaps
  kept (#89 is their place).
- Pushes and GitHub runs only on Tomas's word, asked once with what they start.
- DuckDB keeps its own flags on each place; sqlearn's own code keeps none of
  `-march` (ADR 0062).
- The Mac has 16 GB and 8 cores: one VM at a time, 8 GB and 6 cores each.

## How the parts are run

- One part at a time, on a branch of this checkout named
  `build-loop-part-<n>`; the main session merges it into `main` when its pass
  mark is met and a fresh reviewer has passed it.
- Each task: the failing test first, the code, the tests of what it touches, a
  fresh reviewer, the commit, with `CLAUDE.md`'s checks.
- **A missed pass mark stops the part**: what was found goes under "Waiting on
  Tomas" below and in `HANDOFF.md`, and he is asked.
- Every number measured goes under "Measured", with its date and the load.

## The order, and why it differs from the spec's list

The cache folder first: every later part writes into it. The never-cached
tests second: the largest saving of all (about 40 s to 5 s a run) needs no VM.
The two VMs before DuckDB: DuckDB under Bazel must be proved on all three
local systems, which needs them. The loop and its hooks after the VMs it
drives. GitHub last: it waits on the budget's raise.

## The parts

| | Part | Plan | Pass mark | State |
| --- | --- | --- | --- | --- |
| [ ] | 1 The cache folder: `sqlearn_cache` beside the main checkout, `SQ_CACHE`, Bazel, uv and pixi in it, the cleaner | [part 1](2026-12-10-build-loop-part-1-the-cache-folder.md) | every checkout and worktree uses one `sqlearn_cache`; a new worktree's `just test local engine` compiles nothing; `just verify local` warm no slower than before the move; nothing of sqlearn's left in `~/.cache/sqlearn` on the Mac; every folder of it on the stores page with its bound and cleaner | built on `build-loop-part-1`; the old `~/.cache/sqlearn` waits on Tomas's word to be removed (`~/.cache/uv` and `~/Library/Caches/rattler` are every project's, and stay) |
| [ ] | 2 The never-cached tests made cacheable, `pins_test` to push time, `sandbox_test` on Linux alone; the slow tooling tests sharded | written when part 1 is done | `just verify local` with nothing changed under 10 s, measured; each `external` test reruns when a file it reads changes and not otherwise (a planted edit each); the sharded files' wall time measured against today's | not started |
| [ ] | 3 Linux arm64 on the Mac: Apple's `container` tried and timed, Lima if it stumbles; Ubuntu 24.04 pinned; `just` drives it | written when part 2 is done | `just test linux-vm engine python sql` passes in the VM on the tree; an incremental rebuild in it timed; the machine stopped returns its memory | not started |
| [ ] | 4 Windows arm64 in Parallels: a Dev Drive, headless, SSH, the trimming scripted | written when part 3 is done | GitHub's Windows selection passes in the VM, its known gaps as today; resumed, run and suspended by `just` | not started |
| [ ] | 5 DuckDB built by Bazel: unity per folder, its own flags, ccache gone, the version-bump check | written when part 4 is done | the module passes the SQL tests, the Python tests and the validations on macOS, Linux arm64 and Windows arm64; an edit to a former input of DuckDB's step rebuilds nothing of DuckDB; cold and warm timed against the CMake step; the check fails on a planted difference; no ccache store left | not started |
| [ ] | 6 `just loop`, the record of passes, the pre-commit hook trusting it, the new pre-push hook | written when part 5 is done | the loop runs the stages of diagram 16 in order and stops at the first failure; a commit of passed content checks nothing again; a push is refused until macOS, Linux arm64 and Windows arm64 passed its content | not started |
| [ ] | 7 GitHub: `bazel.yml` on each push, five places by change; the full tier, the wheel and manylinux before a release and weekly; the cleaner's new rules; the prune gone | written when part 6 is done; waits on the budget's raise | a push runs the five places by change in parallel; warm, each place's time measured against 2026-12-08's; `main`'s entries kept past 7 days; a full-tier run after a by-change one stays warm | not started |

## Measured

- **The locked tools outside the checkout (part 1, task 4, 2026-12-10): not
  possible, so they stay.** pixi 0.85.0's `detached-environments` (docs:
  prefix-dev/pixi, `reference/pixi_configuration.md`) is a `config.toml`
  setting, boolean or a path; no variable or flag sets it (the binary's
  variables are `PIXI_CACHE_*_DIR`, `PIXI_NO_CONFIG`, `PIXI_HOME`, and the
  `--config-file` flag names a global config file, which would hold the
  setting). The environment goes to `<path>/NAME-HASH_OF_ORIGINAL_PATH/`, so
  each checkout and worktree still gets its own copy. Condition (a) fails:
  `fetch.sh` sets `PIXI_NO_CONFIG` and refuses a `config.toml`, and the
  setting needs a config file. Condition (b) fails: `llvm_root` and
  `@sq_locked_llvm` would see the compiler at another absolute path, so every
  C++ action, DuckDB's step included, would miss the cache and rebuild cold.
  Sharing is not gained either, the folder being per path. Nothing was
  installed or downloaded. Pixi's package cache is already shared
  (`<root>/pixi`), so a worktree's fetch links, not downloads.

- **The cache root's move (part 1, task 7, 2026-12-10, this Mac).**
  - Before, on `main`'s tree (`65c1bea`), 09:15: `just verify local` with
    nothing changed 29.5, 31.9 and 39.2 s, median 31.9 s, load 6.5 to 8.8 (the
    Claude app). The first run had failed on `pins_test`: two Finder
    `.DS_Store` files in `engine/third_party/openblas`, removed.
  - The root was filled by APFS clones (`cp -c -R`) of the old stores, so
    nothing compiled again: `bazel-disk` 24 s, `bazel-repo` 17 s, both ccaches;
    then uv's (4.7 GB) and pixi's (2.0 GB) caches, so nothing downloaded.
  - After, on `9b798f1`: 72.6, 43.6 and 41.2 s, median 43.6 s, at load 21 to 32
    (Spotlight indexing the new, visible root, and agents) against before's
    6.5 to 8.8: not comparable. Retaken at load 11 to 13, on the commit with
    the checks fixed: 32.3 s median, against 31.9 s: no slower. `just test
    local engine`: 2 ran, 470 cached, nothing recompiled.
  - A new worktree (`.claude/worktrees/loop-check`, load 4.4): `bash
    tools/fetch.sh` 2 s, the tools from pixi's cache, nothing downloaded;
    `just test local engine` 37 s, rc 0, 1,370 disk-cache hits, no compile (11
    ran sandboxed, the 7 `external` tests among them), its own output base in
    the shared root.
  - DuckDB's step reran once after the ccache's path moved, about 6.5 minutes,
    its ccache missing all 470 compiles (the new output base's absolute paths
    in the keys).
  - Spotlight: load 17 to 31 while it indexed about 32 GB of the root, which
    `~/.cache` had hidden from it.

The baseline, from the spec: `just verify local` with nothing
changed 41.6 s (2026-12-09, warm server); GitHub's Linux x64 by change 24
minutes after a merge, 10 warm (2026-12-08).

## Waiting on Tomas

- Removing the old store of part 1 (step 4 of its task 7): `~/.cache/sqlearn`
  alone, no longer read, 22 GB by `du` (less freed: the root's copies are APFS
  clones sharing its blocks), its old Bazel server shut down first; it cannot
  be undone. `~/.cache/uv` and `~/Library/Caches/rattler` are every project's
  and stay. Part 1's row is ticked after it.
- The Spotlight setting: the cache root added to its Privacy list (System
  Settings), his to set.
- The organisation's Actions budget raised to about $5 a month (part 7 waits
  on it; read $0 on 2026-12-10).
