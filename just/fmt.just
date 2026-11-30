# Apply ruff's safe fixes, then format the Python
[group('format')]
fmt-python:
    uv run --locked ruff check --fix-only
    uv run --locked ruff format

# Wrap the Markdown prose at 80 columns
[group('format')]
fmt-markdown:
    uv run --locked rumdl fmt .

# Format our C++ (clang-format, engine/.clang-format) and CMake files (gersemi, .gersemirc); the submodules are other repositories, so git lists none of their files
[group('format')]
fmt-engine:
    #!/usr/bin/env bash
    set -euo pipefail
    git ls-files -z --cached --others --exclude-standard -- '*.cpp' '*.hpp' | xargs -0 {{ llvm }}/clang-format -i
    git ls-files -z --cached --others --exclude-standard -- ':(glob)**/CMakeLists.txt' ':(glob)**/*.cmake' | xargs -0 uv run --locked gersemi -i

# Format the Python, the Markdown, then the C++ and CMake files
[group('format')]
fmt: fmt-python fmt-markdown fmt-engine
