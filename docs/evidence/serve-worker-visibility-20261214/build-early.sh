set -eu
where="$(dirname "$0")"
cuda=/usr/local/cuda-13.3/targets/sbsa-linux
for tag in before after; do
  selected="$where/$tag"
  source=src/server
  if test "$tag" = before; then source="$selected"; fi
  g++-14 -std=c++23 -Wall -Wextra -Werror -O1 -pthread -Iinclude -Isrc/server -I"$cuda/include" "$where/early.cpp" "$source"/grammar_process.cpp src/server/worker_io_broker.cpp -L"$cuda/lib" -Wl,-rpath,"$cuda/lib" -lcudart -o "$selected/early"
done
