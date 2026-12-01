#!/bin/sh
set -eu
# Invoke from the qualified source tree. All media and model processes share the private namespace.
case "$1" in preflight|run) mode=$1;; *) exit 2;; esac
case "$2" in issued-[0-9][0-9]) tag=$2;; *) exit 2;; esac
repo=$(pwd -P)
stage=$(dirname "$(readlink -f "$0")")
software=$stage/software-media-01
out=$stage/$tag
uid=$(id -u)
gid=$(id -g)
test -f "$repo/tools/evalscope/gpu_exclusive.py"
test -s "$software/registry.bin"
host_mnt=$(readlink /proc/self/ns/mnt)
host_net=$(readlink /proc/self/ns/net)
if [ "$mode" = run ]; then
  test -f "$out/plan.json"
  test ! -e "$repo/.q4t-work/realtime-call-control-$tag/lease"
fi
exec sudo -n unshare --net --mount --propagation private sh -ec '
  test "$(readlink /proc/self/ns/mnt)" != "$8"
  test "$(readlink /proc/self/ns/net)" != "$9"
  ip link set dev lo up
  system=/usr/lib/aarch64-linux-gnu/gstreamer-1.0
  mount --bind "$4/plugins" "$system"
  mount -o remount,bind,ro "$system"
  mountpoint -q "$system"
  if [ "$7" = preflight ]; then
    exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env /usr/bin/python3 -B "$3/namespace_preflight.py" "$4" "$8" "$9"
  fi
  exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env NO_PROXY="*" /usr/bin/python3 -B "$5/tools/evalscope/gpu_exclusive.py" --output "$5/.q4t-work/realtime-call-control-$6/lease" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -B "$3/issued_calls.py" run --output "$3/$6"
' isolated "$uid" "$gid" "$stage" "$software" "$repo" "$tag" "$mode" "$host_mnt" "$host_net"
