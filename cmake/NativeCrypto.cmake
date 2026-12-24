# Only the HTTPS fetch child needs this transport. The application data
# primitives and plaintext ingress build with platform headers alone.
include_guard(GLOBAL)
function(q4t_link_fetch_tls target)
  find_path(Q4T_OPENSSL_INCLUDE_DIR openssl/ssl.h REQUIRED)
  find_path(Q4T_OPENSSL_ARCH_INCLUDE_DIR openssl/opensslconf.h
    HINTS ${Q4T_OPENSSL_INCLUDE_DIR}/${CMAKE_LIBRARY_ARCHITECTURE}
    PATH_SUFFIXES ${CMAKE_LIBRARY_ARCHITECTURE} REQUIRED)
  find_file(Q4T_SYSTEM_FETCH_SSL_LIBRARY libssl.so.3
    PATHS /usr/lib/${CMAKE_LIBRARY_ARCHITECTURE}
          /lib/${CMAKE_LIBRARY_ARCHITECTURE} /usr/lib64 /usr/lib /lib64 /lib
    NO_DEFAULT_PATH REQUIRED)
  target_include_directories(${target} SYSTEM PRIVATE
    ${Q4T_OPENSSL_INCLUDE_DIR} ${Q4T_OPENSSL_ARCH_INCLUDE_DIR})
  target_compile_definitions(${target} PRIVATE
    Q4T_SYSTEM_FETCH_SSL_LIBRARY="${Q4T_SYSTEM_FETCH_SSL_LIBRARY}")
  target_link_libraries(${target} PRIVATE ${CMAKE_DL_LIBS})
endfunction()
