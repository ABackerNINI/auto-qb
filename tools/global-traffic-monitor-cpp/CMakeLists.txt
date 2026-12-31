# gtm-cpp: Global Traffic Monitor 的 C++ 重写(骨架)。
# 约束: Windows x64 + MSVC; 静态 CRT(/MT); 依赖只用 vendor/ 里入库的源码, 不联网、不用 vcpkg。
# 入口是 scripts/build.py(VS 发现 + vcvars64 + 本文件), 不要手工拼 cmake 命令。
cmake_minimum_required(VERSION 3.27)

# 版本号只定义在 version.txt(与 GTM 的 pyproject.toml 同为单一来源)。
file(READ "${CMAKE_CURRENT_SOURCE_DIR}/version.txt" _gtm_version_text)
string(STRIP "${_gtm_version_text}" _gtm_version)
if(NOT _gtm_version MATCHES "^[0-9]+\\.[0-9]+\\.[0-9]+$")
  message(FATAL_ERROR "version.txt 不合法: ${_gtm_version_text}")
endif()

project(global_traffic_monitor_cpp VERSION ${_gtm_version} LANGUAGES CXX)

if(NOT WIN32 OR NOT MSVC)
  message(FATAL_ERROR "gtm-cpp 只支持 Windows + MSVC(依赖 ETW 与 krabsetw)。")
endif()
if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
  message(FATAL_ERROR "gtm-cpp 只支持 x64(用 vcvars64 初始化环境)。")
endif()
if(NOT CMAKE_GENERATOR STREQUAL "Ninja")
  message(WARNING "gtm-cpp 按 Ninja 生成器设计; 其它生成器没有验证过。")
endif()

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
# 静态 CRT: /MT(Release) / /MTd(Debug), exe 不依赖 VC 运行库 DLL。
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/lib")

# ---------------------------------------------------------------------------
# 源码指纹 -> generated/gtm/build_info_generated.hpp(构建时生成, 不入库)
# 输入集合只定义在 scripts/build_info.py; 这里调它取清单做 DEPENDS。
# ---------------------------------------------------------------------------
find_package(Python3 REQUIRED COMPONENTS Interpreter)

set(GTM_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
set(GTM_GENERATED_HEADER "${CMAKE_BINARY_DIR}/generated/gtm/build_info_generated.hpp")

execute_process(
  COMMAND "${Python3_EXECUTABLE}" "${GTM_SOURCE_DIR}/scripts/build_info.py" list
          --source-root "${GTM_SOURCE_DIR}"
  RESULT_VARIABLE _gtm_fp_rc
  OUTPUT_VARIABLE _gtm_fp_list
  ERROR_VARIABLE _gtm_fp_err
  OUTPUT_STRIP_TRAILING_WHITESPACE
  ENCODING UTF-8)
if(NOT _gtm_fp_rc EQUAL 0 OR _gtm_fp_list STREQUAL "")
  message(FATAL_ERROR "取指纹输入清单失败: ${_gtm_fp_err}")
endif()
string(REPLACE "\n" ";" _gtm_fp_inputs "${_gtm_fp_list}")
list(TRANSFORM _gtm_fp_inputs PREPEND "${GTM_SOURCE_DIR}/")

# 文件有增减时要重新配置(上面的清单才会更新): 对可能新增的位置整树盯梢。结果不进 DEPENDS --
# 盯梢清单是指纹集合的超集, 挂上去会让 tests/ 之类的改动触发无谓重链接。
file(GLOB_RECURSE _gtm_fp_watch CONFIGURE_DEPENDS
  "${GTM_SOURCE_DIR}/src/*"
  "${GTM_SOURCE_DIR}/vendor/*"
  "${GTM_SOURCE_DIR}/cmake/*")

add_custom_command(
  OUTPUT "${GTM_GENERATED_HEADER}"
  COMMAND "${Python3_EXECUTABLE}" "${GTM_SOURCE_DIR}/scripts/build_info.py" header
          --source-root "${GTM_SOURCE_DIR}" --output "${GTM_GENERATED_HEADER}"
  DEPENDS ${_gtm_fp_inputs}
  COMMENT "gtm-cpp: computing source fingerprint"
  VERBATIM)

# ---------------------------------------------------------------------------
# 公共编译口径
# ---------------------------------------------------------------------------
add_library(gtm_compile_options INTERFACE)
target_compile_options(gtm_compile_options INTERFACE /W4 /permissive- /utf-8 /EHsc)
target_compile_definitions(gtm_compile_options INTERFACE UNICODE _UNICODE NOMINMAX)

# 第三方库: vendor/ 下的目录按外部头处理(/external:I + /external:W0), 包含写法见 vendor/README.md。
add_library(gtm_vendor INTERFACE)
target_include_directories(gtm_vendor SYSTEM INTERFACE
  "${GTM_SOURCE_DIR}/vendor/krabsetw"
  "${GTM_SOURCE_DIR}/vendor/cpp-httplib"
  "${GTM_SOURCE_DIR}/vendor/nlohmann-json/single_include"
  "${GTM_SOURCE_DIR}/vendor/doctest")
target_compile_options(gtm_vendor INTERFACE /external:W0)

# ---------------------------------------------------------------------------
# 目标
# ---------------------------------------------------------------------------
# 公共静态库: 构建信息 + 命令行骨架 + 2a 纯逻辑 + 3a 纯逻辑(配置/日序列/状态/采样窗口/导入/通知)。
add_library(gtm_common STATIC
  "${GTM_GENERATED_HEADER}"
  src/common/build_info.cpp
  src/common/cli.cpp
  src/common/ip_address.cpp
  src/common/lan_table.cpp
  src/common/events.cpp
  src/common/pipe_protocol.cpp
  src/common/units.cpp
  src/common/config.cpp
  src/common/file_io.cpp
  src/common/day_series.cpp
  src/common/state.cpp
  src/common/sampler.cpp
  src/common/import_merge.cpp
  src/common/notify_event.cpp)
target_include_directories(gtm_common
  PUBLIC "${GTM_SOURCE_DIR}/src/common"
  PRIVATE "${CMAKE_BINARY_DIR}/generated")
target_link_libraries(gtm_common PUBLIC gtm_compile_options gtm_vendor)
# 同一份源码、同一套工具链构建出字节相同的 exe: 重复打包不改 exe / manifest, 提交里没有二进制噪音。
target_link_options(gtm_common INTERFACE /Brepro)

# 平台适配层(ETW / 命名管道 / 网卡直连前缀 / 服务管理器): 全部依赖经接口注入,
# 归属 src/collector/, 不进 src/common 的覆盖率分母。
add_library(gtm_collector_core STATIC
  src/collector/adapter_prefixes.cpp
  src/collector/collector_cli.cpp
  src/collector/collector_service.cpp
  src/collector/etw_session.cpp
  src/collector/pipe_auth.cpp
  src/collector/pipe_server.cpp
  src/collector/service_manager.cpp)
target_include_directories(gtm_collector_core PUBLIC "${GTM_SOURCE_DIR}/src/collector")
target_link_libraries(gtm_collector_core PUBLIC gtm_common gtm_vendor)
target_link_libraries(gtm_collector_core PRIVATE
  advapi32 bcrypt ole32 iphlpapi ws2_32
  $<$<CONFIG:Debug>:comsuppwd> $<$<NOT:$<CONFIG:Debug>>:comsuppw>)

add_executable(global-traffic-monitor-cpp-collector src/collector/main.cpp)
target_link_libraries(global-traffic-monitor-cpp-collector PRIVATE gtm_collector_core)

# 提权前哈希核对的固定期望值: 从本轮构建出的 collector.exe 生成, 编译进 orchestrator。
# 与同批 package.py 写入 manifest.json 的 sha256 一致; 源码/产物变化后自动重生成。
set(GTM_EXPECTED_HEADER "${CMAKE_BINARY_DIR}/generated/gtm/expected_binaries_generated.hpp")
add_custom_command(
  OUTPUT "${GTM_EXPECTED_HEADER}"
  COMMAND "${Python3_EXECUTABLE}" "${GTM_SOURCE_DIR}/scripts/expected_binaries.py"
          --exe "$<TARGET_FILE:global-traffic-monitor-cpp-collector>"
          --output "${GTM_EXPECTED_HEADER}"
  DEPENDS "$<TARGET_FILE:global-traffic-monitor-cpp-collector>"
          "${GTM_SOURCE_DIR}/scripts/expected_binaries.py"
  COMMENT "gtm-cpp: computing expected collector SHA-256"
  VERBATIM)
add_custom_target(gtm_expected_binaries DEPENDS "${GTM_EXPECTED_HEADER}")

# 编排层平台适配(3b): 网卡读数、管道客户端、HTTP 控制面、自启、锁、采集服务动作、推送、日志。
# 依赖全经 src/orchestrator/gtm/orch_platform.hpp 注入, 归属 src/orchestrator/, 不进 src/common 覆盖率分母。
add_library(gtm_orchestrator_core STATIC
  "${GTM_EXPECTED_HEADER}"
  src/orchestrator/autostart.cpp
  src/orchestrator/collector_actions.cpp
  src/orchestrator/http_server.cpp
  src/orchestrator/instance_lock.cpp
  src/orchestrator/nic_counters.cpp
  src/orchestrator/orchestrator.cpp
  src/orchestrator/orchestrator_cli.cpp
  src/orchestrator/paths.cpp
  src/orchestrator/pusher.cpp
  src/orchestrator/token.cpp)
target_include_directories(gtm_orchestrator_core PUBLIC "${GTM_SOURCE_DIR}/src/orchestrator")
target_include_directories(gtm_orchestrator_core PRIVATE "${CMAKE_BINARY_DIR}/generated")
target_link_libraries(gtm_orchestrator_core PUBLIC gtm_common gtm_collector_core gtm_vendor)
target_link_libraries(gtm_orchestrator_core PRIVATE
  advapi32 bcrypt iphlpapi ws2_32 shell32 ole32)
add_dependencies(gtm_orchestrator_core gtm_expected_binaries)
set_source_files_properties(src/orchestrator/collector_actions.cpp PROPERTIES
  OBJECT_DEPENDS "${GTM_EXPECTED_HEADER}")

add_executable(global-traffic-monitor-cpp src/orchestrator/main.cpp)
target_link_libraries(global-traffic-monitor-cpp PRIVATE gtm_orchestrator_core)

include(CTest)
if(BUILD_TESTING)
  add_executable(gtm_cpp_tests
    tests/test_main.cpp
    tests/test_build_info.cpp
    tests/test_cli.cpp
    tests/test_ip_address.cpp
    tests/test_lan_table.cpp
    tests/test_events.cpp
    tests/test_pipe_protocol.cpp
    tests/test_pipe_auth.cpp
    tests/test_adapter_prefixes.cpp
    tests/test_collector.cpp
    tests/test_3a_config.cpp
    tests/test_3a_storage.cpp
    tests/test_3a_sampler.cpp
    tests/test_3a_import_notify.cpp
    tests/test_3b_nic_counters.cpp
    tests/test_3b_orchestrator.cpp
    tests/test_3b_pusher.cpp
    tests/test_3b_win32_hardening.cpp
    tests/test_token.cpp
    tests/test_orchestrator_cli.cpp)
  target_include_directories(gtm_cpp_tests PRIVATE "${CMAKE_BINARY_DIR}/generated")
  add_dependencies(gtm_cpp_tests gtm_expected_binaries)
  set_source_files_properties(tests/test_3b_win32_hardening.cpp PROPERTIES
    OBJECT_DEPENDS "${GTM_EXPECTED_HEADER}")
  target_link_libraries(gtm_cpp_tests PRIVATE gtm_orchestrator_core gtm_collector_core gtm_common gtm_vendor)
  add_test(NAME gtm_cpp_tests COMMAND gtm_cpp_tests)
endif()
