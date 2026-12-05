"""The fuzz corpus's cap for Bazel's merge run (engine/bazel/fuzz.sh).

validation/_fuzz.py's main, run by Bazel's own Python, as just/slow.just's
_fuzz-run runs it by uv:

    fuzz_cap --program <fuzz program> <corpus directory>...
"""

import sys

from validation import _fuzz

if __name__ == "__main__":
    sys.exit(_fuzz.main(sys.argv[1:]))
