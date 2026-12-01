#!/bin/sh
set -eu
case "$1" in incoming-[0-9][0-9]) tag=$1;; *) exit 2;; esac
p=$(pwd -P)
stage=$p/build/live-sdk-incoming-fork
software=$p/build/realtime-sdk-calls/software-media-01
deps=/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-live-20261123/sip-media/deps/root/usr/lib/python3/dist-packages
test -s "$stage/$tag/plan.json"
test ! -e "$p/.q4t-work/issued-$tag/lease"
exec sudo -n unshare --net --mount --propagation private sh -ec '
  ip link set dev lo up
  system=/usr/lib/aarch64-linux-gnu/gstreamer-1.0
  mount --bind "$4/plugins" "$system"
  mount -o remount,bind,ro "$system"
  exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env NO_PROXY="*" PYTHONPATH="$7" GST_PLUGIN_SYSTEM_PATH_1_0="" GST_PLUGIN_PATH_1_0="$4/plugins" GST_REGISTRY_1_0="$4/registry.bin" GST_REGISTRY_UPDATE=no /usr/bin/python3 -B "$5/tools/evalscope/gpu_exclusive.py" --output "$5/.q4t-work/issued-$6/lease" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -B "$3/issued_incoming.py" run "$6"
' local "$(id -u)" "$(id -g)" "$stage" "$software" "$p" "$tag" "$deps"
