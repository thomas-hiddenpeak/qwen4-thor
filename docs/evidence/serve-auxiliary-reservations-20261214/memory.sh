set -eu
cd "$(dirname "$0")"/../..
where=build/serve-auxiliary-reservations-20261214
g++-14 -std=c++23 -Wall -Wextra -Werror -O1 -pthread -Iinclude -Isrc/server -I/usr/local/cuda-13.3/targets/sbsa-linux/include -DQ4T_STARTUP_RESERVATION tests/test_main.cpp tests/server_{device_memory,speech_weight_memory}_test.cpp -o "$where/speech-contracts"
"$where/speech-contracts"
