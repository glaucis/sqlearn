# loop: the day-to-day loop (docs/specs/archived/build-loop.md, "The day-to-day flow";
# diagram docs/workflows/16-proposed-day-to-day.drawio), its stages on this Mac
# in order, then in the Linux machine, then in Windows, the first that fails
# stopping it (validation/_loop.py):
#
#   just loop           run every stage
#   just dry=yes loop   list every platform's stages and what each would run;
#                       runs and starts nothing
#   just loop --platform linux-arm64    inside a machine, its stages alone
#   just loop --platform windows-arm64  (what the Mac runs there; no record)
#
#   format                the formatters write (fmt's every type)
#   fast checks           ruff, ty, pydoclint, rumdl and typos, on the files
#                         changed since the newest macOS pass (every file when
#                         none is recorded; ty always on the whole project)
#   compile               build engine
#   C++ tests             test engine
#   clang-tidy            check analysis, includes and headers
#   module                build module
#   SQL and validations   test sql, validate's every area
#   Python tests          test python, on 3.12
#   the rest of the tier  what else just verify local runs: the other checks
#                         (lockfile, secrets, leftovers, files, and Bazel's
#                         format to workflows), build docs, the tests of no type
#
# Inside the Linux machine the stages run from compile to the Python tests,
# the include check left out as everywhere but the Mac; inside Windows compile,
# the C++ tests and the Python tests, as GitHub's Windows (_loop.LINUX_STAGES,
# WINDOWS_STAGES, read from each stage's platforms). A machine never formats
# and never writes a record: the Mac writes every one. --platform is refused on
# another system.
#
# Each Bazel stage is one Bazel command, --keep_going inside it, Bazel's cached
# results taken; each other stage runs every recipe it holds. It takes no place,
# type or depth, and reads dry= alone (and --platform in a machine). just verify
# local is unchanged beside it; the commit messages, the attribution and the
# vulnerabilities, which depend on more than the files, are verify's alone.
#
# A loop whose every stage passed records the working tree's content as passed
# on macOS (.git/sqlearn-checks/passes/, validation/_passes.py), then trims the
# record. The content's key is taken after the format stage and again at the
# end: when they differ (an edit, or the docs tagger, during the run) nothing is
# recorded and the loop fails. A submodule with working files its HEAD does not
# hold refuses the loop before any stage, and fails it at the end.
#
# Then the Mac drives the machines, one at a time under their lock: the Linux
# machine (just loop --platform linux-arm64 in it), then Windows (carried the
# snapshot of the content the Mac recorded), each recorded for that content when
# it passed. The Linux machine reads the working files live, so the key is taken
# again after it: a change records nothing for it. A Mac failure starts no
# machine; a machine failing or down (125, 255) records nothing for itself,
# keeps the records before it, and fails the loop naming every platform not
# passed, with a Fix: line: no override (a push needs all three). just loop
# without --platform on a system other than the Mac's is refused.

# Run the day-to-day loop on this Mac, then Linux, then Windows, stopping at the first failure
[group('plain')]
[positional-arguments]
loop *words:
    @uv run --no-project python -m validation._loop "$@"

# With no file, each tool reads the whole tree, as the hook's checks do. A file
# a tool's configuration excludes stays excluded when named (--force-exclude;
# rumdl by default). pydoclint reads src/ alone, as the hook's does.
# The loop's fast checks on the files named: ruff, ty, pydoclint, rumdl, typos
[private]
[positional-arguments]
_fast-checks *files:
    #!/usr/bin/env bash
    set -uo pipefail
    code=0
    step() { echo "\$ $*"; "$@" || code=1; }
    if [ $# -eq 0 ]; then
        step uv run --locked ruff check
        step uv run --locked ty check
        step just --justfile '{{ justfile() }}' _docstring-args
        step uv run --locked rumdl check .
        step uv run --locked typos
        exit $code
    fi
    py=() src=() md=()
    for file in "$@"; do
        case "$file" in
            src/*.py) py+=("$file"); src+=("$file") ;;
            *.py | *.pyi) py+=("$file") ;;
            *.md) md+=("$file") ;;
        esac
    done
    if [ ${#py[@]} -gt 0 ]; then step uv run --locked ruff check --force-exclude "${py[@]}"; fi
    step uv run --locked ty check
    if [ ${#src[@]} -gt 0 ]; then step just --justfile '{{ justfile() }}' _docstring-args "${src[@]}"; fi
    if [ ${#md[@]} -gt 0 ]; then step uv run --locked rumdl check "${md[@]}"; fi
    step uv run --locked typos --force-exclude "$@"
    exit $code
