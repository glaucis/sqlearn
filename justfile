# sqlearn's commands. One grammar for every task:
#
#   just [options] <task> <where> <what ...> [fast | deep | sweep]
#
#   just test local python engine        two types of test, skipping what passed
#   just test local mutate deep          mutation testing, rerun
#   just check local format lint         two checks, on the files that changed
#   just flavor=tsan test local engine   the C++ tests in another flavour
#   just dry=yes verify local            what everything would run; runs nothing
#
# <task>, what kind of work, each explained at the top of its file under just/:
#
#   check     reads files and changes none        (just/check.just)
#   test      runs the code                       (just/test.just)
#   validate  whether the numbers are right       (just/validate.just)
#   build     what produces output                (just/build.just)
#   fmt       formatting: it changes files        (just/fmt.just)
#   fetch     the pinned downloads                (just/fetch.just)
#   bench     benchmarks, with Tomas's go-ahead   (just/bench.just)
#   clean     removes caches and build folders    (just/stores.just)
#   verify    everything: it takes no <what>      (just/verify.just)
#
# <where>, on which machine. A system may be narrowed by a processor, arm64 or
# x64: linux arm64. A place on GitHub runs what is pushed
# (docs/specs/archived/github-actions.md §4): check, test, validate, build and
# verify do. linux-vm runs the checkout as it is, pushed or not, in the Linux
# arm64 machine on this Mac (Apple's container, validation/_linux_vm.py): the
# same just <task> local <what ...> inside it, then the machine stopped; check,
# test, validate and build do. windows-vm does the same in the Windows arm64
# machine on this Mac (Parallels, validation/_windows_vm.py), the working files
# carried into its own clone over SSH, then the machine suspended. One machine
# runs at a time. clean takes either machine, with no type: just clean linux-vm
# removes the Linux machine's leftovers now, just clean windows-vm trims the
# Windows machine's caches inside it and compacts its disks when it was stopped.
#
#   local       this machine
#   linux-vm    the Linux arm64 machine on this Mac
#   windows-vm  the Windows arm64 machine on this Mac
#   macos       GitHub's macOS runner
#   linux       GitHub's Linux runners
#   windows     GitHub's Windows runners
#   everywhere  every system on GitHub but Windows, until #89 resumes
#
# <what>, which pieces: one type of the task, several, or all. With none, the
# command runs nothing and lists them: just test local.
#
# The last word, how far earlier passes are trusted. Bazel's caches are the
# only memory of results: what Bazel does not run (the plain checks, build
# module) has none, and runs each time. just loop's record of passes is read by
# the git hooks alone, never to skip a test (ADR 0094).
#
#   fast   take a test's cached result when nothing it reads has changed; the
#          default
#   deep   run every test named again, afresh (compiles still from the cache)
#   sweep  fast, then deep, and fail naming each test that passed from the
#          cache and fails afresh: a missed rerun, an input it does not declare
#
# How the words are read: the first is the place, the last is the depth when it
# is one of the three, and every word between is a type. Anything else runs
# nothing and says what to type.
#
# Options stand before the task, name=value, any number; a name that is not here
# stops the command:
#
#   dry=      no       yes asks Bazel which tests are out of date, and runs nothing
#   flavor=   dev      the C++ build, a config of .bazelrc: build and test engine
#   python=   3.12     test python: one version, a list (3.12,3.14) or all
#   seconds=  60       test fuzz: for how long
#   profile=  no       bench: yes records where the time goes
#   out=      _site    build site: the folder it goes to
#
# The plain commands do one fixed thing, so they have no place, type or depth, and
# read no option (dry= too is for the tasks, verify and loop alone):
#
#   loop          the day-to-day loop's stages on this Mac, then in the Linux
#                 and Windows machines, stopping at the first that fails,
#                 recording what passed for the git hooks (just/loop.just);
#                 dry=yes lists them
#   setup         makes a fresh checkout ready
#   doctor        checks this machine's tools
#   stores        prints every cache and build folder with its size
#   upgrade       upgrades the locked dependencies, then verifies
#   compilers     which C++26 features each compiler here has
#   crash-report  reads a crash report
#   pre-commit    what the commit hook runs
#   runner        what only a GitHub runner needs
#   release       what only a release needs
#
# A recipe named _<task>-<type> is that type, and no one types it: its [metadata]
# says which options it reads, on which systems it exists, whether Bazel runs it
# (bazel), whether full.sh's rows do (rows), whether it is the full tier's
# (full: verify runs it at deep alone), whether verify leaves it out (by-hand),
# and a benchmark's queue (memory): a command's Bazel types run in one Bazel run
# (validation/_bazel.py), each its own row of the table.
# Any other name that starts with _ is a step of one.

set shell := ["bash", "-euo", "pipefail", "-c"]

# The tools the repository locks (ADR 0084): this checkout's, or those SQ_TOOLS
# names, as a copy of the files without them needs. They come first on the PATH,
# and each recipe passes them on. Where none are fetched (Windows) the folder is not there, and the PATH's are found.
# A relative folder would be another one after a recipe's cd.
tools_named := env("SQ_TOOLS", "")
tools_wrong := if os() == "windows" { "" } else if tools_named =~ '^(/|$)' { "" } else { error("SQ_TOOLS must be a whole path, and is '" + tools_named + "'." + "\n" + "Fix: unset it, or name the folder from /") }
tools := tools_wrong + if tools_named == "" { justfile_directory() / "tools" / "bin" } else { tools_named }

export SQ_TOOLS := tools

# The cache root, one folder a machine (tools/cache_root.sh): SQ_CACHE, else
# sqlearn_cache beside the main checkout. A relative SQ_CACHE is refused here as
# SQ_TOOLS is. Where the script cannot run (Windows, or a copy of the files
# without it or without a git checkout, as the tests make), it is SQ_CACHE alone.
cache_named := env("SQ_CACHE", "")
cache_wrong := if os() == "windows" { "" } else if cache_named =~ '^(/|$)' { "" } else { error("SQ_CACHE must be a whole path, and is '" + cache_named + "'." + "\n" + "Fix: unset it, or name the folder from /") }
cache_script := justfile_directory() / "tools" / "cache_root.sh"
cache_here := if path_exists(cache_script) == "true" { path_exists(justfile_directory() / ".git") } else { "false" }
# Asked in the justfile's own checkout: a backtick would run in the folder
# --working-directory names, which may hold no script.
cache := cache_wrong + if os() == "windows" { cache_named } else if cache_here == "true" { shell('cd "$1" && bash tools/cache_root.sh', justfile_directory()) } else { cache_named }

export SQ_CACHE := cache

# uv's cache in the root. With no root (Windows, or a copy without the script)
# uv keeps its own place: an empty UV_CACHE_DIR is an error to uv, so the
# default is named, UV_CACHE_DIR as the user set it first.
uv_default := if os() == "windows" { cache_directory() / "uv" / "cache" } else { env("XDG_CACHE_HOME", home_directory() / ".cache") / "uv" }
export UV_CACHE_DIR := if cache != "" { cache / "uv" } else { env("UV_CACHE_DIR", uv_default) }

export PATH := if os() == "windows" { env("PATH") } else { tools + ":" + env("PATH") }

# LLVM's tools: SQ_LLVM_ROOT, else the locked ones beside the tools, as Bazel's @sq_locked_llvm finds it
llvm_named := env("SQ_LLVM_ROOT", "")
llvm_root := if llvm_named != "" { llvm_named } else { parent_directory(tools) / ".pixi" / "envs" / "default" }
llvm := llvm_root + "/bin"

import 'just/bench.just'
import 'just/build.just'
import 'just/check.just'
import 'just/fetch.just'
import 'just/fmt.just'
import 'just/general.just'
import 'just/loop.just'
import 'just/parts.just'
import 'just/release.just'
import 'just/run.just'
import 'just/runner.just'
import 'just/setup.just'
import 'just/stores.just'
import 'just/test.just'
import 'just/tools.just'
import 'just/validate.just'
import 'just/verify.just'

# The options, each before the task (just flavor=tsan test local engine) and
# exported, so that it holds when a recipe starts another
dry := env("SQ_DRY", "no")

export SQ_DRY := dry

flavor := env("SQ_FLAVOR", "dev")

export SQ_FLAVOR := flavor

# preset= was flavor='s name: given, the command refuses it with its fix
# (validation/_words.py). It is empty unless typed.
preset := ""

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

# What runs one Bazel type's tests alone, a recipe's body: a command runs
# every Bazel type it names in one Bazel run instead, never this.
bazel_type := "uv run --no-project python -m validation._bazel"

# List the recipes; <where> is local, linux-vm or windows-vm (the machines here), macos, linux, windows or everywhere
default:
    @just --list
