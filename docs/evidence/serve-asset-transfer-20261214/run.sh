set -eu
where="$(dirname "$0")"
out="$1"
m=/home/rm01/models/dev/qwen4-thor/build/service/engine/manifest.json
sudo -n /usr/bin/python3 -IB tools/serve_startup_memory/asset_staging.py --binary "$where/cpu/q4t_model_asset_tests" --asr "$(jq -er '.settings.native_asr.directory' "$m")" --vad "$(jq -er '.settings.native_asr.vad.directory' "$m")" > "$out/kernel.json"
python3 -IB "$where/device.py" "$out/execution"
