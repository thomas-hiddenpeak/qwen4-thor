#!/usr/bin/env bash
# Independent CPU test. No CUDA runtime, model load or service.
set -eu
export TMPDIR="$PWD/.q4t-work/d2-1653"
mkdir -p "$TMPDIR"
cuda=${CUDA_HOME:-/usr/local/cuda-13.3}
flags=(-std=c++23 -ffunction-sections -Wall -Wextra -Werror -Iinclude -isystem "$cuda/include"
       -DQ4T_D2_PROTOTYPE -DQ4T_D2_SHARE -DQ4T_CACHE_WORKER_ENTRY -pthread)
sources=(tests/{test_main,model_sequence_test}.cpp
         src/server/{session_cache,cache_io,cache_worker,grammar_process}.cpp
         src/server/{worker_io_broker,server_options,object_store_options}.cpp
         src/server/{tts,separator,speaker}_service.cpp
         src/audio/{speaker,separator}_layout.cpp
         src/trace/sha256.cpp src/io/json.cpp research/d2/host.cpp)
objects=()
for src in "${sources[@]}"; do
  obj="$TMPDIR/host-${src##*/}.o"
  g++-14 "${flags[@]}" -c "$src" -o "$obj"
  objects+=("$obj")
done
g++-14 -pthread -Wl,--gc-sections "${objects[@]}" -o "$TMPDIR/d2-host"
"$TMPDIR/d2-host"
