---
type: adr
tags: [build-loop, hooks, pre-commit, pre-push, record, caches, architecture-decision]
summary: "just loop records the working tree's content that passed on macOS, Linux arm64 and Windows arm64; the pre-commit hook trusts a macOS pass of the staged tree and runs only the secrets scan, and the pre-push hook refuses a push unless each pushed tip passed on all three. The record is for the hooks alone: Bazel's caches stay the only memory of results."
related: [docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md, docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-12-build-loop-part-6-loop-and-hooks.md, docs/plans/archived/2026-12-10-build-loop.md, docs/architecture/testing.md, docs/architecture/setup.md, docs/architecture/stores.md]
---
# 0094: A recorded pass lets the hooks skip

Status: accepted (2026-12-12). Amends
[ADR 0090](0090-the-build-and-the-checks-move-to-bazel.md), whose cut-over
removed every record of a passed tree and left Bazel's caches the only memory
(ruling 5 of part 7a's plan). Decided by Tomas on 2026-12-10 (the spec, "The
day-to-day flow", "Windows arm64 in every loop, after Linux") and on 2026-12-12
("all recommended": each pushed tip, a machine that cannot run fails the loop,
every loop runs all three). The design is
[the build loop's spec](../specs/archived/build-loop.md); the work is
[part 6's plan](../plans/archived/2026-12-12-build-loop-part-6-loop-and-hooks.md).
The builder's calls below are the agent's and the controller's, each Tomas's to
overrule.

## Context

Before part 6 a commit ran `just pre-commit` over the exported index whatever
had been checked before it, and a push ran `pins_test` alone: nothing asked
whether the content had passed in the Linux and Windows machines, and a commit
of content just checked by hand ran its checks again. The spec's day-to-day
flow wants one command that runs every stage on the Mac, then in the Linux
arm64 machine, then in Windows arm64, and hooks that trust what it passed: a
commit of passed content checks nothing again, and a push waits until its
content passed on all three. That needs a record of what passed, which part
7a had removed for the checks' results.

## Decision

- **`just loop`** (`validation/_loop.py`, `just/loop.just`) runs the Mac's
  nine stages in diagram 16's order (format, fast checks, compile, C++ tests,
  clang-tidy, module, SQL and validations, Python tests, the rest of the
  by-change tier), then the Linux machine's six (`just loop --platform
  linux-arm64` inside it), then Windows' three (`just loop --platform
  windows-arm64`, engine and Python, as GitHub's Windows), one machine at a
  time under part 3's lock, stopping at the first failure. Each Bazel stage
  is one Bazel command, taking Bazel's cached results. `just verify local`
  is unchanged beside it.
- **The record returns for the hooks alone.** A loop whose stages passed
  writes `.git/sqlearn-checks/passes/<tree>.json` in git's common directory
  (`validation/_passes.py`), naming the platforms that passed that content.
  No command reads it to skip a test: Bazel's caches stay the only memory of
  results, and part 7a's ruling 5 stands for the checks. The pre-commit and
  pre-push hooks alone read it. Its row is on the
  [stores page](../architecture/stores.md): the 500 newest or 90 days,
  trimmed by the loop, the daily clean and `clean local stale`, which keeps
  it.
- **The key is the working tree's content**: `git write-tree` of a temporary
  copy of the index with every working file added (untracked ones too, the
  ignored ones left out), the same snapshot `_windows_vm` carries. It is
  taken twice: right after the format stage, the one stage that writes, and
  again at the end; when the two differ (an edit or the docs tagger during
  the run) nothing is recorded and the loop fails with `Fix: just loop`. The
  Linux machine reads the working files live, so the key is taken again
  after it before its pass is recorded; Windows is carried the snapshot whose
  tree is the key, checked equal, so its record covers exactly what it ran.
- **A dirty submodule refuses the record.** A tree holds a submodule's HEAD
  alone, so an edit inside one would be recorded as passed without being the
  content named. A submodule with changed or untracked files refuses the loop
  before any stage (exit 2) and fails it at the end (exit 1), with a `Fix:`
  line naming it. This also closes part 4's gap (a VM carrying the
  submodule's HEAD, not its edits) for the loop.
- **The pre-commit hook** asks the record for the staged tree
  (`git write-tree` of the index git hands it, so a partial commit or a merge
  is asked of its own tree). A macOS pass: only the secrets scan runs, over
  the exported index (`just _secrets`), and one line says so. No pass: today's
  `just pre-commit` runs and, when it passes, the commit is allowed with one
  line saying no pass is recorded ("commit freely", the spec). An unreadable
  record never blocks a commit: today's path, with the reason on its line.
- **The trusted path keeps the secrets scan**, because the two keys differ:
  the loop's secrets check scans the checkout's index, while the record keys
  the working tree, untracked files included. A key in an untracked file
  would otherwise be recorded unscanned and committed after `git add -A`.
  Scanning the exported index is exactly what is committed, and costs about
  a second.
- **The pre-push hook** reads git's lines of what is pushed and requires each
  pushed ref's tip (a tag peeled to its commit) to have passed on macOS,
  Linux arm64 and Windows arm64; earlier commits need only the pre-commit
  hook, and GitHub checks every push. A deleted ref needs nothing. A missing
  platform refuses the push, naming the ref, the commit, its tree and the
  platforms, with the `Fix:` line `just loop` with that commit checked out.
  An unreadable record refuses too. There is no override: a machine that
  cannot run fails the loop and the push stays refused. `pins_test` runs
  after, as before. The push to the Windows machine's own clone keeps its
  `--no-verify` (ADR 0092).

## The builder's calls

Each with its reason, and what it costs if it is wrong.

- **A commit without a record runs today's checks and is allowed**, with one
  line saying so; the record is a shortcut, never a gate at commit time. If
  wrong: a commit of unchecked content lands locally, and the push refuses it.
- **Stage 2's changed files** are those that differ between the working tree
  and the tree of the newest macOS-passed commit among HEAD's first-parent
  ancestors; every file when there is none. `ty` stays project-wide. If
  wrong: the fast checks read more files than they need (see the limits).
- **A last Mac stage, "the rest of the tier"** (the plain checks, Bazel's
  check types, the docs build, the tests of no type), so a macOS record
  covers what `just verify local` covers. Never recorded: the commit
  messages, the attribution and the vulnerabilities, which depend on more
  than the files. If wrong: a slower loop, by a few seconds warm.
- **The machines' stages**: Linux runs compile, the C++ tests, clang-tidy
  (its include check left out, as everywhere but the Mac), the module, SQL
  and the validations, and the Python tests; Windows runs compile, the C++
  tests and the Python tests, as GitHub's Windows does. A machine never
  formats and never writes a record: the Mac writes every one.
- **The record's bound** is the 500 newest or 90 days, by when each was last
  written. If wrong: an old tip pushed after three months needs a loop again.
- **The loop's exit codes**: a stage's own code; 2 for a refusal at the
  start; 1 for a changed key, a submodule made dirty during the run or a
  record that could not be written; a machine's code (125 down, 255 SSH)
  when it is the first platform to fail.
- **`just loop` is a plain command** (no place, type or depth); `dry=yes`
  lists every platform's stages and what each would run, and starts nothing.
  Without `--platform`, it is refused on any system but the Mac's, so a loop
  never starts a machine from inside one.
- **The hooks run `_passes.py` as a script** (`.venv`'s Python with `-I`):
  `-I -m validation._passes` cannot import the checkout, and the module needs
  the standard library alone, so no user environment reaches it.

## Known limits

- **An edit made and undone between the two keys** is not seen: the content
  at both keys is what was named, but a stage may have read the edit during
  its window. The keys are two snapshots, not a watch.
- **Stage 2's changed files are measured from a passed committed ancestor**,
  so a record of uncommitted work, the usual kind, never narrows them: until a
  passed tree is committed, the fast checks read every file. A later change
  could also look at the newest recorded tree.
- **The record trusts the tree, not the history**: a force push or a new
  branch whose tip has the content of a passed tree is accepted without a new
  loop.
- **A shared record**: the record lives in git's common directory, so a pass
  in one worktree trusts the same tree's commit or push in another, by
  design.
- **An old tip needs its own loop**: a tag pushed later for an old commit is
  refused until a loop runs on that old content, and so is a tip whose record
  the trim removed (past the 500 newest, or older than 90 days).
- **The key is the tree alone**: what lies outside it, such as Xcode's
  version, an ignored file like `.bazelrc.user`, or the machines' images, can
  change after a pass without making the record stale.
- **The loop records the working tree, the push asks of HEAD's**: a loop over
  uncommitted or formatted files passes content HEAD does not hold, so the
  loop's last line says whether the recorded tree is HEAD's, and how to commit
  it when not; the push's refusal asks for a loop on a clean working tree.

## Consequences

- A commit of content `just loop` passed runs the secrets scan alone, about a
  second; any other commit costs what it did.
- A push costs a loop on all three platforms first: warm with nothing changed
  92 s end to end, after one live line of `engine/src/core/error.cpp` 267 s
  (Windows' Python tests the most of it), under load 6 to 11 (the index plan,
  "Measured", part 6).
- A push cannot be made with a machine down: the loop names it with its own
  `Fix:` line, and the push waits until it runs.
- The record is one more store, listed on the stores page with its owner,
  bound and cleaner (ADR 0082).
