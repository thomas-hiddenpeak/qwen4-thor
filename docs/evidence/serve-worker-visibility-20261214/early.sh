set -eu
where="$(dirname "$0")"
for run in before after; do
    CUDA_VISIBLE_DEVICES=0 timeout --signal=TERM --kill-after=3s 30s "$where/$run/early" > "$1/$run-early.txt"
done
