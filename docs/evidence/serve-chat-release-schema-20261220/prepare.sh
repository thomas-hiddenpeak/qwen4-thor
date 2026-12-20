set -euo pipefail
d=docs/evidence/serve-chat-release-schema-20261220
w=.q4t-work/serve-chat-release-schema-20261220
base=docs/evidence/serve-project-beta-20261220
umask 077
mkdir -p "$w/client"
archive="$REGISTERED_CHECKOUT/build/clients/8758cc57df0323c370ce173be04026ed1145f23f39e890bde7ed7bdfc13132f8/q4t-chat-responses-handoff.tar.gz"
test "$(sha256sum "$archive"|cut -d' ' -f1)" = 8758cc57df0323c370ce173be04026ed1145f23f39e890bde7ed7bdfc13132f8
tar -xzf "$archive" -C "$w/client"
cp "$d/action.py" docs/evidence/serve-chat-answer-proof-20261220/exercise.py "$w"
sed 's/serve-structured-phase-20261219/serve-response-tools-echo-20261220/g;s/Beta L2 deadline/Chat L2 deadline/g' "$base/driver.py" > "$w/driver.py"
"$SDK_PYTHON" -IB "$w/driver.py" "$REGISTERED_CHECKOUT" "$w/preflight" "$SDK_ENVIRONMENTS"
