include_guard(GLOBAL)
# Retain the existing cache key for build scripts and registered profiles.
option(Q4T_ENABLE_XGRAMMAR "Build native constrained text decoding" OFF)

if(Q4T_ENABLE_XGRAMMAR)
  add_library(q4t_regex STATIC
    "${CMAKE_CURRENT_LIST_DIR}/../src/server/regex_syntax/decimal.cpp"
    "${CMAKE_CURRENT_LIST_DIR}/../src/server/regex_syntax/grammar.cpp"
    "${CMAKE_CURRENT_LIST_DIR}/../src/server/regex_syntax/graph.cpp"
    "${CMAKE_CURRENT_LIST_DIR}/../src/server/regex_syntax/parser.cpp"
    "${CMAKE_CURRENT_LIST_DIR}/../src/server/regex_syntax/unicode.cpp")
  target_compile_features(q4t_regex PRIVATE cxx_std_23)
  target_compile_options(q4t_regex PRIVATE -Wall -Wextra)
  set_target_properties(q4t_regex PROPERTIES POSITION_INDEPENDENT_CODE ON)
endif()

function(q4t_link_structured_output target)
  if(Q4T_ENABLE_XGRAMMAR)
    if(target STREQUAL "q4t_server" OR target STREQUAL "q4t_tests"
        OR target STREQUAL "q4t_host_tests")
      target_sources(${target} PRIVATE
        "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/server/grammar/syntax.cpp"
        "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/server/grammar/compiler.cpp"
        "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/server/grammar/format.cpp"
        "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/server/grammar/matcher.cpp")
    endif()
    target_compile_definitions(${target} PRIVATE Q4T_ENABLE_XGRAMMAR=1)
    target_link_libraries(${target} PRIVATE q4t_regex ${CMAKE_DL_LIBS})
  endif()
endfunction()
