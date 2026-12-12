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
# its rows are MSVC's dev, debug and release (ruling 12): dev over
# everything, as elsewhere; debug over our C++; release over the release
# row's patterns and the Python tests, which read the module (part 8b's
# task 10).
# Every row runs even when one fails; the closing table gives each row,
# passed or failed, its time and the load at its end (n/a where no
# `uptime` is found, as in Git's bash), and the command exits 1 when any
# row failed. `just test local sanitize | leaks | fuzz | mutate | coverage`
# run rows of it (validation/_bazel.py's ROWS, `--row`, `fast` adding
# `--cached`); docs/architecture/testing.md says which proofs each row
# holds.
#
#   bash engine/bazel/full.sh --place macos|linux|windows [--dry | --rows]
#       [--row <name> ...] [--cached | --check] [--events <folder>]
#       [-- <bazel option> ...]
#   bash engine/bazel/full.sh --patterns every|cxx|release|python
#
# --dry prints each row's commands and the flavours with no row, and runs
# nothing; --rows prints the place's rows' names, one a line; --patterns
# prints one set of patterns below on one line (full_rows_test reads them),
# and runs nothing. --row runs that row of the place alone (once or more:
# those rows, in ROWS' order); a row the place has not is refused. --cached
# takes Bazel's cached test results (no --nocache_test_results): `fast`'s,
# never the full tier's. --check (just's dry=yes) is --cached asking Bazel
# which tests are out of date (--check_tests_up_to_date), building nothing
# first and running no test. Bazel 9.3.3 answers 1 for a test out of date
# and for a package that fails to load or analyse alike, and its events tell
# them apart in neither, so each row's analysis is proved first (bazel build
# --nobuild): after it, a 1 is Bazel's answer, read from the row's events, no
# failure; a failed analysis, any other code, or no events written fails the
# row. --events
# writes each row's build events to <folder>/<row>.json (bazel.yml reads
# them). Options after -- go to every command (--config=ci). SQ_BAZEL names
# another Bazel (full_rows_test's stand-in); tools/bin/bazel by default.
# On macOS, with no DEVELOPER_DIR, it hands Bazel the Xcode the tools' proof
# accepts (python -m validation._tools developer), as `just` does, so a row
# run here and by `just` share Bazel's test cache (.bazelrc's
# --test_env=DEVELOPER_DIR); where the proof accepts none, it stops with the
# proof's Fix: line and runs no row.
# //engine/bazel/tests:full_rows_test holds the rows to .bazelrc's flavours.
set -uo pipefail

# The patterns of a row that runs everything: every tier and every check,
# but the two proofs that have rows of their own.
EVERY="//... -//engine/extension:sql_sanitized -//tests:coverage_test"
# The patterns of a flavour's row that builds our C++ in it: what is reached
# by the transition to release (the SQL tests, the module, the wheel, and
# the Python tests, which read the module) is the same program in every
# flavour, run once by the dev and release rows, not again a flavour. So
# is DuckDB's own package, whose checks alone are tests since its CMake
# step went (part 5 of the build loop; under --config=llvm the step's tests
# built a second sanitized DuckDB, 7 minutes cold on this Mac, part 5 of the
# move to Bazel, task 11). DuckDB's tests come back
# (engine/bazel/duckdb/tests): they build the release DuckDB and its SQL
# runner whatever the flavour, once, and read the sanitized DuckDB's
# configuration without building it.
CXX="//engine/... -//engine/extension/... -//engine/module/... -//engine/wheel/... -//engine/sqllogic/... -//engine/bazel/duckdb/... //engine/bazel/duckdb/tests/..."
# The patterns of the release row: the engine, the SQL tests, the module,
# the wheel, but the sanitized SQL tests, which have a row of their own.
RELEASE="//engine/... -//engine/extension:sql_sanitized"
# The Python tests, which read the module (built in release whatever the
# flavour), but the coverage gate, which has a row of its own on macOS:
# Windows' release row runs them beside RELEASE, as stage 2 under CMake
# tested the release module (part 8b's task 10).
PYTHON="//tests/... -//tests:coverage_test"

# One row a line: place|row|built first by name|options|test patterns.
# macOS's flavours of the locked LLVM alone take --config=llvm first
# (engine/bazel/flags.bzl, SQ_NEEDS_LLVM); on Linux it is the one compiler.
ROWS=(
  "macos|dev||--config=dev|$EVERY"
  "macos|release|//engine/bench:all|--config=release|$RELEASE"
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
  "linux|release|//engine/bench:all|--config=release|$RELEASE"
  "linux|tsan||--config=tsan|$CXX"
  "linux|lsan||--config=lsan|$CXX"
  "windows|dev||--config=dev|$EVERY"
  "windows|debug||--config=debug|$CXX"
  "windows|release||--config=release|$RELEASE $PYTHON"
)

# The flavours a place builds with no row there, and why: one line a
# place, its places a space between.
NO_ROW=(
  "macos linux|debug|no proof runs it on macOS or Linux: its flags tests (engine/bazel/flags_test.bzl) hold its -O0, by change"
  "macos linux|profile|no proof runs it: its programs are the benchmarks, which no check runs (ADR 0072); the benchmark programs are built in it by change (engine/bench's build_tests, through the transition), and its flags tests hold its levels, by change"
  "windows|profile|no Windows stage of #89 built it, and no proof runs it: the benchmarks are not built on Windows (part 8a's ruling 10); MSVC's flags rows (engine/bazel/tests, msvc_profile_*) hold its flags on each target by change, and msvc_profile_lines its whole lines only under bazel.yml's -f flavor=profile, never run yet"
)

place=""
dry=0
rows=0
cached=0
check=0
chosen=()
events=""
extra=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --place) place="${2:-}" && shift 2 || { echo "--place needs macos, linux or windows" >&2; exit 2; } ;;
    --dry) dry=1 && shift ;;
    --rows) rows=1 && shift ;;
    --row) [ -n "${2:-}" ] && chosen+=("$2") && shift 2 || { echo "--row needs a row's name (--rows lists them)" >&2; exit 2; } ;;
    --cached) cached=1 && shift ;;
    --check) check=1 && cached=1 && shift ;;
    --events) events="${2:-}" && shift 2 || { echo "--events needs a folder" >&2; exit 2; } ;;
    --patterns)
      case "${2:-}" in
        every) echo "$EVERY" ;;
        cxx) echo "$CXX" ;;
        release) echo "$RELEASE" ;;
        python) echo "$PYTHON" ;;
        *)
          echo "full.sh --patterns takes every, cxx, release or python, not '${2:-}'." >&2
          echo "Fix: bash engine/bazel/full.sh --patterns every" >&2
          exit 2
          ;;
      esac
      exit 0
      ;;
    --) shift && extra=("$@") && break ;;
    *)
      echo "full.sh: unknown argument '$1'." >&2
      echo "Fix: bash engine/bazel/full.sh --place macos|linux|windows [--dry | --rows] [--row <name> ...] [--cached | --check] [--events <folder>] [-- <bazel option> ...]" >&2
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

# The place's rows, in ROWS' order.
named=()
for row in "${ROWS[@]}"; do
  IFS='|' read -r where name _ <<< "$row"
  if [ "$where" = "$place" ]; then named+=("$name"); fi
done
if [ "$rows" -eq 1 ]; then
  printf '%s\n' "${named[@]}"
  exit 0
fi
# Each row --row names is one of the place's, or nothing runs.
for name in ${chosen[@]+"${chosen[@]}"}; do
  case " ${named[*]} " in
    *" $name "*) ;;
    *)
      echo "full.sh --place $place has no row '$name': its rows are ${named[*]}." >&2
      echo "Fix: bash engine/bazel/full.sh --place $place --row <one of them> (--rows lists them)" >&2
      exit 2
      ;;
  esac
done
if [ "$dry" -eq 0 ]; then
  cd "$(dirname "$0")/../.." || exit 2
  if [ -n "$events" ]; then mkdir -p "$events" || exit 2; fi
  # just hands Bazel the Xcode the tools' proof accepts (ruling 9 of part
  # 7a): so does a bare full.sh, so both share Bazel's test cache. Where the
  # proof accepts none, it prints why and its Fix: line, and nothing runs; no
  # proof is asked where there is no checkout's validation/ (full_rows_test's
  # runfiles).
  if [ "$(uname)" = Darwin ] && [ -z "${DEVELOPER_DIR:-}" ] && [ -f validation/_tools.py ]; then
    developer=$(uv run --no-project python -m validation._tools developer) || exit 2
    if [ -n "$developer" ]; then export DEVELOPER_DIR="$developer"; fi
  fi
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
  if [ "${#chosen[@]}" -gt 0 ]; then
    case " ${chosen[*]} " in *" $name "*) ;; *) continue ;; esac
  fi
  read -ra opts <<< "$options"
  read -ra pats <<< "$patterns"
  bep=()
  if [ -n "$events" ]; then bep=("--build_event_json_file=$events/$name.json"); fi
  # macOS's bash 3.2 calls an empty array unbound under set -u: each is
  # expanded only when it has a word.
  build=(build "${opts[@]}" ${extra[@]+"${extra[@]}"} -- "$built")
  # The dev row alone runs the checks, but on Windows, where none runs
  # (full_rows_test holds it). A row but dev, release and Windows' debug
  # leaves out the benchmark programs' build_tests too (tag bench_build,
  # engine/bench/BUILD.bazel): they reach release and profile through their
  # transitions, so a sanitizer's or the locked LLVM's row would build them
  # again with its own compiler into the folders Xcode's builds use, and
  # prove nothing the dev and release rows do not.
  filter=--test_tag_filters=-check
  case "$name" in dev | release | debug) ;; *) filter=--test_tag_filters=-check,-bench_build ;; esac
  if [ "$name" = dev ] && [ "$place" != windows ]; then filter=--test_tag_filters=; fi
  # Every test afresh, but under --cached (just's fast).
  fresh=(--nocache_test_results)
  if [ "$cached" -eq 1 ]; then fresh=(); fi
  # --check asks, and builds nothing first.
  asked=()
  if [ "$check" -eq 1 ]; then asked=(--check_tests_up_to_date) && built=""; fi
  test=(test "${opts[@]}" ${fresh[@]+"${fresh[@]}"} "$filter" ${extra[@]+"${extra[@]}"} ${bep[@]+"${bep[@]}"} ${asked[@]+"${asked[@]}"} -- "${pats[@]}")
  analysed=(build "${opts[@]}" ${extra[@]+"${extra[@]}"} --nobuild -- "${pats[@]}")
  if [ "$dry" -eq 1 ]; then
    if [ -n "$built" ]; then echo "$name: tools/bin/bazel ${build[*]}"; fi
    if [ "$check" -eq 1 ]; then echo "$name: tools/bin/bazel ${analysed[*]}"; fi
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
  if [ "$check" -eq 1 ]; then
    echo "\$ tools/bin/bazel ${analysed[*]}"
    "$bazel" "${analysed[@]}" || ok=0
  fi
  # A failed build still runs the row's tests (each with its own failure); a
  # failed analysis leaves nothing to ask.
  if [ "$check" -eq 0 ] || [ "$ok" -eq 1 ]; then
    echo "\$ tools/bin/bazel ${test[*]}"
    "$bazel" "${test[@]}"
    code=$?
    if [ "$check" -eq 0 ]; then
      [ "$code" -eq 0 ] || ok=0
    else
      # 1 is Bazel's "out of date" (the analysis passed); no events, no answer.
      case "$code" in 0 | 1) ;; *) ok=0 ;; esac
      if [ -n "$events" ] && [ ! -s "$events/$name.json" ]; then ok=0; fi
    fi
  fi
  end=$(date +%s)
  names+=("$name")
  times+=("$(((end - start) / 60))m$(printf '%02d' $(((end - start) % 60)))s")
  loads+=("$(load)")
  if [ "$ok" -eq 1 ] && [ "$check" -eq 1 ]; then
    results+=(asked)
  elif [ "$ok" -eq 1 ]; then
    results+=(passed)
  else
    results+=(failed)
    failed=1
  fi
done

if [ "$dry" -eq 1 ]; then
  # The flavours with no row belong to the place's whole tier, not to a row.
  if [ "${#chosen[@]}" -gt 0 ]; then exit 0; fi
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
