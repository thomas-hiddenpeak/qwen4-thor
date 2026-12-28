cmake_minimum_required(VERSION 3.25)
project(native_service_contracts LANGUAGES CXX)
set(Q4T_BUILD_TESTS OFF)
# FakeModel reports a structured backend. Also compile the CLI without it.
set(Q4T_ENABLE_XGRAMMAR ON)
include(../../cmake/ServiceCLI.cmake)
# Only this isolated host project links the fake observer. Its "model" is
# the same CPU test executable. No process can load NVML, CUDA or real weights.
get_target_property(sources q4t_guardian SOURCES)
list(FILTER sources EXCLUDE REGEX "/native_observer.cpp$")
set_property(TARGET q4t_guardian PROPERTY SOURCES "${sources}")
target_sources(q4t_guardian PRIVATE observer.cpp)
target_include_directories(q4t_guardian PRIVATE ../../src/service)
target_compile_definitions(q4t_guardian PRIVATE Q4T_NATIVE_HOST_FIXTURE=1)
add_executable(unstructured_cli unstructured.cpp ../../src/service/native_cli.cpp)
target_link_libraries(unstructured_cli PRIVATE q4t_native_state)
target_include_directories(unstructured_cli PRIVATE "${pin_dir}")
target_compile_options(unstructured_cli PRIVATE -Wall -Wextra -Werror)
add_dependencies(unstructured_cli q4t_guardian)
add_executable(native_contracts contracts.cpp ../../src/service/native_controller.cpp
  ../../src/server/client_policy_admin.cpp)
add_dependencies(native_contracts unstructured_cli)
target_link_libraries(native_contracts PRIVATE q4t_service_cli)
target_include_directories(native_contracts PRIVATE ../../src/service)
target_compile_options(native_contracts PRIVATE -Wall -Wextra -Werror)
enable_testing()
add_test(NAME native_model_relocation COMMAND native_contracts --test-relocation)
set_tests_properties(native_model_relocation PROPERTIES TIMEOUT 100)
add_test(NAME native_model_contracts COMMAND native_contracts --test-models)
set_tests_properties(native_model_contracts PROPERTIES TIMEOUT 50)
add_test(NAME native_object_contracts COMMAND native_contracts --test-objects)
set_tests_properties(native_object_contracts PROPERTIES TIMEOUT 50)
add_test(NAME native_memory_contracts COMMAND native_contracts --test-memory)
set_tests_properties(native_memory_contracts PROPERTIES TIMEOUT 118)
add_test(NAME native_service_contracts COMMAND native_contracts)
set_tests_properties(native_service_contracts PROPERTIES TIMEOUT 140)
set(Q4T_TEST_INGRESS "" CACHE FILEPATH
    "Installed native q4t-ingress used for the supervised gateway test")
if(Q4T_TEST_INGRESS)
  if(NOT EXISTS "${Q4T_TEST_INGRESS}" OR IS_DIRECTORY "${Q4T_TEST_INGRESS}")
    message(FATAL_ERROR "Q4T_TEST_INGRESS must name an installed executable")
  endif()
  q4t_pin_release_ingress("${Q4T_TEST_INGRESS}" "${Q4T_TEST_INGRESS}" OFF)
  target_compile_definitions(native_contracts PRIVATE Q4T_TEST_RELEASE_SET=1)
  add_test(NAME native_gateway_contracts
    COMMAND native_contracts --test-ingress "${Q4T_TEST_INGRESS}")
  set_tests_properties(native_gateway_contracts PROPERTIES TIMEOUT 50)
endif()
# Test-only adapter for the former manager's differential contract. The
# product build exposes no journal mutation endpoint or interpreter check.
add_executable(selection_contracts selection.cpp)
target_include_directories(selection_contracts PRIVATE ../../src/service)
target_link_libraries(selection_contracts PRIVATE q4t_native_state)
target_compile_options(selection_contracts PRIVATE -Wall -Wextra -Werror)
add_executable(profile_runtime_contracts profile_runtime.cpp)
target_include_directories(profile_runtime_contracts PRIVATE ../../src/service)
target_link_libraries(profile_runtime_contracts PRIVATE q4t_native_state)
target_compile_options(profile_runtime_contracts PRIVATE -Wall -Wextra -Werror)
# Substitute the fixture reader at link time. No runtime fault switches.
# Opt-in disposable resource group test, run by resource_permit_device.py.
add_executable(resource_permit_contracts resource_permit.cpp)
target_include_directories(resource_permit_contracts PRIVATE ../../src/service)
target_link_libraries(resource_permit_contracts PRIVATE q4t_native_state)
target_compile_options(resource_permit_contracts PRIVATE -Wall -Wextra -Werror)

add_executable(resource_observer_contracts resource_observer.cpp)
target_include_directories(resource_observer_contracts PRIVATE ../../src/service)
target_link_libraries(resource_observer_contracts PRIVATE q4t_native_state)
target_compile_options(resource_observer_contracts PRIVATE -Wall -Wextra -Werror)
add_test(NAME native_resource_observer_contracts COMMAND resource_observer_contracts)
set_tests_properties(native_resource_observer_contracts PROPERTIES TIMEOUT 26)
# Use the production managed journal and its private self-exec path. Failure
# injection is linked only into this host test program.
add_executable(recovery_contracts recovery.cpp ../../src/service/native_journal.cpp)
target_include_directories(recovery_contracts PRIVATE ../../src/service)
target_link_libraries(recovery_contracts PRIVATE q4t_native_state)
target_compile_options(recovery_contracts PRIVATE -Wall -Wextra -Werror)
target_link_options(recovery_contracts PRIVATE
  -Wl,--wrap=renameat,--wrap=pwrite,--wrap=fsync)
# Disposable CPU roots only. No model, GPU, or public command dispatcher.
add_executable(custody_contracts custody.cpp)
target_include_directories(custody_contracts PRIVATE ../../src/service)
target_link_libraries(custody_contracts PRIVATE q4t_native_state)
target_compile_options(custody_contracts PRIVATE -Wall -Wextra -Werror)
target_link_options(custody_contracts PRIVATE
  -Wl,--wrap=renameat,--wrap=fork,--wrap=open)
# Needs an explicitly approved package. Never enumerate operator state in CTest.
add_executable(managed_model_contracts managed_model.cpp)
target_include_directories(managed_model_contracts PRIVATE ../../src/service)
target_link_libraries(managed_model_contracts PRIVATE q4t_native_state)
target_compile_options(managed_model_contracts PRIVATE -Wall -Wextra -Werror)
# Synthetic service identity and private usage journal. No model or GPU.
add_executable(managed_usage_contracts managed_usage.cpp)
target_include_directories(managed_usage_contracts PRIVATE ../../src/service)
target_link_libraries(managed_usage_contracts PRIVATE q4t_native_state)
target_compile_options(managed_usage_contracts PRIVATE -Wall -Wextra -Werror)
# Real policy administrator in owned CPU processes. Reply faults are
# injected at link time only in the test program.
add_executable(usage_handoff_contracts usage_handoff.cpp
  ../../src/server/client_policy_admin.cpp)
target_include_directories(usage_handoff_contracts PRIVATE ../../src/service)
target_link_libraries(usage_handoff_contracts PRIVATE q4t_native_state)
target_compile_options(usage_handoff_contracts PRIVATE -Wall -Wextra -Werror)
target_link_options(usage_handoff_contracts PRIVATE -Wl,--wrap=recvmsg)
# Real q4t-ingress with an explicitly synthetic loopback backend. The parent
# injects a lost administrator response only in this isolated test binary.
add_executable(managed_access_contracts managed_access.cpp)
target_include_directories(managed_access_contracts PRIVATE ../../src/service)
target_link_libraries(managed_access_contracts PRIVATE q4t_native_state)
target_compile_options(managed_access_contracts PRIVATE -Wall -Wextra -Werror)
target_link_options(managed_access_contracts PRIVATE -Wl,--wrap=recvmsg)

add_executable(managed_gateway_plan gateway_plan.cpp
  ../../src/service/native_gateway_spec.cpp)
target_include_directories(managed_gateway_plan PRIVATE ../../src/service)
target_link_libraries(managed_gateway_plan PRIVATE q4t_native_state)
target_compile_options(managed_gateway_plan PRIVATE -Wall -Wextra -Werror)
