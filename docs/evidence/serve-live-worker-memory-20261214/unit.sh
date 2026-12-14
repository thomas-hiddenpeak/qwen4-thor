set -eu
cd "$(dirname "$0")"/../..
stage=build/serve-live-worker-memory-20261214
base=build/serve-chat-audio-cache-20261214/retained
export Q4T_TEST_OUTPUT_DIR="$PWD/$stage/tmp"
mkdir -p "$Q4T_TEST_OUTPUT_DIR"
nv=build/serve-observer-mov-release-20261213/primary/source/build/production
extra=()
if [ "$1" = before ];then
  prev=build/serve-worker-visibility-20261214
  extra+=(-I"$stage/old")
else
  prev="$stage"
fi
g++-14 -Wall -Wextra -Werror -O1 -std=c++23 "${extra[@]}" -Iinclude -I"$prev/identity/generated" -Itests -Isrc/server -pthread tests/{test_main,server_http_request_test,runtime_cgroup_memory_test}.cpp -Wl,--start-group "$prev"/libq4t_server.a "$base"/libq4t_{trace,io,runtime,text,program_javascript,model,quant,guardian_process,startup_plan,ple}.a "$nv"/_deps/q4t_xgrammar-build/libxgrammar.a "$nv"/q4t-regex/libq4t_regex.a -Wl,--end-group -ldl -lm -licui18n -licuuc -licudata -luring -L/usr/local/cuda-13.3/targets/sbsa-linux/lib -Wl,-rpath,/usr/local/cuda-13.3/targets/sbsa-linux/lib -lcudart -lcublasLt -lrt -o "$stage/$1-contracts"
if [ "$1" = before ]; then
  timeout 30 "$stage/$1-contracts" --required-list "$stage/repro.txt"
else
  timeout 55 "$stage/$1-contracts"
fi
