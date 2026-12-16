---
type: spec
tags: [native-engine, phase-4, g2, config, connection, memory, inputs, data-key]
summary: "Phase 4's second group, G2: the session (sq.set_config, sq.get_config, the connection), the memory budget and reading inputs, rewritten in C++; sqlearn takes every input DuckDB's Python takes, read in place, and recognises a change of in-memory data by hashing its content."
related: [docs/specs/native-engine.md, docs/architecture/engine-inventory.md, docs/adr/0070-sqlearn-is-rewritten-in-cpp.md, docs/adr/0073-the-old-python-moves-to-old-python.md, docs/adr/0076-the-learning-store-and-its-keys.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/0029-relations-from-another-connection-are-refused.md, docs/adr/0098-no-limits-of-sqlearns-own-and-shallow-expressions.md, docs/adr/0099-g1-expressions-on-duckdbs-trees.md, docs/specs/archived/native-engine-g1-expressions-and-names.md]
---
# Native engine, Phase 4, G2: the session and inputs

Status: approved by Tomas (2026-12-15: "I approve"); designed with him on
2026-12-15.
Issue [#82](https://github.com/glaucis/sqlearn/issues/82). The second group of
Phase 4 of the [native engine spec](../native-engine.md) (§4), as the
[inventory](../../architecture/engine-inventory.md) orders the groups.

## 1. Why

Phase 4 rewrites the library in C++, one group at a time, designed for C++ and
not translated (ADR 0070, 0073). G2 is what every call starts with: which
DuckDB connection sqlearn computes in, how much memory it may use, and how what
the user passes (a file, a table, a data frame) becomes a relation, with a key
that tells the learning store (G5) whether the data changed since it last
learned. G3's compositor, G4's hand-overs and G5's store stand on it.

Tomas's words for it (2026-12-15):

- "yes start g2".
- **What goes in and out**: "user can pass all as it can pass to duckdb !";
  "in sqlearn we use duckdb which will be bundled in. so it means user will
  have duckdb installed from us, so that way user has to have fully featured
  duckdb plus on top sqlearn ! so we need support all that duckdb supports in
  and out".
- **Extensions**: "keep it", that is ADR 0061 kept: sqlearn's DuckDB never
  downloads an extension by itself, and one the user installs works. Asked
  whether a user can install extensions: yes, by `INSTALL`; the missing check
  that DuckDB's own signed extensions install in sqlearn's build is
  [#114](https://github.com/glaucis/sqlearn/issues/114), outside this spec.
- **How a change is recognised**: "so yes, i believe answer is hash...
  simple?"; then, to the rule "everything is read in place, everything in
  memory is hashed, only a stream is copied": "yes".
- The public API kept, as for G1 ("Keep api. We can change it any time.",
  2026-12-14).

## 2. Goals, non-goals, anti-goals

**Goals**

- G2's three old modules (`_config.py`, `_memory.py`, `_inputs.py`, 1,193
  lines in `old_python/src/sqlearn/`) replaced by C++ with thin bindings, their
  logic in C++ alone (ADR 0070).
- **The public API as the old Python had it:** `sq.set_config(*, out=,
  connection=, memory=)`, a field left out keeping its value, and
  `sq.get_config()` returning the frozen `Config` (`out`, `connection`,
  `memory`), with the same names, defaults, messages and docstrings; recorded
  in `tests/public_api.txt`.
- **Every input DuckDB's Python reads** (§4.2), read in place, with no copy
  but for a stream.
- **A data key that sees every change** (§4.3): content hashed for everything
  but local files and tables of a database file, which have cheaper exact
  signs.
- The memory budget and the check before a hand-over, in C++, for G4 to call.

**Non-goals**

- The output kinds and writing to files are G3's (`_output.py`). The rule
  binds G3 too: **sqlearn hands back every form DuckDB gives** (a relation,
  pandas, Polars, Arrow, numpy, the files DuckDB writes), recorded in this
  group's ADR (§5) so G3's spec starts from it.
- No learning store (G5): G2 makes the key; G5 compares it.
- No hand-over (G4): G2 gives the budget and the check; G4 calls them. G2
  attaches the private database a stream is copied into (§4.2), which G4's
  `__sqlearn_feed` then shares.
- No automatic download of extensions (ADR 0061, kept by Tomas).
- No ruling on free-threaded Python (`docs/questions/free-threaded-python.md`
  stays open); the session is safe under one lock either way.

**Anti-goals** (a failure even if it runs)

- **A stale answer**: data changed in place (a pandas cell set, a Polars
  column replaced, a numpy array written, a table updated) read as unchanged.
- **A copy of the user's in-memory data**, except a stream (§4.2).
- **A list of accepted kinds of sqlearn's own** that drifts from DuckDB's: an
  object DuckDB's Python reads and sqlearn refuses, or the reverse.
- **Keeping the user's data alive**: a frame registered by sqlearn outlives the
  call that read it (ADR 0076).
- **The network touched by sqlearn**: only a URL the user passed, or an
  extension the user installed, reaches it.
- Logic left in Python: the bindings convert; they decide nothing.

## 3. Approaches

**How inputs are read.** Three ways were weighed; the first is the one
sensible way (the agent's call, put to Tomas 2026-12-15 without objection):

| | What | Trade-off |
|---|---|---|
| **A. Through DuckDB's own Python reader** (chosen) | G2's C++ calls duckdb-python's C++, in the same binary (Phase 1 reaches it already, `engine/src/bindings/connection.cpp`): its replacement scan recognises each kind, its source registry names and releases what is handed in, its connection state names a busy connection | "Whatever DuckDB accepts" stays true when DuckDB adds a kind, and two workarounds of the old Python (the release queue, the busy probe) are DuckDB's own. Its cost: duckdb-python's internal C++ may change between releases; DuckDB is pinned and moved by hand (ADR 0086), so a change shows in that one commit, caught by the tests |
| B. sqlearn recognising each kind | A list of kinds and readers of sqlearn's own, in C++ | A second copy of DuckDB's work, which drifts from it: against the anti-goal |
| C. Kept in Python | The old modules as they are | Logic in Python, against ADR 0070: ruled out |

**How a change of data is recognised.** Two ways were put to Tomas; he chose
the hash ("hash... simple?"):

| | What | Trade-off |
|---|---|---|
| **Hash the content** (chosen) | One read of the data per `learn`, `train` or search call (never per fold, ADR 0076), a hash a row | Any change is seen. Not measured; about the cost of one simple aggregate pass. G3 may fold it into the learn pass later |
| Trust the object | The same Python object is the same data | Free, but `df["a"] *= 2` then `learn(df)` reuses stale values |

Other libraries agree (checked 2026-12-15): pandas and Polars keep nothing
between calls; scikit-learn's opt-in `Pipeline(memory=...)` and marimo's
`mo.cache` key on content, not on the object. A notebook's restart ends the
process, so the store, which lasts while the program runs (ADR 0076), starts
empty after it.

## 4. Decisions

### 4.1 The session

- **One process-wide session in C++** holds the configuration (`out`,
  `connection`, `memory`) and sqlearn's own connection, under one lock.
  `sq.set_config` and `sq.get_config` call into it; `Config` stays a frozen
  value, built by the binding from the session's state.
- **`out`** is kept as given (a string, an output object or None): what it
  means is G3's, which checks it. G2 stores it and gives it back.
- **`connection`**: the user's `duckdb.DuckDBPyConnection` (or a cursor), held
  as the shared pointer duckdb-python gives, and the C++ connection behind it
  reached as Phase 1 reaches it. None restores sqlearn's own: one in-memory
  connection opened on first use and reused, its `memory_limit` half the
  budget, following the budget when `memory` changes (the old R3). sqlearn
  never changes a connection the user passed, but for attaching its one
  private in-memory database (§4.2, G4's `__sqlearn_feed`).
- **`memory`**: bytes, or a size DuckDB reads (`"8GB"`, `"512MiB"`), parsed
  by **DuckDB's own parser** (`DBConfig::ParseMemoryLimit`), not a table of
  units of sqlearn's (the agent's call: one parser, DuckDB's, cannot drift
  from what `SET memory_limit` takes). A value that is not a positive size is
  the old `SqlearnError`, its message kept. Where DuckDB's parser takes what
  the old table refused, or the reverse, the difference is listed for Tomas
  (as G1's departures were).
- **The bridge's depth** (ADR 0098, G1's note for G2): G1's bridge reads the
  session connection's `max_expression_depth` instead of DuckDB's default of
  1000.
- **Python objects the session holds** (a user's connection, registered
  frames) follow G1's notes for G3's spec: never dropped while holding a C++
  lock a thread holding the GIL may wait for; drops at interpreter
  finalisation safe on Python 3.12.
- Tests reset the session through a private binding, as the old `_reset()`.
- **Where the C++ lives** (the agent's call, from the builder check): what
  needs no Python, the budget, the size parsing, physical memory, the string
  rule's catalogue lookup, and the keys of files, file tables and any relation
  (the hash, run on a `duckdb::Connection`), is a C++ library of its own under
  `engine/src`, tested in C++ without Python, as G1's groups. What touches
  Python objects (holding the user's connection, registering a frame,
  recognising a stream, copying it) sits beside G1's bridge, in a library that
  may depend on duckdb-python's headers, and is tested in Python. A later
  binding of another language calls the first library and brings its own
  reading of its own objects.
- **sqlearn's own connection is made through duckdb-python**
  (`duckdb.connect()`'s C++; the agent's call): only a database duckdb-python
  creates has its replacement scan, which reads Python objects, and the
  relations G3 hands back on it are the user's ordinary `duckdb` relations.

### 4.2 Inputs

**What is accepted: everything DuckDB's Python reads**, recognised by
duckdb-python's own replacement scan (`python_replacement_scan.cpp`, read on
2026-12-15), so the list below is DuckDB's, not sqlearn's:

| The user passes | Read as |
|---|---|
| pandas DataFrame or Series (numpy- or Arrow-backed) | in place, DuckDB's pandas scan |
| Polars DataFrame or LazyFrame | in place, through Arrow; a LazyFrame is run by Polars each time it is read |
| Arrow Table, Dataset; any object with `__arrow_c_stream__` or `__arrow_c_array__` | in place, through Arrow |
| Arrow RecordBatchReader, MessageReader, Scanner, an `arrow_array_stream` capsule | **a stream**: copied once (below) |
| a numpy array (1-D or 2-D), or a dict, list or tuple of columns | in place, DuckDB's numpy scan |
| a DuckDB relation of the session's database (its connection or a cursor of it) | itself; of another database or a closed connection, refused, as DuckDB refuses it |
| a `pathlib.Path` | a file or glob, read as DuckDB reads `FROM '<path>'` |
| a string | a table or view of that name on the connection if one exists; otherwise what `FROM '<string>'` reads: a file of any format DuckDB or an extension the user installed reads (Parquet, CSV, JSON; Excel, Delta, Iceberg once installed), a glob, a URL |

- **A relation of a cursor is accepted** (from Tomas's rule "all that duckdb
  supports", found by the builder check): ADR 0029 refused a relation of any
  other connection, a cursor of the same database included; DuckDB's Python
  reads such a relation (`PythonRelationRef` refuses only another database or
  a closed connection), so DuckDB's rule wins and G2's ADR amends 0029.
- The string rule replaces the old fixed list of `.parquet`, `.csv` and
  `.json` (the agent's call: DuckDB decides what a file is). A table of the
  name wins over a file, so a user's table is never shadowed by a file in the
  working folder.
- **A stream** can be read only once, and sqlearn reads an input more than once
  (the hash, then the learn, then the apply). It is copied on its first read
  into a table of a private in-memory database sqlearn attaches to the
  connection, which spills to disk when large, hashed as it is copied, and
  dropped when the input's `Source` is dropped. The attached database is the
  same exception G4's `__sqlearn_feed` is, one private database for both (the
  agent's call, from the builder check: a temporary table would show in the
  user's own catalogue, and a read-only database takes none). Nothing else is
  copied (Tomas: "why we need to copy it again?"). Which kinds are streams is
  DuckDB's classification; a test reads each kind twice and compares.
- **Registration**: an object is registered through duckdb-python's source
  registry (names unique in the process, released safely, a released name
  reported by what it held), and released when its `Source` is dropped, so
  the store never keeps the user's data alive. This replaces the old queue of
  pending releases. If the registry's C++ cannot serve so, the builder ports
  the old queue to C++ and says why (§6).
- **A busy connection** (the user's unfinished `execute()` result) is refused
  with DuckDB's own named refusal, the old message's `Why:` and `Fix:` kept.
- **The refusals' messages** keep the old ones where the case exists; an input
  DuckDB cannot read is a `SqlearnError` carrying DuckDB's reason, with a
  `Fix:` line.
- The `Source` keeps the old fields: the relation, the key, the schema, the
  stable key and the origin (§4.3), and `warn_changed_since_saved` for G11.

### 4.3 The data key

A key changes whenever the data it names changes, and is compared only when a
call is made (ADR 0076). The agent's rule, from Tomas's "hash... simple?":
**every input is hashed, except where an exact sign is cheaper.**

| Input | Key |
|---|---|
| A local file or glob | each matched file's real path, size and modification time (the old key); the match list from DuckDB's `glob()` |
| A table of a database file | the file, the table's name, row count, columns and storage blocks, read from metadata (the old key, #50), and the warning when it changed in place since sqlearn last learned from it |
| Everything else: data frames, arrays, Arrow, Polars (a LazyFrame each read), a copied stream, a relation, a table or view of an in-memory database, a remote file | the **content hash**: the row count and DuckDB's hash of each row with its row number, combined (the old `_fingerprint`), with the column names and types in order |

- This **corrects ADR 0076**, which trusted Polars and Arrow by the object
  ("they are immutable") and knew a DuckDB table by its name and row count.
  Polars frames change in place (`insert_column`, `replace_column`, `extend`,
  in Polars' own reference, checked 2026-12-15), and an `UPDATE` of an
  in-memory table keeps its row count; under the hash neither is missed. A
  relation's key no longer rests on its SQL text, which stays the same when
  the tables under it change.
- **Remote files** (a URL, `s3://`) are hashed too (the agent's call): no
  size and time can be read without a request per file, and the hash is
  always right; it costs a read over the network per call, which the user's
  own URL already asked for.
- **The stable key** (a key the same in any process, for saving, G11): the
  content hash and the two exact signs are stable for one DuckDB version, so
  every key is now stable (the old relation and in-memory table keys held a
  connection's token, valid in one process; the hash makes it unneeded, the
  agent's call). **The origin** (a file's folder
  and pattern, a file table's file and name) as the old `Source.origin`.

### 4.4 The memory budget

As the old `_memory.py`, in C++, every message kept:

- **Physical memory** without a dependency: `sysctl` on macOS, `sysconf` and
  cgroup v2's `memory.max` on Linux (the smaller), `GlobalMemoryStatusEx` on
  Windows.
- **The budget**: `memory`, else 80% of physical memory. **DuckDB's share** is
  its connection's `memory_limit`, counted as at most half; sqlearn's own
  connection is given exactly half; a user's connection above half gets the
  once-per-process `SqlearnWarning` (R22).
- **The estimate and the check** before a hand-over (R11, R12): rows times the
  bytes a row takes at a fetch's peak (two copies; a number 8 bytes; a text
  value 64 plus its average length; a byte for numpy's and the stream's mask),
  refused with the old `SqlearnError` and its fixes when over the allowance;
  never swapping. The `feed` kinds stay strings until G4.

### 4.5 Tests and validation

- **C++ tests** (Catch2, RapidCheck) without Python: the session's fields and
  defaults; the budget, the allowance and the estimate; physical memory read
  on each place; the size parser's refusals; the key of each kind built over
  DuckDB's C++ API (tables, file tables with their storage, files); every
  refusal's what, why and fix.
- **Python tests through `sq.`**, one vertical slice per input kind, each
  proving: it is read (the right rows and schema); it is read in place (no
  temporary table made, but for a stream); its key changes on each in-place
  change the kind allows (a pandas cell, a Polars `replace_column`, a numpy
  write, a table `UPDATE`, a file rewritten) and stays on equal data; a
  stream reads the same rows twice; its registration is released when the
  `Source` goes. No public function reads an input until G3 and G5 (`learn`,
  `train`), so these tests call a private binding, `sqlearn._native.read`, as
  the old tests called the private `_inputs.read` (the agent's call; no API
  change). Then `set_config` and `get_config` as the old tests had them,
  rewritten for the new seam, never run from `old_python/` (ADR 0073).
- **Test-only packages**: Polars and pyarrow join the `test` dependency group
  (pandas and numpy are there), moved by hand (ADR 0086); the runtime stays
  sqlearn, its DuckDB and numpy (ADR 0005). Where a package has no build for a
  place (Windows arm64), its tests are skipped there, listed in the same
  commit.
- **Remote inputs** are not tested over the network (ADR 0006): a URL's path
  is proven with DuckDB's reading of a local file through the same code.
- **Fuzzing** (ADR 0065): the size parser and the string rule over random
  text; no crash, only refusals.
- **Validation** (ADR 0016): G2 computes no number a user reads. The hash's
  properties (a changed value, a moved row, a renamed column each change the
  key) are tested, not validated.
- Sanitizers and the hardened library, as every group; Windows builds and runs
  G2's C++ and Python tests.

## 5. What changes elsewhere

- **An ADR for G2's decisions**, written in the build's first commit: sqlearn
  supports everything DuckDB supports, in and out (Tomas); the approach (A);
  the session; the input rule and the string rule; the stream's copy; the data
  key's rule, **amending ADR 0076**'s data part and **ADR 0029** (a
  cursor's relation accepted), their status lines pointing to the new ADR.
- `docs/architecture/engine-inventory.md` (G2 built), `tests/public_api.txt`,
  the package's `__init__`, the API docs of `sq.set_config` and
  `sq.get_config`, `GLOSSARY.md` where new terms appear.
- `old_python/`: `_config.py`, `_memory.py`, `_inputs.py` and their tests
  deleted when what replaces them lands (ADR 0073).
- `pyproject.toml` and `uv.lock` (Polars and pyarrow for the tests), #82 and
  `HANDOFF.md`.

## 6. Left to the builder

- The C++ groups, files and names (for example `session`, `inputs`,
  `memory`), and how the bindings expose `Config` and `Source`.
- Whether duckdb-python's source registry and connection state serve as
  §4.2 says; where they do not, the old design in C++, said in the plan.
- The exact list of stream kinds, from DuckDB's classification, each with its
  twice-read test.
- The plan's order of tasks, written with superpowers:writing-plans.

## 7. Done when

- `sq.set_config` and `sq.get_config` answer through `sq.` as the old Python
  did, from C++, recorded in `tests/public_api.txt`, the bindings holding no
  logic; every kind of §4.2 is read and keyed as §4.3 says.
- The C++ tests, the Python tests, the fuzzing and the sanitizers pass.
- G2's old Python and its tests are deleted from `old_python/`; §5's documents
  updated; `just verify local` and `just loop` pass, and GitHub on the five
  places after the push, on Tomas's word.
