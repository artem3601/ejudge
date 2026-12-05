#!/bin/sh
set -eu

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    printf 'Usage: %s SOURCE_TREE [INSTALL_PREFIX]\n' "$0" >&2
    exit 2
fi

source_tree=$1
problem="$source_tree/contest-1/problems/A"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
trap 'exit 1' HUP INT TERM

"${CC:-cc}" -std=c17 -Wall -Wextra -Werror \
    "$problem/all_solutions/a_gcc.c" -o "$scratch/add"
for input in "$problem"/tests/*.dat; do
    "$scratch/add" < "$input" > "$scratch/actual"
    # The integer checker accepts an answer with or without a final newline.
    awk '1' "${input%.dat}.ans" > "$scratch/expected"
    diff -u "$scratch/expected" "$scratch/actual"
done
printf 'OK: upstream sample A (five cases)\n'

if [ "$#" -eq 1 ]; then
    printf 'SKIP: installation, checker and valuer (provide INSTALL_PREFIX)\n'
    exit 0
fi

prefix=$2
cgi="$prefix/libexec/ejudge/cgi-bin"
checkers="$prefix/libexec/ejudge/checkers"
server="$prefix/libexec/ejudge/bin"
for script in new-client new-register new-judge new-master serve-control users; do
    test -x "$cgi/$script"
done
for asset in ejudge3.css priv.css unpriv.js prism.js; do
    test -s "$prefix/share/ejudge/style/$asset"
done
for program in ej-users ej-contests ej-super-server ej-compile ej-super-run; do
    test -x "$server/$program"
done
test -u "$server/ej-suid-container"
"$prefix/bin/ejudge-configure-compilers" --version
printf 'OK: installed CGI, assets, server binaries and setuid helper\n'

"$checkers/cmp_int" "$problem/tests/001.dat" \
    "$problem/tests/001.ans" "$problem/tests/001.ans"
printf '0\n' > "$scratch/wrong"
status=0
"$checkers/cmp_int" "$problem/tests/001.dat" \
    "$scratch/wrong" "$problem/tests/001.ans" > "$scratch/checker.log" 2>&1 || status=$?
if [ "$status" -ne 5 ]; then
    cat "$scratch/checker.log" >&2
    printf 'Expected Wrong Answer (5), got %s\n' "$status" >&2
    exit 1
fi
printf 'OK: cmp_int accepts correct and rejects incorrect output\n'

cat > "$scratch/valuer.cfg" <<'CFG'
group base {
    tests 1;
    score 30;
}
group extra {
    tests 2;
    score 70;
    requires base;
}
CFG

run_valuer() {
    env -i PATH="$PATH" EJUDGE=1 EJUDGE_INTERACTIVE=1 EJUDGE_GROUP_MERGE=1 \
        "$checkers/gvaluer" "$scratch/user.txt" "$scratch/jury.txt" "$scratch"
}

printf '%s\n' -1 '0 30 1' '0 70 1' | run_valuer > "$scratch/actual"
printf '%s\n' -2 -3 '100 2 30 70' > "$scratch/expected"
diff -u "$scratch/expected" "$scratch/actual"
printf '%s\n' -1 '5 0 1' | run_valuer > "$scratch/actual"
printf '%s\n' -3 '0 2 0 0' > "$scratch/expected"
diff -u "$scratch/expected" "$scratch/actual"
printf 'OK: gvaluer respects the group dependency and emits per-group scores\n'
