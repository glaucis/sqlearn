---
type: spec
tags: [native-engine, phase4, steps, compositor, planner, api, cpp]
summary: "Design spec for Phase 4 group G3 of the native C++ engine: the step contract, the compositor and the planner on DuckDB's own trees, steps usable alone, learned values under .learned, the API's naming rules, and the first three steps (scale.standard, impute, encode.onehot)."
related: [docs/specs/native-engine.md, docs/architecture/engine-inventory.md, docs/adr/0074-how-a-pipeline-learns.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/adr/0078-how-aggregates-learn.md, docs/adr/0013-learn-apply-train-predict.md, docs/adr/0003-scikit-learn-style-api.md, docs/adr/0100-g2-the-session-and-inputs.md, tests/public_api.txt, GLOSSARY.md, HANDOFF.md]
qmd: {metadata: {type: spec, tags: [native-engine, phase4, steps, compositor, planner, api, cpp], archived: false}}
mdindex: [qmd=85db13]
---
# Native engine, Phase 4, G3: steps, the compositor and the planner

Status: approved by Tomas (2026-12-17: "yes i approve"); designed with him on
2026-12-17. Built (Parts 1 to 4, 2026-12-17 to 2026-12-21) and archived: the
decisions as built are ADR 0103.
Issue [#82](https://github.com/glaucis/sqlearn/issues/82). The third group of
Phase 4 of the [native engine spec](../native-engine.md) (§4), as the
[inventory](../../architecture/engine-inventory.md) orders the groups.

## 1. Why

Phase 4 rewrites the library in C++, one group at a time, designed for C++ and
not translated (ADR 0070, 0073). G1 gave the expressions and names, G2 the
session and the inputs. G3 is the core that turns steps into SQL: what a step
says it learns and how it is applied (the step contract), the one place that
writes a run's SQL (the compositor), how many runs a chain of steps needs (the
planner), what a failure says (the diagnosis), and what `apply` hands back (the
output kinds). It brings three steps of G6 with it, one of each kind, so the
compositor has something to compose and a whole chain can be validated when G3
merges (the inventory, item 3).

G3 is also where sqlearn's step API first becomes public, so its names were
designed with Tomas from the user's side first (§4.1). His words (2026-12-17):

- "yes lets do g3".
- Steps usable alone: "i want to have easiest API for users, flexible and
  etc."; then, on the step working alone with `learn` and `apply` and
  `sq.Pipeline` in G5: "i believe it makes sense".
- The verbs' meaning: "learn - we learn values like mean and etc needed for
  apply; apply = apply learned values."
- Learned values without underscores, the names inside a step, the guard, and
  the rules page with its check: "i like it", "yes i like it all".
- How the SQL is built: "i believe a" (DuckDB's own trees, §3).

## 2. Goals, non-goals, anti-goals

**Goals**

- G3's six old modules (`_step.py`, `_compose.py`, `_plan.py`, `_diagnose.py`,
  `_output.py`, `out.py`, 4,128 lines in `old_python/src/sqlearn/`) replaced by
  C++ with thin bindings, their logic in C++ alone (ADR 0070).
- **A step works alone**, on any input G2 reads:
  `sq.scale.standard(["age"]).learn(t).apply(t)` (§4.1).
- **Learned values under `.learned`**, no trailing underscores anywhere (§4.1).
- **A user's own step stays writable in Python**, with `to_learn` and
  `to_apply` (§4.2), at the speed of a built-in one once composed.
- **The compositor builds DuckDB's own statement trees** from G1's expression
  trees; no SQL text is joined or searched (§4.3).
- **The planner counts runs and passes and says why each is needed**
  (ADR 0074; #100's seam) (§4.4).
- **Three steps**: `sq.scale.standard`, `sq.impute` (all its values and
  shortcuts), `sq.encode.onehot`, each validated against scikit-learn, and the
  chain impute, scale, one-hot validated whole (ADR 0016, ADR 0074's
  consequence) (§4.6).
- **Every output form DuckDB gives** through `out=` (ADR 0023, ADR 0100) (§4.5).
- **The API's naming rules written down and enforced** by a check (§4.7).

**Non-goals**

- **No `sq.Pipeline`**: it comes in G5 with the learning store and the model
  hand-overs (G4). G3 builds the machine that runs a chain of steps; a step
  alone is a chain of one, and the validation and tests run longer chains
  through a private seam (§3, §4.4).
- **No learning store**: every `learn` in G3 computes. G2's data key (and
  #115's signs) are not computed in G3; G5 computes and compares them.
- **No other step**: the rest of `preprocessing/` is G6; `sq.scale`'s general
  form (`sq.scale(method=...)`) and its other methods are G6's.
- **No target steps, cross-fitting, whole-row steps or Gram steps**: their
  parts of the contract (`uses_target`, `cross_fits`, `to_apply_row`, the Gram
  hooks) come with the groups whose steps need them (G6, G7). G3's contract is
  shaped so they add to it without changing it (§4.2).
- **No faster median**: the exact median's sort is ported as SQL first
  (§4.3). A kernel for it is a later piece, after a benchmark on Tomas's word
  (ADR 0072; the inventory's `median` row).
- **No rewriting of aggregates** into `sqlearn_*` kernels (#99) and no
  algebra across steps (#100): G3 keeps the seam, one place that renders an
  aggregate.
- **No JIT or AOT compilation of the apply pass**: an idea, #118.

**Anti-goals** (a failure even if it runs)

- **A wrong "static"**: a step treated as static whose SQL needs a learned
  value gives wrong SQL. Whatever cannot be proved static is dynamic
  (ADR 0074, 0075).
- **A learned value written as text that does not read back** as the same
  value and type (G2's finding: a nested `TINYINT` constant) (§4.3).
- **SQL found by searching text**: markers, aggregates and stages are found by
  walking trees.
- **One name meaning two things**: a setting and a learned value under one
  name, or `learn` meaning both "read data" and "describe a column" (§4.1).
- **A copy of the data between steps**: a run is one query; `apply` is lazy.
- **A limit of sqlearn's own on what a user builds**: chains, columns and
  nesting walked with an explicit stack, never by recursion (ADR 0098).
- **Logic left in Python**: the bindings convert and call a user's Python
  methods; they decide nothing.

## 3. Approaches

**What a user can run when G3 merges.** Three were put to Tomas:

| | What | Trade-off |
|---|---|---|
| A. A private runner only | Tests and validation run chains through a hidden seam | Smallest; users can do nothing with the steps until G5 |
| B. `sq.Pipeline` without the store | Users run whole pipelines after G3 | The pipeline also needs the store (G5) and the hand-overs (G4), so G5 would rewrite it |
| **C. A step works alone** (chosen, with the private runner beneath) | `step.learn(t).apply(t)`, as scikit-learn's transformers fit alone | Easiest to learn; small, since a step alone is a chain of one; its one cost, the name clash, is removed by §4.1 |

The end state is both: every step works alone, and `sq.Pipeline` chains them
(G5), on the same machine. Before G5 a user can already chain steps by hand,
`scaler.learn(imputer.apply(t))`, since `apply`'s lazy relation is an input
G2 reads; DuckDB runs it as one query, with no copy.

**How the C++ writes a run's SQL.** Three ways were weighed; Tomas chose A:

| | How | Trade-off |
|---|---|---|
| **A. DuckDB's own trees** (chosen) | The compositor builds DuckDB's statement tree (a `SelectStatement` with its CTE map, each stage a `SelectNode`) from G1's expression trees; the learn query runs as a tree (`Connection::Query(unique_ptr<SQLStatement>)`), never as text; the apply query becomes text once, at the end, because duckdb-python makes the user's lazy relation from text (`con.sql`, as G2's inputs do) | Markers, levels and aggregates are found by walking the tree; nothing is joined as strings or parsed twice in C++; the same choice as G1 ("A then"). Its cost: the text at the end must read back as the same query (§4.3) |
| B. Text throughout | C++ joins SQL text, as the old Python did | One path, easy to read; brings back the old fragility (quoting, markers found by regex) |
| C. DuckDB's relation objects chained | One relation per step over the last | ADR 0074 recorded its cost doubling with each step: ruled out |

Neither A nor B is faster where it shows: parsing costs milliseconds, and
DuckDB binds, plans, optimises and runs the same plan either way. A is chosen
for safety.

## 4. Decisions

### 4.1 The API a user sees

Two kinds of user (Tomas: "i like it"):

- **Someone using steps**: three words, `learn`, `apply`, `learned`.
- **Someone writing a step**: also `to_learn` and `to_apply`, once, when
  making it.

```python
import sqlearn as sq

scaler = sq.scale.standard(["age", "income"])
scaler.learn("customers")  # one query computes the values; returns the step
scaler.learned  # prints a table of what it learned
scaler.learned.center  # {'age': 41.2, 'income': 52300.0}
scaler.learned["age"].center  # 41.2
out = scaler.apply("customers")  # lazy DuckDB relation; out= for other forms
```

| Word | Meaning | Where |
|---|---|---|
| `learn` | the action: compute the values from data | `step.learn(data)`; `pipe.learn` in G5 |
| `apply` | the action: use the values on data | `step.apply(data, out=None)` |
| `learned` | the result: the values themselves | `step.learned`; `to_apply(self, x, learned)` |
| `to_learn`, `to_apply` | what to learn, how to apply it, inside a step of the user's own | `class Clip(sq.Step)`, `sq.Step(to_learn=..., to_apply=...)` |

- **`learn(data)`** reads any input G2 reads, runs the learn query, and
  returns the step itself, so calls chain. Learning again replaces what was
  learned.
- **`apply(data, out=None)`** builds the apply query with the learned values
  written in, and returns DuckDB's lazy relation, or the form `out=` names
  (§4.5). Before `learn`, it is refused: `Why: the step has not learned yet.
  Fix: <name>.learn(data) first.`
- **A step that learns nothing applies straight away** (Tomas, 2026-12-17: "if
  step has nothing to learn it can go straight to apply"): no `to_learn`, so
  `apply` needs no `learn` first, and its `.learned` is empty and prints that
  it learns nothing. The rule is the same for a chain, and so for G5's
  pipeline: `learn` is needed when any step in it has something to learn; a
  step that learns nothing is a plain data stage in the learn query, costing
  no pass, and the steps after it learn from its output.
- **Columns a step does not touch pass through unchanged**, in their order, as
  before. A column the step learned on and the data to apply lacks is refused,
  naming it.
- **`.learned`** is one object, seen from inside and outside: inside a step,
  `to_apply` reads `learned.center` for one column; outside,
  `step.learned["age"]` is that same object for the column `age`, and
  `step.learned.center` gathers one value over every column, as a dict keyed by
  column. Attribute access on it lists only learned names (an editor's
  completion shows nothing else); it has no public method a learned name could
  hide. Read before `learn`, it is refused with the same `Fix:` as `apply`.
  Values come back as Python values: floats, ints, strs, lists; a zoned
  timestamp in UTC, as the old Python gave it. On a step that learns nothing
  it is empty, not refused.
- **Settings stay on the step under their own names** (`scaler.center` is the
  setting, never the learned value), so a setting and a learned value may
  share a name, as the old scaler's `center` and the imputer's `value` do.
- **Printing a step** shows its settings, and once it has learned, the table
  of `.learned`.
- **No `learn_apply`** (scikit-learn's `fit_transform`):
  `step.learn(t).apply(t)` is one line, and fewer names are easier to learn.
- **This departs from scikit-learn's convention** of learned attributes ending
  in `_` (ADR 0003, ADR 0013), so it gets its own ADR (§5). No `center_`
  aliases: two ways to say one thing are what confuse.

### 4.2 The step contract

The contract of ADR 0075, with its methods renamed so `learn` and `apply` mean
the actions on data:

```python
class Clip(sq.Step):
    def to_learn(self, x):  # x is a column, not data
        return {"low": sq.agg.quantile(x, q=0.01), "high": sq.agg.quantile(x, q=0.99)}

    def to_apply(self, x, learned):  # builds an expression
        return sq.fn.least(sq.fn.greatest(x, learned.low), learned.high)


Clip(["age"]).learn("customers").apply("customers")

clip = sq.Step(to_learn=lambda x: {...}, to_apply=lambda x, learned: ...)
```

- **`to_learn(self, x)`** returns a mapping of learned name to an aggregate
  expression over `x`, once a column (ADR 0075). Aggregates may nest at any
  depth (ADR 0078's levels).
- **`to_apply(self, x, learned)`** returns one expression (it replaces the
  column), a mapping `{label: expression}` (new columns `<column>_<label>`,
  `""` the column itself), or a sequence of `(label, expression)` pairs
  (ADR 0075, ADR 0035). A `to_apply` taking one argument ignores `learned`, as
  the old callable form did.
- **Inside `to_apply`, a learned value is an expression, not a number** (the
  agent's call, from the builder check): a reference to its learn stage while
  a chain learns, a constant once known, a placeholder while inspected. So a
  user's step builds SQL with it (`x - learned.mean`); one that needs the real
  value (`if learned.std == 0`, a loop over `learned.categories`) cannot be
  built from a reference, which is what makes it dynamic (ADR 0074, 0075). A
  dynamic step's `to_apply` is called only with real values, and there a list
  (one-hot's categories) is a real list. Outside, `step.learned` always gives
  Python values (§4.1).
  **Amended 2026-12-18 (G3 Part 3's ruling):** once learned, a dynamic
  Python step's `to_apply` gets its learned values as Python values, in one
  call; a static step's gets exact-typed constant expressions. The step's
  learned kind is recorded at `learn` and used at `apply`, so an undeclared
  step inspected static that learning finds dynamic on another column is
  applied as it learned (ADR 0075's amendment).
  **Amended 2026-12-18 (#126, Tomas's item: frozen at learn):** a user's
  Python step's `to_apply` is called during `learn`, once a column, with the
  real values (as values for a dynamic step, as exact-typed constants for a
  static one), and the expressions it gave are kept with what it learned.
  `apply` builds from the kept trees and calls no code of the user's: a step
  changed after `learn` (a global, its own setting, the clock) applies what
  it learned, and a column retyped or missing at `apply` is refused by the
  binding, naming the step; a kept tree is never decided again. A step that
  learns nothing is frozen too once learned, on the columns it was applied
  to; one never learned still calls `to_apply` at `apply`. sqlearn's own
  steps keep calling their C++ `to_apply` at `apply`. A step's output is
  fixed at learn time (a ruling for ADR 0103).
- **Refusals of learned values happen at `learn`** (ADR 0030; scikit-learn
  refuses at fit too): after the learn query, a built-in step checks its
  values in C++ (infinity, an all-missing column), so `learn` fails, not a
  later `apply`; a user's step checks in `after_learn`. `learn` builds the
  apply query's stages only to freeze a user's step's answers (bound, never
  run), so a `to_apply` that raises with the real values fails `learn`.
- **The rest of the contract keeps its meaning**: `cols` (a selector, a name or
  a list; none means every column reaching the step, ADR 0074), `keep`,
  `suffix`; the declarations `static`, `dynamic`, `creates`, `keeps_inputs`,
  `copies_inputs`, per instance where a setting decides them (ADR 0074,
  0075); `default_name()`; settings read from the constructor's parameters.
- **The hook called once after learning** (ADR 0075, the old `learned(values)`)
  is renamed **`after_learn(self, learned)`**, since `learned` is now the
  values' name. The agent's call.
- **The guard** (Tomas: "i like it"): a subclass of `sq.Step` defining `learn`
  or `apply` is refused when the class is made, not when it runs:

  ```
  StepError: Clip defines learn, which reads data and is sqlearn's own.
  Why: inside a step, what to learn is to_learn, and how to apply it is to_apply.
  Fix: rename learn to to_learn.
  ```

- **Static or dynamic** (ADR 0074, 0075): a declaration is trusted; declaring
  both is refused; an undeclared user's step is inspected once per class and
  settings in a session, by calling its `to_apply` with two sets of
  placeholders: references to its learned values' slots in the learn stage, then
  constants of the types its aggregates bind to (#126 G7, amended 2026-12-18).
  One expression back, the same tree under both once the references are read as
  the constants, is static; a mapping, pairs, different trees, or anything
  raised is dynamic. A user's declared static step is checked by the same two
  sets once per class and settings, and refused when they differ (#126 G5). On
  doubt (`to_apply` raised, read a learned value, or answered the two sets
  otherwise), the stronger test follows, declared or not: the references are
  asked again, and a different answer (or a raise once only) is refused as no
  deterministic code, naming the step; then, when the two sets agreed, each
  extreme constant the learned types take (NULL; 0 and the largest finite value
  of a number; NaN and both infinities of a FLOAT or DOUBLE; the empty text of a
  VARCHAR or BLOB), which exposes a branch on the expression's text or tree, and
  on a constant's `.value` only where it reaches Python as a literal (NaN
  crosses as a cast, the infinities as written SQL, and the zeros of HUGEINT,
  UHUGEINT, DECIMAL and FLOAT as casts, none with `.value`), a different answer
  or a raise making the step dynamic (declared static, a different answer is
  refused naming the value; a raise is left to learning). The extra calls happen
  once per class and settings, then are remembered (#126, amended 2026-12-18).
  Once a step planned static learns, the same comparison runs on every column it
  read with its real values: a difference makes it dynamic, learned again with
  every step after it, or, declared static, refused. How the placeholders are
  made in C++ and handed to Python is the builder's.
- **Built-in steps are C++**, implementing the same contract through a C++
  interface; a Python step reaches the compositor through the bindings, which
  call its methods and bridge its expressions as G1 does (the native engine
  spec, "the one seam to Python steps"). Its expressions cross once per step
  and column built, never per row.
- **Later groups add to the contract** (`uses_target` and `cross_fits` in G6,
  `to_apply_row` and its row values in G6, the Gram hooks in G7) without
  changing its parts; their names follow §4.7's rules.

### 4.3 The compositor

The one place SQL is built (ADR 0015) and the one place an aggregate is
rendered (#99's seam: a step asks for a mean and the compositor writes
`favg`, or `sqlearn_avg` once it exists).

- **A run is one statement.** For a chain of steps over an input:

  ```sql
  -- learn: one statement, one row back with every learned value
  WITH source AS (FROM customers),
       l1 AS MATERIALIZED (SELECT <median of age> AS v0 FROM source),
       s1 AS (SELECT CASE WHEN ... THEN l1.v0 ELSE age END AS age, city FROM source, l1),
       l2 AS MATERIALIZED (SELECT favg(age) AS v0, <std of age> AS v1 FROM s1),
       s2 AS (SELECT (age - l2.v0) / l2.v1 AS age, city FROM s1, l2),
       l3 AS MATERIALIZED (SELECT ... AS v0 FROM s2)
  SELECT count(*) ..., l1.v0, l2.v0, l2.v1, l3.v0 FROM l1, l2, l3;

  -- apply: learned values written in, handed back lazily
  SELECT (CASE WHEN ... THEN 38.0 ELSE age END - 41.2) / 12.7 AS age,
         (city = 'Oslo')::INTEGER AS city_Oslo, ...
  FROM customers;
  ```

  The shape is the old Python's (ADR 0074): a data stage a step, a one-row learn
  stage `MATERIALIZED` for each step learning in the run, cross-joined into its
  data stage; the learn statement returns one row; the apply query inlines the
  values as constants. Stage names carry the step's name and position, so a
  failure is located (§4.4.1). Whether the C++ keeps exactly this shape where
  DuckDB's tree allows a better one (fewer stages, a stage read only where
  needed, issue #41's lesson) is the builder's, under the anti-goals and the
  validation.
- **Built as DuckDB's trees** (§3, A). G1's expression trees go into DuckDB's
  `SelectNode`s and CTE map; the learn query runs as a tree; the apply query
  is printed once by DuckDB's own `ToString` and handed to duckdb-python's
  `sql`.
- **Learned values written in read back**: each is a constant with an
  explicit cast to its learned type, and a test proves, for every type a step
  learns (every DuckDB type a mode or a category can have, nested ones
  included), that the printed apply query binds to the same column types as
  the tree. A constant that cannot be written so that it reads back is passed
  as a prepared statement's parameter instead, or refused with a `Fix:`; the
  builder chooses, the test decides. G2's finding (a nested `TINYINT` leaf
  whose text does not read back) is this test's first case.
- **Markers and levels by walking the tree** (ADR 0078): G1's markers
  (`__sqlearn_quantile`, `__sqlearn_mode`, `__sqlearn_std`, `__sqlearn_var`)
  are `FunctionExpression` nodes, found by walking the learned expressions
  with an explicit stack; an aggregate is recognised by DuckDB's own catalogue
  (its function type), not by a list of sqlearn's. Levels, the shared passes
  of a level, the two compensated passes of the standard deviation and the
  variance, `min = max` giving exactly 0, missing values left out: as
  ADR 0078 states them.
- **The exact quantiles' sort, ported as SQL first**: every quantile of a
  learn stage shares one sort (one window over tagged values, no partitions),
  as ADR 0078 and the old `_quantile_ctes` explain why; `approx=True` gives
  DuckDB's `approx_quantile`. The mode as the old Python's (a tie goes to the
  smallest value). No benchmark is run for G3 (ADR 0072); the inventory's
  measurement stands as the reason a kernel may come later.
- **Mean** as `favg` (ADR 0078, ADR 0099's note on its overflow).
- **The GIL is released** while DuckDB runs a learn query, as G2's hashing
  does; no `agg::Aggregate` or other Python-holding value is dropped while a
  C++ lock is held that a thread holding the GIL may wait for (G2's note "For
  G3's spec").

### 4.4 The planner

ADR 0074's rules, on a graph of columns:

- Each step goes in the earliest run its own inputs allow; a run splits only
  where a dynamic step's learned values decide columns a later step reads, or
  the output needs them. A step with no columns depends on every step before
  it. `keeps_inputs`, `copies_inputs` and `creates` as ADR 0075 states them.
- **It counts passes as well as runs, and says why each is needed** (#100):
  a pass is one read of the data inside a run (a level beyond the first, the
  standard deviation's second pass, a sort). Its report is a value the tests
  assert (ADR 0074's consequence: runs asserted for every combination) and the
  diagnosis can quote; whether it becomes public (an `explain` of a step or a
  pipeline) is G5's.
- **A step alone** is a chain of one: one run unless it is dynamic and the
  apply needs its columns, which `apply` builds after `learn` anyway.
- **The private chain runner**: `learn` and `apply` of a list of steps,
  through the planner and the compositor, reached from Python by a private
  binding the tests and validation use; `sq.Pipeline` in G5 is built on it.
- The planner and the compositor share one naming of generated columns
  (ADR 0035); the old Python computed it twice and had to keep both in step.
- Rebinding the chain after each step (the old Python's quadratic `_bind`) is
  replaced by the planner's column graph; a schema is bound once a run.

#### 4.4.1 The diagnosis

ADR 0075's rules, unchanged in meaning: the normal path does only what it
must; after a failure, the failing step is located (from DuckDB's error and
the stage names, or from the step whose method raised while building) and
reported: a user's step as a `StepError` with its name, position, what went
wrong, why, and a `Fix:` (a declared static step re-inspected to name the
learned value it needed); a built-in step as an `InternalError` with what
reproduces it. Running out of memory while learning is ADR 0078's message
(the median's sort blamed only when a sort is learning in the failed query,
and `approx=True` offered only when a step learning there asks for an exact
median by its own settings: a user's own Python step calling `sq.agg.median`
gets no hint; the memory and thread fixes; the Parquet row-group hint).
`InternalError` reads the version from the bindings.

### 4.5 Output

`apply(data, out=None)` hands back what DuckDB gives (ADR 0023, ADR 0100):

- **`None`**: the session's default (`sq.set_config(out=...)`, G2), itself
  the lazy DuckDB relation unless set;
- **`"pandas"`, `"polars"`, `"numpy"`** (a dict of arrays), **`"arrow"`**:
  converted by DuckDB, refused with a `Fix:` when the library is missing;
- **a file**: `sq.out.parquet(path)`, `sq.out.csv(path)` (with a header),
  `sq.out.json(path)` (one object a line), written by DuckDB's `COPY`,
  streaming, returning the path.

The old names `sq.out_parquet` and the class `sq.Output` are not brought back:
`sq.out.parquet` is the one spelling (§4.7's rule of groups). Whether DuckDB
writes other forms worth naming (another file format DuckDB's `COPY` writes)
is the builder's to list against DuckDB's own, under ADR 0100's rule.

### 4.6 The three steps

Each as the old Python's, settings, defaults, messages and docstrings kept
but for §4.1's names, and each validated against scikit-learn (ADR 0016),
its runner under `validation/sqlearn/preprocessing/` ported from
`old_python/validation/`:

- **`sq.scale.standard(*names, cols=, center=, spread=, feature_range=,
  keep=, suffix=)`**, static: learns `center` (the compensated mean), `scale`
  (the two-pass standard deviation, 1 for a constant column by scikit-learn's
  test) and `infinite`, kept to the step (its check alone reads it,
  `.learned` never shows it: Tomas's ruling, 2026-12-17); refuses infinity
  (ADR 0030) and an all-missing
  column; numeric columns by default, a non-numeric one chosen refused.
- **`sq.impute(*names, value=, indicator=, cols=, keep=, suffix=)`** with
  `.mean`, `.median(approx=)`, `.mode`, `.constant(v)`, `.indicator`: static,
  dynamic with `indicator=True` (`keeps_inputs`, `creates` INTEGER,
  `copies_inputs` with `keep` and a fill value); learns `value`, `infinite`,
  `missing`; NaN missing only in floating columns; the median exact unless
  `approx=True`.
- **`sq.encode.onehot(*names, cols=, keep=)`**, dynamic, `creates` INTEGER:
  learns `categories` (sorted, NULL apart, NaN a category) and `has_null`;
  unseen values give zeros (scikit-learn's `handle_unknown="ignore"`); names
  fixed when learned, clashes resolved by ADR 0035.
- **The whole chain** impute (median), scale, one-hot validated against
  scikit-learn's pipeline of the same three, with the runs and passes the
  planner reports asserted.

### 4.7 The API's naming rules

Tomas: "so later if we add more api names and etc, all would be following
same principles?"; "yes i like it all".

- **An ADR, "The API's names"** (§5), for today's decisions: `.learned` in
  place of the trailing underscore, `to_learn` and `to_apply`, `after_learn`,
  the guard. It amends ADR 0003 and ADR 0013.
- **A rules page, `docs/architecture/api.md`**: a checklist for anyone adding a
  public name, each rule linked to its ADR: one verb per action, only the four
  (`learn`, `apply`, `train`, `predict`, ADR 0013); settings on the object,
  learned values under `.learned`; no public name ending or starting in `_`;
  names in groups, `sq.<group>.<name>` (ADR 0034, 0039); errors and warnings
  with `Why:` and `Fix:` (ADR 0046); American spelling in names, British in
  prose (ADR 0010); generated columns named by ADR 0035; every public name or
  change recorded in `tests/public_api.txt` (ADR 0070).
- **A check that enforces them**: a test reading the public API (the same walk
  that writes `tests/public_api.txt`) fails on a rule broken: a public name
  ending in `_`, a public method on a step named as a verb outside the four, a
  step without `learned`, a name outside a group where the page says a group.
  Which rules a check can decide, and which stay on the page for a reviewer,
  is the builder's to state on the page itself.
- **The API reference** stays each public name's docstring as its page on the
  site, as G1's and G2's.

### 4.8 Tests and checks

- **Behaviour inside the library in C++** (the compositor's trees, the planner's
  graph, the marker walk, levels, the constants that read back), **behaviour
  through `sq.` in Python** (ADR 0070).
- **The planner's runs and passes** asserted for every combination ADR 0074
  lists: independent dynamic steps sharing a run, chains that force a split,
  steps reading everything, users' steps without declarations; a property test
  over generated chains (the old Python's planner as no oracle: it is not run,
  ADR 0073; the oracle is the rule itself, written once in the test).
- **Deliberately broken users' steps** (a wrong declaration, bad SQL, a missing
  column, `learn` defined) checked for their exact messages (ADR 0075).
- **Fuzzing** the compositor's tree walk with generated nested aggregates, as
  G1 fuzzed the naming rule.
- **Validation runners** for the three steps and the chain (§4.6), under
  `just validate local preprocessing`.
- **The naming check** (§4.7) beside `tests/public_api.txt`'s.
- Tests sized from their slowest place, with room (HANDOFF's trap of
  2026-12-17).

## 5. Records

- **ADR 0102, "The API's names"**: §4.1, §4.2's renames and guard, §4.7.
  Amends ADR 0003 and ADR 0013 (learned state no longer in attributes ending in
  `_`).
- **ADR 0103, G3's decisions**: the compositor on DuckDB's trees, constants
  that read back, the planner's passes, a step alone, the departures from the
  old Python (the names, `sq.out_*` and `sq.Output` gone, the hook renamed,
  `Learned` no longer public), each for Tomas to overrule.
- **ADRs 0074, 0075, 0078** amended where they name the old mechanics, and
  0075's method names.
- **The glossary**: **Step**, **Static step**, **Dynamic step**, **Run**,
  **Pass**, **Learned values**, **Stage**, **Compositor**, **Planner**, as the
  code uses them.
- **The inventory**: G3's rows done, their Python deleted from `old_python/`
  as each piece lands (ADR 0073).
- **`tests/public_api.txt`**: `sq.Step`, `sq.scale`, `sq.scale.standard`,
  `sq.impute` and its shortcuts, `sq.encode`, `sq.encode.onehot`, `sq.out` and
  its three names.

## 6. Parts

G3 is larger than G1 or G2 (4,128 old lines, plus 2,000 of the three steps),
so it is built in parts, each merged with `main` green, one plan each under an
index plan (the agent's call):

1. **The contract and a static step alone**: the names ADR, the rules page and
   its check; `sq.Step` with `to_learn` and `to_apply`, the guard,
   `.learned`, `learn` and `apply` on a step; the compositor's trees for a
   chain of static steps with plain aggregates, the standard deviation's two
   passes, the constants that read back; the output kinds and `sq.out`;
   `sq.scale.standard` and its validation.
2. **Quantiles, modes and levels**: the one sort, the mode, nested aggregates
   in levels; `sq.impute` without the indicator, and its validation.
3. **Dynamic steps and the planner**: inspection of undeclared steps, the
   column graph, runs and passes with their reasons, `keeps_inputs`,
   `copies_inputs`, `creates`; `sq.encode.onehot`, impute's indicator; the
   private chain runner; the whole chain's validation.
4. **The diagnosis and the close**: the failing step located and reported,
   out-of-memory messages; ADR 0103, the glossary, the inventory, the old
   Python deleted, this spec archived.

## 7. Left to the builder

- The C++ layout (`engine/src/step`, `compose`, `plan` or otherwise), the
  interface a C++ step implements, how a Python step is wrapped.
- Whether the compositor keeps the old stage shape exactly (§4.3).
- How placeholders are made for inspection, and how the inspection's answer
  is kept for the session.
- The type and printing of `.learned` in Python.
- Parameters or refusal for a constant that does not read back (§4.3).
- Which naming rules a check decides (§4.7).

## 8. Notes carried from G2's build

- Never drop an `agg::Aggregate` (or any value holding a Python object) while
  holding a C++ lock a thread holding the GIL may wait for; mind finalisation
  on Python 3.12 (`PyGILState_Ensure` from a non-main thread).
- A nested constant whose text does not read back is tried as a constant at
  every level, cubic in its depth (250 deep 7.4 s), bounded by the bridge's
  256-level cap on constants: the compositor's constants (§4.3) must not
  inherit that cost.
- `set_config(connection=…)` casts a type name unchecked (an `InternalError`
  for a lone surrogate, not a crash): fix it when G3 touches the session.
- Stream copies never ran on Windows (no pyarrow on Windows arm64): a learn
  over a stream is tested where pyarrow is.
