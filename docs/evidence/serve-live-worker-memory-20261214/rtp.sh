set -eu
base=$(realpath "$(dirname "$0")")
export CUDA_VISIBLE_DEVICES=""
export Q4T_SIP_MEDIA_WORKER="$base/q4t-sip-media"
export PYTHONPATH="/home/rm01/models/dev/qwen4-thor/.q4t-work/serve-live-20261123/sip-media/deps/root/usr/lib/python3/dist-packages"
exec timeout 100s python3 -B -m unittest -v tools.serve_live.test_sip_media.MediaTest
