set -eu
d=$(dirname "$0")
for which in before after; do
  python3 -IB "$d/device.py" "$1/$which/execution"
done
