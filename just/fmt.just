# fmt: formatting. It changes files, and it is the only task that does so to
# what you wrote; `check` reports the same things and changes nothing.
#
#   just fmt local <python | markdown | engine | bazel | all>
#
# A type is a language, since there is one formatter for each:
#
#   python    ruff: the safe fixes, then the formatting
#   markdown  rumdl: the prose, wrapped at 80 columns
#   engine    clang-format for our C++, gersemi for the CMake files
#   bazel     buildifier: Bazel's files, its formatting alone
#
# No type remembers a pass: formatting what is formatted takes a second, so
# fast and deep do the same. No option is read. Every system has the first
# three; bazel is macOS's and Linux's, where the tools lock buildifier.

# Format what is named: python, markdown, engine, bazel
[group('tasks')]
[positional-arguments]
fmt *words:
    @{{ command }} fmt "$@"

# ruff's safe fixes come first, since a fix can leave a line to format.
# Format the Python: ruff's safe fixes, then the formatting
[private]
_fmt-python depth="fast":
    uv run --locked ruff check --fix-only
    uv run --locked ruff format

# A list, a table or a heading that is too long is reported by `check`'s lint
# and never wrapped here.
# Wrap the Markdown prose at 80 columns
[private]
_fmt-markdown depth="fast":
    uv run --locked rumdl fmt .

# The submodules are other repositories, so git lists none of their files and
# none is touched. engine/.clang-format and .gersemirc hold the styles.
# Format our C++ (clang-format) and CMake files (gersemi)
[private]
_fmt-engine depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    git ls-files -z --cached --others --exclude-standard -- '*.cpp' '*.hpp' | xargs -0 {{ llvm }}/clang-format -i
    git ls-files -z --cached --others --exclude-standard -- ':(glob)**/CMakeLists.txt' ':(glob)**/*.cmake' | xargs -0 -r uv run --locked gersemi -i

# buildifier's lint is check's (engine/bazel/buildifier_warnings.txt), and a
# lint fix is an edit to read, so it is off here; the hook's _bazel-format
# checks the same formatting. tools/bin is first on the PATH.
# Format the Bazel files (buildifier, its formatting alone)
[private]
[metadata('systems=macos linux')]
_fmt-bazel depth="fast":
    #!/usr/bin/env bash
    set -euo pipefail
    git ls-files -z --cached --others --exclude-standard -- ':(glob)**/BUILD.bazel' ':(glob)**/*.bzl' ':(glob)**/MODULE.bazel' ':(glob)**/REPO.bazel' | xargs -0 -r buildifier --mode=fix --lint=off
