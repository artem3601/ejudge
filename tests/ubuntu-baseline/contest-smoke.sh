#!/bin/sh
set -eu

login=${1:?pass the disposable fixture login as the first argument}
IFS= read -r password
test -n "$password"
umask 077
work_dir=$(mktemp -d)
trap 'rm -rf "$work_dir"' EXIT
trap 'exit 1' HUP INT TERM
cli=/opt/ejudge/bin/ejudge-contests-cmd

printf '%s\n' "$password" > "$work_dir/password"
printf '%s.invalid\n' "$password" > "$work_dir/invalid-password"
unset password
if "$cli" 1 team-login -f "$work_dir/rejected" "$login" "$work_dir/invalid-password" \
    > "$work_dir/rejection" 2>&1; then
    printf 'Test user logged in with an incorrect password\n' >&2
    exit 1
fi
"$cli" 1 master-login -f "$work_dir/admin" "$login" "$work_dir/password"
case $("$cli" 1 get-contest-status "$work_dir/admin") in
    'not started') "$cli" 1 start-contest "$work_dir/admin" ;;
    'running') : ;;
    *) printf 'Test contest is neither new nor running\n' >&2; exit 1 ;;
esac
"$cli" 1 team-login -f "$work_dir/team" "$login" "$work_dir/password"
rm "$work_dir/password" "$work_dir/invalid-password"

cat /src/contest-1/problems/A/all_solutions/a_gcc.c > "$work_dir/add.c"
# The default contest rejects duplicate source files.
printf '\n/* smoke test %s */\n' "${work_dir##*/}" >> "$work_dir/add.c"
run_id=$("$cli" 1 team-submit-run "$work_dir/team" A gcc "$work_dir/add.c")
case $run_id in
    ''|*[!0-9]*) printf 'Submission command returned an invalid run ID\n' >&2; exit 1 ;;
esac

attempt=0
while [ "$attempt" -lt 30 ]; do
    verdict=$("$cli" 1 run-status "$work_dir/admin" "$run_id" | cut -d';' -f7)
    if [ "$verdict" = OK ]; then
        "$cli" 1 dump-report "$work_dir/admin" "$run_id" > "$work_dir/report"
        grep -Eq '<testing-report .*status="OK".*run-tests="5"' "$work_dir/report"
        grep -Eq '<testing-report .*tests-passed="5"' "$work_dir/report"
        printf 'OK: contest 1, task A, run %s, all five tests passed\n' "$run_id"
        exit 0
    fi
    attempt=$((attempt + 1))
    sleep 1
done

printf 'Run %s did not pass within 30 seconds. Last verdict %s\n' "$run_id" "$verdict" >&2
exit 1
