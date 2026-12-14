# bench: benchmarks and profiles. None runs without Tomas's go-ahead (ADR 0072):
# the grammar says which would run, not who decides. No check runs one.
#
#   just [profile=yes] bench local <name ... | all> [fast | deep]
#   just dry=yes bench local all      those out of date; runs none
#
# A type is a benchmark's name, one recipe each:
#
#   bench_buffer     the raw layer's buffer against the standard's
#   bench_hardening  what libc++'s hardening modes cost (libc++ alone)
#   bench_dist       the float32 distribution kernels against the float64
#                    function rounded to float (in the release flavour alone)
#   distributions    the 64 distribution functions against scipy's, on one
#                    thread and on every thread (where the module is built)
#   duckdb_builds    sqlearn's DuckDB against the official one (a download
#                    of the official wheel on its first run)
#   gram             sqlearn_gram against DuckDB's own SQL, numpy beside it
#                    (where sqlearn_gram is built: macOS and Linux)
#   linalg           sqlearn_eigh, _cholesky, _solve and _inv against numpy, on
#                    one thread and threaded (where LAPACK is built: macOS)
#   bench_linalg     the linear algebra's LAPACK variants and Accelerate's
#                    threads, in the release flavour alone
#
# fast runs a benchmark, and its profile, only when the script or the C++ it
# measures changed since its last run, and only while the machine is idle: it
# waits up to 30 minutes (ADR 0081). deep runs each one named, at once.
# profile=yes records where the time goes instead, under samply, into
# build/profiles/<name>/<time>/, the last five kept. Every type remembers what it
# measured. samply is needed for a profile (just doctor). Apart from the idle
# queue's load, nothing differs between systems; only this Mac has run them.

# Run the benchmarks named, only with Tomas's go-ahead (the types above)
[group('tasks')]
[positional-arguments]
bench *words:
    @{{ command }} bench "$@"

# Measure the raw layer's buffer against the standard's
[private]
[metadata('memory', 'options=profile')]
_bench-bench_buffer depth="fast": (_measure "bench_buffer" depth)

# Measure the float32 distribution kernels against the float64 function rounded
[private]
[metadata('memory', 'options=profile')]
_bench-bench_dist depth="fast": (_measure "bench_dist" depth)

# Measure what libc++'s hardening modes cost
[private]
[metadata('memory', 'options=profile')]
_bench-bench_hardening depth="fast": (_measure "bench_hardening" depth)

# Measure the 64 distribution functions against scipy's
[private]
_bench-distributions depth="fast": (_measure "distributions" depth)

# Measure sqlearn's DuckDB against the official one
[private]
_bench-duckdb_builds depth="fast": (_measure "duckdb_builds" depth)

# Measure sqlearn_gram against DuckDB's own SQL
[private]
_bench-gram depth="fast": (_measure "gram" depth)

# Measure the linear algebra against numpy
[private]
_bench-linalg depth="fast": (_measure "linalg" depth)

# Measure the linear algebra's LAPACK variants and Accelerate's threads
[private]
[metadata('memory', 'options=profile')]
_bench-bench_linalg depth="fast": (_measure "bench_linalg" depth)

# What an item measures is built first, by Bazel in the flavour it is
# measured in (validation/_bench.py's labels): a program in release (its
# profile in profile), a page script's groups' archives in release and the
# module in build/module/ (_build-module). fast builds both flavours of a
# program before the queue asks whether it is due (Bazel's caches make it
# seconds when nothing changed), since the bytes of an edit not yet built
# would match the last record; the queue then runs what is due.
# Run one benchmark, its profile, or whichever is out of date
[private]
_measure name depth:
    #!/usr/bin/env bash
    set -euo pipefail
    j=(just --justfile '{{ justfile() }}')
    python=(uv run --locked python -m)
    bazel="${SQ_BAZEL:-tools/bin/bazel}"
    developer=$(uv run --no-project python -c 'from validation import _tools; print(_tools.developer_dir() or "")')
    if [ -n "$developer" ]; then export DEVELOPER_DIR="$developer"; fi
    build() {
        local labels
        labels=$("${python[@]}" validation._bench labels "$1" {{ name }})
        if [ -n "$labels" ]; then
            "$bazel" build --config="$1" $labels
        fi
    }
    case {{ name }} in bench_*) ;; *) "${j[@]}" _build-module ;; esac
    if [ "$SQ_PROFILE" = yes ]; then
        build profile
        exec "${python[@]}" validation._profile run {{ name }}
    fi
    if [ {{ depth }} = fast ]; then
        build release
        case {{ name }} in bench_*) build profile ;; esac
        exec "${python[@]}" validation._queue run {{ name }}
    fi
    build release
    exec "${python[@]}" validation._bench run {{ name }}
