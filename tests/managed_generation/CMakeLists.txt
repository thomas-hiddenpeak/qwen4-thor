cmake_minimum_required(VERSION 3.25)
project(managed_generation_fixture LANGUAGES CXX)
set(Q4T_BUILD_TESTS OFF)
include(../../cmake/ServiceCLI.cmake)
# Explicit manual acceptance only. Never register a model launch with CTest.
add_executable(generation_contracts controller.cpp
  ../../src/service/native_gateway_spec.cpp)
target_include_directories(generation_contracts PRIVATE ../../src/service)
target_link_libraries(generation_contracts PRIVATE q4t_native_state)
target_compile_options(generation_contracts PRIVATE -Wall -Wextra -Werror)
