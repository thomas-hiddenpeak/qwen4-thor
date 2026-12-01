#!/bin/sh
set -eu
case "$1" in stage-[0-9][0-9]) tag=$1;; *) exit 2;; esac
repo=$(pwd -P)
stage=$(dirname "$(readlink -f "$0")")
lease=$repo/.q4t-work/issued-response-record-sdk-$tag/lease
test -f "$stage/$tag/plan.json"
test ! -e "$lease"
exec sudo -n unshare --net sh -ec '
  ip link set lo up
  exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env NO_PROXY="*" /usr/bin/timeout --kill-after=15s 300s /usr/bin/python3 -B "$3/tools/evalscope/gpu_exclusive.py" --output "$4" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -B "$5/stage.py" run "$6"
' records "$(id -u)" "$(id -g)" "$repo" "$lease" "$stage" "$tag"
