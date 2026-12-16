---
type: question
tags: [ci, macos, weekly-full-tier, cost, github-actions, test-tiers]
summary: "Open question on whether to cut the cost of the 2h8min weekly full CI tier on macOS, weighing fewer rows, cached test results, a bigger paid runner, or skipping unchanged Monday runs."
related: [engine/bazel/full.sh]
mdindex: [type=1f5087, tags=4d7cc1, summary=d02cf4, related=82b278, qmd=f0c420]
qmd: {metadata: {type: question, tags: [ci, macos, weekly-full-tier, cost, github-actions, test-tiers], archived: false}}
---
# Should the weekly full tier cost less on macOS?

Open since 2026-12-15 (Tomas: "lets leave it as it is for now... will decide
later").

## What happens today

Every push runs the by-change tier on the five places; the full tier runs
each Monday and when started by hand (`weekly.yml`, ADR 0095). The full tier
(`engine/bazel/full.sh`) runs every test afresh (`--nocache_test_results`);
only compiles and links come from the cache.

Measured on 2026-12-15 (`main` at `74acb913`, runs 49470051107 and
49470050440):

| Place | Push (by change) | Weekly (full) |
|---|---|---|
| Linux x64 / arm64 | 11 / 13 min | 43 / 32 min |
| Windows x64 / arm64 | 17 / 28 min | 38 / 52 min |
| macOS | 34 min | 2 h 8 min |

macOS is slowest because it runs eleven rows (dev, release, llvm-dev, tsan,
lsan, tysan, sanitized-sql, fuzzing, mutate, coverage, python-coverage),
nine of them compiling our C++ in their own flavour, under two compilers
(Apple clang and the locked LLVM), with a sanitized DuckDB; and the
macOS-only checks (clang-tidy, include-what-you-use, the docs, the
validation runners). GitHub's standard macOS runner is smaller than its
Linux ones [assumed: the `xcode-27` runner's cores not checked].

## The options

1. **Fewer rows weekly**: mutation and coverage (which measure the tests'
   quality rather than find bugs) monthly or by hand. The agent's
   recommendation, to be measured row by row first.
2. **Cached test results in the full tier**: a quiet week's run becomes
   short everywhere; a test that fails only now and then is caught less
   often.
3. **A bigger macOS runner**: paid; the Actions budget is $5 a month.
4. **The Monday run skipping itself** when `main` has not changed since its
   last green full run.

## What it depends on

Nothing; a yes to any option needs an amendment of ADR 0090 or 0095.
