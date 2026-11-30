cmake_minimum_required(VERSION 3.18)
project(logique_xag_optimizer LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# The optimizer uses the pinned mockturtle submodule, which is newer than the
# copy bundled with Caterpillar that the synthesis bridge maps with. The two
# tools exchange structural Verilog, so their headers never meet.
get_filename_component(MOCKTURTLE_SOURCE "${CMAKE_CURRENT_SOURCE_DIR}/../../mockturtle" ABSOLUTE)
if(NOT EXISTS "${MOCKTURTLE_SOURCE}/include/mockturtle/mockturtle.hpp")
  message(FATAL_ERROR "Run git submodule update --init external/mockturtle first")
endif()
set(MOCKTURTLE_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(MOCKTURTLE_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(MOCKTURTLE_BUILD_EXPERIMENTS OFF CACHE BOOL "" FORCE)
add_subdirectory(${MOCKTURTLE_SOURCE} mockturtle EXCLUDE_FROM_ALL)
execute_process(COMMAND git -C ${MOCKTURTLE_SOURCE} rev-parse HEAD
  OUTPUT_VARIABLE mockturtle_revision OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/build_provenance.json
  "{\n  \"mockturtle_source\": \"${MOCKTURTLE_SOURCE}\",\n  \"mockturtle_revision\": \"${mockturtle_revision}\",\n  \"compiler\": \"${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}\"\n}\n")
add_executable(xag_optimizer main.cpp)
target_link_libraries(xag_optimizer PRIVATE mockturtle)
if(CMAKE_CXX_COMPILER_ID MATCHES "Clang|GNU")
  target_compile_options(xag_optimizer PRIVATE -Wno-deprecated-declarations -Wno-unused-parameter)
endif()
