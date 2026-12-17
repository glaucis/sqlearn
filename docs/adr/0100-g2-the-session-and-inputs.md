---
type: adr
tags: [duckdb, session, inputs, data-key, memory-budget, native-engine, hashing, learning-store]
summary: "ADR 0100 decides G2 of the native engine: a process-wide C++ session, DuckDB-supported inputs read in place via duckdb-python, a content-hash data key for the learning store, and the memory budget, with listed departures from the old Python."
related: [docs/adr/0076-the-learning-store-and-its-keys.md, docs/adr/0029-relations-from-another-connection-are-refused.md, docs/adr/0101-knowing-that-data-changed.md, docs/specs/archived/native-engine-g2-session-and-inputs.md]
mdindex: [type=0fc814, tags=de81dc, summary=fce45c, related=f2b2eb, qmd=7b81a1]
qmd: {metadata: {type: adr, tags: [duckdb, session, inputs, data-key, memory-budget, native-engine, hashing, learning-store], archived: false}}
---
# 0100: G2, the session and the inputs

Status: accepted (2026-12-15). Tomas, 2026-12-15: "yes start g2"; the spec: "I
approve". Amends [ADR 0076](0076-the-learning-store-and-its-keys.md) (its data
key: Polars and Arrow by the object, a DuckDB table by name and row count) and
[ADR 0029](0029-relations-from-another-connection-are-refused.md) (a relation of
a cursor of the session's database is accepted). Amended by
[ADR 0101](0101-knowing-that-data-changed.md): its data key (a sign read first,
the hash only in doubt; a local file by every fact). The spec:
[native-engine-g2-session-and-inputs.md](../specs/archived/native-engine-g2-session-and-inputs.md).

## Context

G2 is Phase 4's second group (#82): which DuckDB connection sqlearn computes
in, how much memory it may use, how what the user passes becomes a relation,
and a key telling the learning store (G5) whether the data changed. It
replaces `_config.py`, `_memory.py` and `_inputs.py` of the old Python with C++
and thin bindings (ADR 0070, 0073). The public API is kept as it was ("Keep
api. We can change it any time.", 2026-12-14).

## Decision

- **Everything DuckDB supports, in and out** (Tomas): "user can pass all as it
  can pass to duckdb !"; "in sqlearn we use duckdb which will be bundled in. so
  it means user will have duckdb installed from us, so that way user has to
  have fully featured duckdb plus on top sqlearn ! so we need support all that
  duckdb supports in and out". The rule binds G3's output kinds too: sqlearn
  hands back every form DuckDB gives (a relation, pandas, Polars, Arrow, numpy,
  the files DuckDB writes). Extensions: "keep it", ADR 0061 as it stands: no
  download by sqlearn, and one the user installs works.
- **Approach A: inputs are read through duckdb-python's own reader** (its
  replacement scan, source registry and connection state, in the same binary),
  not a list of kinds of sqlearn's own, which would drift from DuckDB's.
  Rejected: sqlearn recognising each kind (B), the old modules kept in Python
  (C, against ADR 0070).
- **The session**: one process-wide session in C++ holds `out`, `connection`
  and `memory` and sqlearn's own connection, under one lock; its own
  connection is made through duckdb-python, its `memory_limit` half the budget.
  `memory` is parsed by DuckDB's own parser. `sq.set_config`, `sq.get_config`
  and `Config` keep the old names, defaults and messages.
- **Reading in place**: an object in memory is read where it is, no copy. **A
  stream** (an Arrow reader, a scanner, a capsule), which can be read once, is
  copied on its first read into a table of one private in-memory database
  attached to the connection (G4's `__sqlearn_feed` shares it), hashed as it is
  copied, dropped with its `Source`. Nothing else is copied.
- **The string rule**: a table or view of that name on the connection if one
  exists, otherwise what `FROM '<string>'` reads (any format DuckDB or an
  installed extension reads, a glob, a URL), replacing the old list of
  `.parquet`, `.csv`, `.json`. A table wins over a file.
- **The data key** (amended by [ADR 0101](0101-knowing-that-data-changed.md): a
  sign read first, the hash only in doubt) (Tomas: "so yes, i believe answer is
  hash... simple?"; to "everything is read in place, everything in memory is
  hashed, only a stream is copied": "yes"): every input is hashed, the row count
  and DuckDB's hash of each row with its row number (and the sign of each float
  zero, which DuckDB's hash does not see; every NaN stays one value; the bytes
  of each VARCHAR, whose hash follows its collation, so under NOCASE 'A' would
  be 'a'; and the text's bytes of each INTERVAL, HUGEINT, UHUGEINT, UUID and
  DECIMAL past 18 digits, whose hash DuckDB makes symmetric in their parts, and
  of each LIST, MAP, STRUCT, UNION and ARRAY, whose hash gives an empty and a
  NULL list or map, or a struct of NULLs and a NULL struct, one value), with the
  column names and types, and the number of the hashing's scheme, raised
  whenever sqlearn hashes another way or DuckDB's hash changes under it, so an
  old key reads as sqlearn's change, not the data's:
  `("content", scheme, rows, hash, schema)`; except a local file or glob (G2:
  each file's real path, size and modification time; since ADR 0101, B1, every
  fact its file system keeps). A table of a database file is hashed too: its
  block ids are reused by DuckDB after enough updates and checkpoints, so its
  storage is no key (#115); the storage is read only for the changed-in-place
  warning (#50). Remote files are hashed too. Every key is now stable, so the
  old connection token is unneeded. This amends ADR 0076, whose Polars and Arrow
  objects were trusted as immutable (they are not: `insert_column`,
  `replace_column`) and whose DuckDB table key, a name and a row count, missed
  an `UPDATE`.
- **A relation of a cursor is accepted** (ADR 0029 amended): DuckDB's Python
  refuses only a relation of another database or a closed connection, and
  "all that duckdb supports" decides.
- **The memory budget** as the old `_memory.py`, every message kept, in a
  DuckDB-free group `engine/src/memory` (physical memory by `sysctl`, `sysconf`
  with cgroup v2, `GlobalMemoryStatusEx`).

## Consequences

Three calls of the plan's, against the spec's letter, his to overrule:

- The Python-touching C++ lives in `engine/src/bindings`, where G1's bridge
  is, not in a second library; the rules stay in `memory` and `session`, tested
  in C++.
- Windows runs the memory group's C++ tests and every Python test, not the
  session library's C++ tests: no DuckDB-linked test program is built there.
- No fuzz target for the size parser and the string rule: both hand their text
  to DuckDB; RapidCheck properties over random text cover them instead.

The key holds each row's number, so it follows the order a relation gives its
rows (the controller's ruling, Tomas agreeing: "do what is best for now"). A
relation with no fixed order, such as a JOIN without ORDER BY, may get a new key
each read: never a stale answer, but sqlearn learns again what it learned
before. The user's fix is an ORDER BY over a unique key; a key free of the
order is #116.

The hash reads the data once per `learn`, `train` or search call; its cost is
not measured (about one simple aggregate pass), and G3 may fold it into the
learn pass. Polars and pyarrow join the `test` group only.

## Departures from the old Python, Tomas's to overrule

Found while building G2; each is pinned by a test.

- A refusal's message is in `UserError`'s What, Why and Fix form (the old words
  split across it), not the old one-line text.
- **The size parser is DuckDB's** (`DBConfig::ParseMemoryLimit`). It takes
  what the old refused: long unit names (`8 gigabytes`, `1 kilobyte`),
  exponents (`1e3 B`, `1E3MB`) and text after the unit (`8GB junk` is 8 GB).
  It refuses what the old took: a bare number as text (`"8"`), `PB` and `PiB`
  in any case, and a size past 64 bits (`99999999999 TB`). Negative, `none` and
  `null`, which DuckDB reads as "no limit", are refused as not a size. An int
  `memory=` needs no parser, and one of 2^64 or more is refused. The full
  comparison of 61 texts is in the part 1 build notes
  (`.superpowers/sdd/2026-12-15-native-engine-g2-part-1/task-2-report.md`).
- The budget is computed in integers, so it may differ from
  `int(0.8 * physical)` by one byte.
- `connection=` of anything but a DuckDB connection is a `TypeError`; the old
  stored anything.
- **Equal content is one key** whatever its kind or connection: the old keyed a
  table by its connection, so two connections' equal tables were learned
  apart. Every key is stable in any process.
- A table of a database file is read whole for its key until #115.
- Polars LazyFrames are copied once, as streams.
- A stream is refused inside the user's open transaction.
- `__sqlearn_feed`, the private database a stream is copied into, is attached
  per database instance, so every connection to it sees it in
  `duckdb_tables()`: a reserved name.
- A pandas Series and Polars need pyarrow in DuckDB; none exists for Windows
  arm64, and one Windows skip list serves both Windows places, so Windows x64
  skips the pyarrow tests too.
- A changed table is described by its row count, then its columns, then "its
  values differ" (the old text said "its storage differs": the key is now the
  content).
- Xcode 27.3 (27C47) is accepted beside 27.2 (commit `dc1e0e2e`), and the
  locked LLVM's macOS module map takes the SDK's `usr/include` as textual
  headers (commit `4cbacfd0`).
