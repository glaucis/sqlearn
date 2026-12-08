# runner: what only a GitHub runner needs, called by the workflows' setup.
#
#   just runner tools                 install this runner's C++ tools
#   just runner check <os> <arch>     refuse unless the machine is the one asked for
#   just runner env <place>           write the place's environment for the job
#   just runner bazel <list|changed|prune|tested|ran|skipped|select|table> ...
#                                     a run of bazel.yml: `select <file>
#                                     <task:type ...>` writes the types' labels
#
# One word says whose they are and none holds a system: `tools` picks its own by
# the machine. All but those in just/run.just are shell alone, since the
# setup runs them before uv's environment exists. They remember nothing and read no option.

# What a GitHub runner needs: tools, check, env, bazel
[group('runner')]
[positional-arguments]
runner what *args:
    @what=$1; shift; just --justfile '{{ justfile() }}' --working-directory "$PWD" "_runner-$what" "$@"

# `arch` is GitHub's word, which Windows alone needs.
# Install this runner's C++ tools
[private]
_runner-tools arch="":
    @just --justfile '{{ justfile() }}' _tools-{{ os() }} {{ if os() == "windows" { arch } else { "" } }}

# Refuse to go on unless this machine is the runner a job asked for: `os` and
# `arch` are GitHub's names for it (runner.os, runner.arch), compared with what
# uname says here, so another processor served under a runner's name stops the
# job before it builds; on macOS a process Rosetta translates is refused too,
# since its build would not be the processor's own. The prepare action runs it in
# every job
# Refuse to go on unless this machine is the runner a job asked for
[private]
[positional-arguments]
_runner-check os arch:
    #!/usr/bin/env bash
    set -euo pipefail
    case "$1" in
        macOS) system=Darwin ;;
        Linux) system=Linux ;;
        Windows) system=Windows ;;
        *)
            printf '%s\n' "runner check knows the runners macOS, Linux and Windows, not '$1'."
            echo "Fix: add its row here when the release workflow gains the runner"
            exit 1
            ;;
    esac
    # Windows: Git's bash names the system MINGW64_NT-… or MSYS_NT-…. It is
    # an x64 program, which Windows emulates on an arm64 machine, so its own
    # uname -m and PROCESSOR_ARCHITECTURE say x64 there: the machine's
    # processor is the registry's. The shell may be emulated (it only starts
    # the tools); the build is MSVC's for the machine, which Bazel's MSVC
    # toolchain (@sq_msvc) checks by cl's banner.
    if [ "$system" = Windows ]; then
        case "$(uname -s)" in
            MINGW*|MSYS*) here_system=Windows ;;
            *) here_system=$(uname -s) ;;
        esac
        case "$2" in
            X64) want=AMD64 ;;
            ARM64) want=ARM64 ;;
            *)
                printf '%s\n' "runner check knows the processors X64 and ARM64, not '$2'."
                echo "Fix: add its row here when the release workflow gains the runner"
                exit 1
                ;;
        esac
        machine=$(reg query 'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment' //v PROCESSOR_ARCHITECTURE 2>/dev/null | tr -d '\r' | awk '$1 == "PROCESSOR_ARCHITECTURE" { print $3 }')
        here="$here_system ${machine:-unknown}"
        if [ "$here" != "Windows $want" ]; then
            printf '%s\n' "This machine is $here, but the $1 $2 runner is Windows $want."
            echo "Why: a build here would be another platform's under this runner's name."
            echo "Fix: start the job again; if it repeats, GitHub serves another machine under this label: name a runner of the right platform in the workflow's runs-on"
            exit 1
        fi
        shell="${PROCESSOR_ARCHITECTURE:-unknown}"
        if [ "$shell" != "$machine" ]; then
            echo "runner check: $here, the $1 $2 runner; the shell runs emulated, as $shell"
        else
            echo "runner check: $here, the $1 $2 runner"
        fi
        exit 0
    fi
    case "$2-$system" in
        X64-*) processor=x86_64 ;;
        ARM64-Darwin) processor=arm64 ;;
        ARM64-Linux) processor=aarch64 ;;
        *)
            printf '%s\n' "runner check knows the processors X64 and ARM64, not '$2'."
            echo "Fix: add its row here when the release workflow gains the runner"
            exit 1
            ;;
    esac
    here="$(uname -s) $(uname -m)"
    if [ "$here" != "$system $processor" ]; then
        printf '%s\n' "This machine is $here, but the $1 $2 runner is $system $processor."
        echo "Why: a build here would be another platform's under this runner's name."
        echo "Fix: start the job again; if it repeats, GitHub serves another machine under this label: name a runner of the right platform in the workflow's runs-on"
        exit 1
    fi
    if [ "$system" = Darwin ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = 1 ]; then
        echo "This process is translated by Rosetta: it runs as $processor on another processor."
        echo "Why: what it builds and tests would not be this machine's own."
        echo "Fix: run it natively (no arch -x86_64, an arm64 shell and tools)"
        exit 1
    fi
    echo "runner check: $here, the $1 $2 runner"
