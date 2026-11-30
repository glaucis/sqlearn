# Build the release preset and run the C++ benchmarks (nanobench), each printing its table
[group('test')]
bench-engine: (build-engine "release")
    engine/build/release/bench/bench_buffer

# List the benchmarks out of date (script or measured C++ groups changed since the last run) with their last time, cores and memory; runs none (ADR 0072)
[group('test')]
benchmarks-due:
    uv run --locked python -m validation._bench due

# Run one benchmark and record its time, cores, memory and load: only after Tomas's go-ahead, which names it, its time and its weight (ADR 0072)
[group('test')]
bench name:
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{name}}" in bench_*) just build-engine release ;; esac
    uv run --locked python -m validation._bench run {{name}}

# Run every due benchmark and profile in turn, only while the machine is idle (waits up to 30 minutes, then up to 5 before each later item), and report what ran. One go-ahead from Tomas covers the whole queue (ADR 0081, ADR 0072); builds the release and profile presets first, only when an item needs one
[group('test')]
bench-queue:
    #!/usr/bin/env bash
    set -euo pipefail
    presets=$(uv run --locked python -m validation._queue presets)
    for preset in $presets; do
        just build-engine "$preset"
    done
    uv run --locked python -m validation._queue run

# Profile one C++ benchmark program under samply (profile build) and write build/profiles/<name>/<time>/summary.json and compare.md, keeping the last five; only after Tomas's go-ahead (ADR 0072)
[group('test')]
profile name:
    #!/usr/bin/env bash
    set -euo pipefail
    just build-engine profile
    uv run --locked python -m validation._profile run {{name}}
