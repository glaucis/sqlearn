#!/usr/bin/env bash
# The full tier's one command (docs/specs/bazel.md §5, ADR 0090): every row
# of a place, one Bazel command a row, each test run afresh
# (--nocache_test_results), while every compile and link may come from a
# cache. On macOS and Linux the dev row runs everything, with no tag
# filter: every check (format, lint, spelling, docstrings, typing,
# clang-tidy, include-what-you-use, the layering, the workflows, the docs,
# the validation runners: every test tagged `check`) runs there, afresh,
# once a tier. Every other row filters the checks out
# (--test_tag_filters=-check): a check reads the source, not the flavour's
# program, so a flavour's row would run it again for nothing. On Windows
# no check runs (part 8a's ruling 9), so every row filters them, dev's too;
# its rows are MSVC's dev, debug and release over CXX_WINDOWS (ruling 12).
# Every row runs even when one fails; the closing table gives each row,
# passed or failed, its time and the load at its end (n/a where no
# `uptime` is found, as in Git's bash), and the command exits 1 when any
# row failed. Until part 7 cuts `just` over,
# `just verify local deep` keeps its meaning and stays the judge;
# docs/architecture/testing.md says which proofs each row holds.
#
#   bash engine/bazel/full.sh --place macos|linux|windows [--dry | --rows]
#       [--events <folder>] [-- <bazel option> ...]
#   bash engine/bazel/full.sh --patterns every|cxx|windows-change
#
# --dry prints each row's commands and the flavours with no row, and runs
# nothing; --rows prints the place's rows' names, one a line; --patterns
# prints one set of patterns below on one line (bazel.yml reads
# windows-change, Windows' default patterns), and runs nothing. --events
# writes each row's build events to <folder>/<row>.json (bazel.yml reads
# them). Options after -- go to every command (--config=ci). SQ_BAZEL names
# another Bazel (full_rows_test's stand-in); tools/bin/bazel by default.
# //engine/bazel/tests:full_rows_test holds the rows to .bazelrc's flavours.
set -uo pipefail

# The patterns of a row that runs everything: every tier and every check,
# but the two proofs that have rows of their own.
EVERY="//... -//engine/extension:sql_sanitized -//tests:coverage_test"
# The patterns of a flavour's row that builds our C++ in it: what is reached
# by the transition to release (the SQL tests, the module, the wheel, and
# the Python tests, which read the module) is the same program in every
# flavour, run once by the dev and release rows, not again a flavour. So
# are DuckDB's steps' own tests: under --config=llvm the sanitized step's
# folder is another (engine/bazel/sanitize.bzl), and its tests there built a
# second sanitized DuckDB, 7 minutes cold on this Mac (part 5, task 11).
CXX="//engine/... -//engine/extension/... -//engine/module/... -//engine/wheel/... -//engine/sqllogic/... -//engine/bazel/duckdb/..."
# Windows' C++ patterns until Python is built there (part 8, ruling 19 of
# docs/plans/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md):
# CXX less Bazel's Python (//engine/bazel/python/...) and each package of
# //engine/bazel/... with a py_test, one exclusion a package, since a
# py_test cannot be analysed on Windows before 8b gives it a Python. They
# are the default patterns of bazel.yml's Windows runs (--patterns
# windows-change) until task 10 widens them to //...; full_rows_test holds
# them to CXX. One target of a package left out is taken back, after it:
# //engine/bazel/tests:windows_tests, the suite of that package's Windows
# tests (MSVC's flags rows, its refusals, the canaries' tests, cpptrace's
# and the build identity's), none a py_test, so a default Windows run never
# goes without them (task 4's review).
CXX_WINDOWS="$CXX -//engine/bazel/python/... -//engine/bazel:all -//engine/bazel/blas:all -//engine/bazel/tests:all -//engine/bazel/tests/checks:all -//engine/bazel/tests/pytest:all -//engine/bazel/toolchain/tests:all //engine/bazel/tests:windows_tests"

# One row a line: place|row|built first by name|options|test patterns.
# macOS's flavours of the locked LLVM alone take --config=llvm first
# (engine/bazel/flags.bzl, SQ_NEEDS_LLVM); on Linux it is the one compiler.
ROWS=(
  "macos|dev||--config=dev|$EVERY"
  "macos|release|//engine/bench:all|--config=release|//engine/... -//engine/extension:sql_sanitized"
  "macos|llvm-dev||--config=llvm --config=dev|$CXX"
  "macos|tsan||--config=tsan|$CXX"
  "macos|lsan||--config=llvm --config=lsan|$CXX"
  "macos|tysan||--config=llvm --config=tysan|$CXX"
  "macos|sanitized-sql||--config=dev|//engine/extension:sql_sanitized"
  "macos|fuzzing||--config=llvm --config=fuzzing|//engine/fuzz:all"
  "macos|mutate||--config=llvm --config=mutate|//engine:mutate_test //engine/bazel/tests:all"
  "macos|coverage||--config=llvm --config=coverage|//engine:coverage_test"
  "macos|python-coverage||--config=dev|//tests:coverage_test"
  "linux|dev||--config=dev|$EVERY"
  "linux|release|//engine/bench:all|--config=release|//engine/... -//engine/extension:sql_sanitized"
  "linux|tsan||--config=tsan|$CXX"
  "linux|lsan||--config=lsan|$CXX"
  "windows|dev||--config=dev|$CXX_WINDOWS"
  "windows|debug||--config=debug|$CXX_WINDOWS"
  "windows|release||--config=release|$CXX_WINDOWS"
)

# The flavours a place builds with no row there, and why: one line a
# place, its places a space between.
NO_ROW=(
  "macos linux|debug|no proof runs it on macOS or Linux: its flags tests (engine/bazel/flags_test.bzl) hold its -O0, by change"
  "macos linux|profile|no proof runs it: it builds the benchmark programs, which no check runs (ADR 0072); its flags tests hold its levels, by change"
  "windows|profile|no Windows stage of #89 built it, and no proof runs it: the benchmarks are not built on Windows (part 8a's ruling 10); MSVC's flags rows (engine/bazel/tests, msvc_profile_*) hold its lines, by change"
)

place=""
dry=0
rows=0
events=""
extra=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --place) place="${2:-}" && shift 2 || { echo "--place needs macos, linux or windows" >&2; exit 2; } ;;
    --dry) dry=1 && shift ;;
    --rows) rows=1 && shift ;;
    --events) events="${2:-}" && shift 2 || { echo "--events needs a folder" >&2; exit 2; } ;;
    --patterns)
      case "${2:-}" in
        every) echo "$EVERY" ;;
        cxx) echo "$CXX" ;;
        windows-change) echo "$CXX_WINDOWS" ;;
        *)
          echo "full.sh --patterns takes every, cxx or windows-change, not '${2:-}'." >&2
          echo "Fix: bash engine/bazel/full.sh --patterns windows-change" >&2
          exit 2
          ;;
      esac
      exit 0
      ;;
    --) shift && extra=("$@") && break ;;
    *)
      echo "full.sh: unknown argument '$1'." >&2
      echo "Fix: bash engine/bazel/full.sh --place macos|linux|windows [--dry | --rows] [--events <folder>] [-- <bazel option> ...]" >&2
      exit 2
      ;;
  esac
done
case "$place" in
  macos | linux | windows) ;;
  *)
    echo "full.sh runs on macos, linux or windows, not '$place'." >&2
    echo "Fix: --place macos on the Mac, --place linux or windows on GitHub's runners (bazel.yml)" >&2
    exit 2
    ;;
esac

if [ "$rows" -eq 1 ]; then
  for row in "${ROWS[@]}"; do
    IFS='|' read -r where name _ <<< "$row"
    if [ "$where" = "$place" ]; then echo "$name"; fi
  done
  exit 0
fi
if [ "$dry" -eq 0 ]; then
  cd "$(dirname "$0")/../.." || exit 2
  if [ -n "$events" ]; then mkdir -p "$events" || exit 2; fi
fi
bazel="${SQ_BAZEL:-tools/bin/bazel}"

# The load averages, for the table: what else the machine was doing. Git's
# bash on Windows has no uptime: there the column says n/a.
load() {
  if command -v uptime > /dev/null; then
    uptime | sed -E 's/.*load averages?: //'
  else
    echo n/a
  fi
}

names=()
results=()
times=()
loads=()
failed=0
for row in "${ROWS[@]}"; do
  IFS='|' read -r where name built options patterns <<< "$row"
  [ "$where" = "$place" ] || continue
  read -ra opts <<< "$options"
  read -ra pats <<< "$patterns"
  bep=()
  if [ -n "$events" ]; then bep=("--build_event_json_file=$events/$name.json"); fi
  # macOS's bash 3.2 calls an empty array unbound under set -u: each is
  # expanded only when it has a word.
  build=(build "${opts[@]}" ${extra[@]+"${extra[@]}"} -- "$built")
  # The dev row alone runs the checks, but on Windows, where none runs
  # (full_rows_test holds it).
  filter=--test_tag_filters=-check
  if [ "$name" = dev ] && [ "$place" != windows ]; then filter=--test_tag_filters=; fi
  test=(test "${opts[@]}" --nocache_test_results "$filter" ${extra[@]+"${extra[@]}"} ${bep[@]+"${bep[@]}"} -- "${pats[@]}")
  if [ "$dry" -eq 1 ]; then
    if [ -n "$built" ]; then echo "$name: tools/bin/bazel ${build[*]}"; fi
    echo "$name: tools/bin/bazel ${test[*]}"
    continue
  fi
  echo "== full tier, row $name =="
  start=$(date +%s)
  ok=1
  if [ -n "$built" ]; then
    echo "\$ tools/bin/bazel ${build[*]}"
    "$bazel" "${build[@]}" || ok=0
  fi
  echo "\$ tools/bin/bazel ${test[*]}"
  "$bazel" "${test[@]}" || ok=0
  end=$(date +%s)
  names+=("$name")
  times+=("$(((end - start) / 60))m$(printf '%02d' $(((end - start) % 60)))s")
  loads+=("$(load)")
  if [ "$ok" -eq 1 ]; then
    results+=(passed)
  else
    results+=(failed)
    failed=1
  fi
done

if [ "$dry" -eq 1 ]; then
  for flavour in "${NO_ROW[@]}"; do
    IFS='|' read -r where name why <<< "$flavour"
    case " $where " in *" $place "*) echo "no row: $name: $why" ;; esac
  done
  exit 0
fi

echo
echo "The full tier, $place:"
printf '%-16s %-7s %-8s %s\n' row result time "load at its end"
for i in "${!names[@]}"; do
  printf '%-16s %-7s %-8s %s\n' "${names[$i]}" "${results[$i]}" "${times[$i]}" "${loads[$i]}"
done
if [ "$failed" -eq 1 ]; then
  echo "Fix: read each failed row's log above; bazel test --config=<its flavour> --test_tag_filters=<its filter> <its patterns> runs it again (the dev row's filter empty on macOS and Linux, every other's -check)"
fi
exit "$failed"
