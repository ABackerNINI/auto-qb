"""宿主转发 S5 安装与运维单测: host_install(安装/升级/卸载/状态) + host_cli install/uninstall/status。

测试纪律: 全部使用临时目录; schtasks / UAC 提权 / daemon 互斥体探测 / 启动停止 / ACL 加固 均打桩,
绝不实际改动本机计划任务或真实 %LOCALAPPDATA%\\commands-host。提权分支用「假 _run_elevated 把载荷
交回 hi.main 在子进程等价环境里跑一遍」的方式覆盖, 因此 payload 编解码与提权侧 apply 都真实执行。

## 测试计划
- test_default_install_dir_and_effective_data_dir      安装根/数据目录: 环境覆盖与 Windows/POSIX 默认
- test_source_manifest_excludes_tests_and_is_stable    源清单仅收正式 .py(排除 test_*/__pycache__), digest 稳定且随内容变化
- test_task_xml_logon_highest_restart_and_signature    任务 XML: 登录自启/最高权限/崩溃重启/防多实例/隐藏; 签名随参数变化且 XML 转义
- test_interpreter_warning_flags_unstable_paths        .venv/uv/python/uv/cache 易变路径告警; 受保护绝对路径不告警(F3)
- test_interpreter_warning_flags_user_writable         当前用户可写目录下的解释器告警, 与易变路径告警叠加互不吞(F1)
- test_task_python_returns_absolute_path               _task_python 返回 base_prefix 绝对路径(Windows pythonw/python.exe 回退, POSIX base_prefix/bin/python3 含版本化候选)
- test_task_python_posix_prefers_base_prefix_bin        POSIX 优先 base_prefix/bin/python3(含版本化候选), 找不到才回退 sys.executable, 不取 clone venv(F2)
- test_task_definition_command_is_bundled_python        _task_definition command 为 <root>/python/pythonw.exe(自带), 不含 .venv/uv/python, XML <Command> 一致, 启动参数不加 -I(计划 §03 B)
- test_task_definition_bundled_command_both_platforms   两平台 command/XML <Command> 与签名一致(Windows pythonw.exe / POSIX bin/python3), 启动参数不变(计划 §03 B)
- test_posix_install_records_bundled_command_and_skips_task  POSIX 自带解释器写进 marker、task_skipped=True、无提权(计划 §03 B/D6)
- test_interpreter_warning_acl_verified_semantics       acl_verified=True 只跳第二段、易变路径检查照常; 路径在 <root>\\python 但未核验仍告警; POSIX 自带路径不误报(计划 §03 B/§07)
- test_install_and_inspect_acl_verified_wiring          install/inspect 走同一个 _bundled_acl_is_protected, 未核验不免报, POSIX 独立干净安装验证 marker 自带 bin/python3 与恒 False(计划 §03 B/§07)
- test_elevated_bootstrap_python_bundled_and_fallback   elevated_bootstrap_python 自带可复用且 ACL 核验通过才用自带, 否则(含核验抛 OSError)回退 sys.executable 绝对路径(计划 §03 B/F2/F14)
- test_bundled_acl_is_protected_readonly_branches       _bundled_acl_is_protected 目录/解释器文件只读 DACL 判据各分支, INHERITED_ACE=0x10, py_dir 存在但解释器文件缺失早拒, 读回失败不制造假成功(计划 §03 B/§07/F3/F6/F10/F15)
- test_bundled_interpreter_acl_verified_direct          _bundled_interpreter_acl_verified 仅自带路径且 Windows ACL 核验通过才 True, 非自带路径不查 ACL(F11)
- test_win_dacl_readback_winapi_stub                    ctypes.WinDLL 打桩直测 _win_dacl_readback/_current_user_sid_string: 签名/ACE/SID 解析、WinAPI 失败分支与 LocalFree(F5/F7/F8/F9/F16)
- test_run_elevated_apply_windows_bundled_bootstrap     Windows _run_elevated_apply 无 root 走环境变量回退, ACL 核验通过用自带解释器否则回退 sys.executable(F12)
- test_task_python_windows_prefers_pythonw_not_venv_executable  _task_python Windows 取 base_prefix/pythonw.exe(回退 python.exe), 不等于 venv 的 sys.executable
- test_payload_roundtrip_and_rejects_garbage           提权载荷 base64+JSON 往返; 非法/超长/未知 schema/action 全拒(F1/F2)
- test_apply_install_validates_payload_paths           提权侧 apply 校验安装根/暂存目录/文件名, 越界一律 bad_payload
- test_apply_install_rejects_missing_layout           提权侧安装载荷缺少合法 layout(非 adopt/versioned): bad_payload 且不动磁盘
- test_apply_install_hardens_acl_before_register       提权侧顺序: 部署 -> 加固 ACL -> 注册任务; ACL 失败即停手不注册
- test_install_fresh_deploys_via_apply_marker_and_task 首次安装: 运行时落地、写版本标识、注册任务并启动、清理暂存
- test_install_repeat_is_idempotent_no_rewrite_no_uac  重复安装幂等: 不重写版本标识/不重注册/零提权
- test_install_idempotent_starts_stopped_daemon        无变更但 daemon 已停: 仍尝试 schtasks /Run 拉起(F5)
- test_install_upgrade_replaces_runtime_keeps_task     源内容变化升级: 替换运行时、保留 installed_at、任务签名不变不重注册
- test_install_version_upgrade_from_older_marker       已装版本较低: 版本校验后替换运行时并记录 previous_version
- test_install_task_signature_change_reregisters       python/数据目录变化导致任务签名变化: 重注册并更新标记
- test_install_refuses_downgrade_and_force_overrides   降级默认拒绝且不动运行时; --force 允许覆盖
- test_install_corrupt_or_unversioned_runtime_refused  无标记运行时/损坏 JSON/schema 过高都拒绝且保留现有文件
- test_install_daemon_running_guard_stops_or_blocks    旧进程守卫: 有任务时先停止再升级; 停不掉则拒绝且不覆盖运行时
- test_install_blocks_foreign_daemon_without_task      无任务承载的旧进程: 新装直接拒绝且不创建运行时
- test_install_uac_declined_keeps_nothing_for_retry    UAC 取消: 不改动运行时, 重试可继续
- test_install_elevated_uses_bootstrap_python_fallback 首装提权子进程 args[0] 回退 sys.executable 绝对路径, 不猜 base_prefix(计划 §03 B)
- test_install_elevated_timeout_reports_and_not_registered  提权等待超时(124): 明确报错且不写 task_signature(F3)
- test_install_task_query_failure_stops_install        计划任务查询失败: 报 task_query_failed 而不是当未注册(F6)
- test_install_task_absent_after_register_raises       注册后复核仍缺失: 抛 task_register_failed 且标记签名留空(F3)
- test_install_marker_update_accepts_unknown_after_register 注册后任务状态 unknown 仍回写 marker task/task_signature
- test_install_marker_update_failure_rolls_back_and_restarts_old_daemon 注册确认后回写 marker 失败: 回切指针/重启旧 daemon/旧 marker 不变
- test_install_non_windows_skips_task                  非 Windows: 复制运行时+标记, 跳过计划任务/启动并标明
- test_install_lock_timeout_maps_error                 安装文件锁被占用: 映射 lock_timeout 错误
- test_uninstall_removes_task_runtime_preserves_data   卸载: 删任务+运行时+标记, 默认保留数据; 重复卸载幂等
- test_uninstall_keeps_lock_file                       卸载不清除安装锁文件(与 install 对称, F4)
- test_uninstall_purge_data_only_known_subdirs         --purge-data 只删 sessions/jobs/logs, 保留其它文件; 根外无法确认拒绝清理
- test_uninstall_daemon_guard_stops_or_blocks          卸载旧进程守卫: 有任务先停止再删; 停不掉/无任务在跑均拒绝且保留运行时
- test_uninstall_task_query_failure_stops_uninstall    计划任务查询失败: 报错而不是跳过删任务留孤儿(F6)
- test_uninstall_non_windows_skips_task                非 Windows 卸载: 跳过计划任务, 仍移除运行时
- test_inspect_install_states                          inspect: 缺失/当前/过期/损坏/任务 present/unknown 与自带解释器字段(计划 §03 B)
- test_inspect_signature_pinned_to_recorded_task_interpreter  inspect: 签名复核按 marker 记录的安装期解释器口径, 换解释器运行 status 不误报
- test_inspect_signature_still_flags_non_interpreter_drift  inspect: data_dir 等非解释器字段漂移仍判签名不一致
- test_inspect_bare_command_matches_when_task_python_raises  inspect: 旧裸命令名在 _task_python 抛 InstallError 时仍判 matches=True(F4)
- test_write_file_exclusive_refuses_existing_target    独占写: 目标已存在(硬链接占位)直接失败且原内容不变(F15)
- test_write_error_file_never_overwrites               错误文件占位时提权写入不覆盖, 正常路径写 JSON(F15)
- test_install_acl_failure_keeps_old_runtime_and_skips_task   升级加固失败: 旧运行时/标记不变且不注册任务(F16)
- test_update_version_marker_task_missing_marker_raises_corrupt_install 活动版本 marker 缺失: 回写任务信息报 corrupt_install
- test_update_version_marker_task_write_or_acl_failure_raises_marker_write_failed 回写 marker 写盘/ACL 失败统一归一 marker_write_failed
- test_update_version_marker_task_rejects_links_and_guard_failure 回写入口链接/身份守卫: versions/目标目录/marker 链接或固定句柄复核失败报 unsafe_path 且不写 marker
- test_uninstall_without_root_deletes_orphan_task      安装根缺失: 仍删除孤儿计划任务(F18)
- test_uninstall_without_root_marks_unknown_instead_of_absent  安装根缺失+查询失败: 报 unknown 并提示, 不合成 absent(F18)
- test_uninstall_without_root_delete_failure_raises    安装根缺失: 任务删不掉时报 task_delete_failed(F18)
- test_uninstall_without_root_purge_refused_outside_data_dir   安装根缺失: --purge-data 根外数据目录明确拒绝(F18)
- test_uninstall_without_root_non_windows              安装根缺失+非 Windows: 任务面 skipped(F18)
- test_harden_runtime_acl_really_applies_protected_admin_only_acl  真跑 ctypes 加固并读回: owner/保护性 DACL/递归/无 BU 写权限(F23)
- test_harden_runtime_acl_sets_administrators_owner_when_elevated  提权档: 产品 SDDL 下 owner=Administrators(F23, 未提权跳过)
- test_remove_tree_under_rejects_symlink_and_escape    删除守卫: 递归删除拒绝符号链接/越界路径(F12)
- test_register_task_xml_protected_temp_file           注册: XML 落先加固后写入的临时文件并在用后删除(F2)
- test_register_task_xml_error_codes                   注册失败码: UAC 取消/超时/失败分别映射(F3)
- test_wait_child_terminates_on_timeout                提权等待超时: TerminateProcess 并返回 124(F3)
- test_cli_install_uninstall_status_output            CLI install/uninstall/status 输出与失败口径(含离线 pipe=offline)
- test_cli_install_start_failure_warn                  启动失败才报 WARN, 无尝试不谎报(F5/F13)
- test_cli_status_hints_missing_task_interpreter       status: 任务解释器不存在时给重装指引(F8)
- test_cli_parser_install_uninstall_status             CLI 子命令解析 install/uninstall/status 参数
- test_service_status_reports_runtime_version         HostService status 响应带 runtime_version
- test_uninstall_corrupt_runtime_falls_back           根在但 runtime 脚本缺失/损坏时走现有卸载流程, 不静默成功
- test_install_no_scan_and_no_legacy_names            约定定位: 只按 COMMANDS_HOST_INSTALL_DIR/默认根, 不扫描公共目录; 源码零旧名
- test_install_result_carries_backup_residual         残留告警回传: install 结果带 runtime_backup_residual 且 CLI 显示 [WARN]
- test_cli_uninstall_delegated_output_passthrough     CLI 委托路径: 安装目录那份卸载输出原样透传, 不重复本地摘要
- test_cli_uninstall_delegated_empty_output_falls_back  委托输出为空/None: CLI 回落本地摘要, 不打印空原文
- test_install_backup_residual_warns_on_stderr         残留告警: redirect_stderr 捕获 [WARN] 与残留路径
- test_write_warning_file_and_read_warning_file       告警文件: 占位不覆盖, 畸形 JSON/非 list 返回 []
- test_install_task_absent_daemon_self_heals          旧半卸载态自愈: task=absent + daemon 在线仍可定点结束并安装
- test_uninstall_rename_locked_rolls_back_and_restarts_daemon  卸载删运行时遇 WinError 32: 回滚并恢复任务运行态, 不留半卸载态
- test_uninstall_task_delete_failure_rolls_back_runtime_and_marker  删任务失败: 回滚已退役的运行时/版本标识
- test_uninstall_delete_task_still_present_rolls_back  删任务后复核仍 present: 回滚并报 task_delete_failed
- test_uninstall_locked_trash_cleanup_deferred_to_reboot  退役目录清理遇占用: 登记重启删除, 规范路径已清空
- test_uninstall_cleanup_residual_reported_without_half_state  延迟删除不可用: 显式回传残留且不留半卸载态
- test_uninstall_task_absent_daemon_self_heals        旧半卸载态自愈: task=absent + daemon 在线仍可卸载
- test_uninstall_apply_stops_daemon_restarted_during_uac  提权侧改文件前再停一次 daemon(UAC 窗口重启竞态)
- test_uninstall_sweeps_stale_uninstalling_trash      卸载提交后清理上次中断遗留的 uninstalling 退役物
- test_install_parent_prestop_failure_delegates_stop_to_elevated  父进程停不掉 High IL daemon 时由提权侧再停后安装成功
- test_uninstall_parent_prestop_failure_delegates_stop_to_elevated  父进程停不掉 High IL daemon 时由提权侧再停后卸载成功
- test_uninstall_delete_task_error_but_absent_commits  删除任务报错但复核 absent: 按已删提交并告警
- test_uninstall_delete_task_error_unknown_rolls_back  删除任务报错且复核 unknown: 回滚运行时/标识
- test_uninstall_delete_task_unknown_without_error_rolls_back  删除无报错但复核 unknown: 回滚并报 task_query_failed
- test_uninstall_marker_rename_failure_rolls_back_runtime  运行时已退役后标识 rename 失败: 回滚运行时
- test_apply_uninstall_rejects_symlink_before_stopping_daemon  运行时是符号链接/联接: 先拒 unsafe_path 且不停 daemon
- test_apply_uninstall_sweep_runs_before_renames      陈旧退役物清理先于本次 rename, 不重复处理本次退役物
- test_install_payload_stop_daemon_flag_when_daemon_running  升级时 daemon 在线: 载荷 stop_daemon/task_exists 如实传递
- test_rename_with_retry_busy_then_success            占用类 WinError 重试期间再停 daemon 后成功
- test_rename_with_retry_non_busy_error_raises_immediately  非占用类 WinError 不重试直接抛
- test_rename_with_retry_timeout_raises               持续占用到超时后抛 OSError
- test_pipe_pid_and_terminate_guards                  管道 PID 反查/定点结束的平台与空参数守卫
- test_rename_with_retry_swallows_stop_error_and_retries  重试期间再停 daemon 抛错被吞不中断重试
- test_daemon_pipe_pid_image_and_failure_paths        管道反查: 非 python 镜像名拒绝, 各 WinAPI 失败返回 None
- test_terminate_pid_failure_wait_timeout_and_success 定点结束: OpenProcess 失败/Wait 超时/成功与句柄关闭
- test_schedule_delete_on_reboot_branches             MoveFileExW 延迟删除: 平台守卫/入参/返回值/异常映射
- test_uninstall_locked_rejects_symlink_before_stopping_daemon  父进程侧符号链接检查先于停 daemon
- test_apply_uninstall_rollback_restarts_daemon_stopped_by_elevated  回滚恢复提权侧停掉的 daemon(父快照为 False)
- test_uninstall_rollback_failure_warns_and_keeps_original_error  回滚自身失败: 打 WARN 且保留原错误
- test_uninstall_rollback_start_failure_does_not_mask_original_error  回滚里启动任务抛错被吞, 原错正常传播
- test_apply_uninstall_purge_failure_after_commit_annotates  提交后 purge 失败: 原错误码 + 仅数据清理未完成标注
- test_version_dir_name_and_current_pointer_atomic            版本目录名 <ver>-<digest8> 与 current 单行指针原子写/非法输入拒绝(layout-pointer)
- test_resolve_active_version_valid_and_full_branches         resolver 全分支: 正常/缺失/格式非法/目录不存在/符号链接/marker 损坏与篡改(layout-pointer)
- test_launcher_deploy_and_verify_integrity                   固定薄启动器原子部署与 sha256 固定校验项, 缺失/改写即 corrupt_install(layout-pointer)
- test_launcher_execv_no_resident_intermediary               启动器经版本清单复核后 os.execv 无常驻中间进程(POSIX 原地替换/Windows spawn+exit), Windows 分支实测 _daemon_running 互斥体 + fail-fast(layout-pointer)
- test_launcher_verify_marker_full_branches                  启动器独立复核 schema/protocol_version 与 source_digest↔files 自洽及各类损坏分支(F14/F16)
- test_harden_tree_acl_rejects_links                         _harden_tree_acl 拒绝符号链接/联接不跟随到树外(F12)
- test_harden_layout_acl_links_and_failure_rollback          harden_layout_acl 拒绝 current/versions 符号链接且布局加固失败保留旧启动器无半加固态(F17/F18)
- test_task_definition_script_and_signature_zero_drift        任务 XML script 路径仍指向固定启动器; 签名因 command 切到自带解释器按计划 §03 B 更新并钉住(layout-pointer)
- test_upgrade_commit_and_cleanup_keeps_current_plus_one      升级事务 1~5 通过=提交点, 清理更早版本目录保留当前+前1版, 顺序严格遵循 §03(install-tx)
- test_deploy_failure_keeps_old_pointer_dir_task_daemon_intact 1 部署失败旧指针/旧版本目录/任务/daemon 全完好(26-12-21-0108 核心不变量, install-tx)
- test_pointer_switch_failure_leaves_old_daemon_untouched     2 切指针失败旧 daemon 毫发无损不触发停/启(install-tx)
- test_stop_daemon_failure_rolls_back_pointer_and_restarts_old 3 停旧 daemon 失败回切指针+重启旧 daemon+保留新版本目录(install-tx)
- test_start_task_failure_rolls_back                          4 启新任务失败回切指针+重启旧 daemon(install-tx)
- test_health_version_mismatch_rolls_back                     5 健康握手版本不符拒绝提交并回切(install-tx)
- test_health_window_crash_restart_rolls_back                 5 健康窗口内 PID 抖动(崩溃重启)拒绝提交并回切(install-tx)
- test_cleanup_failure_deferred_delete_on_reboot              提交点后清理失败复用 MoveFileExW 延迟删除(install-tx)
- test_cleanup_failure_without_deferred_reports_residual      延迟删除不可用时显式回传清理残留(install-tx)
- test_idempotent_reinstall_no_pointer_switch                 同版本同 digest 幂等重装不切指针/不部署/零健康握手(install-tx)
- test_downgrade_guard_and_force                              降级守卫拒绝未 force 降级, --force 允许(install-tx)
- test_verify_launcher_wired_in_install_and_status            固定启动器被改写 install 与 status 均报 corrupt_install(install-tx)
- test_health_window_params_env_override                     健康窗口常量可由环境变量覆写且保持正值(install-tx)
- test_apply_uninstall_validates_purge_targets                   F10: 非法 purge 载荷在任何文件/任务改动之前就报 bad_payload。
- test_await_health_pid_reuse_identity_detected                  F10: 同 PID 但创建时间变化(PID 复用/崩溃重启)时健康窗口重置并拒绝提交。
- test_cli_install_info_fallback                                 回归用例
- test_cli_install_user_writable_interpreter_warn                计划 §03 C-4 c 下 ACL 未核验 fail-closed 抛 acl_harden_failed(CLI [STOP]); 非 ACL 易变路径告警仍透传到 CLI [WARN]
- test_delete_task_paths                                         回归用例
- test_deploy_hardens_versions_container_acl                     F15: install-tx 部署对 versions 容器自身加固 ACL, 与 harden_layout_acl 一致。
- test_elevated_stop_uses_live_task_state                        F16: 提权侧停 daemon 以实时 _task_state() 为准, 不用 UAC 弹窗前父进程快照。
- test_fresh_install_failure_removes_current_pointer             F21: 全新安装(old_name 空)提交点前失败回退删除 current, 不留半安装态。
- test_harden_tree_acl_platform_guard                            回归用例
- test_health_probe_creates_probes_session_without_active_sessions F3: 无活跃会话时安装期 ensure_session 建立专用探针 token。
- test_health_probe_rejects_medium_il_peer_and_pid_mismatch      F13/F10: 健康探测核验服务端 High IL 与 status PID 一致, 并附带进程创建时间。
- test_inspect_corrupt_runtime                                   回归用例
- test_inspect_flags_missing_task_interpreter                    回归用例
- test_install_payload_carries_hashes_and_xml_to_child           回归用例
- test_install_posix_home_python_no_elevation_warning            POSIX elevated_task=False 下 HOME/pyenv 非自带路径不误报提权(计划 §03 B/D6)
- test_install_register_failure_propagates_and_marker_unwritten  回归用例
- test_internal_deploy_failure_keeps_baseline_intact             F20: 部署内部真实 sha256 校验失败时旧版本目录/指针/内容逐字节不变(issue 26-12-21-0108)。
- test_issue_26_12_21_0108_deploy_failure_keeps_old_and_recovers  issue 26-12-21-0108 回归: 公共 install() 升级真实 sha256 失败全不变量+修源重试可恢复闭环(tests)
- test_main_reports_usage_and_errors                             回归用例
- test_main_writes_error_file                                    回归用例
- test_pinned_versions_guard_rejects_replaced_versions           F12/F14: versions 被替换为联接/符号链接时固定句柄复核抛 unsafe_path。
- test_register_task_failure_rolls_back_pointer_and_restarts_old F18: 3 _register_task_xml 失败时回切指针 + 重启旧 daemon, 无 cleanup。
- test_rollback_write_current_failure_keeps_original_error       F9: 回切写指针失败不顶替原始异常, 且仍尽力执行 _start_task 重启旧 daemon。
- test_start_stop_and_query_failure                              回归用例
- test_symlink_in_versions_reported_residual_not_followed        F25: versions/ 下符号链接/联接条目记 residual 不跟随删除, 新指针保持有效。
- test_task_only_change_failure_keeps_current_pointer            F2/F21: 仅任务变更失败回退不误删仍有效的 current 指针, 并重启旧 daemon。
- test_task_only_change_registers_without_deploy                 F1: 仅任务变更(files 空)走注册+启动, 不部署/不切指针/不健康握手。
- test_apply_install_tx_missing_or_invalid_task_payload_does_not_write_marker 载荷缺 task 或 task 非 dict: 不回写 marker 且结构不损坏
- test_apply_install_tx_empty_task_signature_does_not_write_marker 载荷带合法 task 但 task_signature 为空: 不回写 marker 且签名保持为空
- test_task_state_mapping                                        回归用例
- test_uninstall_blocks_foreign_daemon                           回归用例
- test_uninstall_purge_refused_outside_data_dir                  回归用例
- test_launcher_rejects_junction_version_dir                     F17: 固定启动器 _verify_version_dir 拒绝 Windows junction 与符号链接。
- test_check_versions_blocks_deploy_privileged_ops               F37/F26: 运行期注入 check_versions 抛 unsafe_path 阻断提权写/重命名, 指针不切。
- test_deferred_delete_uses_physical_path_and_guard              F28/F37: 延迟删除登记 FinalPath 物理路径; 物理路径越界时不调用 _schedule_delete_on_reboot。
- test_deploy_backup_restore_failure_reports_backup_path         F36: os.rename(backup, target) 恢复失败时异常消息含 backup 绝对路径。
- test_deploy_reuses_selfconsistent_target_without_stage         F36: 同名目标自洽时直接复用, 不建 stage/不 rename。
- test_deploy_reuse_normalizes_marker_task_and_signature 同名自洽版本目录复用时对齐遗留 marker 的 task/task_signature
- test_except_cleanup_stage_guarded_by_check_versions            F27: 部署异常清理删 stage 前复核 versions 身份并经 _remove_tree_under 约束。
- test_first_versions_acl_guarded_by_check_versions              F26/F32: 首个 versions 容器 ACL 加固紧邻前先 check_versions()。
- test_health_status_token_failure_and_bad_response              F37: 探针会话失败显式上抛并归一为 pipe_unavailable; 非 dict 响应归一为 bad_response。
- test_health_window_budget_below_elevate_timeout                F30: 健康窗口最坏预算严格小于提权超时, 越界值回退默认。
- test_probe_session_root_rejects_junction                       F29: .install-health-probe 预置为符号链接/联接时拒绝, 不建 .commands。
- test_task_only_change_reports_daemon_stop_and_start            F35: 仅任务变更时父子口径一致, 如实回报 daemon_stopped/start_attempted/started。
- test_migration_success_adopts_flat_layout_and_idempotent_reinstall  F1/F4/F12: 提权 B1 收养落新布局, 返回摘要保留停启历史, 迁移后幂等重装零部署零改名(migration)
- test_migration_elevated_stops_daemon_when_parent_prestop_fails     F2: 非提权父进程预停失败不中止, 提权侧按实时任务面停 daemon 后收养成功(migration)
- test_migration_then_upgrade_uses_version_transaction               收养基线后源变更走 §03 版本目录事务, 保留基线供回滚(migration)
- test_migration_validation_rejects_corrupt_flat_layout              F5: 磁盘清单不符与 REQUIRED_SOURCE_FILES 守卫都真命中, 旧布局逐字节不变(migration)
- test_migration_downgrade_guard_before_rename                      降级守卫先于 rename, 未 force 拒绝且零改名零停 daemon(migration)
- test_migration_rejects_links_on_layout_paths                      关键路径符号链接/联接拒绝收养, 不跟随到树外(migration)
- test_migration_rejects_missing_marker_runtime_and_existing_target  F11: 缺根 marker/缺 runtime/目标版本目录已存在三类损坏分支各自拒绝且旧布局不变(migration)
- test_migration_stop_daemon_failure_keeps_flat_layout              停旧 daemon 失败即中止, 尚未 rename 且旧布局完好(migration)
- test_migration_rollback_on_versions_acl_failure                   versions 容器 ACL 失败回滚新建目录并重启 daemon(migration)
- test_migration_rollback_on_runtime_rename_failure                 runtime rename 失败回滚并重启 daemon(migration)
- test_migration_rollback_on_marker_move_failure                    根 version.json 搬入版本目录失败回滚 runtime rename(migration)
- test_migration_rollback_on_launcher_deploy_failure                固定启动器部署失败回滚 marker 与 runtime rename(migration)
- test_migration_rollback_on_write_current_failure                  写 current 失败回滚启动器目录/marker/runtime rename(migration)
- test_migration_rollback_on_verify_self_and_harden_failure         F9: 版本目录自校验与递归 ACL 加固失败均触发收养回滚并还原旧扁平布局(migration)
- test_migration_rollback_without_daemon_running_does_not_restart   F8: daemon 本未运行时收养回滚不误拉起 daemon, 旧布局仍恢复(migration)
- test_migration_rollback_incomplete_reports_and_warns             F3/F18: 回滚不完整时收集全部错误写 error/warning 并抛 adopt_rollback_failed, __cause__ 保留原异常(migration)
- test_fresh_install_via_tx_deploys_launcher_and_pointer            新鲜安装不委托, 直接走新版事务落地启动器/版本目录/current/任务(migration)
- test_install_tx_deploys_launcher_and_failure_keeps_old_launcher   F6: _apply_install_tx 部署固定启动器; deploy_launcher 抛错时旧启动器未被动、无半安装态(migration)
- test_no_delegation_symbols_in_production_paths                    F7: 10 个退役委托符号彻底退役, 生产 install/uninstall 不起子进程(migration)
- test_migration_rollback_manifest_verify_error_collected          F13: 回滚复核 _file_manifest 抛错收集进 rollback_errors, 不掩盖原异常且 daemon 仍恢复(r2)
- test_migration_rollback_orphan_daemon_reports_manual_restart     F16: 孤儿 daemon 回滚不 _start_task, 告警提示「无计划任务托管, 需人工重启」(r2)
- test_migration_rollback_start_task_failure_collected             F16: 回滚中 _start_task 抛错收集进 rollback_errors 并落告警(r2)
- test_migration_noop_when_root_marker_missing_and_only_launcher   F17: 缺根 marker 且 runtime 仅余有效固定启动器 no-op 交事务; 篡改/_sha256_file OSError 拒收(r2)
- test_migration_uac_window_daemon_promoted_to_running             F19/F15: UAC 窗口内 daemon 被任务拉起时提权侧停掉并如实回报摘要, 失败回滚重启(r2)
- test_migration_apply_adopt_payload_guards                        F20: 提权载荷前置守卫直接命中(adopted_name 不符/target 已存在/路径链接), 磁盘零改动(r2)
- test_inspect_versioned_keeps_legacy_fields_and_adds_new          契约兼容: 新布局旧字段照旧(runtime_dir=活动版本目录), 增量补 active_version/versions_kept/layout(contract-cleanup)
- test_inspect_versioned_ignores_corrupt_root_version_json         接缝闭合: 新布局 status 全走 resolver, 不读根 version.json(contract-cleanup)
- test_inspect_flat_layout_honest_contract                         旧扁平安装未收养: status/uninstall 诚实兼容不误判 corrupt(contract-cleanup)
- test_uninstall_versioned_clears_canonical_path_set               卸载规范路径全集(runtime/current/versions/任务)全清空, 复核 marker_removed 旧字段语义(contract-cleanup)
- test_uninstall_versioned_clears_canonical_and_reinstall_fresh    卸载后无 <root>/runtime 残留, 下次 install 走版本事务不误触 B1 收养(contract-cleanup)
- test_uninstall_versioned_purge_data_boundary                     purge_data 只清数据子目录, 版本目录删除不受其控制且数据边界守恒(contract-cleanup)
- test_uninstall_versioned_without_purge_keeps_data                默认卸载仍删规范路径全集并保留数据(contract-cleanup)
- test_uninstall_versioned_task_delete_failure_rolls_back_full_set 提权事务删任务失败逆序回滚规范路径全集并恢复 daemon(contract-cleanup)
- test_uninstall_versioned_deferred_delete_reports_and_clears_canonical 退役物占用登记 MoveFileExW 延迟删除, 规范路径仍全清空(contract-cleanup)
- test_uninstall_versioned_rejects_links_before_stopping_daemon    current/versions 符号链接先拒 unsafe_path 且不停 daemon(contract-cleanup)
- test_uninstall_versioned_corrupt_pointer_still_cleans_canonical 损坏指针诚实状态且正常卸载清空规范路径全集(contract-cleanup)
- test_apply_uninstall_payload_rejects_invalid_purge_before_renames 非法 purge 载荷先报 bad_payload, 规范路径与任务零改动(contract-cleanup)
- test_cli_status_and_uninstall_versioned_contract                 host.status/host.uninstall 输出旧字段兼容且增量补 active_version/versions_kept/current/versions(contract-cleanup)
- test_apply_uninstall_verification_failure_after_commit_no_rollback 提权侧提交点后复核失败抛 remove_failed, 登记延迟删除/告警且不回滚(F4/F7/F12)
- test_uninstall_parent_verification_failure_covers_recreated_canonical 父侧复核覆盖窗口内重建的规范路径 runtime, 抛 remove_failed(F8/F12)
- test_uninstall_versioned_rejects_links_inside_versions_tree       versions 树内链接条目父子两侧均拒 unsafe_path, 不先停 daemon 且 victim 完好(F3/F13)
- test_uninstall_versions_iterdir_oserror_maps_unsafe_path         versions.iterdir 的 OSError 归一为 unsafe_path(F9)
- test_discard_committed_path_deletes_child_links_without_following 退役物树内子项链接按链接本身删并剪枝, junction 用 os.rmdir(F1/F5/F6/F14)
- test_sweep_stale_uninstall_trash_does_not_follow_links           陈旧退役物同名链接只删链接本身不跟随(F2)
- test_cli_status_and_uninstall_incremental_branches               versions_kept 空兜底/active_version 缺省/layout 降级提示与 current/versions 组合(F10/F16)
- test_versions_kept_filters_invalid_names_links_and_oserror       _versions_kept 排除非法名/文件/链接与 OSError 兜底, inspect missing 默认值(F17)
- test_inspect_launcher_error_survives_combined_marker_and_pointer_faults 启动器损坏叠加指针与 marker 故障时 error 仍含「固定启动器」(F21)
- test_apply_uninstall_pinning_failure_on_versions_replacement 提权卸载 versions 在钉扎与 rename 间被换链接时 unsafe_path 零改名(F27/F3)
- test_apply_uninstall_post_rename_trash_link_rolls_back       rename 后 trash 为链接时 unsafe_path 并逆序回滚不删任务(F27)
- test_assert_tree_entries_safe_rejects_nested_links_and_link_base 递归预检拒树深层链接与链接根(F26/F28)
- test_link_is_dir_true_branch_disposes_via_rmdir             _link_is_dir junction 分支经 os.rmdir 即时删链接(F29/F6)
- test_apply_uninstall_verification_failure_residual_branch   提交点后复核失败且延迟删除不可用时落 cleanup_residual 与「未能删除」告警(F31)
- test_uninstall_warning_readback_on_postcommit_failure       提交点后失败父侧回读 warning_path 合并残留明细(F25)
- test_discard_committed_path_iterdir_oserror_fallback        _delete_tree iterdir OSError 走 _dispose_path 登记不裸抛(F32)
- test_discard_committed_path_physical_path_escape_blocked    退役物节点物理路径越界时记 residual 不删树外 victim(F22)
- test_dangling_junction_rejected_on_both_uninstall_sides     悬空 junction 父子两侧均报 unsafe_path 且不停 daemon(F23/F24)
- test_install_tx_rejects_current_and_versions_links          _install_tx_locked 拒 current/versions 链接 corrupt_install 零部署副作用(F33)
- test_collect_windows_runtime_files_and_filters               Windows 采集 pythonw/python3*.dll/vcruntime140*/DLLs/Lib 且排除 site-packages/test/__pycache__/*.pyc/pyvenv.cfg
- test_collect_posix_runtime_layout_links_and_lib64            POSIX 采集 bin/python3 唯一二进制、libpython 实名去重+链接别名 link、lib64 归一 lib/、.so 0755 与 .py 0644 权限位; 补建 lib-dynload .so 实名与链接别名使 Linux 断言可落地(wave1 缺陷2)
- test_collect_posix_python3_versioned_fallback                源 bin/python3 不存在时回退版本化 bin/python3.X 落到目标 bin/python3
- test_collect_python3_independent_real_file                   libpython3.so 为独立真实文件(非链接)时作为独立实名落盘而非别名
- test_collect_symlink_escape_rejected                         源文件/目录符号链接越出 base_prefix 抛 bundled_python_symlink_escape(含 bin/python3 越界)
- test_runtime_tree_manifest_recursive_and_rejects_links       递归全量清单含子目录与二进制 sha256/size 正确, 拒文件/目录符号链接与链接根
- test_runtime_tree_manifest_ignores_pyc_but_rejects_cache_links D7/Q2=A: __pycache__/*.pyc 普通文件不进清单, 但 __pycache__ 目录与 .pyc 的符号链接/重解析点仍报 bundled_python_manifest_unsafe(wave1 缺陷1)
- test_posix_bundle_tx_materializes_hardlinks_and_modes        合成 POSIX 树事务落盘 bin/python3 普通文件 0755、libpython 硬链接别名+零符号链接+python.json 在外
- test_self_check_strips_env_and_uses_result_file              冷启动自检剔除 LD_LIBRARY_PATH/PYTHONPATH/PYTHONHOME, -I 经暂存外结果文件回读而非 stdout
- test_self_check_timeout_kills_child                          自检超时杀子进程句柄并报 bundled_python_self_check_timeout
- test_self_check_failure_and_rpath_codes                      缺模块/sys.prefix 串回/坏结果文件报 self_check_failed, POSIX 缺 libpython 报 bundled_python_rpath_missing
- test_self_check_result_file_exclusive_and_no_follow          结果文件 O_CREAT|O_EXCL|O_NOFOLLOW 独占创建且 lstat 拒链接, os.open 失败报 typed error 不下发 Popen
- test_self_check_script_result_file_guard_real_subprocess     sys.executable 实跑自检脚本: symlink/硬链接/目录结果文件非零码拒绝, 安全普通文件覆写合法 JSON
- test_self_check_popen_and_communicate_errors_and_bad_result_shape Popen OSError/communicate 异常/结果顶层非 dict 各报 typed error 且杀子进程
- test_tx_self_check_failures_keep_old_python_and_json         自检失败/rpath_missing/超时/prefix 串回/manifest 变化均保留旧 python/ 与 python.json 并清暂存
- test_tx_switch_failure_rolls_back_old_runtime                新旧切换 rename 失败回滚恢复旧 python/ 与旧 python.json
- test_tx_old_python_rename_failure_keeps_old_runtime          旧 python/ 改名备份失败(daemon 占用)报 replace_failed 且旧运行时原样保留
- test_tx_backup_state_json_rename_failure_rolls_back_old_python 旧 python/ 已备份而 python.json 改名失败时回滚恢复旧 python/ 与 python.json
- test_tx_rollback_incomplete_reports_rollback_failed          恢复旧 python/ 亦失败时聚合报 bundled_python_rollback_failed 并保留备份
- test_tx_bad_python_version_rejected                          非法 python_version 报 bundled_python_bad_version 且零副作用
- test_tx_idempotency_and_rebuild_triggers                     D7 同版本同清单幂等复用零自检, 文件损坏/缺失/manifest 损坏/python.json 丢失/schema=2/platform 对侧/仅改 digest/版本变化触发重建
- test_tx_windows_stage_acl_before_first_byte                  patch IS_WINDOWS 触发 Windows 提权暂存目录先 _apply_protected_acl 上 _RUNTIME_ACL_SDDL 再写第一字节
- test_tx_explicit_apply_acl_branch_triggers_on_posix          显式 apply_acl=True 不被宿主 IS_WINDOWS 抵消, POSIX 上确定触发保护 ACL 分支
- test_tx_protect_acl_rejects_link_and_escape                  上保护 ACL 前自证暂存路径非链接且 realpath 在 root_path 内, 越界报 unsafe_path
- test_bundled_task_python_both_platforms                      bundled_task_python 双平台路径: Windows python/pythonw.exe 与 POSIX python/bin/python3
- test_collect_source_missing_and_no_python3                   源 base_prefix 不存在/缺 pythonw.exe/无 python3 候选均报 bundled_python_source_missing
- test_ensure_stage_subdir_rejects_dotdot_and_link             暂存子目录 .. 越界与链接子目录/根均报 unsafe_path
- test_bundle_payload_python_base_prefix_validation            提权载荷缺 python_base_prefix/非字符串/空串/相对路径/不存在目录一律 bad_payload 且零副作用
- test_install_wiring_bundle_order_and_failure_rollback        自带运行时部署在停旧 daemon 后、注册与健康检查前; 失败传播并保留旧指针/旧 marker
- test_install_wiring_repairs_missing_bundle_without_task_change 宿主脚本未变但自带运行时缺失时仍触发 apply 修复; 修复后幂等零 apply
- test_posix_inprocess_deploys_bundle_skips_acl_and_task       POSIX _apply_inprocess 同路径部署自带运行时, 跳过 ACL 与计划任务注册
- test_deploy_bundled_runtime_rejects_links_and_applies_acl    _deploy_bundled_runtime 接缝: 落盘后 python/ 或 python.json 为链接报 unsafe_path, 正常路径各上一次 _RUNTIME_ACL_SDDL
- test_real_uv_python_runtime_deploy_smoke                     真 sys.base_prefix 复制自检一次: 结果文件 sys.prefix 正确、必需扩展齐全、零链接且二次幂等零重建
- test_real_uv_python_runtime_deploy_pyc_idempotence           D7/Q2=A: 自带解释器真实运行写 __pycache__/*.pyc 后清单不漂移、reusable=True、再次事务零重建(wave1 缺陷1)
- test_single_point_lock_stage_error_warning_and_probe_paths     C1: install_lock_path/work_dir 两平台单点, install/uninstall 锁均走 work/.install.lock, 暂存/error/warning 落 work/, 探针落 sessions/.install-health-probe
- test_windows_sddl_strings_matrix_and_owner_invariants         C2: _RUNTIME/_WORK/_DELETABLE SDDL 属主 BA、D:P、无用户/BU 写 ACE; work 模板含用户 SID 0x1301bf(Modify) 且无非法 M 缩写; BU 仅 GRGX
- test_windows_layout_acl_internal_data_dir_preexisting_hardening C2: 加固前已存在 work/ 与 data_dir==root 四数据子目录均经句柄钉扎授用户 SID 0x1301bf DACL 且不改用户文件 DACL, work DACL 先于 <root> 保护 DACL
- test_windows_layout_acl_external_data_dir_untouched_and_sid_from_parent C2: 外部 data_dir 完全不动 ACL 也不在 <root> 建数据子目录; 显式 user_sid 优先于过肩 UAC 管理员令牌 SID
- test_work_dir_prepare_both_orderings_and_no_elevation_when_writable C1: 加固后 work/ 缺失本地建目录被拒时走最小 prepare_work 提权授 DACL; 加固后已可用时零提权零 ACL 重写
- test_posix_no_acl_writes_and_plain_work_dir_and_bundled_acl_false C2: POSIX harden/锁准备只建普通 work/ 零 ACL 写入, _bundled_acl_is_protected 恒 False
- test_legacy_root_lock_removed_in_tx_and_work_lock_kept_on_uninstall C1/C5: 旧 <root>/.install.lock 在提权事务 b 步清理, work/.install.lock 在卸载后保留
- test_order_iron_law_a_to_e_sequence_and_acl_verified_result     C-4 a-e: stop<deploy<b work ACL<b root ACL<c 双验证<d 注册<指针<启动<健康<e marker, 通过返回 acl_verified=True
- test_c_readback_failure_aborts_before_register_without_touching_old_task C-4 c: DACL 回读失败即中止, 不跑写实测/不注册/不删任务/不切指针, 恢复原 daemon 且不回退根保护 ACL
- test_c_write_probe_failure_aborts_before_register_and_reapplies_root_acl C-4 c: 写探针未全被拒立即中止不注册不动旧任务, 提权侧尽力重固 <root> DACL
- test_c_degraded_medium_il_marker_passes_readback_equivalent      C-4 c: Medium IL 令牌不可用时返回 _ACL_WRITE_PROBE_DEGRADED 标记与 stderr WARN, 回退等价判据不冒充写实测通过
- test_d_failure_rollback_restores_previous_task_xml_and_old_current C-4 d 回滚: 启动失败恢复原任务定义 XML 与旧 current, 不注销旧任务且 <root> 不回退 work DACL
- test_e_failure_rollback_restores_marker_bytes_and_task_and_root_acl_kept C-4 e 回滚: marker 失败恢复已写坏 marker 前字节/旧 current/旧任务定义, <root> 保护 ACL 不回退
- test_rollback_newly_registered_task_unregistered_and_fresh_pointer_removed C-4 d/e 回滚: 原本无任务时注销本次新注册任务并清除全新安装 current, 不伪造原任务
- test_rollback_errors_written_to_work_warning_without_masking_original_error C-4 回滚: 恢复原任务定义失败记入 work/ 下 warning 的 rollback_errors, 保留原错误码不掩盖
- test_acl_probe_operations_denied_and_unexpected_success_and_oserror C-4 探针单元: 三项全拒(denied_all)/意外成功自清且报失败/DACL 探针仅传 0x4 原样写回且非 ACL OSError 不冒充权限拒绝
- test_non_elevated_acl_write_probe_modes_and_never_high_il_when_unavailable C-4 探针分流: POSIX not_windows, 非提权直接测, 提权走 Medium IL, 令牌不可用返回降级标记严禁 High IL 直接测
- test_medium_il_impersonation_context_reverts_and_closes        C-4 Medium IL 上下文: 构造/模拟失败 yield False, 正常或体内异常均 RevertToSelf 一次并释放句柄
- test_elevated_uninstall_reclaims_deletable_acl_and_cleans_protected_tree C5: 提权卸载删 python/python.json/versions/runtime 前先用 _DELETABLE_ACL_SDDL 回收退役目录 DACL, 诚实保留 work 锁骨架
- test_non_elevated_uninstall_delegates_deletion_and_posix_cleans_in_process C5: Windows 非提权父进程经 UAC 提权子进程删除绝不直接 rmtree 受保护树; POSIX 本进程清理且不写 ACL、task_state=unsupported
- test_real_winapi_sddl_parse_and_mask_consistency             r1-F1: 真 WinAPI 解析 _WORK/_RUNTIME SDDL(不经 _apply_protected_acl mock)核 ACE 掩码 user=0x1301bf、BU GRGX 映射后=0x1200a9、SY/BA=0x1f01ff 与 _WIN_ACL_WRITE_MASK 一致性
- test_work_dir_handle_pinned_acl_real_handles_and_containment r1-F2: 真 CreateFileW 目录句柄钉扎写 ACL 后可立即改名(无泄漏), FinalPath 越界/文件索引漂移/root 身份偏离即 unsafe_path 且零 ACL 写入
- test_dacl_only_write_probe_winerror_5_only_and_params         r1-F3: DACL 探针 Get/Set 仅传 0x4 且原样写回读回 DACL, 仅 WinError 5/OSError(5) 判被拒, rc=0 判失败, 其它 rc/OSError 失败关闭, sd 恰好 LocalFree 一次
- test_query_task_xml_decodes_real_world_byte_samples           r1-F5: 本机 UTF-8 无 BOM(\r\r\n+伪 UTF-16 声明)与 UTF-16LE BOM/无 BOM NUL 字节样例均正确解码为无乱码 XML
- test_rollback_recovers_task_definition_from_both_encodings    r1-F5: d 步失败回滚用两种编码样例快照经 UTF-16 临时 XML 恢复原计划任务定义
- test_d_step_fails_closed_when_previous_task_xml_snapshot_missing r1-F6: 旧任务存在但 XML 快照缺失时 d 步在注册前报 task_register_failed, 不覆盖原任务并回滚
- test_probe_restore_rename_failure_recorded_and_elevated_restore r1-F7: 探针改回失败记入 restore_rename_failed, _verify_acl_protection 在提权上下文先恢复残留改名目录再重固 DACL 并报 acl_harden_failed
- test_acl_only_needs_harden_triggers_apply_and_preserves_task_and_pointer r1-F8: 仅 acl_needs_harden 触发单次 apply(files/staged/xml 空)不重注册任务、current/签名不变且重启 daemon; c 失败保留原任务与指针
- test_uninstall_internal_data_dir_purge_and_preserve_contract r1-F4/F9: data_dir==root 卸载 purge_data=False 数据保留 data_state=preserved, True 数据清除, 用户自建文件目录保留且 root_removed 诚实为 False
- test_uninstall_preserves_subdir_data_dir_and_zero_remove_payload_safe r1-F4/F9: data_dir 为 root 子目录时卸载完整保留; remove_* 全 False 只清白名单宿主前缀不碰用户文件; root 为链接报 unsafe_path 零清理
- test_uninstall_bundle_leftovers_postcommit_remove_failed_branches r1-F15: 提交点后 python/python.json 残留时 _schedule_delete_on_reboot True/False 均报 remove_failed、写 warning、不回滚任务, 父侧合并 cleanup_deferred/residual 明细
- test_prepare_work_invalid_payloads_rejected_without_side_effects r1-F10: prepare_work 的 data_dir 非串/空白/坏 root/坏 user_sid 一律 bad_payload 且零目录/ACL 写入, apply_payload/decode_payload 覆盖
- test_prepare_work_internal_data_dir_hardens_four_dirs_with_work_sddl r1-F10: data_dir==root 时 prepare_work 对 work/ 与四个数据子目录全部写含用户 SID 0x1301bf 的 _WORK_ACL_SDDL
- test_uninstall_rejects_python_and_python_json_links_and_nested_links r1-F11: 父侧与提权侧卸载均拒 python/python.json 链接及 python/ 内嵌套链接, unsafe_path、零停 daemon、外部目标完好
- test_harden_layout_acl_and_work_dirs_link_guards              r1-F12: harden_layout_acl 拒 root/python/python.json/runtime/work(均 corrupt_install)与数据子目录(unsafe_path)链接, work 句柄写入链接防护零外部 ACL 写入
- test_medium_il_token_handles_winapi_failures_and_cleanup_counts r1-F13: _medium_il_token_handles 在 OpenProcessToken/CreateRestrictedToken/SetTokenInformation/DuplicateTokenEx 失败及全成功下 CloseHandle/LocalFree 次数精确且 closer 不重复关 imp_token
- test_acl_probe_operations_no_rename_target_and_dacl_oserror   r1-F14: 探针无改名目标报 no_rename_target, SetNamedSecurityInfoW 抛 winerror=32 报 dacl_oserror 均判失败关闭
- test_had_task_before_unknown_task_state_aborts_without_register r2-F16: 提权事务 had_task_before 用 _require_task_state 口径, _task_state=unknown 报 task_query_failed 中止且不注册/不停机/不改指针
- test_rollback_start_task_false_and_exception_recorded_with_original_code r2-F17: 回滚 _start_task 返回 False 记「schtasks /Run 未成功」入 rollback_errors/warning, 抛异常保持原文案, 均不掩盖原错误码
- test_prepare_work_error_path_payload_message_and_cleanup     r2-F18: prepare_work 载荷含 error_path 过 encode/decode 与 apply_payload, 失败还原真实错误码与「提权准备工作目录步骤」文案, _invoke_apply finally 与 _ensure_work_dir_for_lock 链路均清理 error_path
- test_set_handle_security_info_mocked_winapi_failures_and_params r2-F19: 不经 mock 调 _set_handle_security_info, 假 WinAPI 覆盖 api None/convert/get_owner/get_dacl/SetSecurityInfo 各失败与成功路径, 核 LocalFree 次数与 0x80000005/SE_FILE_OBJECT 参数
- test_set_handle_security_info_real_temp_dir_handle_write_readback r2-F19: Windows 真机在临时目录普通子目录真实 CreateFileW 句柄写 SDDL 两次并回读 DACL/owner 验证掩码与保护位精确生效; WinError 1307 先以已知合法 SDDL + 真目录句柄探测, 仅探测同样报 1307 才 skip 并打印原因, 其它失败仍判红
- test_set_handle_security_info_1307_skip_requires_capability_probe r2-F6: 1307 skip 判据须由已知合法 SDDL + 真目录句柄探测确认, 探测成功/报其它 WinError/非 acl_failed 或原异常非 1307 均保留原异常判红; 探测句柄始终关闭
- test_pinned_versions_plain_dir_replacement_and_tree_precheck_identity_toctou r2-F20: versions 移走后原地建同名普通目录 check() 报 unsafe_path; _assert_tree_entries_safe 子目录第二次身份文件索引变化报 unsafe_path 且无 rename/删除
- test_fresh_install_retry_after_d_e_failure_reuses_version_and_aligns_marker r2-F21: 全新安装 e 步注入失败留 versions/<new_name> 后重跑命中 reuse(零重建 _write_marker), 最终 marker task 与 task_signature 对齐真实 spec 签名
- test_uninstall_sweep_disposes_leftover_links_without_touching_victims r2-F22: 卸载清扫 .stage.*/.install.lock 链接只删链接本身不动外部 victim, 不走 _discard_committed_path
- test_uninstall_sweep_root_identity_change_preserves_entries_and_reports_residual r2-F22: 清扫期 root 身份漂移时跳过删除保留条目, root_removed=False 且结果与 warning 文件 cleanup_residual 含 root
- test_uninstall_sweep_physical_guard_unsafe_path_writes_warning_without_failing r2-F22: 清扫期 _physical_path_under 抛 unsafe_path 不推翻卸载结果, 条目保留且写入 warning 与 cleanup_residual
- test_b_step_legacy_root_lock_link_rejected_before_acl_register_and_pointer r2-F23: b 步旧 .install.lock 为链接报 unsafe_path, 不进含 root 硬加固/注册/启动, 链接与外部文件完好
- test_b_step_legacy_root_lock_unlink_oserror_degrades_to_warning_and_succeeds r2-F23: b 步旧锁 unlink 抛 OSError 降级为 warning, 安装成功返回且 warning 文件 warnings 含旧安装锁清理未完成提示
- test_migrate_d13_uv_marker_windows_reregisters_bundled_task_and_display legacy-migrate(§03 D/§04): Windows D13 uv base_prefix 旧 marker 同版本幂等重装纠偏, XML 重注册自带命令、marker task/签名对齐、本次事务 c 先于 d、host_cli 展示与告警正确
- test_migrate_d13_uv_marker_posix_keeps_task_skipped legacy-migrate(§03 D/D6/§04): POSIX D13 uv bin/python3 旧 marker 纠偏为自带路径与目标签名, task_skipped=True/不注册/不提权
- test_migrate_bare_command_names_both_platforms legacy-migrate(§03 D/§04): Windows pythonw 与 POSIX python 裸名及空签名旧记录同样触发纠偏
- test_migrate_bundled_runtime_damage_rebuilds_and_fixes_task legacy-migrate(§03 D/D7/§06 D7/§04): python/ 或 python.json 缺失、文件/清单 digest 不符、版本变化在幂等重装时事务重建运行时并纠偏任务/marker
- test_migrate_q2a_idempotent_second_call_zero_rebuild_zero_reregister legacy-migrate(§06 D7 Q2=A/§04): 同版本同 digest 完整时第二次调用零重建/零重复迁移与重注册/零 marker 重写(Windows 与 POSIX)
- test_migrate_cleans_legacy_root_install_lock legacy-migrate(§03 C1/§04): 迁移路径 b 步清理旧根 .install.lock 残留, 新锁留在 work/
- test_migrate_downgrade_guard_and_force_semantics legacy-migrate(§04): 迁移路径降级守卫拒绝未经 force 的降级, force 允许纠偏且不动无关任务定义
- test_install_non_windows_skips_task / test_posix_install_records_bundled_command_and_skips_task 旧断言 marker task_signature=="" 改为 POSIX 目标 spec 签名(在 IS_WINDOWS=False 下取 _task_definition), 依据计划 §03 B1/D6: POSIX 跳过任务注册但 marker 落自带 task spec 与一致签名
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import io
import json
import math
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_cli as cli  # noqa: E402
import host_install as hi  # noqa: E402
import host_protocol as proto  # noqa: E402
import host_service as hs  # noqa: E402
import host_state  # noqa: E402
from host_protocol import HostControlRequest  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent


def _winerror_oserror(winerr: int, message: str) -> OSError:
    exc = OSError(message)
    exc.errno = winerr
    try:
        exc.winerror = winerr
    except Exception:  # noqa: BLE001
        pass
    return exc


class _FakeFunc:
    """ctypes 函数替身: 可设 argtypes/restype 并能被调用。"""

    def __init__(self, impl):
        self._impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._impl(*args)


def _assert_absolute_base_prefix_python(testcase, command):
    """D13: base_prefix 系统解释器路径(旧任务/提权首装回退口径)必须是绝对路径、真实存在、不指向 clone venv。"""
    command = str(command)
    testcase.assertTrue(os.path.isabs(command), command)
    testcase.assertTrue(Path(command).is_relative_to(Path(sys.base_prefix)), command)
    testcase.assertTrue(os.path.isfile(command), command)
    testcase.assertNotIn(".venv", command)
    testcase.assertNotIn(str(SCRIPTS_DIR), command)


def _assert_bundled_task_python(testcase, root, command):
    """task-interpreter(§03 B1): 任务解释器必须是 <root>/python 下自带路径, 不含 .venv/uv/python 易变标记。"""
    command = str(command)
    testcase.assertEqual(command, hi.bundled_task_python(root))
    testcase.assertTrue(os.path.isabs(command), command)
    testcase.assertTrue(Path(command).is_relative_to(Path(root)), command)
    testcase.assertNotIn(".venv", command)
    testcase.assertNotIn("uv/python", command.lower().replace("\\", "/"))


def _run_cli_uninstall(root, data_dir):
    """跑一次 cli.cmd_uninstall, 数据目录用临时目录覆盖, 返回 (rc, 输出)。"""
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"COMMANDS_HOST_DATA_DIR": str(data_dir)}, clear=False), \
            contextlib.redirect_stdout(out):
        rc = cli.cmd_uninstall(str(root), purge_data=False)
    return rc, out.getvalue()


# ---------------------------------------------------------------- Windows ACL 读回(F23)
# 测试侧独立实现对 GetNamedSecurityInfoW/GetAce 的调用, 不复用产品代码, 避免自证。

_ACL_SIZE_INFORMATION_FIELDS = ("AceCount", "AclBytesInUse", "AclBytesFree")


def _acl_api():
    import ctypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return advapi32, kernel32, ctypes


def _current_user_sid() -> str:
    advapi32, kernel32, ctypes = _acl_api()
    advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise OSError(ctypes.get_last_error(), "OpenProcessToken 失败")
    try:
        buf = ctypes.create_string_buffer(64)
        need = ctypes.c_uint32(0)
        if not advapi32.GetTokenInformation(token, 1, buf, 64, ctypes.byref(need)):
            raise OSError(ctypes.get_last_error(), "GetTokenInformation 失败")
        return _sid_to_string(ctypes.c_void_p.from_buffer(buf).value)
    finally:
        kernel32.CloseHandle(token)


def _sid_to_string(pointer) -> str:
    advapi32, _kernel32, ctypes = _acl_api()
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    out = ctypes.c_wchar_p()
    if not advapi32.ConvertSidToStringSidW(pointer, ctypes.byref(out)):
        raise OSError("ConvertSidToStringSidW 失败")
    return out.value


def _read_acl(path) -> tuple[str, list[tuple[int, int, int, str]]]:
    """读回 (owner SID, [(aceType, aceFlags, accessMask, sid)])。"""
    advapi32, kernel32, ctypes = _acl_api()

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint32) for name in _ACL_SIZE_INFORMATION_FIELDS]

    class ACE_HEADER(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", ctypes.c_uint16)]

    class ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [("Header", ACE_HEADER), ("Mask", ctypes.c_uint32), ("SidStart", ctypes.c_uint32)]

    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = ctypes.c_uint32
    security_descriptor = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    rc = advapi32.GetNamedSecurityInfoW(
        str(path), 1, 0x1 | 0x4, ctypes.byref(owner), None, ctypes.byref(dacl), None,
        ctypes.byref(security_descriptor),
    )
    if rc != 0:
        raise OSError(rc, f"GetNamedSecurityInfoW 失败: {path}")
    try:
        info = ACL_SIZE_INFORMATION()
        advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int]
        if not advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise OSError("GetAclInformation 失败")
        advapi32.GetAce.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        aces = []
        for index in range(info.AceCount):
            ace_pointer = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace_pointer)):
                raise OSError("GetAce 失败")
            ace = ctypes.cast(ace_pointer, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
            sid = _sid_to_string(ctypes.c_void_p(ctypes.addressof(ace) + 8))
            aces.append((ace.Header.AceType, ace.Header.AceFlags, ace.Mask, sid))
        return _sid_to_string(owner), aces
    finally:
        kernel32.LocalFree(security_descriptor)


def _make_source(base: Path) -> Path:
    src = base / "source"
    src.mkdir()
    (src / "host_daemon.py").write_text("print('daemon')\n", encoding="utf-8")
    (src / "host_service.py").write_text("print('service')\n", encoding="utf-8")
    (src / "host_protocol.py").write_text("print('protocol')\n", encoding="utf-8")
    (src / "host_cli.py").write_text("print('cli')\n", encoding="utf-8")
    (src / "test_should_not_copy.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    cache = src / "__pycache__"
    cache.mkdir()
    (cache / "ignored.py").write_text("print('ignored')\n", encoding="utf-8")
    return src


class _FailingLock:
    """模拟另一个安装进程已持有安装目录锁。"""

    def __init__(self, *args, **kwargs):
        pass

    def locked(self):
        raise host_state.StateError("lock_timeout", "另一个安装进程持有锁")


class InstallFlowBase(unittest.TestCase):
    # 旧流程用例共用默认健康桩; 自带健康判据打桩/真实函数捕获的子类置 False
    STUB_HEALTH = True
    # 默认打桩自带运行时部署接缝避免每个 install 单测真复制 40MB 并起解释器; 专项用例可置 False
    STUB_BUNDLED_RUNTIME = True

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.src = _make_source(self.base)
        self.root = self.base / "install"
        self.data = self.base / "data"
        self.env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}

        # 打桩状态机
        self.running = False
        self.task_state = "absent"
        self.elevated = True
        self.elevated_rc = None
        self.start_result = True
        self.stop_releases = True
        self.terminate_result = False
        self.acl_ok = True
        # root-acl: 默认 DACL 回读与 Medium IL 写探针桩(真实 _verify_acl_protection 组合逻辑仍被走到)
        self.acl_protected = True
        self.write_probe_result = (True, True, "stub_denied_all")
        self.test_user_sid = "S-1-5-21-1000000-1000000-1000000-1001"
        self.previous_task_xml = "<Task><RegistrationInfo>previous</RegistrationInfo></Task>"
        self._real_bundled_acl_is_protected = hi._bundled_acl_is_protected
        self.register_effect = True
        self.register_error = None
        self.acl_calls = 0
        self.start_calls = 0
        self.stop_calls = 0
        self.delete_calls = 0
        self.terminate_calls = 0
        self.elevated_calls = 0
        self.xmls: list[str] = []
        self.order: list[str] = []
        self.health_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }

        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(hi, "IS_WINDOWS", True))
        self.stack.enter_context(mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.05))
        self.stack.enter_context(mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01))
        self.stack.enter_context(mock.patch.object(hi, "_daemon_running", side_effect=lambda: self.running))
        self.stack.enter_context(mock.patch.object(hi, "_task_state", side_effect=lambda: self.task_state))
        self.stack.enter_context(mock.patch.object(hi, "_is_elevated", side_effect=lambda: self.elevated))
        # 版本目录事务会在 versions/stage/marker/current/launcher 多处加固 ACL; 统一打桩避免真实 WinACL
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", side_effect=self._fake_acl))
        # F2: work/ 目录句柄 ACL 最终经 SetSecurityInfo 写入; 单测统一打桩写句柄接缝避免真实 WinACL
        self.stack.enter_context(mock.patch.object(hi, "_set_handle_security_info", return_value=None))
        self.stack.enter_context(mock.patch.object(
            hi, "_bundled_acl_is_protected",
            side_effect=lambda root: bool(self.acl_protected and hi.IS_WINDOWS),
        ))
        self.stack.enter_context(mock.patch.object(
            hi, "_non_elevated_acl_write_probe", side_effect=lambda root: self.write_probe_result,
        ))
        self.stack.enter_context(mock.patch.object(
            hi, "_query_task_xml",
            side_effect=lambda: self.previous_task_xml if self.task_state == "present" else None,
        ))
        if self.STUB_HEALTH:
            def _stub_health(*a, **k):
                resp = dict(self.health_resp)
                if resp.get("ok") and resp.get("code") == "ok":
                    resp["runtime_version"] = hi.RUNTIME_VERSION
                return resp
            self.stack.enter_context(mock.patch.object(hi, "_health_probe", side_effect=_stub_health))
            self.stack.enter_context(mock.patch.object(hi, "_health_window_params",
                                                       return_value=(0.02, 0.005, 0.3)))
        self.stack.enter_context(mock.patch.object(hi, "_register_task_xml", side_effect=self._fake_register_xml))
        self.stack.enter_context(mock.patch.object(hi, "_delete_task", side_effect=self._fake_delete))
        self.stack.enter_context(mock.patch.object(hi, "_start_task", side_effect=self._fake_start))
        self.stack.enter_context(mock.patch.object(hi, "_stop_task", side_effect=self._fake_stop))
        self.stack.enter_context(mock.patch.object(hi, "_terminate_daemon_process", side_effect=self._fake_terminate))
        self.stack.enter_context(mock.patch.object(hi, "_run_elevated", side_effect=self._fake_run_elevated))
        self.bundle_calls: list[dict] = []
        self.bundle_error: Exception | None = None
        if self.STUB_BUNDLED_RUNTIME:
            self.stack.enter_context(
                mock.patch.object(hi, "_deploy_bundled_runtime", side_effect=self._fake_deploy_bundled_runtime)
            )

    def _fake_deploy_bundled_runtime(self, root, base_prefix, **kwargs):
        """默认自带运行时桩: 写最小可复用 python/ + 自洽 python.json, 记录调用与失败注入, 不污染 self.order。"""
        self.bundle_calls.append({"root": Path(root), "base_prefix": str(base_prefix), "kwargs": kwargs})
        if self.bundle_error is not None:
            raise self.bundle_error
        py_dir = hi.bundled_python_dir(root)
        manifest_path = hi.bundled_python_manifest_path(root)
        if hi._bundled_python_reusable(root):
            return {"reused": True, "python_dir": str(py_dir)}
        py_dir.mkdir(parents=True, exist_ok=True)
        (py_dir / "fake_python_marker.txt").write_text("fake-bundled-python\n", encoding="utf-8")
        # 自带解释器桩也落一个真实 exe, 让 task_python_exists 与 elevated_bootstrap_python 走真实路径
        bundled_exe = py_dir / "pythonw.exe" if hi.IS_WINDOWS else py_dir / "bin" / "python3"
        bundled_exe.parent.mkdir(parents=True, exist_ok=True)
        bundled_exe.write_bytes(b"")
        files = hi._runtime_tree_manifest(py_dir)
        version = hi._current_python_version()
        manifest = {
            "schema": hi.BUNDLED_PYTHON_SCHEMA,
            "platform": "win32" if hi.IS_WINDOWS else "linux",
            "python_version": version,
            "base_prefix": str(base_prefix),
            "files": files,
            "digest": hi._bundled_python_digest(version, files),
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return {"reused": False, "python_dir": str(py_dir)}

    # ---------------------------------------------------------- 打桩实现

    def _fake_acl(self, path, *args, **kwargs):
        self.acl_calls += 1
        self.order.append("acl")
        if not self.acl_ok:
            raise hi.InstallError("acl_failed", "假 ACL 加固失败")
        return None

    def _fake_register_xml(self, xml_text):
        self.order.append("register")
        self.xmls.append(xml_text)
        if self.register_error is not None:
            raise self.register_error
        if self.register_effect:
            self.task_state = "present"
        return None

    def _fake_delete(self):
        self.delete_calls += 1
        self.task_state = "absent"
        return None

    def _fake_start(self):
        self.start_calls += 1
        if self.start_result:
            self.running = True
        return self.start_result

    def _fake_stop(self):
        self.stop_calls += 1
        self.order.append("stop")
        if self.stop_releases:
            self.running = False
        return self.stop_releases

    def _fake_terminate(self):
        self.terminate_calls += 1
        if self.terminate_result:
            self.running = False
        return self.terminate_result

    def _fake_run_elevated(self, args, **kwargs):
        """假提权: 把载荷交回 hi.main 在同等桩环境里执行一遍(等价于提权子进程)。"""
        self.elevated_calls += 1
        if self.elevated_rc is not None:
            return self.elevated_rc
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, args[-1]])
        return rc, err.getvalue()

    # ---------------------------------------------------------- 便捷动作

    def install(self, **kwargs):
        kwargs.setdefault("source_dir", str(self.src))
        kwargs.setdefault("environ", self.env)
        return hi.install(str(self.root), **kwargs)

    def active_dir(self) -> Path:
        return hi.resolve_active_version(self.root)["version_dir"]

    def add_older_version(self, version="0.8.0", tag="older") -> Path:
        """在 versions/ 下放一个更早的自洽版本目录, 供提交点后清理判据使用。"""
        stage = self.base / f"older-src-{tag}"
        stage.mkdir(exist_ok=True)
        manifest = hi.build_source_manifest(str(self.src))
        for fname in manifest["files"]:
            (stage / fname).write_text(
                (self.src / fname).read_text(encoding="utf-8") + f"# {tag}\n", encoding="utf-8"
            )
        older_manifest = hi.build_source_manifest(str(stage))
        name = hi.version_dir_name(version, older_manifest["digest"])
        data_dir = hi.effective_data_dir(self.root, self.env)
        spec = hi._task_definition(self.root, data_dir)
        files = {n: meta["sha256"] for n, meta in older_manifest["files"].items()}
        now = hi._now_iso()
        with mock.patch.object(hi, "RUNTIME_VERSION", version):
            return hi._deploy_version_dir(
                self.root, stage, files, name, spec,
                now=now, installed_at=now, data_dir=data_dir, task_signature=spec["signature"],
            )

    def install_flat_fixture(self, *, source_dir=None, task_signature=None):
        """测试夹具: 直接落盘旧扁平布局(runtime + 根 version.json), 不调用生产安装实现。

        仅用于需要「尚未 B1 收养的旧扁平安装」作为前置状态的用例(迁移/兼容/卸载夹具);
        生产 install() 本身已不再写这种布局。
        """
        src = Path(source_dir) if source_dir is not None else self.src
        manifest = hi.build_source_manifest(str(src))
        runtime = hi.runtime_dir(self.root)
        runtime.mkdir(parents=True, exist_ok=True)
        for name in manifest["files"]:
            (runtime / name).write_bytes((src / name).read_bytes())
        data_dir = hi.effective_data_dir(self.root, self.env)
        spec = hi._task_definition(self.root, data_dir)
        now = hi._now_iso()
        signature = spec["signature"] if task_signature is None else task_signature
        hi._write_marker(
            self.root, manifest, spec,
            now=now, installed_at=now, data_dir=data_dir, task_signature=signature,
        )
        return self.marker()

    def marker_path(self) -> Path:
        if hi._is_versioned_layout(self.root) and hi.current_path(self.root).exists():
            try:
                return hi.resolve_active_version(self.root)["version_dir"] / hi.VERSION_FILENAME
            except hi.InstallError:
                pass
        return hi.version_path(self.root)

    def marker(self):
        if hi._is_versioned_layout(self.root) and hi.current_path(self.root).exists():
            try:
                return hi.read_active_version_marker(self.root)
            except hi.InstallError:
                pass
        return hi.read_version_marker(self.root)

    def uninstall(self, **kwargs):
        return hi.uninstall(str(self.root), environ=self.env, **kwargs)

    def inspect(self, **kwargs):
        real = hi.build_source_manifest
        with mock.patch.object(hi, "build_source_manifest", side_effect=lambda *a, **k: real(str(self.src))):
            return hi.inspect_install(str(self.root), environ=self.env, **kwargs)

    def bump_source(self, name="host_daemon.py", text="print('daemon v2')\n"):
        (self.src / name).write_text(text, encoding="utf-8")

    def place_data(self):
        for name, filename in (("sessions", "sessions.txt"), ("jobs", "jobs.txt"), ("logs", "logs.txt")):
            sub = self.data / name
            sub.mkdir(parents=True, exist_ok=True)
            (sub / filename).write_text("keep\n", encoding="utf-8")
        (self.data / "other.txt").write_text("keep\n", encoding="utf-8")


class DefaultsAndManifestTest(unittest.TestCase):
    def test_default_install_dir_and_effective_data_dir(self):
        win_env = {"LOCALAPPDATA": r"C:\Users\demo\AppData\Local"}
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.assertEqual(
                hi.default_install_dir(win_env), Path(r"C:\Users\demo\AppData\Local\commands-host")
            )
            self.assertEqual(
                hi.default_install_dir({"LOCALAPPDATA": "", "COMMANDS_HOST_INSTALL_DIR": r"D:\host"}),
                Path(r"D:\host"),
            )
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            with mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(
                    hi.default_install_dir({"XDG_DATA_HOME": str(xdg)}), xdg / "commands-host"
                )
            root = Path(tmp) / "inst"
            self.assertEqual(hi.effective_data_dir(root, {}), root)
            self.assertEqual(
                hi.effective_data_dir(root, {"COMMANDS_HOST_DATA_DIR": str(Path(tmp) / "data")}),
                Path(tmp) / "data",
            )
            self.assertEqual(hi.runtime_dir(root), root / "runtime")
            self.assertEqual(hi.version_path(root), root / "version.json")

    def test_source_manifest_excludes_tests_and_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_source(Path(tmp))
            manifest = hi.build_source_manifest(src)
            self.assertNotIn("test_should_not_copy.py", manifest["files"])
            self.assertNotIn("ignored.py", manifest["files"])
            self.assertEqual(
                sorted(manifest["files"]), ["host_cli.py", "host_daemon.py", "host_protocol.py", "host_service.py"]
            )
            self.assertEqual(manifest["runtime_version"], hi.RUNTIME_VERSION)
            self.assertEqual(manifest["protocol_version"], proto.PROTOCOL_VERSION)
            again = hi.build_source_manifest(src)
            self.assertEqual(manifest["digest"], again["digest"])
            (src / "host_cli.py").write_text("print('changed')\n", encoding="utf-8")
            changed = hi.build_source_manifest(src)
            self.assertNotEqual(manifest["digest"], changed["digest"])

            (src / "host_protocol.py").unlink()
            with self.assertRaises(hi.InstallError) as ctx:
                hi.build_source_manifest(src)
            self.assertEqual(ctx.exception.code, "source_incomplete")

    def test_task_xml_logon_highest_restart_and_signature(self):
        spec = {
            "name": hi.TASK_NAME,
            "user": "DOM\\user",
            "command": r"C:\Python\pythonw.exe",
            "arguments": 'C:\\rt\\host_daemon.py --data-dir "C:\\a&b"',
            "script": r"C:\rt\host_daemon.py",
            "data_dir": r"C:\data",
            "working_dir": r"C:\rt",
            "signature": "sig",
        }
        xml_text = hi.build_task_xml(spec)
        self.assertIn("<LogonTrigger>", xml_text)
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", xml_text)
        self.assertIn("<LogonType>InteractiveToken</LogonType>", xml_text)
        self.assertIn("<RestartOnFailure>", xml_text)
        self.assertIn("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>", xml_text)
        self.assertIn("<Hidden>true</Hidden>", xml_text)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", xml_text)
        self.assertIn("C:\\a&amp;b", xml_text)
        self.assertIn(f"<WorkingDirectory>{hi.runtime_dir(Path('C:\\\\rt'))}</WorkingDirectory>".replace(
            str(hi.runtime_dir(Path("C:\\rt"))), "C:\\rt"), xml_text)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(hi, "bundled_task_python", return_value=r"C:\Python\pythonw.exe"):
                spec_a = hi._task_definition(root, root / "data")
                spec_b = hi._task_definition(root, root / "other-data")
            self.assertNotEqual(spec_a["signature"], spec_b["signature"])
            self.assertEqual(spec_a["working_dir"], str(hi.runtime_dir(root)))
            self.assertTrue(spec_a["arguments"].startswith(hi.subprocess.list2cmdline([spec_a["script"]])))

    def test_interpreter_warning_flags_unstable_paths(self):
        # F3: 易变路径 .venv / uv/python / uv/cache 全部告警(含 Windows 与 POSIX 形态)
        self.assertTrue(hi.interpreter_warning(r"C:\repo\.venv\Scripts\pythonw.exe"))
        self.assertTrue(hi.interpreter_warning("/home/u/.venv/bin/python3"))
        self.assertIn("易被重建", hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\python\cpython-3.13\python.exe"))
        self.assertIn("易被重建", hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\cache\python-3.13\python.exe"))
        # 受保护的绝对路径不告警
        self.assertEqual(hi.interpreter_warning(r"C:\Program Files\Python313\pythonw.exe"), "")
        self.assertEqual(hi.interpreter_warning(""), "")

    def test_interpreter_warning_flags_user_writable(self):
        # F1: 当前用户可写根(只读 env 比较, 不扫描目录)下的解释器告警; 受保护根不告警。
        env = {
            "LOCALAPPDATA": r"C:\Users\u\AppData\Local",
            "APPDATA": r"C:\Users\u\AppData\Roaming",
            "USERPROFILE": r"C:\Users\u",
        }
        writable = hi.interpreter_warning(
            r"C:\Users\u\AppData\Local\Python\pythoncore-3.14\pythonw.exe", env
        )
        self.assertIn("当前用户可写", writable)
        self.assertIn("HighestAvailable", writable)
        self.assertIn("提权执行", writable)
        self.assertEqual(
            hi.interpreter_warning(r"C:\Program Files\Python313\pythonw.exe", env), ""
        )
        # 裸命令名无绝对路径, 不构成可写路径
        self.assertEqual(hi.interpreter_warning("pythonw.exe", env), "")
        # F1 与 F3 叠加: uv 路径既落在可写根又是易变路径, 两条告警并存、互不吞
        both = hi.interpreter_warning(r"C:\Users\u\AppData\Roaming\uv\python\cpython-3.13\python.exe", env)
        self.assertIn("易被重建", both)
        self.assertIn("当前用户可写", both)
        self.assertIn("HighestAvailable", both)
        # 不扫描/枚举: 用户可写根变量为空时同样前缀路径不告警
        self.assertEqual(
            hi.interpreter_warning(r"C:\Users\u\AppData\Local\Python\pythonw.exe", {}), ""
        )
        # F8: HOME 变量 + POSIX 形态路径(用户可写根)也要命中; 显式 elevated_task=True 才输出提权告警
        posix_env = {"HOME": "/home/u"}
        posix_writable = hi.interpreter_warning(
            "/home/u/.local/bin/python3", posix_env, elevated_task=True
        )
        self.assertIn("当前用户可写", posix_writable)
        self.assertIn("HighestAvailable", posix_writable)
        # 受保护的 /usr/bin/python3 不落在 HOME 根下, 不告警
        self.assertEqual(
            hi.interpreter_warning("/usr/bin/python3", posix_env, elevated_task=True), ""
        )

    def test_task_python_returns_absolute_path(self):
        with mock.patch.object(hi, "IS_WINDOWS", True):
            command = hi._task_python()
        _assert_absolute_base_prefix_python(self, command)
        # POSIX 优先 base_prefix/bin/python3, 校验绝对路径与 is_file
        with mock.patch.object(hi, "IS_WINDOWS", False):
            command = hi._task_python()
        self.assertTrue(os.path.isabs(command))
        self.assertTrue(os.path.isfile(command))

    def test_task_python_posix_prefers_base_prefix_bin(self):
        # F2: POSIX 优先 base_prefix/bin/python3(含版本化候选), sys.executable 指向 clone venv 也不取;
        # 全部找不到时才回退 sys.executable。
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            bindir = base / "bin"
            bindir.mkdir(parents=True)
            venv_executable = str(Path(tmp) / ".venv" / "bin" / "python3")

            # 版本化候选 pythonX.Y(如 python3.14)优先命中
            versioned = bindir / f"python{sys.version_info.major}.{sys.version_info.minor}"
            versioned.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                command = hi._task_python()
            self.assertEqual(command, str(versioned))
            self.assertNotEqual(command, venv_executable)

            # 无版本化时取 pythonX(major=3 即 python3), 再退 python3
            versioned.unlink()
            major = bindir / f"python{sys.version_info.major}"
            major.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(hi._task_python(), str(major))
            major.unlink()
            plain = bindir / "python3"
            plain.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                self.assertEqual(hi._task_python(), str(plain))

            # bin 下全无候选: 回退 sys.executable 绝对路径(此处造一个真实存在的文件)
            plain.unlink()
            fallback = Path(tmp) / "fallback-python3"
            fallback.write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", str(fallback)), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                command = hi._task_python()
            self.assertEqual(command, str(fallback))

            # F7: bin 下全无候选且 sys.executable 指向不存在文件 -> 明确抛 interpreter_missing
            missing = Path(tmp) / "gone-python3"
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", str(missing)), \
                    mock.patch.object(hi, "IS_WINDOWS", False):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._task_python()
            self.assertEqual(ctx.exception.code, "interpreter_missing")

    def test_task_definition_command_is_bundled_python(self):
        # 计划 §03 B1: command 从 base_prefix 切到自带 python/pythonw.exe, 并随 build_task_xml 落到 <Command>
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(hi, "IS_WINDOWS", True):
                spec = hi._task_definition(root, root / "data")
            command = str(spec["command"])
            _assert_bundled_task_python(self, root, command)
            self.assertEqual(command, str(root / "python" / "pythonw.exe"))
            self.assertEqual(spec["working_dir"], str(hi.runtime_dir(root)))
            # 任务启动参数保持 [script, "--data-dir", data_dir], 不加 -I(§03 B4)
            self.assertEqual(
                spec["arguments"],
                hi.subprocess.list2cmdline([str(hi.runtime_dir(root) / "host_daemon.py"), "--data-dir", str(root / "data")]),
            )
            xml = hi.build_task_xml(spec)
            expected_command_xml = hi.xml_escape(hi.subprocess.list2cmdline([command]))
            self.assertIn(f"<Command>{expected_command_xml}</Command>", xml)

    def test_task_python_windows_prefers_pythonw_not_venv_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            base.mkdir()
            (base / "pythonw.exe").write_bytes(b"")
            # 模拟从 clone venv 运行: sys.executable 指向 .venv, base_prefix 指向系统 Python
            venv_executable = str(Path(tmp) / ".venv" / "Scripts" / "python.exe")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", True):
                command = hi._task_python()
            self.assertEqual(command, str(base / "pythonw.exe"))
            self.assertNotEqual(command, venv_executable)

            # 无 pythonw.exe 时回退 python.exe, 仍不等于 venv 的 sys.executable
            (base / "pythonw.exe").unlink()
            (base / "python.exe").write_bytes(b"")
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi.sys, "executable", venv_executable), \
                    mock.patch.object(hi, "IS_WINDOWS", True):
                command = hi._task_python()
            self.assertEqual(command, str(base / "python.exe"))
            self.assertNotEqual(command, venv_executable)

            # 两者都不存在: 明确 interpreter_missing
            (base / "python.exe").unlink()
            with mock.patch.object(hi.sys, "base_prefix", str(base)), \
                    mock.patch.object(hi, "IS_WINDOWS", True):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._task_python()
            self.assertEqual(ctx.exception.code, "interpreter_missing")


class InstallFlowTest(InstallFlowBase):
    def test_install_fresh_deploys_via_apply_marker_and_task(self):
        result = self.install()
        launcher_dir = hi.runtime_dir(self.root)
        version_dir = self.active_dir()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_registered"])
        self.assertFalse(result["task_skipped"])
        self.assertEqual(result["daemon_start_attempted"], True)
        self.assertEqual(result["daemon_started"], True)
        self.assertEqual(result["daemon_running"], True)
        self.assertEqual(self.start_calls, 1)
        # 固定启动器目录只放薄启动器, 完整运行时落在活动版本目录
        self.assertEqual(sorted(p.name for p in launcher_dir.iterdir()), [hi.LAUNCHER_FILENAME])
        self.assertEqual(
            sorted(p.name for p in version_dir.glob("*.py")),
            ["host_cli.py", "host_daemon.py", "host_protocol.py", "host_service.py"],
        )
        self.assertEqual((version_dir / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n")
        marker = self.marker()
        self.assertEqual(marker["runtime_version"], hi.RUNTIME_VERSION)
        self.assertEqual(marker["data_dir"], str(self.data))
        self.assertTrue(marker["task_signature"])
        self.assertEqual(len(self.xmls), 1)
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", self.xmls[0])
        # 提权侧顺序: 版本目录 ACL 加固先于任务注册
        self.assertIn("register", self.order)
        self.assertGreater(self.acl_calls, 0)
        # 版本目录 ACL 加固先于任务注册(注册确认后回写 marker 的 ACL 加固可排在 register 之后)
        self.assertLess(self.order.index("acl"), self.order.index("register"))
        # 暂存目录与错误文件都已清理
        leftovers = [p.name for p in hi.versions_dir(self.root).iterdir() if p.name.startswith(hi.STAGE_PREFIX)]
        self.assertEqual(leftovers, [])
        self.assertEqual(list(self.root.glob(".install-error.*")), [])
        # 计划 §03 C1: error/warning/非提权暂存均在 work/ 下, 事务后亦全部清理
        self.assertEqual(list(hi.work_dir(self.root).glob(".install-error.*")), [])
        self.assertEqual(list(hi.work_dir(self.root).glob(".install-warning.*")), [])
        self.assertEqual(list(hi.work_dir(self.root).glob(f"{hi.STAGE_PREFIX}*")), [])

    def test_install_repeat_is_idempotent_no_rewrite_no_uac(self):
        first = self.install()
        marker_before = self.marker()
        stamp_before = marker_before["updated_at"]
        self.acl_calls = 0
        self.xmls.clear()
        self.order.clear()
        self.elevated_calls = 0

        second = self.install()
        self.assertFalse(second["runtime_changed"])
        self.assertFalse(second["task_changed"])
        self.assertFalse(second["task_registered"])
        self.assertFalse(second["daemon_start_attempted"])
        self.assertEqual(self.acl_calls, 0)
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.elevated_calls, 0)
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(self.marker()["updated_at"], stamp_before)
        self.assertEqual(second["previous_version"], first["runtime_version"])

    def test_install_idempotent_starts_stopped_daemon(self):
        self.install()
        self.running = False
        self.start_calls = 0
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["daemon_start_attempted"])
        self.assertTrue(result["daemon_started"])
        self.assertTrue(result["daemon_running"])
        self.assertEqual(self.start_calls, 1)

    def test_install_upgrade_replaces_runtime_keeps_task(self):
        first = self.install()
        installed_at = self.marker()["installed_at"]
        self.bump_source()
        self.xmls.clear()
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertFalse(result["task_changed"])
        self.assertFalse(result["task_registered"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )
        marker = self.marker()
        self.assertEqual(marker["installed_at"], installed_at)
        self.assertEqual(marker["files"]["host_daemon.py"]["sha256"],
                         hi.build_source_manifest(self.src)["files"]["host_daemon.py"]["sha256"])
        self.assertEqual(first["runtime_version"], result["runtime_version"])

    def test_install_version_upgrade_from_older_marker(self):
        with mock.patch.object(hi, "RUNTIME_VERSION", "0.9.0"):
            self.install()
        result = self.install()
        self.assertEqual(result["previous_version"], "0.9.0")
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(self.marker()["runtime_version"], hi.RUNTIME_VERSION)

    def test_install_task_signature_change_reregisters(self):
        # 计划 §03 B1: command 纳入 task_signature, 命令变化触发重注册并回写 marker
        self.install()
        self.xmls.clear()
        with mock.patch.object(hi, "bundled_task_python", return_value=r"C:\other\pythonw.exe"):
            result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["task_registered"])
        self.assertEqual(len(self.xmls), 1)
        marker = self.marker()
        self.assertEqual(marker["task"]["command"], r"C:\other\pythonw.exe")
        self.assertTrue(marker["task_signature"])

    def test_install_refuses_downgrade_and_force_overrides(self):
        with mock.patch.object(hi, "RUNTIME_VERSION", "9.9.9"):
            self.install()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "downgrade_refused")
        self.assertEqual(self.marker()["runtime_version"], "9.9.9")
        forced = self.install(force=True)
        self.assertEqual(forced["previous_version"], "9.9.9")
        self.assertEqual(self.marker()["runtime_version"], hi.RUNTIME_VERSION)

    def test_install_corrupt_or_unversioned_runtime_refused(self):
        runtime = hi.runtime_dir(self.root)
        runtime.mkdir(parents=True)
        (runtime / "keep.py").write_text("keep\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertTrue((runtime / "keep.py").is_file())

        hi.version_path(self.root).write_text("{not json", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")

        hi.version_path(self.root).write_text(
            json.dumps({"schema": 2, "runtime_version": "1.0.0", "protocol_version": 1, "files": {}}),
            encoding="utf-8",
        )
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "unsupported_install_version")

    def test_install_daemon_running_guard_stops_or_blocks(self):
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        # 版本目录事务只由提权侧停旧 daemon 一次; 停不掉即回切指针
        self.assertEqual(self.stop_calls, 1)
        self.assertEqual(self.terminate_calls, 1)
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n"
        )
        self.stop_releases = True
        self.running = True
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["daemon_stopped"])
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_parent_prestop_failure_delegates_stop_to_elevated(self):
        """F1: 非提权父进程停不掉 High IL daemon 时不直接失败, 由提权侧改文件前停掉后安装成功。"""
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = True
        with mock.patch.object(hi, "_try_stop_daemon_for_change", return_value=False):
            result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(result["task_state"], "present")
        # 仅提权侧停过一次; 装完重新拉起
        self.assertEqual(self.stop_calls, 1)
        self.assertTrue(self.running)
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_blocks_foreign_daemon_without_task(self):
        self.running = True
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.stop_calls, 0)

    def test_install_task_absent_daemon_self_heals(self):
        """复现旧版半卸载态(task=absent + runtime=outdated + daemon 在线): 不再自锁, 自愈重装。"""
        self.install()
        self.bump_source()
        self.task_state = "absent"
        self.running = True
        self.terminate_result = True
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_registered"])
        self.assertTrue(result["daemon_stopped"])
        self.assertEqual(self.terminate_calls, 1)
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running)
        self.assertEqual(
            (self.active_dir() / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon v2')\n"
        )

    def test_install_uac_declined_keeps_nothing_for_retry(self):
        self.elevated = False
        self.elevated_rc = (1223, "UAC 提权被取消")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "uac_declined")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertIsNone(self.marker())
        self.elevated_rc = None
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertIsNotNone(self.marker())

    def test_install_payload_carries_hashes_and_xml_to_child(self):
        self.elevated = False
        seen: list[dict] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            self.elevated_calls += 1
            seen.append(hi.decode_payload(args[-1]))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        payload = seen[0]
        self.assertEqual(payload["action"], "install")
        self.assertEqual(payload["root"], str(self.root))
        manifest = hi.build_source_manifest(self.src)
        self.assertEqual(payload["files"], {k: v["sha256"] for k, v in manifest["files"].items()})
        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", payload["xml"])
        self.assertTrue(host_state.is_within_root(str(self.root), payload["staged_dir"]))
        # F13: Windows 下始终置 stop_daemon, 由提权侧自行探测(防 UAC 窗口内任务被拉起)
        self.assertTrue(payload["stop_daemon"])
        self.assertEqual(payload["layout"], "versioned")
        self.assertTrue(payload["version_name"])
        self.assertEqual(payload["previous_name"], "")
        spec = hi._task_definition(self.root, self.data)
        self.assertEqual(payload["task_signature"], spec["signature"])
        expected_task = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        self.assertEqual(set(payload["task"]), set(expected_task))
        self.assertEqual(payload["task"], expected_task)

    def test_install_payload_stop_daemon_flag_when_daemon_running(self):
        """F8: 升级时 daemon 在线 -> 载荷 stop_daemon=true 且 task_exists 如实传递。"""
        self.install()
        self.bump_source()
        self.running = True
        self.stop_releases = True
        self.elevated = False
        seen: list[dict] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            self.elevated_calls += 1
            seen.append(hi.decode_payload(args[-1]))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["stop_daemon"])
        self.assertTrue(seen[0]["task_exists"])

    def test_install_elevated_uses_bootstrap_python_fallback(self):
        # 计划 §03 B2: 首装自带运行时尚未落地, 提权子进程回退当前 sys.executable 绝对路径(不再猜 base_prefix)
        self.elevated = False
        seen: list[list[str]] = []
        real_main = hi.main

        def _spy(args, **kwargs):
            seen.append(list(args))
            with contextlib.redirect_stderr(io.StringIO()):
                rc = real_main([hi.ELEVATED_APPLY_FLAG, args[-1]])
            return rc, ""

        with mock.patch.object(hi, "_run_elevated", side_effect=_spy):
            self.install()
        self.assertEqual(len(seen), 1)
        self.assertEqual(os.path.normcase(seen[0][0]), os.path.normcase(os.path.abspath(sys.executable)))
        self.assertTrue(os.path.isabs(seen[0][0]))

    def test_install_elevated_timeout_reports_and_not_registered(self):
        self.elevated = False
        self.elevated_rc = (124, "提权命令等待超时")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "elevate_failed")
        self.assertIsNone(self.marker())

    def test_install_task_query_failure_stops_install(self):
        self.task_state = "unknown"
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.elevated_calls, 0)

    def test_install_task_absent_after_register_raises(self):
        self.register_effect = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertIsNone(self.marker())
        versions = [p for p in hi.versions_dir(self.root).iterdir() if hi._VERSION_DIR_RE.fullmatch(p.name)]
        self.assertEqual(len(versions), 1)
        marker = hi._parse_version_marker(versions[0] / hi.VERSION_FILENAME)
        self.assertEqual(marker["task_signature"], "")

    def test_install_register_failure_propagates_and_marker_unwritten(self):
        self.register_error = hi.InstallError("task_register_failed", "schtasks 拒绝")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertIsNone(self.marker())

    def test_install_marker_update_accepts_unknown_after_register(self):
        """注册后任务状态 unknown 仍按旧契约回写 task 定义与签名。"""
        def _register_unknown(xml_text):
            self.order.append("register")
            self.xmls.append(xml_text)
            self.task_state = "unknown"

        with mock.patch.object(hi, "_register_task_xml", side_effect=_register_unknown):
            result = self.install()
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["task_registered"])
        spec = hi._task_definition(self.root, self.data)
        marker = self.marker()
        expected_task = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        self.assertEqual(set(marker["task"]), set(expected_task))
        self.assertEqual(marker["task"], expected_task)
        self.assertEqual(marker["task_signature"], spec["signature"])

    def test_install_marker_update_failure_rolls_back_and_restarts_old_daemon(self):
        """注册确认后回写 marker 失败: 事务回切指针并重启旧 daemon, 旧 marker 不变。"""
        self.install()
        old_name = hi.read_current(self.root)
        old_marker = self.marker()
        self.start_calls = 0
        self.bump_source()
        with mock.patch.object(hi, "bundled_task_python", return_value=r"C:\other\pythonw.exe"):
            with mock.patch.object(
                hi, "_update_version_marker_task",
                side_effect=hi.InstallError("marker_write_failed", "假回写失败"),
            ):
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(self.marker()["task_signature"], old_marker["task_signature"])
        self.assertEqual(self.marker()["task"], old_marker["task"])
        # 计划 §03 C-4 顺序铁律: d 先启新 daemon 并健康检查, e 回写 marker 失败后才进回滚再拉起旧 daemon 一次,
        # 故 start_calls 为 2(d 启新 1 次 + 回滚恢复 1 次), 旧 current 与旧 task_signature 保持不变。
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)

    def test_update_version_marker_task_missing_marker_raises_corrupt_install(self):
        self.install()
        name = hi.read_current(self.root)
        (hi.version_dir(self.root, name) / hi.VERSION_FILENAME).unlink()
        spec = hi._task_definition(self.root, self.data)
        with self.assertRaises(hi.InstallError) as ctx:
            hi._update_version_marker_task(self.root, name, spec, spec["signature"])
        self.assertEqual(ctx.exception.code, "corrupt_install")

    def test_update_version_marker_task_write_or_acl_failure_raises_marker_write_failed(self):
        self.install()
        name = hi.read_current(self.root)
        spec = hi._task_definition(self.root, self.data)
        with mock.patch.object(hi.host_state, "atomic_write_json", side_effect=OSError("disk full")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._update_version_marker_task(self.root, name, spec, spec["signature"])
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        with mock.patch.object(hi, "_apply_protected_acl", side_effect=hi.InstallError("acl_failed", "假失败")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._update_version_marker_task(self.root, name, spec, spec["signature"])
        self.assertEqual(ctx.exception.code, "marker_write_failed")

    def test_deploy_reuse_normalizes_marker_task_and_signature(self):
        """同名自洽版本目录复用时, 对齐上次失败遗留 marker 的 task/task_signature。"""
        self.install()
        name = hi.read_current(self.root)
        target = hi.version_dir(self.root, name)
        marker = hi.read_active_version_marker(self.root)
        marker["task"]["command"] = r"C:\stale\pythonw.exe"
        marker["task_signature"] = ""
        hi.host_state.atomic_write_json(target / hi.VERSION_FILENAME, marker)
        stage = self.base / "reuse-stage"
        stage.mkdir()
        manifest = hi.build_source_manifest(self.src)
        for fname in manifest["files"]:
            (stage / fname).write_bytes((self.src / fname).read_bytes())
        files = {fname: meta["sha256"] for fname, meta in manifest["files"].items()}
        spec = hi._task_definition(self.root, self.data)
        now = hi._now_iso()
        result = hi._deploy_version_dir(
            self.root, stage, files, name, spec,
            now=now, installed_at=now, data_dir=self.data, task_signature=spec["signature"],
        )
        self.assertEqual(result, target)
        updated = hi.read_active_version_marker(self.root)
        expected_task = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        self.assertEqual(set(updated["task"]), set(expected_task))
        self.assertEqual(updated["task"], expected_task)
        self.assertEqual(updated["task_signature"], spec["signature"])
        self.assertEqual(updated["installed_at"], marker["installed_at"])

    def test_update_version_marker_task_rejects_links_and_guard_failure(self):
        """回写入口链接/身份守卫: versions/目标版本目录/marker 为链接或固定句柄复核失败均 unsafe_path。"""
        self.install()
        name = hi.read_current(self.root)
        versions = hi.versions_dir(self.root)
        target = hi.version_dir(self.root, name)
        marker_path = target / hi.VERSION_FILENAME
        before = marker_path.read_text(encoding="utf-8")
        spec = hi._task_definition(self.root, self.data)
        for label, link_path in (("versions", versions), ("target", target), ("marker", marker_path)):
            with self.subTest(case=label), \
                    mock.patch.object(
                        hi, "_is_link_or_junction",
                        side_effect=lambda p, link_path=link_path: Path(p) == link_path,
                    ):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._update_version_marker_task(self.root, name, spec, "sig")
                self.assertEqual(ctx.exception.code, "unsafe_path")
                self.assertEqual(marker_path.read_text(encoding="utf-8"), before)
        with mock.patch.object(
            hi, "_pinned_versions_guard",
            side_effect=hi.InstallError("unsafe_path", "假固定句柄复核失败"),
        ):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._update_version_marker_task(self.root, name, spec, "sig")
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(marker_path.read_text(encoding="utf-8"), before)

    def test_install_non_windows_skips_task(self):
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertTrue(result["task_skipped"])
        self.assertEqual(result["task_skip_reason"], "unsupported_os")
        self.assertFalse(result["task_registered"])
        self.assertFalse(result["daemon_start_attempted"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.start_calls, 0)
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        # 计划 §03 D / legacy-migrate: POSIX 虽不注册任务(task_changed=False), marker 仍落目标 spec 的 task_signature
        with mock.patch.object(hi, "IS_WINDOWS", False):
            expected_sig = hi._task_definition(self.root, self.data)["signature"]
        self.assertEqual(self.marker()["task_signature"], expected_sig)

    def test_install_posix_home_python_no_elevation_warning(self):
        # F6 + 计划 §03 B3: POSIX 计划任务被跳过(task_skipped), elevated_task=False;
        # 自带 bin/python3 落在 HOME 下也不得误报 HighestAvailable 提权; 非自带 HOME/pyenv 路径
        # 在 elevated_task=False 下同样不误报, 但 elevated_task=True 时门禁仍正常告警。
        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.dict(self.env, {"HOME": str(self.base)}):
            result = self.install()
        self.assertTrue(result["task_skipped"])
        warning = result["interpreter_warning"]
        self.assertNotIn("HighestAvailable", warning)
        self.assertNotIn("提权执行", warning)
        self.assertNotIn("当前用户可写", warning)
        self.assertEqual(warning, "")
        self.assertNotIn("HighestAvailable", hi.interpreter_warning(
            "/home/u/.local/bin/python3", {"HOME": "/home/u"}, elevated_task=False
        ))
        # 同一路径在真实提权任务面(elevated_task=True)下仍会告警, 证明门禁而非判定逻辑被关掉
        self.assertIn("当前用户可写", hi.interpreter_warning(
            "/home/u/.local/bin/python3", {"HOME": "/home/u"}, elevated_task=True
        ))

    def test_install_lock_timeout_maps_error(self):
        with mock.patch.object(hi.host_state, "FileLock", _FailingLock):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "lock_timeout")

    def test_install_acl_failure_keeps_old_runtime_and_skips_task(self):
        """F16: 加固失败必须落在切换指针之前 —— 旧活动版本原样、不注册任务、标记不变。"""
        self.install()
        marker_before = self.marker()
        old_dir = self.active_dir()
        self.bump_source()
        self.acl_ok = False
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual(
            (old_dir / "host_daemon.py").read_text(encoding="utf-8"), "print('daemon')\n"
        )
        self.assertEqual(self.active_dir(), old_dir)
        self.assertEqual(self.xmls, [], "加固失败时不得注册最高权限任务")
        self.assertEqual(self.marker(), marker_before, "加固失败不得改写版本标识")
        leftovers = [p.name for p in hi.versions_dir(self.root).iterdir() if p.name.startswith(hi.STAGE_PREFIX)]
        self.assertEqual(leftovers, [])


class UninstallFlowTest(InstallFlowBase):
    def test_uninstall_removes_task_runtime_preserves_data(self):
        self.install()
        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(result["data_state"], "preserved")
        self.assertEqual(result["task_state"], "absent")
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())
        again = self.uninstall()
        self.assertFalse(again["task_removed"])
        self.assertFalse(again["runtime_removed"])

    def test_uninstall_keeps_lock_file(self):
        self.install()
        # 计划 §03 C1: 锁路径改走 install_lock_path(root) = <root>/work/.install.lock
        lock_file = hi.install_lock_path(self.root)
        self.assertEqual(lock_file, hi.work_dir(self.root) / hi.LOCK_FILENAME)
        self.assertFalse((self.root / hi.LOCK_FILENAME).exists(), "锁不再直接落在 <root> 根")
        self.uninstall()
        self.assertTrue(lock_file.exists(), "卸载不得删除 work/ 内安装锁文件(会破坏并发互斥)")

    def test_uninstall_purge_data_only_known_subdirs(self):
        self.install()
        self.place_data()
        result = self.uninstall(purge_data=True)
        self.assertEqual(result["data_state"], "purged")
        self.assertEqual(len(result["purged_dirs"]), 3)
        for name in ("sessions", "jobs", "logs"):
            self.assertFalse((self.data / name).exists(), name)
        self.assertTrue((self.data / "other.txt").is_file())

    def test_uninstall_purge_refused_outside_data_dir(self):
        self.install()
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        outside = self.base / "outside-data"
        (outside / "sessions").mkdir(parents=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(outside)}, purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")
        self.assertTrue((outside / "sessions").is_dir())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    def test_uninstall_daemon_guard_stops_or_blocks(self):
        self.install()
        self.running = True
        self.stop_releases = False
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.stop_releases = True
        result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())

    def test_uninstall_blocks_foreign_daemon(self):
        self.install()
        self.delete_calls = 0
        self.task_state = "absent"
        self.running = True
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    def test_uninstall_task_query_failure_stops_uninstall(self):
        self.install()
        self.task_state = "unknown"
        with self.assertRaises(hi.InstallError) as ctx:
            self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertEqual(self.delete_calls, 0)

    def test_uninstall_non_windows_skips_task(self):
        self.install()
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.uninstall()
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())

    def test_uninstall_rename_locked_rolls_back_and_restarts_daemon(self):
        """删 runtime 遇 WinError 32(文件被占): 提交点之前失败 -> 回滚 + 恢复任务运行态, 无半卸载态。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        marker_before = self.marker()
        starts_before = self.start_calls
        self.running = True
        self.stop_releases = True
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == runtime:
                raise _winerror_oserror(32, "另一个程序正在使用此文件, 进程无法访问")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_locked):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("删除失败", str(ctx.exception))
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running, "回滚后应恢复任务运行态")
        self.assertEqual(self.start_calls, starts_before + 1)
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_task_delete_failure_rolls_back_runtime_and_marker(self):
        self.install()
        runtime = hi.runtime_dir(self.root)
        marker_before = self.marker()
        with mock.patch.object(hi, "_delete_task", side_effect=hi.InstallError("task_delete_failed", "schtasks 拒绝")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "present")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_delete_task_still_present_rolls_back(self):
        self.install()
        with mock.patch.object(hi, "_delete_task", return_value=None):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertTrue(self.marker_path().is_file())
        self.assertEqual(self.task_state, "present")

    def test_uninstall_locked_trash_cleanup_deferred_to_reboot(self):
        self.install()
        runtime = hi.runtime_dir(self.root)
        deferred_paths: list[str] = []
        real_remove = os.remove

        def _remove(path):
            if ".runtime.uninstalling." in str(path):
                raise _winerror_oserror(32, "文件仍被占用")
            return real_remove(path)

        def _schedule(path):
            deferred_paths.append(str(path))
            return True

        with mock.patch.object(hi.os, "remove", side_effect=_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", side_effect=_schedule):
            result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(runtime.exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue(result["cleanup_deferred"])
        self.assertEqual(result["cleanup_residual"], [])
        self.assertTrue(deferred_paths)

    def test_uninstall_cleanup_residual_reported_without_half_state(self):
        self.install()
        runtime = hi.runtime_dir(self.root)
        real_remove = os.remove

        def _remove(path):
            if ".runtime.uninstalling." in str(path):
                raise _winerror_oserror(32, "文件仍被占用")
            return real_remove(path)

        with mock.patch.object(hi.os, "remove", side_effect=_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False):
            result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(runtime.exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertEqual(result["cleanup_deferred"], [])
        self.assertTrue(result["cleanup_residual"])

    def test_uninstall_task_absent_daemon_self_heals(self):
        """复现旧版半卸载态(task=absent + runtime/marker 仍在 + daemon 在线): 卸载不再被守卫挡住。"""
        self.install()
        self.task_state = "absent"
        self.running = True
        self.terminate_result = True
        result = self.uninstall()
        self.assertFalse(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertFalse(self.running)
        self.assertEqual(self.terminate_calls, 1)
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())

    def test_uninstall_sweeps_stale_uninstalling_trash(self):
        """F15: 全部 4 类 uninstalling 前缀(含 .current./.versions.)的陈旧退役物均被清扫无残留。"""
        self.install()
        # F30: 硬编码四类前缀字面量, 不依赖实现自身 _uninstall_trash_prefixes() 作 oracle
        stales = []
        for name in (
            ".runtime.uninstalling.old.1", ".current.uninstalling.old.1",
            ".versions.uninstalling.old.1", ".version.json.uninstalling.old.1",
        ):
            stale = self.root / name
            stale.mkdir()
            (stale / "leftover.py").write_text("old\n", encoding="utf-8")
            stales.append(stale)
        result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        for stale in stales:
            self.assertFalse(stale.exists(), f"陈旧退役物残留: {stale}")
        self.assertEqual([p.name for p in self.root.iterdir() if ".uninstalling." in p.name], [])

    def test_uninstall_apply_stops_daemon_restarted_during_uac(self):
        """UAC 等待窗口内任务被重新拉起: 提权侧改文件前再停一次(含 /End 失效回退定点结束)。"""
        self.install()
        self.running = True
        self.stop_releases = False
        self.terminate_result = True
        self.order.clear()
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "stop_daemon": True,
            "daemon_was_running": True,
        }
        real_rename = os.rename

        def _rename(src, dst, *args, **kwargs):
            self.order.append("rename")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_rename):
            result = hi.apply_payload(payload)
        self.assertTrue(result["task_removed"])
        self.assertFalse(self.running)
        self.assertEqual(self.terminate_calls, 1)
        # F17: 停 daemon 必须发生在退役 rename 之前
        self.assertIn("stop", self.order)
        self.assertIn("rename", self.order)
        self.assertLess(self.order.index("stop"), self.order.index("rename"))
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.assertEqual(self.task_state, "absent")

    def test_uninstall_parent_prestop_failure_delegates_stop_to_elevated(self):
        """F1: 非提权父进程停不掉 High IL daemon 时不直接失败, 由提权侧改文件前停掉后卸载成功。"""
        self.install()
        self.running = True
        self.stop_releases = True
        with mock.patch.object(hi, "_try_stop_daemon_for_change", return_value=False):
            result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertEqual(self.stop_calls, 1)
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())

    def test_uninstall_delete_task_error_but_absent_commits(self):
        """F2: 删除命令报错但复核任务已 absent -> 按已删提交(不回滚出半卸载态)。"""
        self.install()
        runtime = hi.runtime_dir(self.root)

        def _delete_then_raise():
            self.delete_calls += 1
            self.task_state = "absent"
            raise hi.InstallError("task_delete_failed", "schtasks 返回非 0 但任务已不存在")

        err = io.StringIO()
        with mock.patch.object(hi, "_delete_task", side_effect=_delete_then_raise), \
                contextlib.redirect_stderr(err):
            result = self.uninstall()
        self.assertTrue(result["task_removed"])
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(runtime.exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertIn("[WARN]", err.getvalue())

    def test_uninstall_delete_task_error_unknown_rolls_back(self):
        """F2: 删除报错且复核状态 unknown 不得当已删提交 -> 回滚运行时/标识。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        marker_before = self.marker()

        def _delete_then_unknown():
            self.delete_calls += 1
            self.task_state = "unknown"
            raise hi.InstallError("task_delete_failed", "schtasks 删除报错")

        with mock.patch.object(hi, "_delete_task", side_effect=_delete_then_unknown):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "unknown")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_delete_task_unknown_without_error_rolls_back(self):
        """F2: 删除未报错但复核 unknown(查询失败) -> 回滚并报 task_query_failed。"""
        self.install()
        runtime = hi.runtime_dir(self.root)

        def _delete_then_unknown():
            self.delete_calls += 1
            self.task_state = "unknown"

        with mock.patch.object(hi, "_delete_task", side_effect=_delete_then_unknown):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(self.marker_path().is_file())
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_marker_rename_failure_rolls_back_runtime(self):
        """F11: 运行时已退役后活动版本目录 rename 失败 -> 回滚运行时/指针, 保持已安装态完整。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        versions = hi.versions_dir(self.root)
        marker_before = self.marker()
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == versions:
                raise _winerror_oserror(32, "版本目录被占用")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_locked):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(versions.is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertEqual(self.marker(), marker_before)
        self.assertEqual(self.task_state, "present")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_apply_uninstall_rejects_symlink_before_stopping_daemon(self):
        """F5: 运行时是符号链接/联接时先拒(unsafe_path), 不先把 daemon 停掉再失败。"""
        self.install()
        self.running = True
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_marker": True,
            "stop_daemon": True,
            "daemon_was_running": True,
        }
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertEqual(self.stop_calls, 0)
        self.assertTrue(self.running)
        self.assertEqual(self.task_state, "present")

    def test_apply_uninstall_sweep_runs_before_renames(self):
        """F3: 陈旧退役物清理发生在本次 rename 之前, 不会重复处理本次刚生成的退役物。"""
        self.install()
        stale = self.root / ".runtime.uninstalling.old.1"
        stale.mkdir()
        (stale / "leftover.py").write_text("old\n", encoding="utf-8")
        order: list[str] = []
        real_discard = hi._discard_committed_path

        def _spy(path):
            order.append(Path(path).name)
            return real_discard(path)

        with mock.patch.object(hi, "_discard_committed_path", side_effect=_spy):
            result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertFalse(stale.exists())
        # 计划 §03 C-45: 卸载由提权侧一并退役受保护 python/ 与 python.json, 规范退役集为
        # runtime/current/versions/python/python.json(5 个现存项) + 陈旧退役物 = 6
        self.assertEqual(len(order), 6)
        self.assertEqual(order[0], stale.name)
        self.assertEqual(len(set(order[1:])), 5)

    def test_uninstall_locked_rejects_symlink_before_stopping_daemon(self):
        """F12: 父进程侧符号链接/联接检查先于停 daemon, 不留下「daemon 被停掉后失败」的中间态。"""
        self.install()
        self.running = True
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertEqual(self.stop_calls, 0)
        self.assertTrue(self.running)
        self.assertEqual(self.task_state, "present")

    def test_apply_uninstall_rollback_restarts_daemon_stopped_by_elevated(self):
        """F14: 父进程快照未运行但提权侧在 UAC 窗口停掉了 daemon, 回滚必须恢复任务运行态。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        self.running = True
        self.stop_releases = True
        starts_before = self.start_calls
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == runtime:
                raise _winerror_oserror(32, "占用")
            return real_rename(src, dst, *args, **kwargs)

        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_marker": True,
            "stop_daemon": True,
            "daemon_was_running": False,
        }
        with mock.patch.object(hi.os, "rename", side_effect=_locked):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertTrue(runtime.is_dir())
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running, "回滚应恢复提权侧停掉的 daemon")
        self.assertEqual(self.start_calls, starts_before + 1)

    def test_uninstall_rollback_failure_warns_and_keeps_original_error(self):
        """F16: 回滚自身 rename 也失败时只打 [WARN] 并保留原错误, 不吞成别的异常。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        versions = hi.versions_dir(self.root)
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == versions or ".runtime.uninstalling." in Path(src).name:
                raise _winerror_oserror(32, "占用")
            return real_rename(src, dst, *args, **kwargs)

        err = io.StringIO()
        with mock.patch.object(hi.os, "rename", side_effect=_locked), contextlib.redirect_stderr(err):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("卸载回滚不完整", err.getvalue())
        self.assertFalse(runtime.exists())
        leftovers = [p.name for p in self.root.iterdir() if ".runtime.uninstalling." in p.name]
        self.assertEqual(len(leftovers), 1)

    def test_uninstall_rollback_start_failure_does_not_mask_original_error(self):
        """F16: 回滚里 _start_task 抛错被吞, 原 remove_failed 仍正常传播。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        self.running = True
        self.stop_releases = True
        real_rename = os.rename

        def _locked(src, dst, *args, **kwargs):
            if Path(src) == runtime:
                raise _winerror_oserror(32, "占用")
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch.object(hi.os, "rename", side_effect=_locked), \
                mock.patch.object(hi, "_start_task", side_effect=RuntimeError("schtasks 启动失败")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertTrue(runtime.is_dir())


class UninstallWithoutRootTest(InstallFlowBase):
    """F18: 安装根被手工删掉时仍要核查/删除计划任务, 不能合成 absent 留孤儿任务。"""

    def setUp(self):
        super().setUp()
        self.assertFalse(self.root.exists())

    def test_uninstall_without_root_deletes_orphan_task(self):
        self.task_state = "present"
        result = self.uninstall()
        self.assertTrue(result["root_missing"])
        self.assertTrue(result["task_removed"])
        self.assertEqual(result["task_state"], "absent")
        self.assertEqual(self.delete_calls, 1)
        self.assertFalse(result["runtime_removed"])
        self.assertFalse(result["marker_removed"])
        # F18/F21: 增量契约四字段在「安装根缺失」分支的默认值固定, CLI 抑制 current/versions 增量行
        self.assertFalse(result["current_removed"])
        self.assertFalse(result["versions_removed"])
        self.assertIsNone(result["active_version"])
        self.assertEqual(result["versions_kept"], [])
        rc, out = _run_cli_uninstall(self.root, self.data)
        self.assertEqual(rc, 0)
        self.assertNotIn("current=", out)
        self.assertNotIn("versions=", out)

    def test_uninstall_without_root_marks_unknown_instead_of_absent(self):
        self.task_state = "unknown"
        result = self.uninstall()
        self.assertEqual(result["task_state"], "unknown")
        self.assertFalse(result["task_removed"])
        self.assertEqual(self.delete_calls, 0)
        self.assertIn("状态未能确认", result["task_note"])

        rc, out = _run_cli_uninstall(self.root, self.data)
        self.assertIn("task=CommandsHostForward unknown", out)
        self.assertIn("[WARN]", out)
        self.assertIn("安装目录不存在", out)
        self.assertEqual(rc, 0)

    def test_uninstall_without_root_delete_failure_raises(self):
        self.task_state = "present"

        def _stuck():
            self.delete_calls += 1
            return None  # 任务删不掉, 复核仍 present

        with mock.patch.object(hi, "_delete_task", side_effect=_stuck):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_delete_failed")

    def test_uninstall_without_root_purge_refused_outside_data_dir(self):
        outside = self.base / "outside-data"
        (outside / "sessions").mkdir(parents=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(outside)}, purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")
        self.assertTrue((outside / "sessions").is_dir())

        result = hi.uninstall(str(self.root), environ={}, purge_data=True)  # 数据目录就是安装根本身 → 无事可做
        self.assertEqual(result["data_state"], "missing")
        self.assertEqual(result["purged_dirs"], [])

    def test_uninstall_without_root_non_windows(self):
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.uninstall()
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_removed"])
        self.assertEqual(self.delete_calls, 0)


class InspectTest(InstallFlowBase):
    def test_inspect_install_states(self):
        fresh = self.inspect()
        self.assertFalse(fresh["installed"])
        self.assertEqual(fresh["runtime_state"], "missing")
        self.assertEqual(fresh["task_state"], "absent")
        self.assertFalse(fresh["task_current"])

        self.install()
        current = self.inspect()
        self.assertTrue(current["installed"])
        self.assertEqual(current["runtime_state"], "current")
        self.assertTrue(current["runtime_current"])
        self.assertEqual(current["version"], hi.RUNTIME_VERSION)
        self.assertEqual(current["task_state"], "present")
        self.assertTrue(current["task_current"])
        # 计划 §03 B1: 新任务 marker 记录自带解释器路径, status 展示与任务匹配口径同步切换
        self.assertEqual(current["task_command"], hi.bundled_task_python(self.root))
        _assert_bundled_task_python(self, self.root, current["task_command"])
        self.assertTrue(current["task_python_exists"])
        self.assertTrue(current["task_python_matches"])

        self.bump_source()
        outdated = self.inspect()
        self.assertEqual(outdated["runtime_state"], "outdated")
        self.assertFalse(outdated["runtime_current"])

        self.task_state = "unknown"
        unknown = self.inspect()
        self.assertEqual(unknown["task_state"], "unknown")
        self.assertFalse(unknown["task_current"])

    def test_inspect_signature_pinned_to_recorded_task_interpreter(self):
        # 回归 26-12-22-2142: 安装用解释器 A 注册任务, 换解释器 B 运行 status 不得误报签名不一致。
        installed_python = self.base / "pyA" / "pythonw.exe"
        other_python = self.base / "pyB" / "pythonw.exe"
        for exe in (installed_python, other_python):
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text("stub\n", encoding="utf-8")
        # 计划 §03 B1: 命令口径改为 bundled_task_python(root); 签名复核仍固定按 marker 记录的 command
        with mock.patch.object(hi, "bundled_task_python", return_value=str(installed_python)):
            self.install()
            same = self.inspect()
        with mock.patch.object(hi, "bundled_task_python", return_value=str(other_python)):
            other = self.inspect()
        self.assertEqual(same["task_command"], str(installed_python))
        self.assertTrue(same["task_signature_matches"])
        self.assertTrue(same["task_current"])
        self.assertTrue(other["task_python_exists"])
        self.assertFalse(other["task_python_matches"])
        self.assertTrue(other["task_signature_matches"])
        self.assertTrue(other["task_current"])

    def test_inspect_signature_still_flags_non_interpreter_drift(self):
        self.install()
        with mock.patch.dict(self.env, {"COMMANDS_HOST_DATA_DIR": str(self.base / "other-data")}):
            info = self.inspect()
        self.assertFalse(info["task_signature_matches"])
        self.assertFalse(info["task_current"])

    def test_inspect_flags_missing_task_interpreter(self):
        self.install()
        marker = self.marker()
        marker["task"]["command"] = str(self.base / "gone" / "pythonw.exe")
        hi.host_state.atomic_write_json(self.marker_path(), marker)
        info = self.inspect()
        self.assertFalse(info["task_python_exists"])
        self.assertFalse(info["task_python_matches"])

    def test_inspect_bare_command_matches_when_task_python_raises(self):
        # F4: 旧任务裸命令名靠 PATH; 即使 _task_python() 抛 InstallError(绝对路径侧不可用),
        # 裸名匹配这一侧仍须独立判 task_python_matches=True, 不连累旧任务。
        self.install()
        marker = self.marker()
        marker["task"]["command"] = hi._resolve_python()  # Windows 桩下为 "pythonw.exe"
        hi.host_state.atomic_write_json(self.marker_path(), marker)
        with mock.patch.object(hi, "_task_python", side_effect=hi.InstallError("interpreter_missing", "gone")):
            info = self.inspect()
        self.assertEqual(info["task_command"], hi._resolve_python())
        self.assertTrue(info["task_python_matches"])

    def test_inspect_corrupt_runtime(self):
        hi.runtime_dir(self.root).mkdir(parents=True)
        info = self.inspect(check_task=False)
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIsNotNone(info["error"])
        self.assertFalse(info["installed"])


class RealAclTest(unittest.TestCase):
    """F23: 真跑 ctypes 加固路径, 再用 GetNamedSecurityInfoW 读回校验(非 Windows 跳过)。

    两档:
     - 必跑档: 用「owner 指向当前用户」的产品同构 SDDL 真跑 _harden_tree_acl, 验证 SDDL 解析、
       owner 设置、PROTECTED_DACL 切断父目录继承、递归覆盖子项、BUILTIN\\Users 只剩读+执行。
       其中「加固后新建文件」的 owner 取自令牌而非目录继承: 提权会话下允许是 Administrators。
     - 提权档: 只有当前会话已提权时才跑产品原样 SDDL, 断言 owner 变成 S-1-5-32-544(Administrators)。
    """

    WRITE_MASK = 0x2 | 0x4 | 0x10 | 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000
    BUILTIN_USERS = "S-1-5-32-545"
    EVERYONE = "S-1-1-0"
    ADMINISTRATORS = "S-1-5-32-544"
    FULL_CONTROL = 0x1F01FF

    def setUp(self):
        if not hi.IS_WINDOWS:
            self.skipTest("ACL 加固仅 Windows 有实现")
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.me = _current_user_sid()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self._restore(self.base)

    def _restore(self, root: Path):
        """把树恢复成当前用户完全控制, 让 TemporaryDirectory 能删掉(否则加固后自己也改不动)。"""
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            for name in filenames:
                self._restore_one(Path(dirpath) / name, is_dir=False)
            for name in dirnames:
                self._restore_one(Path(dirpath) / name, is_dir=True)
        self._restore_one(root, is_dir=True)

    def _restore_one(self, path: Path, *, is_dir: bool):
        flags = "OICI" if is_dir else ""
        try:
            hi._apply_protected_acl(path, f"O:{self.me}G:SYD:P(A;{flags};FA;;;{self.me})")
        except (hi.InstallError, OSError):
            pass

    def _assert_no_write_for(self, aces, sid, where="-"):
        for ace_type, _flags, mask, ace_sid in aces:
            if ace_type == 0 and ace_sid == sid:
                self.assertEqual(mask & self.WRITE_MASK, 0, f"{where}: {sid} 仍带写权限 {hex(mask)}")

    def _assert_sid_absent(self, aces, sid, where="-"):
        found = [hex(mask) for _t, _f, mask, ace_sid in aces if ace_sid == sid]
        self.assertEqual(found, [], f"{where}: 不应出现 {sid} 的 ACE(继承未被切断)")

    def test_harden_runtime_acl_really_applies_protected_admin_only_acl(self):
        parent = self.base / "parent"
        parent.mkdir()
        # 父目录留一条 Everyone 可继承写权限: 加固过的子项必须切断它
        hi._apply_protected_acl(parent, f"O:{self.me}G:SYD:P(A;OICI;FA;;;{self.me})(A;OICI;0x2;;;WD)")
        tree = parent / "runtime"
        tree.mkdir()
        (tree / "host_daemon.py").write_text("print(1)\n", encoding="utf-8")
        sub = tree / "__pycache__"
        sub.mkdir()
        (sub / "cached.py").write_text("x\n", encoding="utf-8")

        sddl = (
            f"O:{self.me}G:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{self.me})(A;OICI;GRGX;;;BU)"
        )
        _pre_owner, pre_aces = _read_acl(sub)
        self.assertTrue(
            any(sid == self.EVERYONE for _t, _f, _m, sid in pre_aces),
            f"前置条件: 加固前子目录应继承父目录的 Everyone 写权限, 实际 {pre_aces}",
        )
        with mock.patch.object(hi, "_RUNTIME_ACL_SDDL", sddl):
            try:
                hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
            except hi.InstallError as exc:
                self.skipTest(f"当前会话无权设置 owner/DACL: {exc}")

        owner, aces = _read_acl(tree)
        self.assertEqual(owner, self.me)
        self._assert_no_write_for(aces, self.BUILTIN_USERS, "runtime")
        self._assert_sid_absent(aces, self.EVERYONE, "runtime")
        self.assertTrue(
            any(sid == self.me and mask & self.FULL_CONTROL for _t, _f, mask, sid in aces),
            f"owner 应保留完全控制: {aces}",
        )
        for path in (tree / "host_daemon.py", sub, sub / "cached.py"):
            child_owner, child_aces = _read_acl(path)
            self.assertEqual(child_owner, self.me, path)
            self._assert_no_write_for(child_aces, self.BUILTIN_USERS, str(path))
            self._assert_sid_absent(child_aces, self.EVERYONE, str(path))

        # 部署顺序是「先加固目录, 再写文件」: 加固后新建的文件也必须只读继承, 不带 Everyone 写
        # 注意 owner 不随目录继承: 新建对象的默认 owner 取自令牌, 提权会话(High IL)下是 Administrators
        expected_late_owner = self.ADMINISTRATORS if hi._is_elevated() else self.me
        late = tree / "written_after_harden.py"
        late.write_text("print(2)\n", encoding="utf-8")
        late_owner, late_aces = _read_acl(late)
        self.assertEqual(late_owner, expected_late_owner)
        self._assert_no_write_for(late_aces, self.BUILTIN_USERS, "written_after_harden.py")
        self._assert_sid_absent(late_aces, self.EVERYONE, "written_after_harden.py")

    def test_harden_runtime_acl_sets_administrators_owner_when_elevated(self):
        if not hi._is_elevated():
            self.skipTest("需要提权会话才能把 owner 设为 Administrators")
        tree = self.base / "runtime-real"
        tree.mkdir()
        (tree / "host_daemon.py").write_text("print(1)\n", encoding="utf-8")
        hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
        owner, aces = _read_acl(tree)
        self.assertEqual(owner, self.ADMINISTRATORS)
        self._assert_no_write_for(aces, self.BUILTIN_USERS, "runtime-real")
        file_owner, file_aces = _read_acl(tree / "host_daemon.py")
        self.assertEqual(file_owner, self.ADMINISTRATORS)
        self._assert_no_write_for(file_aces, self.BUILTIN_USERS, "host_daemon.py")


class FilesystemGuardTest(unittest.TestCase):
    """删除守卫与独占写/错误文件原语(原 _deploy_runtime 死路径用例已随死代码退役)。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "install"
        self.root.mkdir()

    def test_remove_tree_under_rejects_symlink_and_escape(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("keep\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._remove_tree_under(self.root, outside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((outside / "secret.txt").is_file())

        inside = self.root / "data"
        inside.mkdir()
        (inside / "file.txt").write_text("x\n", encoding="utf-8")

        # 符号链接/联接拒绝分支: 用桩覆盖(不依赖本机建链接的权限)
        with mock.patch.object(hi.Path, "is_symlink", return_value=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, inside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((inside / "file.txt").is_file())
        with mock.patch.object(hi.Path, "is_junction", return_value=True, create=True):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, inside)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((inside / "file.txt").is_file())

        # 有权限时额外跑一遍真实目录符号链接(无权限则跳过该子断言, 上面的桩已覆盖分支)
        link = self.root / "link"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            link = None
        if link is not None:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._remove_tree_under(self.root, link)
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertTrue((outside / "secret.txt").is_file())
            self.assertTrue(link.exists())

        hi._remove_tree_under(self.root, inside)
        self.assertFalse(inside.exists())

    def test_write_file_exclusive_refuses_existing_target(self):
        target = self.base / "victim.txt"
        target.write_text("victim", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._write_file_exclusive(target, b"attack")
        self.assertEqual(ctx.exception.code, "stage_conflict")
        self.assertEqual(target.read_text(encoding="utf-8"), "victim")

        fresh = self.base / "fresh.bin"
        hi._write_file_exclusive(fresh, b"payload")
        self.assertEqual(fresh.read_bytes(), b"payload")
        with self.assertRaises(hi.InstallError):
            hi._write_file_exclusive(fresh, b"again")
        self.assertEqual(fresh.read_bytes(), b"payload")

    def test_write_error_file_never_overwrites(self):
        victim = self.base / "victim.json"
        victim.write_text("victim", encoding="utf-8")
        hi._write_error_file({"error_path": str(victim)}, "acl_failed", "boom")
        self.assertEqual(victim.read_text(encoding="utf-8"), "victim", "占位的错误文件不得被提权写入覆盖")

        target = self.base / "err.json"
        hi._write_error_file({"error_path": str(target)}, "acl_failed", "boom")
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data, {"code": "acl_failed", "message": "boom"})
        hi._write_error_file({"error_path": str(target)}, "other", "again")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["code"], "acl_failed")
        hi._write_error_file({}, "x", "y")
        hi._write_error_file({"error_path": ""}, "x", "y")


class PayloadAndApplyTest(InstallFlowBase):
    def test_payload_roundtrip_and_rejects_garbage(self):
        payload = {"schema": hi.PAYLOAD_SCHEMA, "action": "install", "root": str(self.root), "files": {}}
        token = hi.encode_payload(payload)
        self.assertEqual(hi.decode_payload(token), payload)
        cases = {
            "not base64": "!!!not-base64!!!",
            "empty": "",
            "oversize": "A" * (hi.MAX_PAYLOAD_CHARS + 8),
        }
        for name, raw in cases.items():
            with self.assertRaises(hi.InstallError, msg=name) as ctx:
                hi.decode_payload(raw)
            self.assertEqual(ctx.exception.code, "bad_payload")
        bad_schema = hi.encode_payload(dict(payload, schema=99))
        with self.assertRaises(hi.InstallError):
            hi.decode_payload(bad_schema)
        bad_action = hi.encode_payload(dict(payload, action="format"))
        with self.assertRaises(hi.InstallError) as ctx:
            hi.decode_payload(bad_action)
        self.assertEqual(ctx.exception.code, "bad_payload")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(dict(payload, action="format"))
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_apply_install_validates_payload_paths(self):
        self.root.mkdir(parents=True, exist_ok=True)
        outside_stage = self.base / "outside-stage"
        outside_stage.mkdir()
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(outside_stage),
            "xml": "",
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertFalse(hi.runtime_dir(self.root).exists())

        bad_name = dict(base_payload, staged_dir=str(self.root), files={"../evil.py": "0" * 64})
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(bad_name)
        self.assertEqual(ctx.exception.code, "bad_payload")

        missing_root = dict(base_payload, root=str(self.base / "no-such-root"))
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(missing_root)
        self.assertEqual(ctx.exception.code, "bad_payload")

    def test_apply_install_hardens_acl_before_register(self):
        self.install()
        self.assertIn("register", self.order)
        self.assertGreater(self.acl_calls, 0)
        self.assertLess(self.order.index("acl"), self.order.index("register"))
        runtime = hi.runtime_dir(self.root)
        self.assertTrue(runtime.is_dir())

        # ACL 加固失败必须 fail-closed: 不注册最高权限任务
        second = self.base / "second"
        second.mkdir()
        self.acl_ok = False
        self.order.clear()
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.install(str(second), source_dir=str(self.src), environ=self.env)
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertEqual(self.xmls, [])
        self.assertFalse(hi.current_path(second).exists())

    def test_apply_install_rejects_missing_layout(self):
        """旧扁平安装载荷分支已退役: 缺少或非法 layout 的安装载荷一律 bad_payload 且不动磁盘。"""
        self.root.mkdir(parents=True, exist_ok=True)
        stage = self.base / "legacy-stage"
        stage.mkdir()
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(stage),
            "xml": "",
        }
        before = sorted(p.name for p in self.root.iterdir())
        cases = [None, "flat", 123]
        for layout in cases:
            payload = dict(base_payload)
            if layout is not None:
                payload["layout"] = layout
            with self.subTest(layout=layout):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(payload)
                self.assertEqual(ctx.exception.code, "bad_payload")
                self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    def test_apply_uninstall_validates_purge_targets(self):
        """F10: 非法 purge 载荷在任何文件/任务改动之前就报 bad_payload。"""
        self.install()
        runtime = hi.runtime_dir(self.root)
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["../escape"],
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertTrue(hi.versions_dir(self.root).is_dir())
        self.assertEqual(self.task_state, "present")
        self.assertEqual(self.delete_calls, 0)

        no_data_dir = dict(payload, purge_targets=[], data_dir="")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(no_data_dir)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertTrue(runtime.is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertTrue(hi.versions_dir(self.root).is_dir())

    def test_apply_uninstall_purge_failure_after_commit_annotates(self):
        """F18: 提交点之后 purge 失败: 保留原错误码并标注仅数据清理未完成, 规范路径保持已移除。"""
        self.install()
        self.place_data()
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["sessions"],
            "stop_daemon": False,
        }
        with mock.patch.object(
            hi, "_remove_tree_under", side_effect=hi.InstallError("remove_failed", "删除失败 sessions")
        ):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("仅数据清理未完成", str(ctx.exception))
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.assertEqual(self.task_state, "absent")
        self.assertTrue((self.data / "sessions").is_dir())

    def test_main_reports_usage_and_errors(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(hi.main([]), 2)
        self.assertIn("用法", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, "!!!bad!!!"])
        self.assertEqual(rc, 1)
        self.assertIn("bad_payload", err.getvalue())

    def test_main_writes_error_file(self):
        self.root.mkdir(parents=True, exist_ok=True)
        error_path = self.root / "err.json"
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(self.root),
            "files": {"host_daemon.py": "0" * 64},
            "staged_dir": str(self.root),
            "version_name": "1.0.0-00000000",
            "previous_name": "",
            "xml": "",
            "error_path": str(error_path),
            "python_base_prefix": str(Path(sys.base_prefix).resolve()),
        }
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = hi.main([hi.ELEVATED_APPLY_FLAG, hi.encode_payload(payload)])
        self.assertEqual(rc, 1)
        data = json.loads(error_path.read_text(encoding="utf-8"))
        self.assertEqual(data["code"], "copy_read_failed")


class LowLevelTest(unittest.TestCase):
    def test_task_state_mapping(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        cases = {
            (0, "TaskName  CommandsHostForward"): "present",
            (1, "ERROR: The system cannot find the file specified."): "absent",
            (1, "错误: 找不到文件"): "absent",
            (1, "ERROR: Access is denied."): "unknown",
            (127, "找不到可信的 schtasks.exe"): "unknown",
        }
        for (rc, out), expected in cases.items():
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                    mock.patch.object(hi, "_run_schtasks", return_value=(rc, out)):
                self.assertEqual(hi._task_state(), expected, out)
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertEqual(hi._task_state(), "unsupported")

    def test_start_stop_and_query_failure(self):
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(0, "")) as run:
            self.assertTrue(hi._start_task())
            self.assertTrue(hi._stop_task())
        self.assertEqual(
            [c.args[0] for c in run.call_args_list],
            [["/Run", "/TN", hi.TASK_NAME], ["/End", "/TN", hi.TASK_NAME]],
        )
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertFalse(hi._start_task())
            self.assertFalse(hi._stop_task())

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_task_state", return_value="unknown"):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._require_task_state("安装")
            self.assertEqual(ctx.exception.code, "task_query_failed")

        with mock.patch.object(hi, "_wait_daemon_stopped", return_value=True) as wait, \
                mock.patch.object(hi, "_stop_task") as stop, \
                mock.patch.object(hi, "_terminate_daemon_process") as terminate:
            self.assertIsNone(hi._stop_daemon_for_change(True))
            stop.assert_called_once_with()
            wait.assert_called_once_with()
            self.assertFalse(terminate.called)
        # 任务缺失(旧半卸载残留): 不拒装/拒卸, 改经管道 PID 定点结束 daemon
        with mock.patch.object(hi, "_wait_daemon_stopped", return_value=True) as wait, \
                mock.patch.object(hi, "_stop_task") as stop, \
                mock.patch.object(hi, "_terminate_daemon_process", return_value=True) as terminate:
            self.assertIsNone(hi._stop_daemon_for_change(False))
            self.assertFalse(stop.called)
            terminate.assert_called_once_with()
            wait.assert_called_once_with()
        # /End 未释放互斥体: 回退到定点结束
        with mock.patch.object(hi, "_wait_daemon_stopped", side_effect=[False, True]) as wait, \
                mock.patch.object(hi, "_stop_task") as stop, \
                mock.patch.object(hi, "_terminate_daemon_process", return_value=True) as terminate:
            self.assertIsNone(hi._stop_daemon_for_change(True))
            stop.assert_called_once_with()
            terminate.assert_called_once_with()
        # 仍停不掉: 明确 daemon_running
        with mock.patch.object(hi, "_wait_daemon_stopped", return_value=False), \
                mock.patch.object(hi, "_terminate_daemon_process", return_value=False):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._stop_daemon_for_change(False)
            self.assertEqual(ctx.exception.code, "daemon_running")

    def test_delete_task_paths(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        tail = ["/Delete", "/TN", hi.TASK_NAME, "/F"]
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(0, "")) as run:
            self.assertIsNone(hi._delete_task())
            run.assert_called_once_with(tail)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=None), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "schtasks_missing")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "task_delete_failed")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")), \
                mock.patch.object(hi, "_run_elevated", return_value=(0, "")) as elev:
            self.assertIsNone(hi._delete_task())
            elev.assert_called_once_with([exe, *tail])
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "denied")), \
                mock.patch.object(hi, "_run_elevated", return_value=(1223, "cancel")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._delete_task()
            self.assertEqual(ctx.exception.code, "uac_declined")

    def test_register_task_xml_protected_temp_file(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        seen: dict = {}

        def _harden(path):
            seen["path"] = Path(path)
            seen["content_at_harden"] = Path(path).read_text(encoding="utf-16")

        def _run(args):
            path = Path(args[-2])
            seen["exists_at_schtasks"] = path.is_file()
            seen["xml"] = path.read_text(encoding="utf-16")
            return 0, ""

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_harden_task_xml_file", side_effect=_harden), \
                mock.patch.object(hi, "_run_schtasks", side_effect=_run):
            hi._register_task_xml("<Task/>")
        # 先加固(此时内容还是空) -> 再写入 -> 再交给 schtasks
        self.assertEqual(seen["content_at_harden"], "")
        self.assertTrue(seen["exists_at_schtasks"])
        self.assertEqual(seen["xml"], "<Task/>")
        self.assertFalse(seen["path"].exists(), "任务 XML 临时文件应使用后删除")

    def test_register_task_xml_error_codes(self):
        exe = r"C:\Windows\System32\schtasks.exe"
        base_patches = [
            mock.patch.object(hi, "IS_WINDOWS", True),
            mock.patch.object(hi, "_schtasks_exe", return_value=exe),
            mock.patch.object(hi, "_harden_task_xml_file"),
        ]
        with contextlib.ExitStack() as stack:
            for patch in base_patches:
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(hi, "_is_elevated", return_value=True))
            stack.enter_context(mock.patch.object(hi, "_run_schtasks", return_value=(0, "")))
            hi._register_task_xml("<Task/>")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1223, "")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "uac_declined")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(124, "timeout")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "task_register_timeout")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_run_schtasks", return_value=(1, "bad xml")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "task_register_failed")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=exe), \
                mock.patch.object(hi, "_harden_task_xml_file"), \
                mock.patch.object(hi, "_is_elevated", return_value=False), \
                mock.patch.object(hi, "_run_elevated", return_value=(1223, "cancel")) as elev:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._register_task_xml("<Task/>")
            self.assertEqual(ctx.exception.code, "uac_declined")
            self.assertTrue(elev.called)

    def test_wait_child_terminates_on_timeout(self):
        class _Api:
            def __init__(self, waits, code=0):
                self.waits = list(waits)
                self.code = code
                self.terminated = []
                self.waited = []

            def wait(self, handle, ms):
                self.waited.append(ms)
                return self.waits.pop(0)

            def terminate(self, handle, code):
                self.terminated.append(code)
                return True

            def exit_code(self, handle):
                return self.code

        api = _Api([hi._WAIT_TIMEOUT, 0])
        rc, detail = hi._wait_child(object(), 0.5, api)
        self.assertEqual(rc, 124)
        self.assertEqual(api.terminated, [1])
        self.assertIn("超时", detail)

        api = _Api([0], code=7)
        self.assertEqual(hi._wait_child(object(), 0.5, api), (7, ""))

        api = _Api([0], code=None)
        rc, detail = hi._wait_child(object(), 0.5, api)
        self.assertEqual(rc, 127)
        self.assertIn("GetExitCodeProcess", detail)

    def test_harden_tree_acl_platform_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(hi, "IS_WINDOWS", False):
                hi._harden_tree_acl(Path(tmp) / "missing", hi._RUNTIME_ACL_SDDL)
            with mock.patch.object(hi, "IS_WINDOWS", True):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(Path(tmp) / "missing", hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "acl_failed")

    def test_rename_with_retry_busy_then_success(self):
        """F6: 占用类 WinError(32) 重试期间若 daemon 在跑则再停一次, 随后 rename 成功。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            dst = base / "dst"
            real_rename = os.rename
            calls = {"n": 0}

            def _flaky(a, b):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise _winerror_oserror(32, "另一个程序正在使用此文件")
                return real_rename(a, b)

            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.2), \
                    mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01), \
                    mock.patch.object(hi, "_daemon_running", return_value=True), \
                    mock.patch.object(hi, "_stop_daemon_for_change") as stop, \
                    mock.patch.object(hi.os, "rename", side_effect=_flaky):
                hi._rename_with_retry(src, dst, task_exists=True)
            self.assertTrue(dst.is_dir())
            self.assertEqual(calls["n"], 2)
            stop.assert_called_once_with(True)

    def test_rename_with_retry_non_busy_error_raises_immediately(self):
        """F6: 非占用类 WinError(2) 不重试直接抛出。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 5.0), \
                    mock.patch.object(hi.os, "rename", side_effect=_winerror_oserror(2, "找不到")) as rename:
                with self.assertRaises(OSError):
                    hi._rename_with_retry(src, base / "dst")
            self.assertEqual(rename.call_count, 1)

    def test_rename_with_retry_timeout_raises(self):
        """F6: 持续占用到超时后抛出 OSError(由调用方映射 remove_failed)。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.03), \
                    mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01), \
                    mock.patch.object(hi, "_daemon_running", return_value=False), \
                    mock.patch.object(hi.os, "rename", side_effect=_winerror_oserror(32, "占用")) as rename:
                with self.assertRaises(OSError):
                    hi._rename_with_retry(src, base / "dst")
            self.assertGreaterEqual(rename.call_count, 2)

    def test_pipe_pid_and_terminate_guards(self):
        """F9: 平台/空 PID/无管道时守卫返回 None/False, 不发起系统调用。"""
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertIsNone(hi._daemon_pipe_pid())
            self.assertFalse(hi._terminate_pid(1234))
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.assertFalse(hi._terminate_pid(0))
        with mock.patch.object(hi, "_daemon_pipe_pid", return_value=None):
            self.assertFalse(hi._terminate_daemon_process())
        with mock.patch.object(hi, "_daemon_pipe_pid", return_value=4321), \
                mock.patch.object(hi, "_terminate_pid", return_value=True) as terminate:
            self.assertTrue(hi._terminate_daemon_process())
        terminate.assert_called_once_with(4321)

    def test_rename_with_retry_swallows_stop_error_and_retries(self):
        """F20: 重试期间 _stop_daemon_for_change 抛错被吞, 不中断重试(后续成功即返回)。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            src.mkdir()
            dst = base / "dst"
            real_rename = os.rename
            calls = {"n": 0}

            def _flaky(a, b):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise _winerror_oserror(32, "占用")
                return real_rename(a, b)

            with mock.patch.object(hi, "STOP_WAIT_SECONDS", 0.2), \
                    mock.patch.object(hi, "STOP_POLL_SECONDS", 0.01), \
                    mock.patch.object(hi, "_daemon_running", return_value=True), \
                    mock.patch.object(
                        hi, "_stop_daemon_for_change",
                        side_effect=hi.InstallError("daemon_running", "停不掉"),
                    ), \
                    mock.patch.object(hi.os, "rename", side_effect=_flaky):
                hi._rename_with_retry(src, dst, task_exists=False)
            self.assertTrue(dst.is_dir())
            self.assertEqual(calls["n"], 2)

    def test_daemon_pipe_pid_image_and_failure_paths(self):
        """F15: 管道反查 PID 的镜像名拒绝与各 WinAPI 失败分支(防误杀)。"""

        def _k32(*, create=101, getpid=1, openproc=202, query=1, image=r"C:\Python\pythonw.exe"):
            k = type("K32", (), {})()
            closed: list = []
            k.CloseHandle = _FakeFunc(lambda h: closed.append(h) or 1)
            k.CreateFileW = _FakeFunc(lambda *a: create)

            def _getpid(handle, ptr):
                if getpid:
                    ptr._obj.value = 4321
                return getpid

            k.GetNamedPipeServerProcessId = _FakeFunc(_getpid)
            k.OpenProcess = _FakeFunc(lambda *a: openproc)

            def _query(proc, flags, buf, size_ptr):
                if query:
                    buf.value = image
                return query

            k.QueryFullProcessImageNameW = _FakeFunc(_query)
            k._closed = closed
            return k

        good = _k32()
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=good):
            self.assertEqual(hi._daemon_pipe_pid(), 4321)
        self.assertEqual(good._closed, [101, 202])

        other = _k32(image=r"C:\Windows\System32\notepad.exe")
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=other):
            self.assertIsNone(hi._daemon_pipe_pid())

        for kwargs in ({"create": 0}, {"getpid": 0}, {"openproc": 0}, {"query": 0}):
            fake = _k32(**kwargs)
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi.ctypes, "WinDLL", return_value=fake):
                self.assertIsNone(hi._daemon_pipe_pid(), kwargs)

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", side_effect=OSError("no dll")):
            self.assertIsNone(hi._daemon_pipe_pid())

    def test_terminate_pid_failure_wait_timeout_and_success(self):
        """F15: _terminate_pid 的 OpenProcess 失败/Wait 超时/成功/异常分支与句柄关闭。"""

        def _k32(*, openproc=1, wait_rc=0):
            k = type("K32", (), {})()
            calls = {"closed": [], "terminated": []}
            k.OpenProcess = _FakeFunc(lambda *a: openproc)
            k.TerminateProcess = _FakeFunc(lambda h, code: calls["terminated"].append((h, code)) or 1)
            k.WaitForSingleObject = _FakeFunc(lambda h, ms: wait_rc)
            k.CloseHandle = _FakeFunc(lambda h: calls["closed"].append(h) or 1)
            k._calls = calls
            return k

        with mock.patch.object(hi, "IS_WINDOWS", True):
            k = _k32(openproc=0)
            with mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
                self.assertFalse(hi._terminate_pid(4321))
            self.assertEqual(k._calls["closed"], [])
            self.assertEqual(k._calls["terminated"], [])

            k = _k32(openproc=5, wait_rc=0x102)
            with mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
                self.assertFalse(hi._terminate_pid(4321, timeout=0.01))
            self.assertEqual(k._calls["closed"], [5])
            self.assertEqual(len(k._calls["terminated"]), 1)

            k = _k32(openproc=5, wait_rc=0)
            with mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
                self.assertTrue(hi._terminate_pid(4321))
            self.assertEqual(k._calls["closed"], [5])

            with mock.patch.object(hi.ctypes, "WinDLL", side_effect=OSError("no dll")):
                self.assertFalse(hi._terminate_pid(4321))

    def test_schedule_delete_on_reboot_branches(self):
        """F19: 非 Windows 返回 False; Windows 调用 MoveFileExW(path, None, 0x4) 并映射返回值/异常。"""
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertFalse(hi._schedule_delete_on_reboot(Path("C:/x")))

        calls: list = []
        k = type("K32", (), {})()
        k.MoveFileExW = _FakeFunc(lambda a, b, c: calls.append((a, b, c)) or 1)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=k):
            self.assertTrue(hi._schedule_delete_on_reboot(Path("C:/x/y")))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], os.fspath(Path("C:/x/y")))
        self.assertIsNone(calls[0][1])
        self.assertEqual(calls[0][2], 0x4)

        k0 = type("K32", (), {})()
        k0.MoveFileExW = _FakeFunc(lambda a, b, c: 0)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", return_value=k0):
            self.assertFalse(hi._schedule_delete_on_reboot(Path("C:/x/y")))

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.ctypes, "WinDLL", side_effect=OSError("no dll")):
            self.assertFalse(hi._schedule_delete_on_reboot(Path("C:/x/y")))


class CliTest(InstallFlowBase):
    def setUp(self):
        super().setUp()
        self.env_patch = mock.patch.dict(os.environ, {"COMMANDS_HOST_DATA_DIR": str(self.data)}, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def test_cli_install_uninstall_status_output(self):
        rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn("runtime=updated", out)
        self.assertIn(f"version={hi.RUNTIME_VERSION}", out)
        self.assertIn(f"task={hi.TASK_NAME} registered", out)
        self.assertIn("daemon=started", out)

        self.start_calls = 0
        rc, out = self.run_capture(cli.cmd_install, str(self.root), force=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=unchanged", out)
        self.assertIn(f"task={hi.TASK_NAME} unchanged", out)
        self.assertIn("daemon=running", out)
        self.assertEqual(self.start_calls, 0)

        with mock.patch.object(hi, "install", side_effect=hi.InstallError("uac_declined", "cancel")):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.install", out)
        self.assertIn("uac_declined", out)

        self.running = False
        self.place_data()
        rc, out = self.run_capture(cli.cmd_uninstall, str(self.root), purge_data=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=removed", out)
        self.assertIn(f"task={hi.TASK_NAME} removed", out)
        self.assertIn("data=preserved", out)
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

        with mock.patch.object(hi, "uninstall", side_effect=hi.InstallError("daemon_running", "busy")):
            rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.uninstall", out)
        self.assertIn("daemon_running", out)

        status_resp = {
            "ok": True, "code": "ok", "status": "ok", "protocol_version": 1,
            "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "data_dir": str(self.data), "job_max_seconds": 7200,
            "queue": {"concurrency": 1, "running": ["AAAA-BBBB"], "queued": []},
            "active_jobs": [{}], "jobs_total": 1, "sessions_active": 1,
        }
        info = {
            "install_root": str(self.root), "data_dir": str(self.data),
            "installed": True, "version": hi.RUNTIME_VERSION,
            "source_version": hi.RUNTIME_VERSION, "runtime_state": "current",
            "task_state": "present", "task_current": True, "error": None,
        }
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn(f"installed=yes version={hi.RUNTIME_VERSION}", out)
        self.assertIn("runtime=current", out)
        self.assertIn("task=present", out)
        self.assertIn("pipe=", out)
        self.assertIn("state=online", out)
        self.assertIn("daemon=online protocol=1", out)
        self.assertIn(f"runtime_version={hi.RUNTIME_VERSION}", out)
        self.assertIn("running=AAAA-BBBB", out)
        self.assertIn("concurrency=1", out)

        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "pipe_unavailable", "message": "无法连接",
                }):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertIn("installed=yes", out)
        self.assertIn("state=offline", out)
        self.assertIn("[STOP] host.status", out)
        self.assertIn("host.install", out)

    def test_cli_install_start_failure_warn(self):
        self.start_result = False
        # 本用例只验「启动失败」错误口径; 计划 §03 B3 下把自带解释器 ACL 核验钉为通过,
        # 避免用户可写根产生与启动失败无关的 [WARN](见独立告警用例)。
        with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        # 版本目录事务把启新失败视为提交点前失败: 回切指针并报 daemon_start_failed
        self.assertEqual(rc, 1, out)
        self.assertIn("[STOP] host.install", out)
        self.assertIn("daemon_start_failed", out)
        self.assertNotIn("计划任务解释器位于易被重建/清理的路径", out)
        self.assertNotIn("当前用户可写", out)

        # 无变更且未尝试启动时不得谎报「启动失败」(非 Windows 降级即无启动尝试)
        with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True), \
                mock.patch.object(hi, "IS_WINDOWS", False):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("daemon=offline", out)
        self.assertNotIn("立即启动失败", out)
        self.assertIn("本次未尝试启动", out)

    def test_cli_install_user_writable_interpreter_warn(self):
        # F9 + 计划 §03 B3 / C-4 c: 自带解释器路径落在用户可写根且 ACL 未核验通过时不再「带告警放行安装」,
        # c 步双验证失败即抛 acl_harden_failed 且不注册新任务; 只读 inspect 仍输出完整 interpreter_warning。
        local = str(self.base)
        with mock.patch.dict(self.env, {"LOCALAPPDATA": local}), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
            self.assertEqual(ctx.exception.code, "acl_harden_failed")
            self.assertEqual(self.xmls, [])
            info = self.inspect()
        self.assertFalse(info["acl_verified"])
        self.assertFalse(info["installed"])
        # 第一次失败安装的回滚尽力拉起 daemon(桩置 running=True), 复位后再验 CLI fail-closed 输出
        self.running = False
        with mock.patch.dict(os.environ, {**self.env, "LOCALAPPDATA": local}, clear=False), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False):
            rc, out = self.run_capture(cli.cmd_install, str(self.root))
        self.assertEqual(rc, 1, out)
        self.assertIn("[STOP] host.install", out)
        self.assertIn("acl_harden_failed", out)
        # 同上: CLI 失败安装回滚拉起桩 daemon, 切到独立 unstable_root 安装前复位
        self.running = False

        # 非 ACL 类告警(解释器位于 uv/python 等易变路径)不受 acl_verified=True 吞掉,
        # 仍从 install() 的 interpreter_warning 一路输出到 CLI [WARN], 不制造假成功
        unstable_root = Path(str(self.base)) / "uv" / "python" / "cpython-warn" / "install"
        result = hi.install(str(unstable_root), source_dir=str(self.src), environ=self.env)
        self.assertIn("易被重建", result["interpreter_warning"])
        self.assertNotIn("当前用户可写", result["interpreter_warning"])
        self.assertTrue(result["acl_verified"])
        with mock.patch.dict(os.environ, dict(self.env), clear=False):
            rc, out = self.run_capture(cli.cmd_install, str(unstable_root))
        self.assertEqual(rc, 0, out)
        self.assertIn("[WARN]", out)
        self.assertIn("易被重建", out)

    def test_cli_status_hints_missing_task_interpreter(self):
        info = {
            "install_root": str(self.root), "data_dir": str(self.data),
            "installed": True, "version": hi.RUNTIME_VERSION,
            "source_version": hi.RUNTIME_VERSION, "runtime_state": "current",
            "task_state": "present", "task_current": False,
            "task_command": r"C:\gone\pythonw.exe", "task_python_exists": False,
            "error": None,
        }
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "code": "ok", "queue": {}}):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertEqual(rc, 0, out)
        self.assertIn("解释器已不存在", out)
        self.assertIn("host.install", out)

        info["task_python_exists"] = True
        with mock.patch.object(cli, "_install_info", return_value=info), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "code": "ok", "queue": {}}):
            rc, out = self.run_capture(cli.cmd_status)
        self.assertIn("计划任务签名与当前安装不一致", out)

    def test_cli_install_info_fallback(self):
        with mock.patch.object(hi, "inspect_install", side_effect=RuntimeError("boom")):
            info = cli._install_info(str(self.root))
        self.assertFalse(info["installed"])
        self.assertEqual(info["runtime_state"], "unknown")
        self.assertIn("boom", info["error"])

    def test_cli_parser_install_uninstall_status(self):
        with mock.patch.object(cli, "cmd_install", return_value=0) as install_cmd:
            self.assertEqual(cli.main(["install", "--install-dir", "D:\\host", "--force"]), 0)
            install_cmd.assert_called_once_with("D:\\host", force=True)
        with mock.patch.object(cli, "cmd_uninstall", return_value=0) as uninstall_cmd:
            self.assertEqual(cli.main(["uninstall", "--purge-data"]), 0)
            uninstall_cmd.assert_called_once_with(None, purge_data=True)
        with mock.patch.object(cli, "cmd_status", return_value=0) as status_cmd:
            self.assertEqual(cli.main(["status", "--install-dir", "D:\\host"]), 0)
            status_cmd.assert_called_once_with("D:\\host")


class ServiceStatusTest(InstallFlowBase):
    def test_service_status_reports_runtime_version(self):
        repo = self.base / "repo"
        (repo / ".commands").mkdir(parents=True)
        service = hs.HostService(self.data, job_max_seconds=60)
        self.addCleanup(service.close)
        token = service.sessions.ensure_session(repo, "sess-s5")["token"]
        resp = service.handle(HostControlRequest(op="status", token=token))
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["runtime_version"], hi.RUNTIME_VERSION)
        self.assertEqual(resp["runtime_version"], proto.RUNTIME_VERSION)


class LegacyContractTest(InstallFlowBase):
    """退役委托后仍须保留的旧扁平布局兼容契约(根 version.json 收口留待 contract-cleanup)。"""

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def test_install_no_scan_and_no_legacy_names(self):
        env = {
            "COMMANDS_HOST_INSTALL_DIR": str(self.root),
            "COMMANDS_HOST_DATA_DIR": str(self.data),
        }
        self.assertEqual(hi._resolve_root(None, env), self.root)
        self.assertEqual(hi._resolve_root(str(self.base / "explicit"), env), self.base / "explicit")
        for filename in ("host_install.py", "host_cli.py"):
            text = (SCRIPTS_DIR / filename).read_text(encoding="utf-8")
            for token in ("doubao-host", "DOUBAO_HOST", "DoubaoHost"):
                self.assertNotIn(token, text)

    def test_install_result_carries_backup_residual(self):
        self.install()
        older = self.add_older_version()
        self.bump_source("host_daemon.py", "print('daemon v3')\n")
        real_remove = hi._remove_tree_under

        def _flaky_remove(base, target):
            if Path(target) == older:
                raise hi.InstallError("remove_failed", "假占用")
            return real_remove(base, target)

        with mock.patch.object(hi, "_remove_tree_under", side_effect=_flaky_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False):
            result = self.install()
        self.assertTrue(result["runtime_backup_residual"])
        self.assertIn(older.name, result["runtime_backup_residual"][0])

    def test_install_backup_residual_warns_on_stderr(self):
        self.install()
        older = self.add_older_version()
        self.bump_source("host_daemon.py", "print('daemon v5')\n")
        real_remove = hi._remove_tree_under

        def _flaky_remove(base, target):
            if Path(target) == older:
                raise hi.InstallError("remove_failed", "假占用")
            return real_remove(base, target)

        err = io.StringIO()
        with mock.patch.object(hi, "_remove_tree_under", side_effect=_flaky_remove), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False), \
                contextlib.redirect_stderr(err):
            result = self.install()
        residual = result["runtime_backup_residual"][0]
        self.assertIn(older.name, residual)
        self.assertIn("[WARN]", err.getvalue())
        self.assertIn(residual, err.getvalue())

    def test_write_warning_file_and_read_warning_file(self):
        victim = self.base / "warning-occupied.json"
        victim.write_text("占位", encoding="utf-8")
        hi._write_warning_file({"warning_path": str(victim)}, ["x"])
        self.assertEqual(victim.read_text(encoding="utf-8"), "占位")

        path = self.base / "warning.json"
        hi._write_warning_file({"warning_path": str(path)}, ["a", "b"])
        self.assertEqual(hi._read_warning_file({"warning_path": str(path)}), ["a", "b"])

        bad = self.base / "bad-warning.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(hi._read_warning_file({"warning_path": str(bad)}), [])
        nonlist = self.base / "nonlist-warning.json"
        nonlist.write_text(json.dumps({"warnings": "abc"}), encoding="utf-8")
        self.assertEqual(hi._read_warning_file({"warning_path": str(nonlist)}), [])
        self.assertEqual(hi._read_warning_file({}), [])

    def test_cli_uninstall_delegated_output_passthrough(self):
        self.install()
        delegated = {
            "delegated": True,
            "delegate_output": "  install_root=runtime-root runtime=removed marker=removed\n",
        }
        with mock.patch.object(hi, "uninstall", return_value=delegated):
            rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 0)
        self.assertIn("install_root=runtime-root", out)
        self.assertNotIn("marker=absent", out)

    def test_cli_uninstall_delegated_empty_output_falls_back(self):
        base = {
            "delegated": True,
            "install_root": str(self.root),
            "runtime_dir": str(hi.runtime_dir(self.root)),
            "data_dir": str(self.data),
            "runtime_removed": True,
            "marker_removed": True,
            "task_name": hi.TASK_NAME,
            "task_state": "absent",
            "task_removed": True,
            "data_state": "preserved",
            "purged_dirs": [],
        }
        for output in ("", None, "  \n  "):
            with self.subTest(output=output):
                with mock.patch.object(hi, "uninstall", return_value=dict(base, delegate_output=output)):
                    rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
                self.assertEqual(rc, 0, out)
                self.assertIn(f"install_root={self.root}", out)
                self.assertIn("marker=removed", out)
                self.assertIn("runtime=removed", out)
                self.assertIn("data=preserved", out)
                self.assertNotIn("[STOP]", out)

    def test_uninstall_corrupt_runtime_falls_back(self):
        self.install()
        (self.root / "runtime" / "host_cli.py").write_text("print('x')\n", encoding="utf-8")
        with mock.patch.object(hi.subprocess, "run") as run:
            result = self.uninstall()
        run.assert_not_called()
        self.assertFalse(result.get("delegated"))
        self.assertTrue(result["runtime_removed"])
        self.assertFalse((self.root / "runtime").exists())


class MigrationTests(InstallFlowBase):
    """migration: B1 提权可逆 rename 收养 + 委托路径退役 + 迁移后幂等/降级守卫。"""

    STUB_HEALTH = False

    def setUp(self):
        super().setUp()
        self.health_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }
        self.stack.enter_context(mock.patch.object(hi, "_health_probe",
                                                   side_effect=lambda *a, **k: self.health_resp))
        self.stack.enter_context(mock.patch.object(hi, "_health_window_params",
                                                   return_value=(0.02, 0.005, 0.3)))
        self.order = []
        self.acl_error = None
        self.harden_error = None
        self.verify_self_error = None
        self.rename_error = None
        self.rmdir_error = None
        self.launcher_error = None
        self.write_current_error = None
        self.stop_daemon_error = None
        self.deploy_error = None
        self.invoke_payloads = []
        self.ensure_stop_args = []
        self.harden_calls = 0
        self.rename_calls = 0
        self._real_deploy = hi._deploy_version_dir
        self._real_write_current = hi.write_current
        self._real_deploy_launcher = hi.deploy_launcher
        self._real_harden_tree_acl = hi._harden_tree_acl
        self._real_verify_self = hi._verify_version_dir_self
        self._real_invoke_apply = hi._invoke_apply
        self._real_ensure_daemon_stopped = hi._ensure_daemon_stopped
        self._real_rename = os.rename
        self._real_rmdir = os.rmdir
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", side_effect=self._spy_acl))
        self.stack.enter_context(mock.patch.object(hi, "_harden_tree_acl", side_effect=self._spy_harden_tree_acl))
        self.stack.enter_context(mock.patch.object(hi, "_verify_version_dir_self", side_effect=self._spy_verify_self))
        self.stack.enter_context(mock.patch.object(hi, "deploy_launcher", side_effect=self._spy_deploy_launcher))
        self.stack.enter_context(mock.patch.object(hi, "write_current", side_effect=self._spy_write_current))
        self.stack.enter_context(mock.patch.object(hi, "_deploy_version_dir", side_effect=self._spy_deploy))
        self.stack.enter_context(mock.patch.object(hi, "_ensure_daemon_stopped",
                                                   side_effect=self._spy_ensure_daemon_stopped))
        self.stack.enter_context(mock.patch.object(hi, "_invoke_apply", side_effect=self._spy_invoke_apply))
        self.stack.enter_context(mock.patch.object(hi, "_stop_daemon_for_change",
                                                   side_effect=self._fake_stop_daemon_change))
        self.stack.enter_context(mock.patch.object(hi.os, "rename", side_effect=self._spy_rename))
        self.stack.enter_context(mock.patch.object(hi.os, "rmdir", side_effect=self._spy_rmdir))
        self.task_state = "present"
        self.running = True

    # ---------------------------------------------------------- 打桩/夹具

    def _spy_acl(self, *args, **kwargs):
        self.order.append("acl")
        if self.acl_error is not None:
            raise self.acl_error
        return None

    def _spy_harden_tree_acl(self, *args, **kwargs):
        self.harden_calls += 1
        self.order.append("harden")
        if self.harden_error is not None:
            raise self.harden_error
        return self._real_harden_tree_acl(*args, **kwargs)

    def _spy_verify_self(self, *args, **kwargs):
        self.order.append("verify_self")
        if self.verify_self_error is not None:
            raise self.verify_self_error
        return self._real_verify_self(*args, **kwargs)

    def _spy_ensure_daemon_stopped(self, task_exists):
        self.ensure_stop_args.append(task_exists)
        return self._real_ensure_daemon_stopped(task_exists)

    def _spy_invoke_apply(self, payload):
        self.invoke_payloads.append(payload)
        self.order.append("invoke")
        return self._real_invoke_apply(payload)

    def _spy_rename(self, src, dst):
        self.rename_calls += 1
        self.order.append("rename")
        if self.rename_error is not None and self.rename_calls == self.rename_error[0]:
            raise self.rename_error[1]
        return self._real_rename(src, dst)

    def _spy_rmdir(self, path, *args, **kwargs):
        if self.rmdir_error is not None and Path(path).name == hi.VERSIONS_SUBDIR:
            raise self.rmdir_error
        return self._real_rmdir(path, *args, **kwargs)

    def _spy_deploy_launcher(self, root):
        self.order.append("launcher")
        if self.launcher_error is not None:
            raise self.launcher_error
        return self._real_deploy_launcher(root)

    def _spy_write_current(self, root, name):
        self.order.append("pointer")
        if self.write_current_error is not None:
            raise self.write_current_error
        return self._real_write_current(root, name)

    def _spy_deploy(self, *args, **kwargs):
        self.order.append("deploy")
        if self.deploy_error is not None:
            raise self.deploy_error
        return self._real_deploy(*args, **kwargs)

    def _fake_stop_daemon_change(self, task_exists):
        self.order.append("stop")
        if self.stop_daemon_error is not None:
            raise self.stop_daemon_error
        self.running = False
        return True

    def install(self, **kwargs):
        kwargs.setdefault("source_dir", str(self.src))
        kwargs.setdefault("environ", self.env)
        return hi.install(str(self.root), **kwargs)

    def _setup_flat_layout(self, *, source_dir=None):
        """构造真实旧扁平安装(runtime + 根 version.json), 返回旧 marker。"""
        legacy = self.install_flat_fixture(source_dir=source_dir)
        self.assertTrue(hi.version_path(self.root).is_file())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.task_state = "present"
        self.running = True
        self.order.clear()
        self.start_calls = 0
        self.rename_calls = 0
        self.invoke_payloads.clear()
        self.ensure_stop_args.clear()
        self.harden_calls = 0
        return self.marker()

    def _flat_snapshot(self):
        """旧扁平布局磁盘内容快照, 供回滚逐字节比对。"""
        snap = {}
        for path in sorted(hi.runtime_dir(self.root).rglob("*")):
            if path.is_file():
                snap[str(path.relative_to(self.root))] = path.read_bytes()
        marker_path = hi.version_path(self.root)
        if marker_path.is_file():
            snap[marker_path.name] = marker_path.read_bytes()
        return snap

    def _assert_flat_restored(self, snap):
        self.assertEqual(self._flat_snapshot(), snap)
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())
        self.assertTrue(hi.version_path(self.root).is_file())
        self.assertTrue(hi.runtime_dir(self.root).is_dir())

    # ---------------------------------------------------------- 用例

    def test_migration_success_adopts_flat_layout_and_idempotent_reinstall(self):
        """F1/F4/F9/F12: 提权 B1 收养落新布局, 返回摘要保留停启历史, 迁移后幂等重装零部署零改名。"""
        marker = self._setup_flat_layout()
        adopted = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        result = self.install()
        self.assertEqual(hi.read_current(self.root), adopted)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], adopted)
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((hi.versions_dir(self.root) / adopted / hi.VERSION_FILENAME).is_file())
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        self.assertEqual(
            hi._file_manifest(hi.versions_dir(self.root) / adopted),
            hi.build_source_manifest(str(self.src))["files"],
        )
        # F12: 返回值事实与完整关键步骤序列
        self.assertEqual(result["adopted_name"], adopted)
        self.assertEqual(result["previous_version"], marker["runtime_version"])
        self.assertEqual(result["adopt_task_state"], "present")
        self.assertTrue(result["daemon_was_running"])
        self.assertTrue(result["daemon_stopped"])
        self.assertTrue(result["daemon_started"])
        self.assertFalse(result["runtime_changed"])
        key_steps = [x for x in self.order
                     if x in ("invoke", "stop", "rename", "verify_self", "launcher", "pointer", "deploy")]
        self.assertEqual(key_steps[:7], ["stop", "invoke", "rename", "rename", "verify_self", "launcher", "pointer"])
        # runtime-copy: 旧扁平布局收养后自带运行时缺口由第二次 apply 补齐(files 为空, 只部署 python/)
        self.assertEqual(set(key_steps[7:]), {"verify_self", "invoke"})
        self.assertEqual(len(self.invoke_payloads), 2)
        self.assertTrue(self.running)
        self.assertGreaterEqual(self.harden_calls, 1)
        # F1: ACL 加固/rename/部署/写指针全部在 invoke 之后(提权载荷内), 且载荷声明 adopt + stop_daemon
        self.assertLess(self.order.index("invoke"), self.order.index("acl"))
        self.assertEqual(self.invoke_payloads[0]["layout"], "adopt")
        self.assertTrue(self.invoke_payloads[0]["stop_daemon"])
        self.assertEqual(self.invoke_payloads[1]["layout"], "versioned")
        self.assertEqual(self.invoke_payloads[1]["files"], {})
        self.assertTrue(self.invoke_payloads[1]["python_base_prefix"])
        # 迁移后幂等重装: 无任何改名/部署/提权/停启(仅版本目录自校验复用)
        self.order.clear()
        self.elevated_calls = 0
        again = self.install()
        self.assertFalse(again["runtime_changed"])
        self.assertEqual(set(self.order), {"verify_self"})
        self.assertEqual(self.elevated_calls, 0)
        self.assertEqual(hi.read_current(self.root), adopted)

    def test_migration_elevated_stops_daemon_when_parent_prestop_fails(self):
        """F2: 非提权父进程预停失败不中止, 提权侧按实时任务面停 daemon 后收养成功。"""
        self._setup_flat_layout()
        with mock.patch.object(hi, "_try_stop_daemon_for_change", return_value=False):
            result = self.install()
        self.assertIn(True, self.ensure_stop_args)
        self.assertTrue(result["daemon_was_running"])
        self.assertTrue(self.running)
        self.assertEqual(hi.read_current(self.root), result["adopted_name"])

    def test_migration_then_upgrade_uses_version_transaction(self):
        """收养基线后源变更 → 走 §03 版本目录升级事务, 保留基线版本目录供回滚。"""
        marker = self._setup_flat_layout()
        adopted = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        self.install()
        self.bump_source("host_daemon.py", "print('daemon v2')\n")
        self.order.clear()
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(result["previous_version"], marker["runtime_version"])
        self.assertIn("deploy", self.order)
        self.assertLess(self.order.index("deploy"), self.order.index("pointer"))
        self.assertTrue((hi.versions_dir(self.root) / adopted).is_dir())
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))

    def test_migration_validation_rejects_corrupt_flat_layout(self):
        """F5: 磁盘清单不符与 REQUIRED_SOURCE_FILES 守卫都真命中, 旧布局逐字节不变。"""
        self._setup_flat_layout()
        original_daemon = (hi.runtime_dir(self.root) / "host_daemon.py").read_bytes()
        (hi.runtime_dir(self.root) / "host_daemon.py").write_text("tampered\n", encoding="utf-8")
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        self.assertEqual(self.order, [])
        # 同步从 marker files 移除必需脚本并重算 source_digest, 使磁盘清单一致以真命中 REQUIRED_SOURCE_FILES 守卫
        (hi.runtime_dir(self.root) / "host_daemon.py").write_bytes(original_daemon)
        marker = self.marker()
        marker["files"].pop("host_protocol.py")
        marker["source_digest"] = hi._manifest_digest(marker["files"])
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        (hi.runtime_dir(self.root) / "host_protocol.py").unlink()
        self.assertEqual(hi._file_manifest(hi.runtime_dir(self.root)), marker["files"])
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        self.assertEqual(self.order, [])

    def test_migration_downgrade_guard_before_rename(self):
        """F10: force=False 拒绝; force=True 高版本扁平布局收养并升级至当前源版本。"""
        self._setup_flat_layout()
        marker = self.marker()
        hi.host_state.atomic_write_json(hi.version_path(self.root), dict(
            marker, runtime_version="9.9.9"))
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "downgrade_refused")
        self.assertEqual(self.order, [])
        self.assertEqual(self.start_calls, 0)
        self.assertEqual(self._flat_snapshot(), snap)
        # force=True: 先收养 9.9.9 基线, 再经版本事务升级至 RUNTIME_VERSION
        result = self.install(force=True)
        self.assertEqual(result["adopted_name"], hi.version_dir_name("9.9.9", marker["source_digest"]))
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))
        self.assertTrue((hi.versions_dir(self.root) / result["adopted_name"]).is_dir())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue(self.running)

    def test_migration_rejects_links_on_layout_paths(self):
        """F11: current/versions/marker/runtime 符号链接与 Windows junction 全部拒绝。"""
        flat_marker = self._setup_flat_layout()
        try:
            os.symlink(self.base / "nonexistent-target", hi.current_path(self.root))
        except OSError as exc:
            self.skipTest(f"当前环境无创建符号链接权限: {exc}")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.current_path(self.root).unlink()

        os.symlink(self.base / "nonexistent-versions", hi.versions_dir(self.root))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.versions_dir(self.root).unlink()

        hi.version_path(self.root).unlink()
        os.symlink(self.base / "nonexistent-marker", hi.version_path(self.root))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.version_path(self.root).unlink()
        # 恢复根 marker
        hi.host_state.atomic_write_json(hi.version_path(self.root), flat_marker)

        runtime = hi.runtime_dir(self.root)
        backup = self.base / "runtime-backup"
        os.rename(runtime, backup)
        os.symlink(backup, runtime)
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        runtime.unlink()
        os.rename(backup, runtime)

        # Windows junction: 以 _is_link_or_junction 命中模拟, 不依赖环境变量权限
        for path in (hi.versions_dir(self.root), hi.runtime_dir(self.root), hi.version_path(self.root)):
            with self.subTest(junction=path.name), \
                    mock.patch.object(hi, "_is_link_or_junction",
                                      side_effect=lambda p, target=path: Path(p) == target):
                expected = "unsafe_path" if path == hi.runtime_dir(self.root) else "corrupt_install"
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
                self.assertEqual(ctx.exception.code, expected)

    def test_migration_rejects_missing_marker_runtime_and_existing_target(self):
        """F11: marker 缺失(非纯启动器)、marker 在 runtime 缺失、目标版本目录已存在均 corrupt_install。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        # marker 存在但 runtime 缺失
        runtime = hi.runtime_dir(self.root)
        shutil.rmtree(runtime)
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # 重建 flat 用于后续分支
        self._setup_flat_layout()
        # marker 缺失但 runtime 非纯启动器目录
        marker = self.marker()
        hi.version_path(self.root).unlink()
        (hi.runtime_dir(self.root) / "stray.py").write_text("stray\n", encoding="utf-8")
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        # 目标版本目录已存在: 直调 _adopt_flat_layout_locked 命中目标存在守卫
        hi.host_state.atomic_write_json(hi.version_path(self.root), marker)
        target_name = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        (hi.versions_dir(self.root) / target_name).mkdir(parents=True)
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            hi._adopt_flat_layout_locked(self.root, hi._version_tuple(hi.RUNTIME_VERSION), force=False)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)

    def test_migration_stop_daemon_failure_keeps_flat_layout(self):
        """停旧 daemon 失败即中止, 尚未 rename, 旧扁平布局与 daemon 完好。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.stop_daemon_error = hi.InstallError("daemon_running", "假停不掉")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "daemon_running")
        self._assert_flat_restored(snap)
        self.assertTrue(self.running)
        self.assertEqual(self.start_calls, 0)

    def test_migration_rollback_on_versions_acl_failure(self):
        """versions 容器 ACL 加固失败: 回滚新建的 versions 目录, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_runtime_rename_failure(self):
        """runtime → versions/<old> rename 失败: 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.rename_error = (1, OSError("假 rename 失败"))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "os_error")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_marker_move_failure(self):
        """根 version.json 搬入版本目录失败: 回滚 runtime rename, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.rename_error = (2, OSError("假 marker 移动失败"))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "os_error")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_launcher_deploy_failure(self):
        """固定启动器部署失败: 回滚 marker 与 runtime rename, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.launcher_error = hi.InstallError("corrupt_install", "假启动器失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_write_current_failure(self):
        """写 current 失败: 回滚启动器目录 + marker + runtime rename, 旧扁平布局完好且重启 daemon。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.write_current_error = hi.InstallError("corrupt_install", "假写指针失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_rollback_on_verify_self_and_harden_failure(self):
        """F9: _verify_version_dir_self 与 _harden_tree_acl 两步失败均逆序回滚并重启 daemon。"""
        self._setup_flat_layout()
        for attr in ("verify_self_error", "harden_error"):
            with self.subTest(step=attr):
                self.start_calls = 0
                snap = self._flat_snapshot()
                setattr(self, attr, hi.InstallError("corrupt_install", f"假 {attr} 失败"))
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self._assert_flat_restored(snap)
                self.assertEqual(self.start_calls, 1)
                self.assertTrue(self.running)
                setattr(self, attr, None)

    def test_migration_rollback_without_daemon_running_does_not_restart(self):
        """F8: 收养前 daemon 未在线时回滚不重启 daemon, 旧扁平布局恢复。"""
        self._setup_flat_layout()
        snap = self._flat_snapshot()
        self.running = False
        self.start_calls = 0
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self._assert_flat_restored(snap)
        self.assertEqual(self.start_calls, 0)
        self.assertFalse(self.running)

    def test_migration_rollback_incomplete_reports_and_warns(self):
        """F3/F18: 回滚 rmdir 失败留半迁移态时落告警/error 并抛 adopt_rollback_failed, __cause__ 保留原异常。"""
        self._setup_flat_layout()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        self.rmdir_error = OSError("假 rmdir 失败")
        with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
            with mock.patch.object(hi, "_write_error_file", wraps=hi._write_error_file) as err:
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertIn("请手工核查", str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, hi.InstallError)
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertTrue(warn.called)
        self.assertIn("B1 收养回滚未完成", str(warn.call_args.args[1]))
        self.assertTrue(err.called)
        self.assertEqual(err.call_args.args[1], "adopt_rollback_failed")
        self.assertIn("请手工核查", str(err.call_args.args[2]))
        self.assertTrue(hi.versions_dir(self.root).exists())

    def test_fresh_install_via_tx_deploys_launcher_and_pointer(self):
        """新鲜安装不再委托: 直接走新版事务, 固定启动器/版本目录/current/任务全部落地。"""
        result = self.install()
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        self.assertEqual(hi.resolve_active_version(self.root)["marker"]["runtime_version"], hi.RUNTIME_VERSION)
        self.assertTrue(self.task_state == "present")

    def test_no_delegation_symbols_in_production_paths(self):
        """F7: 10 个退役委托符号全部消失防回潮, 生产路径不起子进程。"""
        for symbol in ("_delegate_uninstall", "_runtime_uninstall_entry", "_uninstall_should_delegate",
                       "_delegate_python", "_install_should_delegate", "DELEGATE_TIMEOUT_SECONDS",
                       "_guard_downgrade_before_delegation", "_is_current_installation",
                       "SELF_UNINSTALL_CLI", "SELF_UNINSTALL_INSTALLER"):
            self.assertFalse(hasattr(hi, symbol), symbol)
        with mock.patch.object(hi.subprocess, "run", side_effect=AssertionError("禁止委托子进程")) as run:
            self.install()
            self.uninstall()
        run.assert_not_called()

    # ---------------------------------------------------------- r2 复评 F13–F20

    def test_migration_rollback_manifest_verify_error_collected(self):
        """F13: 回滚复核 _file_manifest 抛错被收集进 rollback_errors, 不掩盖原异常且 daemon 仍恢复。"""
        self._setup_flat_layout()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        real_manifest = hi._file_manifest
        calls = {"n": 0}

        def _flaky_manifest(path):
            calls["n"] += 1
            # 前 3 次: build_source_manifest / 父侧校验 / 提权侧校验; 第 4 次为回滚复核
            if calls["n"] >= 4:
                raise OSError("假清单读取失败")
            return real_manifest(path)

        with mock.patch.object(hi, "_file_manifest", side_effect=_flaky_manifest):
            with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertGreaterEqual(calls["n"], 4)
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertIn("复核旧运行时内容失败", str(warn.call_args.args[1]))
        self.assertTrue(self.running)

    def test_migration_rollback_orphan_daemon_reports_manual_restart(self):
        """F16: 孤儿 daemon(live_task_exists=False)回滚不 _start_task, 告警提示人工重启。"""
        self._setup_flat_layout()
        self.task_state = "absent"
        snap = self._flat_snapshot()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertIn("无计划任务托管, 需人工重启", str(warn.call_args.args[1]))
        self.assertEqual(self.start_calls, 0)
        self._assert_flat_restored(snap)

    def test_migration_rollback_start_task_failure_collected(self):
        """F16: 回滚中 _start_task 抛错被收集进 rollback_errors, 抛 adopt_rollback_failed 并告警。"""
        self._setup_flat_layout()
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with mock.patch.object(hi, "_start_task",
                               side_effect=hi.InstallError("task_start_failed", "假启动任务失败")):
            with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install()
        self.assertEqual(ctx.exception.code, "adopt_rollback_failed")
        self.assertEqual(ctx.exception.__cause__.code, "acl_failed")
        self.assertIn("重启计划任务", str(warn.call_args.args[1]))
        self.assertIn("假启动任务失败", str(warn.call_args.args[1]))

    def test_migration_noop_when_root_marker_missing_and_only_launcher(self):
        """F17: 缺根 marker 且 runtime 仅余有效固定启动器 → no-op 交事务; 篡改/_sha256_file OSError 则 corrupt_install。"""
        self._setup_flat_layout()
        runtime = hi.runtime_dir(self.root)
        shutil.rmtree(runtime)
        hi.version_path(self.root).unlink()
        self._real_deploy_launcher(self.root)
        result = self.install()
        self.assertEqual([p["layout"] for p in self.invoke_payloads], ["versioned"])
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), hi.version_dir_name(
            hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]))

        # 篡改固定启动器内容 → sha256 不匹配
        shutil.rmtree(runtime)
        hi.current_path(self.root).unlink()
        shutil.rmtree(hi.versions_dir(self.root))
        runtime.mkdir()
        (runtime / hi.LAUNCHER_FILENAME).write_bytes(b"tampered\n")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # _sha256_file 抛 OSError 子分支(仅对启动器注入, 避免影响 build_source_manifest)
        real_sha256 = hi._sha256_file

        def _flaky_sha256(path):
            p = Path(path)
            if p.name == hi.LAUNCHER_FILENAME and p.parent == runtime:
                raise OSError("假读取失败")
            return real_sha256(path)

        with mock.patch.object(hi, "_sha256_file", side_effect=_flaky_sha256):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "corrupt_install")

    def test_migration_uac_window_daemon_promoted_to_running(self):
        """F19/F15: 父进程未见 daemon 而提权侧 _daemon_running() 转 True → 提权停 daemon 且摘要如实回报; 失败回滚重启。"""
        self._setup_flat_layout()
        self.running = False
        real_invoke = hi._invoke_apply

        def _promote_then_invoke(payload):
            self.running = True  # UAC 等待窗口内被计划任务拉起
            return real_invoke(payload)

        with mock.patch.object(hi, "_invoke_apply", side_effect=_promote_then_invoke):
            result = self.install()
        self.assertFalse(self.invoke_payloads[0]["daemon_was_running"])
        self.assertIn(True, self.ensure_stop_args)
        self.assertTrue(result["daemon_was_running"])
        self.assertTrue(result["daemon_stopped"])
        self.assertTrue(self.running)
        self.assertEqual(hi.read_current(self.root), result["adopted_name"])

        # 同场景注入收养失败 → 回滚依 stopped_daemon 重启 daemon
        shutil.rmtree(self.root)
        self._setup_flat_layout()
        self.running = False
        self.start_calls = 0
        self.acl_error = hi.InstallError("acl_failed", "假 ACL 失败")
        with mock.patch.object(hi, "_invoke_apply", side_effect=_promote_then_invoke):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "acl_failed")
        self.assertIn(True, self.ensure_stop_args)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)

    def test_migration_apply_adopt_payload_guards(self):
        """F20: 提权载荷前置守卫直接命中(adopted_name 不符/target 已存在/路径为链接), 磁盘零改动。"""
        marker = self._setup_flat_layout()
        old_name = hi.version_dir_name(marker["runtime_version"], marker["source_digest"])
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "adopt",
            "root": str(self.root),
            "adopted_name": old_name,
            "stop_daemon": False,
            "task_exists": True,
            "daemon_was_running": False,
        }
        snap = self._flat_snapshot()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(dict(base_payload, adopted_name=hi.version_dir_name("1.0.0", "deadbeef")))
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)

        hi.versions_dir(self.root).mkdir()
        (hi.versions_dir(self.root) / old_name).mkdir()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)
        (hi.versions_dir(self.root) / old_name).rmdir()
        hi.versions_dir(self.root).rmdir()

        try:
            os.symlink(self.base / "nonexistent-versions", hi.versions_dir(self.root))
        except OSError as exc:
            self.skipTest(f"当前环境无创建符号链接权限: {exc}")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(base_payload)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(self._flat_snapshot(), snap)


class LayoutPointerTests(unittest.TestCase):
    """layout-pointer: 版本目录布局 + current 原子指针 + 统一 resolver + 固定薄启动器。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "install"
        self.data = self.base / "data"
        self.root.mkdir()
        # 临时目录不做真实 WinACL 加固(与 InstallTxTests.setUp 一致, 真 ACL 仅留给 RealAclTest),
        # 避免非提权会话调用 SetNamedSecurityInfoW 报 WinError 1307(F19)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", return_value=None))
        self.stack.enter_context(mock.patch.object(hi, "_set_handle_security_info", return_value=None))

    def _setup_version_layout(self, version: str = "1.0.1", daemon_source: str | None = None):
        """建一份自洽的新布局: versions/<ver>-<digest8>/ 含 runtime .py + version.json, current 指向它。"""
        stage = hi.versions_dir(self.root) / "_stage"
        stage.mkdir(parents=True)
        for fname in ("host_daemon.py", "host_service.py", "host_protocol.py"):
            content = daemon_source if (daemon_source is not None and fname == "host_daemon.py") \
                else f"# {fname} {version}\n"
            (stage / fname).write_text(content, encoding="utf-8")
        manifest = hi.build_source_manifest(source_dir=stage)
        name = hi.version_dir_name(version, manifest["digest"])
        vdir = hi.version_dir(self.root, name)
        stage.rename(vdir)
        spec = hi._task_definition(self.root, self.data, python_exe="pythonw.exe")
        with mock.patch.object(hi, "RUNTIME_VERSION", version):
            hi._write_marker(
                vdir, manifest, spec,
                now="2026-12-23T00:00:00+00:00", installed_at="2026-12-23T00:00:00+00:00",
                data_dir=self.data, task_signature=spec["signature"],
            )
        hi.write_current(self.root, name)
        return name, vdir, manifest

    def test_version_dir_name_and_current_pointer_atomic(self):
        """版本目录名 <ver>-<digest8> 与 current 单行指针原子写/非法输入拒绝。"""
        self.assertEqual(hi.version_dir_name("1.0.1", "a" * 64), "1.0.1-aaaaaaaa")
        for bad in (("1.0", "a" * 64), ("bad", "a" * 64), ("1.0.1", "A" * 64),
                    ("1.0.1", "a1b2c3d4"), ("1.0.1", "g" * 64), ("1.0.1", None),
                    ("1.0.1", 123), ("١.٠.١", "a" * 64), (" 1.0.1", "a" * 64)):
            with self.subTest(bad=bad), self.assertRaises(hi.InstallError) as ctx:
                hi.version_dir_name(*bad)
            self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertNotIn(r"\d", hi._VERSION_DIR_RE.pattern)
        self.assertNotIn(r"\d", hi._VERSION_RE.pattern)
        self.assertNotIn(r"\d", hi.LAUNCHER_SOURCE)

        with mock.patch.object(hi.host_state, "atomic_write_bytes",
                               wraps=hi.host_state.atomic_write_bytes) as atomic:
            hi.write_current(self.root, "1.0.1-a1b2c3d4")
        atomic.assert_called_once()
        self.assertEqual(atomic.call_args.args, (hi.current_path(self.root), b"1.0.1-a1b2c3d4\n"))
        self.assertIn("before_replace", atomic.call_args.kwargs)
        self.assertEqual(hi.current_path(self.root).read_bytes(), b"1.0.1-a1b2c3d4\n")
        self.assertEqual(hi.read_current(self.root), "1.0.1-a1b2c3d4")

        # F6: 原子写失败不破坏原 current
        before = hi.current_path(self.root).read_bytes()
        with mock.patch.object(hi.host_state, "atomic_write_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.write_current(self.root, "1.0.1-b2c3d4e5")
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(hi.current_path(self.root).read_bytes(), before)

        for bad_name in ("1.0.1", "1.0.1-AAAAAAAA", "1.0.1-a1b2c3d", "1.0.1-a1b2c3d45",
                         "../1.0.1-a1b2c3d4", "1.0.1-a1b2c3d4\n2.0.0-00000000"):
            with self.subTest(bad_name=bad_name), self.assertRaises(hi.InstallError) as ctx:
                hi.write_current(self.root, bad_name)
            self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.current_path(self.root).unlink()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.read_current(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        hi.current_path(self.root).write_bytes(b"\xff\xfe")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.read_current(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")

    def test_resolve_active_version_valid_and_full_branches(self):
        """resolver 全分支: 正常/缺失/格式非法/目录不存在/符号链接/marker 损坏与篡改一律 corrupt_install。"""
        name, vdir, manifest = self._setup_version_layout()
        resolved = hi.resolve_active_version(self.root)
        self.assertEqual(resolved["name"], name)
        self.assertEqual(resolved["version_dir"], vdir)
        self.assertEqual(resolved["marker"]["source_digest"], manifest["digest"])
        self.assertEqual(hi.read_active_version_marker(self.root), resolved["marker"])
        self.assertEqual(hi.current_path(self.root).read_text(encoding="utf-8"), f"{name}\n")

        def assert_corrupt(label):
            with self.subTest(label=label), self.assertRaises(hi.InstallError) as ctx:
                hi.resolve_active_version(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")

        # 缺失 / 格式非法
        hi.current_path(self.root).unlink()
        assert_corrupt("missing current")
        bad_pointers = {
            "empty": b"",
            "no digest8": b"1.0.1\n",
            "uppercase": b"1.0.1-A1B2C3D4\n",
            "short digest8": b"1.0.1-a1b2c3d\n",
            "long digest8": b"1.0.1-a1b2c3d45\n",
            "two lines": b"1.0.1-a1b2c3d4\n2.0.0-00000000\n",
            "crlf": b"1.0.1-a1b2c3d4\r\n",
            "trailing space": b"1.0.1-a1b2c3d4 \n",
            "path traversal": b"../1.0.1-a1b2c3d4\n",
            "non utf8": b"\xff\xfe",
        }
        for label, raw in bad_pointers.items():
            hi.current_path(self.root).write_bytes(raw)
            assert_corrupt(label)

        # 目录不存在 / 符号链接
        hi.current_path(self.root).write_bytes(b"1.0.1-00000000\n")
        assert_corrupt("missing version dir")
        try:
            link = hi.versions_dir(self.root) / "1.0.1-00000000"
            link.symlink_to(vdir, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        else:
            assert_corrupt("symlink version dir")
            link.unlink()
        hi.write_current(self.root, name)

        # marker 缺失 / 损坏 / 非 UTF-8 / digest 篡改
        marker_file = vdir / hi.VERSION_FILENAME
        marker_orig = marker_file.read_bytes()
        marker_file.unlink()
        assert_corrupt("missing marker")
        marker_file.write_text("{bad json", encoding="utf-8")
        assert_corrupt("corrupt json marker")
        marker_file.write_bytes(b"\xff\xfe")
        assert_corrupt("non utf8 marker")
        marker = json.loads(marker_orig.decode("utf-8"))
        marker["source_digest"] = "0" * 64
        hi.host_state.atomic_write_json(marker_file, marker)
        assert_corrupt("tampered source_digest")
        marker_file.write_bytes(marker_orig)

        # F9: _file_manifest 异常与 schema 过高折叠为 corrupt_install
        with mock.patch.object(hi, "_file_manifest", side_effect=hi.InstallError("read_failed", "boom")):
            assert_corrupt("file_manifest failure")
        marker = json.loads(marker_orig.decode("utf-8"))
        marker["schema"] = hi.MANIFEST_SCHEMA + 1
        hi.host_state.atomic_write_json(marker_file, marker)
        assert_corrupt("unsupported schema folded")
        marker_file.write_bytes(marker_orig)

        # F5: marker 为符号链接
        try:
            marker_file.unlink()
            marker_file.symlink_to(vdir / "host_daemon.py")
        except (OSError, NotImplementedError):
            marker_file.write_bytes(marker_orig)
        else:
            assert_corrupt("symlink marker")
            marker_file.unlink()
            marker_file.write_bytes(marker_orig)

        # 目录名与 marker 的 digest8 / runtime_version 不一致
        renamed = hi.versions_dir(self.root) / f"1.0.1-{'0' * 8}"
        vdir.rename(renamed)
        hi.write_current(self.root, renamed.name)
        assert_corrupt("digest8 mismatch with marker")
        renamed2 = hi.versions_dir(self.root) / f"9.9.9-{manifest['digest'][:8]}"
        renamed.rename(renamed2)
        hi.write_current(self.root, renamed2.name)
        assert_corrupt("runtime_version mismatch with marker")
        # 磁盘上 runtime 文件被改写(marker 未同步)
        vdir = renamed2
        hi.write_current(self.root, vdir.name)
        daemon = vdir / "host_daemon.py"
        daemon.write_text(daemon.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
        assert_corrupt("tampered runtime file")
        # F5: .py 为符号链接
        daemon_orig = daemon.read_bytes()
        try:
            daemon.unlink()
            daemon.symlink_to(vdir / "host_service.py")
        except (OSError, NotImplementedError):
            daemon.write_bytes(daemon_orig)
        else:
            assert_corrupt("symlink runtime py")
            daemon.unlink()
            daemon.write_bytes(daemon_orig)
        # F2: 部署期布局 ACL 固化(POSIX 降级跳过)
        hi.harden_layout_acl(self.root)

    def test_launcher_deploy_and_verify_integrity(self):
        """固定薄启动器原子部署与 sha256 固定校验项, 缺失/改写即 corrupt_install。"""
        self.assertEqual(hi.LAUNCHER_SHA256, hashlib.sha256(hi.LAUNCHER_SOURCE.encode("utf-8")).hexdigest())
        self.assertIn("os.execv", hi.LAUNCHER_SOURCE)
        self.assertNotIn("import host_", hi.LAUNCHER_SOURCE)
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        path = hi.launcher_path(self.root)

        # F7: 原子写失败 → corrupt_install 且无半部署 launcher 残留
        with mock.patch.object(hi.host_state, "atomic_write_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.deploy_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertFalse(path.exists())

        path = hi.deploy_launcher(self.root)
        self.assertEqual(path, hi.launcher_path(self.root))
        self.assertEqual(hi.runtime_dir(self.root) / "host_daemon.py", path)
        self.assertEqual(path.read_text(encoding="utf-8"), hi.LAUNCHER_SOURCE)
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        original = path.read_bytes()

        # F1/F7/F15: ACL 在 os.replace 前对临时文件应用; 失败则回滚, 保留旧启动器且错误码统一 corrupt_install
        with mock.patch.object(hi, "_apply_protected_acl",
                               wraps=hi._apply_protected_acl) as acl:
            hi.deploy_launcher(self.root)
        acl.assert_called_once()
        self.assertNotEqual(acl.call_args.args[0], path)
        new_source = hi.LAUNCHER_SOURCE + "# v2\n"
        replace_calls = []
        real_replace = os.replace

        def spy_replace(src, dst):
            replace_calls.append((Path(src).exists(), Path(dst).read_bytes() if Path(dst).exists() else None))
            return real_replace(src, dst)

        with mock.patch.object(hi, "LAUNCHER_SOURCE", new_source), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=hi.InstallError("acl_failed", "denied")), \
                mock.patch.object(os, "replace", side_effect=spy_replace):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.deploy_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(path.read_bytes(), original)
        self.assertNotEqual(path.read_bytes(), new_source.encode("utf-8"))
        self.assertEqual(replace_calls, [], "ACL 失败时不得执行 os.replace")
        self.assertEqual(sorted(p.name for p in hi.runtime_dir(self.root).iterdir()),
                         [hi.LAUNCHER_FILENAME])

        path.write_text(hi.LAUNCHER_SOURCE + "# tampered\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # F4: 指向同内容副本的符号链接也拒绝
        twin = hi.runtime_dir(self.root) / "twin.py"
        twin.write_text(hi.LAUNCHER_SOURCE, encoding="utf-8")
        path.unlink()
        try:
            path.symlink_to(twin)
        except (OSError, NotImplementedError):
            path.write_bytes(hi.LAUNCHER_SOURCE.encode("utf-8"))
        else:
            with self.assertRaises(hi.InstallError) as ctx:
                hi.verify_launcher(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")
            path.unlink()
        twin.unlink()
        path.write_bytes(hi.LAUNCHER_SOURCE.encode("utf-8"))
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        path.unlink()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        # F19: launcher_path 建为目录时 S_ISREG 拒绝
        path.mkdir()
        with self.assertRaises(hi.InstallError) as ctx:
            hi.verify_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        path.rmdir()

    def test_launcher_execv_no_resident_intermediary(self):
        """拍板 A: 启动器复核版本清单后 os.execv 无常驻中间进程, PID 口径与 fail-fast。"""
        name, vdir, _manifest = self._setup_version_layout(
            daemon_source="import os, sys\nprint(os.getpid(), *sys.argv[1:])\n"
        )
        hi.deploy_launcher(self.root)
        launcher = hi.launcher_path(self.root)
        proc = subprocess.Popen(
            [sys.executable, str(launcher), "--data-dir", str(self.data)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        stdout, stderr = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, stderr)
        parts = stdout.strip().split()
        self.assertEqual(parts[1:], ["--data-dir", str(self.data)])
        # 拍板 A: 启动器无常驻中间进程; POSIX 原地替换 PID 不变, Windows CPython 的
        # os.execv 为 spawn+exit(新 PID), 启动器已退出且不依赖启动器 PID。
        # _daemon_running(互斥体)此处用真实命名互斥体验证; _daemon_pipe_pid(管道反查)
        # 需真实 daemon 管道服务端, 由 test_daemon_pipe_pid_image_and_failure_paths 与真机自检覆盖,
        # 本用例只验证无常驻中间进程与 PID 关系, 不断言未搭建的管道反查。
        if os.name != "nt":
            self.assertEqual(parts[0], str(proc.pid), "POSIX 上 os.execv 必须保持 PID 不变")
        else:
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(parts[0].isdigit())
            self.assertNotEqual(parts[0], str(proc.pid), "Windows spawn+exit 启动器 PID 与真实 daemon PID 不同")
            unique_mutex = f"Local\\commands-host-test-{os.getpid()}"
            guard = hi.host_daemon.SingleInstance(unique_mutex)
            self.assertTrue(guard.acquire())
            try:
                with mock.patch.object(hi.host_daemon, "default_mutex_name", return_value=unique_mutex):
                    self.assertTrue(hi._daemon_running(), "互斥体占用时 _daemon_running 必须为 True")
            finally:
                guard.release()
            with mock.patch.object(hi.host_daemon, "default_mutex_name", return_value=unique_mutex):
                self.assertFalse(hi._daemon_running())

        def assert_launcher_stop(label):
            with self.subTest(label=label):
                bad = subprocess.run([sys.executable, str(launcher)], capture_output=True, text=True,
                                     encoding="utf-8", timeout=30, check=False)
                self.assertEqual(bad.returncode, 2, bad.stderr)
                self.assertIn("corrupt_install", bad.stderr)

        # F8: current 格式非法 / 缺失 / 非 UTF-8
        hi.current_path(self.root).write_bytes(b"not-a-version-dir\n")
        assert_launcher_stop("bad current format")
        hi.current_path(self.root).unlink()
        assert_launcher_stop("missing current")
        hi.current_path(self.root).write_bytes(b"\xff\xfe")
        assert_launcher_stop("non utf8 current")
        hi.write_current(self.root, name)

        # F8: 目标 host_daemon.py 为符号链接
        daemon = vdir / "host_daemon.py"
        daemon_orig = daemon.read_bytes()
        try:
            daemon.unlink()
            daemon.symlink_to(vdir / "host_service.py")
        except (OSError, NotImplementedError):
            daemon.write_bytes(daemon_orig)
        else:
            assert_launcher_stop("symlink daemon")
            daemon.unlink()
            daemon.write_bytes(daemon_orig)

        # F22: 目标 version.json source_digest 篡改 / 磁盘 .py 被改写
        marker_file = vdir / hi.VERSION_FILENAME
        marker_orig = marker_file.read_bytes()
        marker = json.loads(marker_orig.decode("utf-8"))
        marker["source_digest"] = "0" * 64
        hi.host_state.atomic_write_json(marker_file, marker)
        assert_launcher_stop("tampered source_digest")
        marker_file.write_bytes(marker_orig)
        daemon.write_bytes(daemon_orig + b"# tampered\n")
        assert_launcher_stop("tampered runtime file")
        daemon.write_bytes(daemon_orig)
        # 恢复后启动器恢复正常
        ok = subprocess.run([sys.executable, str(launcher)], capture_output=True, text=True,
                            encoding="utf-8", timeout=30, check=False)
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_launcher_verify_marker_full_branches(self):
        """F14/F16: 启动器独立复核 schema/protocol_version 与 source_digest↔files 核心自洽及各类损坏。"""
        name, vdir, _manifest = self._setup_version_layout()
        hi.deploy_launcher(self.root)
        launcher = hi.launcher_path(self.root)
        marker_file = vdir / hi.VERSION_FILENAME
        marker_orig = marker_file.read_bytes()
        marker = json.loads(marker_orig.decode("utf-8"))

        def assert_stop(label):
            with self.subTest(label=label):
                res = subprocess.run([sys.executable, str(launcher)], capture_output=True,
                                     text=True, encoding="utf-8", timeout=30, check=False)
                self.assertEqual(res.returncode, 2, res.stderr)
                self.assertIn("corrupt_install", res.stderr)

        def restore():
            marker_file.write_bytes(marker_orig)

        # F14: schema / protocol_version
        for label, key, value in (
            ("schema too high", "schema", hi.MANIFEST_SCHEMA + 1),
            ("schema bool", "schema", True),
            ("schema str", "schema", "1"),
            ("protocol zero", "protocol_version", 0),
            ("protocol bool", "protocol_version", True),
            ("protocol str", "protocol_version", "1"),
        ):
            hi.host_state.atomic_write_json(marker_file, dict(marker, **{key: value}))
            assert_stop(label)
        restore()

        # F16: 核心自洽分支 —— 保持 source_digest 前 8 位与目录名一致而篡改 files
        tampered_files = {k: dict(v) for k, v in marker["files"].items()}
        first = next(iter(tampered_files))
        tampered_files[first]["size"] += 1
        bad = dict(marker, files=tampered_files)
        self.assertEqual(bad["source_digest"][:8], name.split("-")[1])
        hi.host_state.atomic_write_json(marker_file, bad)
        res = subprocess.run([sys.executable, str(launcher)], capture_output=True,
                             text=True, encoding="utf-8", timeout=30, check=False)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("corrupt_install", res.stderr)
        self.assertIn("source_digest 与 files 清单不一致", res.stderr)
        restore()

        # F16: files/meta schema 非法
        for label, bad_files in (
            ("files not dict", []),
            ("files empty", {}),
            ("bad filename", {"../evil.py": {"sha256": "a" * 64, "size": 1}}),
            ("bad meta sha256", {"host_daemon.py": {"sha256": "zz", "size": 1}}),
            ("bad meta size bool", {"host_daemon.py": {"sha256": "a" * 64, "size": True}}),
            ("bad meta size neg", {"host_daemon.py": {"sha256": "a" * 64, "size": -1}}),
        ):
            hi.host_state.atomic_write_json(marker_file, dict(marker, files=bad_files))
            assert_stop(label)
        restore()

        # F16: version.json 缺失 / 损坏 / 符号链接
        marker_file.unlink()
        assert_stop("missing version.json")
        marker_file.write_text("{bad json", encoding="utf-8")
        assert_stop("corrupt json version.json")
        marker_file.write_bytes(b"\xff\xfe")
        assert_stop("non utf8 version.json")
        marker_file.unlink()
        try:
            marker_file.symlink_to(vdir / "host_daemon.py")
        except (OSError, NotImplementedError):
            marker_file.write_bytes(marker_orig)
        else:
            assert_stop("symlink version.json")
            marker_file.unlink()
        restore()

        # F16: 目录内非 .py 条目为符号链接
        outside = self.base / "outside.txt"
        outside.write_text("# outside\n", encoding="utf-8")
        link = vdir / "notes.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            pass
        else:
            assert_stop("symlink non-py entry")
            link.unlink()
        ok = subprocess.run([sys.executable, str(launcher)], capture_output=True,
                            text=True, encoding="utf-8", timeout=30, check=False)
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_harden_tree_acl_rejects_links(self):
        """F12: _harden_tree_acl 遇符号链接/联接即报 corrupt_install, 不跟随到树外。"""
        outside = self.base / "outside"
        outside.mkdir()
        victim = outside / "victim.py"
        victim.write_text("# outside\n", encoding="utf-8")
        tree = self.root / "versions" / "1.0.1-a1b2c3d4"
        tree.mkdir(parents=True)
        (tree / "host_daemon.py").write_text("# inner\n", encoding="utf-8")
        (tree / "sub").mkdir()
        calls = []
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, s: calls.append(Path(p))):
            link = tree / "link.py"
            try:
                link.symlink_to(victim)
            except (OSError, NotImplementedError):
                pass
            else:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self.assertEqual(calls, [])
                link.unlink()
            dirlink = tree / "dirlink"
            try:
                dirlink.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            else:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self.assertEqual(calls, [])
                dirlink.unlink()
            rootlink = self.root / "versions" / "rootlink"
            try:
                rootlink.symlink_to(tree, target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            else:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._harden_tree_acl(rootlink, hi._RUNTIME_ACL_SDDL)
                self.assertEqual(ctx.exception.code, "corrupt_install")
                self.assertEqual(calls, [])
                rootlink.unlink()
            hi._harden_tree_acl(tree, hi._RUNTIME_ACL_SDDL)
            self.assertIn(tree / "host_daemon.py", calls)
            self.assertIn(tree / "sub", calls)
            self.assertIn(tree, calls)
            self.assertNotIn(victim, calls)

    def test_harden_layout_acl_links_and_failure_rollback(self):
        """F17/F18: harden_layout_acl 拒绝 current/versions 符号链接; 布局加固失败保留旧启动器无半加固态。"""
        name, _vdir, _manifest = self._setup_version_layout()
        path = hi.deploy_launcher(self.root)
        original = path.read_bytes()
        real_acl = hi._apply_protected_acl
        layout_calls = []

        def fail_layout_acl(p, sddl):
            pp = Path(p)
            if hi.RUNTIME_SUBDIR not in pp.parts:
                layout_calls.append(pp)
                raise hi.InstallError("acl_failed", "denied")
            return real_acl(p, sddl)

        with mock.patch.object(hi, "_apply_protected_acl", side_effect=fail_layout_acl):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.deploy_launcher(self.root)
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(len(layout_calls), 1, "布局加固首步即失败, 不留半加固态")
        self.assertEqual(sorted(p.name for p in hi.runtime_dir(self.root).iterdir()),
                         [hi.LAUNCHER_FILENAME])

        # F18: current 符号链接
        cur_orig = hi.current_path(self.root).read_bytes()
        hi.current_path(self.root).unlink()
        try:
            hi.current_path(self.root).symlink_to(self.root / "versions" / name)
        except (OSError, NotImplementedError):
            hi.current_path(self.root).write_bytes(cur_orig)
        else:
            with self.assertRaises(hi.InstallError) as ctx:
                hi.harden_layout_acl(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")
            hi.current_path(self.root).unlink()
            hi.current_path(self.root).write_bytes(cur_orig)

        # F18: versions 符号链接
        verdir = hi.versions_dir(self.root)
        verdir_renamed = self.root / "versions_real"
        verdir.rename(verdir_renamed)
        try:
            verdir.symlink_to(verdir_renamed, target_is_directory=True)
        except (OSError, NotImplementedError):
            verdir_renamed.rename(verdir)
        else:
            with self.assertRaises(hi.InstallError) as ctx:
                hi.harden_layout_acl(self.root)
            self.assertEqual(ctx.exception.code, "corrupt_install")
            verdir.unlink()
            verdir_renamed.rename(verdir)

    def test_task_definition_script_and_signature_zero_drift(self):
        """任务 XML script 路径仍指向固定启动器; 签名按计划 §03 B1 因 command 切到自带解释器而更新并在此钉住。"""
        demo_root = Path("C:/tmp/demo-root")
        with mock.patch.object(hi, "_current_user", return_value=r"WIN11ATE\movef"), \
                mock.patch.object(hi, "IS_WINDOWS", True):
            spec = hi._task_definition(demo_root, demo_root)
        self.assertEqual(spec["command"], str(demo_root / "python" / "pythonw.exe"))
        self.assertEqual(spec["script"], str(demo_root / "runtime" / "host_daemon.py"))
        self.assertEqual(hi.launcher_path(demo_root), Path(spec["script"]))
        self.assertIn(str(demo_root / "runtime" / "host_daemon.py"), spec["arguments"])
        self.assertEqual(
            spec["signature"],
            "e671913edfb15a61ca680de47a5c8ebd40abd93cb129c9e4be149e4521864970",
        )


class InstallTxTests(InstallFlowBase):
    """install-tx: 版本目录升级事务(§03 时序 + 健康提交点 + 失败回切 + 提交点后清理)。"""

    STUB_HEALTH = False

    def setUp(self):
        super().setUp()
        self._real_deploy = hi._deploy_version_dir
        self._real_cleanup = hi._cleanup_old_versions
        self._real_write_current = hi.write_current
        self._real_remove_under = hi._remove_tree_under
        self._real_health_window_params = hi._health_window_params
        self._real_health_probe = hi._health_probe
        # 临时目录不做真实 WinACL 加固(避免非提权测试进程调用 SetNamedSecurityInfoW 失败)
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", return_value=None))
        self.stack.enter_context(mock.patch.object(hi, "_set_handle_security_info", return_value=None))
        self.stack.enter_context(mock.patch.object(hi, "_harden_tree_acl", return_value=None))
        # 健康判据打桩 + 极短窗口, 保证单测不拖慢
        self.health_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }
        self.health_calls = 0
        self.stack.enter_context(mock.patch.object(hi, "_health_probe",
                                                   side_effect=lambda *a, **k: self._fake_health()))
        self.stack.enter_context(mock.patch.object(hi, "_health_window_params",
                                                   return_value=(0.02, 0.005, 0.3)))
        self.order = []
        self.deploy_error = None
        self.stop_daemon_error = None
        self.write_current_error = None
        self.remove_error = None
        self.schedule_delete = False
        self.deferred_paths = []
        self.stop_task_exists_args = []
        self.stack.enter_context(mock.patch.object(hi, "_deploy_version_dir",
                                                   side_effect=self._spy_deploy))
        self.stack.enter_context(mock.patch.object(hi, "_cleanup_old_versions",
                                                   side_effect=self._spy_cleanup))
        self.stack.enter_context(mock.patch.object(hi, "write_current",
                                                   side_effect=self._spy_write_current))
        self.stack.enter_context(mock.patch.object(hi, "_stop_daemon_for_change",
                                                   side_effect=self._fake_stop_daemon_change))
        self.stack.enter_context(mock.patch.object(hi, "_remove_tree_under",
                                                   side_effect=self._spy_remove_tree))
        self.stack.enter_context(mock.patch.object(hi, "_schedule_delete_on_reboot",
                                                   side_effect=self._fake_schedule_delete))
        self.task_state = "present"
        self.running = True
        self.start_result = True
        self._setup_baseline()

    # ---------------------------------------------------------- 打桩/夹具

    def install(self, **kwargs):
        kwargs.setdefault("source_dir", str(self.src))
        kwargs.setdefault("environ", self.env)
        return hi.install(str(self.root), **kwargs)

    def _fake_health(self):
        self.health_calls += 1
        self.order.append("health")
        if callable(self.health_resp):
            return self.health_resp(self.health_calls)
        return self.health_resp

    def _fake_stop_daemon_change(self, task_exists):
        self.order.append("stop")
        self.stop_task_exists_args.append(task_exists)
        if self.stop_daemon_error is not None:
            raise self.stop_daemon_error
        self.running = False
        return True

    def _spy_deploy(self, *args, **kwargs):
        self.order.append("deploy")
        if self.deploy_error is not None:
            raise self.deploy_error
        return self._real_deploy(*args, **kwargs)

    def _spy_cleanup(self, root, keep):
        self.order.append("cleanup")
        return self._real_cleanup(root, keep)

    def _spy_write_current(self, root, name):
        self.order.append("pointer")
        if self.write_current_error is not None:
            raise self.write_current_error
        return self._real_write_current(root, name)

    def _spy_remove_tree(self, base, target):
        if self.remove_error is not None:
            raise self.remove_error
        return self._real_remove_under(base, target)

    def _fake_schedule_delete(self, path):
        self.deferred_paths.append(str(path))
        return self.schedule_delete

    def _tx_payload(self, source_dir, *, previous_name=None):
        """构造提权侧版本目录事务载荷(供内部失败/全新安装失败等直接注入用例)。"""
        manifest = hi.build_source_manifest(str(source_dir))
        stage = self.root / f".stage-test-{len(self.deferred_paths)}"
        stage.mkdir(parents=True, exist_ok=True)
        for fname in manifest["files"]:
            (stage / fname).write_bytes((Path(source_dir) / fname).read_bytes())
        return {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(self.root),
            "error_path": "",
            "warning_path": "",
            "files": {n: meta["sha256"] for n, meta in manifest["files"].items()},
            "staged_dir": str(stage),
            "version_name": hi.version_dir_name(hi.RUNTIME_VERSION, manifest["digest"]),
            "previous_name": self.baseline_name if previous_name is None else previous_name,
            "xml": "",
            "task_signature": "",
            "installed_at": hi._now_iso(),
            "data_dir": str(self.data),
            "stop_daemon": True,
            "task_exists": True,
            "python_base_prefix": str(Path(sys.base_prefix).resolve()),
        }

    def _setup_baseline(self, version="1.0.0"):
        with mock.patch.object(hi, "RUNTIME_VERSION", version):
            manifest = hi.build_source_manifest(str(self.src))
            name = hi.version_dir_name(version, manifest["digest"])
            spec = hi._task_definition(self.root, self.data)
            now = hi._now_iso()
            sha_files = {n: meta["sha256"] for n, meta in manifest["files"].items()}
            self.baseline_dir = self._real_deploy(
                self.root, self.src, sha_files, name, spec,
                now=now, installed_at=now, data_dir=self.data, task_signature=spec["signature"],
            )
        self._real_write_current(self.root, name)
        self.baseline_name = name
        hi.deploy_launcher(self.root)
        return name

    def _make_variant(self, tag="variant"):
        variant = self.base / tag
        variant.mkdir(exist_ok=True)
        for fname in ("host_daemon.py", "host_service.py", "host_protocol.py", "host_cli.py"):
            (variant / fname).write_text(
                (self.src / fname).read_text(encoding="utf-8") + f"# {tag}\n", encoding="utf-8"
            )
        return variant

    def _add_older_version_dir(self, version="0.9.9", tag="older"):
        """在 versions/ 下放一个更早的自洽版本目录, 供清理判据使用。"""
        spec = hi._task_definition(self.root, self.data)
        now = hi._now_iso()
        stage = self.base / f"older-{version}"
        stage.mkdir(parents=True)
        for fname in ("host_daemon.py", "host_service.py", "host_protocol.py", "host_cli.py"):
            (stage / fname).write_text(
                (self.src / fname).read_text(encoding="utf-8") + f"# {tag}\n", encoding="utf-8"
            )
        manifest = hi.build_source_manifest(str(stage))
        name = hi.version_dir_name(version, manifest["digest"])
        sha_files = {n: meta["sha256"] for n, meta in manifest["files"].items()}
        with mock.patch.object(hi, "RUNTIME_VERSION", version), \
                mock.patch.object(hi, "_apply_protected_acl", return_value=None), \
                mock.patch.object(hi, "_harden_tree_acl", return_value=None):
            return self._real_deploy(
                self.root, stage, sha_files, name, spec,
                now=now, installed_at=now, data_dir=self.data, task_signature=spec["signature"],
            )

    # ---------------------------------------------------------- 用例

    def test_upgrade_commit_and_cleanup_keeps_current_plus_one(self):
        """1~5 全通过=提交点; 清理更早版本目录, 保留当前 + 前 1 版; 顺序严格遵循 §03。"""
        older = self._add_older_version_dir()
        variant = self._make_variant()
        result = self.install(source_dir=str(variant))
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(variant))["digest"])
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(result["previous_version"], "1.0.0")
        self.assertEqual(hi.read_current(self.root), new_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], new_name)
        self.assertTrue((hi.versions_dir(self.root) / self.baseline_name).is_dir())
        self.assertFalse(older.exists())
        self.assertEqual(result["runtime_backup_residual"], [])
        self.assertLess(self.order.index("stop"), self.order.index("deploy"))
        self.assertLess(self.order.index("deploy"), self.order.index("pointer"))
        self.assertLess(self.order.index("pointer"), self.order.index("health"))
        self.assertLess(self.order.index("health"), self.order.index("cleanup"))
        self.assertGreaterEqual(self.health_calls, 1)

    def test_deploy_failure_keeps_old_pointer_dir_task_daemon_intact(self):
        """核心不变量(issue 26-12-21-0108): 1 新版本部署失败时旧指针/旧版本目录/任务/daemon 全完好。"""
        self.deploy_error = hi.InstallError("copy_verify_failed", "假 sha256 校验失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertEqual(hi._file_manifest(self.baseline_dir), hi.build_source_manifest(str(self.src))["files"])
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running)
        self.assertNotIn("pointer", self.order)
        # 计划 §03 C-4 a: 先停旧 daemon 再部署, a 失败回滚拉起旧 daemon; 未触碰任务定义
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.stop_calls, 0)

    def test_pointer_switch_failure_leaves_old_daemon_untouched(self):
        """顺序铁律 d 切指针失败: 回滚恢复原 current 与旧 daemon(当前已停故拉起一次), 不残留新指针。"""
        self.write_current_error = hi.InstallError("corrupt_install", "假指针写入失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "pointer_switch_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertTrue(self.running)
        # 计划 §03 C-4: 停 daemon 移到 a 步, d 切指针失败由回滚拉起旧 daemon(不再「旧 daemon 毫发无损未停」)
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(self.stop_calls, 0)

    def test_stop_daemon_failure_rolls_back_pointer_and_restarts_old(self):
        """顺序铁律 a 停旧 daemon 失败: 尚未部署新版本目录即中止, 保持旧指针并尽力拉起旧 daemon。"""
        variant = self._make_variant()
        self.stop_daemon_error = hi.InstallError("daemon_running", "假停不掉")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(variant))
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 1)
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(variant))["digest"])
        # 计划 §03 C-4 a: 停旧 daemon 排在部署之前, 停不掉时新版本目录尚未部署
        self.assertFalse(hi.version_dir(self.root, new_name).exists(), "a 步停 daemon 失败不应落地新版本目录")
        self.assertNotIn("cleanup", self.order)

    def test_start_task_failure_rolls_back(self):
        """4 启新任务失败: 回切指针 + 重启旧 daemon。"""
        calls = []

        def _start_first_fails_then_rollback_succeeds():
            self.start_calls += 1
            calls.append(1)
            ok = len(calls) > 1
            if ok:
                self.running = True
            return ok

        self.stack.enter_context(mock.patch.object(hi, "_start_task",
                                                   side_effect=_start_first_fails_then_rollback_succeeds))
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "daemon_start_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)
        self.assertNotIn("cleanup", self.order)

    def test_health_version_mismatch_rolls_back(self):
        """5 健康握手回读版本不符: 提交点未到, 回切指针 + 重启旧 daemon。"""
        self.health_resp = {"ok": True, "code": "ok", "runtime_version": "9.9.9",
                            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242}
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "health_check_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)
        self.assertGreaterEqual(self.health_calls, 1)
        self.assertIn("健康握手失败", str(ctx.exception))
        self.assertNotIn("cleanup", self.order)

    def test_health_window_crash_restart_rolls_back(self):
        """5 有界健康窗口内 PID 抖动(崩溃重启): 拒绝提交并回切。"""
        self.health_resp = lambda n: {"ok": True, "code": "ok",
                                      "runtime_version": hi.RUNTIME_VERSION,
                                      "protocol_version": hi.PROTOCOL_VERSION,
                                      "daemon_pid": 4242 if n % 2 else 4243}
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "health_check_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(self.running)
        self.assertGreaterEqual(self.health_calls, 1)
        self.assertIn("崩溃重启", str(ctx.exception))
        self.assertNotIn("cleanup", self.order)

    def test_cleanup_failure_deferred_delete_on_reboot(self):
        """提交点后清理失败复用 MoveFileExW 延迟删除, 不影响提交结果(F24: 校验登记路径)。"""
        older = self._add_older_version_dir()
        self.remove_error = hi.InstallError("remove_failed", "假占用")
        self.schedule_delete = True
        result = self.install(source_dir=str(self._make_variant()))
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(len(result["runtime_backup_residual"]), 1)
        self.assertIn(older.name, result["runtime_backup_residual"][0])
        # F28: 登记的是 FinalPath 固定物理路径(Windows 下 normcase 折叠大小写)
        self.assertIn(os.path.normcase(os.path.abspath(str(older))),
                      [os.path.normcase(p) for p in self.deferred_paths])

    def test_cleanup_failure_without_deferred_reports_residual(self):
        """延迟删除不可用时把清理失败显式回传为残留, 不静默吞掉。"""
        self._add_older_version_dir()
        self.remove_error = hi.InstallError("remove_failed", "假占用")
        self.schedule_delete = False
        result = self.install(source_dir=str(self._make_variant()))
        self.assertEqual(len(result["runtime_backup_residual"]), 1)

    def test_idempotent_reinstall_no_pointer_switch(self):
        """同版本同 digest 幂等重装: 不切指针、不部署、零健康握手(F22)。"""
        health_calls_before = self.health_calls
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("deploy", self.order)
        self.assertEqual(self.health_calls, health_calls_before)

    def test_downgrade_guard_and_force(self):
        """降级守卫: 已装版本更高未 force 拒绝, --force 允许。"""
        self._setup_baseline(version="9.9.9")
        with mock.patch.object(hi, "RUNTIME_VERSION", "1.0.0"):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.install(str(self.root), source_dir=str(self.src), environ=self.env)
            self.assertEqual(ctx.exception.code, "downgrade_refused")
            result = hi.install(str(self.root), source_dir=str(self.src), environ=self.env, force=True)
            self.assertTrue(result["runtime_changed"])

    def test_verify_launcher_wired_in_install_and_status(self):
        """固定启动器被改写: install 与 status 都报 corrupt_install。"""
        hi.launcher_path(self.root).write_text("# tampered\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "corrupt_install")
        info = hi.inspect_install(str(self.root), environ=self.env)
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIn("固定启动器", info["error"])

    def test_health_window_params_env_override(self):
        """健康窗口常量可由环境变量覆写须有限且有界, 非法值回退默认(F7/F23)。"""
        with mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: "12.5"}):
            window, poll, timeout = self._real_health_window_params()
        self.assertEqual(window, 12.5)
        self.assertEqual(poll, hi.HEALTH_POLL_SECONDS)
        self.assertGreaterEqual(timeout, window)
        for bad in ("abc", "-1", "0", "inf", "nan", str(hi.HEALTH_WINDOW_MAX_SECONDS + 1)):
            with self.subTest(bad=bad), mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: bad}):
                window, poll, timeout = self._real_health_window_params()
                self.assertEqual(window, hi.HEALTH_WINDOW_SECONDS)
                self.assertTrue(math.isfinite(timeout))
                self.assertEqual(timeout, max(hi.HEALTH_WINDOW_SECONDS + hi.HEALTH_WINDOW_MARGIN_SECONDS,
                                              hi.HEALTH_START_TIMEOUT_SECONDS))

    # ---------------------------------------------------------- r1 25 条修复回归用例

    def test_register_task_failure_rolls_back_pointer_and_restarts_old(self):
        """F18: 3 _register_task_xml 失败时回切指针 + 重启旧 daemon, 无 cleanup。"""
        self.task_state = "absent"
        self.register_error = hi.InstallError("task_register_failed", "假注册失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertIn("register", self.order)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)
        self.assertNotIn("cleanup", self.order)

    def test_internal_deploy_failure_keeps_baseline_intact(self):
        """F20: 部署内部真实 sha256 校验失败时旧版本目录/指针/内容逐字节不变(issue 26-12-21-0108)。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        (Path(payload["staged_dir"]) / "host_daemon.py").write_text("# tampered\n", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.baseline_dir.glob("*.py")}
        with self.assertRaises(hi.InstallError) as ctx:
            hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertTrue(self.baseline_dir.is_dir())
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertEqual({p.name: p.read_bytes() for p in self.baseline_dir.glob("*.py")}, before)
        self.assertNotIn("pointer", self.order)
        # 计划 §03 C-4 a: 停 daemon 在部署前, 部署失败回滚拉起旧 daemon 恢复运行态
        self.assertEqual(self.start_calls, 1)

    def test_issue_26_12_21_0108_deploy_failure_keeps_old_and_recovers(self):
        """issue 26-12-21-0108 回归: 经公共 install() 升级时真实 sha256 部署失败不删旧安装,
        旧指针/旧版本目录/任务/daemon 全完好可回退; 修好源后重试可干净升到新版本(可恢复闭环)。"""
        cur = hi.current_path(self.root)
        cur_before = cur.read_bytes()
        old_ver_dir = self.baseline_dir
        old_files_before = {p.name: p.read_bytes() for p in old_ver_dir.iterdir() if p.is_file()}
        old_marker_before = (old_ver_dir / hi.VERSION_FILENAME).read_bytes()
        old_manifest_before = hi.build_source_manifest(str(old_ver_dir))
        spec = hi._task_definition(self.root, self.data)
        sig_before = spec["signature"]
        launcher_before = hi.launcher_path(self.root).read_bytes()
        self.assertEqual(self.xmls, [])
        self.assertTrue(self.running)
        self.task_state = "present"

        variant = self._make_variant("issue-0108-variant")
        real_stage = hi._stage_runtime_files
        tampered = {"count": 0}

        def _tamper_once(root, source_manifest):
            staged = real_stage(root, source_manifest)
            if tampered["count"] == 0:
                # 真实篡改暂存文件 -> 提权侧 _deploy_version_dir 的 sha256 校验失败(copy_verify_failed)
                (staged / "host_daemon.py").write_text("# staged tamper\n", encoding="utf-8")
                tampered["count"] += 1
            return staged

        with mock.patch.object(hi, "_stage_runtime_files", side_effect=_tamper_once):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(variant))
        self.assertEqual(ctx.exception.code, "copy_verify_failed")
        self.assertEqual(tampered["count"], 1)

        # 全不变量: 旧安装毫发无损, 无「旧已卸、新未装」空档、无半安装态
        self.assertEqual(cur.read_bytes(), cur_before, "旧 current 指针逐字节不变")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        active = hi.resolve_active_version(self.root)
        self.assertEqual(active["name"], self.baseline_name)
        self.assertEqual(active["version_dir"], old_ver_dir)
        self.assertEqual(active["marker"]["task_signature"], sig_before)
        self.assertEqual({p.name: p.read_bytes() for p in old_ver_dir.iterdir() if p.is_file()},
                         old_files_before, "旧版本目录逐文件不变")
        self.assertEqual((old_ver_dir / hi.VERSION_FILENAME).read_bytes(), old_marker_before)
        self.assertEqual(hi.build_source_manifest(str(old_ver_dir))["files"], old_manifest_before["files"])
        self.assertEqual(hi.build_source_manifest(str(old_ver_dir))["digest"], old_manifest_before["digest"])
        self.assertEqual(hi.launcher_path(self.root).read_bytes(), launcher_before)
        self.assertEqual(self.task_state, "present")
        self.assertEqual(self.xmls, [], "未重注册任务, task_signature 稳定")
        self.assertTrue(self.running, "daemon 运行态保持")
        # 计划 §03 C-4 a: 先停旧 daemon 后部署, 部署 sha 失败回滚拉起旧 daemon; 未注册/重注册任务
        self.assertEqual(self.start_calls, 1)
        self.assertEqual(self.stop_calls, 0)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("cleanup", self.order)
        # 新版本目录未落地/未提升为活动, versions/ 仍只含旧版本目录
        self.assertEqual(sorted(p.name for p in hi.versions_dir(self.root).iterdir()), [self.baseline_name])

        # 可恢复闭环: 修好源后重试 install() 走正常版本事务升到新版本, 旧版本目录保留供回退
        result = self.install(source_dir=str(variant))
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(variant))["digest"])
        self.assertNotEqual(new_name, self.baseline_name)
        self.assertTrue(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), new_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], new_name)
        self.assertTrue(hi.version_dir(self.root, new_name).is_dir())
        self.assertTrue(old_ver_dir.is_dir(), "旧版本目录保留, 回退路径可用")
        self.assertEqual(hi.build_source_manifest(str(hi.version_dir(self.root, new_name)))["files"],
                         hi.build_source_manifest(str(variant))["files"])
        self.assertEqual(self.task_state, "present")
        self.assertTrue(self.running)
        self.assertIn("health", self.order)

    def test_fresh_install_failure_removes_current_pointer(self):
        """F21/F6: 全新安装(old_name 空)提交点前失败回退删除 current 与本次部署的启动器目录, 不留半安装态。"""
        payload = self._tx_payload(self._make_variant(), previous_name="")
        self.stop_daemon_error = hi.InstallError("daemon_running", "假停不掉")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "daemon_running")
        self.assertFalse(hi.current_path(self.root).exists())
        self.assertFalse((hi.runtime_dir(self.root) / hi.LAUNCHER_FILENAME).exists())
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertEqual(self.start_calls, 1)

    def test_install_tx_deploys_launcher_and_failure_keeps_old_launcher(self):
        """F6: _apply_install_tx 部署固定启动器; deploy_launcher 抛错时旧启动器未被动、无半安装态。"""
        variant = self._make_variant()
        self.install(source_dir=str(variant))
        self.assertEqual(hi.verify_launcher(self.root), hi.LAUNCHER_SHA256)
        old_launcher = hi.launcher_path(self.root).read_bytes()
        self.order.clear()
        self.start_calls = 0
        real_deploy_launcher = hi.deploy_launcher

        def _flaky_deploy_launcher(root):
            self.order.append("launcher_fail")
            raise hi.InstallError("corrupt_install", "假启动器部署失败")

        with mock.patch.object(hi, "deploy_launcher", side_effect=_flaky_deploy_launcher):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(self._make_variant(tag="variant3")))
        self.assertEqual(ctx.exception.code, "corrupt_install")
        self.assertEqual(hi.launcher_path(self.root).read_bytes(), old_launcher)
        self.assertNotIn("pointer", self.order)
        # 计划 §03 C-4 a: 停旧 daemon 先于 launcher 部署, launcher 失败由回滚拉起旧 daemon 且旧启动器内容不变
        self.assertIn("stop", self.order)
        self.assertEqual(self.start_calls, 1)

    def test_task_only_change_registers_without_deploy(self):
        """F1: 仅任务变更(files 空)走注册+启动, 不部署/不切指针/不健康握手。"""
        self.task_state = "absent"
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertNotIn("deploy", self.order)
        self.assertNotIn("pointer", self.order)
        self.assertNotIn("health", self.order)
        self.assertIn("register", self.order)
        self.assertTrue(self.running)

    def test_apply_install_tx_missing_or_invalid_task_payload_does_not_write_marker(self):
        """提权载荷缺 task 或 task 非 dict 时不回写 marker 任务字段, 也不破坏结构。"""
        variant = self._make_variant()
        base_payload = self._tx_payload(variant)
        base_payload["xml"] = "<Task/>"
        base_payload["task_signature"] = "sig"
        for bad_task in (None, "not-a-dict"):
            payload = dict(base_payload)
            if bad_task is None:
                payload.pop("task", None)
            else:
                payload["task"] = bad_task
            with self.subTest(task=bad_task):
                with mock.patch.object(
                    hi, "_update_version_marker_task",
                    side_effect=AssertionError("不应回写 marker"),
                ) as upd:
                    result = hi._apply_install_tx(payload)
                self.assertFalse(upd.called)
                self.assertTrue(result["version_changed"])

    def test_apply_install_tx_empty_task_signature_does_not_write_marker(self):
        """载荷带合法 task 但 task_signature 为空时: 不回写 marker, 新版本标识签名保持为空。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        payload["xml"] = "<Task/>"
        spec = hi._task_definition(self.root, self.data)
        payload["task"] = {
            "name": spec["name"], "user": spec["user"], "command": spec["command"],
            "arguments": spec["arguments"], "script": spec["script"],
            "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
        }
        payload["task_signature"] = ""
        with mock.patch.object(
            hi, "_update_version_marker_task",
            side_effect=AssertionError("不应回写 marker"),
        ) as upd:
            hi._apply_install_tx(payload)
        self.assertFalse(upd.called)
        self.assertEqual(hi.read_active_version_marker(self.root)["task_signature"], "")

    def test_task_only_change_failure_keeps_current_pointer(self):
        """F2/F21: 仅任务变更失败回退不误删仍有效的 current 指针, 并重启旧 daemon。"""
        self.task_state = "absent"
        self.register_error = hi.InstallError("task_register_failed", "假注册失败")
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "task_register_failed")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertNotIn("deploy", self.order)
        self.assertNotIn("pointer", self.order)
        self.assertEqual(self.start_calls, 1)
        self.assertTrue(self.running)
        self.assertNotIn("cleanup", self.order)

    def test_rollback_write_current_failure_keeps_original_error(self):
        """F9: 回切写指针失败不顶替原始异常, 且仍尽力执行 _start_task 重启旧 daemon。"""
        real_write = self._real_write_current
        self.write_current_calls = 0

        def _flaky_write(root, name):
            self.write_current_calls += 1
            if self.write_current_calls == 2:
                raise hi.InstallError("corrupt_install", "假回切写指针失败")
            return real_write(root, name)

        self.stack.enter_context(mock.patch.object(hi, "write_current", side_effect=_flaky_write))
        # 计划 §03 C-4: 切指针在 d 步, 故原始失败注入在 d 步健康后启 daemon 失败(daemon_start_failed),
        # 回切(第 2 次 write_current)失败收集进 rollback_errors, 不顶替原始异常码
        self.start_result = False
        with mock.patch.object(hi, "_write_warning_file", wraps=hi._write_warning_file) as warn:
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "daemon_start_failed", "原始异常未被回切失败顶替")
        self.assertEqual(self.write_current_calls, 2)
        self.assertEqual(self.start_calls, 2)
        self.assertTrue(warn.called)
        self.assertIn("回切活动版本指针失败", warn.call_args.kwargs["extra"]["rollback_errors"][0])

    def test_elevated_stop_uses_live_task_state(self):
        """F16: 提权侧停 daemon 以实时 _task_state() 为准, 不用 UAC 弹窗前父进程快照。"""
        self.task_state = "present"
        payload = self._tx_payload(self._make_variant())
        payload["task_exists"] = False
        hi._apply_install_tx(payload)
        self.assertEqual(self.stop_task_exists_args, [True], "传实时任务面 present 而非载荷快照 False")

    def test_deploy_hardens_versions_container_acl(self):
        """F15: install-tx 部署对 versions 容器自身加固 ACL, 与 harden_layout_acl 一致。"""
        acl_targets = []
        real_protected = lambda p, sddl: acl_targets.append(str(p))
        self.stack.enter_context(mock.patch.object(hi, "_apply_protected_acl", side_effect=real_protected))
        self.install(source_dir=str(self._make_variant()))
        self.assertIn(str(hi.versions_dir(self.root)), acl_targets)

    def test_launcher_rejects_junction_version_dir(self):
        """F17: 固定启动器 _verify_version_dir 拒绝 Windows junction 与符号链接。"""
        ns = {"__name__": "launcher_probe"}
        exec(compile(hi.LAUNCHER_SOURCE, "host_daemon_launcher", "exec"), ns)

        class _FakeJunction:
            def is_symlink(self):
                return False

            def is_junction(self):
                return True

            def is_dir(self):
                return True

        with self.assertRaises(RuntimeError) as ctx:
            ns["_verify_version_dir"](_FakeJunction(), hi.version_dir_name(hi.RUNTIME_VERSION, "a" * 64))
        self.assertIn("链接", str(ctx.exception))

    def test_pinned_versions_guard_rejects_replaced_versions(self):
        """F12/F14: versions 被替换为联接/符号链接时固定句柄复核抛 unsafe_path。"""
        versions = hi.versions_dir(self.root)
        check = hi._pinned_versions_guard(versions)
        check()
        outside = self.base / "outside-versions"
        outside.mkdir(exist_ok=True)
        backup = self.base / "versions-moved"
        versions.rename(backup)
        try:
            os.symlink(outside, versions, target_is_directory=True)
        except OSError:
            versions.rename(backup)
            self.skipTest("当前环境不允许创建目录符号链接")
        with self.assertRaises(hi.InstallError) as ctx:
            check()
        self.assertEqual(ctx.exception.code, "unsafe_path")

    def test_symlink_in_versions_reported_residual_not_followed(self):
        """F25: versions/ 下符号链接/联接条目记 residual 不跟随删除, 新指针保持有效。"""
        link = hi.versions_dir(self.root) / "1.2.3-abcdef12"
        outside = self.base / "outside-link"
        outside.mkdir(exist_ok=True)
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError:
            self.skipTest("当前环境不允许创建目录符号链接")
        result = self.install(source_dir=str(self._make_variant()))
        self.assertTrue((outside / "keep.txt").is_file())
        self.assertIn(str(link), result["runtime_backup_residual"])
        self.assertEqual(hi.read_current(self.root), hi.resolve_active_version(self.root)["name"])

    def test_health_probe_creates_probes_session_without_active_sessions(self):
        """F3/F31: 无活跃会话时以唯一 session_id 建立专用探针会话, finally 可吊销。"""
        self.assertEqual(host_state.SessionStore(self.data).list_sessions(), [])
        token, sid = hi._health_status_token(self.data)
        self.assertTrue(token)
        self.assertTrue(sid.startswith(hi._HEALTH_PROBE_SESSION_ID_PREFIX))
        sessions = host_state.SessionStore(self.data).list_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["token"], token)
        hi._health_end_session(self.data, sid)
        self.assertEqual(host_state.SessionStore(self.data).list_sessions(), [])

    def test_health_probe_rejects_medium_il_peer_and_pid_mismatch(self):
        """F13/F10: 健康探测核验服务端 High IL 与 status PID 一致, 并附带进程创建时间。"""
        resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
            "protocol_version": hi.PROTOCOL_VERSION, "daemon_pid": 4242,
        }
        identity = {"pid": 4242, "creation_time": 123456, "integrity_level": 0x3000}

        def _fake_control(op, *, allow_start=True, on_connect=None, **fields):
            self.assertEqual(op, "status")
            on_connect(object())
            return dict(resp)

        with mock.patch.object(hi, "_health_status_token", return_value=("probe-token", "")), \
                mock.patch.object(hi.host_client, "control", side_effect=_fake_control), \
                mock.patch.object(hi.host_protocol, "pipe_server_identity", side_effect=lambda c: identity):
            ok_resp = self._real_health_probe(self.root, self.data)
            self.assertTrue(ok_resp["ok"])
            self.assertEqual(ok_resp["daemon_created"], 123456)
            self.assertEqual(ok_resp["daemon_integrity_level"], 0x3000)
            identity["integrity_level"] = 0x2000  # Medium IL 伪造管道
            denied = self._real_health_probe(self.root, self.data)
            self.assertFalse(denied["ok"])
            self.assertIn("完整性级别不足", denied["message"])
            identity["integrity_level"] = 0x3000
            identity["pid"] = 9999  # status 回读 PID 与服务端不一致
            resp["daemon_pid"] = 4242
            mismatch = self._real_health_probe(self.root, self.data)
            self.assertFalse(mismatch["ok"])
            self.assertEqual(mismatch["code"], "pipe_peer_mismatch")

    def test_await_health_pid_reuse_identity_detected(self):
        """F10: 同 PID 但创建时间变化(PID 复用/崩溃重启)时健康窗口重置并拒绝提交。"""
        calls = []

        def _probe(*a, **k):
            calls.append(1)
            return {"ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION,
                    "protocol_version": hi.PROTOCOL_VERSION,                     "daemon_pid": 4242,
                    "daemon_created": 100 if len(calls) % 2 else 200}

        with mock.patch.object(hi, "_health_probe", side_effect=_probe):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._await_health(self.root, self.data, expected_version=hi.RUNTIME_VERSION,
                                 expected_protocol=hi.PROTOCOL_VERSION,
                                 window=0.02, poll=0.005, start_timeout=0.06)
        self.assertEqual(ctx.exception.code, "health_check_failed")
        self.assertIn("崩溃重启", str(ctx.exception))

    # ---------------------------------------------------------- r2 12 条修复回归用例

    def test_first_versions_acl_guarded_by_check_versions(self):
        """F26/F32: 首个 versions 容器 ACL 加固紧邻前先 check_versions()。"""
        events = []
        real_guard = hi._pinned_versions_guard

        def _spy_guard(versions):
            check = real_guard(versions)

            def _checked():
                events.append(("check", str(versions)))
                return check()

            return _checked

        versions_str = str(hi.versions_dir(self.root))
        with mock.patch.object(hi, "_pinned_versions_guard", side_effect=_spy_guard), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, sddl: events.append(("acl", str(p)))):
            self.install(source_dir=str(self._make_variant()))
        first_acl = next(i for i, e in enumerate(events) if e == ("acl", versions_str))
        self.assertGreater(first_acl, 0)
        self.assertEqual(events[first_acl - 1], ("check", versions_str))

    def test_except_cleanup_stage_guarded_by_check_versions(self):
        """F27: 部署异常清理删 stage 前复核 versions 身份并经 _remove_tree_under 约束。"""
        events = []
        real_guard = hi._pinned_versions_guard
        real_remove = hi._remove_tree_under

        def _spy_guard(versions):
            check = real_guard(versions)

            def _checked():
                events.append("check")
                return check()

            return _checked

        def _spy_remove(base, target):
            events.append("remove")
            return real_remove(base, target)

        with mock.patch.object(hi, "_pinned_versions_guard", side_effect=_spy_guard), \
                mock.patch.object(hi, "_harden_tree_acl", side_effect=hi.InstallError("acl_failed", "假失败")), \
                mock.patch.object(hi, "_remove_tree_under", side_effect=_spy_remove):
            with self.assertRaises(hi.InstallError):
                hi._apply_install_tx(self._tx_payload(self._make_variant()))
        self.assertIn("remove", events)
        self.assertEqual(events[events.index("remove") - 1], "check")

    def test_check_versions_blocks_deploy_privileged_ops(self):
        """F37/F26: 运行期注入 check_versions 抛 unsafe_path 阻断提权写/重命名, 指针不切。"""
        calls = {"n": 0}
        real_guard = hi._pinned_versions_guard

        def _flaky_guard(versions):
            check = real_guard(versions)

            def _checked():
                calls["n"] += 1
                if calls["n"] >= 3:
                    raise hi.InstallError("unsafe_path", "假 versions 被替换")
                return check()

            return _checked

        with mock.patch.object(hi, "_pinned_versions_guard", side_effect=_flaky_guard):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install(source_dir=str(self._make_variant()))
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertEqual(hi.read_current(self.root), self.baseline_name)
        self.assertNotIn("pointer", self.order)
        # 计划 §03 C-4 a: 部署阶段失败发生在停 daemon 之后, 回滚拉起旧 daemon 一次
        self.assertEqual(self.start_calls, 1)

    def test_deferred_delete_uses_physical_path_and_guard(self):
        """F28/F37: 延迟删除登记 FinalPath 物理路径; 物理路径越界时不调用 _schedule_delete_on_reboot。"""
        older = self._add_older_version_dir()
        self.remove_error = hi.InstallError("remove_failed", "假占用")
        self.schedule_delete = True
        result = self.install(source_dir=str(self._make_variant()))
        self.assertEqual(len(result["runtime_backup_residual"]), 1)
        self.assertEqual(len(self.deferred_paths), 1)
        self.assertEqual(os.path.normcase(self.deferred_paths[0]),
                         os.path.normcase(os.path.realpath(str(older))))

        self.deferred_paths.clear()
        older2 = self._add_older_version_dir(version="0.8.8", tag="older2")
        with mock.patch.object(hi, "_physical_path_under_versions",
                               side_effect=hi.InstallError("unsafe_path", "假越界")):
            result2 = self.install(source_dir=str(self._make_variant(tag="variant2")))
        self.assertEqual(self.deferred_paths, [])
        self.assertIn(older2.name, result2["runtime_backup_residual"][0])

    def test_probe_session_root_rejects_junction(self):
        """F29: .install-health-probe 预置为符号链接/联接时拒绝, 不建 .commands。"""
        # 计划 §03 C1: 健康探针假根移到 data_dir/sessions/.install-health-probe
        probe = self.data / "sessions" / ".install-health-probe"
        probe.parent.mkdir(parents=True, exist_ok=True)
        outside = self.base / "outside-probe"
        outside.mkdir(exist_ok=True)
        try:
            os.symlink(outside, probe, target_is_directory=True)
        except OSError:
            self.skipTest("当前环境不允许创建目录符号链接")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._probe_session_root(self.data)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertFalse((outside / ".commands").exists())

    def test_health_window_budget_below_elevate_timeout(self):
        """F30: 健康窗口最坏预算严格小于提权超时, 越界值回退默认。"""
        self.assertLess(hi._health_worst_case(hi.HEALTH_WINDOW_MAX_SECONDS), hi.ELEVATE_TIMEOUT_SECONDS)
        with mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: str(hi.HEALTH_WINDOW_MAX_SECONDS)}):
            window, poll, start = self._real_health_window_params()
        self.assertEqual(window, hi.HEALTH_WINDOW_MAX_SECONDS)
        self.assertLess(start + window + hi.HEALTH_WINDOW_MARGIN_SECONDS, hi.ELEVATE_TIMEOUT_SECONDS)
        with mock.patch.dict(os.environ, {hi.HEALTH_WINDOW_ENV: str(hi.HEALTH_WINDOW_MAX_SECONDS + 1)}):
            window, poll, start = self._real_health_window_params()
        self.assertEqual(window, hi.HEALTH_WINDOW_SECONDS)

    def test_health_status_token_failure_and_bad_response(self):
        """F37: 探针会话失败显式上抛并归一为 pipe_unavailable; 非 dict 响应归一为 bad_response。"""
        with mock.patch.object(hi.host_state.SessionStore, "ensure_session",
                               side_effect=RuntimeError("假会话故障")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._health_status_token(self.data)
            self.assertEqual(ctx.exception.code, "probe_session_failed")
            probe = self._real_health_probe(self.root, self.data)
            self.assertFalse(probe["ok"])
            self.assertEqual(probe["code"], "pipe_unavailable")
            self.assertIn("假会话故障", probe["message"])
        with mock.patch.object(hi, "_health_status_token", return_value=("tok", "sid")), \
                mock.patch.object(hi.host_client, "control", return_value=["not", "dict"]):
            self.assertEqual(self._real_health_probe(self.root, self.data)["code"], "bad_response")

    def test_task_only_change_reports_daemon_stop_and_start(self):
        """F35: 仅任务变更时父子口径一致, 如实回报 daemon_stopped/start_attempted/started。"""
        self.task_state = "absent"
        self.running = True
        result = self.install()
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["daemon_stopped"])
        self.assertTrue(result["daemon_start_attempted"])
        self.assertTrue(result["daemon_started"])
        self.assertTrue(result["daemon_running"])

    def test_deploy_reuses_selfconsistent_target_without_stage(self):
        """F36: 同名目标自洽时直接复用, 不建 stage/不 rename。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        spec = hi._task_definition(self.root, self.data)
        staged = Path(payload["staged_dir"])
        with mock.patch.object(hi, "RUNTIME_VERSION", hi.RUNTIME_VERSION):
            self._real_deploy(self.root, staged, payload["files"], payload["version_name"], spec,
                              now=hi._now_iso(), installed_at=hi._now_iso(),
                              data_dir=self.data, task_signature="")
        with mock.patch.object(hi, "_write_file_exclusive",
                               side_effect=AssertionError("不应写 stage")), \
                mock.patch.object(hi.os, "rename",
                                  side_effect=AssertionError("不应 rename")):
            target = self._real_deploy(self.root, staged, payload["files"], payload["version_name"], spec,
                                       now=hi._now_iso(), installed_at=hi._now_iso(),
                                       data_dir=self.data, task_signature="")
        self.assertEqual(target, hi.version_dir(self.root, payload["version_name"]))

    def test_deploy_backup_restore_failure_reports_backup_path(self):
        """F36: os.rename(backup, target) 恢复失败时异常消息含 backup 绝对路径。"""
        variant = self._make_variant()
        payload = self._tx_payload(variant)
        target = hi.version_dir(self.root, payload["version_name"])
        target.mkdir(parents=True, exist_ok=True)
        (target / "stray.py").write_text("# stray\n", encoding="utf-8")  # 破坏自洽, 强制走 stage+rename
        real_rename = os.rename
        backups = []

        def _flaky_rename(src, dst):
            s = str(src)
            if ".version-old." in s:
                backups.append(s)
                raise OSError("假恢复失败")
            if ".stage.version." in s and ".version-old." not in s:
                raise OSError("假 stage->target 失败")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "rename", side_effect=_flaky_rename):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "version_deploy_failed")
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0], str(ctx.exception))


class ContractCleanupTests(InstallTxTests):
    """contract-cleanup: 对外契约兼容(resolver 接缝闭合) + 卸载规范路径全集 + 旧扁平兼容。"""

    def run_capture(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def _assert_canonical_cleared(self):
        for path in (hi.runtime_dir(self.root), hi.current_path(self.root),
                     hi.versions_dir(self.root), hi.version_path(self.root)):
            self.assertFalse(path.exists() or path.is_symlink(), f"规范路径残留: {path}")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [], f"退役物残留: {leftovers}")

    def test_inspect_versioned_keeps_legacy_fields_and_adds_new(self):
        """新布局旧字段照旧(runtime_dir=活动版本目录的 runtime), 增量补 active_version/versions_kept/layout。"""
        info = self.inspect()
        for key in ("install_root", "runtime_dir", "data_dir", "version", "installed",
                    "runtime_state", "runtime_current", "task_state", "task_signature_matches",
                    "task_current", "task_command", "error"):
            self.assertIn(key, info)
        self.assertEqual(info["install_root"], str(self.root))
        self.assertEqual(info["runtime_dir"], str(hi.version_dir(self.root, self.baseline_name)))
        self.assertEqual(info["data_dir"], str(self.data))
        self.assertEqual(info["version"], hi.RUNTIME_VERSION)
        self.assertTrue(info["installed"])
        self.assertEqual(info["runtime_state"], "current")
        self.assertTrue(info["runtime_current"])
        self.assertEqual(info["task_state"], "present")
        self.assertTrue(info["task_signature_matches"])
        self.assertTrue(info["task_current"])
        self.assertIsNone(info["error"])
        self.assertEqual(info["active_version"], self.baseline_name)
        self.assertEqual(info["versions_kept"], [self.baseline_name])
        self.assertEqual(info["layout"], "versioned")

        older = self._add_older_version_dir().name
        info2 = self.inspect()
        self.assertEqual(info2["active_version"], self.baseline_name)
        self.assertEqual(info2["versions_kept"], sorted([self.baseline_name, older]))
        self.assertEqual(info2["runtime_dir"], str(hi.version_dir(self.root, self.baseline_name)))

    def test_inspect_versioned_ignores_corrupt_root_version_json(self):
        """migration 声明的接缝: 新布局 status/uninstall 全走 resolver, 不读根 version.json。"""
        (self.root / "version.json").write_text("{corrupt", encoding="utf-8")
        with mock.patch.object(hi, "read_version_marker", side_effect=AssertionError("新布局不应读根 version.json")):
            info = self.inspect()
        self.assertEqual(info["runtime_state"], "current")
        self.assertTrue(info["installed"])
        self.assertEqual(info["active_version"], self.baseline_name)
        self.assertIsNone(info["error"])
        with mock.patch.object(hi, "read_version_marker", side_effect=AssertionError("新布局不应读根 version.json")):
            result = self.uninstall()
        self.assertIsNone(result["marker_error"])
        self.assertTrue(result["versions_removed"])
        self.assertFalse((self.root / "version.json").exists())
        self._assert_canonical_cleared()

    def test_inspect_flat_layout_honest_contract(self):
        """旧扁平安装(尚未 B1 收养): status 诚实兼容、uninstall 正常卸载, 不误判 corrupt。"""
        self.uninstall()  # 清掉 setUp 的新布局基线, 还原为纯旧扁平安装
        self.install_flat_fixture()
        self.task_state = "present"
        info = self.inspect()
        self.assertEqual(info["layout"], "flat")
        self.assertIsNone(info["active_version"])
        self.assertEqual(info["versions_kept"], [])
        self.assertEqual(info["runtime_dir"], str(hi.runtime_dir(self.root)))
        self.assertEqual(info["version"], hi.RUNTIME_VERSION)
        self.assertTrue(info["installed"])
        self.assertEqual(info["runtime_state"], "current")
        self.assertTrue(info["task_signature_matches"])
        self.assertIsNone(info["error"])

        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertTrue(result["task_removed"])
        self.assertFalse(result["current_removed"])
        self.assertFalse(result["versions_removed"])
        self.assertFalse(hi.runtime_dir(self.root).exists())
        self.assertFalse(hi.version_path(self.root).exists())
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

    def test_uninstall_versioned_clears_canonical_path_set(self):
        """规范路径全集(runtime/current/versions/任务)由提权事务统一删除并复核清空。"""
        self.place_data()
        result = self.uninstall()
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["current_removed"])
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["marker_removed"])
        self.assertTrue(result["task_removed"])
        self.assertEqual(result["task_state"], "absent")
        self.assertEqual(result["active_version"], self.baseline_name)
        self.assertEqual(result["versions_kept"], [self.baseline_name])
        self.assertEqual(result["data_state"], "preserved")
        self._assert_canonical_cleared()
        self.assertTrue((self.data / "sessions" / "sessions.txt").is_file())

    def test_uninstall_versioned_clears_canonical_and_reinstall_fresh(self):
        """卸载无 <root>/runtime 残留, 下次 install 走版本事务而非 B1 误判旧扁平布局。"""
        self.uninstall()
        self._assert_canonical_cleared()
        result = self.install()
        expected = hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"])
        self.assertNotIn("adopted_name", result)
        self.assertEqual(hi.resolve_active_version(self.root)["name"], expected)
        self.assertTrue(hi.launcher_path(self.root).is_file())
        self.assertEqual(hi.read_current(self.root), expected)

    def test_uninstall_versioned_purge_data_boundary(self):
        """purge_data 仍只清 sessions/jobs/logs; 版本目录删除属常规动作不受其控制, 数据边界守恒。"""
        self.place_data()
        result = self.uninstall(purge_data=True)
        self.assertEqual(result["data_state"], "purged")
        self.assertEqual(len(result["purged_dirs"]), 3)
        for name in ("sessions", "jobs", "logs"):
            self.assertFalse((self.data / name).exists(), name)
        self.assertTrue((self.data / "other.txt").is_file())
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["current_removed"])
        self._assert_canonical_cleared()

    def test_uninstall_versioned_without_purge_keeps_data(self):
        """默认卸载不 purge 也删规范路径全集, 数据原样保留。"""
        self.place_data()
        result = self.uninstall(purge_data=False)
        self.assertEqual(result["data_state"], "preserved")
        self.assertEqual(result["purged_dirs"], [])
        self.assertTrue(result["versions_removed"])
        self._assert_canonical_cleared()
        for name in ("sessions", "jobs", "logs"):
            self.assertTrue((self.data / name / f"{name}.txt").is_file(), name)

    def test_uninstall_versioned_task_delete_failure_rolls_back_full_set(self):
        """提交点前失败: 规范路径全集逆序回滚 + 恢复 daemon, 不留半卸载态。"""
        self.running = True
        self.task_state = "present"
        launcher_before = hi.launcher_path(self.root).read_bytes()
        current_before = hi.read_current(self.root)
        probe_states = iter(["present", "unknown", "present"])

        def _delete_noop():
            self.delete_calls += 1

        with mock.patch.object(hi, "_task_state", side_effect=lambda: next(probe_states, "present")), \
                mock.patch.object(hi, "_delete_task", side_effect=_delete_noop):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertEqual(hi.read_current(self.root), current_before)
        self.assertEqual(hi.launcher_path(self.root).read_bytes(), launcher_before)
        self.assertTrue(hi.version_dir(self.root, self.baseline_name).is_dir())
        self.assertEqual(hi.resolve_active_version(self.root)["name"], self.baseline_name)
        self.assertEqual(self.task_state, "present")
        leftovers = [p.name for p in self.root.iterdir() if ".uninstalling." in p.name]
        self.assertEqual(leftovers, [])

    def test_uninstall_versioned_deferred_delete_reports_and_clears_canonical(self):
        """F20: 占用 -> os.rmdir WinError 32 -> 真实 _discard_committed_path -> _schedule_delete_on_reboot
        -> deferred/warnings 落盘的真实集成链路, 规范路径全清空。"""
        self.schedule_delete = True
        real_rmdir = hi.os.rmdir
        real_write_warning = hi._write_warning_file
        warning_payloads: list[dict] = []

        def _rmdir(path):
            if ".versions.uninstalling." in str(path):
                raise _winerror_oserror(32, "目录仍被占用")
            return real_rmdir(path)

        def _spy_write_warning(payload, warnings, extra=None):
            real_write_warning(payload, warnings, extra=extra)
            warning_payloads.append(hi._read_warning_payload(payload))

        with mock.patch.object(hi.os, "rmdir", side_effect=_rmdir), \
                mock.patch.object(hi, "_write_warning_file", side_effect=_spy_write_warning):
            result = self.uninstall()
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["task_removed"])
        self.assertTrue(self.deferred_paths)
        self.assertTrue(any(".versions.uninstalling." in p for p in result["cleanup_deferred"]))
        self.assertEqual(result["cleanup_residual"], [])
        self.assertTrue(warning_payloads)
        self.assertTrue(any("重启后删除" in w for w in warning_payloads[0].get("warnings", [])))
        self.assertTrue(any(".versions.uninstalling." in p
                            for p in warning_payloads[0].get("cleanup_deferred", [])))
        self.assertEqual(self.task_state, "absent")
        for path in (hi.runtime_dir(self.root), hi.current_path(self.root),
                     hi.versions_dir(self.root), hi.version_path(self.root)):
            self.assertFalse(path.exists() or path.is_symlink(), f"规范路径残留: {path}")

    def test_uninstall_versioned_rejects_links_before_stopping_daemon(self):
        """current/versions 为符号链接时先拒 unsafe_path, 不先停 daemon。"""
        self.running = True
        outside = self.base / "outside"
        outside.mkdir()
        for target in (hi.current_path(self.root), hi.versions_dir(self.root)):
            with self.subTest(target=target.name):
                backup = self.base / f"backup-{target.name}"
                target.rename(backup)
                target.symlink_to(outside, target_is_directory=True)
                self.running = True
                self.stop_calls = 0
                try:
                    with self.assertRaises(hi.InstallError) as ctx:
                        self.uninstall()
                    self.assertEqual(ctx.exception.code, "unsafe_path")
                    self.assertEqual(self.stop_calls, 0)
                    self.assertTrue(self.running)
                finally:
                    target.unlink()
                    backup.rename(target)

    def test_uninstall_versioned_corrupt_pointer_still_cleans_canonical(self):
        """指针损坏时 status 诚实报 corrupt, 卸载仍清空规范路径全集。"""
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        info = self.inspect()
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertEqual(info["layout"], "versioned")
        self.assertIsNone(info["active_version"])
        self.assertEqual(info["versions_kept"], [self.baseline_name])
        self.assertIn("活动版本指针格式非法", info["error"] or "")
        result = self.uninstall()
        self.assertIsNotNone(result["marker_error"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["current_removed"])
        self.assertTrue(result["versions_removed"])
        self._assert_canonical_cleared()
        # 损坏布局下 purge 根外数据目录仍须明确拒绝
        self._setup_baseline()
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.uninstall(str(self.root), environ={"COMMANDS_HOST_DATA_DIR": str(self.base / "outside-data")},
                         purge_data=True)
        self.assertEqual(ctx.exception.code, "purge_refused")

    def test_apply_uninstall_payload_rejects_invalid_purge_before_renames(self):
        """非法 purge 载荷在任何规范路径/任务改动之前报 bad_payload。"""
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "purge": True,
            "data_dir": str(self.data),
            "purge_targets": ["../escape"],
        }
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "bad_payload")
        self.assertTrue(hi.runtime_dir(self.root).is_dir())
        self.assertTrue(hi.current_path(self.root).is_file())
        self.assertTrue(hi.versions_dir(self.root).is_dir())
        self.assertEqual(self.task_state, "present")
        self.assertEqual(self.delete_calls, 0)

    def test_cli_status_and_uninstall_versioned_contract(self):
        """host.status/host.uninstall 输出旧字段兼容 + 增量补 active_version/versions_kept/current/versions。"""
        status_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "queue": {"running": [], "queued": []}, "active_jobs": [],
        }
        real_manifest = hi.build_source_manifest
        with mock.patch.object(hi, "build_source_manifest", side_effect=lambda *a, **k: real_manifest(str(self.src))), \
                mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            rc, out = self.run_capture(cli.cmd_status, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"install_root={self.root}", out)
        self.assertIn(f"installed=yes version={hi.RUNTIME_VERSION}", out)
        self.assertIn("runtime=current", out)
        self.assertIn("task=present", out)
        self.assertIn(f"active_version={self.baseline_name}", out)
        self.assertIn(f"versions_kept={self.baseline_name}", out)

        rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
        self.assertEqual(rc, 0, out)
        self.assertIn("runtime=removed", out)
        self.assertIn("marker=removed", out)
        self.assertIn(f"task={hi.TASK_NAME} removed", out)
        self.assertIn("data=preserved", out)
        self.assertIn("current=removed versions=removed", out)
        self._assert_canonical_cleared()

    def _elevated_uninstall_payload(self, **overrides):
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "error_path": str(self.root / ".test-error.json"),
            "warning_path": str(self.root / ".test-warning.json"),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "stop_daemon": False,
            "purge": False,
            "data_dir": str(self.data),
        }
        payload.update(overrides)
        return payload

    def test_apply_uninstall_verification_failure_after_commit_no_rollback(self):
        """F12/F4/F7: 提权侧提交点后规范路径复核失败抛 remove_failed, 登记延迟删除/告警且不回滚。"""
        self.running = True
        self.task_state = "present"
        payload = self._elevated_uninstall_payload()
        rename_calls = []
        real_rename_with_retry = hi._rename_with_retry
        deferred: list[str] = []

        def _spy_rename_with_retry(src, dst, **kwargs):
            rename_calls.append((str(src), str(dst)))
            return real_rename_with_retry(src, dst, **kwargs)

        with mock.patch.object(hi.os, "rename", return_value=None), \
                mock.patch.object(hi, "_rename_with_retry", side_effect=_spy_rename_with_retry), \
                mock.patch.object(hi, "_schedule_delete_on_reboot",
                                  side_effect=lambda p: (deferred.append(str(p)), True)[1]):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("规范路径删除后仍存在", str(ctx.exception))
        self.assertEqual(len(rename_calls), 3, "提交后复核失败不得逆序回滚 rename")
        self.assertEqual(self.task_state, "absent")
        self.assertEqual(self.start_calls, 0, "提交后失败不得重启 daemon")
        self.assertEqual(len(deferred), 3, "规范路径全集的残留均应登记延迟删除")
        warning = hi._read_warning_payload(payload)
        self.assertEqual(len(warning.get("cleanup_deferred", [])), 3)

    def test_uninstall_parent_verification_failure_covers_recreated_canonical(self):
        """F12/F8: 父侧复核覆盖窗口内重建的规范路径(如 runtime), 抛 remove_failed 且不吞。"""
        self.running = True
        self.task_state = "present"

        def _fake_apply(_payload):
            for path in hi._canonical_uninstall_paths(self.root).values():
                if path.is_dir():
                    hi.shutil.rmtree(path)
                elif path.exists() or path.is_symlink():
                    path.unlink()
            hi.runtime_dir(self.root).mkdir()
            self.task_state = "absent"
            return {"task_removed": True}

        with mock.patch.object(hi, "_invoke_apply", side_effect=_fake_apply):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("规范路径删除后仍存在(runtime)", str(ctx.exception))
        self.assertEqual(self.task_state, "absent")
        self.assertEqual(self.start_calls, 0)

    def test_uninstall_versioned_rejects_links_inside_versions_tree(self):
        """F13/F3: versions 树内链接条目在父子两侧均报 unsafe_path, 不先停 daemon 且 victim 完好。"""
        outside = self.base / "outside-victim"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        link = hi.versions_dir(self.root) / "escape"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        try:
            self.running = True
            self.stop_calls = 0
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(self.stop_calls, 0)
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
            with self.assertRaises(hi.InstallError) as ctx2:
                hi.apply_payload(self._elevated_uninstall_payload())
            self.assertEqual(ctx2.exception.code, "unsafe_path")
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            link.unlink()

    def test_uninstall_versions_iterdir_oserror_maps_unsafe_path(self):
        """F9: versions.iterdir() 的 OSError 在父子两侧归一为 unsafe_path, 不裸抛 OSError。"""
        with mock.patch.object(hi.Path, "iterdir", side_effect=OSError("denied")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        with mock.patch.object(hi.Path, "iterdir", side_effect=OSError("denied")):
            with self.assertRaises(hi.InstallError) as ctx2:
                hi.apply_payload(self._elevated_uninstall_payload())
        self.assertEqual(ctx2.exception.code, "unsafe_path")

    def test_discard_committed_path_deletes_child_links_without_following(self):
        """F14/F1/F5/F6: 退役物树内子项链接按链接本身删除并剪枝, victim 完好; junction 用 os.rmdir。"""
        outside = self.base / "victim-outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        trash = self.root / f".versions.uninstalling.test-{os.getpid()}"
        trash.mkdir()
        (trash / "real.txt").write_text("del", encoding="utf-8")
        sub = trash / "sub"
        sub.mkdir()
        (sub / "deep.txt").write_text("del", encoding="utf-8")
        symlink = trash / "escape"
        nested_link = sub / "nested-escape"
        try:
            symlink.symlink_to(outside, target_is_directory=True)
            nested_link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        deferred, residual = hi._discard_committed_path(trash)
        self.assertEqual(deferred, [])
        self.assertEqual(residual, [])
        self.assertFalse(trash.exists())
        self.assertTrue((outside / "keep.txt").is_file())
        calls = {"rmdir": [], "remove": []}
        with mock.patch.object(hi.os, "rmdir", side_effect=lambda p: calls["rmdir"].append(str(p))), \
                mock.patch.object(hi.os, "remove", side_effect=lambda p: calls["remove"].append(str(p))):
            hi._dispose_path(Path("any-junction"), is_dir=True)
            hi._dispose_path(Path("any-symlink"), is_dir=False)
        self.assertEqual(calls["rmdir"], ["any-junction"])
        self.assertEqual(calls["remove"], ["any-symlink"])

    def test_sweep_stale_uninstall_trash_does_not_follow_links(self):
        """F2: 提权事务开头清扫同名 junction/符号链接只删链接本身, 不跟随到树外。"""
        outside = self.base / "outside-sweep"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        link = self.root / f".versions.uninstalling.planted-{os.getpid()}"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        deferred, residual = hi._sweep_stale_uninstall_trash(self.root)
        self.assertEqual(deferred, [])
        self.assertEqual(residual, [])
        self.assertFalse(link.exists() or link.is_symlink())
        self.assertTrue((outside / "keep.txt").is_file())

    def test_cli_status_and_uninstall_incremental_branches(self):
        """F16/F10: versions_kept 空兜底、active_version 缺省、layout 降级提示与 current/versions 组合。"""
        status_resp = {
            "ok": True, "code": "ok", "runtime_version": hi.RUNTIME_VERSION, "daemon_pid": 88,
            "queue": {"running": [], "queued": []}, "active_jobs": [],
        }
        cases = [
            ({"active_version": None, "versions_kept": [], "layout": "versioned"},
             "versions_kept=- layout=versioned", "install_note=活动版本指针不可用"),
            ({"active_version": None, "versions_kept": ["v1"], "layout": "versioned"},
             "versions_kept=v1 layout=versioned", "install_note=活动版本指针不可用"),
            ({"active_version": "v1", "versions_kept": [], "layout": "versioned"},
             "active_version=v1 versions_kept=- layout=versioned", None),
            ({"active_version": None, "versions_kept": [], "layout": "missing"},
             "versions_kept=- layout=missing", None),
        ]
        with mock.patch.object(cli, "_require_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp):
            for info, expected, note in cases:
                with self.subTest(info=info):
                    with mock.patch.object(cli, "_install_info", return_value=info):
                        rc, out = self.run_capture(cli.cmd_status, str(self.root))
                    self.assertEqual(rc, 0, out)
                    self.assertIn(expected, out)
                    if note:
                        self.assertIn(note, out)
                    else:
                        self.assertNotIn("install_note=活动版本指针不可用", out)
                    if not info["active_version"]:
                        self.assertNotIn("active_version=", out)
        for cur, vers in ((True, False), (False, True), (False, False)):
            with self.subTest(current_removed=cur, versions_removed=vers):
                result = {
                    "install_root": str(self.root), "runtime_removed": False,
                    "marker_removed": False, "task_state": "absent", "task_removed": False,
                    "data_state": "preserved", "data_dir": str(self.data),
                    "current_removed": cur, "versions_removed": vers,
                }
                with mock.patch.object(hi, "uninstall", return_value=result):
                    rc, out = self.run_capture(cli.cmd_uninstall, str(self.root))
                self.assertEqual(rc, 0, out)
                if cur or vers:
                    self.assertIn(f"current={'removed' if cur else 'absent'} "
                                  f"versions={'removed' if vers else 'absent'}", out)
                else:
                    self.assertNotIn("current=", out)
                    self.assertNotIn("versions=", out)

    def test_versions_kept_filters_invalid_names_links_and_oserror(self):
        """F17: _versions_kept 排除非法命名/文件/链接, OSError 兜底 [] 且 inspect missing 默认值固定。"""
        versions = hi.versions_dir(self.root)
        (versions / "not-a-version").mkdir()
        (versions / "1.0.1-aaaaaaaa").write_text("file", encoding="utf-8")
        outside = self.base / "versions-outside"
        outside.mkdir()
        try:
            (versions / "2.0.0-bbbbbbbb").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        self.assertEqual(hi._versions_kept(self.root), [self.baseline_name])
        self.assertEqual(self.inspect()["versions_kept"], [self.baseline_name])
        with mock.patch.object(hi.Path, "iterdir", side_effect=OSError("denied")):
            self.assertEqual(hi._versions_kept(self.root), [])
        info = hi.inspect_install(str(self.base / "missing-root"), environ=self.env, check_task=False)
        self.assertEqual(info["layout"], "missing")
        self.assertIsNone(info["active_version"])
        self.assertEqual(info["versions_kept"], [])

    def test_inspect_launcher_error_survives_combined_marker_and_pointer_faults(self):
        """F21: 启动器损坏叠加 current 指针损坏与活动版本 marker 篡改时 error 仍含「固定启动器」。"""
        hi.launcher_path(self.root).write_text("# tampered\n", encoding="utf-8")
        hi.current_path(self.root).write_text("bad-name\n", encoding="utf-8")
        (hi.version_dir(self.root, self.baseline_name) / hi.VERSION_FILENAME).write_text(
            "{corrupt", encoding="utf-8"
        )
        info = self.inspect()
        self.assertEqual(info["runtime_state"], "corrupt")
        self.assertIn("固定启动器", info["error"] or "")

    def test_apply_uninstall_pinning_failure_on_versions_replacement(self):
        """F27: versions 在 _pinned_versions_guard 与 rename 之间被换成树外链接, check 抛 unsafe_path 零改名。"""
        outside = self.base / "outside-pin"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        versions = hi.versions_dir(self.root)
        backup = self.base / "versions-backup"
        rename_calls = []

        def _plant_junction_on_sweep(root):
            versions.rename(backup)
            versions.symlink_to(outside, target_is_directory=True)
            return [], []

        real_rename = hi.os.rename

        def _spy_rename(src, dst, **kwargs):
            rename_calls.append((str(src), str(dst)))
            return real_rename(src, dst)

        try:
            with mock.patch.object(hi, "_sweep_stale_uninstall_trash", side_effect=_plant_junction_on_sweep), \
                    mock.patch.object(hi.os, "rename", side_effect=_spy_rename):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(self._elevated_uninstall_payload())
            self.assertEqual(ctx.exception.code, "unsafe_path")
            trash_renames = [call for call in rename_calls if ".uninstalling." in call[1]]
            self.assertEqual(trash_renames, [], "钉扎失败应零退役物 rename")
            self.assertEqual(self.delete_calls, 0)
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            if versions.is_symlink():
                versions.unlink()
            if backup.exists():
                backup.rename(versions)

    def test_apply_uninstall_post_rename_trash_link_rolls_back(self):
        """F27: rename 后 trash[key] 为链接时复核抛 unsafe_path 并逆序回滚, 不删任务。"""
        outside = self.base / "outside-trash-link"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        real_rename = hi.os.rename
        planted = []

        def _rename_plant_link(src, dst):
            real_rename(src, dst)
            if "versions.uninstalling." in str(dst):
                hidden = self.base / "hidden-versions"
                real_rename(dst, hidden)
                os.symlink(outside, dst, target_is_directory=True)
                planted.append((Path(dst), hidden))

        try:
            with mock.patch.object(hi.os, "rename", side_effect=_rename_plant_link):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(self._elevated_uninstall_payload())
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(self.delete_calls, 0)
            self.assertEqual(self.task_state, "present")
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            for link, hidden in planted:
                if link.is_symlink():
                    link.unlink()
                if hidden.exists():
                    real_rename(hidden, link)
            # 回滚可能把 planted 符号链接 rename 回 versions, 复位为真实目录
            versions = hi.versions_dir(self.root)
            if versions.is_symlink():
                versions.unlink()
            backup = self.base / "versions-final-backup"
            if backup.exists():
                backup.rename(versions)

    def test_assert_tree_entries_safe_rejects_nested_links_and_link_base(self):
        """F28/F26: recursive=True 拒 versions/runtime 深层链接; base 本身为链接报 unsafe_path。"""
        outside = self.base / "outside-nested"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        self.running = True
        self.stop_calls = 0
        for label, link_path, payload in (
            ("versions-nested", hi.version_dir(self.root, self.baseline_name) / "sub" / "escape",
             self._elevated_uninstall_payload(stop_daemon=True, remove_runtime=False, remove_current=False,
                                              remove_marker=False, delete_task=False)),
            ("runtime", hi.runtime_dir(self.root) / "escape",
             self._elevated_uninstall_payload(stop_daemon=True, remove_versions=False, remove_current=False,
                                              remove_marker=False, delete_task=False)),
        ):
            with self.subTest(label=label):
                link_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    link_path.symlink_to(outside, target_is_directory=True)
                except (OSError, NotImplementedError):
                    self.skipTest("当前环境无创建符号链接权限")
                try:
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi.apply_payload(payload)
                    self.assertEqual(ctx.exception.code, "unsafe_path")
                    self.assertEqual(self.stop_calls, 0)
                    self.assertEqual(self.task_state, "present")
                    self.assertTrue((outside / "keep.txt").is_file())
                finally:
                    link_path.unlink()
        with self.subTest(label="link-base"):
            link = self.root / "link-base"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("当前环境无创建符号链接权限")
            try:
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._assert_tree_entries_safe(link, recursive=True)
                self.assertEqual(ctx.exception.code, "unsafe_path")
            finally:
                link.unlink()

    def test_link_is_dir_true_branch_disposes_via_rmdir(self):
        """F29: _link_is_dir 命中 junction(True) 时 _delete_tree 走 os.rmdir 即时删链接本身。"""
        outside = self.base / "outside-junction"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        trash = self.root / f".versions.uninstalling.junction-{os.getpid()}"
        trash.mkdir()
        junction = trash / "planted"
        try:
            junction.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无创建符号链接权限")
        rmdir_calls = []
        real_rmdir = hi.os.rmdir

        def _spy_rmdir(p):
            rmdir_calls.append(str(p))
            return real_rmdir(p)

        try:
            with mock.patch.object(hi.Path, "is_junction", autospec=True,
                                   side_effect=lambda self: self == junction), \
                    mock.patch.object(hi.os, "rmdir", side_effect=_spy_rmdir):
                self.assertTrue(hi._link_is_dir(junction))
                deferred, residual = hi._discard_committed_path(trash)
            self.assertEqual(deferred, [])
            self.assertEqual(residual, [])
            self.assertIn(str(junction), rmdir_calls)
            self.assertFalse(trash.exists())
            self.assertTrue((outside / "keep.txt").is_file())
        finally:
            if junction.is_symlink():
                junction.unlink()

    def test_apply_uninstall_verification_failure_residual_branch(self):
        """F31: 提交点后复核失败且延迟删除不可用时并入 cleanup_residual 与「未能删除」告警, 不回滚。"""
        self.running = True
        self.task_state = "present"
        payload = self._elevated_uninstall_payload()
        rename_calls = []
        real_rename_with_retry = hi._rename_with_retry

        def _spy_rename_with_retry(src, dst, **kwargs):
            rename_calls.append((str(src), str(dst)))
            return real_rename_with_retry(src, dst, **kwargs)

        with mock.patch.object(hi.os, "rename", return_value=None), \
                mock.patch.object(hi, "_rename_with_retry", side_effect=_spy_rename_with_retry), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=False):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(payload)
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertEqual(len(rename_calls), 3)
        self.assertEqual(self.task_state, "absent")
        self.assertEqual(self.start_calls, 0)
        warning = hi._read_warning_payload(payload)
        self.assertEqual(len(warning.get("cleanup_residual", [])), 3)
        self.assertTrue(any("未能删除" in w for w in warning.get("warnings", [])))

    def test_uninstall_warning_readback_on_postcommit_failure(self):
        """F25: 提交点后复核失败时父侧回读 warning_path 并把残留明细并入异常与告警。"""
        out = io.StringIO()
        with mock.patch.object(hi.os, "rename", return_value=None), \
                mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=True), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(hi.InstallError) as ctx:
                self.uninstall()
        self.assertEqual(ctx.exception.code, "remove_failed")
        self.assertIn("重启后删除", str(ctx.exception))
        self.assertIn("卸载残留明细", out.getvalue())

    def test_discard_committed_path_iterdir_oserror_fallback(self):
        """F32: _delete_tree 的 iterdir OSError fallback 走 _dispose_path 登记而不裸抛。"""
        trash = self.root / f".versions.uninstalling.iterdir-{os.getpid()}"
        trash.mkdir()
        sub = trash / "sub"
        sub.mkdir()
        (sub / "f.txt").write_text("x", encoding="utf-8")
        real_iterdir = hi.Path.iterdir
        deferred: list[str] = []

        def _iterdir(self):
            if Path(self) == sub:
                raise OSError("access denied")
            return real_iterdir(self)

        with mock.patch.object(hi.Path, "iterdir", autospec=True, side_effect=_iterdir), \
                mock.patch.object(hi, "_schedule_delete_on_reboot",
                                  side_effect=lambda p: (deferred.append(str(p)), True)[1]):
            d, r = hi._discard_committed_path(trash)
        self.assertEqual(r, [])
        self.assertTrue(any(str(sub) == p or sub.name in p for p in deferred + d))

    def test_discard_committed_path_physical_path_escape_blocked(self):
        """F22: 退役物树内节点物理路径越界时记 residual 且绝不删除树外 victim。"""
        outside = self.base / "outside-physical"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        trash = self.root / f".versions.uninstalling.phys-{os.getpid()}"
        trash.mkdir()
        real_under = hi._physical_path_under
        with mock.patch.object(hi, "_physical_path_under",
                               side_effect=lambda base, node, **k: real_under(base, node, **k)
                               if Path(node) != trash else (_ for _ in ()).throw(
                                   hi.InstallError("unsafe_path", "假越界"))):
            d, r = hi._discard_committed_path(trash)
        self.assertEqual(d, [])
        self.assertIn(str(trash), r)
        self.assertTrue((outside / "keep.txt").is_file())

    def test_dangling_junction_rejected_on_both_uninstall_sides(self):
        """F23/F24: 悬空 junction(exists/is_symlink 均 False) 在父子两侧均报 unsafe_path 且不停 daemon。"""
        outside = self.base / "nonexistent-dangling"
        cur = hi.current_path(self.root)
        cur.unlink()
        cur.symlink_to(outside, target_is_directory=True)
        self.running = True
        self.stop_calls = 0
        real_is_symlink = hi.Path.is_symlink
        real_is_junction = hi.Path.is_junction
        try:
            with mock.patch.object(hi.Path, "is_symlink", autospec=True,
                                   side_effect=lambda self: False if self == cur else real_is_symlink(self)), \
                    mock.patch.object(hi.Path, "is_junction", autospec=True,
                                      side_effect=lambda self: True if self == cur else real_is_junction(self)):
                self.assertFalse(cur.exists())
                with self.assertRaises(hi.InstallError) as ctx:
                    self.uninstall()
                self.assertEqual(ctx.exception.code, "unsafe_path")
                self.assertEqual(self.stop_calls, 0)
                self.assertEqual(self.task_state, "present")
            with mock.patch.object(hi.Path, "is_symlink", autospec=True,
                                   side_effect=lambda self: False if self == cur else real_is_symlink(self)), \
                    mock.patch.object(hi.Path, "is_junction", autospec=True,
                                      side_effect=lambda self: True if self == cur else real_is_junction(self)):
                with self.assertRaises(hi.InstallError) as ctx2:
                    hi.apply_payload(self._elevated_uninstall_payload())
                self.assertEqual(ctx2.exception.code, "unsafe_path")
                self.assertEqual(self.task_state, "present")
        finally:
            cur.unlink()

    def test_install_tx_rejects_current_and_versions_links(self):
        """F33: _install_tx_locked 拒 current/versions 符号链接与联接, corrupt_install 且零部署副作用。"""
        outside = self.base / "outside-install-tx"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        for target in (hi.current_path(self.root), hi.versions_dir(self.root)):
            with self.subTest(target=target.name):
                backup = self.base / f"backup-tx-{target.name}"
                target.rename(backup)
                try:
                    target.symlink_to(outside, target_is_directory=True)
                    self.order.clear()
                    self.xmls.clear()
                    with self.assertRaises(hi.InstallError) as ctx:
                        self.install(source_dir=str(self.src))
                    self.assertEqual(ctx.exception.code, "corrupt_install")
                    self.assertEqual(self.order, [])
                    self.assertEqual(self.xmls, [])
                    self.assertTrue((outside / "keep.txt").is_file())
                finally:
                    target.unlink()
                    backup.rename(target)
        # Windows junction 模拟: _is_link_or_junction 命中即拒
        with self.subTest(label="junction"):
            cur = hi.current_path(self.root)
            with mock.patch.object(hi, "_is_link_or_junction",
                                   side_effect=lambda p: Path(p) == cur):
                with self.assertRaises(hi.InstallError) as ctx:
                    self.install(source_dir=str(self.src))
                self.assertEqual(ctx.exception.code, "corrupt_install")


# ------------------------------------------------------------------ 自带 Python 运行时(runtime-copy)


class _FakeSelfCheckPopen:
    """_self_check_bundled_python 子进程桩: 按剧本写结果文件/返回非零码/抛超时, 记录 env 与 kill。"""

    def __init__(self, *, rc=0, stderr=b"", result_mode="ok", result_payload=None, timeout=False,
                 popen_error=None, communicate_error=None):
        self.returncode = rc
        self._stderr = stderr
        self.result_mode = result_mode
        self.result_payload = result_payload
        self.raise_timeout = timeout
        self.popen_error = popen_error
        self.communicate_error = communicate_error
        self._timed_out_once = False
        self.killed = False
        self.cmd = None
        self.kwargs = None

    def __call__(self, cmd, **kwargs):
        self.cmd = list(cmd)
        self.kwargs = kwargs
        if self.popen_error is not None:
            raise self.popen_error
        return self

    def _write_result(self):
        result_file = Path(self.cmd[self.cmd.index("-c") + 2])
        self.result_dir = result_file.parent
        if self.result_mode == "missing":
            return
        if self.result_mode == "bad_json":
            result_file.write_text("{broken json", encoding="utf-8")
            return
        if self.result_mode == "json_array":
            result_file.write_text("[]", encoding="utf-8")
            return
        payload = self.result_payload
        if payload is None:
            payload = {
                "sys_prefix": self.cmd[-1],
                "base_prefix": self.cmd[-1],
                "modules": list(hi._BUNDLED_SELF_CHECK_REQUIRED_MODULES),
            }
        if payload.get("sys_prefix") == "AUTO":
            payload = dict(payload, sys_prefix=self.cmd[-1])
        result_file.write_text(json.dumps(payload), encoding="utf-8")

    def communicate(self, timeout=None):
        if self.raise_timeout and not self._timed_out_once:
            self._timed_out_once = True
            raise subprocess.TimeoutExpired(self.cmd, timeout)
        if self.communicate_error is not None:
            raise self.communicate_error
        if self.returncode == 0:
            self._write_result()
        return b"", self._stderr

    def kill(self):
        self.killed = True


def _make_win_base(root: Path) -> Path:
    base = root / "win-base"
    (base / "DLLs").mkdir(parents=True)
    (base / "Lib" / "encodings").mkdir(parents=True)
    (base / "Lib" / "site-packages" / "pkg").mkdir(parents=True)
    (base / "Lib" / "test").mkdir(parents=True)
    (base / "Lib" / "sub" / "__pycache__").mkdir(parents=True)
    for name in ("pythonw.exe", "python3.dll", "python313.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        (base / name).write_bytes(f"bin-{name}".encode("ascii"))
    (base / "DLLs" / "_ctypes.pyd").write_bytes(b"pyd-ctypes")
    (base / "DLLs" / "libfoo.dll").write_bytes(b"dll-foo")
    (base / "Lib" / "os.py").write_text("# os\n", encoding="utf-8")
    (base / "Lib" / "encodings" / "utf_8.py").write_text("# utf8\n", encoding="utf-8")
    (base / "Lib" / "site-packages" / "pkg" / "__init__.py").write_text("# ext\n", encoding="utf-8")
    (base / "Lib" / "test" / "test_os.py").write_text("# test\n", encoding="utf-8")
    (base / "Lib" / "sub" / "__pycache__" / "m.cpython-313.pyc").write_bytes(b"pyc")
    (base / "Lib" / "stale.pyc").write_bytes(b"pyc")
    (base / "pyvenv.cfg").write_text("home = /elsewhere\n", encoding="utf-8")
    (base / "Lib" / "pyvenv.cfg").write_text("home = /elsewhere\n", encoding="utf-8")
    return base


def _make_posix_base(root: Path, *, link_libpython3=False) -> Path:
    base = root / "posix-base"
    (base / "bin").mkdir(parents=True)
    (base / "lib" / "python3.13" / "lib-dynload").mkdir(parents=True)
    (base / "lib" / "python3.13" / "site-packages").mkdir(parents=True)
    (base / "lib" / "python3.13" / "test").mkdir(parents=True)
    (base / "lib" / "python3.13" / "__pycache__").mkdir(parents=True)
    (base / "lib64").mkdir(parents=True)
    (base / "bin" / "python3.13").write_bytes(b"ELF-python3.13-binary")
    os.chmod(base / "bin" / "python3.13", 0o755)
    (base / "bin" / "python3-config").write_text("#!/bin/sh\n", encoding="utf-8")
    (base / "bin" / "pip3").write_text("#!/usr/bin/python3\n", encoding="utf-8")
    (base / "lib" / "libpython3.13.so.1.0").write_bytes(b"ELF-shared-libpython-content")
    if link_libpython3:
        (base / "lib" / "libpython3.so").symlink_to("libpython3.13.so.1.0")
    else:
        # uv Python 实测 libpython3.so 是独立真实 ELF 而非链接
        (base / "lib" / "libpython3.so").write_bytes(b"independent-libpython3-so-elf")
    (base / "lib" / "python3.13" / "os.py").write_text("# os\n", encoding="utf-8")
    (base / "lib" / "python3.13" / "lib-dynload" / "_z.cpython-313-x86_64-linux-gnu.so").write_bytes(b"so-ext")
    (base / "lib" / "python3.13" / "site-packages" / "third.py").write_text("# third\n", encoding="utf-8")
    (base / "lib" / "python3.13" / "test" / "test_os.py").write_text("# test\n", encoding="utf-8")
    (base / "lib" / "python3.13" / "__pycache__" / "os.cpython-313.pyc").write_bytes(b"pyc")
    (base / "pyvenv.cfg").write_text("home = /uv\n", encoding="utf-8")
    return base


class BundledPythonCollectTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _symlink(self, target, link, directory=False):
        try:
            os.symlink(str(target), str(link), target_is_directory=directory)
        except OSError as exc:
            self.skipTest(f"当前环境不允许创建符号链接: {exc}")

    def test_collect_windows_runtime_files_and_filters(self):
        base = _make_win_base(self.base)
        snapshot = {str(p) for p in base.rglob("*")}
        entries = hi._collect_python_runtime(base, True)
        self.assertEqual({str(p) for p in base.rglob("*")}, snapshot, "纯采集函数不得改写源目录")
        by_target = {e["target"]: e for e in entries}
        expected = {
            "pythonw.exe", "python3.dll", "python313.dll",
            "vcruntime140.dll", "vcruntime140_1.dll",
            "DLLs/_ctypes.pyd", "DLLs/libfoo.dll",
            "Lib/os.py", "Lib/encodings/utf_8.py",
        }
        self.assertEqual(set(by_target), expected)
        self.assertFalse(any("site-packages" in k or "test/" in k or "__pycache__" in k or k.endswith(".pyc")
                             or k.endswith("pyvenv.cfg") for k in by_target))
        for target, entry in by_target.items():
            self.assertEqual(Path(entry["source"]), (base / target).resolve())
            self.assertTrue(Path(entry["source"]).is_absolute())
            self.assertEqual(entry["mode"], 0o755 if target.endswith(".exe") else 0o644)
            self.assertNotIn("link", entry)

    def test_collect_posix_runtime_layout_links_and_lib64(self):
        base = self.base / "posix-src"
        (base / "bin").mkdir(parents=True)
        (base / "lib" / "python3.13").mkdir(parents=True)
        (base / "lib64" / "python3.13").mkdir(parents=True)
        (base / "bin" / "python3.13").write_bytes(b"bin-real")
        os.chmod(base / "bin" / "python3.13", 0o755)
        self._symlink("python3.13", base / "bin" / "python3")
        # libpython: .so -> .so.1.0 别名链, .so.1.0 实名只落一次
        (base / "lib" / "libpython3.13.so.1.0").write_bytes(b"lib-real-1.0")
        self._symlink("libpython3.13.so.1.0", base / "lib" / "libpython3.13.so")
        self._symlink("libpython3.13.so", base / "lib" / "libpython3.so")
        # lib64 独有 .so 归一到 lib/, 两个链接指向同一实名也不冲突
        (base / "lib64" / "libpython3-helper.so.2").write_bytes(b"helper-2")
        self._symlink("libpython3-helper.so.2", base / "lib64" / "libpython3-helper.so")
        # 标准库放 lib64 的版本目录, 目标应归一到 lib/python3.13
        (base / "lib64" / "python3.13" / "os.py").write_text("# lib64 os\n", encoding="utf-8")
        (base / "lib" / "python3.13" / "code.py").write_text("# lib code\n", encoding="utf-8")
        # lib-dynload 标准库扩展 .so 实名 + 别名链(与下方 POSIX 落盘 0755/零链接断言对齐)
        dynload = base / "lib" / "python3.13" / "lib-dynload"
        dynload.mkdir(parents=True)
        (dynload / "_z.cpython-313-x86_64-linux-gnu.so").write_bytes(b"so-ext")
        self._symlink("_z.cpython-313-x86_64-linux-gnu.so", dynload / "_z.so")
        (base / "lib" / "python3.13" / "pyvenv.cfg").write_text("x", encoding="utf-8")
        (base / "pyvenv.cfg").write_text("home=x\n", encoding="utf-8")

        entries = hi._collect_python_runtime(base, False)
        by_target = {e["target"]: e for e in entries}
        self.assertEqual(len(by_target), len(entries), "目标路径必须去重无同名二次写")
        self.assertIn("bin/python3", by_target)
        self.assertNotIn("bin/python3.13", by_target)
        self.assertNotIn("bin/python3-config", by_target)
        self.assertEqual(by_target["bin/python3"]["source"], str((base / "bin" / "python3.13").resolve()))
        self.assertEqual(by_target["bin/python3"]["mode"], 0o755)

        self.assertEqual(by_target["lib/libpython3.13.so.1.0"]["source"],
                         str((base / "lib" / "libpython3.13.so.1.0").resolve()))
        self.assertNotIn("link", by_target["lib/libpython3.13.so.1.0"])
        self.assertEqual(by_target["lib/libpython3.13.so"]["link"], "lib/libpython3.13.so.1.0")
        self.assertEqual(by_target["lib/libpython3.so"]["link"], "lib/libpython3.13.so.1.0")
        self.assertEqual(by_target["lib/libpython3-helper.so"]["link"], "lib/libpython3-helper.so.2")
        self.assertNotIn("lib64/libpython3-helper.so", by_target)
        for so_name in ("lib/libpython3.13.so.1.0", "lib/libpython3.13.so", "lib/libpython3.so"):
            self.assertEqual(by_target[so_name]["mode"], 0o755)
        self.assertIn("lib/python3.13/os.py", by_target)
        self.assertIn("lib/python3.13/code.py", by_target)
        self.assertNotIn("lib64/python3.13/os.py", by_target)
        self.assertFalse(any("pyvenv.cfg" in k for k in by_target))
        # POSIX 标准库 .so / .so.<ver> 动态库须 0755, 普通 .py 仍 0644
        self.assertEqual(by_target["lib/libpython3-helper.so.2"]["mode"], 0o755)
        self.assertEqual(by_target["lib/python3.13/os.py"]["mode"], 0o644)

        # 无链接环境覆盖: 最终落盘树零符号链接 + 硬链接别名 + 0755 权限(完整 tx 流程)
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"ok": True}):
            root = self.base / "deploy-root"
            rep = hi._apply_bundle_python_tx(
                root, base, is_windows=False, python_version="3.13.0", apply_acl=False,
            )
        self.assertFalse(rep["reused"])
        py_dir = hi.bundled_python_dir(root)
        self.assertFalse([p for p in py_dir.rglob("*") if p.is_symlink()], "落盘树必须零符号链接")
        bin_file = py_dir / "bin" / "python3"
        self.assertTrue(bin_file.is_file() and not bin_file.is_symlink())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(bin_file.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE((py_dir / "lib" / "libpython3.so").stat().st_mode), 0o755)
            self.assertEqual(
                stat.S_IMODE((py_dir / "lib" / "python3.13" / "lib-dynload"
                              / "_z.cpython-313-x86_64-linux-gnu.so").stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE((py_dir / "lib" / "python3.13" / "os.py").stat().st_mode), 0o644)
        self.assertEqual(os.stat(py_dir / "lib" / "libpython3.so").st_ino,
                         os.stat(py_dir / "lib" / "libpython3.13.so.1.0").st_ino)
        self.assertEqual((py_dir / "lib" / "libpython3.so").read_bytes(), b"lib-real-1.0")
        self.assertTrue((root / "python.json").is_file())
        self.assertFalse((py_dir / "python.json").exists(), "python.json 必须在 python/ 外")

    def test_collect_posix_python3_versioned_fallback(self):
        base = self.base / "posix-nosymlink-bin"
        (base / "bin").mkdir(parents=True)
        (base / "lib" / "python3.12").mkdir(parents=True)
        (base / "lib64" / "python3.12").mkdir(parents=True)
        (base / "bin" / "python3.12").write_bytes(b"py312")
        (base / "bin" / "python3.9").write_bytes(b"py39")
        (base / "lib64" / "python3.12" / "os.py").write_text("# lib64 os\n", encoding="utf-8")
        entries = hi._collect_python_runtime(base, False)
        by_target = {e["target"]: e for e in entries}
        self.assertIn("bin/python3", by_target)
        self.assertEqual(by_target["bin/python3"]["source"], str((base / "bin" / "python3.12").resolve()))
        self.assertIn("lib/python3.12/os.py", by_target)
        self.assertNotIn("lib64/python3.12/os.py", by_target)

    def test_collect_python3_independent_real_file(self):
        base = self._make_posix_real_so_base()
        entries = hi._collect_python_runtime(base, False)
        by_target = {e["target"]: e for e in entries}
        self.assertIn("lib/libpython3.so", by_target)
        self.assertNotIn("link", by_target["lib/libpython3.so"], "独立真实 libpython3.so 不是别名")
        self.assertEqual(by_target["lib/libpython3.so"]["source"], str((base / "lib" / "libpython3.so").resolve()))
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"ok": True}):
            root = self.base / "real-so-root"
            hi._apply_bundle_python_tx(root, base, is_windows=False, apply_acl=False)
        py_dir = hi.bundled_python_dir(root)
        self.assertEqual((py_dir / "lib" / "libpython3.so").read_bytes(), b"independent-libpython3-so-elf")
        self.assertNotEqual(os.stat(py_dir / "lib" / "libpython3.so").st_ino,
                            os.stat(py_dir / "lib" / "libpython3.13.so.1.0").st_ino)

    def _make_posix_real_so_base(self) -> Path:
        base = self.base / "posix-indep"
        (base / "bin").mkdir(parents=True)
        (base / "lib" / "python3.13").mkdir(parents=True)
        (base / "bin" / "python3").write_bytes(b"bin-real")
        (base / "lib" / "libpython3.13.so.1.0").write_bytes(b"so-real")
        (base / "lib" / "libpython3.so").write_bytes(b"independent-libpython3-so-elf")
        (base / "lib" / "python3.13" / "os.py").write_text("# os\n", encoding="utf-8")
        return base

    def test_collect_symlink_escape_rejected(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.py").write_text("# outside\n", encoding="utf-8")
        (outside / "python3-out").write_bytes(b"outside-bin")

        win_base = _make_win_base(self.base)
        self._symlink(outside / "secret.py", win_base / "Lib" / "escape_link.py")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._collect_python_runtime(win_base, True)
        self.assertEqual(ctx.exception.code, "bundled_python_symlink_escape")

        win_dir_base = _make_win_base(self.base / "case2")
        self._symlink(outside, win_dir_base / "Lib" / "escape_dir", directory=True)
        with self.assertRaises(hi.InstallError) as ctx:
            hi._collect_python_runtime(win_dir_base, True)
        self.assertEqual(ctx.exception.code, "bundled_python_symlink_escape")

        posix_base = self.base / "posix-escape" / "base"
        (posix_base / "bin").mkdir(parents=True)
        self._symlink(outside / "python3-out", posix_base / "bin" / "python3")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._collect_python_runtime(posix_base, False)
        self.assertEqual(ctx.exception.code, "bundled_python_symlink_escape")

    def test_runtime_tree_manifest_recursive_and_rejects_links(self):
        tree = self.base / "tree"
        (tree / "Lib" / "deep").mkdir(parents=True)
        (tree / "DLLs").mkdir()
        (tree / "pythonw.exe").write_bytes(b"\x00\x01exe")
        (tree / "Lib" / "os.py").write_text("os-source", encoding="utf-8")
        (tree / "Lib" / "deep" / "mod.py").write_text("mod-source", encoding="utf-8")
        (tree / "DLLs" / "ext.pyd").write_bytes(b"\x02\x03\x04")
        manifest = hi._runtime_tree_manifest(tree)
        self.assertEqual(set(manifest), {"pythonw.exe", "Lib/os.py", "Lib/deep/mod.py", "DLLs/ext.pyd"})
        for rel, meta in manifest.items():
            raw = (tree / rel).read_bytes()
            self.assertEqual(meta["size"], len(raw))
            self.assertEqual(meta["sha256"], hashlib.sha256(raw).hexdigest())
        # 与 _file_manifest 口径区分: 递归含子目录与二进制
        self.assertNotEqual(manifest, hi._file_manifest(tree))

        outside_file = self.base / "victim.txt"
        outside_file.write_text("victim", encoding="utf-8")
        link_path = tree / "DLLs" / "link.dll"
        self._symlink(outside_file, link_path)
        with self.assertRaises(hi.InstallError):
            hi._runtime_tree_manifest(tree)
        link_path.unlink()

        dir_link = tree / "Lib" / "dirlink"
        self._symlink(outside_file, dir_link)
        try:
            with self.assertRaises(hi.InstallError):
                hi._runtime_tree_manifest(tree)
        finally:
            dir_link.unlink()

        root_link = self.base / "tree-link"
        self._symlink(tree, root_link, directory=True)
        with self.assertRaises(hi.InstallError):
            hi._runtime_tree_manifest(root_link)

    def test_runtime_tree_manifest_ignores_pyc_but_rejects_cache_links(self):
        """D7/Q2=A: __pycache__/*.pyc 普通文件不进清单, 但 __pycache__ 目录与 .pyc 链接/重解析点仍拒。"""
        tree = self.base / "pyc-tree"
        (tree / "bin").mkdir(parents=True)
        cache = tree / "lib" / "python3.13" / "__pycache__"
        cache.mkdir(parents=True)
        (tree / "bin" / "python3").write_bytes(b"bin")
        (tree / "lib" / "python3.13" / "os.py").write_text("os", encoding="utf-8")
        baseline = hi._runtime_tree_manifest(tree)
        self.assertEqual(set(baseline), {"bin/python3", "lib/python3.13/os.py"})
        # 自带解释器运行写 pyc: 清单与采集规则一致, 不因 pyc 漂移破坏 Q2=A 幂等
        (cache / "os.cpython-313.pyc").write_bytes(b"\x00" * 16)
        (tree / "lib" / "python3.13" / "stray.pyc").write_bytes(b"\x00" * 8)
        self.assertEqual(hi._runtime_tree_manifest(tree), baseline)

        outside = self.base / "victim.txt"
        outside.write_text("victim", encoding="utf-8")
        pyc_link = cache / "evil.pyc"
        self._symlink(outside, pyc_link)
        try:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._runtime_tree_manifest(tree)
            self.assertEqual(ctx.exception.code, "bundled_python_manifest_unsafe")
        finally:
            pyc_link.unlink()

        # __pycache__ 目录本身为链接: 必须拒绝, 防止导入外部 pyc
        outside_cache = self.base / "outside-cache"
        outside_cache.mkdir()
        (outside_cache / "evil.pyc").write_bytes(b"evil")
        pyc_bytes = (cache / "os.cpython-313.pyc").read_bytes()
        (cache / "os.cpython-313.pyc").unlink()
        cache.rmdir()
        self._symlink(outside_cache, cache, directory=True)
        try:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._runtime_tree_manifest(tree)
            self.assertEqual(ctx.exception.code, "bundled_python_manifest_unsafe")
        finally:
            cache.unlink()
            cache.mkdir()
            (cache / "os.cpython-313.pyc").write_bytes(pyc_bytes)

        # FILE_ATTRIBUTE_REPARSE_POINT 在 __pycache__ 目录上同样先于跳过规则拒绝
        class _ReparseStat:
            st_mode = stat.S_IFDIR | 0o755
            st_size = 0
            st_file_attributes = 0x00000400

        real_lstat = Path.lstat

        def _fake_lstat(path):
            st = real_lstat(path)
            return _ReparseStat() if Path(path) == cache else st

        with mock.patch.object(hi, "_is_link_or_junction", return_value=False), \
                mock.patch.object(Path, "lstat", _fake_lstat):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._runtime_tree_manifest(tree)
        self.assertEqual(ctx.exception.code, "bundled_python_manifest_unsafe")

    def test_bundled_task_python_both_platforms(self):
        root = self.base / "install-root"
        for is_win, expected_rel in (
            (True, "python/pythonw.exe"),
            (False, "python/bin/python3"),
        ):
            with self.subTest(is_windows=is_win):
                with mock.patch.object(hi, "IS_WINDOWS", is_win):
                    self.assertEqual(hi.bundled_task_python(root), str(root / expected_rel))

    def test_collect_source_missing_and_no_python3(self):
        # base_prefix 目录不存在
        with self.assertRaises(hi.InstallError) as ctx:
            hi._collect_python_runtime(self.base / "no-such-prefix", False)
        self.assertEqual(ctx.exception.code, "bundled_python_source_missing")

        # Windows 源缺 pythonw.exe
        win_base = self.base / "win-missing-pythonw"
        win_base.mkdir()
        with self.assertRaises(hi.InstallError) as ctx:
            hi._collect_python_runtime(win_base, True)
        self.assertEqual(ctx.exception.code, "bundled_python_source_missing")

        # POSIX 源 bin/ 下既无 python3 也无版本化 python3.X
        posix_base = self.base / "posix-missing-bin"
        (posix_base / "bin").mkdir(parents=True)
        (posix_base / "bin" / "python3-config").write_text("#!/bin/sh\n", encoding="utf-8")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._collect_python_runtime(posix_base, False)
        self.assertEqual(ctx.exception.code, "bundled_python_source_missing")

    def test_ensure_stage_subdir_rejects_dotdot_and_link(self):
        stage = self.base / "stage"
        stage.mkdir()
        with self.assertRaises(hi.InstallError) as ctx:
            hi._ensure_stage_subdir(stage, "../escape")
        self.assertEqual(ctx.exception.code, "unsafe_path")

        victim = self.base / "victim"
        victim.mkdir()
        (victim / "secret.txt").write_text("victim", encoding="utf-8")
        try:
            os.symlink(str(victim), str(stage / "linked"))
        except OSError as exc:
            self.skipTest(f"当前环境不允许创建符号链接: {exc}")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._ensure_stage_subdir(stage, "linked/child")
        self.assertEqual(ctx.exception.code, "unsafe_path")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._ensure_stage_subdir(stage / "linked", "child")
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertFalse((victim / "secret.txt").is_symlink())


class BundledPythonSelfCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.stage = self.base / "stage-python"
        (self.stage / "bin").mkdir(parents=True)
        (self.stage / "pythonw.exe").write_bytes(b"exe")
        (self.stage / "bin" / "python3").write_bytes(b"bin")
        self.scripts = self.base / "scripts"
        self.scripts.mkdir()

    def test_self_check_strips_env_and_uses_result_file(self):
        dirty = {"LD_LIBRARY_PATH": "/evil/lib", "PYTHONPATH": "/evil/py", "PYTHONHOME": "/evil/home"}
        with mock.patch.dict(os.environ, dirty, clear=False):
            for is_win, expected_rel in ((True, "pythonw.exe"), (False, "bin/python3")):
                fake = _FakeSelfCheckPopen()
                with mock.patch.object(hi.subprocess, "Popen", fake):
                    data = hi._self_check_bundled_python(
                        self.stage, self.scripts, is_windows=is_win,
                    )
                self.assertEqual(fake.cmd[0], str((self.stage / expected_rel).resolve()))
                self.assertIn("-I", fake.cmd)
                self.assertNotIn("LD_LIBRARY_PATH", fake.kwargs["env"])
                self.assertNotIn("PYTHONPATH", fake.kwargs["env"])
                self.assertNotIn("PYTHONHOME", fake.kwargs["env"])
                self.assertTrue(data["sys_prefix"])
                # 结果文件在暂存目录外的独立临时目录
                result_dir = Path(fake.cmd[fake.cmd.index("-c") + 2]).parent
                self.assertFalse(hi.host_state.is_within_root(str(self.stage), str(result_dir)))

    def test_self_check_timeout_kills_child(self):
        fake = _FakeSelfCheckPopen(timeout=True)
        with mock.patch.object(hi.subprocess, "Popen", fake):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._self_check_bundled_python(self.stage, self.scripts, is_windows=True, timeout=0.05)
        self.assertEqual(ctx.exception.code, "bundled_python_self_check_timeout")
        self.assertTrue(fake.killed, "超时必须杀自检子进程句柄")

    def test_self_check_failure_and_rpath_codes(self):
        cases = [
            (True, _FakeSelfCheckPopen(rc=1, stderr=b"ModuleNotFoundError: No module named 'zlib'"),
             "bundled_python_self_check_failed"),
            (False, _FakeSelfCheckPopen(
                rc=127,
                stderr=b"/python3: error while loading shared libraries: libpython3.13.so.1.0: cannot open shared object file",
            ), "bundled_python_rpath_missing"),
            (False, _FakeSelfCheckPopen(rc=1, stderr=b"ModuleNotFoundError: No module named '_ctypes'"),
             "bundled_python_self_check_failed"),
            (False, _FakeSelfCheckPopen(rc=1, stderr=b"RuntimeError: bundled python sys.prefix mismatch: /src"),
             "bundled_python_self_check_failed"),
            (True, _FakeSelfCheckPopen(result_mode="missing"), "bundled_python_self_check_failed"),
            (True, _FakeSelfCheckPopen(result_mode="bad_json"), "bundled_python_self_check_failed"),
            (True, _FakeSelfCheckPopen(result_payload={"sys_prefix": "/other/source", "modules": list(hi._BUNDLED_SELF_CHECK_REQUIRED_MODULES)}),
             "bundled_python_self_check_failed"),
            (True, _FakeSelfCheckPopen(result_payload={"sys_prefix": "STAGE", "modules": ["zlib"]}),
             "bundled_python_self_check_failed"),
        ]
        for is_win, fake, expected_code in cases:
            with self.subTest(expected_code=expected_code, rc=fake.returncode, mode=fake.result_mode):
                if fake.result_payload and fake.result_payload["sys_prefix"] == "STAGE":
                    fake.result_payload["sys_prefix"] = str(self.stage.resolve())
                with mock.patch.object(hi.subprocess, "Popen", fake):
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi._self_check_bundled_python(self.stage, self.scripts, is_windows=is_win)
                self.assertEqual(ctx.exception.code, expected_code)

    def test_self_check_result_file_exclusive_and_no_follow(self):
        # 子进程脚本用 O_CREAT|O_EXCL|O_NOFOLLOW 独占写结果, 父进程预建并 lstat 校验非链接
        self.assertIn("O_EXCL", hi._BUNDLED_SELF_CHECK_SCRIPT)
        self.assertIn("O_NOFOLLOW", hi._BUNDLED_SELF_CHECK_SCRIPT)
        observed = {}

        def _capture(cmd, **kwargs):
            result_file = Path(cmd[cmd.index("-c") + 2])
            st = os.lstat(result_file)
            observed["mode"] = stat.S_IMODE(st.st_mode)
            observed["nlink"] = st.st_nlink
            observed["is_link"] = stat.S_ISLNK(st.st_mode)
            return _FakeSelfCheckPopen()(cmd, **kwargs)

        with mock.patch.object(hi.subprocess, "Popen", side_effect=_capture):
            data = hi._self_check_bundled_python(self.stage, self.scripts, is_windows=True)
        self.assertTrue(data["sys_prefix"])
        self.assertEqual(observed["nlink"], 1)
        self.assertFalse(observed["is_link"])
        if os.name == "posix":
            self.assertEqual(observed["mode"], 0o600)

        real_lstat = os.lstat

        def _fake_lstat(p, *a, **k):
            st = real_lstat(p, *a, **k)
            if Path(p).name == "selfcheck.json":
                return mock.Mock(st_mode=stat.S_IFLNK, st_file_attributes=0, st_nlink=1)
            return st

        with mock.patch.object(hi.os, "lstat", side_effect=_fake_lstat):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._self_check_bundled_python(self.stage, self.scripts, is_windows=True)
        self.assertEqual(ctx.exception.code, "bundled_python_self_check_failed")

        # 独占创建结果文件 os.open 抛 OSError/PermissionError -> typed error 且不下发 Popen
        real_open = os.open
        for exc in (OSError("exclusive collision"), PermissionError("permission denied")):
            with self.subTest(open_error=type(exc).__name__):
                def _failing_open(p, *a, **k):
                    if Path(p).name == "selfcheck.json":
                        raise exc
                    return real_open(p, *a, **k)

                with mock.patch.object(hi.os, "open", side_effect=_failing_open), \
                        mock.patch.object(hi.subprocess, "Popen") as popen:
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi._self_check_bundled_python(self.stage, self.scripts, is_windows=True)
                self.assertEqual(ctx.exception.code, "bundled_python_self_check_failed")
                self.assertIn("独占创建自检结果文件失败", str(ctx.exception))
                popen.assert_not_called()

    def test_self_check_script_result_file_guard_real_subprocess(self):
        """用 sys.executable 实跑 _BUNDLED_SELF_CHECK_SCRIPT, 行为验证结果文件安全分支。"""
        isolated = subprocess.run(
            [sys.executable, "-I", "-B", "-c", "import sys; print(sys.prefix)"],
            capture_output=True, text=True, timeout=60, check=True,
        )
        expected_prefix = isolated.stdout.strip()
        result_dir = Path(tempfile.mkdtemp(prefix="selfcheck-script-guard-"))
        self.addCleanup(shutil.rmtree, result_dir, ignore_errors=True)
        result_file = result_dir / "selfcheck.json"
        victim = result_dir / "victim.txt"
        victim.write_text("do-not-touch", encoding="utf-8")
        cmd = [
            sys.executable, "-I", "-B", "-c", hi._BUNDLED_SELF_CHECK_SCRIPT,
            str(result_file), str(self.scripts), expected_prefix,
        ]

        def _run():
            return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        # symlink / 硬链接 / 目录结果文件均须非零码拒绝且不触碰 victim
        def _assert_rejected(label):
            with self.subTest(case=label):
                p = _run()
                self.assertNotEqual(p.returncode, 0, p.stderr)
                # Windows 上 os.open 目录/链接常直接抛 PermissionError, POSIX 走 FileExistsError+lstat 拒绝
                self.assertTrue(
                    any(tok in p.stderr for tok in (
                        "not a safe regular file", "PermissionError",
                        "IsADirectoryError", "FileExistsError",
                    )),
                    p.stderr,
                )
                self.assertEqual(victim.read_text(encoding="utf-8"), "do-not-touch")

        def _reset():
            if result_file.is_dir():
                result_file.rmdir()
            else:
                result_file.unlink(missing_ok=True)

        try:
            os.symlink(str(victim), str(result_file))
        except OSError as exc:
            self.skipTest(f"当前环境不允许创建符号链接: {exc}")
        _assert_rejected("symlink")
        _reset()

        try:
            os.link(str(victim), str(result_file))
        except OSError as exc:
            self.skipTest(f"当前环境不允许创建硬链接: {exc}")
        _assert_rejected("hardlink")
        _reset()

        result_file.mkdir()
        _assert_rejected("directory")
        _reset()

        # 普通安全文件: O_TRUNC|O_NOFOLLOW 覆写回合法 JSON
        result_file.write_text("stale placeholder content", encoding="utf-8")
        p = _run()
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(result_file.read_text(encoding="utf-8"))
        self.assertEqual(os.path.normcase(os.path.normpath(data["sys_prefix"])),
                         os.path.normcase(os.path.normpath(expected_prefix)))
        for mod in hi._BUNDLED_SELF_CHECK_REQUIRED_MODULES:
            self.assertIn(mod, data["modules"])

    def test_self_check_popen_and_communicate_errors_and_bad_result_shape(self):
        cases = [
            (False, _FakeSelfCheckPopen(popen_error=OSError("no exec")), "bundled_python_rpath_missing"),
            (True, _FakeSelfCheckPopen(popen_error=OSError("no exec")), "bundled_python_self_check_failed"),
            (True, _FakeSelfCheckPopen(communicate_error=RuntimeError("pipe broken")),
             "bundled_python_self_check_failed"),
            (True, _FakeSelfCheckPopen(result_mode="json_array"), "bundled_python_self_check_failed"),
        ]
        for is_win, fake, expected_code in cases:
            with self.subTest(is_windows=is_win, expected_code=expected_code):
                with mock.patch.object(hi.subprocess, "Popen", fake):
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi._self_check_bundled_python(self.stage, self.scripts, is_windows=is_win)
                self.assertEqual(ctx.exception.code, expected_code)
                if fake.communicate_error is not None:
                    self.assertTrue(fake.killed, "communicate 异常须杀子进程句柄")


class BundledPythonTxTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "install-root"
        self.root.mkdir()

    def _snapshot(self, root: Path) -> dict[str, bytes]:
        snap = {}
        py_dir = hi.bundled_python_dir(root)
        if py_dir.is_dir():
            for p in sorted(py_dir.rglob("*")):
                if p.is_file():
                    snap["python/" + p.relative_to(py_dir).as_posix()] = p.read_bytes()
        mp = hi.bundled_python_manifest_path(root)
        if mp.is_file():
            snap["python.json"] = mp.read_bytes()
        return snap

    def _assert_no_stage_left(self, root: Path):
        leftovers = [p.name for p in root.iterdir() if p.name.startswith((".stage.python",))]
        self.assertEqual(leftovers, [], f"不应残留暂存/备份目录: {leftovers}")

    def test_posix_bundle_tx_materializes_hardlinks_and_modes(self):
        base = _make_posix_base(self.base)
        try:
            os.symlink("python3.13", base / "bin" / "python3")
            os.symlink("libpython3.13.so.1.0", base / "lib" / "libpython3.13.so")
        except OSError as exc:
            self.skipTest(f"无法建符号链接: {exc}")
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "ok"}) as sc:
            rep = hi._apply_bundle_python_tx(
                self.root, base, is_windows=False, scripts_dir=SCRIPTS_DIR, apply_acl=False,
            )
        self.assertFalse(rep["reused"])
        sc.assert_called_once()
        py_dir = hi.bundled_python_dir(self.root)
        self.assertFalse([p for p in py_dir.rglob("*") if p.is_symlink()])
        self.assertTrue((py_dir / "bin" / "python3").is_file())
        # 真实 uv CPython 的 libpython3.so 是独立 ELF, 落成普通文件;
        # libpython3.13.so 是 .so.1.0 的硬链接别名(内容/ino 一致)
        self.assertEqual((py_dir / "lib" / "libpython3.so").read_bytes(), b"independent-libpython3-so-elf")
        self.assertEqual((py_dir / "lib" / "libpython3.13.so").read_bytes(),
                         (py_dir / "lib" / "libpython3.13.so.1.0").read_bytes())
        if os.name == "posix":
            self.assertEqual(os.stat(py_dir / "lib" / "libpython3.13.so").st_ino,
                             os.stat(py_dir / "lib" / "libpython3.13.so.1.0").st_ino)
            self.assertEqual(stat.S_IMODE((py_dir / "bin" / "python3").stat().st_mode), 0o755)
            for so_name in ("libpython3.so", "libpython3.13.so", "libpython3.13.so.1.0"):
                self.assertEqual(stat.S_IMODE((py_dir / "lib" / so_name).stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE((py_dir / "lib" / "python3.13" / "os.py").stat().st_mode), 0o644)
        meta = json.loads((self.root / "python.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], 1)
        self.assertEqual(meta["platform"], "linux")
        self.assertEqual(meta["files"], hi._runtime_tree_manifest(py_dir))
        # F4: POSIX 标准库 .so 动态库采集与落盘均 0755
        so_entry = next(e for e in hi._collect_python_runtime(base, False)
                        if e["target"].endswith(".so") and "lib-dynload" in e["target"])
        self.assertEqual(so_entry["mode"], 0o755)
        self.assertEqual(meta["digest"], hi._bundled_python_digest(meta["python_version"], meta["files"]))

    def test_tx_self_check_failures_keep_old_python_and_json(self):
        good_modules = list(hi._BUNDLED_SELF_CHECK_REQUIRED_MODULES)
        for is_win, make_base, extra_cases in (
            (True, _make_win_base, [
                ("prefix_escape", _FakeSelfCheckPopen(
                    result_payload={"sys_prefix": "BASE_PREFIX", "modules": good_modules},
                ), "bundled_python_self_check_failed"),
            ]),
            (False, _make_posix_base, [
                ("rpath_ld_library_path_missing", _FakeSelfCheckPopen(
                    rc=127,
                    stderr=b"error while loading shared libraries: libpython3.13.so.1.0: cannot open shared object file",
                ), "bundled_python_rpath_missing"),
            ]),
        ):
            base = make_base(self.base / ("win" if is_win else "posix"))
            if not is_win:
                (base / "bin" / "python3").write_bytes((base / "bin" / "python3.13").read_bytes())
            old_root = self.root / ("win-old" if is_win else "posix-old")
            with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "old"}):
                hi._apply_bundle_python_tx(
                    old_root, base, is_windows=is_win, apply_acl=False, python_version="3.13.0",
                )
            before = self._snapshot(old_root)
            self.assertTrue(before)

            for _, fp, _ in extra_cases:
                if fp.result_payload and fp.result_payload.get("sys_prefix") == "BASE_PREFIX":
                    fp.result_payload["sys_prefix"] = str(base.resolve())
            cases = extra_cases + [
                ("missing_module", _FakeSelfCheckPopen(
                    result_payload={"sys_prefix": "AUTO", "modules": ["zlib"]},
                ), "bundled_python_self_check_failed"),
                ("timeout", _FakeSelfCheckPopen(timeout=True), "bundled_python_self_check_timeout"),
            ]
            for label, fake, expected_code in cases:
                with self.subTest(case=f"{is_win}-{label}"):
                    with mock.patch.object(hi.subprocess, "Popen", fake):
                        with self.assertRaises(hi.InstallError) as ctx:
                            hi._apply_bundle_python_tx(
                                old_root, base, is_windows=is_win, apply_acl=False,
                                python_version="3.13.99",
                            )
                    self.assertEqual(ctx.exception.code, expected_code)
                    self.assertEqual(self._snapshot(old_root), before, f"{label} 失败后旧运行时/marker 必须原样保留")
                    self._assert_no_stage_left(old_root)

            # 自检子进程在暂存树里写入额外文件导致 manifest 前后不符
            def _mutating_check(stage_dir, *args, **kwargs):
                (Path(stage_dir) / "injected.txt").write_text("unexpected", encoding="utf-8")
                return {"sys_prefix": str(Path(stage_dir).resolve())}

            with mock.patch.object(hi, "_self_check_bundled_python", side_effect=_mutating_check):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._apply_bundle_python_tx(
                        old_root, base, is_windows=is_win, apply_acl=False, python_version="3.13.99",
                    )
            self.assertEqual(ctx.exception.code, "bundled_python_manifest_mismatch")
            self.assertEqual(self._snapshot(old_root), before)
            self._assert_no_stage_left(old_root)

    def test_tx_switch_failure_rolls_back_old_runtime(self):
        base = _make_win_base(self.base)
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "old"}):
            hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        before = self._snapshot(self.root)
        real_rename = os.rename
        injected = {"done": False}

        def _flaky_rename(src, dst):
            s = str(src)
            # 只在 stage_json -> manifest_path 这一步注入失败, 迫使新 python/ 回滚并恢复旧目录
            if not injected["done"] and Path(src).name.startswith(hi.BUNDLED_PYTHON_JSON_STAGE_PREFIX) \
                    and Path(dst).name == "python.json":
                injected["done"] = True
                raise OSError("模拟新 python.json 切换失败")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "rename", side_effect=_flaky_rename):
            with mock.patch.object(hi, "_current_python_version", return_value="3.13.99"):
                with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "new"}):
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        self.assertTrue(injected["done"])
        self.assertEqual(ctx.exception.code, "bundled_python_replace_failed")
        self.assertEqual(self._snapshot(self.root), before)
        self._assert_no_stage_left(self.root)

    def test_tx_idempotency_and_rebuild_triggers(self):
        base = _make_win_base(self.base)
        sc_return = {"sys_prefix": "ok"}
        with mock.patch.object(hi, "_self_check_bundled_python", return_value=sc_return) as sc:
            first = hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
            )
            self.assertFalse(first["reused"])
            self.assertEqual(sc.call_count, 1)
            mp = hi.bundled_python_manifest_path(self.root)
            mtime_before = mp.stat().st_mtime_ns

            # 同版本同 digest 幂等: 不重采集/不建暂存/不跑自检, python.json mtime 不变
            with mock.patch.object(hi, "_collect_python_runtime", wraps=hi._collect_python_runtime) as coll:
                second = hi._apply_bundle_python_tx(
                    self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
                )
                coll.assert_not_called()
            self.assertTrue(second["reused"])
            self.assertEqual(sc.call_count, 1)
            self.assertEqual(mp.stat().st_mtime_ns, mtime_before)

            # 文件内容损坏 -> 重建恢复且自检重跑
            (hi.bundled_python_dir(self.root) / "Lib" / "os.py").write_text("# corrupted\n", encoding="utf-8")
            rep_corrupt = hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
            )
            self.assertFalse(rep_corrupt["reused"])
            self.assertEqual(sc.call_count, 2)
            self.assertEqual((hi.bundled_python_dir(self.root) / "Lib" / "os.py").read_text(encoding="utf-8"), "# os\n")

            # python.json 损坏 JSON -> 重建
            mp.write_text("{not json", encoding="utf-8")
            self.assertFalse(hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
            )["reused"])
            self.assertEqual(sc.call_count, 3)

            # 多出未登记文件 -> 清单键集合不符触发重建
            (hi.bundled_python_dir(self.root) / "stray.dll").write_bytes(b"stray")
            self.assertFalse(hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
            )["reused"])
            self.assertFalse((hi.bundled_python_dir(self.root) / "stray.dll").exists())
            self.assertEqual(sc.call_count, 4)

            # python.json 被删 -> 重建
            mp.unlink()
            self.assertFalse(hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
            )["reused"])
            self.assertEqual(sc.call_count, 5)

            # schema=2 / platform 对侧 / 仅篡改 digest 三组均触发重建, 新 manifest 自洽
            for label, mutate in (
                ("schema_2", lambda m: m.update(schema=2)),
                ("platform_opposite", lambda m: m.update(platform="linux")),
                ("digest_only", lambda m: m.update(digest="0" * 64)),
            ):
                with self.subTest(case=label):
                    m = json.loads(mp.read_text(encoding="utf-8"))
                    mutate(m)
                    mp.write_text(json.dumps(m), encoding="utf-8")
                    rep = hi._apply_bundle_python_tx(
                        self.root, base, is_windows=True, apply_acl=False, python_version="3.13.1",
                    )
                    self.assertFalse(rep["reused"])
                    new_meta = json.loads(mp.read_text(encoding="utf-8"))
                    self.assertEqual(new_meta["schema"], 1)
                    self.assertEqual(new_meta["platform"], "win32")
                    self.assertEqual(new_meta["files"], hi._runtime_tree_manifest(hi.bundled_python_dir(self.root)))
                    self.assertEqual(new_meta["digest"], hi._bundled_python_digest(new_meta["python_version"], new_meta["files"]))
            self.assertEqual(sc.call_count, 8)

            # major.minor.micro 版本变化 -> 重建且 python.json 版本更新
            rep_ver = hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=False, python_version="3.13.2",
            )
            self.assertFalse(rep_ver["reused"])
            self.assertEqual(sc.call_count, 9)
            meta = json.loads(mp.read_text(encoding="utf-8"))
            self.assertEqual(meta["python_version"], "3.13.2")
            self._assert_no_stage_left(self.root)

    def test_tx_windows_stage_acl_before_first_byte(self):
        base = _make_win_base(self.base)
        events: list[tuple[str, str]] = []
        real_write = hi._write_file_exclusive

        def _acl(path, sddl):
            self.assertEqual(sddl, hi._RUNTIME_ACL_SDDL)
            events.append(("acl", Path(path).name))

        def _write(path, data):
            events.append(("write", Path(path).name))
            return real_write(path, data)

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_apply_protected_acl", side_effect=_acl), \
                mock.patch.object(hi, "_write_file_exclusive", side_effect=_write), \
                mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "ok"}):
            hi._apply_bundle_python_tx(
                self.root, base, is_windows=True, apply_acl=True, python_version="3.13.1",
            )
        stage_acls = [i for i, (kind, name) in enumerate(events)
                      if kind == "acl" and name.startswith(hi.BUNDLED_PYTHON_STAGE_PREFIX)]
        first_write = next(i for i, (kind, _) in enumerate(events) if kind == "write")
        self.assertTrue(stage_acls and stage_acls[0] < first_write,
                        f"Windows 必须先给暂存目录上保护 ACL 再写第一字节: {events[:5]}")
        tail_acls = [name for kind, name in events if kind == "acl"]
        self.assertIn("python", tail_acls)
        self.assertIn("python.json", tail_acls)

    def test_tx_explicit_apply_acl_branch_triggers_on_posix(self):
        base = _make_posix_base(self.base)
        acl_paths: list[str] = []
        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, s: acl_paths.append(Path(p).name)), \
                mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "ok"}):
            hi._apply_bundle_python_tx(self.root, base, is_windows=False, apply_acl=True)
        self.assertTrue(acl_paths, "显式 apply_acl=True 不应被宿主 IS_WINDOWS 抵消")
        self.assertTrue(any(n.startswith(hi.BUNDLED_PYTHON_STAGE_PREFIX) for n in acl_paths))

    def test_tx_protect_acl_rejects_link_and_escape(self):
        base = _make_win_base(self.base)
        real_is_link = hi._is_link_or_junction
        real_within = hi.host_state.is_within_root

        # 分支 1: 上保护 ACL 前暂存目录被换成链接/联接 -> 拒绝
        stage_checked = {"done": False}

        def _link_once(path):
            p = Path(path)
            if (not stage_checked["done"] and p.parent == self.root
                    and p.name.startswith(hi.BUNDLED_PYTHON_STAGE_PREFIX)):
                stage_checked["done"] = True
                return True
            return real_is_link(path)

        acl_calls: list[str] = []
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_is_link_or_junction", side_effect=_link_once), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, s: acl_calls.append(str(p))):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=True)
        self.assertTrue(stage_checked["done"])
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertIn("保护 ACL", str(ctx.exception))
        self.assertEqual(acl_calls, [])
        self._assert_no_stage_left(self.root)

        # 分支 2: 待加固路径 realpath 越出 root_path -> 拒绝
        def _deny_stage_within(root, path):
            if Path(path).name.startswith(hi.BUNDLED_PYTHON_STAGE_PREFIX):
                return False
            return real_within(root, path)

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi.host_state, "is_within_root", side_effect=_deny_stage_within), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, s: acl_calls.append(str(p))):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=True)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertIn("越出安装根", str(ctx.exception))
        self.assertEqual(acl_calls, [])
        self._assert_no_stage_left(self.root)

    def test_tx_old_python_rename_failure_keeps_old_runtime(self):
        base = _make_win_base(self.base)
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "old"}):
            hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        before = self._snapshot(self.root)
        real_rename = os.rename
        injected = {"done": False}

        def _flaky_rename(src, dst):
            if not injected["done"] and Path(src).name == "python" \
                    and Path(dst).name.startswith(hi.BUNDLED_PYTHON_OLD_PREFIX):
                injected["done"] = True
                raise OSError("模拟旧 python/ 被 daemon 占用")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "rename", side_effect=_flaky_rename), \
                mock.patch.object(hi, "_current_python_version", return_value="3.13.99"), \
                mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "new"}):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        self.assertTrue(injected["done"])
        self.assertEqual(ctx.exception.code, "bundled_python_replace_failed")
        self.assertEqual(self._snapshot(self.root), before)
        self._assert_no_stage_left(self.root)

    def test_tx_backup_state_json_rename_failure_rolls_back_old_python(self):
        base = _make_win_base(self.base)
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "old"}):
            hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        before = self._snapshot(self.root)
        real_rename = os.rename
        injected = {"done": False}

        def _flaky_rename(src, dst):
            # 旧 python/ 已改名备份, 再令 python.json 改名失败, 迫使回滚恢复旧 python/
            if not injected["done"] and Path(src).name == "python.json" \
                    and Path(dst).name.startswith(hi.BUNDLED_PYTHON_OLD_JSON_PREFIX):
                injected["done"] = True
                raise OSError("模拟备份态 python.json 改名失败")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "rename", side_effect=_flaky_rename), \
                mock.patch.object(hi, "_current_python_version", return_value="3.13.99"), \
                mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "new"}):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        self.assertTrue(injected["done"])
        self.assertEqual(ctx.exception.code, "bundled_python_replace_failed")
        self.assertEqual(self._snapshot(self.root), before)
        self._assert_no_stage_left(self.root)

    def test_tx_rollback_incomplete_reports_rollback_failed(self):
        base = _make_win_base(self.base)
        with mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "old"}):
            hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
        before = self._snapshot(self.root)
        real_rename = os.rename
        injected = {"json": False, "restore": False}

        def _flaky_rename(src, dst):
            s = str(src)
            if not injected["json"] and Path(src).name == "python.json" \
                    and Path(dst).name.startswith(hi.BUNDLED_PYTHON_OLD_JSON_PREFIX):
                injected["json"] = True
                raise OSError("模拟 python.json 改名失败")
            if not injected["restore"] and Path(src).name.startswith(hi.BUNDLED_PYTHON_OLD_PREFIX) \
                    and Path(dst).name == "python":
                injected["restore"] = True
                raise OSError("模拟恢复旧 python/ 失败")
            return real_rename(src, dst)

        try:
            with mock.patch.object(hi.os, "rename", side_effect=_flaky_rename), \
                    mock.patch.object(hi, "_current_python_version", return_value="3.13.99"), \
                    mock.patch.object(hi, "_self_check_bundled_python", return_value={"sys_prefix": "new"}):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._apply_bundle_python_tx(self.root, base, is_windows=True, apply_acl=False)
            self.assertTrue(injected["json"] and injected["restore"])
            self.assertEqual(ctx.exception.code, "bundled_python_rollback_failed")
            self.assertEqual(ctx.exception.__cause__.code, "bundled_python_replace_failed")
            self.assertEqual(hi.bundled_python_manifest_path(self.root).read_bytes(), before["python.json"])
            backups = [p for p in self.root.iterdir() if p.name.startswith(hi.BUNDLED_PYTHON_OLD_PREFIX)]
            self.assertEqual(len(backups), 1, "回滚不完整时保留旧 python/ 备份供人工恢复")
        finally:
            for p in self.root.iterdir():
                if p.name.startswith(hi.BUNDLED_PYTHON_OLD_PREFIX):
                    hi._remove_stage_item(p)

    def test_tx_bad_python_version_rejected(self):
        base = _make_win_base(self.base)
        for bad in ("3.13", "3.13.1.2", "abc", "3.13.1-rc1", "3.13.1/evil"):
            with self.subTest(version=bad):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._apply_bundle_python_tx(
                        self.root, base, is_windows=True, apply_acl=False, python_version=bad,
                    )
                self.assertEqual(ctx.exception.code, "bundled_python_bad_version")
        self.assertEqual(list(self.root.iterdir()), [])


class BundledPythonWiringTest(InstallFlowBase):
    """默认使用 InstallFlowBase 的 _deploy_bundled_runtime 桩验证载荷与安装接线。"""

    def _tx_payload_min(self) -> dict:
        return {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(self.root),
            "files": {},
            "staged_dir": "",
            "version_name": hi.version_dir_name(hi.RUNTIME_VERSION, hi.build_source_manifest(str(self.src))["digest"]),
            "previous_name": "",
            "xml": "",
            "task_signature": "",
            "data_dir": str(self.data),
            "stop_daemon": False,
            "task_exists": False,
        }

    def test_bundle_payload_python_base_prefix_validation(self):
        self.root.mkdir(parents=True, exist_ok=True)
        good_base = str(Path(sys.base_prefix).resolve())
        base_payload = self._tx_payload_min()
        base_payload["python_base_prefix"] = good_base

        bad_values = [None, 123, True, "", "   ", "relative\\py", "relative/posix", good_base + "\x00"]
        for bad in bad_values:
            with self.subTest(bad=repr(bad)):
                payload = dict(base_payload, python_base_prefix=bad)
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(payload)
                self.assertEqual(ctx.exception.code, "bad_payload")
        # 缺字段
        missing = dict(base_payload)
        missing.pop("python_base_prefix")
        with self.assertRaises(hi.InstallError) as ctx:
            hi.apply_payload(missing)
        self.assertEqual(ctx.exception.code, "bad_payload")
        # 不存在的目录 / 文件路径冒充目录
        file_as_dir = self.base / "not-a-dir.txt"
        file_as_dir.write_text("x", encoding="utf-8")
        for bad_path in (str(self.base / "no-such-prefix"), str(file_as_dir)):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.apply_payload(dict(base_payload, python_base_prefix=bad_path))
                self.assertEqual(ctx.exception.code, "bad_payload")
        # 所有非法载荷均未落地任何运行时目录或文件
        self.assertEqual(list(self.root.iterdir()), [])

        # 合法载荷走到部署接缝
        result = hi.apply_payload(base_payload)
        self.assertIn("version_changed", result)
        self.assertEqual(len(self.bundle_calls), 1)
        self.assertEqual(self.bundle_calls[0]["base_prefix"], good_base)

    def test_install_wiring_bundle_order_and_failure_rollback(self):
        order = []
        with mock.patch.object(hi, "_deploy_bundled_runtime") as dep, \
                mock.patch.object(hi, "_await_health") as health:
            def _dep(root, base_prefix, **kwargs):
                order.append("bundle")
                self.order.append("bundle")
                return self._fake_deploy_bundled_runtime(root, base_prefix, **kwargs)

            def _health(*a, **k):
                order.append("health")
                self.order.append("health")
                return self.health_resp

            dep.side_effect = _dep
            health.side_effect = _health
            # 模拟带在线旧 daemon 的升级场景, 才能验证「停旧 daemon 先于 bundle」的顺序铁律
            self.running = True
            self.task_state = "present"
            self.install()
        self.assertIn("bundle", order)
        self.assertIn("stop", self.order)
        self.assertIn("register", self.order)
        self.assertLess(max(i for i, x in enumerate(self.order) if x == "stop"),
                        self.order.index("bundle"))
        self.assertLess(self.order.index("bundle"), self.order.index("register"))
        self.assertLess(self.order.index("bundle"), self.order.index("health"))
        self.assertEqual(len(self.bundle_calls), 1)

        # 升级时自带运行时部署失败: 挂进现有事务回滚, current/旧 marker/python.json 不损坏, 未注册新任务
        baseline_name = hi.read_current(self.root)
        old_marker_bytes = (self.active_dir() / hi.VERSION_FILENAME).read_bytes()
        old_bundle_json = hi.bundled_python_manifest_path(self.root).read_bytes()
        self.bump_source("host_daemon.py", "print('daemon v2')\n")
        self.bundle_error = hi.InstallError("bundled_python_self_check_failed", "注入自带运行时自检失败")
        self.xmls.clear()
        with self.assertRaises(hi.InstallError) as ctx:
            self.install()
        self.assertEqual(ctx.exception.code, "bundled_python_self_check_failed")
        self.assertEqual(hi.read_current(self.root), baseline_name)
        self.assertEqual((self.active_dir() / hi.VERSION_FILENAME).read_bytes(), old_marker_bytes)
        self.assertEqual(hi.bundled_python_manifest_path(self.root).read_bytes(), old_bundle_json)
        self.assertEqual(self.xmls, [], "自带运行时失败时不得注册新任务")

        # 全新安装失败: 不留 current/启动器半安装态
        self.bundle_error = hi.InstallError("bundled_python_rpath_missing", "注入 rpath 失败")
        second = self.base / "second-fresh"
        with self.assertRaises(hi.InstallError) as ctx2:
            hi.install(str(second), source_dir=str(self.src), environ=self.env)
        self.assertEqual(ctx2.exception.code, "bundled_python_rpath_missing")
        self.assertFalse(hi.current_path(second).exists())
        self.assertFalse(hi.bundled_python_manifest_path(second).exists())
        self.assertEqual(self.xmls, [])

    def test_install_wiring_repairs_missing_bundle_without_task_change(self):
        apply_calls = []
        real_invoke_apply = hi._invoke_apply

        def _spy_invoke_apply(payload):
            apply_calls.append(payload)
            return real_invoke_apply(payload)

        with mock.patch.object(hi, "_invoke_apply", side_effect=_spy_invoke_apply):
            first = self.install()
            self.assertTrue(first["runtime_changed"])
            self.assertEqual(len(self.bundle_calls), 1)
            self.assertTrue(hi.bundled_python_manifest_path(self.root).is_file())

            # 同版本同清单幂等: 不重复 apply
            second = self.install()
            self.assertFalse(second["runtime_changed"])
            self.assertFalse(second["task_changed"])
            self.assertEqual(len(self.bundle_calls), 1)
            # 桩环境 self.elevated=True, _invoke_apply 直走 _apply_inprocess 而非 _run_elevated,
            # 因此以 _invoke_apply 调用次数而非假 UAC 次数核对「恰好一次 apply」。
            self.assertEqual(len(apply_calls), 1)
            self.assertEqual(self.elevated_calls, 0)

            # 自带运行时文件损坏 -> 即使宿主运行时/任务签名未变也触发 apply 修复
            (hi.bundled_python_dir(self.root) / "fake_python_marker.txt").write_text("tampered", encoding="utf-8")
            repaired = self.install()
            self.assertFalse(repaired["runtime_changed"])
            self.assertFalse(repaired["task_changed"])
            self.assertEqual(len(self.bundle_calls), 2)
            self.assertEqual(len(apply_calls), 2)
            self.assertTrue(hi._bundled_python_reusable(self.root))
            self.assertEqual((hi.bundled_python_dir(self.root) / "fake_python_marker.txt").read_text(encoding="utf-8"),
                             "fake-bundled-python\n")


class BundledPythonPosixApplyTest(unittest.TestCase):
    def test_posix_inprocess_deploys_bundle_skips_acl_and_task(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "posix-install"
            root.mkdir()
            payload = {
                "schema": hi.PAYLOAD_SCHEMA,
                "action": "install",
                "layout": "versioned",
                "root": str(root),
                "files": {},
                "staged_dir": "",
                "version_name": "1.0.0-00000000",
                "previous_name": "",
                "xml": "",
                "task_signature": "",
                "data_dir": str(root),
                "stop_daemon": False,
                "python_base_prefix": str(root),  # 由 _deploy_bundled_runtime 接缝消费, 传合法已存在目录
            }
            with mock.patch.object(hi, "IS_WINDOWS", False), \
                    mock.patch.object(hi, "_windows_security_api", wraps=hi._windows_security_api) as wsa, \
                    mock.patch.object(hi, "_register_task_xml") as reg, \
                    mock.patch.object(hi, "_start_task") as start, \
                    mock.patch.object(hi, "_deploy_bundled_runtime", return_value={"reused": False}) as dep:
                hi._apply_inprocess(payload)
            dep.assert_called_once()
            self.assertEqual(Path(dep.call_args.args[0]), root)
            self.assertFalse(dep.call_args.kwargs["is_windows"])
            wsa.assert_not_called()
            reg.assert_not_called()
            start.assert_not_called()

    def test_deploy_bundled_runtime_rejects_links_and_applies_acl(self):
        """不 patch 接缝: 落盘后 python/ 或 python.json 为链接报 unsafe_path, 正常路径各上一次保护 ACL。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            victim_dir = root / "victim-dir"
            victim_dir.mkdir()
            victim_file = root / "victim.txt"
            victim_file.write_text("do-not-touch", encoding="utf-8")
            with mock.patch.object(hi, "_apply_bundle_python_tx", return_value={"reused": False}) as tx, \
                    mock.patch.object(hi, "_apply_protected_acl") as acl:
                (root / "python").mkdir()
                (root / "python.json").write_text("{}", encoding="utf-8")
                hi._deploy_bundled_runtime(root, root)
                tx.assert_called_once()
                self.assertEqual(acl.call_args_list, [
                    mock.call(root / "python", hi._RUNTIME_ACL_SDDL),
                    mock.call(root / "python.json", hi._RUNTIME_ACL_SDDL),
                ])

                acl.reset_mock()
                (root / "python").rmdir()
                try:
                    os.symlink(str(victim_dir), str(root / "python"), target_is_directory=True)
                except OSError as exc:
                    self.skipTest(f"当前环境不允许创建符号链接: {exc}")
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._deploy_bundled_runtime(root, root)
                self.assertEqual(ctx.exception.code, "unsafe_path")
                acl.assert_not_called()
                (root / "python").unlink()

                (root / "python").mkdir()
                (root / "python.json").unlink()
                os.symlink(str(victim_file), str(root / "python.json"))
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._deploy_bundled_runtime(root, root)
                self.assertEqual(ctx.exception.code, "unsafe_path")
                acl.assert_not_called()
                (root / "python.json").unlink()
                self.assertEqual(victim_file.read_text(encoding="utf-8"), "do-not-touch")


class BundledPythonRealSmokeTest(unittest.TestCase):
    """真实 sys.base_prefix 复制 + 自检只跑一次(类级共享); 幂等第二次断言零重建。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmp = tempfile.TemporaryDirectory(prefix="bundled-real-smoke-")
        cls.root = Path(cls._tmp.name) / "install-root"
        cls.root.mkdir(parents=True)
        cls.is_win = hi.IS_WINDOWS
        cls.first_report = hi._apply_bundle_python_tx(
            cls.root, sys.base_prefix, is_windows=cls.is_win,
            scripts_dir=SCRIPTS_DIR, apply_acl=False,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        super().tearDownClass()

    def test_real_uv_python_runtime_deploy_smoke(self):
        py_dir = hi.bundled_python_dir(self.root)
        manifest_path = hi.bundled_python_manifest_path(self.root)
        self.assertFalse(self.first_report["reused"])
        expected_exe = py_dir / ("pythonw.exe" if self.is_win else "bin/python3")
        self.assertTrue(expected_exe.is_file(), f"自带解释器不存在: {expected_exe}")

        sc = self.first_report["self_check"]
        # 计划 A-2: 自检在暂存目标解释器目录内跑, sys.prefix 必等于该暂存目录且绝不串回源 base_prefix
        sc_prefix = os.path.normcase(os.path.normpath(sc["sys_prefix"]))
        sc_base = os.path.normcase(os.path.normpath(sc["base_prefix"]))
        src_base = os.path.normcase(os.path.normpath(str(Path(sys.base_prefix).resolve())))
        stage_prefix = os.path.normcase(os.path.normpath(str(self.root / hi.BUNDLED_PYTHON_STAGE_PREFIX)))
        self.assertTrue(sc_prefix.startswith(stage_prefix), f"自检未在自带暂存目录运行: {sc_prefix}")
        self.assertEqual(sc_prefix, sc_base, "自检 sys.base_prefix 不应串回源或其它路径")
        self.assertNotEqual(sc_prefix, src_base, "自检 sys.prefix 不得串回源 base_prefix")
        self.assertNotEqual(sc_base, src_base, "自检 sys.base_prefix 不得串回源 base_prefix")
        self.assertTrue(os.path.normcase(os.path.normpath(sc["executable"])).startswith(sc_prefix + os.sep),
                        f"自检解释器不在暂存目录内: {sc['executable']}")
        for mod in ("zlib", "ssl", "_ssl", "_ctypes", "ctypes"):
            self.assertIn(mod, sc["modules"], f"自检未确认导入 {mod}")

        meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], 1)
        self.assertEqual(meta["python_version"], f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
        self.assertEqual(meta["files"], hi._runtime_tree_manifest(py_dir))
        self.assertEqual(meta["digest"], hi._bundled_python_digest(meta["python_version"], meta["files"]))
        self.assertFalse([p for p in py_dir.rglob("*") if p.is_symlink()])

        # 第二次同参幂等: 不重采集、不跑自检、不重写 python.json
        mtime_before = manifest_path.stat().st_mtime_ns
        with mock.patch.object(hi, "_self_check_bundled_python", wraps=hi._self_check_bundled_python) as sc_spy, \
                mock.patch.object(hi, "_collect_python_runtime", wraps=hi._collect_python_runtime) as coll_spy:
            second = hi._apply_bundle_python_tx(
                self.root, sys.base_prefix, is_windows=self.is_win,
                scripts_dir=SCRIPTS_DIR, apply_acl=False,
            )
        self.assertTrue(second["reused"])
        sc_spy.assert_not_called()
        coll_spy.assert_not_called()
        self.assertEqual(manifest_path.stat().st_mtime_ns, mtime_before)

    def test_real_uv_python_runtime_deploy_pyc_idempotence(self):
        """D7/Q2=A: 自带解释器真实运行写 __pycache__/*.pyc 后清单不漂移, 幂等重装零重建。"""
        py_dir = hi.bundled_python_dir(self.root)
        manifest_path = hi.bundled_python_manifest_path(self.root)
        meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        exe = py_dir / "python.exe" if self.is_win and (py_dir / "python.exe").is_file() else (
            py_dir / "pythonw.exe" if self.is_win else py_dir / "bin" / "python3"
        )
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ("LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONHOME")}
        proc = subprocess.run(
            [str(exe), "-I", "-c", "import zlib, ssl, _ssl, _ctypes, ctypes, multiprocessing"],
            env=clean_env, capture_output=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        pycs = list(py_dir.rglob("*.pyc"))
        self.assertTrue(pycs, "自带解释器运行应生成 __pycache__/*.pyc(未加 -B)")
        self.assertTrue(any("__pycache__" in p.parts for p in pycs))
        self.assertEqual(hi._runtime_tree_manifest(py_dir), meta["files"], "pyc 不得引起清单漂移")
        self.assertTrue(hi._bundled_python_reusable(
            self.root, python_version=meta["python_version"], is_windows=self.is_win,
        ))
        mtime_before = manifest_path.stat().st_mtime_ns
        with mock.patch.object(hi, "_self_check_bundled_python", wraps=hi._self_check_bundled_python) as sc_spy, \
                mock.patch.object(hi, "_collect_python_runtime", wraps=hi._collect_python_runtime) as coll_spy:
            third = hi._apply_bundle_python_tx(
                self.root, sys.base_prefix, is_windows=self.is_win,
                scripts_dir=SCRIPTS_DIR, apply_acl=False,
            )
        self.assertTrue(third["reused"])
        sc_spy.assert_not_called()
        coll_spy.assert_not_called()
        self.assertEqual(manifest_path.stat().st_mtime_ns, mtime_before)


class TaskInterpreterTests(InstallFlowBase):
    """task-interpreter(计划 §03 主线 B): 任务解释器切换、提权自举与 acl_verified 告警纠偏。"""

    def test_task_definition_bundled_command_both_platforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            for is_win, expected_rel in ((True, "python/pythonw.exe"), (False, "python/bin/python3")):
                with mock.patch.object(hi, "IS_WINDOWS", is_win):
                    spec = hi._task_definition(root, data_dir)
                    command = str(spec["command"])
                    self.assertEqual(command, str(root / Path(expected_rel)))
                    _assert_bundled_task_python(self, root, command)
                    # 计划 §03 B4: 启动参数保持 [script, "--data-dir", data_dir], 不加 -I
                    self.assertEqual(
                        spec["arguments"],
                        hi.subprocess.list2cmdline([
                            str(hi.runtime_dir(root) / "host_daemon.py"), "--data-dir", str(data_dir),
                        ]),
                    )
                    expected_xml_command = hi.xml_escape(hi.subprocess.list2cmdline([command]))
                    self.assertIn(f"<Command>{expected_xml_command}</Command>", hi.build_task_xml(spec))
                    bare = {k: v for k, v in spec.items() if k != "signature"}
                    self.assertEqual(spec["signature"], hi.host_protocol.HOST_VERSION.task_signature(bare))

    def test_posix_install_records_bundled_command_and_skips_task(self):
        """计划 §03 B1/D6: POSIX 仍 task_skipped=True, 仅把自带解释器写进 marker 供展示与告警判定。"""
        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.install()
        self.assertTrue(result["task_skipped"])
        self.assertEqual(result["task_state"], "unsupported")
        self.assertEqual(result["interpreter_warning"], "")
        self.assertEqual(self.elevated_calls, 0)
        marker = self.marker()
        expected = str(self.root / "python" / "bin" / "python3")
        self.assertEqual(marker["task"]["command"], expected)
        self.assertTrue(Path(expected).is_file())
        # 计划 §03 D / legacy-migrate: POSIX 跳过任务注册但 marker task_signature 与目标 spec 签名一致
        with mock.patch.object(hi, "IS_WINDOWS", False):
            expected_sig = hi._task_definition(self.root, self.data)["signature"]
        self.assertEqual(marker["task_signature"], expected_sig)
        self.assertEqual(hi.interpreter_warning(expected, {"HOME": str(self.base)}, elevated_task=False), "")

    def test_elevated_bootstrap_python_bundled_and_fallback(self):
        """计划 §03 B2 / F2: 自带可复用且 ACL 写保护核验通过才用自带路径, 否则回退 sys.executable。"""
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self._fake_deploy_bundled_runtime(self.root, sys.base_prefix)
            bundled = hi.bundled_task_python(self.root)
            self.assertTrue(Path(bundled).is_file())
            # ACL 未核验通过 -> 不把提权执行切到自带解释器, 回退 sys.executable 绝对路径
            with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False) as acl:
                self.assertEqual(
                    os.path.normcase(hi.elevated_bootstrap_python(self.root)),
                    os.path.normcase(os.path.abspath(sys.executable)),
                )
                acl.assert_called_once_with(self.root)
            # ACL 写保护实测通过 -> 切到自带 pythonw.exe
            with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True) as acl:
                self.assertEqual(hi.elevated_bootstrap_python(self.root), bundled)
                acl.assert_called_once_with(self.root)
            # F14: ACL 核验抛 OSError -> 兜底回退 sys.executable 绝对路径
            with mock.patch.object(hi, "_bundled_acl_is_protected", side_effect=OSError("denied")) as acl:
                self.assertEqual(
                    os.path.normcase(hi.elevated_bootstrap_python(self.root)),
                    os.path.normcase(os.path.abspath(sys.executable)),
                )
                acl.assert_called_once_with(self.root)
            # 清单缺失 -> 回退当前 sys.executable 绝对路径(且不查 ACL)
            hi.bundled_python_manifest_path(self.root).unlink()
            with mock.patch.object(hi, "_bundled_acl_is_protected", side_effect=AssertionError("不应查 ACL")):
                self.assertEqual(
                    os.path.normcase(hi.elevated_bootstrap_python(self.root)),
                    os.path.normcase(os.path.abspath(sys.executable)),
                )
            # 清单损坏(文件内容被改) -> 同样回退
            self._fake_deploy_bundled_runtime(self.root, sys.base_prefix)
            (hi.bundled_python_dir(self.root) / "fake_python_marker.txt").write_text("tampered", encoding="utf-8")
            with mock.patch.object(hi, "_bundled_acl_is_protected", side_effect=AssertionError("不应查 ACL")):
                self.assertEqual(
                    os.path.normcase(hi.elevated_bootstrap_python(self.root)),
                    os.path.normcase(os.path.abspath(sys.executable)),
                )
            # sys.executable 即便给相对形态也归一成绝对路径
            with mock.patch.object(hi.sys, "executable", "relative/python.exe"):
                self.assertTrue(os.path.isabs(hi.elevated_bootstrap_python(self.root)))

        # POSIX 无提权子进程: _run_elevated_apply 维持 _apply_inprocess, 不触发 bootstrap/提权
        sentinel = {"inprocess": True}
        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.object(hi, "_apply_inprocess", return_value=sentinel) as inproc, \
                mock.patch.object(hi, "elevated_bootstrap_python", side_effect=AssertionError("POSIX 不应调用")), \
                mock.patch.object(hi, "_run_elevated", side_effect=AssertionError("POSIX 不应提权")):
            self.assertIs(hi._run_elevated_apply({"root": str(self.root)}), sentinel)
        inproc.assert_called_once_with({"root": str(self.root)})

    def test_interpreter_warning_acl_verified_semantics(self):
        """计划 §03 B3 / §07: acl_verified=True 只跳过第二段, 易变路径检查照常; 路径在 <root>\\python 但未核验仍告警。"""
        env = {"LOCALAPPDATA": r"C:\Users\u\AppData\Local", "APPDATA": r"C:\Users\u\AppData\Roaming"}
        bundled_like = r"C:\Users\u\AppData\Local\commands-host\python\pythonw.exe"
        # 路径在 <root>\python 下但 acl_verified=False: 第二段告警必须在, 不凭路径免报
        unverified = hi.interpreter_warning(bundled_like, env, elevated_task=True, acl_verified=False)
        self.assertIn("当前用户可写", unverified)
        self.assertIn("HighestAvailable", unverified)
        # ACL 已核验通过: 第二段消失, 返回空
        self.assertEqual(hi.interpreter_warning(bundled_like, env, elevated_task=True, acl_verified=True), "")
        # 易变路径检查照常跑: 即使 acl_verified=True 也不吞第一段
        unstable = r"C:\Users\u\AppData\Roaming\uv\python\cpython-3.13\pythonw.exe"
        self.assertIn(
            "易被重建",
            hi.interpreter_warning(unstable, env, elevated_task=True, acl_verified=True),
        )
        # 未传 True 的既有全部用例口径不变
        self.assertIn("当前用户可写", hi.interpreter_warning(unstable, env))
        self.assertIn("易被重建", hi.interpreter_warning(unstable, env))
        # POSIX: 自带 bin/python3 返回空; HOME/pyenv 非自带路径不误报提权告警
        posix_env = {"HOME": "/home/u"}
        self.assertEqual(
            hi.interpreter_warning("/home/u/commands-host/python/bin/python3", posix_env,
                                   elevated_task=False, acl_verified=False),
            "",
        )
        self.assertEqual(
            hi.interpreter_warning("/home/u/.pyenv/versions/3.13/bin/python3", posix_env,
                                   elevated_task=False, acl_verified=False),
            "",
        )

    def test_install_and_inspect_acl_verified_wiring(self):
        """计划 §03 B3 / §07: install/inspect 走同一个 _bundled_acl_is_protected, 未核验不免报, POSIX 恒 False。"""
        env = {"LOCALAPPDATA": str(self.base)}
        # 计划 §03 C-4 c: 双验证口径与 _bundled_acl_is_protected 一致; ACL 未核验通过时安装 fail-closed,
        # 抛 acl_harden_failed 且不注册新任务(不再「带告警放行安装」); 只读 inspect 仍如实告警并给 acl_verified=False。
        with mock.patch.dict(self.env, env), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False) as acl:
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
            self.assertEqual(ctx.exception.code, "acl_harden_failed")
            self.assertEqual(self.xmls, [], "ACL 未核验通过绝不注册最高权限任务")
            self.assertFalse(hi.current_path(self.root).exists())
        self.assertGreaterEqual(acl.call_count, 1)
        acl.assert_any_call(self.root)
        # c 步失败回滚会尽力拉起 daemon(打桩 _start_task 置 running=True); 本用例 task_state 仍为 absent,
        # 进入下一段干净安装前复位 mock 运行态, 避免与 ACL 无关的 daemon_running 干扰。
        self.running = False
        # ACL 核验通过时正常安装且 install/inspect 均 acl_verified=True, 两段告警均不出现
        with mock.patch.dict(self.env, env), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True):
            verified = self.install()
            self.assertEqual(verified["interpreter_warning"], "")
            self.assertTrue(verified["acl_verified"])
            self.assertTrue(self.inspect()["acl_verified"])
            self.assertEqual(self.inspect()["interpreter_warning"], "")
        # 绝不只凭路径相等判 True: 自带路径 + 只读 DACL 核验 False 时 inspect 告警仍在, 且升级安装被 c 步拒绝
        with mock.patch.dict(self.env, env), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False):
            self.assertEqual(self.inspect()["task_command"], hi.bundled_task_python(self.root))
            self.assertIn("当前用户可写", self.inspect()["interpreter_warning"])
            self.assertFalse(self.inspect()["acl_verified"])
            self.xmls.clear()
            with self.assertRaises(hi.InstallError) as ctx2:
                self.install(force=True)
            self.assertEqual(ctx2.exception.code, "acl_harden_failed")
            self.assertEqual(self.xmls, [])
        # POSIX 恒 False: 用独立干净 root/env 从零安装到 marker, 不与前面 Windows marker 混用
        # (同 root 下 Windows marker 幂等复用会让 inspect 读回 pythonw.exe, 应属 legacy-migrate 纠偏范围)
        posix_root = self.base / "posix-install"
        posix_env = {
            "COMMANDS_HOST_INSTALL_DIR": str(posix_root),
            "COMMANDS_HOST_DATA_DIR": str(self.base / "posix-data"),
            "HOME": str(self.base),
        }
        real_manifest = hi.build_source_manifest

        def _posix_inspect():
            with mock.patch.object(hi, "build_source_manifest",
                                   side_effect=lambda *a, **k: real_manifest(str(self.src))):
                return hi.inspect_install(str(posix_root), environ=posix_env)

        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.object(hi, "_bundled_acl_is_protected", side_effect=AssertionError("POSIX 恒 False")):
            posix_result = hi.install(str(posix_root), source_dir=str(self.src), environ=posix_env)
            posix_info = _posix_inspect()
        self.assertTrue(posix_result["task_skipped"])
        self.assertEqual(posix_result["task_state"], "unsupported")
        self.assertEqual(posix_result["interpreter_warning"], "")
        self.assertEqual(posix_info["interpreter_warning"], "")
        expected_posix_cmd = str(posix_root / "python" / "bin" / "python3")
        self.assertEqual(posix_info["task_command"], expected_posix_cmd)
        posix_marker = hi.resolve_active_version(posix_root)["marker"]
        self.assertEqual(posix_marker["task"]["command"], expected_posix_cmd)
        self.assertTrue(Path(expected_posix_cmd).is_file())

    def test_bundled_acl_is_protected_readonly_branches(self):
        """_bundled_acl_is_protected 只读 DACL 判据各分支; 任何未核验通过情形一律 False。"""
        self.assertEqual(hi._WIN_INHERITED_ACE, 0x10, "INHERITED_ACE 必须是 WinNT.h 的 0x10")
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertFalse(self._real_bundled_acl_is_protected(self.root))
        exe_path = hi.bundled_python_dir(self.root) / "pythonw.exe"
        exe_path.parent.mkdir(parents=True, exist_ok=True)
        exe_path.write_bytes(b"")
        user_sid = "S-1-5-21-USER"
        protected = ("S-1-5-32-544", hi._WIN_SE_DACL_PROTECTED, [
            (0, 0, 0x00120089, "S-1-5-18"),   # SY read
            (0, 0, 0x001F01FF, "S-1-5-32-544"),  # BA full
            (0, 0, 0x00120089, "S-1-5-32-545"),  # BU read+execute(GRGX)
        ])
        # 解释器文件由 _RUNTIME_ACL_SDDL 的 OICI 继承 ACE 而来, 属主 BA 且无 blocked 写 ACE 即通过
        protected_exe = ("S-1-5-32-544", 0, [
            (0, 0x10, 0x00120089, "S-1-5-32-545"),  # 继承的 BU GRGX
            (0, 0x10, 0x001F01FF, "S-1-5-32-544"),  # 继承的 BA full
        ])

        def _win_readback(readback, *, exe_override=None):
            def _dispatch(p):
                if Path(p) == exe_path:
                    return exe_override if exe_override is not None else protected_exe
                return readback
            return _dispatch

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_current_user_sid_string", return_value=user_sid), \
                mock.patch.object(hi, "_win_dacl_readback", side_effect=_win_readback(protected)):
            self.assertTrue(self._real_bundled_acl_is_protected(self.root))

        # 守卫: root / py_dir / exe 任一为链接或 py_dir 缺失 -> False, 不读 DACL
        for label, target in (("root", self.root), ("py_dir", exe_path.parent), ("exe", exe_path)):
            with self.subTest(link_guard=label), \
                    mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi, "_is_link_or_junction",
                                      side_effect=lambda p: Path(p) == target), \
                    mock.patch.object(hi, "_win_dacl_readback",
                                      side_effect=AssertionError("链接守卫应先拒绝")):
                self.assertFalse(self._real_bundled_acl_is_protected(self.root))
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "bundled_python_dir", return_value=self.base / "no-such-py"), \
                mock.patch.object(hi, "_win_dacl_readback",
                                  side_effect=AssertionError("缺失 py_dir 应先拒绝")):
            self.assertFalse(self._real_bundled_acl_is_protected(self.root))
        # F15: py_dir 存在但自带解释器文件缺失 -> False 且不读 DACL
        exe_path.unlink()
        try:
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi, "_win_dacl_readback",
                                      side_effect=AssertionError("缺失解释器文件应先拒绝")):
                self.assertFalse(self._real_bundled_acl_is_protected(self.root))
        finally:
            exe_path.write_bytes(b"")

        bad_dir_results = [
            ((user_sid, hi._WIN_SE_DACL_PROTECTED, []), "属主为当前用户"),
            (("", hi._WIN_SE_DACL_PROTECTED, []), "空 owner"),
            (("S-1-5-32-544", 0, []), "DACL 未受保护"),
            (("S-1-5-32-544", hi._WIN_SE_DACL_PROTECTED, [(0, 0, 0x001F01FF, user_sid)]), "当前用户写 ACE"),
            (("S-1-5-32-544", hi._WIN_SE_DACL_PROTECTED, [(0, 0, 0x001F01FF, "S-1-5-32-545")]), "BU 写 ACE"),
            (("S-1-5-32-544", hi._WIN_SE_DACL_PROTECTED, [(0, 0, 0x001F01FF, "S-1-1-0")]), "Everyone 写 ACE"),
            (("S-1-5-32-544", hi._WIN_SE_DACL_PROTECTED, [(0, 0x10, 0x00120089, "S-1-5-32-545")]), "目录含继承 ACE"),
        ]
        for bad, label in bad_dir_results:
            with self.subTest(dir_case=label):
                with mock.patch.object(hi, "IS_WINDOWS", True), \
                        mock.patch.object(hi, "_current_user_sid_string", return_value=user_sid), \
                        mock.patch.object(hi, "_win_dacl_readback", side_effect=_win_readback(bad)):
                    self.assertFalse(self._real_bundled_acl_is_protected(self.root), label)

        # root 与 py_dir 分别受保护/非受保护 -> 任一不合规即 False
        for label, root_res, py_res in (
            ("root_ok_py_bad", protected, ("S-1-5-32-544", 0, [])),
            ("root_bad_py_ok", ("S-1-5-32-544", 0, []), protected),
        ):
            with self.subTest(mismatch=label):
                def _mismatch(p, root_res=root_res, py_res=py_res):
                    if Path(p) == self.root:
                        return root_res
                    if Path(p) == exe_path.parent:
                        return py_res
                    return protected_exe
                with mock.patch.object(hi, "IS_WINDOWS", True), \
                        mock.patch.object(hi, "_current_user_sid_string", return_value=user_sid), \
                        mock.patch.object(hi, "_win_dacl_readback", side_effect=_mismatch):
                    self.assertFalse(self._real_bundled_acl_is_protected(self.root))

        # F3: 解释器文件自身属主/写 ACE 核验(允许继承 ACE, 但不许 blocked 写 ACE 或属主失守)
        bad_exe_results = [
            (("", 0, []), "exe 空 owner"),
            ((user_sid, 0, []), "exe 属主为当前用户"),
            (("S-1-1-0", 0, []), "exe 属主为 Everyone"),
            (("S-1-5-32-544", 0, [(0, 0x10, 0x001F01FF, user_sid)]), "exe 继承当前用户写 ACE"),
            (("S-1-5-32-544", 0, [(0, 0x10, 0x001F01FF, "S-1-5-32-545")]), "exe 继承 BU 写 ACE"),
            (("S-1-5-32-544", 0, [(0, 0x10, 0x001F01FF, "S-1-1-0")]), "exe 继承 Everyone 写 ACE"),
        ]
        for bad_exe, label in bad_exe_results:
            with self.subTest(exe_case=label):
                with mock.patch.object(hi, "IS_WINDOWS", True), \
                        mock.patch.object(hi, "_current_user_sid_string", return_value=user_sid), \
                        mock.patch.object(hi, "_win_dacl_readback",
                                          side_effect=_win_readback(protected, exe_override=bad_exe)):
                    self.assertFalse(self._real_bundled_acl_is_protected(self.root), label)

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_current_user_sid_string", return_value=user_sid), \
                mock.patch.object(hi, "_win_dacl_readback", side_effect=OSError("denied")):
            self.assertFalse(self._real_bundled_acl_is_protected(self.root))  # 读回失败不制造假成功

    def test_bundled_interpreter_acl_verified_direct(self):
        """F11: _bundled_interpreter_acl_verified 仅自带解释器路径且 Windows ACL 核验通过才为 True。"""
        bundled = hi.bundled_task_python(self.root)
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True) as acl:
            self.assertTrue(hi._bundled_interpreter_acl_verified(self.root, bundled))
            acl.assert_called_once_with(self.root)
            for other in (str(self.root / "other" / "pythonw.exe"), "", None, 123, []):
                with self.subTest(command=repr(other)):
                    acl.reset_mock()
                    self.assertFalse(hi._bundled_interpreter_acl_verified(self.root, other))
                    acl.assert_not_called()
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False):
            self.assertFalse(hi._bundled_interpreter_acl_verified(self.root, bundled))
        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.object(hi, "_bundled_acl_is_protected",
                                  side_effect=AssertionError("POSIX 恒 False")):
            self.assertFalse(hi._bundled_interpreter_acl_verified(self.root, hi.bundled_task_python(self.root)))

    def test_win_dacl_readback_winapi_stub(self):
        """F9: 直接打桩 ctypes.WinDLL, 覆盖正常 SID/ACE 解析、GetSecurityDescriptorControl 签名、各失败分支与 LocalFree。"""
        import ctypes
        from ctypes import wintypes

        class _FakeAce(ctypes.Structure):
            _fields_ = [
                ("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte),
                ("AceSize", wintypes.USHORT), ("Mask", wintypes.DWORD), ("SidStart", wintypes.DWORD),
            ]

        class _FakeDll:
            def __init__(self, free_calls):
                self.free_calls = free_calls
                self.gnsi_rc = 0
                self.control_ok = True
                self.control_value = hi._WIN_SE_DACL_PROTECTED
                self.get_acl_ok = True
                self.get_ace_ok = True
                self.convert_ok = True
                self.open_token_ok = True
                self.get_token_ok = True
                self.ace_count = 1
                self.sid_text = "S-1-5-21-USER"
                self.control_sig = None
                self.ace_buf = _FakeAce(0, 0, ctypes.sizeof(_FakeAce), 0x00120089, 1)
                self.ace_addr = ctypes.addressof(self.ace_buf)

            def __getattr__(self, item):
                fn = lambda *a, **k: self._call(item, a)
                setattr(self, item, fn)
                return fn

            def _call(self, name, args):
                if name == "GetNamedSecurityInfoW":
                    if self.gnsi_rc:
                        return self.gnsi_rc
                    args[3]._obj.value = 0x1000
                    args[5]._obj.value = 0x2000
                    args[7]._obj.value = 0x3000
                    return 0
                if name == "GetSecurityDescriptorControl":
                    self.control_sig = list(self.GetSecurityDescriptorControl.argtypes)
                    if not self.control_ok:
                        return 0
                    args[1]._obj.value = self.control_value
                    return 1
                if name == "ConvertSidToStringSidW":
                    if not self.convert_ok:
                        return 0
                    args[1]._obj.value = self.sid_text
                    return 1
                if name == "GetAclInformation":
                    if not self.get_acl_ok:
                        return 0
                    args[1]._obj.AceCount = self.ace_count
                    return 1
                if name == "GetAce":
                    if not self.get_ace_ok:
                        return 0
                    args[2]._obj.value = self.ace_addr
                    return 1
                if name == "LocalFree":
                    self.free_calls.append(args[0])
                    return None
                if name == "GetCurrentProcess":
                    return 0x42
                if name == "OpenProcessToken":
                    return 1 if self.open_token_ok else 0
                if name == "GetTokenInformation":
                    return 1 if self.get_token_ok else 0
                if name == "CloseHandle":
                    return 1
                return 1

        free_calls: list = []
        adv = _FakeDll(free_calls)
        kern = _FakeDll(free_calls)
        dlls = {"advapi32": adv, "kernel32": kern}

        with mock.patch.object(hi.ctypes, "WinDLL", side_effect=lambda name, **k: dlls[name]):
            owner, control, aces = hi._win_dacl_readback(r"C:\fake\root")
            self.assertEqual(adv.control_sig, [
                ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD),
            ])
            self.assertEqual(owner, "S-1-5-21-USER")
            self.assertEqual(control, hi._WIN_SE_DACL_PROTECTED)
            self.assertEqual(aces, [(0, 0, 0x00120089, "S-1-5-21-USER")])
            # owner SID + ACE SID + SD 共 3 次 LocalFree
            self.assertEqual(len(free_calls), 3)

            # 各 WinAPI 失败分支 -> OSError, 且 sd 仍被 LocalFree 释放
            for label, attr, value, expect, freed in (
                ("GetNamedSecurityInfoW", "gnsi_rc", 5, "GetNamedSecurityInfoW 失败", 0),
                ("GetSecurityDescriptorControl", "control_ok", False, "GetSecurityDescriptorControl 失败", 1),
                ("GetAclInformation", "get_acl_ok", False, "GetAclInformation 失败", 2),
                ("GetAce", "get_ace_ok", False, "GetAce 失败", 2),
            ):
                with self.subTest(fail=label):
                    before = len(free_calls)
                    setattr(adv, attr, value)
                    try:
                        with self.assertRaises(OSError) as ctx:
                            hi._win_dacl_readback(r"C:\fake\root")
                        self.assertIn(expect, str(ctx.exception))
                        self.assertEqual(len(free_calls), before + freed)
                    finally:
                        setattr(adv, attr, 0 if attr == "gnsi_rc" else True)

            # ConvertSidToStringSidW 转换失败 -> owner/ACE sid 为空串但不抛
            adv.convert_ok = False
            owner, _control, aces = hi._win_dacl_readback(r"C:\fake\root")
            self.assertEqual(owner, "")
            self.assertEqual(aces[0][3], "")
            adv.convert_ok = True

            # _current_user_sid_string 正常与失败分支 + LocalFree
            before = len(free_calls)
            self.assertEqual(hi._current_user_sid_string(), "S-1-5-21-USER")
            self.assertEqual(len(free_calls), before + 1, "SID 字符串缓冲区必须 LocalFree 释放一次")
            for label, attr in (("OpenProcessToken", "open_token_ok"), ("GetTokenInformation", "get_token_ok")):
                with self.subTest(token_fail=label):
                    before = len(free_calls)
                    setattr(adv, attr, False)
                    with self.assertRaises(OSError):
                        hi._current_user_sid_string()
                    self.assertEqual(len(free_calls), before)
                    setattr(adv, attr, True)
            adv.convert_ok = False
            with self.assertRaises(OSError):
                hi._current_user_sid_string()
            adv.convert_ok = True

    def test_run_elevated_apply_windows_bundled_bootstrap(self):
        """F12: Windows 提权分支无 root payload 走环境变量回退; ACL 核验通过才用自带解释器, 否则回退 sys.executable。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._fake_deploy_bundled_runtime(root, sys.base_prefix)
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.dict(os.environ, {"COMMANDS_HOST_INSTALL_DIR": str(root)}, clear=False), \
                    mock.patch.object(hi, "_run_elevated", return_value=(0, "")) as run:
                # 无 root payload -> _resolve_root(None, os.environ) 回退到环境变量指定的 root
                with mock.patch.object(hi, "_bundled_python_reusable",
                                       wraps=hi._bundled_python_reusable) as reusable:
                    hi._run_elevated_apply({"schema": hi.PAYLOAD_SCHEMA})
                reusable.assert_called_once_with(str(root))
                self.assertEqual(run.call_args.args[0][1], str(Path(hi.__file__).resolve()))
                # ACL 未通过 -> 回退 sys.executable
                with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=False):
                    hi._run_elevated_apply({"root": str(root)})
                self.assertEqual(
                    os.path.normcase(run.call_args.args[0][0]),
                    os.path.normcase(os.path.abspath(sys.executable)),
                )
                # ACL 通过 -> args[0] 等于 bundled_task_python(root)
                with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True):
                    hi._run_elevated_apply({"root": str(root)})
                self.assertEqual(run.call_args.args[0][0], hi.bundled_task_python(root))


class RootAcl(InstallFlowBase):
    """root-acl(计划 §03 权限矩阵与主线 C 1-5 / §04 root-acl): 单点路径、布局 ACL、顺序铁律与自包含卸载。"""

    # ---------------------------------------------------------- 通用辅助

    _REAL_NON_ELEVATED_PROBE = staticmethod(hi._non_elevated_acl_write_probe)

    @staticmethod
    def _sddl_parts(sddl: str):
        owner = sddl[2:sddl.index("G:")]
        d_part = sddl[sddl.index("D:") + 2:]
        dacl_flags = d_part[:d_part.index("(")]
        aces = []
        rest = sddl[sddl.index("("):]
        for chunk in rest.split("(")[1:]:
            body = chunk[:chunk.index(")")]
            parts = body.split(";")
            if len(parts) >= 6:
                aces.append((parts[0], parts[1], parts[2], parts[5]))
        return owner, dacl_flags, aces

    def _assert_runtime_sddl(self, sddl: str):
        owner, dacl_flags, aces = self._sddl_parts(sddl)
        self.assertEqual(owner, "BA", "<root>/python 属主必须为 BA, 严禁当前用户(隐式 WRITE_DAC)")
        self.assertIn("P", dacl_flags, "DACL 必须带 D:P 保护位禁继承")
        write_tokens = ("M", "W", "FA", "WD", "WA", "DC")
        for ace_type, _flags, rights, sid in aces:
            self.assertEqual(ace_type, "A")
            if sid in {self.test_user_sid, "S-1-5-32-545", "S-1-1-0", "BU", "WD"}:
                for tok in write_tokens:
                    self.assertNotIn(tok, rights, f"受限 SID {sid} 不得持有写权限 {rights}")

    def _assert_work_sddl(self, sddl: str, sid: str):
        owner, dacl_flags, aces = self._sddl_parts(sddl)
        self.assertEqual(owner, "BA", "work/数据子目录属主同样必须为 BA")
        self.assertIn("P", dacl_flags)
        self.assertNotIn("M;;;", sddl, "SDDL 权限段不支持 icacls M 缩写, 必须使用 0x1301bf(F1)")
        self.assertIn(
            ("A", "OICI", "0x1301bf", sid), aces,
            f"work/数据子目录必须含当前用户 SID 的 Modify(0x1301bf) ACE, 实得 {aces}",
        )

    def _tx_payload(self, *, bump=False, xml_override=None, previous_name=None,
                    stop_daemon=True, data_dir=None, extra=None):
        if bump:
            self.bump_source()
        manifest = hi.build_source_manifest(str(self.src))
        root = self.root
        files = {name: meta["sha256"] for name, meta in manifest["files"].items()}
        stage = hi._stage_runtime_files(root, manifest) if files else None
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, manifest["digest"])
        if previous_name is None:
            previous_name = hi.read_current(root) if hi.current_path(root).exists() else ""
        effective_data = Path(data_dir) if data_dir is not None else self.data
        spec = hi._task_definition(root, effective_data)
        xml_text = hi.build_task_xml(spec) if xml_override is None else xml_override
        task_spec = None
        if xml_text.strip():
            task_spec = {
                "name": spec["name"], "user": spec["user"], "command": spec["command"],
                "arguments": spec["arguments"], "script": spec["script"],
                "data_dir": spec["data_dir"], "working_dir": spec["working_dir"],
            }
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(root),
            "error_path": str(hi._error_path(root)),
            "warning_path": str(hi._warning_path(root)),
            "files": files,
            "staged_dir": str(stage) if stage else "",
            "version_name": new_name,
            "previous_name": previous_name,
            "xml": xml_text,
            "task_signature": spec["signature"] if xml_text.strip() else "",
            "task": task_spec,
            "installed_at": hi._now_iso(),
            "data_dir": str(effective_data),
            "python_base_prefix": str(Path(sys.base_prefix).resolve()),
            "stop_daemon": stop_daemon,
            "task_exists": self.task_state == "present",
            "user_sid": self.test_user_sid,
        }
        if extra:
            payload.update(extra)
        return payload

    # ---------------------------------------------------------- C1 单点路径

    def test_single_point_lock_stage_error_warning_and_probe_paths(self):
        for win in (True, False):
            with self.subTest(windows=win), mock.patch.object(hi, "IS_WINDOWS", win):
                self.assertEqual(hi.work_dir(self.root), self.root / "work")
                self.assertEqual(hi.install_lock_path(self.root), self.root / "work" / ".install.lock")

        lock_paths: list[Path] = []
        real_lock = hi.host_state.FileLock

        class _LockSpy:
            def __init__(self, path, *args, **kwargs):
                lock_paths.append(Path(path))
                self._inner = real_lock(path, *args, **kwargs)

            def __getattr__(self, name):
                return getattr(self._inner, name)

        with mock.patch.object(hi.host_state, "FileLock", _LockSpy):
            result = self.install()
            self.uninstall()
        self.assertTrue(result["runtime_changed"])
        install_locks = [p for p in lock_paths if p.parent == hi.work_dir(self.root)]
        self.assertGreaterEqual(len(install_locks), 2, f"install/uninstall 安装锁记录不足: {lock_paths}")
        self.assertTrue(all(p == self.root / "work" / ".install.lock" for p in install_locks), install_locks)
        self.assertNotIn(self.root / ".install.lock", lock_paths)
        self.assertFalse((self.root / ".install.lock").exists(), "新流程不得在 <root> 根直接建 .install.lock")

        # 暂存目录与提权错误/告警交换文件均落 work/ 下; 探针假根落 data_dir/sessions/.install-health-probe
        manifest = hi.build_source_manifest(str(self.src))
        stage = hi._stage_runtime_files(self.root, manifest)
        self.assertEqual(stage.parent, hi.work_dir(self.root))
        self.assertTrue((stage / "host_daemon.py").is_file())
        self.assertEqual(hi._error_path(self.root).parent, hi.work_dir(self.root))
        self.assertEqual(hi._warning_path(self.root).parent, hi.work_dir(self.root))
        probe = hi._probe_session_root(self.data)
        self.assertEqual(probe, self.data / "sessions" / ".install-health-probe")
        self.assertTrue((probe / ".commands").is_dir())
        self.assertEqual([p.name for p in self.data.iterdir()], ["sessions"],
                         "探针不得在 data_dir 根直接散落 .install-health-probe 等目录")

    # ---------------------------------------------------------- C2 SDDL 与布局 ACL

    def test_windows_sddl_strings_matrix_and_owner_invariants(self):
        self._assert_runtime_sddl(hi._RUNTIME_ACL_SDDL)
        self.assertIn("(A;OICI;GRGX;;;BU)", hi._RUNTIME_ACL_SDDL)
        self._assert_work_sddl(hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid), self.test_user_sid)
        owner, flags, aces = self._sddl_parts(hi._DELETABLE_ACL_SDDL)
        self.assertEqual(owner, "BA")
        self.assertIn("P", flags)
        self.assertTrue(all(sid not in ("S-1-5-32-545", self.test_user_sid) for *_rest, sid in aces))

    def test_windows_layout_acl_internal_data_dir_preexisting_hardening(self):
        """覆盖「加固前已存在」work/ 与数据子目录: data_dir == <root> 时四目录均授用户 SID M 且不递归改用户文件 DACL。"""
        self.root.mkdir(parents=True, exist_ok=True)
        for rel in ("work", "sessions", "jobs", "logs"):
            sub = self.root / rel
            sub.mkdir()
            (sub / "keep.txt").write_text("user-data\n", encoding="utf-8")
        self.env["COMMANDS_HOST_DATA_DIR"] = str(self.root)
        acl_log: list[tuple[Path, str]] = []

        def _rec_acl(path, sddl, *a, **k):
            acl_log.append((Path(path), sddl))

        def _rec_work_acl(_root, target, sddl, _rid):
            acl_log.append((Path(target), sddl))

        with mock.patch.object(hi, "_current_user_sid_string", return_value=self.test_user_sid), \
                mock.patch.object(hi, "_apply_protected_acl", side_effect=_rec_acl), \
                mock.patch.object(hi, "_apply_work_dir_acl_pinned", side_effect=_rec_work_acl):
            result = self.install()
        self.assertTrue(result["acl_verified"])

        work_sddl = hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid)
        for target in (self.root / "work", self.root / "sessions", self.root / "jobs", self.root / "logs"):
            applied = [s for p, s in acl_log if os.path.normcase(str(p)) == os.path.normcase(str(target))]
            self.assertEqual(applied[-1:], [work_sddl], f"{target} 应最后获专用 work DACL, 实得 {applied}")
            self._assert_work_sddl(applied[-1], self.test_user_sid)

        for target in (self.root, hi.bundled_python_dir(self.root),
                       hi.bundled_python_manifest_path(self.root), hi.runtime_dir(self.root)):
            applied = [s for p, s in acl_log if os.path.normcase(str(p)) == os.path.normcase(str(target))]
            self.assertIn(hi._RUNTIME_ACL_SDDL, applied, f"{target} 未获 _RUNTIME_ACL_SDDL")
            self.assertNotEqual(applied[-1], work_sddl)
        self._assert_runtime_sddl(hi._RUNTIME_ACL_SDDL)

        # b 步内 work 专用 DACL 先于 <root> 保护 DACL(防提前收根导致 work 不可写)
        root_runtime_indices = [i for i, (p, s) in enumerate(acl_log)
                                if p == self.root and s == hi._RUNTIME_ACL_SDDL]
        work_indices = [i for i, (p, s) in enumerate(acl_log)
                        if p == self.root / "work" and s == work_sddl]
        self.assertTrue(root_runtime_indices and work_indices)
        self.assertLess(min(work_indices), max(root_runtime_indices))

        # 用户既有数据文件不得被改写为 work 或 runtime DACL(只授目录骨架本身)
        touched_files = {str(p) for p, _s in acl_log}
        for rel in ("work/keep.txt", "sessions/keep.txt", "jobs/keep.txt", "logs/keep.txt"):
            self.assertNotIn(str(self.root / rel), touched_files)

    def test_windows_layout_acl_external_data_dir_untouched_and_sid_from_parent(self):
        """外部 data_dir 一律不动 ACL; 过肩 UAC 场景提权侧用父进程传入 SID, 绝不读管理员令牌当前 SID。"""
        self.root.mkdir(parents=True, exist_ok=True)
        ext_sessions = self.data / "sessions"
        ext_sessions.mkdir(parents=True)
        (ext_sessions / "s.json").write_text("{}", encoding="utf-8")
        acl_log: list[tuple[Path, str]] = []
        with mock.patch.object(
            hi, "_current_user_sid_string",
            side_effect=AssertionError("已显式传 user_sid 时严禁读取过肩 UAC 管理员令牌 SID"),
        ), mock.patch.object(hi, "_apply_protected_acl",
                             side_effect=lambda p, s: acl_log.append((Path(p), s))), \
                mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                  side_effect=lambda _r, t, s, _id: acl_log.append((Path(t), s))):
            hi.harden_layout_acl(self.root, data_dir=self.data, user_sid=self.test_user_sid)

        targets = {str(p) for p, _s in acl_log}
        for sub in (self.data, ext_sessions, self.data / "jobs", self.data / "logs"):
            self.assertNotIn(str(sub), targets, f"外部 data_dir 子路径 {sub} 不得被授 ACL")
            self.assertFalse((self.root / sub.name).exists(),
                             "data_dir 外部时不应在 <root> 下创建 sessions/jobs/logs 冒充数据目录")
        work_sddl = hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid)
        self.assertIn(work_sddl, [s for p, s in acl_log if p == self.root / "work"])
        self.assertEqual([s for p, s in acl_log if p == self.root][-1], hi._RUNTIME_ACL_SDDL)

    def test_work_dir_prepare_both_orderings_and_no_elevation_when_writable(self):
        # 顺序 A: 加固后全新装 —— <root> 已收保护, work/ 尚不存在, 本地 mkdir 首次 PermissionError
        # -> 最小 prepare_work 提权建目录授 DACL -> 本地锁文件可建可写。
        self.root.mkdir(parents=True, exist_ok=True)
        wdir = hi.work_dir(self.root)
        real_mkdir = Path.mkdir
        state = {"denied_once": False}
        acl_log: list[tuple[Path, str]] = []
        payloads: list[dict] = []
        real_invoke = hi._invoke_apply

        def _flaky_mkdir(p, *args, **kwargs):
            if p == wdir and not state["denied_once"]:
                state["denied_once"] = True
                raise PermissionError(13, "Access is denied")
            return real_mkdir(p, *args, **kwargs)

        def _spy_invoke(payload):
            payloads.append(dict(payload))
            return real_invoke(payload)

        with mock.patch.object(Path, "mkdir", autospec=True, side_effect=_flaky_mkdir), \
                mock.patch.object(hi, "_current_user_sid_string", return_value=self.test_user_sid), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=lambda p, s: acl_log.append((Path(p), s))), \
                mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                  side_effect=lambda _r, t, s, _id: acl_log.append((Path(t), s))), \
                mock.patch.object(hi, "_invoke_apply", side_effect=_spy_invoke):
            hi._ensure_work_dir_for_lock(self.root, self.data)
        self.assertTrue(state["denied_once"])
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["action"], "prepare_work")
        self.assertEqual(payloads[0]["user_sid"], self.test_user_sid)
        self.assertEqual(payloads[0]["root"], str(self.root))
        self.assertIn((wdir, hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid)), acl_log)
        self.assertTrue(hi.install_lock_path(self.root).is_file())

        # 顺序 B: 加固后 work/ 已存在且 DACL 生效 -> 正常可写路径零提权、零 ACL 重写
        with mock.patch.object(hi, "_invoke_apply",
                               side_effect=AssertionError("work/ 可用时严禁多余 UAC 提权")), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=AssertionError("work/ 可用时严禁重写 ACL")), \
                mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                  side_effect=AssertionError("work/ 可用时严禁重写句柄 ACL")):
            hi._ensure_work_dir_for_lock(self.root, self.data)

    def test_posix_no_acl_writes_and_plain_work_dir_and_bundled_acl_false(self):
        with mock.patch.object(hi, "IS_WINDOWS", False), \
                mock.patch.object(hi, "_apply_protected_acl",
                                  side_effect=AssertionError("POSIX 严禁写 ACL")), \
                mock.patch.object(hi, "_harden_tree_acl",
                                  side_effect=AssertionError("POSIX 严禁递归加固 ACL")), \
                mock.patch.object(hi, "_current_user_sid_string",
                                  side_effect=AssertionError("POSIX 无需用户 SID")):
            hi.harden_layout_acl(self.root, data_dir=self.root, user_sid=self.test_user_sid)
            hi._ensure_work_dir_for_lock(self.root, self.root)
            self.assertTrue(hi.work_dir(self.root).is_dir())
            self.assertTrue(hi.install_lock_path(self.root).is_file())
            self.assertFalse(self._real_bundled_acl_is_protected(self.root))
            self.assertFalse(hi._bundled_acl_is_protected(self.root))

    def test_legacy_root_lock_removed_in_tx_and_work_lock_kept_on_uninstall(self):
        self.root.mkdir(parents=True, exist_ok=True)
        legacy = self.root / ".install.lock"
        legacy.write_text("stale-lock\n", encoding="utf-8")
        self.install()
        self.assertFalse(legacy.exists(), "首次升级/安装提权事务 b 步应清理旧 <root>/.install.lock")
        self.assertTrue(hi.install_lock_path(self.root).is_file())
        self.assertEqual(hi.work_dir(self.root), self.root / "work")

    # ---------------------------------------------------------- C3 顺序铁律 a-e 与回滚

    def test_order_iron_law_a_to_e_sequence_and_acl_verified_result(self):
        self.install()
        self.order.clear()
        self.xmls.clear()
        order_log: list[str] = []

        real_deploy = hi._deploy_version_dir
        real_verify = hi._verify_acl_protection
        real_write_current = hi.write_current
        real_await_health = hi._await_health
        original_marker_update = hi._update_version_marker_task

        def _on_acl(path, sddl, *a, **k):
            p = Path(path)
            if p == self.root and sddl == hi._RUNTIME_ACL_SDDL:
                order_log.append("b_root_acl")
            elif p == hi.work_dir(self.root):
                order_log.append("b_work_acl")
            return None

        payload = self._tx_payload(bump=True)
        with mock.patch.object(hi, "_stop_task", side_effect=lambda: order_log.append("a_stop") or self._fake_stop()), \
                mock.patch.object(hi, "_deploy_version_dir",
                                  side_effect=lambda *a, **k: order_log.append("a_deploy") or real_deploy(*a, **k)), \
                mock.patch.object(hi, "_apply_protected_acl", side_effect=_on_acl), \
                mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                  side_effect=lambda _r, t, _s, _id: order_log.append("b_work_acl")
                                  if Path(t) == hi.work_dir(self.root) else None), \
                mock.patch.object(hi, "_verify_acl_protection",
                                  side_effect=lambda r: order_log.append("c_dual_verify") or real_verify(r)), \
                mock.patch.object(hi, "write_current",
                                  side_effect=lambda r, n: order_log.append("d_pointer") or real_write_current(r, n)), \
                mock.patch.object(hi, "_start_task",
                                  side_effect=lambda: order_log.append("d_start") or self._fake_start()), \
                mock.patch.object(hi, "_await_health",
                                  side_effect=lambda *a, **k: order_log.append("d_health") or real_await_health(*a, **k)), \
                mock.patch.object(hi, "_register_task_xml",
                                  side_effect=lambda x: order_log.append("d_register") or self._fake_register_xml(x)), \
                mock.patch.object(hi, "_update_version_marker_task",
                                  side_effect=lambda *a, **k: order_log.append("e_marker") or
                                  original_marker_update(*a, **k)):
            result = hi._apply_install_tx(payload)

        self.assertEqual(result["acl_verified"], True)
        self.assertEqual(result["acl_write_probe"], "medium_il")
        self.assertEqual(self.marker()["task_signature"], payload["task_signature"])
        # a -> b(work 在 root 前) -> c -> d(注册 -> 指针 -> 启 -> 健康) -> e 严格顺序
        def _idx(tag):
            self.assertIn(tag, order_log, f"缺少阶段 {tag}: {order_log}")
            return order_log.index(tag)

        self.assertLess(_idx("a_stop"), _idx("a_deploy"))
        self.assertLess(_idx("a_deploy"), _idx("b_work_acl"))
        self.assertLess(_idx("b_work_acl"), _idx("b_root_acl"))
        self.assertLess(_idx("b_root_acl"), _idx("c_dual_verify"))
        self.assertLess(_idx("c_dual_verify"), _idx("d_register"))
        self.assertLess(_idx("d_register"), _idx("d_pointer"))
        self.assertLess(_idx("d_pointer"), _idx("d_start"))
        self.assertLess(_idx("d_start"), _idx("d_health"))
        self.assertLess(_idx("d_health"), _idx("e_marker"))

    def test_c_readback_failure_aborts_before_register_without_touching_old_task(self):
        self.install()
        old_name = hi.read_current(self.root)
        old_sig = self.marker()["task_signature"]
        self.xmls.clear()
        self.order.clear()
        self.start_calls = 0
        self.delete_calls = 0
        self.acl_protected = False
        root_acl_sddls: list[str] = []
        acl_probe_calls: list[Path] = []

        def _on_acl(path, sddl, *a, **k):
            if Path(path) == self.root:
                root_acl_sddls.append(sddl)

        real_probe = hi._non_elevated_acl_write_probe
        with mock.patch.object(hi, "_apply_protected_acl", side_effect=_on_acl), \
                mock.patch.object(hi, "_non_elevated_acl_write_probe",
                                  side_effect=lambda r: acl_probe_calls.append(Path(r)) or real_probe(r)):
            payload = self._tx_payload(bump=True)
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "acl_harden_failed")
        self.assertEqual(acl_probe_calls, [], "DACL 回读未通过时不进入后续写实测")
        self.assertEqual(self.xmls, [], "c 失败绝不注册/重注册新 HighestAvailable 任务")
        self.assertEqual(self.delete_calls, 0, "c 失败绝不注销/触碰既有旧任务")
        self.assertNotIn("pointer", self.order)
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(self.marker()["task_signature"], old_sig)
        self.assertEqual(root_acl_sddls[-1:], [hi._RUNTIME_ACL_SDDL], "b 已收 <root> 保护 ACL 且不得回退")
        self.assertTrue(self.running, "a 停掉的旧 daemon 在失败后应被回滚拉起")

    def test_c_write_probe_failure_aborts_before_register_and_reapplies_root_acl(self):
        self.install()
        old_name = hi.read_current(self.root)
        self.xmls.clear()
        self.delete_calls = 0
        self.write_probe_result = (True, False, "root_create_succeeded")
        root_runtime_acl_count = 0

        def _on_acl(path, sddl, *a, **k):
            nonlocal root_runtime_acl_count
            if Path(path) == self.root and sddl == hi._RUNTIME_ACL_SDDL:
                root_runtime_acl_count += 1

        with mock.patch.object(hi, "_apply_protected_acl", side_effect=_on_acl):
            payload = self._tx_payload(bump=True)
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "acl_harden_failed")
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.delete_calls, 0)
        self.assertEqual(hi.read_current(self.root), old_name)
        # b 步一次 + _verify_acl_protection 写实测失败时提权侧尽力重固一次
        self.assertGreaterEqual(root_runtime_acl_count, 2)

    def test_c_degraded_medium_il_marker_passes_readback_equivalent(self):
        self.write_probe_result = (False, False, hi._ACL_WRITE_PROBE_DEGRADED)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = self.install()
        self.assertTrue(result["acl_verified"])
        self.assertEqual(result["acl_write_probe"], hi._ACL_WRITE_PROBE_DEGRADED)
        self.assertNotEqual(result["acl_write_probe"], "medium_il", "降级判据绝不冒充 Medium IL 写实测通过")
        self.assertIn(hi._ACL_WRITE_PROBE_DEGRADED, err.getvalue())
        self.assertEqual(result["task_state"], "present")
        self.assertTrue(hi.current_path(self.root).exists())

    def test_d_failure_rollback_restores_previous_task_xml_and_old_current(self):
        self.install()
        old_name = hi.read_current(self.root)
        self.xmls.clear()
        self.previous_task_xml = "<Task><RegistrationInfo>OLD-DEFINITION</RegistrationInfo></Task>"
        payload = self._tx_payload(bump=True, xml_override="<Task>NEW-DEFINITION</Task>", stop_daemon=True)
        self.start_result = False
        root_work_acl_on_root = []
        real_acl = self._fake_acl

        def _track_acl(path, sddl, *a, **k):
            if Path(path) == self.root and sddl == hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid):
                root_work_acl_on_root.append(sddl)
            return real_acl(path, sddl, *a, **k)

        with mock.patch.object(hi, "_apply_protected_acl", side_effect=_track_acl):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "daemon_start_failed")
        self.assertEqual(self.xmls, ["<Task>NEW-DEFINITION</Task>", self.previous_task_xml],
                         "d 失败且事务已注册任务时必须恢复原任务定义 XML")
        self.assertEqual(self.delete_calls, 0, "原本已有任务时应恢复原定义而非直接注销")
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(root_work_acl_on_root, [], "<root> 保护 DACL 不得回退成用户可写 work DACL")

    def test_e_failure_rollback_restores_marker_bytes_and_task_and_root_acl_kept(self):
        self.install()
        old_name = hi.read_current(self.root)
        self.previous_task_xml = "<Task><RegistrationInfo>OLD-DEFINITION</RegistrationInfo></Task>"
        payload = self._tx_payload(bump=True, xml_override="<Task>NEW-DEFINITION</Task>")
        before_marker_bytes = (hi.version_dir(self.root, payload["previous_name"]) / hi.VERSION_FILENAME).read_bytes()
        self.xmls.clear()
        new_version_marker = hi.version_dir(self.root, payload["version_name"]) / hi.VERSION_FILENAME

        def _corrupt_marker_and_fail(root, version_name, task_spec, task_signature):
            hi.host_state.atomic_write_json(
                hi.version_dir(root, version_name) / hi.VERSION_FILENAME,
                {"corrupted_by_test": True, "task_signature": "bad"},
            )
            raise hi.InstallError("marker_write_failed", "假 e 步落盘失败")

        original_acl_stub = self._fake_acl
        root_runtime_calls = []

        def _acl_rec(path, sddl, *a, **k):
            if Path(path) == self.root and sddl == hi._RUNTIME_ACL_SDDL:
                root_runtime_calls.append("root_runtime")
            return original_acl_stub(path, sddl, *a, **k)

        with mock.patch.object(hi, "_update_version_marker_task", side_effect=_corrupt_marker_and_fail), \
                mock.patch.object(hi, "_apply_protected_acl", side_effect=_acl_rec):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        self.assertEqual(self.xmls, ["<Task>NEW-DEFINITION</Task>", self.previous_task_xml])
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertTrue(new_version_marker.is_file())
        # 目标新版本 marker 被恢复为 e 前(事务部署初始)字节, 不含 corruption; 旧版本 marker 字节也不变
        restored = new_version_marker.read_bytes()
        self.assertNotIn(b"corrupted_by_test", restored)
        self.assertEqual(
            (hi.version_dir(self.root, payload["previous_name"]) / hi.VERSION_FILENAME).read_bytes(),
            before_marker_bytes,
        )
        self.assertTrue(root_runtime_calls, "<root> 保护 ACL 在 b 步施加后回滚不得回退")
        self.assertTrue(self.running)
        self.assertEqual(hi.work_dir(self.root), self.root / "work")

    def test_rollback_newly_registered_task_unregistered_and_fresh_pointer_removed(self):
        # 场景 1: 原本无任务(had_task_before=False), d 新注册成功后 e 失败 -> 注销本次新注册任务
        self.root.mkdir(parents=True, exist_ok=True)
        self.task_state = "absent"
        payload = self._tx_payload(xml_override="<Task>NEW-ONLY</Task>", previous_name="", stop_daemon=False)
        with mock.patch.object(
            hi, "_update_version_marker_task",
            side_effect=hi.InstallError("marker_write_failed", "e 失败"),
        ):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        self.assertEqual(self.delete_calls, 1, "本次新注册的任务在回滚时必须注销")
        self.assertEqual(self.task_state, "absent")
        self.assertFalse(hi.current_path(self.root).exists(), "全新安装失败回滚必须清除 current 指针")
        self.assertEqual(self.xmls, ["<Task>NEW-ONLY</Task>"], "未注销前原任务不应被重注册覆盖")

    def test_rollback_errors_written_to_work_warning_without_masking_original_error(self):
        self.install()
        self.previous_task_xml = "<Task>PREVIOUS-CANNOT-RESTORE</Task>"
        self.xmls.clear()
        payload = self._tx_payload(bump=True, xml_override="<Task>NEW</Task>")
        self.start_result = False
        real_register = self._fake_register_xml

        def _flaky_register(xml_text):
            if xml_text == self.previous_task_xml:
                raise OSError("restore task access denied")
            return real_register(xml_text)

        with mock.patch.object(hi, "_register_task_xml", side_effect=_flaky_register):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "daemon_start_failed", "回滚失败绝不掩盖原始错误码")
        warn_data = hi._read_warning_payload(payload)
        self.assertIn("rollback_errors", warn_data)
        self.assertTrue(any("恢复原任务定义失败" in msg for msg in warn_data["rollback_errors"]), warn_data)
        self.assertEqual(Path(payload["warning_path"]).parent, hi.work_dir(self.root))
        Path(payload["warning_path"]).unlink(missing_ok=True)

    # ---------------------------------------------------------- C3 写实测与 Medium IL 探针单元

    def test_acl_probe_operations_denied_and_unexpected_success_and_oserror(self):
        root = self.base / "probe-root"
        (root / "python").mkdir(parents=True)
        # 1) 三项全 PermissionError / DACL WinError 5 -> 全部拒绝 denied_all
        with mock.patch.object(hi.os, "open", side_effect=PermissionError(13, "denied")), \
                mock.patch.object(hi.os, "rename", side_effect=PermissionError(13, "denied")), \
                mock.patch.object(hi, "_probe_dacl_write_denied", return_value=(True, "dacl_access_denied")):
            ok, detail = hi._acl_probe_operations(root)
        self.assertTrue(ok)
        self.assertEqual(detail, "denied_all")

        # 2) 全意外成功(真实临时目录可写可改名 + DACL 写探针意外成功) -> 返回 False 并自清/还原
        with mock.patch.object(hi, "_probe_dacl_write_denied", return_value=(False, "root_dacl_change_succeeded")):
            ok, detail = hi._acl_probe_operations(root)
        self.assertFalse(ok)
        for tag in ("root_create_succeeded", "root_rename_succeeded", "root_dacl_change_succeeded"):
            self.assertIn(tag, detail)
        self.assertTrue((root / "python").is_dir(), "探针改名后必须尽力改名归位")
        self.assertEqual(list(root.glob(".acl-probe-*.tmp")), [], "意外创建的探针文件必须自清")

        # 3) 非 ACL 类 OSError 不得冒充权限拒绝; DACL 探针非 WinError 5(如 1307 改属主错)也 fail-closed 记明细
        with mock.patch.object(hi.os, "open", side_effect=OSError(28, "no space")), \
                mock.patch.object(hi.os, "rename", side_effect=OSError(2, "not found")), \
                mock.patch.object(hi, "_probe_dacl_write_denied", return_value=(False, "dacl_winerror=1307")):
            ok, detail = hi._acl_probe_operations(root)
        self.assertFalse(ok)
        self.assertIn("create_error=", detail)
        self.assertIn("rename_error=", detail)
        self.assertIn("dacl_winerror=1307", detail)

    def test_non_elevated_acl_write_probe_modes_and_never_high_il_when_unavailable(self):
        real_probe_fn = type(self)._REAL_NON_ELEVATED_PROBE
        # POSIX 直接 not_windows
        with mock.patch.object(hi, "IS_WINDOWS", False):
            self.assertEqual(real_probe_fn(self.root), (False, False, "not_windows"))
        # 非提权进程直接实测, 不构造令牌
        self.elevated = False
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_acl_probe_operations", return_value=(True, "denied_all")) as probe, \
                mock.patch.object(hi, "_medium_il_impersonation",
                                  side_effect=AssertionError("已非提权不得再模拟 Medium IL")):
            self.assertEqual(real_probe_fn(self.root), (True, True, "denied_all"))
            probe.assert_called_once_with(self.root)
        # 提权进程 + Medium IL 令牌可用 -> 在模拟上下文内实测
        self.elevated = True
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_medium_il_impersonation", return_value=contextlib.nullcontext(True)), \
                mock.patch.object(hi, "_acl_probe_operations", return_value=(True, "denied_all")) as probe:
            self.assertEqual(real_probe_fn(self.root), (True, True, "denied_all"))
            probe.assert_called_once_with(self.root)
        # 提权进程 + 令牌不可用 -> 返回降级标记, 绝不拿 High IL 直接写实测
        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_medium_il_impersonation", return_value=contextlib.nullcontext(False)), \
                mock.patch.object(hi, "_acl_probe_operations",
                                  side_effect=AssertionError("令牌不可用时严禁用 High IL 冒充写实测")):
            self.assertEqual(
                real_probe_fn(self.root),
                (False, False, hi._ACL_WRITE_PROBE_DEGRADED),
            )

    def test_medium_il_impersonation_context_reverts_and_closes(self):
        # 令牌句柄构造失败 -> yield False, 不抛
        with mock.patch.object(hi, "_medium_il_token_handles", side_effect=OSError("no token")):
            with hi._medium_il_impersonation() as ok:
                self.assertFalse(ok)
        # ImpersonateLoggedOnUser 失败 -> yield False
        fake_adv = mock.Mock()
        fake_adv.ImpersonateLoggedOnUser.return_value = 0
        with mock.patch.object(hi, "_medium_il_token_handles",
                               return_value=("h", fake_adv, mock.Mock())):
            with hi._medium_il_impersonation() as ok:
                self.assertFalse(ok)
            fake_adv.RevertToSelf.assert_not_called()

        # 正常模拟 + 体内抛异常: 均必须 RevertToSelf 恰好一次并关闭句柄
        fake_adv = mock.Mock()
        fake_adv.ImpersonateLoggedOnUser.return_value = 1
        closer = mock.Mock()
        with mock.patch.object(hi, "_medium_il_token_handles", return_value=("h", fake_adv, closer)):
            with self.assertRaises(ValueError):
                with hi._medium_il_impersonation() as ok:
                    self.assertTrue(ok)
                    raise ValueError("inside probe")
            fake_adv.RevertToSelf.assert_called_once_with()
            closer.assert_called_once_with()

        # F14: 正常退出(非异常)路径同样恰好执行一次 RevertToSelf 并释放句柄
        fake_adv_ok = mock.Mock()
        fake_adv_ok.ImpersonateLoggedOnUser.return_value = 1
        closer_ok = mock.Mock()
        with mock.patch.object(hi, "_medium_il_token_handles",
                               return_value=("h", fake_adv_ok, closer_ok)):
            with hi._medium_il_impersonation() as ok:
                self.assertTrue(ok)
            fake_adv_ok.RevertToSelf.assert_called_once_with()
            closer_ok.assert_called_once_with()

    # ---------------------------------------------------------- C5 自包含卸载

    def test_elevated_uninstall_reclaims_deletable_acl_and_cleans_protected_tree(self):
        self.install()
        events: list[tuple[str, Path]] = []
        real_harden_tree = hi._harden_tree_acl
        real_discard = hi._discard_committed_path

        def _spy_harden(path, sddl):
            events.append(("harden", Path(path), sddl))
            return real_harden_tree(path, sddl)

        def _spy_discard(path):
            events.append(("discard", Path(path), ""))
            return real_discard(path)

        with mock.patch.object(hi, "_harden_tree_acl", side_effect=_spy_harden), \
                mock.patch.object(hi, "_discard_committed_path", side_effect=_spy_discard):
            result = self.uninstall()

        self.assertTrue(result["python_removed"])
        self.assertTrue(result["python_json_removed"])
        self.assertTrue(result["versions_removed"])
        self.assertTrue(result["runtime_removed"])
        self.assertTrue(result["task_removed"])
        self.assertFalse(hi.bundled_python_dir(self.root).exists())
        self.assertFalse(hi.bundled_python_manifest_path(self.root).exists())
        self.assertFalse(hi.versions_dir(self.root).exists())

        # 每个已退役目录在 discard 前均先以 _DELETABLE_ACL_SDDL 回收 DACL
        harden_index = {}
        for i, (kind, p, sddl) in enumerate(events):
            if kind == "harden" and sddl == hi._DELETABLE_ACL_SDDL:
                harden_index.setdefault(str(p), i)
        retired_discards = [(i, p) for i, (kind, p, _s) in enumerate(events) if kind == "discard"]
        self.assertGreaterEqual(len(retired_discards), 4)
        # 退役目录树(runtime/versions/python)先回收 DACL 再删; current 与 python.json 是文件, 退役后直接删
        retired_dirs = 0
        discarded_names = [p.name for _i, p in retired_discards]
        self.assertTrue(any(n.startswith(".current.uninstalling.") for n in discarded_names))
        self.assertTrue(any(n.startswith(".python.json.uninstalling.") for n in discarded_names))
        for i, p in retired_discards:
            if p.name.startswith((".runtime.uninstalling.", ".versions.uninstalling.", ".python.uninstalling.")):
                retired_dirs += 1
                self.assertIn(str(p), harden_index, f"退役目录 {p.name} 删除前未回收 DACL")
                self.assertLess(harden_index[str(p)], i)
        self.assertEqual(retired_dirs, 3, f"应恰好有 runtime/versions/python 三个退役目录: {retired_discards}")

        # 非提权侧只在 work/ 内持锁: 锁骨架被诚实保留, root_removed 如实为 False, 根下只剩 work/
        self.assertFalse(result["root_removed"])
        self.assertTrue(self.root.is_dir())
        self.assertEqual([p.name for p in self.root.iterdir()], ["work"])
        self.assertTrue(hi.install_lock_path(self.root).is_file())

    def test_non_elevated_uninstall_delegates_deletion_and_posix_cleans_in_process(self):
        # Windows 非提权父进程(self.elevated=False)走 _run_elevated_apply -> _run_elevated 提权子进程删除,
        # 父进程侧(在 _run_elevated 之外)绝不直接 rmtree/递归删受保护目录。
        self.install()
        in_elevated = {"value": False}
        elevated_args: list[list[str]] = []

        def _guarded_rmtree(path, *args, **kwargs):
            p = Path(path)
            if not in_elevated["value"] and (p == self.root or self.root in p.parents):
                raise AssertionError(f"非提权父进程直接 rmtree 受保护路径: {p}")
            return real_rmtree(path, *args, **kwargs)

        real_rmtree = hi.shutil.rmtree
        real_run_elevated = self._fake_run_elevated

        def _track_elevated(args, **kwargs):
            elevated_args.append(list(args))
            in_elevated["value"] = True
            try:
                return real_run_elevated(args, **kwargs)
            finally:
                in_elevated["value"] = False

        self.elevated = False
        with mock.patch.object(hi, "_run_elevated", side_effect=_track_elevated), \
                mock.patch.object(hi.shutil, "rmtree", side_effect=_guarded_rmtree):
            result = self.uninstall()
        self.assertTrue(elevated_args, "非提权 Windows 卸载必须经过提权子进程")
        self.assertTrue(any(hi.ELEVATED_APPLY_FLAG in a for a in elevated_args))
        self.assertTrue(result["python_removed"] and result["python_json_removed"])
        self.assertTrue(result["versions_removed"] and result["runtime_removed"])

        # POSIX: 无 UAC 提权, 本进程直接清理 python/ 与版本目录, 不写 ACL, task_skipped 语义不回归
        posix_root = self.base / "posix-uninstall-root"
        posix_env = {"COMMANDS_HOST_DATA_DIR": str(self.base / "posix-data")}
        with mock.patch.object(hi, "IS_WINDOWS", False):
            hi.install(str(posix_root), source_dir=str(self.src), environ=posix_env)
            self.assertTrue(hi.bundled_python_dir(posix_root).is_dir())
            self.assertTrue(hi.work_dir(posix_root).is_dir())
            with mock.patch.object(hi, "_apply_protected_acl",
                                   side_effect=AssertionError("POSIX 卸载严禁写 ACL")):
                ures = hi.uninstall(str(posix_root), environ=posix_env)
        self.assertTrue(ures["runtime_removed"] and ures["versions_removed"])
        self.assertTrue(ures["python_removed"] and ures["python_json_removed"])
        self.assertFalse(ures["task_removed"])
        self.assertEqual(ures["task_state"], "unsupported")
        self.assertFalse(hi.bundled_python_dir(posix_root).exists())
        self.assertFalse(hi.versions_dir(posix_root).exists())


class RootAclReviewFixes(InstallFlowBase):
    """root-acl code-review r1 修复轮(F1-F15): SDDL 真解析、句柄钉扎、DACL-only 探针、根清扫收敛与缺口补测。"""

    _REAL_QUERY_TASK_XML = staticmethod(hi._query_task_xml)

    def _tx_payload(self, **kwargs):
        return RootAcl._tx_payload(self, **kwargs)

    def _uninstall_payload(self, **overrides) -> dict:
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "error_path": str(hi._error_path(self.root)),
            "warning_path": str(hi._warning_path(self.root)),
            "delete_task": True,
            "remove_runtime": True,
            "remove_current": True,
            "remove_versions": True,
            "remove_marker": True,
            "remove_python": True,
            "remove_python_json": True,
            "purge": False,
            "data_dir": str(self.data),
            "purge_targets": [],
            "stop_daemon": True,
            "daemon_was_running": True,
        }
        payload.update(overrides)
        return payload

    # ---------------------------------------------------------- F1: 真实 WinAPI SDDL 解析

    @unittest.skipUnless(sys.platform == "win32", "仅 Windows 真机跑 WinAPI SDDL 解析校验")
    def test_real_winapi_sddl_parse_and_mask_consistency(self):
        try:
            current_sid = hi._current_user_sid_string()
        except OSError:
            current_sid = self.test_user_sid
        work_sddl = hi._WORK_ACL_SDDL_TEMPLATE.format(sid=current_sid)
        self.assertIn("0x1301bf;;;", work_sddl)
        self.assertNotIn("M;;;", work_sddl)

        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        advapi32.GetSecurityDescriptorDacl.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL),
        ]
        advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
        advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
        advapi32.GetAclInformation.restype = wintypes.BOOL
        advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        advapi32.GetAce.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        class _AclSize(ctypes.Structure):
            _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD), ("AclBytesFree", wintypes.DWORD)]

        class _AceHeader(ctypes.Structure):
            _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.USHORT)]

        def _read_sddl_aces(sddl: str) -> dict[str, int]:
            psd = ctypes.c_void_p()
            self.assertTrue(
                advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                    sddl, 1, ctypes.byref(psd), None
                ),
                f"真实 WinAPI SDDL 解析失败: {sddl}",
            )
            try:
                present = wintypes.BOOL()
                dacl = ctypes.c_void_p()
                defaulted = wintypes.BOOL()
                self.assertTrue(advapi32.GetSecurityDescriptorDacl(
                    psd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
                ))
                self.assertTrue(present.value)
                info = _AclSize()
                self.assertTrue(advapi32.GetAclInformation(
                    dacl, ctypes.byref(info), ctypes.sizeof(info), 2
                ))
                out: dict[str, int] = {}
                for idx in range(info.AceCount):
                    ace_ptr = ctypes.c_void_p()
                    self.assertTrue(advapi32.GetAce(dacl, idx, ctypes.byref(ace_ptr)))
                    hdr = _AceHeader.from_address(ace_ptr.value)
                    self.assertEqual(hdr.AceType, 0)
                    mask = wintypes.DWORD.from_address(ace_ptr.value + ctypes.sizeof(_AceHeader)).value
                    sid_ptr = ace_ptr.value + ctypes.sizeof(_AceHeader) + 4
                    sid_str = ctypes.c_wchar_p()
                    self.assertTrue(advapi32.ConvertSidToStringSidW(ctypes.c_void_p(sid_ptr), ctypes.byref(sid_str)))
                    try:
                        out[str(sid_str.value)] = int(mask)
                    finally:
                        kernel32.LocalFree(ctypes.cast(sid_str, ctypes.c_void_p))
                return out
            finally:
                kernel32.LocalFree(psd)

        work_aces = _read_sddl_aces(work_sddl)
        self.assertEqual(work_aces[current_sid], 0x1301BF)
        self.assertEqual(work_aces["S-1-5-18"], 0x1F01FF)   # SY FA
        self.assertEqual(work_aces["S-1-5-32-544"], 0x1F01FF)  # BA FA

        runtime_aces = _read_sddl_aces(hi._RUNTIME_ACL_SDDL)
        # GRGX 是通用权限缩写: SDDL 直接解析出 GENERIC_READ|GENERIC_EXECUTE(0xA0000000), 经 MapGenericMask 映射即文件 GRGX=0x1200a9
        class _GenericMapping(ctypes.Structure):
            _fields_ = [("GenericRead", wintypes.DWORD), ("GenericWrite", wintypes.DWORD),
                        ("GenericExecute", wintypes.DWORD), ("GenericAll", wintypes.DWORD)]
        gm = _GenericMapping(0x120089, 0x120116, 0x1200A0, 0x1F01FF)
        bu_raw_mask = wintypes.DWORD(runtime_aces["S-1-5-32-545"])
        self.assertEqual(bu_raw_mask.value, 0xA0000000)  # BU GRGX 原始通用位
        advapi32.MapGenericMask.argtypes = [ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(_GenericMapping)]
        advapi32.MapGenericMask.restype = None
        advapi32.MapGenericMask(ctypes.byref(bu_raw_mask), ctypes.byref(gm))
        self.assertEqual(bu_raw_mask.value, 0x1200A9)  # BU GRGX 映射后文件掩码
        self.assertEqual(runtime_aces["S-1-5-18"], 0x1F01FF)
        self.assertEqual(runtime_aces["S-1-5-32-544"], 0x1F01FF)
        self.assertEqual(runtime_aces.get(current_sid), None, "<root>/python 不得给当前用户授写权限")

        # 写权限掩码覆盖核对: DELETE/WRITE_DAC/WRITE_OWNER/写数据位均在内, BU GRGX 不含写位
        for bit in (0x00010000, 0x00040000, 0x00080000, 0x00000002, 0x00000004, 0x40000000):
            self.assertTrue(hi._WIN_ACL_WRITE_MASK & bit, f"_WIN_ACL_WRITE_MASK 缺位 {hex(bit)}")
        self.assertEqual(0x1200A9 & hi._WIN_ACL_WRITE_MASK, 0)
        self.assertNotEqual(0x1301BF & hi._WIN_ACL_WRITE_MASK, 0)

        # work/ 上的用户 Modify 不影响 _bundled_acl_is_protected(它只读 <root>、python/ 与解释器文件)
        acl_root = self.base / "protected-layout-root"
        py_dir = acl_root / "python"
        exe = py_dir / ("pythonw.exe" if hi.IS_WINDOWS else "bin/python3")
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        readback_targets: list[str] = []

        def _fake_readback(path):
            readback_targets.append(str(path))
            return ("S-1-5-32-544", 0x1000, [
                (0, 0, 0x1F01FF, "S-1-5-18"), (0, 0, 0x1F01FF, "S-1-5-32-544"),
                (0, 0, 0x1200A9, "S-1-5-32-545"),
            ])

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_win_dacl_readback", side_effect=_fake_readback), \
                mock.patch.object(hi, "_current_user_sid_string", return_value=current_sid):
            self.assertTrue(hi._bundled_acl_is_protected(acl_root))
        work_prefix = os.path.normcase(str(acl_root / "work"))
        self.assertFalse(any(os.path.normcase(t) == work_prefix
                             or os.path.normcase(t).startswith(work_prefix + os.sep) for t in readback_targets))

    # ---------------------------------------------------------- F2: 句柄钉扎与 TOCTOU

    def test_work_dir_handle_pinned_acl_real_handles_and_containment(self):
        if os.name != "nt":
            self.skipTest("需要真实 Win32 目录句柄")
        with mock.patch.object(hi, "IS_WINDOWS", True):
            self.root.mkdir(parents=True, exist_ok=True)
            wdir = hi.work_dir(self.root)
            wdir.mkdir(exist_ok=True)
            root_identity = hi._win_open_dir_identity(self.root)
            sddl = hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid)
            handle_calls: list[tuple[int, str]] = []

            def _rec_set(handle, s):
                handle_calls.append((int(handle) if isinstance(handle, int) else handle.value, s))

            # 正常路径: 句柄写 ACL 被调用, 返回后句柄已关闭(目录可立即改名证明未泄漏)
            with mock.patch.object(hi, "_set_handle_security_info", side_effect=_rec_set):
                hi._apply_work_dir_acl_pinned(self.root, wdir, sddl, root_identity)
            self.assertEqual(len(handle_calls), 1)
            self.assertTrue(handle_calls[0][0], "传给 SetSecurityInfo 的句柄必须有效非空")
            self.assertEqual(handle_calls[0][1], sddl)
            moved = wdir.with_name("work-renamed-check")
            wdir.rename(moved)
            moved.rename(wdir)

            # 物理路径越出固定 root -> unsafe_path, 不写 ACL, finally 关句柄
            bogus_root = (root_identity[0], root_identity[1], root_identity[2], os.path.normcase("c:\\outside-root"))
            with mock.patch.object(hi, "_set_handle_security_info", side_effect=_rec_set):
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._apply_work_dir_acl_pinned(self.root, wdir, sddl, bogus_root)
            self.assertEqual(ctx.exception.code, "unsafe_path")
            self.assertEqual(len(handle_calls), 1, "越界时严禁写 SetSecurityInfo")
            wdir.rename(moved)
            moved.rename(wdir)

            # 写前路径身份(卷+文件索引)与固定句柄不一致 -> unsafe_path, 不写 ACL
            real_identity = hi._win_open_dir_identity

            def _swapped_identity(p):
                ident = real_identity(p)
                if Path(p) == wdir:
                    return (ident[0], ident[1], ident[2] + 9999, ident[3])
                return ident

            with mock.patch.object(hi, "_set_handle_security_info", side_effect=_rec_set), \
                    mock.patch.object(hi, "_win_open_dir_identity", side_effect=_swapped_identity):
                with self.assertRaises(hi.InstallError) as ctx2:
                    hi._apply_work_dir_acl_pinned(self.root, wdir, sddl, root_identity)
            self.assertEqual(ctx2.exception.code, "unsafe_path")
            self.assertEqual(len(handle_calls), 1)
            wdir.rename(moved)
            moved.rename(wdir)

            # _harden_work_dirs_acl 拒 root 重解析点: root FinalPath 偏离预期 abspath 时建目录前就中止
            def _wrong_root_identity(p):
                ident = real_identity(p)
                if Path(p) == other_root:
                    return (ident[0], ident[1], ident[2], ident[3] + "-junction")
                return ident

            other_root = self.base / "junction-root-sim"
            other_root.mkdir()
            with mock.patch.object(hi, "_win_open_dir_identity", side_effect=_wrong_root_identity), \
                    mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                      side_effect=AssertionError("root 身份异常时严禁写工作目录 ACL")):
                with self.assertRaises(hi.InstallError) as ctx3:
                    hi._harden_work_dirs_acl(other_root, data_dir=other_root, user_sid=self.test_user_sid)
            self.assertEqual(ctx3.exception.code, "unsafe_path")
            self.assertFalse(hi.work_dir(other_root).exists(), "root 身份异常时不得先建 work/")

            # _apply_prepare_work 也不放松 root 为链接的拒绝
            real_link_check = hi._is_link_or_junction
            with mock.patch.object(hi, "_is_link_or_junction",
                                   side_effect=lambda p: True if Path(p) == other_root else real_link_check(p)), \
                    mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                      side_effect=AssertionError("root 为链接时严禁写 ACL")):
                with self.assertRaises(hi.InstallError) as ctx4:
                    hi.apply_payload({
                        "schema": hi.PAYLOAD_SCHEMA, "action": "prepare_work",
                        "root": str(other_root), "data_dir": str(other_root), "user_sid": self.test_user_sid,
                    })
            self.assertEqual(ctx4.exception.code, "unsafe_path")

    # ---------------------------------------------------------- F3: DACL-only 探针

    def _fake_dacl_winapi(self, *, get_rc=0, set_rc=5, set_exc=None, read_dacl_ptr=0x5678, sd_ptr=0x1234):
        adv = mock.Mock()
        k32 = mock.Mock()
        calls = {"set": [], "get": [], "freed": []}

        def _get_named(*args):
            calls["get"].append(args)
            ctypes.cast(args[5], ctypes.POINTER(ctypes.c_void_p))[0] = read_dacl_ptr
            ctypes.cast(args[7], ctypes.POINTER(ctypes.c_void_p))[0] = sd_ptr
            return get_rc

        def _set_named(*args):
            calls["set"].append(args)
            if set_exc is not None:
                raise set_exc
            return set_rc

        adv.GetNamedSecurityInfoW.side_effect = _get_named
        adv.SetNamedSecurityInfoW.side_effect = _set_named
        k32.LocalFree.side_effect = lambda p: calls["freed"].append(p.value if hasattr(p, "value") else int(p))
        return adv, k32, calls

    def test_dacl_only_write_probe_winerror_5_only_and_params(self):
        for set_rc, expected in (
            (5, (True, "dacl_access_denied")),
            (0, (False, "root_dacl_change_succeeded")),
            (1307, (False, "dacl_winerror=1307")),
            (1314, (False, "dacl_winerror=1314")),
            (87, (False, "dacl_winerror=87")),
        ):
            with self.subTest(set_rc=set_rc):
                adv, k32, calls = self._fake_dacl_winapi(get_rc=0, set_rc=set_rc)
                with mock.patch.object(hi.ctypes, "WinDLL",
                                       side_effect=lambda name, **kw: adv if name == "advapi32" else k32):
                    result = hi._probe_dacl_write_denied(self.root)
                self.assertEqual(result, expected)
                self.assertEqual(calls["get"][0][2], 0x4, "GetNamedSecurityInfoW 只请求 DACL_SECURITY_INFORMATION")
                set_args = calls["set"][0]
                self.assertEqual(set_args[2], 0x4, "SetNamedSecurityInfoW 只能传 DACL_SECURITY_INFORMATION(0x4)")
                self.assertIsNone(set_args[3], "严禁在 DACL 探针里传 owner(会触发 1307/1314 混淆判定)")
                self.assertEqual(set_args[5].value, 0x5678, "写入的必须是读回原 DACL 指针原样写回")
                self.assertEqual(calls["freed"], [0x1234], "sd 句柄内存必须 LocalFree 恰好一次")

        # OSError(winerror=5) 同样算被拒; 其它 winerror 的 OSError fail-closed 记 dacl_oserror
        for werr, expected in ((5, (True, "dacl_access_denied")), (32, (False, "dacl_oserror=32"))):
            with self.subTest(oserror_winerror=werr):
                err = OSError(werr, "win32 error")
                err.winerror = werr
                adv, k32, calls = self._fake_dacl_winapi(set_exc=err)
                with mock.patch.object(hi.ctypes, "WinDLL",
                                       side_effect=lambda name, **kw: adv if name == "advapi32" else k32):
                    self.assertEqual(hi._probe_dacl_write_denied(self.root), expected)
                self.assertEqual(calls["freed"], [0x1234])

        # 读原 DACL 本身失败时不允许调 SetNamedSecurityInfoW 写空指针, 且 fail-closed
        adv, k32, calls = self._fake_dacl_winapi(get_rc=5)
        with mock.patch.object(hi.ctypes, "WinDLL",
                               side_effect=lambda name, **kw: adv if name == "advapi32" else k32):
            result = hi._probe_dacl_write_denied(self.root)
        self.assertEqual(result, (False, "dacl_read_failed=5"))
        self.assertEqual(calls["set"], [], "读 DACL 失败时严禁盲写")
        self.assertEqual(calls["freed"], [0x1234])

    # ---------------------------------------------------------- F5/F6/F7: 快照与探针回滚

    def test_query_task_xml_decodes_real_world_byte_samples(self):
        xml_body = (
            '<?xml version="1.0" encoding="UTF-16"?>\n'
            "<Task>\n  <Actions>\n    <Command>C:\\工具\\pythonw.exe</Command>\n"
            "  </Actions>\n</Task>"
        )
        local_utf8_raw = (
            '<?xml version="1.0" encoding="UTF-16"?>\r\r\n'
            "<Task>\r\n  <Actions>\r\n    <Command>C:\\工具\\pythonw.exe</Command>\r\n"
            "  </Actions>\r\n</Task>\r\r\n"
        ).encode("utf-8")
        utf16le_bom_raw = b"\xff\xfe" + xml_body.replace("\n", "\r\n").encode("utf-16-le")
        utf16le_no_bom_raw = xml_body.encode("utf-16-le")

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_schtasks_exe", return_value=r"C:\fake\schtasks.exe"), \
                mock.patch.object(hi, "_query_task_xml", self._REAL_QUERY_TASK_XML):
            for label, raw in (("local_utf8", local_utf8_raw), ("utf16le_bom", utf16le_bom_raw),
                               ("utf16le_nul", utf16le_no_bom_raw)):
                with self.subTest(sample=label):
                    proc = types.SimpleNamespace(returncode=0, stdout=raw, stderr=b"")
                    with mock.patch.object(hi.subprocess, "run", return_value=proc) as run:
                        text = hi._query_task_xml()
                    self.assertEqual(run.call_args.kwargs.get("capture_output"), True)
                    self.assertIsNotNone(text)
                    assert text is not None
                    self.assertTrue(text.startswith('<?xml version="1.0"'), text[:40])
                    self.assertIn("<Command>C:\\工具\\pythonw.exe</Command>", text)
                    self.assertNotIn("\x00", text)
                    self.assertNotIn("\ufffd", text)
                    self.assertNotIn("\r\r\n", text)
            # rc != 0 或空输出返回 None
            for rc, raw in ((1, local_utf8_raw), (0, b"")):
                with mock.patch.object(hi.subprocess, "run",
                                       return_value=types.SimpleNamespace(returncode=rc, stdout=raw, stderr=b"")):
                    self.assertIsNone(hi._query_task_xml())

    def test_rollback_recovers_task_definition_from_both_encodings(self):
        self.install()
        old_name = hi.read_current(self.root)
        xml_body = (
            '<?xml version="1.0" encoding="UTF-16"?>\n<Task>\n  <Actions>\n'
            "    <Command>C:\\工具\\pythonw.exe</Command>\n  </Actions>\n</Task>\n"
        )
        samples = {
            "utf16le_bom": b"\xff\xfe" + xml_body.replace("\n", "\r\n").encode("utf-16-le"),
            "local_utf8": (
                '<?xml version="1.0" encoding="UTF-16"?>\r\r\n<Task>\r\r\n'
                "  <Actions>\r\r\n    <Command>C:\\工具\\pythonw.exe</Command>\r\r\n"
                "  </Actions>\r\r\n</Task>\r\r\n"
            ).encode("utf-8"),
        }
        real_query = type(self)._REAL_QUERY_TASK_XML
        for label, raw in samples.items():
            with self.subTest(encoding=label):
                self.xmls.clear()
                self.start_calls = 0
                proc = types.SimpleNamespace(returncode=0, stdout=raw, stderr=b"")
                payload = self._tx_payload(bump=True, xml_override="<Task>NEW-REPLACE</Task>")
                with mock.patch.object(hi, "_query_task_xml", side_effect=lambda: real_query()), \
                        mock.patch.object(hi.subprocess, "run", return_value=proc):
                    self.start_result = False
                    try:
                        with self.assertRaises(hi.InstallError) as ctx:
                            hi._apply_install_tx(payload)
                    finally:
                        self.start_result = True
                self.assertEqual(ctx.exception.code, "daemon_start_failed")
                self.assertEqual(len(self.xmls), 2, f"应先注册新任务再在回滚恢复原任务: {self.xmls}")
                self.assertEqual(self.xmls[0], "<Task>NEW-REPLACE</Task>")
                restored = self.xmls[1]
                self.assertIn("<Command>C:\\工具\\pythonw.exe</Command>", restored)
                self.assertNotIn("\x00", restored)
                self.assertNotIn("\ufffd", restored)
                self.assertEqual(hi.read_current(self.root), old_name)

    def test_d_step_fails_closed_when_previous_task_xml_snapshot_missing(self):
        self.install()
        old_name = hi.read_current(self.root)
        old_sig = self.marker()["task_signature"]
        for bad_snapshot in (None, "", "   "):
            with self.subTest(snapshot=bad_snapshot):
                self.xmls.clear()
                self.delete_calls = 0
                self.start_calls = 0
                self.previous_task_xml = bad_snapshot
                payload = self._tx_payload(bump=True, xml_override="<Task>SHOULD-NOT-REGISTER</Task>")
                with self.assertRaises(hi.InstallError) as ctx:
                    hi._apply_install_tx(payload)
                self.assertEqual(ctx.exception.code, "task_register_failed")
                self.assertEqual(self.xmls, [], "快照失败时严禁调 _register_task_xml 覆盖原任务")
                self.assertEqual(self.delete_calls, 0)
                self.assertEqual(hi.read_current(self.root), old_name)
                self.assertEqual(self.marker()["task_signature"], old_sig)
                self.assertGreaterEqual(self.start_calls, 1, "回滚应恢复 a 步停掉的旧 daemon")
        self.previous_task_xml = "<Task/>"

    def test_probe_restore_rename_failure_recorded_and_elevated_restore(self):
        if os.name != "nt":
            self.skipTest("os.rename 语义断言在 Windows 上固定")
        root = self.base / "rename-probe-root"
        py = root / "python"
        py.mkdir(parents=True)
        real_rename = os.rename
        calls = {"n": 0}

        def _rename_then_fail_restore(src, dst):
            calls["n"] += 1
            if calls["n"] == 1:
                return real_rename(src, dst)
            if calls["n"] == 2:
                raise PermissionError(5, "cannot restore under Medium IL")
            return real_rename(src, dst)

        with mock.patch.object(hi.os, "open", side_effect=PermissionError(13, "denied")), \
                mock.patch.object(hi.os, "rename", side_effect=_rename_then_fail_restore), \
                mock.patch.object(hi, "_probe_dacl_write_denied", return_value=(True, "dacl_access_denied")):
            ok, detail = hi._acl_probe_operations(root)
        self.assertFalse(ok)
        self.assertIn("restore_rename_failed", detail)
        self.assertIn("root_rename_succeeded", detail)
        self.assertFalse(py.exists())
        leftovers = list(root.glob("python.acl-probe-*"))
        self.assertEqual(len(leftovers), 1, "第一次改名成功但归位失败, 应留下改名目录")

        # _verify_acl_protection 在退出模拟令牌后以提权上下文把残留改名目录恢复再报失败
        with mock.patch.object(hi, "_bundled_acl_is_protected", return_value=True), \
                mock.patch.object(hi, "_non_elevated_acl_write_probe",
                                  return_value=(True, False, "restore_rename_failed=5")), \
                mock.patch.object(hi, "_apply_protected_acl", return_value=None):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._verify_acl_protection(root)
        self.assertEqual(ctx.exception.code, "acl_harden_failed")
        self.assertTrue(py.is_dir(), "退出模拟令牌后提权侧必须把 python/ 改回原名")
        self.assertEqual(list(root.glob("python.acl-probe-*")), [])

        # 安全契约: 原名已存在时绝不覆盖原名目录
        (py / "keep.txt").write_text("keep", encoding="utf-8")
        extra_leftover = root / "python.acl-probe-999999999"
        extra_leftover.mkdir()
        hi._restore_leftover_probe_renames(root)
        self.assertEqual((py / "keep.txt").read_text(encoding="utf-8"), "keep")
        self.assertTrue(extra_leftover.exists(), "原名已存在时不得把残留改名目录覆盖上去")

    # ---------------------------------------------------------- F8: 仅 ACL 待加固路径

    def test_acl_only_needs_harden_triggers_apply_and_preserves_task_and_pointer(self):
        first = self.install()
        self.assertTrue(first["runtime_changed"])
        self.assertTrue(hi._bundled_python_reusable(self.root), "前置自带运行时须可复用")
        old_name = hi.read_current(self.root)
        old_sig = self.marker()["task_signature"]

        # 分支 A: 版本未变/任务未变/bundle 可复用, 仅 acl_needs_harden=True 触发一次 apply; b 后 c 前翻 True 模拟加固生效
        state = {"protected": False}
        apply_payloads: list[dict] = []
        real_invoke = hi._invoke_apply
        real_verify = hi._verify_acl_protection

        def _acl_gate(root):
            return bool(state["protected"] and hi.IS_WINDOWS)

        def _flip_then_verify(root):
            state["protected"] = True
            return real_verify(root)

        def _spy_invoke(payload):
            apply_payloads.append(dict(payload))
            return real_invoke(payload)

        self.xmls.clear()
        self.start_calls = 0
        with mock.patch.object(hi, "_bundled_acl_is_protected", side_effect=_acl_gate), \
                mock.patch.object(hi, "_verify_acl_protection", side_effect=_flip_then_verify), \
                mock.patch.object(hi, "_invoke_apply", side_effect=_spy_invoke):
            result = self.install()
        self.assertEqual(len(apply_payloads), 1, "仅 ACL 待加固时必须恰好走一次 apply")
        p0 = apply_payloads[0]
        self.assertEqual(p0["files"], {})
        self.assertEqual(p0["staged_dir"], "")
        self.assertEqual(p0["xml"], "", "xml='' 时事务 d 步不重复注册任务")
        self.assertTrue(p0["stop_daemon"])
        self.assertFalse(result["runtime_changed"])
        self.assertFalse(result["task_changed"])
        self.assertTrue(result["acl_verified"])
        self.assertEqual(self.xmls, [], "仅 ACL 加固不得重注册任务")
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(self.marker()["task_signature"], old_sig)
        self.assertGreaterEqual(self.start_calls, 1, "事务停旧后应重新拉起 daemon")

        # 分支 B: 同样仅 acl_needs_harden 触发, 但 c 步仍不通过 -> acl_harden_failed 且任务定义/current/签名不变
        state["protected"] = False
        apply_payloads.clear()
        self.xmls.clear()
        self.delete_calls = 0
        self.start_calls = 0
        with mock.patch.object(hi, "_bundled_acl_is_protected", side_effect=_acl_gate), \
                mock.patch.object(hi, "_invoke_apply", side_effect=_spy_invoke):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "acl_harden_failed")
        self.assertEqual(len(apply_payloads), 1)
        self.assertEqual(apply_payloads[0]["xml"], "")
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.delete_calls, 0, "c 失败回滚不得注销原任务")
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(self.marker()["task_signature"], old_sig)
        self.assertTrue(self.running, "c 失败回滚必须恢复旧 daemon 运行态")

    # ---------------------------------------------------------- F4/F9/F15: 卸载边界

    def test_uninstall_internal_data_dir_purge_and_preserve_contract(self):
        for purge in (False, True):
            with self.subTest(purge_data=purge):
                self.root.mkdir(parents=True, exist_ok=True)
                env = {"COMMANDS_HOST_DATA_DIR": str(self.root)}
                hi.install(str(self.root), source_dir=str(self.src), environ=env)
                for name in hi.DATA_SUBDIRS:
                    sub = self.root / name
                    sub.mkdir(exist_ok=True)
                    (sub / f"{name}-data.txt").write_text("payload-data\n", encoding="utf-8")
                user_dir = self.root / "my-own-dir"
                user_dir.mkdir(exist_ok=True)
                (user_dir / "note.txt").write_text("user-note\n", encoding="utf-8")
                (self.root / "user-note.txt").write_text("top-note\n", encoding="utf-8")
                # 中断遗留的明确宿主前缀暂存目录应被清掉
                leftover_stage = self.root / f"{hi.STAGE_PREFIX}stale.1"
                leftover_stage.mkdir(exist_ok=True)
                (leftover_stage / "tmp.py").write_text("x=1\n", encoding="utf-8")

                self.running = False
                self.task_state = "present"
                res = hi.uninstall(str(self.root), environ=env, purge_data=purge)
                self.assertEqual(res["data_state"], "purged" if purge else "preserved")
                self.assertFalse(hi.bundled_python_dir(self.root).exists())
                self.assertFalse(hi.versions_dir(self.root).exists())
                self.assertFalse(leftover_stage.exists(), "明确 .stage. 宿主前缀残留应被清理")
                # F4: 用户自建目录/文件在任何 purge 模式下都必须保留并在结果中如实体现
                self.assertTrue((user_dir / "note.txt").is_file())
                self.assertTrue((self.root / "user-note.txt").is_file())
                self.assertFalse(res["root_removed"])
                self.assertIn(str(user_dir), res["root_kept_entries"])
                self.assertIn(str(hi.work_dir(self.root)), res["root_kept_entries"])
                if not purge:
                    self.assertEqual(res["purged_dirs"], [])
                    for name in hi.DATA_SUBDIRS:
                        self.assertTrue((self.root / name / f"{name}-data.txt").is_file(),
                                        f"purge_data=False 时 {name} 数据文件必须保留")
                else:
                    self.assertEqual(len(res["purged_dirs"]), 3)
                    for name in hi.DATA_SUBDIRS:
                        self.assertFalse((self.root / name).exists(), f"purge_data=True 后 {name} 应清空移除")
                # 清理测试残留目录供下一个 subTest 干净安装
                for leftover_user in (user_dir, self.root / "user-note.txt"):
                    if leftover_user.is_dir():
                        shutil.rmtree(leftover_user)
                    else:
                        leftover_user.unlink(missing_ok=True)
                shutil.rmtree(hi.work_dir(self.root), ignore_errors=True)
                for stale in (self.root / "python.json",):
                    stale.unlink(missing_ok=True)
                self.task_state = "absent"

    def test_uninstall_preserves_subdir_data_dir_and_zero_remove_payload_safe(self):
        # data_dir = <root>/data(显式覆盖到 root 的子目录): 旧无白名单清扫会误删整个 data_dir, F4 后必须完整保留
        data_sub = self.root / "data"
        self.env["COMMANDS_HOST_DATA_DIR"] = str(data_sub)
        self.install()
        (data_sub / "sessions").mkdir(parents=True, exist_ok=True)
        (data_sub / "sessions" / "s.json").write_text("session-data\n", encoding="utf-8")
        (data_sub / "other.bin").write_bytes(b"keep-binary")
        res = self.uninstall(purge_data=False)
        self.assertEqual(res["data_state"], "preserved")
        self.assertTrue((data_sub / "sessions" / "s.json").is_file())
        self.assertTrue((data_sub / "other.bin").is_file())
        self.assertIn(str(data_sub), res["root_kept_entries"])
        self.assertFalse(res["root_removed"])

        # 直接构造 remove_* 与 delete_task 全 False 的卸载载荷: 只能清理明确宿主前缀, 不得碰未知条目
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "personal.cfg").write_text("mine\n", encoding="utf-8")
        direct = self._uninstall_payload(
            delete_task=False, remove_runtime=False, remove_current=False, remove_versions=False,
            remove_marker=False, remove_python=False, remove_python_json=False,
            stop_daemon=False,
        )
        stops_before_direct = self.stop_calls
        r2 = hi.apply_payload(direct)
        self.assertTrue((self.root / "personal.cfg").is_file())
        self.assertIn(str(self.root / "personal.cfg"), r2["root_kept_entries"])
        self.assertEqual(self.stop_calls, stops_before_direct)

        # 提权侧拒绝 root 为符号链接/联接: remove_* 全 False 也不得继续清扫树外内容
        outside = self.base / "outside-junction-uninstall"
        outside.mkdir()
        (outside / "outside-keep.txt").write_text("keep\n", encoding="utf-8")
        real_link = hi._is_link_or_junction
        with mock.patch.object(hi, "_is_link_or_junction",
                               side_effect=lambda p: True if Path(p) == self.root else real_link(p)), \
                mock.patch.object(hi, "_discard_committed_path",
                                  side_effect=AssertionError("root 为链接时严禁调用提交后清理")):
            with self.assertRaises(hi.InstallError) as ctx:
                hi.apply_payload(self._uninstall_payload(stop_daemon=False, delete_task=False))
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertTrue((outside / "outside-keep.txt").is_file())

    def test_uninstall_bundle_leftovers_postcommit_remove_failed_branches(self):
        for schedule_ok in (True, False):
            for via_parent in (False, True):
                with self.subTest(schedule_ok=schedule_ok, via_parent=via_parent):
                    self.task_state = "absent"
                    self.running = False
                    self.delete_calls = 0
                    self.install()
                    py_dir = hi.bundled_python_dir(self.root)
                    py_json = hi.bundled_python_manifest_path(self.root)
                    real_discard = hi._discard_committed_path

                    def _leave_bundle_after_commit(item):
                        item_p = Path(item)
                        if item_p.name.startswith(".python.uninstalling."):
                            py_dir.mkdir(exist_ok=True)
                            (py_dir / "recreated.py").write_text("x=1\n", encoding="utf-8")
                        elif item_p.name.startswith(".python.json.uninstalling."):
                            py_json.write_text('{"recreated": true}\n', encoding="utf-8")
                        return real_discard(item_p)

                    written_warnings: list[dict] = []
                    real_write_warn = hi._write_warning_file

                    def _spy_warn(payload, warnings, extra=None):
                        if extra and ("cleanup_deferred" in extra or "cleanup_residual" in extra):
                            written_warnings.append(dict(extra))
                        return real_write_warn(payload, warnings, extra)

                    with mock.patch.object(hi, "_discard_committed_path", side_effect=_leave_bundle_after_commit), \
                            mock.patch.object(hi, "_schedule_delete_on_reboot", return_value=schedule_ok), \
                            mock.patch.object(hi, "_write_warning_file", side_effect=_spy_warn):
                        with self.assertRaises(hi.InstallError) as ctx:
                            if via_parent:
                                self.uninstall()
                            else:
                                # 提权侧直跑时不传父侧正在持有的锁, 用独立载荷直接调 apply_payload
                                payload = self._uninstall_payload()
                                hi.apply_payload(payload)
                    self.assertEqual(ctx.exception.code, "remove_failed")
                    msg = str(ctx.exception)
                    if via_parent:
                        # 父侧 _uninstall_locked except InstallError 合并 warning 文件中的 cleanup_deferred/residual(未转义路径+中文说明)
                        self.assertIn(str(py_dir), msg, f"父侧合并明细应含 python 残留路径: {msg}")
                        self.assertIn(str(py_json), msg, f"父侧合并明细应含 python.json 残留路径: {msg}")
                        self.assertIn("重启后删除" if schedule_ok else "未能删除", msg)
                    else:
                        # 提权侧直跑 InstallError 明细以 list repr 列残留路径(反斜杠转义)
                        self.assertIn(repr(str(py_dir)), msg, f"提权侧明细应含 python 残留路径: {msg}")
                        self.assertIn(repr(str(py_json)), msg, f"提权侧明细应含 python.json 残留路径: {msg}")
                        self.assertIn("任务已删除", msg)
                    self.assertTrue(written_warnings)
                    field = "cleanup_deferred" if schedule_ok else "cleanup_residual"
                    latest = written_warnings[-1]
                    self.assertIn(str(py_dir), latest[field])
                    self.assertIn(str(py_json), latest[field])
                    # 已删任务绝不回滚: task 保持 absent, 不重启 daemon
                    self.assertEqual(self.task_state, "absent")
                    self.assertFalse(self.running, "提交点后 bundle_leftovers 失败绝不重启 daemon")
                    # 清理模拟残留供下一 subTest 干净 install
                    shutil.rmtree(py_dir, ignore_errors=True)
                    py_json.unlink(missing_ok=True)

    # ---------------------------------------------------------- F10/F11/F12: 载荷与链接守卫

    def test_prepare_work_invalid_payloads_rejected_without_side_effects(self):
        root = self.base / "pw-invalid-root"
        root.mkdir()
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA, "action": "prepare_work",
            "root": str(root), "data_dir": str(root), "user_sid": self.test_user_sid,
        }
        bad_cases = [
            ("data_dir_int", {"data_dir": 123}),
            ("data_dir_empty", {"data_dir": ""}),
            ("data_dir_blank", {"data_dir": "   "}),
            ("user_sid_int", {"user_sid": 123}),
            ("user_sid_garbage", {"user_sid": "not-a-sid"}),
            ("user_sid_short", {"user_sid": "S-1-5-"}),
            ("root_empty", {"root": ""}),
            ("root_missing_dir", {"root": str(self.base / "no-such-root-dir")}),
        ]
        for label, override in bad_cases:
            for via_decode in (False, True):
                with self.subTest(case=label, via_decode=via_decode):
                    payload = dict(base_payload)
                    payload.update(override)
                    wdir = hi.work_dir(root)
                    shutil.rmtree(wdir, ignore_errors=True)
                    acl_calls: list[Path] = []
                    with mock.patch.object(hi, "_apply_protected_acl",
                                           side_effect=lambda p, s: acl_calls.append(Path(p))), \
                            mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                              side_effect=lambda _r, t, s, _id: acl_calls.append(Path(t))):
                        with self.assertRaises(hi.InstallError) as ctx:
                            if via_decode:
                                token = hi.encode_payload(payload)
                                decoded = hi.decode_payload(token)
                                self.assertEqual(decoded["action"], "prepare_work")
                                hi.apply_payload(decoded)
                            else:
                                hi.apply_payload(payload)
                    self.assertEqual(ctx.exception.code, "bad_payload")
                    self.assertFalse(wdir.exists(), "非法 prepare_work 载荷不得创建 work/ 目录")
                    self.assertEqual(acl_calls, [], "非法 prepare_work 载荷不得写任何 ACL")
        # decode_payload 信封层对坏 schema / 坏 action 直接报 bad_payload
        for envelope_override in ({"schema": 999}, {"action": "bad_action"}):
            with self.subTest(envelope=envelope_override):
                bad_env = dict(base_payload)
                bad_env.update(envelope_override)
                with self.assertRaises(hi.InstallError) as ctx:
                    hi.decode_payload(hi.encode_payload(bad_env))
                self.assertEqual(ctx.exception.code, "bad_payload")

    def test_prepare_work_internal_data_dir_hardens_four_dirs_with_work_sddl(self):
        self.root.mkdir(parents=True, exist_ok=True)
        acl_log: list[tuple[Path, str]] = []
        res = None
        with mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                               side_effect=lambda _r, t, s, _id: acl_log.append((Path(t), s))):
            res = hi.apply_payload({
                "schema": hi.PAYLOAD_SCHEMA, "action": "prepare_work",
                "root": str(self.root), "data_dir": str(self.root), "user_sid": self.test_user_sid,
            })
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["work_dir"], str(hi.work_dir(self.root)))
        work_sddl = hi._WORK_ACL_SDDL_TEMPLATE.format(sid=self.test_user_sid)
        for sub in ("work", "sessions", "jobs", "logs"):
            target = self.root / sub
            self.assertTrue(target.is_dir(), f"data_dir==root 时 {sub} 必须建好")
            self.assertIn((target, work_sddl), acl_log, f"{sub} 未获带用户 SID 的 _WORK_ACL_SDDL")
            self.assertEqual(len([p for p, _ in acl_log if p == target]), 1)

    def test_uninstall_rejects_python_and_python_json_links_and_nested_links(self):
        py_dir = hi.bundled_python_dir(self.root)
        py_json = hi.bundled_python_manifest_path(self.root)
        real_link = hi._is_link_or_junction
        for target in (py_dir, py_json):
            with self.subTest(top_level=target.name):
                self.install()
                self.running = True
                self.stop_calls = 0
                for via_parent in (True, False):
                    with mock.patch.object(hi, "_is_link_or_junction",
                                           side_effect=lambda p, t=target: Path(p) == t or real_link(p)):
                        with self.assertRaises(hi.InstallError) as ctx:
                            if via_parent:
                                self.uninstall()
                            else:
                                hi.apply_payload(self._uninstall_payload())
                        self.assertEqual(ctx.exception.code, "unsafe_path")
                        self.assertEqual(self.stop_calls, 0, "链接拒绝必须先于停 daemon")
                        self.assertEqual(self.task_state, "present")
                        self.assertTrue(py_dir.exists())

        # python/ 树内嵌套指向外部 victim 的链接: 父进程与提权 apply 两侧都 pre-stop 拒绝且 victim 完好
        self.install()
        victim = self.base / "victim-outside-py"
        victim.mkdir(exist_ok=True)
        (victim / "keep.txt").write_text("safe\n", encoding="utf-8")
        nested = py_dir / "nested-escape"
        nested.mkdir(exist_ok=True)
        for via_parent in (True, False):
            with self.subTest(nested_via_parent=via_parent):
                self.running = True
                self.stop_calls = 0
                with mock.patch.object(hi, "_is_link_or_junction",
                                       side_effect=lambda p: Path(p) == nested or real_link(p)):
                    with self.assertRaises(hi.InstallError) as ctx:
                        if via_parent:
                            self.uninstall()
                        else:
                            hi.apply_payload(self._uninstall_payload())
                self.assertEqual(ctx.exception.code, "unsafe_path")
                self.assertEqual(self.stop_calls, 0)
                self.assertEqual(self.task_state, "present")
                self.assertTrue((victim / "keep.txt").is_file(), "外部 victim 内容绝不能被删改")
                self.assertTrue((py_dir / "pythonw.exe").is_file(), "嵌套链接拒绝时 python/ 本体须完好")

    def test_harden_layout_acl_and_work_dirs_link_guards(self):
        victim = self.base / "external-victim-for-links"
        victim.mkdir()
        (victim / "keep.txt").write_text("keep\n", encoding="utf-8")
        real_link = hi._is_link_or_junction

        layout_cases = [
            ("root", self.root, "corrupt_install"),
            ("python", hi.bundled_python_dir(self.root), "corrupt_install"),
            ("python.json", hi.bundled_python_manifest_path(self.root), "corrupt_install"),
            ("runtime", hi.runtime_dir(self.root), "corrupt_install"),
            ("work", hi.work_dir(self.root), "corrupt_install"),
            ("current", hi.current_path(self.root), "corrupt_install"),
            ("versions", hi.versions_dir(self.root), "corrupt_install"),
            ("sessions", self.root / "sessions", "unsafe_path"),
            ("jobs", self.root / "jobs", "unsafe_path"),
            ("logs", self.root / "logs", "unsafe_path"),
        ]
        for label, target, expected_code in layout_cases:
            with self.subTest(harden_case=label):
                self.root.mkdir(parents=True, exist_ok=True)
                acl_writes: list[Path] = []
                with mock.patch.object(hi, "_is_link_or_junction",
                                       side_effect=lambda p, t=target: Path(p) == t or real_link(p)), \
                        mock.patch.object(hi, "_apply_protected_acl",
                                          side_effect=lambda p, s: acl_writes.append(Path(p))), \
                        mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                          side_effect=lambda _r, t, s, _id: acl_writes.append(Path(t))):
                    with self.assertRaises(hi.InstallError) as ctx:
                        hi.harden_layout_acl(self.root, data_dir=self.root, user_sid=self.test_user_sid)
                self.assertEqual(ctx.exception.code, expected_code, f"{label}: {ctx.exception}")
                self.assertEqual(acl_writes, [], f"{label} 链接拒绝时不得对外写任何 ACL(含外部目录)")
                self.assertFalse(any(p == victim or victim in p.parents for p in acl_writes))
        self.assertTrue((victim / "keep.txt").is_file())

        # _harden_work_dirs_acl 自身对 root/work/数据子目录链接均报 unsafe_path 且不写 ACL
        for label, link_path in [("root", self.root), ("work", hi.work_dir(self.root)),
                                 ("sessions", self.root / "sessions")]:
            with self.subTest(work_dirs_link=label):
                acl_calls: list[Path] = []
                with mock.patch.object(hi, "_is_link_or_junction",
                                       side_effect=lambda p, t=link_path: Path(p) == t or real_link(p)), \
                        mock.patch.object(hi, "_apply_work_dir_acl_pinned",
                                          side_effect=lambda _r, t, s, _id: acl_calls.append(Path(t))):
                    with self.assertRaises(hi.InstallError) as ctx2:
                        hi._harden_work_dirs_acl(self.root, data_dir=self.root, user_sid=self.test_user_sid)
                self.assertEqual(ctx2.exception.code, "unsafe_path")
                self.assertEqual(acl_calls, [])

    # ---------------------------------------------------------- F13/F14: Medium IL WinAPI 与探针分支

    def test_medium_il_token_handles_winapi_failures_and_cleanup_counts(self):
        from ctypes import wintypes

        def _run_case(fail_step: str | None):
            adv = mock.Mock()
            k32 = mock.Mock()
            closed: list[int] = []
            freed: list[int] = []
            handle_values = {"OpenProcessToken": 0xB001, "CreateRestrictedToken": 0xB002, "DuplicateTokenEx": 0xB003}
            handle_out_arg = {
                "OpenProcessToken": 2,
                "CreateRestrictedToken": 8,
                "DuplicateTokenEx": 5,
            }
            sid_counter = {"n": 0}

            def _make_handle_fn(name):
                def _fn(*args):
                    idx = handle_out_arg[name]
                    if fail_step == name:
                        return 0
                    ctypes.cast(args[idx], ctypes.POINTER(wintypes.HANDLE))[0] = wintypes.HANDLE(handle_values[name])
                    return 1
                return _fn

            def _convert_sid(sid_text, out_ptr):
                if fail_step == f"sid:{sid_text}":
                    return 0
                sid_counter["n"] += 1
                ctypes.cast(out_ptr, ctypes.POINTER(ctypes.c_void_p))[0] = 0xA000 + sid_counter["n"]
                return 1

            def _set_token_info(*args):
                self.assertEqual(args[1], 25, "SetTokenInformation 必须设置 TokenIntegrityLevel(25)")
                return 0 if fail_step == "SetTokenInformation" else 1

            def _create_restricted(*args):
                self.assertEqual(args[1], 0x1, "CreateRestrictedToken 必须带 DISABLE_MAX_PRIVILEGES(0x1)")
                return _make_handle_fn("CreateRestrictedToken")(*args)

            adv.OpenProcessToken.side_effect = _make_handle_fn("OpenProcessToken")
            adv.CreateRestrictedToken.side_effect = _create_restricted
            adv.DuplicateTokenEx.side_effect = _make_handle_fn("DuplicateTokenEx")
            adv.ConvertStringSidToSidW.side_effect = _convert_sid
            adv.SetTokenInformation.side_effect = _set_token_info
            k32.GetCurrentProcess.return_value = wintypes.HANDLE(0x5555)

            def _close_handle(h):
                closed.append(int(h.value) if hasattr(h, "value") else int(h))

            def _local_free(p):
                freed.append(int(p.value) if hasattr(p, "value") else int(p))

            k32.CloseHandle.side_effect = _close_handle
            k32.LocalFree.side_effect = _local_free

            def _fake_windll(name, **kwargs):
                return adv if name == "advapi32" else k32

            with mock.patch.object(hi.ctypes, "WinDLL", side_effect=_fake_windll):
                if fail_step is not None:
                    with self.assertRaises(OSError):
                        hi._medium_il_token_handles()
                else:
                    imp_token, got_adv, closer = hi._medium_il_token_handles()
            return imp_token if fail_step is None else None, closed, freed, closer if fail_step is None else None

        # OpenProcessToken 失败: 无句柄/无 SID 分配, 0 CloseHandle / 0 LocalFree
        _imp, closed, freed, _cl = _run_case("OpenProcessToken")
        self.assertEqual(closed, [])
        self.assertEqual(freed, [])
        # CreateRestrictedToken 失败: base_token 关 1 次, 两个 SID LocalFree 2 次
        _imp, closed, freed, _cl = _run_case("CreateRestrictedToken")
        self.assertEqual(closed, [0xB001])
        self.assertEqual(sorted(freed), [0xA001, 0xA002])
        # SetTokenInformation 与 DuplicateTokenEx 失败: base_token + restricted 关 2 次, SID 释放 2 次
        for fail_step in ("SetTokenInformation", "DuplicateTokenEx"):
            with self.subTest(fail_step=fail_step):
                _imp, closed, freed, _cl = _run_case(fail_step)
                self.assertEqual(closed, [0xB001, 0xB002])
                self.assertEqual(sorted(freed), [0xA001, 0xA002])

        # 全部成功: closer 前不关句柄; closer 一次恰好关闭 3 个句柄与 2 个 SID; 重复调 closer 幂等不重复关 imp_token
        imp_token, closed, freed, closer = _run_case(None)
        self.assertIsNotNone(closer)
        self.assertEqual(closed, [])
        self.assertEqual(freed, [])
        self.assertEqual(imp_token.value, 0xB003)
        closer()
        self.assertEqual(sorted(closed), sorted([0xB001, 0xB002, 0xB003]))
        self.assertEqual(len(set(closed)), 3, "每个句柄必须恰好 CloseHandle 一次")
        self.assertEqual(sorted(freed), [0xA001, 0xA002])
        closed.clear()
        freed.clear()
        closer()
        self.assertEqual(closed, [], "重复调用 closer 不得再次关闭 imp_token 或其它已关句柄")
        self.assertEqual(freed, [])

    def test_acl_probe_operations_no_rename_target_and_dacl_oserror(self):
        # 空 root(无 python/current/runtime) -> no_rename_target, 即使其它两项被拒也整体判失败
        empty_root = self.base / "empty-probe-root"
        empty_root.mkdir()
        with mock.patch.object(hi.os, "open", side_effect=PermissionError(13, "denied")), \
                mock.patch.object(hi, "_probe_dacl_write_denied", return_value=(True, "dacl_access_denied")):
            ok, detail = hi._acl_probe_operations(empty_root)
        self.assertFalse(ok)
        self.assertIn("no_rename_target", detail)

        # _probe_dacl_write_denied 内 SetNamedSecurityInfoW 抛 OSError(winerror=32) -> dacl_oserror 进入 _acl_probe_operations 明细
        root = self.base / "dacl-oserror-root"
        (root / "python").mkdir(parents=True)
        err = OSError(32, "sharing violation")
        err.winerror = 32
        adv, k32, _calls = self._fake_dacl_winapi(set_exc=err)
        with mock.patch.object(hi.os, "open", side_effect=PermissionError(13, "denied")), \
                mock.patch.object(hi.os, "rename", side_effect=PermissionError(13, "denied")), \
                mock.patch.object(hi.ctypes, "WinDLL",
                                  side_effect=lambda name, **kw: adv if name == "advapi32" else k32):
            ok, detail = hi._acl_probe_operations(root)
        self.assertFalse(ok)
        self.assertIn("dacl_oserror=32", detail)


class RootAclReviewFixesR2(InstallFlowBase):
    """root-acl code-review r2 修复轮(F16-F23): 任务状态口径、回滚重启检查、prepare_work 错误回传与保护分支补测。"""

    _REAL_SET_HANDLE_SECURITY_INFO = staticmethod(hi._set_handle_security_info)

    def _tx_payload(self, **kwargs):
        return RootAcl._tx_payload(self, **kwargs)

    def _uninstall_direct_payload(self, **overrides) -> dict:
        payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(self.root),
            "error_path": "",
            "warning_path": str(hi._warning_path(self.root)),
            "delete_task": False,
            "remove_runtime": False,
            "remove_current": False,
            "remove_versions": False,
            "remove_marker": False,
            "remove_python": False,
            "remove_python_json": False,
            "purge": False,
            "data_dir": str(self.data),
            "purge_targets": [],
            "stop_daemon": False,
            "daemon_was_running": False,
        }
        payload.update(overrides)
        return payload

    # ---------------------------------------------------------- F16: had_task_before 状态口径

    def test_had_task_before_unknown_task_state_aborts_without_register(self):
        self.install()
        self.assertEqual(self.task_state, "present")
        old_name = hi.read_current(self.root)
        old_sig = self.marker()["task_signature"]
        self.xmls.clear()
        self.delete_calls = 0
        self.stop_calls = 0
        payload = self._tx_payload(bump=True, xml_override="<Task>OVERWRITE-ON-UNKNOWN</Task>")
        with mock.patch.object(hi, "_task_state", return_value="unknown"):
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "task_query_failed")
        self.assertEqual(self.xmls, [], "任务查询 unknown 时严禁覆盖注册计划任务")
        self.assertEqual(self.delete_calls, 0, "严禁走注销原任务回滚分支")
        self.assertEqual(self.stop_calls, 0, "采集 had_task_before 失败须在停 daemon/部署前中止")
        self.assertEqual(self.task_state, "present")
        self.assertEqual(hi.read_current(self.root), old_name)
        self.assertEqual(self.marker()["task_signature"], old_sig)

    # ---------------------------------------------------------- F17: 回滚 _start_task 返回值检查

    def test_rollback_start_task_false_and_exception_recorded_with_original_code(self):
        # 分支 1: _start_task() 返回 False(d 步启动失败 + 回滚重启也返回 False)
        self.install()
        self.task_state = "present"
        self.running = True
        payload = self._tx_payload(bump=True, xml_override="<Task>NEW-START-FAIL</Task>")
        self.start_result = False
        try:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        finally:
            self.start_result = True
        self.assertEqual(ctx.exception.code, "daemon_start_failed", "回滚问题不得掩盖原始错误码")
        warn1 = json.loads(Path(payload["warning_path"]).read_text(encoding="utf-8"))
        self.assertTrue(warn1.get("rollback_errors"), f"回滚 False 返回值必须写入 rollback_errors: {warn1}")
        self.assertTrue(any("schtasks /Run 未成功" in e for e in warn1["rollback_errors"]), warn1["rollback_errors"])
        self.assertTrue(any("schtasks /Run 未成功" in w for w in warn1["warnings"]), warn1["warnings"])

        # 分支 2: _start_task() 在回滚时抛异常 -> 保持原有异常收集文案且不掩盖健康失败原码
        self.task_state = "present"
        self.running = True
        payload2 = self._tx_payload(xml_override="<Task>HEALTH-FAIL</Task>")
        real_start = hi._start_task

        def _start_then_raise():
            if not getattr(_start_then_raise, "called_once", False):
                _start_then_raise.called_once = True
                return real_start()
            raise RuntimeError("schtasks run boom")

        with mock.patch.object(hi, "_start_task", side_effect=_start_then_raise), \
                mock.patch.object(hi, "_await_health",
                                  side_effect=hi.InstallError("health_check_failed", "simulated unhealthy")):
            with self.assertRaises(hi.InstallError) as ctx2:
                hi._apply_install_tx(payload2)
        self.assertEqual(ctx2.exception.code, "health_check_failed")
        warn2 = json.loads(Path(payload2["warning_path"]).read_text(encoding="utf-8"))
        self.assertTrue(
            any("回滚重启旧 daemon 失败" in e and "schtasks run boom" in e for e in warn2["rollback_errors"]),
            warn2["rollback_errors"],
        )

    # ---------------------------------------------------------- F18: prepare_work error_path 与文案

    def test_prepare_work_error_path_payload_message_and_cleanup(self):
        self.root.mkdir(parents=True, exist_ok=True)
        err_path = hi._error_path(self.root)
        # 1) decode_payload/encode_payload 与 apply_payload 携带 error_path 均不报白名单/格式错
        base_payload = {
            "schema": hi.PAYLOAD_SCHEMA,
            "action": "prepare_work",
            "root": str(self.root),
            "error_path": str(err_path),
            "data_dir": str(self.data),
            "user_sid": self.test_user_sid,
        }
        decoded = hi.decode_payload(hi.encode_payload(base_payload))
        self.assertEqual(decoded["error_path"], str(err_path))
        res_ok = hi.apply_payload(decoded)
        self.assertEqual(res_ok["work_dir"], str(hi.work_dir(self.root)))
        self.assertFalse(err_path.exists())

        # 2) 非提权 _invoke_apply -> _run_elevated_apply -> hi.main: 真实错误码回传、按 action 区分文案、finally 清理
        self.elevated = False
        bad_payload = dict(base_payload, user_sid="not-a-valid-sid")
        with self.assertRaises(hi.InstallError) as ctx:
            hi._invoke_apply(bad_payload)
        self.assertEqual(ctx.exception.code, "bad_payload", "应从 error_path 还原真实错误码而非笼统 elevate_failed")
        msg = str(ctx.exception)
        self.assertIn("提权准备工作目录步骤失败", msg)
        self.assertNotIn("提权安装步骤失败", msg)
        self.assertFalse(err_path.exists(), "_invoke_apply finally 必须尽力 unlink error_path")

        # 3) _ensure_work_dir_for_lock 本地建目录失败触发提权时载荷携带 error_path, 且成功收尾无 error_path 残留
        self.root2 = self.base / "pw-root-e2e"
        wdir = hi.work_dir(self.root2)
        self.root2.mkdir(parents=True)
        real_mkdir = Path.mkdir
        state = {"failed_once": False}

        def _mkdir_fail_once(p, *a, **kw):
            if Path(p) == wdir and not state["failed_once"]:
                state["failed_once"] = True
                raise PermissionError(5, "access denied simulated")
            return real_mkdir(p, *a, **kw)

        self.elevated = False
        real_run_elevated_apply = hi._run_elevated_apply
        captured_payloads: list[dict] = []

        def _spy_run_elevated_apply(payload):
            captured_payloads.append(dict(payload))
            return real_run_elevated_apply(payload)

        with mock.patch.object(Path, "mkdir", _mkdir_fail_once), \
                mock.patch.object(hi, "_run_elevated_apply", side_effect=_spy_run_elevated_apply):
            hi._ensure_work_dir_for_lock(self.root2, self.data)
        self.assertEqual(len(captured_payloads), 1)
        pw = captured_payloads[0]
        self.assertEqual(pw["action"], "prepare_work")
        self.assertIn("error_path", pw)
        self.assertTrue(str(pw["error_path"]).startswith(str(hi.work_dir(self.root2))))
        self.assertFalse(Path(pw["error_path"]).exists(), "成功返回后临时 error_path 已清理")

    # ---------------------------------------------------------- F19: _set_handle_security_info 不经 mock 覆盖

    def test_set_handle_security_info_mocked_winapi_failures_and_params(self):
        from ctypes import wintypes

        real_fn = type(self)._REAL_SET_HANDLE_SECURITY_INFO

        class _FakeSetSecurity:
            def __init__(self):
                self.ret = 0
                self.calls: list[tuple] = []
                self.argtypes = None
                self.restype = None

            def __call__(self, *args):
                self.calls.append(args)
                return self.ret

        def _set_ptr_val(ref, value):
            ctypes.cast(ref, ctypes.POINTER(ctypes.c_void_p)).contents.value = value

        def _set_bool_val(ref, value):
            ctypes.cast(ref, ctypes.POINTER(wintypes.BOOL)).contents.value = value

        for case in (
            "api_none", "convert_false", "get_owner_false", "get_dacl_false", "get_dacl_not_present",
            "set_security_rc5", "ok",
        ):
            with self.subTest(case=case):
                fake_set = _FakeSetSecurity()
                adv_fake = types.SimpleNamespace(SetSecurityInfo=fake_set)
                freed: list = []
                fake_set.ret = 5 if case == "set_security_rc5" else 0

                def _convert(sddl, rev, psd_ref, sz_ref):
                    if case == "convert_false":
                        return False
                    _set_ptr_val(psd_ref, 0x12340000)
                    return True

                def _get_owner(psd, owner_ref, def_ref):
                    if case == "get_owner_false":
                        return False
                    _set_ptr_val(owner_ref, 0xAAAA0000)
                    return True

                def _get_dacl(psd, pres_ref, dacl_ref, def_ref):
                    if case == "get_dacl_false":
                        return False
                    _set_bool_val(pres_ref, 0 if case == "get_dacl_not_present" else 1)
                    _set_ptr_val(dacl_ref, 0xBBBB0000)
                    return True

                def _local_free(p):
                    freed.append(p)

                api_tuple = (
                    adv_fake, wintypes, _convert, _get_owner, _get_dacl, lambda *a: 0, _local_free,
                ) if case != "api_none" else None

                with mock.patch.object(hi, "_windows_security_api", return_value=api_tuple), \
                        mock.patch.object(ctypes, "WinDLL", side_effect=lambda *a, **kw: adv_fake):
                    if case in ("api_none", "ok"):
                        real_fn(0x7788, "O:BAD:P")
                        self.assertEqual(len(fake_set.calls), 1 if case == "ok" else 0)
                        self.assertEqual(len(freed), 1 if case == "ok" else 0)
                    else:
                        with self.assertRaises(hi.InstallError) as ctx:
                            real_fn(0x7788, "O:BAD:P")
                        self.assertEqual(ctx.exception.code, "acl_failed")
                        expected_free = 0 if case == "convert_false" else 1
                        self.assertEqual(len(freed), expected_free, f"{case} LocalFree 次数不符")
                        expected_set = 1 if case == "set_security_rc5" else 0
                        self.assertEqual(len(fake_set.calls), expected_set, f"{case} SetSecurityInfo 次数不符")
                if case in ("set_security_rc5", "ok"):
                    call_args = fake_set.calls[0]
                    self.assertEqual(int(call_args[0]), 0x7788)
                    self.assertEqual(call_args[1], 1, "对象类型必须是 SE_FILE_OBJECT(1)")
                    self.assertEqual(
                        call_args[2], 0x80000005,
                        "info 必须为 OWNER|DACL|PROTECTED_DACL_SECURITY_INFORMATION(0x80000005)",
                    )
                    self.assertIsNone(call_args[4], "Group 必须传 None")
                    self.assertIsNone(call_args[6], "SACL 必须传 None")
                    self.assertEqual(call_args[3].value, 0xAAAA0000)
                    self.assertEqual(call_args[5].value, 0xBBBB0000)
                    self.assertIsNotNone(fake_set.argtypes)
                    self.assertIsNotNone(fake_set.restype)

    @staticmethod
    def _probe_handle_acl_capability(real_fn, k32, probe_dir: Path, current_sid: str):
        """r2-F6: 用已知合法 SDDL + 真目录句柄探一次 SetSecurityInfo 能力; 仅返回 WinError 1307 异常。"""
        probe_sddl = f"O:{current_sid}G:SYD:P(A;OICI;FA;;;{current_sid})"
        access = 0x00000080 | 0x00020000 | 0x00040000 | 0x00080000
        handle = k32.CreateFileW(str(probe_dir), access, 0x3, None, 3, 0x02000000 | 0x00200000, None)
        if not handle or handle == ctypes.c_void_p(-1).value:
            return None
        try:
            try:
                real_fn(handle, probe_sddl)
            except hi.InstallError as probe_exc:
                if probe_exc.code == "acl_failed" and "WinError 1307" in str(probe_exc):
                    return probe_exc
        finally:
            k32.CloseHandle(ctypes.c_void_p(handle))
        return None

    @staticmethod
    def _win1307_capability_skip_reason(exc, probe_exc) -> str | None:
        """r2-F6: 仅当能力探测同样报 WinError 1307 才允许 skip, 否则让原异常判红。"""
        if exc.code != "acl_failed" or "WinError 1307" not in str(exc):
            return None
        if isinstance(probe_exc, hi.InstallError) and probe_exc.code == "acl_failed" \
                and "WinError 1307" in str(probe_exc):
            return (
                "当前 Windows 沙箱不支持对临时目录句柄 SetSecurityInfo"
                " (WinError 1307: 对象不是安全对象/ACL 能力受限), "
                "跳过真实句柄写保护读回校验"
            )
        return None

    def test_set_handle_security_info_1307_skip_requires_capability_probe(self):
        """r2-F6: 1307 不能仅凭错误码子串跳过; 须由已知合法 SDDL + 真目录句柄探测确认能力受限。"""
        err_1307 = hi.InstallError("acl_failed", "句柄 SetSecurityInfo 写保护 ACL 失败: WinError 1307")
        err_5 = hi.InstallError("acl_failed", "句柄 SetSecurityInfo 写保护 ACL 失败: WinError 5")
        cls = type(self)
        for label, exc, probe_exc, want_skip in (
            ("probe_1307", err_1307, err_1307, True),
            ("probe_ok", err_1307, None, False),
            ("probe_winerror_5", err_1307, err_5, False),
            ("probe_other_code", err_1307, hi.InstallError("unsafe_path", "WinError 1307"), False),
            ("original_not_1307", err_5, err_1307, False),
        ):
            with self.subTest(case=label):
                reason = cls._win1307_capability_skip_reason(exc, probe_exc)
                self.assertEqual(reason is not None, want_skip)
                if want_skip:
                    self.assertIn("WinError 1307", reason)

        seen: dict = {"calls": [], "closed": [], "args": ()}

        def fake_create(*args):
            seen["args"] = args
            return 0x7788

        fake_k32 = types.SimpleNamespace(
            CreateFileW=fake_create,
            CloseHandle=lambda h: seen["closed"].append(h),
        )
        sid = "S-1-5-21-100-200-300-1001"
        got = cls._probe_handle_acl_capability(
            lambda handle, sddl: seen["calls"].append((handle, sddl)),
            fake_k32, Path("probe-dir"), sid,
        )
        self.assertIsNone(got)
        self.assertEqual(len(seen["calls"]), 1)
        self.assertEqual(seen["calls"][0][0], 0x7788)
        self.assertEqual(seen["calls"][0][1], f"O:{sid}G:SYD:P(A;OICI;FA;;;{sid})")
        self.assertEqual([h.value for h in seen["closed"]], [0x7788])
        self.assertEqual(seen["args"], (str(Path("probe-dir")), 0x00000080 | 0x00020000 | 0x00040000 | 0x00080000,
                                        0x3, None, 3, 0x02000000 | 0x00200000, None))

        # CreateFileW 失败: 不调用 real_fn 也不关闭无效句柄
        seen["calls"].clear()
        seen["closed"].clear()
        bad_k32 = types.SimpleNamespace(
            CreateFileW=lambda *a: ctypes.c_void_p(-1).value,
            CloseHandle=lambda h: seen["closed"].append(h),
        )
        self.assertIsNone(cls._probe_handle_acl_capability(
            lambda *a: seen["calls"].append(a), bad_k32, Path("probe-dir"), sid))
        self.assertFalse(seen["calls"])
        self.assertFalse(seen["closed"])

        # 探测自身报 1307: 返回该异常供 skip 判据使用, 句柄已关闭
        def raise_1307(*a):
            raise err_1307

        got = cls._probe_handle_acl_capability(raise_1307, fake_k32, Path("probe-dir"), sid)
        self.assertIs(got, err_1307)
        self.assertEqual([h.value for h in seen["closed"]], [0x7788])

    @unittest.skipUnless(sys.platform == "win32", "仅 Windows 真机做句柄 SetSecurityInfo 真实回读校验")
    def test_set_handle_security_info_real_temp_dir_handle_write_readback(self):
        # 解除 InstallFlowBase 的 _is_elevated 等打桩, SDDL owner 必须匹配真实进程令牌, 否则 O:BA 在
        # 非提权令牌下必报 WinError 1307(安全描述符构造缺陷), 不能靠 skip 掩盖。
        self.stack.close()
        real_fn = type(self)._REAL_SET_HANDLE_SECURITY_INFO
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        current_sid = hi._current_user_sid_string()
        owner_ace_sid = "BA" if hi._is_elevated() else current_sid

        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "ordinary-subdir"
            target.mkdir()
            probe_dir = Path(tmp_dir) / "capability-probe"
            probe_dir.mkdir()
            real_root = Path(tmp_dir).resolve()
            self.assertTrue(str(target.resolve()).startswith(str(real_root)), "只用临时目录普通子目录")

            for extra_mask, extra_sid in ((0x1200A0, "S-1-5-11"), (0x1200A9, "S-1-5-11")):
                sddl = (
                    f"O:{owner_ace_sid}G:SYD:P(A;OICI;FA;;;{current_sid})"
                    f"(A;OICI;0x{extra_mask:x};;;{extra_sid})"
                )
                access = 0x00000080 | 0x00020000 | 0x00040000 | 0x00080000
                handle = k32.CreateFileW(str(target), access, 0x3, None, 3, 0x02000000 | 0x00200000, None)
                self.assertTrue(handle and handle != ctypes.c_void_p(-1).value, "CreateFileW 打开目录句柄失败")
                try:
                    try:
                        real_fn(handle, sddl)
                    except hi.InstallError as exc:
                        # r2-F6: 1307 既可能来自沙箱 ACL 能力受限, 也可能来自安全描述符构造或真实 ACL 写缺陷;
                        # 先用已知合法 SDDL + 真目录句柄做能力探测, 仅当探测同样报 1307 才 skip, 否则原异常判红。
                        if exc.code == "acl_failed" and "WinError 1307" in str(exc):
                            probe_exc = type(self)._probe_handle_acl_capability(
                                real_fn, k32, probe_dir, current_sid
                            )
                            reason = type(self)._win1307_capability_skip_reason(exc, probe_exc)
                            if reason:
                                print(f"[SKIP] {reason}")
                                self.skipTest(reason)
                        raise
                finally:
                    k32.CloseHandle(ctypes.c_void_p(handle))
                owner_rb, control, aces = hi._win_dacl_readback(target)
                self.assertEqual(owner_rb, current_sid if owner_ace_sid != "BA" else "S-1-5-32-544")
                self.assertTrue(control & 0x1000, f"DACL 必须受保护(0x1000), 实得 control={hex(control)}")
                ace_map = {sid: (mask, flags) for _t, flags, mask, sid in aces if _t == 0}
                self.assertIn(extra_sid, ace_map)
                self.assertEqual(ace_map[extra_sid][0], extra_mask, f"回读 DACL 掩码须精确等于 {hex(extra_mask)}")
                self.assertIn(current_sid, ace_map)


    # ---------------------------------------------------------- F20: versions 普通目录替换与预检 TOCTOU

    def test_pinned_versions_plain_dir_replacement_and_tree_precheck_identity_toctou(self):
        # 分支 1: versions 移走后原地新建同名普通目录(非链接) -> check() 身份比对拒绝
        versions = hi.versions_dir(self.root)
        versions.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            check = hi._pinned_versions_guard(versions)
        else:
            with mock.patch.object(hi, "IS_WINDOWS", True), \
                    mock.patch.object(hi, "_windows_security_api", return_value=None), \
                    mock.patch.object(hi, "_win_open_dir_identity", side_effect=lambda p: (
                        1, 2, os.stat(p).st_ino, os.path.normcase(os.path.realpath(os.fspath(p)))
                    )):
                check = hi._pinned_versions_guard(versions)
                check()
                backup_posix = self.base / "versions-moved-posix"
                versions.rename(backup_posix)
                versions.mkdir()
                with self.assertRaises(hi.InstallError) as ctx_posix:
                    check()
                self.assertEqual(ctx_posix.exception.code, "unsafe_path")
                return

        check()
        backup = self.base / "versions-moved-aside"
        versions.rename(backup)
        versions.mkdir()  # 同名全新普通目录, 非符号链接/联接
        self.assertFalse(hi._is_link_or_junction(versions))
        with self.assertRaises(hi.InstallError) as ctx:
            check()
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertIn("被替换", str(ctx.exception))
        self.assertTrue(backup.is_dir())

        # 分支 2: _assert_tree_entries_safe 中子目录第二次 _win_open_dir_identity 文件索引变化 -> unsafe_path 且无 rename/删除
        tree = self.base / "tree-precheck-toctou"
        child_dir = tree / "child-dir"
        child_dir.mkdir(parents=True)
        (child_dir / "keep.txt").write_text("keep\n", encoding="utf-8")
        self.elevated = True
        id_calls: dict[str, int] = {}
        forbidden_calls: list[str] = []

        def _fake_node_id(p):
            key = os.path.normcase(os.path.abspath(os.fspath(p)))
            id_calls[key] = id_calls.get(key, 0) + 1
            file_index = 100
            if Path(p) == child_dir and id_calls[key] >= 2:
                file_index = 999  # 同 FinalPath 不同文件索引, 纯身份替换
            return (77, 0, file_index, key)

        def _forbidden(*a, **kw):
            forbidden_calls.append("called")
            raise AssertionError("预检失败前严禁发生 rename/删除")

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_is_elevated", return_value=True), \
                mock.patch.object(hi, "_physical_path_under", side_effect=lambda b, t, **kw: os.fspath(t)), \
                mock.patch.object(hi, "_win_open_dir_identity", side_effect=_fake_node_id), \
                mock.patch.object(hi.os, "rename", side_effect=_forbidden), \
                mock.patch.object(hi.shutil, "rmtree", side_effect=_forbidden), \
                mock.patch.object(hi, "_remove_tree_under", side_effect=_forbidden), \
                mock.patch.object(hi, "_discard_committed_path", side_effect=_forbidden):
            with self.assertRaises(hi.InstallError) as ctx2:
                hi._assert_tree_entries_safe(tree, recursive=True)
        self.assertEqual(ctx2.exception.code, "unsafe_path")
        self.assertIn("预检期间被替换", str(ctx2.exception))
        child_key = os.path.normcase(os.path.abspath(os.fspath(child_dir)))
        self.assertEqual(id_calls[child_key], 2, "必须走到该子目录第二次身份复核")
        self.assertEqual(forbidden_calls, [])
        self.assertTrue((child_dir / "keep.txt").is_file())

    # ---------------------------------------------------------- F21: 全新安装 d/e 失败后重跑 reuse 对齐

    def test_fresh_install_retry_after_d_e_failure_reuses_version_and_aligns_marker(self):
        self.task_state = "absent"
        self.running = False
        manifest = hi.build_source_manifest(str(self.src))
        new_name = hi.version_dir_name(hi.RUNTIME_VERSION, manifest["digest"])
        version_dir = hi.version_dir(self.root, new_name)

        # 全新安装注入一次 e 步 marker 回写失败
        with mock.patch.object(hi, "_update_version_marker_task",
                               side_effect=hi.InstallError("marker_write_failed", "injected e failure")):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
        self.assertEqual(ctx.exception.code, "marker_write_failed")
        self.assertTrue(version_dir.is_dir(), "失败后 versions/<new_name> 应保留供重试复用")
        leftover_marker_path = version_dir / hi.VERSION_FILENAME
        m1 = hi._parse_version_marker(leftover_marker_path)
        self.assertEqual(m1["task_signature"], "")
        self.assertFalse(hi.current_path(self.root).exists(), "全新安装回滚应清除 current 指针")
        # 构造上次遗留 marker 带旧 task 字段(覆盖 _deploy_version_dir reuse 分支 4510-4511 对齐写入)
        m1["task"]["arguments"] = "--stale-leftover-args"
        m1_path_text = json.dumps(m1, ensure_ascii=False, indent=2)
        leftover_marker_path.write_text(m1_path_text, encoding="utf-8")

        # 恢复正常桩重跑 install(): 命中 reuse 不重建目录, 最终 marker 与本次 spec 真实签名一致
        real_deploy = hi._deploy_version_dir
        deploy_returns: list[Path] = []

        def _spy_deploy(*a, **kw):
            res = real_deploy(*a, **kw)
            deploy_returns.append(Path(res))
            return res

        self.terminate_result = True  # 回滚第 4 步曾把桩 running 拉起; 重跑前允许停旧/定点终止桩正常停止它
        self.running = False
        with mock.patch.object(hi, "_deploy_version_dir", side_effect=_spy_deploy), \
                mock.patch.object(hi, "_write_marker", wraps=hi._write_marker) as write_marker_spy:
            result = self.install()

        self.assertEqual(deploy_returns, [version_dir])
        self.assertEqual(write_marker_spy.call_count, 0, "命中自洽复用分支不得走重建 _write_marker")
        self.assertEqual(hi.read_current(self.root), new_name)
        expected_spec = hi._task_definition(self.root, self.data)
        final_marker = self.marker()
        self.assertEqual(final_marker["task"], hi._marker_task_fields(expected_spec))
        self.assertEqual(final_marker["task_signature"], expected_spec["signature"])
        self.assertTrue(result["runtime_changed"] or hi.read_current(self.root) == new_name)

    # ---------------------------------------------------------- F22: 卸载根前缀清扫保护分支三类桩

    def test_uninstall_sweep_disposes_leftover_links_without_touching_victims(self):
        self.root.mkdir(parents=True, exist_ok=True)
        hi.work_dir(self.root).mkdir(exist_ok=True)
        victim_dir = self.base / "victim-stage-target"
        victim_dir.mkdir()
        (victim_dir / "keep.txt").write_text("keep-victim-dir\n", encoding="utf-8")
        victim_file = self.base / "victim-lock-target.txt"
        victim_file.write_text("keep-victim-file\n", encoding="utf-8")
        link_dir = self.root / ".stage.leftover-link-test"
        link_lock = self.root / hi.LOCK_FILENAME

        real_links = True
        try:
            os.symlink(str(victim_dir), str(link_dir), target_is_directory=True)
            os.symlink(str(victim_file), str(link_lock), target_is_directory=False)
        except (OSError, NotImplementedError):
            real_links = False
            for p in (link_dir, link_lock):
                if p.is_symlink():
                    p.unlink()
            link_dir.mkdir()
            link_lock.write_text("sim-link\n", encoding="utf-8")

        real_is_link = hi._is_link_or_junction
        payload = self._uninstall_direct_payload()
        with mock.patch.object(hi, "_discard_committed_path",
                               side_effect=AssertionError("链接分支不得走 _discard_committed_path")):
            if not real_links:
                with mock.patch.object(hi, "_is_link_or_junction",
                                       side_effect=lambda p: Path(p) in (link_dir, link_lock) or real_is_link(p)), \
                        mock.patch.object(hi, "_link_is_dir", side_effect=lambda p: Path(p) == link_dir):
                    res = hi.apply_payload(payload)
            else:
                # Windows 目录符号链接经 _link_is_dir=False(os.remove) 可能失败 -> 统一按目录链接 os.rmdir 语义模拟句柄删除
                with mock.patch.object(hi, "_link_is_dir", side_effect=lambda p: Path(p) == link_dir):
                    res = hi.apply_payload(payload)

        self.assertFalse(hi._path_exists_or_link(link_dir), "链接本身应被清除")
        self.assertFalse(hi._path_exists_or_link(link_lock), "旧锁链接本身应被清除")
        self.assertTrue((victim_dir / "keep.txt").is_file(), "严禁跟随链接删到外部 victim 目录内容")
        self.assertTrue(victim_file.is_file(), "严禁跟随链接删到外部 victim 文件")
        self.assertTrue(victim_dir.is_dir())
        self.assertNotIn(str(link_dir), res["cleanup_residual"])

    def test_uninstall_sweep_root_identity_change_preserves_entries_and_reports_residual(self):
        self.root.mkdir(parents=True, exist_ok=True)
        hi.work_dir(self.root).mkdir(exist_ok=True)
        leftover = self.root / ".stage.leftover-identity-test"
        leftover.mkdir()
        (leftover / "inner.txt").write_text("keep\n", encoding="utf-8")
        warning_path = hi._warning_path(self.root)
        payload = self._uninstall_direct_payload(warning_path=str(warning_path))

        norm_root = os.path.normcase(os.path.normpath(str(self.root)))
        real_id = hi._win_open_dir_identity
        root_calls = {"n": 0}

        def _drift_root_id(p):
            if Path(p) == self.root:
                root_calls["n"] += 1
                if root_calls["n"] >= 2:
                    return (999, 888, 777, norm_root)
                return (111, 222, 333, norm_root)
            return real_id(p)

        with mock.patch.object(hi, "IS_WINDOWS", True), \
                mock.patch.object(hi, "_win_open_dir_identity", side_effect=_drift_root_id), \
                mock.patch.object(hi, "_discard_committed_path", wraps=hi._discard_committed_path) as discard_spy:
            res = hi.apply_payload(payload)

        self.assertTrue((leftover / "inner.txt").is_file(), "root 身份漂移时残留条目必须保留")
        self.assertFalse(res["root_removed"])
        self.assertIn(str(self.root), res["cleanup_residual"])
        for c in discard_spy.call_args_list:
            self.assertNotEqual(Path(c.args[0]), leftover)
        wdata = json.loads(warning_path.read_text(encoding="utf-8"))
        self.assertIn(str(self.root), wdata["cleanup_residual"])
        self.assertTrue(wdata["warnings"])

    def test_uninstall_sweep_physical_guard_unsafe_path_writes_warning_without_failing(self):
        self.root.mkdir(parents=True, exist_ok=True)
        hi.work_dir(self.root).mkdir(exist_ok=True)
        leftover = self.root / ".stage.leftover-physical-guard-test"
        leftover.mkdir()
        (leftover / "inner.txt").write_text("keep\n", encoding="utf-8")
        warning_path = hi._warning_path(self.root)
        payload = self._uninstall_direct_payload(warning_path=str(warning_path))

        def _raise_unsafe(*a, **kw):
            raise hi.InstallError("unsafe_path", "simulated physical containment failure")

        with mock.patch.object(hi, "_physical_path_under", side_effect=_raise_unsafe), \
                mock.patch.object(hi, "_discard_committed_path", wraps=hi._discard_committed_path) as discard_spy:
            res = hi.apply_payload(payload)  # 不得向外抛错推翻已提交卸载

        self.assertIn("root_removed", res)
        self.assertFalse(res["root_removed"])
        self.assertIn(str(self.root), res["cleanup_residual"])
        self.assertTrue((leftover / "inner.txt").is_file(), "物理路径复核失败时条目不得被删除")
        discard_spy.assert_not_called()
        wdata = json.loads(warning_path.read_text(encoding="utf-8"))
        self.assertIn(str(self.root), wdata["cleanup_residual"])
        self.assertTrue(any(str(self.root) in w for w in wdata["warnings"]))

    # ---------------------------------------------------------- F23: b 步 legacy_lock 两个异常分支

    def test_b_step_legacy_root_lock_link_rejected_before_acl_register_and_pointer(self):
        self.root.mkdir(parents=True, exist_ok=True)
        legacy_lock = self.root / hi.LOCK_FILENAME
        legacy_lock.write_bytes(b"placeholder")
        victim = self.base / "external-victim-lock.txt"
        victim.write_text("external-content\n", encoding="utf-8")
        real_link_check = hi._is_link_or_junction
        payload = self._tx_payload(stop_daemon=False)

        with mock.patch.object(hi, "_is_link_or_junction",
                               side_effect=lambda p: True if Path(p) == legacy_lock else real_link_check(p)), \
                mock.patch.object(hi, "harden_layout_acl", wraps=hi.harden_layout_acl) as harden_spy:
            with self.assertRaises(hi.InstallError) as ctx:
                hi._apply_install_tx(payload)
        self.assertEqual(ctx.exception.code, "unsafe_path")
        self.assertIn(str(legacy_lock), str(ctx.exception))
        self.assertFalse(
            any(kw.get("include_root", True) for _a, kw in harden_spy.call_args_list),
            f"legacy_lock 为链接时严禁进入后续 b 步含 root 的硬加固: {harden_spy.call_args_list}",
        )
        self.assertEqual(self.xmls, [], "严禁进入 d 步注册任务")
        self.assertEqual(self.start_calls, 0, "严禁进入 d 步启动任务")
        self.assertFalse(hi.current_path(self.root).exists(), "current 指针不得被建立/改动")
        self.assertTrue(legacy_lock.exists())
        self.assertEqual(victim.read_text(encoding="utf-8"), "external-content\n")

    def test_b_step_legacy_root_lock_unlink_oserror_degrades_to_warning_and_succeeds(self):
        self.root.mkdir(parents=True, exist_ok=True)
        legacy_lock = self.root / hi.LOCK_FILENAME
        legacy_lock.write_bytes(b"busy-lock")
        warning_path = hi._warning_path(self.root)
        payload = self._tx_payload(extra={"warning_path": str(warning_path)})
        real_unlink = Path.unlink

        def _selective_unlink(p, missing_ok=False):
            if Path(p) == legacy_lock:
                raise PermissionError(13, "simulated legacy lock busy")
            return real_unlink(p, missing_ok=missing_ok)

        with mock.patch.object(Path, "unlink", _selective_unlink):
            res = hi._apply_install_tx(payload)

        self.assertIn("active_version", res)
        self.assertTrue(legacy_lock.exists(), "unlink 失败的旧锁文件保留但安装继续成功")
        wdata = json.loads(warning_path.read_text(encoding="utf-8"))
        self.assertTrue(
            any("旧安装锁" in w and "清理未完成" in w and str(legacy_lock) in w for w in wdata["warnings"]),
            f"warning 文件须含旧安装锁清理未完成提示: {wdata}",
        )


class LegacyMigrateTests(InstallFlowBase):
    """legacy-migrate(计划 §03 主线 D / §04 legacy-migrate): D13 旧 marker 纠偏与幂等重装判据。"""

    def _new_case(self, tag: str, *, posix: bool = False):
        """复用同一组打桩, 为子场景独立起 root/data 并清空过程记录。"""
        self.root = self.base / f"mig-{tag}"
        self.data = self.base / f"data-{tag}"
        self.env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}
        self.task_state = "absent"
        self.running = False
        self.xmls.clear()
        self.order.clear()
        self.bundle_calls.clear()
        self.elevated_calls = 0
        self.start_calls = 0
        with mock.patch.object(hi, "IS_WINDOWS", not posix):
            first = self.install()
        self.task_state = "present" if not posix else "absent"
        if posix:
            self.running = False
        self.xmls.clear()
        self.order.clear()
        self.bundle_calls.clear()
        self.elevated_calls = 0
        self.start_calls = 0
        return first

    def _rewrite_marker(self, command: str, *, signature: str | None = None, posix: bool = False):
        """把活动版本 marker 改写成旧装口径(command/签名为 uv 绝对路径或裸名)。"""
        name = hi.resolve_active_version(self.root)["name"]
        marker = hi.read_active_version_marker(self.root)
        task = dict(marker["task"])
        task["command"] = command
        with mock.patch.object(hi, "IS_WINDOWS", not posix):
            sig = (hi._task_definition(self.root, self.data, python_exe=command)["signature"]
                   if signature is None else signature)
        hi._update_version_marker_task(self.root, name, task, sig)
        return sig

    def _claim_legacy_task_registered(self, command: str):
        """让 _query_task_xml/回滚快照认为当前计划任务仍是旧解释器注册的定义。"""
        spec = hi._task_definition(self.root, self.data, python_exe=command)
        self.xmls.append(hi.build_task_xml(spec))
        self.previous_task_xml = self.xmls[-1]

    def _expect_bundled_task(self, *, posix: bool = False):
        with mock.patch.object(hi, "IS_WINDOWS", not posix):
            spec = hi._task_definition(self.root, self.data)
        marker = self.marker()
        self.assertEqual(marker["task"], hi._marker_task_fields(spec))
        self.assertEqual(marker["task_signature"], spec["signature"])
        return spec

    def _cli_display(self):
        """走 host_cli 展示面(_install_info/_print_install_info)与 cmd_install 输出。"""
        real_manifest = hi.build_source_manifest
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(hi, "build_source_manifest",
                                  side_effect=lambda *a, **k: real_manifest(str(self.src))):
            info = hi.inspect_install(str(self.root), environ=self.env)
            status_out = io.StringIO()
            with contextlib.redirect_stdout(status_out):
                cli._print_install_info(cli._install_info(str(self.root)))
            install_out = io.StringIO()
            with contextlib.redirect_stdout(install_out):
                rc = cli.cmd_install(str(self.root))
        return info, status_out.getvalue(), rc, install_out.getvalue()

    def test_migrate_d13_uv_marker_windows_reregisters_bundled_task_and_display(self):
        """计划 §03 D: Windows D13 uv base_prefix 旧 marker 同版本幂等重装纠偏 + 展示侧。"""
        self._new_case("d13-win")
        uv_pythonw = self.base / "uv" / "python" / "cpython-3.12.0" / "pythonw.exe"
        uv_pythonw.parent.mkdir(parents=True, exist_ok=True)
        uv_pythonw.write_bytes(b"")
        uv_cmd = str(uv_pythonw)
        self._rewrite_marker(uv_cmd)
        self._claim_legacy_task_registered(uv_cmd)
        self.xmls.clear()
        # F1: 排除准备阶段 _rewrite_marker -> _update_version_marker_task 的 ACL 标记, 只断言本次事务顺序
        self.order.clear()
        before_bytes = self.marker_path().read_bytes()

        result = self.install()

        bundled = hi.bundled_task_python(self.root)
        self.assertFalse(result["runtime_changed"])
        self.assertTrue(result["task_changed"])
        self.assertTrue(result["task_registered"])
        self.assertFalse(result["task_skipped"])
        self.assertEqual(result["interpreter_warning"], "")
        self._expect_bundled_task()
        self.assertEqual(len(self.xmls), 1, "计划任务 XML 重注册为自带命令")
        self.assertIn(
            f"<Command>{hi.xml_escape(hi.subprocess.list2cmdline([bundled]))}</Command>", self.xmls[0]
        )
        self.assertNotIn(uv_cmd, self.xmls[0])
        self.assertNotEqual(self.marker_path().read_bytes(), before_bytes)
        self.assertEqual(self.order.count("register"), 1, "本次事务仅应注册一次任务")
        self.assertIn("acl", self.order, "本次事务须有 ACL 加固/验证标记")
        self.assertLess(self.order.index("acl"), self.order.index("register"), "顺序铁律 c 双验证先于 d 注册")
        info, status_out, rc, install_out = self._cli_display()
        self.assertEqual(info["task_command"], bundled)
        self.assertTrue(info["task_python_matches"])
        self.assertTrue(info["task_signature_matches"])
        self.assertTrue(info["task_current"])
        self.assertTrue(info["acl_verified"])
        self.assertEqual(info["interpreter_warning"], "")
        self.assertNotIn("task_note=", status_out)
        self.assertNotIn("[WARN]", status_out)
        self.assertEqual(rc, 0)
        self.assertNotIn("[WARN]", install_out)
        self.assertIn(f"task={hi.TASK_NAME} unchanged", install_out)
        self.assertEqual(len(self.xmls), 1, "迁移后 CLI 展示/幂等重装不再重复注册")

    def test_migrate_d13_uv_marker_posix_keeps_task_skipped(self):
        """计划 §03 D/D6: POSIX 旧 marker 纠偏但 task_skipped=True 与不注册任务不变。"""
        self._new_case("d13-posix", posix=True)
        uv_python3 = self.base / "uv" / "python" / "cpython-3.12.0" / "bin" / "python3"
        uv_python3.parent.mkdir(parents=True, exist_ok=True)
        uv_python3.write_bytes(b"")
        uv_cmd = str(uv_python3)
        self._rewrite_marker(uv_cmd, posix=True)

        with mock.patch.object(hi, "IS_WINDOWS", False):
            result = self.install()
            spec = hi._task_definition(self.root, self.data)

        self.assertTrue(result["task_skipped"])
        self.assertEqual(result["task_skip_reason"], "unsupported_os")
        self.assertEqual(result["task_state"], "unsupported")
        self.assertFalse(result["task_changed"])
        self.assertFalse(result["task_registered"])
        self.assertFalse(result["runtime_changed"])
        self.assertEqual(self.xmls, [])
        self.assertEqual(self.elevated_calls, 0)
        self.assertEqual(self.start_calls, 0)
        expected = str(self.root / "python" / "bin" / "python3")
        marker = self.marker()
        self.assertEqual(marker["task"], hi._marker_task_fields(spec))
        self.assertEqual(marker["task"]["command"], expected)
        self.assertEqual(marker["task_signature"], spec["signature"])
        with mock.patch.object(hi, "IS_WINDOWS", False):
            info, status_out, _, _ = self._cli_display()
        self.assertEqual(info["task_state"], "unsupported")
        self.assertEqual(info["task_command"], expected)
        self.assertTrue(info["task_python_matches"])
        self.assertEqual(info["interpreter_warning"], "")
        self.assertFalse(info["acl_verified"])
        self.assertNotIn("task_note=", status_out)
        self.assertNotIn("[WARN]", status_out)

    def test_migrate_bare_command_names_both_platforms(self):
        """计划 §03 D: 更早裸名命令记录(pythonw/python)与空签名同样触发纠偏。"""
        for posix, bare in ((False, "pythonw"), (True, "python")):
            tag = "posix" if posix else "win"
            with self.subTest(platform=tag, bare=bare):
                self._new_case(f"bare-{tag}", posix=posix)
                for sig in (None, ""):
                    self._rewrite_marker(bare, signature=sig, posix=posix)
                    self.xmls.clear()
                    with mock.patch.object(hi, "IS_WINDOWS", not posix):
                        result = self.install()
                    self.assertFalse(result["runtime_changed"])
                    self.assertEqual(result["task_skipped"], posix)
                    self.assertEqual(result["task_changed"], not posix)
                    self.assertEqual(result["task_registered"], not posix)
                    self.assertEqual(len(self.xmls), 0 if posix else 1)
                    self._expect_bundled_task(posix=posix)

    def test_migrate_bundled_runtime_damage_rebuilds_and_fixes_task(self):
        """计划 §03 D/D7: 自带运行时缺失/digest 不符/版本变化在幂等重装时事务重建并纠偏。"""
        for tag in ("missing_python_dir", "missing_manifest", "tampered_file",
                    "tampered_digest", "version_change"):
            with self.subTest(case=tag):
                self._new_case(f"damage-{tag}")
                uv_cmd = str(self.base / "uv-legacy" / "pythonw.exe")
                self._rewrite_marker(uv_cmd)
                self._claim_legacy_task_registered(uv_cmd)
                self.xmls.clear()
                py_dir = hi.bundled_python_dir(self.root)
                manifest_path = hi.bundled_python_manifest_path(self.root)
                if tag == "missing_python_dir":
                    shutil.rmtree(py_dir)
                elif tag == "missing_manifest":
                    manifest_path.unlink()
                elif tag == "tampered_file":
                    (py_dir / "fake_python_marker.txt").write_text("tampered\n", encoding="utf-8")
                else:
                    meta = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if tag == "tampered_digest":
                        meta["digest"] = "0" * 64
                    else:
                        meta["python_version"] = "0.0.1"
                    manifest_path.write_text(json.dumps(meta), encoding="utf-8")
                self.assertFalse(hi._bundled_python_reusable(self.root))
                self.bundle_calls.clear()

                result = self.install()

                self.assertFalse(result["runtime_changed"], "宿主脚本未变, 仅自带运行时重建")
                self.assertEqual(len(self.bundle_calls), 1, "触发一次事务重建自带运行时")
                self.assertTrue(result["task_changed"])
                self.assertTrue(result["task_registered"])
                self.assertEqual(len(self.xmls), 1)
                self.assertIn(
                    f"<Command>{hi.xml_escape(hi.subprocess.list2cmdline([hi.bundled_task_python(self.root)]))}</Command>",
                    self.xmls[0],
                )
                self._expect_bundled_task()
                self.assertTrue(hi._bundled_python_reusable(self.root), "重建后自带运行时完整可复用")

    def test_migrate_q2a_idempotent_second_call_zero_rebuild_zero_reregister(self):
        """计划 §06 D7(Q2=A): 同版本同 digest 完整时幂等第二次调用零重建/零重复迁移与重注册。"""
        for posix in (False, True):
            tag = "posix" if posix else "win"
            with self.subTest(platform=tag):
                self._new_case(f"q2a-{tag}", posix=posix)
                with mock.patch.object(hi, "IS_WINDOWS", not posix):
                    self.assertTrue(hi._bundled_python_reusable(self.root))
                marker_bytes = self.marker_path().read_bytes()
                xml_before = len(self.xmls)
                elevated_before = self.elevated_calls
                start_before = self.start_calls
                self.bundle_calls.clear()

                with mock.patch.object(hi, "IS_WINDOWS", not posix):
                    result = self.install()

                self.assertFalse(result["runtime_changed"])
                self.assertFalse(result["task_changed"])
                self.assertFalse(result["task_registered"])
                self.assertEqual(result["task_skipped"], posix)
                self.assertEqual(len(self.bundle_calls), 0, "Q2=A: 零重建")
                self.assertEqual(len(self.xmls), xml_before, "零重复迁移/重注册")
                self.assertEqual(self.elevated_calls, elevated_before, "零重复提权")
                self.assertEqual(self.start_calls, start_before, "零重复启停")
                self.assertEqual(self.marker_path().read_bytes(), marker_bytes, "零重复 marker 写入")
                self._expect_bundled_task(posix=posix)

    def test_migrate_cleans_legacy_root_install_lock(self):
        """计划 §03 C1 / §04 legacy-migrate: 迁移路径 b 步清理旧根 .install.lock 残留。"""
        self._new_case("legacy-lock")
        self._rewrite_marker(str(self.base / "uv-legacy" / "pythonw.exe"))
        legacy_lock = self.root / hi.LOCK_FILENAME
        legacy_lock.write_bytes(b"stale-legacy-lock")

        result = self.install()

        self.assertTrue(result["task_changed"])
        self.assertFalse(legacy_lock.exists(), "旧根 .install.lock 残留已清理")
        self.assertTrue(hi.install_lock_path(self.root).is_file(), "新锁留在 work/ 内")
        self._expect_bundled_task()

    def test_migrate_downgrade_guard_and_force_semantics(self):
        """计划 §04 legacy-migrate: 迁移路径上降级守卫与 force 覆盖语义不回归。"""
        self._new_case("downgrade")
        self._rewrite_marker(str(self.base / "uv-legacy" / "pythonw.exe"))
        with mock.patch.object(hi, "RUNTIME_VERSION", "0.0.1"):
            with self.assertRaises(hi.InstallError) as ctx:
                self.install()
            self.assertEqual(ctx.exception.code, "downgrade_refused")
            self.assertEqual(self.xmls, [], "降级拒绝不触碰任务定义")
            self.assertNotEqual(self.marker()["task"]["command"], hi.bundled_task_python(self.root))
            result = self.install(force=True)
        self.assertTrue(result["task_changed"])
        self._expect_bundled_task()


if __name__ == "__main__":
    unittest.main()