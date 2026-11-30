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
import 'just/tasks.just'
import 'just/test.just'
import 'just/verify.just'

# List the recipes
default:
    @just --list
