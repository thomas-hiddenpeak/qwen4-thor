cmake_minimum_required(VERSION 3.25)
project(q4t_message_profile_probe LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(Threads REQUIRED)
include(../../cmake/ChatProtocolIdentity.cmake)
add_executable(template_probe template_probe.cpp
  ../../src/server/reasoning_options.cpp
  ../../src/server/chat_template.cpp ../../src/server/chat_contract.cpp
  ../../src/server/chat_tool_history.cpp ../../src/server/input_contract.cpp
  ../../src/server/output_constraints.cpp ../../src/server/output_schema.cpp
  ../../src/server/http_response.cpp ../../src/server/http_request.cpp
  ../../src/server/chat_audio_output.cpp ../../src/server/chat_audio_inputs.cpp
  ../../src/server/custom_tools.cpp ../../src/server/legacy_tools.cpp
  ../../src/server/chat_storage_options.cpp ../../src/server/file_input.cpp
  ../../src/server/media_admission.cpp ../../src/server/prediction.cpp
  ../../src/server/web_search_contract.cpp ../../src/server/mcp_content.cpp
  ../../src/server/moderation.cpp ../../src/server/prompt_cache_policy.cpp
  ../../src/server/schema_graph.cpp ../../src/server/sampling.cpp
  ../../src/server/schema_decimal.cpp ../../src/server/file_fetch_policy.cpp
  ../../src/server/text_stop.cpp ../../src/trace/sha256.cpp
  ../../src/io/json.cpp ../../src/text/tokenizer.cpp ../../src/text/unicode.cpp)
target_include_directories(template_probe PRIVATE ../../include
  ${Q4T_CHAT_PROTOCOL_INCLUDE_DIR})
# Keep only the CPU contract and rendering paths in the standalone probe.
target_compile_options(template_probe PRIVATE -Wall -Wextra -Werror
  -ffunction-sections -fdata-sections)
target_link_options(template_probe PRIVATE -Wl,--gc-sections)
target_link_libraries(template_probe PRIVATE Threads::Threads)
