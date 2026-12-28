# Only the isolated document worker dynamically loads these system codecs.
include_guard(GLOBAL)
include(${CMAKE_CURRENT_LIST_DIR}/NativeVideo.cmake)
find_path(Q4T_LIBREOFFICE_INCLUDE_DIR LibreOfficeKit/LibreOfficeKit.h REQUIRED)
# The runtime is optional and is loaded only in the isolated codec child.
# Do not make an absent legacy codec prevent core server configuration/startup.
set(Q4T_SYSTEM_LIBREOFFICE_DIRECTORY "/usr/lib/libreoffice/program" CACHE PATH
    "System LibreOfficeKit installation (legacy document worker only)")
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

# Stable v1 conversion receipts identify the native WebP implementation by
# an ordered digest over its API, tables and the four decoder sources.
set(q4t_webp_files "")
set(q4t_webp_hashes "")
foreach(input IN ITEMS
    include/q4t/vision/webp.h src/vision/webp_internal.h src/vision/webp_tables.h
    src/vision/webp.cpp src/vision/webp_lossless.cpp src/vision/webp_keyframe.cpp
    src/vision/webp_scale.cpp)
  set(source "${q4t_encoder_root}/${input}")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${source}")
  file(SHA256 "${source}" digest)
  list(APPEND q4t_webp_files "${source}")
  list(APPEND q4t_webp_hashes "${digest}")
endforeach()
list(JOIN q4t_webp_hashes ":" q4t_webp_inputs)
string(SHA256 q4t_webp_id "${q4t_webp_inputs}")
set_property(SOURCE "${q4t_encoder_root}/src/vision/webp.cpp"
  APPEND PROPERTY COMPILE_DEFINITIONS Q4T_WEBP_SOURCE_SHA256="${q4t_webp_id}")

function(q4t_link_native_documents target)
  target_sources(${target} PRIVATE "${q4t_encoder}" ${q4t_webp_files})
  q4t_configure_native_video(${target})
  target_include_directories(${target} SYSTEM PRIVATE
    ${Q4T_LIBREOFFICE_INCLUDE_DIR})
  target_compile_definitions(${target} PRIVATE
    Q4T_SYSTEM_LIBREOFFICE_DIRECTORY="${Q4T_SYSTEM_LIBREOFFICE_DIRECTORY}"
    Q4T_SYSTEM_LIBREOFFICE_LIBRARY="${Q4T_SYSTEM_LIBREOFFICE_DIRECTORY}/libmergedlo.so")
  target_link_libraries(${target} PRIVATE ${CMAKE_DL_LIBS})
endfunction()
