set -eu
stage=$(dirname "$0")
g++-14 -std=c++23 -pthread -O1 -Wall -Wextra -Werror -Iinclude -Isrc/server "$stage/before.cpp" "$stage/before-grammar.cpp" src/server/worker_io_broker.cpp -o "$stage/before"
timeout 10 "$stage/before"
