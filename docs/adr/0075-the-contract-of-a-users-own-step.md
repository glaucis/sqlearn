---
type: adr
tags: [steps, user-defined, static-dynamic, contract, inspection, diagnosis, declarations]
summary: "Consolidates the rules of the contract a user-written step must follow: static/dynamic declaration and inspection, learned values reaching to_apply, hooks, keeps_inputs/copies_inputs, and failure diagnosis, with later amendments."
related: [docs/adr/0102-the-apis-names.md, docs/adr/0103-g3-steps-the-compositor-and-the-planner.md, docs/adr/archived/0019-custom-steps-and-failure-feedback.md, docs/adr/archived/0027-a-user-step-may-declare-itself-dynamic.md, docs/adr/archived/0028-a-step-returning-a-mapping-counts-as-dynamic.md, docs/adr/archived/0037-four-additions-to-the-step-contract.md, docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0070-sqlearn-is-rewritten-in-cpp.md, docs/adr/archived/0012-static-and-dynamic-steps.md, docs/adr/0035-names-of-generated-columns.md, docs/adr/0055-a-target-step-need-not-cross-fit.md]
mdindex: [type=0fc814, tags=944cbf, related=c1ee17, qmd=5f86cb, summary=b853e9]
qmd: {metadata: {type: adr, tags: [steps, user-defined, static-dynamic, contract, inspection, diagnosis, declarations], archived: false}}
---
# 0075: The contract of a user's own step

Status: accepted (2026-11-27). Amended by [ADR 0102](0102-the-apis-names.md): a
user's step defines `to_learn` and `to_apply`, not `learn` and `apply`, and its
hook is `after_learn`. Amended 2026-12-18 (G3 Part 3, #82): how learned
values reach `to_apply`, the last item but one of the decision. Amended
2026-12-21 by [ADR 0103](0103-g3-steps-the-compositor-and-the-planner.md)
(G3, #82, #126): declarations checked, the inspection in levels, a step
frozen at learn, the diagnosis as built, the last item of the decision.
Written on Tomas's
decision of 2026-11-27, in the docs
cleanup, to consolidate the records below: it states their rules as they stand
and takes no new decision. Supersedes
[ADR 0019](archived/0019-custom-steps-and-failure-feedback.md),
[ADR 0027](archived/0027-a-user-step-may-declare-itself-dynamic.md),
[ADR 0028](archived/0028-a-step-returning-a-mapping-counts-as-dynamic.md) and
[ADR 0037](archived/0037-four-additions-to-the-step-contract.md).

## Context

Users write their own steps, and they stay writable in Python through the
rewrite ([ADR 0070](0070-sqlearn-is-rewritten-in-cpp.md)). The contract such a
step is written against was spread over four records. ADR 0019 said how a
user's step is classified static or dynamic (added to
[ADR 0012](archived/0012-static-and-dynamic-steps.md), which covered only
built-in steps) and how a failed run is reported. ADR 0027 then let a step
declare itself dynamic, which ADR 0019's error message already advised.
ADR 0028 settled how an undeclared step returning a mapping is classed.
ADR 0037 added four parts to the contract during the preprocessing build,
and issue #32 a fifth. What static and dynamic mean, and how a pipeline's
runs follow from them, is
[ADR 0074](0074-how-a-pipeline-learns.md).

## Decision

- **A step has two parts:** what it learns, as SQL aggregates, and how it is
  applied, given what it learned (ADR 0019).
- **The normal path does only what it must.** Before a run sqlearn fills in
  each step's class where it is missing, then runs; diagnosis runs only after
  a failure (ADR 0019).
- **Built-in steps carry their class**, and tests and validation check it. A
  class may depend on settings: `max_parts=3` static, `max_parts="auto"`
  dynamic (ADR 0019).
- **A user's step may declare itself static or dynamic, and the declaration
  is trusted:** sqlearn does not inspect it (amended 2026-12-21: checked,
  see below). Declaring it not static means
  the same as declaring it dynamic. Declaring it both static and dynamic is
  refused with a `StepError` (ADR 0019, ADR 0027).
- **A user's step that declares nothing is inspected,** and whatever the
  inspection cannot prove static counts as dynamic (ADR 0019). How it is
  inspected is the C++ group's design (ADR 0070). The old Python called the
  step's apply with placeholders in place of learned values, each a
  reference to that value of the learn stage: if the SQL built, the step was
  static; if it needed a real value (a loop over learned categories), the
  placeholder raised and the step was dynamic (ADR 0019).
- **An undeclared step whose apply returns a mapping of named columns is
  dynamic**, whether its names are fixed or come from what it learned:
  telling the two apart from placeholders is not reliable, and a step wrongly
  called dynamic costs one extra run, while one wrongly called static gives
  wrong SQL (ADR 0028).
- **The answer of an inspection is kept for the session**, once per step and
  settings. It is never written into the user's code or onto the step
  (ADR 0019).
- **When a run fails, sqlearn finds the step that failed and says so**,
  whether the failure comes while the SQL is built or while DuckDB runs it
  (ADR 0019):
  - for a user's step, a message names the step and its position, what went
    wrong, why, and a `Fix:` line; where it helps, the step's declaration is
    re-checked by inspection;
  - for a built-in step, it is sqlearn's bug, reported as an internal error
    with what is needed to reproduce it.
- **sqlearn does not judge whether a pipeline that runs is the one the user
  meant:** imputing with the median where the mode was wanted is the user's
  call (ADR 0019).
- **Apply may return a sequence of `(label, expression)` pairs** as well as a
  mapping, so two outputs may carry the same label; naming clashes is the
  pipeline's job under [ADR 0035](0035-names-of-generated-columns.md), not
  each step's (ADR 0037).
- **A whole-row step's apply receives references to its row values**,
  computed once per row, so its outputs share one projection of them instead
  of repeating each in every output. The values belong to the step that reads
  them, not to a separate step (ADR 0037).
- **A step has a hook the pipeline calls once per `learn` or `train`** (once
  for a search's final training, not per fold), after the learned values are
  known, whether computed or found in the store. It changes nothing; a step
  may warn from it (ADR 0037).
- **`keeps_inputs` is declared, not inferred:** true for a dynamic step whose
  outputs include each input under its own name. The planner and the pipeline
  both read it, so a later step reading those inputs waits for the run after
  the step learns (ADR 0037).
- **`copies_inputs` is declared** by a step with `keep` whose copy of each
  input keeps the input's own type while `creates` types its other columns
  (ADR 0037, issue #32).
- **Learning from the target and cross-fitting are two further
  declarations**, which stay in
  [ADR 0055](0055-a-target-step-need-not-cross-fit.md).
- **Changing or removing any part of this contract before `1.0.0`** follows
  ADR 0070's rule: the `sq.` API may change in the commit that needs it,
  recorded in `tests/public_api.txt`. This replaces ADR 0037's rule that
  removing any of its additions needs its own superseding ADR.
- **The mechanics are the C++ group's design (ADR 0070).** The old Python
  implemented the contract as the class `sq.Step` with `static` and
  `dynamic` class attributes, `learn(self, x)`, `apply(self, x, learned)`,
  `apply_row(xs, learned, values)` and the `Step.learned(values)` hook, and
  located a failure that came while DuckDB ran from the stage name in its
  error, each stage named after its step; that code (`_step.py`,
  `_errors.py`, `_diagnose.py`) was deleted from `old_python/src/sqlearn/`
  when G1 and G3 rebuilt it in C++ (the diagnosis in
  `engine/src/compose/diagnose.*`); git history keeps it.
- **Amended 2026-12-18 (G3 Part 3, #82): how learned values reach
  `to_apply`.** A dynamic step's `to_apply` is called once, with its learned
  values as Python values (`if learned.std == 0` works there); a static
  step's gets each as a constant expression of its exact type. The kind a
  step learned as is recorded at `learn` and used at `apply`: an undeclared
  step inspected static that learning finds needing a real value on another
  column (the inspection reads its first column alone) is applied as it
  learned, with values. A step that builds SQL text or names from learned
  values, or needs them real on some columns only, should declare itself
  dynamic. (Since ADR 0103, learning checks every column a step read, not
  its first alone.)
- **Amended 2026-12-21 (G3, #82, #126;
  [ADR 0103](0103-g3-steps-the-compositor-and-the-planner.md)): the contract as
  built.**
  - **A declaration is no longer trusted unchecked.** A user's `static =
    True` goes through the inspection's tests and is refused when they show
    it is not static (#126 G5); a step declared dynamic is asked its
    stand-ins twice at learn and refused if it answers differently. A
    dynamic step's `creates`, `keeps_inputs` and `copies_inputs` are
    compared with the columns it makes, and a user's lie is refused naming
    the step and the column (G3, G4); a built-in step's is a bug the tests
    catch. A step whose `__setattr__`, property or `__getattr__` raises when
    a declaration is read is refused, naming it.
  - **The inspection is in levels** (Tomas's item of 2026-12-18): declared,
    remembered, two sets of stand-ins (references, then constants of the
    types `to_learn`'s aggregates bind to, #126 G7), the stronger test on
    doubt (the references again, a different answer refused as
    nondeterministic, then the extreme constants), then the real columns at
    learn. It is remembered by the step's class and an identity of its
    settings made of plain values only (#126 G2).
  - **A user's step is frozen at learn** (Tomas's item of 2026-12-18): its
    `to_apply` is called once a column with the real values while it
    learns, and `apply` builds from the kept trees and runs no code of the
    user's.
  - **A step's method may not run sqlearn**, or a query on its connection,
    while sqlearn runs it (#126 G6); one step object may not stand twice in
    a chain (G1); a failed learn changes no step; an aggregate in `to_apply`
    is refused.
  - **The diagnosis**: a step whose method raised is named with the original
    exception as the cause; a statement DuckDB refuses or that fails while
    running is located by reading the input alone, then rebuilding the
    chain one step longer at a time; a built-in step's failure is an
    `InternalError` with its call, columns and versions, unless the data's
    values caused it; an error no step can cause starts no diagnosis.

## Consequences

- A wrong "static" is caught while the SQL is built, before DuckDB reads a
  row (ADR 0019).
- A step whose apply ignores what it learned and uses a stale value from
  elsewhere builds and runs with the wrong value; nothing catches that. The
  guide to writing steps says learned values come only through what the step
  learned (ADR 0019).
- A test suite of deliberately broken steps (wrong declaration, bad SQL, a
  missing column) checks the exact message each one gets (ADR 0019).
- A step that detection would misjudge can say what it is (ADR 0027).
- A step declared static whose apply returns new columns is not caught yet:
  the planner believes the declaration (parked, issue #8; ADR 0027).
  Amended 2026-12-21 (ADR 0103): a declared static step whose output names
  or constants depend on its learned values is now refused; a static step
  creating columns of fixed names is allowed and planned.
- A step returning a mapping with fixed names costs one more run than it
  needs; declaring it static removes the run. No built-in step depends on
  this rule: they declare what they are (ADR 0028).
- The guide's page on writing a step documents the contract's parts
  (ADR 0037).
- ADRs 0019, 0027, 0028 and 0037 are archived in `archived/` and keep their
  numbers.
