#!/usr/bin/env bash
# The test ran in Linux's sandbox, in a network namespace of its own: the
# interfaces /proc/net/dev names (the reader's namespace, where a bind-mounted
# /sys may not follow it) are the loopback alone. A silent fall back to the
# local strategy would show the runner's own interfaces.
set -euo pipefail
found=$(tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d ' ' | sort | tr '\n' ' ')
found=${found% }
if [ "$found" != "lo" ]; then
    echo "The test sees the network interfaces '$found', not the loopback alone."
    echo "Why: it ran outside Linux's sandbox, with the runner's network."
    echo "Fix: run with build:linux --spawn_strategy=linux-sandbox,local (.bazelrc); if the sandbox is refused, read why in the run's log (user namespaces)"
    exit 1
fi
echo "sandbox_test: the interfaces are '$found'"
