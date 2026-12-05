#!/bin/sh
# The toolchain's wrapper: engine/bazel/toolchain/repos.bzl writes it for
# each tool, @TOOL@ replaced by the tool's absolute path. It runs @TOOL@ with
# the arguments Bazel gives, the word __BAZEL_EXECUTION_ROOT__ replaced by
# the folder the action runs in, in the arguments and in a params file
# (@file) an argument names, which is read from a copy. Nothing else is
# added. The copies are removed however it ends, killed too (the traps).
#
# On macOS a link whose environment names SQ_DSYM_PATH (the toolchain's
# generate_dsym_file feature, engine/bazel/toolchain/BUILD.bazel) is
# followed, once the link passed, by @DSYMUTIL@ writing the program's debug
# information there, a .dSYM: run here, in the execution root, where the
# debug map's relative paths (-oso_prefix) lead to the objects. The link's
# own line is unchanged.
set -u
dsymutil="@DSYMUTIL@"
root=$(pwd -P)
PWD=$root
export PWD
word=__BAZEL_EXECUTION_ROOT__

copies=
child=

# cleanup: stop the tool if it still runs, and remove the params copies.
cleanup() {
    if [ -n "$child" ]; then
        kill "$child" 2>/dev/null
        child=
    fi
    if [ -n "$copies" ]; then
        rm -f "$copies"/*.params
        rmdir "$copies" 2>/dev/null
        copies=
    fi
}
# A signal stops the wrapper where it is, the tool unstarted or stopped,
# with the shell's exit for it (128 + the signal), never going on.
trap 'cleanup' EXIT
trap 'cleanup; exit 129' HUP
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM

# replace TEXT NEEDLE WITH: TEXT with every NEEDLE replaced by WITH, by the
# shell alone, so no character of WITH (as & or |) is read as syntax.
replace() {
    rest=$1
    made=
    while :; do
        case $rest in
        *"$2"*)
            made=$made${rest%%"$2"*}$3
            rest=${rest#*"$2"}
            ;;
        *)
            break
            ;;
        esac
    done
    printf '%s' "$made$rest"
}

count=0
output=
previous=
for argument do
    shift
    case $argument in
    *"$word"*)
        argument=$(replace "$argument" "$word" "$root")
        ;;
    @*)
        # A params file with the word: a copy with the root in its place,
        # each line so changed quoted, as clang reads a response file.
        file=${argument#@}
        if [ -f "$file" ] && grep -qF "$word" "$file"; then
            if [ -z "$copies" ]; then
                copies=$(mktemp -d "${TMPDIR:-/tmp}/sq_params.XXXXXX")
            fi
            count=$((count + 1))
            copy=$copies/$count.params
            while IFS= read -r line || [ -n "$line" ]; do
                case $line in
                *"$word"*)
                    line=$(replace "$line" "$word" "$root")
                    # shellcheck disable=SC1003  # a backslash, quoted
                    line=$(replace "$line" '\' '\\')
                    line=$(replace "$line" '"' '\"')
                    line="\"$line\""
                    ;;
                esac
                printf '%s\n' "$line"
            done <"$file" >"$copy"
            argument=@$copy
        fi
        ;;
    esac
    if [ "$previous" = -o ]; then
        output=$argument
    fi
    previous=$argument
    set -- "$@" "$argument"
done
case $output in
*.processed) ;;
*)
    if [ -z "$copies" ] && [ -z "${SQ_DSYM_PATH:-}" ]; then
        exec "@TOOL@" "$@"
    fi
    ;;
esac

# Run in the background and waited for, so a signal reaches the trap while
# the tool runs, not after it. A command in the background reads /dev/null:
# a tool given a params file is a compile or a link of Bazel's, which reads
# no input.
status=0
"@TOOL@" "$@" &
child=$!
wait "$child" || status=$?
child=
cleanup
case $output in
*.processed)
    # A header parsed alone (-fsyntax-only) writes nothing, and Bazel wants
    # the output it declared: an empty file, once the parse passed.
    if [ "$status" -eq 0 ]; then
        : >"$output"
    fi
    ;;
esac
if [ "$status" -eq 0 ] && [ -n "${SQ_DSYM_PATH:-}" ]; then
    if [ ! -x "$dsymutil" ]; then
        echo "The link asks for a .dSYM ($SQ_DSYM_PATH), but this tool's wrapper has no dsymutil." >&2
        echo "Fix: the toolchain's repository names dsymutil on macOS alone (engine/bazel/toolchain/repos.bzl); turn generate_dsym_file off elsewhere" >&2
        exit 1
    fi
    # rules_cc names it <program>.dSYM, beside the program; the program's
    # -o may be in a params file.
    "$dsymutil" -o "$SQ_DSYM_PATH" "${SQ_DSYM_PATH%.dSYM}" &
    child=$!
    wait "$child" || status=$?
    child=
fi
exit "$status"
