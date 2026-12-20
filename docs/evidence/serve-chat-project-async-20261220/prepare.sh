set -euo pipefail
d=docs/evidence/serve-chat-project-async-20261220
w=.q4t-work/serve-chat-project-async-20261220
base=docs/evidence/serve-project-beta-20261220
test ! -e "$w/live" && test ! -e "$w/lease" || exit 1
umask 077
mkdir -p "$w/client"
archive="$REGISTERED_CHECKOUT/build/clients/26bc9b6d47e699301e5788c367143662b5f5b74e6c0fc177ce0baf4ab190f16c/q4t-chat-responses-handoff.tar.gz"
test "$(sha256sum "$archive"|cut -d' ' -f1)" = 26bc9b6d47e699301e5788c367143662b5f5b74e6c0fc177ce0baf4ab190f16c
tar -xzf "$archive" -C "$w/client"
cp "$d/action.py" "$d/exercise.py" "$d/action.mjs" "$w"
sed 's/serve-structured-phase-20261219/serve-reference-message-lookup-20261220/g;s/Beta L2 deadline/Chat L2 deadline/g' "$base/driver.py" > "$w/driver.py"
node --check "$w/action.mjs"
python3 -IB -c 'import sys;[compile(open(p).read(),p,"exec") for p in sys.argv[1:]]' "$w"/*.py
"$SDK_PYTHON" -IB "$w/driver.py" "$REGISTERED_CHECKOUT" "$w/preflight" "$SDK_ENVIRONMENTS"
