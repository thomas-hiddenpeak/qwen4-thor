set -euo pipefail
d=docs/evidence/serve-chat-answer-proof-20261220
w=.q4t-work/serve-chat-answer-proof-20261220
base=docs/evidence/serve-project-beta-20261220
umask 077
mkdir -p "$w/client"
archive="$REGISTERED_CHECKOUT/build/clients/2f7e9652445835b08d6bbff0d4980b9f06726f4a1914b888af286aa94e8cfbd3/q4t-chat-responses-handoff.tar.gz"
test "$(sha256sum "$archive"|cut -d' ' -f1)" = 2f7e9652445835b08d6bbff0d4980b9f06726f4a1914b888af286aa94e8cfbd3
tar -xzf "$archive" -C "$w/client"
cp "$d"/{action,exercise}.py "$w"
sed 's/serve-structured-phase-20261219/serve-implicit-targets-20261220/g;s/Beta L2 deadline/Chat L2 deadline/g' "$base/driver.py" > "$w/driver.py"
"$SDK_PYTHON" -IB "$w/driver.py" "$REGISTERED_CHECKOUT" "$w/preflight" "$SDK_ENVIRONMENTS"
