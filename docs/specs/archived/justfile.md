---
type: spec
tags: [justfile, just, grammar, build-system, ci, testing, bazel, developer-tooling]
summary: "Archived spec for rewriting the 1,238-line justfile into small imported files under just/ with one command grammar (task, where, what, depth), covering naming rules, per-task type tables, options, and the verify command."
related: [docs/architecture/testing.md, docs/specs/archived/github-actions.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, tests/checks/test_workflows.py, validation/__main__.py, HANDOFF.md]
mdindex: [type=d4f02e, tags=a47ef8, summary=9bed0c, related=ee8bc6, qmd=b5302b]
qmd: {metadata: {type: spec, tags: [justfile, just, grammar, build-system, ci, testing, bazel, developer-tooling], archived: true}}
---
# The justfile: small files, names that say what is done, one grammar

Archived on 2026-12-08: built (#92); since part 7 of the move to Bazel (#106)
the tasks run on Bazel, see `docs/architecture/testing.md`.

Status: settled with Tomas on 2026-11-30, point by point, before any of it was
built. [Issue #92](https://github.com/glaucis/sqlearn/issues/92); the branch is
`justfile-rewrite`. Each point below is marked **agreed** (Tomas said yes, with
the date), **proposed** (the agent's, not yet answered) or **open**. A plan in
`docs/plans/` follows once the open points are closed. Built since (#92, the
plans in `docs/plans/archived/`). Replaced at the cut-over to Bazel (part 7 of
[the move](bazel.md), 2026-12-07): what each type runs (§6's tables,
their recipes and "Remembers a pass today"), the memory of a pass behind `fast`
(§5.3, §7.1, §7.2: Bazel's caches are the only memory now), `verify` (§7,
replaced on 2026-12-03 by ADR 0090), `preset=` (§5.5, now `flavor=`), and
`everywhere` (§5.1: Windows stays outside it until #89 resumes). The grammar
(§5), the files (§4) and the rules for a name (§3) stand. What runs now:
[the testing page](../../architecture/testing.md).

It draws on two proposals, `docs/questions/sqlearn-complete-setup.md` (its Part
B) and `docs/questions/justfile-restructuring-guide.md`, and departs from them
where this file says so: their verbs take target names (`just test engine
sql`), and this grammar adds the place and the depth.

## 1. Why

The justfile is one file of 1,238 lines and 96 recipes. Its recipes are named
by three different things:

| Named by | Examples |
| --- | --- |
| What it does | `fmt-python`, `test-engine`, `build-docs` |
| Which CI job calls it | `verify-mutate`, `verify-engine`, `verify-checks` |
| Which system it runs on | `verify-linux`, `ci-tools-macos`, `verify-windows-engine` |

And several words have two meanings: `fmt` formats files while `format` checks
the formatting of what changed; `verify` is the release tier and also a prefix
on recipes that are tests (`verify-mutate` is mutation testing). Tomas,
2026-11-30: "now we have some namings that have double meaning and it is
complete mix of everything"; "i am happy to spend time, and rewrite all
justfile into smaller ones".

GitHub Actions is almost wholly a caller of the justfile: each job runs one
recipe (`just verify-checks`, `just verify-linux`, `just build-package`), and
the setup action runs `just check-platform`, `just ci-tools-<system>` and
`just cache-hash`. A rename here is a rename there, in the same commit.

## 2. How the work is laid out

**Agreed** (Tomas, 2026-11-30):

1. Finish this spec.
2. Write the spec for GitHub Actions, and correct this one where the two
   disagree. Three things here exist only through the actions: a place other
   than `local`, `verify everywhere`, and `fast` on a runner, which needs the
   runner to keep its records between runs.
3. Build the justfile first. Everything `local` is built and tested on this
   Mac with no action.
4. Build the actions, which is when the other places start working.

The branches, **agreed**: `justfile-rewrite` for the justfile, cut from
`main`; a second from it for GitHub Actions; merged to `main` when all is
done.

The old names, **agreed** (Tomas: "old names... i suggest delete"): none is
kept as an alias. Tomas also wants the actions redesigned, in their own spec.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open),
with it:

- A commit that deletes a name changes what calls it in the same commit: the
  line of the workflow or the setup action, the tests, the docs. That keeps
  the call lines true and is not the redesign of the actions. Without it the
  tests that read the workflows and the justfile together
  (`tests/checks/test_workflows.py` and others) stay red for the whole branch,
  and a red test then says nothing.
- Each branch can merge alone: the first ends with `just verify local` passing
  and the workflows working.
- #89 (Windows) stays paused until the merge; its remaining recipes and jobs
  then take the new names from the start.
- Before the final merge, one whole run of the release tier on the branch,
  with Tomas's go-ahead.

## 3. The rules for a name

**Agreed** in substance (Tomas, 2026-11-30: `verify-mutate` "has to be
testing"; new names where needed):

1. A recipe is named for what it does: mutation testing is a test, whoever
   calls it.
2. A name never holds the caller (a CI job) or the system.
3. A CI job calls the real recipe, so a wrapper that exists for one job
   (`verify-mutate`) goes.
4. A word has one meaning in the whole justfile.

## 4. The files

**Agreed** (Tomas, 2026-11-30): the recipes are cut by kind of work, into
small files in a folder, each with full instructions on what its recipes do
and how.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
the files are joined by just's own `import`, which gives one namespace, as if
they were one file. No script writes a merged `justfile`: with two copies
someone edits the wrong one, and the checks that read the justfile must know
which is real.

```text
justfile              settings, imports, setup, pre-commit and verify
just/setup.just       the machine and its tools
just/fmt.just         formatting: it changes files
just/check.just       checks that read files and change none
just/test.just        the tests
just/build.just       what produces output: the engine, the wheel, the docs
just/fetch.just       the pinned downloads
just/bench.just       benchmarks and profiles
just/stores.just      caches and build folders: list, stale, clean
just/ci.just          what only a GitHub runner needs
just/release.just     making a release
just/general.just     plain commands that fit no task: stores, upgrade, compilers, crash-report
```

A file that passes about 200 lines is cut again by subject
(`test-engine.just`, `test-python.just`).

### 4.1 The documentation in each file

**Agreed** (Tomas, 2026-11-30: "in each justfile i want explicit clean
documentation, what is what and why"; the root explains the syntax, each
smaller file explains itself).

The root `justfile` opens with the grammar: the four parts and the options,
each with its words, the reading rules of §5.4, the plain commands, and where
each kind of work lives under `just/`. Someone who reads only that comment can
type any command.

Each file under `just/` opens with its own comment:

- what kind of work the file holds, and why it is a kind of its own;
- the types it gives its task, each with one line on what it runs;
- the options its recipes read, with their defaults;
- which types remember a pass, so what `fast` skips here;
- what exists on which system, where they differ.

Each recipe then has its own comment: what it does, how it works, what it
reads and writes, what can go wrong and the fix. As many lines as it needs;
the last line, the one `just --list` shows, is short.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):

- A comment says why, not only what: why a check exists, why a step comes
  before another, why a type is left out on a system.
- A test holds the documentation to the recipes: every type a task accepts is
  named in its file's opening comment, and the root's list of tasks is the
  list that exists. Documentation that can go stale without a test does.
- `just <task> local` with no type prints the same list of types, read from
  the recipes, so the help and the files cannot disagree.

## 5. The grammar

**Agreed** (Tomas, 2026-11-30), for `test` first and then for every task:

```text
just  [options ...]  <task>  <where>  <what ...>  [fast | deep | sweep]
```

| Part | The question it answers | Words |
| --- | --- | --- |
| options | with which settings | `name=value`, any number, before the task (§5.5) |
| `<task>` | what kind of work | `test`, `check`, `validate`, `fmt`, `build`, `fetch`, `bench`, `clean` |
| `<where>` | on which machine | `local`, a system, a system and a processor, `everywhere` |
| `<what>` | which pieces of that work | the task's types, one or several, or `all` |
| `<how deep>` | trust earlier passes or not | `fast` (the default, may be left out), `deep` or `sweep` |

```text
just test local python engine       two types of test, skipping what passed
just test local mutate deep         mutation testing, rerun
just test linux arm64 all           every type, on Linux arm64
just check local format lint        two checks, on the files that changed
just fmt local all                  format everything
just build local all deep           everything from source
just preset=tsan test local engine  the C++ tests on another build
```

A command reads as a sentence: `just test local mutate deep` is "test, on this
laptop, mutation, rerun everything".

"Task" here is the first word of a command. The ten checks that `just done`
runs today are also called tasks, in the code and the docs (`format`, `lint`,
`types` and the rest); under this grammar they stop being names (§7), and
until they are gone this file says "today's ten tasks" for them.

### 5.1 Where

**Agreed**: the place is always said, so nothing is guessed (Tomas: "local we
would know: on this laptop"). `local` is not `macos`: `macos` is GitHub's
macOS runner, and `local` is this machine (Tomas: "we have macos on github
actions, this is why we have local").

| Word | Means |
| --- | --- |
| `local` | this machine |
| `macos`, `linux`, `windows` | that system on GitHub's runners, every processor it has |
| a system and `arm64` or `x64` | that one processor |
| `everywhere` | every system on GitHub |

The processors are `arm64` and `x64` (**agreed**, Tomas, 2026-11-30: our own
two words, the agent's choice). They are GitHub's names for its runners. One
table in the tool maps them to what each system says (`aarch64` and `x86_64`
on Linux, `ARM64` and `AMD64` on Windows); nobody types those.

Place words narrow: `linux arm64` is less than `linux`.

A recipe runs on the machine it is started on, so a place other than `local`
starts a run on GitHub and waits for it (ADR 0083: Linux and Windows exist
only there). Three consequences:

- It runs what is pushed, not the working folder.
- It takes minutes even for a small piece: a runner starts and restores its
  cache.
- It needs a workflow that takes the place, the words and the options as its
  inputs. Today's workflow takes a job's name. That is the second branch's
  work; the justfile branch builds `local` and the shape of the rest.

### 5.2 What

**Agreed**:

- A task's types are one flat list. No type is set apart as "ordinary" or
  "heavy": each is a type of test, or of check (Tomas: "all of them is type of
  test we can run").
- Several types can be named, and they add up: `python engine` is both, one
  after the other.
- `all` is every type of that task.
- A type is always named: `just fmt local all`, never a bare `just fmt local`
  that means all.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
with no type named, the command runs nothing and prints the types the task
knows.

### 5.3 How deep

**Agreed**:

| Word | Means |
| --- | --- |
| `fast` (the default) | skip what already passed when nothing it reads has changed |
| `deep` | run the types named, or all of them, whatever happened before |

"What already passed" is decided by the inputs: a test or check is skipped
when the files it reads are byte for byte those of its last pass. This is the
selection `just done` already uses, not coverage, which in this project means
the lines the tests execute.

**Agreed** (Tomas, 2026-11-30): there is no word `complete`. "Everything,
nothing skipped" is `all deep`, and for the whole project `just verify local
deep`: one way to say each thing.

**Agreed** (Tomas's idea, 2026-11-30): `sweep` is a third depth, not a command
of its own.

| Word | Means |
| --- | --- |
| `sweep` | run everything named, as `deep` does, and compare with what `fast` would have skipped: a piece `fast` would have skipped that fails is a hole in the skipping, and the command fails |

`fast` is only safe if what it skips could not have failed. `sweep` is the
proof of that, run now and then: `just verify local sweep` for the whole
project (today's `just sweep`, minutes to an hour), or narrower, `just check
local all sweep`. A passed sweep is remembered with its date.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):
today's `sweep-stale` is no command and no depth. It only warns that the last
sweep is older than its cadence, so that warning is a line under the closing
table (§5.7) of any command, as `done` prints it today.

### 5.4 How the words are read

**Agreed** (Tomas, 2026-11-30: "last word is reserved and where is
conditional ... simple conditions"). Three checks, written once and used by
every task:

1. The first word is the place. After `linux` or `windows`, a next word of
   `arm64` or `x64` belongs to it; without one, both processors are meant.
2. The last word is the depth when it is `fast`, `deep` or `sweep`. Otherwise
   the depth is `fast` and the word is a type.
3. Every word between is a type.

For `local`, each type is run here in turn with the depth. For another place,
the same words start the run on GitHub.

What it must say plainly, so a slip never runs the wrong thing:

| Typed | It says |
| --- | --- |
| `just test local` | nothing runs; the types of `test` |
| `just test local rust` | `rust` is not a type of test; the types of `test` |
| `just test macos x64 all` | macOS has arm64 alone |

No type may be named `fast`, `deep` or `sweep`, or a system or a processor: a
test holds every task's list to that.

### 5.5 Options

**Agreed** (Tomas, 2026-11-30: "anything between just and the task is
optional parts"; several may be given).

A value that is not a place, a type or a depth is an option, written
`name=value` straight after `just`:

```text
just preset=tsan test local engine
just seconds=120 test local fuzz
just preset=tsan python=3.13 test local engine python
```

This is just's own way to set a variable of the justfile, so several may be
given in any order, each has a default, and a name the justfile does not know
stops the command before anything runs.

| Option | Default | Used by |
| --- | --- | --- |
| `dry=` | `no` | every task: `yes` shows what would run and runs nothing (§5.7) |
| `preset=` | `dev` | the C++ build and tests |
| `python=` | `3.12` | the Python tests: one version, a list (`3.12,3.14`) or `all` |
| `seconds=` | `60` | fuzzing |
| `profile=` | `no` | `bench`: `yes` records where the time goes, under samply |
| `out=` | `_site` | `build <where> site`: the folder the site goes to |

`python=` (**agreed**, Tomas, 2026-11-30: one value, a list, or all):
`python=3.13`, `python=3.12,3.14` with commas and no spaces, `python=all` for
every version the project supports. `*` and brackets are left out: the shell
reads them itself, so each would need quotes. `verify` at `deep` uses `all`.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):

- An option that no named type uses is said in one line, not passed over in
  silence (`seconds=120` on a run with no fuzzing).
- Each option is exported to the environment, so that it holds when a recipe
  starts another, and travels with the words to a run on GitHub.

### 5.6 What is outside the grammar

**Agreed** in substance (Tomas asked what the rule means, 2026-11-30, and did
not object): the four parts are for a task where something is chosen. A
command that does one fixed thing keeps its plain one-word name. `just doctor`
checks this machine's tools: there is no other place, no other piece and
nothing to skip, so `just doctor local all` would carry two words that say
nothing.

Of today's 96 recipes, about 50 become a type of a task, today's ten tasks
become the `fast` depth, the seven `verify-*` and `done` become `verify <where>`
(§7), and about 30 stay plain commands (§6.10).

How it grows, each by one small addition and no rename:

| To add | What is added |
| --- | --- |
| a type of test or check | one recipe and one word in that task's list |
| a task | one recipe that reads its words as §5.4 says, and its list |
| a system or a processor | one word of `<where>`, and a runner for it |
| a memory for a type that has none | nothing in the grammar: `fast` already means it |

### 5.7 Around the grammar

**Agreed** (Tomas, 2026-11-30: "Yes, all four"), proposed by the agent when
Tomas asked for improvements.

1. **The reading of the words is a small Python module with its own tests**,
   beside the project's other tools, not bash inside the justfile: logic in a
   recipe body cannot be tested, and must also run under Git's bash on
   Windows. Each type stays a recipe in its file with its full comment; the
   module only decides which to call.
2. **`dry=yes` shows what a command would do and runs nothing**: each piece,
   whether it would run or be skipped, and why (`just dry=yes verify local`).
   It is today's `affected`, which then needs no name of its own.
3. **Every command ends with a table of what happened**: each piece, passed,
   failed or skipped with the reason, and its time. Skipping is never
   invisible. Every piece runs even when an earlier one fails, and the exit
   code is the first failure's, as `done` does today.
4. **A place other than `local` refuses to run on work that is not pushed.**
   It runs what is pushed, so with uncommitted or unpushed changes it stops
   and says so; when it starts, it prints the run's address on GitHub.

## 6. Each task

Each table was gone through with Tomas on 2026-11-30.

### 6.1 `test`

Gone through with Tomas on 2026-11-30.

| Type | What it runs | Today's recipe | Remembers a pass today |
| --- | --- | --- | --- |
| `python` | the Python tests with pytest, in three passes: the quick ones in parallel, those that must run alone, then the slow ones | `test`, `test-all`, `test-python-versions` | yes |
| `engine` | builds the C++ and runs its tests, and the tests that must fail to compile | `test-engine`, `test-engine-changed` | yes |
| `sql` | builds DuckDB's test program with the sqlearn extension and runs the SQL tests | `test-sql`, `sql` | yes |
| `sanitize` | the C++ tests under each sanitizer | `sanitize` | no |
| `leaks` | the C++ test programs of the release build under macOS's leak tool | `leaks-engine` | no |
| `fuzz` | fuzzes each target for `seconds=` | `fuzz` | never: each run tries new inputs |
| `mutate` | mutation testing with Mull | `mutate-engine` | no |
| `coverage` | both coverage gates: the C++ lines (95 %) and the Python's | `coverage-engine`, and the gate inside `test-all` | no |

Three recipes become one type each (`python`, `engine`, `sql`): their variants
differed only in "what changed" or "everything", which is the depth.

**Agreed** (Tomas, 2026-11-30): `coverage` is one type that means both gates.
Coverage is a measurement, not a way of skipping: which share of the code's
lines the tests execute, from a build with counters compiled in, failing below
the gate. All tests can pass while it fails, when code is added with no test.
It has nothing to do with `fast`, and takes a depth like any type.

For a type that remembers nothing, `fast` and `deep` do the same thing until
it is given a memory (§7.1); the grammar does not change when it is.

**Agreed** (Tomas, 2026-11-30: "ok"), so `test` has the eight types above:

- `hooks` (today's `test-hooks`) is no type: the hook tests are pytest tests
  in one folder, and `python` runs them.
- `audit` (today's `audit-groups`) is no type: it checks the claims the
  skipping relies on, which is what the depth `sweep` is for, so `sweep`
  includes it.
- Inside the Python tests each test is marked "fast" or "slow", which is
  another meaning than the depth `fast`, and shows in reports and in
  `validation/tests.json`. The marks become `quick` and `slow`.

Where each type exists today, as the recipes are and not as a decision:

| Type | This Mac | Linux | Windows |
| --- | --- | --- | --- |
| `python`, `engine` | yes | yes | yes |
| `sql` | yes | yes | no |
| `sanitize` | four sanitizers | three | one (address) |
| `leaks`, `mutate`, `fuzz`, `coverage` | yes | no | no |

### 6.2 `check`

Gone through with Tomas on 2026-11-30. It never changes a file: it reports and
fails.

`check` takes every place, like every task (§6.9). Tomas first ruled it local
alone, then, the same day, that a rule with exceptions costs more than typing
the place: nobody has to run `just check linux format`, and nothing forbids
it.

The names are the agent's to choose (Tomas: "will leave for you to select
them"). Each says what is checked, not which tool checks it.

| Type | What it checks | Tools | Today's recipe |
| --- | --- | --- | --- |
| `format` | that every file is already formatted (Python, Markdown, C++, CMake) | ruff, rumdl, clang-format, gersemi | `format` |
| `lint` | the lint rules of the Python and the Markdown | ruff, rumdl | `lint-python`, `lint-markdown`, `lint` |
| `spelling` | the spelling, in every file | typos | `check-spelling` |
| `typing` | the Python type annotations | ty, then mypy strict | `check-types`, `check-types-mypy`, `types` |
| `docstrings` | the docstrings, each against its function's signature | numpydoc, pydoclint | `check-docstrings`, `check-docstring-args`, `docstrings` |
| `analysis` | the C++, for bugs and bad patterns | clang-tidy, the static analyser | `tidy-engine` |
| `includes` | that each C++ file includes exactly the headers it uses | include-what-you-use | `iwyu-engine` |
| `headers` | that every C++ header builds by itself | CMake | `headers-alone` |
| `links` | that every link in the Markdown names a file that exists | the links test | `links` |
| `libraries` | that every library, submodule, tool and package has a verdict on the libraries page, and no row is left for one that is gone | a test of the page | none |
| `lockfile` | that `uv.lock` matches `pyproject.toml` | uv | `check-lockfile` |
| `secrets` | that no key, token or password is in a commit | gitleaks | `check-secrets` |
| `devdata` | that the package never mentions the development data | a search | `check-no-devdata` |
| `stubs` | that the type stubs match the built engine | nanobind's stubgen | `check-stubs` |
| `commits` | that each commit message has the project's form | commitlint | the commit hook alone |
| `attribution` | that no commit carries a `Co-Authored-By` or "Generated with" line | a search of the messages | none |
| `workflows` | the GitHub workflow files, for mistakes and for security weaknesses, before they run | actionlint, zizmor | none |
| `leftovers` | that no `[DEBUG-...]` log line was left in | a search | none |
| `files` | no merge-conflict marker, very large file, `.DS_Store` or stray whitespace | a search | in part |
| `vulnerabilities` | every locked dependency against the public lists | `uv audit` | none |

The last six are new (Tomas, 2026-11-30, for the checks on each push:
`docs/specs/archived/github-actions.md`, §5.2); `vulnerabilities` runs weekly
there.

Why three names changed: `types` would read "the types of check are format,
lint, types", one word for two things, so it is `typing`; `iwyu` is a tool's
initials, so it is `includes`; `tidy` is half a tool's name and sounds like
formatting, so it is `analysis`.

`fmt` is cut by language and `check` by what is checked: there is one
formatter for each language, and a check like `spelling` covers every language
at once. A language word after a check (`check local lint python`) is left out
until it is wanted.

`pre-commit` stays a plain command, the hook's: `lint`, `typing` with ty
alone, `spelling`, the docstrings' signatures, `devdata`, `lockfile` and
`secrets`, on the files going into the commit.

**Agreed** (Tomas, 2026-11-30: "yes... they are build"): the checks of what a
build made are part of the build (§6.5), not types of `check`. `check-wheel`
and `check-licences` read a built wheel, and a wheel differs by system: the
Linux one compiles in a library the Mac's does not (jemalloc).

### 6.3 `validate`

**Agreed** (Tomas, 2026-11-30, choice A): validation is a task of its own, not
a type of `test`.

A test asks whether the code behaves as written. A validation runner asks
whether sqlearn's numbers are right: it computes each result with sqlearn and
compares it with an exact value (exact fractions, or arithmetic of very high
precision) and with the reference libraries, and writes every case to a
results file. A failed sqlearn case blocks the merge (ADR 0016).

Its types are the areas of the library, one for each runner (`metrics`,
`preprocessing` and so on). `fast` reruns a runner when a file it imported
changed since it passed (today's `validate`), `deep` reruns every one named
(today's `validate-all`). `verify` includes it.

There are no runners today: the 24 of the old Python library are in
`old_python/`, never run, and the list in `validation/__main__.py` is empty.
The first arrives with the rewrite's first group, so until then `just validate
local all` runs nothing and says so.

### 6.4 `fmt`

Gone through with Tomas on 2026-11-30; **agreed**. It changes files, and the
depth makes no difference: there is nothing to skip.

| Type | What it formats | Tools |
| --- | --- | --- |
| `python` | the Python: ruff's safe fixes, then formatting | ruff |
| `markdown` | the Markdown prose, wrapped at 80 columns | rumdl |
| `engine` | the C++ and the CMake files | clang-format, gersemi |

### 6.5 `build`

Gone through with Tomas on 2026-11-30; **agreed** ("agree with all").

`deep` builds from source: for the module that is DuckDB again, minutes.

| Type | What it builds | Where it goes | Today's recipe |
| --- | --- | --- | --- |
| `engine` | sqlearn's own C++ and its test programs, with one CMake preset (`preset=`); no DuckDB | `engine/build/<preset>/` | `build-engine` |
| `module` | the Python module: DuckDB compiled with sqlearn's C++, what `import sqlearn` loads | `build/<tag>/` and the environment | none: uv builds it unasked |
| `package` | the wheel, then checks it and its licences | `dist/` | `build-package`, `check-wheel`, `check-licences` |
| `docs` | the documentation site, running the examples written in the docs as tests | `docs/_build/` | `build-docs`, `docs` |
| `site` | the same site laid out for GitHub Pages: under `dev/`, a redirect at the root | the folder `out=` names, `_site` by default | `build-site` |
| `stubs` | the type stubs, written from the built engine | `src/sqlearn/_native.pyi` | `stubs` |
| `api` | the list of public names, one a line | `tests/public_api.txt` | `api-snapshot` |

- `module` is new as a name. Today no recipe builds it: uv builds it the
  first time a command needs it, minutes with no word of explanation. With
  the type, "rebuild the project from source" has a command, `just build
  local module deep`, and `all` means all.
- A wheel is never built without being checked. `package` builds the wheel,
  then checks its tags, the one module inside and that it imports, and that
  every library compiled into it is listed and allowed. It fails when either
  check does, so no command takes a wheel's path.
- `stubs` and `api` write a file that is committed, not an output that is
  thrown away. They stay here: a task of their own for two files is not worth
  a word. Each has a check that fails when its file is out of date (`check
  local stubs`; a test for the API list).
- `docs` runs tests too: the examples written in the documentation are
  executed, and the build fails when one gives a wrong answer. They need the
  docs build, so they stay inside it.

### 6.6 `fetch`

Gone through with Tomas on 2026-11-30; **agreed**. `fast` skips a download
that is there; `deep` downloads it again and checks its digest.

| Type | What it fetches | Used by |
| --- | --- | --- |
| `mathjax` | MathJax and its fonts | the docs |
| `inventories` | Python's and DuckDB's docs indexes | the links in the docs |
| `mull` | Mull and its LLVM plugin | mutation testing |

### 6.7 `bench`

Gone through with Tomas on 2026-11-30; **agreed**. A type is a benchmark's name;
there are four today, `bench_buffer`, `duckdb_builds`, `bench_hardening` and
`gram` (Phase 2's, sqlearn_gram against DuckDB's own SQL).
One task replaces five recipes:

| Today | Under the grammar |
| --- | --- |
| `bench <name>` | `just bench local <name>` |
| `bench-engine`, every C++ benchmark | `just bench local all deep` |
| `bench-queue`, every benchmark out of date, measured only on an idle machine | `just bench local all`: `fast` is "those out of date" |
| `benchmarks-due`, which lists those out of date and runs none | `just dry=yes bench local all` |
| `profile <name>`, which records where the time goes | `just profile=yes bench local <name>` |

Whatever the words, no benchmark runs without Tomas's go-ahead (ADR 0072):
the grammar says which would run, not who decides.

### 6.8 `clean`

Gone through with Tomas on 2026-11-30; **agreed**. No depth.

| Type | What it removes | Today's recipe |
| --- | --- | --- |
| `stale` | the build folders and environments not used for 14 days | `clean-stale` |
| `builds` | every build folder and tool cache; the next build starts from nothing | `clean` |
| `caches` | the GitHub caches no rule keeps | `clean-github-caches` |

`stores-stale`, which prints what is stale and removes nothing, is `just
dry=yes clean local stale`.

**Agreed** (Tomas's idea, 2026-11-30: "can we make it also cleanup like cache
in github actions? keep last build... the one that is green?"): `stale` also
removes uv's cached builds of sqlearn, which today nothing removes (#93). uv
keeps one built copy for every commit built, 630 of them and 8.2 GB when
they were deleted by hand that day. The rule is the caches' rule (the
actions' spec, §6.5): the newest is kept and the older ones go. uv does not
know which build was green, so "green" is said by `verify`: when `just verify
local` passes, the builds older than the one it ran on are removed, with
nothing typed. `clean local stale` does the same on request, keeping the
newest.

Between two green runs the failed builds stay (**agreed**, Tomas,
2026-11-30: "we will be keeping each failed copy till we fix it... that way
we can see what and how was failing"): they are the builds being fixed. On
GitHub a failed run stores nothing, since its runner is thrown away.

**Agreed** (Tomas, 2026-11-30: "Yes, both"), so that a long stretch with no
green run cannot fill the disk
again (Tomas: "happy to keep some of builds locally, but not 40GB"): at most
ten copies are kept at any time, the oldest going first; a copy is about 13
MB, so the bound is about 130 MB. And since a kept build does not hold the
words of its failure, each command's closing table (§5.7) is also written to
a small log beside the checks' records, kept by the same rule.

### 6.9 Every task takes every place

**Agreed** (Tomas, 2026-11-30: "it is easier to type where instead of making
20 exclusions").

No task is held to `local` by a rule. `check`, `fmt`, `fetch`, `bench` and
`clean` take a place like `test` and `build`, so the grammar has no list of
exceptions to remember or to keep up.

Two things are not exceptions of the grammar, and are said plainly when met:

- A type that is not set up on a system (`just test linux leaks`): a fact
  about that type today, listed in its table.
- A command that is allowed and seldom useful (`just fmt linux all` formats a
  copy on a runner that is then thrown away). The grammar does not judge it.

What `verify` runs on a runner is the actions' spec's to say
(`docs/specs/archived/github-actions.md`, §5.2): Tomas, later the same day, that
the checks are done here before the commit and need not run again there on an
ordinary run.

### 6.10 What stays a plain command

Gone through with Tomas on 2026-11-30; **agreed**.

**A recipe exists only when a person or a workflow types its name.** Anything
else is a step inside the module that reads the words (§5.7), run by itself
where it belongs.

| Command | What it does | Today |
| --- | --- | --- |
| `setup` | makes a fresh checkout ready | `setup` |
| `doctor` | checks this machine's tools | `doctor` |
| `stores` | prints every cache and build folder with its size | `stores` |
| `upgrade` | upgrades the locked dependencies, then runs `verify local` | `upgrade-dependencies` |
| `compilers` | prints which C++26 features each compiler here has | `probe-cxx26` |
| `crash-report <file>` | reads a crash report | `crash-report` |
| `pre-commit` | what the commit hook runs | `pre-commit` |
| `verify <where>` | everything, at a depth (§7) | `done`, `verify`, `verify-*` |

Five of today's recipes are steps no one types. In a justfile a step shared by
two recipes has to be a recipe of its own, so they pile up in the list as if
they were commands. They stop being recipes (Tomas, 2026-11-30: "they can be
included in tasks where they belong and executed automatically"):

| Today's recipe | Becomes |
| --- | --- |
| `compiler-stamp` | written before any task that builds or tests |
| `build-tools` | installed before the lockfile check and the upgrade |
| `checkable-tree`, `place`, `remember-tree` | the start and the end of `verify` |

A test exists today only to hold every recipe that runs checks to calling
`compiler-stamp` first. When the step runs by itself, that slip cannot be
made.

The recipes that only a GitHub workflow calls (the runner's tools, the
platform check, the cache's hash, MSVC's environment, the release checks) are
named in the actions' spec (§2, step 2).

## 7. `verify`, and what becomes of `done`

**Replaced on 2026-12-03 by
[ADR 0090](../../adr/0090-the-build-and-the-checks-move-to-bazel.md)**: the
agreement below that `verify` always means everything, run when work is done.
The checks run in two tiers instead: by change at every commit, and in full only
on Tomas's word. Until the cut-over to Bazel, `just verify local` still holds
the release proofs and runs only on his word; after it, `just verify local` is
the by-change tier and `just verify local deep` the full one
([the Bazel spec](bazel.md), §5). The text is kept as the record of
2026-11-30.

**Agreed** (Tomas, 2026-11-30):

- `just done` goes as a word: it says when to run it, not what it does.
  `just verify local` takes its place.
- `verify` always means everything: every check, every type of test, the
  docs. It takes a place and a depth and no `<what>`.
- No word such as `daily` sets the slow tools apart. Each of them learns to
  skip instead (§7.1).

```text
just verify local           everything; each piece runs only if what it reads changed
just verify local deep      everything, nothing skipped: the release proof
just verify linux           the same on Linux, both processors
just verify everywhere      the same on every system
```

`verify` is a fixed list of the tasks above and holds no logic of its own:
`check`, `test`, `validate` and `build`, each with `all` and the depth given. It
keeps today's memory of a passed tree: on a tree that already passed in this
place it runs nothing and says so.

It replaces `verify-linux` and `verify-windows`, which today are a smaller
tier under another name: each place runs the parts that exist there and names
those it leaves out.

**Agreed** (Tomas, 2026-11-30: "i agree with all", to the proposals still open):

- `verify` does not run `fmt` (a proof checks the formatting and never changes
  a file) and does not run `bench` (ADR 0072).
- `pre-commit` stays a plain command: the fast checks on the files going into
  a commit, run by the hook.
- The depth has one default for every task, `fast`. No task chooses its own:
  `deep` runs only when it is typed.

Today's ten tasks (`format`, `lint`, `links`, `docstrings`, `types`, `tidy`,
`test`, `sql`, `validate`, `docs`) stop being names: each is a type of `check`,
`test` or `build`, or the task `validate`, and "only what changed" is the
default depth.

### 7.1 The slow tools learn to skip

**Replaced on 2026-12-03 by
[ADR 0090](../../adr/0090-the-build-and-the-checks-move-to-bazel.md)**: the
sanitizers, the leak check, fuzzing, the coverage gate and mutation are the full
tier, run only on Tomas's word, not pieces of every `verify`. The skipping built
here stays until the cut-over, when Bazel's own record of what is up to date
replaces it ([the Bazel spec](bazel.md), §5 and §6.9). The text is kept
as the record of 2026-11-30.

**Agreed** (Tomas, 2026-11-30, choice A).

Today `done` leaves out the sanitizers, the leak check, fuzzing, the coverage
gate and mutation testing because none remembers a pass: each runs from the
beginning every time, tens of minutes together. With them in, a one-line
Python change would take half an hour to verify.

Each gets a record of what it passed on, as the C++ tests have: when the C++
group it works on has the fingerprint of its last pass, it is skipped. A
change to Python then skips all five in a moment, and a change to a C++ group
runs them for that group, which today nothing does before the release tier.

| Tool | `fast` | `deep` |
| --- | --- | --- |
| sanitizers, leak check, coverage, mutation | skipped when the group's fingerprint is that of its last pass | runs |
| fuzzing | skipped when the fuzzed code did not change | fuzzes again: each run tries new inputs |

This is a step of its own in the plan, after the files and the grammar. Until
it is done `just verify local` runs the five whole each time, and the narrower
commands (`just check local all`, `just test local python engine sql`) are the
everyday ones.

### 7.2 What the build decided

Built on 2026-11-30. Points the text left open or that its letter would have
got wrong, each the agent's and **proposed**: Tomas has not been asked.

- **`verify` leaves out three types of `build`**: `stubs` and `api` write files
  that are committed, and §7 says a proof changes none; `site` repeats `docs`.
  `check local stubs` and the API's own test say when one is out of date.
- **`package` remembers a pass**, which §6.5 does not say. Without it every
  `verify local` would build a wheel, minutes. With no wheel in `dist/`, or
  another than the one that passed, it always builds.
- **`fuzz` with a `seconds=` of its own always fuzzes**, and that is remembered
  as no pass: a second of fuzzing is not a minute's.
- **A failure drops the pass it contradicts**, at every depth, and a tree that
  failed is passed no more: the next `fast` never skips a failure just seen.
- **`verify` with an option that changes what is tested is no pass of the
  tree**: it is never skipped and never remembered.
- **`mutate` reads the groups as text**, not by their fingerprints alone (§7.1):
  `mull.yml` names a survivor by its line and column, which a comment moves.
- **`links` also checks that each command the docs name exists.**
- **`out=` takes a folder the site made, a new one or an empty one**, since it
  is emptied first.
- **`vulnerabilities` is in `check all`, so in every `verify`**: **agreed**
  (Tomas, 2026-11-30: "Keep it in verify"). It asks the network, so `verify`
  fails offline, and on a new advisory with no change of ours; that was put to
  him. The weekly run on GitHub stays beside it (the actions' spec, §5.2).
- **A sweep that has the Python tests in it ends with the audit** of the groups'
  claims (§6.1), narrowed or whole.
- **The versions past 3.12 remember nothing**: they run every test each time, as
  today.
- **`runner` and `release` take a word each** and stand apart from the grammar
  (the actions' §8).
- **A private recipe is a step**, and one named `_<task>-<type>` is that type.
  `[metadata]` holds its options, its systems and whether it remembers.

## 8. Open

1. **What exists where.** §6.1 has the table for `test`. The other tasks'
   tables, and the message for a pair that does not exist (`just test linux
   leaks`), come with the actions' spec, which decides what each system runs.
2. **The long shell bodies** (`fuzz`, `leaks-engine`, `doctor`,
   `fetch-mathjax` and others): programs of 30 to 60 lines inside the
   justfile. Moved to script files, each recipe is one line and the program
   can be linted and tested. A second piece of work, after the split.
3. **The actions' spec** (§2, step 2) is a first draft,
   `docs/specs/archived/github-actions.md`. It names the recipes only a workflow
   calls (§6.10), and the two specs are reconciled before anything is built.

Closed on 2026-11-30 and kept here for the record: the module that reads the
words goes in `validation/` beside the other tools (Tomas: "A then C").
Moving every tool out of `validation/` into a folder of its own, so that the
word means only "checking the numbers", is later work, listed in
`HANDOFF.md`.

## 9. What the repository holds the justfile to

How the new tests read the justfile (the actions' spec, §6.7): as data, from
`just --dump --dump-format json`, which gives every recipe with its
parameters, attributes and comment whichever file holds it; and the module
that reads a command's words is tested with hypothesis, already in
`uv.lock`, over every order and slip of words. `just doctor` names actionlint
and zizmor as needed, not optional, from the commit that adds the `workflows`
check.

To carry into the plan; read from the brief's section B5 and the tree, and to
be made again before the work starts.

- The selection counts `justfile` among the inputs of every task (`SETTINGS`
  in `validation/_checks.py`). `just/*.just` joins it in the commit that makes
  the folder, or a recipe edited there reruns nothing.
- The selection knows the ten tasks by name (`validation/_checks.py`). Types
  that replace them change it and its tests, not only the justfile.
- Five test fixtures copy `justfile` alone into a scratch repository; they
  must copy `just/` too.
- Several tests find a recipe in the justfile's text, or stand in for recipes
  by their present names.
- `tests/checks/test_workflows.py` (60 tests) holds the workflows to the
  recipes they call.
- The pre-commit hook runs `just pre-commit` on an export of the index, so
  `just/` must be tracked before the first commit that needs it.
- On Windows the justfile's shell is Git's bash, and a value given for some
  systems only stops the whole justfile loading on the others.
