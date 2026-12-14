set -eu
stage=$(dirname "$0")
g++-14 -std=c++23 -pthread -O1 -Wall -Wextra -Werror -Iinclude -Isrc/server "$stage/before.cpp" src/server/{grammar_process,worker_io_broker}.cpp -o "$stage/after"
timeout 10 "$stage/after"
