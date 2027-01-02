cmake_minimum_required(VERSION 3.25)
project(auto_qb_cpp VERSION 0.2.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

get_filename_component(AUTO_QB_REPO_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/.." ABSOLUTE)

# Single source of truth for the CLI version: Python __version__.
file(READ "${AUTO_QB_REPO_ROOT}/src/auto_qb/__init__.py" AUTO_QB_PY_INIT)
string(REGEX MATCH "__version__[ \t]*=[ \t]*\"([^\"]+)\"" AUTO_QB_VERSION_MATCH "${AUTO_QB_PY_INIT}")
if(NOT CMAKE_MATCH_1)
    message(FATAL_ERROR "cannot find __version__ in src/auto_qb/__init__.py")
endif()
set(AUTO_QB_VERSION "${CMAKE_MATCH_1}")
configure_file("${CMAKE_CURRENT_SOURCE_DIR}/cmake/version.hpp.in"
               "${CMAKE_CURRENT_BINARY_DIR}/generated/auto_qb/version.hpp" @ONLY)

find_package(spdlog CONFIG REQUIRED)
find_package(CLI11 CONFIG REQUIRED)
find_package(ryml CONFIG REQUIRED)
find_package(httplib CONFIG REQUIRED)
find_package(nlohmann_json CONFIG REQUIRED)
find_package(simdjson CONFIG REQUIRED)
find_package(Python3 COMPONENTS Interpreter REQUIRED)

add_library(auto_qb_compile_options INTERFACE)
if(MSVC)
    target_compile_definitions(auto_qb_compile_options INTERFACE NOMINMAX)
endif()
target_compile_options(auto_qb_compile_options INTERFACE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive- /utf-8>
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>)
target_include_directories(auto_qb_compile_options INTERFACE
    "${CMAKE_CURRENT_BINARY_DIR}/generated")

option(AUTO_QB_ENABLE_COVERAGE "Build with GCC/Clang gcov instrumentation for the W4 coverage gate" OFF)
if(AUTO_QB_ENABLE_COVERAGE AND NOT MSVC)
    target_compile_options(auto_qb_compile_options INTERFACE
        -O0 -g --coverage -fprofile-arcs -ftest-coverage)
    target_link_options(auto_qb_compile_options INTERFACE --coverage)
endif()

function(auto_qb_module name)
    add_library(auto_qb_${name} STATIC ${ARGN})
    add_library(auto_qb::${name} ALIAS auto_qb_${name})
    target_include_directories(auto_qb_${name} PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/modules/${name}/include")
    target_link_libraries(auto_qb_${name} PRIVATE auto_qb_compile_options)
endfunction()

auto_qb_module(contracts modules/contracts/src/contracts.cpp modules/contracts/src/expr.cpp)
target_link_libraries(auto_qb_contracts PUBLIC nlohmann_json::nlohmann_json)

auto_qb_module(platform
    modules/platform/src/event_loop.cpp
    modules/platform/src/io_pool.cpp
    modules/platform/src/http_client.cpp
    modules/platform/src/http_server.cpp
    modules/platform/src/yaml.cpp
    modules/platform/src/fs.cpp
    modules/platform/src/logging.cpp
    modules/platform/src/tray.cpp)
target_link_libraries(auto_qb_platform PUBLIC auto_qb_contracts spdlog::spdlog httplib::httplib ryml::ryml)
find_package(OpenSSL QUIET)
if(OpenSSL_FOUND)
    set(AUTO_QB_HTTPS_ENABLED ON CACHE INTERNAL "HTTPS support compiled into auto_qb_platform")
    # HTTPS support for cpp-httplib (certificate + hostname verification enabled in http_client.cpp).
    target_compile_definitions(auto_qb_platform PUBLIC CPPHTTPLIB_OPENSSL_SUPPORT)
    target_link_libraries(auto_qb_platform PUBLIC OpenSSL::SSL OpenSSL::Crypto)
else()
    set(AUTO_QB_HTTPS_ENABLED OFF CACHE INTERNAL "HTTPS support compiled into auto_qb_platform")
    message(STATUS "OpenSSL not found: HTTPS support is OFF (HTTP-only build). "
                   "To enable HTTPS, install OpenSSL and configure with "
                   "-DVCPKG_MANIFEST_FEATURES=https (online OpenSSL port required); "
                   "packaging an HTTP-only online build requires --allow-insecure-http.")
endif()
if(WIN32)
    target_sources(auto_qb_platform PRIVATE
        modules/platform/src/tray_win32.cpp)
    target_link_libraries(auto_qb_platform PRIVATE
        advapi32 shell32 user32 gdi32)
endif()

if(EXISTS "${CMAKE_SOURCE_DIR}/../src/auto_qb/assets/icon.ico")
    target_compile_definitions(
        auto_qb_platform PUBLIC
        AQB_TRAY_ICON="${CMAKE_SOURCE_DIR}/../src/auto_qb/assets/icon.ico")
endif()

auto_qb_module(config_runtime
    modules/config_runtime/src/config.cpp
    modules/config_runtime/src/config_persistence.cpp)
target_link_libraries(auto_qb_config_runtime PUBLIC auto_qb_contracts auto_qb_platform)

auto_qb_module(state_ledger modules/state_ledger/src/state.cpp)
target_link_libraries(auto_qb_state_ledger PUBLIC auto_qb_contracts auto_qb_platform)

auto_qb_module(task_scheduler modules/task_scheduler/src/task_queue.cpp)
target_link_libraries(auto_qb_task_scheduler PUBLIC auto_qb_contracts)

auto_qb_module(qb_client modules/qb_client/src/qb_client.cpp)
target_link_libraries(auto_qb_qb_client PUBLIC auto_qb_contracts auto_qb_platform simdjson::simdjson)

auto_qb_module(write_actions modules/write_actions/src/write_actions.cpp)
target_link_libraries(auto_qb_write_actions PUBLIC auto_qb_contracts auto_qb_qb_client)

auto_qb_module(torrent_store modules/torrent_store/src/torrent_store.cpp)
target_link_libraries(auto_qb_torrent_store PUBLIC auto_qb_contracts)

auto_qb_module(sync_pipeline modules/sync_pipeline/src/sync_pipeline.cpp)
target_link_libraries(auto_qb_sync_pipeline PUBLIC auto_qb_contracts auto_qb_qb_client auto_qb_torrent_store auto_qb_task_scheduler)

auto_qb_module(rules modules/rules/src/rule_engine.cpp)
target_link_libraries(auto_qb_rules PUBLIC auto_qb_contracts auto_qb_task_scheduler)

auto_qb_module(tvshows modules/tvshows/src/parser.cpp modules/tvshows/src/nfkc.cpp)
target_link_libraries(auto_qb_tvshows PUBLIC auto_qb_contracts)

foreach(mod IN ITEMS tracker maintenance ops grouping relocate traffic_monitor speed_policy fuse transfer webui notify)
    auto_qb_module(${mod} modules/${mod}/src/module.cpp)
    target_link_libraries(auto_qb_${mod} PUBLIC auto_qb_contracts)
endforeach()
target_sources(auto_qb_maintenance PRIVATE modules/maintenance/src/pump.cpp)
target_sources(auto_qb_relocate PRIVATE modules/relocate/src/fastresume.cpp)
target_sources(auto_qb_webui PRIVATE
    modules/webui/src/state_protocol.cpp
    # /api/state direct writer: the only translation unit that includes the
    # amalgamated simdjson header (plan cpp-acceptance-perf, batch 2).
    modules/webui/src/state_body_writer.cpp
    modules/webui/src/traffic_stream_hub.cpp)
# simdjson::simdjson carries the amalgamated header and the Windows dll-import switch;
# runtime DLLs next to the exe come from auto_qb_copy_runtime_dlls below.
target_link_libraries(auto_qb_webui PUBLIC simdjson::simdjson)
if(EXISTS "${CMAKE_SOURCE_DIR}/../src/auto_qb/webui/static")
    target_compile_definitions(
        auto_qb_webui PUBLIC
        AQB_WEB_STATIC_DIR="${CMAKE_SOURCE_DIR}/../src/auto_qb/webui/static")
endif()
auto_qb_module(hr
    modules/hr/src/parse_core.cpp
    modules/hr/src/model.cpp
    modules/hr/src/adapters.cpp
    modules/hr/src/wave.cpp
    modules/hr/src/resolve.cpp
    modules/hr/src/module.cpp
    modules/hr/src/channel.cpp
    modules/hr/src/runtime.cpp)
target_link_libraries(auto_qb_hr PUBLIC auto_qb_contracts auto_qb_platform)
if(WIN32)
    target_link_libraries(auto_qb_hr PRIVATE bcrypt)
endif()
target_link_libraries(auto_qb_relocate PUBLIC auto_qb_platform auto_qb_hr)
target_link_libraries(auto_qb_traffic_monitor PUBLIC auto_qb_platform)
target_sources(auto_qb_traffic_monitor PRIVATE modules/traffic_monitor/src/traffic_core.cpp)
target_link_libraries(auto_qb_transfer PUBLIC auto_qb_platform)
target_link_libraries(auto_qb_notify PUBLIC auto_qb_platform)

add_library(auto_qb_core INTERFACE)
target_link_libraries(auto_qb_core INTERFACE
    auto_qb_contracts auto_qb_platform auto_qb_config_runtime auto_qb_state_ledger
    auto_qb_task_scheduler auto_qb_qb_client auto_qb_write_actions auto_qb_torrent_store
    auto_qb_sync_pipeline auto_qb_rules auto_qb_tracker auto_qb_maintenance auto_qb_ops
    auto_qb_grouping auto_qb_hr auto_qb_relocate auto_qb_traffic_monitor auto_qb_speed_policy
    auto_qb_fuse auto_qb_transfer auto_qb_webui auto_qb_notify auto_qb_tvshows)

add_library(auto_qb_runtime STATIC modules/runtime/src/runtime.cpp)
add_library(auto_qb::runtime ALIAS auto_qb_runtime)
target_include_directories(auto_qb_runtime PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/modules/runtime/include")
target_link_libraries(auto_qb_runtime PUBLIC auto_qb_contracts auto_qb_config_runtime auto_qb_sync_pipeline auto_qb_state_ledger auto_qb_platform)
target_link_libraries(auto_qb_core INTERFACE auto_qb_runtime)

add_library(auto_qb_app STATIC
    apps/auto_qb/app.cpp
    apps/auto_qb/app.hpp
    apps/auto_qb/web_routes.cpp
    apps/auto_qb/web_routes.hpp
    apps/auto_qb/web_routes_torrent_cmds.cpp
    apps/auto_qb/web_routes_torrent_bulk.cpp
    apps/auto_qb/web_routes_misc.cpp
    apps/auto_qb/web_routes_hr_backup.cpp
    apps/auto_qb/web_routes_traffic_monitor.cpp
    apps/auto_qb/web_routes_transfer.cpp
    apps/auto_qb/web_routes_traffic_stream.cpp
    apps/auto_qb/web_tool_bridge.cpp
    apps/auto_qb/open_path_port.cpp
    apps/auto_qb/claim_launcher_port.cpp
    apps/auto_qb/traffic_agent_port.cpp
    apps/auto_qb/rule_ports.hpp
    apps/auto_qb/traffic_agent_runtime.cpp
    apps/auto_qb/traffic_history_curves.cpp
    apps/auto_qb/traffic_source_reader.cpp
    apps/auto_qb/traffic_source_refresh.cpp
    apps/auto_qb/traffic_subscription_pump.cpp)
target_include_directories(auto_qb_app PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/apps/auto_qb" "${CMAKE_CURRENT_BINARY_DIR}/generated")
target_link_libraries(auto_qb_app PUBLIC auto_qb_core CLI11::CLI11)
if(WIN32)
    # CoInitializeEx/CoUninitialize(open_path_port.cpp PIDL 路线)在 ole32。
    target_link_libraries(auto_qb_app PUBLIC ole32)
endif()

# Windows 运行期 DLL 就近拷贝: 主程序与测试可执行文件不依赖手工 PATH 即可启动,
# 消除 "找不到 spdlog.dll / brotlidec.dll" 系统弹窗。DLL 来源由 doctor/configure 注入
# AUTO_QB_RUNTIME_DLL_DIR; 在线 vcpkg 路径回落 VCPKG_INSTALLED_DIR/<triplet>/bin。
if(WIN32)
    if(DEFINED AUTO_QB_RUNTIME_DLL_DIR AND AUTO_QB_RUNTIME_DLL_DIR)
        set(_aqb_dll_dir "${AUTO_QB_RUNTIME_DLL_DIR}")
    elseif(DEFINED VCPKG_INSTALLED_DIR AND DEFINED VCPKG_TARGET_TRIPLET)
        set(_aqb_dll_dir "${VCPKG_INSTALLED_DIR}/${VCPKG_TARGET_TRIPLET}/bin")
    else()
        set(_aqb_dll_dir "")
    endif()
    function(auto_qb_copy_runtime_dlls target)
        if(NOT _aqb_dll_dir)
            return()
        endif()
        file(GLOB _aqb_runtime_dlls "${_aqb_dll_dir}/*.dll")
        if(NOT _aqb_runtime_dlls)
            return()
        endif()
        add_custom_command(TARGET ${target} POST_BUILD
            COMMAND "${CMAKE_COMMAND}" -E copy_if_different
                    ${_aqb_runtime_dlls} $<TARGET_FILE_DIR:${target}>
            COMMENT "Copy runtime DLLs next to ${target}"
            VERBATIM)
    endfunction()
endif()

add_executable(auto-qb apps/auto_qb/main.cpp)
target_link_libraries(auto-qb PRIVATE auto_qb_app)
if(WIN32)
    auto_qb_copy_runtime_dlls(auto-qb)
endif()

enable_testing()
add_subdirectory(tests)

add_test(NAME module_dependency_check
         COMMAND ${CMAKE_COMMAND} -E env PYTHONUTF8=1 "${Python3_EXECUTABLE}"
                 "${CMAKE_CURRENT_SOURCE_DIR}/cmake/check_dependencies.py"
                 --root "${CMAKE_CURRENT_SOURCE_DIR}")