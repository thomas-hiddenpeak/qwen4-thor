set -eu
d=$(dirname "$0")
g++-14 -std=c++23 -O1 -Wall -Wextra -Werror -Iinclude -Isrc/server "$d/loop.cpp" src/service/live_worker_exec.cpp src/trace/sha256.cpp "$d/libq4t_server.a" -Wl,--wrap=waitpid -o "$d/loop"
CUDA_VISIBLE_DEVICES='' timeout 25s "$d/loop" "$(sha256sum "$d/q4t-sip-media"|cut -d' ' -f1)"
