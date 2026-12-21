---
type: spec
tags: [native-engine, phase4, hand-over, models, feed, streaming, numpy, cpp]
summary: "Design spec for Phase 4 group G4 of the native C++ engine: sq.Model, the numpy matrix filled by C++, batches read without pyarrow, predictions streamed back into DuckDB, training through partial_fit, and numpy leaving the runtime dependencies."
related: [docs/specs/native-engine.md, docs/architecture/engine-inventory.md, docs/adr/0041-the-hand-over.md, docs/adr/0017-models-from-other-libraries.md, docs/adr/0023-lazy-results-out-and-feed.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0100-g2-the-session-and-inputs.md, docs/adr/0103-g3-steps-the-compositor-and-the-planner.md, HANDOFF.md]
qmd: {metadata: {type: spec, tags: [native-engine, phase4, hand-over, models, feed, streaming, numpy, cpp], archived: false}}
mdindex: [qmd=ed23ec]
---
# Native engine, Phase 4, G4: the hand-overs

Status: the design approved by Tomas in conversation (2026-12-21, "Yes"); this
document approved by him the same day ("Yes"). Issue
[#82](https://github.com/glaucis/sqlearn/issues/82). The fourth group of Phase 4
of the [native engine spec](native-engine.md) (§4), as the
[inventory](../architecture/engine-inventory.md) orders the groups.

## 1. Why

sqlearn prepares data inside DuckDB; the models, for now, come from other
libraries (ADR 0017). G4 is the bridge: it gives the prepared rows to a model
in the form the model takes, and brings the predictions back into DuckDB. It
replaces `_model.py` and `_feed.py` (1,414 lines in
`old_python/src/sqlearn/`) with C++ and thin bindings (ADR 0070). The pipeline
(G5), the metrics (G9), the search (G10) and saving (G11) stand on it.

Tomas's words (2026-12-21):

- On numpy: "Why we need numpy? I believe this is why we make all in c++?";
  then, once told that the outside model needs it and not sqlearn: "Then yes.
  As we do not make model's ourselves yet. And they require numpy or any other
  format. It can be installed".
- On the whole design: "Yes".

## 2. Goals, non-goals, anti-goals

**Goals**

- `sq.Model` as it was: the five forms, the stream's settings, the refusals
  (§4.1).
- The numpy matrix filled by C++ straight from DuckDB's result, with no second
  copy of the features (§4.2).
- Batches read by C++, so the numpy and pandas forms and the stream need no
  pyarrow (§4.4, §4.5).
- Predictions always in batches, on data larger than memory, in the input's
  row order (§4.4).
- **sqlearn's required packages become none**: numpy is used only when the user
  asks for a form made with it (§4.6).

**Non-goals**

- **No `train` or `predict` a user can call**: they are `sq.Pipeline`'s, in G5.
  G4's functions are private, reached by tests and validation as G3's chain
  runner is.
- **No float32** (#108) and no GPU arrays: features are float64.
- **sqlearn does not choose the form**: numpy is the default for every model
  (ADR 0023), and a model that would do better with another is not detected.
- **No own pandas, Polars or Arrow writer**: DuckDB's converters make them.
- **No parallel fill of the matrix**: a later piece, if a benchmark on Tomas's
  word shows the need (ADR 0072).
- `out="numpy"` is unchanged: DuckDB's dict of arrays, one per column.

**Anti-goals** (a failure even if it runs)

- **A prediction beside the wrong row**, or a target beside the wrong features.
- **A category whose code differs** between training and prediction.
- **Swapping**: loading data that does not fit instead of refusing it.
- **All the rows in memory at predict**, on any place, for the numpy and pandas
  forms and the stream.
- **A model's own error hidden** or reworded: it reaches the user as raised.

## 3. Approaches

1. **C++ for numpy and the batches, DuckDB's converters for the other forms**
   (chosen, Tomas: "Then yes"). DuckDB gives numpy as separate columns, where a
   model needs one matrix, so that form gains from being ours. DuckDB's
   converters for pandas, Polars and Arrow already handle every type. Cost:
   their memory use is DuckDB's, and Polars and Arrow still need pyarrow, since
   DuckDB makes both through it.
2. **Every form built by our C++.** Full control, and Polars without pyarrow.
   Cost: every type (dates, decimals, lists, structs) written and tested again.
3. **The old Python translated.** Least work. Cost: the features held twice, and
   no batches where pyarrow does not exist (Windows arm64). Against ADR 0070.

## 4. Decisions

### 4.1 `sq.Model`

```python
sq.Model(LogisticRegression())  # numpy, the default
sq.Model(LGBMClassifier(), feed="pandas")  # text becomes categories
sq.Model(SGDClassifier(), feed="stream", rows=10_000)  # trains in batches
```

The signature, defaults, attributes, refusals and `repr` are the old ones
(`old_python/src/sqlearn/_model.py`), the messages in the three-part form of
G1's errors (what, `Why:`, `Fix:`). Its logic is C++; a class in Python carries
the docstring, as the steps do. A model is any object with callable `fit` and
`predict`. With it come the private pieces later groups import: a plain model
wrapped, whether an object is a model, whether it is trained, and a model copied
unfitted with its settings (scikit-learn's `clone`), by the old rules.

| `feed=` | `fit(X, y)` gets | text columns | needs |
|---|---|---|---|
| `"numpy"` | a 2-D float64 array | refused | numpy |
| `"pandas"` | a `DataFrame`, a `Series` | `category` | pandas |
| `"polars"` | a `DataFrame`, a `Series` | `Enum` | polars, pyarrow |
| `"arrow"` | a `Table`, a `ChunkedArray` | dictionary | pyarrow |
| `"stream"` | numpy batches, by `partial_fit` | refused | numpy |

A missing package is refused before anything runs, naming it and
`uv add <name>`.

### 4.2 The numpy matrix

- **One query, one matrix.** C++ runs the prepared query once and writes each
  value into a row-major (C-order) float64 matrix that numpy then owns a view
  of: writable, contiguous, freed when the array is. No column is held as a
  second array.
- **The values are DuckDB's `CAST(column AS DOUBLE)`**, bit for bit, −0.0 and
  infinities included. A NULL becomes NaN, and a NaN stays NaN.
- **Accepted columns**: numeric by G1's rule (`is_numeric`) and `BOOLEAN`.
  Anything else is refused before the query runs, naming the column, its type
  and an encoding step.
- **The rows are in the query's order**, for the features and the target alike.
  What C++ holds and DuckDB converts (the target, a batch) carries a row number
  and is read back in its order: DuckDB may shuffle it when the user has set
  `preserve_insertion_order = false` (the trial, T5).
- **The size counted first may be wrong** by the time the query runs (a sample,
  a table written meanwhile): the matrix holds exactly the rows the query gave.
- **The target** comes from the same query, never a second one, and arrives as
  DuckDB's `fetchnumpy` gives that column, unmasked; an `ENUM` target arrives as
  text, since `fetchnumpy` would need pandas for it.

### 4.3 The other forms, the categories, the target

- pandas, Polars and Arrow come from DuckDB's converters, run once for the
  features and the target together.
- **Text columns become categories** by ADR 0041's rules, unchanged: text is
  `VARCHAR` with any collation or an `ENUM`; the list is the sorted training
  values, or an `ENUM`'s declared ones in their order; at predict the training
  list comes first and new values follow, sorted; a NULL stays missing.
  Training returns the lists, and the caller (G5) keeps them. Sorting is by
  Unicode code point. An ENUM reaches pandas as an unordered category, as text
  does. A column with a training list that is no longer text at predict is
  handed over as it is, its list ignored: G5 refuses or handles it.
- **A missing target is refused in every form**, counted as SQL NULLs: a NaN is
  a value.

### 4.4 Predicting

- The caller gives the prepared query with a column numbering the rows. C++
  reads it in batches of 65,536 rows. Each batch goes to the model's `predict`
  or `predict_proba` in the model's form (the stream's is numpy), and the
  answers go into a table of `__sqlearn_feed` (ADR 0100) beside the row numbers.
  The result is a lazy relation over that table, sorted by row number; the table
  is dropped when the relation is gone.
- **The columns** are `prediction`, or `__sqlearn_proba_0`, `_1`, … one per
  class. The caller may name columns to hand back before them (ADR 0050's
  target): columns of the same query, read in the one run that reads the
  features and the row numbers, and kept beside each prediction with the types
  they have. No second run of the query is joined to them: its rows may be
  numbered otherwise (a `GROUP BY`, a sample), with nothing written. The row
  column is a BIGINT, which tells every row from the next.
- **What the model returns**: a numeric or boolean array is read through its
  buffer. Anything else (text, objects, dates, a data frame) goes through
  `numpy.asarray` and DuckDB's own numpy reader when numpy is installed, as the
  old did; without numpy, a list, or an object with `to_list` or `tolist`, is
  read as Python values. A NaN, `None` or a value numpy masks becomes NULL, a
  missing prediction.
- **The shape**: one value per row, or one row of probabilities per row, else it
  is refused, naming both shapes, by an error type the search can tell apart
  (the old `WrongShapeError`, private).
- **Two layers**: one gives the table, its columns and its ownership to the
  caller (the search scores it in SQL, G10); the other makes the lazy relation
  above from it.
- **Inside the user's open transaction predicting is refused**, with the fix of
  committing first, as G2 refuses a stream there: the predictions are written on
  another connection, and the transaction might not see them.
- **A later batch of a wider type widens the column**, the earlier answers kept
  (whole numbers past 2^53 as the nearest DOUBLE): a FLOAT beside whole numbers,
  or two DECIMALs that would lose digits in one, become DOUBLE. Text after
  numbers, or numbers after text, is refused, and a time with a zone beside one
  without; a batch of only missing values fits any type.
- **No rows**: the model is asked once, with an empty batch.
- **pandas batches need no pyarrow.** Polars and Arrow need it anyway, so the
  old one-fetch fallback and its warning are gone.
- Categories are per §4.3, the training list shared by every batch; what a batch
  adds is not kept for the next. So a known value's code never changes, but an
  unseen value's code may depend on its batch, as in the old: a model that reads
  codes never learned such a value, and one that reads values is not affected.

### 4.5 Training in pieces

- `partial_fit(X, y)` is called once a batch, `epochs` times over the rows. A
  batch is `rows=` rows, or `megabytes=` (100 by default) of 1,000,000 bytes at
  8 bytes a feature, at least one row. Every batch has exactly that many rows
  but an epoch's last; none is empty.
- With `shuffle=True`, epoch `e` is in the order of DuckDB's
  `hash(row, seed, e)`, ties by row; else the input's order.
- `classes=` (the distinct targets, from SQL, sorted; an `ENUM`'s as text, by
  code point) goes to the first call only, when `partial_fit` has that
  parameter.
- **Refused before the first call**, so the model is untouched: no
  `partial_fit`, a column that is not a number, a missing target, no rows. The
  check and the training are two calls, as G5 must tell a refusal from a model
  half trained.

### 4.6 Memory, and numpy

- **The check before a fetch** stays G2's (`session::check`), for every form but
  the stream and the batches. The numpy estimate changes, since the features are
  held once: 8 bytes a feature value, no second copy and no mask; its target is
  counted as before, and the row numbers kept beside it are 8 bytes a row more.
  The other forms' estimate is unchanged.
- **numpy leaves `[project] dependencies`**, which becomes empty; it stays in
  the `test` and `docs` groups, and duckdb-python's build still reads its C
  headers. A test runs sqlearn with numpy, pandas, Polars and pyarrow all
  blocked: import, learn, apply, write a file. Checked by hand on 2026-12-21 for
  the three steps: they pass, numpy never imported.
- ADR 0066's 0BSD and CC0-1.0 allowance for numpy goes, with its check in
  `validation/_licences.py`.

### 4.7 The model's code runs inside ours

- While `fit` runs (every form but the stream), sqlearn holds no lock and no
  open result: the model may use sqlearn or the connection freely.
- While batches are read, the connection has an open result. A model whose
  `predict` or `partial_fit` calls sqlearn or DuckDB on that connection is
  refused, naming the model, as G3 refuses a step's re-entry (ADR 0103); on a
  connection of its own it may use DuckDB.
- **G3's process-wide run lock is not held while the model's code runs**, so a
  long prediction blocks no other run, and a thread the model starts and joins
  cannot hang on it. Such a thread using the connection being read gets an
  error, or makes the prediction fail with one: never a deadlock, never wrong
  rows. (A thread calling in a loop without a pause shares the one interpreter
  lock with the read, as any busy Python thread does, but does not starve it.)
- The model's own exception passes through unchanged. Whatever ends a run (an
  error, a refusal, Ctrl-C), the read is closed, the predictions table dropped
  and the connection usable. A Ctrl-C while DuckDB runs stops it, as in a learn.
- DuckDB runs with the GIL released.

### 4.8 Tests and checks

- **C++**: the matrix (every numeric type, NULL, NaN, −0.0, infinities, zero
  rows, one row, more rows than counted, wide and long), the batches' sizes and
  order, the types widened, the estimate.
- **Python**: `sq.Model`; each form and its categories; targets of number, text,
  `ENUM` and `BOOLEAN`; the refusals; real scikit-learn models; a model that
  fails, returns the wrong shape or re-enters. The old 86 tests are read as a
  list of cases, not ported.
- **Properties** (Hypothesis): the matrix equals DuckDB's own values bit for
  bit; predictions in batches of any size equal those in one batch, by row, for
  a model that treats each row alone and categories seen in training; a known
  category keeps its code whatever a batch holds.
- **Larger than memory**: a full-tier test trains by stream and predicts under a
  small budget, the process's peak bounded.
- **Validation** (ADR 0016), a new area `models`: a scikit-learn model trained
  through the hand-over against the same model trained directly on arrays built
  without sqlearn, their predictions equal bit for bit: one linear model, one
  tree model reading categories, one trained in pieces.
- **Never on Windows arm64**: the Polars and Arrow forms (no pyarrow there).
  numpy, pandas, the stream and prediction run on all five places.
- LightGBM, XGBoost and CatBoost are not installed here, so they stay untried;
  adding one as a test dependency is Tomas's word.
- No benchmark is run (ADR 0072).

## 5. Records

- **ADR 0104, G4's decisions**: §4, the departures below, the trial's findings.
  It replaces ADR 0057 (archived) and amends 0005, 0017, 0023, 0041, 0061 and
  0066.
- **Departures from the old Python**: no numpy requirement; no pyarrow for
  numpy or pandas batches or the stream; no whole-fetch fallback; a `DECIMAL`
  or 128-bit integer converted by DuckDB's cast, not by `fetchnumpy`; an `ENUM`
  target as text for numpy; the numpy estimate about half; re-entry and an open
  transaction refused.
- `CLAUDE.md`'s dependency rule, `overview.md`, `libraries.md`,
  `THIRD_PARTY.md`; the glossary's **Hand-over**, **Feed** and **Batch**; the
  inventory's two rows; a reference page for `sq.Model`;
  `tests/public_api.txt`. The guide comes with G5, whose `train` it needs.
- The old `_model.py`, `_feed.py` and their tests deleted (ADR 0073).

## 6. Parts

One plan each under an index plan, each merged with `main` green:

1. **The trial, the matrix and `sq.Model`.** The trial comes first, thrown away
   after: a prepared query read in batches by C++ on the user's connection while
   another connection writes to `__sqlearn_feed`, and one batch turned into a
   pandas frame by DuckDB's converter without pyarrow; the open transaction, and
   a model's thread using the connection being read (§4.7). On macOS, Linux
   arm64 and Windows arm64. If a point fails, the design comes back to Tomas.
   Then §4.1, §4.2 and §4.6.
2. **The other forms and predicting**: §4.3, §4.4, §4.7.
3. **Training in pieces and the close**: §4.5, the validation, the records.

## 7. The agent's calls, Tomas's to overrule

Not discussed with him; each keeps the old behaviour or an earlier ruling:

- An unseen category's code may depend on its batch (§4.4).
- A NaN prediction is stored as missing (§4.4).
- Predicting inside an open transaction is refused (§4.4).
- A model may not use the connection being read (§4.7).
- An `ENUM` target reaches numpy as text (§4.2).

## 8. Left to the builder

- The C++ layout, and the private functions' names and shapes.
- How a batch reaches DuckDB's converter (a small table in `__sqlearn_feed`,
  a scan of a collection, or another way), as the trial finds.
- How the target and the row numbers are held while the matrix is filled.
- The interrupt check between batches.
