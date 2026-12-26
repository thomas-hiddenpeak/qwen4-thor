cmake_minimum_required(VERSION 3.25)
project(managed_generation_fixture LANGUAGES CXX)
set(Q4T_BUILD_TESTS OFF)
include(../../cmake/ServiceCLI.cmake)
target_compile_definitions(q4t_native_state PUBLIC Q4T_MANAGED_PREFLIGHT_FIXTURE=1)
# Explicit manual acceptance only. Never register a model launch with CTest.
add_executable(generation_contracts controller.cpp
  ../../src/service/native_gateway_spec.cpp)
target_include_directories(generation_contracts PRIVATE ../../src/service)
target_link_libraries(generation_contracts PRIVATE q4t_native_state)
target_compile_options(generation_contracts PRIVATE -Wall -Wextra -Werror)

# This is the only build that can supply a synthetic managed configuration.
# The production program has no command reading these test settings.
target_compile_definitions(q4t_guardian PRIVATE Q4T_MANAGED_SESSION_FIXTURE=1)
target_include_directories(q4t_guardian PRIVATE . ../../src/service)
target_sources(q4t_guardian PRIVATE session_driver.cpp)
add_executable(session_model session_model.cpp ../../src/server/client_policy_admin.cpp)
target_link_libraries(session_model PRIVATE q4t_native_state)
target_include_directories(session_model PRIVATE ../../src/service)
target_compile_options(session_model PRIVATE -Wall -Wextra -Werror)

# Stand-in executable for malformed receipts, failure and stop ordering.
add_executable(session_probe session_probe.cpp)
target_compile_features(session_probe PRIVATE cxx_std_23)
target_compile_options(session_probe PRIVATE -Wall -Wextra -Werror)

# Only compare launch inputs. This target cannot execute a model.
add_executable(managed_inputs inputs.cpp ../../src/service/native_gateway_spec.cpp)
target_include_directories(managed_inputs PRIVATE ../../src/service ../native_service_host)
target_link_libraries(managed_inputs PRIVATE q4t_native_state)
target_compile_options(managed_inputs PRIVATE -Wall -Wextra -Werror)

# Read a stopped publication under shared locks. Write only to test scratch.
add_executable(managed_selection selection.cpp ../../src/service/native_gateway_spec.cpp)
target_include_directories(managed_selection PRIVATE ../../src/service ../native_service_host)
target_link_libraries(managed_selection PRIVATE q4t_native_state)
target_compile_options(managed_selection PRIVATE -Wall -Wextra -Werror)

# Never dispatch a model. The test barrier can only verify EOF.
add_executable(managed_preflight preflight.cpp ../../src/service/native_gateway_spec.cpp)
target_include_directories(managed_preflight PRIVATE ../../src/service)
target_link_libraries(managed_preflight PRIVATE q4t_native_state)
target_compile_options(managed_preflight PRIVATE -Wall -Wextra -Werror)
target_sources(managed_preflight PRIVATE launch_guard.cpp
  ../../src/service/native_observer.cpp)
target_link_libraries(managed_preflight PRIVATE ${CMAKE_DL_LIBS})
if(Q4T_TEST_NVML_INCLUDE_DIR)
  target_include_directories(managed_preflight SYSTEM PRIVATE
    "${Q4T_TEST_NVML_INCLUDE_DIR}")
endif()

add_executable(managed_progress progress.cpp)
target_include_directories(managed_progress PRIVATE ../../src/service)
target_link_libraries(managed_progress PRIVATE q4t_native_state)
target_compile_options(managed_progress PRIVATE -Wall -Wextra -Werror)
