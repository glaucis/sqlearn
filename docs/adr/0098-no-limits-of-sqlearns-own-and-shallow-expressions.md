---
type: adr
tags: [selectors, recursion, duckdb, max-expression-depth, limits, expression-depth, error-handling]
summary: "Decides sqlearn imposes no limits of its own (selectors walked iteratively), keeps DuckDB's max_expression_depth, builds expressions as balanced trees, and reports user expressions past DuckDB's depth limit as a SqlearnError."
related: [docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/0065-safety-rules-for-the-cpp.md, docs/adr/0070-sqlearn-is-rewritten-in-cpp.md, docs/adr/0046-sqlearn-warns-the-user-chooses.md, docs/adr/0088-sqlearn-gram-is-an-aggregate-of-one-argument-per-column.md, docs/specs/archived/native-engine-g1-expressions-and-names.md]
mdindex: [type=0fc814, tags=c922bb, summary=94a100, related=2c540c, qmd=8e81fb]
qmd: {metadata: {type: adr, tags: [selectors, recursion, duckdb, max-expression-depth, limits, expression-depth, error-handling], archived: false}}
---
# 0098: No limits of sqlearn's own, and shallow expressions

Status: accepted (2026-12-14). Tomas, told the selectors refused more than
1000 parts and why: "If we can remove limits let's do it"; told DuckDB's own
depth limit cannot be removed: "If possible. Worst case we can raise an error
and give feedback to user."
Amended 2026-12-21 by
[ADR 0103](0103-g3-steps-the-compositor-and-the-planner.md): a chain's depth
and the stack, the last item of the decision.

## Context

G1's selectors (Part 1, Task 6) walked a combined selector (`a | b`, `a & b`,
`a - b`, `~a`) by recursion in C++, and refused one of more than 1000 parts so
the walk could not overflow the stack (ADR 0065: no crash reaching the user).
The bound counted every part, so `s = s | s` was refused after about nine
doublings, and a chain of about 500 names joined by `|`; the old Python had no
bound.

DuckDB has a limit of its own: `max_expression_depth`, 1000 by default. It is
checked when DuckDB parses SQL (`peg_transformer.cpp`) and again when it binds
an expression (`expression_binder.cpp`, `binder.cpp`), in the pinned DuckDB.
Both walk an expression by recursion; the limit is their guard against
overflowing the stack. An extension cannot change the binder's walk, a tree
built in C++ is bound like a parsed one, and the submodules are never edited.
`a + b + c + …` is refused from 501 columns: DuckDB's parser counts two
levels for each `+`, so the chain passes 1,000 levels there (measured
2026-12-15, after G1).

## Decision

- **No limit of sqlearn's own on what a user builds.** Trees sqlearn holds
  (selectors, and every later structure of the kind) are walked without
  recursion, with an explicit stack, in every operation: matching, printing,
  equality, hashing and destruction. A part shared by several parents is
  visited once where the result allows it, so `s = s | s` doubled thirty
  times stays fast. A limit is added only where no walk without one exists,
  with its reason written beside it.
- **DuckDB's `max_expression_depth` stays as DuckDB has it.** sqlearn never
  raises it by itself (ADR 0046): past some depth DuckDB's own recursion
  overflows the stack, and where depends on the machine and the thread.
- **The expressions sqlearn builds stay shallow.** Many operands are combined
  as a balanced tree, about log₂ N levels deep (10 for 1,000 columns, 30 for
  a billion), never as a chain. Every Phase 4 group follows this from G1 on.
- **Later, one call over many columns.** A computation across many columns
  can become one `sqlearn_*` function taking each column as an argument, one
  level deep whatever their number, and likely faster (one loop, no
  intermediate vector per operator), as `sqlearn_gram` already is (ADR 0088).
  Under ADR 0060's rule: used where its benchmark shows it faster, the
  balanced tree its plain-SQL twin; the benchmark on Tomas's go-ahead (ADR
  0072). Issue #112.
- **A user's own expression past DuckDB's limit is a user's error**, not a
  bug: a `SqlearnError` in the one-line form, saying the expression nests
  deeper than DuckDB's limit allows. sqlearn reads a user's expression with
  DuckDB's parser at its default depth of 1000, since the bridge has no
  connection to read the user's setting from; so until G2's session hands it
  that setting, the `Fix:` asks for a flatter expression, and the message
  does not pass on DuckDB's advice to `SET max_expression_depth`, which
  would not reach sqlearn's parse. From G2 on, the bridge follows the
  session's `max_expression_depth`, and the `Fix:` names the setting too
  (amended 2026-12-14 after the fix wave's review, the controller's ruling).
  Only the depth limit is the user's error: any other parse failure of text
  DuckDB's own Python printer wrote is a bug, an `InternalError`.
- **Not pursued:** making DuckDB's binder walk without recursion is a change
  to DuckDB's core, only possible upstream; not worth it while the two rules
  above cover sqlearn's cases.
- **Amended 2026-12-21 (G3, #126, #132;
  [ADR 0103](0103-g3-steps-the-compositor-and-the-planner.md)): a chain's
  depth and the stack.** DuckDB binds a chain's stages one within the other,
  by recursion on the calling thread, so a chain of a few hundred steps can
  pass `max_expression_depth` or overflow the thread's stack. sqlearn counts
  each stage's depth and expression depth as DuckDB does, and `learn`
  refuses, naming the step, at the step where the chain reaches the setting
  (this record's message, the `Fix:` naming the setting) or passes what the
  calling thread's stack binds (7 KiB a level and a 512 KiB reserve in
  release, 28 KiB and 2 MiB under AddressSanitizer, measured on five builds
  with room); `apply` checks again, and a lazy relation deeper than a 1 MiB
  thread binds warns. These are bounds of DuckDB's making, not limits of
  sqlearn's own, and go with #132's real fix (a chain that does not pile
  depth across steps). A refusal at a lowered `max_expression_depth` is the
  setting's only when the statement binds at DuckDB's default (tried on a
  64 MiB thread). Known: nested DuckDB macros in a user's expression are
  deeper than counted and can still crash a 1 MiB thread at the default
  (#137), as they crash plain DuckDB.

Confirmed in the same conversation, ADR 0070's direction in Tomas's words: as
much as possible runs in C++, Python only collecting what the user asks for,
"even when there is a whole pipeline … in python notebook". Python stays only
for users' own steps, outside models and the bindings themselves (ADR 0070,
0017, 0068).

## Consequences

- G1's fix wave removes the selectors' bound and makes their walks iterative;
  the "too large" message goes.
- G1's bridge turns a user's expression past DuckDB's depth limit into that
  `SqlearnError`, and keeps any other parse failure an `InternalError` (Part
  2's first fix).
- G2 passes the session's `max_expression_depth` to the bridge's parse.
- Every Phase 4 spec that builds expressions over many columns says how they
  stay shallow; a review checks it.
- #112 waits on a group that builds wide expressions, and its benchmark on
  Tomas's word.
