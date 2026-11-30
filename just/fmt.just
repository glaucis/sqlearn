# fmt: formatting. It changes files, and it is the only task that does so to
# what you wrote; `check` reports the same things and changes nothing.
#
#   just fmt local <python | markdown | engine | all>
#
# A type is a language, since there is one formatter for each:
#
#   python    ruff: the safe fixes, then the formatting
#   markdown  rumdl: the prose, wrapped at 80 columns
#   engine    clang-format for our C++, gersemi for the CMake files
#
# No type remembers a pass: formatting what is formatted takes a second, so
# fast and deep do the same. No option is read. Every system has the three.

# Format what is named: python, markdown, engine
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
    git ls-files -z --cached --others --exclude-standard -- ':(glob)**/CMakeLists.txt' ':(glob)**/*.cmake' | xargs -0 uv run --locked gersemi -i
