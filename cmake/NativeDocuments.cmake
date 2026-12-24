# Only the isolated document worker dynamically loads these system codecs.
include_guard(GLOBAL)
include(${CMAKE_CURRENT_LIST_DIR}/NativeVideo.cmake)
find_path(Q4T_LIBREOFFICE_INCLUDE_DIR LibreOfficeKit/LibreOfficeKit.h REQUIRED)
# The runtime is optional and is loaded only in the isolated codec child.
# Do not make an absent legacy codec prevent core server configuration/startup.
set(Q4T_SYSTEM_LIBREOFFICE_DIRECTORY "/usr/lib/libreoffice/program" CACHE PATH
    "System LibreOfficeKit installation (legacy document worker only)")
find_path(Q4T_WEBP_INCLUDE_DIR webp/decode.h REQUIRED)
# Runtime absence is a request-local dependency error, not a server startup
# dependency. Fixed system SONAMEs are opened and verified in the child only.
set(Q4T_SYSTEM_WEBP_LIBRARY "/usr/lib/${CMAKE_LIBRARY_ARCHITECTURE}/libwebpdecoder.so.3")
# Both receipt types identify the built-in encoder by the same sources.
get_filename_component(q4t_encoder_root "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(q4t_encoder "${q4t_encoder_root}/src/io/deflate.cpp")
set(q4t_encoder_api "${q4t_encoder_root}/include/q4t/io/deflate.h")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
  "${q4t_encoder}" "${q4t_encoder_api}")
file(SHA256 "${q4t_encoder}" encoder_code)
file(SHA256 "${q4t_encoder_api}" encoder_api)
string(SHA256 encoder_id "${encoder_code}:${encoder_api}")
set_property(SOURCE "${q4t_encoder}" APPEND PROPERTY COMPILE_DEFINITIONS
  Q4T_DEFLATE_SOURCE_SHA256="${encoder_id}")

function(q4t_link_native_documents target)
  target_sources(${target} PRIVATE "${q4t_encoder}")
  q4t_configure_native_video(${target})
  target_include_directories(${target} SYSTEM PRIVATE
    ${Q4T_LIBREOFFICE_INCLUDE_DIR} ${Q4T_WEBP_INCLUDE_DIR})
  target_compile_definitions(${target} PRIVATE
    Q4T_SYSTEM_WEBP_LIBRARY="${Q4T_SYSTEM_WEBP_LIBRARY}"
    Q4T_SYSTEM_LIBREOFFICE_DIRECTORY="${Q4T_SYSTEM_LIBREOFFICE_DIRECTORY}"
    Q4T_SYSTEM_LIBREOFFICE_LIBRARY="${Q4T_SYSTEM_LIBREOFFICE_DIRECTORY}/libmergedlo.so")
  target_link_libraries(${target} PRIVATE ${CMAKE_DL_LIBS})
endfunction()
