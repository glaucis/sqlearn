---
type: note
tags: [glossary, terminology, sqlearn, duckdb, pipeline, engine, steps]
summary: "Glossary defining sqlearn's domain terms such as steps, recipes, data keys, signs, the compositor, planner, inspection, and the native engine, as used in the code and docs."
mdindex: [type=edb465, tags=431b7c, summary=6de8ad, qmd=31d185]
qmd: {metadata: {type: note, tags: [glossary, terminology, sqlearn, duckdb, pipeline, engine, steps], archived: false}}
---
# Glossary

Terms of sqlearn's domain, in the sense the code and the docs use them.

- **Feature selector:** a step of `sq.select` (`variance`, `best`,
  `percentile`): it learns a score per column and keeps some columns, passing
  them through unchanged. `best` and `percentile` learn from the target but do
  not cross-fit.
  _Avoid_: selector (that means a column selector, `sq.cols`).
- **Recipe:** the part of a saved pipeline that says what to build: each
  step's class and settings, in order, and the model by its class and
  parameters. It holds no data and no learned value, and can be shared
  (`sq.save(pipe, path, learned=False)`).
- **Learned part:** the part of a saved pipeline that holds what its steps
  learned (each step's learned values, the columns and types `apply` needs)
  and the fingerprint of the data they came from. Absent from a recipe.
- **Data key:** what the engine's reading of an input gives to say whether data
  changed. Known first by a **sign**, a fact that costs no read of the data, and
  hashed only in doubt (ADR 0101, #115): a DuckDB table, view or relation by
  its database's **write count** (with its settings and variables), a local
  file or glob by every fact each match's file system keeps (real path, size,
  modification, change and birth times, identity and device), with its bytes'
  hash when it is **too fresh** and a Parquet file's footer digest. Whatever
  has no sign (a data frame, an array, Arrow, Polars, a stream, a remote file,
  a table of another kind of database) is keyed by its **content hash**, the
  row count and DuckDB's hash of each row with its row number, with the column
  names and types. The learning store files a step's learned values by it.
  _Avoid_: fingerprint (the old word for the hash).
- **Stable key:** a data key made of facts that mean the same in every process
  (a file's facts, its bytes' hash and footer digest, or a content hash), so a
  saved pipeline can be loaded and found again. Since G2 (ADR 0100) every data
  key is stable: the old live key held a connection token that only one
  process knows. A table's, view's or relation's key is its content hash, as
  the write count is a sign of one process alone and is never in the key (ADR
  0101). Loading a saved pipeline fills the store by it.
- **Write count:** the number of writing commits of one attached database
  (`write_count`, kept by a commit hook sqlearn installs). It only goes up and
  moves for every committed write of any kind and from any connection, for no
  read but one that advances a sequence (`nextval`), and never for a rollback
  or a write to another database. It is the sign of a
  table, view or relation: unchanged, the remembered key is given with no read
  (ADR 0101).
- **Memory of signs:** the session's record, process-wide, of the sign each
  table, view, relation and local file was read with and the key it gave
  (`signs()`, `SignMemory`; `file_signs()` for files), at most 4096 entries a
  part, the least recently used forgotten first. The sign is read before the
  data; equal to the remembered one, the remembered key is given. Holds signs
  and keys, never data; empty after a restart (ADR 0101).
- **Sign:** a fact that costs no read of the data and moves when the data may
  have changed: a database's write count with its settings and variables, a
  file's facts (ADR 0101, #115).
- **Too fresh:** a local file whose modification or change time is within 10
  seconds of the moment sqlearn looks, or after it, so it could be written again
  with every fact unchanged. Its bytes' hash is kept in its key for as long as
  its facts stay the same; once it is no longer fresh its bytes are hashed once
  more to confirm, then it is recalled with no read (ADR 0101).
- **Stream:** an input DuckDB can read only once (an Arrow reader, a Polars
  LazyFrame): sqlearn copies it once into its own private database, so it can
  be hashed and read again, and the user's stream is theirs again.
- **Trained model:** the model library's own object after `train`
  (`pipe.model_`). The user saves and opens it, in any format; a saved
  pipeline never holds it, and `use_model` puts it back.
  _Avoid_: model file.
- **Work ticket:** one row of a ticket table in `meta_sqlearn`: a number that
  stands for one block of row numbers. The generators in `old_python/devdata/`
  widen tickets into row numbers, so that DuckDB can share the work between
  threads. Ticket tables are never changed once made.
- **meta_sqlearn:** the in-memory database `old_python/devdata/` attaches beside
  the connection's own, to hold its ticket tables
  (`meta_sqlearn.main.tickets_<groups>`). Written only through a cursor, gone
  when the connection closes, and never trusted unless it holds only these
  tables. Not part of the sqlearn package.
- **Gram step:** a step that learns from the matrix XᵀX of its centred input
  columns, which `sqlearn_gram`, sqlearn's own aggregate inside DuckDB,
  computes in one pass over the data (ADR 0088). PCA (`sq.decompose.pca`) is
  one; it returns, built on `sqlearn_gram`, with its group (G7). Applying a
  Gram step is SQL, as for any step.
- **Profile:** the answer of `sq.explore.profile`: a relation with one row per
  column holding its type, counts, statistics and notes, computed now inside
  DuckDB. Not a step: nothing is learned for later.
  _Avoid_: summary, describe.
- **Note:** a flag in a profile's `notes` list, one of `all-missing`,
  `constant`, `id-like` and `high-cardinality`, each with a rule that can be
  checked and a step that answers it.
  _Avoid_: warning (a warning is sqlearn's, with a `Fix:`).
- **Missing pattern:** the set of chosen columns that are missing together in
  a row (NULL, and NaN in a float column); `sq.explore.missing` lists the
  commonest, the empty set (nothing missing) among them.
- **Native engine:** sqlearn's C++ library with its kernels, registered in
  sqlearn's DuckDB build; its SQL functions start with `sqlearn_` (ADR 0060).
- **sqlearn's C++ library:** all of sqlearn in C++, embedding DuckDB and
  written against its internal C++ API: the pipeline, the steps, the SQL it
  builds, the store, search, saving, exploration, metrics and later the models.
  Its C++ API is internal; only `sq.` is public (ADR 0060).
- **The bindings:** sqlearn's Python layer, written with nanobind: it converts
  arguments, hands Python objects to the C++ and keeps `sq.`'s names,
  docstrings and errors, and holds no logic of its own (ADR 0060).
- **sqlearn's DuckDB build:** the `duckdb` module sqlearn installs, by default
  as a second package (Phase 1 may make it one; ADR 0061): DuckDB from its
  official source at a pinned release, with the engine and the extensions
  sqlearn needs compiled in (ADR 0061). _Avoid_: fork.
- **Kernel:** one of the engine's computations over DuckDB's columns, with a
  CPU version everywhere and, on Apple silicon, perhaps a Metal version that
  gives the same answer (ADR 0063, 0064); Phase 6 also tries Mojo, which
  becomes the kernels' language if it matches Metal (ADR 0063).
- **Plain-SQL twin:** the DuckDB SQL that computes what an engine function in
  apply computes, kept so the SQL runs in any DuckDB (ADR 0060).
- **rcond:** LAPACK's estimate of a matrix's reciprocal condition number, from
  0 to 1: 1 is perfectly conditioned, and near 2.2e-16 (ε) about no digit of
  an answer is right. `sqlearn_solve` and `sqlearn_inv` return it beside their
  answer and do not act on it; the step that calls them warns below its own
  threshold (ADR 0089, 0046). `solve`'s is the matrix's as LAPACK equilibrates
  it, `inv`'s is A's own.
- **Survival function:** a distribution's upper tail, P(X > x), the kind `sf`
  of the distribution functions (`sqlearn_f_sf`); `isf` is its inverse. It is
  computed as the tail itself, never as 1 − `cdf`, so a p-value of 1e-300
  keeps its digits (ADR 0096).
- **ULP:** a unit in the last place: the distance between a floating-point
  number and the next one. An answer's error in ULPs counts the doubles (or
  floats, for a FLOAT answer) between it and the exact value rounded to its
  precision; the distribution functions' bar is 4 (ADR 0096).
- **Ruled corner:** a region of inputs where a function cannot meet its
  accuracy bar at a sane cost and Tomas has accepted it, on measured numbers;
  it is held by named points at its measured error, apart from the open list
  of points still to be fixed (ADR 0096).
- **Selector:** a column selector, `sq.cols("a", "b")` or a kind such as
  `sq.cols.numeric()`, combined with `|`, `&`, `-` and `~`; given a
  relation's schema, it resolves to the columns it chooses, in the schema's
  order (ADR 0020). Its walks use an explicit stack, so it has no size or
  depth limit (ADR 0098).
  _Avoid_: feature selector (that is a step of `sq.select`).
- **Naming rule:** how the columns a step creates are named:
  `<column>_<label>`, names compared without case as Python's `str.lower()`
  lowercases them, the first in label order keeping its name and the others
  numbered `_2`, `_3`, a name already taken never renamed (ADR 0035, 0099).
  The names are given when the step learns and kept when it applies; data to
  apply holding a column of one of them is refused (#128).
- **Aggregate:** a value of `sq.agg` (`sq.agg.median`), which a step takes as
  what to learn from a column; called on a column, the expression it learns;
  called without one, a new aggregate with its **params** (`q`, `method`,
  `approx`) set. Two aggregates with the same name and params are equal and
  print alike, so the learning store can key on them. Users can build their
  own (`sq.agg.Aggregate`).
- **Marker:** a function call named `__sqlearn_<kind>` (the exact quantile,
  the mode, the standard deviation, the variance) that an aggregate builds in
  place of SQL DuckDB could run; DuckDB never runs it: G3's compositor finds
  it and computes the value in stages of its own (ADR 0078).
- **The bridge:** the crossing of expressions between the C++ library and
  Python: a C++ tree is rebuilt node by node from DuckDB's Python
  constructors, and a Python expression comes back as its SQL text, parsed by
  DuckDB's parser. A tree that does not cross back equal is a bug (ADR 0099).
- **User's error:** a mistake of the user's (a bad param, a name given twice,
  an expression too deep for DuckDB), raised as `SqlearnError` with its
  `Why:` and `Fix:`, as opposed to a bug of sqlearn's, raised as
  `InternalError` (ADR 0099).
- **Hostile name:** a column name built to break a query that quotes it
  carelessly: a quote, a space, a SQL keyword, a dot, a case difference, an
  empty or non-ASCII label. sqlearn must hand each to DuckDB as that name.
- **Step:** one transformation of data, built-in (C++, `sq.scale.standard`,
  `sq.impute`, `sq.encode.onehot`) or a user's own (`sq.Step`, in Python):
  what it learns from a column (`to_learn`) and how it is applied given what
  it learned (`to_apply`). `step.learn(data)` computes its learned values,
  `step.apply(data)` uses them; a step alone is a chain of one (ADR 0102,
  0103).
- **Learned values:** what a step computed from the data when it learned, read
  by name (`step.learned.<name>`, one value over every column as a dict) or by
  column (`step.learned["<column>"]`), Python values outside the step; inside
  `to_apply`, a static step gets them as constant expressions of their exact
  types and a dynamic step as Python values (ADR 0102, 0103). _Avoid_:
  attributes ending in `_` (scikit-learn's `center_`).
- **Stage:** one named part of a run's statement, a CTE: `source` (the
  input's query), a step's data stage (its output) and, for a step learning
  in the run, its one-row learn stage, beside the stages of its levels (the
  quantiles' sort, the mode's counts, the standard deviation's passes). Its
  name carries the step's position and name, so the SQL shows whose stage
  it is (ADR 0074, 0078).
- **Compositor:** the one place sqlearn builds SQL (`engine/src/compose/`):
  it turns a chain of steps into a run's statement of DuckDB's own trees,
  never text, and writes the apply statement with each learned value as a
  constant that reads back (ADR 0015, 0103).
- **Planner:** the part of the compositor that splits a chain into runs, on a
  graph of columns: each step in the earliest run its inputs allow
  (`engine/src/compose/plan.*`, ADR 0074, 0103). It reports the runs and the
  passes.
- **Stand-in:** what a step's `to_apply` gets for its learned values while it
  is inspected, before any value is known: a reference to the value's slot in
  the learn stage, a constant of the type its aggregate binds to, or an
  extreme constant of that type (NULL, 0, NaN, an infinity, the largest
  finite value, the empty text) (#126, ADR 0103).
  _Avoid_: placeholder (the old Python's word).
- **Doubt:** the inspection's reason to look harder at a step: its
  `to_apply` raised, read a learned value, or answered the two sets of
  stand-ins differently. On doubt the stronger test runs: the references
  again, then the extremes (ADR 0103).
- **Nondeterministic step:** a user's step whose `to_apply` gives two
  different answers to the same stand-ins, or raises once and not the other
  time; refused, naming it (ADR 0103).
- **Depth:** how deep DuckDB binds a run's statement, one level a stage
  within the stage it reads; it is counted as DuckDB counts it and bounded by
  `max_expression_depth` and by the calling thread's stack, `learn` refusing
  at the step that passes either (#132, ADR 0098, 0103).
- **Diagnosis:** what sqlearn does only after a run fails: it reads the input
  alone, then rebuilds the chain one step longer at a time until one fails,
  and names that step with what went wrong, why and a fix; a built-in step's
  own failure is an `InternalError` with what reproduces it (ADR 0075, 0103).
- **Static step:** a step whose output columns are known before it learns: one
  expression a column, whatever it learned (`sq.scale.standard`, `sq.impute`
  without its indicator). Its `to_apply` gets its learned values as constant
  expressions, each of its exact type, so a later step in the same run can
  learn from its output (ADR 0074, 0075).
- **Dynamic step:** a step whose output columns depend on what it learned (a
  one-hot encoder's columns are its categories), or whose `to_apply` needs a
  learned value itself (`if learned.std == 0`). It is applied only once it has
  learned: its `to_apply` is called once, with its learned values as Python
  values, and a step reading its output waits for the next run. Whatever
  cannot be shown static is dynamic.
- **Frozen at learn:** a user's step, once learned, keeps the expressions its
  `to_apply` gave with the real values while `learn` finished; `apply` builds
  from them and calls no code of the user's, so a step's output is fixed at
  learn time (#126).
- **Declaration:** what a step says of itself, as an attribute of its class or
  instance: `static` or `dynamic` (both refused), `creates` (the type of the
  columns a dynamic step creates), `keeps_inputs` and `copies_inputs`. A
  user's declaration is checked: `static = True` by the inspection's two sets
  of stand-ins once per class and settings, `dynamic = True` by its stand-ins
  asked twice at learn, and `creates`, `keeps_inputs` and `copies_inputs`
  against the columns the step makes; a lie is refused, naming the step.
  sqlearn's own steps declare theirs, and a lie of theirs is a bug the tests
  catch (ADR 0103).
- **Inspection:** how sqlearn finds an undeclared step's kind: its `to_apply` is
  called on the first column it reads with two sets of stand-ins for its
  learned values, references to their slots, then constants of the types
  `to_learn`'s aggregates bind to; it is static only when both give one
  expression and the same tree once the references are read as those constants,
  dynamic otherwise or when anything is raised (#126 G5, G7). On doubt (a raise,
  a learned value read, the two sets answered otherwise) the stronger test
  follows: the references again, a different answer refused as no deterministic
  code, then each extreme constant the learned types take (NULL, 0, NaN, the
  infinities, the largest finite value, the empty text), any difference or raise
  making it dynamic (#126). They expose a branch on the expression's text or
  tree, and on `.value` only where the constant reaches Python as a literal (not
  NaN, the infinities, or the zeros of HUGEINT, UHUGEINT, DECIMAL and FLOAT,
  which cross as casts or written SQL). The answer is kept for the session by
  the step's class and settings, a planning guess: once a step planned static
  learns, its answer with its real values is compared with its answer with
  references on every column it read, and a difference makes it dynamic, learned
  again (or, declared static, refused). A step learned again as dynamic where
  the inspection said static is applied as it learned.
- **Run:** one statement that learns the steps whose learn run it is, in
  order, each from the output of the steps before it. A run splits only where
  a dynamic step's learned values decide columns a later step reads. A chain's
  count of runs includes the run its output is read in, so a dynamic step
  alone counts 2, a static one 1 (spec §4.4); a step planned static that
  learning finds dynamic is learned again in a run of its own, so alone it
  counts 3 (ADR 0103).
- **Pass:** one read of the data inside a run, by a stage that reads it, with
  its reason: a step's learn stage, a level of nested aggregates, the standard
  deviation's first or second pass, the exact quantiles' counts or sort, or
  the mode's counts (ADR 0078). The private chain runner reports each as
  `(run, position, step, stage, reason)`.
- **Category output:** one of the 0/1 INTEGER columns a one-hot encoder makes
  of a column, `<column>_<category>` by the category's text, one a category
  seen at `learn`, and `<column>_NULL` when NULL was seen; a value never seen
  gives 0 in each.
- **Indicator:** the 0/1 INTEGER column `<column>_missing` an imputer with
  `indicator=True` adds, 1 where the value was missing, for each column with a
  missing value at `learn` (scikit-learn's `add_indicator`). It makes the
  imputer a dynamic step that keeps each column it reads (`keeps_inputs`).
