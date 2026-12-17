---
type: task
tags: [change-detection, duckdb, relations, caching, implementation-plan, content-key, testing]
summary: "Implementation plan for part 5 of change detection (E1): keying a DuckDB relation over unchanged tables, views and local files without reading its data, reusing part 3's sign and part 4's file facts, with tasks, tests and review focus."
related: [docs/specs/archived/change-detection.md, docs/questions/archived/change-detection-metadata.md, docs/plans/archived/2026-12-16-change-detection.md, engine/src/session/session.hpp, engine/src/session/reading.cpp, engine/src/bindings/inputs.cpp, HANDOFF.md]
mdindex: [type=0ebb42, tags=3e7efb, summary=7612af, related=ea7637, qmd=c1e19d]
qmd: {metadata: {type: task, tags: [change-detection, duckdb, relations, caching, implementation-plan, content-key, testing], archived: false}}
---
# Knowing that data changed, part 5: E1, relations

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A DuckDB relation over tables, views and local files nobody
changed is keyed with no read of its data (the spec's E1); a relation over
anything else runs and is hashed, as today.

**Architecture:** A relation is a query: its text (`sql_query()`, T9) is
bound on the relation's connection by part 3's `resolve`, and its sign is
part 3's `sign_of` with part 4's file facts for each file it reads. The
memory files it by that text and the connection's settings and variables.
A relation reading a frame, a stream or anything outside part 3's allowed
list is in doubt: the query runs and its result is hashed.

**Tech Stack:** C++23, nanobind (the relation's text read through Python,
`sql_query()`), pytest.

**Spec:**
[docs/specs/archived/change-detection.md](../../specs/archived/change-detection.md)
§4.5 (E1); the trial's T9 in
[the research](../../questions/archived/change-detection-metadata.md).

## Global Constraints

The [index plan](2026-12-16-change-detection.md)'s, all of them, and:

- Parts 3 and 4 are merged first: this part adds no sign of its own.
- The bindings convert and decide nothing (ADR 0070): `inputs.cpp` reads the
  text and the connection, and `sq::session` decides.
- A relation of another database stays refused, a relation of a cursor
  accepted, as `test_inputs.py` pins today.
- A relation's text is bound again by name on every read: a two-part name
  `main.t` means a temporary `t` when one exists (T9), and the key follows
  what binding resolves, never the text alone.

## Review Focus

1. A relation built, then a temporary table created over the name it reads:
   the key follows the temporary table (T9).
2. A relation over a pandas frame changed in place: a new key, by the hash.
3. A relation whose connection is closed: today's refusal, with its fix.
4. The same text on two connections with different variables: two entries.
5. A relation reading a local Parquet file nobody touched and a table nobody
   wrote to: no full read on its second read.

---

### Task 1: A relation's sign

**Files:**

- Modify: `engine/src/session/session.hpp`, `engine/src/session/reading.cpp`
  (a `key_relation` beside `key_named`)
- Modify: `engine/src/bindings/inputs.cpp` (`read_object` for a relation
  calls `key_relation` instead of `hash_object`)
- Test: `engine/tests/session/test_sources.cpp`, part 2's
  `tests/library/test_change_relations.py`

**Interfaces:**

- Consumes: part 3's `resolve`, `sign_of`, `signs()`; part 4's
  `file_facts`.
- Produces `ContentKey key_relation(duckdb::ClientContext &context,
  std::string_view sql);` the sign read first, the remembered key on an
  equal sign, else `content_key` over `sql`, remembered unless in doubt.

- [x] **Step 1:** Tests: `"a relation over an unchanged table and file is
  keyed with no read"` (Review Focus 5, `full_reads()` and `byte_reads()`
  unchanged on the second read), `"a relation over a frame is hashed every
  read"` (Review Focus 2), `"a relation's name follows a temporary table
  made after it"` (Review Focus 1), `"the same text with other variables is
  another entry"` (Review Focus 4).
- [x] **Step 2:** Run `tools/bin/bazel test //engine/tests/session:all` and
  `just test local python`; expected: fail on assertions.
- [x] **Step 3:** Implement; run; expected: passes, with all of
  `test_inputs.py`'s relation tests (Review Focus 3 among them) unchanged.
- [x] **Step 4:** Commit `feat: a relation over unchanged sources is keyed
  with no read (#115)`.

### Task 2: The five places

- [x] **Step 1:** `just check local all`, `just test local engine python`,
  `just verify local`, `just loop`.
- [x] **Step 2:** A fresh reviewer against the Review Focus; fixes red then
  green. Tick this plan, the index plan, `HANDOFF.md`; commit. A push on
  Tomas's word.
- Done 2026-12-17: one review seat covered the task and the whole branch
  (one task); its Critical (a name resolved from a Python variable, for
  relations and views) fixed and re-reviewed clean. `just check local all`
  and `just loop` on macOS, Linux arm64 and Windows arm64 passed at
  `a32c2b94`. Not pushed, not merged.
