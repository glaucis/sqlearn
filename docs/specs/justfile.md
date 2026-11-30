---
type: spec
tags: [justfile, recipes, naming, test-grammar, ci, refactor]
summary: "Draft spec for splitting the 1,238-line justfile into kind-based files with consistent recipe names and a `just test <where> <what>` grammar."
related: [docs/questions/sqlearn-complete-setup.md, docs/questions/justfile-restructuring-guide.md, docs/adr/0083-linux-and-windows-on-github-alone.md, validation/_checks.py, tests/checks/test_workflows.py]
mdindex: [type=d4f02e, tags=e8ae8a, summary=94e4a5, related=90435e]
---
# The justfile: small files, names that say what is done, one grammar

Status: a draft, in discussion with Tomas since 2026-11-30. Nothing here is
built. [Issue #92](https://github.com/glaucis/sqlearn/issues/92); the branch is
`justfile-rewrite`. Each point below is marked **agreed** (Tomas said yes, with
the date), **proposed** (the agent's, not yet answered) or **open**. A plan in
`docs/plans/` follows once the open points are closed.

It draws on two proposals, `docs/questions/sqlearn-complete-setup.md` (its Part
B) and `docs/questions/justfile-restructuring-guide.md`, and departs from them
where this file says so.

## 1. Why

The justfile is one file of 1,238 lines and 96 recipes. Its recipes are named
by three different things:

| Named by | Examples |
| --- | --- |
| What it does | `fmt-python`, `test-engine`, `build-docs` |
| Which CI job calls it | `verify-mutate`, `verify-engine`, `verify-checks` |
| Which system it runs on | `verify-linux`, `ci-tools-macos`, `verify-windows-engine` |

And several words have two meanings: `fmt` formats files while `format` checks
formatting of what changed; `verify` is the release tier and also a prefix on
recipes that are tests (`verify-mutate` is mutation testing). Tomas,
2026-11-30: "now we have some namings that have double meaning and it is
complete mix of everything"; "i am happy to spend time, and rewrite all
justfile into smaller ones".

GitHub Actions is almost wholly a caller of the justfile: each job runs one
recipe (`just verify-checks`, `just verify-linux`, `just build-package`), and
the setup action runs `just check-platform`, `just ci-tools-<system>` and
`just cache-hash`. A rename here is a rename there, in the same commit.

## 2. How the work is laid out

**Agreed** (Tomas, 2026-11-30):

1. A branch for the justfile alone, `justfile-rewrite`, cut from `main`.
2. From it, a second branch for GitHub Actions.
3. When all is done, merged to `main`.

**Proposed**, with it:

- The justfile branch also changes the `just <name>` lines in the workflows
  and the setup action, and nothing else there, so that everything still runs.
  The shape of the workflows is the second branch's.
- Each branch can merge alone: the first ends with `just done` passing and the
  workflows working.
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
4. `verify` means one thing: the release tier.

## 4. The files

**Agreed** (Tomas, 2026-11-30): the recipes are cut by kind of work, into
small files in a folder, each with full instructions on what its recipes do
and how.

**Proposed**: the files are joined by just's own `import`, which gives one
namespace, as if they were one file. No script writes a merged `justfile`:
with two copies someone edits the wrong one, and the checks that read the
justfile must know which is real.

```text
justfile              settings, imports, setup, the tiers (pre-commit, done, verify)
just/setup.just       the machine and its tools
just/fmt.just         formatting: it changes files
just/check.just       checks that read files and change none
just/test.just        the tests and the test tools
just/build.just       what produces output: the engine, the wheel, the docs
just/fetch.just       the pinned downloads
just/tasks.just       what `done` is made of, and the selection
just/bench.just       benchmarks and profiles
just/stores.just      caches and build folders: list, stale, clean
just/ci.just          what only a GitHub runner needs
just/release.just     making a release
```

A file that passes about 200 lines is cut again by subject
(`test-engine.just`, `test-python.just`).

How a file is written, **proposed**: it opens with a comment that explains the
family. Each recipe has as many comment lines as it needs (what it does, how,
what it reads, what can go wrong), and the last line, which is the one
`just --list` shows, is short.

Which recipe goes in which file, with its new name where it has one, is the
table the agent gave on 2026-11-30; it moves into the plan once the grammar
below is settled, since the grammar changes which recipes exist.

## 5. The grammar of `test`

**Agreed** (Tomas, 2026-11-30: "i like it"), except where marked.

```text
just test <where> <what ...> [complete]
```

The place is always said: nothing is guessed (Tomas: "local we would know: on
this laptop").

### 5.1 Where

| Word | Means |
| --- | --- |
| `local` | this machine |
| `macos`, `linux`, `windows` | that system on GitHub's runners, every processor it has |
| a system and `arm64` or `amd64` | that one processor |
| `everywhere` | every system on GitHub (**proposed**: the word) |

Place words narrow: `linux arm64` is less than `linux`.

A recipe runs on the machine it is started on, so a place other than `local`
starts a run on GitHub and waits for it (ADR 0083: Linux and Windows exist
only there). Three consequences:

- It tests what is pushed, not the working folder.
- It takes minutes even for a small test: a runner starts and restores its
  cache.
- It needs a workflow that takes the runner and the words as its inputs.
  Today's workflow takes a job's name. That is the second branch's work; the
  justfile branch builds `local` and the shape of the rest.

### 5.2 What

Each word names one group of tests. Words add up: `fast mutate` is more than
`fast`.

| Word | Runs |
| --- | --- |
| `fast` | every ordinary test: Python, C++, SQL |
| `python`, `engine`, `sql` | one of those alone |
| `mutate` | mutation testing |
| `sanitize`, `leaks`, `fuzz`, `coverage` | each of the other heavy tools |
| `all` | everything above |

```text
just test local fast            tests only
just test local fast mutate     tests and mutations
just test local mutate          mutations only
just test local all             everything
just test linux arm64 mutate    mutations only, on Linux arm64
just test everywhere all        everything, everywhere
```

### 5.3 `complete`

By default a test that passed on exactly the same inputs is not run again.
`complete`, last, turns that off (Tomas, 2026-11-30: "it runs all tests even
if they have been tested").

```text
just test local fast              the ordinary tests, skipping those that passed
just test local fast complete     every one of them
just test local all complete      every kind, every one: the full proof
```

What remembers a pass today:

| Kind | Remembers | So `complete` |
| --- | --- | --- |
| Python tests, C++ group tests, SQL tests | yes | makes a difference |
| Sanitizers, leaks, coverage, mutation | no: they run whole | changes nothing yet |
| Fuzzing | never: each run tries new inputs | changes nothing |

On GitHub a runner starts with no memory of earlier passes, so everything
there runs whole today. Whether a runner keeps its records is the second
branch's question (the brief's A10).

## 6. Open

1. **A bare `just test`.** Proposed: it runs nothing and prints the words that
   can be used. The other choice: it means `just test local fast`.
2. **The other verbs.** Whether `check`, `build` and `fmt` take the same
   `<where> <what>` shape, and which of their words exist.
3. **The ten tasks** (`format`, `lint`, `links`, `docstrings`, `types`,
   `tidy`, `test`, `sql`, `validate`, `docs`): each runs its check only on
   what changed since it passed, and they are the other half of the double
   meanings (`fmt` and `format`, `docs` and `build-docs`). Proposed: they stop
   being bare names and become the words of two verbs, `just changed lint
   types` and `just full lint types`. With §5.3 the same thing may be better
   said as `complete`; to settle together.
4. **`verify`.** Today the Mac's `verify` is the whole release tier, and
   `verify-linux` and `verify-windows` are a smaller one (this platform builds
   and its tests pass). With §5 they may all become a place and a list of
   words; what `verify` then is needs saying.
5. **What exists where.** Mutation testing and the leak check are set up for
   macOS alone. A pair that does not exist (`just test linux leaks`) must say
   so plainly.
6. **The old names.** Kept as hidden aliases for a time, or removed in the
   same commits. About 210 lines outside the justfile say an old name (tests,
   docs, workflows, messages).
7. **The long shell bodies** (`fuzz`, `leaks-engine`, `doctor`,
   `fetch-mathjax` and others): programs of 30 to 60 lines inside the
   justfile. Moved to script files, each recipe is one line and the program
   can be linted and tested. A second piece of work, after the split.
8. **Where `crash-report` lives**: it fits no kind of work.
9. **The processors' names.** GitHub says `X64` and `ARM64`, Linux says
   `x86_64` and `aarch64`, Windows `AMD64`. §5.1 uses `amd64` and `arm64`; one
   table must map them.

## 7. What the repository holds the justfile to

To carry into the plan; read from the brief's section B5 and the tree, and to
be made again before the work starts.

- The selection counts `justfile` among the inputs of every task (`SETTINGS`
  in `validation/_checks.py`). `just/*.just` joins it in the commit that makes
  the folder, or a recipe edited there reruns nothing.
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
