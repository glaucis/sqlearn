# validate: whether sqlearn's numbers are right. A test asks whether the code
# behaves as written; a validation runner computes each result with sqlearn and
# compares it with an exact value and with the reference libraries, writing
# every case to a results file. A failed case blocks the merge (ADR 0016).
#
#   just validate local <area ...> [fast | deep | sweep]
#
# Its types are the areas of the library, one a runner. There are none today:
# the old library's are in old_python/, never run, and the first arrives with
# the rewrite's first group. Until then `all` runs nothing and says so. fast
# reruns a runner when a file it imported changed; no option is read.

# Validate the areas named: none yet, the first comes with the rewrite
[group('tasks')]
[positional-arguments]
validate *words: _compiler-stamp
    @{{ command }} validate "$@"
