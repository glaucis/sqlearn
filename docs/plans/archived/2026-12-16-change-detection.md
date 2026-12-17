---
type: task
tags: [change-detection, data-key, implementation-plan, index-plan, duckdb, session]
summary: "Index plan for issue #115: the six parts that make sqlearn ask the cheapest question first to know whether data changed (the trial, the tests, DuckDB tables, files, relations, the ADR), with their order, constraints and review focus."
related: [docs/specs/archived/change-detection.md, docs/plans/archived/2026-12-16-change-detection-part-1-trial.md, docs/questions/archived/change-detection-metadata.md, docs/adr/0100-g2-the-session-and-inputs.md]
qmd: {metadata: {type: task, tags: [change-detection, data-key, implementation-plan, index-plan, duckdb, session], archived: false}}
mdindex: [qmd=00db17]
---
# Knowing that data changed: index plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Archived 2026-12-17: all six parts are built; recorded in ADR 0101 (issue
#115).

**Goal:** sqlearn recognises unchanged data without reading it wherever a
cheap exact sign exists, and hashes only when in doubt, never giving a stale
answer (issue [#115](https://github.com/glaucis/sqlearn/issues/115)).

**Architecture:** The data key G2 gives keeps its meaning. A memory of signs
in the C++ session (`engine/src/session`) maps a source's sign (a database's
write count, a local file's facts) to the key last computed for it;
an equal sign gives the remembered key with no read, anything else falls back
to today's hash. The write count comes from a DuckDB commit hook
(`ClientContextState::TransactionCommit`) installed on every connection of
the database.

**Tech Stack:** C++23, DuckDB 2.0's and duckdb-python's C++, nanobind,
Catch2, RapidCheck, pytest, Hypothesis, Bazel under `just`.

**Spec:**
[docs/specs/archived/change-detection.md](../../specs/archived/change-detection.md)

## Global Constraints

- **Never a stale answer.** In any doubt the hash decides, and nothing is
  remembered where the spec's §4.2 forbids it.
- A sign that can return to an earlier value is never a key: no address, no
  block id, no size that resets.
- The sign is read before the data.
- Two memories, each bounded at 4096 entries, the least recently used
  dropped: the memory of signs (tables and views, part 3) and the memory of
  files (part 4); a glob of more matches than that remembers none of its
  files not fresh (2026-12-17, part 4's final review).
- No public API change: `tests/public_api.txt` stays as it is.
- No benchmark runs without Tomas's go-ahead (ADR 0072).
- Nothing is downloaded or installed without Tomas's go-ahead; no request
  goes anywhere but an address a test's own local server gives.
- The user's data is never copied or kept alive to recognise it.
- The bindings convert and decide nothing (ADR 0070); on Windows they call
  only DuckDB core, header-inline members, `ConnectionLockGuard`,
  `DuckDBPySeam::RegisterSource` and Python-level calls (`HANDOFF.md`, traps).
- Trees are walked with an explicit stack, never by recursion (ADR 0098): a
  view's plan included.
- Every subagent's brief carries `docs/agents/background-work.md`'s rules and
  names `codegraph_explore` and qmd (`docs/agents/finding-things.md`); no
  `git stash`.
- The checks of `CLAUDE.md` at each commit; `just loop` before a push; pushes
  on Tomas's word.

## Review Focus

Each line's test belongs to the part named; the spec's §4.6 lists it by name.

1. A read inside a transaction the user left open, or through a snapshot
   older than another connection's commit: hashed, nothing remembered, and
   the next read after the transaction ends is right (part 3).
2. A table of a database that is not DuckDB's own storage (SQLite through
   its extension), written by another process: hashed every read (part 3).
3. A setting or a variable changed under a view or a relation, no write:
   seen (parts 3 and 5).
4. A file rewritten at the same size within the clock's step, or with its
   modification time set back: seen (part 4).
5. A remote file, a dataset holding one, and a table of another kind of
   database: hashed on every read, no sign ever remembered (parts 3 and 4).

## The parts

| Part | What | Plan | State |
|---|---|---|---|
| 1 | The trial: each unproven point shown or refuted | [part 1](2026-12-16-change-detection-part-1-trial.md) | done 2026-12-16 |
| 2 | The tests of the spec's §4.6, proving today's hash | [part 2](2026-12-16-change-detection-part-2-tests.md) | built and merged 2026-12-16 (`0fe5bea9`) |
| 3 | Group A: the write count, the memory of signs, tables, temporary tables, views | [part 3](2026-12-16-change-detection-part-3-tables.md) | built and merged 2026-12-17 (`ee4b4d01`) |
| 4 | Group B: the file's facts and the "too fresh" rule (remote files and datasets stay hashed) | [part 4](2026-12-16-change-detection-part-4-files.md) | built and merged 2026-12-17 (`a4e00f86`) |
| 5 | E1: relations | [part 5](2026-12-16-change-detection-part-5-relations.md) | built and merged 2026-12-17 (`3b3b7614`) |
| 6 | ADR 0101, the glossary, the research archived, `HANDOFF.md`, #115 | [part 6](2026-12-16-change-detection-part-6-documents.md) | built 2026-12-17 |

Parts 2 to 6 were planned on 2026-12-16 from part 1's findings and Tomas's
three answers. They run in order: part 2's tests first, proving today's
hash; parts 3 and 4 each lower part 2's counts of full reads; part 5 uses
both; part 6 records what was built.
**If the trial refutes the commit hook, group A stays hashed and the design
goes back to Tomas before part 3 is planned.**

Where the work will land (to be fixed by each part's plan):

- `engine/src/session/`: the write count and its hook, the memory of signs,
  the file's facts, beside `keys.cpp` and `reading.cpp`.
- `engine/src/bindings/inputs.cpp`: what touches Python (a relation's query
  text).
- `engine/tests/session/`: the C++ tests; `tests/library/`: the Python
  tests through `sq.`'s reading seam.

## Open questions

None. The trial's three questions were answered on 2026-12-16
([archived](../../questions/archived/change-detection-trial.md)).
