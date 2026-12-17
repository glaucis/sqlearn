---
type: question
tags: [change-detection, trial, duckdb, data-key, views, datasets]
summary: "Three questions for Tomas from part 1 of issue #115 (the trial): a database file on a folder another machine shares, a view holding a variable, and an Arrow dataset whose filter is private."
related: [docs/questions/archived/change-detection-metadata.md, docs/specs/archived/change-detection.md, docs/plans/archived/2026-12-16-change-detection.md]
qmd: {metadata: {type: question, tags: [change-detection, trial, duckdb, data-key, views, datasets], archived: false}}
mdindex: [qmd=cd5d68]
---
# What the trial left for Tomas to decide

Answered on 2026-12-16, all three: the answers are in the
[spec](../../specs/archived/change-detection.md) (§4.2 and §4.3); archived. Part
1 of [#115](https://github.com/glaucis/sqlearn/issues/115) showed or refuted
each unproven point of the [spec](../../specs/archived/change-detection.md); the
findings are in [the research](change-detection-metadata.md), "The trial". The
commit hook works on every path a user can reach, so group A's design stands.
Three points need his word before parts 3 to 5 are planned. Each has the agent's
recommendation first.

## 1. A database file in a folder another machine shares

**What the trial showed (T5).** DuckDB's lock keeps every other process on the
same machine from writing a file sqlearn has attached, read-write or
read-only. It does nothing against another machine: with the Mac holding a
file, the Linux machine wrote it over the shared folder freely. While attached,
the Mac's DuckDB kept serving its own view; after attaching again it saw the
other machine's row. From the Mac's side the file is on its own disk, so
sqlearn cannot tell that the folder is shared (virtiofs, the one setup tried;
SMB and NFS were not tried). Until you rule, a table of a database file stays
hashed, as today.

**Example.** A notebook on the Mac learns from `sales.duckdb` in a folder that a
virtual machine also opens. The machine appends rows. The write count on the
Mac does not move.

**Recommendation: accept it, hash a file sqlearn can see is on a network
file system, and say so in the documentation.** Two machines writing one
DuckDB file is outside what DuckDB itself supports, so no key can make it
right: in the trial, while the file stayed attached, the Mac's DuckDB served
its own older view, which agrees with sqlearn's key. The file's facts would
differ at the next attach (not run). A file the Mac itself opens over SMB or
NFS has a file system type sqlearn can read, so those can be hashed; a folder
the Mac shares out cannot be seen. The other choices: hash every table of
every database file on every read (gives up group A's gain for files), or
accept the gap with no network check.

**Answered (Tomas, 2026-12-16):** "if i hold connection, no one els can
connect to same duckdb database. it is one only", and of the other machine,
"file it as an idea". sqlearn trusts DuckDB's lock: a database file's write
count stands while it is attached, read-write or read-only, as on one
machine the trial showed. A file another machine writes over a shared folder
is an accepted gap, filed as
[#117](https://github.com/glaucis/sqlearn/issues/117) (the network file system
check and the rest are there). Written into the spec's §4.2.

## 2. A view holding a variable

**What the trial showed (T8).** DuckDB folds `getvariable('k')` into a plain
constant when it binds a view, so the bound plan shows `42`, not the
variable. The spec's list of what is allowed cannot refuse a constant, and
`SET VARIABLE` moves no write count and is no setting. As written, a view
holding a variable would be trusted after the variable changed: a stale
answer.

**Example.** `CREATE VIEW recent AS SELECT * FROM sales WHERE year >=
getvariable('from_year')`; learn from `recent`; `SET VARIABLE from_year = 2020`;
learn again. Nothing sqlearn reads today says the view now means other rows.

**Recommendation: add the connection's variables to a view's sign**, beside
its settings (`duckdb_variables()`, all of them, as for the settings). Any
`SET VARIABLE` then sends every view to the hash once. Other functions that
read the session (`current_schema()`, `current_database()`, `version()`)
stay functions in the bound plan, so the list of what is allowed sees them;
what registering a Python function again does was not tried. The other
choice is to hash every view, as today, which gives up A4.

**Answered (Tomas, 2026-12-16):** "Add the variables". The connection's
variables (`duckdb_variables()`, all of them) join its settings in a view's
and a relation's memory; any `SET VARIABLE` sends them to the hash once.
Written into the spec's §4.2 (A4) and §4.5 (E1).

## 3. An Arrow dataset with a filter

**What the trial showed (T11).** A dataset's files, schema and partitioning
are public, and DuckDB reads exactly the listed files. But a filtered dataset
(`dataset.filter(...)`) lists the same files, and its filter lives only in the
private `_scan_options`; DuckDB honours it. The reviewer confirmed it on
pyarrow 26.0.1: the public `partition_expression` is `true` there, and
`filter` is only the method. Through public attributes sqlearn
cannot tell whether a dataset carries a filter.

**Example.** `ds.dataset("sales/").filter(ds.field("year") == 2025)` and the
unfiltered `ds.dataset("sales/")` give the same file list, and DuckDB reads 4
rows from one and 8 from the other.

**Recommendation: keep datasets hashed (B3 stays as today).** Reading the
private attribute would break silently with a pyarrow release; a user with
files can pass the folder or a glob, which is B1. The other choice is to read
`_scan_options` and refuse anything unexpected, with a test pinning pyarrow's
behaviour.

**Answered (Tomas, 2026-12-16):** "Keep them hashed". An Arrow dataset keeps
G2's content hash; a user with files passes the folder or a glob (B1).
Written into the spec's §4.3 (B3).
