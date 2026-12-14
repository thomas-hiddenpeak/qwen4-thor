set -eu
cd "$(dirname "$0")"/../..
rt=build/serve-isolated-worker-memory-20261214
base=build/serve-chat-audio-cache-20261214/retained
export Q4T_TEST_OUTPUT_DIR="$PWD/$rt/tmp"
mkdir -p "$Q4T_TEST_OUTPUT_DIR"
g++-14 -DQ4T_GRAMMAR_PROCESS_TESTS=1 -DQ4T_ENABLE_XGRAMMAR=1 -std=c++23 -O1 -Wall -Wextra -Werror -Iinclude -I"$rt/identity/generated" -Itests -Isrc/server -pthread -c "$rt/pdf.cpp" -o "$rt/pdf.o"
nv=build/serve-observer-mov-release-20261213/primary/source/build/production
g++-14 -pthread "$rt"/fixture.cpp.o "$rt"/{grammar_process,file_pdf}.cpp.o "$rt"/server_grammar_process_test.cpp.o "$rt/pdf.o" -Wl,--start-group "$rt"/libq4t_server.a "$base"/libq4t_{trace,io,runtime,text,program_javascript,model,quant,guardian_process,startup_plan,ple}.a "$nv"/_deps/q4t_xgrammar-build/libxgrammar.a "$nv"/q4t-regex/libq4t_regex.a -Wl,--end-group -ldl -lm -licui18n -licuuc -licudata -luring -L/usr/local/cuda-13.3/targets/sbsa-linux/lib -Wl,-rpath,/usr/local/cuda-13.3/targets/sbsa-linux/lib -lcudart -lcublasLt -lrt -o "$rt/pdf"
CUDA_VISIBLE_DEVICES=0 CUDA_MPS_PIPE_DIRECTORY=/fixture/private "$rt/pdf" pdf_no_worker_headroom_is_retryable_service_capacity
