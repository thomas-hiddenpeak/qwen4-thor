# Run only the Chat SDK cases. The ordinary change check uses a local transport.
set -euo pipefail
umask 077
w=.q4t-work/serve-chat-project-async-20261220
sdk=$SDK_ENVIRONMENTS
apps=tools/examples
mkdir -p "$w"
for version in 2.8.1 2.33.0 3.42.1 3.55.1; do
  exe=$(python3 -IB -c "import json;print(json.load(open('$sdk'))['python-$version'])")
  Q4T_CHAT_PY_SDK="$version" "$exe" -B -m unittest -v tools.examples.test_response_project_receipt.AsyncChatTests > "$w/verified-python-$version.log" 2>&1 &
done
for version in 6.34.0 7.47.0; do
  exe=$(python3 -IB -c "import json;print(json.load(open('$sdk'))['node-$version'])")
  Q4T_LOOKUP_SDK_VERSION="$version" Q4T_LOOKUP_SDK_DIR="$exe" node --test --test-reporter=tap --test-name-pattern='Chat ' "$apps/js/test_response_project_receipt.mjs" > "$w/verified-node-$version.tap" 2>&1 &
done
wait
python3 -IB docs/evidence/serve-chat-project-async-20261220/contracts.py "$w"
