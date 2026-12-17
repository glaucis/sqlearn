---
type: spec
tags: [change-detection, data-key, hashing, duckdb, metadata, session, inputs, native-engine]
summary: "Design spec for issue #115: sqlearn asks the cheapest question first to know whether an input's data changed (a count of writes for DuckDB tables, the file system's facts for local files) and hashes only when in doubt, never giving a stale answer."
related: [docs/questions/archived/change-detection-metadata.md, docs/adr/0100-g2-the-session-and-inputs.md, docs/adr/0076-the-learning-store-and-its-keys.md, docs/specs/archived/native-engine-g2-session-and-inputs.md, engine/src/session/keys.cpp, engine/src/session/reading.cpp, engine/src/bindings/inputs.cpp, GLOSSARY.md]
qmd: {metadata: {type: spec, tags: [change-detection, data-key, hashing, duckdb, metadata, session, inputs, native-engine], archived: false}}
mdindex: [qmd=09d235]
---
# Knowing that data changed: the cheapest question first

Archived 2026-12-17: all six parts are built; what it describes lives on in
[ADR 0101](../../adr/0101-knowing-that-data-changed.md), the glossary and issue
#115.

Status: approved by Tomas (2026-12-16: "Approve"); designed with him on
2026-12-16, case by case. Amended by him the same day: remote files stay
hashed (§4.3, B2). Issue
[#115](https://github.com/glaucis/sqlearn/issues/115). The research it rests on:
[change-detection-metadata.md](../../questions/archived/change-detection-metadata.md).
Amends G2's data key
([ADR 0100](../../adr/0100-g2-the-session-and-inputs.md), spec
[§4.3](native-engine-g2-session-and-inputs.md)).

## 1. Why

sqlearn keeps what each step learned in the learning store (ADR 0076), so a
notebook cell run again, or a search's folds and trials, never learn the same
thing twice. For that it must answer one question on every `learn`, `train`
or search call: *is this the same data as last time?* A wrong "yes" is a
stale answer, the one failure that matters.

G2 answers it with a **content hash** for everything but local files: always
right, but one full read of the data on every call, even when nothing
changed. For a table of 100 GB that is minutes a call (an estimate; never
measured), and for a remote file a download a call.

Tomas's words:

- 2026-12-15, on the issue: "Before we implement any hash. We could try to
  find any other different meta data we can retrieve and see if data has
  changed."
- 2026-12-16: "create spec where we could see data changes without using
  hashing"; his own split of the inputs: data "persistent as a table inside of
  duckdb", or external, where it is "a file" or lives in memory "like pandas
  or polars"; and for each, "can we ... store some timestamp or any other
  information like meta data and that way see if it has changed? No need to
  hash all of it."
- His worry: "if user dataset is like 100GB ... it will be slow?"
- On testing: "we will need to test all these cases fro a1 to e1 in all
  possible scenarios and most extreme edge cases. most bizarre and unique".

## 2. Goals, non-goals, anti-goals

**Goals**

- **The one rule: ask the cheapest question first, hash only when in doubt.**
  For each kind of input, a sign that costs no read of the data decides where
  one exists; the content hash decides whenever the sign is missing, moved or
  ambiguous.
- A DuckDB table nobody wrote to and a local file nobody touched are
  recognised **without reading them**.
- Every case below (A1 to E1) has its rule, its tests and its bizarre
  scenarios, on the five places.
- One ADR saying how sqlearn knows that data changed, per kind, and why each
  sign is exact.

**Non-goals**

- No new public API: `sq.` is unchanged.
- The learning store itself is G5's. This work changes how G2's key is found,
  not what the store does with it.
- Frames in memory (pandas, numpy, Polars, Arrow, dicts and lists), streams
  and Polars LazyFrames keep today's hash (§4.4, §4.5).
- Remote files, and tables of another kind of database, keep today's hash
  (§4.3, §4.2): what lives where sqlearn's DuckDB has no control is hashed.
- The six later parts of §7 are named here and built later, each measured
  first.
- No benchmark is run by this work without Tomas's go-ahead (ADR 0072).
- A write that lands between the moment the key is taken and the learning
  pass is as today, not this spec's.

**Anti-goals** (a failure even if it runs)

- **A stale answer**: data that changed, read as unchanged, by any path, on
  any place. Learning again when nothing changed is allowed (a cost, counted
  by the tests), never the reverse.
- A sign that can come back to an earlier value used as a key: an address in
  memory, a block id, a size that resets.
- Keeping the user's data alive, or copying it, to recognise it (ADR 0076).
- A request to anything but the address the user passed (ADR 0006).
- Private internals of DuckDB, pandas or Polars used where a public way
  exists.

## 3. Approaches

Three ways were weighed for the whole of it.

| | What | Trade-off |
|---|---|---|
| **A. A sign first, the hash when in doubt** (chosen, Tomas, 2026-12-16) | Per kind, a cheap sign that only moves forward or is tied to the content; the hash kept as the check and the fallback | No read in the common case; never stale. The first `learn` of a table still hashes once, so that a later doubt can be checked against it |
| B. A sign alone, no hash | When the sign moved, learn again without checking | No hash anywhere, but a write to another table of the database makes sqlearn learn again for nothing; Tomas chose A for this: "agreed. first." |
| C. The hash for everything, made faster | Today's rule, with a quicker hash | Still one read a call; solves none of the 100 GB worry |

For frames in memory no sign exists (§4.4), so the choice there was the hash
or learning again on every call; Tomas chose the hash for each of C1 to C5.

## 4. Decisions

### 4.1 The data key stays; a remembered sign finds it

The data key G2 gives (ADR 0100) keeps its meaning and, for everything that
is hashed, its form: `("content", scheme, rows, hash, schema)`. Equal content
is still one key, whatever its kind, and every key stays stable for saving
(G11).

What is new is a **memory of signs** in the session, process-wide and under
its lock: for a source, the sign it had when its key was last computed, and
that key. On a read:

1. The sign is read, **before** the data.
2. The sign equals the remembered one: the remembered key is given. Nothing
   is read.
3. Otherwise (no memory, the sign moved, or doubt): the key is computed by
   today's hash, and the sign and key are remembered, unless the doubt
   forbids it (§4.2).

Reading the sign first makes the one race safe: a write between the sign and
the data puts new data under an old sign, which costs one needless hash
later, never a stale answer.

The memory holds signs and keys, never data, and no reference to the user's
objects. After a restart it is empty, so the first read of each source
hashes, as today.

### 4.2 Group A: data inside DuckDB

**The sign: a count of writing commits, per attached database** (the "write
count"). DuckDB keeps no version or last-changed time for a table, and
nothing in SQL closes the gap (the research, §1). But every write, of every
kind and from every connection, must be committed, and every commit passes
one function of DuckDB that calls a public extension hook. sqlearn registers
there and adds one to the database's count for each commit that wrote to it.
The count only goes up, so no earlier value can come back.

How the hook counts, as the trial showed it (the research, "The trial", T1):
a transaction that changed nothing is freed during the commit, before the
hook runs, so the hook never reads the per-database transactions there. It
counts the meta-transaction's `ModifiedDatabase()` (DuckDB lets one
transaction write to one attached database, and the temporary database is
left out of it), and the writes each statement's end notes while the
transactions still live (the temporary database's); a rollback forgets what
was noted. It saw every write path the trial tried (SQL's `INSERT`,
`UPDATE`, `DELETE`, `TRUNCATE`, `ALTER`, `DROP` and `CREATE`, `CREATE INDEX`,
`COPY FROM`, `MERGE`, both appenders, the C API, explicit transactions, other
connections, writes to an attached file, and duckdb-python's paths), and no
read, setting, variable, rollback or failed write. ~~`nextval` in a plain
`SELECT` advances a sequence with no count moved: no table's data changes,
and a view calling it is in doubt anyway.~~ *Corrected (2026-12-17, part 6):*
as built, `nextval` in a plain `SELECT` moves its database's count by one,
the sequence's write being a commit that wrote (`test_writes.cpp`, "each
committed write moves its database's write count"): a needless hash of that
database's tables, never a stale key; the trial's form of the hook saw no
move (T1). Not tried: `IMPORT DATABASE`,
`COPY FROM DATABASE`, an extension's own writes; part 3's tests add them.

| # | Case | Rule |
|---|---|---|
| A1 | A table of an in-memory database | The write count of its database, with the sign's common parts (below); a table that is not a bare scan (a generated column) counts every attached database, as a view |
| A2 | A table of a database file | The same; a file attached again is hashed once (§4.2, A2's note) |
| A3 | A temporary table | The write count of its connection's temporary database, with the sign's common parts; not a bare scan: every attached database, as a view |
| A4 | A view | The write counts of every database attached to the connection, its temporary one included, with the sign's common parts |

**The sign's common parts, as built (part 3).** Every sign of group A also
holds the connection's settings (all of `duckdb_settings()`) and variables
(all of them, typed), an instance-wide settings generation that every
statement able to set a setting or a variable moves, and DuckDB's own
settings version; a setting or variable changed and changed back is seen. A
table is hashed by its resolved, fully qualified name and filed by its
identity and a digest of those settings and variables, so two connections
with different settings keep two entries and connections with equal settings
share one. A table whose bound plan is not a bare scan (a generated column,
whose expression is bound again at every read) and every view count every
database attached to the connection, its temporary one included, since a
name inside them can be bound again through the search path.

For all four (Tomas, in his words: "if counter ... has not changed... we
know what to do"; "if it changed... we check hash... if hash is same again we
have values ... if hash changed - recalculate all"):

- Count the same: the remembered key. Nothing read.
- Count moved: the table is hashed. The same hash: its learned values are
  reused. Another hash: everything that read it is learned again. Either way
  the new count is remembered, so the next call reads nothing.

The count is per database, so a write to `customers` sends `sales` to the
hash once; that is the price of approach A, and a count per table is a later
part (§7).

**Doubt.** In each of these the sign is not trusted, the key is hashed, and
**nothing is remembered**:

- The read happens inside a transaction the user left open on the
  connection. Its own unsaved writes are visible to it and not counted; and
  its snapshot may be older than the count, so remembering the hash under the
  count would give a stale answer once the transaction ends.
- The database is not DuckDB's own storage opened by this process: a SQLite,
  PostgreSQL or MySQL database attached through an extension, a lake or a
  remote catalogue. Another program can write there without DuckDB's commit.
  (The agent's addition, put to Tomas on 2026-12-16 with remote files; it
  stands under his "hash all remote... simple and safe.")
- The database is a file attached read-only **on Windows**. On macOS and
  Linux the trial lifted this doubt (T5): on one machine DuckDB's lock keeps
  every other process from writing a file attached read-only, as one
  attached read-write (APFS, the Linux machine's own disk, virtiofs).
  Windows was not tried.
- ~~A file another machine can write~~: not a doubt. **Tomas, 2026-12-16:**
  "if i hold connection, no one els can connect to same duckdb database. it
  is one only": sqlearn trusts DuckDB's lock while a file is attached. The
  trial showed another machine writing a file the Mac held over a shared
  folder (T5); that case is an accepted gap, filed as an idea,
  [#117](https://github.com/glaucis/sqlearn/issues/117).
- sqlearn cannot say which database a commit wrote to.

**What a name means.** The memory is filed by the table DuckDB resolves the
name to (database, schema, table), resolved on every read, so `USE` or a
temporary table appearing over a real one of the same name (A3) reaches
another entry (the bound plan names it as database, schema and table, shown
by the trial, T4). The database's identity must be a value never used again in
the process (not a pointer, not a name): detaching one file and attaching
another under the same name is another database.

**A2, the time the file was closed.** The count starts from zero when a file
is attached, so a file attached again is another database: its tables are
hashed once, then keyed by the new attachment's write count, whatever
happened to the file while it was not attached. While the file is attached
DuckDB's lock keeps other programs on the same machine from writing it (shown
by the trial, T5; another machine over a shared folder: Tomas's accepted gap,
#117).

*Withdrawn (2026-12-17):* the first design of A2 kept, for a file attached
again in one process, the facts of the file and of its `.wal` file (§4.3) and
the checkpoint number in the file's header, and recalled the key when all were
the same. It was built on the branch and withdrawn before merge (part 3,
Task 5): the facts are read at the path, while DuckDB reads the file it has
open, and the two can be different files. A copy of the same database (the
same identifier and checkpoint number, edited apart) renamed over the path
while it was attached left the second copy's facts filed under the first
copy's data, and a later attachment recalled that stale key. A later part may
bring the recall back by capturing the path's file identity when the hook
first sees the attachment.

**The identity, as the trial showed it (T3):** (an id sqlearn gives each
DuckDB instance when it installs the hook; the attachment's `oid`). DuckDB
hands every attachment, temporary databases included, an `oid` from one
counter per instance that only goes up; the address of an attachment was
reused in 19 of 20 rounds, and five instances shared one `oid` for
`memory`.

**A4, a view.** DuckDB records no list of a view's tables, so sqlearn has
DuckDB bind the view **again on every read** and collects what the plan
reads, through views inside views. The sign is the list of sources the
binding resolved, each with its own sign, and the write count of every
database attached to the connection, its temporary one included (a view
redefined is a write there, and any object created anywhere moves a
count). So a name that now means another table, or a view replaced in
another database, is seen. The view is trusted by signs only when **every**
source is a table of A1 to A3 (or a file of §4.3) and nothing in it can
answer differently without a write: a function that moves by itself
(`random()`, `now()`, a sequence), a user's own function (a Python function
is taken as able to change, whatever it declares), a table function, or
anything else folded at bind but a variable (below) and a macro (whose
database's count is in the sign, T7). The test is a list of what
is allowed, not of what is refused: a plan node or function sqlearn does not
know is doubt. Its memory is filed by the view's query text, **the
connection's settings** (all of them: a chosen list would drift from
DuckDB's), since a setting changes an answer without a write (the time
zone, the search path), and **the connection's variables**
(`duckdb_variables()`, all of them), since DuckDB folds `getvariable` into a
plain constant when it binds (the trial, T8), so a variable changed under a
view is seen only there. Any `SET VARIABLE` sends every view to the hash
once. Anything sqlearn cannot name: the hash, as today.
(The binding on every read and the allowed list are the agent's calls, from
the review, under Tomas's "in any doubt, hash".)

**What the trial found for A4 (T7, T8).** The bound plan, read with an
explicit stack, names every table through views across databases; the views
on the way leave no node, but the binder's `StatementProperties::read_databases`
names their databases. Read the bound plan, not the optimized one, which folds
`now()` and `current_setting` into constants. **Refuted as written:** DuckDB
folds `getvariable` into a plain constant at bind, which a list of what is
allowed cannot refuse, and `SET VARIABLE` moves no count and is no setting,
so a view holding a variable would be trusted after it changed. **Tomas,
2026-12-16: "Add the variables"**
([change-detection-trial.md](../../questions/archived/change-detection-trial.md),
question 2): the connection's variables join the settings in the view's
memory (above), and A4 follows its rule.

**sqlearn's own writes** (a stream's copy, anything a later group stages) go
to its private database, so they never move the count of a user's database.

### 4.3 Group B: files

**B1, a local file or glob.** Already keyed without a hash (real path, size,
modification time). Tomas: "we can keep also more meta data like file size in
bytes and etc... why not?" The key of each matched file becomes every fact
the file system keeps that stays the same while the data does:

| Fact | What it catches |
|---|---|
| Real path | Another file |
| Size in bytes | Most rewrites |
| Modification time, in nanoseconds | A rewrite of the same size |
| Change time, which the system sets and no tool can set back | A modification time put back (`cp -p`, `rsync -t`, `touch -d`) |
| Creation time, where the system has one (Linux's through `statx`) | A file deleted and made anew; not on NTFS, which gives a file made anew under the same name within seconds the old one (the trial, T13) |
| Identity number (inode, or Windows' file index) and device | A file swapped for another by rename; ext4 gives a deleted file's number to the next one at once (T13), so it catches a rename, not a new file |
| For Parquet: the footer's row count and each column's statistics | A further cheap fact; no data is read |

The last-read time stays out: it moves when anyone reads the file, sqlearn
included. The list of matches is part of a glob's key, as today.

**The "too fresh" rule** (git's racy rule). A file whose modification or change
time lies within a margin of the moment sqlearn looked could be written again in
the same clock tick with every fact unchanged. Such a file's key holds a hash of
its bytes beside its facts, and keeps that form for as long as its facts stay
the same; a file not fresh when first read has the facts alone. On a later read
of a file learned fresh, with the facts the same, the bytes are hashed once more
with the file no longer fresh; from then on the memory gives the key for those
facts with no read. After a restart, or for a saved pipeline, the memory is
empty, so a key holding a bytes' hash is found again by hashing the bytes once.

*Amended (2026-12-17, as built in part 4, the controller's ruling):* after a
restart a file not fresh then is keyed by its facts alone, with no read, so a
saved key holding a bytes' hash differs from today's and the pipeline learns
once more, its warning saying the bytes were hashed when saved and are not
now (task 0 of part 6; it says the bytes differ only when both keys hold a
hash and the hashes differ). That
costs one learning pass, never a stale answer (§8 allows a restored file
reading as changed). G5 and G11 inherit an obligation: their lookup of a saved
key may hash the file's bytes once when the saved entry holds a bytes' hash
and its facts equal today's, and take the saved key when the hashes agree, to
avoid that relearn.

The margin is never narrower than the file system's time step and is 10 seconds
where that is unknown (DuckDB's own margin for its file cache). The trial (T13)
shows why it matters: on Windows, ReFS and NTFS alike, 2000 same-size rewrites
in a loop shared 25 to 32 modification times, the change time with them, so a
rewrite within one tick leaves every fact the same; on macOS and Linux every
rewrite had its own. Setting the modification time back moved the change time
on all five file systems tried. The facts are
read before the file and again after it; if they differ, the file changed during
the read and nothing is remembered.

**B2, a remote file: hashed, as today.** Tomas, 2026-12-16, after the
approval: "i would say hash all remote... simple and safe. and users will
usually download datasets... so that way it will become local and that we
have covered pretty well." A remote file (`https://`, `s3://` and the like)
keeps G2's content hash: read on every call, always right, no new code and
nothing taken on a server's word. A user who repeats calls on a large remote
file downloads it once and passes the local path, which is B1.

Trusting the server's version tag (ETag) was designed, then set aside as a later
part (§7): it cannot be tested here against a real store, and "never a stale
answer" must not rest on what is untested. What the official documentation
promises for each store is recorded in the
[research](../../questions/archived/change-detection-metadata.md), "Remote
stores: what the documentation promises".

**B3, an Arrow dataset: hashed, as today.** Tomas, 2026-12-16: "Keep them
hashed"
([the trial's questions](../../questions/archived/change-detection-trial.md),
question 3). The design was the dataset's own list of files, each by B1, plus
its schema, partitioning and filter. The trial refuted it (T11): the file list,
schema and partitioning are public, but a filtered dataset lists the same files
and keeps its filter in pyarrow's private `_scan_options`, which DuckDB honours,
so sqlearn cannot tell a filtered dataset from the whole one through public
attributes. A user with files passes the folder or a glob, which is B1.

### 4.4 Group C: frames in Python's memory

| # | Case | Rule |
|---|---|---|
| C1 | A pandas DataFrame or Series | The hash, as today |
| C2 | A numpy array | The hash, as today |
| C3 | A Polars DataFrame | The hash, as today |
| C4 | An Arrow Table or RecordBatch | The hash, as today |
| C5 | A dict or list of columns | The hash, as today |

Tomas, for each: "hash". Nothing short of reading the values shows a change
(the research, §3 to §5): `df.loc[0, "a"] = 9` writes the same memory and
leaves the object, its address and its shape as they were, and nothing keeps
a mark; an address is reused by a new frame (9 of 20 Polars columns replaced
landed on the learned address); Polars and Arrow share numpy's and pandas'
memory without a copy, and an Arrow buffer can be written through Python's
buffer protocol. So ADR 0076's "Polars, Arrow: the object itself (they are
immutable)" is false, as ADR 0100 already ruled.

The other choice, learning again on every call, was put to Tomas and not
taken. A frame is never larger than memory, so its hash is one read of
memory; the faster hash of raw buffers is a later part (§7).

### 4.5 Groups D and E

- **D1, a stream:** as built. It can be read once, is copied once, and is
  hashed during the copy at no extra read; no sign exists to compare.
- **D2, a Polars LazyFrame:** as built for now (copied and hashed each
  read). A plan over files alone could be known by its text and its files,
  but that reads a Polars format Polars may change, a plan may hold frames
  and the user's own functions, and the user with files can pass the path
  (B1). A later part (§7).
- **E1, a DuckDB relation:** as a view (A4): every source by its own rule (a
  table by its write count, a view by its sources, a file by its facts, a frame
  by its hash), filed by the relation's query text and the connection's settings
  and variables. Trusted without a hash only when every source can be named and
  is unchanged; otherwise the query runs and its result is hashed.

### 4.6 The tests

Written **before** any sign replaces the hash, so they first prove today's
hash; a sign replaces the hash for its kind only when it passes them (the
issue's testing plan, 2026-12-15).

**The one rule every test checks:** whatever sqlearn reuses must equal what it
would learn from scratch in a fresh session. Until G5's store exists, in the
key's own terms: a key given from the memory equals the key a fresh session
computes by the full hash, and for a local file keyed by its facts,
bytes that differ never give an equal key. When G5 lands the same suite runs
through `learn`. Each test also counts the reads (through a test seam the
session gives), so it shows where a sign saved the work and where sqlearn
learned again for nothing.

**The matrix** is the issue's: every input kind (A1 to E1 and their
variants), every path into sqlearn, every kind of change, every size of
change, timing and threads, and generated sequences (Hypothesis in Python,
RapidCheck in C++), failing ones shrunk and kept as fixed cases.

**The bizarre cases,** each by name, gathered case by case on 2026-12-16:

- Tomas's: three tables `a`, `b`, `c`; learn from `a`; rename `a` to `d`,
  then `c` to `a`; in one transaction and in two. Also `learn("d")`, and the
  old `c` holding `a`'s exact values.
- A table dropped and another created under its name with the same row
  count.
- A value changed and changed back (A, B, A).
- A write rolled back; a write in a transaction still open at the call; a
  read through a connection whose snapshot is older than another
  connection's commit, then again after its transaction ends.
- A write from a second connection, from a cursor, from an appender, from
  the C++ API, and from another thread during a learn.
- `USE` to another schema or database; a file detached and another attached
  under its name; the same file attached twice; a file attached read-only.
- A temporary table appearing and disappearing over a real one of its name.
- A view redefined; a view over a view; a view reading a file, a frame, a
  table function, `random()`; a setting changed under a view (the time
  zone, the search path).
- A table of a SQLite database attached through its extension, written by
  another process.
- A file rewritten at the same size within the clock's step; touched
  without change; its modification time set back; replaced by rename;
  deleted and made anew; a glob gaining and losing a file; a file on a
  shared folder (the Linux machine's virtiofs).
- A remote file and a table of another kind of database: hashed on every
  read, as G2's tests already show; no sign is ever remembered for them.

**Where they run:** the five places, with the sanitizers and in the full
tier; the long generated runs and the larger-than-memory data in the weekly
tier. The metadata itself differs by place (time steps, inodes against file
indexes, Windows' change time), so no place stands for another.

## 5. The parts, in order

1. **The trial** (done 2026-12-16; its findings in the research, "The
   trial"): a throwaway C++ program and scripts, kept out of the checks,
   that show or refute each unproven point: the commit hook sees every write
   (duckdb-python's default connection, cursors, appenders, the C API, temporary
   tables, `ATTACH`ed files); a database identity never reused; DuckDB's lock on
   an attached file, read-write, read-only and over the network; a view's and a
   relation's sources from the bound plan, and what binding folds away
   (variables, macros, a user's functions); a dataset's file list and
   description;
   Windows' change time. Its findings are written into this spec and the ADR.
   **If the hook fails, group A stays hashed and the design goes back to
   Tomas.**
2. **The tests** of §4.6, proving today's hash.
3. **Group A**: the write count, the memory of signs, tables, temporary
   tables, views.
4. **Group B**: the file's facts and the "too fresh" rule (datasets stay
   hashed, Tomas, 2026-12-16).
5. **E1**: relations.
6. **The ADR and the documents** (§6).

The plan is an index with one plan a part.

## 6. What changes elsewhere

- A new ADR (0101): how sqlearn knows that data changed, the rule of §2, each
  kind's sign and why it is exact. It amends ADR 0100's data key and corrects
  ADR 0076's table (Polars and Arrow by the object; a DuckDB table by name
  and row count).
- `GLOSSARY.md`: **data key** amended; **write count** and **memory of
  signs** added.
- `docs/questions/archived/change-detection-metadata.md` archived, its answer
  here and in the ADR.
- The storage read kept for the changed-in-place warning (#50) stays as it
  is.
- `HANDOFF.md` and issue #115.

## 7. Later parts, each measured before it is built

Each needs Tomas's go-ahead for its measurement (ADR 0072) and its own short
spec.

- The hash taken during the learning pass, so the first `learn` of a table
  has no extra read. It serves a remote file too, which today is
  downloaded twice on a first call or after a change, once to hash and once
  to learn (Tomas's question, 2026-12-16; kept as it is for now).
- Only the columns the pipeline reads hashed, so a change in an unused
  column learns nothing again.
- A write count per table (DuckDB's private internals: its own trial).
- The hash of raw memory in C++ for numpy, pandas, Polars and Arrow.
- A Polars LazyFrame over files known by its files.
- A remote file known by its server's version tag, for the stores whose
  documentation promises it, tested against a real store first.

## 8. Left to the builder

- Where the memory of signs lives and how it is bounded (it holds one entry
  a source; a bound and a cleaner if it can grow without limit, ADR 0082's
  spirit).
- How the hook is installed on connections that exist and on those opened
  later, and how the database's identity is made.
- The margin per file system, within §4.3's rule.
- Which hash the bytes of a "too fresh" file get.
- The test seam that counts reads.
- How the facts-only key of a file is carried into a saved pipeline (G11
  decides its form; a restored file reading as changed is allowed).

## 9. Open questions

None from the trial: Tomas answered all three on 2026-12-16
([the trial's questions](../../questions/archived/change-detection-trial.md)).

Not measured, and offered to him without an answer yet: the
hash's cost beside a plain pass over the same table (about 1 GB, under a
minute).

## 10. Done when

- The trial's findings are written down, and each of A1 to A4, B1, B3 and E1
  either follows its rule above or, where the trial refuted it, stays hashed
  with the reason recorded.
- A table nobody wrote to and a local file nobody touched are keyed with no
  read of their data, shown by the counting tests.
- Every test of §4.6 passes on the five places; no test shows a stale
  answer.
- The ADR and §6's documents are written; `just verify local` and
  `just loop` pass, and GitHub on the five places after the push, on Tomas's
  word.
