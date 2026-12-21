---
type: task
tags: [native-engine, phase4, hand-over, models, pandas, polars, arrow, predictions, cpp, nanobind, duckdb]
summary: "Part 2 of the G4 plan: a reader of batches under the matrix, the pandas, Polars and Arrow forms with their categories, a read held open while a model's code runs, the predictions table, and predicting in batches."
related: [docs/plans/2026-12-21-native-engine-g4.md, docs/plans/2026-12-21-native-engine-g4-part-1.md, docs/specs/native-engine-g4-hand-overs.md, docs/adr/0041-the-hand-over.md, engine/src/feed/feed.hpp, engine/src/query/query.hpp]
qmd: {metadata: {type: task, tags: [native-engine, phase4, hand-over, models, pandas, polars, arrow, predictions, cpp, nanobind, duckdb], archived: false}}
mdindex: [qmd=99e657]
---
# Native engine, G4, Part 2: the other forms and predicting

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prepared rows reach a model as pandas, Polars or Arrow, text as
categories; and a trained model predicts in batches, its answers back in DuckDB
in the rows' order.

**Architecture:** The index plan's. A reader of N rows goes under `feed::take`
(`engine/src/feed`); the bindings hold the read open on the session's connection
while the model runs, and write each batch's answers through a second connection
into `__sqlearn_feed`.

**Tech Stack:** The index plan's.

**Spec:**
[docs/specs/native-engine-g4-hand-overs.md](../specs/native-engine-g4-hand-overs.md),
§4.3, §4.4 and §4.7.

## Global Constraints

The [index plan](2026-12-21-native-engine-g4.md)'s, all of them, and from Part
1:

- Whatever C++ holds and DuckDB reads back carries a row number and is read
  `ORDER BY` it `ASC`: DuckDB may shuffle it, and the user's `default_order` may
  be `DESC`.
- Columns are read by name through `query::Columns`; no user's Python code runs
  under `RunLock` or the connection's lock.
- While the model runs, the read is held by duckdb-python's `ConnectionClaim`,
  never by `ConnectionLockGuard`, which hangs a model that joins a thread (Part
  1's trial, T4).

## Review Focus

- A model that keeps the batch it was given (`self.last = X`) and reads it after
  the next batch: its values are unchanged (Task 3).
- A model whose `predict` returns its input's own memory or a read-only view:
  the answers are right (Task 5).
- Predictions read lazily after the model, the session or the next predict is
  gone: still right (Task 5).
- A text column whose every value is missing, or an empty string beside a NULL:
  one category or none, never an error (Task 2).
- A generator thrown away: a prediction that fails in its second batch leaves no
  table in `__sqlearn_feed` (Task 5).

---

### Task 1: A reader of N rows

**Files:**
- Modify: `engine/src/feed/feed.hpp`, `matrix.cpp`; create
  `engine/src/feed/reader.cpp`, `engine/tests/feed/test_reader.cpp`
- Modify: `engine/src/query/query.hpp`, `query.cpp` and its two users
- Modify: `engine/src/feed/BUILD.bazel`, `engine/tests/feed/BUILD.bazel`, the
  skip lists

**Interfaces:**
- Produces, in `sq::feed`:
  - `enum class Features : std::uint8_t { matrix, held };` — `matrix` as today;
    `held` keeps the features in `aside`, before the columns set aside, as
    DuckDB's own types (an ENUM stays an ENUM), and refuses no type.
  - `class Reader`, not copied or moved: `Reader(duckdb::Connection &con,
    std::string_view sql, std::span<const std::string> columns,
    std::span<const std::string> aside, Features features)`;
    `std::optional<Taken> next(std::size_t rows)`, exactly `rows` rows but for
    the last batch, nothing at the end; `Schema types() const`. The row numbers
    go on from batch to batch. `take` is built on it.
- Changes: `query::refuse(con, error, what, fixes)`, `fixes` the caller's own
  for running out of memory (`std::span<const std::string_view>`): the size
  check and the matrix keep today's words; and `query.hpp`'s comment gains the
  window the review found (a column that arrives after the bind and that DuckDB
  renames to the name asked for).

- [x] **Step 1: Write the failing tests** in `test_reader.cpp`:
  - `every batch holds the rows asked for but the last`: 100,000 rows by 1; 7;
    2,048; 65,536; 100,000; 200,000 → sizes, sum and order.
  - `batches of any size hold the rows of one` (RapidCheck: rows 0 to 10,000, a
    size 1 to 5,000, NULLs): the batches joined equal `take`'s matrix, bit for
    bit, and the row numbers run from 0 without a gap.
  - `no rows gives one empty batch, then nothing`: the first `next` gives 0 rows
    with the types.
  - `a held batch keeps DuckDB's types`: VARCHAR, ENUM, DATE, LIST, DECIMAL.
  - `a reader dropped half-way leaves the connection usable`.
  - `a failure in a later batch is refused as in the first`: 400,000 good rows,
    then an error; the interrupt flag is clear after.
- [x] **Step 2:** `tools/bin/bazel test --config=release
      //engine/tests/feed:all` → fails to build.
- [x] **Step 3: Implement.** A chunk that crosses a batch's end is split; its
      rest is kept for the next batch.
- [x] **Step 4:** the same → PASS, the sanitized twin included.
- [x] **Step 5: Commit** `feat: prepared rows read in batches by C++ (#82)`.

### Task 2: pandas, Polars and Arrow, whole

**Files:**
- Create: `engine/src/bindings/frames.cpp`, `frames.hpp`
- Modify: `engine/src/bindings/feed.cpp`, `BUILD.bazel`
- Test: `tests/library/test_feed_frames.py`, `tests/library/test_feed.py`,
  `tests/library/BUILD.bazel`, `engine/bazel/skipped_on_windows.txt`

**Interfaces:**
- Produces: `_native._hand_over(relation, feed, columns, target, named=None,
  categories=None)`, now giving `(X, y, categories)`: a dict of each text
  feature's list, empty for numpy, those of `categories` first.
- In C++, `frames.hpp`: `nanobind::object as_categories(nanobind::object frame,
  std::string_view form, const Texts &texts, nanobind::dict categories)`, used
  by Task 3 for a batch too; `Texts` names each text feature and, for an ENUM,
  its declared values.

The rules are ADR 0041's and spec §4.3's; `old_python/src/sqlearn/_feed.py`,
`fetch` and `_order`, shows each library's calls.

- [x] **Step 1: Write the failing tests**, each for the three forms unless named:
  - `test_text_arrives_as_the_forms_categories`: `category`, `Enum`, dictionary;
    the list sorted by code point (`["Z", "a", "é"]`); NULL missing, no
    category.
  - `test_an_enum_keeps_its_declared_values`: in their order, unused ones too.
  - `test_known_categories_keep_their_codes`: `categories={"c": ["b", "a"]}`,
    values `a, b, d, c` → codes `1, 0, 3, 2`, the list `b, a, c, d`.
  - `test_the_target_is_the_forms_series`: `Series` named `named`, `Series`,
    `ChunkedArray`; a missing one refused with the exact text of Part 1; NaN is
    a value; features named as any helper column of ours are handed over.
  - `test_a_text_column_all_missing`, `test_an_empty_string_is_a_category`,
    `test_collated_text_is_text`.
  - `test_other_types_arrive_as_duckdb_converts_them`: a date, a list, a
    DECIMAL: equal to the relation's own `df()`, `pl()`, `to_arrow_table()`.
  - `test_a_missing_library_is_named`: a child with each blocked, proving the
    block; Polars without pyarrow names pyarrow.
  - `test_data_that_does_not_fit_is_refused_before_it_is_read`, by form.
  - `test_the_users_settings_do_not_move_a_row`: `preserve_insertion_order =
    false`, 500,000 rows, the target equal to a feature.
- [x] **Step 2:** run → fails (Part 1's internal error for these forms).
- [x] **Step 3: Implement.** Features and target from one run of one query.
- [x] **Step 4:** `just build local module`, `just test local python` → PASS.
- [x] **Step 5: Commit** `feat: rows handed over as pandas, Polars and Arrow
      (#82)`.

### Task 3: The read held open

**Files:**
- Create: `engine/src/bindings/reading.cpp`, `reading.hpp`
- Modify: `engine/src/bindings/session.hpp`, `session.cpp` (`RunLock`)
- Test: `tests/library/test_feed_batches.py`

**Interfaces:**
- Consumes: Task 1's `Reader`, Task 2's `as_categories`, the trial's code
  (`.superpowers/sdd/2026-12-21-native-engine-g4-part-1/trial.diff`).
- Produces: `class OpenRead` (`reading.hpp`): opened with the session's
  connection, the query, the features, the row column, the form and the
  categories; `std::optional<Batch> next()` gives `X` in the form and the row
  numbers as a held collection; `template <typename Work> auto
  model_runs(std::string_view method, const Work &work)` runs the model's code
  with no lock of ours held, the connection claimed and the thread marked.
- Produces the tests' seam `_native._read_batches_for_test(relation, feed,
  columns, row, rows, call)`.

- [x] **Step 1: Write the failing tests**:
  - `test_batches_arrive_in_the_form` (numpy, pandas; Polars and Arrow where
    pyarrow is): shape, types, categories with known codes in every batch.
  - `test_pandas_batches_need_no_pyarrow`: a child with pyarrow blocked, the
    block proven.
  - `test_a_batch_kept_is_unchanged_by_the_next`.
  - `test_a_model_using_the_connection_is_refused`: `con.execute`, a relation of
    it, `sq.scale.standard().learn`, each on the model's thread and on one it
    joins, in a child bounded at 30 s: an error naming the model's method, never
    a hang, never a wrong row; the read goes on or ends with an error.
  - `test_a_model_may_use_its_own_connection`.
  - `test_another_thread_may_learn_meanwhile_on_its_turn`: another run waits or
    is refused in words that are true; it does not hang.
  - `test_a_thread_calling_without_a_pause_does_not_stop_the_read`: bounded, on
    every place, slow but ending; what it takes goes into the report.
  - `test_the_models_error_passes_unchanged`, and the connection works after.
  - `test_a_ctrl_c_between_and_inside_batches`.
- [x] **Step 2:** run → fails (no seam).
- [x] **Step 3: Implement.** `RunLock` splits into the lock and the thread's
      mark; the re-entry's words name a step's method or the model's.
- [x] **Step 4:** run → PASS, then `just test linux-vm python` and
      `just test windows-vm python`, since T4's answers were each place's own.
- [x] **Step 5: Commit** `feat: a model runs while its rows are read (#82)`.

### Task 4: The predictions table

**Files:**
- Create: `engine/src/feed/predictions.hpp`, `predictions.cpp`, `tables.hpp`,
  `tables.cpp` (the feed database's tables),
  `engine/tests/feed/test_predictions.cpp`
- Modify: `engine/src/bindings/inputs.cpp` (the feed database's name and its
  drop, shared), the BUILD files and skip lists

**Interfaces:**
- Produces, in `sq::feed`: `class Predictions`, made on a connection of its own
  to the instance: `void append(duckdb::ColumnDataCollection &rows,
  std::string_view source, std::span<const std::string> outputs)` (the batch's
  answers as a table DuckDB can read, beside its row numbers, by position);
  `const std::string &table() const`, quoted; `outputs() const`; its destructor
  drops the table unless `release()` gave it away. As built: the rows are not
  const, as DuckDB's own reference to a collection is not; `release()` returns
  `std::unique_ptr<FeedTable>`, the table's hold; `duckdb::Connection
  &connection()` is its own connection, to interrupt an `append`.
- `inline constexpr std::string_view prediction = "prediction";` and
  `proba_prefix = "__sqlearn_proba_";`.

- [x] **Step 1: Write the failing tests**: whole numbers then fractions widen to
  DOUBLE, the earlier rows kept exactly; all NULL first, then text, numbers or
  dates; numbers after text and text after numbers refused, naming both types:
  `LogisticRegression.predict returned BIGINT for earlier rows and VARCHAR for
  later ones, which share no type but text.`; probability columns widen apart;
  the table is gone after a failure and after the object; two at once do not
  meet; the size of a table larger than `memory_limit` spills.
- [x] **Step 2:** run → fails to build.
- [x] **Step 3: Implement**, by the old `_widen`'s rule, but where DuckDB's
      common type rounds kept rows (a FLOAT, a shorter DECIMAL), which is
      DOUBLE, and a time with a zone beside one without, which is refused. As
      done: the implementation came before the tests, which deliberate breakages
      then proved; the fix round's tests came first.
- [x] **Step 4:** run → PASS, the sanitized twin included.
- [x] **Step 5: Commit** `feat: predictions kept in DuckDB (#82)`.

### Task 5: Predicting in batches

**Files:**
- Create: `engine/src/bindings/predict.cpp`, `predict.hpp`; as built, also
  `answers.cpp`, `answers.hpp` (what a model returned, read),
  `owned_table.hpp` (Python's hold on a feed table, a stream's copy's too) and
  `held.hpp`, `turn.hpp` and `engine/src/feed/row_numbers.cpp`,
  `row_numbers.hpp` (each row numbered apart)
- Test: `tests/library/test_predict.py`,
  `engine/tests/feed/test_row_numbers.cpp`

**Interfaces:**
- Produces:
  - `_native._predict_into(relation, columns, row, model, method="predict",
    categories=None)`, an object with `table`, `outputs` and `relation()`, whose
    table is dropped when it and every relation of it are gone (for G10).
  - `_native._predict(…, front=None)`: the lazy relation of spec §4.4, sorted by
    `row`, a BIGINT; `front` a list of names of `relation`'s own columns, read
    in the same run and handed back first.
  - `_native.WrongShapeError`, private, a `SqlearnError`.
  - As built: both take `rows=65_536`, a batch's rows, for the tests.
- What a model returns: spec §4.4's rule. The refusal, by the old text: `the
  model's predict returned an array of shape (3, 2), not one value for each of
  the 3 rows.`

- [x] **Step 1: Write the failing tests**:
  - `test_batches_of_any_size_predict_as_one` (Hypothesis, `LinearRegression`,
    `LogisticRegression`, a histogram boosting model with categories): equal by
    row, bit for bit; as built, the linear models' against scikit-learn's own
    for the same batches, since BLAS rounds a row by the rows beside it.
  - `test_predictions_line_up_with_shuffled_row_numbers`.
  - `test_what_a_model_may_return`: float32, int8, bool, text, object, dates, a
    pandas `Series`, a `DataFrame` of probabilities, a Polars `Series`, a list;
    a read-only and a non-contiguous array; its own input.
  - `test_a_nan_prediction_is_missing`.
  - `test_the_wrong_shape_is_refused`: too few, too many, 2-D from `predict`,
    1-D from `predict_proba`, a scalar; in the first batch and the second.
  - `test_predicting_in_an_open_transaction_is_refused`: `Fix:` says to commit;
    the transaction still works.
  - `test_the_table_is_dropped`: with the relation, after a failure in batch 2,
    after a Ctrl-C; a relation derived from it keeps it.
  - `test_no_rows_asks_the_model_once`, `test_front_columns_come_first`,
    `test_a_stream_model_is_given_numpy`.
  - `test_predicting_holds_no_more_than_batches` (full tier): 20 million rows
    under a 256 MB budget, the process's peak bounded.
- [x] **Step 2:** run → fails (no `_predict`).
- [x] **Step 3: Implement.**
- [x] **Step 4:** `just test local python engine`, `just verify local` → PASS.
- [x] **Step 5: Commit** `feat: a model predicts in batches (#82)`.

### Task 6: Part 2's close

- [x] **Step 1:** A fresh reviewer reads the whole part against the spec; its
      fixes are re-reviewed.
- [x] **Step 2:** `just loop` on macOS, Linux arm64 and Windows arm64 → passes.
- [x] **Step 3:** Tick this plan and the index, update `HANDOFF.md` and #82;
      commit `docs: G4 Part 2 built (#82)`.
- [ ] **Step 4:** Write Part 3's plan from the code as built: only on Tomas's
      word.
