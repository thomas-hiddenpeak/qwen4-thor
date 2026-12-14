set -eu
cd "$(dirname "$0")"/../..
rt=build/serve-auxiliary-reservations-20261214
export Q4T_TEST_OUTPUT_DIR="$PWD/$rt/tests"
mkdir -p "$Q4T_TEST_OUTPUT_DIR"
base=build/serve-chat-audio-cache-20261214/retained
set -- "$rt/fixture.cpp" src/server/object_store.cpp tests/server_{http_request,live_session,live_recording,responses_websocket,websocket_session,realtime_conversation_session,aligner_service,asr_service,tts_service,speaker_service,separator_service,embeddings_api}_test.cpp
for t do
  obj="$rt/$(basename "$t").o"
  if ! test -f "$obj" || test "$t" -nt "$obj";then
    extra=(); case "$t" in src/server/object_store.cpp|tests/server_live_recording_test.cpp) extra=(-DQ4T_GRAMMAR_PROCESS_TESTS);; esac
    g++-14 "${extra[@]}" -Wall -Wextra -Werror -O1 -std=c++23 -Iinclude -I"$rt/identity/generated" -Itests -Isrc/server -pthread -c "$t" -o "$obj"
  fi
done
nv=build/serve-observer-mov-release-20261213/primary/source/build/production
g++-14 -pthread "$rt"/fixture.cpp.o "$rt"/object_store.cpp.o "$rt"/server_*_test.cpp.o -Wl,--start-group "$rt"/libq4t_server.a "$base"/libq4t_{trace,io,runtime,text,program_javascript,model,quant,guardian_process,startup_plan,ple}.a "$nv"/_deps/q4t_xgrammar-build/libxgrammar.a "$nv"/q4t-regex/libq4t_regex.a -Wl,--end-group -ldl -lm -licui18n -licuuc -licudata -luring -L/usr/local/cuda-13.3/targets/sbsa-linux/lib -Wl,-rpath,/usr/local/cuda-13.3/targets/sbsa-linux/lib -lcudart -lcublasLt -lrt -o "$rt/contracts"
"$rt/contracts"
