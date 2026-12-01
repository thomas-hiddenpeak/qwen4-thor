#!/bin/sh
set -eu
case "$1" in http-[0-9][0-9]) ;; *) exit 2;; esac
stage=$(pwd)/build/outbound-sip
repo=$(pwd)
uid=$(id -u)
gid=$(id -g)
deps=/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-live-20261123/sip-media/deps/root/usr/lib/python3/dist-packages
PYTHONPATH="$deps" python3 -B "$stage/issued-dial-sdk.py" prepare "$1"
exec sudo -n unshare --mount --net --propagation private sh -ec '
  ip link set dev lo up
  ip addr add 93.184.216.34/32 dev lo
  test "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)"
  mount --bind "$3/$5/carrier/cert.pem" /etc/ssl/certs/ca-certificates.crt
  exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env PYTHONPATH="$4" NO_PROXY="*" GST_REGISTRY_1_0="$3/gst-registry.bin" GST_REGISTRY_UPDATE=no /usr/bin/python3 -B "$6/tools/evalscope/gpu_exclusive.py" --output "$6/.q4t-work/outbound-$5/lease" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -B "$3/issued-dial-sdk.py" run "$5"
' carrier "$uid" "$gid" "$stage" "$deps" "$1" "$repo"
