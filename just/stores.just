# clean: what removes caches and build folders. Every store, with its owner and
# its bound, is on docs/architecture/stores.md (ADR 0082).
#
#   just [dry=yes] clean local <type ...>
#   just [dry=yes] clean linux-vm | windows-vm
#   just [dry=yes] clean merged
#
#   stale   what CMake's build, the old selection and the old commands left
#           (engine/build/, build/cpython-*/, .venvs/, the old records; once,
#           whatever their age), uv's older built copies of sqlearn, and the
#           checks' copies (sq-check-*) left in the temporary folder for a day
#   builds  the checkout's build folders and tool caches: build/ (the module,
#           the profiles), dist/ and the linters' caches
#   caches  the GitHub Actions caches no rule keeps; needs gh, signed in
#
# No type remembers anything and the depth makes no difference. dry=yes shows
# what stale would remove and removes nothing. caches acts on GitHub, for every
# system; the rest act here. No option else is read.
#
# A machine on this Mac takes no type: clean linux-vm removes now what the
# daily clean removes of the Linux machine (volumes of checkouts that are gone,
# images of an older tag); clean windows-vm wakes the Windows machine, trims its
# cache root and Bazel's output root inside it (D:), puts it back as it was, and
# compacts its disks with prl_disk_tool when it was stopped
# (docs/architecture/stores.md, "The Windows machine").
#
# clean merged is the clean after a merge into main (validation/_merged.py, ADR
# 0105): refused unless main is checked out, its working files are its last
# commit's and that tree passed just loop on all three machines; then Bazel's
# disk cache is emptied on the Mac, in the Linux machine (its volume trimmed
# after) and in Windows (restarted, retrimmed, shut down, its disks compacted),
# each output base, main's build, kept; last a table of the sizes before and
# after. It takes no place, type or depth, so clean local all never runs it.
#
# uv keeps one built copy of sqlearn for every commit built. A `verify` that
# passes leaves the newest alone; until then at most ten stay, the failed ones
# being those that are being fixed.

# Remove what is named: stale, builds, caches
[group('tasks')]
[positional-arguments]
clean *words:
    @{{ command }} clean "$@"

# Nothing makes the retired folders and records again (validation/_stores.py's
# RETIRED). It runs no uv cache command that takes the cache's lock: the uv run
# around it holds that lock, and it would wait for itself (#93).
# Remove what nothing makes any more, uv's older copies of sqlearn, the checks' day-old copies
[private]
_clean-stale depth="fast":
    @uv run --locked python -m validation._stores --clean-stale

# Remove the checkout's build folders and tool caches
[private]
_clean-builds depth="fast":
    rm -rf build dist
    rm -rf .ruff_cache .mypy_cache .rumdl_cache .coverage .coverage.* htmlcov

# What a newer one replaced, another ref's, a retired kind
# (docs/specs/archived/github-actions.md §6.5). It prints the caches no rule
# knows, and fails above 8 GB left.
# Delete the GitHub Actions caches no rule keeps
[private]
_clean-caches depth="fast":
    @uv run --no-project python -m validation._github_caches

# Print every cache and build folder with its size, its age and its cleaner
[group('plain')]
stores:
    @uv run --locked python -m validation._stores
