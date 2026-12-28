# Build only the managed operator and its own supervised programs. This graph
# must not pull in the inference server, model libraries or script engines.
cmake_minimum_required(VERSION 4.0)
project(q4t_control LANGUAGES CXX CUDA)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_CUDA_STANDARD 23)
set(CMAKE_CUDA_STANDARD_REQUIRED ON)
set(Q4T_CUDA_ARCHITECTURES "110a" CACHE STRING "CUDA probe architecture")
set(CMAKE_CUDA_ARCHITECTURES "${Q4T_CUDA_ARCHITECTURES}")
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/bin")
set(Q4T_BUILD_TESTS OFF)
if(Q4T_ENABLE_LEGACY_SERVICE)
  message(FATAL_ERROR "The managed control package requires the native dispatcher")
endif()
set(Q4T_ENABLE_XGRAMMAR ON)
find_package(CUDAToolkit REQUIRED)
include(../GuardianProcess.cmake)
include(../NativeIngress.cmake)
if(NOT Q4T_ENABLE_NATIVE_TLS)
  message(FATAL_ERROR "The managed control package requires TLS capability")
endif()
include(../RecoveryProbe.cmake)
include(../ServiceCLI.cmake)

set(service "${CMAKE_CURRENT_SOURCE_DIR}/../../src/service")
target_compile_definitions(q4t_service_cli PRIVATE Q4T_MANAGED_ONLY=1)
add_executable(q4t_control "${service}/native_control_main.cpp")
target_link_libraries(q4t_control PRIVATE q4t_service_cli)
set_target_properties(q4t_control PROPERTIES OUTPUT_NAME q4t)
q4t_check_native_links(q4t_control control)
q4t_check_native_links(q4t_cuda_probe probe)

# A privileged entry in this package must pin the control-only program.
set(dir "${CMAKE_CURRENT_BINARY_DIR}/entry-pin/$<CONFIG>")
set(script "${CMAKE_CURRENT_SOURCE_DIR}/../NativeResourcePin.cmake")
set(header "${dir}/native_resource_pin.h")
add_custom_command(OUTPUT "${header}"
  COMMAND "${CMAKE_COMMAND}" -E make_directory "${dir}"
  COMMAND "${CMAKE_COMMAND}" "-DENGINE=$<TARGET_FILE:q4t_control>"
    "-DOUTPUT=${header}" -P "${script}"
  DEPENDS q4t_control "${script}" VERBATIM)
add_executable(q4t_control_enter "${service}/native_resource_entry.cpp" "${header}")
target_link_libraries(q4t_control_enter PRIVATE q4t_resource_admin)
target_include_directories(q4t_control_enter PRIVATE "${dir}")
target_compile_definitions(q4t_control_enter PRIVATE Q4T_MANAGED_ONLY=1)
set_target_properties(q4t_control_enter PROPERTIES OUTPUT_NAME q4t-resource-enter)
q4t_check_native_links(q4t_control_enter entry)
q4t_check_native_links(q4t_device_control control)

# Capture bytes at link time. The packager compares the input files against
# these build outputs rather than accepting an editable list from the source.
set(pins "${CMAKE_CURRENT_BINARY_DIR}/control-pins/$<CONFIG>")
set(pin "${CMAKE_CURRENT_SOURCE_DIR}/ImagePin.cmake")
set(headers "")
foreach(role IN ITEMS control guardian ingress cuda_probe device_control
                      resource_control control_enter)
  set(target "q4t_${role}")
  set(header "${pins}/${role}.inc")
  set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${pin}")
  add_custom_command(TARGET ${target} POST_BUILD BYPRODUCTS "${header}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${pins}"
    COMMAND "${CMAKE_COMMAND}" "-DPROGRAM=$<TARGET_FILE:${target}>"
      "-DOUTPUT=${header}" -P "${pin}" VERBATIM)
  list(APPEND headers "${header}")
endforeach()
add_executable(q4t_control_pack "${service}/native_control_pack.cpp"
  "${service}/native_capacity_pack.cpp"
  "${service}/native_business_pack.cpp"
  "${service}/native_service_pack.cpp"
  "${service}/native_image_pack.cpp" ${headers})
set_target_properties(q4t_control_pack PROPERTIES OUTPUT_NAME q4t-control-pack
  RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tools")
target_link_libraries(q4t_control_pack PRIVATE q4t_native_state)
target_compile_options(q4t_control_pack PRIVATE -Wall -Wextra -Werror)
target_include_directories(q4t_control_pack PRIVATE "${pins}")
q4t_check_native_links(q4t_control_pack control)
