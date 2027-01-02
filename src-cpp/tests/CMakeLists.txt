set(AUTO_QB_TEST_FIXTURES "${CMAKE_CURRENT_SOURCE_DIR}/fixtures")

function(auto_qb_add_test name source)
    add_executable(${name} ${source})
    target_include_directories(${name} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
    target_link_libraries(${name} PRIVATE auto_qb_core)
    target_link_libraries(${name} PRIVATE auto_qb_compile_options)
    if(WIN32 AND COMMAND auto_qb_copy_runtime_dlls)
        auto_qb_copy_runtime_dlls(${name})
    endif()
endfunction()

auto_qb_add_test(test_config_validation unit/test_config_validation.cpp)
add_test(NAME config_validation COMMAND test_config_validation "${AUTO_QB_TEST_FIXTURES}/config_validation_cases.json")

auto_qb_add_test(test_config_error_matrix unit/test_config_error_matrix.cpp)
add_test(NAME config_error_matrix COMMAND test_config_error_matrix)

auto_qb_add_test(test_config_persistence unit/test_config_persistence.cpp)
add_test(NAME config_persistence COMMAND test_config_persistence)

auto_qb_add_test(test_config_views unit/test_config_views.cpp)
add_test(NAME config_views COMMAND test_config_views)

auto_qb_add_test(test_platform unit/test_platform.cpp)
add_test(NAME platform COMMAND test_platform)

auto_qb_add_test(test_state_ledger unit/test_state_ledger.cpp)
add_test(NAME state_ledger COMMAND test_state_ledger "${CMAKE_SOURCE_DIR}/tests/golden/state/files/state.json")

auto_qb_add_test(test_contracts_coverage unit/test_contracts_coverage.cpp)
add_test(NAME contracts_coverage COMMAND test_contracts_coverage)

auto_qb_add_test(test_qb_client unit/test_qb_client.cpp)
add_test(NAME qb_client COMMAND test_qb_client)

auto_qb_add_test(test_qb_parse_diff unit/test_qb_parse_diff.cpp)
add_test(NAME qb_parse_diff COMMAND test_qb_parse_diff "${AUTO_QB_TEST_FIXTURES}/qb_parse_diff")

# Determinism gate for the qb_parse_diff corpus and frozen baseline: the
# generator --check mode verifies the committed manifest, every corpus body,
# and the baseline record checksums still match (same pattern as webui_snapshot_fixtures).
add_test(
    NAME qb_parse_diff_fixtures
    COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_SOURCE_DIR}/tools/qb_parse_diff_fixtures.py" --check
)

auto_qb_add_test(test_golden_replay unit/test_golden_replay.cpp)
target_link_libraries(test_golden_replay PRIVATE auto_qb_hr)
add_test(NAME golden_replay COMMAND test_golden_replay "${CMAKE_SOURCE_DIR}/tests/golden")
set_tests_properties(golden_replay PROPERTIES TIMEOUT 30)

auto_qb_add_test(test_pipeline unit/test_pipeline.cpp)
add_test(NAME pipeline COMMAND test_pipeline "${AUTO_QB_TEST_FIXTURES}/minimal.yml")

auto_qb_add_test(test_expr unit/test_expr.cpp)
add_test(NAME expr COMMAND test_expr)

auto_qb_add_test(test_rules unit/test_rules.cpp)
add_test(NAME rules COMMAND test_rules "${AUTO_QB_TEST_FIXTURES}/expr_parity/cases.json")

auto_qb_add_test(test_maintenance unit/test_maintenance.cpp)
add_test(NAME maintenance COMMAND test_maintenance)

auto_qb_add_test(test_ops unit/test_ops.cpp)
add_test(NAME ops COMMAND test_ops)

auto_qb_add_test(test_hr unit/test_hr.cpp)
add_test(NAME hr COMMAND test_hr)

auto_qb_add_test(test_hr_resolve unit/test_hr_resolve.cpp)
target_link_libraries(test_hr_resolve PRIVATE auto_qb_hr)
add_test(NAME hr_resolve COMMAND test_hr_resolve)

auto_qb_add_test(test_hr_runtime unit/test_hr_runtime.cpp)
target_link_libraries(test_hr_runtime PRIVATE auto_qb_hr)
add_test(NAME hr_runtime COMMAND test_hr_runtime)

auto_qb_add_test(test_tracker unit/test_tracker.cpp)
add_test(NAME tracker COMMAND test_tracker)

auto_qb_add_test(test_grouping unit/test_grouping.cpp)
add_test(NAME grouping COMMAND test_grouping)

auto_qb_add_test(test_tvshows unit/test_tvshows.cpp)
add_test(NAME tvshows COMMAND test_tvshows)

auto_qb_add_test(test_relocate unit/test_relocate.cpp)
add_test(NAME relocate COMMAND test_relocate)

auto_qb_add_test(test_traffic_monitor unit/test_traffic_monitor.cpp)
add_test(NAME traffic_monitor COMMAND test_traffic_monitor)

auto_qb_add_test(test_speed_policy unit/test_speed_policy.cpp)
add_test(NAME speed_policy COMMAND test_speed_policy)

auto_qb_add_test(test_fuse unit/test_fuse.cpp)
target_link_libraries(test_fuse PRIVATE auto_qb_app)
add_test(NAME fuse COMMAND test_fuse)

auto_qb_add_test(test_write_actions_decorator unit/test_write_actions_decorator.cpp)
target_link_libraries(test_write_actions_decorator PRIVATE auto_qb_app)
add_test(NAME write_actions_decorator COMMAND test_write_actions_decorator)

auto_qb_add_test(test_qb_ops_port unit/test_qb_ops_port.cpp)
target_link_libraries(test_qb_ops_port PRIVATE auto_qb_app)
add_test(NAME qb_ops_port COMMAND test_qb_ops_port)

auto_qb_add_test(test_transfer unit/test_transfer.cpp)
target_link_libraries(test_transfer PRIVATE auto_qb_app)
add_test(NAME transfer COMMAND test_transfer)

auto_qb_add_test(test_notify unit/test_notify.cpp)
add_test(NAME notify COMMAND test_notify)

auto_qb_add_test(test_tray unit/test_tray.cpp)
add_test(NAME tray COMMAND test_tray)

auto_qb_add_test(test_webui unit/test_webui.cpp)
add_test(NAME webui COMMAND test_webui)

auto_qb_add_test(test_app_web unit/test_app_web.cpp)
target_link_libraries(test_app_web PRIVATE auto_qb_app)
add_test(NAME app_web COMMAND test_app_web)

auto_qb_add_test(test_web_routes_torrent_detail unit/test_web_routes_torrent_detail.cpp)
target_link_libraries(test_web_routes_torrent_detail PRIVATE auto_qb_app)
add_test(NAME web_routes_torrent_detail COMMAND test_web_routes_torrent_detail)

auto_qb_add_test(test_web_routes_torrent_cmds unit/test_web_routes_torrent_cmds.cpp)
target_link_libraries(test_web_routes_torrent_cmds PRIVATE auto_qb_app)
add_test(NAME web_routes_torrent_cmds COMMAND test_web_routes_torrent_cmds)

auto_qb_add_test(test_web_routes_torrent_bulk unit/test_web_routes_torrent_bulk.cpp)
target_link_libraries(test_web_routes_torrent_bulk PRIVATE auto_qb_app)
add_test(NAME web_routes_torrent_bulk COMMAND test_web_routes_torrent_bulk)

auto_qb_add_test(test_web_routes_misc unit/test_web_routes_misc.cpp)
target_link_libraries(test_web_routes_misc PRIVATE auto_qb_app)
add_test(NAME web_routes_misc COMMAND test_web_routes_misc)

auto_qb_add_test(test_web_routes_hr_backup unit/test_web_routes_hr_backup.cpp)
target_link_libraries(test_web_routes_hr_backup PRIVATE auto_qb_app)
add_test(NAME web_routes_hr_backup COMMAND test_web_routes_hr_backup)

auto_qb_add_test(test_web_routes_traffic_monitor unit/test_web_routes_traffic_monitor.cpp)
target_link_libraries(test_web_routes_traffic_monitor PRIVATE auto_qb_app)
add_test(NAME web_routes_traffic_monitor COMMAND test_web_routes_traffic_monitor)

auto_qb_add_test(test_traffic_source_agent unit/test_traffic_source_agent.cpp)
target_link_libraries(test_traffic_source_agent PRIVATE auto_qb_app)
add_test(NAME traffic_source_agent COMMAND test_traffic_source_agent)

auto_qb_add_test(test_traffic_history_curves unit/test_traffic_history_curves.cpp)
target_link_libraries(test_traffic_history_curves PRIVATE auto_qb_app)
add_test(NAME traffic_history_curves COMMAND test_traffic_history_curves)

auto_qb_add_test(test_traffic_source_refresh unit/test_traffic_source_refresh.cpp)
target_link_libraries(test_traffic_source_refresh PRIVATE auto_qb_app)
add_test(NAME traffic_source_refresh COMMAND test_traffic_source_refresh)

auto_qb_add_test(test_traffic_subscription_pump unit/test_traffic_subscription_pump.cpp)
target_link_libraries(test_traffic_subscription_pump PRIVATE auto_qb_app)
add_test(NAME traffic_subscription_pump COMMAND test_traffic_subscription_pump)

auto_qb_add_test(test_traffic_stream_probe unit/test_traffic_stream_probe.cpp)
add_test(NAME traffic_stream_probe COMMAND test_traffic_stream_probe)

auto_qb_add_test(test_web_routes_transfer unit/test_web_routes_transfer.cpp)
target_link_libraries(test_web_routes_transfer PRIVATE auto_qb_app)
add_test(NAME web_routes_transfer COMMAND test_web_routes_transfer)

auto_qb_add_test(test_runtime unit/test_runtime.cpp)
add_test(NAME runtime COMMAND test_runtime)

auto_qb_add_test(test_task_queue unit/test_task_queue.cpp)
add_test(NAME task_queue COMMAND test_task_queue)

auto_qb_add_test(test_invariants unit/test_invariants.cpp)
add_test(NAME invariants COMMAND test_invariants)

auto_qb_add_test(test_assembly unit/test_assembly.cpp)
target_link_libraries(test_assembly PRIVATE auto_qb_app)
add_test(NAME assembly COMMAND test_assembly)

auto_qb_add_test(test_tick_drift unit/test_tick_drift.cpp)
add_test(NAME tick_drift COMMAND test_tick_drift)
set_tests_properties(tick_drift PROPERTIES TIMEOUT 30)

auto_qb_add_test(test_idle_rss unit/test_idle_rss.cpp)
add_test(NAME idle_rss COMMAND test_idle_rss)

# Performance probes (plan cpp-acceptance-perf): timing probes are meaningful
# only in Release builds and would distort coverage numbers, so they are
# registered only for Release presets without coverage instrumentation.
if(CMAKE_BUILD_TYPE STREQUAL "Release" AND NOT AUTO_QB_ENABLE_COVERAGE)
    auto_qb_add_test(test_perf_probes unit/test_perf_probes.cpp)
    foreach(_perf_probe snapshot_publish rule_pump_idle rule_single_task
            record_snapshot_size state_body_serialize state_miss_e2e
            full_sync_parse_extract)
        add_test(NAME perf_${_perf_probe}
                 COMMAND test_perf_probes --probe ${_perf_probe})
        set_tests_properties(perf_${_perf_probe} PROPERTIES TIMEOUT 120)
    endforeach()
endif()

add_executable(test_cli_smoke unit/test_cli_smoke.cpp)
target_include_directories(test_cli_smoke PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(test_cli_smoke PRIVATE auto_qb_app auto_qb_compile_options)
if(WIN32 AND COMMAND auto_qb_copy_runtime_dlls)
    auto_qb_copy_runtime_dlls(test_cli_smoke)
endif()
add_test(NAME cli_smoke COMMAND test_cli_smoke)

add_test(
    NAME coverage_gate_selftest
    COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tools/coverage_gate.py" --self-test
)

# Frozen WebUI snapshot fixtures (plan cpp-acceptance-perf batch 0): the real
# binary against a deterministic fake qB, byte-compared with the frozen bodies
# of /api/state views and the 8 state_snapshot() GET routes.
add_test(
    NAME webui_snapshot_fixtures
    COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_SOURCE_DIR}/tools/webui_snapshot_fixtures.py"
            --mode check --exe "$<TARGET_FILE:auto-qb>"
)
set_tests_properties(webui_snapshot_fixtures PROPERTIES TIMEOUT 180)

# Live Python<->C++ WebUI parity gate (issue 26-12-30-1949): boots both
# backends and runs `--mode parity --strict` against the built binary, so any
# regression of the already-fixed B1/B3/B6/B8/B9/B10/B2 shapes fails CTest.
# The product-side interpreter must be the repo `.venv` (it carries the product
# deps). Resolution order: env `AUTO_QB_PARITY_PYTHON` (set by CI before
# configure) -> repo `.venv` fallback. If neither yields an executable, the test
# is left unregistered (bare checkout without a venv) instead of failing
# configure; enable by providing the venv interpreter or the env override.
if(WIN32)
    set(_PARITY_VENV_PYTHON "${CMAKE_SOURCE_DIR}/../.venv/Scripts/python.exe")
else()
    set(_PARITY_VENV_PYTHON "${CMAKE_SOURCE_DIR}/../.venv/bin/python")
endif()
set(_PARITY_PYTHON "$ENV{AUTO_QB_PARITY_PYTHON}")
if(NOT _PARITY_PYTHON OR NOT EXISTS "${_PARITY_PYTHON}")
    set(_PARITY_PYTHON "${_PARITY_VENV_PYTHON}")
endif()
if(EXISTS "${_PARITY_PYTHON}")
    add_test(
        NAME webui_parity_strict
        COMMAND ${CMAKE_COMMAND} -E env PYTHONUTF8=1 "${_PARITY_PYTHON}"
                "${CMAKE_SOURCE_DIR}/tools/webui_snapshot_fixtures.py"
                --mode parity --strict --exe "$<TARGET_FILE:auto-qb>"
                --python "${_PARITY_PYTHON}"
        WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}/.."
    )
    set_tests_properties(webui_parity_strict PROPERTIES TIMEOUT 300)
endif()

add_custom_target(coverage-gate
    COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tools/coverage_gate.py"
            --build-dir "${CMAKE_BINARY_DIR}"
            --source-root "${CMAKE_SOURCE_DIR}"
            --report-dir "${CMAKE_BINARY_DIR}/coverage"
            --gcov-failure-policy fail
    WORKING_DIRECTORY "${CMAKE_BINARY_DIR}"
    VERBATIM
    COMMENT "Collect gcov data and enforce core/peripheral coverage thresholds"
)