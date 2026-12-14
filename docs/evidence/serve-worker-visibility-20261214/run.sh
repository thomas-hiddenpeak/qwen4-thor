set -eu
where="$(dirname "$0")"
out="$1"
for run in before after; do
    CUDA_VISIBLE_DEVICES=0 timeout --signal=TERM --kill-after=3s 30s "$where/$run/probe" > "$out/$run.txt"
done
python3 -IB "$where/device.py" "$out/execution"
