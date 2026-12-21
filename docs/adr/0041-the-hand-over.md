---
type: adr
tags: [feed, hand-over, numpy, pandas, polars, arrow, streaming, memory-budget]
summary: "Decides how prepared rows are handed to external models via sq.Model(feed=...) in numpy, pandas, polars, arrow or stream forms, with text as categories, per-column category lists from training, and a memory budget that refuses folds that won't fit."
related: [docs/adr/0023-lazy-results-out-and-feed.md, docs/adr/0060-a-native-engine-in-cpp-inside-duckdb.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0104-the-hand-overs-in-cpp.md, docs/specs/native-engine-g4-hand-overs.md]
mdindex: [type=0fc814, tags=68f42a, summary=f95859, related=8f07af, qmd=e8fc27]
qmd: {metadata: {type: adr, tags: [feed, hand-over, numpy, pandas, polars, arrow, streaming, memory-budget], archived: false}}
---
# 0041: The hand-over

Status: accepted (2026-11-07). Made during the model-selection build; builds
on [ADR 0023](0023-lazy-results-out-and-feed.md), which put `feed=` on the
model and left every form but numpy for later. Amended by
[ADR 0060](0060-a-native-engine-in-cpp-inside-duckdb.md): the hand-over's
logic is the C++ library's, and the bindings only hand Python objects to it.
Amended by [ADR 0073](0073-the-old-python-moves-to-old-python.md): the Python
it names, such as `sqlearn._selectors.is_text`, is in `old_python/`, never
run. Amended by [ADR 0104](0104-the-hand-overs-in-cpp.md) and §4.6 of
[G4's spec](../specs/native-engine-g4-hand-overs.md): the estimate counts a
numpy matrix's features once.

## Context

A model from another library (ADR 0017) is handed the prepared rows. Until
now that was a 2-D float64 numpy array only, so text had to be encoded by a
step, even for models that read categories themselves: CatBoost, LightGBM,
XGBoost and scikit-learn's histogram boosting. And a fold larger than memory
had nowhere to go but swap.

## Decision

`sq.Model(model, feed=...)` names the form (spec section 3):

| `feed=` | `fit(X, y)` gets | text columns |
|---|---|---|
| `"numpy"` (default) | a 2-D float64 array | refused, as before |
| `"pandas"` | a `DataFrame` | `category` dtype |
| `"polars"` | a `DataFrame` | `Enum` |
| `"arrow"` | a `pyarrow.Table` | dictionary-encoded |
| `"stream"` | one batch at a time, as numpy, through `partial_fit` | refused |

- **numpy stays the default**, as the core has it: a plain scikit-learn model
  needs nothing new.
- **Each form comes from DuckDB's own method** (`fetchnumpy`, `df`, `pl`,
  `to_arrow_table`), and its library is imported only when used; none
  becomes a dependency (ADR 0005). A missing one is an error naming
  `uv add <name>`.
- **Text columns reach the model as categories.** DuckDB hands over plain
  strings, so each `VARCHAR` feature is cast after the fetch. A NULL stays
  missing (NaN, null), never a category of its own. CatBoost still takes
  `cat_features=` as it would without sqlearn. Amended by #38: an `ENUM`
  feature is text too, and a collated `VARCHAR` one, which DuckDB reports
  as `VARCHAR`; an `ENUM`'s categories are its declared values, in their
  declared order, not sorted. Amended by #43: the
  same definition, `sqlearn._selectors.is_text`, serves `sq.cols.string()` (so
  the encoders' default columns include `ENUM`) and the metrics' label check.
- **Polars gets an `Enum`, not a `Categorical`** (the spec said
  `Categorical`; changed during the build, Ruling R9). An `Enum`'s codes are
  its list's order, kept through `to_physical`, `to_arrow` and `to_pandas`,
  which is how libraries take a Polars frame. A `Categorical`'s codes follow
  a process-wide insertion order, and `to_arrow`/`to_pandas` re-encode it to
  the values present, so no list could fix them.
- **One category list per text column, from training.** Training records each
  text feature's categories, sorted, from its rows (per fold in a search; an
  `ENUM`'s are its declared values, #38); every prediction batch is cast with
  that list first and any new values after it, sorted, so a known value keeps
  its code and a new one is never dropped to missing. The lists travel with the
  trained pipeline.
- **The target goes over in the same form** as the features: a numpy array, a
  pandas or Polars `Series`, a `pyarrow.ChunkedArray`. A missing target is
  refused in every form, counted as SQL NULLs
  (a NaN target is a value).
- **Predictions are asked for in the same form**, one batch at a time: each
  Arrow batch is converted as a whole fetch is, text as categories.
- **In a search, each model trains in its own form**: a preparation's
  training rows are fetched once per distinct form among its models, and one
  form's rows are in memory at a time.
- **`"stream"` learns in pieces** through `partial_fit`, with `rows=` or
  `megabytes=` (about 100 MB by default), `epochs=1`, `shuffle=True` and
  `seed=0`; these settings are refused with any other form, and `rows=`
  with `megabytes=`. Epoch `e` streams the rows in the order of
  `hash(row, seed, e)` (`shuffle=False`: the input's order), the first call
  is given `classes=` (the sorted distinct targets, computed in SQL) when
  `partial_fit` takes it. A model without `partial_fit`, text, a missing
  target and a missing pyarrow are refused before the first batch: without
  pyarrow the rows cannot be read in batches, and fetching them whole
  would defeat the stream. In a search each stream model streams its fold's
  training rows itself.
- **Never swap.** Before a form other than `"stream"` loads a fold, its size is
  estimated and compared with the memory budget; a fold that will not fit is
  refused before the fetch, suggesting `feed="stream"`. The budget is one for
  the process, `sq.set_config(memory=...)` (bytes or a size such as `"8GB"`), by
  default 80% of physical memory. DuckDB's share is its connection's
  `memory_limit`, counted as at most half the budget, and the hand-over may use
  the rest (Ruling R11). sqlearn's own connection is given half the budget as
  its `memory_limit`, re-applied when the budget changes; a connection the user
  passed is never changed, and its default limit (80% of physical memory, the
  same as the budget) or no limit at all counts as half, so a passed connection
  is not left with nothing. Physical memory is `sysconf`'s (Windows:
  `GlobalMemoryStatusEx`), capped in a Linux container by cgroup v2's
  `memory.max` (`max` or 0 is no limit). The estimate errs towards refusing
  (Ruling R12): each value counts twice, for the two copies a fetch holds at its
  peak; a number is 8 bytes, a text value 64 bytes plus its column's average
  length, any other column (list, struct, map, blob) its text's; numpy and the
  stream add a byte a value for a possible mask, whether or not the column holds
  NULLs, so the NULLs are not counted (counting them would compute every
  column). The rows and the text columns' lengths come from one aggregate query,
  which for numbers alone is a `count(*)`. A passed connection whose
  `memory_limit` is above half the budget gets a `SqlearnWarning`, once per
  process, that DuckDB and the hand-over together may exceed it (Ruling R22).
  Prediction batches are not checked (each is small); prediction's one whole
  fetch without pyarrow is.
  **Amended (2026-12-21, G4):** for numpy and the stream a feature is no longer
  counted twice with a mask: the matrix is filled straight from DuckDB's result,
  so it is 8 bytes a value, once. A target is counted as above, with 8 bytes a
  row for the row numbers kept beside it. See §4.6 of
  [G4's spec](../specs/native-engine-g4-hand-overs.md) and
  [ADR 0104](0104-the-hand-overs-in-cpp.md).

## Consequences

- Text no longer needs an encoding step for a model that reads categories.
- A model that reads category codes rather than values (XGBoost before 3.1,
  code reading `cat.codes`) reads the same code for every value seen in
  training, at train and at predict, in a search's held-out rows as at its
  fit, in every form: pandas codes, Polars `Enum` codes (also after
  `to_arrow` and `to_pandas`), Arrow dictionary indices. A value new at
  predict gets a code after the training list, which the model never saw.
- Further forms DuckDB produces (PyTorch tensors, say) are added the same
  way.
