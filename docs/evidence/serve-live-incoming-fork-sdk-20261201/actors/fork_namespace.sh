#!/bin/sh
set -eu
case "$1" in fork-[0-9][0-9]) tag=$1;; *) exit 2;; esac
repo=$(pwd -P)
stage=$(dirname "$(readlink -f "$0")")
software=$repo/build/realtime-sdk-calls/software-media-01
test -s "$stage/$tag/plan.json"
test ! -e "$repo/.q4t-work/issued-live-$tag/lease"
exec sudo -n unshare --net --mount --propagation private sh -ec '
  test "$(readlink /proc/self/ns/mnt)" != "$7"
  test "$(readlink /proc/self/ns/net)" != "$8"
  ip link set dev lo up
  system=/usr/lib/aarch64-linux-gnu/gstreamer-1.0
  mount --bind "$4/plugins" "$system"
  mount -o remount,bind,ro "$system"
  exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env NO_PROXY="*" /usr/bin/python3 -B "$5/tools/evalscope/gpu_exclusive.py" --output "$5/.q4t-work/issued-live-$6/lease" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -B "$3/issued_forks.py" run "$6"
' isolated "$(id -u)" "$(id -g)" "$stage" "$software" "$repo" "$tag" "$(readlink /proc/self/ns/mnt)" "$(readlink /proc/self/ns/net)"
