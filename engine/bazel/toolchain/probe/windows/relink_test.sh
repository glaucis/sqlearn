#!/usr/bin/env bash
# A relink is repeatable (//engine/bazel/toolchain/probe/windows:relink_test,
# part 8a's ruling 4): hello's objects, archived once, linked into two
# programs of two names by MSVC's toolchain, give the same bytes. /Brepro, on
# the compile, the archive and the link, writes a hash of the content where
# a timestamp would be; a link that recorded its time, or its output's name,
# would differ.
#
# Equal bytes alone prove little: the two links run in parallel, and the PE
# timestamp counts seconds, so two links without /Brepro in one second are
# equal too (and a later run reads both from the cache). So each program
# must also carry the linker's mark of a repeatable link: an entry of type
# IMAGE_DEBUG_TYPE_REPRO (16) in its debug directory, reached by the optional
# header's data directory 6 and the section that holds it, each field read
# with od as machine_test.sh reads its own.
#
#     relink_test.sh <first.exe> <second.exe>
set -u

first=$1
second=$2
for program in "$first" "$second"; do
    if [ ! -f "$program" ]; then
        echo "FAIL: $program is not there." >&2
        echo "Fix: give relink_test the two programs (their \$(rootpath))" >&2
        exit 1
    fi
done
if [ "$(basename "$first")" = "$(basename "$second")" ]; then
    echo "FAIL: $first and $second have one name: the test compares two links of two names." >&2
    echo "Fix: give it two cc_binary targets of different names over one library" >&2
    exit 1
fi
# field PROGRAM OFFSET SIZE: the unsigned number of SIZE bytes at OFFSET.
field() {
    od -An -t "u$3" -j "$2" -N "$3" "$1" | tr -d ' \r\n'
}

# repro PROGRAM: 0 when its debug directory holds an IMAGE_DEBUG_TYPE_REPRO
# entry; else a line on stderr saying what it holds.
repro() {
    local header optional magic directories rva size sections count
    local i section virtual length raw entry types type
    header=$(field "$1" 60 4)
    optional=$((header + 24))
    magic=$(field "$1" "$optional" 2)
    case $magic in
    267) directories=$((optional + 96)) ;;  # PE32, 0x10b
    523) directories=$((optional + 112)) ;; # PE32+, 0x20b
    *)
        echo "$1: no PE32 or PE32+ optional header (magic $magic)" >&2
        return 1
        ;;
    esac
    rva=$(field "$1" $((directories + 6 * 8)) 4)
    size=$(field "$1" $((directories + 6 * 8 + 4)) 4)
    if [ "$rva" -eq 0 ] || [ "$size" -eq 0 ]; then
        echo "$1: no debug directory" >&2
        return 1
    fi
    count=$(field "$1" $((header + 6)) 2)
    sections=$((optional + $(field "$1" $((header + 20)) 2)))
    i=0
    while [ "$i" -lt "$count" ]; do
        section=$((sections + i * 40))
        virtual=$(field "$1" $((section + 12)) 4)
        length=$(field "$1" $((section + 8)) 4)
        raw=$(field "$1" $((section + 20)) 4)
        if [ "$rva" -ge "$virtual" ] && [ "$rva" -lt $((virtual + length)) ]; then
            types=
            entry=$((raw + rva - virtual))
            while [ "$entry" -lt $((raw + rva - virtual + size)) ]; do
                type=$(field "$1" $((entry + 12)) 4)
                types="$types $type"
                if [ "$type" -eq 16 ]; then
                    return 0
                fi
                entry=$((entry + 28))
            done
            echo "$1: its debug directory holds the types$types, no 16 (IMAGE_DEBUG_TYPE_REPRO)" >&2
            return 1
        fi
        i=$((i + 1))
    done
    echo "$1: no section holds its debug directory (RVA $rva)" >&2
    return 1
}

for program in "$first" "$second"; do
    if ! repro "$program"; then
        echo "FAIL: $(basename "$program") is not marked as a repeatable link." >&2
        echo "Fix: give the toolchain's link /Brepro (engine/bazel/toolchain/msvc.bzl)" >&2
        exit 1
    fi
done
echo "both programs carry the linker's IMAGE_DEBUG_TYPE_REPRO entry"

size=$(wc -c < "$first" | tr -d ' ')
if cmp -s "$first" "$second"; then
    echo "$(basename "$first") and $(basename "$second"): the same $size bytes"
    exit 0
fi
echo "FAIL: two links of the same objects differ: $(cmp "$first" "$second" 2>&1 | head -n 1)" >&2
echo "Fix: give the toolchain's compile, archive and link /Brepro, and nothing that records a time or a name (engine/bazel/toolchain/msvc.bzl)" >&2
exit 1
