set -eu
umask 077
w=$(dirname "$0")
d=.q4t-work/$(basename "$w")/ingest
test ! -e "$d"
python3 -IB "$w/preflight.py" > "$w/ingest-preflight.log"
if python3 -IB tools/evalscope/gpu_exclusive.py --output "$d/lease" --compute-backend nvml --nvml-session --inherit-lease -- python3 -IB "$w/run.py" > "$w/ingest.log" 2>&1;then
  tail -3 "$w/ingest.log"
else
  if test -f "$d/after/domain.json" && grep -q 'ENV_ABORT' "$d/lease/exit.json";then python3 -IB "$w/interrupted.py" ingest;fi
  head -14 "$w/ingest.log"|cut -c1-230;exit 1
fi
