---
type: guide
tags: [justfile, just, build-system, refactoring, recipes, ci, tooling]
summary: "An archived step-by-step guide for restructuring a 957-line justfile into verbs, targets, axes and tiers with imported files and alias-based backward compatibility, including tested behaviour changes and pitfalls."
related: [just/setup.just, just/check.just, just/test.just, just/build.just, just/release.just]
mdindex: [type=83ca68, tags=5deab4, qmd=da0f85, summary=ee297f, related=919963]
qmd: {metadata: {type: guide, tags: [justfile, just, build-system, refactoring, recipes, ci, tooling], archived: true}}
---
# Restructuring the justfile: verbs, targets, axes, tiers

Archived on 2026-12-08: carried out by the justfile spec (#92), itself archived;
superseded by the move to Bazel (#106).

How to turn the current `justfile` (87 recipes in one 957-line file) into a
small set of commands that take arguments, without changing what any recipe
runs. Do the steps in order. Each step ends with a check and can be its own
commit.

The just snippets here were run with just 1.59.0. Section 11 says exactly what
was tested and what was not.

## 1. What you get

```console
$ just                                  # the menu: ten everyday recipes, and every verb's targets
$ just setup

$ just fmt                              # format everything
$ just fmt python engine                # only these
$ just check                            # the checks of every commit
$ just check types tidy iwyu            # any check-* recipes
$ just test                             # the tests that changed
$ just test engine sql hooks            # any test-* recipes
$ just build engine docs
$ just fetch mathjax mull

$ just preset=tsan test engine          # the same recipe on another build
$ SQ_PRESET=tsan just test engine       # the same, from the environment (a CI job)
$ just each preset=dev,tsan test engine # once per value
$ just each python test-python          # once per Python of the matrix
$ just each python each preset=dev,release test engine    # nested: a matrix

$ just pre-commit                       # tiers: fixed sets of the above
$ just done
$ just verify                           # one name; its own recipe on macOS and on Linux
```

Every recipe still runs by its own name, which is how one takes arguments:
`just test-engine release`, `just test-sql --all`. Every old name keeps working
until you remove it (step 4).

The number of recipes does not go down (`just --list` shows 88 after, 86
before): each tool still needs its recipe. What goes down is the number you
type and remember, ten. What stops is the growth: a new system, version,
compiler or build flavour becomes a value, not a recipe.

## 2. The idea

| Part | What it is | In the file |
| --- | --- | --- |
| Target | one tool on one thing | a recipe named `<verb>-<target>`: `fmt-python`, `test-engine` |
| Verb | one kind of work on the targets named | a one-line recipe that runs `<verb>-<target>` for each |
| Tier | a fixed set, from every commit's to the release's | a recipe that is only a list of dependencies |
| Axis | where or how: the preset, the Python, later the compiler | a variable read from the environment and exported; `each` repeats a recipe over its values |

The names are the registry. `just test leaks` works because a recipe is named
`test-leaks`; no list has to be kept in step with it.

## 3. Rules

Keep to these when you add anything later. They are what stops the file from
growing back.

1. A name says what is done, never where. No system, version, compiler or
   preset in a recipe's name: those are axis values or per-system variants.
2. One recipe per tool and target, named `<verb>-<target>`.
3. A verb holds no logic. It runs the targets named, or its usual ones.
4. An axis is a variable whose default comes from `SQ_<NAME>` in the
   environment and which is exported again under that name. A recipe parameter
   that picks a point on an axis defaults to the axis.
5. Anything repeated over values goes through `each`. No hand-written loop over
   presets or versions.
6. A difference between systems is a variant of the same recipe (`[macos]`,
   `[linux]`) or a value per system, never a second name.
7. A tier is a list of dependencies. If it needs a shell body, the logic
   belongs in a target.
8. One spelling for a recipe calling just: `{{ just }}`.
9. The comment line directly above a recipe is its text in `just --list`. For
   the menu's recipes keep that line short and put the detail in the comment
   lines above it.
10. A rename leaves the old name behind as a hidden alias until nothing calls
    it.

## 4. Why `import`, not `mod`

Modules (`mod test`) would give `just test engine` for free, but in just 1.59
a module cannot use another module's recipes or variables, each module has its
own settings, and a module's variable can only be overridden by its path
(`test::preset=tsan`). So an axis could not be shared, and `test-engine` could
not depend on `build-engine`. `import` splits the file while keeping one
namespace, which is what axes and dependencies need.

## 5. Before starting

just 1.56 or later is needed:

| Used here | Needs just |
| --- | --- |
| `[macos]` / `[linux]` on a variable or an alias | 1.56 |
| `set minimum-version` | 1.55 |
| `just --list --group` (the menu) | 1.47 |

Record the starting point, so every step can be compared with it:

```sh
just --version                                    # 1.56.0 or later
git switch -c justfile-verbs
mkdir -p /tmp/jb/show
just --summary | tr ' ' '\n' | sort > /tmp/jb/names
for r in $(just --summary); do just --show "$r" > "/tmp/jb/show/$r"; done
```

Throughout: move a recipe by cutting and pasting it with the comment and
attribute lines above it. Do not retype a body. A body changes only where a
step lists the edit.

## 6. The files

```text
justfile              settings, imports, axes, the menu, setup, the verbs, each, the tiers
just/setup.just       doctor, compiler-stamp, sync-build-tools
just/check.just       fmt-* and check-*
just/test.just        test-*, and fetch-mull with the Mull pins
just/build.just       build-*, fetch-mathjax and fetch-inventories with the MathJax pins
just/tasks.just       checks, tasks, the task recipes, full, and what done is made of
just/maintain.just    bench*, profile, probe-cxx26, crash-report, upgrade-dependencies, clean
just/release.just     check-release-tag, check-release-assets, release-assets, ci-tools
just/compat.just      the old names
```

The root comes to about 250 lines and reads top to bottom as the list of what
can be typed. No other file passes 200.

The split is the one optional part. `import` is flat, so the same recipes work
in a single file, and nothing else in this guide depends on it.

Order inside the root: `set shell`, `set minimum-version`, the imports, the
axes, the shared values (`just`, `llvm_root`, `llvm`), `default`, `setup`, the
verbs, `each`, the tiers.

## 7. The names

Renamed (the old name stays as a hidden alias, step 4):

| Old | New | Reason |
| --- | --- | --- |
| `lint-python` | `check-python` | reachable as `just check python` |
| `lint-markdown` | `check-markdown` | same |
| `tidy-engine` | `check-tidy` | same |
| `iwyu-engine` | `check-iwyu` | same |
| `headers-alone` | `check-headers` | same |
| `fuzz` | `test-fuzz` | reachable as `just test fuzz` |
| `sanitize` | `test-sanitize` | same |
| `leaks-engine` | `test-leaks` | same |
| `coverage-engine` | `test-coverage` | same |
| `audit-groups` | `test-audit` | same |
| `mutate-engine` | `test-mutate` | same |
| `test` (the recipe) | `test-changed` | `test` becomes the verb; `just test` alone still runs this |
| `test-python-versions` | `test-python` with `each` | the loop becomes `just each python test-python` |
| `stubs` | `build-stubs` | reachable as `just build stubs` |
| `api-snapshot` | `build-api-snapshot` | same |
| `benchmarks-due` | `bench-due` | beside `bench-engine`, `bench-queue` |
| `build-tools` | `sync-build-tools` | it is setup, and `build-*` now means a build target |
| `ci-tools-macos`, `ci-tools-linux` | `ci-tools` | one name, a recipe per system |
| `verify-linux` | `verify` | same |
| `matrix` (the variable) | `pythons` | the list `just each python` looks for |

Where each recipe lives, by its final name:

- `justfile`: `default`, `setup`, `fmt`, `check`, `test`, `build`, `fetch`,
  `each`, `pre-commit`, `done`, `verify` (two), `verify-checks`,
  `_verify-checks`, `verify-engine`, `verify-mutate`
- `just/setup.just`: `doctor`, `compiler-stamp`, `sync-build-tools`
- `just/check.just`: `fmt-python`, `fmt-markdown`, `fmt-engine`,
  `check-python`, `check-types`, `check-types-mypy`, `check-markdown`,
  `check-spelling`, `check-lockfile`, `check-docstrings`,
  `check-docstring-args`, `check-tidy`, `check-iwyu`, `check-headers`,
  `check-stubs`, `check-no-devdata`, `check-secrets`, `check-licences`,
  `check-wheel`
- `just/test.just`: `test-changed`, `test-hooks`, `test-all`, `test-python`,
  `test-engine`, `test-engine-changed`, `test-sql`, `test-fuzz`,
  `test-sanitize`, `test-leaks`, `test-coverage`, `test-audit`, `fetch-mull`,
  `test-mutate`
- `just/build.just`: `build-engine`, `build-package`, `build-stubs`,
  `build-api-snapshot`, `fetch-inventories`, `fetch-mathjax`, `build-docs`,
  `build-site`
- `just/tasks.just`: `format`, `lint`, `links`, `docstrings`, `types`, `tidy`,
  `sql`, `docs`, `validate`, `validate-all`, `full`, `affected`, `sweep`,
  `sweep-stale`, `checkable-tree`, `place`, `remember-tree`
- `just/maintain.just`: `bench-engine`, `bench-due`, `bench`, `bench-queue`,
  `profile`, `probe-cxx26`, `crash-report`, `upgrade-dependencies`, `clean`
- `just/release.just`: `check-release-tag`, `check-release-assets`,
  `release-assets`, `ci-tools` (two)

## 8. The steps

### Step 1. Split into files, change nothing else

1. `mkdir just`.
2. Move each recipe, under its present name, into the file section 7 gives it.
3. Move the MathJax pins (`mathjax_version`, `mathjax_integrity`,
   `font_integrity`) to `just/build.just`, the Mull pins to `just/test.just`,
   and `checks` to `just/tasks.just`. `set shell`, `matrix`, `llvm_root` and
   `llvm` stay in the root.
4. In the root, under `set shell`:

```just
import 'just/setup.just'
import 'just/check.just'
import 'just/test.just'
import 'just/build.just'
import 'just/tasks.just'
import 'just/maintain.just'
import 'just/release.just'
```

Imported files share one namespace with the root: variables, recipes and
`set shell` are seen everywhere, recipes still run in the root's directory, and
`justfile()` is still the root.

Check: both commands print nothing.

```sh
just --summary | tr ' ' '\n' | sort | diff /tmp/jb/names -
for r in $(just --summary); do just --show "$r" | diff -q "/tmp/jb/show/$r" -; done
```

### Step 2. One way to call just

The file calls just from a recipe in three spellings. Add one value to the
root and use it everywhere:

```just
# How a recipe runs another: this just, on this justfile
just := quote(just_executable()) + " --justfile " + quote(justfile())
```

| Where | Present spelling | Becomes |
| --- | --- | --- |
| `setup` (twice), `full` | `"{{ just_executable() }}" --justfile "{{ justfile() }}"` | `{{ just }}` |
| `remember-tree`, `done`, `verify`, `_verify-checks`, `verify-engine` | the line `j=(just --justfile '{{ justfile() }}')`, then `"${j[@]}"` | delete the line; `{{ just }}` for every `"${j[@]}"` |
| `verify-mutate`, `verify-linux`, `check-release-assets` | `just --justfile '{{ justfile() }}'` | `{{ just }}` |
| `bench`, `bench-queue`, `profile`, `upgrade-dependencies` | a bare `just` starting a command | `{{ just }}` |
| `default` | `@just --list` | `@{{ just }} --list` |

A bare `just` is whichever just is first on `PATH`, looking for a justfile from
the current directory. `{{ just }}` is the just that is running, on this file.

Check: `just -n bench bench_buffer` shows the full path of just in its `case`
line; `just done` behaves as before.

### Step 3. The axes

In the root: the setting goes under `set shell`, the rest where `matrix` was.

```just
# The oldest just this file runs on: a value per system ([macos], [linux] on an assignment or an alias) came in 1.56
set minimum-version := "1.56.0"

# An axis is a setting that every recipe reads and any run can change:
#
#     just preset=tsan test engine             for this run
#     SQ_PRESET=tsan just test engine          the same from the environment, as a CI job's matrix sets it
#     just each preset=dev,tsan test engine    once per value
#
# It is exported under its SQ_ name, so that it holds when a recipe calls just again. A new axis (a compiler,
# a target system) is the same two lines, with a list named <axis>s if `just each <axis>` should know its values.

# The CMake preset the C++ recipes configure, build and test
preset := env("SQ_PRESET", "dev")
export SQ_PRESET := preset

# The Python versions the package is tested on, and the one a recipe runs on: the first, unless another is named
pythons := "3.12 3.13 3.14"
python := env("SQ_PYTHON", replace_regex(pythons, '\s.*', ''))
export SQ_PYTHON := python

# The sanitizer presets this system has, for test-sanitize: TypeSanitizer stays on macOS (#87)
[macos]
sanitizers := "dev,tsan,lsan,tysan"
[linux]
sanitizers := "dev,tsan,lsan"
```

Three recipe headers change, so that the parameter defaults to the axis. The
bodies keep `{{ preset }}`:

```just
build-engine preset=preset:
test-engine preset=preset: (build-engine preset)
test-engine-changed preset=preset *flags:
```

`preset=preset` reads oddly and is right: the parameter `preset` defaults to
the variable `preset`.

In `test-python-versions`, `{{ matrix }}` becomes `{{ pythons }}` for now.

In `just/tasks.just`, `checks` gets the same treatment, because `test` is
about to become a verb, and a verb calls just again (step 5):

```just
# How a task runs only when its inputs changed (the tasks' tests set it on a scratch repository); exported, so that it holds when a recipe calls just again
checks := env("SQ_CHECKS", "uv run --locked python -m validation._checks")
export SQ_CHECKS := checks
```

Why the export: a value given on the command line (`just preset=tsan ...`,
`just checks=... test`) is known only to that just. A recipe that calls just
again starts a new one, which reads the default again. The export carries the
value across.

Check:

```sh
just -n build-engine                  # cd engine && cmake --preset dev
just -n preset=tsan build-engine      # ... --preset tsan
SQ_PRESET=lsan just -n build-engine   # ... --preset lsan
just -n build-engine release          # ... --preset release
```

### Step 4. Rename, and keep the old names

Rename the recipes of section 7's table, except `test` (step 5),
`test-python-versions` (step 6), `ci-tools-*` and `verify-linux` (step 7).

Edits that go with the renames:

- A dependency cannot name an alias (just reports an unknown dependency), so
  three headers take the new names now. Shell lines that call just with an old
  name keep working through the alias until step 9.

  ```just
  check: check-python check-types check-markdown check-spelling check-docstring-args check-no-devdata
  check-lockfile: sync-build-tools
  upgrade-dependencies: sync-build-tools
  ```

- `test-leaks`: its five messages say `leaks-engine`; make them `test-leaks`.
  Its comment `(the lsan preset, just sanitize)` becomes `just test-sanitize`.
- `check-stubs`: `` `just stubs` `` in its comment and `Fix: just stubs` in its
  message become `just build-stubs`.
- `check-iwyu`: `as tidy-engine` in its comment becomes `as check-tidy`.

Create `just/compat.just` and import it last in the root
(`import 'just/compat.just'`). An attribute cannot share a line with `alias`.

```just
# The names these recipes had before the verbs. No list shows them and each still runs, for the hook, the
# workflows, the validation runners and old habits. Remove one when nothing calls it (grep its name in
# .githooks, .github, validation, tests and docs); the file can go when it is empty.

[private]
alias lint-python := check-python

[private]
alias lint-markdown := check-markdown

[private]
alias tidy-engine := check-tidy

[private]
alias iwyu-engine := check-iwyu

[private]
alias headers-alone := check-headers

[private]
alias fuzz := test-fuzz

[private]
alias sanitize := test-sanitize

[private]
alias leaks-engine := test-leaks

[private]
alias coverage-engine := test-coverage

[private]
alias audit-groups := test-audit

[private]
alias mutate-engine := test-mutate

[private]
alias stubs := build-stubs

[private]
alias api-snapshot := build-api-snapshot

[private]
alias benchmarks-due := bench-due

[private]
alias build-tools := sync-build-tools
```

Check: `just --summary | tr ' ' '\n' | sort | diff /tmp/jb/names -` shows the
renames and nothing else; `just -n lint-python` and `just -n fuzz` still work.

### Step 5. The verbs

Rename the recipe `test` to `test-changed` (it keeps its comment, its
`compiler-stamp` dependency and its body). Delete the recipes `fmt` and
`check`: their dependency lists become the usual targets below, in the same
order. Then, in the root:

```just
# Each runs the recipes named <verb>-<target> in the order given, one just for each: in a single just, a
# target that takes arguments (check-docstring-args *files, test-engine preset) would take the next target as one.

# Format the Python, the Markdown, then the C++ and CMake files, or only the targets named
# Format everything, or the targets named: just fmt python engine
[group('main')]
[no-exit-message]
fmt *targets="python markdown engine":
    @for target in {{ targets }}; do {{ just }} "fmt-$target"; done

# The checks that run on every commit: the check verb's usual targets
every_commit := "python types markdown spelling docstring-args no-devdata"

# Run every commit's checks, or the check-* recipes named: just check types spelling
[group('main')]
[no-exit-message]
check *targets=every_commit:
    @for target in {{ targets }}; do {{ just }} "check-$target"; done

# Run the tests that changed since a passed run (test-changed), or the test-* recipes named
# Run the tests that changed, or the test-* recipes named: just test engine sql
[group('main')]
[no-exit-message]
test *targets="changed":
    @for target in {{ targets }}; do {{ just }} "test-$target"; done

# Build the build-* recipes named: just build engine docs
[group('main')]
[no-exit-message]
build +targets:
    @for target in {{ targets }}; do {{ just }} "build-$target"; done

# Fetch the pinned downloads named, the fetch-* recipes: just fetch mathjax mull
[group('main')]
[no-exit-message]
fetch +targets:
    @for target in {{ targets }}; do {{ just }} "fetch-$target"; done
```

What each part is for:

- The loop, one just per target. Do not shorten it to a single
  `just fmt-a fmt-b`: a recipe with an optional or variadic parameter takes the
  next word as its argument. `check-docstring-args *files` took
  `check-no-devdata` as a file when this was tried, and `test-engine` would
  take `test-sql` as its preset.
- `[no-exit-message]`: the target has already printed its error; the verb adds
  no second one. The exit code is the target's.
- `*targets="..."` for a verb with usual targets, `+targets` for one that must
  be told (`just build` alone is an error that prints the usage).
- A mistyped target is reported by just itself:
  ``justfile does not contain recipe `check-nope` ``.

Check:

```sh
just -n fmt python          # the loop line, with fmt-$target
just check nope             # the error above, exit 1
just pre-commit             # as before
```

### Step 6. `each`, and the two loops it replaces

In the root:

```just
# `just each preset=dev,tsan test engine` runs `just test engine` with the preset axis set to dev, then to
# tsan; `just each python test-python` takes every value of the list named pythons. The value is exported as
# SQ_<AXIS>, which the axis reads, and also stands in for any {} among the recipe's words (just each
# preset=dev,tsan test-engine-changed {} --all). The first failure stops it; with -k or --keep-going first,
# every value runs and the first failure's code is the exit. It nests: just each python each preset=dev,tsan ...
# Run a recipe once per value of an axis: just each preset=dev,tsan test engine
[group('main')]
[no-exit-message]
[positional-arguments]
each +words:
    #!/usr/bin/env bash
    set -euo pipefail
    keep=false
    case "$1" in -k | --keep-going) keep=true; shift ;; esac
    if [ $# -lt 2 ]; then
        echo "each: an axis and a recipe are needed." >&2
        echo "Fix: just each [-k] <axis>[=<a>,<b>] <recipe> [arguments], such as just each preset=dev,tsan test engine" >&2
        exit 2
    fi
    axis="${1%%=*}"
    if [ "$axis" = "$1" ]; then
        # no values named: the list the justfile calls <axis>s
        values="$({{ just }} --evaluate "${axis}s")" || {
            echo "Fix: name the values (just each $axis=<a>,<b> ...), or give the justfile a list named ${axis}s" >&2
            exit 2
        }
    else
        values="${1#*=}"
    fi
    shift
    variable="SQ_$(printf '%s' "$axis" | tr 'a-z-' 'A-Z_')"
    first=0
    for value in ${values//,/ }; do
        case "$value" in
            *[!A-Za-z0-9._+:/@-]*)
                echo "each: '$value' is not a value an axis can take (letters, digits, . _ + : / @ -)." >&2
                exit 2
                ;;
        esac
        words=()
        for word in "$@"; do words+=("${word//\{\}/$value}"); done
        echo "each: $axis=$value: just ${words[*]}" >&2
        code=0
        env "$variable=$value" {{ just }} "${words[@]}" || code=$?
        if [ "$code" -ne 0 ]; then
            if [ "$keep" = false ]; then exit "$code"; fi
            if [ "$first" -eq 0 ]; then first=$code; fi
        fi
    done
    exit "$first"
```

It is the only new program in the file, and the only loop over values there
should ever be.

`test-python-versions` becomes a recipe for one Python. The loop's lines move
out of the loop unchanged, with `{{ python }}` for `$v`:

```just
# Run the package's tests on one Python of the matrix, the python axis (just python=3.13 test python), in an environment of its own, .venvs/py<version>; `just each python test-python` runs every Python in turn
[group('test')]
test-python:
    #!/usr/bin/env bash
    set -euo pipefail
    # UV_PYTHON too, for the uv a test starts: without it that uv takes
    # .python-version's 3.12 and remakes this environment mid-run.
    export UV_PROJECT_ENVIRONMENT=.venvs/py{{ python }} UV_PYTHON={{ python }}
    # Exactly the lock first: uv run leaves a package the lock no longer
    # has, such as an official duckdb over sqlearn's.
    uv sync --locked
    uv run --locked pytest -m "" --ignore=tests/githooks
```

`test-sanitize` loses its loop:

```just
# Build each sanitizer preset this system has and run every C++ group's tests and its canaries under it: dev (AddressSanitizer, UndefinedBehaviorSanitizer), tsan, lsan and, on macOS, tysan (the sanitizers list; validation/_ctest.py, --all); every preset runs, a failing one included, and the first failure's code is the exit
[group('test')]
test-sanitize:
    {{ just }} each --keep-going preset={{ sanitizers }} test-engine-changed {} --all
```

Add to `just/compat.just` (a recipe, since an alias cannot carry arguments):

```just
# The loop over the matrix is `each` now
[private]
test-python-versions: (each "python" "test-python")
```

Check, running nothing real:

```sh
just each preset=dev,tsan --dry-run build-engine   # the cmake lines, once per preset
just each python --evaluate python                 # 3.12, 3.13, 3.14
just -n test-sanitize                              # the each line, with this system's presets
```

### Step 7. One name per system

`ci-tools-macos` and `ci-tools-linux` both become `ci-tools`. Only the
attribute and the name change:

```just
[group('release')]
[macos]
ci-tools:
    brew install llvm cmake ninja ccache include-what-you-use gitleaks

[group('release')]
[linux]
ci-tools:
    #!/usr/bin/env bash
    ...
```

`verify` gets `[macos]`. `verify-linux` becomes the `[linux]` `verify`; its
loop over presets is `test-sanitize` now, which takes its presets from the
`sanitizers` list of step 3:

```just
# Run the release tier on Linux: the C++ tests under each compiler and sanitizer, then every Python test
[group('main')]
[linux]
verify: compiler-stamp check-lockfile
    #!/usr/bin/env bash
    set -euo pipefail
    first=0
    run() { local code=0; "$@" || code=$?; if [ "$first" -eq 0 ]; then first=$code; fi; }
    run {{ just }} test-engine release
    run {{ just }} test-sanitize
    run uv run --locked pytest -m ""
    exit "$first"
```

Keep `verify-linux`'s long comment as the line above the short one.

Add to `just/compat.just`:

```just
# One name on every system now: ci-tools and verify each have a recipe per system
[macos, private]
alias ci-tools-macos := ci-tools

[linux, private]
alias ci-tools-linux := ci-tools

[linux, private]
alias verify-linux := verify
```

Check: `just --show verify` and `just --show ci-tools` print this system's
recipe. The other system's does not exist here; see section 12.

### Step 8. The tasks

In `just/tasks.just`, one list that `done`, `full` and the release tier share:

```just
# The tasks, in the order `just done` runs them. Each is a recipe below of the same name, but test: that is the verb, whose usual target is the task (test-changed, in test.just)
tasks := "format lint links docstrings types tidy test sql validate docs"
```

`full` takes any number of tasks, and all of them when none is named:

```just
# Run tasks all through, whatever their records say, and record each pass (validation/_checks.py): every task unless some are named (just full lint types), stopping at the first that fails; `validate` runs every runner (validate-all), its records being its own. Like done, it writes the compiler stamp first, so a compiler update rebuilds the module before anything is checked
[group('tasks')]
full *names=tasks: compiler-stamp
    #!/usr/bin/env bash
    set -euo pipefail
    for task in {{ names }}; do
        if [ "$task" = validate ]; then
            {{ just }} validate-all
        else
            {{ checks }} "$task" --all
        fi
    done
```

The task recipes themselves (`format`, `lint`, `links`, `docstrings`, `types`,
`tidy`, `sql`, `docs`, `validate`) stay as they are: each is already one line
on `{{ checks }}`.

Check: `just -n full lint` and `just -n full` show the loop over one task and
over ten.

### Step 9. The tiers

`done` and the macOS `verify` keep their bodies, with the edits of step 2 and,
in `done`, the list:

```sh
for check in check-no-devdata {{ tasks }}; do
```

The rest become lists of dependencies, in the order the shell lines ran them:

```just
# Run what the pre-commit hook runs
[group('main')]
pre-commit: check check-lockfile check-secrets

# The release tier's checks: ... (the present comment)
[group('verify')]
verify-checks: compiler-stamp check-lockfile _verify-checks

# verify-checks after the lockfile check, which verify makes before it reads the tree. test-audit comes after validate-all (full validate): the groups' claims, by coverage
[private]
_verify-checks: check-no-devdata full test-audit check-licences test-all (each "python" "test-python")

# The release tier's C++ tools: ... (the present comment)
[group('verify')]
verify-engine: test-sanitize test-leaks (test-fuzz "60") test-coverage

# The release tier's mutation testing (the release workflow's macos-mutate job)
[group('verify')]
verify-mutate: test-mutate
```

This is the "from the smallest piece to everything in one go" ladder, readable
in five lines: targets, then verbs, then `pre-commit`, `done`, `verify-*`,
`verify`.

Check: `just -n verify-engine 2>&1 | head` shows the `each` line of
`test-sanitize` first, then the release build of `test-leaks`; `just done`
behaves as before.

### Step 10. The menu

Replace `default`:

```just
# List the everyday recipes, then every verb's targets, read from the recipes' names; `just --list` shows every recipe
default:
    @{{ just }} --list --unsorted --group main --list-heading $'Everyday recipes (every recipe: just --list)\n'
    @printf '\nTargets, as in `just test engine sql`:\n'
    @for verb in fmt check test build fetch; do printf '    %-7s%s\n' "$verb" "$({{ just }} --summary | tr ' ' '\n' | sed -n "s/^$verb-//p" | tr '\n' ' ')"; done
```

The targets are read from the recipes' names, so the menu cannot go stale.

Then three small things make it read well:

- Move `setup` into the root, before the verbs. With `--unsorted`, the root's
  recipes list before imported ones, and `setup` should be first.
- Give the menu's recipes the group `main`: `setup`, the five verbs, `each`,
  `pre-commit`, `done`, `verify`.
- Give `setup`, `done` and `verify` a short last comment line; the present
  long comment stays as the line above it:

```just
# Point git at .githooks, check the toolchain (... the present comment ...); exits 1 when a tool is missing
# Make a fresh checkout ready: hooks, toolchain check, submodules, environment
[group('main')]
setup:
```

```text
done           # Run every check on what changed since it passed, unless this tree already passed here
verify (macOS) # Run the release tier on this Mac: every check in full, then the C++ tools and mutation testing
```

Open the root with the shape of a command, so that the file explains itself:

```just
# sqlearn's recipes. Every one is run in the same shape:
#
#     just <verb> [target ...]             one kind of work on the targets named: just fmt python, just test engine sql
#     just <verb>                          on the verb's usual targets: just fmt, just check, just test
#     just <tier>                          a fixed set of them: just pre-commit, just done, just verify
#     just <axis>=<value> <recipe>         a recipe on another value of an axis: just preset=tsan test engine
#     just each <axis>=<a>,<b> <recipe>    once per value: just each preset=dev,tsan test engine
#
# A verb's target is the recipe named <verb>-<target> (fmt-python, test-engine), in just/*.just: adding such a
# recipe adds the target. Each also runs by its own name, which is how it takes arguments (just test-engine
# release, just test-sql --all). `just` alone lists the verbs, the tiers and every verb's targets.
```

Regroup the rest so that `just --list` reads by family:

| Group | Recipes |
| --- | --- |
| `fmt`, `check`, `test`, `build`, `fetch` | the recipes with that prefix (`check-wheel` moves to `check`, `fetch-mull` to `fetch`, `build-docs` and `build-site` to `build`) |
| `tasks` | the task recipes, `validate-all`, `full` |
| `done` | `affected`, `sweep`, `sweep-stale`, `checkable-tree`, `place`, `remember-tree` |
| `verify` | `verify-checks`, `verify-engine`, `verify-mutate` |
| `bench` | `bench`, `bench-engine`, `bench-due`, `bench-queue`, `profile` |
| `setup`, `maintain`, `release` | as now |

Check: `just` prints this (targets shortened here):

```text
Everyday recipes (every recipe: just --list)
    [main]
    setup                                 # Make a fresh checkout ready: hooks, toolchain check, submodules, environment
    fmt *targets="python markdown engine" # Format everything, or the targets named: just fmt python engine
    check *targets=every_commit           # Run every commit's checks, or the check-* recipes named: just check types spelling
    test *targets="changed"               # Run the tests that changed, or the test-* recipes named: just test engine sql
    build +targets                        # Build the build-* recipes named: just build engine docs
    fetch +targets                        # Fetch the pinned downloads named, the fetch-* recipes: just fetch mathjax mull
    each +words                           # Run a recipe once per value of an axis: just each preset=dev,tsan test engine
    pre-commit                            # Run what the pre-commit hook runs
    done                                  # Run every check on what changed since it passed, unless this tree already passed here
    verify                                # Run the release tier on this Mac: every check in full, then the C++ tools and mutation testing

Targets, as in `just test engine sql`:
    fmt    engine markdown python
    check  docstring-args docstrings headers iwyu licences lockfile markdown no-devdata python ...
    test   all audit changed coverage engine engine-changed fuzz hooks leaks mutate python sanitize sql
    build  api-snapshot docs engine package site stubs
    fetch  inventories mathjax mull
```

### Step 11. One fix found on the way

`check-release-tag` has two comment lines, and `just --list` shows the second,
the note about `$1`, as its description. Swap them, so the description is the
line nearest the recipe:

```just
# The tag is the script's argument ($1), never pasted into its text: a tag is the workflow's input.
# Refuse a tag that is not a release: a release is a major or minor version tag, vX.Y.0, and a patch runs no release tier (spec §3.4)
[group('release')]
[positional-arguments]
check-release-tag tag:
```

### Step 12. The callers, then the old names

Nothing outside the justfile was visible when this was written. Look for:

```sh
old='lint-python|lint-markdown|tidy-engine|iwyu-engine|headers-alone|leaks-engine|coverage-engine'
old="$old|audit-groups|mutate-engine|test-python-versions|api-snapshot|benchmarks-due|build-tools"
old="$old|ci-tools-macos|ci-tools-linux|verify-linux"
git grep -nwE "$old" -- . ':!just/compat.just'
git grep -nwE 'just (fuzz|sanitize|stubs)' -- . ':!just/compat.just'
git grep -n 'justfile' -- tests validation .githooks .github docs
```

What to expect:

- Anything that reads the justfile's text. The comment in `test-leaks` says
  `tests/engine/test_sanitizers.py` pins which program is left out: if it reads
  the justfile to do so, it must read `just/test.just` and look for
  `test-leaks`.
- Anything that copies the justfile somewhere and runs it. The comment on
  `checks` says the tasks' tests use a scratch repository: if they copy the
  justfile there, they must copy `just/` too.
- The pre-commit hook's export of the index holds `just/` once it is tracked;
  until `git add just`, the hook fails.
- The workflows and the validation runners, wherever they run just by an old
  name. They keep working through `just/compat.just`; change them at leisure.
- A `matrix=...` override, if anything passes one: the variable is `pythons`.
- Docs and ADRs that name a recipe.

When a name no longer appears, delete its line in `just/compat.just`. Delete
the file and its import when it is empty.

## 9. What changes in behaviour

Everything else runs the same commands in the same order with the same exit
codes. The complete list of what does not:

1. `test-sanitize` on Linux runs dev, tsan and lsan. `sanitize` ran tysan
   there too, which the Linux tier already left out.
2. `just verify` on Linux is the Linux tier. It was the Mac's, whose leak check
   needs macOS's `leaks`.
3. The release tier writes the compiler stamp once, not again before each of
   the ten tasks. The stamp only rewrites the file when the compiler changed,
   so the result is the same.
4. `each` prints one line per value on standard error.
5. `SQ_PRESET`, `SQ_PYTHON` and `SQ_CHECKS` are in every recipe's environment,
   and `checks` reads `SQ_CHECKS`.
6. A verb runs each target in its own just. A variable given on the command
   line reaches the targets only if it is one of the three exported ones; run
   a target by its own name for any other (`just llvm_root=... fmt-engine`).
   And if two targets of one verb ever share a dependency, it will run once
   for each. None do today.
7. The messages of `test-leaks` and `check-stubs` name the new recipes.
8. `full` takes no task, meaning all, or several.
9. `just --list` is grouped differently, and `just` alone prints the menu.

## 10. Growing the matrix

This is the part that keeps the file from reaching hundreds of recipes.

| What is new | What you add |
| --- | --- |
| A thing to format, check, test or build (say, Rust) | recipes `fmt-rust`, `check-rust`, `test-rust`; a word in a verb's usual targets if it belongs there |
| A build flavour | a CMake preset; nothing in the justfile |
| A Python version | a word in `pythons` |
| A compiler | a word in `compilers`, below |
| A system whose commands are the same | nothing |
| A system whose commands differ | a variant of the recipes that differ, and its own value in the per-system lists |
| A version of a system | a row in the CI matrix, or a container image: it is where a recipe runs, not what it does |
| A new kind of work | a verb: one recipe in the root, and its targets |

A value per system needs a line for every system the file is used on (one
`[unix]` line can cover several). A recipe that reads a variable with no line
for this system stops the whole justfile from loading here, whichever recipe
was asked for.

A new axis is the same lines as `python`. A compiler, with the list each
system has:

```just
# The C++ compilers this system has, and the one a recipe builds with: the first, unless another is named
[macos]
compilers := "apple-clang llvm"
[linux]
compilers := "gcc-14 llvm"
compiler := env("SQ_COMPILER", replace_regex(compilers, '\s.*', ''))
export SQ_COMPILER := compiler
```

That alone gives `just compiler=llvm test engine`,
`just each compiler test engine`, and the whole matrix as
`just each compiler each preset=dev,release test engine`. Where the value is
used is the build's business, and there are two ways: a preset per compiler,
picked by name in `build-engine`, or one toolchain file per compiler, picked by
`{{ compiler }}`. Either way the build directory needs the compiler in its
name, or two compilers overwrite each other's objects. Today the presets carry
the compiler (release is Apple clang on the Mac and GCC on Linux, by the
recipes' own comments), so this axis is for the day one preset must build with
two.

A version of a system is not something a recipe can choose from inside: the
recipe runs where it is started. Two ways to start it elsewhere, both leaving
the recipes alone.

In CI, the matrix sets the axes and every cell runs the same line:

```yaml
strategy:
  fail-fast: false
  matrix:
    include:
      - { os: your-macos-runner, preset: release }
      - { os: ubuntu-24.04,      preset: release }
      - { os: ubuntu-24.04,      preset: tsan }
runs-on: ${{ matrix.os }}
env:
  SQ_PRESET: ${{ matrix.preset }}
steps:
  - run: just ci-tools
  - run: just test engine
```

Locally, for Linux versions, a recipe that runs just in a container:

```just
# Run a recipe in a container image: just in ubuntu:24.04 test engine
[positional-arguments]
in image +words:
    #!/usr/bin/env bash
    set -euo pipefail
    image=$1; shift
    docker run --rm -v "$PWD:/src" -w /src -e SQ_PRESET -e SQ_PYTHON "$image" just "$@"
```

With `each` it covers versions:
`just each image=ubuntu:22.04,ubuntu:24.04 in {} test engine`. Treat this one
as a sketch. It was run against a stand-in for docker, not Docker itself; the
image must already hold just and the toolchain (what `ci-tools` installs); and
the build directory must have the system in its name before a container shares
the checkout with the host.

## 11. What was tested, and what was not

Tested, with just 1.59.0 on Linux and bash 5.2:

- The whole restructured tree was built from the present justfile and parses;
  all 87 recipes are accounted for.
- 85 runs were compared, old spelling against new, with every external tool
  (uv, cmake, ctest, git's submodule calls, gitleaks, brew, curl and the rest)
  replaced by a stand-in that logs its command line. 83 gave the same commands
  in the same order with the same exit code. The other two are `verify-checks`
  and the macOS `verify`, which differ only by change 3 of section 9. (In
  `ci-tools` on Linux, `curl ... | sudo gpg` logs its two halves in either
  order from run to run; the commands are the same.)
- The runs covered every verb, every task, `full`, `done` (twice, the second
  finding the tree remembered), the tiers, `each` stopping and keeping going,
  failures passing through a verb, and every old name.
- The macOS recipes were run by swapping the `[macos]` and `[linux]`
  attributes in a copy.

Not tested:

- The real tools, and your repository: hooks, workflows, the validation
  runners and the tests were not visible.
- macOS itself, and its own bash 3.2. `each` uses nothing newer than bash 3.1
  on purpose, but it has only run on 5.2. Run step 6's checks on the Mac.
- `in`, beyond the stand-in.

To repeat the comparison in the repository, before and after:

```sh
mkdir -p /tmp/stubs
for tool in uv cmake ctest gitleaks; do
    printf '#!/bin/sh\necho "%s $*" >> "$TRACE"\n' "$tool" > "/tmp/stubs/$tool"
    chmod +x "/tmp/stubs/$tool"
done
git worktree add /tmp/before main      # the branch you started from
(cd /tmp/before && TRACE=/tmp/before.log PATH="/tmp/stubs:$PATH" just check)
TRACE=/tmp/after.log PATH="/tmp/stubs:$PATH" just check
diff /tmp/before.log /tmp/after.log && echo same
```

## 12. Pitfalls

All of these were met while testing.

- Several targets in one just. `just a b` gives `b` to `a` as an argument when
  `a` has an optional or variadic parameter. This is why a verb loops, and why
  `just test-engine test-sql` on the command line is wrong while
  `just test engine sql` is right.
- An override does not cross a nested just. `just preset=tsan x` is known to
  that just alone. Only the exported variables carry.
- An alias cannot be a dependency. On a command line it works.
- An attribute cannot share a line with `alias`.
- Only the last comment line above a recipe is its `--list` text.
- A `[macos]` recipe does not exist on Linux, and the other way round:
  `--list`, `--show` and `--summary` know only this system's. Asking for a
  recipe with no variant here says the justfile does not contain it.
- A `[macos]` variable does not exist on Linux either, and that is worse: a
  recipe that reads it stops the whole file from loading (section 10).
- Recipe options. just can declare `--flags` for a recipe (`[arg(..., long)]`,
  1.46), but a recipe that declares one then refuses every flag it does not
  know, unless it comes after `--`. `each` must pass words like `--all`
  through, so it reads `-k` itself and declares nothing.
- `just -n <verb>` shows the verb's loop, not what the targets would run. Dry
  run a target by its own name.
- `mod`: see section 4.

## 13. Later, if wanted

- The long shell recipes (`test-fuzz`, `test-leaks`, `probe-cxx26`,
  `fetch-mathjax`, `doctor`) are programs kept in a justfile. Moved into script
  files beside the runners that `validation/` already has, each recipe becomes
  one line and the program can be linted and tested. This is the largest
  simplification left, and it is independent of everything above.
- `[script]` (stable since 1.44), with `script-interpreter` set to bash and
  its three flags, would drop the two opening lines of every shebang recipe.
  It was left out to keep every body unchanged.
- The ten task recipes could become one `changed *names` in the image of
  `full`. They were left alone: each is one line already, each carries its own
  description, and other code calls them by name.
- just 1.53 has lists behind `set unstable` and `set lists`, with a dependency
  that runs once per element. When that is stable it can replace `each` for
  loops written inside the file. Not before: the manual says it will change.

## 14. Old command, new command

| Before | After |
| --- | --- |
| `just fmt-python fmt-engine` | `just fmt python engine` |
| `just lint-python check-types` | `just check python types` |
| `just tidy-engine iwyu-engine headers-alone` | `just check tidy iwyu headers` |
| `just test-engine`, then `just test-sql` | `just test engine sql` |
| `just test-engine tsan` | the same, or `just preset=tsan test engine` |
| `just sanitize` | `just test sanitize` |
| `just fuzz 120` | `just test-fuzz 120` |
| `just leaks-engine coverage-engine` | `just test leaks coverage` |
| `just test-python-versions` | `just each python test-python` |
| one Python only (not possible before) | `just python=3.13 test python` |
| `just build-package`, `just stubs` | `just build package stubs` |
| `just fetch-mathjax fetch-mull` | `just fetch mathjax mull` |
| `just full lint`, then `just full types` | `just full lint types` |
| every task in full (a loop in `_verify-checks`) | `just full` |
| `just ci-tools-macos` / `just ci-tools-linux` | `just ci-tools` |
| `just verify` / `just verify-linux` | `just verify` |
| `just lint`, `just types`, `just done`, `just bench <name>` | unchanged |

## References

- The just manual: <https://just.systems/man/en/>
- The readme and changelog of just 1.59.0, which the version numbers above
  come from: <https://github.com/casey/just>
