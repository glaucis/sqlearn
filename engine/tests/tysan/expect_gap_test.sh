#!/bin/sh
# expect_gap.sh's two failing branches, held to a stand-in program (a script
# that answers as the unhooked program would), by change on macOS, without
# the tysan flavour (//engine/tests/tysan:expect_gap_closed_test and
# :expect_gap_without_report_test):
#
#   expect_gap_test.sh <expect_gap.sh> closed | without_report
#
# closed: the program passes, as it will the day TypeSanitizer hooks
# aligned_alloc itself; expect_gap.sh must fail and say to delete the hook.
# without_report: the program fails without TypeSanitizer's report;
# expect_gap.sh must fail too, since such a failure says nothing about the
# gap. Each passes only when expect_gap.sh failed so, as a canary's test
# passes only when its sanitizer failed it. The branch it passes on, the
# report there, is tysan_hook_needed's, in the tysan flavour.
set -u

gap=${1:-}
case_name=${2:-}
case "$case_name" in
closed)
    body='exit 0'
    what='passed, the gap closed'
    want="TypeSanitizer no longer reports"
    fix="Fix: delete the hook (engine/tests/tysan/"
    ;;
without_report)
    body="echo 'Segmentation fault' >&2
exit 139"
    what="failed without TypeSanitizer's report"
    want="without TypeSanitizer's report"
    fix="Fix: read its output above"
    ;;
*)
    echo "No case to check." >&2
    echo "Fix: expect_gap_test.sh <expect_gap.sh> closed|without_report" >&2
    exit 2
    ;;
esac
if [ ! -f "$gap" ]; then
    echo "No expect_gap.sh at \"$gap\"." >&2
    echo "Fix: expect_gap_test.sh <expect_gap.sh> closed|without_report" >&2
    exit 2
fi

program="${TEST_TMPDIR:?}/unhooked_$case_name"
printf '#!/bin/sh\n%s\n' "$body" >"$program"
chmod 755 "$program"

output=$(sh "$gap" "$program" 2>&1)
code=$?
printf '%s\n' "$output"
if [ "$code" -eq 0 ]; then
    echo "expect_gap.sh passed a program that $what: its check of that branch is gone." >&2
    echo "Fix: expect_gap.sh must exit non-zero there (engine/tests/tysan/expect_gap.sh)" >&2
    exit 1
fi
for line in "$want" "$fix"; do
    if ! printf '%s\n' "$output" | grep -q -F -e "$line"; then
        echo "expect_gap.sh failed ($code) on a program that $what, without \"$line\" in its output." >&2
        echo "Fix: its message there must say why and what to do (engine/tests/tysan/expect_gap.sh)" >&2
        exit 1
    fi
done
echo "expect_gap.sh failed ($code) on a program that $what, saying why and what to do"
