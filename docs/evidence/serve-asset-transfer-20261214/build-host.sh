set -eu
where="$(dirname "$0")"
cmake -S "$where/host" -B "$where/cpu" -GNinja -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_CXX_FLAGS=-O1
cmake --build "$where/cpu" --target q4t_model_asset_tests --parallel 5
"$where/cpu/q4t_model_asset_tests" --list > "$where/available.txt"
