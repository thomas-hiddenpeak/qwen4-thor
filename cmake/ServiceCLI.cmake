# Host-only management dispatch, shared by the engine and CPU contract fixture.
include_guard(GLOBAL)
set(q4t_service_root "${CMAKE_CURRENT_LIST_DIR}/..")
option(Q4T_ENABLE_LEGACY_SERVICE
  "Build the pinned Python dispatcher for recovery packages through v28" OFF)
include(${CMAKE_CURRENT_LIST_DIR}/GuardianProcess.cmake)
if(Q4T_ENABLE_LEGACY_SERVICE)
  set(Q4T_SERVICE_PYTHON_EXECUTABLE "/usr/bin/python3" CACHE FILEPATH
      "Service interpreter with Linux memfd and pidfd support (Python >= 3.11)")
  set(q4t_service_builder "${q4t_service_root}/tools/serve_recovery/build_tools.py")
  execute_process(COMMAND "${Q4T_SERVICE_PYTHON_EXECUTABLE}" -I -B
    "${q4t_service_builder}" --check-runtime COMMAND_ERROR_IS_FATAL ANY)
  execute_process(COMMAND "${Q4T_SERVICE_PYTHON_EXECUTABLE}" -I -B "${q4t_service_builder}" --list
    OUTPUT_VARIABLE q4t_service_sources OUTPUT_STRIP_TRAILING_WHITESPACE
    COMMAND_ERROR_IS_FATAL ANY)
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${q4t_service_root}/tools/serve_recovery/bundle.py"
    "${q4t_service_root}/tools/serve_service/package.py")
  file(GLOB_RECURSE q4t_service_notices CONFIGURE_DEPENDS
    "${q4t_service_root}/third_party/licenses/*")
  add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/service-tools/snapshot.done"
    COMMAND "${Q4T_SERVICE_PYTHON_EXECUTABLE}" -I -B "${q4t_service_builder}"
      --output "${CMAKE_CURRENT_BINARY_DIR}/service-tools"
    DEPENDS "${q4t_service_builder}" ${q4t_service_sources} ${q4t_service_notices}
    VERBATIM)
  add_custom_target(q4t_service_tools
    DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/service-tools/snapshot.done")
  add_library(q4t_service_cli STATIC
    "${q4t_service_root}/src/service/service_cli.cpp")
  add_dependencies(q4t_service_cli q4t_service_tools)
else()
  add_library(q4t_native_state STATIC
    "${q4t_service_root}/src/service/native_gateway_probe.cpp"
    "${q4t_service_root}/src/service/native_generation.cpp"
    "${q4t_service_root}/src/service/native_managed_exec.cpp"
    "${q4t_service_root}/src/service/native_managed_session.cpp"
    "${q4t_service_root}/src/service/native_managed_probe.cpp"
    "${q4t_service_root}/src/service/native_managed_health.cpp"
    "${q4t_service_root}/src/service/native_managed_progress.cpp"
    "${q4t_service_root}/src/service/native_managed_inputs.cpp"
    "${q4t_service_root}/src/service/native_managed_selection.cpp"
    "${q4t_service_root}/src/service/native_managed_preflight.cpp"
    "${q4t_service_root}/src/service/native_managed_guard.cpp"
    "${q4t_service_root}/src/service/native_state.cpp"
    "${q4t_service_root}/src/service/native_assets.cpp"
    "${q4t_service_root}/src/service/native_profiles.cpp"
    "${q4t_service_root}/src/service/native_managed_model.cpp"
    "${q4t_service_root}/src/server/server_options.cpp"
    "${q4t_service_root}/src/server/object_store_options.cpp"
    "${q4t_service_root}/src/service/native_resource.cpp"
    "${q4t_service_root}/src/service/native_resource_observer.cpp"
    # Standalone CLI consumers also need the host reader. Guardian owns
    # its existing object and does not extract this archive member.
    "${q4t_service_root}/src/runtime/system_memory.cpp"
    "${q4t_service_root}/src/service/native_selection.cpp"
    "${q4t_service_root}/src/service/native_selection_store.cpp"
    "${q4t_service_root}/src/service/native_profile_runtime.cpp"
    "${q4t_service_root}/src/service/native_profile_health.cpp"
    "${q4t_service_root}/src/service/native_capacity.cpp"
    "${q4t_service_root}/src/service/native_application.cpp"
    "${q4t_service_root}/src/service/native_models.cpp"
    "${q4t_service_root}/src/service/native_policy.cpp"
    "${q4t_service_root}/src/service/native_ingress.cpp"
    "${q4t_service_root}/src/service/native_access.cpp"
    "${q4t_service_root}/src/service/native_limits.cpp"
    "${q4t_service_root}/src/service/native_policy_reader.cpp"
    "${q4t_service_root}/src/service/ingress_cors.cpp"
    "${q4t_service_root}/src/service/ingress_proxy.cpp"
    "${q4t_service_root}/src/service/native_usage.cpp"
    "${q4t_service_root}/src/service/native_managed_usage.cpp"
    "${q4t_service_root}/src/service/native_managed_access.cpp"
    "${q4t_service_root}/src/service/native_managed_gateway.cpp"
    "${q4t_service_root}/src/service/native_managed_limits.cpp"
    "${q4t_service_root}/src/service/native_managed_admission.cpp"
    "${q4t_service_root}/src/service/native_usage_runtime.cpp"
    "${q4t_service_root}/src/service/native_usage_handoff.cpp"
    "${q4t_service_root}/src/server/client_policy.cpp"
    "${q4t_service_root}/src/server/client_rate_state.cpp"
    "${q4t_service_root}/src/service/native_ledger.cpp"
    "${q4t_service_root}/src/service/native_recovery.cpp"
    "${q4t_service_root}/src/service/native_recovery_store.cpp"
    "${q4t_service_root}/src/service/native_outer.cpp"
    "${q4t_service_root}/src/service/native_custody.cpp"
    "${q4t_service_root}/src/service/native_managed_control.cpp"
    "${q4t_service_root}/src/service/native_deployment.cpp"
    "${q4t_service_root}/src/service/native_registration_files.cpp"
    "${q4t_service_root}/src/service/native_managed_version.cpp"
    "${q4t_service_root}/src/service/native_version_policy.cpp"
    "${q4t_service_root}/src/service/native_version_transfer.cpp"
    "${q4t_service_root}/src/service/native_repair.cpp"
    "${q4t_service_root}/src/service/native_release.cpp"
    "${q4t_service_root}/src/service/native_approval.cpp"
    "${q4t_service_root}/src/service/native_deployment_capacity.cpp"
    "${q4t_service_root}/src/service/native_registration.cpp"
    "${q4t_service_root}/src/service/native_publication.cpp"
    "${q4t_service_root}/src/trace/sha256.cpp")
  # Use the engine's CPU planners for model profiles. Do not link the
  # CUDA model library or load any weights in management processes.
  target_sources(q4t_native_state PRIVATE
    "${q4t_service_root}/src/server/asr_service.cpp"
    "${q4t_service_root}/src/server/aligner_service.cpp"
    "${q4t_service_root}/src/server/speaker_service.cpp"
    "${q4t_service_root}/src/server/separator_service.cpp"
    "${q4t_service_root}/src/server/tts_service.cpp"
    "${q4t_service_root}/src/audio/asr_config.cpp"
    "${q4t_service_root}/src/audio/asr_layout.cpp"
    "${q4t_service_root}/src/audio/aligner_config.cpp"
    "${q4t_service_root}/src/audio/aligner_layout.cpp"
    "${q4t_service_root}/src/audio/speaker_config.cpp"
    "${q4t_service_root}/src/audio/speaker_layout.cpp"
    "${q4t_service_root}/src/audio/separator_config.cpp"
    "${q4t_service_root}/src/audio/separator_layout.cpp"
    "${q4t_service_root}/src/audio/tts_config.cpp"
    "${q4t_service_root}/src/audio/tts_layout.cpp"
    "${q4t_service_root}/src/audio/tts_codec_layout.cpp"
    "${q4t_service_root}/src/audio/tts_encoder_layout.cpp"
    "${q4t_service_root}/src/audio/tts_speaker_layout.cpp"
    "${q4t_service_root}/src/audio/tts_speaker_features.cpp"
    "${q4t_service_root}/src/model/embedding_config.cpp"
    "${q4t_service_root}/src/model/embedding_layout.cpp")
  target_link_libraries(q4t_native_state PUBLIC q4t_guardian_journal)
  target_compile_options(q4t_native_state PRIVATE -Wall -Wextra -Werror)
  if(TARGET q4t_ingress_access)
    target_link_libraries(q4t_native_state PUBLIC q4t_ingress_access)
  else()
    target_sources(q4t_native_state PRIVATE
      "${q4t_service_root}/src/service/ingress_access.cpp")
  endif()
  if(TARGET q4t_ingress)
    add_library(q4t_native_gateway STATIC
      "${q4t_service_root}/src/service/native_access_reader.cpp"
      "${q4t_service_root}/src/service/native_gateway.cpp")
    target_link_libraries(q4t_native_gateway PUBLIC q4t_native_state)
    target_compile_options(q4t_native_gateway PRIVATE -Wall -Wextra -Werror)
    target_compile_definitions(q4t_ingress PRIVATE Q4T_NATIVE_INGRESS=1)
    target_link_libraries(q4t_ingress PRIVATE q4t_native_gateway)
  endif()
  target_sources(q4t_guardian PRIVATE
    "${q4t_service_root}/src/service/native_managed_owner.cpp"
    "${q4t_service_root}/src/service/native_managed_controller.cpp"
    "${q4t_service_root}/src/service/native_observer.cpp"
    "${q4t_service_root}/src/service/native_controller.cpp"
    "${q4t_service_root}/src/service/native_gateway_spec.cpp"
    "${q4t_service_root}/src/service/native_gateway_binding.cpp"
    "${q4t_service_root}/src/service/native_gateway_role.cpp"
    "${q4t_service_root}/src/service/native_journal.cpp"
    "${q4t_service_root}/src/runtime/system_memory.cpp")
  target_link_libraries(q4t_guardian PRIVATE q4t_native_state ${CMAKE_DL_LIBS})
  target_compile_definitions(q4t_guardian PRIVATE Q4T_NATIVE_SERVICE=1)
  target_compile_definitions(q4t_guardian_journal PRIVATE Q4T_NATIVE_SERVICE=1)
  if(CMAKE_CUDA_TOOLKIT_INCLUDE_DIRECTORIES)
    target_include_directories(q4t_guardian SYSTEM PRIVATE
      ${CMAKE_CUDA_TOOLKIT_INCLUDE_DIRECTORIES})
  endif()
  add_library(q4t_service_cli STATIC
    "${q4t_service_root}/src/service/native_cli.cpp")
  # Match q4t_link_structured_output without linking the backend to the CLI.
  if(Q4T_ENABLE_XGRAMMAR)
    target_compile_definitions(q4t_service_cli PRIVATE Q4T_ENABLE_XGRAMMAR=1)
  endif()
  target_link_libraries(q4t_service_cli PUBLIC q4t_native_state)
  function(q4t_check_native_links target profile)
    set(audit "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/NativeLinkAudit.cmake")
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${audit}")
    add_custom_command(TARGET ${target} POST_BUILD
      COMMAND "${CMAKE_COMMAND}" "-DBINARY=$<TARGET_FILE:${target}>"
        "-DREADELF=${CMAKE_READELF}" "-DPROFILE=${profile}" -P "${audit}"
      VERBATIM)
  endfunction()
  q4t_check_native_links(q4t_guardian guardian)
  add_library(q4t_resource_admin OBJECT
    "${q4t_service_root}/src/service/native_resource_admin.cpp"
    "${q4t_service_root}/src/service/native_resource_kernel.cpp"
    "${q4t_service_root}/src/service/native_resource.cpp"
    "${q4t_service_root}/src/service/native_access.cpp"
    "${q4t_service_root}/src/service/native_state.cpp"
    "${q4t_service_root}/src/service/native_profiles.cpp"
    "${q4t_service_root}/src/service/native_managed_model.cpp"
    "${q4t_service_root}/src/server/server_options.cpp"
    "${q4t_service_root}/src/server/object_store_options.cpp"
    "${q4t_service_root}/src/service/native_assets.cpp"
    "${q4t_service_root}/src/service/guardian_process.cpp"
    "${q4t_service_root}/src/service/guardian_wire.cpp"
    "${q4t_service_root}/src/io/json.cpp"
    "${q4t_service_root}/src/trace/sha256.cpp")
  # Keep only the record, descriptor and kernel readers used by this
  # privileged program. Omit model, process-launch and gateway paths.
  target_include_directories(q4t_resource_admin PUBLIC "${q4t_service_root}/include")
  target_compile_features(q4t_resource_admin PUBLIC cxx_std_23)
  target_compile_options(q4t_resource_admin PUBLIC -Wall -Wextra -Werror
    -ffunction-sections -fdata-sections)
  target_link_options(q4t_resource_admin INTERFACE -Wl,--gc-sections)
  add_executable(q4t_resource_control
    "${q4t_service_root}/src/service/native_resource_control.cpp")
  target_link_libraries(q4t_resource_control PRIVATE q4t_resource_admin)
  set_target_properties(q4t_resource_control PROPERTIES OUTPUT_NAME q4t-resource-control)
  q4t_check_native_links(q4t_resource_control resource)
  if(TARGET q4t_ingress)
    q4t_check_native_links(q4t_ingress ingress)
  endif()
  set(pin_script "${CMAKE_CURRENT_LIST_DIR}/NativeGuardianPin.cmake")
  set(pin_dir "${CMAKE_CURRENT_BINARY_DIR}/guardian-pin/$<CONFIG>")
  set(pin_header "${pin_dir}/native_guardian_pin.h")
  set_property(TARGET q4t_guardian APPEND PROPERTY LINK_DEPENDS "${pin_script}")
  add_custom_command(TARGET q4t_guardian POST_BUILD
    BYPRODUCTS "${pin_header}"
    COMMAND "${CMAKE_COMMAND}" "-DGUARDIAN=$<TARGET_FILE:q4t_guardian>"
      "-DOUTPUT=${pin_header}" -P "${pin_script}" VERBATIM)
  target_include_directories(q4t_service_cli PRIVATE "${pin_dir}")

  # Do not make the ingress depend on its own pin. Only the management
  # dispatcher that selects a new release consumes the completed image.
  function(q4t_pin_release_ingress binary dependency tls)
    set(script "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/NativeIngressPin.cmake")
    set(header "${pin_dir}/native_ingress_pin.h")
    add_custom_command(OUTPUT "${header}"
      COMMAND "${CMAKE_COMMAND}" -E make_directory "${pin_dir}"
      COMMAND "${CMAKE_COMMAND}" "-DINGRESS=${binary}" "-DOUTPUT=${header}"
        -P "${script}"
      DEPENDS "${dependency}" "${script}" VERBATIM)
    target_sources(q4t_service_cli PRIVATE "${header}")
    target_compile_definitions(q4t_service_cli PRIVATE
      Q4T_PINNED_INGRESS=1 Q4T_PINNED_INGRESS_TLS=$<BOOL:${tls}>)
  endfunction()
  if(TARGET q4t_ingress)
    q4t_pin_release_ingress("$<TARGET_FILE:q4t_ingress>" q4t_ingress
      "${Q4T_ENABLE_NATIVE_TLS}")
  endif()
endif()
add_dependencies(q4t_service_cli q4t_guardian)
target_include_directories(q4t_service_cli PUBLIC "${q4t_service_root}/include")
target_compile_features(q4t_service_cli PUBLIC cxx_std_23)
target_compile_options(q4t_service_cli PRIVATE -Wall -Wextra -Werror)
if(NOT DEFINED Q4T_BUILD_TESTS OR Q4T_BUILD_TESTS)
  add_executable(q4t_service_cli_fixture
    "${q4t_service_root}/tests/service_cli_fixture.cpp"
    "${q4t_service_root}/src/server/sip_service.cpp"
    "${q4t_service_root}/src/server/mcp_policy.cpp"
    "${q4t_service_root}/src/server/server_options.cpp"
    "${q4t_service_root}/src/server/output_schema.cpp"
    "${q4t_service_root}/src/server/http_response.cpp"
    "${q4t_service_root}/src/server/native_crypto.cpp"
    "${q4t_service_root}/src/service/live_worker_exec.cpp"
    "${q4t_service_root}/src/io/json.cpp"
    "${q4t_service_root}/src/trace/sha256.cpp")
  target_link_libraries(q4t_service_cli_fixture PRIVATE q4t_service_cli)
  # Only the offline validators and pinned worker launcher run in this fixture.
  target_compile_options(q4t_service_cli_fixture PRIVATE
    -ffunction-sections -fdata-sections -Wall -Wextra -Werror)
  target_link_options(q4t_service_cli_fixture PRIVATE -Wl,--gc-sections)
endif()
