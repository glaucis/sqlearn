#!/bin/sh
# The header tokens test (//engine/bazel/tests/features:header_tokens_test):
# a real build parses core's headers alone. Bazel creates the header-parsing
# actions of the parse_headers feature, but puts their outputs (.processed
# files) among a library's compilation outputs, and so runs them, only with
# --process_headers_in_dependencies (.bazelrc); without it nothing is parsed
# and nothing says so.
#
#   header_tokens_test.sh <core's compilation outputs>...
set -u

tokens=0
for file do
    case $file in
    *.processed) tokens=$((tokens + 1)) ;;
    esac
done
if [ "$tokens" -eq 0 ]; then
    echo "core's compilation outputs hold no parsed header (.processed): $*" >&2
    echo "Fix: keep build --process_headers_in_dependencies in .bazelrc" >&2
    exit 1
fi
echo "core's build parses $tokens headers alone."
