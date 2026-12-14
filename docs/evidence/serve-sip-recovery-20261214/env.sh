set -eu
ww=$(realpath "$(dirname "$0")")
export Q4T_SIP_OWNER_FIXTURE="$ww/$1/owner"
export Q4T_OPENAI_SDK_ROOT="$PWD/build/serve-client-cancel-20261214/sdk6/node_modules/openai"
export Q4T_SIP_WORKER="$ww/$1/q4t-live-sip"
export Q4T_SIP_MEDIA_WORKER="$ww/$1/q4t-sip-media"
export TMPDIR="$ww/tmp" CUDA_VISIBLE_DEVICES=""
shift
exec python3 -B -m unittest -v "$@"
