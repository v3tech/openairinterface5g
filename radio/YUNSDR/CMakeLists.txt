# SPDX-License-Identifier: LicenseRef-CSSL-1.0

add_compile_options(-Wunused-parameter)
find_library(yunsdr_ss NAMES yunsdr_ss)

add_library(oai_yunsdrdevif MODULE yunsdr_lib.c isac_split.c)
target_link_libraries(oai_yunsdrdevif PRIVATE "${yunsdr_ss}")
target_link_libraries(oai_yunsdrdevif PRIVATE UTIL)
set_target_properties(oai_yunsdrdevif PROPERTIES LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
add_custom_command(TARGET oai_yunsdrdevif POST_BUILD
                   COMMAND ${CMAKE_COMMAND} -E create_symlink liboai_yunsdrdevif.so liboai_device.so
                   WORKING_DIRECTORY ${CMAKE_BINARY_DIR})

add_executable(isac-rxcheck EXCLUDE_FROM_ALL ../../tools/isac/rxcheck.c isac_split.c)
target_include_directories(isac-rxcheck PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(isac-rxcheck PRIVATE "${yunsdr_ss}" pthread)
set_target_properties(isac-rxcheck PROPERTIES RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
