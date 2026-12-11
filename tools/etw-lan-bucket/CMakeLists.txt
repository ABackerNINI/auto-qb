cmake_minimum_required(VERSION 3.20)

project(etw_lan_bucket LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_executable(etw-lan-bucket src/main.cpp)

target_include_directories(etw-lan-bucket PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/vendor"
)

enable_testing()
add_test(NAME etw_lan_bucket_self_test COMMAND etw-lan-bucket --self-test)

target_compile_definitions(etw-lan-bucket PRIVATE
    UNICODE
    _UNICODE
    NOMINMAX
    WIN32_LEAN_AND_MEAN
)

if(MSVC)
    target_compile_options(etw-lan-bucket PRIVATE /W4 /permissive- /EHsc)
else()
    message(WARNING "This tool is Windows + MSVC oriented; other toolchains are not validated.")
endif()

target_link_libraries(etw-lan-bucket PRIVATE
    advapi32
    ole32
    iphlpapi
    ws2_32
    debug comsuppwd
    optimized comsuppw
)
