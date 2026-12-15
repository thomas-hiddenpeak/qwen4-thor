set -eu
work=$1
plan=$2
export TMPDIR=$PWD/$work/tmp
mkdir -p "$TMPDIR"
export Q4T_TEST_OUTPUT_DIR="$PWD/$work/main-tests"
"$work/testfinal" $(cat "$work/all.list") >"$work/main.log" 2>&1 || { grep -B2 FAIL "$work/main.log";exit 1; }
tail -1 "$work/main.log"
export Q4T_TEST_OUTPUT_DIR="$PWD/$work/combination-tests"
"$work/extended" $(cat "$work/more.list") >"$work/combination.log" 2>&1 || { grep -B2 FAIL "$work/combination.log";exit 1; }
tail -1 "$work/combination.log"
python3 -IB "$work/http_check.py" "$work" "$plan"
