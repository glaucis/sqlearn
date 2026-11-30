set shell := ["bash", "-euo", "pipefail", "-c"]

# LLVM's tools (clang-tidy, clang-format): SQ_LLVM_ROOT, else Homebrew's prefix for the host (keg-only, so off PATH), as engine/cmake/toolchain-llvm.cmake finds it
llvm_root := env("SQ_LLVM_ROOT", if os() == "macos" { "/opt/homebrew/opt/llvm" } else { "/home/linuxbrew/.linuxbrew/opt/llvm" })
llvm := llvm_root + "/bin"

import 'just/bench.just'
import 'just/build.just'
import 'just/check.just'
import 'just/ci.just'
import 'just/fetch.just'
import 'just/fmt.just'
import 'just/general.just'
import 'just/release.just'
import 'just/setup.just'
import 'just/stores.just'
import 'just/test.just'
import 'just/parts.just'
import 'just/validate.just'
import 'just/verify.just'

# The options, each before the task (just preset=tsan test local engine) and
# exported, so that it holds when a recipe starts another
dry := env("SQ_DRY", "no")

export SQ_DRY := dry

preset := env("SQ_PRESET", "dev")

export SQ_PRESET := preset

python := env("SQ_PYTHON", "3.12")

export SQ_PYTHON := python

seconds := env("SQ_SECONDS", "60")

export SQ_SECONDS := seconds

profile := env("SQ_PROFILE", "no")

export SQ_PROFILE := profile

out := env("SQ_OUT", "_site")

export SQ_OUT := out

# What reads a command's words and runs its pieces. It needs Python alone
# (--no-project): a command that builds nothing must not build the module first,
# on a runner least of all.
command := "uv run --no-project python -m validation._command"

# List the recipes
default:
    @just --list
