---
type: adr
tags: [steps, compositor, planner, static-dynamic-steps, inspection, diagnosis, step-contract, g3, native-engine]
summary: "ADR 0103 records G3's decisions: the compositor on DuckDB's trees, constants that read back, the planner's runs and passes, a step alone, a user's step inspected in levels and frozen at learn, its declarations checked, the diagnosis of a failed run, the depth and stack bounds, out of memory, the departures from the old Python, every ruling with its reason and cost (Tomas's to overrule), the known cases and the open questions."
related: [docs/specs/archived/native-engine-g3-steps.md, docs/plans/archived/2026-12-17-native-engine-g3.md, docs/plans/archived/2026-12-18-native-engine-g3-part-4.md, docs/plans/archived/2026-12-18-native-engine-g3-part-4-contract.md, docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0078-how-aggregates-learn.md, docs/adr/0035-names-of-generated-columns.md, docs/adr/0098-no-limits-of-sqlearns-own-and-shallow-expressions.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md, docs/adr/0102-the-apis-names.md, engine/src/compose/compose.hpp, engine/src/compose/diagnose.hpp, engine/src/compose/plan.hpp, engine/src/bindings/steps.cpp]
qmd: {metadata: {type: adr, tags: [steps, compositor, planner, static-dynamic-steps, inspection, diagnosis, step-contract, g3, native-engine], archived: false}}
mdindex: [qmd=002130]
---
# 0103: G3, steps, the compositor and the planner

Status: accepted (2026-12-21). Tomas, 2026-12-17: "yes lets do g3", "yes i
approve" (the spec), "Subagent-driven"; 2026-12-18, for Part 3: "run it all with
subagents in new branch"; on the step contract (#126): "we will need to test all
this static and dynamic processing and especially detecting users steps in most
extreme and edge cases, even such ones that makes no sense... but users are
users and we have to eliminate any gaps", "Add it to Part 4", "if you need to
run mutations... do so"; on finishing: "No. You merge". The spec:
[native-engine-g3-steps.md](../specs/archived/native-engine-g3-steps.md); the
index plan:
[2026-12-17-native-engine-g3.md](../plans/archived/2026-12-17-native-engine-g3.md);
Part 4's plans:
[the diagnosis and the close](../plans/archived/2026-12-18-native-engine-g3-part-4.md)
and
[the step contract under every input](../plans/archived/2026-12-18-native-engine-g3-part-4-contract.md).

Amends [ADR 0074](0074-how-a-pipeline-learns.md) (the mechanics),
[ADR 0075](0075-the-contract-of-a-users-own-step.md) (declarations checked,
the inspection in levels, a step frozen at learn, the diagnosis),
[ADR 0078](0078-how-aggregates-learn.md) (the mechanics, out of memory),
[ADR 0035](0035-names-of-generated-columns.md) (created names kept at apply),
[ADR 0098](0098-no-limits-of-sqlearns-own-and-shallow-expressions.md) (the
depth and stack bounds) and
[ADR 0099](0099-g1-expressions-on-duckdbs-trees.md) (what a selector's
written name means). The names are
[ADR 0102](0102-the-apis-names.md)'s.

**Who decided what.** Tomas decided the direction in his words above, and
three things by name: a step that learns nothing applies without `learn`;
`infinite` hidden from `.learned` (2026-12-17, "yes hide it then"); a user's
step frozen at learn and detected in levels with a level for doubt (his items
of 2026-12-18, relayed). Everything else below is the agents' ruling while
building, made because the spec left it to the builder or because a test
found a case the spec did not cover. **Every ruling is Tomas's to overrule.**
Each is written as what was decided, why, and its cost if it is wrong. The
full reasoning of each is in its commit message on `main` (`git log
--grep='#126'`, `--grep='#82'`).

## Context

G3 (#82) gives sqlearn its steps: the C++ contract a step is written against,
the compositor that builds a run's SQL, the planner that splits a chain into
runs, three built-in steps (`sq.scale.standard`, `sq.impute`,
`sq.encode.onehot`), `sq.Step` for a user's own step in Python, and the
diagnosis of a failed run. It was built in four parts, each reviewed task by
task and then whole. Part 4 grew a second plan when Tomas asked for the step
contract to be tested under every input (#126): seven gaps found by reading
the code (G1 to G7), a catalogue of cases in eight groups (A to H), a grammar
fuzzer and five metamorphic properties, then mutation testing (Mull) of the
compositor. Each case is held to one rule (#126): it ends in the step-by-step
answer, a refusal naming the step, or the user's own interrupt; never a
crash, an `InternalError` for a user's mistake, a hang, or a silent
difference. Where the contract was silent, the test carries an `ASSUMPTION:`
comment and the choice is recorded here.

## Decision

### The compositor builds DuckDB's trees

The compositor (`engine/src/compose/`) is the one place a run's SQL is built
(ADR 0015). A run is one statement: a CTE map of stages, `source` the
input's query, a data stage `sNN_<name>` a step, and a one-row learn stage
`lNN_<name>`, `MATERIALIZED`, for each step learning in the run,
cross-joined into its data stage. The learn statement runs as DuckDB's tree,
never as text, and returns one row holding every learned value. The apply
statement holds no learn stage: each learned value is written in as a
constant. It is printed once by DuckDB's own `ToString` for duckdb-python's
`sql`, and written to a file it runs as a tree inside `COPY ... TO`. No SQL
text is joined or searched anywhere: expressions, stages and markers are
DuckDB's trees, walked with an explicit stack (ADR 0098).

The aggregates of ADR 0078 are found by walking the learned expressions: G1's
markers (`__sqlearn_quantile`, `__sqlearn_mode`, `__sqlearn_std`,
`__sqlearn_var`) by name, any other aggregate by DuckDB's own catalogue. Each
level of nested aggregates has its stages: the exact quantiles' one sort (one
window over values tagged by column, a running sum over the small per-tag
tally to find each tag's start), the mode's counts (one `GROUP BY` branch a
distinct argument, stacked by `UNION ALL BY NAME`), the standard deviation's
and the variance's two compensated passes, and a stage of the level's plain
aggregates. The learn stage's plain aggregates are folded into the first
pass, so a scaler reads the data twice, not three times.

### Constants that read back

Every learned value written into the apply query is DuckDB's own constant
(`ConstantExpression::FromValue`): a literal where it reads back as the same
value, else the cast or constructor that keeps its type. `apply_sql` binds
the printed text once and compares its names and types with the tree's; a
difference is sqlearn's bug, an `InternalError` naming the column and both
types. The spec allowed a prepared parameter or a refusal for a type that
cannot be written so it reads back. The test decided: every type a step can
learn reads back as DuckDB writes it (the signed and unsigned integers to
HUGEINT, FLOAT and DOUBLE with NaN, −0.0 and the smallest subnormal, DECIMAL
up to 38 digits, VARCHAR and BLOB with quotes and backslashes, every date and
time type with TIMETZ and TIMESTAMPTZ, INTERVAL, UUID, ENUM, BIT, BIGNUM,
LIST, STRUCT, MAP, ARRAY, UNION, and a value nested 250 levels deep). So no
type is passed as a parameter and none is refused.

### The planner: runs and passes

The planner (`engine/src/compose/plan.*`) works on a graph of columns, as
ADR 0074 says: each step goes in the earliest run its inputs allow, and a run
splits only where a dynamic step's learned values decide the columns a later
step reads. A schema is bound once per step a later step reads, not after
every step (the old Python's quadratic `_bind`). The planner and the
compositor share one naming of created columns (ADR 0035).

It reports **passes** as well as runs: each read of the data inside a run,
as `(run, position, step, stage, reason)`. The reasons are "the learn stage",
a level of nested aggregates, "the standard deviation's first pass" or
"second pass", "the exact quantiles' counts" or "sort", and "the mode's
counts"; a folded read is named by its stage. The report is checked against
DuckDB's own physical plan in the tests. Whether it becomes public (an
`explain`) is G5's.

### A step alone, and the chain runner

A step alone is a chain of one. `step.learn(data)` and `step.apply(data,
out=None)` go through the same planner and compositor as a chain, so a step
alone and a step in a chain cannot disagree. The private chain runner
(`chain_learn`, `chain_apply` in `sqlearn._native`) learns and applies a list
of steps; the tests and validation use it, and G5's `sq.Pipeline` is built on
it. A step that learns nothing applies without `learn` (Tomas, 2026-12-17).

### A user's step: static or dynamic, found in levels

A static step's `to_apply` gets each learned value as an exact-typed constant
expression, so a later step in the same run can learn from its output; a
dynamic step's `to_apply` gets Python values (`if learned.std == 0` works),
once it has learned, and a step reading its output waits for the next run.
Whatever cannot be shown static is dynamic.

A user's step is decided in levels, the cheapest first (Tomas's item of
2026-12-18):

1. **Declared.** A built-in step is trusted for its kind. A user's step
   declared dynamic skips levels 3 to 5 (see 6). A user's step declared
   `static = True` goes through levels 3 and 4 like an undeclared one, and is
   refused if they show it is not.
2. **Remembered.** One answer per class and settings, per session.
3. **Two sets of stand-ins** (#126 G5, G7). `to_apply` is called twice: once
   with references to the learned values' slots, once with constants of the
   types `to_learn`'s aggregates bind to. The first answer's references are
   replaced by the second set's constants and the two answers are compared
   as DuckDB trees (the same output names, count and trees). The same:
   static. Otherwise, or anything raised: dynamic.
4. **The stronger test, on doubt.** Doubt is: `to_apply` raised, read a
   learned value, or answered the two sets differently. First the references
   are asked again: a different answer, or a raise once and not the other
   time, is refused as nondeterministic, naming the step ("gave two
   different answers from its to_apply() to the same learned values"). Then,
   when the two sets agreed, each extreme the learned types take is tried
   (NULL; 0 and the largest finite value of a number; NaN and both
   infinities of a FLOAT or DOUBLE; the empty text of a VARCHAR or BLOB): a
   different answer or a raise makes the step dynamic, or, declared static,
   refused naming the value.
5. **The real columns, at learn.** Once a step planned static learns, its
   answer with its real values is compared, on every column it read, with
   its answer with references. A difference makes it dynamic and it is
   learned again with every step after it; declared static, it is refused.
6. **A step declared dynamic is asked its stand-ins twice** at learn, once
   per class and settings, and refused if the answers differ.

### A user's step frozen at learn

(Tomas's item of 2026-12-18.) A user's Python step's `to_apply` is called
during `learn`, once a column, with the real values, and the trees it
returns are kept with what it learned. That one call's answer serves three
times: the learn-time check (level 5), every run that applies the step while
the chain learns, and the copy `apply` builds from. `apply` builds from the
kept trees and runs no code of the user's. A step changed after `learn` (a
global, its own setting, the clock) applies what it learned; a column
missing, or retyped so the kept tree no longer binds, is refused by DuckDB's
binder, naming the step; a widening retype that binds is applied (see the
rulings).
Built-in steps keep calling their C++ `to_apply` at apply: no user code, one
answer for one set of values. `learn` binds the whole apply statement (never
runs it), so a chain that learns can apply, and a `to_apply` that raises with
the real values fails `learn`, not `apply`.

### Declarations checked against what a step makes

(#126 G3, G4.) When a dynamic user's step's outputs become known, at the
point they are bound, their types are compared with `creates`, what it wrote
back with `keeps_inputs`, and its copies with `copies_inputs`. A lie is
refused, naming the step, its position and the column ("declares
keeps_inputs = True, but wrote the column 'v' back as DOUBLE, not INTEGER").
A built-in step's lie is sqlearn's bug: the tests turn on a check
(`compose::check_built_ins`, on in every test suite) that raises it; in a
release build the old path re-learns the step, correct at the cost of one
run, and never shows the user an error.

### A step's method may not run sqlearn

(#126 G6.) A step's `to_learn`, `to_apply`, `after_learn` or attribute read
that calls `learn`, `apply`, `sq.read`, `set_config`, `_reset_session` or a
query on the run's connection, on the run's own thread, is refused before it
touches the connection: "a step's method may not run sqlearn, or a query on
its connection, while sqlearn runs it." The query is caught by
duckdb-python's own `engine::CallbackScope`, which links on Windows (proven
at `57964a02`). Another thread waits for the run lock, now a plain mutex.

### A failed learn changes no step

Any learn that fails or is refused, at any point, leaves every step of the
chain as it was: the step's previous `.learned`, or none. Values already set
are put back past the step's own `__setattr__` (the generic attribute set),
and the original error is raised unchanged, a `KeyboardInterrupt` included.

### The same step object twice

(#126 G1.) A chain holding one step object at two places is refused before
anything runs: "The same step object (standard) is at positions 1 and 3 of
the chain." The Fix says `copy.copy(step)`; at apply it says to copy before
learning and learn again, since a copy made after learning carries the first
place's values.

### The inspection's identity

(#126 G2.) A remembered answer is keyed by the step's class and an identity
of its settings built only from plain values, by exact class: None, bool,
int, float, str, bytes, Decimal, dates, times and timedeltas, tuples, lists,
dicts and frozensets of them, and sqlearn's own `Selector`. A setting of any
other kind (a function, a numpy scalar, a subclass, an `sq.agg` aggregate or
an expression, whose `repr` is not canonical) gives the step no identity: it
is inspected on each use. So is a step whose `__init__` takes `*args` or
`**kwargs`, or a setting whose `repr` raises.

### Created columns keep the names they learned

(#128, closed by `47fb2041` and `03079535`.) A step's created output keeps
the name it got at learn, matched by what it stands for (`<column>_<label>`),
never numbered again against the data to apply. Data reaching the step at
apply that holds a column of such a name is refused: "the data to apply holds
'city_oslo', a column onehot (step 1) creates." A column a step writes back
under its own name (a scaler, an imputer without `keep`) is not created, and
is never refused: applying `scale.standard('x')` to its own output applies it
again, as asked. A step never learned names its outputs by the naming rule,
as a learned one would. ADR 0035 is amended to say so.

### A name written in a selector must match

A column name written in `cols=` (alone, in a list, or inside `|`, `&`, `-`
and `~` of a selector) must match a column of the data: exactly, or by
DuckDB's case-insensitive rule when exactly one column matches. No match:
refused with the missing-column message naming the step. A name matching two
columns by case alone is refused as ambiguous, never picked, even when
excluded. Only type selectors (`sq.cols.numeric()`) may match nothing. A name
excluded (the right of `-`, under `~`) may be absent, silently; a double `~`
writes the name in again. This changes G1's semantics, in
which a written name that matched nothing was dropped (ADR 0099 amended).
`sq.cols(...)` resolved on its own still matches silently; the rule is the
steps'.

### An aggregate in `to_apply` is refused

A `to_apply` output holding an aggregate (found by DuckDB's catalogue, a
window, subquery or lambda skipped) is refused: "step (step 2) returns an
aggregate from its to_apply(), max(), which would collapse the rows to one."
It is a learn in disguise and a silent change of row count. A window
function stays allowed.

### The diagnosis

The normal path runs only what it must; the diagnosis runs only after a
failure (ADR 0075). Its reruns are each one of the chain's own statements
cut short, and interrupts (`core::Stop`, DuckDB's `InterruptException`) and
`std::bad_alloc` pass through it; a diagnosis interrupted is abandoned. It
reads DuckDB's error type and extra info, never its text.

- **A step's own method raised** (`to_learn`, `to_apply`, `after_learn`, an
  attribute read): a `StepError` naming the step and position, "failed in its
  to_apply() with ValueError: <first line>", the original exception its
  `__cause__`.
- **A statement DuckDB refuses or that fails while running**
  (`compose::first_failing`): the input is read alone first, only the
  columns the failed run reads (so an unrelated broken column does not hide
  the step's error); if it fails the
  error is the data's, a `SqlearnError` naming no step ("the data fails while
  it is read, before any step."; at bind, "the data cannot be read: DuckDB
  refuses its query, before any step."). Then the chain is rebuilt one step
  longer at a time, each prefix's probe reading only what that step adds,
  until one fails: "{s} (step {p}) builds SQL that DuckDB refuses." or
  "fails while running.", Why "DuckDB says: <first line>", Fix about
  `to_learn` and `to_apply` suiting the columns or the values.
- **A built-in step failing** is sqlearn's bug, an `InternalError`: "{s}
  (step {p}) is a built-in step ({call}) and it failed: <DuckDB's first
  line>", Why "this is sqlearn's bug, not a mistake in your pipeline.", Fix
  the one report line with the call, the input's column names and types, and
  the versions of sqlearn, DuckDB and Python, never the data or its learned
  values. But a built-in step failing while running with an error of the
  data's family (CONVERSION, INVALID_INPUT, OUT_OF_RANGE, DIVIDE_BY_ZERO,
  DECIMAL, OBJECT_SIZE) is the user's data not suiting the step: a
  `StepError`.
- **An error no step can cause** (IO, PERMISSION, NETWORK, HTTP, CONNECTION,
  TRANSACTION, RESOURCE_IN_USE, DATA_CORRUPTION, FATAL, OUT_OF_MEMORY,
  INTERRUPT) starts no diagnosis and reaches the user as DuckDB gave it.
- **A lazy relation `apply` hands back** stays lazy: a failure while the user
  reads it is DuckDB's own, unchanged. Only what sqlearn runs itself (a
  learn, a file written, a frame or array handed over) is diagnosed.
- **A failure not reproduced** by the reruns, or a rerun out of memory,
  re-raises the original error unchanged.

### Depth and the stack

DuckDB binds a chain's stages one within the other, by recursion on the
calling thread, and its expression binder counts levels against
`max_expression_depth`. Past either, DuckDB refuses (unnamed) or the process
overflows its stack. ADR 0065 allows no crash, ADR 0098 no limit of
sqlearn's own, so the bound is DuckDB's, measured and enforced before DuckDB
meets it:

- **The depth** of each stage is counted as DuckDB's binder counts it
  (`depth_of`): one more than the deepest stage it reads, a union's branches and
  subqueries reading earlier stages included; each stage's expression depth as
  DuckDB counts it (5 levels of its own plus the nodes, a lambda's node and each
  parameter reference a level).
- **`learn` refuses** at the step where the chain reaches
  `max_expression_depth` (ADR 0098's message, the Fix `SET
  max_expression_depth = <twice the depth>` on a connection passed to
  `sq.set_config(connection=...)`), or passes what the calling thread's
  stack binds: "takes the chain deeper than this thread's stack can bind: N
  levels, where about M fit in the K KiB left", the Fix a larger stack
  (`threading.stack_size`) or the chain split before that step. `apply`
  checks again on its own thread. A single stage holding an expression as
  deep as `max_expression_depth`, as DuckDB's expression binder counts it,
  is refused the same way (`refuse_expression_past_limit`): "{s} (step {p})
  writes an expression deeper than DuckDB's max_expression_depth", the Fix
  the setting at twice the levels on a passed connection.
- **The constants** (`engine/src/compose/compose.hpp`, with the table of
  measurements): 7 KiB a level and a 512 KiB reserve in release, 28 KiB and
  2 MiB under AddressSanitizer (found by the compiler's own feature test).
  Each is the largest cost a level measured over long chains, on any place
  and build, times about 1.5 (Windows arm64's 4,506 B; AddressSanitizer's
  18,944 B), and every total measured is under its bound. A thread of 1 MiB
  binds about 68 levels in release (`compose::small_stack_levels`). The
  floor: a thread of a stack under about 570 KiB refuses every chain (the
  512 KiB reserve and 7 KiB for each of a lone scaler's 8 levels), and a
  thread of 1 MiB learns about 10 scalers in a row, each about 7 levels
  (measured on macOS: the 11th refused at 78 levels).
- **A lazy relation deeper** than a 1 MiB thread binds warns once (ADR
  0046): "the relation apply hands back is N levels deep: a thread of a 1 MiB
  stack (a program's main thread on Windows) that reads it may overflow its
  stack in DuckDB's binder", with a Fix line (read it on the thread that
  made it, pass `out=`, or split the chain).
- **The safety net for a lowered setting.** When DuckDB refuses to bind a
  statement sqlearn built while `max_expression_depth` is below DuckDB's
  default, the statement is bound again at the default on a thread of a
  64 MiB stack of its own. Only when it binds there is the refusal the
  setting's (what/Why/Fix and DuckDB's first line); otherwise it is the
  step's, or DuckDB's own failure raised as it came.

These are bounds of DuckDB's making, removed with #132's real fix (a chain
that does not pile depth across steps), which is high priority.

### A real Ctrl-C

(Closes #130.) A learn and an apply that sqlearn runs (a file written, a
frame handed over) watch SIGINT on Python's main thread while Python's own
handler is its default: a C-level handler, chained to the one before it and
put back on every way out (`PyOS_setsig` on Windows, whose C runtime is
static), marks a flag and interrupts the run's connection. A run that then
fails, whatever DuckDB's error says, raises `KeyboardInterrupt`, with no
diagnosis and every step unchanged. A stop is checked before each statement
and each hand-over. A user's own SIGINT handler, SIGINT ignored, or another
thread is left to Python. Measured: a `KeyboardInterrupt` about 0.1 s after
the signal, where before it came only when DuckDB's statement ended.

### Out of memory

A learn or apply that runs out of memory raises ADR 0078's `SqlearnError`,
the old `_out_of_memory` and `applying_out_of_memory` word for word but for
the what/Why/Fix form: what "DuckDB ran out of memory while learning
{where}." (the step, the steps learning in the failed run, or "a step"), or
"while applying the steps."; Why the median's sort with its benchmark page
when a step learning sorts (a pass whose reason is "the exact quantiles'
sort", no text read), else "DuckDB's memory_limit is too small for what the
step learns."; then the Parquet row groups' sentence when it applies; Fix
more memory (`sq.set_config(memory=...)` or `SET memory_limit` on a passed
connection), fewer threads (left out at one thread), smaller row groups,
`approx=True` for the median (only when a step learning in the failed run
asks for an exact median by its own settings,
`step::Step::learns_exact_median`); then "DuckDB
says: <first line>". The old `_diagnose.py` is deleted (ADR 0073).

## Departures from the old Python

From spec §5 and the index plan; each Tomas's to overrule.

- **The names** (ADR 0102): `learn`, `apply`, `learned`, `to_learn`,
  `to_apply`, `after_learn`; `sq.out_parquet` and the class `sq.Output` gone
  (`sq.out.parquet`, `csv`, `json`); the hook `learned(values)` renamed;
  `Learned` no longer public.
- **The old messages in the what/Why/Fix form** (no rows, all missing,
  infinity), their text kept where the case still exists.
- **`suffix` without `keep`, and an empty `suffix`, refused**; the old Python
  ignored them.
- **Two input columns of exactly one name refused.**
- **A subclass of a built-in step refused when made**, and its inherited
  `to_apply` and `after_learn` refuse (users extending built-in steps is
  #120).
- **`keep` refused unless a bool** (`numpy.bool_` accepted, as
  scikit-learn), and so is `indicator`.
- **The scaler's `feature_range` computed in doubles**: integers past 2^53
  compared as doubles, an integer too large for a double a `SqlearnError`,
  not `OverflowError`; the scaler's bound overflows near 1e200 as
  scikit-learn's does.
- **The imputer** takes a numpy integer as a constant, prints `value=NULL`
  for `sq.fn.const(None)`, takes `value` by keyword only, prints
  `sq.impute()` when set back to `"median"`, and one message gained a `Why:`
  line; the shortcuts take `indicator=`.
- **A relation whose columns differ only in case comes back renamed** by
  DuckDB (`Age`, `age_1`), #119, until fixed.
- **Kept, though odd**: the messages say "sq.scale got …"; a scaler with
  neither centre nor spread learns nothing; an ENUM's mode tie goes to its
  declared order.
- **An empty first line of a Python exception** stays empty ("with
  ValueError: ."), where the old `_first_line` put the type name.
- **The applying out-of-memory text** is the old `applying_out_of_memory`'s;
  one fix alone is written as itself, not ", or x" (the old `_joined`'s bug).
- **The alone refusal names its position**: "clip (step 1) has not learned
  yet.", consistent with a chain's.

## The rulings, by theme

Each: what, why, the cost if wrong. Tomas's to overrule, every one.

### Names and the public API

- **Four new public names: `sqlearn.Impute`, `OneHot`, `Scale` and
  `Selector`**, in `__all__` and `tests/public_api.txt`. Why: the public
  signatures name these types, and pickling finds a step by its module, so
  they must resolve under `sqlearn`, never `sqlearn._steps` or
  `sqlearn._native`. Cost: four public names to keep.
- **The quantile and mode refusals say "of N arguments"** for a quantile or
  mode given DISTINCT, FILTER or ORDER BY, not only for a wrong count. Why:
  one message for every shape `sq.agg` does not build. Cost: wording only; a
  user who wrote DISTINCT reads about arguments.

### The compositor and the constants

- **One sort for every quantile of a stage, with a second small window** over
  the per-tag tally (a running sum, one row a tag), not one window. Why: the
  sort's values are numbered by one window alone; the tally is tiny. Cost:
  none measured.
- **A deep nested constant costs about 3 times its work when its depth
  doubles**, bounded in the test at 6 times. Why: DuckDB's own `FromValue`
  and `ToString` look at a level's whole type or text (250 levels 0.12 s,
  against G2's 7.4 s). Cost: a constant thousands of levels deep is slow to
  print.
- **A file output does not check that its text reads back.** Why: it never
  uses the text; it runs the tree inside `COPY`. Cost: none found.
- **The chain's scaled outputs are bounded at 16 units of 2⁻⁵²** on values of
  spread near 1 in the chain's validation against scikit-learn's `Pipeline`.
  Why: three steps' rounding adds up. Cost: a looser bound than a step
  alone's 2 ULPs, so a regression smaller than it goes unseen.
- **Only the preprocessing runner writes the validation results.** Why:
  `gram.results.json` changes every run and has nothing of G3's. Cost: none
  found.

### The planner and the runs

- **A chain's run count is `feed_run + 1`**: it counts the run its output is
  read in, so a dynamic step alone counts 2, a static one 1, a lone step
  found dynamic at learn 3 (its relearn costs a statement and a run). Why:
  runs count the statements that run. Cost: the count reads one higher than
  "learning runs".
- **A static step writing a column leaves its type unknown** to the planner
  unless it returns the column unchanged. Why: its output's type is
  DuckDB's to bind. Cost: a later type selector waits, one run at most.
- **The relearn runs under the next run's number**, and the steps learned
  before the step found dynamic keep the attempt's run number; passes a
  mismatch discarded stay in the report. Why: runs and passes count what
  ran. Cost: a step's learn run may name the earlier attempt, though its
  values stand.
- **An empty chain is no refusal**: it learns nothing (no statement) and
  applies its input unchanged; its report counts 1 run. Why: as any chain of
  steps learning nothing. Cost: an empty list passed by mistake is not
  flagged.
- **Learning one step of a learned chain alone** does not learn again the
  steps after it. Why: no chain object exists to know them. Cost: the later
  steps apply values learned from the step's old output.
- **A dynamic step over no columns** plans its apply in run 1 while its
  output, of no column, is fed in run 0 (count 1). Why: the planner's rule,
  the feed the latest run any column is ready in. Cost: none found; the
  oddity is only in the report.

### The inspection and the levels

- **"Read a learned value" means any learned name read** by `to_apply`, not
  only Python logic on it. Why: SQL-building and a Python branch on the same
  value cannot be told apart without instrumenting DuckDB's expression
  objects. Cost: nearly every user's static step pays the stronger test once
  per class and settings (3 to 9 calls, no query). See the questions.
- **The repeat repeats the references**, at once when the first answer raised
  or read, else after the constants' answer when it differs. Why: a counter
  alternating by call is caught at once; references are the cheapest set.
  Cost: a step nondeterministic only under constants is caught later, at
  learn.
- **A raise on one call and not the other is nondeterminism, refused; two
  raises are one answer, dynamic.** Why: a raise is an answer like any
  other. Cost: a step failing intermittently for an outside reason (a flaky
  resource) is refused instead of left to raise.
- **`to_learn` failing, or aggregates DuckDB will not bind, end the levels**
  before any `to_apply` call: dynamic, or for a declared step, unchecked;
  learning raises the failure. Why: there is no learned type to make
  constants of. Since the binding is over every column reaching the step,
  only aggregates that also fail when the chain learns are left. Cost: a
  nondeterministic step whose aggregates do not bind is not refused at
  inspection.
- **No extra call at learn for nondeterminism** of steps planned static or
  undeclared. Why: the freeze leaves apply no second answer to drift to, and
  a call per column per learn buys little. Cost: #134 (below).
- **The extremes per type** as listed above; dates, times, INTERVAL, UUID,
  BOOLEAN and nested types get NULL only; "a huge value" is the type's
  largest finite value (`MaximumValue`), not +inf, not its smallest. An
  extreme set changes every slot its type allows at once, the others keeping
  their typed constants. Why: one call an extreme, and these are the values
  branches such as `if std == 0`, `isnan`, `if not text` test. Cost: a
  branch on a type's smallest value, a date extreme, `False`, or on one value
  extreme while another is ordinary is caught only at learning, on real
  values.
- **The extremes see the text and tree of what `to_apply` builds, and
  `.value` only where a constant crosses to Python as a literal**: NaN
  crosses as a cast, the infinities as written SQL, the zeros of HUGEINT,
  UHUGEINT, DECIMAL and FLOAT as casts, none with `.value` (pinned by an
  `ASSUMPTION` test). Why: that is how the bridge hands such constants over,
  and learn and apply cross the same way, so no answer is wrong. Cost: a
  static step branching on `.value` of an infinite or NaN learned value is
  decided on the real value only where learn's check sees a difference.
- **A step that learns nothing is asked once**, plus the repeat when it reads
  or raises; declared static and learning nothing, it is not asked at all.
  Why: no learned value can change its answer. Cost: such a step branching
  on something else entirely is missed, as before.
- **An undeclared step returning a mapping or pairs stays dynamic** even when
  both answers agree. Why: the planner types an undeclared step's labelled
  outputs only from `creates`. Cost: one extra run for such a step.
- **A LIST learned value's typed stand-in is an empty list**, so a static
  step reading a learned LIST in practice plans dynamic. Why: static steps
  already get LIST values as Python lists. Cost: one extra run for steps
  learning lists; the answer is unchanged.
- **A declared static step that raises on a stand-in is left unchecked** and
  not remembered. Why: a failure on a stand-in is no proven lie; learning
  raises it. Cost: the check repeats at each planning of such a step.
- **The G5 refusal names the first learned value whose constant alone
  changes the answer**, else the first learned name. Why: comparing trees
  cannot tell which value was read. Cost: for a step of several values, the
  message may name another value than the one that lies.
- **The declared-static, declared-dynamic and undeclared answers are
  remembered under separate keys** in the session's memory. Why: an
  undeclared "dynamic" (for a mapping) means something else than a checked
  declaration. Cost: none found.
- **`step::Nondeterministic` is its own exception**, turned into a
  `StepError` with the position by whoever placed the step. Why: the
  inspection does not know the position. Cost: none found; a caller missing
  the catch would show an internal error.
- **The stand-ins' column name depends on the step's place**: alone, the real
  name; later in a chain, `x`. Why: a later step's real column is not known
  at planning. Cost: a step branching on `str(x)` is inspected differently by
  where it stands; no wrong answer seen.
- **The inspection lets `core::Error` through.** Why: a bug of sqlearn's must
  never read as "dynamic". Cost: an internal error where a step was silently
  counted dynamic before.
- **An inspection started before `_reset_session` stores nothing** into the
  new session (a session generation checked before the store). Why: a stale
  answer must not reach a new session. Cost: none found.
- **An instance attribute overrides the class's declaration**; `static` and
  `dynamic` both true, by class and instance together, is "both", refused.
  Why: a setting may decide the kind (ADR 0074). Cost: none found.

### The inspection's identity

- **The type is part of a setting's identity**: 1, True and 1.0 are three
  identities. Why: a step may behave differently on each. Cost: extra
  inspections only.
- **−0.0 and 0.0 are two identities; every NaN is one.** Why: a step may
  divide by its setting, and NaN settings behave alike. Cost: extra
  inspections only; a wrong split repeats one.
- **No identity for numpy scalars, sets, subclasses (IntEnum, namedtuple),
  datetimes with a tzinfo other than `datetime.timezone`, aggregates and
  expressions.** Why: their `repr` is no promise. Cost: a step holding one is
  inspected on every use.
- **A dict keeps its insertion order in its identity; a frozenset of plain
  leaves is sorted, one holding containers keeps its iteration order.** Why:
  sorting containers has no total order. Cost: a missed cache hit at worst.
- **A container met twice (shared or cyclic) is a back-reference** to its
  first place, walked with an explicit stack (ADR 0098). Cost: equal values
  shared differently get two identities, extra inspections only.
- **A step whose `__init__` takes `*args` or `**kwargs`, or a setting whose
  `repr` raises, has no identity.** Why: such a setting was left out of the
  identity and two steps of one class shared a kind (a bug, `3a212699`).
  Cost: such steps are inspected on every use. Every NaN setting, and a 1 MB
  text, is one identity.

### The freeze and learning

- **A step's output is fixed at learn time.** Why: apply then runs no user
  code, and learn and apply cannot disagree. Cost: a step meant to read state
  at apply (today's date, a global) must be learned again to change; a
  `to_apply` that raises with the real values fails `learn`, not `apply`.
- **One real-values call per step per column**, used three times; a static
  step's check compares the run's own reference answer, rebased to the
  inspection's references, not a fresh call. Why: a step drifting between
  calls cannot pass on an answer no step learned on. Cost: none found.
- **A declared step whose check call raised is refused at learn** with its
  own error; an undeclared one stays dynamic and relearns. Why: a fresh call
  could answer otherwise than the one later steps learned on. Cost: one more
  run for the undeclared step.
- **A step that learns nothing is frozen too once learned**, on the columns
  it was applied to; one never learned still calls `to_apply` at apply
  (`ASSUMPTION`). Why: otherwise apply would still run user code. Cost: such
  a step learned on `a` no longer touches a new column `b` at apply.
- **The freeze makes the one real-values call for a column learning never
  asked** (a dynamic step no later run walks). Why: it is that column's
  first and only call with the real values. Cost: none found.
- **A kept answer survives across runs by column name**, though the column
  may reach the step from another stage. Why: the step's `to_apply` sees only
  the name and the learned values. Cost: a step branching on anything else
  is out of contract.
- **A widening retype the kept tree binds to is applied, not refused**
  (`ASSUMPTION`). Why: the tree is never decided again and DuckDB's binder
  decides. Cost: an INTEGER-learned step applied to DOUBLE data gives
  DuckDB's widened answer.
- **A kept tree is found by column case-insensitively.** Why: as DuckDB
  finds a column. Cost: none found.
- **`copy.copy` of a learned step shares its frozen trees**; `copy.deepcopy`
  and `pickle` of a learned step raise `TypeError`, as before. Why: the trees
  are immutable; saving is G11's. Cost: none found.
- **`learn` binds the whole apply statement once** (never runs it), also for
  a chain of built-in steps alone, for the created names. Why: a chain that
  learns must apply. Cost: about 0.5 ms on a 3-step learn, nothing
  measurable at 50 steps; a stage that does not bind fails `learn`.
- **`to_learn` returning `{}` on every column** learns nothing on each column
  read and applies to them. Why: this was a bug, the step applied to nothing
  (`df2b65d4`). Cost: none found.
- **Every column a step reads keeps an entry when learned.** Why: a column
  that learned nothing was never applied. Cost: a dict imputer's constant
  column shows an empty row in `.learned`; see the questions.
- **`after_learn` runs last step first, after every step's data refusals
  were checked in the chain's order** (`check_learned`, the built-in steps'
  "every value is missing" and infinity). Why: as Part 2 built the telling,
  and the first step whose data is refused is the one to name (the final
  review). Cost: a later user step's refusal in `after_learn` leaves no
  earlier step told; an earlier one's finds later ones told; no step is
  told before a built-in step's data refusal.
- **An interrupt pending before `learn` fails that learn once.** Why:
  DuckDB's lookup transaction would otherwise clear it silently. Cost: a
  stale Ctrl-C fails the next learn.
- **`learn` reads its input unkeyed** (`read(..., keyed=False)`); G2's
  refusals and warnings kept. Why: G3 computes no data key; G5 does. Cost:
  none until G5.
- **The `to_learn` calls, pinned**: the first learn in a session, 1 for the
  inspection (first column), 1 a column for the learned types and 1 a column
  for the run; learned again, 2 a column; documented in `sq.Step`'s Notes.
  Why: the contract makes them. Cost: a `to_learn` with side effects sees
  each call.
- **Settings changed during `to_learn` take effect at the next learn.** Why:
  the settings are read once a wrap. Cost: none found.
- **The imputer's check of its own settings moved out of its constructor**
  into the chain's settings check, so the refusal names its position. Cost:
  a C++ caller building an `Impute` outside `learn` and `apply` gets no early
  refusal.

### Declarations

- **A lying declaration is refused** even where re-learning would have given
  the right answer one run later. Why: a declaration is the user's word the
  planner should be able to trust. Cost: a user whose declaration was a near
  miss (a DECIMAL width) gets an error instead of a slower, correct learn.
- **Types compared as parsed `LogicalType`s**, never text: `INT`, `integer`
  and `int4` are INTEGER; DECIMAL widths and nested types must match exactly.
  Why: a looser compare lets through a lie a later selector can see. Cost: a
  near-miss type is refused.
- **Over-declaration is refused too** (`keeps_inputs = True` with a column
  not written back, `copies_inputs = True` with no copy). Why: a lie either
  way. Cost: harmless over-declarations, which cost only a run, are now
  errors.
- **`keeps_inputs` unset is no statement**: a column written back counts as
  created and is checked against `creates`; `copies_inputs` is checked only
  with `keep`, `keeps_inputs` only without it; copies matched by type, one a
  read column. Why: refusing would break every undeclared in-place dynamic
  step, and the planner reads them so. Cost: none known.
- **Only steps the planner made dynamic are checked**, and only when a later
  step reads them (a lie no step reads: `ASSUMPTION`). Why: nothing learns on
  an unread lie. Cost: such a lie goes unnoticed, harmlessly.
- **A C++ step may state the type it writes a kept or copied column back as**
  (`kept_type`: the imputer writes numeric fills as DOUBLE). A Python step
  cannot: its `keeps_inputs` and `copies_inputs` mean the same type. Why: the
  imputer's numeric fills were found refused as lies. Cost: a Python step
  writing back a retyped column must leave `keeps_inputs` unset.
- **A built-in step's lie is a bug caught by tests, never an error for the
  user.** Why: the user cannot fix it. Cost: a built-in lie no test exercises
  costs a user a hidden run.
- **A declaration is read by its truth** (Python's `if`): None is no
  declaration; `static` false declares dynamic; `dynamic` false declares
  nothing. Why: as ADR 0075's "not static means dynamic". Cost: a value such
  as `"no"` reads as true.
- **A declaration, `to_learn`, `to_apply`, `default_name` and the learned
  values are read as `getattr(step, name, None)`**: AttributeError means
  absent, any other error refuses the step naming the attribute ("Raising.
  static raised ValueError when read"), an interrupt stops as raised; a
  `default_name` read error passes through unchanged. Why: nanobind's
  default swallowed every error, interrupts included (a bug). Cost: a step
  whose property raises by design is refused.
- **Declarations are read once a wrap; `apply` uses the kind learned; with
  two bases, Python's MRO decides.** Why: one answer for one learn. Cost:
  none found.
- **A static step's `creates` is parsed** and an invalid one refused, though
  the planner ignores it; `keeps_inputs` and `copies_inputs` on a static step
  are ignored. Why: a broken declaration is refused wherever it sits. Cost:
  none found.
- **A mixin defining `learn` is refused** after `sq.Step` in the MRO. Why: as
  the guard of ADR 0102, every class in the MRO checked. Cost: none found.

### Columns and names

- **Case matching is ASCII-lowercase**, as DuckDB's identifier compare. Cost:
  names in another alphabet differing by case alone are refused as missing.
- **The case rule covers a step's `inputs` names, the learned-values lookup,
  the apply-time learned-column check and a written name in `cols=`.** Why:
  `cols=["age"]` on `Age` must not apply to nothing silently. Cost: a
  pipeline relying on a name silently matching nothing now refuses
  (intended).
- **A chain of steps that learn nothing is refused at `apply`** for a missing
  name, not at `chain_learn`. Why: such steps are not walked at learn. Cost:
  the user finds the refusal one call later.
- **A clash at apply is judged output by output** against learn's, never
  when the number of outputs differs; outputs learn did not make are
  numbered past every name. Why: matching by position refused correct,
  reordered data. Cost: a changed number of outputs is not compared.
- **Boolean category labels are `True` and `False`**; TIMESTAMPTZ, FLOAT and
  BLOB categories keep DuckDB's text; `''` is named `x_`; categories `a`,
  `A`, `a_2` are named `x_A`, `x_a_2`, `x_a_2_2` (ADR 0035). Why: Python's
  spelling for booleans, DuckDB's text for the rest, the naming rule for
  clashes. Cost: names differ from scikit-learn's (`x_True`, not `x_1`).
- **A step's name for a kept output is its `default_name()`**, `"step"` for
  `sq.Step`. Why: one name a step. Cost: two `sq.Step`s with `keep` name
  outputs alike, numbered by the naming rule.
- **`cols` selecting nothing by type is no refusal; a name twice is one
  column; an empty group waited for is no refusal; an extra column at apply
  passes through; a new category gets no column.** Why: as scikit-learn and
  ADR 0020. Cost: a selector that matches nothing by mistake is silent.
- **A step never calling `sq.Step.__init__`** reads as `cols=None`,
  `keep=False`, `suffix=None`. Why: the defaults. Cost: none found.
- **What a step learned lives on the step**: it applies after
  `_reset_session`; a reset from another thread does not wait for a run,
  which ends on the connection it began on, with the right values. Why: the
  step owns its values. Cost: none found.

### `to_learn` and `to_apply` answers

- **A learned value that is a Python value is refused**, not wrapped as a
  constant; a learned name equal to a Python attribute of `Learned`
  (`__class__`) is learned, but `learned.<name>` reads Python's attribute.
  Why: a constant learns nothing from the data; Python's attributes win on
  attribute access. Cost: such a name is read by `learned["<column>"]` only.
- **What `to_learn` and `to_apply` return is read as the step's**: a lone
  surrogate in a name, an expression past `max_expression_depth`, a mapping
  whose iteration raises, an expression nested past Python's recursion limit
  are each a `StepError` naming the step. Why: each was a bare error naming
  no step (a bug, `bbb840dc`). Cost: none found.
- **`to_apply`'s `*` expands in place; `{}` drops the column** (refused when
  nothing is left); a window reads DuckDB's row order; `random()` in
  `to_apply` draws on each read of a lazy relation, while `random()` and
  `now()` in `to_learn` are learned once. Why: DuckDB's own meaning. Cost: a
  lazy relation with `random()` gives other values on each read.
- **Order-dependent aggregates (`first`, `list`) are pinned as
  order-dependent** (#116). Why: order-free keys are #116's. Cost: their
  learned values follow DuckDB's row order.
- **An exception's message is kept whole** (1 MB included); every
  BaseException that is no Exception, and MemoryError, stops as raised. Why:
  the user's own error, unchanged. Cost: a very long message.
- **Python steps hide no learned value**: a name with a leading underscore
  reads back. Why: hidden values are built-in steps' (`infinite`). Cost:
  none found.
- **A step answering by identity** (`hash()` of an expression) is refused as
  nondeterministic: the previous call's arguments are held until the next
  call. Why: the allocator reused their memory and identity hashes agreed by
  chance (a bug, `3e6588b6`). Cost: one call's arguments kept alive a little
  longer.

### Re-entry and threads

- **A nested query the step catches and swallows is not refused**
  (`ASSUMPTION`). Why: duckdb-python refused it before it ran, so nothing
  happened. Cost: the run succeeds where a stricter rule would refuse.
- **`get_config` is allowed inside a run**; `_connection()`, the memory
  seams, `set_config` and `_reset_session` are refused. Why: the first only
  reads; the others reach or change what the run uses. Cost: none found.
- **A `ResourceInUseException` raised from a step's method while the run's
  connection is marked is read as a nested query**, by type only. Cost: one
  from another busy connection of the user's is misnamed.
- **A refusal from a step's code outside its three methods** (its name,
  declarations, an attribute read), and one from wrapping the steps at learn,
  is generic, without the step's name. Why: the method is unknown there.
  Cost: the user finds the step from the traceback.
- **A thread a step starts and joins that calls sqlearn hangs**, waiting for
  the run lock the step's thread holds; likewise a Python UDF calling
  sqlearn on a DuckDB worker thread. Why: the run lock is per process, and
  only the same thread is refused. Cost: a deadlock the user's own code
  makes.
- **One process-wide lock serialises sqlearn's runs.** Why: the session's one
  connection refuses two threads at once. Cost: no parallel learns in one
  process; revisit in G5.
- **"A failed learn changes no step" restores only `.learned`**, past the
  step's own `__setattr__`. Why: sqlearn owns only that. Cost: a step keeping
  its own copy elsewhere is not told of the put-back, and its own side
  effects are not undone.

### The diagnosis

- **`first_failing` takes a callback** giving each step's statements. Why:
  one driver serves learn and apply. Cost: an interface rename only.
- **A prefix's probe reads only what the step adds** (its learn stage, its
  data stage through `max(hash(...))`); the input is read first, only the
  columns the failed run reads. Why: a step is blamed for its own stages, one
  row comes back, and the input's own failure is never blamed on a step.
  Cost: a step whose data stage fails on a column no later step reads is
  still named (its output does fail on the data).
- **Binding is `ClientContext::BindStatement`, running `Connection::Query`**,
  giving "builds SQL that DuckDB refuses" and "fails while running". Cost:
  wording only.
- **Why is "DuckDB says: <first line>" for every refusal.** Why: one form.
  Cost: DuckDB's "Did you mean …" hint line is no longer shown.
- **Frames and arrays handed over are diagnosed**, matched by Python
  exception type (`duckdb.Error` but not `InterruptException` or
  `OutOfMemoryException`). Why: sqlearn runs them itself. Cost: none found.
- **DuckDB's interrupt mark is cleared after a tree statement fails.** Why:
  DuckDB's own text path does; leaving it made the next learn raise a
  spurious interrupt (a bug). Cost: a Ctrl-C landing between the failure and
  the clear is lost (a tiny window; the SIGINT watcher's own flag covers a
  real signal).
- **An undeclared step's own bug in `to_apply` on references surfaces one
  call later.** Why: a raise on references is the inspection's dynamic
  signal and cannot be told from a bug; the call with values then names the
  step with its cause. Cost: none new.
- **The data family** is CONVERSION, INVALID_INPUT, OUT_OF_RANGE,
  DIVIDE_BY_ZERO, DECIMAL, OBJECT_SIZE, each raised by a value while running;
  MISMATCH_TYPE and INVALID_TYPE are left out, decided while binding,
  sqlearn's to get right. Its Fix is one wording for learn and apply. Cost: a
  bug of sqlearn's that shows as one of these while running reads as the
  user's data.
- **Kept diagnosable on purpose**: MISSING_EXTENSION and AUTOLOAD (a step may
  call a function of an extension not loaded) and INTERNAL (a step's SQL can
  trigger DuckDB's bug). IO is never a step's. Cost: a step whose `to_apply`
  reads a missing file is not named, and gets DuckDB's error.
- **Every other case a built-in step reaches DuckDB with is sqlearn's bug**,
  a missing column and a bind refusal included. Why: a missing column is
  refused before the chain is built. Cost: a user's mistake that slips past
  the earlier refusals reads as a bug report.
- **The report's columns** are the step's input columns as `name TYPE`,
  "none" when it has none; an ENUM anywhere in a type prints as its top
  kind. Why: an ENUM's values are the data's. Cost: a report less precise
  for ENUM columns.
- **sqlearn's version reaches the report** through the private
  `_native.set_report_version`, set by `sqlearn/__init__.py` once
  `__version__` exists. Why: the report is built in C++ without Python.
  Cost: importing `sqlearn._native` without `sqlearn` reports "unknown".
- **`Step::call()` defaults to the step's name**; the bindings give a C++
  step its `repr`'s call, read lazily with the GIL taken. Why: the `repr`
  needs Python. Cost: a C++ step used outside the bindings reports only its
  name.
- **Every "please report" copy is one `core::report_line()`** (15, not the
  plan's three). Cost: none (texts unchanged).
- **The imputer's refusal of `suffix` with `keep`, an indicator and no value
  names its step and position**, and says the literal `impute` in its what
  (the plan's text). Cost: a user sees "impute has …" beside `.step ==
  "indicator"`.
- **A `COPY` refused at bind with no step named** gets a Fix not about the
  folder; one failing while running gets its own Fix, chosen by the error's
  family. Cost: an error type DuckDB uses differently gives a slightly wrong
  sentence, never a wrong action.
- **The diagnosis's reruns call a user's `to_learn` and `to_apply` again**,
  and rebuild the apply chain once a prefix. Why: that is how the failing
  step is found, only after a failure. Cost: a step with side effects sees
  extra calls; the rebuild is quadratic in the steps, on the failure path
  only.
- **`apply_chain` refuses in learn's order** (a step declaring both kinds
  named first, then the rest). Why: learn and apply should name the same
  fault. Cost: none found.
- **A built-in step's data refusals are checked in the chain's order**,
  once the learn statement returns and before any step is told: of two steps
  learning in one run that both refuse what they learned, the first is named,
  with the fault of the data itself (`[sq.scale.standard('x')] * 3` over
  `x = (1.0, inf, 3.0)` names step 1, "it contains infinity", not step 3's
  "every value is missing", which only the first scaler's output caused).
  Why: the later step sees only what the earlier one made of the data, so
  its symptom can be false of the user's data (the final review). Cost: a
  chain may still name a later step's refusal before an earlier one's where
  the two are of different kinds: every step's methods are asked before the
  first statement reads the data, and a user's `after_learn` runs last step
  first. A user sees one fault while an earlier step's waits for the next
  run. A step with two faults of its own may be named for either, the same
  type. The refusals are checked once, after every run, so a later run's
  step meeting an earlier run's refused values (a dynamic step's `to_apply`
  given infinity, a user's SQL failing on it) may be named first (#139).
- **The metamorphic properties hold a refused base only to "the changed
  chain refuses too"**, not at the same position. Why: which fault a chain
  names first moves with insertions and renames, by the ruling above. Cost:
  a refusal moved to another genuine fault is not caught.
- **A built-in step's data refusals** ("every value is missing", infinity)
  name step and position by `StepError`'s attributes, the old text kept.
  Cost: none found.

### Depth, stack and interrupts

- **A refusal from sqlearn's own count, not a thread of a big stack.** Why:
  `apply` hands back a lazy relation duckdb-python binds again on whichever
  thread reads it, which no thread of sqlearn's covers; making the chain
  shallow (#132) needs statements split apart, a copy of the data (ADR
  0074). Cost: chains past the bound are refused until #132.
- **The calling thread's stack is the bound at learn and apply**, not a fixed
  1 MiB. Why: a fixed bound cut capacity eightfold on places with 8 MiB
  stacks. Cost: a chain learned on a big thread and read lazily on a small
  one is warned of, not refused (#132's residual).
- **The stack constants from long-range slopes times about 1.5, totals
  checked.** Why: DuckDB's fixed cost grows fastest over a short chain, slows
  down, then grows again more slowly than at first, so a slope of two short
  lengths measures the fixed cost. Cost: a
  deep read on a small thread nearer the edge than measured.
- **AddressSanitizer's own pair**, by the compiler's feature test, not a
  flag; Windows' module binds with the release pair. Why: a pair covering
  both would refuse a 1 MiB thread's chain at a handful of levels in
  release. Cost: a sanitized build the test misses would use the release
  pair.
- **The warning's threshold is the bound's own answer on a 1 MiB thread**
  less a 32 KiB empirical margin for its guard page and first frames. Why: it
  is never more generous than the refusal. Cost: a 1 MiB reader spending more
  before the check sees the warning a level late.
- **The safety net rebinds at the default on a 64 MiB thread**, its stack
  reserved, not committed, on Windows, and painted once on macOS and Linux,
  on the failure path only; when no such thread can be made the statement is
  blamed as refused; a failure while running is never the setting's; the
  setting is restored as it was. Why: the rebind itself crashed a 1 MiB
  thread with nested macros. Cost: 64 MiB of address space touched once,
  after a failure; DuckDB's macros are deeper than counted, left to the net
  (#137).
- **`read_by` refuses an unknown node kind** (`core::Error`) instead of
  skipping it. Why: a DuckDB bump adding one must be seen, not undercounted.
  Cost: an internal error after such a bump until the walk learns it.
- **The SIGINT watcher on Windows goes through Python's C runtime**
  (`PyOS_setsig`; sqlearn's static runtime differs from Python's); a stop
  asked outside a watched run is ignored. Why: the C runtime's own `signal`
  never reached the run; a stale stop failed a later unwatched run. Cost: a
  Ctrl-C between runs is Python's alone.

### Out of memory

- **Spilling is turned off in the tests by `SET temp_directory = ''`.** Why:
  `max_temp_directory_size = '0B'` still makes DuckDB create `.tmp` in the
  working folder, an IO error in Bazel's sandbox. Cost: none known.
- **The row groups weigh every column of the files**, as the old code did.
  Why: no column list is read. Cost: a hint may show for columns the step
  does not read.
- **The hint's files are those DuckDB's readers read locally**
  (`session::resolve`), one `parquet_metadata` over all of them; any failure
  gives no hint. Why: no text read. Cost: a mixed Parquet and CSV input, or a
  remote Parquet file, gets no hint.
- **A frame hand-over running out of memory is "applying"**, as the old
  pipeline's fetch said. Cost: it may be the input's own query, and the user
  may read it as the steps'.
- **`approx=True` is offered only when a step learning in the failed run
  asks for an exact median by its own settings**
  (`step::Step::learns_exact_median`), not for an IQR's or a quantile's
  sort, which take no `approx` (the final review; the old message offered it
  whenever a sort was learning). Cost: a user's own Python step calling
  `sq.agg.median` gets no hint, though `approx=True` there would help.
- **Out of memory is never diagnosed**: no reruns after it. Why: a rerun
  would run out of memory again. Cost: none found.

### Mull, the mutation testing

- **Scope**: `src/compose` whole, `src/select`, `src/step`, `src/steps`
  (`//engine:mutate_steps_test`); the bindings stay out, built only into the
  release module Python loads, which Mull cannot mutate; survivors that
  Python tests alone kill get C++ tests, never a "Python kills it" reason.
  Cost: the bindings' step code has no mutation evidence.
- **The sanitized DuckDB is reused** for the mutate build. Why: no third
  DuckDB compile. Cost: ASan's runtime in the programs, the container
  overflow check off.
- **`--timeout` bounds only Mull's warm-up.** Cost: none found.
- **No kept reason rests on a small count, size, index or depth** (ADR 0098):
  each was reached with a test past it or reworded size-free. Cost: none.
- **The whole run**: 2,046 mutants, 1,874 killed, 172 kept, each with its
  reason in `engine/mull.yml` (#138); about 8½ hours under load, its timeout
  now 12 hours; not a row of the full tier, run by hand. Cost: a change can
  leave a survivor until someone runs it.

## Known cases: silent, slow or unsolved

Each has its issue and a test pinning today's behaviour.

- **#129: `isinstance` or `is None` on a static step's learned value** is
  answered by the expression, silently (a dict key too): Python's
  `isinstance` and `is` cannot be intercepted, and a static step gets
  expressions by contract. Tomas's to rule.
- **#133: a `KeyboardInterrupt` raised by hand** (no signal) inside a user's
  Python function DuckDB runs becomes duckdb-python's InvalidInput error
  (`ThrowUnlessReturnNull`), refused as the step failing while running. Not
  fixable without editing the submodule; the upstream change is proposed on
  the issue. A real Ctrl-C works (above).
- **#134: a step nondeterministic only on its real values** (declared
  dynamic, or undeclared and found dynamic by raising on both stand-ins) is
  frozen at its first real answer, not refused; learn and apply agree. Only
  the first input column is asked. A second real-values call per column
  would catch it, at a call per column per learn.
- **#137: nested DuckDB macros** in a user's expression crash a 1 MiB thread
  even at the default `max_expression_depth`: DuckDB binds a macro's
  expansion past anything sqlearn counts; plain DuckDB crashes the same way.
- **#132's residual**: a very deep lazy relation read on a thread of a
  smaller stack than the one that made it can still overflow DuckDB's binder
  (the warning above says so). High priority.
- **#127: learning over many columns is quadratic in DuckDB's binder**
  (`BindAggregate` compares every aggregate with every other): 1,000
  columns 3.3 s, 4,000 43 s.
- **#131: a long chain of dependent static steps is super-linear** in
  DuckDB's optimiser (`ProjectionPullup`): 250 steps 35.5 s.
- **#135: `test_contract_lies` exited −1 with an empty log once** on Windows
  arm64, not reproduced in 30 runs alone nor in 10 runs of the whole
  library's tests; watched in the final runs.
- **#136: the mutate, lsan and coverage rows fail to build** `raw/lapack.cpp`
  and `blas.cpp` under the locked LLVM with Xcode 27.3's SDK, older than G3.
- **Later groups' gaps**: a JSON `->` with a bare column is read as a lambda
  and never pointed; the planner types a filled column as its input's type
  (G6, when a selector tells integers from floats); `sq.encode` is not
  callable (G6); the learned kind and the frozen trees do not survive
  `sq.save` and `sq.load` (G11).

## Questions for Tomas

The calls the agents would not make alone. Each waits on his word; until
then, today's behaviour stands.

1. **The dict imputer's constant column in `.learned`**: an imputer given
   `value={"city": "x"}` keeps an empty row for `city`, and
   `.learned["city"]` says "impute learns nothing.". Keep the row, word it,
   or leave it out?
2. **The inspections' memory is unbounded**: keyed by class and settings,
   with three kinds of key (undeclared, declared static, declared dynamic);
   100,000 classes took about 30 s to inspect, and 20,000 about 6.6 MB of
   memory. Bound it at
   4096, the least recently used dropped, as #115's memory of signs?
3. **#122: the quantiles' gather grows with the square** of the quantiles a
   stage asks (inherited from the old Python). Fix it now or when a step asks
   many quantiles?
4. **#124: DuckDB copies the input when a run reads it twice** (the `source`
   stage). A measurement decides whether to restructure; it needs his
   go-ahead (ADR 0072).
5. **Mull's whole run takes about 8½ hours.** Shard it, narrow the default
   scope to what a change touches, or keep it whole and by hand?
6. **Doubt is broad**: nearly every static user's step reads a learned value,
   so nearly every one pays the stronger test (3 to 9 calls once per class
   and settings). Narrow it, for example to a value read but absent from the
   answer's tree?
7. **#134**: pay a second real-values call per column at learn to refuse a
   step nondeterministic only on its real values, or keep it frozen at its
   first answer?
8. **#129**: is a static step's `isinstance` or `is None` on a learned value
   acceptable as documented, or should such steps be told to declare
   themselves dynamic in a warning?
9. **A built-in step's `InternalError` quotes DuckDB's first line**, which may
   hold a value of the data. The data family (where values appear) is the
   user's `StepError` and so excluded, so in practice none leaks; keep the
   line, or keep only DuckDB's error type?

## Consequences

- G3 is built: `sq.Step`, `sq.scale.standard`, `sq.impute` with its
  shortcuts, `sq.encode.onehot`, `sq.out`, each validated against
  scikit-learn, the chain impute, scale, one-hot against its `Pipeline`. The
  old `_diagnose.py`, `_step.py` and `_compose.py` are deleted from
  `old_python/` (ADR 0073).
- A user's step can no longer give a silent wrong answer by lying about its
  kind or its declarations, by changing after `learn`, by being placed twice,
  or by sharing a remembered kind through a misleading `repr`: each is
  refused or applied as learned. The cases left silent are listed above with
  their issues.
- `apply` runs no user code, so a learned user's step applies in a thread,
  a process or a later session (G11) without its Python changing the answer.
- The contract's tests (#126): the catalogue's groups A to H in
  `tests/library/test_contract_*.py`, the grammar fuzzer (200 examples by
  change, derandomized; 1,500 in the full tier) and five metamorphic
  properties, each held to #126's rule; a clean mode of valid steps reaching
  the step-by-step comparison in at least 80% of chains (97% measured).
- A user's static step pays up to 9 `to_apply` calls once per class and
  settings in a session, and 2 a column a learn; a step with no identity
  pays its level on every use.
- The depth and stack bounds are DuckDB's, measured on five builds; a DuckDB
  bump that changes the binder's recursion needs them measured again
  (`test_contract_chains.py`, `test_runs.cpp` and `test_apply.cpp` print the
  numbers on each place).
- ADRs 0035, 0074, 0075, 0078, 0098 and 0099 carry notes pointing here; the
  glossary gains **Step**, **Learned values**, **Stage**, **Compositor**,
  **Planner**, **Stand-in**, **Doubt**, **Nondeterministic step**,
  **Depth** and **Diagnosis**.
