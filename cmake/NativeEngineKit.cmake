# A candidate must contain all three actors from the same build as the engine.
# Keep direct inference builds available when media headers are absent.
include_guard(GLOBAL)
function(q4t_engine_kit)
  set(actors q4t_live_sip q4t_sip_media q4t_live_webrtc)
  set(missing "")
  foreach(target IN LISTS actors)
    if(NOT TARGET ${target})
      list(APPEND missing ${target})
    endif()
  endforeach()
  foreach(flag IN ITEMS Q4T_ENABLE_NATIVE_TLS Q4T_ENABLE_XGRAMMAR)
    if(NOT ${flag})
      list(APPEND missing ${flag})
    endif()
  endforeach()
  if(missing)
    list(JOIN missing ", " reason)
    foreach(goal IN ITEMS q4t_engine_pack q4t_strict_engine_links)
      add_custom_target(${goal}
        COMMAND "${CMAKE_COMMAND}" -E echo
          "Missing ${reason}. Cannot assemble or check the full engine."
        COMMAND "${CMAKE_COMMAND}" -E false VERBATIM)
    endforeach()
    install(CODE "message(FATAL_ERROR \"Incomplete engine inputs. Missing ${reason}.\")"
      COMPONENT q4t-engine-inputs EXCLUDE_FROM_ALL)
    return()
  endif()

  # The component is only a private scratch input to the packager. Reject
  # stale files and protected parents before CMake copies any executable.
  install(CODE [[
    set(dest "$ENV{DESTDIR}${CMAKE_INSTALL_PREFIX}")
    if(NOT IS_ABSOLUTE "${dest}" OR EXISTS "${dest}" OR IS_SYMLINK "${dest}")
      message(FATAL_ERROR "Use a new absolute engine input directory")
    endif()
    cmake_path(GET dest PARENT_PATH parent)
    if(NOT IS_DIRECTORY "${parent}")
      message(FATAL_ERROR "Missing engine input parent")
    endif()
    file(REAL_PATH "${parent}" here)
    while(TRUE)
      foreach(marker IN ITEMS manifest.json images.json .q4t-publication service-deployment.json)
        if(EXISTS "${here}/${marker}" OR IS_SYMLINK "${here}/${marker}")
          message(FATAL_ERROR "Cannot export inputs inside a publication")
        endif()
      endforeach()
      cmake_path(GET here PARENT_PATH up)
      if(here STREQUAL up)
        break()
      endif()
      set(here "${up}")
    endwhile()
    file(MAKE_DIRECTORY "${dest}")
    file(CHMOD "${dest}" PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE)
  ]] COMPONENT q4t-engine-inputs EXCLUDE_FROM_ALL)
  set(pins "${CMAKE_CURRENT_BINARY_DIR}/engine-pins/$<CONFIG>")
  set(script "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/native-control/ImagePin.cmake")
  set(audit "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/NativeLinkAudit.cmake")
  set(headers "")
  set(checks "")
  foreach(target IN ITEMS q4t ${actors})
    set(path "${pins}/${target}.inc")
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${script}")
    add_custom_command(TARGET ${target} POST_BUILD BYPRODUCTS "${path}"
      COMMAND "${CMAKE_COMMAND}" -E make_directory "${pins}"
      COMMAND "${CMAKE_COMMAND}" "-DPROGRAM=$<TARGET_FILE:${target}>"
        "-DOUTPUT=${path}" -P "${script}" VERBATIM)
    list(APPEND headers "${path}")
    # Install exact bytes. Ordinary target installation can rewrite RPATH.
    install(PROGRAMS "$<TARGET_FILE:${target}>" DESTINATION .
      PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE
      COMPONENT q4t-engine-inputs EXCLUDE_FROM_ALL)
    set(profile live)
    if(target STREQUAL "q4t")
      set(profile engine)
    endif()
    list(APPEND checks COMMAND "${CMAKE_COMMAND}"
      "-DBINARY=$<TARGET_FILE:${target}>" "-DREADELF=${CMAKE_READELF}"
      "-DPROFILE=${profile}" -P "${audit}")
  endforeach()
  # The staged installation is for qualification. The stronger link test
  # intentionally fails while any of the workers has third-party imports.
  add_custom_target(q4t_strict_engine_links ${checks} DEPENDS q4t ${actors}
    VERBATIM)
  add_executable(q4t_engine_pack EXCLUDE_FROM_ALL
    src/service/native_engine_pack.cpp src/service/native_image_pack.cpp
    ${headers})
  set_target_properties(q4t_engine_pack PROPERTIES OUTPUT_NAME q4t-engine-pack
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tools")
  add_dependencies(q4t_engine_pack q4t ${actors})
  target_link_libraries(q4t_engine_pack PRIVATE q4t_native_state)
  target_include_directories(q4t_engine_pack PRIVATE "${pins}")
  target_compile_options(q4t_engine_pack PRIVATE -Wall -Wextra -Werror)
  q4t_check_native_links(q4t_engine_pack control)
endfunction()
q4t_engine_kit()
