#!/usr/bin/env bash
# From repository root. Compile only, never initialize CUDA or start a service.
set -eu
export TMPDIR="$PWD/.q4t-work/d2-1653"
mkdir -p "$TMPDIR"
cuda=${CUDA_HOME:-/usr/local/cuda-13.3}
flags=(-std=c++23 -Iinclude -Isrc/server)
case ${2:-shared} in
  shared) flags+=(-DQ4T_D2_PROTOTYPE -DQ4T_D2_SHARE) ;;
  private) flags+=(-DQ4T_D2_PROTOTYPE) ;;
  fixed) ;;
  *) exit 2 ;;
esac
case "$1" in
  cuda)
    for name in qsa_decode full_attention decoder_layer model; do
      echo "compile $name.cu ${2:-shared}"
      "$cuda/bin/nvcc" -ccbin g++-14 -arch=sm_110a --expt-relaxed-constexpr \
        "${flags[@]}" -Xcompiler=-Wall,-Wextra,-Werror -c "src/model/$name.cu" \
        -o "$TMPDIR/$name.o"
    done ;;
  server)
    flags+=(-DQ4T_STARTUP_RESERVATION=1)
    for name in runtime/{startup_model_plan,cuda_allocation_quota} server/{session_state,session_cache,chat_generation,chat_embeddings}; do
      echo "compile $name.cpp ${2:-shared}"
      g++-14 "${flags[@]}" -Wall -Wextra -Werror -isystem "$cuda/include" \
        -c "src/$name.cpp" -o "$TMPDIR/${name##*/}.o"
    done ;;
  *) exit 2 ;;
esac
