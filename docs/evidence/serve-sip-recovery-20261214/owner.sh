set -eu
w=$(dirname "$0")
v=$1
prev=build/serve-memory-observation-20261214
objs=build/serve-chat-audio-cache-20261214/retained
p="$w/$v"
args=()
if [ "$v" = after ]; then
  args=(src/server/sip_service.cpp src/server/sip_child.cpp)
fi
g++-14 -std=c++23 -pthread -O1 -Wall -Wextra -Werror -Iinclude -Isrc/server -I"$prev/identity/generated" "$w/main.cpp" tests/server_sip_owner_fixture.cpp "${args[@]}" -Wl,--start-group "$prev/libq4t_server.a" "$objs"/libq4t_{io,text,trace,guardian_process,program_javascript,model}.a build/serve-observer-mov-release-20261213/primary/source/build/production/_deps/q4t_xgrammar-build/libxgrammar.a "$prev/q4t-regex/libq4t_regex.a" -Wl,--end-group -licuuc -licui18n -ldl -o "$p/owner"
