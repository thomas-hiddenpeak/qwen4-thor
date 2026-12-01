#!/bin/sh
set -eu
here=$(dirname "$(readlink -f "$0")")
cd "$here"
cuda=/usr/local/cuda-13.3/targets/sbsa-linux
check=$(mktemp -d "$here/cpu.XXXXXX")
trap 'rm -rf "$check"' EXIT
g++-14 -std=c++23 -O2 -fPIC -fvisibility=hidden -Wall -Wextra -Werror -isystem "$cuda/include" -shared cuda_alloc.cpp -o cuda_alloc.so -L"$cuda/lib" -Wl,-rpath,"$cuda/lib" -lcupti -Wl,-z,defs
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -isystem "$cuda/include" test_alloc.cpp -o "$check/cpu" -L"$cuda/lib" -Wl,-rpath,"$cuda/lib" -lcupti
(umask 077 && truncate -s 327744 "$check/sink" && touch "$check/wrong")
ln -s "$check/sink" "$check/symlink"
"$check/cpu" "$check/sink" "$check/symlink" "$check/wrong"
nm -D --defined-only cuda_alloc.so | rg -w InitializeInjection
