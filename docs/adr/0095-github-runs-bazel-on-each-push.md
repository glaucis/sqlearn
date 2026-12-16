---
type: adr
tags: [github-actions, bazel, ci, caching, cache-cleaning, windows, linux, budget]
summary: "Decision to run Bazel on five platforms on every branch push via GitHub Actions, plus a weekly full-tier run, with a size-bounded disk-cache trim, a single cleaning per caller, and revised cache and budget limits."
related: [docs/adr/0083-linux-and-windows-on-github-alone.md, docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-12-build-loop-part-7-github.md, docs/plans/2026-12-04-bazel-audit-by-change.md, ".github/workflows/push.yml", ".github/workflows/weekly.yml", validation/_github_caches.py, validation/_bazel_runs.py, validation/_places.py]
mdindex: [type=0fc814, tags=7bf3b5, summary=6bf3bc, related=3e633b, qmd=988116]
qmd: {metadata: {type: adr, tags: [github-actions, bazel, ci, caching, cache-cleaning, windows, linux, budget], archived: false}}
---

# 0095: GitHub runs Bazel on each push

Status: accepted (2026-12-12); its bounds doubled on 2026-12-16 (Tomas: "i
increased total cache size to 100GB, so double all limits"): the trim to 12 GB a
place, the cleaning to 90 GB, the repository's setting to 100 GB and the budget
to 15 dollars a month, after GitHub's gradual rollout of a new Windows arm64
image made each switch of image recompile DuckDB under the 6 GB bound.
Supersedes [ADR 0083](0083-linux-and-windows-on-github-alone.md) in its
"workflows started by hand" alone: Linux and Windows are still proven on
GitHub's runners, now on each push as well as by hand. Decided by Tomas on
2026-12-10 (the spec, "GitHub on each push, by change, all five places in
parallel": "yes, github on each push"; "Six bounds and rules", items 2 to 4:
"Yes, all six"). The design is
[the build loop's spec](../specs/archived/build-loop.md); the work is
[part 7's plan](../plans/archived/2026-12-12-build-loop-part-7-github.md). The
builder's calls below are the agent's and the controller's, each Tomas's to
overrule.

## Context

Before part 7, `bazel.yml` ran only when started: by `just <task> <where>`, by
hand, or by `release.yml`. A push ran `checks.yml` alone, the checks that need
no build, on Linux x64; nothing built or tested the C++ on GitHub unless asked,
so the x64 places, which the Mac cannot run, were proven only now and then.

The Actions caches had three rules that a run on every push would break. The
cleaning removed any entry unread for 7 days, `main`'s too, so a quiet week made
the next `main` run cold (DuckDB 14 to 30 minutes a place before part 5), and it
failed above 8 GB. After a successful by-change run of `//...` the disk cache
was pruned of every file the run had not read, so a full-tier run after it
compiled the full rows again (an entry of 0.99 GB fell to 0.79 GB, 2026-12-05).
And each `bazel.yml` run cleaned at its end, so five places run at once would
clean five times over one list of caches.

## Decision

- **Every branch push runs `bazel.yml` on the five places at once**
  (`.github/workflows/push.yml`): `macos-arm64`, `linux-x64`, `linux-arm64`,
  `windows-x64` and `windows-arm64` (`BAZEL` in `validation/_places.py`), each
  its own job, `fail-fast` off, by change over `//...`, no wheel, then one
  cleaning however the places ended. A push takes as long as its slowest place.
  A newer push to a branch cancels its older run; on `main` every push runs to
  its end, as `checks.yml`'s do. A tag starts nothing (`branches: ["**"]`
  alone).
- **The full tier runs each week, warm, on the five places**
  (`.github/workflows/weekly.yml`, each Monday and by hand, beside the
  vulnerability check): it restores and saves as a by-change run does; macOS
  and Linux build the wheel, show it to auditwheel and try it in the manylinux
  image, as a full run already did; Windows runs its full rows, which find what
  by change misses. Then one cleaning. The release stays as it was: three
  places, cold, stamped with the tag's version.
- **One cleaning a caller.** `bazel.yml` takes an input `clean`, `true` by
  default, so `just <task> <where>` and a run by hand clean at their end as
  before. A workflow that calls it once a place (`push.yml`, `weekly.yml`,
  `release.yml`) passes `false` and calls `clean.yml` once after every place.
- **The cleaner's bounds** (`validation/_github_caches.py`): `main`'s entries
  never go for age, only when a newer entry of the place replaces them; a
  branch's go after 30 days unread (from 7), and at once, whatever their age,
  when the repository no longer has the branch (deleted after its merge; the
  branches read with `gh`, and when they cannot be read the cleaning says so
  and deletes nothing by this rule); the cleaning fails when more than 90 GB
  is left (`LIMIT_GB`, from 8, 45 until 2026-12-16).
- **A trim replaces the prune.** Before every save, in every tier, whatever the
  run's types, flavour or outcome, Bazel's disk cache loses its least recently
  used files until it holds at most `DISK_BOUND_GB`, 12 GB a place on the
  runner's disk (6 GB until 2026-12-16) (`just runner bazel trim`,
  `validation/_bazel_runs.py`); the downloads (`bazel-repo/content_addressable`)
  are never trimmed, and a cold run trims and saves nothing. The downloads are
  bounded by the lock: what `MODULE.bazel.lock` and `uv.lock` name for the
  place, about 1.1 GB, growing only when a pin moves, and replaced with the
  entry each run (ADR 0082). Bazel refreshes a file's time when it reads it, and
  the restore keeps the saved times, so the order carries from run to run (both
  not yet proven, below). Five of `main`'s entries at 12 GB stay under the 90 GB
  limit with room for the branches'. The bound holds two images' compiled
  objects while GitHub rolls a new runner image out gradually: on 2026-12-16
  Windows arm64's runs alternated between two images, both sets held about 10
  GB, and the 6 GB trim threw one away each run, so each switch recompiled
  DuckDB (25 to 30 minutes). The first runs held both tiers below the bound:
  full-tier entries 0.66 to 1.24 GB (weekly run 48963181428), by-change ones
  0.55 to 0.78 GB (push run 48961365933).
- **A cancelled run saves nothing**: its outputs are half made. A failed run
  still trims and saves, which is safe because the disk cache is
  content-addressed: an entry holds outputs under the hash of their inputs, and
  a later run takes one only when its own inputs hash the same.
- **The budget**: Tomas raised the organisation's Actions budget to 5 dollars a
  month on 2026-12-12, with "prevent further usage" on and its alerts on, so the
  repository's 50 GB setting applies past GitHub's free 10 GB (the whole 50 GB
  costs about 2.80 dollars a month). Since 2026-12-16 the setting is 100 GB and
  the budget 15 dollars a month (Tomas): a full 100 GB costs about 6.30 dollars
  a month, within it, and the caches held about 12 GB that day. The repository
  is public, so the runners cost nothing; the budget pays for cache storage
  alone, which five entries at their 12 GB bound would take past 10 GB. Past the
  cap the cache turns read-only: runs still restore, a save is refused, and the
  run's step "The saved entry is there" fails the run, loudly, rather than
  saving nothing in silence.

## Why

- **The trim, not the prune**: no Bazel server on a runner lives long enough
  to collect its own disk cache, so without a bound an entry would grow with
  every change; and a trim by size, oldest first, keeps both tiers' files below
  the bound, so a full-tier run after a by-change one stays warm, and the
  reverse.
- **`main` kept for good**: a branch's first run restores `main`'s entry
  (GitHub's rule), so a cold `main` makes every new branch cold too.
- **The x64 places on each push** are the new information: the CPU flags,
  OpenBLAS's x64 kernels, `long double`. The arm64 places confirm on clean
  machines what `just loop` passed on the Mac (ADR 0094).

## The builder's calls

Each with its reason, and what it costs if it is wrong.

- **A caller of its own, `push.yml`**, not a `push:` trigger on `bazel.yml`:
  `bazel.yml` stays one place a run, as `just <task> <where>` and `release.yml`
  use it; `push.yml` holds the matrix and the concurrency.
- **Windows gates on each push, both processors**, by change, its filter as
  before (engine and Python, its skip list), though it stays `staged` in
  `_places.py`, out of `everywhere` and the release. It is never
  `continue-on-error`, which hides a failure. If wrong: a Windows gap of #89
  turns a push red.
- **A caller that passes `clean: false` still grants `actions: write`** to its
  `bazel` calls: GitHub checks a called workflow's declared permissions before
  it runs, skipped jobs included, as `release.yml` already did.
- **The trim runs before every save, whatever the outcome but cancelled**; the
  old prune's conditions (success, `//...`, the dev flavour, the wheel) went
  with it.
- **`checks.yml` stays as it is**: its overlap with Linux x64's by-change
  checks is the audit's
  ([the audit's plan](../plans/2026-12-04-bazel-audit-by-change.md)), not this
  decision's.
- **A cancelled run's cleaning still runs** (`if: always()`) and may overlap a
  newer run's; the cleaning is idempotent, each keeping the newest entry a
  place and ref, so the overlap deletes nothing a run needs.
- **No concurrency on `weekly.yml`**: a run by hand overlapping Monday's runs
  both; each saves its own entry and the cleaning keeps the newest.

## Not yet proven

These hold on paper and in the tests; the first GitHub runs (push run
48961365933, weekly run 48963181428) did not test them, and a later run that
measures a restored file's time proves them:

- Whether Windows' tar keeps the files' times when it restores an entry.
- Whether Bazel refreshes the time of a disk-cache file it only checks for,
  without downloading it, under build without the bytes.

If either fails, the trim's order is wrong for those files: a run then loses
warmth, compiling again what it could have kept, never correctness, since a
missing file is only a cache miss.

## Consequences

- Every branch push costs five runs on GitHub's runners, free for a public
  repository; Linux x64 took 10 minutes warm on 2026-12-08, and about 3 to 5
  minutes a place are expected, to be measured.
- The sanitizers and the other full rows run on GitHub each week, not only when
  started by hand.
- `main`'s five entries stay for good, each bounded at 12 GB on disk (6 until
  2026-12-16); a branch's go after 30 days unread, or once the branch is
  deleted.
- The first push after the merge restores `main`'s entries made before part 7;
  the cache storage past 10 GB is paid from the $5 budget, raised on
  2026-12-12.
