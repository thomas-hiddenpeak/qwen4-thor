#!/bin/sh
set -eu
here=$(dirname "$(readlink -f "$0")")
repo=$(realpath "$here/../..")
test -f "$repo/.q4t-work/issued-python-voice-light-01/light.json"
test ! -e "$repo/.q4t-work/issued-python-voice-light-01/lease"
exec sudo -n unshare --net sh -ec '
  ip link set lo up
  cd "$3"
  exec setpriv --reuid "$1" --regid "$2" --init-groups --reset-env env NO_PROXY="*" timeout --kill-after=15s 525s /usr/bin/python3 -B "$3/tools/evalscope/gpu_exclusive.py" --output "$3/.q4t-work/issued-python-voice-light-01/lease" --compute-backend nvml --nvml-session --inherit-lease -- /usr/bin/python3 -B "$4/issued_light.py" run
' voice-python "$(id -u)" "$(id -g)" "$repo" "$here"
