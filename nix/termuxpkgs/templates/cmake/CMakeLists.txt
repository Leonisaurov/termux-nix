cmake_minimum_required(VERSION 3.16)
project(termuxpkgs_cmake C)
add_executable(tp-cmake hello.c)
install(TARGETS tp-cmake RUNTIME DESTINATION bin)
