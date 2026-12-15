set -eu
work=$1
plan=$2
export TMPDIR=$PWD/$work/tmp
mkdir -p "$TMPDIR"
export Q4T_TEST_OUTPUT_DIR="$PWD/$work/main-tests"
"$work/fixed" $(cat "$work/selected.list") >"$work/main.log" 2>&1 || { grep -B2 FAIL "$work/main.log";exit 1; }
tail -1 "$work/main.log"
python3 -IB "$work/http_check.py" "$work" "$plan"
